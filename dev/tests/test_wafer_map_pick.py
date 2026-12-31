"""Defect Map — 네모로 묶어서 사진 보기 (현택님 2026-12-31 'B안').

지키는 계약:

- 확대하지 않은 맵은 그냥 끌면 네모, 확대한 뒤에는 끌면 이동이고 Shift 를 누른 채 끌면 네모다.
- 네모 안의 점만 진하고 나머지는 흐리다.  맵의 크기 · 자리 · 점 자료는 그대로다.
- 사진은 원 옆 빈 곳에 뜬다.  모자라면 한 줄로, 그래도 맵에 걸리면 고른 점을 덜 가리는 쪽에.
- 사진이 없는 Defect 는 칸을 만들지 않고 '사진 없음 n개' 로 센다 — 정보파일에 있어도 파일이 없으면 없는 것이다.
- 처음 60장만 만들고 [더 보기].  사진 왼쪽 아래 (col, row) 는 장비 화면 번호(``MapPoint.col/row``)다.
- 사진에 올리면 점이, 점에 올리면 사진이 켜진다.  Esc 나 빈 곳을 누르면 풀린다(전체화면이면 Esc 는 먼저 고른 것을).
- 사진은 일꾼이 맵 전용 저화질 캐시로 읽는다.
"""
from __future__ import annotations

import threading
import time
from dataclasses import replace
from pathlib import Path

import pytest

pytest.importorskip("PyQt6.QtWidgets")
cv2 = pytest.importorskip("cv2")
import numpy as np                                                    # noqa: E402
from PyQt6.QtCore import QEvent, QPoint, QPointF, QRect, Qt            # noqa: E402
from PyQt6.QtGui import QEnterEvent                                    # noqa: E402
from PyQt6.QtTest import QTest                                         # noqa: E402

from aoi_verification.app import i18n                                  # noqa: E402
from aoi_verification.app.coords import wafer_map as wm                # noqa: E402
from aoi_verification.app.ui.widgets import wafer_map_dialog as wmd    # noqa: E402
from aoi_verification.app.utils import image_io                        # noqa: E402

PITCH = 20000.0
FRAME = wm.WaferFrame(diameter=300000.0, pitch_x=PITCH, pitch_y=PITCH, grid_x0=0.0, grid_y0=0.0,
                      center_source=wm.SOURCE_OBSERVED, kind="camtek")
JPG = cv2.imencode(".jpg", np.full((90, 120, 3), 120, np.uint8))[1].tobytes()


def _point(folder: Path, i: int, x: float, y: float, *, file: bool = True, photo: bool = True, **kw):
    p = folder / (f"p{i}.jpeg" if photo else wmd.FLT_KEY_FMT.format(n=i))
    if file and photo:
        p.write_bytes(JPG)
    return wm.MapPoint(p, x, y, kw.get("col", i), kw.get("row", 7), kw.get("matched"), 1.0, 1.0, has_photo=photo)


def _data(points, **kw):
    return wm.MapData(frame=FRAME, points=tuple(points), unplaced=(), **kw)


def _spin(app, pred=lambda: False, s: float = 5.0) -> bool:
    end = time.monotonic() + s
    while time.monotonic() < end:
        app.processEvents()
        if pred():
            return True
        time.sleep(0.004)
    return False


@pytest.fixture
def panel(styled_qapp):
    made = []

    def make(points, size=(1292, 680), **kw):
        p = wmd._MapPanel()
        p.resize(*size)
        p.show()
        p.show_map("맵", _data(points, **kw))
        _spin(styled_qapp, s=0.05)
        made.append(p)
        return p
    yield make
    for p in made:
        p.close()
        p.deleteLater()


def _drag(view, um0, um1, mods=Qt.KeyboardModifier.NoModifier, release=True):
    """평면 µm 두 점을 잇는 끌기."""
    m = view._mapper()
    a, b = m.to_px(*um0).toPoint(), m.to_px(*um1).toPoint()
    QTest.mousePress(view, Qt.MouseButton.LeftButton, mods, a)
    for k in (1, 2, 3):
        QTest.mouseMove(view, a + (b - a) * k / 3)
    if release:
        QTest.mouseRelease(view, Qt.MouseButton.LeftButton, mods, b)


def _zoom(view, z: float) -> None:
    view._zoom = z
    view.update()


