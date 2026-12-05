# Meridian-X Common Agent Rules (Single Source of Truth)

프라이빗 미디어 컬렉션 자동 수집, 정리, 분류, 메타데이터 및 Jellyfin 동기화 자동화 스위트. 모든 AI runtime은 이 파일을 공통 프로젝트 instruction의 기준으로 사용한다.

웹 화보 및 단축링크 우회/직링크 추출은 자매 프로젝트 `Vesper-X`로 분리 관리한다.

## Commands

```bash
# Setup
uv sync
cp config/settings.json.example config/settings.json
# 또는 sops 추적본 복원
sops --decrypt --input-type binary --output-type binary config/settings.json.sops > config/settings.json
# settings.json 변경 후 암호화 추적본 갱신
sops --encrypt --input-type binary --output-type binary config/settings.json > config/settings.json.sops

# Tests
uv run pytest tests/ -v

# Security / Static Analysis (CI 동일; mise run audit 동일)
uvx bandit -r src -ll
uvx pip-audit -r requirements.txt

# 의존성 업그레이드 시 requirements.txt 동기화 (CI pip-audit / Dependabot 스캔 대상)
uv pip compile --upgrade pyproject.toml -o requirements.txt
```

## Architecture

프로젝트 구조는 `README.md` 또는 `docs/okf/explanation/architecture-and-workflow.md`([아키텍처 & 워크플로우](../docs/okf/explanation/architecture-and-workflow.md)) 참조.

## Configuration

- `pyproject.toml`: Python 3.14+, hatchling build, `meridian` console script.
- `mise.toml`: 프로젝트 전체 CLI(`meridian` 13개) 및 개발·운영 태스크(`setup`, `test`, `audit`, `actor:*`, `studio:*`, `*:dry`, `prune`, `prune:apply`, `sops:encrypt`, `sops:decrypt`, `deps:compile`, `d1:list`, `d1:pull`, `d1:push`) 진입점 (`mise tasks`로 조회).
- `config/settings.json`: 메인 설정. gitignored. 최상위 `proxy`(gluetun HTTP proxy URL)는 전 소스 fetch 우회에 사용한다.
- `config/settings.json.example`: 설정 템플릿.
- `config/settings.json.sops`: sops+age 암호화 추적본.
- `~/.config/meridian-x/credentials.json`: 선택 사용자 인증 override (XDG). `load_config()`가 deep merge로 우선 적용한다.
- `~/.config/meridian-x/d1-sync.toml`: 선택 Cloudflare D1 백업/복원 설정 (`mise run d1:push` / `d1:pull`에서 사용).
- `.env`: 선택 환경변수. gitignored. API key/토큰 평문 커밋 금지.
- `data/meridian.db`: SQLite 저장소. `download_history`, `jav_metadata`, `west_metadata`, `actresses` (`is_favorite` 즐겨찾기·`aliases` 별칭 포함), `studios` (등록 스튜디오/라벨·`aliases`), `retention_stats`, `torrent_snapshots` 테이블 사용. `download_history`는 `infohash`(Transmission 연결)와 `pruned_at`(정리 표시) 컬럼을 갖는다. 선호 배우·별칭·스튜디오는 `settings.json`이 아닌 `meridian.db`가 단일 원본이며 `meridian actor` / `meridian studio` CLI로 관리한다.
- 메타데이터 조회는 `db_path`가 없으면 `data/jav_metadata_cache.db`와 `data/stashdb_metadata_cache.db`를 사용한다. 캐시 경로 설정에 따라 경로가 달라질 수 있다.

## Key Patterns

