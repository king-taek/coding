"""Stage 1 일괄 처리도 되돌리기(Z) 에 기록되어야 한다 (U-02).

배경(실제 사고): U-02 로 왼쪽 패널의 타일 클릭 → `[선택 N 장 검증/제외]` 를 살리면서
액션 자체는 `_on_batch_action` 에 이어 붙였는데, 그 경로가 **`_state.history` 에
아무것도 남기지 않았다.**  `_decide`(가운데에서 한 장씩)만 기록을 남긴다.

그래서 `Z` 를 누르면 방금 일괄 처리한 사진이 돌아오는 대신 **그 이전의 한 장짜리
결정이 대신 취소**됐다 — 사용자가 손대지도 않은 사진이 조용히 큐로 되돌아온다.
실측: 단건 '검증' 1건 → 3장 일괄 제외 → `Z` 1회 →
``excluded 3 그대로 / targets 1 → 0``.

되돌릴 수 없는 것보다 **엉뚱한 것이 되돌아가는 것**이 나쁘다.  사용자는 방금 보낸
3장이 돌아왔다고 믿고 넘어가는데, 실제로는 다른 사진의 결정이 사라져 있다.

기록 단위: 가운데에서 한 장씩 정한 것은 한 장에 1건(`Z` = 직전 한 장), **여러 장을 한 번에 옮긴 것은
1건**이라 `Z` 한 번에 모두 있던 자리로 돌아온다(현택님 2026-12-31 '통째로 옮긴 것은 Z 한 번에' —
그 전에는 장당 1건이라 54장이면 Z 를 54번 눌러야 했다).
"""
from __future__ import annotations

from pathlib import Path

import pytest

pytest.importorskip("PyQt6.QtWidgets")

from aoi_verification.app.ui.pages.select_page import SelectPage   # noqa: E402


def _page(styled_qapp, tmp_path: Path, n: int = 6):
    from aoi_verification.app.models.slot import ImageItem

    page = SelectPage()
    items = []
    for i in range(n):
        p = tmp_path / f"s1_{i}.jpg"
        p.write_bytes(b"")
        items.append(ImageItem(slot="S1", path=p, side="ref"))
    page.load_state(list(items))
    # ★ `_decide`·`_undo` 는 `isVisible()` 가드를 갖는다(다른 페이지가 보일 때
    #   →/←/Z 가 여기로 새는 것을 막는 장치).  띄우지 않으면 아무 일도 안 일어나
    #   테스트가 조용히 통과한다.
    page.show()
    styled_qapp.processEvents()
    assert page.isVisible(), "전제가 깨졌다 — 페이지가 보이지 않으면 키 경로가 죽는다"
    return page, items


def _pools(page):
    st = page._state
    return (sum(len(v) for v in st.targets.values()),
            sum(len(v) for v in st.excluded.values()),
            len(st.queue))


def test_batch_exclude_is_undone_by_z(styled_qapp, tmp_path):
    """일괄 제외한 사진이 `Z` 로 큐에 돌아온다."""
    page, items = _page(styled_qapp, tmp_path)
    page._on_batch_action(page.PANEL_LEFT, "batch_exclude", items[:3])
    styled_qapp.processEvents()
    assert _pools(page)[1] == 3, "전제가 깨졌다 — 일괄 제외가 반영되지 않았다"

    page._undo()
    styled_qapp.processEvents()
    t, e, q = _pools(page)
    assert (t, e, q) == (0, 0, 6), f"한 번에 옮긴 3장이 Z 한 번에 모두 돌아와야 한다 — 지금 {(t, e, q)}"
    assert page._state.queue == items, "돌아온 사진이 있던 자리가 아니다"
    page.deleteLater()


