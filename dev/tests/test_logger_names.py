"""앱 로그는 전부 ``"aoi"`` 아래 이름을 쓴다 — 그래야 ``app.log`` 에 남는다.

`main.py` 는 ``"aoi"`` 로거에만 파일 핸들러를 붙이고 ``propagate=False`` 로 둔다.  모듈 경로 이름
(``getLogger(__name__)`` → ``aoi_verification.app.…``)은 그 아래가 아니라서 **파일에 남지 않았다** —
업데이트 실패 기록(`utils/updater`)이 통째로 빠져 있었다(배포본 pythonw 는 화면 출력도 없다).
"""
from __future__ import annotations

import re
from pathlib import Path

_APP = Path(__file__).resolve().parents[2] / "aoi_verification" / "app"
_CALL = re.compile(r"getLogger\(\s*([^)]*)\)")


def test_pattern_catches_module_name_loggers():
    assert _CALL.search('_LOG = logging.getLogger(__name__)').group(1) == "__name__"
    assert _CALL.search('logging.getLogger("aoi.coords")').group(1) == '"aoi.coords"'


def test_every_app_logger_is_under_aoi():
    bad = []
    for p in sorted(_APP.rglob("*.py")):
        for i, line in enumerate(p.read_text(encoding="utf-8").splitlines(), 1):
            if line.lstrip().startswith("#"):
                continue
            for m in _CALL.finditer(line):
                arg = m.group(1).strip()
                if not re.fullmatch(r"""["']aoi(\.[\w.]+)?["']""", arg):
                    bad.append(f"{p.relative_to(_APP)}:{i}: getLogger({arg})")
    assert not bad, "app.log 에 남지 않는 로거 — 'aoi.<영역>' 이름을 쓰세요:\n" + "\n".join(bad)
