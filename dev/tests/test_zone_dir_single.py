"""Zone 폴더 이름 ↔ 레시피 번호 변환은 `coords.zone_name` 하나뿐이다(C1).

예전엔 같은 변환이 다섯 곳(zone_name · rules · browse · Overkill 화면 두 곳)에 따로 있었다.
"""
from __future__ import annotations

import re
from pathlib import Path

from aoi_verification.app.coords.zone_name import recipe_of, zone_dir

_APP = Path(__file__).resolve().parents[2] / "aoi_verification" / "app"
# 코드 안의 '-Zones' 글자(따옴표 안) — 변환을 손으로 다시 짜면 이 글자가 생긴다.
_PAT = re.compile(r"""-Zones["')$]""")


def test_round_trip():
    for n in (2, 3, 7):
        assert recipe_of(zone_dir(n)) == n
    assert zone_dir(None) == zone_dir(0) == zone_dir(1) == "Zones"
    assert recipe_of("Zones") == 1 and recipe_of("recipe4-zones") == 4 and recipe_of("weird") == 1


def test_pattern_catches_hand_written_conversion():
    assert _PAT.search('int(zone_dir.removesuffix("-Zones"))')
    assert _PAT.search('f"Recipe{n}-Zones"')


def test_no_other_file_writes_the_conversion():
    bad = []
    for p in sorted(_APP.rglob("*.py")):
        rel = p.relative_to(_APP).as_posix()
        for i, line in enumerate(p.read_text(encoding="utf-8").splitlines(), 1):
            code = line.split("#", 1)[0] if "zone-dir-ok" not in line else ""
            if _PAT.search(code) and rel != "coords/zone_name.py":
                bad.append(f"{rel}:{i}")
    assert not bad, "Zone 폴더 이름 변환을 손으로 다시 짰다 — coords.zone_name.zone_dir / recipe_of 를 쓰세요: " + ", ".join(bad)
