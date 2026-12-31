#!/usr/bin/env python3
"""앱 점검 — 올릴 앱을 지금 쓰이는 앱과 똑같이 눌러 보고, 달라진 것을 모두 적는다(개발 전용, 2026-12-26 다시 만듦).

예전 점검은 이미 겪은 고장의 모양을 하나씩 찾아서, 처음 보는 고장 15개 중 11개를 놓쳤다.  그래서 고장을 찾지 않는다.
두 앱을 받는 사람에게 가는 묶음 그대로 펼쳐 같은 차례로 누르고(``app_walk.py``), 걸음마다 그림 · 칸 · 도움말 · 오류 · 저장한 파일 ·
화면이 굳은 시간 · 움직임을 견준다.  고친 것은 고친 대로, 망가진 것은 망가진 대로 나온다 — 뜻한 것인지는 읽는 쪽이 가린다.

    python scripts/internal/app_check.py <옛 커밋> <새 커밋> <결과 폴더>

업데이트 안내에 새 글을 적으면 그 창은 늘 달라지므로, 글 때문에 달라진 것은 맨 아래 한 줄로 접는다(글이 안 보임 · 단추가 없어짐 · 창이 안 뜸은 따로 적는다).

못 보는 것: 진짜 마우스 끌기 · 이 자료에 없는 폴더 · Windows 에서만 다른 것 · 두 앱에 똑같이 있는 고장.
"""
from __future__ import annotations

import hashlib
import inspect
import json
import os
import re
import runpy
import shutil
import subprocess
import sys
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import app_samples                  # noqa: E402
import app_walk                     # noqa: E402

ROOT = Path(__file__).resolve().parents[2]
SCENES = ("KLA 매칭", "Overkill", "매칭", "Defect 정보", "어느 Zone", "추출", "메뉴", "설정", "GL", "타임머신", "Defect Map",
          "폴더 모양")                # 오래 걸리는 것부터(잰 차례 2026-12-30) — 긴 것이 끝에 혼자 남으면 나머지 일꾼이 논다
AT_ONCE = min(4, os.cpu_count() or 1)
LIMIT_S = 400                       # 한 장면이 이보다 오래 걸리면 멈춘 것 — 따로 검토와 함께 돌아 붐빈다(붐비던 때 240초를 넘긴 장면이 있었다)
STUCK_S = 0.7                       # 예전보다 이만큼 넘게, 두 배 넘게 굳으면 느려진 것
MANY = 8                            # 한 장면에서 이보다 많은 칸이 옮겨지거나 달리 칠해졌으면 화면을 통째로 손본 것 — 한 줄로 모은다
WALKED = "다 걸음"
LOST = "할 수 있는 일이 "
NEAR = 12                           # 이만큼 안에 있는 다른 점들은 한 덩어리
KINDS = {"QLabel": "글자", "NeonButton": "단추", "QPushButton": "단추", "QToolButton": "단추", "CheckBox": "체크"}


# ── 띄우기 ──────────────────────────────────────────────────────────
def lay(commit: str, dest: Path) -> Path:
    """그 커밋의 앱을 받는 사람 PC 에 놓이는 모습 그대로 펼친다 — dev/ 를 읽는 코드가 여기서 드러난다."""
    src = dest.with_name(dest.name + ".src")
    for d in (src, dest):
        shutil.rmtree(d, ignore_errors=True)
    src.mkdir(parents=True)
    pack = subprocess.run(["git", "archive", "--format=tar", commit], cwd=ROOT, check=True, capture_output=True).stdout
    subprocess.run(["tar", "-x", "-C", str(src)], input=pack, check=True)
    stage = ("import sys; from pathlib import Path; from aoi_verification.app.utils import updater as u; "
             "u._stage_tree(Path(sys.argv[1]), Path(sys.argv[2]), lambda *a: None)")
    subprocess.run([sys.executable, "-c", stage, str(src), str(dest)], cwd=src, check=True)
    shutil.rmtree(src)
    subprocess.run([sys.executable, "-m", "compileall", "-q", "-j", "0", str(dest)], stdout=subprocess.DEVNULL)
    return dest


