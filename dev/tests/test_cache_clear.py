"""폴더 단위 캐시는 '새 검증 시작' · '도구가 폴더를 열 때' 모두 비워진다.

예전 `coords.clear_caches()` 는 coords 패키지만 훑어, KLA 빈 정보파일 짝짓기에 쓰는
`models.lot_info.read_active_slot` 과 Overkill · Zone 의 `threshold.rules` 리더(분류 · Zone ·
레시피 이름)는 앱을 다시 켤 때까지 옛 값(또는 NAS 오류로 캐시된 빈 값)을 썼다.
"""
from __future__ import annotations

import re
from pathlib import Path

from aoi_verification.app import coords
from aoi_verification.app.models import lot_info
from aoi_verification.app.threshold import rules

_APP = Path(__file__).resolve().parents[2] / "aoi_verification" / "app"


def test_clear_caches_reaches_lot_info_and_threshold_rules(tmp_path):
    (tmp_path / "ManReClassify.ini").write_text("[General]\n1=A,Defect\n", encoding="utf-8")
    rules.read_classes(tmp_path)
    rules.read_zones(tmp_path)
    lot_info.read_active_slot(tmp_path)
    assert rules.read_classes.cache_info().currsize and lot_info.read_active_slot.cache_info().currsize
    coords.clear_caches()
    assert rules.read_classes.cache_info().currsize == 0
    assert rules.read_zones.cache_info().currsize == 0
    assert lot_info.read_active_slot.cache_info().currsize == 0


# 폴더 캐시가 아닌 것 — 비우면 안 된다(모델 컴파일 · 심볼 위치는 앱 수명 동안 하나).
_NOT_FOLDER_CACHES = {"learning/embedder_openvino.py"}


def test_every_lru_cache_lives_where_clear_caches_reaches():
    """가드 — 새 폴더 캐시를 다른 곳에 만들면 `clear_caches` 가 못 비운다."""
    bad = []
    for p in sorted(_APP.rglob("*.py")):
        rel = p.relative_to(_APP).as_posix()
        if rel in _NOT_FOLDER_CACHES:
            continue
        src = p.read_text(encoding="utf-8")
        if re.search(r"^\s*@(functools\.)?(lru_cache|cache)\b", src, re.M):
            if not (rel.startswith(("coords/", "threshold/")) or rel in ("models/lot_info.py", "models/time_machine.py")):
                bad.append(rel)
    assert not bad, "clear_caches 가 닿지 않는 곳의 캐시: " + ", ".join(bad)
