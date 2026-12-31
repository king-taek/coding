"""Color 결함 사진 → 같은 웨이퍼 폴더의 Scan(``.t.``) 사진에서 결함 중심 300㎛ Crop.

단일 사진 정보 화면과 결과 엑셀이 **같은 함수**로 계산한다(두 벌로 갈라지면 화면과
엑셀의 Crop 이 달라진다).

좌표 규칙 (실측 4웨이퍼 11쌍이 사용자 확인으로 일치 — 평균 클릭 오차 2.3px)::

    u = W/2 + (결함X − Scan중심X) / pixel_x        # 원본 JPEG, 왼쪽 위가 (0, 0)
    v = H/2 + (결함Y − Scan중심Y) / pixel_y

- 결함 X/Y: ``ColorImageGrabingInfo.ini`` 의 원시 X/Y(FaultX/FaultY), 없으면 점표기
  파일명의 앞 두 토큰.  die 좌표·KLA 좌표는 쓰지 않는다.
- Scan 중심: 같은 폴더 ``ScanResultImageList.txt`` (Version=1) 의 [파일명, X, Y].
- pixel: Scan 마다 그 **레시피의** 값(:func:`pixel_size.scan_pixel_size_xy_recipe`, 파일명
  ``….t.N.jpeg`` 의 N — 다중 레시피는 배율이 달라 픽셀 크기가 4배 다를 수 있다).  **못 읽으면 실패**다 — 다른 기능이
  쓰는 0.77 기본값을 여기에 흘리지 않는다(배율이 틀리면 엉뚱한 곳을 자른다).
- W/H 는 **실제 JPEG 크기**를 읽는다.  3168×1024 를 상수로 두지 않고, 크기가
  다르다고 2배 같은 보정을 추측하지도 않는다.  축 반전·교환·회전 없음.
- EXIF 회전을 적용하지 않은 raw JPEG 좌표다(검증이 그 규약이었다).  그래서 디코드도
  ``image_io``(EXIF 자동 회전)를 거치지 않는다.

'Scan 있음' 판정(:func:`resolve` 의 ``status == "ok"``)은 목록 파일이 있고, 그 목록의
Scan 중 결함 좌표를 원본 범위 안에 담은 것이 하나라도 있을 때다(사용자 결정).
"""

from __future__ import annotations

import logging
import math
import os
import threading
from collections import OrderedDict
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path
from typing import Optional

from ..utils import nas_wait
from . import abs_coord, camtek_ini, pixel_size
from .ini_text import cache_reads, decode_ini_bytes, note_read_failure, pool_map

__all__ = ["SCAN_LIST_NAME", "CROP_SIDE_UM", "Candidate", "ScanMatch", "ScanHit", "ScanDefects",
           "Spot", "is_scan_name", "defects_in", "folder_spots", "scan_marks", "load_image",
           "parse_manifest", "scan_uv", "crop_box", "rank_candidates", "resolve", "resolve_xy", "resolve_xy_many",
           "cut", "load_crop", "crops_from", "load_full", "ScanView", "view_of", "clear_caches"]

_LOG = logging.getLogger("aoi.scan")

SCAN_LIST_NAME = "ScanResultImageList.txt"
CROP_SIDE_UM = 300.0
# 원본 밖으로 나간 Crop 영역을 채우는 고정 중성 회색.
PAD_GRAY = 128
_SUPPORTED_VERSION = "1"

# 상태 — 화면·엑셀이 문구를 고른다.
OK = "ok"
NO_MANIFEST = "no_manifest"
UNSUPPORTED_VERSION = "unsupported_version"
NO_COORDINATES = "no_coordinates"
NO_PIXEL_SIZE = "no_pixel_size"
NO_CANDIDATE = "no_candidate"
UNREADABLE = "unreadable_scan"


# ---------------------------------------------------------------------------
# 순수 계산
# ---------------------------------------------------------------------------
def _safe_name(name: str) -> bool:
    """목록의 파일명이 같은 폴더 안의 파일 이름인가(경로 이동·절대경로 거부)."""
    if not name or name in (".", ".."):
        return False
    if any(c in name for c in ("/", "\\", ":", "\0")):
        return False
    return not name.startswith("..")


def parse_manifest(text: str) -> tuple[str, list[tuple[str, float, float]]]:
    """``ScanResultImageList.txt`` 본문 → (상태, [(파일명, 중심X, 중심Y)]).

    첫 의미 있는 줄이 ``Version=1`` 이어야 한다.  깨진 행·NaN·위험한 이름은 그 행만
    뺀다.  같은 이름이 같은 값으로 두 번 나오면 하나로, **다른 값이면 그 이름을 통째로
    뺀다**(어느 쪽이 맞는지 모르니 조용히 덮어쓰지 않는다)."""
    lines = [ln.strip() for ln in text.splitlines()]
    lines = [ln for ln in lines if ln]
    if not lines:
        return UNSUPPORTED_VERSION, []
    key, _, val = lines[0].partition("=")
    if key.strip().lower() != "version" or val.strip() != _SUPPORTED_VERSION:
        return UNSUPPORTED_VERSION, []
    seen: dict[str, tuple[str, float, float]] = {}
    conflict: set[str] = set()
    for ln in lines[1:]:
        parts = [p.strip() for p in ln.split(",")]
        if len(parts) != 3:
            continue
        name = parts[0].strip('"')
        try:
            x, y = float(parts[1]), float(parts[2])
        except ValueError:
            continue
        if not (math.isfinite(x) and math.isfinite(y)) or not _safe_name(name):
            continue
        k = name.casefold()
        if k in seen and seen[k][1:] != (x, y):
            conflict.add(k)
        seen.setdefault(k, (name, x, y))
    for k in conflict:
        _LOG.warning("Scan 목록: %s 의 좌표가 서로 달라 제외", seen[k][0])
    return OK, [v for k, v in seen.items() if k not in conflict]


def scan_uv(defect_xy, center_xy, size_wh, pixel_xy) -> tuple[float, float]:
    """결함 절대좌표 → Scan 원본 픽셀 (u, v).  반올림하지 않는다."""
    w, h = size_wh
    return (w / 2.0 + (defect_xy[0] - center_xy[0]) / pixel_xy[0],
            h / 2.0 + (defect_xy[1] - center_xy[1]) / pixel_xy[1])


