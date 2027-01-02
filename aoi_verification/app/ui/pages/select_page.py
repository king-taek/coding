"""Stage 1 — 후보 선별 화면.

레이아웃: 상단 컨트롤 바 (검증 제외 사진 보기 버튼 포함)
        / 좌 (남은 후보) · 중앙 (결정 대상) · 우 (검증 대상).
검증에서 제외한 사진들은 화면을 차지하지 않고, 상단 버튼을 누르면 팝업으로
모아 볼 수 있다.

키보드 단축키 — **화면 배치와 같은 방향**이다:
  →  → 검증 (오른쪽 '검증 대상' 패널로 보낸다)
  ←  → 제외
  Z  → 되돌리기(한 장씩 정한 것은 직전 한 장 · 여러 장을 한 번에 옮긴 것은 그 전부, 현택님 2026-12-31)

★ 예전에는 ←가 검증이었다.  그런데 '검증 대상' 패널은 **오른쪽**이라, 왼쪽을 누르면
  사진이 오른쪽으로 가는 모순이 있었다.  버튼도 [검증][제외] 순이라 화면과 어긋났다.
★ 숫자 키 1·2 는 없앴다.  방향키가 배치를 그대로 따르므로 외울 것이 하나면 충분하다.
"""

from __future__ import annotations

import time
from collections import defaultdict
from dataclasses import dataclass, field
from typing import Optional

from PyQt6.QtCore import (QByteArray, QEvent, QPoint, QPropertyAnimation, QRect,
                          Qt, pyqtSignal)
from PyQt6.QtGui import QKeySequence, QShortcut
from PyQt6.QtWidgets import (QComboBox, QFrame, QGraphicsOpacityEffect, QHBoxLayout,
                             QLabel, QProgressBar, QScrollArea, QSizePolicy,
                             QSplitter, QVBoxLayout, QWidget)

from ... import config, i18n
from .. import theme
from ..deferred import call_later
from ..teardown import tolerate_teardown
from ..undo_keys import bind_undo
from ...models.slot import ImageItem, wafer_title
from ...utils import prefs as _prefs
from .progress_row import ProgressRowMixin
from ..widgets.app_logo import build_logo_label
from ..widgets.gap_bar import GapBar
from ..widgets.neon_button import NeonButton
from ..widgets.no_wheel_slider import SizeRow
from ..widgets.neon_card import NeonCard
from ..widgets.option_group import OptionGroup
from ..widgets.scalable_image import ScalableImage
from ..widgets.slot_section import SlotSection
from ..widgets.thumb_grid import ThumbEntry
from ..widgets.zoom_window import (ZoomWindow, SOURCE_TARGET, SOURCE_EXCLUDED,
                                   SOURCE_CANDIDATES)
from ..widgets import sheet_host as sheets


# ---------------------------------------------------------------------------
class _SlotCombo(QComboBox):
    """닫힌 칸은 슬롯 이름만(장수는 바로 아래 제목에 있다) — 펼친 목록에는 장수까지."""

    NAME_ROLE = Qt.ItemDataRole.UserRole + 1

    def initStyleOption(self, option) -> None:          # noqa: N802
        super().initStyleOption(option)
        option.currentText = self.currentData(self.NAME_ROLE) or option.currentText


@dataclass(frozen=True)
class Moved:
    """여러 장을 한 번에 옮긴 것 — Z 한 번에 모두 있던 자리로 돌아간다(현택님 2026-12-31)."""
    items: list[ImageItem]
    pool: str                                    # 있던 곳 — "queue" | "targets" | "excluded"
    before: dict[str, list[ImageItem]]           # 옮기기 전 그 목록(큐는 키 "" 하나, 나머지는 웨이퍼마다)


def _put_back(now: list, back: set, before: list) -> None:
    """``back`` 을 ``now`` 의 제자리에 — ``before`` 에서 바로 앞에 있던 사진 뒤(없으면 맨 앞)."""
    here, after, at = set(now), defaultdict(list), None
    for it in before:
        if it in back:
            after[at].append(it)
        elif it in here:
            at = it
    now[:] = after[None] + [x for it in now for x in (it, *after.get(it, ()))]


@dataclass(frozen=True)
class Dropped:
    """뺀 웨이퍼 하나가 있던 자리 — [다시 넣기] 가 그대로 되돌린다."""
    queue: list[ImageItem]                       # 큐에 있던 이 웨이퍼 사진
    before: list[ImageItem]                      # 빼기 전 큐 전체(제자리를 찾는 데 쓴다)
    targets: list[ImageItem]
    excluded: list[ImageItem]


@dataclass
class Stage1State:
    """페이지가 들고 있는 상태 (외부에서 주입/회수)."""
    queue: list[ImageItem]                       # 남은 후보 (앞에서 pop)
    targets: dict[str, list[ImageItem]] = field(default_factory=lambda: defaultdict(list))
    excluded: dict[str, list[ImageItem]] = field(default_factory=lambda: defaultdict(list))
    history: list[tuple] = field(default_factory=list)
    # history: 한 장 = ("verify"|"exclude", item) · 여러 장을 한 번에 = ("move", Moved)
    # 이번 실행에서 뺀 웨이퍼 — 사진은 위 세 곳 어디에도 없고, 기록은 제자리에 남아 되돌리기가 건너뛴다.
    dropped: dict[str, Dropped] = field(default_factory=dict)

    def drop(self, slot: str) -> None:
        """웨이퍼 하나를 큐 · 검증 · 제외에서 모두 뺀다."""
        if slot in self.dropped:
            return
        before = list(self.queue)
        self.dropped[slot] = Dropped([it for it in before if it.slot == slot], before,
                                     self.targets.pop(slot, []), self.excluded.pop(slot, []))
        self.queue[:] = [it for it in before if it.slot != slot]

    def undrop(self, slot: str) -> None:
        was = self.dropped.pop(slot)
        _put_back(self.queue, set(was.queue), was.before)
        for pool, items in ((self.targets, was.targets), (self.excluded, was.excluded)):
            if items:
                pool[slot] = list(items)

    def last(self) -> tuple[int, list[ImageItem]]:
        """되돌릴 마지막 기록의 ``(자리, 되돌아올 사진들)`` — 뺀 웨이퍼의 것은 건너뛴다.  없으면 ``(-1, [])``."""
        for at in range(len(self.history) - 1, -1, -1):
            action, what = self.history[at]
            live = [it for it in (what.items if action == "move" else [what]) if it.slot not in self.dropped]
            if live:
                return at, live
        return -1, []

    def undo(self) -> bool:
        """마지막 기록 하나를 되돌린다 — 한 장은 큐 맨 앞으로, 한 번에 옮긴 것은 전부 있던 자리로.
        되돌릴 것이 없으면 False.

        사진은 큐 · 검증 · 제외 중 **한 곳에만** 있어야 한다 — 옮긴 뒤 한 장씩 고쳤으면([가운데로] ·
        [제외로]) 기록과 다른 곳에 있으므로 세 곳 모두에서 빼고 넣는다."""
        at, items = self.last()
        if at < 0:
            return False
        action, what = self.history.pop(at)
        if action == "move" and len(items) < len(what.items):      # 뺀 웨이퍼의 몫은 기록에 남긴다
            left = [it for it in what.items if it.slot in self.dropped]
            self.history.insert(at, ("move", Moved(left, what.pool, what.before)))
        back = set(items)
        lists = [self.queue] + [pool[slot] for pool in (self.targets, self.excluded)
                                for slot in {it.slot for it in items} if slot in pool]
        for lst in lists:
            lst[:] = [x for x in lst if x not in back]
        if action != "move":
            self.queue.insert(0, what)
            return True
        for slot, before in what.before.items():
            if slot in self.dropped:
                continue
            _put_back(self.queue if what.pool == "queue"
                      else getattr(self, what.pool).setdefault(slot, []), back, before)
        return True


