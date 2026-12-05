# Stalled Torrent Prune (`meridian prune`) Design

- [배경 및 의도](#배경-및-의도)
- [목표 / 비목표 / 안티목표](#목표--비목표--안티목표)
- [제약 조건](#제약-조건)
- [접근 방식 비교 (Approaches)](#접근-방식-비교-approaches)
- [확정 설계 (Decided How)](#확정-설계-decided-how)
- [구현자 위임 사항](#구현자-위임-사항)

## 배경 및 의도

Transmission 동시 다운로드 슬롯(5개)이 0 KB/s 토렌트에 잡혀, 대기 중인 220개가 며칠간 멈춘 사례가 있었다. Transmission의 stalled 표시(30분 무활동)만으로는 잡히지 않는 유형이 있다. 2026-12-05 실측에서 피어 1~3개가 연결된 토렌트가 `isStalled=False`, `peersSendingToUs=0`, 0 KB/s 상태로 슬롯을 유지했다. 또 Transmission에서 토렌트를 삭제해도 `download_history`에 행이 남아 해당 작품이 다시 수집되지 않는다.

`meridian prune`은 시작했지만 하루 동안 거의 진행이 없는 미완료 토렌트를 찾아내고, 토렌트와 부분 파일을 지운 뒤 이력에는 "정리됨(pruned)" 표시를 남겨 다음 수집 때 다시 받게 한다.

## 목표 / 비목표 / 안티목표

- **목표 (Goals)**
  - "1일간 다운로드 진행이 크기의 1% 미만인 미완료 토렌트"를 판정한다. 판정 근거는 실제로 받은 바이트 증가량이다.
  - 기본 실행은 후보 목록만 보여주고, `--apply`를 명시해야 삭제한다.
  - 삭제 시 Transmission 토렌트와 부분 다운로드 파일을 지운다.
  - `download_history` 행은 삭제하지 않고 `pruned_at`으로 표시해, 이후 RSS·검색 수집에서 skip하지 않고 다시 추가한다.
  - 새로 수집하는 항목은 이력에 infohash를 기록해 토렌트와 이력을 연결한다.
- **비목표 (Non-goals)**
  - 대기열 순서 변경, Transmission 세션 설정(슬롯 수 등) 변경.
  - 시더 0이 아닌 대기 토렌트의 정리.
  - 자동 스케줄링. 실행은 사용자(`mise run prune`)가 한다.
  - 기존 이력 행의 infohash 소급 채움, 재시도 횟수 제한.
- **안티목표 (Anti-goals)**
  - 완료되었거나 시딩 중인 토렌트, 정상적으로 받는 중인 파일을 삭제하는 것.
  - `--apply` 없이 삭제하는 것.
  - 이력 행을 삭제하는 것. 표시만 남긴다.
  - 전송 경로(RSS `transmission`, `favorite`, `search`)의 참/거짓 판정을 바꾸기.

## 제약 조건

- Transmission 4.1.3, transmission-rpc 7.0.11: `Torrent.info_hash`, `Client.remove_torrent(ids, delete_data=False)`.
- `download_history` 스키마는 `(id TEXT, source TEXT, downloaded_at DATETIME)`이며 infohash나 제목이 없다. `jackett:<infohash>` 형식 id만 토렌트와 직접 연결된다.
- `collect.py`는 `db.get_download_history()`를 skip 판정에 쓴다. 표시된 행은 이 결과에서 빠져야 한다.
- 삭제는 되돌릴 수 없다. `.ai/RULES.md`의 외부 시스템 변경 규칙(가능한 dry-run 먼저)을 따른다.
- 검증: `uv run pytest tests/ -q` 전체 통과.

## 접근 방식 비교 (Approaches)

| 방식 | 요약 | 트레이드오프 |
| :--- | :--- | :--- |
| **A. 받은 바이트 스냅샷 비교 (선택)** | `meridian.db`에 토렌트별 `(size, downloaded_ever, seen_at)` 스냅샷을 두고 1일 전 스냅샷 대비 증가량으로 판정 | 테이블이 하나 추가되고 첫 실행은 기준점만 잡는다. Transmission 표시와 무관하게 실제 진행으로 판정한다 |
| B. Transmission 필드만 사용 | `isStalled`, `activityDate`, `peersSendingToUs`, `secondsDownloading` 조합 | 테이블 불필요. 그러나 미세하게 트래픽이 있는 토렌트를 못 잡고 `activityDate`는 업로드에도 갱신된다 |
| C. 대기열에서 정지만 | 삭제 없이 정지해 슬롯을 비움 | 안전하지만 죽은 토렌트가 계속 쌓인다 |

**선택 이유**: 실측 문제(트래픽은 있으나 진행이 없는 슬롯 점유)는 B로 잡을 수 없다. 사용자가 삭제 방식을 선택했으므로 C는 제외한다.

이력 처리는 "행 삭제" 대신 "표시"를 선택했다. id는 `{source}:{id}` 형태로 곳곳에서 키로 쓰이므로 id에 구분자를 넣지 않고 컬럼으로 표시한다.

## 확정 설계 (Decided How)

### 1. 판정 조건

경과는 Transmission에 추가된 뒤 또는 다운로드를 시작한 뒤부터의 시간으로 잰다.

| 경과 | 삭제 조건 | 이유 |
| :--- | :--- | :--- |
| 1일 미만 | 트래커 집계 시더 0 이고 송신 피어 0 (10분 유예 후) | 시더가 없으면 진행률이 99%여도 끝낼 수 없다 |
| 1일 이상 | 위 조건 또는 1일 동안 받은 바이트가 크기의 1% 미만 | 시더가 1~3명으로 집계돼도 80시간째 0%인 사례가 있었다 |

2026-12-05 실측: 시작된 미완료 13개 중 트래커 시더 0이 4개(진행률 0%, 0%, 54%, 82%), 시더 1~3명인데 수십 시간째 0%인 것이 6개였다.

- 시더 0 판정: 마지막 announce가 성공한 트래커가 1개 이상이고 그 집계의 최댓값이 0이며, 연결된 피어와 송신 피어가 모두 0이어야 한다. 연결된 피어가 있으면 순간적으로 송신이 0일 수 있어 즉시 판정하지 않는다. 응답한 트래커가 없으면 알 수 없음으로 두고 판정하지 않는다.
- 시더 0 규칙은 시작 안 된 대기 토렌트에도 적용한다.
- 진행률 규칙은 다운로드 상태인 토렌트에만 적용한다. 정지했거나 대기 중인 토렌트는 받지 않는 것이 정상이다.
- 스냅샷과 현재 크기가 다르면(메타데이터 도착 등) 비교 기준이 다르므로 기준점을 다시 잡는다.
- 현재 진행률은 보호 조건이 아니다.
- 크기가 0인 토렌트(magnet 메타데이터 미수신)는 증가량 0으로 간주한다.
- 옵션: `--days 1`, `--min-progress 1.0`(크기의 %).

### 2. 스냅샷과 판정 순서

`torrent_snapshots(infohash TEXT PRIMARY KEY, size INTEGER NOT NULL, downloaded_ever INTEGER NOT NULL, seen_at TEXT NOT NULL)` 테이블을 `meridian.db`에 추가한다.

시더 0 규칙에 걸리지 않은 미완료·시작됨 토렌트 각각에 대해:

1. 스냅샷이 없으면 현재 값으로 기록한다 (첫 기준점, 이번 실행에서는 후보 아님).
2. 스냅샷 대비 증가량이 임계 이상이면 스냅샷을 현재 값으로 갱신한다 (관찰 기간 다시 시작).
3. 증가량이 임계 미만이고 스냅샷이 `days`일보다 오래됐으면 삭제 후보로 올린다.
4. 그 외(기간이 차지 않음)는 관찰 중으로 두고 스냅샷을 건드리지 않는다.

스냅샷 기록·갱신은 미리보기와 `--apply` 모두에서 수행한다. 후보의 스냅샷은 실제 삭제 때만 지운다.

### 3. 삭제 동작 (`--apply`)

후보마다 다음을 차례로 수행하고 결과를 로그로 남긴다.

1. `remove_torrent(id, delete_data=True)`. `--keep-data`면 `delete_data=False`.
2. `download_history`에서 `id = 'jackett:<infohash>'` 이거나 `infohash` 컬럼이 일치하는 행에 `pruned_at` 시각을 기록한다.
3. `torrent_snapshots`에서 해당 행을 삭제한다.

Transmission 삭제가 실패하면 그 토렌트의 이력 표시·스냅샷 삭제를 하지 않고 다음으로 넘어간다. 단, 오류가 나도 토렌트가 이미 사라졌다면 삭제된 것으로 보고 표시한다.

### 4. 이력과 토렌트 연결, 다시 수집

- `TransmissionClient.add_torrent`·`add_magnet`의 반환값을 `bool`에서 `str | None`(추가된 토렌트의 infohash)으로 바꾼다. 실패 시 `None`이라 기존의 참/거짓 판정은 그대로 성립한다.
- `download_history`에 `infohash TEXT`, `pruned_at TEXT` 컬럼과 infohash 인덱스를 추가한다 (기존 DB는 `ALTER TABLE`로 보강).
- `MeridianDB.add_download_history(torrent_ids, infohash=None)`: 같은 id가 다시 들어오면 `pruned_at`을 `NULL`로 되돌린다. 호출처는 `collect.py`의 전송 2곳과 `cli.py`의 검색 2곳이다. 옛 이력 파일 가져오기(`migrate_history_txt`)는 표시를 해제하지 않는다.
- `get_download_history()`와 `is_downloaded()`는 `pruned_at IS NULL`인 행만 본다. 표시된 항목은 skip 대상이 아니므로 다시 추가되고, 추가되면 표시가 풀린다.
- 시더가 계속 없는 작품은 다시 추가됐다가 하루 뒤 다시 정리될 수 있다.
- 기존 행 중 `jackett:` 접두사가 아니고 `infohash`가 없는 것은 연결할 수 없다. `prune`은 "이력 연결 없음" 건수를 결과에 표시한다.

### 5. CLI

- `meridian prune [--days N] [--min-progress P] [--keep-data] [--apply]`
- `--apply`가 없으면 목록만 출력한다. 전역 `--dry-run`과 조합해도 삭제하지 않는다.
- `mise.toml`에 `prune`(미리보기)과 `prune:apply` 태스크를 등록한다.

### 6. 파일 없는 완료 토렌트 (`--missing-data`)

완료됐는데 라이브러리 트리 어디에도 가장 큰 파일(파일 이름 기준)이 없는 토렌트를 찾는다. 파일이 tidy·classify로 옮겨진 경우는 이름이 남아 있어 대상이 아니다. 이 모드에서는 멈춘 토렌트 판정을 하지 않는다. `--apply`일 때 Transmission에서만 제거하고 이력은 건드리지 않는다. 사용자가 직접 지운 작품은 이력이 "받음"으로 남아 있어야 재수집되지 않기 때문이다.

### 7. 출력 예시

```text
=== Prune: 13 started / 194 never started (excluded) ===
Candidates (1일간 진행 1% 미만): 4
  1. TripForFuck.25.10.21.Mayu...  23.98%  스냅샷 12-04 14:00 (1.2일 전)  증가 0.00%  이력: 표시 예정
  2. PrimalFetish 22 03 11 ...      0.00%  스냅샷 12-04 14:00 (1.2일 전)  증가 0.00%  이력: 연결 없음
Observing (기간 미만): 6   New baseline: 3
(dry-run) --apply 로 삭제합니다.
```

## 구현자 위임 사항

- `prune` 로직의 모듈 위치와 함수 시그니처.
- 스냅샷 시각의 저장 형식(UTC ISO 8601 권장)과 `days` 계산 방식.
- 목록 정렬과 제목·시각 표기 형식.
- `cli-options.md`, `cli-usage.md`, `.ai/RULES.md`의 문서 반영 문구.
