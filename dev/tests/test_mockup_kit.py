"""시안 틀(`dev/시안_틀.html`)이 앱과 같은 색인지 — 어긋나면 시안이 '실제 화면 그대로' 가 아니게 된다."""

import re
from pathlib import Path

from aoi_verification.app.ui import theme

KIT = (Path(__file__).resolve().parents[1] / "시안_틀.html").read_text(encoding="utf-8")


def test_kit_colors_match_the_app():
    app_block = KIT[KIT.index("── 앱 색"):KIT.index("── 시안 바깥")]
    kit = dict(re.findall(r"--([\w-]+):(#[0-9A-Fa-f]{6}|\d+px);", app_block))
    assert len(kit) >= 25, "틀의 :root 모양이 바뀌어 색을 못 읽었다"
    wrong = {k: (v, theme.TOKENS.get(k.replace("-", "_"))) for k, v in kit.items()
             if v.upper() != str(theme.TOKENS.get(k.replace("-", "_"))).upper()}
    assert not wrong, f"시안 틀을 theme.py 에 맞출 것 (틀, 앱): {wrong}"


def test_kit_is_one_file_without_photos():
    """바깥 주소나 사진 파일을 부르지 않는다(글꼴 두 개만) — 사진은 합성으로 그린다."""
    refs = re.findall(r"""(?:src|href)=["']([^"'#][^"']*)|url\(["']?([^"')]+)""", KIT)
    outside = [a or b for a, b in refs if not (a or b).startswith(("data:image/svg", "#"))]
    assert outside and all(p.endswith((".ttf",)) and "NanumSquare" in p for p in outside), outside
