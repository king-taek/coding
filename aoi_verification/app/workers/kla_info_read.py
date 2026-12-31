"""KLA 정보파일 읽기 백그라운드 워커.

폴더마다 정보파일 헤더(``WaferID "XXXX";``)를 읽는 반복이 UI 스레드에서 돌면 폴더가
많을 때 로딩 덮개 애니메이션까지 멈춘다.  읽기만 여기서 하고(결과·판정 로직은 호출부 그대로),
진행은 시그널로 보내 덮개에 '정보파일 읽는 중 · 4 / 25' 로 보인다.
"""

from __future__ import annotations

import logging
import threading
from concurrent.futures import Future, wait
from pathlib import Path
from typing import Iterator, List, Optional, Tuple

from PyQt6.QtCore import QObject, QThread, pyqtSignal

from ..coords import kla_info
from ..coords.ini_text import is_file        # 못 읽어도 예외 대신 False — done 이 늘 나간다
from ..utils import nas_wait

_LOG = logging.getLogger("aoi.ui")

#: 한꺼번에 읽는 폴더 수 — 걸리는 시간은 대부분 NAS 답을 기다리는 것이라 나란히 묻는다.
FOLDERS_AT_ONCE = 8


def _side_by_side(read, folders) -> Iterator[Future]:
    """폴더들을 나란히 읽고, 답(``Future``)을 **준 순서대로** 낸다.  그만 받으면 남은 폴더는 읽지 않는다.

    ``ThreadPoolExecutor`` 를 쓰지 않는다 — 파이썬이 끝날 때 줄 선 폴더까지 다 읽고서야 끝난다.  읽는 중에 앱을
    닫으면 몇 초 남아 있다가 강제 종료됐다(실측 2026-12-30).  daemon 스레드는 앱을 닫는 순간 함께 끝난다.
    서버가 끊겨 기다리는 동안에도 [중지] 가 먹게 답을 잠깐씩 끊어 기다린다(:mod:`~..utils.nas_wait`)."""
    jobs = [(folder, Future()) for folder in folders]
    todo, lock, stop = iter(jobs), threading.Lock(), threading.Event()

    def work() -> None:
        while not stop.is_set():
            with lock:
                folder, answer = next(todo, (None, None))
            if answer is None:
                return
            try:
                answer.set_result(read(folder))
            except BaseException as e:       # 받는 쪽이 폴더마다 정한다([중지] 도 그리로 간다)
                answer.set_exception(e)

    for _ in range(min(FOLDERS_AT_ONCE, len(jobs))):
        threading.Thread(target=nas_wait.inherit(work), name="kla-info", daemon=True).start()
    try:
        for _folder, answer in jobs:
            while not wait([answer], timeout=0.3).done:
                nas_wait.check_stop()
            yield answer
    finally:
        stop.set()


def _look(folder) -> tuple:
    """폴더 하나 → ``(WaferID 또는 None, KLA 가 아니고 Camtek 폴더인가)``."""
    wid = kla_info.read_wafer_id(folder)
    return wid, not wid and any(is_file(Path(folder) / n) for n in kla_info.CAMTEK_INFO)


def kla_flags(folders) -> Iterator[bool]:
    """폴더마다 KLA 인가(정보파일 헤더에 WaferID 가 있나)를 **준 순서대로** 낸다 — ``None`` 폴더는 False.

    답을 알아낸 순간 그만 받으면 남은 폴더는 읽지 않는다."""
    for answer in _side_by_side(lambda d: d is not None and kla_info.read_wafer_id(Path(d)), folders):
        yield bool(answer.result())


class _Signals(QObject):
    progress = pyqtSignal(int, int)        # done, total
    done = pyqtSignal(dict)                # {(side, name): WaferID}  — 읽힌 것만


class KlaInfoReadWorker(QThread):
    """``jobs`` = [(side, folder_name, folder_path), …]. 결과 키는 ``(side, folder_name)``.

    ``after`` 를 주면 다 읽은 뒤 ``after(결과)`` 를 **여기서** 부르고 그 값을 ``extra`` 에 둔다 — 이어지는 판정이 읽는
    파일도 화면 스레드가 아니라 여기서 읽고, 서버가 끊기면 함께 기다린다."""

    def __init__(self, jobs: List[Tuple[str, str, Path]],
                 parent: Optional[QObject] = None, *, after=None) -> None:
        super().__init__(parent)
        self._jobs = list(jobs)
        self._after = after
        self.extra = None
        self.all_camtek = False         # 읽힌 WaferID 가 없고 폴더가 전부 Camtek
        self.signals = _Signals()
        self._stop = threading.Event()

    def stop(self) -> None:
        """그만둔다 — ``done`` 은 나가지 않는다."""
        self._stop.set()

    def run(self) -> None:        # type: ignore[override]
        try:
            with nas_wait.wait_here(nas_wait.Job(self._stop)):
                self._read()
        except nas_wait.Stopped:
            pass

    def _read(self) -> None:
        out: dict = {}
        total = len(self._jobs)
        camtek = 0
        answers = _side_by_side(_look, [folder for _side, _name, folder in self._jobs])
        for i, ((side, name, _folder), answer) in enumerate(zip(self._jobs, answers)):
            self.signals.progress.emit(i, total)
            try:
                wid, is_camtek = answer.result()
            except Exception:
                wid, is_camtek = None, False
            camtek += is_camtek
            if wid:
                out[(side, name)] = wid
        self.all_camtek = 0 < camtek == total
        self.signals.progress.emit(total, total)
        if self._after is not None:
            try:
                self.extra = self._after(out)
            except Exception:
                _LOG.exception("KLA 정보파일을 읽은 뒤의 확인 실패 — 확인 없이 진행")
        self.signals.done.emit(out)
