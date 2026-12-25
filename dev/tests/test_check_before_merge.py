"""올리기 전 검사 — 순수 판단은 그대로, push 자리에 거는 것은 임시 저장소에서 진짜 ``git push`` 로 본다."""
from __future__ import annotations

import importlib.util
import json
import shutil
import subprocess
import sys
import types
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


# ── git push 자리 ──────────────────────────────────────────────────
def golden(answer: str, day: str, said: str, *before) -> str:
    return json.dumps({"지키는 것": "맨 아래 띠", "답": answer, "말씀": [day, said], "지난 답": list(before)}, ensure_ascii=False)


@pytest.fixture
def repo(tmp_path, monkeypatch):
    """작은 저장소 + 올릴 곳.  앱은 파일 하나이고, 앱 점검은 그 안에 'bug' 가, 골든은 'wrong' 이 있으면 걸린다."""
    for k in ("GIT_DIR", "GIT_INDEX_FILE", "GIT_WORK_TREE", "GIT_PREFIX"):
        monkeypatch.delenv(k, raising=False)
    work = tmp_path / "work"

    class Repo:
        path = work

        def git(self, *args, ok=True):
            r = subprocess.run(["git", *args], cwd=work, capture_output=True, text=True, encoding="utf-8")
            assert not ok or r.returncode == 0, r.stderr
            return r

        def write(self, files: dict):
            for name, text in files.items():
                f = work / name
                f.parent.mkdir(parents=True, exist_ok=True)
                f.write_text(text, encoding="utf-8")
            self.git("add", "-A")
            self.git("commit", "-qm", "x")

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
    for name in ("check_before_merge.py", "app_check.py"):
        (work / "scripts/internal").mkdir(parents=True, exist_ok=True)
        shutil.copy(ROOT / "scripts" / "internal" / name, work / "scripts" / "internal")
    bug, wrong = (f'from pathlib import Path\n\ndef test_app():\n    assert "{word}" not in Path("main.py").read_text()\n'
                  for word in ("bug", "wrong"))
    me.write({"aoi_verification/app/utils/updater.py": 'DEFAULT_BRANCH = "main"\n', "main.py": "1\n", "README.md": "1\n",
              "aoi_verification/app/coords.py": "1\n" * 20,
              ".gitignore": "__pycache__/\n.pytest_cache/\n", "dev/tests/test_app_check.py": bug, "dev/tests/test_golden.py": wrong,
              "dev/골든/띠.json": golden("띠로 보인다", "2026-10-28", "구별해줘"), "dev/화면목록.tsv": "단추\t매칭\t모든 화면\n"})
    me.git("push", "-q", "origin", "main")
    return me


@pytest.mark.parametrize("mistake", ["bug", "wrong"])
def test_push_is_refused_until_the_app_passes(repo, mistake):
    _load(repo.path / SCRIPT).install_hook()
    repo.write({"main.py": mistake + "\n"})
    ok, said = repo.push()
    assert not ok and "올리지 않았습니다" in said
    assert repo.git("ls-remote", "origin", "work").stdout == ""
    repo.write({"main.py": "2\n"})
    ok, said = repo.push()
    assert ok, said


def test_push_checks_the_commit_not_the_folder(repo):
    """작업 폴더에는 아직 커밋하지 않은 일이 섞여 있다 — 올라가는 것은 커밋이다."""
    _load(repo.path / SCRIPT).install_hook()
    repo.write({"main.py": "bug\n"})
    (repo.path / "main.py").write_text("폴더에서만 고침\n", encoding="utf-8")
    assert not repo.push()[0]
    repo.write({"main.py": "2\n"})
    (repo.path / "main.py").write_text("bug\n")
    ok, said = repo.push()
    assert ok, said


def test_every_branch_in_one_push_is_checked(repo):
    _load(repo.path / SCRIPT).install_hook()
    for name, text in {"a": "2\n", "b": "bug\n", "c": "3\n"}.items():
        repo.git("checkout", "-qb", name, "main")
        repo.write({"main.py": text})
    assert repo.git("push", "origin", "a", "b", "c", ok=False).returncode


@pytest.mark.parametrize("change", ["옮김", "aoi_verification/app/안내.txt", "requirements.txt", "runtime/ir/a.xml",
                                    "dev/골든/읽어주세요.md", "dev/화면목록.tsv", "scripts/internal/app_check.py"])
def test_app_or_answer_change_is_noticed_whatever_the_file_name(repo, change):
    _load(repo.path / SCRIPT).install_hook()
    if change == "옮김":                                                # 앱에서 빠져나간 파일도 앱이 바뀐 것이다
        repo.git("mv", "aoi_verification/app/coords.py", "docs.py")
        repo.write({})
    else:
        old = repo.path / change
        repo.write({change: (old.read_text(encoding="utf-8") if old.exists() else "") + "# 1\n"})
    ok, said = repo.push()
    assert ok and "건너뜀" not in said, said


