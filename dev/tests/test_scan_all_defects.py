"""Scan 사진을 켜면 그 안 Defect 가 **전부** 나온다 — 정보파일 + Surface.flt (사용자 요청 2026-12-08).

예전엔 Scan 안 Defect 를 ``ColorImageGrabingInfo.ini``(Color 사진을 찍은 Defect)에서만 찾아, Color 사진이
없거나 일부만 찍힌 웨이퍼에서 Defect 정보 조회는 빈 화면, Overkill 확대는 고른 Defect 하나만,
Defect Map 은 '빈 폴더' 였다.  지키는 계약:

- :func:`scan_image.folder_spots` 한 곳이 폴더의 Defect 를 낸다 — 정보파일 Defect + 그것과 5 µm 안에 겹치지
  않는 Surface.flt Defect.  Height 사진은 Surface Defect 를 지우지 않는다.
- Surface.flt 에만 있는 Defect 도 정방향(:func:`resolve_xy`)과 역방향(:func:`defects_in`)이 같은 자리다.
- 그 Defect 의 col / row 는 사진 INI 경로와 **같은 번호**다(실물 폴더 340개 전부).
- 크게 보기: Scan 사진 자체를 열면 상자 전부(노랑), 고른 Defect 가 있으면 빨강 하나 + 나머지 노랑.
- Defect Map: Scan 사진만 든 폴더도 슬롯이고, 그 Defect 들을 찍는다.
"""
from __future__ import annotations

import shutil
import struct
from pathlib import Path

import pytest

pytest.importorskip("PIL")
from PIL import Image                                          # noqa: E402

from aoi_verification.app import i18n                          # noqa: E402
from aoi_verification.app.coords import camtek_ini, single_info  # noqa: E402
from aoi_verification.app.coords import scan_image as si       # noqa: E402

REAL = (Path(__file__).resolve().parents[1] / "좌표 확인" / "멀티레시피(Height)"
        / "GX57527979(T254 FLU-1122N AOI-16)")


@pytest.fixture(autouse=True)
def _fresh():
    from aoi_verification.app import coords
    coords.clear_caches()
    si.clear_caches()
    yield
    coords.clear_caches()
    si.clear_caches()


def _flt_record(x, y, *, area=10.0, zone=1, recipe=1) -> bytes:
    """152 바이트 배치(:data:`surface_flt._FIELDS`) 한 레코드."""
    b = bytearray(152)
    struct.pack_into("<d", b, 24, x)
    struct.pack_into("<d", b, 32, y)
    struct.pack_into("<d", b, 80, area)
    struct.pack_into("<d", b, 88, 2.0)
    struct.pack_into("<d", b, 104, 3.0)
    struct.pack_into("<d", b, 136, 0.0)
    struct.pack_into("<B", b, 61, zone)
    struct.pack_into("<B", b, 62, recipe)
    return bytes(b)


def _ini(*sections) -> str:
    """``(이름, X, Y, Type)`` 들 → ColorImageGrabingInfo.ini."""
    return "".join(f"[{n}]\nX={x}\nY={y}\nFaultX={x}\nFaultY={y}\nCol=1\nRow=1\nRecipeNumber=1\nType={t}\n"
                   for n, x, y, t in sections)


SCAN = "0.0.t.1.jpeg"
CENTER = (1000.0, 2000.0)


def _wafer(tmp_path, *, ini=(), flt=(), name="W", wh=(200, 100)):
    """Scan 한 장(중심 CENTER, 1 µm/px — X 900~1100, Y 1950~2050) + 정보파일 · Surface.flt."""
    f = tmp_path / name
    f.mkdir()
    Image.new("L", wh, 90).save(f / SCAN)
    (f / "Params_WaferInfo.ini").write_text("[General]\nRefPixelSizeX=1\nRefPixelSizeY=1\n")
    (f / si.SCAN_LIST_NAME).write_text(f"Version=1\n{SCAN},{CENTER[0]},{CENTER[1]}\n")
    if ini:
        (f / "ColorImageGrabingInfo.ini").write_text(_ini(*ini))
    if flt:
        (f / "Surface.flt").write_bytes(b"".join(_flt_record(*xy) for xy in flt))
    return f


