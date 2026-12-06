"""개발자 모드 — 연결된 드라이브를 전부 훑어 **좌표 규칙이 갈리는 자료만** 모은다(읽기 전용).

사용자 요청(2026-12-06): '더 많은 곳에서 · 뻔한 자료는 빼고 · 규칙에서 달라지는 부분만'.  범위는 사용자 결정:
연결된 드라이브 전부 · 최근 30일 · 60분 · zip 최대 4개.

흐름
1. 뿌리 찾기(:func:`find_roots`) — 드라이브 · 알려 둔 공유의 2단계 아래까지에서 ``Scanresult``(Camtek),
   날짜 이름(``YYYY-MM-DD``) 폴더를 가진 곳(KLA), ``Conder`` 폴더를 찾는다.  ``Scanresult backup…`` 같은 사본,
   시스템 폴더, 링크(junction)는 건너뛴다.
2. 고르기(:func:`_camtek_units` 등) — 뿌리마다 최근 30일 안에 바뀐 LOT 을 새것부터, LOT 마다 웨이퍼 몇 장.
   뿌리를 **번갈아** 하나씩 보므로 한 장비 · 한 제품에 시간을 다 쓰지 않는다.
3. 점검(:func:`check_camtek` · :func:`check_kla` · :func:`check_live_lot`) — 앱 코드 그대로 폴더 하나씩만 계산한다
   (실행 전체 ``resolve_batch`` 를 쓰지 않는다 — 서로 다른 제품을 한 실행으로 풀면 틀이 섞여 없는 이상이 생긴다).
   늘 뜨는 코드(:data:`COUNT_ONLY`)는 세기만 한다.
4. 짝(:func:`check_pair`) — 본 LOT 들에서 같은 WaferID 가 두 폴더에 있으면 그 두 폴더만 함께 풀어 번호 차를 본다.
5. 저장(:func:`write_zips`) — 이상 표 · 묶음별 개수 · 보고는 늘, 원재료 글자 파일은 같은 (묶음, 이유) 마다 2폴더 ·
   같은 이유 조합 전체 6폴더까지, 드문 이유부터 zip 최대 4개(각 :data:`PART_MB`)에 담는다.  시간 초과 · 취소 · 예외에도
   모은 데까지 쓴다.  끝까지 점검했고 담을 것을 다 담은 LOT 만 '본 곳' 으로 남겨 다음 실행에서 건너뛴다.

사진은 이름만(사진 정책).  원본은 바꾸지 않는다.
"""

from __future__ import annotations

import logging
import math
import os
import re
import string
import time
import traceback
import zipfile
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from pathlib import Path
from typing import Callable, Iterator, Optional

from PyQt6.QtCore import QObject, QThread, pyqtSignal

from ..config import CONFIG, TIFF_EXTENSIONS

_LOG = logging.getLogger("aoi.verify")

DAYS = 30                 # 최근 며칠 안에 바뀐 LOT 만(사용자 결정)
MINUTES = 60              # 전체 시간 — 찾기 · 점검 · 짝 · 저장 모두(사용자 결정)
MAX_ZIPS = 4              # 한 번에 만드는 zip 수(사용자 결정)
PART_MB = 20              # zip 하나의 크기 — 지금까지 올라온 가장 큰 파일이 20 MB 였다
PER_SIGNATURE = 2         # 같은 (묶음, 이유) 에서 원재료를 담는 폴더 수 — 그 이상은 표에만
PER_CODES = 6             # 같은 이유 조합(묶음 무관)에서 원재료를 담는 폴더 수 — 흔한 모양(A5 등)이 zip 을 다 쓰지 않게
PER_LOT = 2               # Camtek · KLA LOT 마다 점검하는 웨이퍼 수
LOTS_PER_SETUP = 3        # Setup(레시피) 폴더마다 보는 최근 LOT 수
MAX_PAIRS = 40            # 같은 WaferID 짝 점검 수
_FILE_MB = 5              # 원재료 파일 하나의 상한
_ENTRY_CAP = 5000         # 폴더 하나에서 훑는 항목 수 — 파일 보관 폴더는 수십만 개라 끝이 없다
_LIVE_CAP = 400           # Conder 슬롯 폴더마다 읽는 사진 이름 수

# 알려 둔 공유(드라이브 글자로 물리지 않았을 때) — dev/coord_lab.py 와 같은 곳.
UNC_SHARES = (r"\\10.142.80.91\nas3-1",)
CONDER_ROOT = r"\\k5cifsn2\k5tsvdata$\1. Conder Scan"
_CONDER_SKIP_TOP = ("0. 전산",)   # 고객 폴더가 아닌 파일 보관함(사용자 확인 2026-11-10)

_SCANRESULT = {"scanresult", "scanresults"}          # 정확히 이 이름만 — 'Scanresult backup…' 은 사본이다
_DATE_DIR = re.compile(r"^\d{4}-\d{2}-\d{2}$")
_SYSTEM = {"windows", "program files", "program files (x86)", "programdata", "$recycle.bin",
           "system volume information", "recovery", "perflogs", "msocache", "appdata", "$windows.~bt",
           "$windows.~ws", "config.msi", "intel", "amd", "nvidia"}
# NAS 휴지통 · 색인 폴더 — 정확한 이름만(첫 실행에서 Q:\#recycle\Scanresult 를 뿌리로 잡았다).  '#' 로 시작하는
# 웨이퍼 이름이 실제로 있어(수집 목록 '#GT5700210', `관측`) 머리 글자로 거르지 않는다.
_NAS_META = {"#recycle", "#snapshot", "@eadir", "@recycle", "@tmp", "@sharebin"}
_IMAGE_EXT = set(CONFIG.image_extensions) | set(TIFF_EXTENSIONS)
_WAFER_MARK = ("ColorImageGrabingInfo.ini", "Params_WaferInfo.ini")

