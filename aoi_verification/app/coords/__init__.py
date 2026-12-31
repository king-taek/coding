"""좌표 기반 매칭 패키지.

우선순위:
    1. camtek_live  — LIVE 파일명에서 직접 파싱 (가장 빠름, 항상 정확)
    2. camtek_ini   — ColorImageGrabingInfo.ini 파싱
    3. kla_info     — KLA .001 정보 파일 파싱
"""

from __future__ import annotations

import logging
from pathlib import Path
from typing import Optional

from . import camtek_ini, camtek_live, excel_ref, kla_info
from .models import DefectCoord

__all__ = ["resolve", "resolve_batch", "keep_die_frame", "clear_caches", "DefectCoord"]

_LOG = logging.getLogger("aoi.coords")

# die-내부 좌표를 내는 소스 중 **절대좌표로 되돌릴 수 없는** 것들.
# (``camtek_ini`` 는 원시 X/Y 가 INI 에 남아 있어 :func:`resolve_batch` 가 되돌린다.)
_DIE_ONLY = frozenset({"camtek_live", "kla"})


def clear_caches(*, slot_numbers: bool = True) -> None:
    """폴더 단위 캐시를 전부 비운다 — **검증을 새로 시작할 때**와 Overkill · Zone 이 **폴더를 읽을 때** 부른다.

    캐시 키가 폴더 경로뿐이라, 앱을 켠 채 장비가 INI·``.001``·die 맵을 다시 쓰거나
    첫 읽기가 NAS 오류로 실패하면(빈 결과가 캐시된다) 앱을 다시 켤 때까지 옛 값·빈 값을
    썼다.  한 실행 안에서는 캐시가 그대로 효과를 낸다(폴더당 1회 파싱).

    ``slot_numbers=False`` 면 카세트 슬롯 번호는 남긴다 — 실행 도중에 비울 때 쓴다(화면 스레드가 그 값을 바로 다시
    묻는데, 비어 있으면 끊긴 서버를 읽다 창이 멈춘다)."""
    import importlib
    import pkgutil
    import sys
    mods = [importlib.import_module(f"{__name__}.{info.name}") for info in pkgutil.iter_modules(__path__)]
    # 좌표 밖의 폴더 캐시 — 이미 불러온 것만(안 불렀으면 비울 캐시도 없다).  Overkill · Zone 리더와
    # KLA 빈 정보파일 짝짓기(`read_active_slot`)가 예전엔 앱을 다시 켤 때까지 옛 값을 썼다.
    app = __name__.rsplit(".", 1)[0]
    mods += [m for name, m in list(sys.modules.items())
             if m is not None and (name.startswith(f"{app}.threshold.")
                               or name in (f"{app}.models.lot_info", f"{app}.models.time_machine"))]
    for mod in mods:
        for obj in vars(mod).values():
            if callable(getattr(obj, "cache_clear", None)) and \
                    getattr(obj, "__module__", None) == mod.__name__:
                if slot_numbers or obj.__name__ != "read_active_slot":
                    obj.cache_clear()


def resolve(image_path: Path) -> Optional[DefectCoord]:
    """이미지 경로 → DefectCoord. 세 소스를 순서대로 시도, 모두 실패하면 None."""
    coord = excel_ref.resolve(image_path)       # 이전 엑셀에서 풀어 둔 기준 사진
    if coord is not None:
        return coord
    coord = camtek_live.resolve(image_path)
    if coord is not None:
        return coord
    coord = camtek_ini.resolve(image_path)
    if coord is not None:
        return coord
    return kla_info.resolve(image_path)


