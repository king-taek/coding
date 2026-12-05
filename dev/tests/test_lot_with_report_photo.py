"""KLA LOT 폴더 바로 안에 안내 사진(REPORT.JPG)이 있어도 LOT 으로 본다 — 매칭(`models.slot`)과 같은 판정(A7).

2026-11-02 에 매칭 쪽만 고쳐, Wafer map 은 폴더 전체를 슬롯 1개로 보고 사진 정보 창은 하위 슬롯을 놓쳤다.
"""
from __future__ import annotations

from pathlib import Path

import pytest


def _lot(tmp_path: Path) -> Path:
    lot = tmp_path / "KLA_LOT"
    lot.mkdir()
    (lot / "REPORT.JPG").write_bytes(b"x")
    for k in (1, 2, 3):
        d = lot / f"slot{k}"
        d.mkdir()
        (d / f"W{k}_1_2_3_1.jpg").write_bytes(b"x")
        (d / f"W{k}.001").write_text('WaferID "W%d";\n' % k, encoding="utf-8")
    return lot


def test_wafer_map_sees_lot(tmp_path):
    pytest.importorskip("PyQt6.QtWidgets")
    from aoi_verification.app.ui.widgets.wafer_map_dialog import classify_folder
    kind, slots = classify_folder(_lot(tmp_path))
    assert kind == "lot" and sorted(slots) == ["slot1", "slot2", "slot3"]


def test_wafer_map_plain_wafer_folder_is_still_one_slot(tmp_path):
    pytest.importorskip("PyQt6.QtWidgets")
    from aoi_verification.app.ui.widgets.wafer_map_dialog import classify_folder
    w = tmp_path / "W1"
    w.mkdir()
    (w / "1.2.c.3.1.jpeg").write_bytes(b"x")
    assert classify_folder(w) == ("slot", {})


def test_photo_info_lists_root_and_slot_groups(tmp_path):
    pytest.importorskip("PyQt6.QtWidgets")
    from aoi_verification.app.ui.widgets.image_info_dialog import list_photo_groups
    lot = _lot(tmp_path)
    folders = [f.name for f, _ in list_photo_groups([str(lot)])]
    assert folders == ["KLA_LOT", "slot1", "slot2", "slot3"]