def crop_box(uv, pixel_xy, side_um: float = CROP_SIDE_UM) -> tuple[int, int, int, int]:
    """(u, v) 중심 ``side_um`` 정사각 범위 → 정수 (left, top, w, h).

    폭·높이는 축별 픽셀 크기로 따로 구한다(X≠Y 면 픽셀 수가 달라도 물리 범위는 같다).
    중심 오차는 반올림으로 최대 약 1px.  가장자리에서 안쪽으로 밀지 않는다."""
    cw = max(1, round(side_um / pixel_xy[0]))
    ch = max(1, round(side_um / pixel_xy[1]))
    return (math.floor(uv[0] - cw / 2.0 + 0.5), math.floor(uv[1] - ch / 2.0 + 0.5),
            cw, ch)


def mark_box(box, frac: float = 0.5) -> tuple[int, int, int, int]:
    """Scan 전체 위에 그리는 Defect 표시 네모 — Crop 범위 ``box`` 와 **중심은 같고** 폭·높이만 ``frac`` 배.

    화면 표시 전용이다 — Crop 범위(:func:`crop_box`) · 잘라내는 크기 · 엑셀은 그대로 둔다.
    정수 (left, top, w, h), 폭·높이는 최소 1px."""
    left, top, w, h = box
    nw, nh = max(1, round(w * frac)), max(1, round(h * frac))
    cx, cy = left + w / 2.0, top + h / 2.0
    return (math.floor(cx - nw / 2.0 + 0.5), math.floor(cy - nh / 2.0 + 0.5), nw, nh)


def _coverage(box, size_wh) -> float:
    left, top, cw, ch = box
    ix = max(0, min(left + cw, size_wh[0]) - max(left, 0))
    iy = max(0, min(top + ch, size_wh[1]) - max(top, 0))
    return (ix * iy) / float(cw * ch)


@dataclass(frozen=True)
class Candidate:
    path: Path
    center_xy: tuple[float, float]
    size_wh: tuple[int, int]
    uv: tuple[float, float]
    box: tuple[int, int, int, int]
    coverage: float


def rank_candidates(defect_xy, entries, pixel_xy,
                    side_um: float = CROP_SIDE_UM) -> list[Candidate]:
    """결함을 원본 안에 담은 Scan 들을 Crop 에 알맞은 순서로.

    ``entries`` = [(경로, 중심XY, (W, H))] 또는 [(…, 픽셀XY)] — 넷째 값이 있으면 그 Scan 은
    ``pixel_xy`` 대신 그 값으로 계산한다(레시피별 픽셀 크기).  규칙: coverage(요청 Crop 중 원본과 겹치는
    비율) 내림차순 → 정규화 중심 거리 오름차순 → 파일명(casefold, 원래 이름) 순.
    manifest 중심이 가장 가까운 것을 고르지 않는다 — Scan 은 가로·세로 범위가 달라
    가까운 중심이 결함을 더 잘 담는다는 보장이 없다."""
    out: list[tuple[tuple, Candidate]] = []
    for path, center, (w, h), *own in entries:
        px = own[0] if own else pixel_xy
        if w <= 0 or h <= 0 or px is None:
            continue
        u, v = scan_uv(defect_xy, center, (w, h), px)
        if not (0.0 <= u < w and 0.0 <= v < h):
            continue
        box = crop_box((u, v), px, side_um)
        cov = _coverage(box, (w, h))
        dist = ((u - w / 2) / (w / 2)) ** 2 + ((v - h / 2) / (h / 2)) ** 2
        name = Path(path).name
        out.append(((-cov, dist, name.casefold(), name),
                    Candidate(Path(path), center, (w, h), (u, v), box, cov)))
    out.sort(key=lambda t: t[0])
    return [c for _k, c in out]


# ---------------------------------------------------------------------------
# 결과
# ---------------------------------------------------------------------------
@dataclass(frozen=True)
class ScanMatch:
    """한 Color 사진의 Scan 연결 결과.  ``status != "ok"`` 면 candidates 는 비어 있다."""
    status: str
    color_path: Path
    defect_xy: Optional[tuple[float, float]] = None
    pixel_xy: Optional[tuple[float, float]] = None
    candidates: tuple[Candidate, ...] = field(default_factory=tuple)

    @property
    def ok(self) -> bool:
        return self.status == OK

    @property
    def best(self) -> Optional[Candidate]:
        return self.candidates[0] if self.candidates else None


# ---------------------------------------------------------------------------
# 폴더 단위 읽기 (캐시 키에 mtime 을 넣어 파일이 바뀌면 다시 읽는다)
# ---------------------------------------------------------------------------
def _mtime(p: Path) -> int:
    try:
        return nas_wait.stat(p).st_mtime_ns
    except OSError:
        return -1


# Scan 머리(W, H)를 동시에 몇 개까지 읽을까 — NAS 는 한 번 열 때마다 왕복 지연이 있어
# 수백 장을 차례로 열면 수 초가 걸린다.  지연이 대부분이라 나눠 열면 그만큼 줄어든다.
_SIZE_WORKERS = 48
_index_lock = threading.Lock()


def _index(folder: str, list_mtime: int, dir_mtime: int):
    """(상태, [(실제 경로, 중심XY, (W, H), 레시피 픽셀XY)]) — 폴더당 한 번만 만든다.

    목록 + 폴더 열거 한 번(대소문자 매핑) + Scan 머리 읽기를 **폴더 단위로** 캐시한다.
    예전에는 사진을 열 때마다 목록의 Scan 전부를 하나씩 stat 해(NAS 왕복 × 수백) 캐시가
    있어도 매번 1초 가까이 걸렸다.  폴더나 목록 파일이 바뀌면(mtime) 다시 만든다.
    엑셀 저장은 여러 스레드가 같은 폴더를 동시에 처음 부르므로, 잠가서 한 번만 만든다."""
    with _index_lock:
        return _index_cached(folder, list_mtime, dir_mtime)


@cache_reads(64)
def _index_cached(folder: str, list_mtime: int, dir_mtime: int):
    if list_mtime < 0:
        return NO_MANIFEST, ()
    try:
        text = decode_ini_bytes(nas_wait.read_bytes(Path(folder) / SCAN_LIST_NAME))
    except OSError as e:
        note_read_failure(e)
        return NO_MANIFEST, ()
    status, rows = parse_manifest(text)
    if status != OK:
        return status, ()
    try:
        real = dict(nas_wait.listing(folder, lambda e: (e.name.casefold(), e.path)))
    except OSError as e:
        note_read_failure(e)
        return NO_MANIFEST, ()
    found = []
    for name, x, y in rows:
        p = real.get(name.casefold())
        if p is not None:
            found.append((Path(p), (x, y)))
    if not found:
        return OK, ()
    with ThreadPoolExecutor(max_workers=min(_SIZE_WORKERS, len(found))) as pool:
        sizes = pool_map(pool, nas_wait.inherit(lambda r: _image_size(str(r[0]))), found)
    # 레시피별 픽셀 크기도 여기서 붙인다 — 사진마다 행 전부를 다시 훑지 않게(폴더당 1회).
    return OK, _with_recipe_px(Path(folder), tuple(
        (p, c, wh) for (p, c), wh in zip(found, sizes) if wh is not None))


