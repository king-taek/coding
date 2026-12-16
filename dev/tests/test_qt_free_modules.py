"""계산 모듈은 Qt 없이 import 된다 — 그래야 `-m "not ui"` 레인이 PyQt6 없이 돈다(개선점 K2, 2026-12-16).

예전에 ``similarity/slot_features.py`` 맨 위에 QThread 워커가 같이 있어서, 순수 캐시만 쓰는 테스트까지
PyQt6 가 없으면 수집부터 실패했다(수집 오류 8개 · 실패 31개).  워커는 ``workers/slot_precompute.py`` 로 옮겼다.
이 가드는 conftest 의 정적 import 그래프(:func:`qt_dependent_modules`)로 그 상태를 못 박는다 —
Qt 를 실제로 import 하지 않으므로 PyQt6 가 없어도 돈다.
"""
from __future__ import annotations

import sys

import pytest

from .conftest import _imports_in, qt_dependent_modules, uses_qt

APP = "aoi_verification.app"

# 화면 없이 돌아야 하는 계산 패키지.  여기에 Qt 를 들이면 빠른 레인이 다시 깨진다.
PURE_PACKAGES = ("coords", "similarity", "models", "threshold", "i18n", "gl", "config")

# utils · learning 안에서 Qt 를 쓰는 것으로 알려진 모듈(사진 캐시 · 설치 진행 신호).  늘리려면 이유를 적는다.
KNOWN_QT = {f"{APP}.utils.lru_pixmap_cache", f"{APP}.learning.openvino_installer"}


@pytest.mark.parametrize("pkg", PURE_PACKAGES)
def test_pure_package_does_not_import_qt(pkg):
    qt = qt_dependent_modules()
    hit = sorted(m for m in qt if m == f"{APP}.{pkg}" or m.startswith(f"{APP}.{pkg}."))
    assert not hit, f"{pkg} 가 Qt 에 닿는다 — 워커 · 위젯은 workers/ · ui/ 로 옮긴다: {hit}"


def test_utils_and_learning_only_known_qt_modules():
    qt = qt_dependent_modules()
    hit = {m for m in qt if m.startswith((f"{APP}.utils", f"{APP}.learning"))}
    assert hit <= KNOWN_QT, f"새로 Qt 에 닿은 모듈: {sorted(hit - KNOWN_QT)}"


def test_precompute_worker_lives_in_workers():
    qt = qt_dependent_modules()
    assert f"{APP}.workers.slot_precompute" in qt
    assert f"{APP}.similarity.slot_features" not in qt


def test_graph_sees_ui_and_skips_type_checking():
    """그래프 자체가 맞게 도는지 — ui 는 Qt 에 닿고, TYPE_CHECKING · 함수 안 import 는 세지 않는다."""
    assert f"{APP}.ui.pages.match_page" in qt_dependent_modules()
    import ast
    body = ast.parse(
        "from typing import TYPE_CHECKING\n"
        "if TYPE_CHECKING:\n    from PyQt6.QtCore import QObject\n"
        "def f():\n    import PyQt6\n").body
    assert not any(n.startswith("PyQt6") for n in _imports_in(body))
    assert any(n.startswith("PyQt6") for n in _imports_in(body, deep=True))


def test_uses_qt_marks_only_tests_that_touch_qt(tmp_path):
    f = tmp_path / "test_sample.py"
    f.write_text(
        "def test_pure():\n    from aoi_verification.app.similarity import slot_features\n"
        "def test_worker():\n    from aoi_verification.app.workers.slot_precompute import SlotPrecomputeWorker\n",
        encoding="utf-8")
    assert not uses_qt(str(f), "test_pure")
    assert uses_qt(str(f), "test_worker")


def test_slot_features_imports_without_pyqt(monkeypatch):
    """실제로도 — PyQt6 를 막아도 import 된다."""
    for name in [m for m in sys.modules if m == f"{APP}.similarity.slot_features"]:
        monkeypatch.delitem(sys.modules, name)
    monkeypatch.setitem(sys.modules, "PyQt6", None)
    import importlib
    importlib.import_module(f"{APP}.similarity.slot_features")