# ---------------------------------------------------------------------------
# 폴더의 Defect — 정보파일 + Surface.flt
# ---------------------------------------------------------------------------
def test_flt_defects_join_ini_defects_without_doubles(tmp_path):
    """INI 와 3 µm 겹친 flt 는 INI 하나로, 겹치지 않는 flt 는 따로.  Height 사진은 Surface 를 지우지 않는다."""
    f = _wafer(tmp_path, ini=[("a.jpeg", 950, 2000, 0), ("h.jpeg", 1050, 2000, 2)],
               flt=[(953, 2000), (1050, 2001), (1020, 1990)])
    spots = si.folder_spots(f)
    assert [(s.path.name if s.path else None, s.flt) for s in spots] == [
        ("a.jpeg", None), (None, 2), ("h.jpeg", None), (None, 1)]


def test_scan_only_wafer_finds_every_flt_defect_in_the_scan(tmp_path):
    """정보파일이 없는 웨이퍼 — Scan 안 Surface.flt Defect 가 전부, 밖은 빠진다(예전: '정보파일 없음')."""
    f = _wafer(tmp_path, flt=[(950, 2000), (1090, 1960), (1200, 2000), (1000, 2040)])
    m = si.defects_in(f / SCAN)
    assert m.ok
    assert sorted(h.flt for h in m.hits) == [0, 1, 3]
    assert all(h.path is None for h in m.hits)
    assert [h.uv for h in m.hits] == [(190.0, 10.0), (50.0, 50.0), (100.0, 90.0)]   # 위→아래


def test_no_ini_no_flt_says_so(tmp_path):
    m = si.defects_in(_wafer(tmp_path) / SCAN)
    assert m.status == si.NO_COORDINATES
    assert "Surface.flt" in i18n.KO.SCAN_DEFECT_FAIL[si.NO_COORDINATES]


def test_flt_defect_round_trips_with_forward_lookup(tmp_path):
    """Overkill 이 Surface.flt 좌표로 찾은 Scan · 상자(:func:`resolve_xy`) = 그 Scan 에서 거꾸로 찾은 상자."""
    f = _wafer(tmp_path, flt=[(950.4, 2010.7), (1063.2, 1981.9)])
    for hit in si.defects_in(f / SCAN).hits:
        m = si.resolve_xy(f, hit.xy)
        assert m.ok and m.best.path == f / SCAN and m.best.box == hit.box


def test_view_of_boxes_every_defect_on_a_scan_only_wafer(tmp_path):
    """Overkill · Zone 크게 보기 — 고른 Defect 하나가 아니라 Scan 안 전부(사용자 지적 '하나만 나오는 느낌')."""
    f = _wafer(tmp_path, flt=[(950, 2000), (1050, 2000), (1000, 1980)])
    v = si.view_of(si.resolve_xy(f, (950, 2000)))
    assert v is not None and len(v.others) == 3 and v.box in v.others


def test_scan_marks_boxes_all_without_a_pick_and_one_with(tmp_path):
    f = _wafer(tmp_path, ini=[("a.jpeg", 950, 2000, 0)], flt=[(1050, 2000)])
    v = si.scan_marks(f / SCAN)
    assert v is not None and v.box is None and len(v.others) == 2
    hits = si.defects_in(f / SCAN).hits
    assert si.scan_marks(f / SCAN, pick=1).box == hits[1].box
    assert si.scan_marks(tmp_path / "nope.t.1.jpeg") is None


def test_spots_cache_is_cleared_with_coords_caches(tmp_path):
    """폴더 캐시는 다른 좌표 캐시와 함께 비워진다(:func:`coords.clear_caches` — 새 검증 · Overkill 불러오기)."""
    from aoi_verification.app import coords
    f = _wafer(tmp_path, flt=[(950, 2000)])
    assert len(si.folder_spots(f)) == 1
    (f / "Surface.flt").write_bytes(_flt_record(950, 2000) + _flt_record(1050, 2000))
    coords.clear_caches()
    assert len(si.folder_spots(f)) == 2


