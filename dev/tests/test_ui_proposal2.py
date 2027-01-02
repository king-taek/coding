"""화면 개선 2차에서 고르신 것 (현택님 2027-01-02) — 눈으로 본 것이 조용히 되돌아가지 않게.

- 후보 선별 큰 사진은 칸에 꽉 차고, 느린 원본 읽기가 화면을 세우지 않는다.  막대로 줄이면 그 크기를 지킨다.
- KLA 사진 이름은 앞을 줄인다(한 웨이퍼 안에서 앞은 다 같다).
- 작은 맵은 큰 맵과 같은 색이고, 결과 맵의 매치 · 매치 없음 점은 '그 밖' 보다 크다.
- 매치 없음 검토의 사진은 창을 따라 커지고, 고른 줄의 작은 사진도 제 색이다.
- 설정의 폴더 줄은 추가한 줄도 오른쪽 끝이 맞고, 추출은 웨이퍼 폴더 수를 말한다.
- 크게 보기 안내 글은 창 가운데다.
"""
from __future__ import annotations

import threading
import time
from collections import Counter
from pathlib import Path

import pytest

pytest.importorskip("PyQt6.QtWidgets")
import numpy as np                                                      # noqa: E402
from PyQt6.QtCore import QPoint, QRectF, QSize, Qt                      # noqa: E402
from PyQt6.QtGui import QColor, QIcon, QImage, QPainter                 # noqa: E402
from PyQt6.QtWidgets import QScrollArea, QWidget                        # noqa: E402

from aoi_verification.app.coords import wafer_map as wm                 # noqa: E402
from aoi_verification.app.models.result import MissEntry                # noqa: E402
from aoi_verification.app.ui.widgets import scalable_image as si        # noqa: E402


def _spin(app, pred, s: float = 5.0) -> bool:
    end = time.monotonic() + s
    while time.monotonic() < end:
        app.processEvents()
        if pred():
            return True
        time.sleep(0.004)
    return False


def _photo(path, w, h, color="#888888"):
    img = QImage(w, h, QImage.Format.Format_RGB32)
    img.fill(QColor(color))
    assert img.save(str(path))
    return path


# ── 후보 선별 큰 사진 ──────────────────────────────────────────────────────
@pytest.fixture
def big(styled_qapp, tmp_path, monkeypatch):
    """칸(스크롤) · 막대 · 사진.  중간 화질 캐시는 400px, 원본은 1600px."""
    from aoi_verification.app.ui.widgets.no_wheel_slider import SizeRow
    src, mid = _photo(tmp_path / "a.png", 1600, 1200), _photo(tmp_path / "mid.png", 400, 300)
    monkeypatch.setattr(si.image_io, "get_mid_path", lambda p, **k: mid)
    row, img, scroll = SizeRow(250, 700, 360), si.ScalableImage(), QScrollArea()
    scroll.setFrameShape(QScrollArea.Shape.NoFrame)
    scroll.setWidget(img)
    scroll.setAttribute(Qt.WidgetAttribute.WA_DontShowOnScreen)
    img.fill_until_moved(scroll, row.slider)
    row.slider.valueChanged.connect(img.set_target_size)
    scroll.resize(1000, 600)
    scroll.show()
    styled_qapp.processEvents()
    yield img, row, scroll, src
    img.clear_image()
    scroll.close()


def test_photo_fills_the_room_and_follows_the_window(styled_qapp, big):
    img, row, scroll, src = big
    img.set_image(src)
    assert _spin(styled_qapp, lambda: img.width() == 800 and img.height() == 600)      # 4:3 이 600 높이에 꼭
    assert row.slider.value() == row.slider.maximum() == 800
    scroll.resize(1400, 900)
    assert _spin(styled_qapp, lambda: img.width() == 1200)


