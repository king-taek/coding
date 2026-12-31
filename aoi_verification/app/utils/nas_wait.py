"""서버(사진 폴더)가 끊기면 **이어질 때까지 멈춰 기다렸다 그 자리부터 다시 읽는다** — 화면이 로딩을 띄우고 기다리는 일만.

좌표 · 측정값 · 폴더 코드는 못 읽은 것을 '없는 것' 으로 보고 넘어간다.  그래서 읽는 도중 끊기면 그때 읽던 웨이퍼가 빠지거나
사진이 '매치 없음' 이 됐고, 화면은 까닭을 말하지 않았다(2026-12-31 '서버가 끊기면 기다린다').  읽는 자리에서 기다리면
값이 처음부터 온전하다.

- 기다리는 것은 :func:`wait_here` 안의 스레드뿐이다.  나머지(화면 스레드 · 고르시는 동안 미리 읽기)는 예전처럼 바로 넘어간다.
- 연결이 끊겼다는 윈도우 오류일 때만 기다린다.  없는 파일 · 권한 없음 · 깨진 파일은 예전처럼 바로 넘어간다.
- 끝은 둘뿐이다 — 이어지거나, 화면이 그 일을 멈추거나(:class:`Stopped`).  스스로 포기하지 않는다: '없음' 이라고 답하고 이어 가면
  남은 사진이 전부 조용히 빠진다.  얼마나 기다렸는지는 :func:`waited` 로 화면(``LoadingOverlay``)이 보고 묻는다.
- 폴더는 열리는데 그 파일만 거듭 못 읽으면 연결 문제가 아니다 — 그 파일만 예전처럼 넘어간다.  폴더 목록은 건너뛰지 않는다.
"""

from __future__ import annotations

import ctypes
import errno
import fnmatch
import logging
import os
import stat as _stat
import threading
import time
import weakref
from contextlib import contextmanager
from pathlib import Path
from typing import Callable, Dict, Iterator, Optional, TypeVar

_LOG = logging.getLogger("aoi.nas")
_T = TypeVar("_T")

_PAUSE_S = 0.5
# 폴더는 열리는데 그 파일은 못 읽기를 이만큼 이어서 하면 그 파일의 문제다.  처음 12초는 세지 않는다 — 윈도우는 방금 본 폴더
# 목록을 10초 동안 기억했다가 서버에 묻지 않고 답해(SMB DirectoryCacheLifetime 기본값), 끊겼는데도 폴더가 열린 것처럼 보인다.
_FILE_TRIES = 3
_FILE_S = 12.0
ASK_S = 30.0                # 이만큼 기다리면 화면이 [다시 시도] · [중지] 를 묻는다(``LoadingOverlay``)
_SLOW_S = 5.0               # 답이 없는 읽기는 이만큼 지나야 '기다리는 중' 이다(오류가 오기까지 1분 가까이 걸리기도 한다)

# 연결이 끊겼을 때의 윈도우 오류 번호.  53 · 67 은 파이썬이 FileNotFoundError 로 바꾸므로, 번호를 보지 않으면 '없는 파일'
# 과 구분되지 않는다(``Path.exists()`` 는 조용히 False 다).  6 은 열어 둔 파일이 끊긴 것, 1265 · 1311 · 1394 · 1908 은
# 연결이 막 돌아와 로그인 서버에 아직 못 닿은 것이다.
_LOST = frozenset({6, 51, 53, 54, 55, 57, 58, 59, 64, 67, 70, 71, 121, 240, 1201, 1203, 1222, 1225, 1226, 1229,
                   *range(1231, 1238), 1256, 1265, 1311, 1394, 1908, 2250})
_NO_PATH = 3                # 윗폴더가 없음 — 드라이브(Y:)가 통째로 떨어져도 이 번호다

_here = threading.local()          # .job — 이 스레드가 하는 :class:`Job`(없으면 기다리지 않는다)
_since: Dict[int, float] = {}      # 스레드 → 지금 하는 읽기를 시작한 때(기다리는 일을 하는 스레드만)
_jobs: "weakref.WeakSet[Job]" = weakref.WeakSet()
_jobs_lock = threading.Lock()
_failing: set = set()              # 그중 끊겨서 실패한 적이 있는 스레드

