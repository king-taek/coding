"""LIVE 파일명 슬롯의 **웨이퍼 맵 텍스트**(LOT 폴더의 ``<WaferID>.txt``)를 읽는다.

LIVE 파일명 사진만 든 LOT 에는 ``Params_WaferInfo.ini``·``s_DieLocation.dat`` 이 없다.
대신 LOT 폴더에 슬롯(웨이퍼)마다 이런 파일이 있다(관측: 제품 8종 · 9 LOT · 63/63 슬롯)::

    DEVICE:AST254-AG6S2-6CAA
    WAFER:GX57004924
    FNLOC:180                ← 노치 위치(도). 180(아래)·0(위) 둘 다 칸 배치는 같다
    ROWCT:9
    COLCT:19
    BCEQU:000                ← 양품 bin
    DUTMS:mm
    XDIES:14.28              ← 비어 있거나 0.0 인 파일이 33개 중 18개
    YDIES:30.99
    RowData:___ ___ 000 @@@ 003 …   ← 첫 줄이 맨 위 행, ``___`` = die 없음

규약(관측 — 결함 사진 칸이 불량 bin 에 떨어지는지로 대조, 185칸 중 184칸):

* LIVE 파일명 ``col`` = RowData 열 번호(왼쪽부터 0), ``row`` = **아래부터 0**
  (= ``ROWCT − 1 − 위에서부터의 줄 번호``).  위부터·좌우 뒤집기·1-based·축 교환은
  같은 표본에서 전부 반증됐다.  나머지 1칸은 die 는 있으나 bin 이 양품이었다.

확인하지 못한 것 — 그래서 **쓰지 않거나 조건부로만** 쓴다:

* ``FNLOC`` 은 180 과 0 만 쓴다.  **0 이어도 칸 배치는 180 과 같다**(관측 2026-11-14:
  FNLOC=0 맵 7장(NM3B4 TPDV2 · PIDS5)에 같은 폴더 사진을 올리면 이 규약대로 읽을 때 불량
  칸에 51/51, 180° 돌리기·좌우·상하 뒤집기는 9 이하).  90·270 등은 실물이 없다 → 쓰지 않는다(경고).
* ``XDIES/YDIES`` 는 die **간격이 아니라 die 크기**다(파일 대조 — 같은 레시피
  ``2D@R5-AS-T254-A01_0857122AY-0B`` 의 ``Params_WaferInfo.ini`` 가 ``DieSize``
  14279.2/30988.0, ``DieStep`` 14400.1/31109.8 이고 이 파일은 14.28/30.99).  간격보다
  스크라이브 폭만큼 작다(T254 에서 약 120 µm, 0.8 %).  **확인은 T254 1개 제품뿐** —
  다른 제품은 미확인.  간격은 이 파일에 없어서 크기를 격자 간격으로 쓴다: 칸 판정은 그대로고
  원 대비 격자가 1 % 안쪽으로 작게 그려질 뿐이다.
* 게다가 같은 웨이퍼라도 파일마다 다른 값이 있었다(BS CUP 14.28×30.99 vs
  ASSY 14.797×27.3815 — 사진 y 최댓값 30,944 µm 가 후자를 넘는다) → 호출부가
  **사진 좌표가 그 안에 다 들어갈 때만** 쓴다.
* ``REFPX/REFPY`` 의 뜻은 모른다 — 쓰지 않는다.
* 레시피에 화면 번호 시프트(``DisplayColShift``)가 있으면 파일명은 화면 번호라 이 맵과 한 칸
  어긋난다(T254 FS UBM, 42장 전부) — :func:`.camtek_live.lot_display_shift` 가 불량 칸 대조로 되돌린다.

순수 파싱(:func:`parse`)은 Qt·파일 없이 헤드리스 테스트한다(``dev/tests/test_wafer_txt.py``).
"""

from __future__ import annotations

import logging
import math
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Optional

from ..utils import nas_wait
from .ini_text import cache_reads, decode_ini_bytes, is_file, note_read_failure

__all__ = ["WaferTxt", "parse", "load"]

_LOG = logging.getLogger("aoi.coords")

