---
type: reference
---

# CLI Options Reference (명령어 및 옵션 명세)

Meridian-X의 모든 서브커맨드와 지원 옵션에 대한 상세 명세서입니다.

---

## 1. 서브커맨드 요약

| 서브커맨드 | 설명 | 주요 플래그 |
| :--- | :--- | :--- |
| `pipeline` | 8단계 큐레이션 파이프라인 일괄 실행 | `--dry-run`, `--no-refresh`, `--lookup-jav` |
| `transmission` | RSS 정기 수집 및 Transmission RPC 큐잉 | `--dry-run`, `--source`, `--max-downloads` |
| `favorite` | 즐겨찾기(token URL) 수동 수집 — RSS 수집과 분리 | `--dry-run` |
| `search` | 키워드 및 즐겨찾기 일괄 검색 후 선별/자동 다운로드 | `--from-favorites`, `--category`, `--indexer`, `--auto`, `--delay`, `--max-downloads`, `--dry-run` |
| `prune` | 멈춘 Transmission 토렌트 정리 (시더 0 또는 무진행) | `--days`, `--min-progress`, `--keep-data`, `--apply` |
| `filter` | 기존 토렌트 광고/정크 파일 일괄 제외 | `--dry-run` |
| `label` | 기존 토렌트 메이커 코드/배우 라벨 자동 설정 | `--dry-run` |
| `sync` | Transmission 라벨 ➔ Jellyfin 태그 동기화 | - |
| `tidy` | SSH 원격 정크 삭제, 폴더 Flatten, 파일명 정리 | `--dry-run` |
| `classify` | SSH 원격 파일 분류 (하이브리드 메타데이터 조회) | `--dry-run`, `--lookup-jav` |
| `actor` | 즐겨찾기 배우 및 별칭 관리 (`data/meridian.db`) | `list`, `add`, `rm`, `--region`, `--alias`, `--purge` |
| `studio` | 등록 스튜디오/라벨 및 별칭 관리 (`data/meridian.db`) | `list`, `add`, `rm`, `--region`, `--alias`, `--replace-aliases` |
| `report` | 스토리지 용량, 이력 대비 실제 잔존율(`retention_stats` 스냅샷 저장) 및 토렌트 상태 리포트 | - |

---

## 2. 상세 옵션 명세

### `pipeline`
```bash
uv run meridian pipeline [OPTIONS]
```
| 옵션 | 설명 | 기본값 |
| :--- | :--- | :--- |
| `--dry-run` | 실제 파일 이동이나 API 변경 없이 결과만 출력 | `False` |
| `--no-refresh` | 파이프라인 완료 후 Jellyfin 라이브러리 갱신 스킵 | `False` |
| `--lookup-jav` | `JPN/` 폴더 내 파일 웹 DB 조회 기반 배우 폴더 2차 분류 활성화 | `True` |

### `transmission`
```bash
uv run meridian transmission [OPTIONS]
```
| 옵션 | 설명 | 기본값 |
| :--- | :--- | :--- |
| `--dry-run` | 실제 전송 없이 수집 대상 항목만 출력 | `False` |
| `--source NAME` | 수집 소스 지정 (`onejav`, `sukebei`, `xxxclub`) | `None` (전체 소스) |
| `--max-downloads N` | 최대 다운로드 수 (전체 소스 합산) | `30` |

### `search`
```bash
uv run meridian search [<QUERY>] [OPTIONS]
```
| 옵션 | 설명 | 기본값 |
| :--- | :--- | :--- |
| `-q`, `--query TEXT` | 검색 키워드 (위치 인자 `<QUERY>` 대신 지정 가능) | `None` |
| `--from-favorites` | 선호 배우(영문 우선·별칭 폴백)·스튜디오 일괄 검색 후 점수순 전송 (`min_score` 미적용) | `False` |
| `--indexer NAME` | 검색할 Jackett 인덱서 (예: `xxxclub`, `sukebeinyaasi`) | `None` (설정값 또는 `all`) |
| `--category CAT` | 검색 카테고리 (Jackett Torznab 카테고리, 예: `6000` = XXX) | `None` |
| `--auto` | 자동 전체 다운로드 모드 (비대화형) | `False` (대화형 선택) |
| `--delay SEC` | 자동/일괄 검색 요청 간격 delay (초) | `5.0` |
| `--max-downloads N` | `--from-favorites` 일괄 검색 시 최대 전송 개수 | `30` |
| `--dry-run` | 실제 다운로드 추가 없이 결과만 확인 | `False` |

### `prune`
```bash
uv run meridian prune [OPTIONS]
```
| 옵션 | 설명 | 기본값 |
| :--- | :--- | :--- |
| `--days N` | 무진행 판정 관찰 기간(일) | `1.0` |
| `--min-progress P` | 관찰 기간 동안 최소 진행량(전체 크기의 %) | `1.0` |
| `--keep-data` | 토렌트 삭제 시 부분 다운로드 파일 유지 | `False` |
| `--apply` | 실제 삭제 실행 (없으면 미리보기) | `False` |
| `--missing-data` | 전용 모드: 완료됐는데 라이브러리에 파일이 없는 토렌트만 다룸 (Transmission에서만 제거, 이력 유지) | `False` |

> 판정 조건: (1) 응답 성공한 트래커의 시더 집계 0이고 연결·송신 피어 0 (10분 유예, 대기 토렌트 포함), 또는 (2) 다운로드 상태이면서 `--days`일간 받은 바이트가 크기의 `--min-progress`% 미만. 정지·대기 토렌트는 (2)에서 제외.

### `classify`
```bash
uv run meridian classify [OPTIONS]
```
| 옵션 | 설명 | 기본값 |
| :--- | :--- | :--- |
| `--dry-run` | 실제 파일 이동 없이 분류 결과 미리보기 | `False` |
| `--lookup-jav` | `JPN/` 폴더 내 파일 웹 DB 조회 기반 배우 폴더 2차 분류 활성화 | `True` |

### `actor` / `studio`
```bash
uv run meridian actor list [--region JPN|WEST]
uv run meridian actor add "<NAME>" --region JPN|WEST [--alias "<ALIAS>" ...]
uv run meridian actor rm "<NAME>" [--purge]

uv run meridian studio list [--region JPN|WEST]
uv run meridian studio add "<NAME>" --region JPN|WEST [--alias "<ALIAS>" ...] [--replace-aliases]
uv run meridian studio rm "<NAME>"
```
