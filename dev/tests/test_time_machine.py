"""Defect 타임머신 — 폴더 구조 · 웨이퍼 ID 짝 · 후보 고르기 · 보정 적용 조건(순수 로직, 합성 트리)."""
from __future__ import annotations

import errno
import os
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
def test_open_from_photo_wafer_step_and_lot_lands_on_the_same_lot(tmp_path, gubun):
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
    _photo(lot / "2. PIDS3" / WID, "b.jpg")
    for start in (photo, wafer, step, lot):
        op = TM.open_path(start)
        assert op.kind == "lot" and op.lot == lot, (gubun, start)
        assert op.base.step_dir == step and op.wafer == wafer
        assert op.corrected == (start != lot)
    assert TM.open_path(photo).photo == photo


def test_numbered_gubun_under_a_step_is_one_step_not_two(tmp_path):
    """`3. FVI\1. OR` · `3. FVI\2. (재리뷰)` — 예전에는 `1. OR` 을 Step 으로 보아 FVI 가 둘로 갈렸다."""
    lot = _lot(tmp_path)
    _photo(lot / "1. RDL4" / WID, "a.jpg")
    _photo(lot / "3. FVI" / "1. OR" / WID, "b.jpg")
    _photo(lot / "3. FVI" / "2. (재리뷰)" / WID, "c.jpg")
    op = TM.open_path(lot / "3. FVI" / "1. OR" / WID / "b.jpg")
    assert op.lot == lot
    assert [u.label for u in op.units] == ["1. RDL4", "3. FVI · 1. OR", "3. FVI · 2. (재리뷰)"]
    assert op.base.label == "3. FVI · 1. OR"


def test_single_gubun_is_not_shown_in_the_label(tmp_path):
    lot = _lot(tmp_path)
    _photo(lot / "1. RDL4" / "Scan" / WID, "a.jpg")
    assert [u.label for u in TM.open_path(lot).units] == ["1. RDL4"]


def test_units_keep_step_order_incl_gubun_level_and_rereview(tmp_path):
    lot = _lot(tmp_path)
    _photo(lot / "1. RDL4" / WID, "a.jpg")
    _photo(lot / "2. PIDS3" / WID, "b.jpg")
    _photo(lot / "Color" / "3. RDL5" / WID, "c.jpg")
    _photo(lot / "1. RDL4_재리뷰" / WID, "d.jpg")
    op = TM.open_path(lot / "1. RDL4" / WID / "a.jpg")
    assert [u.label for u in op.units] == ["1. RDL4", "1. RDL4_재리뷰", "2. PIDS3", "3. RDL5"]


def test_above_lot_lists_lots_and_one_lot_opens_it(tmp_path):
    dev = tmp_path / "고객" / "디바이스"
    _photo(dev / "3. LOTA (TSC)" / "1. RDL4" / WID, "a.jpg")
    op = TM.open_path(tmp_path / "고객")
    assert op.kind == "lot" and op.lot.name == "3. LOTA (TSC)" and op.corrected
    _photo(dev / "4. LOTB (CTY)" / "1. RDL4" / WID, "b.jpg")
    op = TM.open_path(dev)
    assert op.kind == "above" and [p.name for p in op.lots] == ["3. LOTA (TSC)", "4. LOTB (CTY)"]


def test_lot_tag_recognised_for_every_kind():
    for tag in ("TSC", "CTY", "UUT", "S", "M", "cty"):
        assert TM.is_lot_name(f"414. TB500.INT846 ({tag})")
    assert not TM.is_lot_name("1. RDL4")
    assert not TM.is_lot_name("TB500 (TSC)")                    # 번호 없음


def test_lot_tag_is_any_short_code():
    """실제 Conder LOT 꼬리표는 (LYS) · (BSX) 같은 작업자 표시다 — 1~4 글자 영숫자면 LOT."""
    for tag in ("LYS", "BSX", "WFN", "K2"):
        assert TM.is_lot_name(f"1202. TB500.INT1196 ({tag})")
    assert not TM.is_lot_name("2. PIDS3 (재리뷰)") and not TM.is_lot_name("1. RDL4 (ABCDE)")


