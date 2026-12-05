"""GitHub 공개 저장소의 '현재 브랜치' 에서 앱 업데이트를 확인/적용한다.

배포(포터블) 빌드는 ``app/VERSION`` (JSON: ``{"sha","branch"}``) 을 동봉한다.
실행 시 백그라운드로 브랜치 최신 커밋 SHA 를 GitHub API 로 받아 현재 SHA 와
비교하고, 다르면 UI 가 '업데이트 있음' 팝업을 띄운다.  사용자가 동의하면 브랜치
zip 을 받아 **앱 구동에 필요한 것을 전부** 담은 새 트리를 만든다(``aoi_verification/`` ·
``main.py`` · ``양식.xlsx`` · ``requirements.txt`` · ``docs/`` · ``scripts/`` 등 — 새
모듈/리소스 누락 방지).  개발 전용·대용량 데이터(``tests/`` · ``기준/`` · ``bench결과/``)와
VCS/캐시는 제외하고, 무거운 ``python/`` 런타임도 건드리지 않는다.

**적용은 "완성·검증된 트리만" 한다.**  기존 트리에 덮어쓰는 미러링이 아니라 새 트리를
통째로 만들어 바꾼다 — 그래서 상류에서 **삭제된 파일이 실제로 사라지고**(옛 방식은 영원히
남았다), 중간에 실패해도 구버전과 ``VERSION`` 이 그대로 남아 다시 시도할 수 있다.
적용 경로는 두 가지다:

- **exe 모드**(런처가 ``AOI_APP_HOME`` 을 넘겨준 경우) — ``app.new`` 로 스테이징만 하고
  끝낸다.  실제 교체는 다음 실행 때 런처(``scripts/run_aoi.bat``)가 한다.  실행 중인
  앱은 자기가 돌아가는 폴더를 안전하게 바꿀 수 없기 때문이다.  조건이 맞으면
  (``auto_restart_ok``) 시작 때 묻지 않고 받아 ``restart_via_launcher`` 로 런처를 다시 띄워
  끝낸다.  교체 뒤 새 버전이 창을 못 띄우면 런처가 ``app.old`` 로 되돌린다(``confirm_boot``).
- **포터블/온라인** — 교체해 줄 런처가 없으므로 제자리에 항목 단위로 적용한다(실패 시 롤백).

의존성 패키지는 다시 설치하지 않는다.  포터블/온라인은 ``requirements.txt`` 변경을 감지해
안내만 하고(``deps_changed``), exe 모드는 사내망에서 설치 자체가 불가능하므로 **적용을
포기하고**(``deps_blocked``) '새 배포본 전체를 받으라'고 안내한다.

- 공개 저장소라 토큰 불필요.  모든 네트워크 오류는 **조용히 무시**(부가 기능).
- ``VERSION`` 이 없으면 ``ensure_version_file`` 이 **초기 파일을 만든다**(SHA 는 '미상').
  그래야 VERSION 없이 만들어진 포터블 빌드도 업데이트를 받을 수 있다 — 예전엔 이
  경우 시작 시 자동 확인이 통째로 꺼져 있었다.  단 **git 작업트리에는 만들지 않는다**
  (개발 실행은 자동 적용 자체가 차단된다).
- 표준 라이브러리(urllib)만 사용 — 추가 의존성 없음.
"""

from __future__ import annotations

import json
import logging
import os
import re
import socket
import ssl
import sys
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Optional

from . import paths
# ★ 사용자에게 보이는 문구는 `i18n/ko.py` 에만 산다 — 이 모듈이 로딩 오버레이에 띄우는
#   단계 문구와 실패 사유가 그렇다(로그·예외 원문은 여기 해당하지 않는다).
#   ko.py 는 **표준 라이브러리만 쓰는 순수 상수 모듈**이라 의존성 설치 전에 도는
#   경로(온라인 launcher)에서도 안전하게 import 된다.  그 경로가 얼린 exe 라
#   `scripts/internal/online.spec` 의 hiddenimports 에도 i18n 을 명시해 두었다.
from .. import i18n

# ★ 이름을 "aoi.…" 로 둔다 — main._setup_logging 이 "aoi" 로거에만 핸들러(app.log)를 붙인다.
#   모듈 이름(aoi_verification.…)을 쓰면 업데이트 실패 사유가 어디에도 남지 않는다.
_LOG = logging.getLogger("aoi.updater")

DEFAULT_REPO = "king-taek/coding"
# 자동 업데이트의 단일 기준은 **저장소의 GitHub 기본(default) 브랜치**다(과거엔 main 이었으나
# main 은 삭제됨).  기본 브랜치 이름은 api.github.com 에서 동적으로 조회하고(_default_branch),
# 조회 실패(사내망에서 api.github.com 차단 등) 시 아래 상수를 폴백으로 쓴다.  VERSION·git 이
# 모두 없는 일반 사용자 PC 도 이 폴백으로 업데이트를 받을 수 있다.
DEFAULT_BRANCH = "claude/aoi-verification-app-LAXpX"
_API_REPO = "https://api.github.com/repos/{repo}"
_API = "https://api.github.com/repos/{repo}/commits/{branch}"
# 사내망이 api.github.com 만 막고 github.com(웹)은 허용하는 경우의 폴백 — 공개
# 저장소의 커밋 Atom 피드(github.com 호스트)에서 최신 커밋 SHA 를 읽는다.
_ATOM = "https://github.com/{repo}/commits/{branch}.atom"
_ZIP = "https://github.com/{repo}/archive/refs/heads/{branch}.zip"
# 확인한 **그 커밋**을 받는 zip — 브랜치 zip 은 확인 뒤 새 커밋이 올라오면 다른 내용이 온다.
_ZIP_SHA = "https://codeload.github.com/{repo}/zip/{sha}"
_UA = {"User-Agent": "AOI-Verify-Updater"}
# 개발자 모드 설치(배포분 + dev/) — 브랜치 zip 은 `.gitattributes` 의 export-ignore 로 배포용만
# 담기므로, 커밋의 파일 목록(trees API)을 받아 파일마다 raw 로 내려받는다.
_API_TREE = "https://api.github.com/repos/{repo}/git/trees/{sha}?recursive=1"
_RAW = "https://raw.githubusercontent.com/{repo}/{sha}/{path}"

# 마지막 네트워크 오류 사유(사용자에게 표시 — '왜 안 되는지' 진단).
_last_error: str = ""
_OPENER = None
_OPENER_INSECURE = None
# 인증서 검증 실패로 '검증 없이' 폴백했는지(회사 SSL 검사 환경) — UI 안내용.
_insecure_used: bool = False
# 직전 업데이트로 필요한 패키지 목록(requirements.txt)이 바뀌었는지 — 의존성 재설치 안내용.
_deps_changed: bool = False
# 직전 업데이트가 '새 패키지가 필요해서' 적용되지 않았는지(exe 모드) — UI 안내 분기용.
_deps_blocked: bool = False


def last_error() -> str:
    return _last_error


def insecure_fallback_used() -> bool:
    return _insecure_used


def deps_changed() -> bool:
    """직전 ``download_and_apply`` 가 requirements.txt 변경을 감지했는지.

    자동 업데이트는 앱 소스만 바꾸고 **의존성 패키지는 다시 설치하지 않는다**(번들 런타임
    보존).  목록이 바뀌었으면 UI 가 사용자에게 '의존성을 갱신하라'고 안내하는 데 쓴다."""
    return _deps_changed


def deps_blocked() -> bool:
    """직전 ``download_and_apply`` 가 **패키지 설치에 실패해서** 적용을 포기했는지(exe 모드).

    exe 배포는 새 패키지가 필요하면 동봉된 파이썬에 직접 설치한다(``_ensure_deps``).
    그게 실패하면 — 인터넷이 끊겼거나 회사 프록시가 막았거나 — 코드만 새것으로 바꾸면
    앱이 깨지므로 업데이트를 적용하지 않고 구버전을 유지한 채 '새 배포본 전체를 받으라'고
    안내한다."""
    return _deps_blocked


def _ssl_context(insecure: bool = False):
    """HTTPS SSL 컨텍스트.  ``insecure`` 면 인증서 검증을 끈다.

    회사 SSL 검사(인터셉트) 프록시 환경에서는 HTTPS 가 **회사 루트 CA** 로 재서명되어,
    파이썬 기본 인증서 묶음으로는 'unable to get local issuer certificate' 가 난다
    (Chrome 은 OS 저장소를 써서 됨).  그래서 먼저 ``truststore`` 로 **OS(Windows) 신뢰
    저장소**를 쓰고(없으면 시스템 인증서 로드), 그래도 검증 실패면 호출부가 ``insecure``
    로 재시도한다."""
    if insecure:
        ctx = ssl.create_default_context()
        ctx.check_hostname = False
        ctx.verify_mode = ssl.CERT_NONE
        return ctx
    try:                                   # Chrome 처럼 OS 신뢰 저장소 사용(권장)
        import truststore
        return truststore.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    except Exception:
        pass
    try:                                   # 폴백: 시스템 인증서 로드(Windows ROOT/CA)
        ctx = ssl.create_default_context()
        ctx.load_default_certs()
        return ctx
    except Exception:
        return None