def covered_many(folder, xys) -> list:
    """좌표마다 그 자리를 담은 Scan 이 폴더에 있나 — ``True`` · ``False`` · ``None``(못 가림).  Defect Map 의 '흑백 사진만'.

    Scan 을 하나씩 열지 않는다(수천 장이면 NAS 에서 분 단위) — 레시피마다 **한 장의 크기**를 그 레시피 Scan 모두의
    크기로 본다(같은 카메라 · 같은 레시피라는 가정, 어긋난 실물은 아직 없음).  점을 눌러 여는 것은 여전히
    :func:`find_scan_near` 가 실제 크기로 정한다.  목록 파일은 없는데 Scan 사진은 있으면 못 가린다."""
    import numpy as np
    folder, xys = Path(folder), list(xys)
    key = _tiles_key(folder)
    with _tiles_lock:
        _status, tiles = _tiles_cached(*key)
    if not tiles:
        has = any(is_scan_name(n) for n in _real_names(str(folder), key[2]))
        return [None if has else False] * len(xys)
    known = np.array([xy is not None for xy in xys])
    at = np.array([xy or (0.0, 0.0) for xy in xys], float).reshape(-1, 2)
    hit, sure = np.zeros(len(xys), bool), True
    for n, (rows, centers) in tiles.items():
        px = pixel_size.scan_pixel_size_xy_recipe(folder, n)
        wh = next(filter(None, (_image_size_cached(r[0]) for r in rows[:NEAREST_SCANS])), None)
        if px is None or wh is None:
            sure = False
            continue
        half = np.array([wh[0] * px[0], wh[1] * px[1]]) / 2
        order = np.argsort(centers[:, 0])
        cs = centers[order]
        lo = np.searchsorted(cs[:, 0], at[:, 0] - half[0], "left")
        hi = np.searchsorted(cs[:, 0], at[:, 0] + half[0], "right")
        for i in np.flatnonzero(~hit & known):
            hit[i] = bool((np.abs(cs[lo[i]:hi[i], 1] - at[i, 1]) <= half[1]).any())
    return [True if h else False if sure and k else None for h, k in zip(hit.tolist(), known.tolist())]


def _image_size(path: str) -> Optional[tuple[int, int]]:
    """JPEG 머리만 읽어 (W, H).  전체 디코드하지 않는다."""
    from PIL import Image

    def head() -> tuple[int, int]:
        with Image.open(path) as im:
            return im.size

    try:
        return nas_wait.retry(head, path)
    except Exception as e:
        if nas_wait.is_lost(e, path):       # 깨진 사진은 기억해도 된다 — 서버가 끊긴 것만 다시 읽는다
            note_read_failure(e)
        _LOG.warning("Scan 이미지 머리를 읽지 못해 후보에서 뺍니다: %s", path, exc_info=True)
        return None


def _defect_xy(color: Path) -> Optional[tuple[float, float]]:
    # 폴더 단위 캐시(검증 시작 때 비운다) — 사진마다 INI 를 찾고 stat 하지 않는다.
    xy = camtek_ini.load_abs_folder(color.parent).get(color.stem.lower())
    return xy if xy is not None else abs_coord.dotted_xy(color.name)


def resolve(color_path, side_um: float = CROP_SIDE_UM, *, full: bool = False) -> ScanMatch:
    """Color 사진 → :class:`ScanMatch`.  파일 I/O 가 있으니 UI 스레드에서 부르지 않는다.

    예외를 밖으로 내지 않는다 — Scan 실패가 화면·엑셀의 기존 기능을 막으면 안 된다."""
    color = Path(color_path)
    # 결함을 담을 수 있는 Scan 만 연다(NAS 에서 폴더 전체는 3,680장에 98초) — full=True 는 전부 여는 기준값(테스트).
    return (_resolve if full else _resolve_near)(color.parent, color, lambda: _defect_xy(color), side_um)


def resolve_xy(folder, xy, side_um: float = CROP_SIDE_UM) -> ScanMatch:
    """Color 사진이 없는 결함 — 웨이퍼 폴더와 결함 좌표(µm, ``ColorImageGrabingInfo.ini`` X/Y 와 같은 틀)로
    :class:`ScanMatch`.  Overkill 튜닝이 Surface.flt Defect(ActualX/Y)에 쓴다.  ``color_path`` 자리에는 폴더."""
    folder = Path(folder)
    return _resolve_near(folder, folder, lambda: xy, side_um)


def resolve_xy_many(folder, xys, side_um: float = CROP_SIDE_UM) -> list:
    """:func:`resolve_xy` 를 한 폴더의 결함 여럿에 — 목록·폴더 mtime stat 과 픽셀 크기 조회를 **한 번만** 한다.
    결과는 ``xys`` 와 같은 순서·같은 값(하나씩 부른 것과 같다).  NAS 에서는 결함마다 stat 2번이 왕복이라
    120개만 해도 1초 넘게 걸렸다(측정).  여기서도 담을 수 있는 Scan 만 열고, 확실하지 않은 결함이 있을 때만
    폴더 전체를 연다."""
    folder, xys = Path(folder), list(xys)
    if not xys:
        return []
    key = _tiles_key(folder)
    with ThreadPoolExecutor(max_workers=min(_NEAR_WORKERS, len(xys))) as pool:
        got = pool_map(pool, nas_wait.inherit(lambda xy: _try_near(folder, folder, lambda: xy, side_um, key)), xys)
    if None in got:
        prep = _prepare(folder, folder)
        got = [m or _rank(prep, folder, folder, lambda xy=xy: xy, side_um) for m, xy in zip(got, xys)]
    return got


# Wafer map 이 Defect 하나의 Scan 을 찾을 때 머리를 열 후보 수의 상한 — 중심이 가까운 순.  폴더 전체(수천 장)를 열면
# NAS 에서 분 단위다(사용자 실측 2026-12-13: 3,680장에 98초, Y: 드라이브).
NEAREST_SCANS = 12

# 지금까지 본 가장 큰 Scan(px) — 세로는 AOI-16 의 1792 도 이 두 배 안이다.  **어디까지 열어 볼까**에만 쓴다: 담겼는지는
# 늘 그 Scan 의 실제 크기로 정한다.
_FRAME_PX = (3168, 1024)


