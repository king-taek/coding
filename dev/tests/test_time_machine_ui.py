"""Defect 타임머신 화면 — 메뉴가 늘 보이고, 화면이 헤드리스로 서고 한 번 찾아 그린다."""
from __future__ import annotations

import pytest

pytest.importorskip("PyQt6.QtWidgets")

from PyQt6.QtCore import QPoint  # noqa: E402

from aoi_verification.app import i18n  # noqa: E402
from aoi_verification.app.ui.pages.setup_page import SetupPage  # noqa: E402
from aoi_verification.app.utils import prefs as _prefs  # noqa: E402

WID = "S3RNW098XMC5"


def _page(qapp, dev: bool):
    _prefs.patch(dev_mode=dev)
    page = SetupPage()
    page.resize(1400, 900)
    page.show()
    for _ in range(6):
        qapp.processEvents()
    return page


def test_rail_item_is_always_shown(styled_qapp):
    page = _page(styled_qapp, False)
    try:
        assert page.time_machine_btn.isVisible()
        assert page.time_machine_btn.text() == i18n.KO.TM_BUTTON
    finally:
        page.close()


def test_empty_screen_shows_before_anything_is_opened(styled_qapp):
    page = _page(styled_qapp, False)
    try:
        page.show_page("time_machine")
        for _ in range(4):
            styled_qapp.processEvents()
        assert page.tool_dialog("time_machine")._empty_open.isVisible()
    finally:
        page.close()


def test_open_failure_is_said_on_the_empty_screen(styled_qapp):
    page = _page(styled_qapp, False)
    try:
        page.show_page("time_machine")
        dlg = page.tool_dialog("time_machine")
        dlg._say(i18n.KO.TM_NOTHING, kind="warn")
        assert dlg._empty_open.note.text() == i18n.KO.TM_NOTHING
    finally:
        page.close()


def _wait(qapp, cond, ms=15000):
    from PyQt6.QtCore import QEventLoop, QTimer
    loop = QEventLoop()
    timer = QTimer()
    timer.setInterval(30)
    timer.timeout.connect(lambda: loop.quit() if cond() else None)
    timer.start()
    QTimer.singleShot(ms, loop.quit)
    loop.exec()
    timer.stop()
    for _ in range(4):
        qapp.processEvents()
    return cond()


def _ready(dlg):
    """기준 사진이 보이고(준비된 Step 부터 보인다) 모든 Step 표까지 다 왔다."""
    return dlg._session is not None and dlg._prep is None


def _lot(root, n_defects=1):
    lot = root / "3. LOT (S)"
    for step, name in (("1. RDL4", "RDL4"), ("2. PIDS3", "PIDS3")):
        d = lot / step / WID
        d.mkdir(parents=True)
        for k in range(n_defects):
            (d / f"R_X_LIVE_{name}_NMT_{WID}_{2 + 3 * k}_0_{6112.7 + k:.1f}_31800.4_Bump.jpg").write_bytes(b"")
    return lot


def _star(dlg):
    from aoi_verification.app.ui.widgets.time_machine_dialog import _Tile
    base = [t for t in dlg.cards_scroll.widget().findChildren(_Tile) if t.res is not None and t.res.is_target]
    return base[0].star


def _answer(monkeypatch, key):
    """묻는 창에 ``key`` 로 답하고, 물은 제목을 모은다."""
    from aoi_verification.app.ui.widgets import time_machine_dialog as M
    asked = []

    def choose(_parent, title, *_a, **_k):
        asked.append(title)
        return key
    monkeypatch.setattr(M.sheets, "choose", choose)
    return asked


def test_page_searches_and_renders_columns(styled_qapp, tmp_path):
    page = _page(styled_qapp, True)
    try:
        lot = _lot(tmp_path)
        page.show_page("time_machine")
        dlg = page.tool_dialog("time_machine")
        first = sorted((lot / "1. RDL4" / WID).iterdir())[0]
        dlg.open_path(first)
        assert _wait(styled_qapp, lambda: _ready(dlg) and dlg._result is not None)
        assert len(dlg._result.steps) == 2
        assert dlg._result.steps[1].candidates
        from aoi_verification.app.ui.widgets.time_machine_dialog import _Tile
        assert len(dlg.cards_scroll.widget().findChildren(_Tile)) == 2
    finally:
        page.close()
        _prefs.patch(dev_mode=False)


def test_flow_prev_next_basket_and_sheet(styled_qapp, tmp_path):
    """Defect Tracking 흐름 — 결함을 넘기고, 담고, 담은 것만 엑셀 데이터가 된다(거리 칸 없음)."""
    from aoi_verification.app.ui.widgets.time_machine_dialog import TimeMachineDialog
    lot = _lot(tmp_path, n_defects=3)
    dlg = TimeMachineDialog()
    dlg.resize(1300, 850)
    dlg.show()
    try:
        dlg.open_path(lot)                                  # LOT 폴더를 넣어도 첫 Step 이 기준
        assert _wait(styled_qapp, lambda: _ready(dlg))
        assert len(dlg.photos()) == 3
        dlg.next_defect()
        assert dlg._idx == 1
        dlg.toggle_take()
        assert dlg.is_taken() and _star(dlg).isChecked()
        assert dlg.basket_label.text() == i18n.KO.TM_BASKET_TOP_FMT.format(n=1)
        assert dlg.film_badge(1) == (1, True)               # 아래 줄 — 짝 있는 Step 수 · ★
        dlg.prev_defect()
        assert dlg._idx == 0 and not dlg.is_taken() and not _star(dlg).isChecked()
        sheet = dlg.build_sheet()
        assert sheet is not None and len(sheet.rows) == 1
        assert [h[1] for h in sheet.heads] == [True, False]
        assert sheet.rows[0].cells[0].status == i18n.KO.TM_EXCEL_ST_BASE
        # Step 줄로 숨긴 칸은 사진 칸에도 엑셀에도 없고, 아래 줄 짝 수에서도 빠진다
        other = [u for u in dlg._units if u.key != dlg._base.key][0]
        dlg.toggle_unit(other.key)
        assert len(dlg.visible_steps()) == 1
        assert len(dlg.build_sheet().heads) == 1
        assert dlg.film_badge(1) == (None, True)
    finally:
        dlg.close()


def test_unpicked_candidates_are_not_written_as_match(styled_qapp, tmp_path):
    """허용오차 안 후보가 둘이고 고르지 않았으면 엑셀에 '매칭' 이 아니라 '후보(고르지 않음)' — 고르면 '고른 후보'."""
    from aoi_verification.app.ui.widgets.time_machine_dialog import TimeMachineDialog
    lot = tmp_path / "3. LOT (S)"
    base = lot / "1. RDL4" / WID
    base.mkdir(parents=True)
    (base / f"R_X_LIVE_RDL4_NMT_{WID}_2_0_6112.7_31800.4_Bump.jpg").write_bytes(b"")
    val = lot / "2. PIDS3" / WID
    val.mkdir(parents=True)
    for x in (6162.7, 6172.7):                              # 50 · 60 µm — 둘 다 허용오차 안
        (val / f"R_X_LIVE_PIDS3_NMT_{WID}_2_0_{x:.1f}_31800.4_Bump.jpg").write_bytes(b"")
    dlg = TimeMachineDialog()
    dlg.resize(1300, 850)
    dlg.show()
    try:
        dlg.open_path(lot)
        assert _wait(styled_qapp, lambda: _ready(dlg) and dlg._result is not None)
        step = [s for s in dlg._result.steps if not s.is_target][0]
        assert len(step.candidates) == 2 and not step.near_exact
        dlg.toggle_take()
        cell = dlg.build_sheet().rows[0].cells[1]
        assert cell.status == i18n.KO.TM_EXCEL_ST_UNPICKED
        dlg.choose(step, step.candidates[1].path)
        cell = dlg.build_sheet().rows[0].cells[1]
        assert cell.status == i18n.KO.TM_EXCEL_ST_PICKED and cell.photo == step.candidates[1].path
    finally:
        dlg.close()


def test_sheet_title_follows_the_base_lot(styled_qapp, tmp_path, monkeypatch):
    """다른 LOT 을 더해 기준을 그 LOT 의 Step 으로 바꿔도 담은 Defect 는 남고(묻지 않는다),
    엑셀 제목에는 두 LOT · 기준 개수가, 줄마다 그 줄의 기준 칸이 들어간다."""
    from aoi_verification.app.ui.widgets.time_machine_dialog import TimeMachineDialog
    a = _lot(tmp_path / "A")
    b_root = tmp_path / "B"
    b = b_root / "7. OTHER (S)"
    d = b / "1. RDL4" / WID
    d.mkdir(parents=True)
    (d / f"R_X_LIVE_RDL4_NMT_{WID}_2_0_6112.7_31800.4_Bump.jpg").write_bytes(b"")
    dlg = TimeMachineDialog()
    dlg.resize(1300, 850)
    dlg.show()
    try:
        dlg.open_path(a)
        assert _wait(styled_qapp, lambda: _ready(dlg))
        dlg.toggle_take()
        first = dlg._result.target
        assert a.name in dlg.build_sheet().title
        asked = _answer(monkeypatch, "drop")
        dlg.add_folder(b)
        assert _wait(styled_qapp, lambda: any(u.lot_dir == b for u in dlg._units))
        i = next(k for k, u in enumerate(dlg._base_units()) if u.lot_dir == b)
        dlg._on_base_changed(i)
        assert asked == []                                  # 같은 자재 안에서 기준만 바꿨다 — 묻지 않는다
        assert _wait(styled_qapp, lambda: _ready(dlg) and dlg._session.base_unit.lot_dir == b)
        assert dlg._basket == [first]                       # 담은 Defect 가 남았다
        dlg.toggle_take()
        sheet = dlg.build_sheet()
        assert len(sheet.rows) == 2
        assert b.name in sheet.title and a.name in sheet.title
        assert i18n.KO.TM_EXCEL_BASES_FMT.format(n=2) in sheet.title
        assert sum(1 for _n, is_base in sheet.heads if is_base) == 2
        for row in sheet.rows:                              # 줄마다 제 기준 칸이 '기준'
            assert sum(1 for c in row.cells if c.status == i18n.KO.TM_EXCEL_ST_BASE) == 1
        assert dlg.loaded_label.text().startswith(b.name)
    finally:
        dlg.close()


