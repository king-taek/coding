"""타임머신 검증 — 판정 · LOT 순회 · 엑셀(합성 트리, 채점은 이름표로 대신한다)."""
from __future__ import annotations

from pathlib import Path

import pytest

from aoi_verification.app.coords.models import DefectCoord
from aoi_verification.app.models import time_machine as TM
from aoi_verification.app.models import tm_verify as V

WID = "S3RNW098XMC5"


def _dc(col, row, x, y):
    return DefectCoord(col=col, row=row, x=x, y=y, source="camtek_live")


def _photo(d: Path, name: str) -> Path:
    d.mkdir(parents=True, exist_ok=True)
    p = d / name
    p.write_bytes(b"")
    return p


def test_judge_flags_only_the_two_disagreements():
    assert V.judge(V.TM_NONE, None, 0.80, 0.55, 0.55) == V.FLAG_MISSED
    assert V.judge(V.TM_NONE, None, 0.30, 0.55, 0.55) == ""
    assert V.judge(V.TM_MATCHED, 0.20, 0.90, 0.55, 0.55) == V.FLAG_LOWSIM
    assert V.judge(V.TM_MATCHED, 0.70, 0.90, 0.55, 0.55) == ""
    assert V.judge(V.TM_NO_COORD, None, 0.99, 0.55, 0.55) == ""     # 좌표를 못 읽으면 타임머신이 판단하지 못한다


class _NameScorer:
    """점수 = 이름 끝 숫자/100 (``x_70.jpg`` → 0.70) — cv2 없이 판정 배선만 본다."""

    def __init__(self, workers, stop=None):
        self._stop = stop or (lambda: False)

    def stopped(self):
        return self._stop()

    def close(self):
        pass

    def forget(self, paths):
        pass

    def score_all(self, base, pool):
        return {p: int(p.stem.rsplit("_", 1)[1]) / 100 for p in pool}


def _tree(tmp_path, monkeypatch):
    lot = tmp_path / "고객" / "디바이스" / "3. LOTA (TSC)"
    _photo(lot / "1. RDL4" / WID, "base_a.jpg")           # 짝이 있는데 닮지 않음 → lowsim
    _photo(lot / "1. RDL4" / WID, "base_b.jpg")           # 짝이 없는데 닮은 사진이 있음 → missed
    _photo(lot / "2. PIDS3" / WID, "mate_10.jpg")
    _photo(lot / "2. PIDS3" / WID, "twin_90.jpg")
    table = {"base_a.jpg": _dc(1, 1, 100.0, 100.0), "base_b.jpg": _dc(5, 5, 100.0, 100.0),
             "mate_10.jpg": _dc(1, 1, 105.0, 100.0), "twin_90.jpg": _dc(9, 9, 100.0, 100.0)}
    monkeypatch.setattr(TM, "_resolve_batch", lambda paths, progress=None: {p: table.get(p.name) for p in paths})
    monkeypatch.setattr(V, "_Scorer", _NameScorer)
    return lot


def test_verify_lot_finds_both_kinds(tmp_path, monkeypatch):
    lot = _tree(tmp_path, monkeypatch)
    rep = V.verify_lots([lot], high=0.55, low=0.55)
    by = {r.base_photo.name: r for r in rep.rows}
    assert set(by) == {"base_a.jpg", "base_b.jpg"} and not rep.errors
    a, b = by["base_a.jpg"], by["base_b.jpg"]
    assert (a.tm_state, a.flag, a.tm_photo.name) == (V.TM_MATCHED, V.FLAG_LOWSIM, "mate_10.jpg")
    assert a.best_photo.name == "twin_90.jpg" and a.best_sim == pytest.approx(0.9)
    assert (b.tm_state, b.flag) == (V.TM_NONE, V.FLAG_MISSED)


def test_verify_lot_with_one_step_reports_why(tmp_path, monkeypatch):
    lot = tmp_path / "고객" / "디바이스" / "3. LOTA (TSC)"
    _photo(lot / "1. RDL4" / WID, "a_10.jpg")
    rep = V.verify_lots([lot], high=0.5, low=0.5)
    assert not rep.rows and rep.errors


def test_report_has_three_sheets_and_no_info_columns(tmp_path, monkeypatch):
    openpyxl = pytest.importorskip("openpyxl")
    lot = _tree(tmp_path, monkeypatch)
    rep = V.verify_lots([lot], high=0.55, low=0.55)
    out = V.write_report(rep, tmp_path / "o.xlsx")
    wb = openpyxl.load_workbook(out)
    assert wb.sheetnames == ["요약", "의심", "전체"]
    assert wb["의심"].max_row == 3 and wb["전체"].max_row == 3
    assert not wb["의심"]._images and "내 판정" in [c.value for c in wb["의심"][1]]
    heads = [c.value for c in wb["전체"][1]]
    assert not {"type", "classify", "Defect Event"} & {str(h).lower() for h in heads}


def test_dialog_opens_with_the_three_default_lots(styled_qapp):
    pytest.importorskip("PyQt6.QtWidgets")
    from aoi_verification.app.ui.widgets.tm_verify_dialog import DEFAULT_LOTS, TimeMachineVerifyDialog
    dlg = TimeMachineVerifyDialog()
    assert dlg.edit.toPlainText().splitlines() == list(DEFAULT_LOTS) and len(DEFAULT_LOTS) == 3
    assert dlg.high.value() == pytest.approx(0.70) and dlg.low.value() == pytest.approx(0.40)


def test_flagged_order_and_subject(tmp_path, monkeypatch):
    lot = _tree(tmp_path, monkeypatch)
    rep = V.verify_lots([lot], high=0.55, low=0.55)
    fl = V.flagged(rep)
    assert [r.flag for r in fl] == [V.FLAG_MISSED, V.FLAG_LOWSIM]            # 놓침 먼저
    assert fl[0].subject.name == "twin_90.jpg" and fl[1].subject.name == "mate_10.jpg"
    fl[0].answer = V.ANS_MATCH
    openpyxl = pytest.importorskip("openpyxl")
    wb = openpyxl.load_workbook(V.write_report(rep, tmp_path / "a.xlsx"))
    col = [c.value for c in wb["의심"][1]].index("내 판정")
    assert [r[col].value for r in list(wb["의심"].iter_rows(min_row=2))] == ["매치", None]


def test_stop_mid_scoring_leaves_no_partial_row(tmp_path, monkeypatch):
    lot = _tree(tmp_path, monkeypatch)
    flag = {"stop": False}

    class _Stopping(_NameScorer):
        def score_all(self, base, pool):
            flag["stop"] = True                      # 채점 도중 멈춤이 눌렸다
            return super().score_all(base, pool)
    monkeypatch.setattr(V, "_Scorer", _Stopping)
    rep = V.verify_lots([lot], high=0.55, low=0.55, stop=lambda: flag["stop"])
    assert rep.rows == []