def _make_opener(insecure: bool):
    handlers = []
    proxies = urllib.request.getproxies()
    if proxies:
        handlers.append(urllib.request.ProxyHandler(proxies))
    ctx = _ssl_context(insecure=insecure)
    if ctx is not None:
        handlers.append(urllib.request.HTTPSHandler(context=ctx))
    return urllib.request.build_opener(*handlers)


def _opener(insecure: bool = False):
    """시스템/환경 프록시 + SSL 컨텍스트를 적용한 opener(검증/비검증 각각 1회 생성)."""
    global _OPENER, _OPENER_INSECURE
    if insecure:
        if _OPENER_INSECURE is None:
            _OPENER_INSECURE = _make_opener(True)
        return _OPENER_INSECURE
    if _OPENER is None:
        _OPENER = _make_opener(False)
    return _OPENER


def _is_ssl_verify_error(exc: Exception) -> bool:
    """인증서 **검증** 실패일 때만 True — 그때만 검증 없이 재시도한다.

    예전엔 ``ssl.SSLError`` 전부였다.  핸드셰이크 끊김·프로토콜 오류 같은 다른 SSL 오류까지
    '검증 끄기' 로 넘어가 보안을 불필요하게 낮췄다."""
    if isinstance(exc, ssl.SSLCertVerificationError):
        return True
    reason = getattr(exc, "reason", None)
    return isinstance(reason, ssl.SSLCertVerificationError)


def _urlopen(url: str, headers: dict, timeout: float):
    """HTTPS GET — 인증서 검증을 시도하고, **검증 실패 시 검증 없이 자동 재시도**한다.

    회사 SSL 검사 프록시 환경에선 검증이 불가능하므로(인증서 확보 불가) 우회한다.
    ``AOI_UPDATE_INSECURE=1`` 이면 처음부터 검증 없이 시도한다.  열린 응답 객체를
    돌려주므로 호출부가 ``with`` 로 닫아야 한다."""
    global _insecure_used
    force = os.environ.get("AOI_UPDATE_INSECURE") == "1"
    if force:
        _insecure_used = True
        return _opener(insecure=True).open(
            urllib.request.Request(url, headers=headers), timeout=timeout)
    try:
        return _opener(insecure=False).open(
            urllib.request.Request(url, headers=headers), timeout=timeout)
    except Exception as exc:
        if _is_ssl_verify_error(exc):
            _insecure_used = True
            return _opener(insecure=True).open(
                urllib.request.Request(url, headers=headers), timeout=timeout)
        raise


def _describe_err(exc: Exception, url: str) -> str:
    host = url.split("/")[2] if "//" in url else url
    if isinstance(exc, urllib.error.HTTPError):
        return i18n.KO.UPDATE_ERR_HTTP_FMT.format(code=exc.code, host=host)
    if isinstance(exc, urllib.error.URLError):
        reason = getattr(exc, "reason", exc)
        if isinstance(reason, ssl.SSLError):
            return i18n.KO.UPDATE_ERR_SSL_FMT.format(host=host, reason=reason)
        if isinstance(reason, (TimeoutError, socket.timeout)):
            return i18n.KO.UPDATE_ERR_TIMEOUT_FMT.format(host=host)
        return i18n.KO.UPDATE_ERR_CONNECT_FMT.format(host=host, reason=reason)
    if isinstance(exc, (TimeoutError, socket.timeout)):
        return i18n.KO.UPDATE_ERR_TIMEOUT_FMT.format(host=host)
    return i18n.KO.UPDATE_ERR_OTHER_FMT.format(
        kind=type(exc).__name__, host=host, detail=exc)


def _http_get(url: str, headers: dict, timeout: float) -> bytes:
    with _urlopen(url, headers, timeout) as r:
        return r.read()


def _app_root() -> Path:
    """앱 소스 루트(포터블의 ``app/``, 개발 시 저장소 루트)."""
    return paths._project_root()


# 배포본에서 런처(``scripts/run_aoi.bat``)가 설치 루트를 넘겨준다.
# 이 값이 있다는 것은 **교체를 대신 해 줄 런처가 있다**는 뜻이므로, 업데이트는 실행 중인
# ``app/`` 을 건드리지 않고 ``app.new`` 로 스테이징만 한다.  없으면(포터블/온라인/개발)
# 예전처럼 제자리에 적용한다.
_APP_HOME_ENV = "AOI_APP_HOME"


def _install_root() -> Optional[Path]:
    """설치 루트(런처가 알려줌).  None 이면 교체해 줄 런처가 없다 → 제자리 적용."""
    v = os.environ.get(_APP_HOME_ENV)
    return Path(v) if v else None


def _pending_dir(root: Path) -> Path:
    """적용 대기 중인 새 앱 폴더 — **존재 자체가 '준비 완료' 신호**다."""
    return root / "app.new"


def update_pending() -> bool:
    """이미 받아둔 업데이트가 재시작을 기다리고 있는지(exe 모드).

    UI 는 이 값으로 안내 문구를 고른다 — 스테이징만 된 상태이므로 '적용되었다' 가 아니라
    '다시 실행하면 적용된다' 가 사실이다."""
    root = _install_root()
    return bool(root and _pending_dir(root).exists())


# ── 시작 때 받고 스스로 다시 켜기(런처 bat `AOI-LAUNCHER 2` 와 짝) ───────────────────────
# bat 이 새 버전을 넣은 직후 ``app\.boot_pending`` 을 만든다.  앱이 창을 띄우면 지운다
# (``confirm_boot``).  다음 실행 때 그 표식이 남아 있으면 새 버전이 창까지 못 간 것이라
# bat 이 ``app.old`` 로 되돌리고 그 버전을 ``update_bad.txt`` 에 적는다.
_BOOT_PENDING = ".boot_pending"
_BAD_FILE = "update_bad.txt"
_LAUNCHER_BAT = "run_aoi.bat"
_LAUNCHER_MARK_RE = r"^[ \t]*REM[ \t]+AOI-LAUNCHER[ \t]+(\d+)[ \t]*$"
_LAUNCHER_MIN = 2          # 자동 재시작을 지원하는 bat 표시 번호


def _is_windows() -> bool:
    """테스트가 바꿔 끼우는 지점 — 진짜 재시작은 Windows 에서만 일어난다."""
    return sys.platform == "win32"


def bad_sha() -> str:
    """직전에 되돌려진 버전의 커밋 SHA(설치 루트 ``update_bad.txt``).  없으면 빈 문자열.

    bat 이 되돌릴 때 ``app.bad\\VERSION`` 을 그대로 복사한다 — ``_write_version_to`` 와 같은
    JSON 이라 같은 방식으로 읽는다.  이 SHA 는 다시 제안하지 않는다(같은 문제가 되풀이된다)."""
    root = _install_root()
    if root is None:
        return ""
    try:
        data = json.loads((root / _BAD_FILE).read_text(encoding="utf-8"))
        return str(data.get("sha") or "") if isinstance(data, dict) else ""
    except Exception:
        return ""


def launcher_supports_restart(root: Path) -> bool:
    """설치 루트의 ``run_aoi.bat`` 이 자동 재시작을 아는 새 bat 인지.

    bat 은 앱 폴더 밖이라 업데이트로 바뀌었는지 알 수 없다 — **PC 마다** 자기 bat 에 표시 줄
    (``REM AOI-LAUNCHER <번호>``)이 있을 때만 자동 재시작한다.  번호는 이상이면 된다(정수 비교)."""
    try:
        text = (Path(root) / _LAUNCHER_BAT).read_text(encoding="utf-8", errors="replace")
    except OSError:
        return False
    for m in re.finditer(_LAUNCHER_MARK_RE, text, re.MULTILINE | re.IGNORECASE):
        if int(m.group(1)) >= _LAUNCHER_MIN:
            return True
    return False


def auto_restart_ok(info: Optional[dict]) -> tuple[bool, str]:
    """시작 때 **묻지 않고** 받아 스스로 다시 켜도 되는 환경인가 → ``(가능, 사유)``.

    모두 참일 때만 True 다 — 하나라도 어긋나면 지금 흐름(묻는 팝업)으로 간다.  사유(영문)는 로그용이다."""
    if not info:
        return False, "no update info"
    root = _install_root()
    if root is None:
        return False, "not a launcher install (no AOI_APP_HOME)"
    if is_git_checkout():
        return False, "git checkout"
    if Path(sys.executable).stem.lower() != "pythonw":
        return False, "not pythonw (console run)"
    if dev_target() is not None:
        return False, "developer-mode target"
    if os.environ.get("AOI_RESTARTED"):
        return False, "already auto-restarted once (AOI_RESTARTED)"
    text = str(root)
    if text.startswith("\\\\"):
        return False, "UNC install path"
    if "onedrive" in text.lower():
        return False, "OneDrive folder"
    if not launcher_supports_restart(root):
        return False, "run_aoi.bat has no AOI-LAUNCHER marker (old bat)"
    return True, ""


