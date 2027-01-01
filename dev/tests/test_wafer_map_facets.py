"""Defect Map — 레시피 · Zone · 사진 종류로 골라 보기 (현택님 고르심 2026-12-31 'C안. 작은 맵을 누르기').

지키는 계약:

- 레시피 · Zone 은 Surface.flt 레코드의 값이고, 이름은 그 폴더 파일에서 읽는다(실물 TB500 x20 / x5).
- 사진이 한 장도 없어도 Defect 기록이 있으면 맵이 열린다.
- 컬러 사진이 없는 Defect 는 '흑백 사진만' 과 '사진 없음' 을 가른다.  못 가리면 '사진 모름' — '없음' 이라고 하지 않는다.
- 작은 맵은 레시피가 둘 이상이거나 Zone 을 알 때 나오고(Zone 1개여도 Zone 칸을 낸다), 맵의 크기 · 자리를 건드리지 않는다.  누르면 그것만, 다시 누르면 풀린다.
- 장비가 저장 상한에서 멈춘 웨이퍼는 노란 띠로 알린다.
"""
from __future__ import annotations

import shutil
from collections import Counter
from pathlib import Path

import pytest

pytest.importorskip("PyQt6.QtWidgets")
Image = pytest.importorskip("PIL.Image")

from aoi_verification.app import coords, i18n                                  # noqa: E402
from aoi_verification.app.coords import map_facets as mf, scan_image as si     # noqa: E402
from aoi_verification.app.coords import wafer_map as wm                        # noqa: E402
from aoi_verification.app.ui.widgets import wafer_map_dialog as wmd            # noqa: E402

DEV = Path(__file__).resolve().parents[1]
X5 = DEV / "Threshold 확인" / "TB500_RDL2 Multi x5" / "32256E25EWB4"
FLU = DEV / "좌표 확인" / "멀티레시피(Height)" / "GX57527979(T254 FLU-1122N AOI-16)"
OLD = DEV / "Threshold 확인" / "KENDALL MEOL 구형 flt" / "GX57527840"           # 레시피 칸이 없는 옛 기록


@pytest.fixture(autouse=True)
def _fresh():
    coords.clear_caches()
    si.clear_caches()
    yield
    coords.clear_caches()
    si.clear_caches()


def _map(*folders):
    return wmd.folder_map(list(folders), lambda *_a: None)[0]


def _shots(data) -> dict:
    return dict(Counter(map(mf.shot_of, data.points)))


@pytest.fixture
def flu(tmp_path):
    """실물 폴더 + 이름만 있던 사진을 합성으로 채운 것(Scan 은 AOI-16 크기로 — 세로 1792)."""
    d = tmp_path / "GX57527979"
    shutil.copytree(FLU, d)
    names = [n for n in (d / "사진목록.txt").read_text(encoding="utf-8").splitlines() if n and n[0] != "#"]
    Image.new("L", (3200, 1792), 120).save(tmp_path / "s.jpg")
    scan = (tmp_path / "s.jpg").read_bytes()
    for n in names:
        if n.lower().endswith((".jpeg", ".jpg")):
            (d / n).write_bytes(scan if si.is_scan_name(n) else b"x")
    return d


# ── 값 ──────────────────────────────────────────────────────────────────────
def test_real_two_recipe_wafer_without_any_photo_opens_with_its_recipes_and_zones():
    assert wmd.classify_folder(X5) == ("slot", {})                 # 예전엔 '이 폴더에는 사진이 없습니다'
    data = _map(X5)
    assert len(data.points) == 951 and _shots(data) == {mf.NONE: 951}
    assert mf.recipe_tree(data.points) == [
        ("x20", 926, [("2um", 825), ("2um_Outer", 50), ("Surface RDL", 20), ("ScanArea", 31)]),
        ("x5", 25, [("space", 12), ("Scan Area", 13)])]


def test_record_without_a_recipe_column_is_the_only_recipe():
    tree = mf.recipe_tree(_map(OLD).points)
    assert tree == [("Default", 440, [("OP", 439), ("Scan Area", 1)])]


