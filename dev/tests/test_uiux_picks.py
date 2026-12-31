"""UI/UX 전수조사에서 고른 항목(2026-12-12) 중 새로 생긴 공용 조각의 회귀 가드.

각 테스트 이름 끝의 기호(F3 · S6 · …)는 점검 보고서의 항목 번호다."""
from __future__ import annotations

from types import SimpleNamespace

import pytest

pytest.importorskip("PyQt6.QtWidgets")


# ── S6 — 비교 창 · 크게 보기 창이 같은 확대 계산을 쓴다 ─────────────────────────
@pytest.mark.parametrize("scale", [0.25, 1.0, 3.5])
def test_offset_keeping_and_photo_point_are_inverse_S6(scale):
    from aoi_verification.app.ui.widgets.side_by_side_viewer import offset_keeping, photo_point
    view, pix, anchor, uv = (800, 600), (1920, 1080), (310.0, 222.0), (700.0, 431.0)
    off = offset_keeping(anchor, uv, scale, view, pix)
    back = photo_point(anchor, scale, off, view, pix)
    assert back == pytest.approx(uv)


def test_zoom_window_uses_the_shared_zoom_math_S6():
    import inspect
    from aoi_verification.app.ui.widgets import zoom_window
    src = inspect.getsource(zoom_window)
    assert "offset_keeping" in src and "photo_point" in src
    assert 'QShortcut("F"' in src or "QShortcut(QKeySequence(\"F\")" in src


# ── S10 — '사진 크기' 줄 한 벌 ─────────────────────────────────────────────────
def test_size_row_updates_its_label_and_takes_focus_only_on_click_S10(styled_qapp):
    from PyQt6.QtCore import Qt
    from aoi_verification.app.ui.widgets.no_wheel_slider import SizeRow
    row = SizeRow(100, 400, 200)
    got = []
    row.valueChanged.connect(got.append)
    try:
        assert row.value_label.text() == "200 px"
        assert row.slider.focusPolicy() == Qt.FocusPolicy.ClickFocus
        assert (row.slider.singleStep(), row.slider.pageStep()) == (20, 80)
        row.slider.setValue(260)
        assert row.value_label.text() == "260 px" and got == [260]
    finally:
        row.deleteLater()


# ── S19 — 작은 켜고 끄기 단추 한 모양 ───────────────────────────────────────────
def test_chip_button_is_a_checkable_chip_without_focus_S19(styled_qapp):
    from PyQt6.QtCore import Qt
    from aoi_verification.app.ui.widgets.neon_button import chip_button
    b = chip_button("박스", checked=True)
    try:
        assert b.property("role") == "chip"
        assert b.isCheckable() and b.isChecked()
        assert b.focusPolicy() == Qt.FocusPolicy.NoFocus
        assert not b.autoDefault()
    finally:
        b.deleteLater()


# ── L14 — 일꾼 네 벌을 한 벌로 ──────────────────────────────────────────────────
def test_bg_call_reports_result_and_failure_L14(styled_qapp):
    from aoi_verification.app.ui.detached import BgCall
    got = []
    ok = BgCall(lambda: 7, gen=3)
    ok.done.connect(lambda *a: got.append(a))
    ok.run()                                     # 스레드 없이 본문만 — 신호 내용을 본다

    def boom():
        raise ValueError("깨짐")
    bad = BgCall(boom, gen=4, failed="기본값")
    bad.done.connect(lambda *a: got.append(a))
    bad.run()
    assert got == [(3, 7, ""), (4, "기본값", "깨짐")]


# ── S7 — 다섯 도구가 같은 Ctrl+O ───────────────────────────────────────────────
def test_bind_open_key_adds_the_key_to_the_tooltip_S7(styled_qapp):
    from PyQt6.QtGui import QKeySequence
    from PyQt6.QtWidgets import QPushButton, QWidget
    from aoi_verification.app import i18n
    from aoi_verification.app.ui.widgets.tool_open_save import bind_open_key
    host = QWidget()
    btn = QPushButton("열기", host)
    btn.setToolTip("폴더 고르기")
    try:
        sc = bind_open_key(host, lambda: None, btn)
        assert sc.key() == QKeySequence(QKeySequence.StandardKey.Open)
        assert btn.toolTip() == f"폴더 고르기\n{i18n.KO.OPEN_SHORTCUT_TIP}"
    finally:
        host.deleteLater()


# ── P1 — 덮개 위 시트의 키 ─────────────────────────────────────────────────────
def test_in_top_sheet_is_false_without_a_sheet_P1(styled_qapp):
    from PyQt6.QtWidgets import QWidget
    from aoi_verification.app.ui.widgets import sheet_host
    w = QWidget()
    try:
        assert sheet_host.in_top_sheet(None) is False
        assert sheet_host.in_top_sheet(w) is False
    finally:
        w.deleteLater()


# ── F15 — 예외 칩만 누를 수 있다 ───────────────────────────────────────────────
def test_tally_chip_emits_only_when_jumpable_F15(styled_qapp):
    from PyQt6.QtCore import QPointF, Qt
    from PyQt6.QtGui import QMouseEvent
    from aoi_verification.app.ui.pages.match_review_page import _TallyChip
    chip = _TallyChip()
    hits = []
    chip.clicked.connect(lambda: hits.append(1))

    def press():
        chip.mousePressEvent(QMouseEvent(
            QMouseEvent.Type.MouseButtonPress, QPointF(2, 2), QPointF(2, 2),
            Qt.MouseButton.LeftButton, Qt.MouseButton.LeftButton,
            Qt.KeyboardModifier.NoModifier))
    try:
        press()
        assert hits == []
        chip.set_jumpable(True)
        press()
        assert hits == [1]
        assert chip.cursor().shape() == Qt.CursorShape.PointingHandCursor
    finally:
        chip.deleteLater()


