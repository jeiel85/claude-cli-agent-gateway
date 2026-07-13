# 15. Risk Register

| ID | 위험 | 영향 | 가능성 | 대응 | 출시 차단 |
|---|---|---:|---:|---|---|
| R-01 | 개인 OAuth를 공용 사용자 요청에 중계 | 매우 큼 | 중간 | PERSONAL/TEAM 모드 강제 분리 | 예 |
| R-02 | 위험 built-in tool 노출 | 매우 큼 | 중간 | `--tools` allowlist + deny | 예 |
| R-03 | 임의 경로 읽기 | 매우 큼 | 중간 | registry ID, canonical path | 예 |
| R-04 | OAuth/API secret 유출 | 매우 큼 | 낮음~중간 | env allowlist, secret store | 예 |
| R-05 | CLI 업데이트로 event format 변경 | 큼 | 중간 | version gate, contract test | 예 |
| R-06 | 프로세스/자식 프로세스 누수 | 큼 | 중간 | psutil tree kill, soak test | 예 |
| R-07 | 구독 rate limit | 중간 | 높음 | queue 1, 명확한 오류, 수동 retry | 아니오 |
| R-08 | 긴 분석으로 UI timeout | 중간 | 높음 | job + SSE | 예 |
| R-09 | stdout 메모리 고갈 | 큼 | 낮음 | streaming + byte cap | 예 |
| R-10 | prompt injection | 큼 | 중간 | tool 제거, content framing | 예 |
| R-11 | SQLite lock | 중간 | 중간 | WAL, short transactions | 아니오 |
| R-12 | 첨부파일 악용 | 큼 | 중간 | MIME/size/name/retention | 예 |
| R-13 | 답변 근거가 실제 코드와 불일치 | 중간 | 중간 | evidence schema, UI 경고 | 아니오 |
| R-14 | 서비스 계정이 OAuth를 못 읽음 | 중간 | 높음 | 전용 계정/token 배포 절차 | 아니오 |
| R-15 | MCP read-only 우회 | 매우 큼 | 중간 | 기본 off, P0 SQL 방어 | MCP 출시 차단 |
