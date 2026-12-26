"""타임머신 검증(개발자 모드) — 타임머신 짝이 유사도 매치 기본 모드 점수와 어긋나는 곳을 엑셀로 낸다.

LOT 폴더들을 적고(한 줄에 하나) [시작] → 일꾼 스레드가 계산한다.  끝나면 **의심 사진을 한 쌍씩** 띄워 ← 아님 · → 매치 로
고르게 하고(사진은 엑셀에 넣지 않는다), 다 고르거나 Esc 로 끝내면 저장할 엑셀 이름을 받아 판정과 함께 쓴다.  계산은
:mod:`~...models.tm_verify`(Qt 없음).  진행은 시그널로 메인 스레드에 보내 막대에 그린다 — 모르는 동안(total ≤ 0)은
움직이는 막대(busy)다(CLAUDE.md 로딩 규칙).  작업 스레드는 부모 없이 만들고 ``_LIVE`` 가 수명을 잡는다.
"""
from __future__ import annotations

import logging
import threading
from datetime import datetime
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor
from typing import Dict, List, Optional

from PyQt6.QtCore import QThread, Qt, pyqtSignal
from PyQt6.QtGui import QPixmap
from PyQt6.QtWidgets import (QDialog, QDoubleSpinBox, QHBoxLayout, QLabel, QPlainTextEdit, QProgressBar,
                             QVBoxLayout, QWidget)

from ... import i18n
from ...models import tm_verify
from ...utils import image_io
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


# 유사도 기준 처음값(2026-12-17 권장 — 실제 점수 분포를 본 뒤 조정): 높음 ≥ 0.70 · 낮음 < 0.40.
DEFAULT_HIGH = 0.70
DEFAULT_LOW = 0.40


class _VerifyWorker(QThread):
    progress = pyqtSignal(int, int, str)
    done = pyqtSignal(object)                       # tm_verify.Report
    failed = pyqtSignal(str)

    def __init__(self, lots: List[Path], high: float, low: float) -> None:
        super().__init__()                          # 부모 없음 — `_LIVE` 가 수명을 잡는다
        self._lots, self._high, self._low = lots, high, low
        self._stop = threading.Event()

    def stop(self) -> None:
        self._stop.set()

    def run(self) -> None:      # type: ignore[override]
        try:
            rep = tm_verify.verify_lots(self._lots, high=self._high, low=self._low,
                                        progress=self.progress.emit, stop=self._stop.is_set)
        except Exception as exc:
            _LOG.warning("타임머신 검증 실패", exc_info=True)
            self.failed.emit(str(exc) or exc.__class__.__name__)
            return
        if not self._stop.is_set():
            self.done.emit(rep)


_PHOTO_PX = 760


