"""이전 결과 엑셀 → 기준 폴더.

앱이 저장한 엑셀(매칭 결과 · Defect 추출)에서 **기준 쪽** 사진과 좌표를 꺼내
``<캐시>/excel_ref/<해시>/<슬롯>/<파일명>`` 폴더로 푼다.  이 폴더를 기준 폴더로 쓰면
스캔 · 선별 · 매칭이 폴더와 똑같이 돈다.  좌표는 루트의 사이드카(``coords.excel_ref``)가 준다.

엑셀에 남는 것 (``workers/exporter.py``):
  · B열 = 슬롯명(+ 아래 줄 ``(#N)`` · KLA 하위폴더명)
  · 기준 사진 = C열 그림(축소본) — 사진 칸의 셀 글자 또는 옆 '정보' 칸 = 파일명 + 계측 + 좌표 줄
  · 짝 없는 줄의 정보 칸은 그 위에 ``매치 없음`` · ``기준 사진`` 두 줄이 더 있다(2026-12-31부터) → 건너뛴다
  · 원본 경로 · 원본 해상도 · 레시피 화면 번호 시프트는 남지 않는다.

⚠ ``col / row`` 줄은 **화면 번호(시프트 적용)** 다.  화면 번호와 실제 die 번호가 다른 사진(레시피 화면 시프트 ·
LOT 맵 시프트)은 그 밑에 ``맵 번호 col / row`` 줄이 함께 적혀 있어 그 값을 ``col``/``row`` 로 쓴다(L1, 2026-12-06).
그 줄이 없는 옛 엑셀은 화면 번호를 그대로 쓴다(시프트 0 으로 간주) — QORVO (1, 2) 처럼 ±1 을 넘는 시프트는
±1 이웃 게이트도 받지 못하므로(엑셀 기준 ↔ Conder 55/55 매칭 0, 관측) 새로 저장한 엑셀을 쓴다.
"""

from __future__ import annotations

import hashlib
import json
import re
import shutil
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Optional

from .. import i18n
from ..config import CONFIG, TIFF_EXTENSIONS
from ..coords.excel_ref import NUMBER_WARN_NO_GRID, SIDECAR_NAME, photo_key

__all__ = ["ExcelRef", "load_excel_ref", "parse_coord_lines", "ExcelRefError",
           "ExcelRefNeedsSheets"]

# 엑셀 칸 이름에 확장자가 이미 붙었는가 — 앱 사진 목록 + TIFF(다른 도구가 TIFF 이름을 적는다).
_IMG_SUFFIXES = {*CONFIG.image_extensions, *TIFF_EXTENSIONS}
_SKIP_SHEETS = (i18n.KO.WAFER_MAP_SHEET, i18n.KO.SLOT_MISMATCH_SHEET,
                i18n.KO.MULTI_VAL_SUMMARY_SHEET)
_FIRST_DATA_ROW = 3
_PHOTO_COL = 2                 # C (0-based) — 기준 사진 열
_NUM = r"(-?\d+(?:\.\d+)?)"
# 줄 모양은 ko.py 의 *_FMT 와 같다(test_excel_ref 가 서로 맞는지 확인한다).
_RE_COLROW = re.compile(rf"^col\s+(-?\d+)\s*/\s*row\s+(-?\d+)\s*$")
_RE_MAP_COLROW = re.compile(r"^맵 번호 col\s+(-?\d+)\s*/\s*row\s+(-?\d+)\s*$")
_RE_XY = re.compile(rf"^x\s+{_NUM}\s*/\s*y\s+{_NUM}\s*㎛\s*$")
_RE_ABS = re.compile(rf"^wafer\s+x\s+{_NUM}\s*/\s*y\s+{_NUM}\s*㎛\s*$")
_RE_NATIVE = re.compile(rf"^KLA원본\s+x\s+{_NUM}\s*/\s*y\s+{_NUM}\s*㎛\s*$")
_BAD_CHARS = re.compile(r'[<>:"/\\|?*\x00-\x1f]')


class ExcelRefError(Exception):
    """엑셀을 기준으로 쓸 수 없을 때(사유가 사용자에게 그대로 보인다)."""


class ExcelRefNeedsSheets(ExcelRefError):
    """시트마다 같은 슬롯 이름에 **서로 다른** 사진이 있다 — 어느 시트를 쓸지 사용자가 고른다.

    여러 LOT 를 담은 Defect 추출 엑셀이 이렇다: LOT 는 시트 이름에만 있고 B열 슬롯명은
    LOT 접두를 뺀다(`exporter._write_slot_cell`).  그대로 합치면 다른 LOT 의 같은 이름 슬롯이
    한 웨이퍼로 섞여 엉뚱한 웨이퍼와 매칭된다.  ``sheets`` 는 ``[(시트 이름, 사진 수)]``."""

    def __init__(self, sheets: list) -> None:
        super().__init__(i18n.KO.EXCEL_REF_PICK_SHEETS_HINT)
        self.sheets = list(sheets)