def test_shot_kinds_follow_the_files_that_are_really_there(flu):
    data = _map(flu)
    assert _shots(data) == {mf.COLOR: 351} and data.unplaced == wm.build_map(
        wmd.map_coords(wmd._map_photos(flu), whole_folder=True)[0]).unplaced
    assert [(r, n) for r, n, _z in mf.recipe_tree(data.points)] == [("BS_1", 4), ("BS_2", 100), ("BS_3", 236), ("BS_3D", 11)]
    color = sorted(flu.glob("*.c.*"))
    for p in color[::3]:
        p.unlink()
    coords.clear_caches()
    si.clear_caches()
    assert _shots(_map(flu)) == {mf.COLOR: 351 - len(color[::3]), mf.GRAY: len(color[::3])}      # Scan 은 다 있다
    for p in flu.glob("*.t.*"):
        p.unlink()
    coords.clear_caches()
    si.clear_caches()
    data = _map(flu)
    assert _shots(data) == {mf.COLOR: 351 - len(color[::3]), mf.NONE: len(color[::3])}
    assert all(p.has_photo == (mf.shot_of(p) == mf.COLOR) for p in data.points)


def test_gray_agrees_with_the_scan_that_opens(flu):
    """'흑백 사진만' 이라고 한 Defect 는 눌렀을 때 정말 Scan 이 열리고, '없음' 은 열 것이 없다."""
    for p in flu.glob("*.c.*"):
        p.unlink()
    for p in sorted(flu.glob("*.t.*"))[::4]:
        p.unlink()
    points = _map(flu).points
    assert {mf.shot_of(p) for p in points} == {mf.GRAY, mf.NONE}
    for p in points[::12]:
        assert (wmd.find_owner(p.path) is not None) is (mf.shot_of(p) == mf.GRAY)
    gray = next(p for p in points if mf.shot_of(p) == mf.GRAY)
    assert mf.gray_thumb(gray.path, 120)[:2] == b"\xff\xd8"
    assert mf.gray_thumb(next(p for p in points if mf.shot_of(p) == mf.NONE).path, 120) is None


def test_scans_that_cannot_be_located_are_not_called_missing(flu, monkeypatch):
    for p in flu.glob("*.c.*"):
        p.unlink()
    (flu / si.SCAN_LIST_NAME).unlink()                               # 사진은 있는데 자리 목록이 없다
    assert set(_shots(_map(flu))) == {mf.UNSURE}

    def lost(*_a):
        raise OSError("끊김")
    monkeypatch.setattr(si, "covered_many", lost)
    assert set(_shots(_map(flu))) == {mf.UNSURE}


def test_saving_stopped_at_the_cap_is_told(tmp_path):
    d = tmp_path / "32256E25EWB4"
    shutil.copytree(X5, d)

    def told(cap):
        (d / "GlobalRTP.ini").write_text(f"[GLOBAL_RTP]\nMaxFaultsPerWafer={cap}\n", encoding="utf-8")
        data = _map(d)
        assert (wm.WARN_CUT in dict(wm.map_warnings(data))) == bool(data.cut_caps)
        return wm.warning_reasons(data) if data.cut_caps else ""
    assert told(0) == told(3000) == ""
    assert i18n.KO.WAFER_MAP_WARN_CUT_FMT.format(cap=951) in told(951)
    assert wm.WARN_CUT not in wm.DANGER_CODES


def test_lot_of_records_only_wafers_opens(tmp_path):
    for n in ("W1", "W2"):
        shutil.copytree(X5, tmp_path / "LOT" / n)
    kind, slots = wmd.classify_folder(tmp_path / "LOT")
    assert kind == "lot" and sorted(slots) == ["W1", "W2"]
    data = _map(*slots.values())
    assert mf.recipe_tree(data.points)[0][:2] == ("x20", 2 * 926)      # 이름이 같은 레시피는 하나로


# ── 화면 ────────────────────────────────────────────────────────────────────
@pytest.fixture
def panel(styled_qapp):
    p = wmd._MapPanel()
    p.resize(1292, 680)
    p.show()
    styled_qapp.processEvents()
    yield p
    p.close()
    p.deleteLater()