def test_extra_device_folder_expands_to_its_lots(tmp_path):
    """디바이스 폴더를 더하면 그 아래 LOT 들이 LOT 로 펴진다(예전: LOT 들이 Step 으로 보여 섞였다)."""
    dev = tmp_path / "고객" / "디바이스"
    lot_a = dev / "3. LOTA (TSC)"
    _photo(lot_a / "1. RDL4" / WID, "a.jpg")
    _photo(lot_a / "2. PIDS3" / WID, "b.jpg")
    _photo(dev / "4. LOTB (CTY)" / "1. RDL4" / WID, "c.jpg")
    op = TM.open_path(lot_a)
    more, skipped = TM.extra_units(dev, op.units)
    assert [u.label for u in more] == ["4. LOTB (CTY) · 1. RDL4"]
    assert skipped == 2                                         # 이미 연 LOT 의 Step 은 빼고 센다


def test_scanresult_units_are_job_setup_and_labelled(tmp_path):
    root = tmp_path / "AOI-15" / "Scanresult"
    _photo(root / "TB500_PIDS3" / "Setup1" / "LOTX" / WID, "a.jpg")
    _photo(root / "TB500_RDL4" / "Setup1" / "LOTX" / WID, "b.jpg")
    op = TM.open_path(root / "TB500_PIDS3" / "Setup1" / "LOTX" / WID / "a.jpg")
    assert op.kind == "scanresult" and [u.label for u in op.units] == ["Scanresult · AOI-15 · TB500_PIDS3"]
    more, _ = TM.extra_units(root / "TB500_RDL4", op.units)
    assert [u.label for u in more] == ["Scanresult · AOI-15 · TB500_RDL4"]


def test_scan_and_alignment_photos_are_not_defects(tmp_path):
    w = tmp_path / WID
    _photo(w, "a.jpg")
    _photo(w, "1500.2300.t.jpeg")                               # Scan 사진
    _photo(w, "148988.179602.wlup.-12.jpeg")                    # 정렬 사진
    _photo(w, "CognexInSight17xx_Bottom_OnPal_Station1_Slot21.jpg")   # 웨이퍼 전경 — 매칭도 늘 뺀다
    assert [p.name for p in TM.list_photos(w)] == ["a.jpg"]
    assert TM.skipped_photos(w) == 3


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


def test_empty_kla_info_file_is_reported_not_paired_by_name(tmp_path):
    k = tmp_path / "2026-08-02-23-09_4"
    k.mkdir()
    (k / f"4DT-TB500-H-M1_TB500.INT846@6412_{WID}.001").write_bytes(b"")
    assert TM.empty_info_file(k) is not None
    assert TM.pair_wafer_dirs([WID], [k]) == []                # 이름 하나만으로 짝짓지 않는다
    assert TM.wafer_label(k) == f"{k.name} ({WID}?)"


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
    res = TM.search(tgt)
    assert [s.number for s in res.steps] == [1, 2, 3]
    assert res.steps[0].is_target
    s2, s3 = res.steps[1], res.steps[2]
    assert s2.candidates[0].dist < 20 and s2.near_exact and s2.n_no_coord == 1
    assert nocoord.exists() and s2.tool == "Camtek" and not s2.warnings
    assert s3.warnings == [TM.W_NO_WAFER] and not s3.candidates


def test_search_extra_folder_same_engine(tmp_path):
    lot = _lot(tmp_path)
    tgt = _photo(lot / "1. RDL4" / WID, _live("RDL4", WID, 2, 0, 6112.73, 31800.41))
    other = tmp_path / "AOI-15" / "Scanresult" / "JOBX" / "Setup1" / "LOTX"
    _photo(other / WID, _live("SCAN", WID, 2, 0, 6100.0, 31800.0))
    more, _ = TM.extra_units(other, TM.open_path(tgt).units)
    res = TM.search(tgt, more)
    assert [s.name for s in res.steps] == ["1. RDL4", "Scanresult · AOI-15 · JOBX"]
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
    res = TM.search(tgt, tol=60.0)
    s = res.steps[1]
    assert s.offset_applied and s.offset_confident
    assert s.offset == pytest.approx((87.0, -91.0), abs=3)
    assert s.candidates and s.candidates[0].path.name == "c0.jpg" and s.candidates[0].dist < 20
    assert TM.W_NO_OFFSET not in s.warnings


