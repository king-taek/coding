"""앱 공통 메뉴 틀 — 우클릭 · 버튼 메뉴가 모두 같은 둥근 판 · 넉넉한 줄 · 테마 색으로 뜬다.

현택님 2026-12-17 결정(타임머신 3차 9번 'B안, 앱 전체'): 메뉴를 만드는 곳은 ``QMenu(…)`` 대신
:func:`make` 를 부른다.  운영체제 테두리 · 그림자를 빼고 바탕을 비워 둬야 스타일시트의 둥근 모서리가
보인다(``style.qss`` 의 ``QMenu[role="appMenu"]``).  회귀 가드: ``test_app_menus``.
"""
from __future__ import annotations

from PyQt6.QtCore import Qt
from PyQt6.QtWidgets import QMenu, QWidget


def make(owner: QWidget) -> QMenu:
    """테마 메뉴 하나 — 항목은 부른 쪽이 넣는다."""
    menu = QMenu(owner)
    menu.setWindowFlags(menu.windowFlags() | Qt.WindowType.FramelessWindowHint
                        | Qt.WindowType.NoDropShadowWindowHint)
    menu.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
    menu.setProperty("role", "appMenu")
    return menu
