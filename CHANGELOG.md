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

- `scripts/gen_manifest.py` — `MANIFEST.json` 생성·검증 스크립트. git 인덱스의 추적 파일에서 `.gitignore`와 자기 자신을 제외하고, `bytes`는 워킹트리 크기가 아니라 git blob 크기(LF 정규화)를 사용합니다. `--check`는 재생성 결과를 커밋된 파일과 비교해 어긋난 항목(`+` 누락 / `-` 추적 해제 / `~` 크기 변경 / 순서·형식 차이)을 출력하고 exit 1로 종료합니다.
- `.github/workflows/manifest.yml` — 저장소의 첫 CI 워크플로. push(`main`)와 pull request에서 `gen_manifest.py --check`를 실행해 `MANIFEST.json`이 추적 파일과 어긋난 채로 머지되는 것을 막습니다. 스크립트가 표준 라이브러리만 사용하므로 의존성 설치 단계가 없습니다.

### Changed

- 최상위 `README.md`의 구현 상태를 실제 코드와 동기화: `GOAL 0~8 구현` → `GOAL 0~10 구현`, GOAL 9/10 산출물 항목 추가, GOAL 11은 "미착수"가 아니라 **SQL 방어 계층만 구현**으로 정정. 사실과 달라진 "인증 없음 — `bind_host`를 `127.0.0.1` 밖으로 열지 마세요" 경고를 삭제하고, 남은 한계를 실제 두 항목(GOAL 11 실제 DB 연결, 24시간 soak test)으로 교체.
- 최상위 `README.md`의 "중요한 운영 경계" 절이 금지 사항만 서술하던 것을 허용 범위와 함께 명시하도록 보강: 구독 소유자 본인이 자기 자격증명으로 자기 요청만 실행하는 사용은 Anthropic이 말하는 "ordinary, individual usage"에 해당해 허용되고, 금지되는 것은 제3자 요청을 개인 Free/Pro/Max 자격증명으로 중계하는 것임을 공식 문서(Claude Code — Legal and compliance) 링크와 함께 구분. 판정 기준이 서버·웹 UI 유무가 아니라 요청 주체와 자격증명의 관계임을 추가.
- `MANIFEST.json`을 현재 추적 파일 기준으로 재생성(32 → 72 항목). 초기 커밋 이후 한 번도 갱신되지 않아 실제 저장소 내용과 어긋나 있었음. 생성 규칙은 초기 커밋에서 역산: 추적 파일 전체에서 `.gitignore`와 자기 자신을 제외하고, `bytes`는 워킹트리 크기가 아니라 git blob 크기(LF 정규화 — `core.autocrlf=true` 환경에서 둘이 다름)를 사용. 기존 32개 중 21개가 바이트 단위로 동일하게 재현됨.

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
