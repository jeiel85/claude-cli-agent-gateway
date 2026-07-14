# Changelog

이 프로젝트는 [Semantic Versioning](https://semver.org/lang/ko/)을 따릅니다.

## [0.1.0] - 2026-07-14

### Added

- 설계 문서 번들(`docs/00`~`docs/16`): 범위, 아키텍처, 런타임 시퀀스, Claude CLI 어댑터, HTTP API/SSE, 큐/동시성, 보안 모델, 데이터 모델, 설정, Windows 배포, 관측성, 테스트 전략, 구현 목표, 마이그레이션, 리스크 레지스터, 공식 레퍼런스.
- `reference_impl/` — GOAL 0~8 구현:
  - 저장소 기반: config loader, structured logging, ruff/mypy/pytest 파이프라인
  - Workspace 레지스트리와 경로 허용 목록(canonical path, denied glob) 검증
  - Claude CLI executable resolver, 버전 파서, 명령 생성기, 환경 변수 sanitizer
  - `asyncio.create_subprocess_exec` 기반 스트리밍 실행기(타임아웃, 취소, 프로세스 트리 종료)
  - stream-json 이벤트 파서와 정규화 모델, 최종 결과 추출, redaction
  - SQLite(WAL) 기반 job state machine과 bounded queue, 단일 worker, 재시작 복구
  - Job 생성/조회/취소 HTTP API, workspace API, SSE 이벤트 재생과 heartbeat
  - 버전 관리된 system prompt와 구조화 결과 계약(근거·불확실성 필드, JSON Schema 검증)
  - Web UI: workspace 선택, chat composer, 진행 상황 타임라인, 취소, 최종 마크다운 렌더링

### Known limitations

- **인증 없음 (GOAL 9 미구현)**: HTTP API와 Web UI에 로그인/세션/CSRF 보호가 없습니다. `bind_host`를 `127.0.0.1` 밖으로 열지 마세요.
- **운영 하드닝 없음 (GOAL 10 미구현)**: 메트릭, admin health, 보존 정리, 로그 로테이션, 백업/복구가 없습니다.
- **선택적 read-only MCP 미구현 (GOAL 11)**: 설계상 GOAL 0~10 완료 전에는 착수하지 않습니다.
