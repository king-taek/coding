"""부모 없는 작업 스레드 시작 — 화면 모듈의 살려 두기 세트가 끝날 때까지 수명을 잡는다.

실행 중인 QThread 가 창과 함께 파괴되면 Qt 가 앱을 강제 종료한다('Destroyed while thread is still running').
그래서 작업 스레드는 부모 없이 만들고 세트(``_LIVE*``)에 넣었다가 끝나면 뺀다(가드: ``test_thread_parent_guard``).
세트는 화면마다 따로 둔다 — 창을 닫을 때 그 화면 작업만 멈추는 데 쓰므로 하나로 합치지 않는다.
같은 세 줄(넣기 · 끝나면 빼기 · 시작)이 15곳에 있던 것을 이 함수로 모았다(C10②, 2026-12-05).
"""
from __future__ import annotations

import logging
import threading

from PyQt6.QtCore import QThread, pyqtSignal

from ..utils import nas_wait

_LOG = logging.getLogger("aoi.ui")


def start_detached(thread: QThread, live: set) -> None:
    """``thread`` 를 ``live`` 에 넣고(끝나면 뺀다) 시작한다.  신호 연결은 부르기 **전에** 마친다."""
    live.add(thread)
    thread.finished.connect(lambda: live.discard(thread))
    thread.start()


class BgCall(QThread):
    """함수 하나를 일꾼 스레드에서 부르고 ``done(세대, 결과, 오류 문구)`` 를 보낸다.

    예외면 경고 로그를 남기고 ``(gen, failed, 오류 문구)`` 를 보낸다(오류가 없으면 문구는 ``""``).
    부모 없이 만들고 :func:`start_detached` 로 띄운다.  신호는 QThread 자신의 것이라 받는 쪽에서
    ``self.sender() is not self._bg`` 로 늦게 온 옛 결과를 가를 수 있다.
    (같은 일을 하던 일꾼 네 벌 — 폴더 판정 · GL 읽기 · 사진 정보 · 폴더 목록 — 을 하나로, L14.)

    ``wait_nas`` 면 사진 폴더와 연결이 끊겨도 기다렸다 다시 읽는다(`utils/nas_wait.py`).  끝내 돌아오지 않으면
    ``nas_lost`` 에 화면에 보일 문구를 두고 ``failed`` 로 끝낸다 — 받는 쪽은 그 값을 '읽은 답' 으로 쓰지 않는다."""
    done = pyqtSignal(int, object, str)

    def __init__(self, fn, *, gen: int = 0, failed=None, wait_nas: bool = False) -> None:
        super().__init__()                  # 부모 없음(모듈 주석)
        self._stop = threading.Event()
        self._fn = nas_wait.wait_here(nas_wait.Job(self._stop))(fn) if wait_nas else fn
        self._gen, self._failed = gen, failed
        self.nas_lost = ""

    def stop(self) -> None:
        """기다리던 중이면 바로 그만둔다(``done`` 은 오지 않는다).  결과는 받는 쪽이 ``sender`` 로 버린다."""
        self._stop.set()

    def run(self) -> None:  # type: ignore[override]
        try:
            result, err = self._fn(), ""
        except nas_wait.Stopped:
            return
        except nas_wait.Lost as exc:
            result, err = self._failed, str(exc)
            self.nas_lost = err
        except Exception as exc:
            _LOG.warning("일꾼 작업 실패 — 기본값으로 이어 갑니다", exc_info=True)
            result, err = self._failed, (str(exc) or exc.__class__.__name__)
        self.done.emit(self._gen, result, err)
