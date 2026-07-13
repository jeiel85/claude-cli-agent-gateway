# 02. System Architecture

## 1. 컴포넌트

### Web UI

- 새 대화/질문 작성
- workspace 선택
- 실행 프로필 선택: `quick`, `standard`, `deep`
- 대기 순번 표시
- 부분 텍스트와 도구 호출 표시
- 취소 버튼
- 답변 및 근거 복사

### API Server

- 인증 및 요청 검증
- job 생성
- SSE 구독
- 결과 조회
- 작업 취소
- workspace 목록 제공

### Job Manager

- bounded queue
- 동시성 제한
- FIFO 기본 정책
- shutdown 시 실행 중 작업 종료
- stale job 복구

### Agent Orchestrator

- 시스템 프롬프트 조립
- 사용자 입력과 첨부 자료 정규화
- workspace policy 결정
- provider 실행
- 결과 Pydantic 검증

### Claude CLI Provider

- executable/version 확인
- 명령 생성
- 환경 변수 최소화
- stdout/stderr 스트리밍
- stream-json 이벤트 정규화
- process tree 종료

### Workspace Registry

사용자가 경로 문자열을 입력하지 않고 서버가 미리 등록한 ID를 선택합니다.

```yaml
workspaces:
  - id: pos-client
    name: POS Client
    roots:
      - D:/Projects/POSClient
    denied_globs:
      - "**/.env"
      - "**/.env.*"
      - "**/secrets/**"
      - "**/.git/**"
```

### Persistence

개인 모드에서는 SQLite WAL을 사용합니다.

- job
- job_event
- conversation
- message
- attachment
- audit_log

조직 모드에서는 PostgreSQL로 같은 repository 인터페이스를 구현합니다.

## 2. Provider 추상화

```python
class AgentProvider(Protocol):
    async def run(self, request: AgentRunRequest, sink: EventSink) -> AgentRunResult: ...
    async def cancel(self, run_id: UUID) -> None: ...
    async def probe(self) -> ProviderHealth: ...
```

구현체:

- `ClaudeCliProvider`
- `AnthropicApiProvider` — 조직 모드용
- `BedrockProvider` — 선택 사항
- `LocalModelProvider` — 향후 확장

## 3. 의존성 방향

```text
api -> application -> domain
                  -> provider interface
infrastructure -> provider interface 구현
```

웹 API가 `subprocess`를 직접 호출하지 않습니다. `ClaudeCliProvider`만 CLI 세부사항을 압니다.

## 4. 프로세스 격리

각 작업은 별도의 실행 디렉터리를 사용합니다.

```text
data/runs/{job_id}/
  system-prompt.txt
  request.json
  attachments/
  stderr.log
  result.json
```

원칙:

- 실행 디렉터리에 `CLAUDE.md`, `.claude/`를 두지 않음
- 작업 종료 후 보존 정책에 따라 삭제
- 원본 저장소는 읽기 전용 정책으로 접근
- 첨부파일은 작업별 디렉터리 밖으로 나가지 않음

## 5. 단일 프로세스와 다중 프로세스

### 개인 모드

- Uvicorn worker 1개
- 내부 `asyncio.Queue`
- CLI worker 1개

### 조직 모드

- API 서버 다중 인스턴스
- 외부 queue
- worker 별 concurrency 제한
- 분산 lease/heartbeat
