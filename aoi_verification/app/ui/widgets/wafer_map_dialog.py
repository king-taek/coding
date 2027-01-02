"""Wafer map 시트 — 두 입구, 한 화면.

* **셋업 단계**(``WaferMapDialog(parent)``): 폴더를 고른다.  **슬롯 폴더**(사진이 바로
  든 폴더)면 그 웨이퍼 하나, **LOT 폴더**(슬롯 폴더들이 든 폴더)면 전체 슬롯을 한 맵에
  합산하고 ‘슬롯 선택…’ 으로 일부만 본다(진행 범위의 슬롯 선택 팝업과 같은 창).
  **사진(1장 또는 여러 장)을 창에 끌어다 놓으면** 그 결함들만 볼 수 있다 — 놓은
  사진의 폴더에서 웨이퍼 기하를 읽으므로 원·격자는 그대로다(여러 폴더면 첫 사진 것).
  매칭 전이라 점은 한 색(결함)이다.
  고른 사진 맵이 떠 있을 때 사진을 더 넣으면 **'현재 map 에 추가 / 새로 그리기'** 를 묻는다
  (사용자 요청 2026-11-24).  추가는 옛 목록 + 새 목록을 **한꺼번에 놓은 것과 똑같이**
  다시 계산한다(옛 사진이 앞 — 원·격자 기준 폴더가 그대로).  그 계산으로 먼저 넣은 사진의
  col / row · 위치가 바뀌면(예: 함께 넣은 폴더 때문에 좌표 프레임이 바뀜) 알린다.
  흑백 Scan 사진(``X.Y.t.N.jpeg``)을 넣으면 **그 안에 든 Defect 들**을 찍는다 — 사진 정보
  화면과 같은 계산(:func:`scan_image.defects_in` — 정보파일 + Surface.flt)이다.  Color 사진 없이
  Scan 사진만 든 폴더도 그 Scan 들로 폴더 맵을 그린다(사용자 요청 2026-12-08).
* **결과 단계**(``WaferMapDialog(parent, result=...)``): 슬롯을 고르면 기준/검증 맵을
  나란히, '전체' 를 고르면 LOT 의 모든 슬롯을 한 맵에 합산한다.  점은 매치됨/미매치.

맵 만들기는 **폴더 판정·사진 목록부터** 워커 스레드(:class:`_MapBuild`)가 한다 — NAS
에서는 폴더 열거만으로도 초 단위라, 폴더를 고른 **그 순간** 오버레이가 떠서 지금 무슨
일을 하는지("폴더 탐색 중" → "좌표 읽는 중") 말한다.
진행은 시그널로 :class:`LoadingOverlay` 에 전달한다(CLAUDE.md 로딩 계약).
점은 **먼저** 보이고, 썸네일 선로딩은 그 뒤 백그라운드에서 사진이 :data:`PREWARM_MAX` 장 이하일 때만 한다
(그 이상이면 마우스를 올릴 때 만든다).

폴더 맵은 점마다 레시피 · Zone · 사진 종류를 안다(:func:`folder_map` · :mod:`coords.map_facets`, 현택님 2026-12-31
'C안. 작은 맵을 누르기'): 레시피가 둘 이상이거나 Zone 을 알면 원 왼쪽에 작은 맵(:class:`_MiniMaps`)이, 컬러 사진이 없는 Defect 가
있으면 범례 자리에 사진 종류 칩이 나온다.  누르면 그것만 남고 다시 누르면 풀린다.  [사진 없음] 을 고르면 [번호 복사] 가 나온다.
고르는 것은 보기일 뿐이다 — 경고 띠 · 좌표 계산은 늘 맵 전체로 한다.

맵을 마우스 오른쪽으로 끌면 그 안의 Defect 사진이 원 옆 빈 곳에 뜬다(:class:`_PhotoStrip`,
현택님 2026-12-31 'B안. 묶어서 사진 보기').  맵 크기와 자리는 그대로다.  Esc 나 빈 곳을 누르면 풀린다.

점을 **더블클릭**하면 :class:`ImageInfoDialog` 로 그 사진의 상세 수치를 본다(같은
생산자 — 엑셀과 수치가 어긋나지 않는다).

보기 옵션은 **화면 전용**이다 — 엑셀에 들어가는 맵 그림은 기본값(노치 아래·점 표시)
으로 고정이라 결과 파일이 볼 때마다 달라지지 않는다(사용자 결정).

* ‘die 색칠’ — 두 단계 모두.  점 대신 결함이 든 die 칸을 **그 칸 결함 점과 같은
  색**으로 칠한다 — 셋업 단계는 결함 색 하나, 결과 단계는 매치됨/미매치.
* ‘미매치 우선’ — 결과 단계에서 **die 색칠을 켰을 때만** 보인다(사용자 요청).  한 칸에
  매치·미매치가 섞이면 켜짐(기본) = 미매치 색(위험을 가리지 않는다), 꺼짐 = 매치됨 색.
  셋업 단계는 매칭 전이라 섞일 일이 없어 두지 않는다.
* ‘노치: …’ — 두 단계 모두.  누를 때마다 90°씩 돌려 노치 방향을 맞춘다.
* 결과 단계에서는 두 옵션 모두 기준·검증 두 맵에 **함께** 걸린다(같은 눈으로 봐야
  비교가 된다).
* ‘전체화면’ — 두 단계 모두.  주변 표시(설명·버튼줄·제목·범례·시트 제목줄)를 감춰
  맵만 남기고, **메인 창**도 전체화면으로 바꾼다.  맵이 둘이면 둘 다 나란히 커진다
  (비교가 목적이므로 — 사용자 결정).  나가기는 ESC 와 떠 있는 버튼.
  ⚠ 시트 자신에게 ``showFullScreen()`` 을 걸어 봐야 소용없다 — 자식 위젯에는 통하지
  않는다(``widgets/window_controls`` 의 실측 기록).  그래서 '맵만 남기기'(여기)와
  '창 키우기'(메인 창)를 나눠서 한다.  내가 바꾼 창만 되돌린다 — 사용자가 이미 F11
  로 전체화면을 쓰고 있었다면 나갈 때 그 상태를 빼앗지 않는다.
"""

from __future__ import annotations

import logging
import os
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from pathlib import Path
from typing import Optional

from PyQt6.QtCore import QObject, QPointF, QRect, QRectF, Qt, QThread, pyqtSignal
from PyQt6.QtGui import QBrush, QColor, QIcon, QImage, QKeySequence, QPainter, QPen, QPixmap, QShortcut
from PyQt6.QtWidgets import (QComboBox, QDialog, QFrame, QApplication, QHBoxLayout, QLabel, QPushButton, QScrollArea,
                             QSizePolicy, QVBoxLayout, QWidget)

from ..folder_picker import SCAN_FOLDER, FolderPicker, start_for_scan_folder
from ... import i18n
from ...config import CONFIG
from ...coords import map_facets as mf, resolve_batch
from ...coords.wafer_map import (ALL_SLOTS_KEY, FLT_KEY_PREFIX, MapData, SOURCE_ASSUMED,
                                 build_map, is_high_risk, slot_maps, warning_reasons)
from ...models.result import FinalResult
from ...models.lot_info import wafer_name
from ...models.slot import _enum_slot_dirs, _list_images, _looks_like_lot, list_slot_dirs, wafer_title
from ...utils import image_io, nas_wait
from ..input_mode import QuietFocusButton, ring_visible
from .. import motion, theme
from ..drop_overlay import DropTarget
from ..deferred import call_later
from ..detached import BgCall, start_detached
from ..drop_paths import guess_kinds, install_paste, split_paths
from ..thread_pools import thread_pool
from . import sheet_host as sheets
from . import photo_menu
from .loading_overlay import LoadingOverlay
from .neon_button import NeonButton
from .photo_tile import PhotoClicks, fit
from .tool_open_save import EmptyOpen, bind_open_key, remember_folder
from .no_wheel_slider import NoWheelSlider
from .wafer_map_view import DOT_R, DOT_R_MAX, DOT_R_MIN, WaferMapView, _colors, count_text, dot_style, render_mini
from .window_controls import set_window_fullscreen
from .check_box import CheckBox

_LOG = logging.getLogger("aoi.ui")
# 맵 만들기가 예외로 끝났다는 표식 — `done` 시그널의 ``extra`` 자리로 실어 보내, 다이얼로그가
# '사진 없음' 이 아니라 오류 안내를 띄우게 한다.
_BUILD_FAILED = object()

# 페이지가 닫혀도 돌던 스레드가 수명을 다 살게 붙들어 둔다(setup_page 의 패턴).
_LIVE_BUILDS: set = set()
# 썸네일 선로딩 상한(장).  넘으면 선로딩을 건너뛴다 — 사용자 결정.
PREWARM_MAX = 500


def _coord_progress(report):
    """``resolve_batch`` 의 ``progress(done, total)`` → 오버레이 결정형 보고."""
    return lambda done, total: report(i18n.KO.WAFER_MAP_LOADING_COORDS, done, total)


class _BuildStopped(Exception):
    """[중지] — 워커의 ``report`` 가 던져 계산을 그 자리에서 끝낸다(아래 :class:`_MapBuild`)."""


class _MapBuild(QThread):
    """좌표 → MapData 계산 + 썸네일 선로딩.  ``token`` 으로 늦은 결과를 버린다."""

    class _Signals(QObject):
        progress = pyqtSignal(int, int, int, str)      # token, done, total, msg
        done = pyqtSignal(int, object, object, object)  # token, left, right|None, extra

    def __init__(self, token: int, job) -> None:
        """``job(report)`` 는 ``(left: MapData, right: MapData | None, extra)`` 를
        돌려준다(폴더 훑기 + 좌표 계산).  ``report(msg, done=0, total=0)`` 로 단계·진행을
        알린다(``total>0`` 이면 결정형).  썸네일은
        그 결과의 점 전부에 대해 **맵을 보인 뒤** 여기서 만든다(:data:`PREWARM_MAX` 이하일 때)."""
        super().__init__()
        self._token = token
        self._job = job
        self.signals = self._Signals()
        _LIVE_BUILDS.add(self)
        self.finished.connect(lambda: _LIVE_BUILDS.discard(self))

    def run(self) -> None:      # type: ignore[override]
        t = self._token
        def report(msg, done=0, total=0):
            # ★ [중지] 를 계산 안에서도 본다 — 예전엔 화면만 멈추고 폴더 훑기 · 좌표 계산은 끝까지
            #   돌았다(PR #260 자동 리뷰).  단계가 바뀔 때와 ``resolve_batch`` 가 50장마다 부르는 진행
            #   보고가 곧 확인 지점이라, 멈춘 뒤 많아야 50장까지만 더 읽는다.
            if self.isInterruptionRequested():
                raise _BuildStopped
            self.signals.progress.emit(t, done, total, msg)
        extra = None
        try:
            left, right, extra = self._job(report)
        except _BuildStopped:
            return              # 결과도 썸네일도 만들지 않는다 — 창은 이미 '멈췄습니다' 를 보인다
        except Exception:
            # ★ 삼키지 않는다 — 예전엔 빈 맵만 돌려줘 화면이 "사진이 없습니다" 라고 거짓말을 했다.
            _LOG.exception("Wafer map 만들기 실패")
            left, right, extra = MapData(None, (), ()), None, _BUILD_FAILED
        # 점을 **먼저** 보인다 — 썸네일은 그 뒤 백그라운드에서 만든다(사용자 요청 2026-12-13).  예전엔 500장 이하일 때
        # 썸네일을 다 만든 뒤에야 맵이 떴다.  못 만든 것은 점에 마우스를 올릴 때 일꾼이 만든다(wafer_map_view._show_tip).
        self.signals.done.emit(t, left, right, extra)
        if extra is _BUILD_FAILED:
            return
        paths = [p.path for p in left.points if p.has_photo]
        if right is not None:
            paths += [p.path for p in right.points]
        if len(paths) > PREWARM_MAX:
            return
        for path in paths:
            if self.isInterruptionRequested():
                return
            try:
                image_io.get_map_thumb_path(path)
            except Exception:       # noqa: BLE001 — 못 만든 사진은 건너뛴다(점을 올리면 다시 시도)
                pass


MINI_PX = 72           # 작은 맵 한 변(빈 곳이 좁으면 MINI_MIN_PX 까지 줄어든다)
MINI_W = 120           # 작은 맵 칸 폭 — 원보다 넓게 두어 이름이 잘리지 않게
MINI_MIN_PX = 48
MINI_GAP = 6
MINI_EDGE = 12
PICK_PX = 132          # 고른 Defect 사진 한 변
PICK_GAP = 4
PICK_PAGE = 60         # 한 번에 만드는 사진 수 — 서버에서 읽으므로 나머지는 [더 보기]
_PICK_TOP = 16         # 사진 줄 위 여백
_PICK_TOP_FULL = 64    # 전체화면 — 오른쪽 위 [전체화면 나가기] 아래부터


