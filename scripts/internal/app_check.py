#!/usr/bin/env python3
"""앱 점검 — 앱을 화면 없이 띄워, 보통 테스트가 못 보는 두 가지를 잰다(개발 전용, 사용자 결정 2026-12-25).

  화면 견주기   화면 8개를 메뉴를 펼친 채와 접은 채로 열어, 보이는 것을 dev/화면목록.tsv 와 견준다.
  실제 조건     켜기 · 메뉴 접고 펴기 · 창 크기 3가지 · Defect Map 폴더 모양 7가지(Scan 3,000장, 기록만 등).

전체 테스트에 들어 있다(dev/tests/test_app_check.py).  손으로 볼 때:

    python scripts/internal/app_check.py          # 달라진 것 · 새 문제 · 그림 폴더
    python scripts/internal/app_check.py --save   # 부탁하신 대로 달라졌으면 화면 목록을 지금 앱으로 고쳐 적는다

못 보는 것: 폴더를 넣은 뒤의 화면(Defect Map 만 본다) · 팝업 · 글자와 이름이 없는 그림 · Qt 가 파이썬을 거치지 않고 연 사진 수.
"""
from __future__ import annotations

import argparse
import html
import itertools
import json
import os
import re
import struct
import subprocess
import sys
import tempfile
import time
import traceback
from concurrent.futures import ThreadPoolExecutor
from difflib import SequenceMatcher
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SCREEN_LIST = ROOT / "dev" / "화면목록.tsv"
PAGES = {"match": "매칭", "extract": "추출", "image_info": "Defect 정보", "wafer_map": "Map",
         "zone_origin": "Zone", "time_machine": "타임머신", "gl": "GL", "threshold": "Overkill"}
FOLDS = ("펼침", "접힘")
ICON = " 아이콘"
WHEN_CHANGED = ("부탁하신 것이면 `python scripts/internal/app_check.py --save` 로 목록을 고쳐 적고, 무엇이 달라졌는지 답글에 "
                "쉬운 말로 적는다.  아니면 앱을 고친다.")

WHEN_GONE = "전부터 있던 문제가 없어졌다.  고쳤거나 단추 이름을 바꾼 것이면 app_check.py 의 KNOWN 도 그렇게 고친다."

MOVE_PX = 2          # 아이콘과 단추 자리가 이만큼은 달라도 같은 자리로 본다
JUMP_PX = 6          # 접히는 도중 한 번에 이보다 되돌아가면 튄 것
OPEN_LIMIT = 60      # 지도가 뜨기 전에 열어도 되는 사진 수
FREEZE_S = 1.0       # 화면이 이보다 오래 굳으면 멈춘 것
STUCK_S = 3.0        # 이 컴퓨터가 바빠 늦어진 것으로 봐 주는 한도
# 2026-12-25 에 이미 있던 문제와 그 크기.  더 커지면 걸린다.  고쳤으면 여기서 뺀다(그래야 다시 생길 때 걸린다).
KNOWN: dict[str, float] = {
    "가장 작은 창: ‘매칭’ · ‘Defect 추출’ 겹침(px)": 4,
    "가장 작은 창: ‘Defect 정보’ · ‘Defect Map’ 겹침(px)": 4,
    "가장 작은 창: ‘Defect Map’ · ‘어느 Zone에서 왔니?’ 겹침(px)": 4,
    "가장 작은 창: ‘어느 Zone에서 왔니?’ · ‘Defect 타임머신’ 겹침(px)": 4,
    "가장 작은 창: ‘Defect 타임머신’ · ‘GL 히스토그램’ 겹침(px)": 3,
    "가장 작은 창: ‘Overkill 튜닝’ · ‘업데이트 확인’ 겹침(px)": 4,
    "[컬러 0 · Scan 0 · 기록 2800] Defect 가 있는데 지도에 점이 없음": 1,
    "[컬러 0 · Scan 3000 · 기록 0] 지도가 뜨기 전에 연 사진(장)": 3000,
    "[컬러 200 · Scan 0 · 기록 0] 지도가 뜨기 전에 연 사진(장)": 200,
    "[컬러 200 · Scan 0 · 기록 2800] 지도가 뜨기 전에 연 사진(장)": 200,
    "[컬러 200 · Scan 3000 · 기록 0] 지도가 뜨기 전에 연 사진(장)": 200,
    "[컬러 200 · Scan 3000 · 기록 2800] 지도가 뜨기 전에 연 사진(장)": 200,
}