# 이유 코드 — 사람이 읽는 뜻은 보고.txt 머리에 같이 적는다.
REASONS = {
    # Camtek INI 웨이퍼 폴더
    "GRID_FAIL": "pitch 검산 실패 — 절대좌표로 떨어짐",
    "NUMBER_WARN": "번호표 · DieLut · 작은 die 맵 없이 계산한 번호(⚠ 경로)",
    "CENTER_MISSING": "웨이퍼 중심을 못 읽음 — 폴백 경로",
    "EXPORT_REJECTED": "번호표([ExportData])가 있는데 조건에 걸려 안 씀",
    "DIELUT_REJECTED": "DieLut 가 있는데 조건에 걸려 안 씀",
    "EXPORT_NE_DIELUT": "번호표와 DieLut 원점이 다름(관측 0건이던 반증 조건)",
    "TABLE_NE_DERIVED": "채택 원점이 중심식과 다름",
    "DIEMAP_PARTIAL": "die 맵이 웨이퍼의 70% 미만 — 부분 맵",
    "INDEX_CAP": "중심식이 상한 200 을 넘어 옛 식으로 폴백(작은 die, 번호표 없음)",
    "BLOCK": "블록 제품(한 칸에 die 여러 개)",
    "SHIFT_APPLIED": "화면 시프트를 더함(방향 2)",
    "SHIFT_IGNORED": "화면 시프트가 있으나 방향 1 이라 안 더함",
    "SHIFT_ORIENT_UNKNOWN": "화면 시프트 + 확인 안 된 화면 방향 값",
    "ROW_SHIFT": "row 화면 시프트가 0 이 아님(실물 없던 가정)",
    "SCAN_START": "스캔 번호 출발점이 0 이 아님",
    "SCAN_START_UNKNOWN": "고객 맵 겹침이 켜져 있는데 출발점을 못 정함",
    "LABEL_SHIFT": "다중 레시피 이름표 차이를 되돌려 씀",
    "LABEL_DIFF_UNUSED": "레시피 이름표가 다른데 조건에 걸려 안 되돌림",
    "FLAT_NOTCH": "FlatNotchOrientation 이 3 이 아님",
    "NEG_SCREEN_COL": "화면 col/row 가 음수인 사진",
    # KLA 폴더
    "KLA_INFO_COUNT": "좌표용 정보파일을 못 고름(후보 0개 · .001 없이 2개 이상)",
    "KLA_NO_WAFER_ID": "정보파일 헤더에 WaferID 없음",
    "KLA_ID_CHECKSUM": "WaferID 체크 문자가 안 맞음(오타?)",
    "KLA_GEOM_FALLBACK": "KLA 번호 원점을 중심으로 못 정함",
    "KLA_PLAN_MISSING": "검사 목록(SampleTestPlan) 없음 · 개수 불일치",
    "KLA_OUTSIDE_PLAN": "검사 목록 밖 die 의 Defect",
    "KLA_ORIENT": "OrientationMarkLocation 이 DOWN 이 아님",
    "KLA_MIRRORED": "CoordinatesMirrored 가 NO 가 아님",
    "KLA_DIE_ORIGIN": "DieOrigin 이 0 0 이 아님",
    "KLA_SLOT_NAME": "폴더 이름 끝 슬롯 번호 ≠ 헤더 Slot",
    # Conder LOT(LIVE 파일명)
    "LIVE_PARSE_FAIL": "LIVE 폴더인데 이름을 못 읽은 사진",
    "LIVE_EXTRA_TOKENS": "LIVE 이름 뒤에 수치가 더 있음(크기 · 면적 배치 — 실물 미확보)",
    "LIVE_NEGATIVE": "LIVE 이름에 음수 col/row(앱이 버림)",
    "LIVE_SHIFT": "LOT 맵 대조로 화면 시프트를 채택",
    "LIVE_SHIFT_RING2": "±2 바깥 고리 시프트",
    "LIVE_ROW_SHIFT": "row 시프트를 채택(실물 없던 가정)",
    "LIVE_SHIFT_DOUBT": "시프트를 못 정했고 0 도 90% 를 못 맞힘",
    "LIVE_SHIFT_RISK": "시프트 위험 Job 인데 맵으로 확인 못 함",
    "TXT_MISSING": "슬롯 맵 txt 없음",
    "TXT_NAMED_LIKE": "이름이 비슷한 맵으로 메움",
    "TXT_FNLOC": "FNLOC 가 180 · 0 이 아님(방향 미확인)",
    "TXT_FNLOC_0": "FNLOC 0(표본 적은 방향)",
    "TXT_XDIES_MISFIT": "XDIES/YDIES 가 웨이퍼에 안 맞음(단위?)",
    # 짝
    "PAIR_DELTA": "같은 Defect 의 col/row 가 두 폴더에서 다름",
    "PAIR_DELTA_MIXED": "번호 차가 한 값으로 모이지 않음",
    "PAIR_ROT": "평면 좌표가 돌려야 맞음(노치 규칙)",
    "PAIR_FEW": "사진은 많은데 같은 Defect 짝이 거의 없음",
    "PAIR_SLOT": "KLA Slot ≠ Camtek ActiveSlot",
}
# 늘 뜨는 코드 — 세기만 한다(이것뿐인 폴더는 이상표에 넣지 않고 묶음별 개수로만).  근거(좌표노트 검토 2026-12-06,
# 수집 자료 Camtek 834폴더 · `관측`): 번호표 · DieLut 없음 398(48%) · 출발점 ≠ 0 은 대부분((4, 320) 178 등 — 폴더 하나로는
# 이상이 아니고 두 스캔의 차이가 문제라 짝 대조 PAIR_DELTA 가 본다) · 신뢰 출처가 중심식과 다름 158/436(36%).
# 저장소 표본 · K6↔4F-05 수집(Camtek 24 · KLA 25)에서는 정상 폴더에 어느 코드도 뜨지 않았다.
# 이름표 차이 미사용(LABEL_DIFF_UNUSED)도 세기만: 기하가 채택됐다는 것은 그 레시피 Col 이 좌표 칸과 같았다는 뜻(X 등호)이라
# 되돌릴 필요가 없던 경우다 — 드라이브 첫 점검 20건 모두 신뢰 출처(`관측`).
COUNT_ONLY: frozenset = frozenset({"NUMBER_WARN", "SCAN_START", "SCAN_START_UNKNOWN", "TABLE_NE_DERIVED",
                                   "LABEL_DIFF_UNUSED"})


class _Cancelled(Exception):
    pass


# ---------------------------------------------------------------------------
# 폴더 열거 — 링크(junction)를 따라가지 않고, 못 읽으면 빈 목록
# ---------------------------------------------------------------------------
def _entries(d: Path, cap: int = _ENTRY_CAP) -> list:
    out = []
    try:
        with os.scandir(d) as it:
            for e in it:
                out.append(e)
                if len(out) >= cap:
                    break
    except OSError:
        pass
    return out


def _is_link(e) -> bool:
    try:
        return e.is_symlink() or bool(getattr(e, "is_junction", lambda: False)())
    except OSError:
        return True


def _subdirs(d: Path, cap: int = _ENTRY_CAP) -> list[tuple[str, Path, float]]:
    """``(이름, 경로, 수정 시각)`` — 새것부터.  링크 · 숨김 · 시스템 폴더는 뺀다."""
    out = []
    for e in _entries(d, cap):
        try:
            if not e.is_dir(follow_symlinks=False) or _is_link(e):
                continue
            n = e.name
            if n.startswith((".", "$")) or n.casefold() in _SYSTEM or n.casefold() in _NAS_META:
                continue
            out.append((n, Path(e.path), e.stat(follow_symlinks=False).st_mtime))
        except OSError:
            continue
    out.sort(key=lambda t: -t[2])
    return out


def _files(d: Path, cap: int = _ENTRY_CAP) -> list:
    out = []
    for e in _entries(d, cap):
        try:
            if e.is_file(follow_symlinks=False):
                out.append(e)
        except OSError:
            continue
    return out


# ---------------------------------------------------------------------------
# 1) 뿌리 찾기
# ---------------------------------------------------------------------------
@dataclass(frozen=True)
class Root:
    kind: str          # "camtek" | "kla" | "conder"
    path: Path
    label: str         # 보고에 쓰는 이름(장비 폴더 이름 등)


def drive_bases() -> list[Path]:
    """이 PC 에 붙은 드라이브 + 알려 둔 공유(있을 때만).  테스트는 이 함수를 바꿔 끼운다."""
    out = []
    if os.name == "nt":
        for c in string.ascii_uppercase[2:]:
            p = f"{c}:\\"
            if os.path.isdir(p):
                out.append(Path(p))
    for u in (*UNC_SHARES, CONDER_ROOT):
        if os.path.isdir(u):
            out.append(Path(u))
    return out


def find_roots(bases, *, skip: tuple = (), log: Callable[[str], None] = lambda s: None) -> list[Root]:
    """드라이브 · 공유 아래 2단계까지에서 Camtek · KLA · Conder 뿌리를 찾는다.

    같은 공유가 두 글자로 물려 있으면(관측: J: 와 다른 글자) 장비 폴더 이름으로 한 번만 센다."""
    roots: list[Root] = []
    seen: set = set()
    skip_s = {str(Path(s)).casefold() for s in skip}

    def add(kind, path: Path, label: str):
        key = (kind, label.casefold())
        if key in seen or str(path).casefold() in skip_s:
            return
        seen.add(key)
        roots.append(Root(kind, path, label))

    def look(d: Path, depth: int, parent_label: str):
        subs = _subdirs(d, 2000)
        if not _DATE_DIR.match(d.name) and any(_DATE_DIR.match(n) for n, _p, _t in subs):
            add("kla", d, f"KLA {d}")
        for n, p, _t in subs:
            low = n.casefold()
            if str(p).casefold() in skip_s or _DATE_DIR.match(n):   # 날짜 폴더는 그 위 KLA 뿌리가 본다(첫 실행에 둘로 잡혔다)
                continue
            if low in _SCANRESULT:
                add("camtek", p, parent_label or str(d))
            elif "conder" in low:
                add("conder", p, n)
            elif depth < 1:
                look(p, depth + 1, n)

    for b in bases:
        b = Path(b)
        if str(b).casefold() == CONDER_ROOT.casefold():
            add("conder", b, b.name)
            continue
        log(f"드라이브 {b}")
        look(b, 0, "")
    return roots


