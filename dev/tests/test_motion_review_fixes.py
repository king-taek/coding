"""모션 검토(2026-12-22)에서 고친 다섯 곳 — 모션을 **켠** 상태로 본다.

1. 유사도 매치 스위치의 딸린 줄이 높이로 펼쳐지고 접힌다(전에는 투명도만, 높이는 툭).
2. 토스트는 사라짐이 나타남보다 짧다.
3. 위 단계 줄이 접힐 때는 가속 곡선.
4. Overkill 칩 반짝임이 다시 그리지 않고 옅어진다.
5. 키보드로 누른 버튼도 눌려 들어간다.
"""

import pytest

pytest.importorskip("PyQt6.QtWidgets")

from PyQt6.QtCore import QElapsedTimer, QEvent, QPoint, Qt          # noqa: E402
from PyQt6.QtGui import QKeyEvent                                   # noqa: E402

from aoi_verification.app.ui import motion                          # noqa: E402


@pytest.fixture
def motion_on(monkeypatch):
    monkeypatch.setattr(motion, "enabled", lambda: True)


def _spin(qapp, ms: int) -> None:
    t = QElapsedTimer()
    t.start()
    while t.elapsed() < ms:
        qapp.processEvents()


# ── 1. 유사도 매치 딸린 줄 ─────────────────────────────────────────────
@pytest.fixture
def setup_page(styled_qapp):
    from aoi_verification.app.ui.pages.setup_page import SetupPage
    page = SetupPage()
    page.resize(1280, 900)
    page.show()
    page.legacy_switch.setChecked(False)
    _spin(styled_qapp, 30)
    yield page
    page.deleteLater()


def test_legacy_rows_open_and_collapse_by_height(styled_qapp, motion_on, setup_page):
    page, panel = setup_page, setup_page._legacy_panel
    spot = lambda: (page.legacy_switch.mapTo(page, QPoint(0, 0)).y(),       # noqa: E731
                    page._tol_row.mapTo(page, QPoint(0, 0)).y())
    base = spot()
    assert panel.isHidden() and page.legacy_group.isHidden() and page._threshold_row.isHidden()

    page.legacy_switch.setChecked(True)
    assert not panel.isHidden() and panel.height() == 0            # 0 에서 열린다
    assert not page.legacy_group.isHidden() and not page._threshold_row.isHidden()
    seen = set()
    for _ in range(10):
        _spin(styled_qapp, 15)
        seen.add(spot())
    _spin(styled_qapp, motion.DUR_ROW_RESIZE + 150)
    assert panel.height() == panel.sizeHint().height() and panel.graphicsEffect() is None

    page._sync_engine_controls()                                   # 같은 상태 — 다시 움직이지 않는다
    assert panel.graphicsEffect() is None

    page.legacy_switch.setChecked(False)
    assert not page.legacy_group.isHidden()                        # 접히는 동안은 아직 보인다
    for _ in range(8):
        _spin(styled_qapp, 15)
        seen.add(spot())
    _spin(styled_qapp, motion.DUR_ROW_SHRINK + 150)
    assert panel.isHidden() and page.legacy_group.isHidden() and page._threshold_row.isHidden()
    assert seen == {base}                                          # 스위치 · 허용 오차 줄은 제자리


def test_legacy_rows_survive_rapid_toggling(styled_qapp, motion_on, setup_page):
    page = setup_page
    for on in (True, False, True, False, True):
        page.legacy_switch.setChecked(on)
        _spin(styled_qapp, 40)
    _spin(styled_qapp, motion.DUR_ROW_RESIZE + 200)
    assert not page._legacy_panel.isHidden() and not page.legacy_group.isHidden()
    assert page._legacy_panel.height() == page._legacy_panel.sizeHint().height()


# ── 2. 토스트 ──────────────────────────────────────────────────────────
def test_toast_leaves_faster_than_it_arrives():
    assert motion.DUR_TOAST_OUT < motion.DUR_TOAST_IN


# ── 3. 위 단계 줄 ──────────────────────────────────────────────────────
def test_journey_bar_folds_with_exit_curve(styled_qapp, motion_on, monkeypatch):
    from aoi_verification.app.ui import main_window as mw

    monkeypatch.setattr(mw.MainWindow, "_start_backend_import_async", lambda self: None)
    monkeypatch.setattr(mw.MainWindow, "_run_startup_popups", lambda self, *a, **k: None, raising=False)
    win = mw.MainWindow()
    try:
        win.resize(1280, 860)
        win.show()
        _spin(styled_qapp, 50)
        win._set_journey_shown(False, animate=True)
        assert win._journey_anim.easingCurve() == motion.EASE_EXIT
        assert win._journey_anim.duration() == motion.DUR_RAIL_FOLD
        _spin(styled_qapp, motion.DUR_RAIL_FOLD + 100)
        win._set_journey_shown(True, animate=True)
        assert win._journey_anim.easingCurve() == motion.EASE_PRIMARY
        assert win._journey_anim.duration() == motion.DUR_RAIL_UNFOLD
        _spin(styled_qapp, motion.DUR_RAIL_UNFOLD + 100)
    finally:
        win.close()


# ── 4. Overkill 칩 반짝임 — `test_threshold_preview_dialog.py` 맨 끝(그 파일의 준비 도우미를 쓴다) ──


# ── 5. 키보드 눌림 ─────────────────────────────────────────────────────
def _key(widget, etype, key):
    from PyQt6.QtWidgets import QApplication
    QApplication.sendEvent(widget, QKeyEvent(etype, key, Qt.KeyboardModifier.NoModifier))


def test_keyboard_press_dips_like_the_mouse(styled_qapp, motion_on):
    from PyQt6.QtWidgets import QVBoxLayout, QWidget
    from aoi_verification.app.ui.widgets.neon_button import NeonButton

    host = QWidget()
    lay = QVBoxLayout(host)
    btn, other = NeonButton("확인", role="primary"), NeonButton("다른 것", role="ghost")
    lay.addWidget(btn)
    lay.addWidget(other)
    host.show()
    btn.setFocus()
    _spin(styled_qapp, 30)
    clicks = []
    btn.clicked.connect(lambda: clicks.append(1))
    try:
        # Space — 누르는 동안 들어가 있고, 떼면 돌아온다.
        _key(btn, QEvent.Type.KeyPress, Qt.Key.Key_Space)
        assert btn._press_eff is not None and btn._press_anim.endValue() == 1.0
        _spin(styled_qapp, motion.DUR_PRESS_IN + 40)
        _key(btn, QEvent.Type.KeyRelease, Qt.Key.Key_Space)
        assert btn._press_anim.endValue() == 0.0 and clicks == [1]
        _spin(styled_qapp, motion.DUR_PRESS_OUT + 80)
        assert btn._press_eff is None                              # 돌아온 뒤 이펙트를 뗀다

        # Enter — 바로 눌리고, 잠깐 들어갔다가 스스로 돌아온다.
        btn.setAutoDefault(True)
        _key(btn, QEvent.Type.KeyPress, Qt.Key.Key_Return)
        assert btn._press_eff is not None and clicks == [1, 1]
        _spin(styled_qapp, motion.DUR_PRESS_IN + motion.DUR_PRESS_OUT + 120)
        assert btn._press_eff is None

        # 누른 채 포커스가 떠나면 돌아온다(뗌이 오지 않는다).
        _key(btn, QEvent.Type.KeyPress, Qt.Key.Key_Space)
        other.setFocus()
        _spin(styled_qapp, motion.DUR_PRESS_OUT + 120)
        assert btn._press_eff is None
    finally:
        host.deleteLater()
