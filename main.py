"""AOI 검증 — 애플리케이션 진입점.

VS Code (또는 일반 Python) 에서 ``python main.py`` 또는 F5 로 실행한다.

- 보통 새 ``QApplication`` 을 만들고 ``exec()`` 로 이벤트 루프 진입.
- 만약 외부에서 이미 ``QApplication`` 을 만들어 둔 환경(예: 일부 IDE 의
  내장 콘솔) 에서 import 형태로 호출되면 기존 인스턴스를 재사용하고
  ``exec()`` 를 생략한다.  좀비 윈도우 / 두 번째 실행 실패 방지.
- PyInstaller --onefile 빌드 시에도 동일하게 동작한다.
"""

from __future__ import annotations

import sys
from pathlib import Path


def _ensure_package_on_path() -> None:
    """이 파일을 ‘파일 단독 실행’ 했을 때도 import 가 통하도록 보강."""
    here = Path(__file__).resolve().parent
    if str(here) not in sys.path:
        sys.path.insert(0, str(here))


def _apply_app_icon(app) -> None:
    """앱 아이콘 — 모든 창(메인/시트/작업표시줄) 이 이 아이콘을 물려받는다."""
    from PyQt6.QtGui import QIcon
    from aoi_verification.app.utils import paths

    app.setWindowIcon(QIcon(str(paths.logo_path("logo.ico"))))
    # Windows 작업표시줄은 프로세스의 AppUserModelID 로 아이콘을 고른다 — 지정하지
    # 않으면 파이썬 실행 파일 아이콘이 뜬다(개발 실행·포터블 런처 모두).
    if sys.platform == "win32":
        try:
            import ctypes

            ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(
                "AOI.Verification.App"
            )
        except Exception:
            pass


def _apply_app_font(app) -> None:
    """동봉 폰트를 등록하고 앱 기본 서체로 지정한다.

    ★ 스타일시트를 적용하기 **전에** 불러야 한다 — QSS 의 ``font-family`` 가
    가리키는 패밀리가 그 시점에 등록돼 있어야 폴백으로 새지 않는다.
    ★ ``QFont("A, B, C")`` 처럼 쉼표 문자열을 넘기지 마라.  Qt6 에서 그것은
    **'A, B, C' 라는 이름의 패밀리 하나**를 찾는 뜻이라 폴백이 동작하지 않는다.
    목록은 ``setFamilies`` 로 준다.
    ★ 힌팅은 ``PreferVerticalHinting`` 으로 고정한다.  Qt 는 배율 100% 화면에서
    기본값을 '전체 힌팅'으로 고르고, 그러면 GDI 방식(옛 GDI 엔진이거나 DirectWrite 의
    ``GDI_CLASSIC`` — 16px 이하)으로 그려 한글 획이 픽셀 격자에 강제로 붙어 거칠어
    보였다(사용자 캡처, 2026-10-30).  세로만 힌팅하면 DirectWrite ``CLEARTYPE_NATURAL``
    로 그려져 가로는 부드럽고 기준선은 또렷하다 — Qt 가 고배율 화면의 16px 이하 글씨에
    이미 고르는 방식과 같다.  글자 폭은 소수점 단위로 조금 달라질 수 있다.
    ★ 서브픽셀(ClearType 무지개색) 대신 회색 안티앨리어싱을 쓴다
    (``NoSubpixelAntialias``).  현택님이 PC 에서 4가지 방식을 나란히 보고
    '세로 힌팅 + 회색' 을 골랐다(2026-10-30, ``dev/diagnose_font_render.py`` ④).
    QSS 로 바꾼 글꼴과 ``QFont()``·``QFont(위젯 글꼴)`` 은 힌팅을 앱 글꼴에서
    물려받으므로(회색 설정도 같다) 여기 한 곳이면 된다."""
    from PyQt6.QtGui import QFont
    from aoi_verification.app import config
    from aoi_verification.app.ui import theme

    theme.load_app_fonts()
    font = QFont()
    font.setFamilies([config.Fonts.FAMILY, "Pretendard", "Noto Sans KR",
                      "Malgun Gothic", "Segoe UI"])
    font.setHintingPreference(QFont.HintingPreference.PreferVerticalHinting)
    font.setStyleStrategy(QFont.StyleStrategy.NoSubpixelAntialias)
    app.setFont(font)


