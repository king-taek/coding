"""사진 타일이 같이 쓰는 것 — 읽기 · 그림 칸 · 이름 한 줄 · 누르기.

화면마다 따로 만들던 것을 여기 모았다.  타일 클래스에는 배치와 자기만의 표시(점수 · 테두리 · 뱃지)만 둔다.

- 또렷함: 필요한 px = 칸 긴 변 × 화면 배율.  썸네일이 그보다 작으면 중간 이미지를 쓴다.
- 읽기: 이미 만든 썸네일은 첫 paint 에서 바로 보이고, 나머지(만들기 · 중간 이미지)는 일꾼 스레드가 한다.
"""
from __future__ import annotations

import logging
import re
import threading
import weakref
from collections import deque
from concurrent.futures import wait
from pathlib import Path

from PyQt6 import sip
from PyQt6.QtCore import QObject, Qt, pyqtSignal
from PyQt6.QtGui import QColor, QFontMetrics, QImage, QPainter, QPixmap
from PyQt6.QtWidgets import QLabel

from ...utils import image_io
from ..thread_pools import alive, thread_pool
from . import photo_menu

_LOG = logging.getLogger("aoi.ui")
_FAILED = QColor(20, 28, 40)        # 못 읽은 칸
_WORKERS = 4
# 맞추기 전 그림은 최근 것만 둔다(보이는 칸 몫 — 크기 막대용).  다 두면 사진이 많은 화면에서 메모리가 2~5배로 는다.
_RECENT = {"mid": deque(maxlen=32), "thumb": deque(maxlen=200)}


def fit(pm: QPixmap, w: int, h: int, dpr: float) -> QPixmap:
    """w×h(논리 px) 안에 비율 유지로 맞춘다 — 화면 배율만큼 큰 그림으로 만든다."""
    out = pm.scaled(int(w * dpr), int(h * dpr), Qt.AspectRatioMode.KeepAspectRatio,
                    Qt.TransformationMode.SmoothTransformation)
    out.setDevicePixelRatio(dpr)
    return out


def _path_of(path: str, kind: str) -> Path:
    return (image_io.get_mid_path if kind == "mid" else image_io.get_thumb_path)(Path(path))


def _cached(path: Path, kind: str):
    return image_io._get_tile_cache().get(("photo", str(path), kind))


def _keep(path, kind: str, img: QImage):
    """QImage → 캐시에 넣은 QPixmap(GUI 스레드 전용).  못 읽었으면 None(캐시하지 않는다)."""
    if img.isNull():
        return None
    pm = QPixmap.fromImage(img)
    cache, recent, key = image_io._get_tile_cache(), _RECENT[kind], ("photo", str(path), kind)
    if len(recent) == recent.maxlen:
        cache.discard(recent[0])
    recent.append(key)
    cache.put(key, pm)
    return pm


class PhotoLoads(QObject):
    """일꾼 풀 하나 — 요청 = (사진, 'thumb'|'mid').  같은 요청은 한 번만, 늦게 부탁한 것(=지금 보이는 것) 먼저."""

    ready = pyqtSignal(str, str, QImage)

    def __init__(self) -> None:
        super().__init__()
        self.pool = thread_pool(_WORKERS, "photo")      # 앱을 닫으면 줄 선 작업은 버린다
        self._lock = threading.Lock()
        self._queue: dict = {}                          # 아직 안 꺼낸 것(마지막 것부터 꺼낸다)
        self._waiting: dict = {}                        # 키 → 기다리는 칸(약한 참조)
        self.ready.connect(self._deliver)               # 일꾼에서 emit → GUI 스레드로 넘어온다

    def request(self, label, path: str, kind: str) -> None:
        key = (path, kind)
        refs = self._waiting.get(key)
        if refs is None:
            refs = self._waiting[key] = []
            with self._lock:
                self._queue[key] = True
            self.pool.submit(self._next)
        if all(r() is not label for r in refs):
            refs.append(weakref.ref(label))

    def drop(self, label) -> None:
        """화면에서 사라진 칸 — 아무도 안 기다리는 요청은 읽지 않는다."""
        for key, refs in list(self._waiting.items()):
            refs[:] = [r for r in refs if r() not in (None, label)]
            if not refs:
                with self._lock:
                    queued = self._queue.pop(key, None)
                if queued:
                    del self._waiting[key]

    def warm(self, path, kind: str):
        """캐시 파일만 미리 만든다 — Future 를 돌려준다."""
        return self.pool.submit(self._make, str(path), kind)

    @staticmethod
    def _make(path: str, kind: str) -> QImage:
        try:
            return QImage(str(_path_of(path, kind)))
        except Exception:       # noqa: BLE001 — 못 읽는 사진은 회색 칸
            _LOG.debug("사진 읽기 실패: %s", path, exc_info=True)
            return QImage()

    def _next(self) -> None:
        with self._lock:
            if not self._queue:
                return
            key = self._queue.popitem()[0]
        self.ready.emit(*key, self._make(*key))

    def _deliver(self, path: str, kind: str, img: QImage) -> None:
        pm = _keep(path, kind, img)
        for ref in self._waiting.pop((path, kind), []):
            label = ref()
            if label is None:
                continue
            try:
                label.receive(kind, pm)
            except RuntimeError:
                pass                                    # 위젯이 이미 사라졌다


