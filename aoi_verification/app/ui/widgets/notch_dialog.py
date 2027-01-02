"""Notch 방향 고르기 — 좌표 매칭 직전, 기준·검증 폴더의 notch 가 어느 쪽인지.

두 줄(기준 / 검증)에 위·왼쪽·오른쪽·아래 네 칸.  [취소]·Esc·✕ 는 ``Rejected`` — 매칭을 시작하지 않는다.  매칭 전에 자동 감지를 먼저 돌려 둘 다
아래면 이 창은 뜨지 않는다(사용자 지시 2026-10-28) — 뜨면 감지 결과가 처음 값으로 들어 있다.  방향이 다르면 매칭이 그 폴더의 좌표를 돌려서
(`coords.notch`) 계산한다 — 엑셀·화면 좌표는 그대로다.  결과는 :attr:`dirs` (기준, 검증).
"""

from __future__ import annotations

from PyQt6.QtCore import QTimer
from PyQt6.QtWidgets import QDialog, QHBoxLayout, QLabel, QVBoxLayout

from ... import i18n
from ...coords import notch
from ...utils import nas_wait
from .. import theme
from ..deferred import call_later
from ..detached import start_detached
from .neon_button import NeonButton
from . import popup_layout
from .option_group import OptionGroup

__all__ = ["NotchDialog"]

#: 창이 닫힌 뒤에도 끝날 때까지 자동 감지 스레드를 붙든다(창의 자식이면 닫을 때 같이 파괴돼 앱이 꺼진다).
_LIVE_AUTO: set = set()


