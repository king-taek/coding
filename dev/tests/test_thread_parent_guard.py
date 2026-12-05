"""실행 중인 QThread 가 창과 함께 파괴되면 Qt 가 앱을 강제 종료한다(abort) — 'Destroyed while thread is still running'.

그래서 작업 스레드는 **부모 없이** 화면 모듈의 살려 두기 세트(`_LIVE*`)가 수명을 잡는다(zoom_window `_spawn_original_loader`
주석 참고).  좌표 보정 준비(`_CalibPrepWorker`)와 KLA 정보파일 읽기(`KlaInfoReadWorker`)는 메인 창을 부모로 삼고
창을 닫을 때 멈추지도 않아, 그 사이 창을 닫으면 앱이 꺼졌다(C10①).
"""
from __future__ import annotations

import ast
from pathlib import Path

_APP = Path(__file__).resolve().parents[2] / "aoi_verification" / "app"

# 창을 부모로 두어도 되는 것 — 닫힐 때 멈추고 기다린다.
_ALLOWED = {
    "OpenVinoInstallWorker",   # main_window.closeEvent 가 stop + wait
    "WaferIdOcrWorker",        # main_window.closeEvent 가 stop + wait
    "NotchAutoWorker",         # notch_dialog: done() 이 끝날 때까지 wait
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
    """두 워커는 부모 없이 만든다 — 아래 가드가 실제로 이 두 곳을 잡는지도 함께 본다."""
    src = (_APP / "ui" / "main_window.py").read_text(encoding="utf-8")
    assert "KlaInfoReadWorker(jobs, parent=None)" in src
    assert "_CalibPrepWorker(groups, side, None," in src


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
