"""Defect Map 의 사진 종류 칩 — Color 사진이 없는 Defect 도 위치만으로 점을 찍는다 (사용자 요청 2026-12-13,
칩은 'Grab / All' 에서 '컬러 사진 · 흑백 사진만 · 사진 없음' 으로 — 현택님 고르심 2026-12-31 'C안').

멀티레시피에서 레시피 1 은 Color 사진이 나오고 레시피 2 는 max fault exceeded 로 Color 사진이 없거나 Surface.flt 만 남는 경우.
지키는 계약:

- 폴더 맵(``whole_folder``)은 Color 사진 폴더에서도 Surface.flt 에만 있는 Defect 를 점으로 올린다
  (예전엔 Scan 사진 폴더만 올렸다).
- 그 점은 ``MapPoint.has_photo`` 가 거짓이고, 정보파일 Defect 는 참이다.
- 칩: 컬러 사진이 없는 점이 있을 때만, 있는 종류만 보인다(Conder · KLA 는 그대로).  처음엔 전부,
  누르면 그 종류만, 다시 누르면 전부.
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


def test_chips_pick_one_kind_and_release(qapp):
    panel = _panel(qapp, [("a.jpeg", True), ("Surface.flt#2", False), ("Surface.flt#3", False)])
    color, gray, none = (panel.shot_chips[k] for k in ("color", "gray", "none"))
    assert panel._chips.isVisibleTo(panel)
    panel.set_chrome_visible(False)                                            # 맵 전체화면 — 칩도 감춘다
    assert not panel._chips.isVisibleTo(panel)
    panel.set_chrome_visible(True)
    assert panel._chips.isVisibleTo(panel)
    assert (color.text(), none.text()) == ("컬러 사진  1", "사진 없음  2") and gray.isHidden()     # 없는 종류는 안 나온다
    assert not color.isChecked() and not none.isChecked()                      # 처음엔 전부
    assert len(panel.view.data().points) == 3 and panel.view._shots
    none.click()
    assert len(panel.view.data().points) == 2 and none.isChecked() and panel.count.text() == "Defect 2개"
    assert panel.copy_btn.isVisibleTo(panel)
    color.click()
    assert len(panel.view.data().points) == 1 and not none.isChecked() and not panel.copy_btn.isVisibleTo(panel)
    color.click()                                                              # 다시 누르면 전부
    assert len(panel.view.data().points) == 3 and not color.isChecked()
    panel.deleteLater()


def test_no_chips_when_every_defect_has_a_photo(qapp):
    """Conder · KLA · 결과 화면 — 사진 없는 점이 없으면 칩도 없고 점 색도 예전 그대로다."""
    panel = _panel(qapp, [("a.jpeg", True), ("b.jpeg", True)])
    assert not panel._chips.isVisibleTo(panel) and not panel.minis.isVisibleTo(panel)
    assert not panel.view._shots and len(panel.view.data().points) == 2
    panel.deleteLater()


def test_choice_survives_redraw(qapp):
    """기능 UI 검토 C5 — 슬롯 · 폴더를 바꿔 다시 그려도 고른 종류가 이어지고, 그 종류가 없으면 전부로 풀린다."""
    pts = [("a.jpeg", True), ("Surface.flt#2", False), ("Surface.flt#3", False)]
    panel = _panel(qapp, pts)
    frame = panel._full.frame
    panel.shot_chips["color"].click()

    def again(keep):
        panel.show_map("t2", wm.MapData(frame=frame, unplaced=(), points=tuple(
            wm.MapPoint(Path(n), float(i * 1000), 0.0, None, None, None, has_photo=hp) for i, (n, hp) in enumerate(keep))))
    again(pts)
    assert panel.shot_chips["color"].isChecked() and len(panel.view.data().points) == 1
    again(pts[1:])
    assert not panel.shot_chips["color"].isChecked() and len(panel.view.data().points) == 2
    panel.deleteLater()


def test_map_build_overlay_can_stop(qapp, tmp_path, monkeypatch):
    """기능 UI 검토 C6 — 맵 그리는 덮개에 [중지] 가 있고, 누르면 결과를 버리고 빈 화면으로 돌아간다."""
    from aoi_verification.app import i18n
    monkeypatch.setattr(wmd._MapBuild, "start", lambda self: None)
    monkeypatch.setattr(wmd._MapBuild, "isRunning", lambda self: True)
    dlg = wmd.WaferMapDialog()
    try:
        got = []
        dlg._start_build(lambda report: None, lambda *a: got.append(a), i18n.KO.WAFER_MAP_LOADING_SCAN)
        assert not dlg._loading._cancel_btn.isHidden()
        token = dlg._token
        dlg._loading.cancel_requested.emit()
        assert dlg._token == token + 1
        assert dlg.empty.text() == i18n.KO.WAFER_MAP_BUILD_STOPPED
        dlg._build_thread.signals.done.emit(token, None, None, None)     # 늦게 온 결과 — 버린다
        assert got == []
    finally:
        dlg._build_thread = None
        dlg.deleteLater()


def test_map_build_stop_ends_the_computation(qapp):
    """C6 보강(PR #260 자동 리뷰) — [중지] 가 화면만 멈추지 않고 뒤의 좌표 계산도 끝낸다.

    진행 보고(``resolve_batch`` 가 50장마다 부름)가 곧 확인 지점이다: 멈춘 뒤 보고를 한 번
    더 하면 계산이 그 자리에서 끝나고, 결과 · 썸네일 단계로 가지 않는다."""
    import threading
    from PyQt6.QtCore import Qt
    reached, steps, done = threading.Event(), [], []

    def job(report):
        for i in range(10_000):
            report("좌표", i, 10_000)
            steps.append(i)
            reached.set()
            threading.Event().wait(0.002)
        return wmd.MapData(None, (), ()), None, None

    th = wmd._MapBuild(1, job)
    th.signals.done.connect(lambda *a: done.append(a), Qt.ConnectionType.DirectConnection)
    th.start()
    assert reached.wait(5)
    th.requestInterruption()
    assert th.wait(5000)
    assert done == []                   # 결과를 보내지 않는다
    assert len(steps) < 10_000          # 끝까지 돌지 않았다
