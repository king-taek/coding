"""die 격자 기하(pitch·인덱스 원점)를 **스캔 결과 폴더에서 읽는다**.

``models.py`` 의 ``CAMTEK_PITCH_X`` 같은 상수는 TB500 한 대의 값이었다.  die 크기가
다른 디바이스에서는 ``x = X − Col × 37247.7`` 이 통째로 틀린 값을 내 좌표·매칭·엑셀이
전부 어긋난다.  필요한 값은 이미 결과 폴더 안에 있다 — 코드가 안 읽고 있었을 뿐이다.

출처:
  · Camtek : ``Params_WaferInfo.ini``  ``[Geometry] DieStep_X/DieStep_Y``
             (``DieSize_*`` 는 폴백 — 실측상 DieStep 과 미세히 다르다)
  · KLA    : ``.001`` 헤더 ``DiePitch X Y`` 와 ``SampleTestPlan`` 의 die 인덱스 목록

실측 불변식(``dev/좌표 확인`` 63건 전부 일치) — **읽은 pitch 의 검산에 쓴다**::

    Col == floor(X / DieStep_X)      Row == floor(Y / DieStep_Y)

즉 Camtek 의 die 격자는 stage 원점(0,0)에 고정돼 있다.  읽은 pitch 로 이 식이 안 맞으면
엉뚱한 키를 읽은 것이므로 채택하지 않는다.

⚠ 다만 ``Row`` 쪽 등호는 **레시피마다 원점이 1 다를 수 있다**(실측 15호기).  그래서
검산은 X 만 등호를 요구하고 Y 는 '레시피별로 차이가 상수' 만 본다 — :func:`_grid_check`
와 ``docs/디바이스_하드코딩_조사.md`` §6-F 참조.  좌표 변환 자체는 이 필드를 안 쓰고
``floor(좌표/pitch)`` 로 유도한다(:mod:`.camtek_ini`).

``pixel_size.py`` 와 같은 관습: 폴더 단위 ``@lru_cache``, 전 구간 fail-safe(절대 raise 안 함),
합리적 범위 클램프.  못 읽으면 ``models.py`` 의 TB500 폴백을 쓰되 **경고를 남긴다**
(조용히 옛 경로로 떨어지면 아무도 모른다).
"""

from __future__ import annotations

import logging
import math
import re
import struct
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from typing import Optional

from ..utils import nas_wait
from .ini_text import decode_ini_bytes, is_file, read_ini_text, cache_reads, note_read_failure
from .models import (CAMTEK_COL_OFFSET, CAMTEK_PITCH_X, CAMTEK_PITCH_Y,
                     DEFAULT_WAFER_DIAMETER, KLA_ZERO_X, KLA_ZERO_Y)

__all__ = ["CamtekGeometry", "KlaGeometry", "camtek_geometry", "kla_geometry",
           "has_camtek_entries", "peek_die_pitch", "live_geometry", "FALLBACK_CAMTEK",
           "FALLBACK_KLA", "EXPORT_SOURCE_TAG", "DIELUT_SOURCE_TAG", "AGREE_SOURCE_TAG",
           "SMALL_MAP_SOURCE_TAG", "EXPORT_EDGE_SOURCE_TAG", "is_alignment_photo",
           "is_trusted_source", "dielut_cells", "KLA_CENTER_SOURCE", "unchecked_geometry",
           "UNCHECKED_SOURCE_TAG"]

_LOG = logging.getLogger("aoi.coords")

# 합리적 die pitch 범위(µm) — 엉뚱한 키를 읽었을 때 채택 방지.
_MIN_PITCH, _MAX_PITCH = 100.0, 500000.0
# 합리적 웨이퍼 직경 범위(µm) — 2인치(50 mm) ~ 450 mm.
_MIN_DIAMETER, _MAX_DIAMETER = 50000.0, 450000.0
# die 인덱스 기준의 상식 범위 — 웨이퍼가 stage 원점에서 이보다 멀리 놓일 수 없다.
_MAX_DIE_INDEX = 200

# Diameter 를 담은 파일 후보 — pitch 후보와 같은 폴더 탐색 순서로 찾는다.
_DIAMETER_SOURCES = ("Params_WaferInfo.ini", "ProductInfo.ini")

# 웨이퍼 중심의 **2순위 소스** — `[Geometric] Center_X/Y` 가 0(미기록)일 때 쓴다.
# `Wafer2Table_X/Y = a11 a12 t1` 두 줄이 어파인 변환 `wafer = M·table + t` 를 준다.
_W2T_FILE = "Wafer2Table.ini"
_W2T_PAT = re.compile(
    r"(?im)^\s*Wafer2Table_([XY])\s*=\s*"
    r"([-\d.eE]+)\s+([-\d.eE]+)\s+([-\d.eE]+)\s*$")

# Camtek die pitch 후보 (상대경로, X키, Y키) 우선순위.
# ⚠ **간격(step) 계열만** 넣는다.  die '크기' 는 pitch 가 아니다 — 스크라이브 street 이
# 있는 자재는 둘이 다르다(실측 PGEE48: XDieSize 4147.352 vs XDieIndex 4160.900, 13.5 µm 차).
# 크기를 pitch 로 쓰면 col 70 에서 die 폭의 23% 가 어긋난다.  그래서 `DieSize_*`
# `DieSelectedSize_*` `XDieSize/YDieSize` 는 후보에서 제외한다.
_CAMTEK_SOURCES = (
    ("Params_WaferInfo.ini", "DieStep_X", "DieStep_Y"),
    ("ProductInfo.ini", "XDieIndex", "YDieIndex"),
    ("ProductInfo.ini", "CustomerDiePitch_X", "CustomerDiePitch_Y"),
)
# 사진 폴더가 웨이퍼 폴더의 하위일 수 있어 부모를 몇 단계까지 올라가 찾는다.
_PARENT_LEVELS = 2
# 파일에서 못 읽었을 때의 마지막 후보(`models.py` 상수)의 출처 표기 — 검산이 '의미
# 있음' 까지 확인해야만 채택된다(`camtek_geometry`).  안내용 `peek_die_pitch` 는 이
# 후보를 내지 않는다(파일에 없는 값을 '감지됨' 이라 말하지 않는다).
_CONST_SOURCE = "models.py 상수"

# 장비가 쓴 die 맵 — 그 웨이퍼의 die 전체 목록(좌표).  col/row 번호의 기준을 유도하지
# 않고 여기서 **읽는다**(:func:`_die_map_origins`).  레코드 배치는 장비 소프트웨어마다
# 달라서(실측 72 / 128) 옆의 ``.md`` 사이드카가 알려 준다.
_DIE_MAP_FILE = "s_DieLocation.dat"
# 이보다 적으면 die 맵으로 인정하지 않는다 — 웨이퍼 한 장에 die 가 수백~수천 개다.
# 몇 개짜리 파일을 맵으로 받아들이면 col/row 기준이 통째로 틀어진다.
_MIN_DIE_MAP = 50
_VT_DOUBLE = 5                      # 장비가 쓰는 VARIANT 코드 (VT_R8)
_RECSIZE_PAT = re.compile(r'RecordSize\s+Size="(\d+)"')
_FIELD_PAT = re.compile(r'Name="([^"]+)"[^>]*?Offset="(\d+)"[^>]*?Vartype="(\d+)"')

_DIEPITCH_PAT = re.compile(r'DiePitch\s+([\d.eE+\-]+)\s+([\d.eE+\-]+)', re.IGNORECASE)
# SampleTestPlan <개수> 뒤에 (XINDEX YINDEX) 쌍이 ';' 까지 이어진다.
_TESTPLAN_PAT = re.compile(r'SampleTestPlan\s+\d+(.*?);', re.IGNORECASE | re.DOTALL)
_INDEX_PAIR_PAT = re.compile(r'(-?\d+)\s+(-?\d+)')
# 웨이퍼 중심의 die 격자 좌표(µm) — Camtek `[Geometric] Center_X/Y` 에 대응한다.
_SAMPLE_CENTER_PAT = re.compile(
    r'SampleCenterLocation\s+([\d.eE+\-]+)\s+([\d.eE+\-]+)', re.IGNORECASE)
# `SampleSize 1 300;` → 웨이퍼 직경 300 **mm**.
_SAMPLE_SIZE_PAT = re.compile(r'SampleSize\s+\d+\s+([\d.eE+\-]+)', re.IGNORECASE)


@dataclass(frozen=True)
class CamtekGeometry:
    """Camtek INI 좌표 변환에 필요한 die 격자 기하.

    ``col = x_index − col_origin``,  ``row = row_total − y_index``,
    ``x = floor(X − x_index × pitch_x)``,  ``y = floor(Y − y_index × pitch_y)``

    ``col_origin``·``row_total`` 은 상수가 아니라 **웨이퍼가 stage 위 어디에 놓였는지**
    (``Center_X``/``Center_Y``)에서 유도한다 — 각각 '온전히 들어오는 첫 열' 과
    '온전히 들어오는 마지막 행' 이다(:func:`_col_origin`·:func:`_row_total`).
    """
    pitch_x: float
    pitch_y: float
    col_origin: int
    row_total: int
    source: str      # 진단용 — 어느 파일에서 왔는지("fallback" 이면 TB500 상수)
    # 블록형 제품(장비 한 칸 안에 die 가 여러 개) — 있으면 die 번호·die 안 좌표를 이 표로
    # 찾는다(:class:`BlockLayout`).  pitch_x/y 는 그때 칸 크기 ÷ 칸 안 die 수(그림용 평균)다.
    block: Optional["BlockLayout"] = None


@dataclass(frozen=True)
class BlockLayout:
    """블록형 제품의 칸 안 die 배치 — ``ProductInfo.ini [Geometric] ColsInBlock/RowsInBlock`` ·
    ``[DieRectInfo] a_b = 사용, 폭, 높이, x0, y0`` (파일).

    장비 한 칸(``XDieIndex``·``DieStep``)에 die 가 ``cols × rows`` 개 들고 크기·간격이 서로
    다르다.  칸을 똑같이 나누면 AMD Sepio 6×13 에서 357 중 45 가 틀렸고, 이 표로 가장 가까운
    die 를 고르면 XP2100 · W97320 · AMD 1,035/1,035 가 INI ``Col`` 과 같았다(관측, 3차 수집).

    ``i = floor(X/step_x)·cols + a``, ``x = (X mod step_x) − x0(a, b)`` (Y 동일)."""
    step_x: float
    step_y: float
    cols: int
    rows: int
    xc: tuple            # 칸 안 die 열 a 의 중심 x (열마다 행들의 가운데값)
    yc: tuple            # 칸 안 die 행 b 의 중심 y
    origin: tuple        # ((a, b), (x0, y0)) …

    def locate(self, X: float, Y: float) -> tuple[int, int, float, float]:
        """stage ``(X, Y)`` → ``(i, j, die 안 x, die 안 y)``.  틈에 찍힌 결함도 가장 가까운 die 에 든다."""
        I, J = math.floor(X / self.step_x), math.floor(Y / self.step_y)
        bx, by = X - I * self.step_x, Y - J * self.step_y
        a = min(range(self.cols), key=lambda k: abs(bx - self.xc[k]))
        b = min(range(self.rows), key=lambda k: abs(by - self.yc[k]))
        x0, y0 = dict(self.origin)[(a, b)]
        return (I * self.cols + a, J * self.rows + b,
                float(math.floor(bx - x0)), float(math.floor(by - y0)))


_RECT_SECTION = re.compile(r"(?ims)^\s*\[DieRectInfo\]\s*$(.*?)(?=^\s*\[|\Z)")
_RECT_LINE = re.compile(r"(?m)^\s*(\d+)_(\d+)\s*=\s*-?\d+\s*,\s*([\d.]+)\s*,\s*([\d.]+)\s*,"
                        r"\s*(-?[\d.]+)\s*,\s*(-?[\d.]+)")


