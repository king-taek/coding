"""화면이 넘어가는 동안 옛 화면 덮개가 걷혀도 단계 줄은 새 단계를 가리킨다.

쌍이 많으면(실측 128쌍) 매칭 화면 덮개가 매치 검토로 넘어가는 0.3초 안에 걷히고, 그때 단계 줄을
'지금 화면'(아직 매칭)으로 되돌려 매치 검토 내내 '매칭' 에 멈춰 있었다.
"""
from __future__ import annotations

import os

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
pytest.importorskip("PyQt6.QtWidgets")

from PyQt6.QtCore import QEventLoop, QTimer                         # noqa: E402

from aoi_verification.app.ui import main_window as mw               # noqa: E402
from aoi_verification.app.ui import motion                          # noqa: E402


def _spin(ms: int) -> None:
    loop = QEventLoop()
    QTimer.singleShot(ms, loop.quit)
    loop.exec()


@pytest.mark.parametrize("wait", [0, motion.DUR_RAIL_HANDOFF + 40])   # 넘어가기 전 · 미끄러지는 중
def test_rail_stays_on_new_step_when_old_overlay_closes(styled_qapp, monkeypatch, wait):
    monkeypatch.setattr(motion, "enabled", lambda: True)
    monkeypatch.setattr(mw.MainWindow, "_start_backend_import_async", lambda self: None)
    monkeypatch.setattr(mw.MainWindow, "_run_startup_popups", lambda self, *a, **k: None, raising=False)
    win = mw.MainWindow()
    if win._match_page is None:
        win._build_remaining_pages()
    win.resize(1280, 800)
    win.show()
    match, review = win._match_page, win._match_review_page
    win._show_page(match, animate=False)
    match._loading.active_changed.emit(True)
    win._show_page(review)
    _spin(wait)
    assert win._stack.currentWidget() is match          # 아직 옛 화면 위다
    match._loading.active_changed.emit(False)
    assert win._rail._index == win._rail_index(review)
    _spin(900)
    assert win._stack.currentWidget() is review
    assert win._rail._index == win._rail_index(review)
    # 새 화면 덮개는 그대로 잠그고 풀어 준다(L13).
    review._loading.active_changed.emit(True)
    assert not win._rail._navigable
    review._loading.active_changed.emit(False)
    assert tuple(win._rail._navigable) == tuple(win._rail_routes(win._rail_index(review)))
    win.close()