def test_removed_check_is_not_an_old_commit(repo):
    _load(repo.path / SCRIPT).install_hook()
    repo.git("rm", "-q", "dev/tests/test_golden.py")
    repo.write({"main.py": "wrong\n"})
    ok, said = repo.push()
    assert not ok and "test_golden.py" in said, said


def test_old_commit_and_deleted_branch_are_let_through(repo):
    """이 점검을 모르던 때의 커밋에는 돌릴 것이 없다."""
    _load(repo.path / SCRIPT).install_hook()
    repo.git("checkout", "-q", "--orphan", "old")
    repo.git("rm", "-rq", "--cached", "dev", "scripts")
    repo.git("commit", "-qm", "old")
    repo.git("checkout", "-qf", "main")
    r = repo.git("push", "origin", "old:work", ok=False)
    assert r.returncode == 0 and "앱 점검이 없던 때" in r.stdout, r.stdout + r.stderr
    r = repo.git("push", "origin", ":work", ok=False)
    assert r.returncode == 0, r.stderr


@pytest.mark.parametrize("tool", ["no_such_module", "broken_module"])
def test_push_is_refused_when_the_check_cannot_run(repo, tool):
    """못 돌린 점검은 통과가 아니다 — 깔려 있어도 불러올 수 없으면 앱 시험은 말없이 건너뛰어진다."""
    text = (repo.path / SCRIPT).read_text(encoding="utf-8")
    assert '"cv2"' in text
    _load(repo.path / SCRIPT).install_hook()
    repo.write({SCRIPT: text.replace('"cv2"', f'"{tool}"'), "main.py": "2\n",
                "scripts/internal/broken_module.py": 'raise ImportError("DLL load failed")\n'})
    ok, said = repo.push()
    assert not ok and tool in said and "통과" not in said, said
    hook = repo.path / ".git/hooks/pre-push"
    hook.write_text(hook.read_text(encoding="utf-8").replace(sys.executable, "/no/such/python"), encoding="utf-8")
    ok, said = repo.push()
    assert not ok and "/no/such/python" in said, said


def test_python_that_cannot_run_the_app_does_not_take_over_the_hook(repo):
    good = _load(repo.path / SCRIPT)
    good.install_hook()
    hook = repo.path / ".git/hooks/pre-push"
    first = hook.read_text(encoding="utf-8")
    good.TOOLS, good.sys = ("no_such_module",), types.SimpleNamespace(executable="/other/python")
    good.install_hook()
    assert hook.read_text(encoding="utf-8") == first


def test_push_without_app_change_does_not_start_the_app(repo):
    _load(repo.path / SCRIPT).install_hook()
    repo.write({"README.md": "2\n", "dev/tests/test_x.py": "1\n"})
    ok, said = repo.push()
    assert ok and "건너뜀" in said and "실행" not in said, said


def test_changed_golden_and_screens_are_written_out_for_the_reply(repo):
    _load(repo.path / SCRIPT).install_hook()
    old = {"답": "띠로 보인다", "말씀": ["2026-10-28", "구별해줘"]}
    repo.write({"dev/골든/띠.json": golden("띠가 보이지 않는다", "2026-12-22", "없애고 싶어", old),
                "dev/골든/새것.json": golden("왼쪽 끝", "2026-12-25", "왼쪽에 넣어줘"),
                "dev/화면목록.tsv": "단추\t매칭\t모든 화면\n단추\t도움말\t매칭\n"})
    ok, said = repo.push()
    assert ok, said
    for line in ("바뀐 골든 1개",
                 "- 맨 아래 띠: 띠로 보인다 (2026-10-28 “구별해줘”) → 띠가 보이지 않는다 (이번 “없애고 싶어”). 되돌리시려면 “되돌려”.",
                 "새로 적은 골든 1개", "- 맨 아래 띠: 왼쪽 끝 (2026-12-25 “왼쪽에 넣어줘”)",
                 "달라진 화면 1줄", "- 새로 생김: 단추 ‘도움말’ (매칭)"):
        assert line in said, said


def test_hook_leaves_other_hooks_and_old_branches_alone(repo):
    hook = repo.path / ".git/hooks/pre-push"
    hook.write_text("#!/bin/sh\necho mine\n")
    _load(repo.path / SCRIPT).install_hook()
    assert hook.read_text() == "#!/bin/sh\necho mine\n"
    hook.unlink()
    _load(repo.path / SCRIPT).install_hook()
    assert "check_before_merge" in hook.read_text(encoding="utf-8")
    (repo.path / SCRIPT).write_text("raise SystemExit(2)\n")          # 이 검사를 모르던 때의 파일로 돌아간 브랜치
    repo.write({"main.py": "bug\n"})
    ok, said = repo.push()
    assert ok and "점검하지 않고" in said, said


def test_running_tests_installs_the_hook(repo):
    shutil.copy(ROOT / "dev/tests/conftest.py", repo.path / "dev/tests/conftest.py")
    subprocess.run([sys.executable, "-m", "pytest", "-q", "dev/tests/test_golden.py"], cwd=repo.path, check=True, capture_output=True)
    assert "check_before_merge" in (repo.path / ".git/hooks/pre-push").read_text(encoding="utf-8")
