"""Defect 타임머신 화면(개발자 모드) — 기준 Step 웨이퍼의 결함을 하나씩 넘기며 다른 Step 의 같은 자리를 본다.

흐름은 Defect Tracking 과 같다: [LOT 폴더 선택](어디를 골라도 LOT 로 맞춘다) → 기준 Step · 웨이퍼 · 비교 칩 →
결함을 ◀ ▶(키보드 ← →) · 아래 줄로 옮기며 카드 격자(Step 한 칸 = 카드 하나)로 본다 → [이 결함 담기] →
[엑셀로 저장](담은 결함만, '사진 대조' 한 시트).  머리줄 · 알림 줄 · 빈 화면은 다른 도구 화면과 같은 틀이다
(:mod:`.tool_open_save` · :class:`.notice_bar.NoticeBar`).

계산은 :mod:`~...models.time_machine`(순수 로직): 폴더 열기 · 준비(좌표 · 보정, 웨이퍼마다 한 번)는 일꾼 스레드,
진행은 시그널로 :class:`LoadingOverlay` 에(CLAUDE.md 로딩 계약), 결함 옮기기는 준비한 표에서 찾기만 한다.
사진은 :class:`_ThumbJob` 스레드가 줄여서 읽는다(화면 스레드는 읽지 않는다).
"""

from __future__ import annotations

import logging
from datetime import datetime
from pathlib import Path
from typing import Callable, Dict, List, Optional, Tuple

from PyQt6 import sip
from PyQt6.QtCore import QEvent, QObject, QSize, Qt, QThread, QTimer, QUrl, pyqtSignal
from PyQt6.QtGui import QDesktopServices, QIcon, QImage, QImageReader, QKeySequence, QPixmap, QShortcut
from PyQt6.QtWidgets import (QComboBox, QDialog, QFrame, QGridLayout, QHBoxLayout, QLabel, QListView,
                             QListWidget, QListWidgetItem, QPushButton, QScrollArea, QStackedWidget,
                             QVBoxLayout, QWidget)

from ... import i18n
from ...coords import clear_caches
from ...models import time_machine as TM
from ...utils import paths
from ...workers import time_machine_excel as TX
from .. import theme
from ..deferred import call_later
from ..detached import BgCall, start_detached
from ..drop_overlay import drag_paths, drop_clear, dropped_paths
from ..drop_paths import guess_kinds, install_paste
from ..folder_picker import FolderPicker, SavePicker, start_for_scan_folder
from ..teardown import tolerate_teardown
from . import sheet_host as sheets
from .loading_overlay import LoadingOverlay
from .neon_button import NeonButton
from .notice_bar import NoticeBar
from .tool_open_save import EmptyOpen, SavedLine, bind_open_key
from .zone_origin_dialog import _FlowLayout

_LOG = logging.getLogger("aoi.time_machine")
_KO = i18n.KO
_LIVE: set = set()                 # 화면이 닫혀도 도는 스레드를 붙들어 둔다
_INNER_BAR = "border-radius: 6px; margin: 4px 12px 0 12px;"
NOTICE_MS = 5000
CARD_W = 290
BIG_PX = 260
SMALL_PX = 60
SMALL_MAX = 8
FILM_PX = 72
FILM_MAX = 300                     # 아래 줄에 올리는 결함 수 — 넘으면 알린다(← → 는 전부 옮긴다)
GRID_GAP = 12

_WARN_TEXT = {TM.W_AMBIGUOUS: _KO.TM_WARN_AMBIGUOUS, TM.W_NO_OFFSET: _KO.TM_WARN_NO_OFFSET,
              TM.W_NOTCH: _KO.TM_WARN_NOTCH, TM.W_TARGET_NO_COORD: _KO.TM_WARN_TARGET_NO_COORD,
              TM.W_FRAME: _KO.TM_WARN_FRAME, TM.W_EMPTY_INFO_HERE: _KO.TM_WARN_EMPTY_INFO_HERE,
              TM.W_PARTIAL_ID: _KO.TM_WARN_PARTIAL_ID}


def _nf(b):
    """버튼이 키보드 포커스를 가져가지 않게 — ← → 가 결함을 옮긴다(다른 도구 화면과 같게)."""
    b.setFocusPolicy(Qt.FocusPolicy.NoFocus)
    b.setAutoDefault(False)
    return b


def _clear(lay) -> None:
    while lay.count():
        item = lay.takeAt(0)
        w = item.widget()
        if w is not None:
            w.hide()
            w.deleteLater()
        elif item.layout() is not None:
            _clear(item.layout())


def pick_of(res: TM.StepResult, chosen: Optional[Path], tol: float) -> Tuple[Optional[TM.Candidate], str]:
    """칸의 보일 사진과 상태 — ``(후보, 상태)``.  상태: ``base`` · ``picked`` · ``match`` · ``cands`` · ``none``.

    '매칭' 은 거의 일치(``near_exact``)이거나 허용오차 안 후보가 하나뿐일 때 — 그 밖은 '후보' 로 사람이 고른다."""
    c = res.candidates
    if res.is_target:
        return (c[0] if c else None), "base"
    if chosen is not None:
        hit = next((x for x in c if x.path == chosen), None)
        if hit is not None:
            return hit, "picked"
    if not c:
        return None, "none"
    if res.near_exact or (c[0].dist <= tol and (len(c) == 1 or c[1].dist > tol)):
        return c[0], "match"
    return c[0], "cands"


class _ThumbJob(QThread):
    """사진들을 줄여 읽어 하나씩 올린다."""
    ready = pyqtSignal(int, str, int, QImage)       # 세대, 경로, 긴 변 px, 그림

    def __init__(self, gen: int, items: list) -> None:
        super().__init__()
        self._gen, self._items = gen, list(items)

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


class _Prepare(QThread):
    """기준 웨이퍼를 두고 단위들의 좌표 · 보정을 준비한다(:func:`TM.prepare`)."""

    class _Sig(QObject):
        progress = pyqtSignal(int, int, str)
        done = pyqtSignal(int, object)
        failed = pyqtSignal(int, str)

    def __init__(self, gen: int, base: TM.Unit, wafer: Path, units: list) -> None:
        super().__init__()
        self._gen, self._base, self._wafer, self._units = gen, base, wafer, list(units)
        self.signals = self._Sig()

    def run(self) -> None:      # type: ignore[override]
        try:
            self.signals.progress.emit(0, 0, _KO.TM_LOADING)       # 단위 수를 세기 전은 busy
            sess = TM.prepare(self._base, self._wafer, self._units,
                              progress=lambda d, t, m: self.signals.progress.emit(
                                  d, t, _KO.TM_LOADING_STEP_FMT.format(name=m) if m else _KO.TM_LOADING),
                              stop=self.isInterruptionRequested)
            if not self.isInterruptionRequested():
                self.signals.done.emit(self._gen, sess)
        except Exception as exc:
            _LOG.warning("타임머신 준비 실패", exc_info=True)
            self.signals.failed.emit(self._gen, str(exc) or exc.__class__.__name__)


