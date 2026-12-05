# Jackett 단일 검색 엔진 통합 및 레거시 검색 리팩토링 설계

- [배경 및 의도](#배경-및-의도)
- [목표 / 비목표 / 안티목표](#목표--비목표--안티목표)
- [제약 조건](#제약-조건)
- [접근 방식 비교 (Approaches)](#접근-방식-비교-approaches)
- [확정 설계 (Decided How)](#확정-설계-decided-how)
- [구현자 위임 사항](#구현자-위임-사항)

## 배경 및 의도

`brla` 상시 Jackett + 로컬 sticky failover를 도입하면서 `Meridian-X`는 Torznab 기반 통합 검색 엔진을 갖추게 되었다. 그러나 기존 검색 구조와 결합되면서 다음 문제가 드러났다.

1. **`xxxclub` 결과 전량 유실**: `parse_torznab()`이 `infohash`·`magneturl` 없는 항목을 무조건 버려, `.torrent` 다운로드 링크(`/dl/xxxclub/...`)만 제공하는 Jackett `xxxclub` 인덱서 결과(예: `tushy` 51건)가 전부 누락된다.
2. **기본 소스 및 검색 품질 불일치**: `meridian search` 기본 소스가 여전히 `xxxclub`이고, 단일 검색(`run_search`)에는 FHD 필터·시더 0 제외·용량 단위 포맷이 빠져 있으며, Transmission 전송 시 `add_torrent(magnet)`으로 잘못 호출되어 `download_dir`·`filters`가 적용되지 않는다.
3. **중복 스크래퍼 및 사코드 잔존**: Jackett이 대체하는 `sukebei.search()`·`xxxclub.search()`/`resolve_magnet()`와 도메인 폐기로 비활성화된 `torrentgalaxy.py`(433줄 + 테스트 20개)가 남아 있고, `collect.py`가 `discover()` 유무를 검사하지 않아 `sources.jackett`에 `"enabled": false`를 억지로 유지해야 한다.

이 작업은 `meridian search`를 **Jackett 단일 검색 엔진**으로 통합하고 검색 품질·전송 경로를 일원화한 뒤, 중복 검색 스크래퍼와 `torrentgalaxy`를 제거한다.

## 목표 / 비목표 / 안티목표

- **목표 (Goals)**
  - `jackett.parse_torznab()`과 `jackett.resolve()`가 `magneturl`뿐 아니라 `.torrent` 다운로드 링크(`/dl/...`, HTTP 200 `application/x-bittorrent` 및 302 `Location: magnet:`)를 지원해 `xxxclub` 등 전 인덱서 결과를 손실 없이 수신·전송한다.
  - `meridian search`를 Jackett 단일 검색 엔진으로 통합하고, 특정 인덱서 필터링용 `--indexer`(기본 `all`) 옵션을 제공한다.
  - `run_search`에 기본 FHD 필터(`is_fhd_or_higher`), 시더 0 제외(`seeders > 0`), 사람 친화적 용량 포맷(`GB`/`MB`)을 적용하고, `run_search`와 `run_search_favorites`의 Transmission 전송 경로를 `resolve()` + `add_torrent`/`add_magnet`(`download_dir`, `filters`, 반환값 검증 포함)으로 통일한다.
  - `collect.py`가 `hasattr(SOURCES[name], "discover")`로 RSS 수집 대상을 판별하게 해 `sources.jackett.enabled: false` 의존을 제거한다.
  - `sukebei.search()`, `xxxclub.search()`·`resolve_magnet()`·검색 전용 파서, `torrentgalaxy.py`(+ 전용 테스트)를 제거한다.
  - `config/settings.json.example`, `docs/okf/` 문서, `.ai/RULES.md`를 최신 인터페이스에 맞춰 동기화한다.
- **비목표 (Non-goals)**
  - `meridian transmission` RSS 수집(`onejav`, `sukebei`, `xxxclub`)의 Jackett 이관.
  - `247365` 인프라 수정(`pussytorrents` 인덱서 정리, Jackett API key 재발급은 별도 작업).
  - `report.py`의 과거 DB `tgx:*` 이력 집계 로직 제거.
  - `report.py` JPN/WEST 집계에서 `jackett:<infohash>` ID의 인덱서별 분류 (전체 집계에는 포함, v0.12.0부터 동일한 동작이라 후속 과제).
- **안티목표 (Anti-goals)**
  - Jackett `<link>`·`<enclosure url>`에 포함된 `jackett_apikey=`를 DB ID, 콘솔 출력, 로그, 예외 메시지에 평문 노출하는 것.
  - `meridian transmission` RSS 수집(`onejav`/`sukebei`/`xxxclub`) 또는 `meridian favorite` 동작을 깨뜨리는 것.
  - 기존 사용자 `config/settings.json`에 `"torrentgalaxy": {"enabled": false}`나 `"jackett": {"enabled": false}`가 남아 있어도 실행 실패나 불필요한 경고를 발생시키는 것.
  - `sukebei.resolve()`(RSS 폴백)가 사용하는 `sukebei.resolve_magnet()`을 실수로 삭제하는 것.

## 제약 조건

- 실측 확인(`brla` Jackett `xxxclub` 인덱서):
  - `infohash`·`magneturl` attr 없음, `<guid>`는 상세 URL(`https://xxxclub.to/torrents/details/~...`), `<enclosure url>`/`<link>`는 `http://<jackett>/dl/xxxclub/?jackett_apikey=...`.
  - `GET /dl/xxxclub/...` (`allow_redirects=False`) → HTTP `200`, `Content-Type: application/x-bittorrent`, bencoded `.torrent` 바이트(`b"d..."`).
- 기존 `download_history` 호환: `infohash`가 있는 항목은 기존과 동일하게 `jackett:{infohash.lower()}` ID를 유지해야 중복 방지가 깨지지 않는다.
- `sukebei.py`의 `resolve_magnet()`은 RSS `discover()` → `resolve()` 폴백 경로에서 사용되므로 유지한다.
- `report.py:149`의 `src_counts["tgx"]`는 과거 DB 이력 통계용이므로 유지한다.
- Python 3.14+, 전체 `uv run pytest tests/ -v` 통과 및 신규 코드 `uvx bandit -r src -ll` 이슈 0건 유지.

## 접근 방식 비교 (Approaches)

| 방식 | 요약 | 트레이드오프 |
| :--- | :--- | :--- |
| **A. Jackett 단일 검색 엔진 + `--indexer` + 품질 정리 + 레거시 일괄 제거 (선택)** | `search`는 Jackett만 사용(`--indexer`로 특정 인덱서 필터), `xxxclub` `.torrent` 지원·FHD/시더/용량/전송 통일 후 `sukebei.search`·`xxxclub.search`·`torrentgalaxy.py` 일괄 제거 | `--source`는 RSS 전용, `--indexer`는 Jackett 전용으로 역할이 명확. 기존 `search --source sukebei` 습관은 `--indexer sukebeinyaasi`로 변경됨 |
| B. 내부는 A와 동일, `search --source`를 Jackett 인덱서 별칭으로 매핑 | `search --source sukebei` → `indexer="sukebeinyaasi"` 내부 변환 | 기존 CLI 습관 호환, 그러나 `--source`가 커맨드마다 Python 모듈/Jackett 인덱서 이중 의미를 가짐 |
| C. 2단계 분리(1차 품질·기본값, 2차 레거시 삭제) | 먼저 Jackett 개선만 반영하고 실사용 후 별도 작업으로 삭제 | 롤백 리스크 최소, 그러나 spec·plan·커밋이 두 번으로 분절됨 |

**선택 이유**: Jackett을 단일 검색 엔진으로 확정했으므로 CLI 의미(`--source` vs `--indexer`)와 코드베이스를 한 번에 일관되게 정리한다.

## 확정 설계 (Decided How)

### 1. `src/meridian_x/sources/jackett.py`
- **ID 및 파싱 (`parse_torznab`)**:
  - `infohash`가 있으면 `id = f"jackett:{infohash.lower()}"`.
  - `infohash`가 없고 `<guid>` 텍스트가 있면 `/details/([^/?#]+)` slug를 추출해 `id = f"{indexer}:{slug}"` (xxxclub은 기존 직접 검색의 `xxxclub:{slug}` ID와 동일 → 기존 이력 중복 판정 유지). 추출 실패 시 `id = f"{indexer or 'jackett'}:{sha256(guid)[:16]}"`. (`<link>`는 `jackett_apikey=`를 포함하므로 ID 재료로 절대 사용 금지.)
  - `magnet_url`: `torznab:attr[@name='magneturl']`.
  - `download_url`: `<enclosure url=...>` 우선, 없으면 `<link>` 텍스트.
  - `id`가 없거나 (`magnet_url`과 `download_url` 둘 다 없음)인 항목은 건너뛴다.
- **인덱서 파라미터 (`search`)**:
  - `search(query: str, category: str = "", config: dict | None = None, indexer: str | None = None) -> list[dict]` — 인자 `indexer`가 주어지면 `cfg.get("indexer", DEFAULT_INDEXER)`보다 우선 적용.
- **전송 payload 해석 (`resolve`)**:
  - `magnet_url`이 있으면 `{"type": "magnet", "data": magnet_url}`.
  - 없고 `download_url`이 있으면 `requests.get(download_url, allow_redirects=False, timeout=(probe_timeout, read_timeout))` 호출:
    - `301/302/303/307/308`이고 `Location`이 `magnet:`으로 시작하면 `{"type": "magnet", "data": location}`.
    - `200`이고 `resp.content.startswith(b"d")`이면 `{"type": "metainfo", "data": resp.content}`.
    - 그 외 또는 예외 발생 시 `logger.error`에 `indexer`와 `_error_summary(e)`만 출력하고 `None` 반환(`download_url` 및 `jackett_apikey` 절대 로깅 금지).

### 2. `src/meridian_x/cli.py` (검색 단일화 & 품질·전송 통일)
- **CLI 옵션**:
  - `meridian search`는 Jackett만 사용한다.
  - 신규 옵션 `--indexer INDEXER` (기본 `None` → 설정값 또는 `"all"`, 예: `--indexer xxxclub`, `--indexer sukebeinyaasi`).
  - `--category` 도움말을 Jackett Torznab 카테고리 기준(예: `6000`)으로 갱신.
  - `--source`는 `transmission` 전용(`onejav`, `xxxclub`, `sukebei`). `search` 실행 시 `--source`가 전달되면 명확한 에러 메시지(`search는 Jackett 단일 엔진입니다. 인덱서 지정은 --indexer를 사용하세요.`)를 출력하고 `sys.exit(2)`로 종료.
- **`run_search` 필터링·표시**:
  - `jackett.search(query, category=category, config=config, indexer=indexer)` 호출.
  - 기본 필터: `is_fhd_or_higher(item["title"])` 및 `item.get("seeders", 0) > 0` 통과 항목만 선별 후 `deduplicate_releases()` 적용.
  - 크기 표시: 바이트 숫자 문자열을 `GB`/`MB`로 포맷(예: `2529714183` → `2.36 GB`, `"0"`/빈값 → `"N/A"`).
  - 목록 출력에 인덱서명 표시(예: `[xxxclub]`, `[sukebeinyaasi]`)로 출처 가시성 확보.
- **`run_search_favorites`**:
  - 시그니처를 `run_search_favorites(indexer=None, ...)`로 바꾸고 `jackett.search()`·`jackett.resolve()`를 직접 호출한다. hits 조건에 `seeders > 0`을 추가해 데드 토렌트 자동 전송을 막는다. (구현자 판단으로 확정)
- **Transmission 전송 통일**:
  - `run_search`와 `run_search_favorites`가 공통 전송 헬퍼를 통해 `payload = jackett.resolve(item, config)`를 해석:
    - `payload["type"] == "metainfo"` → `client.add_torrent(payload["data"], download_dir=..., filters=...)`
    - `payload["type"] == "magnet"` → `client.add_magnet(payload["data"], download_dir=..., filters=...)`
  - RPC 반환값이 `True`일 때만 `db.add_download_history([item["id"]])` 기록.

### 3. `src/meridian_x/collect.py` 및 레거시 소스 제거
- `collect.py`: `active_sources` 선별 루프에서 `if not hasattr(SOURCES[name], "discover"): continue` 추가 → `jackett`은 `enabled` 키가 없어도 RSS 수집에서 자동 제외.
- `src/meridian_x/sources/__init__.py`: `torrentgalaxy`, `tgx` 제거 (`SOURCES = {"onejav", "xxxclub", "sukebei", "jackett"}`).
- 삭제 파일:
  - `src/meridian_x/sources/torrentgalaxy.py`
  - `tests/test_torrentgalaxy.py`
  - `tests/test_xxxclub_search.py` (공통 `parse_selection_indices` 테스트는 `tests/test_jackett.py` 또는 `tests/test_cli.py`로 이전)
- 부분 정리:
  - `src/meridian_x/sources/sukebei.py`: `search()` 함수 제거 (`discover`, `resolve`, `resolve_magnet` 유지), `tests/test_sukebei.py`에서 `search` 테스트만 제거.
  - `src/meridian_x/sources/xxxclub.py`: `search()`, `resolve_magnet()` 및 검색 전용 HTML 파싱 헬퍼 제거 (`discover`, `resolve` 유지).
- 설정 및 문서:
  - `config/settings.json.example`: `sources.torrentgalaxy` 블록 제거, `sources.jackett`에서 `"enabled": false` 제거.
  - `docs/okf/reference/cli-options.md`, `docs/okf/reference/configuration.md`, `docs/okf/how-to/cli-usage.md`, `docs/okf/explanation/architecture-and-workflow.md`, `.ai/RULES.md` 동기화.

## 구현자 위임 사항

- 용량 포맷 헬퍼 이름·위치(`core.py` 또는 `cli.py`) 및 소수점 표기(1~2자리, 1024 vs 1000 진법).
- `run_search`·`run_search_favorites` 공통 전송 헬퍼 함수 이름 및 시그니처.
- `tests/test_core.py`의 `tgx` 문자열 픽스처는 순수 스코어링 단위 테스트 데이터이므로 유지 또는 정리 자유 결정.
- `config/settings.json`(gitignored) 및 `config/settings.json.sops`에서 `sources.jackett.enabled`·`sources.torrentgalaxy` 정리는 운영 설정 적용 단계에서 수행.