class _PickTile(PhotoClicks, QFrame):
    """고른 Defect 사진 한 칸 — 왼쪽 아래 (col, row), 가리키면 테두리."""

    entered = pyqtSignal(object)            # MapPoint
    opened = pyqtSignal(object)             # Path — 흑백 Scan 조각을 두 번 눌렀다(점을 두 번 누른 것과 같다)

    def __init__(self, point, parent=None) -> None:
        super().__init__(parent)
        self.point = point
        self.setFixedSize(PICK_PX, PICK_PX)
        self.pic = QLabel(self)
        self.pic.setProperty("role", "tilePic")
        self.pic.setGeometry(0, 0, PICK_PX, PICK_PX)
        self.pic.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.cap = QLabel("" if point.col is None else i18n.KO.WAFER_MAP_PICKED_POS_FMT.format(
            col=point.col, row=point.row), self)
        self.cap.setProperty("role", "tmCap")
        self.cap.setVisible(point.col is not None)
        self.cap.ensurePolished()
        self.cap.adjustSize()
        self.ring = QFrame(self)
        self.ring.setProperty("role", "tileRing")
        self.ring.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self.ring.hide()
        self._frame(PICK_PX, PICK_PX)
        self.init_clicks()

    def _frame(self, w: int, h: int) -> None:
        """글과 테두리를 사진(칸 가운데의 ``w``×``h``)에 맞춘다."""
        x, y = (PICK_PX - w) // 2, (PICK_PX - h) // 2
        self.ring.setGeometry(x, y, w, h)
        self.cap.move(x, y + h - self.cap.height())

    def set_image(self, img: QImage) -> None:
        pm = fit(QPixmap.fromImage(img), PICK_PX, PICK_PX, self.devicePixelRatioF())
        self.pic.setPixmap(pm)
        size = pm.deviceIndependentSize().toSize()
        self._frame(size.width(), size.height())

    def photo_path(self):
        return self.point.path

    def on_view(self) -> None:
        if mf.shot_of(self.point) == mf.GRAY:
            self.opened.emit(self.point.path)       # 크게 볼 컬러 사진이 없다 — 그 Defect 가 든 Scan 을 연다
        else:
            super().on_view()

    def _on_context_menu(self, pos) -> None:
        if mf.shot_of(self.point) != mf.GRAY:
            super()._on_context_menu(pos)

    def enterEvent(self, event):            # noqa: N802
        self.entered.emit(self.point)
        super().enterEvent(event)


