# Changelog

이 프로젝트는 [Semantic Versioning](https://semver.org/lang/ko/)을 따릅니다.

## [Unreleased]

### Added

- `reference_impl/` — GOAL 9 구현 (Authentication and LAN Deployment):
  - owner 비밀번호 로그인(PBKDF2-SHA256 해시), SQLite `sessions` 테이블 기반 서버측 세션(즉시 로그아웃/폐기 가능)
  - `HttpOnly`+`Secure`+`SameSite=Strict` 세션 쿠키, double-submit CSRF 쿠키/헤더
  - `auth.enabled=true`(기본값)일 때 시크릿 누락 시, `auth.enabled=false`일 때 non-loopback bind_host이면 기동 자체를 거부하는 fail-closed 검증
  - `python -m app.main` 진입점(설정된 `app.bind_host`/`app.bind_port`로 실제 기동) 추가, README에 권장 실행 방법으로 문서화
  - Web UI 로그인 폼/로그아웃, `config/Caddyfile.example`(리버스 프록시 예시)
- `reference_impl/` — GOAL 10 구현 (Operations Hardening):
  - Prometheus text exposition 형식 `/metrics`(선택적 bearer token), `/health/ready`
  - `/api/v1/admin/status`, `/api/v1/admin/backup`(SQLite `VACUUM INTO` + 보관 개수 정리)과 `/admin.html` 관리자 화면
  - 보존 정책 백그라운드 정리(진단 7일/콘텐츠 30일/메타데이터 90일 3단계 cutoff, 만료 세션 정리)
  - 선택적 로그 파일 로테이션(`app.log_dir`)
  - job 실행 디렉터리(`data_dir/runs/<job_id>/`) 정리를 각 job 종료 시점에 수행하도록 추가(기존에 누락되어 있던 GOAL 0-8 시점의 임시파일 누수를 이번에 해소)
- `reference_impl/` — GOAL 11 구현 (Optional Read-only MCP, 범위 축소): `app/security/sql_guard.py`에 SELECT/WITH SELECT-only SQL 방어 계층(주석·문자열 리터럴 인식, 다중 문장·EXECUTE BLOCK/DDL/DML 차단)을 구현·테스트. 실제 Firebird 드라이버 연결은 `ReadonlyDbConnection` Protocol 뒤에 미구현 상태로 남겨둠 (`reference_impl/README.md`의 GOAL 11 절 참고).

### Fixed

- `Database.queue_position()`이 두 job의 `created_at`이 (Windows 시계 해상도 등으로) 동일할 때 순번을 잘못 계산하던 버그를 SQLite `rowid` 기반 tie-break로 수정.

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
