# 03. Runtime Sequence

## 1. 질문 제출

```mermaid
sequenceDiagram
    actor User
    participant UI
    participant API
    participant DB
    participant Queue
    participant Worker
    participant Claude

    User->>UI: 질문 입력
    UI->>API: POST /api/v1/jobs
    API->>API: auth + workspace policy 검증
    API->>DB: job=queued 저장
    API->>Queue: job_id enqueue
    API-->>UI: 202 + job_id + event_url
    UI->>API: GET event_url (SSE)
    Worker->>Queue: dequeue
    Worker->>DB: status=running
    Worker->>Claude: spawn + stdin prompt
    loop stream-json
        Claude-->>Worker: assistant/tool/result event
        Worker->>DB: normalized event 저장
        DB-->>API: event polling/pubsub
        API-->>UI: SSE event
    end
    Worker->>DB: completed/failed
    API-->>UI: final SSE
```

## 2. CLI 실행 단계

1. job과 workspace를 다시 조회합니다.
2. workspace 루트를 `resolve()`하고 registry와 일치하는지 재검증합니다.
3. 작업용 임시 디렉터리를 생성합니다.
4. system prompt를 파일로 저장합니다.
5. CLI 버전과 선택 프로필에 따라 명령을 생성합니다.
6. `asyncio.create_subprocess_exec()`로 실행합니다.
7. 질문은 UTF-8 stdin으로 전송하고 stdin을 닫습니다.
8. stdout은 line 단위로 JSON 파싱합니다.
9. stderr는 별도 비동기 task로 소비합니다.
10. 제한 초과, 취소, timeout 발생 시 프로세스 트리를 종료합니다.
11. final result를 schema 검증 후 저장합니다.
12. 민감 임시파일을 정리합니다.

## 3. 이벤트 정규화

CLI 원본 이벤트에 UI가 직접 종속되지 않도록 내부 이벤트로 변환합니다.

```json
{
  "seq": 14,
  "job_id": "...",
  "type": "tool.started",
  "created_at": "2026-07-13T22:00:00+09:00",
  "payload": {
    "tool": "Grep",
    "summary": "pattern='PrintReceipt' path='D:/Projects/POSClient'"
  }
}
```

내부 이벤트 타입:

- `job.queued`
- `job.started`
- `assistant.delta`
- `assistant.message`
- `tool.started`
- `tool.finished`
- `job.warning`
- `job.completed`
- `job.failed`
- `job.cancelled`

## 4. 최종 결과 계약

```json
{
  "answer_markdown": "...",
  "summary": "...",
  "evidence": [
    {
      "workspace_id": "pos-client",
      "path": "src/PrintManager.cs",
      "line_start": 120,
      "line_end": 168,
      "reason": "중복 호출 경로"
    }
  ],
  "uncertainties": [],
  "recommended_next_actions": []
}
```

LLM이 JSON을 반환하지 못하면 raw markdown은 보존하되 상태를 `completed_with_unstructured_result`로 기록합니다.
