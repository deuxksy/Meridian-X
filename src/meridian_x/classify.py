"""
Meridian-X Classify Module
원격 파일 분류 (SSH 하이브리드): Python 매칭 로직 + SSH mv
tidy(flatten/정제) 이후, flatten된 파일을 폴더로 분류.
"""

import logging
import re
import shlex
import subprocess

from pathlib import Path

from .core import load_config
from .db import MeridianDB
from .jav_lookup import extract_jav_code, lookup_jav_actresses
from .jav_metadata import get_jav_metadata
from .remote import run_remote_ssh
from .west_metadata import get_west_metadata

logger = logging.getLogger(__name__)


# JAV 패턴 (메이커 코드 3-7자리 알파벳/숫자 + 숫자). 숫자 시작(348NTR), 7자리 시리즈(200GANA/300MIUM) 지원
JPN_PATTERN = r"^[A-Z0-9]{3,7}-\d{2,5}[-\._\s]"


def _ssh(remote: dict, cmd: str) -> tuple[bool, str]:
    """SSH 명령 실행. tidy.py와 동일 패턴."""
    res = run_remote_ssh(
        host=remote.get("host", ""),
        command=cmd,
        user=remote.get("user"),
        timeout=60,
    )
    return res.returncode == 0, res.stdout + res.stderr


def _list_files(remote: dict, video_extensions: tuple, simulation_files: list[str] = None) -> list[str]:
    """원격 path 최상위 영상 파일 목록 (flatten된 상태 가정). dry-run 시 시뮬레이션 데이터 우선 사용."""
    if simulation_files:
        # 시뮬레이션 데이터 사용 (대소문자 중복 폴더 파일 병합 결과)
        return [f for f in simulation_files if any(f.lower().endswith(ext.lower()) for ext in video_extensions)]
    path = remote["path"]
    ext_pattern = " -o ".join(
        f'-iname "*{ext}"' for ext in video_extensions
    )
    cmd = f'find "{path}" -maxdepth 1 -type f \\( {ext_pattern} \\) -printf "%f\\n" | sort'
    ok, output = _ssh(remote, cmd)
    if not ok:
        logger.error(f"파일 목록 조회 실패: {output[:200]}")
        return []
    return [f for f in output.splitlines() if f]


def _build_list_folders_script(
    path: str,
    video_extensions: tuple[str, ...] = (),
    min_size_mb: int = 0,
) -> str:
    """유효 영상(min_size_mb 초과, 최소 1바이트 이상)을 포함한 최상위 폴더만 나열하는 셸 스크립트."""
    exts = video_extensions or (".mp4", ".mkv", ".avi", ".wmv")
    ext_pattern = " -o ".join(f'-iname "*{ext}"' for ext in exts)
    size_filter = f"-size +{min_size_mb}M" if min_size_mb > 0 else "-size +0c"
    return f'''
cd "{path}"
find . -maxdepth 1 -mindepth 1 -type d | sort | while IFS= read -r dir; do
    if find "$dir" -type f \\( {ext_pattern} \\) {size_filter} 2>/dev/null | grep -q .; then
        basename "$dir"
    fi
done
'''


def _list_folders(
    remote: dict,
    exclude: set,
    video_extensions: tuple[str, ...] = (),
    min_size_mb: int = 0,
) -> list[str]:
    """원격 path 하위 폴더 목록 (분류 목적지 폴더 제외, 대소문자 무시, 유효 영상 포함 폴더만)."""
    path = remote["path"]
    cmd = _build_list_folders_script(path, video_extensions=video_extensions, min_size_mb=min_size_mb)
    ok, output = _ssh(remote, cmd)
    if not ok:
        logger.error(f"폴더 목록 조회 실패: {output[:200]}")
        return []
    exclude_lower = {f.lower() for f in exclude}
    return [f for f in output.splitlines() if f and f.lower() not in exclude_lower]


def _normalize_name(name: str) -> str:
    """파일명/폴더명 및 검색 키워드의 구분 기호(점, 밑줄, 하이픈, 공백)를 제거하고 소문자로 변환."""
    return re.sub(r'[\._\-\s]+', '', name).lower()


_INLINE_CLASSIFY_KEYS = (
    "artists",
    "artist_folders",
    "artist_aliases",
    "studios",
    "studio_folders",
)