# ---------------------------------------------------------------------------
# 2) 고르기 — 뿌리마다 '점검 단위' 를 새것부터 내놓는 생성기
# ---------------------------------------------------------------------------
@dataclass
class Unit:
    kind: str                      # "camtek" | "kla" | "conder"
    group: tuple                   # 같은 이유를 묶는 단위(장비 · Job · Setup 등)
    lot: Path
    folders: list                  # 점검할 웨이퍼 폴더(conder 는 [lot])
    wafers: list = field(default_factory=list)  # LOT 안 웨이퍼 전부 ``(WaferID, 폴더)`` — 같은 웨이퍼 짝 찾기


def _spread(items: list, n: int) -> list:
    if len(items) <= n:
        return list(items)
    step = (len(items) - 1) / max(1, n - 1)
    return [items[round(i * step)] for i in range(n)]


def _is_camtek_wafer(d: Path) -> bool:
    """표식 파일을 바로 본다 — 목록 앞 몇 개만 보면 사진이 많은 폴더(이름이 숫자라 앞에 온다)를 놓친다."""
    try:
        return any((d / m).is_file() for m in _WAFER_MARK)
    except OSError:
        return False


def _camtek_units(root: Root, cutoff: float, seen: set, stat: Counter,
                  alive: Callable[[], bool]) -> Iterator[Unit]:
    """``Scanresult \\ Job \\ Setup \\ LOT \\ 웨이퍼`` — Job · Setup 은 날짜와 상관없이 보고(새 LOT 이 생겨도
    Job 폴더 시각은 안 바뀐다), LOT 부터 최근 :data:`DAYS` 일만."""
    for job, jp, _t in _subdirs(root.path):
        for setup, sp, _t2 in _subdirs(jp):
            if not alive():
                return
            n_lot = 0
            for lot, lp, lt in _subdirs(sp):
                if lt < cutoff:
                    stat["old"] += 1
                    break                       # 새것부터라 뒤는 다 오래됐다
                if str(lp) in seen:
                    stat["seen"] += 1
                    continue
                wafers = [(n, p) for n, p, _t3 in sorted(_subdirs(lp))]
                if not wafers:
                    continue
                picked = [p for _n, p in _spread(wafers, PER_LOT) if _is_camtek_wafer(p)]
                if not picked:
                    stat["not_wafer"] += 1
                    continue
                yield Unit("camtek", (root.label, job, setup), lp, picked, wafers)
                n_lot += 1
                if n_lot >= LOTS_PER_SETUP:
                    break


def _kla_info_name(d: Path, verify: bool = False) -> Optional[str]:
    """KLA 웨이퍼 폴더의 정보파일 이름(``…_<WaferID>.001`` 또는 확장자 없는 파일).  사진이 많아도 끝까지 본다.

    ``verify`` 면 첫 줄이 ``FileVersion`` 인 파일만(KLARF — 좌표노트 검토 2026-12-06: 확장자 없는 정보파일이 많고,
    날짜 폴더만으로 KLA 라고 보면 엉뚱한 폴더의 파일을 담는다)."""
    for e in _files(d, 50000):
        s = Path(e.name).suffix.lower()
        if not (s == ".001" or (not s and not e.name.startswith("."))):
            continue
        if not verify:
            return e.name
        try:
            with open(e.path, "rb") as fh:
                head = fh.read(64).lstrip(b"\xef\xbb\xbf \t\r\n")
        except OSError:
            continue
        if head[:11].lower() == b"fileversion":
            return e.name
    return None


def _kla_units(root: Root, cutoff: float, seen: set, stat: Counter,
               alive: Callable[[], bool]) -> Iterator[Unit]:
    """``날짜 \\ LOT \\ 웨이퍼`` — 날짜는 폴더 이름으로 거른다."""
    day0 = datetime.fromtimestamp(cutoff).strftime("%Y-%m-%d")
    days = sorted((n for n, _p, _t in _subdirs(root.path) if _DATE_DIR.match(n)), reverse=True)
    for day in days:
        if day < day0:
            stat["old"] += 1
            break
        for lot, lp, _t in _subdirs(root.path / day):
            if not alive():
                return
            if str(lp) in seen:
                stat["seen"] += 1
                continue
            unit = _kla_unit(root, lp, stat)
            if unit is not None:
                yield unit


def _kla_unit(root: Root, lp: Path, stat: Counter) -> Optional[Unit]:
    """KLA LOT 폴더 하나 → 점검 단위.  첫 줄이 FileVersion 인 정보파일이 없으면 None(KLA 가 아니다)."""
    from ..coords import kla_info
    wafers = [(n, p) for n, p, _t2 in sorted(_subdirs(lp))]
    infos = {n: _kla_info_name(p) for n, p in wafers}
    wafers = [(n, p) for n, p in wafers if infos[n]]
    picked = [p for _n, p in _spread(wafers, PER_LOT) if _kla_info_name(p, verify=True)]
    if not picked:
        stat["not_wafer"] += 1
        return None
    ids = []
    for n, p in wafers:                         # 정보파일 이름 끝이 WaferID(관측) — 짝 찾기용
        m = kla_info._NAME_WAFER_ID_PAT.search(Path(infos[n]).stem)
        ids.append((m.group(1) if m else n, p))
    return Unit("kla", (root.label, lp.name.split("@")[0]), lp, picked, ids)


def _live_names(d: Path) -> list[str]:
    from ..coords import camtek_live
    out = []
    for e in _files(d, _LIVE_CAP):
        if Path(e.name).suffix.lower() in _IMAGE_EXT and camtek_live.parse_live_name(Path(e.name).stem):
            out.append(e.name)
    return out


def _conder_units(root: Root, cutoff: float, seen: set, stat: Counter,
                  alive: Callable[[], bool]) -> Iterator[Unit]:
    """``고객 \\ 디바이스 \\ … \\ LOT`` — LOT = 맵 txt 가 있고 하위 폴더에 LIVE 이름 사진이 있는 폴더.
    고객 · 디바이스는 날짜와 상관없이 보고 그 아래는 최근 :data:`DAYS` 일만(깊이 6 까지)."""
    def walk(d: Path, depth: int, group: tuple):
        if not alive():
            return
        subs = _subdirs(d)
        if any(e.name.lower().endswith(".txt") for e in _files(d, 2000)) and subs:
            probe = [p for _n, p, _t in subs[:2]]
            if any(_live_names(p) for p in probe):
                if str(d) in seen:
                    stat["seen"] += 1
                    return
                yield Unit("conder", group, d, [d])
                return
        if depth >= 6:
            return
        for n, p, t in subs:
            if depth == 0 and n.startswith(_CONDER_SKIP_TOP):
                continue
            if depth >= 2 and t < cutoff:
                stat["old"] += 1
                break
            yield from walk(p, depth + 1, group + (n,) if depth < 2 else group)
    yield from walk(root.path, 0, (root.label,))


_UNITS = {"camtek": _camtek_units, "kla": _kla_units, "conder": _conder_units}


