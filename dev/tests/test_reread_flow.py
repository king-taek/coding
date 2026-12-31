"""결과 화면의 '비교 못 함' — 숫자 · 까닭 · [다시 읽기] · [눈으로 비교](현택님이 고르신 것, 2026-12-31).

진짜 창과 진짜 폴더(합성 LOT)로 매칭부터 결과까지 돌린다."""

import time
from pathlib import Path

import pytest

pytest.importorskip("PyQt6.QtWidgets")
pytest.importorskip("PIL.Image")

from aoi_verification.app import coords, i18n
from aoi_verification.app.models.result import CANNOT_NO_COORD, FinalResult, MissEntry, cannot_lines
from aoi_verification.app.ui import main_window as mw
from aoi_verification.app.ui.pages.setup_page import SetupInput
from aoi_verification.app.utils.prefs import AutomationLevel

from .test_cannot_compare import N, camtek

KO = i18n.KO
INI = "ColorImageGrabingInfo.ini"


def spin(app, until, sec=20.0):
    from PyQt6.QtWidgets import QApplication
    end = time.monotonic() + sec
    while not until() and time.monotonic() < end:
        QApplication.processEvents()
        time.sleep(0.003)
    assert until(), "기다리던 상태가 되지 않았습니다"


def real_photos(paths):
    from PIL import Image
    for p in paths:
        Image.new("RGB", (32, 24), (90, 90, 90)).save(p, "JPEG")


@pytest.fixture
def win(styled_qapp, tmp_path, monkeypatch):
    coords.clear_caches()
    monkeypatch.setattr(mw.MainWindow, "_start_backend_import_async", lambda self: None)
    results = tmp_path / "결과"
    results.mkdir()
    monkeypatch.setattr(mw.paths, "results_dir", lambda: results)
    w = mw.MainWindow()
    w.said = []
    for name in ("warn", "info"):
        monkeypatch.setattr(mw.sheets, name, lambda _p, title, text, *a, **k: w.said.append((title, text)))
    w._on_backend_loaded()
    w.show()
    yield w
    w.close()
    coords.clear_caches()


def lot(tmp_path, wafers=("W1", "W2"), broken=("W2",)):
    """기준 · 검증이 똑같이 잡은 LOT — ``broken`` 웨이퍼는 검증 정보파일이 아직 없다.  반환은 감춰 둔 정보파일 글."""
    hidden = {}
    for i, name in enumerate(wafers, 1):
        real_photos(camtek(tmp_path / "ref" / name, i))
        real_photos(camtek(tmp_path / "val" / name, i, off=(3, -4)))
        if name in broken:
            ini = tmp_path / "val" / name / INI
            hidden[ini] = ini.read_text(encoding="utf-8")
            ini.unlink()
    return hidden


def start(app, w, tmp_path, **kw):
    w._on_start(SetupInput(mode=kw.pop("mode", "single"), ref_root=tmp_path / "ref", val_root=tmp_path / "val",
                           ref_machine="AOI-22", val_machine="AOI-5", threshold=0.7,
                           automation_level=AutomationLevel.AUTO_ALL, **kw))
    spin(app, lambda: w._stack.currentWidget() is w._match_review_page)
    w._match_review_page._on_done()
    spin(app, lambda: w._stack.currentWidget() is w._result_page or w._phase == mw.PHASE_B_MATCH)


def tiles(page) -> dict:
    from PyQt6.QtWidgets import QLabel
    out = {}
    for t in page._summary_card.findChildren(mw.QWidget):
        if t.property("role") == "statTile":
            num, cap = t.findChildren(QLabel)
            out[cap.text()] = int(num.text().replace(",", ""))
    return out


def lines(page) -> list:
    from PyQt6.QtWidgets import QLabel
    return [x.text() for x in page._summary_card.findChildren(QLabel) if x.property("role") == "warn"]


