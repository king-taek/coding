"""기본 모드 — 사전 계산 점수가 몇 쌍만 빠졌으면 빠진 쌍만 다시 채점한다(최적화 검토 10).

예전엔 검증 사진 하나가 사전 계산에서 깨져도(잘린 JPEG 등) 그 슬롯의 기준 사진마다 검증 사진
전부를 한 스레드로 다시 채점했다.  합친 결과는 전부 다시 채점한 것과 순서 · 동점까지 같아야 한다."""
from __future__ import annotations

import os
from pathlib import Path
from types import SimpleNamespace

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
pytest.importorskip("PyQt6.QtWidgets")

from aoi_verification.app.models.slot import ImageItem  # noqa: E402
from aoi_verification.app.ui.pages import match_page as mp  # noqa: E402
from aoi_verification.app.workers.matcher import Candidate  # noqa: E402


def _vals(n=8):
    return [ImageItem(slot="S1", path=Path(f"/v/{i}.jpg"), side="val") for i in range(n)]


SCORES = [0.70, 0.90, 0.70, 0.10, 0.90, 0.55, 0.70, 0.20]      # 동점이 섞여 있다


def _full(vals, threshold):
    out = [Candidate(item=v, score=s) for v, s in zip(vals, SCORES) if s >= threshold]
    out.sort(key=lambda c: c.score, reverse=True)           # score_ref_classical 과 같은 안정 정렬
    return [(c.item.path, c.score) for c in out]


@pytest.mark.parametrize("missing", [{0}, {1, 4}, {3, 6, 7}, set(range(8))])
def test_merge_equals_a_full_rescore(missing):
    vals, thr = _vals(), 0.5
    cached = {v.path: s for i, (v, s) in enumerate(zip(vals, SCORES))
              if i not in missing and s >= thr}
    computed = [Candidate(item=vals[i], score=SCORES[i]) for i in sorted(missing)
                if SCORES[i] >= thr]
    computed.sort(key=lambda c: c.score, reverse=True)
    got = mp.merge_scores(vals, cached, computed)
    assert [(c.item.path, c.score) for c in got] == _full(vals, thr)
    assert all(c.item is vals[int(c.item.path.stem)] for c in got)   # 같은 ImageItem 객체


class _Sig:
    def __init__(self):
        self.slots = []

    def connect(self, f):
        self.slots.append(f)


def test_only_missing_pairs_go_to_the_worker(qapp, monkeypatch):
    vals = _vals()
    ref = ImageItem(slot="S1", path=Path("/r/a.jpg"), side="ref")
    seen = {}

    class _Worker:
        def __init__(self, ref_item, val_items, *, threshold, val_features, slot_cache, cfg):
            seen.update(vals=list(val_items), slot_cache=slot_cache)
            self.signals = SimpleNamespace(progress=_Sig(), done=_Sig(), failed=_Sig())
            seen["signals"] = self.signals

        def start(self):
            pass

    monkeypatch.setattr(mp, "MatcherWorker", _Worker)
    page = mp.MatchPage()
    try:
        page._threshold = 0.5
        for i, (v, s) in enumerate(zip(vals, SCORES)):
            if i != 2:                                      # 2번만 사전 계산에서 빠졌다
                page._score_cache.put("S1", ref.path, v.path, s)
        got = []
        monkeypatch.setattr(page, "_on_matcher_done", lambda c: got.append(c))
        page._launch_matcher(ref, vals)
        assert seen["vals"] == [vals[2]]
        assert seen["slot_cache"] is None        # 일부로 슬롯 특징 캐시를 채우지 않는다
        (done,) = seen["signals"].done.slots
        done([Candidate(item=vals[2], score=SCORES[2])])
        assert [(c.item.path, c.score) for c in got[0]] == _full(vals, 0.5)
    finally:
        page.deleteLater()


def test_nothing_cached_keeps_the_old_full_worker(qapp, monkeypatch):
    vals = _vals()
    ref = ImageItem(slot="S1", path=Path("/r/a.jpg"), side="ref")
    seen = {}

    class _Worker:
        def __init__(self, ref_item, val_items, *, threshold, val_features, slot_cache, cfg):
            seen.update(vals=val_items, slot_cache=slot_cache)
            self.signals = SimpleNamespace(progress=_Sig(), done=_Sig(), failed=_Sig())
            seen["signals"] = self.signals

        def start(self):
            pass

    monkeypatch.setattr(mp, "MatcherWorker", _Worker)
    page = mp.MatchPage()
    try:
        page._launch_matcher(ref, vals)
        assert seen["vals"] is vals and seen["slot_cache"] is page._slot_cache
        assert seen["signals"].done.slots == [page._on_matcher_done]
    finally:
        page.deleteLater()


@pytest.mark.parametrize("auto", [True, False])
def test_basic_precompute_releases_slot_features(qapp, monkeypatch, auto):
    """기본 모드 사전 계산은 슬롯을 끝낼 때마다 특징을 놓는다(최적화 검토 14) — 예전엔 자동
    모드(늘 이쪽)에서 모든 슬롯 특징이 실행 내내 RAM 에 남았다."""
    from dataclasses import replace
    from aoi_verification.app import config
    from aoi_verification.app.utils.prefs import EngineMode
    seen = {}

    class _Pre:
        def __init__(self, tasks, **kw):
            seen.update(kw)
            self.signals = SimpleNamespace(progress=_Sig(), slot_finished=_Sig(), finished=_Sig(),
                                           failed=_Sig(), phase=_Sig())

        def start(self):
            pass

        def isRunning(self):  # noqa: N802
            return False

    monkeypatch.setattr(mp, "SlotPrecomputeWorker", _Pre)
    page = mp.MatchPage()
    try:
        page._engine_cfg = replace(config.DEFAULT_SIM_CONFIG, engine=EngineMode.BASIC)
        page._auto_mode = auto
        ref = ImageItem(slot="S1", path=Path("/r/a.jpg"), side="ref")
        page._state = SimpleNamespace(queue=[ref], val_pool={"S1": _vals(2)})
        page._start_precompute()
        assert seen["release_after_slot"] is True
    finally:
        page._precompute_worker = None
        page.deleteLater()
