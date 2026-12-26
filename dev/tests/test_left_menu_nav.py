"""왼쪽 메뉴 — [매칭] 버튼 · 접기 · 도구 화면 이동(사용자 요청 2026-10-30).

1. 메뉴 맨 위에 기본 화면(매칭 설정)으로 가는 [매칭] — 아이콘은 프로그램 아이콘.
2. [«] 를 누르면 아이콘만 남는다(이름은 툴팁으로).
3. 사진 정보 · Wafer Map · GL 히스토그램은 팝업이 아니라 오른쪽 화면이 바뀌고,
   그때 메뉴가 저절로 접힌다.  [매칭] 으로 돌아오면 사용자가 고른 상태로 되돌린다.
"""

from __future__ import annotations

import pytest

pytest.importorskip("PyQt6.QtWidgets")

from PyQt6.QtCore import QEvent, Qt  # noqa: E402
from PyQt6.QtGui import QKeyEvent  # noqa: E402
from PyQt6.QtWidgets import QWidget  # noqa: E402

from aoi_verification.app import i18n  # noqa: E402
from aoi_verification.app.ui.pages import setup_page as sp  # noqa: E402


def _page(qapp, w: int = 1400, h: int = 900) -> sp.SetupPage:
    page = sp.SetupPage()
    page.resize(w, h)
    page.show()
    for _ in range(8):
        qapp.processEvents()
    return page


@pytest.fixture
def no_sheets(monkeypatch):
    seen = []
    monkeypatch.setattr(sp.sheets, "run", lambda dlg, **kw: seen.append(dlg) or 0)
    return seen


def test_match_button_is_first_with_program_icon(qapp):
    page = _page(qapp)
    try:
        assert page._tool_buttons[0] is page.match_btn
        assert page.match_btn.text() == i18n.KO.MATCH_NAV_BUTTON
        assert not page.match_btn.icon().isNull()
        assert page.match_btn.isChecked()
        assert page.current_page() == "match"
    finally:
        page.close()


def test_fold_button_leaves_only_icons(qapp):
    page = _page(qapp)
    try:
        wide = page._tool_rail.width()
        assert not page.is_rail_folded()
        page.rail_fold_btn.click()
        assert page.is_rail_folded()
        assert page._tool_rail.width() < wide
        for b in (*page._tool_buttons, page.update_btn):
            assert b.text() == ""
            assert not b.icon().isNull()
            assert b.property("_railText") in b.toolTip()      # 이름은 툴팁으로
        assert not page._title_label.isVisible()
        page.rail_fold_btn.click()
        assert not page.is_rail_folded()
        assert page._tool_rail.width() == wide
        assert page.image_info_btn.text() == i18n.KO.IMAGE_INFO_BUTTON
    finally:
        page.close()


@pytest.mark.parametrize("key,btn", [("image_info", "image_info_btn"),
                                     ("wafer_map", "wafer_map_btn")])
def test_tool_opens_as_page_and_folds_menu(qapp, no_sheets, key, btn):
    page = _page(qapp)
    try:
        getattr(page, btn).click()
        qapp.processEvents()
        assert no_sheets == [], "도구가 아직 팝업(시트)으로 뜬다"
        assert page.current_page() == key
        dlg = page.tool_dialog(key)
        assert dlg is not None and dlg.isVisible()
        assert page._pages.currentWidget().isAncestorOf(dlg)
        assert page.is_rail_folded(), "도구 화면으로 가면 메뉴가 저절로 접혀야 한다"
        assert getattr(page, btn).isChecked() and not page.match_btn.isChecked()
        assert not page.start_btn.isVisible()                # 시작 바는 매칭 화면 것
        page.match_btn.click()
        assert page.current_page() == "match"
        assert not page.is_rail_folded(), "매칭으로 돌아오면 펼친 상태로 되돌린다"
        assert page.start_btn.isVisible()
    finally:
        page.close()


