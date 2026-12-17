"""Defect 타임머신 — 사진 한 장의 결함 자리를 같은 웨이퍼의 다른 공정(Step)에서 찾는다(개발자 모드, 초안).

Conder 배치(``고객\\디바이스\\N. LOT (S/M)\\공정\\[구분]\\웨이퍼\\사진``)에서 Step 폴더는
``1. RDL4`` · ``2. PIDS3`` · ``1. RDL4_재리뷰`` 처럼 ``N. 이름`` 이다.  사진 → 웨이퍼 폴더 → Step 폴더 →
(구분) → LOT 폴더로 올라가 LOT 의 나머지 Step 폴더를 훑는다.  ``폴더 추가`` 로 아무 폴더(Scanresult 등)도
같은 엔진으로 훑는다.

계산은 앱의 기존 부품을 그대로 쓴다 — 좌표 :func:`~..coords.resolve_batch`, KLA↔Camtek 보정
:mod:`~..coords.calibration`(믿을 만할 때만 적용, 저장 · 하드코딩 없음), 후보 게이트
:func:`~..coords.models.gate_cells`((col,row) ±1), 확정 반경 ``coord_matcher._confident_dist``.
보정은 이 화면의 계산 사본에만 적용한다(화면 좌표 · 캐시로 새지 않는다).

⚠ 좌표 매칭(`coord_matcher._select_coord_candidates`)은 20 µm 안 후보가 있으면 1장만 남긴다 — 20 µm 안에
둘 이상이면 가까운 것만 보였다.  여기서는 3×tol 안 후보를 **전부** 거리순으로 내고, 맨 앞을 '거의 일치'
로 표시하는 건 ≤ 확정 반경이고 둘째가 그 밖일 때뿐이다.

Qt 없이 테스트된다(``dev/tests/test_time_machine.py``).  사용자 글은 여기 두지 않고 경고는 코드(``W_*``)로 낸다.
"""

from __future__ import annotations

import logging
import math
import os
import re
import time
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Callable, Dict, List, Optional, Sequence, Tuple

from .. import config as _config
from ..coords import calibration as _calib
from ..coords import kla_info as _kla_info
from ..coords import notch as _notch
from ..coords import resolve_batch as _resolve_batch
from ..coords.models import DefectCoord, gate_cells

_LOG = logging.getLogger("aoi.time_machine")

# 경고 코드 — 화면이 ko 문구로 바꾼다.
W_NO_WAFER = "no_wafer"            # 이 Step 에 같은 웨이퍼 폴더가 없다
W_AMBIGUOUS = "ambiguous"          # 웨이퍼 폴더가 둘 이상 맞는다
W_NO_OFFSET = "no_offset"          # KLA↔Camtek 어긋남을 믿을 만하게 못 구해 보정 0
W_NOTCH = "notch"                  # KLA 노치가 아래가 아니다(돌리지 않는다)
W_TARGET_NO_COORD = "target_no_coord"   # 대상 사진의 좌표를 못 읽었다
W_FRAME = "frame"                  # 좌표 읽기 중 예외

STEP_PAT = re.compile(r"^\s*(\d+)\s*\.\s*(\S.*?)\s*$")
_LOT_SM_PAT = re.compile(r"^\s*\d+\s*\.\s*\S.*\(\s*[SsMm]\s*\)\s*$")
MIN_PARTIAL_ID = 8                 # 잘린 WaferID 를 짝지을 때 짧은 쪽의 최소 글자 수
_MAX_DEPTH = 3                     # Step 아래에서 사진 든 폴더를 찾는 깊이(구분 층 포함)


# ---------------------------------------------------------------------------
# 폴더 구조
# ---------------------------------------------------------------------------
def step_number(name: str) -> Optional[int]:
    """``'2. PIDS3'`` → 2, 아니면 None."""
    m = STEP_PAT.match(name)
    return int(m.group(1)) if m else None


def is_step_name(name: str) -> bool:
    return STEP_PAT.match(name) is not None


def _subdirs(d: Path) -> List[Path]:
    try:
        return sorted((Path(e.path) for e in os.scandir(d) if e.is_dir()), key=lambda p: p.name.lower())
    except OSError:
        return []


