"""저장한 파일이 골라진 채 폴더가 열린다(현택님 고르심 2026-12-31) — 저장이 있는 여섯 곳이 한 함수를 쓴다."""

from __future__ import annotations

import subprocess
from pathlib import Path
from types import SimpleNamespace

import pytest

pytest.importorskip("PyQt6.QtWidgets")

from aoi_verification.app.ui import saved_file as S      # noqa: E402

UI = Path(S.__file__).resolve().parent


@pytest.fixture
def outside(monkeypatch):
    """바깥으로 나간 것 — ``("탐색기", 명령 줄, 인자)`` · ``("폴더", 경로)``."""
    saw: list = []
    monkeypatch.setattr(S.subprocess, "Popen", lambda cmd, **k: saw.append(("탐색기", cmd, k)))
    monkeypatch.setattr(S.QDesktopServices, "openUrl", lambda u: saw.append(("폴더", Path(u.toLocalFile()))))
    monkeypatch.setenv("SystemRoot", r"C:\Windows")
    return saw


@pytest.fixture
def windows(monkeypatch):
    monkeypatch.setattr(S, "sys", SimpleNamespace(platform="win32"))


@pytest.mark.parametrize("path", [
    r"C:\AOI_Verify\결과\AOI-5 T254_RDL4 검증(AOI-22 기준).xlsx",
    r"C:\결과\a,b.xlsx",                       # 쉼표만 있으면 파이썬은 따옴표를 두르지 않는다
    r"\\AOI-22\공유 폴더\결과\a & b %TEMP%, c.html"])
def test_command_line_keeps_the_path_whole(path, monkeypatch):
    monkeypatch.setenv("SystemRoot", r"C:\Windows")
    cmd = S._select_command(path)
    assert cmd.endswith(f'explorer.exe" /select,"{path}"') and cmd.startswith('"C:\\Windows')


def test_the_file_is_selected_without_a_shell_or_a_console(windows, outside, tmp_path):
    f = tmp_path / "AOI-5 T254, 검증.xlsx"
    f.write_bytes(b"x")
    S.show_in_folder(f)
    ((_, cmd, kw),) = outside
    assert isinstance(cmd, str) and f'/select,"{f}"' in cmd
    assert kw["shell"] is False and kw["creationflags"] == getattr(subprocess, "CREATE_NO_WINDOW", 0)


def test_only_the_folder_opens_when_it_cannot_be_selected(outside, tmp_path, monkeypatch):
    f = tmp_path / "a.xlsx"
    S.show_in_folder(f)                                  # 윈도가 아니다
    monkeypatch.setattr(S, "sys", SimpleNamespace(platform="win32"))
    S.show_in_folder(f)                                  # 파일이 그새 없어졌다
    f.write_bytes(b"x")

    def refused(*_a, **_k):
        raise OSError("막힘")
    monkeypatch.setattr(S.subprocess, "Popen", refused)
    S.show_in_folder(f)                                  # 탐색기를 못 띄웠다
    assert outside == [("폴더", tmp_path)] * 3


def test_saved_popup_opens_what_was_pressed(windows, outside, tmp_path, monkeypatch):
    from aoi_verification.app.ui.widgets import sheet_host
    f = tmp_path / "a.xlsx"
    f.write_bytes(b"x")
    for choice in ("open_file", "close", "open_dir"):
        monkeypatch.setattr(sheet_host, "choose", lambda *a, _c=choice, **k: _c)
        sheet_host.ask_open_saved(None, f)
    assert [s[0] for s in outside] == ["폴더", "탐색기"] and outside[0][1] == f


def test_every_save_goes_through_the_one_function():
    """화면마다 따로 열면 한 곳만 옛날처럼 폴더만 열린다."""
    users = {p.name for p in UI.rglob("*.py") if "ask_open_saved(self" in p.read_text(encoding="utf-8")}
    assert users == {"main_window.py", "result_page.py", "gl_viewer_dialog.py", "threshold_preview_dialog.py",
                     "zone_origin_dialog.py", "time_machine_dialog.py"}
    direct = {p.name for p in UI.rglob("*.py") if "QDesktopServices.openUrl" in p.read_text(encoding="utf-8")}
    assert direct == {"saved_file.py", "dev_mode_dialog.py"}      # 개발자 모드는 로그 폴더라 고를 파일이 없다