def test_gl_is_coming_soon_until_ready(qapp, no_sheets, monkeypatch):
    """GL 히스토그램을 꺼 두면 메뉴에 아이콘은 그대로 두고 'Coming soon' 으로
    막는다(사용자 요청 2026-10-30).  사진 정보의 [GL 보기] 도 숨긴다."""
    from aoi_verification.app import config
    from aoi_verification.app.ui.widgets.image_info_dialog import ImageInfoDialog
    monkeypatch.setattr(config, "GL_HISTOGRAM_READY", False)
    page = _page(qapp)
    try:
        btn = page.gl_btn
        assert btn.text() == i18n.KO.GL_COMING_SOON
        assert btn.isVisible() and not btn.isEnabled()
        assert not btn.icon().isNull()
        btn.click()
        qapp.processEvents()
        assert page.current_page() == "match"
        assert page.tool_dialog("gl") is None
        page.toggle_rail()                                   # 접어도 이름은 툴팁으로
        assert i18n.KO.GL_COMING_SOON in btn.toolTip()
    finally:
        page.close()
    dlg = ImageInfoDialog()
    try:
        assert dlg.gl_btn.isHidden()
    finally:
        dlg.deleteLater()


def test_returning_keeps_user_fold_choice(qapp, no_sheets):
    page = _page(qapp)
    try:
        page.toggle_rail()                       # 사용자가 접어 둔 채
        page.image_info_btn.click()
        page.match_btn.click()
        assert page.is_rail_folded()             # 돌아와도 접힌 그대로
    finally:
        page.close()


def test_tool_page_is_kept_between_visits(qapp, no_sheets):
    page = _page(qapp)
    try:
        page.wafer_map_btn.click()
        first = page.tool_dialog("wafer_map")
        page.match_btn.click()
        page.wafer_map_btn.click()
        assert page.tool_dialog("wafer_map") is first     # 보던 맵이 그대로
    finally:
        page.close()


def test_tool_to_tool_fades_but_entering_is_instant(qapp, no_sheets, monkeypatch):
    """매칭 → 도구는 메뉴 서랍이 같이 움직여 바로 바꾸고, 도구 → 도구는 옛 화면을 얹어 흐린다(통째로 툭 바뀌었다)."""
    page = _page(qapp)
    swaps = []
    monkeypatch.setattr(sp.motion, "swap_over", lambda w, change, **kw: (swaps.append(w), change()))
    try:
        page.show_page("wafer_map")
        assert not swaps
        page.show_page("image_info")
        page.show_page("image_info")
        assert swaps == [page._pages] and page.current_page() == "image_info"
    finally:
        page.close()


def test_escape_does_not_close_embedded_tool(qapp, no_sheets):
    page = _page(qapp)
    try:
        page.image_info_btn.click()
        dlg = page.tool_dialog("image_info")
        qapp.sendEvent(dlg, QKeyEvent(QEvent.Type.KeyPress, Qt.Key.Key_Escape,
                                      Qt.KeyboardModifier.NoModifier))
        qapp.processEvents()
        assert dlg.isVisible(), "Esc 로 화면이 빈 칸이 됐다"
        assert page.current_page() == "image_info"
    finally:
        page.close()


def test_extract_and_match_are_menu_pages(qapp):
    page = _page(qapp)
    try:
        page.extract_btn.click()
        assert page.is_extract_mode() and page.current_page() == "extract"
        assert page.extract_btn.isChecked() and not page.match_btn.isChecked()
        page.extract_btn.click()                       # 다시 눌러도 추출 그대로(토글 아님)
        assert page.is_extract_mode() and page.extract_btn.isChecked()
        page.match_btn.click()
        assert not page.is_extract_mode() and page.match_btn.isChecked()
    finally:
        page.close()


def test_wafer_map_fullscreen_hides_menu(qapp, no_sheets):
    page = _page(qapp)
    try:
        seen = []
        page.tool_fullscreen_changed.connect(seen.append)
        page.wafer_map_btn.click()
        dlg = page.tool_dialog("wafer_map")
        dlg.set_fullscreen(True)
        assert not page._tool_rail.isVisible() and seen == [True]
        # 전체화면의 Esc 는 맵이 받아 빠져나온다(삼키지 않는다).
        qapp.sendEvent(dlg, QKeyEvent(QEvent.Type.KeyPress, Qt.Key.Key_Escape,
                                      Qt.KeyboardModifier.NoModifier))
        assert not dlg.is_fullscreen()
        assert page._tool_rail.isVisible() and seen == [True, False]
    finally:
        page.close()