_EMPTY = re.compile(r"^[_.\-]+$")            # die 없음 표기(관측: '___')
_KEY = re.compile(r"^\s*([A-Za-z][A-Za-z0-9_]*)\s*:\s*(.*?)\s*$")
_UNIT_UM = {"mm": 1000.0, "um": 1.0, "µm": 1.0}
# 방향을 실물로 확인한 노치 위치 — 이 밖의 값은 맵을 뒤집어 그릴 수 있어 쓰지 않는다.
# 0 도 칸 배치는 180 과 같다(불량 칸 51/51, 위 docstring).
_VERIFIED_FNLOC = {"180", "0"}
# 이보다 큰 파일은 웨이퍼 맵이 아니다(관측 파일은 1 KB 안팎).
_MAX_BYTES = 2 * 1024 * 1024


@dataclass(frozen=True)
class WaferTxt:
    """웨이퍼 맵 한 장.  ``cells`` 는 die 가 있는 칸 ``(col, j)`` — ``j`` 는 **위에서부터**
    줄 번호(= Camtek stage y 인덱스와 같은 방향).  LIVE 파일명 ``row`` 는 ``rows − 1 − j``."""
    path: Path
    rows: int
    cols: int
    cells: frozenset
    die_x: Optional[float]      # µm — die 크기(간격 아님), 호출부가 사진으로 검증
    die_y: Optional[float]
    fnloc: str
    # 불량 bin 칸 ``(col, j)`` — 양품 bin(``BCEQU``, 없으면 ``000``)이 아닌 die 칸.
    # LIVE 파일명이 화면 번호(레시피 시프트)로 적혔는지 가르는 데 쓴다(camtek_live).
    bad: frozenset = frozenset()


def _die_um(head: dict, key: str) -> Optional[float]:
    mul = _UNIT_UM.get(head.get("DUTMS", "").strip().lower())
    try:
        v = float(head.get(key, ""))
    except ValueError:
        return None
    return v * mul if mul and math.isfinite(v) and v > 0 else None


def parse(text: str, path: Path, wafer: str = "") -> Optional[WaferTxt]:
    """맵 텍스트 → :class:`WaferTxt`.  형식이 아니거나 못 믿으면 ``None``(경고).

    ``wafer`` 를 주면 머리의 ``WAFER:`` 와 같아야 한다(다른 웨이퍼 맵 오용 방지)."""
    head: dict[str, str] = {}
    grid: list[list[str]] = []
    for ln in text.splitlines():
        if ln.strip().lower().startswith("rowdata"):
            grid.append(ln.split(":", 1)[1].split() if ":" in ln else [])
            continue
        m = _KEY.match(ln)
        if m and m.group(1).upper() not in head:
            head[m.group(1).upper()] = m.group(2)
    if not grid:
        return None
    rows, cols = len(grid), len(grid[0])
    try:
        rowct, colct = int(head.get("ROWCT", rows)), int(head.get("COLCT", cols))
    except ValueError:
        rowct = colct = -1
    if any(len(r) != cols for r in grid) or (rowct, colct) != (rows, cols):
        _LOG.warning("웨이퍼 맵 %s 의 모양이 머리(ROWCT/COLCT=%s/%s)와 다르다 — 쓰지 않는다",
                     path, head.get("ROWCT"), head.get("COLCT"))
        return None
    name = head.get("WAFER", "").strip()
    if wafer and name and name.lower() != wafer.lower():
        _LOG.warning("웨이퍼 맵 %s 의 WAFER(%s) 가 슬롯(%s)과 다르다 — 쓰지 않는다",
                     path, name, wafer)
        return None
    fnloc = head.get("FNLOC", "").strip()
    if fnloc not in _VERIFIED_FNLOC:
        _LOG.warning("웨이퍼 맵 %s 의 노치 위치 FNLOC=%s 는 방향을 확인한 적이 없다 — "
                     "쓰지 않는다(확인된 값: %s)", path, fnloc or "없음",
                     ", ".join(sorted(_VERIFIED_FNLOC)))
        return None
    cells = frozenset((ci, j) for j, r in enumerate(grid)
                      for ci, tok in enumerate(r) if not _EMPTY.match(tok))
    if not cells:
        return None
    good = head.get("BCEQU", "").strip() or "000"
    bad = frozenset((ci, j) for j, r in enumerate(grid)
                    for ci, tok in enumerate(r) if not _EMPTY.match(tok) and tok != good)
    return WaferTxt(path=path, rows=rows, cols=cols, cells=cells,
                    die_x=_die_um(head, "XDIES"), die_y=_die_um(head, "YDIES"),
                    fnloc=fnloc, bad=bad)