def test_opening_another_lot_asks_before_dropping_the_basket(styled_qapp, tmp_path, monkeypatch):
    """다른 자재를 새로 열 때만 담은 Defect 를 버린다고 묻는다."""
    from aoi_verification.app.ui.widgets.time_machine_dialog import TimeMachineDialog
    a = _lot(tmp_path / "A")
    b = _lot(tmp_path / "B")
    dlg = TimeMachineDialog()
    dlg.resize(1300, 850)
    dlg.show()
    try:
        dlg.open_path(a)
        assert _wait(styled_qapp, lambda: _ready(dlg))
        dlg.toggle_take()
        from aoi_verification.app.ui.widgets import time_machine_dialog as M
        answers = iter(["base", "drop"])
        asked2 = []
        monkeypatch.setattr(M.sheets, "choose", lambda _p, title, *_a, **_k: (asked2.append(title), next(answers))[1])
        dlg.route([b])                                      # [기준으로 열기] 를 고르면 그때 묻는다
        assert asked2 == [i18n.KO.TM_ROUTE_TITLE, i18n.KO.TM_BASKET_ASK_TITLE]
        assert _wait(styled_qapp, lambda: _ready(dlg) and dlg._opened.lot == b)
        assert dlg._basket == []
    finally:
        dlg.close()


def test_basket_survives_while_the_new_base_is_still_loading(styled_qapp, tmp_path, monkeypatch):
    """기준을 바꿔 읽는 중(세션 없음)에도 담은 Defect 를 출력할 수 있고, 다른 자재를 열면 먼저 묻는다."""
    from aoi_verification.app.ui.widgets.time_machine_dialog import TimeMachineDialog
    from aoi_verification.app.ui.widgets import time_machine_dialog as M
    a = _lot(tmp_path / "A")
    b = _lot(tmp_path / "B")
    dlg = TimeMachineDialog()
    dlg.resize(1300, 850)
    dlg.show()
    try:
        dlg.open_path(a)
        assert _wait(styled_qapp, lambda: _ready(dlg))
        dlg.toggle_take()
        others = [i for i, u in enumerate(dlg._base_units()) if u.key != dlg._base.key]
        dlg._on_base_changed(others[0])
        assert dlg._session is None and len(dlg._basket) == 1      # 새 기준을 아직 읽는 중
        assert dlg.build_sheet() is not None
        dlg._render_head()
        assert dlg.excel_btn.isEnabled()
        asked = []
        monkeypatch.setattr(M.sheets, "choose", lambda _p, title, *_a, **_k: (asked.append(title), "cancel")[1])
        dlg.route([b])
        assert asked == [i18n.KO.TM_BASKET_ASK_TITLE]
        assert len(dlg._basket) == 1
    finally:
        dlg.close()


def _device(root):
    dev = root / "113. DEV"
    for name in ("1. AAA (LYS)", "2. BBB (BSX)"):
        d = dev / name / "1. RDL4" / WID
        d.mkdir(parents=True)
        (d / f"R_X_LIVE_RDL4_NMT_{WID}_2_0_6112.7_31800.4_Bump.jpg").write_bytes(b"")
    return dev


@pytest.mark.parametrize("answer,picks", [("pick", 1), ("close", 0)])
def test_device_folder_asks_for_a_lot_folder(styled_qapp, tmp_path, monkeypatch, answer, picks):
    """LOT 가 여럿인 폴더 — 타일 대신 'LOT 폴더를 골라 주세요' 창.  보던 화면 · 담은 것은 그대로."""
    from aoi_verification.app.ui.widgets.time_machine_dialog import TimeMachineDialog
    a, dev = _lot(tmp_path / "A"), _device(tmp_path)
    dlg = TimeMachineDialog()
    dlg.resize(1200, 800)
    dlg.show()
    try:
        dlg.open_path(a)
        assert _wait(styled_qapp, lambda: _ready(dlg))
        dlg.toggle_take()
        picked = []
        monkeypatch.setattr(dlg, "_on_pick", lambda: picked.append(1))
        asked = _answer(monkeypatch, answer)
        dlg.open_path(dev)
        assert _wait(styled_qapp, lambda: bool(asked))
        assert asked == [i18n.KO.TM_ABOVE_TITLE] and len(picked) == picks
        assert dlg._opened.lot == a and len(dlg._basket) == 1 and _ready(dlg)
    finally:
        dlg.close()


def test_cancel_leaves_stopped_box_with_retry(styled_qapp, tmp_path):
    """찾는 중 [취소] — 화면이 비지 않고 '찾기를 멈췄습니다' + [다시 찾기] 가 남는다."""
    from aoi_verification.app.ui.widgets.time_machine_dialog import TimeMachineDialog
    lot = _lot(tmp_path, n_defects=2)
    dlg = TimeMachineDialog()
    dlg.resize(1200, 800)
    dlg.show()
    try:
        dlg.open_path(lot)
        assert _wait(styled_qapp, lambda: _ready(dlg))
        from aoi_verification.app.coords import clear_caches
        clear_caches()                                  # 읽은 것을 비우고 처음부터 다시 찾기 시작
        dlg._sess_cache.clear()
        dlg._start_prepare()
        dlg._cancel()                                   # 결과가 오기 전에 멈춘다
        styled_qapp.processEvents()
        assert dlg.body.currentIndex() == 1 and not dlg.film.isVisible()
        dlg.retry_btn.click()
        assert _wait(styled_qapp, lambda: _ready(dlg))
        assert dlg.body.currentIndex() == 0
    finally:
        dlg.close()


def _two_wafer_lot(root, n=2):
    lot = root / "3. LOT (S)"
    for wid in (WID, "S3RNW099XMC6"):
        for step, name in (("1. RDL4", "RDL4"), ("2. PIDS3", "PIDS3")):
            d = lot / step / wid
            d.mkdir(parents=True)
            for k in range(n):
                (d / f"R_X_LIVE_{name}_NMT_{wid}_{2 + 3 * k}_0_{6112.7 + k:.1f}_31800.4_Bump.jpg").write_bytes(b"")
    return lot


def test_route_inside_the_lot_moves_without_reopening(styled_qapp, tmp_path, monkeypatch):
    """지금 연 LOT 안의 사진 · 웨이퍼를 넣으면 다시 열지 않고 그 자리로 — 다른 Step 사진은 짝인 기준 Defect 로."""
    from aoi_verification.app.models import time_machine as TM
    from aoi_verification.app.ui.widgets.time_machine_dialog import TimeMachineDialog
    lot = _two_wafer_lot(tmp_path, n=3)
    dlg = TimeMachineDialog()
    dlg.resize(1300, 850)
    dlg.show()
    try:
        dlg.open_path(lot)
        assert _wait(styled_qapp, lambda: _ready(dlg))
        asked = _answer(monkeypatch, "cancel")
        opened = []
        monkeypatch.setattr(dlg, "open_path", lambda p: opened.append(p))
        third = dlg.photos()[2]
        dlg.route([third])                                  # 보던 웨이퍼의 Defect — 그 Defect 로
        assert dlg._idx == 2
        other = sorted((lot / "2. PIDS3" / WID).iterdir())[1]
        dlg.route([other])                                  # 다른 Step 의 사진 — 짝인 기준 Defect 로
        assert dlg._result.target.name.split("_")[6:8] == other.name.split("_")[6:8]
        dlg.route([lot])                                    # LOT 자체 — 이미 연 LOT
        assert opened == [] and asked == []
        other_w = lot / "1. RDL4" / "S3RNW099XMC6"
        # 다른 웨이퍼는 뒤에서 미리 준비된다(아래 줄 배지) — 다 될 때까지 기다린 뒤 옮긴다.
        assert _wait(styled_qapp, lambda: (dlg._base.key, str(other_w)) in dlg._sess_cache)
        calls = []
        real = TM.prepare
        monkeypatch.setattr(TM, "prepare", lambda *a, **k: (calls.append(a[1]), real(*a, **k))[1])
        dlg.route([other_w])                                # 같은 Step 의 다른 웨이퍼 — 웨이퍼만 바꾼다
        assert _wait(styled_qapp, lambda: _ready(dlg) and dlg._wafer.name == "S3RNW099XMC6")
        dlg.route([lot / "1. RDL4" / WID])                  # 돌아가도 읽은 것을 다시 쓴다(준비 없음)
        styled_qapp.processEvents()
        assert dlg._wafer.name == WID and calls == [] and _ready(dlg)
        assert opened == [] and asked == []
    finally:
        dlg.close()


def test_route_outside_asks_base_or_add(styled_qapp, tmp_path, monkeypatch):
    """LOT 밖의 폴더는 '기준으로 열기 / 비교에 더하기' 를 묻는다 — 더하면 새 칸만 준비해 합친다."""
    from aoi_verification.app.ui.widgets.time_machine_dialog import TimeMachineDialog
    a = _lot(tmp_path / "A")
    b = tmp_path / "B" / "7. OTHER (S)"
    d = b / "1. RDL4" / WID
    d.mkdir(parents=True)
    (d / f"R_X_LIVE_RDL4_NMT_{WID}_2_0_6112.7_31800.4_Bump.jpg").write_bytes(b"")
    dlg = TimeMachineDialog()
    dlg.resize(1300, 850)
    dlg.show()
    try:
        dlg.open_path(a)
        assert _wait(styled_qapp, lambda: _ready(dlg))
        asked = _answer(monkeypatch, "add")
        dlg.route([b])
        assert asked == [i18n.KO.TM_ROUTE_TITLE]
        assert _wait(styled_qapp, lambda: _ready(dlg) and any(u.lot_dir == b for u in dlg._units))
        assert dlg._opened.lot == a                         # 기준 LOT 은 그대로
        assert len(dlg._result.steps) == 3
    finally:
        dlg.close()


