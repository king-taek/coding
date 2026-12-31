"""이미지 → 결함 geometry(area/width/length/contrast) best-effort 리졸버.

이미지의 절대 좌표(:mod:`abs_coord`)를 Surface.flt(:mod:`surface_flt`)의
ActualX/ActualY 와 nearest-match 해 해당 레코드의 geometry 를 환산해 돌려준다.

모든 자재에 적용되지 않으므로(KLA·Surface.flt 없음·좌표/recipe 불일치) 단순 None 이
아니라 **사유(status)** 를 함께 돌려준다 — 엑셀에서 '미지원 자재' vs '데이터 없음' 을
명시적으로 구분해 표기하기 위함.

    status = "ok"       geometry 있음
    status = "disabled" Surface.flt 스키마 미충전 → 기능 비활성(마커도 표시 안 함)
    status = "no_flt"   폴더에 Surface.flt 자체가 없음 → 측정정보 미지원 자재
    status = "no_data"  Surface.flt 는 있으나 좌표 매칭 실패/데이터 없음 → 측정정보 없음
    status = "unread"   폴더나 파일을 못 읽었다(서버 끊김 등) — 없는 자재 · 없는 값이라고 하지 않는다

전 구간 fail-safe — 절대 raise 하지 않는다.
"""

from __future__ import annotations

import logging
import math
from bisect import bisect_left, bisect_right
from dataclasses import dataclass
from pathlib import Path
from typing import Optional

from ..utils import nas_wait
from . import abs_coord, camtek_ini, class_names, height_flt, pixel_size, recipe_name, surface_flt, zone_name
from .ini_text import cache_reads, note_read_failure, read_failures
from .models import DefectGeometry, KIND_HEIGHT, SURFACE_LEN_FACTOR
from .surface_flt import RawRecord

__all__ = ["resolve", "from_record", "GeometryResult", "GEOMETRY_MATCH_TOL"]

_LOG = logging.getLogger("aoi.coords")

# 사진 정보 ``Type`` 0 = Surface — EquipmentClassifications.ini [SURFACE] 의 ``-1 =0`` 과 같다(파일).
_SURFACE_PHOTO_TYPE = 0

# 보고서 기준: 좌표 거리 ≤ 5 µm 면 동일 defect 로 강하게 판단.
GEOMETRY_MATCH_TOL: float = 5.0


@dataclass(frozen=True)
class GeometryResult:
    status: str                          # "ok" | "disabled" | "no_flt" | "no_data" | "unread"
    geometry: Optional[DefectGeometry]   # status == "ok" 일 때만 채워짐


# {id(records) → (records, 정렬된 x 목록, 그 x 의 원래 인덱스)} — Surface.flt 한 폴더당
# 한 번만 정렬한다.  키가 id 라서 **records 자신을 함께 쥐고** 같은 객체인지 확인한다
# (id 는 객체가 사라지면 재사용된다).  폴더 수만큼만 쌓이게 상한을 둔다.
_X_INDEX: dict = {}
_X_INDEX_MAX = 64


def _x_index(records: tuple[RawRecord, ...]):
    hit = _X_INDEX.get(id(records))
    if hit is not None and hit[0] is records:
        return hit[1], hit[2]
    # NaN 은 정렬을 깨고, 예전 루프에서도 절대 뽑히지 않았다(비교가 전부 거짓) — 뺀다.
    pairs = sorted((r.actual_x, i) for i, r in enumerate(records)
                   if r.actual_x == r.actual_x)
    xs = [p[0] for p in pairs]
    idx = [p[1] for p in pairs]
    if len(_X_INDEX) >= _X_INDEX_MAX:
        _X_INDEX.clear()
    _X_INDEX[id(records)] = (records, xs, idx)
    return xs, idx


