#!/usr/bin/env python3
"""
Meridian-X
미디어 분류 및 수집 도구
"""

import argparse
import logging
import sys
from pathlib import Path
from datetime import datetime

from .core import load_config
from .db import MeridianDB

# 로그 디렉토리 설정
LOG_DIR = Path(__file__).parent.parent.parent / "logs"
LOG_DIR.mkdir(exist_ok=True)

# 로그 디렉토리: logs/YYMMDD/hhmmss.log
now = datetime.now()
date_dir = LOG_DIR / now.strftime('%y%m%d')
date_dir.mkdir(parents=True, exist_ok=True)
log_path = date_dir / f"{now.strftime('%H%M%S')}.log"

# 로깅 설정
logging.basicConfig(
    level=logging.DEBUG,
    format='%(asctime)s - %(name)s - %(levelname)s - %(message)s',
    filename=str(log_path),
    filemode='a'  # append mode (날짜별 누적)
)

# 콘솔 핸들러 추가
console = logging.StreamHandler()
console.setLevel(logging.INFO)
console.setFormatter(logging.Formatter('%(levelname)s - %(message)s'))
logging.getLogger('').addHandler(console)

logger = logging.getLogger(__name__)


def parse_selection_indices(input_str: str, max_count: int) -> list[int]:
    if input_str.lower() == 'all':
        return list(range(1, max_count + 1))
    
    indices = set()
    parts = input_str.split(',')
    for part in parts:
        part = part.strip()
        if '-' in part:
            subparts = part.split('-')
            if len(subparts) == 2 and subparts[0].isdigit() and subparts[1].isdigit():
                start, end = int(subparts[0]), int(subparts[1])
                for i in range(start, end + 1):
                    if 1 <= i <= max_count:
                        indices.add(i)
        elif part.isdigit():
            i = int(part)
            if 1 <= i <= max_count:
                indices.add(i)
    return sorted(list(indices))


