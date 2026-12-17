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


def test_page_searches_and_renders_columns(styled_qapp, tmp_path):
    from PyQt6.QtCore import QEventLoop, QTimer
    page = _page(styled_qapp, True)
    try:
        lot = tmp_path / "3. LOT (S)"
        names = {"1. RDL4": f"R_X_LIVE_RDL4_NMT_{WID}_2_0_6112.7_31800.4_Bump.jpg",
                 "2. PIDS3": f"R_X_LIVE_PIDS3_NMT_{WID}_2_0_6120.0_31805.0_Bump.jpg"}
        for step, n in names.items():
            d = lot / step / WID
            d.mkdir(parents=True)
            (d / n).write_bytes(b"")
        page.show_page("time_machine")
        dlg = page.tool_dialog("time_machine")
        dlg.set_target(lot / "1. RDL4" / WID / names["1. RDL4"])
        loop = QEventLoop()
        timer = QTimer()
        timer.setInterval(50)
        timer.timeout.connect(lambda: loop.quit() if dlg._result is not None else None)
        timer.start()
        QTimer.singleShot(15000, loop.quit)
        loop.exec()
        timer.stop()
        assert dlg._result is not None and len(dlg._result.steps) == 2
        assert dlg._result.steps[1].candidates
    finally:
        page.close()
        _prefs.patch(dev_mode=False)
