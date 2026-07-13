# 12. Test Strategy

## 1. 테스트 피라미드

### Unit

- command builder
- environment sanitizer
- workspace path validator
- stream-json parser
- final result parser
- 상태 전이
- output limiter

### Integration

실제 Claude 대신 `fake_claude.py`를 실행 파일로 사용합니다.

fake CLI 시나리오:

- 정상 stream-json
- JSON이 아닌 stderr 혼합
- partial line
- 매우 긴 line
- max turns 오류
- rate limit 오류
- hang
- 자식 프로세스 생성 후 hang
- return code 1
- result 이벤트 없음

### End-to-end

- 브라우저 질문 제출
- SSE 진행 표시
- 최종 답변
- 취소
- 재연결 후 event replay

## 2. 보안 테스트

- workspace 밖 절대경로 입력 거부
- `..` traversal
- symlink/junction escape
- UNC path 정책
- deny glob 파일
- 첨부 파일명 traversal
- oversized upload
- MIME spoofing
- prompt injection 문구가 위험 도구를 활성화하지 못함
- 부모 환경의 API key가 child에 전달되지 않음
- 다른 사용자의 job ID 조회 거부

## 3. 프로세스 테스트

- timeout 후 Claude와 자식 프로세스가 모두 종료
- cancel race condition
- 완료 직전 cancel
- 서버 shutdown
- worker crash 후 stale 상태 정리

## 4. 부하 테스트

개인 모드 목표:

- 동시 HTTP 연결 20
- queue 20
- Claude process 1
- SSE 재연결 100회에도 event 누락 없음

## 5. 계약 테스트

CLI 버전 업데이트 전 다음을 실행합니다.

- 최소 명령 옵션 인식
- stream-json event fixture 비교
- final result 추출
- tool event 추출
- non-interactive permission 동작

## 6. 합격 기준

- P0/P1 보안 테스트 100% 통과
- 프로세스 누수 0
- 취소 후 10초 내 프로세스 없음
- event sequence 중복/누락 없음
- secret scan 0건