# ── 고르기 ──────────────────────────────────────────────────────────────────
def test_box_picks_points_and_shows_their_photos_beside_the_wafer(panel, styled_qapp, tmp_path):
    ui, seen = threading.get_ident(), []
    pts = [_point(tmp_path, i, 60000 + 3000 * i, -40000) for i in range(4)] + [_point(tmp_path, 9, -80000, 0)]
    p = panel(pts)
    size, geo = p.view.size(), p.view.geometry()
    real = image_io.get_map_thumb_path
    try:
        image_io.get_map_thumb_path = lambda path: (seen.append(threading.get_ident()), real(path))[1]
        _drag(p.view, (50000, -50000), (80000, -30000))
        assert [q.path.name for q in p.view.picked_points()] == ["p0.jpeg", "p1.jpeg", "p2.jpeg", "p3.jpeg"]
        assert _spin(styled_qapp, lambda: len(p.strip._tiles) == 4
                     and all(not t.pic.pixmap().isNull() for t in p.strip._tiles.values()))
    finally:
        image_io.get_map_thumb_path = real
    assert seen and ui not in seen                                       # 서버 사진은 일꾼이 읽는다
    assert "고른 Defect 4개" in p.legend.text() and "사진 없음" not in p.legend.text()
    assert (p.view.size(), p.view.geometry()) == (size, geo)             # 맵 크기 · 자리는 그대로
    circle = p.view.width() / 2 + min(p.view.width(), p.view.height()) * 0.46
    assert p.strip.isVisible() and p.strip.x() >= circle and p.strip._cols == 2       # 원 오른쪽 빈 곳, 두 줄
    assert [t.cap.text() for t in p.strip._tiles.values()] == ["(0, 7)", "(1, 7)", "(2, 7)", "(3, 7)"]


def test_unpicked_points_are_pale_and_the_data_is_untouched(panel, tmp_path):
    a, b = _point(tmp_path, 0, 60000, 0), _point(tmp_path, 1, -60000, 0)
    p = panel([a, b])
    data = p.view.data()

    def color(q):
        return p.view.grab().toImage().pixelColor(p.view.point_px(q).toPoint()).name()
    full = color(a)
    assert color(b) == full
    _drag(p.view, (50000, -9000), (70000, 9000))
    assert color(a) == full and color(b) != full
    assert p.view.data() is data
    p.view.set_fill_dies(True)                       # die 색칠 중에도 고른 칸만 진하다
    m = p.view._mapper()

    def cell(x, y):
        return p.view.grab().toImage().pixelColor(m.to_px(x, y).toPoint()).name()
    assert cell(75000, 15000) == full and cell(-55000, 15000) != full


def test_zoomed_map_pans_on_drag_and_picks_with_shift(panel, tmp_path):
    p = panel([_point(tmp_path, 0, 5000, 5000)])
    _zoom(p.view, 2.0)
    _drag(p.view, (0, 0), (10000, 10000))
    assert not p.view.has_pick() and p.view._pan != QPointF(0, 0)        # 지금처럼 이동
    _drag(p.view, (0, 0), (10000, 10000), Qt.KeyboardModifier.ShiftModifier)
    assert p.view.has_pick() and len(p.view.picked_points()) == 1


def test_empty_box_and_empty_click_and_rotation_unpick(panel, styled_qapp, tmp_path):
    p = panel([_point(tmp_path, 0, 5000, 5000)])

    def pick():
        _drag(p.view, (0, 0), (10000, 10000))
        assert p.view.has_pick() and _spin(styled_qapp, p.strip.isVisible)
    pick()
    QTest.mouseClick(p.view, Qt.MouseButton.LeftButton, pos=p.view._mapper().to_px(5000, 5000).toPoint())
    assert p.view.has_pick()                                             # 점을 누른 것은 풀지 않는다
    QTest.mouseClick(p.view, Qt.MouseButton.LeftButton, pos=QPoint(20, 20))
    assert not p.view.has_pick() and not p.strip.isVisible() and "고른" not in p.legend.text()
    pick()
    _drag(p.view, (-90000, -90000), (-70000, -70000))                    # 아무것도 안 든 네모
    assert not p.view.has_pick() and not p.strip.isVisible()
    pick()
    p.view.set_rotation(1)
    assert not p.view.has_pick() and not p.strip.isVisible()
    pick()
    p.show_map("다음", _data([_point(tmp_path, 1, 0, 0)]))
    assert not p.view.has_pick() and not p.strip.isVisible()


# ── 사진 줄 ─────────────────────────────────────────────────────────────────
def test_defects_without_a_photo_are_counted_not_drawn(panel, styled_qapp, tmp_path):
    pts = [_point(tmp_path, 0, 1000, 0), _point(tmp_path, 1, 2000, 0, photo=False),
           _point(tmp_path, 2, 3000, 0, file=False)]                      # 정보파일에만 있고 사진 파일이 없다
    p = panel(pts)
    p.view.set_all_mode(False)
    _drag(p.view, (-5000, -5000), (9000, 5000), release=False)
    assert "고른 Defect 3개" in p.legend.text() and not p.strip.isVisible()      # 끄는 동안은 수만
    m = p.view._mapper()
    QTest.mouseRelease(p.view, Qt.MouseButton.LeftButton, pos=m.to_px(9000, 5000).toPoint())
    assert _spin(styled_qapp, lambda: "사진 없음 2개" in p.legend.text())
    assert [q.name for q in p.strip._tiles] == ["p0.jpeg"]