def test_fold_animation_settles_and_survives_teardown(qapp, monkeypatch):
    """모션을 켠 경로 — 폭 이동이 끝나면 최종 폭에 닿고, 도중에 화면을 지워도 죽지 않는다."""
    from PyQt6.QtTest import QTest
    from aoi_verification.app.ui import motion
    monkeypatch.setattr(motion, "enabled", lambda: True)
    page = _page(qapp)
    try:
        page.toggle_rail()
        assert page._rail_anim is not None and page._rail_anim.state() != 0
        QTest.qWait(motion.DUR_RAIL_FOLD + 250)
        assert page._tool_rail.width() == page._rail_width(True)
        page.toggle_rail()
        QTest.qWait(motion.DUR_RAIL_FOLD + 250)
        assert page._tool_rail.width() == page._rail_width(False)
        assert page.image_info_btn.text() == i18n.KO.IMAGE_INFO_BUTTON
        page.toggle_rail()                    # 도중에 지운다
    finally:
        page.close()
        page.deleteLater()
    QTest.qWait(motion.DUR_RAIL_FOLD + 100)


def test_tool_page_stays_folded_when_window_widens(qapp, no_sheets):
    """좁은 창에서 도구를 연 뒤 창을 넓혀도 도구 화면에서는 메뉴가 저절로 펴지지 않는다."""
    page = _page(qapp, 800, 600)
    try:
        page.wafer_map_btn.click()
        page.resize(1400, 900)
        for _ in range(8):
            qapp.processEvents()
        assert page._wide and page.is_rail_folded()
        page.match_btn.click()
        assert not page.is_rail_folded()                # 매칭은 넓은 창의 사용자 선택(펼침)
    finally:
        page.close()


def test_peeking_on_tool_page_keeps_match_choice(qapp, no_sheets):
    """도구 화면에서 [»] 로 잠깐 펼쳐도, 매칭 화면에서 고른 '접힘' 은 그대로다."""
    page = _page(qapp)
    try:
        page.toggle_rail()                       # 매칭에서 접음
        page.image_info_btn.click()
        page.toggle_rail()                       # 도구에서 펼쳐 봄
        assert not page.is_rail_folded()
        page.match_btn.click()
        assert page.is_rail_folded()
        page.image_info_btn.click()              # 다시 들어가면 또 저절로 접힌다
        assert page.is_rail_folded()
    finally:
        page.close()


def test_extract_drop_ignored_while_tool_page_shown(qapp, no_sheets, tmp_path):
    """추출 모드인 채 도구 화면에 폴더를 놓아도 안 보이는 추출 목록에 쌓이지 않는다."""
    from PyQt6.QtCore import QMimeData, QPointF, QUrl
    from PyQt6.QtGui import QDropEvent
    page = _page(qapp)
    try:
        page.extract_btn.click()
        page.image_info_btn.click()
        before = page.ref_path_edit.text()
        mime = QMimeData()
        mime.setUrls([QUrl.fromLocalFile(str(tmp_path))])
        ev = QDropEvent(QPointF(5, 5), Qt.DropAction.CopyAction, mime,
                        Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier)
        page.dropEvent(ev)
        assert page.ref_path_edit.text() == before
        assert len(page._lot_paths()) == 0 or page._lot_paths() == [before]
    finally:
        page.close()


