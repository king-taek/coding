"""Overkill 튜닝 — '제외: … 다름' 칩을 누르면 기준과 **무엇이** 다른지 보인다(현택님 2026-12-08).

표 줄(:func:`misfit_rows`)은 합치기 판정(:func:`_misfit`)과 같은 것만, 같은 규칙으로 적어야 한다 —
판정은 '다름' 인데 표가 비거나, 판정은 '같음' 인데 표에 줄이 생기면 안 된다(아래 ``test_rows_agree_with_misfit``).
"""

from __future__ import annotations

import os
from dataclasses import replace

import pytest

from aoi_verification.app.threshold import rules as R

T = pytest.importorskip("aoi_verification.app.ui.widgets.threshold_preview_dialog")
K = T._KO

SETUP = r"c:\job\tb500\setup1\recipes\x20"


def _zone(zid: int = 1, low: float = 10.0, dark: float = 35.0, name: str = "Scan Area") -> R.Zone:
    return R.Zone(zid, name, {5: (R.Filter(R.FEATURE_AREA, 5, low, low, "Surface Feature Filter Area"),)},
                  {("dark", "area"): dark})


def _w(folder, **kw) -> "T.WaferData":
    base = dict(zones={("Zones", 1): _zone(), ("Recipe2-Zones", 1): _zone()},
                optics={"Zones": (("lightsrcref_nominalgl", 784.2), ("mag", 10.0)),
                        "Recipe2-Zones": (("lightsrcref_nominalgl", 370.6), ("mag", 20.0))},
                recipe_id=(SETUP, ((1, "x20"), (2, "x5"))), px=(1.0, 1.0))
    base.update(kw)
    return T.WaferData(folder, **base)


def _rows(a, b):
    return T.misfit_rows(a.zones, a.optics, a.recipe_id, b)


# --------------------------------------------------------------------------- 무엇이 다른가
def test_recipe_rows_setup_path_and_names(tmp_path):
    a = _w(tmp_path / "a")
    b = _w(tmp_path / "b", recipe_id=(r"c:\job\other\setup1\recipes\x20", ((1, "x20"), (2, "PAD"))))
    assert _rows(a, b) == ((K.OVERKILL_DIFF_SEC_RECIPE, "SetupPath", SETUP, r"c:\job\other\setup1\recipes\x20"),
                           (K.OVERKILL_DIFF_SEC_RECIPE, K.OVERKILL_DIFF_RECIPE_NAME.format(n=2), "x5", "PAD"))
    # 모르는 칸 · 한쪽만 가진 레시피 번호는 비교하지 않는다(합치기 판정과 같다)
    assert _rows(a, _w(tmp_path / "c", recipe_id=("", ((1, "x20"), (3, "x10"))))) == ()


def test_optics_rows_only_differing_keys_of_shared_recipes(tmp_path):
    a = _w(tmp_path / "a")
    b = _w(tmp_path / "b", optics={"Zones": a.optics["Zones"],
                                   "Recipe2-Zones": (("lightsrcref_nominalgl", 380.0), ("mag", 20.0),
                                                     ("analoggain", 2.0))})
    sec = f"{K.OVERKILL_DIFF_SEC_OPTICS} · {K.THRESH_PREVIEW_RECIPE_HEAD.format(n=2, name='x5')}"
    assert _rows(a, b) == ((sec, "analoggain", K.OVERKILL_DIFF_NONE, "2"),
                           (sec, "lightsrcref_nominalgl", "370.6", "380"))
    only_one = _w(tmp_path / "c", optics={"Zones": a.optics["Zones"]})       # 레시피 2 광학을 모른다
    assert _rows(a, only_one) == ()


def test_zone_rows_filter_detect_and_missing_zone(tmp_path):
    a = _w(tmp_path / "a")
    b = _w(tmp_path / "b", zones={("Zones", 1): _zone(low=11.0, dark=40.0), ("Zones", 2): _zone(2, name="Edge"),
                                  ("Recipe2-Zones", 1): _zone()})
    sec = f"{K.OVERKILL_DIFF_SEC_ZONE} · {K.THRESH_PREVIEW_RECIPE_HEAD.format(n=1, name='x20')}"
    assert _rows(a, b) == (
        (sec, "Scan Area · class 5 · Surface Feature Filter Area", "≥ 10", "≥ 11"),
        (sec, "Scan Area · DarkArea", "35", "40"),
        (sec, "Edge", K.OVERKILL_DIFF_NONE, K.OVERKILL_DIFF_HAS))
    # 픽셀 환산의 반올림 차이만 있으면 같은 값(_zone_same 과 같은 허용)
    tiny = _w(tmp_path / "c", zones={**a.zones, ("Zones", 1): _zone(low=10.0 * (1 + 1e-12))})
    assert _rows(a, tiny) == ()


