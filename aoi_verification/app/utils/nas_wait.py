"""NAS 연결이 잠깐 끊기면 **돌아올 때까지 기다렸다 그 파일을 다시 읽는다** — 매칭 · 엑셀 저장 같은 일꾼 스레드만.

좌표 · 측정값 코드는 못 읽은 파일을 '없는 파일' 로 보고 넘어간다.  그래서 읽는 도중 연결이 끊기면 그때 읽던 웨이퍼의
사진이 안내 없이 '매치 없음' 이 되거나 번호가 달라진다 — 폴더 8곳을 함께 읽으면 한 번에 8곳이 걸린다.  읽는 자리에서
기다리면 값이 처음부터 온전하다(위험 점검 2026-12-22, ``docs/규칙_배경.md`` '속도').

- 기다리는 것은 :func:`wait_here` 안의 스레드뿐이다.  나머지(화면 스레드 등)는 pathlib 를 그대로 부른 것과 같다.
- 연결이 끊겼다는 윈도우 오류일 때만 기다린다.  없는 파일 · 권한 없음 · 깨진 파일은 예전처럼 바로 넘어간다.
- [중지] · 취소면 바로 :class:`Stopped`, :data:`LIMIT_S` 초 안에 돌아오지 않으면 :class:`Lost` 로 **그 일 전체를** 끝낸다 —
  '없는 파일' 이라고 답하고 이어 가면 남은 사진이 전부 조용히 빠진 결과가 나온다.
- 폴더는 열리는데 그 파일만 계속 못 읽으면 연결 문제가 아니다 — 그 파일만 예전처럼 넘어간다.
"""

from __future__ import annotations

import ctypes
import errno
import fnmatch
import logging
import os
import stat
import threading
import time
from contextlib import contextmanager
from pathlib import Path
from typing import Callable, Iterator, Optional, TypeVar

from .. import i18n

_LOG = logging.getLogger("aoi.nas")
_T = TypeVar("_T")

LIMIT_S = 30.0
_PAUSE_S = 0.5
_FILE_TRIES = 3             # 폴더는 열리는데 그 파일은 못 읽기를 이만큼 되풀이하면 연결이 아니라 그 파일의 문제다

# 연결이 끊겼을 때의 윈도우 오류 번호.  53 · 67 은 파이썬이 FileNotFoundError 로 바꾸므로, 번호를 보지 않으면 '없는 파일'
# 과 구분되지 않는다(``Path.exists()`` 는 조용히 False 다).  6 은 열어 둔 파일이 끊긴 것, 1265 · 1311 · 1394 · 1908 은
# 연결이 막 돌아와 로그인 서버에 아직 못 닿은 것이다.
_LOST = frozenset({6, 51, 53, 54, 55, 57, 58, 59, 64, 67, 70, 71, 121, 240, 1201, 1203, 1222, 1225, 1226, 1229,
                   *range(1231, 1238), 1256, 1265, 1311, 1394, 1908, 2250})

_here = threading.local()          # .job — 이 스레드가 하는 :class:`Job`(없으면 기다리지 않는다)

_doserrno = None
if os.name == "nt":
    try:
        _doserrno = ctypes.CDLL("ucrtbase")._get_doserrno
    except (OSError, AttributeError):
        _LOG.warning("윈도우 오류 번호를 읽지 못한다 — NAS 가 끊겨도 기다리지 않는 파일이 생긴다", exc_info=True)


class Stopped(BaseException):
    """[중지] · 취소 — 파서의 ``except Exception`` 에 걸리지 않고 스레드 맨 위까지 올라간다.

    못 읽은 것을 '없는 파일' 로 답하고 끝내면 그 답이 폴더 캐시에 남아, 바로 다시 시작한 검증이 그 웨이퍼를 잃는다."""


class Lost(BaseException):
    """기다려도 연결이 돌아오지 않았다 — ``str()`` 이 화면에 보일 문구다.

    ``BaseException`` 인 까닭은 :class:`Stopped` 와 같다.  :func:`wait_here` 를 켠 쪽이 받아서 사용자에게 알린다."""


class Job:
    """함께 기다리는 스레드 한 무리(좌표 매칭 하나 · 엑셀 저장 하나) — ``stop``([중지] · 취소)이 켜지거나 하나가
    기다리다 포기하면 모두 바로 그만둔다.

    ``bad`` 는 폴더는 열리는데 그것만 못 읽은 경로 — 다시 기다리지 않는다.  다른 일 안에서 만들면 바깥 일의 것을 함께
    쓰고, 기준 사진마다 새 일꾼을 띄우는 기본 모드는 화면이 한 검증 내내 같은 것을 준다(안 그러면 깨진 사진 하나를
    기준 사진마다 30초씩 다시 기다린다)."""

    def __init__(self, stop: threading.Event, bad: Optional[set[str]] = None) -> None:
        outer = _job()
        self.stop = stop
        self.lost = False
        self.bad: set[str] = bad if bad is not None else outer.bad if outer is not None else set()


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
    """스레드 풀에 맡길 ``fn`` — 지금 스레드가 기다리는 일을 하는 중이면 풀의 스레드도 같은 일로 기다린다."""
    job = _job()
    return fn if job is None else wait_here(job)(fn)


