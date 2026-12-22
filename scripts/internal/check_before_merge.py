"""합치기(머지) 전 검사 — CLAUDE.md 의 절차 규칙 중 사람이 잊기 쉬운 3개를 기계가 본다(개선점 M3, 2026-12-16).

    python scripts/internal/check_before_merge.py            # 원격을 받아 온 뒤 검사
    python scripts/internal/check_before_merge.py --no-fetch # 받아 오지 않고 검사

  [1/3] Qt 없이 도는 테스트(``-m "not ui"``)가 통과하는가 — 실패하면 끝 코드 1.
  [2/3] 화면(ui/) · 문구(ko.py)가 바뀌었는데 업데이트 안내(whats_new.py)는 그대로인가 — 경고만.
        내부 정리 · 테스트만 바꾼 경우는 안내를 적지 않는 게 맞으므로 막지 않는다.
  [3/3] dev 가 기본 브랜치를 다 담고 있는가 — 경고만(기본 브랜치에 머지했으면 dev 에도 합친다).

배경: 안내 누락 · 테스트 실패 머지 · dev 뒤처짐이 모두 '알던 규칙을 그때 안 떠올림' 이었다.
저장소에 CI 가 없어서 이 스크립트가 그 자리를 대신한다.  개발 전용이라 배포에 나가지 않는다
(``scripts/`` 는 ``updater._UPDATE_KEEP_ONLY`` 에 적은 bat 만 나간다).
"""
from __future__ import annotations

import argparse
import os
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
UPDATER = ROOT / "aoi_verification" / "app" / "utils" / "updater.py"
WHATS_NEW = "aoi_verification/app/i18n/whats_new.py"
USER_FACING = ("aoi_verification/app/ui/", "aoi_verification/app/i18n/ko.py")
DEV = "dev"


def default_branch() -> str:
    """``updater.DEFAULT_BRANCH`` 를 글자로 읽는다(앱을 import 하지 않게)."""
    m = re.search(r'^DEFAULT_BRANCH\s*=\s*"([^"]+)"', UPDATER.read_text(encoding="utf-8"), re.M)
    if not m:
        raise SystemExit("updater.py 에서 DEFAULT_BRANCH 를 못 찾았습니다")
    return m.group(1)


def git(*args: str) -> subprocess.CompletedProcess:
    return subprocess.run(["git", *args], cwd=ROOT, capture_output=True, text=True, encoding="utf-8")


def changed_files(base: str) -> set[str]:
    """기본 브랜치와 갈라진 뒤 바뀐 파일 + 아직 커밋하지 않은 변경."""
    out: set[str] = set()
    for args in (("diff", "--name-only", f"{base}...HEAD"), ("diff", "--name-only", "HEAD"),
                 ("ls-files", "--others", "--exclude-standard")):
        r = git(*args)
        if r.returncode == 0:
            out.update(line.strip() for line in r.stdout.splitlines() if line.strip())
    return out


def whats_new_warning(files: set[str]) -> str | None:
    touched = sorted(f for f in files if f.startswith(USER_FACING))
    if not touched or WHATS_NEW in files:
        return None
    more = f" 외 {len(touched) - 3}개" if len(touched) > 3 else ""
    return f"화면 · 문구가 바뀌었는데 whats_new.py 가 그대로입니다: {', '.join(touched[:3])}{more}"


def dev_behind(base: str) -> int | None:
    r = git("rev-list", "--count", f"origin/{DEV}..{base}")
    return int(r.stdout.strip()) if r.returncode == 0 and r.stdout.strip().isdigit() else None


def run_tests() -> bool:
    cmd = [sys.executable, "-m", "pytest", "-q", "-m", "not ui"]
    try:
        import xdist  # noqa: F401  (있으면 병렬)
        cmd += ["-n", "auto"]
    except ImportError:
        pass
    env = dict(os.environ, QT_QPA_PLATFORM="offscreen")
    return subprocess.run(cmd, cwd=ROOT, env=env).returncode == 0


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--no-fetch", action="store_true", help="원격을 받아 오지 않는다")
    ap.add_argument("--skip-tests", action="store_true", help="[1/3] 을 건너뛴다(2 · 3 만 빠르게)")
    a = ap.parse_args(argv)

    branch = default_branch()
    base = f"origin/{branch}"
    if not a.no_fetch:
        r = git("fetch", "--quiet", "origin", branch, DEV)
        if r.returncode:
            print(f"⚠ 원격을 받아 오지 못해 가지고 있는 것으로 봅니다: {r.stderr.strip()}")

    ok = True
    if a.skip_tests:
        print("[1/3] 테스트 (Qt 없이) ........ 건너뜀")
    else:
        print("[1/3] 테스트 (Qt 없이) ........ 실행")
        ok = run_tests()
        print("[1/3] 테스트 (Qt 없이) ........ " + ("통과" if ok else "✗ 실패 — 머지하지 마세요"))

    warn = whats_new_warning(changed_files(base))
    print("[2/3] 업데이트 안내 ........... " + (f"⚠ {warn}" if warn else "확인"))

    behind = dev_behind(base)
    if behind is None:
        print(f"[3/3] dev ⊇ 기본 브랜치 ....... ⚠ origin/{DEV} 또는 {base} 를 찾지 못했습니다")
    elif behind:
        print(f"[3/3] dev ⊇ 기본 브랜치 ....... ⚠ dev 가 {behind}커밋 뒤 — 기본 → dev PR 로 맞추세요")
    else:
        print("[3/3] dev ⊇ 기본 브랜치 ....... 확인")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