def content(tree: Path) -> str:
    """펼친 앱의 내용 번호 — 시험이나 문서만 고쳤으면 앱은 그대로라 다시 걷지 않는다."""
    whole = hashlib.md5()
    for p in sorted(p for p in tree.rglob("*") if p.is_file() and "__pycache__" not in p.parts):
        whole.update(f"{p.relative_to(tree)}\0".encode() + hashlib.md5(p.read_bytes()).digest())
    return whole.hexdigest()[:12]


def walk(tree: Path, scene: str, samples: Path, work: Path, out: Path, film=()) -> None:
    """앱 하나를 띄워 한 장면을 걷는다.  두 앱의 화면에 같은 경로가 보이게 ``work`` 는 늘 같은 자리여야 한다."""
    for d in (work, out):
        shutil.rmtree(d, ignore_errors=True)
    for name in ("저장", "home", "자료"):                 # 자료는 걷는 쪽이 부르는 것만 놓는다(``app_walk.Samples``)
        (work / name).mkdir(parents=True)
    out.mkdir(parents=True)
    shutil.copytree(tree, work / "app", copy_function=os.link)
    there = {k: str(work / "자료" / v) for k, v in json.loads((samples / "목록.json").read_text(encoding="utf-8")).items()}
    there |= {"저장": str(work / "저장"), "자료": str(work / "자료"), "결과": str(work / "app" / "결과")}
    (work / "a.json").write_text(json.dumps({"tree": str(work / "app"), "scene": scene, "out": str(out), "samples": there,
                                             "store": str(samples), "film": list(film)}), encoding="utf-8")
    env = {k: v for k, v in os.environ.items() if not k.startswith(("AOI_", "GIT_", "PYTEST_"))}
    env |= {"QT_QPA_PLATFORM": "offscreen", "HOME": str(work / "home"), "USERPROFILE": str(work / "home"), "PYTHONHASHSEED": "0",
            "PYTHONIOENCODING": "utf-8", "PYTHONDONTWRITEBYTECODE": "1", "QT_LOGGING_RULES": ""}
    try:
        code = subprocess.run([sys.executable, app_walk.__file__, str(work / "a.json")], env=env, timeout=LIMIT_S,
                              stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=(out / "말.txt").open("wb")).returncode
        why = f"앱이 꺼짐({code})"
    except subprocess.TimeoutExpired:
        why = f"{LIMIT_S}초가 지나도 끝나지 않음"
    if not (out / "done").exists():
        log = next((work / "home").rglob("crash.log"), None)
        said = (log or out / "말.txt").read_text(encoding="utf-8", errors="replace").strip()[-600:]
        with (out / "steps.jsonl").open("a", encoding="utf-8") as f:
            f.write(json.dumps({"n": -1, "key": f"{scene} › 끝", "shots": [], "frames": 0, "blocked": 0, "opens": 0,
                                "errors": [f"{why}: {said}"], "did": []}, ensure_ascii=False) + "\n")
    (out / WALKED).write_text("")                     # 도중에 멈춘 것과 가른다 — 다시 돌리면 끝난 장면은 건너뛴다
    shutil.rmtree(work, ignore_errors=True)


def steps(out: Path) -> dict[str, dict]:
    lines = [json.loads(x) for x in (out / "steps.jsonl").read_text(encoding="utf-8").splitlines()]
    before: list = []
    for s in lines:
        s["errors"] = [e for e in s["errors"] if "This plugin does not support" not in e          # 화면 없는 PC 라서 나는 말
                       and "QPainter::" not in e]     # 앱에 전부터 때때로 나는 그리기 경고 — 자리가 돌릴 때마다 달라 헛걸렸다
        s["before"], before = before, s["shots"]      # 움직임을 견줄 때 바로 앞 화면이 필요하다
    return {s["key"]: s for s in lines}


# ── 견주기 ──────────────────────────────────────────────────────────
def picture(folder: Path, name: str):
    import cv2
    import numpy as np
    return cv2.imdecode(np.fromfile(folder / f"{name}.png", np.uint8), cv2.IMREAD_COLOR)


def parts(folder: Path, name: str) -> list[list]:
    return json.loads((folder / f"{name}.json").read_text(encoding="utf-8"))


