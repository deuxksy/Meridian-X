# Stalled Torrent Prune Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 시작했지만 1일간 진행이 없는 미완료 Transmission 토렌트를 찾아 `--apply` 시 토렌트·부분 파일을 지우고, 이력에는 pruned 표시를 남겨 다시 수집되게 하는 `meridian prune`을 추가한다.

**Architecture:** `meridian.db`의 `torrent_snapshots` 테이블에 토렌트별 `(size, downloaded_ever, seen_at)` 기준점을 두고 `prune.py`가 순수 판정 함수로 후보를 가린 뒤, `--apply`일 때만 Transmission 삭제와 이력 표시를 수행한다. 이력 연결을 위해 `TransmissionClient.add_*`가 infohash를 반환하고 `download_history`에 `infohash`·`pruned_at` 컬럼을 둔다.

**Tech Stack:** Python 3.14+, SQLite, `transmission-rpc`, `pytest`.

**Spec:** `docs/superpowers/specs/2026-12-05-stalled-torrent-prune-design.md`

## Global Constraints

- 기본값: `--days 1`, `--min-progress 1.0`(크기의 %). 현재 진행률은 보호 조건이 아니다. 크기 0은 증가량 0으로 간다.
- 판정 대상: `isFinished == False`. 시더 0 규칙(응답 트래커 최대 시더 0, 송신 피어 0, 10분 유예 후)은 대기 토렌트 포함. 진행률 규칙은 `startDate > 0`인 것만.
- 삭제는 `--apply`를 명시한 경우만. 부분 파일은 기본 삭제, `--keep-data`면 유지.
- 이력 행은 삭제하지 않고 `pruned_at`으로 표시. `get_download_history()`·`is_downloaded()`는 표시된 행을 제외. 재수집(`add_download_history`) 시 표시를 해제.
- `add_torrent`·`add_magnet`은 `str | None`(infohash)을 반환해 기존 참/거짓 판정을 유지.
- Transmission 삭제 실패 시 해당 토렌트의 이력 표시·스냅샷 삭제를 하지 않는다.
- 검증: `uv run pytest tests/ -q` 전체 통과.

## Review Focus

1. Transmission 삭제 RPC가 예외를 던질 때 → 이력 표시·스냅샷 삭제가 일어나지 않고 다음 후보로 진행 (Task 3).
2. `--apply` 없이 실행 → 토렌트 삭제·이력 표시가 전혀 일어나지 않음 (Task 3).
3. 과거에 pruned 표시된 작품이 다시 수집됨 → 표시가 풀려 이후 skip 대상이 됨 (Task 1).
4. `downloadedEver`가 스냅샷보다 줄어든 토렌트(재추가) → 후보로 잘못 판정하지 않고 기준점 갱신 (Task 3).
5. 기존 DB(컬럼 없음)로 최초 실행 → 마이그레이션이 실패 없이 동작 (Task 1).

---

### Task 1: DB — `infohash`·`pruned_at` 컬럼, `torrent_snapshots`, 이력 메서드

**Files:** Modify `src/meridian_x/db.py`, Create `tests/test_prune_db.py`

**Interfaces:**
- `MeridianDB.add_download_history(torrent_ids: Iterable[str], infohash: str | None = None) -> None`
- `MeridianDB.mark_pruned_by_infohash(infohash: str) -> int`
- `MeridianDB.get_torrent_snapshots() -> dict[str, tuple[int, int, str]]`
- `MeridianDB.upsert_torrent_snapshots(rows: Iterable[tuple[str, int, int, str]]) -> None`
- `MeridianDB.delete_torrent_snapshots(infohashes: Iterable[str]) -> None`

- [ ] Step 1: `tests/test_prune_db.py` 작성 — pruned 표시·재수집 해제, 레거시 `jackett:` id 연결, 기존 DB 마이그레이션, 스냅샷 roundtrip
- [ ] Step 2: RED — `uv run pytest tests/test_prune_db.py -q`
- [ ] Step 3: 구현 — 컬럼 마이그레이션(`ALTER TABLE`), UPSERT, 표시·조회 메서드, `torrent_snapshots` 테이블
- [ ] Step 4: GREEN — `uv run pytest tests/test_prune_db.py tests/test_db.py -q`

### Task 2: Transmission 추가 결과의 infohash 반환과 이력 연결

**Files:** Modify `src/meridian_x/transmission.py`, `src/meridian_x/collect.py`, `src/meridian_x/cli.py`, `tests/test_search_unified.py`

- [ ] Step 1: `tests/test_search_unified.py`의 기대값을 infohash 반환·`add_download_history(..., infohash=...)`로 갱신 → RED
- [ ] Step 2: `add_torrent`·`add_magnet`이 `torrent.info_hash` 반환, `_send_to_transmission`이 그대로 전파, `collect.py` 2곳과 `cli.py` 2곳이 infohash를 이력에 기록
- [ ] Step 3: GREEN — `uv run pytest tests/test_search_unified.py tests/test_collect.py tests/test_transmission.py -q`

### Task 3: `prune.py` 판정·실행 모듈과 CLI

**Files:** Create `src/meridian_x/prune.py`, `tests/test_prune.py`. Modify `src/meridian_x/transmission.py`(`remove_torrent`·목록 래퍼), `src/meridian_x/cli.py`

**Interfaces:**
- `prune.classify_torrents(torrents: list[dict], snapshots: dict, now: datetime, days: float, min_progress: float) -> dict` (`candidates`, `observing`, `new_baseline`, `upserts`)
- `prune.run_prune(days: float = 1.0, min_progress: float = 1.0, apply: bool = False, keep_data: bool = False) -> dict`
- `TransmissionClient.remove_torrent(torrent_id: str, delete_data: bool = False) -> None`

- [ ] Step 1: `tests/test_prune.py` 작성 — 판정 분류 5종, 미리보기 무삭제, apply 삭제·표시, 삭제 실패 시 표시 생략, keep-data
- [ ] Step 2: RED — `uv run pytest tests/test_prune.py -q`
- [ ] Step 3: 구현 — 순수 판정 함수, `run_prune`, `--days`·`--min-progress`·`--keep-data`·`--apply` 옵션, `prune` 서브커맨드
- [ ] Step 4: GREEN — `uv run pytest tests/test_prune.py tests/test_cli.py -q`

### Task 4: mise·문서·규칙 동기화와 실환경 미리보기

**Files:** Modify `mise.toml`, `docs/okf/reference/cli-options.md`, `docs/okf/how-to/cli-usage.md`, `.ai/RULES.md`, `README.md`

- [ ] Step 1: `mise.toml`에 `prune`·`prune:apply` 등록, 문서·규칙에 서브커맨드 수(12→13)와 DB 변경 반영
- [ ] Step 2: `uv run meridian prune` 실환경 미리보기 — 후보 0건(첫 기준점)과 시작/미시작 분류 확인
- [ ] Step 3: `uv run pytest tests/ -q` 전체 통과
