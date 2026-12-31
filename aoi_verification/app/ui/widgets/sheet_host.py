"""앱 **내부** 창(시트) — 별도 OS 창으로 뜨던 모든 팝업을 프로그램 안에서 띄운다.

사용자 요청: "켜지는 모든 팝업은 새로운 창이 아니라 프로그램 내에서 켜지는 창으로".
바꾼 것과 남긴 것:

- 바꿈: ``QMessageBox`` 정적 호출(확인·경고·오류·질문)과 ``QDialog.exec()``.
- **남김**: ``QFileDialog``.  폴더/파일 선택은 앱의 팝업이 아니라 **OS 파일 브라우저**다.
  앱 안에 다시 만들면 네트워크 경로·경로 직접 입력·최근 위치를 잃는다(사용자 결정).

설계 규칙(어긋나면 앱이 멈추거나 죽는다):

1. **동기 의미를 유지한다.**  호출부는 ``if dlg.exec() == Accepted:`` 처럼 결과를 그
   자리에서 쓴다.  그래서 :func:`run` 은 중첩 ``QEventLoop`` 를 돌려 ``exec()`` 과 같은
   의미를 준다 — 호출부를 콜백으로 뒤집지 않는다(뒤집으면 모든 호출부가 위험한 변경이 된다).
2. **폴백을 반드시 남긴다.**  호스트(메인 창)를 못 찾으면 네이티브 ``QMessageBox``/
   ``exec()`` 로 돌아간다.  초기화 중 팝업·단위 테스트·창 밖 컨텍스트에서도 앱이 계속
   동작해야 한다.  구조 변경이 '아무것도 안 뜨는' 경로를 만들면 안 된다.
3. **시트는 쌓인다.**  다이얼로그 안에서 다이얼로그를 여는 곳이 5곳 있다(후보 뷰어 등).
   스택으로 관리하고 스크림은 맨 아래 한 겹만 그린다.
4. **입력은 맨 위 시트만 받는다.**  뒤 페이지를 ``setEnabled(False)`` 로 죽이지 않는다 —
   비활성 QSS(점선 테두리·회색 글자)가 반투명 스크림 아래로 비쳐 '고장난 화면'이 된다.
   대신 오버레이가 마우스를 막고, 앱 이벤트 필터가 시트 밖으로 가는 키를 버린다.
5. **애니메이션 소유권 규칙**(``motion`` 모듈 주석과 동일): 부모 있는
   ``QPropertyAnimation`` 만 쓰고 ``DeleteWhenStopped`` 는 쓰지 않는다.  tick 이 죽은
   객체로 들어가면 파이썬 예외가 아니라 세그폴트다(전례 3건).
"""

from __future__ import annotations

from typing import Optional

from PyQt6 import sip
from PyQt6.QtCore import (QEvent, QEventLoop, QObject, QPoint, QPointF,
                          QPropertyAnimation, QRect, QSize, Qt,
                          QVariantAnimation, pyqtSignal)
from PyQt6.QtGui import QColor, QCursor, QPainter, QPen
from PyQt6.QtWidgets import (QAbstractButton, QApplication, QDialog, QFrame,
                             QGraphicsOpacityEffect, QGridLayout, QHBoxLayout,
                             QLabel, QMessageBox, QScrollArea, QSizePolicy,
                             QVBoxLayout, QWidget)

from ..teardown import tolerate_teardown
from ... import i18n
from .. import motion, theme
from .neon_button import NeonButton
from . import popup_layout

# 시트가 창 안에서 차지할 최대 비율 — 뷰어는 거의 꽉, 메시지는 내용만큼.
_MARGIN_PX = 24
_VIEWER_MARGIN_PX = 8
_MSG_MIN_W = 360
_MSG_MAX_W = 560
_SHEET_MIN_W = 280       # sizeHint 가 유효하지 않을 때의 하한(0×0 시트 방지)
_SHEET_MIN_H = 140


