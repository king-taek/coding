"""Defect 타임머신 — 기준 Step 웨이퍼의 결함 자리를 같은 웨이퍼의 다른 공정(Step)에서 찾는다.

Conder 배치는 ``고객\\디바이스\\N. LOT (TSC/CTY/UUT/S/M)\\Step\\[구분]\\웨이퍼\\사진`` 이다.  Step 폴더는
``1. RDL4`` · ``1. RDL4_재리뷰`` 처럼 ``N. 이름`` 이고, Step 아래 구분 폴더도 번호가 붙을 수 있다
(``3. FVI\\1. OR`` · ``3. FVI\\2. (재리뷰)``).  그래서 Step 과 구분을 **LOT 에서 아래로** 가른다 — LOT 의 바로 아래
(또는 번호 없는 구분 층 한 겹 아래)의 ``N. 이름`` 이 Step 이고, Step 과 웨이퍼 사이의 폴더는 전부 구분이다.
찾는 단위(:class:`Unit`)는 (Step, 구분) 하나다.  LOT 는 이름 끝 ``(TSC)`` · ``(LYS)`` 같은 꼬리표로 먼저 찾고, 없으면 예전처럼
구조로 짐작한다.  고객 · 디바이스처럼 LOT 보다 위 폴더는 그 아래 LOT 들을 돌려준다(화면이 LOT 폴더를 다시 골라 달라고 한다).

Scanresult(``AOI-xx\\Scanresult\\<Job>\\<Setup>\\<LOT>\\<웨이퍼>``)는 Job · Setup 하나가 한 단위이고, 그 밖의
폴더(KLA 원본 등)는 고른 폴더 하나가 한 단위다.  Camtek Scan(``X.Y.t.jpeg``) · 정렬(``.wlup``) 사진은 결함 사진이
아니라 뺀다.

계산은 앱의 기존 부품을 그대로 쓴다 — 좌표 :func:`~..coords.resolve_batch`(단위마다 한 번 — 좌표 틀 통일),
KLA↔Camtek 보정 :mod:`~..coords.calibration`(믿을 만할 때만 적용, 저장 · 하드코딩 없음), 후보 게이트
:func:`~..coords.models.gate_cells`((col,row) ±1), 확정 반경 ``coord_matcher._confident_dist``.
보정은 이 화면의 계산 사본에만 적용한다(화면 좌표 · 캐시로 새지 않는다).

좌표 읽기와 보정 추정은 기준 웨이퍼가 정해지면 한 번(:func:`prepare`), 결함마다는 표에서 찾기만(:func:`locate`)
한다 — 보정은 결함이 아니라 두 Step 의 짝 웨이퍼 전체로 정해지므로 결함마다 다시 구할 까닭이 없다.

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
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Dict, List, Mapping, Optional, Sequence, Tuple

from .. import config as _config
from ..coords import calibration as _calib
from ..coords import kla_info as _kla_info
from ..coords import notch as _notch
from ..coords import resolve_batch as _resolve_batch
from ..coords import scan_start as _scan_start
from ..coords.ini_text import cache_reads, note_read_failure, read_failures
from ..coords.models import DefectCoord, gate_cells
from ..coords.scan_image import is_scan_name
from ..coords.wafer_geometry import is_alignment_photo
from .lot_info import wafer_name
from .slot import is_overview_name, wafer_title

_LOG = logging.getLogger("aoi.time_machine")

# 경고 코드 — 화면이 ko 문구로 바꾼다.
W_NO_WAFER = "no_wafer"            # 이 Step 에 같은 웨이퍼 폴더가 없다
W_AMBIGUOUS = "ambiguous"          # 웨이퍼 폴더가 둘 이상 맞는다
W_NO_OFFSET = "no_offset"          # KLA↔Camtek 어긋남을 믿을 만하게 못 구해 보정 0
W_NOTCH = "notch"                  # KLA 노치가 아래가 아니다(돌리지 않는다)
W_TARGET_NO_COORD = "target_no_coord"   # 대상 사진의 좌표를 못 읽었다
W_FRAME = "frame"                  # 좌표 읽기 중 예외
W_KLA_INFO_EMPTY = "kla_info_empty"     # 대상 KLA 폴더의 정보파일이 비었다(좌표를 읽을 수 없다)
W_EMPTY_INFO_HERE = "empty_info_here"   # 이 Step 에 정보파일이 빈 KLA 폴더가 있어 짝을 못 지었을 수 있다
W_PARTIAL_ID = "partial_id"        # 이름이 잘린 웨이퍼 폴더와 짝지었다(참고)

STEP_PAT = re.compile(r"^\s*(\d+)(?:-\d+)?\s*\.\s*(\S.*?)\s*$")     # ``1-1. 이름`` 처럼 딸림 번호도 Step
_SUB_PAT = re.compile(r"^\s*\d+-(\d+)")
# Conder LOT 폴더 이름 끝의 꼬리표 — ``414. TB500.INT846 (TSC)``.  작업자 표시라 (LYS) · (BSX) 처럼 정해진 목록이 없다.
_LOT_TAG_PAT = re.compile(r"\(\s*[A-Za-z0-9]{1,4}\s*\)\s*$")
_REREVIEW_PAT = re.compile(r"재리뷰|재재|re-?review", re.IGNORECASE)
MIN_PARTIAL_ID = 8                 # 잘린 WaferID 를 짝지을 때 짧은 쪽의 최소 글자 수
_MAX_DEPTH = 3                     # Step 아래에서 사진 든 폴더를 찾는 깊이(구분 층 포함)
_LOT_SEARCH_DEPTH = 3              # LOT 보다 위 폴더에서 LOT 를 찾는 깊이(Conder 맨 위 → 고객 → 디바이스 → LOT)
_SCAN_DEPTH = 5                    # Scanresult 맨 위에서 웨이퍼까지(Job \ Setup \ LOT \ 웨이퍼)
_EMPTY_INFO_BYTES = 16             # 이보다 작은 .001 은 빈 정보파일로 본다(실측 0~1 바이트)

KIND_CONDER = "conder"
KIND_SCAN = "scanresult"
KIND_OTHER = "other"


# ---------------------------------------------------------------------------
# 이름 · 사진
# ---------------------------------------------------------------------------
def step_number(name: str) -> Optional[int]:
    """``'2. PIDS3'`` → 2, 아니면 None."""
    m = STEP_PAT.match(name)
    return int(m.group(1)) if m else None


def is_step_name(name: str) -> bool:
    return STEP_PAT.match(name) is not None


def is_lot_name(name: str) -> bool:
    """Conder LOT 폴더 이름인가 — ``N. 이름 (꼬리표 1~4 글자)``."""
    return is_step_name(name) and _LOT_TAG_PAT.search(name) is not None


def is_rereview(name: str) -> bool:
    return _REREVIEW_PAT.search(name) is not None


def _subdirs(d: Path) -> List[Path]:
    try:
        return sorted((Path(e.path) for e in os.scandir(d) if e.is_dir()), key=lambda p: p.name.lower())
    except OSError as e:
        _note_lost(d, e)
        return []


def _note_lost(d: Path, exc: OSError) -> None:
    """목록에서 막 본 폴더를 못 연 것 — 드라이브가 떨어지면 '그런 폴더 없음' 으로 오므로 종류를 가리지 않고 읽기 실패로 센다."""
    _LOG.warning("타임머신 폴더 읽기 실패: %s (%s)", d, exc)
    note_read_failure(OSError(str(exc)))


def is_defect_photo(name: str) -> bool:
    """결함 사진인가 — 사진 확장자이고 Camtek Scan(``X.Y.t.jpeg``) · 정렬(``.wlup``) · 웨이퍼 전경 사진이 아니다."""
    return (_config.CONFIG.is_image(name) and not is_scan_name(name) and not is_overview_name(name)
            and not is_alignment_photo(Path(name).stem) and not is_alignment_photo(name))


def _image_names(d: Path) -> List[str]:
    try:
        return sorted(e.name for e in os.scandir(d) if e.is_file() and _config.CONFIG.is_image(e.name))
    except OSError as e:
        _note_lost(d, e)
        return []


def list_photos(d: Path) -> List[Path]:
    """웨이퍼 폴더의 **결함** 사진(이름순) — Scan · 정렬 · 전경 사진은 뺀다."""
    return [Path(d) / n for n in _image_names(d) if is_defect_photo(n)]


def skipped_photos(d: Path) -> int:
    """웨이퍼 폴더에서 결함 사진이 아니라 뺀 사진(Scan · 정렬 · 전경) 수."""
    return sum(1 for n in _image_names(d) if not is_defect_photo(n))


def wafers_under(folder: Path, max_depth: int = _MAX_DEPTH) -> List[Path]:
    """``folder`` 자신이나 그 아래(깊이 ``max_depth``)에서 사진이 **직접** 든 폴더들 = 웨이퍼 폴더.

    Conder 에서는 Step · 구분 폴더에 캡처 한두 장이 끼어 있곤 하다 — ``N. 이름`` 폴더는 아래 웨이퍼들의 결함
    사진이 더 많으면 자기 사진을 끼어든 것으로 보고 아래를 낸다.  번호 없는 폴더(웨이퍼)는 하위 폴더에 사진이
    더 많아도 그대로 웨이퍼다(Scanresult 는 장비가 만든 그대로라 해당 없음)."""
    return [w for w, _n in _walk_wafers(Path(folder), max_depth)]


def _wafers_and_unread(folder: Path, max_depth: int = _MAX_DEPTH) -> Tuple[List[Path], bool]:
    """:func:`wafers_under` 와 '못 읽은 폴더가 있었나' — 있었으면 빠진 웨이퍼를 '없다' 고 하지 않는다."""
    before = read_failures()
    ws = wafers_under(folder, max_depth)
    return ws, read_failures() != before


def _walk_wafers(folder: Path, depth: int) -> List[Tuple[Path, int]]:
    """:func:`wafers_under` 의 ``(웨이퍼 폴더, 직접 든 결함 사진 수)`` — 폴더마다 ``scandir`` 한 번(NAS 왕복)."""
    photos, own, subs = False, 0, []
    try:
        with os.scandir(folder) as it:
            for e in it:
                if e.is_dir():
                    subs.append(Path(e.path))
                elif e.is_file() and _config.CONFIG.is_image(e.name):
                    photos = True
                    own += is_defect_photo(e.name)
    except OSError as e:
        _note_lost(folder, e)
        return []
    here = [(folder, own)]
    if photos and (not subs or depth <= 0 or not is_step_name(folder.name)
                   or scanresult_root(folder) is not None):
        return here
    below: List[Tuple[Path, int]] = []
    if depth > 0:
        for sub in sorted(subs, key=lambda p: p.name.lower()):
            below += _walk_wafers(sub, depth - 1)
    return below if not photos or sum(n for _w, n in below) > own else here


def steps_under(lot: Path) -> List[Path]:
    """LOT 폴더 아래 Step 폴더들 — 바로 아래 ``N. 이름``, 또는 구분 층(``N.`` 아님) 한 겹 아래의 것."""
    out: List[Path] = []
    for sub in _subdirs(Path(lot)):
        if is_step_name(sub.name):
            out.append(sub)
        else:
            out += [s for s in _subdirs(sub) if is_step_name(s.name)]
    return sorted(out, key=_step_sort_key)


def _sub_number(name: str) -> int:
    m = _SUB_PAT.match(name)
    return int(m.group(1)) if m else 0


def _step_sort_key(p: Path):
    n = step_number(p.name)
    return (n if n is not None else 10 ** 6, _sub_number(p.name), is_rereview(p.name), p.name.lower())


def scanresult_root(path: Path) -> Optional[Path]:
    """경로 안의 ``Scanresult`` 폴더(대소문자 무시) — 없으면 None."""
    p = Path(path)
    for q in (p, *p.parents):
        if q.name.lower() == "scanresult":
            return q
    return None


def lot_of(path: Path) -> Optional[Path]:
    """경로(자신 포함)의 조상 중 Conder LOT 이름 폴더(가까운 것부터).

    Step 도 ``2. RDL3 (PE)`` 처럼 꼬리표가 붙을 수 있다 — 후보가 둘 이상일 때만 폴더를 읽어, 아래 Step 이
    있는 첫 폴더를 고른다(없으면 가장 가까운 것).  하나뿐이면 어느 쪽이든 같아 읽지 않는다(NAS 왕복)."""
    p = Path(path)
    named = [q for q in (p, *p.parents) if is_lot_name(q.name)]
    if len(named) < 2:
        return named[0] if named else None
    return next((q for q in named if steps_under(q)), named[0])


def lots_below(folder: Path, depth: int = _LOT_SEARCH_DEPTH) -> List[Path]:
    """``folder`` 아래(깊이 ``depth``)의 Conder LOT 이름 폴더 — LOT 안으로는 더 내려가지 않는다."""
    out: List[Path] = []
    if depth <= 0:
        return out
    for sub in _subdirs(Path(folder)):
        if is_lot_name(sub.name):
            out.append(sub)
        else:
            out += lots_below(sub, depth - 1)
    return out


def _looks_like_lot(folder: Path) -> bool:
    """이름 꼬리표가 없는 LOT 짐작 — 아래 Step 폴더가 있고, 그 Step 들 아래에 바로 또 Step 이 없다."""
    steps = steps_under(folder)
    if not steps:
        return False
    for s in steps:
        if any(is_step_name(x.name) and steps_under(x) for x in _subdirs(s)):
            return False          # Step 처럼 보인 것이 사실 LOT — 이 폴더는 디바이스다
    return any(wafers_under(s) for s in steps)


# ---------------------------------------------------------------------------
# 찾는 단위
# ---------------------------------------------------------------------------
@dataclass(frozen=True)
class Unit:
    """찾는 단위 하나 — Conder (Step, 구분) · Scanresult (Job, Setup) · 그 밖의 폴더."""
    step_dir: Path
    gubun: Tuple[str, ...] = ()
    kind: str = KIND_CONDER
    label: str = ""
    number: Optional[int] = None
    wafer_dirs: Tuple[Path, ...] = ()
    lot_dir: Optional[Path] = None
    unread: bool = False             # 살피다 못 읽은 폴더가 있다 — ``wafer_dirs`` 에 없다고 '폴더 없음' 이 아니다

    @property
    def key(self) -> Tuple[str, Tuple[str, ...]]:
        return (str(self.step_dir), self.gubun)


def is_rereview_unit(u: Unit) -> bool:
    """재리뷰 단위인가 — Step 폴더 이름이나 구분 이름에 재리뷰 · 재재 · re-review 가 들어 있다."""
    return is_rereview(u.step_dir.name) or any(is_rereview(g) for g in u.gubun)


def _unit_sort_key(u: Unit):
    return (u.number if u.number is not None else 10 ** 6, _sub_number(u.step_dir.name),
            is_rereview(u.step_dir.name), u.step_dir.name.lower(), tuple(g.lower() for g in u.gubun))


def units_of_step(step: Path, lot: Optional[Path] = None, prefix: str = "") -> List[Unit]:
    """Step 폴더 → (Step, 구분) 단위들.  구분이 하나뿐이면 이름에 붙이지 않는다(구분이 여럿일 때만)."""
    step = Path(step)
    groups: Dict[Tuple[str, ...], List[Path]] = {}
    wafers, unread = _wafers_and_unread(step)
    for w in wafers:
        try:
            rel = w.relative_to(step).parts[:-1] if w != step else ()
        except ValueError:
            rel = ()
        groups.setdefault(tuple(rel), []).append(w)
    if not groups:
        groups[()] = []
    many = len(groups) > 1
    out = []
    for g, ws in groups.items():
        label = step.name + ("".join(f" · {x}" for x in g) if many else "")
        out.append(Unit(step, g, KIND_CONDER, prefix + label, step_number(step.name), tuple(ws), lot, unread))
    return sorted(out, key=_unit_sort_key)


def units_of_lot(lot: Path, prefix: str = "") -> List[Unit]:
    out: List[Unit] = []
    before = read_failures()
    steps = steps_under(lot)
    lost = read_failures() != before
    for s in steps:
        out += units_of_step(s, lot, prefix)
    if lost:                         # 목록을 못 읽어 빠진 Step 이 있을 수 있다 — 어느 것인지는 몰라 LOT 이름으로 남긴다
        out.append(Unit(Path(lot), (), KIND_CONDER, prefix + Path(lot).name, None, (), Path(lot), True))
    return out


def units_of_scanresult(folder: Path) -> List[Unit]:
    """Scanresult 안의 폴더 → (Job, Setup) 단위들 — 이름은 ``Scanresult · AOI-15 · Job``."""
    folder = Path(folder)
    root = scanresult_root(folder)
    if root is None:
        return []
    tool = root.parent.name
    groups: Dict[Path, List[Path]] = {}
    wafers, unread = _wafers_and_unread(folder, _SCAN_DEPTH)
    for w in wafers:
        try:
            rel = w.relative_to(root).parts
        except ValueError:
            rel = ()
        key = root.joinpath(*rel[:2]) if len(rel) >= 3 else w.parent
        groups.setdefault(key, []).append(w)
    setups_per_job: Dict[str, set] = {}
    for key in groups:
        try:
            rel = key.relative_to(root).parts
        except ValueError:
            rel = (key.name,)
        setups_per_job.setdefault(rel[0], set()).add(rel[1] if len(rel) > 1 else "")
    out = []
    for key, ws in groups.items():
        try:
            rel = key.relative_to(root).parts
        except ValueError:
            rel = (key.name,)
        job = rel[0] if rel else key.name
        bits = ["Scanresult", tool, job] if tool else ["Scanresult", job]
        if len(rel) > 1 and len(setups_per_job.get(job, ())) > 1:
            bits.append(rel[1])
        out.append(Unit(key, (), KIND_SCAN, " · ".join(bits), None, tuple(ws), unread=unread))
    return sorted(out, key=lambda u: u.label.lower())


def unit_of_folder(folder: Path) -> Unit:
    """그 밖의 폴더(KLA 원본 등) 하나 = 한 단위.  웨이퍼 폴더 자신이면 이름은 부모 폴더 이름도 붙인다."""
    folder = Path(folder)
    found, unread = _wafers_and_unread(folder)
    ws = tuple(found)
    label = folder.name
    if ws == (folder,) and folder.parent.name:
        label = f"{folder.parent.name} · {folder.name}"
    return Unit(folder, (), KIND_OTHER, label, None, ws, unread=unread)


def units_of_other(folder: Path) -> List[Unit]:
    """LOT · Scanresult 가 아닌 폴더 → 웨이퍼를 담은 폴더(KLA 는 ``Job@setup``)마다 한 단위.

    KLA 날짜 폴더(``H:\날짜``)를 넣으면 예전에는 'H' 한 칸에 모든 Job 의 웨이퍼가 섞였다."""
    folder = Path(folder)
    groups: Dict[Path, List[Path]] = {}
    wafers, unread = _wafers_and_unread(folder)
    for w in wafers:
        groups.setdefault(w.parent if w != folder else folder, []).append(w)
    if not groups or list(groups) == [folder]:
        return [unit_of_folder(folder)]
    return [Unit(g, (), KIND_OTHER, g.name, None, tuple(ws), unread=unread)
            for g, ws in sorted(groups.items(), key=lambda kv: str(kv[0]).lower())]


@dataclass
class Opened:
    """폴더나 사진을 열어 본 결과.

    ``kind``: ``lot`` (Conder LOT) · ``above`` (LOT 보다 위 — ``lots`` 중 하나를 다시 고르라고 알린다) · ``scanresult`` ·
    ``other`` · ``none`` (사진 든 폴더가 없다)."""
    kind: str
    path: Path
    lot: Optional[Path] = None
    lots: List[Path] = field(default_factory=list)
    units: List[Unit] = field(default_factory=list)
    base: Optional[Unit] = None
    wafer: Optional[Path] = None
    photo: Optional[Path] = None
    corrected: bool = False          # 고른 것이 LOT 가 아니라 LOT 로 맞췄다


def _start_of(path: Path) -> Tuple[Path, Optional[Path]]:
    p = Path(path)
    if p.is_file():
        return p.parent, (p if _config.CONFIG.is_image(p.name) else None)
    return p, None


def _pick_base(units: Sequence[Unit], start: Path) -> Tuple[Optional[Unit], Optional[Path]]:
    """``start``(웨이퍼 · 구분 · Step 폴더)가 든 단위와 그 웨이퍼 — 못 찾으면 사진 든 첫 단위."""
    for u in units:
        for w in u.wafer_dirs:
            if start == w or start in w.parents:
                return u, w
    first = next((u for u in units if u.wafer_dirs), None)
    return first, (first.wafer_dirs[0] if first else None)


def open_path(path: Path) -> Opened:
    """사진 · 웨이퍼 · 구분 · Step · LOT · 디바이스 · 고객 · Scanresult · 아무 폴더를 연다.

    어디를 넣어도 LOT 로 맞춘다 — LOT 보다 아래면 그 LOT 를 열고 기준을 넣은 자리에 맞추고(``corrected``),
    LOT 보다 위면 그 아래 LOT 가 하나일 때만 열고, 여럿이면 ``above`` 로 돌려 고르게 한다.
    Scanresult 안이면 넣은 자리의 Job · Setup 을 연다."""
    start, photo = _start_of(path)
    root = scanresult_root(start)
    if root is not None:
        try:
            rel = start.relative_to(root).parts
        except ValueError:
            rel = ()
        scope = root.joinpath(*rel[:2]) if len(rel) >= 2 else start
        units = [u for u in units_of_scanresult(scope) if u.wafer_dirs]
        if not units:
            return Opened("none", Path(path))
        base, wafer = _pick_base(units, start)
        return Opened(KIND_SCAN, Path(path), units=units, base=base, wafer=wafer, photo=photo,
                      corrected=start != scope)
    lot = lot_of(start)
    if lot is None:
        below = lots_below(start)
        if len(below) > 1:
            return Opened("above", Path(path), lots=sorted(below, key=lambda p: p.name.lower()))
        if len(below) == 1:
            lot = below[0]
    if lot is None:
        # 꼬리표 없는 LOT — 구조로 짐작(예전 동작): 위로 올라가며 LOT 같은 첫 폴더.
        lot = next((q for q in (start, *start.parents) if q.name and _looks_like_lot(q)), None)
    if lot is not None:
        units = [u for u in units_of_lot(lot) if u.wafer_dirs or u.unread]      # 못 읽은 Step 은 말없이 빼지 않는다
        base, wafer = _pick_base(units, start)
        if base is None and any(u.step_dir == lot for u in units):      # LOT 목록을 못 읽었다 — '사진이 없다' 고 하지 않는다
            raise OSError(str(lot))
        if base is None:
            return Opened("none", Path(path), lot=lot)
        return Opened("lot", Path(path), lot=lot, units=units, base=base, wafer=wafer,
                      photo=photo, corrected=start != lot)
    units = [u for u in units_of_other(start) if u.wafer_dirs]
    if not units:
        return Opened("none", Path(path))
    base, wafer = _pick_base(units, start)
    return Opened(KIND_OTHER, Path(path), units=units, base=base, wafer=wafer, photo=photo)


def extra_units(folder: Path, have: Sequence[Unit] = ()) -> Tuple[List[Unit], int]:
    """[폴더 추가] 한 폴더 → 더할 단위들(이미 있는 단위는 빼고) + 뺀 수.

    LOT 보다 위(디바이스 · 고객)면 그 아래 LOT 들을 LOT 로 편다 — 예전에는 디바이스를 LOT 로, 그 아래 LOT 들을
    Step 으로 보아 다른 LOT 사진이 한 칸에 섞였다.  다른 LOT 의 단위는 이름 앞에 LOT 이름을 붙인다."""
    folder = Path(folder)
    if scanresult_root(folder) is not None:
        found = units_of_scanresult(folder)
    else:
        lot = lot_of(folder)
        if lot is not None:
            pre = f"{lot.name} · "
            step = next((s for s in steps_under(lot) if s == folder or s in folder.parents), None)
            found = units_of_step(step, lot, pre) if step is not None else units_of_lot(lot, pre)
        elif lots_below(folder):
            found = []
            for lt in sorted(lots_below(folder), key=lambda p: p.name.lower()):
                found += units_of_lot(lt, prefix=f"{lt.name} · ")
        elif _looks_like_lot(folder):
            found = units_of_lot(folder, prefix=f"{folder.name} · ")
        else:
            found = units_of_other(folder)
    keys = {u.key for u in have}
    out, skipped = [], 0
    for u in found:
        if not u.wafer_dirs and not u.unread:
            continue
        if u.key in keys:
            skipped += 1
            continue
        if u.lot_dir is not None and any(h.lot_dir == u.lot_dir for h in have):
            # 이미 연 LOT 의 단위면 이름표 앞 LOT 이름은 뗀다(같은 LOT 안이라 필요 없다).
            u = Unit(u.step_dir, u.gubun, u.kind, u.label[len(u.lot_dir.name) + 3:], u.number,
                     u.wafer_dirs, u.lot_dir, u.unread)
        keys.add(u.key)
        out.append(u)
    return out, skipped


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


@cache_reads(4096)      # NAS 를 덜 읽는다 — 새 LOT 를 열면 비운다(coords.clear_caches)
def empty_info_file(wafer_dir: Path) -> Optional[Path]:
    """정보파일(``.001``)이 비어 헤더를 못 읽는 KLA 폴더면 그 파일 — 아니면 None.

    빈 정보파일은 좌표도 WaferID 도 없다.  이름에 WaferID 가 남아 있어도 짝짓지 않는다(CLAUDE.md —
    이름 하나만으로 짝짓지 마라); 화면이 이유를 알리는 데만 쓴다."""
    try:
        if _kla_info.read_wafer_id(wafer_dir):
            return None
        for p in _kla_info._info_candidates(Path(wafer_dir)):
            if p.suffix.lower() == ".001" and p.stat().st_size < _EMPTY_INFO_BYTES:
                return p
    except Exception as e:
        note_read_failure(e)
        return None
    return None


@cache_reads(4096)      # 화면이 그릴 때마다 읽지 않게 — 일꾼이 먼저 불러 둔다
def wafer_label(wafer_dir: Path) -> str:
    """화면에 보일 웨이퍼 이름 — KLA 폴더(이름이 시각)면 헤더 WaferID, 빈 정보파일이면 그 이름에 남은 ID(참고)."""
    try:
        h = _kla_info.read_wafer_id(wafer_dir)
    except Exception:
        h = None
    if h and _norm(h) != _norm(wafer_dir.name):
        return h
    if empty_info_file(wafer_dir) is not None:
        try:
            nid = _kla_info.wafer_id_from_info_name(wafer_dir)
        except Exception:
            nid = None
        if nid:
            return f"{wafer_dir.name} ({nid}?)"
    return wafer_dir.name


def wafer_shown(wafer_dir: Path) -> str:
    """:func:`wafer_label` 에 카세트 슬롯 번호까지 — **표시 전용**(같은 웨이퍼인지는 이름으로만 견준다)."""
    return wafer_title(wafer_label(wafer_dir), wafer_name(wafer_dir)[1])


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
    col_shift: int = 0          # 장비 화면 번호 시프트 — 짝 찾기 · 칸은 col/row, 표시만 screen_*
    row_shift: int = 0
    number_warn: str = ""       # 번호가 틀렸을 수 있는 이유(``DefectCoord.number_warn``)

    @property
    def screen_col(self) -> int:
        return self.col + self.col_shift

    @property
    def screen_row(self) -> int:
        return self.row + self.row_shift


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
                found.append(Candidate(p, d, c.col, c.row, c.x, c.y, c.source, c.col_shift, c.row_shift,
                                       c.number_warn))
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
    unit: Optional[Unit] = None
    info_file: Optional[Path] = None                 # W_KLA_INFO_EMPTY 일 때 빈 정보파일
    unread: bool = False                             # 폴더 · 사진 · 좌표를 읽다 실패했다 — 짝이 없어도 '없음' 이 아니다
    wafer_names: List[str] = field(default_factory=list)      # ``wafer_dirs`` 를 화면에 적을 이름 — 준비하는 일꾼이 읽는다


@dataclass
class SearchResult:
    target: Path
    target_coord: Optional[DefectCoord]
    wafer_ids: List[str]
    steps: List[StepResult]


Progress = Callable[[int, int, str], None]


@dataclass
class _UnitTable:
    """한 단위의 준비된 표 — 결함마다 여기서 찾기만 한다."""
    unit: Unit
    base: StepResult                                  # 결함과 무관한 칸 정보(경고 · 보정 · 사진 수)
    target_coords: Dict[Path, DefectCoord] = field(default_factory=dict)   # 기준 사진 → 좌표(보정 뒤)
    cells: Dict[Tuple[int, int], List[Tuple[Path, DefectCoord]]] = field(default_factory=dict)
    hits: set = field(default_factory=set)            # 이 단위에 후보가 있는 기준 사진(아래 줄 숫자 표시용)


@dataclass
class Session:
    """기준 웨이퍼 하나를 두고 준비한 찾기 — :func:`locate` 로 결함마다 결과를 낸다."""
    base_unit: Unit
    base_wafer: Path
    units: List[Unit]                                 # 기준 포함, 보일 순서
    tol: float
    photos: List[Path]                                # 기준 웨이퍼의 결함 사진
    n_skipped: int                                    # 뺀 Scan · 정렬 · 전경 사진 수
    ids: List[str]
    base_coords: Dict[Path, Optional[DefectCoord]]
    tables: Dict[Tuple[str, Tuple[str, ...]], _UnitTable]
    tool: str = ""
    info_file: Optional[Path] = None                  # 기준 웨이퍼의 빈 정보파일
    unread: bool = False                              # 기준 웨이퍼를 읽다 실패했다


def _read_notch(wafer_dir: Path) -> str:
    try:
        return _notch.detect(wafer_dir)
    except Exception:
        return _notch.DEFAULT


def prepare(base_unit: Unit, base_wafer: Path, units: Sequence[Unit], *, tol: Optional[float] = None,
            progress: Optional[Progress] = None,
            stop: Optional[Callable[[], bool]] = None,
            on_start: Optional[Callable[["Session"], None]] = None,
            on_table: Optional[Callable[[tuple, "_UnitTable"], None]] = None,
            offsets: Optional[Mapping[tuple, Tuple[float, float]]] = None) -> Session:
    """기준 웨이퍼 ``base_wafer`` 를 두고 ``units`` 의 각 단위에서 짝 웨이퍼 · 좌표 · 보정을 한 번 준비한다.

    단위마다: 같은 웨이퍼 폴더 찾기 → 좌표 읽기(기준 웨이퍼 사진과 **한 번의** ``resolve_batch`` — 좌표 틀 통일)
    → (KLA↔Camtek 이면) 두 단위의 짝 웨이퍼 전체로 보정 추정, 믿을 만할 때만 적용.  ``progress(done, total, 메시지)``.

    화면이 기다리지 않게: ``on_start(세션)`` 은 기준 웨이퍼를 읽은 직후(단위 표는 아직 비어 있다),
    ``on_table(key, 표)`` 는 단위 표가 하나 준비될 때마다 부른다 — 화면은 받은 것부터 그린다.

    ``offsets`` = {단위 key: 손으로 정한 (dx, dy) = Camtek − KLA} — 그 단위는 자동 추정 대신 이 값을 쓴다
    (KLA↔Camtek 일 때만).  저장하지 않고 이 계산 사본에만 쓴다."""
    base_wafer = Path(base_wafer)
    tol = float(tol) if tol and tol > 0 else _config.DEFAULT_COORD_TOLERANCE
    before = read_failures()
    ids = wafer_ids(base_wafer)
    ids_unread = read_failures() != before           # 기준 웨이퍼가 어느 웨이퍼인지 못 읽었다 — 짝 폴더를 찾을 수 없다
    wafer_shown(base_wafer)                          # 화면 스레드가 처음 읽지 않게
    photos = list_photos(base_wafer)
    own_wafers = list(base_unit.wafer_dirs) or [base_wafer]
    if base_wafer not in own_wafers:
        own_wafers.append(base_wafer)
    ordered: List[Unit] = []
    seen = set()
    for u in units:
        if u.key not in seen:
            seen.add(u.key)
            ordered.append(u)
    if base_unit.key not in seen:
        ordered.insert(0, base_unit)
    others = [u for u in ordered if u.key != base_unit.key]
    total = len(others) + 1
    say = progress or (lambda d, t, m: None)
    say(0, total, base_unit.label)
    base_coords = _resolve_batch(photos)
    kinds = {_tool_kind(c) for c in base_coords.values() if c is not None}
    sess = Session(base_unit, base_wafer, ordered, tol, photos, skipped_photos(base_wafer), ids,
                   base_coords, {}, next(iter(kinds)) if len(kinds) == 1 else "/".join(sorted(kinds)))
    sess.unread = read_failures() != before
    if not any(base_coords.values()):
        sess.info_file = empty_info_file(base_wafer)
    if on_start is not None:
        on_start(sess)
    for i, u in enumerate(others, start=1):
        if stop is not None and stop():
            break
        say(i - 1, total, u.label)
        before = read_failures()
        try:
            tab = _prepare_unit(u, photos, own_wafers, ids, stop, tol, (offsets or {}).get(u.key))
        except Exception:                               # 한 단위가 깨져도 나머지는 계속
            _LOG.warning("타임머신 Step 읽기 실패: %s", u.step_dir, exc_info=True)
            tab = _UnitTable(u, StepResult(u.step_dir, u.label, u.number, unit=u, warnings=[W_FRAME]))
        if read_failures() != before or (ids_unread and not tab.base.wafer_dirs):
            tab.base.unread = True
        sess.tables[u.key] = tab
        if on_table is not None:
            on_table(u.key, tab)
        say(i, total, u.label)
    return sess


def _prepare_unit(u: Unit, base_photos: Sequence[Path], own_wafers: Sequence[Path], ids: Sequence[str],
                  stop: Optional[Callable[[], bool]], tol: float = 0.0,
                  manual: Optional[Tuple[float, float]] = None) -> _UnitTable:
    res = StepResult(step_dir=u.step_dir, name=u.label, number=u.number, unit=u)
    tab = _UnitTable(u, res)
    wafers = list(u.wafer_dirs)
    matched = pair_wafer_dirs(ids, wafers)
    res.wafer_dirs = matched
    res.wafer_names = [wafer_shown(d) for d in matched]      # 화면 스레드가 읽지 않게
    if not matched:
        res.warnings.append(W_NO_WAFER)
        res.unread = u.unread                        # 못 읽은 폴더가 이 웨이퍼였을 수 있다
        if any(empty_info_file(w) is not None for w in wafers):
            res.warnings.append(W_EMPTY_INFO_HERE)
        return tab
    if len(matched) > 1:
        res.warnings.append(W_AMBIGUOUS)
    if any(not any(_norm(a) == _norm(b) for a in ids for b in wafer_ids(m)) for m in matched):
        res.warnings.append(W_PARTIAL_ID)

    photos = {d: list_photos(d) for d in matched}
    res.n_photos = sum(len(v) for v in photos.values())

    # 좌표는 기준 웨이퍼와 짝 웨이퍼 사진만 한 번에 읽는다(좌표 틀은 이 둘이 같으면 된다).
    # 다른 웨이퍼까지 읽는 것은 KLA↔Camtek 보정을 추정할 때뿐이다 — 같은 장비끼리는 보정이 필요 없어
    # 기준 단위 웨이퍼 전부를 읽던 시간이 그대로 낭비였다(합성 7 Step × 25 웨이퍼: 0.66 → 0.11 초).
    batch: List[Path] = list(base_photos)
    for d in matched:
        batch += photos[d]
    coords = _resolve_batch(list(dict.fromkeys(batch)))
    pairs: List[Tuple[Path, Path]] = []

    def _split(cs):
        b = {p: cs.get(p) for p in base_photos}
        s = {p: cs.get(p) for d in matched for p in photos[d]}
        return b, s

    bcoords, step_coords = _split(coords)
    known = [c for c in bcoords.values() if c is not None]
    if known and manual is None:                     # 손으로 정한 값이 있으면 다른 웨이퍼를 읽지 않는다
        t_kla = sum(1 for c in known if c.source == "kla") * 2 > len(known)
        if (t_kla and any(c is not None and c.source != "kla" for c in step_coords.values())) or (
                not t_kla and any(c is not None and c.source == "kla" for c in step_coords.values())):
            # 기준 단위 ↔ 이 단위에서 WaferID 로 짝이 되는 웨이퍼 전부(보정 추정용) — 예전처럼 한 번에 읽는다.
            for ow in own_wafers:
                for m in pair_wafer_dirs(wafer_ids(ow), wafers):
                    pairs.append((ow, m))
            for ow, m in pairs:
                batch += list_photos(ow) + (photos[m] if m in photos else list_photos(m))
            coords = _resolve_batch(list(dict.fromkeys(batch)))
            bcoords, step_coords = _split(coords)
    res.n_no_coord = sum(1 for c in step_coords.values() if c is None)
    kinds = {_tool_kind(c) for c in step_coords.values() if c is not None}
    res.tool = next(iter(kinds)) if len(kinds) == 1 else ("/".join(sorted(kinds)) if kinds else "")

    # KLA 노치가 아래가 아니면 알린다(돌리지 않는다 — Conder 는 노치 아래).
    for d in matched:
        if res.tool == "KLA" and not _notch.is_none(_read_notch(d)):
            res.warnings.append(W_NOTCH)
            break

    known = [c for c in bcoords.values() if c is not None]
    if not known:
        res.warnings.append(W_TARGET_NO_COORD)
        return tab
    # 기준 쪽이 KLA 인가 — 한 웨이퍼 폴더는 한 장비라 다수결로 본다.
    t_kla = sum(1 for c in known if c.source == "kla") * 2 > len(known)
    s_has_kla = any(c is not None and c.source == "kla" for c in step_coords.values())
    s_has_cam = any(c is not None and c.source != "kla" for c in step_coords.values())
    mixed = (t_kla and s_has_cam) or ((not t_kla) and s_has_kla)
    offset = _calib.ZERO
    if mixed and manual is not None:
        offset = res.offset = manual
        res.offset_applied = True
    elif mixed:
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
        tab.target_coords = {p: c for p, c in _calib.apply_offset(bcoords, offset).items() if c is not None}
        use = step_coords
    else:
        tab.target_coords = {p: c for p, c in bcoords.items() if c is not None}
        use = _calib.apply_offset(step_coords, offset)
    # 두 Scanresult 스캔의 번호 출발점 차이 — 매칭과 같은 함수로 **칸 열쇠에만** 맞춘다.  후보가 들고 가는 좌표는
    # 원래 것이라 화면 · 엑셀의 col/row 는 바뀌지 않는다(사용자 결정 2026-11-15 '번호는 그대로, 매칭만 맞춤').
    keyed, _ = _scan_start.apply_start_shift(
        {**bcoords, **use},
        [(d.name, [_CalPhoto(p) for p in bcoords], [_CalPhoto(p) for p in photos[d]]) for d in matched])
    for p, c in use.items():
        if c is not None:
            k = keyed[p]
            tab.cells.setdefault((k.col, k.row), []).append((p, c))
    tol = tol if tol > 0 else _config.DEFAULT_COORD_TOLERANCE
    tab.hits = {p for p, t in tab.target_coords.items() if select_candidates(t, tab.cells, tol)[0]}
    return tab


# die-내부 좌표를 내는 소스만 짝지을 수 있다(절대좌표 'camtek_abs' 는 틀이 다르다) — 매칭 보정 화면과 같다.
_DIE_LOCAL = frozenset({"kla", "camtek_ini", "camtek_live"})


@dataclass(frozen=True)
class _CalPhoto:
    """보정 화면의 사진 키 — 화면은 ``.path`` 만 읽는다."""
    path: Path


class _Stopped(Exception):
    pass


def calibration_entries(base_unit: Unit, unit: Unit, progress: Optional[Progress] = None,
                        stop: Optional[Callable[[], bool]] = None, *, wafer: Optional[Path] = None):
    """손으로 보정할 자료 — ``(entries, auto, 기준이 KLA 인가)``.  ``entries`` · ``auto`` 는
    :func:`~..coords.calibration.build_entries` · :func:`~..coords.calibration.auto_offset` 의 결과다.

    ``base_unit`` ↔ ``unit`` 에서 WaferID 로 짝이 되는 웨이퍼 전부를 읽는다.  ``wafer`` (지금 보는 웨이퍼)의
    사진이 앞에 온다(후보 수가 같으면).  멈추면 ``([], None, False)``."""
    own = sorted(base_unit.wafer_dirs, key=lambda w: w != wafer)
    groups = []
    for ow in own:
        if stop is not None and stop():
            return [], None, False
        matched = pair_wafer_dirs(wafer_ids(ow), unit.wafer_dirs)
        if matched:
            groups.append((list_photos(ow), [p for m in matched for p in list_photos(m)]))

    def tick(done: int, total: int) -> None:
        if stop is not None and stop():
            raise _Stopped
        if progress is not None:
            progress(done, total, unit.label)

    try:
        coords = _resolve_batch(list(dict.fromkeys(p for g in groups for side in g for p in side)), tick)
    except _Stopped:
        return [], None, False
    known = [c for src, _o in groups for c in (coords.get(p) for p in src) if c is not None]
    kla_base = sum(1 for c in known if c.source == "kla") * 2 > len(known)

    def side(paths: Sequence[Path], kla: bool):
        return [(_CalPhoto(p), c) for p in paths for c in (coords.get(p),)
                if c is not None and c.source in _DIE_LOCAL and (c.source == "kla") == kla]

    pairs = [(side(src, kla_base), side(oth, not kla_base)) for src, oth in groups]
    auto = _calib.auto_offset([([c for _k, c in s], [c for _k, c in o]) for s, o in pairs],
                              src_is_kla=kla_base, deadline=time.monotonic() + _calib.AUTO_TIME_LIMIT_S)
    return _calib.build_entries(pairs, src_is_kla=kla_base), auto, kla_base


def find_base_for(sess: Session, unit_key, photo: Path) -> Optional[Path]:
    """다른 단위의 사진 ``photo`` 와 짝인 기준 사진 — 그 사진을 후보로 내는 기준 사진 중 가장 가까운 것.

    기준이 아닌 Step 의 사진을 넣었을 때 기준을 바꾸지 않고 그 Defect 로 옮기는 데 쓴다.  없으면 ``None``."""
    tab = sess.tables.get(unit_key)
    if tab is None:
        return None
    photo = Path(photo)
    best: Optional[Tuple[float, Path]] = None
    for p in sess.photos:
        t = tab.target_coords.get(p)
        if t is None:
            continue
        cands, _ = select_candidates(t, tab.cells, sess.tol)
        hit = next((c for c in cands if c.path == photo), None)
        if hit is not None and (best is None or hit.dist < best[0]):
            best = (hit.dist, p)
    return best[1] if best else None


def locate(sess: Session, photo: Path) -> SearchResult:
    """준비한 :class:`Session` 에서 기준 사진 ``photo`` 의 자리를 단위마다 찾는다(빠르다 — 좌표는 다시 읽지 않는다)."""
    photo = Path(photo)
    tc = sess.base_coords.get(photo)
    steps: List[StepResult] = []
    for u in sess.units:
        if u.key == sess.base_unit.key:
            warn = [] if tc is not None else [W_TARGET_NO_COORD]
            if tc is None and sess.info_file is not None:
                warn = [W_KLA_INFO_EMPTY]
            steps.append(StepResult(
                step_dir=u.step_dir, name=u.label, number=u.number, is_target=True, tool=sess.tool,
                wafer_dirs=[sess.base_wafer],
                candidates=[Candidate(photo, 0.0, tc.col, tc.row, tc.x, tc.y, tc.source, tc.col_shift, tc.row_shift,
                                      tc.number_warn)]
                if tc is not None else [],
                near_exact=tc is not None, n_photos=len(sess.photos), warnings=warn, unit=u,
                info_file=sess.info_file))
            continue
        tab = sess.tables.get(u.key)
        if tab is None:
            continue
        b = tab.base
        res = StepResult(b.step_dir, b.name, b.number, False, b.tool, list(b.wafer_dirs), b.offset,
                         b.offset_applied, b.offset_confident, [], False, b.n_photos, b.n_no_coord,
                         list(b.warnings), u, unread=b.unread, wafer_names=list(b.wafer_names))
        t = tab.target_coords.get(photo)
        if t is None:
            if b.wafer_dirs and W_TARGET_NO_COORD not in res.warnings:
                res.warnings.append(W_TARGET_NO_COORD)
        else:
            res.candidates, res.near_exact = select_candidates(t, tab.cells, sess.tol)
        steps.append(res)
    return SearchResult(photo, tc, list(sess.ids), steps)


def search(target: Path, units: Optional[Sequence[Unit]] = None, *, tol: Optional[float] = None,
           progress: Optional[Progress] = None,
           stop: Optional[Callable[[], bool]] = None) -> SearchResult:
    """사진 한 장을 열고(:func:`open_path`) 준비한 뒤 찾는다 — ``units`` 를 주면 열린 단위에 더한다."""
    op = open_path(target)
    if op.base is None or op.wafer is None:
        raise ValueError("대상 사진의 웨이퍼 폴더를 찾지 못했다")
    all_units = list(op.units) + [u for u in (units or ()) if u.key not in {x.key for x in op.units}]
    sess = prepare(op.base, op.wafer, all_units, tol=tol, progress=progress, stop=stop)
    return locate(sess, Path(target))
