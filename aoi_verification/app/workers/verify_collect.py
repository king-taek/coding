"""개발자 모드 — 좌표 개선안 검증 자료 모으기(읽기 전용).

2026-12-05 좌표 전수 점검에서 '규칙대로인데 전제가 깨짐(결정 필요)' 으로 남은 항목을 **실물로** 가리려고,
기준 · 검증 폴더에서 아래를 앱 코드 그대로 계산해 zip 하나로 모은다(사진은 이름만 — 사진 정책).

* ``좌표표.tsv``  사진마다 좌표 — 슬롯만 풀었을 때와 실행 전체로 풀었을 때를 나란히(A2 틀 통일 범위).
* ``기하표.tsv``  폴더마다 번호 기준 · pitch · 중심 출처 · 번호표/DieLut/die 맵 범위 · 중심식 원점(상한 없음) ·
  화면 시프트 · 스캔 출발점 · 맵 칸 출처 · KLA 헤더(B2 · A5 · A6 · B7 · 맵 칸).
* ``짝표.tsv``    같은 결함 짝 — 번호 차 · die 안 어긋남 · 보정 뒤 경계 띠 여부 · 지금 매처 / 칸 다시 나누기 1순위가
  그 짝인가(B1 · B2 · L3).  KLA↔Camtek 은 웨이퍼 평면 좌표로(노치 4방향 중 짝이 가장 많은 쪽), Camtek 끼리는
  die 안 좌표로 짝을 잡는다 — 앱 매처와 다른 경로라 순환이 아니다.
* ``시프트표.tsv`` Conder LOT 의 후보별 맞힌 사진 · 물리 칸 — 지금 결정과 강화안(25후보 동시 · 분모 전체 ·
  2등 10% 이하 · 물리 칸 3개) 결정을 나란히, Job 별로도(L2 · L4 · L5 · L7).
* ``슬롯번호.tsv`` KLA Slot ↔ Camtek ActiveSlot · WaferID 체크 문자(오타 짝짓기의 '같은 슬롯 = 같은 웨이퍼' 전제).
* 글자 파일(INI · ProductInfo · Recipe* · WaferMapRecipe · DieLut · die 맵 · LOT 맵 txt · KLA 정보파일).

한 부분이 실패해도 나머지는 모은다 — 실패는 ``보고.txt`` 에 적는다.  원본은 바꾸지 않는다.
"""

from __future__ import annotations

import logging
import math
import re
import statistics as st
import traceback
import zipfile
from collections import Counter, defaultdict
from datetime import datetime
from pathlib import Path
from typing import Callable, Optional

from PyQt6.QtCore import QObject, QThread, pyqtSignal

_LOG = logging.getLogger("aoi.verify")

from ..config import CONFIG, TIFF_EXTENSIONS

# 현택님이 알려 준 검증 대상(2026-12-06) — K6(KLA) 기준 ↔ 4F-AOI-05 검증, T254 RDL2 SAO.  개발자 모드 버튼은
# 이 두 폴더가 이 PC 에 있으면 입력 없이 바로 진행한다(없으면 폴더를 묻는다).
KNOWN_REF = r"T:\2026-12-04\T254.INT425@6322"
KNOWN_VAL = r"I:\4F-AOI-05\Scanresult\T254_RDL2_SAO\Setup1\FGC_4F_AOI05"

_KEEP_SUFFIX = {".ini", ".txt", ".md", ".xml", ".csv", ".001"}
_KEEP_NAMES = {"dielut.dat", "s_dielocation.dat"}
_IMAGE_EXT = set(CONFIG.image_extensions) | set(TIFF_EXTENSIONS)
_MAX_FILE_MB = 30
_PAIR_UM = 50.0                # 평면 · die 안 좌표로 같은 결함이라 볼 거리
_SAME_FAMILY_UM = 5.0          # Camtek 끼리(INI↔INI · INI↔LIVE) die 안 좌표 거리
_SAME_FAMILY_CELLS = 8         # 그때 허용할 번호 차


class _Cancelled(Exception):
    pass


# ---------------------------------------------------------------------------
# 슬롯 짝짓기 — 이름이 같거나 KLA 정보파일 WaferID 가 같으면 같은 슬롯
# ---------------------------------------------------------------------------
def _is_wafer_folder(d: Path) -> bool:
    try:
        return any(p.is_file() and (p.suffix.lower() in _IMAGE_EXT or p.suffix.lower() == ".001"
                                    or p.name.lower().startswith("colorimagegrabinginfo"))
                   for p in d.iterdir())
    except OSError:
        return False


