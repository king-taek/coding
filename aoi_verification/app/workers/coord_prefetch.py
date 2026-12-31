"""선별하는 동안 좌표 파일을 뒤에서 미리 읽는다 (현택님이 고르신 '고르는 동안 먼저 읽기', 2026-12-31).

매칭은 [선택 종료] 뒤에야 웨이퍼 폴더를 하나씩 읽었다(폴더당 0.8초, 50폴더면 약 41초).  좌표 파서는 폴더마다 한 번
읽은 답을 기억하므로(``ini_text.cache_reads``), 고르시는 동안 같은 함수를 먼저 불러 두기만 하면 매칭이 기억에서 꺼내 쓴다.

* **답을 넘기지 않는다** — 매칭의 계산 · 순서 · 기준은 그대로다.  덜 읽었으면 매칭이 남은 폴더를 지금처럼 읽는다.
* **하나라도 못 읽으면 기억을 모두 버리고 그만둔다** — 서버가 끊긴 순간에 읽은 것이 매칭에 섞이지 않는다.  매칭이
  지금처럼 처음부터 읽는다.
"""

from __future__ import annotations

import logging
import threading
from pathlib import Path
from typing import Iterable, List, Tuple

from .. import coords
from ..coords import kla_info, scan_start
from ..coords.ini_text import read_failures

__all__ = ["CoordPrefetch"]

_LOG = logging.getLogger("aoi.coords")


class CoordPrefetch:
    """``paths`` 의 폴더를 준 순서대로 하나씩 읽는다.  앱을 닫으면 함께 끝나는 daemon 스레드라 기다릴 것이 없다."""

    def __init__(self, paths: Iterable[Path]) -> None:
        folders: dict = {}
        for p in paths:
            folders.setdefault(p.parent, []).append(p)
        self._folders: List[Tuple[Path, List[Path]]] = list(folders.items())
        self._stop = threading.Event()
        self._thread = threading.Thread(target=self._run, name="coord-prefetch", daemon=True)

    def start(self) -> None:
        self._thread.start()

    def stop(self) -> None:
        """그만 읽는다 — 읽던 폴더 하나는 마저 읽고 끝난다(못 읽은 답은 기억에 남지 않아 늦게 끝나도 해가 없다)."""
        self._stop.set()

    def _run(self) -> None:
        for i, (folder, photos) in enumerate(self._folders):
            if self._stop.is_set():
                return
            before = read_failures()                # 이 스레드에서 센 것
            try:
                for p in photos:
                    coords.resolve(p)
                kla_info.read_wafer_id(folder)      # 매칭 직전의 KLA 확인
                scan_start.scan_start(folder)       # 두 스캔의 번호 출발점
                failed = read_failures() != before
            except Exception:
                _LOG.warning("좌표 미리 읽기 실패: %s", folder, exc_info=True)
                failed = True
            if failed:
                coords.clear_caches()
                _LOG.info("좌표를 미리 읽다가 못 읽은 폴더가 있어 모두 버립니다 — 매칭이 처음부터 읽습니다: %s", folder)
                return
        _LOG.info("좌표 미리 읽기 끝 — 폴더 %d곳", len(self._folders))
