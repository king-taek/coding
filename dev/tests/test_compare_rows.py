"""좌우 비교 창에서 창을 닫지 않고 다음 쌍으로(현택님 고르심 2026-12-31) — 매치 검토에서 연 창만."""

from __future__ import annotations

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from pathlib import Path

import pytest

pytest.importorskip("PyQt6.QtWidgets")
Image = pytest.importorskip("PIL.Image")

from PyQt6.QtCore import Qt                                              # noqa: E402
from PyQt6.QtTest import QTest                                           # noqa: E402
from PyQt6.QtWidgets import QApplication                                 # noqa: E402

from aoi_verification.app.models.result import MatchResult               # noqa: E402
from aoi_verification.app.models.slot import ImageItem                   # noqa: E402
from aoi_verification.app.ui.pages import match_review_page as M         # noqa: E402
from aoi_verification.app.ui.widgets import side_by_side_viewer as S     # noqa: E402

COLORS = {f"{k}{i}": (20 + 60 * i, 200 if k == "r" else 40, {"r": 30, "v": 90, "w": 160}[k])
          for i in range(4) for k in "rvw"}


@pytest.fixture
def page(styled_qapp, tmp_path):
    """네 줄 — 줄마다 지금 짝 v 와 다른 후보 w 하나."""
    def photo(name) -> Path:
        p = tmp_path / f"{name}.png"
        Image.new("RGB", (64, 48), COLORS[name]).save(p)
        return p
    p = M.MatchReviewPage()
    p.resize(1200, 420)
    ms, cands = [], {}
    for i in range(4):
        r, v, w = photo(f"r{i}"), photo(f"v{i}"), photo(f"w{i}")
        ms.append(MatchResult(slot=f"W{i}", ref_path=r, val_path=v, score=0.9 - i / 10))
        cands[(f"W{i}", r.name)] = [(ImageItem(f"W{i}", v, "val"), .9 - i / 10), (ImageItem(f"W{i}", w, "val"), .2)]
    p.load_state(ms, candidates_by_ref=cands)
    p.show()
    for _ in range(5):
        QApplication.processEvents()
    yield p
    p.deleteLater()


def _in_window(monkeypatch, page, row: int, script, start: int = 0) -> None:
    """그 줄의 [크게 보기] 를 눌러 뜬 창에서 ``script(창)`` 을 하고 닫는다."""
    ran = []

    def run(viewer, **_k):
        viewer.show()
        QApplication.processEvents()
        try:
            script(viewer)
            ran.append(None)
        except AssertionError as e:         # 슬롯 안에서 던지면 PyQt 가 프로세스를 끝낸다 — 밖에서 다시 던진다
            ran.append(e)
        viewer.close()
        return 0
    monkeypatch.setattr(M.sheets, "run", run)
    page._visible_rows()[row]._open_compare(start)
    assert ran
    if ran[0] is not None:
        raise ran[0]


def _names(v) -> tuple:
    return v._ref_path.stem, v._current_item().path.stem, v.pos_label.text()


def _color(pane) -> tuple:
    c = pane._pix.toImage().pixelColor(5, 5)
    return c.red(), c.green(), c.blue()


def _near(a, b) -> bool:
    return all(abs(x - y) <= 6 for x, y in zip(a, b))


def test_walks_the_list_order_and_stops_at_both_ends(page, monkeypatch):
    def script(v):
        assert _names(v) == ("r1", "v1", "줄 2 / 4 · 후보 1 / 2")
        v.btn_row_next.click()
        assert _names(v) == ("r2", "v2", "줄 3 / 4 · 후보 1 / 2")
        assert _near(_color(v._ref_pane), COLORS["r2"]) and _near(_color(v._cand_pane), COLORS["v2"])
        v.btn_row_next.click()
        assert _names(v)[0] == "r3" and not v.btn_row_next.isEnabled()
        v.row_step.emit(1)                                   # 끝에서 처음으로 돌아가지 않는다
        assert _names(v)[0] == "r3"
        for _ in range(3):
            v.btn_row_prev.click()
        assert _names(v)[0] == "r0" and not v.btn_row_prev.isEnabled()
    before = [m.key for m in page.all_matches()]
    _in_window(monkeypatch, page, 1, script)
    assert [m.key for m in page.all_matches()] == before and page.unmatched_keys() == set(), \
        "지나가기만 했는데 판정이 바뀌었다"
    assert page._current_row is page._visible_rows()[0], "목록은 마지막에 보던 줄에 있어야 한다"


def test_opening_one_row_and_closing_leaves_the_list_alone(page, monkeypatch):
    _in_window(monkeypatch, page, 2, lambda v: None)
    assert page._current_row is None


