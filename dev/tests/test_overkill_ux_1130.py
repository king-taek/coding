"""Overkill 튜닝 개선(현택님 2026-11-30, 개선안 그림 2~8 · 추천안).

* [적용] 은 꼭 잡기가 달라진 Zone 만 다시 추천한다 — 다른 Zone 에서 손으로 고친 값은 그대로.
"""

from __future__ import annotations

import random
from dataclasses import replace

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


def test_header_counts_this_zone_and_all_zone_line(dlg, styled_qapp):
    """위 숫자는 모두 지금 Zone, 모든 Zone 합은 따로 한 줄(현택님 화면: Overkill 32,184 > 이 Zone 전체 29,348)."""
    a, b = _in(dlg, ZA), _in(dlg, ZB)
    dlg._overkill = {T.key_of(d): d for d in a[:5] + b[:7]}
    dlg._picked = {T.key_of(b[-1]): b[-1]}
    dlg._zone = ZA
    dlg._render_summary()
    assert dlg.ov_label.text().endswith("/5") and not dlg.pick_box.isVisibleTo(dlg)      # Zone A: Overkill 5 · 꼭 잡기 0
    assert dlg.all_zone_label.text() == T._KO.OVERKILL_STAT_ALL_ZONES.format(p=1, g=dlg._overkill_gone(dlg._ov), n=12)
    dlg._zone = ZB
    dlg._render_summary()
    assert dlg.ov_label.text().endswith("/7") and dlg.pick_label.text() == "1"


def test_gone_count_cache_matches_full_count(dlg):
    """Zone 마다 기억해 둔 수 = 처음부터 다시 센 수(기준을 바꿔도, Overkill 을 바꿔도)."""
    w = dlg._w
    dlg._overkill = {T.key_of(d): d for d in w.defects[::3]}

    def full(ov):
        return sum(1 for d in dlg._overkill.values() if not P.is_kept(d, w.zones, ov))
    for v in (30.0, 120.0, 300.0, 120.0):
        dlg._ov[(*ZA, 20, R.FEATURE_AREA)] = v
        assert dlg._overkill_gone(dlg._ov) == full(dlg._ov)
    dlg._overkill = {T.key_of(d): d for d in w.defects[::2]}          # 새 dict — 다시 나눈다
    assert dlg._overkill_gone(dlg._ov) == full(dlg._ov)


def test_pick_preview_same_as_full_count(dlg):
    """고르기 창 미리보기 — 바뀌는 Zone 만 다시 세도 모든 Defect 를 다시 센 값과 같다."""
    w = dlg._w
    dlg._ov[(*ZB, 20, R.FEATURE_WIDTH)] = 12.0                         # 다른 Zone 에 손값이 있어도
    pa = max(_in(dlg, ZA), key=lambda d: d.area)
    over = _in(dlg, ZA)[:9] + _in(dlg, ZB)[:4]
    got = dlg._pick_preview([pa], over)
    ov = dlg._overrides_for([pa])
    gone = {T.key_of(d) for d in w.defects if not P.is_kept(d, w.zones, ov)}
    assert got == (len(gone), sum(1 for d in over if T.key_of(d) in gone), 0)


def test_fill_photos_puts_each_photo_in_its_place():
    """HTML 은 사진 자리 표시로 먼저 만들고 뒤에서 채운다 — 자리마다 제 사진, 순서 · 개수 그대로."""
    from PyQt6.QtGui import QColor, QImage
    imgs = []
    for c in ("red", "blue"):
        im = QImage(8, 8, QImage.Format.Format_RGB32)
        im.fill(QColor(c))
        imgs.append(im)
    seen = []
    text = "<img src='@@AOIPHOTO1@@'><img src='@@AOIPHOTO0@@'>"
    out = T._fill_photos(text, [(imgs[0], 8), (imgs[1], 8)], lambda i, n: seen.append((i, n)))
    a, b = T._data_uri(imgs[0], 8), T._data_uri(imgs[1], 8)
    assert a and b and a != b and out == f"<img src='{b}'><img src='{a}'>"
    assert seen == [(1, 2), (2, 2)]


def test_export_puts_all_picks_but_only_samples_of_overkill(dlg, monkeypatch):
    """HTML 사진 — 꼭 잡기는 전부, Overkill 은 Zone 마다 견본만(현택님 2026-11-30 안 A).  점은 전부 남는다."""
    from aoi_verification.app.ui.widgets.report_options_dialog import ReportOptions
    w = dlg._w
    w.photos = {T.key_of(d): w.folder / f"{d.index}.jpg" for d in w.defects}
    dlg._picked = {T.key_of(d): d for d in _in(dlg, ZA)[:3]}
    dlg._overkill = {T.key_of(d): d for d in _in(dlg, ZA)[3:60] + _in(dlg, ZB)[:50]}
    calls = []
    live = dlg._live_payload(ReportOptions(drop_samples=False, keep_samples=False), lambda p, px: calls.append(p) or "x")
    n = T.EXPORT_OVERKILL_SAMPLES
    assert len(calls) == 3 + 2 * n and len(live["defects"]) == len(w.defects)
    assert sum(1 for d in live["defects"] if d["m"] == 2) == 107
    text = dlg._export_text(ReportOptions(drop_samples=False, keep_samples=False), lambda p, px=0: "x")
    assert T._KO.THRESH_EXPORT_OVERKILL_SHOWN.format(n=2 * n, m=107) in text