def test_single_recipe_section_has_no_recipe_suffix(tmp_path):
    a = T.WaferData(tmp_path / "a", zones={("Zones", 1): _zone()}, optics={"Zones": (("mag", 10.0),)})
    b = T.WaferData(tmp_path / "b", zones={("Zones", 1): _zone()}, optics={"Zones": (("mag", 7.5),)})
    assert _rows(a, b) == ((K.OVERKILL_DIFF_SEC_OPTICS, "mag", "10", "7.5"),)


def test_rows_agree_with_misfit(tmp_path):
    """표에 줄이 있다 ⇔ 합치기에서 빠진다 — 여러 모양으로 확인."""
    a = _w(tmp_path / "a")
    cases = [
        _w(tmp_path / "same"),
        _w(tmp_path / "unknown", recipe_id=("", ()), optics={}),
        _w(tmp_path / "setup", recipe_id=("c:\\job\\x", ())),
        _w(tmp_path / "optic", optics={"Zones": (("mag", 5.0),)}),
        _w(tmp_path / "zone", zones={("Zones", 1): _zone(low=12.0)}),
        _w(tmp_path / "nodir", zones={("Recipe3-Zones", 1): _zone()}),
        _w(tmp_path / "noz", zones={}),
        _w(tmp_path / "partial", zones={("Zones", 1): _zone()}),
    ]
    for b in cases:
        why = T._misfit(a.zones, a.optics, a.recipe_id, b)
        assert bool(_rows(a, b)) == bool(why), b.folder.name


def _fixed(z: R.Zone, **kw) -> R.Zone:
    return replace(z, fixed=tuple(kw.items()))


def test_detect_brightness_is_listed_but_never_decides(tmp_path):
    """Low_Delta · Bright_Thr 의 차이를 표가 놓쳤다(2026-12-31).  다른 까닭으로 빠진 폴더의 표에는 함께 적고,
    그것만 다른 폴더는 예전처럼 합쳐진다 — 제외가 늘면 Overkill 수가 달라진다."""
    a = _w(tmp_path / "a", zones={("Zones", 1): _fixed(_zone(), Low_Delta="35", High_Delta="40", Bright_Thr="240"),
                                  ("Recipe2-Zones", 1): _fixed(_zone(), Low_Delta="25")})
    z = {("Zones", 1): _fixed(_zone(), Low_Delta="45", High_Delta="40.0", Bright_Thr="250"),
         ("Recipe2-Zones", 1): _fixed(_zone())}
    only = _w(tmp_path / "only", zones=z)
    assert T._misfit(a.zones, a.optics, a.recipe_id, only) == "" and _rows(a, only) == ()
    assert T.merge_wafers([a, only]).folders == (a.folder, only.folder)
    sec1 = f"{K.OVERKILL_DIFF_SEC_ZONE} · {K.THRESH_PREVIEW_RECIPE_HEAD.format(n=1, name='x20')}"
    sec2 = f"{K.OVERKILL_DIFF_SEC_ZONE} · {K.THRESH_PREVIEW_RECIPE_HEAD.format(n=2, name='x5')}"
    fixed = [(sec1, "Scan Area · Low_Delta", "35", "45"), (sec1, "Scan Area · Bright_Thr", "240", "250"),
             (sec2, "Scan Area · Low_Delta", "25", K.OVERKILL_DIFF_NONE)]
    dark = _w(tmp_path / "dark", zones={**z, ("Zones", 1): replace(z[("Zones", 1)], detect={("dark", "area"): 40.0})})
    assert list(_rows(a, dark)) == [*fixed[:2], (sec1, "Scan Area · DarkArea", "35", "40"), fixed[2]]
    # 조명 때문에 빠진 폴더의 표에도 나온다 — 조명 줄이 먼저다
    lamp = _w(tmp_path / "lamp", zones=z, optics={**a.optics, "Zones": (("mag", 5.0),)})
    assert list(_rows(a, lamp))[-3:] == fixed and T._misfit(a.zones, a.optics, a.recipe_id, lamp) == K.OVERKILL_CHIP_EX_OPTICS