def _sheets_conflict(per_sheet: dict) -> bool:
    """``{시트: {슬롯: {파일명}}}`` → 같은 슬롯을 두 시트가 **서로 다른 사진으로** 가지는가.

    한쪽이 다른 쪽에 포함되면(매칭 결과의 요약 시트 ⊂ 전체 시트) 충돌이 아니다 —
    같은 사진을 두 번 적은 것이라 지금처럼 한 번만 풀면 된다."""
    titles = list(per_sheet)
    for i, a in enumerate(titles):
        for b in titles[i + 1:]:
            for slot in per_sheet[a].keys() & per_sheet[b].keys():
                na, nb = per_sheet[a][slot], per_sheet[b][slot]
                if na - nb and nb - na:
                    return True
    return False


@dataclass
class ExcelRef:
    root: Path                 # 풀어 둔 기준 폴더
    machine: str               # 머리의 기준 호기(없으면 "")
    photos: int = 0
    slots: int = 0
    with_coord: int = 0
    skipped: int = 0           # 같은 슬롯·파일명이 겹쳐 건너뛴 그림
    slot_names: list = field(default_factory=list)


def parse_coord_lines(lines) -> Optional[dict]:
    """셀 글자의 줄들 → ``{col,row,x,y,source[,native_x,native_y,col_shift,row_shift,number_warn]}`` 또는 None.

    · ``col / row`` + ``x / y``  → Camtek 의 die 내부 좌표(``camtek_live``: 절대좌표로
      되돌릴 수 없는 소스라 절대좌표 폴더와 섞이면 매칭하지 않고 경고한다)
    · + ``KLA원본`` 줄 → ``kla``
    · ``wafer x / y`` 만 → 절대 wafer 좌표(``camtek_abs``, col/row 는 0)
    · ``맵 번호`` 줄이 있으면 col/row 는 그 번호이고, 화면 번호와의 차이를 ``col_shift``·``row_shift`` 로 남긴다
    · ``⚠`` 번호 경고 줄은 문구가 같은 ``number_warn`` 으로 되살린다 — 엑셀에 없는 것은 만들지 않는다
    """
    from ..coords.single_info import _NUMBER_WARN_TEXT
    warns = {i18n.KO.DEFECT_NUMBER_WARN_FMT.format(text=getattr(i18n.KO, name)): code
             for code, name in _NUMBER_WARN_TEXT.items()}
    warn = ""
    col = row = x = y = ax = ay = nx = ny = mc = mr = None
    no_grid = False
    for raw in lines:
        s = raw.strip()
        if s in warns:
            warn = warns[s]
        elif s == i18n.KO.DEFECT_COL_UNKNOWN_FMT:
            no_grid = True
        elif (m := _RE_COLROW.match(s)):
            col, row = int(m.group(1)), int(m.group(2))
        elif (m := _RE_MAP_COLROW.match(s)):           # 실제 die 번호 — 있으면 화면 번호 대신(L1)
            mc, mr = int(m.group(1)), int(m.group(2))
        elif (m := _RE_NATIVE.match(s)):
            nx, ny = float(m.group(1)), float(m.group(2))
        elif (m := _RE_ABS.match(s)):
            ax, ay = float(m.group(1)), float(m.group(2))
        elif (m := _RE_XY.match(s)):
            x, y = float(m.group(1)), float(m.group(2))
    dc = dr = 0
    if mc is not None:
        if col is not None:
            dc, dr = col - mc, row - mr
        col, row = mc, mr
    if col is not None and x is not None:
        rec = {"col": col, "row": row, "x": x, "y": y,
               "source": "kla" if nx is not None else "camtek_live"}
        if nx is not None:
            rec["native_x"], rec["native_y"] = nx, ny
        if (dc, dr) != (0, 0):
            rec["col_shift"], rec["row_shift"] = dc, dr
        if warn:
            rec["number_warn"] = warn
        return rec
    if ax is not None:
        rec = {"col": 0, "row": 0, "x": ax, "y": ay, "source": "camtek_abs"}
        if no_grid:
            rec["number_warn"] = NUMBER_WARN_NO_GRID
        return rec
    return None


