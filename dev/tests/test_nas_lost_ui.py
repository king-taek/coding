"""NAS 가 끝내 돌아오지 않아 일꾼이 멈췄을 때의 화면 — 빠진 채로 이어 가지 않고 [다시 시도] · [중지] 를 묻는다.

예전엔 30초 넘게 끊기면 못 읽은 웨이퍼가 전부 '매치 없음' 이 되고 화면에는 아무 말이 없었다(위험 점검 2026-12-22).
일꾼 쪽 계약은 ``test_nas_wait.py``, 매칭 직전 준비(방향 · KLA · 보정)는 ``test_nas_lost_prep.py`` 에 있다."""
from __future__ import annotations

import os
import time
from dataclasses import replace
from types import SimpleNamespace

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
pytest.importorskip("PyQt6.QtWidgets")
pytest.importorskip("cv2")

from PyQt6.QtCore import QTimer  # noqa: E402
from PyQt6.QtWidgets import QPushButton, QVBoxLayout, QWidget  # noqa: E402

from aoi_verification.app import config, i18n  # noqa: E402
from aoi_verification.app.models.slot import ImageItem  # noqa: E402
from aoi_verification.app.ui import main_window as mw  # noqa: E402
from aoi_verification.app.ui.pages import match_page as mp  # noqa: E402
from aoi_verification.app.ui.widgets import sheet_host  # noqa: E402
from aoi_verification.app.utils.prefs import EngineMode  # noqa: E402

from .test_nas_wait import _fresh, _join_workers, _Nas, lots, soon, wafers  # noqa: E402, F401

DOWN = float("inf")


def _wait(qapp, done, limit: float = 20) -> None:
    end = time.monotonic() + limit
    while not done():
        assert time.monotonic() < end, "끝나지 않는다"
        qapp.processEvents()
        time.sleep(0.002)


@pytest.fixture
def nas(monkeypatch, lots, wafers, soon):  # noqa: F811
    return _Nas(monkeypatch, next(iter(lots.values()))[0].parents[2], wafers["W0"][0].parents[2])


@pytest.fixture
def page(styled_qapp):
    """앱처럼 시트를 띄울 수 있는 창에 올린 매칭 화면."""
    win = QWidget()
    win._sheets = sheet_host.SheetHost(win)
    p = mp.MatchPage(win)
    QVBoxLayout(win).addWidget(p)
    win.resize(1000, 700)
    win.show()
    styled_qapp.processEvents()
    yield p
    p.discard_run()
    win._sheets.close_all()
    win.close()
    win.deleteLater()


def _items(photos, side: str) -> list:
    return [ImageItem(slot=p.parent.name, side=side, path=p) for p in photos]


# ── 매칭 ────────────────────────────────────────────────────────────────
@pytest.mark.parametrize("engine", [EngineMode.COORDINATE, EngineMode.BASIC])
def test_retry_gives_the_same_matches(styled_qapp, page, nas, lots, wafers, engine):  # noqa: F811
    """매칭 전에 끊겨 시트가 떴다 → 연결이 돌아온 뒤 [다시 시도] → 처음부터 온전했던 때와 같은 결과."""
    groups = [lots["번호표"], lots["Conder"]] if engine == EngineMode.COORDINATE else [wafers["W0"], wafers["W1"]]
    host, ended, asked = page.window()._sheets, [], []
    page.finished.connect(lambda: ended.append("끝"))
    page.cancelled.connect(lambda: ended.append("중지"))

    def match() -> list:
        page.load_state([it for ps in groups for it in _items(ps[:2], "ref")],
                        {ps[0].parent.name: _items(ps, "val") for ps in groups}, 0.5,
                        auto_mode=True, engine_cfg=replace(config.DEFAULT_SIM_CONFIG, engine=engine))
        _wait(styled_qapp, lambda: ended)
        assert ended.pop() == "끝"
        state = page.get_state()
        assert not any(state.no_match.values())
        return [(m.ref_path, m.val_path, m.score) for m in state.matches]
    whole = match()
    assert [r for r, _v, _s in whole] == [p for ps in groups for p in ps[:2]]

    def press_retry() -> None:
        """시트가 뜨면 연결을 되돌리고 [다시 시도] 를 누른다."""
        for b in host.findChildren(QPushButton):
            if b.isVisible() and b.text() == i18n.KO.BTN_RETRY_SAVE:
                asked.append(b)
                nas.drop(64)
                b.click()
                return
        timer.start(20)
    timer = QTimer(singleShot=True)
    timer.timeout.connect(press_retry)
    timer.start(20)
    from aoi_verification.app import coords
    from aoi_verification.app.utils import paths
    coords.clear_caches()
    for f in [*paths.feature_cache_dir().iterdir(), *paths.score_cache_dir().iterdir()]:
        f.unlink()
    page.clear_session_caches()
    nas.drop(53, 0, DOWN)
    assert match() == whole and len(asked) == 1
    _join_workers()


