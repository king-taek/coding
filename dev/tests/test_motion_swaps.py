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
    ("widgets.zone_origin_dialog", "ZoneOriginDialog", "toggle_params"),
    ("widgets.zone_origin_dialog", "ZoneOriginDialog", "_remove_roots"),
    ("widgets.zone_origin_dialog", "ZoneOriginDialog", "open_item"),
    ("widgets.zone_origin_dialog", "ZoneOriginDialog", "toggle_lot"),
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
