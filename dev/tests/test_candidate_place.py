"""매치 없음 검토 — 후보의 자리(현택님 2026-12-31 A안)와, 거기서 확정한 짝의 점수 표기(흠 1).

자리는 **매칭이 쓴 좌표 사본의 차이**다.  매칭 계산 · 결과 · 화면 번호는 바뀌지 않는다.
"""
from __future__ import annotations

import os
from pathlib import Path
from types import SimpleNamespace

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
pytest.importorskip("PyQt6.QtWidgets")

from PyQt6.QtWidgets import QLabel                                # noqa: E402

from aoi_verification.app import i18n                             # noqa: E402
from aoi_verification.app.coords.models import DefectCoord        # noqa: E402
from aoi_verification.app.coords.place import Place, place_of     # noqa: E402
from aoi_verification.app.models.result import MatchResult, MissEntry   # noqa: E402
from aoi_verification.app.models.slot import ImageItem            # noqa: E402
import aoi_verification.app.ui.widgets.unmatched_review_dialog as M  # noqa: E402

KO = i18n.KO
TOL = 200.0


def _c(col, row, x, y, source="camtek_ini", warn=""):
    return DefectCoord(col=col, row=row, x=x, y=y, source=source, number_warn=warn)


# ---------------------------------------------------------------------------
# 자리 계산(순수)
# ---------------------------------------------------------------------------
def test_place_counts_cells_like_the_matching_gate():
    a = _c(5, 5, 100, 100)
    assert place_of(a, _c(5, 5, 700, 100)) == Place(0, 600.0, False)
    assert place_of(a, _c(6, 4, 100, 100)).cells == 1, "대각선 옆 die 도 옆이다(매칭의 ±1 과 같다)"
    assert place_of(a, _c(2, 6, 100, 100)).cells == 3
    assert place_of(a, _c(5, 5, 0, 0, warn="no_table")).unsure
    assert place_of(a, None) is None and place_of(None, a) is None
    # 절대 좌표(die 격자를 못 읽은 폴더)와 die 안 좌표는 견줄 수 없다 — '같은 die' 라고 하면 거짓말이다.
    assert place_of(a, _c(5, 5, 147206, 243725, source="camtek_abs", warn="no_grid")) is None


# ---------------------------------------------------------------------------
# 매칭이 쓴 사본을 넘긴다
# ---------------------------------------------------------------------------
def _run_matcher(monkeypatch, raw, tasks, cfg):
    from aoi_verification.app.workers import coord_matcher as cm
    monkeypatch.setattr(cm, "_resolve_batch", lambda paths, progress=None: {p: raw.get(p) for p in paths})
    w = cm.CoordScheduler(tasks, cfg=cfg, results={})
    failed = []
    w.signals.failed.connect(failed.append)
    w._run()
    assert not failed, failed
    return w


def _items(slot, side, *names):
    return [ImageItem(slot=slot, path=Path(f"/{side}/{slot}/{n}.jpg"), side=side) for n in names]


def test_scheduler_hands_over_the_copy_it_compared(monkeypatch):
    """KLA 보정은 매칭 사본에만 더해진다 — 자리도 그 사본으로 재야 매칭과 같은 말을 한다."""
    refs, vals = _items("S1", "ref", "r"), _items("S1", "val", "v")
    raw = {refs[0].path: _c(3, 3, 1000, 1000, source="kla"), vals[0].path: _c(3, 3, 1740, 1000)}
    cfg = SimpleNamespace(coord_tolerance=TOL, coord_offset=(100.0, 0.0), notch_dirs=())
    w = _run_matcher(monkeypatch, raw, [("S1", refs, vals)], cfg)
    assert w.failed_set == {("S1", refs[0].path)}
    p = place_of(w.match_coords[refs[0].path], w.match_coords[vals[0].path])
    assert p == Place(0, 640.0, False), "보정 전 거리(740)가 아니라 매칭이 본 거리(640)여야 한다"
    assert raw[refs[0].path].x == 1000, "원래 좌표에 새면 안 된다"