def test_result_counts_cannot_apart_and_reread_matches_only_that_wafer(styled_qapp, win, tmp_path):
    hidden = lot(tmp_path)
    start(styled_qapp, win, tmp_path)
    page = win._result_page
    assert tiles(page) == {KO.STAT_MATCHED: N, KO.STAT_NO_MATCH: 0, KO.STAT_CANNOT: N, KO.STAT_SLOT_MISMATCH: 0}
    assert lines(page) == ["W2 · 검증 좌표 없음"]
    before = list(win._build_final_result().matches)

    # 아직 못 읽는다 — 까닭이 남고, 정하신 짝은 그대로다.
    page.reread_btn.click()
    spin(styled_qapp, lambda: win._reread is None)
    assert tiles(page)[KO.STAT_CANNOT] == N and lines(page) == ["W2 · 검증 좌표 없음"]
    assert win.said[-1] == (KO.BTN_REREAD, KO.REREAD_NONE + "\nW2 · 검증 좌표 없음")

    # 정보파일이 왔다(먼저 저장해 둔 상태) — 새 짝만 검토로 가고, 끝나면 결과에 더해진다.
    page._exported = True
    for p, text in hidden.items():
        p.write_text(text, encoding="utf-8")
    page.reread_btn.click()
    spin(styled_qapp, lambda: win._stack.currentWidget() is win._match_review_page)
    assert {m.slot for m in win._match_review_page.all_matches()} == {"W2"}
    assert len(win._match_review_page.all_matches()) == N
    win._match_review_page._on_done()
    spin(styled_qapp, lambda: win._stack.currentWidget() is page)
    assert tiles(page) == {KO.STAT_MATCHED: 2 * N, KO.STAT_NO_MATCH: 0, KO.STAT_SLOT_MISMATCH: 0}
    assert lines(page) == []
    after = win._build_final_result()
    assert after.matches[:N] == before
    assert not page._resave_label.isHidden() and page.has_unsaved_result()        # 저장한 파일은 옛 결과다

    # 검토로 돌아가면 둘 다 실려 있고, 다시 와도 그대로다.
    win._reenter_review()
    assert len(win._match_review_page.all_matches()) == 2 * N
    win._match_review_page._on_done()
    spin(styled_qapp, lambda: win._stack.currentWidget() is page)
    assert tiles(page)[KO.STAT_MATCHED] == 2 * N


def test_new_pair_turned_down_in_review_stays_unmatched(styled_qapp, win, tmp_path):
    hidden = lot(tmp_path)
    start(styled_qapp, win, tmp_path)
    for p, text in hidden.items():
        p.write_text(text, encoding="utf-8")
    win._result_page.reread_btn.click()
    review = win._match_review_page
    spin(styled_qapp, lambda: win._stack.currentWidget() is review)
    review._on_toggle(review.all_matches()[0])
    review._on_done()
    spin(styled_qapp, lambda: win._stack.currentWidget() is win._result_page)
    assert tiles(win._result_page) == {KO.STAT_MATCHED: 2 * N - 1, KO.STAT_NO_MATCH: 1, KO.STAT_SLOT_MISMATCH: 0}


def test_cancelled_reread_changes_nothing(styled_qapp, win, tmp_path):
    hidden = lot(tmp_path)
    start(styled_qapp, win, tmp_path)
    for p, text in hidden.items():
        p.write_text(text, encoding="utf-8")
    win._result_page.reread_btn.click()
    worker = win._reread
    win._on_loading_cancel()                         # 덮개의 [중지]
    worker.wait(5000)
    end = time.monotonic() + 0.3
    spin(styled_qapp, lambda: time.monotonic() > end)
    assert win._stack.currentWidget() is win._result_page
    assert tiles(win._result_page)[KO.STAT_CANNOT] == N and not win._reread_todo


def test_new_run_drops_a_waiting_reread(styled_qapp, win, tmp_path):
    """새 짝을 검토하다 설정으로 돌아가 새로 시작하면, 새 실행의 검토가 옛 결과로 새지 않는다."""
    hidden = lot(tmp_path)
    start(styled_qapp, win, tmp_path)
    for p, text in hidden.items():
        p.write_text(text, encoding="utf-8")
    win._result_page.reread_btn.click()
    spin(styled_qapp, lambda: win._stack.currentWidget() is win._match_review_page)
    win._new_session()
    assert not win._reread_todo
    start(styled_qapp, win, tmp_path)
    assert tiles(win._result_page) == {KO.STAT_MATCHED: 2 * N, KO.STAT_NO_MATCH: 0, KO.STAT_SLOT_MISMATCH: 0}


