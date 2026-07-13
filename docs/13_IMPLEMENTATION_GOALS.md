# 13. Implementation Goals

각 GOAL은 독립적으로 구현·검증·커밋할 수 있는 크기로 나눕니다.

## GOAL 0 — Repository Foundation

산출물:

- Python project
- formatter/linter/type checker
- pytest
- config loader
- structured logging

완료 조건:

- `ruff`, `mypy`, `pytest` 통과
- 비밀값 없는 example config

## GOAL 1 — Workspace Registry

구현:

- workspace config model
- canonical path validation
- denied pattern
- API 목록 조회

완료 조건:

- 임의 경로를 API로 전달할 수 없음
- traversal/junction 테스트 통과

## GOAL 2 — Claude CLI Probe and Command Builder

구현:

- executable resolver
- version parser
- command builder
- environment sanitizer

완료 조건:

- 실제 프로세스 실행 없이 명령 snapshot 테스트 통과
- `--tools`, `--allowed-tools`, strict MCP 포함

## GOAL 3 — Streaming Process Runner

구현:

- async subprocess
- stdout/stderr concurrent read
- line/event limit
- timeout
- cancellation
- process tree termination

완료 조건:

- fake CLI 모든 시나리오 통과
- Windows에서 자식 프로세스 누수 없음

## GOAL 4 — Event Normalizer

구현:

- raw stream event parser
- normalized event model
- final result extraction
- redaction

완료 조건:

- known/unknown event에 안전하게 대응
- malformed line 때문에 전체 작업이 즉시 손실되지 않음

## GOAL 5 — Job State Machine and Queue

구현:

- SQLite schema
- WAL
- bounded queue
- single worker
- restart recovery

완료 조건:

- queued/running/cancelled/failed 전이 테스트
- queue full 429

## GOAL 6 — HTTP API and SSE

구현:

- create/get/cancel job
- workspace API
- SSE event replay
- heartbeat

완료 조건:

- 재연결 시 `Last-Event-ID` 이후 이벤트 수신
- 소유권 검사

## GOAL 7 — Prompt and Result Contract

구현:

- versioned system prompt
- conversation context budget
- structured result schema
- fallback raw result

완료 조건:

- 근거·불확실성 필드 검증
- prompt injection test fixture 통과

## GOAL 8 — Web UI

구현:

- workspace selector
- chat composer
- queue/running state
- progress timeline
- cancel
- final markdown

완료 조건:

- 새로고침 후 진행 job 복구
- 모바일 최소 대응

## GOAL 9 — Authentication and LAN Deployment

구현:

- owner login 또는 OIDC
- secure cookie
- CSRF
- reverse proxy config

완료 조건:

- LAN에서 TLS
- 무인증 API 접근 거부

## GOAL 10 — Operations Hardening

구현:

- metrics
- admin health
- retention cleanup
- log rotation
- backup/restore

완료 조건:

- 24시간 soak test
- 임시 파일·프로세스 누수 없음

## GOAL 11 — Optional Read-only MCP

GOAL 0~10 완료 전 착수하지 않습니다.

완료 조건:

- DB 계정 read-only
- transaction read-only
- SQL parser allowlist
- dynamic SQL/EXECUTE BLOCK 우회 테스트 통과
