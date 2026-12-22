"""매칭 직전 준비(Notch 확인 → KLA 폴더 확인 → 좌표 보정) 중에 NAS 가 끊길 때.

예전엔 못 읽은 것을 '방향 모름' · 'KLA 아님' · '가까운 짝 없음' 으로 보고 이어 갔다 — KLA ↔ Camtek 을 보정 없이 매칭하면
안내 없이 다른 사진과 짝지어진다(위험 점검 2026-12-22).  잠깐이면 기다렸다 다시 읽고, 끝내 안 되면 묻는다."""
from __future__ import annotations

import os
import shutil
import time
from types import SimpleNamespace

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
pytest.importorskip("PyQt6.QtWidgets")
pytest.importorskip("cv2")

from PyQt6.QtCore import QObject  # noqa: E402

from aoi_verification.app import coords  # noqa: E402
from aoi_verification.app.coords import calibration  # noqa: E402
from aoi_verification.app.models.slot import ImageItem  # noqa: E402
from aoi_verification.app.ui import main_window as mw  # noqa: E402
from aoi_verification.app.ui.widgets import notch_dialog  # noqa: E402
from aoi_verification.app.utils import nas_wait  # noqa: E402
from aoi_verification.app.utils.prefs import EngineMode  # noqa: E402

from .test_nas_wait import SAMPLES, _fresh, _join_workers, _names, _Nas  # noqa: E402, F401

DOWN = float("inf")
VPK = SAMPLES / "KLA_Camtek(TB500 RDL4)" / "VPK"
WAFER, KLA_DIR = "31266529EWF6", "2026-10-03-02-08_1"         # 같은 웨이퍼의 Camtek · KLA 폴더


class _Prep(QObject):
    """앱 창에서 매칭 직전 준비만 — 메서드는 창의 것을 그대로 쓰고, 물음 · 매칭 화면만 가짜다."""

    locals().update({name: getattr(mw.MainWindow, name) for name in (
        "_after_notch", "_ask_prep_lost", "_cancel_pre_match", "_drop_prep_workers", "_kla_camtek_side",
        "_on_calib_progress", "_on_calib_ready", "_on_kla_side", "_on_notch_auto_done", "_on_notch_guess",
        "_on_notch_progress", "_start_notch_auto")})
    _cross_stage, _leg_idx = "", 0

    def __init__(self, qapp, root) -> None:
        super().__init__()
        photos = {}
        for side, src in (("ref", VPK / "KLA" / KLA_DIR), ("val", VPK / "Camtek" / WAFER)):
            d = root / side / src.name
            shutil.copytree(src, d)
            photos[side] = [ImageItem(slot=WAFER, side=side, path=d / n) for n in _names(d)]
            for it in photos[side]:
                it.path.touch()
            (d / "사진목록.txt").unlink()
        self.photos, self._qapp = photos, qapp
        self._scan = SimpleNamespace(common_slot_names=[WAFER], slots={WAFER: SimpleNamespace(
            ref_dir=root / "ref" / KLA_DIR, val_dir=root / "val" / WAFER, ref_images=photos["ref"], val_images=photos["val"])})
        self._input = SimpleNamespace(ref_root=root / "ref", val_root=root / "val", coord_tolerance=200.0,
                                      engine_mode=EngineMode.COORDINATE)
        self._loading = SimpleNamespace(show_overlay=lambda *a, **k: None, hide_overlay=lambda: None,
                                        set_progress=lambda *a: None)
        self._bg_check = self._notch_worker = self._calib_worker = None

    def begin(self) -> None:
        coords.clear_caches()
        self.shown, self.found, self.ended = True, {}, ""
        self._coord_offset, self._notch_dirs = None, ()
        self._calib_next = (self.photos["ref"], {WAFER: self.photos["val"]}, True)
        self._start_notch_auto()

    def run(self) -> tuple:
        """처음부터 끝까지 — (매칭으로 갔나 설정 화면으로 갔나, 알아낸 방향 · KLA 쪽 · 보정값)."""
        self.begin()
        self.spin(lambda: self.ended)
        return self.ended, self.found, self._coord_offset

    def spin(self, done) -> None:
        end = time.monotonic() + 20
        while not done():
            assert time.monotonic() < end, "끝나지 않는다"
            self._qapp.processEvents()
            time.sleep(0.001)

    # ── 가짜 ──
    def isVisible(self) -> bool:
        return self.shown

    def _ask_notch(self, ref_dir, val_dir, res, _args) -> bool:
        self.found["방향"] = ref_dir, val_dir, res
        return True

    def _notch_needs_confirm(self, *_a) -> bool:
        return False

    def _start_calib_prep(self, side) -> None:
        self.found["KLA"] = side
        coords.clear_caches()               # 웨이퍼가 여섯 장 이상이면 보정에서 처음 읽는 폴더가 있다
        mw.MainWindow._start_calib_prep(self, side)

    def _start_stage2(self) -> None:
        self.ended = "매칭"

    def _on_match_cancelled(self) -> None:
        self.ended = "설정 화면"


@pytest.fixture
def soon(monkeypatch):
    """30초 대신 0.02초만 기다린다."""
    monkeypatch.setattr(nas_wait, "_PAUSE_S", 0.005)
    monkeypatch.setattr(nas_wait, "LIMIT_S", 0.02)


@pytest.fixture
def prep(styled_qapp, tmp_path, monkeypatch):
    monkeypatch.setattr(calibration, "is_confident", lambda auto: auto is not None)      # 한 장이라 표가 적다 — 값만 본다
    p = _Prep(styled_qapp, tmp_path / "nas")
    p.nas = _Nas(monkeypatch, tmp_path / "nas")
    p.whole = p.run()
    assert p.whole[0] == "매칭" and p.found["방향"][2].direction == "down" and p.found["KLA"] == "ref" and p.whole[2]
    p.reads = len(p.nas.log)
    p.asked = []
    yield p
    p._drop_prep_workers()
    _join_workers()


