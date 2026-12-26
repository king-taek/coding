"""통째로 갈리는 자리는 옛 모습의 사본을 얹어 흐린다(`motion.swap_over`) — 전 조작을 녹화해 '툭' 이던 곳."""
import importlib
import inspect

import pytest

pytest.importorskip("PyQt6.QtWidgets")

PLACES = [
    ("pages.setup_page", "SetupPage", "show_page"),
    ("pages.select_page", "SelectPage", "_undo"),
    ("pages.match_review_page", "MatchReviewPage", "_on_toggle"),
    ("widgets.image_info_dialog", "ImageInfoDialog", "_on_info_done"),
    ("widgets.gl_viewer_dialog", "GlViewerDialog", "show_view"),
    ("widgets.zone_origin_dialog", "ZoneOriginDialog", "set_sort"),
    ("widgets.zone_origin_dialog", "ZoneOriginDialog", "_swap_side"),
    ("widgets.zone_origin_dialog", "ZoneOriginDialog", "_remove_roots"),
    ("widgets.zone_origin_dialog", "ZoneOriginDialog", "open_item"),
    ("widgets.time_machine_dialog", "TimeMachineDialog", "_show"),
    ("widgets.threshold_preview_dialog", "ThresholdPreviewDialog", "_swap"),
    ("widgets.threshold_preview_dialog", "ThresholdPreviewDialog", "toggle_lot_open"),
    ("widgets.threshold_preview_dialog", "ThresholdPreviewDialog", "toggle_lot_sort"),
]


@pytest.mark.parametrize("module, cls, name", PLACES)
def test_place_crossfades(module, cls, name):
    owner = getattr(importlib.import_module("aoi_verification.app.ui." + module), cls)
    assert "motion.swap_over(" in inspect.getsource(getattr(owner, name))


@pytest.mark.parametrize("name", ["_set_tab", "_set_zone", "set_sort", "set_mode", "reset", "undo_mark", "_on_pick_computed"])
def test_overkill_switches_use_swap(name):
    from aoi_verification.app.ui.widgets.threshold_preview_dialog import ThresholdPreviewDialog
    assert "self._swap(" in inspect.getsource(getattr(ThresholdPreviewDialog, name))


def test_ghost_over_a_scroll_area_keeps_painting(styled_qapp, monkeypatch):
    """스크롤 영역 위에 얹은 사본도 옅어지는 동안 다시 그려진다 — 부모만 갱신하면 불투명한 viewport 에 가려 멈춰 있었다."""
    from PyQt6.QtTest import QTest
    from PyQt6.QtWidgets import QLabel, QScrollArea, QVBoxLayout, QWidget

    from aoi_verification.app.ui import motion

    monkeypatch.setattr(motion, "enabled", lambda: True)
    seen, draw = [], motion._OffsetFade.draw
    monkeypatch.setattr(motion._OffsetFade, "draw", lambda self, p: (seen.append(self._progress), draw(self, p))[1])
    host = QWidget()
    area = QScrollArea(host)
    area.setWidgetResizable(True)
    area.setWidget(QLabel("내용"))
    QVBoxLayout(host).addWidget(area)
    host.resize(300, 200)
    host.show()
    QTest.qWaitForWindowExposed(host)
    motion.swap_over(area.viewport(), lambda: None, duration=200)
    QTest.qWait(350)
    host.close()
    assert len({round(p, 3) for p in seen if 0 < p < 1}) >= 3


def test_nothing_is_painted_before_the_copy_is_in_place(styled_qapp, monkeypatch):
    """바꾸는 도중에는 칠하지 않는다 — `QProgressBar.setValue` 가 그 자리에서 창을 칠해, 새 사진이 한 순간
    먼저 보였다가 옛 사진으로 돌아간 뒤 옅어졌다(선별 [되돌리기], 녹화로 확인)."""
    from PyQt6.QtCore import QEvent, QObject
    from PyQt6.QtTest import QTest
    from PyQt6.QtWidgets import QLabel, QProgressBar, QVBoxLayout, QWidget

    from aoi_verification.app.ui import motion

    monkeypatch.setattr(motion, "enabled", lambda: True)
    host = QWidget()
    photo, bar = QLabel("옛 사진", host), QProgressBar(host)
    box = QVBoxLayout(host)
    box.addWidget(photo)
    box.addWidget(bar)
    host.resize(300, 200)
    host.show()
    QTest.qWaitForWindowExposed(host)
    QTest.qWait(50)
    bare = []

    class Painted(QObject):
        def eventFilter(self, _o, e):
            if e.type() == QEvent.Type.Paint and photo.text() == "새 사진":
                bare.append(not any(w.graphicsEffect() for w in host.findChildren(QLabel)))
            return False

    spy = Painted()
    photo.installEventFilter(spy)
    motion.swap_over(photo, lambda: (photo.setText("새 사진"), bar.setValue(50)), duration=100)
    QTest.qWait(30)
    photo.removeEventFilter(spy)
    host.close()
    assert bare and not any(bare)
    assert host.updatesEnabled()


