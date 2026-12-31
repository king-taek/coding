"""장비가 쓴 INI/텍스트 파일을 **인코딩에 관계없이** 읽는다.

``read_text(encoding="utf-8", errors="replace")`` 로만 읽으면 UTF-16 파일이
**예외 없이** 깨진 문자열이 되어 정규식이 하나도 안 맞는다.  그러면 호출부는
'파일이 없다/내용이 없다' 와 구분할 수 없고, 실제로 그 때문에
``ColorImageGrabingInfo.ini`` 가 멀쩡히 있는데 좌표가 0건으로 나오는 사고가 났다.

(UTF-16LE 의 ``X=1`` 은 ``X\\x00=\\x001`` 로 디코드되는데, ``\\x00`` 은 유효한 UTF-8 이라
치환문자조차 안 남고 ``^(\\w+)\\s*=`` 같은 패턴이 조용히 빗나간다.)

BOM 으로 UTF-16 을 판별하고, 아니면 UTF-8(BOM 허용) → 그래도 안 되면 관대하게 읽는다.
전 구간 fail-safe — 못 읽으면 ``None``.
"""

from __future__ import annotations

import functools
import os
import re
import stat
import threading
import time
from functools import lru_cache
from pathlib import Path
from typing import Optional

from ..utils import nas_wait

__all__ = ["read_ini_text", "decode_ini_bytes", "note_read_failure", "read_failures", "pool_map", "is_file", "cache_reads"]

# ── 읽기 실패는 기억하지 않는다 ─────────────────────────────────────────────
# 좌표 파서는 읽기 실패를 삼키고 '없음' 으로 계속 간다.  그 결과를 ``lru_cache`` 가 기억하면 NAS 순단 한 번이
# 앱을 끌 때까지 굳는다.  삼키는 자리는 :func:`note_read_failure` 를 부르고, 캐시는 :func:`cache_reads` 를 쓴다
# — 계산 중에 실패가 한 번이라도 있었으면 (안쪽 캐시의 실패 포함) 결과를 돌려주기만 하고 저장하지 않는다.
_failures = threading.local()
_MISSING_WINERRORS = (None, 2, 3)      # 파일 · 폴더가 원래 없음.  53(네트워크 경로 없음) 등은 순단이다
_RETRY_S = 5.0                         # 두 번 이어 못 읽은 것은 이만큼(또는 걸린 시간의 10배) 뒤에 다시 읽는다


def note_read_failure(exc: BaseException) -> None:
    """삼킨 예외가 읽기 실패면 센다 — '파일이 원래 없음' 은 세지 않는다(그 결과는 기억해도 된다)."""
    if not isinstance(exc, OSError):
        return
    if isinstance(exc, (FileNotFoundError, NotADirectoryError)) \
            and getattr(exc, "winerror", None) in _MISSING_WINERRORS:
        return
    _failures.n = getattr(_failures, "n", 0) + 1


def read_failures() -> int:
    """이 스레드에서 지금까지 센 읽기 실패 수 — 앞뒤로 견주면 '비었다' 와 '못 읽었다' 를 가른다."""
    return getattr(_failures, "n", 0)


def pool_map(pool, fn, items) -> list:
    """``list(pool.map(fn, items))`` — 다른 스레드에서 센 읽기 실패를 **부른 스레드**로 옮겨 센다(실패 수는 스레드마다다).
    안 옮기면 바깥의 :func:`cache_reads` 와 미리 읽기가 못 읽은 답을 온전한 줄 안다."""
    def one(x):
        before = read_failures()
        return fn(x), read_failures() - before
    got = list(pool.map(one, items))
    _failures.n = read_failures() + sum(n for _v, n in got)
    return [v for v, _n in got]