def slot_dirs(root: Path) -> dict:
    """``{슬롯명: 폴더}`` — ``root`` 자체가 웨이퍼 폴더면 그것 하나."""
    from ..models import slot as slot_mod
    root = Path(root)
    if _is_wafer_folder(root):
        return {root.name: root}
    return slot_mod.list_slot_dirs(root)


def pair_slots(ref_root: Path, val_root: Path) -> tuple[list, list, list]:
    """``([(키, 기준 폴더, 검증 폴더)], 기준만, 검증만)``."""
    from ..coords import kla_info
    ref, val = slot_dirs(ref_root), slot_dirs(val_root)

    def key(name, d):
        try:
            wid = kla_info.read_wafer_id(d)
        except Exception:
            wid = None
        return str(wid or name).strip().upper()
    kr = {key(n, d): d for n, d in ref.items()}
    kv = {key(n, d): d for n, d in val.items()}
    both = [(k, kr[k], kv[k]) for k in sorted(set(kr) & set(kv))]
    return both, sorted(set(kr) - set(kv)), sorted(set(kv) - set(kr))


def _photos(folder: Path) -> list:
    from ..models import slot as slot_mod
    try:
        return list(slot_mod._list_images(folder))
    except Exception:
        return []


# ---------------------------------------------------------------------------
# 표 쓰기
# ---------------------------------------------------------------------------
def _tsv(cols, rows) -> str:
    def cell(v):
        if v is None:
            return ""
        if isinstance(v, float):
            return f"{v:.3f}"
        return str(v).replace("\t", " ").replace("\n", " ")
    return "\t".join(cols) + "\n" + "".join("\t".join(cell(r.get(c)) for c in cols) + "\n" for r in rows)


def _fmt(c) -> dict:
    if c is None:
        return {}
    return {"source": c.source, "col": c.col, "row": c.row, "x": c.x, "y": c.y,
            "screen_col": c.screen_col, "screen_row": c.screen_row, "number_warn": c.number_warn}


# ---------------------------------------------------------------------------
# 폴더 기하
# ---------------------------------------------------------------------------
_KLA_KEYS = ("SampleCenterLocation", "SampleSize", "OrientationMarkLocation", "CoordinatesMirrored",
             "DieOrigin", "FileVersion", "DiePitch", "Slot", "WaferID")


def _box(cells):
    if not cells:
        return None
    return (min(c for c, _ in cells), max(c for c, _ in cells),
            min(r for _, r in cells), max(r for _, r in cells))


def geometry_row(folder: Path, kind: str) -> dict:
    from ..coords import camtek_ini, kla_info, scan_start, wafer_map as wm
    from ..coords import wafer_geometry as wg
    row = {"folder": str(folder), "kind": kind}
    if kind == "kla":
        g = wg.kla_geometry(folder)
        row |= {"source": g.source, "pitch_x": g.pitch_x, "pitch_y": g.pitch_y,
                "zero_x": g.zero_x, "zero_y": g.zero_y}
        info = kla_info._find_info_file(folder)
        text = info.read_text(encoding="utf-8", errors="replace") if info else ""
        for k in _KLA_KEYS:
            m = re.search(rf"(?m)^\s*{k}\s+([^;]*);", text)
            row[k] = m.group(1).strip() if m else ""
        plan = wg.kla_test_plan(folder)
        row["test_plan"] = len(plan) if plan else ""
        f = wm.frame_for_folder(folder, "kla")
        row["map_cells"] = len(f.die_cells) if f and f.die_cells else "계산 격자"
        return row
    g = wg.camtek_geometry(folder)
    if g is None:
        row["source"] = "기하 없음(절대좌표)"
        return row
    px, py = g.pitch_x, g.pitch_y
    dia = wg._read_diameter(folder)
    cx_p, cy_p = wg._read_center(folder, "Center_X"), wg._read_center(folder, "Center_Y")
    w2t = wg._read_wafer2table(folder)
    cx, cy = wg._wafer_center(folder)
    row |= {"source": g.source, "pitch_x": px, "pitch_y": py, "col_origin": g.col_origin,
            "row_total": g.row_total, "trusted": wg.is_trusted_source(g.source),
            "diameter": dia, "center_params": f"{cx_p},{cy_p}" if cx_p else "",
            "center_w2t": f"{w2t[0]:.1f},{w2t[1]:.1f}" if w2t else "",
            "export_box": wg._export_range(folder) or "",
            "dielut_box": _box(wg.dielut_cells(folder)) or "",
            "die_map_box": _box(wg.die_map_cells(folder, px, py)) or "",
            "display_shift": camtek_ini.display_shift(folder),
            "scan_start": scan_start.scan_start(folder) or "",
            "map_delta": scan_start._map_delta(folder) or ""}
    if cx and cy:                                 # 1차원 중심식 — 상한 · 폴백 없이(B2 · A5 비교용)
        r = dia / 2.0
        row["center_col_origin"] = math.ceil((cx - r) / px)
        row["center_row_total"] = math.floor((cy + r) / py) - 1
    f = wm.frame_for_folder(folder, "camtek")
    row["map_cells"] = len(f.die_cells) if f and f.die_cells else "계산 격자"
    row["has_dielut"] = (folder / "DieLut.dat").exists()
    row["has_die_map"] = (folder / "s_DieLocation.dat").exists()
    return row