def test_size_chosen_on_the_bar_is_kept(styled_qapp, big):
    img, row, scroll, src = big
    img.set_image(src)
    styled_qapp.processEvents()
    row.slider.setValue(500)
    scroll.resize(1400, 900)
    styled_qapp.processEvents()
    assert row.slider.value() == img.width() == 500
    row.slider.setValue(row.slider.maximum())            # 끝까지 밀면 다시 창을 따라간다
    scroll.resize(1000, 600)
    assert _spin(styled_qapp, lambda: img.width() == 800)


def test_slow_original_does_not_hold_the_screen(styled_qapp, big, monkeypatch):
    """서버가 느려도 사진은 바로 뜨고, 원본은 다 읽은 뒤에 바뀐다."""
    img, _row, _scroll, src = big
    gate, readers = threading.Event(), []
    real = si.ScalableImage._load_larger.__func__

    def slow(cls, path):
        readers.append(threading.current_thread())
        assert gate.wait(10)
        return real(cls, path)
    monkeypatch.setattr(si.ScalableImage, "_load_larger", classmethod(slow))
    try:
        img.set_image(src)
        assert _spin(styled_qapp, lambda: bool(readers))
        assert readers[0] is not threading.main_thread()
        assert img._pix_orig.width() == 400 and img.width() == 800                    # 중간 화질로 먼저
    finally:
        gate.set()
    assert _spin(styled_qapp, lambda: img._pix_orig.width() == 1600)
    assert img.width() == 800                                                         # 크기는 그대로


def test_original_is_opened_outside_qt(styled_qapp, big, monkeypatch):
    """Qt 에 경로를 주면 파일을 여는 동안 파이썬 잠금을 쥔다 — 느린 서버에서 화면이 굳었다(따로 검토, 2027-01-02)."""
    from PyQt6 import QtGui
    _img, _row, _scroll, src = big
    given = []

    class Reader(QtGui.QImageReader):
        def __init__(self, what):
            given.append(what)
            super().__init__(what)
    monkeypatch.setattr(QtGui, "QImageReader", Reader)
    assert si.ScalableImage._load_larger(src).width() == 1600
    assert str(src) not in given


def test_tiff_inside_a_jpg_name_does_not_end_the_app(tmp_path):
    """읽개보다 버퍼가 먼저 사라지면 TIFF 에서 앱이 통째로 꺼졌다 — 꺼지는 일이라 따로 띄워 본다."""
    import subprocess
    import sys
    from PIL import Image
    Image.new("RGB", (640, 480), (90, 90, 90)).save(tmp_path / "a.jpg", format="TIFF")
    code = ("import sys\nfrom pathlib import Path\n"
            "from aoi_verification.app.ui.widgets.scalable_image import ScalableImage as S\n"
            "for n in (0, 9999):\n    print(S._load_center(Path(sys.argv[1]), 1.0, larger_than=n) is not None)")
    done = subprocess.run([sys.executable, "-c", code, str(tmp_path / "a.jpg")], capture_output=True, text=True,
                          cwd=str(Path(__file__).resolve().parents[2]), timeout=120)
    assert (done.returncode, done.stdout.split()) == (0, ["True", "False"]), done.stderr