_loads: PhotoLoads | None = None


def loads() -> PhotoLoads:
    global _loads
    if _loads is None or sip.isdeleted(_loads) or not alive(_loads.pool):      # 지워짐 = QApplication 을 새로 만든 경우(시험)
        _loads = PhotoLoads()
    return _loads


class PhotoLabel(QLabel):
    """사진 그림 칸 — 화면에 그려질 때 읽고, 칸 크기 · 배율이 바뀌면 다음 paint 가 다시 맞춘다.

    칸은 **맞춘 그림만** 들고 있는다(큰 그림을 칸마다 들고 있으면 사진 수만큼 메모리가 는다).
    ``side`` 는 칸보다 크게(정사각 ``side``) 맞춰야 하는 화면, ``mid`` 는 늘 중간 이미지를 쓰는 화면,
    ``dim`` 은 흐리게(이미 쓴 사진), ``fill`` 은 읽기 전 바탕색."""

    def __init__(self, path, w: int, h: int | None = None, parent=None, *, side: int = 0,
                 mid: bool = False, dim: bool = False, fill: str = "") -> None:
        super().__init__(parent)
        self.path = Path(path)
        self._side, self._mid, self._dim = side, mid, dim
        self.setFixedSize(w, h or w)
        self.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._kind = ""                 # 보이는 그림을 만든 원본의 종류
        self._ok = False                # 보이는 그림이 이번 크기에 또렷한가
        self._asked = False             # 이번 크기로 읽기를 걸었나
        self._failed = False
        self._dpr = 0.0
        if fill:
            ph = QPixmap(self.size())
            ph.fill(QColor(fill))
            self.setPixmap(ph)

    def set_side(self, w: int, h: int | None = None) -> None:
        """크기 슬라이더 — 보이는 칸만 다음 paint 에 다시 맞춘다."""
        self.setFixedSize(w, h or w)
        self._ok = self._asked = False
        self.update()

    def _box(self) -> tuple[int, int]:
        return (self._side, self._side) if self._side else (self.width(), self.height())

    def _need(self) -> float:
        return max(self._box()) * self.devicePixelRatioF()

    def first_kind(self) -> str:
        """이 크기에 읽을 것 — 썸네일로 모자란 칸이면 바로 중간 이미지."""
        return "mid" if self._mid or self._need() > image_io.thumb_px() else "thumb"

    def _key(self) -> tuple:
        return ("tile", str(self.path), self._box(), self.devicePixelRatioF(), self._mid, self._dim)

    def load(self) -> None:
        """paint 가 부른다.  있는 것은 바로 보이고, 모자라면 일꾼에게 맡긴다."""
        self._asked = True
        self._dpr = self.devicePixelRatioF()
        want = self.first_kind()
        pm = image_io._get_tile_cache().get(self._key())
        if pm is not None:                      # 같은 크기로 이미 맞춘 그림(타일을 다시 만든 화면)
            self._kind, self._ok = want, True
            self.setPixmap(pm)
            return
        sharp = want == self._kind == "mid"     # 또렷하던 칸 — 새로 읽는 동안 썸네일로 되돌리지 않는다
        for kind in (want, "mid") if sharp else (want, "mid", "thumb"):
            if (pm := _cached(self.path, kind)) is not None:
                break
        if pm is None and not sharp and (ready := image_io.peek_thumb(self.path)):
            pm = _keep(self.path, "thumb", QImage(str(ready)))
        if pm is not None:
            self.receive(kind, pm)              # 모자라면 여기서 중간 이미지를 부탁한다
            return
        if self._kind:                          # 캐시에서 밀려났다 — 새로 읽을 때까지 보이던 것을 맞춰 둔다
            self.setPixmap(fit(self.pixmap(), *self._box(), self._dpr))
        loads().request(self, str(self.path), want)

    def receive(self, kind: str, pm: QPixmap | None) -> None:
        if pm is None:
            self._failed = True
            if not self._kind:
                bad = QPixmap(*self._box())
                bad.fill(_FAILED)
                self.setPixmap(bad)
            return
        self._kind = kind
        self._ok = kind == "mid" or (not self._mid and max(pm.width(), pm.height()) >= self._need())
        self._show(pm)
        if self._ok:
            image_io._get_tile_cache().put(self._key(), self.pixmap())
        elif self._asked:
            loads().request(self, str(self.path), "mid")       # 원본이 작아도 한 번 더 읽고 끝난다

    def _show(self, src: QPixmap) -> None:
        self._dpr = self.devicePixelRatioF()
        pm = fit(src, *self._box(), self._dpr)
        if self._dim:
            faded = QPixmap(pm.size())
            faded.setDevicePixelRatio(self._dpr)
            faded.fill(Qt.GlobalColor.transparent)
            p = QPainter(faded)
            p.setOpacity(0.35)
            p.drawPixmap(0, 0, pm)
            p.end()
            pm = faded
        self.setPixmap(pm)

    def paintEvent(self, event):  # noqa: N802
        if self._kind and self.devicePixelRatioF() != self._dpr:
            self._ok = self._asked = False           # 배율이 다른 모니터로 옮겼다
        if not self._asked:
            self.load()
        super().paintEvent(event)

    def showEvent(self, event):  # noqa: N802
        if self._failed:                             # 못 읽었던 것은 다시 보일 때 한 번 더
            self._failed = self._asked = False
        super().showEvent(event)

    def hideEvent(self, event):  # noqa: N802
        if self._asked and not self._ok:
            loads().drop(self)
            self._asked = False
        super().hideEvent(event)


