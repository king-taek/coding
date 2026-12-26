"""KLA 정보파일 읽기 백그라운드 워커.

폴더마다 정보파일 헤더(``WaferID "XXXX";``)를 읽는 반복이 UI 스레드에서 돌면 폴더가
많을 때 로딩 덮개 애니메이션까지 멈춘다.  읽기만 여기서 하고(결과·판정 로직은 호출부 그대로),
진행은 시그널로 보내 덮개에 '정보파일 읽는 중 · 4 / 25' 로 보인다.
"""

from __future__ import annotations

from pathlib import Path
from typing import List, Optional, Tuple

from PyQt6.QtCore import QObject, QThread, pyqtSignal

from ..coords import kla_info
from ..coords.ini_text import is_file        # 서버가 끊기면 예외 대신 False — done 이 늘 나간다

#: 이 가운데 하나가 있으면 Camtek 웨이퍼 폴더다(KLA 폴더에는 없다).
_CAMTEK_INFO = ("ColorImageGrabingInfo.ini", "WaferInfo.ini")


class _Signals(QObject):
    progress = pyqtSignal(int, int)        # done, total
    done = pyqtSignal(dict)                # {(side, name): WaferID}  — 읽힌 것만


class KlaInfoReadWorker(QThread):
    """``jobs`` = [(side, folder_name, folder_path), …]. 결과 키는 ``(side, folder_name)``."""

    def __init__(self, jobs: List[Tuple[str, str, Path]],
                 parent: Optional[QObject] = None) -> None:
        super().__init__(parent)
        self._jobs = list(jobs)
        self.all_camtek = False         # 읽힌 WaferID 가 없고 폴더가 전부 Camtek
        self.signals = _Signals()

    def run(self) -> None:        # type: ignore[override]
        out: dict = {}
        total = len(self._jobs)
        for i, (side, name, folder) in enumerate(self._jobs):
            self.signals.progress.emit(i, total)
            try:
                wid = kla_info.read_wafer_id(folder)
            except Exception:
                wid = None
            if wid:
                out[(side, name)] = wid
        if not out:
            self.all_camtek = bool(self._jobs) and all(
                any(is_file(Path(d) / n) for n in _CAMTEK_INFO)
                for _side, _name, d in self._jobs)
        self.signals.progress.emit(total, total)
        self.signals.done.emit(out)
