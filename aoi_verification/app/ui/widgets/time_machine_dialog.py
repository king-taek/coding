"""Defect 타임머신 화면 — 기준 Step 웨이퍼의 결함을 하나씩 넘기며 다른 Step 의 같은 자리를 본다.

흐름은 Defect Tracking 과 같다: [열기] · 끌어 놓기(어디를 넣어도 LOT 로 맞춘다) → 머리줄에서 기준 Step · 웨이퍼 →
결함을 아래 줄 · 키보드 ← → 로 옮기며 사진 칸(Step 하나 = 칸 하나)으로 본다 → 기준 사진의 ☆(Space) 로 담기 →
[엑셀](담은 결함만, '사진 대조' 한 시트).  Step 줄(공정 순서 점)이 어느 Step 에 짝이 있는지 보이고, 누르면 숨긴다.

개선(사용자 고름 2026-12-17, 17개 전부):
- 속도 — 웨이퍼 하나 볼 때 그 웨이퍼 사진만 좌표 읽기(:func:`TM.prepare`), 웨이퍼 · 기준을 바꿔도 읽은 것은
  다시 쓰기(좌표 캐시는 새 LOT 를 열 때만 비운다), 준비된 Step 부터 보이기(화면을 막지 않는다 —
  진행은 머리줄 아래 얇은 막대, 값은 ``set_progress`` 와 같은 규약: total ≤ 0 이면 busy), 앞뒤 Defect 사진
  미리 읽기 · 사진 일꾼 셋 · 아래 줄은 보이는 것만.
- 화면 — 상자 선 없이 사진만(이름 · 상태는 사진 아래에 얇게 겹침), 짝 없는 Step 은 Step 줄의 흰 점으로만(못 본 Step 은 까닭 글로),
  머리 한 줄(크기 막대도 여기), 정보 알림은 잠깐 뜨는 글(경고 · 되돌리기만 알림 줄), 아래 줄에 짝 수 · ★, 두 번 누르면 크게.
- 넣는 방식 — 여는 곳은 하나([열기] · 끌어 놓기), 지금 LOT 안이면 묻지 않고 그 자리로, 밖이면 '기준으로 열기 /
  비교에 더하기' 를 묻는다.  담은 Defect 가 사라지기 전에 묻고, 여러 개를 넣으면 나머지는 비교에 더한다.

계산은 :mod:`~...models.time_machine`(순수 로직): 폴더 열기 · 준비는 일꾼 스레드, 결함 옮기기는 준비한 표에서
찾기만 한다.  사진은 :class:`_ThumbJob` 스레드들이 줄여서 읽는다(화면 스레드는 읽지 않는다).
"""

from __future__ import annotations

import dataclasses
import logging
import time
from collections import OrderedDict
from datetime import datetime
from pathlib import Path
from typing import Callable, Dict, List, Optional, Tuple

from PyQt6 import sip
from PyQt6.QtCore import QEvent, QObject, QPointF, QRectF, QSize, Qt, QThread, QTimer, pyqtSignal
from PyQt6.QtGui import (QColor, QFont, QFontMetrics, QIcon, QImage, QImageReader,
                         QKeySequence, QPainter, QPen, QPixmap, QPolygonF, QShortcut)
from PyQt6.QtWidgets import (QComboBox, QDialog, QFrame, QGridLayout, QHBoxLayout, QLabel,
                             QListView, QListWidget, QListWidgetItem, QProgressBar, QPushButton,
                             QScrollArea, QStackedWidget, QStyledItemDelegate, QVBoxLayout, QWidget)

from ... import i18n
from ...config import CONFIG
from ...coords import clear_caches
from ...coords.ini_text import read_failures
from ...coords.models import NUMBER_WARN_NO_GRID
from ...coords.single_info import number_warn_line
from ...models import time_machine as TM
from ...utils import image_io, paths
from ...workers import time_machine_excel as TX
from .. import motion, theme
from ..deferred import call_later
from ..detached import BgCall, start_detached, stop_export
from ..drop_overlay import DropTarget
from ..drop_paths import guess_kinds, install_paste
from ..folder_picker import FolderPicker, SavePicker, start_for_scan_folder
from ..teardown import tolerate_teardown
from . import menus, photo_menu
from . import sheet_host as sheets
from .coord_calibration_dialog import MAX_SRC_TILES, CoordCalibrationDialog
from .loading_overlay import LoadingOverlay
from .neon_button import NeonButton
from .no_wheel_slider import SizeRow
from .notice_bar import NoticeBar
from .option_group import steady_width
from .tool_open_save import EmptyOpen, SavedLine, bind_open_key, remember_folder
from .photo_tile import fit

_LOG = logging.getLogger("aoi.time_machine")
_KO = i18n.KO
_LIVE: set = set()                 # 화면이 닫혀도 도는 스레드를 붙들어 둔다
_INNER_BAR = "border-radius: 6px; margin: 4px 12px 0 12px;"
NOTICE_MS = 5000
TOAST_MS = 3500
TILE_W = 260                       # 사진 칸 폭 기본값 — 아래 줄 오른쪽 막대로 바꾼다
TILE_MIN, TILE_MAX = 160, 640      # 640 = 컬러 Defect 사진의 원래 폭 — 더 키우면 흐려진다
BIG_PX = 640                       # 칸 최대 폭.  큰 사진을 줄여 읽는 긴 변(칸 폭이 바뀌어도 같은 그림을 다시 쓴다)
SMALL_PX = 52
MORE_STEP = 24                     # [+N] 을 누를 때마다 더 펴는 작은 후보 수
FILM_PX = 72
FILM_MAX = 3000                    # 아래 줄에 올리는 결함 수(웨이퍼를 이어 붙인 전체) — 넘으면 알린다(← → 는 전부 옮긴다)
FILM_DIV = 34                      # 웨이퍼가 바뀌는 칸 앞의 띠(웨이퍼 이름) 폭
GRID_GAP = 10
SIDE_W = 212                       # 왼쪽 Step 목록 폭
THUMB_JOBS = 3                     # 사진 일꾼 수 — 한 장씩 차례로 읽던 것을 나눠 읽는다
FILM_JOBS = 2                      # 아래 줄 일꾼 수 — 칸 사진과 따로 돌아 Defect 를 넘겨도 멈추지 않는다
FILM_CHUNK = 6                     # 아래 줄 일꾼 하나가 한 번에 맡는 장수(작게 — 옆으로 넘기면 새로 보이는 것부터)
IMAGE_CACHE = 200                  # 줄여 읽은 그림 기억 개수(오래 안 본 것부터 버린다)
_STAR_ON = "#F2C14E"               # 담은 별 — 사진(어두운 바탕) 위라 테마와 무관하게 같은 노랑

_WARN_TEXT = {TM.W_AMBIGUOUS: _KO.TM_WARN_AMBIGUOUS, TM.W_NO_OFFSET: _KO.TM_WARN_NO_OFFSET,
              TM.W_NOTCH: _KO.TM_WARN_NOTCH, TM.W_TARGET_NO_COORD: _KO.TM_WARN_TARGET_NO_COORD,
              TM.W_FRAME: _KO.TM_WARN_FRAME, TM.W_EMPTY_INFO_HERE: _KO.TM_WARN_EMPTY_INFO_HERE,
              TM.W_PARTIAL_ID: _KO.TM_WARN_PARTIAL_ID}

# Step 줄 점의 상태 — ST_NONE 은 '찍었는데 이 자리에 없음', ST_MISS 는 '못 봄'(폴더 · 좌표가 없거나 못 읽었거나 멈춤)
ST_BASE, ST_OK, ST_NONE, ST_PENDING, ST_MISS = "base", "ok", "none", "pending", "miss"
# 왼쪽 목록 위 [전체 · 1차 · 재리뷰]
SEG_ALL, SEG_FIRST, SEG_RE = "all", "first", "re"


def _nf(b):
    """버튼이 키보드 포커스를 가져가지 않게 — ← → 가 결함을 옮긴다(다른 도구 화면과 같게)."""
    b.setFocusPolicy(Qt.FocusPolicy.NoFocus)
    b.setAutoDefault(False)
    return b


def _repolish(w: QWidget) -> None:
    w.style().unpolish(w)
    w.style().polish(w)


def _inside(p: Path, folder: Path) -> bool:
    return p == folder or folder in p.parents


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


def miss_text(res: TM.StepResult) -> str:
    """짝이 없는 Step 을 아예 **못 본** 것이면 그 까닭('못 읽음' · '폴더 없음' · '좌표 없음'), 봤는데 없는 것이면 빈 글자.

    '못 읽음' 이 먼저다 — 서버가 끊겨 비어 보인 것을 '없음' 이라고 적지 않는다.  사진 일부만 좌표가 없는 Step 은
    본 것으로 친다(그 수는 툴팁의 :func:`_warn_notes`)."""
    if res.unread or TM.W_FRAME in res.warnings:
        return _KO.TM_MISS_READ
    if TM.W_NO_WAFER in res.warnings:
        return _KO.TM_MISS_FOLDER
    if ({TM.W_TARGET_NO_COORD, TM.W_KLA_INFO_EMPTY} & set(res.warnings)
            or 0 < res.n_photos <= res.n_no_coord):
        return _KO.TM_MISS_COORD
    return ""


def none_reason(res: TM.StepResult) -> str:
    """짝 없는 Step 의 이유 — Step 줄 점에 마우스를 올리면 보인다."""
    miss = miss_text(res)
    return {_KO.TM_MISS_READ: _KO.TM_NO_READ, _KO.TM_MISS_FOLDER: _KO.TM_NO_WAFER}.get(miss, miss) or _KO.TM_NO_PAIR_NEAR


def _warn_notes(res: TM.StepResult) -> List[str]:
    notes = [_WARN_TEXT.get(w, w) for w in res.warnings if w not in (TM.W_NO_WAFER, TM.W_KLA_INFO_EMPTY)]
    if TM.W_KLA_INFO_EMPTY in res.warnings and res.info_file is not None:
        notes.insert(0, _KO.TM_WARN_KLA_EMPTY_FMT.format(name=res.info_file.name))
    if res.n_no_coord:
        notes.append(_KO.TM_NO_COORD_FMT.format(n=res.n_no_coord))
    return notes


def _num_text(c: TM.Candidate) -> str:
    """칸의 col / row — 번호가 확실하지 않으면 앞에 ⚠, 격자를 못 읽었으면 번호 대신 '확인 불가'."""
    if c.number_warn == NUMBER_WARN_NO_GRID:
        return _KO.DEFECT_COL_UNKNOWN_VALUE
    num = _KO.TM_NUM_FMT.format(c=c.screen_col, r=c.screen_row)
    return f"{_KO.TM_WARN_MARK} {num}" if c.number_warn else num


def _no_slot(name: str) -> str:
    """``WaferID(#N)`` → ``WaferID``."""
    return name.rsplit("(#", 1)[0]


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
                if sz.isValid() and max(sz.width(), sz.height()) > px:    # 원본보다 크게 풀어 읽지 않는다
                    rd.setScaledSize(sz.scaled(px, px, Qt.AspectRatioMode.KeepAspectRatio))
                img = rd.read()
            except Exception:
                _LOG.debug("썸네일 실패: %s", path, exc_info=True)
            self.ready.emit(self._gen, path, px, img)


def _offsets_of(manual: dict, base_key) -> dict:
    """손으로 정한 보정값 중 기준 ``base_key`` 에 쓸 것 — {상대 단위 key: (dx, dy)}(Camtek − KLA 라 기준을 바꿔도 같다)."""
    return {k: v for pair, v in manual.items() if base_key in pair for k in pair if k != base_key}


class _Prepare(QThread):
    """기준 웨이퍼를 두고 단위들의 좌표 · 보정을 준비한다(:func:`TM.prepare`) — 표가 되는 대로 하나씩 올린다."""

    class _Sig(QObject):
        progress = pyqtSignal(int, int, str)
        started = pyqtSignal(int, object)            # 기준 웨이퍼를 읽은 세션(표는 비어 있다)
        table = pyqtSignal(int, object, object)      # 단위 key, 표
        done = pyqtSignal(int)
        failed = pyqtSignal(int, str)

    def __init__(self, gen: int, base: TM.Unit, wafer: Path, units: list, manual: dict) -> None:
        super().__init__()
        self._gen, self._base, self._wafer, self._units = gen, base, wafer, list(units)
        self._offsets = _offsets_of(manual, base.key)
        self.signals = self._Sig()

    def run(self) -> None:      # type: ignore[override]
        g, sig = self._gen, self.signals
        try:
            sig.progress.emit(0, 0, _KO.TM_LOADING)       # 단위 수를 세기 전은 busy
            TM.prepare(self._base, self._wafer, self._units,
                       progress=lambda d, t, m: sig.progress.emit(d, t, m),
                       stop=self.isInterruptionRequested,
                       on_start=lambda s: sig.started.emit(g, s),
                       on_table=lambda k, t: sig.table.emit(g, k, t), offsets=self._offsets)
            if not self.isInterruptionRequested():
                sig.done.emit(g)
        except Exception as exc:
            _LOG.warning("타임머신 준비 실패", exc_info=True)
            sig.failed.emit(g, str(exc) or exc.__class__.__name__)


class _FillTables(QThread):
    """[출력] 전에 담은 Defect 의 세션에서 빠진 Step 표를 채운다(:func:`TM.prepare`) — ``jobs`` = [(세션, 단위들)]."""

    class _Sig(QObject):
        progress = pyqtSignal(int, int, str)
        done = pyqtSignal(int, object)               # [(세션, 새로 읽은 세션)]
        failed = pyqtSignal(int, str)

    def __init__(self, gen: int, jobs: list, manual: dict) -> None:
        super().__init__()
        self._gen, self._jobs, self._manual = gen, list(jobs), dict(manual)
        self.signals = self._Sig()

    def run(self) -> None:      # type: ignore[override]
        sig, out, at = self.signals, [], 0
        total = sum(len(units) for _s, units in self._jobs)      # 웨이퍼 × Step
        try:
            for sess, units in self._jobs:
                got = TM.prepare(sess.base_unit, sess.base_wafer, units, tol=sess.tol,
                                 progress=lambda d, t, m, at=at: sig.progress.emit(at + d, total, m),
                                 stop=self.isInterruptionRequested,
                                 offsets=_offsets_of(self._manual, sess.base_unit.key))
                if self.isInterruptionRequested():
                    return
                out.append((sess, got))
                at += len(units)
        except Exception as exc:
            _LOG.warning("타임머신 빠진 Step 읽기 실패", exc_info=True)
            sig.failed.emit(self._gen, str(exc) or exc.__class__.__name__)
            return
        sig.done.emit(self._gen, out)


class _BgPrepare(QThread):
    """지금 웨이퍼를 다 읽은 뒤 기준 단위의 다른 웨이퍼들을 차례로 미리 준비한다 — 아래 줄의 짝 수 배지가
    가 보지 않은 웨이퍼에도 뜨게.  화면 세션은 건드리지 않고 다 된 세션만 ``ready`` 로 올린다.
    ``jobs`` = [(웨이퍼, 단위들)] — 읽어 둔 세션이 있는 웨이퍼는 빠진 단위만 온다."""
    ready = pyqtSignal(int, object)          # 세대, 세션

    def __init__(self, gen: int, base: TM.Unit, jobs: list, manual: dict) -> None:
        super().__init__()
        self._gen, self._base, self._jobs = gen, base, list(jobs)
        self._offsets = _offsets_of(manual, base.key)

    def run(self) -> None:      # type: ignore[override]
        for w, units in self._jobs:
            if self.isInterruptionRequested():
                return
            try:
                sess = TM.prepare(self._base, w, units, stop=self.isInterruptionRequested,
                                  offsets=self._offsets)
            except Exception:
                _LOG.debug("타임머신 미리 준비 실패: %s", w, exc_info=True)
                continue
            if self.isInterruptionRequested():
                return                          # 멈추라 했다 — 덜 찬 표는 올리지 않는다
            self.ready.emit(self._gen, sess)