def test_visited_tool_does_not_widen_matching_page(qapp, no_sheets):
    """한 번 연 도구 화면(숨은 페이지)이 매칭 화면의 최소 폭을 넓히지 않는다.

    QStackedWidget 은 숨은 페이지까지 합쳐 최소 크기를 잡는다 — 넓은 도구가 남아 있으면
    좁은 창의 매칭 화면에 가로 스크롤이 생긴다(PR #91 리뷰)."""
    from PyQt6.QtWidgets import QWidget
    page = _page(qapp, 800, 600)
    try:
        before = page._pages.minimumSizeHint().width()
        page.image_info_btn.click()
        wide = QWidget()
        wide.setMinimumWidth(3000)                     # 아주 긴 파일명 같은 것
        page.tool_dialog("image_info").layout().addWidget(wide)
        page.match_btn.click()
        for _ in range(8):
            qapp.processEvents()
        assert page._pages.minimumSizeHint().width() <= max(before, 200)
        assert page._scroll.horizontalScrollBar().maximum() == 0
    finally:
        page.close()


def test_journey_rail_shows_tool_title_on_tool_pages(qapp, no_sheets, monkeypatch):
    """맨 위 단계 줄은 도구 화면에서도 사라지지 않고, 단계 대신 그 화면 제목을 띄운다 —
    화면 안의 제목줄은 따로 두지 않는다(사용자 요청 2026-10-30)."""
    from aoi_verification.app.ui import main_window as mw
    monkeypatch.setattr(mw.MainWindow, "_start_backend_import_async", lambda self: None)
    win = mw.MainWindow()
    win.resize(1400, 900)
    win.show()
    try:
        sp_ = win._setup_page
        assert win._rail.isVisible() and win._rail._title == ""
        sp_.image_info_btn.click()
        assert win._rail.isVisible()
        assert win._rail._title == sp_.tool_dialog("image_info").windowTitle() != ""
        page = sp_._pages.currentWidget()
        assert not [w for w in page.findChildren(QWidget) if w.property("role") == "sheetBar"]
        sp_.wafer_map_btn.click()
        assert win._rail._title == sp_.tool_dialog("wafer_map").windowTitle()
        sp_.extract_btn.click()
        assert win._rail.isVisible() and win._rail._title == ""
        sp_.wafer_map_btn.click()
        win._on_backend_loaded()
        win._show_page(win._result_page, animate=False)   # 도구 화면에 둔 채 흐름이 넘어가도
        assert win._rail.isVisible() and win._rail._title == ""
        win._show_page(sp_, animate=False)                 # 돌아오면 다시 그 화면 제목
        assert win._rail._title == sp_.tool_dialog("wafer_map").windowTitle()
        sp_.match_btn.click()
        assert win._rail._title == ""
    finally:
        win._loading.hide_overlay()
        win.close()


def test_folded_menu_shows_no_credit_or_memory(qapp, no_sheets, monkeypatch):
    """설정 화면에서 메뉴를 접어도 맨 아래 크레딧·메모리 사용량(상태바)이 나오지 않는다
    (사용자 요청 2026-10-30)."""
    from aoi_verification.app.ui import main_window as mw
    from aoi_verification.app.utils import prefs
    monkeypatch.setattr(mw.MainWindow, "_start_backend_import_async", lambda self: None)
    monkeypatch.setattr(mw._prefs, "load", lambda: prefs.UiPrefs(dev_mode=False))
    win = mw.MainWindow()
    win.resize(1400, 900)
    win.show()
    try:
        sp_ = win._setup_page
        assert not win._status_bar.isVisible()
        sp_.toggle_rail()
        for _ in range(5):
            qapp.processEvents()
        assert sp_.is_rail_folded()
        assert not win._status_bar.isVisible() and not sp_._rail_credit.isVisible()
        sp_.image_info_btn.click()                       # 도구 화면은 저절로 접힌다
        assert not win._status_bar.isVisible()
    finally:
        win._loading.hide_overlay()
        win.close()


