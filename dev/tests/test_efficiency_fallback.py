"""고효율 모드가 임베딩 없이 채점하면 **기본 모드와 같게** 채점하고 표식을 단다 (A1, 사용자 결정 2026-12-05).

고효율 모드의 정상 점수는 임베딩 코사인과 고전 점수를 융합해 0.80~0.98 로 매핑한 값이다.  GPU 가
없거나 임베딩이 실패한 기준 사진, 그리고 사전 계산이 실패 · 중단된 뒤 남은 기준 사진은 임베딩 없이
고전 방식으로만 채점한다.  예전엔 그 두 경로가 고효율 cfg 를 그대로 넘겨 '전체 항 + 중앙가중 0.5' —
어느 모드에도 없는 점수 — 를 냈고, 다른 줄(융합 점수)과 표식 없이 섞였다.

  · 채점은 기본 모드 설정(``config.basic_scoring``) — ORB 단독(고효율 재채점 항)이 아니다: 그 원점수
    (≈0.04)는 임계값을 거의 못 넘는다.
  · 폴백 결과는 융합 경로처럼 전부 저장하고 화면이 거른다 — '재시도' 로 임계값을 낮추면 기본 모드처럼
    후보가 더 나와야 한다.
  · 검토 화면은 그 줄에 '기본 방식 점수' 를 단다(좌표 모드의 '좌표 없음' 과 같은 통로).  전부 기본
    방식이면 척도가 섞이지 않았으니 줄 표식 없이 한 줄 안내만 한다.
  · 실패 검토 창은 지금처럼 표기 없이 기본 모드 점수다(Q2 '지금대로').
"""
from __future__ import annotations

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest

pytest.importorskip("PyQt6.QtWidgets")
cv2 = pytest.importorskip("cv2")

from aoi_verification.app import config, i18n                          # noqa: E402
from aoi_verification.app.models.result import MatchResult             # noqa: E402
from aoi_verification.app.models.slot import ImageItem                 # noqa: E402
from aoi_verification.app.ui import main_window as mw                  # noqa: E402
from aoi_verification.app.ui.pages import match_page as mp             # noqa: E402
from aoi_verification.app.ui.pages.match_review_page import MatchReviewPage  # noqa: E402
from aoi_verification.app.utils.prefs import EngineMode                # noqa: E402
from aoi_verification.app.workers import efficiency_matcher as eff     # noqa: E402
from aoi_verification.app.workers.matcher import score_ref_classical   # noqa: E402


@pytest.fixture(scope="module")
def qapp(styled_qapp):
    return styled_qapp


def _setup_cfg(engine):
    """설정 화면이 실제로 만드는 cfg — 비교 기준이 파생값이면 같은 말 되풀이가 된다."""
    fake = SimpleNamespace(_input=SimpleNamespace(engine_mode=engine))
    return mw.MainWindow._make_sim_cfg(fake)


def _mk(path, seed):
    rng = np.random.default_rng(seed)
    cv2.imwrite(str(path), (rng.random((48, 48, 3)) * 255).astype(np.uint8))


def _items(tmp_path, n_ref=2, n_val=4):
    refs = [ImageItem(slot="S1", path=tmp_path / f"r{i}.jpg", side="ref") for i in range(n_ref)]
    vals = [ImageItem(slot="S1", path=tmp_path / f"v{i}.jpg", side="val") for i in range(n_val)]
    for k, it in enumerate(refs + vals):
        _mk(it.path, 100 + k)
    return refs, vals


def _fake_embed(skip=()):
    def embed(paths, **kw):
        out = {}
        for p in paths:
            if Path(p).name in skip:
                continue
            v = np.random.default_rng(abs(hash(Path(p).name)) % 9973).normal(size=16).astype(np.float32)
            out[Path(p)] = v / (np.linalg.norm(v) + 1e-9)
        return out
    return embed


# ---- 채점 설정 -------------------------------------------------------------------------
def test_basic_scoring_is_what_the_setup_screen_builds_for_basic_mode():
    basic, effc = _setup_cfg(EngineMode.BASIC), _setup_cfg(EngineMode.EFFICIENCY)
    assert effc.rerank_components == frozenset({"orb"}) and effc.orb_center_weight > 0
    got = config.basic_scoring(effc)
    assert got.rerank_components == basic.rerank_components
    assert got.orb_center_weight == basic.orb_center_weight
    # 그 밖은 고효율 설정 그대로 — 특징 캐시 키가 같아 이미 뽑은 특징을 쓴다.
    assert replace(got, rerank_components=effc.rerank_components,
                   orb_center_weight=effc.orb_center_weight) == effc
    assert got.cache_extra("ref") == effc.cache_extra("ref")


