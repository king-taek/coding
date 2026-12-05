"""화면이 오래 쥐는 썸네일 스레드 풀 — 앱을 닫을 때 줄 선 작업을 버린다(최적화 검토 15).

``ThreadPoolExecutor`` 는 파이썬이 끝날 때 일꾼을 join 하고, 일꾼은 줄에 남은 작업을 **전부** 한
뒤에야 끝난다.  그래서 창을 닫아도 줄 선 NAS 썸네일(Overkill · Zone 목록 60칸 ≈ 6 s)을 다 만들 때까지
프로세스가 남았다 — 바로 다시 켜면 둘이 겹친다.  여기서 만든 풀은 :func:`shutdown_all` 이 한꺼번에
닫는다(`MainWindow.closeEvent`).  닫힌 풀에 늦게 온 작업은 예외 대신 취소된 Future 로 버린다 —
닫는 중에 온 스크롤 · 시그널이 앱 로그에 '처리 안 된 예외' 를 남기지 않게."""
from __future__ import annotations

import weakref
from concurrent.futures import Future, ThreadPoolExecutor

__all__ = ["thread_pool", "shutdown_all", "alive"]


class _Pool(ThreadPoolExecutor):
    closed = False

    def shutdown(self, wait=True, *, cancel_futures=False):
        self.closed = True
        super().shutdown(wait=wait, cancel_futures=cancel_futures)

    def submit(self, fn, /, *args, **kwargs):
        try:
            return super().submit(fn, *args, **kwargs)
        except RuntimeError:             # 닫힌 풀 — 앱을 닫는 중이다
            f: Future = Future()
            f.cancel()
            return f


_POOLS: "weakref.WeakSet[ThreadPoolExecutor]" = weakref.WeakSet()


def thread_pool(max_workers: int, name: str) -> ThreadPoolExecutor:
    """``ThreadPoolExecutor(max_workers, thread_name_prefix=name)`` — 앱을 닫을 때 함께 닫힌다."""
    pool = _Pool(max_workers=max_workers, thread_name_prefix=name)
    _POOLS.add(pool)
    return pool


def alive(pool) -> bool:
    """모듈 하나가 계속 쓰는 풀(싱글턴)을 다시 만들어야 하나 — 닫혔으면 False(테스트처럼 창을 여러 번 닫는 경우)."""
    return pool is not None and not getattr(pool, "closed", False)


def shutdown_all() -> None:
    """줄 선 작업을 버리고 풀을 닫는다 — 이미 도는 작업 하나씩만 끝까지 간다.  기다리지 않는다."""
    for pool in list(_POOLS):
        pool.shutdown(wait=False, cancel_futures=True)