def test_z_does_not_undo_an_untouched_earlier_decision(styled_qapp, tmp_path):
    """가장 나쁜 증상 — 일괄 처리 뒤 `Z` 가 **손대지 않은 이전 결정**을 취소한다."""
    page, items = _page(styled_qapp, tmp_path)

    page._current = items[0]                    # 가운데에서 한 장 '검증'
    page._decide("verify")
    styled_qapp.processEvents()
    assert _pools(page)[0] == 1

    page._on_batch_action(page.PANEL_LEFT, "batch_exclude", items[1:4])
    styled_qapp.processEvents()

    page._undo()
    styled_qapp.processEvents()
    t, e, q = _pools(page)
    assert t == 1, (
        "`Z` 가 일괄 처리를 건너뛰고 **이전의 한 장짜리 검증 결정**을 취소했다 — "
        f"사용자가 손대지 않은 사진이 사라진다 (targets {t}, 기대 1)")
    assert e == 0, f"되돌아간 것은 방금 일괄 제외한 사진이어야 한다 (excluded={e})"
    page._undo()
    styled_qapp.processEvents()
    assert _pools(page) == (0, 0, 6), "한 장씩 정한 것은 그다음 Z 로 한 장 돌아온다"
    page.deleteLater()


def test_batch_verify_is_recorded_too(styled_qapp, tmp_path):
    page, items = _page(styled_qapp, tmp_path)
    page._on_batch_action(page.PANEL_LEFT, "batch_verify", items[:2])
    styled_qapp.processEvents()
    assert _pools(page)[0] == 2

    page._undo()
    styled_qapp.processEvents()
    t, e, q = _pools(page)
    assert (t, e, q) == (0, 0, 6), (
        f"일괄 검증 2장이 `Z` 한 번으로 전부 돌아와야 한다 — 지금 {(t, e, q)}")
    page.deleteLater()


def test_history_is_one_entry_per_move(styled_qapp, tmp_path):
    """기록 단위 계약 — 한 번에 옮긴 것은 1건, 고른 것이 한 장뿐이면 한 장짜리 결정과 같은 1건."""
    page, items = _page(styled_qapp, tmp_path)
    page._on_batch_action(page.PANEL_LEFT, "batch_exclude", items[:3])
    page._on_batch_action(page.PANEL_LEFT, "batch_exclude", items[3:4])
    assert len(page._state.history) == 2, page._state.history
    assert page._state.history[0][1].items == items[:3]
    assert page._state.history[1] == ("exclude", items[3])
    page.deleteLater()


def test_right_panel_moves_stay_out_of_history(styled_qapp, tmp_path):
    """오른쪽/제외 패널의 **한 장** 이동은 결정이 아니라 정정이라 기록하지 않는다.

    한 장짜리 기록의 계약은 '풀에서 빼 큐로 되돌린다' 인데, 이미 큐를 떠난 사진을 옮기는
    정정에는 그 되돌림이 성립하지 않는다.  여러 장이면 있던 자리를 함께 기록한다(아래 시험).
    """
    page, items = _page(styled_qapp, tmp_path)
    page._on_batch_action(page.PANEL_LEFT, "batch_verify", items[:2])
    before = len(page._state.history)

    page._on_batch_action(page.PANEL_RIGHT, "to_exclude", items[:1])
    styled_qapp.processEvents()
    assert len(page._state.history) == before, (
        "정정 이동까지 기록하면 `Z` 가 같은 사진을 큐에 두 번 넣는다")
    page.deleteLater()


def test_undo_after_recenter_does_not_queue_the_photo_twice(styled_qapp, tmp_path):
    """[검증] → 오른쪽 칸 [가운데로] → Z: 사진이 큐에 두 번 들어가 같은 사진을 또 판정했다
    (최적화 검토 3, 2026-12-05).  되돌리기는 그 사진을 큐 맨 앞에 **한 번만** 둔다."""
    page, items = _page(styled_qapp, tmp_path, n=3)
    a = items[0]
    page._on_batch_action(page.PANEL_LEFT, "batch_verify", [a])
    page._on_batch_action(page.PANEL_RIGHT, "recenter", [a])
    page._undo()
    styled_qapp.processEvents()
    st = page._state
    assert st.queue.count(a) == 1 and st.queue[0] == a
    assert a not in st.targets.get(a.slot, []) and a not in st.excluded.get(a.slot, [])