def run_search(
    query: str,
    category: str | None = None,
    source: str = "xxxclub",
    auto: bool = False,
    delay: float = 5.0,
    dry_run: bool = False,
) -> int:
    import time
    from .core import load_config, deduplicate_releases
    from .db import MeridianDB
    from .transmission import TransmissionClient
    from .sources import SOURCES

    config = load_config()

    if not category:
        if source == "sukebei":
            category = "2_2"
        elif source == "xxxclub":
            category = "1080p"
        elif source in ("torrentgalaxy", "tgx"):
            category = "42"
        else:
            category = ""

    logger.info(f"=== Search: query='{query}', category='{category}', source='{source}' ===")

    if source not in SOURCES:
        logger.error(f"Search only supported for sources {list(SOURCES.keys())}, got '{source}'")
        return 0

    src_module = SOURCES[source]
    if not hasattr(src_module, "search"):
        logger.error(f"Search not supported for source '{source}'")
        return 0

    items = src_module.search(query, category=category, config=config)
    if not items:
        logger.info("No items found.")
        return 0

    # 동일 영상 중복 제거 (1080p 및 안정적 릴 그룹 우선 선별)
    raw_count = len(items)
    items = deduplicate_releases(items)
    if len(items) < raw_count:
        logger.info(f"Deduplicated {raw_count} items -> {len(items)} unique releases (1080p & best release priority)")

    db = MeridianDB()
    tx_config = config.get("transmission", {})
    tx_client = None
    if not dry_run and tx_config.get("rpc_url"):
        tx_client = TransmissionClient(
            rpc_url=tx_config["rpc_url"],
            user=tx_config.get("rpc_user"),
            password=tx_config.get("rpc_password"),
            timeout=tx_config.get("timeout", 30),
        )

    def _get_magnet(item: dict) -> str | None:
        if item.get("magnet_url"):
            return item["magnet_url"]
        if hasattr(src_module, "resolve_magnet") and item.get("details_url"):
            magnet = src_module.resolve_magnet(item["details_url"], config=config)
            if magnet:
                return magnet
        if hasattr(src_module, "resolve"):
            payload = src_module.resolve(item, config)
            if payload and payload.get("type") == "magnet":
                return payload.get("data")
        return None

    def _process_download(item: dict, is_interactive: bool = False) -> bool:
        item_id = item["id"]
        title = item.get("title", item_id)
        if db.is_downloaded(item_id):
            if is_interactive:
                print(f"Skip downloaded: {title}")
            else:
                logger.info(f"Skip already downloaded: {title}")
            return False

        if is_interactive:
            print(f"Fetching magnet for: {title}...")
        else:
            logger.info(f"Fetching details: {title}")

        magnet = _get_magnet(item)
        if not magnet:
            if is_interactive:
                print(f"Failed to fetch magnet for {title}")
            else:
                logger.warning(f"Failed to extract magnet from {item.get('details_url', item_id)}")
            return False

        if dry_run:
            if is_interactive:
                print(f"[Dry-run] Would add: {title}")
            else:
                logger.info(f"[Dry-run] Would add magnet: {magnet[:50]}...")
        else:
            if tx_client:
                tx_client.add_torrent(magnet)
            db.add_download_history([item_id])
            if is_interactive:
                print(f"Successfully added: {title}")
            logger.info(f"Added to Transmission & DB: {title}")

        return True

    added_count = 0
    if auto:
        logger.info(f"Auto mode enabled. Processing {len(items)} items with delay={delay}s...")
        for idx, item in enumerate(items, 1):
            if _process_download(item, is_interactive=False):
                added_count += 1
            if idx < len(items) and delay > 0:
                time.sleep(delay)
    else:
        # Interactive mode
        print(f"\nFound {len(items)} items:")
        for idx, item in enumerate(items, 1):
            status = "[Downloaded]" if db.is_downloaded(item["id"]) else "[New]"
            print(f" {idx:2d}. {status} {item['title']} ({item.get('size', 'N/A')}, S:{item.get('seeders', 0)} L:{item.get('leechers', 0)})")

        try:
            user_input = input("\nEnter item numbers to download (e.g. 1,3-5, all, or q to quit): ").strip()
        except (EOFError, KeyboardInterrupt):
            print()
            logger.info("Search cancelled.")
            return 0

        if not user_input or user_input.lower() == 'q':
            logger.info("Search cancelled.")
            return 0

        selected_indices = parse_selection_indices(user_input, len(items))
        for idx in selected_indices:
            item = items[idx - 1]
            if _process_download(item, is_interactive=True):
                added_count += 1

    return added_count


def build_favorite_queries(db: MeridianDB) -> list[tuple[str, list[str]]]:
    """즐겨찾기 배우/스튜디오 → (기본 검색어, 폴백 별칭 목록). 배우는 영문명 우선, 별칭은 폴백."""
    queries: list[tuple[str, list[str]]] = []
    for name, aliases in db.get_favorite_actor_aliases().items():
        queries.append((name, list(aliases)))
    for name in db.get_studios():
        queries.append((name, []))
    return queries