# ---------------------------------------------------------------------------
# 정보 — Color 사진이 없는 Defect
# ---------------------------------------------------------------------------
def _rows(groups):
    return {r.label: r.value for g in groups for r in g.rows}


def test_flt_defect_info_has_position_and_size_without_inventing_numbers(tmp_path):
    """격자를 모르는 폴더 — 절대 X / Y · 측정값은 있고 col / row 는 지어내지 않는다."""
    f = _wafer(tmp_path, flt=[(950, 2000)])
    rows = _rows(single_info.describe_flt_in_scan(f / SCAN, 0))
    assert rows[i18n.KO.IMAGE_INFO_ROW_SCAN] == SCAN
    assert rows[i18n.KO.IMAGE_INFO_ROW_FLT_DEFECT] == i18n.KO.IMAGE_INFO_FLT_DEFECT_FMT.format(n=1)
    assert rows[i18n.KO.IMAGE_INFO_ROW_ABS_XY] == "950 / 2000 µm"
    assert i18n.KO.DEFECT_AREA_LABEL in rows
    assert i18n.KO.DEFECT_COLROW_LABEL not in rows
    assert single_info.has_measurements(single_info.describe_flt_in_scan(f / SCAN, 0))
    assert len(single_info.describe_flt_in_scan(f / SCAN, 7)) == 1        # 없는 번호 — 파일 덩이만


@pytest.mark.skipif(not REAL.is_dir(), reason="실물 폴더 없음")
def test_real_folder_flt_numbers_equal_photo_numbers():
    """실물(T254 FLU-1122N AOI-16, 번호표 있는 폴더) — Surface.flt 340개 모두, 같은 Defect 의 Color 사진과
    col / row 가 **정확히** 같고 die 안 x / y 는 두 파일 좌표 차(≤ 5 µm) 안이다."""
    from aoi_verification.app.coords import surface_flt
    from aoi_verification.app.coords.geometry import GEOMETRY_MATCH_TOL
    photos = camtek_ini.load_folder(REAL)
    abs_xy = camtek_ini.load_abs_folder(REAL)
    recs = surface_flt.load_folder(REAL)
    assert len(recs) == 340
    checked = 0
    for r in recs:
        stem = min(abs_xy, key=lambda s: (abs_xy[s][0] - r.actual_x) ** 2 + (abs_xy[s][1] - r.actual_y) ** 2)
        ax, ay = abs_xy[stem]
        if max(abs(ax - r.actual_x), abs(ay - r.actual_y)) > GEOMETRY_MATCH_TOL:
            continue
        c = camtek_ini.coord_at(REAL, r.actual_x, r.actual_y)
        p = photos[stem]
        assert (c.col, c.row, c.screen_col, c.screen_row) == (p.col, p.row, p.screen_col, p.screen_row), stem
        assert abs(c.x - p.x) <= GEOMETRY_MATCH_TOL + 1 and abs(c.y - p.y) <= GEOMETRY_MATCH_TOL + 1
        assert c.source == p.source == "camtek_ini" and c.number_warn == p.number_warn
        checked += 1
    assert checked == 340


@pytest.mark.skipif(not REAL.is_dir(), reason="실물 폴더 없음")
def test_real_folder_flt_info_matches_photo_info():
    """같은 Defect — Color 사진 정보(describe)와 Surface.flt 정보(describe_flt_in_scan)의 col / row · 측정값이 같다."""
    from aoi_verification.app.coords import surface_flt
    recs = surface_flt.load_folder(REAL)
    abs_xy = camtek_ini.load_abs_folder(REAL)
    names = camtek_ini.load_name_folder(REAL)
    for i in (0, 57, 339):
        r = recs[i]
        stem = min(abs_xy, key=lambda s: (abs_xy[s][0] - r.actual_x) ** 2 + (abs_xy[s][1] - r.actual_y) ** 2)
        photo = _rows(single_info.describe(REAL / names.get(stem, stem)))
        flt = _rows(single_info.describe_flt_in_scan(REAL / "x.y.t.1.jpeg", i))
        for label in (i18n.KO.DEFECT_COLROW_LABEL, i18n.KO.DEFECT_AREA_LABEL, i18n.KO.DEFECT_WIDTH_LABEL,
                      i18n.KO.DEFECT_LENGTH_LABEL, i18n.KO.DEFECT_RECIPE_ZONE_LABEL):
            assert flt[label] == photo[label], (i, label)


