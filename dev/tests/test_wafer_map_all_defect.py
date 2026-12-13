"""Wafer map 범례 'Grab defect / All defect' — Color 사진이 없는 Defect 도 위치만으로 점을 찍는다 (사용자 요청 2026-12-13).

멀티레시피에서 레시피 1 은 Color 사진이 나오고 레시피 2 는 max fault exceeded 로 Color 사진이 없거나 Surface.flt 만 남는 경우.
지키는 계약:

- 폴더 맵(``whole_folder``)은 Color 사진 폴더에서도 Surface.flt 에만 있는 Defect 를 점으로 올린다
  (예전엔 Scan 사진 폴더만 올렸다).
- 그 점은 ``MapPoint.has_photo`` 가 거짓이고, 정보파일 Defect 는 참이다.
- 범례 칩: Surface.flt 에만 있는 점이 있을 때만 보인다(Conder · KLA 는 그대로).
  Grab = 사진 있는 Defect 만(파랑), All = 전부(한 색).  처음엔 All.
- 사진 목록만 주는 경로(끌어놓기 · 결과 화면)는 바뀌지 않는다.
"""
from __future__ import annotations

import struct
from pathlib import Path

import pytest

pytest.importorskip("PyQt6.QtWidgets")

from aoi_verification.app.coords import wafer_map as wm        # noqa: E402
from aoi_verification.app.coords import scan_image as si       # noqa: E402
from aoi_verification.app.ui.widgets import wafer_map_dialog as wmd  # noqa: E402


def _flt(*xy) -> bytes:
    out = b""
    for x, y in xy:
        b = bytearray(152)
        struct.pack_into("<d", b, 24, x)
        struct.pack_into("<d", b, 32, y)
        struct.pack_into("<B", b, 61, 1)
        struct.pack_into("<B", b, 62, 2)
        out += bytes(b)
    return out


@pytest.fixture
def folder(tmp_path):
    """Color 사진 1장(정보파일에 있음) + Surface.flt 3개(하나는 그 사진과 같은 Defect)."""
    from aoi_verification.app import coords
    coords.clear_caches()
    si.clear_caches()
    f = tmp_path / "W"
    f.mkdir()
    (f / "a.c.1.jpeg").write_bytes(b"x")
    (f / "ColorImageGrabingInfo.ini").write_text(
        "[a.c.1.jpeg]\nX=1000\nY=2000\nFaultX=1000\nFaultY=2000\nCol=1\nRow=1\nRecipeNumber=1\nType=0\n")
    (f / "Surface.flt").write_bytes(_flt((1000, 2000), (5000, 6000), (8000, 9000)))
    yield f
    coords.clear_caches()
    si.clear_caches()


def test_color_folder_map_adds_flt_only_defects(folder):
    photos = [folder / "a.c.1.jpeg"]
    only, _ = wmd.map_coords(photos)                              # 사진 목록만 — 예전 그대로
    assert list(only) == photos
    whole, _ = wmd.map_coords(photos, whole_folder=True)
    keys = list(whole)
    assert keys[0] == photos[0]
    assert keys[1:] == [folder / wmd.FLT_KEY_FMT.format(n=2), folder / wmd.FLT_KEY_FMT.format(n=3)]


def test_has_photo_follows_the_key(folder):
    assert wm.FLT_KEY_PREFIX == "Surface.flt#" and wmd.FLT_KEY_FMT.startswith(wm.FLT_KEY_PREFIX)
    # build_map 은 점 키 이름으로 has_photo 를 정한다 — Surface.flt 키만 거짓
    assert wmd._flt_key(folder, 1).name.startswith(wm.FLT_KEY_PREFIX)
    assert not (folder / "a.c.1.jpeg").name.startswith(wm.FLT_KEY_PREFIX)


def _panel(qapp, pts):
    frame = wm.WaferFrame(diameter=300000.0, pitch_x=None, pitch_y=None, grid_x0=0.0, grid_y0=0.0,
                          center_source=wm.SOURCE_OBSERVED, kind="camtek")
    mp = tuple(wm.MapPoint(Path(n), float(i * 1000), 0.0, None, None, None, has_photo=hp)
               for i, (n, hp) in enumerate(pts))
    panel = wmd._MapPanel()                       # 앱처럼 show_map 이 먼저, 화면 표시는 나중이다
    panel.show_map("t", wm.MapData(frame=frame, points=mp, unplaced=()))
    return panel


def test_legend_chips_switch_between_grab_and_all(qapp):
    panel = _panel(qapp, [("a.jpeg", True), ("Surface.flt#2", False), ("Surface.flt#3", False)])
    assert panel._chips.isVisibleTo(panel)
    panel.set_chrome_visible(False)                                            # 맵 전체화면 — 칩도 감춘다
    assert not panel._chips.isVisibleTo(panel)
    panel.set_chrome_visible(True)
    assert panel._chips.isVisibleTo(panel)
    assert panel.chip_all.isChecked() and not panel.chip_grab.isChecked()      # 처음엔 All
    assert panel.chip_grab.text() == "Grab Defect 1개" and panel.chip_all.text() == "All Defect 3개"
    assert len(panel.view.data().points) == 3 and panel.view._all_mode
    panel.chip_grab.click()
    assert len(panel.view.data().points) == 1 and not panel.view._all_mode
    assert panel.chip_grab.isChecked() and not panel.chip_all.isChecked()
    panel.chip_all.click()
    assert len(panel.view.data().points) == 3 and panel.view._all_mode
    panel.deleteLater()


def test_no_chips_without_flt_only_points(qapp):
    """Conder · KLA · 결과 화면 — 사진 없는 점이 없으면 칩도 없고 점 색도 예전 그대로다."""
    panel = _panel(qapp, [("a.jpeg", True), ("b.jpeg", True)])
    assert not panel._chips.isVisibleTo(panel)
    assert not panel.view._all_mode and len(panel.view.data().points) == 2
    panel.deleteLater()
