"""개발자 모드 — Scan 위치 찍기 화면(K6 ↔ 4F-05 Scan Crop 어긋남 건).

왼쪽 = Color 사진(결함 모양), 오른쪽 = Scan 의 그 주변.  빨강 + 와 네모 = 지금 앱이 자르는 가운데와 300 µm,
초록 점선 = Color 무늬가 가장 잘 맞는 자리(참고용), 주황 = 사람이 누른 실제 결함 자리.
예측 · 추천 · 저장은 :mod:`...workers.scan_click` — 이 화면은 보여 주고 누른 자리만 받는다.
"""

from __future__ import annotations

from datetime import datetime
from pathlib import Path

from PyQt6.QtCore import QPointF, QRectF, Qt
from PyQt6.QtGui import QColor, QImageReader, QPainter, QPen
from PyQt6.QtWidgets import QDialog, QHBoxLayout, QLabel, QVBoxLayout, QWidget

from ... import i18n
from ...workers import scan_click
from .neon_button import NeonButton

__all__ = ["ScanClickDialog"]


def _load(p: Path):
    r = QImageReader(str(p))
    r.setAutoTransform(False)                    # EXIF 회전 없이(앱 Scan 규약)
    return r.read()


class _ColorView(QWidget):
    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.img = None
        self.setMinimumSize(320, 260)

    def paintEvent(self, _e) -> None:  # noqa: N802
        p = QPainter(self)
        p.fillRect(self.rect(), QColor("#202225"))
        if self.img is None or self.img.isNull():
            return
        s = min(self.width() / self.img.width(), self.height() / self.img.height())
        w, h = self.img.width() * s, self.img.height() * s
        r = QRectF((self.width() - w) / 2, (self.height() - h) / 2, w, h)
        p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        p.drawImage(r, self.img)
        p.setPen(QPen(QColor("#33d6ff"), 2))
        c = r.center()
        for dx, dy in ((-14, 0), (14, 0), (0, -14), (0, 14)):
            p.drawLine(QPointF(c.x() + dx * 0.4, c.y() + dy * 0.4), QPointF(c.x() + dx, c.y() + dy))


class _ScanView(QWidget):
    def __init__(self, owner: "ScanClickDialog") -> None:
        super().__init__(owner)
        self.owner = owner
        self.img = None
        self.case = None
        self.px = (1.0, 1.0)
        self.view_um = scan_click.VIEW_UM
        self.setMinimumSize(420, 360)
        self.setCursor(Qt.CursorShape.CrossCursor)

    def _map(self):
        u, v = self.case["cand"].uv
        hw, hh = self.view_um / 2 / self.px[0], self.view_um / 2 / self.px[1]
        s = min(self.width() / (2 * hw), self.height() / (2 * hh))
        return s, u - self.width() / 2 / s, v - self.height() / 2 / s

    def to_scan(self, x: float, y: float):
        s, u0, v0 = self._map()
        return u0 + x / s, v0 + y / s

    def to_widget(self, u: float, v: float) -> QPointF:
        s, u0, v0 = self._map()
        return QPointF((u - u0) * s, (v - v0) * s)

    def paintEvent(self, _e) -> None:  # noqa: N802
        p = QPainter(self)
        p.fillRect(self.rect(), QColor("#3a3a3a"))
        if self.case is None or self.img is None or self.img.isNull():
            return
        s, u0, v0 = self._map()
        src = QRectF(u0, v0, self.width() / s, self.height() / s).intersected(
            QRectF(0, 0, self.img.width(), self.img.height()))
        if not src.isEmpty():
            p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, s < 1)
            p.drawImage(QRectF(self.to_widget(src.left(), src.top()), self.to_widget(src.right(), src.bottom())),
                        self.img, src)
        cand = self.case["cand"]
        bx, by, bw, bh = cand.box
        p.setPen(QPen(QColor("#ff3b30"), 1.5))
        p.drawRect(QRectF(self.to_widget(bx, by), self.to_widget(bx + bw, by + bh)))
        c = self.to_widget(*cand.uv)
        p.setPen(QPen(QColor("#ff3b30"), 2))
        p.drawLine(QPointF(c.x() - 12, c.y()), QPointF(c.x() + 12, c.y()))
        p.drawLine(QPointF(c.x(), c.y() - 12), QPointF(c.x(), c.y() + 12))
        res = self.owner.results[self.owner.i]
        a = res.get("auto")
        if a:
            p.setPen(QPen(QColor("#34c759"), 2, Qt.PenStyle.DashLine))
            p.drawRect(QRectF(self.to_widget(a["u"] - a["w"] / 2, a["v"] - a["h"] / 2),
                              self.to_widget(a["u"] + a["w"] / 2, a["v"] + a["h"] / 2)))
        if res.get("click"):
            k = self.to_widget(*res["click"])
            p.setPen(QPen(QColor("#ff9f0a"), 3))
            p.drawEllipse(k, 11, 11)
            p.drawLine(QPointF(k.x() - 18, k.y()), QPointF(k.x() + 18, k.y()))
            p.drawLine(QPointF(k.x(), k.y() - 18), QPointF(k.x(), k.y() + 18))

    def mousePressEvent(self, e) -> None:  # noqa: N802
        if self.case is not None and e.button() == Qt.MouseButton.LeftButton:
            pos = e.position()
            self.owner.set_click(self.to_scan(pos.x(), pos.y()))

    def wheelEvent(self, e) -> None:  # noqa: N802
        self.zoom(1 / 1.25 if e.angleDelta().y() > 0 else 1.25)

    def zoom(self, f: float) -> None:
        self.view_um = min(3000.0, max(60.0, self.view_um * f))
        self.update()