def test_map_fullscreen_folds_the_journey_rail_and_settles(qapp, no_sheets, monkeypatch):
    """모션을 켠 경로 — '맵만 보기' 에서는 단계 줄이 접히고, 도중에 끊겨도 높이 42·보임으로 끝난다."""
    from PyQt6.QtTest import QTest
    from aoi_verification.app.ui import main_window as mw, motion
    from aoi_verification.app.ui.widgets.journey_rail import JourneyRail
    monkeypatch.setattr(motion, "enabled", lambda: True)
    monkeypatch.setattr(mw.MainWindow, "_start_backend_import_async", lambda self: None)
    win = mw.MainWindow()
    win.resize(1400, 900)
    win.show()
    try:
        sp_ = win._setup_page
        sp_.wafer_map_btn.click()
        sp_._on_tool_fullscreen(True)
        QTest.qWait(60)
        assert 0 < win._rail.height() < JourneyRail.RAIL_H     # 접히는 중
        sp_._on_tool_fullscreen(False)                         # 도중에 되돌린다
        QTest.qWait(motion.DUR_RAIL_UNFOLD + 250)
        assert win._rail.isVisible() and win._rail.height() == JourneyRail.RAIL_H
        sp_._on_tool_fullscreen(True)
        QTest.qWait(motion.DUR_RAIL_FOLD + 250)
        assert not win._rail.isVisible()
        sp_._on_tool_fullscreen(False)
    finally:
        win._loading.hide_overlay()
        win.close()


def test_update_button_shows_checking_on_setup_screen(qapp, no_sheets, monkeypatch):
    """설정 화면은 상태바를 숨긴다 — [업데이트 확인] 을 누르면 결과가 올 때까지 버튼이 꺼져
    '확인 중' 을 보이고(연타 방지), 결과가 오면 다시 켜진다(리뷰 지적)."""
    import threading
    from PyQt6.QtTest import QTest
    from aoi_verification.app.ui import main_window as mw
    from aoi_verification.app.utils import updater
    gate = threading.Event()

    def _check():
        gate.wait(5)
        return "latest", {}
    monkeypatch.setattr(updater, "manual_check", _check)
    shown = []
    monkeypatch.setattr(mw.sheets, "info", lambda *a, **kw: shown.append(a))
    monkeypatch.setattr(mw.MainWindow, "_start_backend_import_async", lambda self: None)
    win = mw.MainWindow()
    win.show()
    try:
        btn = win._setup_page.update_btn
        btn.click()
        assert not btn.isEnabled()
        gate.set()
        for _ in range(100):
            if btn.isEnabled():
                break
            QTest.qWait(20)
        assert btn.isEnabled() and len(shown) == 1
    finally:
        gate.set()
        win._loading.hide_overlay()
        win.close()


def test_fold_keeps_every_row_at_the_same_height(styled_qapp):
    qapp = styled_qapp            # 머리줄 34→32 는 QSS 최소 높이에서 나온다 — 테마가 있어야 재현
    """접어도 펼쳐도 메뉴 줄의 세로 위치·높이가 같다(사용자 요청 2026-11-16).

    실측 버그: 접으면 로고가 숨어 머리줄이 34→32 로 줄며 메뉴 버튼이 2px 올라가고,
    크레딧이 자리째 사라져 [업데이트 확인] 이 28px 내려갔다."""
    page = _page(qapp)
    try:
        rows = [page._rail_head, page.rail_fold_btn, *page._tool_buttons, page.update_btn]

        def ys():
            for _ in range(8):
                qapp.processEvents()
            return [(r.mapTo(page._tool_rail, r.rect().topLeft()).y(), r.height())
                    for r in rows if r.isVisible()]

        unfolded = ys()
        page.rail_fold_btn.click()
        page._apply_rail_collapsed(animate=False)
        assert page.is_rail_folded()
        folded = ys()
        # 줄의 위치는 그대로.  메뉴 칸만 접으면 54 로 길어진다 — 아이콘 + 짧은 이름 묶음이 선택
        # 바탕 가운데에 오게(현택님 2026-11-25).  아이콘 y 는 test_rail_style_fields 가 본다.
        assert [y for y, _h in folded] == [y for y, _h in unfolded]
        n_menu = len(page._tool_buttons) + 1
        assert folded[:-n_menu] == unfolded[:-n_menu]
        assert all(h == page._RAIL_FOLDED_H for _y, h in folded[-n_menu:])
    finally:
        page.close()