def _answers(prep, monkeypatch, *script) -> None:
    """물음이 뜰 때마다 차례로 답한다 — "다시" · "중지"(첫 물음), "돌아가기" · "새로"(둘째 물음), "창 닫음"(어느 쪽이든)."""
    script = list(script)

    def answer(what: str) -> str:
        prep.asked.append(what)
        got = script.pop(0)
        if got == "창 닫음":
            prep.shown = False
            prep.ended = "창 닫음"
        else:
            prep.nas.drop(64)                                    # 답하는 사이 연결이 돌아왔다
        return got

    def nas_lost(_parent, msg: str) -> bool:
        assert "연결" in msg
        return answer("끊김") == "다시"
    monkeypatch.setattr(mw.sheets, "nas_lost", nas_lost)
    prep._ask_back_to_setup = lambda _body: answer("앞 장비") == "새로"


@pytest.mark.parametrize("code", [53, 64])
def test_a_short_loss_anywhere_changes_nothing(prep, monkeypatch, code):
    """준비가 읽는 **모든** 자리에서 한 번씩 끊겨도 방향 · KLA 쪽 · 보정값이 같고, 묻지도 않는다."""
    monkeypatch.setattr(nas_wait, "_PAUSE_S", 0.0)
    for k in range(prep.reads):
        prep.nas.drop(code, k, 1)
        assert prep.run() == prep.whole and prep.nas.swallowed() == [], f"{k}번째로 읽을 때"


@pytest.mark.parametrize("back, step", [("포기한 순간", 1), ("답할 때", 4)])
def test_a_lasting_loss_asks_and_retry_starts_the_same_match(prep, soon, monkeypatch, back, step):
    """못 읽은 단계가 **그 자리에서** 묻는다 — 포기하자마자 연결이 돌아오면 다음 단계는 멀쩡해, 틀린 답이 그대로 넘어간다."""
    if back == "포기한 순간":
        monkeypatch.setattr(nas_wait, "_opens", lambda _folder: prep.nas.drop(64))       # None — 폴더도 안 열린다
    for k in range(0, prep.reads, step):
        _answers(prep, monkeypatch, "다시")
        prep.asked.clear()
        prep.nas.drop(53, k, DOWN)
        assert prep.run() == prep.whole and prep.asked == ["끊김"], f"{k}번째로 읽을 때"


@pytest.mark.parametrize("answers, leg, ended", [
    (["중지"], 0, "설정 화면"),
    (["창 닫음"], 0, "창 닫음"),                          # 여기서 준비를 다시 시작하면 닫은 창에서 일꾼이 돌다 앱이 꺼진다
    (["중지", "새로"], 1, "설정 화면"),                    # 둘째 검증 장비 — 앞 장비의 매칭까지 사라지므로 한 번 더 묻는다
    (["중지", "돌아가기"], 1, "매칭"),
    (["중지", "창 닫음"], 1, "창 닫음"),
])
def test_stop_in_the_question(prep, soon, monkeypatch, answers, leg, ended):
    prep._leg_idx = leg
    for k in range(0, prep.reads, 6):                        # 네 단계(표기 · 감지 · KLA · 보정)를 모두 지난다
        _answers(prep, monkeypatch, *answers)
        prep.asked.clear()
        prep.nas.drop(53, k, DOWN)
        assert prep.run()[0] == ended and len(prep.asked) == len(answers)
        assert (prep._calib_next is None) == (ended == "설정 화면")
        assert (prep._bg_check, prep._notch_worker, prep._calib_worker) == (None, None, None)


def test_stop_and_close_end_a_waiting_step_at_once(prep, monkeypatch):
    """[중지] 는 준비 일꾼을 버리기만 하고 멈추지는 않아, 뒤에서 NAS 를 계속 읽었다."""
    monkeypatch.setattr(nas_wait, "_PAUSE_S", 0.5)
    for k in range(0, prep.reads, 6):
        prep.nas.drop(64, k, DOWN)
        prep.begin()
        prep.spin(lambda: any(lost for *_op, lost in prep.nas.log))
        busy, late = list(mw._LIVE_SCANS), []
        for w in busy:
            (w.ready if hasattr(w, "ready") else w.done).connect(lambda *a: late.append(a))
        prep._cancel_pre_match()
        t0 = time.monotonic()
        assert busy and all(w.wait(400) for w in busy) and time.monotonic() - t0 < 0.4
        _join_workers()
        tried = len(prep.nas.log)
        prep.spin(lambda t=time.monotonic() + 0.03: time.monotonic() > t)          # 늦게 온 결과가 있으면 여기서 온다
        assert prep.ended == "설정 화면" and late == [] and len(prep.nas.log) == tried


def test_notch_window_says_it_could_not_read(styled_qapp, prep, soon):
    """창의 [자동 감지] 도 — 못 읽은 것을 '뚜렷한 방향을 찾지 못했다' 고 하지 않는다."""
    slot, inp = prep._scan.slots[WAFER], prep._input
    groups = [([it.path for it in slot.ref_images], [it.path for it in slot.val_images])]
    dlg = notch_dialog.NotchDialog("1", "2", "down", "up", auto_args=(groups, inp.ref_root, inp.val_root, 200.0))
    for code, start, want in ((53, 0, "연결"), (64, prep.reads, "아래")):
        coords.clear_caches()
        prep.nas.drop(code, start, DOWN)
        dlg._run_auto()
        prep.spin(lambda: dlg._worker is None)
        assert want in dlg.status.text() and dlg.dirs[1] == ("up" if want == "연결" else "down")
    dlg.deleteLater()
