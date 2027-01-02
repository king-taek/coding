"""'어느 Zone에서 왔니?' — LOT · 웨이퍼 폴더의 Defect 를 분류 정보로 골라 사진으로 훑는다(현택님 2026-11-23, 1안).

화면(작동 시안 1안 — 현택님 결정 2026-11-23):
  * 위 줄 = [폴더 선택] · 불러온 폴더 요약(폴더는 왼쪽 줄의 ✕ 로 빼기, 5초 [되돌리기]) · [엑셀로 저장] · 지금 고른 수 / 전체.
  * 왼쪽 열 = 고르기 칸(분류 이름 · 검출 종류 · 잡힌 곳 · 레시피 · Zone · 웨이퍼 + 그 밖에).  누르면 바로 줄어든다.
    칸 숫자는 '그걸 누르면 몇 개가 되는지' (:func:`threshold.browse.facet_counts`), 같은 칸 안은 '또는'.
    칸 줄 순서는 폴더를 읽을 때 한 번 정한다 — 누를 때마다 줄이 튀지 않게.
  * 가운데 = 사진(분류 이름별 묶음, :data:`PAGE_TILES` 장씩 [더 보기]) 또는 표.  정렬은 Overkill 튜닝과 같은 방식.
  * 오른쪽 = 고른 Defect 값 + 컬러 사진 + Scan 300 µm(뒤에서 찾는다) + [크게 보기] · [사진 정보로 보기].

읽기 · 계산은 :mod:`threshold.browse` 가 하고(Overkill 튜닝과 같은 파일 · 같은 규칙), 화면은 숫자를 다시 만들지 않는다.
사진 타일 · 크게보기 · Scan Crop 은 Overkill 튜닝 부품을 그대로 쓴다.  엑셀은 Defect 추출과 같은 출력(:func:`extract_result`).
좌표(col · row)는 이 화면에서 계산하지 않는다 — [사진 정보로 보기] 가 사진 정보 화면과 같은 계산으로 보인다.

읽기는 워커 스레드, 진행은 시그널로 :class:`LoadingOverlay` 에 보낸다(CLAUDE.md 로딩 계약).
"""

from __future__ import annotations

import html
import logging
import threading
import time
from collections import Counter
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import replace
from datetime import datetime
from pathlib import Path
from typing import Optional

from PyQt6.QtCore import QEvent, QObject, QPoint, QRect, QSize, Qt, QThread, QTimer, pyqtSignal
from PyQt6.QtGui import QDoubleValidator, QImage, QIntValidator, QPixmap
from PyQt6.QtWidgets import (QAbstractItemView, QApplication, QDialog, QFrame, QGridLayout, QHBoxLayout, QHeaderView,
                             QLabel, QLayout, QLineEdit, QPushButton, QScrollArea, QSizePolicy, QTableWidget,
                             QTableWidgetItem, QVBoxLayout, QWidget)

from ... import i18n
from ...coords import scan_image as SI
from ...coords.single_info import fmt_value
from ...models.slot import wafer_title, wafer_titles
from ...threshold import browse as B
from ...utils import image_io, paths
from .. import motion, theme
from ..drop_overlay import FolderDropTarget
from ..drop_paths import install_paste
from ..folder_picker import SCAN_FOLDER, FolderPicker, SavePicker, start_for_scan_folder
from ..thread_pools import thread_pool
from . import photo_menu
from . import sheet_host as sheets
from .loading_overlay import LoadingOverlay
from .popup_layout import clear_layout
from .neon_button import NeonButton
from .notice_bar import NoticeBar
from .tool_open_save import EmptyOpen, SavedLine, bind_open_key, remember_folder
from ..deferred import call_later
from ..detached import BgCall, start_detached, stop_export
from ..teardown import tolerate_teardown
from .threshold_preview_dialog import (_CountBar, _OnMark, _ThumbBus, _Tile, _clear_folder_caches, _mid_key,
                                       _tile_key, expand_root, named_no_flt, next_sort, scan_crops)

_LOG = logging.getLogger("aoi.zone_origin")
_KO = i18n.KO
# 알림·경고 줄 모양 — Overkill 튜닝(`threshold_preview_dialog`)의 줄과 같은 둥근 안쪽 줄(E2a).
_INNER_BAR = "border-radius: 6px; margin: 4px 12px 0 12px;"

LOAD_WORKERS = 6            # 웨이퍼를 동시에 읽는 수(Overkill 튜닝과 같다 — NAS 왕복 지연을 겹친다)
THUMB_WORKERS = 6           # 목록 사진 동시 읽기 수 — 실측 66 LOT: 3→14.4, 6→20.0, 8→22.9 장/초(공유 NAS 라 6 에서 멈춤)
SCAN_WAIT_MS = 150          # 고른 Defect 에 이만큼 머물면 Scan 을 찾는다(화살표로 지나가는 것은 건너뜀)
PAGE_TILES = 60
TILE_PX = 118
TILE_GAP = 2
HEAD_ZONES = 3              # 사진 묶음 제목 옆에 적는 Zone 수 — 많은 순서로, 나머지는 '+N'
SIDE_W = 260
DETAIL_W = 300
DETAIL_PIC = 136
TABLE_MAX = 2000            # 표는 앞 이만큼 줄까지(그 뒤는 사진처럼 [더 보기] 없이 안내만)
NOTICE_MS = 5000
_LIVE: set = set()          # 화면이 닫혀도 도는 읽기 스레드를 붙들어 둔다

# 정렬 — (키, 이름, 소수 자리).  browse.SORT_KEYS 중 값 정렬만(웨이퍼 순은 기본 묶음이 이미 그렇다).
SORTS = (("area", "Area", 2), ("width", "Width", 2), ("length", "Length", 2), ("contrast", "Contrast", 2),
         ("height", "Height", 2))
# 왼쪽 바 아래 하한 칸 — (Flags 키, 이름).  [파라미터 열기] 로 펴야 보인다.
PARAMS = (("min_area", _KO.ZO_MIN_AREA), ("min_width", _KO.ZO_MIN_WIDTH), ("min_length", _KO.ZO_MIN_LENGTH),
          ("min_contrast", _KO.ZO_MIN_CONTRAST))
TABLE_COLS = (("lot", _KO.ZO_COL_LOT, None), ("wafer", _KO.ZO_COL_WAFER, None),
              ("colrow", _KO.ZO_COL_COLROW, None), ("recipe", _KO.ZO_COL_RECIPE, None), ("zone", _KO.ZO_COL_ZONE, None),
              ("first_name", _KO.ZO_COL_CLASS, None), ("cur_name", _KO.ZO_COL_CUR, None),
              ("type_name", _KO.ZO_COL_TYPE, None),
              ("area", _KO.ZO_COL_AREA, 2), ("width", _KO.ZO_COL_WIDTH, 2), ("length", _KO.ZO_COL_LENGTH, 2),
              ("contrast", _KO.ZO_COL_CONTRAST, 2), ("height", _KO.ZO_COL_HEIGHT, 2), ("photo", _KO.ZO_COL_PHOTO, None))


def item_key(it: B.Item) -> tuple:
    return (it.wafer, it.kind, it.index)


class _Load(QThread):
    """고른 폴더들 → 웨이퍼 목록 · 웨이퍼마다 :func:`browse.load_folder`.  다 읽은 웨이퍼는 끊겨도 올린다."""

    class _Signals(QObject):
        progress = pyqtSignal(int, int, int, str)     # token, done, total, msg
        expanded = pyqtSignal(int, object, object)    # token, 고른 폴더, [웨이퍼 폴더]
        no_flt = pyqtSignal(int, object, object)      # token, 고른 폴더, [(분류 정보 없는 폴더, 사진만인가, 이름)]
        wafer = pyqtSignal(int, object, object)       # token, 웨이퍼 폴더, WaferItems
        done = pyqtSignal(int, bool)

    def __init__(self, token: int, roots: list, expand: dict, todo_ids: dict) -> None:
        super().__init__()
        self._token, self._roots, self._expand = token, list(roots), dict(expand)
        self._ids = dict(todo_ids)        # 이미 번호를 붙인 웨이퍼 폴더(다시 읽지 않는다)
        self.signals = self._Signals()
        _LIVE.add(self)
        self.finished.connect(lambda: _LIVE.discard(self))

    def run(self) -> None:      # type: ignore[override]
        t = self._token
        stop = self.isInterruptionRequested
        try:
            self.signals.progress.emit(t, 0, 0, _KO.ZO_LOADING)
            todo: list = []
            for r in self._roots:
                if r not in self._expand:
                    self._expand[r] = [d for d, _real in expand_root(r)]
                    self.signals.expanded.emit(t, r, self._expand[r])
                    self.signals.no_flt.emit(t, r, named_no_flt(r))
                todo += [d for d in self._expand[r] if d not in self._ids and d not in todo]
            n = len(todo)
            if n:
                self.signals.progress.emit(t, 0, n, _KO.ZO_LOADING_WAFERS.format(i=0, n=n))
                with ThreadPoolExecutor(max_workers=min(LOAD_WORKERS, n)) as pool:
                    futs = {pool.submit(B.load_folder, d): d for d in todo}
                    for i, fut in enumerate(as_completed(futs), start=1):
                        if stop():
                            for f in futs:
                                f.cancel()
                        if fut.cancelled():
                            continue
                        try:
                            got = fut.result()
                        except Exception as e:      # noqa: BLE001 — 한 웨이퍼 실패가 나머지를 막지 않는다
                            _LOG.exception("어느 Zone에서 왔니? 웨이퍼 읽기 실패: %s", futs[fut])
                            got = B.WaferItems(futs[fut], note=_KO.ZO_READ_FAIL.format(err=e))
                        self.signals.wafer.emit(t, futs[fut], got)
                        self.signals.progress.emit(t, i, n, _KO.ZO_LOADING_WAFERS.format(i=i, n=n))
            if stop():
                return
        except Exception:       # noqa: BLE001 — 실패를 삼키지 않고 화면에 알린다
            _LOG.exception("어느 Zone에서 왔니? 읽기 실패: %s", self._roots)
            self.signals.done.emit(t, False)
            return
        self.signals.done.emit(t, True)


class _ScanFind(BgCall):
    """이 Defect 의 Scan 300 µm Crop 을 뒤에서 찾는다 — Overkill 튜닝 · 사진 정보와 같은 :func:`scan_crops`(Crop 캐시 포함).
    결과는 ``(키, QImage | None)`` — 키를 같이 보내 화면이 바뀐 뒤 늦게 온 결과를 가린다."""

    def __init__(self, key: tuple, folder: Path, xy: tuple) -> None:
        item = (key, folder, xy)
        super().__init__(lambda: (key, scan_crops([item]).get(key)), failed=(key, None))
        self._item = item


