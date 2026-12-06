"""Scan image(300 µm Crop) 가 결함 자리에서 얼마나 어긋나는지 **직접 찍어서** 모은다(읽기 전용, 파일 하나로 돈다).

2026-12-05 현택님: T254 RDL2 SAO, 검증 4F-AOI-05 에서 Scan Crop 이 수십 px 어긋났다.  앱 식
(``coords/scan_image.py``: 사진 가운데 + (결함 X/Y − Scan 중심) ÷ 픽셀 크기)의 어느 재료가 틀렸는지
가리려면 '진짜 자리' 가 필요하다 — 그래서 사람이 찍는다.

화면: 왼쪽 = Color 사진(결함 모양), 오른쪽 = Scan 사진의 그 주변.
  빨강 + 와 네모 = 지금 앱이 자르는 가운데와 300 µm 범위.
  초록 점선 = Color 무늬가 가장 잘 맞는 자리(cv2 가 있을 때만, 참고용).
  **실제 결함을 마우스로 누른다**(주황 표시, 다시 누르면 옮겨짐).
키: Enter 다음 · A 초록 자리로 · S 안 보임(건너뛰기) · Backspace 이전 · 휠 · +/− 확대 · Esc 끝내고 저장.

이 파일 **하나로** 돈다 — 앱 코드를 불러오지 않는다(앱 식은 아래에 그대로 옮겨 두었고, 저장소 테스트
``test_collect_scan_offset`` 이 앱 결과와 같은지 대조한다).  필요한 것: PyQt6(앱 파이썬에 있음).
cv2 · numpy 는 있으면 초록 추천을 띄운다.

모으는 것(zip, 바탕화면 ``Scan어긋남``): 찍은 자리 · 앱 예측 · 초록 추천(``측정.tsv``), 웨이퍼 폴더의 글자
파일 · die 목록(사진은 이름만), 기준 KLA 폴더의 정보파일과 Wafer map 칸 점검(``KLA맵점검.tsv``),
KLA Slot ↔ Camtek ActiveSlot 대조(``슬롯번호대조.tsv``).  원본은 아무것도 바꾸지 않는다.

사용법: 더블클릭(아래 기본 경로, 없으면 폴더를 묻는다) 또는
    python collect_scan_offset.py "<검증 폴더>" [--kla "<KLA LOT 폴더>"]
"""

from __future__ import annotations

import argparse
import math
import os
import re
import statistics as st
import sys
import zipfile
from datetime import datetime
from pathlib import Path
from typing import Optional

DEFAULT_VAL = r"I:\4F-AOI-05\Scanresult\T254_RDL2_SAO\Setup1\FGC_4F_AOI05"
DEFAULT_KLA = r"T:\2026-12-04\T254.INT425@6322"

MAX_WAFERS = 4            # 웨이퍼 폴더 몇 개까지
PER_WAFER = 10            # 웨이퍼마다 찍을 Color 사진 수(목록에서 고르게)
CROP_SIDE_UM = 300.0      # 앱 Crop 한 변
VIEW_UM = 500.0           # 처음 보여 줄 Scan 범위(한 변)
SEARCH_UM = 250.0         # 초록 추천을 찾는 반경
SCALES = (0.90, 0.95, 1.00, 1.05, 1.10)
ORIENTS = ("그대로", "좌우반전", "상하반전", "180도")
IMAGE_EXT = {".jpg", ".jpeg", ".png", ".bmp", ".tif", ".tiff", ".gif"}
KEEP_SUFFIX = {".ini", ".txt", ".md", ".xml", ".csv"}
KEEP_NAMES = {"dielut.dat", "s_dielocation.dat"}
MAX_FILE_MB = 30


# ===========================================================================
# 앱 식 — aoi_verification/app/coords/scan_image.py · pixel_size.py · camtek_ini.py 를 그대로 옮김
# ===========================================================================
def decode_ini_bytes(data: bytes) -> str:
    if data[:2] in (b"\xff\xfe", b"\xfe\xff"):
        try:
            return data.decode("utf-16")
        except ValueError:
            pass
    try:
        return data.decode("utf-8-sig")
    except UnicodeDecodeError:
        return data.decode("utf-8", errors="replace")


def read_text(p: Path) -> Optional[str]:
    try:
        return decode_ini_bytes(p.read_bytes())
    except OSError:
        return None


_INI_NAMES = ("ColorImageGrabingInfo.ini", "ColorImageGrabinginfo.ini")
_KEY_PAT = re.compile(r'^(\w+)[ \t]*=[ \t]*(.+)$', re.MULTILINE)
_SECTION_PAT = re.compile(r'\[([^\]]+)\]')
_DOTTED_PAT = re.compile(r'^(\d+(?:\.\d+)?)\.(\d+(?:\.\d+)?)\.')


def _num(kv: dict, key: str) -> Optional[float]:
    try:
        f = float(kv[key])
    except (KeyError, ValueError):
        return None
    return f if math.isfinite(f) else None


