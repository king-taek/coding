"""Defect 타임머신 엑셀 — 담은 결함을 Step 순서대로 한 시트(사진 대조)에 사진으로 적는다.

Defect Tracking 의 '사진 대조' 시트와 같은 꼴(사용자 결정 2026-12-17 '담은 결함만 · 거리 안 적음'):
열 = Step(★ 기준은 남색 머리), 결함 하나 = 5줄(``No k`` · 사진 · 상태 · 파일명 링크 · 빈 줄).
A 열에는 웨이퍼 · die · 좌표를 적는다.  상태는 기준 · 매칭 · 고른 후보 · 짝 없음(회색)이고 거리는 적지 않는다.
못 본 Step 은 '짝 없음' 이 아니라 폴더 없음 · 좌표 없음 · 못 읽음 · 읽지 않음(회색)이다.

화면과 무관한 데이터(:class:`Sheet`)만 받는다 — 계산은 화면이 이미 끝냈다.  진행은 ``signals.progress`` 로
(CLAUDE.md 로딩 계약), 저장 전 :meth:`stop` 이면 파일을 쓰지 않는다.
"""
from __future__ import annotations

import io
import logging
import threading
from dataclasses import dataclass, field
from pathlib import Path
from typing import List, Optional, Tuple

from PyQt6.QtCore import QThread

from .. import i18n
from ..utils import image_io
from .exporter import ExporterSignals, fit_print_width, save_xlsx_atomic

_LOG = logging.getLogger("aoi.time_machine")
_KO = i18n.KO

HEAD_BASE = "1F4E79"
HEAD_OTHER = "404040"
GREY = "808080"
LINE = "BFBFBF"
LINK = "0563C1"
PHOTO_ROW_PT = 120          # 사진 줄 높이(pt)
PHOTO_PX = (168, 156)       # 사진 칸에 맞춘 긴 변(px) — 열 폭 24 · 줄 높이 120 에 든다
ROW_PT = 16                 # 높이를 정하지 않은 줄(기본 15 pt 남짓) — 쪽 나누기 계산에만 쓴다
COL_W = 24
CORNER_W = 16
CORNER_WARN_W = 26          # ⚠ 번호 줄이 있으면 A 열을 넓혀 사진 줄 높이 안에 다 보이게
BLOCK = 5                   # 결함 하나가 차지하는 줄 수


@dataclass(frozen=True)
class Cell:
    photo: Optional[Path]
    status: str                             # TM_EXCEL_ST_* 또는 TM_MISS_*(못 본 까닭) 중 하나


@dataclass(frozen=True)
class Row:
    wafer: str
    col: Optional[int]
    row: Optional[int]
    x: Optional[float]
    y: Optional[float]
    cells: Tuple[Cell, ...]
    warn: str = ""                          # 번호가 확실하지 않을 때의 ⚠ 한 줄


@dataclass
class Sheet:
    title: str
    heads: List[Tuple[str, bool]]           # (Step 이름, 기준인가)
    rows: List[Row] = field(default_factory=list)
    bases: Tuple[Path, ...] = ()            # 줄마다의 기준 사진 — 저장이 끝난 것을 화면이 센다


def _corner_text(r: Row) -> str:
    lines = [r.wafer]
    if r.col is not None and r.row is not None:
        lines.append(f"die ({r.col}, {r.row})")
    if r.warn:
        lines.append(r.warn)
    if r.x is not None and r.y is not None:
        lines.append(f"x {r.x:.0f} · y {r.y:.0f}")
    return "\n".join(lines)


def _thumb_png(path: Path) -> Optional[bytes]:
    try:
        img = image_io._open(path, draft_long_edge=max(PHOTO_PX) * 2)
        img = image_io._to_rgb(img)
        img.thumbnail(PHOTO_PX)
        buf = io.BytesIO()
        img.save(buf, "PNG")
        return buf.getvalue()
    except Exception:
        _LOG.warning("타임머신 엑셀 사진 읽기 실패: %s", path, exc_info=True)
        return None