def test_scheduler_copy_includes_the_scan_start_shift(monkeypatch):
    from aoi_verification.app.workers import coord_matcher as cm
    refs, vals = _items("S1", "ref", "r"), _items("S1", "val", "v")
    raw = {refs[0].path: _c(3, 3, 0, 0), vals[0].path: _c(4, 5, 900, 0)}

    def shift(cache, _tasks, _rot):
        out = dict(cache)
        out[vals[0].path] = _c(3, 3, 900, 0)
        return out, {"S1": (1, 2)}
    monkeypatch.setattr(cm._scan_start, "apply_start_shift", shift)
    w = _run_matcher(monkeypatch, raw, [("S1", refs, vals)], SimpleNamespace(coord_tolerance=TOL))
    assert place_of(w.match_coords[refs[0].path], w.match_coords[vals[0].path]) == Place(0, 900.0, False)


# ---------------------------------------------------------------------------
# 화면
# ---------------------------------------------------------------------------
REF = Path("/ref/S1/r.jpg")
NAMES = ("far", "near", "same2", "none", "same1")          # 유사도 높은 순
SIM = dict(zip(NAMES, (0.349, 0.324, 0.311, 0.305, 0.288)))
COORDS = {REF: _c(5, 5, 100, 100),
          Path("/val/S1/far.jpg"): _c(8, 5, 100, 100), Path("/val/S1/near.jpg"): _c(5, 6, 1190, 100),
          Path("/val/S1/same2.jpg"): _c(5, 5, 1970, 100), Path("/val/S1/none.jpg"): None,
          Path("/val/S1/same1.jpg"): _c(5, 5, 740, 100)}


class _Scores:
    def __init__(self, table):
        self.table = table

    def get_pair(self, _slot, _ref, val):
        return self.table.get(Path(val).stem)

    def put(self, *_a):
        raise AssertionError("이 시험은 새로 계산하지 않는다")


def _dialog(qapp, *, coord_mode=True, coords=COORDS, unmatched=None, side="ref", pool=None, **kw):
    unmatched = unmatched or [MissEntry(slot="S1", side=side, path=REF)]
    pool = pool or {("S1", side): _items("S1", "val", *NAMES)}
    dlg = M.UnmatchedReviewDialog(unmatched, pool, score_cache=_Scores(SIM), coord_mode=coord_mode, tolerance=TOL,
                                  match_coords=None if coords is None else {side: coords}, **kw)
    dlg.resize(1280, 800)
    dlg.show()
    dlg._render_current()
    qapp.processEvents()
    return dlg


def _tiles(dlg):
    return [(t.item.path.stem, t._cap.text()) for t in dlg._cand_tiles]


def test_tiles_say_where_the_candidate_is_and_the_default_order_stays(styled_qapp):
    dlg = _dialog(styled_qapp)
    try:
        assert _tiles(dlg) == [("far", "3칸 떨어진 die"), ("near", "옆 die"), ("same2", "같은 die · 1,870 µm"),
                               ("none", "자리 모름"), ("same1", "같은 die · 640 µm")]
        assert dlg.btn_order_sim.isChecked() and not dlg.btn_order_near.isChecked()
        assert dlg.candidates_summary.text() == KO.UNMATCHED_CAND_COUNT_PLAIN_FMT.format(n=5)
        assert dlg.coord_note.text() == KO.UNMATCHED_REVIEW_COORD_NOTE
        tip = dlg._cand_tiles[0]._cap.toolTip()
        assert "far.jpg" in tip, "파일명은 툴팁에 남는다"
        # 바뀐 번호를 내지 않는다 — 사본의 col / row 는 장비 화면 번호가 아니다.
        shown = " ".join(w.text() for w in dlg.findChildren(QLabel))
        assert "(8, 5)" not in shown and "(5, 5)" not in shown
    finally:
        dlg.deleteLater()


def test_near_order_same_die_then_next_die_then_far_then_unknown(styled_qapp):
    dlg = _dialog(styled_qapp)
    try:
        dlg.btn_order_near.click()
        assert [n for n, _ in _tiles(dlg)] == ["same1", "same2", "near", "far", "none"]
        grid = [dlg._grid.itemAt(i).widget() for i in range(dlg._grid.count())]
        assert grid == dlg._cand_tiles, "목록만 바뀌고 화면의 타일이 안 옮겨졌다"
        assert dlg.coord_note.text() == KO.UNMATCHED_REVIEW_NEAR_NOTE
        dlg.btn_order_sim.click()
        assert [n for n, _ in _tiles(dlg)] == list(NAMES), "유사도 순으로 돌아오면 처음 순서 그대로여야 한다"
    finally:
        dlg.deleteLater()