def test_the_last_seen_row_is_scrolled_into_view(page, monkeypatch):
    def script(v):
        for _ in range(3):
            v.btn_row_next.click()
    _in_window(monkeypatch, page, 0, script)
    row, vp = page._visible_rows()[3], page._scroll.viewport()
    top = row.mapTo(vp, row.rect().topLeft()).y()
    assert 0 <= top and top + row.height() <= vp.height() + 1


def test_changes_go_to_the_row_on_screen(page, monkeypatch):
    """넘긴 뒤에 고른 것이 앞 줄에 적용되면 안 된다 — 바꾸면 줄이 새로 만들어지므로 그 뒤로도 본다."""
    def script(v):
        v._next()
        v._fire_action()                                      # 첫 줄: 후보 w0 으로
        assert v.isVisible(), "고른 뒤에도 창은 그대로다"
        assert _names(v) == ("r0", "w0", "줄 1 / 4 · 후보 1 / 2") and not v.btn_action.isEnabled()
        v._fire_action()                                      # 이어 누른 Enter 는 아무것도 바꾸지 않는다
        v.btn_row_next.click()
        assert v._cand_pane._crossed.isVisible()              # 둘째 줄은 목록에서 '매치 없음' 으로 둔 줄
        v.btn_row_next.click()
        assert not v._cand_pane._crossed.isVisible()
        v._next()
        v._fire_action()                                      # 셋째 줄: 후보 w2 로
        v.btn_row_prev.click()
        assert v._cand_pane._crossed.isVisible()
        v.btn_row_prev.click()
        assert _names(v)[:2] == ("r0", "w0"), "바꾼 줄로 돌아오면 바꾼 짝이 보인다"
    page._on_toggle(page._visible_rows()[1].match)
    _in_window(monkeypatch, page, 0, script)
    assert [m.val_path.stem for m in page.all_matches()] == ["w0", "v1", "w2", "v3"]
    assert {k[0] for k in page.unmatched_keys()} == {"W1"}
    rows = page._visible_rows()
    assert [r.match.ref_path.stem for r in rows] == ["r0", "r1", "r2", "r3"]
    assert [r._is_unmatched for r in rows] == [False, True, False, False]
    assert rows[0]._val_img.path.stem == "w0"


def test_no_match_row_comes_back_when_a_candidate_is_matched(page, monkeypatch):
    for r in page._visible_rows()[:2]:
        page._on_toggle(r.match)

    def script(v):
        assert v._cand_pane._crossed.isVisible() and v.btn_action.isEnabled()
        v._fire_action()                                      # 지금 짝 그대로 되살린다
        assert not v._cand_pane._crossed.isVisible()
        v.btn_row_next.click()
        assert v._cand_pane._crossed.isVisible()
        v._next()
        assert not v._cand_pane._crossed.isVisible(), "사선은 지금 짝에만"
        v._fire_action()
        assert not v._cand_pane._crossed.isVisible()
    _in_window(monkeypatch, page, 0, script)
    assert page.unmatched_keys() == set()
    assert [m.val_path.stem for m in page.all_matches()][:2] == ["v0", "w1"]


def test_another_row_starts_fitted_but_the_same_row_keeps_the_zoom(page, monkeypatch):
    def script(v):
        for pane in (v._ref_pane, v._cand_pane):
            pane.zoom_by(3)
            pane._off_x = 40
        v._next()
        v._fire_action()
        assert v._ref_pane._zoom > 1 and v._cand_pane._zoom > 1, "같은 줄을 고친 것은 보던 자리를 지킨다"
        v.btn_row_next.click()
        for pane in (v._ref_pane, v._cand_pane):
            assert (pane._zoom, pane._off_x, pane._off_y) == (1.0, 0, 0)
    _in_window(monkeypatch, page, 0, script)


def test_keys(page, monkeypatch):
    def script(v):
        v.activateWindow()
        QTest.keyClick(v, Qt.Key.Key_Down)
        assert _names(v)[0] == "r1"
        QTest.keyClick(v, Qt.Key.Key_Right)
        QTest.keyClick(v, Qt.Key.Key_Return)
        assert _names(v)[:2] == ("r1", "w1") and v.isVisible()
        QTest.keyClick(v, Qt.Key.Key_Up)
        assert _names(v)[0] == "r0"
    _in_window(monkeypatch, page, 0, script)
    assert [m.val_path.stem for m in page.all_matches()] == ["v0", "w1", "v2", "v3"]