def has_photos(d: Path) -> bool:
    """폴더에 사진이 직접 들어 있나(이름만 본다)."""
    try:
        with os.scandir(d) as it:
            return any(e.is_file() and _config.CONFIG.is_image(e.name) for e in it)
    except OSError:
        return False


def list_photos(d: Path) -> List[Path]:
    try:
        names = sorted(e.name for e in os.scandir(d) if e.is_file() and _config.CONFIG.is_image(e.name))
    except OSError:
        return []
    return [Path(d) / n for n in names]


def wafers_under(folder: Path, max_depth: int = _MAX_DEPTH) -> List[Path]:
    """``folder`` 자신이나 그 아래(깊이 ``max_depth``)에서 사진이 **직접** 든 폴더들 = 웨이퍼 폴더."""
    folder = Path(folder)
    if has_photos(folder):
        return [folder]
    out: List[Path] = []
    if max_depth <= 0:
        return out
    for sub in _subdirs(folder):
        out += wafers_under(sub, max_depth - 1)
    return out


def steps_under(lot: Path) -> List[Path]:
    """LOT 폴더 아래 Step 폴더들 — 바로 아래 ``N. 이름``, 또는 구분 층(``N.`` 아님) 한 겹 아래의 것."""
    out: List[Path] = []
    for sub in _subdirs(Path(lot)):
        if is_step_name(sub.name):
            out.append(sub)
        else:
            out += [s for s in _subdirs(sub) if is_step_name(s.name)]
    return sorted(out, key=_step_sort_key)


def _step_sort_key(p: Path):
    n = step_number(p.name)
    return (n if n is not None else 10 ** 6, p.name.lower())


def folder_kind(folder: Path) -> str:
    """``wafer`` (사진이 직접 있음) · ``lot`` (아래에 Step 폴더가 있음) · ``step`` (아래에 웨이퍼 폴더) · ``""``."""
    folder = Path(folder)
    if has_photos(folder):
        return "wafer"
    if steps_under(folder):
        return "lot"
    if wafers_under(folder):
        return "step"
    return ""


@dataclass(frozen=True)
class Context:
    """대상 사진의 자리 — 웨이퍼 · Step · LOT 폴더(찾지 못한 것은 None)."""
    wafer_dir: Path
    step_dir: Optional[Path]
    lot_dir: Optional[Path]


def find_context(path: Path) -> Context:
    """사진 · 웨이퍼 폴더 · Step 폴더에서 위로 올라가 Step 과 LOT 폴더를 찾는다.

    가장 가까운 ``N. 이름`` 조상이 Step 이고, 그 위에서 LOT 는 ``N. 이름 (S/M)`` 꼴 조상이 우선,
    없으면 그 위 ``N. 이름`` 조상, 그것도 없으면 Step 의 부모다 — 구분 층은 Step 의 위든 아래든 건너뛴다.
    Step 폴더 자신이 주어지면 그 자신이 Step 이다."""
    p = Path(path)
    wafer = p.parent if (p.is_file() or (p.suffix and not p.is_dir())) else p
    chain = [wafer, *wafer.parents]
    step: Optional[Path] = None
    for q in chain:
        if is_step_name(q.name):
            step = q
            break
    if step is None:
        return Context(wafer, None, None)
    above = [q for q in step.parents if q.name]
    lot = next((q for q in above if _LOT_SM_PAT.match(q.name)), None)
    if lot is None:
        lot = next((q for q in above if is_step_name(q.name)), None)
    if lot is None and above:
        lot = step.parent
        # 구분 층(Step 의 위) 하나는 건너뛴다 — 부모가 Step 을 품은 폴더가 아니면 한 겹 더 올라간다.
        if not any(is_step_name(s.name) for s in _subdirs(lot)) and lot.parent != lot:
            lot = lot.parent
    return Context(wafer, step, lot)


# ---------------------------------------------------------------------------
# WaferID 짝짓기
# ---------------------------------------------------------------------------
def _norm(s: str) -> str:
    return s.strip().upper()