def test_order_button_text_is_not_cut_after_a_click(styled_qapp):
    """누른 버튼에 포커스가 서면 role 규칙의 큰 여백이 이겨 24px 안에서 글자 위아래가 잘렸다."""
    from PyQt6.QtWidgets import QStyle, QStyleOptionButton
    dlg = _dialog(styled_qapp)
    try:
        b = dlg.btn_order_near
        dlg.activateWindow()
        b.setFocus()
        opt = QStyleOptionButton()
        b.initStyleOption(opt)
        opt.state |= QStyle.StateFlag.State_HasFocus
        room = b.style().subElementRect(QStyle.SubElement.SE_PushButtonContents, opt, b)
        assert b.height() == 24 and room.height() >= b.fontMetrics().height(), (b.height(), room.height())
    finally:
        dlg.deleteLater()


def test_next_photo_of_the_same_wafer_gets_its_own_places(styled_qapp):
    """같은 웨이퍼면 타일을 다시 쓴다 — 자리까지 앞 사진 것이 남으면 틀린 자리를 말한다."""
    other = Path("/ref/S1/r2.jpg")
    dlg = _dialog(styled_qapp, coords={**COORDS, other: _c(8, 5, 100, 750)},
                  unmatched=[MissEntry("S1", "ref", REF), MissEntry("S1", "ref", other)])
    try:
        dlg.btn_order_near.click()
        first = {t.item.path: t for t in dlg._cand_tiles}
        dlg._skip()
        assert {t.item.path: t for t in dlg._cand_tiles} == first, "전제 — 타일을 다시 쓴다"
        assert _tiles(dlg)[0] == ("far", "같은 die · 650 µm")
        assert dict(_tiles(dlg))["same1"] == "3칸 떨어진 die" and dlg.btn_order_near.isChecked()
    finally:
        dlg.deleteLater()


def test_unsure_wafer_carries_the_warning(styled_qapp):
    coords = {p: None if c is None else _c(c.col, c.row, c.x, c.y, warn="no_table" if p != REF else "")
              for p, c in COORDS.items()}
    dlg = _dialog(styled_qapp, coords=coords)
    try:
        got = dict(_tiles(dlg))
        assert got["same1"] == "⚠ 같은 die · 640 µm" and got["near"] == "⚠ 옆 die" and got["none"] == "자리 모름"
        assert dlg._cand_tiles[0]._cap.property("unsure") == "true"
        dlg.btn_order_near.click()
        assert [n for n, _ in _tiles(dlg)][:2] == ["same1", "same2"]
    finally:
        dlg.deleteLater()


@pytest.mark.parametrize("coords", [None, {}, {**COORDS, REF: None}])
def test_without_coordinates_it_says_so_and_near_is_off(styled_qapp, coords):
    dlg = _dialog(styled_qapp, coords=coords)
    try:
        assert {p for _n, p in _tiles(dlg)} == {KO.UNMATCHED_PLACE_NONE}
        assert not dlg.btn_order_near.isEnabled() and dlg.btn_order_sim.isChecked()
        assert [n for n, _ in _tiles(dlg)] == list(NAMES)
    finally:
        dlg.deleteLater()


def test_near_choice_waits_for_a_photo_that_has_coordinates(styled_qapp):
    lost = Path("/ref/S1/lost.jpg")
    dlg = _dialog(styled_qapp, coords={**COORDS, lost: None},
                  unmatched=[MissEntry("S1", "ref", REF), MissEntry("S1", "ref", lost)])
    try:
        dlg.btn_order_near.click()
        dlg._skip()
        assert dlg.btn_order_sim.isChecked() and dlg.coord_note.text() == KO.UNMATCHED_REVIEW_COORD_NOTE
        dlg._go_prev()
        assert dlg.btn_order_near.isChecked() and _tiles(dlg)[0][0] == "same1"
    finally:
        dlg.deleteLater()


def test_similarity_session_keeps_the_old_look(styled_qapp):
    """좌표를 안 쓴 실행 — 자리를 말할 근거가 없다.  파일명 · '(유사도 순)' 그대로, 순서 버튼 없음."""
    dlg = _dialog(styled_qapp, coord_mode=False, coords=None)
    try:
        assert dlg._cand_tiles[0]._cap.text() == M._short_name("far.jpg")
        assert dlg.candidates_summary.text() == KO.UNMATCHED_CAND_COUNT_FMT.format(n=5)
        assert getattr(dlg, "btn_order_near", None) is None
    finally:
        dlg.deleteLater()