# ── 화면 견주기 ─────────────────────────────────────────────────────
def where(places) -> str:
    """``{'매칭 · 펼침', '매칭 · 접힘', 'GL · 접힘'}`` → ``매칭, GL(접힘)``."""
    folds = {p: [f for f in FOLDS if f"{p} · {f}" in places] for p in PAGES.values()}
    shown = {p: "" if len(f) == 2 else f"({f[0]})" for p, f in folds.items() if f}
    if len(shown) == len(PAGES) and len(set(shown.values())) == 1:
        return "모든 화면" + shown.popitem()[1]
    return ", ".join(p + f for p, f in shown.items())


def dump(items: dict) -> str:
    lines = ["# 앱을 켜면 화면마다 보이는 것(종류 · 글자 · 보이는 화면).  손으로 고치지 않는다: app_check.py --save"]
    return "\n".join(lines + [f"{kind}\t{text}\t{where(at)}" for (kind, text), at in items.items()]) + "\n"


def parse(text: str) -> dict:
    items = {}
    for line in text.splitlines():
        if not line or line.startswith("#"):
            continue
        kind, what, places = line.split("\t")
        at = set()
        for part in places.split(", "):
            name, _, fold = part.partition("(")
            for page in (PAGES.values() if name == "모든 화면" else [name]):
                at.update(f"{page} · {f}" for f in ([fold.rstrip(")")] if fold else FOLDS))
        items[kind, what] = at
    return items


def changes(old: dict, new: dict, words: dict[str, str]) -> list[str]:
    """달라진 것을 한 줄씩.  ``words`` = 화면에 안 나온 것까지 앱의 모든 문구(옛 이름이 남았는지 찾는다)."""
    lost = {it: at - new.get(it, set()) for it, at in old.items() if at - new.get(it, set())}
    born = {it: at - old.get(it, set()) for it, at in new.items() if at - old.get(it, set())}
    renamed = {}
    for (kind, was), at in list(lost.items()):         # 같은 화면들에서 같은 종류가 하나 없어지고 하나 생겼다
        same = [text for (k, text), b in born.items() if k == kind and b == at]
        rivals = [text for (k, text), a in lost.items() if k == kind and a == at]
        if not same:
            continue
        like = {t: SequenceMatcher(None, was, t).ratio() for t in same}
        now = max(same, key=like.get)
        if like[now] >= 0.5 or len(same) == len(rivals) == 1:
            renamed[kind, was] = now, at
            del lost[kind, was], born[kind, now]
    out = [f"사라짐: {k} ‘{t}’ ({where(at)})" for (k, t), at in lost.items()]
    out += [f"새로 생김: {k} ‘{t}’ ({where(at)})" for (k, t), at in born.items()]
    pairs = {(was, now) for (_, was), (now, _) in renamed.items()}
    out += [f"이름 바뀜: {k} ‘{was}’ → ‘{now}’ ({where(at)})" for (k, was), (now, at) in renamed.items()
            if (was.removesuffix(ICON), now.removesuffix(ICON)) not in pairs or not was.endswith(ICON)]
    gone = {w: was for was, now in sorted(pairs, key=lambda p: -len(p[0]))      # 없어진 낱말 → 그 낱말이 있던 이름
            for w in set(was.split()) - set(now.split()) if len(w) > 1 and w.isalpha()}
    for w, was in sorted(gone.items()):
        left = {t: where(at) for (_, t), at in new.items() if w in t}
        left.update({t: f"열어 보지 않은 자리 {name}" for name, t in words.items() if w in t and t not in left})
        first = sorted(left, key=lambda t: was not in t)                        # 옛 이름이 통째로 남은 곳부터
        out += [f"옛 이름이 남음: ‘{t}’ ({left[t]})" for t in first[:5]]
        out += [f"옛 이름이 남음: {len(left) - 5}곳 더 (‘{w}’)"] if len(left) > 5 else []
    return out


