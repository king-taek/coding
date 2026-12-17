"""타임머신 검증(개발자 모드) — 타임머신 짝이 유사도 매치 기본 모드 점수와 어긋나는 곳을 엑셀로 낸다.

LOT 폴더들을 적고(한 줄에 하나) [시작] → 저장할 엑셀 이름을 받은 뒤 일꾼 스레드가 계산하고 쓴다.  계산은
:mod:`~...models.tm_verify`(Qt 없음).  진행은 시그널로 메인 스레드에 보내 막대에 그린다 — 모르는 동안(total ≤ 0)은
움직이는 막대(busy)다(CLAUDE.md 로딩 규칙).  작업 스레드는 부모 없이 만들고 ``_LIVE`` 가 수명을 잡는다.
"""
from __future__ import annotations

import logging
import os
import threading
from datetime import datetime
from pathlib import Path
from typing import List

from PyQt6.QtCore import QThread, pyqtSignal
from PyQt6.QtWidgets import (QDialog, QDoubleSpinBox, QHBoxLayout, QLabel, QPlainTextEdit, QProgressBar,
                             QVBoxLayout)

from ... import config, i18n
from ...models import tm_verify
from .. import theme
from ..detached import start_detached
from ..folder_picker import FolderPicker, SavePicker, start_for_scan_folder
from .neon_button import NeonButton

_KO = i18n.KO
_LOG = logging.getLogger("aoi.time_machine")
_LIVE: set = set()

# 처음 채워 두는 LOT 폴더 셋(사용자 지정 2026-12-17) — 고쳐 쓸 수 있다.
DEFAULT_LOTS = (
    r"\\k5cifsn2\k5tsvdata$\1. Conder Scan\531. NVIDIA INT\129. 4DT-TB500-H-M1\1053. TB500.INT1128 (HKD)",
    r"\\k5cifsn2\k5tsvdata$\1. Conder Scan\531. NVIDIA INT\129. 4DT-TB500-H-M1\954. TB500.INT964 (WGA)",
    r"\\k5cifsn2\k5tsvdata$\1. Conder Scan\531. NVIDIA INT\129. 4DT-TB500-H-M1\759. TB500.INT741 (HWH)",
)


class _VerifyWorker(QThread):
    progress = pyqtSignal(int, int, str)
    done = pyqtSignal(str, int, int, int)           # (엑셀 경로, 비교한 쌍, 놓침 의심, 유사도 낮음)
    failed = pyqtSignal(str)

    def __init__(self, lots: List[Path], dst: Path, high: float, low: float) -> None:
        super().__init__()                          # 부모 없음 — `_LIVE` 가 수명을 잡는다
        self._lots, self._dst, self._high, self._low = lots, Path(dst), high, low
        self._stop = threading.Event()

    def stop(self) -> None:
        self._stop.set()

    def run(self) -> None:      # type: ignore[override]
        try:
            rep = tm_verify.verify_lots(self._lots, high=self._high, low=self._low,
                                        progress=self.progress.emit, stop=self._stop.is_set)
            if self._stop.is_set():
                return
            self.progress.emit(0, 0, _KO.TMV_WRITING)
            path = tm_verify.write_report(rep, self._dst, progress=self.progress.emit)
        except Exception as exc:
            _LOG.warning("타임머신 검증 실패", exc_info=True)
            self.failed.emit(str(exc) or exc.__class__.__name__)
            return
        n_missed = sum(1 for r in rep.rows if r.flag == tm_verify.FLAG_MISSED)
        n_low = sum(1 for r in rep.rows if r.flag == tm_verify.FLAG_LOWSIM)
        self.done.emit(str(path), len(rep.rows), n_missed, n_low)


