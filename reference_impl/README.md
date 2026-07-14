# Reference Implementation

`docs/13_IMPLEMENTATION_GOALS.md`의 GOAL 0~10(저장소 기반, workspace 레지스트리, CLI probe, 스트리밍 실행, 이벤트 정규화, SQLite 작업 큐, HTTP API/SSE, 결과 계약, Web UI, 인증·LAN 배포, 운영 하드닝)이 구현되어 있습니다. GOAL 11(선택적 read-only MCP)은 SQL 방어 계층만 구현되어 있고 실제 DB 연결은 미구현입니다 — 아래 GOAL 11 절과 `docs/13_IMPLEMENTATION_GOALS.md` 참고.

## 설치

```bash
pip install -e ".[dev]"
```

`pyproject.toml`의 `dependencies`(fastapi, uvicorn, pydantic-settings[yaml], psutil, aiosqlite, jsonschema)와 `dev` extra(pytest, pytest-asyncio, httpx, ruff, mypy)가 함께 설치됩니다. 런타임만 필요하면 `pip install -e .`로 충분합니다.

## 설정

`config/config.example.yaml`을 복사해 워크스페이스 경로 등을 채운 뒤 `AGENT_GATEWAY_CONFIG` 환경 변수로 그 경로를 지정합니다(기본값은 `config.yaml`). 개별 값은 `AGENT_GATEWAY_` 접두사가 붙은 환경 변수로도 덮어쓸 수 있습니다. `CLAUDE_CODE_OAUTH_TOKEN`처럼 비밀값은 설정 파일에 두지 말고 환경 변수나 OS 자격증명 저장소에서 주입합니다.

## 인증 (GOAL 9)

기본값(`auth.enabled: true`)에서는 owner 비밀번호 로그인이 필수입니다. 서버는 `AGENT_GATEWAY_AUTH__OWNER_PASSWORD_HASH`가 없으면 시작을 거부합니다(fail closed).

```bash
python -m app.security.hash_password   # 비밀번호를 입력받아 해시를 출력합니다
```