class _Review(QWidget):
    """의심 한 쌍씩 — 기준 사진 | 물을 사진.  답은 ``Row.answer`` 에 바로 적는다."""

    finished = pyqtSignal()                         # 끝내고 저장하자(다 골랐거나 Esc)

    def __init__(self, rows: List[tm_verify.Row], parent=None) -> None:
        super().__init__(parent)
        self.rows = rows
        self.i = next((k for k, r in enumerate(rows) if not r.answer), 0)
        self._pool = ThreadPoolExecutor(max_workers=2)
        self._futs: Dict[Path, object] = {}
        lay = QVBoxLayout(self)
        self.head = QLabel("", self)
        self.head.setProperty("role", "title")
        lay.addWidget(self.head)
        self.info = QLabel("", self)
        self.info.setWordWrap(True)
        lay.addWidget(self.info)
        photos = QHBoxLayout()
        self.left, self.right = QLabel(self), QLabel(self)
        self.cap_l, self.cap_r = QLabel("", self), QLabel("", self)
        for pic, cap in ((self.left, self.cap_l), (self.right, self.cap_r)):
            col = QVBoxLayout()
            pic.setAlignment(Qt.AlignmentFlag.AlignCenter)
            pic.setMinimumSize(_PHOTO_PX // 2, _PHOTO_PX // 2)
            cap.setProperty("role", "muted")
            cap.setAlignment(Qt.AlignmentFlag.AlignCenter)
            col.addWidget(pic, 1)
            col.addWidget(cap)
            photos.addLayout(col, 1)
        lay.addLayout(photos, 1)
        self.hint = QLabel(_KO.TMV_REVIEW_HINT, self)
        self.hint.setProperty("role", "muted")
        self.hint.setAlignment(Qt.AlignmentFlag.AlignCenter)
        lay.addWidget(self.hint)
        self.show_current()

    # -- 사진 읽기: 지금 것은 바로, 다음 둘은 미리 -------------------------
    def _load(self, p: Path):
        f = self._futs.get(p)
        if f is None:
            f = self._futs[p] = self._pool.submit(image_io.read_qimage_fit, p, _PHOTO_PX)
        return f

    def _pix(self, p: Optional[Path]) -> Optional[QPixmap]:
        if p is None:
            return None
        try:
            img = self._load(p).result()
        except Exception:
            img = None
        return QPixmap.fromImage(img) if img is not None else None

    def show_current(self) -> None:
        r = self.rows[self.i]
        self.head.setText(_KO.TMV_REVIEW_HEAD_FMT.format(k=self.i + 1, n=len(self.rows),
                                                         done=sum(1 for x in self.rows if x.answer)))
        missed = r.flag == tm_verify.FLAG_MISSED
        sim = r.best_sim if missed else r.tm_sim
        dist = r.best_dist if missed else r.tm_dist
        self.info.setText(_KO.TMV_ASK_MISSED if missed else _KO.TMV_ASK_LOWSIM)
        self.info.setText(self.info.text() + "\n" + _KO.TMV_PAIR_FMT.format(
            lot=r.lot, base=r.base_step, target=r.target_step, wafer=r.wafer,
            sim=f"{sim:.2f}" if sim is not None else "-", dist=f"{dist:.0f}" if dist is not None else "-"))
        for pic, cap, p, tag in ((self.left, self.cap_l, r.base_photo, _KO.TMV_BASE),
                                 (self.right, self.cap_r, r.subject, _KO.TMV_CANDIDATE)):
            pm = self._pix(p)
            if pm is not None:
                pic.setPixmap(pm)
            else:
                pic.setPixmap(QPixmap())
                pic.setText(_KO.TMV_NO_PHOTO)
            cap.setText(f"{tag}  {p.name if p else ''}")
        ans = {tm_verify.ANS_MATCH: _KO.TMV_ANS_MATCH, tm_verify.ANS_NO: _KO.TMV_ANS_NO}.get(r.answer, "")
        self.hint.setText(_KO.TMV_REVIEW_HINT + (f"    [{_KO.TMV_ANSWERED} {ans}]" if ans else ""))
        for k in (self.i + 1, self.i + 2):          # 다음 사진 미리 읽기
            if k < len(self.rows):
                for p in (self.rows[k].base_photo, self.rows[k].subject):
                    if p is not None:
                        self._load(p)
        for p in list(self._futs):                  # 지난 것은 버려 메모리를 묶지 않는다
            if p not in {x for k in range(max(0, self.i - 1), min(len(self.rows), self.i + 3))
                         for x in (self.rows[k].base_photo, self.rows[k].subject)}:
                self._futs.pop(p, None)

    def answer(self, ans: str) -> None:
        self.rows[self.i].answer = ans
        if self.i + 1 >= len(self.rows):
            self.finished.emit()
            return
        self.i += 1
        self.show_current()

    def back(self) -> None:
        if self.i > 0:
            self.i -= 1
            self.show_current()

    def keyPressEvent(self, e) -> None:             # noqa: N802
        k = e.key()
        if k == Qt.Key.Key_Right:
            self.answer(tm_verify.ANS_MATCH)
        elif k == Qt.Key.Key_Left:
            self.answer(tm_verify.ANS_NO)
        elif k in (Qt.Key.Key_Up, Qt.Key.Key_Backspace):
            self.back()
        elif k == Qt.Key.Key_Down:                  # 건너뛰기 — 답을 적지 않고 다음으로
            if self.i + 1 < len(self.rows):
                self.i += 1
                self.show_current()
        elif k == Qt.Key.Key_Escape:
            self.finished.emit()
        else:
            super().keyPressEvent(e)
            return
        e.accept()

    def close_pool(self) -> None:
        self._pool.shutdown(wait=False, cancel_futures=True)


class TimeMachineVerifyDialog(QDialog):
    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setWindowTitle(_KO.TMV_TITLE)
        self._worker: Optional[_VerifyWorker] = None
        self._report: Optional[tm_verify.Report] = None
        self._review: Optional[_Review] = None
        self._picker = FolderPicker(self, purpose="tm_verify")
        self._picker.picked.connect(self._on_folder)
        self._save = SavePicker(self, purpose="tm_verify_save")
        self._save.picked.connect(self._on_save)
        self._build()

    def _build(self) -> None:
        self._root = QVBoxLayout(self)
        m = theme.PROFILE.page_margin // 2
        self._root.setContentsMargins(m, m, m, m)
        self._root.setSpacing(10)
        self._setup = QWidget(self)
        root = QVBoxLayout(self._setup)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(10)
        self._root.addWidget(self._setup)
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
        self.high = self._spin(DEFAULT_HIGH)
        row.addWidget(self.high)
        row.addSpacing(12)
        row.addWidget(QLabel(_KO.TMV_LOW, self))
        self.low = self._spin(DEFAULT_LOW)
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
            # 멈춤은 화면이 먼저 풀린다 — 일꾼은 채점 중간에 스스로 끊기고, 늦게 오는 결과는 버린다.
            w, self._worker = self._worker, None
            for sig in (w.progress, w.done, w.failed):
                sig.disconnect()
            w.stop()
            self._finish(_KO.TMV_STOPPED)
            return
        lots = [Path(t.strip().strip('"')) for t in self.edit.toPlainText().splitlines() if t.strip()]
        if not lots:
            self.status.setText(_KO.TMV_NO_LOT)
            return
        w = _VerifyWorker(lots, self.high.value(), self.low.value())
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

    def _on_done(self, rep) -> None:
        self._report = rep
        rows = tm_verify.flagged(rep)
        n_missed = sum(1 for r in rows if r.flag == tm_verify.FLAG_MISSED)
        self._finish(_KO.TMV_DONE_FMT.format(n=len(rep.rows), missed=n_missed, low=len(rows) - n_missed))
        if not rows:
            self._ask_save()                         # 의심이 없어도 전체 표는 남긴다
            return
        self._review = _Review(rows, self)
        self._review.finished.connect(self._ask_save)

        def change() -> None:
            self._setup.hide()
            self._root.addWidget(self._review)
        from .. import motion
        motion.swap_over(self._setup, change)       # 준비 → 검토: 옛 모습의 사본을 얹어 흐린다(모션 후보 9)
        self._review.setFocus()

    def _on_failed(self, detail: str) -> None:
        self._finish(_KO.TMV_FAILED_FMT.format(detail=detail))

    # -- 저장 -------------------------------------------------------------
    def _ask_save(self) -> None:
        name = _KO.TMV_NAME_FMT.format(ts=datetime.now().strftime("%Y%m%d_%H%M"))
        dev = Path.home() / "Desktop" / _KO.TMV_DEV_DIR
        start = str(dev / name) if dev.is_dir() else name
        self._save.open(_KO.TMV_SAVE_TITLE, start, "Excel (*.xlsx)", "xlsx")

    def _on_save(self, dst: str) -> None:
        if self._report is None:
            return
        try:
            path = tm_verify.write_report(self._report, Path(dst))
        except Exception as exc:
            _LOG.warning("타임머신 검증 엑셀 저장 실패", exc_info=True)
            self._show_setup(_KO.TMV_FAILED_FMT.format(detail=str(exc) or exc.__class__.__name__))
            return
        self._show_setup(_KO.TMV_SAVED_FMT.format(path=path))

    def _show_setup(self, text: str) -> None:
        def change() -> None:
            if self._review is not None:
                self._review.close_pool()
                self._review.setParent(None)
                self._review.deleteLater()
                self._review = None
            self._setup.show()
            self.status.setText(text)
        if self._review is not None:
            from .. import motion
            motion.swap_over(self._review, change)  # 검토 → 준비
        else:
            change()

    def reject(self) -> None:
        if self._worker is not None:
            self._worker.stop()
        if self._review is not None:
            self._review.close_pool()
        super().reject()