# ---------------------------------------------------------------------------
# 3) 점검 — 폴더 하나씩, 앱 코드 그대로
# ---------------------------------------------------------------------------
def _display_raw(folder: Path) -> tuple[tuple[int, int], Optional[str]]:
    """``Recipe.ini [Display]`` 의 날 시프트와 ``WaferDisplayOrientation``(앱은 방향에 따라 0 으로 본다)."""
    from ..coords.camtek_ini import read_ini_text
    text = read_ini_text(folder / "Recipe.ini") or ""
    sec, vals = "", {}
    for line in text.splitlines():
        line = line.strip()
        if line.startswith("["):
            sec = line.strip("[]").strip().casefold()
        elif sec == "display" and "=" in line:
            k, v = (t.strip() for t in line.split("=", 1))
            vals[k] = v.split(";", 1)[0].strip()

    def num(k):
        try:
            return int(vals.get(k, "0") or 0)
        except ValueError:
            return 0
    return (num("DisplayColShift"), num("DisplayRowShift")), vals.get("WaferDisplayOrientation")


def _ini_value(path: Path, key: str) -> Optional[str]:
    from ..coords.camtek_ini import read_ini_text
    m = re.search(rf"(?mi)^\s*{re.escape(key)}\s*=\s*([^;\r\n]*)", read_ini_text(path) or "")
    return m.group(1).strip() if m else None


def check_camtek(folder: Path) -> tuple[list[str], dict]:
    """Camtek INI 웨이퍼 폴더 하나 → ``(이유 코드, 값)``.  예외는 호출부가 '점검 실패' 로 적는다."""
    from ..coords import camtek_ini, scan_start
    from ..coords import wafer_geometry as wg
    codes: list[str] = []
    info: dict = {}
    g = wg.camtek_geometry(folder)
    if g is None:
        if wg.has_camtek_entries(folder):
            codes.append("GRID_FAIL")
        return codes, info
    px, py = g.pitch_x, g.pitch_y
    dia = wg._read_diameter(folder)
    cx, cy = wg._wafer_center(folder)
    info |= {"source": g.source, "pitch": f"{px:g}x{py:g}", "origin": (g.col_origin, g.row_total),
             "diameter": dia}
    if not (cx and cy):
        codes.append("CENTER_MISSING")
    if not wg.is_trusted_source(g.source):
        codes.append("NUMBER_WARN")
    rng = wg._export_range(folder)
    exp = wg._export_origins(folder, px, py, dia, cx, cy) if rng else None
    # 블록 제품은 번호표를 칸 간격으로 따로 읽는다(`_block_geometry`) — die 간격으로 다시 따지면 거짓 '안 씀' 이 된다
    # (드라이브 첫 점검 6건 전부 블록, 앱은 번호표를 썼다).
    if rng and exp is None and g.block is None and wg.EXPORT_SOURCE_TAG not in g.source:
        codes.append("EXPORT_REJECTED")
    cells = wg.dielut_cells(folder)
    lut = wg._dielut_origins(folder, px, py, dia, cx, cy) if cells else None
    if cells and lut is None and g.block is None:
        codes.append("DIELUT_REJECTED")
    if exp and lut and exp != lut:
        codes.append("EXPORT_NE_DIELUT")
    info |= {"export": exp or (f"있음{rng}·안씀" if rng else ""), "dielut": lut or ("있음·안씀" if cells else "")}
    if cx and cy:
        derived = (wg._col_origin(cx, dia, px), wg._row_total(cy, dia, py))
        info["derived"] = derived
        if (exp or lut) and (g.col_origin, g.row_total) != derived:
            codes.append("TABLE_NE_DERIVED")
        raw = (math.ceil((cx - dia / 2.0) / px), math.floor((cy + dia / 2.0) / py) - 1)   # 상한 · 폴백 없는 중심식
        if not wg.is_trusted_source(g.source) and not all(0 <= v <= wg._MAX_DIE_INDEX for v in raw):
            codes.append("INDEX_CAP")
            info["center_raw"] = raw
        own = wg.die_map_cells(folder, px, py)
        # 번호표 · DieLut 가 있으면 맵은 번호에 안 쓰인다 — 맵이 번호 기준일 수 있을 때만(첫 점검 27 중 25 가 무관했다)
        if (own is not None and not wg.is_trusted_source(g.source)
                and not wg._covers_wafer(own, cx, cy, dia, px, py, folder)):
            codes.append("DIEMAP_PARTIAL")
    if g.block is not None:
        codes.append("BLOCK")
    (sc, sr), orient = _display_raw(folder)
    if (sc, sr) != (0, 0):
        info["display"] = f"{sc},{sr} 방향{orient}"
        codes.append({"2": "SHIFT_APPLIED", "1": "SHIFT_IGNORED"}.get(orient or "", "SHIFT_ORIENT_UNKNOWN"))
        if sr:
            codes.append("ROW_SHIFT")
        applied = camtek_ini.display_shift(folder)
        if applied != (0, 0):
            coords = camtek_ini.load_folder(folder)
            neg = sum(1 for c in coords.values() if c.screen_col < 0 or c.screen_row < 0)
            if neg:
                codes.append("NEG_SCREEN_COL")
                info["neg_screen"] = neg
    s = scan_start.scan_start(folder)
    if s:
        info["scan_start"] = s
        if s != (0, 0):
            codes.append("SCAN_START")
    elif _ini_value(folder / "WaferMapRecipe.ini", "Enable") == "1":
        codes.append("SCAN_START_UNKNOWN")
    shifts = wg.recipe_label_shifts(folder)
    if any(d != (0, 0) for d in shifts.values()):
        codes.append("LABEL_SHIFT")
        info["label_shift"] = shifts
    base = folder / "ProductInfo.ini"
    c1, r1 = _ini_value(base, "AlignmentDieCol"), _ini_value(base, "AlignmentDieRow")
    for f in sorted(folder.glob("Recipe*-ProductInfo.ini")):
        m = re.match(r"Recipe(\d+)-", f.name)
        k = int(m.group(1)) if m else 0
        cn, rn = _ini_value(f, "AlignmentDieCol"), _ini_value(f, "AlignmentDieRow")
        if None not in (c1, r1, cn, rn) and (cn, rn) != (c1, r1) and k not in shifts:
            codes.append("LABEL_DIFF_UNUSED")
            info["label_diff"] = f"{f.name} {cn},{rn} vs {c1},{r1}"
            break
    flat = _ini_value(folder / "Params_WaferInfo.ini", "FlatNotchOrientation")
    if flat not in (None, "3"):
        codes.append("FLAT_NOTCH")
        info["flat_notch"] = flat
    return codes, info


_KLA_HEAD = {k: re.compile(rf"(?mi)^\s*{k}\s+([^;]*);") for k in
             ("OrientationMarkLocation", "CoordinatesMirrored", "DieOrigin", "Slot")}


def check_kla(folder: Path) -> tuple[list[str], dict]:
    from ..coords import kla_info
    from ..coords import wafer_geometry as wg
    from ..coords.camtek_ini import read_ini_text
    from ..models.slot import semi_id_ok
    codes: list[str] = []
    info: dict = {}
    info_file = kla_info._find_info_file(folder)
    if info_file is None:                        # 후보가 0개거나 .001 없이 2개 이상 — 좌표를 못 읽는다
        codes.append("KLA_INFO_COUNT")
        info["info_files"] = len(kla_info._info_candidates(folder))
    wid, _slot = kla_info.read_header_ids(folder)
    info["wafer_id"] = wid or ""
    if not wid:
        codes.append("KLA_NO_WAFER_ID")
    elif len(wid) == 12 and wid.isalnum() and not semi_id_ok(wid):   # SEMI 모양(12자)일 때만 — 'CID.03' 같은 이름은 형식이 다르다
        codes.append("KLA_ID_CHECKSUM")
    geom = wg.kla_geometry(folder)
    info["source"] = geom.source
    if geom.source != wg.KLA_CENTER_SOURCE:
        codes.append("KLA_GEOM_FALLBACK")
    text = (read_ini_text(info_file) or "") if info_file else ""
    head = {k: (p.search(text).group(1).strip() if p.search(text) else "") for k, p in _KLA_HEAD.items()}
    info |= {k: v for k, v in head.items() if v}
    if head["OrientationMarkLocation"] and head["OrientationMarkLocation"].upper() != "DOWN":
        codes.append("KLA_ORIENT")
    if head["CoordinatesMirrored"] and head["CoordinatesMirrored"].upper() != "NO":
        codes.append("KLA_MIRRORED")
    if head["DieOrigin"]:
        try:
            if any(float(v) != 0 for v in head["DieOrigin"].split()):
                codes.append("KLA_DIE_ORIGIN")
        except ValueError:
            codes.append("KLA_DIE_ORIGIN")
    m = re.search(r"_(\d+)$", folder.name)
    if m and head["Slot"] and m.group(1).lstrip("0") != head["Slot"].strip().lstrip("0"):
        codes.append("KLA_SLOT_NAME")
    plan = wg.kla_test_plan(folder)
    if not plan:
        codes.append("KLA_PLAN_MISSING")
    else:
        raw = kla_info.load_folder_raw(folder)
        out = sum(1 for r in raw.values() if (int(r["xindex"]), int(r["yindex"])) not in plan)
        info |= {"plan": len(plan), "defects": len(raw)}
        if out:
            codes.append("KLA_OUTSIDE_PLAN")
            info["outside_plan"] = out
    return codes, info