@pytest.mark.parametrize("answer, second, want", [
    ("다시", "", ["다시"]),
    ("중지", "중단", ["버림", "중지"]),                 # 아직 한 것이 없으면 묻지 않고 [중단] 과 같다
    ("중지", "계속 매칭", ["다시"]),                    # '지금까지 한 것이 사라집니다' 에서 마음을 바꿨다
    ("창 닫음", "", []),                              # 중지로 끝내면 '이어하기' 기록이 지워진다
    ("중지", "창 닫음", []),                           # 닫은 창에서 다시 시작하면 일꾼이 도는 채로 앱이 끝나 강제 종료된다
])
def test_what_the_answer_does(page, monkeypatch, answer, second, want):
    did: list = []

    def ask(_parent, msg: str) -> bool:
        assert msg == "끊김"
        if answer == "창 닫음":
            page.window().hide()
        return answer == "다시"

    def confirm() -> bool:
        assert second, "묻지 않아야 한다"
        if second == "창 닫음":
            page.window().hide()
        return second == "중단"
    monkeypatch.setattr(mp.sheets, "nas_lost", ask)
    monkeypatch.setattr(page, "_confirm_cancel", confirm)
    monkeypatch.setattr(page, "discard_run", lambda: did.append("버림"))
    page.cancelled.connect(lambda: did.append("중지"))
    page._ask_nas_lost("끊김", lambda: did.append("다시"))
    assert did == want


@pytest.mark.parametrize("lost", [True, False])
def test_failed_workers_ask_only_when_the_nas_is_lost(page, monkeypatch, lost):
    """연결이 끊긴 것만 묻는다 — 깨진 사진 같은 다른 실패는 예전처럼 다음 사진으로 넘어간다."""
    did: list = []
    monkeypatch.setattr(page, "_ask_nas_lost", lambda msg, again: again())
    monkeypatch.setattr(page, "_advance", lambda: did.append("이 사진부터 다시"))
    monkeypatch.setattr(page, "_start_precompute", lambda retry: did.append(("남은 웨이퍼 다시", retry)))
    monkeypatch.setattr(page, "_on_matcher_done", lambda c: did.append(c))
    monkeypatch.setattr(page, "_take_classical_refs", lambda: did.append("표식"))
    page._worker = page._precompute_worker = SimpleNamespace(nas_lost=lost, signals=None, isRunning=lambda: False)
    page._on_matcher_failed("끊김")
    page._on_precompute_failed("끊김")
    page._worker = page._precompute_worker = None
    assert did[:2] == (["이 사진부터 다시", ("남은 웨이퍼 다시", True)] if lost else [[], "표식"])


@pytest.mark.parametrize("earlier", [False, True])
def test_stop_says_that_the_earlier_machine_is_lost_too(page, monkeypatch, earlier):
    """둘째 검증 장비부터 — 아직 한 것이 없어도 묻고, 앞 장비의 매칭까지 사라진다는 것을 먼저 말한다."""
    said: list = []

    def ask(_parent, _title, body, *_a, **_k):
        said.append(body)
        return None
    monkeypatch.setattr(mp.sheets, "ask", ask)
    monkeypatch.setattr(page, "_cancel_progress", lambda: (0, 8))
    page.has_earlier = earlier
    assert page._confirm_cancel() is not earlier                  # 묻지 않으면 바로 중단이다
    assert [t.split("\n")[0] for t in said] == [i18n.KO.MULTI_VAL_LOSS_LINE] * earlier


@pytest.mark.parametrize("leg", [0, 1])
def test_the_matching_screen_is_told_about_the_earlier_machine(leg):
    page = SimpleNamespace(set_reverse=lambda *a, **k: None, load_state=lambda **k: None)
    mw.MainWindow._start_stage2(SimpleNamespace(
        _calib_next=([], {}, True), _input=SimpleNamespace(threshold=0.5), _scan=object(), _cross_stage="", _leg_idx=leg,
        _session_id="", _match_page=page, _make_sim_cfg=lambda: None, _slot_numbers=lambda: {}, _show_page=lambda p: None,
        _autosave=lambda: None))
    assert page.has_earlier is (leg > 0)


# ── 기본 모드 — 기준 사진마다 새 일꾼이 돈다 ───────────────────────────────────
def _basic(page, wafers) -> None:  # noqa: F811
    page.load_state([it for w in ("W0", "W1") for it in _items(wafers[w][:3], "ref")],
                    {w: _items(wafers[w], "val") for w in ("W0", "W1")}, 0.5, auto_mode=True,
                    engine_cfg=replace(config.DEFAULT_SIM_CONFIG, engine=EngineMode.BASIC))


