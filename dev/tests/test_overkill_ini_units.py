"""Overkill 튜닝 기준 칸 단위 — 장비 RTP 화면과 같게: 검출 단계 폭(Diameter)만 ini px, Area · Length · Feature Filter 는 µm
(ini px 는 옆 글자).  기준 줄 머리에 알고리즘 이름(Surface · Surface Feature Filter).  실물: TB500_RDL2 Multi x10
(레시피 2 = x10 · 0.7698 µm/px · Scan Area DarkArea 35 px² · DarkDiameter 2.5 px)."""

from __future__ import annotations

import shutil
from pathlib import Path

import pytest

pytest.importorskip("PyQt6.QtWidgets")

X10 = Path(__file__).resolve().parents[2] / "dev" / "Threshold 확인" / "TB500_RDL2 Multi x10" / "S3M5S044XMC5"
SCAN_AREA = ("Recipe2-Zones", 63)
PX = 0.7698


def _dlg(T, app, tmp_path):
    w = tmp_path / X10.name
    shutil.copytree(X10, w)
    dlg = T.ThresholdPreviewDialog()
    dlg.resize(1280, 800)
    dlg.show()
    dlg.set_wafer(T.load_wafer(w))
    app.processEvents()
    dlg._set_zone(SCAN_AREA)
    app.processEvents()
    return dlg


def _alt_texts(cell):
    from PyQt6.QtWidgets import QLabel
    return [lab.text() for lab in cell.findChildren(QLabel)]


def test_detect_width_is_ini_px_and_area_is_um(styled_qapp, tmp_path):
    from aoi_verification.app.ui.widgets import threshold_preview_dialog as T
    dlg = _dlg(T, styled_qapp, tmp_path)
    try:
        _sl, width = dlg.sliders[("dark", "width")]
        _sl, area = dlg.sliders[("dark", "area")]
        assert width.text() == "2.50"                                # ini DarkDiameter 2.5 px 그대로(단위 표시 없음 — 장비와 같다)
        assert area.text() == f"{35 * PX * PX:.1f}"                  # DarkArea 35 px² → 20.7 µm²(장비 Area 는 µ 변환값)
        wtxt = _alt_texts(width.parentWidget())
        atxt = _alt_texts(area.parentWidget())
        assert "px" in wtxt and any(t.startswith("≈ 1.92") and t.endswith("µm") for t in wtxt)
        assert "µm²" in atxt and any(t.startswith("ini 35") and t.endswith("px²") for t in atxt)
    finally:
        dlg.close()


def test_typing_ini_px_stores_flt_px(styled_qapp, tmp_path):
    from aoi_verification.app.ui.widgets import threshold_preview_dialog as T
    dlg = _dlg(T, styled_qapp, tmp_path)
    try:
        _sl, width = dlg.sliders[("dark", "width")]
        width.setText("4")
        width.editingFinished.emit()
        styled_qapp.processEvents()
        key = (*SCAN_AREA, "dark", "width")
        lin, _a = dlg._w.scales.get(SCAN_AREA[0]) or (1.0, 1.0)
        assert dlg._ov[key] == pytest.approx(4 * lin)                # 화면 4 px(ini) → flt 픽셀(레시피 / 폴더 픽셀 배율)
        assert width.text() == "4.00"
    finally:
        dlg.close()


def test_rule_head_shows_algorithm_name(styled_qapp, tmp_path):
    from PyQt6.QtWidgets import QLabel
    from aoi_verification.app.ui.widgets import threshold_preview_dialog as T
    dlg = _dlg(T, styled_qapp, tmp_path)
    try:
        names = {lab.text() for lab in dlg.rules.findChildren(QLabel)}
        assert T.ALG_SURFACE in names                                # Scan Area 는 검출 단계 줄만 있다
        dlg._set_zone(("Zones", 3))
        styled_qapp.processEvents()
        names = {lab.text() for lab in dlg.rules.findChildren(QLabel)}
        assert T.ALG_FEATURE_FILTER in names
    finally:
        dlg.close()


def test_criterion_units_follow_equipment(styled_qapp, tmp_path):
    from aoi_verification.app.threshold import rules as R
    from aoi_verification.app.ui.widgets import threshold_preview_dialog as T
    dlg = _dlg(T, styled_qapp, tmp_path)
    try:
        lin, area = dlg._w.scales.get(SCAN_AREA[0]) or R.recipe_scale(dlg._w.folder, SCAN_AREA[0])
        w_cr = dlg._criterion(SCAN_AREA[0], "Dark Diameter", R.FEATURE_WIDTH, 5.0 * lin, 2.5 * lin, 2.5 * lin, "≥", True,
                              px_primary=True)
        assert (w_cr.value, w_cr.recipe, w_cr.unit) == (pytest.approx(5.0), pytest.approx(2.5), "px")
        assert w_cr.alt.startswith("≈ ") and w_cr.alt.endswith("µm")
        a_cr = dlg._criterion(SCAN_AREA[0], "Dark Area", R.FEATURE_AREA, 40 * area, 35 * area, 35 * area, "≥", True)
        assert a_cr.unit == "µm²" and a_cr.value == pytest.approx(40 * PX * PX, rel=2e-3)
        assert a_cr.alt == "ini 40 px²"
    finally:
        dlg.close()


def test_detect_cell_uses_equipment_name_with_ini_name_small(styled_qapp, tmp_path):
    from PyQt6.QtWidgets import QLabel
    from aoi_verification.app.ui.widgets import threshold_preview_dialog as T
    dlg = _dlg(T, styled_qapp, tmp_path)
    try:
        texts = {lab.text() for lab in dlg.rules.findChildren(QLabel)}
        assert "Min Defect Width - Dark ≥" in texts and "[Surface] DarkDiameter" in texts   # 큰 글씨 = 장비 이름, 작은 글씨 = ini 이름
        assert "Min Defect Area - Dark ≥" in texts and "[Surface] DarkArea" in texts
    finally:
        dlg.close()
