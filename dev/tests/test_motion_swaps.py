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
    ("widgets.threshold_preview_dialog", "ThresholdPreviewDialog", "_swap"),
]


@pytest.mark.parametrize("module, cls, name", PLACES)
def test_place_crossfades(module, cls, name):
    owner = getattr(importlib.import_module("aoi_verification.app.ui." + module), cls)
    assert "motion.swap_over(" in inspect.getsource(getattr(owner, name))


@pytest.mark.parametrize("name", ["_set_tab", "_set_zone", "set_sort", "set_mode"])
def test_overkill_switches_use_swap(name):
    from aoi_verification.app.ui.widgets.threshold_preview_dialog import ThresholdPreviewDialog
    assert "self._swap(" in inspect.getsource(getattr(ThresholdPreviewDialog, name))