# ---------------------------------------------------------------------------
# Defect Map — Scan 사진만 든 폴더
# ---------------------------------------------------------------------------
def test_scan_only_folder_is_a_slot_and_maps_its_defects(tmp_path):
    pytest.importorskip("PyQt6.QtWidgets")
    from aoi_verification.app.coords import wafer_map as wm
    from aoi_verification.app.ui.widgets import wafer_map_dialog as wmd
    f = _wafer(tmp_path, ini=[("a.jpeg", 950, 2000, 0)], flt=[(1050, 2000), (1500, 2000)])
    assert wmd.classify_folder(f) == ("slot", {})
    assert wmd._map_photos(f) == [f / SCAN]
    coords, owner = wmd.map_coords([f / SCAN])
    flt_key = f / wmd.FLT_KEY_FMT.format(n=1)                    # 정보 화면 'Surface.flt 1번' 과 같은 번호
    assert list(coords) == [f / "a.jpeg", flt_key]               # 놓은 Scan 밖 Defect(1500) 는 없다
    assert owner[flt_key] == (f / SCAN, 0) and owner[f / "a.jpeg"] == (f / SCAN, f / "a.jpeg")
    assert coords[flt_key] == camtek_ini.coord_at(f, 1050.0, 2000.0)
    assert wmd.expand_scans([f / SCAN]) == list(coords)
    # 폴더 맵은 폴더의 Defect 전부 — 저장된 Scan 밖 Defect 도(열 Scan 은 없다)
    whole, owner = wmd.map_coords([f / SCAN], whole_folder=True)
    far = f / wmd.FLT_KEY_FMT.format(n=2)
    assert list(whole) == [f / "a.jpeg", flt_key, far] and far not in owner
    wm.build_map(whole)                                           # 터지지 않는다(중심을 모르면 놓지 못함으로 센다)


def test_whole_folder_map_drops_a_scan_with_no_defect_inside(tmp_path):
    """폴더 맵에서 Defect 없는 Scan 은 점 키가 아니다 — '좌표 없음' 으로 세지 않는다(PR 리뷰 지적)."""
    pytest.importorskip("PyQt6.QtWidgets")
    from aoi_verification.app.ui.widgets import wafer_map_dialog as wmd
    f = _wafer(tmp_path, flt=[(1500, 2000)])                     # Scan(X 900~1100) 밖 Defect 만
    assert si.defects_in(f / SCAN).ok and not si.defects_in(f / SCAN).hits
    whole, _ = wmd.map_coords([f / SCAN], whole_folder=True)
    assert list(whole) == [f / wmd.FLT_KEY_FMT.format(n=1)]
    assert wmd.expand_scans([f / SCAN]) == [f / SCAN]            # 폴더 맵이 아니면 그대로 둔다(사라지지 않게)


def test_abs_fallback_point_shows_no_number(tmp_path):
    """격자를 모르는 폴더의 Surface.flt 점 — 절대좌표로 놓고 col / row(0, 0)를 번호로 보이지 않는다."""
    from aoi_verification.app.coords import wafer_map as wm
    from aoi_verification.app.coords.models import NUMBER_WARN_NO_GRID
    f = _wafer(tmp_path, flt=[(950, 2000)])
    c = camtek_ini.coord_at(f, 950.4, 2000.7)
    assert c.source == "camtek_abs" and (c.x, c.y) == (950.0, 2000.0) and c.number_warn == NUMBER_WARN_NO_GRID
    (f / "WaferInfo.ini").write_text("")                          # 중심 없음 — 그래도 터지지 않는다
    data = wm.build_map({f / "Surface.flt#1": c})
    assert all(p.col is None and p.row is None for p in data.points)