def test_brightness_values_come_from_the_enabled_algorithm_of_real_files():
    """받은 자료(실물 Zone ini): 켜진 알고리즘의 값만 읽고, 레시피 픽셀로 옮겨도 그대로다."""
    from pathlib import Path
    root = Path(__file__).resolve().parents[1] / "Threshold 확인"
    fs = root / "T254 FS UBM" / "27125535EWA5"
    assert dict(R.read_zones(fs)[("Zones", 63)].fixed) == {"Low_Delta": "34", "High_Delta": "34", "Bright_Thr": "240"}
    multi = root / "TB500_RDL2 Multi x10" / "S3M5S044XMC5"
    raw = R.read_zones(multi)
    assert dict(raw[("Zones", 3)].fixed)["AdaptDetect_Dark_Contrast_Seed"] == "35.000000"
    assert "Low_Delta" not in dict(raw[("Zones", 3)].fixed)
    moved = R.zones_in_flt_px(multi, raw)
    assert {k: z.fixed for k, z in moved.items()} == {k: z.fixed for k, z in raw.items()}
    w = T.WaferData(multi, zones=raw, scales={"Recipe2-Zones": (2.0, 4.0)})
    assert {k: z.fixed for k, z in T._in_frame(w, {"Recipe2-Zones": (1.0, 1.0)}).zones.items()} == \
        {k: z.fixed for k, z in raw.items()}
    assert sum(bool(z.fixed) for z in raw.values()) == 4


def test_merge_keeps_rows_of_skipped_wafers_only(tmp_path):
    a, same = _w(tmp_path / "a"), _w(tmp_path / "s")
    bright = _w(tmp_path / "b", optics={**a.optics, "Zones": (("lightsrcref_nominalgl", 800.0), ("mag", 10.0))})
    m = T.merge_wafers([a, same, bright])
    assert m.folders == (a.folder, same.folder) and m.reasons[bright.folder] == K.OVERKILL_CHIP_EX_OPTICS
    assert set(m.diffs) == {bright.folder}
    assert [r[1:] for r in m.diffs[bright.folder]] == [("lightsrcref_nominalgl", "784.2", "800")]


def test_optic_key_names_reads_file_spelling(tmp_path):
    (tmp_path / "Recipe2-OpticPreset.ini").write_text("[New]\nLightSrcRef_NominalGL=1\nMag=10\n", encoding="utf-8")
    assert R.optic_key_names(tmp_path) == {"lightsrcref_nominalgl": "LightSrcRef_NominalGL", "mag": "Mag"}
    assert R.optic_key_names(tmp_path / "없음") == {}


# --------------------------------------------------------------------------- 칩을 누르면 표
def _two_lots(d, tmp_path, n1: int = 1):
    lots = []
    for L, n in enumerate((1, n1)):
        lot = tmp_path / f"LOT{L}"
        ents = []
        for i in range(n):
            f = lot / f"W{i}"
            f.mkdir(parents=True)
            ents.append((f, os.path.normcase(str(f))))
        d._expand[lot] = ents
        lots.append(lot)
    return lots


