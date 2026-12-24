"""Overkill 튜닝 — '제외: … 다름' 칩을 누르면 뜨는 '기준과 다른 값' 표(현택님 2026-12-08).

표의 줄은 :func:`threshold_preview_dialog.misfit_rows` 가 합칠 때 만든 것 그대로다(이 창은 그리기만 한다).
맨 위 '폴더' 묶음은 장비 · Job · LOT(현택님 C안) — 차이가 왜 났는지(다른 장비 · 다른 Job)가 값과 같은 표에 보인다.
같은 차이를 가진 웨이퍼는 한 묶음(LOT 25장이 같은 조명이면 묶음 하나).  이 폴더 값이 기준과 다르면 주황 굵게.
색은 앱 테마(``style.qss`` 의 ``diffTable``)를 따른다.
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
    """``folder_rows`` = ``((항목, 기준, 이 폴더), …)`` — 장비 · Job · LOT.
    ``groups`` = ``[(웨이퍼 표시, ((묶음, 항목, 기준 값, 이 값), …)), …]`` — 웨이퍼 표시가 빈 글자면 묶음 줄을 안 쓴다."""

    def __init__(self, title: str, folder_rows, groups: list, parent=None) -> None:
        super().__init__(parent)
        self.setWindowTitle(title)
        root = QVBoxLayout(self)
        m = theme.PROFILE.page_margin // 2
        root.setContentsMargins(m, m, m, m)
        t = self.table = QTableWidget(0, 3, self)
        t.setProperty("role", "diffTable")
        t.setHorizontalHeaderLabels([_KO.OVERKILL_DIFF_ITEM, _KO.OVERKILL_DIFF_BASE, _KO.OVERKILL_DIFF_OWN])
        t.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        t.setSelectionMode(QAbstractItemView.SelectionMode.NoSelection)
        t.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        t.verticalHeader().setVisible(False)
        t.setShowGrid(True)
        t.setWordWrap(True)
        head = t.horizontalHeader()
        head.setProperty("role", "diffHead")
        head.style().unpolish(head)                       # 표가 만들 때 이미 다듬은 머리줄 — 역할을 준 뒤 다시
        head.style().polish(head)
        head.setDefaultAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        for c in range(3):
            head.setSectionResizeMode(c, QHeaderView.ResizeMode.Stretch)
        head.sectionResized.connect(self._fit_rows)       # 칸 폭이 정해진 뒤 접힌 줄 높이를 다시
        bold = QFont(t.font())
        bold.setBold(True)
        self.cells: list = []           # 테스트용 — 값 줄 ((항목, 기준, 이 값), …)
        self.marked: list = []          # 테스트용 — 주황으로 칠한 이 폴더 값

        def span_row(text: str, tint: bool) -> None:
            r = t.rowCount()
            t.insertRow(r)
            it = QTableWidgetItem(text)
            it.setFont(bold)
            if tint:                    # 웨이퍼 묶음 줄 — 레시피/조명/Zone 머리줄과 구분
                it.setBackground(_qcolor(theme.ACCENT_TINT))
            else:
                it.setForeground(_qcolor(theme.INK2))
            t.setItem(r, 0, it)
            t.setSpan(r, 0, 1, 3)

        def value_row(item: str, a, b, differs: bool) -> None:
            r = t.rowCount()
            t.insertRow(r)
            for c, text in enumerate((item, a, b)):
                it = QTableWidgetItem(_wrap(text))
                if c == 0:
                    it.setForeground(_qcolor(theme.MUTE))
                elif c == 2 and differs:
                    it.setForeground(_qcolor(theme.WARN))
                    it.setFont(bold)
                    self.marked.append(b)
                t.setItem(r, c, it)
            self.cells.append((item, a, b))

        if folder_rows:
            span_row(_KO.OVERKILL_DIFF_SEC_FOLDER, False)
            for item, a, b in folder_rows:
                # 기준은 합친 폴더 전부를 ', ' 로 이은 값이다 — 그 안에 있거나 한쪽을 모르면 다른 값이 아니다
                value_row(item, a, b, _KO.OVERKILL_DIFF_UNKNOWN not in (a, b)
                          and not set(b.split(", ")) <= set(a.split(", ")))
        for label, rows in groups:
            if label:
                span_row(label, True)
            sec = None
            for s, item, a, b in rows:
                if s != sec:
                    sec = s
                    span_row(s, False)
                value_row(item, a, b, a != b)
        root.addWidget(t)
        self.setMinimumWidth(620)
        t.resizeRowsToContents()
        self.resize(680, min(640, 90 + 30 * t.rowCount()))          # 줄 높이는 칸 폭이 정해진 뒤 _fit_rows 가 맞춘다
        self._want = QSize(680, min(640, 90 + 30 * t.rowCount()))   # P16 — 시트 호스트는 sizeHint 를 본다

    def sizeHint(self) -> QSize:  # noqa: N802
        return self._want

    def _fit_rows(self, *_a) -> None:
        self.table.resizeRowsToContents()

    def showEvent(self, ev) -> None:  # noqa: N802
        """세 칸은 차례로 넓어진다 — 줄이 많으면 셋째 칸이 아직 30px 일 때 잰 높이가 남아 접힌 줄이 세 배로 커졌다."""
        super().showEvent(ev)
        self._fit_rows()
