"""recipe 코드 → 이름 매핑을 결과 폴더의 recipe 파일에서 읽는다.

recipe 이름도 zone 이름처럼 **자재/제품별로 다르다** — 같은 recipe 코드가 제품마다
``PI_Bubble``/``PI`` 등으로 다르게 매핑된다. 하드코딩하지 말고 결과 폴더에서 읽는다.

실측 형식(주 출처): ``RecipesInfo.ini`` 의 섹션 ``[Recipe-<N>]`` 안 ``Name=`` 값.
  예) ``[Recipe-1] Name=PI_Bubble`` → recipe 코드 1 = PI_Bubble,  ``[Recipe-2] Name=PI``.
Surface.flt 의 recipe 코드가 곧 ``[Recipe-<N>]`` 의 N 이다(실측 대조 일치).
대안 형식(폴백): ``RecipeName``/``RecipeNumber`` 키 쌍.
최후 폴백: recipe 가 하나뿐인 폴더(예: ``2D``)는 ``RecipesInfo.ini`` 가 없다 — :func:`single_recipe_name`.
번호는 ``[Scan] recipe_1=0,2D`` 의 0 이므로 0 번에 붙인다.

못 찾으면 빈 매핑(이름 없이 코드만).  전 구간 fail-safe.
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Optional
from .ini_text import cache_reads, read_ini_text

_SECTION = re.compile(r"\[[^\]]*\]")
_NAME = re.compile(r"(?im)^\s*RecipeName[ \t]*=[ \t]*(\S.*?)\s*$")
_ID = re.compile(r"(?im)^\s*RecipeNumber[ \t]*=[ \t]*(\d+)")
# RecipesInfo.ini 의 [Recipe-<N>] 섹션 + 그 안의 Name=
_RECIPE_SEC = re.compile(r"\[Recipe-(\d+)\]([^\[]*)", re.IGNORECASE)
_SEC_NAME = re.compile(r"(?im)^\s*Name[ \t]*=[ \t]*(\S.*?)\s*$")
_GENERAL_NAME = re.compile(r"(?im)^\s*Recipe\s+Name[ \t]*=[ \t]*(\S.*?)\s*$")
_SETUP_PATH = re.compile(r"(?im)^\s*SetupPath\s*=[ \t]*(.*?)\s*$")
# 우선 탐색 파일(빠른 경로). 못 찾으면 폴더 안 모든 *.ini 로 확대.
_PREFERRED = ("RecipesInfo.ini", "ProductInfo.ini", "Recipe2-ProductInfo.ini")


def _scan_sectioned(folder: Path) -> dict:
    """RecipesInfo.ini 의 [Recipe-<N>] Name= → {N: name} (실측 주 형식)."""
    out: dict = {}
    try:
        txt = read_ini_text(folder / "RecipesInfo.ini") or ""
    except OSError:
        return out
    for m in _RECIPE_SEC.finditer(txt):
        nm = _SEC_NAME.search(m.group(2))
        if nm:
            out.setdefault(int(m.group(1)), nm.group(1).strip())
    return out


def _scan(paths) -> dict:
    """주어진 ini 파일들에서 (RecipeName, RecipeNumber) 쌍 → {id: name} (폴백 형식)."""
    out: dict = {}
    for p in paths:
        try:
            txt = read_ini_text(p) or ""
        except OSError:
            continue
        for body in _SECTION.split(txt):
            nm = _NAME.search(body)
            rid = _ID.search(body)
            if nm and rid:
                out.setdefault(int(rid.group(1)), nm.group(1).strip())
    return out


def single_recipe_name(folder: Path) -> str:
    r"""recipe 가 하나뿐인 폴더의 이름 — ``Recipe.ini [General] Recipe Name=``, 없으면 ``Params_WaferInfo.ini
    SetupPath``(``c:\job\<Job>\<Setup>\Recipes\<레시피 이름>\``)의 마지막 폴더 이름.  모르면 ``""``.

    Defect 정보(여기)와 어느 Zone · Overkill(``rules.read_recipe_names``)이 **같은 이름**을 보이게 함께 쓴다.
    받은 폴더 1,572개 중 두 이름을 다 아는 681곳에서 671곳이 같았다(다른 10곳은 Recipe.ini 가 먼저다, 관측 2026-12-26)."""
    m = _GENERAL_NAME.search(read_ini_text(Path(folder) / "Recipe.ini") or "")
    if m:
        return m.group(1).strip()
    m = _SETUP_PATH.search(read_ini_text(Path(folder) / "Params_WaferInfo.ini") or "")
    parts = [t for t in re.split(r"[\\/]", m.group(1)) if t.strip()] if m else []
    return parts[-1].strip() if parts else ""


@cache_reads(256)
def recipe_map(folder: Path) -> tuple:
    """{recipe_number: recipe_name} 을 (id, name) 튜플들로 반환(hashable).  fail-safe.

    주 형식([Recipe-<N>] Name=) → 폴백(RecipeName/RecipeNumber 키) → 폴더 전체 *.ini 순."""
    try:
        out = _scan_sectioned(folder)
        if not out:
            out = _scan(folder / fn for fn in _PREFERRED)
        if not out:
            try:
                out = _scan(sorted(folder.glob("*.ini")))
            except OSError:
                pass
        if not out:
            name = single_recipe_name(folder)
            out = {0: name} if name else {}
    except Exception:
        return ()
    return tuple(sorted(out.items()))


def name_for(folder: Path, recipe: int) -> Optional[str]:
    """결과 폴더 기준 recipe 코드의 이름.  없으면 None."""
    try:
        for rid, nm in recipe_map(folder):
            if rid == recipe:
                return nm
    except Exception:
        return None
    return None