def ini_sections(folder: Path) -> dict:
    """{stem(소문자): {"xy": (X, Y) | None, "cpx": (PixelSizeX, Y) | None, "recipe": int}}."""
    ini = next((folder / n for n in _INI_NAMES if (folder / n).exists()), None)
    text = (read_text(ini) or "") if ini else ""
    parts = _SECTION_PAT.split(text)
    out = {}
    it = iter(parts[1:])
    for name, content in zip(it, it):
        kv = {k.upper(): v.strip() for k, v in _KEY_PAT.findall(content)}
        x = _num(kv, "X") if _num(kv, "X") is not None else _num(kv, "FAULTX")
        y = _num(kv, "Y") if _num(kv, "Y") is not None else _num(kv, "FAULTY")
        px, py = _num(kv, "PIXELSIZEX"), _num(kv, "PIXELSIZEY")
        out[Path(name.strip()).stem.lower()] = {
            "xy": (x, y) if x is not None and y is not None else None,
            "cpx": (px, py if py is not None else px) if px else None,
            "recipe": int(_num(kv, "RECIPENUMBER") or 0)}
    return out


def dotted_xy(name: str) -> Optional[tuple]:
    m = _DOTTED_PAT.match(name)
    return (float(m.group(1)), float(m.group(2))) if m else None


_PX_SOURCES = (("Params_WaferInfo.ini", "RefPixelSizeX", "RefPixelSizeY"),
               ("TrainData/Die.ini", "PixelSize_X", "PixelSize_Y"),
               ("ProductInfo.ini", "Scan2DPixelSize", None),
               ("RecipesInfo.ini", "Scan2DPixelSize", None))


def _read_key(path: Path, key: str) -> Optional[float]:
    txt = read_text(path)
    m = re.search(r"(?im)^\s*" + re.escape(key) + r"\s*=\s*([-\d.eE]+)", txt) if txt else None
    try:
        v = float(m.group(1)) if m else None
    except ValueError:
        return None
    return v if v is not None and 0.05 <= v <= 5.0 else None


def pixel_xy(folder: Path, recipe: Optional[int]) -> Optional[tuple]:
    """Scan 픽셀 크기 — 레시피 1(또는 번호 없음)은 폴더 값, N ≥ 2 는 ``Recipe{N}-`` 파일 값(없으면 None)."""
    for rel, kx, ky in _PX_SOURCES:
        if recipe is not None and recipe > 1:
            if "/" in rel:
                continue
            rel = f"Recipe{recipe}-{rel}"
        x = _read_key(folder / rel, kx)
        if x is None:
            continue
        y = _read_key(folder / rel, ky) if ky else None
        return (x, y if y is not None else x)
    return None


def tile_recipe(name: str) -> Optional[int]:
    toks = Path(name).stem.split(".")
    if len(toks) >= 2 and toks[-2].lower() == "t" and toks[-1].isdigit():
        return int(toks[-1])
    return None


def is_scan_name(name: str) -> bool:
    toks = Path(name).stem.split(".")

    def isnum(t):
        try:
            float(t)
            return True
        except ValueError:
            return False
    if len(toks) == 4 and not toks[3].isdigit():
        return False
    return len(toks) in (3, 4) and toks[2].lower() == "t" and isnum(toks[0]) and isnum(toks[1])


def _safe_name(name: str) -> bool:
    return bool(name) and name not in (".", "..") and not any(c in name for c in "/\\:\0") \
        and not name.startswith("..")


def parse_manifest(text: str) -> list:
    lines = [ln.strip() for ln in text.splitlines() if ln.strip()]
    if not lines:
        return []
    k, _, v = lines[0].partition("=")
    if k.strip().lower() != "version" or v.strip() != "1":
        return []
    seen, conflict = {}, set()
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
        key = name.casefold()
        if key in seen and seen[key][1:] != (x, y):
            conflict.add(key)
        seen.setdefault(key, (name, x, y))
    return [v for k, v in seen.items() if k not in conflict]


def jpeg_size(path: Path) -> Optional[tuple]:
    """JPEG 머리에서 (W, H) — 디코드하지 않는다(EXIF 회전 없는 원래 크기)."""
    try:
        with open(path, "rb") as f:
            if f.read(2) != b"\xff\xd8":
                return None
            while True:
                b = f.read(1)
                while b and b != b"\xff":
                    b = f.read(1)
                while b == b"\xff":
                    b = f.read(1)
                if not b:
                    return None
                m = b[0]
                if m in (0xD8, 0x01) or 0xD0 <= m <= 0xD7:
                    continue
                n = int.from_bytes(f.read(2), "big")
                if 0xC0 <= m <= 0xCF and m not in (0xC4, 0xC8, 0xCC):
                    seg = f.read(5)
                    return (int.from_bytes(seg[3:5], "big"), int.from_bytes(seg[1:3], "big"))
                f.seek(n - 2, 1)
    except OSError:
        return None


