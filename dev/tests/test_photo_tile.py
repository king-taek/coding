"""사진 타일 공통(`ui/widgets/photo_tile`) — 또렷함 · 읽기 · 이름 · 누르기."""
import threading
from pathlib import Path

import pytest

pytest.importorskip("PyQt6.QtWidgets")

from PyQt6.QtCore import QEventLoop, QTimer       # noqa: E402
from PyQt6.QtGui import QPixmap                   # noqa: E402
from PyQt6.QtWidgets import QWidget               # noqa: E402
from PIL import Image                             # noqa: E402

from aoi_verification.app import config                        # noqa: E402
from aoi_verification.app.ui.widgets import photo_tile as PT   # noqa: E402
from aoi_verification.app.utils import image_io                # noqa: E402


def _spin(app, ms):
    loop = QEventLoop()
    QTimer.singleShot(ms, loop.quit)
    loop.exec()
    app.processEvents()


def _photo(path: Path, px: int = 1000) -> Path:
    Image.new("RGB", (px, px // 2), (90, 90, 90)).save(path)
    return path


@pytest.fixture
def small_tier(styled_qapp):
    image_io.set_active_tier(config.SIZING_TIERS[-1])       # 썸네일 140 · 중간 560
    image_io.clear_tile_cache()
    yield config.SIZING_TIERS[-1]
    image_io.set_active_tier(None)
    image_io.clear_tile_cache()


def _show(label, app, ms=400):
    label.show()
    label.grab()
    _spin(app, ms)
    pm = label.pixmap()
    return max(pm.width(), pm.height())


def test_uses_thumb_when_it_is_big_enough(styled_qapp, small_tier, tmp_path):
    p = _photo(tmp_path / "a.jpg")
    label = PT.PhotoLabel(p, 120)
    assert _show(label, styled_qapp) == round(120 * label.devicePixelRatioF())
    assert label._kind == "thumb"


def test_uses_mid_when_the_box_is_bigger_than_the_thumb(styled_qapp, small_tier, tmp_path):
    p = _photo(tmp_path / "a.jpg")
    image_io.get_thumb_path(p)
    label = PT.PhotoLabel(p, 180)
    label.show()
    label.load()
    assert label.pixmap().width() > 0 and label._kind == "thumb"      # 있는 썸네일이 먼저
    _spin(styled_qapp, 400)
    assert label._kind == "mid" and label._ok


def test_holds_only_the_fitted_picture(styled_qapp, small_tier, tmp_path):
    """큰 그림을 칸마다 들고 있으면 사진이 많은 화면에서 메모리가 몇 배로 는다."""
    label = PT.PhotoLabel(_photo(tmp_path / "a.jpg"), 180)
    dpr = label.devicePixelRatioF()
    assert _show(label, styled_qapp) == round(180 * dpr) < small_tier.mid_px
    assert not [k for k, v in vars(label).items() if isinstance(v, QPixmap)]


def test_resizes_from_the_cache_only_when_painted(styled_qapp, small_tier, tmp_path):
    label = PT.PhotoLabel(_photo(tmp_path / "a.jpg"), 180)
    _show(label, styled_qapp)
    label.set_side(90)
    assert not label._ok                                   # 안 보이면 맞추지 않는다
    dpr = label.devicePixelRatioF()
    assert _show(label, styled_qapp, 0) == round(90 * dpr) and label._ok
    image_io.clear_tile_cache()                            # 캐시에서 밀려났어도 옛 크기로 잘려 보이지 않는다
    label.set_side(150)
    label.grab()
    assert max(label.pixmap().width(), label.pixmap().height()) == round(150 * dpr)


def test_a_sharp_tile_never_goes_back_to_the_thumbnail(styled_qapp, small_tier, tmp_path):
    """크기 막대를 끄는 동안 — 중간 이미지가 캐시에서 밀려났어도 썸네일을 늘려 보이지 않는다."""
    p = _photo(tmp_path / "a.jpg")
    label = PT.PhotoLabel(p, 180)
    _show(label, styled_qapp)
    assert label._kind == "mid"
    cache = image_io._get_tile_cache()
    cache.clear()
    PT._keep(p, "thumb", PT.PhotoLoads._make(str(p), "thumb"))
    label.set_side(200)
    label.load()
    assert label._kind == "mid" and not label._ok           # 보이던 것을 맞춰 두고 새로 읽는다
    _spin(styled_qapp, 400)
    assert label._kind == "mid" and label._ok


def test_reads_off_the_gui_thread_once_per_photo(styled_qapp, small_tier, tmp_path, monkeypatch):
    p = _photo(tmp_path / "a.jpg")
    real, seen = image_io.get_thumb_path, []
    monkeypatch.setattr(image_io, "get_thumb_path",
                        lambda src: (seen.append(threading.current_thread()), real(src))[1])
    a, b = PT.PhotoLabel(p, 100), PT.PhotoLabel(p, 100)
    a.load()
    b.load()
    _spin(styled_qapp, 400)
    assert len(seen) == 1 and seen[0] is not threading.main_thread()
    assert a._kind == b._kind == "thumb"


def test_not_read_until_painted(styled_qapp, small_tier, tmp_path, monkeypatch):
    monkeypatch.setattr(image_io, "get_thumb_path", lambda src: pytest.fail("보이기 전에 읽었다"))
    host = QWidget()
    PT.PhotoLabel(_photo(tmp_path / "a.jpg"), 100, parent=host)
    _spin(styled_qapp, 100)


def test_failure_is_grey_and_retried_when_shown_again(styled_qapp, small_tier, tmp_path):
    p = tmp_path / "bad.jpg"
    p.write_bytes(b"x")
    label = PT.PhotoLabel(p, 100)
    _show(label, styled_qapp)
    assert label.pixmap().toImage().pixelColor(5, 5).name() == "#141c28"
    _photo(p)
    label.hide()
    _show(label, styled_qapp)
    assert label._kind == "thumb"


def test_hidden_tiles_are_not_read(styled_qapp, small_tier, tmp_path):
    q = PT.PhotoLoads()
    q.pool.submit = lambda *a: None                        # 일꾼을 세워 둔다
    a, b = PT.PhotoLabel(tmp_path / "a.jpg", 100), PT.PhotoLabel(tmp_path / "b.jpg", 100)
    q.request(a, "a", "thumb")
    q.request(b, "b", "thumb")
    q.drop(a)
    assert list(q._queue) == [("b", "thumb")] and list(q._waiting) == [("b", "thumb")]


def test_name_elides_in_the_middle(styled_qapp):
    name = "255350.116718.c.1047514.6.jpeg"
    label = PT.NameLabel(name, 80, role="muted")
    assert "…" in label.text() and label.text()[0] == "2" and label.text().endswith("g")
    label.set_width(600)
    assert label.text() == name
