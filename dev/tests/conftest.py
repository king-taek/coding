"""테스트 공통 설정.

- 캐시 디렉토리를 임시 폴더로 격리해서 실제 사용자 디렉토리를 더럽히지 않는다.
- 테스트는 PyQt6/torch/cv2 같은 무거운 의존성을 거의 쓰지 않도록 설계.
"""

import faulthandler
import gc
import os
import sys
import time
from pathlib import Path

# 패키지 import 가능하도록 저장소 루트를 path 에 추가.
# (tests 는 dev/tests/ 로 정리됨 → 루트는 parents[2])
sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

import pytest


# ── 멈춘 시험 끊기 ─────────────────────────────────────────────────────
# 아무도 안 누르는 창을 기다리며 시험이 영원히 멈춘 적이 있다(2026-12-30).  이만큼 지나면 멈춘 자리를 적고 그 일꾼을 끈다 —
# 나란히(-n) 돌리면 xdist 가 그 시험을 실패로 세고 새 일꾼으로 나머지를 잇는다(혼자 돌리면 거기서 끝난다).
# 300초인 까닭: 오래 걸릴 만한 파일 50개를 재니 가장 느린 정상 시험이 15초(앱 둘을 띄우는 test_two_real_apps), 그다음이 10초였다
# (2026-12-31, 안 붐빌 때) — 스무 배 느린 컴퓨터에서도 끊기지 않는다.
# 창(Qt)이나 잠금에 붙들려 파이썬이 한 줄도 못 도는 때에도 끊어야 해서 faulthandler 를 쓴다(신호나 파이썬 스레드로는 안 끊긴다).
STUCK_S = 300
_BEGAN: dict = {}                     # 시험 → 시작한 때(돌리는 쪽이 적는다)
_STUCK: list = []


def pytest_configure(config):
    global _TELL
    _TELL = os.dup(2)                 # 시험이 도는 동안 2번은 pytest 가 가져간다 — 끄기 직전의 말이 화면에 나오게


def _cut_if_stuck(item):
    faulthandler.dump_traceback_later(STUCK_S, exit=True, file=_TELL)
    try:
        return (yield)
    finally:
        faulthandler.cancel_dump_traceback_later()


pytest_runtest_setup = pytest_runtest_call = pytest_runtest_teardown = pytest.hookimpl(wrapper=True, tryfirst=True)(_cut_if_stuck)


def pytest_runtest_logstart(nodeid):
    _BEGAN[nodeid] = time.monotonic()


def pytest_runtest_logreport(report):
    if report.when == "???" and time.monotonic() - _BEGAN.get(report.nodeid, time.monotonic()) > STUCK_S * 0.9:      # "???" = 돌리던 일꾼이 꺼짐
        _STUCK.append(report.nodeid)


def set_home(monkeypatch, path) -> None:
    """``Path.home()`` 을 실제로 옮긴다 — **HOME 만으로는 Windows 에서 안 된다.**

    ★ `ntpath.expanduser` 는 `USERPROFILE` 을 먼저 보고 `HOME` 은 쳐다보지 않는다.
      그래서 이 파일이 맨 위에 적어 둔 '실제 사용자 디렉토리를 더럽히지 않는다' 는
      격리가 **Windows 에서만 조용히 뚫려 있었다**.  실측 증거: 테스트가 만든
      pytest 임시 경로가 개발자의 진짜
      `~/.aoi_verification_cache/ui_prefs.json` 안에 그대로 적혀 있었다.
    ★ 그 구멍의 대가는 두 가지였다 — (a) 테스트가 사용자의 실제 설정을 덮어썼고,
      (b) prefs 가 프로세스 밖에 남아 **테스트가 다음 실행을 오염**시켰다(실측:
      `test_setup_controls.py` 단독 3회 연속 실행에서 실패가 1 → 6 → 6 으로 늘었다).
      병렬 실행에서 실패 목록이 매번 달라지던 것도 같은 원인이다.
    """
    monkeypatch.setenv("HOME", str(path))
    monkeypatch.setenv("USERPROFILE", str(path))


