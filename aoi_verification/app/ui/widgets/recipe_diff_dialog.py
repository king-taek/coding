"""Overkill 튜닝 — '제외: … 다름' 칩을 누르면 뜨는 '기준과 다른 값' 표(현택님 2026-12-08).

표의 줄은 :func:`threshold_preview_dialog.misfit_rows` 가 합칠 때 만든 것 그대로다(이 창은 그리기만 한다).
같은 차이를 가진 웨이퍼는 한 묶음으로 보인다(LOT 25장이 같은 조명이면 표 하나).
"""

from __future__ import annotations

from PyQt6.QtCore import Qt
from PyQt6.QtWidgets import QDialog, QFrame, QGridLayout, QLabel, QScrollArea, QVBoxLayout, QWidget

from ... import i18n
from .. import theme

__all__ = ["RecipeDiffDialog"]

_KO = i18n.KO


class RecipeDiffDialog(QDialog):
    """``groups`` = ``[(웨이퍼 표시, 열 제목, ((묶음, 항목, 기준 값, 이 값), …)), …]`` — 웨이퍼 표시가 빈 글자면 묶음 제목을 안 쓴다."""

    def __init__(self, title: str, base_name: str, groups: list, parent=None) -> None:
        super().__init__(parent)
        self.setWindowTitle(title)
        root = QVBoxLayout(self)
        m = theme.PROFILE.page_margin // 2
        root.setContentsMargins(m, m, m, m)
        scroll = QScrollArea(self)
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)   # 긴 값은 접는다
        body = QWidget(scroll)
        grid = QGridLayout(body)
        grid.setContentsMargins(0, 0, 0, 0)
        grid.setHorizontalSpacing(24)
        grid.setVerticalSpacing(6)
        for c, k in enumerate((3, 2, 2)):
            grid.setColumnStretch(c, k)
        self.cells: list = []           # 테스트용 — 그린 값 줄 ((항목, 기준, 이 값), …)
        r = 0
        for label, own_name, rows in groups:
            if label:
                head = QLabel(label, body)
                head.setProperty("role", "sectionHead")
                grid.addWidget(head, r, 0, 1, 3)
                r += 1
            for c, text in enumerate((_KO.OVERKILL_DIFF_ITEM, _KO.OVERKILL_DIFF_BASE.format(name=base_name), own_name)):
                h = QLabel(text, body)
                h.setProperty("role", "muted")
                grid.addWidget(h, r, c)
            r += 1
            sec = None
            for s, item, a, b in rows:
                if s != sec:
                    sec = s
                    lab = QLabel(s, body)
                    lab.setProperty("role", "sectionHead")
                    grid.addWidget(lab, r, 0, 1, 3)
                    r += 1
                for c, text in enumerate((item, a, b)):
                    # 경로(SetupPath)는 띄어쓰기가 없어 '\' 뒤에서 접히게 한다
                    v = QLabel(str(text).replace("\\", "\\\u200b"), body)
                    v.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
                    v.setWordWrap(True)
                    grid.addWidget(v, r, c)
                self.cells.append((item, a, b))
                r += 1
            grid.setRowMinimumHeight(r, 12)
            r += 1
        grid.setRowStretch(r, 1)
        scroll.setWidget(body)
        root.addWidget(scroll)
        self.setMinimumWidth(560)
        self.resize(640, min(620, 120 + 26 * r))
