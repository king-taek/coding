"""Scan 범위 박스: 고른 Defect 는 빨강 굵은 선, 같은 Scan 의 다른 Defect 는 노랑 가는 선(사용자 결정 R1,
2026-12-05)이고, 버튼으로 끄고 켤 수 있다.  Color 사진 ↔ 전체 Scan 바꾸기(모든 화면 공용 뷰어)도 여기서 본다."""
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
    want = QColor(theme.VIEWER_PICK).rgb()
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
    assert not v._btn_box.isVisible()
    v._toggle_box()                                     # B 키 — 박스 없는 사진에선 아무 일도 없다
    assert v._show_box and v._btn_box.text() == i18n.KO.VIEWER_BOX_OFF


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
    """고른 Defect 박스는 Crop 범위의 50% — 같은 중심(`scan_image.mark_box`)."""
    v = _viewer(styled_qapp, (100, 100, 100, 100))
    im = v._label.pixmap().toImage()
    want = QColor(theme.VIEWER_PICK).rgb()
    xs = [x for x in range(im.width()) for y in range(im.height())
          if im.pixelColor(x, y).rgb() == want]
    ys = [y for x in range(im.width()) for y in range(im.height())
          if im.pixelColor(x, y).rgb() == want]
    sc = v._scale
    assert (max(xs) - min(xs)) <= 50 * sc + 4          # 100 → 50 이미지 픽셀(+선 두께)
    assert (max(xs) - min(xs)) >= 50 * sc - 4
    assert (max(ys) - min(ys)) >= 50 * sc - 4


def test_picked_red_others_yellow_and_toggle_hides_all(styled_qapp):
    img = QImage(400, 300, QImage.Format.Format_Grayscale8)
    img.fill(QColor(120, 120, 120))
    v = FullscreenViewer(Path("scan.jpg"), image=img, overlay=(100, 100, 40, 40),
                         others=[(100, 100, 40, 40), (250, 150, 40, 40)])
    v.resize(800, 600)
    v.show()
    v._redraw()
    assert _count(v, theme.VIEWER_PICK) > 0
    assert _count(v, theme.VIEWER_BOX) > 0              # 다른 Defect 박스(고른 것과 같은 범위는 건너뜀)
    v._btn_box.click()
    assert _count(v, theme.VIEWER_PICK) == 0 and _count(v, theme.VIEWER_BOX) == 0
    v._btn_box.click()
    assert _count(v, theme.VIEWER_BOX) > 0


def test_picked_defect_is_not_drawn_again_in_yellow_when_off_by_a_pixel(styled_qapp):
    """고른 Defect 는 다른 Defect 목록에도 들어 있다 — 좌표 출처가 달라 1px 어긋나도 노랑으로 또 그리지 않는다
    (빨강 밑에 노랑이 비쳐 '두 개' 로 보였다).  2px 넘게 떨어지면 다른 Defect 다."""
    img = QImage(400, 300, QImage.Format.Format_Grayscale8)
    img.fill(QColor(120, 120, 120))
    near = FullscreenViewer(Path("scan.jpg"), image=img, overlay=(100, 100, 40, 40),
                            others=[(101, 99, 40, 40)])
    far = FullscreenViewer(Path("scan.jpg"), image=img, overlay=(100, 100, 40, 40),
                           others=[(110, 100, 40, 40)])
    for v in (near, far):
        v.resize(800, 600)
        v.show()
        v._redraw()
    assert _count(near, theme.VIEWER_PICK) > 0 and _count(near, theme.VIEWER_BOX) == 0
    assert _count(far, theme.VIEWER_BOX) > 0


def _scan_shown(w=600, h=400, box=(200, 150, 60, 60), others=((400, 100, 60, 60),)):
    from aoi_verification.app.ui.widgets.zoom_window import ScanShown
    sc = QImage(w, h, QImage.Format.Format_Grayscale8)
    sc.fill(QColor(90, 90, 90))
    return ScanShown(sc, box, tuple(others), "W1.t.Scan.jpg")


def test_scan_button_appears_only_after_scan_is_found(styled_qapp):
    """모든 화면 공용 — Scan 을 찾기 전 · 없으면 버튼이 없고, 찾으면 생긴다.  표시 글자는 Overkill · Zone
    (``scan_slot``)에만 있다."""
    img = QImage(300, 200, QImage.Format.Format_RGB32)
    img.fill(QColor(30, 40, 50))
    plain = FullscreenViewer(Path("c.jpg"), image=img)
    slot = FullscreenViewer(Path("c.jpg"), image=img, scan_slot=True)
    for v in (plain, slot):
        v.resize(800, 600)
        v.show()
        assert not v._btn_scan.isVisible() and not v._btn_box.isVisible()
    assert plain._scan_tag is None and slot._scan_tag.text() == i18n.KO.VIEWER_SCAN_CHECKING
    for v in (plain, slot):
        v.set_scan(None)
        assert not v._btn_scan.isVisible()
    assert slot._scan_tag.text() == i18n.KO.VIEWER_SCAN_NONE
    for v in (plain, slot):
        v.set_scan(_scan_shown())
        assert v._btn_scan.isVisible() and v._btn_scan.text() == i18n.KO.VIEWER_SCAN_VIEW
    assert slot._scan_tag.text() == i18n.KO.VIEWER_SCAN_YES