def machine_input(label: str) -> str:
    """엑셀 머리의 호기 라벨 → 설정 화면 호기 입력값(``AOI-17`` → ``17``, ``AOI(K-2)`` → ``K-2``).

    exporter 의 ``_machine_label`` 의 거꾸로다.  입력란에는 짧은 번호로 넣는다(예전 엑셀의 ``AOI(AOI-17)`` 도 ``AOI-17`` 로 풀린다)."""
    s = (label or "").strip()
    if (m := re.fullmatch(r"AOI-(\d+)", s)):
        return m.group(1)
    if (m := re.fullmatch(r"AOI\((.*)\)", s)):
        return m.group(1)
    return s


def _text(v) -> str:
    return "" if v is None else str(v)


_RE_SLOT_NO = re.compile(r"^\(#(\d+)\)$")


def _slot_no_of(cell_text: str) -> Optional[str]:
    """B열의 둘째 줄 ``(#6)`` → ``"6"``(카세트 슬롯 번호)."""
    for line in cell_text.replace("\r", "").split("\n")[1:]:
        if (m := _RE_SLOT_NO.match(line.strip())):
            return m.group(1)
    return None


def _slot_of(cell_text: str) -> str:
    """B열 → 슬롯명.  첫 줄이 슬롯명이고 아래 ``(#N)`` · KLA 하위폴더명은 버린다."""
    first = cell_text.replace("\r", "").split("\n", 1)[0].strip()
    return _BAD_CHARS.sub("_", first).strip(" .") or "slot"


def _cell_lines(v) -> list[str]:
    """사진 · 정보 칸의 글자 → 빈 줄을 뺀 줄들(첫 줄 = 파일 이름).

    짝 없는 줄의 머리(``매치 없음`` · ``기준 사진``)는 뺀다.  낱말이 아니라 둘째 줄로 알아본다 —
    첫 줄의 낱말이 늘어도 파일 이름으로 읽지 않게."""
    lines = [s for s in _text(v).replace("\r", "").split("\n") if s.strip()]
    if len(lines) > 1 and lines[1].strip() in (i18n.KO.EXCEL_INFO_OF_REF,
                                               i18n.KO.EXCEL_INFO_OF_VAL):
        return lines[2:]
    return lines


def _photo_cols(ws) -> list[tuple[int, Optional[int]]]:
    """[(사진 열, 정보 열 또는 None)] (0-based).  2행 머리가 '정보' 인 열의 왼쪽이 사진 열.
    없으면 C 하나(매칭 요약 · 미매칭 · 한 시트 추출)."""
    info_cols = [c.column - 1 for c in ws[2]
                 if _text(c.value).strip() == i18n.KO.EXTRACT_INFO_HEADER]
    if not info_cols:
        return [(_PHOTO_COL, None)]
    return [(c - 1, c) for c in info_cols if c >= 1]


def _cache_dir(xlsx: Path, sheets: Optional[list] = None) -> Path:
    from .paths import cache_root
    st = xlsx.stat()
    pick = "\x1f".join(sorted(sheets)) if sheets else "*"
    key = hashlib.sha1(
        f"v5|{xlsx.resolve()}|{st.st_mtime_ns}|{st.st_size}|{pick}".encode()).hexdigest()[:16]
    return cache_root() / "excel_ref" / key


