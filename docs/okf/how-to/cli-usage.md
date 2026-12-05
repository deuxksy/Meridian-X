---
type: how-to
---

# CLI Usage Guide (운영 및 실행 가이드)

Meridian-X의 실제 운영 시나리오별 명령어 실행 가이드입니다.

---

## 1. 정기 자동화 및 원클릭 파이프라인

수집된 미디어를 정제하고 라이브러리에 안전하게 정돈하는 8단계 일괄 실행 파이프라인입니다.

```bash
# 변경 사항 사전 점검 (강력 권장)
mise run pipeline:dry

# 파이프라인 전체 실행 (stop → filter → label → sync → tidy → classify → 갱신 → report)
mise run pipeline

# Jellyfin 라이브러리 갱신을 생략할 경우
uv run meridian pipeline --no-refresh

# JPN/ 폴더 내 파일 웹 DB 조회 기반 배우 폴더 2차 재분류 활성화
uv run meridian pipeline --lookup-jav
```

---

## 2. 미디어 수집 (Ingestion)

### 정기 RSS 수집 (`transmission`)
```bash
# 활성 소스(OneJAV, Sukebei, XXXClub) RSS 수집 및 글로벌 취향 스코어링 정렬
mise run transmission

# 변경 없이 스코어링·선별 결과 미리보기
uv run meridian transmission --dry-run

# 특정 소스만 선택 수집
uv run meridian transmission --source onejav
uv run meridian transmission --source sukebei

# 수집 최대 개수 지정
uv run meridian transmission --max-downloads 50
```

### 즐겨찾기 수집 (`favorite`)
```bash
# onejav 즐겨찾기 페이지(등록 배우/tag 신작)만 수집 — RSS 수집과 분리된 수동 실행
mise run favorite
uv run meridian favorite --dry-run   # 미리보기
```

### 키워드 검색 및 선별 수집 (`search`)
```bash
# 대화형 모드: 번호 선택식 수집 (1080p 및 WRB/XC 릴 우선 정렬)
uv run meridian search "Dakota Doll"

# Jackett 통합 검색 (모든 인덱서, FHD 이상·시더 0 초과만 표시)
uv run meridian search "tushy"

# 특정 인덱서만 검색
uv run meridian search "MINAMO" --indexer sukebeinyaasi

# 로컬 Jackett 강제 테스트 (fallback 비활성)
JACKETT_URL=http://127.0.0.1:9117 uv run meridian search "MINAMO" --dry-run

# 자동 전체 수집 (요청 간격 3초 delay로 차단 방지)
uv run meridian search "Dakota Doll" --auto --delay 3

# 등록된 선호 배우·스튜디오 일괄 검색 (Jackett 기본, 영문 우선·별칭 폴백)
uv run meridian search --from-favorites --dry-run
uv run meridian search --from-favorites --max-downloads 30
```

### 멈춘 토렌트 정리 (`prune`)

시더가 0이거나 하루 동안 진행이 없는 미완료 토렌트를 찾습니다. 기본 실행은 목록만 보여줍니다. 삭제한 작품은 `download_history`에 `pruned` 표시만 남아 이후 수집 때 다시 받습니다.

```bash
# 미리보기
mise run prune

# 토렌트·부분 파일 삭제, 이력에 pruned 표시
mise run prune:apply

# 직접 지운 작품처럼 파일이 없는 완료 토렌트: Transmission에서만 제거, 이력 유지
mise run prune:missing
mise run prune:missing:apply
```

첫 실행은 나중에 비교할 기준점(받은 바이트)만 기록하고, 무진행 판정은 하루 뒤 실행부터 적용됩니다. 시더 0 판정은 연결된 피어가 없을 때만 대기 중인 토렌트에도 바로 적용됩니다(10분 유예). 일시 정지했거나 대기 중인 토렌트는 무진행 판정 대상이 아닙니다.

---

## 3. 개별 운영 명령어

```bash
# 기존 토렌트 광고 파일 일괄 제외
mise run filter

# 기존 토렌트 메이커/배우 labels 자동 설정
mise run label

# Transmission labels → Jellyfin Tags 동기화
mise run sync

# 원격 정리 (정크삭제 → Flatten → 파일명정리)
mise run tidy

# 원격 분류 (SSH 하이브리드 분류)
uv run meridian classify --dry-run
mise run classify

# 시스템 디스크 사용량 및 토렌트 상태 요약 리포트
mise run report
```