def test_unreadable_folder_is_not_called_missing(panel, styled_qapp, tmp_path):
    p = panel([_point(tmp_path / "없는 폴더", 0, 1000, 0, file=False)])
    _drag(p.view, (-5000, -5000), (9000, 5000))
    assert _spin(styled_qapp, lambda: len(p.strip._tiles) == 1)
    assert "사진 없음" not in p.legend.text()


def test_only_sixty_at_first_then_more(panel, styled_qapp, tmp_path):
    p = panel([_point(tmp_path, i, 100.0 * i, 0) for i in range(130)])
    _drag(p.view, (-5000, -5000), (20000, 5000))
    assert _spin(styled_qapp, lambda: len(p.strip._tiles) == 60)
    more = p.strip.more_btn
    assert more.isVisibleTo(p.strip) and more.text() == i18n.KO.WAFER_MAP_PICKED_MORE_FMT.format(n=60)
    more.click()
    assert len(p.strip._tiles) == 120 and more.text() == i18n.KO.WAFER_MAP_PICKED_MORE_FMT.format(n=10)
    more.click()
    assert len(p.strip._tiles) == 130 and not more.isVisibleTo(p.strip)
    # 온전한 줄만 보인다
    assert (p.strip.height() + wmd.PICK_GAP) % (wmd.PICK_PX + wmd.PICK_GAP) == 0


def test_photo_and_point_light_each_other(panel, styled_qapp, tmp_path):
    pts = [_point(tmp_path, i, 60000 + 4000 * i, 0) for i in range(12)]
    p = panel(pts)
    _drag(p.view, (55000, -9000), (120000, 9000))
    assert _spin(styled_qapp, lambda: len(p.strip._tiles) == 12)
    tile = p.strip._tiles[pts[1].path]
    at = QPointF(5, 5)
    styled_qapp.sendEvent(tile, QEnterEvent(at, at, at))
    assert p.view._hover is p.view.picked_points()[1] and tile.ring.isVisibleTo(p.strip)
    styled_qapp.sendEvent(p.strip, QEvent(QEvent.Type.Leave))
    assert p.view._hover is None and not tile.ring.isVisibleTo(p.strip)
    last = p.strip._tiles[pts[11].path]
    QTest.mouseMove(p.view, QPoint(30, 30))
    QTest.mouseMove(p.view, p.view.point_px(pts[11]).toPoint())
    assert last.ring.isVisibleTo(p.strip)
    seen = QRect(QPoint(0, p.strip.verticalScrollBar().value()), p.strip.viewport().size())
    assert seen.contains(last.geometry().adjusted(0, 0, -1, -1))         # 안 보이던 사진은 굴려서 보인다


def test_narrow_map_uses_one_column_and_avoids_the_picked_points(panel, styled_qapp, tmp_path):
    """두 맵을 나란히 볼 때처럼 원 옆이 모자라면 — 한 줄, 고른 점을 덜 가리는 쪽."""
    right = [_point(tmp_path, i, 100000 + 2000 * i, 0) for i in range(3)]
    left = [_point(tmp_path, 10 + i, -100000 - 2000 * i, 0) for i in range(3)]
    p = panel(right + left, size=(620, 640))
    size = p.view.size()
    for lo, hi, side in ((90000, 110000, "left"), (-110000, -90000, "right")):
        _drag(p.view, (lo, -9000), (hi, 9000))
        assert _spin(styled_qapp, p.strip.isVisible) and p.strip._cols == 1
        assert not any(p.strip.geometry().contains(p.view.point_px(q).toPoint()) for q in p.view.picked_points())
        assert (p.strip.x() < 20) is (side == "left") and p.view.size() == size
        p.view.clear_pick()


def test_pressing_or_scrolling_the_photos_does_not_reach_the_map(panel, styled_qapp, tmp_path):
    p = panel([_point(tmp_path, i, 100.0 * i, 0) for i in range(30)])
    _drag(p.view, (-5000, -5000), (20000, 5000))
    assert _spin(styled_qapp, lambda: len(p.strip._tiles) == 30)
    QTest.mouseClick(next(iter(p.strip._tiles.values())), Qt.MouseButton.LeftButton)
    QTest.mouseClick(p.strip.viewport(), Qt.MouseButton.LeftButton, pos=QPoint(p.strip.viewport().width() - 2, 40))
    assert p.view.has_pick()
    from PyQt6.QtGui import QWheelEvent
    for _ in range(12):                                                  # 끝까지 내려가도 맵이 커지지 않는다
        styled_qapp.sendEvent(p.strip.viewport(), QWheelEvent(
            QPointF(9, 9), QPointF(9, 9), QPoint(0, 0), QPoint(0, -120), Qt.MouseButton.NoButton,
            Qt.KeyboardModifier.NoModifier, Qt.ScrollPhase.NoScrollPhase, False))
    bar = p.strip.verticalScrollBar()
    assert p.view.zoom() == 1.0 and bar.value() == bar.maximum() > 0