def test_offset_zero_and_warning_when_not_confident(tmp_path, monkeypatch):
    tgt, lot = _kla_vs_camtek_tree(tmp_path, monkeypatch, n_pairs=3)     # 근거 부족(지지 8 미만)
    res = TM.search(tgt, tol=60.0)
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
    s = TM.search(tgt).steps[1]
    assert s.offset_confident and not s.offset_applied and not s.warnings


def test_prepare_once_locate_each_defect(tmp_path, monkeypatch):
    """좌표 · 보정은 기준 웨이퍼마다 한 번 — 결함을 옮겨 가며 찾을 때 다시 읽지 않는다."""
    tgt, lot = _kla_vs_camtek_tree(tmp_path, monkeypatch, n_pairs=14)
    calls = []
    real = TM._resolve_batch
    monkeypatch.setattr(TM, "_resolve_batch", lambda paths, progress=None: calls.append(1) or real(paths))
    op = TM.open_path(tgt)
    sess = TM.prepare(op.base, op.wafer, op.units, tol=60.0)
    n = len(calls)
    for p in sess.photos:
        res = TM.locate(sess, p)
        assert res.steps[0].is_target and res.steps[1].offset_applied
    assert len(calls) == n
    assert TM.locate(sess, tgt).steps[1].candidates[0].path.name == "c0.jpg"


def test_target_from_empty_kla_info_says_why(tmp_path, monkeypatch):
    lot = _lot(tmp_path)
    k = lot / "1. RDL4" / "2026-08-02-23-09_4"
    tgt = _photo(k, "k0.jpg")
    (k / f"X_{WID}.001").write_bytes(b"")
    _photo(lot / "2. PIDS3" / WID, "c0.jpg")
    _fake_resolver(monkeypatch, {})
    res = TM.search(tgt)
    assert res.steps[0].warnings == [TM.W_KLA_INFO_EMPTY]


def test_kla_date_folder_splits_by_job(tmp_path):
    """KLA 날짜 폴더를 더하면 Job@setup 마다 한 칸 — 'H' 한 칸에 섞이지 않는다."""
    day = tmp_path / "H" / "2026-10-03"
    for job, slot in (("A-RDL4@6412", "2026-10-03-02-08_1"), ("B-PIDS3@6413", "2026-10-03-03-08_1")):
        d = day / job / slot
        d.mkdir(parents=True)
        (d / "W1_2_0_23_2.jpg").write_bytes(b"")
    units, skipped = TM.extra_units(tmp_path / "H")
    assert [u.label for u in units] == ["A-RDL4@6412", "B-PIDS3@6413"] and skipped == 0
    one, _ = TM.extra_units(day / "A-RDL4@6412")
    assert [u.label for u in one] == ["A-RDL4@6412"]


def test_prepare_reads_only_the_base_and_its_paired_wafers(tmp_path, monkeypatch):
    """같은 장비끼리는 기준 웨이퍼와 짝 웨이퍼 사진만 좌표를 읽는다(다른 웨이퍼 사진은 건드리지 않는다)."""
    lot = _lot(tmp_path)
    other = "S3RNW099XMC6"
    tgt = _photo(lot / "1. RDL4" / WID, _live("RDL4", WID, 2, 0, 6112.73, 31800.41))
    _photo(lot / "1. RDL4" / other, _live("RDL4", other, 2, 0, 6112.73, 31800.41))
    _photo(lot / "2. PIDS3" / WID, _live("PIDS3", WID, 2, 0, 6120.0, 31805.0))
    for k in range(5):
        _photo(lot / "2. PIDS3" / other, _live("PIDS3", other, 2, k, 6120.0, 31805.0))
    seen: list = []
    real = TM._resolve_batch
    monkeypatch.setattr(TM, "_resolve_batch", lambda paths, progress=None: seen.extend(paths) or real(paths))
    op = TM.open_path(tgt)
    sess = TM.prepare(op.base, op.wafer, op.units)
    assert seen and all(other not in str(p) for p in seen)
    assert TM.locate(sess, tgt).steps[1].candidates