def _has_inline_classify_keys(config: dict) -> bool:
    classify = config.get("classify", {})
    return isinstance(classify, dict) and any(k in classify for k in _INLINE_CLASSIFY_KEYS)


def _resolve_db(config: dict) -> MeridianDB | None:
    explicit_db = config.get("db_path")
    if explicit_db:
        return MeridianDB(db_path=explicit_db)
    default_db = Path("data/meridian.db")
    if default_db.exists():
        return MeridianDB(db_path=default_db)
    return None


def get_artist_folders(config: dict, region: str | None = None) -> list[str]:
    """
    선호 배우 폴더 목록 반환.
    인라인 classify 키가 있으면 config를 사용하고, 없으면 MeridianDB를 조회한다.
    """
    classify = config.get("classify", {})
    if _has_inline_classify_keys(config):
        artists_cfg = classify.get("artists")
        if isinstance(artists_cfg, dict):
            if region:
                return list(artists_cfg.get(region, []))
            result = []
            for reg_list in artists_cfg.values():
                if isinstance(reg_list, list):
                    result.extend(reg_list)
            return result
        if isinstance(artists_cfg, list):
            return list(artists_cfg)
        legacy = classify.get("artist_folders")
        if isinstance(legacy, list):
            return list(legacy)
        return []

    db = _resolve_db(config)
    return db.get_favorite_actors(region=region) if db else []


def get_artist_aliases(config: dict, region: str | None = None) -> dict[str, list[str]]:
    """
    선호 배우 별칭 매핑({canonical_name: [aliases...]}) 반환.
    인라인 classify 키가 있으면 config를 사용하고, 없으면 MeridianDB를 조회한다.
    """
    classify = config.get("classify", {})
    if _has_inline_classify_keys(config):
        aliases_map = classify.get("artist_aliases", {})
        if not isinstance(aliases_map, dict):
            return {}
        allowed = set(get_artist_folders(config, region=region)) if region else None
        result: dict[str, list[str]] = {}
        for canonical, aliases in aliases_map.items():
            if allowed is not None and canonical not in allowed:
                continue
            alias_list = list(aliases) if isinstance(aliases, list) else [aliases]
            result[canonical] = alias_list
        return result

    db = _resolve_db(config)
    return db.get_favorite_actor_aliases(region=region) if db else {}


def get_studio_mappings(config: dict, region: str | None = None) -> dict[str, list[str]]:
    """
    등록 스튜디오 매핑({CanonicalStudioName: [aliases...]}) 반환.
    인라인 classify 키가 있으면 config를 사용하고, 없으면 MeridianDB를 조회한다.
    """
    classify = config.get("classify", {})
    if _has_inline_classify_keys(config):
        studios_cfg = classify.get("studios")
        if isinstance(studios_cfg, dict):
            if region:
                reg_studios = studios_cfg.get(region, {})
                if isinstance(reg_studios, dict):
                    return {k: list(v) if isinstance(v, list) else [v] for k, v in reg_studios.items()}
                return {}
            mapping: dict[str, list[str]] = {}
            for reg_studios in studios_cfg.values():
                if isinstance(reg_studios, dict):
                    for k, v in reg_studios.items():
                        aliases = list(v) if isinstance(v, list) else [v]
                        if k in mapping:
                            mapping[k].extend(aliases)
                        else:
                            mapping[k] = aliases
                elif isinstance(reg_studios, list):
                    for k, v in studios_cfg.items():
                        mapping[k] = list(v) if isinstance(v, list) else [v]
                    break
            return mapping
        if isinstance(studios_cfg, list):
            return {studio: [studio.lower()] for studio in studios_cfg}
        legacy = classify.get("studio_folders")
        if isinstance(legacy, list):
            return {studio: [studio.lower()] for studio in legacy}
        return {}

    db = _resolve_db(config)
    return db.get_studios(region=region) if db else {}


def _match_artist(text: str, config: dict, exact: bool = False) -> str | None:
    """텍스트에서 등록된 배우(또는 artist_aliases) 매칭 시 Actors/<canonical> 반환."""
    t_norm = _normalize_name(text)
    if not t_norm:
        return None
    def matches(name: str) -> bool:
        normalized = _normalize_name(name)
        if not normalized:
            return False
        return normalized == t_norm if exact else normalized in t_norm

    for folder in get_artist_folders(config):
        if matches(folder):
            return f"Actors/{folder}"
    for canonical, aliases in get_artist_aliases(config).items():
        if any(matches(alias) for alias in aliases):
            return f"Actors/{canonical}"
    return None


