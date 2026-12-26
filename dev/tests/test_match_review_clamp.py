"""매치 검토 — 이미지 확대 시 행 폭을 뷰포트로 클램프해 가로 넘침/버튼 잘림 방지."""

from __future__ import annotations

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from pathlib import Path

import pytest

pytest.importorskip("PyQt6.QtWidgets")

from PyQt6.QtWidgets import QApplication          # noqa: E402

from aoi_verification.app.models.result import MatchResult          # noqa: E402


@pytest.fixture(scope="module")
def qapp():
    return QApplication.instance() or QApplication([])


def _row(qapp):
    from aoi_verification.app.ui.pages.match_review_page import _MatchRow
    m = MatchResult(slot="S1", ref_path=Path("/tmp/r.jpg"),
                    val_path=Path("/tmp/v.jpg"), score=0.9)
    return _MatchRow(m, runners_up=[], thumb_px=140)


def test_clamp_keeps_row_within_narrow_width(qapp):
    from aoi_verification.app.ui.pages.match_review_page import _SIZE_MIN_PX
    row = _row(qapp)
    row._row_width = lambda: 900          # 좁은 뷰포트로 고정
    row.set_thumb_size(360)               # 최대 요청
    # 적용 크기는 360 보다 작게 클램프됨.
    assert row._thumb_px < 360
    assert row._thumb_px >= _SIZE_MIN_PX
    # 슬롯 + 이미지2 + 화살표/버튼/여백(reserved) 이 행 폭 이내 → 버튼 안 잘림.
    assert 2 * row._thumb_px + row._reserved_fixed_px() <= 900
    row.deleteLater()


def test_no_clamp_on_wide_width(qapp):
    row = _row(qapp)
    row._row_width = lambda: 1600         # 넓은 뷰포트
    row.set_thumb_size(360)
    # 충분히 넓으면 요청값 그대로 적용.
    assert row._thumb_px == 360
    row.deleteLater()


def test_inline_first_cols_can_be_zero_when_large(qapp):
    row = _row(qapp)
    row._row_width = lambda: 760          # 두 이미지로 거의 꽉 차는 폭
    row.set_thumb_size(360)               # 클램프된 큰 이미지
    # 인라인 차순위 자리가 없으면 0 (가로 넘침 방지).
    assert row._first_cols() == 0
    row.deleteLater()


def test_requested_size_remembered_for_reclamp(qapp):
    row = _row(qapp)
    row._row_width = lambda: 900
    row.set_thumb_size(360)
    assert row._requested_thumb_px == 360   # 요청값 보존(리사이즈 시 재클램프용)
    narrow_applied = row._thumb_px
    # 넓어지면 요청값 기준으로 더 크게 재적용 가능.
    row._row_width = lambda: 1600
    row.set_thumb_size(row._requested_thumb_px)
    assert row._thumb_px > narrow_applied
    row.deleteLater()


def test_resizing_never_nests_one_row_inside_another(qapp, monkeypatch):
    """줄이 다시 놓이는 동안 다음 줄의 resizeEvent 가 그 안에서 또 불리면, 줄 수만큼 겹쳐 500쌍쯤부터 앱이 꺼진다."""
    from aoi_verification.app.models.slot import ImageItem
    from aoi_verification.app.ui.pages import match_review_page as mrp
    inside, most = [0], [0]
    real = mrp._MatchRow.resizeEvent

    def counted(self, event):
        inside[0] += 1
        most[0] = max(most[0], inside[0])
        try:
            real(self, event)
        finally:
            inside[0] -= 1

    monkeypatch.setattr(mrp._MatchRow, "resizeEvent", counted)
    ms = [MatchResult(slot="S1", ref_path=Path(f"/r/{i}.jpg"), val_path=Path(f"/v/{i}.jpg"), score=0.5)
          for i in range(40)]
    more = {("S1", m.ref_path.name): [(ImageItem(slot="S1", path=Path(f"/c/{i}_{k}.jpg"), side="val"), -2.0)
                                      for k in range(2)] for i, m in enumerate(ms)}
    page = mrp.MatchReviewPage()
    page.resize(1728, 894)
    page.show()
    page.load_state(ms, coord_mode=True, tolerance=200.0, candidates_by_ref=more)
    for size in ((1280, 716), (1000, 700), (1728, 894)):
        page.resize(*size)
        for _ in range(12):
            qapp.processEvents()
        row = page._visible_rows()[0]
        assert row.width() <= page._scroll.viewport().width(), size
    assert most[0] == 1
    page.close()


def test_snapshot_is_taken_after_the_rows_fit(qapp):
    """화면 전환이 찍기 전에 보이는 줄의 폭 맞추기가 끝나 있어야 한다 — 찍은 뒤에 바뀌면 툭 튄다."""
    from aoi_verification.app.ui.pages import match_review_page as mrp
    ms = [MatchResult(slot="S1", ref_path=Path(f"/r/{i}.jpg"), val_path=Path(f"/v/{i}.jpg"), score=0.5)
          for i in range(6)]
    page = mrp.MatchReviewPage()
    page.resize(1000, 700)
    page.load_state(ms, coord_mode=True, tolerance=200.0)
    page.ensurePolished()
    page.prepare_snapshot()
    assert not any(r._refit_queued for r in page._rows[:page._ENTRANCE_ROWS])
    before = [(r.width(), r._thumb_px) for r in page._visible_rows()[:3]]
    for _ in range(6):
        qapp.processEvents()
    assert [(r.width(), r._thumb_px) for r in page._visible_rows()[:3]] == before
    page.close()
