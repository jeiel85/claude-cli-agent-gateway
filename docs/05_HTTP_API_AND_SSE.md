# 05. HTTP API and SSE

Base path: `/api/v1`

## 1. Workspace 목록

### `GET /workspaces`

응답:

```json
{
  "items": [
    {
      "id": "pos-client",
      "name": "POS Client",
      "description": "Main POS desktop client",
      "capabilities": ["code_read"]
    }
  ]
}
```

실제 절대경로는 브라우저에 노출하지 않습니다.

## 2. 작업 생성

### `POST /jobs`

```json
{
  "workspace_id": "pos-client",
  "question": "결제 완료 후 영수증이 두 번 출력되는 경로를 찾아줘.",
  "profile": "standard",
  "conversation_id": null,
  "attachment_ids": []
}
```

검증:

- question: 1~20,000자
- workspace ID 존재
- queue capacity 미초과
- 사용자 권한 확인
- 첨부파일 총량 제한

응답 `202 Accepted`:

```json
{
  "job_id": "019...",
  "status": "queued",
  "queue_position": 2,
  "events_url": "/api/v1/jobs/019.../events",
  "result_url": "/api/v1/jobs/019..."
}
```

## 3. 이벤트 스트림

### `GET /jobs/{job_id}/events`

Content-Type: `text/event-stream`

```text
id: 7
event: tool.started
data: {"seq":7,"tool":"Grep","summary":"pattern='PrintReceipt'"}

id: 8
event: assistant.message
data: {"seq":8,"markdown":"출력 호출 경로를 확인하고 있습니다."}
```

규칙:

- `Last-Event-ID` 지원
- heartbeat 15초
- 연결이 끊겨도 job은 계속 실행
- 재연결 시 누락 event replay
- 사용자 소유권 검증

## 4. 작업 조회

### `GET /jobs/{job_id}`

```json
{
  "id": "...",
  "status": "completed",
  "workspace_id": "pos-client",
  "created_at": "...",
  "started_at": "...",
  "finished_at": "...",
  "provider": "claude_cli",
  "model": "sonnet",
  "result": {"answer_markdown": "..."},
  "error": null
}
```

## 5. 작업 취소

### `POST /jobs/{job_id}/cancel`

- queued: queue에서 논리 취소
- running: 프로세스 종료 요청
- terminal state: idempotent 응답

## 6. 첨부 업로드

### `POST /attachments`

- multipart upload
- 기본 허용: `.txt`, `.log`, `.md`, `.json`, `.png`, `.jpg`, `.jpeg`, `.webp`
- 파일당 10 MiB
- 작업당 총 25 MiB
- UUID 저장명
- 원본 파일명은 메타데이터로만 저장
- MIME magic 검사
- 만료 후 삭제

## 7. 오류 코드

| 코드 | HTTP | 의미 |
|---|---:|---|
| `QUEUE_FULL` | 429 | 대기 큐 초과 |
| `WORKSPACE_NOT_FOUND` | 404 | 등록되지 않은 workspace |
| `WORKSPACE_ACCESS_DENIED` | 403 | 사용자 권한 없음 |
| `AGENT_NOT_READY` | 503 | Claude CLI 또는 인증 준비 안 됨 |
| `AGENT_TIMEOUT` | 504 | 실행 시간 제한 |
| `AGENT_RATE_LIMITED` | 429 | 구독/공급자 제한 |
| `OUTPUT_LIMIT_EXCEEDED` | 502 | stdout 제한 초과 |
| `RESULT_VALIDATION_FAILED` | 502 | 최종 구조 검증 실패 |