class _Pic(QLabel):
    """사진 칸 — 누르면 ``clicked``, 두 번 누르면 ``double_clicked``(칸 전체가 클릭 영역)."""
    clicked = pyqtSignal(object)
    double_clicked = pyqtSignal(object)

    def __init__(self, path: Optional[Path], px: int, parent=None, tip: str = "") -> None:
        super().__init__(parent)
        self.path, self.px = path, px
        self.setFixedSize(px, int(px * 0.8) if px > 150 else px)
        self.setAlignment(Qt.AlignmentFlag.AlignCenter)
        if path is not None:
            self.setCursor(Qt.CursorShape.PointingHandCursor)
            self.setToolTip(f"{path.name}\n{tip}" if tip else path.name)
        self.set_selected(False)

    def set_selected(self, on: bool) -> None:
        self.setStyleSheet(f"background: {theme.ELEV}; border: 2px solid {theme.ACCENT if on else theme.LINE};"
                           f" border-radius: 6px; color: {theme.MUTE};")

    def set_image(self, img: QImage) -> None:
        if not img.isNull():
            self.setPixmap(QPixmap.fromImage(img).scaled(
                self.width() - 6, self.height() - 6, Qt.AspectRatioMode.KeepAspectRatio,
                Qt.TransformationMode.SmoothTransformation))

    def mousePressEvent(self, e):           # noqa: N802
        if e.button() == Qt.MouseButton.LeftButton and self.path is not None:
            self.clicked.emit(self.path)

    def mouseDoubleClickEvent(self, e):     # noqa: N802
        if e.button() == Qt.MouseButton.LeftButton and self.path is not None:
            self.double_clicked.emit(self.path)