class TimeMachineVerifyDialog(QDialog):
    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setWindowTitle(_KO.TMV_TITLE)
        self._worker: _VerifyWorker | None = None
        self._closed = False
        self._lots: List[Path] = []
        self._picker = FolderPicker(self, purpose="tm_verify")
        self._picker.picked.connect(self._on_folder)
        self._save = SavePicker(self, purpose="tm_verify_save")
        self._save.picked.connect(self._on_save)
        self._build()

    def _build(self) -> None:
        root = QVBoxLayout(self)
        m = theme.PROFILE.page_margin // 2
        root.setContentsMargins(m, m, m, m)
        root.setSpacing(10)
        head = QLabel(_KO.TMV_TITLE, self)
        head.setProperty("role", "title")
        root.addWidget(head)
        body = QLabel(_KO.TMV_BODY, self)
        body.setProperty("role", "muted")
        body.setWordWrap(True)
        root.addWidget(body)
        self.edit = QPlainTextEdit(self)
        self.edit.setPlainText("\n".join(DEFAULT_LOTS))
        self.edit.setMinimumHeight(110)
        root.addWidget(self.edit)
        row = QHBoxLayout()
        row.addWidget(QLabel(_KO.TMV_HIGH, self))
        self.high = self._spin(config.CONFIG.default_threshold)
        row.addWidget(self.high)
        row.addSpacing(12)
        row.addWidget(QLabel(_KO.TMV_LOW, self))
        self.low = self._spin(config.CONFIG.default_threshold)
        row.addWidget(self.low)
        row.addStretch(1)
        self.add_btn = NeonButton(_KO.TMV_ADD, role="ghost")
        self.add_btn.clicked.connect(lambda: self._picker.open(_KO.TMV_ADD, start_for_scan_folder()))
        row.addWidget(self.add_btn)
        root.addLayout(row)
        self.bar = QProgressBar(self)
        self.bar.setTextVisible(False)
        self.bar.setRange(0, 1)
        self.bar.setValue(0)
        root.addWidget(self.bar)
        self.status = QLabel("", self)
        self.status.setProperty("role", "muted")
        self.status.setWordWrap(True)
        root.addWidget(self.status)
        btns = QHBoxLayout()
        btns.addStretch(1)
        self.close_btn = NeonButton(_KO.MSG_BTN_CLOSE, role="ghost")
        self.close_btn.clicked.connect(self.reject)
        self.start_btn = NeonButton(_KO.TMV_START, role="primary")
        self.start_btn.clicked.connect(self._on_start)
        btns.addWidget(self.close_btn)
        btns.addWidget(self.start_btn)
        root.addLayout(btns)

    def _spin(self, v: float) -> QDoubleSpinBox:
        s = QDoubleSpinBox(self)
        s.setRange(0.0, 1.0)
        s.setSingleStep(0.05)
        s.setDecimals(2)
        s.setValue(float(v))
        return s

    # ------------------------------------------------------------------
    def _on_folder(self, path: str) -> None:
        cur = self.edit.toPlainText().rstrip()
        self.edit.setPlainText((cur + "\n" if cur else "") + path)

    def _on_start(self) -> None:
        if self._worker is not None:
            self._worker.stop()
            self.status.setText(_KO.TMV_STOPPING)
            return
        lots = [Path(t.strip().strip('"')) for t in self.edit.toPlainText().splitlines() if t.strip()]
        if not lots:
            self.status.setText(_KO.TMV_NO_LOT)
            return
        self._lots = lots
        name = _KO.TMV_NAME_FMT.format(ts=datetime.now().strftime("%Y%m%d_%H%M"))
        dev = Path.home() / "Desktop" / "프로그램 개발중"
        start = str(dev / name) if dev.is_dir() else name
        self._save.open(_KO.TMV_SAVE_TITLE, start, "Excel (*.xlsx)", "xlsx")

    def _on_save(self, dst: str) -> None:
        w = _VerifyWorker(self._lots, Path(dst), self.high.value(), self.low.value())
        w.progress.connect(self._on_progress)
        w.done.connect(self._on_done)
        w.failed.connect(self._on_failed)
        self._worker = w
        self.start_btn.setText(_KO.TMV_STOP)
        self.add_btn.setEnabled(False)
        self.edit.setEnabled(False)
        self._on_progress(0, 0, _KO.TMV_READING)
        start_detached(w, _LIVE)

    def _on_progress(self, done: int, total: int, msg: str) -> None:
        if total <= 0:
            self.bar.setRange(0, 0)                  # busy — 0 에 멈춰 보이지 않게
        else:
            self.bar.setRange(0, total)
            self.bar.setValue(min(done, total))
        if msg:
            self.status.setText(msg if total <= 0 else f"{msg} — {done} / {total}")

    def _finish(self, text: str) -> None:
        self._worker = None
        self.bar.setRange(0, 1)
        self.bar.setValue(0)
        self.start_btn.setText(_KO.TMV_START)
        self.add_btn.setEnabled(True)
        self.edit.setEnabled(True)
        self.status.setText(text)

    def _on_done(self, path: str, n: int, missed: int, low: int) -> None:
        self._finish(_KO.TMV_DONE_FMT.format(n=n, missed=missed, low=low, path=path))
        if os.name == "nt":
            try:
                os.startfile(os.path.dirname(path))     # type: ignore[attr-defined]
            except OSError:
                pass

    def _on_failed(self, detail: str) -> None:
        self._finish(_KO.TMV_FAILED_FMT.format(detail=detail))

    def reject(self) -> None:
        if self._worker is not None:
            self._worker.stop()
        super().reject()