def test_fallback_scores_like_basic_mode_and_keeps_every_candidate(qapp, tmp_path):
    refs, vals = _items(tmp_path, n_ref=1)
    effc = _setup_cfg(EngineMode.EFFICIENCY)
    sched = eff.EfficiencyScheduler([("S1", refs, vals)], cfg=effc, threshold=0.99, results={})
    from concurrent.futures import ThreadPoolExecutor
    sched._pool = ThreadPoolExecutor(2)
    try:
        cands, basic = sched._rerank_one(refs[0], vals, None, {}, {Path(v.path): v for v in vals}, None)
    finally:
        sched._pool.shutdown()
    assert basic is True
    want = score_ref_classical(refs[0], vals, threshold=0.0, cfg=_setup_cfg(EngineMode.BASIC))
    assert sorted(cands) == sorted((c.item.path, c.score) for c in want)
    assert len(cands) == len(vals)          # 임계값(0.99)으로 미리 거르지 않는다 — 화면이 거른다


def test_only_refs_scored_without_embedding_are_marked(qapp, tmp_path, monkeypatch):
    refs, vals = _items(tmp_path)
    monkeypatch.setattr(eff._ov, "available_units", lambda: ["GPU"])
    monkeypatch.setattr(eff._ov, "compile_model_on", lambda mk, dev, batch=1: object())
    monkeypatch.setattr(eff._ov, "device_embed", _fake_embed(skip={"r1.jpg"}))
    results = {}
    sched = eff.EfficiencyScheduler([("S1", refs, vals)], cfg=_setup_cfg(EngineMode.EFFICIENCY),
                                    threshold=0.5, results=results)
    sched._run()
    assert sched.classical_refs == {("S1", Path(refs[1].path))}
    fused = [s for _, s in results[("S1", Path(refs[0].path))]]
    assert 0.80 - 1e-6 <= max(fused) <= 0.98 + 1e-6            # 이 줄은 융합 점수


def test_no_gpu_marks_every_ref(qapp, tmp_path, monkeypatch):
    refs, vals = _items(tmp_path)
    monkeypatch.setattr(eff._ov, "available_units", lambda: [])
    sched = eff.EfficiencyScheduler([("S1", refs, vals)], cfg=_setup_cfg(EngineMode.EFFICIENCY),
                                    threshold=0.5, results={})
    sched._run()
    assert sched.classical_refs == {("S1", Path(r.path)) for r in refs}


# ---- 매칭 화면: 사전 계산 결과가 없는 기준 사진(실패 · 중단 뒤) ------------------------
def test_efficiency_without_precomputed_result_scores_basic_and_marks(qapp, tmp_path, monkeypatch):
    refs, vals = _items(tmp_path, n_ref=1)
    seen = {}

    class _Worker:
        def __init__(self, ref, val_items, *, threshold, val_features, slot_cache, cfg):
            seen["cfg"] = cfg
            self.signals = SimpleNamespace(progress=_Sig(), done=_Sig(), failed=_Sig())

        def start(self):
            seen["started"] = True

    monkeypatch.setattr(mp, "MatcherWorker", _Worker)
    page = mp.MatchPage()
    try:
        page._engine_cfg = _setup_cfg(EngineMode.EFFICIENCY)
        page._efficiency_mode = page._fast_mode = True
        page._launch_matcher(refs[0], vals)
        assert seen.get("started")
        assert seen["cfg"].rerank_components is None and seen["cfg"].orb_center_weight == 0.0
        assert ("S1", refs[0].path) in page.review_context().coord_classical_refs
    finally:
        page.deleteLater()


class _Sig:
    def connect(self, *_a):
        pass


def test_review_context_carries_marks_only_for_coord_and_efficiency(qapp):
    page = mp.MatchPage()
    try:
        page._coord_classical_refs = {("S1", Path("/r/a.jpg"))}
        for engine, carried in ((EngineMode.EFFICIENCY, True), (EngineMode.COORDINATE, True),
                                (EngineMode.BASIC, False)):
            page._engine_cfg = replace(config.DEFAULT_SIM_CONFIG, engine=engine)
            assert bool(page.review_context().coord_classical_refs) is carried, engine
    finally:
        page.deleteLater()


