"""결과 화면의 Wafer map 시트는 닫으면 지워진다 — 늦게 온 계산 결과가 와도 죽지 않는다."""
from __future__ import annotations

import time
from types import SimpleNamespace

import pytest

pytest.importorskip("PyQt6.QtWidgets")
from PyQt6.QtCore import QCoreApplication, QEvent              # noqa: E402
from PyQt6.QtWidgets import QWidget                            # noqa: E402

from aoi_verification.app.coords.wafer_map import MapData      # noqa: E402
from aoi_verification.app.models.result import FinalResult     # noqa: E402
from aoi_verification.app.ui.pages import result_page          # noqa: E402
from aoi_verification.app.ui.widgets import wafer_map_dialog as wmd  # noqa: E402


def _flush():
    QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)


def test_closed_map_sheet_is_deleted(styled_qapp, monkeypatch):
    monkeypatch.setattr(result_page.sheets, "run", lambda *a, **k: 0)
    host = QWidget()
    host._result = FinalResult(mode="single", ref_machine="1", val_machine="2")
    for _ in range(3):
        result_page.ResultPage._on_wafer_map(host)
    _flush()
    assert not host.findChildren(wmd.WaferMapDialog)


def test_late_result_after_dispose_is_dropped(styled_qapp):
    host = QWidget()
    dlg = wmd.WaferMapDialog(host)
    seen: list = []

    def job(_report):
        time.sleep(0.2)
        return MapData(None, (), ()), None, None
    dlg._start_build(job, lambda *a: seen.append(a), "x")
    th = dlg._build_thread
    dlg.dispose()
    _flush()
    assert th.wait(5000)
    styled_qapp.processEvents()
    assert seen == [] and not host.findChildren(wmd.WaferMapDialog)