def test_an_unreadable_photo_is_waited_for_only_once(styled_qapp, page, nas, wafers, caplog):  # noqa: F811
    """폴더는 열리는데 사진 하나만 못 읽는다 — 그 웨이퍼의 기준 사진마다 30초씩 다시 기다렸다."""
    bad, ended = wafers["W0"][3], []
    page.finished.connect(lambda: ended.append("끝"))
    nas.drop(64, 0, DOWN, only=bad.name)
    for _ in range(2):                                             # 새 검증은 처음부터 다시 본다
        caplog.clear()
        page.clear_session_caches()
        _basic(page, wafers)
        _wait(styled_qapp, lambda: ended)
        assert ended.pop() == "끝"
        assert [os.path.basename(r.args[0]) for r in caplog.records if "이것만" in r.msg] == [bad.name]
        state = page.get_state()
        assert len(state.matches) == 6 and bad not in {m.val_path for m in state.matches}


def test_retry_scores_only_the_wafers_that_are_left(styled_qapp, page, nas, wafers, monkeypatch):  # noqa: F811
    """[다시 시도] 가 이미 다 채점한 웨이퍼까지 처음부터 다시 하지 않는다."""
    started, ended = [], []
    page.finished.connect(lambda: ended.append("끝"))
    real = mp.SlotPrecomputeWorker

    def worker(tasks, *a, **k):
        started.append([t[0] for t in tasks])
        w = real(tasks, *a, **k)
        if len(started) == 1:                                      # W0 을 다 채점하고 W1 을 읽을 때 끊긴다
            w.signals.progress.connect(lambda done, *_: done >= 1 and not nas.fails and nas.drop(53, 0, DOWN))
        return w
    monkeypatch.setattr(mp, "SlotPrecomputeWorker", worker)

    def retry(_parent, _msg) -> bool:
        nas.drop(64)
        return True
    monkeypatch.setattr(mp.sheets, "nas_lost", retry)
    _basic(page, wafers)
    _wait(styled_qapp, lambda: ended)
    assert started == [["W0", "W1"], ["W1"]]
    assert len(page.get_state().matches) == 6
    ended.clear()
    _basic(page, wafers)                                           # [다시 시도] 가 아니면 늘 처음부터 채점한다
    _wait(styled_qapp, lambda: ended)
    assert started[2:] == [["W0", "W1"]]


# ── 기다리는 동안의 로딩 물결 · 타임머신 ────────────────────────────────────────
def test_repeated_busy_does_not_restart_the_ripple(styled_qapp, monkeypatch):
    """끊겨서 기다리는 동안 busy 가 0.3초마다 다시 온다 — 그때마다 물결이 처음으로 돌아가면 멈춘 듯 보인다."""
    from aoi_verification.app.ui import motion
    from aoi_verification.app.ui.widgets.loading_overlay import _WaferMap
    monkeypatch.setattr(motion, "enabled", lambda: True)
    wm = _WaferMap()
    wm.set_busy(True)
    wm._anim.setCurrentTime(wm.PULSE_MS // 2)
    wm.set_busy(True)
    assert wm._anim.currentTime() >= wm.PULSE_MS // 2
    wm.stop()
    wm.set_busy(True)
    assert wm._anim.state() == wm._anim.State.Running            # 멈춘 물결은 다시 돌린다
    wm.deleteLater()


def test_time_machine_waits_only_once(nas, lots, monkeypatch):  # noqa: F811
    """단위 · 웨이퍼마다 30초씩 다시 기다리지 않는다 — 화면은 실패를 알리고, 미리 읽기는 조용히 그만둔다."""
    from aoi_verification.app import coords
    from aoi_verification.app.models import time_machine as tm
    from aoi_verification.app.ui.widgets import time_machine_dialog as tmd
    wafer = lots["번호표"][0].parent
    units = [tm.Unit(step_dir=wafer.parent, gubun=(str(i),), wafer_dirs=(wafer,)) for i in range(5)]
    assert len(tm.prepare(units[0], wafer, units).tables) == 4

    def lose(_session) -> None:
        """기준 웨이퍼를 읽은 직후 끊긴다."""
        coords.clear_caches()
        nas.drop(53, 0, DOWN)
    t0 = time.monotonic()
    with pytest.raises(ConnectionError):
        tm.prepare(units[0], wafer, units, on_start=lose)
    assert 0.3 <= time.monotonic() - t0 < 0.9                     # 단위 넷을 다 돌면 1.2초가 넘는다
    monkeypatch.setattr(tm, "list_photos", lambda _d: lots["번호표"])         # 사진 목록까지는 읽었다
    t0 = time.monotonic()
    tmd._BgPrepare(1, units[0], [(wafer, units)] * 5, {}).run()
    assert 0.3 <= time.monotonic() - t0 < 1.2                     # 웨이퍼 다섯을 다 돌면 1.5초가 넘는다
    _join_workers()