- **Config 로딩**: `meridian_x.core.load_config()` 사용.
- **History 관리**: `MeridianDB`가 `{source}:{id}` 형식으로 중복 수집을 방지한다. `pruned_at`이 표시된 행은 skip 대상에서 빠지고, 같은 id가 다시 수집되면 표시가 풀린다.
- **Transmission RPC**: `TransmissionClient`가 add/filter/label/stop-after-download 흐름을 관리한다. `add_torrent`·`add_magnet`는 성공 시 infohash(`str`), 실패 시 `None`을 반환하고 호출처가 이를 이력에 기록한다.
- **멈춘 토렌트 정리 (`prune`)**: 미완료 토렌트 중 (1) 응답 성공한 트래커의 시더 집계가 0이고 연결·송신 피어가 0인 것(10분 유예, 대기 토렌트 포함) 또는 (2) 다운로드 상태이면서 1일 전 스냅샷 대비 받은 바이트가 크기의 1% 미만인 것을 후보로 올린다. 정지·대기 토렌트는 무진행 판정에서 뺀다. 기본은 미리보기고 `--apply`일 때만 토렌트·부분 파일을 지우고 이력에는 `pruned_at`을 표시한다(행은 삭제하지 않음). `--missing-data`는 전용 모드로, 완료됐는데 라이브러리 어디에도 가장 큰 파일이 없는 토렌트만 찾아 Transmission에서 제거한다(멈춘 토렌트 판정은 하지 않음). 사용자가 직접 지운 작품이 재수집되지 않도록 이력은 그대로 둔다.
- **Pipeline 순서**: `stop → filter → label → sync → tidy → classify → Jellyfin refresh → report`.
- **tidy → classify 순서 유지**: tidy가 루트 단일·다중 영상 폴더와 `FC2/` 내 미지정 하위 폴더를 평탄화 및 광고 접두사 정리한 뒤, classify가 배우/스튜디오/장르/JPN/FC2/West로 분류한다(유효 영상 없는 빈·소용량 폴더는 이동 제외). 배우 폴더명은 영문(`First Last`)을 표준으로 하고 선호 배우·한자/가나 별칭(`actresses.is_favorite`, `aliases`) 및 스튜디오(`studios`)는 `data/meridian.db`에서 조회한다. 폴더 분류 시 `Actors/`로 가는 폴더만 폴더째 이동하고, 그 외 목적지(`West`, `JPN`, 스튜디오 폴더)는 릴리스 폴더의 영상만 바로 배치하고 `.nfo`·이미지는 폴더와 함께 지운다(보조 메타데이터는 관리 대상이 아니다). 같은 이름이 이미 있으면 내용이 같을 때만 합치고, 다르면 폴더를 보존한다.
- **JAV 메타데이터**: JavBus/Jav321 → OneJAV 순서로 필드 단위 병합 후 DB 캐시 (FC2 제외).
- **West 메타데이터**: StashDB GraphQL API 조회 후 배우/스튜디오/태그를 Jellyfin 및 분류에 사용.
- **화질 필터링 & 취향 스코어링**: RSS/검색 소스는 `is_fhd_or_higher()` 및 `deduplicate_releases()`로 FHD(1080p) 및 `WRB`/`XC`를 선별한 뒤, `run_transmission()`에서 전 소스 후보를 `score_taste()`(`retention_stats` 잔존 스냅샷 + 캐시 메타데이터 + 등록 배우/스튜디오/프리픽스)로 글로벌 정렬하고 `collection.scoring.min_score` 미만은 스킵한다. 단, 사용자 명시 조건인 `meridian favorite`는 필터·스코어링 없이 무조건 수집하며, `meridian search`(`--from-favorites` 포함)도 `min_score` 컷오프를 적용하지 않는다.
- **즐겨찾기 수집 & 통합 검색**: `meridian favorite`는 `discover_favorite()` 보유 소스의 `favorite_url`(token URL)만 수동 수집하며 `transmission`(RSS) 수집과 분리돼 있다. `meridian search`는 Jackett 단일 엔진이다(`--indexer`로 특정 인덱서 지정, `--source`는 `transmission` 전용). 키워드 및 선호 배우·스튜디오 일괄 검색(`--from-favorites`, 영문명 우선·미매칭 시 별칭 폴백) 모두 이 엔진을 사용한다.
- **Jackett primary/fallback**: `sources.jackett.url`(brla tailnet)이 primary, `fallback_url`(로컬)이 장애 시 대체다. 첫 호출에 `/health`를 `probe_timeout`(기본 `3.0`초)으로 1회 확인해 프로세스 내 고정(sticky)하고, 실행 중 연결 오류·`Timeout`·HTTP 5xx는 1회만 fallback 재시도한다. HTTP 4xx는 전환하지 않는다. `JACKETT_URL` 환경변수를 지정하면 probe·fallback 없이 그 URL만 단독 사용한다(로컬 테스트용). 검색 결과는 FHD 이상·시더 0 초과만 선별한다. `<link>`·`<enclosure url>`에는 `jackett_apikey=`가 평문으로 포함되어 있어 로그·예외 메시지·ID에 쓰지 않는다.
- **원격 SSH 및 프록시 실행**: `meridian_x.remote` 모듈(`run_remote_ssh`, `fetch_remote_curl`, `get_proxies`, `fetch_via_proxy`, `download_via_proxy`, `fetch_via_flaresolverr`)이 원격 SSH 실행과 사이트 접속 우회를 일원화 관리한다. 소스 fetch는 `proxy(brla gluetun) → lt SSH curl → 직접` 순서로 시도한다.
- **문서 구조**: README와 문서 구조는 `docs/README.md`의 Diátaxis 인덱스를 기준으로 유지한다.
- **mise 태스크 동기화**: CLI에 있는 모든 명령은 `mise.toml`의 `[tasks.*]`에 등록되어 있어야 한다. 대상은 서브커맨드 전부, 하위 명령(`actor`·`studio`의 `list`·`add`·`rm`), `--dry-run`을 지원하는 명령의 미리보기(`*:dry`), 특수 실행(`prune:apply`)이다. 명령·플래그·개발·운영 스크립트를 추가하거나 바꾸면 같은 변경에서 태스크와 설명을 함께 갱신하고 `mise tasks`로 확인한다. 인자가 필요한 태스크는 설명에 `mise run <task> -- <인자>` 사용법을 적는다.