@lru_cache(maxsize=16)
def _real_names(folder: str, dir_mtime: int) -> dict:
    """{소문자 파일명: 경로} — 폴더 열거 한 번(폴더 mtime 단위)."""
    return dict(nas_wait.listing(folder, lambda e: (e.name.casefold(), e.path)))


_NEAR_WORKERS = 8           # 한 폴더의 결함 여럿을 찾을 때 동시에 몇 개 — 결함마다 Scan 몇 장을 여는 왕복이 겹친다
_tiles_lock = threading.Lock()


def _tiles_key(folder: Path) -> tuple[str, int, int]:
    """:func:`_tiles_cached` 의 열쇠 — 목록 · 폴더의 mtime(NAS 왕복 2번)."""
    return str(folder), _mtime(folder / SCAN_LIST_NAME), _mtime(folder)


@cache_reads(32)
def _tiles_cached(folder: str, list_mtime: int, dir_mtime: int) -> tuple[str, dict]:
    """``(목록 상태, {레시피: ([(경로, 중심)], 중심들의 숫자판)})`` — 목록에 있고 폴더에도 있는 Scan(폴더 · mtime 단위)."""
    import numpy as np
    status, rows = _manifest_cached(folder, list_mtime)
    tiles: dict = {}
    if status == OK and rows:
        real = _real_names(folder, dir_mtime)
        for name, center in rows.items():
            if name in real:
                tiles.setdefault(tile_recipe(name), []).append((real[name], center))
    return status, {n: (rows, np.array([c for _p, c in rows], float)) for n, rows in tiles.items()}


def _near_candidates(folder: Path, xy, side_um: float, k: Optional[int] = None,
                     key: Optional[tuple] = None) -> tuple[str, list, bool]:
    """``(목록 상태, 후보들, 확실한가)`` — ``xy`` 를 담을 수 있는 Scan 의 머리만 열어 :func:`rank_candidates` 로 줄 세운다.

    담으려면 중심이 Scan 크기의 **절반** 안이어야 한다.  레시피마다 가장 가까운 한 장의 크기(적어도
    :data:`_FRAME_PX`)를 보고 그 **한 장 크기만큼** 떨어진 것까지 연다 — 두 배 큰 Scan 이 섞여도 놓치지 않는다.
    폴더 전체를 연 것과 후보가 같다(실물 목록 2개 2,791곳, 여는 장수 평균 3~5장).  ``k`` 를 주면 가까운 ``k`` 장까지만.
    끝내 못 읽는 Scan 은 폴더 전체를 열 때처럼 뺀다.  셋째 값이 거짓이면 그 때문에 '후보 없음' 을 믿을 수 없다.
    예외는 부르는 쪽이 받는다."""
    import numpy as np
    key = key or _tiles_key(folder)
    with _tiles_lock:                # 엑셀 저장은 여러 스레드가 같은 폴더를 동시에 처음 부른다 — 목록은 한 번만 읽는다
        status, tiles = _tiles_cached(*key)

    def far(tile) -> float:
        return math.hypot(tile[1][0] - xy[0], tile[1][1] - xy[1])

    near, sure = [], True
    for n, (rows, centers) in tiles.items():
        px = pixel_size.scan_pixel_size_xy_recipe(folder, n)
        if px is None:
            continue
        away = np.abs(centers - xy)
        close = np.argsort(np.hypot(*away.T), kind="stable")[:NEAREST_SCANS]
        w, h = next(filter(None, (_image_size_cached(rows[i][0]) for i in close)), (0, 0))
        sure = sure and w > 0                      # 크기를 모르면 어디까지 볼지도 모른다
        reach = max(w, _FRAME_PX[0]) * px[0], max(h, _FRAME_PX[1]) * px[1]
        near += [(*rows[i], px) for i in np.flatnonzero((away <= reach).all(axis=1))]
    near = sorted(near, key=far)[:k]
    if not near:
        return status, [], sure
    with ThreadPoolExecutor(max_workers=min(_SIZE_WORKERS, len(near))) as pool:   # NAS 는 한 장씩 열면 왕복이 쌓인다
        sizes = pool_map(pool, nas_wait.inherit(lambda t: _image_size_cached(t[0])), near)
    entries = [(Path(path), c, wh, px) for (path, c, px), wh in zip(near, sizes) if wh is not None]
    cands = rank_candidates(xy, entries, None, side_um)
    return status, cands, sure and (bool(cands) or len(entries) == len(near))


def find_scan_near(folder, xy, side_um: float = CROP_SIDE_UM, k: int = NEAREST_SCANS) -> Optional[Candidate]:
    """폴더의 Scan 중 ``xy``(절대 µm) 를 담은 것 — **담을 수 있는 것 중 중심이 가까운 ``k`` 장만** 머리를 열어 고른다.
    폴더 전체를 읽는 :func:`resolve_xy` 와 같은 포함 조건 · 같은 순서(coverage → 중심 거리)지만, 기다리는 시간이
    폴더 크기에 비례하지 않는다.  못 찾으면 None.  파일 I/O 가 있으니 UI 스레드에서 부르지 않는다.  예외를 밖으로 내지 않는다."""
    try:
        _st, cands, _sure = _near_candidates(Path(folder), xy, side_um, k)
        return cands[0] if cands else None
    except Exception:
        _LOG.exception("가까운 Scan 찾기 실패: %s", folder)
        return None


def _resolve_near(folder: Path, color: Path, get_xy, side_um: float) -> ScanMatch:
    """:func:`_resolve` 의 빠른 길 — 결함을 담을 수 있는 Scan 만 연다.  확실하지 않으면(못 읽은 Scan 이 있어
    '후보 없음' 을 못 믿음 · 픽셀 크기나 목록 없음) 폴더 전체로 되돌아간다(정확도 우선)."""
    return _try_near(folder, color, get_xy, side_um) or _resolve(folder, color, get_xy, side_um)


def _try_near(folder: Path, color: Path, get_xy, side_um: float, key: Optional[tuple] = None) -> Optional[ScanMatch]:
    """담을 수 있는 Scan 만 열어 찾은 :class:`ScanMatch` — 확실하지 않으면 ``None``."""
    try:
        xy = get_xy()
        if xy is None:
            return ScanMatch(NO_COORDINATES, color)
        status, cands, sure = _near_candidates(folder, xy, side_um, key=key)
        px = pixel_size.scan_pixel_size_xy(folder)
        if status == OK and sure and px is not None:           # Scan 없는 Defect 도 흔하다(실물 351장 중 210장)
            return ScanMatch(OK if cands else NO_CANDIDATE, color, xy, px, tuple(cands))
    except Exception:
        _LOG.exception("가까운 Scan 찾기 실패 — 폴더 전체로: %s", color)
    return None