_TXT_HEAD = re.compile(r"(?mi)^\s*FNLOC\s*:\s*(\S*)")
_NEG_TOKEN = re.compile(r"_-\d+_")


def check_live_lot(lot: Path) -> tuple[list[str], dict]:
    """Conder LOT 하나 — LIVE 이름 · 슬롯 맵 txt · LOT 시프트."""
    from ..coords import camtek_live, wafer_txt
    from ..coords import wafer_geometry as wg
    from ..coords import wafer_map as wm
    from ..coords.camtek_ini import read_ini_text
    codes: list[str] = []
    info: dict = Counter()
    risk = False
    for _n, slot, _t in _subdirs(lot, 200):
        names = [e.name for e in _files(slot, _LIVE_CAP) if Path(e.name).suffix.lower() in _IMAGE_EXT]
        parsed = [(n, camtek_live.parse_live_name(Path(n).stem)) for n in names]
        good = [(n, p) for n, p in parsed if p is not None]
        if not good:
            continue
        info["photos"] += len(names)
        bad = [n for n, p in parsed if p is None and not _NEG_TOKEN.search(n)]
        info["parse_fail"] += len(bad)
        info["extra"] += sum(1 for _n, p in good if p.extra)
        info["negative"] += sum(1 for n in names if _NEG_TOKEN.search(n))
        risk = risk or any(camtek_live.shift_risk_job(Path(n).stem) for n, _p in good[:20])
        own = lot / f"{slot.name}.txt"
        wt = wafer_txt.load(slot)
        if not own.is_file():
            if wt is None:
                info["txt_missing"] += 1
            else:
                info["txt_named_like"] += 1
        else:
            fn = _TXT_HEAD.search(read_ini_text(own) or "")
            fn = fn.group(1) if fn else ""
            if fn == "0":
                info["fnloc_0"] += 1
            elif fn != "180":
                info["fnloc_other"] += 1
        if wt is not None and wt.die_x and wt.die_y and not wm._txt_fits_wafer(wt, wg._read_diameter(slot)):
            info["xdies_misfit"] += 1
    for key, code in (("parse_fail", "LIVE_PARSE_FAIL"), ("extra", "LIVE_EXTRA_TOKENS"),
                      ("negative", "LIVE_NEGATIVE"), ("txt_missing", "TXT_MISSING"),
                      ("txt_named_like", "TXT_NAMED_LIKE"), ("fnloc_other", "TXT_FNLOC"),
                      ("fnloc_0", "TXT_FNLOC_0"), ("xdies_misfit", "TXT_XDIES_MISFIT")):
        if info[key]:
            codes.append(code)
    if not info["photos"]:
        return [], {}
    shift, ok, doubt = camtek_live._lot_shift_safe(lot)
    info["shift"] = shift
    if shift != (0, 0):
        codes.append("LIVE_SHIFT")
        if max(abs(shift[0]), abs(shift[1])) >= 2:
            codes.append("LIVE_SHIFT_RING2")
        if shift[1]:
            codes.append("LIVE_ROW_SHIFT")
    if not ok and doubt:
        codes.append("LIVE_SHIFT_DOUBT")
    if not ok and risk:
        codes.append("LIVE_SHIFT_RISK")
    return codes, dict(info)


# ---------------------------------------------------------------------------
# 4) 같은 WaferID 짝 — 그 두 폴더만 함께 푼다(앱이 기준 · 검증 한 쌍을 푸는 것과 같다)
# ---------------------------------------------------------------------------
def _photos(folder: Path) -> list:
    from ..models import slot as slot_mod
    try:
        return list(slot_mod._list_images(folder))
    except Exception:
        return []


def check_pair(a: Path, b: Path) -> tuple[list[str], dict]:
    """같은 웨이퍼의 두 폴더 — 같은 결함 짝의 번호 차 · 노치 돌림 · 슬롯 번호."""
    from ..coords import kla_info, resolve_batch
    from ..coords import wafer_map as wm
    from ..models.lot_info import read_active_slot
    from .verify_collect import kla_camtek_pairs, same_family_pairs
    pa, pb = _photos(a), _photos(b)
    run = resolve_batch(pa + pb)
    local = ("kla", "camtek_ini", "camtek_live")
    ia = [(p, run[p]) for p in pa if run.get(p) is not None and run[p].source in local]
    ib = [(p, run[p]) for p in pb if run.get(p) is not None and run[p].source in local]
    codes: list[str] = []
    info: dict = {"photos": f"{len(pa)}/{len(pb)}", "coords": f"{len(ia)}/{len(ib)}"}
    if not ia or not ib:
        return codes, info
    ka = any(c.source == "kla" for _p, c in ia)
    kb = any(c.source == "kla" for _p, c in ib)
    deltas: Counter = Counter()
    if ka != kb:
        kla_items, cam_items = (ia, ib) if ka else (ib, ia)

        def plane(items):
            out = []
            for p, c in items:
                xy = wm.to_plane(c, p.parent)
                if xy is not None:
                    out.append((xy[0], xy[1], p, c))
            return out
        rot, off, pairs = kla_camtek_pairs(plane(kla_items), plane(cam_items))
        info |= {"mode": "KLA↔Camtek", "rot": rot * 90, "plane_off": f"{off[0]:.0f},{off[1]:.0f}"}
        if rot:
            codes.append("PAIR_ROT")
        else:
            for (_kp, kc), (_cp, cc), _d in pairs:
                deltas[(cc.col - kc.col, cc.row - kc.row)] += 1
        kd, cd = (a, b) if ka else (b, a)
        ks, act = kla_info.read_slot_no(kd), read_active_slot(cd)
        info |= {"kla_slot": ks or "", "active_slot": act or ""}
        if ks and act and str(ks).lstrip("0") != str(act).lstrip("0"):
            codes.append("PAIR_SLOT")
        n = len(pairs)
    else:
        found = same_family_pairs(ia, ib)
        info["mode"] = f"{ia[0][1].source}↔{ib[0][1].source}"
        for (_ap, ac), (_bp, bc), _d in found:
            deltas[(bc.col - ac.col, bc.row - ac.row)] += 1
        n = len(found)
    info["pairs"] = n
    if deltas:
        (top, k), = deltas.most_common(1)
        info["delta"] = " ".join(f"{d[0]:+d}{d[1]:+d}:{c}" for d, c in deltas.most_common(4))
        if top != (0, 0):
            codes.append("PAIR_DELTA")
        if k < 0.8 * sum(deltas.values()):
            codes.append("PAIR_DELTA_MIXED")
    if n < 3 and min(len(ia), len(ib)) >= 20:
        codes.append("PAIR_FEW")
    return codes, info


# ---------------------------------------------------------------------------
# 5) 본체 — 뿌리를 번갈아, 시간 안에서
# ---------------------------------------------------------------------------
@dataclass
class Record:
    kind: str
    group: tuple
    path: Path
    codes: tuple
    info: dict
    lot: Optional[Path] = None
    other: Optional[Path] = None          # 짝이면 상대 폴더


