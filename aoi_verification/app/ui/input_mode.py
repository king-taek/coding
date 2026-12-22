"""지금 마우스로 쓰는 중인지 키보드로 쓰는 중인지 — 포커스 링을 언제 그릴지 정한다.

버튼 테두리를 없앤 뒤(음영안) 마우스로 누르기만 해도 굵은 파란 테두리가 새로 생겨 남았다
(현택님 2026-12-22 '버튼 눌렀을 때 이상해졌어').  링은 Tab · 방향키로 옮겨 다니는 사람에게 필요한
표시라, 마지막 조작이 마우스였으면 그리지 않는다(웹의 :focus-visible 과 같은 규칙)."""

from __future__ import annotations

from PyQt6.QtCore import QEvent, QObject, Qt
from PyQt6.QtWidgets import QApplication, QPushButton, QScrollArea, QStyle

from .teardown import tolerate_teardown

# 포커스를 옮기는 키 — 방향키는 배타 선택 줄(OptionGroup)이 쓴다.
_MOVE_KEYS = (Qt.Key.Key_Tab, Qt.Key.Key_Backtab, Qt.Key.Key_Left, Qt.Key.Key_Right,
              Qt.Key.Key_Up, Qt.Key.Key_Down)
_mouse = False


def ring_visible() -> bool:
    return not _mouse


def set_mouse(on: bool) -> None:
    global _mouse
    _mouse = bool(on)


class InputModeWatcher(QObject):
    """창(QWindow)에 온 누름만 본다 — 앱 전체 필터는 모든 이벤트마다 파이썬을 부른다."""

    def __init__(self, window) -> None:
        super().__init__(window)
        window.windowHandle().installEventFilter(self)
        QApplication.instance().focusChanged.connect(self._on_focus)

    @tolerate_teardown
    def eventFilter(self, obj, event):  # noqa: N802
        t = event.type()
        if t == QEvent.Type.MouseButtonPress:
            set_mouse(True)
        elif t == QEvent.Type.KeyPress and event.key() in _MOVE_KEYS:
            set_mouse(False)
        return False

    def _on_focus(self, _old, new) -> None:
        # 스크롤 칸은 빈 곳을 눌러도 포커스를 받아 목록 전체에 테두리가 둘렸다.
        if isinstance(new, QScrollArea) and bool(new.property("quietFocus")) == ring_visible():
            new.setProperty("quietFocus", not ring_visible())
            new.style().unpolish(new)
            new.style().polish(new)


class QuietFocusButton(QPushButton):
    """마우스로 쓰는 동안 QSS ``:focus`` 를 안 타는 버튼 — 포커스 자체는 그대로 받는다."""

    def initStyleOption(self, option) -> None:  # noqa: N802
        super().initStyleOption(option)
        if not ring_visible():
            option.state &= ~QStyle.StateFlag.State_HasFocus
