"""올리기(git push) 전 검사 — 사람이 잊기 쉬운 3개를 기계가 본다(개선점 M3 2026-12-16 · 사용자 결정 2026-12-25).

    git push                                                  # 저절로 돈다(아래) — 올리는 커밋을 본다
    python scripts/internal/check_before_merge.py             # 손으로 돌릴 때 — 지금 폴더를 본다
    python scripts/internal/check_before_merge.py --no-fetch  # 원격을 받아 오지 않고

  [1/3] 앱이나 그 맞는 답이 기본 브랜치와 달라졌으면 세 점검(화면 견주기 · 실제 조건 · 골든, 약 15초) — 걸리면 올리지 않는다.
  [2/3] 화면(ui/) · 문구(ko.py)가 바뀌었는데 업데이트 안내(whats_new.py)는 그대로인가 — 알려만 준다.
        내부 정리 · 테스트만 바꾼 경우는 안내를 적지 않는 게 맞으므로 막지 않는다.
  [3/3] 답글에 적을 것 — 바뀐 골든 · 달라진 화면.

배경: 안내 누락 · 테스트 실패 머지가 모두 '알던 규칙을 그때 안 떠올림' 이었다.  저장소에 CI 가 없고 프로젝트
쓰레드에서는 .claude 설정의 훅도 돌지 않아, 테스트를 돌리는 순간 git 의 pre-push 자리에 이 검사를 건다
(``install_hook`` ← ``dev/tests/conftest.py``).  개발 전용이라 배포에 나가지 않는다
(``scripts/`` 는 ``updater._UPDATE_KEEP_ONLY`` 에 적은 bat 만 나간다).
"""
from __future__ import annotations

import argparse
import contextlib
import importlib
import importlib.util
import json
import os
import re
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
UPDATER = ROOT / "aoi_verification" / "app" / "utils" / "updater.py"
WHATS_NEW = "aoi_verification/app/i18n/whats_new.py"
USER_FACING = ("aoi_verification/app/ui/", "aoi_verification/app/i18n/ko.py")
APP = ("aoi_verification/", "main.py", "requirements.txt", "runtime/")
APP_CHECKS = ("dev/tests/test_app_check.py", "dev/tests/test_golden.py")
ANSWERS = ("dev/골든/", "dev/화면목록.tsv", "scripts/internal/app_check.py", *APP_CHECKS)      # 앱을 무엇에 견주는가
TOOLS = ("PyQt6.QtWidgets", "cv2", "PIL", "pytest")        # 점검이 앱을 띄우는 데 쓰는 것
HOOK = """#!/bin/sh
# 앱 점검 — 테스트를 돌리면 저절로 걸린다(check_before_merge.py 의 install_hook).
python="{python}"; check=scripts/internal/check_before_merge.py
if ! grep -qs install_hook "$check"; then        # 이 점검을 모르던 때의 브랜치
    echo "이 폴더에는 앱 점검이 없어 점검하지 않고 올립니다." >&2
    exit 0
fi
if [ ! -x "$python" ]; then
    echo "앱 점검을 돌리던 파이썬이 없어져 올리지 않았습니다: $python" >&2
    echo "PyQt6 가 있는 파이썬으로 테스트를 한 번 돌리면 다시 걸립니다." >&2
    exit 1
fi
PYTHONUTF8=1 exec "$python" "$check" --push
"""


def default_branch() -> str:
    """``updater.DEFAULT_BRANCH`` 를 글자로 읽는다(앱을 import 하지 않게)."""
    m = re.search(r'^DEFAULT_BRANCH\s*=\s*"([^"]+)"', UPDATER.read_text(encoding="utf-8"), re.M)
    if not m:
        raise SystemExit("updater.py 에서 DEFAULT_BRANCH 를 못 찾았습니다")
    return m.group(1)