class _CalPrep(QThread):
    """[좌표 수동 보정] 창에 줄 자료 — 좌표 읽기(:func:`TM.calibration_entries`)와 창이 여는 순간 화면 스레드가
    읽을 기준 사진 썸네일을 미리 만든다(``main_window._CalibPrepWorker`` 와 같은 일)."""

    class _Sig(QObject):
        progress = pyqtSignal(int, int)
        done = pyqtSignal(int, object)               # (entries, auto, 기준이 KLA 인가)
        failed = pyqtSignal(int, str)

    def __init__(self, gen: int, base: TM.Unit, unit: TM.Unit, wafer: Optional[Path]) -> None:
        super().__init__()
        self._gen, self._base, self._unit, self._wafer = gen, base, unit, wafer
        self.signals = self._Sig()

    def run(self) -> None:      # type: ignore[override]
        sig = self.signals
        try:
            got = TM.calibration_entries(self._base, self._unit, lambda d, t, m: sig.progress.emit(d, t),
                                         self.isInterruptionRequested, wafer=self._wafer)
            shown = got[0][:MAX_SRC_TILES]
            for i, e in enumerate(shown, start=1):
                if self.isInterruptionRequested():
                    return
                try:
                    image_io.get_thumb_path(e[0].path)
                except Exception:                    # 못 만든 사진은 창이 빈 칸으로 보인다
                    _LOG.debug("보정 썸네일 실패: %s", e[0].path, exc_info=True)
                sig.progress.emit(i, len(shown))
        except Exception as exc:
            _LOG.warning("타임머신 좌표 보정 준비 실패", exc_info=True)
            sig.failed.emit(self._gen, str(exc) or exc.__class__.__name__)
            return
        if not self.isInterruptionRequested():
            sig.done.emit(self._gen, got)


class _Pic(QLabel):
    """사진 칸 — 테두리 없이 사진만.  누르면 바로 ``clicked``, 두 번 누르면 ``double_clicked``(= 크게 보기,
    앱의 다른 사진과 같다 — 2026-11-24 결정), 오른쪽 버튼은 사진 메뉴(크게 보기 · Defect 정보 · GL)."""
    clicked = pyqtSignal(object)
    double_clicked = pyqtSignal(object)

    def __init__(self, path: Optional[Path], w: int, h: int, parent=None, tip: str = "",
                 role: str = "tmPic") -> None:
        super().__init__(parent)
        self.path = path
        self.setProperty("role", role)
        self.setFixedSize(w, h)
        self.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._img: Optional[QImage] = None
        if path is not None:
            self.setCursor(Qt.CursorShape.PointingHandCursor)
            self.setToolTip(f"{path.name}\n{tip}" if tip else path.name)

    def set_picked(self, on: bool) -> None:
        self.setProperty("picked", "true" if on else "false")
        _repolish(self)

    def set_image(self, img: QImage) -> None:
        if img is None or img.isNull():
            return
        self._img = img
        pm = fit(QPixmap.fromImage(img), self.width(), self.height(), self.devicePixelRatioF())
        self.setPixmap(pm)
        self._hug(pm)

    def _hug(self, pm: QPixmap) -> None:
        """사진 아래 이름 띠 · ☆ 를 사진 폭에 맞춘다 — 둘레 바탕색 위로 띠가 삐져나오지 않게."""
        cap = self.findChild(QLabel, "tmCap")
        if cap is None:
            return
        size = pm.deviceIndependentSize()
        w = max(round(size.width()), min(TILE_MIN, self.width()))      # 아주 좁은 사진도 글은 읽히게
        x, bottom = (self.width() - w) // 2, (self.height() + round(size.height())) // 2
        cap.setFixedWidth(w)
        cap.adjustSize()
        cap.move(x, bottom - cap.height())
        star = self.findChild(_Star)
        if star is not None:
            star.move(x + w - 30, (self.height() - round(size.height())) // 2 + 6)

    def mousePressEvent(self, e):           # noqa: N802
        if e.button() == Qt.MouseButton.LeftButton and self.path is not None:
            self.clicked.emit(self.path)
            e.accept()
            return
        super().mousePressEvent(e)

    def mouseDoubleClickEvent(self, e):     # noqa: N802
        if e.button() == Qt.MouseButton.LeftButton and self.path is not None:
            self.double_clicked.emit(self.path)
            e.accept()
            return
        super().mouseDoubleClickEvent(e)

    def contextMenuEvent(self, e):          # noqa: N802
        if self.path is not None and photo_menu.ask(self, e.globalPos(), self.path):
            photo_menu.open_large(self, self.path, origin=self)


class _Star(QPushButton):
    """기준 사진 오른쪽 위 ☆ — 글꼴에 별 글자가 없는 PC 도 있어 직접 그린다(담으면 채운 노란 별)."""

    def paintEvent(self, e):    # noqa: N802
        import math
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(0, 0, 0, 130))
        p.drawEllipse(QRectF(self.rect()))
        cx, cy = self.width() / 2, self.height() / 2 + 0.5
        ro, ri = self.width() * 0.32, self.width() * 0.13
        pts = [QPointF(cx + (ro if k % 2 == 0 else ri) * math.sin(k * math.pi / 5),
                       cy - (ro if k % 2 == 0 else ri) * math.cos(k * math.pi / 5)) for k in range(10)]
        on = self.isChecked()
        pen = QPen(QColor(_STAR_ON if on else "#FFFFFF"), 1.6)
        pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
        if not self.isEnabled():
            p.setOpacity(0.35)
        p.setPen(pen)
        p.setBrush(QColor(_STAR_ON) if on else Qt.BrushStyle.NoBrush)
        p.drawPolygon(QPolygonF(pts))
        p.end()