def run_search_favorites(
    source: str = "jackett",
    delay: float = 5.0,
    dry_run: bool = False,
    per_query: int = 10,
    max_downloads: int = 30,
) -> int:
    """즐겨찾기 배우/스튜디오를 source로 검색해 점수순으로 Transmission에 전송 (min_score 컷오프 없음)."""
    import time
    from .core import (
        load_config, deduplicate_releases, is_fhd_or_higher, score_taste, _norm_key,
    )
    from .transmission import TransmissionClient
    from .sources import SOURCES

    config = load_config()
    if source not in SOURCES or not hasattr(SOURCES[source], "search"):
        logger.error(f"Search not supported for source '{source}'")
        return 0
    src_module = SOURCES[source]

    db = MeridianDB(db_path=config.get("db_path"))
    queries = build_favorite_queries(db)
    logger.info(f"=== Favorites Search: {len(queries)} queries, source='{source}' ===")

    def _search_matched(q: str) -> tuple[list[dict], list[dict]]:
        items = src_module.search(q, category="", config=config)
        norm_q = _norm_key(q)
        hits = [
            i for i in items
            if is_fhd_or_higher(i["title"])
            and norm_q and norm_q in _norm_key(i["title"])
            and not db.is_downloaded(i["id"])
        ]
        return items, hits

    found: dict[str, dict] = {}
    for idx, (primary, fallbacks) in enumerate(queries, 1):
        items, hits = _search_matched(primary)
        logger.info(f"[{idx}/{len(queries)}] '{primary}': {len(items)} results, {len(hits)} matched")

        if not hits and fallbacks:
            for alias in fallbacks:
                if delay > 0:
                    time.sleep(delay)
                items, hits = _search_matched(alias)
                logger.info(f"[{idx}/{len(queries)}] fallback '{alias}': {len(items)} results, {len(hits)} matched")
                if hits:
                    break

        hits.sort(key=lambda i: i.get("seeders", 0), reverse=True)
        for item in hits[:per_query]:
            found.setdefault(item["id"], item)
        if idx < len(queries) and delay > 0:
            time.sleep(delay)

    candidates = deduplicate_releases(list(found.values()))
    retention = db.get_retention_stats()
    scored = sorted(
        ((score_taste(i, config, retention)[0], i) for i in candidates),
        key=lambda t: t[0], reverse=True,
    )
    logger.info(f"Candidates: {len(scored)} (sending top {max_downloads})")
    scored = scored[:max_downloads]

    tx_config = config.get("transmission", {})
    client = None
    if not dry_run and tx_config.get("rpc_url"):
        client = TransmissionClient(
            rpc_url=tx_config["rpc_url"],
            user=tx_config.get("rpc_user"),
            password=tx_config.get("rpc_password"),
            timeout=tx_config.get("timeout", 30),
        )

    sent = 0
    for score, item in scored:
        magnet = (src_module.resolve(item, config) or {}).get("data")
        if not magnet:
            continue
        if dry_run:
            logger.info(f"  [Dry-run] [{score:.1f}] {item['title']} ({item.get('indexer', '')}, S:{item.get('seeders', 0)})")
            sent += 1
            continue
        if client and client.add_magnet(
            magnet,
            download_dir=tx_config.get("download_dir"),
            filters=tx_config.get("filters", {}),
        ):
            db.add_download_history([item["id"]])
            logger.info(f"  [Sent] [{score:.1f}] {item['title']}")
            sent += 1
    logger.info(f"=== Favorites Search Completed ({sent} sent) ===")
    return sent



def _split_aliases(raw_aliases: list[str] | None) -> list[str]:
    if not raw_aliases:
        return []
    result: list[str] = []
    for item in raw_aliases:
        for part in item.split(","):
            val = part.strip()
            if val and val not in result:
                result.append(val)
    return result


def run_actor_cli(argv: list[str], db_path: str | None = None) -> int:
    parser = argparse.ArgumentParser(prog="meridian actor", description="즐겨찾기 배우 관리 (meridian.db)")
    sub = parser.add_subparsers(dest="action", required=True)

    p_list = sub.add_parser("list", help="즐겨찾기 배우 목록 조회")
    p_list.add_argument("--region", choices=["JPN", "WEST", "jpn", "west"], default=None)

    p_add = sub.add_parser("add", help="즐겨찾기 배우 추가/갱신")
    p_add.add_argument("name", help="배우 영문 표준명 (예: 'Kanna Seto')")
    p_add.add_argument("--region", choices=["JPN", "WEST", "jpn", "west"], default=None)
    p_add.add_argument("--alias", action="append", default=[], help="별칭 (쉼표 구분 또는 반복 지정 가능)")

    p_rm = sub.add_parser("rm", help="즐겨찾기 배우 해제 (또는 --purge 삭제)")
    p_rm.add_argument("name", help="배우 이름")
    p_rm.add_argument("--purge", action="store_true", help="프로필 행까지 DB에서 완전 삭제")

    args = parser.parse_args(argv)
    db = MeridianDB(db_path=db_path)

    if args.action == "list":
        reg = args.region.upper() if args.region else None
        rows = db.list_favorite_actors_detail(region=reg)
        print(f"Favorite Actors ({len(rows)}):")
        for r in rows:
            alias_str = f"  aliases={r['aliases']}" if r.get("aliases") else ""
            print(f"  [{r['region']}] {r['name']}{alias_str}")
        return 0

    if args.action == "add":
        aliases = _split_aliases(args.alias)
        try:
            rec = db.add_favorite_actor(args.name, region=args.region, aliases=aliases)
        except ValueError as e:
            print(f"Error: {e}", file=sys.stderr)
            return 2
        print(f"Added favorite actor: [{rec['region']}] {rec['name']} (aliases={rec.get('aliases', [])})")
        return 0

    if args.action == "rm":
        removed = db.remove_favorite_actor(args.name, purge=args.purge)
        if not removed:
            print(f"Actor not found: {args.name}", file=sys.stderr)
            return 1
        mode = "purged" if args.purge else "unmarked favorite"
        print(f"Removed actor ({mode}): {args.name}")
        return 0

    return 0


