---
type: explanation
---

# Meridian-X Roadmap

미디어 컬렉션 자동화 큐레이션 도구 (`RSS 수집` → `정제` → `메타데이터 조회` → `분류` → `Jellyfin 동기화`)

---

## 📌 Milestone Overview

| Version | Status | Milestone Highlights | Design Specs / Plans |
| :--- | :---: | :--- | :--- |
| **v0.1** | ✅ Done | Core Pipeline & Transmission RPC 전송 | `2026-06-08-transmission-rpc-integration` |
| **v0.2** | ✅ Done | Multi-Source (OneJAV / XXXClub) & SOPS/Age 암호화 | `2026-06-08-multi-source-architecture`<br>`2026-07-26-sops-age-encryption` |
| **v0.3** | ✅ Done | JAV 하이브리드 메타데이터 엔진 (FANZA + JavBus + OneJAV) & Jellyfin 태그 동기화 | `2026-08-09-jpn-classification-and-metadata` |
| **v0.4** | ✅ Done | West 미디어 StashDB GraphQL 연동 & 배우/스튜디오 분류 | `2026-08-09-stashdb-west-classification-and-metadata` |
| **v0.5** | ✅ Done | SQLite3 데이터베이스 (`meridian.db`) 통합 & 레거시 캐시 마이그레이션 | `2026-08-09-sqlite-metadata-store` |
| **v0.6** | ✅ Done | Sukebei & TorrentGalaxy 4대 소스 통합, 다중 미러 복원력 & 원격 프록시 우회 | `2026-08-20-sukebei-source`<br>`2026-08-20-torrentgalaxy-source` |
| **v0.7** | ✅ Done | 엄격한 FHD/4K 화질 필터링, 안정 릴 그룹(WRB/XC) 우선순위 선별 & URL Resolver 독립 프로젝트(Vesper-X) 분리 | - |
| **v0.9** | ✅ Done | OneJAV FlareSolverr 연동, 즐겨찾기(`meridian favorite`) 분리 & XDG `credentials.json` 지원 | `2026-11-14-onejav-favorite-and-cleanup` |
| **v0.10** | ✅ Done | 잔존율 리포트(`retention_stats`), 메타데이터 캐시 연동 글로벌 취향 스코어링(`score_taste`), 영문 배우 표준화(`artist_aliases`) | `2026-11-25-taste-scoring-design` |
| **v0.11** | ✅ Done | DB 기반 선호 배우·스튜디오 관리(`meridian actor`/`studio`), Python 3.14 전환 & Cloudflare D1 수동 동기화 | `2026-11-29-db-managed-favorites` |
| **v0.12** | ✅ Done | Jackett Torznab 통합·즐겨찾기 일괄 검색(`--from-favorites`), `brla` primary + local sticky failover 및 `JACKETT_URL` override | `2026-12-03-jackett-favorites-search-design`<br>`2026-12-04-jackett-failover-design` |
| **v0.13** | 🛠️ In Progress | Jackett 단일 검색 엔진(`--indexer`, `xxxclub` `.torrent` 지원), 멈춘 토렌트 정리(`meridian prune`), 분류 시 `Actors` 외 폴더 내용물 배치 | `2026-12-05-jackett-unified-search-refactor-design`<br>`2026-12-05-stalled-torrent-prune-design` |
| **v1.0** | 🛠️ Planned | Dry-Run 상세 미리보기 강화 | - |

---

## 🚀 Completed Milestones

### 1. Core Pipeline & Transmission RPC (v0.1)

- [x] **Transmission RPC 클라이언트**: `transmission-rpc` 기반 토렌트 추가, paused 제어, labels, file-unwanted 필터 통합 (`transmission.py`)
- [x] **원격 정리 및 분류 (SSH)**: `tidy` (정크 삭제, Flatten, 대소문자 중복 통합) & `classify` (하이브리드 SSH mv 분류)
- [x] **시스템 리포트**: 디스크 사용량 및 Transmission 토렌트 상태 조회 (`report.py`)

### 2. Multi-Source Architecture & Security (v0.2)