def git(*args: str) -> subprocess.CompletedProcess:
    return subprocess.run(["git", *args], cwd=ROOT, capture_output=True, text=True, encoding="utf-8")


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
    """git push 자리에 이 검사를 건다.  쓰던 훅이나 훅 폴더 설정이 이미 있으면 건드리지 않고,
    앱을 못 띄우는 파이썬은 이미 걸린 것을 밀어내지 않는다."""
    where = git("rev-parse", "--git-path", "hooks/pre-push")
    if where.returncode or git("config", "core.hooksPath").stdout.strip():
        return
    hook = ROOT / where.stdout.strip()
    old = hook.read_text(encoding="utf-8", errors="replace") if hook.exists() else ""
    new = HOOK.format(python=Path(sys.executable).as_posix())
    if old != new and (not old or ("install_hook" in old and not lacking())):
        hook.parent.mkdir(parents=True, exist_ok=True)
        hook.write_text(new, encoding="utf-8", newline="\n")
        hook.chmod(0o755)


def changed_files(base: str, commit: str | None) -> set[str]:
    """기본 브랜치와 갈라진 뒤 바뀐 파일.  커밋을 주지 않으면 지금 폴더(아직 커밋하지 않은 것까지)."""
    diff = ("diff", "-z", "--name-only", "--no-renames")        # 앱 밖으로 옮긴 파일도 옛 자리로 센다
    asks = [(*diff, f"{base}...{commit or 'HEAD'}")]
    if not commit:
        asks += [(*diff, "HEAD"), ("ls-files", "-z", "--others", "--exclude-standard")]
    return {name for args in asks for name in git(*args).stdout.split("\0") if name}


@contextlib.contextmanager
def laid_out(commit: str):
    """커밋 그대로를 임시 폴더에 펼친다 — 작업 폴더에는 아직 커밋하지 않은 일이 섞여 있다."""
    with tempfile.TemporaryDirectory(prefix="aoi-push-", ignore_cleanup_errors=True) as tmp:
        env = dict(os.environ, GIT_INDEX_FILE=str(Path(tmp, "index")))
        for args in (("read-tree", commit), ("checkout-index", "--all", f"--prefix={Path(tmp).as_posix()}/tree/")):
            subprocess.run(["git", *args], cwd=ROOT, env=env, check=True)
        yield Path(tmp, "tree")


def whats_new_warning(files: set[str]) -> str | None:
    touched = sorted(f for f in files if f.startswith(USER_FACING))
    if not touched or WHATS_NEW in files:
        return None
    more = f" 외 {len(touched) - 3}개" if len(touched) > 3 else ""
    return f"화면 · 문구가 바뀌었는데 whats_new.py 가 그대로입니다: {', '.join(touched[:3])}{more}"


def run_app_checks(tree: Path) -> bool:
    """그 폴더의 앱을 띄워 세 점검을 돌린다."""
    cmd = [sys.executable, "-m", "pytest", "-q", "--tb=short", *APP_CHECKS]
    if importlib.util.find_spec("xdist"):       # 있으면 나란히
        cmd += ["-n", "3"]
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}     # push 하는 git 이 넣어 둔 것은 뺀다
    return subprocess.run(cmd, cwd=tree, env=dict(env, QT_QPA_PLATFORM="offscreen"),
                          stdin=subprocess.DEVNULL).returncode == 0


def reply_lines(start: str, tree: Path) -> list[str]:
    """답글에 적을 줄 — 바뀐 골든과 달라진 화면을 말없이 넘기지 않게 파일에서 바로 만든다."""
    def then(path: str) -> str:
        return git("show", f"{start}:{path}").stdout
    names = git("ls-tree", "-z", "--name-only", start, "dev/골든/").stdout.split("\0")
    old = {Path(n).name: json.loads(then(n)) for n in names if n.endswith(".json")}
    now = {p.name: json.loads(p.read_text(encoding="utf-8")) for p in sorted((tree / "dev" / "골든").glob("*.json"))}

    def said(g: dict) -> str:
        return f"{g['지키는 것']}: {g['답']} ({g['말씀'][0]} “{g['말씀'][1]}”)"
    groups = {
        "바뀐 골든 {}개": [f"{said(old[n])} → {g['답']} (이번 “{g['말씀'][1]}”). 되돌리시려면 “되돌려”."
                      for n, g in now.items() if n in old and g["답"] != old[n]["답"]],
        "새로 적은 골든 {}개": [said(g) for n, g in now.items() if n not in old],
        "사라진 골든 {}개": [said(g) for n, g in old.items() if n not in now]}
    listed, before = tree / "dev" / "화면목록.tsv", then("dev/화면목록.tsv")
    if before and listed.exists():
        sys.path.insert(0, str(Path(__file__).parent))
        import app_check
        diff = app_check.changes(app_check.parse(before), app_check.parse(listed.read_text(encoding="utf-8")), {})
        groups["달라진 화면 {}줄"] = [x for x in diff if not x.startswith("옛 이름이 남음")]
    return [line for title, lines in groups.items() if lines
            for line in (title.format(len(lines)), *(f"- {x}" for x in lines))]


