"""Wafer map 로딩 — Scan 사진을 열지 않고 점부터 찍고, 점을 누를 때 가까운 Scan 몇 장만 연다 (사용자 실측 2026-12-13).

Scan 만 든 폴더(타일 3,680장)에서 지도를 그리기 전에 타일 머리를 전부 열면 NAS(Y:)에서 98초 걸렸다.
지키는 계약:

- 폴더 맵(``whole_folder``)에 폴더 Defect(Surface.flt · 정보파일)가 있으면 Scan 마다 머리를 열지 않는다.
- Defect 가 없는 폴더는 예전처럼 Scan 안 Defect 를 찾는다(점이 사라지지 않게).
- 점을 누르면 :func:`scan_image.find_scan_near` 가 **중심이 가까운 k 장만** 열어 그 Defect 를 담은 Scan 을 고른다.
- 맵은 썸네일 선로딩보다 **먼저** 보인다.
"""
from __future__ import annotations

import struct
import time
from pathlib import Path

import pytest

pytest.importorskip("PyQt6.QtWidgets")
pytest.importorskip("PIL")
from PIL import Image                                          # noqa: E402

from aoi_verification.app.coords import scan_image as si       # noqa: E402
from aoi_verification.app.ui.widgets import wafer_map_dialog as wmd  # noqa: E402

N_TILES = 40
STEP = 1000.0           # 타일 중심 간격(µm) — 타일은 1 µm/px 로 가로 800 × 세로 800


def _flt(*xy) -> bytes:
    out = b""
    for x, y in xy:
        b = bytearray(152)
        struct.pack_into("<d", b, 24, x)
        struct.pack_into("<d", b, 32, y)
        struct.pack_into("<B", b, 61, 1)
        out += bytes(b)
    return out


@pytest.fixture
def scan_folder(tmp_path):
    """가로로 늘어선 Scan 타일 40장(+ Defect 가 있는 폴더)."""
    from aoi_verification.app import coords
    coords.clear_caches()
    si.clear_caches()
    f = tmp_path / "W"
    f.mkdir()
    (f / "Params_WaferInfo.ini").write_text("[General]\nRefPixelSizeX=1\nRefPixelSizeY=1\n")
    rows = ["Version=1"]
    for i in range(N_TILES):
        name = f"{i}.0.t.jpeg"
        Image.new("L", (800, 800), 90).save(f / name)
        rows.append(f"{name},{i * STEP},2000")
    (f / si.SCAN_LIST_NAME).write_text("\n".join(rows) + "\n")
    # Defect: 타일 7(중심 7000) 안, 타일 30(중심 30000) 안
    (f / "Surface.flt").write_bytes(_flt((7100, 2050), (30000, 1900)))
    yield f
    coords.clear_caches()
    si.clear_caches()


def test_whole_folder_does_not_open_scans_when_the_folder_has_defects(scan_folder, monkeypatch):
    def boom(*_a, **_k):
        raise AssertionError("Scan 안 Defect 찾기를 불렀다")
    monkeypatch.setattr(si, "defects_in", boom)
    monkeypatch.setattr(si, "_image_size", boom)
    paths = wmd._map_photos(scan_folder)
    assert len(paths) == N_TILES
    coords, owner = wmd.map_coords(paths, whole_folder=True)
    assert list(coords) == [scan_folder / wmd.FLT_KEY_FMT.format(n=1), scan_folder / wmd.FLT_KEY_FMT.format(n=2)]
    assert owner == {}


def test_whole_folder_without_defects_still_uses_the_scans(tmp_path):
    """Defect 를 읽을 파일이 없으면 예전 길 — 점이 통째로 사라지지 않는다('좌표 없음' 으로 센다)."""
    f = tmp_path / "E"
    f.mkdir()
    Image.new("L", (50, 50), 90).save(f / "0.0.t.jpeg")
    (f / si.SCAN_LIST_NAME).write_text("Version=1\n0.0.t.jpeg,0,0\n")
    coords, _ = wmd.map_coords([f / "0.0.t.jpeg"], whole_folder=True)
    assert list(coords) == [f / "0.0.t.jpeg"]


