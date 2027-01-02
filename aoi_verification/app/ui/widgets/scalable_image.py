"""크기 조절 가능한 이미지 위젯.

QScrollArea 안에 넣어서 사용한다.  외부 슬라이더에서 set_target_size() 로
표시 크기를 조절할 수 있고, 잘림 없이 항상 비율 유지.
"""

from __future__ import annotations

from concurrent.futures import Future, ThreadPoolExecutor
from pathlib import Path
from typing import Optional

from PyQt6.QtCore import QBuffer, QEvent, QIODevice, Qt, QSize, QTimer
from PyQt6.QtGui import QColor, QImage, QPixmap
from PyQt6.QtWidgets import QLabel

from ...utils import image_io
from ..teardown import tolerate_teardown
from ..thread_pools import alive, thread_pool
from .photo_tile import fit

#: 다음 사진 미리 읽기 — 한 줄짜리 작업자 하나면 된다(넘기는 순서대로 한 장씩).
#: QPixmap 은 메인 스레드 전용이라 여기서는 QImage 까지만 만든다.
_PREFETCH_POOL: Optional[ThreadPoolExecutor] = None
#: 큰 칸을 채울 때 원본을 읽는 작업자 — 따로 둬서, 느린 서버에서도 위의 미리 읽기가 밀리지 않는다.
_SHARP_POOL: Optional[ThreadPoolExecutor] = None


def _prefetch_pool() -> ThreadPoolExecutor:
    global _PREFETCH_POOL
    if not alive(_PREFETCH_POOL):
        _PREFETCH_POOL = thread_pool(1, "img-prefetch")   # 앱을 닫으면 줄 선 작업은 버린다
    return _PREFETCH_POOL


def _sharp_pool() -> ThreadPoolExecutor:
    global _SHARP_POOL
    if not alive(_SHARP_POOL):
        _SHARP_POOL = thread_pool(1, "img-sharp")
    return _SHARP_POOL