def test_reverse_direction_uses_its_own_copy(styled_qapp):
    """교차검증 — 검증 쪽 미매칭은 두 번째 방향이 쓴 사본으로만 잰다(출발점 맞춤이 거꾸로라 섞으면 틀린다)."""
    val = Path("/val/S1/v.jpg")
    cand = Path("/ref/S1/a.jpg")
    first = {val: _c(1, 1, 0, 0), cand: _c(9, 9, 0, 0)}       # 첫 방향의 사본 — 여기서는 멀다
    second = {val: _c(4, 4, 0, 0), cand: _c(4, 4, 700, 0)}    # 두 번째 방향의 사본
    dlg = M.UnmatchedReviewDialog([MissEntry("S1", "val", val)], {("S1", "val"): _items("S1", "ref", "a")},
                                  score_cache=_Scores({"a": 0.5}), coord_mode=True, tolerance=TOL,
                                  match_coords={"ref": first, "val": second})
    try:
        dlg.show()
        dlg._render_current()
        assert _tiles(dlg) == [("a", "같은 die · 700 µm")]
    finally:
        dlg.deleteLater()


def test_compare_window_says_the_same_place(styled_qapp, monkeypatch):
    from aoi_verification.app.ui.widgets import side_by_side_viewer as sv
    seen = []
    monkeypatch.setattr(M.sheets, "run", lambda *a, **k: None)
    real = sv.SideBySideViewer.__init__
    monkeypatch.setattr(sv.SideBySideViewer, "__init__",
                        lambda self, ref, cands, *a, **k: (seen.append([c for _i, c in cands]), real(self, ref, cands, *a, **k))[1])
    dlg = _dialog(styled_qapp)
    try:
        dlg._open_compare(0)
        assert seen[0][0] == "34.9% · 3칸 떨어진 die" and seen[0][4] == "28.8% · 같은 die · 640 µm"
    finally:
        dlg.deleteLater()


# ---------------------------------------------------------------------------
# 흠 1 — 여기서 확정한 짝이 검토 화면에서 '130 µm' 로 보이던 것
# ---------------------------------------------------------------------------
def _confirm(qapp, name, **kw):
    dlg = _dialog(qapp, **kw)
    try:
        dlg._on_tile_selected(next(t.item for t in dlg._cand_tiles if t.item.path.stem == name))
        dlg._on_confirm()
        (m,) = dlg.new_matches
        return m
    finally:
        dlg.deleteLater()


def _review(qapp, matches, *, coords=COORDS, **kw):
    from aoi_verification.app.ui.pages.match_review_page import MatchReviewPage
    page = MatchReviewPage()
    page.resize(1400, 900)
    page.load_state(matches, score_cache=_Scores(SIM), val_pool={"S1": _items("S1", "val", *NAMES)},
                    coord_mode=True, tolerance=TOL, match_coords=coords, **kw)
    page.show()
    qapp.processEvents()
    return page


@pytest.mark.parametrize("name,text,state", [
    ("same1", "640 µm", "over"),        # 같은 die — 실제 거리(허용 200 을 넘었으니 '허용 초과')
    ("far", "34.9%", "ok"),             # 다른 die · 좌표 모름 — 거리로 말할 수 없으니 유사도
    ("none", "30.5%", "ok"),
])
def test_confirmed_pair_shows_the_truth_in_review(styled_qapp, name, text, state):
    m = _confirm(styled_qapp, name)
    page = _review(styled_qapp, [m])
    try:
        (row,) = page._rows
        assert row._metric_label.text() == text, "유사도가 거리(µm)로 읽혔다"
        assert row.state() == state
        assert len(page._matches) == 1 and not page.unmatched_keys(), "매치라는 판정은 그대로다"
    finally:
        page.deleteLater()


def test_other_candidates_of_that_row_tell_the_truth_too(styled_qapp):
    m = _confirm(styled_qapp, "far")
    page = _review(styled_qapp, [m])
    try:
        (row,) = page._rows
        got = {t.item.path.stem: t._score_label.text() for t in row._runner_tiles}
        assert got["same1"] == "640 µm 초과" and got["near"] == "32.4%" and got["none"] == "30.5%", got
        # 그 후보로 바꿔도 같은 뜻으로 이어진다.
        same1 = next((it, s) for it, s in row._runners_up if it.path.stem == "same1")
        page._on_swap(m, *same1)
        assert page._rows[-1]._metric_label.text() == "640 µm"
        page._on_swap(page._matches[0], *next((it, s) for it, s in page._rows[-1]._runners_up if it.path.stem == "none"))
        assert page._rows[-1]._metric_label.text() == "30.5%"
    finally:
        page.deleteLater()