@pytest.fixture(autouse=True)
def isolated_cache(monkeypatch, tmp_path):
    """모든 테스트가 임시 HOME 의 캐시 디렉토리를 쓰도록 강제."""
    set_home(monkeypatch, tmp_path)
    # exe launcher 가 설정하는 캐시 위치 override 가 테스트에 새지 않도록 제거.
    monkeypatch.delenv("AOI_DATA_HOME", raising=False)
    # 'exe + app 폴더' 설치 신호도 마찬가지 — 새면 updater 가 스테이징 모드로 빠지고
    # results_dir() 이 엉뚱한 곳을 가리킨다.
    monkeypatch.delenv("AOI_APP_HOME", raising=False)
    # paths.cache_root() 는 Path.home() 으로 시작하니, HOME 만 바꿔도 동작.
    # 세션 간 mtime 메모이즈가 새지 않도록 테스트마다 초기화(#5).
    try:
        from aoi_verification.app.utils import cache as _cache
        _cache.reset_mtime_cache()
    except Exception:
        pass
    yield tmp_path


@pytest.fixture(autouse=True)
def _no_startup_side_effects(monkeypatch):
    """`MainWindow` 의 **시작 부수효과**(네트워크·모달·GPU 컴파일)를 막는다.

    ★ 왜 필요한가 — 실제로 테스트가 **영구히 멈췄다.**  `MainWindow.__init__` 은 마지막에
    ``QTimer.singleShot(400, self._check_for_update_async)`` 를 건다.  이벤트 루프를
    400ms 넘게 돌리는 테스트에서 이 타이머가
    발화해 업데이트 서버로 나가고, 응답이 오면 ``sheets.ask`` 가 **중첩 이벤트 루프**를 열어
    아무도 닫지 않는다.  실측으로 375ms 지점에서 멈췄다.

    ★ 왜 개별 파일이 아니라 여기인가 — 파일마다 monkeypatch 하는 방식은 **이미 두 번
    실패했다.**  같은 네 줄이 네 곳에 복붙됐고(그중 한 곳은 넷 중 둘만 복사), 나중에 생긴
    파일 셋은 통째로 빠뜨렸다.  `isolated_cache`(HOME 격리)와
    `pytest_collection_modifyitems`(마커 부여)가 이미 '한 곳에서 막는다' 를 택한 것과 같은
    판단이다.  `test_updater.py` 의 `_no_real_subprocess` 도 같은 계열이다.

    ★ 조용히 지나가지 않는다 — 억제한 호출을 세어 두므로, '업데이트 흐름이 도는지' 를
    검증하려는 테스트는 ``window._suppressed_startup_calls`` 로 확인하거나 이 픽스처를
    자기 파일에서 덮어쓰면 된다.

    ★ `_start_backend_import_async` 는 **막지 않는다.**  그것은 부수효과가 아니라 여러
    테스트가 실제로 검증하는 경로다(`test_startup_gating` 은 백엔드를 손으로 굴린다).
    전역으로 막으면 그 테스트들이 조용히 다른 것을 검증하게 된다 — 파일별 monkeypatch 를
    그대로 둔다.
    """
    try:
        from aoi_verification.app.ui import main_window as mw
    except Exception:                       # PyQt6 없는 환경 — 막을 것도 없다.
        yield
        return

    def _record(name):
        def _blocked(self):
            calls = getattr(self, "_suppressed_startup_calls", None)
            if calls is None:
                calls = []
                self._suppressed_startup_calls = calls
            calls.append(name)
        return _blocked

    for name in ("_check_for_update_async", "_warmup_accel_async"):
        monkeypatch.setattr(mw.MainWindow, name, _record(name), raising=True)
    yield


