"""Defect 타임머신 화면 — 개발자 모드일 때만 메뉴가 보이고, 화면이 헤드리스로 서고 한 번 찾아 그린다."""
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


def test_rail_item_follows_dev_mode(styled_qapp):
    page = _page(styled_qapp, False)
    try:
        assert not page.time_machine_btn.isVisible()
        ys = {k: b.mapTo(page, QPoint(0, 0)).y() for k, b in page._nav_buttons.items() if b.isVisible()}
        page.set_dev_mode(True)
        for _ in range(4):
            styled_qapp.processEvents()
        assert page.time_machine_btn.isVisible()
        assert page.time_machine_btn.text() == i18n.KO.TM_BUTTON
        # 켜면 그 줄 아래만 밀리고 위쪽 줄은 그대로 · 끄면 원래 자리로(빈칸이 남지 않는다)
        zy = page.zone_origin_btn.mapTo(page, QPoint(0, 0)).y()
        assert zy == ys["zone_origin"]
        page.set_dev_mode(False)
        for _ in range(4):
            styled_qapp.processEvents()
        assert not page.time_machine_btn.isVisible()
        assert {k: b.mapTo(page, QPoint(0, 0)).y() for k, b in page._nav_buttons.items() if b.isVisible()} == ys
    finally:
        page.close()
        _prefs.patch(dev_mode=False)


def test_turning_dev_mode_off_leaves_the_page(styled_qapp):
    page = _page(styled_qapp, True)
    try:
        page.show_page("time_machine")
        assert page.current_page() == "time_machine"
        assert page.tool_dialog("time_machine") is not None
        page.set_dev_mode(False)
        assert page.current_page() == "match"
    finally:
        page.close()
        _prefs.patch(dev_mode=False)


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


def test_device_folder_shows_lot_tiles(styled_qapp, tmp_path):
    from aoi_verification.app.ui.widgets.time_machine_dialog import TimeMachineDialog
    dev = tmp_path / "113. DEV"
    for name in ("1. AAA (S)", "2. BBB (S)"):
        d = dev / name / "1. RDL4" / WID
        d.mkdir(parents=True)
        (d / f"R_X_LIVE_RDL4_NMT_{WID}_2_0_6112.7_31800.4_Bump.jpg").write_bytes(b"")
    dlg = TimeMachineDialog()
    dlg.resize(1200, 800)
    dlg.show()
    try:
        dlg.open_path(dev)
        assert _wait(styled_qapp, lambda: dlg.stack.currentWidget() is dlg._lots_scroll)
        from PyQt6.QtWidgets import QPushButton
        tiles = [b for b in dlg._lots_scroll.widget().findChildren(QPushButton)]
        assert len(tiles) == 2
        tiles[1].click()
        assert _wait(styled_qapp, lambda: _ready(dlg))
        assert dlg._opened.lot.name == "2. BBB (S)"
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
        assert len(opened) == 1                             # 다 읽은 뒤 연다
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
        assert _star(dlg).width() == 24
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


def test_top_button_reads_output(styled_qapp):
    from aoi_verification.app.ui.widgets.time_machine_dialog import TimeMachineDialog
    dlg = TimeMachineDialog()
    try:
        assert dlg.excel_btn.text() == "출력"
    finally:
        dlg.close()