- [x] **Multi-Source 오케스트레이터**: `sources/` 모듈 분리 (`onejav.py`, `xxxclub.py`), CLI `--source` 플래그 지원
- [x] **Cloudflare 우회 (SSH Alias)**: 원격 SSH `lt` 커맨드 경유로 OneJAV 페이지 및 `.torrent` 바이너리 수집
- [x] **XXXClub Magnet 추출 및 필터**: Magnet 링크 직접 파싱 및 화이트리스트 셋 필터링
- [x] **SOPS + Age 설정 암호화**: `settings.json.sops` 암호화 추적 및 `core.load_config()` 자동 복호화 지원

### 3. JAV Multi-Tier Metadata Engine (v0.3)

- [x] **필드 단위 병합 Resolver (`jav_metadata.py`)**:
  - 1차: FANZA API (공식 타이틀, 배우, 메이커, 장르)
  - 2차: JavBus / Jav321 Web DB (SSH Lookup)
  - 3차: OneJAV SSH Lookup Fallback
- [x] **자동 폴더 분류 연동**: 품번 조회 결과에 따라 `Actors/{배우명}/` 1차 우선순위 이동, 미조회 시 스튜디오/장르/`JPN/` 이동
- [x] **Jellyfin Metadata & Tag Sync**: Jellyfin REST API를 경유하여 JAV 메타데이터(Studios, Genres, People, Tags) 자동 업데이트 (`jellyfin.py`)

### 4. West Media StashDB Metadata Engine (v0.4)

- [x] **StashDB GraphQL API Resolver (`west_metadata.py`)**:
  - 파일명 불필요 키워드/해상도/날짜 태그 정제 (`clean_search_term`)
  - StashDB `queryScenes` GraphQL API 메타데이터 (Performers, Studio, Tags, Title, Date) 수집
- [x] **West 분류 및 Jellyfin 동기화**: `Actors/{배우명}/` 및 `{스튜디오명}/` 라우팅, Jellyfin Performers/Studio/Tags 동기화

### 5. SQLite3 Infrastructure & Cache Integration (v0.5)

- [x] **SQLite3 저장소 (`meridian.db`)**: `MeridianDB` DAO 구축, WAL 모드 적용 (`PRAGMA journal_mode=WAL;`), 원자적 트랜잭션 보장
- [x] **통합 스키마 구축**:
  - `download_history` (수집 이력 및 소스별 prefix 관리)
  - `jav_metadata` (JAV 메타데이터 원본 및 파싱 필드 DB 저장)
  - `west_metadata` (West StashDB 메타데이터 DB 저장)
- [x] **레거시 이관 및 `.bak` 자동 백업**: 기존 `downloaded_history.txt`, `logs/*_cache.json` 읽은 후 `.bak` 백업 전환으로 파일 I/O 오버헤드 완벽 제거

### 6. Multi-Source Extension & Resilience (v0.6)

- [x] **Sukebei Nyaa 소스 연동 (`sukebei.py`)**: JAV/신사 전용 RSS 수집, 키워드 검색, 다이렉트 마그넷 파싱 및 Oracle Cloud KR 프록시 (`lt`) 연동
- [x] **TorrentGalaxy 소스 연동 (`torrentgalaxy.py`)**: 초고속 JSON Search API 및 HTML table fallback 듀얼 엔진, 다중 미러 도메인(`torrentgalaxy.one`, `tgx.rs` 등) 자동 순차 우회
- [x] **CLI 서치 확장**: `meridian search <QUERY> --source [xxxclub|sukebei|tgx]` 단일 명령어로 소스별 통합 검색 및 자동 다운로드 지원

### 7. Quality Enforcement & Vesper-X Separation (v0.7)

