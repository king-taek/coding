"""크게 보기 창은 ``photo_menu`` 한 곳에서만 연다(B1 · R1, 사용자 결정 2026-12-05).

예전엔 8곳이 각자 ``FullscreenViewer`` 를 만들어 어떤 곳은 닫은 뷰어를 안 지우고(원본 사진이 메모리에 쌓임),
어떤 곳은 오류를 조용히 삼켰고, [Scan image 보기] 는 Overkill · Zone 에만 있었다.  지키는 것:

- 앱 코드에서 ``FullscreenViewer(`` 는 ``zoom_window.py``(정의) · ``photo_menu.py``(입구)에만 있다.
- ``open_large`` 는 Color 사진이면 뒤에서 Scan 을 찾고, Scan 사진(``.t.``) 자체 · ``find_scan=False`` 면 찾지 않는다.
- 찾으면 전체 Scan + 고른 Defect 범위 + 같은 Scan 의 다른 Defect 범위가 뷰어에 들어간다.
"""
from __future__ import annotations

import os
import re
import time
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest

ROOT = Path(__file__).resolve().parents[2]
APP = ROOT / "aoi_verification" / "app"
_ENTRY_FILES = {"zoom_window.py", "photo_menu.py"}


def test_photo_viewer_single_entry():
    """새 화면이 크게 보기를 직접 만들면 Scan 보기 · 뒷정리 · 오류 기록이 또 화면마다 갈린다."""
    offenders = []
    for f in sorted(APP.rglob("*.py")):
        if f.name in _ENTRY_FILES:
            continue
        for n, line in enumerate(f.read_text(encoding="utf-8").splitlines(), 1):
            code = line.split("#", 1)[0]
            if re.search(r"\bFullscreenViewer\(", code):
                offenders.append(f"{f.relative_to(ROOT)}:{n}")
    assert not offenders, "크게 보기는 photo_menu.open_large · open_image · open_scan 으로 연다: " + ", ".join(offenders)


pytest.importorskip("PyQt6.QtWidgets")
pytest.importorskip("PIL")

from PIL import Image                                          # noqa: E402
from PyQt6.QtWidgets import QApplication                       # noqa: E402

from aoi_verification.app import i18n                          # noqa: E402
from aoi_verification.app.coords import scan_image as SI      # noqa: E402
from aoi_verification.app.ui.widgets import photo_menu        # noqa: E402


@pytest.fixture(autouse=True)
def _fresh():
    SI.clear_caches()
    yield
    SI.clear_caches()


@pytest.fixture
def routed(qapp, monkeypatch):
    """뷰어는 만들되 띄우지 않고, 뒤 작업은 돌리지 않고 무엇을 찾으려 했는지만 남긴다."""
    shown, loads, found = [], [], []
    monkeypatch.setattr(photo_menu, "_run", lambda v: shown.append(v))
    monkeypatch.setattr(photo_menu, "_load_into", lambda v, th: loads.append(th))
    monkeypatch.setattr(SI, "resolve", lambda p: found.append(("color", Path(p))))
    monkeypatch.setattr(SI, "resolve_xy", lambda f, xy: found.append(("xy", Path(f), xy)))
    yield shown, loads, found
    for v in shown:
        v.deleteLater()


def _photo(tmp_path, name):
    p = tmp_path / name
    Image.new("RGB", (40, 30), (60, 90, 60)).save(p, format="JPEG")
    return p


def test_open_large_looks_for_scan_from_color_photo(routed, tmp_path):
    shown, loads, found = routed
    photo_menu.open_large(None, _photo(tmp_path, "1000.2000.c.1.jpeg"))
    (v,) = shown
    (th,) = loads
    th._find()
    assert found == [("color", tmp_path / "1000.2000.c.1.jpeg")]
    assert v._scan_tag is None and not v._btn_scan.isVisibleTo(v)      # 일반 화면: 찾는 동안 · 없을 때 표시 없음