def load(slot_folder: Path) -> Optional[WaferTxt]:
    """슬롯 폴더의 웨이퍼 맵 — **LOT 폴더(부모)의 ``<슬롯명>.txt``** 만 본다.

    다른 자리(예: ``0. ASSY\\…\\Mirroring_Converted``)에도 같은 이름 파일이 있지만
    대조로 확인한 것은 LOT 폴더의 파일뿐이다.  그 이름이 없으면 폴더 이름이 맵 이름과 조금
    다른 경우(사람이 줄이거나 메모를 붙임)만 :func:`_named_like` 로 메운다.  전 구간 fail-safe —
    읽기 실패(NAS 순단)는 이번만 None 이고 기억하지 않는다(다음 호출이 다시 읽는다)."""
    try:
        return load_strict(slot_folder)
    except OSError as e:
        note_read_failure(e)
        _LOG.warning("웨이퍼 맵을 읽지 못했다 — 이번엔 없이 가고 다음에 다시 읽는다: %s", slot_folder)
        return None


@cache_reads(256)
def load_strict(slot_folder: Path) -> Optional[WaferTxt]:
    """:func:`load` 의 본체 — 읽기 실패(OSError)는 **위로 올린다**(캐시되지 않게).

    LOT 시프트 추정(:func:`.camtek_live.lot_display_shift`)이 이것을 써서, 순단 한 번이 '시프트 0' 으로
    실행 내내 굳지 않게 한다(좌표 점검 2026-12-05 L6)."""
    p = slot_folder.parent / f"{slot_folder.name}.txt"
    wafer = slot_folder.name
    if not is_file(p):
        p = _named_like(slot_folder)
        if p is None:
            return None
        wafer = p.stem
    if nas_wait.stat(p).st_size > _MAX_BYTES:
        return None
    text = decode_ini_bytes(nas_wait.read_bytes(p))
    try:
        return parse(text, p, wafer) if text else None
    except Exception as e:
        note_read_failure(e)
        _LOG.warning("웨이퍼 맵을 해석하지 못했다: %s", p, exc_info=True)
        return None


load.cache_clear = load_strict.cache_clear     # 예전 load(lru_cache) 와 같은 손잡이 — 테스트·clear_caches


def _named_like(slot_folder: Path) -> Optional[Path]:
    """폴더 이름이 맵 이름과 조금 다를 때의 맵 — 확신할 수 없으면 None.

    관측(2026-11-15, Conder CTY KENDALL): 폴더 ``00NUR031XY`` ↔ 맵 ``00NUR031XYE5.txt``,
    ``0NUR043XYC`` ↔ ``00NUR043XYC7.txt``, ``00NUR050XYC0 추가 SRD 필요`` ↔ ``00NUR050XYC0.txt``.
    맵을 못 찾으면 Wafer map 이 die 크기를 추정하고 빨간 경고를 띄웠다(11 슬롯 21장).

    고정 글자 수는 두지 않는다 — 폴더 이름 첫 토큰(공백 앞)이 맵 이름 안에 있고 그 이름 글자의
    과반을 덮으며, 그런 맵이 LOT(맵 txt 2장 이상) 안에 **딱 하나**일 때만 쓴다.  둘 이상이면
    고르지 않는다 — 다른 웨이퍼 맵을 쓰느니 없는 편이 낫다.  맵 머리 ``WAFER`` 는 그 맵 이름과
    같아야 한다(:func:`parse`)."""
    tok = (slot_folder.name.split() or [""])[0].lower()
    if not tok:
        return None
    maps = [q for q in nas_wait.iterdir(slot_folder.parent) if q.suffix.lower() == ".txt"]
    cand = [q for q in maps if tok in q.stem.lower() and 2 * len(tok) > len(q.stem)]
    if len(maps) < 2 or len(cand) != 1:
        return None
    _LOG.info("웨이퍼 맵: 슬롯 %s 와 같은 이름의 맵이 없어 이름이 겹치는 %s 를 씁니다",
              slot_folder.name, cand[0].name)
    return cand[0]
