"""Defect 타임머신 검증(개발자 모드) — 타임머신이 짝지은 사진이 유사도로도 맞는지 LOT 단위로 대조한다.

타임머신은 **좌표**로 같은 자리의 사진을 찾는다.  이 모듈은 같은 기준 사진을 **유사도 매치 기본 모드**
(pHash + ORB + SSIM 전체 항 · 중앙가중 끔 — ``config.DEFAULT_SIM_CONFIG`` 와 ``pipeline.score_pair``)로
같은 Step 웨이퍼 사진 전부와 채점해, 두 결과가 어긋나는 곳을 찾는다.

- ``missed``  : 타임머신은 짝을 못 찾았는데(3×tol 안 후보 없음) 유사도가 기준 이상인 사진이 있다.
- ``lowsim``  : 타임머신이 짝을 냈는데 그 짝(가장 가까운 후보)의 유사도가 기준 미만이다.

비교 단위는 한 LOT 안에서 (기준 Step 웨이퍼의 사진, 그 뒤 Step 의 같은 웨이퍼) 쌍이다 — 모든 Step 을 한 번씩 기준으로
삼고 그 뒤 Step 과만 견준다(같은 쌍을 두 번 보지 않는다).  좌표 · 보정은 타임머신 그대로
(:func:`~.time_machine.prepare` · :func:`~.time_machine.locate`)다.  Qt 없이 테스트된다.
"""

from __future__ import annotations

import logging
import math
import os
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Dict, List, Optional, Sequence, Tuple

from .. import config as _config
from . import time_machine as TM

_LOG = logging.getLogger("aoi.time_machine")

FLAG_MISSED = "missed"
FLAG_LOWSIM = "lowsim"

# 타임머신 결과 칸
TM_MATCHED = "matched"          # 후보가 있다
TM_NONE = "none"                # 좌표는 읽었으나 후보 없음
TM_NO_COORD = "no_coord"        # 기준 사진의 좌표를 못 읽어 타임머신이 판단할 수 없다

Progress = Callable[[int, int, str], None]


@dataclass
class Row:
    lot: str
    base_step: str
    target_step: str
    wafer: str
    base_photo: Path
    tm_state: str
    n_pool: int                                  # 비교한 사진 수(짝 웨이퍼의 결함 사진)
    tm_photo: Optional[Path] = None              # 타임머신의 첫째 후보(가장 가까운 것)
    tm_dist: Optional[float] = None              # µm
    tm_sim: Optional[float] = None
    best_photo: Optional[Path] = None            # 유사도가 가장 높은 사진
    best_sim: Optional[float] = None
    best_dist: Optional[float] = None            # 그 사진이 좌표로는 얼마나 먼가(좌표를 알 때만)
    flag: str = ""
    note: str = ""


@dataclass
class Report:
    rows: List[Row] = field(default_factory=list)
    high: float = 0.0
    low: float = 0.0
    lots: List[str] = field(default_factory=list)
    errors: List[str] = field(default_factory=list)      # 읽지 못한 LOT · Step 이야기


def judge(tm_state: str, tm_sim: Optional[float], best_sim: Optional[float],
          high: float, low: float) -> str:
    """판정 한 줄 — 순수 함수.  ``''`` 이면 두 결과가 어긋나지 않는다."""
    if tm_state == TM_NONE and best_sim is not None and best_sim >= high:
        return FLAG_MISSED
    if tm_state == TM_MATCHED and tm_sim is not None and tm_sim < low:
        return FLAG_LOWSIM
    return ""


def _cfg():
    return _config.DEFAULT_SIM_CONFIG


class _Scorer:
    """기본 모드 채점 — 특징은 디스크 캐시(앱 공통)와 메모리에 둔다.  채점이 깨진 사진은 ``None``."""

    def __init__(self, workers: int) -> None:
        from ..similarity import pipeline as sim
        self._sim = sim
        self._cfg = _cfg()
        self._mem: Dict[Path, object] = {}
        self._pool = ThreadPoolExecutor(max_workers=max(1, workers))

    def close(self) -> None:
        self._pool.shutdown(wait=False, cancel_futures=True)

    def _feat(self, p: Path, side: str):
        f = self._mem.get(p)
        if f is None and p not in self._mem:
            try:
                f = self._sim.extract(p, cfg=self._cfg, side=side)
            except Exception:
                _LOG.warning("타임머신 검증 — 특징 추출 실패: %s", p, exc_info=True)
                f = None
            self._mem[p] = f
        return f

    def forget(self, paths: Sequence[Path]) -> None:
        for p in paths:
            self._mem.pop(p, None)

    def score_all(self, base: Path, pool: Sequence[Path]) -> Dict[Path, float]:
        bf = self._feat(base, "ref")
        if bf is None:
            return {}

        def one(p: Path) -> Tuple[Path, Optional[float]]:
            vf = self._feat(p, "val")
            if vf is None:
                return p, None
            try:
                return p, float(self._sim.score_pair(bf, vf, self._cfg))
            except Exception:
                _LOG.warning("타임머신 검증 — 채점 실패: %s ↔ %s", base, p, exc_info=True)
                return p, None
        return {p: s for p, s in self._pool.map(one, pool) if s is not None}


