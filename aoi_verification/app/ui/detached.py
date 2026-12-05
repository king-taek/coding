"""부모 없는 작업 스레드 시작 — 화면 모듈의 살려 두기 세트가 끝날 때까지 수명을 잡는다.

실행 중인 QThread 가 창과 함께 파괴되면 Qt 가 앱을 강제 종료한다('Destroyed while thread is still running').
그래서 작업 스레드는 부모 없이 만들고 세트(``_LIVE*``)에 넣었다가 끝나면 뺀다(가드: ``test_thread_parent_guard``).
세트는 화면마다 따로 둔다 — 창을 닫을 때 그 화면 작업만 멈추는 데 쓰므로 하나로 합치지 않는다.
같은 세 줄(넣기 · 끝나면 빼기 · 시작)이 15곳에 있던 것을 이 함수로 모았다(C10②, 2026-12-05).
"""
from __future__ import annotations

from PyQt6.QtCore import QThread


def start_detached(thread: QThread, live: set) -> None:
    """``thread`` 를 ``live`` 에 넣고(끝나면 뺀다) 시작한다.  신호 연결은 부르기 **전에** 마친다."""
    live.add(thread)
    thread.finished.connect(lambda: live.discard(thread))
    thread.start()
