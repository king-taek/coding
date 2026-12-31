"""올리기 전 점검 — 순수 판단은 그대로, push 자리에 거는 것은 임시 저장소에서 진짜 ``git push`` 로 본다."""
from __future__ import annotations

import importlib.util
import json
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
SCRIPT = Path("scripts/internal/check_before_merge.py")


def _load(path: Path):
    spec = importlib.util.spec_from_file_location("check_before_merge", path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


CBM = _load(ROOT / SCRIPT)


def test_default_branch_matches_updater_constant():
    from aoi_verification.app.utils import updater
    assert CBM.default_branch() == updater.DEFAULT_BRANCH


def test_ui_change_without_whats_new_warns():
    msg = CBM.whats_new_warning({"aoi_verification/app/ui/pages/match_page.py"})
    assert msg and "whats_new.py" in msg and "match_page.py" in msg


def test_ko_change_without_whats_new_warns():
    assert CBM.whats_new_warning({"aoi_verification/app/i18n/ko.py"})


def test_whats_new_written_or_internal_only_is_quiet():
    assert CBM.whats_new_warning({"aoi_verification/app/ui/x.py", CBM.WHATS_NEW}) is None
    assert CBM.whats_new_warning({"aoi_verification/app/coords/notch.py", "dev/tests/test_x.py"}) is None


def test_many_files_are_counted_not_listed():
    files = {f"aoi_verification/app/ui/w{i}.py" for i in range(5)}
    assert "외 2개" in CBM.whats_new_warning(files)


def test_script_is_not_shipped():
    from aoi_verification.app.utils import updater
    assert "check_before_merge.py" not in updater._UPDATE_KEEP_ONLY["scripts"]


def test_numbers():
    assert CBM.numbers("1-4, 7") == {1, 2, 3, 4, 7}


# ── 점검하고 올리기 ────────────────────────────────────────────────────
def golden(answer: str, day: str, said: str, *before) -> str:
    return json.dumps({"지키는 것": "맨 아래 띠", "답": answer, "말씀": [day, said], "지난 답": list(before)}, ensure_ascii=False)


# 두 앱의 main.py 를 줄마다 견주는 앱 견주기.  '끊김' 파일이 있으면 도중에 꺼진다
COMPARE = '''import os, subprocess, tempfile
from pathlib import Path

class Check:
    def __init__(self, work): pass
    def run(self, old, new):
        print("견주는 중", sorted(p.name for p in Path(tempfile.gettempdir(), "aoi-review").glob("*/*")), flush=True)
        if Path(tempfile.gettempdir(), "끊김").exists():
            os._exit(9)
        a, b = (subprocess.run(["git", "show", f"{c}:main.py"], capture_output=True, text=True).stdout.split() for c in (old, new))
        return [{"번호": n, "글": f"{n}. 단추 {x}"} for n, x in enumerate(sorted(set(a) ^ set(b)), 1)]
'''


@pytest.fixture
def repo(tmp_path, monkeypatch):
    """작은 저장소 + 올릴 곳.  앱은 main.py 하나이고, 그 안에 'bug' 가 있으면 시험이 실패한다."""
    for k in ("GIT_DIR", "GIT_INDEX_FILE", "GIT_WORK_TREE", "GIT_PREFIX"):
        monkeypatch.delenv(k, raising=False)
    work, temp = tmp_path / "work", tmp_path / "temp"
    temp.mkdir()
    for k in ("TMPDIR", "TEMP", "TMP"):                          # 부탁문 폴더(이름이 폴더 내용의 번호)를 다른 시험과 나눠 쓰지 않게
        monkeypatch.setenv(k, str(temp))

    class Repo:
        path = work
        temp = tmp_path / "temp"

        def git(self, *args, ok=True):
            r = subprocess.run(["git", *args], cwd=work, capture_output=True, text=True, encoding="utf-8")
            assert not ok or r.returncode == 0, r.stderr
            return r

        def write(self, files: dict):
            for name, text in files.items():
                f = work / name
                f.parent.mkdir(parents=True, exist_ok=True)
                f.write_text(text, encoding="utf-8")

        def commit(self):
            self.git("add", "-A")
            self.git("commit", "-qm", "x")

        def run(self, *args):
            r = subprocess.run([sys.executable, str(SCRIPT), *args], cwd=work, capture_output=True, text=True, encoding="utf-8")
            return r.returncode == 0, r.stdout + r.stderr

        def answer(self, found: str, seen: str | None = None) -> str:
            """검토 답 파일.  ``seen`` 을 안 주면 견주기.txt 의 번호를 적는다."""
            if seen is None:
                (note,) = temp.glob("aoi-review/*/견주기.txt")
                seen = note.read_text(encoding="utf-8").splitlines()[0].removeprefix("견주기 번호: ")
            (tmp_path / "검토.txt").write_text(f"견주기\t{seen}\n{found}", encoding="utf-8")
            return str(tmp_path / "검토.txt")

        def check(self, *because, review="없음"):
            """돌리고, 검토가 필요하면 견주기까지 본 답을 넘겨 다시 돌린다."""
            told, said = [x for b in because for x in ("--because", b)], ""
            if review is not None:
                shutil.rmtree(temp / "aoi-review", ignore_errors=True)
                ok, said = self.run()
                if "따로 검토 ......... ✗ 아직" not in said:
                    return ok, said
                told = ["--review", self.answer(review), *told]
            ok, more = self.run(*told)
            return ok, said + more

        def push(self):
            r = self.git("push", "origin", "HEAD:work", ok=False)
            return r.returncode == 0, r.stdout + r.stderr

    me = Repo()
    work.mkdir()
    subprocess.run(["git", "init", "-q", "--bare", str(tmp_path / "origin.git")], check=True)
    me.git("init", "-q", "-b", "main")
    me.git("config", "user.email", "t@example.com")
    me.git("config", "user.name", "t")
    me.git("remote", "add", "origin", str(tmp_path / "origin.git"))
    me.write({"aoi_verification/app/utils/updater.py": 'DEFAULT_BRANCH = "main"\n', "main.py": "열기\n", "README.md": "1\n",
              ".gitignore": "__pycache__/\n.pytest_cache/\n", "pytest.ini": "[pytest]\naddopts = -p no:cacheprovider\n",
              "scripts/internal/app_check.py": COMPARE, SCRIPT: (ROOT / SCRIPT).read_text(encoding="utf-8"),
              "dev/tests/test_app.py": 'from pathlib import Path\n\ndef test_app():\n    assert "bug" not in Path("main.py").read_text()\n',
              "dev/골든/띠.json": golden("띠로 보인다", "2026-10-28", "구별해줘")})
    me.commit()
    me.git("push", "-q", "origin", "main")
    _load(work / SCRIPT).install_hook()
    return me


def test_only_what_was_checked_goes_up(repo):
    repo.write({"main.py": "열기 닫기\n"})
    repo.commit()
    ok, said = repo.push()
    assert not ok and "점검한 적이 없습니다" in said and repo.git("ls-remote", "origin", "work").stdout == "", said
    ok, said = repo.check(review="확인\t단추 닫기가 새로 생김")
    assert not ok and "1. 검토에서 확인" in said and "1개(참고)" in said, said      # 확인한 흠에는 까닭이 있어야 한다
    ok, said = repo.push()
    assert not ok and "까닭을 적지 않은 확인한 흠이 1개" in said, said
    ok, said = repo.check("1=닫는 단추를 달라고 하심", review=None)
    assert ok and "견준 그대로" in said and "닫는 단추를 달라고 하심 — 확인한 것 1개" in said, said
    assert repo.push()[0]
    repo.write({"main.py": "열기 닫기 지우기\n"})                          # 점검한 뒤 더 고친 것
    repo.commit()
    assert not repo.push()[0]


def test_quick_tests_are_real_files():
    assert [n for n in CBM.QUICK if not (ROOT / f"dev/tests/test_{n}.py").exists()] == []


def test_a_lost_quick_test_stops_before_the_long_ones(repo, tmp_path):
    ran = tmp_path / "전체 시험이 돌았다"
    repo.write({"pytest.ini": "[pytest]\n", "dev/tests/test_layering.py": "def test_layers():\n    assert 0\n",
                "dev/tests/test_long.py": f"def test_long():\n    open({str(ran)!r}, 'w').close()\n"})
    ok, said = repo.run()
    assert not ok and "✗ 실패: dev/tests/test_layering.py::test_layers\n" in said and not ran.exists(), said
    repo.write({"dev/tests/test_layering.py": "def test_layers():\n    pass\n"})
    ok, said = repo.run()
    assert ok and ran.exists(), said


@pytest.mark.parametrize("always", [True, False])
def test_a_stuck_test_is_cut_named_and_counted(repo, tmp_path, always):
    """아무도 안 누르는 창을 기다리는 시험은 끊고 실패로 센다 — 나머지 시험은 끝까지 돌고, 다시 돌려도 멈추면 더 돌리지 않는다."""
    pytest.importorskip("PyQt6.QtWidgets")
    conftest = (ROOT / "dev/tests/conftest.py").read_text(encoding="utf-8")
    assert conftest.count("\nSTUCK_S = 300\n") == 1
    once, ran = tmp_path / "한 번 멈춤", tmp_path / "나머지"
    repo.write({"pytest.ini": "[pytest]\ntestpaths = dev/tests\nmarkers =\n    ui: Qt\n", "main.py": "열기 닫기\n",
                "dev/tests/conftest.py": conftest.replace("STUCK_S = 300", "STUCK_S = 3"), "dev/tests/test_window.py": f"""
from pathlib import Path

def test_window():
    from PyQt6.QtWidgets import QApplication, QDialog
    once = Path({str(once)!r})
    if {always} or not once.exists():
        once.touch()
        app = QApplication([])
        QDialog().exec()

def test_rest():
    Path({str(ran)!r}).touch()
"""})
    ok, said = repo.run()
    name = "dev/tests/test_window.py::test_window"
    assert not ok and f"멈춰서 끊은 시험(3초, 실패로 셈): {name}" in said and ran.exists(), said
    assert ("[1/4] 전체 시험 ......... ✗ 실패: " + name in said) is always, said
    assert (f"다시 돌려도 멈춥니다: {name}" in said) is always and ("더 돌립니다(2/" in said) is False, said
    if not always:
        assert f"다시 돌려서야 통과한 시험: {name}" in next(repo.temp.glob("aoi-review/*/견주기.txt")).read_text(encoding="utf-8")


def test_failed_test_stops_it(repo):
    repo.write({"main.py": "bug\n"})
    ok, said = repo.check()
    assert not ok and "✗ 실패" in said and "더 돌립니다" in said, said
    repo.commit()
    assert not repo.push()[0]


def test_checked_before_commit_is_the_same_as_after(repo):
    """커밋하기 전에 점검해도, 폴더 그대로 커밋하면 그 결과가 맞는다.  빼고 커밋하면 맞지 않는다."""
    repo.write({"README.md": "2\n", "새 글.txt": "1\n"})
    ok, said = repo.check()
    assert ok and "앱이 그대로라 건너뜀" in said, said
    repo.git("add", "README.md")
    repo.git("commit", "-qm", "x")
    assert not repo.push()[0]
    repo.commit()
    assert repo.push()[0]


def test_every_branch_in_one_push_is_checked(repo):
    for name in "ab":
        repo.git("checkout", "-qb", name, "main")
        repo.write({"README.md": name})
        repo.commit()
        if name == "a":
            assert repo.check()[0]
    assert repo.git("push", "origin", "a", ok=False).returncode == 0
    assert repo.git("push", "origin", "a", "b", ok=False).returncode


@pytest.mark.parametrize("bad", ["2=없는 번호", "1", "1="])
def test_because_must_name_a_real_change(repo, bad):
    repo.write({"main.py": "열기 닫기\n"})
    ok, said = repo.check(bad)
    assert not ok and "번호=까닭" in said, said


def test_old_commit_and_deleted_branch_are_let_through(repo):
    """이 점검을 모르던 때의 커밋에는 돌릴 것이 없다."""
    repo.git("checkout", "-q", "--orphan", "old")
    repo.git("rm", "-rq", "--cached", "dev", "scripts")
    repo.git("commit", "-qm", "old")
    repo.git("checkout", "-qf", "main")
    r = repo.git("push", "origin", "old:work", ok=False)
    assert r.returncode == 0, r.stdout + r.stderr
    r = repo.git("push", "origin", ":work", ok=False)
    assert r.returncode == 0, r.stderr


@pytest.mark.parametrize("tool", ["no_such_module", "broken_module"])
def test_a_check_that_cannot_run_is_not_a_pass(repo, tool):
    """깔려 있어도 불러올 수 없으면 앱 시험은 말없이 건너뛰어진다."""
    text = (repo.path / SCRIPT).read_text(encoding="utf-8")
    assert '"cv2"' in text
    repo.write({SCRIPT: text.replace('"cv2"', f'"{tool}"'), "scripts/internal/broken_module.py": 'raise ImportError("DLL load failed")\n'})
    ok, said = repo.check()
    assert not ok and tool in said and "통과" not in said, said


def test_changed_golden_is_written_out_for_the_reply(repo):
    old = {"답": "띠로 보인다", "말씀": ["2026-10-28", "구별해줘"]}
    repo.write({"dev/골든/띠.json": golden("띠가 보이지 않는다", "2026-12-22", "없애고 싶어", old),
                "dev/골든/새것.json": golden("왼쪽 끝", "2026-12-25", "왼쪽에 넣어줘")})
    ok, said = repo.check()
    assert ok, said
    for line in ("바뀐 골든 1개",
                 "- 맨 아래 띠: 띠로 보인다 (2026-10-28 “구별해줘”) → 띠가 보이지 않는다 (이번 “없애고 싶어”). 되돌리시려면 “되돌려”.",
                 "새로 적은 골든 1개", "- 맨 아래 띠: 왼쪽 끝 (2026-12-25 “왼쪽에 넣어줘”)"):
        assert line in said, said


def test_an_app_change_needs_a_separate_review(repo):
    """앱이 바뀌면 검토 답 없이는 통과하지 않고, 검토에서 확인한 흠은 까닭이 있어야 한다."""
    repo.write({"main.py": "열기\n닫기\n"})
    ok, said = repo.check(review=None)
    assert not ok and "따로 검토" in said and "지시.md" in said
    ok, said = repo.check(review="확인\t닫기를 두 번 누르면 멈춘다 (눌러 봄)\n의심\t느린 NAS\n")
    assert not ok and "1. 검토에서 확인" in said and "참고" in said
    ok, said = repo.check("1=알고 올린다고 하심", review=None)
    assert ok, said


def test_the_review_starts_while_the_apps_are_compared(repo):
    """부탁문은 견주기보다 먼저 나오고, 견주기 결과는 끝난 뒤에야 놓인다."""
    repo.write({"main.py": "열기\n닫기\n"})
    ok, said = repo.run()
    assert not ok and "견주는 중 ['diff.patch', '지시.md']" in said, said
    assert said.index("지금 시작합니다") < said.index("견주는 중") < said.index("--review"), said
    folder = next(repo.temp.glob("aoi-review/*"))
    assert "단추 닫기" in (folder / "견주기.txt").read_text(encoding="utf-8") and "닫기" in (folder / "diff.patch").read_text(encoding="utf-8")


def test_a_review_that_did_not_see_the_comparison_is_not_enough(repo):
    repo.write({"main.py": "열기\n닫기\n"})
    repo.run()
    for seen in ("못 봄", "abc123", ""):
        ok, said = repo.run("--review", repo.answer("확인\t두 번 누르면 멈춘다\n", seen))
        assert not ok and "견주기 결과를 보지 않은 답입니다" in said and "먼저 확인한 흠: 두 번 누르면 멈춘다" in said, said
    repo.commit()
    ok, said = repo.push()
    assert not ok and "견주기 결과를 아직 보지 않았습니다" in said, said
    ok, said = repo.run("--review", repo.answer("없음"))          # 먼저 확인한 흠이 나중 답에서 말없이 빠져도 남는다
    assert not ok and "1. 검토에서 확인: 두 번 누르면 멈춘다" in said, said
    ok, said = repo.run("--because", "1=알고 올린다고 하심")
    assert ok and repo.push()[0], said


def test_a_broken_off_check_goes_on_from_there(repo, tmp_path):
    """견주다 끊기면 시험은 다시 하지 않고 견주기부터 잇는다.  그 사이에 낸 검토 답은 남지만 그것만으로는 통과하지 않는다."""
    ran = tmp_path / "시험이 돈 횟수"
    repo.write({"main.py": "열기\n닫기\n", "dev/tests/test_count.py":
                f"def test_count():\n    with open({str(ran)!r}, 'a') as f:\n        f.write('.')\n"})
    (repo.temp / "끊김").touch()
    assert "견주는 중" in repo.run()[1]
    ok, said = repo.run("--review", repo.answer("의심\t느린 NAS\n", "못 봄"))
    assert not ok and "도는 중이면" in said and "견주는 중" not in said, said      # 견주기를 하나 더 띄우지 않는다
    repo.commit()
    ok, said = repo.push()
    assert not ok and "앱 견주기가 끝나지 않았습니다" in said, said
    (repo.temp / "끊김").unlink()
    ok, said = repo.run()
    assert not ok and "통과한 그대로" in said and "견주는 중" in said and ran.read_text() == ".", said
    ok, said = repo.run("--review", repo.answer("없음"))
    assert ok and repo.push()[0], said


def test_a_review_of_what_was_fixed_since_is_not_taken(repo):
    repo.write({"main.py": "열기\n닫기\n"})
    repo.run()
    old = repo.answer("없음")
    repo.write({"main.py": "열기\n닫기\n지우기\n"})
    ok, said = repo.run("--review", old)
    assert not ok and "아직 점검하지 않았습니다" in said, said


@pytest.mark.parametrize("bad", ["", "괜찮음", "확인\t"])
def test_a_review_answer_must_have_its_shape(repo, bad):
    repo.write({"main.py": "열기\n닫기\n"})
    ok, said = repo.check(review=bad)
    assert not ok and "--review" in said


def test_hook_leaves_other_hooks_and_old_branches_alone(repo):
    hook = repo.path / ".git/hooks/pre-push"
    hook.write_text("#!/bin/sh\necho mine\n")
    _load(repo.path / SCRIPT).install_hook()
    assert hook.read_text() == "#!/bin/sh\necho mine\n"
    hook.unlink()
    _load(repo.path / SCRIPT).install_hook()
    assert "check_before_merge" in hook.read_text(encoding="utf-8")
    repo.write({SCRIPT: "raise SystemExit(2)\n", "main.py": "bug\n"})          # 이 점검을 모르던 때의 파일로 돌아간 브랜치
    repo.commit()
    ok, said = repo.push()
    assert ok and "점검하지 않고" in said, said


def test_running_tests_installs_the_hook(repo):
    (repo.path / ".git/hooks/pre-push").unlink()
    shutil.copy(ROOT / "dev/tests/conftest.py", repo.path / "dev/tests/conftest.py")
    subprocess.run([sys.executable, "-m", "pytest", "-q", "dev/tests/test_app.py"], cwd=repo.path, check=True, capture_output=True)
    assert "check_before_merge" in (repo.path / ".git/hooks/pre-push").read_text(encoding="utf-8")


@pytest.mark.parametrize("losses, passes", [(3, True), (4, True), (5, False)])
def test_a_test_that_loses_on_a_busy_machine_does_not_stop_it(repo, tmp_path, losses, passes):
    """멀쩡해도 가끔 지는 시험은 다시 돌려 한 번이라도 통과하면 막지 않는다 — 대신 검토에게 그 이름을 넘긴다."""
    count = tmp_path / "돈 횟수"
    repo.write({"pytest.ini": "[pytest]\n", "main.py": "열기 닫기\n", "dev/tests/test_busy.py":
                "from pathlib import Path\n\ndef test_busy():\n"
                f"    f = Path({str(count)!r})\n    n = int(f.read_text()) if f.exists() else 0\n"
                f"    f.write_text(str(n + 1))\n    assert n >= {losses}\n"})
    ok, said = repo.check(review=None)
    assert count.read_text() == str(min(losses + 1, 5)), said
    assert ("[1/4] 전체 시험 ......... 통과" in said) is passes, said
    if passes:
        note = next(repo.temp.glob("aoi-review/*/견주기.txt")).read_text(encoding="utf-8")
        assert "다시 돌려서야 통과한 시험: dev/tests/test_busy.py::test_busy" in note, note