def compute_exclude_folders(config: dict) -> list[str]:
    """분류 대상 스캔 시 제외할 폴더 집합 (분류 목적지 보호). artists/studios dict 구조 지원."""
    exclude = {"Actors", "JPN", "FC2", "West"}
    exclude.update(get_artist_folders(config))
    exclude.update(get_studio_mappings(config).keys())
    exclude.update(config.get("genres", {}).keys())
    return sorted(exclude)


def classify_filename(filename: str, config: dict) -> str:
    """
    파일명 → 목적지 폴더 결정 (순수 Python 매칭, 테스트 가능).
    우선순위: 배우 > 스튜디오 > 장르 > JPN > FC2 > West
    """
    # clean_prefixes 제거 (예: 4k688.com@, hhd800.com@)
    for prefix in config.get("classify", {}).get("clean_prefixes", []):
        if filename.startswith(prefix):
            filename = filename[len(prefix):]
            break

    f_lower = filename.lower()
    f_norm = _normalize_name(filename)

    # 1. 배우
    matched_artist = _match_artist(filename, config)
    if matched_artist:
        return matched_artist

    # 2. 스튜디오
    for studio, aliases in get_studio_mappings(config).items():
        if _normalize_name(studio) in f_norm:
            return studio
        for alias in aliases:
            if _normalize_name(alias) in f_norm:
                return studio

    # 3. 장르 (genres 비어있으면 스킵)
    for folder, rules in config.get("genres", {}).items():
        keyword_match = any(kw in f_lower for kw in rules.get("keywords", []))
        prefix_match = any(
            f_lower.startswith(p.lower()) for p in rules.get("prefixes", [])
        )
        if keyword_match or prefix_match:
            return folder

    # 4. JAV 패턴 (원본 filename: 대문자 패턴)
    if re.match(JPN_PATTERN, filename):
        return "JPN"

    # 5. FC2 패턴 (FC2-PPV-*)
    if re.match(r"^FC2", filename, re.IGNORECASE):
        return "FC2"

    # 6. Fallback
    return "West"


def classify_folder(folder_name: str, config: dict) -> str | None:
    """
    폴더명 → 목적지 폴더 결정. 매칭 안 되면 None (분류 건너뜀).
    우선순위: 배우 > 스튜디오 > 장르 > FC2 > JAV 코드. fallback 없음.
    멀티파트 폴더(FC2-PPV-*, SONE-446 등) 통째로 분류.
    """
    f_lower = folder_name.lower()
    f_norm = _normalize_name(folder_name)

    # 1. 배우
    matched_artist = _match_artist(folder_name, config)
    if matched_artist:
        return matched_artist

    # 2. 스튜디오
    for studio, aliases in get_studio_mappings(config).items():
        if _normalize_name(studio) in f_norm:
            return studio
        for alias in aliases:
            if _normalize_name(alias) in f_norm:
                return studio

    # 3. 장르
    for folder, rules in config.get("genres", {}).items():
        keyword_match = any(kw in f_lower for kw in rules.get("keywords", []))
        prefix_match = any(
            f_lower.startswith(p.lower()) for p in rules.get("prefixes", [])
        )
        if keyword_match or prefix_match:
            return folder

    # 4. FC2 (FC2-PPV-*, FC2PPV-* 등)
    if re.match(r"^FC2", folder_name, re.IGNORECASE):
        return "FC2"

    # 5. JAV 코드 폴더 (정확한 코드 형태: SONE-446, 348NTR-100)
    if re.match(r"^[A-Z0-9]{3,6}-\d{2,5}$", folder_name, re.IGNORECASE):
        return "JPN"

    return None


