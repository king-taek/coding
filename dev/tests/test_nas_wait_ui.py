"""서버가 끊겼을 때 화면이 하는 말 — 로딩의 '서버를 기다리는 중 · 12초' · [다시 시도] · [중지], 못 읽은 것을 못 읽었다고 하기.

일꾼 쪽 계약(이어지면 값이 온전하다 · [중지] 가 바로 먹는다)은 ``test_nas_wait.py`` 에 있다."""
from __future__ import annotations

import errno
import os
import threading
import time
from pathlib import Path
from types import SimpleNamespace

import pytest

pytest.importorskip("PyQt6.QtWidgets")

from aoi_verification.app import coords, i18n  # noqa: E402
from aoi_verification.app.coords import geometry, single_info  # noqa: E402
from aoi_verification.app.models import slot  # noqa: E402
from aoi_verification.app.models.result import FinalResult  # noqa: E402
from aoi_verification.app.utils import nas_wait  # noqa: E402

KO = i18n.KO


@pytest.fixture(autouse=True)
def _fresh():
    coords.clear_caches()
    yield
    coords.clear_caches()


def _spin(app, done, limit: float = 10) -> None:
    end = time.monotonic() + limit
    while not done():
        assert time.monotonic() < end
        app.processEvents()
        time.sleep(0.005)


@pytest.fixture
def cut(monkeypatch):
    """``cut.bad = 글자`` 인 경로의 목록 · stat 이 끊긴다(``cut.code`` 0 이면 권한 없음)."""
    state = SimpleNamespace(bad="", code=64)

    def wrap(real):
        def call(path=".", *a, **k):
            if state.bad and isinstance(path, (str, os.PathLike)) and state.bad in os.fspath(path):
                e = OSError(errno.EINVAL, "끊김") if state.code else PermissionError(errno.EACCES, "권한 없음")
                e.winerror = state.code or 5
                raise e
            return real(path, *a, **k)
        return call
    for name in ("scandir", "stat"):
        monkeypatch.setattr(os, name, wrap(getattr(os, name)))
    monkeypatch.setattr(nas_wait, "_PAUSE_S", 0.02)
    return state


def _lot(root: Path, wafers) -> Path:
    for w in wafers:
        (root / w).mkdir(parents=True)
        (root / w / "a.jpg").write_bytes(b"")
    return root


# ── 로딩 ─────────────────────────────────────────────────────────────
@pytest.fixture
def overlay(styled_qapp):
    from PyQt6.QtWidgets import QWidget
    from aoi_verification.app.ui.widgets.loading_overlay import LoadingOverlay
    host = QWidget()
    host.resize(900, 600)
    host.show()
    ov = LoadingOverlay(host)
    yield ov
    host.close()


def test_overlay_counts_then_asks_then_goes_back(overlay, monkeypatch):
    waited = [0.0]
    monkeypatch.setattr(nas_wait, "waited", lambda: waited[0])
    monkeypatch.setattr(nas_wait, "again", lambda: waited.__setitem__(0, 0.01))
    overlay.show_overlay("폴더 스캔 중", cancelable=True)
    overlay.set_progress(2, 4, "폴더 스캔 중")
    title, retry = overlay._label, overlay._retry_btn

    def at(s: float) -> str:
        waited[0] = s
        overlay._poll_wait()
        return title.text()
    assert at(0.4) == "폴더 스캔 중"                         # 깜빡 끊긴 것은 말하지 않는다
    assert at(12.9) == "서버를 기다리는 중 · 12초" and retry.isHidden()
    overlay.set_progress(3, 4, "썸네일")                     # 그 사이 단계가 바뀌어도 지금은 기다리는 중이다
    assert title.text() == "서버를 기다리는 중 · 12초"
    assert at(30) == KO.LOADING_LOST_TITLE and not retry.isHidden() and not overlay._cancel_btn.isHidden()
    retry.click()
    assert title.text() == "서버를 기다리는 중 · 0초" and retry.isHidden()
    assert at(0) == "썸네일"                                 # 이어졌다 — 까닭이 없어지면 말도 사라진다
    at(31)
    overlay._finish_hide()
    overlay.show_overlay("다음 일")
    assert title.text() == "다음 일" and retry.isHidden()     # 앞 일의 말이 새 로딩에 남지 않는다


