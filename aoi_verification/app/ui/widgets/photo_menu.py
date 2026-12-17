"""사진 우클릭 메뉴 한 벌 — [크게 보기] / [Defect 정보] / [GL 히스토그램].

현택님 2026-11-24 결정(D1b·D1c·D1d): 사진이 있는 모든 화면(매치 검토 · 후보 선별 ·
Overkill · Zone · 매치 없음 검토 …)이 **같은 메뉴**를 띄운다.  화면마다 메뉴를 따로 만들지
말고 :func:`ask` 하나를 부른다(회귀 가드 ``test_photo_mouse_rules``).

- [크게 보기] 는 화면마다 여는 창이 달라(단일 · 좌우 비교 · Scan 범위) 고르면 ``True`` 만
  돌려주고 여는 일은 부른 쪽이 한다.
- 나머지 둘은 여기서 그 사진으로 도구를 연다.  사진 경로를 모르는 그림(Scan 에서 잘라 온
  Crop 등)은 두 항목이 꺼진다.
- 화면에만 있는 항목은 ``extras`` 로 구분선 뒤에 붙인다 — 지우면 기능이 사라지는 것만.

크게 보기 창(``FullscreenViewer``)도 여기서만 연다(B1 · R1, 사용자 결정 2026-12-05) — :func:`open_large`
(사진 파일) · :func:`open_image`(이미 읽은 그림) · :func:`open_scan`(전체 Scan + 상자).  예전엔 8곳이 각자
열어 어떤 곳은 닫은 뷰어를 안 지우고(원본 사진이 메모리에 쌓임) 어떤 곳은 오류를 조용히 삼켰고, Scan 보기는
Overkill · Zone 에만 있었다.  회귀 가드: ``test_photo_viewer_single_entry``.
"""
from __future__ import annotations

import logging
from pathlib import Path
from typing import Callable, Iterable, Optional

from PyQt6.QtCore import QObject, QThread, pyqtSignal
from PyQt6.QtWidgets import QMenu, QWidget

from ... import config, i18n
from ..rail_icons import rail_icon
from . import sheet_host as sheets
from . import menus

_LOG = logging.getLogger("aoi.ui")
# 뒤에서 Scan 을 읽는 작업 — 부모 없이 붙잡는다(창을 먼저 닫아도 'Destroyed while thread is still running' 으로
# 앱이 꺼지지 않게, C10).  끝나면 스스로 빠진다.
_LIVE_LOADS: set = set()


def build(owner: QWidget, path=None,
          extras: Iterable[tuple[str, Callable[[], None]]] = (),
          hide: Iterable[str] = ()) -> tuple[QMenu, dict]:
    """메뉴와 ``{"view"|"info"|"gl"|extra 이름: QAction}`` — 테스트가 항목을 본다."""
    menu = menus.make(owner)
    # 아이콘 + 크게 보기 옆 단축 안내(두 번 누르면 같은 창) — 사용자 고름 2026-12-17 'B안'.
    acts = {"view": menu.addAction(rail_icon("search"), f"{i18n.KO.CTX_VIEW_LARGER}\t{i18n.KO.CTX_VIEW_LARGER_HINT}"),
            "info": menu.addAction(rail_icon("doc"), i18n.KO.CTX_PHOTO_INFO),
            "gl": menu.addAction(rail_icon("bars"), i18n.KO.CTX_PHOTO_GL)}
    for key in ("info", "gl"):
        acts[key].setEnabled(path is not None)
    acts["gl"].setVisible(config.GL_HISTOGRAM_READY)     # 준비 전에는 숨긴다(사진 정보 화면의 GL 버튼과 같게)
    for key in hide:                                     # S12 — 눌러도 같은 화면인 항목은 뺀다
        acts[key].setVisible(False)
    extras = list(extras)
    if extras:
        menu.addSeparator()
        for text, fn in extras:
            a = menu.addAction(text)
            a.setData(fn)
            acts[text] = a
    return menu, acts