def classify_filename_with_metadata(filename: str, config: dict, use_metadata: bool = True) -> str:
    """
    파일명 → 목적지 폴더 결정 (외부 API 메타데이터 연동).
    우선순위: 명시적 설정(배우/스튜디오/장르) > API 메타데이터(즐겨찾기 배우 > 등록 스튜디오) > JPN > FC2 > West
    """
    dest = classify_filename(filename, config)
    if dest not in ("JPN", "FC2", "West"):
        return dest

    if use_metadata:
        artist_folders = get_artist_folders(config)
        studio_mappings = get_studio_mappings(config)

        if dest == "JPN":
            code = extract_jav_code(filename)
            if code:
                meta = get_jav_metadata(code, config)
                actresses = meta.get("actresses", [])
                makers = meta.get("makers", [])

                # 1. 즐겨찾기 배우 확인
                for actress in actresses:
                    matched = _match_artist(actress, config, exact=True)
                    if matched:
                        return matched

                # 2. 등록 스튜디오 확인
                for maker in makers:
                    m_norm = _normalize_name(maker)
                    for studio, aliases in studio_mappings.items():
                        if _normalize_name(studio) in m_norm or any(_normalize_name(alias) in m_norm for alias in aliases):
                            return studio

        elif dest == "West":
            west_meta = get_west_metadata(filename, config)
            performers = west_meta.get("performers", [])
            studio = west_meta.get("studio")

            # 1. 즐겨찾기 배우 확인
            for performer in performers:
                matched = _match_artist(performer, config)
                if matched:
                    return matched

            # 2. 등록 스튜디오 확인
            if studio:
                s_norm = _normalize_name(studio)
                for st_name, aliases in studio_mappings.items():
                    if _normalize_name(st_name) in s_norm or any(_normalize_name(alias) in s_norm for alias in aliases):
                        return st_name

    return dest



def classify_by_actress_lookup(filename: str, config: dict, actresses: list[str] = None) -> str | None:
    artist_folders = get_artist_folders(config)
    if not artist_folders:
        return None

    if actresses is None:
        code = extract_jav_code(filename)
        if not code:
            return None
        meta = get_jav_metadata(code, config)
        actresses = meta.get("actresses", [])

    for actress in actresses:
        matched = _match_artist(actress, config, exact=True)
        if matched:
            return matched
    return None






def _move_file(
    remote: dict,
    filename: str,
    dest_folder: str,
    dry_run: bool,
    src_subdir: str | None = None,
) -> str:
    """
    SSH로 파일 이동 (bash -c 방식으로 쉘 인젝션 방지).
    Returns: 'moved' | 'skip_dup' | 'error'.
    중복 시 원본 삭제 (classify 일관성 유지).
    """
    path = remote["path"]
    src = f"{path}/{src_subdir}/{filename}" if src_subdir else f"{path}/{filename}"
    display_src = f"{src_subdir}/{filename}" if src_subdir else filename
    dest_dir = f"{path}/{dest_folder}"
    dest = f"{dest_dir}/{filename}"

    if dry_run:
        logger.info(f"  [Dry-run] {display_src} -> {dest_folder}/")
        return "moved"

    # 스크립트 템플릿: 데이터는 "$1", "$2", "$3"로 참조
    # bash -c 'script' _ <arg1> <arg2> <arg3> 방식 사용
    script = '''
mkdir -p "$1" || { echo "MKDIR_FAIL"; exit 1; }
if [ -f "$2" ]; then
    rm -f "$3" && echo "SKIP_DUP" || echo "RM_FAIL"
else
    mv "$3" "$2" && echo "MOVED" || echo "MV_FAIL"
fi
'''

    # bash -c 'script' _ arg1 arg2 arg3 형태로 조합
    # _ 는 $0 (스크립트 이름)으로 사용되지 않음
    cmd_parts = [
        "bash", "-c",
        script,
        "_",           # $0
        dest_dir,      # $1
        dest,          # $2
        src,           # $3
    ]

    # 각 부분을 shlex.quote로 감싸고 공백으로 join
    full_cmd = " ".join(shlex.quote(p) for p in cmd_parts)

    ok, output = _ssh(remote, full_cmd)
    if not ok or "FAIL" in output:
        logger.error(f"  [이동 실패] {display_src}: {output[:200]}")
        return "error"
    if "SKIP_DUP" in output:
        logger.info(f"  [중복 스킵] {display_src} (이미 {dest_folder}에 존재, 원본 삭제)")
        return "skip_dup"
    logger.info(f"  [분류] {display_src} -> {dest_folder}/")
    return "moved"