def restart_via_launcher(root: Path) -> bool:
    """설치 루트의 ``run_aoi.bat`` 을 새 프로세스로 띄운다 — bat 이 이 프로세스가 끝나길 기다렸다
    (``AOI_RESTART_PID``) 교체하고 앱을 다시 켠다.  Windows 에서만.  띄웠으면 True.

    호출한 쪽이 곧바로 끝내야 한다.  ``AOI_RESTARTED`` 는 다시 켜진 앱이 또 재시작하지 않게 하는
    표시다(무한 재시작 방지)."""
    if not _is_windows():
        return False
    import subprocess

    root = Path(root)
    try:
        subprocess.Popen(
            ["cmd.exe", "/c", str(root / _LAUNCHER_BAT)], cwd=str(root),
            env={**os.environ, "AOI_RESTARTED": "1", "AOI_RESTART_PID": str(os.getpid())},
            stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
            close_fds=True,
            creationflags=0x08000000 | 0x00000200)   # CREATE_NO_WINDOW | CREATE_NEW_PROCESS_GROUP
    except Exception as exc:
        _LOG.warning("런처 재시작 실패: %s", exc)
        return False
    return True


def confirm_boot() -> None:
    """앱 창이 뜬 뒤 부른다 — 새 버전이 무사히 떴다는 뜻이므로 되돌릴 준비물을 치운다.

    ``app\\.boot_pending`` 을 지운 **뒤에만** 설치 루트의 ``app.old``(되돌릴 옛 버전)·
    ``app.bad`` 를 치운다(표식이 남아 있으면 다음 실행이 되돌린다).  백그라운드 스레드에서
    불러도 되게 예외는 삼키고 로그만 남긴다."""
    import shutil

    try:
        try:
            (_app_root() / _BOOT_PENDING).unlink()
        except FileNotFoundError:
            pass
        root = _install_root()
        if root is None:
            return
        for name in ("app.old", "app.bad"):
            trash = _move_aside(root / name, lambda *_a: None)
            if trash is not None:
                shutil.rmtree(trash, ignore_errors=True)
    except Exception as exc:
        _LOG.warning("부팅 확인 정리 실패: %s", exc)


def _staging_dir(root: Optional[Path], app_root: Path) -> Path:
    """새 트리를 만들 자리.

    반드시 **최종 위치와 같은 볼륨**이어야 한다 — ``%TEMP%`` 를 쓰면 rename 이 복사로
    바뀌어 원자성이 사라진다.  미완성 트리에는 ``.part`` 이름을 주고, 완성된 뒤에만
    ``app.new`` 로 rename 한다(그 rename 이 곧 준비 완료 신호다)."""
    return (root / "app.new.part") if root else (app_root / ".update.part")


# Windows 는 폴더 안 파일을 누가 열고 있으면 그 폴더 이름을 바꾸지 못한다(PermissionError,
# WinError 5).  막 복사한 파일은 보안 검사가 곧바로 열어 본다 — 실측(2026-11-23, 설치 PC
# 60회): 10% 가 거부됐고 전부 0.3 초 안에 다음 시도에서 풀렸다.  예전 코드는 딱 한 번만
# 시도해서 그 10% 가 그대로 '업데이트 실패' 가 됐다.  풀리는 즉시 끝나고, 최대 약 15 초.
_RENAME_WAITS = (0.2, 0.5, 1, 1.5, 2, 3, 3, 4)


def _rename_dir(src: Path, dst: Path) -> None:
    """폴더 rename 한 번 — 테스트가 이 함수만 바꿔 '잠김' 을 흉내 낸다."""
    os.rename(src, dst)


def _rename_with_retry(src: Path, dst: Path, emit, waits=None) -> None:
    """``src → dst`` rename — 잠겨 있으면(PermissionError) 잠깐 기다렸다 다시 한다.

    rename 하나는 원자적이라 '완성된 트리만 app.new' 불변식은 그대로다.  끝까지 안 되면
    마지막 예외를 그대로 올린다(호출부가 사용자 문구로 바꾼다)."""
    waits = _RENAME_WAITS if waits is None else tuple(waits)
    for n in range(len(waits) + 1):
        try:
            _rename_dir(src, dst)
        except PermissionError as exc:
            if n == len(waits):
                _LOG.warning("rename 실패 %d회, 포기: %s → %s (winerror=%s, %s)",
                             n + 1, src, dst, getattr(exc, "winerror", None), exc)
                raise
            _LOG.info("rename 거부 %d회째, %.1f초 뒤 재시도: %s → %s (winerror=%s)",
                      n + 1, waits[n], src, dst, getattr(exc, "winerror", None))
            emit(0, 0, i18n.KO.UPDATE_PHASE_WAIT_LOCK)   # busy — 0 에서 멈추지 않게
            time.sleep(waits[n])
        else:
            if n:
                _LOG.info("rename 성공(%d회째): %s → %s", n + 1, src, dst)
            return


# 치울 폴더는 제자리에서 지우지 않고 먼저 이 이름으로 옮긴다.  rmtree 가 잠긴 파일에서
# 멈추면 반쯤 지워진 폴더가 그 이름을 계속 차지해 다음 rename 이 거부된다.  옮긴 뒤 지우면
# 지우기가 실패해도 이름은 비고, 찌꺼기는 다음 업데이트 때 다시 지운다.
# 런처(bat)는 정확히 ``app.new`` 만 본다 — 이 이름은 건드리지 않는다.
_TRASH_MARK = ".trash-"


def _move_aside(path: Path, emit) -> Optional[Path]:
    """``path`` 를 ``<이름>.trash-<시각>`` 으로 옮기고 그 경로를 돌려준다(없으면 None).

    지난번에 못 지운 ``<이름>.trash-*`` 도 이때 다시 지운다."""
    import shutil

    for old in path.parent.glob(path.name + _TRASH_MARK + "*"):
        if old.is_dir():
            shutil.rmtree(old, ignore_errors=True)
    if not os.path.lexists(path):
        return None
    trash = path.with_name(f"{path.name}{_TRASH_MARK}{time.time_ns()}")
    _rename_with_retry(path, trash, emit)
    return trash


def _promote_pending(staging: Path, pending: Path, emit) -> None:
    """검증된 ``app.new.part`` 를 ``app.new`` 로 — 이 rename 이 '준비 완료' 신호다.

    개발자 모드 설치는 '이미 받아 둠' 확인을 건너뛰므로 재시작 전의 ``app.new`` 가 남아
    있을 수 있다.  먼저 옆으로 옮기고, 새 rename 이 끝내 실패하면 **되돌려 놓는다**
    (완성된 트리였으므로 불변식이 그대로다).  옛것은 성공한 뒤에만 지운다."""
    import shutil

    aside = _move_aside(pending, emit)
    try:
        _rename_with_retry(staging, pending, emit)
    except OSError:
        if aside is not None:
            try:
                _rename_with_retry(aside, pending, emit, (0.5, 1, 2))
            except OSError as exc:
                _LOG.warning("옛 app.new 되돌리기 실패: %s (%s)", aside, exc)
        raise
    if aside is not None:
        shutil.rmtree(aside, ignore_errors=True)


def _version_file() -> Path:
    return _app_root() / "VERSION"


def current_version() -> Optional[dict]:
    """``app/VERSION`` (JSON) 을 읽어 ``{"sha","branch",...}`` 반환.  없으면 None."""
    f = _version_file()
    try:
        if f.exists():
            data = json.loads(f.read_text(encoding="utf-8"))
            if isinstance(data, dict):
                return data
    except Exception:
        pass
    return None


def _write_version_to(root: Path, sha: str, branch: str, repo: str,
                      dev: bool = False) -> None:
    """``root/VERSION`` 에 업데이트 식별자를 쓴다.

    스테이징 트리에 쓰기 위해 위치를 인자로 받는다 — 살아있는 ``app/VERSION`` 에 미리
    쓰면 교체가 보류·실패했을 때 앱이 "최신입니다"라고 하면서 **구버전을 영원히 실행**한다.

    ``dev`` 는 개발자 모드에서 고른 저장소·브랜치로 받았다는 표식이다 — 개발자 모드를
    끄면 ``_identity`` 가 이 표식을 보고 기본 저장소·브랜치로 돌아간다."""
    data = {"sha": sha, "branch": branch, "repo": repo}
    if dev:
        data["dev"] = True
    try:
        (Path(root) / "VERSION").write_text(json.dumps(data), encoding="utf-8")
    except Exception:
        pass


def _write_version(sha: str, branch: str, repo: str, dev: bool = False) -> None:
    _write_version_to(_app_root(), sha, branch, repo, dev)


