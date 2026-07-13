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

`PERSONAL_CLI` 모드는 **한 명의 Claude 구독 소유자가 자기 업무를 위해 사용하는 형태**로 제한합니다. 여러 사용자의 요청을 개인 Free/Pro/Max OAuth 자격증명으로 중계하는 공용 서비스는 설계상 금지합니다. 공용 운영은 `TEAM_MANAGED` 모드에서 조직이 승인한 API 키, Team/Enterprise 계약 또는 지원되는 클라우드 공급자를 사용해야 합니다.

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

`reference_impl/`은 설계를 코드로 옮길 때 시작점으로 사용할 수 있는 Python/FastAPI 골격입니다. 완제품은 아니지만 다음 요소를 실제 코드 형태로 고정합니다.

- CLI 명령 생성
- `asyncio.create_subprocess_exec` 기반 스트리밍
- stream-json 이벤트 파싱
- bounded queue
- 작업 취소
- 경로 허용 목록 검증
- SSE 이벤트 API의 기본 형태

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