def _load_stylesheet(app) -> None:
    from aoi_verification.app.utils import paths
    from aoi_verification.app.ui import theme
    qss_path = paths.resource_path("aoi_verification/app/ui/style.qss")
    try:
        text = Path(qss_path).read_text(encoding="utf-8")
        # style.qss 는 $token 템플릿 — 테마 토큰으로 치환해 적용 (단일 출처).
        app.setStyleSheet(theme.render_qss(text))
    except Exception:
        pass


def _splash_logo(target_px: int):
    """스플래시 로고를 **필요한 크기로 디코드**해 돌려준다.

    디코드 비용이 '사용자가 처음 보는 화면' 앞에 그대로 얹히므로 파일 자체를 보이는 폭의
    2배(1120px)로 줄여 두었다 — 예전 2397×1338(4.3MB) 는 업데이트마다 받는 양의 40% 였다."""
    from PyQt6.QtCore import QSize
    from PyQt6.QtGui import QImageReader, QPixmap
    from aoi_verification.app.utils import paths

    path = str(paths.logo_path("logo_big.png"))
    try:
        reader = QImageReader(path)
        size = reader.size()
        if size.isValid() and size.width() > target_px:
            h = max(1, round(size.height() * target_px / size.width()))
            reader.setScaledSize(QSize(target_px, h))
        img = reader.read()
        if not img.isNull():
            return QPixmap.fromImage(img)
    except Exception:
        pass
    return QPixmap(path)


def _show_splash(app):
    """로고 스플래시를 **가장 먼저** 띄운다 — 무거운 것을 불러오기 전에."""
    from aoi_verification.app import i18n
    from aoi_verification.app.ui.widgets.startup_splash import StartupSplash

    _boot_mark("스플래시 모듈 import")
    dpr = 1.0
    try:
        scr = app.primaryScreen()
        if scr is not None:
            dpr = scr.devicePixelRatio() or 1.0
    except Exception:
        pass
    logo = _splash_logo(int(StartupSplash.LOGO_W * dpr))
    _boot_mark("로고 디코드")
    splash = StartupSplash(logo)
    _boot_mark("스플래시 창(로고)")
    # 로고를 먼저 그린다 — 글자·진행 표시줄(글꼴 초기화가 느리다)은 그 뒤에 붙인다.
    splash.show()
    app.processEvents()
    _boot_mark("로고 그리기")
    splash.build_progress()
    _boot_mark("진행 위젯 생성")
    # 총량을 모르는 구간 → busy(무한 진행).  0 에 멈춰 있으면 안 된다(CLAUDE.md).
    splash.set_progress(0, 0, i18n.KO.SPLASH_MODULES)
    app.processEvents()
    _boot_mark("진행 그리기")
    return splash


def _open_main_window(app, splash, checks):
    """메인 창 생성(페이지 진행을 스플래시에 보고) → 시작 준비 대기 → 표시 → 스플래시 걷기."""
    from aoi_verification.app import i18n
    from aoi_verification.app.ui.main_window import MainWindow

    window = MainWindow(progress=splash.set_progress, startup_checks=checks)
    _boot_mark("창 생성")
    _wait_backend(app, splash, window)
    _boot_mark("백엔드 대기")
    _wait_startup_checks(app, splash, checks)
    _boot_mark("시작 점검 대기")
    if _wait_update_download(app, splash, checks):
        _boot_mark("업데이트 받기")
        _exit_for_restart()          # 새 버전을 받아 둠 → 런처가 교체하고 다시 켠다(창은 띄우지 않는다)
    window.show()
    _boot_mark("창 표시")
    _confirm_boot_async()
    _log_boot_timing("메인 창 표시")
    splash.set_progress(1, 1, i18n.KO.SPLASH_READY)
    splash.finish(window)
    return window