class _SidePanel(QFrame):
    """Slot 별 누적 표시 패널 (좌/우/하단 공용).

    [선택 모드] 버튼 클릭 시 inline 체크박스가 아니라 큰 팝업 다이얼로그가
    뜬다 — 사진을 가리지 않고 시원하게 다중 선택 가능.
    """

    selection_action = pyqtSignal(str, str, list)
    # (panel_name, action_id, [ImageItem])

    tile_clicked = pyqtSignal(str, str, object)        # (panel_name, slot, ImageItem)
    plus_clicked = pyqtSignal(str, str)                # (panel_name, slot)
    expand_requested = pyqtSignal(str, str, object)    # (panel_name, slot, ImageItem)

    def __init__(self, name: str, title: str,
                 *, vertical_scroll: bool = True,
                 actions: Optional[list[tuple[str, str, str]]] = None,
                 columns: int = 4,
                 tile_px: Optional[int] = None,
                 inline_select: bool = False,
                 parent=None) -> None:
        super().__init__(parent)
        self._name = name
        self._title = title
        self._actions = list(actions or [])
        self._tile_px = tile_px
        self._inline_select = bool(inline_select)
        self._sections: dict[str, SlotSection] = {}
        self._cached: dict[str, list[ImageItem]] = {}
        self._slot_numbers: dict[str, str] = {}

        self.setProperty("role", "section")
        outer = QVBoxLayout(self)
        outer.setContentsMargins(10, 10, 10, 10)
        outer.setSpacing(8)

        # 헤더 — 제목 + (인라인 선택 도구) + ‘선택 모드’ 버튼
        head = QHBoxLayout()
        ttl = QLabel(title, self)
        ttl.setProperty("role", "paneTitle")
        self._title_label = ttl
        # ★ `role=paneTitle` 은 wordWrap 도 elide 도 없어 **말줄임표 없이 하드 클립**된다 —
        #   1024 폭에서 옛 제목("검증 대상 (검증하기로 한 사진들)")이 189px 을 요구하는데
        #   자리는 135px 이라 "검증 대상 (검증하기로 " 까지만 보였다.  제목을 짧게 줄이고
        #   (i18n) 부연은 지웠다(설명문 금지, 2026-11-24).  **여기에 elide 를 넣어 덮지 않는다** — 넣으면
        #   실측 하네스도 테스트도 '잘림 없음' 으로 읽혀 다음에 제목이 길어져도 아무도
        #   모른다.  대신 회귀 가드가 1024·1280 에서 **온전한 제목**이 들어가는지 잰다
        #   (`dev/tests/test_pane_title_fits.py`).
        head.addWidget(ttl)
        head.addStretch(1)

        if self._actions:
            self._select_btn = NeonButton(i18n.KO.BTN_SELECT_MODE, role="ghost")
            self._select_btn.clicked.connect(self._open_bulk_select)
            head.addWidget(self._select_btn)
        outer.addLayout(head)

        # ★ 타일 클릭 선택(inline_select)은 오랫동안 **아무 데도 연결되지 않은** 죽은
        #   기능이었다 — 테두리만 생기고 그 선택으로 할 수 있는 일이 없었다.  선택이
        #   1장 이상일 때만 일괄 액션을 띄워, 팝업을 열지 않고도 처리하게 한다.
        #
        #   ★ 액션은 **제목 줄이 아니라 그 아래 제 줄**에 둔다.  이 패널은 폭이
        #   330px 남짓이라 제목 + 액션 2개 + [선택 모드] 를 한 줄에 넣으면 서로를
        #   밀어 라벨이 잘린다("선택 1 장 검증" → "1 장", "선택 모드" → "택 모").
        #   실측: 필요 113px, 실제 71px.
        #   ★ 두 액션을 **세로로 쌓는다.**  가로로 나란히 두면 1280x800(패널 263px)에서
        #   장수가 두 자리만 돼도 다시 잘린다(실측 필요 122px / 실제 118px).  세로로
        #   쌓으면 각 버튼이 패널 폭을 통째로 써서 세 자리 장수까지 여유가 있고,
        #   클릭 대상도 커진다(하우스 관습: 클릭 대상은 크고 명확하게).
        self._inline_buttons: list[NeonButton] = []
        # 두 버튼을 한 묶음에 담는다 — 사진을 고르면 그 묶음의 높이가 열린다(`motion.reveal`).
        # 전에는 버튼이 툭 생기며 아래 목록을 밀었다.
        self._inline_host = QWidget(self)
        self._inline_host.hide()
        self._inline_row = QVBoxLayout(self._inline_host)
        self._inline_row.setContentsMargins(0, 0, 0, 0)
        self._inline_row.setSpacing(6)
        if self._inline_select and self._actions:
            for action_id, label_fmt, role in (
                    ("batch_exclude", i18n.KO.BTN_INLINE_EXCLUDE_FMT, "danger"),
                    ("batch_verify", i18n.KO.BTN_INLINE_VERIFY_FMT, "primary")):
                btn = NeonButton(label_fmt.format(n=0), role=role)
                btn.setProperty("labelFmt", label_fmt)
                btn.setProperty("actionId", action_id)
                btn.clicked.connect(
                    lambda _c=False, a=action_id: self._fire_inline_action(a))
                btn.hide()
                # 줄을 통째로 나눠 갖는다 — 글자가 늘어도(세 자리 장수) 잘리지 않는다.
                self._inline_row.addWidget(btn, 1)
                self._inline_buttons.append(btn)
        self._inline_host._revealParts = tuple(self._inline_buttons)
        outer.addWidget(self._inline_host)

        # 스크롤 영역 ---------------------------------------------------
        self._scroll = QScrollArea(self)
        self._scroll.setWidgetResizable(True)
        host = QWidget()
        self._scroll.setWidget(host)
        self._host_layout = QVBoxLayout(host)
        self._host_layout.setContentsMargins(4, 4, 4, 4)
        self._host_layout.setSpacing(10)
        self._host_layout.addStretch(1)

        # 후보 영역은 가로 스크롤이 절대 생기지 않도록 — 타일은 ThumbGrid 가
        # 패널 폭에 맞춰 열 수를 자동 reflow 한다.
        self._scroll.setHorizontalScrollBarPolicy(
            Qt.ScrollBarPolicy.ScrollBarAlwaysOff,
        )
        if not vertical_scroll:
            self._scroll.setVerticalScrollBarPolicy(
                Qt.ScrollBarPolicy.ScrollBarAlwaysOff,
            )

        outer.addWidget(self._scroll, stretch=1)
        self._columns = columns

    # ------------------------------------------------------------------
    def update_data(self, data: dict[str, list[ImageItem]]) -> None:
        """Slot → ImageItem 리스트 매핑으로 패널 갱신."""
        self._cached = {k: list(v) for k, v in data.items() if v}
        self._sections = {}

        while self._host_layout.count():
            item = self._host_layout.takeAt(0)
            w = item.widget()
            if w is not None:
                w.hide()           # 지워지기 전에 칠해지면 새 묶음과 겹친다
                w.deleteLater()

        for slot in sorted(self._cached.keys()):
            sec = SlotSection(slot, columns=self._columns,
                              select_mode=False,
                              inline_select=self._inline_select,
                              truncate=not self._inline_select,
                              tile_px=self._tile_px,
                              slot_no=self._slot_numbers.get(slot), parent=self)
            entries = [ThumbEntry(item=it) for it in self._cached[slot]]
            sec.set_entries(entries)
            sec.tile_clicked.connect(
                lambda ent, s=slot: self.tile_clicked.emit(self._name, s, ent.item)
            )
            sec.plus_clicked.connect(
                lambda s: self.plus_clicked.emit(self._name, s)
            )
            sec.expand_requested.connect(
                lambda ent, s=slot: self.expand_requested.emit(
                    self._name, s, ent.item)
            )
            sec.inline_changed.connect(self._refresh_inline_buttons)
            self._sections[slot] = sec
            self._host_layout.addWidget(sec)
            sec.show()             # 다음 이벤트를 기다리면 [되돌리기] 첫 프레임에 목록이 납작하다
        self._host_layout.addStretch(1)
        self._refresh_inline_buttons()

    # ------------------------------------------------------------------
    def set_slot(self, slot: str, items: list[ImageItem]) -> None:
        """한 슬롯의 섹션만 갱신/생성/제거 — 전체 재생성 없이 증분 갱신(#렉).

        - items 가 비면 그 슬롯 섹션을 제거.
        - 섹션이 있으면 그 섹션의 타일만 다시 그린다(``set_entries``).
        - 없으면 슬롯명 정렬 위치에 새 섹션을 삽입(끝 stretch 앞).
        """
        items = list(items)
        if not items:
            self._cached.pop(slot, None)
            sec = self._sections.pop(slot, None)
            if sec is not None:
                self._host_layout.removeWidget(sec)
                sec.deleteLater()
            return

        self._cached[slot] = items
        entries = [ThumbEntry(item=it) for it in items]
        sec = self._sections.get(slot)
        if sec is not None:
            sec.set_entries(entries)
            return

        sec = SlotSection(slot, columns=self._columns,
                          select_mode=False,
                          inline_select=self._inline_select,
                          truncate=not self._inline_select,
                          tile_px=self._tile_px,
                              slot_no=self._slot_numbers.get(slot), parent=self)
        sec.set_entries(entries)
        sec.tile_clicked.connect(
            lambda ent, s=slot: self.tile_clicked.emit(self._name, s, ent.item)
        )
        sec.plus_clicked.connect(
            lambda s: self.plus_clicked.emit(self._name, s)
        )
        sec.expand_requested.connect(
            lambda ent, s=slot: self.expand_requested.emit(
                self._name, s, ent.item)
        )
        sec.inline_changed.connect(self._refresh_inline_buttons)
        self._sections[slot] = sec
        # 슬롯명 정렬 위치에 삽입 — 끝 stretch 보다 앞.
        ordered = sorted(self._sections.keys())
        idx = ordered.index(slot)
        self._host_layout.insertWidget(idx, sec)

    def cached(self) -> dict[str, list[ImageItem]]:
        return {k: list(v) for k, v in self._cached.items()}

    # ------------------------------------------------------------------
    def remove_item(self, slot: str, item: ImageItem) -> bool:
        """사진 **한 장**만 패널에서 지운다 — 슬롯 전체를 다시 그리지 않는다.

        ★ 결정 1건마다 슬롯 타일을 통째로 재생성하던 경로(300장 슬롯에서 49ms/건 실측)를
        대체한다.  `+N` 트렁케이션이 켜진 패널에서는 숨은 사진이 올라와야 하므로
        `ThumbGrid.remove_entry` 가 False 를 돌려주고, 호출부는 기존 전체 갱신으로 넘어간다."""
        sec = self._sections.get(slot)
        if sec is None:
            return False
        entry = next((e for e in sec.grid._entries if e.item is item), None)
        if entry is None or not sec.remove_entry(entry):
            return False
        rest = [it for it in self._cached.get(slot, []) if it is not item]
        if rest:
            self._cached[slot] = rest
        else:                      # 마지막 한 장 → 섹션째 제거
            self._cached.pop(slot, None)
            self._sections.pop(slot, None)
            self._host_layout.removeWidget(sec)
            sec.deleteLater()
        self._refresh_inline_buttons()
        return True

    # ------------------------------------------------------------------
    # 인라인 선택 — 타일 클릭=선택 / 더블클릭=해제.  일괄작업·드래그는
    # ‘선택 모드’ 팝업으로 일원화했으므로 여기엔 전체선택(Ctrl+A) 헬퍼만 둔다.
    # ------------------------------------------------------------------
    def _set_all_inline(self, selected: bool) -> None:
        for sec in self._sections.values():
            sec.grid.set_all_inline_selected(selected)
        self._refresh_inline_buttons()

    def inline_selected_items(self) -> list[ImageItem]:
        """전 슬롯에서 인라인으로 고른 사진들(슬롯 순서 유지)."""
        out: list[ImageItem] = []
        for slot in sorted(self._sections.keys()):
            out.extend(e.item for e in self._sections[slot].inline_selected())
        return out

    def clear_inline_selection(self) -> None:
        """선택 표시를 지운다 — 액션 실행 뒤/화면을 떠날 때 스테일 테두리 방지."""
        self._set_all_inline(False)

    def set_texts(self, title: str, labels: dict[str, str]) -> None:
        """제목·액션 라벨을 바꿔 끼운다(Defect 추출 ↔ 매칭).

        ``labels`` 는 action_id → 라벨(일괄 선택 팝업)과 ``"inline:<action_id>"`` →
        개수 서식(인라인 버튼)이다.  없는 키는 그대로 둔다."""
        self._title = title
        self._title_label.setText(title)
        self._actions = [(a, labels.get(a, lab), role)
                         for a, lab, role in self._actions]
        for btn in self._inline_buttons:
            fmt = labels.get("inline:" + str(btn.property("actionId")))
            if fmt:
                btn.setProperty("labelFmt", fmt)
        self._refresh_inline_buttons()

    def _refresh_inline_buttons(self) -> None:
        n = len(self.inline_selected_items())
        for btn in getattr(self, "_inline_buttons", ()):
            fmt = btn.property("labelFmt") or "{n}"
            btn.setText(fmt.format(n=n))
        host = getattr(self, "_inline_host", None)
        if host is not None:
            from .. import motion
            motion.reveal(host, n > 0 and bool(self._inline_buttons))

    def _fire_inline_action(self, action_id: str) -> None:
        items = self.inline_selected_items()
        if not items:
            return
        self.clear_inline_selection()
        self.selection_action.emit(self._name, action_id, items)

    # ------------------------------------------------------------------
    def _open_bulk_select(self) -> None:
        """[선택 모드] 클릭 → 큰 팝업 다이얼로그 띄움."""
        from ..widgets.bulk_select_dialog import BulkSelectDialog
        if not self._cached:
            return
        dlg = BulkSelectDialog(
            title=i18n.KO.BULK_SELECT_TITLE_FMT.format(panel=self._title),
            data=self._cached,
            actions=self._actions,
            parent=self,
            slot_numbers=self._slot_numbers,
        )
        dlg.selection_action.connect(
            lambda action_id, items: self.selection_action.emit(
                self._name, action_id, items,
            )
        )
        sheets.run(dlg, full_bleed=True)