def _unpack_script() -> str:
    """릴리스 폴더의 영상을 목적지 폴더에 바로 배치하는 bash 스크립트 ($1=목적지 폴더, $3=원본 폴더).

    .nfo·이미지는 tidy와 같이 정크로 보고 영상을 다 옮긴 뒤 폴더째 지운다.
    목적지에 같은 이름이 있으면 내용이 같을 때만 원본을 지우고, 다르면 폴더를 보존한다.
    """
    return r'''
dest="$1"
src="$3"
mkdir -p "$dest" || { echo "MKDIR_FAIL"; exit 1; }
moved=0
dup=0
conflict=0
while IFS= read -r video; do
    [ -n "$video" ] || continue
    name=$(basename "$video")
    if [ -e "$dest/$name" ]; then
        if [ "$(md5sum < "$dest/$name")" = "$(md5sum < "$video")" ]; then
            rm -f "$video"
            dup=$((dup + 1))
            echo "DUP $name"
        else
            conflict=$((conflict + 1))
            echo "CONFLICT $name"
        fi
    elif mv "$video" "$dest/$name"; then
        moved=$((moved + 1))
    else
        echo "MV_FAIL $name"
    fi
done < <(find "$src" -type f \( -iname '*.mp4' -o -iname '*.mkv' -o -iname '*.avi' -o -iname '*.wmv' \) | sort)
left=$(find "$src" -type f \( -iname '*.mp4' -o -iname '*.mkv' -o -iname '*.avi' -o -iname '*.wmv' \) 2>/dev/null | wc -l | tr -d ' ')
if [ "$left" -eq 0 ]; then
    rm -rf "$src" && echo "REMOVED"
else
    echo "LEFTOVER $left"
fi
echo "UNPACK moved=$moved dup=$dup conflict=$conflict"
'''


def _move_folder(remote: dict, folder_name: str, dest_folder: str, dry_run: bool) -> str:
    """
    SSH로 폴더 분류. Actors/ 배우 폴더는 폴더째 이동(멀티파트 보존), 그 외 목적지는 내용물을 바로 배치.
    bash -c 방식으로 쉘 인젝션 방지. 대소문자 불감정 중복 검증 추가, 중복 시 최신 파일 우선 병합.
    """
    path = remote["path"]
    src = f"{path}/{folder_name}"
    dest_dir = f"{path}/{dest_folder}"
    # 대소문자 불감정 중복 검증
    folder_name_lower = folder_name.lower()
    dest = f"{dest_dir}/{folder_name_lower}"
    unpack = not dest_folder.startswith("Actors")

    if dry_run:
        suffix = " (내용물 배치)" if unpack else ""
        logger.info(f"  [Dry-run 폴더] {folder_name}/ -> {dest_folder}/{suffix}")
        return "moved"

    # bash -c 'script' _ arg1 arg2 arg3 방식
    script = _unpack_script() if unpack else '''
mkdir -p "$1"
if [ -d "$2" ]; then
    echo "SKIP_DUP"
else
    mv "$3" "$2" && echo "MOVED" || echo "MV_FAIL"
fi
'''

    cmd_parts = [
        "bash", "-c",
        script,
        "_",             # $0
        dest_dir,        # $1
        dest,            # $2
        src,             # $3
    ]

    full_cmd = " ".join(shlex.quote(p) for p in cmd_parts)

    ok, output = _ssh(remote, full_cmd)
    if not ok or "FAIL" in output:
        logger.error(f"  [폴더 이동 실패] {folder_name}: {output[:200]}")
        return "error"

    if unpack:
        match = re.search(r"UNPACK moved=(\d+) dup=(\d+) conflict=(\d+)", output)
        if not match:
            logger.error(f"  [폴더 배치 실패] {folder_name}: {output[:200]}")
            return "error"
        moved, dup, conflict = (int(g) for g in match.groups())
        if "LEFTOVER" in output or conflict:
            logger.warning(
                f"  [폴더 부분 배치] {folder_name}/ -> {dest_folder}/ "
                f"(옮김 {moved}, 중복 {dup}, 이름 충돌 {conflict}) — 남은 파일이 있어 폴더 보존"
            )
            return "partial"
        if moved == 0:
            logger.info(f"  [중복 병합 폴더] {folder_name}/ -> {dest_folder}/ (동일 영상 {dup}개)")
            return "skip_dup"
        logger.info(f"  [폴더 배치] {folder_name}/ -> {dest_folder}/ (영상 {moved}, 중복 {dup})")
        return "moved"

    if "SKIP_DUP" in output:
        logger.info(f"  [중복 스킵 폴더] {folder_name}/ (이미 {dest_folder}에 존재)")
        return "skip_dup"
    logger.info(f"  [폴더 분류] {folder_name}/ -> {dest_folder}/")
    return "moved"


