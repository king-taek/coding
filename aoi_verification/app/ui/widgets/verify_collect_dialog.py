"""개발자 모드 — 좌표 개선안 검증 자료 · Scan 위치 찍기를 고르는 작은 창.

폴더만 고르고 닫힌다 — 실제 일(백그라운드 · 로딩바)은 메인 창이 맡는다(:attr:`action`).
"""

from __future__ import annotations

from pathlib import Path

from PyQt6.QtWidgets import QDialog, QHBoxLayout, QLabel, QLineEdit, QVBoxLayout

from ... import i18n
from ...utils import prefs as _prefs
from ...workers.verify_collect import KNOWN_REF, KNOWN_VAL
from .. import theme
from ..folder_picker import FolderPicker
from . import popup_layout
from .neon_button import NeonButton

__all__ = ["VerifyCollectDialog"]


class VerifyCollectDialog(QDialog):
    """:attr:`action` 이 결과다 — ``"collect"`` · ``"scan"`` · ``None``(닫기).  폴더는 :attr:`ref` · :attr:`val`."""

    POPUP_SMALL = True

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setWindowTitle(i18n.KO.VERIFY_TITLE)
        self.action: str | None = None
        self.ref: Path | None = None
        self.val: Path | None = None
        p = _prefs.load()
        # 폴더 고르기는 비동기(UI 스레드를 세우지 않는다 — `ui/folder_picker.py`).
        self._picker = FolderPicker(self)
        self._picker.picked.connect(self._on_picked)
        self._target: QLineEdit | None = None
        root = QVBoxLayout(self)
        m = theme.PROFILE.page_margin // 2
        root.setContentsMargins(m, m, m, m)
        root.setSpacing(10)
        head = QLabel(i18n.KO.VERIFY_TITLE, self)
        head.setProperty("role", "title")
        root.addWidget(head)
        body = QLabel(i18n.KO.VERIFY_BODY, self)
        body.setWordWrap(True)
        body.setProperty("role", "muted")
        root.addWidget(body)
        # 알려 준 검증 대상(K6 ↔ 4F-05)을 먼저, 없으면 설정 화면이 마지막으로 쓴 폴더.
        self.ref_edit = self._folder_row(root, i18n.KO.VERIFY_REF, KNOWN_REF or getattr(p, "last_ref_root", ""))
        self.val_edit = self._folder_row(root, i18n.KO.VERIFY_VAL, KNOWN_VAL or getattr(p, "last_val_root", ""))
        self.status = QLabel("", self)
        self.status.setProperty("role", "muted")
        self.status.setMinimumHeight(16)
        root.addWidget(self.status)
        self.btn_close = NeonButton(i18n.KO.VERIFY_CLOSE, role="ghost")
        self.btn_close.clicked.connect(self.reject)
        self.btn_scan = NeonButton(i18n.KO.VERIFY_SCAN, role="ghost")
        self.btn_scan.clicked.connect(self._on_scan)
        self.btn_collect = NeonButton(i18n.KO.VERIFY_COLLECT, role="primary")
        self.btn_collect.clicked.connect(self._on_collect)
        root.addLayout(popup_layout.dialog_row(
            QHBoxLayout(), cancels=[self.btn_close], others=[self.btn_scan], primaries=[self.btn_collect]))

    def _folder_row(self, root, label: str, value: str) -> QLineEdit:
        root.addWidget(QLabel(label, self))
        row = QHBoxLayout()
        edit = QLineEdit(value, self)
        row.addWidget(edit, 1)
        b = NeonButton(i18n.KO.VERIFY_BROWSE, role="ghost")
        b.setAutoDefault(False)
        b.clicked.connect(lambda _=False, e=edit: self._browse(e))
        row.addWidget(b)
        root.addLayout(row)
        return edit

    def _browse(self, edit: QLineEdit) -> None:
        self._target = edit
        self._picker.open(self.windowTitle(), edit.text().strip())

    def _on_picked(self, path: str) -> None:
        if self._target is not None:
            self._target.setText(path)

    @staticmethod
    def _dir(edit: QLineEdit) -> Path | None:
        t = edit.text().strip().strip('"')
        return Path(t) if t and Path(t).is_dir() else None

    def _on_collect(self) -> None:
        self.ref, self.val = self._dir(self.ref_edit), self._dir(self.val_edit)
        if self.ref is None or self.val is None:
            self.status.setText(i18n.KO.VERIFY_NEED_FOLDERS)
            return
        self.action = "collect"
        self.accept()

    def _on_scan(self) -> None:
        self.ref, self.val = self._dir(self.ref_edit), self._dir(self.val_edit)
        if self.val is None:
            self.status.setText(i18n.KO.VERIFY_NEED_SCAN_FOLDER)
            return
        self.action = "scan"
        self.accept()