def test_waiting_wins_over_done(overlay, monkeypatch):
    """100% 를 채운 뒤에 끊길 수도 있다 — '완료' 라고 하면서 멈춰 있지 않는다."""
    overlay.show_overlay("KLA")
    overlay.set_progress(4, 4, "KLA")
    overlay._set_done_state(True)
    monkeypatch.setattr(nas_wait, "waited", lambda: 3.0)
    overlay._poll_wait()
    assert overlay._label.text() == "서버를 기다리는 중 · 3초"


# ── 창 ───────────────────────────────────────────────────────────────
@pytest.fixture
def win(styled_qapp, monkeypatch):
    from aoi_verification.app.ui import main_window as mw
    monkeypatch.setattr(mw.MainWindow, "_start_backend_import_async", lambda self: None)
    w = mw.MainWindow()
    w.resize(1280, 800)
    w.show()
    yield w
    w.hide()
    w.deleteLater()


def _scan(win, ref: Path, val: Path) -> list:
    got: list = []
    win._on_scan_done = lambda token, sr: got.append(sr)
    win._show_scan_overlay()
    win._launch_scan(SimpleNamespace(ref_root=ref, val_root=val, extract=False, mode="single"))
    return got


def test_scan_waits_and_goes_on_from_there(styled_qapp, win, cut, tmp_path, monkeypatch):
    ref, val = _lot(tmp_path / "R", ("W1", "W2")), _lot(tmp_path / "V", ("W1", "W2"))
    cut.bad = str(val / "W2")
    monkeypatch.setattr(win, "_is_extract", lambda: False)
    got = _scan(win, ref, val)
    _spin(styled_qapp, lambda: nas_wait.waited() > 1)
    win._loading._poll_wait()
    assert win._loading._label.text() == "서버를 기다리는 중 · 1초" and not got
    cut.bad = ""
    _spin(styled_qapp, lambda: got)
    assert got[0].common_slot_names == ["W1", "W2"] and got[0].val_only == [] and got[0].unread == []


def test_stop_while_the_scan_waits(styled_qapp, win, cut, tmp_path, monkeypatch):
    ref, val = _lot(tmp_path / "R", ("W1",)), _lot(tmp_path / "V", ("W1",))
    cut.bad = str(val)
    monkeypatch.setattr(win, "_is_extract", lambda: False)
    got = _scan(win, ref, val)
    worker = win._scan_worker
    _spin(styled_qapp, nas_wait.waited)
    win._loading.cancel_requested.emit()
    assert worker.wait(1000) and nas_wait.waited() == 0
    styled_qapp.processEvents()
    assert not got and win._scan is None and win._stack.currentWidget() is win._setup_page


@pytest.mark.parametrize("name", ["_bg_check", "_query_worker", "_kla_info_worker"])
def test_stop_reaches_every_reader_of_the_extract_flow(win, monkeypatch, name):
    """참조만 버리면 끊긴 서버를 뒤에서 끝없이 기다리고, 다음 로딩이 그것을 자기 것으로 안다."""
    stopped: list = []
    monkeypatch.setattr(win, "_is_extract", lambda: True)
    setattr(win, name, SimpleNamespace(stop=lambda: stopped.append(name)))
    win._loading.cancel_requested.emit()
    assert stopped == [name] and getattr(win, name) is None