def called(part) -> str:
    kind, name = KINDS.get(part[0], part[0]), re.sub(r"\d+", "#", part[1])
    return f"{kind} ‘{name}’" if name else kind


def lumps(mask) -> list[tuple[int, int, int, int]]:
    """다른 점들을 가까운 것끼리 묶은 네모 (x, y, 오른쪽, 아래)."""
    import cv2
    import numpy as np
    near = cv2.dilate(mask.astype(np.uint8), np.ones((NEAR, NEAR), np.uint8))
    n, marks = cv2.connectedComponents(near)
    out = []
    for i in range(1, n):
        ys, xs = np.nonzero((marks == i) & mask)
        out.append((int(xs.min()), int(ys.min()), int(xs.max()) + 1, int(ys.max()) + 1))
    return out


def smallest(ps: list, box) -> list | None:
    """그 네모를 담고 있는 가장 작은 칸."""
    x, y, r, b = box
    holds = [p for p in ps if p[3] <= x and p[4] <= y and p[3] + p[5] >= r and p[4] + p[6] >= b]
    return min(holds, key=lambda p: p[5] * p[6], default=None)


def rect(p) -> tuple:
    return p[3], p[4], p[3] + p[5], p[4] + p[6]


# ── 업데이트 안내 ─────────────────────────────────────────────────────
NOTICE, NOTICE_FILE = "WhatsNewDialog", "aoi_verification/app/i18n/whats_new.py"
NOTICE_LINE = "(업데이트 안내) 새 안내 글로 바뀜: 그 창의 글자 · 자리 · 크기를 한 줄로 모음, 창이 깨지지 않았는지는 그림으로 봄"


def newest_note(tree: Path) -> dict:
    """그 앱이 처음 켤 때 보여 주는 안내(맨 위 항목)."""
    f = tree / NOTICE_FILE
    return next(iter(runpy.run_path(str(f))["ENTRIES"]), {}) if f.exists() else {}


def sheet(ps: list) -> slice | None:
    """안내 창과 그 속의 칸들이 있는 자리 — 메인 창 안에 얹혀 뜬다."""
    at = next((n for n, p in enumerate(ps) if p[0] == NOTICE), None)
    if at is None:
        return None
    first = next((n for n in range(at, -1, -1) if ps[n][0] == "_SheetFrame"), at)
    last = next((n for n in range(first, len(ps)) if not inside(rect(ps[n]), rect(ps[first]))), len(ps))
    return slice(first, last)


def notice(old: list, new: list, was: dict, now: dict) -> list[str]:
    """안내 창에서 글이 바뀐 탓이 아닌 것.  안내마다 글이 다르니 글자와 자리는 견주지 않고, 적은 글이 보이는지와 그 밖의 칸이 그대로인지를 본다."""
    def words(note):
        said = [note.get("headline"), note.get("summary"), note.get("notice"), *(x for row in note.get("others", ()) for x in row)]
        return {app_walk.plain(x)[:40] for x in said if x}

    def rest(ps, note):          # 안내 글 · 날짜 · 점, 안내에 따라 있거나 없는 두 묶음의 제목을 뺀 칸
        day, mine = note.get("date", "-").replace("-", "."), words(note) | {"", "·"}
        mine |= {"whatsNewNotice", "주의"} if note.get("notice") else set()
        mine |= {"그 밖에 달라진 점"} if note.get("others") else set()
        return Counter((p[0], p[1].replace(day, "날짜"), p[2]) for p in ps if p[1] not in mine)
    top = [now.get("headline"), now.get("summary"), *(line for _, line in now.get("others", ())[:1])]        # 그 아래는 스크롤에 가릴 수 있다
    out = [f"안내에 적은 글이 안 보임: {x}" for x in (app_walk.plain(x)[:40] for x in top if x) if x not in {p[1] for p in new}]
    a, b = rest(old, was), rest(new, now)
    for said, more in (("없어짐", a - b), ("생김", b - a)):
        out += [f"안내 창의 {called(p)} {said}" for p in more]
    return out


