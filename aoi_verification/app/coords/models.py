"""좌표 데이터 모델 + die 격자 변환 **폴백** 상수.

아래 상수들은 TB500 한 대의 실측값이다.  **평상시에는 쓰이지 않는다** —
:mod:`~.wafer_geometry` 가 결과 폴더의 ``Params_WaferInfo.ini`` / KLA ``.001`` 에서
읽은 값을 쓰고, 그게 없을 때만 여기로 떨어진다(그때 경고를 남긴다)."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Optional

__all__ = ["DefectCoord", "DefectGeometry", "CAMTEK_PITCH_X", "CAMTEK_PITCH_Y",
           "NUMBER_WARN_NO_GRID", "NUMBER_WARN_NO_TABLE", "NUMBER_WARN_KLA_GUESS",
           "NUMBER_WARN_TABLE_EDGE", "NUMBER_WARN_SHIFT_UNKNOWN", "NUMBER_WARN_SHIFT_DOUBT",
           "NUMBER_WARN_PITCH_UNCHECKED",
           "CAMTEK_COL_OFFSET", "DEFAULT_WAFER_DIAMETER",
           "KLA_ZERO_X", "KLA_ZERO_Y",
           "SURFACE_AREA_FACTOR", "SURFACE_LEN_FACTOR",
           "DIE_GATE", "gate_cells", "in_gate"]


# col/row 번호가 **틀렸을 수 있는** 이유 — :attr:`DefectCoord.number_warn`.  빈 문자열이면
# 정상이고 화면·엑셀에 아무 표시도 하지 않는다(사용자 결정 2026-10-25: 문제가 있을 수 있을
# 때만 경고).  근거: 장비가 번호 기준을 적어 둔 ``ProductInfo.ini [ExportData]`` 를 읽으면
# 장비 번호와 같았고(관측, 8 LOT), 그 밖의 경로는 웨이퍼 기하에서 유도한 값이다.
NUMBER_WARN_NO_GRID = "no_grid"      # die 격자를 못 읽어 col 을 상수(CAMTEK_COL_OFFSET)로 계산
NUMBER_WARN_NO_TABLE = "no_table"    # Camtek 번호표([ExportData])·die 목록(DieLut.dat)이 없고 계산도 서로 달라 유도값
NUMBER_WARN_KLA_GUESS = "kla_guess"  # KLA 헤더에 웨이퍼 중심이 없어 원점을 목록·상수로 정함
NUMBER_WARN_TABLE_EDGE = "table_edge"  # 번호표 범위가 웨이퍼 원보다 딱 1칸 넓어 장비 화면 확인 전(wafer_geometry._export_edge_origins)
# Conder LIVE 파일명 — 화면 번호 시프트를 LOT 맵으로 확인하지 못함(camtek_live.resolve).  번호는 그대로다.
NUMBER_WARN_SHIFT_UNKNOWN = "shift_unknown"  # 시프트를 쓴 적 있는 Job 인데 맵으로 확인 못 함 — 한 칸 다를 수 있음
NUMBER_WARN_SHIFT_DOUBT = "shift_doubt"      # 시프트를 못 정했고 0 으로도 맵 불량 칸에 안 맞음 — 몇 칸 어긋났을 수 있음
# 정보파일(ColorImageGrabingInfo.ini)이 없어 파일 pitch 를 검산 없이 쓴 Surface.flt Defect(wafer_geometry.unchecked_geometry).
NUMBER_WARN_PITCH_UNCHECKED = "pitch_unchecked"


@dataclass(frozen=True)
class DefectCoord:
    """변환 완료된 defect 좌표 — 세 소스(Camtek INI / LIVE 파일명 / KLA .001) 공통 표현."""
    col: int       # 0-based 표준 die column (Camtek/KLA 통일)
    row: int       # 0-based 표준 die row (아래에서 위, Camtek/KLA·현물 웨이퍼 맵 정렬)
    x: float       # die 내부 local X (µm)
    y: float       # die 내부 local Y (µm)
    source: str    # "camtek_ini" | "camtek_live" | "kla"
    # KLA 원본 die-내부 좌표(XREL/YREL, µm) — source="kla" 일 때만 채운다.
    # 엑셀에 'Camtek 좌표계 변환값'과 'KLA 자체 좌표값'을 함께 표기하기 위함.
    native_x: Optional[float] = None
    native_y: Optional[float] = None
    # Camtek 레시피의 화면 번호 시프트(``Recipe.ini [Display] DisplayColShift/RowShift``).
    # ``col``/``row`` 는 **실제 die**(매칭·Wafer map 위치·KLA·LOT 맵 txt 와 같은 번호)이고,
    # 장비 화면·LIVE 파일명은 여기에 시프트를 더한 번호를 쓴다(T254 FS UBM, 관측).
    # 화면·엑셀 표기만 :attr:`screen_col`/:attr:`screen_row` 를 쓴다(사용자 결정 2026-10-25).
    col_shift: int = 0
    row_shift: int = 0
    # 번호가 틀렸을 수 있는 이유(``NUMBER_WARN_*``).  빈 문자열 = 정상(표시 없음).
    number_warn: str = ""

    @property
    def screen_col(self) -> int:
        """장비 화면에 보이는 col 번호."""
        return self.col + self.col_shift

    @property
    def screen_row(self) -> int:
        """장비 화면에 보이는 row 번호."""
        return self.row + self.row_shift


# 같은 die 로 보는 번호 차이 — 정답 도구(AOI Data Viewer VBA ``Module_Compare``)의
# ``Abs(col차)<=1 And Abs(row차)<=1``.  KLA ↔ Camtek 처럼 두 장비의 die 인덱스가 1 어긋날 수 있어
# 정확 일치만 하면 매칭이 전멸한다.  매칭(`coord_matcher._match_neighbors`) · 좌표 보정
# (`calibration`) · Notch 자동(`notch_auto`)이 이 한 곳을 쓴다 — 한쪽만 고치면 보정 · Notch 가
# 매칭과 다른 짝을 보고 값을 낸다.  가드: ``dev/tests/test_die_gate.py``.
DIE_GATE = 1


def gate_cells(col: int, row: int) -> list:
    """``(col, row)`` 와 같은 die 로 보는 칸들 — col 바깥 · row 안쪽 순서.

    순서를 바꾸지 마라: 거리가 같은 후보 · 보정 투표의 동점이 들어온 순서로 갈린다."""
    span = range(-DIE_GATE, DIE_GATE + 1)
    return [(col + dc, row + dr) for dc in span for dr in span]


def in_gate(a: DefectCoord, b: DefectCoord) -> bool:
    """두 좌표가 같은 die 로 보는 번호 차이 안인가(:func:`gate_cells` 와 같은 규칙)."""
    return abs(a.col - b.col) <= DIE_GATE and abs(a.row - b.row) <= DIE_GATE


@dataclass(frozen=True)
class DefectGeometry:
    """결과 파일(Surface.flt · Height.flt) 레코드에서 뽑은 결함 핵심 정보.

    area/width/length 는 µm 환산값, contrast 는 원값, zone/recipe 는 분류 코드.
    ``kind == KIND_HEIGHT``(Height.flt) 이면 area/width/length/contrast 는 ``None`` 이고
    ``height_um`` 이 채워진다 — 그 레코드에는 그 값들이 없다."""
    area_um2: Optional[float]     # area(px²) × pixel_um²
    width_um: Optional[float]     # BlobBreadth(px) × pixel_um
    length_um: Optional[float]    # BlobFeretMax(px) × pixel_um
    contrast: Optional[float]     # Surface.flt Contrast (그대로)
    zone: int           # Surface.flt zone 코드 (예: 1=PI Opening, 63=Scan Area)
    recipe: Optional[int]  # Surface.flt recipe 코드. 그 칸이 없는 레이아웃(구형 장비)은 None
    pixel_um: float     # 환산에 쓴 2D 스캔 픽셀 크기(µm/px). 결과 폴더에서 읽음(없으면 0.77)
    zone_name: str = ""    # recipe 파일의 ZoneName(자재별). 없으면 빈 문자열(코드만 표시)
    recipe_name: str = ""  # recipe 파일의 RecipeName(자재별). 없으면 빈 문자열(코드만 표시)
    kind: str = "Surface"  # 결과 파일 — KIND_SURFACE | KIND_HEIGHT (장비 Export Type 의 앞부분)
    height_um: Optional[float] = None   # Height.flt height (Export 의 Height 값)
    type_name: str = ""    # 종류 이름(EquipmentClassifications.ini, 예: Missing Bump). 없으면 빈 문자열
    class_name: str = ""   # 분류 이름(ManReClassify.ini, 예: B R Height LSL = Export Classify). 없으면 빈 문자열


KIND_SURFACE = "Surface"
KIND_HEIGHT = "Height"


# ── Camtek INI 변환 폴백 상수 ────────────────────────────────────────────
# 변환식 (장비 화면 정답 4-device 실측으로 확정 — docs/디바이스_하드코딩_조사.md):
#   col = x_index - col_origin      col_origin = ceil((Center_X − D/2) / pitch_x)
#   row = row_total - y_index       row_total  = floor((Center_Y + D/2) / pitch_y) − 1
#   x   = floor(X - x_index × pitch_x)            ← 장비 표기는 반올림이 아니라 버림
#   y   = floor(Y - y_index × pitch_y)
# col·row 기준은 상수가 아니라 **웨이퍼의 stage 위치**에서 나온 유도값이다.  아래
# CAMTEK_COL_OFFSET / DEFAULT_WAFER_DIAMETER 는 Center_* 가 미기록일 때의 폴백 재료다.
# pitch 는 평상시 Params_WaferInfo.ini `[Geometry] DieStep_X/Y` 에서 읽는다.
CAMTEK_PITCH_X: float = 37247.7   # µm/die (TB500 폴백)
CAMTEK_PITCH_Y: float = 44905.4   # µm/die (TB500 폴백)
# col 오프셋 2 는 pitch 가 전혀 다른 3개 device(25022.9/37247.7/27474.5)에서 모두 성립 —
# 자재별 값이 아니라 고정 시스템 오프셋이라는 실측 증거가 있다(물리적 의미는 미확정).
# 장비 판독: INI `Col=8, Row=5` → 화면 `col=6, row=2` (맵 왼쪽 맨 아래가 (0,0)).
CAMTEK_COL_OFFSET: int = 2
# 웨이퍼 직경(µm) — die 격자 원점 계산용.  평상시에는 Params_WaferInfo.ini
# `[Geometric] Diameter` 에서 읽고, 없을 때만 이 값을 쓴다
# (실측 확인: 현재 모든 device 가 300 mm).
DEFAULT_WAFER_DIAMETER: float = 300000.0
# ⚠ row 기준을 상수(7)로 박았다가 pitch_y 가 다른 device(31831.4)에서 row=−2 가 나온
# 적이 있다.  지금은 `Center_Y` 에서 유도하고, 미기록일 때만 ceil(Diameter/pitch_y) 로
# 폴백한다(장비 화면 정답 4사례가 그 값).  **상수로 되돌리지 말 것** — 근거는
# docs/디바이스_하드코딩_조사.md §6-A(옛 식)·§6-J(유도식).

# ── KLA .001 변환 폴백 상수 (TB500 실측) ──────────────────────────────────
# col = XINDEX + KLA_ZERO_X
# row = YINDEX + KLA_ZERO_Y
# x   = round(XREL)
# y   = round(DiePitchY - YREL)
# ⚠ 아래 둘은 이제 **폴백 전용**이다.  평상시에는 `.001` 헤더의 SampleCenterLocation
# 으로 유도한다(wafer_geometry._kla_zeros_from_center) — Camtek col_origin/row_total 과
# 같은 '웨이퍼에 온전히 들어오는 첫 die' 규칙이라 두 장비가 자동으로 정렬된다.
# ⚠ **KLA_ZERO_Y 는 device 마다 다르다** — 상수로 되돌리지 말 것.  사용자가 장비로 확인한
# 7건(2개 device)에서 T254 는 4, TB500 은 **3** 이었다(조사 §6-K).  상수 4 를 쓰던 동안
# TB500 자재의 KLA row 가 전 구간 1 컸다.
KLA_ZERO_X: int = 3   # 폴백 — SampleTestPlan 의 −min(XINDEX) 도 못 구할 때
KLA_ZERO_Y: int = 4   # 폴백 — SampleCenterLocation 이 없을 때(TB500 실측 상수)

# ── Surface.flt geometry 환산 상수 (보고서: 1 px = 0.77 µm) ────────────────
# area_um2  = area(px²)        × SURFACE_AREA_FACTOR (= 0.77²)
# width_um  = BlobBreadth(px)  × SURFACE_LEN_FACTOR
# length_um = BlobFeretMax(px) × SURFACE_LEN_FACTOR
SURFACE_LEN_FACTOR: float = 0.77      # px → µm (선형)
SURFACE_AREA_FACTOR: float = 0.5929   # px² → µm² (= 0.77²)