def test_nothing_to_snapshot_gives_an_empty_picture(styled_qapp, monkeypatch):
    """높이 0 인 위젯을 찍으라면 Qt 는 창 전체를 빈 그림에 그린다 — 그때 다른 위젯이 흐려지는 중이면 앱이 죽었다
    (Overkill 에서 띠가 펼쳐지기 전에 방향키를 연달아 누를 때).  창 칠하기를 멈춘 동안에는 회색 판만 찍힌다."""
    from PyQt6.QtWidgets import QGraphicsOpacityEffect, QLabel, QWidget

    from aoi_verification.app.ui import motion

    host = QWidget()
    host.resize(300, 200)
    flat, fading = QLabel("띠", host), QLabel("사진", host)
    flat.setGeometry(20, 20, 100, 0)
    fading.setGeometry(20, 60, 100, 40)
    fading.setGraphicsEffect(QGraphicsOpacityEffect(fading))
    host.show()
    styled_qapp.processEvents()
    assert motion.grab_in_place(flat).isNull()
    assert not motion.grab_in_place(fading).isNull()
    host.setUpdatesEnabled(False)
    assert motion.grab_in_place(fading).isNull()
    host.setUpdatesEnabled(True)
    host.close()


def test_undo_side_lists_are_ready_before_the_first_paint(styled_qapp, monkeypatch, isolated_cache):
    """[되돌리기] 가 돌아온 그 자리에서 양옆 목록은 다 보이고 제 높이다 — 새 칸의 show 가 다음 이벤트로
    밀려, 사본을 얹은 첫 프레임에 목록이 납작하게 겹쳐 칠해졌다."""
    from pathlib import Path

    from PyQt6.QtCore import QCoreApplication
    from PyQt6.QtTest import QTest

    from aoi_verification.app.models.slot import ImageItem
    from aoi_verification.app.ui import motion
    from aoi_verification.app.ui.pages.select_page import SelectPage

    monkeypatch.setattr(motion, "enabled", lambda: True)
    page = SelectPage()
    page.resize(1200, 700)
    page.show()
    page.load_state(queue=[ImageItem(s, Path(f"/tmp/{s}_{i}.jpg"), "ref")
                           for s in ("S1", "S2") for i in range(4)])
    for _ in range(3):
        page._decide("verify")
    QTest.qWait(400)
    page._undo()
    for panel in (page.left_panel, page.right_panel):
        assert panel._sections
        for sec in panel._sections.values():
            assert sec.isVisible()
            assert sec.height() == sec.sizeHint().height()
        host = panel._host_layout.parentWidget()
        live = [w for w in host.children() if hasattr(w, "grid") and w.isVisible()]
        assert len(live) == len(panel._sections)          # 지운 옛 묶음이 밑에 남아 칠해지지 않는다
    QCoreApplication.processEvents()
    page.close()


def test_second_height_move_does_not_jump_to_the_end_first(styled_qapp, monkeypatch):
    """펼쳤던 것을 접을 때 — 다 끝난 애니메이션의 끝값을 바꾸면 그 자리에서 새 끝값(0)이 한 번 나가, 아랫줄이
    먼저 올라붙은 채 옛 줄이 그 위에 칠해졌다(Zone 조건 줄 끄기 · Overkill 값 띠 닫기의 첫 프레임)."""
    from PyQt6.QtTest import QTest
    from PyQt6.QtWidgets import QWidget

    from aoi_verification.app.ui import motion

    monkeypatch.setattr(motion, "enabled", lambda: True)
    w, ticks = QWidget(), []
    motion.animate_height(w, 0, 100, duration=30, on_tick=ticks.append)
    QTest.qWait(150)
    assert ticks and ticks[-1] == 100
    ticks.clear()
    motion.animate_height(w, 100, 0, duration=200, on_tick=ticks.append)
    assert 0 not in ticks and w.maximumHeight() == 100
    QTest.qWait(350)
    assert ticks[-1] == 0