def _items(measured: dict) -> dict:
    return {(kind, text): set(at) for kind, text, at in measured["screens"]}


def screen_changes(measured: dict) -> list[str]:
    return [f"화면을 여는 중 오류: {e}" for e in measured["errors"]] + changes(
        parse(SCREEN_LIST.read_text(encoding="utf-8")), _items(measured), measured["words"])


# ── 실제 조건 ───────────────────────────────────────────────────────
def problems(r: dict) -> dict[str, float]:
    """잰 값에서 한도를 넘은 것만 ``{무엇이: 크기}``."""
    out: dict[str, float] = {f"켜기: {e}": 1 for e in r["errors"]}
    for name, track in r["fold"].items():             # 접은 뒤 자리가 달라졌는지는 골든이 본다
        moved = track[-1] - track[0]
        back = max((abs(b - a) for a, b in zip(track, track[1:])
                    if abs(moved) <= MOVE_PX or (b - a) * moved < 0), default=0)
        if back > JUMP_PX:
            out[f"접히는 도중: ‘{name}’ 아이콘이 튐(px)"] = round(back)
    for size, pairs in r["sizes"].items():
        out.update({f"{size}: ‘{a}’ · ‘{b}’ 겹침(px)": px for a, b, px in pairs})
    for name, f in r["folders"].items():
        if f["opens"] > OPEN_LIMIT:
            out[f"[{name}] 지도가 뜨기 전에 연 사진(장)"] = f["opens"]
        if (f["color"] or f["flt"]) and not f["points"]:
            out[f"[{name}] Defect 가 있는데 지도에 점이 없음"] = 1
        if f["freeze"] > FREEZE_S:
            out[f"[{name}] 화면이 멈춤(초)"] = f["freeze"]
    return out


def compare(now: dict[str, float], known: dict[str, float]) -> tuple[list[str], list[str]]:
    """(새로 생기거나 절반 넘게 커진 문제, 이제 없어진 문제)."""
    new = [f"{k}: {v:g}" + (f" (전에는 {known[k]:g})" if k in known else "")
           for k, v in now.items() if v > known.get(k, 0) * 1.5]
    return new, [k for k in known if k not in now]


# ── 앱을 띄워 재기(따로 띄운 파이썬에서 돈다) ───────────────────────
def measure(kind: str, out) -> dict:
    """앱을 따로 띄워 잰 값.  앱이 죽거나 멈춰도 부른 쪽은 살고, 쓰던 사람의 설정은 건드리지 않는다."""
    out = Path(out)
    home = out / "home"
    home.mkdir(parents=True, exist_ok=True)
    env = {k: v for k, v in os.environ.items() if k not in ("AOI_DATA_HOME", "AOI_APP_HOME")}
    env.update(QT_QPA_PLATFORM="offscreen", HOME=str(home), USERPROFILE=str(home), PYTHONIOENCODING="utf-8")
    p = subprocess.run([sys.executable, __file__, "--probe", kind, str(out)], env=env, timeout=120, stdin=subprocess.DEVNULL,
                       capture_output=True, text=True, encoding="utf-8", errors="replace")
    result = out / f"{kind}.json"
    if not result.exists():
        raise RuntimeError("앱이 뜨다가 꺼졌다:\n" + p.stderr[-1500:])
    return json.loads(result.read_text(encoding="utf-8"))


