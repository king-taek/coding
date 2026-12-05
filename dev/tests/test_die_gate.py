"""±1 die 이웃 게이트는 한 곳(`coords.models.DIE_GATE`)에서만 정한다 (C2, 사용자 결정 2026-12-05).

정답 도구(AOI Data Viewer VBA ``Module_Compare``)는 die 인덱스를 ``Abs(col차)<=1 And Abs(row차)<=1``
로 같은 die 로 본다.  예전엔 이 규칙을 매칭(`coord_matcher._match_neighbors`) · 좌표 보정
(`calibration._neighbors`) · Notch 자동(`notch_auto._shared_offset`) 세 곳이 각자 적었다 — 한쪽만
고치면 보정 · Notch 가 매칭과 다른 짝을 보고 값을 낸다.

동등성은 **예전 코드를 그대로 옮긴 기준 구현**과 순서까지 비교한다.  보정의 투표(`_guess_from`)는
동점이면 표가 들어온 순서로 고르므로 순서가 바뀌면 보정값이 달라질 수 있다.
"""
from __future__ import annotations

import math
import random
import re
from pathlib import Path

import pytest

from aoi_verification.app.coords import calibration as calib
from aoi_verification.app.coords.models import DefectCoord

cm = pytest.importorskip("aoi_verification.app.workers.coord_matcher")
na = pytest.importorskip("aoi_verification.app.workers.notch_auto")

_APP = Path(__file__).resolve().parents[2] / "aoi_verification" / "app"


def _rand_coords(rng, n, span=4):
    return [DefectCoord(col=rng.randint(0, span), row=rng.randint(0, span),
                        x=rng.uniform(0, 3000), y=rng.uniform(0, 3000), source="kla")
            for _ in range(n)]


# ---- 예전 코드를 그대로 옮긴 기준 구현 ------------------------------------------------
def _old_match_neighbors(ref_x, ref_y, ref_col, ref_row, val_coord_map, tol):
    tol3 = tol * 3.0 if tol > 0 else 0.0
    within3 = []
    for dc in (-1, 0, 1):
        for dr in (-1, 0, 1):
            for vpath, vx, vy in val_coord_map.get((ref_col + dc, ref_row + dr), ()):
                dist = math.hypot(ref_x - vx, ref_y - vy)
                if dist <= tol3:
                    within3.append((vpath, dist))
    return cm._select_coord_candidates(within3, tol)


def _old_neighbors(src, others, radius):
    out = []
    for key, c in others:
        if abs(c.col - src.col) > 1 or abs(c.row - src.row) > 1:
            continue
        d = math.hypot(c.x - src.x, c.y - src.y)
        if d <= radius:
            out.append((key, c, d))
    return out


def _old_shared_offset(groups, fixed):
    votes = []
    for refs, vals in groups:
        vmap = {}
        for v in vals:
            c = fixed.get(v)
            if c is not None:
                vmap.setdefault((c.col, c.row), []).append(c)
        for r in refs:
            c = fixed.get(r)
            if c is None:
                continue
            for dc in (-1, 0, 1):
                for dr in (-1, 0, 1):
                    for o in vmap.get((c.col + dc, c.row + dr), ()):
                        dx, dy = o.x - c.x, o.y - c.y
                        if dx * dx + dy * dy <= calib.SEARCH_RADIUS_UM ** 2:
                            votes.append((dx, dy))
    return calib._guess_from(votes) or (0.0, 0.0)


# ---- 동등성 ---------------------------------------------------------------------------
@pytest.mark.parametrize("seed", range(30))
def test_match_neighbors_same_as_before(seed):
    rng = random.Random(seed)
    vals = _rand_coords(rng, 40)
    vmap = {}
    for i, c in enumerate(vals):
        vmap.setdefault((c.col, c.row), []).append((Path(f"/v/{i}.jpg"), c.x, c.y))
    for r in _rand_coords(rng, 15):
        for tol in (0.0, 50.0, 400.0, 1500.0):
            assert (cm._match_neighbors(r.x, r.y, r.col, r.row, vmap, tol)
                    == _old_match_neighbors(r.x, r.y, r.col, r.row, vmap, tol))


@pytest.mark.parametrize("seed", range(30))
def test_calibration_neighbors_same_as_before(seed):
    rng = random.Random(seed)
    others = list(enumerate(_rand_coords(rng, 40)))
    for src in _rand_coords(rng, 15):
        for radius in (100.0, 900.0, calib.SEARCH_RADIUS_UM):
            assert calib._neighbors(src, others, radius) == _old_neighbors(src, others, radius)


@pytest.mark.parametrize("seed", range(30))
def test_notch_shared_offset_same_as_before(seed):
    rng = random.Random(seed)
    groups, fixed = [], {}
    for s in range(3):
        refs, vals = [], []
        base = (rng.uniform(-300, 300), rng.uniform(-300, 300))
        for i, c in enumerate(_rand_coords(rng, 25)):
            refs.append(f"r{s}_{i}")
            fixed[refs[-1]] = c
            if rng.random() < 0.7:      # 같은 결함이 어긋남만큼 옮겨진 짝 + 잡음
                vals.append(f"v{s}_{i}")
                fixed[vals[-1]] = DefectCoord(col=c.col + rng.choice((-1, 0, 0, 1)), row=c.row,
                                              x=c.x + base[0] + rng.uniform(-5, 5),
                                              y=c.y + base[1] + rng.uniform(-5, 5), source="camtek_ini")
        for i, c in enumerate(_rand_coords(rng, 10)):
            vals.append(f"n{s}_{i}")
            fixed[vals[-1]] = c
        groups.append((refs, vals))
    assert na._shared_offset(groups, fixed) == _old_shared_offset(groups, fixed)


# ---- 가드: 게이트를 다른 곳에 다시 적지 않는다 ------------------------------------------
# 같은 모양이지만 다른 규칙인 곳 — 게이트가 아니다.
_NOT_THE_GATE = {
    "coords/camtek_live.py",    # 화면 번호 시프트 후보 고리(±1, 그다음 ±2) — die 게이트와 무관
}
_GATE_SHAPES = (
    re.compile(r"\bd[cr]\s+in\s+\(\s*-1\s*,\s*0\s*,\s*1\s*\)"),
    re.compile(r"\bd[cr]\s+in\s+range\(\s*-1\s*,\s*2\s*\)"),
    re.compile(r"abs\([^()]*\.(?:col|row)\s*-[^()]*\)\s*[<>]=?\s*1\b"),
)


def test_gate_is_written_once():
    hits = []
    for py in _APP.rglob("*.py"):
        rel = py.relative_to(_APP).as_posix()
        if rel == "coords/models.py" or rel in _NOT_THE_GATE:
            continue
        text = py.read_text(encoding="utf-8")
        hits += [f"{rel}: {m.group(0)}" for rx in _GATE_SHAPES for m in rx.finditer(text)]
    assert not hits, "±1 die 게이트는 coords.models.gate_cells / in_gate 를 쓴다:\n" + "\n".join(hits)