_doserrno = None
if os.name == "nt":
    try:
        _doserrno = ctypes.CDLL("ucrtbase")._get_doserrno
    except (OSError, AttributeError):
        _LOG.warning("윈도우 오류 번호를 읽지 못한다 — 서버가 끊겨도 기다리지 않는 파일이 생긴다", exc_info=True)


class Stopped(BaseException):
    """[중지] · 취소 · 창 닫기 — 파서의 ``except Exception`` 에 걸리지 않고 스레드 맨 위까지 올라간다.

    못 읽은 것을 '없는 파일' 로 답하고 끝내면 그 답이 폴더 캐시에 남아, 바로 다시 시작한 검증이 그 웨이퍼를 잃는다."""


class Job:
    """함께 기다리는 스레드 한 무리(폴더 훑기 하나 · 매칭 하나 · 엑셀 저장 하나) — ``stop`` 이 켜지면 모두 바로 그만둔다.

    ⚠ 일을 버리는 쪽은 **반드시** ``stop`` 을 켠다 — 참조만 버리면 끊긴 서버를 뒤에서 끝없이 기다리고, 다음 로딩이 그것을
    자기 것인 줄 알고 '기다리는 중' 이라 한다."""

    def __init__(self, stop: threading.Event) -> None:
        self.stop = stop
        self.bad: set = set()       # 폴더는 열리는데 그것만 못 읽은 경로 — 다시 기다리지 않는다
        with _jobs_lock:
            _jobs.add(self)


def stop_all() -> None:
    """기다리는 일을 모두 멈춘다 — 앱을 닫을 때."""
    with _jobs_lock:
        jobs = list(_jobs)
    for job in jobs:
        job.stop.set()


@contextmanager
def wait_here(job: Job) -> Iterator[None]:
    """이 안에서 이 스레드는 연결이 끊기면 기다린다."""
    before = _job()
    _here.job = job
    try:
        yield
    finally:
        _here.job = before


def inherit(fn: Callable) -> Callable:
    """다른 스레드에 맡길 ``fn`` — 지금 스레드가 기다리는 일을 하는 중이면 그 스레드도 같은 일로 기다린다."""
    job = _job()
    return fn if job is None else wait_here(job)(fn)


def waiting() -> bool:
    """이 스레드가 :func:`wait_here` 안인가."""
    return _job() is not None


def check_stop() -> None:
    """[중지] 됐으면 :class:`Stopped` — 다른 스레드의 답을 기다리는 동안 부른다."""
    job = _job()
    if job is not None and job.stop.is_set():
        raise Stopped


def _job() -> Optional[Job]:
    return getattr(_here, "job", None)


# ── 화면이 보는 것 ───────────────────────────────────────────────────
def waited() -> float:
    """지금 서버를 몇 초째 기다리고 있나 — 기다리는 것이 없으면 0.  화면 스레드가 부른다."""
    now = time.monotonic()
    return max((now - t for who, t in list(_since.items()) if who in _failing or now - t > _SLOW_S), default=0.0)


def again() -> None:
    """[다시 시도] — 기다린 시간을 처음부터 다시 센다(읽기는 그동안에도 되풀이하고 있다)."""
    now = time.monotonic()
    for who in list(_since):
        if who in _since:
            _since[who] = now


# ── 읽기 ─────────────────────────────────────────────────────────────
def retry(op: Callable[[], _T], path, *, folder: bool = False) -> _T:
    """``op()`` 를 부른다.  연결이 끊겨 실패하면 쉬었다 다시 부르고, 다른 실패는 그대로 올린다.  ``path`` 는 읽는 파일 · 폴더.

    ``folder`` — 폴더 목록을 읽는다.  이것은 건너뛰지 않는다: 폴더 하나가 빠지면 웨이퍼 한 장이 통째로 빠진다."""
    job, me = _job(), threading.get_ident()
    if job is None:
        return op()
    first, opened, outer = 0.0, 0, me not in _since    # 읽기 안에서 또 읽으면 시간은 바깥 것이 센다
    if outer:
        _since[me] = time.monotonic()
    try:
        while True:
            try:
                got = op()
            except OSError as e:
                if not is_lost(e, path) or str(path) in job.bad:       # 번호를 맨 먼저 본다 — 다음 파일 일이 덮어쓴다
                    raise
                _failing.add(me)
                now = time.monotonic()
                first = first or now
                if not folder and now - first >= _FILE_S:
                    opened = opened + 1 if _opens(Path(path).parent) else 0
                if opened >= _FILE_TRIES:
                    _LOG.warning("폴더는 열리는데 이것만 계속 읽지 못해 넘어간다: %s (%s)", path, e)
                    job.bad.add(str(path))
                    raise
                if job.stop.wait(_PAUSE_S):
                    raise Stopped from e
            else:
                if first:
                    _LOG.warning("서버가 끊겨 %.1f초 기다렸다 다시 읽었다: %s", time.monotonic() - first, path)
                return got
    finally:
        _failing.discard(me)
        if outer:
            _since.pop(me, None)