def _workers() -> int:
    return min(8, os.cpu_count() or 2)


def count_photos(lots: Sequence[Path]) -> int:
    """진행률 분모 — 기준이 되는 사진 수(마지막 Step 은 기준이 되지 않는다)."""
    n = 0
    for lot in lots:
        units = [u for u in TM.units_of_lot(Path(lot)) if u.wafer_dirs]
        for u in units[:-1]:
            for w in u.wafer_dirs:
                n += len(TM.list_photos(w))
    return n


def verify_lots(lots: Sequence[Path], *, high: float, low: float, tol: Optional[float] = None,
                progress: Optional[Progress] = None,
                stop: Optional[Callable[[], bool]] = None) -> Report:
    """``lots`` 의 모든 (기준 Step 웨이퍼, 뒤 Step) 쌍을 대조한다.  ``progress(done, total, 메시지)``."""
    say = progress or (lambda d, t, m: None)
    stopped = stop or (lambda: False)
    rep = Report(high=high, low=low)
    say(0, 0, "")
    total = count_photos(lots)
    done = 0
    scorer = _Scorer(_workers())
    try:
        for lot in lots:
            lot = Path(lot)
            rep.lots.append(lot.name)
            try:
                units = [u for u in TM.units_of_lot(lot) if u.wafer_dirs]
            except Exception as exc:
                _LOG.warning("타임머신 검증 — LOT 읽기 실패: %s", lot, exc_info=True)
                rep.errors.append(f"{lot.name}: {exc}")
                continue
            if len(units) < 2:
                rep.errors.append(f"{lot.name}: Step 이 하나뿐이라 견줄 곳이 없다")
                continue
            for i, bu in enumerate(units[:-1]):
                later = units[i:]
                for w in bu.wafer_dirs:
                    if stopped():
                        return rep
                    try:
                        sess = TM.prepare(bu, w, later, tol=tol, stop=stopped)
                    except Exception as exc:
                        _LOG.warning("타임머신 검증 — 준비 실패: %s", w, exc_info=True)
                        rep.errors.append(f"{lot.name} / {bu.label} / {w.name}: {exc}")
                        done += len(TM.list_photos(w))
                        continue
                    pools = {u.key: [p for d in sess.tables[u.key].base.wafer_dirs for p in TM.list_photos(d)]
                             for u in later[1:] if u.key in sess.tables}
                    for photo in sess.photos:
                        if stopped():
                            return rep
                        done += 1
                        say(done, total, f"{lot.name} · {bu.label} · {w.name}")
                        _one_photo(rep, lot, sess, photo, pools, scorer, high, low)
                    for pool in pools.values():
                        scorer.forget(pool)
                    scorer.forget(sess.photos)
    finally:
        scorer.close()
    return rep


def _one_photo(rep: Report, lot: Path, sess: TM.Session, photo: Path,
               pools: Dict[tuple, List[Path]], scorer: _Scorer, high: float, low: float) -> None:
    res = TM.locate(sess, photo)
    base_coord = sess.base_coords.get(photo)
    for st in res.steps:
        if st.is_target or st.unit is None:
            continue
        tab = sess.tables.get(st.unit.key)
        pool = pools.get(st.unit.key)
        if tab is None or not pool:
            continue
        scores = scorer.score_all(photo, pool)
        if not scores:
            continue
        best = max(scores, key=lambda p: (scores[p], p.name))
        t = tab.target_coords.get(photo)
        coords = {p: c for cell in tab.cells.values() for p, c in cell}

        def dist(p: Path) -> Optional[float]:
            c = coords.get(p)
            return math.hypot(t.x - c.x, t.y - c.y) if t is not None and c is not None else None

        if base_coord is None or t is None:
            state = TM_NO_COORD
        elif st.candidates:
            state = TM_MATCHED
        else:
            state = TM_NONE
        first = st.candidates[0] if st.candidates else None
        tm_sim = scores.get(first.path) if first is not None else None
        rep.rows.append(Row(
            lot=lot.name, base_step=sess.base_unit.label, target_step=st.name,
            wafer=TM.wafer_label(sess.base_wafer), base_photo=photo, tm_state=state, n_pool=len(pool),
            tm_photo=first.path if first else None, tm_dist=first.dist if first else None, tm_sim=tm_sim,
            best_photo=best, best_sim=scores[best], best_dist=dist(best),
            flag=judge(state, tm_sim, scores[best], high, low),
            note=",".join(st.warnings)))


# ---------------------------------------------------------------------------
# 엑셀
# ---------------------------------------------------------------------------
_STATE_KO = {TM_MATCHED: "매칭", TM_NONE: "짝 없음", TM_NO_COORD: "좌표 없음"}
_FLAG_KO = {FLAG_MISSED: "놓침 의심(유사도 높음)", FLAG_LOWSIM: "유사도 낮음(매칭됨)", "": ""}
_HEAD = ["LOT", "기준 Step", "비교 Step", "웨이퍼", "기준 사진", "타임머신", "타임머신 사진", "거리(µm)",
         "타임머신 유사도", "가장 닮은 사진", "그 유사도", "그 거리(µm)", "판정", "비고"]