def windows(a: Path, x: str, b: Path, y: str, notes=({}, {})) -> list[tuple[str, tuple, str]]:
    """창 하나의 두 그림에서 달라진 것 [(무엇이, 자리, 그 자리의 전후 모습)]."""
    if x == y and (a / f"{x}.json").read_bytes() == (b / f"{y}.json").read_bytes():
        return []
    old, new, found = parts(a, x), parts(b, y), []
    was, now = picture(a, x), picture(b, y)
    if notes[0] != notes[1] and all(at := [sheet(ps) for ps in (old, new)]):
        r, o = new[at[1]][0], old[at[0]][0]
        box = (*map(min, rect(r)[:2], rect(o)[:2]), *map(max, rect(r)[2:], rect(o)[2:]))
        found += [(said, box) for said in (*notice(old[at[0]], new[at[1]], *notes), NOTICE_LINE)]
        for ps, s, px in zip((old, new), at, (was, now)):                  # 안내 창은 여기서 다 봤다 — 뒤의 화면만 이어서 견준다
            del ps[s]
            px[box[1]:box[3], box[0]:box[2]] = 0
    match = defaultdict(list)
    for p in old:
        match[p[0], p[1]].append(p)
    fresh, pairs = [], []
    moved = defaultdict(list)
    for p in new:
        if match[p[0], p[1]]:
            pairs.append((p, match[p[0], p[1]].pop(0)))
        else:
            fresh.append(p)
    gone = [p for ps in match.values() for p in ps]
    # 같은 자리에 같은 종류가 하나 없어지고 하나 생겼으면 글자가 바뀐 것
    # (통째로 다른 것으로 바뀐 칸의 속은 따로 적지 않는다)
    def replaced(p, q):
        return all(any(inside(rect(x), rect(o)) and rect(x) != rect(o) for o in ps) for x, ps in ((p, gone), (q, fresh)))
    for p in gone[:]:
        q = next((q for q in fresh if q[0] == p[0] and abs(q[3] - p[3]) < 30 and abs(q[4] - p[4]) < 12 and not replaced(p, q)), None)
        if q is not None:
            fresh.remove(q)
            gone.remove(p)
            kind = KINDS.get(p[0], p[0])
            found.append((f"{kind} ‘{p[1]}’ 이(가) ‘{q[1]}’ (으)로", rect(q)))
    pairs = [(p, q) for p, q in pairs if not replaced(q, p)]
    for p, q in pairs:
        if q[2] != p[2]:
            found.append((f"{called(p)} 의 도움말이 ‘{q[2][:40]}’ 에서 ‘{p[2][:40]}’ (으)로", rect(p)))
        if q[3:] != p[3:]:
            moved[tuple(n - o for n, o in zip(p[3:], q[3:]))].append((p, q))
    for said, ps in (("없어짐", gone), ("생김", fresh)):
        found += [(f"{called(p)} {said}", rect(p)) for p in outermost(ps)]          # 통째로 없어진 칸의 속은 따로 적지 않는다
    for (dx, dy, dw, dh), ps in moved.items():
        outer = outermost([p for p, _ in ps])
        how = " · ".join(t for t in ((f"가로 {dx:+d}" if dx else ""), (f"세로 {dy:+d}" if dy else ""),
                                     (f"너비 {dw:+d}" if dw else ""), (f"높이 {dh:+d}" if dh else "")) if t)
        r = rect(outer[0])
        o = r[0] - dx, r[1] - dy, r[2] - dx - dw, r[3] - dy - dh          # 옛 자리 — 그림에 옛 자리와 새 자리가 함께 보이게
        found.append((f"{called(outer[0])}{f' 등 {len(ps)}칸' if len(ps) > 1 else ''} 자리나 크기가 달라짐({how})", (*map(min, r[:2], o[:2]), *map(max, r[2:], o[2:]))))
    if was.shape != now.shape:
        found.insert(0, (f"창 크기가 {was.shape[1]}×{was.shape[0]} 에서 {now.shape[1]}×{now.shape[0]} (으)로", (0, 0, 0, 0)))
    for box in lumps(repainted(old, new, pairs, was, now)):
        at = smallest(new, box)
        found.append((f"{called(at) if at else '빈 바탕'} 모습이 달라짐", box))

    def look(r):
        return hashlib.md5(b"|".join(px[r[1]:r[3], r[0]:r[2]].tobytes() for px in (was, now))).hexdigest()[:8]
    return [(*f, look(f[1])) for f in found]