def test_status_message_hides_credit_until_it_clears(qapp, no_sheets, monkeypatch):
    """상태줄 알림(예: 차순위 후보 실패, B8)이 떠 있는 동안 크레딧이 같이 그려지면 글자가 겹친다 —
    페이지가 바뀌어도 알림이 남아 있으면 크레딧을 숨기고, 알림이 사라지면 되돌린다."""
    from aoi_verification.app.ui import main_window as mw
    monkeypatch.setattr(mw.MainWindow, "_start_backend_import_async", lambda self: None)
    win = mw.MainWindow()
    win.resize(1400, 900)
    win.show()
    try:
        win._on_backend_loaded()
        win._show_page(win._result_page, animate=False)
        assert win._credit_label.isVisible()
        win._status_bar.showMessage("알림", 6000)
        win._show_page(win._result_page, animate=False)
        assert not win._credit_label.isVisible()
        win._status_bar.clearMessage()
        assert win._credit_label.isVisible()
    finally:
        win._loading.hide_overlay()
        win.close()


def test_tool_screen_title_is_its_menu_name(styled_qapp, no_sheets):
    """도구 화면 제목 = 왼쪽 메뉴 이름(현택님 2026-11-24) — 'Defect 정보' · 'Defect Map' …"""
    page = _page(styled_qapp)
    try:
        assert page.image_info_btn.property("_railText") == "Defect 정보"
        assert page.wafer_map_btn.property("_railText") == "Defect Map"
        for key, btn in (("image_info", page.image_info_btn),
                         ("wafer_map", page.wafer_map_btn),
                         ("gl", page.gl_btn), ("threshold", page.threshold_btn),
                         ("zone_origin", page.zone_origin_btn)):
            page.show_page(key)
            styled_qapp.processEvents()
            assert page.tool_title() == btn.property("_railText"), key
        # 이 화면들을 여는 다른 버튼도 같은 이름이다.
        assert i18n.KO.ZO_BTN_INFO == i18n.KO.IMAGE_INFO_BUTTON
        assert i18n.KO.IMAGE_INFO_GL == i18n.KO.GL_BUTTON
    finally:
        page.close()


def test_rail_names_fit_the_rail(styled_qapp):
    """펼친 메뉴에서 이름이 잘리지 않는다 — `_RAIL_W` 는 가장 긴 이름이 들어가는 하한."""
    page = _page(styled_qapp)
    try:
        assert not page.is_rail_folded()
        for b in (*page._tool_buttons, page.update_btn):
            if not b.isVisible():
                continue
            assert b.sizeHint().width() <= b.width(), \
                f"'{b.text()}' 가 메뉴 폭({b.width()}px)보다 넓다({b.sizeHint().width()}px)"
    finally:
        page.close()


def test_icons_never_move_vertically_while_folding(styled_qapp, monkeypatch):
    """접는 **애니메이션 중 모든 프레임**에서 아이콘 세로 위치가 같다(2026-12-13 — 끝에서 흔들림).

    정적 검사(`animate=False`)는 처음과 끝만 봐서, 끝에 한꺼번에 바뀌는 높이·간격 변화를 놓쳤다."""
    from PyQt6.QtCore import QPoint
    from PyQt6.QtTest import QTest
    from aoi_verification.app.ui import motion
    monkeypatch.setattr(motion, "enabled", lambda: True)
    page = _page(styled_qapp)
    try:
        btns = [*page._tool_buttons, page.update_btn]

        def icon_ys():
            # 아이콘 가운데 = 칸 위 + 22 (펼친 칸 44 의 가운데 = 접힌 칸 48 의 위 22)
            return [b.mapTo(page, QPoint(0, 0)).y() + 22 for b in btns]

        start = icon_ys()
        page.rail_fold_btn.click()
        for _ in range(30):
            QTest.qWait(16)
            assert icon_ys() == start
        QTest.qWait(400)
        assert page.is_rail_folded() and icon_ys() == start
    finally:
        page.close()