def test_undo_after_moving_to_exclude_leaves_one_copy(styled_qapp, tmp_path):
    """[검증] → 오른쪽 칸 [제외로] → Z: 예전엔 큐와 제외 목록 둘 다에 남았다."""
    page, items = _page(styled_qapp, tmp_path, n=3)
    a = items[0]
    page._on_batch_action(page.PANEL_LEFT, "batch_verify", [a])
    page._on_batch_action(page.PANEL_RIGHT, "to_exclude", [a])
    page._undo()
    st = page._state
    assert st.queue.count(a) == 1 and a not in st.excluded.get(a.slot, [])


def test_bulk_action_keeps_order_after_removing_at_once(styled_qapp, tmp_path):
    """전체 선택 뒤 일괄 동작 — 목록에서 한 번에 빼도(최적화 검토 A6) 남는 순서 · 옮겨 간 목록의 순서 ·
    기록이 한 장씩 빼던 때와 같다.  오른쪽 · 아래 칸도 같은 방식이다."""
    page, items = _page(styled_qapp, tmp_path, n=40)
    picked = items[::2]
    page._on_batch_action(page.PANEL_LEFT, "batch_verify", picked)
    st = page._state
    assert st.queue == [x for x in items if x not in set(picked)]
    assert st.targets["S1"] == picked
    assert len(st.history) == 1 and st.history[0][1].items == picked
    back = picked[1::2]
    page._on_batch_action(page.PANEL_RIGHT, "to_exclude", back)
    assert st.targets["S1"] == [x for x in picked if x not in set(back)]
    assert st.excluded["S1"] == back
    page._on_batch_action(page.PANEL_BOTTOM, "recenter", back[:2])
    assert st.excluded["S1"] == back[2:] and st.queue[:2] == [back[1], back[0]]


def test_undo_last_brings_photos_back_to_the_middle(styled_qapp, tmp_path):
    """[계속 고르기](0장으로 끝냈을 때) 는 `undo_last` 로 마지막 결정을 되돌린다 — 통째로 뺀 것이면 전부.

    가운데가 빈 채 선별 화면에 남지 않게 한다(기능 UI 검토 A1)."""
    page, items = _page(styled_qapp, tmp_path, n=2)
    page._on_batch_action(page.PANEL_LEFT, "batch_exclude", items)
    styled_qapp.processEvents()
    assert _pools(page) == (0, 2, 0), "전제가 깨졌다 — 전부 제외되지 않았다"
    page.undo_last()
    styled_qapp.processEvents()
    assert _pools(page) == (0, 0, 2) and page._current is items[0], "가운데가 비어 있다"


# ── 통째로 옮긴 것은 Z 한 번에(현택님 2026-12-31) ─────────────────────────
def _lot(styled_qapp, tmp_path, *waves):
    from aoi_verification.app.models.slot import ImageItem
    items = [ImageItem(slot=s, path=tmp_path / f"{s}_{i:03d}.jpg", side="ref") for s, n in waves for i in range(n)]
    page = SelectPage()
    page.resize(1280, 800)
    page.load_state(list(items))
    page.show()
    styled_qapp.processEvents()
    return page, items