# ── 매치 검토 줄 ───────────────────────────────────────────────────────────
@pytest.mark.parametrize("width", [800, 850, 880, 920, 1400])
def test_no_match_button_stays_inside_a_narrow_window(styled_qapp, tmp_path, width):
    """이름 열을 넓히느라 좁은 창에서 [✕ 매치 없음] 이 잘리지 않는다 — 넓으면 이름이 한 줄이다."""
    from PyQt6.QtWidgets import QAbstractButton, QMainWindow
    from aoi_verification.app.i18n import KO
    from aoi_verification.app.models.result import MatchResult
    from aoi_verification.app.models.slot import ImageItem
    from aoi_verification.app.ui.pages.match_review_page import MatchReviewPage
    slot = "W7548304XYG4"
    val = _photo(tmp_path / "v.jpg", 64, 48)
    win, page = QMainWindow(), MatchReviewPage()
    win.setAttribute(Qt.WidgetAttribute.WA_DontShowOnScreen)
    win.setCentralWidget(page)
    win.resize(width, 640)
    refs = [_photo(tmp_path / f"r{i}.jpg", 64, 48) for i in range(8)]        # 세로 막대가 생기게
    page.load_state([MatchResult(slot=slot, ref_path=r, val_path=val, score=0.9) for r in refs],
                    val_pool={slot: [ImageItem(slot=slot, path=val, side="val")]}, candidates_by_ref={},
                    coord_mode=True, slot_numbers={slot: "12"})
    win.show()
    try:
        assert _spin(styled_qapp, lambda: bool(page._rows) and not page._resize_timer.isActive())
        row, view = page._rows[0], page._scroll.viewport()

        def over():
            b = next(b for b in row.findChildren(QAbstractButton) if b.text() == KO.BTN_NO_MATCH_COMPACT)
            return b.mapTo(view, QPoint(b.width(), 0)).x() - view.width()
        assert _spin(styled_qapp, lambda: over() <= 0), over()
        if width == 1400:
            assert "\n" not in row._slot_label.text()


        def mid(w):
            return w.mapTo(win, QPoint(w.width() // 2, 0)).x()
        for head, photo in ((page._hdr_ref, row._ref_img), (page._hdr_val, row._val_img)):        # 머리글은 사진 위
            assert abs(mid(head) - mid(photo)) <= 1
    finally:
        win.close()


# ── 이름 · 맵 ────────────────────────────────────────────────────────────
def test_kla_name_keeps_its_tail(styled_qapp):
    from aoi_verification.app.ui.widgets.photo_tile import _KLA_NAME
    assert _KLA_NAME.fullmatch("34155082EWC7_0_-1_14_3.jpg")
    for other in ("120828.100824.c.1031721817.jpeg", "lot_a_b_c_d.jpg", "a_1_2_3.jpg"):
        assert not _KLA_NAME.fullmatch(other)


def _map_data(tmp_path, kinds, judged):
    frame = wm.WaferFrame(diameter=300000.0, pitch_x=20000.0, pitch_y=20000.0, grid_x0=0.0, grid_y0=0.0,
                          center_source=wm.SOURCE_OBSERVED, kind="camtek")
    pts = tuple(wm.MapPoint(tmp_path / f"p{i}.jpeg", 30000.0 * (i - 1), 0.0, i, 1, m, 1.0, 1.0, has_photo=True)
                for i, m in enumerate(kinds))
    return wm.MapData(frame=frame, points=pts, unplaced=(), judged=judged)


def test_judged_dots_are_bigger_than_the_rest(styled_qapp, tmp_path):
    from aoi_verification.app.ui.widgets import wafer_map_view as v

    def areas(judged):
        """매치 · 매치 없음 · 그 밖 점 하나씩이 칠한 넓이."""
        img = QImage(600, 600, QImage.Format.Format_RGB32)
        img.fill(QColor("#ffffff"))
        p = QPainter(img)
        v.paint_map(p, QRectF(0, 0, 600, 600), _map_data(tmp_path, (True, False, None), judged))
        p.end()
        seen = Counter(img.pixelColor(x, y).name() for x in range(600) for y in range(250, 350))
        col = v._colors()
        return [seen[col[k].name()] for k in ("matched", "unmatched", "other" if judged else "neutral")]
    yes, none, other = areas(True)
    assert yes == pytest.approx(none, rel=0.2) and min(yes, none) > 3 * other > 0
    a, b, c = areas(False)
    assert a == pytest.approx(b, rel=0.2) == pytest.approx(c, rel=0.2)


def test_mini_map_draws_each_dot_in_its_own_color(styled_qapp):
    from aoi_verification.app.ui.widgets.wafer_map_view import render_mini
    red, blue = "#b91c1c", "#1d4e89"
    pic = render_mini(150000.0, np.array([[-60000.0, 0.0], [60000.0, 0.0]]), np.array([red, blue]), 72, 4.0, 0).toImage()
    left = {pic.pixelColor(x, y).name() for x in range(0, 144) for y in range(120, 168)}
    right = {pic.pixelColor(x, y).name() for x in range(145, 288) for y in range(120, 168)}
    assert red in left and blue not in left
    assert blue in right and red not in right


# ── 매치 없음 검토 ─────────────────────────────────────────────────────────
def test_unmatched_photos_grow_with_the_window_and_keep_their_color(styled_qapp, tmp_path):
    from aoi_verification.app.ui.widgets import unmatched_review_dialog as M
    ref = _photo(tmp_path / "r.png", 200, 150, "#c08040")
    dlg = M.UnmatchedReviewDialog([MissEntry(slot="S1", side="ref", path=ref)], {("S1", "ref"): []})
    try:
        dlg.resize(1100, 640)
        dlg._fit_photos()
        small = dlg.ref_img.width(), dlg._cand_px
        dlg.resize(2400, 1300)
        dlg._fit_photos()
        assert dlg.ref_img.width() > small[0] >= M._REF_PX and dlg._cand_px > small[1] >= M._CAND_PX
        assert dlg._cand_px <= M._CAND_MAX_PX
        icon = dlg.fail_list.item(0).icon()
        size = QSize(M._LIST_THUMB_PX, M._LIST_THUMB_PX)
        normal, picked = (icon.pixmap(size, mode).toImage() for mode in (QIcon.Mode.Normal, QIcon.Mode.Selected))
        mid = QPoint(normal.width() // 2, normal.height() // 2)
        assert normal.pixelColor(mid) == picked.pixelColor(mid)
    finally:
        dlg.deleteLater()


# ── 설정 ──────────────────────────────────────────────────────────────────
def test_added_row_ends_on_the_same_line(styled_qapp, tmp_path):
    from aoi_verification.app.ui.pages import setup_page as sp
    page = sp.SetupPage()
    page.setAttribute(Qt.WidgetAttribute.WA_DontShowOnScreen)
    try:
        page.resize(1400, 850)
        page.show()
        page._add_val_row()
        styled_qapp.processEvents()

        def ends(edit):
            return edit.mapTo(page, QPoint(0, 0)).x(), edit.mapTo(page, QPoint(edit.width(), 0)).x()
        rows = [page.ref_path_edit, *(r["edit"] for r in page._val_rows)]
        assert len(rows) >= 2 and len({ends(e) for e in rows}) == 1
    finally:
        page.close()
        page.deleteLater()


def test_extract_row_says_how_many_wafer_folders(tmp_path):
    from aoi_verification.app.ui.pages.setup_page import SetupPage
    lot = tmp_path / "LOT"
    for name in ("W1", "W2", "W3"):
        (lot / name).mkdir(parents=True)
        _photo(lot / name / "a.jpg", 8, 8)
    look = SetupPage._extract_look(str(lot))
    assert (look.state, look.n) == ("", 3)
    assert SetupPage._extract_look(str(tmp_path / "없음")).state


# ── 크게 보기 ─────────────────────────────────────────────────────────────
def test_viewer_hint_is_centred_in_the_window(styled_qapp):
    from PyQt6.QtWidgets import QHBoxLayout, QPushButton
    from aoi_verification.app.ui.widgets.zoom_window import _WindowCenteredLabel
    host = QWidget()
    lay = QHBoxLayout(host)
    lay.setContentsMargins(0, 0, 0, 0)
    label = _WindowCenteredLabel("휠 확대 · Esc 닫기")
    label.setAlignment(Qt.AlignmentFlag.AlignCenter)
    lay.addWidget(QPushButton("크롭하기"))
    lay.addWidget(QPushButton("Scan image 보기"))
    lay.addWidget(label, 1)
    host.setAttribute(Qt.WidgetAttribute.WA_DontShowOnScreen)
    host.resize(1200, 60)
    host.show()
    styled_qapp.processEvents()
    text = label.contentsRect().translated(label.pos())
    assert abs(text.center().x() - host.rect().center().x()) <= 1
    host.close()
