"""앱 점검이 앱에 넣는 폴더 — ``dev/`` 의 받은 자료(INI · 정보파일 · Defect 기록)에 합성 사진을 채워 만든다.

사진은 이름으로만 정해져 몇 번을 만들어도 같다.  원본 사진은 저장소에 없다(CLAUDE.md 사진 파일 정책).
"""
from __future__ import annotations

import itertools
import re
import shutil
import struct
import zlib
from pathlib import Path

LIST = "사진목록.txt"
SCAN_LIST = "ScanResultImageList.txt"


def photo(name: str, size=(640, 480), again: int = 0) -> bytes:
    """배선 무늬 위에 Defect 하나.  ``again`` = 같은 자리를 다시 찍은 사진(조금 밀리고 밝기가 다르다)."""
    import cv2
    import numpy as np
    rng = np.random.default_rng(zlib.crc32(name.encode("utf-8")))
    w, h = size
    pitch = int(rng.integers(24, 60))
    row = 90 + 60 * ((np.arange(w) // (pitch // 2)) % 2)
    img = np.repeat(row[None, :], h, axis=0).astype(np.int16)
    img = np.stack([img, img + int(rng.integers(-30, 30)), img + int(rng.integers(-30, 30))], axis=2)
    x, y = (int(v) for v in rng.integers(-40, 40, 2))
    cv2.ellipse(img, (w // 2 + x + 3 * again, h // 2 + y), tuple(int(v) for v in rng.integers(14, 60, 2)),
                int(rng.integers(0, 180)), 0, 360, tuple(int(v) for v in rng.integers(0, 255, 3)), -1)
    noise = np.random.default_rng(again).integers(-6, 7, img.shape, dtype=np.int16)
    return cv2.imencode(".jpg", (img + noise + 8 * again).clip(0, 255).astype(np.uint8))[1].tobytes()


def _names(listed: Path) -> list[str]:
    return [n.strip() for n in listed.read_text(encoding="utf-8").splitlines() if n.strip() and not n.startswith("#")]


def wafer(src: Path, dst: Path, photos: int, again: int = 0) -> Path:
    """받은 웨이퍼 폴더 하나를 베끼고, 사진 목록의 앞 ``photos`` 장을 만들어 넣는다."""
    shutil.copytree(src, dst, ignore=shutil.ignore_patterns("사진목록*", "README*"))
    if (src / LIST).exists():
        for n in _names(src / LIST)[:photos]:
            (dst / n).write_bytes(photo(n, again=again))
    return dst


def scan_tiles(folder: Path, spots: list[tuple[float, float]]) -> None:
    """Defect 자리를 담은 Scan 사진(``.t.``)과 그 목록."""
    lines = ["Version=1"]
    for i, (x, y) in enumerate(spots):
        name = f"{int(x)}.{int(y)}.t.jpeg"
        (folder / name).write_bytes(photo(name, (1024, 512)))
        lines.append(f"{name},{x + 60 * (i % 3 - 1)},{y + 25}")
    (folder / SCAN_LIST).write_text("\n".join(lines) + "\n")


def _spots(folder: Path, n: int) -> list[tuple[float, float]]:
    ini = (folder / "ColorImageGrabingInfo.ini").read_text(encoding="utf-8", errors="replace")
    got = []
    for name in sorted(p.name for p in folder.glob("*.c.*"))[:n]:
        body = ini.split(f"[{name}]", 1)[-1]
        x, y = (re.search(rf"^{k}=(.+)$", body, re.M) for k in "XY")
        if x and y:
            got.append((float(x[1]), float(y[1])))
    return got


def shape(dst: Path, color: int, scan: int, flt: int) -> None:
    """컬러 사진 · Scan 사진 · Defect 기록(Surface.flt)이 주어진 수만큼 있는 웨이퍼 폴더."""
    dst.mkdir(parents=True)
    one = photo("모양", (64, 48))
    (dst / "ProductInfo.ini").write_text("[Geometric]\nDiameter=300000\nCenter_X=150000\nCenter_Y=150000\n"
                                         "XDieIndex=10000\nYDieIndex=10000\n")
    (dst / "Params_WaferInfo.ini").write_text("[General]\nRefPixelSizeX=1\nRefPixelSizeY=1\n")
    spots = [(40000 + i * 37 % 220 * 1000.0, 40000 + i * 53 % 220 * 1000.0) for i in range(max(color, flt))]
    ini = []
    for i, (x, y) in enumerate(spots[:color]):
        (dst / f"p{i}.c.1.jpeg").write_bytes(one)
        ini.append(f"[p{i}.c.1.jpeg]\nX={x}\nY={y}\nFaultX={x}\nFaultY={y}\nCol={int(x // 10000)}\n"
                   f"Row={int(y // 10000)}\nRecipeNumber=1\nType=0\n")
    if color:
        (dst / "ColorImageGrabingInfo.ini").write_text("".join(ini))
    tiles = []
    for i in range(scan):
        name = f"{i % 60}.{i // 60}.t.jpeg"
        (dst / name).write_bytes(one)
        tiles.append(f"{name},{40000 + i % 60 * 640.0},{40000 + i // 60 * 640.0}\n")
    if scan:
        (dst / SCAN_LIST).write_text("Version=1\n" + "".join(tiles))
    raw = bytearray()
    for x, y in spots[:flt]:
        record = bytearray(152)
        struct.pack_into("<dd", record, 24, x, y)
        record[61] = 1
        raw += record
    if flt:
        (dst / "Surface.flt").write_bytes(raw)


def make(dev: Path, root: Path) -> dict[str, Path]:
    """``root`` 아래에 폴더들을 만들고 {부르는 이름: 폴더나 파일}."""
    coord, thr = dev / "좌표 확인", dev / "Threshold 확인"
    root.mkdir(parents=True)
    out: dict[str, Path] = {}
    # 같은 웨이퍼 세 장을 두 번 찍은 Scanresult LOT — 둘째는 6.5 µm 밀리고, 한 장은 빠지고 한 장은 더 있다
    shift = coord / "화면시프트(T254 FS UBM)" / "Camtek_TSC-FS"
    ref, val = root / "T254.INT406@6324" / "TSC-FS", root / "T254.INT406@6324" / "TSC-FS_2"
    for name in ("27125672EWF0", "27125635EWH1", "27125625EWC5"):
        a = wafer(shift / name, ref / name, 10)
        b = wafer(shift / name, val / name, 11, again=1)
        first = min(b.glob("*.c.*"), default=None)
        if first:
            first.unlink()
        ini = b / "ColorImageGrabingInfo.ini"
        ini.write_text(re.sub(r"^((?:Fault)?X)=([\d.]+)$", lambda m: f"{m[1]}={float(m[2]) + 6.5}",
                              ini.read_text(encoding="utf-8"), flags=re.M), encoding="utf-8")
        scan_tiles(a, _spots(a, 4))
    # 허용 오차를 넘은 짝 — 없으면 그 칸은 한 번도 안 켜진다
    ini = val / "27125625EWC5" / "ColorImageGrabingInfo.ini"
    ini.write_text(re.sub(r"^((?:Fault)?Y)=([\d.]+)$", lambda m: f"{m[1]}={float(m[2]) + 320}",
                          ini.read_text(encoding="utf-8"), flags=re.M), encoding="utf-8")
    out["기준 LOT"], out["검증 LOT"], out["웨이퍼"] = ref, val, ref / "27125672EWF0"
    out["사진"] = min(p for p in out["웨이퍼"].glob("*.c.*"))
    # KLA 와 Camtek 이 찍은 같은 LOT — 두 장비에 다 있는 웨이퍼 넷
    pair = coord / "KLA_Camtek(TB500 RDL4)" / "LSU"
    for w in sorted((pair / "Camtek").iterdir())[:4]:
        kla = next(p.parent for p in sorted((pair / "KLA").rglob("*"))
                   if p.is_file() and f'"{w.name}"' in p.read_text(encoding="utf-8", errors="replace"))
        wafer(w, root / "TB500_RDL4" / "Camtek" / w.name, 8, again=1)
        wafer(kla, root / "TB500_RDL4" / "KLA" / kla.name, 8)
    # 한쪽에만 있는 슬롯(Camtek 전용 · KLA 전용) — 여기에만 둔다(Scanresult 쌍에 두면 슬롯 묻는 창이 떠 검토까지 못 간다)
    only = sorted((pair / "Camtek").iterdir())[4:6]
    wafer(only[0], root / "TB500_RDL4" / "Camtek" / only[0].name, 4, again=1)
    kla = next(p.parent for p in sorted((pair / "KLA").rglob("*"))
               if p.is_file() and f'"{only[1].name}"' in p.read_text(encoding="utf-8", errors="replace"))
    wafer(kla, root / "TB500_RDL4" / "KLA" / kla.name, 4)
    out["KLA LOT"], out["Camtek LOT"] = root / "TB500_RDL4" / "KLA", root / "TB500_RDL4" / "Camtek"
    # Conder — LOT 아래 Step 셋, 파일 이름에 좌표
    lot = root / "T254.INT999" / "3. LOT (S)"
    for s, step in enumerate(("1. RDL4", "2. PIDS3", "3. RDL5", "4. RDL5 재리뷰")):   # 재리뷰 Step 도 하나
        for wid in ("S3RNW098XMC5", "S3RNW099XMD6"):
            d = lot / step / wid
            d.mkdir(parents=True)
            for k in range(6 - s):
                n = f"R_X_LIVE_{step[3:]}_NMT_{wid}_{2 + 3 * k}_{k % 4}_{6112.7 + 900 * k + s:.1f}_{31800.4 - 700 * k + 40 * s:.1f}_Bump.jpg"
                (d / n).write_bytes(photo(f"{wid}{k}", again=s))
    out["Step LOT"] = lot
    # 검출 기록(Surface.flt)이 있는 웨이퍼
    out["기록 웨이퍼"] = wafer(thr / "T254 FS UBM" / "27125535EWA5", root / "T254 FS UBM" / "27125535EWA5", 99)
    scan_tiles(out["기록 웨이퍼"], _spots(out["기록 웨이퍼"], 6))
    # 슬롯 번호가 두 자리까지 있는 LOT — 순서(2 · 10 · 11)를 본다
    slots = root / "T254 슬롯" / "T254 FS UBM"
    for n, name in ((10, "27125535EWA5"), (2, "27125535EWA6"), (11, "27125535EWA7")):
        d = wafer(thr / "T254 FS UBM" / "27125535EWA5", slots / name, 99)
        (d / "WaferInfo.ini").write_text(f"[WaferInfo]\nActiveSlot={n}\n", encoding="utf-8")
        scan_tiles(d, _spots(d, 6))
    out["슬롯 LOT"] = slots
    out["여러 레시피"] = wafer(thr / "TB500_RDL2 Multi x10" / "S3M5S044XMC5", root / "TB500_RDL2" / "S3M5S044XMC5", 0)
    out["기록만"] = wafer(coord / "정보파일 없음(Defects.csv)" / "GX57526745", root / "MEOL" / "GX57526745", 0)
    out["글"] = root / "메모.txt"
    out["글"].write_text("상관없는 파일", encoding="utf-8")
    out["큰 사진"] = root / "GL" / "패턴.png"
    out["큰 사진"].parent.mkdir()
    out["큰 사진"].write_bytes(photo("패턴", (1200, 900)))
    out["모양"] = root / "모양"
    for color, scan, flt in itertools.product((0, 200), (0, 3000), (0, 2800)):
        if color or scan or flt:
            shape(out["모양"] / f"컬러 {color} · Scan {scan} · 기록 {flt}", color, scan, flt)
    return out