def _confirm_boot_async() -> None:
    """창이 떴다 = 새 버전이 무사히 떴다 → 되돌릴 준비물(``.boot_pending``·``app.old``)을 치운다.

    폴더 지우기가 오래 걸릴 수 있어(보안 검사) 백그라운드에서 한다.  실패는 삼킨다."""
    import threading

    def _work() -> None:
        try:
            from aoi_verification.app.utils import updater

            updater.confirm_boot()
        except Exception:
            pass

    threading.Thread(target=_work, name="confirm-boot", daemon=True).start()


def _exit_for_restart() -> None:
    """런처를 이미 띄웠다 — 로그를 비우고 곧바로 끝낸다(런처 bat 이 이 프로세스가 사라지길 기다린다).

    ``os._exit`` 라 정리 코드(atexit·Qt 소멸)가 돌지 않는다 — 창도 없고 쓰던 파일도 없다."""
    import logging
    import os

    logging.shutdown()
    os._exit(0)


def _ensure_deps_installed() -> bool:
    """lite 배포의 **첫 실행**: 라이브러리가 아직 없으면 pip 로 설치한다.  True=계속 진행.

    빌드가 라이브러리를 일부러 넣지 않고 표식(``.deps_installed``)도 남기지 않으므로,
    표식이 없다는 것이 곧 '설치하라' 는 신호다(``build.py exe-lite``).  전체 배포본은
    빌드가 표식을 남겨 두므로 이 함수는 **아무것도 하지 않고 지나간다.**

    ★ PyQt6 를 import 하기 **전에** 불러야 한다 — 없는 상태로 import 하면 그 자리에서
      죽어서, 설치할 기회 자체가 사라진다.  그래서 GUI 가 아니라 콘솔로 안내한다
      (런처가 첫 실행에 한해 ``python.exe`` 로 띄워 이 출력이 보이게 한다)."""
    import subprocess

    from aoi_verification.app.utils import bootstrap, paths

    root = paths.install_root()
    if root is None:
        return True                    # 개발/포터블 — 사용자가 직접 관리한다
    return bootstrap.ensure_deps(
        root, sys.executable, root / "app" / "requirements.txt",
        run=lambda cmd: subprocess.call(cmd),
        log=lambda m: print("[AOI]", m, flush=True),
    )


def _setup_logging() -> None:
    """앱 로그를 캐시 폴더의 ``app.log`` 로 남긴다.

    ★ 이게 없으면 앱의 모든 로그가 **아무 데도 안 남는다.**  핸들러가 없으면 파이썬은
    최후 수단(stderr, WARNING 이상)으로 떨어지는데, 배포본은 콘솔 없는 ``pythonw`` 로
    뜨므로 그 stderr 마저 사라진다.  즉 '사용자 PC 에서 왜 안 됐는지' 를 물어볼 방법이
    없었다.  파일 하나로 기존 ``aoi.coords``·``aoi.openvino``·``aoi.match`` 로그까지
    전부 쓸모 있게 된다.

    회전(1MB × 3)으로 무한정 자라지 않게 하고, 설정 실패는 삼킨다 — 진단 보조 기능이
    앱 실행을 막으면 안 된다."""
    import logging
    from logging.handlers import RotatingFileHandler

    from aoi_verification.app.utils import paths

    try:
        log = logging.getLogger("aoi")
        if log.handlers:                       # 이미 붙였다면(재진입) 그대로
            return
        handler = RotatingFileHandler(
            paths.cache_root() / "app.log", maxBytes=1_000_000, backupCount=2,
            encoding="utf-8",
        )
        handler.setFormatter(logging.Formatter(
            "%(asctime)s %(levelname)s %(name)s: %(message)s"))
        log.setLevel(logging.DEBUG)
        log.addHandler(handler)
        log.propagate = False                  # 루트로 새어 stderr 에 중복 출력 방지
    except Exception:
        pass
    _setup_crash_capture()


