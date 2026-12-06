"""개발자 모드 — Scan Crop 이 결함 자리에서 얼마나 어긋나는지 **사람이 찍어** 모은다(K6 ↔ 4F-05 건).

화면(:mod:`..ui.widgets.scan_click_dialog`)이 Color 사진과 Scan 주변을 띄우고, 사람이 실제 결함을 누른다.
여기는 화면 밖의 일 — 찍을 사진 고르기(앱 :func:`coords.scan_image.resolve` 그대로), 무늬 추천(cv2, 참고용),
결과 zip 쓰기.  ``dev/collect_scan_offset.py``(앱 없이 혼자 도는 같은 도구)와 달리 앱 식을 **불러 쓴다** —
옮겨 적은 식이 없다.
"""

from __future__ import annotations

import logging
import statistics as st
import zipfile
from datetime import datetime
from pathlib import Path
from typing import Callable, Optional

from PyQt6.QtCore import QObject, QThread, pyqtSignal

from ..config import CONFIG

_LOG = logging.getLogger("aoi.verify")

PER_WAFER = 10            # 웨이퍼마다 찍을 Color 사진 수(목록에서 고르게)
MAX_WAFERS = 4
VIEW_UM = 500.0           # 처음 보여 줄 Scan 범위(한 변)
SEARCH_UM = 250.0         # 무늬 추천을 찾는 반경
SCALES = (0.90, 0.95, 1.00, 1.05, 1.10)
ORIENTS = ("그대로", "좌우반전", "상하반전", "180도")
_IMAGE_EXT = {".jpg", ".jpeg"}                  # Color · Scan 사진(Camtek JPEG)
_KEEP_SUFFIX = {".ini", ".txt", ".md", ".xml", ".csv"}


# 측정.tsv 의 status 값 — 사람이 찍음 · 무늬 추천을 받아들임 · 결함이 안 보임.
STATUS_CLICKED = "찍음"
STATUS_TOOK_AUTO = "초록 수락"
STATUS_NOT_SEEN = "안 보임"


class _Cancelled(Exception):
    pass


def wafer_folders(root: Path) -> list:
    """``root`` 아래(2단계까지) ``ColorImageGrabingInfo.ini`` 가 있는 폴더."""
    from ..coords import camtek_ini
    out, todo = [], [(Path(root), 0)]
    while todo:
        d, depth = todo.pop(0)
        if camtek_ini.has_ini(d):
            out.append(d)
            continue
        if depth < 2:
            try:
                todo.extend((s, depth + 1) for s in sorted(d.iterdir(), key=lambda p: p.name.lower())
                            if s.is_dir())
            except OSError:
                pass
    return out


def color_pixels(folder: Path) -> dict:
    """Color INI 섹션마다 ``(PixelSizeX, PixelSizeY)`` — ``{stem(소문자): (px, py)}``."""
    from ..coords import camtek_ini
    from ..coords.ini_text import read_ini_text
    ini = camtek_ini._find_ini(folder)
    text = (read_ini_text(ini) or "") if ini else ""
    parts = camtek_ini._SECTION_PAT.split(text)
    out = {}
    it = iter(parts[1:])
    for name, content in zip(it, it):
        kv = camtek_ini._kv(content)
        try:
            px = float(kv["PIXELSIZEX"])
            out[Path(name.strip()).stem.lower()] = (px, float(kv.get("PIXELSIZEY", px)))
        except (KeyError, ValueError):
            pass
    return out