def ensure_version_file() -> Optional[dict]:
    """VERSION 이 없으면 **초기 VERSION 을 만들어** 자동 업데이트가 늘 동작하게 한다.

    왜 필요했나: 시작 시 자동 확인(`check_for_update`)이 VERSION 이 없으면 네트워크
    호출조차 하지 않고 조용히 꺼졌다.  그런데 포터블 빌드는 git 이 아닌 소스에서
    만들면 애초에 VERSION 이 없다(`portable_build.py`).  결과적으로 그런 배포본은
    **업데이트가 있다는 사실 자체를 영영 모른다.**

    - 이미 있으면 건드리지 않는다(실제 SHA 를 덮어쓰면 안 된다).
    - **git 작업트리에는 만들지 않는다** — 개발 실행은 어차피 자동 적용이 차단되고
      (`main_window` 의 `is_git_checkout` 가드), 저장소에 산출물을 남기지 않는다.
    - 네트워크를 부르지 않는다.  브랜치는 `DEFAULT_BRANCH` 로 적어 두면
      `_resolve_branch` 가 확인 시점에 저장소의 실제 기본 브랜치로 정규화한다
      (CLAUDE.md 의 자기교정 불변식을 그대로 탄다).

    SHA 는 빈 문자열('미상')이다 — 비교할 대상이 없다는 뜻이고, 호출부는 이때
    ``current_unknown`` 으로 안내한 뒤 최신을 받게 한다.  한 번 적용하면
    ``_write_version`` 이 진짜 SHA 를 남겨 이후엔 정상 비교로 돌아간다.

    돌려주는 값은 (기존이든 새로 만든 것이든) 현재 VERSION dict, 만들지 않았고
    읽을 것도 없으면 ``None``."""
    cur = current_version()
    if cur is not None:
        return cur
    if is_git_checkout():
        return None
    seed = _git_head() or {"sha": "", "branch": DEFAULT_BRANCH,
                           "repo": DEFAULT_REPO}
    _write_version(str(seed.get("sha") or ""),
                   str(seed.get("branch") or DEFAULT_BRANCH),
                   str(seed.get("repo") or DEFAULT_REPO))
    return current_version()


def _latest_via_api(repo: str, branch: str, timeout: float) -> Optional[dict]:
    global _last_error
    url = _API.format(repo=repo, branch=branch)
    try:
        raw = _http_get(url, {**_UA, "Accept": "application/vnd.github+json"}, timeout)
        data = json.loads(raw.decode("utf-8"))
    except Exception as exc:
        _last_error = _describe_err(exc, url)
        _LOG.warning("커밋 확인(API) 실패: %s", _last_error)
        return None
    sha = data.get("sha")
    if not sha:
        _last_error = i18n.KO.UPDATE_ERR_NO_SHA_API
        return None
    commit = data.get("commit") or {}
    msg = (commit.get("message") or "").splitlines()
    date = (commit.get("committer") or {}).get("date", "")
    return {"sha": str(sha), "message": msg[0] if msg else "", "date": date}


def _latest_via_atom(repo: str, branch: str, timeout: float) -> Optional[dict]:
    """github.com 커밋 Atom 피드에서 최신 커밋 SHA 파싱(api 차단 시 폴백)."""
    import re
    global _last_error
    url = _ATOM.format(repo=repo, branch=branch)
    try:
        text = _http_get(url, _UA, timeout).decode("utf-8", "replace")
    except Exception as exc:
        _last_error = _describe_err(exc, url)
        _LOG.warning("커밋 확인(Atom) 실패: %s", _last_error)
        return None
    m = re.search(r"Commit/([0-9a-fA-F]{40})", text)
    if not m:
        _last_error = i18n.KO.UPDATE_ERR_NO_SHA_ATOM
        return None
    return {"sha": m.group(1).lower(), "message": "", "date": ""}


def latest_commit(repo: str, branch: str, timeout: float = 15.0,
                  prefer_atom: bool = False) -> Optional[dict]:
    """브랜치 HEAD 커밋 ``{"sha","message","date"}``.  api.github.com → 실패 시
    github.com Atom 폴백.  둘 다 실패하면 None(사유는 ``last_error()``).

    ``prefer_atom`` 이면 순서를 뒤집는다(Atom 먼저).  시작 때마다 하는 자동 확인용이다 —
    회사 공용 IP 는 API 무인증 한도(시간당 60회)를 같이 쓰다 403 이 나기 쉽다."""
    first, second = ((_latest_via_atom, _latest_via_api) if prefer_atom
                     else (_latest_via_api, _latest_via_atom))
    info = first(repo, branch, timeout)
    if info:
        return info
    _LOG.info("%s 로 커밋 확인 실패 — %s 로 다시 시도", first.__name__, second.__name__)
    return second(repo, branch, timeout)


def _latest_self_healing(repo: str, branch: str, heal: bool = True,
                         prefer_atom: bool = False) -> tuple[Optional[dict], str]:
    """``latest_commit`` 을 시도하되, 추적 브랜치가 삭제/이름변경(404)돼 실패하면
    저장소의 **실제 기본 브랜치**로 한 번 더 시도한다.

    ``(info, 실제_사용_브랜치)`` 를 돌려준다 — 다운로드(``download_and_apply``)도 살아있는
    브랜치로 가야 하므로 호출부가 교정된 브랜치를 그대로 쓸 수 있게 한다.  둘 다 실패하면
    ``(None, branch)`` (사유는 ``last_error()``).

    ``heal=False`` 면 기본 브랜치로 바꾸지 않는다 — 개발자 모드에서 고른 브랜치가 없을 때
    조용히 다른 브랜치를 받으면 안 된다."""
    info = latest_commit(repo, branch, prefer_atom=prefer_atom)
    if info:
        return info, branch
    if not heal:
        return None, branch
    db = _default_branch(repo)
    if db and db != branch:
        _LOG.info("추적 브랜치 %s 확인 실패 — 기본 브랜치 %s 로 다시 시도", branch, db)
        info = latest_commit(repo, db, prefer_atom=prefer_atom)
        if info:
            return info, db
    return None, branch


_default_branch_cache: dict = {}


def _default_branch(repo: str, timeout: float = 10.0) -> str:
    """저장소의 GitHub 기본(default) 브랜치 이름.  조회 실패 시 ``DEFAULT_BRANCH`` 폴백.

    ``GET /repos/{repo}`` 의 ``default_branch`` 를 읽는다.  api.github.com 이 막힌 사내망에선
    조회가 불가하므로 폴백 상수를 쓴다.  한 번 성공하면 프로세스 동안 캐시(repo 별)."""
    if repo in _default_branch_cache:
        return _default_branch_cache[repo]
    try:
        raw = _http_get(_API_REPO.format(repo=repo),
                        {**_UA, "Accept": "application/vnd.github+json"}, timeout)
        b = (json.loads(raw.decode("utf-8")).get("default_branch") or "").strip()
        if b:
            _default_branch_cache[repo] = b
            return b
    except Exception:
        pass
    return DEFAULT_BRANCH


def _resolve_branch(branch: Optional[str], repo: str = DEFAULT_REPO) -> str:
    """VERSION 에 박힌 추적 브랜치를 자동 업데이트 기준(**저장소 기본 브랜치**)으로 정규화한다.

    과거 포터블 빌드는 VERSION 에 작업 브랜치(``claude/…``)를 스탬프했으므로, 그대로 두면
    옛 빌드는 계속 옛(삭제됐을 수 있는) 브랜치를 본다.  비었거나 ``claude/`` 로 시작하는(=과거
    작업 브랜치) 값은 저장소의 GitHub 기본 브랜치로 치환해 **모든 배포본이 기본 브랜치로
    합류**하게 한다.  옛 기본 브랜치(``main``/``master``)는 이미 삭제됐으므로 이들도 함께
    교정한다(그대로 두면 404).  그 외 명시적 브랜치(예: ``release``)는 존중한다.
    ※ 개발/클론(git HEAD) 경로엔 적용 안 함."""
    b = (branch or "").strip()
    if not b or b.startswith("claude/") or b in ("main", "master"):
        return _default_branch(repo)
    return b


def check_for_update() -> Optional[dict]:
    """업데이트가 있으면 ``{"repo","branch","sha","message","date"[,"current_unknown"]}``,
    없으면 None.

    ★ ``manual_check`` 과 **같은 근거**(``_identity``)로 판단한다.  예전엔 이 함수만
    "VERSION 에 sha 가 없으면 즉시 None" 이었고, 그래서 VERSION 이 없는 배포본은
    시작 시 자동 확인이 통째로 꺼져 있었다 — 같은 앱에서 [업데이트 확인] 버튼은
    잘 동작하는데 자동 확인만 안 되는, 근거가 어긋난 상태였다.

    현재 SHA 를 모르면 비교를 건너뛰고 최신을 제안하되 ``current_unknown`` 을 실어
    호출부가 그렇게 안내하게 한다(``manual_check`` 과 동일).

    git 작업트리(개발 실행)와 네트워크 실패는 None — 조용히 무시한다."""
    if is_git_checkout():
        return None                     # 개발 실행에선 자동 팝업을 띄우지 않는다
    if update_pending():
        return None                     # 이미 받아뒀다 — 재시작만 하면 된다(재다운로드 금지)
    ensure_version_file()
    pinned = dev_target()                # 한 번만 읽는다 — 두 번 읽으면 서로 어긋날 수 있다
    repo, branch, cur_sha = _identity(pinned)
    if not branch:
        return None
    # 시작 때마다 부르는 자동 확인이라 Atom 을 먼저 본다(API 무인증 한도 회피).
    latest, branch = _latest_self_healing(repo, branch, heal=pinned is None,
                                          prefer_atom=True)
    if not latest or not latest.get("sha"):
        return None
    if cur_sha and str(latest["sha"]) == str(cur_sha):
        return None
    if bad_sha() and str(latest["sha"]) == bad_sha():
        _LOG.info("되돌린 버전(%s)이라 업데이트를 제안하지 않는다", str(latest["sha"])[:7])
        return None
    info = {"repo": repo, "branch": branch, "sha": latest["sha"],
            "message": latest.get("message", ""), "date": latest.get("date", "")}
    if not cur_sha:
        info["current_unknown"] = True
    return info