_FAULT_FH = None        # faulthandler 가 쓰는 파일 — 닫히면 안 되므로 모듈이 쥔다


def _setup_crash_capture() -> None:
    """조용히 죽는 경우를 남긴다.

    ★ ``app.log`` 에는 파이썬 로그만 간다.  네이티브 크래시(Qt abort·세그폴트)나, PyQt6 가 슬롯 안의
    처리 안 된 예외로 앱을 끝내는 경우엔 **아무 흔적도 없이** 새 실행 로그만 이어졌다.
      · ``faulthandler`` → 캐시 폴더 ``crash.log`` 에 죽는 순간의 파이썬 스택
      · ``sys.excepthook`` → 처리 안 된 예외를 ``app.log`` 에 남긴다(훅이 있으면 PyQt6 가 abort 하지 않고 훅을 부른다)
    진단 보조라 실패는 삼킨다."""
    global _FAULT_FH
    import faulthandler
    import logging
    import sys

    from aoi_verification.app.utils import paths

    try:
        if _FAULT_FH is None:
            _FAULT_FH = open(paths.cache_root() / "crash.log", "a", encoding="utf-8")
            faulthandler.enable(file=_FAULT_FH, all_threads=True)
    except Exception:
        pass
    try:
        prev = sys.excepthook

        def _hook(etype, value, tb):
            try:
                logging.getLogger("aoi").critical("처리 안 된 예외", exc_info=(etype, value, tb))
            except Exception:
                pass
            prev(etype, value, tb)

        sys.excepthook = _hook
    except Exception:
        pass


_BOOT: list = []        # (구간 이름, time.monotonic()) — 시작 지연을 app.log 에 남기려는 기록


def _boot_mark(name: str) -> None:
    import time

    _BOOT.append((name, time.monotonic()))


def _process_age_ms():
    """프로세스가 만들어진 뒤 지금까지(ms).  Windows 만 — 파이썬이 뜨기 전(보안 검사·DLL
    로딩)에 걸린 시간까지 보려는 것이다.  Windows 가 아니면 None.
    실패하면 예외를 그대로 던진다(호출자가 로그에 이유를 남긴다).

    ★ ``argtypes`` 를 꼭 준다 — 안 주면 64비트에서 핸들(``-1`` 이 부호 없는 큰 수로 돌아온다)이
      기본 ``c_int`` 에 안 들어가 ``ArgumentError`` 가 난다(첫 배포에서 실제로 그랬다)."""
    if sys.platform != "win32":
        return None
    import ctypes
    from ctypes import wintypes

    k32 = ctypes.windll.kernel32
    ft_p = ctypes.POINTER(wintypes.FILETIME)
    k32.GetCurrentProcess.restype = wintypes.HANDLE
    k32.GetProcessTimes.argtypes = [wintypes.HANDLE, ft_p, ft_p, ft_p, ft_p]
    k32.GetProcessTimes.restype = wintypes.BOOL
    k32.GetSystemTimeAsFileTime.argtypes = [ft_p]
    c, e, k, u, now = (wintypes.FILETIME() for _ in range(5))
    if not k32.GetProcessTimes(k32.GetCurrentProcess(), ctypes.byref(c), ctypes.byref(e),
                               ctypes.byref(k), ctypes.byref(u)):
        raise OSError("GetProcessTimes 실패")
    k32.GetSystemTimeAsFileTime(ctypes.byref(now))
    created = ((c.dwHighDateTime << 32) | c.dwLowDateTime) / 1e4          # 100ns → ms
    return ((now.dwHighDateTime << 32) | now.dwLowDateTime) / 1e4 - created