def scan_uv(defect, center, wh, px):
    return (wh[0] / 2.0 + (defect[0] - center[0]) / px[0], wh[1] / 2.0 + (defect[1] - center[1]) / px[1])


def crop_box(uv, px, side=CROP_SIDE_UM):
    cw, ch = max(1, round(side / px[0])), max(1, round(side / px[1]))
    return (math.floor(uv[0] - cw / 2.0 + 0.5), math.floor(uv[1] - ch / 2.0 + 0.5), cw, ch)


def scan_rows(folder: Path) -> tuple:
    """(행들, 폴더 픽셀 크기) — 행 = (경로, 중심, (W, H), 그 Scan 레시피 픽셀 크기)."""
    text = read_text(folder / "ScanResultImageList.txt")
    if text is None:
        return [], None
    try:
        real = {e.name.casefold(): Path(e.path) for e in os.scandir(folder)}
    except OSError:
        return [], None
    rows = []
    px_cache: dict = {}
    for name, x, y in parse_manifest(text):
        p = real.get(name.casefold())
        wh = jpeg_size(p) if p is not None else None
        if wh is None:
            continue
        n = tile_recipe(p.name)
        if n not in px_cache:
            px_cache[n] = pixel_xy(folder, n)
        rows.append((p, (x, y), wh, px_cache[n]))
    base = pixel_xy(folder, None) or next((r[3] for r in rows if r[3]), None)
    return rows, base


def rank(defect, rows) -> list:
    """앱 :func:`scan_image.rank_candidates` — coverage ↓ → 정규화 중심 거리 ↑ → 이름."""
    out = []
    for path, center, (w, h), px in rows:
        if w <= 0 or h <= 0 or px is None:
            continue
        u, v = scan_uv(defect, center, (w, h), px)
        if not (0.0 <= u < w and 0.0 <= v < h):
            continue
        box = crop_box((u, v), px)
        ix = max(0, min(box[0] + box[2], w) - max(box[0], 0))
        iy = max(0, min(box[1] + box[3], h) - max(box[1], 0))
        cov = ix * iy / float(box[2] * box[3])
        dist = ((u - w / 2) / (w / 2)) ** 2 + ((v - h / 2) / (h / 2)) ** 2
        out.append(((-cov, dist, path.name.casefold(), path.name),
                    {"scan": path, "center": center, "wh": (w, h), "px": px, "uv": (u, v), "box": box}))
    out.sort(key=lambda t: t[0])
    return [c for _k, c in out]


# ===========================================================================
# 찍을 사진 고르기
# ===========================================================================
def wafer_dirs(root: Path) -> list:
    out, todo = [], [(root, 0)]
    while todo:
        d, depth = todo.pop(0)
        if any((d / n).is_file() for n in _INI_NAMES):
            out.append(d)
            continue
        if depth < 2:
            try:
                todo.extend((s, depth + 1) for s in sorted(d.iterdir(), key=lambda p: p.name.lower())
                            if s.is_dir())
            except OSError:
                pass
    return out


