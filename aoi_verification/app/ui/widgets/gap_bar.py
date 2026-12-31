"""후보 선별 화면 위 한 줄 — 덜 복사된 웨이퍼와 그 자리에서 할 수 있는 것(현택님이 고르신 것, 2026-12-31).

말할 것이 없으면 줄이 없다.  무엇을 하는지는 신호로만 알린다 — 폴더 · 스캔은 창이 안다(`ui/gap_flow.py`)."""

from __future__ import annotations

from PyQt6.QtCore import QSize, Qt, pyqtSignal
from PyQt6.QtWidgets import QHBoxLayout, QLabel, QSizePolicy, QWidget

from ... import i18n
from ...models.result import short_names
from ...workers import wafer_gaps as wg
from .. import motion
from . import menus
from .neon_button import NeonButton

SHOWN = 3                      # 한 줄에 웨이퍼는 셋까지 — 나머지는 '외 N개', 전체는 툴팁

_FMT = {wg.SHORT: "GAP_SHORT_FMT", wg.CUT: "GAP_CUT_FMT", wg.NO_FOLDER: "GAP_NO_FOLDER_FMT",
        wg.NO_PHOTO: "GAP_NO_PHOTO_FMT", wg.UNREAD: "GAP_UNREAD_FMT"}
_ORDER = (wg.SHORT, wg.CUT, wg.UNREAD, wg.NO_PHOTO, wg.NO_FOLDER)     # 덜 온 것이 먼저, 아예 없는 것이 뒤


def gap_words(gaps, side_names: dict) -> list[str]:
    """``검증 …EWF1 48장 중 2장만 있음`` · ``…EWF1 폴더 없음`` — 어느 쪽인지는 바뀔 때만 적는다."""
    out, side = [], None
    for g in sorted(gaps, key=lambda g: (_ORDER.index(g.kind), g.look.side != "val", g.look.side, g.look.label)):
        text = getattr(i18n.KO, _FMT[g.kind]).format(name=g.look.label, have=f"{g.have:,}", total=f"{g.total:,}")
        name = side_names.get(g.look.side, "")
        out.append(f"{name} {text}" if name and g.look.side != side else text)
        side = g.look.side
    return out


class _OneLine(QLabel):
    """좁으면 끝을 줄이는 한 줄 글 — 창의 최소 폭을 밀지 않는다(전체는 툴팁)."""

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self._full = ""
        self.setSizePolicy(QSizePolicy.Policy.Maximum, QSizePolicy.Policy.Preferred)

    def set_full(self, text: str, tip: str) -> None:
        self._full = text
        self.setToolTip(tip)
        self.updateGeometry()
        self._fit()

    def full_text(self) -> str:
        return self._full

    def sizeHint(self) -> QSize:  # noqa: N802
        return QSize(self.fontMetrics().horizontalAdvance(self._full) + 4 + max(0, self.indent()), super().sizeHint().height())

    def minimumSizeHint(self) -> QSize:  # noqa: N802
        return QSize(120, super().minimumSizeHint().height())

    def _fit(self) -> None:
        self.setText(self.fontMetrics().elidedText(self._full, Qt.TextElideMode.ElideRight, 
                                                      max(0, self.width() - 2 - max(0, self.indent()))))

    def resizeEvent(self, event) -> None:  # noqa: N802
        super().resizeEvent(event)
        self._fit()


class GapBar(QWidget):
    recheck = pyqtSignal()
    restart = pyqtSignal()
    drop = pyqtSignal()
    undrop = pyqtSignal()
    open_folder = pyqtSignal(object)           # 열 폴더(Path)

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        lay = QHBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(8)
        self.label = _OneLine(self)
        self.label.setProperty("role", "warn")
        self.dropped = _OneLine(self)
        self.dropped.setProperty("role", "muted")
        self.btn_recheck = NeonButton(i18n.KO.BTN_GAP_RECHECK, role="ghost")
        self.btn_drop = NeonButton(i18n.KO.BTN_GAP_DROP, role="ghost")
        self.btn_open = NeonButton(i18n.KO.BTN_GAP_OPEN, role="ghost")
        self.btn_undrop = NeonButton(i18n.KO.BTN_GAP_UNDROP, role="ghost")
        lay.addWidget(self.label)
        for b in (self.btn_recheck, self.btn_drop, self.btn_open):
            lay.addWidget(b)
        lay.addWidget(self.dropped)
        lay.addWidget(self.btn_undrop)
        lay.addStretch(1)
        for b in (self.btn_recheck, self.btn_drop, self.btn_open, self.btn_undrop):
            b.setProperty("grade", "soft")
            b.setFocusPolicy(Qt.FocusPolicy.NoFocus)      # 고르기 단축키(← → Z)가 이 줄로 새지 않게
        self._restart = False
        self._places: list = []
        self.btn_recheck.clicked.connect(self._on_recheck)
        self.btn_drop.clicked.connect(self.drop.emit)
        self.btn_undrop.clicked.connect(self.undrop.emit)
        self.btn_open.clicked.connect(self._on_open)
        self.setVisible(False)

    def show_state(self, gaps, dropped, *, side_names: dict, restart: bool = False, busy: bool = False) -> None:
        gaps, dropped = list(gaps), list(dropped)
        words = gap_words(gaps, side_names)
        more = len(words) - SHOWN
        sep = " · "
        self.label.set_full(sep.join(words[:SHOWN]) + (i18n.KO.GAP_MORE_FMT.format(n=more) if more > 0 else ""),
                            "\n".join(words))
        self.dropped.set_full(i18n.KO.GAP_DROPPED_FMT.format(names=short_names(dropped)) if dropped else "",
                              "\n".join(dropped))
        self.dropped.setIndent(12 if gaps else 0)          # 앞 버튼들과 한 묶음으로 읽히지 않게
        self._restart = restart
        self.btn_recheck.setText(i18n.KO.BTN_GAP_RECHECKING if busy else
                                 i18n.KO.BTN_GAP_RESTART if restart else i18n.KO.BTN_GAP_RECHECK)
        self.btn_recheck.setEnabled(not busy)
        self.btn_drop.setText(i18n.KO.BTN_GAP_DROP if len({g.look.slot for g in gaps}) == 1
                              else i18n.KO.BTN_GAP_DROP_SOME)
        self._places = list(dict.fromkeys((f"{side_names.get(g.look.side, '')} {g.look.label}".strip(), g.open_at)
                                          for g in gaps if g.open_at is not None))
        for w in (self.label, self.btn_recheck, self.btn_drop, self.btn_open):
            w.setVisible(bool(gaps))
        self.btn_open.setVisible(bool(self._places))
        for w in (self.dropped, self.btn_undrop):
            w.setVisible(bool(dropped))
        motion.reveal(self, bool(gaps or dropped))

    def _on_recheck(self) -> None:
        (self.restart if self._restart else self.recheck).emit()

    def _on_open(self) -> None:
        """폴더가 하나면 바로, 여럿이면 어느 것인지 고른다."""
        if len({p for _n, p in self._places}) == 1:
            self.open_folder.emit(self._places[0][1])
            return
        menu = menus.make(self)
        for name, path in self._places:
            menu.addAction(name).setData(path)
        menu.triggered.connect(lambda act: self.open_folder.emit(act.data()))
        menu.popup(self.btn_open.mapToGlobal(self.btn_open.rect().bottomLeft()))
