"""컨트롤 디자인 개편(사용자 결정 2026-12-02) 회귀 가드.

확정안: 주요 버튼 B2(청사진 외곽선) · 허용 오차 S1(−/+ 없이 입력만) · 드롭다운 C6 ·
체크박스 K2+K5(속 빈 칸 + 청사진 체크) · 슬라이더 L1(청사진 제도 자) · 스크롤바 Z1 ·
후보 선별 R7(조용한 화면, `SelectPage` 한정).  근거 보고서는 claude.ai 아티팩트.
"""

from __future__ import annotations

import os
import re
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest

from aoi_verification.app.ui import theme

_ROOT = Path(__file__).resolve().parents[2]
_QSS = (_ROOT / "aoi_verification" / "app" / "ui" / "style.qss").read_text(encoding="utf-8")
_ASSETS = _ROOT / "aoi_verification" / "app" / "ui" / "assets"


# ── 그림 파일 ───────────────────────────────────────────────────────────
def test_every_qss_image_url_points_at_a_real_file():
    """QSS 의 `url(...)` 이 가리키는 파일이 없으면 Qt 는 **조용히** 아무것도 안 그린다 —
    체크박스가 켜져도 빈 칸으로 보인다."""
    urls = re.findall(r"url\(([^)]*)\)", theme.render_qss(_QSS))
    assert urls, "QSS 에 그림 url 이 하나도 없다 — 체크 · 화살표 규칙이 빠졌다"
    for u in urls:
        # ★ 따옴표로 감싼다 — 설치 경로의 띄어쓰기 · 괄호가 url( ) 을 끊는다.
        assert u.startswith('"') and u.endswith('"'), f"따옴표 없는 url: {u}"
        assert Path(u.strip('"')).is_file(), f"QSS 그림이 없다: {u}"


def test_asset_url_is_absolute_and_forward_slashed():
    """★ QSS 의 상대 url 은 **현재 작업 폴더** 기준이다 — bat 런처 위치에 따라 깨진다.
    Windows 역슬래시는 QSS 에서 이스케이프로 읽힌다."""
    a = theme.TOKENS["assets"]
    assert Path(a).is_absolute() and "\\" not in a, a


@pytest.mark.parametrize("name,token", [
    ("check.svg", "accent"),
    ("check_some.svg", "accent"),
    ("check_disabled.svg", "disabled_ink"),
    ("chevron_down.svg", "ink2"),
    ("chevron_down_disabled.svg", "disabled_ink"),
])
def test_svg_colors_follow_the_theme_tokens(name, token):
    """SVG 는 QSS 토큰을 읽지 못해 색을 박아 둔다 — 팔레트를 바꾸면 여기서 드러나게."""
    text = (_ASSETS / name).read_text(encoding="utf-8")
    colors = {c.upper() for c in re.findall(r"#[0-9A-Fa-f]{6}", text)}
    assert colors == {theme.TOKENS[token].upper()}, \
        f"{name} 색 {colors} ≠ ${token} {theme.TOKENS[token]}"


# ── 테두리 대신 음영(사용자 결정 2026-12-22) ─────────────────────────────
def _block(head: str) -> str:
    """``head`` 규칙들의 본문을 이어 붙인 것 — 같은 선택자가 둘로 나뉘어 있어도 본다."""
    parts = re.findall(re.escape(head) + r"\s*\{([^}]*)\}", "\n" + _QSS)
    assert parts, f"{head} 규칙이 없다"
    return "\n".join(parts)


@pytest.mark.parametrize("head", [
    '\nQPushButton', '\nQPushButton[role="ghost"]', '\nQPushButton[role="option"]',
    '\nQPushButton[role="segment"]', '\nQPushButton[role="slotTile"]',
    '\nQPushButton[role="rowAction"]', '\nQPushButton[role="chip"]'])
def test_plain_buttons_have_a_face_not_an_outline(head):
    """일반 · 고르는 버튼은 옅은 면이 버튼임을 말한다 — 회색 테두리를 되살리지 않는다."""
    body = _block(head)
    assert "_fill" in body, body
    assert "$line" not in body, body


@pytest.mark.parametrize("role", ["option", "segment", "slotTile", "chip"])
def test_checked_choice_uses_the_strong_face(role):
    """고른 쪽은 밝기로도 구별된다(색조만으로는 흐린 모니터에서 헷갈린다 — 독립 검토 지적)."""
    assert "$selected_fill" in _block(f'QPushButton[role="{role}"]:checked')


def test_review_rows_keep_one_border_width():
    """줄 상태가 바뀌어도 내용이 밀리지 않게 허용 초과 줄도 1px 자리를 둔다(독립 검토 지적)."""
    assert "border: 1px solid transparent" in _block('QFrame[rowState="over"]')


def test_inputs_keep_their_outline():
    """입력칸 테두리는 남긴다 — 흰 칸만으로는 입력하는 곳인지 알아보기 어렵다."""
    assert "$line_strong" in _block("QLineEdit, QComboBox, QSpinBox, QDoubleSpinBox")


# ── 허용 오차: 입력만 ────────────────────────────────────────────────────
pytest.importorskip("PyQt6.QtWidgets")

from PyQt6.QtCore import QPoint, QPointF, Qt                     # noqa: E402
from PyQt6.QtGui import QWheelEvent                              # noqa: E402
from PyQt6.QtTest import QTest                                   # noqa: E402
from PyQt6.QtWidgets import (QApplication, QCheckBox, QComboBox,  # noqa: E402
                             QPushButton, QVBoxLayout, QWidget)

