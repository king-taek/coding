"""체크박스 — 체크 표시가 톡 나타나고 들어간다.

색 · 모양은 여전히 QSS 가 칠한다(``QCheckBox::indicator``).  QSS 는 상태를 한 프레임에 바꾸므로,
사용자가 눌러 바꿀 때만 표시 칸의 사본을 얹어 움직임을 보인다(모션 후보 14, 2026-12-22):
켜질 때는 새 모습이 0.6배에서 커지며 나타나고(180ms 감속), 꺼질 때는 옛 모습이 줄며 사라진다(120ms 가속).
코드가 `setChecked` 로 바꿀 때는 움직이지 않는다 — 화면을 만들거나 값을 되돌리는 중이다.
"""

from __future__ import annotations

from PyQt6.QtCore import QPointF, QRect
from PyQt6.QtWidgets import QCheckBox, QLabel, QStyle, QStyleOptionButton

from .. import motion

_POP_SCALE = 0.6
_EDGE = 3           # 표시 칸 테두리(2px) + 1 — 이만큼 안쪽만 움직인다


class CheckBox(QCheckBox):
    def nextCheckState(self) -> None:  # noqa: N802 — 사용자가 눌렀을 때만 불린다
        parent = self.parentWidget()
        if not (motion.enabled() and self.isVisible() and parent is not None):
            super().nextCheckState()
            return
        opt = QStyleOptionButton()
        self.initStyleOption(opt)
        box = self.style().subElementRect(QStyle.SubElement.SE_CheckBoxIndicator, opt, self)
        # 체크 표시만 움직인다 — 테두리까지 줄였다 키우면 그 사이 테두리가 두 겹으로 보인다.
        inner = box.adjusted(_EDGE, _EDGE, -_EDGE, -_EDGE)
        was_on = self.isChecked()
        old_box, old_inner = self._grab(box), self._grab(inner)
        super().nextCheckState()
        if self.isChecked() == was_on or inner.isEmpty():
            return
        spot = QRect(self.mapTo(parent, inner.topLeft()), inner.size())
        mid = QPointF(inner.width() / 2, inner.height() / 2)
        if self.isChecked():
            # 옛 모습으로 덮어 두고 그 위에서 새 체크가 커지며 나타난다.
            # ★ 새 모습은 덮개를 얹기 **전에** 찍는다 — 뒤에 찍으면 덮개(옛 모습)가 찍힌다.
            new_inner = self._grab(inner)
            cover = self._ghost(parent, QRect(self.mapTo(parent, box.topLeft()), box.size()), old_box)
            pop = self._ghost(parent, spot, new_inner)
            motion._run_offset_fade(pop, offset_from=(0, 0), offset_to=(0, 0), opacity_from=0.0,
                                    opacity_to=1.0, duration=motion.DUR_CHECK_POP, delay_ms=0,
                                    on_done=lambda: (cover.deleteLater(), pop.deleteLater()),
                                    scale_from=_POP_SCALE, scale_to=1.0, origin=mid)
        else:
            gone = self._ghost(parent, spot, old_inner)
            motion._run_offset_fade(gone, offset_from=(0, 0), offset_to=(0, 0), opacity_from=1.0,
                                    opacity_to=0.0, duration=motion.DUR_CHECK_OUT, delay_ms=0,
                                    on_done=gone.deleteLater, easing=motion.EASE_EXIT,
                                    scale_from=1.0, scale_to=_POP_SCALE, origin=mid)

    def _grab(self, box: QRect):
        """표시 칸이 지금 화면에 보이는 그대로(뒤 바탕까지) — `motion.grab_in_place` 와 같은 이유."""
        win = self.window()
        return win.grab(QRect(self.mapTo(win, box.topLeft()), box.size()))

    @staticmethod
    def _ghost(parent, spot: QRect, pixmap) -> QLabel:
        from PyQt6.QtCore import Qt
        ghost = QLabel(parent)
        ghost.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        ghost.setStyleSheet("background: transparent;")
        ghost.setPixmap(pixmap)
        ghost.setGeometry(spot)
        ghost.show()
        ghost.raise_()
        return ghost
