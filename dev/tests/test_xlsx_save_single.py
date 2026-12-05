"""엑셀 저장은 `workers.exporter.save_xlsx_atomic` 하나뿐이다(C3) — GL 도 같은 길로 저장해 '파일이 열려 있음' 안내를 받는다(B4)."""
from __future__ import annotations

import os
from pathlib import Path

import pytest

_APP = Path(__file__).resolve().parents[2] / "aoi_verification" / "app"


def test_metadata_strip_and_part_file_live_only_in_exporter():
    bad = []
    for p in sorted(_APP.rglob("*.py")):
        rel = p.relative_to(_APP).as_posix()
        src = p.read_text(encoding="utf-8")
        if rel != "workers/exporter.py" and ("_strip_corporate_metadata" in src or "wb.save(" in src):
            bad.append(rel)
    assert not bad, "엑셀 저장을 따로 짰다 — exporter.save_xlsx_atomic 을 쓰세요: " + ", ".join(bad)


def test_gl_save_into_open_file_says_permission_denied(tmp_path, monkeypatch):
    pytest.importorskip("PyQt6.QtCore")
    from openpyxl import Workbook
    from aoi_verification.app.gl import export as G
    from aoi_verification.app.workers import exporter as E
    dst = tmp_path / "gl.xlsx"
    dst.write_bytes(b"old")
    monkeypatch.setattr(E, "_strip_corporate_metadata", lambda p: None)

    def locked(src, d):
        raise PermissionError(5, "Access is denied")       # 윈도: 엑셀이 대상 파일을 잡고 있음
    monkeypatch.setattr(os, "replace", locked)
    with pytest.raises(PermissionError) as ei:
        G.save_workbook(Workbook(), dst)
    assert "permission" in str(ei.value).lower()
    assert dst.read_bytes() == b"old" and not (tmp_path / "gl.xlsx.part").exists()


def test_gl_toast_for_locked_file_says_what_to_do():
    pytest.importorskip("PyQt6.QtWidgets")
    from aoi_verification.app import i18n
    from aoi_verification.app.ui.widgets.gl_viewer_dialog import _save_fail_text
    assert _save_fail_text(PermissionError(13, "Permission denied", "x.xlsx")) == i18n.KO.GL_SAVE_LOCKED
    assert _save_fail_text(OSError("디스크 가득")) == i18n.KO.GL_SAVE_FAILED_FMT.format(why="디스크 가득")
