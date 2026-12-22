"""Defect 고르기 — 지금 보는 사진을 먼저 선명하게 읽는다(현택님 2026-12-22).

큰 사진 일꾼이 하나뿐이고 부탁한 순서대로만 읽어, 빨리 넘기면 지나간 사진을 다 읽을 때까지 흐린 썸네일이 떠 있었다.
"""
from __future__ import annotations

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest

pytest.importorskip("PyQt6.QtWidgets")

from pathlib import Path  # noqa: E402


@pytest.fixture
def dlg(styled_qapp, monkeypatch):
    from aoi_verification.app.ui.widgets import threshold_preview_dialog as T
    d = T.ThresholdPreviewDialog()
    monkeypatch.setattr(d._thumb_pool, "submit", lambda fn, *a: None)      # 일꾼은 멈춰 두고 꺼내는 순서만 본다
    monkeypatch.setattr(d, "_pic", lambda name: Path(f"/x/{name}.jpg"))
    yield d
    d.deleteLater()


def _drain(d) -> list:
    out = []
    while (key := d._next_thumb()) is not None:
        out.append((Path(key[0]).stem, key[2]))
    return out


def test_newest_big_photo_is_read_before_everything_else(dlg):
    dlg._pick_request(["t1", "t2"], 240)
    dlg._pick_request(["a", "b"], 800)
    dlg._pick_request(["c", "d"], 800)
    assert _drain(dlg) == [("c", "mid"), ("d", "mid"), ("a", "mid"), ("b", "mid"), ("t1", "thumb"), ("t2", "thumb")]


def test_asking_again_moves_a_waiting_photo_to_the_front(dlg):
    dlg._pick_request(["a", "b", "c"], 800)
    dlg._pick_request(["c"], 800)
    assert [n for n, _k in _drain(dlg)] == ["c", "a", "b"]


def test_big_photos_already_passed_are_dropped(dlg):
    """지나간 사진의 큰 그림은 줄에서 빠지고, 돌아오면 다시 맡길 수 있다."""
    from aoi_verification.app.ui.widgets import threshold_preview_dialog as T
    for i in range(50):
        dlg._pick_request([f"p{i}"], 800)
    got = [n for n, _k in _drain(dlg)]
    assert got == [f"p{i}" for i in range(49, 49 - T.PICK_BIG_WAIT, -1)]
    key = (str(Path("/x/p0.jpg")), 800, "mid")
    assert key not in dlg._pending and key not in dlg._pick_wanted
    dlg._pick_request(["p0"], 800)
    assert _drain(dlg) == [("p0", "mid")]


def test_thumbs_near_the_current_photo_go_before_the_rest_of_the_zone(dlg):
    dlg._pick_request([f"z{i}" for i in range(5)], 240)
    dlg._pick_request(["near"], 240)
    assert [n for n, _k in _drain(dlg)] == ["near", "z0", "z1", "z2", "z3", "z4"]


def test_main_screen_tiles_keep_screen_order(dlg):
    for n in "abc":
        dlg._want(Path(f"/x/{n}.jpg"), 132, "thumb")
    assert [n for n, _k in _drain(dlg)] == ["a", "b", "c"]


def test_thumb_and_big_photo_read_the_original_once(tmp_path, monkeypatch):
    Image = pytest.importorskip("PIL.Image")
    from aoi_verification.app.utils import cache, image_io
    monkeypatch.setattr(cache, "cache_path",
                        lambda src, opt, extra="": tmp_path / f"{Path(src).stem}-{opt}{extra}.jpg")
    src = tmp_path / "s.jpg"
    Image.new("RGB", (1200, 900), (90, 120, 150)).save(src)
    opened, real = [], image_io._open
    monkeypatch.setattr(image_io, "_open", lambda p, **k: opened.append(Path(p)) or real(p, **k))
    t = image_io.get_thumb_path(src, via_mid=True)
    m = image_io.get_mid_path(src)
    assert opened.count(src) == 1
    assert max(Image.open(t).size) == 240 and max(Image.open(m).size) == 800


def test_window_asks_for_the_current_photo_before_its_neighbours(dlg):
    """창이 실제로 부탁하는 순서 — 지금 사진이 이웃을 미리 읽는 것보다 먼저 나온다."""
    from aoi_verification.app.ui.widgets.overkill_pick_dialog import OverkillPickDialog
    names = [f"n{i:02d}" for i in range(40)]
    win = OverkillPickDialog(zones=[("a", "A")], zone="a", items_of=lambda z: names, key_of=lambda d: d,
                             pixmap_of=dlg._pick_pixmap, request_pics=dlg._pick_request, caption_of=str,
                             picked={}, overkill={}, preview=lambda p, o: (0, 0, 0), enlarge=lambda d: None)
    try:
        _drain(dlg)
        win._goto("n20")
        assert [n for n, k in _drain(dlg) if k == "mid"][:3] == ["n20", "n21", "n22"]
    finally:
        win.deleteLater()


def test_photo_already_in_memory_is_not_read_again(dlg):
    from PyQt6.QtGui import QPixmap
    from aoi_verification.app.ui.widgets import threshold_preview_dialog as T
    T.image_io._get_tile_cache().put(T._mid_key(Path("/x/have.jpg"), 800), QPixmap(4, 4))
    dlg._pick_request(["have", "miss"], 800)
    assert _drain(dlg) == [("miss", "mid")]