def _press(p, column: int, i: int):
    p.minis._columns[column][i].click()


def test_small_maps_pick_recipe_then_zone_and_release(panel, styled_qapp):
    data = _map(X5)
    panel.show_map("맵", data)
    styled_qapp.processEvents()
    size = panel.view.size()
    first, second = panel.minis._columns
    assert [(b.label, b.n) for b in first] == [("전체", 951), ("x20", 926), ("x5", 25)] and not second
    assert first[0].isChecked() and panel.view.data() is data
    _press(panel, 0, 1)
    assert panel.count.text() == "Defect 926개" and panel.shot_chips["none"].text() == "사진 없음  926"
    assert [b.label for b in panel.minis._columns[1]] == ["2um", "2um_Outer", "Surface RDL", "ScanArea"]
    _press(panel, 1, 1)
    assert panel.count.text() == "Defect 50개" and {p.facet.zone for p in panel.view.data().points} == {"2um_Outer"}
    assert [b.label for c in panel.minis._columns for b in c if b.isChecked()] == ["2um_Outer"]
    circle = panel.view.width() / 2 - panel.view.height() * 0.46
    assert panel.minis.geometry().right() <= circle and panel.view.size() == size      # 원을 가리지 않고 맵은 그대로
    _press(panel, 1, 1)                                             # 다시 누르면 레시피로
    assert panel.count.text() == "Defect 926개"
    _press(panel, 0, 1)                                             # 또 누르면 전체
    assert panel.view.data() is data and not panel.minis._columns[1]


def test_small_maps_are_72_with_room_for_the_name(panel, styled_qapp):
    """현택님 2027-01-01 '2안 72' — 원 72, 칸 폭 120(이름이 잘리지 않게).  창이 커도 더 키우지 않는다."""
    for size in ((1292, 680), (1900, 1000)):
        panel.resize(*size)
        panel.show_map("맵", _map(X5))
        _press(panel, 0, 1)
        styled_qapp.processEvents()
        tiles = [b for col in panel.minis._columns for b in col]
        assert tiles and {b.width() for b in tiles} == {120}
        assert {round(b.pic.deviceIndependentSize().width()) for b in tiles} == {72}
        _press(panel, 0, 1)


def test_view_stays_where_it_was_when_only_the_points_change(panel):
    panel.show_map("맵", _map(X5))
    panel.view._zoom = 3.0
    _press(panel, 0, 2)
    assert panel.view.zoom() == 3.0
    panel.show_map("맵", _map(X5))                                  # 새로 그린 맵은 처음 크기로, 고른 것은 이어서
    assert panel.view.zoom() == 1.0 and panel.count.text() == "Defect 25개"


def test_one_zone_is_shown_too(panel):
    """Zone 이 1개뿐이어도 Zone 칸을 낸다(현택님 2027-01-02 '1개의 zone에서만 잡힌건 … 나오도록 해줘')."""
    data = _map(OLD)
    panel.show_map("맵", data)
    assert [[b.label for b in c] for c in panel.minis._columns] == [["전체"], ["OP", "Scan Area"]]
    one = tuple(p for p in data.points if p.facet.zone == "OP")                 # 레시피 하나 · Zone 하나
    panel.show_map("맵", wm.MapData(frame=data.frame, points=one, unplaced=()))
    assert [[b.label for b in c] for c in panel.minis._columns] == [["전체"], ["OP"]]
    assert panel.minis.isVisibleTo(panel) and panel.minis._zones_box.isVisibleTo(panel)


def test_picked_recipe_with_one_zone_shows_that_zone(panel):
    data = _map(X5)
    one = tuple(p for p in data.points if p.facet.recipe == "x20" or p.facet.zone == "space")   # x5 는 Zone 하나
    panel.show_map("맵", wm.MapData(frame=data.frame, points=one, unplaced=()))
    _press(panel, 0, 2)
    assert [(b.label, b.n) for b in panel.minis._columns[1]] == [("space", 12)]
    assert panel.minis._zones_box.isVisibleTo(panel) and panel.count.text() == "Defect 12개"


