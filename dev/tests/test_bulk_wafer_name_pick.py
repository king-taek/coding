"""여러 장 고르기 — 웨이퍼 이름을 눌러 통째로(현택님 2026-12-31, Defect 추출 A안).

규칙: 이름을 누르면 그 웨이퍼 전부, 다 골라진 채 다시 누르면 그 웨이퍼 전부 풀린다(먼저 한 장씩 골라 둔 것까지).
일부만 골라졌으면 누를 때 전부.  Shift 로 같은 웨이퍼 안의 두 장 사이.  후보 선별 · 추출 · 제외한 사진 보기가 같은 창이다.
"""
from __future__ import annotations

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from pathlib import Path

import pytest

pytest.importorskip("PyQt6.QtWidgets")

from PyQt6.QtCore import QPoint, Qt                              # noqa: E402
from PyQt6.QtTest import QTest                                   # noqa: E402
from PyQt6.QtWidgets import QApplication                         # noqa: E402

from aoi_verification.app import i18n                            # noqa: E402
from aoi_verification.app.models.slot import ImageItem           # noqa: E402
from aoi_verification.app.ui.widgets import bulk_select_dialog as bsd   # noqa: E402

_ON, _SOME, _OFF = (Qt.CheckState.Checked, Qt.CheckState.PartiallyChecked, Qt.CheckState.Unchecked)


def _items(slot: str, n: int) -> list[ImageItem]:
    return [ImageItem(slot=slot, path=Path(f"/tmp/{slot}_{i:04d}.jpg"), side="ref") for i in range(n)]


def _open(app, data, *, w: int = 1100, h: int = 700):
    dlg = bsd.BulkSelectDialog("t", data, actions=[("x", "X", "primary")])
    dlg.resize(w, h)
    dlg.show()
    for _ in range(4):
        QApplication.processEvents()
    return dlg


@pytest.fixture
def two(styled_qapp):
    data = {"W1": _items("W1", 5), "W2": _items("W2", 12)}
    dlg = _open(styled_qapp, data)
    yield dlg, data
    dlg.hide()
    dlg.deleteLater()