def _nearest(records: tuple[RawRecord, ...],
             xy: tuple[float, float],
             tol: float) -> Optional[RawRecord]:
    """xy 에 가장 가까운 레코드를 반환(거리 ≤ tol).  없으면 None.

    ★ 레코드 전부를 훑지 않는다.  Surface.flt 는 웨이퍼 전체 결함(수만 건)이라 사진마다
    전수 비교하면 비용이 사진 수 × 레코드 수다(Defect 추출 저장이 느린 원인 후보 —
    추정이며 실측 전이다).  x 로 정렬한 색인에서
    ``|dx| ≤ tol`` 인 것만 꺼내 **원래 순서대로** 같은 비교를 한다 — 그 밖의 레코드는
    예전 루프에서도 뽑힐 수 없었고(거리 ≥ |dx| > tol), 순서가 같으니 동점일 때 뒤의
    레코드가 이기는 규칙까지 같다.  회귀 가드 ``test_surface_flt.test_indexed_nearest_*``."""
    x, y = xy
    xs, idx = _x_index(records)
    lo, hi = bisect_left(xs, x - tol), bisect_right(xs, x + tol)
    best: Optional[RawRecord] = None
    best_d = tol
    for i in sorted(idx[lo:hi]):
        rec = records[i]
        # |dx| > best_d 면 hypot 은 반드시 그보다 크다 — 계산 전에 걸러낸다.
        # 고르는 레코드도, 동점 처리 순서도 그대로다.
        dx = rec.actual_x - x
        if dx > best_d or dx < -best_d:
            continue
        d = math.hypot(dx, rec.actual_y - y)
        if d <= best_d:
            best_d = d
            best = rec
    return best


def _resolve_height(image_path: Path, folder: Path) -> GeometryResult:
    """Height 사진(사진 정보 ``Type=2``) → Height.flt 레코드.  Surface.flt 로는 **절대** 가지 않는다 —
    예전에는 옆에 있는 다른 Surface Defect 의 값이 붙었다(AOI-16 T254 Height 사진 6장, 관측 2026-11-23)."""
    if not height_flt.has_flt(folder):
        # 결과 파일이 하나도 없으면 예전처럼 '미지원 자재' — Surface.flt 만 있으면 '정보 없음'.
        return GeometryResult("no_data" if surface_flt.has_flt(folder) else "no_flt", None)
    xy = abs_coord.absolute_xy(Path(image_path))
    rec = height_flt.nearest(height_flt.load_folder(folder), xy, GEOMETRY_MATCH_TOL) if xy else None
    if rec is None:
        return GeometryResult("no_data", None)
    recipe = None if rec.recipe is None else int(rec.recipe)
    px = pixel_size.scan_pixel_size_xy(folder)
    zone_nm = zone_name.name_for(folder, int(rec.zone), recipe) or ""
    return GeometryResult("ok", DefectGeometry(
        area_um2=None, width_um=None, length_um=None, contrast=None,
        zone=int(rec.zone), recipe=recipe,
        pixel_um=px[0] if px else SURFACE_LEN_FACTOR,
        zone_name=zone_nm,
        recipe_name="" if recipe is None else recipe_name.name_for(folder, recipe) or "",
        kind=KIND_HEIGHT, height_um=float(rec.height),
        type_name=class_names.type_name(folder, height_flt.HEIGHT_PHOTO_TYPE, rec.type),
        class_name=class_names.class_name(folder, rec.reclassify),
    ))


