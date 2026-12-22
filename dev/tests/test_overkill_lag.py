"""Overkill 튜닝 — 사진 수만 장에서의 렉(슬라이더 · 사진 한 장 고르기 · [적용]).

Defect 를 하나씩 판정하던 것을 배열판(``threshold.batch``)으로, 한 장 고를 때 격자 전체를 다시 만들던 것을 표시만
바꾸는 것으로, 슬라이더 한 칸마다 다시 세던 것을 모아 세는 것으로 바꿨다.  빨라져도 **결과는 예전과 똑같아야**
한다 — 기준은 늘 ``preview.why_dropped`` / ``is_kept`` 다."""

from __future__ import annotations

import math
import random
import warnings

import pytest

from aoi_verification.app.threshold import preview as P
from aoi_verification.app.threshold import rules as R

A, W, L, C = R.FEATURE_AREA, R.FEATURE_WIDTH, R.FEATURE_LENGTH, R.FEATURE_CONTRAST
INF = math.inf


def _near(rnd, v: float) -> float:
    """v 그대로 또는 상대 1e-9 안팎 — '같은 값' 경계."""
    return v * (1 + rnd.choice((0.0, 5e-10, -5e-10, 3e-9, -3e-9)))


def _value(rnd, marks) -> float:
    r = rnd.random()
    if r < 0.45:
        return _near(rnd, rnd.choice(marks))
    if r < 0.48:
        return rnd.choice((INF, -INF, math.nan, 0.0))
    return rnd.uniform(0, 100)


def _case(rnd, key):
    marks = [rnd.uniform(1, 80) for _ in range(4)] + [float(rnd.randint(1, 60)), 139.78201638182864]

    def bound():
        return rnd.choice((rnd.choice(marks), rnd.choice(marks), 0.0, INF))

    bundles = {}
    for cls in rnd.sample(range(10, 16), rnd.randint(0, 4)):
        fs = []
        for feat in rnd.choices((A, W, L, C, 14, 45), k=rnd.randint(1, 4)):     # 같은 Feature 가 겹칠 수 있다
            lo = bound()
            fs.append(R.Filter(feat, rnd.choice((1, 2, 3, 4, 5, 6, 7, 8, 99)), lo, lo + rnd.choice((0.0, 30.0, -5.0))))
        bundles[cls] = tuple(fs)
    detect = {(pol, kind): bound() for pol in ("dark", "bright") for kind in ("area", "width", "length")
              if rnd.random() < 0.6}
    zone = R.Zone(key[1], "z", bundles, detect)
    defects = tuple(P.Defect(
        i, key[0], key[1], rnd.randint(9, 16), 1, _value(rnd, marks), _value(rnd, marks), _value(rnd, marks),
        rnd.choice((0.0, _value(rnd, marks))), 0.0, 0.0, by_filter=rnd.random() < 0.8,
        stage=rnd.choice((None, "dark", "bright")),
        blob_length=rnd.choice((None, _value(rnd, marks)))) for i in range(150))
    ov = {(*key, c, f.feature): bound() for c, fs in bundles.items() for f in fs if rnd.random() < 0.5}
    ov.update({(*key, pol, kind): bound() for pol in ("dark", "bright") for kind in ("area", "width", "length")
               if rnd.random() < 0.25})
    ov[("Other", 1, 10, A)] = 1e9                                            # 다른 Zone 의 값은 상관없다
    return zone, defects, ov


def test_batch_equals_why_dropped():
    from aoi_verification.app.threshold import batch as B

    rnd = random.Random(20261222)
    seen: set = set()
    with warnings.catch_warnings():
        warnings.simplefilter("error")                                       # numpy 경고가 새면 실패
        for t in range(600):
            key = (rnd.choice(("Zones", "Recipe2-Zones", "Recipe3-Zones")), rnd.randint(1, 4))
            zone, defects, ov = _case(rnd, key)
            zones = {} if t % 29 == 0 else {key: zone}
            batch = B.Batch(defects, zones, key)
            for o in (None, {}, ov, ov):
                codes, reasons = batch.why(o)
                got = [reasons[c - 1] if c else None for c in codes]
                want = [P.why_dropped(d, zones, o) for d in defects]
                assert got == want, (t, key, o)
                assert batch.dropped(o) == [(d, w) for d, w in zip(defects, want) if w is not None]
                for d, w in zip(defects, want):
                    seen.add(("kept" if w is None else "dropped", d.by_filter))
                    if w is not None:
                        seen.add(("why", isinstance(w[0], str), w[1]))
            if key not in zones:
                seen.add("no zone")
                continue
            if not zone.bundles:
                seen.add("no bundles")
            for d in defects:
                if d.by_filter and zone.bundles and d.bin not in zone.bundles:
                    seen.add("bin outside")
                if d.blob_length is None:
                    seen.add("no blob")
                if d.contrast == 0:
                    seen.add("contrast 0")
                if not d.by_filter and d.stage is None:
                    seen.add("no stage")
            for c, fs in zone.bundles.items():
                if any(P._ruled_out_by_own(zone, o, c) for o in zone.bundles if o != c):
                    seen.add("ruled out")
                if len({f.feature for f in fs}) < len(fs):
                    seen.add("repeated feature")
                seen |= {("ftype", f.ftype) for f in fs}
    assert {("kept", True), ("kept", False), ("dropped", True), ("dropped", False), "no zone", "no bundles",
            "bin outside", "no blob", "contrast 0", "no stage", "ruled out", "repeated feature"} <= seen
    assert {("ftype", n) for n in (1, 2, 3, 4, 5, 6, 7, 8, 99)} <= seen
    assert {("why", False, f) for f in (A, W, L, C)} <= seen
    assert {("why", True, k) for k in ("area", "width", "length")} <= seen