## Verification

- 변경 후 우선 관련 테스트를 좁게 실행하고, 필요하면 전체 회귀를 실행한다.
- 원격/외부 시스템 변경(`transmission`, `favorite`, `search`, `tidy`, `classify`, `pipeline` 등) 전에는 가능한 `--dry-run`을 먼저 사용하며, 승인 프롬프트가 없는 비대화형(headless) 실행에서는 `--dry-run` 결과만 제시하고 실제 실행은 사용자 명령을 기다린다.

## Gotchas

- `config/settings.json`이 없으면 실행 시 `FileNotFoundError`가 발생한다.
- Transmission RPC는 생성 시점에 세션 핸드셰이크를 수행한다. tailnet 장애는 `_probe_reachable`(3초 TCP 체크)로 조기 감지하고, 디스크 간(`/mnt/data2` → `/mnt/data1`) 완료 파일 이동 중 데몬 I/O 블로킹을 견디도록 RPC `timeout`은 기본 `30`초를 사용한다.
- `filter`/`label --dry-run`은 영향 항목 상세를 나열하지 않고 요약만 출력한다.
- 모든 meridian 명령은 import 시점에 `logs/YYMMDD/hhmmss.log`를 생성할 수 있다.
- Jellyfin 204 응답은 body가 없다. REST helper에서 content 존재 여부를 확인해야 한다.
- heritage 서버는 unprivileged LXC 권한 매핑 때문에 반드시 `media` UID 1000 계정으로 SSH 조작한다.
- Jellyfin은 기동 시 시스템 디스크(`/config/data`) 여유 공간이 2GiB 미만이면 시작을 중단(Caddy 502 유발)하므로, `metadata`/`cache`/`/tmp/jellyfin`은 `/mnt/data2/torrent/jellyfin`으로 분리 마운트한다.
- `sukebei`는 KR 차단 회피를 위해 최상위 `proxy`(brla gluetun, Surfshark Singapore egress) 우선, 실패 시 `sources.<name>.remote.ssh_alias: "lt"` 원격 curl 폴백으로 fetch한다. Sukebei RSS는 `https://sukebei.nyaa.si/xmlns/nyaa` 네임스페이스를 쓰며 `<link>`는 `.torrent`, `<guid>`가 `/view/<id>`다.
- `onejav.com`은 KR 차단목록 등재 + 사이트 전체 Cloudflare JS challenge(`cf-mitigated: challenge`, 403)로 `requests`/`curl`은 IP와 무관하게 막힌다. RSS·페이지는 최상위 `flaresolverr`(brla 컨테이너, `proxy: http://gluetun:8888`)로 받고, `.torrent`는 발급된 `cf_clearance`+UA로 gluetun `proxy` 다운로드한다. `cf_clearance`는 egress IP·UA 바인딩이라 두 경로가 같은 gluetun을 써야 한다.
- FlareSolverr는 RSS를 Chromium XML viewer의 HTML-escape된 `<pre>`로 감싸 반환하므로 `html.unescape()` 후 파싱한다.
- Surfshark exit 노드는 Singapore로 고정한다. Japan exit IP는 onejav가 503으로 거부한다.
- 원격 curl 실패 시 `-s` 플래그가 에러를 삼켜 "empty output"처럼 보인다. 디버깅은 `curl -sS -v`로 한다(error 35 = TLS reset).
- `.ts.net` 호스트는 tailnet 다운 시 DNS는 해석되지만 TCP connect가 hang된다. `requests`는 `timeout=(connect, read)` 튜플로 connect를 짧게(3초) 분리한다.
- `torrentgalaxy` 소스와 `sukebei.search`·`xxxclub.search`는 Jackett 단일 엔진으로 대체되어 제거됐다. magnet 없는 인덱서(`xxxclub`) 항목은 `{indexer}:{slug}` ID와 `.torrent` 다운로드 링크(`resolve()`가 `metainfo`로 반환)로 전송한다.
- tidy shell script 테스트는 `_build_*_script()` 빌더를 로컬 `bash -c`로 검증한다.
- macOS 기본 APFS는 case-insensitive일 수 있어 case-dup 테스트가 skip될 수 있다.

## Roadmap

향후 계획: `docs/okf/explanation/roadmap.md` ([ROADMAP.md](../docs/okf/explanation/roadmap.md))
