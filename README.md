# Claude CLI Agent Gateway — Design Bundle

이 묶음은 **내부 웹 화면에서 질문을 제출하고, 서버가 로그인된 Claude Code CLI를 비대화식으로 실행한 뒤, `stream-json` 이벤트와 최종 답변을 웹으로 전달하는 시스템**의 구현 설계서입니다.

## 목표

- Anthropic API 키 없이, 서버 사용자의 Claude 구독 OAuth 인증으로 Claude Code CLI 실행
- 등록된 코드 저장소에 한해 `Read`, `Grep`, `Glob`만 제공
- 웹 요청과 장시간 CLI 프로세스를 분리한 작업 큐 구조
- 진행 상황, 도구 호출, 최종 결과를 SSE로 실시간 전달
- 프로세스 타임아웃, 취소, 강제 종료, 출력 크기 제한
- 개인 단일 사용자 모드와 조직 공용 모드를 명확히 분리
- 나중에 API/Bedrock/Vertex/Foundry 백엔드로 교체할 수 있는 Provider 추상화

## 중요한 운영 경계

`PERSONAL_CLI` 모드는 **한 명의 Claude 구독 소유자가 자기 업무를 위해 사용하는 형태**로 제한합니다. 이 범위 — 구독 소유자 본인이 자기 자격증명으로 자기 요청만 실행하는 사용 — 은 Anthropic이 말하는 "ordinary, individual usage"에 해당하며 정책상 허용됩니다. 웹 UI를 두는 것 자체는 문제가 되지 않습니다.

금지되는 것은 **제3자의 요청을 개인 Free/Pro/Max OAuth 자격증명으로 중계**하는 것입니다. Anthropic은 제3자 개발자가 Free/Pro/Max 자격증명으로 사용자를 대신해 요청을 라우팅하는 것을 허용하지 않으며, 사전 통지 없이 제재할 수 있다고 명시합니다([Claude Code — Legal and compliance](https://code.claude.com/docs/en/legal-and-compliance)). 공용 운영은 `TEAM_MANAGED` 모드에서 조직이 승인한 API 키, Team/Enterprise 계약 또는 지원되는 클라우드 공급자를 사용해야 합니다.

판정 기준은 서버나 웹 UI를 두었는지가 아니라 **누구의 요청이 누구의 자격증명을 타고 나가는가**입니다. 소유자 외 사용자가 생기는 시점의 전환 규칙은 `docs/01_SCOPE_AND_OPERATING_MODES.md` §3.3을 따릅니다.

## 문서 순서

1. `docs/00_EXECUTIVE_SUMMARY.md`
2. `docs/01_SCOPE_AND_OPERATING_MODES.md`
3. `docs/02_SYSTEM_ARCHITECTURE.md`
4. `docs/03_RUNTIME_SEQUENCE.md`
5. `docs/04_CLAUDE_CLI_ADAPTER.md`
6. `docs/05_HTTP_API_AND_SSE.md`
7. `docs/06_QUEUE_CONCURRENCY_AND_CANCELLATION.md`
8. `docs/07_SECURITY_MODEL.md`
9. `docs/08_DATA_MODEL.md`
10. `docs/09_CONFIGURATION.md`
11. `docs/10_WINDOWS_DEPLOYMENT.md`
12. `docs/11_OBSERVABILITY_AND_OPERATIONS.md`
13. `docs/12_TEST_STRATEGY.md`
14. `docs/13_IMPLEMENTATION_GOALS.md`
15. `docs/14_MIGRATION_FROM_EXISTING_PROJECT.md`
16. `docs/15_RISK_REGISTER.md`
17. `docs/16_OFFICIAL_REFERENCES.md`

## 참고 구현

`reference_impl/`은 설계를 코드로 옮긴 Python/FastAPI 구현입니다. `docs/13_IMPLEMENTATION_GOALS.md` 기준 GOAL 0~10이 구현되어 있습니다.

- 저장소 기반(config/logging/pytest/ruff/mypy)
- Workspace 레지스트리와 경로 허용 목록 검증
- Claude CLI probe와 명령 생성
- `asyncio.create_subprocess_exec` 기반 스트리밍 실행, 취소, 프로세스 트리 종료
- stream-json 이벤트 파싱과 정규화
- SQLite 기반 bounded job queue
- HTTP API와 SSE 이벤트 스트림
- 구조화 결과 계약(근거·불확실성 필드)
- Web UI(워크스페이스 선택, 진행 상황, 취소, 최종 결과)
- **GOAL 9** — owner 비밀번호 로그인(PBKDF2-SHA256), 서버측 세션, CSRF, fail-closed 기동 검증, 리버스 프록시 예시
- **GOAL 10** — `/metrics`와 `/health/ready`, 관리자 화면, 백업(`VACUUM INTO`), 보존 정리, 로그 로테이션

**GOAL 11 — 선택적 read-only MCP**는 범위를 좁혀 **SQL 방어 계층만** 구현되어 있습니다. `SELECT`/`WITH ... SELECT`만 허용하고 `EXECUTE BLOCK`·DDL·DML·다중 문장을 차단하는 `app/security/sql_guard.py`는 구현·테스트되었지만, 실제 Firebird 드라이버 연결은 `ReadonlyDbConnection` Protocol 뒤에 미구현으로 남아 있고 `agent.claude.mcp_enabled`는 기본 `false`입니다.

남은 한계:

- **GOAL 11 실제 DB 연결**: read-only DB 계정, read-only transaction, 별도 감사 로그는 드라이버 어댑터를 붙일 때 함께 구현해야 합니다. SQL 가드는 이들 중 어느 것도 대체하지 않습니다.
- **24시간 soak test**(GOAL 10 완료 조건): 프로세스·임시파일 누수 방지 로직은 코드로 구현·테스트되어 있으나, 장시간 무중단 운영 검증은 배포 후 별도로 수행해야 합니다.

실행 방법과 각 GOAL의 상세는 `reference_impl/README.md` 참고.

## 권장 기술 스택

- Python 3.12+
- FastAPI + Uvicorn
- Pydantic Settings
- SQLAlchemy 2.x
- SQLite WAL: 개인 모드
- PostgreSQL: 조직 모드
- psutil: 프로세스 트리 종료
- React/Vite 또는 서버 렌더링 UI
- Caddy/Nginx: LAN TLS 및 역방향 프록시
