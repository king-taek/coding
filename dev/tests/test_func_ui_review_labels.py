"""기능 UI 검토 B2 · B3 · B7 · B8 — 이름이 동작을 말하고, 고른 저장 이름을 잊지 않는다."""
from __future__ import annotations

import os
from pathlib import Path
from types import SimpleNamespace

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
pytest.importorskip("PyQt6.QtWidgets")

from aoi_verification.app import i18n                          # noqa: E402
from aoi_verification.app.models.result import FinalResult     # noqa: E402


def _result(mode: str) -> FinalResult:
    return FinalResult(mode=mode, ref_machine="R", val_machine="V",
                       matches=[], unmatched_refs=[])


# --- B2 ---------------------------------------------------------------------
def test_cross_result_names_second_review(styled_qapp):
    from aoi_verification.app.ui.pages.result_page import ResultPage
    page = ResultPage()
    try:
        page.show_result(_result("cross"))
        assert page.review_btn.text() == "← 2차 검토로"
        assert "1차 검토는 다시 열 수 없습니다" in page.review_btn.toolTip()
        page.show_result(_result("single"))
        assert page.review_btn.text() == i18n.KO.BTN_BACK_TO_REVIEW
        assert page.review_btn.toolTip() == ""
    finally:
        page.deleteLater()


def test_first_cross_review_done_says_it_moves_on(styled_qapp):
    from aoi_verification.app.ui.pages.match_review_page import MatchReviewPage
    page = MatchReviewPage()
    try:
        page.set_reverse(False, cross=True)
        assert page.btn_done.text() == "1차 검토 완료 → 2차로"
        page.set_reverse(True, cross=True)
        assert page.btn_done.text() == i18n.KO.BTN_FINISH_REVIEW
        page.set_reverse(False, cross=False)
        assert page.btn_done.text() == i18n.KO.BTN_FINISH_REVIEW
    finally:
        page.deleteLater()


# --- B3 ---------------------------------------------------------------------
def test_review_round_trip_keeps_chosen_save_name(styled_qapp, tmp_path):
    """결과 → 검토 → 결과로 다녀와도 이름 창은 마지막으로 고른 이름으로 열린다."""
    from aoi_verification.app.ui import main_window as MW
    from aoi_verification.app.ui.pages.result_page import ResultPage

    page = ResultPage()
    first = tmp_path / "추천이름.xlsx"
    chosen = tmp_path / "내가고친이름.xlsx"
    try:
        page.show_result(_result("single"), target_path=first)
        # 저장했다 — 이름 창에서 고친 이름으로.
        page._exported, page._save_path, page._target_path = True, chosen, chosen

        win = MW.MainWindow.__new__(MW.MainWindow)
        win._result_page = page
        win._kept_export = page.export_state()          # `_reenter_review` 가 떠 둔 것
        # 검토를 다녀와 새 결과가 다시 그려진다(main_window 는 처음 이름을 넘긴다).
        page.show_result(_result("single"), target_path=first)
        kept, win._kept_export = win._kept_export, None
        if kept is not None and kept[2] is not None:
            page.restore_export_state((False, None, kept[2]))

        assert page._target_path == chosen
        assert not page._exported, "결과가 바뀌었을 수 있어 '저장했음' 은 잇지 않는다"
        assert chosen.name in page.save_target_label.text()
    finally:
        page.deleteLater()


def test_show_final_result_restores_kept_name(styled_qapp, monkeypatch, tmp_path):
    """`_show_final_result` 끝이 떠 둔 이름을 한 번만 되살린다."""
    from aoi_verification.app.ui import main_window as MW
    calls = []
    page = SimpleNamespace(
        show_result=lambda *a, **k: None,
        set_equipments=lambda *a, **k: None,
        restore_export_state=calls.append,
    )
    win = MW.MainWindow.__new__(MW.MainWindow)
    win._input = None
    win._scan = SimpleNamespace(common_slot_names=[], slots={})
    win._ctx_a = None
    win._result_page = page
    win._template_used = None
    win._working_xlsx = tmp_path / "a.xlsx"
    ctx = SimpleNamespace(fast_results={}, coord_classical_refs=(), score_cache=None,
                          coord_mode=False, tolerance=500.0, review_scores=None)
    win._review_ctx = lambda: ctx
    win._show_page = lambda _p: None
    win._write_run_log = lambda: None
    chosen = tmp_path / "b.xlsx"
    win._kept_export = (True, chosen, chosen)
    win._show_final_result(_result("single"))
    assert calls == [(False, None, chosen)]
    assert win._kept_export is None
    win._show_final_result(_result("single"))
    assert len(calls) == 1


# --- B7 ---------------------------------------------------------------------
def test_notch_ref_change_asks_to_redetect(styled_qapp):
    from aoi_verification.app.ui.widgets.notch_dialog import NotchDialog
    from aoi_verification.app.workers.notch_auto import AutoNotch
    dlg = NotchDialog("R", "V", "down", "down", auto_args=([], Path("/r"), Path("/v"), 50.0),
                      auto_result=AutoNotch(direction="right", support=12,
                                            runner_up=3, total=40))
    try:
        assert "12장" in dlg.status.text()
        dlg.ref_group.selection_changed.emit("left")
        assert dlg.status.text() == i18n.KO.NOTCH_REF_CHANGED
        assert dlg.auto_btn.property("role") == "primary"
        assert dlg.val_group.current_key() == "right", "검증 값은 그대로 둔다"
    finally:
        dlg.deleteLater()


# --- B8 ---------------------------------------------------------------------
def test_report_options_button_says_next_step(styled_qapp):
    from aoi_verification.app.ui.widgets.report_options_dialog import (
        ReportOptions, ReportOptionsDialog)
    dlg = ReportOptionsDialog(ReportOptions())
    try:
        assert dlg.save_btn.text() == "다음 · 저장 위치 고르기"
    finally:
        dlg.deleteLater()
