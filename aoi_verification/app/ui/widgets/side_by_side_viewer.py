"""좌(기준)·우(후보) 나란히 크게보기 뷰어 (#1e/#4).

기준 사진은 고정하고, 후보를 이전/다음으로 순환하며 비교한다.  두 이미지 모두
원본 파일을 직접 디코드해 ‘최고 화질’ 로 보여준다(팝업이므로 비용 허용).
선택적으로 하단에 액션 버튼(예: ‘이 후보로 선택/매치’)을 두고, 누르면 현재
후보 ``ImageItem`` 을 ``action_requested`` 로 내보내고 닫는다.

매치 검토에서는 ``rows=True`` 로 연다 — 창을 닫지 않고 목록의 앞 · 다음 줄로 넘어가고, 고른 것도 창을 닫지
않는다(현택님 고르심 2026-12-31).  이 창은 줄을 모른다: 넘기라 · 고쳤다고 알리기만 하고, 무엇을 보일지는
부른 쪽이 :meth:`SideBySideViewer.show_row` 로 준다.
"""

from __future__ import annotations

import os
from pathlib import Path
from typing import List, Optional, Tuple

from PyQt6.QtCore import QPoint, QSize, Qt, QTimer, QVariantAnimation, pyqtSignal
from PyQt6.QtGui import (QColor, QKeySequence, QPainter, QPen, QPixmap, QShortcut)
from PyQt6.QtWidgets import (QApplication, QDialog, QHBoxLayout, QLabel,
                             QSizePolicy, QVBoxLayout, QWidget)

from ... import i18n
from ...models.slot import ImageItem
from .. import theme
from .neon_button import NeonButton


def _decode_original(path: Path) -> QPixmap:
    pix = QPixmap(str(path))
    if pix.isNull():
        pix = QPixmap(800, 600)
        pix.fill(QColor(theme.PANEL))
    return pix


def _decode_fast(path: Path) -> QPixmap:
    """먼저 얹을 그림 — 미리 만들어 둔 mid 캐시(~800px)가 있으면 그것을 쓴다.

    ★ 예전엔 후보를 넘길 때마다 원본을 통째로 디코드해 클릭당 0.5~2초씩 멈췄다.
    ★ 이 모듈은 의도적으로 `image_io`(numpy·PIL)를 **모듈 최상단에서 import 하지
      않는다** — 팝업 경로가 무거워지지 않게 한 격리다.  여기서만 지역 import 하고,
      캐시가 없거나 실패하면 곧바로 원본 디코드로 되돌아간다."""
    try:
        from ...utils import image_io
        pix = QPixmap(str(image_io.get_mid_path(path)))
        if not pix.isNull():
            return pix
    except Exception:
        pass
    return _decode_original(path)


def fit_scale(pix_w: int, pix_h: int, box_w: int, box_h: int) -> float:
    """이미지를 박스에 **꽉 채우는** 배율(비율 유지).  순수 함수 — 헤드리스 테스트용.

    전체화면 뷰어(``zoom_window``)도 이것을 가져다 쓴다(B3, 2026-12-05 — 예전엔 두 벌).  여기 두는 이유는
    이 모듈이 가볍기 때문이다 — ``zoom_window`` 는 image_io(numpy·PIL)를 끌고 와 거꾸로 가져오면 무거워진다.

    ★ 1.0 을 상한으로 두지 않는다.  '크게 보기'가 요구받는 것은 원본 픽셀 크기가
    아니라 **화면을 채우는 것**이다.  mid 캐시(긴 변 ≤800px)를 창 전체(≈1400px)
    한가운데 1:1 로 그리던 것이 정확히 '크게 보기인데 작다'는 버그였다."""
    if pix_w <= 0 or pix_h <= 0 or box_w <= 0 or box_h <= 0:
        return 1.0
    return min(box_w / float(pix_w), box_h / float(pix_h))


def offset_keeping(anchor_xy, uv, scale: float, view_wh, pix_wh) -> tuple[float, float]:
    """배율 ``scale`` 에서 사진 점 ``uv``(원본 픽셀)가 화면 점 ``anchor_xy`` 에 오는 이동량.

    사진은 칸 가운데 + 이동량에 놓인다.  비교 창 패널과 크게 보기 창이 함께 쓴다(점검 S6 — 예전엔 두 벌)."""
    (ax, ay), (u, v) = anchor_xy, uv
    (cw, ch), (pw, ph) = view_wh, pix_wh
    return (ax - u * scale - (cw - pw * scale) / 2,
            ay - v * scale - (ch - ph * scale) / 2)


def photo_point(anchor_xy, scale: float, off_xy, view_wh, pix_wh) -> tuple[float, float]:
    """화면 점 ``anchor_xy`` 아래의 사진 점(원본 픽셀) — :func:`offset_keeping` 의 역."""
    (ax, ay), (ox, oy) = anchor_xy, off_xy
    (cw, ch), (pw, ph) = view_wh, pix_wh
    return ((ax - ((cw - pw * scale) / 2 + ox)) / scale,
            (ay - ((ch - ph * scale) / 2 + oy)) / scale)


