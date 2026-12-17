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
    assert TM.lot_summary(op.lots[0]) == (1, 1)


def test_lot_tag_recognised_for_every_kind():
    for tag in ("TSC", "CTY", "UUT", "S", "M", "cty"):
        assert TM.is_lot_name(f"414. TB500.INT846 ({tag})")
    assert not TM.is_lot_name("1. RDL4")
    assert not TM.is_lot_name("TB500 (TSC)")                    # 번호 없음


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
    assert TM.folder_kind(root) == "scanresult"


def test_scan_and_alignment_photos_are_not_defects(tmp_path):
    w = tmp_path / WID
    _photo(w, "a.jpg")
    _photo(w, "1500.2300.t.jpeg")                               # Scan 사진
    _photo(w, "148988.179602.wlup.-12.jpeg")                    # 정렬 사진
    assert [p.name for p in TM.list_photos(w)] == ["a.jpg"]
    assert TM.skipped_photos(w) == 2


def test_folder_kind(tmp_path):
    lot = _lot(tmp_path)
    _photo(lot / "1. RDL4" / WID, "a.jpg")
    assert TM.folder_kind(lot) == "lot"
    assert TM.folder_kind(lot / "1. RDL4") == "step"
    assert TM.folder_kind(lot / "1. RDL4" / WID) == "wafer"
    assert TM.folder_kind(lot.parent) == "above"
    assert TM.folder_kind(tmp_path / "nothing") == ""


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