def test_whole_wafer_comes_back_to_its_place_and_the_middle_photo_stays(styled_qapp, tmp_path):
    """보던 사진은 그대로 두고, 통째로 뺀 웨이퍼만 있던 자리로 — 그 사이 정한 것과 남은 장수도 맞는다."""
    from aoi_verification.app import i18n
    page, items = _lot(styled_qapp, tmp_path, ("W1", 4), ("W2", 54), ("W3", 3))
    w2 = [it for it in items if it.slot == "W2"]
    saved = []
    page.state_changed.connect(lambda: saved.append(_pools(page)))
    page._decide("verify")
    seen = page._current
    before = list(page._state.queue)
    # 창은 고른 순서와 상관없이 넘긴다 — 순서가 달라도 제자리여야 한다.
    page._on_batch_action(page.PANEL_LEFT, "batch_exclude", w2[::-1])
    styled_qapp.processEvents()
    assert page._current is seen and _pools(page) == (1, 54, 6)
    assert page.btn_undo.text() == i18n.KO.BTN_UNDO_MANY_FMT.format(n=54) == "54장 되돌리기 (Z)"
    assert page.progress_count.text().split("/")[0].strip() == "55"
    page._undo()
    styled_qapp.processEvents()
    assert page._current is seen and page._state.queue == before and _pools(page) == (1, 0, 60)
    assert page.btn_undo.text() == i18n.KO.BTN_UNDO
    assert page.progress_count.text().split("/")[0].strip() == "1"
    assert saved == [(1, 0, 60), (1, 54, 6), (1, 0, 60)], "자동 저장이 되돌린 뒤 모습을 받지 못했다"
    page.deleteLater()


def test_undo_button_goes_back_to_one_photo_and_never_pushes_its_neighbours(styled_qapp, tmp_path):
    from aoi_verification.app import i18n
    page, items = _lot(styled_qapp, tmp_path, ("W1", 4), ("W2", 120))
    where = [b.geometry() for b in (page.btn_exclude, page.btn_verify)]
    left = page.btn_undo.x()
    page._on_batch_action(page.PANEL_LEFT, "batch_verify", [it for it in items if it.slot == "W2"])
    for _ in range(3):
        styled_qapp.processEvents()
    assert page.btn_undo.text() == "120장 되돌리기 (Z)"
    assert page.btn_undo.width() >= page.btn_undo.sizeHint().width(), "글자가 잘린다"
    assert [b.geometry() for b in (page.btn_exclude, page.btn_verify)] == where and page.btn_undo.x() == left
    page._decide("exclude")                     # 다음 한 장을 정하면 원래 글로, Z 는 그 한 장만
    assert page.btn_undo.text() == i18n.KO.BTN_UNDO
    page._undo()
    assert _pools(page) == (120, 0, 4) and page.btn_undo.text() == "120장 되돌리기 (Z)"
    page.deleteLater()


@pytest.mark.parametrize("panel,action,start", [
    ("PANEL_BOTTOM", "to_target", "batch_exclude"), ("PANEL_BOTTOM", "recenter", "batch_exclude"),
    ("PANEL_RIGHT", "to_exclude", "batch_verify"), ("PANEL_RIGHT", "recenter", "batch_verify")])
def test_moves_from_the_other_windows_also_come_back_at_once(styled_qapp, tmp_path, panel, action, start):
    """제외한 사진 보기 · 오른쪽 칸에서 이름으로 통째로 옮긴 것도 같은 창이다 — 있던 칸 · 있던 차례로 돌아온다."""
    page, items = _lot(styled_qapp, tmp_path, ("W1", 3), ("W2", 10))
    w2 = [it for it in items if it.slot == "W2"]
    page._on_batch_action(page.PANEL_LEFT, start, w2)
    st = page._state
    then = (list(st.queue), {k: list(v) for k, v in st.targets.items() if v},
            {k: list(v) for k, v in st.excluded.items() if v})
    page._on_batch_action(getattr(page, panel), action, w2[2:7])
    assert _pools(page) != (len(then[1].get("W2", [])), len(then[2].get("W2", [])), len(then[0]))
    page._undo()
    assert (st.queue, {k: v for k, v in st.targets.items() if v}, {k: v for k, v in st.excluded.items() if v}) == then
    page._undo()
    assert st.queue == items and _pools(page) == (0, 0, 13)
    page.deleteLater()


