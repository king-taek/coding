"""SlotFeatureCache — RAM 캐시 / 활성 슬롯 / lookahead 정리."""

from __future__ import annotations

from pathlib import Path
from typing import List


from aoi_verification.app.models.slot import ImageItem
from aoi_verification.app.similarity.slot_features import SlotFeatureCache


def _items(slot: str, n: int) -> List[ImageItem]:
    return [ImageItem(slot=slot, path=Path(f"/tmp/{slot}/{i}.jpeg"), side="val")
            for i in range(n)]


def test_empty_cache_state(isolated_cache):
    c = SlotFeatureCache()
    assert c.active_slot() is None
    assert c.has("S1") is False
    assert c.size() == 0
    assert c.get_features("S1") is None


def test_build_failure_returns_empty_dict(isolated_cache, monkeypatch):
    """모든 sim.extract 가 실패하면 빈 dict."""
    from aoi_verification.app.similarity import pipeline

    def boom(*_a, **_kw):
        raise RuntimeError("no image")

    monkeypatch.setattr(pipeline, "extract", boom)
    c = SlotFeatureCache()
    out = c.build("S1", _items("S1", 3))
    assert out == {}
    assert c.has("S1") is True   # 슬롯은 존재 (빈 dict 로 표시)


def test_build_uses_pipeline_extract(isolated_cache, monkeypatch):
    """build 가 path 마다 extract 를 호출하고 dict 에 저장."""
    from aoi_verification.app.similarity import pipeline

    captured = []

    class FakeFeat:
        def __init__(self, p):
            self.path = p

    def fake_extract(p, **_kw):
        captured.append(p)
        return FakeFeat(p)

    monkeypatch.setattr(pipeline, "extract", fake_extract)
    c = SlotFeatureCache()
    items = _items("S1", 3)
    out = c.build("S1", items)
    assert len(out) == 3
    assert all(it.path in out for it in items)
    # 두 번째 build 는 멱등 — extract 가 다시 호출되지 않아야.
    captured.clear()
    out2 = c.build("S1", items)
    assert captured == []
    assert len(out2) == 3


def test_set_active_drops_other_slots(isolated_cache, monkeypatch):
    from aoi_verification.app.similarity import pipeline
    monkeypatch.setattr(pipeline, "extract", lambda p, **_kw: object())

    c = SlotFeatureCache(keep_lookahead=False)
    c.build("S1", _items("S1", 2))
    c.build("S2", _items("S2", 2))
    assert sorted(c.known_slots()) == ["S1", "S2"]
    c.set_active("S2")
    assert c.known_slots() == ["S2"]
    assert c.active_slot() == "S2"


def test_lookahead_kept_when_enabled(isolated_cache, monkeypatch):
    from aoi_verification.app.similarity import pipeline
    monkeypatch.setattr(pipeline, "extract", lambda p, **_kw: object())

    c = SlotFeatureCache(keep_lookahead=True)
    c.build("A", _items("A", 1))
    c.build("B", _items("B", 1))
    c.set_lookahead("B")
    c.build("C", _items("C", 1))
    c.set_active("C")
    # active=C + lookahead=B 유지, A 제거.
    assert sorted(c.known_slots()) == ["B", "C"]


def test_clear_resets_everything(isolated_cache, monkeypatch):
    from aoi_verification.app.similarity import pipeline
    monkeypatch.setattr(pipeline, "extract", lambda p, **_kw: object())

    c = SlotFeatureCache()
    c.build("S1", _items("S1", 2))
    assert c.size() == 2
    c.clear()
    assert c.size() == 0
    assert c.active_slot() is None
    assert c.known_slots() == []


def test_release_drops_single_slot(isolated_cache, monkeypatch):
    """``release(slot)`` 은 그 슬롯의 features 만 RAM 에서 폐기 — 점수 캐시는 별도."""
    from aoi_verification.app.similarity import pipeline
    monkeypatch.setattr(pipeline, "extract", lambda p, **_kw: object())

    c = SlotFeatureCache(keep_lookahead=False)
    c.build("S1", _items("S1", 2))
    c.build("S2", _items("S2", 2))
    c.set_active("S2")
    c.set_lookahead("S2")
    c.release("S2")
    assert c.has("S2") is False
    assert c.active_slot() is None
    # S1 은 set_active 의 자동 정리로 이미 사라졌어야.
    assert c.known_slots() == []