def test_open_large_does_not_probe_scan_photos_or_when_told_not_to(routed, tmp_path):
    """Scan 사진(``.t.``) 파일명의 두 수치는 결함 좌표가 아니다 — 그걸로 찾으면 엉뚱한 Defect 가 빨강으로 뜬다."""
    shown, loads, _found = routed
    photo_menu.open_large(None, _photo(tmp_path, "-1.2.t.jpeg"))
    photo_menu.open_large(None, _photo(tmp_path, "1000.2000.c.1.jpeg"), find_scan=False)
    assert len(shown) == 2 and loads == []


def test_open_large_with_scan_at_uses_surface_xy_and_shows_status(routed, tmp_path):
    """Overkill · Zone — Surface.flt 좌표로 찾고, 찾는 중 · 없음 표시를 단다."""
    shown, loads, found = routed
    photo_menu.open_large(None, _photo(tmp_path, "a.c.jpeg"), scan_at=(tmp_path, (12.5, -3.0)))
    (v,) = shown
    (th,) = loads
    th._find()
    assert found == [("xy", tmp_path, (12.5, -3.0))]
    assert v._scan_tag is not None and v._scan_tag.text() == i18n.KO.VIEWER_SCAN_CHECKING


def test_open_large_with_preloaded_scan_does_not_read_again(routed, tmp_path):
    from PyQt6.QtGui import QColor, QImage
    from aoi_verification.app.ui.widgets.zoom_window import ScanShown
    shown, loads, _found = routed
    img = QImage(64, 32, QImage.Format.Format_Grayscale8)
    img.fill(QColor(80, 80, 80))
    s = ScanShown(img, (1, 2, 10, 10), ((30, 5, 10, 10),), "-1.2.t.jpeg")
    photo_menu.open_large(None, _photo(tmp_path, "a.c.jpeg"), scan=s)
    (v,) = shown
    assert loads == [] and v._scan is s and v._btn_scan.isVisibleTo(v)


def _wafer(tmp_path):
    """Color 1장 + 그 Defect 가 가운데인 Scan 1장(다른 Defect 목록은 ``test_scan_image`` 의 ``view_of`` 가 본다)."""
    folder = tmp_path / "W"
    folder.mkdir()
    color = folder / "1000.2000.c.1.jpeg"
    Image.new("RGB", (138, 104), (60, 90, 60)).save(color)
    Image.new("L", (900, 300), 90).save(folder / "-1.2.t.jpeg")
    (folder / "Params_WaferInfo.ini").write_text("[I]\nRefPixelSizeX=1.0\nRefPixelSizeY=1.0\n")
    (folder / SI.SCAN_LIST_NAME).write_text("Version=1\n-1.2.t.jpeg,1000,2000\n")
    return color


def test_real_scan_load_hands_full_scan_and_box_to_the_viewer(qapp, isolated_cache, tmp_path, monkeypatch):
    """뒤 작업이 실제로 Scan 을 읽어 뷰어에 넘긴다(전체 그림 · 고른 범위) — 버튼이 생기고 누르면 전체 Scan."""
    shown = []
    monkeypatch.setattr(photo_menu, "_run", lambda v: shown.append(v))
    photo_menu.open_large(None, _wafer(tmp_path))
    (v,) = shown
    end = time.monotonic() + 10
    while (v._scan is None or photo_menu._LIVE_LOADS) and time.monotonic() < end:
        QApplication.processEvents()
        time.sleep(0.01)
    assert v._scan is not None and v._btn_scan.isVisibleTo(v)
    assert (v._scan.image.width(), v._scan.image.height()) == (900, 300)
    assert v._scan.box == (300, 0, 300, 300)                          # 결함이 Scan 중앙
    v._btn_scan.click()
    assert v._scan_on and v._overlay == (300, 0, 300, 300)
    v.deleteLater()
