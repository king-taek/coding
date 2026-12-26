"""켤 때 새 버전을 받고 스스로 다시 켜기 — 로딩창 단계(`main.py`) 계약.

묻지 않고 받는 경로는 ``updater.auto_restart_ok`` 가 참일 때만 열린다.  여기서 고정하는 것:

- 자동 경로를 탔으면 ``checks.auto_handled`` 가 **끝났다는 신호(done)보다 먼저** 정해진다
  (메인 창이 그 값을 보고 업데이트 팝업을 건너뛰므로).
- 로딩바는 0 에서 멈추지 않는다(총량을 모르면 busy).
- 받기 성공 → 런처로 재시작 / 건너뛰기·실패·재시작 못 함 → 창을 연다.
- 어느 경우든 메인 창의 나머지 시작 팝업(whats_new → 이어하기 → OpenVINO)은 한 번 나간다.

진짜 네트워크·pip·Popen 은 쓰지 않는다(전부 가짜).
"""

from __future__ import annotations

import importlib.util
import os
import threading
from pathlib import Path
from types import SimpleNamespace

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

_ROOT = Path(__file__).resolve().parents[2]


def _load_main():
    spec = importlib.util.spec_from_file_location("aoi_main_for_auto_update", _ROOT / "main.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


@pytest.fixture
def main_mod():
    return _load_main()


@pytest.fixture
def fake_env(monkeypatch):
    """pythonw 로 도는 척 + 부가 준비(bat 교체·바로가기)는 건드리지 않는다."""
    import sys

    from aoi_verification.app.utils import shortcut, updater

    monkeypatch.setattr(sys, "executable", "C:/AOI/python/pythonw.exe")
    monkeypatch.setattr(shortcut, "refresh_bats", lambda *a, **k: [])
    monkeypatch.setattr(shortcut, "ensure_shortcut", lambda *a, **k: None)
    info = {"repo": "o/r", "branch": "b", "sha": "a" * 40}
    monkeypatch.setattr(updater, "check_for_update", lambda: info)
    return updater, info


class _Splash:
    def __init__(self):
        self.calls = []
        self.skip_shown = False
        self.skip_hidden = False
        self.on_skip = None

    def set_progress(self, done, total, msg):
        self.calls.append((done, total, msg))

    def show_skip(self, on_skip=None):
        self.skip_shown = True
        self.on_skip = on_skip

    def hide_skip(self):
        self.skip_hidden = True


class _App:
    def processEvents(self):
        pass


def _checks(**kw):
    c = SimpleNamespace(auto_handled=True, progress=(0, 0, ""), staged=False,
                        skipped=False, download_done=threading.Event())
    c.skip = lambda: setattr(c, "skipped", True)
    for k, v in kw.items():
        setattr(c, k, v)
    return c


# ── _StartupChecks ─────────────────────────────────────────────────────────────
def test_auto_path_downloads_in_the_checks_thread_and_reports_progress(main_mod, fake_env, monkeypatch):
    updater, info = fake_env
    monkeypatch.setattr(updater, "auto_restart_ok", lambda i: (True, ""))
    seen = {}

    def _download(repo, branch, sha, progress=None, **kw):
        seen["args"] = (repo, branch, sha)
        progress(5, 10, "phase")
        return True

    monkeypatch.setattr(updater, "download_and_apply", _download)
    monkeypatch.setattr(updater, "update_pending", lambda: True)
    checks = main_mod._StartupChecks(started=0.0)
    assert checks.download_done.wait(5)
    assert checks.done.is_set() and checks.info == info
    assert checks.auto_handled is True
    assert checks.staged is True
    assert seen["args"] == ("o/r", "b", "a" * 40)
    assert checks.progress == (5, 10, "phase")


def test_auto_handled_is_decided_before_done_is_announced(main_mod, fake_env, monkeypatch):
    """메인 창이 done 을 보고 곧바로 auto_handled 를 읽는다 — 그 사이에 비어 있으면 팝업이 뜬다."""
    updater, _info = fake_env
    monkeypatch.setattr(updater, "auto_restart_ok", lambda i: (True, ""))
    gate = threading.Event()
    monkeypatch.setattr(updater, "download_and_apply",
                        lambda *a, **k: gate.wait(5) and False)
    checks = main_mod._StartupChecks(started=0.0)
    try:
        assert checks.done.wait(5)
        assert checks.auto_handled is True
        assert not checks.download_done.is_set(), "받는 동안에도 done 은 나가 있어야 한다"
    finally:
        gate.set()
        checks.download_done.wait(5)


def test_not_auto_keeps_todays_flow(main_mod, fake_env, monkeypatch):
    updater, info = fake_env
    monkeypatch.setattr(updater, "auto_restart_ok", lambda i: (False, "옛 bat"))
    monkeypatch.setattr(updater, "download_and_apply",
                        lambda *a, **k: (_ for _ in ()).throw(AssertionError("묻기 전에 받으면 안 된다")))
    checks = main_mod._StartupChecks(started=0.0)
    assert checks.done.wait(5)
    assert checks.auto_handled is False and checks.info == info
    assert not checks.download_done.is_set()


def test_failed_download_marks_done_but_not_staged(main_mod, fake_env, monkeypatch):
    updater, _info = fake_env
    monkeypatch.setattr(updater, "auto_restart_ok", lambda i: (True, ""))
    monkeypatch.setattr(updater, "download_and_apply", lambda *a, **k: False)
    checks = main_mod._StartupChecks(started=0.0)
    assert checks.download_done.wait(5)
    assert checks.staged is False


def test_exception_in_download_never_hangs_the_splash(main_mod, fake_env, monkeypatch):
    updater, _info = fake_env
    monkeypatch.setattr(updater, "auto_restart_ok", lambda i: (True, ""))

    def _boom(*a, **k):
        raise RuntimeError("x")

    monkeypatch.setattr(updater, "download_and_apply", _boom)
    checks = main_mod._StartupChecks(started=0.0)
    assert checks.download_done.wait(5) and checks.staged is False


def test_skip_is_a_plain_bound_method(main_mod):
    checks = main_mod._StartupChecks.__new__(main_mod._StartupChecks)
    checks.skipped = False
    checks.skip()
    assert checks.skipped is True


# ── _wait_update_download ──────────────────────────────────────────────────────
def _patch_restart(monkeypatch, result, calls):
    from aoi_verification.app.utils import paths, updater

    monkeypatch.setattr(paths, "install_root", lambda: Path("/x/AOI_Verify"))
    monkeypatch.setattr(updater, "restart_via_launcher",
                        lambda root: calls.append(root) or result)


def test_wait_does_nothing_when_the_auto_path_was_not_taken(main_mod):
    splash = _Splash()
    assert main_mod._wait_update_download(_App(), splash, _checks(auto_handled=False)) is False
    assert splash.calls == [] and not splash.skip_shown


def test_wait_restarts_after_a_successful_download(main_mod, monkeypatch):
    calls = []
    _patch_restart(monkeypatch, True, calls)
    checks = _checks(staged=True)
    checks.download_done.set()
    splash = _Splash()
    assert main_mod._wait_update_download(_App(), splash, checks) is True
    assert calls == [Path("/x/AOI_Verify")]
    from aoi_verification.app import i18n
    assert splash.calls[-1] == (0, 0, i18n.KO.SPLASH_UPDATE_RESTARTING)   # busy — 0 에 멈추지 않는다


def test_wait_clears_boot_pending_only_when_the_launcher_restarts(main_mod, monkeypatch, tmp_path):
    """방금 교체된 버전이 창 전에 새 버전을 받아 재시작하면 ``.boot_pending`` 을 지운다 — 두면 bat 이 이 멀쩡한
    버전을 되돌리고 받은 새 버전까지 지운다.  재시작을 못 하면 표식은 그대로(창이 뜬 뒤 `confirm_boot` 가 지운다)."""
    fake_main = tmp_path / "main.py"
    fake_main.write_text("", encoding="utf-8")
    monkeypatch.setattr(main_mod, "__file__", str(fake_main))
    marker = tmp_path / ".boot_pending"
    for restarted in (False, True):
        marker.write_text("123", encoding="ascii")
        _patch_restart(monkeypatch, restarted, [])
        checks = _checks(staged=True)
        checks.download_done.set()
        assert main_mod._wait_update_download(_App(), _Splash(), checks) is restarted
        assert marker.exists() is (not restarted)


def test_wait_opens_the_window_when_the_launcher_cannot_start(main_mod, monkeypatch):
    calls = []
    _patch_restart(monkeypatch, False, calls)
    checks = _checks(staged=True)
    checks.download_done.set()
    assert main_mod._wait_update_download(_App(), _Splash(), checks) is False
    assert calls, "재시작을 시도하지 않았다"


def test_wait_opens_the_window_quietly_when_the_download_failed(main_mod, monkeypatch):
    calls = []
    _patch_restart(monkeypatch, True, calls)
    checks = _checks(staged=False)
    checks.download_done.set()
    assert main_mod._wait_update_download(_App(), _Splash(), checks) is False
    assert calls == [], "받지 못했는데 재시작하면 안 된다"


def test_wait_shows_skip_and_busy_progress_until_the_download_ends(main_mod, monkeypatch):
    calls = []
    _patch_restart(monkeypatch, True, calls)
    from aoi_verification.app import i18n
    checks = _checks()
    splash = _Splash()

    class _Ticking(_App):
        n = 0

        def processEvents(self):
            _Ticking.n += 1
            if _Ticking.n == 3:
                checks.progress = (30, 100, "p")
            if _Ticking.n == 6:
                checks.staged = True
                checks.download_done.set()

    assert main_mod._wait_update_download(_Ticking(), splash, checks) is True
    assert splash.skip_shown and splash.skip_hidden
    assert splash.on_skip == checks.skip
    assert splash.calls[0] == (0, 0, i18n.KO.SPLASH_UPDATE_DOWNLOADING), "처음엔 busy"
    assert (30, 100, "p") in splash.calls, "단계 이름을 그대로 보여 준다(L5)"


def test_skip_opens_the_window_and_leaves_the_download_running(main_mod, monkeypatch):
    calls = []
    _patch_restart(monkeypatch, True, calls)
    checks = _checks()

    class _Clicking(_App):
        def processEvents(self):
            checks.skip()

    assert main_mod._wait_update_download(_Clicking(), _Splash(), checks) is False
    assert not checks.download_done.is_set(), "건너뛰어도 받기는 계속 돈다(다음 실행 때 적용)"
    assert calls == []


def test_open_main_window_order_wait_then_exit_then_show_then_confirm():
    src = (_ROOT / "main.py").read_text(encoding="utf-8")
    body = src[src.index("def _open_main_window"):src.index("def _confirm_boot_async")]
    order = [body.index(k) for k in ("_wait_startup_checks(", "_wait_update_download(",
                                     "_exit_for_restart()", "window.show()",
                                     "_confirm_boot_async()")]
    assert order == sorted(order), "재시작은 창이 뜨기 전에만, 부팅 확인은 창이 뜬 뒤에"


def test_exit_for_restart_flushes_logs_then_exits_hard(main_mod, monkeypatch):
    exits = []
    monkeypatch.setattr(os, "_exit", lambda code: exits.append(code))
    main_mod._exit_for_restart()
    assert exits == [0]


def test_confirm_boot_runs_off_the_main_thread(main_mod, monkeypatch):
    from aoi_verification.app.utils import updater

    seen = {}
    done = threading.Event()

    def _confirm():
        seen["thread"] = threading.current_thread()
        done.set()

    monkeypatch.setattr(updater, "confirm_boot", _confirm)
    main_mod._confirm_boot_async()
    assert done.wait(5)
    assert seen["thread"] is not threading.main_thread()


# ── MainWindow — 자동 경로면 팝업을 건너뛰되 시작 팝업은 한 번 ──────────────────────
@pytest.fixture
def window(monkeypatch, isolated_cache):
    pytest.importorskip("PyQt6.QtWidgets")
    from aoi_verification.app.ui import main_window as mw

    from PyQt6.QtWidgets import QApplication
    app = QApplication.instance() or QApplication([])
    popups = []
    monkeypatch.setattr(mw.MainWindow, "_check_for_update_async", lambda self: popups.append("async"))
    monkeypatch.setattr(mw.MainWindow, "_maybe_show_whats_new", lambda self: popups.append("whats_new"))
    monkeypatch.setattr(mw.MainWindow, "_maybe_resume", lambda self: popups.append("resume"))
    monkeypatch.setattr(mw.MainWindow, "_warmup_accel_async", lambda self: None)
    monkeypatch.setattr(mw.MainWindow, "_start_backend_import_async", lambda self: None)
    monkeypatch.setattr(mw.MainWindow, "_on_update_found",
                        lambda self, info: popups.append("update_found"))
    w = mw.MainWindow()
    w._popups = popups
    yield w
    w.close()
    w.deleteLater()
    app.processEvents()


@pytest.mark.parametrize("state", ["staged_no_restart", "skipped", "failed"])
def test_auto_path_skips_the_update_popup_but_runs_startup_popups_once(window, state):
    from PyQt6.QtWidgets import QApplication
    done = threading.Event()
    done.set()
    window._startup_checks = SimpleNamespace(
        done=done, info={"sha": "x"}, auto_handled=True,
        staged=state == "staged_no_restart", skipped=state == "skipped")
    window.show()
    window._begin_update_check()
    window._begin_update_check()                 # 두 번 불려도
    QApplication.processEvents()
    assert "update_found" not in window._popups and "async" not in window._popups
    assert window._popups.count("whats_new") == 1, "시작 팝업은 정확히 한 번"
    assert window._popups.count("resume") == 1


def test_git_pull_with_nothing_new_neither_warns_nor_quits(window, monkeypatch):
    """git 작업 폴더에 받을 커밋이 없었다(``git_same``) — '업데이트 실패' 도 '완료 후 종료' 도 아니고 시작 팝업을 잇는다."""
    from aoi_verification.app.ui import main_window as mw
    from PyQt6.QtWidgets import QApplication
    shown = []
    monkeypatch.setattr(mw.sheets, "warn", lambda *a, **k: shown.append("warn"))
    monkeypatch.setattr(mw.sheets, "info", lambda *a, **k: shown.append("info"))
    monkeypatch.setattr(QApplication, "quit", staticmethod(lambda: shown.append("quit")))
    window._on_update_applied(False, {"sha": "x", "git_same": True})
    assert shown == []
    assert window._popups.count("whats_new") == 1


def test_not_auto_still_asks_as_before(window):
    from PyQt6.QtWidgets import QApplication
    done = threading.Event()
    done.set()
    window._startup_checks = SimpleNamespace(done=done, info={"sha": "x"}, auto_handled=False)
    window.show()
    window._begin_update_check()
    QApplication.processEvents()
    assert window._popups == ["update_found"]


# ── StartupSplash — [건너뛰기] ──────────────────────────────────────────────────
def test_splash_skip_button_grows_downward_and_signals(isolated_cache):
    pytest.importorskip("PyQt6.QtWidgets")
    from PyQt6.QtGui import QPixmap
    from PyQt6.QtWidgets import QApplication
    from aoi_verification.app import i18n
    from aoi_verification.app.ui.widgets.startup_splash import StartupSplash

    app = QApplication.instance() or QApplication([])
    splash = StartupSplash(QPixmap(40, 20))
    try:
        splash.build_progress()
        h, logo_y, bar_y = splash.height(), splash._logo.y(), splash._bar_y
        hits = []

        class _Target:
            def skip(self):
                hits.append(1)

        target = _Target()
        splash.show_skip(target.skip)
        assert splash._skip_btn.text() == i18n.KO.SPLASH_UPDATE_SKIP
        assert splash.height() > h and splash._logo.y() == logo_y and splash._bar_y == bar_y
        splash._skip_btn.click()
        assert hits == [1]
        splash.hide_skip()
        assert splash._skip_btn.isHidden()
        splash.show_skip(target.skip)            # 두 번 불러도 시그널이 겹쳐 이어지지 않는다
        splash._skip_btn.click()
        assert hits == [1, 1]
    finally:
        splash.close()
        splash.deleteLater()
        app.processEvents()


def test_stamp_boot_pending_writes_the_pid_only_when_the_marker_exists(tmp_path, monkeypatch):
    main = _load_main()
    fake_main = tmp_path / "main.py"
    fake_main.write_text("", encoding="utf-8")
    monkeypatch.setattr(main, "__file__", str(fake_main))
    main._stamp_boot_pending()
    assert not (tmp_path / ".boot_pending").exists()      # 표식이 없으면 만들지 않는다
    (tmp_path / ".boot_pending").write_text("", encoding="ascii")
    main._stamp_boot_pending()
    assert (tmp_path / ".boot_pending").read_text(encoding="ascii") == str(os.getpid())


def test_update_check_overlaps_the_bat_settle_wait(main_mod, fake_env, monkeypatch):
    """A7 — 업데이트 확인은 bat 정리 대기(_BAT_SETTLE)를 기다리지 않고 함께 돈다.  자동 재시작
    판단은 설치 루트 bat 의 표시 줄을 보므로 bat 을 바꾼 **뒤에** 한다."""
    import time as _time

    from aoi_verification.app.utils import shortcut

    updater, info = fake_env
    order = []
    monkeypatch.setattr(main_mod._StartupChecks, "_BAT_SETTLE", 0.5)
    monkeypatch.setattr(updater, "check_for_update",
                        lambda: order.append(("check", _time.monotonic())) or info)
    monkeypatch.setattr(shortcut, "stale_bats", lambda *a, **k: [(b"", None)])     # 바꿀 bat 이 있다
    monkeypatch.setattr(shortcut, "refresh_bats",
                        lambda *a, **k: order.append(("bats", _time.monotonic())) or [])
    monkeypatch.setattr(updater, "auto_restart_ok",
                        lambda i: order.append(("decide", _time.monotonic())) or (False, "test"))
    started = _time.monotonic()
    checks = main_mod._StartupChecks(started=started)
    assert checks.done.wait(5)
    names = [n for n, _t in order]
    assert names == ["check", "bats", "decide"]
    assert order[0][1] - started < 0.4, "확인이 bat 대기를 기다렸다"
    assert checks.info == info


def test_nothing_waits_when_the_launcher_bats_are_already_current(main_mod, fake_env, monkeypatch):
    """바꿀 bat 이 없으면 bat 이 끝나길 기다리지 않는다 — 켤 때마다 최대 2초가 그냥 지나갔다."""
    import time as _time

    from aoi_verification.app.utils import shortcut

    updater, info = fake_env
    called = []
    monkeypatch.setattr(main_mod._StartupChecks, "_BAT_SETTLE", 30.0)
    monkeypatch.setattr(updater, "check_for_update", lambda: info)
    monkeypatch.setattr(updater, "auto_restart_ok", lambda i: (False, "test"))
    monkeypatch.setattr(shortcut, "stale_bats", lambda *a, **k: [])
    monkeypatch.setattr(shortcut, "refresh_bats", lambda *a, **k: called.append("bats"))
    monkeypatch.setattr(shortcut, "ensure_shortcut", lambda *a, **k: called.append("shortcut"))
    checks = main_mod._StartupChecks(started=_time.monotonic())
    assert checks.done.wait(5)
    assert called == ["shortcut"]
