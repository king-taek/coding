"""선별하는 동안 좌표 파일을 뒤에서 미리 읽는다 (현택님이 고르신 '고르는 동안 먼저 읽기', 2026-12-31).

매칭은 [선택 종료] 뒤에야 웨이퍼 폴더를 하나씩 읽었다(폴더당 0.8초, 50폴더면 약 41초).  좌표 파서는 폴더마다 한 번
읽은 답을 기억하므로(``ini_text.cache_reads``), 고르시는 동안 같은 함수를 먼저 불러 두기만 하면 매칭이 기억에서 꺼내 쓴다.

* **답을 넘기지 않는다** — 매칭의 계산 · 순서 · 기준은 그대로다.  덜 읽었으면 매칭이 남은 폴더를 지금처럼 읽는다.
* **믿을 수 없으면 기억을 모두 버린다** — 매칭이 지금처럼 처음부터 읽는다.  버리는 때는 둘이다: 하나라도 못 읽었을 때, 그리고
  **읽기 앞뒤로 폴더의 파일 목록이 다를 때**.  '파일 없음' 은 읽기 실패로 세지 않아서(``ini_text``), 폴더가 잠깐 안 보이거나
  장비가 정보파일을 아직 쓰는 중이면 빈 답이 기억된다.  그래서 [선택 종료] 때 읽은 폴더를 한 번 더 본다(:meth:`finish`).
* **뒤에서는 기다리지 않는다** — 서버가 끊기면 그 자리에서 버리고 끝난다(:mod:`~..utils.nas_wait` 의 기다리기를 켜지 않는다).
  이어질 때까지 기다리는 것은 로딩이 떠 있는 :meth:`finish` 뿐이고, 그때는 [중지] 가 바로 먹는다.
"""

from __future__ import annotations

import logging
import threading
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Dict, Iterable, List, Tuple

from .. import config, coords
from ..coords import kla_info, scan_start
from ..coords.ini_text import read_failures
from ..utils import nas_wait

__all__ = ["CoordPrefetch"]

_LOG = logging.getLogger("aoi.coords")


def _listing(folder: Path) -> frozenset:
    """폴더와 그 윗폴더(LOT — 맵 ``.txt``)에 있는 **사진 아닌 파일**의 이름 · 크기 · 고친 때.  못 열면 ``OSError``."""
    def look(e) -> tuple | None:
        if config.CONFIG.is_image(e.name) or not e.is_file():
            return None
        st = e.stat()
        return e.name, st.st_size, st.st_mtime_ns

    return frozenset((str(d), *x) for d in (folder, folder.parent)
                     for x in nas_wait.listing(d, look) if x is not None)


class CoordPrefetch:
    """``paths`` 의 폴더를 준 순서대로 하나씩 읽는다.  앱을 닫으면 함께 끝나는 daemon 스레드라 기다릴 것이 없다."""

    def __init__(self, paths: Iterable[Path]) -> None:
        folders: dict = {}
        for p in paths:
            folders.setdefault(p.parent, []).append(p)
        self._folders: List[Tuple[Path, List[Path]]] = list(folders.items())
        self._seen: Dict[Path, frozenset] = {}      # 읽기 직전의 폴더 모습
        self._stop = threading.Event()
        self._thread = threading.Thread(target=self._run, name="coord-prefetch", daemon=True)

    def start(self) -> None:
        self._thread.start()

    def stop(self) -> None:
        """그만 읽는다 — 읽던 사진 하나는 마저 읽는다.  읽은 것을 쓰려면 이어서 :meth:`finish` 를 부른다."""
        self._stop.set()

    def finish(self) -> None:
        """매칭이 읽기 **전에** — 멈춘 뒤, 읽은 폴더가 그 뒤로 달라졌으면 기억을 모두 버린다.

        폴더마다 목록을 다시 보므로 화면 스레드에서 부르지 않는다."""
        self.stop()
        nas_wait.retry(self._join, self._thread.name)      # 끊긴 서버의 답을 기다리는 동안에도 '기다리는 중' 이 보인다
        if not self._seen:
            return
        try:
            with ThreadPoolExecutor(max_workers=8) as pool:
                same = list(pool.map(nas_wait.inherit(_listing), self._seen)) == list(self._seen.values())
        except OSError:
            same = False
        if not same:
            self._drop("고르시는 동안 폴더가 달라졌습니다")

    def _join(self) -> None:
        """읽던 답이 매칭 도중에 기억으로 들어오지 않게 끝나기를 기다린다 — [중지] 면 바로 그만둔다."""
        while self._thread.is_alive():
            self._thread.join(0.2)
            nas_wait.check_stop()

    def _drop(self, why: str) -> None:
        self._seen.clear()
        coords.clear_caches()
        _LOG.info("미리 읽은 좌표를 모두 버립니다 — 매칭이 처음부터 읽습니다: %s", why)

    def _run(self) -> None:
        start = read_failures()                     # 이 스레드에서 센 것

        def check() -> None:
            if read_failures() != start:
                raise OSError("못 읽은 파일이 있습니다")
        for folder, photos in self._folders:
            try:
                self._seen[folder] = _listing(folder)
                for p in photos:
                    if self._stop.is_set():
                        return
                    coords.resolve(p)
                    check()                         # 첫 실패에서 바로 — 못 읽은 답은 두 번째부터 잠깐 기억된다(cache_reads)
                kla_info.read_wafer_id(folder)      # 매칭 직전의 KLA 확인
                scan_start.scan_start(folder)       # 두 스캔의 번호 출발점
                check()
                if _listing(folder) != self._seen[folder]:
                    raise OSError("읽는 사이에 폴더가 달라졌습니다")
            except Exception as e:
                self._drop(f"{folder} — {e}")
                return
        _LOG.info("좌표 미리 읽기 끝 — 폴더 %d곳", len(self._folders))