def test_streaming_precompute_releases_and_signals(isolated_cache, monkeypatch):
    """``release_after_slot=True`` 시 슬롯마다 features 가 사라지고
    ``slot_finished`` 시그널이 순서대로 emit 되는지 (백그라운드 스트리밍)."""
    from aoi_verification.app.similarity import pipeline
    from aoi_verification.app.similarity.slot_features import SlotScoreCache
    from aoi_verification.app.workers.slot_precompute import (
        SlotPrecomputeWorker,
    )

    # 가짜 feature / score — 실제 이미지 없어도 동작.
    monkeypatch.setattr(pipeline, "extract", lambda p, **_kw: object())
    monkeypatch.setattr(pipeline, "score", lambda a, b, **_kw: 0.5)

    cache = SlotFeatureCache(keep_lookahead=False)
    scores = SlotScoreCache()
    tasks = [
        ("S1", _items("S1", 2), _items("S1", 2)),
        ("S2", _items("S2", 2), _items("S2", 2)),
        ("S3", _items("S3", 2), _items("S3", 2)),
    ]
    worker = SlotPrecomputeWorker(
        tasks, cache, scores, release_after_slot=True,
    )

    finished_slots: list[tuple[str, int, int]] = []
    worker.signals.slot_finished.connect(
        lambda s, i, t: finished_slots.append((s, i, t))
    )
    # QThread 의 run() 을 메인 스레드에서 동기 호출 (기존 테스트와 동일 패턴).
    worker.run()

    assert finished_slots == [("S1", 1, 3), ("S2", 2, 3), ("S3", 3, 3)]
    # 슬롯 features 는 모두 해제, 점수 12 개 (3 slot × 2 ref × 2 val) 보존.
    assert cache.known_slots() == []
    assert scores.size() == 12


def test_worker_signal_disconnect_blocks_late_emit(isolated_cache, monkeypatch):
    """워커의 시그널을 disconnect 한 뒤 늦은 emit 이 도착해도 핸들러로
    라우팅되지 않는다 (이전 워커의 race 가 새 워커 상태를 망가뜨리는 것 방지)."""
    from aoi_verification.app.similarity import pipeline
    from aoi_verification.app.similarity.slot_features import SlotScoreCache
    from aoi_verification.app.workers.slot_precompute import (
        SlotPrecomputeWorker,
    )

    monkeypatch.setattr(pipeline, "extract", lambda p, **_kw: object())
    monkeypatch.setattr(pipeline, "score", lambda a, b, **_kw: 0.5)

    cache = SlotFeatureCache(keep_lookahead=False)
    scores = SlotScoreCache()
    worker = SlotPrecomputeWorker(
        [("S1", _items("S1", 1), _items("S1", 1))],
        cache, scores, release_after_slot=True,
    )
    received: list[tuple] = []
    worker.signals.slot_finished.connect(
        lambda s, i, t: received.append(("slot_finished", s, i, t))
    )
    worker.signals.finished.connect(
        lambda: received.append(("finished",))
    )

    # _stop_precompute_worker 가 하는 일과 동일 — 모든 시그널 disconnect.
    worker.signals.slot_finished.disconnect()
    worker.signals.finished.disconnect()

    # 정지 후에 워커가 ‘늦게’ emit 했다고 가정.
    worker.signals.slot_finished.emit("S1", 1, 1)
    worker.signals.finished.emit()

    assert received == [], (
        "disconnect 이후의 emit 은 어떤 핸들러로도 라우팅되지 않아야 함"
    )


# ── 특징은 여러 스레드가 나눠 뽑는다(2026-12-22, 사용자 PC 실측 초당 18 → 114장) ───────────────────
def test_extract_each_keeps_order_and_leaves_failures_out(monkeypatch, caplog):
    import time

    from aoi_verification.app.similarity import pipeline, slot_features as sf

    def fake(p, **kw):
        i = int(p.stem)
        time.sleep(0.02 if i == 0 else 0)                  # 첫 장이 가장 늦게 끝나도 순서는 그대로
        if i == 3:
            raise OSError("못 읽음")
        return (p, kw["side"])

    monkeypatch.setattr(pipeline, "extract", fake)
    items = _items("S", 6)
    got = list(sf.extract_each(items, side="ref", failed="실패: %s"))
    assert [it for it, _f in got] == items
    assert [f for _it, f in got] == [None if i == 3 else (it.path, "ref") for i, it in enumerate(items)]
    assert [r.getMessage() for r in caplog.records] == [f"실패: {items[3].path}"]


