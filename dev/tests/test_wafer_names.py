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
    r = FinalResult("single", "AOI-1", "AOI-2", slot_only_ref=[KLA], names={KLA: "34155087EWC0(#20)"},
                    slot_numbers={"W1": "3"}, unmatched_refs=[MissEntry("W1", "ref", Path("a.jpg"), cannot="coord")])
    assert r.title(KLA) == "34155087EWC0(#20)" and r.title(KLA) == "34155087EWC0(#20)"
    assert r.title("W1") == "W1(#3)" and r.title("W9") == "W9" == wafer_title("W9", None)
    assert r.slot_only_ref == [KLA]
    assert cannot_lines(r)[0].startswith("W1(#3)")


def test_mismatch_sheet_writes_the_wafer_id():
    openpyxl = pytest.importorskip("openpyxl")
    from types import SimpleNamespace
    from aoi_verification.app.workers.exporter import ExcelExporter
    r = FinalResult("single", "A", "B", slot_only_ref=[KLA], dropped=["W1"], names={KLA: "34155087EWC0(#20)", "W1": "W1(#3)"})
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
    want = {KLA: "34155087EWC0(#20)", "W1": "W1(#3)"}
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


def test_same_wafer_scanned_twice_keeps_the_folder_name():
    """짝을 찾은 폴더와 남은 폴더가 같은 웨이퍼면 같은 이름이 '비교함' 과 '슬롯 불일치' 에 함께 나왔다(따로 검토 2026-12-31)."""
    from aoi_verification.app.models.slot import wafer_titles
    got = wafer_titles({"34155087EWC0": ("34155087EWC0", "34155087EWC0", "20"), KLA: (KLA, "34155087EWC0", "20"),
                        "W1": ("W1", "", ""), "다른 폴더": ("다른 폴더", "", "")})
    assert got == {"34155087EWC0": "34155087EWC0(#20)", KLA: f"34155087EWC0(#20) · {KLA}", "W1": "W1", "다른 폴더": "다른 폴더"}


@pytest.mark.parametrize("kind", ["Overkill", "Zone"])
def test_red_line_does_not_read_the_server_again(styled_qapp, tmp_path, monkeypatch, kind):
    """다른 폴더를 읽느라 기억을 비운 뒤 빨간 줄을 다시 그리며 화면 스레드가 서버를 읽었다 — 100 ms 서버에서 12초."""
    from aoi_verification.app.ui.widgets import threshold_preview_dialog as T
    from aoi_verification.app.ui.widgets import zone_origin_dialog as Z
    lot = tmp_path / "LOT"
    camtek(lot, "W6", "W6", 6)
    dlg = (T.ThresholdPreviewDialog if kind == "Overkill" else Z.ZoneOriginDialog)()
    try:
        dlg._roots = [lot]
        dlg._on_no_flt(0, lot, T.named_no_flt(lot))
        clear_caches()
        reads = []
        for m in (T, lot_info):
            monkeypatch.setattr(m, "wafer_name", lambda d: reads.append(d) or ("?", ""))
        dlg._render_alert()
        assert "W6(#6)" in dlg.alert_label.text() and not reads
    finally:
        dlg.deleteLater()


def test_unmatched_list_fits_the_name(styled_qapp, tmp_path):
    from PyQt6.QtTest import QTest
    from aoi_verification.app.models.slot import wafer_title
    from aoi_verification.app.ui.widgets.unmatched_review_dialog import UnmatchedReviewDialog
    nos = {"34155087EWC0": "20", "W6459076XYG1": "24", "00MEU018XYG1": "25 / 24"}
    dlg = UnmatchedReviewDialog([MissEntry(s, "ref", tmp_path / "165550.312377.c.866763794.jpeg") for s in nos for _ in range(9)], {},
                                title_of=lambda s: wafer_title(s, nos[s]))
    try:
        dlg.resize(1280, 800)
        dlg.show()
        QTest.qWait(100)
        assert dlg.fail_list.verticalScrollBar().maximum() > 0
        assert dlg.fail_list.horizontalScrollBar().maximum() == 0
    finally:
        dlg.close()
        dlg.deleteLater()


