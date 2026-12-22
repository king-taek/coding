"""공용 버튼 — role 속성으로 QSS 가 스타일링, 프레스 시 살짝 눌려 들어간다."""

from __future__ import annotations

from PyQt6.QtCore import QPropertyAnimation, Qt

from .. import theme
from ..input_mode import QuietFocusButton


class NeonButton(QuietFocusButton):
    """role 속성 기반 색상 분기(QSS).  색/보더는 전부 style.qss 가 칠한다.

    '도면' 은 무광 제도 시트라 글로우를 쓰지 않는다 — 프레스 피드백은 레이아웃을
    건드리지 않는 그리기 이펙트(살짝 작아지고 어두워짐, 14안)로.
    """

    def __init__(self,
                 text: str = "",
                 role: str = "default",
                 parent=None) -> None:
        super().__init__(text, parent)
        self.setProperty("role", role)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self._press_anim = None
        self._press_eff = None
        self.setMinimumHeight(theme.PROFILE.control_h)

    # ------------------------------------------------------------------
    def _press_feedback(self, pressed: bool) -> None:
        """프레스 촉각 피드백 — 0.97배로 눌려 들어가며 어두워진다(레이아웃 불변, 14안).

        예전 opacity 0.92 딥은 눌렸는지 거의 안 보였다(실제 화면 녹화 비교)."""
        from .. import motion
        # 세그먼트는 고른 면이 옆 칸으로 미끄러진다 — 줄었다 커지는 효과까지 겹치면 튄다.
        if not motion.enabled() or self.property("role") == "segment":
            return
        if self._press_eff is None:
            self._press_eff = motion.PressEffect(self)
            self.setGraphicsEffect(self._press_eff)
        # ★ 애니메이션 객체를 **하나만 만들어 재사용**한다.  예전엔 누를 때마다 새로
        #   만들어 버튼에 붙였고(press/release 2개), 정지만 할 뿐 지우지는 않아 자주
        #   누르는 버튼 아래에 죽은 QObject 가 세션 내내 쌓였다.
        anim = self._press_anim
        if anim is None:
            anim = QPropertyAnimation(self._press_eff, b"progress", self)
            anim.setEasingCurve(motion.EASE_PRIMARY)
            # ★ 연결은 생성 시 한 번만 — 재사용하며 매번 연결하면 N번 발화한다.
            anim.finished.connect(self._on_press_anim_finished)
            self._press_anim = anim
        anim.stop()
        # ★ 이펙트는 `_clear_press_effect` 가 파괴하므로, 새로 만들어졌으면 대상을
        #   다시 물려야 한다 — 안 하면 죽은 대상을 몰아 딥이 아예 안 보인다.
        if anim.targetObject() is not self._press_eff:
            anim.setTargetObject(self._press_eff)
        # ★ `setStartValue` 를 부르지 마라.  비워 두면 Qt 가 start() 시점의 **현재
        #   진행값** 에서 출발한다 — 연타해도 딥이 튀지 않는 이유가 이것이다.
        anim.setEndValue(1.0 if pressed else 0.0)
        anim.setDuration(motion.DUR_PRESS_IN if pressed else motion.DUR_PRESS_OUT)
        self._releasing = not pressed
        anim.start()

    def _on_press_anim_finished(self) -> None:
        # 되돌아오는 애니메이션이 끝났을 때만 이펙트를 뗀다(딥이 들어갈 때는 유지).
        if getattr(self, "_releasing", False):
            self._clear_press_effect()

    def _clear_press_effect(self) -> None:
        """눌림이 0 으로 돌아왔으면 이펙트를 **떼어 낸다**(#렉).

        그래픽 이펙트가 붙은 위젯은 값이 1.0(무변화)이어도 다시 그릴 때마다 오프스크린
        픽스맵을 거친다.  떼지 않으면 세션 동안 '한 번이라도 누른 모든 버튼'이 영구히
        느린 경로로 남는다.  다음 프레스에서 lazy 로 다시 만들어지므로 딥은 그대로다.
        (중간에 다시 눌려 값이 0 이 아니면 손대지 않는다 — 진행 중인 딥을 지우면
        버튼이 깜빡인다.)"""
        eff = self._press_eff
        if eff is None:
            return
        try:
            if eff.progress > 0.001:
                return
            self.setGraphicsEffect(None)     # 이펙트 소유권은 위젯 → 여기서 파괴된다
        except RuntimeError:
            pass
        self._press_eff = None
        # ★ `_press_anim` 은 지우지 않는다 — 재사용 슬롯이다(다음 프레스에서 대상만
        #   새 이펙트로 다시 문다).  여기서 None 으로 만들면 매번 새로 생성돼 다시 쌓인다.

    def drop_press_effect(self) -> None:
        """딥이 돌아오는 중이어도 이펙트를 바로 뗀다 — 부모가 자기 이펙트(페이드)를 씌우기
        직전에 부른다.  이펙트가 겹치면 Qt 가 'one painter at a time' 을 내며 그 프레임을
        못 그린다(검증 장비 줄 ✕ → 줄 접기, P15A)."""
        if self._press_anim is not None:
            self._press_anim.stop()
        if self._press_eff is not None:
            try:
                self.setGraphicsEffect(None)
            except RuntimeError:
                pass
            self._press_eff = None

    def mousePressEvent(self, e):  # noqa: N802
        self._press_feedback(True)
        super().mousePressEvent(e)

    def mouseReleaseEvent(self, e):  # noqa: N802
        self._press_feedback(False)
        super().mouseReleaseEvent(e)

    # 키보드로 눌러도 같은 눌림을 보인다 — 전에는 마우스로 누를 때만 있었다(모션 검토 2026-12-22).
    # Space 는 Qt 가 누르는 동안 버튼을 내려 두므로 누름 · 뗌에 맞추고, Enter 는 그 자리에서 바로
    # 눌리므로(뗌이 다른 창으로 갈 수 있다) 잠깐 들어갔다가 스스로 돌아온다.
    def keyPressEvent(self, e):  # noqa: N802
        if not e.isAutoRepeat():
            if e.key() in (Qt.Key.Key_Space, Qt.Key.Key_Select):
                self._key_down = True
                self._press_feedback(True)
            elif e.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter) and (self.autoDefault() or self.isDefault()):
                from .. import deferred, motion
                self._key_down = True
                self._press_feedback(True)
                deferred.call_later(self, motion.DUR_PRESS_IN, self._release_key_press)
        super().keyPressEvent(e)

    def keyReleaseEvent(self, e):  # noqa: N802
        if not e.isAutoRepeat() and e.key() in (Qt.Key.Key_Space, Qt.Key.Key_Select):
            self._release_key_press()
        super().keyReleaseEvent(e)

    def focusOutEvent(self, e):  # noqa: N802
        self._release_key_press()          # 누른 채 포커스가 떠나면 뗌이 오지 않는다
        super().focusOutEvent(e)

    def _release_key_press(self) -> None:
        if getattr(self, "_key_down", False):
            self._key_down = False
            self._press_feedback(False)

    # role 변경 시 QSS 재적용 ---------------------------------------------
    def setRole(self, role: str) -> None:
        self.setProperty("role", role)
        self.style().unpolish(self)
        self.style().polish(self)


def chip_button(text: str = "", parent=None, *, checked: bool = False) -> NeonButton:
    """켜고 끄는 작은 칩 한 벌(점검 S19) — 켜짐 = 파란 면 · 짙은 파란 글자.

    보고서 사진 크기 · Overkill 'Defect/Overkill' · 'Defect 표시' · 분류 가져오기 · GL 'ROI 별로 보기'
    가 화면마다 다른 이름표 · 높이로 따로 그리던 것을 모았다.  칩은 마우스로만 누른다(포커스 없음) —
    키보드 순서에 작은 칩이 끼어 시트 기본 단추로 가는 길을 늘리지 않게.  높이는 QSS ``chip`` 이 정한다."""
    b = NeonButton(text, role="chip", parent=parent)
    b.setMinimumHeight(0)               # 공통 버튼 높이(control_h) 대신 QSS 의 칩 높이
    b.setCheckable(True)
    b.setChecked(checked)
    b.setAutoDefault(False)
    b.setFocusPolicy(Qt.FocusPolicy.NoFocus)
    return b
