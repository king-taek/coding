"""올리기(git push) 전 점검 — 고친 뒤 이것을 먼저 돌리고, 걸린 것이 없을 때 커밋해서 올린다(사용자 결정 2026-12-25).

    python scripts/internal/check_before_merge.py                               # 지금 폴더를 본다(처음 15분쯤, 그다음부터 10분쯤)
    python scripts/internal/check_before_merge.py --review <폴더>/검토.txt          # 도는 동안 시킨 따로 검토의 답을 낸다([3/4])
    python scripts/internal/check_before_merge.py --because "1-4=단추 이름을 바꿔 달라고 하심" --because "5=…"
    git push                                                                     # 올릴 것이 위에서 통과한 그대로인지 본다(바로 끝난다)

  [1/4] 시험 — 몇 초짜리 규칙 시험(QUICK)이 먼저다.  여기서 지면 바로 멈춘다.  다음이 전체 시험이고, 실패한 것만 네 번까지 더 돌려
        한 번도 통과하지 못하면 올리지 않는다.  다시 돌려서야 통과한 것은 검토에게 이름을 넘긴다.
        멈춘 시험은 끊고 실패로 센다(dev/tests/conftest.py 의 STUCK_S).  다시 돌려도 멈추면 더 돌리지 않는다.
  [2/4] 앱 견주기(app_check.py) — 기본 브랜치의 앱과 지금 앱을 똑같이 눌러 보고 달라진 곳을 모두 적는다.
        참고다 — 막지 않는다.  같은 앱끼리도 달라지는 줄이 있어, 흠인지는 [3/4] 의 검토가 실행해 가린다.
        **도는 동안 따로 검토를 함께 한다**: 시작할 때 부탁문이 나오고, 끝나면 그 폴더에 견주기.txt 가 생긴다.
  [3/4] 따로 검토 — 이 일을 모르는 Claude 가 부탁 글과 diff 만 보고 흠을 찾아 **실행해 확인한 것**을 적는다(--review 파일).
        견주기.txt 까지 본 검토만 받는다(그 파일의 번호를 답 첫 줄에 적는다).  확인한 흠에는 번호가 붙고, 고치거나 까닭(--because)을 적어야 올라간다.
        화면(ui/) · 문구(ko.py)가 바뀌었는데 업데이트 안내(whats_new.py)가 그대로면 알려 준다.
  [4/4] 답글에 적을 것 — 까닭별로 달라진 곳, 바뀐 골든.

결과는 .git/aoi-check/<폴더 내용의 번호>.json 에 남는다.  끊겼으면 다시 돌린다 — 통과한 시험과 견준 장면은 다시 하지 않는다.  통과한 뒤 한 글자라도 고치면 번호가 달라져 다시 돌려야 한다.
저장소에 CI 가 없고 프로젝트 쓰레드에서는 .claude 설정의 훅도 돌지 않아, 이 점검이나 테스트를 돌리는 순간 git 의 pre-push 자리에
확인을 건다(``install_hook``).  개발 전용이라 배포에 나가지 않는다(``scripts/`` 는 ``updater._UPDATE_KEEP_ONLY`` 에 적은 것만 나간다).
"""
from __future__ import annotations

import argparse
import hashlib
import importlib
import json
import os
import re
import subprocess
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
UPDATER = ROOT / "aoi_verification" / "app" / "utils" / "updater.py"
WHATS_NEW = "aoi_verification/app/i18n/whats_new.py"
USER_FACING = ("aoi_verification/app/ui/", "aoi_verification/app/i18n/ko.py")
RETRIES = 4                                                # 진 시험을 더 돌리는 횟수 — 붐비면 멀쩡한 시험도 두 번 이어 진다
APP = ("aoi_verification/", "main.py", "requirements.txt", "runtime/", "dev/양식.xlsx")
TOOLS = ("PyQt6.QtWidgets", "cv2", "PIL", "pytest", "xdist")        # 점검이 앱을 띄우고 시험을 돌리는 데 쓰는 것
QUICK = ("layering", "no_hardcoded_korean", "i18n_terminology", "no_spyder_conda", "whats_new", "mockup_kit", "deferred_call",
         "startup_light_import")                           # 먼저 돌리는 규칙 시험 — 모두 4초쯤(2026-12-31)