def test_picked_zone_missing_on_the_next_map_releases_to_all(panel):
    """레시피가 하나면 레시피만 고른 상태는 없다 — 고른 Zone 이 다음 맵에 없으면 전체로 푼다(따로 검토 2027-01-01)."""
    from dataclasses import replace
    data = _map(OLD)
    panel.show_map("맵", data)
    _press(panel, 1, 1)                                                          # Scan Area
    op = tuple(p for p in data.points if p.facet.zone == "OP")
    points = op + (replace(op[0], facet=None),)                                   # 레시피를 모르는 Defect 하나
    panel.show_map("맵", wm.MapData(frame=data.frame, points=points, unplaced=()))
    assert panel.count.text() == f"Defect {len(points)}개"
    assert [b.label for c in panel.minis._columns for b in c if b.isChecked()] == ["전체"]


def test_zone_nobody_knows_is_not_shown(panel):
    """Zone 을 하나도 모르면 'Zone 모름' 칸만 따로 내지 않는다 — 레시피 하나면 고를 것이 없다."""
    from dataclasses import replace
    data = _map(OLD)
    unknown = tuple(replace(p, facet=p.facet._replace(zone="", zone_no=0)) for p in data.points)
    panel.show_map("맵", wm.MapData(frame=data.frame, points=unknown, unplaced=()))
    assert not panel.minis.has_choice() and not panel.minis.isVisibleTo(panel)


def test_copied_numbers_paste_into_excel(panel, styled_qapp):
    panel.show_map("맵", _map(X5))
    _press(panel, 0, 2)
    panel.shot_chips["none"].click()
    panel.copy_btn.click()
    rows = [r.split("\t") for r in styled_qapp.clipboard().text().split("\n")]
    assert tuple(rows[0]) == i18n.KO.WAFER_MAP_COPY_HEAD and len(rows) == 26
    p = panel.view.data().points[0]
    assert rows[1] == [X5.name, "x5", p.facet.zone, str(p.col), str(p.row), f"{p.die_x:.0f}", f"{p.die_y:.0f}"]
    assert panel.copy_btn.text() == "25개 복사함"


def test_empty_circle_is_drawn_for_a_defect_without_a_photo(panel):
    panel.show_map("맵", _map(X5))
    _press(panel, 0, 2)
    panel.view.set_dot_radius(6)
    p = panel.view.data().points[0]
    at = panel.view.point_px(p).toPoint()
    img = panel.view.grab().toImage()
    ratio = img.devicePixelRatio()
    from aoi_verification.app.ui import theme
    assert img.pixelColor(round(at.x() * ratio), round(at.y() * ratio)).name() == theme.ELEV.lower()


def test_tip_says_recipe_zone_and_no_photo():
    from aoi_verification.app.ui.widgets.wafer_map_view import WaferMapView
    p = next(p for p in _map(X5).points if p.facet.zone == "2um_Outer")
    html = WaferMapView._tip_html(p, None)
    assert "x20 · 2um_Outer" in html and "사진 없음" in html and "Surface.flt" not in html


def test_dropped_scan_photo_is_not_called_missing(flu, styled_qapp):
    """끌어놓은 흑백 Scan 안의 Defect 는 '사진 없음' 이 아니다(독립 검토 2026-12-31)."""
    for p in flu.glob("*.c.*"):
        p.unlink()
    scan = next(p for p in sorted(flu.glob("*.t.*")) if si.defects_in(p).hits)
    dlg = wmd.WaferMapDialog()
    try:
        dlg.show_images([scan])
        dlg._build_thread.wait(20000)
        styled_qapp.processEvents()
        points = dlg.left.view.data().points
        assert points and {mf.shot_of(p) for p in points} == {mf.GRAY}
        assert not dlg.left.minis.has_choice()                      # 끌어놓은 사진 맵에는 작은 맵이 없다
    finally:
        dlg.close()
        dlg.deleteLater()