def is_file(path) -> bool:
    """``Path.is_file`` 과 같되, NAS 가 끊겨 '없음' 으로 보인 것은 읽기 실패로 센다(:func:`note_read_failure`)."""
    try:
        return stat.S_ISREG(nas_wait.stat(path).st_mode)
    except OSError as e:
        note_read_failure(e)
        return False


class _Unsaved(Exception):
    def __init__(self, value) -> None:
        super().__init__()
        self.value = value


def cache_reads(maxsize: int):
    """``lru_cache`` 와 같되, 계산 중에 읽기 실패가 있었으면 결과를 기억하지 않는다.

    늘 못 읽는 파일(권한 없음 · 잠김)이 있는 폴더는 사진마다 처음부터 다시 계산하게 된다(5,000장에 1분) — 이어서
    두 번 실패한 것만 잠깐 기억한다.  그동안에도 실패로 세어 바깥 캐시가 저장하지 않게 한다.

    서버가 끊기면 기다리는 일(:mod:`~..utils.nas_wait`)은 이 잠깐의 기억을 쓰지 않는다 — 기다리지 않는 화면이 끊긴 순간에
    남긴 '못 읽음' 을 그대로 받으면 그 웨이퍼가 기다림 없이 빠진다."""
    def deco(fn):
        failed: dict = {}              # 인자 → (이 시각까지 기억 | None = 한 번 실패, 그때 값, 기다리던 일이 남겼나)

        @lru_cache(maxsize=maxsize)
        def cached(*args):
            before = read_failures()
            value = fn(*args)
            if read_failures() != before:
                raise _Unsaved(value)
            return value

        @functools.wraps(fn)
        def wrapper(*args):
            hit = failed.get(args)
            t0 = time.monotonic()
            if hit is not None and hit[0] is not None and t0 < hit[0] and (hit[2] or not nas_wait.waiting()):
                _failures.n = getattr(_failures, "n", 0) + 1
                return hit[1]
            try:
                value = cached(*args)
            except _Unsaved as u:
                now = time.monotonic()
                if len(failed) >= maxsize:
                    failed.clear()
                failed[args] = (None if hit is None else now + max(_RETRY_S, 10 * (now - t0)), u.value,
                                nas_wait.waiting())
                return u.value
            failed.pop(args, None)
            return value

        def clear() -> None:
            failed.clear()
            cached.cache_clear()
        wrapper.cache_clear = clear
        wrapper.cache_info = cached.cache_info
        return wrapper
    return deco


def decode_ini_bytes(data: bytes) -> str:
    """INI 바이트 → 텍스트.  UTF-16(BOM) → UTF-8(BOM 허용) → 관대하게."""
    if data[:2] in (b"\xff\xfe", b"\xfe\xff"):
        try:
            return data.decode("utf-16")
        except ValueError:
            pass
    try:
        return data.decode("utf-8-sig")
    except UnicodeDecodeError:
        return data.decode("utf-8", errors="replace")


def read_ini_text(path: Path) -> Optional[str]:
    """INI 파일 → 텍스트.  못 읽으면 ``None``."""
    try:
        return decode_ini_bytes(nas_wait.read_bytes(path))
    except OSError as e:
        note_read_failure(e)
        return None


def scan_id_names(paths, name_key: str, id_key: str) -> dict:
    """ini 들의 섹션마다 (``name_key``, ``id_key``) 쌍 → {번호: 이름}.  먼저 읽은 것이 이긴다."""
    name_re = re.compile(rf"(?im)^\s*{name_key}[ \t]*=[ \t]*(\S.*?)\s*$")
    id_re = re.compile(rf"(?im)^\s*{id_key}[ \t]*=[ \t]*(\d+)")
    out: dict = {}
    for p in paths:
        try:
            txt = read_ini_text(p) or ""
        except OSError:
            continue
        for body in re.split(r"\[[^\]]*\]", txt):
            nm = name_re.search(body)
            num = id_re.search(body)
            if nm and num:
                out.setdefault(int(num.group(1)), nm.group(1).strip())
    return out
