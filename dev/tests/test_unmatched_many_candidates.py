"""매치 없음 검토 — 후보가 300장 이상인 웨이퍼(받은 자료 34155089EWD1 = 325장).

좌표로 매칭한 실행은 이웃이 없는 사진의 선계산이 빈 목록이라 후보가 0장으로 나왔다.  계산을 기다리게 하지 않는다는
까닭(300장 규칙)은 지키면서, 가까운 순으로 모두 보이고 유사도는 뒤에서 채운다.
"""
from __future__ import annotations

import threading
import time
from pathlib import Path

import pytest

pytest.importorskip("PyQt6.QtWidgets")

from PyQt6 import sip                                             # noqa: E402

from aoi_verification.app import i18n                             # noqa: E402
from aoi_verification.app.coords.models import DefectCoord        # noqa: E402
from aoi_verification.app.models.result import MissEntry          # noqa: E402
from aoi_verification.app.models.slot import ImageItem            # noqa: E402
import aoi_verification.app.ui.widgets.unmatched_review_dialog as M  # noqa: E402

KO = i18n.KO
N = 325
R1, R2 = Path("/ref/r1.jpg"), Path("/ref/r2.jpg")
VALS = [Path(f"/val/v{i:03d}.jpg") for i in range(N)]


def _c(col, x):
    return DefectCoord(col=col, row=5, x=x, y=0.0, source="camtek_ini")