def run_studio_cli(argv: list[str], db_path: str | None = None) -> int:
    parser = argparse.ArgumentParser(prog="meridian studio", description="등록 스튜디오/라벨 관리 (meridian.db)")
    sub = parser.add_subparsers(dest="action", required=True)

    p_list = sub.add_parser("list", help="등록 스튜디오 목록 조회")
    p_list.add_argument("--region", choices=["JPN", "WEST", "jpn", "west"], default=None)

    p_add = sub.add_parser("add", help="스튜디오 추가/갱신")
    p_add.add_argument("name", help="스튜디오 대표 폴더명 (예: 'Vixen')")
    p_add.add_argument("--region", required=True, choices=["JPN", "WEST", "jpn", "west"])
    p_add.add_argument("--alias", action="append", default=[], help="별칭 (쉼표 구분 또는 반복 지정 가능)")
    p_add.add_argument("--replace-aliases", action="store_true", help="기존 별칭에 병합하지 않고 덮어쓰기")

    p_rm = sub.add_parser("rm", help="스튜디오 삭제")
    p_rm.add_argument("name", help="스튜디오 이름")

    args = parser.parse_args(argv)
    db = MeridianDB(db_path=db_path)

    if args.action == "list":
        reg = args.region.upper() if args.region else None
        rows = db.list_studios_detail(region=reg)
        print(f"Studios ({len(rows)}):")
        for r in rows:
            print(f"  [{r['region']}] {r['name']}  aliases={r['aliases']}")
        return 0

    if args.action == "add":
        aliases = _split_aliases(args.alias)
        try:
            rec = db.save_studio(
                args.name,
                region=args.region,
                aliases=aliases,
                merge_aliases=not args.replace_aliases,
            )
        except ValueError as e:
            print(f"Error: {e}", file=sys.stderr)
            return 2
        print(f"Saved studio: [{rec['region']}] {rec['name']} (aliases={rec['aliases']})")
        return 0

    if args.action == "rm":
        removed = db.remove_studio(args.name)
        if not removed:
            print(f"Studio not found: {args.name}", file=sys.stderr)
            return 1
        print(f"Removed studio: {args.name}")
        return 0

    return 0


