"""Overkill 튜닝 — '제외: … 다름' 칩을 누르면 뜨는 '기준과 다른 값' 표(현택님 2026-12-08).

표의 줄은 :func:`threshold_preview_dialog.misfit_rows` 가 합칠 때 만든 것 그대로다(이 창은 그리기만 한다).
같은 차이를 가진 웨이퍼는 한 묶음으로 보인다(LOT 25장이 같은 조명이면 묶음 하나).
칸 테두리가 있는 표(``QTableWidget``) — 묶음 · 레시피/조명/Zone 머리줄은 세 칸을 합친 줄이다.
"""

from __future__ import annotations

from PyQt6.QtCore import QSize, Qt
from PyQt6.QtGui import QColor, QFont
from PyQt6.QtWidgets import QAbstractItemView, QDialog, QHeaderView, QTableWidget, QTableWidgetItem, QVBoxLayout

from ... import i18n
from .. import theme

__all__ = ["RecipeDiffDialog"]

_KO = i18n.KO


def _wrap(text) -> str:
    """경로(SetupPath)는 띄어쓰기가 없어 '\\' 뒤에서 접히게 한다."""
    return str(text).replace("\\", "\\​")


def _qcolor(css: str) -> QColor:
    """테마 색 글자('#rrggbb' · 'rgba(r, g, b, a)') → QColor — QColor 는 rgba() 글자를 못 읽는다(검게 칠해졌다)."""
    if css.startswith("rgba("):
        r, g, b, a = (int(float(x)) for x in css[5:-1].split(","))
        return QColor(r, g, b, a)
    return QColor(css)


class RecipeDiffDialog(QDialog):
    """``groups`` = ``[(웨이퍼 표시, ((묶음, 항목, 기준 값, 이 값), …)), …]`` — 웨이퍼 표시가 빈 글자면 묶음 줄을 안 쓴다."""

    def __init__(self, title: str, base_name: str, own_name: str, groups: list, parent=None) -> None:
        super().__init__(parent)
        self.setWindowTitle(title)
        root = QVBoxLayout(self)
        m = theme.PROFILE.page_margin // 2
        root.setContentsMargins(m, m, m, m)
        t = self.table = QTableWidget(0, 3, self)
        t.setHorizontalHeaderLabels([_KO.OVERKILL_DIFF_ITEM, _KO.OVERKILL_DIFF_BASE.format(name=base_name), own_name])
        t.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        t.setSelectionMode(QAbstractItemView.SelectionMode.NoSelection)
        t.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        t.verticalHeader().setVisible(False)
        t.setShowGrid(True)
        t.setWordWrap(True)
        head = t.horizontalHeader()
        for c in range(3):
            head.setSectionResizeMode(c, QHeaderView.ResizeMode.Stretch)
        head.sectionResized.connect(self._fit_rows)       # 칸 폭이 정해진 뒤 접힌 줄 높이를 다시
        bold = QFont(t.font())
        bold.setBold(True)
        self.cells: list = []           # 테스트용 — 값 줄 ((항목, 기준, 이 값), …)

        def span_row(text: str, tint: bool = False) -> None:
            r = t.rowCount()
            t.insertRow(r)
            it = QTableWidgetItem(text)
            it.setFont(bold)
            if tint:                    # 웨이퍼 묶음 줄 — 레시피/조명/Zone 머리줄과 구분
                it.setBackground(_qcolor(theme.ACCENT_TINT))
            t.setItem(r, 0, it)
            t.setSpan(r, 0, 1, 3)

        for label, rows in groups:
            if label:
                span_row(label, tint=True)
            sec = None
            for s, item, a, b in rows:
                if s != sec:
                    sec = s
                    span_row(s)
                r = t.rowCount()
                t.insertRow(r)
                for c, text in enumerate((item, a, b)):
                    t.setItem(r, c, QTableWidgetItem(_wrap(text)))
                self.cells.append((item, a, b))
        root.addWidget(t)
        self.setMinimumWidth(620)
        t.resizeRowsToContents()
        self.resize(680, min(640, 90 + 30 * t.rowCount()))          # 줄 높이는 칸 폭이 정해진 뒤 _fit_rows 가 맞춘다
        self._want = QSize(680, min(640, 90 + 30 * t.rowCount()))   # P16 — 시트 호스트는 sizeHint 를 본다

    def sizeHint(self) -> QSize:  # noqa: N802
        return self._want

    def _fit_rows(self, *_a) -> None:
        self.table.resizeRowsToContents()