def check(tree: Path, base: str, commit: str | None = None) -> bool:
    """``tree`` 에 있는 앱을 본다.  ``commit`` 은 그것이 어느 커밋인지(없으면 지금 폴더)."""
    start = git("merge-base", base, commit or "HEAD").stdout.strip()      # 기본 브랜치와 갈라진 자리(모르면 빈 글)
    files = changed_files(base, commit)
    gone = [name for name in APP_CHECKS if not (tree / name).exists()]
    ok = True
    if start and not any(f.startswith(APP + ANSWERS) for f in files):
        said = "앱이 그대로라 건너뜀"
    elif gone and files.isdisjoint(gone):
        said = "앱 점검이 없던 때의 커밋이라 건너뜀"
    elif gone:
        ok, said = False, f"✗ 점검 파일이 없어졌습니다: {', '.join(gone)}"
    elif lacking():
        ok, said = False, (f"✗ 돌리지 못했습니다 — {', '.join(lacking())} 을(를) 불러올 수 없습니다: "
                           "python -m pip install -r requirements.txt -r dev/requirements-dev.txt")
    else:
        print("[1/3] 앱 점검 ........... 실행(약 15초)", flush=True)
        ok = run_app_checks(tree)
        said = "통과" if ok else "✗ 걸렸습니다"
    print(f"[1/3] 앱 점검 ........... {said}")
    warn = whats_new_warning(files)
    print("[2/3] 업데이트 안내 ..... " + (f"⚠ {warn}" if warn else "확인"))
    lines = reply_lines(start, tree) if start else []
    print("[3/3] 답글에 적을 것 .... " + ("아래 — 기본 브랜치와 달라진 것 모두입니다.  이번 일의 것만, 부품 이름은 쉬운 말로 풀어 적습니다"
                                     if lines else "없음"))
    print("".join(f"  {x}\n" for x in lines), end="")
    return ok


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--no-fetch", action="store_true", help="원격을 받아 오지 않는다")
    ap.add_argument("--push", action="store_true", help=argparse.SUPPRESS)      # 훅이 부른다 — git 이 올릴 커밋을 stdin 으로 준다
    a = ap.parse_args(argv)

    branch = default_branch()
    if not a.no_fetch:
        r = git("fetch", "--quiet", "origin", branch)
        if r.returncode:
            print(f"⚠ 원격을 받아 오지 못해 가지고 있는 것으로 봅니다: {r.stderr.strip()}")
    if a.push:
        ok = True
        commits = dict.fromkeys(line.split()[1] for line in sys.stdin)      # <내 가지> <커밋> <저쪽 가지> <저쪽 커밋>
        for commit in (c for c in commits if c.strip("0")):     # 0 뿐이면 저쪽 가지를 지우는 것
            with laid_out(commit) as tree:
                ok &= check(tree, f"origin/{branch}", commit)
    else:
        ok = check(ROOT, f"origin/{branch}")
    if not ok:
        print("앱 점검에 걸려 올리지 않았습니다.  위에 적힌 대로 고쳐 커밋한 뒤 다시 올립니다.\n"
              "이 컴퓨터가 앱을 띄우지 못하는 탓일 때만 `git push --no-verify` 로 올리고, 답글 첫 줄에 까닭을 적습니다.")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