def ask(owner: QWidget, global_pos, path=None,
        extras: Iterable[tuple[str, Callable[[], None]]] = (),
        hide: Iterable[str] = ()) -> bool:
    """메뉴를 띄운다.  [크게 보기] 면 ``True`` — 나머지는 여기서 처리하고 ``False``."""
    menu, acts = build(owner, path, extras, hide)
    chosen = menu.exec(global_pos)
    menu.deleteLater()
    if chosen is None:
        return False
    if chosen is acts["view"]:
        return True
    if chosen is acts["info"]:
        open_info(owner, path)
    elif chosen is acts["gl"]:
        open_gl(owner, path)
    elif callable(chosen.data()):
        chosen.data()()
    return False


def open_large(owner: QWidget, path, *, scan_at=None, scan=None, find_scan: bool = True,
               origin: Optional[QWidget] = None) -> None:
    """사진 한 장을 큰 화면(``FullscreenViewer`` — 휠 확대 · 끌어 옮기기)으로 — **모든 화면의 단일 입구**.

    Scan 사진이 있으면 어느 화면에서나 [Scan image 보기] 가 생긴다(뒤에서 찾는다 — UI 를 막지 않는다).
    누르면 전체 Scan 위에 이 Defect 는 빨강, 같은 Scan 의 다른 Defect 는 노랑 가는 선이다(사용자 결정 R1).

    - 기본: Color 사진 경로로 찾는다(:func:`coords.scan_image.resolve`).  없으면 아무 표시도 없다(예전처럼).
    - ``scan_at=(웨이퍼 폴더, (x, y))``: Overkill · Zone — Surface.flt 좌표로 찾는다(Color 사진이 없는 Defect 가
      있어서, 의도된 차이).  Scan 을 다루는 화면이라 찾는 중 · 없음도 표시한다.
    - ``scan``: 이미 읽어 둔 ``ScanShown``(사진 정보 화면) — 다시 읽지 않는다.
    - ``find_scan=False``: 찾지 않는다(Zone 의 Height · Scan 없는 웨이퍼 — 그 화면이 이미 '없음' 을 안다).
    - ``origin``: 누른 사진 칸 — 창이 그 자리에서 커져 나온다(S17, 매치 검토 비교 창과 같은 움직임).
    Scan 사진 자체(``.t.``)는 다른 Scan 을 찾지 않고, 그 사진 안 Defect 전부를 노란 상자로 그린다
    (:func:`coords.scan_image.scan_marks` — 그 파일명의 두 수치는 결함 좌표가 아니라 목록 파일 중심을 쓴다)."""
    if path is None:
        return
    from ...coords import scan_image as SI
    from .zoom_window import FullscreenViewer
    path = Path(path)
    try:
        viewer = FullscreenViewer(path, _host(owner), scan_slot=scan_at is not None)
    except Exception:       # noqa: BLE001 — 사진 하나 못 여는 것이 화면을 죽이지 않게(조용히 삼키지 않고 남긴다)
        _LOG.exception("크게 보기를 열지 못함: %s", path)
        from PyQt6.QtGui import QCursor
        from PyQt6.QtWidgets import QToolTip
        QToolTip.showText(QCursor.pos(), i18n.KO.PHOTO_OPEN_FAILED, owner)   # P21 — 먹은 클릭 대신 이유를 잠깐 보인다
        return
    if scan is not None:
        viewer.set_scan(scan)
    elif scan_at is not None:
        folder, xy = scan_at
        _load_into(viewer, ScanLoad(lambda: SI.resolve_xy(folder, xy)))
    elif SI.is_scan_name(path.name):
        # Scan 사진 자체 — 그 안 Defect 전부를 상자로(사용자 요청 2026-12-08).  위치는 목록 파일 중심으로만 낸다.
        th = ScanLoad(view=lambda: SI.scan_marks(path))
        th.signals.done.connect(viewer.set_marks)
        th.start()
    elif find_scan:
        _load_into(viewer, ScanLoad(lambda: SI.resolve(path)))
    sheets.set_origin(viewer, origin)
    _run(viewer)


def open_image(owner: QWidget, name, image, *, overlay=None, others=()) -> None:
    """이미 읽어 둔 그림(전체 Scan · Scan Crop)을 크게.  ``overlay`` = 고른 Defect 범위(빨강), ``others`` = 같은
    Scan 의 다른 Defect 범위(노랑) — 둘 다 그 그림의 픽셀 (left, top, w, h)."""
    from .zoom_window import FullscreenViewer
    _run(FullscreenViewer(Path(str(name)), _host(owner), image=image, overlay=overlay, others=others))


