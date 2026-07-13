# 14. Migration from Existing Project

기존 `app.ai.claude_runner`에서 재사용할 수 있는 개념과 버려야 할 부분을 구분합니다.

## 1. 재사용 가능

- Claude executable 탐색 아이디어
- stdin으로 prompt 전달
- `stream-json` line 파싱
- 마지막 `type=result` 추출
- 격리 harness 디렉터리
- strict MCP config
- `--no-session-persistence`
- image path를 prompt에 참조하는 흐름 — 별도 보안 검증 후

## 2. 직접 복사하지 말아야 할 부분

### 전역 `_run_lock`

웹 요청과 직접 묶지 말고 job queue로 대체합니다.

### `subprocess.run`

실시간 진행과 취소가 불가능하므로 async subprocess로 교체합니다.

### 하드코딩 `C:/Git_Source`

workspace registry로 교체합니다.

### `--allowed-tools` 단독 의존

`--tools`와 deny를 추가합니다.

### 부모 환경 전체 상속

credential leakage 방지를 위해 allowlist environment를 생성합니다.

### 자동 API fallback

운영 모드와 비용·정책이 달라지므로 명시적 provider 설정으로 변경합니다.

### CLI raw schema에 UI 직접 의존

normalizer layer를 둡니다.

## 3. 권장 추출 단위

```text
existing app.ai.claude_runner
  ├─ command construction idea
  ├─ event parsing fixtures
  └─ error messages
           ↓ 재작성
agent_gateway/providers/claude_cli/
  ├─ resolver.py
  ├─ command.py
  ├─ process.py
  ├─ parser.py
  └─ provider.py
```

## 4. 단계적 전환

1. 기존 앱에서 새 gateway를 별도 프로세스로 실행
2. 기존 `claude_runner.run()` 대신 gateway HTTP 호출 adapter 추가
3. 동일 입력을 구/신 실행기에 shadow 실행하지 말고 테스트 fixture로 비교
4. 기능별 전환
5. 안정화 후 기존 runner 제거

## 5. 결과 호환 Adapter

기존 호출부가 `ClaudeResult(text, backend, duration_ms)`를 기대한다면 다음 adapter를 둡니다.

```python
async def run_legacy(...) -> ClaudeResult:
    job = await gateway.create_job(...)
    result = await gateway.wait(job.id)
    return ClaudeResult(
        text=result.answer_markdown,
        backend=result.provider,
        duration_ms=result.duration_ms,
    )
```