def test_excluded_chip_opens_diff_table(styled_qapp, tmp_path):
    from aoi_verification.app.ui.widgets.recipe_diff_dialog import RecipeDiffDialog
    d = T.ThresholdPreviewDialog()
    try:
        lots = _two_lots(d, tmp_path, n1=3)
        f0 = d._expand[lots[0]][0][0]
        d._cache[f0] = _w(f0)
        dim = {"Zones": (("lightsrcref_nominalgl", 700.0), ("mag", 10.0))}
        for i, (f, _r) in enumerate(d._expand[lots[1]]):          # 두 장은 같은 조명, 한 장은 다른 레시피 2 이름
            d._cache[f] = _w(f, optics=dim) if i < 2 else _w(f, recipe_id=(SETUP, ((1, "x20"), (2, "PAD"))))
        (f0 / "OpticPreset.ini").write_text("[New]\nLightSrcRef_NominalGL=784.2\n", encoding="utf-8")
        d._roots = lots
        d._rebuild_owner()
        d._remerge()
        info = d._chip_info(lots[1], d._included())
        assert info.state == "excluded" and info.diff
        row = d._make_chip(info, d)
        assert row.side.text().endswith(K.OVERKILL_DIFF_OPEN)
        assert not d._chip_info(lots[0], d._included()).diff
        groups = d.diff_groups(lots[1])
        assert len(groups) == 2                                      # 같은 차이는 한 묶음
        label, rows = groups[0]
        assert label == K.OVERKILL_DIFF_MORE.format(first="W0", n=1)
        assert rows == ((K.OVERKILL_DIFF_SEC_OPTICS + " · " + K.THRESH_PREVIEW_RECIPE_HEAD.format(n=1, name="x20"),
                         "LightSrcRef_NominalGL", "784.2", "700"),)    # 키는 파일 철자로
        assert groups[1][1][0][1:] == (K.OVERKILL_DIFF_RECIPE_NAME.format(n=2), "x5", "PAD")
        folder = d.diff_folder_rows(lots[1])                         # 장비 · Job · LOT — 경로에 AOI-n 이 없어 모름
        assert folder == ((K.OVERKILL_DIFF_EQUIP, K.OVERKILL_DIFF_UNKNOWN, K.OVERKILL_DIFF_UNKNOWN),
                          (K.OVERKILL_DIFF_JOB, K.OVERKILL_DIFF_UNKNOWN, K.OVERKILL_DIFF_UNKNOWN),
                          (K.OVERKILL_DIFF_LOT, "LOT0", "LOT1"))
        dlg = RecipeDiffDialog("t", folder, groups, parent=d)
        assert ("LightSrcRef_NominalGL", "784.2", "700") in dlg.cells
        assert dlg.marked == ["LOT1", "700", "PAD"]                  # 기준과 다른 이 폴더 값만 주황
        t = dlg.table                                                # 칸 있는 표 — 폴더 · 묶음 · 머리줄은 세 칸을 합친다
        assert t.columnCount() == 3 and t.property("role") == "diffTable"
        assert t.item(0, 0).text() == K.OVERKILL_DIFF_SEC_FOLDER and t.columnSpan(0, 0) == 3
        assert t.item(4, 0).text() == label and t.columnSpan(4, 0) == 3
        assert [t.item(6, c).text() for c in range(3)] == ["LightSrcRef_NominalGL", "784.2", "700"]
        dlg.deleteLater()
        shown = []
        d.show_diff = shown.append                                   # 누르면 그 칩의 표
        row = d._make_chip(info, d)
        from PyQt6.QtCore import QPoint, Qt
        from PyQt6.QtTest import QTest
        QTest.mouseClick(row, Qt.MouseButton.LeftButton, pos=QPoint(10, 10))
        assert shown == [lots[1]]
    finally:
        d.deleteLater()


def test_wrapped_rows_do_not_stay_too_tall_in_a_long_table(styled_qapp):
    """줄이 많으면 셋째 칸이 아직 좁을 때 잰 높이가 남아 접힌 줄(SetupPath · 긴 Job)이 세 배로 커졌다."""
    from aoi_verification.app.ui.widgets.recipe_diff_dialog import RecipeDiffDialog
    path = r"c:\job\2d@xx-yy-zzzz-a01_1234567ay-0b bs cup\1234\recipes\bs"
    rows = (("레시피", "SetupPath", path, path + "_1"),) + tuple(("조명", f"Key{i}", "1", "2") for i in range(40))
    dlg = RecipeDiffDialog("t", (), [("", rows)])
    try:
        dlg.show()
        styled_qapp.processEvents()
        shown = dlg.table.rowHeight(1)
        dlg.table.resizeRowsToContents()                            # 칸 폭이 다 정해진 지금 잰 높이와 같아야 한다
        assert shown == dlg.table.rowHeight(1)
    finally:
        dlg.deleteLater()


def test_folder_rows_color_only_values_the_base_does_not_have(styled_qapp):
    """기준은 합친 폴더 전부라 'LOT A, LOT B' 다 — 그 안에 있는 값과 모르는 칸은 주황이 아니다."""
    from aoi_verification.app.ui.widgets.recipe_diff_dialog import RecipeDiffDialog
    unknown = K.OVERKILL_DIFF_UNKNOWN
    dlg = RecipeDiffDialog("t", (("장비", unknown, "AOI-13"), ("Job", "JobA, JobB", "JobB"), ("LOT", "LOT A, LOT B", "LOT C")),
                           [("", (("조명", "Gain", "1", "2"),))])
    try:
        assert dlg.marked == ["LOT C", "2"]
    finally:
        dlg.deleteLater()