def load_excel_ref(xlsx, progress: Optional[Callable] = None,
                   sheets: Optional[list] = None) -> ExcelRef:
    """엑셀을 기준 폴더로 푼다(같은 파일이 안 바뀌었으면 풀어 둔 것을 재사용).

    ``progress(done, total)`` — 그림을 풀 때마다 부른다.  백그라운드 스레드에서 부를 것.
    ``sheets`` — 이 시트들만 쓴다.  주지 않았는데 시트끼리 슬롯이 엇갈리면
    :class:`ExcelRefNeedsSheets` 를 던진다(여러 LOT 추출 엑셀)."""
    from openpyxl import load_workbook

    xlsx = Path(xlsx)
    if not xlsx.is_file():
        raise ExcelRefError(i18n.KO.EXCEL_REF_ERR_NOFILE)
    root = _cache_dir(xlsx, sheets)
    meta = root / ".meta.json"
    if meta.is_file():                         # 이미 푼 적이 있다
        try:
            d = json.loads(meta.read_text(encoding="utf-8"))
            return ExcelRef(root=root, **d)
        except (OSError, ValueError, TypeError):
            pass

    try:
        wb = load_workbook(xlsx)
    except Exception as e:                     # 깨진 파일 · 비밀번호 등
        raise ExcelRefError(i18n.KO.EXCEL_REF_ERR_OPEN) from e

    tmp = root.with_name(root.name + ".part")
    shutil.rmtree(tmp, ignore_errors=True)
    tmp.mkdir(parents=True)
    sidecar: dict = {}
    slot_info: dict = {}                       # 슬롯 → {"no": 카세트 번호, "kla": 좌표가 KLA 인가}
    seen: set = set()
    slots: set = set()
    machine = ""
    skipped = 0
    jobs = []                                  # (ws, image, row, photo_col, info_col)
    anchors: dict = {}                         # 시트 → 그림이 놓인 (행, 열) 집합
    for ws in wb.worksheets:
        if ws.title.startswith(_SKIP_SHEETS):
            continue
        if sheets and ws.title not in sheets:
            continue
        cols = dict(_photo_cols(ws))
        anchors[ws.title] = set()
        for img in getattr(ws, "_images", []):
            try:
                anchors[ws.title].add((img.anchor._from.row + 1, img.anchor._from.col))
            except AttributeError:
                pass
        for img in getattr(ws, "_images", []):
            try:
                a = img.anchor._from
                r, c = a.row + 1, a.col          # r: 1-based 행, c: 0-based 열
            except AttributeError:
                continue
            if r >= _FIRST_DATA_ROW and c in cols and \
                    isinstance(ws.cell(row=r, column=1).value, int):
                jobs.append((ws, img, r, c, cols[c]))
        if not machine:
            machine = _text(ws.cell(row=2, column=_PHOTO_COL + 1).value).strip()
    items = []                                 # (ws, image, row, slot, name, coord)
    per_sheet: dict = {}                       # 시트 → 슬롯 → {파일명}
    for n, (ws, img, r, c, info_c) in enumerate(jobs, start=1):
        slot = _slot_of(_text(ws.cell(row=r, column=2).value))
        lines = _cell_lines(ws.cell(row=r, column=c + 1).value)
        coord = parse_coord_lines(lines[1:])
        if info_c is None and not lines and (r, c + 1) not in anchors[ws.title]:
            info_c = c + 1                               # 미매칭 행: 사진 옆 칸이 정보다
        if coord is None and info_c is not None:         # 추출 · 미매칭: 옆 '정보' 칸
            lines = _cell_lines(ws.cell(row=r, column=info_c + 1).value)
            coord = parse_coord_lines(lines[1:])
        name = _BAD_CHARS.sub("_", lines[0].strip()) if lines else ""
        if not name:
            name = f"사진_{n:04d}"
        if Path(name).suffix.lower() not in _IMG_SUFFIXES:
            name += ".jpg"
        items.append((ws, img, r, slot, name, coord))
        per_sheet.setdefault(ws.title, {}).setdefault(slot, set()).add(name.lower())
    if not sheets and _sheets_conflict(per_sheet):
        shutil.rmtree(tmp, ignore_errors=True)
        counts: dict = {}
        for ws, *_rest in items:
            counts[ws.title] = counts.get(ws.title, 0) + 1
        raise ExcelRefNeedsSheets(list(counts.items()))
    total = len(items)
    for n, (ws, img, r, slot, name, coord) in enumerate(items, start=1):
        if progress:
            progress(n, total)
        key = (slot, name.lower())
        if key in seen:                                  # 요약 · 미매칭 시트에 겹친 행
            skipped += 1
            continue
        seen.add(key)
        try:
            data = img._data()
        except Exception:
            skipped += 1
            continue
        d = tmp / slot
        d.mkdir(exist_ok=True)
        (d / name).write_bytes(data)
        slots.add(slot)
        si = slot_info.setdefault(slot, {"no": None, "kla": False})
        si["no"] = si["no"] or _slot_no_of(_text(ws.cell(row=r, column=2).value))
        if coord is not None:
            sidecar[photo_key(slot, Path(name).stem)] = coord
            si["kla"] = si["kla"] or coord["source"] == "kla"

    if not seen:
        shutil.rmtree(tmp, ignore_errors=True)
        raise ExcelRefError(i18n.KO.EXCEL_REF_ERR_NOPHOTO)
    (tmp / SIDECAR_NAME).write_text(
        json.dumps({"version": 2, "photos": sidecar, "slots": slot_info}, ensure_ascii=False),
        encoding="utf-8")
    info = {"machine": machine_input(machine), "photos": len(seen), "slots": len(slots),
            "with_coord": len(sidecar), "skipped": skipped,
            "slot_names": sorted(slots)}
    (tmp / ".meta.json").write_text(json.dumps(info, ensure_ascii=False),
                                    encoding="utf-8")
    shutil.rmtree(root, ignore_errors=True)
    tmp.rename(root)
    return ExcelRef(root=root, **info)
