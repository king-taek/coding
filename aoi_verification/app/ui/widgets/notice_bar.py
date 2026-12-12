"""잠깐 떴다 사라지는 알림 줄 — Overkill 튜닝 · 어느 Zone 이 같이 쓴다(P13).

뺐다 · 더했다 · 이미 있다 같은 짧은 알림을 화면 안 띠로 보여 주고, ``ms`` 뒤에 접는다.
되돌릴 수 있는 알림은 [되돌리기] 를 붙인다 — 무엇을 되돌릴지는 각 화면이 쥐고, 이 띠는
버튼을 누른 사실만 ``on_undo`` 로 알린다.  두 화면이 따로 만들던 것(인자 순서 · 모서리 모양까지
달랐다)을 하나로 모았다.  모서리 · 바깥 여백은 ``frame_css`` 로 각 화면 모양을 그대로 둔다.
"""
from __future__ import annotations

from typing import Callable, Optional

from PyQt6.QtCore import QTimer
from PyQt6.QtWidgets import QFrame, QHBoxLayout, QLabel, QWidget

from ... import i18n
from .. import motion, theme
from ..undo_keys import bind_undo
from .neon_button import NeonButton

__all__ = ["NoticeBar", "notice_tint"]


def notice_tint(kind: str) -> str:
    """알림 줄 바탕 — ``info`` 파랑 · ``ok`` 초록 · ``warn`` 노랑.  Overkill · Zone 이 같이 쓴다
    (예전엔 Zone 만 경고도 파란 줄이었다 — B5 · R5②, 사용자 결정 2026-12-05).  테마가 바뀔 수
    있어 부를 때마다 읽는다."""
    return {"info": theme.ACCENT_TINT, "ok": theme.PASS_TINT, "warn": theme.WARN_TINT}[kind]


class NoticeBar(QFrame):
    """알림 띠 — ``label``(글자) · ``undo_btn``([되돌리기], Z 키 포함) · ``timer``(접는 시간)."""

    def __init__(self, parent: QWidget, *, on_undo: Callable[[], None], ms: int,
                 margins=(12, 4, 4, 4), frame_css: str = "border-radius: 6px;",
                 on_timeout: Optional[Callable[[], None]] = None,
                 undo_btn: Optional[NeonButton] = None) -> None:
        super().__init__(parent)
        self.setObjectName("notice")
        self._css, self._ms = frame_css, ms
        lay = QHBoxLayout(self)
        lay.setContentsMargins(*margins)
        lay.setSpacing(8)
        self.label = QLabel("", self)
        self.label.setStyleSheet("font-weight: 600; background: transparent;")
        lay.addWidget(self.label, 1)
        self.undo_btn = undo_btn or NeonButton(i18n.KO.OVERKILL_UNDO, role="ghost")
        self.undo_btn.clicked.connect(on_undo)
        bind_undo(self.undo_btn, on_undo)            # Z — 버튼이 보일 때(되돌릴 것이 있을 때)만 산다
        lay.addWidget(self.undo_btn)
        self._tint("info")
        self.setVisible(False)
        self.timer = QTimer(self)
        self.timer.setSingleShot(True)
        self.timer.timeout.connect(on_timeout or self.fade)

    def _tint(self, kind: str) -> None:
        self.setStyleSheet(f"QFrame#notice {{ background: {notice_tint(kind)}; {self._css} }}")

    def show_notice(self, text: str, *, kind: str = "info", undo: bool = False) -> None:
        self._tint(kind)
        self.label.setText(text)
        self.undo_btn.setVisible(undo)
        motion.banner_in(self)
        self.timer.start(self._ms)

    def fade(self) -> None:
        motion.banner_out(self)