def _spin(ms: int) -> None:
    from PyQt6.QtCore import QEventLoop, QTimer
    loop = QEventLoop()
    QTimer.singleShot(ms, loop.quit)
    loop.exec()


def _in_the_app(work) -> dict:
    """main.py 의 ``main()`` 을 그대로 부르고, 창이 떠서 누르기를 기다릴 때 ``work(app, win)`` 를 한다.
    인터넷 확인과, 누를 사람이 없어 멈추는 시작 안내 창만 막는다."""
    errors: list = []
    sys.excepthook = lambda t, v, tb: errors.append(f"{t.__name__}: {v}")
    sys.path.insert(0, str(ROOT))
    from PyQt6.QtWidgets import QApplication
    from aoi_verification.app.ui.main_window import MainWindow
    from aoi_verification.app.utils import updater
    import main as entry
    updater.check_for_update = lambda: None
    MainWindow._run_startup_popups = lambda *_: None
    got: dict = {}

    def pressed(*_):
        app = QApplication.instance()
        win = next(w for w in app.topLevelWidgets() if isinstance(w, MainWindow))
        win.resize(1280, 860)
        _spin(300)
        got.update(work(app, win), errors=errors[:])
        sys.excepthook(RuntimeError, RuntimeError("듣고 있나"), None)
        assert len(errors) > len(got["errors"]), "앱이 오류를 가로채 점검이 듣지 못한다"
        return 0
    QApplication.exec = pressed
    entry.main()
    assert got, "창이 뜨기 전에 main() 이 끝났다"
    return got


def _button_name(b) -> str:
    return (b.text() or b.toolTip() or b.accessibleName()).split("\n")[0].strip()


def _drawn_text(w) -> str:
    """위젯이 스스로 그린 글자.  SVG 로 그리게 하면 글자가 글자로 남는다."""
    from PyQt6.QtCore import QBuffer, QIODevice, QPoint
    from PyQt6.QtGui import QPainter, QRegion
    from PyQt6.QtSvg import QSvgGenerator
    from PyQt6.QtWidgets import QWidget
    buf = QBuffer()
    buf.open(QIODevice.OpenModeFlag.WriteOnly)
    svg = QSvgGenerator()
    svg.setOutputDevice(buf)
    painter = QPainter(svg)
    w.render(painter, QPoint(), QRegion(), QWidget.RenderFlag(0))       # 안에 든 위젯은 빼고 자기 것만
    painter.end()
    return " ".join(html.unescape(t) for t in re.findall(r"<text[^>]*>([^<]*)", bytes(buf.data()).decode("utf-8")))


def _visible(win) -> list[tuple[str, str]]:
    """지금 창에서 눈에 보이는 것을 (종류, 글자) 로.  저절로 바뀌는 숫자는 # 로 적는다."""
    from PyQt6.QtWidgets import QAbstractButton, QComboBox, QLabel, QLineEdit, QWidget
    got = []

    def add(kind, text):
        text = " / ".join(re.sub(r"<[^>]+>|\d+", lambda m: "#" if m[0].isdigit() else "", text).split("\n")).strip()
        if text:
            got.append((kind, re.sub(r"\s+", " ", text)))

    def covered(w) -> bool:                         # 보이는 자리 한가운데를 다른 칸이 덮고 있는가
        area = w.visibleRegion().boundingRect()
        top = None if area.isEmpty() else win.childAt(w.mapTo(win, area.center()))
        return top is None or not (w.isAncestorOf(top) or top.isAncestorOf(w))
    for w in win.findChildren(QWidget):
        if not w.isVisible() or covered(w):
            continue
        if isinstance(w, QAbstractButton):
            add("단추", _button_name(w))
            if not w.icon().isNull():
                add("그림", _button_name(w) + ICON)
        elif isinstance(w, QLabel):
            if w.pixmap().isNull():
                add("글자", w.text())
            else:
                add("그림", str(w.property("role") or w.objectName() or w.toolTip() or "이름 없는 그림"))
        elif isinstance(w, QLineEdit):
            add("입력칸", w.placeholderText() or w.accessibleName() or "이름 없는 칸")
        elif isinstance(w, QComboBox):
            add("고르는 칸", w.currentText())
        elif type(w).__module__.startswith("aoi_verification"):
            add("칸", type(w).__name__)
            add("글자", _drawn_text(w))
    return got