def repainted(old: list, new: list, pairs: list, was, now):
    """새 그림에서 다르게 칠해진 점.  점마다 그 점을 맨 위에서 칠한 칸(가장 작은 칸)을 찾아, 같은 칸끼리 자리를 맞추어 견준다 —
    그래서 옮겨진 칸 속이나 창 크기가 바뀐 화면에서도 색이 달라진 것이 보인다.  없어지거나 생긴 칸은 이미 적었으니 뺀다."""
    import numpy as np
    order = {id(p): n for n, (p, _) in enumerate(pairs, 1)} | {id(q): n for n, (_, q) in enumerate(pairs, 1)}
    tops = []
    for ps, px in ((old, was), (new, now)):
        top = np.zeros(px.shape[:2], np.int32)
        for p in sorted(ps, key=lambda p: -p[5] * p[6]):
            top[max(0, p[4]):max(0, p[4] + p[6]), max(0, p[3]):max(0, p[3] + p[5])] = order.get(id(p), -1)
        tops.append(top)
    out = np.zeros(now.shape[:2], bool)
    by_shift = defaultdict(list)
    for n, (p, q) in enumerate(pairs, 1):
        if p[5:] == q[5:]:                                                          # 크기까지 바뀐 칸의 바탕은 견줄 수 없다 — 크기가 바뀌었다고 이미 적었다
            by_shift[p[3] - q[3], p[4] - q[4]].append((n, rect(p)))
    (H, W), (h, w) = now.shape[:2], was.shape[:2]
    for (dx, dy), ps in by_shift.items():
        l, t, r, b = (f(c) for f, c in zip((min, min, max, max), zip(*(box for _, box in ps))))
        l, t, r, b = max(l, dx, 0), max(t, dy, 0), min(r, W, w + dx), min(b, H, h + dy)
        if l < r and t < b:
            here, there = np.s_[t:b, l:r], np.s_[t - dy:b - dy, l - dx:r - dx]
            mine = np.zeros(len(pairs) + 2, bool)                                   # 맨 끝 칸(-1)은 짝 없는 칸
            mine[[n for n, _ in ps]] = True
            out[here] |= mine[tops[1][here]] & (tops[1][here] == tops[0][there]) & (now[here] != was[there]).any(axis=2)
    return out


def inside(a, b) -> bool:
    return b[0] <= a[0] and b[1] <= a[1] and a[2] <= b[2] and a[3] <= b[3]


def outermost(ps: list) -> list:
    """다른 칸에 들어 있지 않은 칸.  크기가 똑같은 칸끼리는 글자가 있는 것 하나만 남긴다."""
    one = {rect(p): p for p in sorted(ps, key=lambda p: bool(p[1]))}
    return [p for r, p in one.items() if not any(r != o and inside(r, o) for o in one)]


def frames(a: Path, s: dict, b: Path, t: dict) -> str | None:
    """움직이는 동안의 모습 — 자리마다 지나간 모습이 같은지.  멈춘 화면에서 이미 다른 자리는 뺀다.
    두 움직임이 한 박자 어긋나 겹치는 것은 때에 따라 달라서, 장 순서대로 견주지 않는다."""
    import numpy as np
    films, stills = [], []
    for d, v in ((a, s), (b, t)):
        ends = [app_walk.tiles(picture(d, x[0][1])) for x in (v["before"], v["shots"]) if x]
        film = list(np.load(d / f"{v['n']}.npy")) if v["frames"] else []
        stills.append(ends)
        films.append(film + ends)
    if not (s["frames"] or t["frames"]) or not all(films) or len({f.shape for film in films for f in film}) != 1:
        return None
    p, q = (np.stack(f) for f in films)
    known = np.zeros(p.shape[1:], bool)
    for x, y in zip(*stills):
        known |= x != y
    for d in (-1, 1):
        known |= np.roll(known, d, 0) | np.roll(known, d, 1)
    gone, new = (~(x[:, None] == y[None]).any(1) & ~known for x, y in ((p, q), (q, p)))
    blink = ((q[1:] != q[:-1]).sum(0) > 2 * (p[1:] != p[:-1]).sum(0) + 2) & ~known
    lost = gone.any(axis=(1, 2)).sum() > 1             # 한 장 사라진 것은 뒤에서 하던 일이 먼저 끝난 것이다
    return "움직이는 동안의 모습이 다름" if lost or new.any() else "움직이는 동안 더 깜빡임" if blink.any() else None


