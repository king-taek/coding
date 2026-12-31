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


def _saved(app, w, monkeypatch):
    """[엑셀로 저장] 을 누른 것과 같은 상태 — 파일은 만들지 않는다."""
    r = w._result_page
    monkeypatch.setattr(r, "_offer_open_saved_file", lambda: None)
    r._target_path = w._working_xlsx
    r._on_export_done(str(w._working_xlsx))
    app.processEvents()
    assert r._exported and not r.has_unsaved_result()
    return r


def _again(app, w, change=None):
    w._reenter_review()
    page = w._match_review_page
    if change:
        change(page)
    page._on_done()
    spin(app, lambda: w._stack.currentWidget() is w._result_page and w._keep_call is None and w._keep_next is None)


@pytest.mark.parametrize("path", ["저장", "다시 연 것"])
def test_visiting_the_review_after_saving(styled_qapp, win, tmp_path, roots, monkeypatch, path):    # noqa: F811
    """저장한 뒤 검토에 다녀오면 — 그대로면 '저장했음' 이 이어지고, 바꿨으면 '다시 저장 필요', 되돌리면 다시 풀린다(재점검 2026-12-31)."""
    lot(tmp_path, broken=())
    start(styled_qapp, win, tmp_path)
    spin(styled_qapp, lambda: win._keep_call is None and win._keep_next is None)
    r = _saved(styled_qapp, win, monkeypatch)
    if path == "다시 연 것":
        win._keep_finished(touched=False)
        spin(styled_qapp, lambda: win._keep_call is None and win._keep_next is None)
        reopen(styled_qapp, win, roots)
        r = win._result_page
        assert not r._exported and not r.has_unsaved_result()
    name = r._target_path
    _again(styled_qapp, win)
    assert not r.has_unsaved_result() and r._resave_label.isHidden() and r._target_path == name
    assert r._exported == (path == "저장")                          # 다시 연 결과는 덮기 전에 이름 창으로 묻는다

    def drop(page):
        page._unmatched_keys.add(page.all_matches()[0].key)
    _again(styled_qapp, win, drop)
    assert r.has_unsaved_result() and not r._resave_label.isHidden()
    _again(styled_qapp, win, lambda page: page._unmatched_keys.clear())
    assert not r.has_unsaved_result() and r._resave_label.isHidden()


def test_a_name_chosen_but_not_saved_is_asked_again(styled_qapp, win, tmp_path, monkeypatch):
    """A 로 저장 → 매치를 바꾸고 이름 창에서 B 를 골랐지만 저장을 멈춤 → 되돌림.  B 를 묻지 않고 덮으면 안 된다(따로 검토 2026-12-31)."""
    lot(tmp_path, broken=())
    start(styled_qapp, win, tmp_path)
    spin(styled_qapp, lambda: win._keep_call is None and win._keep_next is None)
    r = _saved(styled_qapp, win, monkeypatch)
    _again(styled_qapp, win, lambda page: page._unmatched_keys.add(page.all_matches()[0].key))
    b = tmp_path / "B.xlsx"
    b.write_bytes(b"other")
    asked = []
    monkeypatch.setattr(r, "_ask_save_name", lambda t: asked.append(t) or b)
    monkeypatch.setattr(r, "_start_export", lambda: None)           # [중지] — 아무것도 저장되지 않았다
    r._on_export()
    assert len(asked) == 1
    _again(styled_qapp, win, lambda page: page._unmatched_keys.clear())
    assert not r._exported and not r.has_unsaved_result()            # A 에 같은 결과가 있다 — 경고는 없다
    r._on_export()
    assert len(asked) == 2, "저장한 적 없는 파일을 묻지 않고 덮는다"


def test_saved_warning_that_is_gone_needs_saving_again(styled_qapp, win, tmp_path, monkeypatch):
    """저장한 엑셀에 '후보 N장 못 읽음' 이 적혔는데 다시 읽어 없어졌으면, 짝이 그대로여도 다시 저장해야 한다."""
    lot(tmp_path, broken=())
    start(styled_qapp, win, tmp_path)
    spin(styled_qapp, lambda: win._keep_call is None and win._keep_next is None)
    r = win._result_page
    r._result.pool_unknown[("ref", "W1")] = 3
    r = _saved(styled_qapp, win, monkeypatch)
    r._result.pool_unknown.clear()
    r.return_from_review(r._target_path)
    assert r.has_unsaved_result() and r._resave


def test_reopening_reads_the_dropped_wafers_number_in_the_worker(styled_qapp, win, tmp_path, roots, monkeypatch):   # noqa: F811
    """뺀 웨이퍼의 슬롯 번호를 결과를 그리는 화면 스레드가 읽었다 — 100 ms 서버에서 3장에 1.2초(따로 검토 2026-12-31)."""
    import threading
    from aoi_verification.app.models import lot_info
    short_lot(tmp_path)
    for d in (tmp_path / "ref/W2", tmp_path / "val/W2"):
        (d / "WaferInfo.ini").write_text("[AutoCycleInfo]\nActiveSlot=3\n", encoding="utf-8")
    page, bar = go(styled_qapp, win, tmp_path)
    bar.btn_drop.click()
    finish(styled_qapp, win, page)
    on_screen, real = [], lot_info.read_ini_text
    monkeypatch.setattr(lot_info, "read_ini_text", lambda p: (
        on_screen.append(p) if threading.current_thread() is threading.main_thread() else None, real(p))[1])
    win._shown_nos = {}                                            # 앱을 껐다 켠 것과 같게
    reopen(styled_qapp, win, roots)
    assert win._result_page._result.title("W2") == "W2(#3)"
    assert not on_screen