def test_prepare_reports_each_table_and_hits(tmp_path):
    """기준 웨이퍼를 읽자마자 ``on_start``, Step 표마다 ``on_table`` — 표는 짝 있는 기준 사진(``hits``)을 안다."""
    lot = _lot(tmp_path)
    tgt = _photo(lot / "1. RDL4" / WID, _live("RDL4", WID, 2, 0, 6112.73, 31800.41))
    lone = _photo(lot / "1. RDL4" / WID, _live("RDL4", WID, 9, 9, 100.0, 100.0))
    _photo(lot / "2. PIDS3" / WID, _live("PIDS3", WID, 2, 0, 6120.0, 31805.0))
    _photo(lot / "3. RDL5" / WID, _live("RDL5", WID, 2, 0, 6112.0, 31800.0))
    op = TM.open_path(tgt)
    events: list = []
    sess = TM.prepare(op.base, op.wafer, op.units,
                      on_start=lambda s: events.append(("start", len(s.tables))),
                      on_table=lambda k, t: events.append(("table", t.unit.label)))
    assert events[0] == ("start", 0) and [e[0] for e in events[1:]] == ["table", "table"]
    for tab in sess.tables.values():
        assert tab.hits == {tgt} and lone not in tab.hits


def test_find_base_for_returns_the_paired_base_photo(tmp_path):
    """다른 Step 의 사진 → 그 사진을 후보로 가진 기준 Defect(가장 가까운 것), 없으면 None."""
    lot = _lot(tmp_path)
    a = _photo(lot / "1. RDL4" / WID, _live("RDL4", WID, 2, 0, 6112.73, 31800.41))
    b = _photo(lot / "1. RDL4" / WID, _live("RDL4", WID, 5, 5, 3000.0, 3000.0))
    pa = _photo(lot / "2. PIDS3" / WID, _live("PIDS3", WID, 2, 0, 6120.0, 31805.0))
    pb = _photo(lot / "2. PIDS3" / WID, _live("PIDS3", WID, 5, 5, 3010.0, 3000.0))
    far = _photo(lot / "2. PIDS3" / WID, _live("PIDS3", WID, 9, 9, 100.0, 100.0))
    op = TM.open_path(a)
    sess = TM.prepare(op.base, op.wafer, op.units)
    key = next(k for k in sess.tables if k != op.base.key)
    assert TM.find_base_for(sess, key, pa) == a
    assert TM.find_base_for(sess, key, pb) == b
    assert TM.find_base_for(sess, key, far) is None


def test_candidates_carry_the_equipment_screen_number(tmp_path, monkeypatch):
    """die 번호 표시는 장비 화면 번호(시프트 더한 값) — 짝 찾기 · 칸은 col/row 그대로."""
    lot = _lot(tmp_path)
    tgt = _photo(lot / "1. RDL4" / WID, "a.jpg")
    _photo(lot / "2. PIDS3" / WID, "b.jpg")
    _fake_resolver(monkeypatch, {"a.jpg": DefectCoord(3, 5, 10.0, 10.0, "camtek_ini", col_shift=-1, row_shift=2),
                                 "b.jpg": DefectCoord(3, 5, 12.0, 10.0, "camtek_ini", col_shift=-1, row_shift=2)})
    res = TM.search(tgt, tol=60.0)
    for step in res.steps:
        c = step.candidates[0]
        assert (c.col, c.row) == (3, 5) and (c.screen_col, c.screen_row) == (2, 7)


def test_wafer_name_is_read_once_until_caches_are_cleared(tmp_path, monkeypatch):
    """화면이 다시 그릴 때마다 NAS 폴더 목록을 읽지 않는다 — 새 LOT 를 열면(clear_caches) 다시 읽는다."""
    from aoi_verification.app.coords import clear_caches, kla_info
    d = tmp_path / "2026-08-02-23-09_4"
    _photo(d, "a.jpg")
    (d / "DEV_LOT_59295774EWF1.001").write_bytes(b"")          # 빈 정보파일 — 이름에 남은 ID
    calls = []
    real = kla_info._info_candidates
    monkeypatch.setattr(kla_info, "_info_candidates", lambda f: (calls.append(f), real(f))[1])
    first = TM.wafer_label(d)
    n = len(calls)
    assert n and TM.wafer_label(d) == first and TM.empty_info_file(d) is not None and len(calls) == n
    clear_caches()
    TM.wafer_label(d)
    assert len(calls) > n


