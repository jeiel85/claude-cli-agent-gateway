# 10. Windows Deployment

## 1. 권장 디렉터리

```text
C:\Program Files\AgentGateway\       # 실행 파일, 읽기 전용
C:\ProgramData\AgentGateway\
  config\
  data\
  logs\
  runs\
```

개인 개발 버전은 사용자 디렉터리 아래에서도 가능합니다.

## 2. 서비스 계정

Claude `/login` 자격증명은 OS 사용자별로 저장됩니다. Windows 서비스가 `LocalSystem`으로 실행되면 개발자 계정의 로그인 상태를 볼 수 없습니다.

선택지:

### 개인용

- 로그인한 사용자 세션에서 앱 자동 시작
- Task Scheduler의 “로그온 시 실행”

### 전용 서비스 계정

- 전용 로컬/도메인 계정
- 해당 계정으로 OAuth 설정
- 또는 `CLAUDE_CODE_OAUTH_TOKEN`을 안전하게 주입
- 프로젝트 디렉터리는 read 권한만 부여

## 3. 서비스 래퍼

- NSSM 또는 WinSW
- 또는 Python 앱을 패키징하고 Windows Service 구현

서비스 래퍼는 다음을 설정합니다.

- working directory
- restart on failure
- stdout/stderr log rotation
- environment secret injection
- graceful stop timeout

## 4. 역방향 프록시

LAN 공개 시 Caddy 권장 예:

```caddyfile
agent.internal.example {
    reverse_proxy 127.0.0.1:8080
    encode zstd gzip
}
```

내부 DNS와 사내 인증서 환경에 맞게 조정합니다.

## 5. 방화벽

- 앱은 기본 localhost bind
- Caddy만 LAN 포트 노출
- 허용 서브넷 제한
- 인터넷 인바운드 금지

## 6. 설치 검증 체크리스트

- `claude --version`
- 서버 계정에서 Claude 인증 확인
- 등록 workspace read 가능
- deny 파일 read 불가 확인
- 작업 생성/스트리밍/취소 확인
- 프로세스 트리가 취소 후 남지 않음
- 서버 재시작 후 stale job 복구
- 로그에 토큰이 없음