def ids_match(a: str, b: str) -> bool:
    """같은 웨이퍼 ID 인가 — 같거나(대소문자 · 공백 무시), 짧은 쪽이 8자 이상이고 긴 쪽에 들어 있다."""
    a, b = _norm(a), _norm(b)
    if not a or not b:
        return False
    if a == b:
        return True
    short, long_ = (a, b) if len(a) <= len(b) else (b, a)
    return len(short) >= MIN_PARTIAL_ID and short in long_


def wafer_ids(wafer_dir: Path) -> List[str]:
    """웨이퍼 폴더의 ID 후보 — 폴더 이름 + KLA 정보파일 헤더 WaferID."""
    ids = [wafer_dir.name]
    try:
        h = _kla_info.read_wafer_id(wafer_dir)
    except Exception:
        h = None
    if h:
        ids.append(h)
    return [i for i in ids if i.strip()]


def pair_wafer_dirs(ids: Sequence[str], candidates: Sequence[Path]) -> List[Path]:
    """``ids`` 와 짝이 되는 웨이퍼 폴더들(여럿이면 모호 — 부르는 쪽이 표시)."""
    out = []
    for d in candidates:
        mine = wafer_ids(d)
        if any(ids_match(a, b) for a in ids for b in mine):
            out.append(d)
    return out


# ---------------------------------------------------------------------------
# 후보 고르기
# ---------------------------------------------------------------------------
@dataclass(frozen=True)
class Candidate:
    path: Path
    dist: float                 # µm (보정 뒤)
    col: int
    row: int
    x: float
    y: float
    source: str = ""


def select_candidates(target: DefectCoord,
                      cells: Dict[Tuple[int, int], List[Tuple[Path, DefectCoord]]],
                      tol: float) -> Tuple[List[Candidate], bool]:
    """``target`` 의 (col,row) ±1 칸에서 3×tol 안 후보를 **전부** 거리순으로 + '거의 일치' 여부.

    '거의 일치' = 가장 가까운 후보가 확정 반경(``coord_matcher._confident_dist``) 안이고 둘째는 그 밖일 때."""
    from ..workers.coord_matcher import _confident_dist
    tol3 = tol * 3.0 if tol > 0 else 0.0
    found: List[Candidate] = []
    seen = set()
    for cell in gate_cells(target.col, target.row):
        for p, c in cells.get(cell, ()):
            if p in seen:
                continue
            d = math.hypot(target.x - c.x, target.y - c.y)
            if d <= tol3:
                seen.add(p)
                found.append(Candidate(p, d, c.col, c.row, c.x, c.y, c.source))
    found.sort(key=lambda c: (c.dist, c.path.name))
    cd = _confident_dist(tol)
    exact = bool(found) and found[0].dist <= cd and (len(found) == 1 or found[1].dist > cd)
    return found, exact


def _tool_kind(c: Optional[DefectCoord]) -> str:
    if c is None:
        return ""
    return "KLA" if c.source == "kla" else "Camtek"


# ---------------------------------------------------------------------------
# 결과
# ---------------------------------------------------------------------------
@dataclass
class StepResult:
    step_dir: Path
    name: str
    number: Optional[int]
    is_target: bool = False
    tool: str = ""                                   # KLA | Camtek | ""
    wafer_dirs: List[Path] = field(default_factory=list)
    offset: Tuple[float, float] = (0.0, 0.0)
    offset_applied: bool = False                     # 보정을 실제로 더했나
    offset_confident: bool = True                    # KLA↔Camtek 가 아니면 보정이 필요 없어 True
    candidates: List[Candidate] = field(default_factory=list)
    near_exact: bool = False
    n_photos: int = 0
    n_no_coord: int = 0
    warnings: List[str] = field(default_factory=list)


@dataclass
class SearchResult:
    target: Path
    target_coord: Optional[DefectCoord]
    wafer_ids: List[str]
    steps: List[StepResult]


Progress = Callable[[int, int, str], None]


def expand_scope(folders: Sequence[Path]) -> List[Path]:
    """고른 폴더들 → 훑을 Step 폴더들.  LOT 이면 그 Step 들로 펴고, 그 밖(Step · 웨이퍼 · 아무 폴더)은 그대로 하나로."""
    out: List[Path] = []
    for f in folders:
        f = Path(f)
        steps = steps_under(f) if folder_kind(f) == "lot" else [f]
        for s in steps:
            if s not in out:
                out.append(s)
    return out