# ---------------------------------------------------------------------------
class SelectPage(ProgressRowMixin, QWidget):
    """Stage 1 메인 위젯."""

    # 외부로 전달되는 시그널
    finished = pyqtSignal()                             # 큐가 모두 비었을 때
    state_changed = pyqtSignal()                        # 자동 저장 트리거
    # ★ Stage 2 의 [← 설정으로] 와 대칭.  이게 없어서 폴더를 잘못 고르고 들어오면
    #   되돌아갈 길이 없었다(선택 종료 → 매칭 → 검토 → 결과 → 새 검증, 5단계 우회).
    cancelled = pyqtSignal()

    PANEL_LEFT = "left"
    PANEL_RIGHT = "right"
    PANEL_BOTTOM = "bottom"

    # 좁은 창 (≤ THRESH_LO) 에선 좌/중/우 3-pane 을 위→아래 세로 스택으로
    # 자동 전환 → 가로 스크롤 회피.  넓은 창 (≥ THRESH_HI) 에선 원래 가로
    # 배치.  hysteresis 갭으로 임계 근처에서 flicker 방지 (#2).
    _RESPONSIVE_THRESH_LO = 960
    _RESPONSIVE_THRESH_HI = 1080

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self._state: Stage1State | None = None
        self._extract = False          # Defect 추출에 쓰는 중인가(`set_extract_mode`)
        self._current: Optional[ImageItem] = None
        self._phase_b_already_matched: dict[str, list[ImageItem]] = {}
        # 스플리터 방향을 첫 showEvent 에서 한 번만 확정했는지 (#cold-start).
        self._orientation_seeded = False
        self._build()

    # ------------------------------------------------------------------
    def _build(self) -> None:
        root = QVBoxLayout(self)
        pm = theme.PROFILE.page_margin
        root.setContentsMargins(pm, 16, pm, 16)
        root.setSpacing(10)

        # 상단 바 -------------------------------------------------------
        # 로고는 표제 줄 왼쪽 끝 — 설정 화면과 같은 머리말(밴드 한 줄을 본문에 돌려준다).
        top = QHBoxLayout()
        top.addWidget(build_logo_label(self))
        top.addSpacing(16)
        self.title = QLabel(i18n.KO.STAGE1_TITLE, self)
        self.title.setProperty("role", "title")
        top.addWidget(self.title)
        # ── 진행 상태는 **표제 바로 옆**이다 (구조개편 2안-B) ────────────────────
        # ★ 예전엔 이 두 라벨이 액션 버튼 **뒤**, 줄의 오른쪽 끝에 있었다.  진행률은
        #   이 화면의 핵심 상태인데 위계가 최하위였고, 화면마다 자리가 달라 눈의
        #   이동이 학습되지 않았다.  표제 옆으로 옮기면 '무슨 화면 · 어디까지' 가
        #   한 시선에 읽히고, 다섯 화면이 같은 규약을 쓴다.
        #   (하단 상태바는 그대로 둔다 — 크레딧·메모리는 계속 거기 산다.)
        top.addSpacing(14)
        self.progress_label = QLabel("", self)
        self.progress_label.setProperty("role", "muted")
        top.addWidget(self.progress_label)
        # 수치는 한 등급 위로 — 모노 본문 잉크(자릿수가 바뀌어도 흔들리지 않는다).
        self.progress_count = QLabel("", self)
        self.progress_count.setProperty("role", "progressCountLg")
        top.addWidget(self.progress_count)
        top.addStretch(1)
        # [검증 제외 사진 보기 (n)] — 제외된 사진은 화면에서 숨기고,
        # 이 버튼으로 팝업에서 모아 본다. 0 장이면 비활성.
        self.btn_view_excluded = NeonButton(
            self._tx("BTN_VIEW_EXCLUDED_FMT").format(n=0), role="ghost",
        )
        self.btn_view_excluded.clicked.connect(self._open_excluded_dialog)
        self.btn_view_excluded.setEnabled(False)
        top.addWidget(self.btn_view_excluded)
        # [선택 종료] — 남은 미결정 사진을 모두 ‘검증 제외’ 로 처리하고
        # Stage 2 로 진행 (사용자 결정).  큐가 비어 있으면 자동 비활성.
        # ★ 조회용 [검증 제외 사진 보기] 와 물리적으로 떼어 놓는다 — 8px 간격으로
        #   붙어 있으면 한 칸 옆을 잘못 눌러 파괴 흐름의 확인창으로 들어간다.
        top.addSpacing(24)
        self.btn_end_selection = NeonButton(
            i18n.KO.BTN_END_SELECTION, role="primary",
        )
        self.btn_end_selection.clicked.connect(self._end_selection_now)
        self.btn_end_selection.setEnabled(False)
        top.addWidget(self.btn_end_selection)
        root.addLayout(top)

        # 제목 줄 바로 아래 폭 전체 진행 눈금 — 표시 전용(텍스트 없음, 채움 스냅).
        self.progress_bar = QProgressBar(self)
        self.progress_bar.setProperty("role", "pageProgress")
        self.progress_bar.setTextVisible(False)
        self.progress_bar.setVisible(False)
        root.addWidget(self.progress_bar)

        # 덜 복사된 웨이퍼 — 온전하면 줄이 없다(`ui/gap_flow.py` 가 채운다).
        self.gap_bar = GapBar(self)
        root.addWidget(self.gap_bar)

        # 중앙 3-pane — QSplitter 로 사용자 조절 + 상태 영속 -------------
        self._h_splitter = QSplitter(Qt.Orientation.Horizontal, self)
        self._h_splitter.setHandleWidth(6)
        self._h_splitter.setChildrenCollapsible(False)

        # LEFT --------------------------------------------------------
        # 측면 패널 타일 — 기본(240px)의 50% (사용자 요청).  같은 패널 폭에서
        # 한 줄에 더 많은 사진이 들어가고 한눈에 더 많은 후보를 비교할 수 있다.
        side_tile = config.Sizing.SIDE_TILE_PX      # 사이드 패널 타일(=120, D2)
        self.left_panel = _SidePanel(
            self.PANEL_LEFT, i18n.KO.PANEL_LEFT_CANDIDATES,
            actions=[
                # 가운데 버튼 줄과 **같은 순서**(제외 왼쪽 · 검증 오른쪽)로 둔다 —
                # 한 화면에서 두 곳의 순서가 다르면 손이 헷갈린다.
                ("batch_exclude", i18n.KO.BTN_BATCH_EXCLUDE, "danger"),
                ("batch_verify", i18n.KO.BTN_BATCH_VERIFY, "primary"),
            ],
            # 타일 절반 크기 → 같은 폭에 3 열 그리드 깔리도록.
            columns=3,
            tile_px=side_tile,
            inline_select=True,        # 타일 클릭=선택 / 더블클릭=크게 보기 (Ctrl+A=전체)
        )
        self.left_panel.selection_action.connect(self._on_batch_action)
        self.left_panel.tile_clicked.connect(self._on_tile_click)
        self.left_panel.plus_clicked.connect(self._on_plus_click)
        # 후보 패널은 확대(줌) 모드를 두지 않는다 — 크게 보기는 더블클릭 · 우클릭 메뉴.
        # 3 col × (120 thumb + 14 padding) + spacing + 패널 padding 을 담을 최소
        # 너비.  좁은 창에선 세로 스택으로 reflow 되어 무관.
        self.left_panel.setMinimumWidth(220)
        self._build_slot_jump()
        self._h_splitter.addWidget(self.left_panel)

        # CENTER ------------------------------------------------------
        center_card = NeonCard(role="card", parent=self)
        cl = center_card.body()
        center_title = QLabel(i18n.KO.PANEL_CENTER_DECIDE, center_card)
        self._center_title = center_title
        center_title.setProperty("role", "paneTitle")
        center_title.setAlignment(Qt.AlignmentFlag.AlignCenter)
        cl.addWidget(center_title)

        # Slot 명 (파일명은 표시하지 않음) -----------------------------
        self.slot_label = QLabel("", center_card)
        self.slot_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.slot_label.setProperty("role", "slotLabel")
        cl.addWidget(self.slot_label)

        # 사진 크기 슬라이더 -------------------------------------------
        # ★ 이 줄은 **사진 아래**에 붙인다(아래 `cl.addLayout(size_row)`).  한 장씩
        #   판단하는 카드의 시선 축은 슬롯 → 사진 → 판단 버튼인데, 세션에 한 번쯤
        #   만지는 설정 컨트롤이 그 한가운데를 가로지르면 매 판단마다 사진 시작점이
        #   ~34px 내려간다.  검토 화면이 이미 '크기 조절은 가장자리' 선례를 세웠다.
        size_row = QHBoxLayout()
        size_row.setSpacing(8)
        # 모니터 크기에 맞춰 자동 시작값. 사용자가 바꾸면 세션 동안만 유지되고
        # 프로그램 재시작 시 다시 자동 맞춤으로 초기화 (prefs 저장 안 함).
        size_box = SizeRow(ScalableImage.MIN_LONG_EDGE, ScalableImage.MAX_LONG_EDGE,
                           ScalableImage.auto_fit_long_edge(), parent=center_card)
        self.size_slider, self.size_value = size_box.slider, size_box.value_label
        self.size_slider.valueChanged.connect(self._on_size_changed)
        size_row.addWidget(size_box, stretch=1)
        # 가운데 확대 — 결함은 사진 정중앙에 있다.  가운데 50%·30% 만 잘라 크게 본다.
        size_row.addSpacing(12)
        crop_label = QLabel(i18n.KO.CENTER_CROP_LABEL, center_card)
        crop_label.setProperty("role", "muted")
        _crop_now = str(getattr(_prefs.load(), "select_center_crop", "100"))
        self.crop_group = OptionGroup(
            [("100", i18n.KO.CENTER_CROP_FULL), ("50", "50%"), ("30", "30%")],
            current=_crop_now if _crop_now in ("100", "50", "30") else "100",
            role="segment", min_tile_w=56, fixed_cols=3, activate_on_arrow=False,
            parent=center_card)
        self.crop_group.selection_changed.connect(self._on_crop_changed)
        size_row.addWidget(crop_label)
        size_row.addWidget(self.crop_group)

        # 이미지 (스크롤 영역) -----------------------------------------
        self.center_img = ScalableImage(center_card)
        self.center_img.set_target_size(self.size_slider.value())      # 막대에 적힌 크기로 연다
        self.center_img.installEventFilter(self)   # 사진이 그려졌는지 = 입력 잠금 해제 · 누르면 크게
        self.center_img.setCursor(Qt.CursorShape.PointingHandCursor)
        self.center_img.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.center_img.customContextMenuRequested.connect(self._on_center_menu)
        self.center_img.set_center_crop(int(self.crop_group.current_key() or "100") / 100)
        self._img_scroll = QScrollArea(center_card)
        self._img_scroll.setWidgetResizable(False)
        self._img_scroll.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._img_scroll.setWidget(self.center_img)
        self.center_img.fill_until_moved(self._img_scroll, self.size_slider)
        # 색은 QSS 가 준다 — 인스턴스 스타일시트로 굽지 않는다.
        self._img_scroll.setProperty("role", "imageViewport")
        self._img_scroll.setMinimumHeight(300)
        self._img_scroll.setSizePolicy(QSizePolicy.Policy.Expanding,
                                       QSizePolicy.Policy.Expanding)
        cl.addWidget(self._img_scroll, stretch=1)
        cl.addLayout(size_row)          # 설정은 시선 축 밖(사진 아래) — 위 주석 참조

        # 버튼 줄 (사진 밑에 명확히 분리) -------------------------------
        btn_row = QHBoxLayout()
        btn_row.setSpacing(10)
        btn_row.setContentsMargins(0, 6, 0, 0)
        self.btn_verify = NeonButton("✓  " + i18n.KO.BTN_VERIFY, role="primary")
        self.btn_exclude = NeonButton("✕  " + i18n.KO.BTN_EXCLUDE, role="danger")
        self.btn_undo = NeonButton(i18n.KO.BTN_UNDO, role="ghost")
        self.btn_verify.setToolTip(i18n.KO.SHORTCUT_TOOLTIP)
        self.btn_exclude.setToolTip(i18n.KO.SHORTCUT_TOOLTIP)
        self.btn_undo.setToolTip(i18n.KO.SHORTCUT_TOOLTIP)
        self.btn_verify.clicked.connect(lambda: self._decide_input("verify"))
        self.btn_exclude.clicked.connect(lambda: self._decide_input("exclude"))
        self.btn_undo.clicked.connect(self._undo)
        btn_row.addWidget(self.btn_undo)
        btn_row.addStretch(1)
        # ★ 순서가 곧 방향이다 — [제외]가 왼쪽, [검증]이 오른쪽.  오른쪽 패널이
        #   '검증 대상' 이므로 "오른쪽으로 보내면 오른쪽에 쌓인다" 가 성립한다.
        #   방향키(→ 검증 / ← 제외)도 이 배치를 그대로 따른다.
        btn_row.addWidget(self.btn_exclude)
        btn_row.addWidget(self.btn_verify)
        self._btn_row = btn_row          # 배치 계약 테스트가 잡을 수 있게.
        cl.addLayout(btn_row)

        center_card.setMinimumWidth(360)
        self._h_splitter.addWidget(center_card)

        # RIGHT — 좌측과 동일한 절반 타일 크기 + 3열 그리드 (사용자 요청).
        self.right_panel = _SidePanel(
            self.PANEL_RIGHT, i18n.KO.PANEL_RIGHT_TARGETS,
            actions=[
                ("to_exclude", i18n.KO.BTN_MOVE_TO_EXCLUDE, "warn"),
                ("recenter", i18n.KO.BTN_BACK_TO_CENTER, "ghost"),
            ],
            columns=3,
            tile_px=side_tile,
        )
        self.right_panel.selection_action.connect(self._on_batch_action)
        self.right_panel.tile_clicked.connect(self._on_tile_click)
        self.right_panel.plus_clicked.connect(self._on_plus_click)
        self.right_panel.setMinimumWidth(220)
        self._h_splitter.addWidget(self.right_panel)

        self._h_splitter.setStretchFactor(0, 2)
        self._h_splitter.setStretchFactor(1, 4)
        self._h_splitter.setStretchFactor(2, 2)

        root.addWidget(self._h_splitter, stretch=1)

        # 저장된 분할 비율 복원 + 변경 시 영속화 -------------------------
        _p2 = _prefs.load()
        if _p2.splitter_state_select_h:
            self._h_splitter.restoreState(
                QByteArray.fromBase64(_p2.splitter_state_select_h.encode("ascii"))
            )
        self._h_splitter.splitterMoved.connect(self._save_splitter_state)

        # 단축키 — 화면 배치와 같은 방향(오른쪽 = 검증) ------------------
        # ★ 키를 누르고 있어도 한 장만 넘긴다 — 자동 반복이면 보지 못한 사진까지
        #   연달아 결정된다.
        for key, action in (("Right", "verify"), ("Left", "exclude")):
            sc = QShortcut(QKeySequence(key), self,
                           activated=lambda a=action: self._decide_input(a))
            sc.setAutoRepeat(False)
        bind_undo(self, self._undo)                                        # Z · Ctrl+Z
        # Ctrl+A — 좌측 후보 패널 전체 선택 (#2).
        QShortcut(QKeySequence.StandardKey.SelectAll, self,
                  activated=self._select_all_candidates)

    def _build_slot_jump(self) -> None:
        """후보 패널 머리 아래 '슬롯 고르기' 줄 — **한 슬롯 모드에서만** 보인다.

        사진이 많아(`SELECT_SINGLE_SLOT_THRESHOLD`) 후보 패널이 지금 슬롯만 보여 줄 때,
        예전에는 다른 슬롯으로 갈 길이 없었다 — 큐 맨 앞 슬롯을 다 끝내기 전에는 다른
        슬롯 사진을 볼 수도 고를 수도 없었다(실측 신고: KLA 처럼 결함이 아주 많은
        웨이퍼에서 Defect 추출 때 '슬롯 선택이 안 된다').  고른 슬롯의 남은 사진을
        큐 앞으로 옮길 뿐이라 결정·되돌리기 기록은 그대로다."""
        host = QWidget(self.left_panel)
        host.setProperty("role", "rowHost")
        # 라벨을 위에 둔다 — 후보 패널은 좁아서 옆에 두면 WaferID 가 잘린다.
        row = QVBoxLayout(host)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(4)
        label = QLabel(i18n.KO.SLOT_JUMP_LABEL, host)
        label.setProperty("role", "muted")
        self.slot_jump = _SlotCombo(host)
        self.slot_jump.setProperty("role", "slotJump")
        self.slot_jump.setSizeAdjustPolicy(
            QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self.slot_jump.setMinimumContentsLength(8)
        self.slot_jump.activated.connect(self._on_slot_jump)
        row.addWidget(label)
        row.addWidget(self.slot_jump)
        host.setVisible(False)
        self.left_panel.layout().insertWidget(1, host)
        self._slot_jump_host = host
        self._slot_jump_key: tuple = ()

    def _refresh_slot_jump(self) -> None:
        """슬롯 고르기 목록을 지금 큐에 맞춘다 — 남은 사진이 있는 슬롯만."""
        host = getattr(self, "_slot_jump_host", None)
        if host is None:
            return
        remaining: dict[str, int] = defaultdict(int)
        if self._state is not None:
            for it in self._state.queue:
                remaining[it.slot] += 1
        cur = self._current.slot if self._current is not None else None
        show = self._is_single_slot_mode() and len(remaining) > 1
        from .. import motion
        motion.reveal(host, show)
        if not show:
            return
        key = (tuple(sorted(remaining.items())), cur)
        if key == self._slot_jump_key:
            return
        self._slot_jump_key = key
        self.slot_jump.blockSignals(True)
        self.slot_jump.clear()
        for slot in sorted(remaining):
            name = wafer_title(slot, self._slot_numbers.get(slot))
            text = i18n.KO.SLOT_JUMP_ITEM_FMT.format(slot=name, n=remaining[slot])
            self.slot_jump.addItem(text, slot)
            self.slot_jump.setItemData(self.slot_jump.count() - 1, name, _SlotCombo.NAME_ROLE)
        # 펼친 목록은 패널보다 넓어도 된다 — 슬롯 이름이 잘리지 않게.
        fm = self.slot_jump.fontMetrics()
        widest = max(fm.horizontalAdvance(self.slot_jump.itemText(i))
                     for i in range(self.slot_jump.count()))
        self.slot_jump.view().setMinimumWidth(widest + 40)
        idx = self.slot_jump.findData(cur)
        if idx >= 0:
            self.slot_jump.setCurrentIndex(idx)
        self.slot_jump.blockSignals(False)

    def _on_slot_jump(self, index: int) -> None:
        """고른 슬롯의 남은 사진을 큐 맨 앞으로(순서 유지) — 그 슬롯의 첫 장이 가운데로."""
        if self._state is None:
            return
        slot = self.slot_jump.itemData(index)
        if not slot or (self._current is not None and self._current.slot == slot):
            return
        q = self._state.queue
        q[:] = [it for it in q if it.slot == slot] + [it for it in q if it.slot != slot]
        self.left_panel.clear_inline_selection()
        self._advance_to_next()

    def _select_all_candidates(self) -> None:
        if self.isVisible():
            self.left_panel._set_all_inline(True)

    # ------------------------------------------------------------------
    # ------------------------------------------------------------------
    def resizeEvent(self, event):                       # noqa: N802
        super().resizeEvent(event)
        self._update_splitter_orientation()

    def showEvent(self, event):                         # noqa: N802
        super().showEvent(event)
        # 실제로 보여질 때의 너비로 방향을 한 번 확정한다. 구성 중 잠깐 좁아졌다
        # 다시 넓어지는 과도기 때문에 세로로 굳는 버그를 방지 — 히스테리시스는
        # 그 이후의 사용자 리사이즈에만 적용된다.
        if not self._orientation_seeded:
            self._seed_splitter_orientation()

    def _seed_splitter_orientation(self) -> None:
        """히스테리시스 없이 중점 기준으로 초기 방향을 확정 (#cold-start)."""
        if not hasattr(self, "_h_splitter"):
            return
        w = self.width()
        mid = (self._RESPONSIVE_THRESH_LO + self._RESPONSIVE_THRESH_HI) // 2
        target = (Qt.Orientation.Horizontal if w >= mid
                  else Qt.Orientation.Vertical)
        if self._h_splitter.orientation() != target:
            self._h_splitter.setOrientation(target)
            self._h_splitter.setSizes([300, 600, 300]
                                      if target == Qt.Orientation.Horizontal
                                      else [200, 500, 200])
        self._orientation_seeded = True

    def _update_splitter_orientation(self) -> None:
        """창 폭에 따라 H ↔ V splitter 전환 — 가로 스크롤 없이 reflow."""
        if not hasattr(self, "_h_splitter"):
            return
        # 첫 표시(showEvent)로 방향이 확정되기 전의 구성 중 리사이즈는 무시 —
        # 과도기 너비로 방향이 잘못 굳는 것을 막는다.
        if not self._orientation_seeded:
            return
        cur = self._h_splitter.orientation()
        w = self.width()
        # hysteresis — 임계 근처에서 토글이 깜빡이지 않도록.
        if cur == Qt.Orientation.Horizontal and w < self._RESPONSIVE_THRESH_LO:
            self._h_splitter.setOrientation(Qt.Orientation.Vertical)
            self._h_splitter.setSizes([200, 500, 200])
        elif cur == Qt.Orientation.Vertical and w > self._RESPONSIVE_THRESH_HI:
            self._h_splitter.setOrientation(Qt.Orientation.Horizontal)
            self._h_splitter.setSizes([300, 600, 300])

    # ------------------------------------------------------------------
    def _save_splitter_state(self, *args) -> None:
        try:
            _prefs.patch(
                splitter_state_select_h=bytes(
                    self._h_splitter.saveState().toBase64()
                ).decode("ascii"),
            )
        except Exception:
            pass

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------
    def _tx(self, key: str) -> str:
        """화면 문구 — Defect 추출 중이면 `EXTRACT_SELECT_TEXT` 의 같은 키가 이긴다."""
        if self._extract and key in i18n.KO.EXTRACT_SELECT_TEXT:
            return i18n.KO.EXTRACT_SELECT_TEXT[key]
        return getattr(i18n.KO, key)

    def set_reverse(self, on: bool, cross: bool = False) -> None:
        """교차검증 방향 표기 — 표제만 바꾼다(조작·배치는 같다).

        ``on`` = 두 번째 방향(검증 → 기준).  큐에는 검증 사진 중 첫 방향에서 짝을
        못 찾은 것만 들어온다(사용자 결정).  ``cross`` 이고 ``on`` 이 아니면 첫 방향."""
        self.title.setText(i18n.KO.STAGE1_TITLE + i18n.direction_suffix(on, cross))
        if on:                      # 2차에는 짝이 있는 웨이퍼뿐이고 폴더를 다시 읽지 않는다
            self.gap_bar.show_state((), (), side_names={})

    def set_extract_mode(self, on: bool) -> None:
        """Defect 추출 ↔ 매칭 — 같은 선별 화면의 '검증' 문구를 '추출' 로 바꿔 끼운다.

        추출에는 검증이 없다(사용자 지적: 추출 모드 전반 UI/UX).  조작·배치는 그대로다."""
        self._extract = bool(on)
        t = self._tx
        self.left_panel.set_texts(
            t("PANEL_LEFT_CANDIDATES"),
            {"batch_exclude": t("BTN_BATCH_EXCLUDE"),
             "batch_verify": t("BTN_BATCH_VERIFY"),
             "inline:batch_verify": t("BTN_INLINE_VERIFY_FMT")})
        self.right_panel.set_texts(t("PANEL_RIGHT_TARGETS"), {})
        self._center_title.setText(t("PANEL_CENTER_DECIDE"))
        self.btn_verify.setText("✓  " + t("BTN_VERIFY"))
        for b in (self.btn_verify, self.btn_exclude, self.btn_undo):
            b.setToolTip(t("SHORTCUT_TOOLTIP"))
        self._refresh_excluded_button()

    def load_state(self,
                   queue: list[ImageItem],
                   targets: dict[str, list[ImageItem]] | None = None,
                   excluded: dict[str, list[ImageItem]] | None = None,
                   history: list[tuple[str, ImageItem]] | None = None,
                   phase_b_already_matched: dict[str, list[ImageItem]] | None = None,
                   slot_numbers: dict[str, str] | None = None,
                   dropped: dict[str, Dropped] | None = None,
                   ) -> None:
        self._slot_numbers = dict(slot_numbers or {})
        for panel in (self.left_panel, self.right_panel):
            panel._slot_numbers = self._slot_numbers
        self._state = Stage1State(
            queue=list(queue),
            targets=defaultdict(list, {k: list(v) for k, v in (targets or {}).items()}),
            excluded=defaultdict(list, {k: list(v) for k, v in (excluded or {}).items()}),
            history=list(history or []),
            dropped=dict(dropped or {}),
        )
        self._phase_b_already_matched = phase_b_already_matched or {}
        self._refresh_undo_button()
        self._refresh_all()
        self._advance_to_next()

    def get_state(self) -> Stage1State | None:
        return self._state

    # ------------------------------------------------------------------
    # 덜 복사된 웨이퍼 — 빼기 · 다시 넣기 · 새로 온 사진 더하기(`ui/gap_flow.py`)
    # ------------------------------------------------------------------
    def _keep_showing(self, change) -> None:
        """큐를 고치되 보고 계시던 사진은 가운데에 그대로 둔다 — 없어졌을 때만 다음 사진으로."""
        change()
        q, cur = self._state.queue, self._current
        if cur is not None and cur in q and q[0] is not cur:
            q.remove(cur)
            q.insert(0, cur)
        self._refresh_undo_button()
        if cur is not None and q and q[0] is cur:
            self._set_progress(cur.slot, self._already_decided_count(), self._total_count())
            self._refresh_all()
        else:
            self._advance_to_next(finish=False)
            if not q:                       # 볼 사진이 없어도 끝내지 않는다 — [선택 종료] 를 누르셔야 넘어간다
                self._refresh_all()
        self.state_changed.emit()

    def drop_slots(self, slots) -> None:
        if self._state is not None:
            self._keep_showing(lambda: [self._state.drop(s) for s in slots])

    def undrop_slots(self, slots) -> None:
        if self._state is not None:
            self._keep_showing(lambda: [self._state.undrop(s) for s in slots])

    def add_photos(self, items: list[ImageItem]) -> None:
        """새로 온 사진을 그 웨이퍼 뒤에 끼운다 — 이미 정하신 것은 그대로다."""
        st = self._state
        if st is None:
            return
        have = {*st.queue, *(it for pool in (st.targets, st.excluded) for v in pool.values() for it in v)}
        new = [it for it in items if it not in have]

        def insert() -> None:
            for it in new:
                at = next((i + 1 for i in range(len(st.queue) - 1, -1, -1) if st.queue[i].slot == it.slot), None)
                if at is None:              # 그 웨이퍼 사진이 큐에 없다 — 이름순 자리
                    at = next((i for i, q in enumerate(st.queue) if q.slot > it.slot), len(st.queue))
                st.queue.insert(at, it)
        if new:
            self._keep_showing(insert)

    def set_slot_numbers(self, numbers: dict[str, str]) -> None:
        self._slot_numbers = dict(numbers)
        for panel in (self.left_panel, self.right_panel):
            panel._slot_numbers = self._slot_numbers

    # ------------------------------------------------------------------
    # Internals
    # ------------------------------------------------------------------
    # ------------------------------------------------------------------
    # 표시 모드 / 슬롯별 표시 항목 (one-slot 모드 반영, #렉)
    # ------------------------------------------------------------------
    def _is_single_slot_mode(self) -> bool:
        """측당 총 사진이 임계 이상이면 현재 슬롯만 표시(위젯 수 최소화)."""
        if self._state is None:
            return False
        return self._total_count() >= config.SELECT_SINGLE_SLOT_THRESHOLD

    def _left_items_for_slot(self, slot: str) -> list[ImageItem]:
        """좌(후보) 패널에 그 슬롯이 보여줄 항목 = 큐 항목 − 현재 결정중 사진."""
        if self._state is None:
            return []
        if self._is_single_slot_mode() and (
                self._current is None or slot != self._current.slot):
            return []
        items = [it for it in self._state.queue if it.slot == slot]
        if self._current is not None and self._current.slot == slot:
            items = [it for it in items if it is not self._current]
        return items

    def _right_items_for_slot(self, slot: str) -> list[ImageItem]:
        """우(검증 대상) 패널에 그 슬롯이 보여줄 항목 — **모든 슬롯을 보여준다.**

        ★ one-slot 모드(`_is_single_slot_mode`)를 여기에는 걸지 않는다.  예전에는
        좌·우 양쪽에 걸려 있어서, 슬롯이 넘어가는 순간 이 패널의 `SlotSection` 이
        통째로 파괴됐다 사용자가 되돌아올 때 다시 만들어졌다 — 사용자가 신고한
        "후보 선별에서 slot별로 처리될 때 검증 대상 쪽 사진의 썸네일이 초기화된다"
        가 그것이다.  게다가 지금까지 고른 것이 화면에서 사라져 무엇을 골랐는지
        확인할 수도 없었다.

        위젯 수가 터지는 곳은 **후보(좌) 패널**이다(큐 전체가 들어온다).  이쪽은
        사용자가 직접 고른 것만 들어오고, `SlotSection(truncate=True)` 이라
        (우측은 `inline_select=False`) `+N` 으로 잘려 위젯 수가 이미 묶여 있다."""
        if self._state is None:
            return []
        return list(self._state.targets.get(slot, []))

    def _update_slots_incremental(self, slots, *, dropped_left=()) -> None:
        """주어진 슬롯들만 좌·우 패널에서 증분 갱신(전체 재생성 없음, #렉).

        ``dropped_left`` 는 좌측 패널에서 **딱 그 사진만** 빠진 경우다(결정 1건 →
        결정된 사진 + 새 현재 사진).  그때는 슬롯 전체를 다시 그리지 않고 타일 한 장만
        떼어 낸다 — 300장 슬롯에서 결정 1건당 49ms(3프레임) 걸리던 재생성을 없앤다.
        `+N` 트렁케이션 패널이면 `remove_item` 이 False 를 돌려주므로 그때만 전체 갱신."""
        fast_ok = True
        for item in dropped_left:
            if item is None or not self.left_panel.remove_item(item.slot, item):
                fast_ok = False
                break
        for s in slots:
            if not s:
                continue
            if not fast_ok:
                self.left_panel.set_slot(s, self._left_items_for_slot(s))
            self.right_panel.set_slot(s, self._right_items_for_slot(s))

    def _refresh_all(self) -> None:
        if self._state is None:
            return
        if self._is_single_slot_mode():
            cur = self._current.slot if self._current is not None else None
            left = {cur: self._left_items_for_slot(cur)} if cur else {}
            self.left_panel.update_data(left)
            # ★ 우측은 슬롯을 좁히지 않는다 — 지금까지 고른 것을 계속 보여 준다
            #   (`_right_items_for_slot` 주석 참조).
            self.right_panel.update_data(
                {k: list(v) for k, v in self._state.targets.items()})
        else:
            # left = 남은 큐를 Slot 별로 그룹화
            left_groups: dict[str, list[ImageItem]] = defaultdict(list)
            for it in self._state.queue:
                left_groups[it.slot].append(it)
            # 현재 결정 중인 사진은 left 에서 제외
            if self._current is not None and self._current in left_groups[self._current.slot]:
                left_groups[self._current.slot].remove(self._current)
                if not left_groups[self._current.slot]:
                    left_groups.pop(self._current.slot, None)
            self.left_panel.update_data(left_groups)
            self.right_panel.update_data(
                {k: list(v) for k, v in self._state.targets.items()})
        self._refresh_excluded_button()
        self._refresh_end_selection_button()
        self._refresh_slot_jump()

    def _refresh_end_selection_button(self) -> None:
        """큐에 미결정 사진이 남아 있으면 활성, 비면 비활성."""
        n_remaining = len(self._state.queue) if self._state else 0
        # 추출은 저장을 취소하면 0장인 채 남는다 — 저장으로 다시 가는 길이 이 단추다.
        # 남은 사진이 전부 뺀 웨이퍼의 것이었을 때도 그렇다.
        self.btn_end_selection.setEnabled(n_remaining > 0 or self._can_end_empty())

    def _can_end_empty(self) -> bool:
        """큐가 비어 있어도 [선택 종료] 를 누를 수 있는가."""
        return self._state is not None and (self._extract or bool(self._state.dropped))

    def _refresh_undo_button(self) -> None:
        """여러 장을 한 번에 옮긴 직후에는 [되돌리기] 가 몇 장이 돌아오는지 말한다."""
        at, items = self._state.last() if self._state is not None else (-1, [])
        many = len(items) if at >= 0 and self._state.history[at][0] == "move" else 0
        self.btn_undo.setText(i18n.KO.BTN_UNDO_MANY_FMT.format(n=many) if many else i18n.KO.BTN_UNDO)

    def _refresh_excluded_button(self) -> None:
        if self._state is None:
            self.btn_view_excluded.setText(
                self._tx("BTN_VIEW_EXCLUDED_FMT").format(n=0)
            )
            self.btn_view_excluded.setEnabled(False)
            return
        n = sum(len(v) for v in self._state.excluded.values())
        self.btn_view_excluded.setText(
            self._tx("BTN_VIEW_EXCLUDED_FMT").format(n=n)
        )
        self.btn_view_excluded.setEnabled(n > 0)

    def _advance_to_next(self, *, finish: bool = True) -> None:
        """큐 맨 앞 사진을 가운데로.  큐가 비었으면 끝난 것이다(``finish=False`` 는 되돌리기 — 끝내지 않는다)."""
        if self._state is None:
            return
        if not self._state.queue:
            self._current = None
            self.center_img.clear_image()
            self.slot_label.setText("")
            self._clear_progress()
            if self._extract:       # 저장을 취소하면 이 화면에 남는다 — 낡은 목록을 두지 않는다
                self._refresh_all()
            if finish:
                self.finished.emit()
            return
        self._current = self._state.queue[0]
        self._show_center(self._current)
        self._set_progress(self._current.slot,
                           self._already_decided_count(), self._total_count())
        self._refresh_all()

    def _advance_incremental(self, prev_slot: str) -> None:
        """결정 1건 후 — 바뀐 슬롯만 증분 갱신(전체 재생성 금지, #렉).

        ``_advance_to_next`` 과 달리 ``_refresh_all`` (전 패널 재생성) 을 호출하지
        않고, 영향받은 슬롯(직전 슬롯 + 새 현재 슬롯) 섹션만 갱신한다.
        """
        if self._state is None:
            return
        if not self._state.queue:
            self._current = None
            self.center_img.clear_image()
            self.slot_label.setText("")
            self._clear_progress()
            # 큐가 비었다 — 좌측에서 새로 빠지는 사진은 없다(결정된 사진은 중앙에 있었다).
            self._update_slots_incremental({prev_slot})
            self._refresh_excluded_button()
            self._refresh_end_selection_button()
            self._refresh_slot_jump()
            self.finished.emit()
            return
        self._current = self._state.queue[0]
        self._show_center(self._current)
        self._set_progress(self._current.slot,
                           self._already_decided_count(), self._total_count())
        # ★ 좌측에서 빠지는 것은 **새로 중앙으로 올라온 사진 한 장뿐**이다 —
        #   방금 결정한 사진은 결정 전부터 중앙에 있었으므로 좌측 패널에 없었다.
        #   (여기를 두 장으로 잡아 두면 첫 장에서 실패해 매번 전체 재생성으로 떨어진다.)
        self._update_slots_incremental({prev_slot, self._current.slot},
                                       dropped_left=(self._current,))
        self._refresh_excluded_button()
        self._refresh_end_selection_button()
        self._refresh_slot_jump()

    def _already_decided_count(self) -> int:
        if self._state is None:
            return 0
        n = 0
        for v in self._state.targets.values():
            n += len(v)
        for v in self._state.excluded.values():
            n += len(v)
        return n

    def _total_count(self) -> int:
        if self._state is None:
            return 0
        return self._already_decided_count() + len(self._state.queue)

    def _show_center(self, item: ImageItem) -> None:
        self.center_img.set_image(item.path)
        # 파일명은 표시하지 않고 Slot 명만 노출한다 (요청 사항).
        self.slot_label.setText(wafer_title(item.slot, self._slot_numbers.get(item.slot)))
        # 다음 두 장은 미리 읽어 둔다 — 넘길 때 디스크를 기다리지 않게.
        if self._state is not None:
            self.center_img.prefetch([it.path for it in self._state.queue[1:3]])
        self._close_input_gate()

    # ------------------------------------------------------------------
    # 입력 잠금 — 화면에 보이기 전의 사진은 결정할 수 없다
    # ------------------------------------------------------------------
    #: 사진이 그려진 뒤 이만큼은 결정 입력을 버린다.  사람이 사진을 보고 반응하는 데는
    #: 이보다 오래 걸리므로(시각 반응 ≥ 150ms) 이 안에 온 입력은 **앞 사진을 보며 누른
    #: 것**이다 — 처리가 밀린 동안 쌓인 연타가 대표적이다.  실제 연타(초당 8~10회)는 막지 않는다.
    _MIN_VIEW_MS = 100
    #: 그려졌다는 신호(Paint)가 끝내 오지 않을 때(스크롤로 사진이 화면 밖 등)의 안전 시한.
    _GATE_TIMEOUT_MS = 300

    def _close_input_gate(self) -> None:
        """새 사진을 넣었다 — 그것이 보일 때까지 →/← 와 검증/제외 버튼을 버린다.

        ★ 버린다(큐에 담지 않는다).  담아 두면 그려지자마자 결정돼 결국 보지 못한
          사진을 결정하는 것과 같다 — 연타가 사진을 건너뛰던 원인이 이것이다."""
        self._gate_token = getattr(self, "_gate_token", 0) + 1
        self._shown_at = None
        token = self._gate_token
        call_later(self, self._GATE_TIMEOUT_MS, lambda: self._mark_shown(token))

    def _mark_shown(self, token: int | None = None) -> None:
        # 시한 타이머는 그 사진의 것일 때만 쓴다 — 지난 사진의 타이머가 새 잠금을 풀면 안 된다.
        if token is not None and token != getattr(self, "_gate_token", 0):
            return
        if getattr(self, "_shown_at", None) is None:
            self._shown_at = time.monotonic()

    @tolerate_teardown
    def eventFilter(self, obj, event):                  # noqa: N802
        if obj is self.center_img and event.type() == QEvent.Type.Paint:
            self._mark_shown()
        elif (obj is self.center_img
              and event.type() in (QEvent.Type.MouseButtonPress, QEvent.Type.MouseButtonDblClick)
              and event.button() == Qt.MouseButton.LeftButton and self._current is not None):
            self._open_center_large()       # 사진을 누르면(더블클릭도) 크게(현택님) — 결정은 버튼·방향키만
            return True
        return super().eventFilter(obj, event)

    def _on_center_menu(self, pos) -> None:
        """가운데 사진 우클릭 — 모든 사진과 같은 메뉴(``photo_menu``)."""
        if self._current is None:
            return
        from ..widgets import photo_menu
        if photo_menu.ask(self.center_img, self.center_img.mapToGlobal(pos), self._current.path):
            self._open_center_large()

    def _open_center_large(self) -> None:
        from ..widgets import photo_menu
        photo_menu.open_large(self, self._current.path)

    def _decide_input(self, action: str) -> None:
        """사용자 입력(→/←·검증/제외 버튼)에서 오는 결정 — 사진이 보인 뒤에만 받는다."""
        if getattr(self, "_gate_token", 0):
            shown = getattr(self, "_shown_at", None)
            if shown is None or (time.monotonic() - shown) * 1000 < self._MIN_VIEW_MS:
                return
        self._decide(action)

    def _on_crop_changed(self, key: str) -> None:
        """가운데 확대 비율 — 지금 사진에 바로 적용하고 다음 실행에도 기억한다."""
        self.center_img.set_center_crop(int(key or "100") / 100)
        _prefs.patch(select_center_crop=key or "100")

    def _on_size_changed(self, value: int) -> None:
        self.size_value.setText(f"{value} px")
        self.center_img.set_target_size(value)
        # 사용자 변경은 세션 동안만 유지 — 재시작 시 자동 맞춤으로 초기화.

    # ------------------------------------------------------------------
    def request_back_to_setup(self) -> None:
        """창(여정 레일)이 부르는 복귀 진입점.

        ★ 화면 안의 [← 설정으로] 버튼은 없앴다(구조개편 1안-A) — 뒤로가기의 의미가
        화면마다 다른 것이 문제였고, 이제 레일이 '어디로' 를 통일해서 말한다.
        하지만 **무엇이 사라지는지** 는 이 화면만 아는 사실이라 확인은 여기 남는다."""
        self._on_back_to_setup()

    def _on_back_to_setup(self) -> None:
        """설정 화면으로 돌아간다 — 진행한 결정이 있으면 한 번 확인한다."""
        decided = 0
        if self._state is not None:
            decided = sum(len(v) for v in self._state.targets.values())
            decided += sum(len(v) for v in self._state.excluded.values())
        if decided:
            from PyQt6.QtWidgets import QMessageBox
            r = sheets.ask(
                self, i18n.KO.SELECT_BACK_CONFIRM_TITLE,
                i18n.KO.SELECT_BACK_CONFIRM_FMT.format(n=decided),
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No,
                labels={QMessageBox.StandardButton.Yes: i18n.KO.BTN_BACK_TO_SETUP,
                        QMessageBox.StandardButton.No: i18n.KO.BTN_KEEP_SELECTING},
            )
            if r != QMessageBox.StandardButton.Yes:
                return
        self.clear_inline_selection_all()
        self.cancelled.emit()

    def clear_inline_selection_all(self) -> None:
        """화면을 떠날 때 선택 테두리를 지운다 — 다시 들어왔을 때 스테일 표시 방지."""
        self.left_panel.clear_inline_selection()

    # ------------------------------------------------------------------
    # Decisions
    # ------------------------------------------------------------------
    def _decide(self, action: str) -> None:
        # QShortcut 의 기본 context 가 WindowShortcut 이라 다른 페이지가
        # 보이는 상태에서도 →/← 가 여기로 전달된다. 보이지 않을 땐 무시.
        if not self.isVisible():
            return
        if self._state is None or self._current is None:
            return
        item = self._current
        # 큐에서 제거
        try:
            self._state.queue.remove(item)
        except ValueError:
            pass
        target_pool = self._state.targets if action == "verify" else self._state.excluded
        target_pool[item.slot].append(item)
        self._state.history.append((action, item))
        self._refresh_undo_button()
        self.state_changed.emit()
        # ★ 다음 사진은 **즉시** 보인다(사용자 결정 2026-10-25, '짧은 잔상' 안).  예전
        #   26안은 앞 사진이 180ms 밀려난 뒤 다음 사진이 120ms 떠올랐는데, 그 300ms 동안
        #   다음 사진이 투명해 연타하면 보지도 못한 사진이 결정됐다.  이제 떠나는 사진의
        #   사본만 새 사진 **위에서** 짧게 빠지고, 살아 있는 사진에는 모션을 걸지 않는다.
        #   사본을 먼저 떠 둬야 하므로 `_advance_incremental` 보다 **먼저**다.
        self._swipe_out_decided(action)
        # 핫 경로 — 전체 재생성 대신 영향 슬롯만 증분 갱신(#렉).
        self._advance_incremental(item.slot)

    #: 잔상 이동 거리(px) — 방향만 읽히면 된다.  짧게 끝나야 새 사진을 덜 가린다.
    _SWIPE_PX = 32

    def _swipe_out_decided(self, action: str) -> bool:
        """방금 결정한 사진의 **사본**이 결정 방향(→ 검증 / ← 제외)으로 살짝 밀리며 옅어진다.

        ★ 다음 사진은 그 아래에 이미 들어와 있다 — 잔상은 위에 얹힐 뿐 아무것도
          기다리게 하지 않는다.  그래서 퇴장인데도 **감속** 곡선이다: 처음 몇 프레임에
          대부분 사라져야 새 사진이 바로 보인다(가속이면 끝까지 새 사진을 가린다).
        ★ 살아 있는 `center_img` 에는 걸지 않는다 — 같은 위젯에 다음 사진이 들어가고,
          이펙트가 붙어 있으면 다시 그릴 때마다 오프스크린 렌더가 따라붙는다.
        ★ 연타 중에는 앞 잔상을 즉시 치우고 새 잔상은 걸지 않는다 — 지난 사진이 지금
          사진 위에 떠 있으면 화면이 거짓말을 한다.
        """
        from .. import motion
        if not motion.enabled():
            return False
        if getattr(self, "_swipe_ghost", None) is not None:
            self._drop_swipe_ghost()
            return False
        viewport = self._img_scroll.viewport()
        img = self.center_img
        pm = img.pixmap()
        if pm is None or pm.isNull():
            return False
        try:
            shot = img.grab()
        except RuntimeError:
            return False
        if shot.isNull():
            return False
        self._stamp(shot, action == "verify", self._tx("BTN_VERIFY"))
        ghost = QLabel(viewport)
        ghost.setPixmap(shot)
        ghost.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        start = img.mapTo(viewport, QPoint(0, 0))
        ghost.setGeometry(QRect(start, img.size()))
        ghost.show()
        ghost.raise_()
        self._swipe_ghost = ghost

        eff = QGraphicsOpacityEffect(ghost)
        eff.setOpacity(1.0)
        ghost.setGraphicsEffect(eff)
        fade = QPropertyAnimation(eff, b"opacity", ghost)
        fade.setStartValue(1.0)
        fade.setEndValue(0.0)
        fade.setDuration(motion.DUR_SWIPE_OVER)
        fade.setEasingCurve(motion.EASE_PRIMARY)
        dx = self._SWIPE_PX if action == "verify" else -self._SWIPE_PX
        move = QPropertyAnimation(ghost, b"pos", ghost)
        move.setStartValue(start)
        move.setEndValue(QPoint(start.x() + dx, start.y()))
        move.setDuration(motion.DUR_SWIPE_OVER)
        move.setEasingCurve(motion.EASE_PRIMARY)
        # ★ 정리는 **한쪽에서만** 건다 — 두 애니에 각각 걸면 두 번 불린다.
        move.finished.connect(self._drop_swipe_ghost)
        fade.start()
        move.start()
        # 사진이 들어간 곳이 한 번 반짝인다 — 검증은 오른쪽 목록, 제외는 '제외한 사진' 버튼.
        if action == "verify":
            motion.flash_outline(self.right_panel, theme.ACCENT)
        else:
            motion.flash_outline(self.btn_view_excluded, theme.DANGER)
        return True

    @staticmethod
    def _stamp(pm, verify: bool, verify_text: str = i18n.KO.BTN_VERIFY) -> None:
        """떠나는 사진(고스트)에 결정 도장을 찍는다 — 테두리 + 왼쪽 위 '✓ 검증'/'✕ 제외'(06안).

        ★ 체크·엑스는 **글자가 아니라 선**이다 — 동봉 폰트에 ✓ 글리프가 없어 두부(□)로
          나올 수 있다(`journey_rail` 과 같은 이유)."""
        from PyQt6.QtCore import QPointF, QRectF
        from PyQt6.QtGui import QColor, QFont, QPainter, QPen, QPolygonF
        color = QColor(theme.ACCENT if verify else theme.DANGER)
        text = verify_text if verify else i18n.KO.BTN_EXCLUDE
        dpr = pm.devicePixelRatioF() or 1.0
        w, h = pm.width() / dpr, pm.height() / dpr
        p = QPainter(pm)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        pen = QPen(color)
        pen.setWidth(6)
        p.setPen(pen)
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawRect(QRectF(3, 3, w - 6, h - 6))
        f = QFont(p.font())
        f.setPointSizeF(15)
        f.setBold(True)
        p.setFont(f)
        icon = 16
        box = QRectF(14, 14, 12 + icon + 8 + p.fontMetrics().horizontalAdvance(text) + 14, 38)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(color)
        p.drawRoundedRect(box, 6, 6)
        mark = QPen(QColor(theme.ON_ACCENT))
        mark.setWidthF(2.6)
        mark.setCapStyle(Qt.PenCapStyle.RoundCap)
        mark.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
        p.setPen(mark)
        x0, cy = box.left() + 12, box.center().y()
        if verify:
            p.drawPolyline(QPolygonF([QPointF(x0, cy), QPointF(x0 + 5, cy + 5),
                                      QPointF(x0 + icon, cy - 6)]))
        else:
            p.drawLine(QPointF(x0 + 2, cy - 6), QPointF(x0 + icon - 2, cy + 6))
            p.drawLine(QPointF(x0 + icon - 2, cy - 6), QPointF(x0 + 2, cy + 6))
        p.drawText(QRectF(x0 + icon + 8, box.top(), box.width(), box.height()),
                   int(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter), text)
        p.end()

    def _drop_swipe_ghost(self) -> None:
        """잔상을 치운다 — 애니가 끝났을 때와 연타로 잘렸을 때 모두 여기로 온다."""
        ghost = getattr(self, "_swipe_ghost", None)
        self._swipe_ghost = None
        if ghost is None:
            return
        try:
            ghost.hide()
            ghost.deleteLater()
        except RuntimeError:
            pass                       # 이미 사라졌다


    def undo_last(self) -> None:
        """마지막 결정을 되돌린다([되돌리기 (Z)] 와 같다).

        고른 사진이 0장인 채 선별을 끝냈을 때 [계속 고르기] 가 쓴다 — 가운데가 빈 채
        남지 않게, 볼 사진이 돌아올 때까지 되돌린다(마지막이 오른쪽 칸 정리였으면 한 번 더)."""
        self._undo(until_photo=True)

    def _undo(self, until_photo: bool = False) -> None:
        # Z 가 MatchPage 가 보일 때도 SelectPage 로 전달되는 것을 차단.
        if not self.isVisible():
            return
        if self._state is None or not self._state.undo():
            return
        while until_photo and not self._state.queue and self._state.undo():
            pass
        self._refresh_undo_button()
        self.state_changed.emit()
        from .. import motion
        # 고를 때처럼 사진이 툭 갈리지 않게 — 옛 사진의 사본이 옅어진다.
        motion.swap_over(self._img_scroll, lambda: self._advance_to_next(finish=False),
                         duration=motion.DUR_SWIPE_IN)

    # ------------------------------------------------------------------
    # Batch actions from panels
    # ------------------------------------------------------------------
    def _on_batch_action(self, panel: str, action_id: str,
                          items: list[ImageItem]) -> None:
        if self._state is None:
            return
        # 고른 사진을 원래 목록에서 **한 번에** 뺀다 — 한 장씩 `in` · `remove` 하면 전체 선택 뒤
        # 장수² 만큼 비교했다(5,000장 2.4 초).  사진은 목록마다 한 번만 있으므로 결과는 같다.
        drop = set(items)
        slots = {it.slot for it in items}
        # ★ 여러 장을 한 번에 옮긴 것은 어느 칸에서든 **기록 하나**로 남긴다 — Z 한 번에 모두 제자리로
        #   (현택님 2026-12-31).  한 장은 예전 그대로다: 왼쪽 칸의 한 장은 가운데 결정과 같은 기록,
        #   오른쪽 · 제외 칸의 한 장 옮기기는 정정이라 기록하지 않는다.
        if len(items) > 1:
            pool = {self.PANEL_RIGHT: "targets", self.PANEL_BOTTOM: "excluded"}.get(panel, "queue")
            src = {"": self._state.queue} if pool == "queue" else getattr(self._state, pool)
            before = {k: list(v) for k, v in src.items() if pool == "queue" or k in slots}
            self._state.history.append(("move", Moved(list(items), pool, before)))

        def _drop_from(lists) -> None:
            for slot in slots:
                if slot in lists:
                    lists[slot][:] = [x for x in lists[slot] if x not in drop]

        if panel == self.PANEL_RIGHT:
            _drop_from(self._state.targets)
            for it in items:
                if action_id == "to_exclude":
                    self._state.excluded[it.slot].append(it)
                elif action_id == "recenter":
                    self._state.queue.insert(0, it)
                # remove → nothing additional
        elif panel == self.PANEL_BOTTOM:
            _drop_from(self._state.excluded)
            for it in items:
                if action_id == "to_target":
                    self._state.targets[it.slot].append(it)
                elif action_id == "recenter":
                    self._state.queue.insert(0, it)
        elif panel == self.PANEL_LEFT:
            # ★ 큐에서 곧바로 내리는 이 두 액션은 가운데에서 한 장씩 내리는 결정과 **같은 일**이라
            #   반드시 기록한다.  남기지 않으면 `Z` 가 이 일괄 처리를 건너뛰고 **그 이전의 한 장짜리
            #   결정**을 대신 취소한다 — 손대지 않은 다른 사진이 조용히 큐로 되돌아온다(실측 확인).
            self._state.queue[:] = [x for x in self._state.queue if x not in drop]
            verify = action_id == "batch_verify"
            for it in items:
                (self._state.targets if verify else self._state.excluded)[it.slot].append(it)
            if len(items) == 1:
                self._state.history.append(("verify" if verify else "exclude", items[0]))
        self._refresh_undo_button()
        self.state_changed.emit()
        self._advance_to_next()

    # ------------------------------------------------------------------
    # Zoom-view window
    # ------------------------------------------------------------------
    def _on_tile_click(self, panel: str, slot: str, _item: ImageItem) -> None:
        self._open_zoom(panel, slot)

    def _on_plus_click(self, panel: str, slot: str) -> None:
        self._open_zoom(panel, slot)

    def _open_zoom(self, panel: str, slot: str) -> None:
        if self._state is None:
            return
        view_only = False
        if panel == self.PANEL_RIGHT:
            items = list(self._state.targets.get(slot, []))
            source = SOURCE_TARGET
            already = self._phase_b_already_matched.get(slot, [])
        elif panel == self.PANEL_BOTTOM:
            items = list(self._state.excluded.get(slot, []))
            source = SOURCE_EXCLUDED
            already = []
        else:
            # Stage 1 의 검증 후보 — 단순 확대 뷰어로만 동작 (액션 없음).
            # ⚠ 지금은 열리지 않는다(왼쪽 패널은 누르기를 선택에만 쓴다, 점검 F5 — 남기기로
            #   정함).  되살릴 때 고칠 것: view_only 창에는 '고른' 표시가 뜨지 않게 한다.
            items = [it for it in self._state.queue if it.slot == slot]
            source = SOURCE_CANDIDATES
            already = []
            view_only = True
        if not items and not already:
            return
        if panel == self.PANEL_RIGHT:
            win = ZoomWindow(wafer_title(slot, self._slot_numbers.get(slot)), items, source,
                             already_matched_items=already,
                             view_only=view_only,
                             actions=self.right_panel._actions,
                             title=self._tx("ZOOM_TITLE_TARGETS"), parent=self)
            win.action_requested.connect(
                lambda act, sel: self._on_batch_action(panel, act, sel)
            )
        else:
            win = ZoomWindow(wafer_title(slot, self._slot_numbers.get(slot)), items, source,
                             already_matched_items=already,
                             view_only=view_only, parent=self)
            win.action_requested.connect(
                lambda act, sel: self._apply_zoom_action(panel, act, sel)
            )
        sheets.run(win, full_bleed=True)

    def _apply_zoom_action(self, panel: str, action: str,
                            items: list[ImageItem]) -> None:
        if self._state is None:
            return
        if panel == self.PANEL_RIGHT:
            for it in items:
                if it in self._state.targets[it.slot]:
                    self._state.targets[it.slot].remove(it)
                if action == "exclude":
                    self._state.excluded[it.slot].append(it)
                elif action == "recenter":
                    self._state.queue.insert(0, it)
        elif panel == self.PANEL_BOTTOM:
            for it in items:
                if it in self._state.excluded[it.slot]:
                    self._state.excluded[it.slot].remove(it)
                if action == "verify":
                    self._state.targets[it.slot].append(it)
                elif action == "recenter":
                    self._state.queue.insert(0, it)
        self.state_changed.emit()
        self._advance_to_next()

    # ------------------------------------------------------------------
    # 선택 종료 — 남은 미결정 사진을 모두 ‘검증 제외’ 로 처리하고 진행
    # ------------------------------------------------------------------
    def _end_selection_now(self) -> None:
        """[선택 종료] — 남은 큐를 모두 excluded 로 옮기고 Stage 2 로."""
        if self._state is None:
            return
        n_remaining = len(self._state.queue)
        if n_remaining == 0:
            if self._can_end_empty():
                self.finished.emit()
            return
        from PyQt6.QtWidgets import QMessageBox
        ret = sheets.ask(
            self, i18n.KO.END_SELECTION_CONFIRM_TITLE,
            self._tx("END_SELECTION_CONFIRM_FMT").format(n=n_remaining),
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            # ★ 기본은 '아니오' 다 — 남은 수백 장을 일괄 제외하는 파괴 흐름이라,
            #   조회 버튼을 노리다 한 칸 옆을 누른 손이 Enter 습관으로 그대로
            #   통과해서는 안 된다.  SELECT_BACK·NEW_SESSION 확인과 같은 규약.
            QMessageBox.StandardButton.No,
            labels={QMessageBox.StandardButton.Yes: i18n.KO.BTN_EXCLUDE_REST,
                    QMessageBox.StandardButton.No: i18n.KO.BTN_KEEP_SELECTING},
        )
        if ret != QMessageBox.StandardButton.Yes:
            return
        # 남은 사진을 통째로 제외한 것이다 — 큐가 비면 `_advance_to_next` 가 finished 를 낸다.
        self._on_batch_action(self.PANEL_LEFT, "batch_exclude", list(self._state.queue))

    # ------------------------------------------------------------------
    # 검증 제외 사진 팝업 다이얼로그
    # ------------------------------------------------------------------
    def _open_excluded_dialog(self) -> None:
        """[검증 제외 사진 보기] 클릭 → 큰 팝업으로 표시 + 다중 액션."""
        from ..widgets.bulk_select_dialog import BulkSelectDialog
        if self._state is None:
            return
        data = {k: list(v) for k, v in self._state.excluded.items() if v}
        if not data:
            return
        dlg = BulkSelectDialog(
            title=self._tx("BULK_SELECT_EXCLUDED_TITLE"),
            data=data,
            actions=[
                ("to_target", self._tx("BTN_MOVE_TO_TARGET"), "primary"),
                ("recenter", i18n.KO.BTN_BACK_TO_CENTER, "ghost"),
            ],
            parent=self,
            slot_numbers=self._slot_numbers,
        )
        dlg.selection_action.connect(
            lambda action_id, items: self._on_batch_action(
                self.PANEL_BOTTOM, action_id, items,
            )
        )
        sheets.run(dlg, full_bleed=True)
