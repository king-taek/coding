"""매칭이 쓴 좌표로 본 두 사진의 **자리** — 같은 die 인가, 몇 칸 떨어졌나(현택님 2026-12-31 '후보의 자리').

★ 넣는 좌표는 매칭이 실제로 비교한 사본이어야 한다(``CoordScheduler.match_coords`` — 번호 출발점 · 노치 회전 ·
  KLA ↔ Camtek 보정까지 끝난 것).  원래 좌표로 재면 매칭이 본 자리와 달라 '같은 die' 가 거짓말이 된다.
★ 사본의 col / row 숫자는 장비 화면 번호가 아니다 — 여기서는 **차이만** 내고 숫자는 내보내지 않는다.
★ 다른 die 는 µm 를 말하지 않는다: 사본에는 die 간격이 없어 die 안 x · y 차이가 실제 거리가 아니다.
"""
from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Optional

from .models import DefectCoord

__all__ = ["Place", "place_of"]


@dataclass(frozen=True)
class Place:
    cells: int       # die 가 몇 칸 떨어졌나 — 0 = 같은 die, 대각선 옆도 1칸(매칭의 ±1 과 같은 셈)
    dist: float      # die 안 x · y 차이(µm).  ``cells == 0`` 일 때만 실제 거리다
    unsure: bool     # 어느 쪽이든 col / row 번호가 불확실한 웨이퍼


def place_of(a: Optional[DefectCoord], b: Optional[DefectCoord]) -> Optional[Place]:
    """두 좌표의 자리.  한쪽이라도 좌표가 없거나 틀이 다르면(절대 좌표 ↔ die 안 좌표) ``None``."""
    if a is None or b is None or (a.source == "camtek_abs") != (b.source == "camtek_abs"):
        return None
    return Place(cells=max(abs(a.col - b.col), abs(a.row - b.row)),
                 dist=math.hypot(a.x - b.x, a.y - b.y),
                 unsure=bool(a.number_warn or b.number_warn))