def test_slow_server_never_leaves_the_previous_photo(page, monkeypatch):
    """서버가 느려 다음 사진이 안 왔으면 비워 둔다 — 앞 줄 사진을 보고 고르지 않게.  늦게 온 앞 줄 사진도 받지 않는다."""
    import threading
    import time
    from aoi_verification.app.ui.widgets import photo_tile
    gate, real = threading.Event(), photo_tile._path_of

    def slow(path, kind):
        gate.wait(5)
        return real(path, kind)

    def script(v):
        monkeypatch.setattr(photo_tile, "_path_of", slow)
        monkeypatch.setattr(photo_tile.image_io, "peek_thumb", lambda p: None)
        t0 = time.monotonic()
        v.btn_row_next.click()
        v.btn_row_next.click()
        assert time.monotonic() - t0 < 2, "화면 스레드가 서버를 기다렸다"
        assert _names(v)[:2] == ("r2", "v2")
        blank = S.QColor(S.theme.PANEL)
        for pane in (v._ref_pane, v._cand_pane):
            assert _near(_color(pane), (blank.red(), blank.green(), blank.blue()))
        gate.set()
        end = time.monotonic() + 5
        while time.monotonic() < end and not (_near(_color(v._ref_pane), COLORS["r2"])
                                              and _near(_color(v._cand_pane), COLORS["v2"])):
            QApplication.processEvents()
            time.sleep(.005)
        for _ in range(20):
            QApplication.processEvents()
            time.sleep(.005)
        assert _near(_color(v._ref_pane), COLORS["r2"]) and _near(_color(v._cand_pane), COLORS["v2"])
    try:
        _in_window(monkeypatch, page, 0, script)
    finally:
        gate.set()


def test_several_check_machines_name_the_machine_and_skip_the_empty_line(styled_qapp, tmp_path, monkeypatch):
    p = M.MatchReviewPage()
    refs = [tmp_path / f"r{i}.png" for i in range(2)]
    ms = [MatchResult(slot="W", ref_path=refs[0], val_path=tmp_path / "a.png", score=.9, equip=0),
          MatchResult(slot="W", ref_path=refs[0], val_path=tmp_path / "b.png", score=.8, equip=1),
          MatchResult(slot="W", ref_path=refs[1], val_path=tmp_path / "c.png", score=.7, equip=0)]
    p.load_state(ms, lanes=[{"label": "AOI-3", "missing": ()}, {"label": "AOI-5", "missing": {refs[1]}}])
    seen = []

    def script(v):
        seen.append(v.pos_label.text())
        while v.btn_row_next.isEnabled():
            v.btn_row_next.click()
            seen.append(v.pos_label.text())
    _in_window(monkeypatch, p, 0, script)
    assert seen == ["AOI-3 · 줄 1 / 3 · 후보 1 / 1", "AOI-5 · 줄 2 / 3 · 후보 1 / 1", "AOI-3 · 줄 3 / 3 · 후보 1 / 1"]
    p.deleteLater()


def test_other_users_of_the_window_are_unchanged(styled_qapp):
    """매치 없음 사진 검토가 여는 창 — 줄 단추가 없고, 고르면 닫힌다."""
    cands = [(ImageItem("A", Path("/tmp/a.png"), "val"), "90%"), (ImageItem("A", Path("/tmp/b.png"), "val"), "80%")]
    v = S.SideBySideViewer(Path("/tmp/r.png"), cands, 0, ref_caption="기준", action_label="이 후보로 선택")
    got = []
    v.action_requested.connect(got.append)
    assert not hasattr(v, "btn_row_next")
    assert v.pos_label.text() == "1 / 2" and v.btn_action.isEnabled()
    v.show()
    v._fire_action()
    assert got == [cands[0][0]] and not v.isVisible()


def test_top_bar_fits_the_smallest_window(page, monkeypatch):
    def script(v):
        assert v.minimumSizeHint().width() <= 800 - 16, v.minimumSizeHint().width()
    _in_window(monkeypatch, page, 0, script)


def test_photos_fade_only_when_the_row_changes(page, monkeypatch):
    """줄이 바뀔 때만 앞 사진이 옅어진다 — 후보를 넘기는 것은 견주는 일이라 바로 바뀐다(재점검 2026-12-31)."""
    from aoi_verification.app.ui import motion
    faded = []
    monkeypatch.setattr(motion, "enabled", lambda: True)
    monkeypatch.setattr(motion, "grab_in_place", lambda w: w)
    monkeypatch.setattr(motion, "crossfade_over", lambda w, was, **k: faded.append(w))

    def script(v):
        faded.clear()
        v._next()
        assert faded == []
        v.btn_row_next.click()
        assert faded == [v._ref_pane, v._cand_pane]
    _in_window(monkeypatch, page, 0, script)
