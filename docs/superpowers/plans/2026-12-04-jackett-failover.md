# Jackett Primary(BRL-A) + Local Fallback Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** `Meridian-X`의 Jackett 검색 소스가 `brla` primary를 기본으로 사용하고, 장애 시 로컬 `fallback_url`로 자동 sticky failover하며, `JACKETT_URL` 환경변수로 로컬 테스트를 강제 지정할 수 있게 한다.

**Architecture:** `src/meridian_x/sources/jackett.py`에 프로세스 내 상태 캐시(`_endpoint_state`)와 `/health` 사전 프로브(`probe_timeout=3.0s`)를 추가한다. `fallback_url`이 없으면 기존 단일 호출 경로를 유지해 하위 호환을 보장하고, `JACKETT_URL` env 지정 시 probe·fallback을 모두 우회해 결정적인 로컬 테스트를 보장한다.

**Tech Stack:** Python 3.14+, `requests`, `pytest`, `sops` + `age`, `bandit`.

**Spec:** `docs/superpowers/specs/2026-12-04-jackett-failover-design.md`

## Global Constraints

- Primary 계약(`247365` 설계 확정): `http://brla.bun-bull.ts.net:9117`, Fallback: `http://127.0.0.1:9117`, 양쪽 모두 `GET /health` → HTTP `200`.
- `sources.jackett` 신규 선택 키: `fallback_url` (str | None), `fallback_api_key` (str | None), `probe_timeout` (float, 기본 `3.0`).
- `JACKETT_URL` 환경변수(strip 후 비어있지 않음)가 있으면 해당 URL만 단독 사용하고 `/health` probe 및 fallback을 수행하지 않는다.
- `fallback_url` 미설정 또는 정규화 후 `url == fallback_url`이면 `/health` probe를 생략하고 단일 호출한다.
- HTTP `4xx`(예: `401`/`403`)는 fallback 트리거 대상이 아니다(`ConnectionError`, `Timeout`, HTTP `5xx`만 fallback).
- 로그에 `api_key` / `fallback_api_key`가 평문 노출되면 안 된다(base URL까지만 로깅).
- 기존 `tests/test_jackett.py` 테스트는 수정 없이 통과해야 한다.
- 검증 필수: `uv run pytest tests/ -v`, `uvx bandit -r src -ll`.

## Review Focus

- `JACKETT_URL` env 지정 후 로컬 서버가 응답 불가일 때 → `brla`로 몰래 fallback하지 않고 `[]` 반환해야 함 (Task 1).
- Primary `/health` 실패 후 연속 `search()` 2회 호출 → 첫 호출에서만 `/health` 1회 시도, 2회차부터는 sticky로 `/health` 생략 후 바로 `fallback_url` 호출 (Task 1).
- Primary `/health`는 200이었으나 실제 Torznab 검색에서 `ConnectionError`/`Timeout`/HTTP `503` 발생 → 상태를 `"fallback"`으로 전환하고 `fallback_url`로 1회 재시도, 다음 호출도 sticky 유지 (Task 1).
- Primary 검색에서 HTTP `401`/`403` 발생 → fallback하지 않고 `[]` 반환, 에러 로그에 `api_key` 미포함 (Task 1).
- `fallback_api_key`가 별도로 설정된 경우 fallback 요청에 `fallback_api_key`가 전달되고, 미설정 시 `api_key`가 공유됨 (Task 1).

---

## File Structure

- Modify: `src/meridian_x/sources/jackett.py` — `DEFAULT_PROBE_TIMEOUT`, `reset_failover_state()`, `_probe_health()`, `_is_retryable_failure()`, `search()` failover 상태 머신 및 `JACKETT_URL` env override.
- Modify: `tests/test_jackett.py` — `autouse` 상태 초기화 fixture 및 Review Focus 5개 시나리오 + 하위 호환 단위 테스트 추가.
- Modify: `config/settings.json.example:17-21` — `fallback_url`, `probe_timeout` 예시 키 추가.
- Modify: `docs/okf/reference/configuration.md:62-80` — `sources.jackett` 신규 옵션 및 `JACKETT_URL` 문서화.
- Modify (after `247365` deploy): `config/settings.json`, `config/settings.json.sops` — `brla` primary + local fallback 반영 및 sops 재암호화.

---

### Task 1: `sources/jackett.py` Primary+Fallback 상태 머신 및 `JACKETT_URL` Override (TDD)

**Files:**
- Modify: `src/meridian_x/sources/jackett.py:1-84`
- Test: `tests/test_jackett.py`

**Interfaces:**
- Consumes: `config["sources"]["jackett"]` (`url`, `fallback_url`, `api_key`, `fallback_api_key`, `probe_timeout`, `request_timeout`, `indexer`), 환경변수 `JACKETT_URL`.
- Produces:
  - `DEFAULT_PROBE_TIMEOUT: float = 3.0`
  - `reset_failover_state() -> None` (모듈 내 `_endpoint_state.clear()`)
  - `search(query: str, category: str = "", config: dict | None = None) -> list[dict]` (기존 시그니처 유지)