def _probe_screens(app, win, out: Path) -> dict:
    page = win._setup_page
    at: dict = {}
    for key, name in PAGES.items():
        page.show_page(key)
        for fold in FOLDS:
            page._set_rail_folded(fold == "접힘", animate=False)
            seen, before = None, []
            for _ in range(30):                      # 두 번 이어 읽어 같으면 다 그려진 것
                _spin(80)
                seen, before = _visible(win), seen
                if seen == before:
                    break
            win.grab().save(str(out / f"{name}_{fold}.png"))
            for item in seen:
                at.setdefault(item, []).append(f"{name} · {fold}")
    from aoi_verification.app import i18n
    words: dict = {}

    def collect(name, v):
        if isinstance(v, str):
            words[name] = v.replace("\n", " / ")
        elif isinstance(v, dict):
            for k, x in v.items():
                collect(f"{name}[{k}]", x)
        elif isinstance(v, (list, tuple)):
            for i, x in enumerate(v):
                collect(f"{name}[{i}]", x)
    for name in dir(i18n.KO):
        if name.isupper():
            collect(name, getattr(i18n.KO, name))
    return {"screens": [[*item, sorted(set(p), key=p.index)] for item, p in at.items()], "words": words}


def icon_y(btn, win) -> float | None:
    """단추 안에서 아이콘 그림이 실제로 그려진 세로 가운데(창 기준).  없거나 못 찾으면 None."""
    if btn.icon().isNull():
        return None
    import cv2
    import numpy as np
    from PyQt6.QtCore import QPoint
    from PyQt6.QtGui import QImage

    def pixels(img):
        img = img.convertToFormat(QImage.Format.Format_RGBA8888)
        p = img.bits()
        p.setsize(img.sizeInBytes())
        return np.frombuffer(p, np.uint8).reshape(img.height(), img.bytesPerLine() // 4, 4)[:, :img.width()].copy()
    icon = pixels(btn.icon().pixmap(btn.iconSize()).toImage())[..., 3].astype(np.float32)
    shot = pixels(btn.grab().toImage())[..., :3].astype(np.int16)
    if not icon.sum() or shot.shape[0] < icon.shape[0] or shot.shape[1] < icon.shape[1]:
        return None
    ink = np.abs(shot - np.median(shot.reshape(-1, 3), axis=0)).max(axis=2).clip(0, 255).astype(np.float32)
    _, score, _, at = cv2.minMaxLoc(cv2.matchTemplate(ink, icon, cv2.TM_CCOEFF_NORMED))
    return btn.mapTo(win, QPoint(0, 0)).y() + at[1] + icon.shape[0] / 2 if score >= 0.5 else None


def _fold(win, out: Path) -> dict:
    """메뉴를 실제처럼 움직이며 접어, 아이콘마다 펼쳤을 때부터 다 접힐 때까지의 세로 자리."""
    from aoi_verification.app.ui import motion
    page = win._setup_page
    icons = {_button_name(b): b for b in (*page._nav_buttons.values(), page.update_btn)}
    motion.enabled = lambda: True                    # 화면 없이 띄우면 꺼져 있다
    track: dict = {k: [] for k in icons}

    def look():
        for k, b in icons.items():
            y = icon_y(b, win)
            if y is not None:
                track[k].append(round(y, 1))
    look()
    page.toggle_rail()
    until = time.time() + 0.6
    while time.time() < until:
        _spin(12)
        look()
    _spin(300)
    look()
    win.grab().save(str(out / "메뉴_접음.png"))
    page.toggle_rail()
    _spin(700)
    motion.enabled = lambda: False
    return {k: y for k, y in track.items() if y}


def _overlaps(win) -> list:
    """지금 창에서 같은 칸 안의 단추끼리 겹친 것 [이름, 이름, px]."""
    from PyQt6.QtCore import QPoint, QRect
    from PyQt6.QtWidgets import QAbstractButton
    seen = [(b, QRect(b.mapTo(win, QPoint(0, 0)), b.size())) for b in win.findChildren(QAbstractButton)
            if b.isVisible() and b.width() > 4 and not b.visibleRegion().isEmpty()]
    out = []
    for (a, ra), (b, rb) in itertools.combinations(seen, 2):
        both = ra.intersected(rb)
        if a.parentWidget() is b.parentWidget() and min(both.width(), both.height()) > MOVE_PX:
            out.append([_button_name(a), _button_name(b), min(both.width(), both.height())])
    return out


def _make_folder(dst: Path, photo: bytes, color: int, scan: int, flt: int) -> None:
    """웨이퍼 폴더 흉내 — 컬러 사진 · Scan 사진 · Defect 기록(Surface.flt)을 주어진 수만큼."""
    from aoi_verification.app.coords.scan_image import SCAN_LIST_NAME
    dst.mkdir()
    (dst / "ProductInfo.ini").write_text("[Geometric]\nDiameter=300000\nCenter_X=150000\nCenter_Y=150000\n"
                                         "XDieIndex=10000\nYDieIndex=10000\n")
    (dst / "Params_WaferInfo.ini").write_text("[General]\nRefPixelSizeX=1\nRefPixelSizeY=1\n")
    spots = [(40000 + i * 37 % 220 * 1000.0, 40000 + i * 53 % 220 * 1000.0) for i in range(max(color, flt))]
    ini = ""
    for i, (x, y) in enumerate(spots[:color]):
        (dst / f"p{i}.c.1.jpeg").write_bytes(photo)
        ini += (f"[p{i}.c.1.jpeg]\nX={x}\nY={y}\nFaultX={x}\nFaultY={y}\nCol={int(x // 10000)}\n"
                f"Row={int(y // 10000)}\nRecipeNumber=1\nType=0\n")
    if color:
        (dst / "ColorImageGrabingInfo.ini").write_text(ini)
    tiles = []
    for i in range(scan):
        name = f"{i % 60}.{i // 60}.t.jpeg"
        (dst / name).write_bytes(photo)
        tiles.append(f"{name},{40000 + i % 60 * 640.0},{40000 + i // 60 * 640.0}\n")
    if scan:
        (dst / SCAN_LIST_NAME).write_text("Version=1\n" + "".join(tiles))
    if flt:
        raw = bytearray()
        for x, y in spots[:flt]:
            record = bytearray(152)
            struct.pack_into("<dd", record, 24, x, y)
            record[61] = 1
            raw += record
        (dst / "Surface.flt").write_bytes(raw)


def _held(work) -> float:
    """work 가 화면 스레드를 붙잡은 시간(초).  이 컴퓨터가 바빠 늦어진 것은 빼되, 한도를 넘으면 그대로 센다."""
    cpu, clock = time.thread_time(), time.perf_counter()
    work()
    cpu, clock = time.thread_time() - cpu, time.perf_counter() - clock
    return clock if clock > STUCK_S else cpu


def _folders(app, out: Path) -> dict:
    """있을 수 있는 폴더 모양을 모두 만들어 Defect Map 에 넣어 본다."""
    import io
    from PIL import Image
    from aoi_verification.app.ui.widgets.wafer_map_dialog import WaferMapDialog
    buf = io.BytesIO()
    Image.new("L", (640, 640), 90).save(buf, "JPEG")
    opened = [0]

    def count(event, args):
        if event == "open" and str(args[0]).endswith(".jpeg"):
            opened[0] += 1
    sys.addaudithook(count)
    got = {}
    with tempfile.TemporaryDirectory(dir=out, ignore_cleanup_errors=True) as root:
        for color, scan, flt in itertools.product((0, 200), (0, 3000), (0, 2800)):
            if not (color or scan or flt):
                continue
            name = f"컬러 {color} · Scan {scan} · 기록 {flt}"
            folder = Path(root) / name
            _make_folder(folder, buf.getvalue(), color, scan, flt)
            dlg = WaferMapDialog()
            dlg.resize(1100, 760)
            dlg.show()
            app.processEvents()
            opened[0], start = 0, time.time()
            freeze = _held(lambda: dlg.show_folder(folder))
            while time.time() - start < 0.3 or (dlg.is_building() and time.time() - start < 60):
                freeze = max(freeze, _held(app.processEvents))
                time.sleep(0.005)
            _spin(60)
            data = dlg.left.view.data()
            got[name] = {"opens": opened[0], "color": color, "flt": flt, "freeze": round(freeze, 2),
                         "points": len(data.points) if data else 0}
            dlg.grab().save(str(out / f"{name}.png"))
            dlg.close()
    return got


def _probe_conditions(app, win, out: Path) -> dict:
    r = {"fold": _fold(win, out), "sizes": {}}
    for name, (w, h) in {"가장 작은 창": (0, 0), "창 1280x860": (1280, 860), "창 1920x1080": (1920, 1080)}.items():
        win.resize(w, h)
        _spin(350)
        r["sizes"][name] = _overlaps(win)
    win.hide()
    r["folders"] = _folders(app, out)
    return r


def _probe(kind: str, out: Path) -> int:
    try:
        look = {"screens": _probe_screens, "conditions": _probe_conditions}[kind]
        got = _in_the_app(lambda app, win: look(app, win, out))
        (out / f"{kind}.json").write_text(json.dumps(got, ensure_ascii=False), encoding="utf-8")
        return 0
    except BaseException:
        traceback.print_exc()
        return 1


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--save", action="store_true", help="화면 목록을 지금 앱으로 고쳐 적는다")
    ap.add_argument("--probe", nargs=2, metavar=("KIND", "OUT"), help=argparse.SUPPRESS)
    a = ap.parse_args(argv)
    if a.probe:
        code = _probe(a.probe[0], Path(a.probe[1]))
        sys.stderr.flush()
        os._exit(code)                                # 앱의 뒤쪽 스레드가 남아 안 꺼지는 일을 막는다
    out = Path(tempfile.mkdtemp(prefix="aoi-점검-"))
    with ThreadPoolExecutor(2) as pool:
        screens, conditions = pool.map(lambda kind: measure(kind, out), ("screens", "conditions"))
    lines = screen_changes(screens) if SCREEN_LIST.exists() else ["화면 목록이 아직 없음"]
    print(f"화면 {2 * len(PAGES)}장: 달라진 것 {len(lines)}줄")
    print("".join(f"  {x}\n" for x in lines), end="")
    if a.save:
        SCREEN_LIST.write_text(dump(_items(screens)), encoding="utf-8")
        print(f"  목록을 고쳐 적음: {SCREEN_LIST.relative_to(ROOT)}")
    now = problems(conditions)
    new, gone = compare(now, KNOWN)
    print(f"실제 조건: 새 문제 {len(new)}개, 전부터 있던 것 {len(now) - len(new)}개, 없어진 것 {len(gone)}개")
    print("".join(f"  새 문제  {x}\n" for x in new) + "".join(f"  없어짐  {x}\n" for x in gone), end="")
    print(WHEN_GONE + "\n" if gone else "", end="")
    print(f"그림: {out}")
    return 1 if new or (lines and not a.save) else 0


if __name__ == "__main__":
    sys.exit(main())