# v000 은 6칸 떨어진 die, 뒤로 갈수록 가깝다.  v010 은 좌표가 없다.
COORDS = {R1: _c(6, 0.0), R2: _c(0, 0.0),
          **{v: _c(i * 7 // N, float(N - i)) for i, v in enumerate(VALS)}, VALS[10]: None}


def _until(qapp, cond, s=5.0):
    end = time.monotonic() + s
    while not cond():
        assert time.monotonic() < end, "기다려도 끝나지 않았다"
        qapp.processEvents()
        time.sleep(0.002)


@pytest.fixture
def open_dialog(styled_qapp, monkeypatch):
    """``score(ref, val)`` 을 채점으로 쓰는 창.  끝나면 일꾼까지 치운다."""
    made = []

    def make(score, *, coords=COORDS, fast=None, coord_mode=True, refs=(R1, R2)):
        monkeypatch.setattr(M.UnmatchedReviewDialog, "_lookup_or_compute_score",
                            lambda self, ref, val, allow_compute=True: score(ref, val))
        dlg = M.UnmatchedReviewDialog(
            [MissEntry(slot="S1", side="ref", path=r) for r in refs],
            {"S1": [ImageItem(slot="S1", path=v, side="val") for v in VALS]},
            coord_mode=coord_mode, tolerance=200.0,
            fast_results={("S1", r): [] for r in refs} if fast is None else fast,
            match_coords={"ref": coords} if coords else None)
        dlg.resize(1280, 800)
        dlg._first_render_done = True               # 첫 렌더는 여기서 한 번만
        dlg.show()
        dlg._render_current()
        made.append(dlg)
        return dlg
    yield make
    for d in made:
        if sip.isdeleted(d):                        # 닫으면 스스로 지워진다
            continue
        d._detach_scoring()
        d.deleteLater()
    _until(styled_qapp, lambda: not M._LIVE_SCORINGS)


def _sim(val):
    return int(Path(val.path).stem[1:]) % 97 / 100.0


def test_all_candidates_show_nearest_first_before_any_score(open_dialog, styled_qapp):
    """채점이 한 장도 안 끝났어도 325장이 가까운 순으로 보인다."""
    gate = threading.Event()
    asked = []

    def slow(_ref, val):
        asked.append(val.path)
        gate.wait(5)
        return _sim(val)
    dlg = open_dialog(slow)
    try:
        assert len(dlg._cand_tiles) == N
        assert dlg.candidates_summary.text() == KO.UNMATCHED_CAND_COUNT_PLAIN_FMT.format(n=N)
        far = [M._far(t.place) for t in dlg._cand_tiles]
        assert far == sorted(far) and dlg._cand_tiles[0].item.path == VALS[-1]
        assert dlg._cand_tiles[-1].item.path == VALS[10], "자리를 모르는 후보는 맨 뒤다"
        assert {t.score_text() for t in dlg._cand_tiles} == {KO.SCORE_NOT_COMPUTED}
        assert dlg.btn_order_near.isChecked() and not dlg.btn_order_sim.isEnabled()
        assert dlg.coord_note.text() == KO.UNMATCHED_REVIEW_NEAR_NOTE
        assert dlg._loading.isHidden(), "로딩으로 창을 막았다"
        _until(styled_qapp, lambda: asked)
        assert asked == [VALS[-1]], "가까운 것부터 재지 않는다"
    finally:
        gate.set()


def test_scores_fill_in_and_the_order_stays_until_asked(open_dialog, styled_qapp):
    dlg = open_dialog(lambda _r, v: M._SCORE_FAILED if v.path == VALS[20] else _sim(v))
    shown = [t.item.path for t in dlg._cand_tiles]
    dlg._on_tile_selected(dlg._cand_tiles[3].item)
    _until(styled_qapp, lambda: dlg._near_scoring is None)
    assert [t.item.path for t in dlg._cand_tiles] == shown, "보시는 동안 순서가 바뀌었다"
    text = {t.item.path: t.score_text() for t in dlg._cand_tiles}
    assert text[VALS[96]] == "96.0%" and text[VALS[20]] == KO.SCORE_FAILED
    assert KO.SCORE_NOT_COMPUTED not in text.values()
    assert dlg.btn_order_near.isChecked() and dlg.btn_order_sim.isEnabled()
    dlg.btn_order_sim.click()
    assert dlg._cand_tiles[0].score == 0.96 and dlg._cand_tiles[-1].item.path == VALS[20]
    assert dlg._pending[0].path == shown[3], "고르신 후보가 바뀌었다"


def test_moving_on_stops_the_old_photo_and_never_mixes_scores(open_dialog, styled_qapp):
    """채점 중에 다음 사진으로 가면 옛 일꾼은 멈추고, 늦게 온 옛 점수는 새 사진 칸에 안 들어간다."""
    seen = {R1: 0, R2: 0}

    def score(ref, val):
        seen[Path(ref.path)] += 1
        time.sleep(0.001)
        return 0.11 if Path(ref.path) == R1 else 0.22
    dlg = open_dialog(score)
    _until(styled_qapp, lambda: seen[R1] > 5)
    old = dlg._score_token
    dlg._skip()
    dlg._on_near_scored(old, VALS[0], 0.11)              # 줄 서 있던 옛 신호
    dlg._on_near_ended(old)
    assert dlg._by_distance, "옛 사진의 '다 쟀다' 가 새 사진에 [유사도 순] 을 켰다"
    _until(styled_qapp, lambda: dlg._near_scoring is None)
    assert {t.score for t in dlg._cand_tiles} == {0.22}
    assert seen[R1] < N, "떠난 사진을 끝까지 쟀다"


def test_closing_while_scoring_stops_the_worker(open_dialog, styled_qapp):
    n = []
    dlg = open_dialog(lambda _r, _v: n.append(1) or time.sleep(0.002) or 0.5)
    _until(styled_qapp, lambda: n)
    dlg.reject()
    _until(styled_qapp, lambda: not M._LIVE_SCORINGS)
    assert len(n) < N


def test_only_visible_photos_are_read_first(open_dialog):
    """새 타일이 왼쪽 위에 겹친 채 그려지면 안 보이는 수백 장까지 읽느라 보이는 것이 늦게 떴다."""
    dlg = open_dialog(lambda _r, _v: 0.5)
    spots = {(t.x(), t.y()) for t in dlg._cand_tiles}
    assert len(spots) == N and dlg._host.height() > dlg._scroll.viewport().height()


@pytest.mark.parametrize("coord_mode, coords", [(True, None), (False, None)])
def test_without_places_and_scores_it_computes_with_the_stoppable_loading(open_dialog, coord_mode, coords):
    """견줄 좌표도 선계산도 없으면 예전처럼 0장이 아니라, 작은 웨이퍼와 같은 길([중지] 있는 로딩)로 잰다."""
    dlg = open_dialog(lambda _r, v: _sim(v), coords=coords, coord_mode=coord_mode)
    assert len(dlg._cand_tiles) == N and dlg._cand_tiles[0].score == 0.96
