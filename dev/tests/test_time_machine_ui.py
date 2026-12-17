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


def _lot(root, n_defects=1):
    lot = root / "3. LOT (S)"
    for step, name in (("1. RDL4", "RDL4"), ("2. PIDS3", "PIDS3")):
        d = lot / step / WID
        d.mkdir(parents=True)
        for k in range(n_defects):
            (d / f"R_X_LIVE_{name}_NMT_{WID}_{2 + 3 * k}_0_{6112.7 + k:.1f}_31800.4_Bump.jpg").write_bytes(b"")
    return lot


def test_page_searches_and_renders_columns(styled_qapp, tmp_path):
    page = _page(styled_qapp, True)
    try:
        lot = _lot(tmp_path)
        page.show_page("time_machine")
        dlg = page.tool_dialog("time_machine")
        first = sorted((lot / "1. RDL4" / WID).iterdir())[0]
        dlg.open_path(first)
        assert _wait(styled_qapp, lambda: dlg._result is not None)
        assert len(dlg._result.steps) == 2
        assert dlg._result.steps[1].candidates
        from aoi_verification.app.ui.widgets.time_machine_dialog import _Card
        assert len(dlg.cards_scroll.widget().findChildren(_Card)) == 2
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
        assert _wait(styled_qapp, lambda: dlg._session is not None)
        assert len(dlg.photos()) == 3
        assert dlg.pos_label.text() == i18n.KO.TM_POS_FMT.format(k=1, n=3)
        dlg.next_defect()
        assert dlg._idx == 1
        dlg.toggle_take()
        assert dlg.take_btn.text() == i18n.KO.TM_ADDED
        dlg.prev_defect()
        assert dlg._idx == 0 and dlg.take_btn.text() == i18n.KO.TM_ADD
        sheet = dlg.build_sheet()
        assert sheet is not None and len(sheet.rows) == 1
        assert [h[1] for h in sheet.heads] == [True, False]
        assert sheet.rows[0].cells[0].status == i18n.KO.TM_EXCEL_ST_BASE
        # 비교 칩으로 숨긴 칸은 카드에도 엑셀에도 없다
        other = [u for u in dlg._units if u.key != dlg._base.key][0]
        dlg.toggle_unit(other.key)
        assert len(dlg.visible_steps()) == 1
        assert len(dlg.build_sheet().heads) == 1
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
        assert _wait(styled_qapp, lambda: dlg._result is not None)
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


def test_sheet_title_follows_the_base_lot(styled_qapp, tmp_path):
    """다른 LOT 을 더해 기준을 그 LOT 의 Step 으로 바꾸면 엑셀 제목 · 머리줄도 그 LOT 이름."""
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
        assert _wait(styled_qapp, lambda: dlg._session is not None)
        dlg.toggle_take()
        assert a.name in dlg.build_sheet().title
        dlg.add_folder(b)
        assert _wait(styled_qapp, lambda: any(u.lot_dir == b for u in dlg._units))
        i = next(k for k, u in enumerate(dlg._base_units()) if u.lot_dir == b)
        dlg._on_base_changed(i)
        assert _wait(styled_qapp, lambda: dlg._session is not None and dlg._session.base_unit.lot_dir == b)
        dlg.toggle_take()
        assert b.name in dlg.build_sheet().title and a.name not in dlg.build_sheet().title
        assert dlg.loaded_label.text().startswith(b.name)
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
        assert _wait(styled_qapp, lambda: dlg._session is not None)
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
        assert _wait(styled_qapp, lambda: dlg._session is not None)
        dlg._start_prepare()
        dlg._cancel()                                   # 결과가 오기 전에 멈춘다
        styled_qapp.processEvents()
        assert dlg.body.currentIndex() == 1 and not dlg.film.isVisible()
        dlg.retry_btn.click()
        assert _wait(styled_qapp, lambda: dlg._session is not None)
        assert dlg.body.currentIndex() == 0
    finally:
        dlg.close()