WORK = Path(tempfile.gettempdir(), "aoi-app-check")         # 앱 견주기가 쓰는 자리
REVIEW = """# 따로 검토 — 이 글을 읽는 Claude 는 이 일을 한 적이 없어야 한다
같은 폴더의 request.txt(부탁하신 말씀)와 diff.patch 를 읽고, 사용자가 겪게 될 흠을 찾는다.  저장소 코드는 읽어도 되지만 고치지 않고, 커밋 기록은 보지 않는다.
다음을 하나씩 훑는다: ① 부탁에 없는데 바뀐 동작 ② 때와 순서(신호 인자 · 타이머 단위 · 창이 뜨기 전 · 두 번 누름 · 도중 취소)
③ 저장 · 캐시 · 다시 켤 때의 옛 값 ④ Windows 에서만 다른 것(경로 · 글자 인코딩 · 없는 os 기능 · 창 관리) ⑤ 큰 자료 · 느린 NAS
⑥ 내보내는 파일의 값과 모양.
같은 폴더의 견주기.txt 는 앱을 눌러 보니 달라진 곳이다(붐비면 헛줄도 있다).  **견주는 동안 검토를 시작하므로 처음에는 없다** — 먼저 위의 것을 다 보고,
생길 때까지 기다려(`until [ -f 견주기.txt ]; do sleep 5; done`, 10분쯤) 꼭 읽는다.  부탁으로 설명되지 않는 줄은 따라가 본다.
화면이 굳는 시간을 재는 일은 견주기.txt 가 생긴 뒤에 한다(그 전에는 컴퓨터가 붐빈다).
'다시 돌려서야 통과한 시험' 줄은 고치기 전 코드와 번갈아 5번씩 돌려 본다.  고치기 전 코드는 한 번도 안 지고 고친 코드만 질 때에만 '확인'이다.
'확인'은 **이번 diff 가 만든 것만**이다: 고치기 전 코드에서도 똑같이 일어나면(실행해 견줌) 확인이 아니다.  덜 나아진 것은 흠이 아니다.
**저장소 안에서는 읽기만 한다**(파일 만들기 · checkout · stash 금지 — 함께 도는 견주기가 헛돈다).  고치기 전 코드는 `git archive {start} | tar -x -C <임시 폴더>` 로 꺼낸다.
의심마다 작은 스크립트(QT_QPA_PLATFORM=offscreen, 임시 폴더)로 일으켜 본다.  뒤에서 도는 일은 도중에 죽는 경우도 일으키고, 사용자가 하는 동작은 첫 걸음에서 멈추지 말고 끝까지 해 본다.
이번 변경 때문에 화면이 0.5초 넘게 더 굳는 것은 '확인'이다(고치기 전 코드도 같이 재어 견준다).  답은 같은 폴더의 검토.txt 에 한 줄에 하나씩, 탭으로 나눠 적는다:
견주기<탭>견주기.txt 맨 윗줄의 번호 — 늘 첫 줄.  30분을 기다려도 그 파일이 없으면 번호 대신 `못 봄`
확인<탭>무엇을 하면 무엇이 잘못 보이는지 (어떻게 일으켰는지)
의심<탭>일으켜 보지 못한 것 (까닭) — 많아야 3개
찾은 것이 없으면 첫 줄 아래에 `없음` 한 줄.
"""
HOOK = """#!/bin/sh
# 앱 점검을 통과한 것만 올린다 — check_before_merge.py 의 install_hook 이 걸었다.
python="{python}"; check=scripts/internal/check_before_merge.py
if ! grep -qs install_hook "$check"; then        # 이 점검을 모르던 때의 브랜치
    echo "이 폴더에는 앱 점검이 없어 점검하지 않고 올립니다." >&2
    exit 0
fi
[ -x "$python" ] || python=python3
PYTHONUTF8=1 exec "$python" "$check" --push
"""