def cases_for(folder: Path, per: int = PER_WAFER, log: Optional[list] = None) -> list:
    """웨이퍼 폴더 → 찍을 사진들.  예측은 앱 :func:`scan_image.resolve` 의 1순위 후보 그대로."""
    from ..coords import scan_image
    log = log if log is not None else []
    try:
        colors = sorted((p for p in folder.iterdir() if p.suffix.lower() in _IMAGE_EXT
                         and ".c." in p.name.lower() and not scan_image.is_scan_name(p.name)),
                        key=lambda p: p.name.lower())
    except OSError:
        return []
    cpx = color_pixels(folder)
    out = []
    step = max(1, len(colors) // max(1, per * 3))       # 해석 실패를 감안해 넉넉히 훑는다
    for p in colors[::step]:
        m = scan_image.resolve(p)
        if not m.ok:
            continue
        out.append({"wafer": folder.name, "folder": folder, "color": p, "match": m,
                    "cand": m.best, "cpx": cpx.get(p.stem.lower())})
    if not out:
        log.append(f"{folder.name}: Scan 안에 든 Color 사진 없음(목록 · 픽셀 크기 · Scan 파일 확인)")
        return []
    k = max(1, len(out) // per)
    return out[::k][:per]


def prepare(root: Path, progress: Callable[[int, int, str], None] = lambda d, t, m: None,
            stop: Callable[[], bool] = lambda: False) -> tuple[list, list, list]:
    """``(찍을 사진들, 웨이퍼 폴더들, 로그)``."""
    log = [f"준비 {datetime.now():%Y-%m-%d %H:%M}", f"폴더: {root}"]
    progress(0, 0, "웨이퍼 폴더 찾는 중")
    wafers = wafer_folders(root)[:MAX_WAFERS]
    cases: list = []
    for i, d in enumerate(wafers):
        if stop():
            raise _Cancelled
        progress(i, len(wafers), f"{d.name} — Scan 목록 읽는 중")
        cases += cases_for(d, log=log)
    progress(len(wafers), len(wafers), "준비 끝")
    return cases, wafers, log


# ---------------------------------------------------------------------------
# 무늬 추천(참고용) — Color 사진을 Scan 배율로 줄여 예측 주변에서 가장 잘 맞는 자리
# ---------------------------------------------------------------------------
def _gray(path: Path):
    import cv2
    import numpy as np
    flags = cv2.IMREAD_GRAYSCALE | getattr(cv2, "IMREAD_IGNORE_ORIENTATION", 0)   # raw(앱 Scan 규약)
    a = cv2.imdecode(np.fromfile(str(path), dtype=np.uint8), flags)
    return None if a is None else a.astype(np.float32)


def _prep(a):
    import cv2
    a = cv2.GaussianBlur(a, (0, 0), 1.0)
    return cv2.magnitude(cv2.Sobel(a, cv2.CV_32F, 1, 0), cv2.Sobel(a, cv2.CV_32F, 0, 1))


def suggest(case: dict) -> Optional[dict]:
    """무늬 추천 ``{u, v, score, second, scale, orient, w, h, scales, orients}`` — 못 하면 None."""
    try:
        import cv2
        import numpy as np
    except ImportError:
        return None
    cand = case["cand"]
    if not case.get("cpx"):
        return None
    try:
        scan, col = _gray(cand.path), _gray(case["color"])
    except Exception:
        return None
    if scan is None or col is None:
        return None
    from ..coords import pixel_size, scan_image
    px = pixel_size.scan_pixel_size_xy_recipe(cand.path.parent, scan_image.tile_recipe(cand.path.name)) \
        or case["match"].pixel_xy
    (sx, sy), (cx, cy), (u, v) = px, case["cpx"], cand.uv
    rx, ry = SEARCH_UM / sx, SEARCH_UM / sy
    best, tries = None, {}
    for s in SCALES:
        tw, th = max(1, round(col.shape[1] * cx / sx * s)), max(1, round(col.shape[0] * cy / sy * s))
        tpl0 = _prep(cv2.resize(col, (tw, th), interpolation=cv2.INTER_AREA))
        x0, y0 = int(max(0, round(u - rx - tw / 2))), int(max(0, round(v - ry - th / 2)))
        x1, y1 = int(min(scan.shape[1], round(u + rx + tw / 2))), int(min(scan.shape[0], round(v + ry + th / 2)))
        win = _prep(scan[y0:y1, x0:x1])
        for k in range(len(ORIENTS)):
            if s != 1.0 and k != 0:
                continue
            tpl = np.ascontiguousarray((tpl0, np.fliplr(tpl0), np.flipud(tpl0), np.flipud(np.fliplr(tpl0)))[k])
            if min(tpl.shape) < 8 or tpl.shape[0] > win.shape[0] or tpl.shape[1] > win.shape[1]:
                continue
            r = cv2.matchTemplate(win, tpl, cv2.TM_CCOEFF_NORMED)
            _mn, sc, _ml, (bx, by) = cv2.minMaxLoc(r)
            m = max(8, min(tpl.shape) // 4)
            r[max(0, by - m):by + m + 1, max(0, bx - m):bx + m + 1] = -1
            tries[(s, k)] = sc
            if best is None or sc > best["score"]:
                best = {"u": x0 + bx + tw / 2.0, "v": y0 + by + th / 2.0, "score": float(sc),
                        "second": float(r.max()), "scale": s, "orient": ORIENTS[k], "w": tw, "h": th}
    if best:
        best["scales"] = " ".join(f"{a:.2f}:{tries.get((a, 0), float('nan')):.3f}" for a in SCALES)
        best["orients"] = " ".join(f"{ORIENTS[k]}:{tries.get((1.0, k), float('nan')):.3f}"
                                   for k in range(len(ORIENTS)))
    return best


# ---------------------------------------------------------------------------
# 결과
# ---------------------------------------------------------------------------
COLS = ("wafer", "color", "scan", "recipe", "color_px", "scan_px_x", "scan_px_y", "scan_w", "scan_h",
        "center_x", "center_y", "defect_x", "defect_y", "u_pred", "v_pred", "status",
        "u_click", "v_click", "du_click_px", "dv_click_px", "du_click_um", "dv_click_um",
        "u_auto", "v_auto", "auto_score", "auto_second", "auto_scale", "auto_orient",
        "auto_scales", "auto_orients", "n_candidates")


def row_of(case: dict, res: dict) -> dict:
    from ..coords import pixel_size, scan_image
    cand, m = case["cand"], case["match"]
    sx, sy = pixel_size.scan_pixel_size_xy_recipe(cand.path.parent, scan_image.tile_recipe(cand.path.name)) \
        or m.pixel_xy
    u, v = cand.uv
    r = {"wafer": case["wafer"], "color": case["color"].name, "scan": cand.path.name,
         "recipe": scan_image.tile_recipe(cand.path.name) or 1,
         "color_px": "/".join(f"{a:.6g}" for a in case["cpx"]) if case.get("cpx") else "",
         "scan_px_x": f"{sx:.7g}", "scan_px_y": f"{sy:.7g}", "scan_w": cand.size_wh[0], "scan_h": cand.size_wh[1],
         "center_x": f"{cand.center_xy[0]:.3f}", "center_y": f"{cand.center_xy[1]:.3f}",
         "defect_x": f"{m.defect_xy[0]:.3f}", "defect_y": f"{m.defect_xy[1]:.3f}",
         "u_pred": f"{u:.2f}", "v_pred": f"{v:.2f}", "status": res.get("status", "안 봄"),
         "n_candidates": len(m.candidates)}
    if res.get("click"):
        cu, cv = res["click"]
        r |= {"u_click": f"{cu:.2f}", "v_click": f"{cv:.2f}", "du_click_px": f"{cu - u:+.2f}",
              "dv_click_px": f"{cv - v:+.2f}", "du_click_um": f"{(cu - u) * sx:+.2f}",
              "dv_click_um": f"{(cv - v) * sy:+.2f}"}
    a = res.get("auto")
    if a:
        r |= {"u_auto": f"{a['u']:.2f}", "v_auto": f"{a['v']:.2f}", "auto_score": f"{a['score']:.3f}",
              "auto_second": f"{a['second']:.3f}", "auto_scale": a["scale"], "auto_orient": a["orient"],
              "auto_scales": a.get("scales", ""), "auto_orients": a.get("orients", "")}
    return r


def summary(rows: list) -> list:
    done = [r for r in rows if r.get("du_click_px")]
    out = [f"찍은 사진 {len(done)}장 / 보여 준 {len(rows)}장"]
    for k in ("du_click_px", "dv_click_px", "du_click_um", "dv_click_um"):
        vals = [float(r[k]) for r in done]
        if vals:
            out.append(f"  {k}: 중앙값 {st.median(vals):+.1f}  (최소 {min(vals):+.1f} · 최대 {max(vals):+.1f})")
    return out


def write_zip(dst: Path, cases: list, results: list, wafers: list, log: list) -> list:
    rows = [row_of(c, r) for c, r in zip(cases, results)]
    summ = summary(rows)
    with zipfile.ZipFile(dst, "w", zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("측정.tsv", "\t".join(COLS) + "\n" + "".join(
            "\t".join(str(r.get(c, "")) for c in COLS) + "\n" for r in rows))
        for d in wafers:
            _add_text(zf, d, f"검증/{d.name}")
        zf.writestr("보고.txt", "\n".join(summ + [""] + log) + "\n")
    return summ


def _add_text(zf, d: Path, arc: str, deep: bool = True) -> None:
    try:
        items = sorted(d.iterdir(), key=lambda p: p.name.lower())
    except OSError:
        return
    photos = []
    for p in items:
        if p.is_dir():
            if deep and p.name.lower() == "traindata":
                _add_text(zf, p, f"{arc}/{p.name}", deep=False)
            continue
        s = p.suffix.lower()
        if s in CONFIG.image_extensions:
            photos.append(p.name)
        elif s in _KEEP_SUFFIX and p.name != "사진목록.txt":
            try:
                if p.stat().st_size <= 30e6:
                    zf.write(p, f"{arc}/{p.name}")
            except OSError:
                pass
    if photos:
        zf.writestr(f"{arc}/사진목록.txt", "# 사진 파일명(사진 자체는 담지 않음)\n" + "\n".join(photos) + "\n")


class ScanCasePrepWorker(QThread):
    """찍을 사진 고르기를 백그라운드에서 — NAS 에서 Scan 머리를 수백 장 읽는다."""

    progress = pyqtSignal(int, int, str)
    done = pyqtSignal(list, list, list)     # (cases, wafers, log)
    failed = pyqtSignal(str)

    def __init__(self, root: Path, parent: Optional[QObject] = None) -> None:
        super().__init__(parent)
        self._root = Path(root)

    def run(self) -> None:  # type: ignore[override]
        try:
            self.done.emit(*prepare(self._root, self.progress.emit, self.isInterruptionRequested))
        except _Cancelled:
            self.failed.emit("")
        except Exception as e:
            _LOG.exception("Scan 찍기 준비 실패")
            self.failed.emit(repr(e))


__all__ = ["prepare", "suggest", "write_zip", "row_of", "summary", "ScanCasePrepWorker",
           "VIEW_UM", "COLS", "ORIENTS"]