class _Scrim(QWidget):
    """시트 뒤를 덮는 반투명 막(``theme.SCRIM_RGBA``) — 로딩 막보다 옅다.

    알파에 ``_fade`` 를 곱해 그린다(``widgets/loading_overlay.py`` 의 막과 같은
    방식).  들어올 때는 그 값을 0→1 로 트윈해 어둠이 **슬램하지 않게** 하고, 나갈
    때는 트윈하지 않는다 — 퇴장은 :meth:`SheetHost._close` 가 닫는 그 프레임에
    ``hide()`` 로 끝낸다(사용자 결정: 팝업이 사라지는 순간 화면이 같이 밝아진다).
    """

    def __init__(self, parent: QWidget) -> None:
        super().__init__(parent)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, False)
        self.setAutoFillBackground(False)
        self._fade = 1.0
        self._fade_anim: Optional[QVariantAnimation] = None

    def fade_in(self) -> None:
        """어둠을 0→1 로 트윈한다.  모션이 꺼져 있으면 즉시 최대 어둠."""
        if not motion.enabled():
            self._set_fade(1.0)
            return
        anim = self._fade_anim
        if anim is None:
            # 열 때마다 새로 만들면 자식 애니메이션이 세션 내내 쌓인다 — 하나를
            # 재사용한다.  tick 이 건드리는 것은 자기 **부모**(이 스크림)뿐이다.
            anim = QVariantAnimation(self)
            anim.setStartValue(0.0)
            anim.setEndValue(1.0)
            anim.setEasingCurve(motion.EASE_PRIMARY)
            anim.valueChanged.connect(self._set_fade)
            self._fade_anim = anim
        anim.stop()
        anim.setDuration(motion.DUR_SHEET // 2)
        self._set_fade(0.0)
        anim.start()

    def _set_fade(self, value) -> None:
        self._fade = max(0.0, min(1.0, float(value)))
        self.update()

    def paintEvent(self, event):  # noqa: N802
        p = QPainter(self)
        r, g, b, a = theme.SCRIM_RGBA
        p.fillRect(self.rect(), QColor(r, g, b, int(a * self._fade)))


class _CloseIcon(NeonButton):
    """제목줄의 닫기 — '닫기' 글자 대신 ✕ 하나(현택님 2026-11-24, P7a).

    ★ 글자 '✕'(U+2715)는 앱 글꼴(NanumSquare)에 **없다**(실측: 동봉 8개 파일 모두) —
    PC 마다 다른 대체 글꼴로 그려져 모양이 달라진다.  그래서 선 두 개를 직접 그린다.
    면·테두리·포커스 링은 QSS(``rowAction``)가 칠하고, 이름·툴팁은 '닫기' 다."""

    SIZE = 30

    def __init__(self, parent: QWidget) -> None:
        super().__init__("", role="rowAction", parent=parent)
        self.setFixedSize(self.SIZE, self.SIZE)
        self.setAccessibleName(i18n.KO.MSG_BTN_CLOSE)
        self.setToolTip(i18n.KO.MSG_BTN_CLOSE)

    def paintEvent(self, event):  # noqa: N802
        super().paintEvent(event)
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setPen(QPen(QColor(theme.INK if self.underMouse() else theme.INK2), 1.6,
                      Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
        c = QPointF(self.width() / 2, self.height() / 2)
        r = 5.0
        p.drawLine(c + QPointF(-r, -r), c + QPointF(r, r))
        p.drawLine(c + QPointF(-r, r), c + QPointF(r, -r))
        p.end()


class _SheetFrame(QWidget):
    """시트 껍데기 — **제목줄(제목 + ✕)** 과 테두리.

    창 안으로 들어오면 OS 타이틀바가 없다.  그것이 하던 두 가지(무슨 팝업인지 알려주기,
    닫기)를 대신하지 않으면 '정체를 모르고 닫을 수도 없는' 시트가 된다 — 특히 자체 닫기
    버튼이 없는 뷰어에서 치명적이다."""

    close_requested = pyqtSignal()

    def __init__(self, parent: QWidget, title: str, *, compact: bool = False) -> None:
        super().__init__(parent)
        self.setProperty("role", "sheet")
        # 창 전체를 쓰는 보기(크게 보기 등)는 예전 그대로 — 사진 자리를 아낀다.
        self.setProperty("compact", compact)
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)   # 둥근 면은 이 껍데기가 그린다
        v = QVBoxLayout(self)
        v.setContentsMargins(1, 1, 1, 1)     # 테두리 1px 만 남기고 내용은 꽉
        v.setSpacing(0)

        bar = QWidget(self)
        bar.setProperty("role", "sheetBar")
        h = QHBoxLayout(bar)
        # 작은 창은 메시지 창(`_MessageSheet`)과 같은 안쪽 여백 — 왼쪽 24 · 위 20.
        h.setContentsMargins(*((14, 8, 8, 8) if compact else (24, 16, 16, 4)))
        h.setSpacing(8)
        lbl = QLabel(title, bar)
        lbl.setProperty("role", "sheetTitle")
        h.addWidget(lbl)
        h.addStretch(1)
        btn = _CloseIcon(bar)
        btn.clicked.connect(self.close_requested.emit)
        h.addWidget(btn)
        v.addWidget(bar)
        self._bar = bar
        self._close_btn = btn

        self._body = QVBoxLayout()
        # 내용 창들의 안쪽 여백이 16 이라 8 을 더하면 제목과 같은 24 에서 시작한다.
        self._body.setContentsMargins(*((0, 0, 0, 0) if compact else (8, 0, 8, 4)))
        v.addLayout(self._body, 1)

    def set_close_visible(self, visible: bool) -> None:
        """제목줄의 ✕ 만 감춘다 — 자기 [취소] 가 있는 작은 팝업(``POPUP_SMALL``)용."""
        self._close_btn.setVisible(visible)

    def set_bar_visible(self, visible: bool) -> None:
        """제목줄을 감춘다/되돌린다 — '내용만 남기는' 보기(맵 전체화면)용.

        ★ 감추면 **닫기 ✕ 도 같이 사라진다**.  부르는 쪽이 다른 나가기 경로(ESC·떠
        있는 버튼)를 반드시 함께 제공해야 한다 — 이 모듈 docstring 의 '정체를 모르고
        닫을 수도 없는 시트' 를 스스로 만들지 않기 위해서다."""
        self._bar.setVisible(visible)

    def set_content(self, w: QWidget) -> None:
        w.setParent(self)
        w.setWindowFlags(Qt.WindowType.Widget)
        self._body.addWidget(w)
        self._content = w

    def sizeHint(self) -> QSize:  # noqa: N802
        """제목줄 + **내용이 원하는 크기**.

        ★ 이걸 안 주면 시트가 내용보다 작게 열린다.  ``_place`` 는 root(=이 프레임)의
        ``sizeHint`` 만 보는데, 기본 구현은 레이아웃이 계산한 값을 쓰고 그 값은 내용
        위젯이 ``sizeHint()`` 를 오버라이드해 요구한 높이를 그대로 반영하지 못했다
        (슬롯 선택 창 실측: 내용은 624px 를 원하는데 프레임은 392px 를 보고했고, 그
        결과 그리드가 두어 줄만 보였다).  내용의 요구를 직접 얹어 전달한다."""
        base = super().sizeHint()
        content = getattr(self, "_content", None)
        if content is None:
            return base
        try:
            ch = content.sizeHint()
        except RuntimeError:
            return base
        if not ch.isValid():
            return base
        bar_h = self.layout().itemAt(0).widget().sizeHint().height()
        margins = self.layout().contentsMargins() + self._body.contentsMargins()
        return QSize(
            max(base.width(), ch.width() + margins.left() + margins.right()),
            max(base.height(),
                ch.height() + bar_h + margins.top() + margins.bottom()),
        )


#: 자기 [취소] 버튼을 가진 **작은** 대화상자가 켜 두는 클래스 속성 — 시트 제목줄 ✕ 를 뺀다.
POPUP_SMALL_ATTR = "POPUP_SMALL"


class SheetHost(QWidget):
    """메인 창 안에서 시트를 띄우는 호스트.  창 크기를 따라간다.

    ``LoadingOverlay`` 와 같은 방식으로 부모를 추종한다(부모에 이벤트 필터 → Resize).
    """

    def __init__(self, parent: QWidget) -> None:
        super().__init__(parent)
        self._scrim = _Scrim(self)
        self._stack: list[dict] = []          # [{widget, loop, prev_parent, prev_flags}]
        # 퇴장 중인 시트의 스냅샷(QLabel) — 원본 위젯과 생명주기를 분리해 둔다.
        self._ghosts: list[QLabel] = []
        self._app_filter_on = False
        self.hide()
        parent.installEventFilter(self)

    # -- 배치 ----------------------------------------------------------
    @tolerate_teardown
    def eventFilter(self, obj, event) -> bool:  # noqa: N802
        etype = event.type()
        if obj is self.parent() and etype == QEvent.Type.Resize:
            self._cover_parent()
            return super().eventFilter(obj, event)
        if not self._stack:
            return super().eventFilter(obj, event)
        # 시트가 스스로 숨거나 닫히면(accept/reject 없이) 루프를 끝내야 한다 —
        # 안 끝나면 중첩 이벤트 루프가 남아 앱이 그 자리에서 굳는다.
        #
        # ★ ``Hide`` 는 시트 **자신이** 숨겨졌을 때(``isHidden()``)만 닫기로 친다.  창을
        #   최소화하면 Qt 가 자식 전체에 자발적 Hide 를 보내고, 부모가 숨으면 비자발적
        #   Hide 가 오는데 — 둘 다 '안 보일 뿐' 이지 닫힌 게 아니다.  예전엔 이것까지
        #   닫기로 받아 최소화→복원하면 열려 있던 팝업이 사라졌다(사용자 신고).
        if etype in (QEvent.Type.Close, QEvent.Type.Hide):
            for entry in list(self._stack):
                if entry["widget"] is obj:
                    if etype == QEvent.Type.Hide and not obj.isHidden():
                        break
                    if etype == QEvent.Type.Close:
                        event.ignore()       # 창을 파괴하지 않고 시트만 닫는다
                    self._close(entry)
                    return etype == QEvent.Type.Close
        elif etype in (QEvent.Type.Shortcut, QEvent.Type.KeyPress,
                       QEvent.Type.KeyRelease, QEvent.Type.ShortcutOverride):
            # ★ 맨 위 시트(또는 그 자손)가 아닌 수신자의 키는 버린다 — Tab 이 뒤 페이지로
            #   새 나가면 '보이지 않는 곳'에 포커스가 생겨 Enter 가 엉뚱한 것을 누른다.
            top = self._stack[-1]["root"]
            owner = self._owner_widget(obj)
            if owner is not None and self._is_within(owner, top):
                if etype == QEvent.Type.KeyPress and self._cycle_focus(top, event):
                    return True
                return super().eventFilter(obj, event)      # 맨 위 시트의 것
            if etype == QEvent.Type.Shortcut:
                # ★ 창 **자신**의 단축키는 통과시킨다 — F11 전체화면이 그것이고, 시트가
                #   열린 동안 사진을 화면 가득 보는 유일한 경로다
                #   (`test_f11_still_reaches_the_window_while_a_sheet_is_open`).
                #   페이지가 가진 단축키는 창이 아니므로 여기서 걸러진다.
                if owner is not None and owner is owner.window():
                    return super().eventFilter(obj, event)
                return True          # 소유를 못 풀면 막는다 — 새는 쪽이 더 나쁘다
            if owner is not None:
                if etype == QEvent.Type.KeyPress:
                    # 포커스가 이미 뒤에 가 있으면(마우스로 눌렀다 등) Tab 이 시트로 데려온다.
                    self._cycle_focus(top, event)
                return True
        return super().eventFilter(obj, event)

    @staticmethod
    def _owner_widget(obj) -> Optional[QWidget]:
        """이벤트 수신자가 **어느 위젯의 것인지** 돌려준다.

        ★ ``Shortcut`` 이벤트의 수신자는 위젯이 아니라 **``QShortcut`` 객체**다(실측).
          그래서 예전처럼 ``isinstance(obj, QWidget)`` 로 걸러 버리면 단축키만 **필터를
          그냥 통과**한다 — 목록에 ``Shortcut`` 을 넣어도 소용이 없다.  실제로 시트가
          열린 채 Stage 1 에서 →/← 를 누르면 **대화상자 뒤에서 사진이 결정됐다**
          (실측: 남은 4장 → 1장).  소유 위젯은 ``parent()`` 로 얻는다."""
        if isinstance(obj, QWidget):
            return obj
        parent = obj.parent() if hasattr(obj, "parent") else None
        return parent if isinstance(parent, QWidget) else None

    def _set_app_filter(self, on: bool) -> None:
        """앱 전역 필터는 **시트가 열려 있는 동안만** 건다.

        전역 필터는 마우스 이동까지 모든 이벤트를 받는다 — 평소에도 걸어 두면 앱 전체가
        조금씩 느려진다.  필요할 때만 켠다."""
        app = QApplication.instance()
        if app is None or on == self._app_filter_on:
            return
        if on:
            app.installEventFilter(self)
        else:
            app.removeEventFilter(self)
        self._app_filter_on = on

    @classmethod
    def _cycle_focus(cls, top: QWidget, event) -> bool:
        """Tab/Shift+Tab 을 맨 위 시트 **안에서만** 돌린다 — 처리했으면 True.

        ★ 키는 위에서 막지만 Tab 은 막기 **전에** 포커스를 옮긴다: Qt 는 창 전체의 포커스
        사슬을 따라가므로 시트의 마지막 버튼에서 Tab 을 누르면 뒤의 왼쪽 레일로 넘어갔고,
        그다음 키는 전부 버려져 키보드가 먹통이 됐다(실측: 크게 보기 → Tab 두 번).
        시트 안에 받을 위젯이 없으면 손대지 않는다(Qt 기본 동작)."""
        mods = event.modifiers() & ~(Qt.KeyboardModifier.ShiftModifier
                                     | Qt.KeyboardModifier.KeypadModifier)
        key = event.key()
        if key not in (Qt.Key.Key_Tab, Qt.Key.Key_Backtab) or mods:
            return False
        back = (key == Qt.Key.Key_Backtab
                or bool(event.modifiers() & Qt.KeyboardModifier.ShiftModifier))
        chain = cls._tab_chain(top)
        if not chain:
            return False
        cur = QApplication.focusWidget()
        if cur in chain:
            i = chain.index(cur)
            nxt = chain[(i - 1) % len(chain)] if back else chain[(i + 1) % len(chain)]
        else:
            nxt = chain[-1] if back else chain[0]
        nxt.setFocus(Qt.FocusReason.BacktabFocusReason if back
                     else Qt.FocusReason.TabFocusReason)
        return True

    @classmethod
    def _tab_chain(cls, top: QWidget) -> list:
        """``top`` 안에서 Tab 으로 갈 수 있는 위젯 — 창의 포커스 사슬 순서 그대로."""
        out: list = []
        node = top.nextInFocusChain()
        guard = 0
        while node is not None and node is not top and guard < 2000:
            guard += 1
            if (cls._is_within(node, top) and node.isVisible() and node.isEnabled()
                    and node.focusPolicy() & Qt.FocusPolicy.TabFocus
                    and node.focusProxy() is None):
                out.append(node)
            node = node.nextInFocusChain()
        return out

    @staticmethod
    def _is_within(w: QWidget, top: QWidget) -> bool:
        node: Optional[QWidget] = w
        depth = 0
        while node is not None and depth < 80:
            if node is top:
                return True
            node = node.parentWidget()
            depth += 1
        return False

    def _cover_parent(self) -> None:
        p = self.parentWidget()
        if p is None:
            return
        self.setGeometry(0, 0, p.width(), p.height())
        self._scrim.setGeometry(0, 0, self.width(), self.height())
        for entry in self._stack:
            self._place(entry["root"], entry["full_bleed"])

    def _place(self, w: QWidget, full_bleed: bool) -> None:
        m = _VIEWER_MARGIN_PX if full_bleed else _MARGIN_PX
        avail_w = max(160, self.width() - 2 * m)
        avail_h = max(120, self.height() - 2 * m)
        if full_bleed:
            ww, wh = avail_w, avail_h
        else:
            # ★ sizeHint 는 **유효하지 않을 수 있다**(레이아웃 없는 위젯은 (-1,-1)).
            #   그대로 쓰면 setGeometry 가 음수 폭을 무시해 시트가 0×0 으로 남아 화면에
            #   아무것도 안 뜬다 — 하한을 둔다.
            hint = w.sizeHint()
            ww = min(avail_w, max(hint.width(), w.minimumWidth(), _SHEET_MIN_W))
            wh = min(avail_h, max(hint.height(), w.minimumHeight(), _SHEET_MIN_H))
        w.setGeometry((self.width() - ww) // 2, (self.height() - wh) // 2, ww, wh)

    # -- 시트 열기/닫기 ------------------------------------------------
    def run(self, widget: QWidget, *, full_bleed: bool = False,
            chrome: Optional[bool] = None) -> int:
        """``widget`` 을 시트로 띄우고 닫힐 때까지 기다린다 — ``exec()`` 대체.

        ``QDialog`` 면 ``result()`` 를, 아니면 0 을 돌려준다.

        ★ ``chrome`` — 제목줄(제목 + ✕)을 씌운다.  창 안으로 들어오면 **OS 타이틀바가
        사라진다**: 창 제목(무슨 팝업인지)과 닫기 버튼을 그것이 제공했으므로, 그대로
        두면 '이게 뭔지 모르고 닫을 수도 없는' 시트가 생긴다.  기본값은 '창 제목이
        있으면 씌운다' — 스스로 제목을 그리는 메시지/선택 시트는 ``False`` 로 끈다."""
        if chrome is None:
            chrome = bool(widget.windowTitle())
        # 발원점은 **호스트를 띄우기 전에** 본다 — 띄운 뒤엔 커서 아래가 스크림이다.
        origin = self._origin_of(widget)
        # 시트가 미리 고른 포커스 자식 — 아래 부모 바꾸기가 지우므로 **먼저** 잡아 둔다.
        wanted = widget.focusWidget()
        prev_parent = widget.parentWidget()
        prev_flags = widget.windowFlags()
        frame: Optional[_SheetFrame] = None
        if chrome:
            frame = _SheetFrame(self, widget.windowTitle(), compact=full_bleed)
            frame.set_content(widget)
            # 작은 팝업은 제목줄 ✕ 를 뺀다 — 아래 [취소] 와 닫는 길이 둘이 되지 않게
            # (현택님 2026-11-24, P3–P6 A안).  Esc 는 그대로 `reject` 다.
            frame.set_close_visible(
                full_bleed or not getattr(widget, POPUP_SMALL_ATTR, False))
            # 다이얼로그의 ✕ 는 OS 창처럼 `reject` 로 간다 — `close()` 는 아래 필터가
            # 가로채 다이얼로그의 `reject` 를 건너뛰었다(미확정 선택을 묻는 창이 묻지
            # 않고 닫혔다).  Esc 와 같은 길이다.
            frame.close_requested.connect(
                widget.reject if isinstance(widget, QDialog) else widget.close)
            root: QWidget = frame
        else:
            widget.setParent(self)
            widget.setWindowFlags(Qt.WindowType.Widget)
            root = widget
        loop = QEventLoop()
        # 닫힌 뒤 포커스를 **연 자리**로 돌려준다 — 안 하면 Qt 가 사슬 맨 앞(왼쪽 레일)에
        # 포커스를 줘서 화살표가 레일을 돌았다.
        entry = {"widget": widget, "root": root, "frame": frame, "loop": loop,
                 "prev_parent": prev_parent, "prev_flags": prev_flags,
                 "full_bleed": full_bleed,
                 "prev_focus": QApplication.focusWidget()}
        self._stack.append(entry)

        done: list[int] = []        # 창이 루프 안에서 지워지면 result() 를 못 부른다 — 끝난 값을 받아 둔다

        def finished(code, e=entry):
            done.append(code)
            self._close(e)
        if isinstance(widget, QDialog):
            widget.finished.connect(finished)
        self._set_app_filter(True)

        self._drop_ghosts()          # 직전 시트의 퇴장 잔상과 겹치지 않게
        # 직전 퇴장에서 켜 둔 '마우스 통과' 를 되돌린다(아래 `_close` 참조).
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, False)
        self._cover_parent()
        self.show()
        self.raise_()
        self._scrim.show()
        if len(self._stack) == 1:
            # 맨 아래 한 겹만 페이드인한다 — 시트 위에 시트를 열 때 다시 어둡게
            # 깜빡이면 '뒤로 갔다' 는 거짓 신호가 된다.
            self._scrim.fade_in()
        root.show()
        root.raise_()
        widget.show()
        self._place(root, full_bleed)
        self._focus_into(widget, wanted)
        self._enter(root, origin)
        try:
            loop.exec()                      # ★ exec() 과 같은 동기 의미
        finally:
            if isinstance(widget, QDialog):
                try:
                    # 함수로 끊는다 — 연결 손잡이로 끊으면 PyQt 가 남의 연결까지 지웠다(뒤 화면 단축키가 죽음, 6.12.2).
                    widget.finished.disconnect(finished)
                except (TypeError, RuntimeError):
                    pass
        if not isinstance(widget, QDialog):
            return 0
        if sip.isdeleted(widget):
            return done[-1] if done else 0
        return widget.result()

    # 시트가 아래에서 올라오는 거리.  ★ 불투명도만 바꾸면 '나타났다'는 사실만 전할 뿐
    # **어디서 왔는지**가 없어 툭 튀어나온 것처럼 읽힌다(사용자 지적).  위치와 불투명도를
    # 같은 시간·같은 곡선으로 **함께** 움직여야 한 덩어리로 떠오른다.
    ENTER_RISE_PX = 18

    #: 부르는 쪽이 '이 시트는 화면의 이 사각형에서 커져 나온다' 고 알려 주는 속성
    #: (전역 좌표 QRect).  검토 행의 '크게 보기' 가 행 사진 자리를 넘긴다(11안).
    ORIGIN_RECT_PROP = "sheetOriginRect"

    def _origin_of(self, widget: QWidget):
        """시트가 커져 나올 자리 — ``("rect", QRect)`` · ``("point", QPoint)`` · None.

        속성으로 받은 사각형이 1순위, 아니면 **방금 누른 버튼** 위의 커서 자리다.
        버튼 위가 아니면(단축키·자동 팝업) 발원점을 모르는 것이니 None — 그때는 예전처럼
        아래에서 올라온다(``DUR_SHEET``).  좌표는 호스트(=부모 창 전체) 기준."""
        if not motion.enabled():
            return None
        parent = self.parentWidget()
        if parent is None:
            return None
        rect = widget.property(self.ORIGIN_RECT_PROP)
        if isinstance(rect, QRect) and rect.isValid():
            return ("rect", QRect(parent.mapFromGlobal(rect.topLeft()), rect.size()))
        pos = QCursor.pos()
        node = QApplication.widgetAt(pos)
        depth = 0
        while node is not None and not isinstance(node, QAbstractButton) and depth < 3:
            node = node.parentWidget()
            depth += 1
        if not isinstance(node, QAbstractButton) or node.window() is not parent.window():
            return None
        local = parent.mapFromGlobal(pos)
        return ("point", local) if parent.rect().contains(local) else None

    def _enter(self, w: QWidget, origin=None) -> None:
        """시트 등장 — 발원점을 알면 거기서 커지며(04·11안), 모르면 아래에서 살짝
        올라오며 나타난다(불투명도 + 위치)."""
        if not motion.enabled():
            return
        if origin is not None and self._grow_from(w, origin):
            return
        eff = QGraphicsOpacityEffect(w)
        eff.setOpacity(0.0)
        w.setGraphicsEffect(eff)
        # tick 은 자기 부모(w)의 상태만 건드린다 — 형제를 건드리면 파괴 순서 함정에 빠진다.
        anim = QPropertyAnimation(eff, b"opacity", w)
        anim.setStartValue(0.0)
        anim.setEndValue(1.0)
        anim.setDuration(motion.DUR_SHEET)
        anim.setEasingCurve(motion.EASE_PRIMARY)
        anim.finished.connect(lambda: w.setGraphicsEffect(None))
        anim.start()

        # ★ `_place` 가 잡아 둔 **최종 위치**가 도착점이다.  창 크기가 바뀌면
        #   `_cover_parent` 가 다시 `_place` 를 불러 즉시 제자리로 스냅한다(그게 맞다).
        end = w.pos()
        start = QPoint(end.x(), end.y() + self.ENTER_RISE_PX)
        w.move(start)
        rise = QPropertyAnimation(w, b"pos", w)
        rise.setStartValue(start)
        rise.setEndValue(end)
        rise.setDuration(motion.DUR_SHEET)
        rise.setEasingCurve(motion.EASE_PRIMARY)
        rise.start()

    def _grow_from(self, w: QWidget, origin) -> bool:
        """``origin`` 에서 커지며 열린다.  못 하면 False(호출부가 기본 등장으로)."""
        r1 = w.geometry()
        if r1.width() <= 0 or r1.height() <= 0:
            return False
        kind, where = origin
        if kind == "rect":
            # 행 사진 자리 → 시트 자리.  배율 s0 로 줄인 시트의 가운데가 사진 가운데에
            # 오도록 고정점 o 를 푼다: o + s0·(c1 − o) = c0.
            s0 = where.width() / r1.width()
            if 0.0 < s0 < 0.95:
                c0 = QPointF(where.center() - r1.topLeft())
                c1 = QPointF(r1.width() / 2, r1.height() / 2)
                o = (c0 - c1 * s0) / (1.0 - s0)
                motion.grow_in(w, origin=o, scale_from=s0, opacity_from=0.35,
                               duration=motion.DUR_MORPH, easing=motion.EASE_MORPH)
                return True
            where = where.center()
        local = where - r1.topLeft()
        o = QPointF(min(max(local.x(), 0), r1.width()),
                    min(max(local.y(), 0), r1.height()))
        motion.grow_in(w, origin=o, scale_from=motion.SHEET_OPEN_SCALE,
                       rise_px=motion.SHEET_OPEN_RISE,
                       duration=motion.DUR_SHEET_OPEN)
        return True

    def _make_ghost(self, entry: dict) -> Optional[QLabel]:
        """닫기 직전 시트의 **스냅샷**을 호스트 소유 QLabel 로 떠서 돌려준다.

        퇴장 모션을 시트 위젯 자체에 걸면 안 된다 — ``WA_DeleteOnClose`` 다이얼로그는
        닫히는 즉시 파괴될 수 있고, 그러면 tick 이 죽은 C++ 객체로 들어가 세그폴트가
        난다(모듈 주석 5번의 전례).  그림만 남기고 원본은 곧바로 정리하면 생명주기가
        얽히지 않는다.  실패하면 None — 호출부가 애니메이션 없이 진행한다."""
        if not motion.enabled():
            return None
        root = entry.get("root")
        try:
            if root is None or not root.isVisible():
                return None
            pm = root.grab()
            if pm.isNull():
                return None
            ghost = QLabel(self)
            ghost.setPixmap(pm)
            ghost.setGeometry(root.geometry())
            ghost.show()
            ghost.raise_()
            return ghost
        except RuntimeError:
            return None

    def _fade_out_ghost(self, ghost: QLabel, *, then_hide_host: bool) -> None:
        """스냅샷을 살짝 작아지며 빠지게 하고, 마지막 시트였으면 끝난 뒤 호스트를 숨긴다.

        퇴장은 입장보다 짧게, **가속**으로(05안, ``motion.shrink_out``).  예전 감속
        페이드는 닫은 뒤에도 끝자락이 남아 있었다.  애니메이션은 ghost 를 부모로 가져
        ``DeleteWhenStopped`` 없이도 ghost 와 함께 정리된다."""

        def _done() -> None:
            try:
                if ghost in self._ghosts:
                    self._ghosts.remove(ghost)
                ghost.hide()
                ghost.deleteLater()
            except RuntimeError:
                pass
            # 애니메이션 도중 새 시트가 열렸으면 호스트를 숨기면 안 된다.
            # (스크림은 `_close` 가 이미 내렸다 — 여기서 다시 만지지 않는다.)
            if then_hide_host and not self._stack:
                self.setAttribute(
                    Qt.WidgetAttribute.WA_TransparentForMouseEvents, False)
                self.hide()

        self._ghosts.append(ghost)
        motion.shrink_out(ghost, on_done=_done)

    def _drop_ghosts(self) -> None:
        """남아 있는 퇴장 스냅샷을 즉시 치운다(새 시트가 열릴 때)."""
        for g in list(self._ghosts):
            try:
                g.hide()
                g.deleteLater()
            except RuntimeError:
                pass
        self._ghosts.clear()

    def _close(self, entry: dict) -> None:
        if entry not in self._stack:
            return
        self._stack.remove(entry)
        ghost = self._make_ghost(entry)
        w = entry["widget"]
        try:
            w.hide()
            w.setParent(entry["prev_parent"])
            w.setWindowFlags(entry["prev_flags"])
        except RuntimeError:
            pass                             # 이미 파괴됐다 — 되돌릴 것이 없다
        frame = entry.get("frame")
        if frame is not None:
            try:
                frame.hide()
                frame.deleteLater()
            except RuntimeError:
                pass
        if not self._stack:
            self._set_app_filter(False)
            # ★ 스크림은 **닫는 그 프레임에** 내린다.  잔상이 다 사라질 때까지 붙잡아
            #   두면 팝업이 이미 보이지 않는 ~80ms 동안 '아무것도 없는 어두운 화면'
            #   이 남았다가 마지막에 한 프레임으로 뚝 밝아진다(사용자 지적).
            self._scrim.hide()
            if ghost is not None:
                # 잔상은 계속 페이드아웃한다 — 그림이 얹힐 바닥(호스트)은 남기되,
                # 보이지 않는 전면 위젯이 클릭을 먹지 않게 마우스를 통과시킨다.
                self.setAttribute(
                    Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
                self._fade_out_ghost(ghost, then_hide_host=True)
            else:
                self.hide()
        else:
            if ghost is not None:
                self._fade_out_ghost(ghost, then_hide_host=False)
            top = self._stack[-1]["root"]
            top.raise_()
        self._restore_focus(entry)
        loop = entry["loop"]
        if loop.isRunning():
            loop.quit()

    @staticmethod
    def _focus_into(widget: QWidget, target: Optional[QWidget]) -> None:
        """시트를 열 때 포커스 — 시트가 미리 고른 자식(이름 입력칸 등)이 있으면 그것.

        ★ 예전엔 시트 자신에 포커스를 줬다.  그러면 생성자에서 ``setFocus`` 해 둔
        입력칸이 포커스를 잃어, 이름이 파랗게 선택돼 보이는데 타이핑은 들어가지 않았다
        (저장 이름 창 — 한 번 더 클릭해야 했다)."""
        if (target is None or target is widget
                or not SheetHost._is_within(target, widget)
                or not target.isVisible() or not target.isEnabled()):
            target = widget
        target.setFocus(Qt.FocusReason.PopupFocusReason)

    def _restore_focus(self, entry: dict) -> None:
        """닫힌 시트를 열기 전 포커스로 돌아간다(없거나 사라졌으면 맨 위 시트)."""
        prev = entry.get("prev_focus")
        top = self._stack[-1]["root"] if self._stack else None
        try:
            ok = (prev is not None and prev.isVisible() and prev.isEnabled()
                  and (top is None or self._is_within(prev, top)))
        except RuntimeError:
            ok = False                       # 연 위젯이 그사이 파괴됐다
        if ok:
            prev.setFocus(Qt.FocusReason.PopupFocusReason)
        elif self._stack:
            self._stack[-1]["widget"].setFocus(Qt.FocusReason.PopupFocusReason)

    def close_all(self) -> None:
        """열린 시트를 모두 닫는다(창이 닫힐 때 루프가 남지 않게)."""
        for entry in list(reversed(self._stack)):
            self._close(entry)


# ---------------------------------------------------------------------------
# 호스트 찾기 / 폴백
# ---------------------------------------------------------------------------
def set_origin(widget: QWidget, src: Optional[QWidget]) -> None:
    """``widget`` 시트가 ``src``(누른 사진) 자리에서 커져 나오게 알린다(S17 — 매치 검토의 11안을 공용으로)."""
    if src is None or not isinstance(widget, QObject):
        return
    try:
        widget.setProperty(SheetHost.ORIGIN_RECT_PROP,
                           QRect(src.mapToGlobal(QPoint(0, 0)), src.size()))
    except RuntimeError:        # 누른 칸이 그사이 지워졌으면 가운데서 뜬다
        pass


def in_top_sheet(obj) -> bool:
    """``obj`` 가 그 창의 **맨 위 시트 안**이면 True (P1).

    작업 중 덮개(LoadingOverlay)는 덮개 밖 키를 앱 전체에서 버린다 — 덮개를 걷지 않고
    띄운 질문 시트도 그 '밖' 이라 Esc·Tab·Space 가 안 먹었다.  덮개 필터가 이 함수로
    맨 위 시트 안 키만 통과시킨다.  상태를 바꾸지 않는다(열 때 풀고 닫을 때 잠그는
    짝은 시트가 겹치면 어긋난다).  파괴 중에도 불리므로 어떤 예외도 False 다."""
    try:
        owner = SheetHost._owner_widget(obj)
        if owner is None:
            return False
        host = host_for(owner)
        stack = getattr(host, "_stack", None) if host is not None else None
        if not stack:
            return False
        return SheetHost._is_within(owner, stack[-1]["root"])
    except (RuntimeError, AttributeError, TypeError, KeyError):
        return False


def host_for(widget: Optional[QWidget]) -> Optional[SheetHost]:
    """``widget`` 이 속한 창의 시트 호스트.  없으면 ``None``(→ 네이티브 폴백)."""
    if widget is None:
        return None
    try:
        win = widget.window()
    except RuntimeError:
        return None
    host = getattr(win, "_sheets", None)
    if isinstance(host, SheetHost):
        return host
    # 시트 안에서 또 시트를 여는 경우: 창이 시트 자신일 수 있으니 부모를 따라 올라간다.
    node: Optional[QWidget] = widget
    depth = 0
    while node is not None and depth < 80:
        host = getattr(node, "_sheets", None)
        if isinstance(host, SheetHost):
            return host
        node = node.parentWidget()
        depth += 1
    return None


def set_chrome_visible(widget: QWidget, visible: bool) -> bool:
    """시트로 뜬 ``widget`` 의 제목줄(제목 + ✕)을 감추거나 되돌린다.

    ``widget`` 이 시트가 아니면(호스트 없는 네이티브 폴백·헤드리스 테스트) 아무 일도
    하지 않고 ``False`` 를 돌려준다 — 그 경로에서도 호출부는 그대로 동작해야 한다
    (이 모듈의 설계 규칙 2 '폴백을 반드시 남긴다').

    ★ 감추기 전에 :meth:`_SheetFrame.set_bar_visible` 의 경고를 읽을 것 — 닫기 ✕ 가
    같이 사라지므로 부르는 쪽이 다른 나가기 경로를 줘야 한다."""
    frame = widget.parentWidget()
    if not isinstance(frame, _SheetFrame):
        return False
    frame.set_bar_visible(visible)
    return True


def run(dialog, *, full_bleed: bool = False) -> int:
    """``dialog.exec()`` 대체 — 앱 안 시트로 띄운다.

    ★ 호스팅할 수 없는 것(호스트를 못 찾음, 애초에 위젯이 아님)은 **그대로 ``exec()``**
    한다.  이 함수는 모든 호출부의 유일한 통로이므로, 예상 밖의 입력에 예외를 던지면
    그 기능이 통째로 죽는다 — 폴백이 곧 안전판이다."""
    if not isinstance(dialog, QWidget):
        return dialog.exec() if hasattr(dialog, "exec") else 0
    host = host_for(dialog.parentWidget()) or host_for(dialog)
    if host is None:
        return dialog.exec() if isinstance(dialog, QDialog) else 0
    return host.run(dialog, full_bleed=full_bleed)


# ---------------------------------------------------------------------------
# 메시지 시트 — QMessageBox 대체(반환값 호환)
# ---------------------------------------------------------------------------
_SB = QMessageBox.StandardButton

# 표준 버튼 → (라벨, role).  라벨은 i18n 에 모은다(위젯에 하드코딩 금지 규칙).
_BUTTON_SPEC = {
    _SB.Ok: ("MSG_BTN_OK", "primary"),
    _SB.Cancel: ("MSG_BTN_CANCEL", "ghost"),
    _SB.Yes: ("MSG_BTN_YES", "primary"),
    _SB.No: ("MSG_BTN_NO", "ghost"),
    _SB.Close: ("MSG_BTN_CLOSE", "ghost"),
}
# 표에 적는 순서일 뿐이다.  화면에는 `popup_layout.sheet_row` 가 [취소·닫기][그 밖][확인·예]
#   (확인이 맨 오른쪽)로 놓는다 — 모든 팝업이 같다(현택님 2026-11-25 Q1 B안).
_BUTTON_ORDER = (_SB.Ok, _SB.Yes, _SB.No, _SB.Close, _SB.Cancel)
_NEGATIVE = (_SB.No, _SB.Cancel, _SB.Close)


def _scroll_body(sheet, v, text: str) -> QLabel:
    """시트 본문 글 — 길면 본문만 스크롤해 [확인] 이 늘 아래에 보인다(긴 오타 목록이 잘리던 문제)."""
    body = QLabel(text, sheet)
    body.setProperty("role", "sheetBody")
    body.setWordWrap(True)
    body.setMinimumWidth(_MSG_MIN_W)
    body.setMaximumWidth(_MSG_MAX_W)
    scroll = QScrollArea(sheet)
    scroll.setFrameShape(QFrame.Shape.NoFrame)
    scroll.setWidgetResizable(True)
    scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
    scroll.setWidget(body)
    scroll.viewport().setAutoFillBackground(False)
    body.setAutoFillBackground(False)
    scroll.setStyleSheet(
        "QScrollArea { background: transparent; border: none; }"
        "QScrollArea > QWidget#qt_scrollarea_viewport,"
        " QScrollArea > QWidget > QWidget { background: transparent; }")
    sheet._scroll, sheet._body = scroll, body
    v.addWidget(scroll, 1)
    return body


class _MessageSheet(QDialog):
    """앱 안 메시지 시트 — 제목 · 본문 · 표준 버튼.  선택 결과를 그대로 돌려준다."""

    def __init__(self, parent: Optional[QWidget], title: str, text: str,
                 buttons, default, kind: str, labels=None, escape=None) -> None:
        super().__init__(parent)
        self._escape = escape
        self.setProperty("role", "sheet")
        self.setObjectName("_messageSheet")
        self._answer = _SB.NoButton

        v = QVBoxLayout(self)
        v.setContentsMargins(24, 20, 24, 20)
        v.setSpacing(14)

        head = QLabel(title, self)
        head.setProperty("role", "sheetTitle")
        head.setProperty("kind", kind)          # 경고=주황 · 오류=빨강 제목(style.qss) — 본문은 늘 보통 글자
        head.setWordWrap(True)
        v.addWidget(head)

        body = _scroll_body(self, v, text)
        body.setTextInteractionFlags(
            Qt.TextInteractionFlag.TextSelectableByMouse)

        self._buttons: dict = {}
        for sb in _BUTTON_ORDER:
            if not (buttons & sb):
                continue
            key, role = _BUTTON_SPEC[sb]
            text_ = (labels or {}).get(sb) or getattr(i18n.KO, key)
            btn = NeonButton(text_, role=role, parent=self)
            btn.clicked.connect(lambda _c=False, s=sb: self._answer_with(s))
            self._buttons[sb] = btn
        made = list(self._buttons.items())
        v.addLayout(popup_layout.sheet_row(
            QHBoxLayout(),
            primaries=[b for sb, b in made if sb not in _NEGATIVE],
            # [취소][아니오][예] — 가장 물러나는 답이 맨 왼쪽.
            cancels=[b for sb, b in reversed(made) if sb in _NEGATIVE]))
        # ★ 고르는 시트(예/아니오 등 버튼 둘 이상)는 **Enter 가 아무것도 누르지 않는다**
        #   (현택님 2026-11-24 "Enter 안 눌리도록").  무심코 친 Enter 가 질문을 읽기도
        #   전에 답해 버린다.  강조색(기본값)은 그대로 두고 키만 뺀다 — 고르는 것은
        #   클릭이나 Tab 으로 간 버튼의 Space 다.  버튼 하나뿐인 안내는 예전 그대로.
        self._enter_off = len(self._buttons) > 1
        if self._enter_off:
            for btn in self._buttons.values():
                btn.setAutoDefault(False)

        # ★ 기본값이 **부정 버튼**(아니오·취소·닫기)인 경고에서는 **그 안전한 쪽**을
        #   채운 파란 버튼으로 그린다(현택님 2026-11-24, P1 B안 그림).  예전엔 [예] 가
        #   늘 파랬다가(시선과 안전 기본값이 반대), 그다음엔 둘 다 흐려 어느 쪽이
        #   안전한지 알 수 없었다.
        if default in _NEGATIVE and default in self._buttons:
            for sb, btn in self._buttons.items():
                btn.setRole("primary" if sb == default else "ghost")

        if default in self._buttons and not self._enter_off:
            self._buttons[default].setDefault(True)
            self._buttons[default].setFocus()
        self.setMaximumWidth(_MSG_MAX_W + 48)

    def showEvent(self, e):  # noqa: N802
        """본문 높이에 맞춰 스크롤 영역을 키우되, 창 높이 − 머리·버튼 몫을 넘지 않게."""
        win = self.window()
        top = win.window() if win is not None else None
        h_win = top.height() if top is not None else 800
        cap = max(120, h_win - 260)
        want = self._body.heightForWidth(_MSG_MAX_W) if self._body.hasHeightForWidth() else self._body.sizeHint().height()
        self._scroll.setMinimumHeight(min(want + 4, cap))
        self._scroll.setMaximumHeight(cap)
        super().showEvent(e)

    def _answer_with(self, sb) -> None:
        self._answer = sb
        self.accept()

    def answer(self):
        return self._answer

    def keyPressEvent(self, event):  # noqa: N802
        """Esc = 취소/아니오/닫기(있으면), 없으면 그대로 닫는다 — QMessageBox 와 같게."""
        if self._enter_off and event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            event.accept()
            return
        if event.key() == Qt.Key.Key_Escape:
            for sb in (self._escape, _SB.Cancel, _SB.No, _SB.Close, _SB.Ok):
                if sb in self._buttons:
                    self._answer_with(sb)
                    return
            self.reject()
            return
        super().keyPressEvent(event)


def _message(parent: Optional[QWidget], title: str, text: str, *,
             buttons=_SB.Ok, default=_SB.NoButton, kind: str = "info",
             labels=None, escape=None):
    """앱 안 메시지 시트를 띄우고 **누른 표준 버튼**을 돌려준다.

    호스트가 없으면 네이티브 ``QMessageBox`` 로 폴백한다(반환값 동일)."""
    host = host_for(parent)
    if host is None:
        fn = {"info": QMessageBox.information, "warn": QMessageBox.warning,
              "error": QMessageBox.critical,
              "question": QMessageBox.question}.get(kind, QMessageBox.information)
        if default == _SB.NoButton:
            return fn(parent, title, text, buttons)
        return fn(parent, title, text, buttons, default)
    sheet = _MessageSheet(None, title, text, buttons, default, kind, labels, escape)
    try:
        host.run(sheet, chrome=False)
        return sheet.answer()
    finally:
        sheet.deleteLater()


def is_locked_error(err) -> bool:
    """저장 실패가 '파일이 엑셀에서 열려 있음'(PermissionError)인가."""
    if isinstance(err, PermissionError):
        return True
    low = str(err).lower()
    return "permission" in low or "errno 13" in low


def save_failed(parent, err) -> bool:
    """공용 '저장 실패' 창 — 엑셀 열림이면 할 일을 먼저.  True = [다시 시도]."""
    msg = str(err)
    body = (i18n.KO.SAVE_FAIL_LOCKED_FMT.format(error=msg) if is_locked_error(err)
            else i18n.KO.SAVE_FAIL_FMT.format(error=msg))
    return choose(parent, i18n.KO.SAVE_FAIL_TITLE, body,
                  [("retry", i18n.KO.BTN_RETRY_SAVE, "primary"),
                   ("close", i18n.KO.MSG_BTN_CLOSE, "ghost")],
                  default="retry") == "retry"


def ask_open_saved(parent, path, *, notes=()):
    """'저장 완료' 창 — [파일 열기](기본) / [폴더 열기](그 파일이 골라진 채) / [닫기].  누르신 것을 연다.
    ``notes`` 는 빠진 것이 있을 때 경로 아래에 붙는 줄들."""
    from ..saved_file import open_path, show_in_folder
    # GL 그림 · Overkill HTML 에 '엑셀' 이라고 말하지 않는다.
    fmt = i18n.KO.SAVE_SUCCESS_FMT if path.suffix.lower() == ".xlsx" else i18n.KO.SAVE_SUCCESS_OTHER_FMT
    choice = choose(parent, i18n.KO.SAVE_SUCCESS_TITLE, "\n\n".join((fmt.format(path=path), *notes)),
                    [("open_file", i18n.KO.BTN_OPEN_SAVED_FILE, "primary"),
                     ("open_dir", i18n.KO.BTN_OPEN_SAVED_FOLDER, "ghost"),
                     ("close", i18n.KO.MSG_BTN_CLOSE, "ghost")], default="open_file")
    if choice == "open_dir":
        show_in_folder(path)
    elif choice == "open_file":
        open_path(path)


def info(parent, title: str, text: str, buttons=_SB.Ok, default=_SB.NoButton):
    """``QMessageBox.information`` 대체."""
    return _message(parent, title, text, buttons=buttons, default=default,
                    kind="info")


def warn(parent, title: str, text: str, buttons=_SB.Ok, default=_SB.NoButton):
    """``QMessageBox.warning`` 대체."""
    return _message(parent, title, text, buttons=buttons, default=default,
                    kind="warn")


def error(parent, title: str, text: str, buttons=_SB.Ok, default=_SB.NoButton):
    """``QMessageBox.critical`` 대체."""
    return _message(parent, title, text, buttons=buttons, default=default,
                    kind="error")


def ask(parent, title: str, text: str, buttons=_SB.Yes | _SB.No,
        default=_SB.No, *, labels=None, escape=None):
    """``QMessageBox.question`` 대체 — 반환값은 ``QMessageBox.StandardButton``.

    ``labels`` — ``{표준 버튼: 문구}``.  '예/아니오' 대신 동작 이름을 버튼에 적을 때.
    반환값은 그대로 표준 버튼이라 호출부 판정은 바뀌지 않는다.
    ``escape`` — Esc 가 누를 버튼(없으면 취소 · 아니오 순)."""
    return _message(parent, title, text, buttons=buttons, default=default,
                    kind="question", labels=labels, escape=escape)


# ---------------------------------------------------------------------------
# 선택지가 3~4개인 질문 — 표준 버튼으로 표현되지 않는 팝업
# ---------------------------------------------------------------------------
class NoEnterDialog(QDialog):
    """고르기 창 — Enter 는 아무것도 누르지 않고, Esc 는 고르지 않은 채 닫는다."""

    def keyPressEvent(self, event):  # noqa: N802
        if event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            event.accept()
            return
        if event.key() == Qt.Key.Key_Escape:
            self.reject()
            return
        super().keyPressEvent(event)


class _ChoiceSheet(NoEnterDialog):
    """자유 선택지 시트 — ``QMessageBox.addButton`` 을 쓰던 두 곳을 위한 것.

    ``options`` 는 ``(key, label, role)`` 목록이고, 고른 ``key`` 를 돌려준다.
    닫거나 Esc 면 ``None`` — 옛 코드의 '그 밖의 버튼 → None' 과 같은 의미다."""

    def __init__(self, title: str, text: str, options, *,
                 default=None, heading: str = "", tiles: bool = False) -> None:
        super().__init__(None)
        self.setProperty("role", "sheet")
        self.setObjectName("_choiceSheet")
        self._picked = None
        self._tiles = bool(tiles)

        v = QVBoxLayout(self)
        v.setContentsMargins(24, 20, 24, 20)
        v.setSpacing(12)

        head = QLabel(title, self)
        head.setProperty("role", "sheetTitle")
        head.setWordWrap(True)
        v.addWidget(head)

        if heading:
            # 강조 문장(예: KLA 쪽 묻기) — 본문보다 큰 경고 등급 라벨.
            lead = QLabel(heading, self)
            lead.setProperty("role", "warn")
            lead.setWordWrap(True)
            v.addWidget(lead)

        _scroll_body(self, v, text)

        self._buttons: dict = {}
        if self._tiles:
            v.addLayout(self._build_tiles(options))
        else:
            v.addLayout(self._build_button_row(options))
        # ★ Enter 는 아무것도 누르지 않는다 — 메시지 시트와 같은 규칙(현택님 2026-11-24
        #   "Enter 안 눌리도록").  QDialog 는 버튼의 autoDefault 로 Enter 를 **맨 앞
        #   버튼**(타일 모드에선 첫 타일 '기준')에 보냈다.  고르는 것은 클릭이나 Tab 으로
        #   간 버튼의 Space 다.
        for btn in self._buttons.values():
            btn.setAutoDefault(False)
            btn.setDefault(False)
        self.setMaximumWidth(_MSG_MAX_W + 48)

    def _build_button_row(self, options):
        """오른쪽 정렬 버튼 줄 — 하나가 주 액션인 질문(설치할까요? 등).

        순서는 다른 팝업과 같다 — 닫기·돌아가기(`popup_layout.CANCEL_KEYS`·``None``)가
        먼저, 주 액션이 맨 오른쪽.  강조는 선택지의 role 로만
        한다 — Enter 는 누르지 않는다(생성자 참조).

        ★ 버튼들이 시트 폭(`_MSG_MAX_W`)에 한 줄로 안 들어가면 **두 열로 접는다.**
        한 줄에 억지로 넣으면 시트가 최대 폭에 막혀 버튼이 글자보다 좁아지고 글자가
        잘렸다(사용자 신고: Defect 추출 저장 방식 버튼 4개)."""
        primaries, others, cancels = [], [], []
        for key, label, role in options:
            btn = NeonButton(label, role=role, parent=self)
            btn.clicked.connect(lambda _c=False, k=key: self._pick(k))
            self._buttons[key] = btn
            if key is None or key in popup_layout.CANCEL_KEYS:
                cancels.append(btn)
            elif role == "primary":
                primaries.append(btn)
            else:
                others.append(btn)
        buttons = [*cancels, *others, *primaries]
        spacing = 8
        need = (sum(b.sizeHint().width() for b in buttons)
                + spacing * max(0, len(buttons) - 1))
        if need <= _MSG_MAX_W:
            bar = popup_layout.sheet_row(QHBoxLayout(), primaries=primaries,
                                         others=others, cancels=cancels)
        else:
            bar = QGridLayout()
            bar.setContentsMargins(0, 0, 0, 0)
            bar.setSpacing(spacing)
            for i, btn in enumerate(buttons):
                btn.setFixedHeight(theme.PROFILE.control_h_lg)
                btn.setSizePolicy(QSizePolicy.Policy.Expanding,
                                  QSizePolicy.Policy.Fixed)
                bar.addWidget(btn, i // 2, i % 2)
            bar.setColumnStretch(0, 1)
            bar.setColumnStretch(1, 1)
        return bar

    def _build_tiles(self, options):
        """큰 타일 격자 — 선택지가 **서로 대등할 때**.

        ★ 이 모드는 ``role`` 을 무시하고 넷을 **같은 등급**으로 그린다.  KLA 질문이
        정확히 그런 경우였다: 기준/검증/둘 다/KLA 아님 중 하나만 파란 주 버튼이라
        "왜 저것만 강조돼 있지?" 로 읽혔다(사용자 지적).  어느 하나가 정답이 아니면
        어느 하나만 강조해서도 안 된다.

        집안 관습(CLAUDE.md): **클릭 대상은 크고 명확하게** — 타일 전체가 클릭영역이고
        손가락 커서를 준다.  클릭 즉시 답이 확정된다(고르고 다시 [확인] 을 누르게 하면
        한 번 물어볼 것을 두 번 묻는 셈이다)."""
        grid = QGridLayout()
        grid.setContentsMargins(0, 4, 0, 0)
        grid.setSpacing(8)
        cols = 2 if len(options) > 2 else len(options)
        for i, (key, label, _role) in enumerate(options):
            btn = NeonButton(label, role="option", parent=self)
            btn.setCursor(Qt.CursorShape.PointingHandCursor)
            btn.setSizePolicy(QSizePolicy.Policy.Expanding,
                              QSizePolicy.Policy.Fixed)
            btn.setMinimumHeight(theme.PROFILE.control_h_lg)
            btn.setAccessibleName(label)
            btn.clicked.connect(lambda _c=False, k=key: self._pick(k))
            grid.addWidget(btn, i // cols, i % cols)
            self._buttons[key] = btn
        for c in range(cols):
            grid.setColumnStretch(c, 1)
        return grid

    def _pick(self, key) -> None:
        self._picked = key
        self.accept()

    def picked(self):
        return self._picked


def choose(parent, title: str, text: str, options, *, default=None,
           heading: str = "", tiles: bool = False):
    """선택지 3~4개 질문 — 고른 ``key``(없으면 ``None``)를 돌려준다.

    호스트가 없으면 네이티브 ``QMessageBox`` + ``addButton`` 으로 폴백한다.
    ``default`` 는 그 폴백에서만 기본 버튼이 된다 — 시트는 Enter 를 받지 않는다."""
    host = host_for(parent)
    if host is None:
        box = QMessageBox(parent)
        box.setWindowTitle(title)
        box.setText(f"{heading}\n\n{text}" if heading else text)
        made = {}
        for key, label, _role in options:
            made[key] = box.addButton(label, QMessageBox.ButtonRole.ActionRole)
        if default in made:
            box.setDefaultButton(made[default])
        box.exec()
        clicked = box.clickedButton()
        for key, btn in made.items():
            if btn is clicked:
                return key
        return None
    sheet = _ChoiceSheet(title, text, options, default=default,
                        heading=heading, tiles=tiles)
    try:
        host.run(sheet, chrome=False)
        return sheet.picked()
    finally:
        sheet.deleteLater()
