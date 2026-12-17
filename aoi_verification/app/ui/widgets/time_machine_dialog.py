"""Defect 타임머신 화면(개발자 모드) — 기준 Step 웨이퍼의 결함을 하나씩 넘기며 다른 Step 의 같은 자리를 본다.

흐름은 Defect Tracking 과 같다: [열기] · 끌어 놓기(어디를 넣어도 LOT 로 맞춘다) → 머리줄에서 기준 Step · 웨이퍼 →
결함을 아래 줄 · 키보드 ← → 로 옮기며 사진 칸(Step 하나 = 칸 하나)으로 본다 → 기준 사진의 ☆(Space) 로 담기 →
[엑셀](담은 결함만, '사진 대조' 한 시트).  Step 줄(공정 순서 점)이 어느 Step 에 짝이 있는지 보이고, 누르면 숨긴다.

개선(사용자 고름 2026-12-17, 17개 전부):
- 속도 — 웨이퍼 하나 볼 때 그 웨이퍼 사진만 좌표 읽기(:func:`TM.prepare`), 웨이퍼 · 기준을 바꿔도 읽은 것은
  다시 쓰기(좌표 캐시는 새 LOT · [다시 읽기] 때만 비운다), 준비된 Step 부터 보이기(화면을 막지 않는다 —
  진행은 머리줄 아래 얇은 막대, 값은 ``set_progress`` 와 같은 규약: total ≤ 0 이면 busy), 앞뒤 Defect 사진
  미리 읽기 · 사진 일꾼 셋 · 아래 줄은 보이는 것만.
- 화면 — 상자 선 없이 사진만(이름 · 상태는 사진 아래에 얇게 겹침), 짝 없는 Step 은 Step 줄의 흰 점으로만,
  머리 한 줄, 정보 알림은 잠깐 뜨는 글(경고 · 되돌리기만 알림 줄), 아래 줄에 짝 수 · ★, 누르면 크게 · 크기 막대.
- 넣는 방식 — 여는 곳은 하나([열기] · 끌어 놓기), 지금 LOT 안이면 묻지 않고 그 자리로, 밖이면 '기준으로 열기 /
  비교에 더하기' 를 묻는다.  담은 Defect 가 사라지기 전에 묻고, 여러 개를 넣으면 나머지는 비교에 더한다.

계산은 :mod:`~...models.time_machine`(순수 로직): 폴더 열기 · 준비는 일꾼 스레드, 결함 옮기기는 준비한 표에서
찾기만 한다.  사진은 :class:`_ThumbJob` 스레드들이 줄여서 읽는다(화면 스레드는 읽지 않는다).
"""

from __future__ import annotations

import dataclasses
import logging
from collections import OrderedDict
from datetime import datetime
from pathlib import Path
from typing import Callable, Dict, List, Optional, Tuple

from PyQt6 import sip
from PyQt6.QtCore import QEvent, QObject, QPointF, QRect, QRectF, QSize, Qt, QThread, QTimer, QUrl, pyqtSignal
from PyQt6.QtGui import (QColor, QDesktopServices, QFontMetrics, QIcon, QImage, QImageReader, QKeySequence,
                         QPainter, QPen, QPixmap, QPolygonF, QShortcut)
from PyQt6.QtWidgets import (QApplication, QComboBox, QDialog, QFrame, QGridLayout, QHBoxLayout, QLabel,
                             QListView, QListWidget, QListWidgetItem, QMenu, QProgressBar, QPushButton,
                             QScrollArea, QStackedWidget, QStyledItemDelegate, QVBoxLayout, QWidget)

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
from ..rail_icons import rail_icon
from ..teardown import tolerate_teardown
from . import photo_menu
from . import sheet_host as sheets
from .loading_overlay import LoadingOverlay
from .neon_button import NeonButton
from .no_wheel_slider import SizeRow
from .notice_bar import NoticeBar
from .tool_open_save import EmptyOpen, SavedLine, bind_open_key
from .zone_origin_dialog import _FlowLayout

_LOG = logging.getLogger("aoi.time_machine")
_KO = i18n.KO
_LIVE: set = set()                 # 화면이 닫혀도 도는 스레드를 붙들어 둔다
_INNER_BAR = "border-radius: 6px; margin: 4px 12px 0 12px;"
NOTICE_MS = 5000
TOAST_MS = 3500
TILE_W = 260                       # 사진 칸 폭 기본값 — 아래 줄 오른쪽 막대로 바꾼다
TILE_MIN, TILE_MAX = 160, 420
BIG_PX = 320                       # 큰 사진을 줄여 읽는 긴 변(칸 폭이 바뀌어도 같은 그림을 다시 쓴다)
SMALL_PX = 52
FILM_PX = 72
FILM_MAX = 300                     # 아래 줄에 올리는 결함 수 — 넘으면 알린다(← → 는 전부 옮긴다)
GRID_GAP = 10
THUMB_JOBS = 3                     # 사진 일꾼 수 — 한 장씩 차례로 읽던 것을 나눠 읽는다
IMAGE_CACHE = 300                  # 줄여 읽은 그림 기억 개수(오래 안 본 것부터 버린다)
_STAR_ON = "#F2C14E"               # 담은 별 — 사진(어두운 바탕) 위라 테마와 무관하게 같은 노랑