def test_cross_check_reads_the_ref_side_again(styled_qapp, win, tmp_path):
    """교차검증 — 기준 쪽을 못 읽은 웨이퍼는 2차(검증 → 기준)에서 '비교 못 함' 이고, 다시 읽으면 제 방향으로 들어간다."""
    hidden = lot(tmp_path)
    (tmp_path / "ref").rename(tmp_path / "x")
    (tmp_path / "val").rename(tmp_path / "ref")      # 정보파일 없는 쪽이 기준이 된다
    (tmp_path / "x").rename(tmp_path / "val")
    hidden = {tmp_path / "ref" / p.parent.name / p.name: t for p, t in hidden.items()}
    win._match_page  # noqa: B018
    from aoi_verification.app.workers import coord_matcher as cm
    keep = cm.CoordScheduler._score_fallback
    cm.CoordScheduler._score_fallback = lambda self, slot, refs, vals, d, t: (
        self.classical_refs.update((slot, r.path) for r in refs), d)[1]    # 사진 유사도는 이 시험의 일이 아니다
    try:
        start(styled_qapp, win, tmp_path, mode="cross")
        spin(styled_qapp, lambda: win._stack.currentWidget() in (win._match_review_page, win._result_page))
        if win._stack.currentWidget() is win._match_review_page:
            win._match_review_page._on_done()
            spin(styled_qapp, lambda: win._stack.currentWidget() is win._result_page)
    finally:
        cm.CoordScheduler._score_fallback = keep
    got = tiles(win._result_page)
    assert got[KO.STAT_CANNOT] == N and "W2 · 기준 좌표 없음" in lines(win._result_page)
    for p, text in hidden.items():
        p.write_text(text, encoding="utf-8")
    win._result_page.reread_btn.click()
    spin(styled_qapp, lambda: win._stack.currentWidget() is win._match_review_page)
    win._match_review_page._on_done()
    spin(styled_qapp, lambda: win._stack.currentWidget() is win._result_page)
    res = win._build_final_result()
    assert len(res.matches) == 2 * N and not res.unmatched_refs
    assert all("ref" in m.ref_path.parts and "val" in m.val_path.parts for m in res.matches)


def test_eye_compare_opens_only_those_photos(styled_qapp, monkeypatch):
    from aoi_verification.app.ui.pages import result_page as rp
    from aoi_verification.app.ui.widgets import unmatched_review_dialog as M
    opened = []

    class _Dlg:
        def __init__(self, **kw):
            opened.append([u.path.name for u in kw["unmatched"]])
            self.new_matches, self.resolved_refs = [], []
    monkeypatch.setattr(M, "UnmatchedReviewDialog", _Dlg)
    monkeypatch.setattr(rp.sheets, "run", lambda *a, **k: None)
    page = rp.ResultPage()
    try:
        miss, no = MissEntry("W1", "ref", Path("/r/a.jpg")), MissEntry("W2", "ref", Path("/r/b.jpg"),
                                                                       cannot=CANNOT_NO_COORD)
        page.show_result(FinalResult("single", "1", "2", unmatched_refs=[miss, no]), val_pool={})
        page.eye_btn.click()
        page.review_unmatched_btn.click()
        page.show_result(FinalResult("single", "1", "2", unmatched_refs=[miss, MissEntry("W3", "ref", Path("/r/c.jpg"))],
                                     pool_unknown={("ref", "W3"): 31}), val_pool={})
        page.eye_btn.click()
        assert opened == [["b.jpg"], ["a.jpg", "b.jpg"], ["c.jpg"]]
        assert lines(page) == ["W3 · 검증 31장 자리 모름"] and KO.STAT_CANNOT not in tiles(page)
    finally:
        page.deleteLater()


def test_many_wafers_with_one_reason_share_a_line():
    res = FinalResult("single", "1", "2", unmatched_refs=[
        MissEntry(f"W{i}", "ref", Path(f"/r/{i}.jpg"), cannot=CANNOT_NO_COORD) for i in range(5)])
    assert cannot_lines(res) == ["W0, W1, W2 외 2장 · 검증 좌표 없음"]
    assert cannot_lines(FinalResult("single", "1", "2")) == []


