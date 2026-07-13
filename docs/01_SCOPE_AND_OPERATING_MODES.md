# 01. Scope and Operating Modes

## 1. 포함 범위

- 질문 입력 및 대화형 웹 UI
- 프로젝트/워크스페이스 선택
- Claude Code CLI 비대화식 실행
- `Read`, `Grep`, `Glob` 기반 코드 분석
- 진행 이벤트 및 최종 답변 스트리밍
- 작업 큐, 취소, 타임아웃
- 결과 및 실행 메타데이터 저장
- 사용자별 또는 단일 소유자 접근 통제
- 향후 읽기 전용 MCP 연결을 위한 확장점

## 2. 제외 범위

첫 릴리스에서는 다음을 제외합니다.

- Claude가 코드를 직접 수정하거나 커밋하는 기능
- Bash 및 임의 프로세스 실행
- 임의 디렉터리 입력
- 브라우저 자동화
- 웹 검색
- 사용자 제공 MCP 등록
- 개인 OAuth 자격증명을 여러 직원이 공유하는 중앙 서비스

## 3. 운영 모드

### 3.1 `PERSONAL_CLI`

대상: 한 명의 소유자가 자기 PC 또는 자기 계정으로 실행하는 서비스.

- 인증: `/login`으로 저장된 구독 OAuth 또는 `CLAUDE_CODE_OAUTH_TOKEN`
- 동시 실행: 기본 1
- DB: SQLite WAL
- 네트워크: 기본 `127.0.0.1`
- LAN 공개 시 단일 소유자 인증과 TLS 필수
- API fallback: 기본 금지

### 3.2 `TEAM_MANAGED`

대상: 여러 직원이 사용하는 조직 공용 서비스.

- 인증: OIDC/SSO
- 모델 인증: 조직 승인 API 키, Bedrock, Vertex, Foundry 또는 Enterprise 구성
- 작업 큐: PostgreSQL/Redis 기반
- 사용자별 비용·한도·감사 로그
- 개인 Free/Pro/Max OAuth 요청 중계 금지

### 3.3 모드 전환 금지 규칙

서버가 `PERSONAL_CLI`로 시작된 상태에서 사용자 수만 늘리는 식으로 공용화하지 않습니다. 다음 조건 중 하나라도 충족하면 `TEAM_MANAGED`로 재배포합니다.

- 계정이 둘 이상
- 소유자 외 직원이 직접 질문 제출
- 자동화 시스템이 다수 사용자를 대신해 요청
- 서비스 SLA 또는 부서 공용 지원 도구로 운영

## 4. 주요 사용자 시나리오

### Scenario A: 코드 질문

1. 사용자가 `POS-CLIENT` 워크스페이스 선택
2. “중복 영수증 출력 경로를 찾아줘” 입력
3. Claude가 `Grep`으로 출력 함수 탐색
4. `Read`로 호출부와 구현부 확인
5. 근거 파일과 라인을 포함한 답변 생성

### Scenario B: 장애 로그와 코드 결합

1. 사용자가 로그 텍스트 첨부
2. 서버가 크기와 확장자를 검증
3. 임시 분석 디렉터리에 복사
4. 질문에 로그 파일 위치와 분석 규칙 추가
5. Claude가 로그와 등록 코드 루트만 읽음

### Scenario C: 취소

1. 사용자가 진행 중 작업의 취소 클릭
2. job 상태를 `cancelling`으로 변경
3. worker가 SIGTERM 또는 Windows 프로세스 트리 종료
4. grace period 후 강제 종료
5. 최종 상태 `cancelled` 기록