# ---------------------------------------------------------------------------
# Qt — 테마 적용은 **세션당 1회**
# ---------------------------------------------------------------------------
# ★ `QApplication.setStyleSheet` 은 부를수록 비싸진다.  Qt 내부 스타일 캐시가 프로세스
#   수명 동안 누적돼, 같은 호출이 세션 초반 1.4초에서 후반 5.9초까지 늘어난다(실측).
#   살아있는 위젯 수와는 **무관**하다 — 위젯 0개에서도 5.9초가 나온다.
#   그래서 모듈마다 테마를 다시 적용하면 그 비용만 스위트 전체 시간의 절반을 먹는다
#   (실측: 21회 호출 = 82초 / 전체 181초).  테마가 필요한 모듈은 자기 픽스처를 만들지 말고
#   `styled_qapp` 을 받아 쓴다.
#
# QSS **문자열만** 검사하는 테스트는 이것조차 쓰지 마라 — `theme.render_qss` 로 렌더해
# 문자열을 직접 보면 setStyleSheet 이 아예 필요 없다(참조: test_sheet_size_and_edge).
@pytest.fixture(scope="session")
def _qt_app():
    """QApplication 싱글톤 — 프로세스당 하나.

    ★ 이름에 밑줄이 붙은 이유: 테스트 모듈들이 `qapp` 을 자기 스코프로 **재정의**한다.
    아래 두 픽스처가 `qapp` 에 의존하면 그 재정의를 집어 ScopeMismatch 가 난다
    (session 픽스처가 module 픽스처를 요구하는 꼴).  재정의되지 않는 이름을 따로 둔다.

    ★ **동봉 폰트를 여기서 등록한다** — 앱 시작 경로(`main.py`)와 같은 순서
    (QApplication 생성 → 폰트 등록 → `apply_to_app`)를 만든다.

    왜 `styled_qapp` 이 아니라 여기인가: 폰트는 **글자 폭**을 바꾸므로 테마를 적용하지
    않는 `qapp` 사용 테스트의 **치수 측정**에도 똑같이 영향을 준다.

    왜 중요한가: 이걸 안 하면 레이아웃 회귀 테스트가 **사용자 화면과 다른 서체로**
    측정한다.  실제로 그 탓에 가로 넘침을 놓쳤다 — 동봉 폰트(NanumSquare)가 폴백보다
    넓어 1024px Setup 화면이 6px 넘쳤는데, `test_setting_cards_layout.py` 를 단독
    실행하면 통과하고 폰트를 등록하는 다른 파일과 **같은 xdist 워커에 묶일 때만**
    실패했다(`-n auto` 는 파일 단위 분배 → 실행마다 갈린다).
    """
    pytest.importorskip("PyQt6.QtWidgets")
    from PyQt6.QtWidgets import QApplication
    # 앱 참조를 모듈에 남긴다 — 마지막 참조가 pytest 도중 풀리면 위젯이 살아 있는 채 Qt 가 지워져
    # 모든 테스트가 통과한 뒤 접근 위반으로 죽는다(test_defect_extract 에서 재현).
    global _APP
    app = _APP = QApplication.instance() or QApplication([])
    # 실패를 삼키는 함수라 폰트가 없는 환경에서도 안전하다(폴백 서체로 돌아간다).
    from aoi_verification.app.ui import theme
    theme.load_app_fonts()
    return app


@pytest.fixture(autouse=True)
def _flush_deferred_deletes():
    """테스트가 부른 ``deleteLater()`` 를 **그 테스트가 끝나는 자리에서** 실제로 처리한다.

    ★ 이벤트 루프 밖에서 부른 ``deleteLater()`` 는 ``processEvents()`` 로는 처리되지 않는다
      (실측: Qt 6.11 — ``sendPostedEvents(None, DeferredDelete)`` 를 불러야 지워진다).
      그래서 테스트 끝의 ``dlg.deleteLater()`` 는 그동안 **아무것도 지우지 않았고**, 창·
      타이머·애니메이션이 워커 수명 내내 쌓여 있다가, 뒤의 어떤 테스트가 중첩 이벤트 루프
      (``sheets.ask`` 등)를 여는 순간 **한꺼번에** 지워졌다.  그 시점이 xdist 분배에 따라
      실행마다 달라 엉뚱한 테스트에서 세그폴트·멈춤·'남은 모달이 입력을 막음' 으로 터졌다.
    ★ 여기서 지우면 호출 스택에 그 객체를 쓰는 코드가 없으므로 안전하다.  Qt 를 이미 쓰는
      프로세스에서만 돈다(순수 로직 테스트에 Qt import 를 끌어들이지 않는다).
    """
    yield
    if "PyQt6.QtCore" not in sys.modules:
        return
    from PyQt6.QtCore import QCoreApplication, QEvent
    app = QCoreApplication.instance()
    if app is not None:
        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete.value)
        # 앱(main.py)처럼 GC 는 화면 스레드에서만 — 일꾼이 앞 테스트의 창을 치우면 워커가 세그폴트로 죽었다.
        from aoi_verification.app.ui import teardown
        if gc.isenabled():
            teardown.collect_on_gui_thread(app)
        teardown.collect_if_due()


@pytest.fixture(autouse=True)
def _main_window_closes_quietly(monkeypatch):
    """테스트가 끝에서 ``MainWindow.close()`` 를 부를 때 F3 '닫을까요?' 시트가 뜨지 않게 한다.

    ★ 그 시트는 중첩 이벤트 루프라 아무도 누르지 않는 테스트에서 워커가 영원히 멈춘다.
      닫기 확인 자체를 시험하는 테스트는 인스턴스에 ``_close_without_asking = False`` 를 준다.
      main_window 를 이미 불러온 프로세스에서만 건다(순수 로직 테스트에 Qt 를 끌어들이지 않는다 —
      테스트 파일은 모듈 맨 위에서 불러오므로 수집 때 이미 올라와 있다)."""
    mod = sys.modules.get("aoi_verification.app.ui.main_window")
    if mod is not None:
        monkeypatch.setattr(mod.MainWindow, "_close_without_asking", True, raising=False)
    yield


