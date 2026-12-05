"""Scan 범위 박스: 굵은 노란 선으로 그려지고, 버튼으로 끄고 켤 수 있다."""
import pytest

pytest.importorskip("PyQt6.QtWidgets")

from PyQt6.QtGui import QColor, QImage

from aoi_verification.app import i18n
from aoi_verification.app.ui import theme
from aoi_verification.app.ui.widgets.zoom_window import FullscreenViewer
from pathlib import Path


def _viewer(styled_qapp, overlay):
    img = QImage(400, 300, QImage.Format.Format_Grayscale8)
    img.fill(QColor(120, 120, 120))
    v = FullscreenViewer(Path("scan.jpg"), image=img, overlay=overlay)
    v.resize(800, 600)
    v.show()
    v._redraw()
    return v


def _count_box_pixels(v):
    im = v._label.pixmap().toImage()
    want = QColor(theme.VIEWER_BOX).rgb()
    return sum(1 for x in range(im.width()) for y in range(im.height())
               if im.pixelColor(x, y).rgb() == want)


def test_box_drawn_and_toggled(styled_qapp):
    v = _viewer(styled_qapp, (100, 100, 100, 100))
    assert v._btn_box.text() == i18n.KO.VIEWER_BOX_OFF
    on = _count_box_pixels(v)
    assert on > 0
    v._btn_box.click()
    assert v._btn_box.text() == i18n.KO.VIEWER_BOX_ON
    assert _count_box_pixels(v) == 0
    v._btn_box.click()
    assert _count_box_pixels(v) == on


def test_no_button_without_overlay(styled_qapp):
    v = _viewer(styled_qapp, None)
    assert v._btn_box is None


def test_copy_is_original_pixels(styled_qapp):
    from PyQt6.QtCore import QPoint
    from PyQt6.QtWidgets import QApplication
    v = _viewer(styled_qapp, (100, 100, 100, 100))
    v._copy_original()
    got = QApplication.clipboard().image()
    assert (got.width(), got.height()) == (400, 300)

    # 화면용 사진이 원본보다 작아도(상한 축소) 크롭은 원본 픽셀 기준이다.
    big = QImage(800, 600, QImage.Format.Format_Grayscale8)
    big.fill(QColor(50, 50, 50))
    v._orig = big
    cw, ch = v._view_size()
    pw, ph = v._pix.width(), v._pix.height()
    sc = v._scale
    x0, y0 = (cw - pw * sc) / 2, (ch - ph * sc) / 2
    v._toggle_crop()
    v._crop_a = QPoint(int(x0 + 20 * sc), int(y0 + 20 * sc))      # 화면용 사진 기준 20..70
    v._crop_b = QPoint(int(x0 + 70 * sc), int(y0 + 70 * sc))
    v._finish_crop()
    got = QApplication.clipboard().image()
    assert abs(got.width() - 100) <= 3 and abs(got.height() - 100) <= 3   # 원본은 2배
    assert not v._crop_mode


def test_copy_before_original_loaded_waits_on_background_decode(styled_qapp, tmp_path):
    """L8 — 원본이 아직일 때 Ctrl+C 는 UI 스레드에서 디코드하지 않고, 힌트로 알린 뒤 도착하면 복사한다."""
    import time
    from PyQt6.QtWidgets import QApplication
    src = QImage(400, 300, QImage.Format.Format_RGB32)
    src.fill(QColor(10, 20, 30))
    path = tmp_path / "big.png"
    assert src.save(str(path))
    QApplication.clipboard().clear()
    v = FullscreenViewer(path)                      # image=None, 헤드리스라 시작 로더는 없다
    v.resize(800, 600)
    v.show()
    v._copy_original()
    assert v._orig is None and v._hint.text() == i18n.KO.VIEWER_ORIG_WAIT
    t0 = time.perf_counter()
    while v._wait_orig is not None and time.perf_counter() - t0 < 10:
        styled_qapp.processEvents()
        time.sleep(0.005)
    assert v._wait_orig is None
    got = QApplication.clipboard().image()
    assert (got.width(), got.height()) == (400, 300)
    # 알림은 따로 뜨는 토스트 — 기다림 문구는 거두고 힌트 줄은 원래 안내로(B5 · R5③).
    assert v._toast.text() == i18n.KO.VIEWER_COPIED_FULL
    assert v._hint.text() == i18n.KO.VIEWER_HINT
    v.close()


def test_viewer_notice_is_a_toast_and_keeps_the_hint(styled_qapp, monkeypatch):
    """B5 · R5③(사용자 결정 2026-12-05): 알림은 공용 토스트 — 힌트 줄을 덮어쓰지 않는다.

    예전엔 1.6초 뒤 힌트로 되돌리는 타이머를 호출마다 새로 걸어, 1초 간격 두 번째 알림이
    0.6초 만에 지워졌다.  `motion.flash_text` 는 타이머 하나를 다시 건다."""
    from aoi_verification.app.ui import motion
    seen = []
    monkeypatch.setattr(motion, "flash_text",
                        lambda label, text, *, hold_ms: seen.append((label, text, hold_ms)))
    img = QImage(64, 48, QImage.Format.Format_RGB32)
    img.fill(QColor(10, 20, 30))
    v = FullscreenViewer(Path("x.png"), image=img)
    try:
        v._flash("A")
        v._flash("B")
        assert [(lb is v._toast, t) for lb, t, _ms in seen] == [(True, "A"), (True, "B")]
        assert v._hint.text() == i18n.KO.VIEWER_HINT
    finally:
        v.close()


def _count(v, color):
    im = v._label.pixmap().toImage()
    want = QColor(color).rgb()
    return sum(1 for x in range(im.width()) for y in range(im.height())
               if im.pixelColor(x, y).rgb() == want)


def test_box_is_drawn_at_half_size(styled_qapp):
    """노랑 박스는 Crop 범위의 50% — 같은 중심(`scan_image.mark_box`)."""
    v = _viewer(styled_qapp, (100, 100, 100, 100))
    im = v._label.pixmap().toImage()
    want = QColor(theme.VIEWER_BOX).rgb()
    xs = [x for x in range(im.width()) for y in range(im.height())
          if im.pixelColor(x, y).rgb() == want]
    ys = [y for x in range(im.width()) for y in range(im.height())
          if im.pixelColor(x, y).rgb() == want]
    sc = v._scale
    assert (max(xs) - min(xs)) <= 50 * sc + 4          # 100 → 50 이미지 픽셀(+선 두께)
    assert (max(xs) - min(xs)) >= 50 * sc - 4
    assert (max(ys) - min(ys)) >= 50 * sc - 4


def test_others_drawn_in_accent_and_toggle_hides_all(styled_qapp):
    img = QImage(400, 300, QImage.Format.Format_Grayscale8)
    img.fill(QColor(120, 120, 120))
    v = FullscreenViewer(Path("scan.jpg"), image=img, overlay=(100, 100, 40, 40),
                         others=[(100, 100, 40, 40), (250, 150, 40, 40)])
    v.resize(800, 600)
    v.show()
    v._redraw()
    assert _count(v, theme.VIEWER_BOX) > 0
    assert _count(v, theme.VIEWER_ACCENT) > 0           # 다른 Defect 박스(고른 것과 같은 범위는 건너뜀)
    v._btn_box.click()
    assert _count(v, theme.VIEWER_BOX) == 0 and _count(v, theme.VIEWER_ACCENT) == 0
    v._btn_box.click()
    assert _count(v, theme.VIEWER_ACCENT) > 0
