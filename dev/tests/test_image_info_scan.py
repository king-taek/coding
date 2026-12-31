"""단일 사진 정보 창의 Scan image 칸 — 헤드리스 검증.

지키는 계약(사용자 결정):
- Scan 이 있을 때만 Color 아래에 칸이 생긴다.  없으면 칸도 문구도 없다.
- 판정되면 자리를 먼저 잡고 '불러오는 중', 그다음 그림.
- 사진을 바꾸면 이전 사진의 늦은 결과가 새 사진 아래에 붙지 않는다(세대 번호).
- 창 크기를 바꿔도 Scan 을 다시 읽지 않는다(메모리의 Crop 만 재스케일).
- 누르면 전체 Scan 을 기존 전체화면 뷰어로, 잘라낸 범위를 덧그려 연다.
"""
from __future__ import annotations

import os
import time

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest

pytest.importorskip("PyQt6.QtWidgets")
pytest.importorskip("PIL")

from PIL import Image                                         # noqa: E402
from PyQt6.QtGui import QImage                                # noqa: E402
from PyQt6.QtWidgets import QApplication                      # noqa: E402

from aoi_verification.app import i18n                         # noqa: E402
from aoi_verification.app.coords import scan_image            # noqa: E402
from aoi_verification.app.ui.widgets import image_info_dialog as iid  # noqa: E402
from aoi_verification.app.ui.widgets.zoom_window import FullscreenViewer  # noqa: E402


@pytest.fixture(autouse=True)
def _fresh():
    scan_image.clear_caches()
    yield
    scan_image.clear_caches()


def _wafer(tmp_path, name="W", *, manifest=True):
    folder = tmp_path / name
    folder.mkdir()
    color = folder / "1000.2000.c.1.jpeg"
    Image.new("RGB", (138, 104), (60, 90, 60)).save(color)
    Image.new("L", (320, 100), 90).save(folder / "-1.2.t.jpeg")
    (folder / "Params_WaferInfo.ini").write_text(
        "[I]\nRefPixelSizeX=1.0\nRefPixelSizeY=1.0\n")
    if manifest:
        (folder / scan_image.SCAN_LIST_NAME).write_text(
            "Version=1\n-1.2.t.jpeg,1000,2000\n")
    return color


def _wait(pred, ms=5000):
    end = time.monotonic() + ms / 1000
    while time.monotonic() < end:
        QApplication.processEvents()
        if pred():
            return True
        time.sleep(0.01)
    return False


def _idle():
    assert _wait(lambda: not iid._LIVE_SCAN_LOADS)


def test_scan_shown_under_color_when_found(qapp, isolated_cache, tmp_path):
    dlg = iid.ImageInfoDialog(image_path=str(_wafer(tmp_path)))
    dlg.resize(1100, 760)
    dlg.show()
    assert _wait(lambda: dlg._scan_crop is not None)
    assert not dlg.scan_view.isHidden() and not dlg.scan_title.isHidden()
    assert dlg.scan_title.text() == i18n.KO.SCAN_IMAGE_TITLE
    assert not dlg.scan_view.pixmap().isNull()
    assert dlg._scan_box == (10, -100, 300, 300)      # 결함이 Scan 중앙, 범위가 위아래로 넘침
    assert dlg.scan_view.width() <= dlg.preview.width()
    dlg.close()
    _idle()


def test_no_scan_means_no_box_at_all(qapp, isolated_cache, tmp_path):
    dlg = iid.ImageInfoDialog(image_path=str(_wafer(tmp_path, manifest=False)))
    dlg.show()
    _idle()
    assert dlg.scan_view.isHidden() and dlg.scan_title.isHidden()
    dlg.close()