def test_chip_waits_with_merging_while_other_lot_loads(styled_qapp, tmp_path):
    """다른 LOT 을 읽는 동안 다 읽은 LOT 은 '레시피 다름' 이 아니라 '합치는 중'(현택님 2026-11-30)."""
    import os
    d = T.ThresholdPreviewDialog()
    try:
        lots = []
        for L in range(2):
            lot = tmp_path / f"LOT{L}"
            f = lot / "W0"
            f.mkdir(parents=True)
            d._expand[lot] = [(f, os.path.normcase(str(f)))]
            lots.append(lot)
        d._cache[d._expand[lots[0]][0][0]] = _wafer(d._expand[lots[0]][0][0])    # LOT0 만 다 읽었다
        d._roots = lots
        d._rebuild_owner()
        info = d._chip_info(lots[0], d._included())
        assert info.state == "loading" and info.progress == T._KO.OVERKILL_CHIP_MERGING
        d._cache[d._expand[lots[1]][0][0]] = _wafer(d._expand[lots[1]][0][0], seed=1)
        d._remerge()                                                             # 다 읽고 합친 뒤엔 그대로 보인다
        assert d._chip_info(lots[0], d._included()).state == "ok"
    finally:
        d.deleteLater()


def test_excluded_chip_names_the_reason_and_the_base(styled_qapp, tmp_path):
    """빠진 칩은 까닭(merge 가 적은 것)과 기준 LOT 을 보여 준다."""
    import os
    d = T.ThresholdPreviewDialog()
    try:
        lots = []
        for L in range(2):
            lot = tmp_path / f"LOT{L}"
            f = lot / "W0"
            f.mkdir(parents=True)
            d._expand[lot] = [(f, os.path.normcase(str(f)))]
            lots.append(lot)
        f0, f1 = (d._expand[x][0][0] for x in lots)
        d._cache[f0] = replace(_wafer(f0), recipe_id=("c:\\job\\a", ()))
        d._cache[f1] = replace(_wafer(f1, seed=1), recipe_id=("c:\\job\\other", ()))
        d._roots = lots
        d._rebuild_owner()
        d._remerge()
        info = d._chip_info(lots[1], d._included())
        assert info.state == "excluded" and info.reason == T._KO.OVERKILL_CHIP_EX_RECIPE
        assert T._KO.OVERKILL_CHIP_BASE.format(name="LOT0") in info.tip
        d._w.reasons[f1] = T._KO.OVERKILL_CHIP_EX_OPTICS
        assert d._chip_info(lots[1], d._included()).reason == T._KO.OVERKILL_CHIP_EX_OPTICS
        assert T._KO.OVERKILL_CHIP_BASE.format(name="LOT0") not in d._chip_info(lots[0], d._included()).tip
    finally:
        d.deleteLater()


def _in_window(dlg, app, width: int):
    """앱처럼 스크롤 영역에 끼운다 — 좁으면 가로 막대가 생기던 자리."""
    from PyQt6.QtWidgets import QScrollArea
    area = QScrollArea()
    area.setFrameShape(QScrollArea.Shape.NoFrame)
    area.setWidgetResizable(True)
    area.setWidget(dlg)
    area.resize(width, 700)
    area.show()
    for _ in range(5):
        app.processEvents()
    return area


def _mark(dlg):
    a = _in(dlg, ZA)
    dlg.mode_btns["auto"].click()
    dlg._zone = ZA
    dlg._picked = dlg._stage_picked = {T.key_of(a[0]): a[0]}
    dlg._overkill = {T.key_of(d): d for d in a[1:4]}
    dlg._stage_over = {T.key_of(d): d for d in a[1:6]}          # 고르는 중 — [적용 · 2개 바뀜] [취소]
    dlg._render_summary()


def test_save_button_stays_inside_a_1280_window(dlg, styled_qapp):
    """흠 3(2026-12-31) — 고른 뒤 요약 줄이 넓어져 [HTML로 저장] 이 창 밖으로 나갔다."""
    area = _in_window(dlg, styled_qapp, 1204)                   # 1280 창에서 접힌 메뉴를 뺀 폭
    _mark(dlg)
    for _ in range(5):
        styled_qapp.processEvents()
    assert area.horizontalScrollBar().maximum() == 0
    for b in (dlg.export_btn, dlg.reset_btn):
        right = b.mapTo(area.viewport(), b.rect().topRight()).x()
        assert right < area.viewport().width()
    area.takeWidget()


def test_wide_window_keeps_numbers_and_buttons_on_one_line(dlg, styled_qapp):
    area = _in_window(dlg, styled_qapp, 1844)                   # 1920 창
    _mark(dlg)
    for _ in range(5):
        styled_qapp.processEvents()

    def mid(w):
        return w.mapTo(dlg, w.rect().center()).y()
    assert abs(mid(dlg.keep_label) - mid(dlg.reset_btn)) <= 2
    assert area.horizontalScrollBar().maximum() == 0
    area.takeWidget()