from aoi_verification.app.ui.widgets.no_wheel_slider import InputOnlyDoubleSpinBox  # noqa: E402


def _spin(qapp):
    s = InputOnlyDoubleSpinBox()
    s.setRange(10.0, 5000.0)
    s.setDecimals(0)
    s.setValue(200.0)
    s.show()
    s.setFocus()
    qapp.processEvents()
    return s


@pytest.mark.parametrize("key", [Qt.Key.Key_Up, Qt.Key.Key_Down,
                                 Qt.Key.Key_PageUp, Qt.Key.Key_PageDown])
def test_tolerance_keys_do_not_step(qapp, key):
    s = _spin(qapp)
    QTest.keyClick(s, key)
    assert s.value() == 200.0, f"{key} 가 값을 바꿨다"
    s.deleteLater()


def test_tolerance_wheel_does_not_step(qapp):
    s = _spin(qapp)
    pos = QPointF(s.rect().center())
    ev = QWheelEvent(pos, QPointF(s.mapToGlobal(pos.toPoint())), QPoint(0, 0),
                     QPoint(0, 120), Qt.MouseButton.NoButton, Qt.KeyboardModifier.NoModifier,
                     Qt.ScrollPhase.NoScrollPhase, False)
    QApplication.sendEvent(s, ev)
    assert s.value() == 200.0
    s.deleteLater()


def test_tolerance_typing_still_works(qapp):
    s = _spin(qapp)
    s.lineEdit().selectAll()
    QTest.keyClicks(s, "350")
    QTest.keyClick(s, Qt.Key.Key_Return)
    assert s.value() == 350.0
    s.deleteLater()


def test_setup_tolerance_row_has_no_step_buttons(styled_qapp):
    from aoi_verification.app.ui.pages import setup_page as sp
    page = sp.SetupPage()
    try:
        assert isinstance(page.coord_tol_spin, InputOnlyDoubleSpinBox)
        assert not hasattr(page, "tol_minus_btn") and not hasattr(page, "tol_plus_btn")
        assert not page._tol_row.findChildren(QPushButton), "허용 오차 줄에 버튼이 남았다"
    finally:
        page.deleteLater()


# ── 체크박스: 비활성이어도 켜짐 · 꺼짐이 갈린다 ─────────────────────────
def _grab_indicator(qapp, checked: bool, enabled: bool):
    host = QWidget()
    host.setStyleSheet(theme.render_qss(_QSS))
    lay = QVBoxLayout(host)
    cb = QCheckBox("교차검증", host)
    cb.setChecked(checked)
    cb.setEnabled(enabled)
    lay.addWidget(cb)
    host.show()
    for _ in range(6):
        qapp.processEvents()
    img = cb.grab().toImage()
    host.deleteLater()
    side = theme.PROFILE.check_sz + 4
    return [img.pixelColor(x, y).name() for y in range(min(side, img.height()))
            for x in range(min(side, img.width()))]


def test_disabled_checkbox_still_shows_its_state(qapp):
    """예전엔 켜짐 + 사용 불가와 꺼짐 + 사용 불가가 픽셀까지 같았다(캡처 실측)."""
    assert _grab_indicator(qapp, True, False) != _grab_indicator(qapp, False, False)


def test_checked_checkbox_draws_a_check_mark(qapp):
    """켜짐이 '칸이 칠해짐' 이 아니라 **체크 표시**로 보인다 — 청사진 픽셀이 생긴다."""
    acc = theme.TOKENS["accent"].lstrip("#")
    ar, ag, ab = (int(acc[i:i + 2], 16) for i in (0, 2, 4))

    def near(name):
        r, g, b = (int(name[i:i + 2], 16) for i in (1, 3, 5))
        return abs(r - ar) <= 24 and abs(g - ag) <= 24 and abs(b - ab) <= 24
    px = _grab_indicator(qapp, True, True)
    on = sum(near(c) for c in px)
    off = sum(near(c) for c in _grab_indicator(qapp, False, True))
    assert on > off + 10, f"켜짐에 체크가 안 보인다 (청사진 픽셀 {on} vs 꺼짐 {off})"
    # 예전 모양(칸 전체를 청사진으로 칠함)이 아니라 **선**이어야 한다.
    assert on < len(px) * 0.4, f"칸이 통째로 칠해졌다 (청사진 픽셀 {on}/{len(px)})"


# ── 드롭다운: 목록이 스타일 대리자로 넉넉히 그려진다 ───────────────────
def test_combo_popup_rows_are_styled(qapp):
    """★ `::item` 규칙이 없으면 Qt 는 목록을 기본 대리자로 그려 줄 높이 · 패딩 · 올림
    색이 전부 무시된다(실측 23px)."""
    host = QWidget()
    host.setStyleSheet(theme.render_qss(_QSS))
    lay = QVBoxLayout(host)
    c = QComboBox(host)
    c.addItems(["W7548304XYG4", "W7548306XYA2"])
    lay.addWidget(c)
    host.show()
    qapp.processEvents()
    c.showPopup()
    qapp.processEvents()
    try:
        assert c.view().sizeHintForRow(0) >= 30, c.view().sizeHintForRow(0)
    finally:
        c.hidePopup()
        host.deleteLater()