@pytest.fixture(scope="session")
def qapp(_qt_app):
    """QApplication — 테마는 적용하지 않는다."""
    return _qt_app


@pytest.fixture(scope="session")
def styled_qapp(_qt_app):
    """테마가 적용된 QApplication — `setStyleSheet` 을 세션당 1회만 부른다."""
    from aoi_verification.app.ui import theme
    theme.apply_to_app(_qt_app)
    return _qt_app


# ---------------------------------------------------------------------------
# Qt 를 쓰는 테스트 가려내기 — 픽스처만 보면 Qt 모듈을 import 만 하는 테스트가 'not ui' 레인에 섞여
# PyQt6 없는 곳(클라우드)에서 수십 개가 ModuleNotFoundError 로 실패했다(개선점 K2, 2026-12-16).
# 그래서 앱 모듈의 '맨 위 import' 그래프로 Qt 에 닿는 모듈을 구하고, 테스트가 그 모듈을 부르면 ui 로 본다.
# ---------------------------------------------------------------------------
import ast as _ast
import functools as _functools
import warnings as _warnings

_REPO = Path(__file__).resolve().parents[2]


def _parse(path) -> "_ast.Module":
    """테스트 파일 안의 잘못된 이스케이프(SyntaxWarning)는 그 파일이 돌 때 보이므로 여기서는 숨긴다."""
    with _warnings.catch_warnings():
        _warnings.simplefilter("ignore", SyntaxWarning)
        return _ast.parse(Path(path).read_text(encoding="utf-8"))


def _resolve(module, level: int, here: str, is_pkg: bool) -> str:
    """``from <level 개 점><module> import`` 의 절대 이름.  ``here`` = 그 import 를 쓴 모듈 이름."""
    if not level:
        return module or ""
    parts = here.split(".")
    base = parts if is_pkg else parts[:-1]
    base = base[:len(base) - (level - 1)] if level > 1 else base
    return ".".join(base + ([module] if module else []))


def _imports_in(body, here: str = "", is_pkg: bool = False, *, deep: bool = False) -> set:
    """``body`` 가 import 하는 이름들(``from a import b`` → ``a`` 와 ``a.b``).

    ``deep`` 이 거짓이면 import 때 실행되는 곳만 본다(맨 위 · if · try · class 몸통 — 함수 안은 뺀다).
    ``if TYPE_CHECKING:`` 은 실행되지 않으니 뺀다."""
    out: set = set()
    stack = list(body)
    while stack:
        node = stack.pop()
        if isinstance(node, _ast.Import):
            out.update(a.name for a in node.names)
        elif isinstance(node, _ast.ImportFrom):
            base = _resolve(node.module, node.level, here, is_pkg)
            if base:
                out.add(base)
                out.update(f"{base}.{a.name}" for a in node.names)
        elif isinstance(node, _ast.Call) and getattr(node.func, "attr", "") == "importorskip":
            if node.args and isinstance(node.args[0], _ast.Constant) and isinstance(node.args[0].value, str):
                out.add(node.args[0].value)
        if isinstance(node, _ast.If) and "TYPE_CHECKING" in _ast.dump(node.test):
            stack.extend(node.orelse)
            continue
        if not deep and isinstance(node, (_ast.FunctionDef, _ast.AsyncFunctionDef, _ast.Lambda)):
            continue
        stack.extend(_ast.iter_child_nodes(node))
    return out


@_functools.lru_cache(maxsize=None)
def qt_dependent_modules() -> frozenset:
    """import 하는 순간 PyQt6 를 불러오는 ``aoi_verification`` 모듈 이름들(맨 위 import 를 따라간 것)."""
    graph: dict = {}
    for f in (_REPO / "aoi_verification").rglob("*.py"):
        rel = f.relative_to(_REPO).with_suffix("")
        is_pkg = rel.name == "__init__"
        name = ".".join(rel.parent.parts if is_pkg else rel.parts)
        graph[name] = _imports_in(_parse(f).body, name, is_pkg)
    qt = {m for m, deps in graph.items() if any(d.split(".")[0] == "PyQt6" for d in deps)}
    changed = True
    while changed:
        changed = False
        for m, deps in graph.items():
            if m not in qt and any(_touches(d, qt) for d in deps):
                qt.add(m)
                changed = True
    return frozenset(qt)