def run(
    dry_run: bool = False,
    refresh: bool = True,
    simulation_files: list[str] | None = None,
    lookup_jav: bool = True,
    no_lookup: bool = False,
) -> None:
    """원격 파일 분류 메인 실행. tidy 실행 후 호출 권장."""
    config = load_config()
    remote = config.get("remote", {})
    classify = config.get("classify", {})

    if not remote.get("host"):
        logger.error("remote.host not configured in settings.json")
        return

    video_extensions = tuple(classify.get("video_extensions", []))
    if not video_extensions:
        logger.error("classify.video_extensions not configured")
        return

    logger.info("=== Meridian-X Classify Started (Remote SSH) ===")
    logger.info(f"Dry-run: {dry_run}")

    counts = {}

    files = _list_files(remote, video_extensions, simulation_files=simulation_files)
    if not files:
        logger.info("분류할 파일 없음 (tidy 실행 후 시도 권장)")
    else:
        logger.info(f"대상 파일: {len(files)}개")

        for filename in files:
            dest = classify_filename_with_metadata(filename, config, use_metadata=not no_lookup)
            result = _move_file(remote, filename, dest, dry_run)
            if result == "moved":
                counts[dest] = counts.get(dest, 0) + 1

    # 폴더 분류 (유효 영상이 남아 있는 폴더만 이동 — 빈 폴더·미완성 소용량 폴더 제외)
    exclude_folders = set(compute_exclude_folders(config))
    min_size_mb = config.get("transmission", {}).get("filters", {}).get("min_file_size_mb", 0)

    folders = _list_folders(
        remote,
        exclude_folders,
        video_extensions=video_extensions,
        min_size_mb=min_size_mb,
    )
    if folders:
        logger.info(f"대상 폴더: {len(folders)}개")
        folder_counts = {}
        for folder_name in folders:
            dest = classify_folder(folder_name, config)
            if not dest:
                continue
            result = _move_folder(remote, folder_name, dest, dry_run)
            if result == "moved":
                folder_counts[dest] = folder_counts.get(dest, 0) + 1
        if folder_counts:
            fsummary = ", ".join(f"folder:{k}: {v}" for k, v in sorted(folder_counts.items()))
            logger.info(f"폴더 분류: {fsummary}")

    # JAV Web Lookup (lookup_jav=True 일 때 JPN 폴더 내 파일 2차 분류 — 등록된 배우/스튜디오만 이동)
    if lookup_jav and not no_lookup:
        logger.info("=== JAV Web Lookup Classification ===")
        remote_path = remote["path"]
        ext_pattern = " -o ".join(f'-iname "*{ext}"' for ext in video_extensions)
        cmd = f'find "{remote_path}/JPN" -maxdepth 1 -type f \\( {ext_pattern} \\) -printf "%f\\n" | sort'
        ok, output = _ssh(remote, cmd)
        if ok and output:
            jpn_files = [f for f in output.splitlines() if f]
            logger.info(f"JPN 폴더 검사 파일: {len(jpn_files)}개")
            for filename in jpn_files:
                dest = classify_filename_with_metadata(filename, config, use_metadata=True)
                if dest and dest != "JPN":
                    result = _move_file(remote, filename, dest, dry_run, src_subdir="JPN")
                    if result == "moved":
                        counts[dest] = counts.get(dest, 0) + 1



    summary = ", ".join(f"{k}: {v}" for k, v in sorted(counts.items())) or "없음"
    logger.info(f"=== Classify Completed ({summary}) ===")

    # Jellyfin 라이브러리 갱신 (파일 이동 후, dry-run 아니고 refresh=True일 때)
    if not dry_run and refresh:
        from .jellyfin import refresh_from_config
        logger.info("=== Jellyfin Library Refresh ===")
        refresh_from_config(config)