- [x] **엄격한 FHD/4K 화질 선별 (`is_fhd_or_higher`)**: 8K/VR 및 720p/SD/DVD를 배제하고 표준 2D FHD(1080p) 및 4K(2160p)만 수신
- [x] **스마트 릴리스 랭킹 & 중복 선별 (`deduplicate_releases`)**: 동일 에피소드 다중 릴리스 중 1080p(FHD) 최우선 + 안정적인 릴 그룹(`WRB`/`XC` > `TRB` > `P2P`) 자동 선별
- [x] **Vesper-X 독립 프로젝트 분리**: URL Resolver(MissKon, CosplayTele, ouo 우회, aria2 RPC)를 자매 저장소(`Vesper-X`)로 분리하고 Playwright 등 무거운 의존성을 제거하여 Meridian-X 경량화 및 테스트 0.4초대 달성
- [x] **전체 회귀 테스트 스위트 100% 통과**

### 8. FlareSolverr & Favorite Separation (v0.9)

- [x] **즐겨찾기 수동 수집 분리 (`meridian favorite`)**: RSS 정기 수집(`transmission`)과 사용자 명시적 선택(`favorite_url`) 경로 분리
- [x] **원격 우회 일원화 (`remote.py`)**: `gluetun` HTTP 프록시 + `FlareSolverr`(`cf_clearance` 바인딩) + `lt` 원격 SSH curl 체인 통합
- [x] **XDG 사용자 인증 분리**: `~/.config/meridian-x/credentials.json` deep merge override 지원

### 9. Retention Analytics & Global Taste Scoring (v0.10)

- [x] **실제 디스크 잔존율 리포트 (`report.py` / `db.py`)**: `download_history` 대비 원격 잔존율 산출 및 배우·스튜디오·JAV 프리픽스별 `retention_stats` DB 스냅샷 자동 적재
- [x] **메타데이터 캐시 연동 글로벌 취향 스코어링 (`core.py` / `collect.py`)**: 전 소스 후보를 `score_taste()`로 글로벌 정렬하고 `collection.scoring.min_score` 미만 항목 자동 스킵
- [x] **영문 배우 표준화 (`classify.artist_aliases`)**: JPN/WEST 배우 폴더명을 영문(`First Last`)으로 통일하고 한자·가나 표기를 별칭 매핑으로 통합 (`222 passed`)

### 10. DB-Managed Favorites & D1 Sync (v0.11)

- [x] **DB 단일 원본 관리 (`meridian actor` / `meridian studio`)**: 선호 배우·별칭·스튜디오를 `settings.json`에서 `data/meridian.db`로 이관
- [x] **Cloudflare D1 동기화 (`mise run d1:push` / `d1:pull`)**: 다중 머신 환경 대비 `meridian.db` 수동 복제·복원 태스크 추가

### 11. Jackett Unified Search & Failover (v0.12)

- [x] **Jackett Torznab 통합 검색 (`sources/jackett.py`)**: `meridian search --source jackett` 및 선호 배우·스튜디오 일괄 검색(`--from-favorites`, 영문 우선·별칭 폴백) 지원
- [x] **BRL-A Primary + Local Sticky Failover**: `brla` Jackett(`gluetun`·`flaresolverr` 내부망 연동)를 primary로 두고 `/health` 3초 probe + 프로세스 내 sticky fallback 및 `JACKETT_URL` 로컬 강제 테스트 지원 (`251 passed`)

---

## 🔮 Future Roadmap (v1.0+)

### 🎯 Short-Term (다음 단계)

- [ ] **Dry-Run 미리보기 강화**: `filter`, `label`, `classify` 실행 전 영향받는 파일 목록 및 분류 예정 디렉토리 상술 표시
- [x] **멈춘 토렌트 정리 (`meridian prune`)**: 시더 0 또는 1일간 무진행 토렌트를 미리보기 후 삭제하고 이력에 `pruned` 표시(v0.13, 미릴리스)

### 🌐 Long-Term (향후 확장)

- [ ] **Cloudflare D1 클라우드 동기화**: 다중 머신/클라우드 환경 대비 `meridian.db` ➔ Cloudflare D1 백업 모듈
- [ ] **Gradio 기반 Web Dashboard**: Gradio를 활용하여 수집 이력 조회, 미디어 분류 상태 모니터링, 토렌트 상태 및 메타데이터 수동 재조회 웹 UI 구축 (`uv run meridian dashboard`)