def _resolve(folder: Path, color: Path, get_xy, side_um: float) -> ScanMatch:
    return _rank(_prepare(folder, color), folder, color, get_xy, side_um)


# ---------------------------------------------------------------------------
# 거꾸로 — Scan 사진 한 장 → 그 안에 찍힌 Defect 들 (사진 정보 화면, 사용자 요청 2026-11-24)
# ---------------------------------------------------------------------------
NOT_LISTED = "not_listed"          # 이 Scan 이 목록 파일에 없다


def _is_num(tok: str) -> bool:
    try:
        float(tok)
        return True
    except ValueError:
        return False


def is_scan_name(name: str) -> bool:
    """Camtek Scan 사진 이름(``X.Y.t.jpeg`` · ``X.Y.t.N.jpeg``, X · Y 는 수)인가."""
    toks = Path(name).stem.split(".")
    if len(toks) == 4 and not toks[3].isdigit():
        return False
    return (len(toks) in (3, 4) and toks[2].lower() == "t"
            and _is_num(toks[0]) and _is_num(toks[1]))


@dataclass(frozen=True)
class Spot:
    """웨이퍼 폴더의 Defect 하나 — :func:`folder_spots` 가 만든다.

    둘 중 하나다: 정보파일(``ColorImageGrabingInfo.ini``)에 있는 Defect 면 ``path`` = 그 Color 사진 경로
    (파일이 없어도 된다 — 정보 조회 키), Surface.flt 에만 있는 Defect 면 ``flt`` = 그 레코드 번호(0부터)."""
    xy: tuple[float, float]        # 절대 X/Y(µm) — INI X/Y 또는 Surface.flt ActualX/Y(같은 틀)
    recipe: int                    # 그 Defect 를 찍은 레시피(없으면 0)
    path: Optional[Path] = None
    flt: Optional[int] = None


@dataclass(frozen=True)
class ScanHit:
    """Scan 사진 안에 든 Defect 하나.  ``path`` 와 ``flt`` 는 :class:`Spot` 과 같다(둘 중 하나만 있다)."""
    path: Optional[Path]           # 그 Defect 의 Color 사진 경로 — Surface.flt 에만 있으면 None
    xy: tuple[float, float]        # 절대 X/Y(µm)
    recipe: int                    # 그 Defect 를 찍은 레시피(``RecipeNumber``, 없으면 0)
    uv: tuple[float, float]        # Scan 원본 픽셀
    box: tuple[int, int, int, int]  # 300 µm Crop 범위
    flt: Optional[int] = None      # Surface.flt 레코드 번호 — Color 사진 항목이 없는 Defect


@dataclass(frozen=True)
class ScanDefects:
    """:func:`defects_in` 결과.  ``status == OK`` 인데 ``hits`` 가 비면 '이 사진 안에 Defect 없음'."""
    status: str
    scan_path: Path
    size_wh: Optional[tuple[int, int]] = None
    pixel_xy: Optional[tuple[float, float]] = None
    hits: tuple[ScanHit, ...] = field(default_factory=tuple)

    @property
    def ok(self) -> bool:
        return self.status == OK


def _hit_order(scan_recipe: Optional[int]):
    """같은 레시피 Defect 먼저, 그다음 위→아래 · 왼쪽→오른쪽(사진을 읽는 순서)."""
    same = scan_recipe if scan_recipe is not None else 1
    return lambda h: (h.recipe not in (same, 0), h.uv[1], h.uv[0],
                      h.path.name.casefold() if h.path is not None else "", -1 if h.flt is None else h.flt)


# ---------------------------------------------------------------------------
# 폴더의 Defect 전부 — 정보파일 + Surface.flt (사용자 요청 2026-12-08 'Scan 을 켜면 그 안 Defect 가 다 체크')
# ---------------------------------------------------------------------------
# 같은 Defect 판정 — 사진 ↔ Surface.flt 를 잇는 :data:`geometry.GEOMETRY_MATCH_TOL` 과 같은 값을 쓴다(import 로).
_spots_lock = threading.Lock()
_SPOTS: "OrderedDict[tuple, tuple]" = OrderedDict()
_SPOTS_MAX = 32


def folder_spots(folder) -> tuple[Spot, ...]:
    """웨이퍼 폴더의 Defect 전부 — 절대 X 순.  Scan 안 Defect 찾기(:func:`defects_in`)와 Scan 만 있는 폴더의
    Defect Map 이 이 하나를 쓴다.

    - 정보파일(``ColorImageGrabingInfo.ini``)의 Defect — 예전 :func:`defects_in` 과 같다(정렬 사진 · Scan 이름 제외).
    - ``Surface.flt`` 의 Defect 중 정보파일 Surface Defect 와 5 µm 안에 겹치지 않는 것 — Color 사진을 찍지 않은
      Defect 다.  예전엔 이것을 못 봐서 Color 사진이 없거나 일부만 찍힌 웨이퍼의 Scan 에서 Defect 가 0~1개로 나왔다.
      Height 사진(정보파일 ``Type=2``)은 다른 검사라 Surface Defect 를 지우지 않는다.  Height.flt 는 넣지 않는다.
    값은 전부 그 폴더 파일이다.  폴더 · 정보파일 · Surface.flt 가 바뀌면(mtime) 이 목록은 다시 만들지만, 밑의 파일
    읽기(``camtek_ini`` · ``surface_flt``)는 폴더 단위 캐시라 :func:`coords.clear_caches` 까지 그대로다.  파일이 있는데
    빈 결과면 이 목록은 기억하지 않는다.  같은 자리에 레시피가 다른 Surface.flt 레코드가 겹치면 둘 다 남는다 —
    장비 기록에 따로 있는 Defect 다.  EDC Good(첫 분류 Good) 레코드도 거르지 않는다.  예외를 낼 수 있다 — 부르는 쪽(:func:`defects_in`)이 '못 읽음' 으로 바꾼다."""
    return _spot_index(folder)[0]


def _spot_index(folder) -> tuple[tuple[Spot, ...], list]:
    """``(Defect 들(X 순), 그 X 목록)`` — X 목록은 Scan 마다 범위를 좁히는 데 쓴다(폴더당 한 번 만든다)."""
    from . import surface_flt
    folder = Path(folder)
    ini = camtek_ini._find_ini(folder)
    flt = surface_flt._find_flt(folder)
    key = (str(folder), _mtime(folder), _mtime(ini) if ini else -1, _mtime(flt) if flt else -1)
    with _spots_lock:
        hit = _SPOTS.get(key)
        if hit is not None:
            _SPOTS.move_to_end(key)
            return hit
    spots, sure = _build_spots(folder, ini is not None, flt is not None)
    out = (spots, [sp.xy[0] for sp in spots])
    if sure:
        with _spots_lock:
            _SPOTS[key] = out
            while len(_SPOTS) > _SPOTS_MAX:
                _SPOTS.popitem(last=False)
    return out