def test_excel_marks_unread_steps_not_as_no_pair(styled_qapp, tmp_path):
    """멈춰서 표가 오지 않은 Step 은 엑셀에 '짝 없음' 이 아니라 '읽지 않음' — 짝이 없다고 단정하지 않는다."""
    from aoi_verification.app.ui.widgets.time_machine_dialog import TimeMachineDialog
    dlg = TimeMachineDialog()
    dlg.resize(1300, 850)
    dlg.show()
    try:
        dlg.open_path(_lot(tmp_path))
        assert _wait(styled_qapp, lambda: _ready(dlg) and dlg._result is not None)
        dlg.toggle_take()
        other = [u for u in dlg._units if u.key != dlg._base.key][0]
        dlg._session.tables.pop(other.key)                  # [취소] 로 멈춰 이 칸의 표가 오지 않았다
        dlg._halted.add(other.key)
        cell = dlg.build_sheet().rows[0].cells[1]
        assert cell.status == i18n.KO.TM_EXCEL_ST_UNREAD and cell.photo is None
        dlg._halted.discard(other.key)                      # 다 읽고도 짝이 없으면 그대로 '짝 없음'
        assert dlg.build_sheet().rows[0].cells[1].status == i18n.KO.TM_EXCEL_ST_NONE
    finally:
        dlg.close()


class _FakePrep:
    def isRunning(self):
        return False

    def requestInterruption(self):
        pass


def test_save_during_prepare_can_wait_until_read(styled_qapp, tmp_path, monkeypatch):
    """아직 읽는 Step 이 있을 때 저장하면 묻는다 — [다 읽은 뒤 저장] 이면 준비가 끝난 뒤 저장 창을 연다."""
    from aoi_verification.app.ui.widgets.time_machine_dialog import TimeMachineDialog
    dlg = TimeMachineDialog()
    dlg.resize(1300, 850)
    dlg.show()
    opened = []
    try:
        dlg.open_path(_lot(tmp_path))
        assert _wait(styled_qapp, lambda: _ready(dlg) and dlg._result is not None)
        dlg.toggle_take()
        monkeypatch.setattr(dlg._xlsx_picker, "open", lambda *a, **k: opened.append(a))
        other = [u for u in dlg._units if u.key != dlg._base.key][0]
        dlg._session.tables.pop(other.key)
        dlg._pending.add(other.key)                         # 준비가 아직 이 칸을 읽는 중
        dlg._prep = _FakePrep()
        asked = _answer(monkeypatch, "cancel")
        dlg.save_excel()
        assert asked == [i18n.KO.TM_EXCEL_WAIT_TITLE] and not opened
        _answer(monkeypatch, "after")
        dlg.save_excel()
        assert not opened                                   # 아직 저장 창을 열지 않는다
        dlg._on_prepared(dlg._gen)
        assert _wait(styled_qapp, lambda: len(opened) == 1)  # 다 읽은 뒤 연다(빠진 표는 그 전에 채운다)
        dlg._session.tables.pop(other.key, None)
        _answer(monkeypatch, "now")                         # 지금 저장 — 안 읽은 칸은 '읽지 않음'
        dlg._prep = _FakePrep()
        dlg._pending.add(other.key)
        dlg.save_excel()
        assert len(opened) == 2
        assert dlg._pending_excel.rows[0].cells[1].status == i18n.KO.TM_EXCEL_ST_UNREAD
    finally:
        dlg._prep = None
        dlg.close()


def test_added_step_still_reading_stays_in_excel(styled_qapp, tmp_path, monkeypatch):
    """방금 더해 아직 표가 안 온 Step 도 엑셀 열에 남고('읽지 않음'), 저장 전에 묻는다 — 말없이 빠지지 않는다."""
    from aoi_verification.app.ui.widgets.time_machine_dialog import TimeMachineDialog
    dlg = TimeMachineDialog()
    dlg.resize(1300, 850)
    dlg.show()
    try:
        dlg.open_path(_lot(tmp_path))
        assert _wait(styled_qapp, lambda: _ready(dlg) and dlg._result is not None)
        dlg.toggle_take()
        added = [u for u in dlg._units if u.key != dlg._base.key][0]
        dlg._session.tables.pop(added.key)                  # 더한 칸 — 표가 오기 전에는 화면 몫 단위에 없다
        dlg._session.units = [u for u in dlg._session.units if u.key != added.key]
        dlg._pending.add(added.key)
        sheet = dlg.build_sheet()
        assert [h[0] for h in sheet.heads] == [u.label for u in dlg._units]
        assert sheet.rows[0].cells[1].status == i18n.KO.TM_EXCEL_ST_UNREAD
        dlg._prep = _FakePrep()
        asked = _answer(monkeypatch, "cancel")
        dlg.save_excel()
        assert asked == [i18n.KO.TM_EXCEL_WAIT_TITLE]
    finally:
        dlg._prep = None
        dlg.close()


def test_arrow_keys_move_even_when_focus_is_on_the_left_menu(styled_qapp, tmp_path):
    """끼운 화면 — 왼쪽 메뉴 버튼에 초점이 남아 있어도 ← → 가 Defect 를 옮긴다(예전엔 안 울렸다)."""
    from PyQt6.QtCore import Qt
    from PyQt6.QtTest import QTest
    page = _page(styled_qapp, True)
    try:
        lot = _lot(tmp_path, n_defects=3)
        page.show_page("time_machine")
        dlg = page.tool_dialog("time_machine")
        dlg.open_path(lot)
        assert _wait(styled_qapp, lambda: _ready(dlg) and dlg._result is not None)
        QTest.qWaitForWindowActive(page.window())
        page.time_machine_btn.setFocus()
        # 화면 전환 그림이 걷힐 때까지(그동안은 키를 버린다) 누른다
        assert _wait(styled_qapp, lambda: (QTest.keyClick(page.time_machine_btn, Qt.Key.Key_Right), dlg._idx >= 1)[1])
        at = dlg._idx
        QTest.keyClick(page.time_machine_btn, Qt.Key.Key_Left)
        assert dlg._idx == at - 1
    finally:
        page.close()
        _prefs.patch(dev_mode=False)


def test_head_has_size_row_small_star_and_no_offset_on_photo(styled_qapp, tmp_path):
    """크기 막대는 머리줄 · 오른쪽 아래 '2 / 5 ← →' 글은 없다 · 담기 별은 작게 · 사진 위 글에 보정값이 없다(툴팁에만)."""
    import dataclasses
    from aoi_verification.app.ui.widgets.time_machine_dialog import TimeMachineDialog, pick_of
    lot = _lot(tmp_path, n_defects=2)
    dlg = TimeMachineDialog()
    dlg.resize(1300, 850)
    dlg.show()
    try:
        dlg.open_path(lot)
        assert _wait(styled_qapp, lambda: _ready(dlg) and dlg._result is not None)
        assert dlg.size_row.parent().property("role") == "ovHeader"
        assert not hasattr(dlg, "pos_label")
        assert _star(dlg).width() == _star(dlg).height() == 24          # 동그라미
        res = dataclasses.replace(dlg._result.steps[1], offset=(87.0, -91.0), offset_applied=True)
        cand, state = pick_of(res, None, dlg.tol())
        assert "87" not in dlg.tile_status(res, cand, state)
        assert any("87" in line for line in dlg.tile_details(res))
    finally:
        dlg.close()


def test_photo_opens_large_on_double_click_like_the_rest_of_the_app(styled_qapp, tmp_path, monkeypatch):
    """다른 화면처럼 두 번 누르면 바로 크게(기다림 없음) — 한 번 누름은 열지 않는다."""
    from PyQt6.QtCore import Qt
    from PyQt6.QtTest import QTest
    from aoi_verification.app.ui.widgets import time_machine_dialog as M
    opened = []
    monkeypatch.setattr(M.photo_menu, "open_large", lambda _o, path, **_k: opened.append(path))
    lot = _lot(tmp_path, n_defects=1)
    dlg = M.TimeMachineDialog()
    dlg.resize(1300, 850)
    dlg.show()
    try:
        dlg.open_path(lot)
        assert _wait(styled_qapp, lambda: _ready(dlg) and dlg._result is not None)
        base = [t for t in dlg.cards_scroll.widget().findChildren(M._Tile) if t.res is not None and t.res.is_target][0]
        QTest.mouseClick(base.big, Qt.MouseButton.LeftButton)
        QTest.qWait(700)                                     # 예전엔 이만큼 기다린 뒤 열렸다
        assert opened == []
        QTest.mouseDClick(base.big, Qt.MouseButton.LeftButton)
        assert opened == [base.big.path]
    finally:
        dlg.close()


def test_cards_are_not_rebuilt_right_after_loading(styled_qapp, tmp_path):
    """읽는 동안 창 폭이 바뀌어 예약된 '다시 맞추기' 는 그 사이 새로 그리면 버린다 — 같은 칸을 한 번 더 만들었다."""
    from aoi_verification.app.ui.widgets.time_machine_dialog import TimeMachineDialog
    dlg = TimeMachineDialog()
    dlg.open_path(_lot(tmp_path))
    assert _wait(styled_qapp, lambda: _ready(dlg) and dlg._result is not None)
    dlg._relayout_timer.start()
    dlg._render()
    assert not dlg._relayout_timer.isActive()
    dlg.close()


