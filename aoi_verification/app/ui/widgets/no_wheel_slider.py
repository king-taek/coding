"""마우스 휠로 값이 바뀌지 않는 **슬라이더** · 입력 전용 **스핀박스** + 실제로 보이는 포커스 링.

드래그/클릭/키보드 입력은 정상 동작하고, 휠 이벤트만 무시한다.  스크롤 영역
안에 두어도 휠은 슬라이더가 아니라 스크롤로 전달된다.

포커스 링을 왜 여기서 직접 그리는가:

- Qt 스타일시트는 슬라이더 **서브컨트롤**에 ``:focus`` 를 지원하지 않는다
  (``QSlider::handle:horizontal:focus`` 는 무시된다 — 포커스는 위젯 상태이지
  서브컨트롤 상태가 아니다).
- 위젯 자체에 ``QSlider:focus { border: … }`` 를 줘도 서브컨트롤이 스타일링된
  슬라이더에서는 렌더되지 않는다(실측).
- 핸들 색만 바꾸는 방식도 못 쓴다: 핸들 왼쪽은 채운 트랙(``accent``)이라
  포커스색이 1.23:1 로 묻힌다 — 채운 primary 버튼에서 겪은 것과 같은 함정.

그래서 ``paintEvent`` 뒤에 링을 한 겹 덧그린다.  링은 위젯 테두리를 따라가므로
**카드 면**(``panel``) 위에 앉고, 거기서 ``focus`` 는 8.0:1 이다.
"""

from __future__ import annotations

from PyQt6.QtCore import QRectF, Qt, pyqtSignal
from PyQt6.QtGui import QColor, QPainter, QPen
from PyQt6.QtWidgets import (QAbstractSpinBox, QDoubleSpinBox, QHBoxLayout,
                             QLabel, QSlider, QWidget)

from .. import theme


class NoWheelSlider(QSlider):
    """휠 이벤트를 무시하고, 포커스 시 위젯 테두리에 링을 그리는 ``QSlider``."""

    def wheelEvent(self, event):  # noqa: N802
        event.ignore()

    def paintEvent(self, event):  # noqa: N802
        super().paintEvent(event)
        if not self.hasFocus():
            return
        w = max(0, theme.PROFILE.focus_ring_px)
        if not w:
            return
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        pen = QPen(QColor(theme.FOCUS))
        pen.setWidth(w)
        p.setPen(pen)
        p.setBrush(Qt.BrushStyle.NoBrush)
        half = w / 2.0
        r = theme.PROFILE.radius_sm
        p.drawRoundedRect(
            QRectF(half, half, self.width() - w, self.height() - w), r, r)
        p.end()


class InputOnlyDoubleSpinBox(QDoubleSpinBox):
    """**입력으로만** 값이 바뀌는 ``QDoubleSpinBox`` — 휠 · ↑↓ · PageUp/Down 증감이 없다.

    ★ 휠을 막는 이유: 기본 스핀박스는 **포커스가 없어도** 커서가 위에 있으면 휠로 값이
    바뀐다.  허용 오차는 판정 기준이라, 스크롤 영역 안에서 화면을 훑으려고 굴린 휠
    3노치가 허용 오차를 통째로 바꾸고 그것이 배지·prefs·실제 검증 런까지 따라갔다(실측).
    `SwitchRow` 의 스크롤 제스처 문제와 같은 계열 — 훑는 동작이 설정을 바꿔선 안 된다.

    ★ 키 증감도 끈다(사용자 결정 2026-12-02 — 옆의 −/+ 버튼과 함께 '입력만 가능하도록').
    ``stepEnabled`` 가 아무 방향도 허락하지 않으면 Qt 는 키 · 휠 · 버튼 어떤 경로로도
    ``stepBy`` 를 부르지 않는다.  타이핑 · 붙여넣기는 그대로다.
    """

    def wheelEvent(self, event):  # noqa: N802
        event.ignore()

    def stepEnabled(self):  # noqa: N802
        return QAbstractSpinBox.StepEnabledFlag.StepNone


class SizeRow(QWidget):
    """'사진 크기' 한 줄 — 이름표 · 휠 안 먹는 슬라이더 · 'N px' 값(점검 S10 1단계).

    선별 · 매칭 · 매치 검토 · 여러 장 고르기가 같은 줄을 따로 만들던 것을 한 벌로 모았다.
    공유 규약: 스텝 20 · 페이지 80, 누를 때만 포커스(시작부터 포커스 테두리가 뜨지 않게),
    값 라벨은 모노 보조색 · 폭 64 · 오른쪽 정렬(자릿수가 바뀌어도 숫자 끝이 흔들리지 않게).
    범위 · 길이는 화면마다 용도가 달라 부르는 쪽이 정한다(``slider_w`` 0 = 남는 폭을 다 씀)."""

    valueChanged = pyqtSignal(int)

    def __init__(self, lo: int, hi: int, value: int, *, label: str = "",
                 slider_w: int = 0, parent=None) -> None:
        super().__init__(parent)
        lay = QHBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(8)
        if not label:
            from ... import i18n
            label = i18n.KO.IMAGE_SIZE_LABEL
        self.label = QLabel(label, self)
        self.label.setProperty("role", "muted")
        self.slider = NoWheelSlider(Qt.Orientation.Horizontal, self)
        self.slider.setFocusPolicy(Qt.FocusPolicy.ClickFocus)
        self.slider.setRange(int(lo), int(hi))
        self.slider.setValue(int(value))
        self.slider.setSingleStep(20)
        self.slider.setPageStep(80)
        self.value_label = QLabel(f"{self.slider.value()} px", self)
        self.value_label.setProperty("role", "monoMuted")
        self.value_label.setFixedWidth(64)
        self.value_label.setAlignment(Qt.AlignmentFlag.AlignRight
                                      | Qt.AlignmentFlag.AlignVCenter)
        lay.addWidget(self.label)
        if slider_w > 0:
            self.slider.setFixedWidth(int(slider_w))
            lay.addWidget(self.slider)
        else:
            lay.addWidget(self.slider, stretch=1)
        lay.addWidget(self.value_label)
        self.slider.valueChanged.connect(self._on_value)

    def _on_value(self, value: int) -> None:
        self.value_label.setText(f"{value} px")
        self.valueChanged.emit(int(value))