def _log_boot_timing(label: str) -> None:
    """시작 구간별 소요(ms)를 app.log 한 줄로 남긴다 — 사용자 PC 에서 어디가 느린지 가리는 용도.

    ``프로세스 경과`` 는 프로세스가 만들어진 순간부터 지금까지다.  구간 합보다 크면 그 차이가
    파이썬 시작 전(보안 검사·DLL 로딩)이다.  실패는 삼킨다."""
    import logging

    try:
        parts, prev = [], _BOOT[0][1]
        for name, t in _BOOT[1:]:
            parts.append(f"{name} {1000 * (t - prev):.0f}")
            prev = t
        try:
            age = _process_age_ms()
            extra = f" | 프로세스 경과 {age:.0f}" if age is not None else ""
        except Exception as exc:
            extra = f" | 프로세스 경과 확인 실패({type(exc).__name__}: {exc})"
        logging.getLogger("aoi.boot").info(
            "시작 구간(ms) [%s]: %s | 합계 %.0f%s", label, ", ".join(parts),
            1000 * (prev - _BOOT[0][1]), extra)
    except Exception:
        pass


class _StartupChecks:
    """로딩창(스플래시)이 떠 있는 동안 끝내 둘 준비 — 메인 창은 이게 끝난 뒤 뜬다(사용자 요청).

      1) 설치 루트의 실행 bat 을 최신으로 바꾸고 아이콘 달린 바로가기를 둔다.  bat 은 자동
         업데이트가 안 닿는 설치 루트에 있어서, 앱이 ``app\\scripts\\`` 사본을 직접 옮겨
         놓는다(재빌드 없이 새 런처 bat 을 전하는 유일한 길).
      2) 새 버전이 있는지 확인한다(네트워크 — 1 의 대기와 겹쳐 돈다).  결과는 메인 창이 받아 안내만 한다.

    ★ bat 교체는 ``pythonw`` 일 때만, 시작 후 ``_BAT_SETTLE`` 초가 지난 뒤 한다 — 그때는
      bat 이 ``start`` 를 끝으로 이미 빠져나갔다.  ``python.exe``(디버그 bat·lite 첫 실행)는
      bat 이 아직 돌고 있을 수 있어 건드리지 않는다(cmd 는 도는 중인 bat 을 다시 읽는다).
    ★ 메인 스레드를 막지 않게 백그라운드에서 돈다.  실패는 전부 삼킨다 — 부가 준비가 앱
      실행을 막으면 안 된다(업데이트 확인 실패는 '업데이트 없음' 과 같게 다룬다)."""

    _BAT_SETTLE = 2.0

    def __init__(self, started: float) -> None:
        import threading

        self.info = None
        self.done = threading.Event()
        self._started = started
        # ── 시작 때 묻지 않고 받는 경로(`updater.auto_restart_ok` 가 참일 때만) ──
        # auto_handled: 이 경로를 탔다 — 메인 창은 업데이트 팝업을 건너뛴다(시작 팝업 흐름만 잇는다).
        # progress: 받는 진행 (done, total, phase) — 메인 스레드가 읽어 로딩바에 올린다.
        # download_done: 받기 스레드가 끝남(성공·실패 모두).  staged: app.new 가 완성됐다.
        # skipped: 사용자가 [건너뛰기] — 받기는 계속 돌고 다음 실행 때 bat 이 교체한다.
        self.auto_handled = False
        self.progress = (0, 0, "")
        self.download_done = threading.Event()
        self.staged = False
        self.skipped = False
        threading.Thread(target=self._run, name="startup-checks", daemon=True).start()

    def skip(self) -> None:
        """[건너뛰기] — 바운드 메서드라 시그널에 바로 이을 수 있다(람다 금지)."""
        self.skipped = True

    def _refresh_bats(self) -> None:
        import time

        try:
            if Path(sys.executable).stem.lower() == "pythonw":
                from aoi_verification.app.utils import paths, shortcut

                root, app_root = paths.install_root(), paths._project_root()
                if shortcut.stale_bats(root, app_root):     # 그대로면 기다릴 까닭이 없다(켤 때마다 2초였다)
                    time.sleep(max(0.0, self._started + self._BAT_SETTLE - time.monotonic()))
                    shortcut.refresh_bats(root, app_root)
                shortcut.ensure_shortcut(root, app_root)
        except Exception:
            pass

    def _run(self) -> None:
        import logging
        import threading

        # 업데이트 확인(네트워크)을 bat 정리 대기(``_BAT_SETTLE``)와 **겹쳐** 돌린다 — 예전엔 대기가
        # 끝난 뒤에야 확인을 시작해 메인 창이 그만큼 늦게 떴다(최적화 검토 A7).  자동 재시작 판단
        # (``auto_restart_ok``)은 설치 루트 bat 의 표시 줄을 보므로 지금처럼 bat 을 바꾼 **뒤에** 한다.
        bats = threading.Thread(target=self._refresh_bats, name="startup-bats", daemon=True)
        bats.start()
        try:
            from aoi_verification.app.utils import updater

            info = updater.check_for_update()
        except Exception:
            info = None
        bats.join()
        try:
            self.info = info
            if self.info:
                ok, why = updater.auto_restart_ok(self.info)
                if ok:
                    self.auto_handled = True      # done 을 알리기 **전에** 정해 둔다
                else:
                    logging.getLogger("aoi.updater").info("시작 때 자동 받기 안 함: %s", why)
        except Exception:
            self.info = None
        self.done.set()
        if self.auto_handled:
            self._download()

    def _download(self) -> None:
        """묻지 않고 받는다 — 메인 창 생성과 겹쳐 돈다.  결과는 ``staged`` / ``download_done``."""
        import logging

        log = logging.getLogger("aoi.updater")
        try:
            from aoi_verification.app.utils import updater

            ok = updater.download_and_apply(
                self.info["repo"], self.info["branch"], self.info["sha"],
                progress=self._on_progress)
            self.staged = bool(ok) and updater.update_pending()
            if not self.staged:
                log.warning("시작 때 받기 실패: %s", updater.last_error())
        except Exception:
            log.exception("시작 때 받기 중 예외")
            self.staged = False
        self.download_done.set()

    def _on_progress(self, done: int, total: int, phase: str) -> None:
        self.progress = (done, total, phase)      # 튜플 통째 대입 — 읽는 쪽이 잠금 없이 봐도 된다