class _FacetRow(QFrame):
    """고르기 칸 한 줄 — 표시 · 이름 · 수.  줄 전체가 누르는 자리(Overkill 튜닝 왼쪽 열과 같은 모양)."""

    clicked = pyqtSignal()
    disc_clicked = pyqtSignal()
    remove_clicked = pyqtSignal()

    def __init__(self, name: str, count: int, on: bool, note: str = "", parent=None,
                 disc: Optional[bool] = None, removable: bool = False) -> None:
        super().__init__(parent)
        self.setProperty("role", "ovRow")
        self.setProperty("selected", "true" if on else "false")
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setMinimumHeight(30)
        self.on, self.count = on, count
        lay = QHBoxLayout(self)
        lay.setContentsMargins(8, 4, 8, 4)
        lay.setSpacing(8)
        self.disc = None
        if disc is not None:                          # LOT 줄 — 맨 앞 ▾/▸ 로 웨이퍼 목록을 펴고 접는다(Overkill 과 같은 자리, S9)
            lay.setContentsMargins(0, 4, 8, 4)
            self.disc = _nf(QPushButton("▾" if disc else "▸", self))
            self.disc.setProperty("role", "ovRowDisc")
            self.disc.setFixedSize(22, 24)
            self.disc.setCursor(Qt.CursorShape.PointingHandCursor)
            self.disc.setFocusPolicy(Qt.FocusPolicy.NoFocus)
            self.disc.setToolTip(_KO.ZO_LOT_TOGGLE_TIP)
            self.disc.clicked.connect(self.disc_clicked.emit)
            lay.addWidget(self.disc)
        lay.addWidget(_OnMark(on, self))
        self.name = QLabel(name, self)
        self.name.setProperty("role", "ovRowName")
        self.name.setToolTip(name)
        self.name.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        lay.addWidget(self.name, 1)
        if note:
            n = QLabel(note, self)
            n.setProperty("role", "ovRowNote")
            n.setProperty("warn", "true")
            lay.addWidget(n)
        self.num = QLabel(f"{count:,}", self)
        self.num.setProperty("role", "ovRowCount")
        lay.addWidget(self.num)
        self.x_btn = None
        if removable:                                 # 늘 보이는 ✕ — Overkill 과 같은 크기 · 같은 보임(S9: 마우스를 올려야 찾던 것)
            self.x_btn = _nf(NeonButton("✕", role="ovRowX"))
            self.x_btn.setFixedSize(22, 22)
            self.x_btn.setToolTip(_KO.ZO_CHIP_REMOVE_TIP)
            self.x_btn.clicked.connect(self.remove_clicked.emit)
            lay.addWidget(self.x_btn)
        if count == 0 and not on:
            self.setProperty("excluded", "true")      # 눌러도 0 개 — 옅게

    def mousePressEvent(self, e):   # noqa: N802
        if e.button() == Qt.MouseButton.LeftButton:
            self.clicked.emit()
        super().mousePressEvent(e)


class _FlowLayout(QLayout):
    """칸이 모자라면 다음 줄로 넘기는 배치 — 고른 조건 칩이 늘어도 창 폭을 밀지 않는다(heightForWidth)."""

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self._items: list = []
        self._space = 6

    def setSpacing(self, s: int) -> None:   # noqa: N802
        self._space = s

    def spacing(self) -> int:
        return self._space

    def addItem(self, item) -> None:        # noqa: N802
        self._items.append(item)

    def count(self) -> int:
        return len(self._items)

    def itemAt(self, i: int):               # noqa: N802
        return self._items[i] if 0 <= i < len(self._items) else None

    def takeAt(self, i: int):               # noqa: N802
        return self._items.pop(i) if 0 <= i < len(self._items) else None

    def hasHeightForWidth(self) -> bool:    # noqa: N802
        return True

    def heightForWidth(self, w: int) -> int:    # noqa: N802
        return self._place(QRect(0, 0, w, 0), False)

    def setGeometry(self, rect: QRect) -> None:     # noqa: N802
        super().setGeometry(rect)
        self._place(rect, True)

    def sizeHint(self) -> QSize:            # noqa: N802
        return self.minimumSize()

    def minimumSize(self) -> QSize:         # noqa: N802
        m = self.contentsMargins()
        w = max([it.minimumSize().width() for it in self._items] or [0])
        h = max([it.minimumSize().height() for it in self._items] or [0])
        return QSize(w + m.left() + m.right(), h + m.top() + m.bottom())

    def _place(self, rect: QRect, apply: bool) -> int:
        m = self.contentsMargins()
        x0, right = rect.x() + m.left(), rect.right() - m.right()
        x, y, row_h = x0, rect.y() + m.top(), 0
        for it in self._items:
            sz = it.sizeHint()
            if x > x0 and x + sz.width() > right + 1:       # 이 칩이 안 들어가면 다음 줄
                x, y, row_h = x0, y + row_h + self._space, 0
            if apply:
                it.setGeometry(QRect(QPoint(x, y), sz))
            x += sz.width() + self._space
            row_h = max(row_h, sz.height())
        return y + row_h + m.bottom() - rect.y()


class _Pic(QLabel):
    """오른쪽 값 칸의 사진 한 장 — 누르면 크게.  우클릭은 모든 사진과 같은 메뉴(``photo_menu``).

    ``path_of`` 는 지금 보이는 사진의 경로(우클릭 [Defect 정보 조회] · [GL 히스토그램]) — Scan Crop 은 없다."""

    clicked = pyqtSignal()

    def __init__(self, parent=None, path_of=None) -> None:
        super().__init__(parent)
        self._path_of = path_of
        self.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.customContextMenuRequested.connect(self._on_context_menu)
        self.setFixedSize(DETAIL_PIC, DETAIL_PIC)
        self.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.setStyleSheet(f"background: #000; color: {theme.MUTE};")
        self.setWordWrap(True)

    def setPixmap(self, pm) -> None:    # noqa: N802 — 사진이 있으면 손가락(누르면 크게)
        super().setPixmap(pm)
        self.setCursor(Qt.CursorShape.PointingHandCursor)

    def setText(self, text: str) -> None:   # noqa: N802 — 자리 글('없음'·'…')에는 손가락을 주지 않는다
        super().setText(text)
        self.setCursor(Qt.CursorShape.ArrowCursor)

    def mousePressEvent(self, e):   # noqa: N802
        if e.button() == Qt.MouseButton.LeftButton:
            self.clicked.emit()
        super().mousePressEvent(e)

    def _on_context_menu(self, pos) -> None:
        pm = self.pixmap()
        if pm is None or pm.isNull():               # 자리 글('없음'·'…')뿐이면 메뉴도 없다
            return
        path = self._path_of() if self._path_of is not None else None
        if photo_menu.ask(self, self.mapToGlobal(pos), path):
            self.clicked.emit()


