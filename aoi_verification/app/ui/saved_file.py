"""저장한 파일 열기 — 파일을 바로 열거나, 그 파일이 **골라진 채로** 폴더를 연다(현택님 고르심 2026-12-31).

'결과' 폴더 하나에 모든 도구의 파일이 이름도 비슷하게 쌓여, 폴더만 열면 방금 것을 눈으로 찾아야 했다."""

from __future__ import annotations

import logging
import os
import subprocess
import sys
from pathlib import Path

from PyQt6.QtCore import QUrl
from PyQt6.QtGui import QDesktopServices

__all__ = ["open_path", "show_in_folder"]

_LOG = logging.getLogger("aoi.ui")


def open_path(path) -> None:
    QDesktopServices.openUrl(QUrl.fromLocalFile(str(path)))


def _select_command(path) -> str:
    """탐색기에 줄 명령 한 줄.  목록으로 주지 않는다 — 파이썬이 따옴표를 ``"/select,C:\\…"`` 처럼 통째로 두르거나
    (빈칸) 아예 안 둘러(쉼표) 탐색기가 경로를 잘못 끊는다.  윈도 경로에는 따옴표가 올 수 없어 이대로 안전하다."""
    exe = os.path.join(os.environ.get("SystemRoot", r"C:\Windows"), "explorer.exe")
    return f'"{exe}" /select,"{path}"'


def show_in_folder(path) -> None:
    """그 파일이 골라진 채로 폴더를 연다.  파일이 없어졌거나 윈도가 아니거나 못 띄우면 폴더만 연다."""
    path = Path(path)
    if sys.platform == "win32" and path.is_file():
        try:
            # 끝나기를 기다리지 않는다 — 탐색기는 잘 열고도 종료 코드 1 을 돌려준다.
            subprocess.Popen(_select_command(path), shell=False,
                             creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
            return
        except OSError:
            _LOG.warning("저장한 파일을 골라 열지 못해 폴더만 엽니다: %s", path, exc_info=True)
    open_path(path.parent)