def _wait_backend(app, splash, window, timeout: float = 120.0) -> None:
    """메인 창을 띄우기 전에 무거운 구성 요소(cv2·OpenVINO)와 나머지 화면을 끝낸다.

    ★ 창이 뜬 뒤로 미루면 **앱을 켜고 처음 한 번** 화면이 몇 초 멈춘다(사용자 신고:
      첫 [폴더 선택…] 을 취소하고 돌아오면 버튼이 안 눌린다).  import 는 백그라운드
      스레드에서 돌지만 C 확장이 DLL 을 올리는 동안 GIL 을 쥐어 화면 스레드를 굶기고,
      끝나면 나머지 화면 생성이 화면 스레드에서 돈다.  로딩창에서 기다리면 그 정지가
      사용자가 아무것도 누르지 않는 동안 지나간다.
    ``timeout`` 을 넘기면 그냥 연다 — 예전처럼 창이 뜬 뒤 끝나고 그동안 '검증 시작' 이
    '준비 중' 으로 잠긴다."""
    import time

    from aoi_verification.app import i18n

    if window.backend_settled():
        return
    splash.set_progress(0, 0, i18n.KO.SPLASH_MODULES)        # busy — 0 에서 안 멈춘다
    end = time.monotonic() + timeout
    while not window.backend_settled() and time.monotonic() < end:
        app.processEvents()
        time.sleep(0.03)