- [ ] **Step 1: `tests/test_jackett.py`에 실패 테스트 작성**

`autouse=True` fixture로 매 테스트 전후 `reset_failover_state()`를 호출하도록 추가하고, 다음 7개 테스트를 작성한다:
1. `test_search_probes_primary_once_and_caches_healthy`: `url` + `fallback_url` 설정 시 첫 `search()`에서 `GET {primary}/health` 1회 + primary Torznab 1회 호출, 두 번째 `search()`에서는 `/health` 없이 primary Torznab만 호출(`mock_get.call_count == 3`).
2. `test_search_falls_back_sticky_when_health_fails`: `/health`가 `requests.ConnectionError` 또는 HTTP `503` 반환 시 경고 로그 후 `fallback_url` 호출; 두 번째 `search()`는 `/health` 생략하고 바로 `fallback_url` 호출.
3. `test_search_falls_back_on_runtime_5xx_or_connection_error`: `/health`는 200이었으나 첫 Torznab 요청이 HTTP `503` (또는 `requests.Timeout`) 반환 시 `fallback_url`로 1회 재시도해 결과를 반환하고, 이후 호출은 sticky로 `fallback_url` 직행.
4. `test_search_does_not_fallback_on_401_and_redacts_api_key`: Primary Torznab이 HTTP `401` 반환 시 `fallback_url`을 호출하지 않고 `[]` 반환, `caplog.text`에 `api_key` 문자열이 포함되지 않음.
5. `test_search_uses_fallback_api_key_when_configured`: `fallback_api_key` 설정 시 fallback 요청의 `params["apikey"] == fallback_api_key`, 미설정 시 `api_key` 공유.
6. `test_search_env_override_disables_fallback`: `monkeypatch.setenv("JACKETT_URL", "http://127.0.0.1:9117/")` 설정 시 `/health` probe 없이 env URL만 호출하며, env URL이 `ConnectionError`를 내도 `url`/`fallback_url`로 넘어가지 않고 `[]` 반환.
7. `test_search_skips_probe_when_fallback_same_as_primary`: `fallback_url`이 `url`과 동일(trailing slash 포함)하면 `/health` 없이 단일 요청.

- [ ] **Step 2: 테스트 실행해 실패 확인**

Run: `uv run pytest tests/test_jackett.py -v`
Expected: FAIL (`ImportError: cannot import name 'reset_failover_state'` 등).

- [ ] **Step 3: `src/meridian_x/sources/jackett.py` 구현**

모듈 수준에 다음을 구현한다:
- `DEFAULT_PROBE_TIMEOUT = 3.0`
- `_endpoint_state: dict[tuple[str, str], str] = {}`
- `reset_failover_state() -> None`: `_endpoint_state.clear()`.
- `_probe_health(base_url: str, timeout: float) -> bool`: `requests.get(f"{base_url}/health", timeout=timeout)` 호출, `resp.status_code == 200`이면 `True`, 그 외 상태코드나 `requests.RequestException`은 `False`.
- `_fetch_torznab(base_url: str, api_key: str, indexer: str, params: dict, timeout: tuple[float, float]) -> str`: Torznab endpoint `GET` 호출 후 `raise_for_status()` 및 `response.text` 반환.
- `_is_failover_error(exc: Exception) -> bool`: `isinstance(exc, (requests.ConnectionError, requests.Timeout))` 또는 (`isinstance(exc, requests.HTTPError)` 이고 `exc.response is not None and exc.response.status_code >= 500`).
- `search(query, category="", config=None)`:
  1. `env_url = os.environ.get("JACKETT_URL", "").strip().rstrip("/")` 확인. 존재 시 `(env_url, api_key)` 단일 호출(에러 시 `base_url`만 로깅하고 `[]`).
  2. `primary = cfg.get("url", DEFAULT_URL).rstrip("/")`, `fallback = (cfg.get("fallback_url") or "").strip().rstrip("/")`.
  3. `not fallback or fallback == primary`이면 기존처럼 단일 요청(`timeout=(probe_timeout, read_timeout)` 또는 단일 `read_timeout` — 기존 테스트 `test_search_calls_torznab_endpoint`는 timeout 인자 미검사).
  4. `fallback`이 다르면 `key = (primary, fallback)`:
     - `state = _endpoint_state.get(key)`:
       - `None`이면 `_probe_health(primary, probe_timeout)` 결과로 `"primary"` 또는 `"fallback"` 기록(실패 시 warning 로그).
     - `state == "fallback"`이면 `(fallback, fallback_key)` 호출.
     - `state == "primary"`이면 `(primary, api_key)` 호출 → `_is_failover_error(e)` 발생 시 warning 로그 + `_endpoint_state[key] = "fallback"` + `(fallback, fallback_key)` 1회 재시도; 그 외(`4xx` 등)는 error 로그(키 마스킹, `base_url`과 status/메시지만 기록) 후 `[]`.
  5. 모든 로그에서 `params`(특히 `apikey`)나 전체 query URL이 출력되지 않도록 주의(`exc` 문자열에 `apikey=`가 들어갈 수 있는 `HTTPError`는 `status_code` + `base_url`만 로깅).

