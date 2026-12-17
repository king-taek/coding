"""Defect 타임머신 — 폴더 구조 · 웨이퍼 ID 짝 · 후보 고르기 · 보정 적용 조건(순수 로직, 합성 트리)."""
from __future__ import annotations

from pathlib import Path

import pytest

from aoi_verification.app.coords.models import DefectCoord
from aoi_verification.app.models import time_machine as TM

WID = "S3RNW098XMC5"


def _live(step_tag: str, wid: str, col: int, row: int, x: float, y: float, n: int = 0) -> str:
    return f"R_TB500_LIVE_{step_tag}_NMT-PIDS3_{wid}_{col}_{row}_{x}_{y}_Over Sized Bump{n or ''}.jpg"


def _photo(d: Path, name: str) -> Path:
    d.mkdir(parents=True, exist_ok=True)
    p = d / name
    p.write_bytes(b"")
    return p


def _lot(tmp_path: Path, with_gubun: bool = False) -> Path:
    base = tmp_path / "고객" / "디바이스"
    lot = base / "3. TB500.INT846 (S)"
    lot.mkdir(parents=True)
    return lot


# ---------------------------------------------------------------- 폴더 구조
def test_step_pattern():
    assert TM.step_number("1. RDL4") == 1
    assert TM.step_number("2. PIDS3") == 2
    assert TM.step_number("1. RDL4_재리뷰") == 1
    assert TM.step_number(WID) is None
    assert not TM.is_step_name("RDL4")


@pytest.mark.parametrize("gubun", ["after", "before", "none"])
def test_find_context_from_image_wafer_and_step(tmp_path, gubun):
    lot = _lot(tmp_path)
    if gubun == "after":          # LOT \ Step \ 구분 \ 웨이퍼
        wafer = lot / "1. RDL4" / "Scan" / WID
        step = lot / "1. RDL4"
    elif gubun == "before":       # LOT \ 구분 \ Step \ 웨이퍼
        wafer = lot / "Color" / "1. RDL4" / WID
        step = lot / "Color" / "1. RDL4"
    else:
        wafer = lot / "1. RDL4" / WID
        step = lot / "1. RDL4"
    photo = _photo(wafer, "a.jpg")
    for start in (photo, wafer, step):
        ctx = TM.find_context(start)
        assert ctx.step_dir == step
        assert ctx.lot_dir == lot, (gubun, start)


def test_default_scope_lists_other_steps_incl_gubun_level(tmp_path):
    lot = _lot(tmp_path)
    _photo(lot / "1. RDL4" / WID, "a.jpg")
    _photo(lot / "2. PIDS3" / WID, "b.jpg")
    _photo(lot / "Color" / "3. RDL5" / WID, "c.jpg")
    _photo(lot / "1. RDL4_재리뷰" / WID, "d.jpg")
    scope = TM.default_scope(lot / "1. RDL4" / WID / "a.jpg")
    assert [p.name for p in scope] == ["1. RDL4_재리뷰", "2. PIDS3", "3. RDL5"]


def test_folder_kind(tmp_path):
    lot = _lot(tmp_path)
    _photo(lot / "1. RDL4" / WID, "a.jpg")
    assert TM.folder_kind(lot) == "lot"
    assert TM.folder_kind(lot / "1. RDL4") == "step"
    assert TM.folder_kind(lot / "1. RDL4" / WID) == "wafer"
    assert TM.folder_kind(tmp_path / "nothing") == ""
    assert [lbl for lbl, _ in TM.wafer_choices(lot)] == [f"1. RDL4 / {WID}"]


# ---------------------------------------------------------------- 웨이퍼 ID
def test_ids_match_equal_truncated_and_short():
    assert TM.ids_match(WID, " " + WID.lower() + " ")
    assert TM.ids_match("S3RNW098XMC5", "XX_S3RNW098XMC5")        # 짧은 쪽 8자 이상, 안에 든다
    assert not TM.ids_match("S3RNW09", "S3RNW098XMC5")            # 7자 — 안 묶는다
    assert not TM.ids_match("S3RNW098XMC5", "S3RNW098XMC6")
    assert not TM.ids_match("", WID)