def _clear_spots() -> None:
    with _spots_lock:
        _SPOTS.clear()


folder_spots.cache_clear = _clear_spots        # :func:`coords.clear_caches` 가 함께 비운다


def _build_spots(folder: Path, has_ini: bool, has_flt: bool) -> tuple[tuple[Spot, ...], bool]:
    """``(Defect 들, 믿고 기억해도 되나)`` — 파일이 있는데 빈 결과면 NAS 순단일 수 있어 기억하지 않는다."""
    from bisect import bisect_left, bisect_right
    from . import height_flt, surface_flt
    from .geometry import GEOMETRY_MATCH_TOL
    from .wafer_geometry import is_alignment_photo
    abs_xy = camtek_ini.load_abs_folder(folder)
    names = camtek_ini.load_name_folder(folder)
    recipes = camtek_ini.load_recipe_folder(folder)
    types = camtek_ini.load_type_folder(folder)
    try:
        real = {Path(name).stem.lower(): path
                for name, path, here in nas_wait.listing(folder, lambda e: (e.name, e.path, e.is_file()))
                if here and Path(name).suffix.lower() in (".jpeg", ".jpg")}
    except OSError:
        real = {}
    spots: list[Spot] = []
    surface: list[tuple[float, float]] = []
    for stem, xy in abs_xy.items():
        name = names.get(stem, stem)
        if is_alignment_photo(name) or is_scan_name(name):
            continue
        # 사진이 폴더에 있으면 그 실제 경로, 없으면 INI 섹션 이름 그대로(어느 쪽이든 stem 이 INI 키와 같다).
        path = Path(real[stem]) if stem in real else folder / name
        if path.stem.lower() != stem:
            path = folder / (name + ".jpeg")      # 섹션 이름에 확장자가 없을 때 — stem 이 잘리지 않게
        spots.append(Spot(xy, int(recipes.get(stem, 0) or 0), path=path))
        if types.get(stem) != height_flt.HEIGHT_PHOTO_TYPE:
            surface.append(xy)
    recs = surface_flt.load_folder(folder)
    surface.sort()
    sx = [p[0] for p in surface]
    tol = GEOMETRY_MATCH_TOL
    for i, r in enumerate(recs):
        x, y = r.actual_x, r.actual_y
        if not (math.isfinite(x) and math.isfinite(y)):
            continue
        lo, hi = bisect_left(sx, x - tol), bisect_right(sx, x + tol)
        if any(math.hypot(px - x, py - y) <= tol for px, py in surface[lo:hi]):
            continue                    # 정보파일에 있는 같은 Defect — 그쪽(Color 사진 경로)을 쓴다
        spots.append(Spot((float(x), float(y)), 0 if r.recipe is None else int(r.recipe), flt=i))
    spots.sort(key=lambda s: s.xy[0])
    sure = (bool(abs_xy) or not has_ini) and (bool(recs) or not has_flt)
    return tuple(spots), sure


@cache_reads(32)
def _manifest_cached(folder: str, list_mtime: int):
    """``(상태, {소문자 파일명: (X, Y)})`` — 목록 파일 한 번 읽기(폴더 · mtime 단위)."""
    try:
        status, rows = parse_manifest(decode_ini_bytes(nas_wait.read_bytes(Path(folder) / SCAN_LIST_NAME)))
    except OSError as e:
        note_read_failure(e)
        return NO_MANIFEST, {}
    return status, {n.casefold(): (x, y) for n, x, y in rows}


@cache_reads(4096)
def _image_size_cached(path: str) -> Optional[tuple[int, int]]:
    return _image_size(path) or _image_size(path)          # 잠깐 못 읽었으면(NAS 순단) 한 번 더


def defects_in(scan_path, side_um: float = CROP_SIDE_UM) -> ScanDefects:
    """Scan 사진 한 장 → 그 안에 든 Defect 들.  :func:`rank_candidates` 의 역방향이다 —
    같은 :func:`scan_uv` · 같은 포함 조건(``0 ≤ u < W``, ``0 ≤ v < H``) · 같은 :func:`crop_box`.
    그래서 Color 사진(또는 Surface.flt 좌표)에서 이 Scan 을 찾았다면, 이 Scan 에서도 그 Defect 가 같은 자리에 나온다.

    값은 전부 그 폴더 파일에서 읽는다: 중심 = ``ScanResultImageList.txt``(Scan 파일명의 두 수치는
    절대좌표가 아니라 쓰지 않는다), 크기 = 실제 JPEG, 픽셀 = 그 Scan 레시피의 값(못 읽으면 실패),
    Defect = :func:`folder_spots`(정보파일 + Surface.flt).  레시피는 거르지 않는다(정방향도 거르지 않는다) —
    같은 레시피를 먼저 늘어놓는다.  예외를 밖으로 내지 않는다."""
    scan = Path(scan_path)
    folder = scan.parent
    try:
        lst = folder / SCAN_LIST_NAME
        if not nas_wait.exists(lst):
            return ScanDefects(NO_MANIFEST, scan)
        # 이 Scan 한 장만 연다 — 폴더 색인(:func:`_index`)은 Scan 전부의 머리를 열어, NAS 에서 3,680장이면 98초다
        # (사용자 실측 2026-12-13, 맵 점 더블클릭이 그만큼 걸렸다).  목록 · 한 장의 크기 · 레시피 픽셀만 읽고 캐시한다.
        status, listed = _manifest_cached(str(folder), _mtime(lst))
        if status != OK:
            return ScanDefects(status, scan)
        recipe_n = tile_recipe(scan.name)
        center = listed.get(scan.name.casefold())
        if center is None:
            return ScanDefects(NOT_LISTED, scan)
        wh = _image_size_cached(str(scan))
        px = pixel_size.scan_pixel_size_xy_recipe(folder, recipe_n)
        if wh is None or wh[0] <= 0 or wh[1] <= 0:
            return ScanDefects(UNREADABLE, scan)
        if px is None:
            return ScanDefects(NO_PIXEL_SIZE, scan, wh)
        spots, xs = _spot_index(folder)
        if not spots:
            return ScanDefects(NO_COORDINATES, scan, wh, px)
        hits = []
        w, h = wh
        # 절대 X 로 먼저 좁힌다(Surface.flt 는 웨이퍼당 수만 개일 수 있다) — 포함 조건은 아래 u · v 가 정한다.
        from bisect import bisect_left, bisect_right
        reach = (w / 2.0 + 1.0) * abs(px[0])
        for s in spots[bisect_left(xs, center[0] - reach): bisect_right(xs, center[0] + reach)]:
            u, v = scan_uv(s.xy, center, wh, px)
            if not (0.0 <= u < w and 0.0 <= v < h):
                continue
            hits.append(ScanHit(s.path, s.xy, s.recipe, (u, v), crop_box((u, v), px, side_um), flt=s.flt))
        hits.sort(key=_hit_order(recipe_n))
        return ScanDefects(OK, scan, wh, px, tuple(hits))
    except Exception:
        _LOG.exception("Scan 사진 안 Defect 찾기 실패: %s", scan)
        return ScanDefects(UNREADABLE, scan)