def _opens(folder: Path) -> bool:
    """연결이 살아 있나 — 폴더를 열어 본다."""
    try:
        with os.scandir(folder):
            return True
    except OSError as e:
        return not is_lost(e, folder)


def is_lost(e: BaseException, path=None) -> bool:
    """연결이 끊겨 난 오류인가 — ``path`` 를 주면 드라이브째 안 보이는 것도 끊김으로 본다."""
    if not isinstance(e, OSError):
        return False
    code = getattr(e, "winerror", None)
    if code is None and e.errno in (errno.ENOENT, errno.EINVAL, errno.EBADF):      # open() · read() 의 예외에는 번호가 없다
        code = _last_code()
    if code == _NO_PATH and path is not None:
        root = Path(path).anchor
        return bool(root) and not os.path.isdir(root)
    return code in _LOST


def _last_code() -> int:
    """이 스레드에서 방금 실패한 open() · read() 의 윈도우 오류 번호 — C 런타임이 기억한다(윈도우가 아니면 0).

    같은 경로를 stat 해서 까닭을 물으면 **없는 파일마다** 서버에 한 번씩 더 묻게 된다(Camtek 한 폴더 28 → 45번)."""
    code = ctypes.c_ulong()
    if _doserrno is not None:
        _doserrno(ctypes.byref(code))
    return code.value


def stat(p) -> os.stat_result:
    return retry(lambda: os.stat(p), p)


def read_bytes(p: Path) -> bytes:
    return retry(p.read_bytes, p)


def read_head(p: Path, size: int) -> bytes:
    """파일의 앞 ``size`` 바이트."""
    def read() -> bytes:
        with p.open("rb") as fh:
            return fh.read(size)
    return retry(read, p)


# ── pathlib 와 같은 답 — 연결이 끊겨 안 보이는 것만 '없다' 고 하지 않는다 ────────────────
def exists(p: Path) -> bool:
    return _ask(p, p.exists, lambda mode: True)


def is_file(p: Path) -> bool:
    return _ask(p, p.is_file, _stat.S_ISREG)


def is_dir(p: Path) -> bool:
    return _ask(p, p.is_dir, _stat.S_ISDIR)


def _ask(p: Path, plain: Callable[[], bool], test: Callable[[int], bool]) -> bool:
    if not waiting():
        return plain()
    try:
        return test(stat(p).st_mode)
    except FileNotFoundError:
        return False
    except (OSError, ValueError):
        return plain()                            # 드문 실패의 판단은 pathlib 에 맡긴다


def listing(folder, take: Callable[[os.DirEntry], _T]) -> list:
    """폴더 안의 것마다 ``take(항목)`` — 목록을 **끝까지** 읽은 것만 낸다(중간에 끊기면 처음부터 다시)."""
    def read() -> list:
        with os.scandir(folder) as it:
            return [take(e) for e in it]
    return retry(read, folder, folder=True)


def iterdir(folder: Path) -> list:
    return retry(lambda: list(folder.iterdir()), folder, folder=True)


def glob(folder: Path, pattern: str) -> list:
    """``folder.glob(pattern)`` — 폴더 하나 안의 이름 무늬(``*.ini``)만."""
    if not waiting():
        return list(folder.glob(pattern))
    try:
        return [p for p in iterdir(folder) if fnmatch.fnmatch(p.name, pattern)]
    except (FileNotFoundError, NotADirectoryError, PermissionError):
        return []                                 # pathlib 의 glob 도 이때 빈 목록이다