def _wait_startup_checks(app, splash, checks, timeout: float = 10.0) -> None:
    """메인 창을 띄우기 전에 시작 준비가 끝나길 기다린다(로딩창은 계속 움직인다).

    네트워크가 막혀 오래 걸리면 ``timeout`` 뒤 그냥 연다 — 그때는 메인 창이 예전처럼
    스스로 다시 확인한다(`MainWindow._begin_update_check`)."""
    import time

    from aoi_verification.app import i18n

    if checks.done.is_set():
        return
    splash.set_progress(0, 0, i18n.KO.SPLASH_UPDATE_CHECK)   # busy — 0 에서 안 멈춘다
    end = time.monotonic() + timeout
    while not checks.done.is_set() and time.monotonic() < end:
        app.processEvents()
        checks.done.wait(0.03)


def _wait_update_download(app, splash, checks) -> bool:
    """시작 때 받는 새 버전이 끝나길 로딩창에서 기다린다.  True = 런처를 띄웠다(호출자가 곧바로 끝낸다).

    자동 경로(``checks.auto_handled``)가 아니면 아무것도 하지 않는다 — 지금 흐름(묻는 팝업) 그대로.
    · 받기 성공 → ``restart_via_launcher``.  띄우지 못하면 창을 열고 다음 실행 때 bat 이 교체한다.
    · [건너뛰기] → 바로 창을 연다(받기는 뒤에서 계속 돈다).  · 받기 실패 → 창을 열고 로그만 남는다.
    진행은 ``set_progress`` 로만 올린다 — 총량을 모르면 busy 라 0 에서 멈춰 보이지 않는다."""
    import logging

    from aoi_verification.app import i18n

    if not getattr(checks, "auto_handled", False):
        return False
    log = logging.getLogger("aoi.updater")
    if not checks.download_done.is_set():
        splash.show_skip(checks.skip)
    while not checks.download_done.is_set() and not checks.skipped:
        done, total, _phase = checks.progress
        splash.set_progress(done, total, _phase or i18n.KO.SPLASH_UPDATE_DOWNLOADING)
        app.processEvents()
        checks.download_done.wait(0.03)
    splash.hide_skip()
    if not checks.download_done.is_set():
        log.info("사용자가 새 버전 받기를 건너뜀 — 받기는 계속, 다음 실행 때 적용")
        return False
    if not checks.staged:
        return False
    splash.set_progress(0, 0, i18n.KO.SPLASH_UPDATE_RESTARTING)     # busy
    app.processEvents()
    try:
        from aoi_verification.app.utils import paths, updater

        root = paths.install_root()
        if root is not None and updater.restart_via_launcher(root):
            log.info("새 버전을 받아 런처로 다시 켠다")
            _clear_boot_pending()
            return True
    except Exception:
        log.exception("런처 재시작 실패")
    log.warning("자동 재시작을 못 했다 — 다음 실행 때 bat 이 교체한다")
    return False


def _stamp_boot_pending() -> None:
    """``app\\.boot_pending`` 이 있으면(방금 교체된 새 버전의 첫 실행) 내 PID 를 적는다.

    bat 은 이 표식이 남아 있으면 '새 버전이 창까지 못 갔다' 고 보고 되돌린다.  그런데
    첫 실행이 아직 로딩 중일 때 사용자가 또 켜면, 멀쩡히 뜨는 중인 새 버전을 되돌리게
    된다.  그래서 bat 은 여기 적힌 PID 가 살아 있으면 되돌리지 않는다(`run_aoi.bat`)."""
    import os

    marker = Path(__file__).resolve().parent / ".boot_pending"
    try:
        if marker.is_file():
            marker.write_text(str(os.getpid()), encoding="ascii")
    except OSError:
        pass


