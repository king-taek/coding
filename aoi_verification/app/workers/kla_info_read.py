"""KLA 정보파일 읽기 백그라운드 워커.

폴더마다 정보파일 헤더(``WaferID "XXXX";``)를 읽는 반복이 UI 스레드에서 돌면 폴더가
많을 때 로딩 덮개 애니메이션까지 멈춘다.  읽기만 여기서 하고(결과·판정 로직은 호출부 그대로),
진행은 시그널로 보내 덮개에 '정보파일 읽는 중 · 4 / 25' 로 보인다.
"""

from __future__ import annotations

from pathlib import Path
from typing import Iterator, List, Optional, Tuple

from PyQt6.QtCore import QObject, QThread, pyqtSignal

from ..coords import kla_info
from ..coords.ini_text import is_file        # 서버가 끊기면 예외 대신 False — done 이 늘 나간다
from ..ui.thread_pools import thread_pool

#: 한꺼번에 읽는 폴더 수 — 걸리는 시간은 대부분 NAS 답을 기다리는 것이라 나란히 묻는다.
FOLDERS_AT_ONCE = 8


def _pool():
    return thread_pool(FOLDERS_AT_ONCE, "kla-info")      # 앱을 닫으면 줄 선 폴더는 버린다


def _look(folder) -> tuple:
    """폴더 하나 → ``(WaferID 또는 None, KLA 가 아니고 Camtek 폴더인가)``."""
    wid = kla_info.read_wafer_id(folder)
    return wid, not wid and any(is_file(Path(folder) / n) for n in kla_info.CAMTEK_INFO)


def kla_flags(folders) -> Iterator[bool]:
    """폴더마다 KLA 인가(정보파일 헤더에 WaferID 가 있나)를 **준 순서대로** 낸다 — ``None`` 폴더는 False.

    나란히 읽으므로 받는 쪽이 답을 알아낸 순간 그만 받으면 줄 선 폴더는 읽지 않는다."""
    pool = _pool()
    try:
        for read in [d is not None and pool.submit(kla_info.read_wafer_id, Path(d)) for d in folders]:
            yield bool(read and read.result())
    finally:
        pool.shutdown(wait=False, cancel_futures=True)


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
        camtek = 0
        with _pool() as pool:
            reads = [pool.submit(_look, folder) for _side, _name, folder in self._jobs]
            for i, ((side, name, _folder), read) in enumerate(zip(self._jobs, reads)):
                self.signals.progress.emit(i, total)
                try:
                    wid, is_camtek = read.result()
                except Exception:
                    wid, is_camtek = None, False
                camtek += is_camtek
                if wid:
                    out[(side, name)] = wid
        self.all_camtek = 0 < camtek == total
        self.signals.progress.emit(total, total)
        self.signals.done.emit(out)