class NotchDialog(QDialog):
    #: 작은 팝업 — 시트 제목줄 ✕ 를 뺀다(자기 [취소] 가 있다, `sheet_host.POPUP_SMALL_ATTR`).
    POPUP_SMALL = True

    def __init__(self, ref_label: str, val_label: str, ref_dir: str, val_dir: str,
                 parent=None, *, auto_args=None, auto_result=None) -> None:
        """``auto_args`` = ``(groups, ref_root, val_root, tol)`` — 있으면 [자동 감지] 가 생긴다.
        ``auto_result`` = 미리 돌린 감지 결과(:class:`~..workers.notch_auto.AutoNotch`) — 검증
        방향과 안내 글에 바로 반영한다."""
        super().__init__(parent)
        self._auto_args = auto_args
        self._worker = None
        self.setWindowTitle(i18n.KO.NOTCH_TITLE)
        root = QVBoxLayout(self)
        m = theme.PROFILE.page_margin // 2
        root.setContentsMargins(m, m, m, m)
        root.setSpacing(12)

        # 제목은 시트 제목줄이 보인다 — 본문에 또 크게 쓰지 않는다.
        opts = [(d, i18n.KO.NOTCH_DIRS[d]) for d in notch.DIRECTIONS]
        self.ref_group = self._row(root, i18n.KO.NOTCH_REF, ref_label, opts, ref_dir)
        self.val_group = self._row(root, i18n.KO.NOTCH_VAL, val_label, opts, val_dir)

        self.status = QLabel("", self)
        self.status.setProperty("role", "muted")
        self.status.setWordWrap(True)
        self.auto_btn = NeonButton(i18n.KO.NOTCH_AUTO, role="ghost", parent=self)
        self.auto_btn.setAutoDefault(False)
        self.auto_btn.setVisible(auto_args is not None)
        self.auto_btn.clicked.connect(self._run_auto)
        # [취소]·Esc·✕ = 매칭을 시작하지 않고 설정 화면으로(부르는 쪽이 결과를 본다).
        self.cancel_btn = NeonButton(i18n.KO.NOTCH_CANCEL, role="ghost", parent=self)
        self.cancel_btn.setAutoDefault(False)
        self.cancel_btn.clicked.connect(self.reject)
        self.ok_btn = NeonButton(i18n.KO.NOTCH_OK, role="primary", parent=self)
        self.ok_btn.clicked.connect(self.accept)
        # 검증 방향 추천은 **그때의 기준 방향**으로 돌려 본 값이다 — 기준을 바꾸면 화면의
        # 근거 글이 맞지 않으니 다시 맞춰 보라고 알린다(B7).  검증 값은 건드리지 않는다.
        self.ref_group.selection_changed.connect(self._on_ref_changed)
        # 결과 글은 버튼 위 한 줄 — 버튼 사이에 끼우면 3줄로 꺾였다(현택님 2027-01-02).  빈 때도 자리를 둔다.
        self.status.setMinimumHeight(self.status.fontMetrics().height())
        root.addWidget(self.status)
        # [자동 감지]는 왼쪽, [취소][확인] 은 오른쪽 아래(현택님 2026-11-24, P4 A안).
        bar = popup_layout.dialog_row(QHBoxLayout(), left=[self.auto_btn],
                                      cancels=[self.cancel_btn], primaries=[self.ok_btn])
        root.addLayout(bar)
        self.setMinimumWidth(460)
        self._wait_timer = QTimer(self)
        self._wait_timer.setInterval(500)
        self._wait_timer.timeout.connect(self._poll_wait)
        if auto_result is not None:
            self._on_auto_done(auto_result)

    def showEvent(self, e):  # noqa: N802
        super().showEvent(e)
        # 시작 포커스(첫 방향 버튼)의 테두리를 없앤다 — 대화 상자는 show 뒤에 포커스를 준다.
        call_later(self, 0, self._clear_start_focus)

    def _clear_start_focus(self) -> None:
        fw = self.focusWidget()
        if fw is not None:
            fw.clearFocus()

    def _on_ref_changed(self, _key: str) -> None:
        if self._auto_args is None:
            return
        self.status.setText(i18n.KO.NOTCH_REF_CHANGED)
        self.auto_btn.setRole("primary")

    def _run_auto(self) -> None:
        """기준 방향은 그대로 두고 검증 방향을 찾는다(백그라운드 — 창이 멈추지 않는다)."""
        if self._worker is not None or self._auto_args is None:
            return
        from ...workers.notch_auto import NotchAutoWorker
        groups, ref_root, val_root, tol = self._auto_args
        self.auto_btn.setEnabled(False)
        self.auto_btn.setRole("ghost")
        self.ok_btn.setEnabled(False)          # 감지 중 [확인] 을 누르면 결과가 버려진다
        self.status.setText(i18n.KO.NOTCH_AUTO_BUSY)
        self._worker = NotchAutoWorker(groups, ref_root, val_root, self.dirs[0], tol, None)
        self._worker.progress.connect(self._on_auto_progress)
        self._worker.done.connect(self._on_auto_done)
        start_detached(self._worker, _LIVE_AUTO)
        self._wait_timer.start()

    def _poll_wait(self) -> None:
        """서버가 끊겨 감지가 기다리는 중이면 그렇게 말한다 — 이 창에는 로딩 덮개가 없다."""
        s = nas_wait.waited()
        if s >= 1:
            self.status.setText(i18n.KO.LOADING_WAIT_FMT.format(s=int(s)))

    def _on_auto_progress(self, done: int, total: int) -> None:
        self.status.setText(i18n.KO.NOTCH_AUTO_BUSY_FMT.format(done=done, total=total))

    def _on_auto_done(self, res) -> None:
        self._wait_timer.stop()
        w, self._worker = self._worker, None
        if w is not None:
            w.wait()
        self.auto_btn.setEnabled(True)
        self.ok_btn.setEnabled(True)
        if res.direction is None:
            self.status.setText(i18n.KO.NOTCH_AUTO_UNSURE)
            return
        self.val_group.set_current_key(res.direction)
        self.status.setText(i18n.KO.NOTCH_AUTO_FOUND_FMT.format(
            dir=i18n.KO.NOTCH_DIRS[res.direction], hit=res.support))

    def done(self, code: int) -> None:           # type: ignore[override]
        # 감지가 도는 중에 닫으면 멈추라고 알리고 결과는 버린다 — 예전엔 끝날 때까지 기다려 창이 멈췄다(C10③).
        # 스레드는 `_LIVE_AUTO` 가 끝까지 붙든다(실행 중 QThread 파괴 = 앱 종료).
        self._wait_timer.stop()
        w, self._worker = self._worker, None
        if w is not None:
            try:
                w.done.disconnect(self._on_auto_done)
            except (TypeError, RuntimeError):
                pass
            w.stop()
        super().done(code)

    def _row(self, root, side: str, machine: str, opts, current: str) -> OptionGroup:
        lbl = QLabel(i18n.KO.NOTCH_SIDE_FMT.format(side=side, machine=machine), self)
        lbl.setProperty("role", "muted")
        root.addWidget(lbl)
        grp = OptionGroup(opts, current=notch.normalize(current), fixed_cols=4,
                          role="option", parent=self)
        root.addWidget(grp)
        return grp

    @property
    def dirs(self) -> tuple:
        return (self.ref_group.current_key() or notch.DEFAULT,
                self.val_group.current_key() or notch.DEFAULT)
