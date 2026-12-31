"""엑셀의 짝 없는 줄 — 정보 칸 맨 위에 '매치 없음' 과 누구의 사진인지(2026-12-31).

그 칸은 상대 장비의 열이라 파일명부터 적으면 그 장비가 잡은 것으로 읽혔고, '매치 없음' 은 인쇄 · PDF 에
안 나오는 메모에만 있었다.  이전 결과 엑셀을 기준으로 다시 넣을 때 이 칸의 첫 줄을 파일 이름으로 읽으므로,
옛 엑셀과 새 엑셀이 같은 이름 · 같은 좌표로 풀리는지도 본다.
"""
from __future__ import annotations

import pytest

pytest.importorskip("PyQt6.QtWidgets")
pytest.importorskip("openpyxl")
from openpyxl import load_workbook                                       # noqa: E402
from PIL import Image                                                    # noqa: E402

from aoi_verification.app import coords, i18n                            # noqa: E402
from aoi_verification.app.models.result import (FinalResult, MatchResult,  # noqa: E402
                                                MissEntry, extract_result)
from aoi_verification.app.utils import excel_ref                         # noqa: E402
from aoi_verification.app.workers import exporter as ex                  # noqa: E402

K = i18n.KO


def _live(folder, col, row, tag="Bump"):
    folder.mkdir(parents=True, exist_ok=True)
    p = folder / f"AOI_RDL4_W75483_{col}_{row}_{1000 + col}_{2000 + row}_{tag}.jpg"
    Image.new("RGB", (60, 40), (30, 90, 160)).save(p)
    return p


def _result(tmp_path, val_machine="23", tag="val"):
    r, v = tmp_path / "ref", tmp_path / tag
    a, b, plain = _live(r, 5, 4), _live(r, 2, 3), r / "좌표없음.jpg"
    Image.new("RGB", (60, 40)).save(plain)
    va, vonly = _live(v, 5, 4, "Dent"), _live(v, 9, 8, "Dent")
    return FinalResult(
        mode="cross", ref_machine="17", val_machine=val_machine,
        matches=[MatchResult(slot="W75483", ref_path=a, val_path=va, score=.9)],
        unmatched_refs=[MissEntry(slot="W75483", side="ref", path=b),
                        MissEntry(slot="W75483", side="ref", path=plain),
                        MissEntry(slot="W75483", side="val", path=vonly)])


def _save(tmp_path, result, name="out.xlsx", **kw):
    dst = tmp_path / name
    ex.ExcelExporter(result, dst_path=dst, template_path=tmp_path / "none.xlsx", **kw).run()
    return dst


def _heads(ws):
    """{열+파일명: [첫 줄, 둘째 줄]} — '매치 없음' 으로 시작하는 칸만."""
    out = {}
    for r in ws.iter_rows(min_row=3, max_col=4):
        for c in r[2:]:
            lines = str(c.value or "").split("\n")
            if lines[0] == K.EXCEL_NO_MATCH:
                out[c.column_letter + lines[2]] = lines[1]
    return out


def test_no_match_word_sits_on_top_in_both_sheets(qapp, isolated_cache, tmp_path):
    wb = load_workbook(_save(tmp_path, _result(tmp_path)))
    want = {"DAOI_RDL4_W75483_2_3_1002_2003_Bump.jpg": K.EXCEL_INFO_OF_REF,
            "D좌표없음.jpg": K.EXCEL_INFO_OF_REF,
            "CAOI_RDL4_W75483_9_8_1009_2008_Dent.jpg": K.EXCEL_INFO_OF_VAL}
    for title in (K.SHEET_UNMATCHED, "out"):
        assert _heads(wb[title]) == want, title
    # 매치된 줄에는 적지 않는다.
    assert K.EXCEL_NO_MATCH not in str(wb["out"]["D3"].value)


def test_every_val_machine_sheet_has_the_word(qapp, isolated_cache, tmp_path):
    legs = [_result(tmp_path, "4", "v4"), _result(tmp_path, "5", "v5")]
    wb = load_workbook(_save(tmp_path, legs[0], legs=legs))
    assert len(_heads(wb["4"])) == len(_heads(wb["5"])) == 3


def test_extract_has_no_such_word(qapp, isolated_cache, tmp_path):
    """추출은 매칭을 하지 않았다 — 정보 칸은 예전처럼 파일명부터다."""
    p = _live(tmp_path / "w", 1, 2)
    ws = load_workbook(_save(tmp_path, extract_result("3", {"S1": [p]}))).worksheets[0]
    assert str(ws["D3"].value).split("\n")[0] == p.name


def _unpacked(xlsx):
    ref = excel_ref.load_excel_ref(xlsx)
    names = sorted(p.relative_to(ref.root).as_posix() for p in ref.root.glob("*/*.jpg"))
    return names, {n: coords.resolve(ref.root / n) for n in names}, (
        ref.photos, ref.slots, ref.with_coord, ref.machine, ref.skipped)


@pytest.mark.parametrize("multi", [False, True])
def test_old_and_new_excel_read_back_the_same(qapp, isolated_cache, tmp_path, monkeypatch, multi):
    """옛 엑셀(머리 두 줄 없음)과 새 엑셀을 기준으로 다시 넣으면 이름 · 좌표 · 장수가 같다."""
    res = _result(tmp_path, "4", "v4")
    # 검증 장비 둘 — 첫 장비에서 짝을 찾은 사진(b)이 둘째 장비에서는 짝이 없다(같은 이름으로 읽혀야 한 장이다).
    kw = {"legs": [res, _result(tmp_path, "5", "v5")]} if multi else {}
    if multi:
        lost = kw["legs"][1].matches.pop()
        kw["legs"][1].unmatched_refs.append(MissEntry(slot="W75483", side="ref", path=lost.ref_path))
    new = _save(tmp_path, res, "new.xlsx", **kw)
    real = ex.ExcelExporter._write_info_cell
    monkeypatch.setattr(ex.ExcelExporter, "_write_info_cell",
                        lambda *a, head=(), **k: real(*a, **k))
    old = _save(tmp_path, res, "old.xlsx", **kw)
    assert not _heads(load_workbook(old).worksheets[-1]) and _heads(load_workbook(new).worksheets[-1])
    assert _unpacked(old) == _unpacked(new)
    names, xy, info = _unpacked(new)
    assert names == ["W75483/AOI_RDL4_W75483_2_3_1002_2003_Bump.jpg",
                     "W75483/AOI_RDL4_W75483_5_4_1005_2004_Bump.jpg", "W75483/좌표없음.jpg"]
    assert (xy[names[0]].col, xy[names[0]].row, xy[names[0]].x) == (2, 3, 1002.0)
    assert info[0] == 3


def test_reader_skips_whatever_word_is_on_top(qapp, isolated_cache, tmp_path, monkeypatch):
    """맨 위 낱말이 바뀌어도(예: '비교 못 함') 파일 이름으로 읽지 않는다."""
    monkeypatch.setattr(ex.ExcelExporter, "_miss_word", staticmethod(lambda u: "비교 못 함"))
    names, _xy, _info = _unpacked(_save(tmp_path, _result(tmp_path)))
    assert len(names) == 3 and not [n for n in names if "비교" in n or "사진_" in n]