# ---- 검토 화면 -----------------------------------------------------------------------
_A = MatchResult(slot="A", ref_path=Path("/tmp/r1.png"), val_path=Path("/tmp/v1.png"), score=0.95)
_B = MatchResult(slot="A", ref_path=Path("/tmp/r2.png"), val_path=Path("/tmp/v2.png"), score=0.30)


def _review(qapp, matches, classical):
    page = MatchReviewPage()
    page.load_state(matches, coord_mode=False, coord_classical_refs=classical)
    page.resize(1200, 700)
    page.show()
    for _ in range(5):
        qapp.processEvents()
    return page


def _tag_texts(row):
    from PyQt6.QtWidgets import QLabel
    return {w.text() for w in row.findChildren(QLabel) if w.property("role") == "warn"}


def test_combined_multi_device_review_tags_only_that_devices_row(qapp):
    """다중 검증 장비 — 장비 2 구간에서만 기본 방식으로 채점한 기준 사진은 장비 2 줄에만 표식(장비 1 줄은 아님)."""
    import dataclasses
    a1, a2 = _A, dataclasses.replace(_A, equip=1)
    page = _review(qapp, [a1, a2], ((1, "A", Path("/tmp/r1.png")),))
    try:
        rows = {r.match.equip: r for r in page._rows}
        assert rows[1].no_coord and not rows[0].no_coord
        assert page.no_coord_banner.text() == i18n.KO.REVIEW_FALLBACK_BANNER_FMT.format(side=i18n.KO.COL_REF, n=1)
    finally:
        page.deleteLater()


def test_mixed_efficiency_run_tags_the_fallback_row(qapp):
    page = _review(qapp, [_A, _B], (("A", Path("/tmp/r2.png")),))
    try:
        assert page.no_coord_banner.text() == i18n.KO.REVIEW_FALLBACK_BANNER_FMT.format(side=i18n.KO.COL_REF, n=1)
        rows = {r.match.ref_path.name: r for r in page._rows}
        assert rows["r2.png"].no_coord and not rows["r1.png"].no_coord
        assert i18n.KO.REVIEW_FALLBACK_TAG in _tag_texts(rows["r2.png"])
        assert i18n.KO.REVIEW_NO_COORD_TAG not in _tag_texts(rows["r2.png"])
        assert "µm" not in rows["r2.png"]._val_score_label.text()
    finally:
        page.close()


def test_all_fallback_run_has_one_line_and_no_row_tags(qapp):
    page = _review(qapp, [_A, _B], (("A", Path("/tmp/r1.png")), ("A", Path("/tmp/r2.png"))))
    try:
        assert page.no_coord_banner.isVisibleTo(page)
        assert page.no_coord_banner.text() == i18n.KO.REVIEW_FALLBACK_ALL
        assert not any(r.no_coord for r in page._rows)
    finally:
        page.close()


@pytest.mark.parametrize("coord_mode", [False, True])
def test_banner_names_the_left_column_in_cross_check_second_pass(qapp, coord_mode):
    """교차검증 2차(검증 → 기준)는 왼쪽 열이 검증 사진이다 — 배너가 '기준 사진' 이라 하면 틀린다
    (직접 실행 점검에서 발견, 좌표 모드 배너도 같은 잘못이었다)."""
    page = MatchReviewPage()
    try:
        page.set_reverse(True, cross=True)
        page.load_state([_A, _B], coord_mode=coord_mode, coord_classical_refs=(("A", Path("/tmp/r2.png")),))
        assert "검증 사진" in page.no_coord_banner.text()
        assert "기준 사진" not in page.no_coord_banner.text()
        page.set_reverse(False)
        page.load_state([_A, _B], coord_mode=coord_mode, coord_classical_refs=(("A", Path("/tmp/r2.png")),))
        assert "기준 사진" in page.no_coord_banner.text()
    finally:
        page.close()


def test_failure_review_window_stays_unlabelled():
    """Q2 '지금대로' — 실패 검토 창은 고효율 세션에서도 기본 모드 점수 그대로, 표식을 달지 않는다."""
    from aoi_verification.app.ui.widgets import unmatched_review_dialog as urd
    src = Path(urd.__file__).read_text(encoding="utf-8")
    assert "REVIEW_FALLBACK" not in src
    assert urd._reuses_coord_scores(False, False, {("A", Path("/r")): [(Path("/v"), 0.9)]}, "A",
                                    Path("/r"), classical_refs={("A", Path("/r"))}) is False