def test_map_point_without_color_file_opens_its_scan_on_that_defect(qapp, tmp_path, monkeypatch):
    pytest.importorskip("PyQt6.QtWidgets")
    from aoi_verification.app.ui.widgets import image_info_dialog as iid
    from aoi_verification.app.ui.widgets import sheet_host
    from aoi_verification.app.ui.widgets import wafer_map_dialog as wmd
    f = _wafer(tmp_path, flt=[(950, 2000)])
    opened = []

    class _Fake:
        def __init__(self, _parent, *, image_path="", focus=None):
            opened.append((image_path, focus))
    monkeypatch.setattr(iid, "ImageInfoDialog", _Fake)
    monkeypatch.setattr(sheet_host, "run", lambda *_a, **_k: None)
    dlg = wmd.WaferMapDialog()
    try:
        key = f / wmd.FLT_KEY_FMT.format(n=1)
        dlg._scan_owner = {key: (f / SCAN, 0)}
        dlg._on_point(key)
        real = f / SCAN
        dlg._on_point(real)                                        # 파일이 있는 점은 그 사진
        assert opened == [(str(f / SCAN), 0), (str(real), None)]
    finally:
        dlg.deleteLater()


def test_scan_only_lot_lists_its_slots(tmp_path):
    pytest.importorskip("PyQt6.QtWidgets")
    from aoi_verification.app.ui.widgets import wafer_map_dialog as wmd
    lot = tmp_path / "LOT"
    lot.mkdir()
    for n in ("W01", "W02"):
        _wafer(lot, flt=[(950, 2000)], name=n)
    kind, slots = wmd.classify_folder(lot)
    assert kind == "lot" and sorted(slots) == ["W01", "W02"]


def test_scan_without_list_file_or_records_is_not_a_map_folder(tmp_path):
    """목록도 기록도 없는 Scan 뿐이면 그릴 것이 없다.  기록(Surface.flt)이 있으면 맵을 연다(현택님 2026-12-31)."""
    pytest.importorskip("PyQt6.QtWidgets")
    from aoi_verification.app.ui.widgets import wafer_map_dialog as wmd
    f = _wafer(tmp_path, flt=[(950, 2000)])
    (f / si.SCAN_LIST_NAME).unlink()
    assert wmd.classify_folder(f) == ("slot", {})
    for name in ("Surface.flt", "ColorImageGrabingInfo.ini"):
        (f / name).unlink(missing_ok=True)
    assert wmd.classify_folder(f) == ("empty", {})


@pytest.mark.skipif(not REAL.is_dir(), reason="실물 폴더 없음")
def test_real_flt_point_lands_where_its_photo_point_does():
    """실물 — Surface.flt 키로 찍은 점 = 같은 Defect 의 Color 사진 점(위치 · 번호)."""
    pytest.importorskip("PyQt6.QtWidgets")
    from aoi_verification.app.coords import resolve_batch, surface_flt
    from aoi_verification.app.coords import wafer_map as wm
    names = camtek_ini.load_name_folder(REAL)
    abs_xy = camtek_ini.load_abs_folder(REAL)
    r = surface_flt.load_folder(REAL)[12]
    stem = min(abs_xy, key=lambda s: (abs_xy[s][0] - r.actual_x) ** 2 + (abs_xy[s][1] - r.actual_y) ** 2)
    photo = REAL / names.get(stem, stem)
    a = wm.build_map(resolve_batch([photo])).points[0]
    b = wm.build_map({REAL / "Surface.flt#12": camtek_ini.coord_at(REAL, r.actual_x, r.actual_y)}).points[0]
    assert (a.col, a.row) == (b.col, b.row)
    assert abs(a.x - b.x) <= 6 and abs(a.y - b.y) <= 6