def tile_recipe(name: str) -> Optional[int]:
    """Scan 파일명 ``X.Y.t.N.jpeg`` 의 레시피 번호 N.  ``X.Y.t.jpeg``(단일 레시피)면 None."""
    toks = Path(name).stem.split(".")
    if len(toks) >= 2 and toks[-2].lower() == "t" and toks[-1].isdigit():
        return int(toks[-1])
    return None


def _with_recipe_px(folder: Path, rows) -> tuple:
    """행마다 그 Scan 레시피의 픽셀 크기를 붙인다 — 못 읽은 레시피의 행은 None(후보에서 빠진다)."""
    cache: dict = {}
    out = []
    for path, center, wh in rows:
        n = tile_recipe(Path(path).name)
        if n not in cache:
            cache[n] = pixel_size.scan_pixel_size_xy_recipe(folder, n)
        out.append((path, center, wh, cache[n]))
    return tuple(out)


def _prepare(folder: Path, color: Path):
    """폴더 단위 준비물 — ``(상태, 행들(+레시피별 픽셀 크기), 폴더 픽셀 크기)``.  못 읽으면 상태에 이유가 있다."""
    try:
        status, rows = _index(str(folder), _mtime(folder / SCAN_LIST_NAME),
                              _mtime(folder))
        if status != OK:
            return status, rows, None, None
        base = pixel_size.scan_pixel_size_xy(folder)
        return status, rows, (base or next((r[3] for r in rows if r[3]), None)), None
    except Exception as e:
        _LOG.exception("Scan 연결 실패: %s", color)
        return UNREADABLE, (), None, e


def _rank(prep, folder: Path, color: Path, get_xy, side_um: float) -> ScanMatch:
    status, rows, px, err = prep
    try:
        if err is not None:
            return ScanMatch(UNREADABLE, color)
        if status != OK:
            return ScanMatch(status, color)
        xy = get_xy()
        if xy is None:
            return ScanMatch(NO_COORDINATES, color)
        if px is None:
            return ScanMatch(NO_PIXEL_SIZE, color, xy)
        cands = rank_candidates(xy, rows, px, side_um)
        if not cands:
            return ScanMatch(NO_CANDIDATE, color, xy, px)
        return ScanMatch(OK, color, xy, px, tuple(cands))
    except Exception:
        # 예상 못 한 예외는 '후보 없음' 이 아니라 '읽다가 실패' 다 — 화면·엑셀이 구분해 알린다.
        _LOG.exception("Scan 연결 실패: %s", color)
        return ScanMatch(UNREADABLE, color)


# ---------------------------------------------------------------------------
# Crop
# ---------------------------------------------------------------------------
# 최근 디코드한 원본만 조금 들고 있는다(같은 Scan 에 결함이 여럿 있는 경우가 흔하다).
_DECODED_MAX_ITEMS = 4
_DECODED_MAX_BYTES = 64 * 1024 * 1024
_decoded: "OrderedDict[tuple, object]" = OrderedDict()
_decoded_lock = threading.Lock()


def _decode(path: Path):
    from PIL import Image
    key = (str(path), _mtime(path))
    with _decoded_lock:
        im = _decoded.get(key)
        if im is not None:
            _decoded.move_to_end(key)
            return im

    def read():
        with Image.open(path) as src:
            return src.copy()    # EXIF 회전을 적용하지 않는다(raw 규약)

    im = nas_wait.retry(read, path)
    im.load()
    with _decoded_lock:
        _decoded[key] = im
        while (len(_decoded) > _DECODED_MAX_ITEMS
               or sum(len(v.mode) * v.width * v.height for v in _decoded.values())
               > _DECODED_MAX_BYTES) and len(_decoded) > 1:
            _decoded.popitem(last=False)
    return im


def cut(image, box):
    """원본에서 ``box`` 를 잘라낸다.  원본 밖은 :data:`PAD_GRAY` 로 채운다."""
    from PIL import Image
    left, top, cw, ch = box
    fill = PAD_GRAY if image.mode in ("L", "P") else (PAD_GRAY,) * len(image.mode)
    mode = "L" if image.mode == "P" else image.mode
    canvas = Image.new(mode, (cw, ch), fill)
    src = (max(left, 0), max(top, 0),
           min(left + cw, image.width), min(top + ch, image.height))
    if src[2] > src[0] and src[3] > src[1]:
        part = image.crop(src)
        if part.mode != mode:
            part = part.convert(mode)
        canvas.paste(part, (src[0] - left, src[1] - top))
    return canvas


def load_crop(match: ScanMatch):
    """``match`` 의 후보를 순서대로 디코드해 첫 성공의 (Crop, Candidate).  전부 실패면 None."""
    for cand in match.candidates:
        try:
            return cut(_decode(cand.path), cand.box), cand
        except Exception:
            _LOG.warning("Scan 원본을 읽지 못함: %s", cand.path)
    return None


_SENTINEL = 1          # 맨 아래 줄이 통째로 이 값이면 '거기까지 안 풀렸다' 로 보고 전체 디코드로 돌아간다