- [ ] **Step 4: 테스트 및 보안 정적 분석 통과 확인**

Run:

```bash
uv run pytest tests/test_jackett.py -v
uvx bandit -r src/meridian_x/sources/jackett.py -ll
```

Expected: 모든 `tests/test_jackett.py` 테스트 PASS, `bandit` High/Medium 이슈 0건.

- [ ] **Step 5: 커밋 (사용자 승인 후)**

```bash
git add src/meridian_x/sources/jackett.py tests/test_jackett.py
git commit -m "feat(jackett): brla primary + local fallback 및 JACKETT_URL override 추가"
```

---

### Task 2: 설정 템플릿(`settings.json.example`) 및 레퍼런스 문서 갱신

**Files:**
- Modify: `config/settings.json.example:17-21`
- Modify: `docs/okf/reference/configuration.md:62-80`

**Interfaces:**
- Consumes: Task 1에서 추가된 `sources.jackett` 설정 키(`fallback_url`, `fallback_api_key`, `probe_timeout`)와 `JACKETT_URL` 환경변수.
- Produces: 최신 설정 템플릿과 Diátaxis Reference 문서.

- [ ] **Step 1: `config/settings.json.example`의 `sources.jackett` 블록 갱신**

```json
    "jackett": {
      "enabled": false,
      "url": "http://brla.bun-bull.ts.net:9117",
      "fallback_url": "http://127.0.0.1:9117",
      "api_key": "YOUR_JACKETT_API_KEY",
      "probe_timeout": 3.0
    },
```

- [ ] **Step 2: `docs/okf/reference/configuration.md`의 Jackett 섹션 갱신**

`sources.jackett` JSON 예시를 `settings.json.example`과 동기화하고, 아래 설명 블록에 다음을 간결히 명시한다:
- `url`(primary, 예: `brla` tailnet), `fallback_url`(장애 시 자동 sticky fallback), `fallback_api_key`(선택, 미지정 시 `api_key` 공유), `probe_timeout`(기본 `3.0`초).
- 로컬 강제 테스트: `JACKETT_URL=http://127.0.0.1:9117 uv run meridian search "<query>" --source jackett --dry-run` (지정 시 fallback 비활성).

- [ ] **Step 3: JSON 유효성 및 전체 테스트·보안 회귀 검증**

Run:

```bash
python3 -c "import json; d=json.load(open('config/settings.json.example')); assert 'fallback_url' in d['sources']['jackett']; print('example JSON OK')"
uv run pytest tests/ -v
uvx bandit -r src -ll
```

Expected: `example JSON OK`, 전체 pytest PASS, `bandit` 이슈 0건.

- [ ] **Step 4: 커밋 (사용자 승인 후)**

```bash
git add config/settings.json.example docs/okf/reference/configuration.md
git commit -m "docs(jackett): fallback_url 및 JACKETT_URL 설정 템플릿·레퍼런스 반영"
```

---

### Task 3: 운영 `settings.json` 전환 및 실환경 스모크 검증 (`247365` 배포 완료 후)

**Files:**
- Modify: `config/settings.json` (gitignored)
- Modify: `config/settings.json.sops` (SOPS 암호화 추적본)

**Interfaces:**
- Consumes: `247365` Task 3 완료로 기동된 `http://brla.bun-bull.ts.net:9117` 및 로컬 `http://127.0.0.1:9117`.
- Produces: `brla` primary + local fallback으로 전환된 실제 설정 및 암호화 추적본.

- [ ] **Step 1: `config/settings.json`의 `sources.jackett` 갱신 및 `settings.json.sops` 재암호화**

`sources.jackett.url`을 `"http://brla.bun-bull.ts.net:9117"`, `sources.jackett.fallback_url`을 `"http://127.0.0.1:9117"`로 갱신하고 암호화 추적본을 동기화한다:

```bash
sops --encrypt --input-type binary --output-type binary config/settings.json > config/settings.json.sops
```

- [ ] **Step 2: 실환경 `--dry-run` 스모크 테스트 (primary / local override / failover)**

Run:

```bash
# 1) primary(brla) 정상 동작 확인
uv run meridian search "MINAMO" --source jackett --dry-run

# 2) 로컬 강제 테스트 확인
JACKETT_URL=http://127.0.0.1:9117 uv run meridian search "MINAMO" --source jackett --dry-run
```

Expected: 두 명령 모두 결과 출력 및 에러 없음(dry-run이므로 Transmission 전송 없음).

- [ ] **Step 3: 암호화 추적본 커밋 (사용자 승인 후)**

```bash
git add config/settings.json.sops
git commit -m "chore(config): jackett primary를 brla로 전환하고 local fallback 추가"
```