def test_legend_keeps_its_height_so_the_map_does_not_shrink(panel, styled_qapp, tmp_path):
    """두 맵을 나란히 보면 범례가 꽉 차 있다 — 고른 수가 붙어 줄이 늘면 맵이 줄어든다."""
    pts = [_point(tmp_path, i, 1000.0 * i, 0, matched=(None, True, False)[i % 3]) for i in range(9)]
    p = panel(pts, size=(640, 640), judged=True)
    size, h = p.view.size(), p.legend.height()
    _drag(p.view, (-5000, -5000), (20000, 5000))
    _spin(styled_qapp, s=0.1)
    assert "고른 Defect 9개" in p.legend.text()
    assert (p.view.size(), p.legend.height()) == (size, h)


# ── 창 ─────────────────────────────────────────────────────────────────────
def test_two_maps_pick_apart_and_esc_clears_before_leaving_fullscreen(styled_qapp, tmp_path):
    dlg = wmd.WaferMapDialog()
    dlg.resize(1300, 800)
    dlg.show()
    try:
        dlg._empty_open.set_empty(False)
        a, b = _data([_point(tmp_path, 0, 5000, 5000)]), _data([_point(tmp_path, 1, 5000, 5000)])
        dlg._show_maps(("기준", a), ("검증", b))
        _spin(styled_qapp, s=0.05)
        left, right = dlg.left.view, dlg.right.view
        assert not dlg._unpick_key.isEnabled()
        _drag(left, (0, 0), (10000, 10000))
        assert left.has_pick() and not right.has_pick() and dlg._unpick_key.isEnabled()
        _drag(right, (0, 0), (10000, 10000))
        assert left.has_pick() and right.has_pick()
        dlg._unpick_key.activated.emit()                                 # Esc
        assert not left.has_pick() and not right.has_pick() and not dlg._unpick_key.isEnabled()
        dlg.set_fullscreen(True)
        _spin(styled_qapp, s=0.05)
        _drag(left, (0, 0), (10000, 10000))
        left.setFocus()
        _spin(styled_qapp, s=0.05)
        QTest.keyClick(left, Qt.Key.Key_Escape)
        assert not left.has_pick() and dlg.is_fullscreen()
        QTest.keyClick(left, Qt.Key.Key_Escape)
        assert not dlg.is_fullscreen() and dlg.isVisible()
    finally:
        dlg.close()
        dlg.deleteLater()


def test_double_click_on_a_point_still_opens_its_info(panel, tmp_path):
    p = panel([_point(tmp_path, 0, 5000, 5000)])
    got = []
    p.view.point_activated.connect(got.append)
    _drag(p.view, (0, 0), (10000, 10000))
    at = p.view.point_px(p.view.data().points[0]).toPoint()
    QTest.mouseClick(p.view, Qt.MouseButton.LeftButton, pos=at)
    QTest.mouseDClick(p.view, Qt.MouseButton.LeftButton, pos=at)
    assert [g.name for g in got] == ["p0.jpeg"] and p.view.has_pick()


def test_picked_photo_shows_the_screen_number(panel, styled_qapp, tmp_path):
    """레시피에 화면 번호 시프트가 있으면 사진의 (col, row) 도 장비 화면 번호다(실제 die 번호가 아니다)."""
    from aoi_verification.app.coords import clear_caches, resolve_batch
    clear_caches()
    (tmp_path / "ColorImageGrabingInfo.ini").write_text("[a.jpeg]\nX=75000\nY=95000\nCol=3\nRow=4\n", encoding="utf-8")
    (tmp_path / "Params_WaferInfo.ini").write_text(
        "[Geometry]\nDieStep_X=20000\nDieStep_Y=20000\n[Geometric]\nDiameter=300000\nCenter_X=150000\nCenter_Y=150000\n",
        encoding="utf-8")
    photo = tmp_path / "a.jpeg"
    photo.write_bytes(JPG)
    coord = resolve_batch([photo])[photo]
    data = wm.build_map({photo: replace(coord, col_shift=-1, row_shift=2)})
    p = panel([])
    p.show_map("맵", data)
    q = data.points[0]
    _drag(p.view, (q.x - 9000, q.y - 9000), (q.x + 9000, q.y + 9000))
    assert _spin(styled_qapp, lambda: len(p.strip._tiles) == 1)
    assert p.strip._tiles[photo].cap.text() == f"({coord.col - 1}, {coord.row + 2})"
    clear_caches()