def test_rest_excluded_at_the_end_comes_back_whole(styled_qapp, tmp_path, monkeypatch):
    """[선택 종료 → 남은 사진 제외] 도 여러 장을 한 번에 옮긴 것이다."""
    from PyQt6.QtWidgets import QMessageBox
    from aoi_verification.app.ui.pages import select_page as sp
    page, items = _lot(styled_qapp, tmp_path, ("W1", 5))
    ended = []
    page.finished.connect(lambda: ended.append(1))
    monkeypatch.setattr(sp.sheets, "ask", lambda *a, **k: QMessageBox.StandardButton.Yes)
    page._decide("verify")
    page._end_selection_now()
    assert ended == [1] and _pools(page) == (1, 4, 0) and len(page._state.history) == 2
    page._undo()
    assert _pools(page) == (1, 0, 4) and page._current is items[1] and ended == [1]
    page.deleteLater()


def test_undo_never_ends_the_selection(styled_qapp, tmp_path):
    """추출에서 저장을 취소하고 남은 빈 화면 — 제외한 사진을 [다시 결정] 했다가 Z 로 물리면 큐가 다시 빈다.
    그때 '끝났다' 고 알리면 저장 창이 제멋대로 다시 뜬다."""
    page, items = _lot(styled_qapp, tmp_path, ("W1", 4))
    page.set_extract_mode(True)
    page._on_batch_action(page.PANEL_LEFT, "batch_exclude", items)
    ended = []
    page.finished.connect(lambda: ended.append(1))
    page._on_batch_action(page.PANEL_BOTTOM, "recenter", items[:2])
    page._undo()
    styled_qapp.processEvents()
    assert _pools(page) == (0, 4, 0) and ended == []
    page._on_batch_action(page.PANEL_BOTTOM, "recenter", items[:2])
    page._undo()
    page.undo_last()                            # [계속 고르기] 는 볼 사진이 돌아올 때까지 되돌린다
    assert _pools(page) == (0, 0, 4) and page._current is items[0]
    page.deleteLater()


def test_back_from_matching_undoes_the_last_move_like_z(styled_qapp, tmp_path, monkeypatch):
    """매칭 · 검토에서 [선별로 돌아가기] — 큐가 비지 않게 마지막 기록을 Z 한 번만큼 되돌려 연다.
    남은 사진을 통째로 제외하고 갔다면 그 사진들이 다시 정할 사진으로 돌아와야 한다."""
    from types import SimpleNamespace
    from PyQt6.QtWidgets import QMessageBox
    from aoi_verification.app.ui import main_window as mw
    page, items = _lot(styled_qapp, tmp_path, ("W1", 6))
    page._decide("verify")
    page._decide("exclude")
    page._on_batch_action(page.PANEL_LEFT, "batch_exclude", items[2:])
    st = page._state
    snap = {"targets": {k: list(v) for k, v in st.targets.items()},
            "excluded": {k: list(v) for k, v in st.excluded.items()}, "history": list(st.history)}
    monkeypatch.setattr(mw.sheets, "ask", lambda *a, **k: QMessageBox.StandardButton.Yes)

    def back(snapshot):
        win = SimpleNamespace(_can_back_to_select=lambda: True, _stage1_a_snapshot=snapshot, _match_page=None,
                              _drop_match_state=lambda: None, _select_page=page, _slot_numbers=lambda: {},
                              _show_page=lambda _p: None, _start_gap_check=lambda: None)
        mw.MainWindow._back_to_select(win)
        return page._state

    got = back(snap)
    assert got.queue == items[2:] and got.targets["W1"] == [items[0]] and got.excluded["W1"] == [items[1]]
    assert len(got.history) == 2 and len(snap["excluded"]["W1"]) == 5, "스냅샷 자체는 그대로여야 한다"
    got = back({**snap, "history": []})             # 기록 없이 고른 것(재사용) — 검증 대상 마지막 장
    assert got.queue == [items[0]] and not got.targets["W1"]
    page.deleteLater()