def test_names_are_read_once_per_run(styled_qapp, win, tmp_path, monkeypatch):    # noqa: F811
    """Overkill 이 폴더를 읽으며 기억을 비운 뒤 [웨이퍼 빼기] 를 누르면 화면 스레드가 모든 웨이퍼를 다시 읽었다."""
    from aoi_verification.app.models.slot import ScanResult, Slot
    win._shown_nos = {}
    win._scan = ScanResult(slots={f"W{i}": Slot(f"W{i}", ref_dir=camtek(tmp_path, f"W{i}", "", i)) for i in range(1, 6)},
                           ref_only=[], val_only=[])
    win._slot_meta_ref = win._slot_meta_val = {}
    want = win._wafer_names()
    clear_caches()
    monkeypatch.setattr(lot_info, "read_active_slot", lambda d: pytest.fail("다시 읽는다"))
    win._scan.drop("W2")
    assert win._wafer_names() == want and want["W2"] == "W2(#2)"


def test_mismatch_sheet_is_wide_enough():
    openpyxl = pytest.importorskip("openpyxl")
    from types import SimpleNamespace
    from aoi_verification.app.workers.exporter import ExcelExporter
    for names, wide in (({KLA: "34155087EWC0(#20)"}, True), ({KLA: "W1"}, False)):
        wb = openpyxl.Workbook()
        ExcelExporter._write_slot_mismatch_sheet(
            SimpleNamespace(_result=FinalResult("single", "A", "B", slot_only_ref=[KLA], names=names), _sheet_suffix=""), wb)
        w = wb[wb.sheetnames[-1]].column_dimensions
        assert (w["B"].width > 20) is wide and w["A"].width == 15


def test_same_wafer_folders_on_the_red_line(tmp_path):
    pytest.importorskip("PyQt6.QtWidgets")
    from aoi_verification.app.ui.widgets import threshold_preview_dialog as T
    camtek(tmp_path / "LOT", "W6", "W6", 6)
    camtek(tmp_path / "LOT", "W6 재검", "W6", 6)
    assert [n for _d, _o, n in T.named_no_flt(tmp_path / "LOT")] == ["W6(#6)", "W6(#6) · W6 재검"]


def listed_kla(tmp_path, name, wid, no, have):
    """목록에 사진 8장이 적힌 KLA 폴더 — ``have`` 장만 와 있다."""
    from .test_reread_flow import real_photos
    d = tmp_path / "ref" / name
    d.mkdir(parents=True)
    names = [f"{name[-2:]}_{i}.jpg" for i in range(1, 9)]
    rows = "".join(f"TiffFileName {n};\nDefectList\n 1 1 1 1 1 0 0;\n" for n in names)
    (d / "x.001").write_text(f'WaferID "{wid}";\nSlot {no};\nDiePitch 1 1;\n{rows}EndOfFile;\n', encoding="utf-8")
    real_photos([d / n for n in names[:have]])
    return [d / n for n in names[have:]]


def test_empty_kla_folder_is_named_by_wafer_after_its_photos_arrive(styled_qapp, win, tmp_path):    # noqa: F811
    """Defect 추출 — 빠졌던 KLA 폴더가 [다시 확인] 으로 오면 선별 화면과 엑셀도 처음 읽은 웨이퍼처럼 WaferID 로 부른다."""
    from .test_reread_flow import real_photos
    from .test_wafer_gaps import go, settle

    listed_kla(tmp_path, KLA, "34155087EWC0", 20, 8)
    late = listed_kla(tmp_path, "2026-09-24-19-12_21", "34155086EWF1", 21, 0)
    (tmp_path / "val").mkdir()
    page, bar = go(styled_qapp, win, tmp_path, extract=True)
    assert "34155086EWF1(#21)" in bar.label.full_text()
    real_photos(late)
    bar.btn_recheck.click()
    settle(styled_qapp, win)
    assert set(win._scan.slots) == {"34155087EWC0", "34155086EWF1"} and page._total_count() == 16
    assert page._slot_numbers["34155086EWF1"] == "21" and win._kla_folders["34155086EWF1"] == "2026-09-24-19-12_21"
    assert {it.slot for it in page.get_state().queue} == {"34155087EWC0", "34155086EWF1"} and bar.isHidden()
    win._on_gap_drop()                                            # 하나도 모자라지 않다 — 뺄 것이 없다
    win._run_gap_survey(False)
    settle(styled_qapp, win)
    assert bar.isHidden()