def test_reread_on_one_of_two_val_machines(styled_qapp, win, tmp_path):
    """검증 장비 여러 대 — 지금 보는 장비의 결과만 바뀐다."""
    hidden = lot(tmp_path)
    import shutil
    shutil.copytree(tmp_path / "val", tmp_path / "val2")
    for p, text in hidden.items():
        (tmp_path / "val2" / p.parent.name / p.name).write_text(text, encoding="utf-8")   # 둘째 장비는 온전하다
    start(styled_qapp, win, tmp_path, extra_vals=[(tmp_path / "val2", "AOI-7")])
    page = win._result_page
    assert tiles(page)[KO.STAT_CANNOT] == N
    a, b = win._multi_all_results()
    from aoi_verification.app.models import multi_val
    states = [[s for s, _v in cells] for slot, _p, cells in multi_val.summary_rows([a, b]) if slot == "W2"]
    assert states == [[multi_val.STATUS_CANNOT, multi_val.STATUS_FOUND]] * N
    for p, text in hidden.items():
        p.write_text(text, encoding="utf-8")
    page.reread_btn.click()
    spin(styled_qapp, lambda: win._stack.currentWidget() is win._match_review_page)
    win._match_review_page._on_done()
    spin(styled_qapp, lambda: win._stack.currentWidget() is page)
    assert tiles(page) == {KO.STAT_MATCHED: 2 * N, KO.STAT_NO_MATCH: 0, KO.STAT_SLOT_MISMATCH: 0}
    assert [len(r.matches) for r in win._multi_all_results()] == [2 * N, 2 * N]
    win._reenter_review()                            # 합친 검토에도 새 짝이 실린다
    assert len(win._match_review_page.all_matches()) == 4 * N


def test_offset_is_measured_only_when_nothing_matched_by_coords(styled_qapp, win, tmp_path):
    """KLA 쪽을 통째로 못 읽었던 실행 — 다시 읽을 때 보정값도 정한다(실물 LOT 의 이름 · 정보파일)."""
    from types import SimpleNamespace
    from aoi_verification.app.coords import kla_info
    from aoi_verification.app.models.slot import ImageItem, ScanResult, Slot
    root = Path(__file__).resolve().parents[1] / "좌표 확인/KLA_Camtek(TB500 RDL4)/VPK"
    kla = {kla_info.read_wafer_id(d): d for d in (root / "KLA").iterdir() if d.is_dir()}

    def items(slot, d, side):
        names = (d / "사진목록.txt").read_text(encoding="utf-8").splitlines()
        return [ImageItem(slot, d / n.strip(), side) for n in names if n.strip().lower().endswith(("jpg", "jpeg"))]
    slots = {c.name: Slot(c.name, items(c.name, c, "ref"), items(c.name, kla[c.name], "val"), c, kla[c.name])
             for c in (root / "Camtek").iterdir() if c.name in kla}
    win._scan = ScanResult(slots, [], [])
    ctx = SimpleNamespace(fast_results={}, coord_classical_refs=frozenset())
    win._review_ctx = lambda: ctx
    (dx, dy), undecided = win._reread_offset_of()()
    assert not undecided
    assert abs(dx - 87) < 25 and abs(dy + 91) < 25
    ctx.fast_results = {("A", Path("a")): [(Path("b"), 0.5)]}
    assert win._reread_offset_of() is None           # 좌표로 맞은 짝이 있으면 그때의 보정을 그대로 쓴다
    win._scan = None


def test_after_reread_the_window_thread_reads_no_folder(styled_qapp, win, tmp_path, monkeypatch):
    """다시 읽기는 좌표 기억을 버린다 — 화면이 바로 부르는 카세트 번호는 남긴다(서버를 화면 스레드에서 읽지 않는다)."""
    import threading
    from aoi_verification.app.models import lot_info
    hidden = lot(tmp_path)
    for d in (*(tmp_path / "ref").iterdir(), *(tmp_path / "val").iterdir()):
        (d / "WaferInfo.ini").write_text("[AutoCycleInfo]\nActiveSlot=3\n", encoding="utf-8")
    start(styled_qapp, win, tmp_path)
    for p, text in hidden.items():
        p.write_text(text, encoding="utf-8")
    seen, real = [], lot_info.read_ini_text
    monkeypatch.setattr(lot_info, "read_ini_text", lambda p: (seen.append(threading.current_thread()
                                                                          is threading.main_thread()), real(p))[1])
    win._result_page.reread_btn.click()
    spin(styled_qapp, lambda: win._stack.currentWidget() is win._match_review_page)
    win._match_review_page._on_done()
    spin(styled_qapp, lambda: win._stack.currentWidget() is win._result_page)
    assert not any(seen)