FLOWS = ("매칭", "KLA 매칭")      # 결과 화면까지 걸어야 하는 장면


def compare(a: Path, b: Path, notes=({}, {})) -> list[dict]:
    """한 장면을 견준다 → [{무엇, 어디, 옛 · 새 그림, 자리}].  ``notes`` = 두 앱의 업데이트 안내 — 다르면 그 글 때문에 달라진 것을 한 줄로 접는다."""
    old, new, found = steps(a), steps(b), []
    if notes[0] != notes[1]:                                               # 어느 안내를 보았는지는 저마다 제 것이면 같은 것이다
        for walked, note in zip((old, new), notes):
            for s in walked.values():
                s["did"] = [x.replace(f'whats_new_seen = "{note.get("id")}"', "whats_new_seen = 맨 위 안내") for x in s["did"]]

    def add(what, key, shots=(None, None), box=None, look=""):
        found.append({"무엇": what, "어디": key, "옛": shots[0], "새": shots[1], "자리": box, "모습": look})
    scene = b.name
    if scene in FLOWS and f"{scene} › 시작" in new and not any(" › ResultPage › " in k for k in new):      # 양쪽이 똑같이 못 가면 달라진 곳 0 이 된다
        add("점검이 결과 화면까지 못 감 — 이 장면은 믿을 수 없음", scene)
    for here, there, said in ((old, new, "없어짐"), (new, old, "새로 생김")):
        for key, s in here.items():
            up = key.rsplit(" › ", 1)[0]
            if key not in there and not any(k in here and k not in there for k in _uppers(key)):
                shot = s["shots"][-1][1] if s["shots"] else None
                name = re.sub(r" \(\d+번째\)$", "", key[len(up) + 3:] if " › " in key else key)   # 3.11: f 글자 안에 \ 를 못 쓴다
                add(f"{LOST}{said}: {name}", key,
                    (shot, None) if here is old else (None, shot))
            if here is new and key not in there:
                for e in s["errors"]:
                    add(f"오류: {brief(e)}", key)
    had = {e for s in old.values() for e in s["errors"]}
    for e, key in {e: k for k, s in new.items() for e in s["errors"] if e.startswith("Qt: ") and e not in had}.items():
        add(f"오류: {brief(e)}", key)          # 전에 없던 것만 — 없어진 것은 흠이 아니다
    for key, s in old.items():
        t = new.get(key)
        if t is None:
            continue
        for said, k in (("오류", "errors"), ("한 일", "did")):
            less, more = Counter(s[k]) - Counter(t[k]), Counter(t[k]) - Counter(s[k])
            if k == "errors":               # Qt 경고는 나는 자리가 돌릴 때마다 다르다 — 아래에서 장면 통째로 견준다
                less, more = (Counter({e: n for e, n in c.items() if not e.startswith("Qt: ")}) for c in (less, more))
            for x in map(brief, more):
                add(f"{said}: {x}" if k == "errors" else f"{said}이 생김: {x}", key)
            for x in map(brief, less):
                add(f"{said}이(가) 없어짐: {x}", key)
        names = [[w for w, _ in v["shots"]] for v in (s, t)]
        for w in (Counter(names[0]) - Counter(names[1])):
            add(f"{w} 창이 안 뜸", key, (next(h for n, h in s["shots"] if n == w), None))
        for w in (Counter(names[1]) - Counter(names[0])):
            add(f"{w} 창이 새로 뜸", key, (None, next(h for n, h in t["shots"] if n == w)))
        left = list(t["shots"])
        for w, x in s["shots"]:
            y = next((h for n, h in left if n == w), None)
            if y is not None:
                left.remove([w, y])
                for what, box, look in windows(a, x, b, y, notes):
                    add(what, key, (x, y), box, look)
        if t["blocked"] > max(2 * s["blocked"], s["blocked"] + STUCK_S):
            add(f"화면이 {s['blocked']:.1f}초에서 {t['blocked']:.1f}초로 더 오래 굳음", key)
        if t["opens"] > 1.5 * s["opens"] + 20:
            add(f"화면을 붙든 채 연 파일이 {s['opens']}번에서 {t['opens']}번으로", key)
        if said := frames(a, s, b, t):
            add(said, key)
    return found


