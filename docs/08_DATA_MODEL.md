# 08. Data Model

## 1. 주요 테이블

### `users`

- `id`
- `subject`
- `display_name`
- `role`
- `created_at`
- `disabled_at`

개인 모드에서는 고정 owner 한 행만 사용합니다.

### `workspaces`

- `id`
- `name`
- `policy_json`
- `enabled`
- `created_at`

절대경로는 설정 파일에서 관리하고 DB에는 식별자와 policy snapshot만 둘 수 있습니다.

### `conversations`

- `id`
- `user_id`
- `workspace_id`
- `title`
- `rolling_summary`
- `created_at`
- `updated_at`

### `messages`

- `id`
- `conversation_id`
- `role`
- `content_markdown`
- `created_at`

### `jobs`

- `id` UUIDv7
- `user_id`
- `conversation_id`
- `workspace_id`
- `status`
- `profile`
- `provider`
- `model`
- `question_hash`
- `question_text` nullable
- `created_at`
- `started_at`
- `finished_at`
- `heartbeat_at`
- `worker_id`
- `process_pid`
- `exit_code`
- `error_code`
- `error_detail_redacted`
- `result_json`
- `raw_result_text`

### `job_events`

- `job_id`
- `seq`
- `event_type`
- `payload_json`
- `created_at`

Primary key: `(job_id, seq)`

### `attachments`

- `id`
- `user_id`
- `storage_name`
- `original_name`
- `mime_type`
- `size_bytes`
- `sha256`
- `expires_at`

### `audit_logs`

- `id`
- `actor_user_id`
- `action`
- `target_type`
- `target_id`
- `metadata_json`
- `created_at`

## 2. SQLite 설정

```sql
PRAGMA journal_mode=WAL;
PRAGMA synchronous=NORMAL;
PRAGMA busy_timeout=5000;
PRAGMA foreign_keys=ON;
```

## 3. 이벤트 보존 최적화

`assistant.delta`를 토큰 단위로 모두 DB에 저장하면 행 수가 과도해질 수 있습니다.

- 100~250ms 단위로 합치기
- 또는 1~4KiB chunk로 합치기
- 최종 assistant message는 별도 저장
- tool event는 개별 보존

## 4. 사용자 소유권

모든 조회는 ID만 사용하지 않고 사용자 조건을 포함합니다.

```sql
SELECT *
FROM jobs
WHERE id = :job_id
  AND user_id = :user_id;
```