def _decode_top(path, bottom: int):
    """JPEG 위쪽 ``bottom`` 줄만 푼 이미지(나머지 줄은 쓰지 않는다) — 못 하면 None(호출부가 전체 디코드).

    JPEG 는 위에서부터 한 줄씩 풀리므로 Crop 아래쪽은 풀 필요도, 읽을 필요도 없다(측정: 위 200줄 3 ms ·
    전체 15 ms, NAS 에서는 읽는 바이트도 같은 비율로 준다).  **푼 줄은 전체 디코드와 같은 값이다**(테스트로 확인).
    일부러 일찍 멈추면 디코더가 '깨짐' 코드를 돌려줘 진짜 깨진 파일과 구분이 안 되므로, 버퍼를 한 값으로 채워 두고
    맨 아래 줄이 그대로면(= 거기까지 못 풀었다) None 을 돌려 전체 디코드가 판정하게 한다."""
    from PIL import Image
    with Image.open(path) as im:
        if (im.format != "JPEG" or im.mode not in ("L", "RGB") or len(im.tile) != 1
                or im.tile[0].codec_name != "jpeg" or bottom >= im.height):
            return None
        im.load_prepare()
        im.im = Image.core.fill(im.mode, im.size, _SENTINEL if im.mode == "L" else (_SENTINEL,) * 3)
        codec, _ext, offset, args = im.tile[0]
        dec = Image._getdecoder(im.mode, codec, args, im.decoderconfig)
        dec.setimage(im.im, (0, 0, im.width, bottom))
        im.fp.seek(offset)
        rest = b""
        while True:
            fresh = im.fp.read(65536)
            if not fresh and not rest:
                return None                     # 파일이 줄 수를 못 채우고 끝남 — 전체 디코드가 오류로 알린다
            rest += fresh
            n, _err = dec.decode(rest)
            if n < 0:
                break
            if n == 0 and not fresh:
                return None                     # 더 줄 데이터가 없는데 디코더도 못 나아감
            rest = rest[n:]                      # 디코더가 덜 쓴 뒷부분은 다음 덩어리 앞에 붙인다(ImageFile.load 와 같다)
        im.tile = []                             # crop() 이 다시 풀려 하지 않게
        ext = im.crop((0, bottom - 1, im.width, bottom)).getextrema()
        if all(b == (_SENTINEL, _SENTINEL) for b in (ext if im.mode == "RGB" else (ext,))):
            return None
        return im.copy()


def crops_from(path, boxes) -> Optional[list]:
    """한 Scan 원본을 **한 번만** 디코드해 ``boxes`` 를 전부 자른다(공유 디코드 캐시를 거치지 않는다 —
    스레드 여럿이 서로 다른 원본을 동시에 열어도 캐시를 밀어내지 않는다).  못 읽으면 None.

    Crop 이 닿는 맨 아래 줄까지만 푼다(:func:`_decode_top`) — 그것이 안 되면 전체 디코드."""
    from PIL import Image
    try:
        im = None
        if boxes:
            need = max(min(b[1] + b[3], 1 << 30) for b in boxes)
            if need >= 1:
                try:
                    im = _decode_top(path, need)
                except Exception:
                    im = None                    # 부분 디코드 실패 — 아래 전체 디코드가 같은 파일을 판정한다
        if im is None:
            def whole():
                with Image.open(path) as src:
                    return src.copy()  # EXIF 회전을 적용하지 않는다(raw 규약 — _decode 와 같다)

            im = nas_wait.retry(whole, path)
            im.load()
        return [cut(im, b) for b in boxes]
    except Exception:
        _LOG.warning("Scan 원본을 읽지 못함: %s", path)
        return None


def load_image(path):
    """Scan 원본(raw, EXIF 회전 없음).  못 읽으면 None."""
    try:
        return _decode(Path(path))
    except Exception:
        _LOG.warning("Scan 원본을 읽지 못함: %s", path)
        return None


def load_full(cand: Candidate):
    """전체 Scan 원본(raw).  못 읽으면 None."""
    try:
        return _decode(cand.path)
    except Exception:
        return None


@dataclass(frozen=True)
class ScanView:
    """Scan 크게 보기 한 벌 — 전체 Scan 원본(raw) + 고른 Defect 의 Crop 범위 + 같은 Scan 의 다른 Defect 범위들.
    범위는 원본 픽셀 (left, top, w, h) 이고, 화면은 :func:`mark_box` 로 줄여 그린다.
    ``box`` 가 None 이면 고른 Defect 가 없다(Scan 사진 자체를 열었을 때 — :func:`scan_marks`)."""
    path: Path
    image: object
    box: Optional[tuple[int, int, int, int]]
    others: tuple[tuple[int, int, int, int], ...] = ()


def view_of(match: ScanMatch, prefer=None) -> Optional[ScanView]:
    """``match`` 의 Scan 을 통째로 읽는다 — 후보 중 ``prefer`` 경로(그 Crop 을 자른 Scan)가 있으면 그것, 아니면 첫 후보.

    사진 정보 · Overkill · Zone · 모든 화면의 크게 보기가 이 하나를 쓴다(B2 · R1, 2026-12-05 — 예전엔
    화면마다 따로 읽어 어떤 곳은 Crop 만, 어떤 곳은 전체 + 상자를 보였다).  다른 Defect 는
    :func:`defects_in`(정보파일 + Surface.flt)이고 실패하면 고른 것 하나만 그린다.  Scan 이 없거나 못 읽으면 None.
    파일 I/O 라 UI 스레드에서 부르지 않는다.  예외를 밖으로 내지 않는다."""
    if not match.ok:
        return None
    cand = next((c for c in match.candidates if prefer and str(c.path) == str(prefer)), match.best)
    im = load_full(cand)
    if im is None:
        return None
    d = defects_in(cand.path)
    others = tuple(tuple(h.box) for h in d.hits) if d.ok else ()
    return ScanView(cand.path, im, tuple(cand.box), others)


def scan_marks(scan_path, pick: Optional[int] = None) -> Optional[ScanView]:
    """Scan 사진 **자체**를 크게 볼 때 — 전체 원본 + 그 안 Defect 전부(:func:`defects_in`).

    ``pick`` = 고른 Defect 의 순번(``defects_in`` 순서) — 있으면 그것이 ``box``(빨강), 없으면 ``box`` 는 None 이고
    전부 ``others``(노랑)다.  Defect 를 못 찾으면 상자 없이 원본만.  못 읽으면 None.
    Scan 파일명의 두 수치는 결함 좌표가 아니다 — 위치는 목록 파일 중심으로만 낸다(:func:`defects_in`).
    파일 I/O 라 UI 스레드에서 부르지 않는다.  예외를 밖으로 내지 않는다."""
    try:
        path = Path(scan_path)
        im = load_image(path)
        if im is None:
            return None
        d = defects_in(path)
        boxes = tuple(tuple(h.box) for h in d.hits) if d.ok else ()
        box = boxes[pick] if pick is not None and 0 <= pick < len(boxes) else None
        return ScanView(path, im, box, boxes)
    except Exception:
        _LOG.exception("Scan 사진 크게 보기 읽기 실패: %s", scan_path)
        return None


def clear_caches() -> None:
    _index_cached.cache_clear()
    _tiles_cached.cache_clear()
    _manifest_cached.cache_clear()
    _image_size_cached.cache_clear()
    _real_names.cache_clear()
    _clear_spots()
    with _decoded_lock:
        _decoded.clear()