def test_loading_state_reserves_the_box(qapp, isolated_cache):
    dlg = iid.ImageInfoDialog()
    dlg._on_scan_found(dlg._scan_gen)
    assert not dlg.scan_view.isHidden()
    assert dlg.scan_view.text().startswith(i18n.KO.SCAN_IMAGE_LOADING)
    # 가벼운 점 애니메이션 — 타이머가 돌고, 한 칸 넘기면 점만 바뀐다.
    assert dlg._scan_dots.isActive()
    before = dlg.scan_view.text()
    dlg._tick_scan_dots()
    after = dlg.scan_view.text()
    assert after != before and after.startswith(i18n.KO.SCAN_IMAGE_LOADING)
    # 결과가 오면 애니메이션은 멈춘다.
    dlg._on_scan_done(dlg._scan_gen, scan_image.NO_CANDIDATE, None, None, None, "")
    assert not dlg._scan_dots.isActive() and dlg.scan_view.isHidden()


def test_stale_result_is_ignored(qapp, isolated_cache):
    dlg = iid.ImageInfoDialog()
    dlg._scan_gen = 5
    img = QImage(10, 10, QImage.Format.Format_Grayscale8)
    dlg._on_scan_done(4, scan_image.OK, img, img, (0, 0, 10, 10), "x.t.jpeg")
    dlg._on_scan_found(4)
    assert dlg._scan_crop is None and dlg.scan_view.isHidden()


def test_switching_photo_clears_previous_scan(qapp, isolated_cache, tmp_path):
    with_scan = _wafer(tmp_path, "A")
    without = _wafer(tmp_path, "B", manifest=False)
    dlg = iid.ImageInfoDialog(image_path=str(with_scan))
    dlg.show()
    assert _wait(lambda: dlg._scan_crop is not None)
    dlg.show_image(without)
    assert dlg._scan_crop is None and dlg.scan_view.isHidden()   # 즉시 치운다
    _idle()
    assert dlg.scan_view.isHidden()
    dlg.close()


def test_resize_does_not_reread_scan(qapp, isolated_cache, tmp_path, monkeypatch):
    dlg = iid.ImageInfoDialog(image_path=str(_wafer(tmp_path)))
    dlg.show()
    assert _wait(lambda: dlg._scan_crop is not None)
    _idle()
    calls = []
    monkeypatch.setattr(scan_image, "resolve", lambda *a, **k: calls.append(a))
    monkeypatch.setattr(scan_image, "load_crop", lambda *a, **k: calls.append(a))
    for w in (700, 1300, 900):
        dlg.resize(w, 700)
        QApplication.processEvents()
    assert calls == [] and not dlg.scan_view.pixmap().isNull()
    dlg.close()


def test_closing_before_result_is_safe(qapp, isolated_cache, tmp_path):
    dlg = iid.ImageInfoDialog(image_path=str(_wafer(tmp_path)))
    dlg.close()
    dlg.deleteLater()
    QApplication.processEvents()
    _idle()                       # 늦은 결과가 지워진 위젯에 닿아도 예외 없이 끝난다


def test_unreadable_scan_shows_message(qapp, isolated_cache):
    dlg = iid.ImageInfoDialog()
    dlg._on_scan_done(dlg._scan_gen, scan_image.UNREADABLE, None, None, None, "")
    assert dlg.scan_view.text() == i18n.KO.SCAN_IMAGE_UNREADABLE


def test_click_opens_full_scan_with_overlay(qapp, isolated_cache, tmp_path, monkeypatch):
    dlg = iid.ImageInfoDialog(image_path=str(_wafer(tmp_path)))
    dlg.show()
    assert _wait(lambda: dlg._scan_full is not None)
    opened = []
    monkeypatch.setattr(iid.sheets, "run", lambda w, **k: opened.append(w))
    dlg.scan_view.clicked.emit()
    (viewer,) = opened
    assert isinstance(viewer, FullscreenViewer)
    assert viewer._overlay == dlg._scan_box
    assert viewer._others == ()        # 이 폴더엔 Defect 좌표 INI 가 없다 — defects_in 이 안 되면 박스 하나(오늘과 같다)
    assert viewer._pix.width() == 320 and viewer._loader is None   # 원본 그대로, 재로딩 없음
    viewer.resize(800, 500)
    viewer.show()
    QApplication.processEvents()
    assert not viewer._label.pixmap().isNull()
    viewer.close()
    dlg.close()
    _idle()