def _lane(r: "Record") -> str:
    """원재료를 번갈아 담는 단위 — 묶음의 첫 칸(장비 · 드라이브 뿌리)."""
    return str(r.group[0])


def _seen_file(out_dir: Path) -> Path:
    return Path(out_dir) / "좌표검증_본곳.txt"


# 한 번만 다시 볼 LOT(사용자 요청 2026-12-06 '알아서 포함') — 첫 실행(2026-12-06)에서 옛 원재료 상한(같은 이유 조합
# 6폴더)이 전부 Z:(Kendall)로 채워져, 원재료가 하나도 안 담긴 채 '본 곳' 이 된 TB500 KLA 검사 목록 폴백 LOT.
# 본 곳 목록에 :data:`REVISIT_TAG` 줄이 없으면 훑기 맨 앞에서 다시 보고, 다섯 개를 다 보고 담았을 때만 그 줄을 남긴다.
REVISIT = (r"K:\2026-12-04\TB500.INT1608@6412", r"K:\2026-12-04\TB500.INT1616@6412",
           r"K:\2026-12-04\TB500.INT1592@6412", r"K:\2026-12-01\TB500.INT1563@6412",
           r"K:\2026-12-01\TB500.INT1571@6412")
REVISIT_TAG = "#다시봄 2026-12-06 TB500"


def _seen_lines(out_dir: Path) -> list[str]:
    try:
        return _seen_file(out_dir).read_text(encoding="utf-8").splitlines()
    except OSError:
        return []


def _revisit_due(out_dir: Path) -> list[str]:
    """아직 다시 보지 않은 :data:`REVISIT` — 표식 줄이 있으면 빈 목록."""
    return [] if REVISIT_TAG in _seen_lines(out_dir) else list(REVISIT)


def _load_seen(out_dir: Path, days: int) -> set:
    """앞선 실행에서 본 LOT — ``날짜\\t경로``.  :data:`DAYS` 보다 오래된 줄과 아직 다시 볼 LOT 은 뺀다."""
    cut = (datetime.now() - timedelta(days=days)).strftime("%Y-%m-%d")
    again = {p.casefold() for p in _revisit_due(out_dir)}
    out = set()
    for ln in _seen_lines(out_dir):
        day, _, path = ln.partition("\t")
        if path and day >= cut and path.casefold() not in again:
            out.add(path)
    return out


def _save_seen(out_dir: Path, new: list, days: int) -> None:
    today = datetime.now().strftime("%Y-%m-%d")
    due = _revisit_due(out_dir)
    keep = _load_seen(out_dir, days)
    lines = [ln for ln in _seen_lines(out_dir) if ln.partition("\t")[2] in keep]
    lines += [f"{today}\t{p}" for p in new if p not in keep]
    done = {p.casefold() for p in new}
    if not due or all(p.casefold() in done for p in due):      # 다섯 개를 다 보고 담았을 때만 — 아니면 다음에 또
        lines.insert(0, REVISIT_TAG)
    try:
        _seen_file(out_dir).write_text("\n".join(lines) + "\n", encoding="utf-8")
    except OSError:
        _LOG.warning("본 곳 목록을 쓰지 못했습니다", exc_info=True)


_CHECKS = {"camtek": check_camtek, "kla": check_kla, "conder": check_live_lot}


def sweep(out_dir: Path, *, bases=None, days: int = DAYS, minutes: float = MINUTES,
          max_zips: int = MAX_ZIPS, part_mb: float = PART_MB,
          progress: Callable[[int, int, str], None] = lambda d, t, m: None,
          stop: Callable[[], bool] = lambda: False, clock: Callable[[], float] = time.monotonic) -> tuple[list, list]:
    """드라이브를 훑어 이상만 zip 으로 — ``(zip 경로들, 요약 줄)``.  멈춤 · 시간 초과 · 예외에도 모은 데까지 쓴다."""
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    t0 = clock()
    budget = minutes * 60.0
    walk_end, pair_end = t0 + budget * 0.85, t0 + budget * 0.95
    cutoff = time.time() - days * 86400
    log = [f"수집 {datetime.now():%Y-%m-%d %H:%M} · 최근 {days}일 · {minutes:g}분 · zip 최대 {max_zips}개 × {part_mb:g} MB"]
    records: list[Record] = []
    checked: Counter = Counter()          # 종류별 점검 폴더 수
    code_n: Counter = Counter()           # 이유별 폴더 수(표에만 간 것 포함)
    per_root: dict = {}
    per_group: dict = defaultdict(Counter)   # (종류, 묶음) → 점검 폴더 수 · 이유별 수(세기만 하는 코드 포함)
    lots: dict = {}                       # LOT → 끝까지 점검했고 점검 실패가 없었나(본 곳에 남길지)
    index: dict = defaultdict(list)       # WaferID → [(종류, 묶음, 폴더)]
    ended = "끝까지"
    state = {"msg": "드라이브 찾는 중", "last": -1.0, "busy": True}

    def tick(msg=None):
        """진행 — 처음 단위를 찾기 전에는 움직이는 busy, 그 뒤는 지난 시간(로딩바 규칙: 0 에 멈춰 있지 않게)."""
        if msg:
            state["msg"] = msg
        el = clock() - t0
        text = f"{state['msg']} · 폴더 {sum(checked.values())} · 이상 {len(records)}"
        if state["busy"]:
            progress(0, 0, text)
        else:
            progress(int(min(el, budget)), int(budget), text)
        state["last"] = el

    def alive(limit=walk_end):
        if clock() - t0 - state["last"] >= 1.0:      # 큰 폴더를 훑는 동안에도 1초마다 알린다
            tick()
        return clock() < limit and not stop()

    try:
        tick("드라이브 찾는 중")
        roots = find_roots(drive_bases() if bases is None else bases, skip=(out_dir,), log=log.append)
        log.append(f"뿌리 {len(roots)}곳")
        for r in roots:
            log.append(f"  {r.kind:7s} {r.label} — {r.path}")
        seen = _load_seen(out_dir, days)

        def handle(r: Root, unit: Unit, st: Counter) -> None:
            st["lots"] += 1
            state["busy"] = False
            for wid, p in unit.wafers:
                index[str(wid).strip().upper()].append((unit.kind, unit.group, p))
            done = 0
            ok = True
            for f in unit.folders:
                if not alive():
                    break
                tick(f"{r.label} 점검 중")
                try:
                    codes, info = _CHECKS[unit.kind](f)
                except Exception:
                    codes, info = ["CHECK_ERROR"], {"error": traceback.format_exc(limit=2).strip()[-300:]}
                    ok = False
                done += 1
                checked[unit.kind] += 1
                st["folders"] += 1
                g = per_group[(unit.kind, unit.group)]
                g["folders"] += 1
                for c in codes:
                    code_n[c] += 1
                    g[c] += 1
                if not set(codes) <= COUNT_ONLY:
                    records.append(Record(unit.kind, unit.group, f, tuple(codes), info, unit.lot))
            lots[str(unit.lot)] = ok and done == len(unit.folders)

        # 한 번만 다시 볼 LOT 을 맨 앞에서(시간이 모자라 못 가는 일이 없게) — 찾은 KLA 뿌리 아래면 그 뿌리 이름으로 묶는다
        for path in _revisit_due(out_dir):
            lp = Path(path)
            if not alive() or not lp.is_dir():
                continue
            root = next((r for r in roots if r.kind == "kla"
                         and str(lp).casefold().startswith(str(r.path).casefold())),
                        Root("kla", lp.parent.parent, f"KLA {lp.anchor or lp.parent.parent}"))
            st = per_root.setdefault(root.label + f" ({root.kind})", Counter())
            try:
                unit = _kla_unit(root, lp, st)
            except Exception:
                log.append(f"다시 보기 실패 {lp}: {traceback.format_exc(limit=1).strip()}")
                continue
            if unit is not None:
                log.append(f"다시 봄 {lp}")
                seen.add(str(lp))                    # 아래 뿌리 훑기가 같은 LOT 을 또 보지 않게
                handle(root, unit, st)
        gens = []
        for r in roots:
            st = per_root.setdefault(r.label + f" ({r.kind})", Counter())
            gens.append((r, _UNITS[r.kind](r, cutoff, seen, st, alive), st))
        while gens and alive():
            for item in list(gens):
                if not alive():
                    break
                r, gen, st = item
                try:
                    unit = next(gen)
                except StopIteration:
                    gens.remove(item)
                    continue
                except Exception:
                    st["error"] += 1
                    log.append(f"훑기 실패 {r.path}: {traceback.format_exc(limit=1).strip()}")
                    gens.remove(item)
                    continue
                handle(r, unit, st)
        if stop():
            ended = "멈춤"
        elif clock() >= walk_end:
            ended = "시간(찾기)"
        # 같은 웨이퍼 짝 — KLA↔Camtek 먼저, 그다음 서로 다른 장비의 Camtek
        cands = []
        for wid, items in index.items():
            if len(items) < 2 or len(wid) < 6:
                continue
            for i in range(len(items)):
                for j in range(i + 1, len(items)):
                    (k1, g1, p1), (k2, g2, p2) = items[i], items[j]
                    if p1 == p2 or "conder" in (k1, k2):
                        continue
                    pri = 0 if k1 != k2 else (1 if g1[0] != g2[0] else 2)
                    cands.append((pri, wid, (k1, g1, p1), (k2, g2, p2)))
        cands.sort(key=lambda t: t[0])
        done_groups, n_pair = set(), 0
        for _pri, wid, (k1, g1, p1), (k2, g2, p2) in cands:
            if n_pair >= MAX_PAIRS or not alive(pair_end):
                break
            key = (g1, g2)
            if key in done_groups:
                continue
            done_groups.add(key)
            n_pair += 1
            tick(f"같은 웨이퍼 짝 {n_pair}")
            try:
                codes, info = check_pair(p1, p2)
            except Exception:
                codes, info = ["CHECK_ERROR"], {"error": traceback.format_exc(limit=2).strip()[-300:]}
            info["wafer_id"] = wid
            checked["pair"] += 1
            for c in codes:
                code_n[c] += 1
            if not set(codes) <= COUNT_ONLY:
                records.append(Record("pair", (g1, g2), p1, tuple(codes), info, other=p2))
        log.append(f"짝 후보 {len(cands)} · 점검 {n_pair}")
        if stop() and ended == "끝까지":
            ended = "멈춤"
    except Exception:
        ended = "예외"
        log.append("예외로 멈춤 — 모은 데까지 씁니다\n" + traceback.format_exc())
        _LOG.exception("좌표 검증 훑기 실패")
    summary = [f"끝: {ended} · {(clock() - t0) / 60:.0f}분",
               f"점검 폴더 Camtek {checked['camtek']} · KLA {checked['kla']} · Conder LOT {checked['conder']} · "
               f"같은 웨이퍼 짝 {checked['pair']}",
               f"이상 {len(records)}건 — " + ", ".join(f"{c} {n}" for c, n in code_n.most_common(8)
                                                     if c not in COUNT_ONLY),
               "세기만: " + ", ".join(f"{c} {code_n[c]}" for c in sorted(COUNT_ONLY) if code_n[c])]
    progress(int(budget), int(budget), "zip 쓰는 중")
    zips, skipped, covered = write_zips(out_dir, records, summary, log, per_root, code_n, per_group,
                                        max_zips=max_zips, part_mb=part_mb)
    # 본 곳 — 끝까지 점검했고 실패가 없고, 원재료를 담기로 고른 폴더가 zip 이 차서 빠지지 않은 LOT 만(다음엔 다시 본다)
    # + 그 (이유, 뿌리) 에서 원재료를 하나도 못 담은 LOT — 첫 실행에서 TB500(K:) 가 상한에 밀려 원재료 없이 '본 곳' 이 됐다
    blocked = {str(r.lot) for r in records if r.lot is not None
               and (str(r.path) in skipped or (r.codes, _lane(r)) not in covered)}
    try:
        _save_seen(out_dir, [lot for lot, ok in lots.items() if ok and lot not in blocked], days)
    except Exception:
        _LOG.warning("본 곳 목록 저장 실패", exc_info=True)
    return zips, summary