def default_scope(target: Path) -> List[Path]:
    """대상의 LOT 에 있는 나머지 Step 폴더들(대상 자신의 Step 은 빼고)."""
    ctx = find_context(target)
    if ctx.lot_dir is None:
        return []
    return [s for s in steps_under(ctx.lot_dir) if s != ctx.step_dir]


def _read_notch(wafer_dir: Path) -> str:
    try:
        return _notch.detect(wafer_dir)
    except Exception:
        return _notch.DEFAULT


def search(target: Path, scope: Sequence[Path], *, tol: Optional[float] = None,
           progress: Optional[Progress] = None,
           stop: Optional[Callable[[], bool]] = None) -> SearchResult:
    """대상 사진 ``target`` 의 자리를 ``scope`` 의 각 Step 폴더에서 찾는다.

    Step 마다: 같은 웨이퍼 폴더 찾기 → 좌표 읽기(한 번의 ``resolve_batch`` — 좌표 틀 통일) → (KLA↔Camtek 이면)
    두 Step 의 짝 웨이퍼 전체로 보정 추정, 믿을 만할 때만 적용 → 후보.  ``progress(done, total, 메시지)``."""
    target = Path(target)
    tol = float(tol) if tol and tol > 0 else _config.DEFAULT_COORD_TOLERANCE
    ctx = find_context(target)
    own_step = ctx.step_dir
    ids = wafer_ids(ctx.wafer_dir)
    # 대상 Step 의 웨이퍼들(보정 추정용 짝 찾기에 쓴다) — Step 을 못 찾으면 대상 웨이퍼 하나뿐.
    own_wafers = wafers_under(own_step) if own_step is not None else [ctx.wafer_dir]
    if ctx.wafer_dir not in own_wafers:
        own_wafers.append(ctx.wafer_dir)

    scope = [Path(s) for s in scope if Path(s) != own_step]
    total = len(scope) + 1
    say = progress or (lambda d, t, m: None)
    say(0, total, "")

    steps: List[StepResult] = []
    tc_own, tool_own = _resolve_one(target, ctx.wafer_dir)
    steps.append(StepResult(
        step_dir=own_step or ctx.wafer_dir, name=(own_step or ctx.wafer_dir).name,
        number=step_number((own_step or ctx.wafer_dir).name), is_target=True,
        tool=tool_own, wafer_dirs=[ctx.wafer_dir],
        candidates=[Candidate(target, 0.0, tc_own.col, tc_own.row, tc_own.x, tc_own.y, tc_own.source)]
        if tc_own is not None else [],
        near_exact=tc_own is not None, n_photos=len(list_photos(ctx.wafer_dir)),
        warnings=[] if tc_own is not None else [W_TARGET_NO_COORD]))

    for i, sdir in enumerate(scope, start=1):
        if stop is not None and stop():
            break
        say(i - 1, total, sdir.name)
        try:
            steps.append(_search_step(target, ids, own_wafers, sdir, tol, stop))
        except Exception as exc:                       # 한 Step 이 깨져도 나머지는 계속
            _LOG.warning("타임머신 Step 읽기 실패: %s", sdir, exc_info=True)
            steps.append(StepResult(sdir, sdir.name, step_number(sdir.name), warnings=[W_FRAME]))
        say(i, total, sdir.name)
    steps.sort(key=lambda s: _step_sort_key(s.step_dir))
    return SearchResult(target, tc_own, ids, steps)


def _resolve_one(photo: Path, wafer_dir: Path) -> Tuple[Optional[DefectCoord], str]:
    got = _resolve_batch([photo])
    c = got.get(photo)
    return c, _tool_kind(c)


