# 09. Configuration

## 1. 설정 계층

1. 코드 기본값
2. `config.yaml`
3. 환경 변수
4. Secret store

비밀값은 4번에서만 주입합니다.

## 2. 예시

실제 예시는 `config/config.example.yaml`을 참조합니다.

## 3. Agent profile

```yaml
profiles:
  quick:
    max_turns: 8
    timeout_seconds: 120
    max_output_bytes: 8388608
  standard:
    max_turns: 20
    timeout_seconds: 300
    max_output_bytes: 16777216
  deep:
    max_turns: 40
    timeout_seconds: 600
    max_output_bytes: 33554432
```

## 4. 실행 가능 파일

경로 우선순위:

1. `agent.claude.executable`
2. 애플리케이션 번들 경로 — 별도 배포할 경우
3. `PATH`

찾은 실행 파일은 시작 시 version probe를 통과해야 합니다.

## 5. Model 이름

가능하면 `sonnet`, `opus` 같은 공식 alias를 설정에 사용하고 특정 ID 고정 여부는 운영 정책으로 결정합니다.

- alias: 업데이트 자동 반영, 재현성 낮음
- full ID: 재현성 높음, 폐기 시 변경 필요

## 6. Prompt template

시스템 프롬프트는 코드 문자열이 아니라 버전 관리되는 파일로 관리합니다.

```text
prompts/code-analysis/v1/system.md
prompts/code-analysis/v1/result-schema.json
```

각 job에는 사용된 prompt version을 저장합니다.