def _uppers(key: str):
    while " › " in key:
        key = key.rsplit(" › ", 1)[0]
        yield key


def brief(error: str) -> str:
    """파이썬 오류는 마지막 줄만."""
    return error.strip().splitlines()[-1] if "Traceback" in error else error


def same(what: str) -> str:
    return re.sub(r"등 \d+칸|\d+(\.\d+)?초|\d+장|\d+번", "#", what)


def group(found: list[dict]) -> list[dict]:
    """같은 변화는 한 줄로 — 처음 나온 곳과 몇 곳인지."""
    got: dict[str, dict] = {}
    for f in found:
        g = got.setdefault(same(f["무엇"]), {**f, "곳": 0, "모습": []})
        g["곳"] += 1
        if (f["옛"] or f["새"]) and f["모습"] not in [m[0] for m in g["모습"]]:
            g["모습"].append((f["모습"], f["장면"], f["옛"], f["새"], f["자리"]))
    return list(got.values())


def fold(groups: list[dict]) -> list[dict]:
    """한 화면에서 할 수 있던 일이 여럿 없어지거나 생겼으면, 화면을 통째로 손보아 여러 칸이 옮겨지거나 달리 칠해졌으면 이름을 모아 한 줄로."""
    got: dict[tuple, list] = {}
    for g in groups:
        said, _, name = g["무엇"].removeprefix(LOST).partition(": ")
        lost = g["무엇"].startswith(LOST)
        got.setdefault((said, g["장면"], g["어디"].rpartition(" › ")[0]) if lost else (id(g),), []).append((name.removesuffix(" … 조금 뒤"), said, g))
    out = []
    for many in got.values():
        names, g = list(dict.fromkeys(n for n, _, _ in many)), many[0][2]
        if len(many) > 1:
            g = {**g, "무엇": f"할 수 있는 일 {len(names)}가지가 {many[0][1]}: {' · '.join(names)}" if len(names) > 1 else g["무엇"],
                 "곳": sum(m["곳"] for *_, m in many), "모습": [look for *_, m in many for look in m["모습"]]}
        out.append(g)
    for said in ("모습이 달라짐", "자리나 크기가 달라짐"):
        for scene in {g["장면"] for g in out}:
            many = [g for g in out if said in g["무엇"] and g["장면"] == scene]
            if len(many) > MANY:
                many.sort(key=lambda g: -max(map(int, re.findall(r"[+-](\d+)", g["무엇"])), default=0))        # 크게 옮겨진 것부터
                names = dict.fromkeys(re.split(r"(?: 등 \d+칸)? (?:모습|자리나)", g["무엇"])[0] for g in many)
                first = out.index(next(g for g in out if any(g is m for m in many)))
                out[first] = {**out[first], "무엇": f"{said} {len(many)}가지: {' · '.join(names)}", "곳": sum(g["곳"] for g in many),
                              "모습": [look for g in many for look in g["모습"][:1]], "그림 수": 12}
                out = [g for g in out if not any(g is m for m in many)]
    return sorted(out, key=lambda g: (g["무엇"] == NOTICE_LINE, not g["무엇"].startswith("오류")))      # 오류가 다른 것들의 까닭일 때가 많다