def test_wafers_flow_in_one_strip_and_basket_crosses_them(styled_qapp, tmp_path, monkeypatch):
    """웨이퍼를 고르지 않는다(사용자 고름 2026-12-17 '1A') — 아래 줄에 웨이퍼가 이어 붙고 ← → 로 넘어가며,
    넘어가도 담은 Defect 는 그대로 · 엑셀은 웨이퍼마다 제 줄."""
    from aoi_verification.app.models import time_machine as TM
    from aoi_verification.app.ui.widgets.time_machine_dialog import TimeMachineDialog
    lot = _two_wafer_lot(tmp_path, n=2)
    dlg = TimeMachineDialog()
    dlg.resize(1300, 850)
    dlg.show()
    try:
        dlg.open_path(lot / "1. RDL4" / WID)
        assert _wait(styled_qapp, lambda: _ready(dlg) and len(dlg._strip) == 4)
        asked = _answer(monkeypatch, "cancel")
        assert dlg.film.count() == 4
        assert dlg.is_wafer_start(0) and not dlg.is_wafer_start(1) and dlg.is_wafer_start(2)
        assert dlg.wafer_label.text() == i18n.KO.TM_WAFER_POS_FMT.format(name=WID, k=1, n=2)
        dlg.toggle_take()                                   # 첫 웨이퍼 첫 Defect 담기
        dlg.next_defect()
        dlg.next_defect()                                   # 둘째 웨이퍼 첫 Defect 로 넘어간다
        assert _wait(styled_qapp, lambda: _ready(dlg) and dlg._wafer.name == "S3RNW099XMC6")
        assert dlg._idx == 0 and dlg.film.currentRow() == 2
        assert len(dlg._basket) == 1 and asked == []        # 웨이퍼를 넘어도 묻지 않고 담은 것은 남는다
        dlg.toggle_take()
        sheet = dlg.build_sheet()
        assert [r.wafer for r in sheet.rows] == [WID, "S3RNW099XMC6"]
        assert i18n.KO.TM_EXCEL_WAFERS_FMT.format(n=2) in sheet.title
        assert dlg.film_badge(0) == (1, True) and dlg.film_badge(2) == (1, True)
        calls = []
        real = TM.prepare
        monkeypatch.setattr(TM, "prepare", lambda *a, **k: (calls.append(a[1]), real(*a, **k))[1])
        dlg.prev_defect()                                   # 앞 웨이퍼 마지막 Defect — 읽어 둔 것을 다시 쓴다
        styled_qapp.processEvents()
        assert dlg._wafer.name == WID and dlg._idx == 1 and calls == []
    finally:
        dlg.close()


def _review_lot(root):
    lot = root / "3. LOT (S)"
    for step, name in (("1. RDL4", "RDL4"), ("2. PIDS3", "PIDS3"), ("3. PIDS3 재리뷰", "PIDS3")):
        d = lot / step / WID
        d.mkdir(parents=True)
        (d / f"R_X_LIVE_{name}_NMT_{WID}_2_0_6112.7_31800.4_Bump.jpg").write_bytes(b"")
    return lot


def test_side_list_and_first_or_rereview_buttons(styled_qapp, tmp_path):
    """왼쪽 Step 목록(2A) — 줄을 누르면 숨김, 위 [전체 · 1차 · 재리뷰](3A) 는 한 번에 고른다(기준은 늘 보인다)."""
    from PyQt6.QtCore import Qt
    from PyQt6.QtTest import QTest
    from aoi_verification.app.ui.widgets import time_machine_dialog as M
    lot = _review_lot(tmp_path)
    dlg = M.TimeMachineDialog()
    dlg.resize(1300, 850)
    dlg.show()
    try:
        dlg.open_path(lot)
        assert _wait(styled_qapp, lambda: _ready(dlg))
        rows = [r for r in dlg._side.findChildren(M._StepRow) if not r.isHidden()]
        assert len(rows) == 3 and dlg._side.isVisible() and dlg._seg_host.isVisible()
        assert [r.chip for r in rows] == [i18n.KO.TM_CHIP_BASE, "", i18n.KO.TM_CHIP_RE]
        first, re_ = rows[1].key, rows[2].key
        assert dlg.seg_mode() == M.SEG_ALL and dlg.seg_btns[M.SEG_ALL].isChecked()
        dlg.seg_btns[M.SEG_FIRST].click()
        assert dlg._hidden == {re_} and dlg.seg_btns[M.SEG_FIRST].isChecked()
        dlg.seg_btns[M.SEG_RE].click()
        assert dlg._hidden == {first} and dlg.seg_mode() == M.SEG_RE
        dlg.seg_btns[M.SEG_ALL].click()
        assert dlg._hidden == set()
        styled_qapp.processEvents()                              # 새 줄은 다음 이벤트에 보인다
        rows = [r for r in dlg._side.findChildren(M._StepRow) if not r.isHidden()]
        QTest.mouseClick(rows[0], Qt.MouseButton.LeftButton)     # 기준 줄은 눌러도 그대로
        assert dlg._hidden == set()
        styled_qapp.processEvents()                              # 새 줄은 다음 이벤트에 보인다
        rows = [r for r in dlg._side.findChildren(M._StepRow) if not r.isHidden()]
        QTest.mouseClick(rows[1], Qt.MouseButton.LeftButton)     # 줄 전체가 누르는 자리
        assert dlg._hidden == {first}
        assert dlg.seg_mode() == M.SEG_RE                        # 1차 칸을 다 숨겼다 = 재리뷰만
        assert not any(b.isChecked() for m, b in dlg.seg_btns.items() if m != M.SEG_RE)
    finally:
        dlg.close()


def test_other_wafers_get_badges_without_visiting(styled_qapp, tmp_path):
    """지금 웨이퍼를 다 읽으면 다른 웨이퍼를 뒤에서 미리 준비한다 — 가 보지 않은 웨이퍼도 짝 수 배지가 뜬다."""
    from aoi_verification.app.ui.widgets.time_machine_dialog import TimeMachineDialog
    lot = _two_wafer_lot(tmp_path, n=2)
    dlg = TimeMachineDialog()
    dlg.resize(1300, 850)
    dlg.show()
    try:
        dlg.open_path(lot / "1. RDL4" / WID)
        assert _wait(styled_qapp, lambda: _ready(dlg) and len(dlg._strip) == 4)
        assert _wait(styled_qapp, lambda: dlg.film_badge(2)[0] is not None)
        assert dlg.film_badge(2) == (1, False) and dlg._wafer.name == WID      # 화면 웨이퍼는 그대로
    finally:
        dlg.close()


def test_film_scroll_does_not_become_a_long_wait(styled_qapp, tmp_path):
    """스크롤 값이 '기다릴 ms' 로 들어가지 않는다(오른쪽으로 갈수록 썸네일이 늦게 뜨던 원인)."""
    from aoi_verification.app.ui.widgets.time_machine_dialog import TimeMachineDialog
    lot = _two_wafer_lot(tmp_path, n=30)
    dlg = TimeMachineDialog()
    dlg.resize(1300, 850)
    dlg.show()
    try:
        dlg.open_path(lot / "1. RDL4" / WID)
        assert _wait(styled_qapp, lambda: _ready(dlg) and len(dlg._strip) == 60)
        sb = dlg.film.horizontalScrollBar()
        assert sb.maximum() > 500
        dlg._film_timer.stop()
        sb.setValue(sb.maximum())
        assert dlg._film_timer.isActive() and dlg._film_timer.interval() == 40
        assert dlg._film_timer.remainingTime() < 200          # 타이머 반올림 여유 — 버그면 스크롤 값(>500)이 들어간다
    finally:
        dlg.close()


def test_film_icon_survives_a_strip_rebuild(styled_qapp, tmp_path):
    """그림을 읽는 사이 아래 줄을 다시 그려도(옛 칸이 지워져도) 그림이 제 줄에 들어가고, 다시 그리면 되쓴다."""
    from PyQt6.QtGui import QColor, QImage
    from aoi_verification.app.ui.widgets.time_machine_dialog import TimeMachineDialog
    lot = _two_wafer_lot(tmp_path, n=2)
    dlg = TimeMachineDialog()
    dlg.resize(1300, 850)
    dlg.show()
    try:
        dlg.open_path(lot / "1. RDL4" / WID)
        assert _wait(styled_qapp, lambda: _ready(dlg) and len(dlg._strip) == 4)
        img = QImage(8, 8, QImage.Format.Format_RGB32)
        img.fill(QColor("red"))
        p = dlg._strip[3][1]
        dlg._fill_film()                                    # 다시 그림 — 옛 칸은 지워졌다
        dlg._on_film_thumb(dlg._fgen, str(p), 72, img)      # 늦게 온 그림
        assert not dlg.film.item(3).icon().isNull()
        dlg._fill_film()
        assert not dlg.film.item(3).icon().isNull()         # 다시 읽지 않고 되쓴다
    finally:
        dlg.close()


def test_base_change_puts_the_film_back_to_the_start(styled_qapp, tmp_path):
    """Layer(기준)를 바꾸면 아래 줄이 지금 Defect 부터 — 첫 Defect 면 처음(스크롤 0)."""
    from aoi_verification.app.ui.widgets.time_machine_dialog import TimeMachineDialog
    lot = _two_wafer_lot(tmp_path, n=30)
    dlg = TimeMachineDialog()
    dlg.resize(1300, 850)
    dlg.show()
    try:
        dlg.open_path(lot / "1. RDL4" / WID)
        assert _wait(styled_qapp, lambda: _ready(dlg) and len(dlg._strip) == 60)
        sb = dlg.film.horizontalScrollBar()
        sb.setValue(sb.maximum())
        i = next(k for k, u in enumerate(dlg._base_units()) if u.label.startswith("2."))
        dlg._on_base_changed(i)
        assert _wait(styled_qapp, lambda: _ready(dlg) and len(dlg._strip) == 60 and dlg.film.currentRow() == 0)
        styled_qapp.processEvents()
        assert sb.value() == 0
    finally:
        dlg.close()


def test_step_row_right_click_does_nothing(styled_qapp, tmp_path, monkeypatch):
    """왼쪽 Step 목록 줄을 오른쪽 버튼으로 눌러도 메뉴가 뜨지 않는다(사용자 지시 2026-12-17)."""
    from PyQt6.QtCore import QPoint
    from PyQt6.QtGui import QContextMenuEvent
    from PyQt6.QtWidgets import QMenu
    from aoi_verification.app.ui.widgets.time_machine_dialog import TimeMachineDialog, _StepRow
    shown = []
    monkeypatch.setattr(QMenu, "exec", lambda self, *a, **k: shown.append(self) or None)
    dlg = TimeMachineDialog()
    dlg.resize(1300, 850)
    dlg.show()
    try:
        dlg.open_path(_lot(tmp_path))
        assert _wait(styled_qapp, lambda: _ready(dlg))
        rows = [r for r in dlg.findChildren(_StepRow) if r.isVisible()]
        assert len(rows) == 2
        hidden = set(dlg._hidden)
        for r in rows:
            ev = QContextMenuEvent(QContextMenuEvent.Reason.Mouse, QPoint(5, 5), r.mapToGlobal(QPoint(5, 5)))
            styled_qapp.sendEvent(r, ev)
            assert ev.isAccepted()
        styled_qapp.processEvents()
        assert shown == [] and dlg._hidden == hidden
    finally:
        dlg.close()