class ZoneOriginDialog(FolderDropTarget, QDialog):
    """왼쪽 메뉴 '어느 Zone에서 왔니?' 화면."""

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setWindowTitle(_KO.ZO_TITLE)
        self.setAcceptDrops(True)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        install_paste(self, self._add_dropped, self._on_paste_no_path)
        self._roots: list = []            # 고른 폴더(칩 하나씩)
        self._expand: dict = {}           # 고른 폴더 → [웨이퍼 폴더]
        self._titles: tuple = (None, {})  # (무엇으로 만들었나, 폴더 → 화면에 적을 이름) — `_name_of`
        self._no_flt_names: dict = {}     # 그 폴더 → 화면에 적을 이름(일꾼이 읽어 온다)
        self._no_flt: dict = {}           # 고른 폴더 → [(분류 정보 없는 폴더, 사진만인가)]
        self._data: dict = {}             # 웨이퍼 폴더 → WaferItems (빼고 다시 더해도 다시 읽지 않는다)
        self._ids: dict = {}              # 웨이퍼 폴더 → 번호(Item.wafer)
        self._folder_of: dict = {}        # 번호 → 웨이퍼 폴더
        self._order: dict = {}            # 칸 → 값 순서(읽을 때 한 번)
        self._sel: dict = {k: set() for k, _n in B.FACETS}
        self._flags = B.Flags()
        self._params_open = False         # [파라미터 열기] — 기본 접힘
        self._lot_open: dict = {}         # LOT → 웨이퍼 목록을 펼쳤나(없으면 접힘)
        self._sort: Optional[tuple] = None          # (키, 큰 순?)
        self._view = "tiles"
        self._shown = PAGE_TILES
        self._open: Optional[tuple] = None          # 고른 Defect(item_key)
        self._passed: list = []
        self._tile_order: list = []
        self._tile_rows: list = []
        self._tiles: dict = {}
        self._last_cols = 0                # 타일을 그린 열 수 — 창 폭이 열 수를 바꿀 때만 다시 그린다
        self._keep_pos = 0
        self._scans: dict = {}            # item_key → Scan Crop QImage | None(없음)
        self._undo_snap: Optional[list] = None      # [(고른 폴더 자리, 폴더)] — 한 번에 뺀 만큼
        self._token = 0
        self._thread: Optional[_Load] = None
        self._overlay_on = False
        self._reading_more = False          # L7: 덮개 없이 폴더를 더 읽는 중(알림 줄에 진행)
        self._exporter = None
        self._thumb_bus = _ThumbBus(self)
        self._thumb_bus.ready.connect(self._on_thumb)
        self._thumb_pool = thread_pool(THUMB_WORKERS, "zone-origin-thumb")    # 앱을 닫으면 줄 선 작업은 버린다
        # 오른쪽 큰 사진은 따로 1명이 받는다 — 목록 60칸 뒤에 줄 서서 5.7초 걸렸다(현택님 PC 실측 2026-11-25, 따로면 0.7초).
        self._detail_pool = thread_pool(1, "zone-origin-detail")
        self._wanted: set = set()
        # 목록 사진 줄 — 일꾼이 꺼낼 때 화면에 보이는 칸(_hot)의 사진을 먼저 고른다(스크롤 · [더 보기] 뒤에도 보이는 것부터).
        self._q_lock = threading.Lock()
        self._queue: list = []
        self._hot: frozenset = frozenset()
        self._hot_timer = QTimer(self)
        self._hot_timer.setSingleShot(True)
        self._hot_timer.setInterval(40)
        self._hot_timer.timeout.connect(self._update_hot)
        self._batch: Optional[dict] = None          # 목록 사진 한 묶음의 걸린 시간 — 다 뜨면 app.log 에 한 줄
        self._detail_t0: Optional[tuple] = None     # (사진 경로, 요청 시각) — 큰 사진이 뜨면 app.log 에 한 줄
        self._scan_threads: dict = {}       # 찾는 중인 Scan — 같은 Defect 를 두 번 찾지 않는다
        self._full_scan = None              # Scan 칸 크게보기 — 원본을 읽는 중인 photo_menu.ScanLoad(두 번 열지 않게)
        self._full_scan_crop: Optional[QImage] = None
        # 화살표를 누르고 있으면 지나가는 Defect 마다 Scan 을 찾으러 갔다(NAS 읽기 수백 개) — 멈춘 Defect 만 찾는다.
        self._scan_timer = QTimer(self)
        self._scan_timer.setSingleShot(True)
        self._scan_timer.setInterval(SCAN_WAIT_MS)
        self._scan_timer.timeout.connect(self._scan_current)
        self._pending: set = set()
        self._picker = FolderPicker(self, purpose=SCAN_FOLDER)
        # 엑셀 저장은 GL · Overkill 과 같은 OS 저장 창(P5) — 폴더까지 고른다.  비동기라 고른 뒤 이어 간다.
        self._xlsx_picker = SavePicker(self, purpose="zone_save")
        self._xlsx_picker.picked.connect(self._on_xlsx_picked)
        self._pending_excel = None           # 저장 창이 떠 있는 동안 (저장 방식, 고른 사진, 슬롯 번호)
        self._picker.picked.connect(lambda p: p and self.add_folders([Path(p)]))
        self._build()
        for b in self.findChildren(QPushButton):
            b.setAutoDefault(False)
        self._empty_open = EmptyOpen(self, _KO.ZO_ADD_FOLDER, self._on_pick, _KO.EMPTY_DROP_HINT,
                                     preview="zone", open_recent=lambda f: self.add_folders([f]))
        self._loading = LoadingOverlay(self)
        self._loading.cancel_requested.connect(self._cancel_load)
        self._render()

    # ------------------------------------------------------------------ 틀
    def _build(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)

        head = QFrame(self)
        head.setProperty("role", "ovHeader")
        head.setFixedHeight(56)                   # S8 — 도구 머리줄 같은 틀
        hl = QHBoxLayout(head)
        hl.setContentsMargins(16, 0, 16, 0)
        hl.setSpacing(8)
        # 위 왼쪽 회색 [폴더 선택] · 오른쪽 위 파랑 [엑셀로 저장](현택님 2026-11-24)
        self.pick_btn = _nf(NeonButton(_KO.ZO_ADD_FOLDER, role="ghost"))
        self.pick_btn.setProperty("grade", "panel")
        self.pick_btn.setToolTip(_KO.ZO_ADD_FOLDER_TIP)
        self.pick_btn.clicked.connect(self._on_pick)
        bind_open_key(self, self._on_pick, self.pick_btn)      # S7
        hl.addWidget(self.pick_btn)
        self.loaded_label = QLabel("", head)         # 불러온 폴더 · 웨이퍼 · 수 — 폴더별 칩 대신 한 줄(2026-11-25)
        self.loaded_label.setProperty("role", "muted")
        self.loaded_label.setVisible(False)
        hl.addWidget(self.loaded_label)
        hl.addStretch(1)
        self.big_count = QLabel("", head)
        self.big_count.setTextFormat(Qt.TextFormat.RichText)
        hl.addWidget(self.big_count)
        self.saved_line = SavedLine(head)
        hl.addWidget(self.saved_line)
        self.excel_btn = _nf(NeonButton(_KO.ZO_BTN_EXCEL, role="primary"))
        self.excel_btn.setProperty("grade", "panel")
        self.excel_btn.setToolTip(_KO.ZO_BTN_EXCEL_TIP)
        self.excel_btn.clicked.connect(self.save_excel)
        hl.addWidget(self.excel_btn)
        root.addWidget(head)

        # 알림·경고 줄은 Overkill 튜닝과 같은 '둥근 안쪽 줄'(E2a) — 창 가장자리에 붙지 않게 좌우 12 를 띄운다.
        self.notice = NoticeBar(self, on_undo=self._undo, ms=NOTICE_MS, margins=(16, 4, 8, 4),
                                frame_css=_INNER_BAR,
                                undo_btn=_nf(NeonButton(_KO.OVERKILL_UNDO, role="ghost")))
        self.notice_label, self.undo_btn = self.notice.label, self.notice.undo_btn
        self._notice_timer = self.notice.timer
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

        body = QHBoxLayout()
        body.setContentsMargins(0, 0, 0, 0)
        body.setSpacing(0)
        # 왼쪽 — 고르기 칸
        side = QFrame(self)
        self._side = side
        side.setProperty("role", "ovSide")
        side.setFixedWidth(SIDE_W)
        sl = QVBoxLayout(side)
        sl.setContentsMargins(0, 0, 0, 0)
        self.side_scroll = QScrollArea(side)
        self.side_scroll.setProperty("role", "ovSideScroll")
        self.side_scroll.setWidgetResizable(True)
        self.side_scroll.setFrameShape(QFrame.Shape.NoFrame)
        self.side_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.side_scroll.setFocusPolicy(Qt.FocusPolicy.NoFocus)   # 칸을 누른 뒤에도 화살표가 사진을 옮긴다
        sl.addWidget(self.side_scroll)
        body.addWidget(side)

        # 가운데 — 정렬 줄 · 고른 것 · 사진/표
        center = QWidget(self)
        cl = QVBoxLayout(center)
        cl.setContentsMargins(0, 0, 0, 0)
        cl.setSpacing(0)
        bar = QFrame(center)
        bar.setProperty("role", "ovHeader")
        bl = QHBoxLayout(bar)
        bl.setContentsMargins(14, 6, 14, 6)
        bl.setSpacing(4)
        self.count_label = QLabel("", bar)
        self.count_label.setTextFormat(Qt.TextFormat.RichText)
        bl.addWidget(self.count_label)
        bl.addSpacing(12)
        sort_cap = QLabel(_KO.ZO_SORT_TIP, bar)
        sort_cap.setProperty("role", "muted")
        bl.addWidget(sort_cap)
        self.sort_btns: dict = {}
        for key, name, _dec in SORTS:
            b = _nf(NeonButton(name, role="ovView"))
            b.setFixedHeight(24)            # Overkill 보기 단추와 같은 높이(점검 S19 — 공통 버튼 높이가 더 컸다)
            b.setProperty("sort", "true")
            b.setCheckable(True)
            b.clicked.connect(lambda _c=False, k=key: self.set_sort(k))
            bl.addWidget(b)
            self.sort_btns[key] = b
        bl.addStretch(1)
        self.view_btns: dict = {}
        for key, name in (("tiles", _KO.ZO_VIEW_TILES), ("table", _KO.ZO_VIEW_TABLE)):
            b = _nf(NeonButton(name, role="ovView"))
            b.setFixedHeight(24)            # Overkill 보기 단추와 같은 높이(점검 S19 — 공통 버튼 높이가 더 컸다)
            b.setCheckable(True)
            b.clicked.connect(lambda _c=False, k=key: self.set_view(k))
            bl.addWidget(b)
            self.view_btns[key] = b
        cl.addWidget(bar)
        self.chips_host = QWidget(center)
        self._sel_lay = _FlowLayout(self.chips_host)
        self._sel_lay.setContentsMargins(14, 6, 14, 6)
        self._sel_lay.setSpacing(6)
        cl.addWidget(self.chips_host)
        self.grid_scroll = QScrollArea(center)
        self.grid_scroll.setWidgetResizable(True)
        self.grid_scroll.setFrameShape(QFrame.Shape.NoFrame)
        self.grid_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        # 사진을 누르면 키보드가 스크롤 칸으로 가 화살표를 스크롤이 먹었다(사진이 안 옮겨짐) — 이 화면이 받게 한다.
        self.grid_scroll.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.grid_host = QWidget()
        self.grid = QVBoxLayout(self.grid_host)
        self.grid.setContentsMargins(14, 10, 14, 24)
        self.grid.setSpacing(TILE_GAP)
        self.grid_scroll.setWidget(self.grid_host)
        # 인자 없이 켠다 — valueChanged 의 값(스크롤 위치)이 QTimer.start(ms) 로 들어가 기다림이 수 초가 됐다(Codex 리뷰).
        self.grid_scroll.verticalScrollBar().valueChanged.connect(lambda _v: self._hot_timer.start())
        self.grid_scroll.viewport().installEventFilter(self)      # 폭이 바뀌면 한 줄 사진 수를 다시 맞춘다
        self._relayout_timer = QTimer(self)
        self._relayout_timer.setSingleShot(True)
        self._relayout_timer.setInterval(120)
        self._relayout_timer.timeout.connect(self._relayout_now)
        cl.addWidget(self.grid_scroll, 1)
        self.table = QTableWidget(0, len(TABLE_COLS), center)
        self.table.setProperty("role", "diffTable")
        self.table.setProperty("dense", True)             # 13칸 — 칸 여백을 좁혀 한 화면에 더 보인다
        self.table.setHorizontalHeaderLabels([n for _k, n, _d in TABLE_COLS])
        head = self.table.horizontalHeader()
        head.setProperty("role", "diffHead")
        head.setProperty("dense", True)
        head.style().unpolish(head)                       # 표가 만들 때 이미 다듬은 머리줄 — 역할을 준 뒤 다시
        head.style().polish(head)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.table.verticalHeader().setVisible(False)
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.ResizeToContents)
        self.table.horizontalHeader().sectionClicked.connect(self._on_table_header)
        self.table.itemSelectionChanged.connect(self._on_table_pick)
        self.table.cellDoubleClicked.connect(lambda _r, _c: self.enlarge_open())
        self.table.setVisible(False)
        cl.addWidget(self.table, 1)
        self.table_note = QLabel("", center)
        self.table_note.setProperty("role", "muted")
        self.table_note.setContentsMargins(14, 4, 14, 4)
        self.table_note.setVisible(False)
        cl.addWidget(self.table_note)
        body.addWidget(center, 1)

        # 오른쪽 — 값
        det = QFrame(self)
        det.setProperty("role", "ovSide")
        det.setStyleSheet(f"QFrame[role=\"ovSide\"] {{ border: none; }}")
        det.setFixedWidth(DETAIL_W)
        dl = QVBoxLayout(det)
        dl.setContentsMargins(12, 12, 12, 12)
        dl.setSpacing(10)
        pics = QHBoxLayout()
        pics.setContentsMargins(0, 0, 0, 0)          # 아래 글과 왼쪽 끝을 맞춘다
        pics.setSpacing(6)
        self.color_pic, self.scan_pic = _Pic(det, path_of=self._current_photo), _Pic(det)
        self.color_pic.clicked.connect(self.enlarge_open)
        self.scan_pic.clicked.connect(self._enlarge_scan)
        for pic, cap in ((self.color_pic, _KO.ZO_DETAIL_COLOR), (self.scan_pic, _KO.ZO_DETAIL_SCAN)):
            col = QVBoxLayout()
            col.setSpacing(3)
            col.addWidget(pic)
            c = QLabel(cap, det)
            c.setProperty("role", "muted")
            col.addWidget(c)
            pics.addLayout(col)
        self.detail_pics = QWidget(det)
        self.detail_pics.setLayout(pics)
        dl.addWidget(self.detail_pics)
        self.kv_host = QWidget(det)
        self.kv = QGridLayout(self.kv_host)
        self.kv.setContentsMargins(0, 0, 0, 0)
        self.kv.setHorizontalSpacing(12)
        self.kv.setVerticalSpacing(4)
        self.kv.setColumnStretch(1, 1)
        dl.addWidget(self.kv_host)
        self.file_label = QLabel("", det)
        self.file_label.setProperty("role", "muted")
        self.file_label.setWordWrap(True)
        self.file_label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        dl.addWidget(self.file_label)
        acts = QHBoxLayout()
        acts.setSpacing(6)
        self.enlarge_btn = _nf(NeonButton(_KO.ZO_BTN_ENLARGE, role="ghost"))
        self.enlarge_btn.clicked.connect(self.enlarge_open)
        self.info_btn = _nf(NeonButton(_KO.ZO_BTN_INFO, role="ghost"))
        self.info_btn.clicked.connect(self.open_info)
        acts.addWidget(self.enlarge_btn)
        acts.addWidget(self.info_btn)
        acts.addStretch(1)
        dl.addLayout(acts)
        self.detail_empty = QLabel(_KO.ZO_DETAIL_EMPTY, det)
        self.detail_empty.setProperty("role", "muted")
        self.detail_empty.setAlignment(Qt.AlignmentFlag.AlignCenter)
        dl.addWidget(self.detail_empty)
        dl.addStretch(1)
        body.addWidget(det)
        self.detail = det
        root.addLayout(body, 1)

    # ------------------------------------------------------------------ 폴더
    def _on_pick(self) -> None:
        self._picker.open(_KO.SCAN_FOLDER_PICK_TITLE,                       # Overkill 과 같은 제목(S18)
                          str(self._roots[-1]) if self._roots else start_for_scan_folder())

    def add_folders(self, folders) -> None:
        have = {*self._roots, *self._wafer_folders()}          # 담은 LOT 안의 웨이퍼도 '이미 있다'
        new = [f for f in dict.fromkeys(map(Path, folders)) if f not in have]
        dup = [f for f in map(Path, folders) if f in have]
        if dup:
            self._show_notice(_KO.OVERKILL_NOTICE_DUP.format(name=self._name_of(dup[0])))
        if new:
            remember_folder(new[-1])
            self._roots += new
            self._start_load()

    def remove_folder(self, folder: Path) -> None:
        self._remove_roots([folder], self._name_of(folder))

    def _remove_roots(self, folders: list, name: str) -> None:
        """고른 폴더 여럿을 한 번에 뺀다 — [되돌리기] 한 번으로 다 돌아온다."""
        snap = sorted((self._roots.index(f), f) for f in dict.fromkeys(folders) if f in self._roots)
        if not snap:
            return
        self._undo_snap = snap
        for _i, f in reversed(snap):
            self._roots.remove(f)
        motion.swap_over(self, self._after_roots)
        self._show_notice(_KO.ZO_NOTICE_REMOVED.format(name=name), undo=True)

    def lot_roots(self, lot: str) -> list:
        """그 LOT 에만 웨이퍼를 내는 고른 폴더들(다른 LOT 웨이퍼가 섞인 폴더는 뺀다)."""
        out = []
        for r in self._roots:
            ws = [self._data[d] for d in self._expand.get(r, ()) if d in self._data]
            if ws and all(w.lot == lot for w in ws):
                out.append(r)
        return out

    def wafer_root(self, n: int) -> Optional[Path]:
        """웨이퍼 폴더가 곧 고른 폴더(웨이퍼를 바로 넣은 것)일 때만 그 폴더 — LOT 폴더 안 웨이퍼는 None."""
        f = self._folder_of.get(n)
        return f if f in self._roots else None

    def remove_lot(self, lot: str) -> None:
        self._remove_roots(self.lot_roots(lot), lot)

    def _undo(self) -> None:
        if not self._undo_snap:
            return
        snap = self._undo_snap
        self._undo_snap = None
        self.notice.setVisible(False)
        reload = False
        for i, folder in snap:                  # 작은 번호부터 끼워 넣으면 원래 자리로 돌아온다
            if folder in self._roots:
                continue
            self._roots.insert(min(i, len(self._roots)), folder)
            # 읽는 중에 뺐다 되돌리면 반만 읽힌 채일 수 있다 — 빠진 웨이퍼가 있으면 마저 읽는다.
            if folder not in self._expand or any(d not in self._data for d in self._expand[folder]):
                reload = True
        if reload:
            self._start_load()
        else:
            self._after_roots()

    def _after_roots(self) -> None:
        """폴더 목록이 바뀌었다(읽을 것 없음) — 빠진 웨이퍼의 고름을 풀고 다시 그린다."""
        live = {self._ids[d] for d in self._wafer_folders() if d in self._ids}
        self._sel["wafer"] &= live
        if self._open is not None and self._open[0] not in live:
            self._open = None
        self._refresh_order()
        self._shown = PAGE_TILES
        self._render()

    def _wafer_folders(self) -> list:
        out: list = []
        for r in self._roots:
            for d in self._expand.get(r, ()):
                if d not in out:
                    out.append(d)
        return out

    def _show_notice(self, text: str, undo: bool = False, kind: str = "info") -> None:
        """알림 줄 — 경고(``warn``)는 노랑, 그 밖은 파랑(Overkill 과 같은 `notice_tint`)."""
        self.notice.show_notice(text, kind=kind, undo=undo)

    def _fade_notice(self) -> None:
        self.notice.fade()

    # ------------------------------------------------------------------ 읽기
    def _start_load(self) -> None:
        self._token += 1
        if self._thread is not None and self._thread.isRunning():
            self._thread.requestInterruption()
        if not self._data:                   # 보여 줄 게 아직 없을 때만 화면을 덮는다(L7 — Overkill 과 같게)
            self._loading.show_overlay(_KO.ZO_LOADING, cancelable=True,
                                       cancel_label=_KO.BTN_KEEP_READ)
            self._loading.set_progress(0, 0, _KO.ZO_LOADING)
            self._overlay_on = True
        elif not self._overlay_on:           # 더 넣는 폴더 — 보던 화면은 그대로, 알림 줄에 진행만
            self._reading_more = True
            self._show_notice(_KO.ZO_READING_MORE)
            self._notice_timer.stop()        # 다 읽을 때까지 남긴다
        _clear_folder_caches()               # 장비가 다시 쓴 파일 · NAS 오류로 캐시된 빈 값을 버린다
        th = _Load(self._token, self._roots, self._expand, self._ids)
        th.signals.progress.connect(self._on_progress)
        th.signals.expanded.connect(self._on_expanded)
        th.signals.no_flt.connect(self._on_no_flt)
        th.signals.wafer.connect(self._on_wafer)
        th.signals.done.connect(self._on_loaded)
        self._thread = th
        th.start()

    def _cancel_load(self) -> None:
        """[중지] — 아직 다 읽지 못한 폴더는 빼고, 다 읽은 폴더로 화면을 그린다."""
        if not self._overlay_on:
            # L6: 읽기 덮개가 아니면 엑셀 저장 덮개의 [중지] — 저장만 멈추고 덮개를 걷는다.
            stop_export(self._exporter)
            self._loading.hide_overlay()
            return
        self._token += 1
        if self._thread is not None:
            self._thread.requestInterruption()
        self._roots = [r for r in self._roots if r in self._expand and all(d in self._data for d in self._expand[r])]
        self._hide_overlay()
        self._after_roots()

    def _hide_overlay(self) -> None:
        if self._overlay_on:
            self._loading.hide_overlay()
            self._overlay_on = False

    def _on_progress(self, token: int, done: int, total: int, msg: str) -> None:
        if token != self._token:
            return
        if self._overlay_on:
            self._loading.set_progress(done, total, msg)
        elif self._reading_more:
            self.notice_label.setText(_KO.ZO_READING_MORE_FMT.format(done=done, total=total)
                                      if total > 0 else _KO.ZO_READING_MORE)

    def _on_expanded(self, _token: int, root, folders) -> None:
        self._expand[root] = list(folders)

    def _on_no_flt(self, _token: int, root, dirs) -> None:
        self._no_flt[root] = [(d, only) for d, only, _n in dirs]
        self._no_flt_names.update({d: n for d, _o, n in dirs})

    def _on_wafer(self, _token: int, folder, data) -> None:
        """웨이퍼 하나를 다 읽었다 — 번호를 붙여 둔다(끊겨도 버리지 않는다)."""
        if folder in self._ids:
            return
        n = len(self._ids)
        self._ids[folder] = n
        self._folder_of[n] = folder
        self._data[folder] = replace(data, items=tuple(_with_wafer(it, n) for it in data.items))

    def _on_loaded(self, token: int, ok: bool) -> None:
        if token != self._token:
            return
        self._hide_overlay()
        if self._reading_more:
            self._reading_more = False
            self._fade_notice()
        if not ok:
            self._show_notice(_KO.ZO_READ_FAIL.format(err="—"), kind="warn")
        self._after_roots()

    def set_wafers(self, roots: list, wafers: dict) -> None:
        """테스트 · 바로 넣기 — 스레드 없이 ``{고른 폴더: [WaferItems]}`` 를 올린다."""
        for r in roots:
            r = Path(r)
            self._roots.append(r)
            self._expand[r] = []
            for w in wafers.get(r, ()):
                self._expand[r].append(w.folder)
                self._on_wafer(0, w.folder, w)
        self._after_roots()

    # ------------------------------------------------------------------ 계산
    def items(self) -> list:
        out: list = []
        for d in self._wafer_folders():
            w = self._data.get(d)
            if w is not None:
                out += w.items
        return out

    def wafer_label(self, n: int) -> str:
        folder = self._folder_of.get(n)
        return _KO.ZO_NO_SLOT if folder is None else self._name_of(folder)

    def _name_of(self, folder: Path) -> str:
        """화면에 적을 폴더 이름 — 읽은 웨이퍼면 ``WaferID(#N)``, 아니면(LOT) 폴더 이름."""
        if folder not in self._data:
            return folder.name
        # 타일마다 묻는다 — 읽은 웨이퍼나 담은 폴더가 바뀔 때만 다시 만든다.
        key = (tuple(self._roots), tuple(map(id, self._data.values())))
        if self._titles[0] != key:
            live = {f: self._data[f] for f in self._wafer_folders() if f in self._data}
            self._titles = (key, wafer_titles({f: (f.name, w.wafer_id, w.slot) for f, w in live.items()}))
        w = self._data[folder]
        return self._titles[1].get(folder) or wafer_title(w.wafer_id or folder.name, w.slot)

    def wafer_of(self, n: int) -> Optional[B.WaferItems]:
        return self._data.get(self._folder_of.get(n))

    def _wafer_rank(self, n: int) -> tuple:
        """LOT 안 웨이퍼 순서 — 슬롯 번호 순(모르면 뒤), 같으면 폴더 이름 순.
        읽은 순으로 두면 여러 장을 동시에 읽어서 열 때마다 차례가 바뀐다."""
        w = self.wafer_of(n)
        slot = w.slot if w is not None else ""
        return (int(slot) if slot.isdecimal() else 1 << 30, str(self._folder_of.get(n, "")), n)

    def lot_open(self, lot: str) -> bool:
        return self._lot_open.get(lot, False)

    def toggle_lot(self, lot: str) -> None:
        self._lot_open[lot] = not self.lot_open(lot)
        self._swap_side()

    def _swap_side(self) -> None:
        """왼쪽 칸만 다시 그린다 — 사진 줄까지 새로 만들면 한 순간 겹쳐 보였다(녹화로 확인)."""
        motion.swap_over(self.side_scroll, lambda: self._render_side(self.compute()[1]))

    def facet_label(self, k: str, v) -> str:
        return self.wafer_label(v) if k == "wafer" else str(v)

    def _refresh_order(self) -> None:
        items = self.items()
        for k, _n in B.FACETS:
            cnt: dict = {}
            for it in items:
                if it.good and not self._flags.good:
                    continue
                v = getattr(it, k)
                cnt[v] = cnt.get(v, 0) + 1
            keep = [v for v in self._order.get(k, []) if v in cnt]
            if k == "wafer":
                self._order[k] = sorted(cnt, key=self._wafer_rank)
            elif k == "lot":
                self._order[k] = sorted(cnt)
            else:
                new = sorted((v for v in cnt if v not in keep), key=lambda v: -cnt[v])
                self._order[k] = keep + new
            self._sel[k] &= set(cnt)

    def compute(self) -> tuple:
        return B.facet_counts(self.items(), self._sel, self._flags)

    def _sorted(self, passed: list) -> list:
        if self._sort is None:
            rank = {v: i for i, v in enumerate(self._order.get("first_name", []))}
            return sorted(passed, key=lambda it: (rank.get(it.first_name, 1 << 30), self._wafer_rank(it.wafer),
                                                  it.kind, it.index))
        return B.sort_items(passed, self._sort[0], self._sort[1])

    # ------------------------------------------------------------------ 그리기
    def _render(self, keep_scroll: bool = False) -> None:
        passed, counts = self.compute()
        self._passed = self._sorted(passed)
        if self._passed and (self._open is None or not any(item_key(i) == self._open for i in self._passed)):
            first = next((i for i in self._passed if i.photo is not None), self._passed[0])
            self._open = item_key(first)
        elif not self._passed:
            self._open = None
        top = self.window()
        frozen = top.updatesEnabled()
        top.setUpdatesEnabled(False)
        try:
            self._render_head()
            self._render_alert()
            self._render_side(counts)
            self._render_sel()
            self._render_bar()
            if self._view == "table":
                self._render_table()
            else:
                self._render_tiles(keep_scroll)
            self._render_detail()
        finally:
            top.setUpdatesEnabled(frozen)

    def _render_head(self) -> None:
        self._empty_open.set_empty(not self._roots)
        # 빈 화면 뒤의 두 칸이 창 최소 폭을 정해 1024px 에서 가로 스크롤이 생겼다 — 비어 있으면 뺀다.
        for panel in (self._side, self.detail):
            panel.setVisible(bool(self._roots))
        wafers = [self._data[d] for d in self._wafer_folders() if d in self._data]   # 겹친 폴더는 한 번만
        self.loaded_label.setText(_KO.ZO_LOADED_FMT.format(f=len(self._roots), w=len(wafers)))
        self.loaded_label.setVisible(bool(self._roots))
        self.excel_btn.setEnabled(bool(self._roots))
        total = sum(1 for it in self.items() if not it.good or self._flags.good)
        self.big_count.setText(
            f'<span style="font-family: {theme.MONO_HTML}; font-size: 20px; font-weight: 700; color: {theme.INK};">'
            f'{len(self._passed):,}</span><span style="color: {theme.MUTE};">  / {total:,}</span>' if self._roots else "")
        self.big_count.setVisible(len(self._passed) != total)     # 고르기 전에는 가운데 'n개' 와 같은 수라 숨긴다

    def _render_alert(self) -> None:
        lines = []
        conder = [self._no_flt_names.get(d, d.name) for r in self._roots for d, _only in self._no_flt.get(r, ())]
        if conder:
            lines.append(_KO.ZO_NO_INFO_FMT.format(n=len(conder), names=" · ".join(conder[:6])
                                                   + (" …" if len(conder) > 6 else "")))
        cut = [self._data[d] for d in self._wafer_folders() if d in self._data and self._data[d].cap]
        if cut:
            lines.append(_KO.ZO_CAP_FMT.format(cap=cut[0].cap, n=len(cut)))
        notes = [f"{self._name_of(d)}: {self._data[d].note}" for d in self._wafer_folders()
                 if d in self._data and self._data[d].note]
        lines += notes[:3]
        self.alert_label.setText("\n".join(lines))
        motion.reveal(self.alert, bool(lines))

    def _edits(self) -> dict:
        """지금 왼쪽 바의 입력칸 ``{키: QLineEdit}`` (좌표 · 파라미터)."""
        return {**getattr(self, "coord_edits", {}), **getattr(self, "min_edits", {})}

    def _edit_done(self, key: str, value) -> None:
        """입력칸 editingFinished — **바로 그리지 않고 한 박자 뒤에** 적용한다.

        그 자리에서 다시 그리면 신호를 낸 입력칸(포커스를 옮기던 중인 칸)을 지워 프로그램이 꺼졌다
        (좌표를 넣고 다른 칸을 누를 때, 재현 2026-11-24)."""
        call_later(self, 0, lambda: self.set_flag(key, value))

    def _render_side(self, counts: dict) -> None:
        bar = self.side_scroll.verticalScrollBar()
        pos = bar.value()
        fw = QApplication.focusWidget()
        focus_key = next((k for k, e in self._edits().items() if e is fw), None)
        # 쓰다 만 글자(Enter 전 · '-' 처럼 아직 수가 아닌 것)는 다시 그려도 남긴다 — 그 칸 값이 그대로일 때만.
        drafts = {k: (e.text(), getattr(self._flags, k)) for k, e in self._edits().items()
                  if e.property("shown") != e.text()}
        self.coord_edits, self.min_edits = {}, {}
        inner = QWidget()
        il = QVBoxLayout(inner)
        il.setContentsMargins(8, 12, 8, 20)
        il.setSpacing(1)
        self.facet_rows: dict = {}
        if not self._roots:
            hint = QLabel(_KO.ZO_EMPTY, inner)
            hint.setProperty("role", "muted")
            hint.setWordWrap(True)
            hint.setContentsMargins(8, 0, 8, 0)
            il.addWidget(hint)
        else:
            # LOT · 웨이퍼 묶음을 맨 위로(B.FACETS 순서는 그대로 — 칩 순서 등에 쓰인다)
            for k, title in sorted(B.FACETS, key=lambda f: f[0] != "lot"):
                if k == "wafer":
                    continue                        # LOT 아래에 펼쳐 그린다
                head = QLabel(title, inner)
                head.setProperty("role", "ovGroupHead")
                head.setContentsMargins(8, 10, 0, 4)
                il.addWidget(head)
                vals = self._order.get(k, [])
                top = max([counts[k].get(v, 0) for v in vals] or [1]) or 1
                for v in vals:
                    if k == "lot":
                        self._render_lot(inner, il, v, counts)
                        continue
                    n, on = counts[k].get(v, 0), v in self._sel[k]
                    row = _FacetRow(self.facet_label(k, v), n, on, "", inner)
                    row.clicked.connect(lambda k=k, v=v: self.toggle(k, v))
                    self.facet_rows[(k, v)] = row
                    il.addWidget(row)
                    if k == "first_name":
                        cb = _CountBar(n / top, on, inner)
                        cb.setContentsMargins(30, 0, 8, 0)
                        wrap = QHBoxLayout()
                        wrap.setContentsMargins(30, 0, 8, 2)
                        wrap.addWidget(cb)
                        il.addLayout(wrap)
            self._render_coord(inner, il)
            self.param_btn = _nf(NeonButton(_KO.ZO_PARAM_CLOSE if self._params_open else _KO.ZO_PARAM_OPEN,
                                        role="textAction", parent=inner))
            self.param_btn.clicked.connect(self.toggle_params)
            il.addSpacing(8)
            il.addWidget(self.param_btn, 0, Qt.AlignmentFlag.AlignLeft)
            self.min_edits: dict = {}
            for key, text in PARAMS if self._params_open else ():
                row = QHBoxLayout()
                row.setContentsMargins(8, 1, 8, 1)
                lab = QLabel(text, inner)
                lab.setProperty("role", "ovRowName")
                row.addWidget(lab, 1)
                ed = QLineEdit(inner)
                ed.setProperty("role", "zoParam")
                ed.setFixedWidth(76)
                ed.setAlignment(Qt.AlignmentFlag.AlignRight)
                ed.setPlaceholderText("0")
                ed.setValidator(QDoubleValidator(0.0, 1e9, 2, ed))
                v = getattr(self._flags, key)
                ed.setText(_num_text(v) if v else "")
                ed.editingFinished.connect(lambda key=key, ed=ed: self._edit_done(key, _float(ed.text())))
                ed.textEdited.connect(lambda t, key=key: self._edit_done(key, 0.0) if not t.strip() else None)
                row.addWidget(ed)
                il.addLayout(row)
                self.min_edits[key] = ed
        for k, e in self._edits().items():
            e.setProperty("shown", e.text())
            text, was = drafts.get(k, (None, None))
            if text is not None and was == getattr(self._flags, k):
                e.setText(text)
        il.addStretch(1)
        # 옛 칸은 바로 지우지 않는다 — 이 그리기가 그 칸의 신호 안에서 불릴 수 있다.  신호를 막고 숨긴 뒤 나중에 지운다.
        old = self.side_scroll.takeWidget()
        if old is not None:
            for e in old.findChildren(QLineEdit):
                e.blockSignals(True)
            old.hide()
            old.deleteLater()
        self.side_scroll.setWidget(inner)
        bar.setValue(pos)
        if focus_key is not None and focus_key in self._edits():
            ed = self._edits()[focus_key]                 # 쓰던 칸에 커서를 돌려준다(Col 다음 Row 로 바로 넘어가게)
            ed.setFocus()
            ed.end(False)

    def _render_coord(self, inner: QWidget, il: QVBoxLayout) -> None:
        """LOT 목록 아래 '좌표' — 장비 화면 번호를 넣으면 그 die 의 Defect 만.  빈칸 = 안 거름(음수도 된다).
        아래 파라미터 칸과 같은 모양(이름 왼쪽 · 입력칸 오른쪽)으로 한 줄씩."""
        head = QLabel(_KO.ZO_COORD_HEAD, inner)
        head.setProperty("role", "ovGroupHead")
        head.setContentsMargins(8, 10, 0, 4)
        il.addWidget(head)
        self.coord_edits: dict = {}
        for key, text in (("col", _KO.ZO_COORD_COL), ("row", _KO.ZO_COORD_ROW)):
            line = QHBoxLayout()
            line.setContentsMargins(8, 1, 8, 1)
            lab = QLabel(text, inner)
            lab.setProperty("role", "ovRowName")
            line.addWidget(lab, 1)
            ed = QLineEdit(inner)
            ed.setProperty("role", "zoParam")
            ed.setFixedWidth(76)
            ed.setAlignment(Qt.AlignmentFlag.AlignRight)
            ed.setValidator(QIntValidator(-9999, 99999, ed))
            v = getattr(self._flags, key)
            ed.setText("" if v is None else str(v))
            ed.editingFinished.connect(lambda key=key, ed=ed: self._edit_done(key, _int_or_none(ed.text())))
            # 빈칸은 검사기가 '덜 쓴 값' 으로 봐 editingFinished 가 안 온다 — 지우면 바로 푼다(2026-11-25).
            ed.textEdited.connect(lambda t, key=key: self._edit_done(key, None) if not t.strip() else None)
            line.addWidget(ed)
            il.addLayout(line)
            self.coord_edits[key] = ed
        self.coord_warn = None
        if self._flags.col is not None or self._flags.row is not None:
            n = sum(1 for d in self._wafer_folders() if (w := self._data.get(d)) is not None and w.number_warn)
            if n:
                self.coord_warn = QLabel(_KO.ZO_COORD_WARN_FMT.format(n=n), inner)
                self.coord_warn.setProperty("role", "ovRowNote")
                self.coord_warn.setProperty("warn", "true")
                self.coord_warn.setWordWrap(True)
                self.coord_warn.setContentsMargins(8, 2, 8, 0)
                il.addWidget(self.coord_warn)

    def _render_lot(self, inner: QWidget, il: QVBoxLayout, lot: str, counts: dict) -> None:
        """LOT 한 줄(이름 · 수 · 끝의 ▾/▸) + 펼치면 그 LOT 웨이퍼 줄들(왼쪽 가는 선 안에 들여 씀)."""
        wafers = [wn for wn in self._order.get("wafer", [])
                  if (w := self.wafer_of(wn)) is not None and w.lot == lot]
        opened = self.lot_open(lot)
        row = _FacetRow(lot, counts["lot"].get(lot, 0),
                        lot in self._sel["lot"], "", inner, disc=opened, removable=bool(self.lot_roots(lot)))
        row.clicked.connect(lambda lot=lot: self.toggle("lot", lot))
        row.remove_clicked.connect(lambda lot=lot: self.remove_lot(lot))
        row.disc_clicked.connect(lambda lot=lot: self.toggle_lot(lot))
        il.addWidget(row)
        self.facet_rows[("lot", lot)] = row
        if not opened:
            return
        box = QFrame(inner)
        box.setProperty("role", "zoLotWafers")
        bl = QVBoxLayout(box)
        bl.setContentsMargins(6, 0, 0, 2)
        bl.setSpacing(1)
        for wn in wafers:
            w = self.wafer_of(wn)
            n, on = counts["wafer"].get(wn, 0), wn in self._sel["wafer"]
            root = self.wafer_root(wn)
            wr = _FacetRow(self.wafer_label(wn), n, on, _KO.ZO_FACET_CAP if w.cap else "", box,
                           removable=root is not None)
            wr.clicked.connect(lambda wn=wn: self.toggle("wafer", wn))
            if root is not None:
                wr.remove_clicked.connect(lambda root=root: self.remove_folder(root))
            bl.addWidget(wr)
            self.facet_rows[("wafer", wn)] = wr
        il.addWidget(box)

    def _render_sel(self) -> None:
        clear_layout(self._sel_lay)
        chips = []
        for k, _t in B.FACETS:
            for v in self._order.get(k, []):
                if v in self._sel[k]:
                    chips.append((self.facet_label(k, v), lambda k=k, v=v: self.toggle(k, v)))
        f = self._flags
        for key, name in (("col", "Col"), ("row", "Row")):
            if getattr(f, key) is not None:
                chips.append((f"{name} = {getattr(f, key)}", lambda key=key: self.set_flag(key, None)))
        for key, name in (("min_area", "Area"), ("min_width", "Width"), ("min_length", "Length"),
                          ("min_contrast", "Contrast")):
            if getattr(f, key):
                chips.append((f"{name} ≥ {_num_text(getattr(f, key))}", lambda key=key: self.set_flag(key, 0.0)))
        for text, fn in chips:
            b = _nf(NeonButton(f"{text}  ✕", role="ovView"))
            b.setFixedHeight(24)            # Overkill 보기 단추와 같은 높이(점검 S19 — 공통 버튼 높이가 더 컸다)
            b.setCheckable(True)
            b.setChecked(True)
            b.clicked.connect(lambda _c=False, fn=fn: fn())
            self._sel_lay.addWidget(b)
        if chips:
            c = _nf(NeonButton(_KO.ZO_CLEAR, role="textAction"))
            c.clicked.connect(self.clear_all)
            self._sel_lay.addWidget(c)
        motion.reveal(self.chips_host, bool(chips))

    def _render_bar(self) -> None:
        n = len(self._passed)
        shown = min(self._shown, n)
        tail = (" · " + _KO.ZO_SHOWN_FMT.format(shown=f"{shown:,}")) if self._view == "tiles" and n > shown else ""
        self.count_label.setText(f'<span style="font-family: {theme.MONO_HTML}; font-size: 16px; font-weight: 700;">{n:,}</span>'
                                 f'<span style="color: {theme.MUTE};">{_KO.ZO_UNIT}{tail}</span>')
        for k, b in self.sort_btns.items():
            on = self._sort is not None and self._sort[0] == k
            name = next(nm for kk, nm, _d in SORTS if kk == k)
            b.setChecked(on)
            b.setText(f"{name} {'▼' if self._sort[1] else '▲'}" if on else name)
        for k, b in self.view_btns.items():
            b.setChecked(k == self._view)

    def _cols(self) -> int:
        avail = max(TILE_PX, self.grid_scroll.viewport().width() - 28)
        return max(1, (avail + TILE_GAP) // (TILE_PX + TILE_GAP))

    def _render_tiles(self, keep_scroll: bool) -> None:
        self.table.setVisible(False)
        self.table_note.setVisible(False)
        self.grid_scroll.setVisible(True)
        pos = self.grid_scroll.verticalScrollBar().value()
        clear_layout(self.grid)
        self._tiles = {}
        self._tile_rows: list = []
        self._wanted = set()
        if not self._passed:
            e = QLabel(_KO.ZO_NONE if self._roots else _KO.ZO_EMPTY, self.grid_host)
            e.setProperty("role", "muted")
            e.setAlignment(Qt.AlignmentFlag.AlignCenter)
            e.setContentsMargins(0, 48, 0, 0)
            self.grid.addWidget(e)
            self.grid.addStretch(1)
            self._tile_order = []
            return
        shown = self._passed[:self._shown]
        self._tile_order = []
        self._grp_zones: dict = {}            # 묶음 → Zone 별 수 — 지금 남은 목록에서만 센다(합이 곧 묶음 수)
        if self._sort is None:
            for it in self._passed:
                self._grp_zones.setdefault(it.first_name, Counter())[it.zone] += 1
        self._grp_name = None                 # 마지막으로 그린 묶음 · 줄 — [더 보기] 가 그 뒤에 이어 붙인다
        self._grp_row = None
        self._grp_index = 0
        self._batch = None
        self._add_tiles(shown)
        self._add_tail()
        for i in range(self.grid.count()):     # 다음 이벤트를 기다리면 첫 프레임에 빈 높이로 재배치돼 납작하게 겹친다
            w = self.grid.itemAt(i).widget()
            if w is not None:
                w.show()
        self._keep_pos = pos if keep_scroll else 0
        call_later(self, 0, self._restore_scroll)
        self._hot_timer.start()

    def _add_tiles(self, items: list) -> None:
        """타일을 격자 끝에 이어 붙인다(묶음 머리 · 마지막 줄의 빈자리를 이어서 채운다)."""
        cols = self._cols()
        self._last_cols = cols
        dec = dict((k, d) for k, _n, d in SORTS)
        for it in items:
            gname = it.first_name if self._sort is None else ""
            if gname != self._grp_name:
                self._grp_name, self._grp_row = gname, None
                if gname:
                    self.grid.addWidget(self._group_head(gname))
                    self._grp_index += 1
            if self._grp_row is None or len(self._tile_rows[-1]) >= cols:
                row = QWidget(self.grid_host)
                row.setFixedHeight(TILE_PX)
                rl = QHBoxLayout(row)
                rl.setContentsMargins(0, 0, 0, 0)
                rl.setSpacing(TILE_GAP)
                rl.addStretch(1)
                self.grid.addWidget(row)
                self._grp_row = (row, rl)
                self._tile_rows.append([])
            row, rl = self._grp_row
            k = item_key(it)
            tile = _Tile(it.photo, TILE_PX, row, tip=f"{it.first_name}\n{it.type_name}\n"
                                                     f"{self.wafer_label(it.wafer)}")
            if it.photo is None:
                tile.pic.setText(_KO.ZO_NO_PHOTO)
                tile.pic.setStyleSheet(f"color: {theme.MUTE};")
            elif tile.wait_path is not None:
                self._batch_add(tile.wait_path)
                self._want(tile.wait_path, TILE_PX, "thumb")
            if self._sort is not None:
                tile.set_caption(fmt_value(getattr(it, self._sort[0]), dec.get(self._sort[0], 2)))
            tile.set_open(self._open == k)
            tile.clicked.connect(lambda k=k: self.open_item(k))
            tile.enlarge.connect(lambda k=k: (self.open_item(k), call_later(self, 0, self.enlarge_open)))
            rl.insertWidget(rl.count() - 1, tile)
            self._tiles[k] = tile
            self._tile_rows[-1].append(k)
            self._tile_order.append(k)

    def _group_head(self, name: str) -> QWidget:
        """사진 묶음 제목 — Bin 이름 · 수, 그 옆에 그 사진들이 온 Zone 과 수(누르면 그 Zone 만, 현택님이 고르신 안 2026-12-31)."""
        zones = self._grp_zones.get(name, Counter())
        head = QWidget(self.grid_host)
        lay = _FlowLayout(head)
        lay.setContentsMargins(0, 0 if self._grp_index == 0 else 14, 0, 3)
        title = QLabel(f'{html.escape(name)}<span style="font-family: {theme.MONO_HTML}; font-weight: 400;'
                       f' color: {theme.MUTE};">  {sum(zones.values()):,}</span>', head)
        title.setProperty("role", "ovGroupName")
        title.setTextFormat(Qt.TextFormat.RichText)
        title.setContentsMargins(0, 0, 8, 0)
        title.setFixedHeight(24)              # 옆 버튼과 같은 높이 — 글이 한 줄에 맞는다
        lay.addWidget(title)
        for zone, n in zones.most_common(HEAD_ZONES):
            b = _nf(NeonButton(f"{zone}  {n:,}", role="ghost", parent=head))
            b.setProperty("grade", "soft")
            b.setFixedHeight(24)
            b.setCheckable(True)
            b.setChecked(zone in self._sel["zone"])
            b.clicked.connect(lambda _c=False, z=zone: self.only_zone(z))
            lay.addWidget(b)
        if len(zones) > HEAD_ZONES:
            more = QLabel(f"+{len(zones) - HEAD_ZONES}", head)
            more.setProperty("role", "mutedCaption")
            more.setFixedHeight(24)
            lay.addWidget(more)
        return head

    def _add_tail(self) -> None:
        """격자 끝 — 남은 게 있으면 [더 보기] 와 늘어나는 빈칸.  :meth:`more` 가 떼고 다시 붙인다."""
        n0 = self.grid.count()
        if len(self._passed) > self._shown:
            more = _nf(NeonButton(_KO.ZO_MORE_FMT.format(n=f"{min(PAGE_TILES, len(self._passed) - self._shown):,}"),
                              role="ghost"))
            more.clicked.connect(self.more)
            self.grid.addSpacing(10)
            self.grid.addWidget(more, 0, Qt.AlignmentFlag.AlignLeft)
            self.more_btn = more
        self.grid.addStretch(1)
        self._tail_n = self.grid.count() - n0

    def _restore_scroll(self) -> None:
        self.grid_scroll.verticalScrollBar().setValue(self._keep_pos)

    def _render_table(self) -> None:
        self.grid_scroll.setVisible(False)
        self.table.setVisible(True)
        rows = self._passed[:TABLE_MAX]
        self._tile_order = [item_key(i) for i in rows]
        self._tile_rows = [[k] for k in self._tile_order]
        t = self.table
        t.blockSignals(True)
        t.setSortingEnabled(False)
        # 채우는 동안은 칸 폭을 맞추지 않는다 — '내용에 맞춤' 이 켜진 채 보이는 표에 칸을 넣으면 한 칸마다 전체를
        # 다시 재서 2천 줄이 몇 분 걸렸다(무작위 클릭 시험).  다 넣고 한 번만 맞춘다.
        hh = t.horizontalHeader()
        hh.setSectionResizeMode(QHeaderView.ResizeMode.Interactive)
        t.clearContents()
        t.setRowCount(len(rows))
        hdr = []
        for k, name, d in TABLE_COLS:
            on = self._sort is not None and self._sort[0] == k
            hdr.append(f"{name} {'▼' if self._sort[1] else '▲'}" if on else name)
        t.setHorizontalHeaderLabels(hdr)
        sel_row = -1
        for r, it in enumerate(rows):
            for c, (k, _n, d) in enumerate(TABLE_COLS):
                if k == "wafer":
                    text = self.wafer_label(it.wafer)
                elif k == "colrow":
                    text = _colrow(it)
                elif k == "photo":
                    text = "●" if it.photo is not None else ""
                elif d is not None:
                    text = fmt_value(getattr(it, k), d)
                else:
                    text = str(getattr(it, k))
                cell = QTableWidgetItem(text)
                if d is not None:
                    cell.setTextAlignment(int(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter))
                t.setItem(r, c, cell)
            if item_key(it) == self._open:
                sel_row = r
        hh.setSectionResizeMode(QHeaderView.ResizeMode.ResizeToContents)
        if sel_row >= 0:
            t.selectRow(sel_row)
        else:
            t.clearSelection()          # 고른 Defect 가 표 밖(2천 줄 뒤)이면 옛 줄을 골라 둔 채 두지 않는다
        t.blockSignals(False)
        over = len(self._passed) - len(rows)
        self.table_note.setText(_KO.ZO_TABLE_CAP_FMT.format(n=f"{TABLE_MAX:,}") if over > 0 else "")
        self.table_note.setVisible(over > 0)

    def _render_detail(self) -> None:
        it = self.current()
        show = it is not None
        for w in (self.detail_pics, self.kv_host, self.file_label, self.enlarge_btn, self.info_btn):
            w.setVisible(show)
        self.detail_empty.setVisible(not show)
        if it is None:
            return
        clear_layout(self.kv)
        w = self.wafer_of(it.wafer)
        rows = [(_KO.ZO_ROW_LOT, it.lot or "—"), (_KO.ZO_ROW_WAFER, (w.wafer_id if w else "") or "—"),
                (_KO.ZO_ROW_SLOT, (w.slot if w else "") or "—"), (_KO.ZO_ROW_COLROW, _colrow(it))]
        if w is not None and w.number_warn and it.col is not None:
            rows.append(("", _KO.ZO_ROW_NUMBER_WARN, "warn"))
        rows += [None, (_KO.ZO_ROW_RECIPE, it.recipe),
                (_KO.ZO_ROW_ZONE, it.zone), None, (_KO.ZO_ROW_CLASS, _class_name(it.first_name)),
                (_KO.ZO_ROW_CUR, _class_name(it.cur_name)),
                (_KO.ZO_ROW_TYPE, it.type_name), None]
        if it.kind == B.KIND_HEIGHT:
            rows.append(("Height", f"{fmt_value(it.height)} µm"))
        else:
            rows += [("Area", f"{fmt_value(it.area)} µm²"), ("Width", f"{fmt_value(it.width)} µm"),
                     ("Length", f"{fmt_value(it.length)} µm"), ("Contrast", fmt_value(it.contrast))]
        r = 0
        for row in rows:
            if row is None:
                line = QFrame(self.kv_host)
                line.setFixedHeight(1)
                line.setStyleSheet(f"background: {theme.LINE2}; border: none;")
                self.kv.addWidget(line, r, 0, 1, 2)
            else:
                k = QLabel(row[0], self.kv_host)
                k.setProperty("role", "muted")
                v = QLabel(row[1], self.kv_host)
                v.setWordWrap(True)
                if row[0] in ("Area", "Width", "Length", "Contrast", "Height", _KO.ZO_ROW_COLROW):
                    v.setProperty("role", "mono")
                elif len(row) > 2:                              # 번호 경고 — 주황 작은 글씨
                    v.setProperty("role", "ovRowNote")
                    v.setProperty("warn", "true")
                self.kv.addWidget(k, r, 0, Qt.AlignmentFlag.AlignTop)
                self.kv.addWidget(v, r, 1)
            r += 1
        self.file_label.setText(it.photo.name if it.photo is not None else _KO.ZO_NO_PHOTO)
        # 컬러 사진 — 캐시에 있으면 바로, 없으면 뒤에서
        self.color_pic.clear()
        # 화살표로 지나간 Defect 의 큰 사진은 더 만들지 않는다 — 안 그러면 줄이 쌓여 목록 사진이 그 뒤로 밀린다.
        self._wanted = {w for w in self._wanted if w[2] != "mid"}
        if it.photo is None:
            self.color_pic.setText(_KO.ZO_NO_PHOTO)
        else:
            pm = image_io._get_tile_cache().get(_mid_key(it.photo, DETAIL_PIC))
            if pm is not None:
                self.color_pic.setPixmap(pm)
            else:
                if not self._show_small_detail(it.photo):      # 목록의 작은 사진이 있으면 그걸 먼저(흐렸다가 선명해진다)
                    self.color_pic.setText("…")
                self._detail_t0 = (str(it.photo), time.monotonic())
                self._want(it.photo, DETAIL_PIC, "mid")
        self._show_scan(it)

    def _scan_src(self, it: B.Item):
        """사진 없는 Surface Defect 의 Scan 파일 — 찾아 둔 Crop 이 있을 때만(없으면 None)."""
        if it.photo is not None or it.kind == B.KIND_HEIGHT:
            return None
        crop = self._scans.get(item_key(it))
        src = crop.text("src") if crop is not None else ""
        return Path(src) if src else None

    def _sync_detail_btns(self, it: B.Item) -> None:
        """[크게 보기]·[Defect 정보] — 사진이 없어도 Scan 을 찾았으면 켠다(Defect Map 과 같게, 기능 UI 검토 C3)."""
        scan = it.photo is None and self._scans.get(item_key(it)) is not None
        self.enlarge_btn.setEnabled(it.photo is not None or scan)
        self.info_btn.setEnabled(it.photo is not None or self._scan_src(it) is not None)

    def _show_scan(self, it: B.Item) -> None:
        self._sync_detail_btns(it)
        k = item_key(it)
        self.scan_pic.clear()
        w = self._data.get(self._folder_of.get(it.wafer))
        if w is None or not w.has_scan or it.kind == B.KIND_HEIGHT:
            self.scan_pic.setText(_KO.ZO_DETAIL_SCAN_NONE)
            return
        if k in self._scans:
            crop = self._scans[k]
            if crop is None:
                self.scan_pic.setText(_KO.ZO_DETAIL_SCAN_NONE)
            else:
                self.scan_pic.setPixmap(QPixmap.fromImage(crop).scaled(
                    DETAIL_PIC, DETAIL_PIC, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation))
            return
        self.scan_pic.setText(_KO.ZO_DETAIL_SCAN_WAIT)
        if k not in self._scan_threads:
            self._scan_timer.start()

    def _scan_current(self) -> None:
        it = self.current()
        w = self._data.get(self._folder_of.get(it.wafer)) if it is not None else None
        if w is not None and w.has_scan and it.kind != B.KIND_HEIGHT and item_key(it) not in self._scans:
            self._scan_thread(item_key(it), w.folder, (it.x, it.y))

    def _scan_thread(self, k: tuple, folder: Path, xy: tuple) -> "_ScanFind":
        """이 Defect 의 Scan 찾기 — 이미 찾는 중이면 그 스레드를 돌려준다(목록을 오가거나 크게보기를 눌러도 한 번만)."""
        th = self._scan_threads.get(k)
        if th is None:
            th = _ScanFind(k, folder, xy)
            th.done.connect(self._on_scan_found)
            self._scan_threads[k] = th
            start_detached(th, _LIVE)
        return th

    def _on_scan_found(self, _gen: int, res, _err: str) -> None:
        self._on_scan(*res)

    def _on_scan(self, k: tuple, crop) -> None:
        self._scan_threads.pop(k, None)
        self._scans[k] = crop
        if k == self._open:
            it = self.current()
            if it is not None:
                self._show_scan(it)

    # ------------------------------------------------------------------ 썸네일
    def _want(self, photo, size: int, kind: str) -> None:
        key = (str(photo), int(size), kind)
        self._wanted.add(key)
        if key in self._pending:
            return
        self._pending.add(key)
        if kind == "mid":
            self._detail_pool.submit(self._thumb_job, Path(photo), int(size), kind)
            return
        with self._q_lock:
            self._queue.append(key)
        self._thumb_pool.submit(self._thumb_next)       # 맡긴 수만큼 꺼낸다 — 무엇을 꺼낼지는 꺼낼 때 정한다

    def _thumb_next(self) -> None:
        """워커 스레드 — 줄에서 지금 보이는 칸의 사진을 먼저, 없으면 맨 앞을 꺼내 만든다."""
        with self._q_lock:
            if not self._queue:
                return
            hot = self._hot
            j = next((i for i, k in enumerate(self._queue) if k[0] in hot), 0)
            key = self._queue.pop(j)
        self._thumb_job(Path(key[0]), key[1], key[2])

    def _update_hot(self) -> None:
        """화면에 보이는 목록 칸의 사진 경로 — 일꾼이 이것부터 꺼낸다(GUI 스레드에서 새 집합으로 바꿔 끼운다)."""
        if self._view != "tiles" or not self._tiles:
            self._hot = frozenset()
            return
        top = self.grid_scroll.verticalScrollBar().value()
        bottom = top + self.grid_scroll.viewport().height()
        hot = set()
        for t in self._tiles.values():
            if t.wait_path is None:
                continue
            y = t.mapTo(self.grid_host, QPoint(0, 0)).y()
            if y + t.height() >= top and y <= bottom:
                hot.add(str(t.wait_path))
        self._hot = frozenset(hot)

    def _batch_add(self, photo) -> None:
        if self._batch is None:
            self._batch = {"t0": time.monotonic(), "need": set(), "n": 0}
        self._batch["need"].add(str(photo))
        self._batch["n"] += 1

    def _batch_done(self, path: str) -> None:
        b = self._batch
        if b is None or path not in b["need"]:
            return
        b["need"].discard(path)
        if not b["need"]:
            _LOG.info("어느 Zone 목록 사진 %d장 %.1f초 (NAS 에서 처음 받은 것만)", b["n"], time.monotonic() - b["t0"])
            self._batch = None

    def _show_small_detail(self, photo) -> bool:
        pm = image_io._get_tile_cache().get(_tile_key(photo, TILE_PX))
        if pm is None:
            return False
        self.color_pic.setPixmap(pm.scaled(DETAIL_PIC, DETAIL_PIC, Qt.AspectRatioMode.KeepAspectRatio,
                                           Qt.TransformationMode.SmoothTransformation))
        return True

    def _thumb_job(self, path: Path, size: int, kind: str) -> None:
        """워커 스레드 — QImage 까지만(QPixmap 은 GUI 스레드에서)."""
        key = (str(path), size, kind)
        sent = skipped = False
        try:
            if key not in self._wanted:
                skipped = True
                return
            # 목록 썸네일은 칸(118px)만 채우면 된다 — Wafer map 툴팁용 저화질(120px · Q60) 캐시를 쓴다(현택님 2026-11-24).
            tp = image_io.get_mid_path(path) if kind == "mid" else image_io.get_map_thumb_path(path)
            img = image_io.read_qimage_fit(tp, size)
            if img is None:
                return
            self._thumb_bus.ready.emit(path, size, kind, img)
            sent = True
        except Exception:       # noqa: BLE001 — 한 장 실패는 자리표시로 남는다
            _LOG.debug("썸네일 실패: %s", path, exc_info=True)
        finally:
            if not sent:
                self._pending.discard(key)
                if not skipped:                             # 실패도 묶음에서 뺀다(시간 기록이 영영 안 남지 않게)
                    self._thumb_bus.ready.emit(path, size, kind, None)
                # 건너뛴 사이 새 그리기가 다시 원했으면(그때는 '이미 하는 중' 이라 안 맡겼다) 여기서 다시 맡긴다.
                elif key in self._wanted:
                    self._want(path, size, kind)

    def _on_thumb(self, path, size: int, kind: str, img) -> None:
        self._pending.discard((str(path), size, kind))
        if img is None:                                     # 만들지 못했다 — 자리표시 그대로
            if kind != "mid":
                self._batch_done(str(path))
            return
        pm = QPixmap.fromImage(img)
        cache = image_io._get_tile_cache()
        if kind == "mid":
            cache.put(_mid_key(path, size), pm)
            it = self.current()
            if it is not None and it.photo is not None and str(it.photo) == str(path):
                self.color_pic.setPixmap(pm)
                if self._detail_t0 is not None and self._detail_t0[0] == str(path):
                    _LOG.info("어느 Zone 오른쪽 큰 사진 %.1f초", time.monotonic() - self._detail_t0[1])
                    self._detail_t0 = None
            return
        cache.put(_tile_key(path, size), pm)
        for t in self._tiles.values():
            if t.wait_path is not None and str(t.wait_path) == str(path):
                t.set_pixmap(pm)
        self._batch_done(str(path))
        it = self.current()                                 # 큰 사진이 아직이면 방금 온 작은 사진을 먼저 보인다
        if (it is not None and it.photo is not None and str(it.photo) == str(path)
                and image_io._get_tile_cache().get(_mid_key(path, DETAIL_PIC)) is None):
            self._show_small_detail(path)

    # ------------------------------------------------------------------ 조작
    def toggle(self, k: str, v) -> None:
        s = self._sel[k]
        s.discard(v) if v in s else s.add(v)
        # LOT 과 그 아래 웨이퍼는 한 묶음 — 다른 LOT 의 웨이퍼를 고르면 고른 LOT 이 그 웨이퍼를 가려 0 개가 됐다.
        if k == "wafer" and v in s:
            lot = getattr(self.wafer_of(v), "lot", None)
            self._sel["lot"] &= {lot}
        elif k == "lot" and v in s:
            self._sel["wafer"] = {n for n in self._sel["wafer"] if getattr(self.wafer_of(n), "lot", None) == v}
        self._shown = PAGE_TILES
        self._render()

    def only_zone(self, zone: str) -> None:
        """묶음 제목의 Zone — 왼쪽 Zone 칸과 같은 거르기로 그 Zone 만 남긴다.  이미 그 Zone 뿐이면 푼다."""
        if self._sel["zone"] != {zone}:
            self._sel["zone"].clear()
        self.toggle("zone", zone)

    def set_flag(self, key: str, value) -> None:
        if getattr(self._flags, key) == value:
            return
        setattr(self._flags, key, value)
        if key == "good":
            self._refresh_order()
        self._shown = PAGE_TILES
        self._render()

    def toggle_params(self) -> None:
        """[파라미터 열기] — Area · Width · Length · Contrast 하한 칸을 펴고 접는다(기본 접힘)."""
        self._params_open = not self._params_open
        self._swap_side()

    def clear_all(self) -> None:
        for e in self._edits().values():        # 쓰다 만 글자도 지운다
            e.setProperty("shown", e.text())
        for s in self._sel.values():
            s.clear()
        self._flags = B.Flags()
        self._refresh_order()
        self._shown = PAGE_TILES
        self._render()

    def set_sort(self, key: str) -> None:
        """한 번 = 큰 순, 두 번 = 작은 순, 세 번 = 끄기(분류 이름별 묶음으로) — Overkill 과 같은 `next_sort`."""
        self._sort = next_sort(self._sort, key)
        motion.swap_over(self.table if self._view == "table" else self.grid_scroll, self._render)

    def set_view(self, view: str) -> None:
        if view != self._view:
            # 타일 ↔ 표가 툭 바뀌지 않게 옛 모습의 사본을 얹어 흐린다(모션 후보 9).
            showing = self.table if self._view == "table" else self.grid_scroll

            def change() -> None:
                self._view = view
                self._render()
            motion.swap_over(showing, change)

    def more(self) -> None:
        """[더 보기] — 다음 묶음만 이어 붙인다(전부 다시 그리면 2천 장에서 누를 때마다 2초씩 걸렸다)."""
        if self._view != "tiles" or not self._tile_order:
            self._shown += PAGE_TILES
            self._render(keep_scroll=True)
            return
        old = self._shown
        self._shown += PAGE_TILES
        for _ in range(self._tail_n):                  # 끝의 간격 · [더 보기] · 빈칸을 뗀다(누른 버튼은 나중에 지운다)
            item = self.grid.takeAt(self.grid.count() - 1)
            w = item.widget() if item is not None else None
            if w is not None:
                w.hide()
                w.deleteLater()
        self._add_tiles(self._passed[old:self._shown])
        self._add_tail()
        self._render_bar()
        self._hot_timer.start()

    def _on_table_header(self, col: int) -> None:
        k, _n, d = TABLE_COLS[col]
        if d is not None:
            self.set_sort(k)

    def _on_table_pick(self) -> None:
        rows = self.table.selectionModel().selectedRows()
        if rows and 0 <= rows[0].row() < len(self._tile_order):
            self.open_item(self._tile_order[rows[0].row()])

    def current(self) -> Optional[B.Item]:
        if self._open is None:
            return None
        return next((i for i in self._passed if item_key(i) == self._open), None)

    def open_item(self, k: tuple) -> None:
        old = self._open
        self._open = k
        if old in self._tiles:
            self._tiles[old].set_open(False)
        if k in self._tiles:
            self._tiles[k].set_open(True)
        if old != k:
            motion.swap_over(self.detail, self._render_detail, duration=motion.DUR_SWIPE_IN)

    def move_current(self, dx: int, dy: int) -> bool:
        rows = [r for r in self._tile_rows if r]
        if not rows:
            return False
        cur = self._open
        pos = next(((ri, ci) for ri, r in enumerate(rows) for ci, k in enumerate(r) if k == cur), None)
        if pos is None:
            new = rows[0][0]
        elif dx or self._view == "table":
            flat = [k for r in rows for k in r]
            j = flat.index(cur) + (1 if (dx or dy) > 0 else -1)
            if j >= len(flat) and self._more_for_keys():
                return self.move_current(dx, dy)
            if not 0 <= j < len(flat):
                return False
            new = flat[j]
        else:
            ri = pos[0] + (1 if dy > 0 else -1)
            if ri >= len(rows) and self._more_for_keys():
                return self.move_current(dx, dy)
            if not 0 <= ri < len(rows):
                return False
            new = rows[ri][min(pos[1], len(rows[ri]) - 1)]
        if new == cur:
            return False
        if self._view == "table":
            self.table.selectRow(self._tile_order.index(new))
        else:
            self.open_item(new)
            if new in self._tiles:
                motion.ensure_visible_animated(self.grid_scroll, self.grid_host, self._tiles[new])
        return True

    def _more_for_keys(self) -> bool:
        """화살표가 보이는 사진 끝에 닿았다 — 사진 보기이고 남은 게 있으면 [더 보기] 처럼 다음 묶음을 붙인다."""
        if self._view != "tiles" or len(self._passed) <= self._shown:
            return False
        self.more()
        return True

    def keyPressEvent(self, e):         # noqa: N802
        step = {Qt.Key.Key_Left: (-1, 0), Qt.Key.Key_Right: (1, 0), Qt.Key.Key_Up: (0, -1),
                Qt.Key.Key_Down: (0, 1)}.get(e.key())
        if step is not None and not isinstance(self.focusWidget(), QLineEdit):
            self.move_current(*step)
            e.accept()
            return
        if e.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter) and not isinstance(self.focusWidget(), QLineEdit):
            self.enlarge_open()
            e.accept()
            return
        super().keyPressEvent(e)

    # ------------------------------------------------------------------ 크게 · 사진 정보 · 엑셀
    def enlarge_open(self) -> None:
        """Color 사진 크게보기 — 모든 화면과 같은 :func:`photo_menu.open_large`.  Scan 이 있는 웨이퍼면 이 Defect 의
        Surface.flt 좌표로 Scan 을 찾아 [Scan image 보기] 를 단다(Height 는 Scan 을 찾지 않는다 — 지금처럼)."""
        it = self.current()
        if it is None:
            return
        if it.photo is None:                    # 사진 없는 Defect — Scan 칸을 누른 것과 같다
            self._enlarge_scan()
            return
        w = self._data.get(self._folder_of.get(it.wafer))
        if w is not None and w.has_scan and it.kind != B.KIND_HEIGHT:
            photo_menu.open_large(self, it.photo, scan_at=(w.folder, (it.x, it.y)))
        else:
            photo_menu.open_large(self, it.photo, find_scan=False)

    def _enlarge_scan(self) -> None:
        """Scan 칸을 누르면 — 전체 Scan 위에 이 Defect(빨강) · 같은 Scan 의 다른 Defect(노랑)를 그려(뒤에서 읽어) 연다.
        Overkill 튜닝의 Scan Crop 크게보기와 같은 길(예전엔 잘라낸 Crop 만 보였다, 사용자 결정 R1)."""
        it = self.current()
        crop = self._scans.get(item_key(it)) if it is not None else None
        if crop is None or self._full_scan is not None:     # 읽는 중 — 빠른 두 번 클릭이 뷰어를 두 장 띄우지 않게
            return
        w = self._data.get(self._folder_of.get(it.wafer))
        if w is None:
            photo_menu.open_scan(self, None, crop, _KO.ZO_DETAIL_SCAN)
            return
        folder, xy = w.folder, (it.x, it.y)
        th = photo_menu.ScanLoad(lambda: SI.resolve_xy(folder, xy), prefer=crop.text("src"))
        th.signals.done.connect(self._on_full_scan)
        self._full_scan, self._full_scan_crop = th, crop
        th.start()

    def _on_full_scan(self, shown) -> None:
        """Scan 원본을 읽었다 — 전체 Scan + 상자, 못 읽었으면(``None``) Crop 그 자체를 크게 본다."""
        crop, self._full_scan, self._full_scan_crop = self._full_scan_crop, None, None
        photo_menu.open_scan(self, shown, crop, _KO.ZO_DETAIL_SCAN)

    def _current_photo(self):
        it = self.current()
        return it.photo if it is not None else None

    def open_info(self) -> None:
        it = self.current()
        if it is None:
            return
        if it.photo is None:                    # 사진 없는 Defect — 그 Scan 에서 이 Defect(Surface.flt 순번)를 고른다
            src = self._scan_src(it)
            if src is not None:
                photo_menu.open_info(self, src, focus=it.index)
            return
        # 우클릭 [Defect 정보] 와 같은 창(전체 크기) — 같은 화면에서 크기가 둘이었다.
        photo_menu.open_info(self, it.photo)

    def excel_picks(self) -> tuple:
        """지금 고른 Defect 중 사진 있는 것 → ``({slot명: [사진]}, {slot명: 카세트 슬롯})`` — Defect 추출과 같은 입력."""
        by_folder: dict = {}
        for it in self._passed:
            if it.photo is not None:
                by_folder.setdefault(self._folder_of[it.wafer], []).append(it.photo)
        # 이름은 폴더 순서로 붙인다 — 화면 정렬을 바꿔도 같은 웨이퍼가 같은 이름이 되게.
        live = self._wafer_folders()
        order = [f for f in live if f in by_folder] + [f for f in by_folder if f not in live]
        picked: dict = {}
        numbers: dict = {}
        for folder in order:
            name = folder.name if folder.name not in picked else f"{folder.parent.name}/{folder.name}"
            base, k = name, 2
            while name in picked:        # 부모 이름까지 같으면 번호를 붙인다 — 한 slot 에 섞이지 않게
                name, k = f"{base} ({k})", k + 1
            picked[name] = by_folder[folder]
            w = self._data.get(folder)
            if w is not None and w.slot:
                numbers[name] = w.slot
        return picked, numbers

    def save_excel(self) -> None:
        from ...workers import exporter as ex
        picked, numbers = self.excel_picks()
        n = sum(len(v) for v in picked.values())
        if not n:
            self._show_notice(_KO.ZO_EXCEL_NONE, kind="warn")
            return
        layouts = [(ex.RECIPE_LAYOUT_SINGLE, _KO.EXTRACT_SAVE_SINGLE), (ex.RECIPE_LAYOUT_SHEETS, _KO.EXTRACT_SAVE_SHEETS),
                   (ex.RECIPE_LAYOUT_COLUMNS, _KO.EXTRACT_SAVE_COLUMNS)]
        from .extract_save_dialog import ExtractSaveDialog
        pick = ExtractSaveDialog(layouts, len(picked), n, parent=self, title=_KO.ZO_BTN_EXCEL,
                                 summary=_KO.ZO_EXCEL_BODY_FMT.format(n=f"{n:,}", w=len(picked)))
        sheets.run(pick)
        choice = pick.choice
        pick.deleteLater()
        if choice not in dict(layouts):
            return
        lot = self._roots[0].name if self._roots else "Defect"
        name = _KO.ZO_EXCEL_NAME_FMT.format(lot=lot, ts=datetime.now().strftime("%Y%m%d_%H%M"))
        self._pending_excel = (choice, picked, numbers)
        # 처음 여는 폴더는 다른 저장과 같은 결과 폴더(현택님 2026-11-25 Q3 A안).
        self._xlsx_picker.open(_KO.ZO_SAVE_XLSX_TITLE, str(paths.results_dir() / name),
                               "Excel (*.xlsx)", "xlsx")

    def _on_xlsx_picked(self, path: str) -> None:
        pending, self._pending_excel = self._pending_excel, None
        if not path or pending is None:
            return
        self._start_excel(Path(path), *pending)

    def _start_excel(self, dst, choice, picked, numbers) -> None:
        """P3 — 저장을 시작한다([다시 시도] 가 같은 인자로 다시 부른다)."""
        from ...models.result import extract_result
        from ...workers import exporter as ex
        self._last_excel = (dst, choice, picked, numbers)
        template = paths.template_path()
        result = extract_result("", picked, slot_numbers=numbers)
        from .wafer_map_view import render_map_png
        exporter = ex.ExcelExporter(result, dst, template_path=template if template.exists() else None,
                                    map_renderer=render_map_png, recipe_layout=choice)
        self._exporter = exporter
        self._loading.show_overlay(_KO.LOAD_EXPORT, cancelable=True)
        exporter.signals.progress.connect(self._on_excel_progress)
        exporter.signals.done.connect(self._on_excel_done)
        exporter.signals.failed.connect(self._on_excel_failed)
        start_detached(exporter, _LIVE)     # 창이 먼저 지워져도 저장 스레드가 끝날 때까지 산다

    def done(self, r: int) -> None:     # type: ignore[override]
        """창을 닫으면 도는 엑셀 저장도 멈춘다 — 반쯤 쓴 파일이 남거나 닫힌 창이 저장 끝 안내를 띄우지 않게."""
        stop_export(self._exporter)
        super().done(r)

    def _on_excel_progress(self, done: int, total: int, msg: str) -> None:
        self._loading.set_progress(done, total, msg or _KO.LOAD_EXPORT)

    def _on_excel_done(self, path: str) -> None:
        if not self._overlay_on:        # 저장 중에 폴더를 더 넣어 읽기 막이 떠 있으면 그 막은 읽기가 끝날 때 걷는다
            self._loading.hide_overlay()
        self._saved = Path(path)
        self.saved_line.show_saved(path)
        QTimer.singleShot(0, self._offer_open)

    def _offer_open(self) -> None:
        path = self._saved
        sheets.ask_open_saved(self, path, notes=self._exporter.missed_notes())

    def _on_excel_failed(self, msg: str) -> None:
        if not self._overlay_on:
            self._loading.hide_overlay()
        if sheets.save_failed(self, msg) and getattr(self, "_last_excel", None):
            self._start_excel(*self._last_excel)

    @tolerate_teardown
    def eventFilter(self, obj, ev):     # noqa: N802
        if ev.type() == QEvent.Type.Resize and obj is self.grid_scroll.viewport() and self._view == "tiles" \
                and self._tile_order and self._last_cols != self._cols():
            self._relayout_timer.start()
        return super().eventFilter(obj, ev)

    def _relayout_now(self) -> None:
        self._render(keep_scroll=True)

