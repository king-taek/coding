"""매치 검토를 하시는 동안 뒤에서 — 엑셀에 넣을 Scan 조각과 매치 없음 후보의 유사도 (현택님이 고르신 '검토하시는 동안 뒤에서
해 둔다', 2026-12-31.  코멘트: "이거는 버그가 있을 수 있겠는데").

화면과 결과는 하나도 바뀌지 않는다 — 저장과 매치 없음 검토가 **같은 함수로 낼 답**을 먼저 내 둘 뿐이다.

* **Scan 조각** — 첫 후보에서 바로 잘라 낸 것(``OK``)만 들고 있는다.  '없음' · '못 읽음' 은 들고 있지 않아 저장이 직접 다시 본다.
  저장이 쓰기 전에 폴더가 그대로인지 본다(:meth:`ReviewAhead.finish`).  하나라도 못 읽었거나 폴더가 달라졌으면 **전부 버리고**
  저장이 지금처럼 처음부터 읽는다.
* **유사도** — 매치 없음 검토 전용 보관처(``review_scores``)에만 넣는다.  매칭 점수에는 섞이지 않는다.  못 읽은 쌍은 넣지 않는다.
* 서버가 끊겨도 뒤에서는 기다리지 않는다(``nas_wait`` 는 화면이 로딩을 띄운 일만 기다린다) — 그만두고 저장에 맡긴다.
"""

from __future__ import annotations

import logging
import os
import threading
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Dict, Iterable, List, Tuple

from ..coords.ini_text import read_failures
from ..utils import image_io, nas_wait
from .coord_prefetch import _listing

__all__ = ["ReviewAhead"]

_LOG = logging.getLogger("aoi.export")


def _look(folder: Path) -> tuple:
    """폴더의 지금 모습 — 사진 아닌 파일들과, 사진이 늘거나 줄면 바뀌는 폴더의 고친 때."""
    return _listing(folder), os.stat(folder).st_mtime_ns


def _forget_scans() -> None:
    """여기서 처음 읽는 것(Scan 목록 · 크기 · 픽셀 크기)만 잊는다 — 좌표 · 슬롯 번호까지 잊으면 화면 스레드가 서버를 다시 읽는다."""
    from ..coords import pixel_size, scan_image
    scan_image.clear_caches()
    for fn in vars(pixel_size).values():
        if getattr(fn, "__module__", "") == pixel_size.__name__ and hasattr(fn, "cache_clear"):
            fn.cache_clear()


class ReviewAhead:
    """``photos`` 는 결과에 들어갈 사진, ``pairs`` 는 유사도를 잴 ``(슬롯, 짝 없는 사진, 후보들)``.

    ``known(slot, a, b)`` 는 이미 아는 점수(없으면 None), ``keep(slot, a, b, score)`` 는 검토 전용 보관처에 넣는다.
    앱을 닫으면 함께 끝나는 daemon 스레드라 기다릴 것이 없다."""

    def __init__(self, photos: Iterable[Path], pairs: Iterable[Tuple[str, Path, List[Path]]] = (),
                 known=None, keep=None) -> None:
        folders: dict = {}
        for p in dict.fromkeys(map(Path, photos)):
            folders.setdefault(p.parent, []).append(p)
        self._folders = folders
        self._pairs, self._known, self._keep = list(pairs), known, keep
        self._seen: Dict[Path, tuple] = {}          # 읽기 직전의 폴더 모습
        self._crops: Dict[str, tuple] = {}          # 경로 → 엑셀이 쓰는 (상태, 조각, Scan 파일명)
        self._bad = False
        self._stop = threading.Event()
        self._reader = threading.Thread(target=self._read, name="review-ahead-scan", daemon=True)
        self._scorer = threading.Thread(target=self._score, name="review-ahead-score", daemon=True)

    def start(self) -> None:
        self._reader.start()
        self._scorer.start()

    def stop(self) -> None:
        self._stop.set()

    # -- 엑셀 ----------------------------------------------------------------
    def _read(self) -> None:
        from ..coords import scan_image
        from .exporter import scan_crop
        start = read_failures()                     # 이 스레드에서 센 것
        for folder, photos in self._folders.items():
            try:
                self._seen[folder] = _look(folder)
                has_scan = (folder / scan_image.SCAN_LIST_NAME).is_file()
                for p in photos:
                    if self._stop.is_set():
                        return
                    image_io.get_mid_path(p)        # 화면과 같은 중간 화질 파일 — 이미 있으면 바로 끝난다
                    if not has_scan:
                        continue
                    answer, first = scan_crop(p)
                    if read_failures() != start:
                        raise OSError("못 읽은 파일이 있습니다")
                    if first:
                        self._crops[str(p)] = answer
                if _look(folder) != self._seen[folder]:
                    raise OSError("읽는 사이에 폴더가 달라졌습니다")
            except Exception as e:
                self._bad = True
                _LOG.info("검토하는 동안 읽은 것을 버립니다 — 저장이 처음부터 읽습니다: %s — %s", folder, e)
                return
        _LOG.info("검토하는 동안 Scan 조각 %d장을 준비했습니다", len(self._crops))

    def finish(self) -> Dict[str, tuple]:
        """저장이 읽기 **전에** — 멈춘 뒤, 써도 되는 조각만 돌려준다.  폴더를 다시 보므로 저장 일꾼에서 부른다."""
        self._stop.set()
        while self._reader.is_alive():
            self._reader.join(0.2)
            nas_wait.check_stop()                   # 저장의 [중지] 면 바로 그만둔다
        same = not self._bad
        if same and self._seen:
            try:
                with ThreadPoolExecutor(max_workers=8) as pool:
                    same = list(pool.map(nas_wait.inherit(_look), self._seen)) == list(self._seen.values())
            except OSError:
                same = False
        if same:
            return dict(self._crops)
        if self._seen:                              # 그때 읽은 '없음' 이 폴더 기억에 남아 있을 수 있다
            _forget_scans()
            self._seen.clear()
            _LOG.info("검토하는 동안 폴더가 달라졌거나 못 읽었습니다 — 저장이 처음부터 읽습니다")
        self._crops.clear()
        self._bad = True
        return {}

    # -- 매치 없음 후보 ------------------------------------------------------
    def _score(self) -> None:
        if not self._pairs:
            return
        from ..similarity import pipeline
        for slot, photo, cands in self._pairs:
            base = None
            for c in cands:
                if self._stop.is_set():
                    return
                if self._known(slot, photo, c) is not None:
                    continue
                try:
                    base = base or pipeline.extract(photo)
                    self._keep(slot, photo, c, float(pipeline.score(base, pipeline.extract(c))))
                except Exception as e:              # 검토 창이 직접 다시 잰다
                    _LOG.info("검토하는 동안 유사도를 재지 못함: %s ↔ %s — %s", photo.name, c.name, e)