# ------------------------------------------------------------------ 화면
def _wafer(T, folder, n=120, seed=1):
    rnd = random.Random(seed)
    zones = {(d, i): R.Zone(i, f"Z{i}", {29: (R.Filter(A, 5, 20.0, INF),), 28: (R.Filter(W, 5, 5.0, INF),)},
                            {("dark", "area"): 20.0, ("dark", "width"): 3.0})
             for d in ("Zones", "Recipe2-Zones") for i in (1, 2)}
    ds = tuple(P.Defect(i, rnd.choice(("Zones", "Recipe2-Zones")), rnd.choice((1, 1, 2)), rnd.choice((28, 29)), 29,
                        rnd.uniform(20, 200), rnd.uniform(5, 30), 5.0, 10.0, float(i), 0.0,
                        by_filter=rnd.random() < 0.9, stage="dark") for i in range(n))
    return T.WaferData(folder, defects=ds, zones=zones, px=(1.0, 1.0),
                       photos={(0, d.index): folder / f"{d.index}.jpg" for d in ds})


@pytest.fixture
def screen(styled_qapp, tmp_path):
    T = pytest.importorskip("aoi_verification.app.ui.widgets.threshold_preview_dialog")
    dlg = T.ThresholdPreviewDialog()
    dlg.resize(1400, 900)
    dlg.set_wafer(_wafer(T, tmp_path))
    dlg._set_zone(("Zones", 1))
    yield T, dlg
    dlg.deleteLater()


def _raise_all(dlg, value=80.0):
    for d in ("Zones", "Recipe2-Zones"):
        for z in (1, 2):
            dlg._ov[(d, z, 29, A)] = value
            dlg._ov[(d, z, 28, W)] = value / 4
            dlg._ov[(d, z, "dark", "area")] = value / 2


def _check_against_brute_force(T, dlg):
    w, ov = dlg._w, dlg._ov
    for key in dlg.zone_keys():
        assert dlg.dropped(key) == [(d, why) for d in dlg._in_zone(key)
                                    if (why := P.why_dropped(d, w.zones, ov)) is not None]
        marks = [d for d in dlg._overkill.values() if (d.zone_dir, d.zone) == key]
        assert dlg._gone_in(key, ov) == sum(not P.is_kept(d, w.zones, ov) for d in marks)
    want = [T.key_of(d) for d in dlg._picked.values() if not P.is_kept(d, w.zones, ov)]
    assert sorted(T.key_of(d) for d in dlg.missed()) == sorted(want)
    picked, over = list(dlg._picked.values())[:5], list(dlg._overkill.values())
    ov2 = dlg._overrides_for(picked)
    gone = {T.key_of(d) for d in w.defects if not P.is_kept(d, w.zones, ov2)}
    assert dlg._pick_preview(picked, over) == (len(gone), sum(T.key_of(d) in gone for d in over),
                                               sum(T.key_of(d) in gone for d in picked))


def test_dialog_numbers_equal_brute_force(screen, tmp_path):
    T, dlg = screen
    ds = dlg._w.defects
    dlg._picked = {T.key_of(d): d for d in ds[:30]}
    dlg._overkill = {T.key_of(d): d for d in ds[30:70]}
    _raise_all(dlg)
    _check_against_brute_force(T, dlg)
    assert dlg.missed()
    # 제자리에서 바꿔도(개수는 그대로) 옛 결과를 쓰지 않는다
    for src in (dlg._picked, dlg._overkill):
        gone = next(k for k, d in src.items() if not P.is_kept(d, dlg._w.zones, dlg._ov))
        add = next(d for d in ds[70:] if P.is_kept(d, dlg._w.zones, dlg._ov))
        del src[gone]
        src[T.key_of(add)] = add
        _check_against_brute_force(T, dlg)
    # 목록에 없는 Defect 는 하나씩 판정한다
    stray = P.Defect(999, "Zones", 1, 29, 29, 1.0, 1.0, 1.0, 0.0, 0.0, 0.0)
    dlg._picked[T.key_of(stray)] = stray
    assert stray in dlg.missed()
    del dlg._picked[T.key_of(stray)]
    dlg.set_wafer(_wafer(T, tmp_path, n=90, seed=7))
    _raise_all(dlg, 60.0)
    _check_against_brute_force(T, dlg)