def test_toggle_to_full_scan_draws_red_and_yellow_then_back_to_color(styled_qapp):
    img = QImage(300, 200, QImage.Format.Format_RGB32)
    img.fill(QColor(30, 40, 50))
    v = FullscreenViewer(Path("c.jpg"), image=img)
    v.resize(800, 600)
    v.show()
    v.set_scan(_scan_shown())
    v._redraw()
    assert _count(v, theme.VIEWER_PICK) == 0
    v._btn_scan.click()                                 # → 전체 Scan
    assert v._scan_on and v._btn_scan.text() == i18n.KO.VIEWER_SCAN_BACK
    assert (v._orig.width(), v._orig.height()) == (600, 400)
    assert v._btn_box.isVisible()
    assert _count(v, theme.VIEWER_PICK) > 0 and _count(v, theme.VIEWER_BOX) > 0
    v._btn_box.click()                                  # 박스 끄기는 Scan 에서도 된다
    assert _count(v, theme.VIEWER_PICK) == 0 and _count(v, theme.VIEWER_BOX) == 0
    v._btn_box.click()
    v._btn_scan.click()                                 # → Color 로 돌아온다(상자 없음)
    assert not v._scan_on and v._btn_scan.text() == i18n.KO.VIEWER_SCAN_VIEW
    assert (v._orig.width(), v._orig.height()) == (300, 200)
    assert v._overlay is None and v._others == () and not v._btn_box.isVisible()
    assert _count(v, theme.VIEWER_PICK) == 0 and _count(v, theme.VIEWER_BOX) == 0


def test_color_original_arriving_while_on_scan_is_kept_for_the_way_back(styled_qapp):
    """Scan 을 보는 사이 Color 원본이 도착하면 Scan 을 덮지 않고, Color 로 돌아갈 때 그 원본을 쓴다."""
    small = QImage(150, 100, QImage.Format.Format_RGB32)
    small.fill(QColor(30, 40, 50))
    v = FullscreenViewer(Path("c.jpg"), image=small)
    v.resize(800, 600)
    v.show()
    v.set_scan(_scan_shown())
    v._btn_scan.click()
    big = QImage(300, 200, QImage.Format.Format_RGB32)
    big.fill(QColor(30, 40, 50))
    v._on_original_loaded(big)
    assert (v._orig.width(), v._orig.height()) == (600, 400)   # 여전히 Scan
    v._btn_scan.click()
    assert (v._orig.width(), v._orig.height()) == (300, 200)


def test_copy_waiting_for_original_is_dropped_when_switching_to_scan(styled_qapp, monkeypatch, tmp_path):
    """원본을 기다리는 Ctrl+C 뒤 [Scan image 보기] 로 바꾸면 그 복사는 그만둔다(직접 실행에서 찾음, 2026-12-05).

    예전엔 Scan 화면에 '원본을 불러오는 중' 이 남고, Color 로 돌아오는 순간 기다리던 복사가 늦게 실행돼
    그사이 Scan 에서 복사한 것을 사용자 모르게 Color 원본으로 덮었다."""
    from PyQt6.QtWidgets import QApplication
    from aoi_verification.app.ui.widgets import zoom_window as ZW

    class _Idle:                                        # 원본 디코드가 아직 안 끝났다
        def __init__(self):
            self.signals = self
            self.loaded = self.failed = self

        def connect(self, _fn):
            pass

        disconnect = connect                            # 닫을 때 연결을 끊는다(closeEvent)

        def isRunning(self):
            return True
    monkeypatch.setattr(ZW, "_spawn_original_loader", lambda _p: _Idle())
    color = QImage(300, 200, QImage.Format.Format_RGB32)
    color.fill(QColor(30, 40, 50))
    path = tmp_path / "c.png"
    assert color.save(str(path))
    v = FullscreenViewer(path)                          # 화면용 사진만 — 원본은 아직
    v.resize(800, 600)
    v.show()
    v.set_scan(_scan_shown())
    QApplication.clipboard().clear()
    v._copy_original()
    assert v._wait_orig is not None and v._hint.text() == i18n.KO.VIEWER_ORIG_WAIT
    v._btn_scan.click()                                 # → 전체 Scan
    assert v._wait_orig is None and v._hint.text() == i18n.KO.VIEWER_HINT
    v._copy_original()                                  # Scan 에서 복사
    assert QApplication.clipboard().image().width() == 600
    v._on_original_loaded(color)                        # Scan 을 보는 사이 원본 도착
    v._btn_scan.click()                                 # → Color 로(늦게 온 원본 적용)
    assert (v._orig.width(), v._orig.height()) == (300, 200)
    assert QApplication.clipboard().image().width() == 600     # Scan 복사가 그대로
    assert v._hint.text() == i18n.KO.VIEWER_HINT
    v.close()


def test_scan_button_stays_put_when_box_button_appears(styled_qapp):
    """[Scan image 보기] 를 누르면 [박스 끄기] 가 나타난다 — 그 버튼이 방금 누른 버튼을 밀면 같은 자리를 다시
    눌렀을 때 Color 로 돌아가지 않고 박스가 꺼졌다(직접 실행 점검 2026-12-05)."""
    for slot in (False, True):
        img = QImage(300, 200, QImage.Format.Format_RGB32)
        img.fill(QColor(30, 40, 50))
        v = FullscreenViewer(Path("c.jpg"), image=img, scan_slot=slot)
        v.resize(900, 600)
        v.show()
        v.set_scan(_scan_shown())
        styled_qapp.processEvents()
        before = v._btn_scan.geometry()
        v._btn_scan.click()
        styled_qapp.processEvents()
        assert v._btn_box.isVisible() and v._btn_scan.geometry().x() == before.x()
        assert v._btn_box.geometry().x() > v._btn_scan.geometry().x()
        v.close()