def _clear_boot_pending() -> None:
    """자동 재시작 직전에 ``app\\.boot_pending`` 을 지운다 — 이 버전은 새 버전을 받기까지 왔으니 멀쩡하다.

    표식을 두면 bat 이 이 버전을 '창까지 못 간 버전' 으로 보고 되돌리고, 방금 받은 새 버전(app.new)까지
    지운다(`run_aoi.bat` :rollback).  bat 은 이 프로세스가 끝나길 기다린 뒤 표식을 보므로 여기서 지우면 된다."""
    try:
        (Path(__file__).resolve().parent / ".boot_pending").unlink()
    except OSError:
        pass


def main() -> int:
    _ensure_package_on_path()
    _stamp_boot_pending()
    _setup_logging()
    import time

    started = time.monotonic()
    _boot_mark("시작")
    try:
        deps_ok = _ensure_deps_installed()
    except Exception:
        deps_ok = True   # 의존성 판단이 잘못돼도 앱 실행 자체를 막지는 않는다
    if not deps_ok:
        print("\n[AOI] 설치가 끝나지 않아 앱을 시작할 수 없습니다. "
              "이 창의 오류 메시지를 알려주세요.", flush=True)
        try:
            input("계속하려면 Enter 를 누르세요...")   # 창이 즉시 닫혀 못 읽는 것 방지
        except Exception:
            pass         # 콘솔이 없는 실행 경로(pythonw) — 대기할 수 없을 뿐이다
        return 4

    _boot_mark("의존성 확인")
    from PyQt6.QtCore import Qt
    from PyQt6.QtGui import QGuiApplication
    from PyQt6.QtWidgets import QApplication

    # High-DPI 모니터에서 흐릿함 방지. QApplication 생성 전에 적용해야 한다.
    # 일부 PyQt6 빌드에서는 AA_EnableHighDpiScaling 이 deprecated 이므로 try.
    try:
        QApplication.setAttribute(
            Qt.ApplicationAttribute.AA_EnableHighDpiScaling, True
        )
    except (AttributeError, TypeError):
        pass
    try:
        QApplication.setAttribute(
            Qt.ApplicationAttribute.AA_UseHighDpiPixmaps, True
        )
    except (AttributeError, TypeError):
        pass
    try:
        QGuiApplication.setHighDpiScaleFactorRoundingPolicy(
            Qt.HighDpiScaleFactorRoundingPolicy.PassThrough
        )
    except (AttributeError, TypeError):
        pass

    # 기존 QApplication 이 있으면 재사용 (IDE 내장 콘솔 호환), 아니면 새로 생성
    app = QApplication.instance()
    created_here = False
    if app is None:
        app = QApplication(sys.argv)
        created_here = True
        from aoi_verification.app.ui.teardown import collect_on_gui_thread
        collect_on_gui_thread(app)

    # 기본 폰트 — 동봉 NanumSquare 등록 후 지정(스타일시트보다 먼저).
    _apply_app_font(app)
    _apply_app_icon(app)
    _load_stylesheet(app)
    _boot_mark("Qt·폰트·스타일")

    # 스플래시(로고) → 윈도우 ---------------------------------------------
    # ★ 무거운 모듈은 `MainWindow` 가 백그라운드에서 불러오고, 창을 띄우기 **전에**
    #   로딩창에서 그것이 끝나길 기다린다(`_wait_backend` — 창이 뜬 뒤 끝나면 첫 조작
    #   직후 화면이 몇 초 멈췄다).
    splash = _show_splash(app)
    _boot_mark("스플래시 표시")
    _log_boot_timing("스플래시 표시")
    # bat 교체·바로가기·업데이트 확인을 로딩창 뒤에서 시작한다 — 창 생성과 겹쳐 돈다.
    checks = _StartupChecks(started)

    # 좀비 윈도우 방지를 위해 함수 로컬에 둔다.
    window_ref = [_open_main_window(app, splash, checks)]

    # 외부에서 만든 app 을 재사용한 경우엔 우리가 루프를 굴리지 않는다(IDE 콘솔).
    if not created_here:
        return 0
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