def test_matcher_pairs_read_exactly_as_before(styled_qapp):
    """매칭이 직접 찾은 짝(±1 die 안 · 허용 3배 안)은 번호가 한 칸 달라도 지금처럼 거리다."""
    v = Path("/val/S1/near.jpg")
    m = MatchResult("S1", REF, v, 1 - 90.0 / TOL)
    for coords in ({**COORDS, v: _c(5, 6, 190, 100)}, None):
        page = _review(styled_qapp, [m], coords=coords)
        try:
            assert page._rows[0]._metric_label.text() == "90 µm"
        finally:
            page.deleteLater()


def test_unreadable_candidate_can_still_be_confirmed(styled_qapp, monkeypatch):
    """사진을 못 읽어 유사도가 없는 후보를 눈으로 보고 확정하면 앱이 꺼졌다(float(object))."""
    from PyQt6 import sip
    from aoi_verification.app.similarity import pipeline

    def boom(*_a, **_k):
        raise RuntimeError("boom")
    monkeypatch.setattr(pipeline, "extract", boom)
    dlg = M.UnmatchedReviewDialog([MissEntry("S1", "ref", REF)], {"S1": _items("S1", "val", "far", "same1")},
                                  coord_mode=True, tolerance=TOL, match_coords={"ref": COORDS})
    try:
        dlg.show()
        dlg._render_current()
        dlg._on_tile_selected(next(t.item for t in dlg._cand_tiles if t.item.path.stem == "far"))
        dlg._on_confirm()
        page = _review(styled_qapp, dlg.new_matches)
        assert page._rows[0]._metric_label.text() == KO.SCORE_FAILED
        page.deleteLater()
    finally:
        if not sip.isdeleted(dlg):          # 다 확정하면 창이 스스로 닫힌다
            dlg.deleteLater()


# ---------------------------------------------------------------------------
# 넘기는 길 — 실행 · 결과 · 여러 장비
# ---------------------------------------------------------------------------
def test_match_page_keeps_the_copy_for_this_run_only(styled_qapp):
    from aoi_verification.app import config
    from aoi_verification.app.utils.prefs import EngineMode
    from aoi_verification.app.ui.pages.match_page import MatchPage
    page = MatchPage()
    try:
        page._coord_mode = True
        page._engine_cfg = SimpleNamespace(engine=EngineMode.COORDINATE, coord_tolerance=TOL)
        page._precompute_worker = SimpleNamespace(match_coords=COORDS, failed_set=set(), classical_refs=set(),
                                                  isRunning=lambda: False)
        page._state = None
        page._precompute_signal_is_current = lambda: True
        page._on_precompute_finished()
        ctx = page.review_context()
        assert ctx.match_coords is COORDS
        page._precompute_worker = None
        page.load_state([], {}, 0.0, engine_cfg=config.DEFAULT_SIM_CONFIG)
        assert page.review_context().match_coords == {}, "지난 실행의 좌표가 남으면 다른 사진의 자리를 말한다"
        assert ctx.match_coords is COORDS, "앞 장비 구간이 떠 둔 것은 그대로여야 한다"
    finally:
        page.deleteLater()


def test_result_page_passes_the_copy_again_after_a_review(styled_qapp, monkeypatch):
    """한 번 검토하고 나면 화면을 다시 그린다 — 그때 빠뜨리면 두 번째 검토는 전부 '자리 모름' 이 된다."""
    from aoi_verification.app.models.result import FinalResult
    from aoi_verification.app.ui.pages import result_page as rp
    page = rp.ResultPage()
    opened = []

    class _Dlg:
        def __init__(self, **kw):
            opened.append(kw["match_coords"])
            self.new_matches = [MatchResult("S1", REF, Path("/val/S1/far.jpg"), 0.3)]
            self.resolved_refs = [MissEntry("S1", "ref", REF)]
    monkeypatch.setattr(M, "UnmatchedReviewDialog", _Dlg)
    monkeypatch.setattr(rp.sheets, "run", lambda *a, **k: None)
    monkeypatch.setattr(rp.sheets, "info", lambda *a, **k: None)
    try:
        res = FinalResult(mode="single", ref_machine="1", val_machine="2",
                          unmatched_refs=[MissEntry("S1", "ref", REF), MissEntry("S1", "ref", Path("/ref/S1/x.jpg"))])
        by_side = {"ref": COORDS}
        page.show_result(res, val_pool={"S1": []}, coord_mode=True, match_coords=by_side)
        page._on_review_unmatched()
        page._on_review_unmatched()
        assert opened == [by_side, by_side]
    finally:
        page.deleteLater()