출력된 해시를 환경 변수로 주입합니다(YAML에 두지 마세요 — `docs/07_SECURITY_MODEL.md` #6):

```bash
export AGENT_GATEWAY_AUTH__OWNER_PASSWORD_HASH='pbkdf2_sha256$600000$...$...'
```

로컬 loopback 전용으로 인증 없이 켜고 싶다면 `auth.enabled: false`로 설정할 수 있지만, 이 경우 `app.bind_host`가 loopback(`127.0.0.1`/`::1`/`localhost`)이 아니면 서버가 시작을 거부합니다 — "무인증 API 접근 거부"(`docs/13` GOAL 9 완료 조건)를 코드로 강제합니다.

세션은 `HttpOnly`+`Secure`+`SameSite=Strict` 쿠키로 발급되고 SQLite `sessions` 테이블에서 관리되어 로그아웃 시 즉시 폐기됩니다. 상태 변경 요청(`POST /api/v1/jobs`, `.../cancel`, `/auth/logout`)은 double-submit CSRF 쿠키(`csrf_token`)와 `X-CSRF-Token` 헤더가 일치해야 통과합니다.

`auth.enabled=false`의 기동 거부 검증은 **설정값** `app.bind_host`만 확인합니다. 이 값이 실제 리슨 주소와 반드시 일치하도록, 아래처럼 `python -m app.main`으로 기동하세요 — `uvicorn app.main:app --host <다른 주소>`로 직접 기동하면 이 검증을 우회할 수 있습니다(앱은 uvicorn의 `--host` 플래그를 알 방법이 없습니다).

## 시작

```bash
python -m app.main
```

`app.bind_host`/`app.bind_port`(기본 `127.0.0.1:8080`)를 그대로 사용합니다. `uvicorn app.main:app --host ... --port ...`로 직접 기동할 수도 있지만, 이 경우 `--host`/`--port`를 `config.yaml`의 `app.bind_host`/`app.bind_port`와 반드시 동일하게 맞춰야 위 fail-closed 검증이 실제 배포 상태를 반영합니다.

### LAN 배포

1. `config.yaml`에서 `auth.enabled: true`(기본값) 유지.
2. 앱은 계속 `127.0.0.1`에만 바인딩하고, `config/Caddyfile.example`처럼 리버스 프록시가 TLS를 종료하고 LAN 포트를 엽니다(`docs/10_WINDOWS_DEPLOYMENT.md` #4).
3. 인터넷으로 포트포워딩하지 않습니다(`docs/07_SECURITY_MODEL.md` #5).

## 운영 (GOAL 10)

### Health/Metrics

- `GET /health/live` — 프로세스 생존만 확인, 무인증.
- `GET /health/ready` — DB 연결·worker·CLI executable·CLI version·workspace registry를 확인해 `200`(정상) 또는 `503`(degraded)을 반환, 무인증(`docs/11_OBSERVABILITY_AND_OPERATIONS.md` #3).
- `GET /metrics` — Prometheus text exposition format(`docs/11` #2 지표 전부). `observability.metrics_token`을 설정하면 `Authorization: Bearer <token>` 필요, 미설정 시 무인증(Prometheus는 쿠키 로그인을 못 하므로) — `config/Caddyfile.example`에서 스크레이프 IP를 제한하는 예시를 참고하세요.

### 관리자 화면

`/admin.html`(owner 로그인 필요, 메인 화면 헤더의 "Admin" 링크)에서 큐 길이, 실행 중 작업과 경과 시간, 최근 실패, workspace 검증 상태, stale process(추적 중인 프로세스인데 DB가 더 이상 `running`으로 보지 않는 경우), 임시 디렉터리 사용량을 확인하고 수동 백업을 실행할 수 있습니다. 동일한 데이터는 `GET /api/v1/admin/status`로도 조회할 수 있습니다.

### 백업/복구

`POST /api/v1/admin/backup`(owner 로그인 + CSRF)이 SQLite `VACUUM INTO`로 `data_dir/backups/`에 시점 스냅샷을 만들고, `retention.backup_keep_count`(기본 7개)를 초과하는 오래된 백업을 정리합니다. **복구는 자동화되어 있지 않습니다** — 실행 중인 서비스가 열어 둔 DB 파일을 라이브로 교체하는 것은 위험도가 높기 때문입니다. 복구 절차:

1. 서비스를 중지합니다.
2. `data_dir/gateway.sqlite3`(및 `-wal`/`-shm` 파일이 있다면 함께)를 원하는 백업 파일로 교체합니다.
3. 서비스를 다시 시작합니다.

### 보존 정리 (Retention)

`retention.cleanup_interval_hours`(기본 6시간)마다 백그라운드로 실행되어 `docs/07_SECURITY_MODEL.md` #7의 보존 기간을 적용합니다: `diagnostics_days`(기본 7일) 경과 후 stderr 진단만 삭제, `content_days`(기본 30일) 경과 후 질문/답변/이벤트 삭제(메타데이터는 유지), `metadata_days`(기본 90일) 경과 후 작업 행 자체를 삭제. 만료된 로그인 세션도 같은 주기에 정리됩니다.

### 로그 로테이션

`app.log_dir`을 설정하면 기존 stdout JSON 로그에 더해 `<log_dir>/gateway.log`로도 매일 자정 로테이션되며(`retention.diagnostics_days`만큼 보관), 서비스 래퍼(NSSM/WinSW)의 자체 로테이션 없이도 동작합니다(`docs/10_WINDOWS_DEPLOYMENT.md` #3).

> **알려진 한계**: `docs/13` GOAL 10 완료 조건인 "24시간 soak test"는 실제 장시간 운영 검증이 필요한 활동이라 이 구현에 포함되어 있지 않습니다. 프로세스/임시 파일 누수 방지 로직(`app/services/claude_cli.py`의 process tree 종료, run 디렉터리 정리)은 코드로 구현·테스트되어 있지만, 실제 24시간 무중단 운영 검증은 배포 후 별도로 수행해야 합니다.

## GOAL 11 — Read-only MCP (SQL 방어 계층만)

`docs/04_CLAUDE_CLI_ADAPTER.md` §10에 따르면 GOAL 11은 Firebird DB에 접속하는 별도 read-only MCP stdio 서버(`mcp/firebird_readonly.py`)를 스폰하는 구조입니다. 이 저장소에는 실제 Firebird 서버도, 검증 가능한 드라이버도 없으므로 **범위를 의도적으로 좁혔습니다**:

- **구현됨·테스트됨**: `app/security/sql_guard.py`의 SQL 방어 로직 — `SELECT`/`WITH ... SELECT`만 허용, `EXECUTE BLOCK`/프로시저/DDL/DML/트랜잭션 제어 키워드 차단, 다중 문장(세미콜론) 차단, 주석·문자열 리터럴을 인식해 우회를 방지, 문장 길이 제한. `app/services/readonly_mcp.py`가 이 가드를 실제 연결 전에 무조건 통과시키는 얇은 래퍼(`run_readonly_query`)를 제공합니다.
- **미구현**: 실제 Firebird 연결. `ReadonlyDbConnection`(Protocol)이 드라이버가 채워 넣어야 할 인터페이스이고, 현재는 `UnconnectedReadonlyDb`가 항상 `NotConnectedError`를 던지는 자리표시자로 꽂혀 있습니다. `mcp/firebird_readonly.py`는 JSON-RPC stdio 루프를 직접 구현한 최소 골격이며, 실제 MCP 클라이언트/SDK와의 핸드셰이크는 검증되지 않았습니다.
- read-only DB 계정, read-only transaction, 별도 감사 로그(`docs/04` §10의 나머지 필수 조건)는 실제 드라이버를 연결할 때 그 드라이버 어댑터가 구현해야 합니다 — SQL 가드는 이 중 어느 것도 대신하지 않습니다.
- `agent.claude.mcp_enabled`는 `config.example.yaml`에서 계속 `false`입니다. 실제 연결 없이 활성화해도 얻는 것이 없습니다.
- **텍스트 파서의 근본적 한계**: `sql_guard`는 SQL *텍스트*만 보고 판단합니다. 문법적으로는 `SELECT`이지만 그 안에서 부작용이 있는 저장 함수를 호출하는 문장(예: `SELECT some_side_effecting_function() FROM RDB$DATABASE`)은 텍스트 수준에서 걸러낼 수 없습니다 — 이는 read-only DB 계정·read-only transaction(연결 계층에서 강제해야 함)이 커버해야 하는 영역이며, 실제 드라이버 연결 시 반드시 함께 구현해야 합니다.

실제 Firebird 연결을 붙이려면: `ReadonlyDbConnection.execute()`를 구현하는 어댑터를 작성하고(드라이버는 아직 선택되지 않음 — 공식 문서로 API를 검증한 뒤 결정할 것), `mcp/firebird_readonly.py`의 `UnconnectedReadonlyDb()` 자리에 그 어댑터를 연결한 뒤, MCP 클라이언트 핸드셰이크를 실제 `claude` CLI로 검증하세요.

## 테스트

```bash
pytest
ruff check .
mypy app mcp
```