def test_closing_the_window_ends_a_wait(styled_qapp, win, cut, tmp_path, monkeypatch):
    from aoi_verification.app.ui.detached import BgCall
    monkeypatch.setattr(win, "_confirm_close", lambda: True)
    cut.bad = str(tmp_path)
    w = BgCall(lambda: slot.list_slot_dirs(tmp_path), wait_nas=True)
    said: list = []
    w.done.connect(lambda *a: said.append(a))
    w.start()
    _spin(styled_qapp, nas_wait.waited)
    win.close()
    assert w.wait(1000)
    styled_qapp.processEvents()
    assert said == []


# ── [선택 종료] — 고르시는 동안 미리 읽은 것 ─────────────────────────────────
def test_reading_ahead_neither_waits_nor_shows(cut, tmp_path):
    """뒤에서 도는 미리 읽기는 끊기면 바로 버리고 끝난다 — 기다리지도, 화면에 띄우지도 않는다."""
    from aoi_verification.app.workers.coord_prefetch import CoordPrefetch
    lot = _lot(tmp_path / "L", ("W1",))
    cut.bad = str(lot)
    pre = CoordPrefetch([lot / "W1" / "a.jpg"])
    pre.start()
    pre._thread.join(2)
    assert not pre._thread.is_alive() and nas_wait.waited() == 0 and not pre._seen


def test_finish_waits_with_stop(styled_qapp, cut, tmp_path):
    """[선택 종료] 때의 확인은 로딩이 떠 있다 — 서버가 끊겼으면 기다리고, 이어지면 읽은 것을 그대로 쓰고, [중지] 는 바로 먹는다."""
    from aoi_verification.app.ui.detached import BgCall
    from aoi_verification.app.workers.coord_prefetch import CoordPrefetch
    lot = _lot(tmp_path / "L", ("W1", "W2"))

    def ready() -> CoordPrefetch:
        pre = CoordPrefetch([lot / w / "a.jpg" for w in ("W1", "W2")])
        pre.start()
        pre._thread.join(5)
        assert len(pre._seen) == 2
        return pre
    pre, said = ready(), []
    cut.bad = str(lot)
    w = BgCall(pre.finish, wait_nas=True)
    w.done.connect(lambda *a: said.append(a))
    w.start()
    _spin(styled_qapp, nas_wait.waited)
    cut.bad = ""
    _spin(styled_qapp, lambda: said)
    assert len(pre._seen) == 2                               # 기억을 버리지 않았다
    w.wait(1000)

    cut.bad = str(lot)
    w = BgCall(pre.finish, wait_nas=True)
    w.done.connect(lambda *a: said.append("늦은 답"))
    w.start()
    _spin(styled_qapp, nas_wait.waited)
    w.stop()
    assert w.wait(1000)
    styled_qapp.processEvents()
    assert "늦은 답" not in said


def test_finish_stops_even_when_the_read_never_answers(styled_qapp, monkeypatch, tmp_path):
    """미리 읽던 스레드가 서버의 답을 기다리며 매여 있어도 [중지] 가 먹는다."""
    from aoi_verification.app.ui.detached import BgCall
    from aoi_verification.app.workers.coord_prefetch import CoordPrefetch
    gate = threading.Event()
    lot = _lot(tmp_path / "L", ("W1",))
    monkeypatch.setattr(coords, "resolve", lambda _p: gate.wait(10))
    pre = CoordPrefetch([lot / "W1" / "a.jpg"])
    pre.start()
    w = BgCall(pre.finish, wait_nas=True)
    w.start()
    time.sleep(0.1)
    w.stop()
    try:
        assert w.wait(1000)
    finally:
        gate.set()
        pre._thread.join(5)


# ── 못 읽은 것은 못 읽었다고 ───────────────────────────────────────────────
def test_unread_wafer_is_not_called_one_sided(win, cut, tmp_path):
    """폴더는 있는데 못 연 웨이퍼 — '슬롯 불일치' 로 세지 않고 못 읽었다고 한다."""
    ref, val = _lot(tmp_path / "R", ("W1", "W2", "W3")), _lot(tmp_path / "V", ("W1", "W2"))
    cut.bad, cut.code = str(val / "W2"), 0                   # 권한 없음 — 기다릴 일이 아니다
    sr = slot.scan(ref, val)
    slot.drop_empty_unmatched(sr)
    slot.push_one_sided_to_unmatched(sr)
    win._scan = sr
    win._input = SimpleNamespace(mode="single", ref_machine="1", val_machine="2", ref_root=ref, val_root=val, extract=False)
    r = win._build_final_result()
    assert r.slot_only_ref == ["W3"] and r.slot_only_val == [] and r.unread_slots == [("W2", "val")]