def test_late_folder_of_a_dropped_wafer_keeps_its_own_name(styled_qapp, win, tmp_path):    # noqa: F811
    """같은 웨이퍼를 두 번 찍은 LOT — 하나를 뺀 뒤 다른 하나에 사진이 오면 그 이름을 물려받아, [다시 넣기] 가 덮어썼다."""
    from .test_reread_flow import real_photos
    from .test_wafer_gaps import go, settle
    a, b = "2026-09-24-19-02_20", "2026-09-25-08-00_20"
    listed_kla(tmp_path, a, "34155087EWC0", 20, 4)
    late = listed_kla(tmp_path, b, "34155087EWC0", 20, 0)
    listed_kla(tmp_path, "2026-09-24-19-12_21", "34155086EWF1", 21, 8)
    (tmp_path / "val").mkdir()
    page, bar = go(styled_qapp, win, tmp_path, extract=True)
    line = bar.label.full_text()
    assert line.count("34155087EWC0(#20)") == 2 and b in line, "두 폴더를 가를 수 있게"
    win._scan.drop("34155087EWC0")
    page.drop_slots(["34155087EWC0"])
    real_photos(late)
    bar.btn_recheck.click()
    settle(styled_qapp, win)
    assert b in win._scan.slots and "34155087EWC0" not in win._scan.slots
    win._scan.undrop("34155087EWC0")
    page.undrop_slots(["34155087EWC0"])
    assert {n: len(x.ref_images) for n, x in win._scan.slots.items()} == {"34155087EWC0": 4, b: 8, "34155086EWF1": 8}


def test_a_dropped_empty_folder_is_called_the_same_everywhere(styled_qapp, win, tmp_path, monkeypatch):    # noqa: F811
    """사진이 없는 KLA 폴더를 뺀 뒤 저장 — 저장 창 요약 · 엑셀도 선별 줄과 같은 이름으로.  다시 확인하는 동안에도 이름이 바뀌지 않는다."""
    from .test_wafer_gaps import go, settle
    listed_kla(tmp_path, KLA, "34155087EWC0", 20, 0)
    listed_kla(tmp_path, "2026-09-24-19-12_21", "34155086EWF1", 21, 8)
    (tmp_path / "val").mkdir()
    page, bar = go(styled_qapp, win, tmp_path, extract=True)
    bar.btn_recheck.click()
    assert "34155087EWC0(#20)" in bar.label.full_text(), "확인하는 동안"
    settle(styled_qapp, win)
    win._on_gap_drop()
    assert "34155087EWC0(#20)" in bar.dropped.full_text()
    seen = []
    from aoi_verification.app.ui.widgets import save_name_dialog as sn

    class Stop(Exception):
        pass

    def dialog(*a, **k):
        seen.append(k["summary"])
        raise Stop
    monkeypatch.setattr(sn, "SaveNameDialog", dialog)
    with pytest.raises(Stop):
        win._finish_extract({"34155086EWF1": list(win._scan.slots["34155086EWF1"].ref_images)})
    assert "34155087EWC0(#20)" in seen[0] and KLA not in seen[0]


def test_a_name_read_while_the_server_is_down_is_not_kept(styled_qapp, win, tmp_path, monkeypatch):    # noqa: F811
    from aoi_verification.app.coords.ini_text import note_read_failure
    from aoi_verification.app.models import time_machine as TM
    from aoi_verification.app.models.slot import ScanResult, Slot
    from aoi_verification.app.ui import main_window as MW
    from aoi_verification.app.ui.widgets.time_machine_dialog import TimeMachineDialog
    d = camtek(tmp_path, "W3", "W3", 3)
    down = [True]

    def flaky(real, empty):
        def read(*a, **k):
            if down[0]:
                note_read_failure(OSError(5, "끊김"))
                return empty
            return real(*a, **k)
        return read
    monkeypatch.setattr(MW, "slot_numbers_of", flaky(MW.slot_numbers_of, {}))
    monkeypatch.setattr(TM, "wafer_shown", flaky(TM.wafer_shown, "W3"))
    win._shown_nos = {}
    win._scan = ScanResult(slots={"W3": Slot("W3", ref_dir=d)}, ref_only=[], val_only=[])
    win._slot_meta_ref = win._slot_meta_val = {}
    dlg = TimeMachineDialog()
    try:
        assert win._wafer_names()["W3"] == "W3" and dlg._shown_name(d) == "W3"
        down[0] = False
        assert win._wafer_names()["W3"] == "W3(#3)" and dlg._shown_name(d) == "W3(#3)"
    finally:
        dlg.deleteLater()


