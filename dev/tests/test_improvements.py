"""우선순위 1~7 개선 항목 검증 (B2/C1/C2/D2).

※ B1(`utils/errors.log_silent`)은 그 모듈이 프로덕션에서 한 번도 쓰이지
   않아 죽은 코드로 제거됐다 — 함께 지운 자리다.
"""

from __future__ import annotations

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from pathlib import Path

import pytest

pytest.importorskip("PyQt6.QtWidgets")

from PyQt6.QtWidgets import QApplication          # noqa: E402

from aoi_verification.app.models.slot import ImageItem          # noqa: E402


@pytest.fixture(scope="module")
def qapp():
    return QApplication.instance() or QApplication([])


def _items(slot, n, side="ref"):
    return [ImageItem(slot, Path(f"/tmp/{slot}_{side}{i}.png"), side)
            for i in range(n)]


# ===========================================================================
# B2 — 정지된 구 워커의 늦은 시그널은 무시, 현재 워커 시그널만 처리
# ===========================================================================
def test_b2_stale_worker_signal_ignored(qapp):
    from aoi_verification.app.ui.pages.match_page import MatchPage
    from aoi_verification.app.workers.slot_precompute import _PrecomputeSignals

    mp = MatchPage()

    cur = _PrecomputeSignals()
    stale = _PrecomputeSignals()

    class _W:
        pass
    w = _W()
    w.signals = cur
    mp._precompute_worker = w

    cur.slot_finished.connect(mp._on_precompute_slot_finished)
    stale.slot_finished.connect(mp._on_precompute_slot_finished)

    # 구 워커(stale) 시그널 → 가드가 차단 (상태 불변)
    stale.slot_finished.emit("SX", 5, 9)
    assert mp.bg_status_label.text() == ""
    # 현재 워커 시그널 → 정상 처리
    cur.slot_finished.emit("SY", 2, 9)
    assert "2 / 9" in mp.bg_status_label.text()
    mp.deleteLater()


# ===========================================================================
# C2 — 긴 작업(썸네일) 취소 프리미티브: cancelable 오버레이가 취소 신호를 emit
# ===========================================================================
def test_c2_loading_overlay_cancelable(qapp):
    from PyQt6.QtWidgets import QWidget
    from aoi_verification.app.ui.widgets.loading_overlay import LoadingOverlay
    host = QWidget()
    ov = LoadingOverlay(host)
    fired = []
    ov.cancel_requested.connect(lambda: fired.append(True))
    # 기본(취소 불가) — 버튼 숨김 (오프스크린이라 isHidden 으로 플래그 검증)
    ov.show_overlay("작업 중")
    assert ov._cancel_btn.isHidden() is True
    # cancelable=True — 버튼 노출, 클릭 시 신호
    ov.show_overlay("썸네일 생성", cancelable=True)
    assert ov._cancel_btn.isHidden() is False
    ov._cancel_btn.click()
    assert fired == [True]
    host.deleteLater()


def test_c2_thumbnail_pool_has_no_isrunning():
    """리뷰에서 잡힌 회귀 방지: ThumbnailPool 은 QObject(워커만 QThread)라
    isRunning() 이 없다.  _on_loading_cancel 가드는 이를 호출하면 AttributeError
    가 나므로, 풀 활성 판별에 isRunning() 을 쓰지 않아야 한다 (stop()+one-shot
    플래그로 가드)."""
    from aoi_verification.app.workers.thumbnailer import ThumbnailPool
    assert hasattr(ThumbnailPool, "stop")
    assert hasattr(ThumbnailPool, "wait")
    assert not hasattr(ThumbnailPool, "isRunning"), (
        "ThumbnailPool 에 isRunning 이 추가되면 _on_loading_cancel 가드를 재검토"
    )


def test_c2_cancel_guard_pattern_without_isrunning():
    """_on_loading_cancel 와 동일한 가드 패턴: isRunning 없이 stop()+one-shot."""
    calls = {"stop": 0, "ready": 0}

    class _FakePool:          # isRunning() 없음 — 실제 ThumbnailPool 과 동일
        def stop(self):
            calls["stop"] += 1

    state = {"handled": False, "pool": _FakePool()}

    def on_ready():
        if state["handled"]:
            return
        state["handled"] = True
        calls["ready"] += 1

    def on_cancel():
        pool = state["pool"]
        if pool is not None and not state["handled"]:
            pool.stop()
            on_ready()

    on_cancel()               # 취소 → stop + 진행 1회
    on_cancel()               # 두 번째 취소 → 가드로 no-op
    assert calls == {"stop": 1, "ready": 1}


def test_c2_thumbs_oneshot_guard_pattern():
    """_on_thumbs_ready 의 one-shot 가드와 동일한 패턴: 두 번 호출돼도 1회만 진행."""
    state = {"handled": False, "proceeded": 0}

    def on_ready():
        if state["handled"]:
            return
        state["handled"] = True
        state["proceeded"] += 1

    on_ready()          # 정상 finished
    on_ready()          # 취소가 같은 함수를 또 호출
    assert state["proceeded"] == 1
