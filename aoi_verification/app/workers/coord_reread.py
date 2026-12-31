"""'비교 못 함' 웨이퍼의 좌표를 다시 읽고 그 사진만 다시 매칭한다(결과 화면의 [다시 읽기], 2026-12-31).

매칭과 **같은 스케줄러**(:class:`~.coord_matcher.CoordScheduler`)를 그대로 부른다 — 규칙이 두 벌이 되지 않게.
다른 것은 둘뿐이다: 좌표 기억을 먼저 버리고(못 읽었던 답이 다시 나오지 않게), 좌표를 여전히 못 읽은 기준 사진은
사진 유사도로 넘기지 않고 손대지 않은 채 둔다."""

from __future__ import annotations

import logging
import threading
from dataclasses import dataclass, field, replace
from typing import Callable, Dict, List, Optional, Tuple

from PyQt6.QtCore import QThread, pyqtSignal

from .. import coords
from ..utils import nas_wait
from .coord_matcher import CoordScheduler

__all__ = ["Part", "Reread", "RereadWorker"]

_LOG = logging.getLogger("aoi.match")


@dataclass
class Part:
    """한 방향(큐가 기준이면 ``"ref"``, 검증이면 ``"val"``)의 답 — 필드는 스케줄러의 것 그대로다."""
    slots: tuple = ()
    results: dict = field(default_factory=dict)
    cannot: dict = field(default_factory=dict)
    pool_unknown: dict = field(default_factory=dict)
    match_coords: dict = field(default_factory=dict)
    number_risk: tuple = ()


@dataclass
class Reread:
    parts: Dict[str, Part] = field(default_factory=dict)
    offset: Optional[Tuple[float, float]] = None      # 이번에 처음 정한 KLA ↔ Camtek 보정값
    undecided: bool = False                           # KLA ↔ Camtek 인데 보정값을 정하지 못했다 — 화면이 알린다
    error: str = ""


class _CoordsOnly(CoordScheduler):
    def _score_fallback(self, slot, refs, vals, done_pairs, total_pairs) -> int:
        return done_pairs


class RereadWorker(QThread):
    """``jobs`` = ``[(방향, [(슬롯, 큐 사진들, 후보 사진들)])]``.  부모 없이 만들고 `start_detached` 로 띄운다."""

    progress = pyqtSignal(int, int)
    done = pyqtSignal(object)

    def __init__(self, jobs: List[tuple], cfg, offset_of: Optional[Callable] = None,
                 warm: Optional[Callable] = None) -> None:
        """``warm`` 은 기억을 버린 뒤 화면이 곧 다시 부를 읽기 — 여기서 먼저 해 두어 화면 스레드가 서버를 읽지 않게 한다."""
        super().__init__()
        self._jobs, self._cfg, self._offset_of, self._warm = jobs, cfg, offset_of, warm
        self._sched: Optional[CoordScheduler] = None
        self._stopped = threading.Event()

    def stop(self) -> None:
        self._stopped.set()
        if self._sched is not None:
            self._sched.stop()

    def run(self) -> None:  # type: ignore[override]
        """서버가 끊기면 여기서도 기다린다 — KLA 판정이 '아님' 으로 보이면 보정 없이 맞춰 짝이 말없이 달라졌다."""
        try:
            with nas_wait.wait_here(nas_wait.Job(self._stopped)):
                self._work()
        except nas_wait.Stopped:
            pass                            # [중지]

    def _work(self) -> None:
        out = Reread()
        try:
            coords.clear_caches(slot_numbers=False)
            cfg = self._cfg
            if self._offset_of is not None:
                out.offset, out.undecided = self._offset_of()
                if out.offset:
                    cfg = replace(cfg, coord_offset=out.offset)
            for side, tasks in self._jobs:
                if self._stopped.is_set():
                    return
                s = self._sched = _CoordsOnly(tasks, cfg=cfg, results={})
                errors: list = []
                s.signals.failed.connect(lambda msg, e=errors: e.append(msg))
                s.signals.progress.connect(lambda d, t: self.progress.emit(d, t))
                s.run()
                if errors:
                    out.error = errors[0]
                    continue
                out.parts[side] = Part(tuple(t[0] for t in tasks), s._results, s.cannot, s.pool_unknown,
                                       s.match_coords, s.number_risk)
            if self._warm is not None:
                self._warm()
        except Exception as exc:
            _LOG.exception("좌표 다시 읽기 실패")
            out.error = str(exc) or exc.__class__.__name__
        if not self._stopped.is_set():
            self.done.emit(out)
