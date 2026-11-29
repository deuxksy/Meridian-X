---
type: tutorial
---

# Meridian-X 첫 실행

설정을 준비하고 큐레이션 파이프라인의 미리보기를 실행합니다.

1. mise와 uv가 설치된 환경에서 저장소 루트로 이동한 뒤 의존성을 설치합니다. mise의 Python 설정은 3.14입니다.

   ```bash
   mise install
   mise run setup
   ```

2. [설정 초기화 가이드](../how-to/sops-configuration.md)에 따라 템플릿에서 설정을 만들거나 기존 암호화 설정을 복원합니다. [설정 명세](../reference/configuration.md)를 참고해 Transmission, Jellyfin, SSH 접속 설정을 환경에 맞게 확인합니다.
3. 파이프라인 미리보기를 실행합니다.

   ```bash
   mise run pipeline:dry
   ```

   출력에서 단계별 처리 요약이나 연결 오류를 확인합니다. 미리보기에서도 설정된 서비스에 연결할 수 있어야 합니다.

이후 [CLI 운영 가이드](../how-to/cli-usage.md)에서 수집과 큐레이션 절차를 확인할 수 있습니다.