# ---------------------------------------------------------------------------
# 6) zip — 표 · 보고는 늘, 원재료는 드문 이유부터 묶음 · 이유마다 2폴더
# ---------------------------------------------------------------------------
_KEEP_ALWAYS = {n.casefold() for n in (
    "Params_WaferInfo.ini", "ProductInfo.ini", "Wafer2Table.ini", "Recipe.ini", "MultiRecipe.ini",
    "WaferInfo.ini", "DieLut.dat", "ColorImageGrabingInfo.ini", "s_DieLocation.dat.md",
    "s_DieLocation.dat", "WaferMapRecipe.ini", "ScanResultImageList.txt")}
_KEEP_EXT = {".ini", ".txt", ".md", ".xml", ".csv", ".001", ".dat", ".lot", ".cfg"}
_SMALL = 100 * 1024
_UP_NAMES = ("Recipe.ini", "MultiRecipe.ini", "ProductInfo.ini", "WaferInfo.ini", "Params_WaferInfo.ini")


def _tsv(cols, rows) -> str:
    def cell(v):
        return "" if v is None else str(v).replace("\t", " ").replace("\n", " ")
    return "\t".join(cols) + "\n" + "".join("\t".join(cell(r.get(c)) for c in cols) + "\n" for r in rows)


def _folder_files(src: Path, *, kla: bool) -> tuple[list, list, list]:
    """``([(경로, 이름, 크기)], 사진 이름, 폴더 목록 줄)`` — 사진은 이름만."""
    files, photos, listing = [], [], []
    for e in _files(src, 20000):
        n, s = e.name, Path(e.name).suffix.lower()
        try:
            size = e.stat().st_size
        except OSError:
            continue
        if s in _IMAGE_EXT:
            photos.append(n)
            continue
        listing.append(f"{size}\t{n}")
        if n.casefold() in ("thumbs.db",) or s == ".zip" or size > _FILE_MB * 2 ** 20:
            continue
        if n.casefold() in _KEEP_ALWAYS or (kla and (s in ("", ".001"))) or (s in _KEEP_EXT and size <= _SMALL):
            files.append((Path(e.path), n, size))
    return files, photos, listing


