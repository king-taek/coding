"""매치 없음 사진 검토 — [이전]·[다음] 은 목록을 따르고, [고른 짝 확정 (n)] 은 고른 수를 단다.

기능 UI 검토 B4 · B5.
- B4: 버튼이 내부 번호를 ±1 해 확정해 목록에서 빠진 사진으로 들어갔고, '완료' 뒤에는
  [다음 ▶] 이 다시 켜지지 않았다.  진행 글의 전체 수도 목록과 달랐다.
- B5: 좌우 비교의 [이 후보로 선택] 이 고른 것을 풀었고(토글), 위 확정 단추는 고른 게
  없어도 켜져 있었다.  같은 후보를 두 사진에 고르면 확정 때 하나가 말없이 빠졌다.
"""

from __future__ import annotations

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from pathlib import Path

import pytest

pytest.importorskip("PyQt6.QtWidgets")

from aoi_verification.app import i18n                          # noqa: E402
from aoi_verification.app.models.result import MissEntry       # noqa: E402
from aoi_verification.app.models.slot import ImageItem         # noqa: E402
from aoi_verification.app.ui.widgets import (                  # noqa: E402
    unmatched_review_dialog as ur)


@pytest.fixture(scope="module")
def qapp(styled_qapp):
    return styled_qapp


def _dialog(n: int = 3) -> ur.UnmatchedReviewDialog:
    """후보 풀이 비어 렌더가 가볍다(디코드 · 채점 없음)."""
    miss = [MissEntry(slot="S1", side="ref", path=Path(f"/tmp/r{i}.png"))
            for i in range(n)]
    return ur.UnmatchedReviewDialog(
        unmatched=miss, val_pool={"S1": []}, already_used_vals=set(),
        score_cache=None, fast_results=None, parent=None,
        coord_mode=False, tolerance=500.0,
    )


def _resolve(dlg, idx: int) -> None:
    """idx 사진을 확정한 것처럼 목록에서 뺀다."""
    dlg.resolved_refs.append(dlg._unmatched[idx])
    dlg._populate_list()


def _done(dlg) -> None:
    t = getattr(dlg._toast, "_motionToastTimer", None)
    if t is not None:
        t.stop()
    dlg.deleteLater()


def test_progress_counts_list_rows(qapp):
    dlg = _dialog(3)
    try:
        dlg._render_current()
        assert dlg.progress_label.text() == "남은 3장 중 1번째 — S1"
        _resolve(dlg, 1)
        dlg._idx = 2
        dlg._render_current()
        # 확정해 빠진 사진은 세지 않는다 — 목록 2장 중 둘째.
        assert dlg.progress_label.text() == "남은 2장 중 2번째 — S1"
    finally:
        _done(dlg)


def test_next_and_prev_skip_confirmed_photo(qapp):
    dlg = _dialog(3)
    try:
        _resolve(dlg, 1)
        dlg._idx = 0
        dlg._render_current()
        assert not dlg.btn_prev.isEnabled()
        dlg._skip()
        assert dlg._idx == 2, "확정한 사진(1)으로 들어가면 안 된다"
        dlg._go_prev()
        assert dlg._idx == 0
    finally:
        _done(dlg)


def test_next_is_off_on_the_last_row(qapp):
    dlg = _dialog(2)
    try:
        dlg._render_current()
        assert dlg.btn_skip.isEnabled()
        dlg._skip()
        assert dlg._idx == 1 and not dlg.btn_skip.isEnabled()
        dlg._skip()                         # 끝에서는 그대로 — '완료' 화면으로 넘어가지 않는다
        assert dlg._idx == 1 and dlg.ref_filename.text() == "r1.png"
        dlg._go_prev()
        assert dlg.btn_skip.isEnabled()
    finally:
        _done(dlg)


def test_dialog_closes_when_everything_is_confirmed(qapp):
    dlg = _dialog(2)
    try:
        closed = []
        dlg.finished.connect(closed.append)
        dlg._pending = {0: ImageItem(slot="S1", path=Path("/tmp/v0.png"), side="val")}
        dlg._on_confirm()
        assert not closed, "남은 사진이 있으면 열어 둔다"
        dlg._pending = {1: ImageItem(slot="S1", path=Path("/tmp/v1.png"), side="val")}
        dlg._on_confirm()
        assert closed == [ur.UnmatchedReviewDialog.DialogCode.Accepted]
        assert len(dlg.new_matches) == 2
    finally:
        _done(dlg)


def test_confirm_button_counts_picks_and_is_off_without(qapp):
    dlg = _dialog(2)
    try:
        dlg._render_current()
        assert dlg.btn_confirm.text() == i18n.KO.BTN_UNMATCHED_CONFIRM_FMT.format(n=0)
        assert not dlg.btn_confirm.isEnabled()
        dlg._on_tile_selected(ImageItem("S1", Path("/tmp/v1.png"), "val"))
        assert dlg.btn_confirm.text() == "고른 짝 확정 (1)"
        assert dlg.btn_confirm.isEnabled()
        dlg._skip()
        dlg._on_tile_selected(ImageItem("S1", Path("/tmp/v2.png"), "val"))
        assert dlg.btn_confirm.text() == "고른 짝 확정 (2)"
    finally:
        _done(dlg)


def test_compare_pick_selects_only(qapp):
    """좌우 비교의 [이 후보로 선택] 은 이미 고른 후보를 풀지 않는다."""
    dlg = _dialog(1)
    try:
        dlg._render_current()
        v = ImageItem("S1", Path("/tmp/v1.png"), "val")
        dlg._on_tile_selected(v)
        dlg._on_compare_pick(v)
        assert dlg._pending.get(0) == v
        dlg._on_tile_selected(v)            # 타일 클릭은 그대로 토글
        assert 0 not in dlg._pending
    finally:
        _done(dlg)


def test_same_candidate_on_another_photo_moves(qapp, monkeypatch):
    dlg = _dialog(2)
    toasts = []
    monkeypatch.setattr(dlg, "_show_toast", toasts.append)
    try:
        dlg._render_current()
        v = ImageItem("S1", Path("/tmp/v1.png"), "val")
        dlg._on_tile_selected(v)
        dlg._skip()
        dlg._on_tile_selected(v)
        assert list(dlg._pending) == [1]
        assert toasts == [i18n.KO.UNMATCHED_PICK_MOVED]
    finally:
        _done(dlg)


def test_empty_selection_says_so_instead_of_an_empty_dialog(qapp, monkeypatch):
    """[눈으로 비교] 를 다 확정한 뒤 다시 누르면 '0장' 빈 창이 떴다."""
    from types import SimpleNamespace
    from aoi_verification.app.ui.pages import result_page as rp
    said, opened = [], []
    monkeypatch.setattr(ur.UnmatchedReviewDialog, "show_empty_message",
                        staticmethod(lambda parent: said.append(parent)))
    monkeypatch.setattr(rp.sheets, "run", lambda *a, **k: opened.append(a))
    page = rp.ResultPage()
    try:
        page._result = SimpleNamespace(unmatched_refs=[object()], matches=[], title=str)
        page._val_pool = {}
        page._review_unmatched_photos([])
        assert said == [page] and not opened
    finally:
        page._result = None
        page.deleteLater()
