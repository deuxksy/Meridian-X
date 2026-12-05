# Jackett Unified Search Engine Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** `meridian search`를 Jackett 단일 검색 엔진으로 전환하고, magnet 없는 인덱서(`xxxclub`) 결과를 손실 없이 전송하며, 중복 검색 스크래퍼와 `torrentgalaxy`를 제거한다.

**Architecture:** `sources/jackett.py`가 Torznab 파싱(`guid` 기반 ID, `.torrent` 다운로드 링크)과 payload 해석(`magnet`/`metainfo`)을 담당하고, `cli.py`의 두 검색 경로가 공통 필터(FHD 이상, 시더 0 초과)와 공통 전송 헬퍼로 Transmission에 추가한다. RSS 수집(`discover`) 경로는 그대로 두고 검색 전용 코드만 삭제한다.

**Tech Stack:** Python 3.14+, `requests`, `transmission-rpc`, `pytest`.

**Spec:** `docs/superpowers/specs/2026-12-05-jackett-unified-search-refactor-design.md`

## Global Constraints

- `infohash`가 있는 항목의 ID는 기존과 동일하게 `jackett:{infohash.lower()}`.
- magnet 없는 항목: `<guid>`의 `/details/([^/?#]+)` slug → `{indexer}:{slug}`. 실패 시 `{indexer or 'jackett'}:{sha256(guid)[:16]}`.
- `jackett_apikey`가 포함된 `<link>`/`<enclosure url>`은 로그·예외 메시지·ID 재료로 사용 금지.
- RSS(`discover`)·`favorite` 경로와 `sukebei.resolve_magnet()` 유지. `report.py`의 `tgx` 집계 유지.
- 검증: `uv run pytest tests/ -q` 전체 통과.

## Review Focus

1. `.torrent` 다운로드 링크 실패(연결 오류·5xx·비 bencode) → `resolve()`가 `None`, 로그에 `jackett_apikey` 미노출 (Task 1).
2. 이미 받은 xxxclub 항목 → 새 경로에서 `[Downloaded]`로 중복 방지 (Task 2).
3. RPC가 `False`를 반환 → `download_history` 미기록 (Task 2).
4. `sources.jackett`에 `enabled` 키가 없어도 `transmission`이 RSS 대상으로 호출하지 않음 (Task 3).
5. 시더가 0인 항목 → 목록·자동 전송에서 제외 (Task 2).

---

### Task 1: `jackett.py` guid 기반 ID, `.torrent` 링크, `indexer` 인자

**Files:** Modify `src/meridian_x/sources/jackett.py`, Create `tests/test_jackett_download.py`

- [ ] Step 1: `tests/test_jackett_download.py` 작성 — `test_parse_torznab_keeps_hashless_item_with_details_guid`, `test_parse_torznab_hashes_guid_without_details_slug`, `test_parse_torznab_skips_item_without_guid_and_link`, `test_resolve_returns_magnet_from_redirect`, `test_resolve_returns_torrent_bytes`, `test_resolve_prefers_magnet_and_none_without_links`, `test_resolve_failure_returns_none_without_leaking_api_key` (connection/http500/not_torrent), `test_search_indexer_argument_overrides_config`
- [ ] Step 2: RED 확인 — Run: `uv run pytest tests/test_jackett_download.py -q`
- [ ] Step 3: 구현 — `parse_torznab` guid ID·`download_url`(`enclosure url` → `link`), `search(..., indexer=None)`, `resolve()`가 `magnet`/`metainfo` 반환
- [ ] Step 4: GREEN 확인 — Run: `uv run pytest tests/test_jackett_download.py tests/test_jackett.py -q`

### Task 2: `cli.py` 검색 단일화와 전송 통일, `core.format_size`

**Files:** Modify `src/meridian_x/cli.py`, `src/meridian_x/core.py`, `tests/test_jackett.py`, Create `tests/test_search_unified.py`

**Interfaces:**
- `core.format_size(value) -> str` (바이트 숫자 문자열 → `GB`/`MB`/`KB`/`B`, 1024 진법, 소수 2자리, 빈값·0 → `N/A`)
- `cli.run_search(query, category=None, indexer=None, auto=False, delay=5.0, dry_run=False) -> int`
- `cli.run_search_favorites(indexer=None, delay=5.0, dry_run=False, per_query=10, max_downloads=30) -> int`
- `cli._send_to_transmission(client, item, config, tx_config) -> bool`

- [ ] Step 1: 테스트 작성 — `test_format_size_*`, `test_run_search_filters_and_sends_with_magnet`, `test_run_search_sends_torrent_bytes`, `test_run_search_skips_history_when_rpc_fails`, `test_run_search_marks_downloaded`, `test_run_search_listing_shows_indexer_and_size`, `test_search_command_rejects_source_option`, `test_search_command_passes_indexer`. `tests/test_jackett.py`의 favorites 테스트를 `jackett.search` patch 방식으로 교체
- [ ] Step 2: RED 확인 — Run: `uv run pytest tests/test_search_unified.py tests/test_jackett.py -q`
- [ ] Step 3: 구현 — `run_search`/`run_search_favorites` 재작성, `--indexer` 추가, `search`에 `--source` 전달 시 `sys.exit(2)`, 목록에 `[indexer]`·포맷된 용량 출력
- [ ] Step 4: GREEN 확인 — Run: `uv run pytest tests/test_search_unified.py tests/test_jackett.py -q`

### Task 3: 레거시 제거와 RSS 대상 판별

**Files:** Delete `src/meridian_x/sources/torrentgalaxy.py`, `tests/test_torrentgalaxy.py`, `tests/test_xxxclub_search.py` (`test_parse_selection_indices`는 `tests/test_cli.py`로 이전). Modify `src/meridian_x/sources/__init__.py`, `sukebei.py`(`search`만 삭제), `xxxclub.py`(`search`·`resolve_magnet`·검색 전용 헬퍼 삭제), `collect.py`, `tests/test_sukebei.py`, `tests/test_collect.py`, `config/settings.json.example`, `cli.py` help·epilog

- [ ] Step 1: `tests/test_collect.py`에 `test_run_transmission_skips_source_without_discover` 작성 → RED
- [ ] Step 2: `collect.py`에 `hasattr(SOURCES[name], "discover")` 판별 추가 → GREEN
- [ ] Step 3: 레거시 파일·함수·테스트 삭제, 설정 템플릿·help 정리
- [ ] Step 4: Run: `uv run pytest tests/ -q` 전체 통과

### Task 4: 문서·규칙·운영 설정 동기화 및 실환경 검증

**Files:** Modify `docs/okf/reference/cli-options.md`, `docs/okf/reference/configuration.md`, `docs/okf/how-to/cli-usage.md`, `docs/okf/explanation/architecture-and-workflow.md`, `docs/okf/explanation/roadmap.md`, `.ai/RULES.md`, `config/settings.json`(.sops)

- [ ] Step 1: 문서·규칙 갱신 (문서 내 `torrentgalaxy`·`--source sukebei` 검색 예시 정리)
- [ ] Step 2: `config/settings.json`에서 `torrentgalaxy` 블록·`jackett.enabled` 제거 후 `sops` 재암호화
- [ ] Step 3: `uv run meridian search tushy --dry-run` → `xxxclub` 항목 노출과 `GB` 용량 확인
- [ ] Step 4: 미수집 xxxclub tushy 항목 1건(1080p·NBQ·XC·2~6GB) 실제 다운로드 → Transmission 진행 확인
