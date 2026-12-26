"""끌어다 놓기 표시 — 놓일 자리에 테두리 + 위쪽 알약(무슨 일이 일어나는지)을 얹는다.

받을 수 있으면 강조색 테두리·``↓ 글자``, 못 받으면 위험색 테두리·``✕ 글자``다(바탕 칠 없음).
카드는 테두리를 카드 바깥에, 창 전체는 안쪽에 그린다.
창 위에 얹는 투명 위젯 하나(``DropOverlay``)를 화면마다 재사용한다(``overlay_of``).

★ 여기서도 디스크를 만지지 않는다 — ``dragEnter``/``dragMove`` 에서 부르는 도구라서다
  (``drop_paths`` 의 NAS 규칙).  받지 못할 때도 ``dragEnter`` 는 받아 둔다: 받지 않으면 Qt 가
  ``dragLeave`` 를 안 보내 표시를 못 끈다.  대신 ``dragMove`` 에서 ``ignore`` 해 '금지' 커서가 뜬다.
"""
from __future__ import annotations

from pathlib import Path
from typing import Callable, Optional

from PyQt6 import sip
from PyQt6.QtCore import QEvent, QPoint, QRectF, Qt
from PyQt6.QtGui import QColor, QFont, QFontMetrics, QPainter, QPen
from PyQt6.QtWidgets import QApplication, QWidget

from .. import i18n
from ..config import CONFIG
from . import theme
from .drop_paths import folders_of, guess_kinds, local_paths

_INSET = 3          # 창 전체 표적: 가장자리에서 테두리까지(안쪽)
_OUTSET = 3         # 카드 표적: 카드 바깥으로 이만큼 띄운다(안의 글자·버튼을 안 가리게)
_WIDTH = 2          # 테두리 선 두께


class DropOverlay(QWidget):
    """``host`` 위에 얹히는 투명 위젯 — 마우스 이벤트는 그대로 통과한다."""

    def __init__(self, host: QWidget) -> None:
        super().__init__(host)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self._host = host
        self._target: Optional[QWidget] = None
        self.text = ""
        self.ok = True
        self.hide()

    def show_on(self, target: Optional[QWidget], text: str, ok: bool) -> None:
        """``target`` 위젯(없으면 창 전체)에 표시한다.  스크롤·크기 변화·뒤늦게 뜬 시트를
        따라가도록 부를 때마다 위치를 다시 잡고 맨 위로 올린다(값싸다)."""
        self._target, self.text, self.ok = target, text, ok
        self.setGeometry(self._host.rect())
        self.raise_()
        self.show()
        self.update()

    def clear(self) -> None:
        self._target = None
        self.hide()

    def border_rect(self) -> QRectF:
        """테두리 선의 중심선 사각형.  창 전체면 안쪽, 카드면 바깥(창 안으로 자른다)."""
        t = self._target
        half = _WIDTH / 2
        if t is None:
            return QRectF(self.rect()).adjusted(_INSET + half, _INSET + half,
                                                -_INSET - half, -_INSET - half)
        r = QRectF(t.rect().translated(t.mapTo(self._host, QPoint(0, 0))))
        r = r.adjusted(-_OUTSET, -_OUTSET, _OUTSET, _OUTSET)
        return r.intersected(QRectF(self.rect()).adjusted(half, half, -half, -half))

    def paintEvent(self, _event) -> None:       # noqa: N802
        base = QColor(theme.ACCENT if self.ok else theme.DANGER)
        rad = theme.PROFILE.radius_sm
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setRenderHint(QPainter.RenderHint.TextAntialiasing)
        rr = self.border_rect()
        p.setPen(QPen(base, _WIDTH))
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawRoundedRect(rr, rad, rad)
        # 알약 — 위쪽 테두리 선 위 가운데.  표적이 창 위쪽에 닿으면 잘리지 않게 안쪽으로 민다.
        f = QFont(QApplication.font())
        f.setPixelSize(13)
        f.setWeight(QFont.Weight.DemiBold)
        fm = QFontMetrics(f)
        text = ("↓ " if self.ok else "✕ ") + self.text
        w, h = fm.horizontalAdvance(text) + 20, fm.height() + 8
        y = max(rr.top() - h / 2, 3)
        pill = QRectF(rr.center().x() - w / 2, y, w, h)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(base)
        p.drawRoundedRect(pill, h / 2, h / 2)
        p.setFont(f)
        p.setPen(QColor(theme.ON_ACCENT))
        p.drawText(pill, Qt.AlignmentFlag.AlignCenter, text)
        p.end()


def overlay_of(host: QWidget) -> DropOverlay:
    """``host`` 의 표시 위젯 — 처음 부를 때 만든다."""
    ov = getattr(host, "_drop_overlay", None)
    if ov is None:
        ov = host._drop_overlay = DropOverlay(host)
    return ov