# ---------------------------------------------------------------------------
# 짝
# ---------------------------------------------------------------------------
def _rot(x, y, k):
    for _ in range(k % 4):
        x, y = -y, x
    return x, y


def _nearest(points, x, y, cell=1000.0):
    best, bd = None, math.inf
    i, j = math.floor(x / cell), math.floor(y / cell)
    for a in (-1, 0, 1):
        for b in (-1, 0, 1):
            for item in points.get((i + a, j + b), ()):
                d = math.hypot(item[0] - x, item[1] - y)
                if d < bd:
                    best, bd = item, d
    return best, bd


def _bucket(items, cell=1000.0):
    out = defaultdict(list)
    for it in items:
        out[(math.floor(it[0] / cell), math.floor(it[1] / cell))].append(it)
    return out


def kla_camtek_pairs(kla_items, cam_items) -> tuple[int, tuple, list]:
    """평면 좌표로 같은 결함 짝 — ``(노치 돌림 k×90°, 평면 어긋남, [(kla, cam, 거리)])``.

    ``*_items`` = ``[(평면x, 평면y, path, coord)]``.  돌림마다 가까운 짝(1.5 mm 안)의 어긋남 중앙값을 빼고
    :data:`_PAIR_UM` 안 짝 수를 세어 가장 많은 돌림을 고른다."""
    best = (0, (0.0, 0.0), [])
    for k in range(4):
        rot = [(*_rot(x, y, k), p, c) for x, y, p, c in cam_items]
        buck = _bucket(rot, 1500.0)
        near = []
        for kx, ky, _p, _c in kla_items:
            it, d = _nearest(buck, kx, ky, 1500.0)
            if it is not None and d <= 1500.0:
                near.append((it[0] - kx, it[1] - ky))
        if len(near) < 3:
            continue
        ox, oy = st.median(a for a, _ in near), st.median(b for _, b in near)
        buck2 = _bucket(rot)
        pairs = []
        for kx, ky, kp, kc in kla_items:
            it, d = _nearest(buck2, kx + ox, ky + oy)
            if it is not None and d <= _PAIR_UM:
                pairs.append(((kp, kc), (it[2], it[3]), d))
        if len(pairs) > len(best[2]):
            best = (k, (ox, oy), pairs)
    return best


def same_family_pairs(ref_items, val_items) -> list:
    """Camtek 끼리 — die 안 좌표 :data:`_SAME_FAMILY_UM` 안 · 번호 차 :data:`_SAME_FAMILY_CELLS` 안 가장 가까운 짝."""
    buck = _bucket([(c.x, c.y, p, c) for p, c in val_items], 50.0)
    out = []
    for p, c in ref_items:
        cands = [it for a in (-1, 0, 1) for b in (-1, 0, 1)
                 for it in buck.get((math.floor(c.x / 50.0) + a, math.floor(c.y / 50.0) + b), ())
                 if abs(it[3].col - c.col) <= _SAME_FAMILY_CELLS and abs(it[3].row - c.row) <= _SAME_FAMILY_CELLS]
        if not cands:
            continue
        it = min(cands, key=lambda it: math.hypot(it[0] - c.x, it[1] - c.y))
        d = math.hypot(it[0] - c.x, it[1] - c.y)
        if d <= _SAME_FAMILY_UM:
            out.append(((p, c), (it[2], it[3]), d))
    return out


