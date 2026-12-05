---
type: explanation
---

# Architecture & Workflow (아키텍처 및 워크플로우 설계)

Meridian-X의 설계 철학과 2단계 운영 아키텍처(수집 단계 및 8단계 큐레이션 파이프라인)를 설명합니다.

---

## 1. 소개 및 목표

운영자는 수집 후보를 선별하고, 내려받은 미디어를 정리·분류하며, Jellyfin에 변경 사항을 반영합니다. 주요 품질 목표는 중복 수집 방지와 파일 변경 전 영향 확인입니다.

## 2. 제약

Python 3.14 환경과 `config/settings.json`이 필요합니다. 실행 범위에 따라 Transmission RPC, Jellyfin API 및 미디어 호스트 SSH에 접근할 수 있어야 합니다. 설정 항목은 [설정 명세](../reference/configuration.md)에서 확인할 수 있습니다.

## 3. 시스템 컨텍스트

```mermaid
graph LR
    Operator[운영자] -->|명령 실행| Meridian[Meridian-X]
    Meridian -->|수집 후보 조회| Sources[미디어 소스]
    Meridian -->|메타데이터 조회| Metadata[외부 메타데이터 서비스]
    Meridian -->|토렌트 관리| Transmission[Transmission]
    Meridian -->|태그 동기화 및 라이브러리 갱신| Jellyfin[Jellyfin]
    Meridian -->|SSH 파일 작업| Storage[미디어 저장소 호스트]
```

## 4. 해결 전략

수집 명령과 큐레이션 파이프라인을 독립 실행할 수 있습니다. 수집 이력과 메타데이터를 SQLite에 저장해 이후 실행에서 재사용합니다. 파일 정리와 분류는 저장소 호스트에서 실행합니다.

## 5. 구성 요소

### C4 컨테이너 뷰

```mermaid
graph TD
    subgraph Meridian[Meridian-X]
        CLI[운영 애플리케이션 - Python CLI]
        DB[이력 및 메타데이터 저장소 - SQLite]
        CLI -->|조회 및 기록| DB
    end
```

### 소스 트리

```text
Meridian-X/
├── README.md
├── AGENTS.md
├── mise.toml                  # 개발·운영 태스크
├── pyproject.toml
├── uv.lock
├── config/
│   ├── settings.json          # 전체 설정 (git 제외)
│   ├── settings.json.sops     # sops+age 암호화 추적본
│   └── settings.json.example  # 설정 템플릿
├── docs/                      # OKF Diátaxis 문서 및 아카이브
│   ├── okf/                   # 공식 지식 프레임워크 (Tutorials, How-To, Reference, Explanation)
│   ├── archive/               # 비관리형 과거 기획 및 외부 참조 자료
│   └── superpowers/           # AI 에이전트 설계/계획서
├── tests/                     # pytest 회귀 테스트 스위트
└── src/meridian_x/
    ├── __init__.py
    ├── cli.py                 # CLI 진입점
    ├── collect.py             # Multi-source 수집 오케스트레이터
    ├── sources/               # RSS 소스 (onejav, sukebei, xxxclub) + Jackett 검색 엔진(jackett)
    ├── transmission.py        # Transmission RPC 클라이언트
    ├── jellyfin.py            # Jellyfin REST API 클라이언트
    ├── tidy.py                # 원격 파일 정리 (SSH)
    ├── classify.py            # 원격 파일 분류 (SSH)
    ├── report.py              # disk/잔존율(retention)/토렌트 상태 리포트
    ├── db.py                  # SQLite 저장소 (download_history, jav_metadata, west_metadata, actresses, studios, retention_stats)
    ├── jav_lookup.py          # JAV Web DB (Jav321/JavBus) 및 OneJAV 조회
    ├── jav_metadata.py        # 메타데이터 통합 Resolver
    ├── west_metadata.py       # StashDB GraphQL API West 메타데이터 Resolver
    ├── remote.py              # SSH 원격 명령, 원격 curl, 프록시 fetch 헬퍼 모듈
    └── core.py                # 공통 함수 (설정/화질필터/중복선별/취향스코어링)
```

## 6. 실행 뷰

### 2단계 운영 아키텍처

수집(Ingestion)은 정기 RSS(`transmission`), 즐겨찾기 수동 수집(`meridian favorite`, 사용자 등록 배우/tag 신작 무조건 수집), 키워드·선호 목록 검색(`meridian search`, Jackett Torznab API 연동 포함)으로 분리되어 있습니다.

