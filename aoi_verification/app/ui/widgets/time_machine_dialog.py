"""Defect 타임머신 화면 — 개발자 모드 전용 초안.

대상 사진 한 장(또는 Conder 폴더에서 고른 한 장)의 결함 자리를, 같은 웨이퍼의 다른 공정(Step) 폴더에서
찾아 가로 타임라인(Step 한 칸 = 한 열)으로 보인다.  계산은 :mod:`~...models.time_machine`(순수 로직)이 하고
화면은 그리기만 한다.  찾기는 워커 스레드, 진행은 시그널로 :class:`LoadingOverlay` 에 보낸다(CLAUDE.md 로딩 계약).
사진은 :class:`_ThumbJob` 스레드가 줄여서 읽는다(화면 스레드는 읽지 않는다).
"""

from __future__ import annotations

import logging
from pathlib import Path
from typing import List, Optional

from PyQt6 import sip
from PyQt6.QtCore import QObject, QSize, Qt, QThread, pyqtSignal
from PyQt6.QtGui import QImage, QImageReader, QPixmap
from PyQt6.QtWidgets import (QDialog, QFrame, QGridLayout, QHBoxLayout, QLabel, QPushButton,
                             QScrollArea, QStackedWidget, QVBoxLayout, QWidget)

from ... import i18n
from ...coords import clear_caches
from ...models import time_machine as TM
from .. import theme
from ..drop_overlay import drag_paths, drop_clear, dropped_paths
from ..drop_paths import guess_kinds, install_paste
from ..folder_picker import FilePicker, FolderPicker
from .loading_overlay import LoadingOverlay
from .neon_button import NeonButton

_LOG = logging.getLogger("aoi.time_machine")
_KO = i18n.KO
_LIVE: set = set()                 # 화면이 닫혀도 도는 스레드를 붙들어 둔다
BIG_PX = 300
SMALL_PX = 84
PICK_PX = 110
PICK_MAX = 300                     # 대상 고르기 격자에 한 번에 올리는 사진 수
COL_W = 330
OTHERS_PER_ROW = 3
OTHERS_MAX = 9


class _ThumbJob(QThread):
    """사진들을 줄여 읽어 하나씩 올린다."""
    ready = pyqtSignal(int, str, int, QImage)       # 세대, 경로, 긴 변 px, 그림

    def __init__(self, gen: int, items: list) -> None:
        super().__init__()
        self._gen, self._items = gen, list(items)
        _LIVE.add(self)
        self.finished.connect(lambda: _LIVE.discard(self))

    def run(self) -> None:      # type: ignore[override]
        for path, px in self._items:
            if self.isInterruptionRequested():
                return
            img = QImage()
            try:
                rd = QImageReader(path)
                rd.setAutoTransform(True)
                sz = rd.size()
                if sz.isValid():
                    rd.setScaledSize(sz.scaled(px, px, Qt.AspectRatioMode.KeepAspectRatio))
                img = rd.read()
            except Exception:
                _LOG.debug("썸네일 실패: %s", path, exc_info=True)
            self.ready.emit(self._gen, path, px, img)


class _SearchThread(QThread):
    """대상 → 범위 계산 → 찾기.  진행 · 끝 · 실패를 시그널로."""

    class _Sig(QObject):
        progress = pyqtSignal(int, int, str)
        done = pyqtSignal(object)
        failed = pyqtSignal(str)

    def __init__(self, target: Path, extras: list) -> None:
        super().__init__()
        self._target, self._extras = target, list(extras)
        self.signals = self._Sig()
        _LIVE.add(self)
        self.finished.connect(lambda: _LIVE.discard(self))

    def run(self) -> None:      # type: ignore[override]
        try:
            self.signals.progress.emit(0, 0, _KO.TM_LOADING)       # 범위를 모르는 동안은 busy
            scope = TM.build_scope(self._target, self._extras)
            res = TM.search(self._target, scope,
                            progress=lambda d, t, m: self.signals.progress.emit(
                                d, t, _KO.TM_LOADING_STEP_FMT.format(name=m) if m else _KO.TM_LOADING),
                            stop=self.isInterruptionRequested)
            if not self.isInterruptionRequested():
                self.signals.done.emit(res)
        except Exception as exc:
            _LOG.warning("타임머신 찾기 실패", exc_info=True)
            self.signals.failed.emit(str(exc))


