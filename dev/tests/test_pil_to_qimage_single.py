"""PIL → Qt 그림 변환은 `utils.image_io.pil_to_qimage` 하나뿐이다(C5).

예전엔 사진 정보 · Overkill · 슬롯 짝 화면이 각자 짰고, Overkill 판은 흑백 Scan 조각도 RGB 로 늘려 메모리를 3배 썼다.
"""
from __future__ import annotations

import re
from pathlib import Path

import pytest

_APP = Path(__file__).resolve().parents[2] / "aoi_verification" / "app"


def test_only_image_io_converts_pil_buffers():
    bad = [p.relative_to(_APP).as_posix() for p in sorted(_APP.rglob("*.py"))
           if re.search(r"\.tobytes\(", p.read_text(encoding="utf-8"))
           and p.relative_to(_APP).as_posix() != "utils/image_io.py"]
    assert not bad, "PIL 버퍼를 직접 Qt 로 옮긴다 — image_io.pil_to_qimage 를 쓰세요: " + ", ".join(bad)


def test_gray_stays_gray_and_rgb_is_rgb():
    pytest.importorskip("PyQt6.QtGui")
    from PIL import Image
    from PyQt6.QtGui import QImage
    from aoi_verification.app.utils.image_io import pil_to_qimage
    g = pil_to_qimage(Image.new("L", (7, 5), 128))
    assert g.format() == QImage.Format.Format_Grayscale8 and (g.width(), g.height()) == (7, 5)
    c = pil_to_qimage(Image.new("RGBA", (3, 2), (10, 20, 30, 40)))
    assert c.format() == QImage.Format.Format_RGB888 and c.pixelColor(1, 1).getRgb()[:3] == (10, 20, 30)
