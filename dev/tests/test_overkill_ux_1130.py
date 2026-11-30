"""Overkill 튜닝 개선(현택님 2026-11-30, 개선안 그림 2~8 · 추천안).

* [적용] 은 꼭 잡기가 달라진 Zone 만 다시 추천한다 — 다른 Zone 에서 손으로 고친 값은 그대로.
"""

from __future__ import annotations

import random

import pytest

from aoi_verification.app.threshold import preview as P
from aoi_verification.app.threshold import rules as R

T = pytest.importorskip("aoi_verification.app.ui.widgets.threshold_preview_dialog")

ZA, ZB = ("Zones", 1), ("Zones", 2)


def _zones() -> dict:
    fs = (R.Filter(R.FEATURE_AREA, 5, 30.0, 30.0, "Area"), R.Filter(R.FEATURE_WIDTH, 5, 3.0, 3.0, "Width"))
    return {z: R.Zone(z[1], f"Z{z[1]}", {20: fs}, {}) for z in (ZA, ZB)}


def _wafer(tmp_path, n: int = 200, seed: int = 0):
    rnd = random.Random(seed)
    ds = tuple(P.Defect(index=i, zone_dir="Zones", zone=1 + i % 2, bin=20, cls=20, area=rnd.uniform(31, 500),
                        width=rnd.uniform(3.1, 30), length=rnd.uniform(1, 60), contrast=rnd.uniform(1, 90),
                        x=rnd.uniform(0, 3e5), y=rnd.uniform(0, 3e5), wafer=0, by_filter=True, rtype=None, stage=None)
               for i in range(n))
    return T.WaferData(tmp_path, defects=ds, goods=(), zones=_zones(), px=(1.0, 1.0))


def _wait(dlg, qapp, limit_s=10.0):
    import time
    t0 = time.perf_counter()
    while dlg._overlay_on and time.perf_counter() - t0 < limit_s:
        qapp.processEvents()
        time.sleep(0.005)
    assert not dlg._overlay_on


@pytest.fixture
def dlg(styled_qapp, tmp_path):
    d = T.ThresholdPreviewDialog()
    d.set_wafer(_wafer(tmp_path))
    d.set_mode("auto")
    yield d
    d.deleteLater()


def _in(dlg, z):
    return [d for d in dlg._w.defects if (d.zone_dir, d.zone) == z]


def test_changed_zones_only_where_picks_differ():
    a, b = (P.Defect(index=i, zone_dir="Zones", zone=i, bin=20, cls=20, area=1.0, width=1.0, length=1.0,
                     contrast=1.0, x=0.0, y=0.0) for i in (1, 2))
    assert T._changed_zones({}, {(0, 1): a}) == {ZA}
    assert T._changed_zones({(0, 1): a}, {(0, 1): a, (0, 2): b}) == {ZB}
    assert T._changed_zones({(0, 1): a, (0, 2): b}, {(0, 2): b}) == {ZA}
    assert T._changed_zones({(0, 1): a}, {(0, 1): a}) == set()


def test_apply_in_zone_b_keeps_hand_value_in_zone_a(dlg, styled_qapp):
    pa = max(_in(dlg, ZA), key=lambda d: d.area)
    dlg._on_pick_applied({T.key_of(pa): pa}, {})
    _wait(dlg, styled_qapp)
    key_a = (*ZA, 20, R.FEATURE_AREA)
    assert key_a in dlg._ov                                     # Zone A 추천
    dlg._ov[key_a] = 77.0                                       # 그 뒤 Zone A 를 손으로 고쳤다
    pb = max(_in(dlg, ZB), key=lambda d: d.area)
    picked = {T.key_of(pa): pa, T.key_of(pb): pb}
    preview = dlg._overrides_for(list(picked.values()))
    dlg._on_pick_applied(picked, {})                            # Zone B 에서 [적용]
    _wait(dlg, styled_qapp)
    assert dlg._ov[key_a] == 77.0                               # 손값 그대로
    rec = P.recommend(list(picked.values()), dlg._w.zones, dlg._snap)[0]
    assert {k: v for k, v in dlg._ov.items() if k[:2] == ZB} == {k: v for k, v in rec.items() if k[:2] == ZB}
    assert preview == dlg._ov                                   # 고르기 창 미리보기와 결과가 같다


def test_removing_all_picks_in_zone_returns_it_to_recipe(dlg, styled_qapp):
    pa = max(_in(dlg, ZA), key=lambda d: d.area)
    dlg._on_pick_applied({T.key_of(pa): pa}, {})
    _wait(dlg, styled_qapp)
    assert any(k[:2] == ZA for k in dlg._ov)
    dlg._on_pick_applied({}, {})
    _wait(dlg, styled_qapp)
    assert not any(k[:2] == ZA for k in dlg._ov)