def default_branch() -> str:
    """``updater.DEFAULT_BRANCH`` 를 글자로 읽는다(앱을 import 하지 않게)."""
    m = re.search(r'^DEFAULT_BRANCH\s*=\s*"([^"]+)"', UPDATER.read_text(encoding="utf-8"), re.M)
    if not m:
        raise SystemExit("updater.py 에서 DEFAULT_BRANCH 를 못 찾았습니다")
    return m.group(1)


def git(*args: str, **env) -> subprocess.CompletedProcess:
    return subprocess.run(["git", *args], cwd=ROOT, capture_output=True, text=True, encoding="utf-8", env={**os.environ, **env})


def git_path(name: str) -> Path:
    return ROOT / git("rev-parse", "--git-path", name).stdout.strip()


def lacking() -> list[str]:
    """없거나, 깔려 있어도 불러올 수 없는 것 — 이대로 돌리면 앱 시험이 건너뛰어지고도 통과로 보인다."""
    out = []
    for name in TOOLS:
        try:
            importlib.import_module(name)
        except Exception:
            out.append(name)
    return out


def install_hook() -> None:
    """git push 자리에 확인을 건다.  쓰던 훅이나 훅 폴더 설정이 이미 있으면 건드리지 않는다."""
    if git("rev-parse", "--git-dir").returncode or git("config", "core.hooksPath").stdout.strip():
        return
    hook = git_path("hooks/pre-push")
    old = hook.read_text(encoding="utf-8", errors="replace") if hook.exists() else ""
    new = HOOK.format(python=Path(sys.executable).as_posix())
    if old != new and (not old or "install_hook" in old):
        hook.parent.mkdir(parents=True, exist_ok=True)
        hook.write_text(new, encoding="utf-8", newline="\n")
        hook.chmod(0o755)


def folder_tree() -> str:
    """지금 폴더를 통째로 커밋하면 나올 내용 번호(tree) — 커밋하지 않고도 같은 번호를 안다."""
    with tempfile.TemporaryDirectory(prefix="aoi-check-") as tmp:
        index = str(Path(tmp, "index"))
        for args in (("read-tree", "HEAD"), ("add", "-A")):
            r = git(*args, GIT_INDEX_FILE=index)
            if r.returncode:
                raise SystemExit(f"git {args[0]} 이 안 됩니다: {r.stderr.strip()}")
        return git("write-tree", GIT_INDEX_FILE=index).stdout.strip()


def changed_files(old: str, new: str) -> set[str]:
    """앱 밖으로 옮긴 파일도 옛 자리로 센다."""
    return {name for name in git("diff", "-z", "--name-only", "--no-renames", old, new).stdout.split("\0") if name}


def whats_new_warning(files: set[str]) -> str | None:
    touched = sorted(f for f in files if f.startswith(USER_FACING))
    if not touched or WHATS_NEW in files:
        return None
    more = f" 외 {len(touched) - 3}개" if len(touched) > 3 else ""
    return f"화면 · 문구가 바뀌었는데 whats_new.py 가 그대로입니다: {', '.join(touched[:3])}{more}"


def run_pytest(*args: str) -> int:
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")} | {"QT_QPA_PLATFORM": "offscreen"}
    return subprocess.run([sys.executable, "-m", "pytest", "-q", "--tb=short", *args], cwd=ROOT, env=env, stdin=subprocess.DEVNULL).returncode


def noted(name: str) -> list[str]:
    """방금 돌린 시험이 남긴 이름들 — ``cache/lastfailed``(진 것) · ``aoi/stuck``(멈춰서 끊은 것, conftest 가 적는다)."""
    f = ROOT / ".pytest_cache/v" / name
    return list(json.loads(f.read_text(encoding="utf-8"))) if f.exists() else []