def _press_name(dlg, slot: str) -> None:
    head = dlg._heads[slot]
    # 줄 오른쪽 끝 — 체크 칸이나 글자가 아니라 줄 전체가 눌려야 한다.
    QTest.mouseClick(head, Qt.MouseButton.LeftButton, pos=QPoint(head.width() - 6, head.height() // 2))


def _press_tile(dlg, item, *, shift: bool = False) -> None:
    mod = Qt.KeyboardModifier.ShiftModifier if shift else Qt.KeyboardModifier.NoModifier
    QTest.mouseClick(dlg._tiles_by_key[item.key], Qt.MouseButton.LeftButton, mod)


def _picked(dlg, slot: str) -> list[int]:
    return [i for i, it in enumerate(dlg._by_slot[slot]) if it.key in dlg._selected_keys]


def _head(dlg, slot: str):
    head = dlg._heads[slot]
    return head.check.checkState(), head.count.text()


def test_name_picks_the_whole_wafer_and_nothing_else(two):
    dlg, data = two
    _press_name(dlg, "W2")
    assert _picked(dlg, "W2") == list(range(12)) and _picked(dlg, "W1") == []
    assert _head(dlg, "W2") == (_ON, i18n.KO.BULK_GROUP_COUNT_FMT.format(n=12, total=12))
    assert _head(dlg, "W1") == (_OFF, i18n.KO.BULK_GROUP_COUNT_FMT.format(n=0, total=5))
    assert all(dlg._tiles_by_key[it.key]._selected for it in data["W2"])
    assert dlg._summary_label.text() == i18n.KO.BULK_SELECT_SUMMARY_FMT.format(n=12)


def test_pressing_a_full_name_again_clears_even_the_ones_picked_before(two):
    """현택님: '웨이퍼 통째로 선택했다가 취소하면 전부 취소되도록' — 누르기 전 상태로 돌아가지 않는다."""
    dlg, data = two
    for i in (1, 4):
        _press_tile(dlg, data["W2"][i])
    _press_tile(dlg, data["W1"][0])                 # 다른 웨이퍼의 고른 것은 그대로여야 한다
    _press_name(dlg, "W2")
    assert _picked(dlg, "W2") == list(range(12)), "일부만 골라졌으면 이름을 누를 때 전부 골라진다"
    _press_name(dlg, "W2")
    assert _picked(dlg, "W2") == [], "먼저 한 장씩 골라 둔 것까지 전부 풀려야 한다"
    assert _picked(dlg, "W1") == [0]
    assert _head(dlg, "W2")[0] == _OFF


def test_partly_picked_wafer_shows_a_dash_and_the_count(two):
    dlg, data = two
    for i in range(3):
        _press_tile(dlg, data["W2"][i])
    assert _head(dlg, "W2") == (_SOME, i18n.KO.BULK_GROUP_COUNT_FMT.format(n=3, total=12))
    _press_name(dlg, "W2")
    _press_tile(dlg, data["W2"][5])                 # 다 고른 뒤 한 장을 빼면 가로줄
    assert _head(dlg, "W2") == (_SOME, i18n.KO.BULK_GROUP_COUNT_FMT.format(n=11, total=12))


def test_shift_picks_everything_between_two_photos(two):
    dlg, data = two
    _press_tile(dlg, data["W2"][2])
    _press_tile(dlg, data["W2"][10], shift=True)
    assert _picked(dlg, "W2") == list(range(2, 11))
    # 거꾸로도, 이미 고른 장이 섞여 있어도 사이는 전부 '고름' 이다.
    _press_name(dlg, "W2")
    _press_name(dlg, "W2")
    _press_tile(dlg, data["W2"][6])
    _press_tile(dlg, data["W2"][8])
    _press_tile(dlg, data["W2"][6], shift=True)
    assert _picked(dlg, "W2") == [6, 7, 8]


def test_shift_never_crosses_the_wafer(two):
    dlg, data = two
    _press_tile(dlg, data["W1"][1])
    _press_tile(dlg, data["W2"][3], shift=True)
    assert _picked(dlg, "W1") == [1] and _picked(dlg, "W2") == [3], "Shift 는 같은 웨이퍼 안에서만 잇는다"


def test_other_pages_of_the_same_wafer_are_counted_and_picked(styled_qapp):
    """1,000장이 넘어 쪽을 나눠도 이름은 다른 쪽의 같은 웨이퍼 사진까지 말하고 고른다."""
    data = {"W1": _items("W1", 150), "W2": _items("W2", 900)}      # W2 는 1쪽 50장 · 나머지는 뒤쪽
    dlg = _open(styled_qapp, data)
    try:
        assert dlg._paginated and "W2" in dlg._heads
        assert _head(dlg, "W2")[1] == i18n.KO.BULK_GROUP_COUNT_FMT.format(n=0, total=900)
        _press_name(dlg, "W2")
        assert len(dlg._selected_keys) == 900
        assert dlg._summary_label.text() == i18n.KO.BULK_SELECT_SUMMARY_OFFPAGE_FMT.format(n=900, m=850)
        dlg._go_page(2)
        assert _head(dlg, "W2")[0] == _ON
        first = dlg._page_slice()[0][1]
        _press_tile(dlg, first)
        dlg._go_page(0)
        assert _head(dlg, "W2") == (_SOME, i18n.KO.BULK_GROUP_COUNT_FMT.format(n=899, total=900))
        _press_name(dlg, "W2")                      # 일부 → 전부(다른 쪽에서 뺀 장까지)
        _press_name(dlg, "W2")
        assert len(dlg._selected_keys) == 0, "다른 쪽에 있는 장까지 풀려야 한다"
    finally:
        dlg.hide()
        dlg.deleteLater()


def test_all_and_none_buttons_and_dragging_move_the_name_box(two):
    dlg, _data = two
    dlg.btn_select_all.click()
    assert _head(dlg, "W1")[0] == _head(dlg, "W2")[0] == _ON
    dlg.btn_clear.click()
    assert _head(dlg, "W1")[0] == _head(dlg, "W2")[0] == _OFF
    from PyQt6.QtCore import QRect
    dlg._select_in_rect(QRect(0, 0, dlg.width(), 60))
    assert _head(dlg, "W1")[0] in (_ON, _SOME)


def test_name_line_is_as_wide_as_the_photo_rows_and_keyboard_can_use_it(two):
    dlg, data = two
    head, grid = dlg._heads["W2"], dlg._tiles_by_key[data["W2"][0].key]
    row = [dlg._tiles_by_key[it.key] for it in data["W2"][:5]]
    right = max(t.mapTo(dlg, QPoint(t.width(), 0)).x() for t in row if t.y() == grid.y())
    assert head.mapTo(dlg, QPoint(0, 0)).x() == grid.mapTo(dlg, QPoint(0, 0)).x(), "이름 줄이 사진과 왼쪽이 안 맞는다"
    assert head.mapTo(dlg, QPoint(head.width(), 0)).x() == right, "이름 줄 바탕이 사진 줄 폭과 다르다"
    head.check.setFocus()
    QTest.keyClick(head.check, Qt.Key.Key_Space)
    assert _picked(dlg, "W2") == list(range(12))


def test_z_in_the_window_takes_back_the_last_pick_as_one(two):
    """통째로 고르거나 뺀 뒤의 Z 는 한 번에 — 잘못 누른 이름이 골라 둔 것을 잃게 하지 않는다."""
    dlg, data = two
    _press_tile(dlg, data["W2"][1])
    _press_tile(dlg, data["W2"][4])
    _press_name(dlg, "W2")
    QTest.keyClick(dlg, Qt.Key.Key_Z)
    assert _picked(dlg, "W2") == [1, 4]
    _press_name(dlg, "W2")
    _press_name(dlg, "W2")
    QTest.keyClick(dlg, Qt.Key.Key_Z)
    assert _picked(dlg, "W2") == list(range(12)) and _head(dlg, "W2")[0] == _ON
    assert all(dlg._tiles_by_key[it.key]._selected for it in data["W2"])


def test_chosen_photos_leave_in_the_order_they_are_shown(two):
    """통째로 옮긴 사진이 뒤섞여 들어가면 오른쪽 칸 · 엑셀 순서가 실행마다 달라진다."""
    dlg, data = two
    got = []
    dlg.selection_action.connect(lambda _a, items: got.append(items))
    _press_name(dlg, "W2")
    _press_tile(dlg, data["W1"][3])
    dlg._fire("x")
    assert got == [[data["W1"][3], *data["W2"]]]