def test_find_scan_near_opens_only_the_nearest_tiles(scan_folder, monkeypatch):
    opened = []
    orig = si._image_size
    monkeypatch.setattr(si, "_image_size", lambda p: opened.append(Path(p).name) or orig(p))
    cand = si.find_scan_near(scan_folder, (7100.0, 2050.0))
    assert cand is not None and cand.path.name == "7.0.t.jpeg"
    assert len(opened) <= si.NEAREST_SCANS < N_TILES                # 폴더 전체를 열지 않았다
    assert si.find_scan_near(scan_folder, (900000.0, 0.0), k=3) is None   # 어느 Scan 에도 안 든다


def test_find_owner_for_a_flt_only_point(scan_folder):
    owner = wmd.find_owner(scan_folder / wmd.FLT_KEY_FMT.format(n=2))
    assert owner is not None
    scan, focus = owner
    assert scan.name == "30.0.t.jpeg" and focus == 1                # 'Surface.flt 2번' = 인덱스 1
    assert wmd.find_owner(scan_folder / wmd.FLT_KEY_FMT.format(n=99)) is None


def test_map_is_shown_before_thumbnails_are_made(qapp, monkeypatch):
    """점이 먼저 보이고(done 시그널) 썸네일은 그 뒤에 만든다 — 500장 이하여도 기다리지 않는다."""
    from aoi_verification.app.coords.wafer_map import MapData, MapPoint
    from aoi_verification.app.utils import image_io
    order = []
    monkeypatch.setattr(image_io, "get_map_thumb_path", lambda p, **k: order.append("thumb"))
    pts = tuple(MapPoint(Path(f"p{i}.jpeg"), 0.0, 0.0, None, None, None) for i in range(3))
    th = wmd._MapBuild(1, lambda report: (MapData(None, pts, ()), None, None))
    from PyQt6.QtCore import Qt         # 직접 연결 — 보낸 스레드에서 바로 불려 순서가 그대로 남는다
    th.signals.done.connect(lambda *_a: order.append("done"), Qt.ConnectionType.DirectConnection)
    th.start()
    th.wait(5000)
    qapp.processEvents()
    assert order[0] == "done" and order.count("thumb") == 3


def test_defects_in_opens_only_that_scan(tmp_path, monkeypatch):
    """Scan 한 장의 Defect 를 찾을 때 폴더의 다른 Scan 머리를 열지 않는다(NAS 3,680장 98초)."""
    from aoi_verification.app.coords import scan_image
    opened = []
    monkeypatch.setattr(scan_image, "_image_size", lambda p: opened.append(p) or (100, 100))
    monkeypatch.setattr(scan_image, "_index", lambda *a: (_ for _ in ()).throw(AssertionError("폴더 색인을 열었다")))
    (tmp_path / scan_image.SCAN_LIST_NAME).write_text("", encoding="utf-8")
    scan_image._manifest_cached.cache_clear()
    scan_image._image_size_cached.cache_clear()
    scan_image.defects_in(tmp_path / "1.1.t.jpeg")
    assert len(opened) <= 1


def test_resolve_single_photo_opens_only_nearby_scans(tmp_path, monkeypatch):
    """Color 사진 한 장의 Scan 연결은 폴더 전체 머리를 열지 않는다(NAS 3,680장 98초)."""
    from aoi_verification.app.coords import scan_image as SI
    names = [f"{i}.t.jpeg" for i in range(60)]
    (tmp_path / SI.SCAN_LIST_NAME).write_text(
        "Version=1\n" + "".join(f"{n},{i * 1000.0},0\n" for i, n in enumerate(names)), encoding="utf-8")
    for n in names:
        (tmp_path / n).write_bytes(b"x")
    opened = []
    monkeypatch.setattr(SI, "_image_size", lambda p: opened.append(p) or (2000, 1000))
    monkeypatch.setattr(SI.pixel_size, "scan_pixel_size_xy", lambda f: (1.0, 1.0))
    monkeypatch.setattr(SI.pixel_size, "scan_pixel_size_xy_recipe", lambda f, n: (1.0, 1.0))
    SI.clear_caches()
    m = SI.resolve_xy(tmp_path, (30000.0, 0.0))
    assert m.ok and m.best.path.name == "30.t.jpeg"
    assert len(opened) <= SI.NEAREST_SCANS
