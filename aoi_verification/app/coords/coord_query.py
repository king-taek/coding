"""좌표로 찾기 — 손으로 적은 die 좌표에 맞는 사진을 고른다(순수 로직, Qt 없음).

Defect 추출 Setup 에서 ``col`` · ``row`` · ``x`` · ``y`` 를 적으면 폴더의 모든 slot 에서 그 자리의
사진만 선별 화면으로 넘긴다(사용자 결정 2026-12-21 · 22).  적지 않은 값은 조건에서 빠진다.

판정(:func:`distance`):

==================  ==============================  ====================================
적은 값              뜻                              판정
==================  ==============================  ====================================
x, y                모든 die 의 같은 자리            die 안 거리 ≤ 허용 오차
col, row            그 die 의 Defect 전부            번호가 정확히 같음
col, row, x, y      그 die 의 그 자리                번호 차이 ±1 이내 + 거리 ≤ 허용 오차
x 만 · y 만         세로줄 · 가로줄                  그 축 차이 ≤ 허용 오차
col 만 · row 만     그 열 · 그 행                    그 번호가 정확히 같음
==================  ==============================  ====================================

* 번호 ±1(:data:`~.models.DIE_GATE`)은 **넷 다 적었을 때만** 허용한다 — 좌표 매칭
  (`coord_matcher._match_neighbors`)과 같은 규칙이다.  ``col`` · ``row`` 만 적었을 때 ±1 을 허용하면
  die 9칸이 다 나온다.
* ``col`` · ``row`` 는 **화면 번호**(``screen_col`` · ``screen_row``)와 비교한다 — 사용자는 장비 화면 ·
  사진 정보에서 본 번호를 적는다(시프트가 있는 레시피는 실제 die 번호와 다르다).
* ``basis`` 는 적은 ``x`` · ``y`` 를 **어느 장비 화면에서 봤는가**다.

  - Camtek 기준: ``DefectCoord.x/y`` 와 비교한다(KLA 사진도 이 값은 Camtek 방식으로 바꾼 값이다).
  - KLA 기준: KLA 사진은 원본 ``native_x/native_y``(XREL · YREL)와 비교한다.  Camtek 사진은
    ``y`` 를 ``die 간격 − y`` 로 바꿔 비교한다(`kla_info` 변환의 역) — 그 폴더의 die 간격을
    모르면 판정하지 않고 :attr:`SearchResult.no_pitch` 에 센다.
  - ⚠ 기준과 사진의 장비가 다르면 두 장비의 기준점 어긋남(TB500 RDL4 ≈ +87, −91 µm) · Notch 방향을
    **맞추지 않는다**.  그 보정은 기준 · 검증 짝으로 실행마다 추정하는 값이고(`calibration`) 여기엔
    짝이 없다.  상수로 넣지 마라(CLAUDE.md) — :attr:`SearchResult.cross` 로 세어 경고만 띄운다.
  - ``col`` · ``row`` 는 기준과 상관없이 앱이 보여 주는 번호다(KLA 장비 자체 번호가 아니다).

* 절대좌표(``camtek_abs``)는 die 번호 · die 안 좌표가 아니라 판정할 수 없다 — 좌표 없는 사진과
  함께 :attr:`SearchResult.no_coord` 에 센다.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Mapping, Optional, Sequence

from .. import config
from .models import DIE_GATE, DefectCoord

__all__ = ["BASIS_CAMTEK", "BASIS_KLA", "CoordQuery", "SearchResult",
           "distance", "search", "pitch_y_of"]

BASIS_CAMTEK = "camtek"
BASIS_KLA = "kla"


@dataclass(frozen=True)
class CoordQuery:
    """찾을 자리 — ``None`` 은 '상관없음'."""
    col: Optional[int] = None
    row: Optional[int] = None
    x: Optional[float] = None
    y: Optional[float] = None
    basis: str = BASIS_CAMTEK
    tolerance: float = config.DEFAULT_COORD_TOLERANCE

    @property
    def is_empty(self) -> bool:
        return self.col is None and self.row is None and self.x is None and self.y is None


@dataclass
class SearchResult:
    """:func:`search` 의 결과.  ``hits`` 는 slot → 맞은 사진(가까운 순)."""
    hits: dict = field(default_factory=dict)
    total: int = 0          # 본 사진 전부
    found: int = 0          # 조건에 맞은 사진
    no_coord: int = 0       # 좌표를 못 읽었거나 die 좌표가 아닌 사진(판정 못 함)
    no_pitch: int = 0       # KLA 기준 y 를 바꿀 die 간격을 몰라 판정 못 한 Camtek 사진
    cross: int = 0          # 기준과 장비가 다른데 보정 없이 판정한 사진


def _kind(coord: DefectCoord) -> str:
    return BASIS_KLA if coord.source == "kla" else BASIS_CAMTEK


def _needs_pitch(coord: DefectCoord, query: CoordQuery) -> bool:
    """이 사진의 ``y`` 를 기준에 맞추려면 die 간격이 필요한가."""
    return (query.y is not None and query.basis == BASIS_KLA
            and (_kind(coord) != BASIS_KLA or coord.native_y is None))


def _xy_in_basis(coord: DefectCoord, basis: str, pitch_y: Optional[float]):
    """사진의 die 안 좌표를 ``basis`` 장비 방식으로 — ``(x, y)``, ``y`` 는 못 바꾸면 None."""
    if basis != BASIS_KLA:
        return coord.x, coord.y
    if _kind(coord) == BASIS_KLA and coord.native_x is not None and coord.native_y is not None:
        return coord.native_x, coord.native_y
    return coord.x, (pitch_y - coord.y if pitch_y else None)


def distance(coord: DefectCoord, query: CoordQuery,
             pitch_y: Optional[float] = None) -> Optional[float]:
    """사진이 조건에 맞으면 거리(µm, ``x`` · ``y`` 를 안 적었으면 0), 아니면 ``None``.

    ``pitch_y`` 는 KLA 기준으로 Camtek 사진의 ``y`` 를 볼 때만 쓴다 — 필요한데 없으면 ``None``
    (:func:`search` 가 그 경우를 따로 센다)."""
    has_c, has_r = query.col is not None, query.row is not None
    has_x, has_y = query.x is not None, query.y is not None
    gate = DIE_GATE if (has_c and has_r and has_x and has_y) else 0
    if has_c and abs(coord.screen_col - query.col) > gate:
        return None
    if has_r and abs(coord.screen_row - query.row) > gate:
        return None
    if not (has_x or has_y):
        return 0.0
    px, py = _xy_in_basis(coord, query.basis, pitch_y)
    if has_y and py is None:
        return None
    if has_x and has_y:
        dist = math.hypot(px - query.x, py - query.y)
    elif has_x:
        dist = abs(px - query.x)
    else:
        dist = abs(py - query.y)
    return dist if dist <= query.tolerance else None


def search(slots: Mapping[str, Sequence[Path]],
           coords: Mapping[Path, Optional[DefectCoord]],
           query: CoordQuery,
           pitch_y_for: Optional[Callable[[Path, DefectCoord], Optional[float]]] = None,
           ) -> SearchResult:
    """slot 별 사진 경로에서 조건에 맞는 것만 — slot 안에서는 가까운 순(같으면 이름순).

    ``coords`` 는 `coords.resolve_batch` 의 결과, ``pitch_y_for(path, coord)`` 는 그 사진 폴더의
    die 세로 간격(:func:`pitch_y_of`).  맞은 사진이 없는 slot 은 ``hits`` 에 넣지 않는다."""
    res = SearchResult()
    for slot, paths in slots.items():
        kept = []
        for p in paths:
            res.total += 1
            c = coords.get(p)
            if c is None or c.source == "camtek_abs":
                res.no_coord += 1
                continue
            pitch = None
            if _needs_pitch(c, query):
                pitch = pitch_y_for(p, c) if pitch_y_for is not None else None
                if not pitch:
                    res.no_pitch += 1
                    continue
            if _kind(c) != query.basis:
                res.cross += 1
            d = distance(c, query, pitch)
            if d is not None:
                kept.append((d, p.name, p))
        if kept:
            kept.sort(key=lambda t: t[:2])
            res.hits[slot] = [p for _d, _n, p in kept]
            res.found += len(kept)
    return res


def pitch_y_of(path: Path, coord: DefectCoord) -> Optional[float]:
    """그 사진 폴더 좌표가 **실제로 쓴** die 세로 간격(µm) — 모르면 ``None``.

    Camtek INI 는 검산을 통과해 채택된 값(`wafer_geometry.camtek_geometry`), KLA 는 정보파일
    ``DiePitch``(기본값을 댄 경우는 None)다 — `notch_auto._pitch_of` 와 같은 출처다.  LIVE 파일명은
    폴더에 간격이 없어 None(추정값으로 좌표를 뒤집지 않는다)."""
    from . import wafer_geometry as wg
    if coord.source == "camtek_ini":
        g = wg.camtek_geometry(path.parent)
        return g.pitch_y if g is not None else None
    if coord.source == "kla":
        k = wg.kla_geometry(path.parent)
        return None if k.source == "fallback" else k.pitch_y
    return None
