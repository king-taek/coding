"""설정 화면의 폴더 칸 — 칸 안 오른쪽 끝의 한 마디('웨이퍼 폴더 25개')와 '통째로 넣었나' 를 안다.

(매칭 · 설정 A안, 2026-12-31)"""

from __future__ import annotations

from os.path import commonprefix

from PyQt6.QtCore import Qt
from PyQt6.QtWidgets import QLabel, QLineEdit

from .. import motion

__all__ = ["FolderEdit"]


class FolderEdit(QLineEdit):
    _EDGE = 13              # 글자와 칸 끝 사이 — 왼쪽 경로 글자의 안여백과 같다
    _PATH_MIN = 180         # 경로 글자가 이만큼 안 남으면 한 마디를 감춘다(경로가 먼저다)

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        # 폴더를 통째로 넣었나(놓기 · 고르기 · 붙여넣기 · Enter) — 글자를 치는 중이면 거짓이다.
        self.put = False
        self._was = ""
        self._note = QLabel("", self)
        self._note.setProperty("role", "muted")
        self._note.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        self._note.hide()
        self.textEdited.connect(self._on_edited)
        self.textChanged.connect(self._on_changed)
        self.editingFinished.connect(self._on_finished)

    def note(self) -> str:
        return self._note.text()

    def set_note(self, text: str) -> None:
        if text == self._note.text():
            return
        # 입력란 안의 자식에 페이드 이펙트를 걸면 Qt 가 칠하기 경고를 낸다 — 칸 전체를 겹쳐 바꾼다(`crossfade_over`).
        before = (motion.grab_in_place(self)
                  if motion.enabled() and self.isVisible() and not self._note.text() else None)
        self._note.setText(text)
        self._place_note()
        if before is not None:
            motion.crossfade_over(self, before)

    def _place_note(self) -> None:
        w = self._note.sizeHint().width()
        on = bool(self._note.text()) and self.width() - w - 3 * self._EDGE >= self._PATH_MIN
        self._note.setVisible(on)
        self.setTextMargins(0, 0, w + self._EDGE if on else 0, 0)     # 긴 경로가 그 밑으로 들어가지 않게
        self._note.setGeometry(self.width() - self._EDGE - w, 0, w, self.height())

    def resizeEvent(self, event):  # noqa: N802
        super().resizeEvent(event)
        self._place_note()

    # ------------------------------------------------------------------
    def _on_edited(self, text: str) -> None:
        """한 번에 두 글자 이상 들어왔으면 친 것이 아니라 붙여 넣은 것이다(메뉴의 붙여넣기도 여기로 온다)."""
        old = self._was
        head = len(commonprefix([old, text]))
        tail = len(commonprefix([old[head:][::-1], text[head:][::-1]]))
        self.put = len(text) - head - tail > 1

    def _on_changed(self, text: str) -> None:           # textEdited 다음에 온다
        self._was = text

    def _on_finished(self) -> None:
        self.put = True
