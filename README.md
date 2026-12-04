# Meridian-X

[![Security Scan](https://github.com/deuxksy/Meridian-X/actions/workflows/security-scan.yml/badge.svg)](https://github.com/deuxksy/Meridian-X/actions/workflows/security-scan.yml)

*품격 있는 디지털 수집가를 위한 우아한 솔루션*

**Meridian-X**는 프라이빗 미디어 컬렉션을 자동 수집·정리·분류·동기화하는 Python 자동화 스위트입니다. 고화질(FHD/4K) 멀티소스·Jackett(Torznab) 통합 검색과 실제 디스크 잔존율 기반 취향 스코어링, 광고 정크 정리, 메타데이터 조회, Jellyfin 태그 동기화 및 SSH 원격 분류를 하나의 운영 흐름으로 제공합니다.

## 철학

신사의 서재는 언제나 정갈해야 합니다. **Meridian-X**는 보이지 않는 곳에서 다음과 같이 봉사합니다:
- **수집 (Collect):** Whisparr가 수집할 수 없는 특별한 작품들을 신사의 취향에 맞추어 우아하게 수집합니다.
- **정화 (Sanitize):** 파일명에 붙은 보기 흉한 광고 문구, 홍보용 태그, 그리고 가치 없는 부산물들을 정중하게 제거합니다.
- **큐레이션 (Curate):** 동양과 서양, 그리고 특별한 취향에 맞춰 콘텐츠를 자동으로 분류하고 적절한 위치로 안내합니다.

## 빠른 시작

mise와 uv를 준비한 뒤 저장소 루트에서 실행합니다.

```bash
mise install
mise run setup
mise tasks ls
```

[첫 실행 가이드](./docs/okf/tutorials/getting-started.md)에 따라 설정 파일을 준비한 뒤 파이프라인을 미리 봅니다.

```bash
mise run pipeline:dry
```

## 공식 문서

### Tutorials (입문)
- [Meridian-X 첫 실행](./docs/okf/tutorials/getting-started.md) - 환경 준비, 설정 복원 및 첫 파이프라인 미리보기 실습

### How-To Guides (실무 가이드)
- [CLI 운영 가이드](./docs/okf/how-to/cli-usage.md) - 정기 수집, 키워드/즐겨찾기 검색 및 8단계 파이프라인 실행 절차
- [SOPS 설정 초기화 및 암호화](./docs/okf/how-to/sops-configuration.md) - `settings.json` 복호화 복원 및 재암호화 절차
- [보안 스캔 구축](./docs/okf/how-to/security-scan-implementation.md) - GitHub Actions 정적·의존성·시크릿 스캔 구성 절차

### Reference (기술 명세 및 허브)
- [전체 문서 허브](./docs/README.md) - `docs/` 하위 디렉터리 역할 및 구조 안내
- [OKF 문서 인덱스](./docs/okf/README.md) - Diátaxis 4분면 전체 문서 색인
- [설정 명세](./docs/okf/reference/configuration.md) - `config/settings.json` 스키마 및 `credentials.json` 명세
- [CLI 옵션 명세](./docs/okf/reference/cli-options.md) - 12개 서브커맨드 및 플래그 상세 레퍼런스

### Explanation (아키텍처 및 배경)
- [아키텍처 및 파이프라인](./docs/okf/explanation/architecture-and-workflow.md) - 2단계 운영 아키텍처(arc42/C4), 취향 스코어링 및 우회 구조
- [보안 스캔 설계](./docs/okf/explanation/security-scan-design.md) - 보안 스캔 파이프라인 도입 배경과 설계 결정
- [프로젝트 로드맵](./docs/okf/explanation/roadmap.md) - 버전별 현황 및 향후 확장 계획

## 라이선스

[MIT](./LICENSE)
