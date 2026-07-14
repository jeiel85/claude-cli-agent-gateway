# Reference Implementation

`docs/13_IMPLEMENTATION_GOALS.md`의 GOAL 0~8(저장소 기반, workspace 레지스트리, CLI probe, 스트리밍 실행, 이벤트 정규화, SQLite 작업 큐, HTTP API/SSE, 결과 계약, Web UI)이 구현되어 있습니다. GOAL 9(인증·LAN 배포), GOAL 10(운영 하드닝), GOAL 11(선택적 read-only MCP)은 아직 미구현입니다 — 자세한 범위는 `docs/13_IMPLEMENTATION_GOALS.md` 참고.

## 설치

```bash
pip install -e ".[dev]"
```

`pyproject.toml`의 `dependencies`(fastapi, uvicorn, pydantic-settings[yaml], psutil, aiosqlite, jsonschema)와 `dev` extra(pytest, pytest-asyncio, httpx, ruff, mypy)가 함께 설치됩니다. 런타임만 필요하면 `pip install -e .`로 충분합니다.

## 설정

`config/config.example.yaml`을 복사해 워크스페이스 경로 등을 채운 뒤 `AGENT_GATEWAY_CONFIG` 환경 변수로 그 경로를 지정합니다(기본값은 `config.yaml`). 개별 값은 `AGENT_GATEWAY_` 접두사가 붙은 환경 변수로도 덮어쓸 수 있습니다. `CLAUDE_CODE_OAUTH_TOKEN`처럼 비밀값은 설정 파일에 두지 말고 환경 변수나 OS 자격증명 저장소에서 주입합니다.

## 시작

```bash
uvicorn app.main:app --host 127.0.0.1 --port 8080
```

> **보안 주의**: 이 서버는 아직 인증 계층이 없습니다(GOAL 9 미구현). 반드시 `127.0.0.1`(localhost)에만 바인딩해서 실행하고, LAN/외부에 노출하지 마세요.

## 테스트

```bash
pytest
ruff check .
mypy app
```
