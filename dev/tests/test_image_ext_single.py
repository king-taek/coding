"""사진 확장자는 `config` 한 곳에서 출발한다(C9).

앱 사진 목록은 `config.AppConfig.image_extensions`, 일부 도구가 더 받는 TIFF 는 `config.TIFF_EXTENSIONS`,
GL 의 RAW 는 `gl.loader.RAW_EXTS`.  예전엔 같은 목록이 다섯 곳에 따로 있었다.
"""
from __future__ import annotations

from pathlib import Path

_APP = Path(__file__).resolve().parents[2] / "aoi_verification" / "app"
# 확장자 → 그 글자를 적어도 되는 파일(나머지는 위 상수를 쓴다).
_OWNER = {'".bmp"': {"config.py"}, '".raw"': {"gl/loader.py"},
          '".tif"': {"config.py", "ui/drop_paths.py"}}   # drop_paths: '폴더가 아닌 파일' 이름 목록(뜻이 다르다)


def test_extension_literals_live_in_one_place():
    bad = []
    for p in sorted(_APP.rglob("*.py")):
        rel = p.relative_to(_APP).as_posix()
        code = "\n".join(line.split("#", 1)[0] for line in p.read_text(encoding="utf-8").splitlines())
        for lit, owners in _OWNER.items():
            if lit in code and rel not in owners:
                bad.append(f"{rel}: {lit}")
    assert not bad, "사진 확장자를 따로 적었다 — config / gl.loader 상수를 쓰세요: " + ", ".join(bad)


def test_gl_lists_are_built_from_config():
    import pytest
    pytest.importorskip("PyQt6.QtWidgets")
    from aoi_verification.app.config import CONFIG, TIFF_EXTENSIONS
    from aoi_verification.app.gl import loader
    from aoi_verification.app.ui.widgets import gl_viewer_dialog as G
    assert G._view_exts() == set(CONFIG.image_extensions) | set(TIFF_EXTENSIONS) | set(loader.RAW_EXTS)
    assert G._cmp_exts() == G._view_exts() - set(loader.RAW_EXTS)     # 비교(B)는 RAW 크기를 묻지 않는다
