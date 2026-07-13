# 06. Queue, Concurrency and Cancellation

## 1. 요청 스레드에서 CLI를 실행하지 않는 이유

- 수분 동안 HTTP worker 점유
- 서버 재시작 시 상태 소실
- 취소 구현 어려움
- 다수 요청이 무제한 프로세스를 생성할 위험
- stdout 진행 이벤트 전달 곤란

## 2. 개인 모드 큐

```python
queue = asyncio.Queue(maxsize=20)
semaphore = asyncio.Semaphore(1)
```

상태 전이:

```text
queued -> starting -> running -> completed
                        |       -> failed
                        |       -> cancelled
queued ------------------------> cancelled
running -> cancelling -> cancelled
```

## 3. 공정성

기본 FIFO. 한 사용자가 큐를 독점하지 못하게 필요 시 사용자별 quota를 둡니다.

- 사용자당 queued 최대 3
- 사용자당 running 최대 1
- 전체 queue 최대 20

## 4. 프로필

| profile | max turns | timeout | thinking | 용도 |
|---|---:|---:|---:|---|
| quick | 8 | 120초 | 낮음 | 단순 위치 검색 |
| standard | 20 | 300초 | 중간 | 일반 분석 |
| deep | 40 | 600초 | 높음 | 복잡한 호출 관계 |

실제 모델별 thinking 변수는 해당 CLI 버전에서 검증된 설정만 사용합니다.

## 5. Heartbeat와 고아 작업

worker는 5초마다 `lease_expires_at`을 갱신합니다.

서버 시작 시:

- `running`인데 lease가 만료된 job을 `failed/recovered`로 변경
- 프로세스 PID가 남아 있으면 소유 서버 식별 후 종료 또는 재연결 정책 적용
- 개인 모드는 재연결하지 않고 실패 처리

## 6. Graceful Shutdown

1. 신규 job 접수 중지
2. queued 상태 유지 또는 종료 정책에 따라 취소
3. running 작업에 15초 grace period
4. 남은 Claude 프로세스 트리 종료
5. 상태 저장 후 서버 종료

## 7. Rate Limit 처리

stderr/final error에서 rate limit을 식별해 일반 오류와 분리합니다.

- 자동 무한 재시도 금지
- 사용자가 직접 재시도
- 선택적 1회 backoff: 30~90초 jitter
- 대기 중 다른 job을 앞질러 실행하지 않음

## 8. 대화 연속성

첫 버전은 Claude CLI 세션을 resume하지 않습니다.

- 보안과 재현성을 위해 각 질문은 단발 실행
- 필요한 대화 이력은 서버가 요약하여 prompt에 포함
- 전체 대화 전문을 무제한 전달하지 않음
- 최근 N개 메시지 + rolling summary 사용