def test_photo_strip_does_not_cover_the_small_maps(panel):
    panel.show_map("맵", _map(X5))
    assert panel.strip.keep_right
    panel.set_chrome_visible(False)                                 # 전체화면 — 작은 맵이 숨으면 막지 않는다
    assert not panel.strip.keep_right
    panel.set_chrome_visible(True)
    assert panel.strip.keep_right
    panel.show_map("맵", wm.MapData(frame=panel.view.data().frame, points=(), unplaced=()))
    assert not panel.strip.keep_right


@pytest.mark.parametrize("matched, key", [(None, "neutral"), (True, "matched"), (False, "unmatched")])
def test_filled_dots_have_no_outline(styled_qapp, matched, key):
    """채운 점은 한 색이다 — 원 테두리 펜이 남아 점마다 회갈색 둘레가 생긴 적이 있다(엑셀 그림에도, 독립 검토 2026-12-31)."""
    from aoi_verification.app.ui.widgets import wafer_map_view as wv
    frame = wm.WaferFrame(diameter=300000.0, pitch_x=None, pitch_y=None, grid_x0=0.0, grid_y0=0.0,
                          center_source=wm.SOURCE_OBSERVED, kind="camtek")
    data = wm.MapData(frame=frame, points=(wm.MapPoint(Path("a.jpeg"), 0.0, 0.0, None, None, matched),), unplaced=())
    img = wv.render_map_image(data, size=720)                       # 점 반지름 3
    want = wv._colors()[key]
    solid = [(x, y) for x in range(355, 366) for y in range(355, 366) if (x + .5 - 360) ** 2 + (y + .5 - 360) ** 2 <= 2.2 ** 2]
    assert solid and all(img.pixelColor(x, y) == want for x, y in solid)
    white = [img.pixelColor(x, 360).name() for x in (355, 365)]     # 반지름 4.5 밖은 웨이퍼 바탕
    assert white == [wv._colors()["wafer"].name()] * 2


def test_hover_and_hit_do_not_redraw_or_scan_every_point(panel, styled_qapp, monkeypatch):
    """마우스가 지날 때 맵을 다시 그리지 않고, 고른 점은 하나씩 잰 것과 같다(점이 수만 개인 LOT 에서 끊겼다)."""
    from PyQt6.QtCore import QPointF
    from aoi_verification.app.ui.widgets import wafer_map_view as wv
    panel.show_map("맵", _map(X5))
    v, drawn = panel.view, []
    v.repaint()
    real = wv.paint_map
    monkeypatch.setattr(wv, "paint_map", lambda *a, **k: (drawn.append(1), real(*a, **k))[1])
    points, m = v.data().points, v._mapper()
    for p in points[::40]:
        q = m.to_px(p.x, p.y) + QPointF(1.5, -1.0)
        slow = None
        for o in points:
            at = m.to_px(o.x, o.y)
            d = (at.x() - q.x()) ** 2 + (at.y() - q.y()) ** 2
            if d <= (slow[0] if slow else wv.HIT_PX ** 2):
                slow = d, o
        assert v.point_at(q) is slow[1]
        v._set_hover(slow[1])
        v.repaint()
    assert not drawn
    v.set_dot_radius(6)                                             # 보기 값이 바뀌면 다시 그린다
    v.repaint()
    assert drawn == [1]


def test_turning_map_leaves_the_small_maps_out(panel):
    """노치를 돌릴 때 찍는 그림에 작은 맵이 같이 찍히면 그것도 도는 것처럼 비친다(재점검 2026-12-31)."""
    from aoi_verification.app.ui import theme
    panel.show_map("맵", _map(X5))
    b = panel.minis._columns[0][0]
    at = b.mapTo(panel.view, b.rect().center())
    pm = panel.view._map_only()
    r = pm.devicePixelRatio()
    assert pm.toImage().pixelColor(round(at.x() * r), round(at.y() * r)).name() == theme.PANEL.lower()


