"""폴더 이름 대신 WaferID 와 카세트 슬롯 번호를 적는다(현택님 2026-12-31) — 표시만 바꾸고 짝짓기 이름은 그대로다."""
from pathlib import Path

import pytest

from aoi_verification.app.coords import clear_caches
from aoi_verification.app.models import lot_info
from aoi_verification.app.models.result import FinalResult, MissEntry, cannot_lines
from aoi_verification.app.models.slot import wafer_title

from .test_reread_flow import win  # noqa: F401 — 픽스처

KLA = "2026-09-24-19-02_20"


def kla(root: Path, name: str = KLA, wid: str = "34155087EWC0", no: int = 20, photos=("a.jpg",)) -> Path:
    d = root / name
    d.mkdir(parents=True)
    (d / "x.001").write_text(f'FileVersion 1 2;\nWaferID "{wid}";\nSlot {no};\nEndOfFile;\n', encoding="ascii")
    for p in photos:
        (d / p).write_bytes(b"x")
    return d


def camtek(root: Path, name: str, wid: str = "", no: int = 6) -> Path:
    d = root / name
    d.mkdir(parents=True)
    (d / "WaferInfo.ini").write_text(f"[AutoCycleInfo]\nActiveSlot={no}\nUseWaferID={wid}\n")
    (d / "a.jpg").write_bytes(b"x")
    return d


@pytest.fixture(autouse=True)
def _fresh():
    clear_caches()
    yield
    clear_caches()


def test_wafer_name_comes_from_the_equipment_files(tmp_path):
    assert lot_info.wafer_name(kla(tmp_path)) == ("34155087EWC0", "20")
    assert lot_info.wafer_name(camtek(tmp_path, "GX57527979(메모)", "GX57527979", 1)) == ("GX57527979", "1")
    assert lot_info.wafer_name(camtek(tmp_path, "W6", "", 6)) == ("W6", "6")
    only = tmp_path / "사진만"
    only.mkdir()
    assert lot_info.wafer_name(only) == ("사진만", "")


def test_result_shows_the_wafer_id_but_keeps_the_slot_key():
    r = FinalResult("single", "AOI-1", "AOI-2", slot_only_ref=[KLA], names={KLA: ("34155087EWC0", "20")},
                    slot_numbers={"W1": "3"}, unmatched_refs=[MissEntry("W1", "ref", Path("a.jpg"), cannot="coord")])
    assert r.title(KLA) == "34155087EWC0(#20)" and r.title(KLA) == "34155087EWC0(#20)"
    assert r.title("W1") == "W1(#3)" and r.title("W9") == "W9" == wafer_title("W9", None)
    assert r.slot_only_ref == [KLA]
    assert cannot_lines(r)[0].startswith("W1(#3)")


def test_mismatch_sheet_writes_the_wafer_id():
    openpyxl = pytest.importorskip("openpyxl")
    from types import SimpleNamespace
    from aoi_verification.app.workers.exporter import ExcelExporter
    r = FinalResult("single", "A", "B", slot_only_ref=[KLA], dropped=["W1"], names={KLA: ("34155087EWC0", "20"), "W1": ("W1", "3")})
    wb = openpyxl.Workbook()
    ExcelExporter._write_slot_mismatch_sheet(SimpleNamespace(_result=r, _sheet_suffix=""), wb)
    ws = wb[wb.sheetnames[-1]]
    assert [ws.cell(i, 2).value for i in (2, 3)] == ["34155087EWC0(#20)", "W1(#3)"]


def test_defect_info_folder_list(tmp_path):
    pytest.importorskip("PyQt6.QtWidgets")
    from aoi_verification.app.ui.widgets import image_info_dialog as ii
    kla(tmp_path / "LOT")
    kla(tmp_path / "LOT", "2026-09-24-19-12_21", "34155086EWF1", 21)
    got = [ii.group_label(g) for g in ii.list_groups_with_slots([tmp_path / "LOT"])]
    assert got == ["34155087EWC0(#20) · 1장", "34155086EWF1(#21) · 1장"]