def test_pair_wafer_dirs_by_name_header_and_ambiguity(tmp_path):
    a = tmp_path / WID
    b = tmp_path / "2026-08-02-23-09_4"                            # KLA 폴더 — 이름은 시각, 헤더에 ID
    c = tmp_path / ("0_" + WID)                                    # 잘린/붙은 이름
    d = tmp_path / "OTHER000001"
    for x in (a, b, c, d):
        x.mkdir()
    (b / WID).write_text(f'WaferID "{WID}";\n', encoding="utf-8")   # 확장자 없는 정보파일
    got = TM.pair_wafer_dirs([WID], [a, b, c, d])
    assert got == [a, b, c]
    assert TM.pair_wafer_dirs(["ZZZ"], [a, d]) == []


# ---------------------------------------------------------------- 후보
def _dc(col, row, x, y, src="camtek_live"):
    return DefectCoord(col=col, row=row, x=x, y=y, source=src)


def _cells(items):
    out = {}
    for name, c in items:
        out.setdefault((c.col, c.row), []).append((Path(name), c))
    return out


def test_select_candidates_shows_all_within_3tol_sorted():
    t = _dc(2, 0, 1000, 1000)
    cells = _cells([("far.jpg", _dc(2, 0, 1450, 1000)), ("near.jpg", _dc(2, 0, 1100, 1000)),
                    ("neigh.jpg", _dc(3, 1, 1000, 1300)), ("out.jpg", _dc(2, 0, 1700, 1000)),
                    ("wrongdie.jpg", _dc(5, 5, 1000, 1000))])
    got, exact = TM.select_candidates(t, cells, 200.0)
    assert [c.path.name for c in got] == ["near.jpg", "neigh.jpg", "far.jpg"]    # 600 µm 밖 · 다른 die 는 뺀다
    assert not exact                                                               # 100 µm 는 20 µm 밖


def test_two_candidates_within_20um_are_both_listed_and_not_flagged_exact():
    t = _dc(2, 0, 1000, 1000)
    cells = _cells([("a.jpg", _dc(2, 0, 1005, 1000)), ("b.jpg", _dc(2, 0, 1000, 1012))])
    got, exact = TM.select_candidates(t, cells, 200.0)
    assert [c.path.name for c in got] == ["a.jpg", "b.jpg"]      # 매칭 화면 규칙이면 a 한 장만 남는다
    assert not exact


def test_single_candidate_within_20um_is_exact():
    t = _dc(2, 0, 1000, 1000)
    got, exact = TM.select_candidates(t, _cells([("a.jpg", _dc(2, 0, 1005, 1000)),
                                                   ("b.jpg", _dc(2, 0, 1100, 1000))]), 200.0)
    assert exact and len(got) == 2


# ---------------------------------------------------------------- 전체 찾기(Camtek 파일명)
def test_search_camtek_steps_end_to_end(tmp_path):
    lot = _lot(tmp_path)
    tgt = _photo(lot / "1. RDL4" / WID, _live("RDL4", WID, 2, 0, 6112.73, 31800.41))
    _photo(lot / "1. RDL4" / WID, _live("RDL4", WID, 3, 3, 100.0, 100.0))
    _photo(lot / "2. PIDS3" / WID, _live("PIDS3", WID, 2, 0, 6120.0, 31805.0))        # 같은 자리
    _photo(lot / "2. PIDS3" / WID, _live("PIDS3", WID, 5, 5, 100.0, 100.0))
    nocoord = _photo(lot / "2. PIDS3" / WID, "noname.jpg")
    _photo(lot / "3. RDL5" / "OTHER0000001", _live("RDL5", "OTHER0000001", 2, 0, 6112.0, 31800.0))
    res = TM.search(tgt, TM.default_scope(tgt))
    assert [s.number for s in res.steps] == [1, 2, 3]
    assert res.steps[0].is_target
    s2, s3 = res.steps[1], res.steps[2]
    assert s2.candidates[0].dist < 20 and s2.near_exact and s2.n_no_coord == 1
    assert nocoord.exists() and s2.tool == "Camtek" and not s2.warnings
    assert s3.warnings == [TM.W_NO_WAFER] and not s3.candidates


