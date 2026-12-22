"""도구 레일 아이콘 — 선 아이콘을 코드로 그린다(이미지 자원을 늘리지 않는다).

색은 글자색(ink)이고, 고해상도 화면을 위해 devicePixelRatio 만큼 크게 그려 얹는다."""

from __future__ import annotations

from PyQt6.QtCore import QPointF, QRectF, Qt
from PyQt6.QtGui import QColor, QIcon, QPainter, QPainterPath, QPen, QPixmap

from . import theme

_SIZE = 20


def _paint_camera(p: QPainter) -> None:
    p.drawRoundedRect(QRectF(2.5, 6, 15, 10.5), 2, 2)
    p.drawEllipse(QPointF(10, 11.2), 3.2, 3.2)
    p.drawLine(QPointF(7, 6), QPointF(8.2, 3.8))
    p.drawLine(QPointF(8.2, 3.8), QPointF(11.8, 3.8))
    p.drawLine(QPointF(11.8, 3.8), QPointF(13, 6))


def _paint_globe(p: QPainter) -> None:
    p.drawEllipse(QPointF(10, 10), 7.5, 7.5)
    p.drawEllipse(QPointF(10, 10), 3.2, 7.5)
    p.drawLine(QPointF(2.5, 10), QPointF(17.5, 10))


def _paint_doc(p: QPainter) -> None:
    p.drawRoundedRect(QRectF(4.5, 2.5, 11, 15), 1.5, 1.5)
    for y in (7.5, 10.5, 13.5):
        p.drawLine(QPointF(7, y), QPointF(13, y))


def _paint_bars(p: QPainter) -> None:
    p.drawLine(QPointF(3, 17), QPointF(17, 17))
    for x, top in ((5, 11), (9, 5), (13, 8.5)):
        p.drawRect(QRectF(x - 1.2, top, 2.4, 17 - top))


def _paint_sliders(p: QPainter) -> None:
    """가로 슬라이더 셋 — Threshold 미리보기."""
    for y, x in ((5, 12.5), (10, 7), (15, 11)):
        p.drawLine(QPointF(3, y), QPointF(17, y))
        p.drawEllipse(QPointF(x, y), 1.8, 1.8)


def _paint_search(p: QPainter) -> None:
    """돋보기 — 어느 Zone에서 왔니?(Defect 를 분류로 찾아보기)."""
    p.drawEllipse(QPointF(8.5, 8.5), 5.2, 5.2)
    p.drawLine(QPointF(12.3, 12.3), QPointF(17, 17))


def _paint_refresh(p: QPainter) -> None:
    p.drawArc(QRectF(3.5, 3.5, 13, 13), 40 * 16, 270 * 16)
    p.drawLine(QPointF(15.8, 3.2), QPointF(16.6, 7.2))
    p.drawLine(QPointF(16.6, 7.2), QPointF(12.6, 7.4))


def _paint_hourglass(p: QPainter) -> None:
    """모래시계 — Defect 타임머신(사용자 지정 2026-12-17)."""
    p.drawLine(QPointF(4.5, 2.8), QPointF(15.5, 2.8))
    p.drawLine(QPointF(4.5, 17.2), QPointF(15.5, 17.2))
    glass = QPainterPath(QPointF(6, 2.8))
    glass.cubicTo(QPointF(6, 7.5), QPointF(9.2, 8.6), QPointF(9.2, 10))
    glass.cubicTo(QPointF(9.2, 11.4), QPointF(6, 12.5), QPointF(6, 17.2))
    glass.moveTo(QPointF(14, 2.8))
    glass.cubicTo(QPointF(14, 7.5), QPointF(10.8, 8.6), QPointF(10.8, 10))
    glass.cubicTo(QPointF(10.8, 11.4), QPointF(14, 12.5), QPointF(14, 17.2))
    p.drawPath(glass)
    sand = QPainterPath(QPointF(7.3, 16.2))
    sand.quadTo(QPointF(10, 13.2), QPointF(12.7, 16.2))
    sand.closeSubpath()
    p.fillPath(sand, p.pen().color())
    p.drawLine(QPointF(10, 11.4), QPointF(10, 14))


def _paint_fold(p: QPainter) -> None:
    """« — 메뉴 접기."""
    for x in (8.5, 13.5):
        p.drawLine(QPointF(x, 5.5), QPointF(x - 4.5, 10))
        p.drawLine(QPointF(x - 4.5, 10), QPointF(x, 14.5))


def _paint_unfold(p: QPainter) -> None:
    """» — 메뉴 펼치기."""
    for x in (6.5, 11.5):
        p.drawLine(QPointF(x, 5.5), QPointF(x + 4.5, 10))
        p.drawLine(QPointF(x + 4.5, 10), QPointF(x, 14.5))


_PAINTERS = {"camera": _paint_camera, "globe": _paint_globe, "doc": _paint_doc,
             "bars": _paint_bars, "sliders": _paint_sliders, "search": _paint_search, "refresh": _paint_refresh, "hourglass": _paint_hourglass,
             "fold": _paint_fold, "unfold": _paint_unfold}


def rail_icon(name: str) -> QIcon:
    """``name`` 아이콘(camera·globe·doc·bars·sliders·search·refresh·hourglass·fold·unfold) — 알 수 없는 이름은 빈 아이콘."""
    paint = _PAINTERS.get(name)
    if paint is None:
        return QIcon()
    scale = 2                                   # 2배로 그려 고해상도에서도 또렷하게
    pm = QPixmap(_SIZE * scale, _SIZE * scale)
    pm.fill(Qt.GlobalColor.transparent)
    pm.setDevicePixelRatio(scale)
    p = QPainter(pm)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    pen = QPen(QColor(theme.INK))
    pen.setWidthF(1.5)
    pen.setCapStyle(Qt.PenCapStyle.RoundCap)
    pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
    p.setPen(pen)
    p.setBrush(Qt.BrushStyle.NoBrush)
    paint(p)
    p.end()
    return QIcon(pm)