_TITLE_H = 24          # 좌우 패널 제목 줄 높이(px)
_ZOOM_STEP = 1.1
_SCALE_MIN = 0.02
_SCALE_MAX = 8.0


class PairCrossOut(QWidget):
    """'매치 없음' 으로 표시한 줄의 검증 사진 위에 긋는 빨간 사선(안 A).

    ★ 예전엔 표시해도 검증 사진·화살표·거리가 그대로라 **아직 짝이 있는 것처럼** 보였다
      (후보만 사라졌다).  사진을 옅게 덮고 사선을 그어 '이 짝은 지웠다' 를 그림으로 말한다.
    ★ 마우스를 받지 않는다 — 아래 사진의 우클릭 '크게 보기' 를 가리지 않게.
    """

    def __init__(self, parent: QWidget) -> None:
        super().__init__(parent)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self.hide()

    def paintEvent(self, event):  # noqa: N802
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        wash = QColor(theme.PANEL)
        wash.setAlpha(150)
        p.fillRect(self.rect(), wash)
        pen = QPen(QColor(theme.DANGER), 4)
        pen.setCapStyle(Qt.PenCapStyle.RoundCap)
        p.setPen(pen)
        m = max(6, self.width() // 12)
        p.drawLine(m, self.height() - m, self.width() - m, m)


class _Pane(QWidget):
    """제목 + 비율 유지로 꽉 채우는 이미지 라벨 (원본 화질) + 휠 확대/드래그 이동.

    확대는 **패널마다 따로**다(사용자 결정: "마우스 있는 쪽만").  기준을 그대로
    두고 후보만 파고들어 보는 비교가 가능해진다.
    """

    def __init__(self, title: str, parent=None) -> None:
        super().__init__(parent)
        self._pix: Optional[QPixmap] = None
        # 기준·후보가 동일한 크기로 보이도록 두 패널이 공유하는 목표 박스 (#3).
        self._box: Optional[QSize] = None
        # 맞춤 배율 대비 **배수**.  1.0 이면 기존과 똑같은 '박스에 꽉 맞춤' 경로를
        # 그대로 탄다(그 경로는 기존 테스트가 고정하고 있다).
        self._zoom = 1.0
        self._off_x = 0
        self._off_y = 0
        self._last_drag = None
        lay = QVBoxLayout(self)
        lay.setContentsMargins(6, 6, 6, 6)
        lay.setSpacing(4)
        self._title = QLabel(title, self)
        self._title.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._title.setProperty("role", "paneTitle")
        # 좌우 제목 높이를 같게 — 'µ' 같은 글리프가 줄 높이를 달리 만들어 사진이 2~3px 어긋났다.
        self._title.setFixedHeight(_TITLE_H)
        lay.addWidget(self._title)
        self._img = QLabel(self)
        self._img.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._img.setProperty("role", "viewerPane")
        # 크기 제약 없는 QLabel 에 라벨 크기로 스케일한 pixmap 을 넣으면
        # minimumSizeHint 이 그 pixmap 크기로 커져 리사이즈마다 창이 계속 커진다.
        # Ignored 정책 + 1×1 최소크기로 레이아웃 성장 피드백을 끊는다.
        self._img.setSizePolicy(QSizePolicy.Policy.Ignored,
                                QSizePolicy.Policy.Ignored)
        self._img.setMinimumSize(1, 1)
        lay.addWidget(self._img, stretch=1)
        self._crossed = PairCrossOut(self._img)
        over = QVBoxLayout(self._img)           # 사진 칸 크기를 늘 따라가게
        over.setContentsMargins(0, 0, 0, 0)
        over.addWidget(self._crossed)

    def set_crossed(self, on: bool) -> None:
        self._crossed.setVisible(on)

    def set_title(self, text: str) -> None:
        self._title.setText(text)

    def set_pixmap(self, pix: QPixmap) -> None:
        self._pix = pix
        self._redraw()

    def receive(self, _kind: str, pix: Optional[QPixmap]) -> None:
        """뒤에서 읽은 중간 이미지(`photo_tile.PhotoLoads`) — 못 읽었으면 보이던 대로 둔다."""
        if pix is not None:
            self.set_pixmap(pix)

    def set_target_box(self, box: QSize) -> None:
        """두 패널이 같은 박스에 맞춰 스케일하도록 공통 목표 크기 주입 (#3)."""
        self._box = box
        self._redraw()

    def img_size(self) -> QSize:
        return self._img.size()

    def resizeEvent(self, e):  # noqa: N802
        self._redraw()
        super().resizeEvent(e)

    # -- 확대/이동 ------------------------------------------------------
    def _zoom_plan(self, factor: float, anchor: Optional[QPoint]):
        """배수를 곱한 뒤의 (배수, 이동 x, 이동 y)와 그때 커서 아래 사진 점(원본 픽셀).

        ``anchor``(사진 라벨 좌표)가 있으면 **그 자리의 사진 점이 커서 아래에 그대로**
        남도록 이동을 정한다(12안) — 예전엔 가운데 기준이라 보려던 곳이 밀려났다.
        못 하면 None."""
        target = self._target_box()
        if self._pix is None or target is None:
            return None
        base = fit_scale(self._pix.width(), self._pix.height(),
                         target.width(), target.height())
        if base <= 0:
            return None
        eff = max(_SCALE_MIN, min(_SCALE_MAX, base * self._zoom * factor))
        zoom = eff / base
        if abs(zoom - 1.0) < 1e-6:
            # 맞춤으로 돌아왔으면 이동도 푼다 — 안 그러면 사진이 화면 밖에 남는다.
            return 1.0, 0, 0, None
        if anchor is None:
            return zoom, self._off_x, self._off_y, None
        view = (max(1, self._img.width()), max(1, self._img.height()))
        u, v = photo_point((anchor.x(), anchor.y()), base * self._zoom,
                           (self._off_x, self._off_y), view,
                           (self._pix.width(), self._pix.height()))
        return zoom, *self._offset_for(zoom, anchor, u, v), (u, v)

    def _offset_for(self, zoom: float, anchor: QPoint, u: float, v: float):
        """배수 ``zoom`` 에서 사진 점 (u, v) 가 ``anchor`` 에 오는 이동량."""
        target = self._target_box()
        base = fit_scale(self._pix.width(), self._pix.height(),
                         target.width(), target.height())
        ox, oy = offset_keeping((anchor.x(), anchor.y()), (u, v), base * zoom,
                                (max(1, self._img.width()), max(1, self._img.height())),
                                (self._pix.width(), self._pix.height()))
        return int(round(ox)), int(round(oy))

    def zoom_by(self, factor: float, anchor: Optional[QPoint] = None) -> None:
        """맞춤 배율 대비 배수를 곱한다.  **유효 배율**(맞춤×배수)로 클램프한다.

        휠 이벤트가 아니라 이 메서드가 확대의 단일 출구다 — 헤드리스에서 그대로
        부를 수 있다.  ``anchor`` 는 :meth:`_zoom_plan` 참조."""
        self._stop_zoom_anim()
        plan = self._zoom_plan(factor, anchor)
        if plan is None:
            return
        self._zoom, self._off_x, self._off_y, _uv = plan
        self._redraw()

    def fit(self) -> None:
        """처음 크기(박스에 꽉 맞춤)로 — 이동도 푼다."""
        self._stop_zoom_anim()
        self._zoom, self._off_x, self._off_y = 1.0, 0, 0
        self._redraw()

    def wheelEvent(self, e):  # noqa: N802
        from .. import motion
        factor = _ZOOM_STEP if e.angleDelta().y() > 0 else 1.0 / _ZOOM_STEP
        anchor = self._img.mapFrom(self, e.position().toPoint())
        e.accept()
        if not motion.enabled():
            self.zoom_by(factor, anchor)
            return
        self._animate_zoom(factor, anchor)

    def _stop_zoom_anim(self) -> None:
        anim = getattr(self, "_zoom_anim", None)
        if anim is not None and anim.state() == anim.State.Running:
            anim.stop()
            self._redraw()                      # 빠른 경로로 멈춘 그림을 매끈하게

    def _animate_zoom(self, factor: float, anchor: QPoint) -> None:
        """휠 한 칸을 ``DUR_ZOOM_STEP`` 에 걸쳐 커서 자리 기준으로 넘긴다(12안).

        연속으로 굴리면 **목표에서** 다음 칸을 계산한다 — 보이는 중간값에서 계산하면
        빠르게 굴릴수록 덜 커진다."""
        from .. import motion
        anim = getattr(self, "_zoom_anim", None)
        shown = (self._zoom, self._off_x, self._off_y)
        if anim is not None and anim.state() == anim.State.Running:
            # 지금 그려진 중간값 대신 목표 상태에서 다음 칸을 계산한다.
            self._zoom, self._off_x, self._off_y = self._zoom_goal
        plan = self._zoom_plan(factor, anchor)
        self._zoom, self._off_x, self._off_y = shown
        if plan is None:
            return
        zoom, ox, oy, uv = plan
        self._zoom_from = shown
        self._zoom_goal = (zoom, ox, oy)
        self._zoom_anchor = (anchor, uv)
        if anim is None:
            # tick 이 건드리는 것은 부모(이 패널)뿐 — 모듈 수명 규약.
            anim = QVariantAnimation(self)
            anim.setStartValue(0.0)
            anim.setEndValue(1.0)
            anim.setEasingCurve(motion.EASE_PRIMARY)
            anim.valueChanged.connect(self._zoom_tick)
            anim.finished.connect(self._redraw)   # 끝은 매끈한 축소로 다시 그린다
            self._zoom_anim = anim
        anim.stop()
        anim.setDuration(motion.DUR_ZOOM_STEP)
        anim.start()

    def _zoom_tick(self, t) -> None:
        t = float(t)
        z0, x0, y0 = self._zoom_from
        z1, x1, y1 = self._zoom_goal
        anchor, uv = self._zoom_anchor
        zoom = z0 + (z1 - z0) * t
        if uv is None or z1 == 1.0:
            ox, oy = int(round(x0 + (x1 - x0) * t)), int(round(y0 + (y1 - y0) * t))
        else:
            ox, oy = self._offset_for(zoom, anchor, *uv)
        if t >= 1.0:
            zoom, ox, oy = z1, x1, y1
        self._zoom, self._off_x, self._off_y = zoom, ox, oy
        self._redraw(fast=t < 1.0)

    def mousePressEvent(self, e):  # noqa: N802
        if e.button() == Qt.MouseButton.LeftButton:
            self._stop_zoom_anim()              # 끌기가 확대 꼬리에 덮이지 않게
            self._last_drag = e.position().toPoint()

    def mouseMoveEvent(self, e):  # noqa: N802
        if self._last_drag is None:
            return
        cur = e.position().toPoint()
        self._off_x += cur.x() - self._last_drag.x()
        self._off_y += cur.y() - self._last_drag.y()
        self._last_drag = cur
        self._redraw()

    def mouseReleaseEvent(self, e):  # noqa: N802
        self._last_drag = None

    # -- 그리기 ---------------------------------------------------------
    def _target_box(self) -> Optional[QSize]:
        """공통 박스가 있으면 그것(기준·후보 동일 크기), 없으면 라벨 크기."""
        box = self._box if (self._box is not None
                            and self._box.width() > 0
                            and self._box.height() > 0) else self._img.size()
        return box if (box.width() > 0 and box.height() > 0) else None

    def _redraw(self, fast: bool = False) -> None:
        """``fast`` — 확대 애니메이션 도중의 프레임.  원본을 매 프레임 매끈하게 줄이면
        무거워서 그동안만 빠른 축소를 쓰고, 끝 프레임을 매끈하게 다시 그린다."""
        if self._pix is None or self._pix.isNull():
            return
        target = self._target_box()
        if target is None:
            return
        if self._zoom == 1.0 and self._off_x == 0 and self._off_y == 0:
            # 기본(미확대) 경로는 예전 그대로 — 박스에 맞춘 픽스맵을 그냥 얹는다.
            self._img.setPixmap(self._pix.scaled(
                target,
                Qt.AspectRatioMode.KeepAspectRatio,
                Qt.TransformationMode.SmoothTransformation,
            ))
            return
        # 확대·이동 중에는 라벨 크기의 캔버스에 그려 넣는다(잘림 = 파고들어 보기).
        base = fit_scale(self._pix.width(), self._pix.height(),
                         target.width(), target.height())
        # ★ 드래그 팬은 오프셋만 바뀌는데 매 마우스 이벤트마다 **원본 해상도**를
        #   다시 줄이고 있었다(여기가 풀스크린 뷰어보다 무겁다 — 원본을 들고 있다).
        #   결과 배율이 같으면 만들어 둔 것을 그대로 쓴다.
        key = (self._pix.cacheKey(), round(base * self._zoom, 6),
               target.width(), target.height())
        if getattr(self, "_scaled_key", None) == key:
            scaled = self._scaled_cache
        elif fast:
            scaled = self._pix.scaled(
                max(1, int(self._pix.width() * base * self._zoom)),
                max(1, int(self._pix.height() * base * self._zoom)),
                Qt.AspectRatioMode.KeepAspectRatio,
                Qt.TransformationMode.FastTransformation,
            )
        else:
            scaled = self._pix.scaled(
                max(1, int(self._pix.width() * base * self._zoom)),
                max(1, int(self._pix.height() * base * self._zoom)),
                Qt.AspectRatioMode.KeepAspectRatio,
                Qt.TransformationMode.SmoothTransformation,
            )
            self._scaled_key = key
            self._scaled_cache = scaled
        cw = max(1, self._img.width())
        ch = max(1, self._img.height())
        canvas = QPixmap(cw, ch)
        canvas.fill(QColor(theme.PANEL))   # 사진 칸 여백 = 패널색(검은 띠 없음)
        p = QPainter(canvas)
        p.drawPixmap((cw - scaled.width()) // 2 + self._off_x,
                     (ch - scaled.height()) // 2 + self._off_y, scaled)
        p.end()
        self._img.setPixmap(canvas)


class SideBySideViewer(QDialog):
    """기준(좌) + 후보(우, 이전/다음 순환) 비교 팝업.

    ``candidates`` 는 ``(ImageItem, caption)`` 리스트(점수 등 캡션 포함).
    ``action_label`` 이 주어지면 하단에 액션 버튼을 두고, 클릭 시 현재 후보
    ``ImageItem`` 을 ``action_requested`` 로 emit 하고 닫는다.
    """

    action_requested = pyqtSignal(object)        # 현재 후보 ImageItem
    row_step = pyqtSignal(int)                   # ``rows`` — 앞 줄(-1) · 다음 줄(+1)
    no_match_toggled = pyqtSignal()              # ``rows`` — 보고 있는 줄을 '매치 없음' 으로 · 되돌리기

    def __init__(self,
                 ref_path: Path,
                 candidates: List[Tuple[ImageItem, str]],
                 start_index: int = 0,
                 *,
                 ref_caption: str = "",
                 action_label: Optional[str] = None,
                 rows: bool = False,
                 parent=None) -> None:
        super().__init__(parent)
        self._rows = bool(rows)
        self._row_text = ""             # '줄 12 / 96'
        self._unmatched = False
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        self.setModal(True)
        # ★ 여기서 `setStyleSheet("background-color: …")` 를 부르면 **자식 전체**가
        #   그 배경을 물려받아, 채운 버튼(role=primary)의 면이 시트 색으로 덮이고
        #   글자만 on_accent 로 남아 글씨가 배경에 묻힌다(상단 액션 버튼 실측).
        #   면은 QSS 의 `QDialog[role="sheet"]` 가 칠한다 — 인라인 금지.
        self.setProperty("role", "sheet")
        self._ref_path = Path(ref_path)
        self._candidates = list(candidates)
        self._idx = max(0, min(int(start_index), len(self._candidates) - 1)) \
            if self._candidates else 0
        # 빈 문자열 기본값 → 화면 문구는 i18n 에서 (인자 기본값에 한글을 굽지 않는다).
        self._ref_caption = ref_caption or i18n.KO.PANEL_MATCH_REF
        # 원본 화질 교체 로더 — 닫을 때 끊으려고 (loader, slot) 로 들고 있는다.
        self._loaders: list = []

        # ★ `setMaximumSize(주 모니터 크기)` 를 걸지 않는다 — 그것이 '크게 보기인데
        #   팝업이 작게 뜬다' 의 원인이었다(매치 검토 실측).  이 다이얼로그는 시트
        #   호스트가 **창 크기 - 8px** 로 배치하는데, 최대크기가 걸려 있으면 그
        #   배치가 잘려 창보다 작은 팝업이 된다.  주 모니터가 앱이 떠 있는 모니터보다
        #   작거나(다중 모니터) 창이 그보다 크면 그대로 재현된다.  화면 초과 성장을
        #   막는 일은 이미 `sheet_host._place` 가 한다 — 그것이 유일한 배치 주체다.
        scr = QApplication.primaryScreen()
        if scr is not None:
            # 호스트를 못 찾아 별도 창으로 폴백할 때만 쓰이는 초기 크기.
            g = scr.availableGeometry()
            self.resize(int(g.width() * 0.9), int(g.height() * 0.88))
        else:
            self.resize(1400, 850)
        # ★ 창 제어(최소화/최대화/F11) 헬퍼를 부르지 않는다 — 이 다이얼로그는
        #   별도 OS 창이 아니라 **메인 창 안의 시트**로 뜬다(widgets/sheet_host.py).
        #   최대화·전체화면은 메인 창이 담당한다.
        self._build(action_label)
        QShortcut(QKeySequence("Esc"), self, activated=self.close)
        # F = 처음 크기(맞춤) — GL 과 같은 키(점검 S6).  두 패널을 함께 되돌린다.
        QShortcut(QKeySequence("F"), self, activated=self.fit_all)
        QShortcut(QKeySequence(Qt.Key.Key_Left), self, activated=self._prev)
        QShortcut(QKeySequence(Qt.Key.Key_Right), self, activated=self._next)
        # ★ 액션이 있을 때만 Enter 를 단다.  Stage 2 확대 보기(match_expand_view)가
        #   이미 ←/→ 탐색 + Enter 확정 + Esc 복귀 문법을 쓰는데, 같은 목적의 이 화면만
        #   마지막 결정에서 마우스로 손이 옮겨 갔다.  보기 전용 호출에는 달지 않는다.
        if action_label:
            QShortcut(QKeySequence(Qt.Key.Key_Return), self,
                      activated=self._fire_action)
            QShortcut(QKeySequence(Qt.Key.Key_Enter), self,
                      activated=self._fire_action)
        if self._rows:
            # 누르고 있어도 한 줄만 간다 — 훑어 지나간 줄을 본 것으로 여기지 않게.
            for key, btn in ((Qt.Key.Key_Up, self.btn_row_prev), (Qt.Key.Key_Down, self.btn_row_next)):
                QShortcut(QKeySequence(key), self, activated=btn.click).setAutoRepeat(False)

        self._show_photo(self._ref_pane, self._ref_path)
        self._render_candidate()

    # ------------------------------------------------------------------
    def _build(self, action_label: Optional[str]) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(12, 12, 12, 12)
        root.setSpacing(8)

        # 상단 바: 위치 · (방향키 안내) · 이전 · 다음 · (액션) · 닫기 (#4).
        # 이전 버튼을 다음 버튼 바로 옆으로 모으고, 방향키 조작 가능을 표기한다.
        bar = QHBoxLayout()
        if self._rows:
            self.btn_row_prev = NeonButton(i18n.KO.COMPARE_ROW_PREV, role="ghost")
            self.btn_row_prev.clicked.connect(lambda: self.row_step.emit(-1))
            self.btn_row_next = NeonButton(i18n.KO.COMPARE_ROW_NEXT, role="ghost")
            self.btn_row_next.clicked.connect(lambda: self.row_step.emit(1))
            bar.addWidget(self.btn_row_prev)
            bar.addWidget(self.btn_row_next)
        self.pos_label = QLabel("", self)
        self.pos_label.setProperty("role", "mutedStrong")
        bar.addWidget(self.pos_label)
        bar.addStretch(1)
        # 액션이 달려 열렸을 때만 'Enter 선택' 을 싣는다 — 보기 전용 호출에는 그 키가
        # 없으므로 없는 조작을 안내하면 안 된다.
        key_hint = QLabel(
            i18n.KO.COMPARE_HINT_ROWS if self._rows
            else i18n.KO.COMPARE_HINT_ACTION if action_label else i18n.KO.COMPARE_HINT, self)
        key_hint.setProperty("role", "mutedCaption")
        if self._rows:
            for w in (self.pos_label, key_hint):
                w.setMinimumWidth(1)        # 창이 좁으면 글이 먼저 자리를 내준다(단추가 잘리지 않게)
        bar.addWidget(key_hint)
        self.btn_prev = NeonButton(i18n.KO.VIEWER_BTN_PREV, role="ghost")
        self.btn_prev.clicked.connect(self._prev)
        bar.addWidget(self.btn_prev)
        self.btn_next = NeonButton(i18n.KO.VIEWER_BTN_NEXT, role="ghost")
        self.btn_next.clicked.connect(self._next)
        bar.addWidget(self.btn_next)
        if self._rows:
            self.btn_no_match = NeonButton(i18n.KO.BTN_RESTORE_COMPACT, role="ghost")
            self.btn_no_match.setProperty("compact", True)
            for w in (self.btn_no_match, self.btn_next):
                w.ensurePolished()
            width = self.btn_no_match.sizeHint().width()
            self.btn_no_match.setText(i18n.KO.BTN_NO_MATCH_COMPACT)
            # 글자가 바뀌어도 옆 단추가 밀리지 않게 긴 쪽에 맞춘다.
            self.btn_no_match.setFixedSize(max(width, self.btn_no_match.sizeHint().width()),
                                           self.btn_next.sizeHint().height())
            self.btn_no_match.clicked.connect(self.no_match_toggled)
            bar.addWidget(self.btn_no_match)
        if action_label:
            self.btn_action = NeonButton(action_label, role="primary")
            self.btn_action.clicked.connect(self._fire_action)
            bar.addWidget(self.btn_action)
        self.btn_close = NeonButton(i18n.KO.VIEWER_BTN_CLOSE, role="ghost")
        self.btn_close.clicked.connect(self.close)
        bar.addWidget(self.btn_close)
        root.addLayout(bar)

        body = QHBoxLayout()
        body.setSpacing(10)
        self._ref_pane = _Pane(self._ref_caption, self)
        self._cand_pane = _Pane(i18n.KO.COL_CANDIDATES, self)
        body.addWidget(self._ref_pane, stretch=1)
        body.addWidget(self._cand_pane, stretch=1)
        root.addLayout(body, stretch=1)
        # S5 — 두 칸 우클릭 = 다른 화면과 같은 사진 메뉴, [크게 보기] = 단일 크게 보기 창.
        for pane, path_of in ((self._ref_pane, lambda: self._ref_path),
                              (self._cand_pane, lambda: (self._current_item().path
                                                         if self._current_item() else None))):
            pane.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
            pane.customContextMenuRequested.connect(
                lambda pos, pn=pane, po=path_of: self._on_pane_menu(pn, pos, po()))

    def _on_pane_menu(self, pane, pos, path) -> None:
        from . import photo_menu
        if path is None:
            return
        if photo_menu.ask(self, pane.mapToGlobal(pos), path):
            photo_menu.open_large(self, path)

    # ------------------------------------------------------------------
    def _sync_panes(self) -> None:
        """기준·후보가 동일한 크기로 보이도록 두 패널의 공통 목표 박스를 맞춘다 (#3).

        두 이미지 라벨 크기의 원소별 최소값을 공통 박스로 삼아 양쪽에 주입한다.
        같은 종횡비(같은 웨이퍼 크롭)면 표시 크기가 정확히 일치하고, 종횡비가
        달라도 두 이미지가 같은 박스 안에 동일 기준으로 맞춰진다."""
        rs = self._ref_pane.img_size()
        cs = self._cand_pane.img_size()
        box = QSize(min(rs.width(), cs.width()), min(rs.height(), cs.height()))
        if box.width() <= 0 or box.height() <= 0:
            return
        self._ref_pane.set_target_box(box)
        self._cand_pane.set_target_box(box)

    def resizeEvent(self, e):  # noqa: N802
        super().resizeEvent(e)
        self._sync_panes()

    def showEvent(self, e):  # noqa: N802
        """첫 표시 시점에 공통 박스를 **다시** 계산한다.

        ``__init__`` 의 ``_render_candidate`` 는 아직 레이아웃이 돌지 않은 상태라
        이미지 라벨이 기본 최소크기(≈100×30)로 잡혀 있다.  그때 계산한 박스를
        그대로 두면 ``_redraw`` 가 박스를 우선하므로, 창이 아무리 커도 사진이
        40×30 같은 크기로 시작한다(실측).  표시 직후 한 틱 뒤 — 레이아웃이 실제
        크기를 배분한 다음 — 다시 맞춘다.  타이머는 **이 위젯이 소유**해 창이
        먼저 닫히면 함께 파괴된다(WA_DeleteOnClose 상태에서 죽은 객체 호출 방지)."""
        super().showEvent(e)
        self._sync_panes()
        QTimer.singleShot(0, self._sync_panes_if_alive)

    def _sync_panes_if_alive(self) -> None:
        try:
            self._sync_panes()
        except RuntimeError:          # 이미 파괴된 C++ 객체 — 무시
            pass

    # ------------------------------------------------------------------
    def _current_item(self) -> Optional[ImageItem]:
        if not self._candidates:
            return None
        return self._candidates[self._idx][0]

    def _render_candidate(self) -> None:
        if not self._candidates:
            self.pos_label.setText(i18n.KO.VIEWER_NO_CANDIDATES)
            self.btn_prev.setEnabled(False)
            self.btn_next.setEnabled(False)
            return
        item, caption = self._candidates[self._idx]
        self._cand_pane.set_title(
            i18n.KO.VIEWER_CAND_TITLE_CAP_FMT.format(n=self._idx + 1, cap=caption)
            if caption else
            i18n.KO.VIEWER_CAND_TITLE_FMT.format(n=self._idx + 1))
        # ★ 후보를 바꿔도 확대 배율·위치는 **유지한다**(초기화하지 않는다).  같은
        #   자리를 같은 배율로 후보끼리 비교하는 것이 이 화면의 목적이다.
        self._show_photo(self._cand_pane, Path(item.path))
        at = f"{self._idx + 1} / {len(self._candidates)}"
        self.pos_label.setText(f"{self._row_text} · {i18n.KO.COMPARE_CAND_AT_FMT.format(at=at)}"
                               if self._rows else at)
        if self._rows:
            # 맨 앞 후보가 지금 짝이다 — 사선은 그 사진에만, [이 후보로 매치] 는 바뀔 것이 있을 때만.
            now = self._idx == 0
            self._cand_pane.set_crossed(self._unmatched and now)
            self.btn_action.setEnabled(self._unmatched or not now)
        self.btn_prev.setEnabled(self._idx > 0)
        self.btn_next.setEnabled(self._idx < len(self._candidates) - 1)
        self._sync_panes()

    # -- 매치 검토의 줄 넘기기 -------------------------------------------
    #: 넘긴 줄의 중간 이미지를 기다리는 최대 시간(초).  대개 미리 만들어 두어 바로 온다(:meth:`warm`).
    _WAIT_S = 0.12

    def show_row(self, ref_path: Path, candidates: List[Tuple[ImageItem, str]], start: int = 0, *, ref_caption: str,
                 row_text: str, first: bool, last: bool, unmatched: bool, same_row: bool = False) -> None:
        """목록의 한 줄을 보인다 — 맨 앞 후보가 지금 짝이다.  ``same_row`` 는 그 줄을 고친 뒤 다시 그릴 때다.

        다른 줄로 넘어갔으면 확대 · 이동을 푼다(앞 사진의 자리라 뜻이 없다)."""
        self._ref_path = Path(ref_path)
        self._candidates = list(candidates)
        self._idx = max(0, min(int(start), len(self._candidates) - 1))
        self._row_text, self._unmatched = row_text, bool(unmatched)
        self.btn_row_prev.setEnabled(not first)
        self.btn_row_next.setEnabled(not last)
        self.btn_no_match.setText(i18n.KO.BTN_RESTORE_COMPACT if unmatched else i18n.KO.BTN_NO_MATCH_COMPACT)
        self.btn_no_match.setProperty("intent", "" if unmatched else "reject")
        self.btn_no_match.style().unpolish(self.btn_no_match)
        self.btn_no_match.style().polish(self.btn_no_match)
        if not same_row:
            self.fit_all()
            self._ref_pane.set_title(ref_caption)
            self._show_photo(self._ref_pane, self._ref_path)
        self._render_candidate()

    @staticmethod
    def warm(paths) -> None:
        """곧 볼 사진의 중간 이미지를 뒤에서 만들어 둔다."""
        from . import photo_tile
        for p in paths:
            photo_tile.loads().warm(p, "mid")

    def _show_photo(self, pane, path: Path) -> None:
        """``rows`` 창은 서버를 화면 스레드에서 기다리지 않는다 — 늦는 사진은 썸네일(없으면 빈 칸)로 두고
        다 읽히면 바꾼다.  앞 줄 사진을 남겨 두면 다른 사진을 보고 고르게 되므로 반드시 비운다."""
        if not self._rows or getattr(pane, "_path", None) is None:
            pane._path = path
            pane.set_pixmap(_decode_fast(path))
            self._upgrade_to_original(pane, path)
            return
        if pane._path == path:
            return
        from concurrent.futures import wait
        from . import photo_tile
        loads = photo_tile.loads()
        loads.drop(pane)                        # 앞 사진의 늦은 답은 받지 않는다
        pane._path = path
        made = loads.warm(path, "mid")
        wait([made], timeout=self._WAIT_S)
        pix = QPixmap.fromImage(made.result()) if made.done() else QPixmap()
        if pix.isNull():
            thumb = photo_tile.image_io.peek_thumb(path)
            pix = QPixmap(str(thumb)) if thumb else QPixmap()
            if pix.isNull():
                pix = QPixmap(800, 600)
                pix.fill(QColor(theme.PANEL))
            loads.request(pane, str(path), "mid")
        pane.set_pixmap(pix)
        self._upgrade_to_original(pane, path)

    def _upgrade_to_original(self, pane, path: Path) -> None:
        """mid 로 먼저 보여 준 뒤, 원본이 준비되면 조용히 바꿔 끼운다.

        ★ 배율은 건드리지 않는다.  `_Pane` 은 그릴 때마다 `fit_scale` 로 base 를 다시
        계산하므로(`_zoom` 은 그 base 대비 배수) 원본으로 바뀌어도 화면 배율이 같다 —
        풀스크린 뷰어의 `_scale *= 옛폭/새폭` 보정을 여기 그대로 옮기면 오히려 틀린다."""
        try:
            from .zoom_window import _spawn_original_loader
        except Exception:
            return
        if os.environ.get("QT_QPA_PLATFORM", "") == "offscreen":
            return                        # 헤드리스에선 원본 교체가 의미 없다
        # ★ 세대 번호는 **패널마다** 따로 센다.  하나를 공유하면 기준 패널의 교체를
        #   띄운 직후 후보 패널이 토큰을 올려, 기준 패널은 원본으로 **영영 안 바뀐다**
        #   (중간 크기 그대로 남는다).  두 패널은 서로 독립적으로 갱신된다.
        token = getattr(pane, "_upgrade_token", 0) + 1
        pane._upgrade_token = token

        def _apply(img) -> None:
            if getattr(pane, "_upgrade_token", 0) != token:
                return                    # 사용자가 이미 다음 후보로 넘어갔다
            pix = QPixmap.fromImage(img)
            if not pix.isNull():
                if self._rows:              # 원본이 먼저 왔다 — 늦은 중간 이미지가 덮지 않게
                    from .photo_tile import loads
                    loads().drop(pane)
                pane.set_pixmap(pix)
                self._sync_panes()

        try:
            loader = _spawn_original_loader(path)
            loader.signals.loaded.connect(_apply)
            # 닫힐 때 끊기 위해 보관 — 이 창은 WA_DeleteOnClose 라, 남겨 두면
            # 뒤늦게 도착한 원본이 이미 파괴된 `_Pane` 을 만진다.
            self._loaders.append((loader, _apply))
        except Exception:
            pass

    def closeEvent(self, event):  # noqa: N802
        """죽어 가는 창으로 원본 디코드 결과가 들어오지 않게 연결을 끊는다.

        스레드를 기다리지는 않는다 — 디코드가 끝날 때까지 닫기를 붙잡아 두면
        그게 곧 멈춤이다(`widgets/zoom_window.py` 의 같은 처방)."""
        for loader, slot in self._loaders:
            try:
                loader.signals.loaded.disconnect(slot)
            except (TypeError, RuntimeError):
                pass
        self._loaders.clear()
        super().closeEvent(event)

    def fit_all(self) -> None:
        """F — 두 패널을 처음 크기로."""
        for pane in (self._ref_pane, self._cand_pane):
            pane.fit()

    def _prev(self) -> None:
        if self._idx > 0:
            self._idx -= 1
            self._render_candidate()

    def _next(self) -> None:
        if self._idx < len(self._candidates) - 1:
            self._idx += 1
            self._render_candidate()

    def _fire_action(self) -> None:
        item = self._current_item()
        if self._rows:                  # 고른 뒤에도 그 줄에 머문다 — 이어 누른 Enter 가 다음 줄을 고치지 않게
            if item is not None and self.btn_action.isEnabled():
                self.action_requested.emit(item)
            return
        if item is not None:
            self.action_requested.emit(item)
        self.accept()