def test_search_extra_folder_same_engine(tmp_path):
    lot = _lot(tmp_path)
    tgt = _photo(lot / "1. RDL4" / WID, _live("RDL4", WID, 2, 0, 6112.73, 31800.41))
    other = tmp_path / "scanresult" / "LOTX"
    _photo(other / WID, _live("SCAN", WID, 2, 0, 6100.0, 31800.0))
    res = TM.search(tgt, TM.build_scope(tgt, [other]))
    assert [s.name for s in res.steps] == ["1. RDL4", "LOTX"]
    assert res.steps[1].candidates[0].dist < 20


# ---------------------------------------------------------------- 보정은 믿을 때만
def _fake_resolver(monkeypatch, table):
    """사진 이름 → 좌표 사전으로 `resolve_batch` 를 대신한다(KLA ↔ Camtek 보정 시험용 합성 좌표)."""
    def fake(paths, progress=None):
        return {p: table.get(p.name) for p in paths}
    monkeypatch.setattr(TM, "_resolve_batch", fake)


def _kla_vs_camtek_tree(tmp_path, monkeypatch, n_pairs):
    lot = _lot(tmp_path)
    kdir = lot / "1. RDL4" / WID
    cdir = lot / "2. PIDS3" / WID
    table = {}
    tgt = _photo(kdir, "k0.jpg")
    table["k0.jpg"] = _dc(2, 1, 500.0, 600.0, "kla")
    _photo(cdir, "c0.jpg")
    table["c0.jpg"] = _dc(2, 1, 587.0, 509.0, "camtek_live")           # Camtek − KLA = (87, −91)
    for i in range(1, n_pairs):                                       # 같은 어긋남을 공유하는 쌍들
        x, y = 100.0 + 2500 * i, 200.0 + 2300 * (i % 4)
        _photo(kdir, f"k{i}.jpg")
        _photo(cdir, f"c{i}.jpg")
        table[f"k{i}.jpg"] = _dc(2 + i % 3, 1, x, y, "kla")
        table[f"c{i}.jpg"] = _dc(2 + i % 3, 1, x + 87, y - 91, "camtek_live")
    _fake_resolver(monkeypatch, table)
    return tgt, lot


def test_offset_applied_only_when_confident(tmp_path, monkeypatch):
    tgt, lot = _kla_vs_camtek_tree(tmp_path, monkeypatch, n_pairs=14)
    res = TM.search(tgt, TM.default_scope(tgt), tol=60.0)
    s = res.steps[1]
    assert s.offset_applied and s.offset_confident
    assert s.offset == pytest.approx((87.0, -91.0), abs=3)
    assert s.candidates and s.candidates[0].path.name == "c0.jpg" and s.candidates[0].dist < 20
    assert TM.W_NO_OFFSET not in s.warnings


def test_offset_zero_and_warning_when_not_confident(tmp_path, monkeypatch):
    tgt, lot = _kla_vs_camtek_tree(tmp_path, monkeypatch, n_pairs=3)     # 근거 부족(지지 8 미만)
    res = TM.search(tgt, TM.default_scope(tgt), tol=60.0)
    s = res.steps[1]
    assert not s.offset_applied and s.offset == (0.0, 0.0) and not s.offset_confident
    assert TM.W_NO_OFFSET in s.warnings
    # 보정 없이 찾았으니 어긋남 126 µm 짜리 짝은 3×tol(180) 안에는 든다
    assert s.candidates and s.candidates[0].dist == pytest.approx(125.8, abs=1)


def test_same_tool_needs_no_offset(tmp_path, monkeypatch):
    lot = _lot(tmp_path)
    tgt = _photo(lot / "1. RDL4" / WID, "a.jpg")
    _photo(lot / "2. PIDS3" / WID, "b.jpg")
    _fake_resolver(monkeypatch, {"a.jpg": _dc(1, 1, 10.0, 10.0), "b.jpg": _dc(1, 1, 12.0, 10.0)})
    s = TM.search(tgt, TM.default_scope(tgt)).steps[1]
    assert s.offset_confident and not s.offset_applied and not s.warnings
