"""웨이퍼 빼기 · 다시 확인 · 다시 읽기 · 다시 열기가 **만나는 자리**(따로 검토에서 찾은 것들, 2026-12-31)."""
import pytest

pytest.importorskip("PyQt6.QtWidgets")

from aoi_verification.app import coords
from aoi_verification.app.models import session as session_mod

from .test_reread_flow import KO, N, lines, lot, mw, spin, start, tiles, win  # noqa: F401 — win 은 픽스처
from .test_wafer_gaps import go, settle, short_lot, shown


def finish(app, w, page):
    page._on_batch_action(page.PANEL_LEFT, "batch_verify", list(page.get_state().queue))
    spin(app, lambda: w._stack.currentWidget() is w._match_review_page)
    w._match_review_page._on_done()
    spin(app, lambda: w._stack.currentWidget() is w._result_page and w._keep_call is None and w._keep_next is None)


def reopen(app, w, roots):
    w._new_session()
    w._reopen_finished(roots)
    spin(app, lambda: w._reopen_call is None)


@pytest.fixture
def roots(tmp_path, monkeypatch, win):                                              # noqa: F811
    monkeypatch.setattr(mw.sheets, "ask", lambda *a, **k: mw.QMessageBox.StandardButton.Yes)
    monkeypatch.setattr(win, "_pick_wafers", lambda names, title, **k: ["W2"] if "W2" in names else names)
    return [tmp_path / "ref", tmp_path / "val"]


def back_to_select(app, w, page):
    w._reenter_review()
    w._back_to_select()
    spin(app, lambda: w._stack.currentWidget() is page and w._gap_call is None)


def test_run_with_a_dropped_wafer_opens_again_as_it_was(styled_qapp, win, tmp_path, roots):      # noqa: F811
    """웨이퍼를 뺀 실행이 기록되지 않아, 같은 폴더의 **앞 결과**가 이번 것인 양 열렸다."""
    short_lot(tmp_path)
    page, bar = go(styled_qapp, win, tmp_path)
    finish(styled_qapp, win, page)                                 # 앞 결과
    back_to_select(styled_qapp, win, page)
    bar.btn_drop.click()
    finish(styled_qapp, win, page)
    want = tiles(win._result_page), win._result_page._result.dropped
    assert want[1] == ["W2"]
    reopen(styled_qapp, win, roots)
    assert (tiles(win._result_page), win._result_page._result.dropped) == want


def test_a_run_that_cannot_be_kept_removes_the_old_record(styled_qapp, win, tmp_path, roots, monkeypatch):  # noqa: F811
    lot(tmp_path, broken=())
    start(styled_qapp, win, tmp_path)
    spin(styled_qapp, lambda: win._keep_call is None)
    assert win._finished_text(roots)
    monkeypatch.setattr(session_mod, "save_finished", lambda *a: (_ for _ in ()).throw(OSError("디스크가 꽉 참")))
    win._keep_finished()
    spin(styled_qapp, lambda: win._keep_call is None)
    assert win._finished_text(roots) == ""


def test_leaving_in_the_middle_of_the_new_pairs_keeps_cannot(styled_qapp, win, tmp_path, roots):   # noqa: F811
    """[다시 읽기] 로 나온 새 짝을 검토하다 나가면 '비교 못 함' 이 '매치 없음' 이 되어 [다시 읽기] 도 사라졌다."""
    hidden = lot(tmp_path)
    start(styled_qapp, win, tmp_path)
    for p, text in hidden.items():
        p.write_text(text, encoding="utf-8")
    win._result_page.reread_btn.click()
    spin(styled_qapp, lambda: win._stack.currentWidget() is win._match_review_page and win._keep_call is None)
    reopen(styled_qapp, win, roots)
    assert tiles(win._result_page)[KO.STAT_CANNOT] == N and lines(win._result_page) == ["W2 · 검증 좌표 없음"]


def test_photos_added_by_recheck_do_not_block_reopening(styled_qapp, win, tmp_path, roots):       # noqa: F811
    later = short_lot(tmp_path)
    page, bar = go(styled_qapp, win, tmp_path)
    finish(styled_qapp, win, page)
    back_to_select(styled_qapp, win, page)
    for p, data in later.items():
        p.write_bytes(data)
    bar.btn_recheck.click()
    settle(styled_qapp, win)
    assert len(win._scan.slots["W2"].val_images) == N
    finish(styled_qapp, win, page)
    want = win._result_page._result.matches
    reopen(styled_qapp, win, roots)
    assert win.said == [] and win._result_page._result.matches == want


@pytest.mark.parametrize("path", ["다시 확인한 뒤", "매칭하고 돌아온 뒤"])
def test_putting_a_wafer_back_says_it_is_short_again(styled_qapp, win, tmp_path, roots, path):    # noqa: F811
    short_lot(tmp_path)
    page, bar = go(styled_qapp, win, tmp_path)
    assert "W2" in shown(bar)
    bar.btn_drop.click()
    if path == "다시 확인한 뒤":
        bar.btn_recheck.click()
        settle(styled_qapp, win)
    else:
        page._on_batch_action(page.PANEL_LEFT, "batch_verify", list(page.get_state().queue))
        spin(styled_qapp, lambda: win._stack.currentWidget() is win._match_review_page)
        win._back_to_select()
        spin(styled_qapp, lambda: win._stack.currentWidget() is page and win._gap_call is None)
    bar.btn_undrop.click()
    spin(styled_qapp, lambda: win._gap_call is None)
    assert "W2" in shown(bar)


def test_save_again_mark_does_not_follow_into_another_result(styled_qapp, win, tmp_path, roots):  # noqa: F811
    lot(tmp_path, broken=())
    start(styled_qapp, win, tmp_path)
    spin(styled_qapp, lambda: win._keep_call is None)
    page = win._result_page
    page._exported = True
    page.mark_changed()
    assert page._resave
    reopen(styled_qapp, win, roots)
    assert not page._resave


def test_slot_numbers_survive_a_reread():
    from aoi_verification.app.models import lot_info
    from pathlib import Path
    lot_info.read_active_slot.cache_clear()
    lot_info.read_active_slot(Path("없는 폴더"))
    coords.clear_caches(slot_numbers=False)
    assert lot_info.read_active_slot.cache_info().currsize == 1
    coords.clear_caches()
    assert lot_info.read_active_slot.cache_info().currsize == 0
