# 11. Observability and Operations

## 1. 구조화 로그

```json
{
  "timestamp": "...",
  "level": "INFO",
  "event": "agent_job_completed",
  "job_id": "...",
  "workspace_id": "pos-client",
  "duration_ms": 43210,
  "turns": 12,
  "exit_code": 0
}
```

질문 본문과 답변 전문은 기본 로그에 남기지 않습니다.

## 2. 메트릭

- `jobs_created_total`
- `jobs_completed_total`
- `jobs_failed_total{error_code}`
- `jobs_cancelled_total`
- `job_queue_depth`
- `job_wait_seconds`
- `job_run_seconds`
- `claude_processes_running`
- `stream_parse_errors_total`
- `output_bytes_total`
- `tool_calls_total{tool}`

## 3. Health endpoints

### `/health/live`

프로세스가 이벤트 루프에 응답하면 200.

### `/health/ready`

- DB 연결
- queue worker 실행
- claude executable 존재
- CLI version 허용
- workspace registry 유효

실제 inference smoke test는 비용과 구독량을 쓰므로 readiness마다 수행하지 않습니다. 관리자 UI에서 수동 “Agent verify” 작업으로 제공합니다.

## 4. 오류 분류

- `CONFIG_ERROR`
- `AUTH_NOT_AVAILABLE`
- `CLI_NOT_FOUND`
- `CLI_VERSION_UNSUPPORTED`
- `PROCESS_START_FAILED`
- `AGENT_TIMEOUT`
- `AGENT_RATE_LIMITED`
- `AGENT_MAX_TURNS`
- `STREAM_PARSE_ERROR`
- `OUTPUT_LIMIT_EXCEEDED`
- `RESULT_VALIDATION_FAILED`
- `PROCESS_EXIT_NONZERO`
- `CANCELLED_BY_USER`

## 5. 관리자 화면

- 현재 queue
- running job과 경과시간
- 최근 오류
- CLI version
- provider 상태
- workspace 설정 검증
- 임시 디렉터리 사용량
- stale process 탐지