# ---------------------------------------------------------------- 빠지는 Step · 웨이퍼 (2026-12-22)
def test_sub_numbered_step_is_a_step_and_sorts_after_its_number(tmp_path):
    """`1-1. RDL4_재리뷰 (최종)` 도 Step 이다 — 1. RDL4 → 1. 재리뷰 → 1-1. → 2."""
    assert TM.step_number("1-1. RDL4_재리뷰 (최종)") == 1
    assert TM.STEP_PAT.match("1-1. RDL4_재리뷰 (최종)").group(2) == "RDL4_재리뷰 (최종)"
    lot = _lot(tmp_path)
    for n in ("2. PIDS3", "1-1. RDL4_재리뷰 (최종)", "1. RDL4_재리뷰", "1. RDL4"):
        _photo(lot / n / WID, "a.jpg")
    want = ["1. RDL4", "1. RDL4_재리뷰", "1-1. RDL4_재리뷰 (최종)", "2. PIDS3"]
    assert [p.name for p in TM.steps_under(lot)] == want
    assert [u.label for u in TM.open_path(lot).units] == want


def test_a_stray_capture_does_not_hide_the_wafers_below(tmp_path):
    """Step 폴더에 캡처 한 장이 끼어 있어도 아래 웨이퍼를 읽는다(아래 사진이 더 많을 때)."""
    step = _lot(tmp_path) / "1. RDL4"
    _photo(step, "capture.png")
    for k in range(2):
        _photo(step / WID, f"a{k}.jpg")
    _photo(step / "OTHER0000001", "b.jpg")
    assert TM.wafers_under(step) == [step / "OTHER0000001", step / WID]


def test_a_wafer_folder_with_a_small_subfolder_stays_a_wafer(tmp_path):
    w = tmp_path / WID
    for k in range(3):
        _photo(w, f"a{k}.jpg")
    _photo(w / "extra", "b.jpg")
    assert TM.wafers_under(w) == [w]
    _photo(w / "extra", "c.jpg")
    _photo(w / "extra", "d.jpg")
    assert TM.wafers_under(w) == [w]                    # 같으면(3 = 3) 지금처럼 이 폴더


def test_scanresult_folders_keep_the_old_rule(tmp_path):
    w = tmp_path / "AOI-15" / "Scanresult" / "JOB" / "Setup1" / "LOTX" / WID
    _photo(w, "a.jpg")
    for k in range(3):
        _photo(w / "sub", f"b{k}.jpg")
    assert TM.wafers_under(w) == [w]


def test_leaf_wafer_folder_is_scanned_once(tmp_path, monkeypatch):
    """NAS 왕복 — 하위 폴더 없는 웨이퍼 폴더는 scandir 한 번이면 된다."""
    w = tmp_path / WID
    _photo(w, "a.jpg")
    calls = []
    real = TM.os.scandir
    monkeypatch.setattr(TM.os, "scandir", lambda d: (calls.append(d), real(d))[1])
    assert TM.wafers_under(w) == [w]
    assert len(calls) == 1


# ---------------------------------------------------------------- 좌표 수동 보정 (2026-12-22)
def test_manual_offset_replaces_the_estimate(tmp_path, monkeypatch):
    tgt, lot = _kla_vs_camtek_tree(tmp_path, monkeypatch, n_pairs=3)     # 자동은 근거 부족
    calls = []
    real = TM._resolve_batch
    monkeypatch.setattr(TM, "_resolve_batch", lambda paths, progress=None: calls.append(1) or real(paths))
    op = TM.open_path(tgt)
    key = next(u.key for u in op.units if u.key != op.base.key)
    sess = TM.prepare(op.base, op.wafer, op.units, tol=60.0, offsets={key: (87.0, -91.0)})
    s = TM.locate(sess, tgt).steps[1]
    assert s.offset == (87.0, -91.0) and s.offset_applied and s.offset_confident
    assert TM.W_NO_OFFSET not in s.warnings and s.candidates[0].dist < 1
    assert len(calls) == 2                                # 기준 · 이 단위 — 보정용 읽기는 없다
    res = TM.locate(sess, tgt)
    assert (res.target_coord.x, res.target_coord.y) == (500.0, 600.0)     # 화면 · 엑셀 좌표는 그대로