def quick_tests() -> bool:
    """규칙 시험부터 — 여기서 질 것을 2분 뒤에 알지 않게.  지면 더 돌리지 않는다(붐벼서 질 것이 없는 시험들이다)."""
    files = [f for f in (f"dev/tests/test_{n}.py" for n in QUICK) if (ROOT / f).exists()]
    if not files or not run_pytest(*files):
        return True
    lost = [x for x in noted("cache/lastfailed") if x.split("::")[0] in files]
    print(f"[1/4] 규칙 시험 ......... ✗ 실패: {', '.join(lost) or '위에 적힌 것'}\n      여기서 멈춥니다(전체 시험은 돌리지 않음) — 고치고 다시 돌립니다.")
    return False


def run_tests() -> tuple[bool, list[str]]:
    """전체 시험.  진 것만 더 돌린다 — 컴퓨터가 바빠서 진 것일 수 있다.  돌려주는 것: (통과, 다시 돌려서야 통과한 시험).
    늘 xdist 로 돌린다 — 멈춘 시험을 끊으면 그것을 돌리던 일꾼이 꺼지는데, 혼자 돌리면 거기서 전부 끝나 버린다."""
    if not (left := run_pytest("-n", str(min(4, os.cpu_count() or 1)))):
        return True, []
    first, stuck = noted("cache/lastfailed") if left == 1 else [], set(noted("aoi/stuck"))
    for turn in range(1, RETRIES + 1):
        if left != 1:
            break
        print(f"  실패한 것만 더 돌립니다({turn}/{RETRIES})", flush=True)
        left = run_pytest("--lf", "-n", "1")
        if left and (again := stuck & set(noted("aoi/stuck"))):
            print(f"  다시 돌려도 멈춥니다: {', '.join(sorted(again))}")
            break
    return left == 0, first if left == 0 else []


def compare_apps(old: str, new: str) -> list[dict]:
    sys.path.insert(0, str(Path(__file__).parent))
    import app_check
    return app_check.Check(WORK).run(old, new)


def numbers(text: str) -> set[int]:
    """'1-4,7' → {1, 2, 3, 4, 7}"""
    out = set()
    for part in text.split(","):
        a, _, b = part.strip().partition("-")
        out |= set(range(int(a), int(b or a) + 1))
    return out


def items(record: dict) -> list[dict]:
    """까닭이 있어야 하는 것 — 검토에서 확인한 흠."""
    found = [x for kind, x in record.get("검토") or [] if kind == "확인"]
    return [{"번호": n, "글": f"{n}. 검토에서 확인: {x}"} for n, x in enumerate(found, 1)]


def read_review(path: str) -> tuple[str, list[list[str]]]:
    """→ (본 견주기의 번호 — 못 보았거나 안 적었으면 "", 찾은 것들)."""
    lines = [x.strip() for x in Path(path).read_text(encoding="utf-8").splitlines() if x.strip()]
    kind, _, seen = lines[0].partition("\t") if lines else ("", "", "")
    if kind == "견주기":
        del lines[0]
    if lines == ["없음"]:
        return seen.strip(), []
    out = [[kind.strip(), text.strip()] for kind, _, text in (x.partition("\t") for x in lines)]
    if not out or any(kind not in ("확인", "의심") or not text for kind, text in out):
        raise SystemExit(f"--review {path}: 첫 줄 '견주기<탭>번호' 다음에 줄마다 '확인<탭>글' 또는 '의심<탭>글', 없으면 '없음' 한 줄이어야 합니다")
    return seen.strip() if kind == "견주기" else "", out


def ask_review(where: Path, start: str, tree: str) -> None:
    """견주기 결과 없이도 시작할 수 있는 부탁문."""
    where.mkdir(parents=True, exist_ok=True)
    (where / "diff.patch").write_text(git("diff", "-U12", start, tree, "--", *APP).stdout, encoding="utf-8")
    (where / "지시.md").write_text(REVIEW.replace("{start}", start), encoding="utf-8")


def compared(tree: str, record: dict) -> tuple[str, str]:
    """검토에 넘길 견주기 결과 → (그것을 보았다는 번호, 견주기.txt 의 글)."""
    lines = [c["글"] for c in record["달라진 곳"]] + [f"다시 돌려서야 통과한 시험: {x}" for x in record["흔들린 시험"]]
    seen = hashlib.md5("\n".join([tree, *lines]).encode()).hexdigest()[:6]
    return seen, "\n".join([f"견주기 번호: {seen}", f"그림: {WORK / '달라진 곳'}", *(lines or ["달라진 곳 없음"])]) + "\n"