def refold(x, y, col, row, px, py):
    """보정값을 더한 die 안 좌표를 die 칸 안으로 다시 접는다(B1 최소안) — y 는 아래로, row 는 위로 커진다."""
    while x >= px:
        x, col = x - px, col + 1
    while x < 0:
        x, col = x + px, col - 1
    while y >= py:
        y, row = y - py, row - 1
    while y < 0:
        y, row = y + py, row + 1
    return x, y, col, row


# ---------------------------------------------------------------------------
# Conder LOT 시프트
# ---------------------------------------------------------------------------
_CANDS = tuple((dc, dr) for dc in range(-2, 3) for dr in range(-2, 3))


def shift_rows(lot: Path) -> list:
    """후보마다 맞힌 사진 · 물리 칸 — 지금 결정과 강화안 결정을 함께(Job 별 줄 포함)."""
    from ..coords import camtek_live, wafer_txt
    hits = defaultdict(Counter)            # job → 후보 → 사진 수
    cells = defaultdict(lambda: defaultdict(set))
    n_all = Counter()
    for slot in sorted(p for p in lot.iterdir() if p.is_dir()):
        wt = wafer_txt.load(slot)
        if wt is None or not wt.bad:
            continue
        for f in slot.iterdir():
            got = camtek_live.parse_live_name(f.stem)
            if got is None:
                continue
            key = camtek_live.lot_key(f.stem)
            job = key[0] if key else "?"
            for j in (job, "(전체)"):
                n_all[j] += 1
            for dc, dr in _CANDS:
                cell = (got.col - dc, wt.rows - 1 - (got.row - dr))
                if cell in wt.bad:
                    for j in (job, "(전체)"):
                        hits[j][(dc, dr)] += 1
                        cells[j][(dc, dr)].add(cell)
    cur = camtek_live.lot_display_shift(lot)
    ok = camtek_live.lot_shift_confirmed(lot)
    doubt = camtek_live.lot_shift_doubtful(lot)
    out = []
    for job in sorted(n_all, key=lambda j: (j != "(전체)", j)):
        n = n_all[job]
        ranked = sorted(_CANDS, key=lambda s: -hits[job][s])
        b, s2 = ranked[0], ranked[1]
        prop = (b if (hits[job][b] >= 0.9 * n and hits[job][s2] <= 0.1 * n
                      and len(cells[job][b]) >= 3
                      and (b == (0, 0) or hits[job][(0, 0)] <= 0.1 * n)) else None)
        out.append({"lot": str(lot), "job": job, "photos": n,
                    "now_shift": cur if job == "(전체)" else "", "now_confirmed": ok if job == "(전체)" else "",
                    "now_doubtful": doubt if job == "(전체)" else "",
                    "proposal_shift": prop if prop is not None else "미확인",
                    "best": b, "best_hits": hits[job][b], "best_cells": len(cells[job][b]),
                    "second": s2, "second_hits": hits[job][s2], "zero_hits": hits[job][(0, 0)],
                    "all_hits": " ".join(f"{s[0]:+d}{s[1]:+d}:{hits[job][s]}/{len(cells[job][s])}"
                                         for s in _CANDS if hits[job][s])})
    return out