# ── F3 — 진행 중이면 창을 닫기 전에 묻는다 ─────────────────────────────────────
def _close_stub(mw, *, decided: int):
    page = SimpleNamespace(_already_decided_count=lambda: decided)
    return SimpleNamespace(
        _close_without_asking=False,
        _stack=SimpleNamespace(currentWidget=lambda: page),
        _select_page=page, _match_page=None, _match_review_page=None, _result_page=None)


@pytest.mark.parametrize("answer,closes", [("keep", False), ("quit", True)])
def test_close_asks_while_work_is_in_progress_F3(monkeypatch, answer, closes):
    mw = pytest.importorskip("aoi_verification.app.ui.main_window")
    asked = []
    monkeypatch.setattr(mw.sheets, "choose",
                        lambda *a, **k: asked.append(k.get("default")) or answer)
    assert mw.MainWindow._confirm_close(_close_stub(mw, decided=3)) is closes
    assert asked == ["keep"], "기본값은 '닫지 않기' 여야 한다"


def test_close_does_not_ask_when_nothing_would_be_lost_F3(monkeypatch):
    mw = pytest.importorskip("aoi_verification.app.ui.main_window")
    monkeypatch.setattr(mw.sheets, "choose", lambda *a, **k: pytest.fail("묻지 않아야 한다"))
    assert mw.MainWindow._confirm_close(_close_stub(mw, decided=0)) is True
    stub = _close_stub(mw, decided=3)
    stub._close_without_asking = True           # 업데이트 재시작 등 앱이 스스로 닫을 때
    assert mw.MainWindow._confirm_close(stub) is True


@pytest.mark.parametrize("decided,lost", [(0, "1차 검토 결과"), (3, "1차 검토 결과 · 선별 결정 3장")])
def test_close_asks_during_cross_second_select(monkeypatch, decided, lost):
    """교차검증 2차 선별 — 한 장도 안 골라도 1차 결과가 사라지므로 묻는다."""
    mw = pytest.importorskip("aoi_verification.app.ui.main_window")
    asked = []
    monkeypatch.setattr(mw.sheets, "choose", lambda *a, **k: asked.append(a[2]) or "keep")
    stub = _close_stub(mw, decided=decided)
    stub._cross_stage = "B"
    assert mw.MainWindow._confirm_close(stub) is False
    assert asked == [mw.i18n.KO.CLOSE_CONFIRM_FMT.format(lost=lost)]


@pytest.mark.parametrize("where, phase, auto, extract, back", [
    ("select", "A_SELECT", False, False, "(다음에 켜면 폴더·호기와 고른 사진 2장만 돌아옵니다)"),
    ("match", "A_MATCH", False, False, "(다음에 켜면 폴더·호기와 고른 사진 3장만 돌아옵니다)"),
    ("match", "A_MATCH", True, False, "(다음에 켜면 폴더·호기만 돌아옵니다)"),        # 고르지 않았으니 돌아올 것도 없다
    ("result", "", False, False, "(다음에 켜면 고른 사진 3장만 돌아옵니다)"),          # 결과까지 간 실행은 이어하기 기록이 지워진다
    ("select", "A_SELECT", False, True, ""),                                          # 추출은 아무것도 남기지 않는다
])
def test_close_says_what_really_comes_back(monkeypatch, where, phase, auto, extract, back):
    """흠 10(2026-12-31) — '폴더·설정만 돌아옵니다' 라고 했지만 고른 사진도 [그대로 쓰기] 로 돌아온다."""
    mw = pytest.importorskip("aoi_verification.app.ui.main_window")
    from aoi_verification.app.utils.prefs import AutomationLevel
    asked = []
    monkeypatch.setattr(mw.sheets, "choose", lambda *a, **k: asked.append(a[2]) or "keep")
    page = SimpleNamespace(_already_decided_count=lambda: 5, has_unsaved_result=lambda: True, is_kept=lambda: False,
                           get_state=lambda: SimpleNamespace(targets={"S1": [1, 2], "S2": []}))
    stub = SimpleNamespace(
        _close_without_asking=False, _stack=SimpleNamespace(currentWidget=lambda: page),
        _select_page=None, _match_page=None, _match_review_page=None, _result_page=None,
        _phase=getattr(mw, "PHASE_" + (phase or "NONE")), _is_extract=lambda: extract,
        _input=SimpleNamespace(automation_level=(AutomationLevel.AUTO_ALL if auto
                                                 else AutomationLevel.USER_SELECT)),
        _stage1_a_snapshot=(None if where == "select" else {"targets": {} if auto else {"S1": [1, 2, 3]}}))
    setattr(stub, f"_{where}_page", page)
    assert mw.MainWindow._confirm_close(stub) is False
    head, _nl, tail = asked[0].partition("\n")
    assert head.startswith("지금 닫으면 사라지는 것: ") and tail == back


def test_the_last_pick_is_saved_before_the_app_closes():
    """고르고 1.2초 안에 닫아도 마지막 장까지 돌아온다 — 돌아온다고 말했으므로."""
    mw = pytest.importorskip("aoi_verification.app.ui.main_window")
    done = []
    win = SimpleNamespace(_ref_history_timer=SimpleNamespace(isActive=lambda: True,
                                                             stop=lambda: done.append("stop")),
                          _flush_ref_history=lambda: done.append("save"))
    mw.MainWindow._save_pending_picks(win)
    assert done == ["stop", "save"]