def take_review(record: dict, path: str) -> dict:
    """검토 답을 기록에 넣을 모양으로.  견주기 결과를 안 본 답은 '먼저 한 검토' 로만 남긴다 — 그것만으로는 올라가지 않는다."""
    seen, found = read_review(path)
    if record.get("견주기", "") not in ("", seen):               # 견주기가 아직 안 끝났을 때(None)도 여기다
        return {"먼저 한 검토": found}
    left_out = [x for x in record.get("먼저 한 검토", []) if x[0] == "확인" and x not in found]      # 먼저 확인한 흠이 말없이 빠지지 않게
    return {"검토": found + left_out}


def unexplained(record: dict) -> list[dict]:
    return [c for c in items(record) if not record["까닭"].get(str(c["번호"]))]


def refused(record: dict | None) -> str | None:
    """올리지 못하는 까닭."""
    if record is None:
        return "이대로 점검한 적이 없습니다"
    if not record["시험"]:
        return "실패한 시험이 있습니다"
    if record.get("견주기", "") is None:
        return "앱 견주기가 끝나지 않았습니다"
    if record.get("검토", []) is None:
        return "검토가 앱 견주기 결과를 아직 보지 않았습니다" if "먼저 한 검토" in record else "따로 검토를 받지 않았습니다"
    left = unexplained(record)
    return f"까닭을 적지 않은 확인한 흠이 {len(left)}개 있습니다" if left else None


def reply_lines(start: str, record: dict) -> list[str]:
    """답글에 적을 줄 — 달라진 곳과 바뀐 골든을 말없이 넘기지 않게 바로 만든다."""
    names = git("ls-tree", "-z", "--name-only", start, "dev/골든/").stdout.split("\0")
    old = {Path(n).name: json.loads(git("show", f"{start}:{n}").stdout) for n in names if n.endswith(".json")}
    now = {p.name: json.loads(p.read_text(encoding="utf-8")) for p in sorted((ROOT / "dev" / "골든").glob("*.json"))}

    def said(g: dict) -> str:
        return f"{g['지키는 것']}: {g['답']} ({g['말씀'][0]} “{g['말씀'][1]}”)"
    groups = {}
    for c in items(record):
        if why := record["까닭"].get(str(c["번호"])):
            groups.setdefault(f"{why} — 확인한 것 {{}}개", []).append(c["글"])
    groups |= {
        "바뀐 골든 {}개": [f"{said(old[n])} → {g['답']} (이번 “{g['말씀'][1]}”). 되돌리시려면 “되돌려”."
                      for n, g in now.items() if n in old and g["답"] != old[n]["답"]],
        "새로 적은 골든 {}개": [said(g) for n, g in now.items() if n not in old],
        "사라진 골든 {}개": [said(g) for n, g in old.items() if n not in now]}
    return [line for title, lines in groups.items() if lines
            for line in (title.replace("{}", str(len(lines))), *(f"- {x}" for x in lines))]


