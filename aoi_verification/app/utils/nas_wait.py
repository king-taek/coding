"""NAS 연결이 잠깐 끊기면 **돌아올 때까지 기다렸다 그 파일을 다시 읽는다** — 여럿을 동시에 읽는 일꾼 스레드만.

좌표 · 측정값 코드는 못 읽은 파일을 '없는 파일' 로 보고 넘어간다.  그래서 읽는 도중 연결이 끊기면 그때 읽던 웨이퍼의
사진이 안내 없이 '매치 없음' 이 되거나 번호가 달라진다 — 폴더 8곳을 함께 읽으면 한 번에 8곳이 걸린다.  읽는 자리에서
기다리면 값이 처음부터 온전하다(위험 점검 2026-12-22, ``docs/규칙_배경.md`` '속도').

- 기다리는 것은 :func:`wait_here` 안의 스레드뿐이다.  나머지(화면 스레드 등)는 pathlib 를 그대로 부른 것과 같다.
- 연결이 끊겼다는 윈도우 오류일 때만 기다린다.  없는 파일 · 권한 없음 · 깨진 파일은 예전처럼 바로 넘어간다.
- :data:`LIMIT_S` 초 안에 돌아오지 않으면 그만두고 예전처럼 넘어간다.  그 뒤 :data:`REST_S` 초는 기다리지 않는다
  (파일마다 30초씩 쌓이지 않게).
- [중지] · 취소된 스레드는 '없는 파일' 이라고 답하지 않고 :class:`Stopped` 로 끝난다.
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
from typing import Callable, Iterator, TypeVar

_LOG = logging.getLogger("aoi.nas")
_T = TypeVar("_T")

LIMIT_S = 30.0
REST_S = 60.0
_PAUSE_S = 0.5

# 연결이 끊겼을 때의 윈도우 오류 번호.  53 · 67 은 파이썬이 FileNotFoundError 로 바꾸므로, 번호를 보지 않으면 '없는 파일'
# 과 구분되지 않는다(``Path.exists()`` 는 조용히 False 다).
_LOST = frozenset({51, 53, 54, 55, 59, 64, 67, 71, 121, 240, 1203, 1222, 1225, 1229, *range(1231, 1238), 2250})

_here = threading.local()
_gave_up = float("-inf")           # 기다리다 그만둔 때

_doserrno = None
if os.name == "nt":
    try:
        _doserrno = ctypes.CDLL("ucrtbase")._get_doserrno
    except (OSError, AttributeError):
        _LOG.warning("윈도우 오류 번호를 읽지 못한다 — NAS 가 끊겨도 기다리지 않는 파일이 생긴다", exc_info=True)


class Stopped(BaseException):
    """[중지] · 취소 — 파서의 ``except Exception`` 에 걸리지 않고 스레드 맨 위까지 올라간다.

    못 읽은 것을 '없는 파일' 로 답하고 끝내면 그 답이 폴더 캐시에 남아, 바로 다시 시작한 검증이 그 웨이퍼를 잃는다."""


@contextmanager
def wait_here(stop: threading.Event) -> Iterator[None]:
    """이 안에서 이 스레드는 연결이 끊기면 기다린다 — ``stop`` 이 켜지면([중지] · 취소) 바로 :class:`Stopped` 를 낸다."""
    _here.stop = stop
    try:
        yield
    finally:
        _here.stop = None


def forget() -> None:
    """새 검증 — 앞서 기다리다 그만둔 것을 잊고 다시 기다린다(``coords.clear_caches`` 가 부른다)."""
    global _gave_up
    _gave_up = float("-inf")


def retry(op: Callable[[], _T], path) -> _T:
    """``op()`` 를 부른다.  연결이 끊겨 실패하면 쉬었다 다시 부르고, 다른 실패는 그대로 올린다.  ``path`` 는 기록용."""
    global _gave_up
    since = 0.0
    while True:
        try:
            got = op()
        except OSError as e:
            lost, stop, now = _is_lost(e), getattr(_here, "stop", None), time.monotonic()
            if not lost or stop is None:
                raise
            if not stop.is_set():
                if now - _gave_up < REST_S:
                    raise
                since = since or now
                if now - since > LIMIT_S:
                    _gave_up = now
                    _LOG.warning("NAS 연결을 %.0f초 기다렸지만 돌아오지 않아 그만둔다: %s (%s)", now - since, path, e)
                    raise
            if stop.wait(_PAUSE_S):
                raise Stopped from e
        else:
            if since:
                _LOG.warning("NAS 연결이 끊겨 %.1f초 기다렸다 다시 읽었다: %s", time.monotonic() - since, path)
            return got


def _is_lost(e: OSError) -> bool:
    code = getattr(e, "winerror", None)
    if code is None and e.errno in (errno.ENOENT, errno.EINVAL):      # open() · read() 의 예외에는 번호가 없다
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
    if getattr(_here, "stop", None) is None:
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
    if getattr(_here, "stop", None) is None:
        return list(folder.glob(pattern))
    try:
        return [p for p in iterdir(folder) if fnmatch.fnmatch(p.name, pattern)]
    except (FileNotFoundError, NotADirectoryError, PermissionError):
        return []                                 # pathlib 의 glob 도 이때 빈 목록이다