def test_manual_offset_is_ignored_for_the_same_tool(tmp_path, monkeypatch):
    lot = _lot(tmp_path)
    tgt = _photo(lot / "1. RDL4" / WID, "a.jpg")
    _photo(lot / "2. PIDS3" / WID, "b.jpg")
    _fake_resolver(monkeypatch, {"a.jpg": _dc(1, 1, 10.0, 10.0), "b.jpg": _dc(1, 1, 12.0, 10.0)})
    op = TM.open_path(tgt)
    key = next(u.key for u in op.units if u.key != op.base.key)
    s = TM.locate(TM.prepare(op.base, op.wafer, op.units, offsets={key: (500.0, 0.0)}), tgt).steps[1]
    assert not s.offset_applied and s.offset == (0.0, 0.0) and s.candidates[0].dist == pytest.approx(2.0)


def test_calibration_entries_pairs_the_two_units(tmp_path, monkeypatch):
    lot = _lot(tmp_path)
    other = "S3RNW099XMC6"
    table = {}
    for wid, tag in ((WID, "a"), (other, "b")):
        _photo(lot / "1. RDL4" / wid, f"k{tag}.jpg")
        _photo(lot / "2. PIDS3" / wid, f"c{tag}.jpg")
        _photo(lot / "2. PIDS3" / wid, f"abs{tag}.jpg")
        table[f"k{tag}.jpg"] = _dc(2, 1, 500.0, 600.0, "kla")
        table[f"c{tag}.jpg"] = _dc(2, 1, 587.0, 509.0, "camtek_ini")
        table[f"abs{tag}.jpg"] = _dc(2, 1, 501.0, 600.0, "camtek_abs")    # 틀이 다르다 — 뺀다
    _fake_resolver(monkeypatch, table)
    op = TM.open_path(lot / "1. RDL4" / WID)
    unit = next(u for u in op.units if u.key != op.base.key)
    seen = []
    entries, auto, kla_base = TM.calibration_entries(op.base, unit, lambda d, t, m: seen.append(t),
                                                     wafer=lot / "1. RDL4" / other)
    assert kla_base and [e[0].path.name for e in entries] == ["kb.jpg", "ka.jpg"]     # 보는 웨이퍼 먼저
    assert [v.path.name for v, _c, _d in entries[0][2]] == ["cb.jpg"]
    assert auto is not None and auto.offset == pytest.approx((87.0, -91.0))
    with pytest.raises(AttributeError):
        entries[0][0].path = None                          # frozen
    # 기준이 Camtek 쪽이어도 부호는 Camtek − KLA
    entries, auto, kla_base = TM.calibration_entries(unit, op.base)
    assert not kla_base and auto.offset == pytest.approx((87.0, -91.0))
    assert TM.calibration_entries(op.base, unit, stop=lambda: True)[0] == []


# ---------------------------------------------------------------- 리뷰 지적 (2026-12-22)
def test_a_tagged_step_folder_is_not_taken_as_the_lot(tmp_path):
    """``2. RDL3 (PE)`` 처럼 꼬리표가 붙은 Step 은 아래 Step 이 없으니 LOT 가 아니다 — 위의 진짜 LOT 를 연다."""
    lot = tmp_path / "7. ABC (LYS)"
    step = lot / "2. RDL3 (PE)"
    tgt = _photo(step / WID, "a.jpg")
    _photo(lot / "1. RDL4" / WID, "b.jpg")
    assert TM.lot_of(tgt) == lot and TM.lot_of(step) == lot
    op = TM.open_path(tgt)
    assert op.lot == lot and op.base.step_dir == step and len(op.units) == 2


def test_a_lot_name_without_steps_stays_when_nothing_else_qualifies(tmp_path):
    d = tmp_path / "7. ABC (LYS)"
    _photo(d / WID, "a.jpg")
    assert TM.lot_of(d / WID) == d


