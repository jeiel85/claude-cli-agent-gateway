# 00. Executive Summary

## 1. 시스템 정의

이 시스템은 Claude 웹사이트를 크롤링하지 않습니다. 웹서버가 Claude Code CLI를 하위 프로세스로 실행하고 다음 세 통로를 사용합니다.

| 통로 | 역할 |
|---|---|
| stdin | 사용자 질문과 컨텍스트 전달 |
| stdout | `stream-json` 진행 이벤트와 최종 결과 수집 |
| stderr | 실행 오류, 진단 메시지 수집 |

Claude의 `Grep`, `Read`, `Glob`은 코드베이스에서 근거를 찾기 위한 에이전트 도구입니다. 최종 답변을 가져오는 통로는 `stdout`입니다.

## 2. 최종 권장 구조

```mermaid
flowchart LR
    U[Browser UI] -->|POST job| API[FastAPI]
    U <-->|SSE events| API
    API --> AUTH[Access Control]
    API --> DB[(Job Store)]
    API --> Q[Bounded Job Queue]
    Q --> W[Single/Managed Worker]
    W --> POL[Workspace & Prompt Policy]
    POL --> CLI[Claude CLI Adapter]
    CLI -->|stdin| CC[Claude Code Process]
    CC -->|Read/Grep/Glob| WS[Registered Workspace]
    CC -->|stream-json stdout| CLI
    CLI --> DB
    API --> DB
```

## 3. 설계 원칙

1. **기능보다 경계 우선**: 임의 경로, Bash, Edit, Write를 기본적으로 노출하지 않습니다.
2. **CLI 옵션 이중 제한**: `--tools`로 도구 목록을 축소하고 `--allowed-tools`로 그 도구만 승인합니다.
3. **요청-프로세스 분리**: HTTP 요청 안에서 `subprocess.run()`으로 수분간 블로킹하지 않습니다.
4. **유한 자원**: 큐 길이, 동시 실행 수, 최대 턴, 시간, stdout 크기를 모두 제한합니다.
5. **감사 가능성**: 누가, 어떤 워크스페이스에, 어떤 도구 정책으로 요청했는지 기록합니다.
6. **자격증명 분리**: OAuth 토큰은 설정 파일이나 DB에 평문 저장하지 않습니다.
7. **백엔드 교체 가능성**: CLI 종속 코드를 `AgentProvider` 인터페이스 뒤에 둡니다.

## 4. 권장 배포 단계

- 1단계: 동일 PC의 `127.0.0.1`에서 단일 사용자로 사용
- 2단계: 사내 LAN에서 단일 소유자만 로그인하여 사용
- 3단계: 공용 서비스가 필요할 때 조직용 인증 백엔드로 교체

## 5. 기존 코드와의 차이

| 기존 방식 | 새 설계 |
|---|---|
| 전역 Lock 안에서 `subprocess.run` | 큐 + 전용 Worker + 비동기 `Popen` |
| `--allowed-tools` 중심 | `--tools` + `--allowed-tools` + deny 정책 |
| 하드코딩된 `C:/Git_Source` | 등록형 workspace allowlist |
| 응답 완료 후 일괄 파싱 | stdout line 단위 실시간 이벤트 처리 |
| 취소 제어 불명확 | job cancel + process tree termination |
| CLI/API 자동 fallback | 운영 모드별 명시적 provider 선택 |
| 사용자의 설정 상속 위험 | safe mode, strict MCP, isolated cwd |
