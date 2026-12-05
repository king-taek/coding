"""고른 사진 표시는 한 모양 — '강조색 2px 테두리 + 옅은 배경 · 모서리 8' (E1a, 현택님 2026-11-24).

C8(사용자 결정 2026-12-05): 고른 사진 타일 다섯 곳이 ``style.qss`` 의
``QFrame[role="card-soft"][picked="true"]`` 규칙 **하나**를 쓴다(`theme.set_picked`).
예전엔 다중 선택 · 실패 검토 후보 · 좌표 보정 세 곳이 같은 글자를 인스턴스 스타일로 각자 걸어
1단계 인라인 선택 · 크게 보기 창(QSS)과 모서리 1px · 면 투명도가 갈라졌고, 전체 선택 때
수백 장마다 스타일을 다시 계산했다.  슬롯 짝짓기 사진 목록은 QListWidget 항목이라 따로 칠하되
같은 값을 쓴다.  Overkill · 어느 Zone 타일의 링만 모양(E1b · E1c 'B')은 의도라 여기서 보지 않는다.
"""
from __future__ import annotations

import re
from pathlib import Path

import pytest

pytest.importorskip("PyQt6.QtWidgets")

from aoi_verification.app.models.slot import ImageItem                          # noqa: E402
from aoi_verification.app.ui import theme                                       # noqa: E402
from aoi_verification.app.ui.widgets.bulk_select_dialog import _SelectTile       # noqa: E402
from aoi_verification.app.ui.widgets.coord_calibration_dialog import _PhotoTile  # noqa: E402
from aoi_verification.app.ui.widgets.slot_mapping_dialog import _list_sel_qss    # noqa: E402
from aoi_verification.app.ui.widgets.thumb_grid import ThumbEntry, _ThumbTile    # noqa: E402
from aoi_verification.app.ui.widgets.unmatched_review_dialog import _CandidateTile  # noqa: E402
from aoi_verification.app.ui.widgets.zoom_window import _MidTile                 # noqa: E402

_QSS = Path(theme.__file__).with_name("style.qss")


def _picked_rule() -> str:
    out = theme.render_qss(_QSS.read_text(encoding="utf-8"))
    m = re.search(r'QFrame\[role="card-soft"\]\[picked="true"\]\s*\{[^}]*\}', out)
    assert m, "고른 사진 규칙이 style.qss 에 없다"
    return m.group(0)


def test_one_qss_rule_has_the_e1a_look():
    rule = _picked_rule()
    assert f"2px solid {theme.ACCENT}" in rule
    assert "border-radius: 8px" in rule
    # 면은 불투명 — card-soft 의 면($panel)을 반투명으로 덮으면 뒤가 비친다.  값은 E1a 의 옅은
    # 틴트(ACCENT_TINT_SOFT, 알파 20)를 면 위에 얹은 색이다.
    assert theme.TOKENS["card_selected_bg"] in rule
    assert theme.TOKENS["card_selected_bg"] == theme._mix(theme.PANEL, theme.ACCENT, 20 / 255)
    assert theme.ACCENT_TINT_SOFT.replace(" ", "").endswith(",20)")


def test_slot_list_uses_the_same_values():
    qss = _list_sel_qss()
    sel = qss.split(":selected", 1)[1]
    for part in (f"2px solid {theme.ACCENT}", f"background: {theme.ACCENT_TINT_SOFT}"):
        assert part in sel, f"{part!r} 가 없다: {sel}"
    assert "8px" in qss
    assert theme.FOCUS not in sel or theme.FOCUS == theme.ACCENT


def _tiles():
    it = ImageItem(slot="A", path=Path("/tmp/x.png"), side="val")
    thumb = _ThumbTile(ThumbEntry(it), inline_select=True, tile_px=100)
    mid = _MidTile(it)
    bulk = _SelectTile(it, tile_px=100)
    cand = _CandidateTile(it, 0.5, size=100)
    cal = _PhotoTile("k", Path("/tmp/x.png"), 100)
    return [
        ("1단계 인라인 선택", thumb, thumb.set_inline_selected),
        ("크게 보기 창 사진 목록", mid, mid.set_selected),
        ("다중 선택", bulk, bulk.set_selected),
        ("실패 검토 후보", cand, cand.set_selected),
        ("좌표 보정", cal, cal.set_selected),
    ]


def test_every_picked_tile_uses_the_rule_not_an_instance_style(styled_qapp):
    for name, tile, select in _tiles():
        try:
            assert tile.property("role") == "card-soft", name
            select(True)
            assert tile.property("picked") == "true", name
            assert tile.styleSheet() == "", f"{name}: 인스턴스 스타일을 다시 건다"
            select(False)
            assert tile.property("picked") == "false", name
            assert tile.styleSheet() == "", name
        finally:
            tile.deleteLater()
