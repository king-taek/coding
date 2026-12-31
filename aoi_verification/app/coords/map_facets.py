"""Defect Map 점마다 '어느 레시피 · 어느 Zone · 사진이 무엇이 있나' (현택님 2026-12-31 'C안. 작은 맵을 누르기').

값은 전부 그 웨이퍼 폴더 파일이다.

- **레시피 · Zone**: Surface.flt(Height 사진은 Height.flt) 레코드의 번호.  이름은 ``RecipesInfo.ini`` ·
  Zone 폴더(:mod:`recipe_name` · :mod:`zone_name`) — '어느 Zone에서 왔니?' 와 같은 파일이다.  사진이 있는 Defect 는
  그 좌표에서 5 µm(:data:`geometry.GEOMETRY_MATCH_TOL`) 안의 레코드를 쓰되, 같은 자리에 레시피가 둘이면 정보파일
  ``RecipeNumber`` 와 같은 쪽을 고른다.  레코드가 없으면 레시피는 정보파일 값, Zone 은 모름(빈 글자)이다.
- **사진**: 컬러 사진 파일이 있으면 :data:`COLOR`, 없는데 흑백 Scan 이 그 자리를 담고 있으면 :data:`GRAY`,
  둘 다 없으면 :data:`NONE`.  폴더나 Scan 을 못 읽어 가르지 못하면 :data:`UNSURE` — '없음' 이라고 하지 않는다.

디스크를 읽으므로 워커에서 부른다.  매칭 · 엑셀 · 번호에는 쓰지 않는다(보기 전용)."""
from __future__ import annotations

import io
import logging
import math
from bisect import bisect_left, bisect_right
from collections import Counter
from pathlib import Path
from typing import Iterable, NamedTuple, Optional

from . import camtek_ini, height_flt, recipe_name, scan_image, surface_flt, zone_name
from .geometry import GEOMETRY_MATCH_TOL, _x_index
from .wafer_map import FLT_KEY_PREFIX, MapPoint

__all__ = ["COLOR", "GRAY", "NONE", "UNSURE", "SHOTS", "Facet", "facets", "shot_of", "recipe_tree", "gray_thumb"]

_LOG = logging.getLogger("aoi.coords")
COLOR, GRAY, NONE, UNSURE = SHOTS = ("color", "gray", "none", "unsure")


class Facet(NamedTuple):
    recipe: str = ""            # 레시피 이름(모르면 빈 글자)
    recipe_no: int = 0
    zone: str = ""              # Zone 이름(모르면 빈 글자)
    zone_no: int = 0
    shot: str = COLOR


def shot_of(p: MapPoint) -> str:
    """점의 사진 종류 — 폴더 맵이 아니면(끌어놓은 사진 · 결과 화면) ``has_photo`` 그대로."""
    return p.facet.shot if p.facet is not None else COLOR if p.has_photo else NONE


def _recipe(folder: Path, no: Optional[int]) -> tuple[str, int]:
    """레시피 번호 → ``(이름, 번호)``.  0 · None 은 레시피 하나뿐인 폴더의 1 번이다(Zone 화면과 같은 규칙)."""
    from ..i18n import ko
    n = no if no and no > 0 else 1
    names = dict(recipe_name.recipe_map(folder))
    return names.get(n) or (names.get(0) if n == 1 else None) or ko.ZO_RECIPE_FMT.format(n=n), n


def _zone(folder: Path, no: int, recipe: int) -> tuple[str, int]:
    from ..i18n import ko
    return zone_name.name_for(folder, no, recipe) or ko.ZO_ZONE_FMT.format(n=no), no


def _record(recs, xy, recipe: int):
    """``xy`` 5 µm 안의 레코드 — 레시피가 같은 것 먼저, 그다음 가까운 것."""
    xs, idx = _x_index(recs)
    lo, hi = bisect_left(xs, xy[0] - GEOMETRY_MATCH_TOL), bisect_right(xs, xy[0] + GEOMETRY_MATCH_TOL)
    near = [(r.recipe is not None and (r.recipe or 1) != (recipe or 1), d, i) for i in idx[lo:hi]
            for r in (recs[i],) for d in (math.hypot(r.actual_x - xy[0], r.actual_y - xy[1]),)
            if d <= GEOMETRY_MATCH_TOL]
    return recs[min(near)[2]] if near else None