class _Pic(QLabel):
    """눌러 고르는 사진 칸(칸 전체가 클릭 영역)."""
    clicked = pyqtSignal(object)
    double_clicked = pyqtSignal(object)

    def __init__(self, path: Path, px: int, parent=None) -> None:
        super().__init__(parent)
        self.path, self.px = path, px
        self.setFixedSize(px, int(px * 0.8) if px > 150 else px)
        self.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setToolTip(path.name)
        self.set_selected(False)

    def set_selected(self, on: bool) -> None:
        C = theme.TOKENS
        self.setStyleSheet(f"background: {C['elev']}; border: 2px solid {C['accent'] if on else C['line']};"
                           f" border-radius: 6px;")

    def set_image(self, img: QImage) -> None:
        if not img.isNull():
            self.setPixmap(QPixmap.fromImage(img).scaled(
                self.width() - 6, self.height() - 6, Qt.AspectRatioMode.KeepAspectRatio,
                Qt.TransformationMode.SmoothTransformation))

    def mousePressEvent(self, e):           # noqa: N802
        if e.button() == Qt.MouseButton.LeftButton:
            self.clicked.emit(self.path)

    def mouseDoubleClickEvent(self, e):     # noqa: N802
        if e.button() == Qt.MouseButton.LeftButton:
            self.double_clicked.emit(self.path)


