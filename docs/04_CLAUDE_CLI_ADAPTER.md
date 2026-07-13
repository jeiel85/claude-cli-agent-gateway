# 04. Claude CLI Adapter

## 1. 목적

Claude CLI의 버전, 옵션, 이벤트 형식, 프로세스 종료를 애플리케이션에서 격리합니다.

## 2. 권장 명령

개념적 명령은 다음과 같습니다.

```powershell
claude -p `
  --safe-mode `
  --output-format stream-json `
  --verbose `
  --no-session-persistence `
  --model sonnet `
  --max-turns 20 `
  --permission-mode dontAsk `
  --tools "Read,Grep,Glob" `
  --allowed-tools "Read,Grep,Glob" `
  --disallowed-tools "Bash,Edit,Write,NotebookEdit,WebFetch,WebSearch" `
  --strict-mcp-config `
  --mcp-config '{"mcpServers":{}}' `
  --system-prompt-file D:\AgentGateway\data\runs\{job}\system-prompt.txt `
  --add-dir D:\Projects\POSClient
```

질문 본문은 argv가 아니라 stdin으로 보냅니다.

## 3. 옵션 선택 이유

| 옵션 | 이유 |
|---|---|
| `-p` | 대화형 UI 없이 stdout으로 결과 출력 |
| `--output-format stream-json` | 진행 상황과 최종 결과를 line event로 처리 |
| `--verbose` | 도구 호출을 포함한 충분한 이벤트 확보 |
| `--safe-mode` | 사용자/프로젝트 커스터마이징 영향을 축소 |
| `--no-session-persistence` | 분석 세션을 로컬 기록으로 남기지 않음 |
| `--tools` | 모델이 볼 수 있는 built-in tool 자체를 제한 |
| `--allowed-tools` | 허용한 도구를 비대화식으로 승인 |
| `--disallowed-tools` | 방어 심층화 및 설정 회귀 대비 |
| `--strict-mcp-config` | 외부에 등록된 사용자 MCP 무시 |
| 빈 MCP config | MCP를 기본 비활성화 |
| `--add-dir` | 등록된 코드 루트만 명시적으로 접근 허용 |
| `--max-turns` | 무한 도구 루프 방지 |

## 4. `--allowed-tools`에 대한 주의

`--allowed-tools`는 도구 실행을 승인하는 옵션이지, 도구 목록을 줄이는 옵션이 아닙니다. 사용 가능한 도구를 제한하려면 `--tools`가 필요합니다. 이 설계는 두 옵션을 함께 사용합니다.

## 5. 인증 방식

### 상속된 `/login`

웹서버 프로세스가 Claude에 로그인한 동일 OS 사용자로 실행되어야 합니다.

### 장기 OAuth 토큰

```text
CLAUDE_CODE_OAUTH_TOKEN=<secret>
```

토큰은 다음 위치 중 하나에 저장합니다.

- Windows Credential Manager
- DPAPI로 암호화한 서비스 비밀 저장소
- 조직의 Secret Manager

YAML, `.env`, DB 평문 저장은 금지합니다.

## 6. 환경 변수 정리

CLI를 실행할 때 부모 환경을 그대로 전달하지 않습니다. allowlist 방식으로 새 환경을 만듭니다.

허용 예:

- `PATH`
- `USERPROFILE` 또는 `HOME`
- `TEMP`, `TMP`
- `CLAUDE_CODE_OAUTH_TOKEN`
- 프록시와 인증서 변수 — 필요한 환경에서만
- `MAX_THINKING_TOKENS`
- `CLAUDE_CODE_SKIP_PROMPT_HISTORY=1`

차단 예:

- 불필요한 `ANTHROPIC_API_KEY`
- AWS/GCP/Azure 자격증명
- GitHub/GitLab 토큰
- 사내 DB 비밀번호

특히 `ANTHROPIC_API_KEY`가 부모 환경에 있으면 OAuth보다 우선 사용될 수 있으므로 개인 CLI 모드에서는 명시적으로 제거합니다.

## 7. 버전 게이트

시작 시 다음을 수행합니다.

1. `claude --version`
2. semver 파싱
3. `min_version` 미달 시 readiness 실패
4. 옵션 호환성이 필요한 경우 feature matrix 적용

CLI 자동 업데이트로 동작이 달라질 수 있으므로 운영 서버에서는 승인된 버전을 고정하거나 업데이트 후 smoke test를 수행합니다.

## 8. 출력 제한

- stdout line 최대: 1 MiB
- 누적 stdout 최대: 32 MiB
- stderr 최대 보존: 2 MiB
- event 개수 최대: 10,000
- 최종 answer 최대: 2 MiB

초과 시 프로세스를 중단하고 `OUTPUT_LIMIT_EXCEEDED`로 처리합니다.

## 9. 종료와 취소

### 정상 종료

- final `result` 이벤트 확인
- return code 확인
- stdout/stderr reader task 종료

### Windows 취소

1. 자식 PID와 하위 프로세스 목록 수집
2. terminate
3. 5초 대기
4. 남은 프로세스 kill

`psutil`을 사용하고, 더 강한 보장이 필요하면 Windows Job Object에 자식 프로세스를 연결합니다.

## 10. MCP 확장 원칙

MCP는 기본 비활성화입니다. 추가할 때는 서버 등록을 사용자 입력으로 받지 않습니다.

```yaml
mcp_profiles:
  firebird_readonly:
    command: python
    args: [mcp/firebird_readonly.py]
    allowed_tools:
      - mcp__firebird_readonly__query
```

필수 조건:

- read-only DB 사용자
- read-only transaction
- `SELECT`/`WITH SELECT`만 허용
- `EXECUTE BLOCK`, 프로시저, 동적 SQL 금지
- 행/시간/문장 길이 제한
- 별도 감사 로그
