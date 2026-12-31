"""화면(페이지) 덮개가 뜨면 단계 줄 · 맨 아래 줄도 페이지와 같은 막을 쓴다(사용자 지적 2026-12-30).

덮개는 페이지의 자식이라 페이지만 덮는다 — 매칭 · 매치 검토 · 결과 화면의 로딩 중에 이 두 줄만 또렷하게 남아 있었다.
"""
from __future__ import annotations

import os

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
pytest.importorskip("PyQt6.QtWidgets")

from PyQt6.QtCore import QEventLoop, Qt, QTimer                     # noqa: E402

from aoi_verification.app.ui import main_window as mw               # noqa: E402


def _spin(ms: int) -> None:
    loop = QEventLoop()
    QTimer.singleShot(ms, loop.quit)
    loop.exec()


@pytest.fixture
def win(styled_qapp, monkeypatch):
    monkeypatch.setattr(mw.MainWindow, "_start_backend_import_async", lambda self: None)
    monkeypatch.setattr(mw.MainWindow, "_run_startup_popups", lambda self, *a, **k: None, raising=False)
    w = mw.MainWindow()
    if w._match_page is None:
        w._build_remaining_pages()
    w.resize(1280, 800)
    w.show()
    yield w
    w.close()


def _bands(w) -> list:
    """단계 줄 · 맨 아래 줄 · 페이지의 빈 자리에 칠해진 색."""
    img = w.grab().toImage()
    out = []
    for host in (w._rail, w._status_bar):
        g = host.geometry()
        out.append(img.pixelColor(g.right() - 300, g.center().y()).lightness())
    return out


@pytest.mark.parametrize("page", ["_match_page", "_match_review_page", "_result_page"])
def test_frame_rows_dim_and_come_back_with_the_page(win, page):
    p = getattr(win, page)
    win._show_page(p, animate=False)
    _spin(50)
    before = _bands(win)
    p._loading.show_overlay("작업 중")
    p._loading.set_progress(1, 2)
    _spin(p._loading.RISE_IN_MS + 100)
    assert all(b - d > 20 for b, d in zip(before, _bands(win))), (before, _bands(win))
    win.resize(1400, 860)
    _spin(30)
    assert [v.size() for v in win._frame_veils] == [win._rail.size(), win._status_bar.size()]
    win.resize(1280, 800)
    p._loading.hide_overlay()
    _spin(700)
    assert _bands(win) == before and not any(v.isVisible() for v in win._frame_veils)


def test_frame_rows_clear_when_the_page_leaves_while_loading(win):
    """덮개가 뜬 채 다른 화면으로 가면(중지 등) 두 줄에 막이 남지 않는다."""
    ov = win._match_page._loading
    win._show_page(win._match_page, animate=False)
    ov.show_overlay("작업 중")
    ov.set_progress(1, 2)
    _spin(ov.RISE_IN_MS + 100)
    assert all(v.isVisible() for v in win._frame_veils)
    win._show_page(win._select_page, animate=False)
    _spin(50)
    assert not any(v.isVisible() for v in win._frame_veils)


def test_frame_veil_does_not_take_clicks(win):
    assert all(v.testAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents) for v in win._frame_veils)