def test_extract_each_stops_when_the_caller_stops(monkeypatch):
    import time

    from aoi_verification.app.similarity import pipeline, slot_features as sf

    done = []

    def fake(p, **_kw):
        if int(p.stem):
            time.sleep(0.2)
        done.append(p)

    monkeypatch.setattr(pipeline, "extract", fake)
    for _ in sf.extract_each(_items("S", 500), failed="%s"):
        break                                               # [중지] — 남은 사진은 뽑지 않는다
    assert len(done) <= 1 + 2 * sf._worker_count()


def test_extract_each_does_not_hold_the_caller_after_it_stops(monkeypatch):
    """[중지] 는 뽑던 사진이 끝나기를 기다리지 않는다 — 느린 NAS 에서 한 장이 몇 초여도 바로 돌아온다."""
    import time

    from aoi_verification.app.similarity import pipeline, slot_features as sf

    monkeypatch.setattr(pipeline, "extract", lambda p, **_kw: time.sleep(2 if int(p.stem) else 0))
    got = sf.extract_each(_items("S", 50), failed="%s")
    next(got)
    t0 = time.monotonic()
    got.close()
    assert time.monotonic() - t0 < 1


def test_closing_the_app_does_not_wait_for_the_remaining_photos():
    """특징을 뽑는 도중 창을 닫으면 프로세스가 바로 끝난다 — 스레드 풀이면 줄 선 사진을 다 뽑을 때까지 남는다."""
    import subprocess
    import sys
    import time

    code = ("import sys, threading, time; sys.path.insert(0, sys.argv[1])\n"
            "from pathlib import Path\n"
            "from aoi_verification.app.models.slot import ImageItem\n"
            "from aoi_verification.app.similarity import pipeline, slot_features as sf\n"
            "pipeline.extract = lambda p, **kw: time.sleep(0.2)\n"
            "sf._worker_count = lambda: 2\n"
            "items = [ImageItem(slot='S', path=Path(f'/x/{i}.jpg'), side='val') for i in range(100)]\n"
            "threading.Thread(target=lambda: list(sf.extract_each(items, failed='%s')), daemon=True).start()\n"
            "time.sleep(1); print(time.time(), flush=True)\n")
    root = str(Path(__file__).resolve().parents[2])
    got = subprocess.run([sys.executable, "-c", code, root], capture_output=True, text=True, timeout=60)
    assert got.returncode == 0, got.stderr
    assert time.time() - float(got.stdout) < 5                                     # 다 뽑으면 9초다


def test_parallel_features_equal_one_by_one(isolated_cache, tmp_path):
    """실제 추출(CLAHE · pHash · ORB) 값이 한 장씩 뽑은 것과 비트까지 같다."""
    import shutil

    import numpy as np
    import pytest

    cv2 = pytest.importorskip("cv2")
    from aoi_verification.app.similarity import pipeline, slot_features as sf
    from aoi_verification.app.utils import paths

    rng = np.random.default_rng(0)
    items = []
    for i in range(12):
        img = cv2.GaussianBlur(rng.integers(0, 255, (300, 400, 3), np.uint8), (0, 0), 2)
        p = tmp_path / f"{i}.png"
        cv2.imwrite(str(p), img)
        items.append(ImageItem(slot="S", path=p, side="val"))
    alone = {it.path: pipeline.extract(it.path, side="val") for it in items}
    shutil.rmtree(paths.feature_cache_dir())                # 저장해 둔 값을 읽는 것이 아니라 다시 계산하게
    together = sf.SlotFeatureCache().build("S", items)
    assert list(together) == list(alone)
    for p, a in alone.items():
        b = together[p]
        assert a.orb_kp == b.orb_kp > 0
        for name in ("phash", "orb_desc", "orb_xy", "roi_gray"):
            assert np.array_equal(getattr(a, name), getattr(b, name)), name