class _Card(QFrame):
    """Step 하나의 카드 — 이름 · 정보 · 큰 사진 · 상태 · (후보가 여럿이면) 작은 후보 · 경고."""

    def __init__(self, res: TM.StepResult, dlg: "TimeMachineDialog") -> None:
        super().__init__()
        self.res, self._dlg = res, dlg
        self.setObjectName("tmCard")
        self.setFixedWidth(CARD_W)
        border = theme.ACCENT if res.is_target else theme.LINE
        self.setStyleSheet(f"QFrame#tmCard {{ background: {theme.PANEL}; border: 2px solid {border};"
                           f" border-radius: 8px; }}")
        v = QVBoxLayout(self)
        v.setContentsMargins(10, 10, 10, 10)
        v.setSpacing(6)
        title = QLabel((_KO.TM_BASE_BADGE + "  " if res.is_target else "") + res.name, self)
        title.setWordWrap(True)
        title.setStyleSheet("font-weight: 700; background: transparent;")
        v.addWidget(title)
        meta = [res.tool] if res.tool else []
        if res.offset_applied:
            meta.append(_KO.TM_OFFSET_FMT.format(dx=res.offset[0], dy=res.offset[1]))
        if res.wafer_dirs:
            meta.append(", ".join(_KO.TM_WAFER_FMT.format(name=TM.wafer_label(d)) for d in res.wafer_dirs))
        if meta:
            m = QLabel(" · ".join(meta), self)
            m.setProperty("role", "muted")
            m.setWordWrap(True)
            v.addWidget(m)
        chosen = dlg.choice_of(res)
        cand, state = pick_of(res, chosen, dlg.tol())
        self.big = _Pic(cand.path if cand else None, BIG_PX, self, _KO.TM_CARD_TIP)
        if cand is None:
            self.big.setText(_KO.TM_NO_PAIR)
        else:
            self.big.double_clicked.connect(dlg.open_info_requested.emit)
            dlg.want(cand.path, BIG_PX, self.big.set_image)
        v.addWidget(self.big, 0, Qt.AlignmentFlag.AlignHCenter)
        self.status = QLabel(self._status_text(cand, state), self)
        self.status.setWordWrap(True)
        tone = {"base": theme.ACCENT, "match": theme.PASS, "picked": theme.PASS, "cands": theme.WARN}.get(state, theme.MUTE)
        self.status.setStyleSheet(f"font-weight: 600; color: {tone}; background: transparent;")
        v.addWidget(self.status)
        if len(res.candidates) > 1 and not res.is_target:
            grid = QGridLayout()
            grid.setSpacing(4)
            per = max(1, (CARD_W - 20) // (SMALL_PX + 4))
            for i, c in enumerate(res.candidates[:SMALL_MAX]):
                p = _Pic(c.path, SMALL_PX, self, f"{_KO.TM_CAND_DIST_FMT.format(d=c.dist)} ({c.col}, {c.row})\n"
                                                 f"{_KO.TM_CAND_TIP}")
                p.set_selected(cand is not None and c.path == cand.path)
                p.clicked.connect(self._choose)
                p.double_clicked.connect(dlg.open_info_requested.emit)
                dlg.want(c.path, SMALL_PX, p.set_image)
                grid.addWidget(p, i // per, i % per)
            v.addLayout(grid)
        notes = [_WARN_TEXT.get(w, w) for w in res.warnings if w not in (TM.W_NO_WAFER, TM.W_KLA_INFO_EMPTY)]
        if TM.W_KLA_INFO_EMPTY in res.warnings and res.info_file is not None:
            notes.insert(0, _KO.TM_WARN_KLA_EMPTY_FMT.format(name=res.info_file.name))
        if res.n_no_coord:
            notes.append(_KO.TM_NO_COORD_FMT.format(n=res.n_no_coord))
        for t in notes:
            lb = QLabel(t, self)
            lb.setWordWrap(True)
            lb.setStyleSheet(f"color: {theme.WARN}; background: transparent;")
            v.addWidget(lb)
        v.addStretch(1)

    def _status_text(self, cand: Optional[TM.Candidate], state: str) -> str:
        res = self.res
        if state == "base":
            return _KO.TM_BASE_STATUS_FMT.format(c=cand.col, r=cand.row) if cand else _KO.TM_WARN_TARGET_NO_COORD
        if state == "picked":
            return _KO.TM_PICKED_FMT.format(d=cand.dist, c=cand.col, r=cand.row)
        if state == "match":
            return _KO.TM_MATCH_FMT.format(d=cand.dist, c=cand.col, r=cand.row)
        if state == "cands":
            return _KO.TM_CANDS_FMT.format(n=len(res.candidates), d=cand.dist)
        if TM.W_NO_WAFER in res.warnings:
            return _KO.TM_NO_WAFER
        if TM.W_TARGET_NO_COORD in res.warnings or TM.W_FRAME in res.warnings:
            return _KO.TM_NO_PAIR
        return _KO.TM_NO_PAIR_NEAR

    def _choose(self, path) -> None:
        self._dlg.choose(self.res, Path(path))


class TimeMachineDialog(QDialog):
    """왼쪽 메뉴 'Defect 타임머신' 화면."""

    open_info_requested = pyqtSignal(object)

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setWindowTitle(_KO.TM_TITLE)
        self.setAcceptDrops(True)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        install_paste(self, self._on_paths, self._on_no_path)
        self._opened: Optional[TM.Opened] = None
        self._units: List[TM.Unit] = []              # 보일 칸(기준 LOT 의 단위 + 더한 단위)
        self._extra: set = set()                     # 더한 단위의 key — 칩에 ✕
        self._hidden: set = set()                    # 비교 칩으로 숨긴 단위 key
        self._base: Optional[TM.Unit] = None
        self._wafer: Optional[Path] = None
        self._start_photo: Optional[Path] = None
        self._session: Optional[TM.Session] = None
        self._idx = 0
        self._result: Optional[TM.SearchResult] = None
        self._basket: List[Path] = []                # 담은 기준 사진(담은 순서)
        self._choices: Dict[Tuple[Path, tuple], Path] = {}   # (기준 사진, 단위 key) → 고른 후보
        self._undo_snap: Optional[Tuple[int, TM.Unit]] = None
        self._stopped = False
        self._gen = 0                                # 열기 · 준비 세대 — 늦게 온 옛 결과는 버린다
        self._merge_units: List[TM.Unit] = []        # 준비 중인 '더한 단위'(합치기)
        self._bg: Optional[BgCall] = None
        self._prep: Optional[_Prepare] = None
        self._tgen = 0
        self._thumb_job: Optional[_ThumbJob] = None
        self._images: dict = {}                      # (경로, px) → QImage
        self._setters: dict = {}                     # (경로, px) → [설정 함수]
        self._queue: list = []
        self._last_cols = 0
        self._exporter = None
        self._pending_excel: Optional[TX.Sheet] = None
        self._last_excel = None
        self._saved: Optional[Path] = None
        self._picker = FolderPicker(self, purpose="time_machine")
        self._picker.picked.connect(self._on_picked)
        self._add_picker = FolderPicker(self, purpose="time_machine_add")
        self._add_picker.picked.connect(self._on_add_picked)
        self._xlsx_picker = SavePicker(self, purpose="time_machine_save")
        self._xlsx_picker.picked.connect(self._on_xlsx_picked)
        self._relayout_timer = QTimer(self)
        self._relayout_timer.setSingleShot(True)
        self._relayout_timer.setInterval(60)
        self._relayout_timer.timeout.connect(self._render_cards)
        self._build()
        for b in self.findChildren(QPushButton):
            b.setAutoDefault(False)
        self._empty_open = EmptyOpen(self, _KO.TM_PICK, self._on_pick, _KO.EMPTY_DROP_HINT, preview="time")
        self._loading = LoadingOverlay(self)
        self._loading.cancel_requested.connect(self._cancel)
        self._render_head()

    # ------------------------------------------------------------------ 틀
    def _build(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)

        head = QFrame(self)
        head.setProperty("role", "ovHeader")
        head.setFixedHeight(56)
        hl = QHBoxLayout(head)
        hl.setContentsMargins(16, 0, 16, 0)
        hl.setSpacing(8)
        self.pick_btn = _nf(NeonButton(_KO.TM_PICK, role="ghost"))
        self.pick_btn.setToolTip(_KO.TM_PICK_TIP)
        self.pick_btn.clicked.connect(self._on_pick)
        bind_open_key(self, self._on_pick, self.pick_btn)
        hl.addWidget(self.pick_btn)
        self.loaded_label = QLabel("", head)
        self.loaded_label.setProperty("role", "muted")
        hl.addWidget(self.loaded_label, 1)
        self.saved_line = SavedLine(head)
        hl.addWidget(self.saved_line)
        self.excel_btn = _nf(NeonButton(_KO.TM_BTN_EXCEL, role="primary"))
        self.excel_btn.setToolTip(_KO.TM_BTN_EXCEL_TIP)
        self.excel_btn.clicked.connect(self.save_excel)
        hl.addWidget(self.excel_btn)
        root.addWidget(head)

        self.notice = NoticeBar(self, on_undo=self._undo, ms=NOTICE_MS, margins=(16, 4, 8, 4),
                                frame_css=_INNER_BAR,
                                undo_btn=_nf(NeonButton(_KO.OVERKILL_UNDO, role="ghost")))
        root.addWidget(self.notice)
        self.alert = QFrame(self)
        self.alert.setObjectName("alert")
        self.alert.setStyleSheet(f"QFrame#alert {{ background: {theme.DANGER_TINT}; {_INNER_BAR} }}")
        al = QHBoxLayout(self.alert)
        al.setContentsMargins(16, 6, 16, 6)
        self.alert_label = QLabel("", self.alert)
        self.alert_label.setWordWrap(True)
        self.alert_label.setStyleSheet(f"font-weight: 600; color: {theme.DANGER}; background: transparent;")
        al.addWidget(self.alert_label, 1)
        self.alert.setVisible(False)
        root.addWidget(self.alert)

        self.stack = QStackedWidget(self)
        root.addWidget(self.stack, 1)
        # 0 — LOT 보다 위 폴더: LOT 고르기 타일
        self._lots_scroll = QScrollArea(self.stack)
        self._lots_scroll.setWidgetResizable(True)
        self._lots_scroll.setFrameShape(QFrame.Shape.NoFrame)
        self._lots_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.stack.addWidget(self._lots_scroll)
        # 1 — 본 화면
        main = QWidget(self.stack)
        ml = QVBoxLayout(main)
        ml.setContentsMargins(0, 0, 0, 0)
        ml.setSpacing(0)
        ctl = QFrame(main)
        ctl.setProperty("role", "ovHeader")
        cv = QVBoxLayout(ctl)
        cv.setContentsMargins(16, 8, 16, 8)
        cv.setSpacing(6)
        row = QHBoxLayout()
        row.setSpacing(8)
        row.addWidget(QLabel(_KO.TM_BASE, ctl))
        self.base_combo = QComboBox(ctl)
        self.base_combo.setMinimumWidth(220)
        self.base_combo.activated.connect(self._on_base_changed)
        row.addWidget(self.base_combo)
        row.addSpacing(8)
        row.addWidget(QLabel(_KO.TM_WAFER, ctl))
        self.wafer_combo = QComboBox(ctl)
        self.wafer_combo.setMinimumWidth(200)
        self.wafer_combo.activated.connect(self._on_wafer_changed)
        row.addWidget(self.wafer_combo)
        row.addStretch(1)
        self.add_btn = _nf(NeonButton(_KO.TM_ADD_FOLDER, role="ghost"))
        self.add_btn.setToolTip(_KO.TM_ADD_FOLDER_TIP)
        self.add_btn.clicked.connect(self._on_add)
        row.addWidget(self.add_btn)
        cv.addLayout(row)
        chips_row = QHBoxLayout()
        chips_row.setSpacing(8)
        cl = QLabel(_KO.TM_COMPARE, ctl)
        cl.setAlignment(Qt.AlignmentFlag.AlignTop)
        chips_row.addWidget(cl)
        self._chips_host = QWidget(ctl)
        self._chips = _FlowLayout(self._chips_host)
        self._chips.setContentsMargins(0, 0, 0, 0)
        chips_row.addWidget(self._chips_host, 1)
        cv.addLayout(chips_row)
        ml.addWidget(ctl)

        nav = QFrame(main)
        nl = QHBoxLayout(nav)
        nl.setContentsMargins(16, 6, 16, 6)
        nl.setSpacing(8)
        self.prev_btn = _nf(NeonButton(_KO.TM_PREV, role="ghost"))
        self.prev_btn.setToolTip(_KO.TM_NAV_TIP)
        self.prev_btn.clicked.connect(self.prev_defect)
        nl.addWidget(self.prev_btn)
        self.pos_label = QLabel("", nav)
        self.pos_label.setStyleSheet("font-weight: 700;")
        nl.addWidget(self.pos_label)
        self.next_btn = _nf(NeonButton(_KO.TM_NEXT, role="ghost"))
        self.next_btn.setToolTip(_KO.TM_NAV_TIP)
        self.next_btn.clicked.connect(self.next_defect)
        nl.addWidget(self.next_btn)
        self.photo_label = QLabel("", nav)
        self.photo_label.setProperty("role", "muted")
        nl.addWidget(self.photo_label, 1)
        self.basket_label = QLabel("", nav)
        self.basket_label.setProperty("role", "muted")
        nl.addWidget(self.basket_label)
        self.take_btn = _nf(NeonButton(_KO.TM_ADD, role="ghost"))
        self.take_btn.setCheckable(True)
        self.take_btn.setToolTip(_KO.TM_ADD_TIP)
        self.take_btn.clicked.connect(self.toggle_take)
        nl.addWidget(self.take_btn)
        ml.addWidget(nav)

        self.body = QStackedWidget(main)
        self.cards_scroll = QScrollArea(self.body)
        self.cards_scroll.setWidgetResizable(True)
        self.cards_scroll.setFrameShape(QFrame.Shape.NoFrame)
        self.cards_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.cards_scroll.viewport().installEventFilter(self)
        self.body.addWidget(self.cards_scroll)
        stop = QWidget(self.body)                    # 찾기를 멈춘 뒤 — 무엇이 멈췄는지 + 다시 찾기
        sv = QVBoxLayout(stop)
        sv.addStretch(1)
        self.stopped_label = QLabel(_KO.TM_STOPPED, stop)
        self.stopped_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.stopped_label.setProperty("role", "muted")
        sv.addWidget(self.stopped_label)
        self.retry_btn = _nf(NeonButton(_KO.TM_RETRY, role="primary"))
        self.retry_btn.clicked.connect(self._start_prepare)
        sv.addWidget(self.retry_btn, 0, Qt.AlignmentFlag.AlignHCenter)
        sv.addStretch(1)
        self.body.addWidget(stop)
        ml.addWidget(self.body, 1)

        self.film = QListWidget(main)
        self.film.setViewMode(QListView.ViewMode.IconMode)
        self.film.setFlow(QListView.Flow.LeftToRight)
        self.film.setWrapping(False)
        self.film.setMovement(QListView.Movement.Static)
        self.film.setIconSize(QSize(FILM_PX, FILM_PX))
        self.film.setFixedHeight(FILM_PX + 34)
        self.film.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        self.film.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.film.setObjectName("tmFilm")
        self.film.setStyleSheet(
            f"QListWidget#tmFilm {{ background: transparent; border: none; border-top: 1px solid {theme.LINE}; }}"
            f" QListWidget#tmFilm::item {{ border: 2px solid transparent; border-radius: 4px; color: {theme.ACCENT}; }}"
            f" QListWidget#tmFilm::item:selected {{ background: transparent; border: 2px solid {theme.ACCENT}; }}")
        self.film.currentRowChanged.connect(self._on_film_row)
        ml.addWidget(self.film)
        self.stack.addWidget(main)
        self._main = main

        for key, fn in ((Qt.Key.Key_Left, self.prev_defect), (Qt.Key.Key_Right, self.next_defect)):
            sc = QShortcut(QKeySequence(key), self, fn)
            sc.setContext(Qt.ShortcutContext.WidgetWithChildrenShortcut)

    # ------------------------------------------------------------------ 열기
    def _on_pick(self) -> None:
        start = str(self._opened.lot or self._opened.path) if self._opened is not None else start_for_scan_folder()
        self._picker.open(_KO.TM_PICK_TITLE, start)

    def _on_picked(self, p) -> None:
        if p:
            self.open_path(Path(p))

    def open_path(self, path) -> None:
        """사진 · 폴더 하나를 연다(어디를 넣어도 LOT 로 맞춘다) — 폴더 살피기는 일꾼 스레드."""
        self._gen += 1
        self._stop_prep()
        self._loading.show_overlay(_KO.TM_OPENING, cancelable=True, cancel_label=_KO.BTN_CANCEL)
        self._loading.set_progress(0, 0, _KO.TM_OPENING)
        p = Path(path)

        def work():
            op = TM.open_path(p)
            return op, ([(lt, TM.lot_summary(lt)) for lt in op.lots] if op.kind == "above" else [])
        bg = BgCall(work, gen=self._gen)
        bg.done.connect(self._on_opened)
        self._bg = bg
        start_detached(bg, _LIVE)

    def _on_opened(self, gen: int, result, err: str) -> None:
        if gen != self._gen:
            return
        self._loading.hide_overlay()
        if err or result is None:
            self.notice.show_notice(_KO.TM_FAILED_FMT.format(detail=err or "—"), kind="warn")
            return
        op, lots = result
        if op.kind == "above":
            self._show_lots(lots)
            return
        if op.kind == "none" or op.base is None or op.wafer is None:
            self.notice.show_notice(_KO.TM_NOTHING, kind="warn")
            return
        self._opened = op
        self._units = list(op.units)
        self._extra, self._hidden = set(), set()
        self._base, self._wafer, self._start_photo = op.base, op.wafer, op.photo
        self._reset_defects()
        if op.corrected and op.lot is not None:
            self.notice.show_notice(_KO.TM_NOTICE_CORRECTED_FMT.format(lot=op.lot.name))
        self._start_prepare()

    def _show_lots(self, lots: list) -> None:
        box = QWidget()
        v = QVBoxLayout(box)
        v.setContentsMargins(24, 16, 24, 16)
        v.setSpacing(8)
        head = QLabel(_KO.TM_ABOVE_FMT.format(n=len(lots)), box)
        head.setStyleSheet("font-weight: 700;")
        v.addWidget(head)
        for lot, (n_step, n_wafer) in lots:
            b = QPushButton(f"{lot.name}\n{_KO.TM_LOT_TILE_FMT.format(s=n_step, w=n_wafer)}", box)
            b.setMinimumHeight(56)
            b.setCursor(Qt.CursorShape.PointingHandCursor)
            b.setFocusPolicy(Qt.FocusPolicy.NoFocus)
            b.setStyleSheet(f"QPushButton {{ text-align: left; padding: 8px 14px; background: {theme.PANEL};"
                            f" border: 1px solid {theme.LINE}; border-radius: 8px; }}"
                            f" QPushButton:hover {{ border: 2px solid {theme.ACCENT}; }}")
            b.clicked.connect(lambda _c=False, d=lot: self.open_path(d))
            v.addWidget(b)
        v.addStretch(1)
        self._lots_scroll.setWidget(box)
        self.stack.setCurrentWidget(self._lots_scroll)
        self._empty_open.set_empty(False)
        self.loaded_label.setText("")

    # ------------------------------------------------------------------ 준비
    def _reset_defects(self) -> None:
        self._session, self._result = None, None
        self._idx = 0
        self._basket, self._choices = [], {}

    def _start_prepare(self, merge: Optional[List[TM.Unit]] = None) -> None:
        if self._base is None or self._wafer is None:
            return
        self._gen += 1
        self._stop_prep()
        self._merge_units = list(merge or [])
        if not merge:
            clear_caches()                    # 폴더 단위 캐시 — 새로 준비할 때마다 비운다(좌표 규칙)
        self._loading.show_overlay(_KO.TM_LOADING, cancelable=True, cancel_label=_KO.BTN_CANCEL)
        self._loading.set_progress(0, 0, _KO.TM_LOADING)
        units = self._merge_units or self._units
        th = _Prepare(self._gen, self._base, self._wafer, units)
        th.signals.progress.connect(self._on_progress)
        th.signals.done.connect(self._on_prepared)
        th.signals.failed.connect(self._on_failed)
        self._prep = th
        start_detached(th, _LIVE)

    def _stop_prep(self) -> None:
        if self._prep is not None and self._prep.isRunning():
            self._prep.requestInterruption()
        self._prep = None

    def _cancel(self) -> None:
        """[취소] — 살피기 · 찾기를 멈추고, 무엇이 멈췄는지 화면에 남긴다."""
        if self._exporter is not None and self._exporter.isRunning():
            self._stop_excel()
            self._loading.hide_overlay()
            return
        preparing = self._prep is not None
        self._gen += 1
        self._stop_prep()
        self._loading.hide_overlay()
        if preparing and self._merge_units and self._session is not None:
            self._merge_units = []                  # 더하던 폴더만 접는다 — 보던 화면은 그대로
            self.notice.show_notice(_KO.TM_STOPPED)
            return
        if preparing:
            self._stopped = True
            self._session, self._result = None, None
            self._render()
        self.notice.show_notice(_KO.TM_STOPPED)

    def _on_progress(self, done: int, total: int, msg: str) -> None:
        if self.sender() is not None and self._prep is not None and self.sender() is not self._prep.signals:
            return
        self._loading.set_progress(done, total, msg)

    def _on_failed(self, gen: int, detail: str) -> None:
        if gen != self._gen:
            return
        self._prep = None
        self._loading.hide_overlay()
        self.notice.show_notice(_KO.TM_FAILED_FMT.format(detail=detail), kind="warn")

    def _on_prepared(self, gen: int, sess: TM.Session) -> None:
        if gen != self._gen:
            return
        self._prep = None
        self._loading.hide_overlay()
        self._stopped = False
        if self._merge_units and self._session is not None:
            for u in self._merge_units:
                if u.key in sess.tables:
                    self._session.tables[u.key] = sess.tables[u.key]
                if u.key not in {x.key for x in self._session.units}:
                    self._session.units.append(u)
            self._merge_units = []
            self._show(self._idx)
            return
        self._session = sess
        photos = sess.photos
        self._idx = photos.index(self._start_photo) if self._start_photo in photos else 0
        self._start_photo = None
        if sess.n_skipped:
            self.notice.show_notice(_KO.TM_NOTICE_SKIPPED_FMT.format(n=sess.n_skipped))
        elif len(photos) > FILM_MAX:
            self.notice.show_notice(_KO.TM_NOTICE_FIRST_N_FMT.format(n=len(photos), k=FILM_MAX))
        self._fill_film()
        self._show(self._idx)

    # ------------------------------------------------------------------ 기준 · 웨이퍼 · 비교
    def _base_units(self) -> List[TM.Unit]:
        return [u for u in self._units if u.wafer_dirs]

    def _on_base_changed(self, i: int) -> None:
        units = self._base_units()
        if not 0 <= i < len(units) or self._base is None or units[i].key == self._base.key:
            return
        new = units[i]
        same = TM.pair_wafer_dirs(TM.wafer_ids(self._wafer), new.wafer_dirs) if self._wafer else []
        self._base = new
        self._wafer = same[0] if same else new.wafer_dirs[0]
        self._hidden.discard(new.key)
        self._reset_defects()
        self._start_prepare()

    def _on_wafer_changed(self, i: int) -> None:
        if self._base is None or not 0 <= i < len(self._base.wafer_dirs):
            return
        w = self._base.wafer_dirs[i]
        if w == self._wafer:
            return
        self._wafer = w
        self._reset_defects()
        self._start_prepare()

    def toggle_unit(self, key) -> None:
        """비교 칩 — 칸을 숨기거나 다시 보인다(다시 찾지 않는다)."""
        if key in self._hidden:
            self._hidden.discard(key)
        else:
            self._hidden.add(key)
        self._render()

    def _on_add(self) -> None:
        start = str(self._opened.lot.parent) if self._opened is not None and self._opened.lot else ""
        self._add_picker.open(_KO.TM_ADD_FOLDER_TITLE, start or start_for_scan_folder())

    def _on_add_picked(self, p) -> None:
        if p:
            self.add_folder(Path(p))

    def add_folder(self, folder: Path) -> None:
        """찾을 폴더를 더한다(다른 LOT · 디바이스 · Scanresult · KLA) — 새 칸만 준비해 합친다."""
        if self._base is None:
            self.open_path(folder)
            return
        self._gen += 1
        gen = self._gen
        have = list(self._units)
        self._loading.show_overlay(_KO.TM_OPENING, cancelable=True, cancel_label=_KO.BTN_CANCEL)
        self._loading.set_progress(0, 0, _KO.TM_OPENING)
        bg = BgCall(lambda: TM.extra_units(folder, have), gen=gen)
        bg.done.connect(self._on_extra)
        self._bg = bg
        start_detached(bg, _LIVE)

    def _on_extra(self, gen: int, result, err: str) -> None:
        if gen != self._gen:
            return
        self._loading.hide_overlay()
        if err or result is None:
            self.notice.show_notice(_KO.TM_FAILED_FMT.format(detail=err or "—"), kind="warn")
            return
        more, _skipped = result
        if not more:
            self.notice.show_notice(_KO.TM_NOTICE_ADDED_NONE, kind="warn")
            return
        self._units += more
        self._extra |= {u.key for u in more}
        self.notice.show_notice(_KO.TM_NOTICE_ADDED_FMT.format(n=len(more)))
        if self._session is None:
            self._start_prepare()
        else:
            self._start_prepare(merge=more)

    def remove_unit(self, key) -> None:
        """더한 칸 빼기 — [되돌리기] 로 되살린다(이미 읽은 표는 버리지 않는다)."""
        i = next((n for n, u in enumerate(self._units) if u.key == key), None)
        if i is None:
            return
        u = self._units.pop(i)
        self._extra.discard(key)
        self._hidden.discard(key)
        if self._session is not None:
            self._session.units = [x for x in self._session.units if x.key != key]
        self._undo_snap = (i, u)
        self.notice.show_notice(_KO.TM_NOTICE_REMOVED_FMT.format(name=u.label), undo=True)
        self._render()

    def _undo(self) -> None:
        if self._undo_snap is None:
            return
        i, u = self._undo_snap
        self._undo_snap = None
        self.notice.setVisible(False)
        self._units.insert(min(i, len(self._units)), u)
        self._extra.add(u.key)
        if self._session is not None:
            if u.key in self._session.tables:
                self._session.units.append(u)
                self._render()
            else:
                self._start_prepare(merge=[u])
        else:
            self._render()

    # ------------------------------------------------------------------ 결함 옮기기 · 담기
    def photos(self) -> List[Path]:
        return list(self._session.photos) if self._session is not None else []

    def tol(self) -> float:
        return self._session.tol if self._session is not None else 0.0

    def prev_defect(self) -> None:
        if self._session is not None and self._idx > 0:
            self._show(self._idx - 1)

    def next_defect(self) -> None:
        if self._session is not None and self._idx + 1 < len(self._session.photos):
            self._show(self._idx + 1)

    def _on_film_row(self, row: int) -> None:
        if row >= 0 and row != self._idx and self._session is not None:
            self._show(row)

    def _show(self, i: int) -> None:
        sess = self._session
        if sess is None or not sess.photos:
            self._result = None
            self._render()
            return
        self._idx = max(0, min(i, len(sess.photos) - 1))
        self._result = TM.locate(sess, sess.photos[self._idx])
        if self._idx < self.film.count() and self.film.currentRow() != self._idx:
            self.film.blockSignals(True)
            self.film.setCurrentRow(self._idx)
            self.film.blockSignals(False)
            self.film.scrollToItem(self.film.item(self._idx))
        self._render()

    def toggle_take(self) -> None:
        if self._result is None:
            self.take_btn.setChecked(False)
            return
        p = self._result.target
        if p in self._basket:
            self._basket.remove(p)
        else:
            self._basket.append(p)
        self._render_nav()

    def choice_of(self, res: TM.StepResult) -> Optional[Path]:
        if self._result is None or res.unit is None:
            return None
        return self._choices.get((self._result.target, res.unit.key))

    def choose(self, res: TM.StepResult, path: Path) -> None:
        """카드의 작은 후보를 눌러 고른다 — 엑셀에 그 사진이 들어간다."""
        if self._result is None or res.unit is None:
            return
        self._choices[(self._result.target, res.unit.key)] = path
        self._render_cards()

    def visible_steps(self) -> List[TM.StepResult]:
        if self._result is None:
            return []
        return [s for s in self._result.steps if s.is_target or s.unit is None or s.unit.key not in self._hidden]

    # ------------------------------------------------------------------ 그리기
    def _render(self) -> None:
        has = self._base is not None
        self._empty_open.set_empty(not has and self.stack.currentWidget() is not self._lots_scroll)
        if has:
            self.stack.setCurrentWidget(self._main)
        self._render_head()
        self._render_controls()
        self._render_nav()
        self._render_alert()
        self.body.setCurrentIndex(1 if self._stopped else 0)
        self.film.setVisible(self._session is not None and self.film.count() > 1)
        self._render_cards()

    def _lot_name(self, unit: TM.Unit) -> str:
        """기준 단위의 LOT 이름 — 더한 LOT 으로 기준을 바꿔도 그 LOT 이름이 나오게(처음 연 LOT 이 아니라)."""
        if unit.lot_dir is not None:
            return unit.lot_dir.name
        op = self._opened
        if op is not None and op.lot is not None and any(u.key == unit.key for u in op.units):
            return op.lot.name
        return ""

    def _render_head(self) -> None:
        self.excel_btn.setEnabled(self._session is not None)
        if self._base is None or self._wafer is None:
            self.loaded_label.setText("")
            return
        top = self._lot_name(self._base) or self._base.label
        text = _KO.TM_BREAD_FMT.format(lot=top, step=self._base.label, wafer=TM.wafer_label(self._wafer))
        n = len([u for u in self._units if u.key not in self._hidden])
        self.loaded_label.setText(f"{text}  ·  {_KO.TM_STEPS_FMT.format(n=n)}")

    def _render_controls(self) -> None:
        units = self._base_units()
        self.base_combo.blockSignals(True)
        self.base_combo.clear()
        for u in units:
            self.base_combo.addItem(u.label)
        if self._base is not None:
            k = next((n for n, u in enumerate(units) if u.key == self._base.key), -1)
            self.base_combo.setCurrentIndex(k)
        self.base_combo.blockSignals(False)
        self.wafer_combo.blockSignals(True)
        self.wafer_combo.clear()
        if self._base is not None:
            for w in self._base.wafer_dirs:
                self.wafer_combo.addItem(TM.wafer_label(w))
            if self._wafer in self._base.wafer_dirs:
                self.wafer_combo.setCurrentIndex(self._base.wafer_dirs.index(self._wafer))
        self.wafer_combo.blockSignals(False)
        _clear(self._chips)
        for u in self._units:
            if self._base is not None and u.key == self._base.key:
                continue
            pill = QWidget(self._chips_host)
            pl = QHBoxLayout(pill)
            pl.setContentsMargins(0, 0, 0, 0)
            pl.setSpacing(2)
            b = QPushButton(u.label, pill)
            b.setProperty("role", "ovView")
            b.setCheckable(True)
            b.setChecked(u.key not in self._hidden)
            b.setFixedHeight(24)
            b.setCursor(Qt.CursorShape.PointingHandCursor)
            b.setFocusPolicy(Qt.FocusPolicy.NoFocus)
            b.setToolTip(_KO.TM_COMPARE_TIP)
            b.clicked.connect(lambda _c=False, k=u.key: self.toggle_unit(k))
            pl.addWidget(b)
            if u.key in self._extra:
                x = QPushButton("✕", pill)
                x.setProperty("role", "ovView")
                x.setFixedSize(24, 24)
                x.setCursor(Qt.CursorShape.PointingHandCursor)
                x.setFocusPolicy(Qt.FocusPolicy.NoFocus)
                x.setToolTip(_KO.TM_REMOVE_TIP)
                x.clicked.connect(lambda _c=False, k=u.key: self.remove_unit(k))
                pl.addWidget(x)
            self._chips.addWidget(pill)
        self._chips_host.updateGeometry()

    def _render_nav(self) -> None:
        n = len(self._session.photos) if self._session is not None else 0
        self.pos_label.setText(_KO.TM_POS_FMT.format(k=self._idx + 1 if n else 0, n=n))
        self.prev_btn.setEnabled(n > 0 and self._idx > 0)
        self.next_btn.setEnabled(n > 0 and self._idx + 1 < n)
        cur = self._result.target if self._result is not None else None
        self.photo_label.setText(cur.name if cur is not None else (_KO.TM_NO_DEFECT if self._session else ""))
        taken = cur is not None and cur in self._basket
        self.take_btn.setEnabled(cur is not None)
        self.take_btn.setChecked(taken)
        self.take_btn.setText(_KO.TM_ADDED if taken else _KO.TM_ADD)
        self.basket_label.setText(_KO.TM_BASKET_FMT.format(n=len(self._basket)) if self._basket else "")
        for row in range(self.film.count()):
            it = self.film.item(row)
            it.setText("✓" if self._session is not None and self._session.photos[row] in self._basket else "")

    def _render_alert(self) -> None:
        text = ""
        if self._result is not None and self._result.steps and self._result.steps[0].is_target:
            t = self._result.steps[0]
            if TM.W_KLA_INFO_EMPTY in t.warnings and t.info_file is not None:
                text = _KO.TM_WARN_KLA_EMPTY_FMT.format(name=t.info_file.name)
            elif TM.W_TARGET_NO_COORD in t.warnings:
                text = _KO.TM_WARN_TARGET_NO_COORD
        self.alert_label.setText(text)
        self.alert.setVisible(bool(text))

    def _cols(self) -> int:
        w = self.cards_scroll.viewport().width() - 2 * GRID_GAP
        return max(1, (w + GRID_GAP) // (CARD_W + GRID_GAP))

    def _render_cards(self) -> None:
        self._new_gen()
        box = QWidget()
        grid = QGridLayout(box)
        grid.setContentsMargins(GRID_GAP, GRID_GAP, GRID_GAP, GRID_GAP)
        grid.setSpacing(GRID_GAP)
        grid.setAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop)
        cols = self._cols()
        self._last_cols = cols
        for i, sr in enumerate(self.visible_steps()):
            grid.addWidget(_Card(sr, self), i // cols, i % cols, Qt.AlignmentFlag.AlignTop)
        self.cards_scroll.setWidget(box)
        self._flush_thumbs()

    def _fill_film(self) -> None:
        self.film.blockSignals(True)
        self.film.clear()
        for p in self.photos()[:FILM_MAX]:
            it = QListWidgetItem()
            it.setToolTip(p.name)
            it.setSizeHint(QSize(FILM_PX + 10, FILM_PX + 24))
            self.film.addItem(it)
            self.want(p, FILM_PX, lambda img, item=it: self._set_film_icon(item, img))
        self.film.blockSignals(False)
        self.film.setVisible(self.film.count() > 1)

    def _set_film_icon(self, item: QListWidgetItem, img: QImage) -> None:
        if self.film.row(item) >= 0:
            item.setIcon(QIcon(QPixmap.fromImage(img)))

    # ------------------------------------------------------------------ 사진 읽기
    def _new_gen(self) -> None:
        self._tgen += 1
        if self._thumb_job is not None:
            self._thumb_job.requestInterruption()
            self._thumb_job = None
        film = {k: v for k, v in self._setters.items() if k[1] == FILM_PX}       # 아래 줄 그림은 이어 받는다
        self._setters = film
        self._queue = [k for k in self._queue if k[1] == FILM_PX]

    def want(self, path: Path, px: int, setter: Callable[[QImage], None]) -> None:
        key = (str(path), px)
        img = self._images.get(key)
        if img is not None:
            setter(img)
            return
        self._setters.setdefault(key, []).append(setter)
        if key not in self._queue:
            self._queue.append(key)

    def _flush_thumbs(self) -> None:
        if not self._queue:
            return
        q = sorted(self._queue, key=lambda k: k[1] == FILM_PX)    # 카드 그림 먼저, 아래 줄은 뒤에
        job = _ThumbJob(self._tgen, q)
        job.ready.connect(self._on_thumb)
        self._thumb_job = job
        self._queue = []
        start_detached(job, _LIVE)

    def _on_thumb(self, gen: int, path: str, px: int, img: QImage) -> None:
        if img.isNull():
            return
        key = (path, px)
        self._images[key] = img
        if gen != self._tgen and px != FILM_PX:
            return
        for fn in self._setters.pop(key, ()):
            owner = getattr(fn, "__self__", None)
            if owner is not None and sip.isdeleted(owner):
                continue
            fn(img)

    # ------------------------------------------------------------------ 엑셀
    def build_sheet(self) -> Optional[TX.Sheet]:
        """담은 결함 → 엑셀 데이터(보이는 칸 순서 · 고른 후보 · 상태, 거리는 적지 않는다)."""
        sess = self._session
        if sess is None or not self._basket:
            return None
        units = [u for u in sess.units if u.key == sess.base_unit.key or u.key not in self._hidden]
        heads = [(u.label, u.key == sess.base_unit.key) for u in units]
        status = {"base": _KO.TM_EXCEL_ST_BASE, "match": _KO.TM_EXCEL_ST_MATCH, "picked": _KO.TM_EXCEL_ST_PICKED}
        rows = []
        order = [p for p in sess.photos if p in self._basket]
        for p in order:
            res = TM.locate(sess, p)
            by = {s.unit.key: s for s in res.steps if s.unit is not None}
            cells = []
            for u in units:
                s = by.get(u.key)
                if s is None:
                    cells.append(TX.Cell(None, _KO.TM_EXCEL_ST_NONE))
                    continue
                cand, st = pick_of(s, self._choices.get((p, u.key)), sess.tol)
                if st in status and cand is not None:
                    cells.append(TX.Cell(cand.path, status[st]))
                elif st == "cands" and cand is not None:        # 고르지 않은 칸 — 가장 가까운 후보, '매칭' 으로 적지 않는다
                    cells.append(TX.Cell(cand.path, _KO.TM_EXCEL_ST_UNPICKED if cand.dist <= sess.tol
                                         else _KO.TM_EXCEL_ST_CAND))
                else:
                    cells.append(TX.Cell(None, _KO.TM_EXCEL_ST_NONE))
            tc = res.target_coord
            rows.append(TX.Row(TM.wafer_label(sess.base_wafer), tc.col if tc else None, tc.row if tc else None,
                               tc.x if tc else None, tc.y if tc else None, tuple(cells)))
        lot = self._lot_name(sess.base_unit) or sess.base_unit.label
        title = _KO.TM_EXCEL_TITLE_FMT.format(lot=lot, wafer=TM.wafer_label(sess.base_wafer), base=sess.base_unit.label)
        return TX.Sheet(title, heads, rows)

    def save_excel(self) -> None:
        sheet = self.build_sheet()
        if sheet is None:
            self.notice.show_notice(_KO.TM_NOTICE_BASKET_NONE, kind="warn")
            return
        lot = (self._lot_name(self._session.base_unit) if self._session is not None else "") or "Defect"
        name = _KO.TM_EXCEL_NAME_FMT.format(lot=lot, ts=datetime.now().strftime("%Y%m%d_%H%M"))
        self._pending_excel = sheet
        self._xlsx_picker.open(_KO.TM_SAVE_XLSX_TITLE, str(paths.results_dir() / name), "Excel (*.xlsx)", "xlsx")

    def _on_xlsx_picked(self, path: str) -> None:
        sheet, self._pending_excel = self._pending_excel, None
        if path and sheet is not None:
            self._start_excel(Path(path), sheet)

    def _start_excel(self, dst: Path, sheet: TX.Sheet) -> None:
        self._last_excel = (dst, sheet)
        ex = TX.TimeMachineExcel(sheet, dst)
        self._exporter = ex
        self._loading.show_overlay(_KO.LOAD_EXPORT, cancelable=True)
        ex.signals.progress.connect(self._on_excel_progress)
        ex.signals.done.connect(self._on_excel_done)
        ex.signals.failed.connect(self._on_excel_failed)
        start_detached(ex, _LIVE)

    def _stop_excel(self) -> None:
        ex = self._exporter
        if ex is None or not ex.isRunning():
            return
        for sig in (ex.signals.progress, ex.signals.done, ex.signals.failed):
            try:
                sig.disconnect()
            except TypeError:
                pass
        ex.stop()

    def _on_excel_progress(self, done: int, total: int, msg: str) -> None:
        self._loading.set_progress(done, total, msg or _KO.LOAD_EXPORT)

    def _on_excel_done(self, path: str) -> None:
        self._loading.hide_overlay()
        self._saved = Path(path)
        self.saved_line.show_saved(path)
        call_later(self, 0, self._offer_open)

    def _offer_open(self) -> None:
        path = self._saved
        if path is None:
            return
        choice = sheets.choose(self, _KO.SAVE_SUCCESS_TITLE, _KO.SAVE_SUCCESS_FMT.format(path=path),
                               [("open_file", _KO.BTN_OPEN_SAVED_FILE, "primary"),
                                ("open_dir", _KO.BTN_OPEN_SAVED_FOLDER, "ghost"),
                                ("close", _KO.MSG_BTN_CLOSE, "ghost")], default="open_file")
        if choice in ("open_file", "open_dir"):
            QDesktopServices.openUrl(QUrl.fromLocalFile(str(path if choice == "open_file" else path.parent)))

    def _on_excel_failed(self, msg: str) -> None:
        self._loading.hide_overlay()
        if sheets.save_failed(self, msg) and self._last_excel:
            self._start_excel(*self._last_excel)

    # ------------------------------------------------------------------ 끌어다 놓기 · 닫기
    def _on_paths(self, paths_: list) -> None:
        if paths_:
            self.open_path(Path(paths_[0]))

    def _on_no_path(self, has_image: bool) -> None:
        self.notice.show_notice(_KO.DROP_NO_PATH_IMAGE if has_image else _KO.DROP_NOTHING_TO_PASTE, kind="warn")

    @staticmethod
    def _drop_judge(paths_):
        ok = bool(guess_kinds(paths_) & {"image", "folder"})
        return (_KO.DROP_PILL_OPEN_IMAGE if ok else _KO.DROP_PILL_ONLY_FOLDER_PHOTO), ok

    @tolerate_teardown
    def eventFilter(self, obj, ev):     # noqa: N802
        if ev.type() == QEvent.Type.Resize and obj is self.cards_scroll.viewport() \
                and self._result is not None and self._last_cols != self._cols():
            self._relayout_timer.start()
        return super().eventFilter(obj, ev)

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
        """창을 닫으면 도는 찾기 · 사진 읽기 · 엑셀 저장도 멈춘다."""
        self._stop_excel()
        for th in (self._prep, self._thumb_job):
            if th is not None:
                th.requestInterruption()
        super().done(r)
