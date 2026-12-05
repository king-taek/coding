"""git 작업 폴더의 업데이트 확인·받기 — 임시 저장소로."""
from __future__ import annotations

import subprocess

import pytest

from aoi_verification.app.utils import updater


def _g(cwd, *args):
    subprocess.run(["git", "-c", "user.email=t@t", "-c", "user.name=t", *args],
                   cwd=cwd, check=True, capture_output=True)


@pytest.fixture
def repos(tmp_path, monkeypatch):
    _g(tmp_path, "init", "-q", "--bare", "o.git")
    _g(tmp_path, "clone", "-q", "o.git", "a")
    _g(tmp_path / "a", "commit", "-q", "--allow-empty", "-m", "1")
    _g(tmp_path / "a", "push", "-q", "origin", "HEAD")
    _g(tmp_path, "clone", "-q", "o.git", "b")
    monkeypatch.setattr(updater, "_app_root", lambda: tmp_path / "b")
    return tmp_path / "a", tmp_path / "b"


def _publish(a, name="x.txt"):
    (a / name).write_text("1", encoding="utf-8")
    _g(a, "add", name)
    _g(a, "commit", "-q", "-m", name)
    _g(a, "push", "-q", "origin", "HEAD")


def test_check_and_pull(repos):
    a, b = repos
    assert updater.manual_check() == ("latest", {})
    _publish(a)
    assert updater.manual_check()[0] == "update"
    assert updater.git_pull() and (b / "x.txt").exists() and not updater.deps_changed()
    _publish(a, "requirements.txt")
    assert updater.git_pull() and updater.deps_changed()


def test_unpushed_commit_is_not_an_update(repos):
    _a, b = repos
    _g(b, "commit", "-q", "--allow-empty", "-m", "local")
    assert updater.manual_check() == ("latest", {})   # 받을 것이 없으면 '업데이트 있음' 이 아니다


def test_diverged_pull_changes_nothing(repos):
    a, b = repos
    _g(b, "commit", "-q", "--allow-empty", "-m", "local")
    _publish(a)
    assert not updater.git_pull() and updater.last_error()
    assert not (b / "x.txt").exists()