def test_the_check_mark_does_not_cover_the_name(styled_qapp):
    """고른 타일의 ✓ 가 이름 끝 ``)`` 를 가렸다 — 가장 좁은 타일에서도 이름이 온전하고 ✓ 왼쪽에 있다(따로 검토 2026-12-31)."""
    from PyQt6.QtTest import QTest
    from aoi_verification.app.ui.widgets import slot_select_dialog as ssd
    titles = {"34155087EWC0": "34155087EWC0(#20)", "W6459076XYG1": "W6459076XYG1(#24)", "a": "GX57527979(#6)", "b": "W1"}
    dlg = ssd.SlotSelectDialog(list(titles), preselected=list(titles), titles=titles)
    try:
        dlg.show()
        QTest.qWait(50)
        for tile in dlg._tiles.values():
            tile.resize(ssd._TILE_MIN_W, tile.height())
            assert tile.text() == tile.display
            assert 10 + tile.fontMetrics().horizontalAdvance(tile.text()) <= tile._badge.x()
    finally:
        dlg.close()
        dlg.deleteLater()


def test_time_machine_steps_carry_their_names(tmp_path):
    """다른 화면이 기억을 비운 뒤 웨이퍼를 바꾸면 Step 마다 이름을 다시 읽었다 — 준비하는 일꾼이 읽어 표에 담는다."""
    from aoi_verification.app.models import time_machine as TM
    for k in (1, 2):
        d = camtek(tmp_path / f"{k}. S{k}", "S3RNW098XMC5", "S3RNW098XMC5", 3)
        (d / "a.jpg").unlink()
        (d / f"R_X_LIVE_S{k}_NMT_S3RNW098XMC5_2_0_6112.7_31800.4_Bump.jpg").write_bytes(b"")
    units = TM.units_of_lot(tmp_path)
    sess = TM.prepare(units[0], units[0].wafer_dirs[0], units)
    clear_caches()
    step = next(s for s in TM.locate(sess, sess.photos[0]).steps if not s.is_target)
    assert step.wafer_names == ["S3RNW098XMC5(#3)"]


def test_time_machine_screen_reads_names_from_one_place():
    """화면이 이름을 읽는 자리는 `_shown_name` 하나다 — 둘이면 하나는 기억이 비었을 때 그리면서 서버를 읽는다."""
    from aoi_verification.app.ui.widgets import time_machine_dialog as D
    src = Path(D.__file__).read_text(encoding="utf-8")
    assert src.count("TM.wafer_shown(") == 1 and "TM.wafer_label(" not in src
    assert D._no_slot("34155087EWC0(#20)") == "34155087EWC0" == D._no_slot("34155087EWC0")


def test_wafer_map_sheet_names_a_kla_folder_by_wafer():
    from types import SimpleNamespace
    from aoi_verification.app.workers.exporter import ExcelExporter
    r = FinalResult("single", "A", "B", names={KLA: "34155087EWC0(#20)", "W1": "W1(#3)"}, slot_numbers={"W1": "3", "W2": "4"})
    show = lambda *a, **k: ExcelExporter._slot_with_number(SimpleNamespace(_result=r), *a, **k)      # noqa: E731
    assert [show(KLA), show("W1"), show("W2"), show("W9")] == ["34155087EWC0\n(#20)", "W1\n(#3)", "W2\n(#4)", "W9"]
    assert show("LOT/W1", shown="W1") == "W1"