def write_sheet(sheet: Sheet, dst: Path, progress=None, stop=None) -> Path:
    """``sheet`` 를 ``dst`` 에 쓴다(Qt 없이 테스트된다).  ``progress(done, total, 메시지)``."""
    from openpyxl import Workbook
    from openpyxl.drawing.image import Image as XLImage
    from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
    from openpyxl.utils import get_column_letter
    from openpyxl.worksheet.pagebreak import Break

    wb = Workbook()
    ws = wb.active
    ws.title = _KO.TM_EXCEL_SHEET
    thin = Side(style="thin", color=LINE)
    box = Border(left=thin, right=thin, top=thin, bottom=thin)
    ws["A1"] = sheet.title
    ws["A1"].font = Font(bold=True, size=12)
    ws.column_dimensions["A"].width = CORNER_WARN_W if any(r.warn for r in sheet.rows) else CORNER_W
    corner = ws.cell(2, 1, _KO.TM_EXCEL_CORNER)
    corner.font = Font(bold=True)
    for j, (name, is_base) in enumerate(sheet.heads):
        c = ws.cell(2, j + 2, (_KO.TM_BASE_BADGE + " " if is_base else "") + name)
        c.font = Font(bold=True, color="FFFFFF")
        c.fill = PatternFill("solid", fgColor=HEAD_BASE if is_base else HEAD_OTHER)
        c.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
        c.border = box
        ws.column_dimensions[get_column_letter(j + 2)].width = COL_W
    ws.freeze_panes = "B3"
    total = sum(1 for r in sheet.rows for c in r.cells if c.photo is not None)
    done = 0
    say = progress or (lambda d, t, m: None)
    say(0, total, _KO.TM_EXCEL_PROGRESS_FMT.format(k=0, n=total))
    top = 3
    for k, r in enumerate(sheet.rows, start=1):
        ws.cell(top, 1, _KO.TM_EXCEL_NO_FMT.format(k=k)).font = Font(bold=True)
        info = ws.cell(top + 1, 1, _corner_text(r))
        info.alignment = Alignment(wrap_text=True, vertical="top")
        if r.warn:
            info.font = Font(size=9)
        ws.row_dimensions[top + 1].height = PHOTO_ROW_PT
        for j, cell in enumerate(r.cells):
            col = j + 2
            if stop is not None and stop():
                raise InterruptedError
            st = ws.cell(top + 2, col, cell.status)
            st.alignment = Alignment(horizontal="center")
            fn = ws.cell(top + 3, col)
            if cell.photo is not None:
                data = _thumb_png(cell.photo)
                if data is not None:
                    ws.add_image(XLImage(io.BytesIO(data)), f"{get_column_letter(col)}{top + 1}")
                fn.value = cell.photo.name
                fn.hyperlink = str(cell.photo)
                fn.font = Font(color=LINK, underline="single", size=8)
                done += 1
                say(done, total, _KO.TM_EXCEL_PROGRESS_FMT.format(k=done, n=total))
            else:
                st.font = Font(color=GREY)
            for c in (st, fn, ws.cell(top + 1, col)):
                c.border = box
        top += BLOCK
    page_pt = fit_print_width(ws, "1:2", landscape=True)
    # 결함 하나(5줄)의 사진과 이름이 두 쪽으로 갈라지지 않게 묶음 사이에서만 쪽을 나눈다.
    per_page = max(1, int((page_pt - 2 * ROW_PT) // (PHOTO_ROW_PT + (BLOCK - 1) * ROW_PT)))
    for k in range(per_page, len(sheet.rows), per_page):
        ws.row_breaks.append(Break(id=2 + k * BLOCK))
    if stop is not None and stop():
        raise InterruptedError
    dst = Path(dst)
    dst.parent.mkdir(parents=True, exist_ok=True)
    save_xlsx_atomic(wb, dst, before_replace=lambda: _raise_if(stop))
    return dst


def _raise_if(stop) -> None:
    if stop is not None and stop():
        raise InterruptedError


class TimeMachineExcel(QThread):
    """:func:`write_sheet` 를 일꾼 스레드에서 — 부모 없이 만들고 ``start_detached`` 로 띄운다."""

    def __init__(self, sheet: Sheet, dst: Path) -> None:
        super().__init__()
        self._sheet, self._dst = sheet, Path(dst)
        self.signals = ExporterSignals()
        self._stop = threading.Event()

    def stop(self) -> None:
        self._stop.set()

    def run(self) -> None:      # type: ignore[override]
        try:
            path = write_sheet(self._sheet, self._dst, progress=self.signals.progress.emit,
                               stop=self._stop.is_set)
        except InterruptedError:
            return
        except Exception as exc:
            _LOG.warning("타임머신 엑셀 저장 실패: %s", self._dst, exc_info=True)
            self.signals.failed.emit(str(exc))
            return
        self.signals.done.emit(str(path))
