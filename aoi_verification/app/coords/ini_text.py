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
import threading
from functools import lru_cache
from pathlib import Path
from typing import Optional

__all__ = ["read_ini_text", "decode_ini_bytes", "note_read_failure", "cache_reads"]

# ── 읽기 실패는 기억하지 않는다 ─────────────────────────────────────────────
# 좌표 파서는 읽기 실패를 삼키고 '없음' 으로 계속 간다.  그 결과를 ``lru_cache`` 가 기억하면 NAS 순단 한 번이
# 앱을 끌 때까지 굳는다.  삼키는 자리는 :func:`note_read_failure` 를 부르고, 캐시는 :func:`cache_reads` 를 쓴다
# — 계산 중에 실패가 한 번이라도 있었으면 (안쪽 캐시의 실패 포함) 결과를 돌려주기만 하고 저장하지 않는다.
_failures = threading.local()
_MISSING_WINERRORS = (None, 2, 3)      # 파일 · 폴더가 원래 없음.  53(네트워크 경로 없음) 등은 순단이다


def note_read_failure(exc: BaseException) -> None:
    """삼킨 예외가 읽기 실패면 센다 — '파일이 원래 없음' 은 세지 않는다(그 결과는 기억해도 된다)."""
    if not isinstance(exc, OSError):
        return
    if isinstance(exc, (FileNotFoundError, NotADirectoryError)) \
            and getattr(exc, "winerror", None) in _MISSING_WINERRORS:
        return
    _failures.n = getattr(_failures, "n", 0) + 1


class _Unsaved(Exception):
    def __init__(self, value) -> None:
        super().__init__()
        self.value = value


def cache_reads(maxsize: int):
    """``lru_cache`` 와 같되, 계산 중에 읽기 실패가 있었으면 결과를 기억하지 않는다."""
    def deco(fn):
        @lru_cache(maxsize=maxsize)
        def cached(*args):
            before = getattr(_failures, "n", 0)
            value = fn(*args)
            if getattr(_failures, "n", 0) != before:
                raise _Unsaved(value)
            return value

        @functools.wraps(fn)
        def wrapper(*args):
            try:
                return cached(*args)
            except _Unsaved as u:
                return u.value
        wrapper.cache_clear = cached.cache_clear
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
        return decode_ini_bytes(path.read_bytes())
    except OSError as e:
        note_read_failure(e)
        return None
