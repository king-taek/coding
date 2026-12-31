"""기준 폴더와 검증 폴더가 **맞는 짝인가** — 시작하기 전에 설정 화면이 말한다(현택님 고르심 2026-12-31).

RDL4 와 RDL2 는 웨이퍼 이름이 모두 같아 끝까지 간 뒤에야 전부 '매치 없음' 인 것을 봤다.  파일을 읽지 않는
순수 함수다 — 견줄 것은 폴더 확인(`slot.look_for_match`)이 가져온다.

틀린 말을 하느니 말하지 않는다:

· **공정은 한쪽이라도 RDL 일 때만** 견준다.  PI 레시피의 번호는 공정 번호가 아니다 — 받은 주소에서
  ``PI3`` 레시피로 PIDS3 과 PIDS5 를, ``PI4`` 레시피로 PIDS3 을 찍었다(19곳, 관측).  RDL 은 33곳 모두 같았다.
· **같은 웨이퍼가 없다**는 말은 양쪽 폴더 이름이 웨이퍼 이름일 때만 한다(KLA 폴더 이름은 검사 시각이다).
"""

from __future__ import annotations

import re
from typing import NamedTuple, Optional

from .slot import FolderLook, _norm_key, typo_pairs

__all__ = ["Pair", "look_at_pair"]

# 웨이퍼 이름이 아닌 폴더 이름 — KLA 의 검사 시각(``2026-09-24-15-51_1``) · 번호만 있는 이름(``SLOT 12`` · ``#3``).
_NOT_A_WAFER = re.compile(r"\d{4}-\d\d-\d\d.*|[^\W\d_]*[\s_#.\-]*\d{1,3}")


class Pair(NamedTuple):
    other_layer: bool           # 공정이 다르다
    same: Optional[int]         # 양쪽에 다 있는 웨이퍼 수.  말할 수 없으면 None


def _wafers(names) -> set:
    out = set()
    for n in map(_norm_key, names):
        if len(n) >= 6 and sum(c.isdigit() for c in n) >= 3 and not _NOT_A_WAFER.fullmatch(n):
            out.add(n)
    return out


def _same_wafers(ref: FolderLook, val: FolderLook) -> Optional[int]:
    a, b = _wafers(ref.names), _wafers(val.names)
    if a & b:
        return len(a & b)
    if ref.kla or val.kla or not a or not b:
        return None
    # 이름이 줄었거나(``00NUR031XY``) 메모가 붙었거나 오타인 것 — 매칭이 짝지을 수 있으니 없다고 하지 않는다.
    if any(x in y or y in x for x in a for y in b):
        return None
    if typo_pairs({n: (n, None) for n in a}, {n: (n, None) for n in b}):
        return None
    return 0


def look_at_pair(ref: FolderLook, val: FolderLook) -> Pair:
    layers = (ref.layer, val.layer)
    other = (all(layers) and layers[0] != layers[1]
             and any(x.startswith("RDL") for x in layers))
    return Pair(other, _same_wafers(ref, val))
