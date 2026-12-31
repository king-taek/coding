"""실행 중인 QThread 가 창과 함께 파괴되면 Qt 가 앱을 강제 종료한다(abort) — 'Destroyed while thread is still running'.

그래서 작업 스레드는 **부모 없이** 화면 모듈의 살려 두기 세트(`_LIVE*`)가 수명을 잡는다(zoom_window `_spawn_original_loader`
주석 참고).  좌표 보정 준비(`_CalibPrepWorker`)와 KLA 정보파일 읽기(`KlaInfoReadWorker`)는 메인 창을 부모로 삼고
창을 닫을 때 멈추지도 않아, 그 사이 창을 닫으면 앱이 꺼졌다(C10①).
"""
from __future__ import annotations

import ast
import threading
import time
from pathlib import Path

import pytest

_APP = Path(__file__).resolve().parents[2] / "aoi_verification" / "app"

# 창을 부모로 두어도 되는 것 — 닫힐 때 멈추고 기다린다.
_ALLOWED = {
    "_PoolWorker",             # thumbnailer 풀이 stop + wait
    # 매칭 화면의 백그라운드 채점 — closeEvent 가 stop + wait(500).  ⚠ 0.5초 안에 못 멈추면 같은 강제 종료가
    # 남는다(낮은 위험, 아직 손대지 않음 — 옮기려면 match_page `stop_live_matchers` 와 함께 본다).
    "CoordScheduler", "EfficiencyScheduler", "SlotPrecomputeWorker",
}


def _thread_classes() -> set:
    names = set()
    for p in _APP.rglob("*.py"):
        for node in ast.walk(ast.parse(p.read_text(encoding="utf-8"))):
            if isinstance(node, ast.ClassDef) and any(
                    getattr(b, "id", getattr(b, "attr", "")) == "QThread" for b in node.bases):
                names.add(node.name)
    return names


def _is_self(node) -> bool:
    return isinstance(node, ast.Name) and node.id == "self"


def test_known_crash_paths_are_detached():
    """세 워커는 부모 없이 만든다 — 아래 가드가 실제로 이 두 곳을 잡는지도 함께 본다."""
    src = (_APP / "ui" / "main_window.py").read_text(encoding="utf-8")
    assert "KlaInfoReadWorker(jobs, parent=None, " in src
    assert "_CalibPrepWorker(groups, side, None," in src
    assert src.count("WaferIdOcrWorker(jobs, parent=None)") == 2


def test_no_running_thread_is_parented_to_a_window():
    threads = _thread_classes() - _ALLOWED
    bad = []
    for p in sorted(_APP.rglob("*.py")):
        for node in ast.walk(ast.parse(p.read_text(encoding="utf-8"))):
            if not isinstance(node, ast.Call):
                continue
            name = getattr(node.func, "id", getattr(node.func, "attr", ""))
            if name not in threads:
                continue
            if any(kw.arg == "parent" and _is_self(kw.value) for kw in node.keywords) or \
                    any(_is_self(a) for a in node.args):
                bad.append(f"{p.relative_to(_APP)}:{node.lineno} {name}")
    assert not bad, ("작업 스레드를 창의 자식으로 만들었다 — 부모 없이 _LIVE 세트에 넣으세요"
                     "(닫힐 때 멈추고 기다린다면 _ALLOWED 에 이유와 함께): " + ", ".join(bad))


def _is_live_add(node) -> bool:
    f = node.func
    return (isinstance(f, ast.Attribute) and f.attr == "add" and isinstance(f.value, ast.Name)
            and f.value.id.startswith("_LIVE") and len(node.args) == 1)


def test_detached_threads_start_through_one_helper():
    """'세트에 넣기 · 끝나면 빼기 · 시작' 세 줄을 화면마다 다시 손으로 쓰지 않는다 — ``start_detached`` 로(C10②).

    그대로 두는 곳: 스레드 생성자 안의 ``_LIVE.add(self)``, 매칭 화면이 멈춘 뒤 아직 도는 채점을 붙드는 곳."""
    bad = []
    for p in sorted(_APP.rglob("*.py")):
        rel = p.relative_to(_APP).as_posix()
        if rel == "ui/pages/match_page.py":
            continue
        for node in ast.walk(ast.parse(p.read_text(encoding="utf-8"))):
            if isinstance(node, ast.Call) and _is_live_add(node) and not _is_self(node.args[0]):
                bad.append(f"{rel}:{node.lineno}")
    assert not bad, "ui/detached.start_detached(스레드, 세트) 로 시작하세요: " + ", ".join(bad)


def test_start_detached_holds_thread_until_finished(qapp):
    pytest.importorskip("PyQt6.QtCore")
    from PyQt6.QtCore import QThread
    from aoi_verification.app.ui.detached import start_detached

    gate = threading.Event()

    class _Job(QThread):
        def run(self):
            gate.wait(5)

    live: set = set()
    job = _Job()
    start_detached(job, live)
    assert job in live and job.isRunning()
    gate.set()
    end = time.monotonic() + 5
    while live and time.monotonic() < end:
        qapp.processEvents()
        time.sleep(0.01)
    job.wait(1000)
    assert not live



def test_close_while_ocr_runs_detaches_and_mutes_the_worker(styled_qapp, monkeypatch, tmp_path):
    """KLA WaferID 읽는 중에 창을 닫으면 종료 코드 134 로 죽었다 — 일꾼은 창의 자식이 아니고, 늦게 온 결과는 다음 단계를 잇지 않는다."""
    pytest.importorskip("PyQt6.QtWidgets")
    from aoi_verification.app.models.slot import ImageItem, ScanResult, Slot
    from aoi_verification.app.ui import main_window as mw
    from aoi_verification.app.utils import wafer_id

    gate = threading.Event()
    monkeypatch.setattr(wafer_id, "ocr_available", lambda: True)
    monkeypatch.setattr(wafer_id, "read_folder_wafer_id", lambda paths: gate.wait(10) and "ABC123")
    monkeypatch.setattr(mw.MainWindow, "_start_backend_import_async", lambda self: None)
    (tmp_path / "KLA1").mkdir()
    item = ImageItem(slot="KLA1", path=tmp_path / "KLA1" / "a.jpg", side="ref")
    sr = ScanResult({"KLA1": Slot("KLA1", [item], [], tmp_path / "KLA1", None)}, ["KLA1"], [])
    win = mw.MainWindow()
    done = []
    win._kla_resolve_impl(sr, "ref", lambda: done.append(1))
    end = time.monotonic() + 10
    while getattr(win, "_ocr_worker", None) is None and time.monotonic() < end:
        styled_qapp.processEvents()
        time.sleep(0.01)
    worker = win._ocr_worker
    try:
        assert worker.parent() is None and worker in mw._LIVE_SCANS and worker.isRunning()
        win.close()
    finally:
        gate.set()
    assert worker.wait(5000)
    styled_qapp.processEvents()
    assert not done