def test_top_button_reads_save_excel(styled_qapp):
    from aoi_verification.app.ui.widgets.time_machine_dialog import TimeMachineDialog
    dlg = TimeMachineDialog()
    try:
        assert dlg.excel_btn.text() == "엑셀로 저장"
    finally:
        dlg.close()


# ------------------------------------------------------------------ 개선 2026-12-22 (4 · 5 · 6 · 7 · 10 · 11)
def _open(qapp, path):
    from aoi_verification.app.ui.widgets.time_machine_dialog import TimeMachineDialog
    dlg = TimeMachineDialog()
    dlg.resize(1300, 850)
    dlg.show()
    dlg.open_path(path)
    assert _wait(qapp, lambda: _ready(dlg) and dlg._result is not None)
    return dlg


def _other(dlg):
    return [u for u in dlg._units if u.key != dlg._base.key][0]


def _slow_prepare(monkeypatch):
    """``TM.prepare`` 가 기준을 읽은 뒤 문이 열릴 때까지 표를 내지 않는다."""
    import threading
    from aoi_verification.app.models import time_machine as TM
    gate, real = threading.Event(), TM.prepare

    def slow(*a, **k):
        on_start = k.get("on_start")

        def started(s):
            if on_start:
                on_start(s)
            gate.wait(10)
        return real(*a, **dict(k, on_start=started))
    monkeypatch.setattr(TM, "prepare", slow)
    return gate


def test_die_number_shown_is_the_equipment_screen_number(styled_qapp, tmp_path, monkeypatch):
    from aoi_verification.app.coords.models import DefectCoord
    from aoi_verification.app.models import time_machine as TM
    monkeypatch.setattr(TM, "_resolve_batch", lambda paths, progress=None: {
        p: DefectCoord(3, 5, 10.0, 10.0, "camtek_ini", col_shift=-1) for p in paths})
    dlg = _open(styled_qapp, _lot(tmp_path))
    try:
        base = dlg._result.steps[0]
        cand = base.candidates[0]
        assert dlg.tile_status(base, cand, "base").startswith(i18n.KO.TM_TILE_BASE_FMT.format(c=2, r=5))
        dlg.toggle_take()
        row = dlg.build_sheet().rows[0]
        assert (row.col, row.row) == (2, 5)
    finally:
        dlg.close()


def test_adding_nothing_new_does_not_strand_the_read(styled_qapp, tmp_path, monkeypatch):
    """읽는 중 이미 있는 폴더를 더해도 앞 읽기가 끝까지 간다('읽는 중' 에 멈추지 않는다)."""
    from aoi_verification.app.ui.widgets.time_machine_dialog import TimeMachineDialog
    gate = _slow_prepare(monkeypatch)
    lot = _lot(tmp_path)
    dlg = TimeMachineDialog()
    dlg.show()
    try:
        dlg.open_path(lot)
        assert _wait(styled_qapp, lambda: dlg._session is not None)
        said = []
        monkeypatch.setattr(dlg, "_say", lambda t, **k: said.append(t))
        dlg.add_folders([lot])
        assert _wait(styled_qapp, lambda: i18n.KO.TM_NOTICE_ADDED_NONE in said)
        gate.set()
        assert _wait(styled_qapp, lambda: _ready(dlg) and not dlg._pending, 5000)
    finally:
        gate.set()
        dlg.close()


@pytest.mark.parametrize("bad", ["empty", "device"])
def test_failed_open_resumes_the_stopped_read(styled_qapp, tmp_path, monkeypatch, bad):
    from aoi_verification.app.ui.widgets.time_machine_dialog import TimeMachineDialog
    gate = _slow_prepare(monkeypatch)
    _answer(monkeypatch, "close")
    if bad == "empty":
        target = tmp_path / "empty"
        target.mkdir()
    else:
        target = _device(tmp_path)
    dlg = TimeMachineDialog()
    dlg.show()
    try:
        dlg.open_path(_lot(tmp_path / "A"))
        assert _wait(styled_qapp, lambda: dlg._session is not None)
        dlg.open_path(target)
        gate.set()
        assert _wait(styled_qapp, lambda: _ready(dlg) and not dlg._pending
                     and _other(dlg).key in dlg._session.tables, 5000)
    finally:
        gate.set()
        dlg.close()


def test_cancel_while_looking_halts_instead_of_reading_forever(styled_qapp, tmp_path, monkeypatch):
    from aoi_verification.app.ui.widgets.time_machine_dialog import TimeMachineDialog
    gate = _slow_prepare(monkeypatch)
    dlg = TimeMachineDialog()
    dlg.show()
    try:
        dlg.open_path(_lot(tmp_path / "A"))
        assert _wait(styled_qapp, lambda: dlg._session is not None)
        dlg.open_path(_device(tmp_path))
        dlg._cancel()
        gate.set()
        styled_qapp.processEvents()
        assert not dlg._pending and dlg._halted == {_other(dlg).key}
    finally:
        gate.set()
        dlg.close()


def _unread(dlg):
    """담은 Defect 의 세션에서 다른 Step 표가 빠진 상태."""
    dlg._stop_bgprep()
    dlg.toggle_take()
    other = _other(dlg)
    dlg._session.tables.pop(other.key)
    return other


def test_output_reads_missing_steps_first(styled_qapp, tmp_path, monkeypatch):
    dlg = _open(styled_qapp, _lot(tmp_path))
    try:
        other = _unread(dlg)
        opened = []
        monkeypatch.setattr(dlg._xlsx_picker, "open", lambda *a, **k: opened.append(a))
        dlg.save_excel()
        assert _wait(styled_qapp, lambda: bool(opened))
        assert other.key in dlg._session.tables
        assert dlg._pending_excel.rows[0].cells[1].status == i18n.KO.TM_EXCEL_ST_MATCH
        assert _wait(styled_qapp, lambda: not dlg._loading.isVisible(), 3000)
    finally:
        dlg.close()


@pytest.mark.parametrize("how", ["cancel", "fail"])
def test_output_is_not_saved_when_filling_is_cancelled_or_fails(styled_qapp, tmp_path, monkeypatch, how):
    from aoi_verification.app.models import time_machine as TM
    dlg = _open(styled_qapp, _lot(tmp_path))
    try:
        _unread(dlg)
        opened, said = [], []
        monkeypatch.setattr(dlg._xlsx_picker, "open", lambda *a, **k: opened.append(a))
        if how == "fail":
            monkeypatch.setattr(TM, "prepare", lambda *a, **k: (_ for _ in ()).throw(OSError("NAS")))
        monkeypatch.setattr(dlg, "_say", lambda t, **k: said.append(t))
        dlg.save_excel()
        if how == "cancel":
            dlg._cancel()
        assert _wait(styled_qapp, lambda: bool(said))
        for _ in range(20):
            styled_qapp.processEvents()
        assert opened == [] and _wait(styled_qapp, lambda: not dlg._loading.isVisible(), 3000)
    finally:
        dlg.close()


def _many_lot(root, n=40):
    lot = root / "3. LOT (S)"
    base = lot / "1. RDL4" / WID
    base.mkdir(parents=True)
    (base / f"R_X_LIVE_RDL4_NMT_{WID}_2_0_6112.7_31800.4_Bump.jpg").write_bytes(b"")
    val = lot / "2. PIDS3" / WID
    val.mkdir(parents=True)
    for k in range(n):                                      # 전부 허용오차 안
        (val / f"R_X_LIVE_PIDS3_NMT_{WID}_2_0_{6113.0 + k:.1f}_31800.4_Bump.jpg").write_bytes(b"")
    return lot


def test_more_button_reaches_every_candidate(styled_qapp, tmp_path):
    from PyQt6.QtCore import Qt
    from PyQt6.QtTest import QTest
    from PyQt6.QtWidgets import QPushButton
    from aoi_verification.app.ui.widgets.time_machine_dialog import _Pic, _Tile
    dlg = _open(styled_qapp, _many_lot(tmp_path))
    try:
        dlg.size_row.slider.setValue(420)                   # 작은 후보가 두 줄을 넘고도 [+N] 이 남는 칸 폭
        dlg.resize(1300, 420)                               # 세로 스크롤이 생기게
        styled_qapp.processEvents()
        assert _wait(styled_qapp, lambda: dlg.cards_scroll.widget().findChildren(_Tile)[0].width() == 424)

        def tile():
            return [t for t in dlg.cards_scroll.widget().findChildren(_Tile) if not t.res.is_target][0]

        def small():
            return [p for p in tile().findChildren(_Pic) if p.property("role") == "tmSmall"]

        def more():
            return tile().findChildren(QPushButton)[0]
        per = (dlg.tile_w() + 4) // 56
        shown = per * 2 - 1
        assert len(small()) == shown and more().text() == i18n.KO.TM_MORE_FMT.format(n=40 - shown)
        assert more().focusPolicy() == Qt.FocusPolicy.NoFocus and more().toolTip()
        QTest.mouseClick(more(), Qt.MouseButton.LeftButton)
        styled_qapp.processEvents()
        assert len(small()) == shown + 24
        QTest.mouseClick(more(), Qt.MouseButton.LeftButton)
        styled_qapp.processEvents()
        assert len(small()) == 40 and more().text() == i18n.KO.TM_LESS
        sb = dlg.cards_scroll.verticalScrollBar()
        sb.setValue(sb.maximum())
        at = sb.value()
        assert at > 0
        dlg.choose(dlg._result.steps[1], small()[-1].path)  # 고르고 다시 그려도 그 자리 · 편 그대로
        styled_qapp.processEvents()
        assert len(small()) == 40 and dlg.cards_scroll.verticalScrollBar().value() == at
        QTest.mouseClick(more(), Qt.MouseButton.LeftButton)
        styled_qapp.processEvents()
        assert len(small()) == shown
        assert dlg.tile_status(dlg._result.steps[1], dlg._result.steps[1].candidates[0], "match").startswith(
            i18n.KO.TM_TILE_MATCH_N_FMT.format(d=dlg._result.steps[1].candidates[0].dist, n=40))
    finally:
        dlg.close()


