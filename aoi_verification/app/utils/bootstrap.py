"""의존성 설치 확인 — 설치 표식 · pip 명령 · 번들 파이썬 고르기.

``main.py`` 의 첫 실행(``ensure_deps``), 자동 업데이트(``updater``), 빌드
(``scripts/build.py`` · ``portable_build.py``)가 함께 쓴다.  실제 프로세스 실행은 주입으로
분리해 헤드리스 테스트가 가능하다.
"""

from __future__ import annotations

from pathlib import Path
from typing import Callable, List, Optional

# ★ 콘솔에 찍히는 문구는 사용자가 읽는다 → i18n 에만 둔다.  ko.py 는 표준 라이브러리조차
#   import 하지 않는 순수 상수 모듈이라, **의존성 설치 전에 도는 이 모듈에서도 안전**하다.
from .. import i18n


_MARKER = ".deps_installed"               # 의존성 설치 완료 표식(버전별)

# python-build-standalone 의 'install_only' Windows x86_64 (자체 포함 CPython).
# ★ 여기가 **단 하나의 출처**다 — 빌드(`scripts/build.py`)가 이 값을 가져다 쓴다.
#   두 곳에 적으면 한쪽만 고쳐져 어긋난다.
#   404 가 나면 https://github.com/astral-sh/python-build-standalone/releases 에서
#   최신 install_only Windows x86_64 .tar.gz 링크로 교체한다.
PY_STANDALONE_URL = (
    "https://github.com/astral-sh/python-build-standalone/releases/download/"
    "20250115/cpython-3.11.11+20250115-x86_64-pc-windows-msvc-install_only.tar.gz"
)


# ---------------------------------------------------------------------------
# 순수 로직 (테스트 대상) — 부수효과 없음
# ---------------------------------------------------------------------------


def deps_marker(root: Path) -> Path:
    return Path(root) / _MARKER


def deps_installed(root: Path, req_text: Optional[str]) -> bool:
    """이 requirements 내용에 대해 의존성 설치가 끝났는지(표식 파일 내용으로 비교).

    requirements.txt 가 바뀌면 표식이 달라져 재설치가 필요하다고 본다.  ``req_text``
    가 None(파일 없음)이면 비교 불가 → 표식 존재만으로 판단."""
    mk = deps_marker(root)
    if not mk.exists():
        return False
    if req_text is None:
        return True
    try:
        return mk.read_text(encoding="utf-8").strip() == _req_fingerprint(req_text)
    except Exception:
        return False


def req_lines(req_text: Optional[str]) -> List[str]:
    """requirements 에서 **실제 요구사항 줄만** 뽑는다(주석·빈 줄 제거).

    주석이나 빈 줄만 바뀐 것을 '의존성이 바뀌었다'고 오인하면, exe 배포에서는 업데이트가
    통째로 막히고(설치 불가 판정) 온라인 배포에서는 불필요한 재설치가 돈다."""
    out: List[str] = []
    for line in (req_text or "").splitlines():
        s = line.split("#", 1)[0].strip()
        if s:
            out.append(s)
    return out


def _req_fingerprint(req_text: str) -> str:
    import hashlib
    norm = "\n".join(req_lines(req_text))
    return hashlib.sha1(norm.encode("utf-8")).hexdigest()


def write_deps_marker(root: Path, req_text: Optional[str]) -> None:
    try:
        deps_marker(root).write_text(
            _req_fingerprint(req_text) if req_text else "installed", encoding="utf-8")
    except Exception:
        pass


def pip_install_cmd(python_exe: str, req_file: Path,
                    upgrade: bool = False) -> List[str]:
    """requirements.txt 를 설치하는 pip 명령(리스트).  회사 SSL 프록시 대비 truststore 는
    앱 런타임에서 처리하므로 여기선 표준 pip 만 쓴다.

    기본값 ``upgrade=False`` 는 **빠진 것만 채운다**.  requirements 가 전부 ``>=`` 라
    ``--upgrade`` 를 주면 이미 잘 돌던 무거운 패키지(PyQt6·openvino 등)까지 최신으로
    끌어올려(대용량 + 회귀 위험) 버린다 — 첫 설치든 변경 후 재설치든 마찬가지다(CLAUDE.md).
    ``upgrade=True`` 는 명시적으로 줄 때만 쓴다."""
    cmd = [str(python_exe), "-m", "pip", "install"]
    if upgrade:
        cmd.append("--upgrade")
    return cmd + ["-r", str(req_file)]


def ensure_deps(root: Path, python_exe: str, req_file: Path,
                run: Callable[[List[str]], int],
                log: Callable[[str], None] = lambda _m: None) -> bool:
    """설치 폴더의 의존성이 준비돼 있는지 확인하고, 아니면 pip 로 설치한다.  True=사용 가능.

    **lite 배포**(``build.py exe-lite``)의 첫 실행이 여기로 온다 — 빌드가 라이브러리를
    일부러 넣지 않고 표식(``.deps_installed``)도 남기지 않으므로, 표식이 없다는 사실이
    곧 '아직 설치 안 됨' 신호다.

    ``upgrade=False`` — **빠진 것만 채운다**.  requirements 가 전부 ``>=`` 라
    ``--upgrade`` 를 주면 잘 돌던 무거운 패키지까지 최신으로 끌어올린다(CLAUDE.md 규칙).

    ★ 설치가 실패하면 표식을 **쓰지 않는다**.  거짓 표식이 남으면 다음 실행이 '설치됐다'
      고 판단해 영원히 재시도하지 않고, 사용자는 ImportError 만 보게 된다."""
    req_file = Path(req_file)
    if not req_file.is_file():
        return True                     # 비교할 목록이 없으면 판단하지 않는다
    try:
        req_text = req_file.read_text(encoding="utf-8")
    except OSError:
        return True
    if deps_installed(root, req_text):
        return True

    log(i18n.KO.BOOT_DEPS_INSTALLING)
    if run(pip_install_cmd(python_exe, req_file, upgrade=False)) != 0:
        log(i18n.KO.BOOT_DEPS_FAILED)
        return False
    write_deps_marker(root, req_text)
    log(i18n.KO.BOOT_DEPS_DONE)
    return True


def target_python(root: Path, *, frozen: bool, sys_executable: str) -> str:
    """앱을 실행할 파이썬 인터프리터 경로.

    - 번들 파이썬이 데이터 폴더에 있으면(``python/python.exe``) 그것을 쓴다.
    - PyInstaller 로 얼린 launcher(frozen) 안에서는 ``sys.executable`` 이 launcher exe
      자신이라 파이썬이 아니다 → 시스템 ``python`` 에 위임(없으면 호출부가 안내).
    - 개발 실행(frozen 아님)에서는 현재 ``sys.executable``(=파이썬) 그대로."""
    root = Path(root)
    for cand in (root / "python" / "python.exe", root / "python" / "bin" / "python3"):
        if cand.exists():
            return str(cand)
    if frozen:
        return "python"            # 시스템 파이썬 위임(설치 안내는 호출부가 처리)
    return sys_executable
