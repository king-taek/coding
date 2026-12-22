"""모션 후보 14곳(2026-12-22, 사용자 결정 '전부') — 모션을 **켠** 상태로 본다.

공통 도우미(`motion.reveal` · `motion.swap_over` · `animate_width`)와, 화면마다 그 도우미가 실제로
불리는지를 본다.  헤드리스 기본(모션 꺼짐)에서 바로 맞춰지는 것은 기존 화면 테스트들이 본다.
"""

from pathlib import Path

import pytest

pytest.importorskip("PyQt6.QtWidgets")

from PyQt6.QtCore import QElapsedTimer, QPoint, QRect, Qt            # noqa: E402
from PyQt6.QtWidgets import QLabel, QVBoxLayout, QHBoxLayout, QWidget  # noqa: E402

from aoi_verification.app.ui import motion                           # noqa: E402


@pytest.fixture
def motion_on(monkeypatch):
    monkeypatch.setattr(motion, "enabled", lambda: True)


def _spin(qapp, ms: int) -> None:
    t = QElapsedTimer()
    t.start()
    while t.elapsed() < ms:
        qapp.processEvents()


def _ghosts(parent: QWidget) -> list:
    # 사본은 그 부모의 **바로 아래**에 얹힌다 — 더 깊은 곳의 그림(아이콘 등)은 세지 않는다.
    return [c for c in parent.findChildren(QLabel, options=Qt.FindChildOption.FindDirectChildrenOnly)
            if c.objectName() == "" and c.pixmap() and not c.pixmap().isNull() and not c.isHidden()]


def _host(styled_qapp, horizontal=False):
    host = QWidget()
    lay = (QHBoxLayout if horizontal else QVBoxLayout)(host)
    top, panel, rest = QLabel("위", host), QLabel("딸린 줄\n두 줄짜리", host), QLabel("아래", host)
    for w in (top, panel, rest):
        lay.addWidget(w)
    lay.addStretch(1)
    panel.hide()
    host.resize(400, 300)
    host.show()
    _spin(styled_qapp, 30)
    return host, top, panel, rest


# ── 공통 도우미 ────────────────────────────────────────────────────────
def test_reveal_opens_from_zero_to_the_size_the_layout_gives(styled_qapp, motion_on):
    host, top, panel, _rest = _host(styled_qapp)
    spot = top.mapTo(host, QPoint(0, 0))
    motion.reveal(panel, True)
    assert not panel.isHidden() and panel.height() == 0
    _spin(styled_qapp, motion.DUR_ROW_RESIZE + 150)
    full = panel.height()
    assert full >= panel.sizeHint().height() and panel.graphicsEffect() is None
    assert panel.maximumHeight() > full                       # 묶음이 풀렸다
    motion.reveal(panel, True)                                # 같은 상태 — 다시 움직이지 않는다
    assert panel.graphicsEffect() is None
    motion.reveal(panel, False)
    assert not panel.isHidden()                               # 접히는 동안은 아직 보인다
    _spin(styled_qapp, motion.DUR_ROW_SHRINK + 150)
    assert panel.isHidden() and top.mapTo(host, QPoint(0, 0)) == spot
    host.deleteLater()


def test_reveal_is_instant_while_the_screen_is_not_shown(styled_qapp, motion_on):
    host, _top, panel, _rest = _host(styled_qapp)
    host.hide()
    motion.reveal(panel, True)                                # 화면을 만드는 중 — 전환 사본에 온전히 찍혀야 한다
    assert not panel.isHidden() and getattr(panel, "_motionHeightAnim", None) is None
    host.deleteLater()


def test_reveal_hides_parts_only_after_the_collapse(styled_qapp, motion_on):
    host, _top, panel, _rest = _host(styled_qapp)
    inner = QLabel("안", panel)
    panel._revealParts = (inner,)
    motion.reveal(panel, True)
    _spin(styled_qapp, motion.DUR_ROW_RESIZE + 150)
    motion.reveal(panel, False)
    assert not inner.isHidden()
    _spin(styled_qapp, motion.DUR_ROW_SHRINK + 150)
    assert inner.isHidden() and panel.isHidden()
    for on in (True, False, True, False, True):               # 움직이는 도중에 뒤집는다
        motion.reveal(panel, on)
        _spin(styled_qapp, 40)
    _spin(styled_qapp, motion.DUR_ROW_RESIZE + 200)
    assert not panel.isHidden() and not inner.isHidden() and panel.graphicsEffect() is None
    host.deleteLater()