def waiting() -> bool:
    """이 스레드가 :func:`wait_here` 안인가."""
    return _job() is not None


def asked_to_stop() -> bool:
    """[중지] 가 켜졌나 — 다른 스레드의 결과를 기다리는 동안 본다."""
    job = _job()
    return job is not None and job.stop.is_set()


def _job() -> Optional[Job]:
    return getattr(_here, "job", None)


def retry(op: Callable[[], _T], path) -> _T:
    """``op()`` 를 부른다.  연결이 끊겨 실패하면 쉬었다 다시 부르고, 다른 실패는 그대로 올린다.  ``path`` 는 읽는 파일 · 폴더."""
    since, tries = 0.0, 0
    while True:
        try:
            got = op()
        except OSError as e:
            lost, job = _is_lost(e), _job()        # 번호를 맨 먼저 본다 — 다음 파일 일이 덮어쓴다
            if not lost or job is None or str(path) in job.bad:
                raise
            now = time.monotonic()
            since = since or now
            if now - since > LIMIT_S and not job.lost:
                if _opens(Path(path).parent):
                    tries += 1
                    if tries == _FILE_TRIES:
                        _LOG.warning("폴더는 열리는데 이것만 계속 읽지 못해 넘어간다: %s (%s)", path, e)
                        job.bad.add(str(path))
                        raise
                else:
                    _LOG.warning("NAS 연결을 %.0f초 기다렸지만 돌아오지 않았다: %s (%s)", now - since, path, e)
                    job.lost = True
            if job.lost:
                raise Lost(i18n.KO.NAS_LOST_FMT.format(sec=int(LIMIT_S))) from e
            if job.stop.wait(_PAUSE_S):
                raise Stopped from e
        else:
            if since:
                _LOG.warning("NAS 연결이 끊겨 %.1f초 기다렸다 다시 읽었다: %s", time.monotonic() - since, path)
            return got


def _opens(folder: Path) -> bool:
    """연결이 살아 있나 — 폴더를 열어 본다."""
    try:
        with os.scandir(folder):
            return True
    except OSError as e:
        return not _is_lost(e)


def _is_lost(e: OSError) -> bool:
    code = getattr(e, "winerror", None)
    if code is None and e.errno in (errno.ENOENT, errno.EINVAL, errno.EBADF):      # open() · read() 의 예외에는 번호가 없다
        code = _last_code()
    return code in _LOST


def _last_code() -> int:
    """이 스레드에서 방금 실패한 open() · read() 의 윈도우 오류 번호 — C 런타임이 기억한다(윈도우가 아니면 0).

    같은 경로를 stat 해서 까닭을 물으면 **없는 파일마다** NAS 에 한 번씩 더 묻게 된다(Camtek 한 폴더 28 → 45번)."""
    code = ctypes.c_ulong()
    if _doserrno is not None:
        _doserrno(ctypes.byref(code))
    return code.value


# ── pathlib 와 같은 답 — 연결이 끊겨 안 보이는 것만 '없다' 고 하지 않는다 ────────────────
def exists(p: Path) -> bool:
    return _ask(p, p.exists, lambda mode: True)


def is_file(p: Path) -> bool:
    return _ask(p, p.is_file, stat.S_ISREG)


def is_dir(p: Path) -> bool:
    return _ask(p, p.is_dir, stat.S_ISDIR)


def _ask(p: Path, plain: Callable[[], bool], test: Callable[[int], bool]) -> bool:
    if not waiting():
        return plain()
    try:
        return test(retry(p.stat, p).st_mode)
    except FileNotFoundError:
        return False
    except (OSError, ValueError):
        return plain()                            # 드문 실패의 판단은 pathlib 에 맡긴다


def iterdir(folder: Path) -> list[Path]:
    return retry(lambda: list(folder.iterdir()), folder)


def glob(folder: Path, pattern: str) -> list[Path]:
    """``folder.glob(pattern)`` — 폴더 하나 안의 이름 무늬(``*.ini``)만."""
    if not waiting():
        return list(folder.glob(pattern))
    try:
        return [p for p in iterdir(folder) if fnmatch.fnmatch(p.name, pattern)]
    except (FileNotFoundError, NotADirectoryError, PermissionError):
        return []                                 # pathlib 의 glob 도 이때 빈 목록이다