def _touches(name: str, qt) -> bool:
    """``name`` 을 import 하면 Qt 가 따라오는가 — 이름 자체와 그 위 패키지(``__init__``)를 다 본다."""
    if name.split(".")[0] == "PyQt6":
        return True
    parts = name.split(".")
    return any(".".join(parts[:i]) in qt for i in range(1, len(parts) + 1))


@_functools.lru_cache(maxsize=None)
def _test_file_info(path: str):
    """→ (파일 맨 위가 Qt 에 닿는가, 함수 이름 → 그 함수가 Qt 에 닿는가)."""
    tree = _parse(path)
    qt = qt_dependent_modules()
    top = any(_touches(n, qt) for n in _imports_in(tree.body))
    funcs = {}
    for node in _ast.walk(tree):
        if isinstance(node, (_ast.FunctionDef, _ast.AsyncFunctionDef)):
            hit = any(_touches(n, qt) for n in _imports_in(node.body, deep=True))
            funcs[node.name] = funcs.get(node.name, False) or hit
    return top, funcs


def uses_qt(path: str, func_name: str, fixturenames=()) -> bool:
    """이 테스트(그리고 같은 파일에 정의된, 그 테스트가 쓰는 픽스처)가 Qt 모듈을 부르는가."""
    top, funcs = _test_file_info(path)
    return top or funcs.get(func_name, False) or any(funcs.get(f, False) for f in fixturenames)


def _qt_missing() -> bool:
    import importlib.util
    return importlib.util.find_spec("PyQt6") is None


_SKIPPED_FILES: set = set()   # 모으지 않은 파일(요약 줄에 수만 적는다 — 같은 파일이 여러 번 물어 와도 한 번)


def pytest_ignore_collect(collection_path, config):
    """PyQt6 가 없으면 맨 위에서 Qt 모듈을 부르는 테스트 파일은 모으지 않는다(수집 오류 대신 건너뜀).

    PyQt6 가 있으면 아무것도 빼지 않는다 — 그때는 아래 ui 마커가 레인을 가른다."""
    p = Path(str(collection_path))
    if p.suffix != ".py" or not p.name.startswith("test_") or not _qt_missing():
        return None
    if _test_file_info(str(p))[0]:
        _SKIPPED_FILES.add(str(p))
        return True
    return None



def pytest_sessionstart(session):
    """테스트를 돌리면 git push 자리에 앱 점검을 건다 — 새로 받은 저장소에는 훅이 따라오지 않는다."""
    if hasattr(session.config, "workerinput"):        # 병렬 일꾼은 건너뛴다
        return
    import contextlib
    import importlib.util
    spec = importlib.util.spec_from_file_location("check_before_merge", _REPO / "scripts/internal/check_before_merge.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    with contextlib.suppress(OSError):                # git 이 없거나 못 쓰는 폴더면 걸지 않는다(테스트는 돈다)
        module.install_hook()


def pytest_report_header(config):
    if _qt_missing():
        return "PyQt6 없음 — Qt 를 쓰는 테스트 파일은 모으지 않고, Qt 를 부르는 테스트는 ui 로 가른다"
    return None


def pytest_terminal_summary(terminalreporter, config):
    for name in _STUCK:
        terminalreporter.write_line(f"멈춰서 끊은 시험({STUCK_S}초, 실패로 셈): {name}")
    if getattr(config, "cache", None):
        config.cache.set("aoi/stuck", _STUCK)                    # check_before_merge 가 읽는다 — 다시 돌려도 멈추면 더 돌리지 않는다
    if _SKIPPED_FILES:
        terminalreporter.write_line(
            f"PyQt6 없음 — 모으지 않은 Qt 테스트 파일 {len(_SKIPPED_FILES)}개 (pip install -r requirements.txt 뒤 다시 돌리면 함께 돈다)")


def pytest_collection_modifyitems(items):
    """Qt 를 쓰는 테스트에 `ui` 마커를 자동 부여 — 파일마다 적지 않는다.

    ① ``qapp`` · ``styled_qapp`` 픽스처를 쓰는 테스트  ② Qt 에 닿는 앱 모듈(:func:`qt_dependent_modules`)이나
    PyQt6 를 부르는 테스트(파일 맨 위 · 함수 안 · 같은 파일 픽스처 안).
    빠른 레인: ``python -m pytest -m "not ui"`` (PyQt6 없이도 도는 순수 로직만).
    """
    for item in items:
        names = tuple(getattr(item, "fixturenames", ()))
        fn = getattr(item, "function", None)
        if {"qapp", "styled_qapp"} & set(names) or (
                fn is not None and uses_qt(str(item.path), fn.__name__, names)):
            item.add_marker(pytest.mark.ui)
