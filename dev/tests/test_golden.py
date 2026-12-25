"""골든(dev/골든/) — 현택님이 정하신 '맞는 답'과, 직접 띄운 앱을 견준다.

여기는 재는 방법만 있다.  맞는 답은 dev/골든/*.json 에 있고, 걸렸을 때 무엇을 할지는
dev/골든/읽어주세요.md 의 표에서 고른다."""
from __future__ import annotations

import hashlib
import importlib.util
import json
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
GOLDEN = ROOT / "dev" / "골든"
RETIRED = "더는 골든이 아니다"


def _sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes().replace(b"\r\n", b"\n")).hexdigest()[:16]


def _load(name: str) -> dict:
    return json.loads((GOLDEN / f"{name}.json").read_text(encoding="utf-8"))


def _golden(name: str) -> dict:
    """시험은 이 줄로 시작한다 — 더는 골든이 아니면 재지 않고 건너뛴다(지난 답은 json 에 남는다)."""
    g = _load(name)
    if g["답"] == RETIRED:
        pytest.skip(f"{name}: {RETIRED} ({g['말씀'][0]} “{g['말씀'][1]}”)")
    return g


def _check(name: str, now: str) -> None:
    g = _load(name)
    assert now == g["답"], (
        f"골든과 다르다: {name}\n"
        f"  지키는 것: {g['지키는 것']}\n"
        f"  골든: {g['답']}  ({g['말씀'][0]} 말씀: “{g['말씀'][1]}”)\n"
        f"  지금 앱: {now}\n"
        "  이번 부탁 글에 이것을 바꾸라는 문장이 있으면 골든을 바꾸고, 없으면 앱을 고친다.\n"
        "  dev/골든/읽어주세요.md 의 표에서 고른다.")


def test_golden_changes_only_with_his_words():
    """골든이나 이 시험이 바뀌었으면 하신 말씀이 승인.txt 에 있고, 옛 답이 '지난 답' 에 남아 있어야 한다."""
    rows = [[c.strip() for c in ln.split("|")] for ln in (GOLDEN / "승인.txt").read_text(encoding="utf-8").splitlines()[1:] if ln.strip()]
    for path in [*sorted(GOLDEN.glob("*.json")), Path(__file__)]:
        mine = [r for r in rows if len(r) == 4 and r[2] == path.name]
        assert mine and mine[-1][3] == _sha(path) and mine[-1][1], (
            f"{path.name} 이 바뀌었는데 바꾸라고 하신 말씀이 승인.txt 마지막 줄에 없다.\n"
            "  이번 부탁 글에 그 문장이 있으면 그대로 따와 한 줄 더하고, 없으면 되돌린다:\n"
            f"  날짜 | 그대로 따온 문장 | {path.name} | {_sha(path)}")
        if path.suffix == ".json":
            g = _load(path.stem)
            said = [*(old["말씀"] for old in g["지난 답"]), g["말씀"]]
            assert [r[:2] for r in mine] == said, (
                f"{path.name} 의 지난 답이 승인.txt 와 다르다. 옛 답을 지우지 말고 '지난 답' 맨 뒤로 옮긴다.\n"
                f"  승인.txt: {[r[:2] for r in mine]}\n  json: {said}")


@pytest.fixture
def window(styled_qapp, monkeypatch):
    from aoi_verification.app.ui import main_window as mw
    monkeypatch.setattr(mw.MainWindow, "_start_backend_import_async", lambda self: None)
    win = mw.MainWindow()
    win.resize(1280, 800)
    win.show()
    _spin(styled_qapp, 12)
    win._loading.hide_overlay()
    _spin(styled_qapp, 4)
    yield win
    win.hide()
    win.deleteLater()


def _spin(app, n: int) -> None:
    for _ in range(n):
        app.processEvents()


def _rect(w, win):
    from PyQt6.QtCore import QPoint, QRect
    return QRect(w.mapTo(win, QPoint(0, 0)), w.size())


def test_bottom_bar_band(window):
    _golden("하단바_띠")
    page = window._setup_page
    img = window.grab().toImage()
    start = _rect(page.start_btn, window)
    x = _rect(page._tool_rail, window).right() + 5          # 메뉴 바로 옆 빈 여백
    line = [img.pixelColor(x, y).getRgb()[:3] for y in range(start.top() - 60, start.center().y())]
    band = any(max(abs(a - b) for a, b in zip(c, line[0])) > 3 for c in line)
    _check("하단바_띠", "띠로 보인다" if band else "띠가 보이지 않는다")


def test_bottom_row_places(window):
    g = _golden("맨아래줄_자리")
    page = window._setup_page
    area, start, badge = _rect(page, window), _rect(page.start_btn, window), _rect(page._mode_badge_card, window)
    left = _rect(page._tool_rail, window).right()
    fine = (abs(start.center().y() - badge.center().y()) <= 2 and area.bottom() - start.bottom() <= 40
            and badge.left() - left <= 80 and area.right() - start.right() <= 80)
    _check("맨아래줄_자리", g["답"] if fine else
           f"판정 기준 ({badge.x()}, {badge.y()}) · [검증 시작] ({start.x()}, {start.y()}), 화면 아래 끝 {area.bottom()}")


def test_menu_icons_stay_put_when_folded(window, monkeypatch):
    _golden("왼쪽메뉴_아이콘자리")
    pytest.importorskip("cv2")
    spec = importlib.util.spec_from_file_location("app_check", ROOT / "scripts" / "internal" / "app_check.py")
    app_check = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(app_check)
    from aoi_verification.app.ui import motion
    monkeypatch.setattr(motion, "enabled", lambda: True)     # 실제처럼 움직이며 접는다
    page = window._setup_page
    buttons = {k: b for k, b in {**page._nav_buttons, "update": page.update_btn}.items()
               if not b.icon().isNull()}                     # 아이콘이 없어진 것은 화면 견주기가 본다

    def where():
        app_check._spin(900)                                 # 다 움직일 때까지
        return {k: app_check.icon_y(b, window) for k, b in buttons.items()}
    page._set_rail_folded(False, animate=False)
    opened = where()
    page.toggle_rail()
    folded = where()
    moved = {k: (opened[k], folded[k]) for k in buttons
             if None in (opened[k], folded[k]) or abs(folded[k] - opened[k]) > 1}
    _check("왼쪽메뉴_아이콘자리", "같다" if not moved else f"접으면 세로로 옮겨진다(펼쳤을 때, 접었을 때 px, None 은 못 찾음): {moved}")