def is_git_checkout() -> bool:
    """앱 소스가 git 작업트리인지 — 개발/클론 실행(포터블 아님)."""
    return (_app_root() / ".git").exists()


def _git(*args: str):
    """작업트리에서 git 을 돌린다.  ``(성공, 표준출력)`` — 실패 사유는 ``last_error`` 에."""
    import subprocess
    global _last_error
    try:
        done = subprocess.run(
            ["git", "-C", str(_app_root()), *args], capture_output=True, timeout=180,
            env={**os.environ, "GIT_TERMINAL_PROMPT": "0"},   # 인증을 묻느라 멈추지 않게
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    except Exception as exc:
        _last_error = str(exc)
        return False, ""
    if done.returncode != 0:
        _last_error = done.stderr.decode("utf-8", "replace").strip()
    return done.returncode == 0, done.stdout.decode("utf-8", "replace").strip()


def git_check() -> tuple:
    """git 작업트리의 '업데이트 확인' — 지금 브랜치의 원격(upstream)에 **받을 커밋이 있을 때만** 'update'.

    SHA 가 다른 것만 보면, 안 올린 커밋이 있을 때 받을 것이 없는데도 계속 '업데이트 있음' 이 된다."""
    global _last_error
    _last_error = ""
    ok, _ = _git("fetch", "--quiet")
    if ok:
        ok, behind = _git("rev-list", "--count", "HEAD..@{u}")
    if not ok:
        return ("unknown", {"error": _last_error})
    if behind == "0":
        return ("latest", {})
    return ("update", {"repo": DEFAULT_REPO, "branch": _git("rev-parse", "--abbrev-ref", "HEAD")[1],
                       "sha": _git("rev-parse", "@{u}")[1], "message": ""})


def git_pull() -> Optional[bool]:
    """git 작업트리의 업데이트 — ``git pull --ff-only``.  앞뒤로 갈렸으면 아무것도 안 바꾸고 False.

    성공했어도 HEAD 가 그대로면 ``None`` 이다(받을 것이 없었다 — 원격보다 앞선 브랜치 · 원격에 없는
    기능 브랜치).  (확인은 ``git_check`` 가 upstream 과 견주지만, 그 사이에 바뀔 수 있다.)  예전에 이때 '업데이트 완료' 로 앱을 끄면 켤 때마다 되풀이됐다."""
    import subprocess
    global _last_error, _deps_changed
    _last_error = ""
    _deps_changed = False
    req = _app_root() / "requirements.txt"
    old_req = _file_text(req)
    before = (_git_head() or {}).get("sha")
    try:
        done = subprocess.run(
            ["git", "-C", str(_app_root()), "pull", "--ff-only"],
            capture_output=True, timeout=180,
            env={**os.environ, "GIT_TERMINAL_PROMPT": "0"},   # 인증을 묻느라 멈추지 않게
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    except Exception as exc:
        _last_error = str(exc)
        return False
    if done.returncode != 0:
        _last_error = done.stderr.decode("utf-8", "replace").strip()
        return False
    if before and (_git_head() or {}).get("sha") == before:
        _LOG.info("git pull: 받을 커밋이 없다(HEAD 그대로 %s)", before[:7])
        return None
    _deps_changed = _file_text(req) != old_req   # 받은 뒤 패키지 목록이 달라졌는지
    return True


def _git_head() -> Optional[dict]:
    """VERSION 이 없을 때, git 작업트리의 현재 커밋/브랜치를 읽는다(개발/클론 실행).

    포터블(VERSION 동봉)에선 쓰이지 않는다.  git 미설치/실패 시 None."""
    import subprocess
    root = str(_app_root())
    try:
        sha = subprocess.check_output(
            ["git", "-C", root, "rev-parse", "HEAD"],
            stderr=subprocess.DEVNULL, timeout=5).decode().strip()
        branch = subprocess.check_output(
            ["git", "-C", root, "rev-parse", "--abbrev-ref", "HEAD"],
            stderr=subprocess.DEVNULL, timeout=5).decode().strip()
    except Exception:
        return None
    if sha and branch and branch != "HEAD":
        return {"sha": sha, "branch": branch, "repo": DEFAULT_REPO}
    return None


def _identity(pinned: Optional[tuple] = None) -> tuple:
    """추적 대상 ``(repo, branch, current_sha)`` 를 결정한다.

    우선순위: 개발자 모드 대상 → VERSION 파일 → git HEAD → 코드 내장 기본값
    (DEFAULT_REPO/BRANCH).  VERSION·git 이 모두 없으면 current_sha 는 빈 문자열("미상")
    이지만, repo/branch 는 기본값으로 알 수 있으므로 **최신 버전을 받아 적용하는 것은
    가능**하다.

    개발자 모드 대상은 정규화하지 않는다(``claude/`` 브랜치도 그대로) — 그걸 고르려고
    켠 모드다.  개발자 모드로 받은 설치본(VERSION ``dev``)은 모드를 끄면 기본 저장소·
    브랜치로 돌아간다."""
    cur = current_version()
    if pinned:
        sha = str((cur or {}).get("sha") or "")
        if not cur:
            sha = str((_git_head() or {}).get("sha") or "")
        return (pinned[0], pinned[1], sha)
    if cur and cur.get("dev"):
        return (DEFAULT_REPO, _default_branch(DEFAULT_REPO), str(cur.get("sha") or ""))
    if cur and cur.get("branch"):
        repo = cur.get("repo") or DEFAULT_REPO
        return (repo, _resolve_branch(cur["branch"], repo), str(cur.get("sha") or ""))
    gh = _git_head()
    if gh and gh.get("branch"):
        return (gh.get("repo") or DEFAULT_REPO, gh["branch"], str(gh.get("sha") or ""))
    return (DEFAULT_REPO, _default_branch(DEFAULT_REPO), "")


def manual_check() -> tuple:
    """사용자가 직접 '업데이트 확인' 을 눌렀을 때 — 결과를 명시적으로 돌려준다.

    반환 ``(status, info)``:
      · ``("update", {repo,branch,sha,message[,current_unknown]})`` — 받을 버전 있음
      · ``("latest", {})``  — 이미 최신
      · ``("unknown", {"error":…})`` — 네트워크 실패(확인 불가)
    현재 버전(SHA)을 모르면(VERSION·git 모두 없음) 비교는 못 하지만, 내장된 기본
    repo/branch 로 **최신 버전을 받아 적용**하도록 ``current_unknown`` 으로 안내한다.
    (한 번 받으면 VERSION 이 기록돼 이후엔 정상 비교)"""
    global _last_error
    _last_error = ""
    if is_git_checkout():
        return git_check()      # 작업트리는 지금 브랜치의 원격과 비교한다(개발자 모드 대상과 무관)
    pinned = dev_target()
    repo, branch, cur_sha = _identity(pinned)
    latest, branch = _latest_self_healing(repo, branch, heal=pinned is None)
    if not latest or not latest.get("sha"):
        return ("unknown", {"error": _last_error or i18n.KO.UPDATE_ERR_GITHUB})
    if cur_sha and str(latest["sha"]) == str(cur_sha):
        return ("latest", {})
    info = {"repo": repo, "branch": branch, "sha": latest["sha"],
            "message": latest.get("message", "")}
    if not cur_sha:
        info["current_unknown"] = True
    return ("update", info)


def dev_target() -> Optional[tuple]:
    """개발자 모드에서 고른 업데이트 대상 ``(repo, branch)``.  고르지 않았으면 None.

    개발자 모드가 **켜져 있고** 브랜치가 적혀 있을 때만 유효하다 — 모드를 끄면 저장된
    값이 남아 있어도 기본 브랜치를 따른다.  설정 파일을 못 읽으면 None(부가 기능)."""
    try:
        from . import prefs
        p = prefs.load()
    except Exception:
        return None
    branch = (p.dev_update_branch or "").strip()
    if not p.dev_mode or not branch:
        return None
    return ((p.dev_update_repo or "").strip() or DEFAULT_REPO, branch)


_API_BRANCHES = "https://api.github.com/repos/{repo}/branches?per_page=100"


def list_branches(repo: str, timeout: float = 10.0) -> list:
    """저장소의 브랜치 이름 목록(기본 브랜치가 맨 앞).  실패하면 ``[]``(사유는 ``last_error()``).

    개발자 모드 화면의 목록용이다.  api.github.com 이 막혀 있으면 빈 목록이 오고,
    화면에서 브랜치 이름을 직접 적으면 된다."""
    global _last_error
    url = _API_BRANCHES.format(repo=repo)
    try:
        raw = _http_get(url, {**_UA, "Accept": "application/vnd.github+json"}, timeout)
        names = [str(b.get("name")) for b in json.loads(raw.decode("utf-8"))
                 if isinstance(b, dict) and b.get("name")]
    except Exception as exc:
        _last_error = _describe_err(exc, url)
        return []
    db = _default_branch(repo)
    if db in names:
        names.remove(db)
        names.insert(0, db)
    return names


def check_target(repo: str, branch: str) -> tuple:
    """개발자 모드 — 지정한 ``repo``/``branch`` 의 최신 커밋을 현재 설치본과 비교한다.

    반환 ``(status, info)``: status 는 ``"update"``·``"latest"``·``"unknown"``.
    ``manual_check`` 와 달리 ``"latest"`` 여도 ``info`` 에 받을 대상
    (``repo,branch,sha,message``)을 실어 준다 — 같은 버전이라도 다시 받을 수 있게.
    다른 브랜치로 바꿔 받지 않는다(자기교정 없음).  ``branch`` 가 비면 기본 브랜치."""
    global _last_error
    _last_error = ""
    branch = (branch or "").strip() or _default_branch(repo)
    cur = current_version() or _git_head() or {}
    cur_sha = str(cur.get("sha") or "")
    latest = latest_commit(repo, branch)
    if not latest or not latest.get("sha"):
        return ("unknown", {"error": _last_error or i18n.KO.UPDATE_ERR_GITHUB})
    info = {"repo": repo, "branch": branch, "sha": latest["sha"],
            "message": latest.get("message", "")}
    if cur_sha and str(latest["sha"]) == cur_sha:
        return ("latest", info)
    if not cur_sha:
        info["current_unknown"] = True
    return ("update", info)


# 앱 구동에 필요 없는(또는 받지 말아야 할) 최상위 항목 — 개발 전용·대용량 데이터·VCS/캐시.
# 그 외에는 리포에 있는 것을 **전부** 받아 앱 폴더로 미러링한다(새 모듈·리소스 누락 방지).
_UPDATE_SKIP_TOP = {
    ".git", ".github", "__pycache__", ".pytest_cache", ".idea", ".vscode",
    "dev",            # 개발 전용 모음(tests·bench결과·양식.xlsx) — 구동에 불필요.
    "pytest.ini",     #   ※ 양식.xlsx 는 포터블 빌드 시 app\ 루트로 따로 복사되므로
                      #     dev/ 를 통째로 건너뛰어도 구동에 지장 없음.
    ".claude",        # 이 저장소에서 Claude Code 로 작업할 때 쓰는 스킬 모음 —
                      #   앱 구동과 무관한데 198개 파일·4.8 MB 다(사용자에게 보낼 이유 없음).
    ".impeccable",    # UI 검토 스냅샷(개발 기록) — 앱 구동과 무관하다.
    ".coverage",      # coverage.py 가 남긴 테스트 커버리지 DB — 순수 개발 잔재.
    ".gitignore",     # 배포본엔 .git 이 없다(위에서 건너뛴다) → 아무 역할이 없다.
                      #   ※ 개발환경 판정은 `.git` 폴더로 한다(`is_git_checkout`).
    ".gitattributes", #   같은 이유.  (GitHub zip 에서 개발 파일을 빼는 export-ignore 목록 —
                      #   이 세 목록과 같은 결과여야 한다, `test_update_payload.py`.)
    "CLAUDE.md",      # 개발 지침·README — 앱이 열지 않는다(코드의 등장은 전부 주석 인용).
    "README.md",
}


# 최상위는 남기되 그 **안에서 내려보낼 것만** 추린다(위와 거르는 방향이 반대다).
#
# ★ 왜 '빼는 목록' 이 아니라 '남기는 목록' 인가 — 이 두 폴더는 개발이 진행될수록 파일이
#   계속 늘어나는데 그 대부분이 사용자와 무관한 산출물이다.  빼는 목록으로 관리하면
#   **새로 추가한 문서·빌드 도구가 조용히 사용자 PC 로 나간다**(실제로 그렇게 개발 기록
#   14개·좌표 조사 샘플 36개·빌드 스크립트 20개가 배포되고 있었다).  남기는 목록이면
#   기본값이 '안 보냄' 이라 그런 일이 생기지 않는다.
# ★ 최상위 폴더의 **직속 자식 이름**만 적는다(하위 경로는 지원하지 않는다).
#   여기 적은 이름이 실제 저장소 파일과 어긋나면 사용자에게 그 파일이 안 간다 —
#   `dev/tests/test_update_payload.py` 가 이름이 실재하는지 대조해 막는다.
_UPDATE_KEEP_ONLY = {
    # 사용자용 체험판.  빌드는 docs/ 를 아예 담지 않으므로(portable_build 는
    # aoi_verification·main.py·requirements.txt·양식.xlsx·IR 만 넣는다) 사용자 PC 에
    # 도달하는 **유일한 경로가 이 업데이트**다.  빼면 영영 안 간다.
    # (설명서 PDF 둘은 없앴다 — 사용자 결정 2026-12-05.  이미 받은 PC 에서도 다음 업데이트 때 빠진다.)
    "docs": {"체험하기.html"},
    # 사용자가 더블클릭하는 실행·갱신 bat.
    # ★ 실제로 **실행되는 사본은 설치 루트**에 있다 — 빌드가 거기로 복사하고
    #   (`portable_build.run_build` 의 bats 루프), 안내 문서도 그 자리만 가리킨다.
    #   이 트리 안 사본은 `%~dp0` 가 ``app\scripts\`` 를 가리켜 그대로는 돌지 않는다
    #   (``%~dp0python\pythonw.exe`` 를 찾다 [ERROR] 로 끝난다).  그래도 남기는 것은
    #   설치 루트 사본이 지워졌을 때 되살릴 원본이 되기 때문이다(셋이 합쳐 2 KB).
    "scripts": {"run_aoi.bat", "run_aoi_debug.bat", "update_app.bat"},
}


# 트리 **깊은 곳**에 있는 개별 제외 대상(저장소 기준 상대경로, POSIX).
# 위 둘은 최상위/직속 자식 단위라 여기까지는 못 걸러 낸다.
#
# ★ 글꼴 — `theme._FONT_FILES` 가 Qt 에 등록하는 것은 TTF 2개뿐이다.  나머지 6개는
#   패밀리명이 ``NanumSquareOTF``·``NanumSquare_ac`` 라 ``config.Fonts`` 폴백 스택
#   ('NanumSquare' → Pretendard → …)에도 걸리지 않아 **아무 화면에도 쓰이지 않는데**
#   2.8 MB 를 사용자에게 보내고 있었다.  저장소에는 남겨 두고(다른 굵기가 필요해질 때를
#   위해) 배포에서만 뺀다.  회귀 가드: `dev/tests/test_update_payload.py`.
_UPDATE_SKIP_PATHS = {
    "aoi_verification/app/ui/assets/font/NanumSquareB.otf",
    "aoi_verification/app/ui/assets/font/NanumSquareR.otf",
    "aoi_verification/app/ui/assets/font/NanumSquareOTF_acB.otf",
    "aoi_verification/app/ui/assets/font/NanumSquareOTF_acR.otf",
    "aoi_verification/app/ui/assets/font/NanumSquare_acB.ttf",
    "aoi_verification/app/ui/assets/font/NanumSquare_acR.ttf",
}


def _skip_filter(src_root: Path):
    """``shutil.copytree(ignore=…)`` 용 필터 — `_UPDATE_SKIP_PATHS` 를 적용한다.

    copytree 는 폴더마다 (그 폴더, 자식 이름들) 로 부르므로 저장소 기준 상대경로를
    복원해 대조한다.  경로를 못 구하면(예상 밖의 위치) 아무것도 거르지 않는다 —
    거르기에 실패해 조금 더 보내는 것이, 필요한 파일을 빠뜨리는 것보다 안전하다."""
    root = src_root.resolve()

    def _ignore(directory, names):
        try:
            base = Path(directory).resolve().relative_to(root)
        except (ValueError, OSError):
            return set()
        return {n for n in names if (base / n).as_posix() in _UPDATE_SKIP_PATHS}

    return _ignore


# 스테이징 트리가 '앱으로 쓸 수 있는 것' 인지 확인할 최소 항목.  하나라도 없으면 적용하지
# 않는다 — 예전엔 복사 도중 실패해도 '예외가 안 났으면 성공' 이라 반쪽 트리가 적용됐다.
_REQUIRED_IN_STAGING = (
    "main.py",
    "requirements.txt",
    "양식.xlsx",
    "aoi_verification/app/ui/main_window.py",
    "aoi_verification/app/ui/style.qss",
    "aoi_verification/app/utils/updater.py",
    "VERSION",
)


def _stage_tree(src_root: Path, staging: Path, emit, full: bool = False) -> None:
    """새 앱 트리를 **통째로** 만든다(기존 트리에 병합하지 않는다).

    통째로 만들기 때문에 상류에서 **삭제된 파일이 자동으로 사라지고**(옛 미러링 방식은
    덮어쓰기만 해서 지운 모듈이 사용자 디스크에 영원히 남았다), ``__pycache__`` 의 낡은
    바이트코드도 따라오지 않는다.

    ``full`` 이면 배포 거르기(세 목록)를 적용하지 않는다 — 개발자 모드 설치다
    (``_download_full_tree`` 가 이미 받을 것만 받아 왔다: 배포분 + ``dev/``)."""
    import shutil

    staging.mkdir(parents=True, exist_ok=True)
    ignore = (lambda d, names: set()) if full else _skip_filter(src_root)
    items = [p for p in sorted(src_root.iterdir(), key=lambda p: p.name)
             if full or p.name not in _UPDATE_SKIP_TOP]
    m = len(items)
    for i, item in enumerate(items, start=1):
        dst = staging / item.name
        keep = None if full else _UPDATE_KEEP_ONLY.get(item.name)
        if keep is not None and item.is_dir():
            # 남기기로 한 것만 골라 담는다 — 없는 이름은 조용히 지나간다(상류에서
            # 이름이 바뀌어도 업데이트 자체는 계속 돌아야 한다).
            dst.mkdir(parents=True, exist_ok=True)
            for name in sorted(keep):
                src = item / name
                if src.is_dir():
                    shutil.copytree(src, dst / name, ignore=ignore)
                elif src.exists():
                    shutil.copy2(src, dst / name)
        elif item.is_dir():
            shutil.copytree(item, dst, ignore=ignore)
        else:
            shutil.copy2(item, dst)
        emit(i, m, i18n.KO.UPDATE_PHASE_PREPARE)

    # dev/ 는 통째로 건너뛰지만 그 안의 엑셀 템플릿은 구동에 필요하다 → 앱 루트로 옮긴다.
    # (실패를 삼키지 않는다 — _verify_staged 가 잡아서 업데이트를 중단시킨다.)
    tmpl = src_root / "dev" / "양식.xlsx"
    if tmpl.exists():
        shutil.copy2(tmpl, staging / "양식.xlsx")


def _verify_staged(staging: Path) -> str:
    """스테이징 트리 검증.  문제가 없으면 빈 문자열, 있으면 **사용자에게 보일 사유**.

    ``return True`` 가 '예외가 안 났다' 이상을 뜻하게 만드는 관문이다."""
    for rel in _REQUIRED_IN_STAGING:
        p = staging / rel
        if not p.is_file():
            return i18n.KO.UPDATE_ERR_MISSING_FILE_FMT.format(rel=rel)
        try:
            if p.stat().st_size <= 0:
                return i18n.KO.UPDATE_ERR_EMPTY_FILE_FMT.format(rel=rel)
        except OSError as exc:
            return i18n.KO.UPDATE_ERR_STAT_FAIL_FMT.format(rel=rel, error=exc)
    return ""


def _promote_in_place(staging: Path, app_root: Path, emit) -> None:
    """제자리 적용(포터블/온라인) — 항목 단위로 '옆으로 치우고 → 새것을 넣고 → 지운다'.

    실행 중인 앱이라 폴더 전체를 통째로 바꿀 수는 없지만, 최상위 항목마다 rename 을 써서
    중간 실패 시 **전부 되돌린다**(옛 방식은 되돌리지 않아 트리가 섞였다)."""
    import shutil

    def _discard(p: Path) -> None:
        if p.is_dir():
            shutil.rmtree(p, ignore_errors=True)
        elif p.exists():
            try:
                p.unlink()
            except OSError:
                pass

    items = [p for p in sorted(staging.iterdir(), key=lambda p: p.name)]
    m = len(items)
    done: list = []                       # [(dst, aside)] — 롤백용
    try:
        for i, item in enumerate(items, start=1):
            dst = app_root / item.name
            aside = app_root / (item.name + ".old-update")
            _discard(aside)
            moved_aside = False
            if dst.exists():
                dst.rename(aside)         # 실패하면 예외 → 아래 롤백
                moved_aside = True
            # move 중간에 실패해도 롤백이 이 항목을 복원하도록 rename 직후에 기록한다
            # (move 뒤에 기록하면 `.old-update` 만 남고 살아있는 항목이 없어진다).
            done.append((dst, aside if moved_aside else None))
            shutil.move(str(item), str(dst))
            emit(i, m, i18n.KO.UPDATE_PHASE_APPLY)
    except Exception:
        for dst, aside in reversed(done):  # 되돌리기 — 구버전 트리를 복원한다
            _discard(dst)                  # move 가 반쯤 만든 dst 도 여기서 치운다
            if aside is not None:
                try:
                    aside.rename(dst)
                except OSError:
                    pass
        raise
    for _dst, aside in done:               # 성공 — 백업 정리
        if aside is not None:
            _discard(aside)


def _ensure_deps(root: Path, staging: Path, emit) -> bool:
    """새 requirements 를 **동봉된 파이썬에 설치**한다.  성공해야 업데이트를 적용한다.

    코드만 새것이고 패키지가 옛것이면 앱이 ``ImportError`` 로 안 켜진다 — 그게 바로
    없애려는 '반쪽 업데이트'다.  그래서 설치가 실패하면 **업데이트를 적용하지 않고**
    구버전을 그대로 둔다(사용자는 계속 쓸 수 있고, UI 가 새 배포본을 받으라고 안내한다).

    이미 같은 목록으로 설치돼 있으면(표식 비교) 아무것도 하지 않는다 — 매 업데이트마다
    2 GB 재설치가 돌지 않게 하는 장치다.  주석·빈 줄 변경은 표식이 무시한다."""
    from . import bootstrap

    req = staging / "requirements.txt"
    text = _file_text(req)
    if text is None:
        return True                        # 비교할 것이 없다
    if bootstrap.deps_installed(root, text):
        return True                        # 이 목록으로 이미 설치돼 있다

    py = bootstrap.target_python(root, frozen=False,
                                 sys_executable=sys.executable)
    # total<=0 → busy(진행량 미상, 0 에서 안 멈춤)
    emit(0, 0, i18n.KO.UPDATE_PHASE_DEPS)
    import subprocess

    kwargs = {}
    if os.name == "nt":
        kwargs["creationflags"] = 0x08000000      # CREATE_NO_WINDOW — 콘솔이 튀지 않게
    try:
        rc = subprocess.call(
            bootstrap.pip_install_cmd(py, req, upgrade=False), **kwargs)
    except Exception as exc:
        globals()["_last_error"] = (
            i18n.KO.UPDATE_ERR_PIP_START_FMT.format(error=exc))
        return False
    if rc != 0:
        globals()["_last_error"] = i18n.KO.UPDATE_ERR_PIP_RC_FMT.format(rc=rc)
        return False
    bootstrap.write_deps_marker(root, text)
    return True


# 개발자 모드 설치가 배포분에 **더해** 받는 최상위 폴더(사용자 결정: dev 까지만).
# 나머지(.claude·docs·scripts 의 개발 파일 등)는 일반 업데이트와 똑같이 거른다.
_DEV_EXTRA_TOP = {"dev"}


def _dev_wanted(rel: str) -> bool:
    """개발자 모드에서 받을 파일인가 — 배포분(세 목록을 통과하는 것) + ``dev/`` 전부."""
    top, _, rest = rel.partition("/")
    if top in _DEV_EXTRA_TOP:
        return True
    if top in _UPDATE_SKIP_TOP or rel in _UPDATE_SKIP_PATHS:
        return False
    keep = _UPDATE_KEEP_ONLY.get(top)
    if keep is not None and rest:
        return rest.split("/", 1)[0] in keep
    return True


def _download_full_tree(repo: str, sha: str, dest: Path, timeout: float,
                        emit) -> Path:
    """커밋 ``sha`` 의 배포분 + ``dev/`` 를 ``dest`` 아래에 받아 그 폴더를 돌려준다
    (``_dev_wanted``).

    브랜치 zip 은 export-ignore 로 ``dev/`` 가 빠져 있어 개발자 모드에서는 쓸 수 없다.  trees API 로 목록을 받고 raw 로 파일마다 받는다
    (동시 8개).  목록이 잘렸거나(truncated) 한 파일이라도 실패하면 예외 —
    반쪽 트리를 적용하지 않는다."""
    import urllib.parse
    from concurrent.futures import ThreadPoolExecutor

    raw = _http_get(_API_TREE.format(repo=repo, sha=sha),
                    {**_UA, "Accept": "application/vnd.github+json"}, timeout)
    tree = json.loads(raw.decode("utf-8"))
    if tree.get("truncated"):
        raise RuntimeError("git tree truncated")
    paths = [e["path"] for e in tree.get("tree", [])
             if e.get("type") == "blob" and e.get("path")
             and _dev_wanted(e["path"])]
    root = dest / "src"
    n = len(paths)
    emit(0, n, i18n.KO.UPDATE_PHASE_DOWNLOAD)

    def _one(rel: str) -> None:
        url = _RAW.format(repo=repo, sha=sha,
                          path=urllib.parse.quote(rel, safe="/"))
        out = root / rel
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_bytes(_http_get(url, _UA, timeout))

    with ThreadPoolExecutor(max_workers=8) as pool:
        for i, _ in enumerate(pool.map(_one, paths), start=1):
            emit(i, n, i18n.KO.UPDATE_PHASE_DOWNLOAD)
    return root


def _download_zip(url: str, tmpd: Path, timeout: float, emit) -> Optional[Path]:
    """브랜치 zip 을 받아 풀고 그 최상위 폴더(``coding-<branch>``)를 돌려준다."""
    import zipfile

    # 1) 다운로드 — Content-Length 가 있으면 바이트 진행, 없으면 busy.
    zip_path = tmpd / "src.zip"
    with _urlopen(url, _UA, timeout) as r, open(zip_path, "wb") as f:
        total = int(getattr(r, "headers", {}).get("Content-Length", 0) or 0)
        done = 0
        emit(0, total, i18n.KO.UPDATE_PHASE_DOWNLOAD)
        while True:
            chunk = r.read(64 * 1024)
            if not chunk:
                break
            f.write(chunk)
            done += len(chunk)
            emit(done, total, i18n.KO.UPDATE_PHASE_DOWNLOAD)

    # 2) 압축 해제 — 파일 수 기준 진행.
    with zipfile.ZipFile(zip_path) as z:
        names = z.namelist()
        n = len(names)
        for i, name in enumerate(names, start=1):
            z.extract(name, tmpd)
            if i % 20 == 0 or i == n:
                emit(i, n, i18n.KO.UPDATE_PHASE_EXTRACT)

    roots = [p for p in tmpd.iterdir() if p.is_dir()]
    return roots[0] if roots else None


# 받아 적용하기는 한 번에 하나만 — 같은 스테이징 폴더(``app.new.part``)를 쓰기 때문이다.  시작 때 받기가
# 늦게 끝나 메인 창의 확인 · 팝업 [업데이트] 와 겹치거나, [건너뛰기] 뒤 [업데이트 확인] 이 뒤에서 도는
# 받기와 겹치면 두 스레드가 같은 폴더를 지우고 다시 만들었다.
_APPLY_LOCK = threading.Lock()


def download_and_apply(repo: str, branch: str, target_sha: str,
                       timeout: float = 60.0,
                       progress: Optional[callable] = None,
                       dev: bool = False) -> bool:
    """:func:`_download_and_apply` 를 한 번에 하나만 돌린다 — 앞의 것이 돌고 있으면 끝날 때까지 기다린다
    (그동안 진행은 busy 로 알린다 — 로딩바가 0 에서 멈춰 보이지 않게)."""
    if not _APPLY_LOCK.acquire(blocking=False):
        if progress:
            try:
                progress(0, 0, i18n.KO.UPDATE_PHASE_DOWNLOAD)
            except Exception:
                pass
        _APPLY_LOCK.acquire()
    try:
        return _download_and_apply(repo, branch, target_sha, timeout, progress, dev)
    finally:
        _APPLY_LOCK.release()


def _download_and_apply(repo: str, branch: str, target_sha: str,
                        timeout: float = 60.0,
                        progress: Optional[callable] = None,
                        dev: bool = False) -> bool:
    """브랜치 zip 을 받아 **앱 구동에 필요한 것을 전부** 담은 새 트리를 만들어 적용한다.

    적용 방식은 두 가지다:
      · **exe 모드**(``AOI_APP_HOME`` 있음) — ``app.new`` 로 스테이징만 하고 끝낸다.
        실제 교체는 다음 실행 때 런처가 한다(실행 중인 앱은 자기 폴더를 못 바꾼다).
      · **포터블/온라인** — 교체해 줄 런처가 없으므로 제자리에 항목 단위로 적용한다.

    어느 쪽이든 **완성·검증된 트리만** 적용되고, 실패하면 구버전과 ``VERSION`` 이 그대로
    남아 다음 실행에 다시 시도할 수 있다.

    ``progress(done, total, phase)`` 가 주어지면 다운로드/압축해제/준비/적용 단계의 진행을
    보고한다(로딩바가 0 에서 멈추지 않도록).  total<=0 이면 진행량 미상(busy) 의미.

    ``dev`` 는 개발자 모드에서 고른 대상이라는 표식으로, VERSION 에 함께 남는다.
    이때는 배포용 zip 대신 파일을 하나씩 받아 **배포분 + ``dev/``** 를 적용한다
    (``_download_full_tree``·``_dev_wanted``)."""
    import shutil
    import tempfile

    global _last_error, _deps_changed, _deps_blocked
    _deps_changed = False
    _deps_blocked = False
    staging: Optional[Path] = None

    def _emit(done, total, phase):
        if progress:
            try:
                progress(int(done), int(total), str(phase))
            except Exception:
                pass

    # 확인한 커밋 그대로 받는다(받는 사이 새 커밋이 올라와도 VERSION 과 내용이 어긋나지 않는다).
    pinned = (not dev) and re.fullmatch(r"[0-9a-f]{40}", target_sha or "") is not None
    branch_url = _ZIP.format(repo=repo, branch=branch)
    url = (_API_TREE.format(repo=repo, sha=target_sha) if dev
           else _ZIP_SHA.format(repo=repo, sha=target_sha) if pinned else branch_url)
    tmpd = Path(tempfile.mkdtemp(prefix="aoi_update_"))
    try:
        if dev:
            src_root = _download_full_tree(repo, target_sha, tmpd, timeout, _emit)
        else:
            try:
                src_root = _download_zip(url, tmpd, timeout, _emit)
            except Exception as exc:
                if not pinned:
                    raise
                # 커밋 zip 이 막혔으면(사내망 등) 브랜치 zip 으로 — 내용이 더 새로울 수는 있어도
                # VERSION 은 확인한 SHA 라 다음 확인 때 다시 맞춰진다.
                _LOG.warning("커밋 zip 받기 실패(%s) — 브랜치 zip 으로 다시 시도", exc)
                url = branch_url
                # 새 하위 폴더에 푼다 — 같은 자리면 반쯤 풀린 커밋 zip 폴더가 남아 최상위 폴더가 둘이 되고
                # `_download_zip` 이 그 불완전한 쪽을 고를 수 있었다.
                retry = tmpd / "retry"
                retry.mkdir()
                src_root = _download_zip(url, retry, timeout, _emit)
            if src_root is None:
                return False
        app_root = _app_root()
        if not (src_root / "aoi_verification").exists():
            return False

        # 의존성 변경은 적용 **전에** 비교한다(자동 재설치는 안 함 — UI 가 안내).
        _deps_changed = _apply_requirements(src_root, app_root)

        # 3) 준비 — 새 트리를 통째로 만들고(삭제 전파·__pycache__ 정리가 여기서 공짜),
        #    VERSION 도 **스테이징 트리에** 써서 적용이 성공해야만 유효해지게 한다.
        install_root = _install_root()
        target = _staging_dir(install_root, app_root)
        if install_root is not None:
            # 지난번 실패가 남긴 트리 — 옆으로 옮겨 치운다.  못 옮기면 예외이고, 이때
            # staging 은 아직 None 이라 finally 가 그 자리를 반쯤 지우지 않는다.
            trash = _move_aside(target, _emit)
            if trash is not None:
                shutil.rmtree(trash, ignore_errors=True)
        else:
            shutil.rmtree(target, ignore_errors=True)
        staging = target
        _stage_tree(src_root, staging, _emit, full=dev)
        _write_version_to(staging, target_sha, branch, repo, dev)

        # 4) 검증 — 여기를 통과해야만 적용한다.
        reason = _verify_staged(staging)
        if reason:
            _last_error = i18n.KO.UPDATE_ERR_VERIFY_FMT.format(reason=reason)
            return False

        # 5) 적용
        if install_root is not None:                 # exe 모드 — 교체는 런처에 위임
            # 패키지가 바뀌었으면 먼저 설치한다 — 성공해야 코드를 적용한다.
            if not _ensure_deps(install_root, staging, _emit):
                _deps_blocked = True     # UI 가 '새 배포본을 받으라' 고 안내한다
                return False
            pending = _pending_dir(install_root)
            _promote_pending(staging, pending, _emit)    # ★ 이 rename 이 '준비 완료' 신호
            staging = None                           # finally 가 지우지 않도록
        else:                                        # 포터블/온라인 — 제자리 적용
            _promote_in_place(staging, app_root, _emit)
            _write_version(target_sha, branch, repo, dev)
        _emit(1, 1, i18n.KO.UPDATE_PHASE_DONE)
        return True
    except PermissionError as exc:
        # 내 PC 의 파일이 잠긴 것이다(보안 검사 등) — GitHub 탓으로 보이지 않게
        # 호스트 없는 전용 문구로 알린다(예전 문구: "PermissionError — api.github.com …").
        _LOG.warning("업데이트 파일 잠김: %s", exc)
        _last_error = i18n.KO.UPDATE_ERR_LOCKED_FMT.format(error=exc)
        return False
    except Exception as exc:
        _last_error = _describe_err(exc, url)
        return False
    finally:
        shutil.rmtree(tmpd, ignore_errors=True)
        if staging is not None:      # 남아 있으면 = 실패했다는 뜻 → 흔적 없이 정리
            shutil.rmtree(staging, ignore_errors=True)


def _file_text(path: Path) -> Optional[str]:
    try:
        return path.read_text(encoding="utf-8")
    except Exception:
        return None


def _apply_requirements(src_root: Path, app_root: Path) -> bool:
    """새 requirements.txt 가 **기존과 다른지** 판단(복사는 호출부에서 수행).

    기존 파일이 없으면(이 기능 도입 후 첫 업데이트) '바뀜'으로 오인해 불필요하게
    안내하지 않도록 False 를 돌려준다(둘 다 있고 내용이 다를 때만 True)."""
    new = _file_text(src_root / "requirements.txt")
    if new is None:
        return False
    old = _file_text(app_root / "requirements.txt")
    if old is None:
        return False
    return old.strip() != new.strip()