def test_two_scans_of_one_wafer_can_be_told_apart(tmp_path):
    pytest.importorskip("PyQt6.QtWidgets")
    from aoi_verification.app.ui.widgets import image_info_dialog as ii
    kla(tmp_path / "LOT")
    kla(tmp_path / "LOT", "2026-09-25-08-00_20")
    got = [ii.group_label(g) for g in ii.list_groups_with_slots([tmp_path / "LOT"])]
    assert len(set(got)) == 2 and all("34155087EWC0" in t and "2026-09-2" in t for t in got)


def test_time_machine_number_is_for_showing_only(tmp_path):
    from aoi_verification.app.models import time_machine as TM
    a, b = camtek(tmp_path / "s1", "W1", "W1", 3), camtek(tmp_path / "s2", "W1", "W1", 9)
    assert TM.wafer_label(a) == TM.wafer_label(b), "슬롯이 달라도 같은 웨이퍼다"
    assert (TM.wafer_shown(a), TM.wafer_shown(b)) == ("W1(#3)", "W1(#9)")


def test_defect_map_title(styled_qapp, tmp_path):
    from PyQt6.QtTest import QTest
    from aoi_verification.app.ui.widgets.wafer_map_dialog import WaferMapDialog
    from .test_scan_all_defects import NO_INI
    import shutil
    d = tmp_path / "복사본"
    shutil.copytree(next(p for p in sorted(NO_INI.iterdir()) if p.is_dir()), d)
    (d / "WaferInfo.ini").write_text("[AutoCycleInfo]\nActiveSlot=7\nUseWaferID=GX57527979\n")
    dlg = WaferMapDialog()
    try:
        dlg.show_folder(d)
        for _ in range(200):
            QTest.qWait(20)
            if dlg._folder_title() != "복사본":
                break
        assert dlg._folder_title() == "GX57527979(#7)"
    finally:
        dlg.close()
        dlg.deleteLater()


def test_gap_line_picker_and_result_name_a_kla_folder_by_wafer(styled_qapp, win, tmp_path, monkeypatch):    # noqa: F811
    """짝 없는 KLA 웨이퍼 — 빠진 웨이퍼 줄 · 고르기 타일 · 결과가 검사 시각 폴더 이름 대신 WaferID 로 부른다."""
    from aoi_verification.app.models.slot import ScanResult, Slot
    win._scan = ScanResult(slots={KLA: Slot(KLA, ref_dir=kla(tmp_path)), "W1": Slot("W1", ref_dir=camtek(tmp_path, "W1", "", 3))},
                           ref_only=[KLA], val_only=[])
    win._slot_meta_ref, win._slot_meta_val = {KLA: {"slot": "34155087ewc0", "slot_no": "20"}}, {}
    win._kla_folders = {"34155087EWC0": KLA}
    want = {KLA: ("34155087EWC0", "20"), "W1": ("W1", "3")}
    assert win._wafer_names() == want
    win._scan.drop(KLA)
    win._scan.drop("W1")
    assert win._wafer_names() == want, "뺀 웨이퍼도 같은 이름으로 부른다"
    shown = {}
    from aoi_verification.app.ui.widgets import slot_select_dialog as ssd
    monkeypatch.setattr("aoi_verification.app.ui.gap_flow.sheets.run",
                        lambda dlg, *a, **k: shown.update({n: (t.display, t.toolTip()) for n, t in dlg._tiles.items()}))
    assert ssd and win._pick_wafers([KLA, "W1"], "제목") == []
    assert shown[KLA][0] == "34155087EWC0(#20)" and KLA in shown[KLA][1]
    win._show_gaps()
    assert "34155087EWC0(#20)" in win._select_page.gap_bar.dropped.full_text()