def test_reading_wafers_together_gives_the_same_map(tmp_path, flu):
    """폴더 여덟 곳을 함께 읽어도 점 · 순서 · 레시피 · 사진 종류가 하나씩 읽은 것과 같다."""
    from dataclasses import replace
    lot = tmp_path / "LOT"
    for i, src in enumerate((X5, flu, OLD, X5, flu)):
        shutil.copytree(src, lot / f"W{i}")
    for p in sorted((lot / "W4").glob("*.c.*"))[::2]:
        p.unlink()
    folders = sorted(lot.iterdir())
    photos = [p for f in folders for p in wmd._map_photos(f)]
    data = wm.build_map(wmd.map_coords(photos, whole_folder=True, folders=folders)[0])
    kinds = mf.facets([p.path for p in data.points], set(photos))
    want = tuple(replace(p, facet=kinds[p.path], has_photo=kinds[p.path].shot == mf.COLOR) for p in data.points)
    for _ in range(3):
        coords.clear_caches()
        si.clear_caches()
        got = _map(*folders)
        assert got.points == want and (got.frame, got.unplaced) == (data.frame, data.unplaced)


def test_stopping_does_not_read_the_remaining_wafers(tmp_path, monkeypatch):
    for i in range(30):
        shutil.copytree(OLD, tmp_path / f"W{i:02d}")
    read = []
    real = wmd._read_ahead
    monkeypatch.setattr(wmd, "_read_ahead", lambda f: (read.append(f), real(f))[1])

    def stop(*_a):
        raise wmd._BuildStopped
    with pytest.raises(wmd._BuildStopped):
        wmd.folder_map(sorted(tmp_path.iterdir()), stop)
    assert len(read) < 30


def test_many_points_keep_the_map_still_while_dragging(panel, monkeypatch):
    """점이 아주 많으면 끄는 동안은 네모와 수만 바뀌고, 손을 떼면 고른 것만 진해진다."""
    from PyQt6.QtCore import QPointF
    from aoi_verification.app.ui.widgets import wafer_map_view as wv
    monkeypatch.setattr(wv, "LIVE_PICK", 100)
    panel.show_map("맵", _map(X5))
    v = panel.view
    v.repaint()
    drawn, real = [], wv.paint_map
    monkeypatch.setattr(wv, "paint_map", lambda *a, **k: (drawn.append(k["picked"]), real(*a, **k))[1])
    m = v._mapper()
    v._box_from = m.to_plane(QPointF(500, 100))
    for i in range(4):
        got = v._pick_to(m, QPointF(700 + 20 * i, 400))
        v.repaint()
    assert got and not drawn
    v._box_from = None
    v.repaint()
    assert drawn == [v._picked]


def test_moving_a_crowded_map_slides_the_picture_then_draws_it(panel, monkeypatch):
    """점이 아주 많으면 옮기는 동안 그려 둔 그림을 밀고, 손을 떼면 그 자리에 제대로 그린다 — 두 자리가 같다."""
    from PyQt6.QtCore import QPoint, Qt
    from PyQt6.QtTest import QTest
    from aoi_verification.app.ui.widgets import wafer_map_view as wv
    monkeypatch.setattr(wv, "LIVE_PICK", 100)
    panel.show_map("맵", _map(X5))
    v, at = panel.view, panel.view.rect().center()
    v.repaint()
    drawn, real = [], wv.paint_map
    monkeypatch.setattr(wv, "paint_map", lambda *a, **k: (drawn.append(1), real(*a, **k))[1])
    QTest.mousePress(v, Qt.MouseButton.LeftButton, pos=at)
    for i in range(1, 6):
        QTest.mouseMove(v, at + QPoint(12 * i, 7 * i))
        v.repaint()
    slid = v.grab().toImage()
    assert not drawn
    QTest.mouseRelease(v, Qt.MouseButton.LeftButton, pos=at + QPoint(60, 35))
    v.repaint()
    assert drawn == [1]
    done = v.grab().toImage()
    r = done.devicePixelRatio()
    inside = [(x, y) for x in range(560, 860, 9) for y in range(200, 500, 9)]
    same = sum(slid.pixelColor(round(x * r), round(y * r)) == done.pixelColor(round(x * r), round(y * r)) for x, y in inside)
    assert same / len(inside) > .97                                 # 가장자리 반올림만 다르다