def test_unread_mark_follows_the_wafer_through_the_merge(cut, tmp_path):
    ref, val = _lot(tmp_path / "R", ("2026-01-01_1",)), _lot(tmp_path / "V", ("W1",))
    cut.bad, cut.code = str(val / "W1"), 0
    sr = slot.scan(ref, val)
    assert slot.merge_unmatched_by_wafer_id(sr, {"2026-01-01_1": "W1"}, {})
    assert sr.unread == [("W1", "val")]


def test_unreadable_lot_fails_instead_of_making_everything_one_sided(cut, tmp_path):
    ref, val = _lot(tmp_path / "R", ("W1",)), _lot(tmp_path / "V", ("W1",))
    cut.bad, cut.code = str(val), 0
    with pytest.raises(OSError):
        slot.scan(ref, val)
    with pytest.raises(OSError):
        slot.scan_lots([val])
    assert slot.scan(ref, tmp_path / "없음").ref_only == ["W1"]      # 정말 없는 폴더는 예전과 같다


def test_result_and_excel_name_the_unread_wafer(styled_qapp, tmp_path):
    openpyxl = pytest.importorskip("openpyxl")
    from PyQt6.QtWidgets import QLabel
    from aoi_verification.app.ui.pages.result_page import ResultPage
    from aoi_verification.app.workers.exporter import ExcelExporter
    res = FinalResult(mode="single", ref_machine="1", val_machine="2", unread_slots=[("W2", "val")])
    page = ResultPage()
    page.show_result(res)
    assert "폴더를 못 읽음(검증): W2" in [x.text() for x in page.findChildren(QLabel)]
    dst = tmp_path / "r.xlsx"
    ExcelExporter(res, dst).run()
    ws = openpyxl.load_workbook(dst)[KO.SLOT_MISMATCH_SHEET]
    assert [c.value for c in ws[2]] == ["검증 못 읽음", "W2"]


@pytest.mark.parametrize("how", ["끊김", "드라이브째 없음"])
def test_excel_says_unread_not_unsupported(cut, tmp_path, how):
    """사진 폴더를 못 읽은 것은 '측정정보 미지원 자재' 가 아니다."""
    photo = _lot(tmp_path / "L", ("W1",)) / "W1" / "a.jpg"
    assert single_info.geometry_lines(photo) == [KO.GEOM_NOT_SUPPORTED]      # 폴더는 열리고 Surface.flt 가 없다
    coords.clear_caches()
    if how == "끊김":
        cut.bad = str(tmp_path / "L")
    else:
        photo = tmp_path / "없음" / "W1" / "a.jpg"
    assert single_info.geometry_lines(photo) == [KO.GEOM_UNREAD]
    assert geometry.resolve(photo).status == "unread"
    cut.bad = ""
    if how == "끊김":
        coords.clear_caches()
        assert single_info.geometry_lines(photo) == [KO.GEOM_NOT_SUPPORTED]


def test_saved_window_says_what_is_missing(monkeypatch):
    from aoi_verification.app.ui.widgets import sheet_host
    said: list = []
    monkeypatch.setattr(sheet_host, "choose", lambda _p, _t, text, *a, **k: said.append(text) or "close")
    sheet_host.ask_open_saved(None, Path("a.xlsx"), notes=["사진 3장 못 넣음"])
    sheet_host.ask_open_saved(None, Path("a.xlsx"))
    assert said[0].endswith("\n\n사진 3장 못 넣음") and "못 넣음" not in said[1]