def _of_folder(folder: Path, keys: list, photos: set) -> dict:
    abs_xy = camtek_ini.load_abs_folder(folder)
    recipes = camtek_ini.load_recipe_folder(folder)
    types = camtek_ini.load_type_folder(folder)
    recs = surface_flt.load_folder(folder)
    names: dict = {}                    # (레시피, Zone) → 이름들 — 점마다 파일 목록을 다시 묻지 않게
    out: dict = {}
    dark: list = []                     # 컬러 사진이 없는 점 — (키, 절대 XY)
    for key in keys:
        if key.name.startswith(FLT_KEY_PREFIX):
            rec = recs[int(key.name[len(FLT_KEY_PREFIX):]) - 1]
            xy, own = (rec.actual_x, rec.actual_y), rec.recipe
        else:
            stem = key.stem.lower()
            xy, own = abs_xy.get(stem), recipes.get(stem)
            if xy is None:              # KLA · Conder — 레시피도 Zone 도 파일에 없다
                rec = None
            elif types.get(stem) == height_flt.HEIGHT_PHOTO_TYPE:
                rec = height_flt.nearest(height_flt.load_folder(folder), xy, GEOMETRY_MATCH_TOL)
            else:
                rec = _record(recs, xy, own or 0) if recs else None
        if rec is None and own is None:
            f = Facet()
        else:
            no = own if rec is None or rec.recipe is None else rec.recipe
            at = (no, None if rec is None else int(rec.zone))
            if at not in names:
                name, n = _recipe(folder, no)
                names[at] = (name, n, *(("", 0) if rec is None else _zone(folder, at[1], n)))
            f = Facet(*names[at])
        out[key] = f
        if key not in photos:
            dark.append((key, xy))
    if dark:
        try:
            got = scan_image.covered_many(folder, [xy for _k, xy in dark])
        except Exception:               # noqa: BLE001 — 못 읽은 폴더는 '없음' 이 아니라 '모름'
            _LOG.warning("Defect 자리의 Scan 을 확인하지 못함: %s", folder, exc_info=True)
            got = [None] * len(dark)
        for (key, _xy), hit in zip(dark, got):
            out[key] = out[key]._replace(shot=UNSURE if hit is None else GRAY if hit else NONE)
    return out


def facets(keys: Iterable[Path], photos: set) -> dict:
    """``{점 키: Facet}``.  ``photos`` = 폴더에 정말 있는 컬러 사진들(폴더를 훑은 목록)."""
    by_folder: dict = {}
    for k in keys:
        by_folder.setdefault(k.parent, []).append(k)
    out: dict = {}
    for folder, ks in by_folder.items():
        out.update(_of_folder(folder, ks, photos))
    return out


def recipe_tree(points: Iterable[MapPoint]) -> list:
    """``[(레시피 이름, 개수, [(Zone 이름, 개수), …]), …]`` — 번호 순.  레시피를 모르는 점은 세지 않는다.

    Zone 이름을 모르는 점은 다른 Zone 이 있을 때만 빈 이름으로 넣는다 — 합이 레시피 수와 맞게."""
    tree: dict = {}
    for f, n in Counter(p.facet for p in points).items():
        if f is None or not f.recipe:
            continue
        zones = tree.setdefault((f.recipe_no, f.recipe), {})
        z = (not f.zone, f.zone_no, f.zone)
        zones[z] = zones.get(z, 0) + n
    merged: dict = {}                   # LOT 합산에서 웨이퍼마다 번호가 달라도 이름이 같으면 하나다
    for (_no, name), zones in sorted(tree.items()):
        into = merged.setdefault(name, {})
        for (_u, _n, zone), n in sorted(zones.items()):
            into[zone] = into.get(zone, 0) + n
    return [(name, sum(z.values()), [] if set(z) == {""} else list(z.items())) for name, z in merged.items()]


def gray_thumb(key: Path, px: int) -> Optional[bytes]:
    """컬러 사진이 없는 Defect 의 흑백 Scan 조각(JPEG, 긴 변 ``px``) — 없거나 못 읽으면 None.  워커 전용."""
    try:
        if key.name.startswith(FLT_KEY_PREFIX):
            r = surface_flt.load_folder(key.parent)[int(key.name[len(FLT_KEY_PREFIX):]) - 1]
            xy = r.actual_x, r.actual_y
        else:
            xy = camtek_ini.load_abs_folder(key.parent).get(key.stem.lower())
        got = None if xy is None else scan_image.load_crop(scan_image.resolve_xy(key.parent, xy))
        if got is None:
            return None
        im = got[0].convert("L")
        im.thumbnail((px, px))
        buf = io.BytesIO()
        im.save(buf, "JPEG", quality=70)
        return buf.getvalue()
    except Exception:                   # noqa: BLE001 — 사진 한 장 실패가 맵을 막지 않는다
        _LOG.debug("Scan 조각을 만들지 못함: %s", key, exc_info=True)
        return None
