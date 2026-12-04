# Jackett Primary(BRL-A) + Local Fallback Design

- [배경 및 의도](#배경-및-의도)
- [목표 / 비목표 / 안티목표](#목표--비목표--안티목표)
- [제약 조건](#제약-조건)
- [접근 방식 비교 (Approaches)](#접근-방식-비교-approaches)
- [확정 설계 (Decided How)](#확정-설계-decided-how)
- [구현자 위임 사항](#구현자-위임-사항)

## 배경 및 의도

Jackett 메인 인스턴스를 `brla`(`~/git/247365`)로 이전하면서, `Meridian-X`는 기본으로 `brla` Jackett(`http://brla.bun-bull.ts.net:9117`)을 호출하되 `brla` 또는 Tailscale 장애 시 로컬 Jackett(`http://127.0.0.1:9117`)으로 자동 fallback해야 한다. 또한 로컬 개발·디버깅 시 `settings.json`을 수정하지 않고 로컬 Jackett을 강제 지정해 테스트할 수 있어야 한다.

## 목표 / 비목표 / 안티목표

- **목표 (Goals)**
  - `sources.jackett`에 `fallback_url`(선택), `fallback_api_key`(선택), `probe_timeout`(선택, 기본 `3.0`초) 지원 추가.
  - 첫 호출 시 primary `/health`를 짧은 타임아웃(`probe_timeout`)으로 확인하고, 장애 시 `fallback_url`로 전환해 프로세스 내 고정(sticky failover)한다.
  - 실행 중 primary에서 연결 오류·타임아웃·HTTP 5xx가 발생하면 상태를 fallback으로 전환하고 1회 재시도한다.
  - `JACKETT_URL` 환경변수로 로컬 테스트 엔드포인트를 강제 override한다(지정 시 fallback 비활성).
  - `fallback_url` 미설정 시 기존 단일 `url` 동작과 100% 하위 호환을 유지한다.
- **비목표 (Non-goals)**
  - `brla` Jackett 컨테이너 배포 및 인프라 구성 (`~/git/247365/docs/superpowers/specs/2026-12-04-jackett-brla-design.md` 별도 관리).
  - 3개 이상 멀티 호스트 로드밸런싱 또는 자동 primary 복귀 헬스 폴링(프로세스 단명 CLI이므로 불필요).
  - CLI 공용 `search` 서브커맨드에 Jackett 전용 플래그 추가.
- **안티목표 (Anti-goals)**
  - `meridian search --from-favorites` 대량 검색(100+ 쿼리) 중 `brla` 장애 시 매 쿼리마다 `request_timeout(60s)` 또는 `probe_timeout(3s)`을 반복 대기하는 것.
  - `JACKETT_URL`로 로컬 테스트를 강제 지정했는데 로컬이 꺼져 있다고 몰래 `brla`로 fallback되는 것.
  - HTTP `401`/`403` 인증 오류를 서버 장애로 오인해 조용히 fallback하는 것.
  - API Key를 로그에 평문 출력하는 것.

## 제약 조건

- 엔드포인트 계약(`247365` 설계 확정값):
  - Primary: `http://brla.bun-bull.ts.net:9117`
  - Fallback: `http://127.0.0.1:9117`
  - 양쪽 모두 `GET /health` → HTTP `200` (`{"status":"OK"}`) 지원 확인됨.
- `.ts.net` 호스트는 tailnet 다운 시 DNS는 해석되지만 TCP connect가 hang되므로 짧은 `probe_timeout`(기본 `3.0`초)과 검색 요청의 connect timeout 적용이 필수.
- 기존 `tests/test_jackett.py`의 단일 `url` 기반 테스트가 깨지지 않아야 한다.
- `config/settings.json`은 gitignored이며, 변경 시 `config/settings.json.sops` 재암호화 필요.

## 접근 방식 비교 (Approaches)

| 방식 | 요약 | 트레이드오프 |
| :--- | :--- | :--- |
| **A. `fallback_url` + `/health` 3초 probe + sticky failover + `JACKETT_URL` env (선택)** | 첫 호출 시 `/health` 1회 확인 후 primary/fallback 고정, 런타임 장애 시 1회 fallback 전환. 테스트는 `JACKETT_URL` env로 강제 지정 | 코드량 최소, 기존 설정 100% 호환, CLI 오염 없음, 대량 검색 시 누적 지연 0 |
| B. A + CLI `--local`/`--jackett-url` 플래그 | 옵션 A에 공용 `search` CLI 플래그 추가 | 테스트 가시성 높으나 `jackett` 전용 옵션이 공용 CLI에 노출됨 |
| C. `urls` 배열 순차 시도 (`timeout=(3, 60)`, probe 없음) | 매 요청마다 리스트 순서대로 connect 3s 시도 | 멀티 호스트 확장은 쉽지만 sticky 없으면 `--from-favorites` 130+ 쿼리마다 3초씩 누적 지연(약 6~7분) |

**선택 이유**: CLI 인터페이스를 단순하게 유지(KISS)하면서도, `--from-favorites` 대량 검색에서의 fail-fast와 로컬 테스트 강제 전환 요구를 모두 충족한다.

## 확정 설계 (Decided How)

- **설정 스키마 (`sources.jackett`)**:
  - `url`: primary URL (예: `"http://brla.bun-bull.ts.net:9117"`, 미지정 시 `DEFAULT_URL`)
  - `fallback_url`: 선택 fallback URL (예: `"http://127.0.0.1:9117"`, 기본 `None`)
  - `api_key`: primary(및 기본) API key
  - `fallback_api_key`: 선택 fallback 전용 API key (미지정 시 `api_key` 재사용)
  - `probe_timeout`: 선택 `/health` 프로브 및 connect 타임아웃(초, 기본 `3.0`)
  - `request_timeout`: 기존 유지(기본 `60`초)
- **환경변수 override**:
  - `JACKETT_URL`이 설정(비공백)되어 있으면 해당 URL을 단독으로 사용하며 `/health` probe 및 fallback을 수행하지 않는다.
- **엔드포인트 상태 머신 (`src/meridian_x/sources/jackett.py`)**:
  - 프로세스 내 캐시 `_endpoint_state: dict[tuple[str, str], str]` (`"primary"` 또는 `"fallback"`) + 테스트 격리용 `reset_failover_state()` 제공.
  - `fallback_url`이 없거나 `fallback_url == primary_url`이면 `/health` probe 없이 기존처럼 단일 요청.
  - `fallback_url`이 존재할 때:
    1. 캐시에 없으면 `GET {primary}/health` (`timeout=probe_timeout`) 호출 → HTTP 200이면 `"primary"`, 그 외(예외 또는 non-200)면 경고 로그 후 `"fallback"` 기록.
    2. `"primary"` 상태에서 Torznab `search` 요청(`timeout=(probe_timeout, request_timeout)`)이 `requests.ConnectionError`, `requests.Timeout`, 또는 HTTP `5xx`로 실패하면 경고 로그 후 `"fallback"`으로 전환하고 `fallback_url`로 1회 재시도.
    3. HTTP `4xx`(예: `401`/`403`)는 에러 로그 후 즉시 `[]` 반환(fallback 미수행).
    4. `"fallback"` 상태에서는 바로 `fallback_url` 호출.
- **문서 및 설정 템플릿**:
  - `config/settings.json.example`과 `docs/okf/reference/configuration.md`에 신규 옵션(`fallback_url`, `fallback_api_key`, `probe_timeout`) 및 `JACKETT_URL` 사용법 반영.
  - `config/settings.json` 및 `config/settings.json.sops` 전환은 `247365` `brla` 배포 완료 후 적용.

## 구현자 위임 사항

- 로그 메시지에 URL 호스트만 노출(query string `apikey`가 로그에 찍히지 않도록 기존 `_public_url` 또는 base URL만 로깅).
- `tests/test_jackett.py`의 단위 테스트 구성 및 `autouse` fixture로 `reset_failover_state()` 호출.
- `meridian search` dry-run 스모크 검증 절차.