def _search_step(target: Path, ids: Sequence[str], own_wafers: Sequence[Path], sdir: Path,
                 tol: float, stop: Optional[Callable[[], bool]]) -> StepResult:
    res = StepResult(step_dir=sdir, name=sdir.name, number=step_number(sdir.name))
    wafers = wafers_under(sdir)
    matched = pair_wafer_dirs(ids, wafers)
    res.wafer_dirs = matched
    if not matched:
        res.warnings.append(W_NO_WAFER)
        return res
    if len(matched) > 1:
        res.warnings.append(W_AMBIGUOUS)

    photos = {d: list_photos(d) for d in matched}
    res.n_photos = sum(len(v) for v in photos.values())

    # 대상 Step ↔ 이 Step 에서 WaferID 로 짝이 되는 웨이퍼 전부(보정 추정용).
    pairs: List[Tuple[Path, Path]] = []
    for ow in own_wafers:
        for m in pair_wafer_dirs(wafer_ids(ow), wafers):
            pairs.append((ow, m))
    batch: List[Path] = [target]
    for d in matched:
        batch += photos[d]
    for ow, m in pairs:
        batch += list_photos(ow) + (photos[m] if m in photos else list_photos(m))
    batch = list(dict.fromkeys(batch))
    coords = _resolve_batch(batch)

    tcoord = coords.get(target)
    if tcoord is None:
        res.warnings.append(W_TARGET_NO_COORD)
        return res
    res.tool = ""
    step_coords: Dict[Path, Optional[DefectCoord]] = {p: coords.get(p) for d in matched for p in photos[d]}
    res.n_no_coord = sum(1 for c in step_coords.values() if c is None)
    kinds = {_tool_kind(c) for c in step_coords.values() if c is not None}
    res.tool = next(iter(kinds)) if len(kinds) == 1 else ("/".join(sorted(kinds)) if kinds else "")

    # KLA 노치가 아래가 아니면 알린다(돌리지 않는다 — Conder 는 노치 아래).
    for d in matched:
        if res.tool == "KLA" and not _notch.is_none(_read_notch(d)):
            res.warnings.append(W_NOTCH)
            break

    # 보정 — KLA 와 Camtek 이 섞일 때만 뜻이 있다(보정값 = Camtek − KLA, KLA 좌표에만 더한다).
    t_kla = tcoord.source == "kla"
    s_has_kla = any(c is not None and c.source == "kla" for c in step_coords.values())
    s_has_cam = any(c is not None and c.source != "kla" for c in step_coords.values())
    mixed = (t_kla and s_has_cam) or ((not t_kla) and s_has_kla)
    offset = _calib.ZERO
    if mixed:
        groups = []
        for ow, m in pairs:
            src = [coords.get(p) for p in list_photos(ow)]
            oth = [coords.get(p) for p in (photos[m] if m in photos else list_photos(m))]
            groups.append(([c for c in src if c is not None], [c for c in oth if c is not None]))
        auto = _calib.auto_offset(groups, src_is_kla=t_kla,
                                  deadline=time.monotonic() + _calib.AUTO_TIME_LIMIT_S)
        res.offset_confident = _calib.is_confident(auto)
        if res.offset_confident:
            offset = auto.offset
            res.offset = offset
            res.offset_applied = True
        else:
            res.warnings.append(W_NO_OFFSET)
    if t_kla:
        tcoord = _calib.apply_offset({target: tcoord}, offset)[target]
        use = step_coords
    else:
        use = _calib.apply_offset(step_coords, offset)

    cells: Dict[Tuple[int, int], List[Tuple[Path, DefectCoord]]] = {}
    for p, c in use.items():
        if c is not None:
            cells.setdefault((c.col, c.row), []).append((p, c))
    res.candidates, res.near_exact = select_candidates(tcoord, cells, tol)
    return res


def build_scope(target: Path, extras: Sequence[Path] = ()) -> List[Path]:
    """기본 범위(대상 LOT 의 다른 Step) + 사용자가 더한 폴더들 — 중복 없이."""
    out = default_scope(target)
    for s in expand_scope(extras):
        if s not in out:
            out.append(s)
    return out


def wafer_choices(folder: Path) -> List[Tuple[str, Path]]:
    """폴더(웨이퍼 · Step · LOT 무엇이든) 아래의 웨이퍼 폴더 ``(표시 이름, 폴더)`` — 대상 고르기용."""
    folder = Path(folder)
    out = []
    for w in wafers_under(folder):
        try:
            rel = w.relative_to(folder)
            label = str(rel).replace(os.sep, " / ") if rel.parts else w.name
        except ValueError:
            label = w.name
        out.append((label, w))
    return out