class _Tile(QFrame):
    """Step 하나의 칸 — 상자 선 없이 사진 + 사진 아래에 얇게 겹친 이름 · 상태(기준만 강조 테두리).

    후보가 여럿이면 아래에 작은 후보(누르면 고른다).  기준 칸 오른쪽 위 ☆ 로 담는다."""

    def __init__(self, res: Optional[TM.StepResult], dlg: "TimeMachineDialog", *,
                 pending: Optional[TM.Unit] = None) -> None:
        super().__init__()
        self.res, self._dlg = res, dlg
        w = dlg.tile_w()
        h = int(w * 0.8)
        self.setProperty("role", "tmTile")
        self.setProperty("base", "true" if res is not None and res.is_target else "false")
        self.setProperty("pending", "true" if pending is not None else "false")
        self.setFixedWidth(w + 4)
        v = QVBoxLayout(self)
        v.setContentsMargins(0, 0, 0, 0)      # 테두리 2 px 는 스타일시트가 이미 비운다 — 더 비우면 사진이 오른쪽 테두리를 덮는다
        v.setSpacing(4)
        if pending is not None:
            self.big = _Pic(None, w, h, self)
            self.big.setText(_KO.TM_TILE_PENDING)
            v.addWidget(self.big)
            self._caption(pending.label, "")
            return
        chosen = dlg.choice_of(res)
        cand, state = pick_of(res, chosen, dlg.tol())
        notes = _warn_notes(res)
        why = number_warn_line(cand.number_warn) if cand else ""
        tip = "\n".join([_KO.TM_TILE_TIP, *dlg.tile_details(res), *notes, *([why] if why else [])])
        self.big = _Pic(cand.path if cand else None, w, h, self, tip)
        if cand is None:
            self.big.setText(_KO.TM_WARN_TARGET_NO_COORD if res.is_target else _KO.TM_NO_PAIR)
        else:
            self.big.double_clicked.connect(self._open_large)
            dlg.want(cand.path, BIG_PX, self.big.set_image)
        v.addWidget(self.big)
        line2 = dlg.tile_status(res, cand, state)
        if notes:
            line2 = (_KO.TM_WARN_MARK + " " + line2).strip()
        self._caption(res.name, line2)
        if res.is_target:
            self.star = _Star(self.big)
            self.star.setCheckable(True)
            self.star.setFocusPolicy(Qt.FocusPolicy.NoFocus)
            self.star.setCursor(Qt.CursorShape.PointingHandCursor)
            self.star.setToolTip(_KO.TM_TAKE_TIP)
            self.star.setProperty("role", "tmStar")
            self.star.setFixedSize(24, 24)
            self.star.move(w - 30, 6)
            self.star.setEnabled(cand is not None)
            self.star.clicked.connect(dlg.toggle_take)
            self.sync_star()
        if len(res.candidates) > 1 and not res.is_target:
            grid = QGridLayout()
            grid.setContentsMargins(0, 0, 0, 0)
            grid.setSpacing(4)
            grid.setAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop)
            per = max(1, (w + 4) // (SMALL_PX + 4))
            n, shown = len(res.candidates), len(res.candidates)
            folded = n > per * 2                              # 두 줄을 넘으면 마지막 칸은 [+N] · [접기]
            if folded:
                shown = min(n, per * 2 - 1 + MORE_STEP * dlg.more_of(res))
            for i, c in enumerate(res.candidates[:shown]):
                why = number_warn_line(c.number_warn)
                p = _Pic(c.path, SMALL_PX, SMALL_PX, self,
                         "\n".join([f"{_KO.TM_CAND_DIST_FMT.format(d=c.dist)} {_num_text(c)}",
                                    *([why] if why else []), _KO.TM_CAND_TIP]),
                         role="tmSmall")
                p.set_picked(cand is not None and c.path == cand.path)
                p.clicked.connect(self._choose)
                p.double_clicked.connect(self._open_large)
                dlg.want(c.path, SMALL_PX, p.set_image)
                grid.addWidget(p, i // per, i % per)
            if folded:
                b = _nf(QPushButton(_KO.TM_MORE_FMT.format(n=n - shown) if shown < n else _KO.TM_LESS, self))
                b.setProperty("role", "tmMore")
                b.setFixedSize(SMALL_PX, SMALL_PX)
                b.setCursor(Qt.CursorShape.PointingHandCursor)
                b.setToolTip(_KO.TM_MORE_TIP if shown < n else _KO.TM_LESS_TIP)
                b.clicked.connect(lambda _c=False, full=shown >= n: dlg.show_more(res, full))
                grid.addWidget(b, shown // per, shown % per)
            v.addLayout(grid)
        v.addStretch(1)
        if not self.big.pixmap().isNull():           # 이미 읽어 둔 사진은 이름 띠 · ☆ 를 만들기 전에 들어왔다
            self.big._hug(self.big.pixmap())

    def _caption(self, top: str, bottom: str) -> None:
        cap = QLabel(f"{top}\n{bottom or ' '}", self.big)      # 늘 두 줄 — 칸마다 띠 높이가 같게
        cap.setObjectName("tmCap")
        cap.setProperty("role", "tmCap")
        cap.setWordWrap(True)
        cap.setFixedWidth(self.big.width())
        cap.adjustSize()
        cap.move(0, self.big.height() - cap.height())
        self.cap = cap

    def sync_star(self) -> None:
        star = getattr(self, "star", None)
        if star is None:
            return
        star.setChecked(self._dlg.is_taken())

    def _choose(self, path) -> None:
        self._dlg.choose(self.res, Path(path))

    def _open_large(self, path) -> None:
        photo_menu.open_large(self._dlg, Path(path), origin=self.sender() if isinstance(self.sender(), QWidget)
                              else self.big)


class _StepRow(QWidget):
    """왼쪽 Step 목록의 줄 하나 — 체크(보임) · 상태 점(기준 남색 · 짝 있음 초록 · 짝 없음 흰 점 · 읽는 중 점선) · 이름.
    못 본 Step 은 점 없이 오른쪽에 까닭만 회색 글로 적는다(``chip``).

    줄 전체를 누르면 숨기기/다시 보이기(기준은 늘 보인다).  오른쪽 버튼은 아무것도 하지 않는다
    (사용자 지시 2026-12-17 — 메뉴가 쓸모없었다).  사용자 고름 2026-12-17 '2A' — 위 점 줄은 숨긴 줄을 알아보기 어려웠다."""
    toggled = pyqtSignal(object)

    H = 30

    def __init__(self, key, name: str, state: str, hidden: bool, chip: str, tip: str, parent=None) -> None:
        super().__init__(parent)
        self.key, self.name, self.state, self.hidden, self.chip = key, name, state, hidden, chip
        self.setToolTip(tip)
        self.setFixedHeight(self.H)
        self.setAttribute(Qt.WidgetAttribute.WA_Hover)
        if state != ST_BASE:
            self.setCursor(Qt.CursorShape.PointingHandCursor)

    def event(self, e):     # 마우스가 올라오고 나갈 때 바탕을 다시 칠한다
        if e.type() in (QEvent.Type.HoverEnter, QEvent.Type.HoverLeave):
            self.update()
        return super().event(e)

    def paintEvent(self, e):    # noqa: N802
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        r = QRectF(self.rect()).adjusted(1, 1, -1, -1)
        if self.underMouse() and self.state != ST_BASE:
            hover = QColor(theme.ACCENT)
            hover.setAlpha(26)
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(hover)
            p.drawRoundedRect(r, 6, 6)
        cy = r.center().y()
        box = QRectF(8, cy - 7, 14, 14)              # 체크 — 채우면 보임, 비우면 숨김
        on = not self.hidden
        p.setOpacity(0.45 if self.state == ST_BASE else 1.0)
        p.setPen(QPen(QColor(theme.ACCENT if on else theme.MUTE), 1.5))
        p.setBrush(QColor(theme.ACCENT) if on else Qt.BrushStyle.NoBrush)
        p.drawRoundedRect(box, 3, 3)
        if on:
            pen = QPen(QColor(theme.ON_ACCENT), 2)
            pen.setCapStyle(Qt.PenCapStyle.RoundCap)
            p.setPen(pen)
            p.drawPolyline(QPolygonF([QPointF(box.left() + 3.2, cy), QPointF(box.left() + 6, cy + 3),
                                      QPointF(box.right() - 3, cy - 3.5)]))
        p.setOpacity(0.4 if self.hidden else 1.0)
        if self.state != ST_MISS:
            fill = {ST_BASE: theme.ACCENT, ST_OK: theme.PASS, ST_NONE: theme.PANEL, ST_PENDING: theme.LINE}[self.state]
            edge = {ST_BASE: theme.ACCENT, ST_OK: theme.PASS, ST_NONE: theme.MUTE, ST_PENDING: theme.MUTE}[self.state]
            pen = QPen(QColor(edge), 1.5)
            if self.state == ST_PENDING:
                pen.setStyle(Qt.PenStyle.DotLine)
            p.setPen(pen)
            p.setBrush(QColor(fill))
            p.drawEllipse(QRectF(30, cy - 4.5, 9, 9))
        f = p.font()
        right = r.right() - 4
        if self.state == ST_MISS:
            cf = QFont(f)
            cf.setPixelSize(theme.PROFILE.font_caption)
            p.setFont(cf)
            p.setPen(QColor(theme.MUTE))
            p.drawText(r.adjusted(0, 0, -4, 0), Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignRight, self.chip)
            right -= QFontMetrics(cf).horizontalAdvance(self.chip) + 6
        elif self.chip:
            cf = QFont(f)
            cf.setPointSizeF(max(7.0, f.pointSizeF() * 0.8))
            cf.setBold(True)
            cw = QFontMetrics(cf).horizontalAdvance(self.chip) + 10
            chip = QRectF(right - cw, cy - 8, cw, 16)
            base = self.state == ST_BASE
            p.setPen(QPen(QColor(theme.ACCENT if base else theme.MUTE), 1))
            tint = QColor(theme.ACCENT)
            tint.setAlpha(28)  # theme.ACCENT_TINT 는 rgba() 문자열이라 QColor 가 검게 읽는다
            p.setBrush(tint if base else Qt.BrushStyle.NoBrush)
            p.drawRoundedRect(chip, 8, 8)
            p.setFont(cf)
            p.setPen(QColor(theme.ACCENT if base else theme.MUTE))
            p.drawText(chip, Qt.AlignmentFlag.AlignCenter, self.chip)
            right = chip.left() - 6
        f.setBold(self.state == ST_BASE)
        p.setFont(f)
        p.setPen(QColor(theme.MUTE if self.hidden or self.state == ST_PENDING else theme.INK))
        text_r = QRectF(46, r.top(), max(0.0, right - 46), r.height())
        name = QFontMetrics(f).elidedText(self.name, Qt.TextElideMode.ElideMiddle, int(text_r.width()))
        p.drawText(text_r, Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft, name)
        p.end()

    def mousePressEvent(self, e):       # noqa: N802
        if e.button() == Qt.MouseButton.LeftButton and self.state != ST_BASE:
            self.toggled.emit(self.key)
            e.accept()
            return
        super().mousePressEvent(e)

    def contextMenuEvent(self, e):      # noqa: N802
        e.accept()                      # 메뉴 없음 — 위 창으로도 넘기지 않는다


class _FilmDelegate(QStyledItemDelegate):
    """아래 줄 사진 위에 — 오른쪽 아래 짝 있는 Step 수(0 은 회색), 왼쪽 위 ★(담은 Defect)."""

    def __init__(self, dlg: "TimeMachineDialog") -> None:
        super().__init__(dlg.film)
        self._dlg = dlg

    def paint(self, painter, option, index):     # noqa: D401
        from PyQt6.QtWidgets import QStyle
        n, taken = self._dlg.film_badge(index.row())
        r = QRectF(option.rect).adjusted(3, 3, -3, -3)
        painter.save()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        if self._dlg.is_wafer_start(index.row()):    # 웨이퍼가 바뀌는 자리 — 남색 띠 + 세로 웨이퍼 이름
            div = QRectF(option.rect.left(), option.rect.top() + 2, FILM_DIV - 4, option.rect.height() - 4)
            painter.fillRect(QRectF(div.left() + 1, div.top(), 2, div.height()), QColor(theme.ACCENT))
            w = self._dlg.wafer_of(self._dlg._strip[index.row()][1])
            f = painter.font()
            f.setPointSizeF(max(7.0, f.pointSizeF() * 0.8))
            f.setBold(True)
            painter.setFont(f)
            painter.setPen(QColor(theme.ACCENT))
            painter.save()
            painter.translate(div.left() + 5, div.bottom())
            painter.rotate(-90)
            txt = QRectF(0, 0, div.height(), div.width() - 5)
            fm = QFontMetrics(f)
            name = self._dlg.plain_name(w) if w else ""
            lines = [name]
            if fm.horizontalAdvance(name) > int(txt.width()) and len(name) > 4:   # 길면 끝 4글자를 둘째 줄로
                lines = [name[:-4], name[-4:]]
            name = "\n".join(fm.elidedText(x, Qt.TextElideMode.ElideLeft, int(txt.width())) for x in lines)
            painter.drawText(txt, Qt.AlignmentFlag.AlignCenter, name)
            painter.restore()
            r = r.adjusted(FILM_DIV, 0, 0, 0)
        icon = index.data(Qt.ItemDataRole.DecorationRole)
        if isinstance(icon, QIcon) and not icon.isNull():
            pm = icon.pixmap(FILM_PX, FILM_PX)
            sz = pm.size().scaled(r.size().toSize(), Qt.AspectRatioMode.KeepAspectRatio)
            box = QRectF(r.center().x() - sz.width() / 2, r.center().y() - sz.height() / 2, sz.width(), sz.height())
            painter.drawPixmap(box.toRect(), pm)
            r = box
        else:
            painter.fillRect(r, QColor(theme.PANEL))
        if option.state & QStyle.StateFlag.State_Selected:      # 지금 Defect — 강조 테두리(파란 띠 대신)
            painter.setPen(QPen(QColor(theme.ACCENT), 3))
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawRect(r.adjusted(-1.5, -1.5, 1.5, 1.5))
        f = painter.font()
        f.setBold(True)
        f.setPointSizeF(max(7.0, f.pointSizeF() * 0.85))
        painter.setFont(f)
        if n is not None:
            box = QRectF(r.right() - 20, r.bottom() - 20, 17, 17)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor(theme.PASS if n else theme.MUTE))
            painter.drawEllipse(box)
            painter.setPen(QColor(theme.ON_ACCENT))
            painter.drawText(box, Qt.AlignmentFlag.AlignCenter, str(n))
        if taken:
            import math
            cx, cy, ro, ri = r.left() + 11, r.top() + 11, 8.0, 3.4
            pts = [QPointF(cx + (ro if k % 2 == 0 else ri) * math.sin(k * math.pi / 5),
                           cy - (ro if k % 2 == 0 else ri) * math.cos(k * math.pi / 5)) for k in range(10)]
            painter.setPen(QPen(QColor(0, 0, 0, 160), 1))
            painter.setBrush(QColor(_STAR_ON))
            painter.drawPolygon(QPolygonF(pts))
        painter.restore()

    def sizeHint(self, option, index):           # noqa: N802
        extra = FILM_DIV if self._dlg.is_wafer_start(index.row()) else 0
        return QSize(FILM_PX + 8 + extra, int(FILM_PX * 0.8) + 8)


class TimeMachineDialog(DropTarget, QDialog):
    """왼쪽 메뉴 'Defect 타임머신' 화면."""

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setWindowTitle(_KO.TM_TITLE)
        self.setAcceptDrops(True)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        install_paste(self, self._on_paths, self._on_no_path)
        self._opened: Optional[TM.Opened] = None
        self._units: List[TM.Unit] = []              # 보일 칸(기준 LOT 의 단위 + 더한 단위)
        self._hidden: set = set()                    # Step 줄로 숨긴 단위 key
        self._base: Optional[TM.Unit] = None
        self._wafer: Optional[Path] = None
        self._start_photo: Optional[Path] = None
        self._session: Optional[TM.Session] = None
        self._open_names: dict = {}
        self._reread_names: dict = {}
        self._shown_names: dict = {}         # 웨이퍼 폴더 → 화면에 적을 이름(`_shown_name`)
        self._sess_cache: Dict[tuple, TM.Session] = {}   # (기준 key, 웨이퍼) → 준비한 세션(같은 LOT 동안)
        # 아래 줄 — 기준 단위의 웨이퍼를 차례로 이어 붙인 결함 (웨이퍼, 사진).  웨이퍼마다 사진 목록은 일꾼이 읽는다.
        self._strip: List[Tuple[Path, Path]] = []
        self._strip_row: Dict[Path, int] = {}
        self._wafer_photos: Dict[Path, List[Path]] = {}
        self._strip_gen = 0
        self._strip_bg: Optional[BgCall] = None
        self._strip_done = False                     # 기준 단위 웨이퍼들의 사진 목록이 다 왔나
        self._film_reset = False                     # 기준을 바꿨다 — 아래 줄을 지금 Defect 가 맨 앞에 오게
        self._film_moved = 0.0                       # 아래 줄을 마지막으로 옮긴 때(누르고 있는지 가른다)
        # 아래 줄 그림 — 칸 사진과 따로 읽는다(세대 · 일꾼 · 줄).  다시 그려도 그림은 이 사전에서 되쓴다.
        self._film_icons: Dict[Path, QIcon] = {}
        self._film_busy: set = set()                 # 일꾼이 맡은 사진(다시 걸지 않는다)
        self._film_q: List[Path] = []
        self._film_jobs: List[_ThumbJob] = []
        self._fgen = 0
        self._bgprep: Optional[_BgPrepare] = None    # 다른 웨이퍼 미리 준비(배지)
        self._bgprep_gen = 0
        self._pending: set = set()                   # 표를 기다리는 단위 key
        self._halted: set = set()                    # 멈춰서 표가 오지 않을 단위 key
        self._idx = 0
        self._result: Optional[TM.SearchResult] = None
        self._basket: List[Path] = []                # 담은 기준 사진(담은 순서) — 기준을 바꿔도 남는다
        self._basket_of: Dict[Path, tuple] = {}      # 담은 사진 → 담을 때의 (기준 key, 웨이퍼) — 세션 찾기
        self._choices: Dict[Tuple[Path, tuple], Path] = {}   # (기준 사진, 단위 key) → 고른 후보
        self._stopped = False
        self._gen = 0                                # 열기 · 준비 세대 — 늦게 온 옛 결과는 버린다
        self._add_gen = 0                            # 더하기 살피기 세대 — 앞 읽기를 끊지 않게 따로
        self._fill: Optional[_FillTables] = None     # [출력] 전에 빠진 Step 읽기
        self._fill_gen = 0
        # 손으로 정한 KLA↔Camtek 보정값 {두 단위 key: (dx, dy)} — 저장하지 않고 새 LOT 를 열면 비운다(사용자 결정).
        self._manual_offsets: Dict[frozenset, Tuple[float, float]] = {}
        self._cal: Optional[_CalPrep] = None
        self._cal_gen = 0
        self._cal_pair: Optional[tuple] = None       # 보정 중인 (기준 key, 단위 key)
        self._saved_photos: set = set()              # 엑셀에 들어간 담은 Defect
        self._cand_more: Dict[Tuple[Path, tuple], int] = {}   # (기준 사진, 단위 key) → [+N] 을 누른 수
        self._cards_of: Optional[Path] = None        # 지금 그려 둔 칸의 기준 사진(스크롤 유지용)
        self._merge = False                          # 준비 중인 것이 '더한 단위'(지금 세션에 합친다)
        self._later_add: List[Path] = []             # 여러 개를 넣었을 때 첫째를 연 뒤 비교에 더할 것
        self._bg: Optional[BgCall] = None
        self._prep: Optional[_Prepare] = None
        self._tile_w = TILE_W
        self._size_touched = False               # 막대를 움직이기 전에는 칸 폭을 창에 맞춘다
        self._tgen = 0
        self._thumb_jobs: List[_ThumbJob] = []
        self._images: "OrderedDict[tuple, QImage]" = OrderedDict()   # (경로, px) → QImage, 오래 안 본 것부터 버림
        self._setters: dict = {}                     # (경로, px) → [설정 함수]
        self._q_now: list = []                       # 지금 보이는 칸
        self._q_pre: list = []                       # 앞뒤 Defect 미리 읽기
        self._last_cols = 0
        self._exporter = None
        self._pending_excel: Optional[TX.Sheet] = None
        self._excel_after_prep = False                # [다 읽은 뒤 저장] — 준비가 끝나면 저장 창을 연다
        self._last_excel = None
        self._saved: Optional[Path] = None
        self._picker = FolderPicker(self, purpose="time_machine")
        self._picker.picked.connect(self._on_picked)
        self._xlsx_picker = SavePicker(self, purpose="time_machine_save")
        self._xlsx_picker.picked.connect(self._on_xlsx_picked)
        self._relayout_timer = QTimer(self)
        self._relayout_timer.setSingleShot(True)
        self._relayout_timer.setInterval(60)
        self._relayout_timer.timeout.connect(self._render_cards)
        self._table_timer = QTimer(self)             # 표가 몰려 와도 한 번만 다시 그린다
        self._table_timer.setSingleShot(True)
        self._table_timer.setInterval(30)
        self._table_timer.timeout.connect(self._redraw_after_tables)
        self._film_timer = QTimer(self)
        self._film_timer.setSingleShot(True)
        self._film_timer.setInterval(40)
        self._film_timer.timeout.connect(self._want_visible_film)
        self._build()
        for b in self.findChildren(QPushButton):
            b.setAutoDefault(False)
        self._empty_open = EmptyOpen(self, _KO.TM_PICK, self._on_pick, _KO.EMPTY_DROP_HINT, preview="time",
                                     open_recent=lambda f: self.route([f]))
        self._empty_open.set_empty(True)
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
        hl.setSpacing(6)
        self.pick_btn = _nf(NeonButton(_KO.TM_PICK, role="ghost"))
        self.pick_btn.setProperty("grade", "panel")
        self.pick_btn.setToolTip(_KO.TM_OPEN_TIP)
        self.pick_btn.clicked.connect(self._on_pick)
        bind_open_key(self, self._on_pick, self.pick_btn)
        hl.addWidget(self.pick_btn)
        hl.addSpacing(6)
        self.loaded_label = QLabel("", head)
        self.loaded_label.setProperty("role", "muted")
        hl.addWidget(self.loaded_label)
        self._sep1 = QLabel("›", head)
        self._sep1.setProperty("role", "muted")
        hl.addWidget(self._sep1)
        self.base_combo = QComboBox(head)
        self.base_combo.setProperty("role", "tmCrumb")
        self.base_combo.setToolTip(_KO.TM_BASE_TIP)
        self.base_combo.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToContents)
        self.base_combo.activated.connect(self._on_base_changed)
        hl.addWidget(self.base_combo)
        self._sep2 = QLabel("›", head)
        self._sep2.setProperty("role", "muted")
        hl.addWidget(self._sep2)
        # 웨이퍼는 고르지 않는다 — 아래 줄에 이어 붙어 있고 ← → 로 넘어간다(사용자 고름 2026-12-17 '1A').
        self.wafer_label = QLabel("", head)
        self.wafer_label.setProperty("role", "tmWafer")
        self.wafer_label.setToolTip(_KO.TM_WAFER_TIP)
        hl.addWidget(self.wafer_label)
        self.prep_label = QLabel("", head)
        self.prep_label.setProperty("role", "muted")
        hl.addWidget(self.prep_label)
        self.prep_cancel = _nf(QPushButton("✕", head))
        self.prep_cancel.setProperty("role", "ovView")
        self.prep_cancel.setToolTip(_KO.TM_PREP_CANCEL_TIP)
        self.prep_cancel.clicked.connect(self._cancel)
        self.prep_cancel.setVisible(False)
        hl.addWidget(self.prep_cancel)
        hl.addStretch(1)
        self.toast = QLabel("", head)                # 정보 알림 — 잠깐 떴다 사라진다(자리를 밀지 않는다)
        self.toast.setProperty("role", "muted")
        hl.addWidget(self.toast)
        self.basket_label = QLabel("", head)         # 크기 막대 왼쪽 — 담아도 막대 · 단추가 밀리지 않는다
        self.basket_label.setProperty("role", "tmBasket")
        hl.addWidget(self.basket_label)
        hl.addSpacing(12)                            # 잠깐 뜨는 알림 글이 크기 막대에 붙지 않게
        self.size_row = SizeRow(TILE_MIN, TILE_MAX, TILE_W, label=_KO.TM_SIZE_LABEL, slider_w=110, parent=head)
        self.size_row.valueChanged.connect(self._on_size)
        hl.addWidget(self.size_row)
        hl.addSpacing(6)
        self.saved_line = SavedLine(head)
        hl.addWidget(self.saved_line)
        self.excel_btn = _nf(NeonButton(_KO.TM_BTN_EXCEL, role="primary"))
        self.excel_btn.setProperty("grade", "panel")
        self.excel_btn.setToolTip(_KO.TM_BTN_EXCEL_TIP)
        self.excel_btn.clicked.connect(self.save_excel)
        hl.addWidget(self.excel_btn)
        root.addWidget(head)

        self.prep_bar = QProgressBar(self)           # 준비 진행 — 화면을 막지 않는 얇은 막대
        self.prep_bar.setProperty("role", "pageProgress")
        self.prep_bar.setTextVisible(False)
        self.prep_bar.setFixedHeight(2)
        keep = self.prep_bar.sizePolicy()
        keep.setRetainSizeWhenHidden(True)           # 2 px 자리를 늘 둔다 — 뜨고 질 때 아래 화면이 들썩이지 않게
        self.prep_bar.setSizePolicy(keep)
        self.prep_bar.setVisible(False)
        root.addWidget(self.prep_bar)

        self.notice = NoticeBar(self, on_undo=self._no_undo, ms=NOTICE_MS, margins=(16, 4, 8, 4),
                                frame_css=_INNER_BAR)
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
        self.cal_bar = QFrame(self)                  # KLA↔Camtek 자동 보정 실패 — 얇은 한 줄
        self.cal_bar.setProperty("role", "tmCal")
        cl = QHBoxLayout(self.cal_bar)
        cl.setContentsMargins(16, 2, 8, 2)
        cl.setSpacing(12)
        self.cal_label = QLabel(_KO.TM_CAL_BANNER, self.cal_bar)
        cl.addWidget(self.cal_label)
        self.cal_btn = _nf(NeonButton(_KO.TM_CAL_BTN, role="ghost", parent=self.cal_bar))
        self.cal_btn.setFixedHeight(26)              # 띠가 얇게 — 누를 곳 24px 이상은 지킨다
        self.cal_btn.clicked.connect(self._on_calibrate)
        cl.addWidget(self.cal_btn)
        cl.addStretch(1)
        self.cal_bar.setVisible(False)
        root.addWidget(self.cal_bar)

        self.stack = QStackedWidget(self)
        root.addWidget(self.stack, 1)
        main = QWidget(self.stack)
        ml = QVBoxLayout(main)
        ml.setContentsMargins(0, 0, 0, 0)
        ml.setSpacing(0)
        row = QHBoxLayout()
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(0)
        ml.addLayout(row, 1)
        # 왼쪽 Step 목록(사용자 고름 2026-12-17 '2A · 3A') — 위 [전체 · 1차 · 재리뷰], 아래 Step 체크 줄(공정 순서)
        self._side = QFrame(main)
        self._side.setProperty("role", "tmSide")
        self._side.setFixedWidth(SIDE_W)
        sl = QVBoxLayout(self._side)
        sl.setContentsMargins(8, 10, 8, 8)
        sl.setSpacing(6)
        side_title = QLabel(_KO.TM_SIDE_TITLE, self._side)
        side_title.setProperty("role", "muted")
        side_title.setContentsMargins(4, 0, 0, 0)
        sl.addWidget(side_title)
        self._seg_host = QWidget(self._side)
        seg = QHBoxLayout(self._seg_host)
        seg.setContentsMargins(0, 0, 0, 2)
        seg.setSpacing(4)
        self.seg_btns: Dict[str, QPushButton] = {}
        for mode, text, tip in ((SEG_ALL, _KO.TM_SEG_ALL, _KO.TM_SEG_ALL_TIP),
                                (SEG_FIRST, _KO.TM_SEG_FIRST, _KO.TM_SEG_FIRST_TIP),
                                (SEG_RE, _KO.TM_SEG_RE, _KO.TM_SEG_RE_TIP)):
            b = _nf(QPushButton(text, self._seg_host))
            b.setProperty("role", "segment")
            b.setCheckable(True)
            b.setToolTip(tip)
            b.setCursor(Qt.CursorShape.PointingHandCursor)
            b.clicked.connect(lambda _c=False, m=mode: self.set_seg(m))
            seg.addWidget(b, 1)
            self.seg_btns[mode] = b
        sl.addWidget(self._seg_host)
        rows_scroll = QScrollArea(self._side)
        rows_scroll.setWidgetResizable(True)
        rows_scroll.setFrameShape(QFrame.Shape.NoFrame)
        rows_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        rows_box = QWidget()
        self._steps = QVBoxLayout(rows_box)
        self._steps.setContentsMargins(0, 0, 0, 0)
        self._steps.setSpacing(1)
        self._steps.addStretch(1)
        rows_scroll.setWidget(rows_box)
        sl.addWidget(rows_scroll, 1)
        row.addWidget(self._side)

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
        row.addWidget(self.body, 1)

        self._foot = QFrame(main)
        self._foot.setProperty("role", "tmFoot")
        fl = QHBoxLayout(self._foot)
        fl.setContentsMargins(8, 0, 16, 0)
        fl.setSpacing(12)
        self.film = QListWidget(self._foot)
        self.film.setViewMode(QListView.ViewMode.IconMode)
        self.film.setFlow(QListView.Flow.LeftToRight)
        self.film.setWrapping(False)
        self.film.setMovement(QListView.Movement.Static)
        self.film.setIconSize(QSize(FILM_PX, FILM_PX))
        self.film.setFixedHeight(int(FILM_PX * 0.8) + 30)
        self.film.setSpacing(2)
        self.film.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        self.film.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.film.setProperty("role", "tmFilm")
        self.film.setItemDelegate(_FilmDelegate(self))
        self.film.currentRowChanged.connect(self._on_film_row)
        # ⚠ valueChanged(int) 를 QTimer.start 에 바로 이으면 스크롤 값이 '기다릴 ms' 로 들어간다 — 오른쪽으로
        # 갈수록 썸네일이 늦게 뜨던 원인(3560 px → 3.6 초).  인자 없는 슬롯을 거친다.
        self.film.horizontalScrollBar().valueChanged.connect(self._kick_film)
        self.film.viewport().installEventFilter(self)
        fl.addWidget(self.film, 1)
        ml.addWidget(self._foot)
        self.stack.addWidget(main)
        self._main = main

        keys = ((Qt.Key.Key_Left, self.prev_defect), (Qt.Key.Key_Right, self.next_defect),
                (Qt.Key.Key_Space, self.toggle_take))
        for key, fn in keys:
            # 창 단위 — 끼운 화면은 왼쪽 메뉴 버튼에 초점이 남아 있어 '이 화면 안 초점' 단위로는 안 울렸다.
            # 숨은 화면의 단축키는 울리지 않으므로(Qt 규칙) 다른 도구 화면의 ← → 와 겹치지 않는다.
            QShortcut(QKeySequence(key), self, fn)

    # ------------------------------------------------------------------ 알림
    def _say(self, text: str, *, kind: str = "info") -> None:
        """정보 알림은 머리줄에 잠깐 뜨는 글(자리를 밀지 않는다) — 경고만 알림 줄에 남긴다."""
        if not self._empty_open.isHidden():      # 빈 화면이 덮는 동안은 아래 알림이 안 보인다
            self._empty_open.flash(text, 4000)
            return
        if kind == "info":
            from .. import motion
            motion.flash_text(self.toast, text, hold_ms=TOAST_MS)
            return
        self.notice.show_notice(text, kind=kind)

    def _no_undo(self) -> None:
        """알림 줄의 [되돌리기] 는 이 창에서 쓰지 않는다(되돌릴 일이 없다 — 늘 숨어 있다)."""

    # ------------------------------------------------------------------ 열기 · 넣기(하나의 입구)
    def _on_pick(self) -> None:
        if self._overlay_taken():
            return
        start = str(self._opened.lot or self._opened.path) if self._opened is not None else start_for_scan_folder()
        self._picker.open(_KO.TM_PICK_TITLE, start)

    def _on_picked(self, p) -> None:
        if p:
            self.route([Path(p)])

    def route(self, paths_: List[Path]) -> None:
        """[열기] · 끌어 놓기 · 붙여 넣기의 단일 입구 — 넣은 것에 맞춰 연다 · 옮긴다 · 더한다 · 묻는다."""
        paths_ = [Path(p) for p in paths_ if p]
        if not paths_ or self._overlay_taken():      # 붙여 넣기 · Ctrl+O 도 읽는 중에는 안 받는다
            return
        if len(paths_) > 1:
            self._route_many(paths_)
            return
        p = paths_[0]
        if self._base is None or self._session is None:
            if self._basket_ok():                # 기준을 바꿔 읽는 중에도 담은 것이 남아 있다 — 다른 자재면 묻는다
                self.open_path(p)
            return
        if self._go_inside(p):
            return
        choice = sheets.choose(self, _KO.TM_ROUTE_TITLE, _KO.TM_ROUTE_FMT.format(name=p.name),
                               [("base", _KO.TM_ROUTE_BASE, "ghost"), ("add", _KO.TM_ROUTE_ADD, "primary"),
                                ("cancel", _KO.BTN_CANCEL, "ghost")], default="add")
        if choice == "add":
            self.add_folder(p)
        elif choice == "base" and self._basket_ok():
            self.open_path(p)

    def _route_many(self, paths_: List[Path]) -> None:
        if self._base is None or self._session is None:
            if not self._basket_ok():
                return
            self._later_add = paths_[1:]
            self.open_path(paths_[0])
            return
        choice = sheets.choose(self, _KO.TM_ROUTE_TITLE, _KO.TM_ROUTE_MANY_FMT.format(n=len(paths_)),
                               [("base", _KO.TM_ROUTE_MANY_BASE, "ghost"), ("add", _KO.TM_ROUTE_MANY_ADD, "primary"),
                                ("cancel", _KO.BTN_CANCEL, "ghost")], default="add")
        if choice == "add":
            self.add_folders(paths_)
        elif choice == "base" and self._basket_ok():
            self._later_add = paths_[1:]
            self.open_path(paths_[0])

    def _go_inside(self, p: Path) -> bool:
        """넣은 것이 지금 연 LOT · 단위 안이면 다시 열지 않고 그 자리로 간다 — 했으면 ``True``."""
        sess, base = self._session, self._base
        photo = p if p.suffix and not p.is_dir() else None
        if photo is not None and photo in sess.photos:                        # 보던 웨이퍼의 Defect
            self._show(sess.photos.index(photo))
            return True
        if _inside(p, self._wafer):
            if photo is not None:
                self._say(_KO.TM_NOT_DEFECT, kind="warn")
            return True
        for w in base.wafer_dirs:                                             # 기준 단위의 다른 웨이퍼
            if _inside(p, w):
                self._switch(base, w, photo)
                return True
        for u in self._units:                                                 # 다른 단위의 웨이퍼
            if u.key == base.key:
                continue
            for w in u.wafer_dirs:
                if not _inside(p, w):
                    continue
                if photo is not None and u.key in sess.tables:
                    hit = TM.find_base_for(sess, u.key, photo)
                    if hit is not None:
                        self._hidden.discard(u.key)
                        self._show(sess.photos.index(hit))
                        self._say(_KO.TM_JUMP_FMT.format(step=u.label))
                        return True
                    ask = sheets.choose(self, _KO.TM_ASK_BASE_TITLE, _KO.TM_ASK_BASE_FMT.format(step=u.label),
                                        [("yes", _KO.TM_ASK_BASE_YES, "primary"), ("no", _KO.BTN_CANCEL, "ghost")],
                                        default="yes")
                    if ask == "yes":
                        self._switch(u, w, photo)
                    return True
                self._switch(u, w, photo)
                return True
        for u in self._units:                                                 # 단위 폴더(Step · 구분)
            if u.wafer_dirs and _inside(p, u.step_dir):                      # 못 읽어 웨이퍼를 모르는 Step 은 기준이 못 된다
                if u.key != base.key:
                    w = self._same_wafer(u)
                    self._switch(u, w, None)
                return True
        lot = self._opened.lot if self._opened is not None else None
        if lot is not None and _inside(p, lot):
            if not self._reread(lot):
                self._say(_KO.TM_ALREADY_LOT)
            return True
        return False

    @staticmethod
    def _bad_table(tab) -> bool:
        return tab.base.unread or TM.W_FRAME in tab.base.warnings

    def _reread(self, lot: Path) -> bool:
        """같은 LOT 를 다시 골랐다 — '못 읽음' 이 된 Step 이 있으면 그것만 다시 읽는다(담은 Defect · 기준은 그대로).
        다 읽은 LOT 면 ``False``."""
        sessions = [s for s in (self._session, *self._sess_cache.values()) if s is not None]
        if not (any(u.unread for u in self._units) or any(s.unread for s in sessions)
                or any(self._bad_table(t) for s in sessions for t in s.tables.values())):
            return False
        self._stop_prep()
        self._add_gen += 1
        self._loading.show_overlay(_KO.TM_OPENING, cancelable=True, cancel_label=_KO.BTN_CANCEL)
        self._loading.set_progress(0, 0, _KO.TM_OPENING)
        clear_caches()                    # 못 읽은 답이 잠깐 기억돼 있다
        self._reread_lot = Path(lot)
        shown, names = [*self._shown_names], {}
        self._reread_names = names

        def work():
            units = TM.units_of_lot(lot)
            for w in shown:                          # 화면 스레드가 다시 읽지 않게
                self._shown_name(w, names)
            return units
        bg = BgCall(work, gen=self._add_gen)
        bg.done.connect(self._on_reread)
        self._bg = bg
        start_detached(bg, _LIVE)
        return True

    def _on_reread(self, gen: int, units, err: str) -> None:
        if gen != self._add_gen or self._base is None:
            return
        self._loading.hide_overlay()
        if err or units is None:
            self._say(_KO.TM_FAILED_FMT.format(detail=err or "—"), kind="warn")
            self._resume_prepare()
            return
        self._shown_names = dict(self._reread_names)
        here = self._here()
        old = {u.key: u for u in self._units}
        fresh = {u.key: u for u in units if u.wafer_dirs or u.unread}
        # 이번에 안 보이는 것은 그대로 둔다(더한 폴더 등) — '못 읽음' 자리만 새 답으로 바뀐다.
        again = lambda u: u.unread and self._reread_lot in (u.lot_dir, u.step_dir)     # noqa: E731 — 다른 LOT 것은 남긴다
        self._units = list(fresh.values()) + [u for k, u in old.items() if k not in fresh and not again(u)]
        base = fresh.get(self._base.key)
        grew = base is not None and base.wafer_dirs and base.wafer_dirs != self._base.wafer_dirs
        if grew:
            self._base = base
        for key, sess in list(self._sess_cache.items()):
            if sess.unread:
                del self._sess_cache[key]
                continue
            for k in [k for k, t in sess.tables.items()
                      if self._bad_table(t) or (k in fresh and k in old and fresh[k].wafer_dirs != old[k].wafer_dirs)]:
                del sess.tables[k]
        self._session = self._sess_cache.get((self._base.key, str(self._wafer)))
        self._start_photo = here                     # 보던 Defect 그대로
        if grew:
            self._new_strip()
        self._start_prepare()

    def _same_wafer(self, u: TM.Unit) -> Path:
        same = TM.pair_wafer_dirs(TM.wafer_ids(self._wafer), u.wafer_dirs) if self._wafer else []
        return same[0] if same else u.wafer_dirs[0]

    def _switch(self, unit: TM.Unit, wafer: Path, photo: Optional[Path]) -> None:
        """기준 · 웨이퍼를 바꾼다 — 더한 칸 · 숨김 · 담은 Defect 는 그대로(같은 자재 안이라 묻지 않는다).
        담은 Defect 는 담을 때의 기준 세션으로 엑셀에 들어간다(:meth:`_basket_rows`)."""
        if self._base is not None and unit.key == self._base.key:
            self._goto_wafer(wafer, photo)
            return
        self._base, self._wafer, self._start_photo = unit, wafer, photo
        self._hidden.discard(unit.key)
        self._excel_after_prep = False           # 기준이 바뀌었다 — 기다리던 저장은 옛 Defect 몫
        self._reset_defects(keep_basket=True)
        self._new_strip()
        self._start_prepare()

    def _goto_wafer(self, wafer: Path, photo: Optional[Path]) -> None:
        """같은 기준의 다른 웨이퍼로 — 읽어 둔 것은 다시 쓰고, 담은 Defect · 고른 후보는 그대로 둔다."""
        sess = self._session
        if wafer == self._wafer:
            if sess is None:                     # 그 웨이퍼를 읽는 중 — 다 읽으면 이 Defect 로 간다
                if photo is not None:
                    self._start_photo = photo
                    self._select_film(photo)
            elif photo is not None and photo in sess.photos:
                self._show(sess.photos.index(photo))
            return
        self._wafer, self._start_photo = wafer, photo
        self._select_film(photo)
        self._start_prepare()

    def _basket_ok(self) -> bool:
        """다른 자재를 열어 담은 Defect 를 비우기 전에 묻는다 — 계속하면 ``True``.  [먼저 출력] 은 멈추고 저장을 연다."""
        if not self._basket:
            return True
        choice = sheets.choose(self, _KO.TM_BASKET_ASK_TITLE, _KO.TM_BASKET_ASK_FMT.format(n=len(self._basket)),
                               [("drop", _KO.TM_BASKET_DROP, "ghost"), ("save", _KO.TM_BASKET_SAVE, "primary"),
                                ("cancel", _KO.BTN_CANCEL, "ghost")], default="save")
        if choice == "save":
            self.save_excel()
        return choice == "drop"

    def open_path(self, path) -> None:
        """사진 · 폴더 하나를 새로 연다(어디를 넣어도 LOT 로 맞춘다) — 폴더 살피기는 일꾼 스레드."""
        self._gen += 1
        self._add_gen += 1
        self._stop_fill()
        self._stop_cal()
        self._stop_prep()
        self._loading.show_overlay(_KO.TM_OPENING, cancelable=True, cancel_label=_KO.BTN_CANCEL)
        self._loading.set_progress(0, 0, _KO.TM_OPENING)
        p = Path(path)
        if not CONFIG.is_image(p.name):
            remember_folder(p)

        names: dict = {}
        self._open_names = names

        def work():
            op = TM.open_path(p)
            if op is not None and op.wafer is not None:
                self._shown_name(op.wafer, names)
            return op
        bg = BgCall(work, gen=self._gen)
        bg.done.connect(self._on_opened)
        self._bg = bg
        start_detached(bg, _LIVE)

    def _on_opened(self, gen: int, result, err: str) -> None:
        if gen != self._gen:
            return
        op = result
        if err or op is None or op.kind in ("above", "none") or op.base is None or op.wafer is None:
            self._loading.hide_overlay()
            self._later_add = []
            self._resume_prepare()
            if err or op is None:
                self._say(_KO.TM_FAILED_FMT.format(detail=err or "—"), kind="warn")
            elif op.kind == "above":
                self._ask_lot_folder(op)
            else:
                self._say(_KO.TM_NOTHING, kind="warn")
            return
        # 첫 그림은 여는 일꾼이 읽은 이름으로(비운 뒤 화면 스레드가 다시 읽지 않게) — 기준 웨이퍼를 읽고 나면 새 값으로 바꾼다.
        self._shown_names = dict(self._open_names)
        clear_caches()                    # 새 LOT — 폴더 단위 캐시를 비운다(좌표 규칙: 검증을 새로 시작할 때)
        self._sess_cache.clear()
        self._manual_offsets.clear()
        self._opened = op
        self._units = list(op.units)
        self._hidden = set()
        self._base, self._wafer, self._start_photo = op.base, op.wafer, op.photo
        self._excel_after_prep = False
        self._reset_defects()
        self._new_strip()
        if op.corrected and op.lot is not None:
            self._say(_KO.TM_NOTICE_CORRECTED_FMT.format(lot=op.lot.name))
        self._start_prepare(overlay=True)

    def _ask_lot_folder(self, op: TM.Opened) -> None:
        """LOT 가 여럿인 폴더(디바이스 · 고객) — 고르지 않고 LOT 폴더를 골라 달라고 한다."""
        if sheets.choose(self, _KO.TM_ABOVE_TITLE, _KO.TM_ABOVE_FMT.format(name=op.path.name, n=len(op.lots)),
                         [("pick", _KO.TM_ABOVE_PICK, "primary"), ("close", _KO.MSG_BTN_CLOSE, "ghost")],
                         default="pick") == "pick":
            self._on_pick()

    def _resume_prepare(self) -> None:
        """새로 연 것이 없다 — 열기가 세워 둔 앞 읽기를 이어 간다."""
        if self._base is None:
            return
        if self._session is None:
            if not self._stopped:
                self._start_prepare()
            return
        more = [u for u in self._units if u.key in self._pending]
        if more:
            self._start_prepare(merge=more)
        else:
            self._start_bgprep()

    # ------------------------------------------------------------------ 준비
    def _reset_defects(self, keep_basket: bool = False) -> None:
        """보던 Defect 를 비운다.  ``keep_basket`` 이면 담은 Defect · 고른 후보는 둔다(같은 자재 안 기준 바꾸기)."""
        self._session, self._result = None, None
        self._idx = 0
        if not keep_basket:
            self._basket, self._basket_of, self._choices = [], {}, {}
            self._saved_photos, self._cand_more = set(), {}

    def _start_prepare(self, merge: Optional[List[TM.Unit]] = None, overlay: bool = False) -> None:
        if self._base is None or self._wafer is None:
            return
        self._gen += 1
        self._stop_prep()
        self._stopped = False
        self._merge = bool(merge)
        if merge:
            carry = [u for u in self._units if u.key in self._pending and u not in merge]
            units = list(merge) + carry          # 멈춘 앞 준비가 못 다 읽은 칸도 이어 읽는다
        else:
            self._halted = set()
            cached = self._sess_cache.get((self._base.key, str(self._wafer)))
            if cached is not None:                   # 이 기준 · 웨이퍼는 이미 읽었다 — 다시 쓰고, 없는 칸만 더 읽는다
                if not self._overlay_taken():
                    self._loading.hide_overlay()
                self._pending = set()                # 앞 웨이퍼를 읽던 표시는 버린다
                self._use_session(cached)
                missing = [u for u in self._units if u.key != self._base.key and u.key not in cached.tables]
                if missing:
                    self._start_prepare(merge=missing)
                else:
                    self._start_bgprep()
                return
            units = list(self._units)
            self._session, self._result = None, None
        self._pending = {u.key for u in units if u.key != self._base.key}
        self._halted -= self._pending
        if overlay:
            self._loading.show_overlay(_KO.TM_LOADING, cancelable=True, cancel_label=_KO.BTN_CANCEL)
            self._loading.set_progress(0, 0, _KO.TM_LOADING)
        elif not self._overlay_taken():
            self._loading.hide_overlay()
        self._set_prep(0, 0)
        th = _Prepare(self._gen, self._base, self._wafer, units, self._manual_offsets)
        th.signals.progress.connect(self._on_progress)
        th.signals.started.connect(self._on_started)
        th.signals.table.connect(self._on_table)
        th.signals.done.connect(self._on_prepared)
        th.signals.failed.connect(self._on_failed)
        self._prep = th
        start_detached(th, _LIVE)
        if not merge:
            self._render()

    def _stop_prep(self) -> None:
        self._stop_bgprep()
        if self._prep is not None and self._prep.isRunning():
            self._prep.requestInterruption()
        self._prep = None
        self._set_prep(None, None)

    def _stop_bgprep(self) -> None:
        self._bgprep_gen += 1
        if self._bgprep is not None:
            self._bgprep.requestInterruption()
        self._bgprep = None

    def _start_bgprep(self) -> None:
        """지금 웨이퍼 준비가 끝났다 — 아직 안 읽은 다른 웨이퍼를 보이는 것부터 미리 준비한다."""
        self._stop_bgprep()
        base = self._base
        if base is None or self._prep is not None or len(self._wafer_order()) < 2:
            return
        jobs = []
        for w in self._wafer_order():
            if w == self._wafer:
                continue
            have = self._sess_cache.get((base.key, str(w)))
            units = [u for u in self._units if u.key not in self._halted          # 사용자가 멈춘 칸은 뺀다
                     and (have is None or (u.key != base.key and u.key not in have.tables))]
            if units:
                jobs.append((w, units))
        if not jobs:
            return
        seen = self._film_wafers_in_view()
        jobs.sort(key=lambda j: j[0] not in seen)        # 보이는 웨이퍼 먼저(그 안에서는 원래 순서)
        job = _BgPrepare(self._bgprep_gen, base, jobs, self._manual_offsets)
        job.ready.connect(self._on_bgprep)
        self._bgprep = job
        start_detached(job, _LIVE)

    def _on_bgprep(self, gen: int, sess: TM.Session) -> None:
        if gen != self._bgprep_gen or self._base is None or sess.base_unit.key != self._base.key:
            return
        key = (sess.base_unit.key, str(sess.base_wafer))
        have = self._sess_cache.get(key)
        if have is not None:                             # 빠진 표만 합친다
            for k, tab in sess.tables.items():
                have.tables.setdefault(k, tab)
            sess = have
        sess.units = list(self._units)
        self._sess_cache[key] = sess
        self.film.viewport().update()

    def _film_wafers_in_view(self) -> set:
        vp = self.film.viewport().rect()
        out = set()
        for row in range(min(self.film.count(), len(self._strip))):
            if self.film.visualItemRect(self.film.item(row)).intersects(vp):
                out.add(self._strip[row][0])
        return out

    def _set_prep(self, done: Optional[int], total: Optional[int]) -> None:
        """머리줄 아래 얇은 막대 — ``total > 0`` 이면 결정형, ``total <= 0`` 이면 busy(움직이는 표시), ``None`` 이면 감춘다."""
        if done is None:
            self.prep_bar.setVisible(False)
            self.prep_label.setText("")
            self.prep_cancel.setVisible(False)
            return
        if total and total > 0:
            self.prep_bar.setRange(0, total)
            self.prep_bar.setValue(min(done, total))
            self.prep_label.setText(_KO.TM_PREP_FMT.format(k=done, n=total))
        else:
            self.prep_bar.setRange(0, 0)
            self.prep_label.setText(_KO.TM_TILE_PENDING)
        self.prep_bar.setVisible(True)
        self.prep_cancel.setVisible(True)

    def _cancel(self) -> None:
        """[취소] · ✕ · Esc — 살피기 · 찾기를 멈추고, 무엇이 멈췄는지 화면에 남긴다."""
        if self._exporter is not None and self._exporter.isRunning():
            stop_export(self._exporter)
            self._loading.hide_overlay()
            return
        if self._fill is not None:                       # 출력 전 읽기 — 멈추면 저장도 하지 않는다
            self._stop_fill()
            self._loading.hide_overlay()
            self._say(_KO.TM_STOPPED)
            self._start_bgprep()
            return
        if self._cal is not None:                        # 보정 자료 읽기만 멈춘다(읽던 Step 은 계속)
            self._stop_cal()
            self._loading.hide_overlay()
            self._say(_KO.TM_STOPPED)
            self._start_bgprep()
            return
        # 열기가 살피느라 앞 읽기를 세워 둔 중이어도 '읽던 것' 이다.
        preparing = (self._prep is not None or bool(self._pending)
                     or (self._base is not None and self._session is None))
        self._excel_after_prep = False
        self._gen += 1
        self._add_gen += 1
        self._stop_prep()
        self._loading.hide_overlay()
        self._later_add = []
        if preparing and self._session is not None:      # 받은 칸은 그대로 — 못 받은 칸만 멈춤
            self._halted |= self._pending
            self._pending = set()
            self._merge = False
            self._say(_KO.TM_STOPPED)
            self._render()
            return
        if preparing:
            self._stopped = True
            self._pending = set()
            self._session, self._result = None, None
            self._render()
        self._say(_KO.TM_STOPPED)
        if not preparing:                                # 더하기 살피기만 멈췄다 — 미리 읽기는 다시 켠다
            self._start_bgprep()

    def _on_progress(self, done: int, total: int, msg: str) -> None:
        if self._prep is None or self.sender() is not self._prep.signals:
            return                                   # 멈춘 옛 준비가 늦게 보낸 진행

        if self._loading.isVisible() and not self._overlay_taken():
            text = _KO.TM_LOADING_STEP_FMT.format(name=msg) if msg and msg != _KO.TM_LOADING else _KO.TM_LOADING
            self._loading.set_progress(done, total, text)
        self._set_prep(done, total)

    def _on_failed(self, gen: int, detail: str) -> None:
        if gen != self._gen:
            return
        self._prep = None
        self._excel_after_prep = False
        self._pending = set()
        self._set_prep(None, None)
        if not self._overlay_taken():
            self._loading.hide_overlay()
        self._say(_KO.TM_FAILED_FMT.format(detail=detail), kind="warn")
        self._render()

    def _on_started(self, gen: int, sess: TM.Session) -> None:
        """기준 웨이퍼를 읽었다 — 다른 Step 표를 기다리지 않고 기준 사진부터 보인다."""
        if gen != self._gen or self._merge:
            return
        if not self._overlay_taken():
            self._loading.hide_overlay()
        self._shown_names.pop(sess.base_wafer, None)          # 일꾼이 방금 새로 읽었다(`TM.prepare`)
        # 일꾼이 계속 채우는 표와 섞이지 않게 화면 몫은 따로 둔다(표는 시그널로 하나씩 받는다).
        self._use_session(dataclasses.replace(sess, units=list(sess.units), tables={}))
        self._sess_cache[(sess.base_unit.key, str(sess.base_wafer))] = self._session

    def _use_session(self, sess: TM.Session) -> None:
        sess.units = list(self._units)
        self._session = sess
        self._stopped = False
        photos = sess.photos
        self._idx = photos.index(self._start_photo) if self._start_photo in photos else 0
        self._start_photo = None
        if sess.n_skipped:
            self._say(_KO.TM_NOTICE_SKIPPED_FMT.format(n=sess.n_skipped))
        if self._wafer_photos.get(sess.base_wafer) != photos or not self._strip:
            self._wafer_photos[sess.base_wafer] = list(photos)
            self._rebuild_strip()
        self._show(self._idx)

    def _on_table(self, gen: int, key, tab) -> None:
        if gen != self._gen or self._session is None:
            return
        self._session.tables[key] = tab
        self._pending.discard(key)
        u = next((x for x in self._units if x.key == key), None)
        if u is None:                             # 칸 목록에 없는 표 — 끼우지 않는다
            return
        if key not in {x.key for x in self._session.units}:
            self._session.units.append(u)
        self._table_timer.start()

    def _redraw_after_tables(self) -> None:
        if self._session is None:
            return
        self._show(self._idx)
        self.film.viewport().update()

    def _on_prepared(self, gen: int) -> None:
        if gen != self._gen:
            return
        self._prep = None
        self._merge = False
        self._pending = set()
        self._set_prep(None, None)
        if not self._overlay_taken():
            self._loading.hide_overlay()
        self._table_timer.stop()
        self._redraw_after_tables()
        if not self._later_add:
            self._start_bgprep()
        if self._excel_after_prep:
            self._excel_after_prep = False
            self.save_excel()
        if self._later_add:
            more, self._later_add = self._later_add, []
            self.add_folders(more)

    # ------------------------------------------------------------------ 기준 · 웨이퍼 · Step 줄
    def _base_units(self) -> List[TM.Unit]:
        return [u for u in self._units if u.wafer_dirs]

    def _on_base_changed(self, i: int) -> None:
        if self._overlay_taken():
            self._render_head()                      # 콤보를 지금 기준으로 되돌린다
            return
        units = self._base_units()
        if not 0 <= i < len(units) or self._base is None or units[i].key == self._base.key:
            return
        self._switch(units[i], self._same_wafer(units[i]), None)

    def toggle_unit(self, key) -> None:
        """Step 줄 점 — 칸을 숨기거나 다시 보인다(다시 찾지 않는다)."""
        if key in self._hidden:
            self._hidden.discard(key)
        else:
            self._hidden.add(key)
        self._render()
        self.film.viewport().update()

    def add_folder(self, folder: Path) -> None:
        """찾을 폴더를 비교에 더한다(다른 LOT · 디바이스 · Scanresult · KLA) — 새 칸만 준비해 합친다."""
        self.add_folders([folder])

    def add_folders(self, folders: List[Path]) -> None:
        if self._base is None:
            if folders:
                self._later_add = list(folders[1:])
                self.open_path(folders[0])
            return
        self._add_gen += 1
        gen = self._add_gen
        have = list(self._units)
        dirs = [Path(f) if Path(f).is_dir() or not Path(f).suffix else Path(f).parent for f in folders]
        self._loading.show_overlay(_KO.TM_OPENING, cancelable=True, cancel_label=_KO.BTN_CANCEL)
        self._loading.set_progress(0, 0, _KO.TM_OPENING)

        def work():
            got: List[TM.Unit] = []
            for d in dirs:
                more, _skipped = TM.extra_units(d, have + got)
                got += more
            return got, 0
        bg = BgCall(work, gen=gen)
        bg.done.connect(self._on_extra)
        self._bg = bg
        start_detached(bg, _LIVE)

    def _on_extra(self, gen: int, result, err: str) -> None:
        if gen != self._add_gen:
            return
        self._loading.hide_overlay()
        if err or result is None:
            self._say(_KO.TM_FAILED_FMT.format(detail=err or "—"), kind="warn")
            return
        more, _skipped = result
        if not more:
            self._say(_KO.TM_NOTICE_ADDED_NONE, kind="warn")
            return
        self._units += more
        self._say(_KO.TM_NOTICE_ADDED_FMT.format(n=len(more)))
        if self._session is None:
            self._start_prepare()
        else:
            self._start_prepare(merge=more)
            self._render()

    # ------------------------------------------------------------------ 결함 옮기기 · 담기
    def photos(self) -> List[Path]:
        return list(self._session.photos) if self._session is not None else []

    def tol(self) -> float:
        return self._session.tol if self._session is not None else 0.0

    def tile_w(self) -> int:
        return self._tile_w

    def _here(self) -> Optional[Path]:
        """지금 Defect — 웨이퍼를 읽는 중이면 다 읽은 뒤 보일 Defect."""
        sess = self._session
        if sess is not None:
            return sess.photos[self._idx] if sess.photos else None
        return self._start_photo

    def prev_defect(self) -> None:
        row = self._strip_row.get(self._here(), -1)
        if row > 0:
            self._go_row(row - 1)

    def next_defect(self) -> None:
        here = self._here()
        row = self._strip_row.get(here, -1) if here is not None else -1
        if here is None and self._session is not None:      # Defect 없는 웨이퍼 — 다음 웨이퍼 첫 Defect 로
            row = self._wafer_end_row(self._session.base_wafer)
        if row + 1 < len(self._strip):
            self._go_row(row + 1)

    def _wafer_end_row(self, wafer: Path) -> int:
        """``wafer`` 보다 앞 웨이퍼들의 마지막 줄(없으면 -1) — 빈 웨이퍼에서 앞으로 넘어갈 때."""
        order = self._wafer_order()
        before = order[:order.index(wafer)] if wafer in order else []
        return sum(len(self._wafer_photos.get(w, ())) for w in before) - 1

    def _go_row(self, row: int) -> None:
        """아래 줄 ``row`` 의 Defect 로 — 다른 웨이퍼면 그 웨이퍼로 넘어간다(담은 Defect 는 그대로)."""
        if not 0 <= row < len(self._strip) or self._overlay_taken():     # 덮개 뒤에서 옮기면 덮개가 사라진다
            return
        wafer, photo = self._strip[row]
        sess = self._session
        if sess is not None and wafer == sess.base_wafer and photo in sess.photos:
            self._show(sess.photos.index(photo))
        else:
            self._goto_wafer(wafer, photo)

    def _on_film_row(self, row: int) -> None:
        if self._overlay_taken():
            self._select_film(self._here())          # 목록이 스스로 옮긴 선택을 되돌린다
            return
        if row >= 0 and row != self._strip_row.get(self._here(), -1):
            self._go_row(row)

    def _show(self, i: int) -> None:
        sess = self._session
        if sess is None or not sess.photos:
            self._result = None
            self._render()
            return
        self._idx = max(0, min(i, len(sess.photos) - 1))
        self._result = TM.locate(sess, sess.photos[self._idx])
        held = time.monotonic() - self._film_moved < motion.DUR_BASE / 1000      # 방향키를 누르고 있다
        self._select_film(sess.photos[self._idx])
        if held or self._loading.is_drawn():
            self._render()
        else:           # 다음 · 이전 Defect 의 사진 칸이 툭 갈리지 않게 — Defect 정보 · GL 과 같은 길
            motion.swap_over(self.cards_scroll, self._render, duration=motion.DUR_SWIPE_IN)

    def is_taken(self) -> bool:
        return self._result is not None and self._result.target in self._basket

    def toggle_take(self) -> None:
        """기준 사진의 ☆ · Space — 이 Defect 를 엑셀에 넣을 것으로 담거나 뺀다."""
        if self._result is None or self._overlay_taken():
            return
        p = self._result.target
        self._saved_photos.discard(p)                    # 빼거나 다시 담으면 다시 미저장
        if p in self._basket:
            self._basket.remove(p)
            self._basket_of.pop(p, None)
        else:
            self._basket.append(p)
            sess = self._session
            if sess is not None:
                self._basket_of[p] = (sess.base_unit.key, str(sess.base_wafer))
        self._render_head()
        for t in self.cards_scroll.widget().findChildren(_Tile) if self.cards_scroll.widget() else ():
            t.sync_star()
        self.film.viewport().update()

    def choice_of(self, res: TM.StepResult) -> Optional[Path]:
        if self._result is None or res.unit is None:
            return None
        return self._choices.get((self._result.target, res.unit.key))

    def unsaved_basket(self) -> int:
        """담았지만 아직 엑셀로 저장하지 않은 Defect 수 — 앱을 닫기 전에 묻는다."""
        return sum(1 for p in self._basket if p not in self._saved_photos)

    def more_of(self, res: TM.StepResult) -> int:
        return self._cand_more.get((self._result.target, res.unit.key), 0) if self._result and res.unit else 0

    def show_more(self, res: TM.StepResult, fold: bool) -> None:
        """작은 후보의 [+N] · [접기]."""
        if self._result is None or res.unit is None:
            return
        self._cand_more[(self._result.target, res.unit.key)] = 0 if fold else self.more_of(res) + 1
        self._render_cards()

    def choose(self, res: TM.StepResult, path: Path) -> None:
        """칸의 작은 후보를 눌러 고른다 — 엑셀에 그 사진이 들어간다."""
        if self._result is None or res.unit is None:
            return
        self._choices[(self._result.target, res.unit.key)] = path
        self._render_cards()

    def visible_steps(self) -> List[TM.StepResult]:
        if self._result is None:
            return []
        return [s for s in self._result.steps if s.is_target or s.unit is None or s.unit.key not in self._hidden]

    def tile_steps(self) -> List[TM.StepResult]:
        """사진 칸으로 보일 Step — 기준과 짝(후보)이 있는 Step 만(짝 없는 Step 은 Step 줄의 흰 점)."""
        return [s for s in self.visible_steps() if s.is_target or s.candidates]

    # ------------------------------------------------------------------ 칸 글
    def _mixed_tools(self) -> bool:
        tools = {s.tool for s in self.tile_steps() if s.tool}
        return len(tools) > 1 or any("/" in t for t in tools)

    def tile_status(self, res: TM.StepResult, cand: Optional[TM.Candidate], state: str) -> str:
        """칸 아래 짧은 상태 — 장비는 섞일 때만, 웨이퍼 이름은 기준과 다를 때만 붙인다."""
        if state == "base":
            text = ("" if not cand else _KO.TM_TILE_BASE_NUM_FMT.format(num=_num_text(cand)) if cand.number_warn
                    else _KO.TM_TILE_BASE_FMT.format(c=cand.screen_col, r=cand.screen_row))
        elif state == "picked":
            text = _KO.TM_TILE_PICKED_FMT.format(d=cand.dist)
        elif state == "match":
            n = len(res.candidates)
            text = (_KO.TM_TILE_MATCH_N_FMT if n > 1 else _KO.TM_TILE_MATCH_FMT).format(d=cand.dist, n=n)
        elif state == "cands":
            text = _KO.TM_TILE_CANDS_FMT.format(n=len(res.candidates), d=cand.dist)
        else:
            text = ""
        bits = [text] if text else []
        if self._mixed_tools() and res.tool:
            bits.append(res.tool)
        if not res.is_target and self._session is not None:
            base_name = self.plain_name(self._session.base_wafer)
            names = map(_no_slot, res.wafer_names) if res.wafer_names else map(self.plain_name, res.wafer_dirs)
            other = [n for n in names if n != base_name]
            if other:
                bits.append(", ".join(other))
        return " · ".join(bits)

    def _shown_name(self, wafer: Path, names: Optional[dict] = None) -> str:
        """화면에 적을 ``WaferID(#N)`` — 한 번 읽으면 들고 있는다(다른 화면이 기억을 비워도 다시 그릴 때 서버를 읽지 않게)."""
        names = self._shown_names if names is None else names
        name = names.get(wafer)
        if name is None:
            before = read_failures()
            name = TM.wafer_shown(wafer)
            if read_failures() == before:           # 끊긴 순간에 읽은 이름은 들고 있지 않는다 — 다시 그릴 때 되살아나게
                names[wafer] = name
        return name

    def plain_name(self, wafer: Path) -> str:
        """슬롯 번호를 뗀 이름 — 칸이 좁은 곳 · 엑셀 · 같은 웨이퍼인지 견줄 때."""
        return _no_slot(self._shown_name(wafer))

    def tile_details(self, res: TM.StepResult) -> List[str]:
        """칸 툴팁에만 넣는 자세한 정보 — 장비 · 웨이퍼 · 보정."""
        out = []
        if res.tool:
            out.append(res.tool)
        if res.wafer_dirs:
            out.append(", ".join(res.wafer_names or map(self._shown_name, res.wafer_dirs)))
        if res.offset_applied:
            out.append(_KO.TM_OFFSET_FMT.format(dx=res.offset[0], dy=res.offset[1]))
        return out

    # ------------------------------------------------------------------ 그리기
    def _render(self) -> None:
        has = self._base is not None
        self._empty_open.set_empty(not has)
        if has:
            self.stack.setCurrentWidget(self._main)
        self._render_head()
        self._render_steps()
        self._render_alert()
        self._render_cal_bar()
        self.body.setCurrentIndex(1 if self._stopped else 0)
        # 아래 줄은 다른 웨이퍼를 읽는 동안에도 남긴다(웨이퍼를 이어 붙인 줄 — 사용자 고름 '1A')
        self._foot.setVisible(not self._stopped and bool(self._strip))
        self.film.setVisible(self.film.count() > 1)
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
        self.excel_btn.setEnabled(self._session is not None or bool(self._basket))
        has = self._base is not None and self._wafer is not None
        for w in (self._sep1, self.base_combo, self._sep2, self.wafer_label):
            w.setVisible(has)
        self.basket_label.setText(_KO.TM_BASKET_TOP_FMT.format(n=len(self._basket)) if self._basket else "")
        self.basket_label.setVisible(bool(self._basket))
        if not has:
            self.loaded_label.setText("")
            return
        top = self._lot_name(self._base)
        self.loaded_label.setText(top)
        self.loaded_label.setVisible(bool(top))
        self._sep1.setVisible(bool(top))
        units = self._base_units()
        self.base_combo.blockSignals(True)
        self.base_combo.clear()
        for u in units:
            self.base_combo.addItem(u.label)
        k = next((n for n, u in enumerate(units) if u.key == self._base.key), -1)
        self.base_combo.setCurrentIndex(k)
        self.base_combo.blockSignals(False)
        order = self._wafer_order()
        name = self._shown_name(self._wafer)
        self.wafer_label.setText(_KO.TM_WAFER_POS_FMT.format(name=name, k=order.index(self._wafer) + 1, n=len(order))
                                 if len(order) > 1 else name)

    def step_state(self, u: TM.Unit) -> Tuple[str, str, str]:
        """Step 줄 하나의 ``(상태, 툴팁, 오른쪽 글)`` — 오른쪽 글은 '기준' · '재', 못 본 Step 은 그 까닭."""
        if self._base is not None and u.key == self._base.key:
            return ST_BASE, _KO.TM_TL_TIP_BASE, _KO.TM_CHIP_BASE
        re_ = _KO.TM_CHIP_RE if TM.is_rereview_unit(u) else ""
        if u.key in self._pending:
            return ST_PENDING, _KO.TM_TILE_PENDING, re_
        if u.key in self._halted:
            return ST_MISS, _KO.TM_STOPPED, _KO.TM_MISS_HALT
        res = next((s for s in (self._result.steps if self._result else []) if s.unit and s.unit.key == u.key), None)
        if res is None:
            return ST_NONE, _KO.TM_NO_PAIR, re_
        if res.candidates:
            cand, state = pick_of(res, self.choice_of(res), self.tol())
            return ST_OK, self.tile_status(res, cand, state), re_
        tip, miss = "\n".join([none_reason(res), *_warn_notes(res)]), miss_text(res)
        return (ST_MISS, tip, miss) if miss else (ST_NONE, tip, re_)

    def _render_steps(self) -> None:
        """왼쪽 Step 목록 — 공정 순서대로 체크 줄, 위 [전체 · 1차 · 재리뷰] 는 지금 숨김에 맞춰 눌림을 보인다."""
        while self._steps.count() > 1:               # 맨 끝 늘림은 남긴다
            w = self._steps.takeAt(0).widget()
            if w is not None:
                w.hide()
                w.deleteLater()
        units = list(self._units) if self._session is not None or self._base is not None else []
        self._side.setVisible(len(units) > 1)
        for i, u in enumerate(units):
            state, tip, chip = self.step_state(u)
            hidden = u.key in self._hidden
            if state != ST_BASE:
                act = _KO.TM_TL_SHOW if hidden else _KO.TM_TL_HIDE
                tip = f"{u.label}\n{tip}\n{act}"
            else:
                tip = f"{u.label}\n{tip}"
            r = _StepRow(u.key, u.label, state, hidden, chip, tip)
            r.toggled.connect(self.toggle_unit)
            self._steps.insertWidget(i, r)
        first, re_ = self._seg_groups()
        self._seg_host.setVisible(bool(first) and bool(re_))
        mode = self.seg_mode()
        for m, b in self.seg_btns.items():
            b.setChecked(m == mode)

    def _seg_groups(self) -> Tuple[set, set]:
        """기준 아닌 칸을 ``(1차 key, 재리뷰 key)`` 로 나눈다."""
        base = self._base.key if self._base is not None else None
        first, re_ = set(), set()
        for u in self._units:
            if u.key != base:
                (re_ if TM.is_rereview_unit(u) else first).add(u.key)
        return first, re_

    def seg_mode(self) -> Optional[str]:
        """지금 숨김이 [전체 · 1차 · 재리뷰] 중 하나와 같으면 그 이름 — 손으로 섞어 숨겼으면 ``None``."""
        first, re_ = self._seg_groups()
        hidden = self._hidden & (first | re_)
        if not hidden:
            return SEG_ALL
        if first and re_ and hidden == re_:
            return SEG_FIRST
        if first and re_ and hidden == first:
            return SEG_RE
        return None

    def set_seg(self, mode: str) -> None:
        """[전체] 모두 보이기 · [1차] 재리뷰 칸 숨기기 · [재리뷰] 1차 칸 숨기기(기준은 늘 보인다)."""
        first, re_ = self._seg_groups()
        self._hidden = {SEG_ALL: set(), SEG_FIRST: set(re_), SEG_RE: set(first)}[mode]
        self._render()
        self.film.viewport().update()

    def _render_alert(self) -> None:
        text = ""
        if self._session is not None and not self._session.photos:
            text = _KO.TM_NO_DEFECT
        elif self._result is not None and self._result.steps and self._result.steps[0].is_target:
            t = next(s for s in self._result.steps if s.is_target)
            if TM.W_KLA_INFO_EMPTY in t.warnings and t.info_file is not None:
                text = _KO.TM_WARN_KLA_EMPTY_FMT.format(name=t.info_file.name)
            elif TM.W_TARGET_NO_COORD in t.warnings:
                text = _KO.TM_WARN_TARGET_NO_COORD
        self.alert_label.setText(text)
        motion.reveal(self.alert, bool(text))

    # ------------------------------------------------------------------ 좌표 수동 보정
    def _cal_failed(self) -> List[TM.Unit]:
        """보이는 Step 중 KLA↔Camtek 어긋남을 못 구한 것."""
        sess = self._session
        if sess is None:
            return []
        out = []
        for u in self._units:
            tab = sess.tables.get(u.key)
            if (tab is not None and u.key != sess.base_unit.key and u.key not in self._hidden
                    and TM.W_NO_OFFSET in tab.base.warnings):
                out.append(u)
        return out

    def _render_cal_bar(self) -> None:
        failed = self._cal_failed()
        self.cal_bar.setToolTip("\n".join(u.label for u in failed))
        motion.reveal(self.cal_bar, bool(failed))

    def _on_calibrate(self) -> None:
        failed = self._cal_failed()
        if not failed:
            return
        unit = failed[0]
        if len(failed) > 1:
            menu = menus.make(self)
            acts = {menu.addAction(u.label): u for u in failed}
            act = menu.exec(self.cal_btn.mapToGlobal(self.cal_btn.rect().bottomLeft()))
            menu.deleteLater()
            if act is None:
                return
            unit = acts[act]
        sess = self._session
        if sess is None:
            return
        self._stop_cal()
        self._stop_bgprep()
        self._loading.show_overlay(_KO.COORD_CAL_LOADING, cancelable=True, cancel_label=_KO.BTN_CANCEL)
        self._loading.set_progress(0, 0, _KO.COORD_CAL_LOADING)
        th = _CalPrep(self._cal_gen, sess.base_unit, unit, sess.base_wafer)
        th.signals.progress.connect(self._on_cal_progress)
        th.signals.done.connect(self._on_cal_ready)
        th.signals.failed.connect(self._on_cal_failed)
        self._cal, self._cal_pair = th, (sess.base_unit.key, unit.key)
        start_detached(th, _LIVE)

    def _stop_cal(self) -> None:
        self._cal_gen += 1
        if self._cal is not None:
            self._cal.requestInterruption()
        self._cal = None

    def _overlay_taken(self) -> bool:
        """로딩 덮개를 출력 전 읽기 · 보정 자료 읽기가 쓰는 중 — Step 읽기는 건드리지 않는다."""
        return self._fill is not None or self._cal is not None

    def _on_cal_progress(self, done: int, total: int) -> None:
        if self._cal is not None and self.sender() is self._cal.signals:
            self._loading.set_progress(done, total, _KO.COORD_CAL_LOADING)

    def _on_cal_failed(self, gen: int, detail: str) -> None:
        if gen != self._cal_gen:
            return
        self._cal = None
        self._loading.hide_overlay()
        self._say(_KO.TM_FAILED_FMT.format(detail=detail), kind="warn")
        self._start_bgprep()

    def _on_cal_ready(self, gen: int, result) -> None:
        if gen != self._cal_gen:
            return
        self._cal = None
        self._loading.hide_overlay()
        entries, auto, kla_base = result
        if not entries:
            self._say(_KO.TM_CAL_NO_PAIRS, kind="warn")
            self._start_bgprep()
            return
        dlg = CoordCalibrationDialog(entries, kla_side="ref" if kla_base else "val",
                                     hint=auto.offset if auto is not None else None, auto=auto,
                                     tolerance=self.tol(), parent=self)
        ok = sheets.run(dlg, full_bleed=True) == QDialog.DialogCode.Accepted
        if gen != self._cal_gen:                     # 창이 떠 있는 동안 다른 것을 열었다
            return
        if ok and dlg.offset is not None:
            self._apply_offset(*self._cal_pair, dlg.offset)
        else:
            self._start_bgprep()

    def _apply_offset(self, base_key, unit_key, offset) -> None:
        """손으로 정한 값을 기억하고, 그 두 단위를 맞춘 표를 버려 새 값으로 다시 읽는다(담은 Defect 는 그대로)."""
        pair = frozenset((base_key, unit_key))
        self._manual_offsets[pair] = offset
        self._stop_bgprep()
        for s in [self._session, *self._sess_cache.values()]:
            if s is not None and s.base_unit.key in pair:
                for k in pair - {s.base_unit.key}:
                    s.tables.pop(k, None)
        sess = self._session
        if sess is None and self._prep is not None:      # 지금 웨이퍼를 읽는 중 — 옛 값으로 읽고 있으니 다시 읽는다
            self._start_prepare(overlay=self._loading.isVisible())
            return
        more = [u for u in self._units
                if sess is not None and u.key in pair and u.key != sess.base_unit.key and u.key not in sess.tables]
        if more:
            self._start_prepare(merge=more)          # 다른 웨이퍼는 다 읽은 뒤 미리 읽기가 채운다
            self._redraw_after_tables()
        else:
            self._start_bgprep()

    def _cols(self) -> int:
        w = self.cards_scroll.viewport().width() - 2 * GRID_GAP
        return max(1, (w + GRID_GAP) // (self._tile_w + 4 + GRID_GAP))

    def _fit_w(self, n: int) -> int:
        """칸 ``n`` 개가 창 폭을 채우는 칸 폭."""
        room = steady_width(self.cards_scroll) - 2 * GRID_GAP
        cols = max(1, min(n, (room + GRID_GAP) // (TILE_W + 4 + GRID_GAP)))
        return max(TILE_MIN, min(TILE_MAX, (room - (cols - 1) * GRID_GAP) // cols - 4))

    def _fill_width(self, n: int) -> None:
        self._tile_w = self._fit_w(n)
        self.size_row.slider.blockSignals(True)
        self.size_row.slider.setValue(self._tile_w)
        self.size_row.slider.blockSignals(False)
        self.size_row.value_label.setText(f"{self._tile_w} px")

    def _tile_count(self) -> int:
        pending = 0 if self._result is None else sum(
            1 for u in self._units if u.key in self._pending and u.key not in self._hidden)
        return len(self.tile_steps()) + pending

    def _render_cards(self) -> None:
        self._relayout_timer.stop()      # 지금 폭으로 그린다 — 남은 예약이 똑같은 칸을 한 번 더 만들지 않게
        self._new_gen()
        if not self._size_touched and self._result is not None:
            self._fill_width(self._tile_count())
        box = QWidget()
        grid = QGridLayout(box)
        grid.setContentsMargins(GRID_GAP, GRID_GAP, GRID_GAP, GRID_GAP)
        grid.setSpacing(GRID_GAP)
        grid.setAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop)
        cols = self._cols()
        self._last_cols = cols
        tiles: list = [_Tile(sr, self) for sr in self.tile_steps()]
        if self._result is not None:
            for u in self._units:                    # 준비 중인 칸 — 회색 자리(준비되는 대로 사진이 찬다)
                if u.key in self._pending and u.key not in self._hidden:
                    tiles.append(_Tile(None, self, pending=u))
        for i, t in enumerate(tiles):
            grid.addWidget(t, i // cols, i % cols, Qt.AlignmentFlag.AlignTop)
        target = self._result.target if self._result is not None else None
        bar = self.cards_scroll.verticalScrollBar()
        at = bar.value() if target == self._cards_of else 0       # 같은 Defect 를 다시 그리면 그 자리
        self._cards_of = target
        self.cards_scroll.setWidget(box)
        bar.setValue(at)
        self._prefetch()
        self._flush_thumbs()
        self._want_visible_film()

    # ------------------------------------------------------------------ 아래 줄(웨이퍼를 이어 붙인 결함)
    def _wafer_order(self) -> List[Path]:
        order = list(self._base.wafer_dirs) if self._base is not None else []
        if self._wafer is not None and self._wafer not in order:
            order.append(self._wafer)
        return order

    def _new_strip(self) -> None:
        """기준이 바뀌었다 — 아래 줄을 비우고 기준 단위 웨이퍼들의 사진 목록을 일꾼이 읽게 한다."""
        self._strip, self._strip_row, self._wafer_photos = [], {}, {}
        self._strip_gen += 1
        self._new_film_gen()
        self._film_reset = True
        self._fill_film()
        self.film.horizontalScrollBar().setValue(0)
        order = self._wafer_order()
        self._strip_done = len(order) <= 1
        if self._strip_done:
            return

        def work():
            for w in order:
                self._shown_name(w)                        # 화면 스레드가 처음 읽지 않게
            return [(w, TM.list_photos(w)) for w in order]
        bg = BgCall(work, gen=self._strip_gen, failed=[])
        bg.done.connect(self._on_strip)
        self._strip_bg = bg
        start_detached(bg, _LIVE)

    def _on_strip(self, gen: int, result, err: str) -> None:
        if gen != self._strip_gen or not result:
            return
        self._strip_done = True
        for w, photos in result:
            self._wafer_photos.setdefault(w, list(photos))     # 이미 읽은 웨이퍼는 그 세션 사진 그대로
        self._rebuild_strip()

    def _rebuild_strip(self) -> None:
        strip = [(w, ph) for w in self._wafer_order() for ph in self._wafer_photos.get(w, ())]
        if strip == self._strip:
            self._select_film(self._here())
            return
        self._strip = strip
        self._strip_row = {ph: i for i, (_w, ph) in enumerate(strip)}
        if len(strip) > FILM_MAX:
            self._say(_KO.TM_NOTICE_FIRST_N_FMT.format(n=len(strip), k=FILM_MAX))
        self._fill_film()
        self._render_head()

    def wafer_of(self, photo: Path) -> Optional[Path]:
        row = self._strip_row.get(photo)
        if row is not None:
            return self._strip[row][0]
        sess = self._session
        return sess.base_wafer if sess is not None and photo in sess.photos else None

    def session_of(self, wafer: Optional[Path]) -> Optional[TM.Session]:
        """웨이퍼의 준비한 세션 — 지금 것 또는 읽어 둔 것(없으면 ``None``)."""
        sess = self._session
        if wafer is None:
            return None
        if sess is not None and wafer == sess.base_wafer:
            return sess
        return self._sess_cache.get((self._base.key, str(wafer))) if self._base is not None else None

    def is_wafer_start(self, row: int) -> bool:
        """아래 줄 ``row`` 가 웨이퍼의 첫 칸인가(웨이퍼가 둘 이상일 때만 띠를 그린다)."""
        if not 0 <= row < len(self._strip) or len(self._wafer_photos) < 2:
            return False
        return row == 0 or self._strip[row - 1][0] != self._strip[row][0]

    def _fill_film(self) -> None:
        self.film.blockSignals(True)
        self.film.clear()
        for w, ph in self._strip[:FILM_MAX]:
            it = QListWidgetItem()
            it.setToolTip(f"{self._shown_name(w)}\n{ph.name}")
            icon = self._film_icons.get(ph)
            if icon is not None and not icon.isNull():
                it.setIcon(icon)                          # 다시 그려도 읽은 그림은 그대로(다시 읽지 않는다)
            self.film.addItem(it)
        self.film.blockSignals(False)
        self.film.setVisible(self.film.count() > 1)
        here = self._here()
        if here is not None:
            self._select_film(here)
        self._film_timer.start()

    def _select_film(self, photo: Optional[Path]) -> None:
        row = self._strip_row.get(photo, -1) if photo is not None else -1
        if not 0 <= row < self.film.count():
            return
        if self._film_reset:                     # 기준을 바꿨다 — 지금 Defect 가 맨 앞(첫 Defect 면 처음)
            self.film.blockSignals(True)
            self.film.setCurrentRow(row)
            self.film.blockSignals(False)
            # 가로 줄은 scrollToItem 의 PositionAtTop 이 왼쪽 끝으로 가지 않는다(오른쪽 끝에 붙는다) — 직접 민다.
            sb = self.film.horizontalScrollBar()
            sb.setValue(sb.value() + self.film.visualItemRect(self.film.item(row)).left() - self.film.spacing())
            if self._strip_done:
                self._film_reset = False
        elif self.film.currentRow() != row:
            before = self.film.horizontalScrollBar().value()
            self.film.blockSignals(True)
            self.film.setCurrentRow(row)
            self.film.blockSignals(False)
            self.film.scrollToItem(self.film.item(row))
            self._slide_film(before)

    def _slide_film(self, before: int) -> None:
        """방금 옮긴 아래 줄을 ``before`` 에서부터 미끄러뜨린다(Overkill 고르기의 사진 줄처럼).
        방향키를 누르고 있을 때(앞 이동이 방금)는 그대로 바로 바뀐다."""
        bar = self.film.horizontalScrollBar()
        now = time.monotonic()
        held, self._film_moved = now - self._film_moved < motion.DUR_BASE / 1000, now
        target = bar.value()
        anim = getattr(bar, "_motionScrollAnim", None)
        if anim is not None:
            anim.stop()                              # 앞 미끄럼이 지금 자리를 덮어쓰지 않게
        if not held and target != before:
            bar.setValue(before)
            motion.animate_scroll(bar, target, duration=motion.DUR_FILM_SLIDE)

    def film_badge(self, row: int) -> Tuple[Optional[int], bool]:
        """아래 줄 ``row`` 의 ``(짝 있는 Step 수 — 그 웨이퍼 표가 하나도 없으면 None, 담았나)``."""
        if not 0 <= row < len(self._strip):
            return None, False
        w, p = self._strip[row]
        sess = self.session_of(w)
        if sess is None:
            return None, p in self._basket
        keys = {u.key for u in self._units} - self._hidden
        tabs = [t for k, t in sess.tables.items() if k in keys]
        n = sum(1 for t in tabs if p in t.hits) if tabs else None
        return n, p in self._basket

    def _want_visible_film(self) -> None:
        """아래 줄은 화면에 보이는 사진만 읽는다(옆으로 넘기면 그때 읽는다).

        칸 사진과 따로 읽어 Defect 를 넘겨도 끊기지 않는다.  이미 읽은 그림 · 일꾼이 맡은 사진은 다시 걸지
        않고, 줄은 늘 '지금 보이는 것 → 가운데에서 가까운 것' 순으로 새로 짠다(빨리 넘기면 지나간 것은 버린다)."""
        if not self.film.isVisible() or not self._strip:
            return
        vp = self.film.viewport().rect()
        mid = vp.center().x()
        near = vp.adjusted(-FILM_PX * 3, 0, FILM_PX * 3, 0)
        want = []
        for row in range(min(self.film.count(), len(self._strip))):
            it = self.film.item(row)
            r = self.film.visualItemRect(it)
            if not r.intersects(near):
                continue
            p = self._strip[row][1]
            icon = self._film_icons.get(p)
            if icon is not None:
                if it.icon().isNull() and not icon.isNull():
                    it.setIcon(icon)
                continue
            if p not in self._film_busy:
                want.append((not r.intersects(vp), abs(r.center().x() - mid), row, p))
        self._film_q = [p for *_k, p in sorted(want)]
        self._run_film()

    def _kick_film(self, *_a) -> None:
        """아래 줄을 옮겼다 — 40 ms 뒤 보이는 사진을 건다.  계속 넘기는 동안에도 40 ms 마다 걸리게
        이미 걸려 있으면 다시 늦추지 않는다(멈출 때까지 기다리지 않는다)."""
        if not self._film_timer.isActive():
            self._film_timer.start()

    def _new_film_gen(self) -> None:
        """기준이 바뀌었다 — 아래 줄 일꾼을 멈추고 그림을 비운다(다른 사진들이다)."""
        self._fgen += 1
        for job in self._film_jobs:
            job.requestInterruption()
        self._film_jobs, self._film_q, self._film_busy, self._film_icons = [], [], set(), {}

    def _run_film(self) -> None:
        while self._film_q and len(self._film_jobs) < FILM_JOBS:
            chunk, self._film_q = self._film_q[:FILM_CHUNK], self._film_q[FILM_CHUNK:]
            self._film_busy.update(chunk)
            job = _ThumbJob(self._fgen, [(str(p), FILM_PX) for p in chunk])
            job.ready.connect(self._on_film_thumb)
            job.finished.connect(self._on_film_job_done)
            self._film_jobs.append(job)
            start_detached(job, _LIVE)

    def _on_film_job_done(self) -> None:
        job = self.sender()
        if job in self._film_jobs:
            self._film_jobs.remove(job)
        self._run_film()

    def _on_film_thumb(self, gen: int, path: str, _px: int, img: QImage) -> None:
        if gen != self._fgen:
            return
        p = Path(path)
        self._film_busy.discard(p)
        icon = QIcon(QPixmap.fromImage(img)) if not img.isNull() else QIcon()
        self._film_icons[p] = icon                   # 못 읽은 사진도 적어 둔다(넘길 때마다 다시 읽지 않게)
        row = self._strip_row.get(p)
        if row is not None and row < self.film.count() and not icon.isNull():
            self.film.item(row).setIcon(icon)        # 줄 번호로 찾는다 — 다시 그려 옛 칸이 지워졌어도 안전

    def _prefetch(self) -> None:
        """앞뒤 Defect 의 칸 사진을 미리 읽어 둔다 — 넘기면 기다림 없이 보인다."""
        sess = self._session
        if sess is None or not sess.photos:
            return
        for j in (self._idx + 1, self._idx - 1):
            if not 0 <= j < len(sess.photos):
                continue
            res = TM.locate(sess, sess.photos[j])
            for s in res.steps:
                if s.unit is not None and s.unit.key in self._hidden and not s.is_target:
                    continue
                if s.candidates:
                    cand, _ = pick_of(s, self._choices.get((res.target, s.unit.key if s.unit else None)), sess.tol)
                    if cand is not None:
                        self.want(cand.path, BIG_PX, None, pre=True)

    def _on_size(self, v: int) -> None:
        self._size_touched = True
        self._tile_w = int(v)
        if self._result is not None:
            self._relayout_timer.start()

    # ------------------------------------------------------------------ 사진 읽기
    def _new_gen(self) -> None:
        self._tgen += 1
        for job in self._thumb_jobs:
            job.requestInterruption()
        self._thumb_jobs = []
        # 칸 · 미리 읽기는 새 화면 몫만 남긴다(아래 줄은 따로 읽는다 — :meth:`_want_visible_film`).
        self._setters = {}
        self._q_now, self._q_pre = [], []

    def want(self, path: Path, px: int, setter: Optional[Callable[[QImage], None]], *,
             pre: bool = False) -> None:
        key = (str(path), round(px * self.devicePixelRatioF()))      # 화면 배율만큼 크게 읽어야 또렷하다
        img = self._images.get(key)
        if img is not None:
            self._images.move_to_end(key)
            if setter is not None:
                setter(img)
            return
        if setter is not None:
            self._setters.setdefault(key, []).append(setter)
        q = self._q_pre if pre else self._q_now
        if key not in self._q_now and key not in self._q_pre:
            q.append(key)
        elif not pre and key in self._q_pre:     # 미리 읽기로 걸었던 것이 지금 보이면 앞으로
            self._q_pre.remove(key)
            self._q_now.append(key)

    def _flush_thumbs(self) -> None:
        q = self._q_now + self._q_pre                    # 지금 칸 → 앞뒤 Defect
        self._q_now, self._q_pre = [], []
        if not q:
            return
        n = min(THUMB_JOBS, len(q))
        for i in range(n):
            job = _ThumbJob(self._tgen, q[i::n])
            job.ready.connect(self._on_thumb)
            self._thumb_jobs.append(job)
            start_detached(job, _LIVE)

    def _on_thumb(self, gen: int, path: str, px: int, img: QImage) -> None:
        if img.isNull():
            return
        key = (path, px)
        self._images[key] = img
        self._images.move_to_end(key)
        while len(self._images) > IMAGE_CACHE:
            self._images.popitem(last=False)
        if gen != self._tgen:
            return
        for fn in self._setters.pop(key, ()):
            owner = getattr(fn, "__self__", None)
            if owner is not None and sip.isdeleted(owner):
                continue
            fn(img)

    # ------------------------------------------------------------------ 엑셀
    def _basket_rows(self) -> List[Tuple[Path, TM.Session]]:
        """담은 Defect 를 아래 줄 순서로 ``(사진, 그 웨이퍼 세션)`` — 웨이퍼 · 기준을 넘어 담은 것도 함께.
        다른 기준에서 담은 것은 아래 줄에 없으니 담은 순서대로 뒤에 붙는다."""
        out = []
        for p in sorted(self._basket, key=lambda q: self._strip_row.get(q, len(self._strip))):
            key = self._basket_of.get(p)
            sess = self._sess_cache.get(key) if key is not None else None
            if sess is None:
                sess = self.session_of(self.wafer_of(p))
            if sess is not None:
                out.append((p, sess))
        return out

    def _excel_units(self, sessions=None) -> List[TM.Unit]:
        """엑셀 열 — 보이는 칸을 화면 순서로.  방금 더해 표가 아직 없는 칸(화면 몫 단위에 아직 없다)도 넣는다."""
        sess = self._session                             # 새 기준을 읽는 중이면 없다 — 담은 줄의 세션만으로 만든다
        keys = ({u.key for u in sess.units} if sess is not None else set()) | self._pending | self._halted
        bases = {sess.base_unit.key} if sess is not None else set()
        for other in sessions or ():
            keys |= {u.key for u in other.units}
            bases.add(other.base_unit.key)               # 다른 기준에서 담은 줄 — 그 기준 칸은 숨겨도 넣는다
        return [u for u in self._units
                if u.key in keys and (u.key in bases or u.key not in self._hidden)]

    def build_sheet(self) -> Optional[TX.Sheet]:
        """담은 결함 → 엑셀 데이터(보이는 칸 순서 · 고른 후보 · 상태, 거리는 적지 않는다).

        웨이퍼를 넘어 담은 Defect 는 줄마다 그 웨이퍼 세션으로 찾는다(웨이퍼 열이 줄마다 다르다)."""
        sess = self._session
        if not self._basket:                     # 새 기준을 읽는 중(세션 없음)이어도 담은 줄은 자기 세션으로 낸다
            return None
        picked = self._basket_rows()
        if not picked:
            return None
        units = self._excel_units([s for _p, s in picked])
        bases = {s.base_unit.key for _p, s in picked}
        heads = [(u.label, u.key in bases) for u in units]
        status = {"base": _KO.TM_EXCEL_ST_BASE, "match": _KO.TM_EXCEL_ST_MATCH, "picked": _KO.TM_EXCEL_ST_PICKED}
        every = {u.key for u in self._units}
        rows, wafers = [], []
        for p, ws in picked:
            # 표가 아직 없는 칸 — 짝이 없는지 모른다.  지금 웨이퍼는 읽는 중 · 멈춘 칸, 읽어 둔 웨이퍼는 표 없는 칸.
            unread = (self._pending | self._halted) if ws is sess else every - set(ws.tables)
            res = TM.locate(ws, p)
            by = {s.unit.key: s for s in res.steps if s.unit is not None}
            cells = []
            for u in units:
                s = by.get(u.key)
                if s is None:
                    cells.append(TX.Cell(None, _KO.TM_EXCEL_ST_UNREAD if u.key in unread else _KO.TM_EXCEL_ST_NONE))
                    continue
                cand, st = pick_of(s, self._choices.get((p, u.key)), ws.tol)
                if st in status and cand is not None:
                    cells.append(TX.Cell(cand.path, status[st]))
                elif st == "cands" and cand is not None:        # 고르지 않은 칸 — 가장 가까운 후보, '매칭' 으로 적지 않는다
                    cells.append(TX.Cell(cand.path, _KO.TM_EXCEL_ST_UNPICKED if cand.dist <= ws.tol
                                         else _KO.TM_EXCEL_ST_CAND))
                else:                                           # 못 본 Step 을 '짝 없음' 으로 적으면 '다음에 생겼다' 로 읽힌다
                    cells.append(TX.Cell(None, miss_text(s) or _KO.TM_EXCEL_ST_NONE))
            tc = res.target_coord
            label = self.plain_name(ws.base_wafer)
            if label not in wafers:
                wafers.append(label)
            known = tc is not None and tc.number_warn != NUMBER_WARN_NO_GRID
            rows.append(TX.Row(label, tc.screen_col if known else None, tc.screen_row if known else None,
                               tc.x if tc else None, tc.y if tc else None, tuple(cells),
                               number_warn_line(tc.number_warn) if tc else ""))
        lots = list(dict.fromkeys(self._lot_name(ws.base_unit) or ws.base_unit.label for _p, ws in picked))
        lot = " · ".join(lots)                           # 다른 LOT 을 기준으로 담은 줄이 섞이면 둘 다
        wafer = wafers[0] if len(wafers) == 1 else _KO.TM_EXCEL_WAFERS_FMT.format(n=len(wafers))
        base = picked[0][1].base_unit.label if len(bases) == 1 else _KO.TM_EXCEL_BASES_FMT.format(n=len(bases))
        title = _KO.TM_EXCEL_TITLE_FMT.format(lot=lot, wafer=wafer, base=base)
        return TX.Sheet(title, heads, rows, tuple(p for p, _s in picked))

    def save_excel(self) -> None:
        sheet = self.build_sheet()
        if sheet is None:
            self._say(_KO.TM_NOTICE_BASKET_NONE, kind="warn")
            return
        reading = [u for u in self._excel_units() if u.key in self._pending]
        if self._prep is not None and reading:
            choice = sheets.choose(self, _KO.TM_EXCEL_WAIT_TITLE, _KO.TM_EXCEL_WAIT_FMT.format(n=len(reading)),
                                   [("after", _KO.TM_EXCEL_WAIT_AFTER, "primary"), ("now", _KO.TM_EXCEL_WAIT_NOW, "ghost"),
                                    ("cancel", _KO.BTN_CANCEL, "ghost")], default="after")
            if choice == "after":
                self._excel_after_prep = True
                self._say(_KO.TM_EXCEL_WAIT_NOTICE)
            if choice != "now":
                return
        jobs = self._missing_tables()
        if jobs:
            self._fill_tables(jobs)
            return
        self._ask_save_path(sheet)

    def _missing_tables(self) -> list:
        """담은 Defect 의 세션마다 표가 없는 엑셀 열 — 기준 칸, 지금 세션의 읽는 중 · 멈춘 칸은 뺀다."""
        sessions = list({id(s): s for _p, s in self._basket_rows()}.values())
        units = self._excel_units(sessions)
        jobs = []
        for ws in sessions:
            skip = (self._pending | self._halted) if ws is self._session else set()
            missing = [u for u in units
                       if u.key != ws.base_unit.key and u.key not in ws.tables and u.key not in skip]
            if missing:
                jobs.append((ws, missing))
        return jobs

    def _fill_tables(self, jobs: list) -> None:
        self._stop_fill()
        self._stop_bgprep()
        self._loading.show_overlay(_KO.LOAD_EXPORT, cancelable=True, cancel_label=_KO.BTN_CANCEL)
        self._loading.set_progress(0, sum(len(u) for _s, u in jobs), _KO.LOAD_EXPORT)
        th = _FillTables(self._fill_gen, jobs, self._manual_offsets)
        th.signals.progress.connect(self._on_fill_progress)
        th.signals.done.connect(self._on_filled)
        th.signals.failed.connect(self._on_fill_failed)
        self._fill = th
        start_detached(th, _LIVE)

    def _stop_fill(self) -> None:
        self._fill_gen += 1
        if self._fill is not None:
            self._fill.requestInterruption()
        self._fill = None

    def _on_fill_progress(self, done: int, total: int, msg: str) -> None:
        if self._fill is not None and self.sender() is self._fill.signals:
            self._loading.set_progress(done, total, _KO.TM_FILL_FMT.format(name=msg))

    def _on_filled(self, gen: int, result: list) -> None:
        if gen != self._fill_gen:
            return
        self._fill = None
        self._loading.hide_overlay()
        for ws, got in result:
            for k, tab in got.tables.items():
                ws.tables.setdefault(k, tab)
            ws.units = list(self._units)
        self._redraw_after_tables()
        self._start_bgprep()
        sheet = self.build_sheet()
        if sheet is not None:
            self._ask_save_path(sheet)

    def _on_fill_failed(self, gen: int, detail: str) -> None:
        if gen != self._fill_gen:
            return
        self._fill = None
        self._loading.hide_overlay()
        self._say(_KO.TM_FAILED_FMT.format(detail=detail), kind="warn")
        self._start_bgprep()

    def _ask_save_path(self, sheet: TX.Sheet) -> None:
        rows = self._basket_rows()
        unit = self._session.base_unit if self._session is not None else (rows[0][1].base_unit if rows else None)
        lot = (self._lot_name(unit) if unit is not None else "") or "Defect"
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

    def _on_excel_progress(self, done: int, total: int, msg: str) -> None:
        self._loading.set_progress(done, total, msg or _KO.LOAD_EXPORT)

    def _on_excel_done(self, path: str) -> None:
        self._loading.hide_overlay()
        self._saved_photos.update(self._last_excel[1].bases if self._last_excel else ())
        self._saved = Path(path)
        self.saved_line.show_saved(path)
        call_later(self, 0, self._offer_open)

    def _offer_open(self) -> None:
        path = self._saved
        if path is None:
            return
        sheets.ask_open_saved(self, path)

    def _on_excel_failed(self, msg: str) -> None:
        self._loading.hide_overlay()
        if sheets.save_failed(self, msg) and self._last_excel:
            self._start_excel(*self._last_excel)

    # ------------------------------------------------------------------ 끌어다 놓기 · 닫기
    def _dropped(self, paths_) -> None:
        self._on_paths(paths_)

    def _on_paths(self, paths_: list) -> None:
        self.route([Path(p) for p in paths_])

    def _on_no_path(self, has_image: bool) -> None:
        self._say(_KO.DROP_NO_PATH_IMAGE if has_image else _KO.DROP_NOTHING_TO_PASTE, kind="warn")

    @staticmethod
    def _drop_judge(paths_):
        ok = bool(guess_kinds(paths_) & {"image", "folder"})
        return (_KO.DROP_PILL_OPEN_IMAGE if ok else _KO.DROP_PILL_ONLY_FOLDER_PHOTO), ok

    @tolerate_teardown
    def eventFilter(self, obj, ev):     # noqa: N802
        if ev.type() == QEvent.Type.Resize:
            if obj is self.cards_scroll.viewport() and self._result is not None and (
                    self._last_cols != self._cols()
                    or (not self._size_touched and self._fit_w(self._tile_count()) != self._tile_w)):
                self._relayout_timer.start()
            elif obj is self.film.viewport():
                self._film_timer.start()
        return super().eventFilter(obj, ev)

    def keyPressEvent(self, e):         # noqa: N802
        if e.key() == Qt.Key.Key_Escape and (self._prep is not None or self._overlay_taken()):
            self._cancel()
            e.accept()
            return
        super().keyPressEvent(e)

    def done(self, r: int) -> None:     # type: ignore[override]
        """창을 닫으면 도는 찾기 · 사진 읽기 · 엑셀 저장도 멈춘다."""
        stop_export(self._exporter)
        self._stop_fill()
        self._stop_cal()
        self._stop_bgprep()
        for th in (self._prep, *self._thumb_jobs, *self._film_jobs):
            if th is not None:
                th.requestInterruption()
        super().done(r)