def from_record(folder: Path, rec: RawRecord, photo_type: Optional[int] = _SURFACE_PHOTO_TYPE) -> DefectGeometry:
    """Surface.flt 레코드 하나 → DefectGeometry(µm 환산 · 이름).  :func:`resolve` 와 Color 사진이 없는 Defect
    (:func:`coords.single_info.describe_flt_in_scan`)가 같은 계산을 쓴다.  ``photo_type`` = 사진 정보 ``Type``
    (Color 사진이 없으면 Surface 로 본다 — Surface.flt 레코드다)."""
    # 2D 스캔 픽셀 크기를 결과 폴더에서 읽는다(자재/웨이퍼별로 다름). 없으면 0.77.
    # 면적은 px_x × px_y(이방성)로 환산해야 정확하다(실측: PI3-KMY 는 X≠Y 미세차로
    # 단일 px² 면 0.02~0.03 ㎛² 어긋난다). 선형(width/length)은 px_x 를 쓴다.
    xy = pixel_size.scan_pixel_size_xy(folder)
    if xy is None:
        px_x = px_y = SURFACE_LEN_FACTOR
    else:
        px_x, px_y = xy
    # 구형 장비 레이아웃엔 recipe 칸이 없다(surface_flt) — 지어내지 않고 None.
    recipe = None if rec.recipe is None else int(rec.recipe)
    return DefectGeometry(
        area_um2=rec.area * px_x * px_y,
        width_um=rec.blob_breadth * px_x,
        length_um=rec.blob_feret_max * px_x,
        contrast=rec.contrast,
        zone=int(rec.zone),
        recipe=recipe,
        pixel_um=px_x,
        zone_name=zone_name.name_for(folder, int(rec.zone), recipe) or "",
        recipe_name=("" if recipe is None
                     else recipe_name.name_for(folder, recipe) or ""),
        # 종류 이름은 Surface 사진(Type 0)만 — 다른 검사(예: Type 1 Solder)의 사전으로 Surface 비트를 읽지 않는다.
        type_name=(class_names.type_name(folder, _SURFACE_PHOTO_TYPE, rec.type)
                   if photo_type == _SURFACE_PHOTO_TYPE else ""),
        class_name=class_names.class_name(folder, rec.reclassify),
    )


@cache_reads(256)
def _folder_opens(folder: Path) -> bool:
    """폴더가 지금 보이나 — 드라이브째 떨어지면 그 안의 파일은 '원래 없음' 과 같은 오류를 낸다(폴더당 한 번 본다)."""
    try:
        nas_wait.stat(folder)
        return True
    except OSError as e:
        note_read_failure(OSError(str(e)))          # 결과 사진이 있던 폴더다 — 없다는 답도 못 읽은 것으로 센다
        return False


def resolve(image_path: Path) -> GeometryResult:
    """:func:`_resolve` 와 같되, 값이 없는 까닭이 **못 읽어서**면 ``unread`` 로 바꾼다."""
    before = read_failures()
    res = _resolve(image_path)
    if res.status == "no_flt":
        _folder_opens(Path(image_path).parent)
    if res.status in ("no_flt", "no_data") and read_failures() != before:
        return GeometryResult("unread", None)
    return res


def _resolve(image_path: Path) -> GeometryResult:
    """이미지 → GeometryResult.  실패 사유를 status 로 구분.

    사진 정보 파일의 ``Type`` 이 결과 파일을 정한다 — 2 면 Height.flt(:func:`_resolve_height`),
    그 밖(0 · 키 없음 · 확인 안 된 값)은 예전처럼 Surface.flt."""
    try:
        if not surface_flt._SCHEMA_READY:
            return GeometryResult("disabled", None)
        folder = Path(image_path).parent
        photo_type = camtek_ini.load_type_folder(folder).get(Path(image_path).stem.lower())
        if photo_type == height_flt.HEIGHT_PHOTO_TYPE:
            return _resolve_height(Path(image_path), folder)
        if not surface_flt.has_flt(folder):
            return GeometryResult("no_flt", None)
        records = surface_flt.load_folder(folder)
        xy = abs_coord.absolute_xy(Path(image_path))
        rec = _nearest(records, xy, GEOMETRY_MATCH_TOL) if (records and xy) else None
        if rec is None:
            return GeometryResult("no_data", None)
        return GeometryResult("ok", from_record(folder, rec, photo_type))
    except Exception:
        _LOG.warning("결함 형상 계산 실패 — no_data 로 처리: %s", image_path, exc_info=True)
        return GeometryResult("no_data", None)
