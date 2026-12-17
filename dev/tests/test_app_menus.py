"""앱 공통 메뉴 틀(사용자 고름 2026-12-17 'B안, 앱 전체') — 메뉴는 모두 ``menus.make`` 로 만든다."""
from __future__ import annotations

import re
from pathlib import Path

import pytest

pytest.importorskip("PyQt6.QtWidgets")

_APP = Path(__file__).resolve().parents[2] / "aoi_verification" / "app"


def test_no_screen_builds_a_bare_menu():
    """``QMenu(…)`` 를 직접 만들면 둥근 판 · 테마 줄이 빠진다 — ``menus.make`` 한 곳에서만 만든다."""
    hits = []
    for f in _APP.rglob("*.py"):
        if f.name == "menus.py":
            continue
        if re.search(r"\bQMenu\(", f.read_text(encoding="utf-8")):
            hits.append(f.relative_to(_APP).as_posix())
    assert not hits, f"QMenu 를 직접 만드는 곳: {hits}"


def test_menu_is_frameless_and_styled(styled_qapp):
    from PyQt6.QtCore import Qt
    from PyQt6.QtWidgets import QWidget
    from aoi_verification.app.ui import theme
    from aoi_verification.app.ui.widgets import menus
    w = QWidget()
    m = menus.make(w)
    assert m.property("role") == "appMenu"
    assert m.windowFlags() & Qt.WindowType.FramelessWindowHint
    assert m.testAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
    qss = theme.render_qss((_APP / "ui" / "style.qss").read_text(encoding="utf-8"))
    i = qss.index('QMenu[role="appMenu"] {')
    assert "border-radius" in qss[i:qss.index("}", i)]
    w.deleteLater()


def test_photo_menu_has_icons_and_no_hint(styled_qapp):
    from PyQt6.QtWidgets import QWidget
    from aoi_verification.app import i18n
    from aoi_verification.app.ui.widgets import photo_menu
    w = QWidget()
    menu, acts = photo_menu.build(w, Path("/tmp/a.jpg"))
    assert menu.property("role") == "appMenu"
    assert all(not acts[k].icon().isNull() for k in ("view", "info", "gl"))
    assert acts["view"].text() == i18n.KO.CTX_VIEW_LARGER          # '두 번 누름' 같은 안내는 붙이지 않는다
    w.deleteLater()