def block_layout(folder: Path) -> Optional[BlockLayout]:
    """자기 폴더 ``ProductInfo.ini`` 의 칸 안 배치표 — 블록형이 아니거나 표가 빠지면 ``None``."""
    txt = _ini_text(Path(folder) / _EXPORT_FILE)
    if not txt:
        return None
    try:
        cols = int(_read_key(Path(folder) / _EXPORT_FILE, "ColsInBlock", 1, 10000) or 1)
        rows = int(_read_key(Path(folder) / _EXPORT_FILE, "RowsInBlock", 1, 10000) or 1)
    except (TypeError, ValueError):
        return None
    if (cols, rows) == (1, 1):
        return None
    step_x = _read_key(Path(folder) / _EXPORT_FILE, "XDieIndex")
    step_y = _read_key(Path(folder) / _EXPORT_FILE, "YDieIndex")
    sec = _RECT_SECTION.search(txt)
    if step_x is None or step_y is None or sec is None:
        return None
    rects = {(int(a), int(b)): (float(w), float(h), float(x0), float(y0))
             for a, b, w, h, x0, y0 in _RECT_LINE.findall(sec.group(1))}
    if not all((a, b) in rects for a in range(cols) for b in range(rows)):
        return None
    mid = lambda v: sorted(v)[len(v) // 2]                                  # noqa: E731
    xc = tuple(mid([rects[(a, b)][2] + rects[(a, b)][0] / 2 for b in range(rows)])
               for a in range(cols))
    yc = tuple(mid([rects[(a, b)][3] + rects[(a, b)][1] / 2 for a in range(cols)])
               for b in range(rows))
    return BlockLayout(step_x, step_y, cols, rows, xc, yc,
                       tuple(((a, b), (r[2], r[3])) for (a, b), r in sorted(rects.items())))


def _block_geometry(folder: Path) -> Optional[CamtekGeometry]:
    """블록형 제품의 기하 — 배치표로 찾은 die 번호가 INI ``Col`` 과 **전부** 같고(X 등호),
    ``Row`` 와의 차가 레시피별 상수일 때만(:func:`_grid_check` 와 같은 기준).

    번호 기준은 자기 폴더 번호표(``[ExportData]``, die 단위 번호)만 쓴다.  없으면 ``None`` —
    지금처럼 절대좌표 + 경고로 둔다(칸 안 die 를 짐작으로 나누지 않는다)."""
    from . import camtek_ini      # 순환 import 회피

    lay = block_layout(folder)
    if lay is None:
        return None
    raw = {s: v for s, v in camtek_ini.load_raw_folder(folder).items()
           if not is_alignment_photo(s)}
    if not raw:
        return None
    recipes = camtek_ini.load_recipe_folder(folder)
    by_recipe: dict[int, set[int]] = {}
    for stem, (X, Y, col_i, row_i) in raw.items():
        i, j, _x, _y = lay.locate(X, Y)
        if i != col_i:
            return None
        by_recipe.setdefault(recipes.get(stem, 0), set()).add(j - row_i)
    if any(len(d) != 1 for d in by_recipe.values()):
        return None
    px, py = lay.step_x / lay.cols, lay.step_y / lay.rows
    rng = _export_range(folder)
    cx, cy = _wafer_center(folder)
    if rng is None or not cx or not cy:
        return None
    c_min, c_max, r_min, r_max = rng
    r = _read_diameter(folder) / 2.0
    if not (math.floor((cx - r) / px) <= c_min and c_max <= math.floor((cx + r) / px)
            and math.floor((cy - r) / py) <= r_min and r_max <= math.floor((cy + r) / py)):
        _LOG.warning("%s [ExportData] 범위가 웨이퍼 밖이라 블록형 번호를 쓰지 않습니다: %s",
                     _EXPORT_FILE, folder)
        return None
    return CamtekGeometry(pitch_x=px, pitch_y=py, col_origin=c_min, row_total=r_max,
                          source=f"{_EXPORT_FILE}[DieRectInfo {lay.cols}x{lay.rows}]"
                                 f"+{EXPORT_SOURCE_TAG}", block=lay)


@dataclass(frozen=True)
class KlaGeometry:
    """KLA .001 좌표 변환에 필요한 die 격자 기하.

    ``col = XINDEX + zero_x``,  ``row = YINDEX + zero_y``
    """
    pitch_x: float
    pitch_y: float
    zero_x: int
    zero_y: int
    source: str


def _row_total(center_y: Optional[float], diameter: float, pitch_y: float) -> int:
    """row 번호 기준 = **웨이퍼 안에 온전히 들어오는 마지막 die 행**.

    ``row = row_total − y_index`` 가 0 부터 시작하게 하는 값이다(Camtek 은 Y 가 아래로
    커져서 *마지막* 행이 화면 맨 아래 = row 0 이다 — :func:`_col_origin` 이 *첫* 열을
    쓰는 것과 축 방향만 다르고 같은 규칙이다)::

        row_total = floor((Center_Y + Diameter/2) / DieStep_Y) − 1

    실측 근거(``docs/디바이스_하드코딩_조사.md`` §6-J): RDL4 로트에서 **같은 장비가 같은
    사진을 두 형태로** 남겼는데(점표기 파일 + col/row 가 박힌 파일명), 그 파일명이 이
    유도값과 두 축 모두 오차 0 으로 맞는다.  옛 식 ``ceil(Diameter/pitch_y)`` 는 같은
    자재에서 7 을 내 row 가 전 구간 1 컸다.

    ``center_y`` 가 없거나 기록되지 않았으면(``0``) 옛 식으로 폴백한다 — 장비 화면 정답
    4사례(``TestGoldenEquipmentExamples``)가 그 값이고 ``Center_Y`` 를 갖고 있지 않다.
    ⚠ **두 식은 보통 1 다르다.** 폴백은 '아는 게 없을 때의 기존 동작 보존' 이지 같은 값이
    아니다 — 그래서 KLA 쪽 ``zero_y`` 도 같은 조건에서 함께 폴백해야 정렬이 유지된다.
    """
    if not center_y:                       # None 또는 0.0 → 미기록
        return math.ceil(diameter / pitch_y)
    total = math.floor((center_y + diameter / 2.0) / pitch_y) - 1
    if not (0 <= total <= _MAX_DIE_INDEX):
        _LOG.warning("Center_Y %.1f 로 계산한 row 기준 %d 이 비상식적이라 "
                     "ceil(Diameter/pitch_y) 로 폴백합니다.", center_y, total)
        return math.ceil(diameter / pitch_y)
    return total


# 장비가 die 번호를 매기는 격자 = **웨이퍼 가장자리에서 이만큼 안쪽 원에 온전히 드는 die**.
# 유도(2026-10-25): 실측 10사례(대형 die 6종 + AVAGO NELA26·PGEE48 · T254 · RDL4 17호기)가
# 장비 정답과 전부 맞는 값의 범위가 2,925~3,975 µm 이다.  범위를 가르는 건 die 가 작은
# AVAGO 제품 하나뿐이라(대형 die 는 0~4 mm 어디서나 같은 답) 3 mm 는 **가정**이다 —
# 업계 표준 edge exclusion 값이고 그 범위 안에 든다.  다른 제품의 실제 설정은 미확인.
_EDGE_EXCLUSION = 3000.0


def _grid_origins(center_x: Optional[float], center_y: Optional[float], diameter: float,
                  pitch_x: float, pitch_y: float) -> Optional[tuple[int, int]]:
    """``(col_origin, row_total)`` = 웨이퍼 가장자리 :data:`_EDGE_EXCLUSION` 안쪽 원에
    **네 모서리가 모두 드는** die 의 첫 열 · 마지막 행.  중심을 모르면 None.

    :func:`_col_origin`·:func:`_row_total` 은 축 위 한 점(원의 좌우·위아래 끝)만 보는
    1차원 식이라, die 가 작아 원 둘레를 따라 계단이 촘촘한 제품에서 틀린다 — AVAGO
    NELA26·PGEE48 은 row 기준을 56 으로 냈는데 장비는 55 다(관측).  대형 die 6종은
    두 식이 같은 값을 낸다(관측, ``TestDerivedPathGolden``).

    지금은 **die 맵이 가장자리를 빠뜨렸는지 가르는 데만** 쓴다(:func:`_with_origins`) —
    1차원 식과 같은 값일 때만 맵을 넓힌다.  1차원 식을 대신하지 않는다: 대형 die 에서
    두 식이 갈리는 배치(무작위 배치의 약 16%, 유도)는 실측이 없고, '중심만 들면 센다'
    (반지름 ≈144 mm) 같은 경쟁 가설도 지금 표본으로는 구분되지 않는다."""
    if not center_x or not center_y:
        return None
    r = diameter / 2.0 - _EDGE_EXCLUSION
    if r <= 0:
        return None
    i_lo, i_hi = math.floor((center_x - r) / pitch_x), math.ceil((center_x + r) / pitch_x)
    j_lo, j_hi = math.floor((center_y - r) / pitch_y), math.ceil((center_y + r) / pitch_y)
    inside = [(i, j) for i in range(i_lo, i_hi + 1) for j in range(j_lo, j_hi + 1)
              if all(math.hypot(x - center_x, y - center_y) <= r
                     for x in (i * pitch_x, (i + 1) * pitch_x)
                     for y in (j * pitch_y, (j + 1) * pitch_y))]
    if not inside:
        return None
    origin, total = min(i for i, _ in inside), max(j for _, j in inside)
    if not (0 <= origin <= _MAX_DIE_INDEX and 0 <= total <= _MAX_DIE_INDEX):
        return None
    return origin, total


def _col_origin(center_x: Optional[float], diameter: float, pitch_x: float) -> int:
    """col 번호 기준 = **웨이퍼 안에 온전히 들어오는 첫 die 열**.

    ``col = x_index − col_origin`` 이 0 부터 시작하게 하는 값이다::

        col_origin = ceil((Center_X − Diameter/2) / DieStep_X)

    ``Center_X`` 는 웨이퍼가 stage 위 어디에 놓였는지다.  같은 자재라도 위치가 한 die
    달라지면 ``x_index`` 가 통째로 1 밀리므로, **상수로 둘 수 없다**(실측: RDL4 는 1,
    15호기는 2).  상수 2 를 쓰면 RDL4 에서 ``col = −1`` 이 나온다 — 0-based 웨이퍼 맵에
    없는 값이다.  근거는 사진으로 확인한 LIVE↔Camtek 8쌍
    (``docs/디바이스_하드코딩_조사.md`` §6-H).

    ``center_x`` 가 없거나 기록되지 않았으면(``0``) :data:`CAMTEK_COL_OFFSET` 로 폴백한다 —
    ``Center_X=0.000000`` 인 실물이 있고(같은 파일에 ``MeasuredDiameter=0`` 이 함께 온다)
    그건 값이 0 이라는 뜻이 아니라 **정렬 정보 미기록**이다.
    """
    if not center_x:                       # None 또는 0.0 → 미기록
        return CAMTEK_COL_OFFSET
    origin = math.ceil((center_x - diameter / 2.0) / pitch_x)
    if not (0 <= origin <= _MAX_DIE_INDEX):
        _LOG.warning("Center_X %.1f 로 계산한 col 기준 %d 이 비상식적이라 상수 %d 을 씁니다.",
                     center_x, origin, CAMTEK_COL_OFFSET)
        return CAMTEK_COL_OFFSET
    return origin


# 데이터에서 못 읽을 때 쓰는 TB500 폴백 — 값은 models.py 가 보유한다.
FALLBACK_CAMTEK = CamtekGeometry(
    pitch_x=CAMTEK_PITCH_X, pitch_y=CAMTEK_PITCH_Y,
    col_origin=CAMTEK_COL_OFFSET,
    row_total=_row_total(None, DEFAULT_WAFER_DIAMETER, CAMTEK_PITCH_Y),   # = 7
    source="fallback",
)
FALLBACK_KLA = KlaGeometry(
    pitch_x=CAMTEK_PITCH_X, pitch_y=CAMTEK_PITCH_Y,
    zero_x=KLA_ZERO_X, zero_y=KLA_ZERO_Y, source="fallback",
)


def _read_key(path: Path, key: str, lo: float = _MIN_PITCH,
              hi: float = _MAX_PITCH, *, fresh: bool = False) -> Optional[float]:
    """INI 에서 ``key=값`` 을 읽어 float 로. 없거나 [lo, hi] 밖이면 None.
    ``fresh`` 면 실행 캐시를 거치지 않는다(설정 화면 안내 — 검증 시작 전이라 캐시가 옛것일 수 있다)."""
    txt = read_ini_text(path) if fresh else _ini_text(path)
    if txt is None:
        return None
    # 값 뒤에 다른 문자가 붙으면(예: 소수점이 ',' 인 로캘) **잘라 읽지 않고 거부**한다.
    # `37247,700000` 을 37247.0 으로 조용히 받아들이면 검산을 통과해 버릴 수 있다.
    m = re.search(r"(?im)^\s*" + re.escape(key) + r"\s*=\s*([-\d.eE]+)\s*$", txt)
    if not m:
        return None
    try:
        v = float(m.group(1))
    except ValueError:
        return None
    return v if lo <= v <= hi else None


def _ini_text(path: Path) -> Optional[str]:
    """:func:`read_ini_text` 와 같은 글자 — 읽은 파일은 실행 동안 기억한다(검증 시작 때 비운다).

    한 폴더의 기하를 정하면서 같은 INI 를 키마다 다시 열었다(Params 5번 · ProductInfo 17번,
    Notch 방향마다 또).  없거나 못 읽은 파일은 기억하지 않는다 — NAS 순단이 그 실행 내내 굳지 않게."""
    try:
        return _ini_text_cached(path)
    except OSError as e:
        note_read_failure(e)
        return None


@lru_cache(maxsize=1024)
def _ini_text_cached(path: Path) -> str:
    return decode_ini_bytes(nas_wait.read_bytes(path))      # OSError 는 캐시되지 않고 위로


def _search_dirs(folder: Path) -> list[Path]:
    """폴더 자신 + 부모 ``_PARENT_LEVELS`` 단계."""
    dirs = [folder]
    cur = folder
    for _ in range(_PARENT_LEVELS):
        parent = cur.parent
        if parent == cur:
            break
        dirs.append(parent)
        cur = parent
    return dirs


def _read_diameter(folder: Path) -> float:
    """웨이퍼 직경(µm) — ``[Geometric] Diameter``.  못 찾으면 기본 300 mm.

    row 번호 기준 ``ceil(Diameter / pitch_y)`` 계산에 쓴다.  실측 확인상 현재 모든
    device 가 300 mm 라 기본값이 안전하지만, 파일 값이 있으면 그쪽을 쓴다."""
    for base in _search_dirs(folder):
        for rel in _DIAMETER_SOURCES:
            v = _read_key(base / rel, "Diameter", _MIN_DIAMETER, _MAX_DIAMETER)
            if v is not None:
                return v
    return DEFAULT_WAFER_DIAMETER


def _read_center(folder: Path, key: str) -> Optional[float]:
    """웨이퍼 중심의 stage 좌표(µm) — ``[Geometric] Center_X``/``Center_Y``.  미기록이면 None.

    ``0.000000`` 은 **값이 아니라 '기록 안 됨'** 이다(같은 파일에 ``MeasuredDiameter=0``,
    ``FlatNotchVal=-1`` 이 함께 온다).  :func:`_read_key` 의 하한이 그걸 걸러 준다."""
    for base in _search_dirs(folder):
        for rel in _DIAMETER_SOURCES:
            v = _read_key(base / rel, key, _MIN_PITCH, _MAX_DIAMETER)
            if v is not None:
                return v
    return None


def _read_wafer2table(folder: Path) -> Optional[tuple[float, float]]:
    """``Wafer2Table.ini`` 의 정렬 변환에서 **웨이퍼 중심의 stage 좌표**를 푼다.

    파일이 담은 것은 어파인 변환 ``wafer = M·table + t`` 다(실측 앵커 3점을 2.7 µm 안에
    재현).  웨이퍼 중심은 ``wafer = (0,0)`` 인 지점이므로::

        중심(stage) = M⁻¹ · (−t)

    ``Params_WaferInfo.ini [Geometric] Center_X/Y`` 가 ``0.000000``(정렬 정보 미기록)인
    스캔에도 **이 파일에는 값이 있다** — 그게 이 소스의 존재 이유다.  T254 실측에서
    여기서 푼 중심 ``(165994, 202629)`` 이 장비 화면 정답(``col_origin=2``,
    ``row_total=10``)을 그대로 낸다(``docs/디바이스_하드코딩_조사.md`` §6-L).
    """
    for base in _search_dirs(folder):
        txt = _ini_text(base / _W2T_FILE)
        if txt is None:
            continue
        rows: dict[str, tuple[float, float, float]] = {}
        for m in _W2T_PAT.finditer(txt):
            try:
                rows[m.group(1).upper()] = (float(m.group(2)), float(m.group(3)),
                                            float(m.group(4)))
            except ValueError:
                return None
        if {"X", "Y"} - rows.keys():
            continue
        (a11, a12, t1), (a21, a22, t2) = rows["X"], rows["Y"]
        det = a11 * a22 - a12 * a21
        if abs(det) < 1e-9:            # 특이행렬 — 못 푼다
            return None
        cx = (a22 * -t1 - a12 * -t2) / det
        cy = (-a21 * -t1 + a11 * -t2) / det
        if not all(_MIN_PITCH <= v <= _MAX_DIAMETER for v in (cx, cy)):
            _LOG.warning("%s 로 푼 웨이퍼 중심 (%.1f, %.1f) 이 비상식적이라 무시합니다: %s",
                         _W2T_FILE, cx, cy, base)
            return None
        return (cx, cy)
    return None


def _wafer_center(folder: Path) -> tuple[Optional[float], Optional[float]]:
    """웨이퍼 중심의 stage 좌표 ``(X, Y)`` — 축마다 없으면 ``None``.

    1순위 ``Params_WaferInfo.ini [Geometric] Center_X/Y``, 2순위 ``Wafer2Table.ini``.
    ``Center_*=0.000000`` 은 값이 아니라 '기록 안 됨' 이라 2순위로 넘어간다."""
    cx = _read_center(folder, "Center_X")
    cy = _read_center(folder, "Center_Y")
    if cx is not None and cy is not None:
        return (cx, cy)
    w2t = _read_wafer2table(folder)
    if w2t is None:
        return (cx, cy)
    return (cx if cx is not None else w2t[0], cy if cy is not None else w2t[1])


def _pitch_candidates(folder: Path, *, fresh: bool = False):
    """(pitch_x, pitch_y, 출처) 후보를 우선순위대로 내놓는다.

    마지막 후보는 :mod:`.models` 의 상수다 — **다른 후보와 똑같이 검산을 받는다**.
    폴더 자신의 Col/Row 가 확인해 주면 그건 추정이 아니라 검증된 값이고, 다른 자재에서는
    검산이 거부하므로 옛 상수가 조용히 쓰이는 경로가 없다."""
    for base in _search_dirs(folder):
        for rel, kx, ky in _CAMTEK_SOURCES:
            px = _read_key(base / rel, kx, fresh=fresh)
            py = _read_key(base / rel, ky, fresh=fresh)
            if px is not None and py is not None:
                yield (px, py, f"{rel}:{kx}/{ky}")
    yield (CAMTEK_PITCH_X, CAMTEK_PITCH_Y, _CONST_SOURCE)


def peek_die_pitch(folder: Path) -> Optional[tuple[float, float, str]]:
    """설정 화면 안내용 — **파일에 적힌** die pitch 를 검산 없이 읽는다.

    ``(pitch_x, pitch_y, 출처)``.  :func:`camtek_geometry` 와 같은 후보 파일
    (`Params_WaferInfo.ini`·`ProductInfo.ini`, 몇 줄짜리)을 같은 순서로 보되,
    **`ColorImageGrabingInfo.ini`(결함 수천 건)·`s_DieLocation.dat`(die 수천 개)는
    열지 않는다.**

    ★ 왜 따로 있는가.  그 파싱은 순수 파이썬이라 워커 스레드에서 돌려도 **GIL 을 쥔
    채** UI 스레드를 굶긴다 — 설정 화면이 "폴더를 고르면 die 안내가 뜰 때까지 멈춘다"
    고 신고된 원인이다(스레드로 옮겨도 남던 정지).  안내 한 줄에 검산은 필요 없다:
    검산은 **매칭이** pitch 를 채택할 때의 정확도 가드이고(`camtek_geometry`), 그쪽은
    그대로다.  상수 후보는 내지 않는다 — 파일에 없는 값을 '감지됨' 이라 말하지 않는다.
    전 구간 fail-safe."""
    try:
        for px, py, src in _pitch_candidates(folder, fresh=True):
            if src == _CONST_SOURCE:
                break
            return (px, py, src)
    except Exception as e:
        note_read_failure(e)
        pass
    return None


def has_camtek_entries(folder: Path) -> bool:
    """이 폴더가 **Camtek INI 좌표를 가진 폴더**인가(변환 대상이 있는가).

    KLA 슬롯이나 LIVE 파일명 슬롯은 여기서 False — die pitch 를 못 찾아도 문제가 아니다
    (그쪽은 각자 자기 경로로 좌표를 만든다)."""
    from . import camtek_ini

    try:
        return bool(camtek_ini.load_raw_folder(folder))
    except Exception as e:
        note_read_failure(e)
        return False


def _grid_check(folder: Path, pitch_x: float, pitch_y: float) -> tuple[bool, bool]:
    """INI 의 ``Col``/``Row`` 필드를 참조값 삼아 pitch 를 검산한다.

    **두 축을 다르게 본다** — 실측 근거는 :mod:`docs.디바이스_하드코딩_조사` §6-F::

        X : Col == floor(X/pitch_x)                       전 항목 **등호**
        Y : {floor(Y/pitch_y) − Row} 가 **레시피별로 상수**  (0 일 필요 없음)

    Y 를 완화하는 이유는 레시피마다 ``Row`` 필드의 원점이 1 다를 수 있어서다(같은 결함을
    두 레시피가 찍으면 ``Col`` 은 같은데 ``Row`` 만 1 어긋난다).  **X 는 절대 완화하지
    않는다** — 항목이 1건뿐인 폴더에서 '상수' 조건은 공허하게 참이 돼, 격자가 다른 자재에
    TB500 상수가 채택되는 길이 열린다(``x = −1,652,266 µm`` 참사의 재현).  실제로 기존
    거부 경로는 전부 X 축에서 걸린다.

    다중 레시피에서 레시피 N 의 die 이름표가 레시피 1 틀에서 옮겨져 있으면(Kendall PI6 · PI2:
    ``Col`` 이 늘 1 크다) 그 사진의 ``Col`` 을 **그 폴더 파일에서 읽은 차이**
    (:func:`recipe_label_shifts`)만큼 되돌린 뒤 같은 등호로 본다.  완화가 아니라 같은 틀로
    맞추는 것이다 — 차이를 못 읽으면 지금처럼 등호가 깨져 절대좌표로 간다.

    반환 ``(통과, 의미있음)``.  '의미있음' 은 검산이 실제로 pitch 를 제약했는지다 —
    모든 항목이 ``Col=0`` 이면 어떤 pitch 든 통과하므로 검산이 아무 말도 못 한 것이다.
    파일에서 읽은 값은 '통과' 만으로 채택하지만, 상수 후보는 '의미있음' 까지 요구한다.
    """
    from . import camtek_ini      # 순환 import 회피 — 검산 시점에만 필요

    try:
        raw = camtek_ini.load_raw_folder(folder)
        recipes = camtek_ini.load_recipe_folder(folder)
    except Exception as e:
        note_read_failure(e)
        return (False, False)
    raw = {s: v for s, v in raw.items() if not is_alignment_photo(s)}
    if not raw:
        return (False, False)

    # X: 등호 그대로.  레시피 N 사진만 그 레시피의 이름표 차이(파일 값)를 뺀 Col 과 비교한다.
    shifts = recipe_label_shifts(folder)
    if not all(math.floor(X / pitch_x)
               == col_i - shifts.get(recipes.get(stem, 0), (0, 0))[0]
               for stem, (X, _, col_i, _) in raw.items()):
        return (False, False)

    # Y: 레시피별로 차이가 일정하기만 하면 된다.
    by_recipe: dict[int, set[int]] = {}
    for stem, (_X, Y, _col_i, row_i) in raw.items():
        by_recipe.setdefault(recipes.get(stem, 0), set()).add(
            math.floor(Y / pitch_y) - row_i)
    if any(len(diffs) != 1 for diffs in by_recipe.values()):
        return (False, False)

    # 조용한 폴백 금지 — INI 필드가 die 인덱스와 어긋난 채 통과했으면 남긴다.
    off = {r: next(iter(d)) for r, d in by_recipe.items() if next(iter(d)) != 0}
    if off:
        _LOG.info("INI Row 가 die 인덱스와 어긋난다(레시피별 상수라 채택). "
                  "좌표 산출은 좌표에서 유도하므로 영향 없음 — recipe별 차이 %s: %s",
                  off, folder)

    meaningful = (any(col_i >= 1 for _, _, col_i, _ in raw.values())
                  and any(row_i >= 1 for *_, row_i in raw.values()))
    return (True, meaningful)


@cache_reads(256)
def camtek_geometry(folder: Path) -> Optional[CamtekGeometry]:
    """폴더의 Camtek die 격자 기하.

    후보를 우선순위대로 돌며 **검산을 통과한 첫 값**을 채택한다.  통과한 후보가 하나도
    없으면 ``None`` — 호출부는 좌표를 만들지 않는다.  **틀린 좌표를 내느니 안 내는 편이
    낫다**(die 가 4 mm 인 자재에 37 mm pitch 를 쓰면 x 가 −1,652,266 µm 같은 값이 된다).
    전 구간 fail-safe.
    """
    try:
        for px, py, src in _pitch_candidates(folder):
            ok, meaningful = _grid_check(folder, px, py)
            if not ok:
                continue
            if src == _CONST_SOURCE and not meaningful:
                continue      # 검산이 pitch 를 제약하지 못했다 — 상수를 추정으로 쓰지 않는다
            return _with_origins(folder, px, py, src)
        # 블록형 제품 — 균등 pitch 로는 검산이 안 맞는다.  칸 안 배치표로 한 번 더 본다.
        blk = _block_geometry(folder)
        if blk is not None:
            return blk
        # ★ Camtek INI 자체가 없는 폴더(KLA 슬롯·LIVE 파일명 슬롯)는 **조용히** None.
        #   경고는 '변환할 항목이 있는데 pitch 를 못 정한' 진짜 문제일 때만 낸다 —
        #   안 그러면 KLA 폴더마다 무의미한 경고가 쌓인다.
        if has_camtek_entries(folder):
            _LOG.warning(
                "die pitch 를 확정하지 못해 **절대 wafer 좌표**로 매칭합니다(매칭은 정상). "
                "die 내부 좌표·row 표기를 보려면 Params_WaferInfo.ini `DieStep_X/Y` 또는 "
                "ProductInfo.ini `XDieIndex/YDieIndex` 가 필요합니다: %s", folder)
        return None
    except Exception as e:
        note_read_failure(e)
        # 조용한 폴백 금지 — 여기서 None 이면 그 실행의 Camtek 좌표가 전부 절대좌표로 내려간다.
        _LOG.exception("die 격자 기하를 읽다 실패해 절대 wafer 좌표로 매칭합니다: %s", folder)
        return None


_EXPORT_FILE = "ProductInfo.ini"
_EXPORT_SECTION = re.compile(r"(?ims)^\s*\[ExportData\]\s*$(.*?)(?=^\s*\[|\Z)")
_EXPORT_KEYS = ("cMin", "cMax", "rMin", "rMax")
# :attr:`CamtekGeometry.source` 에 이 꼬리표가 있으면 번호 기준을 장비 번호표에서 읽은 것이다.
EXPORT_SOURCE_TAG = f"{_EXPORT_FILE}[ExportData]"

_DIELUT_FILE = "DieLut.dat"
# 장비가 **스캔 때** 써 두는 die 목록(UTF-8 XML ``<DieLutData Col Row RecipeNum …/>``, Col/Row 는
# stage 인덱스).  전체 레코드의 (min Col, max Col, min Row, max Row) 가 ``[ExportData]`` 의
# (cMin, cMax, rMin, rMax) 와 같았다 — 둘 다 있는 26 LOT·51 폴더 전부(관측 2026-10-26), 계산이
# 틀리던 AVAGO 01C1(die 맵 col 3 → 2) · T254 GX57007306(부분 맵 row 9 → 10) 도 포함.  검토
# (Export Map) 전 폴더에도 있어, 번호표가 없는 RDL2 43장이 이것으로 장비 번호를 얻는다.
# **다중 레시피 스캔(MultiRecipe.ini 의 recipe_N 이 켜진 스캔)에만 있다** — TI CCB·CCG, KUH,
# QORVO, T254 TSC-FS, 단일 레시피로 찍은 RDL4 에는 없다.  → docs/규칙_배경.md
DIELUT_SOURCE_TAG = _DIELUT_FILE
# 번호표도 die 목록도 없을 때: 1차원 중심식과 2차원 3 mm 격자식(die 맵을 채택했으면 맵도)이
# **같은 값**이면 그 값을 ⚠ 없이 쓴다.  번호표 있는 131 폴더에서 둘이 같은 123 폴더는 전부
# 번호표와 같았고, 틀린 8(AVAGO 2 · QORVO 6)은 전부 둘이 다르거나 격자가 없었다(관측 2026-10-26).
# 저장소 샘플 83 폴더도 같다(둘 일치 69, 틀림 0).  사용자 결정 2026-10-27: "지금까지 준 샘플에서
# 전부 정답인 규칙이면 경고 표시 없어도 됨".  둘이 다르거나 하나뿐이면 ⚠(NUMBER_WARN_NO_TABLE).
# ⚠ 2026-11-13 반증: 번호표를 숨긴 HORNET CCU 2폴더(P8V798-04F4·08D0)에서 둘이 같은 (3, 71) 을
# 냈는데 번호표·장비 화면(형제 12B2 (61, 44))은 (3, 70) 이었다.  '표본 전부에서 맞았다' 는 조건이
# 깨졌으므로 이 꼬리표는 더 이상 ⚠ 를 빼지 않는다(기록용으로만 남긴다).
AGREE_SOURCE_TAG = "중심식=격자식"
# 작은 die(두 축 모두 :data:`_SMALL_DIE` 이하)는 그 웨이퍼의 die 맵(웨이퍼를 70% 이상 덮을 때)은 61/61 맞았다
# (번호표 59 폴더 · 장비 화면 GNF7K21 (1, 230) · GRN9H (103, 223), 2026-11-13).
SMALL_MAP_SOURCE_TAG = "작은 die 맵"
# 다른 웨이퍼(같은 셋업)의 번호표를 빌리는 방법은 쓰지 않는다(사용자 결정 2026-11-14) —
# 배포받는 사람은 Conder 만 봐서 그 방법을 쓸 수 없고, 현택 PC 에서도 쓰지 않기로 했다.
# 번호표 범위가 웨이퍼 원의 칸 범위보다 **딱 1칸** 넓을 때 그 번호표를 쓴 것(:func:`_export_edge_origins`).
# 장비 화면으로 아직 확인하지 않아 신뢰 목록 밖 — ⚠ 가 남는다.  ``[ExportData]`` 글자를 넣지 않는다(신뢰 판정이 부분 문자열).
EXPORT_EDGE_SOURCE_TAG = f"{_EXPORT_FILE} 번호표(원 밖 1칸)"
_TRUSTED_TAGS = (EXPORT_SOURCE_TAG, DIELUT_SOURCE_TAG, SMALL_MAP_SOURCE_TAG)
_SMALL_DIE = 1600.0
# 정렬 사진(파일명에 ``.wlup``) — 결함이 아니라 die 정렬용으로 찍은 사진이라 INI 의 Col/Row 가
# 결함과 다른 규칙으로 적힌다.  pitch 검산에 섞으면 X 등호가 깨져 폴더 전체가 절대좌표로
# 떨어졌다(TB500 RDL3/RDL4 Multi 31/32 폴더, 2026-11-12).  사용자 결정 2026-11-13: 무시한다.
_ALIGN_PAT = re.compile(r"\.wlup(\.|$)", re.IGNORECASE)


def is_alignment_photo(stem: str) -> bool:
    """정렬 사진(이름에 ``.wlup``)인가 — pitch 검산에서 뺀다.  확장자를 뗀 stem
    (``148988.179602.wlup``)과 전체 이름(``….wlup.-12.jpeg``) 모두 받는다."""
    return _ALIGN_PAT.search(stem) is not None
_DIELUT_REC = re.compile(r"<DieLutData\b([^>]*?)/?>")
_DIELUT_ATTR = re.compile(r'\b(Col|Row)="(-?\d+)"')
_DIELUT_RECIPE = re.compile(r'\bRecipeNum="(-?\d+)"')
# 다중 레시피 스캔에서 레시피 N(2, 3, …)의 설정 파일 — 레시피 1 은 ``ProductInfo.ini``.
_RECIPE_PI = re.compile(r"^Recipe(\d+)-ProductInfo\.ini$", re.IGNORECASE)


def is_trusted_source(source: str) -> bool:
    """:attr:`CamtekGeometry.source` 의 번호 기준이 ⚠ 없이 믿을 것인가 — 장비 기록(번호표 ·
    die 목록)과 작은 die 의 die 맵이다.  그 밖은 유도값이라 경고."""
    return any(tag in source for tag in _TRUSTED_TAGS)


def dielut_cells(folder: Path) -> Optional[frozenset[tuple[int, int]]]:
    """``DieLut.dat`` 의 die 칸 ``(Col, Row)`` 집합(stage 인덱스, **레시피 1 틀**).  없거나 비었으면 None.

    레시피(RecipeNum)마다 같은 칸이 반복되므로 집합으로 합친다.  레시피 N 의 이름표가
    옮겨져 있으면(:func:`recipe_label_shifts`) 그 레시피 칸을 그만큼 되돌려 합친다 — 그대로
    합치면 끝 줄이 하나 늘어 row 가 1 컸다(E5025794EWF5: 장비 화면 (2, 4) ↔ 앱 (2, 5), 관측
    2026-11-15).  Wafer map 의 칸과 번호 기준(:func:`_dielut_origins`)이 **같은 집합**을 쓰도록
    여기 하나로 읽는다.  전 구간 fail-safe."""
    recs = _dielut_by_recipe(folder)
    if not recs:
        return None
    shifts = recipe_label_shifts(folder)
    cells: set[tuple[int, int]] = set()
    for recipe, cs in recs.items():
        dc, dr = shifts.get(recipe, (0, 0))
        cells.update((c - dc, r - dr) for c, r in cs)
    return frozenset(cells) or None


def _dielut_by_recipe(folder: Path) -> dict[Optional[int], frozenset[tuple[int, int]]]:
    """``DieLut.dat`` 칸을 레시피(``RecipeNum``)별로 — 번호가 없는 레코드는 키 ``None``.  없으면 빈 dict."""
    p = folder / _DIELUT_FILE
    try:
        st = nas_wait.stat(p)
    except OSError as e:
        note_read_failure(e)
        return {}
    try:
        return dict(_dielut_records(p, st.st_mtime_ns, st.st_size))
    except OSError as e:                 # 읽기 실패는 캐시하지 않는다(다음 호출이 다시 읽는다)
        note_read_failure(e)
        _LOG.warning("%s 를 읽지 못했다 — 이번엔 쓰지 않는다: %s", _DIELUT_FILE, folder)
        return {}


@lru_cache(maxsize=256)
def _dielut_records(p: Path, _mtime_ns: int, _size: int
                    ) -> tuple[tuple[Optional[int], frozenset[tuple[int, int]]], ...]:
    txt = nas_wait.read_bytes(p).decode("utf-8", "replace")     # OSError 는 위로 — 캐시하지 않는다
    by: dict[Optional[int], set[tuple[int, int]]] = {}
    for m in _DIELUT_REC.finditer(txt):
        kv = dict(_DIELUT_ATTR.findall(m.group(1)))
        if "Col" in kv and "Row" in kv:
            rm = _DIELUT_RECIPE.search(m.group(1))
            by.setdefault(int(rm.group(1)) if rm else None, set()).add(
                (int(kv["Col"]), int(kv["Row"])))
    return tuple((k, frozenset(v)) for k, v in by.items())


def _box(cells) -> tuple[int, int, int, int]:
    return (min(c for c, _ in cells), max(c for c, _ in cells),
            min(r for _, r in cells), max(r for _, r in cells))


def recipe_label_shifts(folder: Path) -> dict[int, tuple[int, int]]:
    """다중 레시피 스캔에서 레시피 N 의 die 이름표가 레시피 1 틀에서 옮겨진 양 ``{N: (dcol, drow)}``.

    장비는 같은 **정렬 die** 를 레시피마다 자기 이름표로 적는다 — 레시피 1 은 ``ProductInfo.ini``,
    레시피 N 은 ``Recipe{N}-ProductInfo.ini`` 의 ``AlignmentDieCol/Row``.  그 차이 Δ 를 쓰되
    **두 출처가 같은 말을 할 때만** 쓴다:

    ① 그 정렬 die 의 자리(``DieTopLeft_X/Y``)가 두 파일에서 반 칸(``XDieIndex/YDieIndex`` ÷ 2) 안이다
       — 다른 die 를 정렬 die 로 고른 레시피가 아니다.
    ② ``DieLut.dat`` 의 레시피 N 범위가 레시피 1 범위를 **정확히 Δ** 옮긴 것이다
       — T256 ROTATION(GX57529995)은 정렬 die 번호만 (6, 2) ↔ (2, 8) 로 다르고 두 범위가 같아
       여기서 막힌다(그 43장은 INI ``Col`` = 좌표 칸, 관측 2026-11-15).

    Δ 가 (0, 0) 이면 (0, 0) 을 넣는다.  값이 하나라도 없거나 조건이 어긋나면 그 레시피는 넣지
    않는다(지금 동작 그대로).  ★ 고정값('+1' 등)을 두지 마라 — Δ 의 크기와 부호는 그 폴더 자기
    파일에서만 읽는다(사용자 지시 2026-11-15 '하드코딩 금지').  근거(관측 2026-11-15): Kendall PI6 ·
    PI2 7 폴더가 Δ (1, 1) 이고 장비 화면 5/5 · 형제 웨이퍼 Conder 이름 143/143 이 레시피 1 틀,
    다른 다중 레시피 28 폴더는 Δ (0, 0).  전 구간 fail-safe."""
    try:
        return dict(_recipe_label_shifts(folder))
    except Exception as e:
        note_read_failure(e)
        _LOG.exception("레시피별 die 이름표 차이를 읽다 실패해 쓰지 않습니다: %s", folder)
        return {}


def _int_key(path: Path, key: str) -> Optional[int]:
    v = _read_key(path, key, 0, 1e6)
    return int(v) if v is not None and v == int(v) else None


@cache_reads(256)
def _recipe_label_shifts(folder: Path) -> tuple[tuple[int, tuple[int, int]], ...]:
    # 폴더를 못 읽으면(OSError) 위로 올린다 — 빈 값을 캐시하면 순단 한 번이 실행 내내 굳는다(A4).
    names = sorted(f.name for f in nas_wait.iterdir(folder) if _RECIPE_PI.match(f.name))
    if not names:
        return ()
    base = folder / _EXPORT_FILE
    c1, r1 = _int_key(base, "AlignmentDieCol"), _int_key(base, "AlignmentDieRow")
    if c1 is None or r1 is None:
        return ()
    px = _read_key(base, "XDieIndex", _MIN_PITCH, _MAX_PITCH)
    py = _read_key(base, "YDieIndex", _MIN_PITCH, _MAX_PITCH)
    boxes: Optional[dict] = None
    out: list[tuple[int, tuple[int, int]]] = []
    for name in names:
        k = int(_RECIPE_PI.match(name).group(1))
        q = folder / name
        cn, rn = _int_key(q, "AlignmentDieCol"), _int_key(q, "AlignmentDieRow")
        if cn is None or rn is None:
            continue
        d = (cn - c1, rn - r1)
        if d != (0, 0):
            xs = [_read_key(f, "DieTopLeft_X", -1e7, 1e7) for f in (base, q)]
            ys = [_read_key(f, "DieTopLeft_Y", -1e7, 1e7) for f in (base, q)]
            if None in xs or None in ys or px is None or py is None:
                continue
            if abs(xs[0] - xs[1]) > px / 2 or abs(ys[0] - ys[1]) > py / 2:
                _LOG.info("레시피 %d 는 다른 die 를 정렬 die 로 골라 이름표 차이 %s 를 쓰지 않습니다: %s",
                          k, d, folder)
                continue
            if boxes is None:
                boxes = {rk: _box(cs) for rk, cs in _dielut_by_recipe(folder).items() if cs}
            b1, bk = boxes.get(1), boxes.get(k)
            if b1 is None or bk is None or bk != (b1[0] + d[0], b1[1] + d[0],
                                                 b1[2] + d[1], b1[3] + d[1]):
                _LOG.info("레시피 %d 의 %s 범위가 이름표 차이 %s 만큼 옮겨져 있지 않아 쓰지 않습니다: %s",
                          k, _DIELUT_FILE, d, folder)
                continue
            _LOG.info("레시피 %d 의 die 이름표가 레시피 1 보다 %s 옮겨져 있어 되돌려 씁니다: %s",
                      k, d, folder)
        out.append((k, d))
    return tuple(out)


def _dielut_union_ok(folder: Path, cells) -> bool:
    """레시피를 합친 범위가 **레시피 1 범위와 같은가** — 다르면 DieLut 를 번호 기준으로 쓰지 않는다.

    레시피 N 의 이름표 차이(:func:`recipe_label_shifts`)를 확인하지 못하면 그 칸이 옮겨진 채 합쳐져 끝 줄이
    늘고 row 가 1 컸다 — 그런데도 '신뢰'로 표시됐다(E5025794EWF5 사본에서 Recipe2-ProductInfo.ini 가 없으면
    24/24장 row +1, 좌표 점검 2026-12-05 A1).  레시피 N 이 레시피 1 의 일부만 찍은 경우는 범위가 같아 통과한다.
    레시피 1 이 없거나 레시피가 하나면 비교할 것이 없어 통과."""
    recs = _dielut_by_recipe(folder)
    base = recs.get(1)
    if base is None or len(recs) < 2:
        return True
    if _box(cells) == _box(base):
        return True
    _LOG.warning("%s 의 레시피를 합친 범위 %s 가 레시피 1 범위 %s 와 달라(이름표 차이를 확인하지 못함) "
                 "번호 기준으로 쓰지 않습니다: %s", _DIELUT_FILE, _box(cells), _box(base), folder)
    return False


def _dielut_origins(folder: Path, px: float, py: float, dia: float,
                    cx: Optional[float], cy: Optional[float]) -> Optional[tuple[int, int]]:
    """``DieLut.dat`` 의 die 목록 범위로 ``(col_origin, row_total)`` = ``(min Col, max Row)``.

    채택 조건은 :func:`_export_origins` 와 같다(어긋나면 None — 계산 경로로 간다): 같은 폴더
    ``ProductInfo.ini`` 의 ``XDieIndex/YDieIndex`` 가 채택한 pitch 와 같다(다른 격자의 목록을
    섞지 않게) · 웨이퍼 중심을 알고 범위가 웨이퍼 원의 인덱스 범위 안이다 · die 맵이 있으면
    die 가 전부 범위 안이다(관측: s_DieLocation.dat ⊂ DieLut.dat).  ``_MAX_DIE_INDEX`` 상한은
    쓰지 않는다(번호표와 같은 이유)."""
    cells = dielut_cells(folder)
    if cells is None:
        return None
    if not _dielut_union_ok(folder, cells):
        return None
    c_min, c_max = min(i for i, _ in cells), max(i for i, _ in cells)
    r_min, r_max = min(j for _, j in cells), max(j for _, j in cells)
    if c_min < 0 or r_min < 0:
        return None
    xi = _read_key(folder / _EXPORT_FILE, "XDieIndex", _MIN_PITCH, _MAX_PITCH)
    yi = _read_key(folder / _EXPORT_FILE, "YDieIndex", _MIN_PITCH, _MAX_PITCH)
    if xi is None or yi is None or abs(xi - px) > 0.01 or abs(yi - py) > 0.01:
        return None
    if not cx or not cy:
        return None
    r = dia / 2.0
    if not (math.floor((cx - r) / px) <= c_min and c_max <= math.floor((cx + r) / px)
            and math.floor((cy - r) / py) <= r_min and r_max <= math.floor((cy + r) / py)):
        _LOG.warning("%s 범위가 웨이퍼 밖이라 쓰지 않습니다: %s", _DIELUT_FILE, folder)
        return None
    dmap = die_map_cells(folder, px, py)
    if dmap is not None and not all(c_min <= i <= c_max and r_min <= j <= r_max
                                    for i, j in dmap):
        _LOG.warning("%s 범위 밖에 die 맵의 die 가 있어 쓰지 않습니다: %s", _DIELUT_FILE, folder)
        return None
    return c_min, r_max


def _export_range(folder: Path) -> Optional[tuple[int, int, int, int]]:
    """자기 폴더 ``ProductInfo.ini [ExportData]`` 의 ``(cMin, cMax, rMin, rMax)`` — 없거나 이상하면 None."""
    txt = _ini_text(folder / _EXPORT_FILE)
    if not txt:
        return None
    sec = _EXPORT_SECTION.search(txt)
    if sec is None:
        return None
    kv = dict(re.findall(r"(?m)^\s*(\w+)\s*=\s*(-?\d+)\s*(?:;.*)?$", sec.group(1)))
    try:
        c_min, c_max, r_min, r_max = (int(kv[k]) for k in _EXPORT_KEYS)
    except (KeyError, ValueError):
        return None
    if not (0 <= c_min <= c_max and 0 <= r_min <= r_max):
        return None
    return c_min, c_max, r_min, r_max


def _export_origins(folder: Path, px: float, py: float, dia: float,
                    cx: Optional[float], cy: Optional[float]) -> Optional[tuple[int, int]]:
    """``ProductInfo.ini [ExportData] cMin/cMax/rMin/rMax`` 로 ``(col_origin, row_total)``.

    장비가 결과를 내보낼 때 쓰는 **die 번호 격자의 범위**(stage 인덱스)다 —
    ``col = x_index − cMin``, ``row = rMax − y_index`` 가 장비 화면 번호다.

    실측 근거(2026-10-25, 관측):

    * QORVO W97218SGZ4BK16 (11호기, pitch 919.8, 3장): 장비 화면·Conder LIVE 파일명 55장이
      전부 ``(x−5, 319−y)`` = ``(cMin, rMax)`` 였다.  중심 유도(2, 326→상한으로 327)·die 맵
      (6, 317)·3 mm 격자(5, 323) 어느 것도 맞지 않았다.
    * 그 밖에 이미 맞는 것으로 확인된 웨이퍼 폴더 165개(TB500 RDL4·SGG·KUH · T254 FS UBM·WVU ·
      TI CCB · AVAGO NELA26)에서 기존 결과와 **전부 같다** — 1차원 유도가 틀리던 AVAGO
      01C1(맵 3 → 장비 2)·T254 GX57007306(부분 맵) 도 이 값이 장비 번호와 같다.

    ⚠ 자기 폴더의 파일만 믿는다(부모·형제 폴더 것 쓰지 않음).  채택 조건(어긋나면 None —
    기존 경로로 간다): 네 키가 정수로 다 있고 ``min ≤ max`` · 같은 파일의
    ``XDieIndex/YDieIndex`` 가 채택한 pitch 와 같다(다른 격자의 번호를 섞지 않게) ·
    웨이퍼 중심을 알고 범위가 웨이퍼 원의 인덱스 범위 안이다 · die 맵이 있으면 die 가 전부
    범위 안이다.  관측 171 폴더가 이 조건을 모두 통과했다.  ``_MAX_DIE_INDEX`` 상한은
    여기 쓰지 않는다 — die 가 작은 제품(QORVO row 319)에서 정당한 값을 버린다."""
    rng = _export_range(folder)
    if rng is None:
        return None
    c_min, c_max, r_min, r_max = rng
    xi = _read_key(folder / _EXPORT_FILE, "XDieIndex", _MIN_PITCH, _MAX_PITCH)
    yi = _read_key(folder / _EXPORT_FILE, "YDieIndex", _MIN_PITCH, _MAX_PITCH)
    if xi is None or yi is None or abs(xi - px) > 0.01 or abs(yi - py) > 0.01:
        return None
    if not cx or not cy:
        return None
    r = dia / 2.0
    if not (math.floor((cx - r) / px) <= c_min and c_max <= math.floor((cx + r) / px)
            and math.floor((cy - r) / py) <= r_min and r_max <= math.floor((cy + r) / py)):
        _LOG.warning("%s [ExportData] 범위가 웨이퍼 밖이라 쓰지 않습니다: %s", _EXPORT_FILE, folder)
        return None
    cells = die_map_cells(folder, px, py)
    if cells is not None and not all(c_min <= i <= c_max and r_min <= j <= r_max
                                     for i, j in cells):
        _LOG.warning("%s [ExportData] 범위 밖에 die 맵의 die 가 있어 쓰지 않습니다: %s",
                     _EXPORT_FILE, folder)
        return None
    return c_min, r_max


def _export_edge_origins(folder: Path, px: float, py: float, dia: float,
                         cx: Optional[float], cy: Optional[float]) -> Optional[tuple[int, int]]:
    """번호표 상자가 웨이퍼 원의 칸 범위보다 **딱 1칸** 넓어 :func:`_export_origins` 가 버린 번호표의 원점.

    그 밖의 조건(네 키 정수 · ``XDieIndex/YDieIndex`` = 채택 pitch · 중심을 앎 · die 맵이 상자 안)은 그대로다.
    근거(2026-12-06, 사용자 결정 '권장안대로'): 드라이브 점검 2차 14 폴더 · 4 제품에서 상자가 원보다 딱 1칸 넓어
    버려졌고(관측), QORVO ST68C(W97218) · GCGWA(W96816)는 대신 쓴 작은 die 맵 기준으로 Defect 23개 중 14개가 **음수
    번호**였다 — 장비 번호에는 없는 값(파일 · 재현). 번호표 기준으로는 0개이고, ST68C 는 중심식도 번호표와 같다(관측).
    수집 자료 834 폴더에서도 같은 '딱 1칸' 이 20(W97218 18 · W96816 · W96817), 2칸 이상은 0(수집).
    경쟁 가설 '상자는 여유를 둔 다른 격자' 는 음수 번호를 설명하지 못하지만 장비 화면 대조는 아직 없다 — 그래서
    :data:`EXPORT_EDGE_SOURCE_TAG` 는 신뢰 목록 밖(⚠ 유지)이다.  2칸 이상 넘치면 지금처럼 쓰지 않는다."""
    rng = _export_range(folder)
    if rng is None or not cx or not cy:
        return None
    c_min, c_max, r_min, r_max = rng
    xi = _read_key(folder / _EXPORT_FILE, "XDieIndex", _MIN_PITCH, _MAX_PITCH)
    yi = _read_key(folder / _EXPORT_FILE, "YDieIndex", _MIN_PITCH, _MAX_PITCH)
    if xi is None or yi is None or abs(xi - px) > 0.01 or abs(yi - py) > 0.01:
        return None
    r = dia / 2.0
    over = max(math.floor((cx - r) / px) - c_min, c_max - math.floor((cx + r) / px),
               math.floor((cy - r) / py) - r_min, r_max - math.floor((cy + r) / py))
    if over != 1:
        return None
    cells = die_map_cells(folder, px, py)
    if cells is not None and not all(c_min <= i <= c_max and r_min <= j <= r_max for i, j in cells):
        return None
    return c_min, r_max


def _with_origins(folder: Path, px: float, py: float, src: str) -> CamtekGeometry:
    """채택한 pitch 에 col·row 기준을 붙인다 — :func:`camtek_geometry` 와
    :func:`live_geometry` 가 **같은 규칙**을 쓰게 한 곳에 둔다."""
    # col·row 기준: 번호표([ExportData]) → die 목록(DieLut.dat) → 장비가 쓴 die 맵(§6-N)
    # → 중심 유도.  유도하던 값을 되도록 장비가 적어 둔 대로 읽는다.  맵이 없으면
    # 기존 유도로 폴백한다: 중심은 Params 의 Center_X/Y → Wafer2Table.ini 순으로
    # 찾고(§6-L), 그래도 없으면 각각 상수/옛 식으로 폴백한다(§6-H·§6-J).
    dia = _read_diameter(folder)
    cx, cy = _wafer_center(folder)
    # ★ 0순위: 장비가 내보낸 격자 범위(ProductInfo.ini [ExportData]) — 장비 화면 번호 그 자체다.
    exp = _export_origins(folder, px, py, dia, cx, cy)
    # ★ 1순위: 장비가 스캔 때 쓴 die 목록(DieLut.dat)의 범위 — 번호표와 같았다(51/51).
    lut = _dielut_origins(folder, px, py, dia, cx, cy)
    if exp is not None:
        if lut is not None and lut != exp:
            # 반증 조건 — 관측된 적 없다.  생기면 그 폴더를 보존해 규칙을 다시 본다.
            _LOG.warning("[ExportData] %s 와 %s 범위 %s 가 다릅니다 — 번호표를 씁니다: %s",
                         exp, _DIELUT_FILE, lut, folder)
        return CamtekGeometry(pitch_x=px, pitch_y=py, col_origin=exp[0], row_total=exp[1],
                              source=f"{src}+{EXPORT_SOURCE_TAG}")
    if lut is not None:
        return CamtekGeometry(pitch_x=px, pitch_y=py, col_origin=lut[0], row_total=lut[1],
                              source=f"{src}+{DIELUT_SOURCE_TAG}")
    # 번호표가 원보다 딱 1칸 넓어 버려졌으면 그 번호표를 쓴다(⚠ 유지) — 작은 die 맵 · 중심식보다 앞.
    edge = _export_edge_origins(folder, px, py, dia, cx, cy)
    if edge is not None:
        _LOG.warning("%s [ExportData] 범위가 웨이퍼 원보다 1칸 넓지만 번호표를 씁니다(장비 화면 확인 전 ⚠): %s",
                     _EXPORT_FILE, folder)
        return CamtekGeometry(pitch_x=px, pitch_y=py, col_origin=edge[0], row_total=edge[1],
                              source=f"{src}+{EXPORT_EDGE_SOURCE_TAG}")
    if px <= _SMALL_DIE and py <= _SMALL_DIE:
        # ★ 2순위(작은 die): 그 웨이퍼의 die 맵.  ±1 클램프를 두지 않는다 — 작은 die 에서는
        #   중심 유도가 수 칸 틀려(GNF7K21: 유도 (1, 452) · 맵·장비 (7, 438)) 클램프가 맞는
        #   맵을 버렸다.  부분 맵은 _covers_wafer(70%) 가 거른다.  맵이 없거나 일부만이면
        #   아래 유도 경로로 간다(⚠).
        own = die_map_cells(folder, px, py)
        if own is not None and _covers_wafer(own, cx, cy, dia, px, py, folder):
            return CamtekGeometry(pitch_x=px, pitch_y=py,
                                  col_origin=min(i for i, _ in own),
                                  row_total=max(j for _, j in own),
                                  source=f"{src}+{_DIE_MAP_FILE}+{SMALL_MAP_SOURCE_TAG}")
    d_origin = _col_origin(cx, dia, px)
    d_total = _row_total(cy, dia, py)
    grid = _grid_origins(cx, cy, dia, px, py)

    def _agree(origin: int, total: int) -> str:
        """채택값이 중심식·격자식과 모두 같을 때만 '계산 일치' 꼬리표 — 그래야 ⚠ 가 빠진다."""
        return f"+{AGREE_SOURCE_TAG}" if grid == (origin, total) == (d_origin, d_total) else ""

    cells = lot_die_map_cells(folder, px, py)
    if cells is not None and _covers_wafer(cells, cx, cy, dia, px, py, folder):
        m_origin = min(i for i, _ in cells)
        m_total = max(j for _, j in cells)
        # ★ 맵은 die **목록**이라 가장자리 열·행이 통째로 빠질 수 있다(AVAGO 25장 중 12장,
        #   장비 번호는 빠지지 않은 격자 기준).  형제가 없으면 합집합으로도 못 메운다.
        #   **두 유도(1차원 식 · 2차원 격자)가 같은 값으로 맵보다 넓다고 할 때만** 넓힌다 —
        #   둘이 갈리면 맵을 믿는다(PGEE48 row: 1차원 56 · 격자 55 · 맵 55 = 장비).
        #   격자 하나만으로 바꾸지 않는 이유: 가장자리 3 mm 는 소형 die 한 제품으로 정한
        #   가정이고, 대형 die 에서는 '중심만 들면 센다' 같은 경쟁 가설과 구분되지 않는다.
        if grid is not None:
            if grid[0] == d_origin < m_origin:
                _LOG.warning("die 맵의 첫 열(%d)이 격자보다 좁아 %d 로 넓힙니다(가장자리 열이 "
                             "목록에서 빠진 웨이퍼): %s", m_origin, d_origin, folder)
                m_origin = d_origin
            if grid[1] == d_total > m_total:
                _LOG.warning("die 맵의 마지막 행(%d)이 격자보다 좁아 %d 로 넓힙니다(가장자리 "
                             "행이 목록에서 빠진 웨이퍼): %s", m_total, d_total, folder)
                m_total = d_total
        # ⚠ 맵은 유도값과 **±1 이내일 때만** 믿는다.  이 파일이 웨이퍼 전체가
        #   아니라 '스캔한 영역'만 담은 스캔이 오면 min/max 가 통째로 좁아져
        #   기준이 조용히 틀어진다 — 실측 74장의 차이는 전부 0 또는 −1 이라
        #   ±1 밖은 관측된 적 없는 영역이고, 그때는 검증된 유도 경로를 지킨다.
        if abs(m_origin - d_origin) <= 1 and abs(m_total - d_total) <= 1:
            # 조용히 갈리지 않게 남긴다 — 유도식이 틀리는 스캔을 나중에
            # 알아보려면 이 기록이 있어야 한다(실측 74장 중 1장이 그랬다).
            if (m_origin, m_total) != (d_origin, d_total):
                _LOG.info(
                    "die 맵과 중심 유도가 다르다 — 맵을 쓴다(맵이 장비 "
                    "표시값이다). col_origin %d→%d · row_total %d→%d: %s",
                    d_origin, m_origin, d_total, m_total, folder)
            return CamtekGeometry(pitch_x=px, pitch_y=py,
                                  col_origin=m_origin, row_total=m_total,
                                  source=f"{src}+{_DIE_MAP_FILE}{_agree(m_origin, m_total)}")
        _LOG.warning(
            "%s 의 die 기준 (%d, %d) 이 유도값 (%d, %d) 과 1 넘게 달라 "
            "무시합니다(부분 맵 의심 — 웨이퍼 전체 맵이면 있을 수 없는 차이): %s",
            _DIE_MAP_FILE, m_origin, m_total, d_origin, d_total, folder)
    return CamtekGeometry(pitch_x=px, pitch_y=py,
                          col_origin=d_origin, row_total=d_total,
                          source=f"{src}{_agree(d_origin, d_total)}")


@cache_reads(256)
def live_geometry(folder: Path) -> Optional[CamtekGeometry]:
    """**Camtek INI 항목이 없는** 폴더(LIVE 파일명 슬롯)의 die 기하 — Wafer map 배치 전용.

    LIVE 사진은 파일명에 ``col``/``row``·die 내부 ``x``/``y`` 를 다 갖고 있어 매칭에는
    기하가 필요 없다.  하지만 **맵에 찍으려면** die pitch 가 있어야 하는데,
    :func:`camtek_geometry` 는 검산할 INI 항목이 없으면 None 이라 LIVE 전용 폴더의
    사진이 전부 '좌표 없음' 이 됐다.

    검산(:func:`_grid_check`)은 INI 의 ``Col``/``Row`` 필드로 pitch 를 확인하는 장치라
    여기서는 돌릴 재료가 없다 — 파일(폴더·부모의 ``Params_WaferInfo.ini`` 등)에 적힌
    pitch 를 그대로 쓴다.  **상수(TB500)는 쓰지 않는다** — 다른 자재에서 조용히 틀린
    자리에 찍힌다.  파일이 없으면 None(호출부가 사진 좌표로 추정한다).
    col·row 기준은 :func:`camtek_geometry` 와 같은 :func:`_with_origins` 로 붙인다.
    전 구간 fail-safe."""
    try:
        got = peek_die_pitch(folder)
        return None if got is None else _with_origins(folder, *got)
    except Exception as e:
        note_read_failure(e)
        return None


# 정보파일 없이 정한 기하의 출처 꼬리표 — :func:`unchecked_geometry`.
UNCHECKED_SOURCE_TAG = "검산 없음(정보파일 없음)"
_BLOCK_KEY = re.compile(r"(?im)^\s*(ColsInBlock|RowsInBlock)\s*=\s*(\S*)\s*$")


@cache_reads(256)
def unchecked_geometry(folder: Path) -> Optional[CamtekGeometry]:
    """**정보파일(``ColorImageGrabingInfo.ini``)이 아예 없는** 폴더의 die 기하 — Surface.flt Defect 번호 전용.

    :func:`camtek_geometry` 는 정보파일의 ``Col`` 로 pitch 를 검산하므로 그 파일이 없으면 늘 None 이다.  Color
    사진 없이 Scan 사진만 찍은 폴더(사용자 확인 2026-12-08: 정보파일 없음)의 Defect 에 col / row 를 주려고, **자기
    폴더 파일**에 적힌 pitch 를 검산 없이 쓰고 번호 기준은 같은 :func:`_with_origins` 로 붙인다.

    근거(관측 2026-12-08, 모은 자료): 정보파일이 있는 916 폴더에서 정보파일을 가리고 이 값을 내면 블록형이 아닌
    888 폴더 전부 검산한 기하와 같았다(다른 것 0).  정보파일이 없는 두 폴더는 장비 ``Defects.csv`` 와 col / row 가
    전부 같았다(T254 GX57526745 660/660 · TB500 PI4 35174144EWF6 1974/1974).  블록형 제품(19 폴더)은 7 폴더가
    틀렸다 — ``XDieIndex`` 가 칸 간격이라서다.  그래서 **하나라도 어긋나면 None** 이다(절대좌표만):

    * 정보파일이 있다(읽을 수 없거나 항목이 0 이어도) — 그건 검산 쪽 문제라 여기서 덮지 않는다.
    * 자기 폴더 ``ProductInfo.ini`` 가 없다(블록형인지 모른다), ``ColsInBlock`` / ``RowsInBlock`` 이 1 이 아니다.
    * 자기 폴더의 ``DieStep`` · ``XDieIndex`` 가 둘 다 없거나, 둘 다 있는데 다르다(어느 쪽이 맞는지 가를 재료가 없다).
      상수(TB500)와 부모 폴더 값은 쓰지 않는다.

    매칭(:func:`..coords.resolve`)에는 쓰지 않는다 — 이 값은 검산을 받지 않았다(R3 등급 '파일').  전 구간 fail-safe."""
    from . import camtek_ini      # 순환 import 회피
    try:
        folder = Path(folder)
        if any(is_file(folder / n) for n in camtek_ini._INI_CANDIDATES):
            return None
        pi = folder / _EXPORT_FILE
        txt = _ini_text(pi)
        if not txt:
            return None
        for _k, v in _BLOCK_KEY.findall(txt):
            try:
                if float(v) != 1:
                    return None
            except ValueError:
                return None
        got = {}
        for rel, kx, ky in _CAMTEK_SOURCES[:2]:
            px = _read_key(folder / rel, kx)
            py = _read_key(folder / rel, ky)
            if px is not None and py is not None:
                got[(px, py)] = f"{rel}:{kx}/{ky}"
        if len(got) != 1:
            return None
        (px, py), src = next(iter(got.items()))
        return _with_origins(folder, px, py, f"{src}+{UNCHECKED_SOURCE_TAG}")
    except Exception as e:
        note_read_failure(e)
        _LOG.warning("정보파일 없는 폴더의 die 격자를 읽지 못함: %s", folder, exc_info=True)
        return None


def _die_map_origins(folder: Path, px: float, py: float
                     ) -> Optional[tuple[int, int]]:
    """**장비가 쓴 die 맵**에서 ``(col_origin, row_total)`` 을 그대로 읽는다.

    ``s_DieLocation.dat`` 은 그 웨이퍼에 있는 die 전체 목록(좌표)이다.  거기서 나오는
    ``x_index`` 최솟값이 col 기준, ``y_index`` 최댓값이 row 기준이다 — :func:`_col_origin`
    ·:func:`_row_total` 이 웨이퍼 중심에서 **유도**하던 그 값을, 유도하지 않고 장비가
    적어 둔 대로 쓴다.

    실측 근거(웨이퍼 74장 / 장비 11대 / 제품군 5종, ``docs/디바이스_하드코딩_조사.md`` §6-N):

    * ``col_origin`` 은 **74/74 전부** 중심 유도값과 같다.
    * ``row_total`` 은 **73/74 가 같고**, 한 스캔(``EagleTP_108150`` 의 PGEE48)에서만
      1 작다.  그 웨이퍼는 사용자가 장비 화면으로 확인한 값과도 1 어긋나 있었다 —
      즉 이 파일이 맞고 유도식이 틀렸다(서로 독립인 두 소스가 같은 답을 냈다).
    * 그 스캔은 이 파일의 **레코드 배치부터 다르다**(``RecordSize`` 72 vs 나머지 128).
      장비마다 소프트웨어가 다르다는 뜻이라, 배치를 하드코딩하지 않고 옆에 있는
      ``s_DieLocation.dat.md`` 를 읽어 따라간다.

    ⚠ **장비별·자재별 상수를 만들지 마라.**  그 표본에서 장비와 자재는 완전히 얽혀 있어
    (그 장비의 웨이퍼가 1장뿐) 무엇이 원인인지 구분되지 않는다.  게다가 같은 장비라도
    값이 고정이라는 보장이 없다(사용자 확인 — 소프트웨어가 갱신될 수 있다).  그래서
    이 함수는 **스캔 폴더마다 그 폴더의 파일을 읽는다** — 원인을 몰라도 맞는다.

    ⚠ 이 함수는 **자기가 확인할 수 있는 것만** 믿는다 — ``.md`` 가 없거나, 레코드 수가
    안 맞거나, die 가 :data:`_MIN_DIE_MAP` 개 미만이거나, 인덱스가 상식 범위를 벗어나면
    ``None`` 을 돌려 기존 유도 경로로 넘긴다.  전 구간 fail-safe.
    """
    cells = die_map_cells(folder, px, py)
    if cells is None:
        return None
    return min(i for i, _ in cells), max(j for _, j in cells)


def lot_die_map_cells(folder: Path, px: float, py: float
                      ) -> Optional[frozenset[tuple[int, int]]]:
    """자기 die 맵에 **같은 LOT(형제 슬롯 폴더)의 die 맵을 합친** 칸 집합.  자기 맵이 없으면 None.

    die 맵은 **그 웨이퍼의 die 목록**이라, 웨이퍼마다 가장자리 die 가 빠질 수 있다.
    실측(AVAGO 15966TA0 NELA26, 25장 · 중심 25장 동일): 12장은 맨 왼쪽 열이 목록에
    없어 ``min(x_index)`` 가 3, 나머지는 2 였다.  장비는 25장 모두 2 기준으로 표시했다 —
    01C1(맵 3)의 LIVE 파일명 20장이 전부 ``x_index − 2`` 였고(앱은 1 작게 냈다),
    07F6(맵 2)도 Conder 와 일치했다.  즉 기준은 웨이퍼 목록이 아니라 **격자**의 것이다.

    col·row 기준(:func:`_with_origins`)과 Wafer map 의 칸(``wafer_map``)이 **같은 집합**을
    쓰도록 이 함수 하나로 계산한다.  합치는 조건(어긋나면 자기 맵 그대로):

    * 자기 폴더의 웨이퍼 중심을 안다 — 모르면 유도값이 상수라 '같은 격자' 를 가를 수 없다.
    * 형제의 pitch · 지름 · 중심 유도값이 같다(= stage 위 같은 격자).
    * 형제 칸은 **이 웨이퍼 원 안에 온전히 드는 것만** 받는다 — 실측 맵 5장(T254·NELA26
      ·PGEE48·XYA2, 관측)의 칸은 전부 원 안에 온전히 들었다.  원 밖 칸 하나가 LOT 전체의
      기준을 끌어내리지 못하게 한다(±1 클램프는 유도값과 비교하므로 그걸 못 막는다).

    전 구간 fail-safe.

    슬롯마다 형제를 전부 훑으므로(N²) 폴더 단위로 캐시한다(:func:`_lot_cells`) — 기준을 정한
    camtek_geometry 와 Wafer map 이 같은 집합을 다시 세지 않는다.  형제 목록을 못 읽은 결과
    (NAS 일시 오류)는 기억하지 않는다."""
    try:
        return _lot_cells(folder, px, py)
    except OSError as e:
        note_read_failure(e)
        return die_map_cells(folder, px, py)


@cache_reads(256)
def _lot_cells(folder: Path, px: float, py: float
               ) -> Optional[frozenset[tuple[int, int]]]:
    own = die_map_cells(folder, px, py)
    if own is None:
        return None
    key = _grid_key(folder, px, py)
    if key is None:
        return own
    dia, (cx, cy), _ = key
    r = dia / 2.0
    siblings = sorted(p for p in nas_wait.iterdir(folder.parent)     # OSError 는 캐시하지 않고 위로
                      if p != folder and is_file(p / _DIE_MAP_FILE))
    union: set[tuple[int, int]] = set()
    for sib in siblings:
        sib_key = _grid_key(sib, px, py)
        if sib_key is None or sib_key[::2] != key[::2]:
            continue                      # 다른 자재·다른 격자(웨이퍼 위치)는 섞지 않는다
        union |= die_map_cells(sib, px, py) or frozenset()
    # 원 안 판정은 이 폴더 값(중심·지름)만 쓰므로 형제 칸을 모아 한 번만 거른다.
    return own | {(i, j) for i, j in union - own
                  if all(math.hypot(x - cx, y - cy) <= r
                         for x in (i * px, (i + 1) * px) for y in (j * py, (j + 1) * py))}


@cache_reads(1024)
def _grid_key(folder: Path, px: float, py: float):
    """``(지름, 중심, 중심 유도 (col_origin, row_total))`` — 형제 비교용.  pitch 가 다르거나
    중심을 모르면 None.  슬롯마다 형제를 전부 훑으므로(N²) 폴더 단위로 캐시한다 —
    :func:`camtek_geometry` 도 폴더 단위 캐시라 같은 수명이다."""
    if (peek_die_pitch(folder) or (None, None))[:2] != (px, py):
        return None
    cx, cy = _wafer_center(folder)
    if cx is None or cy is None:
        return None
    dia = _read_diameter(folder)
    return dia, (cx, cy), (_col_origin(cx, dia, px), _row_total(cy, dia, py))


# die 맵이 '웨이퍼 전체' 로 인정받으려면 웨이퍼 원 안에 온전히 드는 칸의 이만큼은 담아야
# 한다.  관측: 전체 맵 0.88(T254 GX57001305)·0.95(NELA26 25장)·0.96(PGEE48),
# 부분 맵 0.38(T254 GX57007306 — 50칸, row 기준이 1 작아 LIVE 248장 전부 row 1 어긋남).
# 0.7 은 그 사이에 둔 **가정**이다(표본 제품 4종).  가장자리 제외 폭이 큰 제품은 전체 맵도
# 0.7 아래로 떨어질 수 있는데, 그때는 맵을 버리고 검증된 중심 유도로 간다(경고가 남는다).
# 판정은 기준을 정하는 집합(LOT 합집합)에 한다 — 자기 맵이 비어도 형제가 격자를 채우면
# 기준은 격자의 것이라 맞다(AVAGO 와 같은 이유).
_MIN_MAP_COVERAGE = 0.7


def _covers_wafer(cells, cx: Optional[float], cy: Optional[float], dia: float,
                  px: float, py: float, folder: Path) -> bool:
    """die 맵이 웨이퍼 전체 목록인가 — 일부 die 만 담긴 맵이면 min/max 가 좁아져 기준이
    ±1 안에서 **조용히** 틀어진다(±1 클램프로는 못 거른다).

    중심을 모르면 맵이 차지한 범위의 가운데를 중심으로 놓고 센다 — 원 안에 온전히 드는
    칸 수는 웨이퍼가 어디 놓였든 거의 같아서(T254: 131 안팎) 부분 맵(50칸)을 가른다.
    중심이 없다고 판정을 건너뛰면 ±1 클램프가 상수 폴백과 비교하게 돼 부분 맵이 그대로
    통과한다."""
    if cx is None:
        cx = (min(i for i, _ in cells) + max(i for i, _ in cells) + 1) * px / 2.0
    if cy is None:
        cy = (min(j for _, j in cells) + max(j for _, j in cells) + 1) * py / 2.0
    r = dia / 2.0
    inside = sum(
        1 for i in range(math.floor((cx - r) / px), math.ceil((cx + r) / px))
        for j in range(math.floor((cy - r) / py), math.ceil((cy + r) / py))
        if all(math.hypot(x - cx, y - cy) <= r
               for x in (i * px, (i + 1) * px) for y in (j * py, (j + 1) * py)))
    if inside and len(cells) < _MIN_MAP_COVERAGE * inside:
        _LOG.warning("%s 가 웨이퍼 die 의 일부(%d/%d칸)만 담고 있어 쓰지 않습니다"
                     "(부분 맵 — 기준이 좁아진다): %s", _DIE_MAP_FILE, len(cells),
                     inside, folder)
        return False
    return True


def die_map_cells(folder: Path, px: float, py: float
                  ) -> Optional[frozenset[tuple[int, int]]]:
    """die 맵의 die 전체 — ``(x_index, y_index)`` 집합(stage 인덱스, 보정 전).

    :func:`_die_map_origins` 와 **같은 읽기**다(그 함수의 fail-safe 조건이 전부 여기 있다).
    Wafer map 이 'die 가 실제로 있는 칸' 만 격자로 그리는 데 쓴다.  같은 LOT 의 형제
    슬롯이 서로의 맵을 읽으므로(:func:`lot_die_map_cells`) 파일 단위로 캐시한다 —
    키에 수정 시각·크기를 넣어 파일이 바뀌면 다시 읽는다."""
    for base in _search_dirs(folder):
        dat = base / _DIE_MAP_FILE
        try:
            st = nas_wait.stat(dat)
            md = nas_wait.stat(Path(str(dat) + ".md"))
        except OSError as e:
            note_read_failure(e)
            continue
        got = _dat_cells(dat, st.st_mtime_ns, st.st_size, md.st_mtime_ns, px, py)
        if got is not None:
            return got
    return None


@cache_reads(256)
def _dat_cells(dat: Path, _mtime_ns: int, _size: int, _md_mtime_ns: int,
               px: float, py: float) -> Optional[frozenset[tuple[int, int]]]:
    layout = _dat_layout(dat)
    if layout is None:
        return None
    rec, fields = layout
    try:
        off_x, vt_x = fields["x"]
        off_y, vt_y = fields["y"]
    except KeyError:
        return None
    if vt_x != _VT_DOUBLE or vt_y != _VT_DOUBLE:
        return None
    try:
        data = nas_wait.read_bytes(dat)
    except OSError as e:
        note_read_failure(e)
        return None
    if rec <= 0 or not data or len(data) % rec:
        return None
    count = len(data) // rec
    if count < _MIN_DIE_MAP:
        return None
    cells: set[tuple[int, int]] = set()
    try:
        for i in range(count):
            b = i * rec
            x = struct.unpack_from("<d", data, b + off_x)[0]
            y = struct.unpack_from("<d", data, b + off_y)[0]
            cells.add((math.floor(x / px), math.floor(y / py)))
    except (struct.error, ValueError, OverflowError) as e:
        # ★ 깨진 맵 하나는 **그 맵만** 버린다.  예전에는 여기서 난 예외가
        #   camtek_geometry 의 except 까지 올라가 LOT 형제 전부가 기하 None(=절대좌표)
        #   으로 조용히 떨어졌다(사이드카 오프셋이 레코드 밖이거나 x 가 nan 일 때).
        _LOG.warning("%s 를 읽지 못해 이 die 맵은 쓰지 않습니다(%s): %s", dat.name, e, dat)
        return None
    col_origin = min(i for i, _ in cells)
    row_total = max(j for _, j in cells)
    # 상식 범위: stage 위 웨이퍼가 지름 두 배보다 멀리 갈 수 없다.  예전에는 고정 상한
    # _MAX_DIE_INDEX(200)였는데 작은 die 의 정당한 맵(GNF7K21 960×665 → row 452)을 버렸다.
    if not (0 <= col_origin <= max(_MAX_DIE_INDEX, 2 * _MAX_DIAMETER / px)
            and 0 <= row_total <= max(_MAX_DIE_INDEX, 2 * _MAX_DIAMETER / py)):
        return None
    return frozenset(cells)


def _dat_layout(dat: Path) -> Optional[tuple[int, dict[str, tuple[int, int]]]]:
    """``<이름>.dat.md`` 가 알려 주는 ``(레코드크기, {필드: (오프셋, vartype)})``.

    장비 소프트웨어마다 레코드 배치가 달라서(실측 72 / 128) 하드코딩할 수 없다.
    사이드카가 없거나 형식이 아니면 ``None``."""
    txt = read_ini_text(Path(str(dat) + ".md"))
    if not txt:
        return None
    m = _RECSIZE_PAT.search(txt)
    if not m:
        return None
    fields = {name: (int(off), int(vt))
              for name, off, vt in _FIELD_PAT.findall(txt)}
    return (int(m.group(1)), fields) if fields else None


# KLA 원점을 헤더의 웨이퍼 중심(SampleCenterLocation)으로 유도했다는 꼬리표.  그 밖의 경로
# (SampleTestPlan 최솟값 · 상수)는 번호가 틀렸을 수 있어 화면·엑셀에 경고를 단다.
KLA_CENTER_SOURCE = "DiePitch+SampleCenterLocation"


def _kla_zero(center: float, diameter: float, pitch: float) -> Optional[int]:
    """die 인덱스 원점 = **−(웨이퍼에 온전히 들어오는 첫 인덱스)**.  비상식적이면 None.

    ``col = XINDEX + zero_x`` 가 0 부터 시작하게 하는 값이다.  Camtek
    :func:`_col_origin` 과 **같은 규칙**이고, KLA 는 Y 가 위로 커져서 두 축 모두 '첫' 을
    쓴다(Camtek 은 Y 가 아래로 커져 row 만 '마지막' 을 쓴다 — :func:`_row_total`)."""
    zero = -math.ceil((center - diameter / 2.0) / pitch)
    return zero if 0 <= zero <= _MAX_DIE_INDEX else None


def _kla_zeros_from_center(text: str, px: float, py: float
                           ) -> Optional[tuple[int, int]]:
    """``SampleCenterLocation`` + ``SampleSize`` 로 ``(zero_x, zero_y)`` 산출.

    실측 검증(``docs/디바이스_하드코딩_조사.md`` §6-K) — 사용자가 장비로 확인한 KLA↔Camtek
    대응 **7건이 두 device 에서 전부 일치**한다(T254 `zero=(9,4)`, TB500 `zero=(3,3)`).
    ``SampleTestPlan`` 범위와도 5웨이퍼 × 2축 전부 맞는다."""
    cm = _SAMPLE_CENTER_PAT.search(text)
    sm = _SAMPLE_SIZE_PAT.search(text)
    if cm is None or sm is None:
        return None
    try:
        cx, cy = float(cm.group(1)), float(cm.group(2))
        dia = float(sm.group(1)) * 1000.0        # SampleSize 는 mm 단위
    except ValueError:
        return None
    if not (_MIN_DIAMETER <= dia <= _MAX_DIAMETER):
        return None
    zx, zy = _kla_zero(cx, dia, px), _kla_zero(cy, dia, py)
    return None if zx is None or zy is None else (zx, zy)


def parse_kla_header(text: str) -> Optional[KlaGeometry]:
    """KLA ``.001`` 헤더 텍스트 → KlaGeometry.  DiePitch 가 없으면 None.

    ``zero_x``/``zero_y`` 는 **``SampleCenterLocation`` 기하**로 구한다 — Camtek 의
    ``col_origin``/``row_total`` 과 같은 규칙이라 두 장비가 자동으로 정렬된다.
    ⚠ ``KLA_ZERO_Y=4`` 를 상수로 쓰던 시절엔 **TB500 자재에서 row 가 1 컸다**(실측:
    `08235234EWA1` 은 3 이 맞다).  device 마다 다른 값이므로 상수로 되돌리지 말 것.

    그게 없을 때만 옛 경로로 폴백한다: ``zero_x`` 는 ``SampleTestPlan`` 의 XINDEX
    최솟값, ``zero_y`` 는 상수.  ⚠ 그 목록에는 **검사한 die 만** 있어서 맵 가장자리
    행/열이 통째로 미사용이면 최솟값이 맵 원점과 어긋난다 — 그래서 폴백이다.

    순수 함수 — 파일 없이 헤드리스 테스트할 수 있다.
    """
    pm = _DIEPITCH_PAT.search(text)
    if pm is None:
        return None
    try:
        px, py = float(pm.group(1)), float(pm.group(2))
    except ValueError:
        return None
    if not (_MIN_PITCH <= px <= _MAX_PITCH and _MIN_PITCH <= py <= _MAX_PITCH):
        return None

    zeros = _kla_zeros_from_center(text, px, py)
    if zeros is not None:
        return KlaGeometry(pitch_x=px, pitch_y=py, zero_x=zeros[0], zero_y=zeros[1],
                           source=KLA_CENTER_SOURCE)

    zero_x, src = KLA_ZERO_X, "DiePitch"
    tm = _TESTPLAN_PAT.search(text)
    if tm:
        pairs = _INDEX_PAIR_PAT.findall(tm.group(1))
        if pairs:
            zero_x = -min(int(a) for a, _ in pairs)
            src = "DiePitch+SampleTestPlan"
    return KlaGeometry(pitch_x=px, pitch_y=py, zero_x=zero_x, zero_y=KLA_ZERO_Y,
                       source=src)


@cache_reads(256)
def kla_geometry(folder: Path) -> KlaGeometry:
    """폴더의 KLA die 격자 기하.  못 읽으면 TB500 폴백(+경고).  fail-safe."""
    from . import kla_info        # 순환 import 회피

    try:
        info = kla_info._find_info_file(folder)
        if info is not None:
            head = nas_wait.read_head(info, kla_info._HEAD_BYTES)
            geom = parse_kla_header(head.decode("utf-8", errors="replace"))
            if geom is not None:
                if geom.source == "DiePitch":
                    _LOG.warning(
                        "KLA %s 에 SampleTestPlan 이 없어 die 인덱스 원점 X 도 "
                        "기본값(%d)을 씁니다.", info.name, KLA_ZERO_X)
                elif geom.source == "DiePitch+SampleTestPlan":
                    # 검사한 die 목록의 최솟값 — 가장자리 열을 검사하지 않은 레시피면 원점이
                    # 어긋나고, row 원점은 상수다(부분 목록에서 원점을 잡는 같은 부류의 위험,
                    # 좌표 전반 점검 2026-10-24).  조용히 쓰지 않는다.
                    _LOG.warning(
                        "KLA %s 에 SampleCenterLocation 이 없어 die 원점을 검사 목록"
                        "(SampleTestPlan) 최솟값 X=%d · 기본값 Y=%d 로 잡습니다 — 목록이 "
                        "일부 die 만 담으면 col/row 가 어긋날 수 있습니다.",
                        info.name, geom.zero_x, geom.zero_y)
                return geom
        _LOG.warning(
            "KLA die 격자 정보를 찾지 못해 기본값을 씁니다: %s", folder)
        return FALLBACK_KLA
    except Exception as e:
        note_read_failure(e)
        _LOG.warning("KLA die 격자 판독 실패 — 기본값 사용: %s", folder, exc_info=True)
        return FALLBACK_KLA


# `SampleTestPlan <개수>` + (XINDEX YINDEX) 쌍 — 개수까지 잡아 잘린 목록을 가려낸다.
_TESTPLAN_BLOCK_PAT = re.compile(r'SampleTestPlan\s+(\d+)(.*?);', re.IGNORECASE | re.DOTALL)


def parse_kla_test_plan(text: str) -> Optional[frozenset]:
    """KLA ``.001`` 본문 → **검사한 die** ``{(XINDEX, YINDEX)}``.  못 믿으면 None.

    Wafer map 의 KLA 칸은 이 목록이다 — 예전엔 원 안에 온전히 드는 die 를 전부 계산으로 그려
    검사하지 않은 die 도 나왔다(T254 00MEU018XYG1: 계산 131 · 목록 127, 관측 2026-12-05).
    근거(관측, 수집 KLA 49 파일): 결함 975개의 (XINDEX, YINDEX) 가 전부 목록 안이고, 끝의
    ``SummaryList`` NDIE 가 목록 개수와 같다(요약이 있는 47/47).  ``RemovedDieList`` 는 목록과
    겹치지 않는 원 밖 가장자리 die 라(5 파일, 겹침 0) 그리지 않는다.

    블록이 여럿이면(검사 Test 가 여럿) 합친다.  적힌 개수와 읽은 쌍 수가 다르거나 중복이
    있으면(파일이 중간에 끊김 등) None — 일부만 그리느니 호출부가 계산 격자로 돌아간다.
    순수 함수 — 파일 없이 헤드리스 테스트한다."""
    cells: set = set()
    blocks = _TESTPLAN_BLOCK_PAT.findall(text or "")
    for declared, body in blocks:
        pairs = [(int(a), int(b)) for a, b in _INDEX_PAIR_PAT.findall(body)]
        if int(declared) <= 0 or len(pairs) != int(declared) or len(set(pairs)) != len(pairs):
            return None
        cells.update(pairs)
    return frozenset(cells) if cells else None


@cache_reads(256)
def kla_test_plan(folder: Path) -> Optional[frozenset]:
    """폴더 KLA 정보파일의 검사 die 목록(:func:`parse_kla_test_plan`).  없거나 못 믿으면 None.

    헤더 앞부분만 읽는 :func:`kla_geometry` 와 달리 **파일 전체**에서 읽는다 — 작은 die 제품은
    목록이 64 KB 를 넘을 수 있다.  fail-safe."""
    from . import kla_info        # 순환 import 회피

    try:
        info = kla_info._find_info_file(folder)
        if info is None:
            return None
        text = read_ini_text(info) or ""
        cells = parse_kla_test_plan(text)
        if cells is None and _TESTPLAN_BLOCK_PAT.search(text):
            _LOG.warning("KLA %s 의 검사 die 목록(SampleTestPlan)이 적힌 개수와 맞지 않아 "
                         "Wafer map 칸을 계산으로 그립니다.", info.name)
        return cells
    except Exception as e:
        note_read_failure(e)
        _LOG.warning("KLA 검사 die 목록 판독 실패 — 칸을 계산으로 그립니다: %s", folder,
                     exc_info=True)
        return None