_WARN_TEXT = {TM.W_AMBIGUOUS: _KO.TM_WARN_AMBIGUOUS, TM.W_NO_OFFSET: _KO.TM_WARN_NO_OFFSET,
              TM.W_NOTCH: _KO.TM_WARN_NOTCH, TM.W_TARGET_NO_COORD: _KO.TM_WARN_TARGET_NO_COORD,
              TM.W_FRAME: _KO.TM_WARN_FRAME, TM.W_EMPTY_INFO_HERE: _KO.TM_WARN_EMPTY_INFO_HERE,
              TM.W_PARTIAL_ID: _KO.TM_WARN_PARTIAL_ID}

# Step 줄 점의 상태
ST_BASE, ST_OK, ST_NONE, ST_PENDING = "base", "ok", "none", "pending"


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


def none_reason(res: TM.StepResult) -> str:
    """짝 없는 Step 의 이유 — Step 줄 점에 마우스를 올리면 보인다."""
    if TM.W_NO_WAFER in res.warnings:
        return _KO.TM_NO_WAFER
    if TM.W_TARGET_NO_COORD in res.warnings or TM.W_FRAME in res.warnings:
        return _KO.TM_NO_PAIR
    return _KO.TM_NO_PAIR_NEAR


def _warn_notes(res: TM.StepResult) -> List[str]:
    notes = [_WARN_TEXT.get(w, w) for w in res.warnings if w not in (TM.W_NO_WAFER, TM.W_KLA_INFO_EMPTY)]
    if TM.W_KLA_INFO_EMPTY in res.warnings and res.info_file is not None:
        notes.insert(0, _KO.TM_WARN_KLA_EMPTY_FMT.format(name=res.info_file.name))
    if res.n_no_coord:
        notes.append(_KO.TM_NO_COORD_FMT.format(n=res.n_no_coord))
    return notes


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
    """기준 웨이퍼를 두고 단위들의 좌표 · 보정을 준비한다(:func:`TM.prepare`) — 표가 되는 대로 하나씩 올린다."""

    class _Sig(QObject):
        progress = pyqtSignal(int, int, str)
        started = pyqtSignal(int, object)            # 기준 웨이퍼를 읽은 세션(표는 비어 있다)
        table = pyqtSignal(int, object, object)      # 단위 key, 표
        done = pyqtSignal(int)
        failed = pyqtSignal(int, str)

    def __init__(self, gen: int, base: TM.Unit, wafer: Path, units: list) -> None:
        super().__init__()
        self._gen, self._base, self._wafer, self._units = gen, base, wafer, list(units)
        self.signals = self._Sig()

    def run(self) -> None:      # type: ignore[override]
        g, sig = self._gen, self.signals
        try:
            sig.progress.emit(0, 0, _KO.TM_LOADING)       # 단위 수를 세기 전은 busy
            TM.prepare(self._base, self._wafer, self._units,
                       progress=lambda d, t, m: sig.progress.emit(d, t, m),
                       stop=self.isInterruptionRequested,
                       on_start=lambda s: sig.started.emit(g, s),
                       on_table=lambda k, t: sig.table.emit(g, k, t))
            if not self.isInterruptionRequested():
                sig.done.emit(g)
        except Exception as exc:
            _LOG.warning("타임머신 준비 실패", exc_info=True)
            sig.failed.emit(g, str(exc) or exc.__class__.__name__)


