"""매칭 · 추출을 시작할 때의 KLA 폴더 판정은 일꾼 스레드에서(최적화 검토 6).

KLA 정보파일 찾기 · 헤더 읽기는 폴더마다 NAS 열거라, 화면 스레드에서 돌면 Notch 덮개를 내린 채
(또는 덮개가 뜨기도 전에) 창이 멈췄다.  결과 · 다음 단계는 예전과 같아야 한다."""
from __future__ import annotations

import threading
from types import SimpleNamespace

import pytest

QtCore = pytest.importorskip("PyQt6.QtCore")

from aoi_verification.app.ui import main_window as mw  # noqa: E402
from aoi_verification.app.utils.prefs import EngineMode  # noqa: E402


def _loading(calls):
    return SimpleNamespace(show_overlay=lambda *a, **k: calls.append(("show", a)),
                           hide_overlay=lambda: calls.append(("hide",)),
                           set_progress=lambda d, t, m: calls.append(("progress", d, t)))


def _pump(qapp, until):
    for _ in range(400):
        qapp.processEvents()
        if until():
            return
        QtCore.QThread.msleep(5)


def test_kla_side_check_runs_off_the_ui_thread(styled_qapp):
    ui = threading.get_ident()

    class Host(QtCore.QObject):
        _after_notch = mw.MainWindow._after_notch
        _on_kla_side = mw.MainWindow._on_kla_side

        def _kla_camtek_side(self):
            self.thread_id = threading.get_ident()
            return None

        def _start_stage2(self):
            self.started.append(1)

    calls = []
    host = Host()
    host.started, host._bg_check = [], None
    host._input = SimpleNamespace(engine_mode=EngineMode.COORDINATE)
    host._scan, host._calib_next = object(), ([], {})
    host._loading = _loading(calls)
    host._after_notch()
    assert ("progress", 0, 0) in calls                  # busy 덮개 — 0 에 멈추지 않는다
    _pump(styled_qapp, lambda: host.started)
    assert host.started == [1] and host.thread_id != ui
    assert host._bg_check is None and calls[-1] == ("hide",)


def test_late_kla_side_after_a_new_session_is_ignored(styled_qapp):
    gate = threading.Event()

    class Host(QtCore.QObject):
        _after_notch = mw.MainWindow._after_notch
        _on_kla_side = mw.MainWindow._on_kla_side

        def _kla_camtek_side(self):
            gate.wait(5)
            return "ref"

        def _start_stage2(self):
            self.started.append(1)

    host = Host()
    host.started, host._bg_check = [], None
    host._input = SimpleNamespace(engine_mode=EngineMode.COORDINATE)
    host._scan, host._calib_next = object(), ([], {})
    host._loading = _loading([])
    host._after_notch()
    worker = host._bg_check
    host._bg_check = None                               # [새 검증 시작] 이 비웠다
    gate.set()
    worker.wait(5000)
    _pump(styled_qapp, lambda: False)
    assert host.started == [] and not hasattr(host, "_calib_side")


def test_extract_kla_check_runs_off_the_ui_thread(styled_qapp):
    ui = threading.get_ident()

    class Host(QtCore.QObject):
        _extract_after_scan = mw.MainWindow._extract_after_scan
        _on_extract_kla_checked = mw.MainWindow._on_extract_kla_checked
        _extract_after_kla_check = mw.MainWindow._extract_after_kla_check
        _kla_machine_side = staticmethod(lambda inp: None)

        def _has_kla_info(self, sr):
            self.thread_id = threading.get_ident()
            return True

        def _resolve_kla_extract(self, sr, on_done):
            self.resolved.append(sr)

    sr = SimpleNamespace(slots={"S1": SimpleNamespace(ref_images=[1])}, unread=[])
    host = Host()
    host.resolved, host._bg_check = [], None
    host._input, host._scan = object(), sr
    host._loading = _loading([])
    host._extract_after_scan(sr)
    _pump(styled_qapp, lambda: host.resolved)
    assert host.resolved == [sr] and host.thread_id != ui


def test_without_a_scan_the_kla_side_still_goes_to_stage2(styled_qapp):
    """예전처럼 — 스캔이 없으면 KLA 판정은 None 이고 곧바로 Stage 2 로 간다(조용히 멈추지 않는다)."""
    class Host(QtCore.QObject):
        _after_notch = mw.MainWindow._after_notch
        _on_kla_side = mw.MainWindow._on_kla_side
        _kla_camtek_side = mw.MainWindow._kla_camtek_side

        def _start_stage2(self):
            self.started.append(1)

    host = Host()
    host.started, host._bg_check = [], None
    host._input = SimpleNamespace(engine_mode=EngineMode.COORDINATE)
    host._scan, host._calib_next = None, ([], {})
    host._loading = _loading([])
    host._after_notch()
    _pump(styled_qapp, lambda: host.started)
    assert host.started == [1]


def test_late_extract_check_after_a_new_session_is_ignored(styled_qapp):
    gate = threading.Event()

    class Host(QtCore.QObject):
        _extract_after_scan = mw.MainWindow._extract_after_scan
        _on_extract_kla_checked = mw.MainWindow._on_extract_kla_checked
        _extract_after_kla_check = mw.MainWindow._extract_after_kla_check
        _kla_machine_side = staticmethod(lambda inp: None)

        def _has_kla_info(self, sr):
            gate.wait(5)
            return True

        def _resolve_kla_extract(self, sr, on_done):
            self.resolved.append(sr)

        def _continue_start_after_scan(self, names):
            self.resolved.append(names)

    sr = SimpleNamespace(slots={"S1": SimpleNamespace(ref_images=[1])}, unread=[])
    host = Host()
    host.resolved, host._bg_check = [], None
    host._input, host._scan = object(), sr
    host._loading = _loading([])
    host._extract_after_scan(sr)
    worker = host._bg_check
    host._bg_check = None                               # [새 검증 시작] 이 비웠다
    gate.set()
    worker.wait(5000)
    _pump(styled_qapp, lambda: False)
    assert host.resolved == []
