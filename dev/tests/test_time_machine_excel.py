"""Defect 타임머신 엑셀 — 담은 결함만 '사진 대조' 시트에, Step 머리 · 상태 · 파일명 링크, 거리는 적지 않는다."""
from __future__ import annotations

import pytest

openpyxl = pytest.importorskip("openpyxl")
pytest.importorskip("PIL")
pytest.importorskip("PyQt6.QtCore")

from PIL import Image  # noqa: E402

from aoi_verification.app import i18n  # noqa: E402
from aoi_verification.app.workers import time_machine_excel as TX  # noqa: E402

KO = i18n.KO


def _jpg(path, color):
    path.parent.mkdir(parents=True, exist_ok=True)
    Image.new("RGB", (64, 48), color).save(path)
    return path


def _sheet(tmp_path):
    a = _jpg(tmp_path / "a" / "base_1.jpg", "red")
    b = _jpg(tmp_path / "b" / "pids_1.jpg", "blue")
    rows = [TX.Row("W01", 3, 5, 6112.7, 31800.4,
                   (TX.Cell(a, KO.TM_EXCEL_ST_BASE), TX.Cell(b, KO.TM_EXCEL_ST_MATCH),
                    TX.Cell(None, KO.TM_EXCEL_ST_NONE))),
            TX.Row("W01", 4, 5, None, None,
                   (TX.Cell(a, KO.TM_EXCEL_ST_BASE), TX.Cell(None, KO.TM_EXCEL_ST_NONE),
                    TX.Cell(b, KO.TM_EXCEL_ST_PICKED)))]
    return TX.Sheet("LOT · W01 · 1. RDL4", [("1. RDL4", True), ("2. PIDS3", False), ("3. RDL5", False)], rows), a, b


def test_sheet_layout_status_and_links(tmp_path):
    from openpyxl import load_workbook
    sheet, a, b = _sheet(tmp_path)
    seen = []
    dst = TX.write_sheet(sheet, tmp_path / "out" / "tm.xlsx", progress=lambda d, t, m: seen.append((d, t)))
    ws = load_workbook(dst)[KO.TM_EXCEL_SHEET]
    assert ws["B2"].value == KO.TM_BASE_BADGE + " 1. RDL4"
    assert ws["B2"].fill.fgColor.rgb.endswith(TX.HEAD_BASE)
    assert ws["C2"].value == "2. PIDS3" and ws["C2"].fill.fgColor.rgb.endswith(TX.HEAD_OTHER)
    # 결함 하나 = 5줄: No · 사진 · 상태 · 파일명 · 빈 줄
    assert ws["A3"].value == KO.TM_EXCEL_NO_FMT.format(k=1)
    assert ws["A8"].value == KO.TM_EXCEL_NO_FMT.format(k=2)
    assert "die (3, 5)" in ws["A4"].value
    assert [ws.cell(5, c).value for c in (2, 3, 4)] == [KO.TM_EXCEL_ST_BASE, KO.TM_EXCEL_ST_MATCH, KO.TM_EXCEL_ST_NONE]
    assert ws["C6"].value == b.name and ws["C6"].hyperlink.target == str(b)
    assert ws["D6"].value is None
    assert ws["D11"].value == b.name                       # 2번 결함의 고른 후보
    assert len(ws._images) == 4
    assert seen[-1] == (4, 4)
    # 거리는 적지 않는다 — µm 가 어느 칸에도 없다
    assert not any("µm" in str(c.value) for row in ws.iter_rows() for c in row if c.value is not None)


def test_stop_writes_nothing(tmp_path):
    sheet, _, _ = _sheet(tmp_path)
    dst = tmp_path / "out" / "stop.xlsx"
    with pytest.raises(InterruptedError):
        TX.write_sheet(sheet, dst, stop=lambda: True)
    assert not dst.exists()


def test_uncertain_number_gets_a_warning_line(tmp_path):
    """번호가 확실하지 않은 웨이퍼는 A 열에 다른 결과 엑셀과 같은 ⚠ 줄이 함께 적힌다."""
    from aoi_verification.app.coords.single_info import number_warn_line

    warn = number_warn_line("no_table")
    assert warn.startswith("⚠ ")
    sheet = TX.Sheet("t", [("1. A", True)], [TX.Row("W01", 3, 5, 1.0, 2.0, (TX.Cell(None, "x"),), warn)])
    ws = openpyxl.load_workbook(TX.write_sheet(sheet, tmp_path / "w.xlsx")).active
    assert ws["A4"].value.split("\n") == ["W01", "die (3, 5)", warn, "x 1 · y 2"]


def test_print_is_one_page_wide_but_as_long_as_needed(tmp_path):
    """담은 결함이 많아도 한 장에 줄이지 않는다 — 길이를 안 적으면 엑셀은 1장으로 읽는다."""
    sheet = _sheet(tmp_path)[0]
    sheet.rows = sheet.rows * 3
    ws = openpyxl.load_workbook(TX.write_sheet(sheet, tmp_path / "p.xlsx")).active
    assert (ws.page_setup.fitToWidth, ws.page_setup.fitToHeight) == (1, 0)
    assert ws.print_title_rows.replace("$", "") == "1:2"
    # 쪽은 결함 묶음(5줄) 사이에서만 나눈다 — 사진과 파일 이름이 갈라지지 않게.
    assert [b.id for b in ws.row_breaks.brk] == [12, 22]
