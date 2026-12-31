"""엑셀 인쇄 · PDF — 모든 열이 한 장 폭에 든다(2026-12-31).

폭을 정하지 않아 Scan 열이 뒤쪽 장으로 갈라졌다(18줄이 14장 → 4장, LibreOffice 로 잰 값).
여기서는 엑셀이 읽는 인쇄 설정과, 화면에서 보는 것(열 폭 · 줄 높이 · 머리 고정)이 그대로인지를 본다.
"""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

pytest.importorskip("PyQt6.QtWidgets")
pytest.importorskip("openpyxl")
from openpyxl import Workbook, load_workbook                             # noqa: E402
from openpyxl.utils import get_column_letter                             # noqa: E402

from aoi_verification.app import i18n                                    # noqa: E402
from aoi_verification.app.models.result import extract_result            # noqa: E402
from aoi_verification.app.workers import exporter as ex                  # noqa: E402

sys.path.insert(0, str(Path(__file__).parent))
import test_excel_miss_word as mw                                        # noqa: E402

K = i18n.KO


def _one_page_wide(ws, titles):
    assert ws.sheet_properties.pageSetUpPr.fitToPage, ws.title
    # 0 을 적지 않으면 엑셀은 1 로 읽어 전부를 한 장에 줄인다.
    assert (ws.page_setup.fitToWidth, ws.page_setup.fitToHeight) == (1, 0), ws.title
    assert int(ws.page_setup.paperSize) == 9, ws.title
    assert (ws.print_title_rows or "").replace("$", "") == titles, ws.title


def _png(_data, _px):
    import io
    from PIL import Image
    b = io.BytesIO()
    Image.new("RGB", (20, 20)).save(b, "PNG")
    return b.getvalue()


def test_every_sheet_with_photos_is_one_page_wide(qapp, isolated_cache, tmp_path):
    legs = [mw._result(tmp_path, "4", "v4"), mw._result(tmp_path, "5", "v5")]
    for res in legs:
        res.slot_images = {"W75483": ([m.ref_path for m in res.matches], [])}
    one = load_workbook(mw._save(tmp_path, legs[0], "one.xlsx", map_renderer=_png))
    assert one.sheetnames == [K.SHEET_UNMATCHED, "one", K.WAFER_MAP_SHEET]
    for ws in one:
        _one_page_wide(ws, "1:1" if ws.title == K.WAFER_MAP_SHEET else "1:2")
    many = load_workbook(mw._save(tmp_path, legs[0], "many.xlsx", legs=legs, map_renderer=_png))
    assert len(many.sheetnames) == 5
    for ws in many:
        _one_page_wide(ws, "1:2" if ws.title in ("4", "5") else "1:1")


@pytest.mark.parametrize("layout", ["single", "sheets", "columns"])
def test_extract_sheets_are_one_page_wide(qapp, isolated_cache, tmp_path, layout):
    ps = [mw._live(tmp_path / "w", c, 2) for c in (1, 2, 3)]
    wb = load_workbook(mw._save(tmp_path, extract_result("3", {"S1": ps}), recipe_layout=layout))
    for ws in wb:
        _one_page_wide(ws, "1:2")


def test_paper_turns_only_for_very_wide_sheets():
    """기준 · 검증 · Scan 둘은 세로, Recipe 를 나란히 둔 넓은 시트는 가로."""
    def sheet(photo_cols):
        ws = Workbook().active
        for i, w in enumerate([4.5, 15] + [31.8] * photo_cols, start=1):
            ws.column_dimensions[get_column_letter(i)].width = w
        ex.fit_print_width(ws, "1:2")
        return ws.page_setup.orientation
    assert [sheet(n) for n in (2, 4, 6)] == ["portrait", "portrait", "landscape"]


def test_what_you_see_on_screen_does_not_change(qapp, isolated_cache, tmp_path, monkeypatch):
    def look(name):
        ws = load_workbook(mw._save(tmp_path, mw._result(tmp_path), name))["x"]
        return ({c: d.width for c, d in ws.column_dimensions.items()},
                {r: d.height for r, d in ws.row_dimensions.items()}, ws.freeze_panes,
                [(i.anchor._from.row, i.anchor._from.colOff, i.width, i.height) for i in ws._images])
    (tmp_path / "a").mkdir(), (tmp_path / "b").mkdir()
    after = look("a/x.xlsx")
    monkeypatch.setattr(ex, "fit_print_width", lambda ws, rows: None)
    assert look("b/x.xlsx") == after