# ---------------------------------------------------------------------------
# 화면
# ---------------------------------------------------------------------------
def test_focus_index_picks_the_clicked_defect():
    pytest.importorskip("PyQt6.QtWidgets")
    from aoi_verification.app.ui.widgets.image_info_dialog import focus_index
    hits = [si.ScanHit(Path("a.jpeg"), (0, 0), 1, (0, 0), (0, 0, 1, 1)),
            si.ScanHit(None, (0, 0), 1, (0, 0), (0, 0, 1, 1), flt=4)]
    assert focus_index(hits, None) == 0
    assert focus_index(hits, 4) == 1
    assert focus_index(hits, Path("a.jpeg")) == 0
    assert focus_index(hits, 9) == 0


def test_viewer_draws_marks_without_a_picked_box(styled_qapp, tmp_path):
    """Scan 사진 자체를 연 뷰어 — 고른 Defect 없이도 상자 · [박스 끄기] · B 키가 된다."""
    from PyQt6.QtGui import QImage
    from aoi_verification.app.ui.widgets.zoom_window import FullscreenViewer, ScanShown
    f = _wafer(tmp_path, flt=[(950, 2000)])
    v = FullscreenViewer(f / SCAN)
    try:
        assert not v._btn_box.isVisibleTo(v)
        img = QImage(200, 100, QImage.Format.Format_RGB32)
        img.fill(0)
        v.set_marks(ScanShown(img, None, ((40, 40, 20, 20), (100, 10, 20, 20)), str(f / SCAN)))
        assert v._overlay is None and len(v._others) == 2 and v._orig is img
        assert v._btn_box.isVisibleTo(v)
        v._toggle_box()
        assert v._show_box is False
        v.set_marks(None)                       # 못 읽음 — 그대로
        assert len(v._others) == 2
        small = QImage(50, 25, QImage.Format.Format_RGB32)
        v._on_original_loaded(small)            # 늦게 온 원본(줄인 그림)이 상자 밑 그림을 바꾸지 않는다
        assert v._orig is img and v._pix.width() == 200
    finally:
        v.deleteLater()


# ---------------------------------------------------------------------------
# 정보파일(ColorImageGrabingInfo.ini)이 없는 폴더 — Surface.flt Defect 의 col / row
# ---------------------------------------------------------------------------
NO_INI = Path(__file__).resolve().parents[1] / "좌표 확인" / "정보파일 없음(Defects.csv)"


def _csv_rows(folder):
    import csv
    with open(folder / "Defects.csv", encoding="utf-8-sig") as fh:
        return [r for r in csv.DictReader(fh) if not r["Type"].startswith("Die Status")]


@pytest.mark.parametrize("name, n", [("GX57526745", 660), ("35174144EWF6", 1974)])
def test_no_ini_flt_numbers_equal_equipment_defects_csv(name, n):
    """실물 골든 — 정보파일이 없는 두 폴더의 Surface.flt Defect 번호가 장비 Export(Defects.csv)와 전부 같다.

    T254 GX57526745(번호 기준 DieLut.dat) · TB500 PI4 35174144EWF6(Scan 사진만 든 폴더, 번호 기준 계산 → ⚠ 유지)."""
    from aoi_verification.app.coords import surface_flt
    from aoi_verification.app.coords import wafer_geometry as wg
    from aoi_verification.app.coords.models import NUMBER_WARN_NO_TABLE, NUMBER_WARN_PITCH_UNCHECKED
    f = NO_INI / name
    assert wg.camtek_geometry(f) is None and wg.unchecked_geometry(f) is not None
    got = set()
    for r in surface_flt.load_folder(f):
        c = camtek_ini.coord_at(f, r.actual_x, r.actual_y)
        assert c.source == "camtek_ini"
        assert c.number_warn in (NUMBER_WARN_PITCH_UNCHECKED, NUMBER_WARN_NO_TABLE)
        got.add((c.screen_col, c.screen_row, int(c.x), int(c.y)))
    rows = _csv_rows(f)
    assert len(rows) == n
    miss = [r["#"] for r in rows
            if not any((int(r["Col"]), int(r["Row"]), int(r["X"]) + dx, int(r["Y"]) + dy) in got
                       for dx in (-1, 0, 1) for dy in (-1, 0, 1))]
    assert miss == []