def test_click_on_color_preview_opens_full_viewer(qapp, isolated_cache, tmp_path, monkeypatch):
    """Color 미리보기도 Scan 칸처럼 누르면 크게 보기(전체화면 뷰어)가 열린다."""
    from PyQt6.QtCore import Qt
    color = _wafer(tmp_path, manifest=False)
    dlg = iid.ImageInfoDialog(image_path=str(color))
    dlg.show()
    QApplication.processEvents()
    assert dlg.preview.cursor().shape() == Qt.CursorShape.PointingHandCursor
    opened = []
    monkeypatch.setattr(iid.sheets, "run", lambda w, **k: opened.append(w))
    dlg.preview.clicked.emit()
    (viewer,) = opened
    assert isinstance(viewer, FullscreenViewer) and viewer._path == color
    assert viewer._overlay is None
    viewer.close()
    dlg.close()
    _idle()


def test_click_on_empty_color_preview_does_nothing(qapp, isolated_cache, monkeypatch):
    dlg = iid.ImageInfoDialog()
    opened = []
    monkeypatch.setattr(iid.sheets, "run", lambda w, **k: opened.append(w))
    dlg.preview.clicked.emit()
    assert opened == []


def test_pil_to_qimage_keeps_pixels(qapp):
    im = Image.new("L", (3, 2))
    im.putdata([0, 50, 100, 150, 200, 250])
    q = iid.pil_to_qimage(im)
    assert (q.width(), q.height()) == (3, 2)
    assert q.pixelColor(2, 1).red() == 250


def test_info_shows_before_scan_finishes(qapp, isolated_cache, tmp_path,
                                         monkeypatch):
    """사진을 놓으면 로딩 덮개가 뜨고, **정보가 오면 바로** 걷힌다 — Scan 원본을
    기다리지 않는다.  Scan 은 자기 칸에서 '불러오는 중' 으로 따로 기다린다(사용자 요청)."""
    import threading
    monkeypatch.setattr(iid, "_async_info", lambda: True)
    gate = threading.Event()
    real_load_crop = scan_image.load_crop

    def slow_load_crop(m):
        gate.wait(10)
        return real_load_crop(m)
    monkeypatch.setattr(scan_image, "load_crop", slow_load_crop)

    dlg = iid.ImageInfoDialog()
    dlg.resize(1100, 760)
    dlg.show()
    dlg.show_image(_wafer(tmp_path))
    assert dlg._loading.isVisible()
    # Scan 은 아직 막혀 있는데 덮개는 걷히고 표가 채워진다.
    assert _wait(lambda: not dlg._loading.isVisible(), 8000)
    assert dlg._groups and dlg._scan_crop is None
    assert _wait(lambda: dlg.scan_view.text().startswith(
        i18n.KO.SCAN_IMAGE_LOADING))
    assert dlg._scan_dots.isActive()
    gate.set()
    assert _wait(lambda: dlg._scan_crop is not None)
    assert not dlg._scan_dots.isActive()
    dlg.close()
    _idle()


def test_stale_info_result_is_ignored(qapp, isolated_cache):
    dlg = iid.ImageInfoDialog()
    dlg._info_gen = 3
    dlg._on_info_done(2, ["stale"])
    assert dlg._groups == []


def test_scan_gets_about_half_the_column_height(qapp, isolated_cache, tmp_path):
    """Color 가 열 높이를 다 먹어 Scan 이 쪼그라들던 문제 — 둘이 세로를 나눠 쓴다."""
    dlg = iid.ImageInfoDialog(image_path=str(_wafer(tmp_path)))
    dlg.resize(1100, 760)
    dlg.show()
    assert _wait(lambda: dlg._scan_crop is not None)
    _wait(lambda: False, 300)
    assert dlg.scan_view.height() >= dlg.preview.height() * 0.8
    dlg.close()
    _idle()


# ------------------------------------------------------------------ GL 보기 버튼
# 컬러를 흑백으로 바꿔 보는 GL 은 쓸모가 없다(사용자 지시 2026-11-23).  GL 뷰어는 컬러 결함
# 사진이면 Scan 으로 갈아타므로, 버튼은 '회색 사진' 이거나 'Scan 을 찾은 컬러 사진' 일 때만 켠다.
def test_gl_button_on_for_color_with_scan(qapp, isolated_cache, tmp_path):
    dlg = iid.ImageInfoDialog(image_path=str(_wafer(tmp_path)))
    assert _wait(lambda: dlg._scan_crop is not None)
    _idle()
    assert dlg.gl_btn.isEnabled()
    dlg.close()