```mermaid
graph TD
    subgraph Ingest[1. 수집 단계 - transmission/search/favorite]
        SRC[멀티소스 - OneJAV/Sukebei/XXXClub] --> FETCH[사이트 접속 - proxy 우선 - lt SSH 폴백]
        FETCH --> DEDUP[화질 필터 FHD/4K - 1080p 릴리스 선별]
        DEDUP --> SCORE[글로벌 취향 스코어링 - score_taste 및 min_score 컷오프]
        SCORE --> TX_ADD[Transmission RPC 토렌트 큐잉]
    end

    subgraph Pipeline[2. 큐레이션 파이프라인 - 8단계 일괄 자동화]
        TX_ADD -.-> S1
        S1[1. Stop - 다운로드 완료 후 자동 정지] --> S2[2. Filter - 불필요 광고 파일 제외]
        S2 --> S3[3. Label - 메이커 코드/배우 라벨 자동 설정]
        S3 --> S4[4. Sync - Transmission에서 Jellyfin 태그 동기화]
        S4 --> S5[5. Tidy - SSH 정크삭제 - 폴더 Flatten - 파일명 정리]
        S5 --> S6[6. Classify - 하이브리드 메타데이터 조회 우선순위 분류]
        S6 --> S7[7. Refresh - Jellyfin 라이브러리 일괄 갱신]
        S7 --> S8[8. Report - 스토리지/잔존율 스냅샷 및 토렌트 상태]
        S8 -.-> SCORE
    end

    subgraph ClassifyPriority[분류 우선순위 - Classify Priority]
        S6 --> P1[1. Artist - Actors 배우명 폴더]
        S6 --> P2[2. Studio - 스튜디오명 폴더]
        S6 --> P3[3. Genre - 장르명 폴더]
        S6 --> P4[4. JPN - JAV 코드 매칭]
        S6 --> P5[5. FC2 - FC2-PPV 매칭]
        S6 --> P6[6. West - 미분류 서양 미디어]
    end

    style Ingest fill:#e3f2fd,stroke:#1565c0,stroke-width:2px
    style Pipeline fill:#f3e5f5,stroke:#6a1b9a,stroke-width:2px
    style ClassifyPriority fill:#fff3e0,stroke:#e65100,stroke-width:2px
```

### 8단계 큐레이션 파이프라인 상세

1. **Stop After Download**: 다운로드가 끝난 토렌트를 자동 정지하여 리소스 낭비를 방지합니다.
2. **Filter**: 불필요한 텍스트 파일, URL 바로가기, 샘플 영상 등 광고 파일을 `unwanted` 처리합니다.
3. **Label**: 토렌트 이름에서 메이커 코드나 배우명을 추출하여 Transmission 라벨을 부여합니다.
4. **Sync**: 부여된 라벨을 Jellyfin 태그로 동기화하여 미디어 서버 검색성을 높입니다.
5. **Tidy**: SSH 원격 연결을 통해 부산물 정크를 삭제하고, 루트 영상 폴더 및 `FC2/` 내 미지정 하위 폴더를 Flatten하며, 파일명의 상업용 광고 접두사를 정중히 정화합니다.
6. **Classify**: Jav321/JavBus, OneJAV, StashDB GraphQL API를 하이브리드로 조회하여 배우 폴더(`Actors/{배우}/`)를 최우선으로 스튜디오, 장르, JPN, FC2, West 폴더로 안전하게 분류 이동합니다. `Actors/`로 갈 때는 폴더째 옮기고, 그 외 폴더로 갈 때는 릴리스 폴더의 영상만 목적지에 바로 배치합니다. 영상 옆의 `.nfo`·이미지 파일은 관리 대상이 아니며 `tidy`의 정크 삭제와 같은 취급을 합니다.
7. **Jellyfin Refresh**: 파일 이동 사항을 Jellyfin 미디어 라이브러리에 일괄 반영합니다.
8. **System Report**: 최종 스토리지 용량, 이력 대비 실제 잔존율(`retention_stats` DB 스냅샷 갱신) 및 토렌트 데몬 상태를 브리핑합니다.

---

## 7. 배포 뷰

운영 호스트에서 Meridian-X CLI를 실행합니다. Transmission과 Jellyfin에는 각각 RPC와 HTTP로 연결하고, 파일 정리와 분류는 미디어 저장소 호스트에 SSH로 접속해 수행합니다. SQLite 작업 데이터는 CLI를 실행하는 환경에 저장합니다.

### 사이트 접속 우회 (Egress)

일부 소스(onejav 등)는 한국 ISP 차단목록에 등재되어 KR egress(lt, heritage)에서 TLS reset·URL 차단이 발생합니다. 소스 fetch는 brla에 상주하는 gluetun(Surfshark Singapore WireGuard) HTTP 프록시를 우선 경유하고, 실패 시 lt 원격 curl, 최후 로컬 직접 접근으로 폴백합니다.

onejav는 추가로 사이트 전체에 Cloudflare JS challenge가 걸려 있어, brla의 FlareSolverr(gluetun egress 경유 Chromium)로 RSS·페이지를 받고 발급된 `cf_clearance` 쿠키와 User-Agent를 그대로 실어 gluetun 프록시에서 `.torrent`를 다운로드합니다. `cf_clearance`는 egress IP·UA에 바인딩되므로 FlareSolverr와 `proxy`는 같은 gluetun을 사용해야 합니다.

### Jackett 통합 검색 (Primary/Fallback)