def test_no_ini_trusted_origin_gets_the_unchecked_warning():
    """번호 기준은 장비 기록(DieLut)이어도 pitch 를 검산하지 않았으니 ⚠ — 정보 화면 · 맵 모두 노란 경고."""
    from aoi_verification.app.coords import wafer_map as wm
    from aoi_verification.app.coords.models import NUMBER_WARN_PITCH_UNCHECKED
    f = NO_INI / "GX57526745"
    c = camtek_ini.coord_at(f, 165000.0, 100000.0)
    assert c.number_warn == NUMBER_WARN_PITCH_UNCHECKED
    data = wm.build_map({f / "Surface.flt#1": c})
    codes = dict(wm.map_warnings(data))
    assert codes.get(wm.WARN_PITCH_UNCHECKED) == 1 and wm.WARN_NUMBER_GUESS not in codes
    assert not wm.is_high_risk(data)


def _no_ini_wafer(tmp_path, *, params=(1000.0, 500.0), product=(1000.0, 500.0), extra="", ini=None):
    tmp_path.mkdir(parents=True, exist_ok=True)
    f = _wafer(tmp_path, flt=[(1050, 2000)])
    (f / "Params_WaferInfo.ini").write_text(
        "[General]\nRefPixelSizeX=1\nRefPixelSizeY=1\n"
        + ("" if params is None else f"[Geometric]\nDieStep_X={params[0]}\nDieStep_Y={params[1]}\n"))
    (f / "ProductInfo.ini").write_text(
        "[Geometric]\n" + ("" if product is None else f"XDieIndex={product[0]}\nYDieIndex={product[1]}\n") + extra)
    if ini is not None:
        (f / "ColorImageGrabingInfo.ini").write_text(ini)
    return f


def test_no_ini_numbers_need_a_safe_folder(tmp_path):
    """검산 없는 pitch 는 안전할 때만 — 하나라도 어긋나면 절대좌표(번호 없음)."""
    from aoi_verification.app.coords import wafer_geometry as wg
    ok = _no_ini_wafer(tmp_path / "ok")
    assert wg.unchecked_geometry(ok) is not None
    assert wg.unchecked_geometry(_no_ini_wafer(tmp_path / "one", params=None)) is not None   # 한 파일만 있어도 된다
    bad = {
        "block": _no_ini_wafer(tmp_path / "b", extra="ColsInBlock=19\nRowsInBlock=13\n"),   # 칸 간격 — 표가 없어도
        "disagree": _no_ini_wafer(tmp_path / "d", product=(1250.0, 500.0)),               # 두 파일이 다르다
        "none": _no_ini_wafer(tmp_path / "n", params=None, product=None),
        "empty_ini": _no_ini_wafer(tmp_path / "e", ini=""),                               # 정보파일이 있다(항목 0)
        "broken_ini": _no_ini_wafer(tmp_path / "c", ini="[a.jpeg]\nX=abc\n"),
    }
    no_pi = _no_ini_wafer(tmp_path / "p")
    (no_pi / "ProductInfo.ini").unlink()                                                 # 블록형인지 모른다
    bad["no_product_info"] = no_pi
    for why, f in bad.items():
        assert wg.unchecked_geometry(f) is None, why
        assert camtek_ini.coord_at(f, 1050.0, 2000.0).source == "camtek_abs", why


def test_no_ini_pitch_is_not_borrowed_from_the_parent(tmp_path):
    """부모 폴더의 Params_WaferInfo.ini 는 번호에 쓰지 않는다(맵 격자만 쓴다)."""
    from aoi_verification.app.coords import wafer_geometry as wg
    f = _no_ini_wafer(tmp_path / "lot", params=None, product=None)
    (f.parent / "Params_WaferInfo.ini").write_text("[Geometric]\nDieStep_X=1000\nDieStep_Y=500\n")
    assert wg.peek_die_pitch(f) is not None and wg.unchecked_geometry(f) is None


