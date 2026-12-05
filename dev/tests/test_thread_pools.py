"""앱을 닫을 때 썸네일 스레드 풀의 줄 선 작업을 버린다(최적화 검토 15).

ThreadPoolExecutor 는 파이썬이 끝날 때 줄에 남은 작업을 전부 한 뒤에야 일꾼이 끝난다 — 창을 닫아도
NAS 썸네일을 다 만들 때까지 프로세스가 남았다."""
from __future__ import annotations

import threading
import time

from aoi_verification.app.ui import thread_pools


def test_shutdown_drops_queued_work_and_late_submits_quietly():
    pool = thread_pools.thread_pool(1, "test-pool")
    gate = threading.Event()
    ran = []
    first = pool.submit(gate.wait, 5)
    queued = [pool.submit(ran.append, i) for i in range(20)]
    t = time.monotonic()
    thread_pools.shutdown_all()
    assert time.monotonic() - t < 0.5                  # 기다리지 않는다
    assert all(f.cancelled() for f in queued)          # 줄 선 작업은 버렸다
    gate.set()
    assert first.result(5) is True                     # 도는 작업은 끝까지 간다
    late = pool.submit(ran.append, 99)                 # 닫는 중에 늦게 온 작업 — 예외 없이 버린다
    assert late.cancelled() and ran == []
    assert not thread_pools.alive(pool)


def test_singleton_pools_come_back_after_a_close(qapp):
    from aoi_verification.app.ui.pages import match_review_page as mr
    from aoi_verification.app.ui.widgets import scalable_image as si
    p1, l1 = si._prefetch_pool(), mr._get_thumb_loader()
    thread_pools.shutdown_all()
    p2, l2 = si._prefetch_pool(), mr._get_thumb_loader()
    assert p2 is not p1 and thread_pools.alive(p2)
    assert l2 is not l1 and thread_pools.alive(l2._pool)
    assert p2.submit(lambda: 7).result(5) == 7