class _Pic(QLabel):
    """사진 칸 — 테두리 없이 사진만.  누르면 ``clicked``(두 번 누름과 겹치지 않게 잠깐 기다린다),
    두 번 누르면 ``double_clicked``, 오른쪽 버튼은 사진 메뉴(크게 보기 · Defect 정보 · GL)."""
    clicked = pyqtSignal(object)
    double_clicked = pyqtSignal(object)

    def __init__(self, path: Optional[Path], w: int, h: int, parent=None, tip: str = "",
                 role: str = "tmPic", wait_double: bool = True) -> None:
        super().__init__(parent)
        self.path = path
        self.setProperty("role", role)
        self.setFixedSize(w, h)
        self.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._img: Optional[QImage] = None
        self._timer: Optional[QTimer] = None
        if wait_double:
            self._timer = QTimer(self)
            self._timer.setSingleShot(True)
            self._timer.setInterval(QApplication.doubleClickInterval())
            self._timer.timeout.connect(self._fire_click)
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
        self.setPixmap(QPixmap.fromImage(img).scaled(
            self.width(), self.height(), Qt.AspectRatioMode.KeepAspectRatio,
            Qt.TransformationMode.SmoothTransformation))

    def _fire_click(self) -> None:
        if self.path is not None:
            self.clicked.emit(self.path)

    def mousePressEvent(self, e):           # noqa: N802
        if e.button() == Qt.MouseButton.LeftButton and self.path is not None:
            if self._timer is None:
                self.clicked.emit(self.path)
            else:
                self._timer.start()
            e.accept()
            return
        super().mousePressEvent(e)

    def mouseDoubleClickEvent(self, e):     # noqa: N802
        if e.button() == Qt.MouseButton.LeftButton and self.path is not None:
            if self._timer is not None:
                self._timer.stop()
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
        v.setContentsMargins(2, 2, 2, 2)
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
        tip = "\n".join([_KO.TM_TILE_TIP, *dlg.tile_details(res), *notes])
        self.big = _Pic(cand.path if cand else None, w, h, self, tip)
        if cand is None:
            self.big.setText(_KO.TM_WARN_TARGET_NO_COORD if res.is_target else _KO.TM_NO_PAIR)
        else:
            self.big.clicked.connect(self._open_large)
            self.big.double_clicked.connect(dlg.open_info_requested.emit)
            dlg.want(cand.path, BIG_PX, self.big.set_image)
        v.addWidget(self.big)
        line2 = dlg.tile_status(res, cand, state)
        if notes:
            line2 = (_KO.TM_WARN_MARK + " " + line2).strip()
        if res.is_target:
            self._caption(f"{res.name} · {line2}" if line2 else res.name, "")
            self.star = _Star(self.big)
            self.star.setCheckable(True)
            self.star.setFocusPolicy(Qt.FocusPolicy.NoFocus)
            self.star.setCursor(Qt.CursorShape.PointingHandCursor)
            self.star.setToolTip(_KO.TM_TAKE_TIP)
            self.star.setFixedSize(32, 32)
            self.star.move(w - 38, 6)
            self.star.setEnabled(cand is not None)
            self.star.clicked.connect(dlg.toggle_take)
            self.sync_star()
        else:
            self._caption(res.name, line2)
        if len(res.candidates) > 1 and not res.is_target:
            grid = QGridLayout()
            grid.setContentsMargins(0, 0, 0, 0)
            grid.setSpacing(4)
            grid.setAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop)
            per = max(1, (w + 4) // (SMALL_PX + 4))
            for i, c in enumerate(res.candidates[:per * 2]):
                p = _Pic(c.path, SMALL_PX, SMALL_PX, self,
                         f"{_KO.TM_CAND_DIST_FMT.format(d=c.dist)} ({c.col}, {c.row})\n{_KO.TM_CAND_TIP}",
                         role="tmSmall", wait_double=False)
                p.set_picked(cand is not None and c.path == cand.path)
                p.clicked.connect(self._choose)
                p.double_clicked.connect(self._open_large)
                dlg.want(c.path, SMALL_PX, p.set_image)
                grid.addWidget(p, i // per, i % per)
            v.addLayout(grid)
        v.addStretch(1)

    def _caption(self, top: str, bottom: str) -> None:
        cap = QLabel(f"{top}\n{bottom}" if bottom else top, self.big)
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


class _StepDot(QWidget):
    """Step 줄의 점 하나 — 위에 점(기준 남색 · 짝 있음 초록 · 짝 없음 흰 점 · 숨김 흐림), 아래에 이름.

    점끼리 선으로 이어 공정 순서를 보인다.  누르면 숨기기/다시 보이기, 오른쪽 버튼은 메뉴(더한 칸 빼기)."""
    toggled = pyqtSignal(object)
    menu_requested = pyqtSignal(object, object)

    DOT = 12

    def __init__(self, key, name: str, state: str, hidden: bool, first: bool, last: bool,
                 tip: str, parent=None) -> None:
        super().__init__(parent)
        self.key, self.name, self.state, self.hidden = key, name, state, hidden
        self._first, self._last = first, last
        self.setToolTip(tip)
        if state != ST_BASE:
            self.setCursor(Qt.CursorShape.PointingHandCursor)
        fm = QFontMetrics(self.font())
        self._w = max(64, min(160, fm.horizontalAdvance(name) + 16))
        self.setFixedSize(self._w, self.DOT + 6 + fm.height() + 2)

    def sizeHint(self):     # noqa: N802
        return QSize(self._w, self.height())

    def _text(self) -> str:
        fm = QFontMetrics(self.font())
        return fm.elidedText(self.name, Qt.TextElideMode.ElideMiddle, self._w - 6)

    def paintEvent(self, e):    # noqa: N802
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        cy = self.DOT / 2 + 2
        cx = self.width() / 2
        line = QColor(theme.LINE)
        p.setPen(QPen(line, 2))
        if not self._first:
            p.drawLine(0, int(cy), int(cx), int(cy))
        if not self._last:
            p.drawLine(int(cx), int(cy), self.width(), int(cy))
        fill = {ST_BASE: theme.ACCENT, ST_OK: theme.PASS, ST_NONE: theme.PANEL, ST_PENDING: theme.LINE}[self.state]
        edge = {ST_BASE: theme.ACCENT, ST_OK: theme.PASS, ST_NONE: theme.MUTE, ST_PENDING: theme.LINE}[self.state]
        if self.hidden:
            p.setOpacity(0.35)
        pen = QPen(QColor(edge), 2)
        if self.state == ST_PENDING:
            pen.setStyle(Qt.PenStyle.DotLine)
        p.setPen(pen)
        p.setBrush(QColor(fill))
        r = self.DOT / 2
        p.drawEllipse(QRectF(cx - r, cy - r, self.DOT, self.DOT))
        p.setPen(QColor(theme.MUTE if self.state in (ST_NONE, ST_PENDING) else theme.INK))
        f = p.font()
        f.setBold(self.state == ST_BASE)
        f.setStrikeOut(self.hidden)
        p.setFont(f)
        p.drawText(QRect(0, self.DOT + 6, self.width(), self.height() - self.DOT - 6),
                   Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignTop, self._text())
        p.end()

    def mousePressEvent(self, e):       # noqa: N802
        if e.button() == Qt.MouseButton.LeftButton and self.state != ST_BASE:
            self.toggled.emit(self.key)
            e.accept()
            return
        super().mousePressEvent(e)

    def contextMenuEvent(self, e):      # noqa: N802
        self.menu_requested.emit(self.key, e.globalPos())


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
        return QSize(FILM_PX + 8, int(FILM_PX * 0.8) + 8)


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
        self._extra: set = set()                     # 더한 단위의 key — Step 줄 메뉴에서 뺀다
        self._hidden: set = set()                    # Step 줄로 숨긴 단위 key
        self._base: Optional[TM.Unit] = None
        self._wafer: Optional[Path] = None
        self._start_photo: Optional[Path] = None
        self._session: Optional[TM.Session] = None
        self._sess_cache: Dict[tuple, TM.Session] = {}   # (기준 key, 웨이퍼) → 준비한 세션(같은 LOT 동안)
        self._pending: set = set()                   # 표를 기다리는 단위 key
        self._halted: set = set()                    # 멈춰서 표가 오지 않을 단위 key
        self._idx = 0
        self._result: Optional[TM.SearchResult] = None
        self._basket: List[Path] = []                # 담은 기준 사진(담은 순서)
        self._choices: Dict[Tuple[Path, tuple], Path] = {}   # (기준 사진, 단위 key) → 고른 후보
        self._undo_snap: Optional[Tuple[int, TM.Unit]] = None
        self._stopped = False
        self._gen = 0                                # 열기 · 준비 세대 — 늦게 온 옛 결과는 버린다
        self._merge = False                          # 준비 중인 것이 '더한 단위'(지금 세션에 합친다)
        self._later_add: List[Path] = []             # 여러 개를 넣었을 때 첫째를 연 뒤 비교에 더할 것
        self._bg: Optional[BgCall] = None
        self._prep: Optional[_Prepare] = None
        self._tile_w = TILE_W
        self._tgen = 0
        self._thumb_jobs: List[_ThumbJob] = []
        self._images: "OrderedDict[tuple, QImage]" = OrderedDict()   # (경로, px) → QImage, 오래 안 본 것부터 버림
        self._setters: dict = {}                     # (경로, px) → [설정 함수]
        self._q_now: list = []                       # 지금 보이는 칸
        self._q_pre: list = []                       # 앞뒤 Defect 미리 읽기
        self._q_film: list = []                      # 아래 줄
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
        hl.setSpacing(6)
        self.pick_btn = _nf(NeonButton(_KO.TM_OPEN, role="ghost"))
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
        self.wafer_combo = QComboBox(head)
        self.wafer_combo.setProperty("role", "tmCrumb")
        self.wafer_combo.setToolTip(_KO.TM_WAFER_TIP)
        self.wafer_combo.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToContents)
        self.wafer_combo.activated.connect(self._on_wafer_changed)
        hl.addWidget(self.wafer_combo)
        self.refresh_btn = _nf(QPushButton(head))
        self.refresh_btn.setIcon(rail_icon("refresh"))
        self.refresh_btn.setProperty("role", "ovView")
        self.refresh_btn.setToolTip(_KO.TM_REFRESH_TIP)
        self.refresh_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.refresh_btn.clicked.connect(self.refresh)
        hl.addWidget(self.refresh_btn)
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
        self.basket_label = QLabel("", head)
        self.basket_label.setProperty("role", "tmBasket")
        hl.addWidget(self.basket_label)
        self.saved_line = SavedLine(head)
        hl.addWidget(self.saved_line)
        self.excel_btn = _nf(NeonButton(_KO.TM_BTN_EXCEL, role="primary"))
        self.excel_btn.setToolTip(_KO.TM_BTN_EXCEL_TIP)
        self.excel_btn.clicked.connect(self.save_excel)
        hl.addWidget(self.excel_btn)
        root.addWidget(head)

        self.prep_bar = QProgressBar(self)           # 준비 진행 — 화면을 막지 않는 얇은 막대
        self.prep_bar.setProperty("role", "pageProgress")
        self.prep_bar.setTextVisible(False)
        self.prep_bar.setFixedHeight(2)
        self.prep_bar.setVisible(False)
        root.addWidget(self.prep_bar)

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
        self._steps_host = QWidget(main)             # Step 줄 — 공정 순서 점
        self._steps = _FlowLayout(self._steps_host)
        self._steps.setContentsMargins(16, 8, 16, 4)
        ml.addWidget(self._steps_host)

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
        self.film.horizontalScrollBar().valueChanged.connect(self._film_timer.start)
        self.film.viewport().installEventFilter(self)
        fl.addWidget(self.film, 1)
        side = QVBoxLayout()
        side.setSpacing(2)
        self.pos_label = QLabel("", self._foot)
        self.pos_label.setProperty("role", "monoMuted")
        self.pos_label.setAlignment(Qt.AlignmentFlag.AlignRight)
        self.pos_label.setToolTip(_KO.TM_NAV_TIP)
        side.addWidget(self.pos_label)
        self.size_row = SizeRow(TILE_MIN, TILE_MAX, TILE_W, label=_KO.TM_SIZE_LABEL, slider_w=110, parent=self._foot)
        self.size_row.valueChanged.connect(self._on_size)
        side.addWidget(self.size_row)
        fl.addLayout(side)
        ml.addWidget(self._foot)
        self.stack.addWidget(main)
        self._main = main

        keys = ((Qt.Key.Key_Left, self.prev_defect), (Qt.Key.Key_Right, self.next_defect),
                (Qt.Key.Key_Space, self.toggle_take), (Qt.Key.Key_F5, self.refresh))
        for key, fn in keys:
            sc = QShortcut(QKeySequence(key), self, fn)
            sc.setContext(Qt.ShortcutContext.WidgetWithChildrenShortcut)

    # ------------------------------------------------------------------ 알림
    def _say(self, text: str, *, kind: str = "info", undo: bool = False) -> None:
        """정보 알림은 머리줄에 잠깐 뜨는 글(자리를 밀지 않는다) — 경고 · 되돌리기만 알림 줄에 남긴다."""
        if kind == "info" and not undo:
            from .. import motion
            motion.flash_text(self.toast, text, hold_ms=TOAST_MS)
            return
        self.notice.show_notice(text, kind=kind, undo=undo)

    # ------------------------------------------------------------------ 열기 · 넣기(하나의 입구)
    def _on_pick(self) -> None:
        start = str(self._opened.lot or self._opened.path) if self._opened is not None else start_for_scan_folder()
        self._picker.open(_KO.TM_PICK_TITLE, start)

    def _on_picked(self, p) -> None:
        if p:
            self.route([Path(p)])

    def route(self, paths_: List[Path]) -> None:
        """[열기] · 끌어 놓기 · 붙여 넣기의 단일 입구 — 넣은 것에 맞춰 연다 · 옮긴다 · 더한다 · 묻는다."""
        paths_ = [Path(p) for p in paths_ if p]
        if not paths_:
            return
        if len(paths_) > 1:
            self._route_many(paths_)
            return
        p = paths_[0]
        if self._base is None or self._session is None:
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
            if _inside(p, u.step_dir):
                if u.key != base.key:
                    w = self._same_wafer(u)
                    self._switch(u, w, None)
                return True
        lot = self._opened.lot if self._opened is not None else None
        if lot is not None and _inside(p, lot):
            self._say(_KO.TM_ALREADY_LOT)
            return True
        return False

    def _same_wafer(self, u: TM.Unit) -> Path:
        same = TM.pair_wafer_dirs(TM.wafer_ids(self._wafer), u.wafer_dirs) if self._wafer else []
        return same[0] if same else u.wafer_dirs[0]

    def _switch(self, unit: TM.Unit, wafer: Path, photo: Optional[Path]) -> None:
        """기준 · 웨이퍼를 바꾼다 — 더한 칸 · 숨김은 그대로, 담은 Defect 는 사라지기 전에 묻는다."""
        if self._base is not None and unit.key == self._base.key and wafer == self._wafer:
            if photo is not None and self._session is not None and photo in self._session.photos:
                self._show(self._session.photos.index(photo))
            return
        if not self._basket_ok():
            self._render_head()
            return
        self._base, self._wafer, self._start_photo = unit, wafer, photo
        self._hidden.discard(unit.key)
        self._reset_defects()
        self._start_prepare()

    def _basket_ok(self) -> bool:
        """담은 Defect 를 비우기 전에 묻는다 — 계속하면 ``True``.  [엑셀로 먼저 저장] 은 멈추고 저장을 연다."""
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
        if err or result is None:
            self._loading.hide_overlay()
            self._say(_KO.TM_FAILED_FMT.format(detail=err or "—"), kind="warn")
            return
        op, lots = result
        if op.kind == "above":
            self._loading.hide_overlay()
            self._show_lots(lots)
            return
        if op.kind == "none" or op.base is None or op.wafer is None:
            self._loading.hide_overlay()
            self._later_add = []
            self._say(_KO.TM_NOTHING, kind="warn")
            return
        clear_caches()                    # 새 LOT — 폴더 단위 캐시를 비운다(좌표 규칙: 검증을 새로 시작할 때)
        self._sess_cache.clear()
        self._opened = op
        self._units = list(op.units)
        self._extra, self._hidden = set(), set()
        self._base, self._wafer, self._start_photo = op.base, op.wafer, op.photo
        self._reset_defects()
        if op.corrected and op.lot is not None:
            self._say(_KO.TM_NOTICE_CORRECTED_FMT.format(lot=op.lot.name))
        self._start_prepare(overlay=True)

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
            b.setProperty("role", "tmLot")
            b.clicked.connect(lambda _c=False, d=lot: self.open_path(d))
            v.addWidget(b)
        v.addStretch(1)
        self._lots_scroll.setWidget(box)
        self.stack.setCurrentWidget(self._lots_scroll)
        self._empty_open.set_empty(False)
        self.loaded_label.setText("")

    def refresh(self) -> None:
        """[다시 읽기] · F5 — 좌표 캐시를 비우고 지금 기준 · 웨이퍼를 다시 준비한다(담은 Defect 는 남긴다)."""
        if self._base is None or self._wafer is None:
            return
        clear_caches()
        self._sess_cache.clear()
        if self._result is not None:
            self._start_photo = self._result.target
        self._start_prepare()

    # ------------------------------------------------------------------ 준비
    def _reset_defects(self) -> None:
        self._session, self._result = None, None
        self._idx = 0
        self._basket, self._choices = [], {}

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
            self._excel_after_prep = False           # 기준 · 웨이퍼가 바뀌었다 — 기다리던 저장은 옛 Defect 몫
            cached = self._sess_cache.get((self._base.key, str(self._wafer)))
            if cached is not None:                   # 이 기준 · 웨이퍼는 이미 읽었다 — 다시 쓰고, 없는 칸만 더 읽는다
                self._loading.hide_overlay()
                self._use_session(cached)
                missing = [u for u in self._units if u.key != self._base.key and u.key not in cached.tables]
                if missing:
                    self._start_prepare(merge=missing)
                return
            units = list(self._units)
            self._session, self._result = None, None
        self._pending = {u.key for u in units if u.key != self._base.key}
        self._halted -= self._pending
        if overlay:
            self._loading.show_overlay(_KO.TM_LOADING, cancelable=True, cancel_label=_KO.BTN_CANCEL)
            self._loading.set_progress(0, 0, _KO.TM_LOADING)
        else:
            self._loading.hide_overlay()
        self._set_prep(0, 0)
        th = _Prepare(self._gen, self._base, self._wafer, units)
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
        if self._prep is not None and self._prep.isRunning():
            self._prep.requestInterruption()
        self._prep = None
        self._set_prep(None, None)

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
            self._stop_excel()
            self._loading.hide_overlay()
            return
        preparing = self._prep is not None
        self._excel_after_prep = False
        self._gen += 1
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

    def _on_progress(self, done: int, total: int, msg: str) -> None:
        if self._prep is None or self.sender() is not self._prep.signals:
            return                                   # 멈춘 옛 준비가 늦게 보낸 진행

        if self._loading.isVisible():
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
        self._loading.hide_overlay()
        self._say(_KO.TM_FAILED_FMT.format(detail=detail), kind="warn")
        self._render()

    def _on_started(self, gen: int, sess: TM.Session) -> None:
        """기준 웨이퍼를 읽었다 — 다른 Step 표를 기다리지 않고 기준 사진부터 보인다."""
        if gen != self._gen or self._merge:
            return
        self._loading.hide_overlay()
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
        self._basket = [p for p in self._basket if p in photos]
        if sess.n_skipped:
            self._say(_KO.TM_NOTICE_SKIPPED_FMT.format(n=sess.n_skipped))
        elif len(photos) > FILM_MAX:
            self._say(_KO.TM_NOTICE_FIRST_N_FMT.format(n=len(photos), k=FILM_MAX))
        self._fill_film()
        self._show(self._idx)

    def _on_table(self, gen: int, key, tab) -> None:
        if gen != self._gen or self._session is None:
            return
        self._session.tables[key] = tab           # 뺀 칸이어도 표는 둔다 — [되돌리기] 가 다시 쓴다
        self._pending.discard(key)
        u = next((x for x in self._units if x.key == key), None)
        if u is None:                             # 준비 중에 뺀 칸 — 다시 끼우지 않는다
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
        self._loading.hide_overlay()
        self._table_timer.stop()
        self._redraw_after_tables()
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
        units = self._base_units()
        if not 0 <= i < len(units) or self._base is None or units[i].key == self._base.key:
            return
        self._switch(units[i], self._same_wafer(units[i]), None)

    def _on_wafer_changed(self, i: int) -> None:
        if self._base is None or not 0 <= i < len(self._base.wafer_dirs):
            return
        self._switch(self._base, self._base.wafer_dirs[i], None)

    def toggle_unit(self, key) -> None:
        """Step 줄 점 — 칸을 숨기거나 다시 보인다(다시 찾지 않는다)."""
        if key in self._hidden:
            self._hidden.discard(key)
        else:
            self._hidden.add(key)
        self._render()
        self.film.viewport().update()

    def _step_menu(self, key, pos) -> None:
        if self._base is not None and key == self._base.key:
            return
        menu = QMenu(self)
        hide = menu.addAction(_KO.TM_TL_SHOW if key in self._hidden else _KO.TM_TL_HIDE)
        drop = menu.addAction(_KO.TM_TL_REMOVE) if key in self._extra else None
        chosen = menu.exec(pos)
        menu.deleteLater()
        if chosen is hide:
            self.toggle_unit(key)
        elif drop is not None and chosen is drop:
            self.remove_unit(key)

    def add_folder(self, folder: Path) -> None:
        """찾을 폴더를 비교에 더한다(다른 LOT · 디바이스 · Scanresult · KLA) — 새 칸만 준비해 합친다."""
        self.add_folders([folder])

    def add_folders(self, folders: List[Path]) -> None:
        if self._base is None:
            if folders:
                self._later_add = list(folders[1:])
                self.open_path(folders[0])
            return
        self._gen += 1
        gen = self._gen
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
        if gen != self._gen:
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
        self._extra |= {u.key for u in more}
        self._say(_KO.TM_NOTICE_ADDED_FMT.format(n=len(more)))
        if self._session is None:
            self._start_prepare()
        else:
            self._start_prepare(merge=more)
            self._render()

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
        self._say(_KO.TM_NOTICE_REMOVED_FMT.format(name=u.label), undo=True)
        self._render()
        self.film.viewport().update()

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
                self._session.units = [x for x in self._units]
                self._render()
                self.film.viewport().update()
            else:
                self._start_prepare(merge=[u])
                self._render()
        else:
            self._render()

    # ------------------------------------------------------------------ 결함 옮기기 · 담기
    def photos(self) -> List[Path]:
        return list(self._session.photos) if self._session is not None else []

    def tol(self) -> float:
        return self._session.tol if self._session is not None else 0.0

    def tile_w(self) -> int:
        return self._tile_w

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

    def is_taken(self) -> bool:
        return self._result is not None and self._result.target in self._basket

    def toggle_take(self) -> None:
        """기준 사진의 ☆ · Space — 이 Defect 를 엑셀에 넣을 것으로 담거나 뺀다."""
        if self._result is None:
            return
        p = self._result.target
        if p in self._basket:
            self._basket.remove(p)
        else:
            self._basket.append(p)
        self._render_head()
        for t in self.cards_scroll.widget().findChildren(_Tile) if self.cards_scroll.widget() else ():
            t.sync_star()
        self.film.viewport().update()

    def choice_of(self, res: TM.StepResult) -> Optional[Path]:
        if self._result is None or res.unit is None:
            return None
        return self._choices.get((self._result.target, res.unit.key))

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
            text = _KO.TM_TILE_BASE_FMT.format(c=cand.col, r=cand.row) if cand else ""
        elif state == "picked":
            text = _KO.TM_TILE_PICKED_FMT.format(d=cand.dist)
        elif state == "match":
            text = _KO.TM_TILE_MATCH_FMT.format(d=cand.dist)
        elif state == "cands":
            text = _KO.TM_TILE_CANDS_FMT.format(n=len(res.candidates), d=cand.dist)
        else:
            text = ""
        bits = [text] if text else []
        if self._mixed_tools() and res.tool:
            bits.append(res.tool)
        if not res.is_target and self._session is not None:
            base_name = TM.wafer_label(self._session.base_wafer)
            other = [TM.wafer_label(d) for d in res.wafer_dirs if TM.wafer_label(d) != base_name]
            if other:
                bits.append(", ".join(other))
        if res.offset_applied:
            bits.append(_KO.TM_OFFSET_SHORT_FMT.format(dx=res.offset[0], dy=res.offset[1]))
        return " · ".join(bits)

    def tile_details(self, res: TM.StepResult) -> List[str]:
        """칸 툴팁에만 넣는 자세한 정보 — 장비 · 웨이퍼 · 보정."""
        out = []
        if res.tool:
            out.append(res.tool)
        if res.wafer_dirs:
            out.append(", ".join(TM.wafer_label(d) for d in res.wafer_dirs))
        if res.offset_applied:
            out.append(_KO.TM_OFFSET_FMT.format(dx=res.offset[0], dy=res.offset[1]))
        return out

    # ------------------------------------------------------------------ 그리기
    def _render(self) -> None:
        has = self._base is not None
        self._empty_open.set_empty(not has and self.stack.currentWidget() is not self._lots_scroll)
        if has:
            self.stack.setCurrentWidget(self._main)
        self._render_head()
        self._render_steps()
        self._render_nav()
        self._render_alert()
        self.body.setCurrentIndex(1 if self._stopped else 0)
        self._foot.setVisible(self._session is not None and not self._stopped and bool(self._session.photos))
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
        self.excel_btn.setEnabled(self._session is not None)
        has = self._base is not None and self._wafer is not None
        for w in (self._sep1, self.base_combo, self._sep2, self.wafer_combo, self.refresh_btn):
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
        self.wafer_combo.blockSignals(True)
        self.wafer_combo.clear()
        for w in self._base.wafer_dirs:
            self.wafer_combo.addItem(TM.wafer_label(w))
        if self._wafer in self._base.wafer_dirs:
            self.wafer_combo.setCurrentIndex(self._base.wafer_dirs.index(self._wafer))
        self.wafer_combo.blockSignals(False)

    def step_state(self, u: TM.Unit) -> Tuple[str, str]:
        """Step 줄 점 하나의 ``(상태, 툴팁)``."""
        if self._base is not None and u.key == self._base.key:
            return ST_BASE, _KO.TM_TL_TIP_BASE
        if u.key in self._pending:
            return ST_PENDING, _KO.TM_TILE_PENDING
        if u.key in self._halted:
            return ST_NONE, _KO.TM_STOPPED
        res = next((s for s in (self._result.steps if self._result else []) if s.unit and s.unit.key == u.key), None)
        if res is None:
            return ST_NONE, _KO.TM_NO_PAIR
        if res.candidates:
            cand, state = pick_of(res, self.choice_of(res), self.tol())
            return ST_OK, self.tile_status(res, cand, state)
        notes = _warn_notes(res)
        return ST_NONE, "\n".join([none_reason(res), *notes])

    def _render_steps(self) -> None:
        _clear(self._steps)
        units = list(self._units) if self._session is not None or self._base is not None else []
        self._steps_host.setVisible(len(units) > 1)
        for i, u in enumerate(units):
            state, tip = self.step_state(u)
            hidden = u.key in self._hidden
            if state != ST_BASE:
                act = _KO.TM_TL_SHOW if hidden else _KO.TM_TL_HIDE
                tip = f"{u.label}\n{tip}\n{act}" + (f" · {_KO.TM_TL_REMOVE_HINT}" if u.key in self._extra else "")
            else:
                tip = f"{u.label}\n{tip}"
            dot = _StepDot(u.key, u.label, state, hidden, i == 0, i == len(units) - 1, tip, self._steps_host)
            dot.toggled.connect(self.toggle_unit)
            dot.menu_requested.connect(self._step_menu)
            self._steps.addWidget(dot)
        self._steps_host.updateGeometry()

    def _render_nav(self) -> None:
        n = len(self._session.photos) if self._session is not None else 0
        self.pos_label.setText(_KO.TM_POS_FMT.format(k=self._idx + 1 if n else 0, n=n))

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
        self.alert.setVisible(bool(text))

    def _cols(self) -> int:
        w = self.cards_scroll.viewport().width() - 2 * GRID_GAP
        return max(1, (w + GRID_GAP) // (self._tile_w + 4 + GRID_GAP))

    def _render_cards(self) -> None:
        self._new_gen()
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
        self.cards_scroll.setWidget(box)
        self._prefetch()
        self._want_visible_film()

    def _fill_film(self) -> None:
        self.film.blockSignals(True)
        self.film.clear()
        for p in self.photos()[:FILM_MAX]:
            it = QListWidgetItem()
            it.setToolTip(p.name)
            self.film.addItem(it)
        self.film.blockSignals(False)
        self.film.setVisible(self.film.count() > 1)
        self._film_timer.start()

    def film_badge(self, row: int) -> Tuple[Optional[int], bool]:
        """아래 줄 ``row`` 의 ``(짝 있는 Step 수 — 표가 하나도 없으면 None, 담았나)``."""
        sess = self._session
        if sess is None or not 0 <= row < len(sess.photos):
            return None, False
        p = sess.photos[row]
        keys = {u.key for u in sess.units} - self._hidden
        tabs = [t for k, t in sess.tables.items() if k in keys]
        n = sum(1 for t in tabs if p in t.hits) if tabs else None
        return n, p in self._basket

    def _want_visible_film(self) -> None:
        """아래 줄은 화면에 보이는 사진만 읽는다(옆으로 넘기면 그때 읽는다)."""
        if not self.film.isVisible() or self._session is None:
            self._flush_thumbs()
            return
        vp = self.film.viewport().rect().adjusted(-FILM_PX * 3, 0, FILM_PX * 3, 0)
        photos = self._session.photos
        for row in range(self.film.count()):
            it = self.film.item(row)
            if not it.icon().isNull() or not self.film.visualItemRect(it).intersects(vp):
                continue
            self.want(photos[row], FILM_PX, lambda img, item=it: self._set_film_icon(item, img), film=True)
        self._flush_thumbs()

    def _set_film_icon(self, item: QListWidgetItem, img: QImage) -> None:
        if self.film.row(item) >= 0:
            item.setIcon(QIcon(QPixmap.fromImage(img)))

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
        self._tile_w = int(v)
        if self._result is not None:
            self._relayout_timer.start()

    # ------------------------------------------------------------------ 사진 읽기
    def _new_gen(self) -> None:
        self._tgen += 1
        for job in self._thumb_jobs:
            job.requestInterruption()
        self._thumb_jobs = []
        # 아래 줄 그림은 다시 원할 때 다시 건다(보이는 것만) — 칸 · 미리 읽기는 새 화면 몫만 남긴다.
        self._setters = {}
        self._q_now, self._q_pre, self._q_film = [], [], []

    def want(self, path: Path, px: int, setter: Optional[Callable[[QImage], None]], *,
             pre: bool = False, film: bool = False) -> None:
        key = (str(path), px)
        img = self._images.get(key)
        if img is not None:
            self._images.move_to_end(key)
            if setter is not None:
                setter(img)
            return
        if setter is not None:
            self._setters.setdefault(key, []).append(setter)
        q = self._q_film if film else (self._q_pre if pre else self._q_now)
        if key not in self._q_now and key not in self._q_pre and key not in self._q_film:
            q.append(key)
        elif not pre and not film and key in self._q_pre:     # 미리 읽기로 걸었던 것이 지금 보이면 앞으로
            self._q_pre.remove(key)
            self._q_now.append(key)

    def _flush_thumbs(self) -> None:
        q = self._q_now + self._q_pre + self._q_film     # 지금 칸 → 앞뒤 Defect → 아래 줄
        self._q_now, self._q_pre, self._q_film = [], [], []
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
    def _excel_units(self) -> List[TM.Unit]:
        """엑셀 열 — 보이는 칸을 화면 순서로.  방금 더해 표가 아직 없는 칸(화면 몫 단위에 아직 없다)도 넣는다."""
        sess = self._session
        keys = {u.key for u in sess.units} | self._pending | self._halted
        return [u for u in self._units
                if u.key in keys and (u.key == sess.base_unit.key or u.key not in self._hidden)]

    def build_sheet(self) -> Optional[TX.Sheet]:
        """담은 결함 → 엑셀 데이터(보이는 칸 순서 · 고른 후보 · 상태, 거리는 적지 않는다)."""
        sess = self._session
        if sess is None or not self._basket:
            return None
        unread = self._pending | self._halted                # 표가 아직 없는 칸 — 짝이 없는지 모른다
        units = self._excel_units()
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
                    cells.append(TX.Cell(None, _KO.TM_EXCEL_ST_UNREAD if u.key in unread else _KO.TM_EXCEL_ST_NONE))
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
            if obj is self.cards_scroll.viewport() and self._result is not None and self._last_cols != self._cols():
                self._relayout_timer.start()
            elif obj is self.film.viewport():
                self._film_timer.start()
        return super().eventFilter(obj, ev)

    def keyPressEvent(self, e):         # noqa: N802
        if e.key() == Qt.Key.Key_Escape and self._prep is not None:
            self._cancel()
            e.accept()
            return
        super().keyPressEvent(e)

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
        for th in (self._prep, *self._thumb_jobs):
            if th is not None:
                th.requestInterruption()
        super().done(r)