# ── 한 번에 ─────────────────────────────────────────────────────────
class Check:
    def __init__(self, work: Path) -> None:
        self.work = work
        self.samples = work / "자료"

    def prepare(self) -> None:
        shutil.rmtree(self.samples, ignore_errors=True)
        made = app_samples.make(ROOT / "dev", self.samples)
        (self.samples / "목록.json").write_text(json.dumps({k: str(v.relative_to(self.samples)) for k, v in made.items()},
                                                         ensure_ascii=False), encoding="utf-8")

    def tools(self) -> str:
        """걷는 법이나 넣는 자료가 바뀌면 보관해 둔 옛 앱의 결과를 쓰지 않는다."""
        how = [Path(m.__file__).read_text(encoding="utf-8") for m in (app_walk, app_samples)]
        return hashlib.md5("".join([*how, inspect.getsource(lay), inspect.getsource(walk)]).encode()).hexdigest()[:8]

    def once(self, tree: Path, scene: str, out: Path) -> None:
        if not (out / scene / WALKED).exists():
            walk(tree, scene, self.samples, self.work / "자리" / scene, out / scene)

    def run(self, old: str, new: str, say=print) -> list[dict]:
        self.prepare()
        trees = {c: self.work / "앱" / c[:12] for c in (old, new)}
        with ThreadPoolExecutor(2) as pool:
            list(pool.map(lambda c: lay(c, trees[c]), trees))
        kept, now = (self.work / "걸음" / f"{content(trees[c])}-{self.tools()}" for c in (old, new))
        for d in (self.work / "걸음").glob("*"):
            if re.sub(r"-\d$", "", d.name) not in (kept.name, now.name):
                shutil.rmtree(d, ignore_errors=True)

        notes = [newest_note(trees[c]) for c in (old, new)]

        def one(scene):
            for tree, out in ((trees[old], kept), (trees[new], now)):
                self.once(tree, scene, out)
            got = [{**f, "장면": scene} for f in compare(kept / scene, now / scene, notes)]
            say(f"  {scene}: 다른 것 {len(got)}", flush=True)
            return got
        with ThreadPoolExecutor(AT_ONCE) as pool:
            found = [f for got in pool.map(one, SCENES) for f in got]
        return self.show(kept, now, fold(group(found)))

    def show(self, kept: Path, now: Path, groups: list[dict]) -> list[dict]:
        """달라진 자리의 전후 그림을 번호대로 만든다."""
        import cv2
        import numpy as np
        shown = self.work / "달라진 곳"
        shutil.rmtree(shown, ignore_errors=True)
        shown.mkdir(parents=True)
        out = []
        for n, g in enumerate(groups, 1):
            files = []
            for k, (_, scene, x, y, box) in enumerate(g["모습"][:g.get("그림 수", 3)]):
                sides = []
                for folder, h in ((kept / scene, x), (now / scene, y)):
                    if h is None:
                        continue
                    px = picture(folder, h)
                    if box and box[2]:
                        cut = px[max(0, box[1] - 60):max(0, box[3] + 60), max(0, box[0] - 120):max(0, box[2] + 120)]
                        px = cut if cut.size else px                    # 그 자리가 없는 그림(창이 작던 때 · 창 밖에 놓인 칸)은 통째로
                    sides += [px, np.full((px.shape[0], 6, 3), (40, 40, 220), np.uint8)]
                high = max(p.shape[0] for p in sides)
                sides = [cv2.copyMakeBorder(p, 0, high - p.shape[0], 0, 0, cv2.BORDER_CONSTANT, value=(128, 128, 128)) for p in sides]
                name = f"{n}{chr(97 + k) if len(g['모습']) > 1 else ''}.png"
                (shown / name).write_bytes(cv2.imencode(".png", np.hstack(sides[:-1]))[1].tobytes())
                files.append(name)
            out.append({"번호": n, "무엇": g["무엇"], "어디": g["어디"], "곳": g["곳"], "모습": len(g["모습"]), "그림": files})
            out[-1]["글"] = line(out[-1])
        return out


def line(g: dict) -> str:
    more = f" 외 {g['곳'] - 1}곳" if g["곳"] > 1 else ""
    looks = f", 모습 {g['모습']}가지" if g["모습"] > 3 else ""
    return f"{g['번호']}. {g['무엇']} — {g['어디']}{more}{looks}" + (f"  [{', '.join(g['그림'])}]" if g["그림"] else "")


# ── 골든 시험이 빌려 쓰는 것 ─────────────────────────────────────────────
def _spin(ms: int) -> None:
    from PyQt6.QtCore import QEventLoop, QTimer
    loop = QEventLoop()
    QTimer.singleShot(ms, loop.quit)
    loop.exec()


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


if __name__ == "__main__":
    for g in Check(Path(sys.argv[3]).resolve()).run(*sys.argv[1:3]):
        print(g["글"])