MAX_PHOTO_ROWS = 300            # 사진을 박는 의심 행의 상한(파일 크기 · 시간)


def _fmt(v: Optional[float], nd: int) -> object:
    return round(v, nd) if v is not None else ""


def _row_values(r: Row) -> list:
    return [r.lot, r.base_step, r.target_step, r.wafer, r.base_photo.name, _STATE_KO[r.tm_state],
            r.tm_photo.name if r.tm_photo else "", _fmt(r.tm_dist, 1), _fmt(r.tm_sim, 3),
            r.best_photo.name if r.best_photo else "", _fmt(r.best_sim, 3), _fmt(r.best_dist, 1),
            _FLAG_KO[r.flag], r.note]


def write_report(rep: Report, dst: Path, progress: Optional[Progress] = None) -> Path:
    """요약 · 의심(사진 포함) · 전체 세 시트로 쓴다.  의심 행 정렬: 놓침은 유사도 높은 순, 낮음은 낮은 순."""
    import io
    from openpyxl import Workbook
    from openpyxl.drawing.image import Image as XLImage
    from openpyxl.styles import Alignment, Font, PatternFill
    from ..workers.exporter import save_xlsx_atomic
    from ..workers.time_machine_excel import _thumb_png

    say = progress or (lambda d, t, m: None)
    wb = Workbook()
    ws = wb.active
    ws.title = "요약"
    ws.append(["기준: 유사도 높음 ≥", rep.high, "유사도 낮음 <", rep.low, "(유사도 매치 기본 모드 점수)"])
    ws.append([])
    ws.append(["LOT", "비교 Step", "비교한 쌍", "매칭", "짝 없음", "좌표 없음", "놓침 의심", "유사도 낮음"])
    stats: Dict[Tuple[str, str], List[int]] = {}
    for r in rep.rows:
        s = stats.setdefault((r.lot, r.target_step), [0, 0, 0, 0, 0, 0])
        s[0] += 1
        s[{TM_MATCHED: 1, TM_NONE: 2, TM_NO_COORD: 3}[r.tm_state]] += 1
        if r.flag == FLAG_MISSED:
            s[4] += 1
        elif r.flag == FLAG_LOWSIM:
            s[5] += 1
    for (lot, step), s in stats.items():
        ws.append([lot, step, *s])
    for e in rep.errors:
        ws.append(["읽지 못함", e])
    for c in ws[3]:
        c.font = Font(bold=True)

    flagged = [r for r in rep.rows if r.flag]
    flagged.sort(key=lambda r: (r.flag != FLAG_MISSED,
                                -(r.best_sim or 0) if r.flag == FLAG_MISSED else (r.tm_sim or 0)))
    wf = wb.create_sheet("의심")
    head = ["No", *_HEAD[:4], "기준 사진", "타임머신 사진", "가장 닮은 사진", "타임머신", "거리(µm)",
            "타임머신 유사도", "그 유사도", "그 거리(µm)", "판정", "비고"]
    wf.append(head)
    fill = PatternFill("solid", fgColor="404040")
    for c in wf[1]:
        c.font = Font(bold=True, color="FFFFFF")
        c.fill = fill
        c.alignment = Alignment(horizontal="center", wrap_text=True)
    for col in "FGH":
        wf.column_dimensions[col].width = 24
    wf.freeze_panes = "A2"
    n_img = min(len(flagged), MAX_PHOTO_ROWS)
    for k, r in enumerate(flagged, start=1):
        row = k + 1
        wf.append([k, r.lot, r.base_step, r.target_step, r.wafer, "", "", "", _STATE_KO[r.tm_state],
                   _fmt(r.tm_dist, 1), _fmt(r.tm_sim, 3), _fmt(r.best_sim, 3), _fmt(r.best_dist, 1),
                   _FLAG_KO[r.flag], r.note])
        if k > MAX_PHOTO_ROWS:
            wf.cell(row, 6, r.base_photo.name)
            wf.cell(row, 7, r.tm_photo.name if r.tm_photo else "")
            wf.cell(row, 8, r.best_photo.name if r.best_photo else "")
            continue
        wf.row_dimensions[row].height = 120
        say(k - 1, n_img, "엑셀에 사진 넣는 중")
        for col, p in (("F", r.base_photo), ("G", r.tm_photo), ("H", r.best_photo)):
            if p is None:
                continue
            data = _thumb_png(p)
            if data is not None:
                wf.add_image(XLImage(io.BytesIO(data)), f"{col}{row}")
    wa = wb.create_sheet("전체")
    wa.append(_HEAD)
    for c in wa[1]:
        c.font = Font(bold=True)
    for r in rep.rows:
        wa.append(_row_values(r))
    wa.freeze_panes = "A2"
    dst = Path(dst)
    dst.parent.mkdir(parents=True, exist_ok=True)
    save_xlsx_atomic(wb, dst)
    return dst