def _badges(dlg):
    return {k: (not t.badge.isHidden(), t.badge.text() if not t.badge.isHidden() else "",
                t.badge.property("pending") == "true") for k, t in dlg.tiles.items()}


def test_mark_updates_tiles_in_place(screen):
    from PyQt6.QtCore import Qt
    from PyQt6.QtTest import QTest
    T, dlg = screen
    dlg.show()
    dlg.set_mode("auto")
    tiles = dict(dlg.tiles)
    k1, k2, k3 = list(tiles)[:3]
    dlg._toggle(k1)
    band = dlg._band

    def same_as_full(n_pending):
        assert dict(dlg.tiles) == tiles and dlg._band is band and dlg._open == k1
        assert dlg.apply_btn.text() == (T._KO.OVERKILL_APPLY_FMT.format(n=n_pending) if n_pending
                                        else T._KO.OVERKILL_APPLY)
        assert dlg.cancel_btn.isHidden() == (not n_pending)
        assert dlg.mark_btns["defect"].isChecked() == (k1 in dlg._stage_picked)
        assert dlg.mark_btns["overkill"].isChecked() == (k1 in dlg._stage_over)
        light = _badges(dlg)
        dlg._render_tiles()                     # 전부 다시 그린 것과 견준다
        full = _badges(dlg)
        tiles.clear()
        tiles.update(dlg.tiles)
        return light == full

    dlg.mark(k1, "defect")
    band = dlg._band
    assert same_as_full(1)
    band = dlg._band
    assert dlg._detail_pic is not None and dlg._detail_pic[1] is band.content.findChild(T._BigPhoto)
    dlg.mark(k2, "overkill")
    assert same_as_full(2)
    band = dlg._band
    dlg.mark(k1, "overkill")
    assert same_as_full(2)
    band = dlg._band
    QTest.keyClick(dlg, Qt.Key.Key_Z)
    assert T.key_of(dlg._tile_defects[k1]) in dlg._stage_picked
    assert same_as_full(2)
    band = dlg._band
    dlg.discard_pending()
    assert same_as_full(0)
    assert not any(v[0] for v in _badges(dlg).values())


def test_slider_steps_are_coalesced(screen, styled_qapp, monkeypatch):
    T, dlg = screen
    calls = []
    real = dlg._changed
    monkeypatch.setattr(dlg, "_changed", lambda final: (calls.append(final), real(final)))
    sl, spin = dlg.sliders[(29, A)]
    zone = dlg._zone
    for i in range(1, 41):
        sl.setValue(i)
    assert len(calls) == 1                               # 첫 칸은 바로, 나머지는 모은다
    last = float(spin.text())                            # 숫자 칸은 칸마다 바로
    assert dlg._ov[(*zone, 29, A)] == pytest.approx(last, abs=0.051)
    for _ in range(100):
        if not dlg._slide_timer.isActive():
            break
        from PyQt6.QtTest import QTest
        QTest.qWait(20)
    assert len(calls) == 2 and not dlg._slide_pending
    assert dlg.drop_value.text() == f"{sum(not P.is_kept(d, dlg._w.zones, dlg._ov) for d in dlg._in_zone()):,}"

    row = []
    monkeypatch.setattr(dlg.zone_btns[zone], "set_data", lambda *a: row.append(a))
    sl.setValue(10)                                      # 바로 센다
    sl.setValue(sl.maximum())                            # 밀린 칸
    assert dlg._slide_pending
    dlg._set_zone(("Zones", 2))
    drop = sum(not P.is_kept(d, dlg._w.zones, dlg._ov) for d in dlg._in_zone(zone))
    assert row[-1][2] == drop and not dlg._slide_pending and not dlg._slide_timer.isActive()
    n = len(calls)
    sl, _spin = dlg.sliders[(29, A)]
    sl.setValue(3)
    sl.setValue(4)
    sl.sliderReleased.emit()                             # 손을 떼면 바로 · 밀린 것은 버린다
    assert calls[n:] == [False, True] and not dlg._slide_pending