class ScalableImage(QLabel):
    """원본(=mid 캐시) 픽스맵을 보존하면서 슬라이더 값으로 크기를 조절."""

    DEFAULT_LONG_EDGE = 400
    MIN_LONG_EDGE = 250
    MAX_LONG_EDGE = 700

    @staticmethod
    def auto_fit_long_edge() -> int:
        """현재 모니터 크기에 맞춰 적절한 시작값 — 화면 짧은 변의 약 절반."""
        try:
            from PyQt6.QtGui import QGuiApplication
            screen = QGuiApplication.primaryScreen()
            if screen is not None:
                geo = screen.availableGeometry()
                short_edge = min(geo.width(), geo.height())
                return max(ScalableImage.MIN_LONG_EDGE,
                           min(ScalableImage.MAX_LONG_EDGE,
                               int(short_edge * 0.5)))
        except Exception:
            pass
        return ScalableImage.DEFAULT_LONG_EDGE

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self._pix_orig: Optional[QPixmap] = None
        self._path: Optional[Path] = None
        # 가운데 확대 — 사진 가운데의 이 비율(가로·세로)만 잘라 크게 보인다.  1.0 = 전체.
        self._crop = 1.0
        self._target_long_edge = self.DEFAULT_LONG_EDGE
        # (경로, 가운데 비율) → 백그라운드에서 읽는 중이거나 다 읽은 QImage.
        self._prefetched: dict[tuple[Path, float], Future] = {}
        self.setAlignment(Qt.AlignmentFlag.AlignCenter)
        # 색은 QSS 가 준다(role="imagePlate") — 인스턴스 스타일시트로 굽지 않는다.
        self.setProperty("role", "imagePlate")
        self.setMinimumSize(QSize(self.MIN_LONG_EDGE, self.MIN_LONG_EDGE))
        self._fit = None            # (scroll, slider, 시작 크기) — 사용자가 막대를 움직이면 None
        self._max_edge = self.MAX_LONG_EDGE
        self._fill = None           # (scroll, slider) — `fill_until_moved`
        self._want: Optional[int] = None    # 사용자가 막대로 고른 크기(None = 칸에 꽉 차게)
        self._sharp: dict[Path, Future] = {}        # 원본을 읽는 중이거나 다 읽은 것(지금 · 다음 사진)
        self._sharp_poll = QTimer(self)             # 다 읽었는지 화면 스레드에서 들여다본다
        self._sharp_poll.setInterval(30)
        self._sharp_poll.timeout.connect(self._take_sharp)

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------
    def fit_until_moved(self, scroll, slider=None) -> None:
        """사용자가 막대를 움직이기 전까지(막대가 없으면 늘) '시작 크기' 와 '칸에 들어가는 크기' 중 작은 쪽.

        작은 창에서 사진 아래가 잘린 채 열리지 않게 — 막대 숫자도 실제 크기를 따라간다."""
        self._fit = (scroll, slider, self._target_long_edge)
        self._fitting = False
        scroll.viewport().installEventFilter(self)
        if slider is not None:
            slider.valueChanged.connect(self._stop_fit)

    def fill_until_moved(self, scroll, slider) -> None:
        """사진이 칸에 꼭 맞게(비율 유지) 차고 창을 따라간다.  막대의 끝 = 칸 크기.

        사용자가 막대를 끝보다 작게 옮기면 그 크기를 지킨다(칸이 더 작으면 칸까지)."""
        self._fill = (scroll, slider)
        self._fitting = False
        scroll.viewport().installEventFilter(self)
        slider.valueChanged.connect(self._on_user_size)

    def _on_user_size(self, value: int) -> None:
        if not self._fitting:
            self._want = None if value >= self._fill[1].maximum() else value

    def _refill(self) -> None:
        if not self._fill or self._pix_orig is None or self._pix_orig.isNull():
            return
        scroll, slider = self._fill
        room = scroll.maximumViewportSize()
        w, h = self._pix_orig.width(), self._pix_orig.height()
        edge = max(self.MIN_LONG_EDGE,
                   int(min(room.width() / w, room.height() / h) * max(w, h)))
        self._max_edge = edge
        self._fitting = True
        slider.setMaximum(edge)
        slider.setValue(edge if self._want is None else min(self._want, edge))
        self._fitting = False
        self.set_target_size(slider.value())

    def _needs_sharp(self) -> bool:
        """읽어 둔 그림(중간 화질 캐시)보다 크게 그리고 있나 — 칸을 채우는 곳만."""
        pix = self._pix_orig
        return (self._fill is not None and self._crop >= 1.0 and self._path is not None
                and pix is not None and not pix.isNull()
                and self._target_long_edge * self.devicePixelRatioF() > max(pix.width(), pix.height()))

    def _read_sharp(self, path: Path) -> None:
        if path not in self._sharp:
            self._sharp[path] = _sharp_pool().submit(self._load_larger, path)

    def _sharpen(self) -> None:
        """크게 그리느라 흐리면 원본을 뒤에서 읽어, 다 읽는 대로 바꿔 넣는다 — 그동안은 지금 그림으로 보인다."""
        if self._needs_sharp():
            self._read_sharp(self._path)
            self._take_sharp()

    def _take_sharp(self) -> None:
        fut = self._sharp.get(self._path) if self._path is not None else None
        if fut is None:
            self._sharp_poll.stop()
            return
        if not fut.done():
            self._sharp_poll.start()
            return
        self._sharp_poll.stop()
        img = None if fut.cancelled() or fut.exception() is not None else fut.result()
        if img is not None and self._needs_sharp() and img.width() > self._pix_orig.width():
            self._pix_orig = QPixmap.fromImage(img)
            self._rescale()

    def _stop_fit(self, _value: int) -> None:
        if not self._fitting:
            self._fit = None

    @tolerate_teardown
    def eventFilter(self, obj, event):                  # noqa: N802
        if (self._fill and event.type() == QEvent.Type.Resize
                and obj is self._fill[0].viewport()):
            self._refill()
        if self._fit and event.type() == QEvent.Type.Resize:
            scroll, slider, start = self._fit
            if obj is scroll.viewport():
                # 스크롤바가 없을 때의 크기로 잰다 — 바가 잠깐 뜬 크기를 따라 줄지 않게.
                room = scroll.maximumViewportSize()
                size = min(start, room.width(), room.height())
                if slider is None:
                    self.set_target_size(size)
                else:
                    self._fitting = True
                    slider.setValue(size)
                    self._fitting = False
        return super().eventFilter(obj, event)

    def enable_photo_mouse(self) -> None:
        """더블클릭 = 크게 보기 · 우클릭 = 모든 사진과 같은 메뉴(``photo_menu``, 현택님 2026-11-24).

        눌러서 하는 일이 따로 있는 자리(후보 선별 가운데 사진)는 켜지 않고 자기가 처리한다."""
        self._photo_mouse = True
        self.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.customContextMenuRequested.connect(self._on_photo_menu)

    def _on_photo_menu(self, pos) -> None:
        if self._path is None:
            return
        from . import photo_menu
        if photo_menu.ask(self, self.mapToGlobal(pos), self._path):
            photo_menu.open_large(self, self._path, origin=self)

    def mouseDoubleClickEvent(self, e):  # noqa: N802
        if (getattr(self, "_photo_mouse", False) and self._path is not None
                and e.button() == Qt.MouseButton.LeftButton):
            from . import photo_menu
            e.accept()
            photo_menu.open_large(self, self._path, origin=self)
            return
        super().mouseDoubleClickEvent(e)

    def set_center_crop(self, frac: float) -> None:
        """사진 가운데 ``frac``(0~1) 만 잘라 보인다 — 결함은 사진 정중앙에 있다.

        자른 부분은 **원본 사진**에서 읽는다(중간 화질 캐시를 자르면 30% 가 수백 px 라
        크게 볼 때 흐려진다).  원본을 못 읽으면 캐시를 자른다."""
        frac = 1.0 if not frac or frac >= 1.0 else max(0.05, float(frac))
        if frac == self._crop:
            return
        self._crop = frac
        if self._path is not None:
            self.set_image(self._path)

    def center_crop(self) -> float:
        return self._crop

    def set_image(self, path: Path) -> None:
        self._path = path
        img = None
        fut = self._prefetched.pop((path, self._crop), None)
        # ★ 이미 읽는 중이면 **기다린다** — 같은 사진을 두 번 읽기 시작하면 중간 화질
        #   캐시를 쓰는 도중의 파일을 읽어 빈 화면이 될 수 있다(`_ensure_resized` 는
        #   최종 경로에 바로 쓴다).  아직 시작 전이면 취소하고 여기서 읽는다.
        if fut is not None and not fut.cancel():
            try:
                img = fut.result()
            except Exception:
                img = None
        if img is None:
            img = self._decode(path, self._crop)
        if img is None:
            pix = QPixmap(800, 800)
            pix.fill(QColor(8, 16, 32))
        else:
            pix = QPixmap.fromImage(img)
        self._pix_orig = pix
        edge = self._target_long_edge
        self._refill()
        if edge == self._target_long_edge:          # 크기가 바뀌었으면 벌써 그렸다
            self._rescale()
        self._sharpen()

    def prefetch(self, paths) -> None:
        """다음에 보일 사진들을 백그라운드에서 미리 읽어 둔다 — 넘길 때 디스크를 기다리지 않게.

        ``paths`` 에 없는 옛 예약은 버린다(되돌리기·건너뛰기로 순서가 바뀌어도 쌓이지 않는다).
        아직 다 못 읽은 사진은 `set_image` 가 그 자리에서 읽는다 — 결과는 같다."""
        want = [(Path(p), self._crop) for p in paths]       # 순서 = 넘길 순서
        for key in list(self._prefetched):
            if key not in want:
                self._prefetched.pop(key).cancel()
        for key in want:
            if key not in self._prefetched:
                self._prefetched[key] = _prefetch_pool().submit(self._decode, *key)
        keep = {self._path, *(p for p, _crop in want)}
        for path in [p for p in self._sharp if p not in keep]:
            self._sharp.pop(path).cancel()
        if self._path in self._sharp:               # 지금 사진이 크게 그려진다 — 다음 사진도 그렇다
            for path, _crop in want:
                self._read_sharp(path)

    @classmethod
    def _decode(cls, path: Path, crop: float) -> Optional[QImage]:
        """사진 한 장을 읽는다 — 메인 스레드와 미리 읽기 스레드가 **같은 함수**를 쓴다.

        가운데 확대면 원본의 가운데만, 아니면(또는 원본을 못 읽으면) 중간 화질 캐시."""
        if crop < 1.0:
            img = cls._load_center(path, crop)
            if img is not None:
                return img
        try:
            mid = image_io.get_mid_path(path)
            img = QImage(str(mid))
            if crop < 1.0 and not img.isNull():
                img = img.copy(cls._center_rect(img.width(), img.height(), crop))
        except Exception:
            return None
        return None if img.isNull() else img

    @staticmethod
    def _center_rect(w: int, h: int, frac: float):
        from PyQt6.QtCore import QRect
        cw, ch = max(1, round(w * frac)), max(1, round(h * frac))
        return QRect((w - cw) // 2, (h - ch) // 2, cw, ch)

    @classmethod
    def _load_larger(cls, path: Path) -> Optional[QImage]:
        """원본 전체 — 중간 화질 캐시보다 클 때만(같으면 첫머리만 보고 그만둔다)."""
        from PyQt6.QtGui import QImageReader
        mid = QImageReader(str(image_io.get_mid_path(path))).size()
        return cls._load_center(path, 1.0, larger_than=max(mid.width(), mid.height()))

    @classmethod
    def _load_center(cls, path: Path, frac: float, larger_than: int = 0) -> Optional[QImage]:
        """원본 사진의 가운데 ``frac`` 만 디코드한다(QImageReader 의 clip).  긴 변이 ``larger_than`` 이하면 그만둔다.

        ★ 파일은 파이썬으로 읽어 넘긴다 — 경로를 주면 ``size()`` 가 파이썬 잠금을 쥔 채 파일을 열어,
          느린 서버에서는 작업자가 읽는 동안 화면이 굳었다(사진 한 장에 0.6~8초)."""
        from PyQt6.QtGui import QImageReader
        reader = None
        data = QBuffer()
        try:
            data.setData(Path(path).read_bytes())
            data.open(QIODevice.OpenModeFlag.ReadOnly)
            reader = QImageReader(data)
            reader.setAutoTransform(True)        # 전체 보기(image_io)와 같은 EXIF 방향
            size = reader.size()
            if not size.isValid() or max(size.width(), size.height()) <= larger_than:
                return None
            reader.setClipRect(cls._center_rect(size.width(), size.height(), frac))
            img = reader.read()
            return None if img.isNull() else img
        except Exception:
            return None
        finally:
            del reader      # ★ 반드시 data 보다 먼저 — TIFF 는 닫으면서 data 를 다시 만져 앱이 꺼졌다

    def clear_image(self) -> None:
        self.prefetch(())
        self._path = None
        self._sharp_poll.stop()
        self._pix_orig = None
        self.clear()
        self.setMinimumSize(QSize(self.MIN_LONG_EDGE, self.MIN_LONG_EDGE))

    def set_target_size(self, long_edge: int) -> None:
        long_edge = max(self.MIN_LONG_EDGE, min(self._max_edge, long_edge))
        if long_edge == self._target_long_edge:
            return
        self._target_long_edge = long_edge
        self._rescale()
        self._sharpen()

    # ------------------------------------------------------------------
    def _rescale(self) -> None:
        if self._pix_orig is None or self._pix_orig.isNull():
            return
        scaled = fit(self._pix_orig, self._target_long_edge, self._target_long_edge,
                     self.devicePixelRatioF())
        self.setPixmap(scaled)
        # 라벨의 고정 크기를 픽스맵에 맞춰서 QScrollArea 가 정확히 스크롤 영역을 계산하도록
        self.setFixedSize(scaled.deviceIndependentSize().toSize())