def test_unsaved_basket_counts_what_no_file_holds(styled_qapp, tmp_path, monkeypatch):
    dlg = _open(styled_qapp, _lot(tmp_path, n_defects=2))
    try:
        assert dlg.unsaved_basket() == 0
        dlg.toggle_take()
        assert dlg.unsaved_basket() == 1
        dlg._last_excel = (tmp_path / "a.xlsx", dlg.build_sheet())
        monkeypatch.setattr(dlg, "_offer_open", lambda: None)
        dlg._on_excel_done(str(tmp_path / "a.xlsx"))
        assert dlg.unsaved_basket() == 0
        dlg.next_defect()
        dlg.toggle_take()
        assert dlg.unsaved_basket() == 1                    # 저장 뒤에 담은 것만
        dlg.prev_defect()
        dlg.toggle_take()
        dlg.toggle_take()
        assert dlg.unsaved_basket() == 2                    # 빼고 다시 담으면 다시 미저장
    finally:
        dlg.close()


@pytest.mark.parametrize("answer,closes,saves", [("save", False, 1), ("quit", True, 0), ("cancel", False, 0)])
def test_closing_the_app_asks_about_the_basket(styled_qapp, monkeypatch, answer, closes, saves):
    from types import SimpleNamespace
    mw = pytest.importorskip("aoi_verification.app.ui.main_window")
    saved, shown, asked = [], [], []
    tm = SimpleNamespace(unsaved_basket=lambda: 2, save_excel=lambda: saved.append(1))
    setup = SimpleNamespace(tool_dialog=lambda k: tm, show_page=shown.append)
    page = object()
    win = SimpleNamespace(_close_without_asking=False, _stack=SimpleNamespace(currentWidget=lambda: page),
                          _select_page=None, _match_page=None, _match_review_page=None, _result_page=None,
                          _setup_page=setup, _show_page=lambda w: None)
    monkeypatch.setattr(mw.sheets, "choose",
                        lambda _p, title, text, *a, **k: asked.append((title, text)) or answer)
    monkeypatch.setattr(mw.deferred, "call_later", lambda _o, _ms, fn: fn())
    assert mw.MainWindow._confirm_close(win) is closes
    assert asked == [(i18n.KO.TM_BASKET_ASK_TITLE, i18n.KO.TM_CLOSE_BASKET_FMT.format(n=2))]
    assert len(saved) == saves and shown == (["time_machine"] if saves else [])
    win._setup_page = None                                  # 화면이 아직 없다
    assert mw.MainWindow._confirm_close(win) is True


def test_ui_thread_does_not_list_folders_after_the_read(styled_qapp, tmp_path, monkeypatch):
    from aoi_verification.app.coords import kla_info
    dlg = _open(styled_qapp, _two_wafer_lot(tmp_path, n=2) / "1. RDL4" / WID)
    try:
        assert _wait(styled_qapp, lambda: len(dlg._strip) == 4 and len(dlg._sess_cache) == 2)
        calls = []
        real = kla_info._info_candidates
        monkeypatch.setattr(kla_info, "_info_candidates", lambda f: (calls.append(f), real(f))[1])
        dlg.next_defect()
        dlg._fill_film()
        styled_qapp.processEvents()
        assert calls == []
    finally:
        dlg.close()


def test_background_read_resumes_and_fills_holes(styled_qapp, tmp_path):
    """읽어 둔 웨이퍼로 가도 미리 읽기를 다시 켜고, 표가 빠진 세션도 채운다."""
    dlg = _open(styled_qapp, _two_wafer_lot(tmp_path, n=2) / "1. RDL4" / WID)
    try:
        assert _wait(styled_qapp, lambda: len(dlg._sess_cache) == 2 and len(dlg._strip) == 4)
        other = _other(dlg)
        far = next(s for k, s in dlg._sess_cache.items() if s is not dlg._session)
        far.tables.pop(other.key)
        dlg._stop_bgprep()
        dlg._start_prepare()                                # 읽어 둔 웨이퍼 — 빠진 칸 없음
        assert _wait(styled_qapp, lambda: other.key in far.tables, 5000)
    finally:
        dlg.close()


# ------------------------------------------------------------------ 좌표 수동 보정 (2026-12-22)
def _kla_lot(tmp_path, monkeypatch, steps=("2. PIDS3",)):
    """기준 KLA ↔ Camtek — 쌍이 3개뿐이라 자동 보정은 실패한다.  Camtek − KLA = (87, −91)."""
    from aoi_verification.app.coords.models import DefectCoord
    from aoi_verification.app.models import time_machine as TM
    lot = tmp_path / "3. LOT (S)"
    table = {}
    for wid in (WID, "S3RNW099XMC6"):
        for i in range(3):
            x, y = 100.0 + 2500 * i, 200.0 + 2300 * i
            for step, tag, dx, dy, src in [("1. RDL4", "k", 0, 0, "kla")] + [
                    (s, f"c{n}", 87, -91, "camtek_live") for n, s in enumerate(steps)]:
                d = lot / step / wid
                d.mkdir(parents=True, exist_ok=True)
                name = f"{tag}{wid}_{i}.jpg"
                (d / name).write_bytes(b"")
                table[name] = DefectCoord(2 + i, 1, x + dx, y + dy, src)
    monkeypatch.setattr(TM, "_resolve_batch", lambda paths, progress=None: {p: table.get(p.name) for p in paths})
    return lot


def _pick_all(monkeypatch, seen=None):
    """보정 창 대신 — 기준 사진마다 첫 후보를 눌러 고르고 [보정 적용]."""
    from PyQt6.QtWidgets import QDialog
    from aoi_verification.app.ui.widgets import time_machine_dialog as M

    def run(dlg, **_kw):
        for key in [e[0] for e in dlg._entries]:
            dlg._on_src_clicked(key)
            dlg._on_cand_clicked(dlg._cand_tiles[0].key)
        dlg._on_apply()
        if seen is not None:
            seen.append(dlg)
        return QDialog.DialogCode.Accepted
    monkeypatch.setattr(M.sheets, "run", run)


def test_banner_and_manual_calibration(styled_qapp, tmp_path, monkeypatch):
    lot = _kla_lot(tmp_path, monkeypatch)
    dlg = _open(styled_qapp, lot / "1. RDL4" / WID)
    try:
        other = _other(dlg)
        assert _wait(styled_qapp, lambda: len(dlg._sess_cache) == 2)
        assert dlg.cal_bar.isVisible()
        assert dlg.cal_label.text() == "좌표 보정 실패. 수동 보정 진행해주세요."
        assert dlg.cal_btn.text() == "좌표 수동 보정" and dlg.cal_bar.toolTip() == "2. PIDS3"
        dlg.toggle_unit(other.key)                          # 숨긴 Step 은 띠를 내지 않는다
        assert not dlg.cal_bar.isVisible()
        dlg.toggle_unit(other.key)
        dlg.toggle_take()
        before = dlg._result.steps[1].candidates[0].dist
        shown = []
        _pick_all(monkeypatch, shown)
        dlg.cal_btn.click()
        assert _wait(styled_qapp, lambda: bool(shown) and _ready(dlg) and other.key in dlg._session.tables)
        assert len(shown[0]._entries) == 6                  # 짝 웨이퍼 전부
        step = dlg._result.steps[1]
        assert before > 100 and step.candidates[0].dist < 1 and step.offset == pytest.approx((87.0, -91.0))
        assert not dlg.cal_bar.isVisible() and dlg.unsaved_basket() == 1
        # 다른 웨이퍼의 세션도 새 값으로 다시 채운다
        assert _wait(styled_qapp, lambda: all(
            other.key in s.tables and s.tables[other.key].base.offset_applied for s in dlg._sess_cache.values()))
        assert _wait(styled_qapp, lambda: not dlg._loading.isVisible(), 3000)     # 덮개는 흐려지며 사라진다
        dlg.open_path(_lot(tmp_path / "B"))                 # 새 LOT — 값은 버린다
        assert _wait(styled_qapp, lambda: _ready(dlg) and dlg._base.lot_dir.parent.name == "B")
        assert dlg._manual_offsets == {}
    finally:
        dlg.close()


def test_manual_calibration_asks_which_step_and_says_when_nothing_pairs(styled_qapp, tmp_path, monkeypatch):
    from PyQt6.QtWidgets import QMenu
    from aoi_verification.app.models import time_machine as TM
    lot = _kla_lot(tmp_path, monkeypatch, steps=("2. PIDS3", "3. RDL3"))
    dlg = _open(styled_qapp, lot / "1. RDL4" / WID)
    try:
        assert dlg.cal_bar.toolTip() == "2. PIDS3\n3. RDL3"
        names, said, picked = [], [], []

        def menu_exec(menu, *_a):
            names.extend(a.text() for a in menu.actions())
            return menu.actions()[1]
        monkeypatch.setattr(QMenu, "exec", menu_exec)
        monkeypatch.setattr(TM, "calibration_entries",
                            lambda base, unit, *a, **k: picked.append(unit.label) or ([], None, True))
        monkeypatch.setattr(dlg, "_say", lambda t, **k: said.append(t))
        dlg.cal_btn.click()
        assert _wait(styled_qapp, lambda: bool(said))
        assert names == ["2. PIDS3", "3. RDL3"] and picked == ["3. RDL3"]
        assert said == [i18n.KO.TM_CAL_NO_PAIRS] and _wait(styled_qapp, lambda: not dlg._loading.isVisible(), 3000)
        assert dlg.cal_bar.isVisible() and dlg._manual_offsets == {}
    finally:
        dlg.close()