def test_reveal_can_open_sideways(styled_qapp, motion_on):
    host, _top, panel, _rest = _host(styled_qapp, horizontal=True)
    motion.reveal(panel, True, horizontal=True, in_ms=motion.DUR_TILE_IN,
                  out_ms=motion.DUR_FADE_OUT, delay_ms=0)
    assert panel.width() == 0 and getattr(panel, "_motionWidthAnim", None) is not None
    _spin(styled_qapp, motion.DUR_TILE_IN + 150)
    assert panel.width() >= panel.sizeHint().width() and panel.maximumWidth() > panel.width()
    motion.reveal(panel, False, horizontal=True, out_ms=motion.DUR_FADE_OUT)
    _spin(styled_qapp, motion.DUR_FADE_OUT + 150)
    assert panel.isHidden()
    host.deleteLater()


def test_swap_over_lays_the_old_look_on_top_and_removes_it(styled_qapp, motion_on):
    host, top, _panel, _rest = _host(styled_qapp)
    done = []
    motion.swap_over(top, lambda: (done.append(1), top.setText("바뀜")))
    assert done == [1] and len(_ghosts(host)) == 1
    _spin(styled_qapp, motion.DUR_TILE_TOGGLE + 150)
    styled_qapp.sendPostedEvents(None, 52)
    assert _ghosts(host) == []
    # 바꾸는 일이 그 위젯을 떼어 내도 된다(자리는 미리 적어 둔다).
    motion.swap_over(top, lambda: top.setParent(None))
    assert len(_ghosts(host)) == 1
    host.deleteLater()
    top.deleteLater()


# ── 화면별: 도우미가 실제로 불린다 ─────────────────────────────────────
@pytest.fixture
def calls(monkeypatch):
    """`motion.reveal` · `motion.swap_over` 를 적어 둔다(바꾸는 일은 그대로 한다)."""
    seen = {"reveal": [], "swap": []}
    real_reveal = motion.reveal

    def reveal(panel, on, **kw):
        seen["reveal"].append((panel, bool(on), kw))
        real_reveal(panel, on, **kw)

    def swap_over(widget, change, **kw):
        seen["swap"].append((widget, kw))
        change()
    monkeypatch.setattr(motion, "reveal", reveal)
    monkeypatch.setattr(motion, "swap_over", swap_over)
    return seen


def test_01_02_banners_open_by_height(styled_qapp, calls, monkeypatch):
    from aoi_verification.app.ui.pages import match_page as mp
    page = mp.MatchPage()
    try:
        monkeypatch.setattr(mp._number_risk, "banner_text", lambda risk: "번호 경고" if risk else "")
        page._set_number_risk((("S1", 2),))
        page._set_number_risk(())
        assert [(p is page.risk_banner, on) for p, on, _k in calls["reveal"]] == [(True, True), (True, False)]
    finally:
        page.deleteLater()
    src = Path(mp.__file__).with_name("match_review_page.py").read_text(encoding="utf-8")
    assert "motion.reveal(self.risk_banner, bool(risk_text))" in src
    assert "motion.reveal(self.no_coord_banner, bool(banner))" in src


def test_03_resume_bar_opens_by_height(styled_qapp, motion_on):
    from aoi_verification.app.ui.pages.setup_page import SetupPage
    page = SetupPage()
    page.resize(1280, 900)
    page.show()
    _spin(styled_qapp, 30)
    try:
        page.show_resume_offer(lambda: None, lambda: None)
        assert not page._resume_bar.isHidden() and page._resume_bar.height() == 0
        _spin(styled_qapp, motion.DUR_ROW_RESIZE + 150)
        assert page._resume_bar.height() > 0
        page.hide_resume_offer()
        _spin(styled_qapp, motion.DUR_ROW_SHRINK + 150)
        assert page._resume_bar.isHidden()
    finally:
        page.deleteLater()


def test_04_tally_chip_opens_sideways(styled_qapp, motion_on):
    from aoi_verification.app.ui.pages import match_review_page as mrp
    page = mrp.MatchReviewPage()
    page.resize(1280, 800)
    page.show()
    _spin(styled_qapp, 30)
    try:
        page._set_chips([("ok", "{n}", 4, "#000000", True), ("over", "{n}", 0, "#000000", False)])
        _spin(styled_qapp, motion.DUR_TILE_IN + 150)
        chip = page._chips["over"]
        assert chip.isHidden()
        page._set_chips([("ok", "{n}", 4, "#000000", True), ("over", "{n}", 2, "#000000", True)])
        assert not chip.isHidden() and chip.width() == 0
        _spin(styled_qapp, motion.DUR_TILE_IN + 150)
        assert chip.width() > 0
        page._set_chips([("ok", "{n}", 4, "#000000", True), ("over", "{n}", 0, "#000000", False)])
        _spin(styled_qapp, motion.DUR_FADE_OUT + 150)
        assert chip.isHidden()
    finally:
        page.deleteLater()