def drop_feedback(host: QWidget, event, target: Optional[QWidget], text: str, ok: bool) -> None:
    """dragEnter/dragMove 에서 부른다 — 표시를 갱신하고 받을지(못 받을지)를 이벤트에 적는다."""
    overlay_of(host).show_on(target, text, ok)
    if ok or event.type() == QEvent.Type.DragEnter:
        event.acceptProposedAction()        # 못 받을 때도 enter 는 받아야 dragLeave 가 온다
    else:
        event.ignore()                      # move 에서 거절 → 금지 커서, 놓기는 오지 않는다


def drop_clear(host: QWidget) -> None:
    """dragLeave · drop 에서 부른다."""
    ov = getattr(host, "_drop_overlay", None)
    if ov is not None and not sip.isdeleted(ov):
        ov.clear()


def drag_paths(host: QWidget, event, judge: Callable[[list[str]], tuple[str, bool]]) -> None:
    """창 전체가 표적인 화면의 dragEnter/dragMove 공용 — 로컬 경로(파일 URL 또는 경로 글자)가 없으면
    표시를 끄고 거절, 있으면 ``judge(경로) -> (알약 글자, 받음)`` 으로 표시한다.  디스크는 보지 않는다.

    다섯 화면이 같은 몇 줄을 따로 들고 있다가 어떤 곳은 경로 글자를 안 받고, 어떤 곳은 글자만 끌어도
    빨간 표시를 띄웠다(C4③, 2026-12-05) — 붙여넣기(``local_paths``)와 같은 규칙으로 모았다."""
    md = event.mimeData()
    paths = local_paths(md) if md is not None else []
    if not paths:
        drop_clear(host)
        event.ignore()
        return
    text, ok = judge(paths)
    drop_feedback(host, event, None, text, ok)


def add_folder_judge(paths: list[str]) -> tuple[str, bool]:
    """Overkill · Zone 의 판정 — 폴더 · 사진(그 사진의 폴더를 더한다)이면 받는다."""
    ok = bool(guess_kinds(paths) & {"folder", "image"})
    return (i18n.KO.DROP_PILL_ADD_FOLDER if ok else i18n.KO.DROP_PILL_ONLY_FOLDER_PHOTO), ok


def dropped_paths(host: QWidget, event) -> list[str]:
    """dropEvent 공용 — 표시를 끄고 놓인 로컬 경로를 돌려준다(없으면 거절하고 빈 목록)."""
    drop_clear(host)
    md = event.mimeData()
    paths = local_paths(md) if md is not None else []
    if paths:
        event.acceptProposedAction()
    else:
        event.ignore()
    return paths


class DropTarget:
    """창 전체가 표적인 화면의 끌어놓기 — ``QDialog`` 앞에 섞고 ``_drop_judge`` · ``_dropped`` 만 둔다."""

    def hideEvent(self, e):         # noqa: N802
        drop_clear(self)            # 끌던 중에 숨겨져도 표시가 남지 않게
        super().hideEvent(e)

    def dragEnterEvent(self, e):    # noqa: N802
        drag_paths(self, e, self._drop_judge)

    def dragMoveEvent(self, e):     # noqa: N802
        self.dragEnterEvent(e)

    def dragLeaveEvent(self, e):    # noqa: N802
        drop_clear(self)
        e.accept()

    def dropEvent(self, e):         # noqa: N802
        paths = dropped_paths(self, e)
        if paths:
            self._dropped(paths)


class FolderDropTarget(DropTarget):
    """폴더를 더하는 화면(Overkill · Zone) — ``add_folders`` · ``_show_notice`` 를 가진 창에 섞는다."""

    _drop_judge = staticmethod(add_folder_judge)

    def _dropped(self, paths) -> None:
        self._add_dropped(paths)

    def _add_dropped(self, paths) -> None:
        """끌어놓기·붙여넣기 경로 — 폴더는 그대로, 사진은 들어 있는 폴더를 더한다(`drop_paths.folders_of`)."""
        dirs = [Path(f) for f in folders_of(paths, is_dir=lambda p: Path(p).is_dir(),
                                             is_image=lambda p: CONFIG.is_image(Path(p).name))]
        if dirs:
            self.add_folders(dirs)
        else:
            self._show_notice(i18n.KO.DROP_WRONG_KIND_FOLDER, kind="warn")

    def _on_paste_no_path(self, has_image: bool) -> None:
        self._show_notice(i18n.KO.DROP_NO_PATH_IMAGE if has_image else i18n.KO.DROP_NOTHING_TO_PASTE, kind="warn")
