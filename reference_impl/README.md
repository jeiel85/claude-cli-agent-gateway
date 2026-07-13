# Reference Implementation Skeleton

이 코드는 완성 제품이 아니라 설계의 핵심 계약을 고정하는 시작점입니다.

## 실행 전 설치 예

```bash
pip install fastapi uvicorn pydantic-settings psutil
```

## 시작

```bash
uvicorn app.main:app --host 127.0.0.1 --port 8080
```

현재 skeleton은 메모리 job store를 사용합니다. 실제 구현에서는 SQLAlchemy repository와 인증을 연결해야 합니다.