def test_closing_the_app_asks_once_when_other_things_are_lost_too(styled_qapp, monkeypatch):
    from types import SimpleNamespace
    mw = pytest.importorskip("aoi_verification.app.ui.main_window")
    asked = []
    tm = SimpleNamespace(unsaved_basket=lambda: 2)
    page = object()
    win = SimpleNamespace(_close_without_asking=False, _stack=SimpleNamespace(currentWidget=lambda: page),
                          _select_page=None, _match_page=page, _match_review_page=None, _result_page=None,
                          _setup_page=SimpleNamespace(tool_dialog=lambda k: tm))
    monkeypatch.setattr(mw.sheets, "choose",
                        lambda _p, _t, text, opts, **k: asked.append((text, [o[0] for o in opts])) or "quit")
    assert mw.MainWindow._confirm_close(win) is True
    lost = i18n.KO.CLOSE_LOST_MATCH + " · " + i18n.KO.TM_CLOSE_LOST_BASKET_FMT.format(n=2)
    assert asked == [(i18n.KO.CLOSE_CONFIRM_FMT.format(lost=lost), ["quit", "keep"])]


# ------------------------------------------------------------------ 리뷰 지적 (2026-12-22)
@pytest.mark.parametrize("who", ["_fill", "_cal"])
def test_keys_do_nothing_while_output_or_calibration_reads(styled_qapp, tmp_path, monkeypatch, who):
    """덮개를 쓰는 읽기 중 ← → · Space · 기준 바꾸기 · 붙여 넣기는 아무것도 하지 않는다 — 덮개도 그대로."""
    from types import SimpleNamespace
    _answer(monkeypatch, "cancel")
    dlg = _open(styled_qapp, _two_wafer_lot(tmp_path) / "1. RDL4" / WID)
    try:
        dlg._loading.show_overlay("x")
        setattr(dlg, who, SimpleNamespace(requestInterruption=lambda: None, signals=None))
        before = (dlg._gen, dlg._base.key, dlg._wafer, dlg._idx, list(dlg._basket))
        for _ in range(3):
            dlg.next_defect()
        dlg.toggle_take()
        dlg._on_base_changed(1)
        dlg._on_paths([str(_other(dlg).step_dir)])
        dlg.film.setCurrentRow(3)                           # 아래 줄에 초점이 있을 때의 ← →
        assert (dlg._gen, dlg._base.key, dlg._wafer, dlg._idx, list(dlg._basket)) == before
        assert dlg.film.currentRow() == 0 and dlg._loading.isVisible()
        dlg._start_prepare()                                # 읽어 둔 웨이퍼를 다시 그려도 덮개는 남는다
        dlg._on_failed(dlg._gen, "NAS")
        assert dlg._loading.isVisible()
    finally:
        setattr(dlg, who, None)
        dlg.close()


def test_offset_applied_while_the_wafer_is_still_reading_restarts_it(styled_qapp, tmp_path, monkeypatch):
    import threading
    from aoi_verification.app.models import time_machine as TM
    lot = _two_wafer_lot(tmp_path)
    dlg = _open(styled_qapp, lot / "1. RDL4" / WID)
    gate, real, got = threading.Event(), TM.prepare, []

    def slow(*a, **k):                                      # 기준을 읽기 전에 멈춘다
        got.append(k.get("offsets"))
        gate.wait(10)
        return real(*a, **k)
    try:
        dlg._stop_bgprep()
        dlg._sess_cache.clear()
        monkeypatch.setattr(TM, "prepare", slow)
        dlg._reset_defects()
        dlg._start_prepare()
        base, other = dlg._base.key, _other(dlg).key
        dlg._apply_offset(base, other, (1.0, 2.0))
        assert _wait(styled_qapp, lambda: {other: (1.0, 2.0)} in got, 3000)
    finally:
        gate.set()
        dlg.close()


def test_closing_and_esc_stop_the_calibration_read(styled_qapp, tmp_path):
    from types import SimpleNamespace
    from PyQt6.QtCore import QEvent, Qt
    from PyQt6.QtGui import QKeyEvent
    dlg = _open(styled_qapp, _lot(tmp_path))
    stopped = []
    fake = SimpleNamespace(requestInterruption=lambda: stopped.append(1), signals=None)
    try:
        dlg._cal = fake
        # 덮개가 떠 있으면 앱 필터가 키를 먼저 삼킨다 — 창의 Esc 처리만 따로 본다
        dlg.keyPressEvent(QKeyEvent(QEvent.Type.KeyPress, Qt.Key.Key_Escape, Qt.KeyboardModifier.NoModifier))
        assert stopped == [1] and dlg._cal is None and dlg.isVisible()
        dlg._cal = fake
        dlg.done(0)
        assert stopped == [1, 1]
    finally:
        dlg.close()


def test_cancelling_the_add_scan_restarts_the_background_read(styled_qapp, tmp_path, monkeypatch):
    dlg = _open(styled_qapp, _two_wafer_lot(tmp_path) / "1. RDL4" / WID)
    try:
        assert _wait(styled_qapp, lambda: len(dlg._sess_cache) == 2)
        started = []
        monkeypatch.setattr(dlg, "_start_bgprep", lambda: started.append(1))
        dlg.add_folders([tmp_path])
        dlg._cancel()
        assert started == [1]
    finally:
        dlg.close()


@pytest.mark.parametrize("warn", ["no_table", "no_grid"])
def test_uncertain_number_is_marked_on_the_tile_and_in_excel(styled_qapp, tmp_path, monkeypatch, warn):
    from aoi_verification.app.coords.models import DefectCoord
    from aoi_verification.app.coords.single_info import number_warn_line
    from aoi_verification.app.models import time_machine as TM
    from aoi_verification.app.ui.widgets import time_machine_dialog as tm_dialog
    monkeypatch.setattr(TM, "_resolve_batch", lambda paths, progress=None: {
        p: DefectCoord(3, 5, 10.0, 10.0, "camtek_ini", number_warn=warn) for p in paths})
    dlg = _open(styled_qapp, _lot(tmp_path))
    try:
        base = dlg._result.steps[0]
        text = dlg.tile_status(base, base.candidates[0], "base")
        assert text.startswith("기준 ⚠")
        assert ("(3, 5)" in text) == (warn != "no_grid")       # 격자를 못 읽은 번호는 다른 화면처럼 보이지 않는다
        why = number_warn_line(warn)
        assert why and any(why in p.toolTip() for p in dlg.findChildren(tm_dialog._Pic))
        dlg.toggle_take()
        row = dlg.build_sheet().rows[0]
        assert row.warn == why and (row.col is None) == (warn == "no_grid")
    finally:
        dlg.close()


def test_tiles_fill_width_until_size_is_touched(styled_qapp, tmp_path):
    """크기를 손대지 않았으면 칸이 창 폭을 채우고(가로 스크롤 없음), 막대를 움직이면 그 값을 지킨다."""
    from aoi_verification.app.ui.widgets.time_machine_dialog import TILE_W, TimeMachineDialog
    dlg = TimeMachineDialog()
    dlg.resize(1700, 900)
    dlg.show()
    try:
        dlg.open_path(_lot(tmp_path, n_defects=2))
        assert _wait(styled_qapp, lambda: _ready(dlg) and dlg._result is not None)
        assert _wait(styled_qapp, lambda: dlg.tile_w() == dlg._fit_w(dlg._tile_count()))
        assert dlg.tile_w() > TILE_W and dlg.size_row.slider.value() == dlg.tile_w()
        assert dlg.cards_scroll.horizontalScrollBar().maximum() == 0
        dlg.size_row.slider.setValue(200)
        dlg.resize(1400, 900)
        assert _wait(styled_qapp, lambda: dlg.tile_w() == 200)
    finally:
        dlg.close()


def test_film_slide_finishes_within_220ms(styled_qapp, monkeypatch):
    """아래 사진 줄 넘김은 220ms 를 넘기지 않는다(기본 스크롤은 240ms 라 245ms 로 재였다)."""
    from types import SimpleNamespace

    from PyQt6.QtWidgets import QScrollBar
    from aoi_verification.app.ui import motion
    from aoi_verification.app.ui.widgets.time_machine_dialog import TimeMachineDialog
    bar, asked = QScrollBar(), []
    bar.setRange(0, 100)
    bar.setValue(50)
    monkeypatch.setattr(motion, "animate_scroll", lambda b, t, duration=motion.DUR_BASE: asked.append(motion.dur(duration)))
    me = SimpleNamespace(film=SimpleNamespace(horizontalScrollBar=lambda: bar), _film_moved=0.0)
    TimeMachineDialog._slide_film(me, 0)
    assert asked and asked[0] <= 220 - 16          # 첫 프레임 몫(16ms)을 남긴다


# ---------------------------------------------------------------- 없음과 못 봄(현택님 2026-12-31 — B안)
def _miss_lot(root):
    """기준 웨이퍼의 Step 넷 — 짝 있음 · 찍었는데 이 자리에 없음 · 좌표를 못 읽음 · 웨이퍼 폴더 없음."""
    lot = _lot(root)
    near = lot / "3. RDL5" / WID
    near.mkdir(parents=True)
    (near / f"R_X_LIVE_RDL5_NMT_{WID}_14_5_100.0_200.0_Bump.jpg").write_bytes(b"")       # 다른 die 뿐
    blind = lot / "4. RDL5 재리뷰" / WID
    blind.mkdir(parents=True)
    for i in range(2):
        (blind / f"사진{i}.jpg").write_bytes(b"")
    other = lot / "5. FS UBM" / "GX57526745"
    other.mkdir(parents=True)
    (other / "R_X_LIVE_FS_NMT_GX57526745_2_0_6112.7_31800.4_Bump.jpg").write_bytes(b"")
    return lot


def _step_rows(dlg) -> dict:
    from aoi_verification.app.ui.widgets.time_machine_dialog import _StepRow
    return {r.name: r for r in dlg._side.findChildren(_StepRow) if not r.isHidden()}