def wait_for(labels, timeout: float) -> None:
    """화면을 찍기 직전 — 덜 채운 칸을 ``timeout`` 초까지 기다려 채운다.  못 채운 칸은 평소처럼 나중에."""
    pool = loads()
    futs = {pool.warm(t.path, t.first_kind()): t for t in labels if not t._ok}
    for f in wait(futs, timeout=timeout)[0]:
        t = futs[f]
        kind = t.first_kind()
        t._asked = True
        t.receive(kind, _keep(t.path, kind, f.result()))


#: KLA 사진 이름(``{WaferID}_2_0_23_2.jpg``) — 한 웨이퍼 안에서 앞은 다 같아 뒤가 보여야 한다.
_KLA_NAME = re.compile(r"[^_]+(?:_-?\d+){4}\.\w+")


class NameLabel(QLabel):
    """이름 한 줄 — 넘치면 가운데를 줄인다(KLA 이름은 앞을 줄인다).  글꼴이 입혀진 뒤와 폭이 바뀔 때마다 다시 잰다."""

    def __init__(self, text: str, width: int, parent=None, *, role: str) -> None:
        super().__init__(parent)
        self.setProperty("role", role)          # 재기 전에 — 역할이 글꼴 크기를 정한다
        self._full = text
        self.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.setWordWrap(False)
        self.set_width(width)

    def set_width(self, width: int) -> None:
        """``width`` = 글자가 들어갈 폭."""
        self._width = width
        self._elide()

    def _elide(self) -> None:
        self.ensurePolished()           # 앱 글꼴이 입혀지기 전에 재면 실제보다 좁게 재서 양끝이 잘린다
        self.setText(QFontMetrics(self.font()).elidedText(
            self._full, Qt.TextElideMode.ElideLeft if _KLA_NAME.fullmatch(self._full)
            else Qt.TextElideMode.ElideMiddle, self._width))

    def showEvent(self, event):  # noqa: N802
        super().showEvent(event)
        self._elide()


class PhotoClicks:
    """타일의 누르기 한 벌 — 왼쪽 = :meth:`on_click`, 더블클릭 = :meth:`on_view`, 오른쪽 = 사진 메뉴.

    ``class X(PhotoClicks, QFrame)`` 로 쓰고 ``__init__`` 에서 :meth:`init_clicks`."""

    def init_clicks(self) -> None:
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.customContextMenuRequested.connect(self._on_context_menu)

    def photo_path(self):
        return self.item.path

    def on_click(self) -> None:
        pass

    def on_view(self) -> None:
        photo_menu.open_large(self, self.photo_path())

    def mousePressEvent(self, event):  # noqa: N802
        if event.button() == Qt.MouseButton.LeftButton:
            self.on_click()
        super().mousePressEvent(event)

    def mouseDoubleClickEvent(self, event):  # noqa: N802
        # 더블클릭 = 크게 보기(현택님 2026-11-24).  첫 누름이 이미 왼쪽 클릭 일을 했다 — 그대로 둔다
        # (super 를 부르면 누름이 한 번 더 만들어져 선택이 되돌아간다).
        if event.button() == Qt.MouseButton.LeftButton:
            event.accept()
            self.on_view()
            return
        super().mouseDoubleClickEvent(event)

    def _on_context_menu(self, pos) -> None:
        if photo_menu.ask(self, self.mapToGlobal(pos), self.photo_path()):
            self.on_view()
