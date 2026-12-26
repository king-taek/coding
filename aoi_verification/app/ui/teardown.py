"""파괴 도중의 파이썬 오버라이드 보호.

★ GC 가 순환 참조(예: 창 ↔ 그 창에 이벤트 필터를 건 `SheetHost`)를 치울 때는 먼저 파이썬
  쪽 속성을 비우고(``__dict__`` 가 빈다) 그다음 C++ 객체를 지운다.  그런데 ``~QWidget`` 은
  자식을 떼어 내며 이벤트를 **필터에 통과시킨다** — 속성이 이미 사라진 필터가
  ``self._stack`` 을 읽다가 ``AttributeError`` 를 내고, PyQt6 는 슬롯·오버라이드의 미처리
  예외에서 **프로세스를 끝낸다**(실측: core dump — ``sipWrapper_clear`` →
  ``~QMainWindow`` → ``sendThroughObjectEventFilters`` → ``pyqt6_err_print`` → abort).
  앱에서는 종료 때 같은 경로를 탄다.
"""

from __future__ import annotations

import functools
import gc

from PyQt6 import sip
from PyQt6.QtCore import QTimer

_COLLECT_EVERY_MS = 1000


def collect_on_gui_thread(app) -> None:
    """파이썬의 치우기(GC)를 화면 스레드에서만 돌린다 — 앱을 켤 때 한 번 부른다.

    ★ 저절로 도는 GC 는 그때 파이썬을 돌리던 스레드에서 돈다.  사진 읽는 일꾼이 닫힌 창을 치우면 그 창의 지연 호출
      (람다)은 그 자리에서 비지만, C++ 창은 화면 스레드가 지울 때까지 남는다.  그 사이 타이머가 빈 람다를 불러
      프로세스가 통째로 꺼졌다(실측 2026-12-26: 이벤트 루프에서 창을 4 ms 마다 여닫으며 일꾼 셋을 돌리면 3번 중 3번)."""
    gc.disable()
    timer = QTimer(app)
    timer.timeout.connect(collect_if_due)
    timer.start(_COLLECT_EVERY_MS)


def collect_if_due() -> None:
    """파이썬의 세대별 기준 그대로 — 넘은 세대 가운데 가장 오래된 것까지 치운다."""
    over = [gen for gen, (n, limit) in enumerate(zip(gc.get_count(), gc.get_threshold())) if limit and n > limit]
    if over:
        gc.collect(over[-1])


def tolerate_teardown(method):
    """``eventFilter`` 용 — 파괴 도중(GC 가 속성을 비운 뒤)에 난 ``AttributeError`` 만 흡수한다.

    속성은 아직 남았는데 C++ 쪽이 먼저 지워진 필터도 같은 순간이다 — ``self.parent()`` 가 ``RuntimeError`` 를
    내고 앱이 끝났다(실측 2026-12-26: 창을 닫고 다음 창을 만들 때 GC 가 옛 창을 치우며).

    필터는 평소대로 돈다.  ``AttributeError`` 가 났고 **그때 ``__dict__`` 가 비어 있으면**
    'GC 가 비운 중' 이므로 거르지 않고 통과시킨다.  ★ 빈 ``__dict__`` 만으로 미리 건너뛰면
    안 된다 — 속성이 아예 없는 필터(`motion._InputSwallow`)는 평소에도 비어 있어 키 차단이
    통째로 꺼졌다(실측).  살아 있는 객체의 ``AttributeError`` 는 그대로 올라간다."""
    @functools.wraps(method)
    def wrapper(self, obj, event):
        try:
            return method(self, obj, event)
        except AttributeError:
            if not self.__dict__:
                return False
            raise
        except RuntimeError:
            if sip.isdeleted(self):
                return False
            raise
    return wrapper