def test_final_result_gives_each_side_the_copy_of_its_own_run(tmp_path):
    from aoi_verification.app.models.result import FinalResult
    from aoi_verification.app.ui import main_window as MW
    a, b, shown = {REF: 1}, {REF: 2}, {}
    win = MW.MainWindow.__new__(MW.MainWindow)
    win._scan = SimpleNamespace(common_slot_names=[], slots={})
    win._result_page = SimpleNamespace(show_result=lambda *x, **k: shown.update(k), set_equipments=lambda *x, **k: None)
    win._template_used, win._working_xlsx, win._kept_export = None, tmp_path / "a.xlsx", None
    win._review_ctx = lambda: SimpleNamespace(fast_results={}, coord_classical_refs=(), score_cache=None, coord_mode=True,
                                              tolerance=TOL, review_scores=None, match_coords=b)
    win._show_page = lambda _p: None
    win._write_run_log = lambda: None
    res = FinalResult(mode="cross", ref_machine="1", val_machine="2")
    win._ctx_a = ({}, frozenset(), a)
    win._show_final_result(res)
    assert shown["match_coords"] == {"ref": a, "val": b}
    win._ctx_a = None
    win._show_final_result(res)
    assert shown["match_coords"] == {"ref": b, "val": b}


def test_several_machines_each_use_their_own_copy(styled_qapp):
    """검증 장비 여러 대 — 같은 기준 사진도 장비 구간마다 사본이 다르다(보정값이 다르다)."""
    from aoi_verification.app.ui.pages.match_review_page import MatchReviewPage
    v = Path("/val/S1/v.jpg")
    lanes = [{"label": "A1", "val_pool": {}, "candidates_by_ref": {}, "missing": set(),
              "match_coords": {REF: _c(5, 5, 0, 0), v: _c(5, 5, 640, 0)}},
             {"label": "A2", "val_pool": {}, "candidates_by_ref": {}, "missing": set(),
              "match_coords": {REF: _c(5, 5, 0, 0), v: _c(9, 5, 640, 0)}}]
    page = MatchReviewPage()
    try:
        page.load_state([MatchResult("S1", REF, v, -640 / TOL, 0), MatchResult("S1", REF, v, 0.349, 1)],
                        coord_mode=True, tolerance=TOL, lanes=lanes)
        assert [r._metric_label.text() for r in page._rows] == ["640 µm", "34.9%"]
    finally:
        page.deleteLater()


def test_excel_and_result_counts_do_not_read_the_score(styled_qapp, isolated_cache, tmp_path):
    """엑셀 · 결과 화면에는 이 점수가 없다 — 유사도를 남기든 거리를 남기든 같은 칸이 나와야 한다."""
    openpyxl = pytest.importorskip("openpyxl")
    from aoi_verification.app.models.result import FinalResult
    from aoi_verification.app.ui.pages.result_page import ResultPage
    from aoi_verification.app.workers.exporter import ExcelExporter
    cells, labels = [], []
    for i, score in enumerate((0.349, -3.2, float("nan"))):
        res = FinalResult(mode="single", ref_machine="1호기", val_machine="2호기",
                          matches=[MatchResult("S1", tmp_path / "r.jpg", tmp_path / "v.jpg", score)])
        out = tmp_path / str(i) / "out.xlsx"
        out.parent.mkdir()
        ExcelExporter(res, dst_path=out, template_path=tmp_path / "no_template.xlsx").run()
        cells.append([[(c.coordinate, c.value, c.comment.text if c.comment else None) for row in ws.iter_rows() for c in row]
                      for ws in openpyxl.load_workbook(out)])
        page = ResultPage()
        page.show_result(res, coord_mode=True)
        labels.append([w.text() for w in page.findChildren(QLabel)])
        page.deleteLater()
    assert cells[0] == cells[1] == cells[2] and labels[0] == labels[1] == labels[2]
    assert any("r.jpg" in str(v) for sheet in cells[0] for _c, v, _n in sheet), "전제 — 매치 줄이 실렸다"
