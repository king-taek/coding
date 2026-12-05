"""좌표 없는 기준 사진의 고전 채점 — 검증 특징을 슬롯마다 한 번 읽고 여러 스레드로(최적화 검토 11).

예전엔 기준 한 장씩, 장마다 검증 사진 특징을 디스크에서 다시 읽었다.  점수 · 후보 순서 · 실패
표식은 한 장씩 부른 `score_ref_classical` 과 같아야 한다."""
from __future__ import annotations

from pathlib import Path

import numpy as np
import pytest

pytest.importorskip("PyQt6.QtWidgets")
cv2 = pytest.importorskip("cv2")

from aoi_verification.app.models.slot import ImageItem  # noqa: E402
from aoi_verification.app.similarity import pipeline  # noqa: E402
from aoi_verification.app.workers import coord_matcher as CM  # noqa: E402
from aoi_verification.app.workers.matcher import score_ref_classical  # noqa: E402


def _img(path: Path, seed: int) -> ImageItem:
    rng = np.random.default_rng(seed)
    base = (rng.random((120, 120, 3)) * 255).astype(np.uint8)
    cv2.imwrite(str(path), cv2.GaussianBlur(base, (5, 5), 0))
    return path


class _C:
    def __init__(self, col, row, x, y):
        self.col, self.row, self.x, self.y = col, row, x, y


def test_parallel_fallback_matches_one_by_one(tmp_path, monkeypatch):
    refs = [ImageItem("S1", _img(tmp_path / f"r{i}.png", i), "ref") for i in range(5)]
    vals = [ImageItem("S1", _img(tmp_path / f"v{i}.png", 100 + i % 3), "val") for i in range(6)]
    broken = ImageItem("S1", tmp_path / "r_broken.png", "ref")
    broken.path.write_bytes(b"not an image")
    with_coord = refs[0]
    monkeypatch.setattr(CM, "_resolve_batch", lambda paths, progress=None: {
        with_coord.path: _C(1, 1, 0.0, 0.0), vals[0].path: _C(1, 1, 10.0, 0.0)})
    fallback = refs[1:] + [broken]

    want = {r.path: [(c.item.path, float(c.score))
                     for c in score_ref_classical(r, vals, threshold=0.0)] for r in refs[1:]}

    calls = []
    real = pipeline.extract

    def _count(path, *a, **kw):
        calls.append((Path(path), kw.get("side")))
        return real(path, *a, **kw)
    monkeypatch.setattr(pipeline, "extract", _count)
    progress = []
    results: dict = {}
    sched = CM.CoordScheduler([("S1", [with_coord, *fallback], vals)], results=results)
    sched.signals.progress.connect(lambda d, t: progress.append(d))
    sched._run()

    for r in refs[1:]:
        assert results[("S1", r.path)] == want[r.path]        # 같은 점수 · 같은 순서
        assert ("S1", r.path) in sched.classical_refs
    assert results[("S1", broken.path)] == []                 # 못 읽는 기준 — 그것만 실패
    assert ("S1", broken.path) in sched.failed_set
    val_reads = [p for p, side in calls if side == "val"]
    assert sorted(val_reads) == sorted(v.path for v in vals)  # 검증 특징은 슬롯마다 한 번
    assert list(results) [:1] == [("S1", with_coord.path)]
    assert [k[1] for k in list(results)[1:]] == [r.path for r in fallback]   # 기준 순서대로 기록
    tail = progress[progress.index(0):]                       # 매칭 구간(쌍 단위) — 뒤로 가지 않는다
    assert tail == sorted(tail)