def test_gl_button_off_for_color_without_scan(qapp, isolated_cache, tmp_path):
    dlg = iid.ImageInfoDialog(image_path=str(_wafer(tmp_path, manifest=False)))
    _idle()
    assert not dlg.gl_btn.isEnabled()
    dlg.close()


def test_gl_button_on_for_gray_photo(qapp, isolated_cache, tmp_path):
    p = tmp_path / "g.png"
    Image.new("L", (40, 30), 90).save(p)
    dlg = iid.ImageInfoDialog(image_path=str(p))
    _idle()
    assert dlg.gl_btn.isEnabled()
    # 회색을 RGB 로 저장한 사진(R=G=B)도 회색이다 — 뷰어 판정(`loader.load_image`)과 같다.
    q = tmp_path / "g_rgb.png"
    Image.new("RGB", (40, 30), (90, 90, 90)).save(q)
    dlg.show_image(q)
    _idle()
    assert dlg.gl_btn.isEnabled()
    dlg.close()


def test_gl_button_off_for_unreadable_photo(qapp, isolated_cache, tmp_path):
    p = tmp_path / "bad.png"
    p.write_bytes(b"\x89PNG")
    dlg = iid.ImageInfoDialog(image_path=str(p))
    _idle()
    assert not dlg.gl_btn.isEnabled()
    dlg.close()


def test_gl_button_turns_off_when_switching_to_color_without_scan(qapp, isolated_cache, tmp_path):
    dlg = iid.ImageInfoDialog(image_path=str(_wafer(tmp_path, "A")))
    _idle()
    assert dlg.gl_btn.isEnabled()
    dlg.show_image(_wafer(tmp_path, "B", manifest=False))
    assert not dlg.gl_btn.isEnabled()                          # 판정 전에는 꺼 둔다
    _idle()
    assert not dlg.gl_btn.isEnabled()
    dlg.close()


def test_buttons_stay_inside_when_the_app_window_shrinks(styled_qapp, isolated_cache, tmp_path):
    """왼쪽 메뉴의 Defect 정보 화면 — 창을 줄이면 사진 칸이 줄고 아래 버튼은 창 안에 남는다.

    사진 칸이 지금 크기로 고정돼 화면의 최소 높이가 되는 바람에 화면이 안 줄어 버튼이 창 밖으로 나갔다."""
    from aoi_verification.app.ui.pages.setup_page import SetupPage
    page = SetupPage()
    page.resize(1400, 840)
    page.show()
    page.show_page("image_info")
    dlg = page.tool_dialog("image_info")
    holder = page._tool_pages["image_info"]
    color = _wafer(tmp_path)
    more = color.with_name("1010.2000.c.2.jpeg")
    Image.new("RGB", (138, 104), (60, 90, 60)).save(more)
    try:
        dlg.open_many([str(color), str(more)])
        assert _wait(lambda: dlg._scan_crop is not None and dlg.strip_bar.isVisible())
        seen = []
        for w, h in ((1400, 840), (1280, 740), (1100, 620), (800, 580), (1400, 840)):
            page.resize(w, h)
            assert _wait(lambda: dlg.height() == holder.viewport().height()), (w, h, dlg.height())
            _wait(lambda: False, 60)                  # 줄어든 자리에 사진을 다시 맞춘다
            bottom = dlg._float.geometry().bottom()
            assert bottom < dlg.strip_bar.y() <= dlg.height(), (w, h)
            assert dlg._scan_pane.geometry().bottom() <= dlg.strip_bar.y(), "사진이 띠와 겹친다"
            seen.append(dlg.preview.height() + dlg.scan_view.height())
        assert seen[0] > seen[2] and seen[4] == seen[0], "줄였다 늘리면 사진도 처음 크기로 돌아온다"
    finally:
        page.close()
        _idle()