def test_steps_that_were_not_looked_at_say_why(styled_qapp, tmp_path):
    """못 본 Step 은 흰 점 대신 '폴더 없음' · '좌표 없음' · '멈춤' — 흰 점은 '찍었는데 이 자리에 없음' 에만 쓴다.
    엑셀에도 '짝 없음' 과 나눠 적는다(받은 사람이 '다음 Step 에서 생겼다' 로 읽지 않게)."""
    from aoi_verification.app.ui.widgets import time_machine_dialog as M
    K = i18n.KO
    dlg = _open(styled_qapp, _miss_lot(tmp_path))
    try:
        rows = _step_rows(dlg)
        assert {n: (r.state, r.chip) for n, r in rows.items()} == {
            "1. RDL4": (M.ST_BASE, K.TM_CHIP_BASE), "2. PIDS3": (M.ST_OK, ""), "3. RDL5": (M.ST_NONE, ""),
            "4. RDL5 재리뷰": (M.ST_MISS, "좌표 없음"), "5. FS UBM": (M.ST_MISS, "폴더 없음")}
        assert "좌표를 못 읽은 사진 2장" in rows["4. RDL5 재리뷰"].toolTip()
        assert "짝 없음" not in rows["5. FS UBM"].toolTip() + rows["4. RDL5 재리뷰"].toolTip()
        dlg.toggle_take()
        assert [c.status for c in dlg.build_sheet().rows[0].cells] == [
            K.TM_EXCEL_ST_BASE, K.TM_EXCEL_ST_MATCH, K.TM_EXCEL_ST_NONE, "좌표 없음", "폴더 없음"]
        pids3 = next(u for u in dlg._units if u.label == "2. PIDS3")
        dlg._session.tables.pop(pids3.key)                  # [취소] 로 멈춰 표가 오지 않은 Step
        dlg._halted.add(pids3.key)
        dlg._show(dlg._idx)
        styled_qapp.processEvents()                         # 새 줄은 다음 이벤트에 보인다
        row = _step_rows(dlg)["2. PIDS3"]
        assert (row.state, row.chip) == (M.ST_MISS, "멈춤")
        assert dlg.build_sheet().rows[0].cells[1].status == K.TM_EXCEL_ST_UNREAD
    finally:
        dlg.close()


def test_partly_unread_coordinates_stay_as_no_pair(styled_qapp, tmp_path):
    """사진 일부만 좌표를 못 읽은 Step 은 보긴 했다 — 흰 점 · '짝 없음' 그대로, 못 읽은 수는 툴팁에 있다."""
    from aoi_verification.app.ui.widgets import time_machine_dialog as M
    lot = _miss_lot(tmp_path)
    (lot / "3. RDL5" / WID / "사진.jpg").write_bytes(b"")
    dlg = _open(styled_qapp, lot)
    try:
        row = _step_rows(dlg)["3. RDL5"]
        assert (row.state, row.chip) == (M.ST_NONE, "")
        assert "좌표를 못 읽은 사진 1장" in row.toolTip()
    finally:
        dlg.close()


def test_base_photo_without_coordinates_is_not_written_as_no_pair():
    """기준 사진의 좌표를 못 읽으면 어느 Step 도 볼 수 없다 — 기준 칸까지 '좌표 없음'.  폴더가 없으면 그것이 먼저다."""
    from pathlib import Path
    from aoi_verification.app.models import time_machine as TM
    from aoi_verification.app.ui.widgets import time_machine_dialog as M

    def miss(*warnings, **kw):
        return M.miss_text(TM.StepResult(Path("x"), "x", 1, warnings=list(warnings), **kw))
    assert miss(TM.W_TARGET_NO_COORD) == miss(TM.W_KLA_INFO_EMPTY, is_target=True) == "좌표 없음"
    assert miss(TM.W_NO_WAFER, TM.W_TARGET_NO_COORD) == miss(TM.W_NO_WAFER, TM.W_EMPTY_INFO_HERE) == "폴더 없음"
    assert miss(TM.W_FRAME) == miss(TM.W_NO_WAFER, unread=True) == miss(TM.W_TARGET_NO_COORD, unread=True) == "못 읽음"
    assert miss() == miss(TM.W_AMBIGUOUS, TM.W_NO_OFFSET, TM.W_NOTCH, TM.W_PARTIAL_ID) == ""
    assert miss(n_photos=0, n_no_coord=0) == ""                                  # 웨이퍼는 있고 Defect 사진이 0장 — 없음이다


def _break_folder(monkeypatch, bad, exc=None):
    """서버가 끊긴 흉내 — ``bad`` 폴더(와 그 아래)의 목록 읽기가 늘 실패한다."""
    import errno
    import os
    from pathlib import Path
    real = os.scandir

    def fake(path="."):
        q = Path(os.fspath(path))
        if q == bad or bad in q.parents:
            raise exc or OSError(errno.EIO, "끊김", str(q))
        return real(path)
    monkeypatch.setattr(os, "scandir", fake)


@pytest.mark.parametrize("when", ["listing", "reading"])
@pytest.mark.parametrize("bad", ["step", "wafer"])
def test_unreadable_step_is_not_called_missing(styled_qapp, tmp_path, monkeypatch, bad, when):
    """서버가 끊겨 못 읽은 Step 은 '폴더 없음' 도 '짝 없음' 도 아닌 '못 읽음' — 화면과 엑셀 둘 다(현택님 2026-12-31 B안).

    ``listing`` = LOT 를 살필 때부터 끊김, ``reading`` = 살핀 뒤 사진 · 좌표를 읽을 때 끊김."""
    from aoi_verification.app.models import time_machine as TM
    from aoi_verification.app.ui.widgets import time_machine_dialog as M
    lot = _miss_lot(tmp_path)
    folder = lot / "2. PIDS3"
    if bad == "wafer":                                       # 다른 웨이퍼는 읽혔다 — 그래서 '이 웨이퍼 폴더 없음' 으로 보였다
        (folder / "GX57526745").mkdir()
        (folder / "GX57526745" / "R_X_LIVE_PIDS3_NMT_GX57526745_2_0_6112.7_31800.4_Bump.jpg").write_bytes(b"")
        folder = folder / WID
    if when == "listing":
        _break_folder(monkeypatch, folder)
    else:
        real = TM.prepare

        def prepare(*a, **k):
            _break_folder(monkeypatch, folder)
            return real(*a, **k)
        monkeypatch.setattr(TM, "prepare", prepare)
    dlg = _open(styled_qapp, lot)
    try:
        row = _step_rows(dlg)["2. PIDS3"]                    # 통째로 못 읽은 Step 도 목록에서 말없이 사라지지 않는다
        assert (row.state, row.chip) == (M.ST_MISS, "못 읽음")
        assert not any(w in row.toolTip() for w in ("짝 없음", "폴더 없음"))
        assert _step_rows(dlg)["5. FS UBM"].chip == "폴더 없음"                # 다 읽고 없는 것은 그대로
        dlg.toggle_take()
        assert [c.status for c in dlg.build_sheet().rows[0].cells][1] == "못 읽음"
        dlg.route([lot / "2. PIDS3"])                        # 웨이퍼를 하나도 못 읽은 Step 폴더를 끌어 놓아도 죽지 않는다
    finally:
        dlg.close()


@pytest.mark.parametrize("when", ["listing", "reading"])
@pytest.mark.parametrize("bad", ["lot", "step", "wafer"])
def test_picking_the_same_lot_reads_the_unread_step_again(styled_qapp, tmp_path, monkeypatch, bad, when):
    """'못 읽음' 이 된 Step 은 같은 LOT 를 다시 고르면 다시 읽는다 — 예전엔 '이미 연 LOT 입니다' 만 말했다.
    보던 Defect 와 담은 Defect 는 그대로다."""
    import os
    from aoi_verification.app.models import time_machine as TM
    from aoi_verification.app.ui.widgets import time_machine_dialog as M
    lot = _miss_lot(tmp_path)
    folder = {"lot": lot, "step": lot / "2. PIDS3", "wafer": lot / "2. PIDS3" / WID}[bad]
    real, real_prepare = os.scandir, TM.prepare
    if bad == "lot":                                         # LOT 목록 한 번만 — 그 아래는 읽힌다
        if when == "reading":
            pytest.skip("LOT 목록은 살필 때만 읽는다")
        monkeypatch.setattr(TM, "steps_under", lambda d, _r=TM.steps_under: [
            s for s in _r(d) if s.name != "2. PIDS3" or TM._note_lost(d, OSError("끊김"))])
    elif when == "listing":
        _break_folder(monkeypatch, folder)
    else:
        def prepare(*a, **k):
            _break_folder(monkeypatch, folder)
            return real_prepare(*a, **k)
        monkeypatch.setattr(TM, "prepare", prepare)
    dlg = _open(styled_qapp, lot)
    try:
        assert "못 읽음" in [r.chip for r in _step_rows(dlg).values()]
        dlg.toggle_take()
        seen, basket = dlg._result.target, list(dlg._basket)
        monkeypatch.undo()
        assert os.scandir is real
        dlg.route([lot])
        assert _wait(styled_qapp, lambda: _ready(dlg) and "못 읽음" not in [r.chip for r in _step_rows(dlg).values()])
        assert _step_rows(dlg)["2. PIDS3"].state != M.ST_MISS
        assert dlg._result.target == seen and dlg._basket == basket
        assert _step_rows(dlg)["5. FS UBM"].chip == "폴더 없음"
        said = []
        monkeypatch.setattr(dlg, "_say", lambda t, **_k: said.append(t))
        dlg.route([lot])                                     # 다 읽었으면 예전처럼
        assert said == ["이미 연 LOT 입니다"]
    finally:
        dlg.close()


def test_rereading_one_lot_keeps_the_unread_step_of_another(styled_qapp, tmp_path):
    """다른 LOT 를 더했는데 '못 읽음' — 원래 LOT 를 다시 골라도 목록에서 말없이 빠지지 않는다(따로 검토에서 찾음)."""
    from pathlib import Path
    from aoi_verification.app.models import time_machine as TM
    lot = _miss_lot(tmp_path)
    dlg = _open(styled_qapp, lot)
    try:
        other = Path(tmp_path / "다른 LOT")
        mine = TM.Unit(lot / "9. 없던 Step", (), label="9", lot_dir=Path(lot), unread=True)
        theirs = TM.Unit(other / "1. RDL1", (), label="1", lot_dir=other, unread=True)
        dlg._units += [mine, theirs]
        assert dlg._reread(Path(lot))
        assert _wait(styled_qapp, lambda: mine not in dlg._units)
        assert theirs in dlg._units
    finally:
        dlg.close()