class _Column(QFrame):
    """Step 하나의 열 — 머리 · 큰 사진 · 거리 · 다른 후보 · 경고."""

    def __init__(self, res: TM.StepResult, dlg: "TimeMachineDialog") -> None:
        super().__init__()
        C = theme.TOKENS
        self.res = res
        self._dlg = dlg
        self.setFixedWidth(COL_W)
        border = C["accent"] if res.is_target else C["line"]
        self.setStyleSheet(f"_Column {{ background: {C['panel']}; border: 2px solid {border}; border-radius: 8px; }}")
        v = QVBoxLayout(self)
        v.setContentsMargins(10, 10, 10, 10)
        v.setSpacing(6)
        title = QLabel(res.name + (f"  [{_KO.TM_TARGET_BADGE}]" if res.is_target else ""))
        title.setWordWrap(True)
        title.setStyleSheet("font-weight: 700;")
        v.addWidget(title)
        sub = [res.tool] if res.tool else []
        if res.offset_applied:
            sub.append(_KO.TM_OFFSET_FMT.format(dx=res.offset[0], dy=res.offset[1]))
        sub.append(_KO.TM_COUNT_FMT.format(n=res.n_photos))
        meta = QLabel(" · ".join(sub))
        meta.setProperty("role", "muted")
        meta.setWordWrap(True)
        v.addWidget(meta)
        if res.wafer_dirs:
            wl = QLabel(", ".join(_KO.TM_WAFER_FMT.format(name=d.name) for d in res.wafer_dirs))
            wl.setProperty("role", "muted")
            wl.setWordWrap(True)
            v.addWidget(wl)

        self._big: Optional[_Pic] = None
        self._dist = QLabel("")
        self._smalls: List[_Pic] = []
        if res.candidates:
            self._big = _Pic(res.candidates[0].path, BIG_PX)
            self._big.double_clicked.connect(dlg.open_info_requested.emit)
            dlg.want(self._big)
            v.addWidget(self._big, 0, Qt.AlignmentFlag.AlignHCenter)
            v.addWidget(self._dist)
            if len(res.candidates) > 1:
                grid = QGridLayout()
                grid.setSpacing(4)
                for i, c in enumerate(res.candidates[:OTHERS_MAX]):
                    p = _Pic(c.path, SMALL_PX)
                    p.setToolTip(f"{c.path.name}\n{_KO.TM_DIST_FMT.format(d=c.dist)}  ({c.col}, {c.row})")
                    p.clicked.connect(self._swap)
                    p.double_clicked.connect(dlg.open_info_requested.emit)
                    dlg.want(p)
                    self._smalls.append(p)
                    grid.addWidget(p, i // OTHERS_PER_ROW, i % OTHERS_PER_ROW)
                v.addLayout(grid)
            self._show(0)
        elif not res.warnings or res.warnings == [TM.W_NO_OFFSET]:
            v.addWidget(self._note(_KO.TM_NO_PAIR))
        if res.n_no_coord:
            v.addWidget(self._note(_KO.TM_NO_COORD_FMT.format(n=res.n_no_coord)))
        text = {TM.W_NO_WAFER: _KO.TM_NO_WAFER, TM.W_AMBIGUOUS: _KO.TM_WARN_AMBIGUOUS,
                TM.W_NO_OFFSET: _KO.TM_WARN_NO_OFFSET, TM.W_NOTCH: _KO.TM_WARN_NOTCH,
                TM.W_TARGET_NO_COORD: _KO.TM_WARN_TARGET_NO_COORD, TM.W_FRAME: _KO.TM_WARN_FRAME}
        for w in res.warnings:
            v.addWidget(self._note(text.get(w, w), warn=(w != TM.W_NO_WAFER)))
        v.addStretch(1)

    @staticmethod
    def _note(text: str, warn: bool = False) -> QLabel:
        lb = QLabel(text)
        lb.setWordWrap(True)
        C = theme.TOKENS
        lb.setStyleSheet(f"color: {C['warn'] if warn else C['ink2']};")
        return lb

    def _show(self, i: int) -> None:
        c = self.res.candidates[i]
        text = _KO.TM_DIST_FMT.format(d=c.dist) + f"  ({c.col}, {c.row})"
        if i == 0 and self.res.near_exact and not self.res.is_target:
            text += f"  · {_KO.TM_NEAR_EXACT}"
        self._dist.setText(text)
        for j, p in enumerate(self._smalls):
            p.set_selected(j == i)

    def _swap(self, path) -> None:
        for i, c in enumerate(self.res.candidates):
            if c.path == path and self._big is not None:
                self._big.path = c.path
                self._big.setToolTip(c.path.name)
                img = self._dlg.image_of(c.path, BIG_PX)
                if img is not None:
                    self._big.set_image(img)
                else:
                    self._dlg.want(self._big)
                    self._dlg._flush_thumbs()
                self._show(i)
                break


class TimeMachineDialog(QDialog):
    """왼쪽 메뉴 'Defect 타임머신' 화면."""

    open_info_requested = pyqtSignal(object)

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setWindowTitle(_KO.TM_TITLE)
        self.setAcceptDrops(True)
        install_paste(self, self._on_paths, self._on_no_path)
        self._target: Optional[Path] = None
        self._extras: List[Path] = []
        self._result: Optional[TM.SearchResult] = None
        self._thread: Optional[_SearchThread] = None
        self._gen = 0
        self._thumb_job: Optional[_ThumbJob] = None
        self._images: dict = {}            # (경로, px) → QImage
        self._labels: dict = {}            # (경로, px) → [_Pic]
        self._photo_picker = FilePicker(self, purpose="time_machine")
        self._photo_picker.picked.connect(self._on_photo_picked)
        self._folder_picker = FolderPicker(self, purpose="time_machine")
        self._folder_picker.picked.connect(lambda p: self.open_folder(Path(p)))
        self._add_picker = FolderPicker(self, purpose="time_machine_add")
        self._add_picker.picked.connect(lambda p: self.add_scope_folder(Path(p)))
        self._build()
        self._loading = LoadingOverlay(self)
        self._loading.cancel_requested.connect(self._cancel)

    # ------------------------------------------------------------------ 틀
    def _build(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(16, 16, 16, 16)
        root.setSpacing(10)
        top = QHBoxLayout()
        title = QLabel(_KO.TM_TITLE)
        title.setStyleSheet("font-size: 18px; font-weight: 700;")
        top.addWidget(title)
        top.addStretch(1)
        self.pick_photo_btn = NeonButton(_KO.TM_PICK_PHOTO, role="ghost")
        self.pick_photo_btn.clicked.connect(self._pick_photo)
        self.pick_folder_btn = NeonButton(_KO.TM_PICK_FOLDER, role="ghost")
        self.pick_folder_btn.clicked.connect(self._pick_folder)
        self.add_btn = NeonButton(_KO.TM_ADD_FOLDER, role="ghost")
        self.add_btn.clicked.connect(self._pick_add)
        self.again_btn = NeonButton(_KO.TM_SEARCH, role="primary")
        self.again_btn.clicked.connect(self.start_search)
        self.again_btn.setEnabled(False)
        for b in (self.pick_photo_btn, self.pick_folder_btn, self.add_btn, self.again_btn):
            b.setAutoDefault(False)
            top.addWidget(b)
        root.addLayout(top)
        self.status = QLabel("")
        self.status.setProperty("role", "muted")
        self.status.setWordWrap(True)
        root.addWidget(self.status)

        self.stack = QStackedWidget(self)
        root.addWidget(self.stack, 1)
        # 0 빈 화면
        empty = QLabel(_KO.TM_EMPTY_HINT)
        empty.setAlignment(Qt.AlignmentFlag.AlignCenter)
        empty.setProperty("role", "muted")
        self.stack.addWidget(empty)
        # 1 고르기 (웨이퍼 목록 → 사진 격자)
        self._choose_scroll = QScrollArea(self.stack)
        self._choose_scroll.setWidgetResizable(True)
        self._choose_scroll.setFrameShape(QFrame.Shape.NoFrame)
        self.stack.addWidget(self._choose_scroll)
        # 2 타임라인 — 가로 스크롤은 이 칸 안에서만
        self._line_scroll = QScrollArea(self.stack)
        self._line_scroll.setWidgetResizable(True)
        self._line_scroll.setFrameShape(QFrame.Shape.NoFrame)
        self._line_scroll.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        self.stack.addWidget(self._line_scroll)

    # ------------------------------------------------------------------ 입력
    def _pick_photo(self) -> None:
        from ...config import CONFIG
        patterns = " ".join(f"*{e}" for e in CONFIG.image_extensions)
        self._photo_picker.open(_KO.TM_PICK_TITLE, "", f"Images ({patterns})")

    def _pick_folder(self) -> None:
        self._folder_picker.open(_KO.TM_PICK_FOLDER_TITLE, "")

    def _pick_add(self) -> None:
        self._add_picker.open(_KO.TM_ADD_FOLDER_TITLE, "")

    def _on_photo_picked(self, paths: list) -> None:
        if paths:
            self.set_target(Path(paths[0]))

    def _on_paths(self, paths: list) -> None:
        """끌어놓기 · 붙여넣기 — 사진이면 대상으로, 폴더면 고르기로."""
        if not paths:
            return
        p = Path(paths[0])
        if p.is_dir():
            self.open_folder(p)
        elif p.exists():
            self.set_target(p)

    def _on_no_path(self, has_image: bool) -> None:
        self.status.setText(_KO.DROP_NO_PATH_IMAGE if has_image else _KO.DROP_NOTHING_TO_PASTE)

    def open_folder(self, folder: Path) -> None:
        """폴더(웨이퍼 · Step · LOT)에서 대상 사진을 고르게 한다 — 웨이퍼가 여럿이면 먼저 웨이퍼를."""
        waf = TM.wafer_choices(folder)
        if not waf:
            self.status.setText(_KO.TM_NO_WAFER_IN_FOLDER)
            return
        if len(waf) == 1:
            self._show_photos(waf[0][1])
            return
        box = QWidget()
        v = QVBoxLayout(box)
        v.addWidget(QLabel(_KO.TM_PICK_WAFER))
        for label, w in waf:
            b = QPushButton(label)                 # 줄 전체가 클릭 영역
            b.setMinimumHeight(44)
            b.setCursor(Qt.CursorShape.PointingHandCursor)
            b.setStyleSheet("text-align: left; padding-left: 12px;")
            b.clicked.connect(lambda _c=False, d=w: self._show_photos(d))
            v.addWidget(b)
        v.addStretch(1)
        self._choose_scroll.setWidget(box)
        self.stack.setCurrentWidget(self._choose_scroll)
        self.status.setText("")

    def _show_photos(self, wafer: Path) -> None:
        photos = TM.list_photos(wafer)
        self._new_gen()
        box = QWidget()
        v = QVBoxLayout(box)
        v.addWidget(QLabel(_KO.TM_PICK_PHOTO_FROM.format(n=len(photos)) + f" · {wafer.name}"))
        grid = QGridLayout()
        grid.setSpacing(6)
        cols = 8
        for i, p in enumerate(photos[:PICK_MAX]):
            t = _Pic(p, PICK_PX)
            t.clicked.connect(self.set_target)
            self.want(t)
            grid.addWidget(t, i // cols, i % cols)
        v.addLayout(grid)
        v.addStretch(1)
        self._choose_scroll.setWidget(box)
        self.stack.setCurrentWidget(self._choose_scroll)
        self.status.setText("")
        self._flush_thumbs()

    def add_scope_folder(self, folder: Path) -> None:
        """찾을 폴더를 더한다(Scanresult 든 다른 Conder 든) — 이미 대상이 있으면 바로 다시 찾는다."""
        if folder not in self._extras:
            self._extras.append(folder)
        if self._target is not None:
            self.start_search()
        else:
            self.status.setText(_KO.TM_EXTRA_FMT.format(n=len(self._extras)))

    def set_target(self, path) -> None:
        self._target = Path(path)
        self.start_search()

    # ------------------------------------------------------------------ 찾기
    def start_search(self) -> None:
        if self._target is None:
            return
        if self._thread is not None:
            self._thread.requestInterruption()
        clear_caches()                    # 폴더 단위 캐시 — 새 실행마다 비운다(좌표 규칙)
        self.again_btn.setEnabled(True)
        self._loading.show_overlay(_KO.TM_LOADING, cancelable=True, cancel_label=_KO.BTN_CANCEL)
        self._loading.set_progress(0, 0, _KO.TM_LOADING)
        th = _SearchThread(self._target, self._extras)
        th.signals.progress.connect(self._on_progress)
        th.signals.done.connect(self._on_done)
        th.signals.failed.connect(self._on_failed)
        self._thread = th
        th.start()

    def _cancel(self) -> None:
        if self._thread is not None:
            self._thread.requestInterruption()
        self._loading.hide_overlay()

    def _on_progress(self, done: int, total: int, msg: str) -> None:
        self._loading.set_progress(done, total, msg)

    def _on_failed(self, detail: str) -> None:
        self._loading.hide_overlay()
        self.status.setText(_KO.TM_FAILED_FMT.format(detail=detail))

    def _on_done(self, res: TM.SearchResult) -> None:
        self._loading.hide_overlay()
        self._result = res
        self._render()

    def _render(self) -> None:
        res = self._result
        if res is None:
            return
        self._new_gen()
        box = QWidget()
        h = QHBoxLayout(box)
        h.setContentsMargins(0, 0, 0, 0)
        h.setSpacing(10)
        h.setAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop)
        for sr in res.steps:
            h.addWidget(_Column(sr, self), 0, Qt.AlignmentFlag.AlignTop)
        h.addStretch(1)
        self._line_scroll.setWidget(box)
        self.stack.setCurrentWidget(self._line_scroll)
        n = len(res.steps) - 1
        text = _KO.TM_SCOPE_FMT.format(name=res.target.name, n=n) if n > 0 else _KO.TM_SCOPE_NONE
        if self._extras:
            text += " · " + _KO.TM_EXTRA_FMT.format(n=len(self._extras))
        self.status.setText(text)
        self._flush_thumbs()

    # ------------------------------------------------------------------ 사진 읽기
    def _new_gen(self) -> None:
        self._gen += 1
        if self._thumb_job is not None:
            self._thumb_job.requestInterruption()
            self._thumb_job = None
        self._labels = {}
        self._queue: list = []

    def want(self, pic: _Pic) -> None:
        key = (str(pic.path), pic.px)
        img = self._images.get(key)
        if img is not None:
            pic.set_image(img)
            return
        self._labels.setdefault(key, []).append(pic)
        if not hasattr(self, "_queue"):
            self._queue = []
        if key not in self._queue:
            self._queue.append(key)

    def image_of(self, path: Path, px: int) -> Optional[QImage]:
        return self._images.get((str(path), px))

    def _flush_thumbs(self) -> None:
        if not getattr(self, "_queue", None):
            return
        job = _ThumbJob(self._gen, list(self._queue))
        job.ready.connect(self._on_thumb)
        self._thumb_job = job
        self._queue = []
        job.start()

    def _on_thumb(self, gen: int, path: str, px: int, img: QImage) -> None:
        if gen != self._gen or img.isNull():
            return
        self._images[(path, px)] = img
        for pic in self._labels.get((path, px), ()):
            if not sip.isdeleted(pic):
                pic.set_image(img)

    # ------------------------------------------------------------------ 끌어다 놓기
    @staticmethod
    def _drop_judge(paths):
        ok = bool(guess_kinds(paths) & {"image", "folder"})
        return (_KO.DROP_PILL_OPEN_IMAGE if ok else _KO.DROP_PILL_ONLY_FOLDER_PHOTO), ok

    def hideEvent(self, event):         # noqa: N802
        drop_clear(self)
        super().hideEvent(event)

    def dragEnterEvent(self, e):        # noqa: N802
        drag_paths(self, e, self._drop_judge)

    def dragMoveEvent(self, e):         # noqa: N802
        self.dragEnterEvent(e)

    def dragLeaveEvent(self, e):        # noqa: N802
        drop_clear(self)
        e.accept()

    def dropEvent(self, e):             # noqa: N802
        p = dropped_paths(self, e)
        if p:
            self._on_paths(p)

    def done(self, r: int) -> None:     # type: ignore[override]
        """창을 닫으면 도는 찾기도 멈춘다."""
        for th in (self._thread, self._thumb_job):
            if th is not None:
                th.requestInterruption()
        super().done(r)
