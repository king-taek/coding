"""결과 화면 오른쪽 '매치 없음' 사진 카드 — 좁아지면 열이 줄고, 숨어 있으면 만들지 않는다."""
from __future__ import annotations

from pathlib import Path

import pytest

pytest.importorskip("PyQt6.QtWidgets")


def _result(sides: str, slot: str = "W7548304XYG4"):
    from aoi_verification.app.models.result import FinalResult, MissEntry
    return FinalResult(mode="single", ref_machine="17", val_machine="18", matches=[],
                       unmatched_refs=[MissEntry(slot=slot, side={"r": "ref", "v": "val"}[c],
                                                 path=Path(f"/x/{slot}/p{i}.jpeg"))
                                       for i, c in enumerate(sides)], slot_images={})


@pytest.fixture
def page(styled_qapp):
    from aoi_verification.app.ui.pages.result_page import ResultPage
    p = ResultPage()
    p.resize(1728, 900)
    p.show()
    styled_qapp.processEvents()
    yield p
    p.close()
    p.deleteLater()


def _settle(app):
    for _ in range(6):
        app.processEvents()


def test_columns_follow_the_window(styled_qapp, page):
    page.show_result(_result("r" * 10), None)
    _settle(styled_qapp)
    wide = page._miss_grid._active_cols
    page.resize(1280, 800)
    _settle(styled_qapp)
    assert page._miss_card.isVisible() and 1 <= page._miss_grid._active_cols < wide
    assert page._miss_grid.width() <= page._miss_grid.parentWidget().width()      # 오른쪽 열이 잘리지 않는다


def test_hidden_card_builds_no_tiles(styled_qapp, page):
    page.resize(1100, 700)
    _settle(styled_qapp)
    page.show_result(_result("r" * 10), None)
    _settle(styled_qapp)
    assert not page._miss_card.isVisible() and page._miss_grid._tiles == []
    page.resize(1728, 900)
    _settle(styled_qapp)
    assert page._miss_card.isVisible() and len(page._miss_grid._tiles) == 10


def test_two_way_result_says_which_side(styled_qapp, page):
    page.show_result(_result("rrv"), None)
    _settle(styled_qapp)
    assert [t._cap_text for t in page._miss_grid._tiles] == \
        ["기준 · W7548304XYG4", "기준 · W7548304XYG4", "검증 · W7548304XYG4"]
    assert "p2.jpeg" in page._miss_grid._tiles[2]._cap.toolTip()
    page.show_result(_result("rr"), None)
    _settle(styled_qapp)
    assert {t._cap_text for t in page._miss_grid._tiles} == {"W7548304XYG4"}


def test_hundreds_of_photos_are_capped_with_plus_n(styled_qapp, page, monkeypatch):
    from aoi_verification.app.ui.pages import result_page as rp
    from aoi_verification.app.ui.widgets.thumb_grid import _PlusTile
    opened = []
    monkeypatch.setattr(rp.ResultPage, "_on_review_unmatched", lambda self: opened.append(1))
    p = rp.ResultPage()
    p.resize(1728, 900)
    p.show()
    p.show_result(_result("r" * (rp._MISS_MAX + 40)), None)
    _settle(styled_qapp)
    assert len(p._miss_grid._tiles) == rp._MISS_MAX
    assert f"{rp._MISS_MAX + 40}" in p._miss_title.text()       # 제목은 전체 장수
    plus = p._miss_grid.findChild(_PlusTile)
    assert "40" in plus.findChild(rp.QLabel).text()
    plus.clicked.emit()
    assert opened == [1]
    p.close()
    p.deleteLater()
