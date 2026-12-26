"""교차검증 2차에서 설정으로 갈 때는 늘 묻고, 1차 결과도 사라진다고 먼저 말한다(기능 UI 검토 B1).

예전에는 2차 선별에서 아직 한 장도 안 골랐으면 묻지 않고 설정으로 갔다 — 이미 끝낸
1차 매칭·검토가 말없이 사라졌다.  고른 게 있으면 물었지만 문구에 1차 얘기가 없었다.
"""
from __future__ import annotations

import os
from types import SimpleNamespace

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
pytest.importorskip("PyQt6.QtWidgets")

from PyQt6.QtWidgets import QMessageBox                       # noqa: E402

from aoi_verification.app import i18n                         # noqa: E402
from aoi_verification.app.ui import main_window as MW         # noqa: E402

_SB = QMessageBox.StandardButton


def _bare(stage: str, rail_cur: int):
    win = MW.MainWindow.__new__(MW.MainWindow)
    win._reset_cross_state()
    win._cross_stage = stage
    win._stack = SimpleNamespace(currentWidget=lambda: None)
    win._rail_index = lambda _w: rail_cur
    win._rail_routes = lambda _cur: {0, 1, 2, 3}
    calls = []
    win._new_session = lambda: calls.append("new")
    win._select_page = SimpleNamespace(
        request_back_to_setup=lambda: calls.append("select-own"))
    win._match_page = SimpleNamespace(
        request_back_to_setup=lambda: calls.append("match-own"))
    return win, calls


@pytest.mark.parametrize("rail_cur", [4, 6])      # 2차 선별 · 2차 검토
def test_cross_b_always_asks_and_names_first_results(styled_qapp, monkeypatch,
                                                      rail_cur):
    asked = []
    monkeypatch.setattr(MW.sheets, "ask",
                        lambda _p, _t, body, *a, **k: asked.append(body) or _SB.No)
    win, calls = _bare("B", rail_cur)
    win._on_rail_step_clicked(0)
    assert len(asked) == 1
    assert asked[0].splitlines()[0] == "1차(기준 → 검증) 매칭·검토 결과도 함께 사라집니다."
    assert calls == [], "[취소] 면 아무것도 버리지 않는다"

    monkeypatch.setattr(MW.sheets, "ask", lambda *a, **k: _SB.Yes)
    win._on_rail_step_clicked(0)
    assert calls == ["new"]


def test_cross_b_matching_uses_match_page_confirm(styled_qapp):
    """매칭 중(2차)은 매칭 화면의 [중지] 확인을 그대로 탄다 — 워커를 멈추는 길이다."""
    win, calls = _bare("B", 5)
    win._on_rail_step_clicked(0)
    assert calls == ["match-own"]


def test_one_way_select_keeps_its_own_confirm(styled_qapp):
    win, calls = _bare("", 1)
    win._on_rail_step_clicked(0)
    assert calls == ["select-own"]


def _match_page():
    from aoi_verification.app.ui.pages.match_page import MatchPage
    page = MatchPage()
    page.resize(1000, 700)
    return page


def test_match_stop_in_cross_b_asks_even_before_any_work(styled_qapp, monkeypatch):
    import aoi_verification.app.ui.pages.match_page as MP
    asked = []
    monkeypatch.setattr(MP.sheets, "ask",
                        lambda _p, _t, body, *a, **k: asked.append(body) or _SB.No)
    page = _match_page()
    try:
        page.set_reverse(True, cross=True)
        page._precompute_done = 0
        page._precompute_total = 0
        assert page._confirm_cancel() is False
        assert asked and asked[0].startswith(i18n.KO.CROSS_FIRST_LOSS_LINE)
    finally:
        page.deleteLater()


def test_match_stop_one_way_without_work_does_not_ask(styled_qapp, monkeypatch):
    import aoi_verification.app.ui.pages.match_page as MP
    asked = []
    monkeypatch.setattr(MP.sheets, "ask", lambda *a, **k: asked.append(a) or _SB.No)
    page = _match_page()
    try:
        page.set_reverse(False, cross=False)
        page._precompute_done = 0
        page._precompute_total = 0
        assert page._confirm_cancel() is True
        assert asked == []
    finally:
        page.deleteLater()


def test_new_run_forgets_previous_selection(styled_qapp, monkeypatch, tmp_path):
    """[중지] 뒤 새 검증(선별을 건너뛰는 '모두 자동' 등)에서 단계 줄 '후보 선별' 이 지난 검증의 선별로 가지 않는다."""
    from aoi_verification.app.ui import main_window as mw
    from aoi_verification.app.ui.pages.setup_page import SetupInput

    monkeypatch.setattr(mw.MainWindow, "_start_backend_import_async", lambda self: None)
    win = mw.MainWindow()
    try:
        win._build_remaining_pages()
        win._stage1_a_snapshot = {"targets": {"S1": [object()]}, "excluded": {}, "history": []}
        win._on_match_cancelled()

        class _Stop(Exception):
            pass

        def _stop():
            raise _Stop

        monkeypatch.setattr(win, "_show_scan_overlay", _stop)
        with pytest.raises(_Stop):
            win._on_start(SetupInput(mode="single", ref_root=tmp_path, val_root=tmp_path,
                                     ref_machine="1", val_machine="2", threshold=0.7))
        assert win._stage1_a_snapshot is None and not win._can_back_to_select()
    finally:
        win.close()


@pytest.mark.parametrize("ask", ["_back_to_select", "_ask_back_to_setup"])
def test_go_back_question_does_not_use_go_back_as_no(styled_qapp, monkeypatch, ask):
    """'… 돌아갈까요?' 의 아니오가 [돌아가기] 면 '예' 로 읽힌다 — [취소] 여야 한다."""
    seen = []

    def fake_ask(_parent, title, *_a, labels, **_k):
        seen.append((title, labels[_SB.No]))
        return _SB.No

    monkeypatch.setattr(MW.sheets, "ask", fake_ask)
    win = MW.MainWindow.__new__(MW.MainWindow)
    win._can_back_to_select = lambda: True
    getattr(win, ask)(*(["본문"] if ask == "_ask_back_to_setup" else []))
    assert seen[0][0].endswith("돌아갈까요?") and seen[0][1] == i18n.KO.BTN_CANCEL