class ScanClickDialog(QDialog):
    """``cases`` 를 차례로 보여 주고 누른 자리를 받는다.  끝나면 ``out_dir`` 에 zip — :attr:`saved` · :attr:`summary`."""

    def __init__(self, cases: list, wafers: list, log: list, out_dir: Path, parent=None) -> None:
        super().__init__(parent)
        self.setWindowTitle(i18n.KO.SCAN_CLICK_TITLE)
        self.cases, self.wafers, self.log, self.out_dir = cases, wafers, log, Path(out_dir)
        self.results = [{} for _ in cases]
        self.i = 0
        self.saved: Path | None = None
        self.summary: list = []
        self.info = QLabel(self)
        self.info.setWordWrap(True)
        self.color = _ColorView(self)
        self.scan = _ScanView(self)
        mid = QHBoxLayout()
        left, right = QVBoxLayout(), QVBoxLayout()
        left.addWidget(QLabel(i18n.KO.SCAN_CLICK_COLOR, self))
        left.addWidget(self.color, 1)
        lab = QLabel(i18n.KO.SCAN_CLICK_SCAN, self)
        lab.setWordWrap(True)
        right.addWidget(lab)
        right.addWidget(self.scan, 1)
        mid.addLayout(left, 2)
        mid.addLayout(right, 3)
        bar = QHBoxLayout()
        self.b_auto = None
        for text, fn, role in ((i18n.KO.SCAN_CLICK_PREV, self.prev, "ghost"),
                               (i18n.KO.SCAN_CLICK_SKIP, self.skip, "ghost"),
                               (i18n.KO.SCAN_CLICK_TAKE_AUTO, self.take_auto, "ghost")):
            b = NeonButton(text, role=role)
            b.setAutoDefault(False)
            b.setFocusPolicy(Qt.FocusPolicy.NoFocus)
            b.clicked.connect(fn)
            bar.addWidget(b)
            self.b_auto = b
        bar.addStretch(1)
        bar.addWidget(QLabel(i18n.KO.SCAN_CLICK_ZOOM, self))
        for text, fn, role in ((i18n.KO.SCAN_CLICK_NEXT, self.next, "ghost"),
                               (i18n.KO.SCAN_CLICK_FINISH, self.finish, "primary")):
            b = NeonButton(text, role=role)
            b.setAutoDefault(False)
            b.setFocusPolicy(Qt.FocusPolicy.NoFocus)
            b.clicked.connect(fn)
            bar.addWidget(b)
        lay = QVBoxLayout(self)
        lay.addWidget(self.info)
        lay.addLayout(mid, 1)
        lay.addLayout(bar)
        self.resize(1500, 860)
        self.show_case()

    def show_case(self) -> None:
        c, res = self.cases[self.i], self.results[self.i]
        from ...coords import pixel_size, scan_image
        cand = c["cand"]
        self.scan.px = (pixel_size.scan_pixel_size_xy_recipe(cand.path.parent, scan_image.tile_recipe(cand.path.name))
                        or c["match"].pixel_xy)
        self.color.img, self.scan.img, self.scan.case = _load(c["color"]), _load(cand.path), c
        if "auto" not in res:
            try:
                res["auto"] = scan_click.suggest(c)
            except Exception:
                res["auto"] = None
        a = res.get("auto")
        self.b_auto.setEnabled(bool(a))
        auto = ""
        if a:
            auto = i18n.KO.SCAN_CLICK_AUTO_FMT.format(score=a["score"])
            if (a["scale"], a["orient"]) != (1.0, scan_click.ORIENTS[0]):
                auto += i18n.KO.SCAN_CLICK_AUTO_ODD_FMT.format(scale=a["scale"], orient=a["orient"])
        self.info.setText(i18n.KO.SCAN_CLICK_INFO_FMT.format(
            i=self.i + 1, n=len(self.cases), done=sum(1 for r in self.results if r.get("click")),
            wafer=c["wafer"], color=c["color"].name, scan=cand.path.name, px=self.scan.px[0], auto=auto))
        self.color.update()
        self.scan.update()

    def set_click(self, uv) -> None:
        self.results[self.i]["click"] = uv
        self.results[self.i]["status"] = scan_click.STATUS_CLICKED
        self.show_case()

    def take_auto(self) -> None:
        a = self.results[self.i].get("auto")
        if a:
            self.results[self.i]["click"] = (a["u"], a["v"])
            self.results[self.i]["status"] = scan_click.STATUS_TOOK_AUTO
            self.next()

    def skip(self) -> None:
        self.results[self.i].pop("click", None)
        self.results[self.i]["status"] = scan_click.STATUS_NOT_SEEN
        self.next()

    def next(self) -> None:
        if self.i + 1 < len(self.cases):
            self.i += 1
            self.show_case()
        else:
            self.finish()

    def prev(self) -> None:
        if self.i > 0:
            self.i -= 1
            self.show_case()

    def keyPressEvent(self, e) -> None:  # noqa: N802
        acts = {Qt.Key.Key_Return: self.next, Qt.Key.Key_Enter: self.next, Qt.Key.Key_S: self.skip,
                Qt.Key.Key_A: self.take_auto, Qt.Key.Key_Backspace: self.prev, Qt.Key.Key_Escape: self.finish,
                Qt.Key.Key_Plus: lambda: self.scan.zoom(1 / 1.25), Qt.Key.Key_Equal: lambda: self.scan.zoom(1 / 1.25),
                Qt.Key.Key_Minus: lambda: self.scan.zoom(1.25)}
        fn = acts.get(e.key())
        if fn is None:
            super().keyPressEvent(e)
        else:
            fn()

    def finish(self) -> None:
        if self.saved is None:
            self.out_dir.mkdir(parents=True, exist_ok=True)
            dst = self.out_dir / f"{i18n.KO.SCAN_CLICK_ZIP_PREFIX}{datetime.now():%Y%m%d_%H%M%S}.zip"
            self.summary = scan_click.write_zip(dst, self.cases, self.results, self.wafers, self.log)
            self.saved = dst
        self.accept()

    def reject(self) -> None:            # ✕ · Esc 로 닫아도 찍은 것은 남긴다
        if self.saved is None and any(r.get("status") for r in self.results):
            self.finish()
            return
        super().reject()
