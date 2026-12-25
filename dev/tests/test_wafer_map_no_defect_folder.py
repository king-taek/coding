"""Defect 기록이 없는 Scan 폴더 — 지도 전에 Scan 을 열지 않고, 지도(점 · 경고)는 예전과 같다."""
from __future__ import annotations

import pytest

pytest.importorskip("PyQt6.QtWidgets")
pytest.importorskip("PIL")
from PIL import Image                                          # noqa: E402

from aoi_verification.app import coords                        # noqa: E402
from aoi_verification.app.coords import scan_image as si       # noqa: E402
from aoi_verification.app.coords.wafer_map import build_map, map_warnings  # noqa: E402
from aoi_verification.app.ui.widgets import wafer_map_dialog as wmd  # noqa: E402


@pytest.fixture(autouse=True)
def _fresh():
    coords.clear_caches()
    si.clear_caches()
    yield
    coords.clear_caches()
    si.clear_caches()


@pytest.mark.parametrize("extra", [{}, {"Surface.flt": b""}, {"ColorImageGrabingInfo.ini": b""}])
def test_same_map_without_opening_scans(tmp_path, monkeypatch, extra):
    (tmp_path / "ProductInfo.ini").write_text(
        "[Geometric]\nDiameter=300000\nCenter_X=150000\nCenter_Y=150000\nXDieIndex=10000\nYDieIndex=10000\n")
    (tmp_path / "Params_WaferInfo.ini").write_text("[General]\nRefPixelSizeX=1\nRefPixelSizeY=1\n")
    rows = ["Version=1"]
    for i in range(5):
        name = f"{i}.0.t.jpeg"
        Image.new("L", (40, 40), 90).save(tmp_path / name)
        rows.append(f"{name},{i * 1000},2000")
    (tmp_path / si.SCAN_LIST_NAME).write_text("\n".join(rows) + "\n")
    for name, data in extra.items():
        (tmp_path / name).write_bytes(data)
    paths = wmd._map_photos(tmp_path)

    # 예전 길 — Scan 마다 `defects_in`(폴더 맵 아닌 펼치기)
    old_keys, old_flt, old_owner = wmd._expand(paths)
    old = build_map(coords.resolve_batch(old_keys))
    coords.clear_caches()
    si.clear_caches()

    def boom(*_a, **_k):
        raise AssertionError("Scan 을 열었다")
    monkeypatch.setattr(si, "_image_size", boom)
    got, owner = wmd.map_coords(paths, whole_folder=True)
    new = build_map(got)

    assert (list(got), owner, old_flt) == (old_keys, old_owner, {})
    assert new == old
    assert map_warnings(new) == map_warnings(old)
    assert len(new.unplaced) == 5 and not new.points