def check(base: str, because: list[str], review: str | None = None) -> bool:
    start, tree = git("merge-base", base, "HEAD").stdout.strip(), folder_tree()      # 기본 브랜치와 갈라진 자리
    if not start:
        raise SystemExit(f"{base} 와 갈라진 자리를 찾지 못했습니다 — git fetch 를 먼저 합니다")
    where = git_path("aoi-check") / f"{tree}.json"
    files = changed_files(start, tree)

    def keep(**more) -> dict:
        """기록에 더해 남긴다.  견주는 동안 다른 곳에서 --review 를 받았을 수 있어 늘 남아 있는 것 위에 고친다."""
        if folder_tree() != tree:
            raise SystemExit("점검하는 동안 파일이 바뀌었습니다.  다시 돌립니다.")
        now = (json.loads(where.read_text(encoding="utf-8")) if where.exists() else {}) | more
        where.parent.mkdir(parents=True, exist_ok=True)
        where.write_text(json.dumps(now, ensure_ascii=False, indent=1), encoding="utf-8")
        return now

    if where.exists():
        record = json.loads(where.read_text(encoding="utf-8"))
        print("[1/4] 전체 시험 ......... 통과한 그대로")
    elif review:
        raise SystemExit("--review: 이 폴더 그대로는 아직 점검하지 않았습니다 — --review 없이 먼저 돌립니다(고친 뒤에는 검토도 새로 받습니다)")
    else:
        if gone := lacking():
            raise SystemExit(f"✗ 돌리지 못했습니다 — {', '.join(gone)} 을(를) 불러올 수 없습니다: "
                             "python -m pip install -r requirements.txt -r dev/requirements-dev.txt")
        if not quick_tests():
            return False
        print("[1/4] 전체 시험 ......... 실행(2분쯤)", flush=True)
        passed, shaky = run_tests()
        print("[1/4] 전체 시험 ......... " + ("통과" if passed else f"✗ 실패: {', '.join(noted('cache/lastfailed')) or '위에 적힌 것'}"), flush=True)
        if not passed:
            return False
        app = any(f.startswith(APP) for f in files)            # 앱이 그대로면 견줄 것도 검토할 것도 없다
        record = keep(**{"시험": True, "흔들린 시험": shaky, "달라진 곳": [], "견주기": None if app else "", "검토": None if app else [], "까닭": {}})

    folder = Path(tempfile.gettempdir(), "aoi-review", tree[:12])
    if record.get("검토", []) is None and not review:
        ask_review(folder, start, tree)
    if record.get("견주기", "") is None and not review:
        (folder / "견주기.txt").unlink(missing_ok=True)
        print("[2/4] 앱 견주기 ......... 실행(8분쯤) — 끝나기를 기다리지 말고 **따로 검토를 지금 시작합니다**\n"
              f"      폴더: {folder}\n"
              "      ① request.txt 에 부탁하신 말씀을 그대로 적습니다\n"
              "      ② 서브에이전트(sonnet)에게 지시.md 대로 시킵니다(답은 검토.txt)", flush=True)
        t = time.time()
        changes = compare_apps(git("rev-parse", f"{start}^{{tree}}").stdout.strip(), tree)
        record["달라진 곳"] = [{"번호": c["번호"], "글": c["글"]} for c in changes]
        record = keep(**{"달라진 곳": record["달라진 곳"], "견주기": compared(tree, record)[0]})
        print(f"[2/4] 앱 견주기 ......... {time.time() - t:.0f}초, 달라진 곳 {len(changes)}개(참고)")
    else:
        said = {None: "✗ 아직 — 도는 중이면 끝나기를 기다리고, 끊겼으면 --review 없이 다시 돌립니다", "": "앱이 그대로라 건너뜀"}
        print(f"[2/4] 앱 견주기 ......... {said.get(record.get('견주기', '그대로'), '견준 그대로')}")
    if record.get("견주기") and record.get("검토", []) is None:
        folder.mkdir(parents=True, exist_ok=True)
        half = folder / "견주기.쓰는중"
        half.write_text(compared(tree, record)[1], encoding="utf-8")
        half.replace(folder / "견주기.txt")                    # 기다리던 검토가 쓰다 만 것을 읽지 않게

    if review:
        record = keep(**take_review(record, review))
    known = {c["번호"] for c in items(record)}
    for text in because:
        which, _, why = text.partition("=")
        if not why.strip() or not (asked := numbers(which)) <= known:
            raise SystemExit(f"--because “{text}”: '번호=까닭' 이어야 하고, 번호는 검토에서 확인한 흠에 있어야 합니다")
        record = keep(까닭=record["까닭"] | {str(n): why.strip() for n in asked})
    left = unexplained(record)
    print("".join(f"  {c['글']}\n" for c in left), end="")
    done = record.get("검토", []) is not None
    if done:
        print(f"[3/4] 따로 검토 ......... 확인한 흠 {sum(k == '확인' for k, _ in record.get('검토') or [])}개")
        print("".join(f"  참고(일으켜 보지 못함): {x}\n" for k, x in record.get("검토") or [] if k == "의심"), end="")
    elif review:
        print("[3/4] 따로 검토 ......... ✗ 아직 — 견주기 결과를 보지 않은 답입니다(첫 줄의 번호가 없거나 다름)\n"
              f"      검토한 서브에이전트에게 {folder}/견주기.txt 까지 보고 검토.txt 를 고치게 한 뒤, 다시 --review 로 돌립니다.")
        if bad := [x for k, x in record["먼저 한 검토"] if k == "확인"]:
            print("".join(f"  먼저 확인한 흠: {x}\n" for x in bad) + "      고칠 것이면 견주기를 기다리지 말고 고친 뒤 처음부터 다시 돌립니다.")
    else:
        print(f"[3/4] 따로 검토 ......... ✗ 아직 — 검토가 끝나면 다시 돌립니다: --review {folder}/검토.txt\n"
              "      아직 안 시켰으면 그 폴더의 request.txt 에 부탁하신 말씀을 적고, 서브에이전트(sonnet)에게 지시.md 대로 시킵니다.")
    if warn := whats_new_warning(files):
        print(f"      ⚠ {warn}")
    if not done:
        return False
    if left:
        print(f"[4/4] 확인한 흠 {len(left)}개가 남았습니다 — 고치고 다시 돌립니다.  부탁대로인 것이면 까닭을 적습니다: --because \"1=부탁하신 말씀\"\n"
              f"      눌러 본 전후 그림은 {WORK / '달라진 곳'}")
        return False
    lines = reply_lines(start, record)
    print("[4/4] 답글에 적을 것 .... " + ("아래 — 부품 이름은 쉬운 말로 풀어 적습니다" if lines else "없음"))
    print("".join(f"  {x}\n" for x in lines), end="")
    return True


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--because", action="append", default=[], metavar="번호=까닭", help="확인한 흠이 부탁대로인 까닭(부탁하신 말씀)")
    ap.add_argument("--review", metavar="파일", help="따로 검토한 답(지시.md 의 꼴)")
    ap.add_argument("--no-fetch", action="store_true", help="원격을 받아 오지 않는다")
    ap.add_argument("--push", action="store_true", help=argparse.SUPPRESS)      # 훅이 부른다 — git 이 올릴 커밋을 stdin 으로 준다
    a = ap.parse_args(argv)

    if a.push:
        for line in sys.stdin:                                  # <내 가지> <커밋> <저쪽 가지> <저쪽 커밋>
            commit = line.split()[1]
            tree = git("rev-parse", f"{commit}^{{tree}}").stdout.strip()
            start = git("merge-base", f"origin/{default_branch()}", commit).stdout.strip()
            if not commit.strip("0") or start == commit or git("cat-file", "-e", f"{commit}:{Path(__file__).relative_to(ROOT).as_posix()}").returncode:
                continue                                        # 저쪽 가지를 지우는 것 · 이미 기본 브랜치에 있는 것 · 이 점검을 모르던 때의 커밋
            where = git_path("aoi-check") / f"{tree}.json"
            if why := refused(json.loads(where.read_text(encoding="utf-8")) if where.exists() else None):
                print(f"✗ 올리지 않았습니다 — {commit[:8]}: {why}.\n"
                      "  이 커밋을 꺼내 둔 채 python scripts/internal/check_before_merge.py 를 돌리고 나온 대로 합니다.\n"
                      "  이 컴퓨터가 앱을 띄우지 못하는 탓일 때만 git push --no-verify 로 올리고, 답글 첫 줄에 까닭을 적습니다.")
                return 1
        return 0
    install_hook()
    branch = default_branch()
    if not a.no_fetch and (r := git("fetch", "--quiet", "origin", branch)).returncode:
        print(f"⚠ 원격을 받아 오지 못해 가지고 있는 것으로 봅니다: {r.stderr.strip()}")
    return 0 if check(f"origin/{branch}", a.because, a.review) else 1


if __name__ == "__main__":
    sys.exit(main())