def test_an_unnumbered_wafer_folder_keeps_its_photos_over_a_bigger_subfolder(tmp_path):
    w = tmp_path / "1. RDL4" / WID
    _photo(w, "a.jpg")
    for k in range(3):
        _photo(w / "extra", f"b{k}.jpg")
    assert TM.wafers_under(tmp_path / "1. RDL4") == [w]


# ---------------------------------------------------------------- 두 스캔의 번호 출발점(실물 INI)
def test_two_scans_with_different_start_numbers_still_find_each_other(tmp_path):
    """SQ67P01-D1 을 두 장비가 찍은 실물 — 번호가 (3, 7) 어긋나지만 같은 Defect 5개를 찾고, 보이는 번호는 그대로다."""
    import shutil

    from aoi_verification.app.coords import camtek_ini, clear_caches

    root = Path(__file__).resolve().parents[1] / "좌표 확인" / "장비격자(ExportData)"
    lot = tmp_path / "LOT-A"
    dirs, coords = [], []
    for src, step in (("Camtek_CTX_6321", "1. A"), ("Camtek_CTX", "2. B")):
        d = lot / step / "W01-D1"
        shutil.copytree(root / src / "SQ67P01-D1", d)
        got = camtek_ini.load_folder(d)
        for stem in got:
            (d / f"{stem}.jpeg").write_bytes(b"")
        dirs.append(d)
        coords.append(got)
    clear_caches()
    for base_i in (0, 1):
        units = TM.units_of_lot(lot)
        base = next(u for u in units if dirs[base_i] in u.wafer_dirs)
        sess = TM.prepare(base, dirs[base_i], units)
        found = []
        for p in sess.photos:
            res = TM.locate(sess, p)
            other = next(s for s in res.steps if not s.is_target)
            found += [(res.target_coord, c) for c in other.candidates]
        assert len(found) == 5
        for t, c in found:
            own = coords[1 - base_i][c.path.stem]
            assert (c.col, c.row) == (own.col, own.row)          # 보이는 번호는 그 스캔의 장비 번호 그대로
            assert (t.col - c.col, t.row - c.row) == ((3, 7) if base_i == 0 else (-3, -7))


def test_a_second_folder_of_the_same_wafer_does_not_turn_the_alignment_off(tmp_path):
    """같은 Step 에 번호 출발점을 모르는 사본 폴더가 하나 더 있어도, 아는 폴더의 짝은 그대로 찾는다."""
    import shutil

    from aoi_verification.app.coords import camtek_ini, clear_caches

    root = Path(__file__).resolve().parents[1] / "좌표 확인" / "장비격자(ExportData)"
    lot = tmp_path / "LOT-A"
    for src, d in (("Camtek_CTX_6321", lot / "1. A" / "W01-D1"), ("Camtek_CTX", lot / "2. B" / "W01-D1"),
                   ("Camtek_CTX", lot / "2. B" / "W01-D1_2")):
        shutil.copytree(root / src / "SQ67P01-D1", d)
        for stem in camtek_ini.load_folder(d):
            (d / f"{stem}.jpeg").write_bytes(b"")
    (lot / "2. B" / "W01-D1_2" / "WaferMapRecipe.ini").unlink()
    clear_caches()
    units = TM.units_of_lot(lot)
    base = next(u for u in units if lot / "1. A" / "W01-D1" in u.wafer_dirs)
    sess = TM.prepare(base, lot / "1. A" / "W01-D1", units)
    found = [c for p in sess.photos for s in TM.locate(sess, p).steps if not s.is_target
             for c in s.candidates if c.path.parent.name == "W01-D1"]
    assert len(found) == 5


def test_candidates_carry_the_number_warning():
    t = DefectCoord(col=3, row=5, x=10.0, y=10.0, source="camtek_ini")
    c = DefectCoord(col=3, row=5, x=11.0, y=10.0, source="camtek_ini", number_warn="no_table")
    found, _ = TM.select_candidates(t, {(3, 5): [(Path("b.jpg"), c)]}, 100.0)
    assert [x.number_warn for x in found] == ["no_table"]