# ---------------------------------------------------------------------------
# 본체
# ---------------------------------------------------------------------------
def collect(ref_root: Path, val_root: Path, dst: Path, *, tol: float = 200.0,
            progress: Callable[[int, int, str], None] = lambda d, t, m: None,
            stop: Callable[[], bool] = lambda: False) -> list:
    """자료를 모아 ``dst`` zip 을 쓴다.  반환은 요약 줄들."""
    from ..coords import calibration as cal
    from ..coords import kla_info, resolve_batch
    from ..coords import wafer_geometry as wg
    from ..coords import wafer_map as wm
    from ..models.lot_info import read_active_slot
    from ..models.slot import semi_id_ok
    from ..workers.coord_matcher import _match_neighbors

    def check():
        if stop():
            raise _Cancelled

    log = [f"수집 {datetime.now():%Y-%m-%d %H:%M}", f"기준: {ref_root}", f"검증: {val_root}", f"허용 오차 {tol:g} µm", ""]
    progress(0, 0, "슬롯 짝짓는 중")
    both, ref_only, val_only = pair_slots(ref_root, val_root)
    log.append(f"짝지은 슬롯 {len(both)} · 기준만 {len(ref_only)} · 검증만 {len(val_only)}")
    slots = [(k, rd, vd, _photos(rd), _photos(vd)) for k, rd, vd in both]
    paths = [p for *_x, rp, vp in slots for p in (*rp, *vp)]
    check()

    # 1) 좌표 — 실행 전체 / 슬롯만(A2)
    run = resolve_batch(paths, lambda d, t: progress(d, t, "좌표 푸는 중(실행 전체)"))
    per_slot = {}
    for i, (k, _rd, _vd, rp, vp) in enumerate(slots):
        check()
        progress(i, len(slots), "좌표 푸는 중(슬롯마다)")
        per_slot.update(resolve_batch(list(rp) + list(vp)))
    coord_rows, demoted = [], Counter()
    for k, rd, vd, rp, vp in slots:
        for side, ps in (("ref", rp), ("val", vp)):
            for p in ps:
                a, b = run.get(p), per_slot.get(p)
                r = {"slot": k, "side": side, "folder": p.parent.name, "file": p.name}
                r |= {f"run_{n}": v for n, v in _fmt(a).items()}
                r |= {f"slot_{n}": v for n, v in _fmt(b).items()}
                if a is not None and b is not None and a.source != b.source:
                    demoted[k] += 1
                coord_rows.append(r)

    # 2) 폴더 기하
    geo_rows, folders = [], {}
    for k, rd, vd, rp, vp in slots:
        for d, ps in ((rd, rp), (vd, vp)):
            kinds = Counter(run[p].source for p in ps if run.get(p) is not None)
            kind = "kla" if kinds.get("kla") else ("camtek_live" if kinds.get("camtek_live")
                                                   and not kinds.get("camtek_ini") else "camtek")
            folders[d] = kind
    for i, (d, kind) in enumerate(folders.items()):
        check()
        progress(i, len(folders), "폴더 기하 읽는 중")
        try:
            geo_rows.append(geometry_row(d, "kla" if kind == "kla" else "camtek"))
        except Exception:
            geo_rows.append({"folder": str(d), "kind": kind, "source": "실패: " + traceback.format_exc(limit=1)})

    # 3) 짝 · 보정 · 매처 비교(B1 · B2 · L3)
    def die_local(c):
        return c is not None and c.source in ("kla", "camtek_ini", "camtek_live")
    kla_side = None
    for _k, _rd, _vd, rp, vp in slots:
        rk = any(run.get(p) is not None and run[p].source == "kla" for p in rp)
        vk = any(run.get(p) is not None and run[p].source == "kla" for p in vp)
        if rk != vk:
            kla_side = "ref" if rk else "val"
            break
    offset = None
    if kla_side:
        groups = []
        for _k, _rd, _vd, rp, vp in slots:
            src = [run[p] for p in (rp if kla_side == "ref" else vp) if die_local(run.get(p))]
            oth = [run[p] for p in (vp if kla_side == "ref" else rp) if die_local(run.get(p))]
            groups.append((src, oth))
        auto = cal.auto_offset(groups, src_is_kla=True)
        if auto is not None:
            offset = auto.offset
            log.append(f"자동 보정 dx {auto.offset[0]:+.1f} · dy {auto.offset[1]:+.1f} µm · 근거 {auto.support} · "
                       f"2등 {auto.runner_up} · 신뢰 {cal.is_confident(auto)}")
        else:
            log.append("자동 보정: 정하지 못함")
    pair_rows, deltas = [], Counter()
    match_now = match_fold = n_pairs = band = 0
    for i, (k, rd, vd, rp, vp) in enumerate(slots):
        check()
        progress(i, len(slots), "같은 결함 짝 찾는 중")
        r_items = [(p, run[p]) for p in rp if die_local(run.get(p))]
        v_items = [(p, run[p]) for p in vp if die_local(run.get(p))]
        if not r_items or not v_items:
            continue
        r_kla = any(c.source == "kla" for _p, c in r_items)
        v_kla = any(c.source == "kla" for _p, c in v_items)
        if r_kla != v_kla:
            kla_items, cam_items = (r_items, v_items) if r_kla else (v_items, r_items)

            def plane(items):
                out = []
                for p, c in items:
                    xy = wm.to_plane(c, p.parent)
                    if xy is not None:
                        out.append((xy[0], xy[1], p, c))
                return out
            rot, poff, pairs = kla_camtek_pairs(plane(kla_items), plane(cam_items))
            vmap = defaultdict(list)
            for p, c in cam_items:
                vmap[(c.col, c.row)].append((p, c.x, c.y))
            kg = None
            for (kp, kc), (cp, cc), dist in pairs:
                n_pairs += 1
                row = {"slot": k, "mode": "KLA↔Camtek", "notch_rot": rot * 90,
                       "plane_off": f"{poff[0]:.1f},{poff[1]:.1f}", "plane_dist": dist,
                       "a_file": kp.name, "a_col": kc.col, "a_row": kc.row, "a_x": kc.x, "a_y": kc.y,
                       "b_file": cp.name, "b_col": cc.col, "b_row": cc.row, "b_x": cc.x, "b_y": cc.y}
                if rot == 0:
                    dc, dr = cc.col - kc.col, cc.row - kc.row
                    deltas[(dc, dr)] += 1
                    row |= {"d_col": dc, "d_row": dr}
                    if offset is not None:
                        kg = kg or wg.kla_geometry(kp.parent)
                        x2, y2 = kc.x + offset[0], kc.y + offset[1]
                        in_band = not (0 <= x2 < kg.pitch_x and 0 <= y2 < kg.pitch_y)
                        band += in_band
                        now = _match_neighbors(x2, y2, kc.col, kc.row, vmap, tol)
                        fx, fy, fc, fr = refold(x2, y2, kc.col, kc.row, kg.pitch_x, kg.pitch_y)
                        fold = _match_neighbors(fx, fy, fc, fr, vmap, tol)
                        ok_now = bool(now) and now[0][0] == cp
                        ok_fold = bool(fold) and fold[0][0] == cp
                        match_now += ok_now
                        match_fold += ok_fold
                        row |= {"in_band": in_band, "matcher_now_hits_pair": ok_now,
                                "matcher_refold_hits_pair": ok_fold}
                pair_rows.append(row)
        else:
            for (ap, ac), (bp, bc), dist in same_family_pairs(r_items, v_items):
                n_pairs += 1
                dc, dr = bc.col - ac.col, bc.row - ac.row
                deltas[(dc, dr)] += 1
                pair_rows.append({"slot": k, "mode": f"{ac.source}↔{bc.source}", "plane_dist": dist,
                                  "a_file": ap.name, "a_col": ac.col, "a_row": ac.row, "a_x": ac.x, "a_y": ac.y,
                                  "b_file": bp.name, "b_col": bc.col, "b_row": bc.row, "b_x": bc.x, "b_y": bc.y,
                                  "d_col": dc, "d_row": dr})

    # 4) Conder LOT 시프트(L2 · L4 · L5 · L7)
    lots = sorted({p.parent.parent for p in paths if run.get(p) is not None and run[p].source == "camtek_live"})
    shift = []
    for lot in lots:
        check()
        try:
            shift += shift_rows(lot)
        except Exception:
            shift.append({"lot": str(lot), "job": "실패: " + traceback.format_exc(limit=1)})

    # 5) 슬롯 번호(오타 짝짓기 전제)
    slot_rows = []
    for k, rd, vd, rp, vp in slots:
        kd, cd = (rd, vd) if folders.get(rd) == "kla" else (vd, rd) if folders.get(vd) == "kla" else (None, None)
        if kd is None:
            continue
        ks, act = kla_info.read_slot_no(kd), read_active_slot(cd)
        slot_rows.append({"slot": k, "kla_folder": kd.name, "kla_slot": ks, "camtek_folder": cd.name,
                          "active_slot": act, "same": "" if not (ks and act) else ks == act,
                          "id_checksum_ok": semi_id_ok(k)})

    # 6) 요약 + zip
    summ = [f"짝지은 슬롯 {len(slots)} · 사진 {len(paths)}장",
            f"실행 전체로 풀면 출처가 바뀌는 사진(A2): {sum(demoted.values())}장 / 슬롯 {len(demoted)}개",
            f"같은 결함 짝 {n_pairs}쌍 · 번호 차 분포 {dict(deltas.most_common(6))}"]
    if offset is not None:
        summ.append(f"보정 뒤 경계 띠 짝(B1) {band}쌍 · 지금 매처 1순위=짝 {match_now} · 칸 다시 나누기 {match_fold}")
    for r in shift:
        if r.get("job") == "(전체)":
            summ.append(f"LOT {Path(r['lot']).name}: 지금 {r['now_shift']}(확인 {r['now_confirmed']}) · "
                        f"강화안 {r['proposal_shift']}")
    if slot_rows:
        same = sum(1 for r in slot_rows if r["same"] is True)
        diff = sum(1 for r in slot_rows if r["same"] is False)
        summ.append(f"KLA Slot = Camtek ActiveSlot: 같음 {same} · 다름 {diff} · 모름 {len(slot_rows) - same - diff}")
    progress(0, len(folders), "글자 파일 모으는 중")
    with zipfile.ZipFile(dst, "w", zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("좌표표.tsv", _tsv(sorted({c for r in coord_rows for c in r}, key=_col_order), coord_rows))
        zf.writestr("기하표.tsv", _tsv(sorted({c for r in geo_rows for c in r}, key=_col_order), geo_rows))
        zf.writestr("짝표.tsv", _tsv(sorted({c for r in pair_rows for c in r}, key=_col_order), pair_rows))
        zf.writestr("시프트표.tsv", _tsv(sorted({c for r in shift for c in r}, key=_col_order), shift))
        zf.writestr("슬롯번호.tsv", _tsv(sorted({c for r in slot_rows for c in r}, key=_col_order), slot_rows))
        seen_lot = set()
        for i, d in enumerate(folders):
            check()
            progress(i, len(folders), "글자 파일 모으는 중")
            side = "기준" if any(d == rd for _k, rd, *_r in slots) else "검증"
            _add_files(zf, d, f"{side}/{d.name}", keep_all=folders[d] == "kla")
            lot = d.parent
            if folders[d] == "camtek_live" and lot not in seen_lot:
                seen_lot.add(lot)
                for t in lot.glob("*.txt"):
                    if t.stat().st_size <= _MAX_FILE_MB * 1e6:
                        zf.write(t, f"{side}/_LOT_{lot.name}/{t.name}")
        zf.writestr("보고.txt", "\n".join(summ + [""] + log) + "\n")
    progress(1, 1, "완료")
    return summ


_ORDER = ("slot", "side", "mode", "folder", "file", "kind", "source", "lot", "job")


def _col_order(c: str):
    return (_ORDER.index(c) if c in _ORDER else len(_ORDER), c)


def _add_files(zf, d: Path, arc: str, *, keep_all: bool = False) -> None:
    try:
        items = sorted(d.iterdir(), key=lambda p: p.name.lower())
    except OSError:
        return
    photos = []
    for p in items:
        if p.is_dir():
            if p.name.lower() == "traindata":
                _add_files(zf, p, f"{arc}/{p.name}")
            continue
        s, n = p.suffix.lower(), p.name.lower()
        if s in _IMAGE_EXT:
            photos.append(p.name)
            continue
        if n in ("thumbs.db", "사진목록.txt") or s == ".zip":
            continue
        if not (s in _KEEP_SUFFIX or n in _KEEP_NAMES or (keep_all and s in ("", ".001"))):
            continue
        try:
            if p.stat().st_size <= _MAX_FILE_MB * 1e6:
                zf.write(p, f"{arc}/{p.name}")
        except OSError:
            continue
    if photos:
        zf.writestr(f"{arc}/사진목록.txt", "# 사진 파일명(사진 자체는 담지 않음)\n" + "\n".join(photos) + "\n")


class VerifyCollectWorker(QThread):
    """:func:`collect` 를 백그라운드에서 — 진행은 ``progress(done, total, 문구)`` 시그널(메인 스레드 덮개로)."""

    progress = pyqtSignal(int, int, str)
    done = pyqtSignal(str, list)            # (zip 경로, 요약 줄)
    failed = pyqtSignal(str)

    def __init__(self, ref_root: Path, val_root: Path, dst: Path, tol: float,
                 parent: Optional[QObject] = None) -> None:
        super().__init__(parent)
        self._args = (Path(ref_root), Path(val_root), Path(dst))
        self._tol = tol

    def run(self) -> None:  # type: ignore[override]
        try:
            summ = collect(*self._args, tol=self._tol, progress=self.progress.emit,
                           stop=self.isInterruptionRequested)
            self.done.emit(str(self._args[2]), summ)
        except _Cancelled:
            self.failed.emit("")
        except Exception as e:
            _LOG.exception("좌표 검증 자료 모으기 실패")
            self.failed.emit(repr(e))
