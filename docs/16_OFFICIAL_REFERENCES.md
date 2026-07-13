# 16. Official References

설계 작성 시 확인한 Anthropic 공식 문서입니다. CLI 옵션은 업데이트될 수 있으므로 구현 시점과 업그레이드 시점에 다시 검증해야 합니다.

1. Claude Code CLI reference  
   https://code.claude.com/docs/en/cli-reference

2. Claude Code authentication  
   https://code.claude.com/docs/en/iam

3. Claude Code settings and permissions  
   https://code.claude.com/docs/en/settings

4. Claude Code legal and compliance  
   https://code.claude.com/docs/en/legal-and-compliance

## 확인된 핵심 사항

- `-p`/`--print`는 비대화식 출력 모드입니다.
- `--output-format`은 `text`, `json`, `stream-json`을 지원합니다.
- `--no-session-persistence`, `--max-turns`, `--strict-mcp-config`, `--add-dir`가 제공됩니다.
- `--allowed-tools`는 자동 승인 규칙이며 사용 가능한 도구를 제한하려면 `--tools`를 사용해야 합니다.
- 인증 우선순위상 `ANTHROPIC_API_KEY`가 존재하면 비대화식 모드에서 사용될 수 있으므로 OAuth 전용 프로세스는 환경을 정리해야 합니다.
- `CLAUDE_CODE_OAUTH_TOKEN`은 `claude setup-token`으로 생성할 수 있습니다.
- Free/Pro/Max OAuth 자격증명으로 제3자 사용자의 요청을 중계하는 제품·서비스는 허용되지 않는다고 공식 문서에 명시되어 있습니다.