def test_unread_chip_is_not_clickable(styled_qapp, tmp_path):
    d = T.ThresholdPreviewDialog()
    try:
        lots = _two_lots(d, tmp_path)
        f0, f1 = (d._expand[x][0][0] for x in lots)
        d._cache[f0] = _w(f0)
        d._cache[f1] = replace(_w(f1), note="못 읽음")
        d._roots = lots
        d._rebuild_owner()
        d._remerge()
        info = d._chip_info(lots[1], d._included())
        assert info.state == "excluded" and not info.diff and d.diff_groups(lots[1]) == []
    finally:
        d.deleteLater()


def test_folder_rows_name_equipment_and_job(styled_qapp, tmp_path):
    """폴더 경로의 AOI-n · Scanresult 다음 Job 을 쓴다 — 같은 LOT 이름이라도 장비가 다르면 주황."""
    d = T.ThresholdPreviewDialog()
    try:
        lots = []
        for eq in ("AOI-21", "AOI-13"):
            lot = tmp_path / eq / "Scanresult" / "JobA" / "Setup1" / "LOT A"
            f = lot / "W0"
            f.mkdir(parents=True)
            d._expand[lot] = [(f, os.path.normcase(str(f)))]
            lots.append(lot)
        f0, f1 = (d._expand[x][0][0] for x in lots)
        d._cache[f0] = replace(_w(f0), source=R.scan_source(f0))
        d._cache[f1] = replace(_w(f1, optics={"Zones": (("mag", 5.0),)}), source=R.scan_source(f1))
        d._roots = lots
        d._rebuild_owner()
        d._remerge()
        assert d.diff_folder_rows(lots[1]) == ((K.OVERKILL_DIFF_EQUIP, "AOI-21", "AOI-13"),
                                               (K.OVERKILL_DIFF_JOB, "JobA", "JobA"),
                                               (K.OVERKILL_DIFF_LOT, "LOT A", "LOT A"))
    finally:
        d.deleteLater()


def test_scan_source_from_path_then_files(tmp_path):
    from pathlib import PureWindowsPath
    assert R.scan_source(PureWindowsPath(r"\\192.0.2.10\AOI-22\Scanresult\JobB\Setup1\LOT1\W1")) == ("AOI-22", "JobB")
    assert R.scan_source(PureWindowsPath(r"P:\4F-AOI-05\Scanresult\JobA\S\L\W")) == ("4F-AOI-05", "JobA")
    assert R.scan_source(PureWindowsPath(r"D:\AOI-22\LOT1\W1")) == ("AOI-22", "")     # 옮겨 둔 폴더 — LOT 은 Job 이 아니다
    w = tmp_path / "copied" / "W"                                     # 경로에 장비가 없다 — 파일에서
    w.mkdir(parents=True)
    assert R.scan_source(w) == ("", "")
    (w / "ScanLog.ini").write_text("[General]\nMachine=EagleT_108783\n", encoding="utf-8")
    (w / "Params_WaferInfo.ini").write_text("SetupPath=c:\\job\\R_T254 FS UBM\\6324\\Recipes\\FS\\\n", encoding="utf-8")
    assert R.scan_source(w) == ("EagleT_108783", "R_T254 FS UBM")


def test_lot_row_uses_parent_folder_when_wafers_added_one_by_one(styled_qapp, tmp_path):
    """웨이퍼 폴더를 칩 하나씩 넣어도 LOT 줄은 웨이퍼 이름이 아니라 그 LOT 폴더 이름(PR #248 Codex 지적)."""
    d = T.ThresholdPreviewDialog()
    try:
        ws = []
        for name in ("W0", "W1"):
            f = tmp_path / "LOT_A" / name
            f.mkdir(parents=True)
            d._expand[f] = [(f, os.path.normcase(str(f)))]
            ws.append(f)
        d._cache[ws[0]] = _w(ws[0])
        d._cache[ws[1]] = _w(ws[1], optics={"Zones": (("mag", 5.0),)})
        d._roots = ws
        d._rebuild_owner()
        d._remerge()
        assert d.diff_folder_rows(ws[1])[2] == (K.OVERKILL_DIFF_LOT, "LOT_A", "LOT_A")
    finally:
        d.deleteLater()