def test_05_select_rows_use_reveal():
    from aoi_verification.app.ui.pages import select_page
    src = Path(select_page.__file__).read_text(encoding="utf-8")
    assert "motion.reveal(host, n > 0 and bool(self._inline_buttons))" in src      # 고른 사진 버튼 줄
    assert "motion.reveal(host, show)" in src                                       # 슬롯 이동 줄
    assert "self._inline_host._revealParts = tuple(self._inline_buttons)" in src


def test_06_compare_pane_slides_open_and_scan_pane_opens(styled_qapp, motion_on):
    from aoi_verification.app.ui.widgets.gl_viewer_dialog import GlViewerDialog
    from aoi_verification.app.ui.widgets import image_info_dialog as iid
    d = GlViewerDialog()
    d.resize(1000, 600)
    d.show()
    _spin(styled_qapp, 50)
    try:
        assert d._slide_compare(True) is True
        assert not d.pane_b.isHidden() and d.split.sizes()[1] == 0
        _spin(styled_qapp, motion.DUR_ROW_RESIZE + 150)
        a, b = d.split.sizes()
        assert abs(a - b) <= 4 and d.split.childrenCollapsible() is False
        assert d._slide_compare(False) is True
        assert not d.pane_b.isHidden()                        # 다 접힌 뒤에 숨긴다
        _spin(styled_qapp, motion.DUR_ROW_SHRINK + 150)
        assert d.pane_b.isHidden() and d.split.childrenCollapsible() is False
    finally:
        d.deleteLater()

    dlg = iid.ImageInfoDialog()
    dlg.resize(1000, 700)
    dlg.show()
    _spin(styled_qapp, 50)
    try:
        dlg._empty_open.hide()
        dlg._set_scan_visible(True)
        assert not dlg.scan_view.isHidden() and not dlg.scan_title.isHidden()
        _spin(styled_qapp, motion.DUR_ROW_RESIZE + 150)
        dlg._set_scan_visible(False)
        assert not dlg.scan_view.isHidden()
        _spin(styled_qapp, motion.DUR_ROW_SHRINK + 150)
        assert dlg.scan_view.isHidden() and dlg.scan_title.isHidden() and dlg._scan_pane.isHidden()
    finally:
        dlg.deleteLater()


def test_07_empty_screen_fades_into_content(styled_qapp, motion_on):
    from aoi_verification.app.ui.widgets.tool_open_save import EmptyOpen
    host = QWidget()
    QVBoxLayout(host).addWidget(QLabel("내용", host))
    host.resize(600, 400)
    host.show()
    empty = EmptyOpen(host, "열기", lambda: None)
    empty.set_empty(True)
    _spin(styled_qapp, 30)
    try:
        empty.set_empty(False)
        assert empty.isHidden() and len(_ghosts(host)) == 1   # 덮개는 바로 내리고 사본만 흐린다
        _spin(styled_qapp, motion.DUR_PAGE_ENTER + 150)
        styled_qapp.sendPostedEvents(None, 52)
        assert _ghosts(host) == []
        empty.set_empty(False)                                # 이미 내려가 있으면 아무것도 안 한다
        assert _ghosts(host) == []
    finally:
        host.deleteLater()


def test_08_expand_view_grows_from_the_tile_and_fades_back(styled_qapp, motion_on, calls):
    from aoi_verification.app.ui.pages import match_page as mp
    page = mp.MatchPage()
    page.resize(1280, 800)
    page.show()
    _spin(styled_qapp, 30)
    try:
        page._right_stack.setCurrentIndex(1)
        _spin(styled_qapp, 20)
        page._grow_expand_view(QRect(40, 60, 120, 90))
        assert page._expand_view.graphicsEffect() is not None
        _spin(styled_qapp, motion.DUR_MORPH + 150)
        assert page._expand_view.graphicsEffect() is None
        page._grow_expand_view(None)                          # 자리를 모르면 움직이지 않는다
        assert page._expand_view.graphicsEffect() is None
        page._exit_expand_view()
        assert page._right_stack.currentIndex() == 0
        assert [(w is page._right_stack, k.get("duration")) for w, k in calls["swap"]] == \
            [(True, motion.DUR_SHEET_CLOSE)]
    finally:
        page.deleteLater()


def test_09_zone_view_switch_swaps_over(styled_qapp, calls):
    from aoi_verification.app.ui.widgets.zone_origin_dialog import ZoneOriginDialog
    dlg = ZoneOriginDialog()
    try:
        dlg.set_view("table")
        assert dlg._view == "table" and [w is dlg.grid_scroll for w, _k in calls["swap"]] == [True]
        dlg.set_view("table")                                 # 같은 보기 — 아무 일도 없다
        assert len(calls["swap"]) == 1
        dlg.set_view("tiles")
        assert calls["swap"][1][0] is dlg.table
    finally:
        dlg.deleteLater()