def resolve_batch(paths, progress=None) -> dict:
    """여러 이미지 경로를 한꺼번에 resolve → {path: DefectCoord | None}.

    ``progress(done, total)`` 을 주면 해석 진행을 알린다(로딩바용 — 폴더마다 첫 장은
    INI 파싱으로 느리고 나머지는 캐시 적중이라, 수천 장이면 busy 로는 멈춘 듯 보인다).

    INI/KLA 파일은 폴더별로 한 번만 파싱(lru_cache 활용)하므로
    같은 폴더 내 여러 이미지를 반복 파싱하지 않는다.

    ★ **한 실행 안에서 Camtek 좌표 프레임을 통일한다.**  die pitch 검산은 웨이퍼 폴더마다
    독립이라, ref 웨이퍼는 통과하고 val 웨이퍼는 실패할 수 있다.  그러면 한쪽은 die-내부
    (``row = row_total − y_index``), 다른 쪽은 절대좌표(``row = −Row``)가 돼
    ``(col,row) ±1`` 이웃 게이트가 절대 안 맞고 **그 슬롯이 통째로 '매치 실패'** 가 된다.
    섞이면 통과한 쪽도 절대좌표로 내려 양쪽을 맞춘다(정확도가 낮은 쪽으로 맞추는 게 아니다 —
    절대좌표 비교는 die-내부보다 오히려 엄격하다).
    """
    result: dict = {}
    paths = list(paths)
    total = len(paths)
    for i, p in enumerate(paths, start=1):
        result[p] = resolve(p)
        if progress is not None and (i % 50 == 0 or i == total):
            progress(i, total)

    sources = {c.source for c in result.values() if c is not None}

    stuck = _DIE_ONLY & sources
    if stuck and "camtek_abs" in sources:
        _LOG.warning(
            "이 실행에 die-내부 좌표(%s)와 절대 wafer 좌표가 섞여 있습니다. "
            "이 소스들은 절대 좌표를 갖고 있지 않아 통일할 수 없어 그 조합은 "
            "매칭되지 않습니다. Camtek 폴더의 die 기하를 못 찾은 것이 원인이니 "
            "dev/diagnose_die_geometry.py 로 확인하세요.", ", ".join(sorted(stuck)))
    if not {"camtek_ini", "camtek_abs"} <= sources:
        return result

    _LOG.warning(
        "이 실행에 die pitch 를 확정한 Camtek 폴더와 못 한 폴더가 섞여 있습니다. "
        "좌표 프레임이 달라 매칭이 전멸하므로 **전부 절대 wafer 좌표로 통일**합니다"
        "(매칭은 정상, die 단위 표기만 불가). die 기하를 못 찾은 폴더는 "
        "dev/diagnose_die_geometry.py 로 확인하세요.")
    for p, c in result.items():
        if c is None or c.source != "camtek_ini":
            continue
        raw = camtek_ini.load_raw_folder(p.parent).get(p.stem.lower())
        result[p] = camtek_ini.abs_coord(*raw) if raw is not None else None
    return result


def keep_die_frame(coords: dict, slots) -> tuple[dict, frozenset]:
    """:func:`resolve_batch` 의 결과에서 **상대가 KLA · Conder 뿐인 슬롯**만 die-내부 좌표로 둔다 → (새 좌표, 뺀 사진).

    ``slots`` 는 슬롯마다 ``(기준 경로들, 검증 경로들)``.  :func:`resolve_batch` 는 die 크기를 못 읽은 Camtek 폴더가
    하나라도 있으면 실행 전체를 절대좌표로 내린다.  KLA · Conder 에는 절대좌표가 없어, 그러면 멀쩡한 웨이퍼까지
    모두 매치 0 이 됐다(2026-12-31 재현).  절대좌표로는 어차피 하나도 맞을 수 없는 그 슬롯에서만:

    · die 크기를 아는 폴더의 사진은 원래 die-내부 좌표로 되돌리고
    · 모르는 폴더의 사진은 좌표를 ``None`` 으로 비워 비교에서 뺀다(둘째 값 — '좌표 기준이 다름').

    짝짓기는 슬롯 안에서만 하므로 한 슬롯의 Camtek 좌표 틀은 여전히 하나다.  양쪽 다 Camtek 사진이 있는 슬롯은
    손대지 않는다 — 결과가 한 값도 달라지지 않는다."""
    def source(p):
        return getattr(coords.get(p), "source", None)

    out, off = coords, set()
    for sides in slots:
        for mine, other in (sides, reversed(sides)):
            absolute = [p for p in mine if source(p) == "camtek_abs"]
            theirs = {source(p) for p in other} - {None}
            if not absolute or not theirs or not theirs <= _DIE_ONLY:
                continue
            if out is coords:
                out = dict(coords)
            for p in absolute:
                c = resolve(p)                  # 폴더마다 기억한 값 — 다시 읽지 않는다
                if c is not None and c.source == "camtek_ini":
                    out[p] = c
                else:
                    out[p] = None
                    off.add(p)
    if out is not coords:
        _LOG.warning("상대가 KLA · Conder 인 웨이퍼는 die 단위 좌표로 비교합니다 — die 크기를 못 읽은 사진 %d장만 뺍니다",
                     len(off))
    return out, frozenset(off)