def test_no_ini_flt_info_shows_numbers_with_the_warning():
    """Defect 정보 조회(Surface.flt 번째) — 정보파일 없는 폴더도 col / row 와 ⚠ 를 보인다(맵과 같은 coord_at)."""
    from aoi_verification.app.coords import surface_flt
    f = NO_INI / "GX57526745"
    rec = surface_flt.load_folder(f)[0]
    c = camtek_ini.coord_at(f, rec.actual_x, rec.actual_y)
    groups = single_info.describe_flt_in_scan(f / "x.t.1.jpeg", 0)
    rows = {r.label: r.value for g in groups for r in g.rows}
    assert rows[i18n.KO.DEFECT_COLROW_LABEL] == i18n.KO.DEFECT_COLROW_VALUE_FMT.format(col=c.screen_col, row=c.screen_row)
    assert rows[i18n.KO.DEFECT_NUMBER_WARN_LABEL] == i18n.KO.DEFECT_NUMBER_WARN_PITCH_UNCHECKED


def _pump():
    from PyQt6.QtWidgets import QApplication
    for _ in range(5):
        QApplication.processEvents()


def test_no_ini_number_warning_pops_up_once_per_photo(styled_qapp, monkeypatch):
    """Defect 정보 조회 — '정보파일 없이 정한 col / row' ⚠ 가 보이면 팝업도(사용자 요청 2026-12-08), 사진마다 한 번."""
    from aoi_verification.app.ui.widgets import image_info_dialog as iid
    calls = []
    monkeypatch.setattr(iid.sheets, "warn", lambda _parent, title, text, *a, **k: calls.append((title, text)))
    d = iid.ImageInfoDialog(None)
    f = NO_INI / "GX57526745"
    d._path = f / "a.t.1.jpeg"
    d._groups = single_info.describe_flt_in_scan(d._path, 0)
    d._render()
    d._groups = single_info.describe_flt_in_scan(d._path, 1)      # 같은 Scan 안 ◀ ▶ — 다시 뜨지 않는다
    d._render()
    _pump()
    assert calls == [(i18n.KO.DEFECT_NUMBER_WARN_LABEL, i18n.KO.DEFECT_NUMBER_WARN_PITCH_UNCHECKED)]
    d._path = f / "b.t.1.jpeg"                                     # 다른 사진 — 한 번 더
    d._render()
    _pump()
    assert len(calls) == 2
    d._path = REAL / SCAN if (REAL / SCAN).exists() else f / "c.t.1.jpeg"
    d._groups = []                                                 # ⚠ 없음 — 뜨지 않는다
    d._render()
    _pump()
    assert len(calls) == 2
    d.deleteLater()


def test_no_ini_number_warning_pops_up_once_on_the_map(styled_qapp, monkeypatch):
    """Defect Map — 정보파일 없이 정한 번호의 점이 있으면 노란 띠 + 팝업(창마다 한 번)."""
    from aoi_verification.app.coords import surface_flt
    from aoi_verification.app.coords import wafer_map as wm
    from aoi_verification.app.ui.widgets import wafer_map_dialog as wmd
    calls = []
    monkeypatch.setattr(wmd.sheets, "warn", lambda _parent, title, text, *a, **k: calls.append((title, text)))
    f = NO_INI / "GX57526745"
    recs = surface_flt.load_folder(f)[:3]
    data = wm.build_map({f / wmd.FLT_KEY_FMT.format(n=i + 1): camtek_ini.coord_at(f, r.actual_x, r.actual_y)
                         for i, r in enumerate(recs)})
    assert data.pitch_unchecked_points == 3
    dlg = wmd.WaferMapDialog()
    dlg._show_maps(("", data), None)
    dlg._show_maps(("", data), None)
    _pump()
    assert calls == [(i18n.KO.DEFECT_NUMBER_WARN_LABEL, i18n.KO.WAFER_MAP_WARN_PITCH_UNCHECKED_FMT.format(n=3))]
    dlg.deleteLater()