def test_closing_while_rereading_does_not_reopen_the_window(styled_qapp, win, tmp_path):
    lot(tmp_path)
    start(styled_qapp, win, tmp_path)
    win._result_page.reread_btn.click()
    worker = win._reread
    win.close()
    worker.wait(5000)
    end = time.monotonic() + 0.3
    spin(styled_qapp, lambda: time.monotonic() > end)
    assert win._reread is None and not win.isVisible() and not win.said


def test_reread_result_opens_again_later(styled_qapp, win, tmp_path):
    """[다시 읽기] 로 정보파일이 고쳐진 웨이퍼 — 끝낸 검증 기록이 '바뀐 폴더' 로 막히지 않고, 띠도 둘을 따로 센다."""
    hidden = lot(tmp_path)
    start(styled_qapp, win, tmp_path)
    spin(styled_qapp, lambda: win._keep_call is None)
    roots = [tmp_path / "ref", tmp_path / "val"]
    assert KO.REOPEN_BAR_CANNOT_FMT.format(n=N) in win._finished_text(roots)
    for ini, text in hidden.items():
        ini.write_text(text, encoding="utf-8")
    win._result_page.reread_requested.emit()
    spin(styled_qapp, lambda: win._stack.currentWidget() is win._match_review_page)
    win._match_review_page._on_done()
    spin(styled_qapp, lambda: win._stack.currentWidget() is win._result_page and win._keep_call is None)
    want = win._result_page._result.matches
    assert "비교 못 함" not in win._finished_text(roots)
    win._new_session()
    win._reopen_finished(roots)
    spin(styled_qapp, lambda: win._reopen_call is None)
    assert win.said == [] and win._result_page._result.matches == want


def test_reread_waits_for_the_server_even_while_judging_kla(styled_qapp):
    """서버가 끊긴 순간의 'KLA 아님' 이 보정 없는 매칭으로 이어졌다(따로 검토에서 찾음) — 이 일꾼의 읽기는 모두 기다린다."""
    from aoi_verification.app.utils import nas_wait
    from aoi_verification.app.workers.coord_reread import RereadWorker
    seen, got = [], []

    def offset():
        seen.append(nas_wait.waiting())
        w.stop()
        nas_wait.check_stop()                       # [중지] 가 보정 준비까지 닿는다
        seen.append("멈추지 않음")
    w = RereadWorker([], None, offset)
    w.done.connect(got.append)
    w.run()
    assert seen == [True] and got == []


def test_undecided_offset_is_told(styled_qapp, win, tmp_path):
    """KLA ↔ Camtek 인데 보정값을 정하지 못하면 매칭 때처럼 알린다."""
    from aoi_verification.app.workers.coord_reread import Part, Reread
    lot(tmp_path)
    start(styled_qapp, win, tmp_path)
    win._reread = None
    win.sender = lambda: None
    win.said.clear()
    win._on_reread_done(Reread(parts={"ref": Part(slots=("W2",))}, undecided=True))
    assert win.said[0][0] == KO.COORD_CAL_UNDECIDED_TITLE


def test_cannot_is_counted_and_named_apart_everywhere(styled_qapp, win, tmp_path, monkeypatch):
    """'비교 못 함' 사진 — 아래 버튼 숫자도, [눈으로 비교] 창의 제목도 '매치 없음' 이라고 하지 않는다(재점검 2026-12-31)."""
    from aoi_verification.app.ui.widgets.unmatched_review_dialog import UnmatchedReviewDialog
    lot(tmp_path)
    start(styled_qapp, win, tmp_path)
    page = win._result_page
    miss = tiles(page)[KO.STAT_NO_MATCH]
    assert page.review_unmatched_btn.text() == f"{KO.BTN_REVIEW_UNMATCHED} ({miss}) · {KO.STAT_CANNOT} ({N})"
    seen = []
    monkeypatch.setattr("aoi_verification.app.ui.pages.result_page.sheets.run",
                        lambda dlg, **k: seen.append(dlg.windowTitle()) if isinstance(dlg, UnmatchedReviewDialog) else 0)
    page._review_unmatched_photos([u for u in page._result.unmatched_refs if u.cannot])
    assert seen == [KO.CANNOT_REVIEW_TITLE.format(n=N)]