def cases_for(folder: Path, per: int = PER_WAFER, log: Optional[list] = None) -> list:
    """웨이퍼 폴더 → 찍을 사진들(앱과 같은 Crop 예측 포함)."""
    log = log if log is not None else []
    secs = ini_sections(folder)
    rows, base = scan_rows(folder)
    if not rows:
        log.append(f"  {folder.name}: Scan 목록(ScanResultImageList.txt) 없음 · 읽을 Scan 없음")
        return []
    if base is None:
        log.append(f"  {folder.name}: Scan 픽셀 크기를 못 읽음")
        return []
    try:
        colors = sorted((p for p in folder.iterdir() if p.suffix.lower() in IMAGE_EXT
                         and ".c." in p.name.lower() and not is_scan_name(p.name)),
                        key=lambda p: p.name.lower())
    except OSError:
        return []
    out = []
    for p in colors:
        sec = secs.get(p.stem.lower(), {})
        xy = sec.get("xy") or dotted_xy(p.name)
        if xy is None:
            continue
        cands = rank(xy, rows)
        if not cands:
            continue
        out.append({"wafer": folder.name, "folder": folder, "color": p, "defect": xy,
                    "cpx": sec.get("cpx"), "recipe": sec.get("recipe", 0),
                    "n_cand": len(cands), **cands[0]})
    if not out:
        log.append(f"  {folder.name}: Scan 안에 든 Color 사진 없음")
        return []
    step = max(1, len(out) // per)
    return out[::step][:per]


# ===========================================================================
# 초록 추천 — Color 무늬를 Scan 배율로 줄여 예측 주변에서 찾는다(cv2 · numpy 있을 때만)
# ===========================================================================
def _gray(path: Path):
    import cv2
    import numpy as np
    flags = cv2.IMREAD_GRAYSCALE | getattr(cv2, "IMREAD_IGNORE_ORIENTATION", 0)   # raw(앱 규약)
    a = cv2.imdecode(np.fromfile(str(path), dtype=np.uint8), flags)
    return None if a is None else a.astype(np.float32)


def _prep(a):
    import cv2
    a = cv2.GaussianBlur(a, (0, 0), 1.0)
    return cv2.magnitude(cv2.Sobel(a, cv2.CV_32F, 1, 0), cv2.Sobel(a, cv2.CV_32F, 0, 1))


def suggest(case: dict) -> Optional[dict]:
    """초록 추천 ``{u, v, score, second, scale, orient, w, h}``.  못 하면 None."""
    try:
        import cv2
        import numpy as np
    except ImportError:
        return None
    if not case.get("cpx"):
        return None
    scan, col = _gray(case["scan"]), _gray(case["color"])
    if scan is None or col is None:
        return None
    (sx, sy), (cx, cy), (u, v) = case["px"], case["cpx"], case["uv"]
    rx, ry = SEARCH_UM / sx, SEARCH_UM / sy
    best = None
    tries = {}
    for s in SCALES:
        tw, th = max(1, round(col.shape[1] * cx / sx * s)), max(1, round(col.shape[0] * cy / sy * s))
        tpl0 = _prep(cv2.resize(col, (tw, th), interpolation=cv2.INTER_AREA))
        x0, y0 = int(max(0, round(u - rx - tw / 2))), int(max(0, round(v - ry - th / 2)))
        x1 = int(min(scan.shape[1], round(u + rx + tw / 2)))
        y1 = int(min(scan.shape[0], round(v + ry + th / 2)))
        win = _prep(scan[y0:y1, x0:x1])
        for k in range(len(ORIENTS)):
            if s != 1.0 and k != 0:
                continue
            tpl = np.ascontiguousarray((tpl0, np.fliplr(tpl0), np.flipud(tpl0),
                                        np.flipud(np.fliplr(tpl0)))[k])
            if tpl.shape[0] < 8 or tpl.shape[1] < 8 or tpl.shape[0] > win.shape[0] \
                    or tpl.shape[1] > win.shape[1]:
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


# ===========================================================================
# KLA 점검 · 슬롯 번호 대조(글자 파일만 읽는다)
# ===========================================================================
_NON_INFO = (".jpg", ".jpeg", ".pass", ".ini", ".py", ".db", ".png", ".bmp", ".tif", ".tiff")


def kla_info_text(d: Path) -> Optional[tuple]:
    try:
        files = sorted((p for p in d.iterdir() if p.suffix.lower() not in _NON_INFO
                        and not p.name.startswith(".") and p.is_file()),
                       key=lambda p: (p.suffix.lower() != ".001", p.name.lower()))
    except OSError:
        return None
    for p in files:
        t = read_text(p) if p.stat().st_size < MAX_FILE_MB * 1e6 else None
        if t and ("WaferID" in t or "SampleTestPlan" in t):
            return p, t
    return None


def kla_check(d: Path, text: str) -> str:
    """검사 목록 수 · 원 안 계산 격자 수 · 계산에만 있는 칸 · 결함 수 · 목록 밖 결함 수."""
    g = lambda pat: re.search(pat, text, re.I | re.M)   # noqa: E731
    pm, cm, sm = (g(r"DiePitch\s+(\S+)\s+([\d.eE+\-]+)"), g(r"SampleCenterLocation\s+(\S+)\s+([\d.eE+\-]+)"),
                  g(r"SampleSize\s+\d+\s+([\d.eE+\-]+)"))
    wid = g(r'WaferID\s+"([^"]*)"')
    slot = g(r"^\s*Slot\s+(\d+)\s*;")
    plan = set()
    for _n, body in re.findall(r"SampleTestPlan\s+(\d+)(.*?);", text, re.I | re.S):
        plan |= {(int(a), int(b)) for a, b in re.findall(r"(-?\d+)\s+(-?\d+)", body)}
    calc = set()
    if pm and cm:
        px, py = float(pm.group(1)), float(pm.group(2))
        cx, cy = float(cm.group(1)), float(cm.group(2))
        r = float(sm.group(1)) * 500.0 if sm else 150000.0          # SampleSize mm → 반지름 µm
        r2 = r * r
        ni, nj = int(r / px) + 2, int(r / py) + 2
        for i in range(-ni, ni + 1):
            for j in range(-nj, nj + 1):
                if all((i * px + a * px - cx) ** 2 + (j * py + b * py - cy) ** 2 <= r2
                       for a in (0, 1) for b in (0, 1)):
                    calc.add((i, j))
    spec = g(r"DefectRecordSpec\s+\d+\s+([^;]*);")
    cols = spec.group(1).split() if spec else []
    n = off = 0
    if "XINDEX" in cols and "YINDEX" in cols:
        ix, iy = cols.index("XINDEX"), cols.index("YINDEX")
        for ln in re.findall(r"^[ \t]*\d+[ \t]+[-\d.]+[ \t]+[-\d.]+[^\n;]*", text, re.M):
            t = ln.split()
            if len(t) > max(ix, iy):
                try:
                    c = (int(t[ix]), int(t[iy]))
                except ValueError:
                    continue
                n += 1
                off += bool(plan) and c not in plan
    return (f"{d.name}\t{wid.group(1) if wid else ''}\t{slot.group(1) if slot else ''}\t{len(plan)}\t"
            f"{len(calc)}\t{len(calc - plan) if plan else ''}\t{n}\t{off}")


def semi_id_ok(name) -> bool:
    """WaferID 끝 두 글자 SEMI 체크 문자(앱 ``models.slot.semi_id_ok`` 와 같은 계산)."""
    s = str(name).strip().upper()
    if len(s) < 8 or not ("A" <= s[-2] <= "H" and "0" <= s[-1] <= "7"):
        return False
    v = 0
    for c in s[:-2] + "A0":
        v = (v * 8 + ord(c) - 32) % 59
    v = (59 - v) % 59
    return s[-2:] == "ABCDEFGH"[v // 8] + str(v % 8)


def active_slot(d: Path) -> Optional[str]:
    t = read_text(d / "WaferInfo.ini")
    m = re.search(r"(?im)^\s*ActiveSlot\s*=\s*(\d+)\s*$", t) if t else None
    return m.group(1) if m else None


# ===========================================================================
# 저장
# ===========================================================================
COLS = ("wafer", "color", "scan", "recipe", "color_px", "scan_px_x", "scan_px_y", "scan_w", "scan_h",
        "center_x", "center_y", "defect_x", "defect_y", "u_pred", "v_pred", "status",
        "u_click", "v_click", "du_click_px", "dv_click_px", "du_click_um", "dv_click_um",
        "u_auto", "v_auto", "auto_score", "auto_second", "auto_scale", "auto_orient",
        "auto_scales", "auto_orients", "n_candidates")


def row_of(case: dict, res: dict) -> dict:
    (u, v), (sx, sy) = case["uv"], case["px"]
    r = {"wafer": case["wafer"], "color": case["color"].name, "scan": case["scan"].name,
         "recipe": tile_recipe(case["scan"].name) or 1,
         "color_px": "/".join(f"{a:.6g}" for a in case["cpx"]) if case.get("cpx") else "",
         "scan_px_x": f"{sx:.7g}", "scan_px_y": f"{sy:.7g}", "scan_w": case["wh"][0], "scan_h": case["wh"][1],
         "center_x": f"{case['center'][0]:.3f}", "center_y": f"{case['center'][1]:.3f}",
         "defect_x": f"{case['defect'][0]:.3f}", "defect_y": f"{case['defect'][1]:.3f}",
         "u_pred": f"{u:.2f}", "v_pred": f"{v:.2f}", "status": res.get("status", "안 봄"),
         "n_candidates": case["n_cand"]}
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


def _add_files(zf, d: Path, arc: str, keep_all: bool = False, deep: bool = True) -> None:
    try:
        items = sorted(d.iterdir(), key=lambda p: p.name.lower())
    except OSError:
        return
    photos = []
    for p in items:
        if p.is_dir():
            if deep:
                _add_files(zf, p, f"{arc}/{p.name}", keep_all, deep=False)
            continue
        n = p.name.casefold()
        if p.suffix.lower() in IMAGE_EXT:
            photos.append(p.name)
            continue
        if n == "thumbs.db" or p.suffix.lower() == ".zip":
            continue
        if not keep_all and p.suffix.lower() not in KEEP_SUFFIX and n not in KEEP_NAMES:
            continue
        if p.stat().st_size / 1e6 <= MAX_FILE_MB:
            zf.write(p, f"{arc}/{p.name}")
    if photos:
        zf.writestr(f"{arc}/사진목록.txt", "# 사진 파일명(사진 자체는 담지 않음)\n" + "\n".join(photos) + "\n")


def write_zip(dst: Path, cases: list, results: list, wafers: list, kla_root: Optional[Path],
              log: list) -> list:
    rows = [row_of(c, r) for c, r in zip(cases, results)]
    summ = summary(rows)
    with zipfile.ZipFile(dst, "w", zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("측정.tsv", "\t".join(COLS) + "\n" + "".join(
            "\t".join(str(r.get(c, "")) for c in COLS) + "\n" for r in rows))
        for d in wafers:
            _add_files(zf, d, f"검증/{d.name}")
        kla_lines = ["folder\twafer_id\tslot\tplan\tcomputed\tcomputed_only\tdefects\toff_plan"]
        slot_lines = ["wafer_id\tkla_folder\tkla_slot\tcamtek_folder\tactive_slot\tsame\tid_checksum_ok"]
        cam = {d.name.strip().upper(): d for d in wafers}
        if kla_root and kla_root.is_dir():
            for d in sorted((p for p in kla_root.iterdir() if p.is_dir()), key=lambda p: p.name.lower()):
                got = kla_info_text(d)
                if not got:
                    continue
                info, text = got
                zf.write(info, f"KLA/{d.name}/{info.name}")
                kla_lines.append(kla_check(d, text))
                wid = re.search(r'WaferID\s+"([^"]*)"', text)
                slot = re.search(r"(?m)^\s*Slot\s+(\d+)\s*;", text)
                if wid:
                    cd = cam.get(wid.group(1).strip().upper())
                    act = active_slot(cd) if cd else None
                    ks = slot.group(1) if slot else None
                    same = "" if not (ks and act) else ("같음" if ks == act else "다름")
                    slot_lines.append(f"{wid.group(1)}\t{d.name}\t{ks or ''}\t{cd.name if cd else ''}\t"
                                      f"{act or ''}\t{same}\t{semi_id_ok(wid.group(1))}")
        zf.writestr("KLA맵점검.tsv", "\n".join(kla_lines) + "\n")
        zf.writestr("슬롯번호대조.tsv", "\n".join(slot_lines) + "\n")
        zf.writestr("수집_보고.txt", "\n".join(summ + [""] + log) + "\n")
    return summ


# ===========================================================================
# 화면
# ===========================================================================
def make_window(cases: list, wafers: list, kla_root: Optional[Path], out_dir: Path, log: list):
    """찍는 창 — ``run_gui`` 가 띄우고, 테스트는 바로 만든다."""
    from PyQt6.QtCore import QPointF, QRectF, Qt
    from PyQt6.QtGui import QColor, QImageReader, QPainter, QPen
    from PyQt6.QtWidgets import QHBoxLayout, QLabel, QMessageBox, QPushButton, QVBoxLayout, QWidget

    def load(p: Path):
        r = QImageReader(str(p))
        r.setAutoTransform(False)                 # EXIF 회전 없이(앱 규약)
        return r.read()

    class ColorView(QWidget):
        def __init__(self):
            super().__init__()
            self.img = None
            self.setMinimumSize(320, 260)

        def paintEvent(self, _e):
            p = QPainter(self)
            p.fillRect(self.rect(), QColor("#202225"))
            if self.img is None or self.img.isNull():
                return
            s = min(self.width() / self.img.width(), self.height() / self.img.height())
            w, h = self.img.width() * s, self.img.height() * s
            r = QRectF((self.width() - w) / 2, (self.height() - h) / 2, w, h)
            p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
            p.drawImage(r, self.img)
            p.setPen(QPen(QColor("#33d6ff"), 2))
            c = r.center()
            for dx, dy in ((-14, 0), (14, 0), (0, -14), (0, 14)):
                p.drawLine(QPointF(c.x() + dx * 0.4, c.y() + dy * 0.4), QPointF(c.x() + dx, c.y() + dy))

    class ScanView(QWidget):
        def __init__(self, owner):
            super().__init__()
            self.owner = owner
            self.img = None
            self.case = None
            self.view_um = VIEW_UM
            self.setMinimumSize(420, 360)
            self.setCursor(Qt.CursorShape.CrossCursor)

        def _map(self):
            """(배율 s, 보기 왼쪽 위 u0, v0, 화면 원점 ox, oy)."""
            (u, v), (sx, sy) = self.case["uv"], self.case["px"]
            hw, hh = self.view_um / 2 / sx, self.view_um / 2 / sy
            s = min(self.width() / (2 * hw), self.height() / (2 * hh))
            return s, u - self.width() / 2 / s, v - self.height() / 2 / s

        def to_scan(self, x, y):
            s, u0, v0 = self._map()
            return u0 + x / s, v0 + y / s

        def to_widget(self, u, v):
            s, u0, v0 = self._map()
            return QPointF((u - u0) * s, (v - v0) * s)

        def paintEvent(self, _e):
            p = QPainter(self)
            p.fillRect(self.rect(), QColor("#3a3a3a"))
            if self.case is None or self.img is None or self.img.isNull():
                return
            s, u0, v0 = self._map()
            src = QRectF(u0, v0, self.width() / s, self.height() / s).intersected(
                QRectF(0, 0, self.img.width(), self.img.height()))
            if not src.isEmpty():
                p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, s < 1)
                dst = QRectF(self.to_widget(src.left(), src.top()), self.to_widget(src.right(), src.bottom()))
                p.drawImage(dst, self.img, src)
            u, v = self.case["uv"]
            bx, by, bw, bh = self.case["box"]
            p.setPen(QPen(QColor("#ff3b30"), 1.5))
            p.drawRect(QRectF(self.to_widget(bx, by), self.to_widget(bx + bw, by + bh)))
            c = self.to_widget(u, v)
            p.setPen(QPen(QColor("#ff3b30"), 2))
            p.drawLine(QPointF(c.x() - 12, c.y()), QPointF(c.x() + 12, c.y()))
            p.drawLine(QPointF(c.x(), c.y() - 12), QPointF(c.x(), c.y() + 12))
            res = self.owner.results[self.owner.i]
            a = res.get("auto")
            if a:
                pen = QPen(QColor("#34c759"), 2, Qt.PenStyle.DashLine)
                p.setPen(pen)
                p.drawRect(QRectF(self.to_widget(a["u"] - a["w"] / 2, a["v"] - a["h"] / 2),
                                  self.to_widget(a["u"] + a["w"] / 2, a["v"] + a["h"] / 2)))
            if res.get("click"):
                k = self.to_widget(*res["click"])
                p.setPen(QPen(QColor("#ff9f0a"), 3))
                p.drawEllipse(k, 11, 11)
                p.drawLine(QPointF(k.x() - 18, k.y()), QPointF(k.x() + 18, k.y()))
                p.drawLine(QPointF(k.x(), k.y() - 18), QPointF(k.x(), k.y() + 18))

        def mousePressEvent(self, e):
            if self.case is not None and e.button() == Qt.MouseButton.LeftButton:
                pos = e.position()
                self.owner.set_click(self.to_scan(pos.x(), pos.y()))

        def wheelEvent(self, e):
            self.zoom(1 / 1.25 if e.angleDelta().y() > 0 else 1.25)

        def zoom(self, f):
            self.view_um = min(3000.0, max(60.0, self.view_um * f))
            self.update()

    class Win(QWidget):
        def __init__(self):
            super().__init__()
            self.setWindowTitle("Scan 어긋남 — 실제 결함 자리를 눌러 주세요")
            self.cases, self.results, self.i, self.saved = cases, [{} for _ in cases], 0, None
            self.info = QLabel()
            self.info.setWordWrap(True)
            self.color, self.scan = ColorView(), ScanView(self)
            mid = QHBoxLayout()
            left = QVBoxLayout()
            left.addWidget(QLabel("Color 사진 — 결함 모양 확인(하늘색 + = 사진 가운데)"))
            left.addWidget(self.color, 1)
            right = QVBoxLayout()
            right.addWidget(QLabel("Scan — 실제 결함을 누르세요 · 빨강 = 지금 앱 Crop · 초록 점선 = 무늬 추천 · 주황 = 내가 누른 자리"))
            right.addWidget(self.scan, 1)
            mid.addLayout(left, 2)
            mid.addLayout(right, 3)
            self.b_prev, self.b_skip = QPushButton("◀ 이전 (Backspace)"), QPushButton("안 보여요 · 건너뛰기 (S)")
            self.b_auto, self.b_next = QPushButton("초록 자리로 (A)"), QPushButton("다음 ▶ (Enter)")
            self.b_done = QPushButton("끝내고 저장 (Esc)")
            for b, f in ((self.b_prev, self.prev), (self.b_skip, self.skip), (self.b_auto, self.take_auto),
                         (self.b_next, self.next), (self.b_done, self.finish)):
                b.clicked.connect(f)
                b.setFocusPolicy(Qt.FocusPolicy.NoFocus)
            bar = QHBoxLayout()
            for b in (self.b_prev, self.b_skip, self.b_auto):
                bar.addWidget(b)
            bar.addStretch(1)
            bar.addWidget(QLabel("휠 · +/− 확대"))
            bar.addWidget(self.b_next)
            bar.addWidget(self.b_done)
            lay = QVBoxLayout(self)
            lay.addWidget(self.info)
            lay.addLayout(mid, 1)
            lay.addLayout(bar)
            self.resize(1500, 860)
            self.show_case()

        def show_case(self):
            c, res = self.cases[self.i], self.results[self.i]
            self.color.img, self.scan.img, self.scan.case = load(c["color"]), load(c["scan"]), c
            if "auto" not in res:
                res["auto"] = suggest(c)
            a = res.get("auto")
            self.b_auto.setEnabled(bool(a))
            done = sum(1 for r in self.results if r.get("click"))
            auto = (f" · 초록 추천 점수 {a['score']:.2f}" + (f" (배율 {a['scale']} · {a['orient']})"
                    if (a['scale'], a['orient']) != (1.0, "그대로") else "")) if a else ""
            self.info.setText(f"<b>{self.i + 1} / {len(self.cases)}</b>  (찍음 {done})   "
                              f"웨이퍼 {c['wafer']} · Color {c['color'].name} · Scan {c['scan'].name}"
                              f" · 픽셀 {c['px'][0]:.4g} µm{auto}")
            self.color.update()
            self.scan.update()

        def set_click(self, uv):
            self.results[self.i]["click"] = uv
            self.results[self.i]["status"] = "찍음"
            self.show_case()

        def take_auto(self):
            a = self.results[self.i].get("auto")
            if a:
                self.results[self.i]["click"] = (a["u"], a["v"])
                self.results[self.i]["status"] = "초록 수락"
                self.next()

        def skip(self):
            self.results[self.i].pop("click", None)
            self.results[self.i]["status"] = "안 보임"
            self.next()

        def next(self):
            if self.i + 1 < len(self.cases):
                self.i += 1
                self.show_case()
            else:
                self.finish()

        def prev(self):
            if self.i > 0:
                self.i -= 1
                self.show_case()

        def keyPressEvent(self, e):
            k = e.key()
            acts = {Qt.Key.Key_Return: self.next, Qt.Key.Key_Enter: self.next, Qt.Key.Key_S: self.skip,
                    Qt.Key.Key_A: self.take_auto, Qt.Key.Key_Backspace: self.prev, Qt.Key.Key_Escape: self.finish,
                    Qt.Key.Key_Plus: lambda: self.scan.zoom(1 / 1.25), Qt.Key.Key_Equal: lambda: self.scan.zoom(1 / 1.25),
                    Qt.Key.Key_Minus: lambda: self.scan.zoom(1.25)}
            (acts.get(k) or (lambda: super(Win, self).keyPressEvent(e)))()

        def finish(self):
            if self.saved is None:
                out_dir.mkdir(parents=True, exist_ok=True)
                dst = out_dir / f"Scan어긋남_{datetime.now():%Y%m%d_%H%M%S}.zip"
                summ = write_zip(dst, self.cases, self.results, wafers, kla_root, log)
                self.saved = dst
                QMessageBox.information(self, "Scan 어긋남", "\n".join(summ) +
                                        f"\n\n저장했습니다: {dst}\nzip 을 대화에 올려 주세요.")
                try:
                    os.startfile(str(out_dir))            # type: ignore[attr-defined]  (Windows)
                except Exception:
                    pass
            self.close()

        def closeEvent(self, e):
            if self.saved is None and any(r.get("status") for r in self.results):
                self.finish()
                return
            super().closeEvent(e)

    return Win()


def run_gui(val_root: Optional[Path], kla_root: Optional[Path], out_dir: Path) -> int:
    try:
        from PyQt6.QtWidgets import QApplication, QFileDialog, QMessageBox, QProgressDialog
    except ImportError:
        print(f"이 파이썬에는 PyQt6 가 없습니다: {sys.executable}\n앱을 돌리는 파이썬으로 실행해 주세요.")
        return 2
    app = QApplication.instance() or QApplication(sys.argv)
    if val_root is None or not val_root.is_dir():
        pick = QFileDialog.getExistingDirectory(None, "검증(Camtek) 폴더 — 웨이퍼 폴더나 그 위 폴더")
        if not pick:
            return 1
        val_root = Path(pick)
    if kla_root is not None and not kla_root.is_dir():
        pick = QFileDialog.getExistingDirectory(None, "기준 KLA LOT 폴더(없으면 취소)")
        kla_root = Path(pick) if pick else None

    log = [f"수집 {datetime.now():%Y-%m-%d %H:%M}", f"검증: {val_root}", f"KLA: {kla_root}", ""]
    wafers = wafer_dirs(val_root)[:MAX_WAFERS]
    prog = QProgressDialog()
    prog.setWindowTitle("Scan 어긋남")
    prog.setCancelButton(None)
    prog.setRange(0, max(1, len(wafers)))
    prog.setMinimumDuration(0)
    cases: list = []
    for k, d in enumerate(wafers):
        prog.setLabelText(f"{d.name} 읽는 중… ({k + 1}/{len(wafers)})")
        prog.setValue(k)
        app.processEvents()
        cases += cases_for(d, log=log)
    prog.close()
    if not cases:
        QMessageBox.warning(None, "Scan 어긋남", "찍을 사진을 못 찾았습니다.\n\n" + "\n".join(log))
        return 1

    w = make_window(cases, wafers, kla_root, out_dir, log)
    w.show()
    app._scan_win = w                                    # 창이 GC 되지 않게
    return app.exec()


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="Scan Crop 어긋남을 직접 찍어 모은다")
    ap.add_argument("val", nargs="?", default=DEFAULT_VAL)
    ap.add_argument("--kla", default=DEFAULT_KLA)
    ap.add_argument("--out", default=str(Path.home() / "Desktop" / "Scan어긋남"))
    a = ap.parse_args(argv)
    return run_gui(Path(a.val), Path(a.kla) if a.kla else None, Path(a.out))


if __name__ == "__main__":
    try:
        code = main()
    except Exception as exc:                      # 더블클릭 창이 바로 닫히지 않게
        import traceback
        traceback.print_exc()
        print(f"\n오류: {exc!r}")
        input("엔터를 누르면 닫힙니다.")
        code = 1
    sys.exit(code)
