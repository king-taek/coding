"""Slot 의 모든 사진을 중간(800px) 크기로 보여주는 줌-뷰 윈도우.

- 패널 종류(source) 별로 타이틀과 액션 버튼이 달라진다.
- 단일 클릭 → 선택 토글(액션 버튼 활성화) / 더블클릭 · 우클릭 '크게 보기' → 풀스크린 뷰어.
- 다중 선택 + 일괄 액션 지원.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Iterable, Optional, Sequence

from PyQt6.QtCore import (QObject, QPoint, QRect, QRectF, QThread, Qt, QTimer,
                          QVariantAnimation, pyqtSignal)
from PyQt6.QtGui import (QColor, QImage, QPainter, QPen, QPixmap, QShortcut,
                         QKeySequence)
from PyQt6.QtWidgets import (QApplication, QDialog, QFrame, QGridLayout,
                              QHBoxLayout, QLabel, QScrollArea,
                              QVBoxLayout, QWidget)

from ... import i18n
from .. import theme
from ...coords import scan_image
from ...models.slot import ImageItem
from ...utils import image_io
from ..detached import start_detached
from .neon_button import NeonButton
from .option_group import columns_for_width
# 두 뷰어가 한 벌을 쓴다(B3 맞춤 · S6 커서 자리 확대) — 휠 한 칸 배율도 비교 창과 같은 1.1
from .side_by_side_viewer import (_SCALE_MAX, _SCALE_MIN, _ZOOM_STEP, fit_scale,
                                  offset_keeping, photo_point)
from . import photo_menu

_BOX_PX = 3     # Scan 범위 박스 선 두께(화면 픽셀) — 고른 Defect.  다른 Defect 는 1 가늘다
_SAME_BOX_PX = 2  # 고른 상자와 이만큼 안쪽으로 겹치면 같은 Defect 로 보고 다른 Defect 로 또 그리지 않는다
_TOAST_MS = 1600  # 복사됨 알림 — 예전 힌트 줄 덮어쓰기와 같은 길이

# source 종류 ----------------------------------------------------------------
SOURCE_TARGET = "target"        # 검증 대상 (Right)
SOURCE_EXCLUDED = "excluded"    # 제외됨 (Bottom)
SOURCE_CANDIDATES = "candidate" # 후보 (Left)


# ---------------------------------------------------------------------------
class _MidTile(QFrame):
    """800px 중간 이미지 + 파일명 + 선택 상태.

    ★ 선택 강조는 **QSS 동적 프로퍼티**(`role="card-soft"` + `picked`)로 한다 —
      thumb_grid._ThumbTile 과 같은 경로다.  예전엔 스코프 없는 `QWidget {…}` 인스턴스
      스타일이었는데, 색이 생성 시점에 굳었고 자식 라벨까지 테두리가
      번져 캡션이 `border:none` 으로 개별 우회해야 했다(그 우회도 함께 지웠다).
    """

    clicked = pyqtSignal(object)         # ImageItem
    view_requested = pyqtSignal(object)  # ImageItem (크게 보기 — 더블클릭 · 우클릭)
    toggled = pyqtSignal(object, bool)   # (ImageItem, on)

    TILE_W = 360
    TILE_H = 360

    def __init__(self, item: ImageItem, *, dim: bool = False,
                 parent=None) -> None:
        super().__init__(parent)
        self.item = item
        self._dim = dim
        self._selected = False
        self.setFixedSize(self.TILE_W, self.TILE_H + 30)
        self.setProperty("role", "card-soft")
        self.setProperty("picked", "false")

        lay = QVBoxLayout(self)
        lay.setContentsMargins(6, 6, 6, 6)
        lay.setSpacing(4)

        self._img_label = QLabel(self)
        self._img_label.setFixedSize(self.TILE_W - 12, self.TILE_H - 18)
        self._img_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        # ★ 여기서 바로 읽지 않는다.  생성자에서 mid 를 디코드하면 슬롯 사진 수만큼
        #   창이 굳은 뒤에야 열렸다(120장 1.0초 실측, 썸네일 사전생성을 건너뛴 세션이면
        #   원본 디코드가 겹쳐 훨씬 길다).  화면에 처음 그려질 때 채운다.
        self._image_loaded = False
        lay.addWidget(self._img_label)

        cap = QLabel(item.filename, self)
        cap.setProperty("role", "muted")
        cap.setAlignment(Qt.AlignmentFlag.AlignCenter)
        lay.addWidget(cap)

        # 확대 경로가 우클릭 메뉴뿐이라 타일만 보고는 알 수 없다 — 벌크 선택 타일과
        # 같은 툴팁으로 그 경로를 가르친다(안 보이는 유일 경로는 없는 기능과 같다).
        self.setToolTip(f"{i18n.KO.BULK_TILE_ZOOM_TOOLTIP}\n{item.filename}")
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.customContextMenuRequested.connect(self._on_context_menu)

    def paintEvent(self, event):  # noqa: N802
        # 화면에 처음 나타날 때 한 번만 읽는다(지연 로드).
        if not self._image_loaded:
            self._image_loaded = True
            # ★ **부모 있는** 타이머로 미룬다 — 정적 `QTimer.singleShot` 은 타일이
            #   그 한 틱 사이에 파괴돼도 계속 살아 있어 죽은 위젯의 슬롯을 부른다
            #   (창을 열자마자 닫으면 실제로 그렇게 된다).  부모가 있으면 함께 죽는다.
            t = QTimer(self)
            t.setSingleShot(True)
            t.timeout.connect(self._load_pix)
            t.start(0)
        super().paintEvent(event)

    def _load_pix(self) -> None:
        # ★ 공유 RAM 캐시를 쓴다(image_io.cached_tile_pixmap) — dim 처리까지 내장이라
        #   예전의 수동 QPainter 페이드가 필요 없고, 창을 다시 열 때 재디코드도 없다.
        #   같은 헬퍼를 썸네일 그리드(thumb_grid._ThumbTile)도 쓴다.
        try:
            pix = image_io.cached_tile_pixmap(
                self.item.path, self.TILE_W - 12,
                prefer_mid=True, dim=self._dim,
            )
        except Exception:
            pix = QPixmap(self.TILE_W, self.TILE_H)
            pix.fill(QColor(theme.PANEL))
        if pix.isNull():
            pix = QPixmap(self.TILE_W, self.TILE_H)
            pix.fill(QColor(theme.PANEL))
        self._img_label.setPixmap(pix)

    def set_selected(self, on: bool) -> None:
        self._selected = on
        theme.set_picked(self, on)                  # 고른 모양은 QSS 한 규칙(E1a · C8)
        self.toggled.emit(self.item, on)

    def mousePressEvent(self, e):  # noqa: N802
        if e.button() == Qt.MouseButton.LeftButton:
            self.set_selected(not self._selected)
            self.clicked.emit(self.item)
        super().mousePressEvent(e)

    def mouseDoubleClickEvent(self, e):  # noqa: N802
        # 더블클릭 = 크게 보기(현택님 2026-11-24).  첫 누름이 이미 선택을 토글했다 — 그대로 둔다
        # (super 를 부르면 기본 구현이 누름을 한 번 더 만들어 선택이 되돌아간다).
        if e.button() == Qt.MouseButton.LeftButton:
            self.view_requested.emit(self.item)
            e.accept()
            return
        super().mouseDoubleClickEvent(e)

    def _on_context_menu(self, pos) -> None:
        """우클릭 — 모든 사진과 같은 메뉴(``photo_menu``)."""
        if photo_menu.ask(self, self.mapToGlobal(pos), self.item.path):
            self.view_requested.emit(self.item)


# ---------------------------------------------------------------------------
# 살아 있는 로더를 여기에 붙잡아 둔다 — **뷰어의 자식으로 두지 않는다.**
#
# ★ 이유: 실행 중인 QThread 가 파괴되면 Qt 는 "QThread: Destroyed while thread is
#   still running" 으로 프로세스를 죽인다.  로더를 다이얼로그의 자식으로 두면
#   사용자가 디코드가 끝나기 전에 창을 닫는 순간 정확히 그 일이 벌어진다.
#   부모를 떼고 여기서 참조를 쥐고 있다가 `finished` 에서 놓아 주면, 창이 언제
#   닫히든 스레드는 자기 수명을 다 살고 조용히 사라진다(`motion.py` 가 애니메이션
#   자기삭제를 금지한 것과 같은 원칙: 가드를 덧대지 말고 원인을 없앤다).
_LIVE_LOADERS: set = set()


class _OriginalLoader(QThread):
    """원본 이미지를 **워커 스레드에서** 디코드한다(UI 가 멈추지 않게).

    ★ 여기서 ``QPixmap`` 을 만들면 안 된다 — GUI 스레드 전용이다.  ``QImage`` 로
    받아 시그널로 넘기고, 변환은 메인 스레드에서 한다.  ``signals`` 는 메인
    스레드에서 만들어지므로 emit 은 큐 연결이 된다."""

    class _Signals(QObject):
        loaded = pyqtSignal(QImage)
        failed = pyqtSignal()

    def __init__(self, path: Path) -> None:
        super().__init__()                  # 부모 없음(위 주석)
        self._path = path
        self.signals = self._Signals()

    def run(self) -> None:      # type: ignore[override]
        try:
            img = QImage(str(self._path))
        except Exception:
            img = QImage()
        if not img.isNull():
            self.signals.loaded.emit(img)
        else:
            self.signals.failed.emit()          # 복사·자르기 대기를 풀어 준다


def _spawn_original_loader(path: Path) -> "_OriginalLoader":
    ld = _OriginalLoader(path)
    start_detached(ld, _LIVE_LOADERS)
    return ld


@dataclass(frozen=True)
class ScanShown:
    """뷰어에 넘기는 Scan 한 벌 — :func:`coords.scan_image.view_of` 를 그림으로 바꾼 것(``photo_menu`` 가 만든다)."""
    image: QImage
    box: Optional[tuple]           # 고른 Defect — None 이면 없다(Scan 사진 자체)
    others: tuple = ()
    path: str = ""


def _same_box(a, b) -> bool:
    """두 범위가 같은 Defect 인가 — 크기가 같고 자리가 ``_SAME_BOX_PX`` 안."""
    return (tuple(a[2:]) == tuple(b[2:])
            and abs(a[0] - b[0]) <= _SAME_BOX_PX and abs(a[1] - b[1]) <= _SAME_BOX_PX)


class FullscreenViewer(QDialog):
    """우클릭 '크게 보기' 로 열리는 풀스크린 뷰어 (휠 줌 + 드래그 팬).

    두 가지를 지킨다:

    1. **처음부터 창에 꽉 찬다.**  배율은 첫 표시 때 ``fit_scale`` 로 한 번만
       정한다(그 뒤 리사이즈는 사용자의 휠 줌을 덮지 않는다).
    2. **원본 화질로 올라온다.**  즉시 mid 캐시로 그려 대기시간을 없애고,
       원본은 백그라운드에서 디코드해 도착하면 갈아 끼운다 — 이때 화면상
       크기가 튀지 않게 배율을 픽셀 비율로 재보정한다.
    """

    # 원본이 뷰포트보다 이 배 이상 크면 그만큼만 남기고 한 번 줄인다.
    # 휠 틱마다 5000px 스무스 스케일을 돌리지 않기 위한 상한(그래도 mid 의
    # 800px 보다 훨씬 선명하다).
    _WORK_OVERSAMPLE = 2

    def __init__(self, image_path: Path, parent=None, *,
                 image: Optional[QImage] = None,
                 overlay: Optional[tuple[int, int, int, int]] = None,
                 others: Sequence[tuple[int, int, int, int]] = (),
                 scan_slot: bool = False) -> None:
        """뷰어는 :mod:`photo_menu` 가 연다(``open_large`` · ``open_image``) — 화면이 직접 만들지 않는다.

        Scan 이 있으면 :meth:`set_scan` 으로 받아 [Scan image 보기] 를 켠다(누르면 전체 Scan + 상자로
        이 자리에서 바꾼다).  ``scan_slot`` 이면 찾는 동안 · 없을 때도 표시를 단다(Overkill · Zone —
        Scan 을 다루는 화면).  아니면 찾았을 때만 버튼이 나타난다.
        ``image`` 를 주면 그 픽셀을 그대로 보여 준다(mid·원본 로드 생략).
        ``overlay`` = 그 이미지 픽셀 좌표의 (left, top, w, h) 사각형 — 사진에 굽지 않고
        그릴 때마다 위에 덧그린다(Scan 원본 위 고른 Defect).  ``others`` = 같은 Scan 안의 다른 Defect
        범위들.  고른 것은 빨강 굵은 선, 다른 것은 노랑 가는 선이다(사용자 결정 R1, 2026-12-05).  표시는 둘 다
        :func:`coords.scan_image.mark_box` 로 줄인 크기다."""
        super().__init__(parent)
        self.setWindowTitle(image_path.name)
        self.setModal(True)
        self.setProperty("role", "viewer")
        # 작은 모니터에서 1280×800 이 화면을 넘어가지 않도록 화면 가용 영역의
        # 90% 안으로 제한.  (실제 크기는 시트 호스트가 full_bleed 로 덮어쓴다.)
        scr = QApplication.primaryScreen()
        if scr is not None:
            g = scr.availableGeometry()
            self.resize(min(1280, int(g.width() * 0.9)),
                        min(800, int(g.height() * 0.9)))
        else:
            self.resize(1280, 800)

        self._path = image_path
        self._scale = 1.0
        self._fitted = False              # 맞춤은 첫 표시 때 한 번만
        self._offset_x = 0
        self._offset_y = 0
        self._last_drag = None
        self._loader: Optional[_OriginalLoader] = None
        self._overlay = overlay
        self._others = tuple(tuple(b) for b in others)
        # 복사는 항상 원본 픽셀로 한다 — 화면용 `_pix` 는 상한 때문에 줄어 있을 수 있다.
        self._orig: Optional[QImage] = image
        self._wait_orig = None            # 원본이 아직일 때 복사·자르기 — 도착하면 이어서 한다(UI 스레드에서 디코드하지 않는다)
        self._crop_mode = False
        self._crop_a: Optional[QPoint] = None      # 크롭 드래그 시작/현재(라벨 좌표)
        self._crop_b: Optional[QPoint] = None

        # 풀 사이즈 이미지는 디코드가 느릴 수 있어 우선 mid 로 즉시 그린다.
        try:
            self._pix = (QPixmap.fromImage(image) if image is not None
                         else QPixmap(str(image_io.get_mid_path(image_path))))
        except Exception:
            # 못 열면(NAS 사진이 사라짐 등) 반쯤 만든 창이 부모 아래 남아 resizeEvent →
            # _redraw 에서 `_label` 이 없다며 터졌다 — 부모에서 떼고 지운 뒤 다시 던진다.
            self.setParent(None)
            self.deleteLater()
            raise
        if self._pix.isNull():
            self._pix = QPixmap(800, 600)
            self._pix.fill(QColor(theme.VIEWER_BG))

        self._label = QLabel(self)
        self._label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._label.setProperty("role", "viewer")

        # 조작 힌트 — 좌우 비교 뷰어에는 있는 안내가 단일 뷰어에만 없었다.  휠 확대가
        # 되는 줄 모르면 '크게 보기' 의 절반만 쓰게 된다.
        self._hint = QLabel(i18n.KO.VIEWER_HINT, self)
        self._hint.setProperty("role", "viewerHint")
        self._hint.setAlignment(Qt.AlignmentFlag.AlignCenter)

        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 8)
        lay.setSpacing(6)
        lay.addWidget(self._label, 1)
        row = QHBoxLayout()
        row.setContentsMargins(8, 0, 8, 0)
        row.setSpacing(8)
        # 뷰어 바탕이 순검정이라 ghost 버튼 글자가 묻힌다 — 밝은 글자로 고정.
        btn_css = f"QPushButton {{ color: {theme.VIEWER_BOX}; }}"
        self._btn_crop = NeonButton(i18n.KO.VIEWER_CROP, role="ghost")
        self._btn_crop.setToolTip(i18n.KO.VIEWER_CROP_TIP)
        self._btn_crop.setStyleSheet(btn_css)
        self._btn_crop.clicked.connect(self._toggle_crop)
        row.addWidget(self._btn_crop)
        # 박스(Scan 범위)를 끄고 켠다 — 박스 밑 결함을 가리면 볼 수 없어서.  박스가 보이는 동안만
        # 버튼이 나타난다(Color 사진을 보다가 [Scan image 보기] 로 바꾸면 그때 생긴다).  줄에는 Scan 버튼
        # **뒤에** 둔다 — 앞에 두면 나타날 때 방금 누른 Scan 버튼을 밀어, 같은 자리를 다시 누르면 박스가 꺼졌다.
        self._show_box = True
        self._btn_box = NeonButton(i18n.KO.VIEWER_BOX_OFF, role="ghost")
        self._btn_box.setToolTip(i18n.KO.VIEWER_BOX_TIP)
        self._btn_box.setStyleSheet(btn_css)
        self._btn_box.clicked.connect(self._toggle_box)
        QShortcut(QKeySequence("B"), self, activated=self._toggle_box)
        # F = 처음 크기(맞춤) — 비교 창 · GL 과 같은 키(점검 S6).
        QShortcut(QKeySequence("F"), self, activated=self.fit_now)
        self._scan: Optional[ScanShown] = None      # 이 Defect 의 Scan(전체 + 상자) — 있으면 [Scan image 보기]
        self._scan_on = False                       # 지금 Scan 을 보는 중
        self._late_orig: Optional[QImage] = None    # Scan 을 보는 사이 도착한 Color 원본
        self._color_state: Optional[tuple] = None   # Scan 으로 바꾸기 전 (pix, orig, overlay, others)
        self._scan_tag: Optional[QLabel] = None
        self._marks_on = False                      # :meth:`set_marks` 로 Scan 원본 + 상자를 받았다
        if scan_slot:
            self._scan_tag = QLabel(i18n.KO.VIEWER_SCAN_CHECKING, self)
            self._scan_tag.setProperty("role", "viewerHint")
            row.addWidget(self._scan_tag)
        self._btn_scan = NeonButton(i18n.KO.VIEWER_SCAN_VIEW, role="ghost")
        self._btn_scan.setToolTip(i18n.KO.VIEWER_SCAN_TIP)
        self._btn_scan.setStyleSheet(btn_css)
        self._btn_scan.clicked.connect(self._toggle_scan)
        self._btn_scan.setVisible(False)                # Scan 이 있다고 확인된 뒤에만
        row.addWidget(self._btn_scan)
        row.addWidget(self._btn_box)
        # 짧은 알림(복사됨 등) — 힌트 줄과 따로 둔다.  예전엔 힌트 줄을 덮어썼다가 1.6초 뒤
        # 되돌려, 연달아 복사하면 앞 타이머가 뒤 알림을 일찍 지웠다(B5 · R5③, 2026-12-05).
        self._toast = QLabel("", self)
        self._toast.setProperty("role", "viewerHint")
        self._toast.setStyleSheet(f"color: {theme.VIEWER_BOX};")
        row.addWidget(self._toast)
        row.addWidget(self._hint, 1)
        lay.addLayout(row)
        QShortcut(QKeySequence.StandardKey.Copy, self, activated=self._copy_original)
        QShortcut(QKeySequence("Esc"), self, activated=self.close)
        self._sync_box_button()
        if image is None:
            self._start_original_load()

    # -- Scan image ------------------------------------------------------
    def set_scan(self, shown: Optional["ScanShown"]) -> None:
        """이 Defect 의 Scan 을 찾았다(``None`` = 없음 · 못 읽음).  있으면 [Scan image 보기] 를 켠다."""
        has = shown is not None and shown.image is not None and not shown.image.isNull()
        self._scan = shown if has else None
        if self._scan_tag is not None:
            self._scan_tag.setText(i18n.KO.VIEWER_SCAN_YES if has else i18n.KO.VIEWER_SCAN_NONE)
        self._btn_scan.setVisible(has)

    def _toggle_scan(self) -> None:
        """Color 사진 ↔ 전체 Scan(고른 Defect 빨강 · 다른 Defect 노랑) 을 이 자리에서 바꾼다(뷰어를 또 열지 않는다)."""
        if self._scan is None:
            return
        self._stop_zoom_anim()                      # 사진이 바뀐다 — 굴리던 확대는 옛 사진 기준이다
        if self._wait_orig is not None:             # 원본을 기다리던 복사·자르기는 그 사진 것 — 화면을 바꾸면 그만둔다
            self._wait_orig = None                  # (두면 Color 로 돌아올 때 늦게 실행돼 그사이 한 복사를 덮는다)
            self._hint.setText(i18n.KO.VIEWER_HINT)
        if not self._scan_on:
            self._color_state = (self._pix, self._orig, self._overlay, self._others)
            sc = self._scan
            self._pix = QPixmap.fromImage(sc.image)
            self._orig, self._others = sc.image, tuple(tuple(b) for b in sc.others)
            self._overlay = None if sc.box is None else tuple(sc.box)
        elif self._color_state is not None:
            self._pix, self._orig, self._overlay, self._others = self._color_state
            self._color_state = None
        self._scan_on = not self._scan_on
        self._btn_scan.setText(i18n.KO.VIEWER_SCAN_BACK if self._scan_on else i18n.KO.VIEWER_SCAN_VIEW)
        self._sync_box_button()
        self._fitted = False                        # 크기가 다른 사진이라 다시 창에 맞춘다
        self._offset_x = self._offset_y = 0
        self._redraw()
        if not self._scan_on and self._late_orig is not None:
            late, self._late_orig = self._late_orig, None
            self._on_original_loaded(late)

    def set_marks(self, shown: Optional["ScanShown"]) -> None:
        """Scan 사진 **자체**를 연 뷰어 — 그 원본과 안에 든 Defect 상자 전부로 바꾼다(:func:`photo_menu.open_large` 가
        뒤에서 읽어 준다, 사용자 요청 2026-12-08 'Scan 을 켜면 그 안 Defect 가 다 체크').  상자는 원본 픽셀이라 그림도
        원본 그대로 둔다 — 원본 디코드(상한 축소)는 멈춘다.  ``None`` · 빈 그림이면 그대로(그냥 크게 보기)."""
        if shown is None or shown.image is None or shown.image.isNull():
            return
        pix = QPixmap.fromImage(shown.image)
        if pix.isNull():
            return
        ld, self._loader = self._loader, None
        if ld is not None:                      # 늦게 온 원본이 줄인 그림으로 바꿔 상자가 어긋나지 않게
            try:
                ld.signals.loaded.disconnect(self._on_original_loaded)
                ld.signals.failed.disconnect(self._on_original_failed)
            except (TypeError, RuntimeError):
                pass
        self._stop_zoom_anim()                  # 굴리던 확대를 옛 그림 기준으로 끝낸 뒤 배율을 옮긴다
        if self._pix.width() > 0:
            self._scale *= self._pix.width() / float(pix.width())   # 화면 크기가 튀지 않게
        self._pix, self._orig = pix, shown.image
        self._marks_on = True
        self._overlay = None if shown.box is None else tuple(shown.box)
        self._others = tuple(tuple(b) for b in shown.others)
        self._sync_box_button()
        self._redraw()
        act, self._wait_orig = self._wait_orig, None
        if act is not None:                     # 원본을 기다리던 복사 · 자르기 — 이제 원본이 있다
            if self._hint.text() == i18n.KO.VIEWER_ORIG_WAIT:
                self._hint.setText(i18n.KO.VIEWER_HINT)
            act()

    def _has_boxes(self) -> bool:
        return self._overlay is not None or bool(self._others)

    # -- 복사(원본 화질) -------------------------------------------------
    def _after_original(self, action) -> bool:
        """원본이 있으면 True(바로 진행).  아직이면 백그라운드 디코드가 끝난 뒤 ``action`` 을 부르게 맡기고 False."""
        if self._orig is not None and not self._orig.isNull():
            return True
        self._wait_orig = action
        self._hint.setText(i18n.KO.VIEWER_ORIG_WAIT)
        if self._loader is None or not self._loader.isRunning():
            self._start_original_load(force=True)
        return False

    def _flash(self, text: str) -> None:
        """짧은 알림 — 앱 공용 토스트(`motion.flash_text`, 사진 정보 · GL 과 같다).  힌트 줄은 그대로."""
        from .. import motion
        motion.flash_text(self._toast, text, hold_ms=_TOAST_MS)

    def _copy_original(self) -> None:
        if not self._after_original(self._copy_original):
            return
        QApplication.clipboard().setImage(self._orig)
        self._flash(i18n.KO.VIEWER_COPIED_FULL)

    def _toggle_crop(self) -> None:
        self._crop_mode = not self._crop_mode
        self._crop_a = self._crop_b = None
        self._btn_crop.setText(i18n.KO.VIEWER_CROP_CANCEL if self._crop_mode
                               else i18n.KO.VIEWER_CROP)
        self._label.setCursor(Qt.CursorShape.CrossCursor if self._crop_mode
                              else Qt.CursorShape.ArrowCursor)
        self._hint.setText(i18n.KO.VIEWER_CROP_HINT if self._crop_mode
                           else i18n.KO.VIEWER_HINT)
        self._redraw()

    def _crop_fraction(self) -> Optional[tuple]:
        """드래그한 사각형을 화면용 사진의 비율 좌표 ``(왼, 위, 오른, 아래)`` 로 — 원본이 늦게 와도 같은 자리를 자른다."""
        if self._crop_a is None or self._crop_b is None:
            return None
        pw, ph = self._pix.width(), self._pix.height()
        if pw <= 0 or ph <= 0:
            return None
        cw, ch = self._view_size()
        sc = float(self._scale)
        x0 = (cw - pw * sc) / 2 + self._offset_x
        y0 = (ch - ph * sc) / 2 + self._offset_y
        ax, ay = (self._crop_a.x() - x0) / sc / pw, (self._crop_a.y() - y0) / sc / ph
        bx, by = (self._crop_b.x() - x0) / sc / pw, (self._crop_b.y() - y0) / sc / ph
        return min(ax, bx), min(ay, by), max(ax, bx), max(ay, by)

    def _copy_crop(self, frac: tuple) -> None:
        """비율 좌표를 **원본 픽셀 좌표**로 바꿔 잘라 클립보드에 넣는다(화면 배율·상한과 무관)."""
        if not self._after_original(lambda: self._copy_crop(frac)):
            return
        orig = self._orig
        import math
        left = max(0, int(math.floor(frac[0] * orig.width())))
        top = max(0, int(math.floor(frac[1] * orig.height())))
        right = min(orig.width(), int(math.ceil(frac[2] * orig.width())))
        bottom = min(orig.height(), int(math.ceil(frac[3] * orig.height())))
        if right - left < 2 or bottom - top < 2:
            return
        crop = orig.copy(QRect(left, top, right - left, bottom - top))
        if not crop.isNull():
            QApplication.clipboard().setImage(crop)
            self._flash(i18n.KO.VIEWER_COPIED_CROP.format(w=crop.width(), h=crop.height()))

    def _finish_crop(self) -> None:
        frac = self._crop_fraction()
        self._crop_mode = False
        self._crop_a = self._crop_b = None
        self._btn_crop.setText(i18n.KO.VIEWER_CROP)
        self._label.setCursor(Qt.CursorShape.ArrowCursor)
        self._hint.setText(i18n.KO.VIEWER_HINT)
        self._redraw()
        if frac is not None:
            self._copy_crop(frac)

    def _toggle_box(self) -> None:
        if not self._has_boxes():          # 박스가 없는 사진(B 키) — 아무 일도 하지 않는다
            return
        self._show_box = not self._show_box
        self._btn_box.setText(i18n.KO.VIEWER_BOX_OFF if self._show_box
                              else i18n.KO.VIEWER_BOX_ON)
        self._redraw()

    def _sync_box_button(self) -> None:
        """박스 끄고 켜기 버튼은 박스가 있는 그림을 보는 동안만 보인다."""
        self._btn_box.setVisible(self._has_boxes())

    # -- 원본 화질로 교체 ------------------------------------------------
    def _start_original_load(self, force: bool = False) -> None:
        """원본을 백그라운드에서 디코드.  헤드리스면 건너뛴다(테스트 결정성) — 복사·자르기가 기다릴 때(``force``)만 돈다."""
        import os
        if not force and os.environ.get("QT_QPA_PLATFORM", "") == "offscreen":
            return
        self._loader = _spawn_original_loader(self._path)
        self._loader.signals.loaded.connect(self._on_original_loaded)
        self._loader.signals.failed.connect(self._on_original_failed)

    def _on_original_failed(self) -> None:
        """원본을 못 읽었다 — 기다리던 복사·자르기를 그만두고 힌트를 되돌린다."""
        if self._wait_orig is not None:
            self._wait_orig = None
            self._hint.setText(i18n.KO.VIEWER_HINT)

    def closeEvent(self, e):  # noqa: N802
        """닫힐 때 로더 연결을 끊는다 — 죽어 가는 위젯으로 tick 이 들어가지 않게.

        스레드 자체는 기다리지 않는다(`_LIVE_LOADERS` 가 수명을 책임진다) —
        디코드가 끝날 때까지 닫기를 붙잡아 두면 그게 곧 UI 멈춤이다."""
        ld = self._loader
        if ld is not None:
            try:
                ld.signals.loaded.disconnect(self._on_original_loaded)
                ld.signals.failed.disconnect(self._on_original_failed)
            except (TypeError, RuntimeError):
                pass
            self._loader = None
        super().closeEvent(e)

    def _on_original_loaded(self, img: "QImage") -> None:
        """워커가 준 QImage → (메인 스레드에서) QPixmap 으로 교체.

        ★ 배율을 픽셀 비율로 나눠 준다 — 안 그러면 화질이 좋아지는 순간 사진이
        갑자기 몇 배로 커진다.  사용자가 이미 줌/팬 했더라도 화면은 그대로다."""
        if img.isNull():
            return
        if self._marks_on:              # Scan 사진 자체에 상자를 그리는 중 — 원본은 이미 있다(줄인 그림이면 상자가 어긋난다)
            return
        if self._scan_on:               # Scan 을 보는 중 — 늦게 온 Color 원본은 Color 로 돌아갈 때 적용한다
            self._late_orig = img
            return
        self._orig = img                # 복사용 — 아래 상한 축소 전의 원본
        act, self._wait_orig = self._wait_orig, None
        if act is not None:             # 원본을 기다리던 복사·자르기를 이어서 한다
            if self._hint.text() == i18n.KO.VIEWER_ORIG_WAIT:
                self._hint.setText(i18n.KO.VIEWER_HINT)     # 알림은 토스트가 — 기다림 문구만 거둔다
            act()
        # 지나치게 큰 원본은 뷰포트의 몇 배 선까지만 — 휠 줌 응답을 지키기 위해.
        cap = self._WORK_OVERSAMPLE * max(1, self.width(), self.height())
        if max(img.width(), img.height()) > cap:
            img = img.scaled(cap, cap, Qt.AspectRatioMode.KeepAspectRatio,
                             Qt.TransformationMode.SmoothTransformation)
        pix = QPixmap.fromImage(img)
        if pix.isNull() or self._pix.width() <= 0:
            return
        self._stop_zoom_anim()
        self._scale *= self._pix.width() / float(pix.width())
        self._pix = pix
        self._redraw()

    # -- 배율 ------------------------------------------------------------
    def _view_size(self) -> tuple[int, int]:
        """사진이 실제로 놓이는 칸의 크기.

        ★ **다이얼로그 크기를 쓰면 안 된다.**  하단 조작 힌트 줄만큼 라벨이 짧아서,
          다이얼로그 크기로 맞춘 캔버스를 그 라벨에 넣으면 중앙 정렬이 **위아래를
          균등하게 잘라 낸다** — 사용자는 사진이 잘린 줄도 모른다.

        레이아웃이 아직 안 돌아 라벨 크기를 못 믿을 때만 힌트 줄이 차지할 높이를
        빼서 어림한다(`_redraw` 는 그 경우 맞춤을 확정하지 않고 다시 잰다)."""
        w, h = self._label.width(), self._label.height()
        if w > 1 and h > 1:
            return w, h
        lay = self.layout()
        reserve = self._hint.sizeHint().height()
        if lay is not None:
            m = lay.contentsMargins()
            reserve += lay.spacing() + m.top() + m.bottom()
        return max(1, self.width()), max(1, self.height() - reserve)

    def _fit_to_view(self) -> None:
        vw, vh = self._view_size()
        self._scale = fit_scale(self._pix.width(), self._pix.height(), vw, vh)
        self._offset_x = 0
        self._offset_y = 0

    def showEvent(self, e):  # noqa: N802
        super().showEvent(e)
        self._redraw()

    def resizeEvent(self, e):  # noqa: N802
        self._redraw()
        super().resizeEvent(e)

    def fit_now(self) -> None:
        """F — 처음 크기(창에 꽉 맞춤)로 되돌리고 이동도 푼다."""
        self._stop_zoom_anim()
        self._fit_to_view()
        self._redraw()

    def _zoom_plan(self, factor: float, anchor: QPoint):
        """(새 배율, 사진 점 u·v) — 커서 아래 사진 점이 제자리에 머문다.  바뀌지 않으면 None."""
        old = self._scale
        new = max(_SCALE_MIN, min(_SCALE_MAX, old * factor))
        if new == old:
            return None
        uv = photo_point((anchor.x(), anchor.y()), old, (self._offset_x, self._offset_y),
                         self._view_size(), (self._pix.width(), self._pix.height()))
        return new, uv

    def _apply_zoom(self, scale: float, anchor: QPoint, uv) -> None:
        self._offset_x, self._offset_y = offset_keeping(
            (anchor.x(), anchor.y()), uv, scale, self._view_size(),
            (self._pix.width(), self._pix.height()))
        self._scale = scale

    def wheelEvent(self, e):  # noqa: N802
        # ★ 커서 아래의 사진 점이 제자리에 머물도록 오프셋을 보정한다 — 사진 중앙 기준이
        #   아니라 마우스 기준 확대/축소.  캔버스 = 라벨 크기라 라벨 좌표가 곧 캔버스 좌표다.
        # 휠 한 칸은 비교 창처럼 ``DUR_ZOOM_STEP`` 에 걸쳐 부드럽게 넘긴다(점검 S6).  크롭 중에는
        # 끌던 구역이 움직이는 사진 위에서 어긋나지 않게 바로 바꾼다.
        from .. import motion
        factor = _ZOOM_STEP if e.angleDelta().y() > 0 else 1.0 / _ZOOM_STEP
        anchor = self._label.mapFrom(self, e.position().toPoint())
        e.accept()
        if self._crop_mode or not motion.enabled():
            self._stop_zoom_anim()
            plan = self._zoom_plan(factor, anchor)
            if plan is not None:
                self._apply_zoom(plan[0], anchor, plan[1])
                self._redraw()
            return
        self._animate_zoom(factor, anchor)

    def _stop_zoom_anim(self) -> None:
        anim = getattr(self, "_zoom_anim", None)
        if anim is not None and anim.state() == anim.State.Running:
            anim.stop()
            self._apply_zoom(self._zoom_goal, *self._zoom_anchor)
            self._redraw()

    def _animate_zoom(self, factor: float, anchor: QPoint) -> None:
        """연속으로 굴리면 **목표에서** 다음 칸을 계산한다(비교 창 ``_Pane._animate_zoom`` 과 같은 규칙)."""
        from .. import motion
        anim = getattr(self, "_zoom_anim", None)
        shown = (self._scale, self._offset_x, self._offset_y)
        if anim is not None and anim.state() == anim.State.Running:
            anim.stop()
            self._apply_zoom(self._zoom_goal, *self._zoom_anchor)
            shown = (self._scale, self._offset_x, self._offset_y)
        plan = self._zoom_plan(factor, anchor)
        if plan is None:
            return
        self._zoom_from = shown[0]
        self._zoom_goal, uv = plan
        self._zoom_anchor = (anchor, uv)
        if anim is None:
            # tick 이 건드리는 것은 부모(이 뷰어)뿐 — 모듈 수명 규약.
            anim = QVariantAnimation(self)
            anim.setStartValue(0.0)
            anim.setEndValue(1.0)
            anim.setEasingCurve(motion.EASE_PRIMARY)
            anim.valueChanged.connect(self._zoom_tick)
            self._zoom_anim = anim
        anim.setDuration(motion.DUR_ZOOM_STEP)
        anim.start()

    def _zoom_tick(self, t) -> None:
        t = float(t)
        z = self._zoom_from + (self._zoom_goal - self._zoom_from) * t
        if t >= 1.0:
            z = self._zoom_goal
        self._apply_zoom(z, *self._zoom_anchor)
        self._redraw()

    def _label_pos(self, e) -> QPoint:
        return self._label.mapFrom(self, e.position().toPoint())

    def mousePressEvent(self, e):  # noqa: N802
        if e.button() != Qt.MouseButton.LeftButton:
            return
        if self._crop_mode:
            self._crop_a = self._crop_b = self._label_pos(e)
            return
        self._last_drag = e.position().toPoint()

    def mouseMoveEvent(self, e):  # noqa: N802
        if self._crop_mode:
            if self._crop_a is not None:
                self._crop_b = self._label_pos(e)
                self._redraw()
            return
        if self._last_drag is not None:
            cur = e.position().toPoint()
            self._offset_x += cur.x() - self._last_drag.x()
            self._offset_y += cur.y() - self._last_drag.y()
            self._last_drag = cur
            self._redraw()

    def mouseReleaseEvent(self, e):  # noqa: N802
        if self._crop_mode and self._crop_a is not None:
            self._crop_b = self._label_pos(e)
            self._finish_crop()
            return
        self._last_drag = None

    def _redraw(self) -> None:
        if not hasattr(self, "_label"):     # 만들다 실패한 창(위 __init__) — 그릴 것이 없다
            return
        # ★ 맞춤은 **그리기 직전에, 딱 한 번** 한다.  showEvent/resizeEvent 어느
        #   쪽이 먼저 오는지는 이 뷰어가 어떻게 띄워지느냐에 달려 있고(시트 호스트는
        #   setGeometry 로 자식에 동기 리사이즈를, 독립 창은 표시 후 리사이즈를 준다),
        #   둘 중 하나에만 걸어 두면 나머지 경로에서 배율 1.0 인 채로 첫 프레임이
        #   그려진다 — 바로 그게 '크게 보기인데 작다' 였다.
        # ★ 맞춤은 **라벨 크기를 실제로 알게 된 뒤에** 확정한다.  레이아웃이 아직
        #   안 돌았으면 어림값으로 한 번 그리되 `_fitted` 를 세우지 않아, 진짜 크기가
        #   생기는 다음 그리기에서 다시 맞춘다(사용자 조작 전이라 덮어써도 안전하다).
        # ★ 재기 전에 레이아웃을 **한 번 돌린다.**  배치되지 않은 자식 위젯의 기본
        #   지오메트리는 Qt 기본값 100×30 이고, 그 값도 `> 1` 을 통과한다 — 즉 크기를
        #   모르는 상태가 '안다' 로 읽혔다.  표시 전에 `_redraw` 가 먼저 오면
        #   (원본 디코드가 빨리 끝난 경우) 100×30 에 맞춘 배율이 `_fitted` 로 굳어
        #   전체화면 뷰어에 썸네일만 한 사진이 남는다 — 바로 그 증상이다.
        if not self._fitted and self.width() > 0 and self.height() > 0:
            lay = self.layout()
            if lay is not None:
                lay.activate()
            self._fitted = self._label.width() > 1 and self._label.height() > 1
            self._fit_to_view()
        cw, ch = self._view_size()
        pw, ph = self._pix.width(), self._pix.height()
        sc = float(self._scale)
        # 사진 좌상단의 캔버스 좌표 — 단순 중앙 + offset.  캔버스는 **사진이 놓이는 칸**
        # 크기다(`_view_size`).
        x = (cw - pw * sc) / 2 + self._offset_x
        y = (ch - ph * sc) / 2 + self._offset_y
        canvas = QPixmap(cw, ch)
        canvas.fill(QColor(theme.VIEWER_BG))
        p = QPainter(canvas)
        if sc >= 1.0:
            # ★ 확대(≥100%)는 **원본 픽셀에서 보이는 영역만** 바로 그린다.  전체를 배율만큼
            #   키운 뒤 자르면 수만 px 비트맵이 되어 메모리·속도가 무너지고, 상한에 걸려
            #   흐려진다 — 이쪽은 어떤 배율에서도 원본 화질이며 비용은 화면 크기에 비례한다.
            sx0 = max(0.0, -x / sc)
            sy0 = max(0.0, -y / sc)
            sx1 = min(float(pw), (cw - x) / sc)
            sy1 = min(float(ph), (ch - y) / sc)
            if sx1 > sx0 and sy1 > sy0:
                src = QRectF(sx0, sy0, sx1 - sx0, sy1 - sy0)
                dst = QRectF(x + sx0 * sc, y + sy0 * sc,
                             (sx1 - sx0) * sc, (sy1 - sy0) * sc)
                p.drawPixmap(dst, self._pix, src)
        else:
            # ★ 축소는 스케일 결과를 한 장 캐시한다.  드래그 팬은 offset 만 바뀌는데도 매
            #   마우스 이벤트마다 수천 px 를 SmoothTransformation 으로 다시 줄이고 있었다.
            #   무효화 지점은 `_pix` 와 `_scale` 뿐이다(맞춤·휠 줌·원본 교체).
            key = (self._pix.cacheKey(), round(sc, 6))
            if getattr(self, "_scaled_key", None) == key:
                scaled = self._scaled_cache
            else:
                scaled = self._pix.scaled(
                    max(1, int(pw * sc)), max(1, int(ph * sc)),
                    Qt.AspectRatioMode.KeepAspectRatio,
                    Qt.TransformationMode.SmoothTransformation)
                self._scaled_key = key
                self._scaled_cache = scaled
            p.drawPixmap(int(round(x)), int(round(y)), scaled)
        if self._has_boxes() and self._show_box:
            # 다른 Defect 는 노랑 가는 선, 고른 Defect 는 빨강 굵은 선이 맨 위(사용자 결정 R1) — 흑백
            # 사진 위에서도 보이게 검은 테두리로 감싼다(선 두께는 확대 배율과 무관한 화면 픽셀).
            # 고른 Defect 는 다른 Defect 목록에도 들어 있다 — 좌표 출처(Surface.flt · INI)가 달라 1px
            # 어긋날 수 있어, 거의 같은 자리면 노랑으로 또 그리지 않는다.
            p.setBrush(Qt.BrushStyle.NoBrush)
            # 고른 Defect 가 없으면(Scan 사진 자체를 열었을 때) 전부 노랑이다.
            drawn = [(b, theme.VIEWER_BOX, _BOX_PX - 1) for b in self._others
                     if self._overlay is None or not _same_box(b, self._overlay)]
            if self._overlay is not None:
                drawn.append((self._overlay, theme.VIEWER_PICK, _BOX_PX))
            for box, color, width in drawn:
                left, top, ow, oh = scan_image.mark_box(box)
                rect = QRectF(x + left * sc, y + top * sc,
                              max(1.0, ow * sc), max(1.0, oh * sc))
                casing = QPen(QColor(0, 0, 0, 230))
                casing.setWidth(width + 2)
                p.setPen(casing)
                p.drawRect(rect)
                line = QPen(QColor(color))
                line.setWidth(width)
                p.setPen(line)
                p.drawRect(rect)
        if self._crop_a is not None and self._crop_b is not None:
            r = QRect(self._crop_a, self._crop_b).normalized()
            p.setBrush(Qt.BrushStyle.NoBrush)
            for color, width in ((QColor(0, 0, 0, 230), _BOX_PX + 2),
                                 (QColor(theme.VIEWER_BOX), _BOX_PX)):
                pen = QPen(color)
                pen.setWidth(width)
                pen.setStyle(Qt.PenStyle.DashLine)
                p.setPen(pen)
                p.drawRect(r)
        p.end()
        self._label.setPixmap(canvas)


# ---------------------------------------------------------------------------
class ZoomWindow(QDialog):
    """Slot 내 사진 전체를 mid 크기로 보여주는 다이얼로그."""

    # action_requested: (action_id, list[ImageItem])
    action_requested = pyqtSignal(str, list)

    def __init__(self,
                 slot_name: str,
                 items: Iterable[ImageItem],
                 source: str,
                 *,
                 already_matched_items: Iterable[ImageItem] = (),
                 view_only: bool = False,
                 actions=None,
                 title: Optional[str] = None,
                 parent=None) -> None:
        super().__init__(parent)
        self._custom_actions = list(actions) if actions else None
        # 닫는 즉시 C++ 위젯 해제 — 매번 열 때마다 부모에 누적되지 않도록.
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        self._view_only = bool(view_only)
        self._slot = slot_name
        self._items = list(items)
        self._already_matched = list(already_matched_items)
        self._source = source
        self._tiles: list[_MidTile] = []
        self._selected: list[ImageItem] = []

        title_fmt = {
            SOURCE_TARGET: i18n.KO.ZOOM_TITLE_TARGETS,
            SOURCE_EXCLUDED: i18n.KO.ZOOM_TITLE_EXCLUDED,
            SOURCE_CANDIDATES: i18n.KO.ZOOM_TITLE_CANDIDATES,
        }[source]
        if title:
            title_fmt = title
        self.setWindowTitle(title_fmt.format(slot=slot_name))
        self._resize_within_screen(1280, 800)

        # ★ 창 제어(최소화/최대화/F11) 헬퍼를 부르지 않는다 — 이 다이얼로그는
        #   별도 OS 창이 아니라 **메인 창 안의 시트**로 뜬다(widgets/sheet_host.py).
        #   최대화·전체화면은 메인 창이 담당한다.

        self._build()

    @staticmethod
    def _screen_available(parent) -> tuple[int, int]:
        """다이얼로그가 띄워질 모니터의 ‘작업 영역(taskbar 제외)’ 크기."""
        scr = None
        if parent is not None and hasattr(parent, "screen"):
            scr = parent.screen()
        if scr is None:
            scr = QApplication.primaryScreen()
        if scr is None:
            return (1280, 800)
        g = scr.availableGeometry()
        return (g.width(), g.height())

    def _resize_within_screen(self, w: int, h: int) -> None:
        sw, sh = self._screen_available(self.parent())
        # 모니터의 90% 까지만 차지 → 다이얼로그 옆 / 작업표시줄이 가려지지 않도록.
        self.resize(min(w, int(sw * 0.9)), min(h, int(sh * 0.9)))

    # ------------------------------------------------------------------
    def _build(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(16, 16, 16, 16)
        root.setSpacing(10)

        # 액션 바
        bar = QHBoxLayout()
        bar.setSpacing(8)

        if self._view_only:
            # 액션 없음 — 단순 확대 뷰어.
            self._btn_a = self._btn_b = None  # type: ignore[assignment]
        elif self._custom_actions:
            # S2 — 같은 패널의 [여러 장 고르기] 와 같은 단추 한 벌(이름 · 색).
            btns = []
            for aid, label, role in self._custom_actions[:2]:
                b = NeonButton(label, role=role)
                b.clicked.connect(lambda _=False, a=aid: self._emit(a))
                btns.append(b)
            self._btn_a = btns[0]
            self._btn_b = btns[1] if len(btns) > 1 else None  # type: ignore[assignment]
        elif self._source == SOURCE_TARGET:
            self._btn_a = NeonButton(i18n.KO.ZOOM_BTN_EXCLUDE, role="danger")
            self._btn_b = NeonButton(i18n.KO.ZOOM_BTN_TO_CENTER, role="warn")
            self._btn_a.clicked.connect(lambda: self._emit("exclude"))
            self._btn_b.clicked.connect(lambda: self._emit("recenter"))
        elif self._source == SOURCE_EXCLUDED:
            self._btn_a = NeonButton(i18n.KO.ZOOM_BTN_TO_TARGET, role="primary")
            self._btn_b = NeonButton(i18n.KO.ZOOM_BTN_TO_CENTER, role="warn")
            self._btn_a.clicked.connect(lambda: self._emit("verify"))
            self._btn_b.clicked.connect(lambda: self._emit("recenter"))
        elif self._source == SOURCE_CANDIDATES:
            # Stage 2 의 +N 후보 — 단일 선택으로 매칭 확정 가능 (#2)
            self._btn_a = NeonButton(i18n.KO.ZOOM_BTN_PICK_MATCH, role="primary")
            self._btn_a.clicked.connect(lambda: self._emit("pick"))
            # 좁은 노트북 화면에서도 라벨이 잘리지 않도록 최소 폭 확보.
            self._btn_a.setMinimumWidth(220)
            self._btn_b = None  # type: ignore[assignment]
        else:
            self._btn_a = self._btn_b = None  # type: ignore[assignment]

        if self._btn_a is not None:
            self._btn_a.setEnabled(False)
            # 라벨이 잘리지 않도록 sizeHint 를 최소값으로 보장.
            self._btn_a.setMinimumWidth(
                max(self._btn_a.sizeHint().width(),
                    self._btn_a.minimumWidth())
            )
            bar.addWidget(self._btn_a)
        if self._btn_b is not None:
            self._btn_b.setEnabled(False)
            self._btn_b.setMinimumWidth(
                max(self._btn_b.sizeHint().width(),
                    self._btn_b.minimumWidth())
            )
            bar.addWidget(self._btn_b)
        bar.addStretch(1)
        # 하는 일은 창을 닫는 것뿐이다 — "확인" 은 선택해 둔 사진에 액션이 적용된다는
        # 오해를 부른다.  메시지 시트의 닫기와 같은 낱말을 쓴다.
        close = NeonButton(i18n.KO.MSG_BTN_CLOSE, role="ghost")
        close.clicked.connect(self.accept)
        bar.addWidget(close)
        root.addLayout(bar)

        # 그리드 (스크롤) — ★ 지역 변수로 두지 않는다.  창 폭에 맞춰 열 수를 다시
        #   계산하려면 리사이즈 때 이 셋에 닿아야 한다.
        self._scroll = QScrollArea(self)
        self._scroll.setWidgetResizable(True)
        self._scroll.setHorizontalScrollBarPolicy(
            Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        host = QWidget()
        self._scroll.setWidget(host)
        self._grid = QGridLayout(host)
        self._grid.setContentsMargins(4, 4, 4, 4)
        self._grid.setSpacing(10)

        # 배치 대상을 순서대로 모은다 — 구분선(sep)은 한 줄을 통째로 쓰므로 따로 표시.
        self._flow: list[tuple[QWidget, bool]] = []      # (위젯, 한 줄 전체 차지)
        for item in self._items:
            tile = _MidTile(item, dim=False, parent=host)
            tile.toggled.connect(self._on_toggle)
            tile.view_requested.connect(self._open_fullscreen)
            self._tiles.append(tile)
            self._flow.append((tile, False))

        # 이미 매칭된 항목들 (Phase B 시나리오) — 회색 처리 후 클릭 가능
        if self._already_matched:
            sep = QLabel(i18n.KO.INFO_ALREADY_MATCHED_SECTION, host)
            sep.setProperty("role", "muted")
            self._flow.append((sep, True))
            for item in self._already_matched:
                self._flow.append((_MidTile(item, dim=True, parent=host), False))

        self._active_cols = 0
        self._relayout_tiles()
        root.addWidget(self._scroll, stretch=1)

    # ------------------------------------------------------------------
    def _effective_cols(self) -> int:
        """★ 열 수를 3 으로 고정하면 800px 창(최소 지원 폭)에서 세 번째 열이 잘리고
        가로 스크롤이 생겼다.  뷰포트 폭에 맞춰 줄이되 3 을 넘지는 않는다."""
        vp = self._scroll.viewport().width() if self._scroll is not None else 0
        if vp <= 0:
            vp = max(self.width() - 40, 1)
        return max(1, min(3, columns_for_width(vp, _MidTile.TILE_W,
                                               self._grid.spacing())))

    def _relayout_tiles(self) -> None:
        cols = self._effective_cols()
        if cols == self._active_cols:
            return                       # ★ 열 수가 바뀔 때만 재배치(드래그마다 재조립 금지)
        self._active_cols = cols
        while self._grid.count():
            self._grid.takeAt(0)
        row = col = 0
        for widget, full_row in self._flow:
            if full_row:
                if col:
                    row += 1
                    col = 0
                self._grid.addWidget(widget, row, 0, 1, cols)
                row += 1
                continue
            self._grid.addWidget(widget, row, col)
            col += 1
            if col >= cols:
                col = 0
                row += 1

    def resizeEvent(self, event):  # noqa: N802
        super().resizeEvent(event)
        self._relayout_tiles()

    def showEvent(self, event):  # noqa: N802
        """레이아웃이 자리를 잡은 **뒤에** 열 수를 한 번 더 계산한다.

        ★ 이게 없으면 창 폭과 무관하게 **1열로 굳는다.**  생성자에서 부르는
        `_relayout_tiles` 는 스크롤 뷰포트가 아직 기본값(98px)이라 1열을 내고,
        show 때 배달되는 (밀린) 첫 resize 도 레이아웃 활성화 **전**이라 뷰포트가
        여전히 낡은 값이다 — 그래서 `cols == self._active_cols` 가드에 걸려
        재배치를 건너뛴다.  그 뒤로는 resizeEvent 가 오지 않으므로 사용자가 창
        크기를 직접 바꾸기 전까지 1열로 남는다(고정 3열이던 예전보다 나쁘다).
        같은 함정을 `bulk_select_dialog`·`slot_select_dialog` 는 지연 재배치로
        피하고 있는데 이 창만 빠져 있었다.
        """
        super().showEvent(event)
        # ★ 부모 있는 타이머 — 창이 그 한 틱 사이에 닫혀도 함께 죽는다(정적 singleShot 금지).
        t = QTimer(self)
        t.setSingleShot(True)
        t.timeout.connect(self._relayout_tiles)
        t.start(0)

    # ------------------------------------------------------------------
    def _on_toggle(self, item: ImageItem, selected: bool) -> None:
        if selected:
            if item not in self._selected:
                self._selected.append(item)
        else:
            if item in self._selected:
                self._selected.remove(item)
        any_sel = bool(self._selected)
        if self._btn_a is not None:
            self._btn_a.setEnabled(any_sel)
        if self._btn_b is not None:
            self._btn_b.setEnabled(any_sel)

    def _emit(self, action: str) -> None:
        if not self._selected:
            return
        self.action_requested.emit(action, list(self._selected))
        # 처리 후 즉시 닫는다 — 호출자가 데이터 갱신 후 다시 열도록
        self.accept()

    def _open_fullscreen(self, item: ImageItem) -> None:
        photo_menu.open_large(self, item.path)