def main():
    if len(sys.argv) > 1 and sys.argv[1] in ("actor", "studio"):
        try:
            cfg = load_config()
            cfg_db_path = cfg.get("db_path")
        except Exception:
            cfg_db_path = None
        if sys.argv[1] == "actor":
            sys.exit(run_actor_cli(sys.argv[2:], db_path=cfg_db_path))
        sys.exit(run_studio_cli(sys.argv[2:], db_path=cfg_db_path))

    parser = argparse.ArgumentParser(
        description="Meridian-X - 미디어 분류 및 수집 도구",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
Examples:
  %(prog)s transmission           # 전체 source Transmission RPC 전송
  %(prog)s transmission --source onejav  # OneJAV만
  %(prog)s transmission --source xxxclub # XXXClub만
  %(prog)s transmission --source sukebei # Sukebei만
  %(prog)s transmission --source torrentgalaxy # TorrentGalaxy만
  %(prog)s transmission --dry-run  # 미리보기
  %(prog)s favorite                # 즐겨찾기(onejav token URL)만 수집
  %(prog)s favorite --dry-run      # 즐겨찾기 미리보기
  %(prog)s actor list              # 즐겨찾기 배우 목록 조회 (meridian.db)
  %(prog)s actor add "Kanna Seto" --region JPN --alias "瀬戸環奈"
  %(prog)s studio list             # 등록 스튜디오 목록 조회 (meridian.db)
  %(prog)s filter                 # 기존 토렌트 파일 필터링 (광고 제외)
  %(prog)s label                  # 기존 토렌트에 메이커 코드 labels 설정
  %(prog)s sync                   # Transmission labels → Jellyfin Tags 동기화
  %(prog)s tidy                   # 원격 파일 정리 (정크삭제→Flatten→파일명정리→갱신)
  %(prog)s classify              # 미디어 파일 분류
  %(prog)s classify --dry-run    # 분류 미리보기
  %(prog)s pipeline              # stop → filter → label → sync → tidy → classify → refresh → report
  %(prog)s pipeline --dry-run    # 미리보기
  %(prog)s report                # disk 사용량 + Transmission 상태 리포트
  %(prog)s search "MINAMO" --source sukebei # Sukebei 검색
  %(prog)s search "Anal" --source xxxclub   # XXXClub 검색
        """
    )
    
    parser.add_argument(
        "command",
        choices=["actor", "classify", "favorite", "filter", "label", "pipeline", "report", "search", "studio", "sync", "tidy", "transmission"],
        help="실행할 명령"
    )

    parser.add_argument(
        "query_pos",
        nargs="?",
        default=None,
        help="검색 키워드 (search 전용)"
    )
    
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="실제 변경 없이 미리보기"
    )

    parser.add_argument(
        "--no-refresh",
        action="store_true",
        help="Jellyfin 라이브러리 갱신 스킵 (pipeline 전용)"
    )
    
    parser.add_argument(
        "--max-downloads",
        type=int,
        default=30,
        help="최대 다운로드 수 (기본: 30)"
    )
    
    parser.add_argument(
        "--source",
        type=str,
        default=None,
        help="수집/검색 source 지정. transmission: onejav, xxxclub, sukebei, torrentgalaxy/tgx (미지정 시 전체). search: xxxclub, sukebei, torrentgalaxy/tgx, jackett (기본: xxxclub)"
    )

    parser.add_argument(
        "--lookup-jav",
        action="store_true",
        default=True,
        help="JPN 폴더 내 파일 JAV 웹 조회를 통한 배우 폴더 2차 분류 (기본 활성화)"
    )

    parser.add_argument(
        "--query", "-q",
        type=str,
        default=None,
        help="검색 키워드 (search 전용)"
    )

    parser.add_argument(
        "--category",
        type=str,
        default=None,
        help="검색 카테고리 (기본: xxxclub은 1080p, sukebei는 2_2, torrentgalaxy/tgx는 42)"
    )

    parser.add_argument(
        "--from-favorites",
        action="store_true",
        help="즐겨찾기 배우/스튜디오 일괄 검색 후 점수순 전송 (search 전용, 기본 source: jackett)"
    )

    parser.add_argument(
        "--auto",
        action="store_true",
        help="자동 검색 다운로드 모드 (지연시간 적용)"
    )

    parser.add_argument(
        "--delay",
        type=float,
        default=5.0,
        help="자동 모드 요청 간 지연 시간(초, 기본: 5.0)"
    )

    args = parser.parse_args()
    
    # 로그 파일 위치 출력
    logger.info(f"Log file: {log_path}")
    
    # 명령 실행
    if args.command == "classify":
        from .classify import run as classify_run
        classify_run(dry_run=args.dry_run, lookup_jav=args.lookup_jav)

    elif args.command == "transmission":
        from .collect import run_transmission
        run_transmission(
            max_count=args.max_downloads,
            source=args.source,
            dry_run=args.dry_run
        )

    elif args.command == "favorite":
        from .collect import run_favorite
        run_favorite(dry_run=args.dry_run)

    elif args.command == "sync":
        from .core import load_config
        from .transmission import TransmissionClient
        from .jellyfin import JellyfinClient, JellyfinAuthError, sync_tags
        config = load_config()
        tx_config = config.get("transmission", {})
        jf_config = config.get("jellyfin", {})
        if not tx_config.get("rpc_url"):
            logger.error("transmission.rpc_url not configured")
            return
        if not jf_config.get("url") or not jf_config.get("api_key"):
            logger.error("jellyfin.url and jellyfin.api_key required in settings.json")
            return
        tx_client = TransmissionClient(
            rpc_url=tx_config["rpc_url"],
            user=tx_config.get("rpc_user"),
            password=tx_config.get("rpc_password"),
            timeout=tx_config.get("timeout", 30),
        )
        jf_client = JellyfinClient(
            base_url=jf_config["url"],
            api_key=jf_config["api_key"],
            timeout=jf_config.get("timeout", 10),
        )
        logger.info("=== Sync Transmission → Jellyfin ===")
        try:
            count = sync_tags(jf_client, tx_client)
            logger.info(f"=== Sync Completed ({count} items updated) ===")
        except JellyfinAuthError as e:
            logger.error(f"[Sync] {e}")
            return

    elif args.command == "pipeline":
        from .core import load_config
        from .transmission import TransmissionClient
        from .jellyfin import JellyfinClient, JellyfinAuthError, sync_tags
        from .tidy import run as tidy_run
        from .classify import run as classify_run

        config = load_config()
        tx_config = config.get("transmission", {})
        jf_config = config.get("jellyfin", {})
        filters = tx_config.get("filters", {})
        stop_after = tx_config.get("stop_after_download", False)

        if not tx_config.get("rpc_url"):
            logger.error("transmission.rpc_url not configured")
            return
        if not jf_config.get("url") or not jf_config.get("api_key"):
            logger.error("jellyfin.url and jellyfin.api_key required in settings.json")
            return

        tx_client = TransmissionClient(
            rpc_url=tx_config["rpc_url"],
            user=tx_config.get("rpc_user"),
            password=tx_config.get("rpc_password"),
            timeout=tx_config.get("timeout", 30),
            stop_after_download=stop_after,
        )
        jf_client = JellyfinClient(
            base_url=jf_config["url"],
            api_key=jf_config["api_key"],
            timeout=jf_config.get("timeout", 10),
        )

        logger.info("=== Pipeline Started: stop → filter → label → sync → tidy → classify ===")

        # 1. stop (수동 추가 포함 기존 토렌트에 다운로드 완료 후 자동 정지 적용)
        logger.info("[1/6] Stop After Download")
        if not stop_after:
            logger.info("  Skipped (transmission.stop_after_download is false)")
        else:
            n = tx_client.stop_after_download_existing(dry_run=args.dry_run)
            if args.dry_run:
                logger.info(f"  [Dry-run] Would set stop on {n} torrents")
            else:
                logger.info(f"  Stop set: {n} torrents")

        # 2. filter (광고 파일 제외)
        logger.info("[2/6] Filter")
        if args.dry_run:
            logger.info("[Dry-run] Would filter all torrents")
        else:
            n = tx_client.filter_existing(filters)
            logger.info(f"  Filtered: {n} torrents")

        # 3. label (메이커/배우 labels)
        logger.info("[3/6] Label")
        if args.dry_run:
            logger.info("[Dry-run] Would label all torrents")
        else:
            n = tx_client.label_existing()
            logger.info(f"  Labeled: {n} torrents")

        # 4. sync (Transmission labels → Jellyfin Tags)
        logger.info("[4/6] Sync Transmission → Jellyfin")
        if args.dry_run:
            logger.info("[Dry-run] Would sync tags")
        else:
            try:
                n = sync_tags(jf_client, tx_client)
                logger.info(f"  Synced: {n} items")
            except JellyfinAuthError as e:
                logger.error(f"  Sync 실패: {e}")
                logger.warning("  Jellyfin API 키 인증 실패로 태그 동기화를 건너뜁니다.")

        # 5. tidy (정크삭제 → Flatten → 파일명정리; refresh는 pipeline 마지막에 일괄)
        logger.info("[5/6] Tidy")
        tidy_run(dry_run=args.dry_run, refresh=False)

        # 6. classify (배우/스튜디오/장르/JPN/FC2/West 분류)
        logger.info("[6/6] Classify")
        classify_run(dry_run=args.dry_run, refresh=False, lookup_jav=args.lookup_jav)

        # 7. Jellyfin 라이브러리 갱신 (tidy+classify 변경 사항을 한 번에 반영)
        if args.dry_run:
            logger.info("[7/8] Jellyfin 갱신: [Dry-run] Would refresh")
        elif args.no_refresh:
            logger.info("[7/8] Jellyfin 갱신 스킵 (--no-refresh)")
        else:
            from .jellyfin import refresh_from_config
            logger.info("[7/8] Jellyfin Library Refresh")
            refresh_from_config(config)

        # 8. Report (전체 상태 리포트 출력)
        logger.info("[8/8] System Report")
        from .report import run as report_run
        report_run()

        logger.info("=== Pipeline Completed ===")

    elif args.command == "report":
        from .report import run as report_run
        report_run()

    elif args.command == "tidy":
        from .tidy import run as tidy_run
        tidy_run(dry_run=args.dry_run)

    elif args.command == "filter":
        from .transmission import TransmissionClient
        from .core import load_config
        config = load_config()
        tx_config = config.get("transmission", {})
        if not tx_config.get("rpc_url"):
            logger.error("transmission.rpc_url not configured")
            return
        filters = tx_config.get("filters", {})
        client = TransmissionClient(
            rpc_url=tx_config["rpc_url"],
            user=tx_config.get("rpc_user"),
            password=tx_config.get("rpc_password"),
            timeout=tx_config.get("timeout", 30)
        )
        logger.info("=== Filter Existing Torrents ===")
        if args.dry_run:
            logger.info("[Dry-run] Would filter all torrents")
        else:
            count = client.filter_existing(filters)
            logger.info(f"=== Filter Completed ({count} torrents filtered) ===")

    elif args.command == "label":
        from .transmission import TransmissionClient
        from .core import load_config
        config = load_config()
        tx_config = config.get("transmission", {})
        if not tx_config.get("rpc_url"):
            logger.error("transmission.rpc_url not configured")
            return
        client = TransmissionClient(
            rpc_url=tx_config["rpc_url"],
            user=tx_config.get("rpc_user"),
            password=tx_config.get("rpc_password"),
            timeout=tx_config.get("timeout", 30)
        )
        logger.info("=== Label Existing Torrents ===")
        if args.dry_run:
            logger.info("[Dry-run] Would label all torrents")
        else:
            count = client.label_existing()
            logger.info(f"=== Label Completed ({count} torrents labeled) ===")

    elif args.command == "search":
        query = args.query or args.query_pos
        if args.from_favorites:
            run_search_favorites(
                source=args.source or "jackett",
                delay=args.delay,
                dry_run=args.dry_run,
                max_downloads=args.max_downloads,
            )
            return
        if not query:
            logger.error("Query is required for search command (e.g. meridian search 'MINAMO' or --query 'MINAMO')")
            sys.exit(1)
        source = args.source or "xxxclub"
        run_search(
            query=query,
            category=args.category,
            source=source,
            auto=args.auto,
            delay=args.delay,
            dry_run=args.dry_run
        )



if __name__ == "__main__":
    main()
