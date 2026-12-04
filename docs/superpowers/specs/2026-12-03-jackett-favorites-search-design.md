# Jackett 즐겨찾기 검색 설계 (짧은 설계)

## 의도
사이트마다 파서를 만드는 노가다를 줄이기 위해 Jackett(Torznab)를 소스로 붙이고, `meridian search`가 즐겨찾기 배우/스튜디오를 Jackett 공개 인덱서에서 검색해 Transmission으로 보낸다.

## 목표 / 비목표
- 목표: DB(`actresses.is_favorite`, `studios`)의 이름·별칭으로 Jackett 검색 → 점수순 정렬 → Transmission 전송.
- 비목표(이번 범위 밖): `transmission` 자동 수집 통합, 비공개 인덱서, Jackett 컨테이너 운영 자동화, KR 차단 우회 신규 구현.
- 반대 목표: 검색 결과를 무조건 대량 다운로드하는 것. 기존 history 중복 방지와 사용자 조건(min_score 비적용 규칙)은 유지한다.

## Approaches
- A: `--source jackett`만 추가, 배우는 수동 한 명씩. 가장 단순하지만 136개를 손으로 돌려야 함.
- **B (선택)**: `jackett` 소스 + `--from-favorites` 옵션으로 DB 순회 검색. 기존 점수/중복 방지 재사용.
- C: B + `transmission` 자동 수집에 포함. 범위가 커서 보류.

## 설계
- `sources/jackett.py`: `search(query, category, config)`가 `GET {url}/api/v2.0/indexers/all/results/torznab/api?apikey=..&t=search&q=..`를 호출, Torznab XML을 기존 item 형식(`id`, `title`, `magnet_url`/링크)으로 변환. id는 `jackett:<info hash 또는 guid>`.
- `SOURCES`에 `jackett` 등록. 설정 `sources.jackett`: `url`, `api_key`, `enabled`.
- `cli.py` `search`에 `--from-favorites` 추가: DB에서 배우(영문명+별칭), 스튜디오(이름) 키워드를 모아 순차 검색, `--delay`(기본 5초) 적용, 결과를 합쳐 `deduplicate_releases` → `score_taste` 정렬 → 기존 전송 로직.
- 사용자 조건 지정 검색이므로 `min_score` 컷오프는 적용하지 않는다(기존 합의).
- 문서/`mise.toml` 태스크도 함께 갱신(프로젝트 규칙).

## 내 판단(승인 시 이대로 진행)
- 인덱서는 `all`(활성화된 공개 인덱서 전체)을 쓴다.
- 배우는 영문명으로 먼저 검색하고, 결과가 없으면 일본어 별칭으로 재검색한다.
- 검색당 상위 N건(기본 10)만 후보로 삼는다.
- 테스트는 Torznab 응답 픽스처로 파싱/키워드 생성만 검증한다.

## 빌더에게 남기는 것
Torznab 필드 매핑 세부, 요청 실패 재시도, 로그 문구.