def write_zips(out_dir: Path, records: list, summary: list, log: list, per_root: dict, code_n: Counter,
               per_group: dict, *, max_zips: int = MAX_ZIPS, part_mb: float = PART_MB) -> tuple[list, set]:
    """``(zip 경로들, zip 이 차서 원재료를 못 담은 폴더 경로, 원재료를 담은 (이유, 뿌리))``."""
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    limit = part_mb * 2 ** 20
    paths = [Path(out_dir) / f"좌표검증_드라이브_{stamp}.zip"]
    z = zipfile.ZipFile(paths[0], "w", zipfile.ZIP_DEFLATED)
    full = False

    def room(size: int) -> bool:
        """``size`` 를 더 담을 자리가 있나 — 없으면 다음 zip 으로, 4개를 다 쓰면 거짓."""
        nonlocal z, full
        if full:
            return False
        if z.namelist() and z.fp.tell() + size > limit:
            if len(paths) >= max_zips:
                full = True
                return False
            z.close()
            paths.append(Path(out_dir) / f"좌표검증_드라이브_{stamp}_{len(paths) + 1}.zip")
            z = zipfile.ZipFile(paths[-1], "w", zipfile.ZIP_DEFLATED)
        return True

    def text(arc: str, body: str) -> bool:
        data = body.encode("utf-8")
        if not room(len(data) + 512):
            return False
        z.writestr(arc, data)
        return True

    # 원재료를 담을 예: 같은 (종류, 묶음, 이유) 마다 PER_SIGNATURE 개, 드문 이유부터
    by_sig: dict = defaultdict(list)
    for r in records:
        by_sig[(r.kind, r.group, r.codes)].append(r)
    rarity = {sig: min((code_n[c] for c in sig[2] if c not in COUNT_ONLY), default=0) for sig in by_sig}
    # 같은 이유 조합 안에서는 뿌리(장비 · 드라이브)를 번갈아, 묶음마다 1폴더씩 먼저 — 첫 실행에서 KLA 목록 폴백 6폴더가
    # 전부 Z:(Kendall)에서 채워져 K:(TB500) 원본이 하나도 담기지 않았다(2026-12-06 드라이브 점검).
    by_codes: dict = defaultdict(list)
    for sig in by_sig:
        by_codes[sig[2]].append(sig)
    picks = []
    for codes in sorted(by_codes, key=lambda c: (min(rarity[s] for s in by_codes[c]), c)):
        lanes: dict = defaultdict(list)
        for sig in sorted(by_codes[codes]):
            lanes[str(sig[1][0])].append(sig)          # = _lane(record)
        chosen: list = []
        for k in range(PER_SIGNATURE):
            for i in range(max(len(v) for v in lanes.values())):
                for lane in lanes.values():
                    if i < len(lane) and k < len(by_sig[lane[i]]):
                        chosen.append(by_sig[lane[i]][k])
        picks += chosen[:PER_CODES]
    rows = []
    for i, r in enumerate(records):
        rows.append({"no": i, "kind": r.kind, "group": " / ".join(map(str, r.group)), "codes": " ".join(r.codes),
                     "path": str(r.path), "other": str(r.other or ""), "lot": str(r.lot or ""),
                     "info": "; ".join(f"{k}={v}" for k, v in r.info.items())})
    root_rows = [{"root": k, **{c: v for c, v in st.items()}} for k, st in per_root.items()]
    root_cols = ["root"] + sorted({c for st in per_root.values() for c in st})
    skipped = []
    head = ["# 좌표 규칙이 갈리는 자료 — 이상표.tsv 에 전부, 원재료는 같은 (묶음, 이유) 마다 "
            f"{PER_SIGNATURE}폴더 · 같은 이유 조합 전체 {PER_CODES}폴더까지 드문 이유부터.",
            f"# 세기만 하는 코드({', '.join(sorted(COUNT_ONLY))})뿐인 폴더는 표에 없고 묶음별.tsv 에 개수만 있다.",
            *summary, "",
            "## 이유 코드(이상 폴더 수)"] + [f"{c}\t{code_n[c]}\t{REASONS.get(c, '')}" for c in sorted(code_n)]
    text("이상표.tsv", _tsv(["no", "kind", "codes", "group", "path", "other", "lot", "info"], rows))
    text("뿌리별.tsv", _tsv(root_cols, root_rows))
    gcols = sorted({c for g in per_group.values() for c in g} - {"folders"})
    text("묶음별.tsv", _tsv(["kind", "group", "folders", *gcols],
                           [{"kind": k, "group": " / ".join(map(str, g)), **cnt} for (k, g), cnt in per_group.items()]))
    done_dirs: set = set()
    covered: set = set()
    for n, r in enumerate(picks):
        if full:
            skipped.append(str(r.path))
            continue
        arc0 = f"{n:03d}_{r.kind}_{r.path.name}"[:80]
        text(f"{arc0}/이유.txt", f"{r.path}\n{r.other or ''}\n{' '.join(r.codes)}\n"
             + "\n".join(f"{k}\t{v}" for k, v in r.info.items()))
        for j, src in enumerate(p for p in (r.path, r.other) if p is not None):
            if src in done_dirs:
                continue
            done_dirs.add(src)
            arc = f"{arc0}/{'ab'[j]}_{src.name}"[:120]
            kla = r.kind == "kla" or (r.kind == "pair" and not (src / "ColorImageGrabingInfo.ini").exists())
            if r.kind == "conder":
                _add_conder(src, arc, room, text, z_get=lambda: z)
                continue
            files, photos, listing = _folder_files(src, kla=kla)
            text(f"{arc}/경로.txt", str(src))
            for p, name, size in files:
                if not room(size + 512):
                    break
                try:
                    z.write(p, f"{arc}/{name}")
                except OSError:
                    continue
            if photos:
                text(f"{arc}/사진목록.txt", "# 사진 파일명(사진 자체는 담지 않음)\n" + "\n".join(photos) + "\n")
            if listing:
                text(f"{arc}/폴더목록.txt", "# 크기(바이트)\t이름 — 사진 제외\n" + "\n".join(listing) + "\n")
            for up in (src.parent, src.parent.parent):       # 레시피 · 제품 설정은 LOT · Setup 폴더에도 있다
                for name in _UP_NAMES:
                    q = up / name
                    try:
                        if q.is_file() and q.stat().st_size <= _FILE_MB * 2 ** 20 and room(q.stat().st_size + 512):
                            z.write(q, f"{arc}/_위/{up.name}/{name}")
                    except OSError:
                        continue
        if full:                                          # 담는 도중에 찼다 — 이 폴더도 덜 담겼다(다음 실행에서 다시 본다)
            skipped.append(str(r.path))
        else:
            covered.add((r.codes, _lane(r)))
    if skipped:
        head += ["", f"## zip {max_zips}개가 차서 원재료를 못 담은 폴더 {len(skipped)}개(표에는 있음)", *skipped[:200]]
    body = "\n".join(head + ["", "## 진행 기록", *log]) + "\n"
    z.writestr("보고.txt", body)                          # 보고는 자리와 상관없이 마지막 zip 에 꼭 넣는다
    z.close()
    if len(paths) > 1:                                    # 첫 zip 에도 같은 보고(어느 것을 먼저 열어도 보이게)
        with zipfile.ZipFile(paths[0], "a", zipfile.ZIP_DEFLATED) as z0:
            if "보고.txt" not in z0.namelist():
                z0.writestr("보고.txt", body)
    return [str(p) for p in paths], set(skipped), covered


def _add_conder(lot: Path, arc: str, room, text, z_get) -> None:
    """Conder LOT — 맵 txt(작은 것) + 슬롯마다 사진 이름."""
    text(f"{arc}/경로.txt", str(lot))
    for e in _files(lot, 2000)[:60]:
        if e.name.lower().endswith(".txt"):
            try:
                size = e.stat().st_size
            except OSError:
                continue
            if size <= 2 * 2 ** 20 and room(size + 512):
                try:
                    z_get().write(e.path, f"{arc}/{e.name}")
                except OSError:
                    continue
    for name, slot, _t in _subdirs(lot, 200):
        names = [e.name for e in _files(slot, 5000) if Path(e.name).suffix.lower() in _IMAGE_EXT]
        if names:
            text(f"{arc}/{name}/사진목록.txt", "# 사진 파일명(사진 자체는 담지 않음)\n" + "\n".join(names) + "\n")


class VerifySweepWorker(QThread):
    """:func:`sweep` 을 백그라운드에서 — 진행은 ``progress(지난 초, 전체 초, 문구)``.  멈추면 모은 데까지 저장한다."""

    progress = pyqtSignal(int, int, str)
    done = pyqtSignal(list, list)            # (zip 경로들, 요약 줄)
    failed = pyqtSignal(str)

    def __init__(self, out_dir: Path, parent: Optional[QObject] = None) -> None:
        super().__init__(parent)
        self._out = Path(out_dir)

    def run(self) -> None:  # type: ignore[override]
        try:
            zips, summ = sweep(self._out, progress=self.progress.emit, stop=self.isInterruptionRequested)
            self.done.emit(zips, summ)
        except Exception as e:
            _LOG.exception("좌표 검증 훑기 실패")
            self.failed.emit(repr(e))