class _PhotoStrip(QScrollArea):
    """네모로 고른 Defect 의 사진 두 줄 — 맵 위에 떠 있고 맵의 크기 · 자리는 건드리지 않는다.

    원 오른쪽 빈 곳에 두 칸이 들어가면 두 줄, 모자라면(두 맵을 나란히 볼 때 등) 한 줄이다.  그래도 맵에 걸리면
    고른 점을 덜 가리는 쪽(왼쪽 · 오른쪽)에 선다.  사진은 맵 툴팁과 같은 저화질 캐시를 일꾼이 읽는다."""

    counted = pyqtSignal(int)               # 고른 것 중 사진이 없는 Defect 수
    _found = pyqtSignal(int, object, int)   # 세대, 사진이 있는 점들, 없는 수 — 일꾼 → 화면
    _loaded = pyqtSignal(int, object, QImage)

    def __init__(self, view: WaferMapView) -> None:
        super().__init__(view)
        self._view = view
        self._gen = 0
        self._points: list = []             # 사진이 있는 고른 점
        self._missing = 0
        self._tiles: dict = {}              # 사진 경로 → 칸
        self._spots: Optional[list] = None  # 고른 점들의 화면 자리
        self._names: dict = {}              # 폴더 → 파일 이름들(이 맵 동안)
        self._cols = 2
        self.top = _PICK_TOP
        self.keep_right = False
        self._pool = None
        self.setObjectName("mapPick")
        self.setFrameShape(QFrame.Shape.NoFrame)
        self.setStyleSheet(f"QScrollArea#mapPick, QScrollArea#mapPick > QWidget > QWidget"
                           f"{{background: {theme.PANEL}; border: none;}}"          # 맵 바탕과 같은 색
                           f"QScrollArea#mapPick[over=\"true\"]{{border: 1px solid {theme.LINE_STRONG};}}")
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setCursor(Qt.CursorShape.ArrowCursor)
        self._host = QWidget()
        self.setWidget(self._host)
        self.more_btn = NeonButton("", role="ghost", parent=self._host)
        self.more_btn.setAutoDefault(False)
        self.more_btn.clicked.connect(self._add_page)
        self._found.connect(self._on_found)
        self._loaded.connect(self._on_loaded)
        view.hovered.connect(self._on_hovered)
        view.resized.connect(self.place)
        self.hide()

    # ------------------------------------------------------------------
    def forget(self) -> None:
        """맵이 바뀌었다 — 폴더에 있던 파일 이름을 다시 읽는다."""
        self._names = {}

    def clear(self) -> None:
        self._gen += 1                      # 줄 선 읽기는 버린다
        self._spots = None
        self.hide()
        for t in self._tiles.values():
            t.deleteLater()
        self._tiles = {}
        self._points = []

    def show_points(self, points: tuple) -> None:
        """고른 점들 — 사진이 없는 것은 칸을 만들지 않고 수만 센다."""
        self.clear()
        self.verticalScrollBar().setValue(0)
        have = [p for p in points if _has_picture(p)]
        self._missing = len(points) - len(have)
        self.counted.emit(self._missing)
        if have:
            if self._pool is None:
                self._pool = thread_pool(4, "map-pick")
            self._pool.submit(self._find, self._gen, have)

    def _find(self, gen: int, points: list) -> None:
        """일꾼 — 사진 파일이 정말 있는 점만 폴더마다 알린다.

        정보파일의 Defect 는 사진 파일이 없어도 점이 있다(Scan 만 든 폴더).  폴더를 한 번만 훑고, 못 읽은 폴더는
        '없음' 이라고 하지 않는다."""
        by_folder: dict = {}
        for p in points:
            by_folder.setdefault(p.path.parent, []).append(p)
        for folder, pts in by_folder.items():
            if gen != self._gen:
                return
            names = self._names.get(folder)
            if names is None:
                try:
                    names = self._names[folder] = {n.lower() for n in os.listdir(folder)}
                except OSError:
                    _LOG.warning("Defect Map 사진 폴더를 읽지 못함: %s", folder)
            have = pts if names is None else [p for p in pts if p.path.name.lower() in names or mf.shot_of(p) == mf.GRAY]
            try:
                self._found.emit(gen, have, len(pts) - len(have))
            except RuntimeError:            # 창이 먼저 닫혔다
                return

    def _on_found(self, gen: int, points: list, missing: int) -> None:
        if gen != self._gen:
            return
        self._points += points
        if missing:
            self._missing += missing
            self.counted.emit(self._missing)
        room = PICK_PAGE - len(self._tiles)
        if room <= 0:
            self._lay()                     # [더 보기] 수만 늘었다
        elif self._tiles:
            self._add(room)
        else:                               # 처음 뜨는 순간 — 맵 위에 툭 얹히지 않게
            motion.swap_over(self._view, lambda: self._add(room))

    def _add_page(self) -> None:
        self._add(PICK_PAGE)

    def _add(self, n: int) -> None:
        at = len(self._tiles)
        for p in self._points[at:at + n]:
            t = _PickTile(p, self._host)
            t.entered.connect(self._on_entered)
            t.opened.connect(self._view.point_activated)
            t.show()
            self._tiles[p.path] = t
            self._pool.submit(self._load, self._gen, p)
        self._lay()

    def _load(self, gen: int, p) -> None:
        """일꾼 — 툴팁과 같은 저화질 캐시(:func:`image_io.get_map_thumb_path`), 흑백 Scan 만 있으면 그 조각."""
        if gen != self._gen:
            return
        path = p.path
        try:
            if mf.shot_of(p) == mf.GRAY:
                img = QImage.fromData(mf.gray_thumb(path, PICK_PX) or b"")
            else:
                img = QImage(str(image_io.get_map_thumb_path(path)))
        except Exception:                   # noqa: BLE001 — 못 읽은 사진은 빈 칸으로 남는다
            _LOG.debug("Defect Map 사진 읽기 실패: %s", path, exc_info=True)
            return
        try:
            self._loaded.emit(gen, path, img)
        except RuntimeError:
            pass

    def _on_loaded(self, gen: int, path: Path, img: QImage) -> None:
        t = self._tiles.get(path)
        if gen == self._gen and t is not None and not img.isNull():
            t.set_image(img)

    # ------------------------------------------------------------------
    def place(self) -> None:
        self._spots = None                  # 맵 크기가 바뀌었다
        if self._tiles:
            self._lay()

    def _lay(self) -> None:
        """칸을 깔고, 맵 안에서 설 자리를 정한다."""
        if not self._tiles:
            return
        v, step = self._view, PICK_PX + PICK_GAP
        bar = self.verticalScrollBar().sizeHint().width() + PICK_GAP
        free = v.width() / 2 - min(v.width(), v.height()) * 0.46        # 원(원래 크기) 옆 빈 폭
        self._cols = 2 if free >= 2 * step + bar else 1
        for i, t in enumerate(self._tiles.values()):
            t.move(i % self._cols * step, i // self._cols * step)
        rows = -(-len(self._tiles) // self._cols)
        inner_w, inner_h = self._cols * step - PICK_GAP, rows * step - PICK_GAP
        left = len(self._points) - len(self._tiles)
        self.more_btn.setVisible(left > 0)
        if left > 0:
            self.more_btn.setText(i18n.KO.WAFER_MAP_PICKED_MORE_FMT.format(n=min(PICK_PAGE, left)))
            self.more_btn.setGeometry(0, rows * step, inner_w, self.more_btn.sizeHint().height())
            inner_h = self.more_btn.geometry().bottom() + 1
        self._host.setFixedSize(inner_w, inner_h)
        over = free < inner_w + bar                                     # 맵 위에 얹힌다 — 둘레에 선을 둔다
        pad = 5 if over else 0
        if over != bool(self.property("over")):
            self.setProperty("over", over)
            self.style().unpolish(self)
            self.style().polish(self)
            self.setViewportMargins(pad, pad, pad, pad)
        fits = max(1, (v.height() - self.top - 8 - 2 * pad + PICK_GAP) // step)      # 온전한 줄만 보인다
        w, h = inner_w + bar + 2 * pad, min(inner_h, fits * step - PICK_GAP) + 2 * pad
        if self._spots is None:             # 폴더 답이 올 때마다 고른 점 수만 개를 다시 재지 않는다
            self._spots = [v.point_px(p) for p in v.picked_points()]
        spots = self._spots
        right = QRect(v.width() - w - PICK_GAP, self.top, w, h)
        other = QRect(PICK_GAP, self.top, w, h)
        hidden = [sum(r.contains(q.toPoint()) for q in spots) for r in (right, other)]
        if self.keep_right:                 # 왼쪽엔 작은 맵이 서 있다
            hidden[1] = hidden[0] + 1
        self.setGeometry(right if hidden[0] <= hidden[1] else other)
        self.show()
        self.raise_()

    def light(self, p, scroll: bool = False) -> None:
        """그 점의 사진에 테두리 — ``scroll`` 이면 보이는 자리까지 굴린다."""
        for path, t in self._tiles.items():
            on = p is not None and path == p.path
            t.ring.setVisible(on)
            if on and scroll:
                bar = self.verticalScrollBar()
                top = min(t.y(), max(bar.value(), t.y() + PICK_PX - self.viewport().height()))
                motion.animate_scroll(bar, top)

    def _on_hovered(self, p) -> None:
        self.light(p, scroll=True)

    def _on_entered(self, p) -> None:
        self.light(p)
        self._view.set_hot(p)

    def leaveEvent(self, event):            # noqa: N802
        self.light(None)
        self._view.set_hot(None)
        super().leaveEvent(event)

    def wheelEvent(self, event):            # noqa: N802
        """한 칸에 한 줄 — 늘 온전한 줄이 보이게 맞춘다.  끝에서도 맵 확대로 넘기지 않는다."""
        steps, step = event.angleDelta().y() / 120.0, PICK_PX + PICK_GAP
        bar = self.verticalScrollBar()
        bar.setValue(round(bar.value() / step - steps) * step if abs(steps) >= 1
                     else round(bar.value() - steps * step))           # 터치패드는 손가락을 따라간다
        event.accept()

    def mousePressEvent(self, event):       # noqa: N802
        event.accept()                      # 사진 줄을 누른 것이 맵의 네모 · 풀기로 가지 않게

    mouseReleaseEvent = mouseDoubleClickEvent = mouseMoveEvent = mousePressEvent


class _MiniMap(QuietFocusButton):
    """작은 맵 하나 — 누르면 그 레시피(· Zone)만 크게 보인다."""

    told = pyqtSignal(str, str)             # 레시피, Zone

    def __init__(self, recipe: str, zone: str, label: str, xy, colors, parent=None) -> None:
        super().__init__(parent)
        self.colors = colors                # 점마다의 색 이름
        self.recipe, self.zone, self.label = recipe, zone, label
        self.xy, self.n = xy, len(xy)       # 평면 좌표 숫자판
        self.pic = QPixmap()
        self.setCheckable(True)
        self.setAutoDefault(False)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.clicked.connect(self._tell)
        self.setAccessibleName(f"{label} {self.n}")
        self.setToolTip(label)

    def _tell(self) -> None:
        self.told.emit(self.recipe, self.zone)

    def fit(self, w: int, px: int) -> None:
        self.setFixedSize(w, px + self.fontMetrics().height() + 14)

    def paintEvent(self, _event) -> None:   # noqa: N802
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        box = QRectF(self.rect()).adjusted(1, 1, -1, -1)
        focus = self.hasFocus() and ring_visible()
        p.setPen(QPen(QColor(theme.TOKENS["focus"] if focus else theme.ACCENT), 2) if focus or self.isChecked()
                 else QPen(Qt.PenStyle.NoPen))
        p.setBrush(QColor(theme.ELEV) if self.isChecked() else QColor(theme._mix(theme.PANEL, theme.INK, 0.11))
                   if self.underMouse() else QBrush(Qt.BrushStyle.NoBrush))
        p.drawRoundedRect(box, 8, 8)
        side = self.pic.deviceIndependentSize().width()
        p.drawPixmap(QPointF((self.width() - side) / 2, 5), self.pic)
        fm, n = self.fontMetrics(), f" {self.n:,}"
        name = fm.elidedText(self.label, Qt.TextElideMode.ElideMiddle, self.width() - 10 - fm.horizontalAdvance(n))
        x = (self.width() - fm.horizontalAdvance(name + n)) / 2
        y = self.height() - 6 - fm.descent()
        p.setPen(QColor(theme.INK))
        p.drawText(QPointF(x, y), name)
        p.setPen(QColor(theme.MUTE))
        p.drawText(QPointF(x + fm.horizontalAdvance(name), y), n)
        p.end()


class _MiniMaps(QScrollArea):
    """원 왼쪽 빈 곳의 작은 맵들 — 전체 · 레시피마다 하나, 고른 레시피 옆에 그 Zone 들(현택님 2026-12-31 'C안').

    맵 위에 떠 있어 맵의 크기 · 자리는 건드리지 않는다.  빈 곳이 좁으면 작은 맵이 줄어든다."""

    chosen = pyqtSignal(str, str)           # 레시피, Zone("" = 전체)

    def __init__(self, view: WaferMapView) -> None:
        super().__init__(view)
        self._view = view
        self._data: Optional[MapData] = None
        self._tree: list = []               # [(레시피, 수, [(Zone, 수), …]), …]
        self._recipe = self._zone = ""
        self._columns: list = []            # 지금 만든 단추 줄들
        self.setObjectName("miniMaps")
        self.setFrameShape(QFrame.Shape.NoFrame)
        self.setStyleSheet("QScrollArea#miniMaps, QScrollArea#miniMaps > QWidget > QWidget"
                           f"{{background: {theme.PANEL}; border: none;}}")
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setCursor(Qt.CursorShape.ArrowCursor)
        self._host = QWidget()
        self._zones_box = QFrame(self._host)
        self._zones_box.setStyleSheet(f"QFrame{{background: {theme.TOKENS['seg_fill']}; border-radius: 10px;}}"
                                      "QLabel{background: transparent;}")
        self._zones_head = QLabel("", self._zones_box)
        self._zones_head.setProperty("role", "colHead")
        self._zones_head.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.setWidget(self._host)
        view.resized.connect(self._lay)
        view.rotated.connect(self._lay)
        self.hide()

    # ------------------------------------------------------------------
    def has_choice(self) -> bool:
        return bool(self._tree)

    def set_map(self, data: Optional[MapData]) -> list:
        """맵이 바뀌었다 — 고를 것이 있으면(레시피가 둘 이상이거나 Zone 을 알면) 그 나무를, 없으면 빈 목록을 낸다."""
        tree = [] if data is None or data.frame is None else [
            (r, n, [(z or i18n.KO.WAFER_MAP_ZONE_UNKNOWN, k) for z, k in zones])
            for r, n, zones in mf.recipe_tree(data.points)]
        self._tree = tree if len(tree) > 1 or any(z for _r, _n, z in tree) else []
        self._data = data
        self._clear()
        if self._tree:
            import numpy as np
            pts = data.points
            self._xy = np.array([(p.x, p.y) for p in pts], float)
            # 큰 맵과 같은 색으로(현택님 2027-01-02).
            kind_of, brush = dot_style(_colors(), any(mf.shot_of(p) != mf.COLOR for p in pts), data.judged)
            self._color = np.array([brush[kind_of(p)].name() for p in pts])
            self._of = [np.array([getattr(p.facet, k) if p.facet else "" for p in pts], object) for k in ("recipe", "zone")]
        return self._tree

    def known(self, recipe: str, zone: str) -> tuple[str, str]:
        """그 이름이 이 맵에 있으면 그대로, 없으면 전체."""
        zones = {r: {z for z, _n in zs} for r, _n, zs in self._tree}
        if recipe not in zones:
            return "", ""
        if zone in zones[recipe]:
            return recipe, zone
        return (recipe, "") if len(zones) > 1 else ("", "")      # 레시피가 하나면 레시피만 고르는 칸이 없다

    def show_choice(self, recipe: str, zone: str) -> None:
        if not self._tree:
            return
        # 레시피가 하나뿐이면 고를 것은 Zone 뿐이다 — 그 Zone 들을 처음부터 편다.
        opened = recipe or (self._tree[0][0] if len(self._tree) == 1 else "")
        if not self._columns or opened != self._opened:
            self._fill(opened)
        self._recipe, self._zone = recipe, zone
        for b in self._buttons():
            b.setChecked((b.recipe, b.zone) == (recipe, zone))
        self._lay()

    def _buttons(self):
        return [b for col in self._columns for b in col]

    def _clear(self) -> None:
        for b in self._buttons():
            b.hide()
            b.deleteLater()
        self._columns, self._opened = [], ""

    def _fill(self, opened: str) -> None:
        self._clear()
        self._opened = opened
        recipe, zone = self._of
        first = [("", "", i18n.KO.WAFER_MAP_ALL_RECIPES, slice(None))]
        if len(self._tree) > 1:
            first += [(r, "", r, recipe == r) for r, _n, _z in self._tree]
        zones = next((z for r, _n, z in self._tree if r == opened), [])
        second = [(opened, z, z, (recipe == opened) & (zone == ("" if z == i18n.KO.WAFER_MAP_ZONE_UNKNOWN else z)))
                  for z, _n in zones]
        for items, host in ((first, self._host), (second, self._zones_box)):
            col = []
            for r, z, label, mine in items:
                b = _MiniMap(r, z, label, self._xy[mine], self._color[mine], host)
                b.told.connect(self._on_click)
                b.show()
                col.append(b)
            self._columns.append(col)

    def _on_click(self, recipe: str, zone: str) -> None:
        """누른 것만 — 이미 고른 Zone 을 다시 누르면 그 레시피로, 레시피를 다시 누르면 전체로."""
        if (recipe, zone) != (self._recipe, self._zone):
            self.chosen.emit(recipe, zone)
        elif zone and len(self._tree) > 1:
            self.chosen.emit(recipe, "")
        else:
            self.chosen.emit("", "")

    def _lay(self) -> None:
        """원 옆 빈 폭과 맵 높이에 맞는 크기로 줄을 세운다."""
        if not self._columns or self._data is None or self._data.frame is None:
            return
        v = self._view
        free = int(v.width() / 2 - min(v.width(), v.height()) * 0.46) - 2 * MINI_EDGE
        # 크기는 줄이 가장 긴 레시피에 맞춘다 — 레시피를 누를 때마다 작은 맵 크기가 바뀌지 않게.
        most = max((len(z) for _r, _n, z in self._tree), default=0)
        head = self._zones_head.sizeHint().height() + 8 if most else 0
        rows = max(len(self._columns[0]), most)
        text = self.fontMetrics().height() + 14 + MINI_GAP
        tall = v.height() - 2 * MINI_EDGE
        w = max(MINI_MIN_PX + 20, min(MINI_W, (free - MINI_GAP - 8) // 2))             # 이름이 잘리지 않게 폭은 빈 곳만 본다
        px = max(MINI_MIN_PX, min(MINI_PX, w - 20, (tall - head - 8) // rows - text))
        dpr, rot = self.devicePixelRatioF(), v.rotation()
        x = 0
        bottoms = []
        for i, col in enumerate(self._columns):
            y = 0 if i == 0 else head
            for b in col:
                b.fit(w, px)
                key = (px, dpr, rot)
                if getattr(b, "_key", None) != key:
                    b._key, b.pic = key, render_mini(self._data.frame.radius, b.xy, b.colors, px, dpr, rot)
                    b.update()
                b.move(0 if i == 0 else 4, y)
                y += b.height() + MINI_GAP
            if col:
                x += w + (MINI_GAP if i == 0 else 8)
                bottoms.append(y - MINI_GAP + (4 if i else 0))
        self._zones_box.setVisible(bool(self._columns[1]))
        if self._columns[1]:
            self._zones_head.setText(self._zones_head.fontMetrics().elidedText(
                i18n.KO.WAFER_MAP_ZONES_OF_FMT.format(recipe=self._opened), Qt.TextElideMode.ElideMiddle, w))
            self._zones_head.setGeometry(4, 4, w, head - 4)
            self._zones_box.setGeometry(w + MINI_GAP, 0, w + 8, bottoms[-1])
        self._host.resize(x, max(bottoms))
        over = max(bottoms) > tall
        self.setGeometry(MINI_EDGE, MINI_EDGE, x + (self.verticalScrollBar().sizeHint().width() + 2 if over else 0),
                         min(max(bottoms), tall))

    def wheelEvent(self, event):            # noqa: N802
        super().wheelEvent(event)
        event.accept()                      # 끝까지 굴려도 맵이 커지지 않게

    def mousePressEvent(self, event):       # noqa: N802
        event.accept()                      # 단추 사이를 누른 것이 맵의 네모 · 풀기로 가지 않게

    mouseReleaseEvent = mouseDoubleClickEvent = mouseMoveEvent = mousePressEvent


class _MapPanel(QWidget):
    """제목 + 맵 + 범례/카운트 한 벌."""

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(6)
        self.title = QLabel("", self)
        self.title.setProperty("role", "colHead")
        lay.addWidget(self.title)
        self.view = WaferMapView(self)
        self.view.setSizePolicy(QSizePolicy.Policy.Expanding,
                                QSizePolicy.Policy.Expanding)
        lay.addWidget(self.view, stretch=1)
        self.minis = _MiniMaps(self.view)
        self.minis.chosen.connect(self._on_mini)
        self.strip = _PhotoStrip(self.view)
        self.view.picked.connect(self._on_picked)
        self.strip.counted.connect(self._show_picked)
        self._n_picked = 0
        self._shown: tuple = (None, False)  # 지금 범례를 만든 (맵, 칩이 따로 있나)
        # 범례(왼쪽) + 결함 수(오른쪽) — 맵 **밖**에 둔다.  맵 그림 안에 쓰면 캡처에
        # 숫자가 박힌다(사용자 결정).  엑셀 그림만 그림 안에 찍는다(render_map_image).
        row = QHBoxLayout()
        row.setContentsMargins(0, 0, 0, 0)
        # 사진 종류 칩 — 컬러 사진이 없는 Defect 가 맵에 있을 때만, 있는 종류만 보인다(현택님 2026-12-31 'C안').
        self._full: Optional[MapData] = None      # 거르기 전 맵 — 고를 것(칩 · 작은 맵)이 있을 때만
        self._mixed = False                       # 컬러 사진이 없는 Defect 가 있다 — 점을 종류로 가른다
        self._shot = ""                           # 고른 사진 종류("" = 전부) — 다시 그려도 이어 간다(C5)
        self._recipe = self._zone = ""            # 고른 레시피 · Zone("" = 전체)
        self._chrome = True              # 전체화면에서 범례줄을 감췄나(감추면 칩도 숨는다)
        self._chips = QWidget(self)
        chips = QHBoxLayout(self._chips)
        chips.setContentsMargins(0, 0, 0, 0)
        chips.setSpacing(6)
        self.shot_chips = {shot: self._make_chip(shot) for shot in mf.SHOTS}
        for b in self.shot_chips.values():
            chips.addWidget(b)
        self._chips.hide()
        row.addWidget(self._chips)
        self._row = row
        self.legend = QLabel("", self)
        self.legend.setWordWrap(True)
        self.legend.setTextFormat(Qt.TextFormat.RichText)      # 색 점(●)이 없는 줄도 사이 띄움이 글자로 새지 않게
        row.addWidget(self.legend, stretch=1)
        self.copy_btn = NeonButton(i18n.KO.WAFER_MAP_COPY_NUMBERS, role="ghost", parent=self)
        self.copy_btn.setProperty("grade", "row")
        self.copy_btn.setAutoDefault(False)
        self.copy_btn.clicked.connect(self._copy_numbers)
        self.copy_btn.hide()
        row.addWidget(self.copy_btn)
        self.count = QLabel("", self)
        self.count.setAlignment(Qt.AlignmentFlag.AlignRight
                                | Qt.AlignmentFlag.AlignBottom)
        row.addWidget(self.count)
        lay.addLayout(row)

    def _make_chip(self, shot: str) -> QPushButton:
        b = QuietFocusButton(self)
        b.setIcon(_dot_icon(shot))
        b.setCheckable(True)
        b.setCursor(Qt.CursorShape.PointingHandCursor)
        b.setAutoDefault(False)
        b.setStyleSheet(
            f"QPushButton{{border:1px solid transparent;border-radius:14px;padding:5px 12px;"
            f"color:{theme.INK};background:{theme.TOKENS['seg_fill']};}}"
            f"QPushButton:hover{{background:{theme.TOKENS['ghost_fill_h']};}}"
            f"QPushButton:checked{{color:{theme.TOKENS['selected_ink']};background:{theme.TOKENS['selected_fill']};}}"
            f"QPushButton:focus{{border:2px solid {theme.TOKENS['focus']};padding:4px 11px;}}")
        b.clicked.connect(lambda _=False, s=shot: self.choose(shot="" if self._shot == s else s))
        return b

    def set_chrome_visible(self, visible: bool) -> None:
        """제목·범례를 감춘다/되돌린다 — 맵 전체화면에서 맵만 남기려고."""
        self.title.setVisible(visible)
        self.legend.setVisible(visible)
        self.count.setVisible(visible)
        self._chrome = visible
        self._chips.setVisible(visible and self._mixed)
        self.minis.setVisible(visible and self.minis.has_choice())
        self.strip.keep_right = visible and self.minis.has_choice()
        self.copy_btn.setVisible(visible and self._full is not None and self._shot in (mf.NONE, mf.UNSURE))
        self.strip.top = _PICK_TOP if visible else _PICK_TOP_FULL
        self.strip.place()

    def show_map(self, title: str, data: Optional[MapData]) -> None:
        self.title.setText(title)
        self.strip.forget()
        # 컬러 사진이 없는 Defect 가 있거나, 레시피가 둘 이상이거나 Zone 을 알 때만 고를 것이 나온다 — 없으면 예전 그대로.
        self._mixed = data is not None and any(mf.shot_of(p) != mf.COLOR for p in data.points)
        tree = self.minis.set_map(data)
        self._full = data if self._mixed or tree else None
        self._chips.setVisible(self._mixed and self._chrome)
        self.minis.setVisible(bool(tree) and self._chrome)
        self.strip.keep_right = bool(tree) and self._chrome         # 사진 줄이 왼쪽 작은 맵을 덮지 않게
        self.view.set_shot_mode(self._mixed)
        # 칩이 있는 줄은 높이를 [번호 복사] 에 맞춰 둔다 — 단추가 나올 때 줄이 커져 맵이 줄지 않게.
        self._chips.setMinimumHeight(self.copy_btn.sizeHint().height())
        self._row.setAlignment(self.count, Qt.AlignmentFlag.AlignVCenter if self._mixed else Qt.AlignmentFlag(0))
        if self._full is None:
            self._shot = self._recipe = self._zone = ""
        self._choose(keep_view=False)
        if self._full is None:
            self.view.set_data(data)
            self._shown = (data, False)
            self.legend.setText(self.legend_text(data))
            self.count.setText(count_text(data) if data is not None else "")
            self.copy_btn.hide()

    def _on_mini(self, recipe: str, zone: str) -> None:
        self.choose(recipe=recipe, zone=zone)

    def choose(self, *, recipe: Optional[str] = None, zone: str = "", shot: Optional[str] = None) -> None:
        """작은 맵(레시피 · Zone)이나 사진 종류를 골랐다 — 준 것만 바꾼다."""
        if recipe is not None:
            self._recipe, self._zone = recipe, zone
        if shot is not None:
            self._shot = shot
        motion.swap_over(self, self._choose)

    def _choose(self, keep_view: bool = True) -> None:
        """고른 레시피 · Zone · 사진 종류로 점을 거른다.  폴더를 바꿔 그 이름이나 종류가 없어졌으면 푼다."""
        full = self._full
        if full is None:
            return
        self._recipe, self._zone = self.minis.known(self._recipe, self._zone)
        here = full.points if not self._recipe else [p for p in full.points if self._recipe == (p.facet and p.facet.recipe)
                and (not self._zone or (p.facet.zone or i18n.KO.WAFER_MAP_ZONE_UNKNOWN) == self._zone)]
        counts = Counter(map(mf.shot_of, here))
        if not counts[self._shot] or not self._mixed:
            self._shot = ""
        for shot, b in self.shot_chips.items():
            b.setText(i18n.KO.WAFER_MAP_CHIP_FMT.format(label=i18n.KO.WAFER_MAP_SHOTS[shot], n=counts[shot]))
            b.setChecked(shot == self._shot)
            b.setVisible(counts[shot] > 0)
        points = tuple(p for p in here if self._shot in ("", mf.shot_of(p)))
        whole = not (self._recipe or self._zone or self._shot)
        shown = full if whole else replace(full, points=points, unplaced=())
        self.minis.show_choice(self._recipe, self._zone)
        self.view.set_data(shown, keep_view=keep_view)
        self._shown = (shown, self._mixed)
        self.legend.setText(self.legend_text(shown, chips=self._mixed))
        self.count.setText(count_text(shown))
        self._copy_reset()
        self.copy_btn.setVisible(self._chrome and self._shot in (mf.NONE, mf.UNSURE))

    def _copy_numbers(self) -> None:
        """보이는 Defect 의 번호를 클립보드로 — 엑셀에 그대로 붙는다(장비에서 그 자리를 찾을 때)."""
        def num(v) -> str:
            return "" if v is None else f"{v:.0f}"
        points = self._shown[0].points
        rows = [i18n.KO.WAFER_MAP_COPY_HEAD] + [
            (p.path.parent.name, p.facet.recipe if p.facet else "", p.facet.zone if p.facet else "",
             num(p.col), num(p.row), num(p.die_x), num(p.die_y)) for p in points]
        QApplication.clipboard().setText("\n".join("\t".join(r) for r in rows))
        self.copy_btn.setText(i18n.KO.WAFER_MAP_COPIED_FMT.format(n=len(points)))
        call_later(self, 1600, self._copy_reset)

    def _copy_reset(self) -> None:
        self.copy_btn.setText(i18n.KO.WAFER_MAP_COPY_NUMBERS)

    def _on_picked(self, points: tuple, final: bool) -> None:
        """네모로 골랐다(끄는 동안은 ``final`` 거짓 — 수만 따라간다).  빈 ``points`` 로 끝나면 풀린 것이다."""
        self._n_picked = len(points)
        if final and points:
            self.strip.show_points(points)
        else:
            self.strip.clear()
            self._show_picked(sum(not _has_picture(p) for p in points))

    def _show_picked(self, no_photo: int) -> None:
        """범례 줄에 '고른 Defect n개 · 사진 없음 m개' — 줄이 늘어 맵이 줄지 않게, 넘치면 뒤쪽 말부터 뺀다."""
        counts, notes = self._legend_parts(*self._shown)
        if not self._n_picked:
            self.legend.setText(_SEP.join(counts + notes))
            return
        mine = [i18n.KO.WAFER_MAP_PICKED_FMT.format(n=self._n_picked)]
        if no_photo:
            mine.append(i18n.KO.WAFER_MAP_PICKED_NO_PHOTO_FMT.format(n=no_photo))
        room = max(self.legend.height(), self.legend.fontMetrics().height())
        for parts in (counts + mine + notes, counts + mine, mine):
            self.legend.setText(_SEP.join(parts))
            if self.legend.heightForWidth(self.legend.width()) <= room:
                break

    @staticmethod
    def legend_text(data: Optional[MapData], chips: bool = False) -> str:
        """``chips`` = 사진 종류 칩이 따로 있다 — 점 종류·개수 칩은 거기 있으니 빼고 경고 문구만 남긴다."""
        counts, notes = _MapPanel._legend_parts(data, chips)
        return _SEP.join(counts + notes)

    @staticmethod
    def _legend_parts(data: Optional[MapData], chips: bool = False) -> tuple[list, list]:
        """범례를 (점 종류 · 수, 그 밖의 말)로 나눈 것."""
        if data is None:
            return [], []
        if data.frame is None:
            return [], [i18n.KO.WAFER_MAP_NO_FRAME] if data.unplaced else []
        parts, notes = [], []
        pts = data.points
        n_none = sum(p.matched is None for p in pts)
        if data.judged:
            parts.append(_chip(theme.PASS, i18n.KO.WAFER_MAP_LEGEND_MATCHED,
                               sum(p.matched is True for p in pts)))
            parts.append(_chip(theme.DANGER, i18n.KO.WAFER_MAP_LEGEND_UNMATCHED,
                               sum(p.matched is False for p in pts)))
            if n_none:
                parts.append(_chip(_colors()["other"].name(),
                                   i18n.KO.WAFER_MAP_LEGEND_OTHER, n_none))
        elif not chips and n_none:
            parts.append(_chip(theme.ACCENT, i18n.KO.WAFER_MAP_LEGEND_DEFECT, n_none))
        if data.unplaced:
            notes.append(i18n.KO.WAFER_MAP_UNPLACED_FMT.format(n=len(data.unplaced)))
        if data.frame.center_source == SOURCE_ASSUMED:
            notes.append(i18n.KO.WAFER_MAP_CENTER_ASSUMED)
        if data.frame.pitch_assumed:
            notes.append(i18n.KO.WAFER_MAP_PITCH_ASSUMED)
        if data.frame.pitch_x and data.frame.pitch_y and not data.frame.die_cells:
            notes.append(i18n.KO.WAFER_MAP_GRID_COMPUTED)
        return parts, notes


_SEP = " &nbsp;·&nbsp; "


def _has_picture(p) -> bool:
    """옆에 띄울 사진이 있는 점인가 — 컬러 사진이거나 흑백 Scan 조각."""
    return mf.shot_of(p) in (mf.COLOR, mf.GRAY)


def _dot_icon(shot: str) -> QIcon:
    """칩 앞의 점 — 맵의 점과 같은 색 · 모양."""
    pm = QPixmap(28, 28)
    pm.setDevicePixelRatio(2)
    pm.fill(Qt.GlobalColor.transparent)
    col = _colors()
    c = col[{mf.COLOR: "neutral", mf.NONE: "unmatched"}.get(shot, "gray")]
    p = QPainter(pm)
    p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    hollow = shot in (mf.NONE, mf.UNSURE)
    p.setPen(QPen(c, 2) if hollow else QPen(Qt.PenStyle.NoPen))
    p.setBrush(col["wafer"] if hollow else c)
    p.drawEllipse(QPointF(7, 7), 4.5 if hollow else 5.5, 4.5 if hollow else 5.5)
    p.end()
    return QIcon(pm)


def _chip(color: str, label: str, n: int) -> str:
    return (f"<span style='color:{color}'>●</span> {label} "
            f"{i18n.KO.WAFER_MAP_COUNT_FMT.format(n=n)}")


# Color 사진이 없는 Defect 의 맵 점 키(파일 아님 — 좌표는 :func:`map_coords` 가 낸다).  번호는 정보 화면의
# 'Surface.flt N번' 과 같은 1부터다.
FLT_KEY_FMT = FLT_KEY_PREFIX + "{n}"


def _flt_key(folder: Path, index: int) -> Path:
    return folder / FLT_KEY_FMT.format(n=index + 1)


def _expand(paths: list[Path], whole_folder: bool = False, folders=()):
    """``(점 키들, {Surface.flt 키: (폴더, 절대 XY)}, {점 키: (그 Defect 가 든 Scan, 고를 Defect)})``.

    ``whole_folder`` 면 Scan 이 든 폴더의 Defect 전부(:func:`scan_image.folder_spots`)를 마저 넣는다 — Scan 만 든
    폴더의 맵이 저장된 Scan 밖 Defect 를 빠뜨리지 않게.  그런 Defect 는 열 Scan 이 없다.
    ``folders`` = 사진 없이 기록만 있을 수 있는 폴더들.
    폴더에 Defect 가 있으면 Scan 마다 열지 않는다 — 열 Scan 은 :func:`find_owner` 가 점을 누를 때 찾는다."""
    from ...coords import ini_text, scan_image
    keys: list[Path] = []
    flt: dict = {}
    owner: dict = {}
    spots_by_folder: dict = {}
    no_spots: set = set()               # 목록을 **읽었는데** 비어 있는 폴더(못 읽은 폴더는 아니다)
    if whole_folder:
        # 폴더의 Defect 는 Surface.flt · 정보파일에서 한 번에 읽는다(파일 몇 개).  Scan 사진마다 열어 Defect 를 찾지 않는다 —
        # NAS 에서 3,680장에 98초 걸렸다(사용자 실측 2026-12-13).  어느 Scan 에 든 점인지는 더블클릭할 때 찾는다(:func:`find_owner`).
        for folder in dict.fromkeys([*(p.parent for p in paths), *folders]):
            try:
                for _ in range(2):              # 못 읽었으면 한 번 더 — '못 읽었다' 를 '비었다' 로 보지 않게
                    before = ini_text.read_failures()
                    spots = scan_image.folder_spots(folder)
                    read_ok = ini_text.read_failures() == before
                    if spots or read_ok:
                        break
                spots_by_folder[folder] = spots
                if not spots and read_ok:
                    no_spots.add(folder)
            except Exception:           # noqa: BLE001 — 못 읽으면 Scan 안 Defect 만(아래)
                _LOG.exception("폴더 Defect 목록을 읽지 못함: %s", folder)
                spots_by_folder[folder] = ()
    for p in paths:
        if scan_image.is_scan_name(p.name):
            if whole_folder and spots_by_folder.get(p.parent):
                continue                # 폴더 Defect 가 이미 있다 — 이 Scan 은 점이 아니다
            if whole_folder and p.parent in no_spots:
                # 폴더에 Defect 가 하나도 없으면 Scan 을 열어도 찾을 것이 없다(``defects_in`` 은 같은 목록을 쓴다).
                # 결과는 같고(그 Scan 은 '좌표 없음'), Scan 수천 장을 지도 전에 열지 않는다.
                keys.append(p)
                continue
            found = scan_image.defects_in(p)
            if found.ok and found.hits:
                for h in found.hits:
                    if h.path is not None:
                        key, focus = h.path, h.path
                    else:
                        key, focus = _flt_key(p.parent, h.flt), h.flt
                        flt.setdefault(key, (p.parent, h.xy))
                    owner.setdefault(key, (p, focus))
                    keys.append(key)
                continue
            if found.ok and whole_folder:
                continue                # Defect 없는 Scan — 폴더 Defect 는 아래에서 넣는다('좌표 없음' 으로 세지 않게)
        keys.append(p)
    for folder, spots in spots_by_folder.items():
        for sp in spots:
            if sp.path is not None:
                keys.append(sp.path)
            else:
                key = _flt_key(folder, sp.flt)
                flt.setdefault(key, (folder, sp.xy))
                keys.append(key)
    return list(dict.fromkeys(keys)), flt, owner


def find_owner(key: Path):
    """점 키 → ``(그 Defect 가 든 Scan, 고를 Defect)`` 또는 None.  Color 사진 파일이 없는 점을 눌렀을 때만 부른다.

    Surface.flt 키(``Surface.flt#N``)는 그 레코드의 좌표로, 정보파일에 있는 Defect 는 그 INI 좌표로
    :func:`scan_image.find_scan_near` 가 가까운 Scan 몇 장만 열어 찾는다.  파일 I/O 가 있으니 워커에서 부른다."""
    from ...coords import camtek_ini, surface_flt
    from ...coords import scan_image
    folder, name = key.parent, key.name
    if name.startswith(FLT_KEY_PREFIX):
        try:
            idx = int(name[len(FLT_KEY_PREFIX):]) - 1
            rec = surface_flt.load_folder(folder)[idx]
        except (ValueError, IndexError):
            return None
        cand, focus = scan_image.find_scan_near(folder, (rec.actual_x, rec.actual_y)), idx
    else:
        xy = camtek_ini.load_abs_folder(folder).get(key.stem.lower())
        cand, focus = (scan_image.find_scan_near(folder, xy) if xy else None), key
    return None if cand is None else (cand.path, focus)


def expand_scans(paths: list[Path]) -> list[Path]:
    """흑백 Scan 사진을 **그 안에 든 Defect** 들로 바꾼다(순서 유지 · 중복 한 번).

    Scan 은 INI 에 좌표 항목이 없어 그대로는 맵에 못 놓는다.  :func:`scan_image.defects_in`
    (사진 정보 화면과 같은 계산 — 값은 전부 그 폴더 파일)이 고른 Defect 를 넣는다 — Color 사진이 있는
    Defect 는 그 경로(점 좌표는 그 Color 사진과 **같은 생산자** ``resolve_batch``), Surface.flt 에만 있는
    Defect 는 :data:`FLT_KEY_FMT` 키(좌표는 :func:`map_coords`).
    Defect 를 못 찾은 Scan 은 그대로 둔다 — '좌표 없음' 으로 세어 사라지지 않게.
    디스크를 읽으므로 워커에서 부른다."""
    return _expand(paths)[0]


def map_coords(paths: list[Path], progress=None, *, whole_folder: bool = False, folders=()) -> tuple[dict, dict]:
    """사진들 → ``({점 키: DefectCoord | None}, {점 키: (Scan 사진, 고를 Defect)})`` — 맵 만들기의 한 입구.

    Scan 사진은 :func:`expand_scans` 로 펼친다.  Color 사진 키는 ``resolve_batch``(프레임 통일 포함) 그대로이고,
    Surface.flt 키는 :func:`camtek_ini.coord_at`(사진 INI 경로와 같은 die 계산 · 격자를 모르면 절대좌표)이다.
    두 번째 값은 점을 눌렀을 때 Color 사진 파일이 없으면 열 Scan 이다.  ``whole_folder`` = 폴더 맵(:func:`_expand`).
    디스크를 읽으므로 워커에서 부른다."""
    from ...coords import camtek_ini
    keys, flt, owner = _expand(list(paths), whole_folder, folders)
    coords = resolve_batch([k for k in keys if k not in flt], progress)
    for key, (folder, xy) in flt.items():
        coords[key] = camtek_ini.coord_at(folder, *xy)
    return {k: coords.get(k) for k in keys}, owner


def folder_map(folders: list[Path], report) -> tuple[MapData, dict]:
    """웨이퍼 폴더들 → ``(맵, 점 키 → 열 Scan)`` — 사진 목록 · 좌표 · 레시피 / Zone / 사진 종류 · 저장 상한까지.

    사진이 한 장도 없어도 Defect 기록(Surface.flt · 정보파일)이 있으면 그 자리로 그린다(현택님 2026-12-31).
    디스크를 읽으므로 워커에서 부른다."""
    from ...coords import surface_flt
    from ...threshold.preview import wafer_cap
    photos: list = []
    found: dict = {}
    with ThreadPoolExecutor(max_workers=8) as pool:
        # 폴더 여덟 곳을 함께 읽어 기억해 둔다 — 아래 계산은 그 기억에서 꺼내 쓰므로 값과 순서는 하나씩 읽은 것과 같다.
        jobs = [pool.submit(nas_wait.inherit(_read_ahead), f) for f in folders]
        try:
            for i, job in enumerate(jobs, 1):
                pics, kinds = job.result()
                photos += pics
                found.update(kinds)
                report(i18n.KO.WAFER_MAP_LOADING_COORDS, i, len(jobs)) if len(jobs) > 1 else None
        except BaseException:           # [중지] — 줄 선 폴더는 읽지 않는다
            pool.shutdown(wait=False, cancel_futures=True)
            raise
    report(i18n.KO.WAFER_MAP_LOADING_COORDS)
    coords, owner = map_coords(photos, _coord_progress(report), whole_folder=True, folders=folders)
    data = build_map(coords)
    try:
        found.update(mf.facets([p.path for p in data.points if p.path not in found], set(photos)))
    except Exception:           # noqa: BLE001 — 고르기만 없어진다.  맵은 그대로 보인다
        _LOG.exception("레시피 · Zone 을 읽지 못함")
        return data, owner
    caps = []
    for f in folders:
        cap = wafer_cap(f)
        if cap and len(surface_flt.load_folder(f)) >= cap:
            caps.append(cap)
    points = tuple(replace(p, facet=found[p.path], has_photo=found[p.path].shot == mf.COLOR) for p in data.points)
    return replace(data, points=points, cut_caps=tuple(caps)), owner


def _mark_scan_only(data: MapData, owner: dict) -> MapData:
    """끌어놓은 흑백 Scan 에서 펼친 Defect — 컬러 사진은 없어도 그 Scan 이 있으니 '흑백 사진만' 이다."""
    points = tuple(replace(p, facet=mf.Facet(shot=mf.GRAY), has_photo=False)
                   if p.path in owner and not (p.has_photo and p.path.is_file()) else p for p in data.points)
    return replace(data, points=points)


def _read_ahead(folder: Path) -> tuple[list[Path], dict]:
    """웨이퍼 폴더 하나의 ``(사진 목록, {점 키: 레시피 · Zone · 사진 종류})`` — 하면서 좌표 · 기록 · die 맵 파일을 읽어 기억시킨다."""
    from ...coords import resolve, scan_image
    from ...coords.wafer_map import _kind_of, frame_for_folder
    photos = _map_photos(folder)
    kinds: dict = {}
    try:
        spots = scan_image.folder_spots(folder)
        coord = resolve(photos[0]) if photos else None
        frame_for_folder(folder, "camtek" if coord is None else _kind_of(coord))
        kinds = mf.facets([_flt_key(folder, s.flt) if s.path is None else s.path for s in spots], set(photos))
    except Exception:           # noqa: BLE001 — 여기서 못 읽은 것은 본 계산이 다시 읽고 판단한다
        _LOG.debug("맵 파일을 미리 읽지 못함: %s", folder, exc_info=True)
    return photos, kinds


def _has_records(folder: Path) -> bool:
    """사진이 없어도 맵을 그릴 Defect 기록이 있나 — 폴더 훑기의 마지막 확인이라 파일 이름만 본다."""
    from ...coords import camtek_ini, surface_flt
    return surface_flt.has_flt(folder) or camtek_ini._find_ini(folder) is not None


def _scan_only(folder: Path) -> list[Path]:
    """Color 사진 없이 흑백 Scan 사진만 든 폴더의 Scan 들(이름순) — Scan 목록 파일이 있을 때만.  아니면 빈 목록."""
    from ...coords import scan_image
    try:
        if not (folder / scan_image.SCAN_LIST_NAME).is_file():
            return []
        with os.scandir(folder) as it:
            names = sorted((e.path for e in it if e.is_file() and CONFIG.is_image(e.name)
                            and scan_image.is_scan_name(e.name)), key=lambda x: os.path.basename(x).lower())
    except OSError:
        return []
    return [Path(n) for n in names]


def _map_photos(folder: Path) -> list[Path]:
    """폴더 맵에 넣을 사진 — 보통 사진(Color 등), 없으면 흑백 Scan 사진(그 안 Defect 로 펼친다, 사용자 요청 2026-12-08)."""
    return _list_images(folder) or _scan_only(folder)


def moved_points(before: dict, data: MapData, tol_um: float = 1.0) -> int:
    """먼저 찍혀 있던 사진 중 다시 계산한 맵에서 **번호·위치가 바뀐** 장 수.

    ``before`` = ``{path: (col, row, x, y)}``.  맵에서 빠진 사진도 바뀐 것으로 센다.
    평면 위치는 ``tol_um`` 까지 같다고 본다.  순수 — 헤드리스."""
    now = {p.path: p for p in data.points}
    n = 0
    for path, (col, row, x, y) in before.items():
        p = now.get(path)
        if (p is None or (p.col, p.row) != (col, row)
                or abs(p.x - x) > tol_um or abs(p.y - y) > tol_um):
            n += 1
    return n


def classify_folder(folder: Path) -> tuple[str, dict[str, Path]]:
    """``("slot", {})`` — 사진이 바로 든 폴더, ``("lot", {슬롯명: 경로})`` — 슬롯
    폴더들이 든 폴더, ``("empty", {})`` — 둘 다 아님.  Color 사진 없이 Scan 사진만 든 폴더도 사진이 든 폴더다
    (:func:`_map_photos`).  사진이 없고 Defect 기록만 있어도 웨이퍼 폴더다(:func:`_has_records`).  폴더를 읽는다 — 워커에서 부른다."""
    # 사진이 바로 들어 있어도 슬롯다운 하위 폴더가 둘 이상이면 LOT 이다 — KLA LOT 폴더 바로 안의
    # 안내 사진(REPORT.JPG) 때문에 폴더 전체를 슬롯 1개로 보던 것(2026-11-02 매칭 쪽 수정)을 여기도 맞춘다.
    if _map_photos(folder) and not _looks_like_lot(_enum_slot_dirs(folder)):
        return "slot", {}
    if _has_records(folder):
        return "slot", {}
    slots = {n: d for n, d in list_slot_dirs(folder).items() if _map_photos(d) or _has_records(d)}
    return ("lot", slots) if slots else ("empty", {})


class WaferMapDialog(DropTarget, QDialog):
    #: '맵만 보기' 를 켜고 끌 때 — 화면으로 끼워 쓰는 쪽(설정 화면)이 메뉴를 감춘다.
    fullscreen_changed = pyqtSignal(bool)

    def __init__(self, parent=None, *, result: Optional[FinalResult] = None,
                 folder: str = "") -> None:
        super().__init__(parent)
        self.setWindowTitle(i18n.KO.WAFER_MAP_TITLE)
        self._result = result
        self._folder: Optional[Path] = None
        self._folder_picker = FolderPicker(self, purpose=SCAN_FOLDER)
        self._folder_picker.picked.connect(self._on_folder_picked)
        self._images: list[Path] = []                 # 끌어놓은 사진만 볼 때
        self._scan_owner: dict = {}                   # 맵 점 키 → (Scan 사진, 고를 Defect) — Scan 에서 펼친 점
        self._pending_images: list[Path] = []         # 추가 / 새로 그리기를 물을 사진
        self._lot_slots: dict[str, Path] = {}         # LOT 폴더일 때만
        self._selected: Optional[set[str]] = None     # None = 전체
        self._rot = 0                                 # 노치 방향(90° 단위)
        self._fullscreen = False
        self._pitch_warned = False    # ⚠ 정보파일 없이 정한 번호 팝업 — 창마다 한 번
        self._win_state: dict = {}                    # 창을 되돌릴 때 쓸 원래 상태
        self._win_changed = False                     # 창을 **내가** 바꿨나
        self._token = 0
        self._build_thread: Optional[_MapBuild] = None
        self._owner_thread: Optional[QThread] = None  # 눌린 점의 Scan 을 찾는 중
        self._build()
        if result is None:      # 폴더를 고르기 전엔 가운데 큰 [폴더 선택] 하나(현택님 2026-11-24)
            self._empty_open = EmptyOpen(self, i18n.KO.WAFER_MAP_PICK_FOLDER, self._on_pick,
                                         i18n.KO.EMPTY_DROP_HINT, preview="map",
                                         open_recent=self.show_folder)
            self._empty_open.set_empty(not folder)
        self._loading = LoadingOverlay(self)
        self._loading.cancel_requested.connect(self._cancel_build)
        if result is not None:
            self._on_slot_changed()
        elif folder:
            self.show_folder(Path(folder))
        else:
            self._render_empty()

    # ------------------------------------------------------------------
    def _build(self) -> None:
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)
        root = self._body_lay = QVBoxLayout()
        root.setContentsMargins(16, 16, 16, 16)
        root.setSpacing(theme.PROFILE.section_gap // 2)

        # ★ 상단줄을 **위젯으로 싼다** — 전체화면에서 줄 하나를 통째로 감추려면
        #   레이아웃이 아니라 위젯이어야 한다(QHBoxLayout 에는 setVisible 이 없다).
        self._top_host = QFrame(self)              # S8 — 도구 머리줄 같은 틀
        self._top_host.setProperty("role", "ovHeader")
        self._top_host.setFixedHeight(56)
        top = QHBoxLayout(self._top_host)
        top.setContentsMargins(16, 0, 16, 0)
        top.setSpacing(8)
        if self._result is not None:
            cap = QLabel(i18n.KO.WAFER_MAP_SLOT_LABEL, self)
            cap.setProperty("role", "colHead")
            top.addWidget(cap)
            self.slot_combo = QComboBox(self)
            self.slot_combo.addItem(i18n.KO.WAFER_MAP_ALL_SLOTS, ALL_SLOTS_KEY)
            for name in sorted(self._result.slot_images):
                self.slot_combo.addItem(self._result.title(name), name)
            self.slot_combo.setMinimumWidth(220)
            # 머리줄 버튼과 같은 높이 — 공통 입력칸 높이(52px)를 이 칸만 푼다.
            self.slot_combo.setStyleSheet("QComboBox{min-height:0; padding-top:0; padding-bottom:0;}")
            self.slot_combo.setFixedHeight(theme.PROFILE.control_h)
            self.slot_combo.currentIndexChanged.connect(self._on_slot_changed)
            top.addWidget(self.slot_combo)
        else:
            self.pick_btn = NeonButton(i18n.KO.WAFER_MAP_PICK_FOLDER, role="ghost")
            self.pick_btn.setProperty("grade", "panel")
            self.pick_btn.clicked.connect(self._on_pick)
            bind_open_key(self, self._on_pick, self.pick_btn)  # S7 — 시트 모드엔 고르기 단추가 없어 달지 않는다
            self.pick_btn.setAutoDefault(False)
            top.addWidget(self.pick_btn)
            # LOT 폴더일 때만 보인다 — '일부 슬롯만 진행' 과 같은 팝업.
            self.slots_btn = NeonButton(i18n.KO.WAFER_MAP_PICK_SLOTS, role="ghost")
            self.slots_btn.clicked.connect(self._on_pick_slots)
            self.slots_btn.setAutoDefault(False)
            self.slots_btn.hide()
            top.addWidget(self.slots_btn)
            # 사진 보기는 버튼이 아니라 **끌어놓기**다(사용자 요청) — dropEvent.
            self.setAcceptDrops(True)
            install_paste(self, self._on_paths, self._on_no_path)
            self.folder_label = QLabel("", self)
            self.folder_label.setProperty("role", "muted")
            top.addWidget(self.folder_label, stretch=1)
        top.addStretch(1)
        self._add_view_options(top)
        for b in self._top_host.findChildren(NeonButton):
            b.setProperty("grade", "panel")        # 머리줄 버튼은 모두 32 px
        outer.addWidget(self._top_host)            # 다른 도구처럼 폭 가득
        outer.addLayout(root, 1)

        # 실제와 다르게 그려졌을 수 있는 맵 — 칸이 틀렸을 수 있을 때만 뜬다(map_warnings).
        self.warn_banner = QLabel("", self)
        self.warn_banner.setProperty("role", "hintWarn")
        self.warn_banner.setWordWrap(True)
        self.warn_banner.hide()
        root.addWidget(self.warn_banner)

        self.empty = QLabel(i18n.KO.WAFER_MAP_NO_FOLDER, self)
        self.empty.setProperty("role", "muted")
        self.empty.setWordWrap(True)
        root.addWidget(self.empty)

        # 폴더를 찾을 수 없을 때 — 가운데에 안내 · 경로 · [다른 폴더 선택]
        self.missing = QWidget(self)
        mlay = QVBoxLayout(self.missing)
        mlay.setSpacing(8)
        mlay.addStretch(1)
        self.missing_title = QLabel(i18n.KO.WAFER_MAP_FOLDER_MISSING, self.missing)
        self.missing_title.setProperty("role", "muted")
        self.missing_title.setAlignment(Qt.AlignmentFlag.AlignCenter)
        mlay.addWidget(self.missing_title)
        self.missing_path = QLabel("", self.missing)
        self.missing_path.setProperty("role", "monoMuted")
        self.missing_path.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.missing_path.setWordWrap(True)
        mlay.addWidget(self.missing_path)
        self.missing_btn = NeonButton(i18n.KO.WAFER_MAP_PICK_OTHER_FOLDER, role="primary")
        self.missing_btn.setAutoDefault(False)
        self.missing_btn.clicked.connect(self._on_pick)
        mlay.addWidget(self.missing_btn, alignment=Qt.AlignmentFlag.AlignCenter)
        mlay.addStretch(1)
        self.missing.hide()
        root.addWidget(self.missing, stretch=1)

        maps = QHBoxLayout()
        maps.setSpacing(theme.PROFILE.card_pad)
        self.left = _MapPanel(self)
        self.right = _MapPanel(self)
        maps.addWidget(self.left, stretch=1)
        self.rule = QFrame(self)
        self.rule.setProperty("role", "vrule")
        maps.addWidget(self.rule)
        maps.addWidget(self.right, stretch=1)
        root.addLayout(maps, stretch=1)

        # 맵 아래 상시 안내 — 맵은 재구성한 그림이라 판정 근거로 쓰지 않게(사용자 요청).
        self.disclaimer = QLabel(i18n.KO.WAFER_MAP_DISCLAIMER, self)
        self.disclaimer.setProperty("role", "warn")
        self.disclaimer.setWordWrap(True)
        self.disclaimer.hide()
        # 그 옆 한 줄 — 맵의 두 상호작용(끌어다 놓기 · 점 더블클릭)을 맵이 뜬 뒤에도 알린다(점검 F17).
        #   끌어다 놓기는 폴더 모드에서만 받으므로 결과 화면에서 연 맵은 '점 더블클릭' 만.
        self.map_hint = QLabel(i18n.KO.WAFER_MAP_HINT_FOLDER if self.acceptDrops()
                               else i18n.KO.WAFER_MAP_HINT_SHEET, self)
        self.map_hint.setProperty("role", "muted")
        self.map_hint.hide()
        foot = QHBoxLayout()
        foot.setSpacing(theme.PROFILE.card_pad)
        foot.addWidget(self.disclaimer, stretch=1)
        foot.addWidget(self.map_hint, 0, Qt.AlignmentFlag.AlignTop)
        root.addLayout(foot)
        # 네모로 고른 것을 Esc 로 푼다 — 고른 것이 있을 때만 켠다(없으면 Esc 는 지금처럼 전체화면 나가기 · 닫기).
        self._unpick_key = QShortcut(QKeySequence(Qt.Key.Key_Escape), self, self._clear_picks,
                                     context=Qt.ShortcutContext.WidgetWithChildrenShortcut)
        self._unpick_key.setEnabled(False)
        for panel in (self.left, self.right):
            panel.view.point_activated.connect(self._on_point)
            panel.view.picked.connect(self._sync_unpick_key)

        # 전체화면에서 유일하게 남는 나가기 버튼 — 레이아웃 밖에 **떠 있다**(맵 넓이를
        # 한 픽셀도 먹지 않게).  시트 제목줄의 ✕ 가 그때 감춰지므로 ESC 와 함께 이
        # 버튼이 나가기 경로다(sheet_host.set_chrome_visible 의 경고).
        self.exit_btn = NeonButton(i18n.KO.WAFER_MAP_FULLSCREEN_EXIT, role="ghost",
                                   parent=self)
        self.exit_btn.setAutoDefault(False)
        self.exit_btn.clicked.connect(lambda: self.set_fullscreen(False))
        self.exit_btn.hide()
        self.resize(1100, 720)
        self._set_view_enabled(False)           # 지도가 생기기 전에는 보기 옵션을 끈다

    def _set_foot_visible(self, on: bool) -> None:
        """맵 아래 '참고용' 안내와 그 옆 사용법 한 줄을 함께 켜고 끈다."""
        self.disclaimer.setVisible(on)
        self.map_hint.setVisible(on)

    def _add_view_options(self, top) -> None:
        """보기 옵션 — die 색칠 · 점 크기 · 노치 방향.  두 단계 모두, 두 맵에 **함께** 건다.

        켜기/끄기는 체크박스다(F10, 현택님 2026-11-24) — 누르는 버튼이면 눌린 상태가
        잘 안 보이고, 설정·결과 화면의 같은 일과 모양이 달랐다."""
        self.fill_btn = CheckBox(i18n.KO.WAFER_MAP_FILL_DIES, self)
        self.fill_btn.setToolTip(i18n.KO.WAFER_MAP_FILL_DIES_TIP)
        self.fill_btn.toggled.connect(self._on_fill_toggled)
        top.addWidget(self.fill_btn)
        # 결과 단계에서만, die 색칠이 켜졌을 때만 보인다(_on_fill_toggled).
        self.unmatched_first_btn = CheckBox(i18n.KO.WAFER_MAP_UNMATCHED_FIRST, self)
        self.unmatched_first_btn.setChecked(True)
        self.unmatched_first_btn.setToolTip(i18n.KO.WAFER_MAP_UNMATCHED_FIRST_TIP)
        self.unmatched_first_btn.toggled.connect(self._on_unmatched_first_toggled)
        self.unmatched_first_btn.hide()
        top.addWidget(self.unmatched_first_btn)
        # 점 크기 — die 색칠 중에는 점을 그리지 않으므로 끈다(_on_fill_toggled).
        self.dot_label = QLabel(i18n.KO.WAFER_MAP_DOT_SIZE)
        top.addWidget(self.dot_label)
        self.dot_slider = NoWheelSlider(Qt.Orientation.Horizontal)
        self.dot_slider.setRange(DOT_R_MIN, DOT_R_MAX)
        self.dot_slider.setValue(int(DOT_R))
        self.dot_slider.setFixedWidth(120)
        self.dot_slider.valueChanged.connect(self._on_dot_size)
        top.addWidget(self.dot_slider)
        self.notch_btn = NeonButton("", role="ghost")
        self.notch_btn.setToolTip(i18n.KO.WAFER_MAP_NOTCH_TIP)
        self.notch_btn.setAutoDefault(False)
        self.notch_btn.clicked.connect(self._on_rotate)
        self._update_notch_text()
        top.addWidget(self.notch_btn)
        # ★ 토글 버튼(checkable)이 아니다 — 전체화면에서는 이 줄이 통째로 감춰져
        #   ESC·떠 있는 버튼으로 나오므로, checked 상태를 따로 맞춰 줄 일이 없게 한다.
        self.full_btn = NeonButton(i18n.KO.WAFER_MAP_FULLSCREEN, role="ghost")
        self.full_btn.setToolTip(i18n.KO.WAFER_MAP_FULLSCREEN_TIP)
        self.full_btn.setAutoDefault(False)
        self.full_btn.clicked.connect(lambda: self.set_fullscreen(True))
        top.addWidget(self.full_btn)

    def _views(self):
        return (self.left.view, self.right.view)

    def _sync_unpick_key(self, _points=(), _final: bool = True) -> None:
        self._unpick_key.setEnabled(any(v.has_pick() for v in self._views()))

    def _clear_picks(self) -> None:
        for v in self._views():
            v.clear_pick()

    def _set_view_enabled(self, on: bool) -> None:
        """지도가 있을 때만 보기 옵션(die 색칠 · 점 크기 · 노치 · 전체화면)을 켠다."""
        self._map_shown = on
        self.fill_btn.setEnabled(on)
        self.unmatched_first_btn.setEnabled(on)
        self.notch_btn.setEnabled(on)
        self.full_btn.setEnabled(on)
        dots = on and not self.fill_btn.isChecked()
        self.dot_label.setEnabled(dots)
        self.dot_slider.setEnabled(dots)

    def _on_fill_toggled(self, on: bool) -> None:
        for view in self._views():
            view.set_fill_dies(on)
        self.unmatched_first_btn.setVisible(on and self._result is not None)
        self.dot_label.setEnabled(self._map_shown and not on)
        self.dot_slider.setEnabled(self._map_shown and not on)

    def _on_dot_size(self, r: int) -> None:
        for view in self._views():
            view.set_dot_radius(r)

    def _on_unmatched_first_toggled(self, on: bool) -> None:
        for view in self._views():
            view.set_unmatched_first(on)

    def _on_rotate(self) -> None:
        """누를 때마다 시계 방향 90° — 노치가 아래→왼쪽→위→오른쪽으로 돈다."""
        self._rot = (self._rot + 1) % len(i18n.KO.WAFER_MAP_NOTCH_DIRS)
        for view in self._views():
            view.set_rotation(self._rot)
        self._update_notch_text()

    def _update_notch_text(self) -> None:
        self.notch_btn.setText(i18n.KO.WAFER_MAP_NOTCH_FMT.format(
            dir=i18n.KO.WAFER_MAP_NOTCH_DIRS[self._rot]))

    # ------------------------------------------------------------------
    # 전체화면 — 맵만 남기고, 앱 창도 같이 키운다
    # ------------------------------------------------------------------
    def set_fullscreen(self, on: bool) -> None:
        """맵만 남기는 보기.  주변 표시를 감추고 **메인 창**도 전체화면으로 바꾼다.

        ★ 시트 자신에게 ``showFullScreen()`` 을 걸지 않는다 — 자식 위젯에는 통하지
        않는다(``widgets/window_controls`` 의 실측 기록).  그래서 '맵만 남기기'(이
        위젯이 하는 일)와 '창 키우기'(메인 창이 하는 일)를 나눠서 한다.

        ★ 창은 **내가 바꿨을 때만** 되돌린다.  사용자가 이미 F11 로 전체화면을 쓰고
        있었다면 나갈 때 그 상태를 빼앗지 않는다."""
        on = bool(on)
        if on == self._fullscreen:
            return
        self._fullscreen = on
        self._top_host.setVisible(not on)
        # 경고 배너는 전체화면에서도 남긴다 — 맵만 크게 볼 때가 칸을 세는 때다.
        self._set_foot_visible(not on and self.left.isVisibleTo(self))
        for panel in (self.left, self.right):
            panel.set_chrome_visible(not on)
        m = 0 if on else 16
        self._body_lay.setContentsMargins(m, m, m, m)
        sheets.set_chrome_visible(self, not on)     # 시트 제목줄(+ ✕)
        self._sync_window_fullscreen(on)
        self.exit_btn.setVisible(on)
        if on:
            self.exit_btn.raise_()
            self._place_exit_btn()
        self.fullscreen_changed.emit(on)

    def is_fullscreen(self) -> bool:
        return self._fullscreen

    def _sync_window_fullscreen(self, on: bool) -> None:
        win = self.window()
        # 보이지 않는 창은 건드리지 않는다 — 시트로 뜨기 전(헤드리스 테스트 포함)에
        # showFullScreen 을 걸면 뜰 생각이 없던 창이 떠 버린다.
        if win is None or not win.isVisible():
            return
        if on:
            if not win.isFullScreen():
                set_window_fullscreen(win, True, self._win_state)
                self._win_changed = True
        elif self._win_changed:
            set_window_fullscreen(win, False, self._win_state)
            self._win_changed = False

    def _place_exit_btn(self) -> None:
        """맵 오른쪽 위 구석 — 웨이퍼는 원이라 네 구석은 비어 있다."""
        self.exit_btn.adjustSize()
        self.exit_btn.move(max(0, self.width() - self.exit_btn.width() - 12), 12)

    def resizeEvent(self, event):       # noqa: N802
        super().resizeEvent(event)
        if self._fullscreen:
            self._place_exit_btn()

    def keyPressEvent(self, event):     # noqa: N802
        """Esc — 전체화면이면 **거기서만** 빠져나온다(창은 닫지 않는다)."""
        if event.key() == Qt.Key.Key_Escape and self._fullscreen:
            self.set_fullscreen(False)
            event.accept()
            return
        super().keyPressEvent(event)

    # ------------------------------------------------------------------
    def _render_empty(self, text: str = "", missing: Optional[Path] = None) -> None:
        self._set_view_enabled(False)
        self.missing.setVisible(missing is not None)
        if missing is not None:
            self.missing_path.setText(str(missing))
        self.empty.setText(text or i18n.KO.WAFER_MAP_NO_FOLDER)
        self.empty.setVisible(missing is None)
        self.warn_banner.hide()
        self._set_foot_visible(False)
        self.left.hide()
        self.rule.hide()
        self.right.hide()

    def _show_maps(self, left: tuple[str, MapData],
                   right: Optional[tuple[str, MapData]]) -> None:
        self.empty.hide()
        self.missing.hide()
        self._set_view_enabled(True)
        sides = [left] + ([right] if right is not None else [])
        text = self.warning_text(sides)
        # 칸·번호가 틀렸을 가능성이 크면 빨간 큰 배너로 — 주황 한 줄은 지나치기 쉽다.
        # ★ unpolish/polish 만으로는 색만 바뀌고 **여백(padding)은 옛 값**이 남아 빨간
        #   테두리가 글자에 붙는다(실측: 여백 4px 그대로).  위젯 스타일시트를 한 번 갈아
        #   끼우면 여백까지 다시 잰다.
        role = "dangerBanner" if self.warning_is_danger(sides) else "hintWarn"
        if self.warn_banner.property("role") != role:
            self.warn_banner.setProperty("role", role)
            self.warn_banner.setStyleSheet("/* role */")
            self.warn_banner.setStyleSheet("")
        self.warn_banner.setText(text)
        self.warn_banner.setVisible(bool(text))
        n = sum(data.pitch_unchecked_points for _title, data in sides if data is not None)
        if n and not self._pitch_warned:
            # 노란 띠만으로는 지나치기 쉽다 — 팝업도 띄운다(사용자 요청 2026-12-08).  창마다 한 번.
            self._pitch_warned = True
            call_later(self, 0, lambda: sheets.warn(
                self, i18n.KO.DEFECT_NUMBER_WARN_LABEL, i18n.KO.WAFER_MAP_WARN_PITCH_UNCHECKED_FMT.format(n=n)))
        self._set_foot_visible(not self._fullscreen)
        self.left.show_map(*left)
        self.left.show()
        if right is None:
            self.rule.hide()
            self.right.hide()
        else:
            self.right.show_map(*right)
            self.rule.show()
            self.right.show()

    @staticmethod
    def warning_is_danger(sides: list[tuple[str, Optional[MapData]]]) -> bool:
        """어느 한 맵이라도 칸·번호가 틀렸을 가능성이 큰가(:func:`wafer_map.is_high_risk`)."""
        return any(is_high_risk(data) for _title, data in sides)

    @staticmethod
    def warning_text(sides: list[tuple[str, Optional[MapData]]]) -> str:
        """경고 배너 문구 — 문제 없으면 빈 문자열.  맵이 둘이면 맵마다 제목을 붙인다.

        틀릴 가능성이 큰 경고가 있으면 머리말을 :data:`WAFER_MAP_DANGER_HEAD` 로 바꾼다."""
        lines = []
        for title, data in sides:
            reasons = warning_reasons(data)
            if reasons:
                lines.append(i18n.KO.WAFER_MAP_WARN_SIDE_FMT.format(side=title, reasons=reasons)
                             if len(sides) > 1 else reasons)
        head = (i18n.KO.WAFER_MAP_DANGER_HEAD if WaferMapDialog.warning_is_danger(sides)
                else i18n.KO.WAFER_MAP_WARN_HEAD)
        return "\n".join([head, *lines]) if lines else ""

    # ------------------------------------------------------------------
    # 워커 — 좌표 + 썸네일 선로딩, 진행은 오버레이로
    # ------------------------------------------------------------------
    def _start_build(self, job, on_done, first_msg: str) -> None:
        """``job(report)`` 를 워커에서 돌리고 결과를 ``on_done(left, right, extra)`` 로
        받는다.  오버레이는 **여기서 즉시** ``first_msg`` 로 뜬다 — 워커가 첫 보고를
        하기 전에도 사용자는 무엇을 기다리는지 안다."""
        self._token += 1
        token = self._token
        if self._build_thread is not None and self._build_thread.isRunning():
            self._build_thread.requestInterruption()
        # [중지] — 다른 Defect 도구(Overkill · Zone 읽기)와 같게 멈출 수 있다(기능 UI 검토 C6)
        self._loading.show_overlay(first_msg, cancelable=True)
        th = _MapBuild(token, job)
        th.signals.progress.connect(self._on_progress)

        self._on_build_done = on_done
        th.signals.done.connect(self._build_done)     # 묶인 메서드 — 창이 먼저 지워지면 끊긴다(지역 함수면 지워진 덮개를 만져 앱이 끝난다)
        self._build_thread = th
        th.start()

    def _build_done(self, t, left, right, extra) -> None:
        if t != self._token:
            return                      # 늦게 온 옛 결과 — 새 폴더의 맵을 덮지 않는다
        self._loading.hide_overlay()
        if extra is _BUILD_FAILED:
            self._render_empty(i18n.KO.WAFER_MAP_BUILD_FAILED)
            return
        self._on_build_done(left, right, extra)

    def _cancel_build(self) -> None:
        """[중지] — 결과를 버린다(토큰을 올려 늦게 온 결과를 가린다).  고른 대상과 다른 맵이 남지 않게 빈 화면으로."""
        if not self.is_building():
            return
        self._token += 1
        self._build_thread.requestInterruption()
        self._loading.hide_overlay()
        self._render_empty(i18n.KO.WAFER_MAP_BUILD_STOPPED)

    def _on_progress(self, token: int, done: int, total: int, msg: str) -> None:
        if token == self._token:
            self._loading.set_progress(done, total, msg)

    def dispose(self) -> None:
        """닫은 시트를 지운다 — 안 지우면 열 때마다 맵(점 · 위젯)이 부모 화면에 쌓인다.

        늦게 오는 계산 결과는 세대 번호로 버리고, Scan 을 찾는 중이면 대기 커서를 되돌린다."""
        self._token += 1
        if self._owner_thread is not None:
            self._owner_thread.done.disconnect(self._on_owner_found)
            self._owner_thread = None
            QApplication.restoreOverrideCursor()
        self.deleteLater()

    def is_building(self) -> bool:
        return self._build_thread is not None and self._build_thread.isRunning()

    def closeEvent(self, event):        # noqa: N802
        # 전체화면인 채 닫으면 내가 키운 창이 전체화면으로 남는다 — 먼저 되돌린다.
        self.set_fullscreen(False)
        if self.is_building():
            self._build_thread.requestInterruption()
        super().closeEvent(event)

    # ------------------------------------------------------------------
    # 셋업 단계 — 폴더(슬롯 또는 LOT)
    # ------------------------------------------------------------------
    def _on_pick(self) -> None:
        # 비동기 OS 브라우저(`ui/folder_picker.py`) — `exec()` 는 UI 스레드를 세운다.
        start = str(self._folder) if self._folder else start_for_scan_folder()   # S18
        self._folder_picker.open(i18n.KO.WAFER_MAP_PICK_FOLDER_TITLE, start)

    def _on_folder_picked(self, path: str) -> None:
        if path:
            self.show_folder(Path(path))

    def show_folder(self, folder: Path) -> None:
        """폴더 판정(슬롯/LOT)부터 워커 — 고른 순간 '폴더 탐색 중' 이 뜬다."""
        remember_folder(folder)
        self._folder = folder
        self._folder_name = folder.name
        self._images = []
        self.folder_label.setText(str(folder))
        self._empty_open.set_empty(False)
        self._lot_slots = {}
        self._selected = None
        self.slots_btn.hide()

        shown = [folder.name]

        def job(report):
            report(i18n.KO.WAFER_MAP_LOADING_SCAN)
            if not folder.is_dir():
                return MapData(None, (), ()), None, ("missing", {}, {})
            kind, slots = classify_folder(folder)
            if kind == "empty":
                return MapData(None, (), ()), None, (kind, slots, {})
            data, owner = folder_map([folder] if kind == "slot" else [slots[n] for n in sorted(slots)], report)
            if kind == "slot":
                shown[0] = wafer_title(*wafer_name(folder))
            if not data.points and not data.unplaced:
                kind = "empty"                      # 기록 파일이 비어 있다 — 그릴 것이 없다
            return data, None, (kind, slots, owner)

        def done(data, _right, extra):
            kind, slots, owner = extra or ("empty", {}, {})
            self._lot_slots = slots
            self._folder_name = shown[0]
            self._scan_owner = owner
            self.slots_btn.setVisible(kind == "lot")
            if kind == "missing":
                self._render_empty(missing=folder)
            elif kind == "empty":
                self._render_empty(i18n.KO.WAFER_MAP_NO_IMAGES)
            else:
                self._show_folder_map(data)

        self._start_build(job, done, i18n.KO.WAFER_MAP_LOADING_SCAN)

    def _show_folder_map(self, data: MapData, empty_msg: str = "") -> None:
        if data.frame is None:
            self._render_empty(empty_msg or i18n.KO.WAFER_MAP_NO_FRAME)
        else:
            self._show_maps((self._folder_title(), data), None)

    @staticmethod
    def _drop_judge(paths):
        kinds = guess_kinds(paths)
        K = i18n.KO
        if "image" in kinds:
            text, ok = K.DROP_PILL_SHOW_ON_MAP, True
        elif "folder" in kinds:
            text, ok = K.DROP_PILL_FOLDER_MAP, True
        else:
            text, ok = K.DROP_PILL_ONLY_FOLDER_PHOTO, False
        return text, ok

    def _dropped(self, paths_) -> None:
        self._on_paths(paths_)

    def _on_paths(self, paths: list[str]) -> None:
        folders, images, _others = split_paths(
            paths, is_dir=os.path.isdir, is_image=lambda p: CONFIG.is_image(Path(p).name))
        images = [p for p in images if os.path.exists(p)]
        if images:
            self._take_images([Path(p) for p in images])
        elif len(folders) == 1:
            self.show_folder(Path(folders[0]))
        elif folders:
            self._notice(i18n.KO.DROP_ONE_AT_A_TIME)
        elif not any(os.path.exists(p) for p in paths):
            self._notice(i18n.KO.DROP_NOT_FOUND)
        else:
            self._notice(i18n.KO.DROP_WRONG_KIND_FOLDER)

    def _take_images(self, paths: list[Path]) -> None:
        """사진이 들어왔다 — 고른 사진 맵이 떠 있으면 추가 / 새로 그리기를 묻고, 빈 화면 ·
        폴더 맵이면 묻지 않고 새로 그린다(사용자 결정 2026-11-24)."""
        if not self._photo_map_shown():
            self.show_images(paths)
            return
        self._pending_images = list(paths)
        # ★ 끌어놓기 처리 **안에서** 시트(중첩 이벤트 루프)를 돌리지 않는다 — 끌던 쪽
        #   (탐색기)이 놓기가 끝나기를 기다리며 멈춘다.  한 바퀴 뒤에 묻는다.
        call_later(self, 0, self._ask_pending)

    def _photo_map_shown(self) -> bool:
        return bool(self._images) and not self.empty.isVisibleTo(self)

    def _ask_pending(self) -> None:
        paths, self._pending_images = self._pending_images, []
        if not paths:
            return
        choice = self._ask_add_or_new(len(dict.fromkeys(paths)))
        if choice == "add":
            self.add_images(paths)
        elif choice == "new":
            self.show_images(paths)
        # None(Esc) — 맵 그대로

    def _ask_add_or_new(self, n: int):
        """``"add"`` · ``"new"`` · ``None``(Esc).  두 선택지는 대등해 타일로, 기본값 없이
        띄운다 — 공용 선택 창이 Enter 를 받지 않는다(사용자 규칙 2026-11-24)."""
        K = i18n.KO
        return sheets.choose(
            self, K.WAFER_MAP_MORE_TITLE_FMT.format(n=n), "",
            [("add", K.WAFER_MAP_MORE_ADD, "option"),
             ("new", K.WAFER_MAP_MORE_NEW, "option")], tiles=True)

    def add_images(self, paths: list[Path]) -> None:
        """지금 찍힌 사진에 ``paths`` 를 더해 다시 그린다 — 한꺼번에 놓은 것과 같은 계산."""
        data = self.left.view.data()
        before = ({} if data is None else
                  {p.path: (p.col, p.row, p.x, p.y) for p in data.points})
        self.show_images(list(self._images) + list(paths), before=before)

    def _on_no_path(self, has_image: bool) -> None:
        self._notice(i18n.KO.DROP_NO_PATH_IMAGE if has_image
                     else i18n.KO.DROP_NOTHING_TO_PASTE)

    def _notice(self, text: str) -> None:
        """짧은 안내 — 맵 위 경고 배너를 덮지 않게, 끌어놓은 자리에 저절로 사라지는 툴팁으로(P13)."""
        from PyQt6.QtGui import QCursor
        from PyQt6.QtWidgets import QToolTip
        QToolTip.showText(QCursor.pos(), text, self)

    def _folder_title(self) -> str:
        if len(self._images) == 1:
            return i18n.KO.WAFER_MAP_ONE_IMAGE_FMT.format(name=self._images[0].name)
        if self._images:
            return i18n.KO.WAFER_MAP_IMAGES_FMT.format(n=len(self._images))
        assert self._folder is not None
        if not self._lot_slots:
            return self._folder_name
        total = len(self._lot_slots)
        if self._selected is None:
            return i18n.KO.WAFER_MAP_LOT_ALL_FMT.format(lot=self._folder.name,
                                                       total=total)
        return i18n.KO.WAFER_MAP_LOT_SUBSET_FMT.format(
            lot=self._folder.name, n=len(self._selected), total=total)

    def _rebuild_folder_map(self) -> None:
        """LOT 의 선택 슬롯만 다시 — 사진 목록 수집도 워커에서."""
        slots = dict(self._lot_slots)
        names = sorted(slots if self._selected is None else self._selected)

        def job(report):
            report(i18n.KO.WAFER_MAP_LOADING_SCAN)
            data, owner = folder_map([slots[n] for n in names], report)
            return data, None, owner

        def done(data, _right, owner):
            self._scan_owner = owner or {}
            self._show_folder_map(data)

        self._start_build(job, done, i18n.KO.WAFER_MAP_LOADING_SCAN)

    def show_image(self, path: Path) -> None:
        self.show_images([path])

    def show_images(self, paths: list[Path], *, before: Optional[dict] = None) -> None:
        """끌어놓은 사진만 맵에 — 원·격자는 **첫 사진이 든 폴더**의 기하 그대로다.

        LOT/웨이퍼 단위로는 점이 수천 개라 몇 결함을 짚기 어렵다(사용자 요청).  폴더를
        훑지 않으므로 놓은 사진의 좌표만 읽는다 — NAS 에서도 즉시 뜬다."""
        paths = list(dict.fromkeys(paths))          # 같은 사진 두 번은 한 번으로
        self._images = paths
        self._folder = paths[0].parent
        self._empty_open.set_empty(False)
        self._lot_slots = {}
        self._selected = None
        self.slots_btn.hide()
        self.folder_label.setText(str(paths[0]) if len(paths) == 1
                                  else f"{paths[0].parent}  ({len(paths)})")

        def job(report):
            report(i18n.KO.WAFER_MAP_LOADING_COORDS)
            coords, owner = map_coords(paths, _coord_progress(report))
            return _mark_scan_only(build_map(coords), owner), None, owner

        def done(data, _right, owner):
            self._scan_owner = owner or {}
            self._show_folder_map(data, i18n.KO.WAFER_MAP_NO_COORD)
            # 추가로 다시 그렸을 때만 — 먼저 넣은 사진이 옮겨졌으면 알린다(Fable 검토).
            n = moved_points(before, data) if before else 0
            if n:
                self._notice(i18n.KO.WAFER_MAP_MOVED_FMT.format(n=n))

        self._start_build(job, done, i18n.KO.WAFER_MAP_LOADING_COORDS)

    def single_image(self) -> Optional[Path]:
        return self._images[0] if len(self._images) == 1 else None

    def shown_images(self) -> list[Path]:
        return list(self._images)

    def _on_pick_slots(self) -> None:
        """LOT 의 일부 슬롯만 — 진행 범위의 슬롯 선택 팝업을 그대로 쓴다."""
        from .slot_select_dialog import SlotSelectDialog
        names = sorted(self._lot_slots)
        dlg = SlotSelectDialog(names, preselected=self._selected,
                               ref_dirs=self._lot_slots, parent=self)
        if not (sheets.run(dlg) and dlg.accepted_ok):
            return
        chosen = dlg.selected
        self._selected = None if (not chosen or chosen == set(names)) else set(chosen)
        self._rebuild_folder_map()

    def selected_slots(self) -> Optional[set[str]]:
        return None if self._selected is None else set(self._selected)

    # ------------------------------------------------------------------
    # 결과 단계 — 슬롯
    # ------------------------------------------------------------------
    def current_slot(self) -> str:
        return self.slot_combo.currentData() or ALL_SLOTS_KEY

    def _on_slot_changed(self) -> None:
        assert self._result is not None
        result, slot = self._result, self.current_slot()
        ref_t = i18n.KO.WAFER_MAP_SIDE_REF_FMT.format(machine=result.ref_machine)
        val_t = i18n.KO.WAFER_MAP_SIDE_VAL_FMT.format(machine=result.val_machine)

        def job(report):
            report(i18n.KO.WAFER_MAP_LOADING_COORDS)
            return (*slot_maps(result, slot, _coord_progress(report)), None)

        def done(ref, val, _extra):
            has_ref = bool(ref.points or ref.unplaced)
            has_val = bool(val.points or val.unplaced)
            if not has_ref and not has_val:
                self._render_empty(i18n.KO.WAFER_MAP_NO_IMAGES)
            elif has_ref and has_val:
                self._show_maps((ref_t, ref), (val_t, val))
            elif has_ref:
                self._show_maps((ref_t, ref), None)
            else:
                self._show_maps((val_t, val), None)

        self._start_build(job, done, i18n.KO.WAFER_MAP_LOADING_COORDS)

    # ------------------------------------------------------------------
    def _on_point(self, path) -> None:
        """점 더블클릭 → 그 사진의 Defect 정보.  Color 사진 파일이 없는 Defect(Scan 에서 펼친 것)는 그 Defect 가
        든 Scan 을 그 Defect 로 고른 채 연다."""
        key = Path(path)
        if key.is_file():
            photo_menu.open_info(self, path)
            return
        scan = self._scan_owner.get(key)
        if scan is not None:
            photo_menu.open_info(self, scan[0], focus=scan[1])
        elif self._owner_thread is None:
            # 열 Scan 을 아직 모른다 — 가까운 Scan 몇 장만 열어 찾는다(워커).  기다리는 동안 대기 커서.
            QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
            # 가까운 Scan 몇 장의 머리를 열어서(`find_owner`) — 일꾼이라 NAS 에서도 UI 가 멈추지 않는다.
            self._owner_thread = BgCall(lambda: (key, find_owner(key)), failed=(key, None))
            self._owner_thread.done.connect(self._on_owner_found)
            start_detached(self._owner_thread, _LIVE_BUILDS)

    def _on_owner_found(self, _gen: int, res, _err: str) -> None:
        key, owner = res
        t, self._owner_thread = self._owner_thread, None
        QApplication.restoreOverrideCursor()
        if t is not None:
            t.deleteLater()
        if owner is None:
            photo_menu.open_info(self, key)         # 못 찾았다 — 예전처럼 그 키로(사진이 없다고 알린다)
            return
        self._scan_owner[key] = owner
        photo_menu.open_info(self, owner[0], focus=owner[1])