def _with_wafer(it: B.Item, n: int) -> B.Item:
    return it if it.wafer == n else replace(it, wafer=n)


def _class_name(name: str) -> str:
    """'29 · B R Surface Dark' → 'B R Surface Dark' — 값 칸의 첫 분류 · 재 분류(현택님 예시 그대로)."""
    return name.split(" · ", 1)[-1]


def _colrow(it: B.Item) -> str:
    return f"{it.col} / {it.row}" if it.col is not None and it.row is not None else "—"


def _int_or_none(text: str) -> Optional[int]:
    try:
        return int(text.strip())
    except ValueError:
        return None


def _nf(b):
    """버튼이 키보드 포커스를 가져가지 않게 — 누른 뒤 화살표가 버튼 사이를 옮겨 다녀 사진이 안 움직였다(Overkill 튜닝과 같게)."""
    b.setFocusPolicy(Qt.FocusPolicy.NoFocus)
    return b


def _num_text(v: float) -> str:
    """하한 칸 · 칩 글자 — 칸이 받는 소수 2자리까지 그대로(``:g`` 는 6자리에서 잘라 12345.25 가 12345.2 로 바뀌었다)."""
    return f"{v:.2f}".rstrip("0").rstrip(".")


def _float(text: str) -> float:
    try:
        return max(0.0, float(text))
    except ValueError:
        return 0.0

