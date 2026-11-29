# Meridian-X

[![Security Scan](https://github.com/deuxksy/Meridian-X/actions/workflows/security-scan.yml/badge.svg)](https://github.com/deuxksy/Meridian-X/actions/workflows/security-scan.yml)

*품격 있는 디지털 수집가를 위한 우아한 솔루션*

**Meridian-X**는 프라이빗 미디어 컬렉션을 자동 수집·정리·분류·동기화하는 Python 자동화 스위트입니다. 고화질(FHD/4K) 멀티소스 수집과 실제 디스크 잔존율 기반 취향 스코어링, 광고 정크 정리, 메타데이터 조회, Jellyfin 태그 동기화 및 SSH 원격 분류를 하나의 운영 흐름으로 제공합니다.

## 철학

신사의 서재는 언제나 정갈해야 합니다. **Meridian-X**는 보이지 않는 곳에서 다음과 같이 봉사합니다:
- **수집 (Collect):** Whisparr가 수집할 수 없는 특별한 작품들을 신사의 취향에 맞추어 우아하게 수집합니다.
- **정화 (Sanitize):** 파일명에 붙은 보기 흉한 광고 문구, 홍보용 태그, 그리고 가치 없는 부산물들을 정중하게 제거합니다.
- **큐레이션 (Curate):** 동양과 서양, 그리고 특별한 취향에 맞춰 콘텐츠를 자동으로 분류하고 적절한 위치로 안내합니다.

## 빠른 시작

mise와 uv를 준비한 뒤 저장소 루트에서 실행합니다.

```bash
mise run setup
mise tasks ls
```

[첫 실행 가이드](./docs/okf/tutorials/getting-started.md)에 따라 설정 파일을 준비한 뒤 파이프라인을 미리 봅니다.

```bash
mise run pipeline:dry
```

## 공식 문서

- [CLI 사용 가이드](./docs/okf/how-to/cli-usage.md)
- [아키텍처 및 파이프라인](./docs/okf/explanation/architecture-and-workflow.md)
- [전체 문서](./docs/README.md)
- [OKF 문서 인덱스](./docs/okf/README.md)

## 라이선스

[MIT](./LICENSE)

---

*"질서는 정신의 건전함이자, 신체의 건강이며, 도시의 평화이다."*