# ---------------------------------------------------------------- 못 읽음 — '없음' 과 가른다
def _fail_scandir(monkeypatch, bad: Path, exc: OSError) -> None:
    real = os.scandir

    def fake(path="."):
        if Path(os.fspath(path)) == bad:
            raise exc
        return real(path)
    monkeypatch.setattr(os, "scandir", fake)


@pytest.mark.parametrize("exc", [OSError(errno.EIO, "순단"), PermissionError(errno.EACCES, "막힘"),
                                 FileNotFoundError(errno.ENOENT, "드라이브가 떨어짐")])
def test_wafer_folder_that_failed_to_list_marks_the_unit_unread(tmp_path, monkeypatch, exc):
    """방금 목록에 있던 폴더를 못 연 것은 '없음' 이 아니라 읽기 실패다(드라이브 문자가 떨어지면 '없는 폴더' 로 온다)."""
    step = tmp_path / "2. PIDS3"
    for w in (WID, "OTHER0000001"):
        (step / w).mkdir(parents=True)
        (step / w / "a.jpg").write_bytes(b"")
    assert [u.unread for u in TM.units_of_step(step)] == [False]
    _fail_scandir(monkeypatch, step / WID, exc)
    u, = TM.units_of_step(step)
    assert u.unread and u.wafer_dirs == (step / "OTHER0000001",)
    tab = TM._prepare_unit(u, [], [], [WID], None)
    assert tab.base.unread and TM.W_NO_WAFER in tab.base.warnings
    tab = TM._prepare_unit(u, [], [], ["OTHER0000001"], None)            # 읽은 웨이퍼는 본 것이다
    assert not tab.base.unread


def test_unread_step_does_not_leave_the_list_but_is_never_the_base(tmp_path, monkeypatch):
    lot = tmp_path / "3. LOT (S)"
    for s in ("1. RDL4", "2. PIDS3"):
        (lot / s / WID).mkdir(parents=True)
        (lot / s / WID / "a.jpg").write_bytes(b"")
    (lot / "3. 빈 Step").mkdir()
    assert [u.label for u in TM.open_path(lot).units] == ["1. RDL4", "2. PIDS3"]
    _fail_scandir(monkeypatch, lot / "1. RDL4", OSError(errno.EIO, "순단"))
    op = TM.open_path(lot)
    assert [(u.label, u.unread) for u in op.units] == [("1. RDL4", True), ("2. PIDS3", False)]
    assert op.base.label == "2. PIDS3"
    monkeypatch.undo()
    for s in ("1. RDL4", "2. PIDS3"):
        (lot / s / WID / "a.jpg").unlink()
    _fail_scandir(monkeypatch, lot / "1. RDL4", OSError(errno.EIO, "순단"))
    assert TM.open_path(lot).kind == "none"                # 볼 웨이퍼가 하나도 없으면 예전처럼 '못 찾음'


def test_wafer_id_that_failed_to_read_is_unread_not_missing(tmp_path, monkeypatch):
    """KLA 폴더 이름은 시각이라 헤더를 못 읽으면 짝을 모른다 — 폴더가 없다고 하지 않는다(기준 쪽을 못 읽어도 같다)."""
    from aoi_verification.app.coords import clear_caches
    kla = tmp_path / "2. PIDS3" / "2026-09-24-19-51_25"
    kla.mkdir(parents=True)
    (kla / "info.001").write_text('FileVersion 1 2;\nWaferID "OTHER0000001";\n', encoding="utf-8")
    (kla / "a.jpg").write_bytes(b"")
    clear_caches()
    u, = TM.units_of_step(tmp_path / "2. PIDS3")
    base = tmp_path / "1. RDL4" / "2026-09-24-19-02_20"
    base.mkdir(parents=True)
    (base / "a.jpg").write_bytes(b"")
    bu = TM.units_of_step(tmp_path / "1. RDL4")[0]
    def unread() -> bool:
        clear_caches()
        tab = TM.prepare(bu, base, [bu, u]).tables[u.key]
        assert TM.W_NO_WAFER in tab.base.warnings
        return tab.base.unread
    assert not unread()
    for broken in (kla, base):
        _fail_scandir(monkeypatch, broken, OSError(errno.EIO, "순단"))
        assert unread(), broken
        monkeypatch.undo()
    clear_caches()