def open_scan(owner: QWidget, shown, fallback=None, fallback_name: str = "") -> None:
    """:class:`ScanLoad` 결과로 전체 Scan + 상자를 크게 — 못 읽었으면(``None``) ``fallback`` 그림(Crop) 그 자체."""
    if shown is not None:
        open_image(owner, shown.path, shown.image, overlay=shown.box, others=shown.others)
    elif fallback is not None:
        open_image(owner, fallback.text("src") or fallback_name, fallback)


def _run(viewer) -> None:
    sheets.run(viewer, full_bleed=True)
    if isinstance(viewer, QObject):
        viewer.deleteLater()        # 닫힌 창(원본 사진을 쥔)이 창 아래 쌓이지 않게 — sheets.run 은 닫힐 때까지 기다린다


def _load_into(viewer, th: "ScanLoad") -> None:
    th.signals.done.connect(viewer.set_scan)   # 뷰어가 먼저 닫혀도 안전 — 묶인 메서드는 위젯이 지워지면 끊긴다
    th.start()


class ScanLoad(QThread):
    """Scan 크게 보기의 뒤 작업 — ``find()``(파일 I/O, :class:`coords.scan_image.ScanMatch` 를 돌려준다) →
    :func:`coords.scan_image.view_of` → ``done(ScanShown | None)``.  ``prefer`` = 그 Crop 을 자른 Scan 경로.

    크게 보기 · Overkill · Zone 의 Scan Crop 크게 보기가 이 하나를 쓴다.  부모 없이 ``_LIVE_LOADS`` 로 붙잡는다."""

    class _Signals(QObject):
        done = pyqtSignal(object)

    def __init__(self, find: Optional[Callable] = None, prefer=None, *,
                 view: Optional[Callable] = None) -> None:
        """``view`` 를 주면 ``find`` 대신 그것이 :class:`coords.scan_image.ScanView` 를 바로 낸다(Scan 사진 자체)."""
        super().__init__()
        self._find, self._prefer, self._view = find, prefer, view
        self.signals = self._Signals()
        _LIVE_LOADS.add(self)
        self.finished.connect(self._forget)

    def _forget(self) -> None:
        _LIVE_LOADS.discard(self)

    def run(self) -> None:      # type: ignore[override]
        shown = None
        try:
            from ...coords import scan_image as SI
            from ...utils.image_io import pil_to_qimage
            from .zoom_window import ScanShown
            v = self._view() if self._view is not None else SI.view_of(self._find(), self._prefer)
            if v is not None:
                shown = ScanShown(pil_to_qimage(v.image), None if v.box is None else tuple(v.box),
                                  tuple(v.others), str(v.path))
        except Exception:       # noqa: BLE001 — 못 읽으면 'Scan 없음' 과 같게(사진 보기는 그대로)
            _LOG.exception("Scan 크게 보기 읽기 실패")
        self.signals.done.emit(shown)


def _host(owner: QWidget) -> Optional[QWidget]:
    """도구 창의 부모 — 타일은 메뉴를 닫은 뒤 다시 그려질 수 있어 창을 부모로 둔다."""
    return owner.window() if owner is not None else None


def open_info(owner: QWidget, path, *, focus=None) -> None:
    """[Defect 정보] — 우클릭 메뉴 · Defect Map 점 더블클릭이 같이 쓰는 입구(S12).

    ``focus`` = 그 Scan 사진에서 고를 Defect(Defect Map 이 Scan 에서 펼친 점).  닫은 창은 지운다(P6)."""
    if path is None:
        return
    from .image_info_dialog import ImageInfoDialog
    kw = {} if focus is None else {"focus": focus}
    _run(ImageInfoDialog(_host(owner), image_path=str(Path(path)), **kw))


def open_gl(owner: QWidget, path) -> None:
    """[GL 히스토그램] — 사진 정보 화면의 [GL 보기] 와 같은 창."""
    if path is None:
        return
    from .gl_viewer_dialog import GlViewerDialog
    _run(GlViewerDialog(_host(owner), image_path=str(Path(path))))   # 닫은 창(사진을 쥔)이 쌓이지 않게(P6)