`meridian search`의 통합 검색(`--indexer`로 특정 인덱서 지정, `--from-favorites`)은 Jackett(Torznab API)을 거칩니다. primary는 `brla`의 상시 Jackett(tailnet, `gluetun`·`flaresolverr` 내부망 연동)이며, 장애 시 로컬 Jackett(`127.0.0.1:9117`)으로 자동 전환합니다. 첫 호출 시 `/health`를 `probe_timeout`(기본 3초)으로 확인해 프로세스 내 고정(sticky)하고, 실행 중 연결 오류·타임아웃·HTTP 5xx는 1회만 fallback 재시도합니다(HTTP 4xx는 비전환). 로컬 강제 테스트는 `JACKETT_URL` 환경변수로 fallback 없이 단독 호출합니다. 검색 결과는 FHD 이상·시더 0 초과만 선별하고, magnet 없는 인덱서(`xxxclub`)는 `<guid>` 기반 ID와 `.torrent` 다운로드 링크로 처리해 기존 `xxxclub:{slug}` 이력 중복 판정을 유지합니다.

```mermaid
graph LR
    CLI[Meridian-X CLI] -->|1. health probe - 3s| BRLA[Jackett - brla tailnet]
    BRLA -->|2. 정상 시 Torznab 응답| CLI
    CLI -.->|3. 장애 시 sticky fallback| LOCAL[Jackett - local 9117]
```

---

## 8. 공통 설계

### 스마트 릴리스 선별 및 글로벌 취향 스코어링

동일한 에피소드가 여러 화질 및 릴 그룹으로 배포될 때 `deduplicate_releases`가 최고 품질 단일 릴리스를 선별하고, 이후 `score_taste`가 전 소스 후보를 글로벌 정렬합니다:

- **해상도 우선순위**: 1080p(FHD, +1000점) > 2160p(4K, +500점) > 720p/SD (제외 대상)
- **릴 그룹 안정성**: WRB / XC (+300점) > TRB (+200점) > P2P (+100점)
- **잔존율 기반 취향 스코어링 (`score_taste`)**: `retention_stats`(실제 디스크 잔존 파일 수) + 메타데이터 캐시(`jav_metadata`/`west_metadata`)를 결합해 배우(`+30 + log2(1+kept)*10`), 스튜디오/`FC2`(`+10 + log2(1+kept)*5`), JAV 메이커 프리픽스(`log2(1+kept)*4`) 점수를 산출하며, `transmission` 수집 시 `collection.scoring.min_score` 미만 항목은 자동 스킵합니다(`meridian favorite` 및 `meridian search`는 컷오프 미적용).

## 9. 아키텍처 결정

| 주제 | 결정 요약 | 참조 문서 |
| :--- | :--- | :--- |
| 수집·큐레이션 실행 분리 | RSS/즐겨찾기/검색 수집과 8단계 정리·분류 파이프라인을 독립 명령으로 분리 | 본 문서 §4·§6 |
| 선호 배우·스튜디오 단일 원본 | 자주 변경되는 선호 배우·별칭·스튜디오를 `settings.json`에서 분리해 `data/meridian.db`로 관리 | [설정 명세](../reference/configuration.md) |
| 설정 암호화 추적 | 평문 시크릿 유출 방지를 위해 `sops + age` 바이너리 암호화(`settings.json.sops`) 사용 | [SOPS 설정 초기화 및 암호화](../how-to/sops-configuration.md) |
| 사이트 차단·챌린지 우회 | gluetun VPN 프록시와 동일 egress 기반 FlareSolverr를 결합해 ISP 차단 및 Cloudflare 우회 | 본 문서 §7 |
| Jackett primary/fallback | brla 상시 Jackett를 primary로 두고 장애 시 로컬 Jackett로 sticky 전환해 대량 검색 누적 지연 방지 | 본 문서 §7 |
| 통합 보안 스캔 | 정적 분석(Bandit), 의존성(pip-audit), 시크릿(Gitleaks), 파일시스템(Trivy) 스캔 자동화 | [보안 스캔 설계](./security-scan-design.md) |

## 10. 품질 요구사항

- 이미 기록된 수집 항목은 같은 소스와 ID로 다시 수집하지 않습니다.
- 파이프라인 미리보기에서는 지원 단계의 처리 결과를 확인할 수 있고 대상 파일과 서비스 상태를 변경하지 않습니다.

## 11. 위험 및 기술 부채

외부 소스의 응답 형식이나 가용성이 바뀌면 수집이 실패할 수 있습니다. Transmission 또는 미디어 호스트에 연결할 수 없는 환경에서는 관련 단계의 결과를 확인할 수 없습니다.

## 12. 용어집

| 용어 | 의미 |
| --- | --- |
| 수집 | 활성 소스에서 후보를 찾고 선별한 항목을 Transmission에 등록하는 과정 |
| 큐레이션 | 다운로드 완료 처리부터 보고까지 이어지는 운영 파이프라인 |
| 잔존율 | 다운로드 이력과 실제 저장소에 남아 있는 파일을 비교한 지표 |