def test_10_splash_fades_before_it_closes(styled_qapp, motion_on):
    from PyQt6.QtGui import QPixmap
    from aoi_verification.app.ui.widgets.startup_splash import StartupSplash
    logo = QPixmap(64, 64)
    logo.fill()
    splash, window = StartupSplash(logo), QWidget()
    splash.show()
    window.show()
    _spin(styled_qapp, 30)
    try:
        splash.finish(window)
        assert splash.isVisible()                             # 툭 닫히지 않는다
        _spin(styled_qapp, motion.DUR_SPLASH_OUT + 150)
        assert not splash.isVisible()
    finally:
        splash.deleteLater()
        window.deleteLater()


def test_11_slot_search_swaps_over_quickly(styled_qapp, calls):
    from aoi_verification.app.ui.widgets.slot_select_dialog import SlotSelectDialog
    dlg = SlotSelectDialog([f"S{i:02d}" for i in range(1, 13)])
    try:
        dlg._on_search("1")
        assert dlg._visible == ["S01", "S10", "S11", "S12"]
        assert [(w is dlg._scroll, k.get("duration")) for w, k in calls["swap"]] == [(True, motion.DUR_FADE_OUT)]
    finally:
        dlg.deleteLater()


def test_12_collapsing_row_fades_its_tiles(styled_qapp, motion_on, monkeypatch):
    from aoi_verification.app.models.result import MatchResult
    from aoi_verification.app.models.slot import ImageItem
    from aoi_verification.app.ui.pages import match_review_page as mrp
    runners = [(ImageItem(slot="S1", path=Path(f"/tmp/c{i}.jpg"), side="val"), 0.8 - i * 0.01)
               for i in range(20)]
    row = mrp._MatchRow(MatchResult(slot="S1", ref_path=Path("/tmp/r.jpg"),
                                    val_path=Path("/tmp/v.jpg"), score=0.9), runners_up=runners)
    row.resize(1200, 400)
    row.show()
    _spin(styled_qapp, 30)
    try:
        row._on_more()
        _spin(styled_qapp, motion.DUR_ROW_RESIZE + 250)
        shown = [t for t in row._runner_tiles if not t.isHidden()]
        faded = []
        monkeypatch.setattr(motion, "crossfade_over", lambda w, pm, **k: faded.append((w, k.get("duration"))))
        row._on_less()
        gone = [t for t in shown if t.isHidden()]
        assert gone and [w for w, _d in faded] == gone        # 사라진 칸마다 옛 모습을 흐린다
        assert {d for _w, d in faded} == {motion.DUR_FADE_OUT}
    finally:
        row.deleteLater()


def test_14_option_tiles_crossfade_and_checkbox_pops(styled_qapp, motion_on, monkeypatch):
    from aoi_verification.app.ui.widgets.check_box import CheckBox
    from aoi_verification.app.ui.widgets.option_group import OptionGroup
    host = QWidget()
    lay = QVBoxLayout(host)
    group = OptionGroup([("a", "기본 모드"), ("b", "고효율 모드")], current="a", parent=host)
    box = CheckBox("Wafer Map 시트 넣기", host)
    lay.addWidget(group)
    lay.addWidget(box)
    host.resize(600, 300)
    host.show()
    _spin(styled_qapp, 50)
    try:
        faded = []
        real = motion.crossfade_over
        monkeypatch.setattr(motion, "crossfade_over", lambda w, pm, **k: faded.append((w, k.get("duration"))))
        group._buttons["b"].click()
        assert {w for w, _d in faded} == {group._buttons["a"], group._buttons["b"]}
        assert {d for _w, d in faded} == {motion.DUR_TILE_TOGGLE}
        monkeypatch.setattr(motion, "crossfade_over", real)

        box.setChecked(True)                                  # 코드가 바꾸면 움직이지 않는다
        assert _ghosts(host) == []
        box.setChecked(False)
        box.click()                                           # 켜짐 — 옛 모습 덮개 + 커지는 새 모습
        assert box.isChecked() and len(_ghosts(host)) == 2
        _spin(styled_qapp, motion.DUR_CHECK_POP + 150)
        styled_qapp.sendPostedEvents(None, 52)
        assert _ghosts(host) == []
        box.click()                                           # 꺼짐 — 옛 모습이 줄며 사라진다
        assert not box.isChecked() and len(_ghosts(host)) == 1
        _spin(styled_qapp, motion.DUR_CHECK_OUT + 150)
        styled_qapp.sendPostedEvents(None, 52)
        assert _ghosts(host) == []
    finally:
        host.deleteLater()
