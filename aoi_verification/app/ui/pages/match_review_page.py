"""올인원 / 사진 직접 선택 모드의 ‘매치 검토’ 페이지.

자동 매치 결과를 사용자가 스크롤하며 확인하고, 잘못된 매치는 ‘매치 없음’
처리해서 엑셀에 ‘기준 사진 + 빨간 파일명’ 행으로 들어가도록 한다.  또한
차순위 후보를 클릭하면 그것으로 매치를 ‘교체’ 할 수 있다.

흐름:
- 입력: list[MatchResult] (자동 매치 결과) + score_cache + val_pool (차순위 lookup 용)
- 출력 (finished 시): kept_matches, unmatched_refs
  · kept_matches : 사용자가 ‘유지’ 또는 ‘swap’ 한 매치들
  · unmatched_refs : 사용자가 ‘잘못된 매치’ 라고 표시한 ref 들 (MissEntry 로 변환)
"""

from __future__ import annotations

import math
from pathlib import Path

from PyQt6.QtCore import (QEvent, QPoint, QRect, QRectF, Qt, QTimer,
                          pyqtSignal)
from PyQt6.QtGui import QColor, QFont, QFontMetrics, QPainter
from PyQt6.QtWidgets import (QApplication, QFrame, QGridLayout, QHBoxLayout,
                             QLabel, QScrollArea, QSizePolicy,
                             QVBoxLayout, QWidget)

from ... import i18n
from .. import motion
from .. import theme
from ..deferred import call_later
from ..score_fmt import fmt_score
from ...models.result import MatchResult, MissEntry
from ...models.slot import ImageItem, wafer_title
from ..widgets.neon_button import NeonButton
from ..widgets.app_logo import build_logo_label
from ..widgets.loading_overlay import LoadingOverlay
from ..widgets.no_wheel_slider import SizeRow
from ..widgets import photo_menu, photo_tile
from ..widgets.photo_tile import PhotoClicks, PhotoLabel
from ..widgets.side_by_side_viewer import PairCrossOut, SideBySideViewer
from ..widgets import sheet_host as sheets
from ... import config as _config
from ...coords import number_risk as _number_risk
from ...coords.place import pair_score

# 허용 오차 폴백 — 값이 안 들어왔을 때만 쓴다.  **단일 출처는 config** 다
# (예전엔 리터럴 500 이 곳곳에 박혀 있어 기본값을 바꿔도 옛 값이 되살아났다).
_DFLT_TOL = _config.DEFAULT_COORD_TOLERANCE


_THUMB_PX = 140                             # 기준 썸네일 기본 크기 (#2)
_RUNNERUP_PX = int(_THUMB_PX * 0.8)         # 차순위는 20% 작게
_SIZE_MIN_PX = 100
_SIZE_MAX_PX = 360
# 후보 열 수는 가용 폭에 맞춰 동적으로 계산한다(가로 스크롤 방지, #3).
# (인라인 첫 줄 예약 폭은 _MatchRow._reserved_fixed_px 에서 현재 이미지 크기 기준으로
#  동적 계산 — 고정 상수 대신.)
# _lookup_runners_up 가 보관하는 차순위 후보 최대 개수 (#16).
_MAX_RUNNERS = 50
# 기준→검증 화살표 열 폭.  **행과 헤더가 공유**하는 상수다(둘이 다르면 헤더가 밀린다).
_ARROW_W = 24
# 슬롯 이름 열 폭의 하한·상한 — 실제 폭은 가장 긴 `이름(#N)` 이 한 줄에 들어가게 잰다(`_name_col_w`).
# 행(`slot_host`)·예약폭 계산·헤더 세 곳이 **같은 값**을 본다.
_SLOT_W = 96
_SLOT_W_MAX = 260         # 이보다 긴 이름만 줄을 바꾼다(줄여 적지 않는다)
# ✕/↩ 토글 열 폭.  헤더·행·예약폭 계산 세 곳이 공유한다.
# ★ 예전엔 `PROFILE.toggle_w`(스위치 트랙 크기 토큰)를 빌려 썼는데, 이 열은 스위치가
#   아니라 컴팩트 버튼이라 이름과 쓰임이 어긋났다 — 토큰을 스위치에 맞게 고치면 이
#   열 폭이 같이 흔들린다.  둘을 떼어 각자 이름을 갖게 했다.
# ★ 값이 52 → 68 로 커진 이유: 이 열에 헤더 이름을 주면서 낱말('매치 없음', colHead
#   12px/w700 실측 65px)이 52px 안에 안 들어가 잘렸다.  칸에 이름을 주는 것이 목적인데
#   이름이 잘리면 목적을 잃는다 — 낱말에 폭을 맞춘다(버튼 타깃도 함께 넓어진다).
_TOGGLE_COL_W_MIN = 68
_toggle_col_w_px: int | None = None       # 첫 호출에서 한 번 잰다


def _toggle_col_w() -> int:
    """토글 열 폭 — 헤더 낱말이 잘리지 않는 값을 **실제로 재서** 정한다.

    ★ 68 은 한 조합(colHead 12px/w700 + 동봉 폰트)의 실측값이다.  헤더는
      `setFixedWidth` 라 넘치면 **말줄임 없이 잘린다** — 폰트 프로필(`font_caption`)이
      바뀌거나 동봉 폰트가 없어 더 넓은 폴백으로 그려지면 "매치 없" 이 되어 칸에
      이름을 준 목적이 사라진다.  그래서 QSS `role="colHead"`(캡션 크기 · 700 ·
      자간 1px)와 같은 서체로 재고, 옛 실측값을 하한으로 둔다.
    ★ 세 곳(헤더·행 버튼·예약폭 계산)이 **같은 값**을 봐야 하므로 한 번만 재서 기억한다.
    ★ 버튼에 낱말이 붙었다('✕ 매치 없음' / '↩ 되돌리기', 안 A) — 버튼도 고정 폭이라
      버튼 낱말까지 함께 재서 넓은 쪽을 쓴다.  버튼 서체는 QSS `compact`(캡션 lg · 700),
      좌우 패딩 8 · 보더 1 이다.
    """
    global _toggle_col_w_px
    if _toggle_col_w_px is None:
        f = QApplication.font()
        f.setPixelSize(theme.PROFILE.font_caption)
        f.setWeight(QFont.Weight.Bold)                       # QSS font-weight: 700
        f.setLetterSpacing(QFont.SpacingType.AbsoluteSpacing, 1.0)
        need = QFontMetrics(f).horizontalAdvance(i18n.KO.CHIP_NO_MATCH) + 6
        b = QApplication.font()
        b.setPixelSize(theme.PROFILE.font_caption_lg)
        b.setWeight(QFont.Weight.Bold)
        bm = QFontMetrics(b)
        need = max(need, *(bm.horizontalAdvance(t) + 2 * 8 + 2 + 4
                           for t in (i18n.KO.BTN_NO_MATCH_COMPACT,
                                     i18n.KO.BTN_RESTORE_COMPACT)))
        _toggle_col_w_px = max(_TOGGLE_COL_W_MIN, need)
    return _toggle_col_w_px


# 행(`QFrame[role="row"]`)의 QSS 좌측 보더 두께.  행은 보더 안쪽에서 내용을 시작하므로
# 헤더(보더 없음)보다 내용이 이만큼 오른쪽으로 밀린다 — 실측 1.0px 어긋남의 정체다.
# 헤더 좌측 마진에 더해 상쇄한다.  style.qss 의 `QFrame[role="row"]` 보더와 같은 값이다.
_ROW_BORDER_W = 1
# 좁은 창에서 줄의 실제 최소 폭이 셈(`_reserved_fixed_px`)보다 넓은 만큼 — 실측 17px.  안 빼면 [매치 없음] 이 잘린다.
_ROW_SLACK = 18


def _name_col_w(names) -> int:
    """``이름(#N)`` 들이 한 줄에 들어가는 이름 열 폭 — 라벨과 같은 서체(role="slotHead")로 잰다."""
    probe = QLabel()
    probe.setProperty("role", "slotHead")
    probe.ensurePolished()
    fm = probe.fontMetrics()
    widest = max((fm.horizontalAdvance(t) for t in names), default=0)
    return min(_SLOT_W_MAX, max(_SLOT_W, widest + 6))


def _open_fullscreen(path: Path, parent=None) -> None:
    """기존 풀스크린 뷰어로 원본 이미지를 크게 보여준다 (#13) — 모든 화면과 같은 :func:`photo_menu.open_large`
    (못 열면 거기서 남긴다 — 예전엔 여기서 조용히 삼켰다)."""
    photo_menu.open_large(parent, path)


def _classical_hit(refs, match) -> bool:
    """이 줄의 기준 사진이 ``refs`` 에 드는가 — ``(슬롯, 기준)`` 또는 그 장비의 ``(장비 번호, 슬롯, 기준)``."""
    ref = (match.slot, Path(match.ref_path))
    return ref in refs or (match.equip, *ref) in refs


def classify_row(score: float, coord_mode: bool, unmatched: bool) -> str:
    """행 상태 분류 — **기존 데이터만** 사용, 새 판정 로직 없음 (A2 표시용).

    - ``unmatched`` (사용자가 '매치 없음' 표시) 가 항상 우선 → ``"unmatched"``
    - 좌표 모드에서 ``score < 0`` (허용범위 초과 인코딩) → ``"over"``
    - 그 외 → ``"ok"``
    """
    if unmatched:
        return "unmatched"
    if coord_mode and score < 0:
        return "over"
    return "ok"


def tally(matches, unmatched_keys, coord_mode: bool) -> tuple[int, int, int]:
    """(일치, 허용 초과, 매치 없음) 개수 — 상단 집계 바 표시용 순수 함수."""
    ok = over = none = 0
    for m in matches:
        state = classify_row(m.score, coord_mode, m.key in unmatched_keys)
        if state == "ok":
            ok += 1
        elif state == "over":
            over += 1
        else:
            none += 1
    return ok, over, none


class _LazyThumb(PhotoLabel):
    """검토 화면의 사진 칸 — 늘 중간 이미지(또렷하게), 우클릭 ‘크게보기’ 지원 (#6-4/#13)."""

    def __init__(self, path: Path, *, size: int = _THUMB_PX,
                 subtle: bool = False, enable_context_menu: bool = True,
                 on_view=None, parent=None) -> None:
        # 읽기 전 바탕은 패널보다 살짝 밝은 elev.
        super().__init__(path, size, parent=parent, mid=True, fill=theme.ELEV)
        # 우클릭 ‘크게보기’ 동작 — 콜백이 주어지면 단일 확대 대신 좌우 비교를 연다 (#5).
        self._on_view = on_view
        # 프레임을 패널보다 밝은 thumb_frame 으로 — 어두운 다이가 어두운 패널에
        # 묻히지 않게 경계를 분명히(C1). 차순위는 점선으로 '후보' 성격 유지.
        # ★ 인스턴스별 setStyleSheet 를 쓰지 않는다(#렉).  한 화면에 썸네일이 수백 개
        #   생기는데, 위젯마다 자기 스타일시트를 가지면 그만큼 규칙 집합이 따로 만들어져
        #   폴리시·재계산 비용이 개수에 비례해 커진다.  role 속성 + 전역 규칙 한 줄이면
        #   같은 그림을 그리면서 비용은 1회다.  덤으로 색이 생성 시점에 박히지 않는다.
        self.setProperty("role", "thumbFrame")
        self.setProperty("subtle", "true" if subtle else "false")
        # 우클릭 컨텍스트 메뉴 (크게보기). 차순위 타일 내부 썸네일은 상위
        # _RunnerUpTile 이 좌우 비교 뷰어를 직접 열도록 비활성화한다 (#4).
        # 왼쪽 클릭도 같은 '크게 보기'(현택님: 사진 클릭하면 크게) — 차순위 타일 안의
        # 썸네일(메뉴 끔)은 클릭이 '교체' 라 건드리지 않는다.
        self._click_to_view = bool(enable_context_menu)
        if enable_context_menu:
            self.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
            self.customContextMenuRequested.connect(self._on_context_menu)
            self.setCursor(Qt.CursorShape.PointingHandCursor)

    def set_size(self, size: int) -> None:
        """슬라이더로 크기를 바꿀 때 호출 (#2)."""
        self.set_side(int(size))

    def _on_context_menu(self, pos) -> None:
        if photo_menu.ask(self, self.mapToGlobal(pos), self.path):
            self._view_large()

    def _view_large(self) -> None:
        if self._on_view is not None:
            self._on_view()
        else:
            _open_fullscreen(self.path, self.window())

    def mousePressEvent(self, event):  # noqa: N802
        if self._click_to_view and event.button() == Qt.MouseButton.LeftButton:
            self._view_large()
            event.accept()
            return
        super().mousePressEvent(event)


class _RunnerUpTile(PhotoClicks, QFrame):
    """클릭 가능한 차순위 후보 썸네일.  클릭 시 swap_requested(item, score).

    우클릭 '크게 보기' 가 좌우(기준·후보) 비교 뷰어를 연다 (#4) — view_requested.
    """

    swap_requested = pyqtSignal(object, float)        # (ImageItem, score)
    view_requested = pyqtSignal(object)               # ImageItem (크게보기)

    def __init__(self, item: ImageItem, score: float, parent=None,
                 *, size: int = _RUNNERUP_PX,
                 coord_mode: bool = False, tolerance: float = _DFLT_TOL) -> None:
        super().__init__(parent)
        self.item = item
        self.score = float(score)
        self.init_clicks()
        self.setToolTip(i18n.KO.RUNNERUP_TOOLTIP)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(2)

        # 지연 로드. 내부 썸네일의 단일 크게보기 메뉴는 끄고, 이 타일이 좌우
        # 비교 뷰어를 직접 연다 (#4).
        self._img = _LazyThumb(item.path, size=size, subtle=True,
                               enable_context_menu=False, parent=self)
        lay.addWidget(self._img, alignment=Qt.AlignmentFlag.AlignCenter)

        # 타일 아래 점수는 간결하게 — 거리에 짧은 '초과' 낱말만 붙인다.  숫자는 늘
        # 중립색이다(Q7, 사용자 결정 2026-12-05: 예전 C21 '초과는 위험색' 을 바꿈 —
        # 실패 검토 창처럼 색이 아니라 글자로 알린다).
        over = coord_mode and score < 0
        self._score_label = QLabel(
            fmt_score(score, coord_mode, tolerance, verbose=False,
                      mark_over=True), self)
        self._score_label.setProperty("role", "scoreSmall")
        self._score_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        if over:
            self._score_label.setToolTip(
                fmt_score(score, coord_mode, tolerance, verbose=True))
        lay.addWidget(self._score_label)

    def set_size(self, size: int) -> None:
        """슬라이더 변경 시 썸네일을 그 자리에서 재스케일 (#2)."""
        self._img.set_size(size)

    # 더블클릭의 첫 누름은 이미 교체를 했다 — 교체한 뒤 크게 보는 것은 괜찮다(현택님 2026-11-24).
    def on_click(self) -> None:
        self.swap_requested.emit(self.item, self.score)

    def on_view(self) -> None:
        self.view_requested.emit(self.item)


class _MatchRow(QFrame):
    """한 매치 — 상단 한 줄(ref + 1위 매치 + 점수 + 토글) 아래에 차순위 후보
    그리드(20% 작게, 클릭 가능)를 줄바꿈으로 펼친다."""

    toggle_requested = pyqtSignal(object)                  # MatchResult
    swap_requested = pyqtSignal(object, object, float)     # (old_match, new_val_item, new_score)
    more_clicked = pyqtSignal(object)                      # self — ‘후보 한 줄 더 보기’ 후 스크롤 보정
    less_clicked = pyqtSignal(object)                      # self — ‘접기’ 후 스크롤 복귀
    compare_requested = pyqtSignal(object, int, object)    # (self, 처음 볼 후보, 커져 나올 자리)

    def __init__(self,
                 match: MatchResult,
                 runners_up: list[tuple] | None = None,
                 parent=None,
                 *,
                 thumb_px: int = _THUMB_PX,
                 coord_mode: bool = False,
                 tolerance: float = _DFLT_TOL,
                 ref_caption_fmt: str = i18n.KO.COMPARE_REF_CAPTION_FMT,
                 lane_label: str = "",
                 show_ref: bool = True,
                 no_coord: bool = False,
                 similar=frozenset(),
                 slot_no: str | None = None,
                 name_w: int | None = None) -> None:
        super().__init__(parent)
        self._refit_queued = False
        self.match = match
        self._slot_no = slot_no
        self._name_w = name_w or _name_col_w([wafer_title(match.slot, slot_no)])
        # 세션의 주 방식이 아닌 고전 채점으로 점수를 낸 기준 사진 — 좌표 세션이면 좌표가 없어
        # 유사도로 찾았고(점수는 거리가 아니라 유사도), 고효율 세션이면 임베딩 없이 기본 방식으로
        # 채점했다(융합 점수와 척도가 다르다, A1).  표식 글자만 세션에 따라 다르다.
        self.no_coord = bool(no_coord)
        self._no_coord_text = ((i18n.KO.REVIEW_NO_COORD_TAG, i18n.KO.REVIEW_NO_COORD_TIP) if coord_mode
                               else (i18n.KO.REVIEW_FALLBACK_TAG, i18n.KO.REVIEW_FALLBACK_TIP))
        if self.no_coord:
            coord_mode = False
        # 비교 뷰어 왼쪽 사진의 이름표 — 교차검증 역방향에서는 왼쪽이 검증 사진이다.
        self._ref_caption_fmt = ref_caption_fmt
        self._is_unmatched = False
        self._pulse = 0.0                # 상태 전환 펄스(0=없음) — paintEvent 가 읽음
        self._prev_state = None          # 초기 로드 시 펄스 억제용
        self._coord_mode = bool(coord_mode)
        # 점수가 거리가 아니라 유사도인 후보들(경로) — 매치 없음 검토에서 확정한 다른 die · 좌표 모르는 짝.
        self._similar = similar
        self._tolerance = float(tolerance) if tolerance > 0 else _DFLT_TOL
        # 썸네일 크기 (#2) — 차순위는 20% 작게 파생.
        # ``_requested_thumb_px`` 는 슬라이더 요청값, ``_thumb_px`` 는 행 폭에 맞춰
        # 클램프된 실제 적용값(가로 넘침 방지).  창 리사이즈 때 요청값으로 재클램프.
        self._requested_thumb_px = int(thumb_px)
        self._thumb_px = int(thumb_px)
        self._runnerup_px = max(40, int(thumb_px * 0.8))
        # 전체 차순위 후보 (정렬됨) 를 보관하고, 화면에는 일부 줄만 표시 (#5).
        self._runners_up = list(runners_up or [])     # [(ImageItem, score), ...]
        # 현재 화면에 만들어진 차순위 타일 — 슬라이더 인플레이스 재스케일용 (#2).
        self._runner_tiles: list["_RunnerUpTile"] = []
        # ‘후보 한 줄 더 보기’ 클릭마다 1 씩 늘어나는 표시 줄 수 (#5).
        self._visible_lines = 1
        self.setProperty("role", "row")   # 변형별 card/hairline (QSS role=row)

        # 행 전체를 세로로 쌓는다: [상단 한 줄] → [차순위 후보 영역] (#4).
        outer = QVBoxLayout(self)
        outer.setContentsMargins(10, theme.PROFILE.row_pad_v, 10, theme.PROFILE.row_pad_v)
        outer.setSpacing(8)

        # ── 상단 한 줄 — slot · ref · → · 1위 매치 + 점수 · (stretch) · 토글 ──
        top = QHBoxLayout()
        top.setContentsMargins(0, 0, 0, 0)
        top.setSpacing(12)

        # slot 라벨 + 그 아래 ‘크게 보기’ 버튼 (행당 1개, 좌우 비교 뷰어를 연다, #2).
        slot_host = self._slot_host = QWidget(self)
        slot_lay = QVBoxLayout(slot_host)
        slot_lay.setContentsMargins(0, 0, 0, 0)
        slot_lay.setSpacing(4)
        slot_lay.addStretch(1)             # 라벨+링크를 세로 중앙에 — 우측 점수와
        self._slot_label = QLabel(match.slot, slot_host)
        # 슬롯 라벨은 행 ID(보조) — 최중량은 결정값(점수)이 전담(C4 위계).
        self._slot_label.setProperty("role", "slotHead")
        # ★ 열 폭을 이름에 맞춰 `이름(#N)` 을 한 줄로 보인다(현택님 2027-01-02).  가운데 생략은 하지
        #   않는다 — 앞뒤가 같은 두 웨이퍼(W7548304XYG4 / W7548306XYG4)가 같아 보인다.
        self._slot_label.setWordWrap(False)       # 공백 없는 ID 는 줄바꿈이 안 듣고
        self._slot_label.setToolTip(wafer_title(match.slot, slot_no))   # 최소 폭만 부풀린다(가로 넘침).
        self._elide_slot()
        slot_lay.addWidget(self._slot_label)
        if self.no_coord:
            tag = QLabel(self._no_coord_text[0], slot_host)
            tag.setProperty("role", "warn")
            tag.setAlignment(Qt.AlignmentFlag.AlignCenter)
            tag.setToolTip(self._no_coord_text[1])
            slot_lay.addWidget(tag)
        # 기준 1 ↔ 검증 여러 장비 — 이 줄이 어느 검증 장비의 후보인지(`multi_val`).
        if lane_label:
            lane = QLabel(lane_label, slot_host)
            lane.setProperty("role", "colHead")
            lane.setAlignment(Qt.AlignmentFlag.AlignCenter)
            lane.setToolTip(lane_label)
            slot_lay.addWidget(lane)
        # ★ 조용한 **옅은 면 버튼**이다(옛 결정: 링크형 — 반복 8행에 테두리가 쌓이지
        #   않게).  결정을 바꾼 근거: 사진 더블클릭 확대를 없앤 뒤로 이것이 좌우 비교
        #   뷰어로 가는 **유일하게 눈에 보이는 경로**가 됐다(썸네일 우클릭 메뉴는 발견되지
        #   않는다).  링크는 '눌러도 되는 것'으로 읽히지 않아 기능이 없는 것과 같았다.
        #   무게는 role="rowAction"(액션 등급이 아닌 중간 등급)으로 눌러 둔다.
        self.btn_view = NeonButton(i18n.KO.BTN_VIEW_LARGER, role="rowAction")
        self.btn_view.setMinimumHeight(36)   # ≥편안한 터치 타깃(C19)
        # 슬롯 컬럼을 가로로 꽉 채워 클릭 면적을 키운다(컬럼 밖으로 나가지 않으므로
        # 가로 스크롤 위험 없음).
        self.btn_view.setSizePolicy(QSizePolicy.Policy.Expanding,
                                    QSizePolicy.Policy.Fixed)
        self.btn_view.clicked.connect(lambda: self._open_compare(0))
        slot_lay.addWidget(self.btn_view)
        slot_lay.addStretch(1)             # 같은 베이스라인(점수는 우측 VCenter)으로.
        slot_host.setFixedWidth(self._name_w)
        top.addWidget(slot_host)

        # ref 이미지 — 우클릭 ‘크게보기’ 는 단일 확대 대신 좌우 비교로 (#5).
        self._ref_img = self._make_thumb(match.ref_path, size=self._thumb_px,
                                         on_view=lambda: self._open_compare(0))
        # 검증 쪽은 사진 밑에 점수가 있어, 가운데로 맞추면 기준 사진만 9px 내려앉았다.
        top.addWidget(self._ref_img, 0, Qt.AlignmentFlag.AlignTop)
        if not show_ref:
            # 같은 기준 사진의 두 번째 장비 줄부터는 기준 사진·슬롯명을 다시 그리지 않는다
            # — 자리는 남겨 열이 어긋나지 않게 한다(사용자 제안 '기준 1장에 장비별 후보').
            for w in (self._ref_img, self._slot_label):
                sp = w.sizePolicy()
                sp.setRetainSizeWhenHidden(True)
                w.setSizePolicy(sp)
                w.hide()

        # 화살표 — ★ 폭을 **상수로 못 박는다**.  sizeHint 에 맡기면 서체·DPI 에 따라
        #   흔들리고, 상단 헤더는 그 값을 알 방법이 없어 '기준/검증' 라벨 정렬이 어긋난다.
        #   행과 헤더가 같은 `_ARROW_W` 를 쓰게 해 정렬이 우연이 아니게 한다.
        self._arrow = arrow = QLabel("→", self)
        arrow.setProperty("role", "mutedArrow")
        arrow.setAlignment(Qt.AlignmentFlag.AlignCenter)
        arrow.setFixedSize(_ARROW_W, self._thumb_px)
        top.addWidget(arrow, 0, Qt.AlignmentFlag.AlignTop)

        # 1위 매치 이미지 + **사진 바로 밑 점수**.  차순위 타일(_RunnerUpTile)은
        # 처음부터 사진 밑에 점수를 달았는데 1위만 우측 metric 컬럼에 있어, 같은
        # 종류의 값을 두 군데서 다르게 읽어야 했다(사용자 지적).  우측 컬럼은
        # 목록 훑기용으로 그대로 두고, 사진 옆에도 같은 값을 붙여 짝을 맞춘다.
        self._val_host = QWidget(self)
        self._val_host.setProperty("role", "rowHost")
        self._val_host.setFixedWidth(self._thumb_px)
        _val_col = QVBoxLayout(self._val_host)
        _val_col.setContentsMargins(0, 0, 0, 0)
        _val_col.setSpacing(2)
        self._val_img = self._make_thumb(match.val_path, size=self._thumb_px,
                                         on_view=lambda: self._open_compare(0))
        _val_col.addWidget(self._val_img, alignment=Qt.AlignmentFlag.AlignCenter)
        self._slash = PairCrossOut(self._val_img)
        self._slash.setGeometry(self._val_img.rect())
        self._val_score_label = QLabel(
            self._format_score(match.score, verbose=False), self._val_host)
        self._val_score_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        _val_col.addWidget(self._val_score_label)
        self._style_val_score(match.score)
        if self._coord_mode:        # 거리는 오른쪽 거리 열에 있다 — 두 번 적지 않고 줄을 낮춘다
            self._val_score_label.hide()
        top.addWidget(self._val_host)

        # ── 첫 줄 차순위 후보 — 1위 매치 바로 옆(인라인)에 붙는다 (#3). ──
        # 이 컨테이너 안의 가로 레이아웃에 _first_cols() 개까지 채운다.
        self._first_line_host = QWidget(self)
        self._first_line_lay = QHBoxLayout(self._first_line_host)
        self._first_line_lay.setContentsMargins(0, 0, 0, 0)
        self._first_line_lay.setSpacing(8)
        self._first_line_lay.setAlignment(Qt.AlignmentFlag.AlignLeft)
        top.addWidget(self._first_line_host)

        top.addStretch(1)

        # 이미지 영역과 우측 점수 컬럼을 1px 헤어라인으로 분리 — 점수가 '떠 있지'
        # 않고 컬럼으로 읽히게(C7). 지금은 보이지 않는 간격이다(음영안).
        rule = QFrame(self)
        rule.setProperty("role", "vrule")
        rule.setFixedWidth(1)
        top.addWidget(rule)

        # ── 우측 고정 컬럼: 거리·점수(mono) → 판정 칩 → 컴팩트 토글 (A2). ──
        # metric 은 한 줄 — '허용범위 초과' 반복은 칩이 전담(삼중 중복 제거).
        self._metric_label = QLabel(self._format_score(match.score, verbose=False), self)
        self._metric_label.setProperty("role", "mono")
        self._metric_label.setFixedWidth(96)
        self._metric_label.setAlignment(Qt.AlignmentFlag.AlignRight
                                        | Qt.AlignmentFlag.AlignVCenter)
        top.addWidget(self._metric_label)

        # 판정 칩 — 정상(일치)은 배지 없이 조용히, 예외(초과/매치 없음)만 표시해
        # 시선이 예외로 가게 한다. 폭은 유지해 토글 열이 정렬되도록.
        self._chip = QLabel("", self)
        self._chip.setFixedSize(theme.PROFILE.chip_w, theme.PROFILE.chip_h)
        self._chip.setAlignment(Qt.AlignmentFlag.AlignCenter)
        top.addWidget(self._chip)

        # ✕ 매치 없음 / ↩ 되돌리기 — 컴팩트 토글. 평소 중립, hover 에서만 위험색.
        self.btn_toggle = NeonButton(i18n.KO.BTN_NO_MATCH_COMPACT, role="ghost")
        self.btn_toggle.setProperty("compact", True)
        self.btn_toggle.setProperty("intent", "reject")
        # 오탭=오검증 — 세로 히트영역은 최소 44px 보장(행 높이가 썸네일이라 여유).
        self.btn_toggle.setFixedSize(_toggle_col_w(), 44)
        self.btn_toggle.setToolTip(i18n.KO.BTN_MARK_NO_MATCH)
        self.btn_toggle.clicked.connect(
            lambda: self.toggle_requested.emit(self.match)
        )
        top.addWidget(self.btn_toggle)

        outer.addLayout(top)
        self._apply_state()

        # ── 차순위 후보 영역 — 첫 줄은 위 인라인, 추가 줄은 아래 그리드 (#3/#5). ──
        # 클릭하면 그 사진으로 매치 교체 (swap_requested).  처음엔 첫 줄만
        # 인라인으로 보이고 ‘후보 한 줄 더 보기’ 로 아래에 줄을 추가한다.
        # ‘매치 없음’ 으로 표시해도 후보는 **숨기지 않는다**(안 A) — 그 줄에서 바로
        # 다른 사진을 골라 짝을 다시 지을 수 있어야 한다(예전엔 ↩ 를 먼저 눌러야 했다).
        if self._runners_up:
            self._runner_host = QWidget(self)
            host_lay = QVBoxLayout(self._runner_host)
            host_lay.setContentsMargins(0, 0, 0, 0)
            host_lay.setSpacing(6)

            # 추가 줄(2번째 줄부터)을 담는 그리드.
            self._runner_grid = QGridLayout()
            self._runner_grid.setContentsMargins(0, 0, 0, 0)
            self._runner_grid.setSpacing(8)
            self._runner_grid.setAlignment(Qt.AlignmentFlag.AlignLeft)
            host_lay.addLayout(self._runner_grid)

            # ‘후보 한 줄 더 보기’ / ‘접기’ 버튼 (#5/#4).
            # ★ 여기서 넣는 숫자는 **총 개수라 잔여가 아니다** — 문구가 뜻하는 값과
            #   다르므로 자리만 잡고(빈 문구), 실제 잔여 개수는 바로 뒤
            #   `_layout_runner_tiles` 가 채운다(보이게 만드는 것도 그쪽이다).
            self.btn_more = NeonButton("", role="link")
            self.btn_more.setVisible(False)
            self.btn_more.clicked.connect(self._on_more)
            self.btn_less = NeonButton(i18n.KO.RUNNERUP_LESS_ROW, role="link")
            self.btn_less.clicked.connect(self._on_less)
            self.btn_less.setVisible(False)
            more_bar = QHBoxLayout()
            more_bar.setContentsMargins(0, 0, 0, 0)
            more_bar.addWidget(self.btn_more)
            more_bar.addWidget(self.btn_less)
            more_bar.addStretch(1)
            host_lay.addLayout(more_bar)

            outer.addWidget(self._runner_host)
            self._layout_runner_tiles()
            # 허용 초과(실패) 행은 대안 후보를 처음부터 모두 펼친다 — 정밀 확인이
            # 필요한 행에서 후보를 '더 보기' 뒤로 숨기지 않는다(현장 지적, C4).
            # 일치(ok) 행은 그대로 첫 줄만 → 빠른 배치 확인 흐름 유지.
            if self.state() == "over":
                self._visible_lines = 99
                self._layout_runner_tiles()
        else:
            self._runner_host = None
            self._runner_grid = None
            self.btn_more = None
            self.btn_less = None
            self._first_line_host.setVisible(False)

    def _style_val_score(self, score: float) -> None:
        """사진 밑 점수 — 차순위 타일과 같은 중립 보조색, 초과면 툴팁.

        Q7(사용자 결정 2026-12-05): 거리 숫자는 초과여도 중립색이다.  초과는 이 행의
        '허용 초과' 칩과 붉은 줄 면이 알린다(예전 C21 '위험색' 을 바꿈).
        """
        over = self._coord_mode and score < 0
        self._val_score_label.setProperty("role", "scoreSmall")
        self._val_score_label.setToolTip(
            self._format_score(score, verbose=True) if over else "")

    def _format_score(self, score: float, *, verbose: bool = True, path: Path | None = None) -> str:
        """score 값을 표시 문자열로 변환.  ``path`` = 그 후보(없으면 지금 매치) — ``_similar`` 면 유사도 %.

        좌표 모드: 거리(µm)로 역산 (score ≥ 0 → 허용 내, score < 0 → 허용 초과).
        일반 모드: 0~100% 백분율.
        ``verbose=False`` 면 '허용범위 초과' 접미어를 빼고 거리만 (metric 컬럼용 —
        초과 여부는 옆 칩이 전담).  실제 변환은 공용 포맷터가 하고, 여기서는 이 행의
        상태(좌표 모드·허용 오차)만 실어 보낸다.
        """
        return fmt_score(score, self._coord_mode and (path or self.match.val_path) not in self._similar,
                         self._tolerance, verbose=verbose)

    def _row_width(self) -> int:
        """현재 행의 가용 너비.

        스크롤 영역 안에서는 **뷰포트 폭**이 진실이다 — 큰 썸네일이 행의
        최소폭을 키우면 self.width() 는 뷰포트보다 넓게 남아(가로 스크롤),
        그 값을 믿으면 재클램프가 영영 안 일어난다.  조상에서 QScrollArea
        를 찾아 뷰포트 폭을 쓰고, 없으면(단독 생성/테스트) 기존 추정 폭."""
        p = self.parentWidget()
        while p is not None:
            if isinstance(p, QScrollArea):
                vw = p.viewport().width()
                if vw > 1:
                    return vw
                break
            p = p.parentWidget()
        w = self.width()
        if w <= 1:
            p = self.parentWidget()
            w = (p.width() if p is not None else 0) or 1280
        return w

    def _tile_w(self) -> int:
        """타일 1개 점유 폭 — 현재 차순위 썸네일 크기 + 간격 (#2)."""
        return self._runnerup_px + 12

    def _first_cols(self) -> int:
        """첫 줄(인라인) 후보 열 수 — 두 메인 이미지가 차지하고 남는 폭에만 채운다.

        예약 폭을 현재 이미지 크기 기준으로 동적 계산해, 이미지를 키우면 인라인
        후보가 줄거나 0 이 되어 가로 넘침이 생기지 않는다 (#3)."""
        reserved = self._reserved_fixed_px() + 2 * self._thumb_px
        avail = self._row_width() - reserved
        fit = avail // self._tile_w() if avail > 0 else 0
        return max(0, int(fit))

    def _elide_slot(self) -> None:
        """``이름(#N)`` 을 한 줄로.  열 폭을 넘는 것만 줄을 바꾼다(줄여 적지 않는다)."""
        self._slot_label.ensurePolished()
        fm = self._slot_label.fontMetrics()
        avail = self._name_w - 4
        words = [("", self.match.slot)]
        no = str(self._slot_no).strip() if self._slot_no is not None else ""
        if no:
            parts = i18n.KO.WAFER_SLOT_NO_FMT.format(no=no).split(" ")
            words += [("", parts[0])] + [(" ", w) for w in parts[1:]]
        lines = [""]
        for sep, word in words:
            longer = lines[-1] + (sep if lines[-1] else "") + word
            if fm.horizontalAdvance(longer) <= avail:
                lines[-1] = longer
                continue
            if lines[-1]:
                lines.append("")
            while len(word) > 1 and fm.horizontalAdvance(word) > avail:
                cut = next((i for i in range(len(word) - 1, 1, -1)
                            if fm.horizontalAdvance(word[:i]) <= avail), 1)
                lines[-1] = word[:cut]
                lines.append("")
                word = word[cut:]
            lines[-1] = word
        self._slot_label.setText("\n".join(lines))

    def _grid_cols(self) -> int:
        """아래 추가 줄 후보 열 수 — 가용 폭에 맞게(가로 스크롤 방지, #3)."""
        avail = self._row_width() - 60
        fit = avail // self._tile_w() if avail > 0 else 0
        return max(1, int(fit))

    def resizeEvent(self, event):  # noqa: N802
        super().resizeEvent(event)
        self._elide_slot()
        # ★ 여기서 바로 다시 놓지 마라 — 후보 칸을 보이는 순간 Qt 가 목록 전체를 그 자리에서 다시 놓아, 다음 줄의
        #   resizeEvent 가 이 안에서 또 불린다.  줄 수만큼 겹쳐, 창 크기를 바꾸면 앱이 꺼졌다(600쌍에서 재현).
        if not self._refit_queued:
            self._refit_queued = True
            QTimer.singleShot(0, self._refit_to_width)

    def _refit_to_width(self) -> None:
        self._refit_queued = False
        # 폭이 줄어 클램프 결과가 달라지면 이미지 크기를 다시 맞춘다 — 좁은 창에서도
        # 두 이미지가 행에 들어가 '매치 없음' 버튼이 잘리지 않게 (#2/#3).
        new_applied = max(_SIZE_MIN_PX,
                          min(self._requested_thumb_px, self._max_thumb()))
        if new_applied != self._thumb_px:
            # set_thumb_size 가 재클램프 + 후보 재배치까지 수행.
            self.set_thumb_size(self._requested_thumb_px)
            return
        # 창 크기가 바뀌어 열 수가 달라지면 후보를 다시 배치 (가로 넘침 방지/#3).
        if not self._runners_up:
            return
        cur = (self._first_cols(), self._grid_cols())
        if cur != getattr(self, "_last_cols", None):
            self._last_cols = cur
            self._layout_runner_tiles()

    def _make_tile(self, item: ImageItem, score: float, parent) -> "_RunnerUpTile":
        """후보 타일 하나를 만들고 swap/크게보기 시그널을 연결한다 (#3/#4)."""
        tile = _RunnerUpTile(item, score, parent=parent, size=self._runnerup_px,
                             coord_mode=self._coord_mode and item.path not in self._similar,
                             tolerance=self._tolerance)
        tile.swap_requested.connect(
            lambda it, s: self.swap_requested.emit(self.match, it, s)
        )
        tile.view_requested.connect(
            lambda it, t=tile: self._open_compare(1 + self._runner_index(it), origin=t))
        return tile

    def _runner_index(self, item: ImageItem) -> int:
        for i, (it, _s) in enumerate(self._runners_up):
            if it.path == item.path:
                return i
        return 0

    def _primary_val_item(self) -> ImageItem:
        """현재 1위 매치 val 의 ImageItem — runners_up 엔 없으므로 즉석 생성 (#5)."""
        return ImageItem(slot=self.match.slot, path=self.match.val_path,
                         side="val")

    def _open_compare(self, start: int = 0, origin: QWidget | None = None) -> None:
        """slot 아래 ‘크게 보기’ 버튼 / 기준·1위 썸네일 우클릭 — 좌우 비교 창은 페이지가 연다
        (창 안에서 다른 줄로 넘어가므로)."""
        self.compare_requested.emit(self, int(start), origin or self._ref_img)

    def compare_candidates(self) -> list[tuple]:
        """비교 창의 오른쪽 ``[(ImageItem, 거리 글)]`` — 1위 매치를 맨 앞에 넣어 실제 비교가 되게 한다 (#2/#5)."""
        return ([(self._primary_val_item(), self._format_score(self.match.score))]
                + [(it, self._format_score(s, path=it.path)) for it, s in self._runners_up])

    def compare_caption(self) -> str:
        return self._ref_caption_fmt.format(name=self.match.ref_path.name)

    def _score_for(self, item: ImageItem) -> float:
        for it, s in self._runners_up:
            if it.path == item.path:
                return float(s)
        if Path(item.path) == Path(self.match.val_path):
            return float(self.match.score)
        return 0.0

    def set_name_w(self, w: int) -> None:
        """이름 열 폭 — 페이지가 창 폭에 맞춰 정한다(``MatchReviewPage._fit_name_w``)."""
        if w != self._name_w:
            self._name_w = w
            self._slot_host.setFixedWidth(w)
            self._elide_slot()

    @staticmethod
    def rest_px() -> int:
        """이름 열과 두 메인 이미지를 뺀 고정 점유 폭."""
        # 화살표 + metric(96) + 칩(chip_w) + 토글(_toggle_col_w())
        # + 행 여백/스페이싱(96).  변형이 커져도 두 이미지가 클램프되어 안 넘침.
        return _ARROW_W + 6 + 96 + theme.PROFILE.chip_w + _toggle_col_w() + 96

    def _reserved_fixed_px(self) -> int:
        """행에서 두 메인 이미지를 제외한 고정 점유 폭 (A2 우측 컬럼 포함).

        slot·화살표·metric·칩·컴팩트 토글·여백/스페이싱.  이 폭을 뺀 나머지를
        두 이미지가 나눠 가져야 가로로 넘치지 않는다 (800×600 창 기준 검증)."""
        return self._name_w + self.rest_px()

    def _max_thumb(self) -> int:
        """현재 행 폭에서 가로 넘침 없이 허용되는 메인 이미지 한 변의 최대값."""
        return self.room_for_thumb(self._row_width(), self._name_w)

    @classmethod
    def room_for_thumb(cls, row_w: int, name_w: int) -> int:
        """폭 ``row_w`` 인 줄에서 메인 이미지 한 변의 최대값 — 머리글도 이 값으로 사진 위에 선다."""
        return max(_SIZE_MIN_PX, (row_w - name_w - cls.rest_px() - _ROW_SLACK) // 2)

    def set_thumb_size(self, thumb_px: int) -> None:
        """슬라이더로 썸네일 크기 변경 (#2) — 타일을 재생성하지 않고 보유 픽스맵을
        그 자리에서 재스케일하고, 열 수를 다시 계산해 가로 넘침 없이 재배치 (#3).

        요청 크기가 행 폭을 넘기면 두 이미지가 행에 들어가도록 클램프해, 우측
        '매치 없음' 버튼이 잘리거나 가로 스크롤이 생기지 않게 한다."""
        self._requested_thumb_px = int(thumb_px)
        applied = max(_SIZE_MIN_PX, min(int(thumb_px), self._max_thumb()))
        self._thumb_px = applied
        self._runnerup_px = max(40, int(applied * 0.8))
        self._ref_img.set_size(applied)
        self._arrow.setFixedHeight(applied)
        self._val_img.set_size(applied)
        self._slash.setGeometry(self._val_img.rect())
        # 사진 밑 점수를 담은 컨테이너도 같은 폭이어야 헤더 정렬이 유지된다.
        self._val_host.setFixedWidth(applied)
        for tile in self._runner_tiles:
            tile.set_size(self._runnerup_px)
        self._layout_runner_tiles()

    # ------------------------------------------------------------------
    def _ensure_runner_tiles(self, count: int) -> None:
        """필요한 개수만큼 차순위 타일을 (재사용 가능하게) 생성해 둔다."""
        count = min(count, len(self._runners_up))
        host = self._runner_host or self
        while len(self._runner_tiles) < count:
            item, score = self._runners_up[len(self._runner_tiles)]
            self._runner_tiles.append(self._make_tile(item, score, host))

    def _visible_runner_count(self) -> int:
        fc = self._first_cols()
        gc = self._grid_cols()
        if fc == 0:
            # 인라인 자리가 없으면(큰 이미지) 후보를 사라지게 두지 말고 아래
            # 그리드에 첫 줄부터 배치 (#3).
            return min(gc * max(1, self._visible_lines), len(self._runners_up))
        extra = max(0, self._visible_lines - 1)
        return min(fc + extra * gc, len(self._runners_up))

    def _layout_runner_tiles(self) -> None:
        """첫 줄(인라인) + 아래 그리드에 기존 타일을 재배치 (재생성 없음).

        열 수는 가용 폭에 맞춰 계산해 가로 스크롤이 생기지 않게 한다 (#3).
        ``_visible_lines`` 로 보이는 줄 수를 조절(더 보기/접기, #5).
        """
        if not self._runners_up:
            return
        fc = self._first_cols()
        gc = self._grid_cols()
        need = self._visible_runner_count()
        self._ensure_runner_tiles(need)
        # 두 레이아웃에서 기존 위젯을 떼어낸다(삭제하지 않고 재사용).
        for lay in (self._first_line_lay, self._runner_grid):
            if lay is None:
                continue
            while lay.count():
                lay.takeAt(0)
        for i, tile in enumerate(self._runner_tiles):
            if i >= need:
                tile.setVisible(False)
                continue
            tile.setVisible(True)
            if i < fc:
                self._first_line_lay.addWidget(tile)
            elif self._runner_grid is not None:
                j = i - fc
                self._runner_grid.addWidget(tile, j // gc, j % gc)
        if self.btn_more is not None:
            remaining = len(self._runners_up) - need
            self.btn_more.setVisible(remaining > 0)
            # 남은 개수를 라벨에 싣는다 — 3개 남았는지 40개 남았는지 모른 채
            # 반복 클릭하지 않게.  ★ 남은 게 없을 때는 **적지 않는다**: '(+0)'·'(+-2)'
            #   같은 문구가 숨겨진 버튼에 남아, setVisible 한 번이면 화면에 나온다.
            if remaining > 0:
                self.btn_more.setText(
                    i18n.KO.RUNNERUP_MORE_ROW_FMT.format(n=remaining))
        if self.btn_less is not None:
            # 접었을 때보다 더 보이고 있을 때만 — 후보가 한 줄뿐이면 접을 것이 없어 빈 줄만 남는다.
            self.btn_less.setVisible(need > (fc or gc))

    def _on_more(self) -> None:
        """‘후보 한 줄 더 보기’ — 표시 줄 수를 1 늘린다 (#5).
        높이 변화로 스크롤이 튀지 않게 페이지가 위치를 보정한다 (#6).
        행이 커지는 동안 새 후보가 차례로 나타난다(09안)."""
        from .. import motion
        before = {id(t) for t in self._runner_tiles if not t.isHidden()}
        h0 = self.height()
        self._visible_lines += 1
        self._layout_runner_tiles()
        if motion.enabled() and self.isVisible():
            self.layout().activate()
            motion.animate_height(self, h0, self.sizeHint().height(),
                                  duration=motion.DUR_ROW_RESIZE)
            new = [t for t in self._runner_tiles
                   if not t.isHidden() and id(t) not in before]
            for i, t in enumerate(new):
                motion.fade_in(t, delay_ms=40 + i * motion.STAGGER_TILE_MS,
                               duration=motion.DUR_TILE_IN)
        self.more_clicked.emit(self)

    def _on_less(self) -> None:
        """‘접기’ — 펼친 줄을 전부 한 번에 접고(첫 줄만 남김), 페이지가 이 행을
        최상단으로 스크롤 복귀한다 (#1/#6).  접기는 펼침보다 짧게 가속으로 닫힌다(09안)."""
        from .. import motion
        h0 = self.height()
        moving = motion.enabled() and self.isVisible()
        # 접히는 칸은 툭 사라지지 않고 옛 모습의 사본이 짧게 흐려진다(120ms 가속, 모션 후보 12) —
        # 펼칠 때는 흐려지며 들어오는데 접을 때는 빈 자리만 접혔다.
        was = [(t, motion.grab_in_place(t)) for t in self._runner_tiles
               if moving and t.isVisible()]
        self._visible_lines = 1
        self._layout_runner_tiles()
        if moving:
            self.layout().activate()
            for t, pm in was:
                if t.isHidden():
                    motion.crossfade_over(t, pm, duration=motion.DUR_FADE_OUT,
                                          easing=motion.EASE_EXIT)
            motion.animate_height(self, h0, self.sizeHint().height(),
                                  duration=motion.DUR_ROW_SHRINK,
                                  easing=motion.EASE_EXIT)
        self.less_clicked.emit(self)

    def _make_thumb(self, path: Path, *, size: int = _THUMB_PX,
                    subtle: bool = False, on_view=None) -> QLabel:
        # 지연 로드 + 우클릭 ‘크게보기’ 지원 (#6-4/#13).
        return _LazyThumb(path, size=size, subtle=subtle, on_view=on_view,
                          parent=self)

    def state(self) -> str:
        """현재 행 상태 — ``classify_row`` 위임 (표시 전용, 데이터 불변)."""
        return classify_row(self.match.score, self._coord_mode,
                            self._is_unmatched)

    def _apply_state(self) -> None:
        """상태(chip/rowState 프로퍼티·metric 색)를 한곳에서 적용 + repolish.

        인라인 setStyleSheet 대신 QSS 동적 프로퍼티 셀렉터를 쓴다
        (rowState="over"/"unmatched", chip="ok"/"over"/"none").
        """
        st = self.state()
        # 정상(일치)은 배지 없이 — 예외(초과/매치 없음)만 칩을 띄워 시선을 모은다.
        if st == "ok":
            self._chip.setText("")
            self._chip.setProperty("chip", "")
        else:
            self._chip.setText(i18n.KO.CHIP_OVER if st == "over"
                               else i18n.KO.CHIP_NO_MATCH)
            self._chip.setProperty("chip", "over" if st == "over" else "none")
        self.setProperty("rowState", st if st != "ok" else "")
        # 거리 숫자는 초과여도 중립색 — 초과는 칩 · 붉은 줄 면이 알린다(Q7, 2026-12-05).
        metric_color = theme.MUTE if st == "unmatched" else theme.INK
        # 매치 없음 — 거리에 취소선(짝을 지웠으니 이 거리는 더 이상 결과가 아니다).
        strike = " text-decoration: line-through;" if st == "unmatched" else ""
        self._metric_label.setStyleSheet(
            f"color: {metric_color}; font-weight: 700; font-size: 13px;{strike}"
        )
        for w in (self._chip, self):
            w.style().unpolish(w)
            w.style().polish(w)
        # 예외 상태로 '전환'될 때만 한 번 배경 틴트 펄스(초기 로드엔 안 함).
        if (self._prev_state is not None and st != self._prev_state
                and st in ("over", "unmatched")):
            from .. import motion
            motion.pulse(self)
        self._prev_state = st

    def paintEvent(self, event):  # noqa: N802
        super().paintEvent(event)
        pulse = getattr(self, "_pulse", 0.0)
        if pulse <= 0.0:
            return
        from PyQt6.QtGui import QPainter
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        c = QColor(theme.DANGER)
        c.setAlpha(int(64 * pulse))
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(c)
        r = theme.PROFILE.row_radius
        p.drawRoundedRect(self.rect().adjusted(0, 0, -1, -1), r, r)

    def set_unmatched(self, unmatched: bool) -> None:
        """'매치 없음' 표시를 켜고 끈다(안 A, 사용자 결정 2026-11-11).

        켜면 검증 사진에 사선, 거리에 취소선.  **후보는 그대로 둔다** —
        후보를 누르면 그 사진으로 바뀌고 표시가 풀린다(`MatchReviewPage._on_swap`).
        """
        self._is_unmatched = unmatched
        if unmatched:
            # 되돌리기(↩) 상태 — reject 의도 해제(호버에서 위험색 안 뜨게).
            self.btn_toggle.setText(i18n.KO.BTN_RESTORE_COMPACT)
            self.btn_toggle.setToolTip(i18n.KO.BTN_RESTORE_MATCH)
            self.btn_toggle.setProperty("intent", "")
        else:
            self.btn_toggle.setText(i18n.KO.BTN_NO_MATCH_COMPACT)
            self.btn_toggle.setToolTip(i18n.KO.BTN_MARK_NO_MATCH)
            self.btn_toggle.setProperty("intent", "reject")
        self._slash.setGeometry(self._val_img.rect())
        self._slash.setVisible(unmatched)
        self.btn_toggle.style().unpolish(self.btn_toggle)
        self.btn_toggle.style().polish(self.btn_toggle)
        # 줄 면·칩·거리 취소선은 상태 프로퍼티로 일괄 적용 (#1).
        self._apply_state()


class _TallyChip(QLabel):
    """통계 칩 — 숫자를 보여 주고, 예외 칩(허용 초과 · 매치 없음)은 누르면 그 줄로 간다(점검 F15).

    키보드는 일부러 붙이지 않는다 — 이 화면의 키는 실수로 검토를 끝내던 일 때문에 뺐다."""

    clicked = pyqtSignal()

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.jumpable = False
        self.jump_state = ""            # 누르면 갈 줄의 상태

    def set_jumpable(self, on: bool) -> None:
        self.jumpable = bool(on)
        self.setCursor(Qt.CursorShape.PointingHandCursor if on
                       else Qt.CursorShape.ArrowCursor)

    def mousePressEvent(self, event):  # noqa: N802
        if self.jumpable and event.button() == Qt.MouseButton.LeftButton:
            event.accept()
            self.clicked.emit()
            return
        super().mousePressEvent(event)


class MatchReviewPage(QWidget):
    """자동 매치 결과 검토 — 잘못된 매치를 ‘매치 없음’ 으로 표시."""

    finished = pyqtSignal(list, list)        # (kept_matches, unmatched_refs)

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self._slot_numbers: dict = {}
        self._matches: list[MatchResult] = []
        self._unmatched_keys: set[tuple] = set()    # MatchResult.key set
        self._rows: list[_MatchRow] = []
        self._rows_by_key: dict[tuple, _MatchRow] = {}
        self._score_cache = None
        # 실패 검토 창이 계산한 점수의 세션 보관처 — 공유 캐시 다음으로 본다.
        self._review_scores = None
        self._val_pool: dict | None = None
        self._candidates_by_ref: dict | None = None
        self._thumb_px = theme.PROFILE.thumb_default_px   # 사진 크기 (#2) — 변형별
        self._resize_timer = QTimer(self)           # 슬라이더 드래그 디바운스
        self._resize_timer.setSingleShot(True)
        self._resize_timer.timeout.connect(self._apply_thumb_size)
        # 행 배치 생성(P-01) — 세대 토큰 + 대기 목록 + 진행 오버레이.
        self._row_batch_timer: QTimer | None = None
        self._row_batch_gen = 0
        self._pending_rows: list = []
        self._row_total = 0
        self._load_gen = 0
        self._loading = LoadingOverlay(self)
        # 좌표 매칭 모드 관련
        self._coord_mode: bool = False
        self._tolerance: float = _DFLT_TOL
        self._coord_failed_count: int = 0
        self._cannot_count: int = 0
        # 키보드 탐색 — 현재 행 (↑↓ 로 이동, R 토글). 표시 전용 상태.
        self._current_row: "_MatchRow | None" = None
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self._build()

    # ------------------------------------------------------------------
    def _build(self) -> None:
        root = QVBoxLayout(self)
        pm = theme.PROFILE.page_margin
        root.setContentsMargins(pm, 16, pm, 12)
        root.setSpacing(10)

        # ── 상단 집계/액션 바 (A2) — 탤리 · (stretch) · 사진 크기 · 검토 완료 ──
        # ★ 로고는 스크롤 **밖 최상단**에 둔다.  예전엔 스크롤 안 첫 위젯이라
        #   고정 컬럼 헤더와 첫 행 사이에 밴드가 끼어 표가 머리와 몸통으로 갈라졌다.
        #   표제 줄 왼쪽 끝에 앉힌다 — 설정 화면과 같은 머리말.
        # ★ 이 화면에는 표제가 없었다 — 로고를 스크롤 안에 두고 컬럼 헤더만 있어서,
        #   '지금 어느 단계인지' 를 화면이 말해 주지 않았다(다른 페이지는 전부 표제가 있다).
        head = QHBoxLayout()
        head.setSpacing(16)
        head.addWidget(build_logo_label(self))
        self.title = QLabel(i18n.KO.MATCH_REVIEW_TITLE, self)
        self.title.setProperty("role", "title")
        head.addWidget(self.title)
        head.addStretch(1)
        root.addLayout(head)

        # col/row 를 확실히 정하지 못한 웨이퍼 — 빨간 큰 경고(사용자 지시 2026-11-13).
        # 매칭 화면과 같은 문구(`coords.number_risk.banner_text`).  평소엔 숨김.
        self.risk_banner = QLabel("", self)
        self.risk_banner.setProperty("role", "dangerBanner")
        self.risk_banner.setWordWrap(True)
        self.risk_banner.hide()
        root.addWidget(self.risk_banner)
        # 좌표 없이 유사도로 짝을 찾은 기준 사진 안내(주황 한 줄) — 좌표 모드에서만.
        self.no_coord_banner = QLabel("", self)
        self.no_coord_banner.setProperty("role", "hintWarn")
        self.no_coord_banner.setWordWrap(True)
        self.no_coord_banner.hide()
        root.addWidget(self.no_coord_banner)
        self._no_coord_refs: frozenset = frozenset()


        bar = QHBoxLayout()
        bar.setSpacing(12)
        # 통계는 왼쪽 칩.  예외 칩(허용 초과 · 매치 없음)은 누르면 그 종류의 다음 줄로 간다(F15).  낱말만 봐서는 '매치 없음' 과
        # '매치 실패' 가 같은 말로 읽히므로 칩마다 차이를 설명하는 툴팁을 단다 (U-13).
        self._chip_host = QWidget(self)
        self._chip_lay = QHBoxLayout(self._chip_host)
        self._chip_lay.setContentsMargins(0, 0, 0, 0)
        self._chip_lay.setSpacing(8)
        self._chips: dict[str, _TallyChip] = {}
        bar.addWidget(self._chip_host)
        bar.addStretch(1)
        # ※ '확인 필요만' 필터는 제거했다 — 상단 탤리(일치·허용 초과·매치 없음)가 이미
        #   '무엇을 확인해야 하는지'를 말한다.  행을 숨기는 필터는 그 위에 상태를 하나
        #   더 얹고, '지금 보이는 게 전부인가'를 매번 되묻게 만들었다.
        # 마우스 휠로는 조절 불가 (NoWheelSlider) — 줄 규약은 SizeRow 한 벌(점검 S10).
        size_box = SizeRow(_SIZE_MIN_PX, _SIZE_MAX_PX, self._thumb_px,
                           slider_w=150, parent=self)
        self.size_slider, self.size_value = size_box.slider, size_box.value_label
        self.size_slider.valueChanged.connect(self._on_size_changed)
        bar.addWidget(size_box)
        # [검토 완료] — 하단에서 상단 바로 이동 (동작 동일, 유지 카운트 표시).
        self.btn_done = NeonButton(i18n.KO.BTN_FINISH_REVIEW, role="primary")
        self.btn_done.setMinimumHeight(38)
        self.btn_done.clicked.connect(self._on_done)
        bar.addWidget(self.btn_done)
        root.addLayout(bar)

        # 상단 고정 컬럼 헤더(타이틀블록) — 행이 '떠 있는 카드' 가 아니라
        # '눈금 잡힌 제도 시트' 로 읽히게 한다.
        root.addWidget(self._build_list_header())

        # 매치 리스트 (세로 스크롤만). 가로 스크롤은 끄고 창 너비에 맞춰
        # 후보 타일이 줄바꿈 되도록 한다 (#4).
        scroll = QScrollArea(self)
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QScrollArea.Shape.NoFrame)
        scroll.setHorizontalScrollBarPolicy(
            Qt.ScrollBarPolicy.ScrollBarAlwaysOff
        )
        scroll.setStyleSheet(
            "QScrollArea { background: transparent; border: none; }"
        )
        self._scroll = scroll                       # 더 보기/접기 스크롤 보정용 (#1/#6).
        host = QWidget()
        host.setSizePolicy(QSizePolicy.Policy.Expanding,
                           QSizePolicy.Policy.MinimumExpanding)
        scroll.setWidget(host)
        self._scroll_host = host
        outer = QVBoxLayout(host)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(6)

        # 매치 행 영역. ‘매치 없음’ 처리해도 이 자리에 그대로 두고 빨간
        # 테두리로만 표시한다 (#1).
        self._list_layout = QVBoxLayout()
        self._list_layout.setContentsMargins(0, 0, 0, 0)
        self._list_layout.setSpacing(theme.PROFILE.row_gap)
        outer.addLayout(self._list_layout)

        outer.addStretch(1)
        root.addWidget(scroll, stretch=1)
        scroll.verticalScrollBar().rangeChanged.connect(self._on_scroll_range)

    def _on_scroll_range(self, _lo: int, hi: int) -> None:
        """세로 스크롤 막대가 줄에서 가져가는 폭만큼 머리글 오른쪽도 비운다."""
        bar = self._scroll.verticalScrollBar().sizeHint().width() if hi > 0 else 0
        self._hdr_lay.setContentsMargins(10 + _ROW_BORDER_W, 5, 10 + _ROW_BORDER_W + bar, 5)
        self._sync_header_widths()

    def _build_list_header(self) -> QWidget:
        """검토 리스트 컬럼 헤더 — 행의 **모든** 컬럼에 정렬해 표/시트로 읽히게.

        ★ '기준 · 검증 · 후보' 를 **한 라벨**로 이미지 영역 전체에 얹어 두었더니 셋 중
        어느 것도 자기 사진 위에 없었다.  셋으로 쪼개 각각 대응 썸네일과 **같은 폭**을
        갖게 하고, 그 사이에 행의 화살표와 같은 폭의 빈 칸을 둔다.

        행의 상단 줄 구성과 **한 글자씩 대응**한다(간격·마진도 같아야 얹힌다):
          슬롯(96) │ 기준(thumb) │ →(_ARROW_W) │ 검증(thumb) │ 후보(가변)
                   │ 눈금 │ 거리(96) │ 판정(chip_w) │ 토글(toggle_w)

        ★ 썸네일 폭은 슬라이더로 100~360px 사이에서 바뀐다 — `_sync_header_widths` 가
        `_apply_thumb_size` 에서 헤더를 함께 다시 잡는다.  이걸 빼면 크기를 바꾼 순간
        정렬이 깨진다."""
        p = theme.PROFILE
        host = QFrame(self)
        host.setProperty("role", "listHeader")
        # 행과 **같은** 좌우 마진·간격 — 다르면 한 칸씩 밀린다.
        # 좌측만 행의 보더 두께를 더한다(위 `_ROW_BORDER_W` 주석 참조).
        lay = self._hdr_lay = QHBoxLayout(host)
        lay.setContentsMargins(10 + _ROW_BORDER_W, 5, 10 + _ROW_BORDER_W, 5)
        lay.setSpacing(12)

        def head(text, *, width=None, align=Qt.AlignmentFlag.AlignLeft):
            lb = QLabel(text, host)
            lb.setProperty("role", "colHead")
            if width is not None:
                lb.setFixedWidth(width)
            lb.setAlignment(align | Qt.AlignmentFlag.AlignVCenter)
            return lb

        self._name_w = self._name_want = _SLOT_W
        self._hdr_slot = head(i18n.KO.COL_SLOT, width=_SLOT_W)
        lay.addWidget(self._hdr_slot)
        # 기준·검증은 사진 위 **가운데**, 후보는 후보 스트립 위 **좌측**.
        self._hdr_ref = head(i18n.KO.COL_REF, width=self._thumb_px,
                             align=Qt.AlignmentFlag.AlignHCenter)
        lay.addWidget(self._hdr_ref)
        self._hdr_arrow_gap = QWidget(host)            # 행의 '→' 자리
        self._hdr_arrow_gap.setFixedWidth(_ARROW_W)
        lay.addWidget(self._hdr_arrow_gap)
        self._hdr_val = head(i18n.KO.COL_VAL, width=self._thumb_px,
                             align=Qt.AlignmentFlag.AlignHCenter)
        lay.addWidget(self._hdr_val)
        cand = head(i18n.KO.COL_CANDIDATES)
        cand.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)   # 좁으면 이 글이 양보한다
        lay.addWidget(cand, 1)                          # 후보 영역(가변)
        rule = QFrame(host)
        rule.setProperty("role", "vrule")
        rule.setFixedWidth(1)
        lay.addWidget(rule)
        # ★ 이 열의 이름은 엔진에 따라 다르다 — 좌표는 '거리(µm)', 구형(유사도)은
        #   '유사도(%)'.  모드는 `load_state` 에서야 정해지므로 핸들을 들고 있다가
        #   그때 갈아 끼운다(헤더는 생성자에서 만들어진다).
        self._hdr_metric = head(i18n.KO.COL_DISTANCE, width=96,
                                align=Qt.AlignmentFlag.AlignRight)
        lay.addWidget(self._hdr_metric)
        lay.addWidget(head(i18n.KO.COL_VERDICT, width=p.chip_w,
                           align=Qt.AlignmentFlag.AlignCenter))
        # ★ 표(타이틀블록)에서 유일하게 이름 없던 칸이다 — ✕ 가 무슨 토글인지 헤더도
        #   버튼도 말하지 않아 호버해 툴팁을 봐야 알 수 있었다.  칩·버튼과 **같은
        #   낱말**을 쓴다(새 용어를 만들지 않는다).  폭 계약은 그대로.
        lay.addWidget(head(i18n.KO.CHIP_NO_MATCH, width=_toggle_col_w(),
                           align=Qt.AlignmentFlag.AlignCenter))
        return host

    def _sync_header_widths(self) -> None:
        """썸네일 크기가 바뀌면 헤더 컬럼 폭도 따라간다(정렬 유지)."""
        for lbl in (getattr(self, "_hdr_ref", None), getattr(self, "_hdr_val", None)):
            if lbl is not None:
                lbl.setFixedWidth(min(self._thumb_px, _MatchRow.room_for_thumb(
                    self._scroll.viewport().width(), self._name_w)))      # 좁은 창에서 줄어든 사진과 같은 폭

    # ------------------------------------------------------------------
    # 교차검증 두 번째 방향(검증 → 기준) — 행의 왼쪽이 검증 사진, 오른쪽이 기준 사진.
    #   목록·신호는 방향을 모른다(큐 쪽이 ``ref_path``).  바뀌는 것은 문구뿐이다.
    _reverse = False
    _cross = False

    def set_reverse(self, on: bool, cross: bool = False) -> None:
        """교차검증 방향 표기 — ``load_state`` 전에 부른다(행이 이름표를 물려받는다)."""
        self._reverse = bool(on)
        self._cross = bool(cross)
        self.title.setText(i18n.KO.MATCH_REVIEW_TITLE + i18n.direction_suffix(on, cross))
        self._hdr_ref.setText(i18n.KO.COL_VAL if on else i18n.KO.COL_REF)
        self._hdr_val.setText(i18n.KO.COL_REF if on else i18n.KO.COL_VAL)
        # 교차검증 1차는 [완료] 를 누르는 순간 굳는다 — 다시 열 수 없다는 걸 이름이 말한다.
        self.btn_done.setText(i18n.KO.BTN_FINISH_REVIEW_CROSS_A if cross and not on
                              else i18n.KO.BTN_FINISH_REVIEW)

    def _ref_caption_fmt(self) -> str:
        return (i18n.KO.COMPARE_VAL_CAPTION_FMT if self._reverse
                else i18n.KO.COMPARE_REF_CAPTION_FMT)

    def load_state(self,
                   matches: list[MatchResult],
                   *,
                   score_cache=None,
                   review_scores=None,
                   val_pool: dict | None = None,
                   candidates_by_ref: dict | None = None,
                   coord_mode: bool = False,
                   tolerance: float = _DFLT_TOL,
                   coord_failed_count: int = 0,
                   cannot_count: int = 0,
                   unmatched_keys: set | None = None,
                   lanes: list | None = None,
                   number_risk=(),
                   coord_classical_refs=(),
                   match_coords: dict | None = None,
                   slot_numbers: dict | None = None) -> None:
        """매치 검토 화면 초기화.

        ``score_cache`` 와 ``val_pool`` 이 함께 주어지면 각 매치 행에 차순위
        후보를 클릭 가능한 형태로 보여주고, 클릭 시 그 후보로 매치를 교체한다.
        ``review_scores`` 는 실패 검토 창이 계산한 점수의 세션 보관처로,
        공유 캐시에 없는 쌍을 여기서 한 번 더 찾는다(없으면 종전과 같다).

        ``candidates_by_ref`` 가 주어지면 (fast 모드, #7) ``(slot, ref_path.name)``
        키로 미리 점수 내림차순 정렬된 ``[(ImageItem, score), ...]`` 후보 목록을
        직접 사용한다.  score_cache 가 비어있는 fast 모드에서도 후보가 보인다.

        ``coord_mode=True`` 면 score 를 µm 거리로 역산해 표시하고,
        ``coord_failed_count``(짝을 못 찾은 기준 사진 — 목록에 줄이 없다)는 '매치 없음' 에 더하고,
        ``cannot_count`` 는 '비교 못 함' 으로 따로 보인다 — 결과 화면과 같은 셈이다.

        ``match_coords`` 는 좌표 매칭이 비교한 좌표 사본이다 — 매치 없음 검토에서 확정한 짝의 점수가
        거리인지 유사도인지 가르는 데만 쓴다(:meth:`_as_shown`).

        ``lanes`` 가 주어지면 기준 1 ↔ 검증 여러 장비(`models/multi_val.py`)다 —
        ``lanes[k]`` = 장비 k 의 ``{"label", "val_pool", "candidates_by_ref", "missing", "match_coords"}``
        이고, 매치의 ``equip`` 이 어느 장비 것인지 고른다.  같은 기준 사진의 장비별 줄이
        붙어 나오고, 그 사진에서 후보를 못 찾은 장비는 '후보 없음' 한 줄로 보인다.
        """
        # ★ 세대 토큰 — 배치 생성 도중 다시 들어오면(결과에서 검토로 복귀 등) 옛 배치가
        #   새 목록에 행을 섞어 넣는다.  토큰이 바뀐 배치는 스스로 멈춘다.
        self._load_gen = getattr(self, "_load_gen", 0) + 1
        if getattr(self, "_pending_rows", None):
            # 옛 배치가 만들던 중이면 그 덮개가 남지 않게 걷는다.
            self._loading.hide_overlay()
        self._pending_rows = []
        if getattr(self, "_row_batch_timer", None) is not None:
            self._row_batch_timer.stop()
        self._matches = list(matches)
        # ★ 결과 화면에서 되돌아올 때(U-10) 사용자가 표시한 '매치 없음' 을 되살린다.
        #   무조건 비우면 돌아온 화면에 빨간 행이 하나도 없다 — 표시를 다시 해야 한다.
        self._slot_numbers = dict(slot_numbers or {})
        # 장비마다 번호가 다른 긴 표기(`6 / 3 / …`)는 열을 넓히지 않고 줄을 바꾼다.
        numbers = {k: v for k, v in self._slot_numbers.items() if "/" not in str(v)}
        self._name_want = _name_col_w([wafer_title(m.slot, numbers.get(m.slot))
                                       for m in self._matches])
        self._fit_name_w()
        self._unmatched_keys.clear()
        if unmatched_keys:
            valid = {m.key for m in self._matches}
            self._unmatched_keys.update(k for k in unmatched_keys if k in valid)
        self._coord_mode = bool(coord_mode)
        self._tolerance = float(tolerance) if tolerance and tolerance > 0 else _DFLT_TOL
        # 점수 열 이름을 엔진에 맞춘다 — 구형(유사도)에서 '거리(µm)' 로 보이던 오표기.
        hdr = getattr(self, "_hdr_metric", None)
        if hdr is not None:
            hdr.setText(i18n.KO.COL_DISTANCE if self._coord_mode
                        else i18n.KO.COL_SIMILARITY)
        self._coord_failed_count = int(coord_failed_count)
        self._cannot_count = int(cannot_count)
        risk_text = _number_risk.banner_text(number_risk) if self._coord_mode else ""
        self.risk_banner.setText(risk_text)
        motion.reveal(self.risk_banner, bool(risk_text))    # 툭 나타나 목록을 밀지 않게 높이로 펼친다
        # 주 방식이 아닌 고전 채점으로 점수를 낸 기준 사진 — 매치 목록에 실린 것만 센다(행 표시와
        # 같은 기준).  좌표 세션: 좌표 없이 유사도로 찾음.  고효율 세션: 임베딩 없이 기본 방식(A1).
        # (슬롯, 기준) — 다중 검증 장비의 합친 검토는 (장비 번호, 슬롯, 기준)(`multi_val_flow`).
        given = frozenset((t[0], t[1], Path(t[2])) if len(t) == 3 else (t[0], Path(t[1]))
                          for t in coord_classical_refs)
        n_no_coord = len({(m.slot, Path(m.ref_path)) for m in self._matches
                          if _classical_hit(given, m)})
        side = i18n.KO.COL_VAL if self._reverse else i18n.KO.COL_REF     # 왼쪽 열(교차 2차는 검증)
        if self._coord_mode:
            banner = (i18n.KO.REVIEW_NO_COORD_BANNER_FMT.format(side=side, n=n_no_coord)
                      if n_no_coord else "")
        elif n_no_coord and all(_classical_hit(given, m) for m in self._matches):
            # 고효율인데 전부 기본 방식(GPU 없음 등) — 척도가 섞이지 않았으니 줄 표식 없이 한 줄 안내.
            given, banner = frozenset(), i18n.KO.REVIEW_FALLBACK_ALL
        else:
            banner = (i18n.KO.REVIEW_FALLBACK_BANNER_FMT.format(side=side, n=n_no_coord)
                      if n_no_coord else "")
        self._no_coord_refs = given
        self.no_coord_banner.setText(banner)
        motion.reveal(self.no_coord_banner, bool(banner))
        # 차순위 swap / 재계산용으로 score_cache + val_pool 참조 보관.
        self._score_cache = score_cache
        self._review_scores = review_scores
        self._val_pool = val_pool
        # fast 모드용 미리 계산된 후보 목록 (#7).
        self._candidates_by_ref = candidates_by_ref
        self._match_coords = match_coords or {}
        self._lanes = list(lanes) if lanes else None

        while self._list_layout.count():
            it = self._list_layout.takeAt(0)
            w = it.widget()
            if w is not None:
                w.deleteLater()
        self._rows.clear()
        self._rows_by_key.clear()
        self._current_row = None

        if not self._matches:
            empty = QLabel(i18n.KO.REVIEW_EMPTY_HINT)
            empty.setProperty("role", "mutedPad")
            self._list_layout.addWidget(empty)
        elif self._lanes:
            self._start_row_batches(self._multi_order())
        else:
            if self._coord_mode:
                ordered = sorted(
                    self._matches,
                    key=lambda m: (m.score if m.score == m.score else -math.inf, m.slot),   # NaN = 유사도 없음
                )
            else:
                ordered = sorted(
                    self._matches,
                    key=lambda m: (m.slot, m.ref_path.name.lower()),
                )
            self._start_row_batches(ordered)
        self._update_summary()
        # 검토 화면이 새로 열릴 때마다 스크롤을 항상 최상단으로 (이전 세션의
        # 스크롤 위치가 남지 않도록). 레이아웃 확정 후 적용.
        call_later(self, 0, lambda: self._scroll.verticalScrollBar().setValue(0))

    # ------------------------------------------------------------------
    # 행 생성 — 한 번에 다 만들지 않는다.
    # ------------------------------------------------------------------
    _ROW_BATCH = 40

    def _start_row_batches(self, ordered: list) -> None:
        """행을 40개씩 나눠 만든다.

        ★ 예전엔 `load_state` 가 전 행을 한 루프로 만들었다.  행 하나가 위젯 ~15개
        (라벨·버튼·지연 썸네일 2장·차순위 타일)라 600행이면 진입에 4.0초 동안 창이
        통째로 굳었고, 그 사이 로딩 표시조차 없어 '죽은 것처럼' 보였다(실측).
        첫 배치만 즉시 만들어 화면을 띄우고 나머지는 이벤트 루프 틈에 채운다.

        ★ 생성 중에는 오버레이가 입력을 잠근다 — 아직 만들어지지 않은 행을 두고
        [검토 완료] 를 누르면 사용자가 보지 못한 매치가 전부 '유지' 로 확정된다."""
        self._pending_rows = list(ordered)
        first = self._pending_rows[:self._ROW_BATCH]
        del self._pending_rows[:self._ROW_BATCH]
        for m in first:
            self._append_row(m)
        self._warm_entrance_thumbs()
        if not self._pending_rows:
            self._arm_entrance()
            return
        total = len(ordered)
        self._row_total = total
        self._loading.show_overlay(i18n.KO.LOAD_REVIEW_ROWS)
        self._loading.set_progress(len(first), total, i18n.KO.LOAD_REVIEW_ROWS)
        if self._row_batch_timer is None:
            self._row_batch_timer = QTimer(self)
            self._row_batch_timer.setSingleShot(True)
            self._row_batch_timer.timeout.connect(self._make_next_rows)
        self._row_batch_gen = self._load_gen
        self._row_batch_timer.start(0)

    def _make_next_rows(self) -> None:
        if self._row_batch_gen != self._load_gen:
            return                                  # 옛 세대 — 조용히 멈춘다
        chunk = self._pending_rows[:self._ROW_BATCH]
        del self._pending_rows[:self._ROW_BATCH]
        for m in chunk:
            self._append_row(m)
        done = self._row_total - len(self._pending_rows)
        if self._pending_rows:
            self._loading.set_progress(done, self._row_total,
                                       i18n.KO.LOAD_REVIEW_ROWS)
            self._row_batch_timer.start(0)
        else:
            # ★ `hide_overlay` 는 동기 종료가 아니다(최소표시 래치 + 페이드아웃).
            #   바로 다음 줄에서 재생하면 아직 덮개 아래라 아무도 못 본다 —
            #   덮개가 **실제로 걷힌 뒤** 를 콜백으로 받는다.
            self._loading.hide_overlay(then=self._arm_entrance)

    #: 진입 스태거를 거는 행 수 — 시안이 '화면에 보이는 첫 8행' 으로 정했다.
    _ENTRANCE_ROWS = 8
    #: 행 사이 지연(ms) — 7 × 30 + 220 = 430ms 안에 전부 끝난다(07안, 옛 60ms 는 700ms).
    _ENTRANCE_STEP_MS = 30

    def _arm_entrance(self) -> None:
        """스태거를 예약한다 — 화면에 **앉은 뒤** 재생한다.

        ★ 행 생성은 `load_state` 안에서 끝나는데, 창은 그 뒤에 `_show_page` 로
        이 페이지를 올린다.  그래서 생성 직후에 재생하면 아직 스택의 current 가
        아니라 아무도 못 본다 — 진입 모션이 '진입할 때 안 보이는' 꼴이었다.
        창이 페이지를 실제로 앉히면 `on_shown()` 이 이걸 깨운다."""
        self._entrance_pending = True
        self._maybe_play_entrance()

    #: 전환 스냅샷 직전, 보이는 썸네일을 기다리는 최대 시간(초) — 첫 진입이 굳지 않게 상한.
    _SNAPSHOT_THUMB_WAIT_S = 0.25

    def _warm_entrance_thumbs(self) -> None:
        """첫 행들의 중간 크기 캐시를 **행을 만들자마자** 일꾼 스레드에 맡긴다(F1A).

        화면 전환 스냅샷(`prepare_snapshot`)은 그 뒤에 오므로, 그때는 대개 파일이 이미
        있어 UI 스레드는 읽기만 한다."""
        for row in self._rows[:self._ENTRANCE_ROWS]:
            for th in row.findChildren(_LazyThumb):
                photo_tile.loads().warm(th.path, "mid")

    def prepare_snapshot(self) -> None:
        """화면 전환이 이 페이지를 찍기 **직전**에 창이 부른다(F1A — 행이 두 번 나타나던 결함).

        예전 스냅샷은 레이아웃이 덜 잡혀 행 높이가 틀리고 썸네일이 빈 흰 상자였다.  전환이
        끝나면 행들이 다시 아래에서 올라와 같은 행이 두 번 등장했다.  여기서
        ① 레이아웃을 확정하고 ② 보이는 행의 썸네일을 채운 뒤(최대 0.25초, 못 채운 칸은
        평소처럼 나중에) ③ 화면 전환 자체를 진입 모션으로 삼아 행 올라오기를 건너뛴다.
        행이 많아 나눠 만드는 중이면(`_pending_rows`) 올라오기는 그대로 둔다."""
        if not self._rows:
            return
        for _ in range(2):
            QApplication.sendPostedEvents(None, QEvent.Type.LayoutRequest)
            if self.layout() is not None:
                self.layout().activate()
            if self._scroll_host.layout() is not None:
                self._scroll_host.layout().activate()
            self._scroll.widget().adjustSize()
            for row in self._rows[:self._ENTRANCE_ROWS]:
                if getattr(row, "_refit_queued", False):    # 폭 맞추기도 찍기 전에 끝낸다 — 아니면 옛 배치가 찍힌다
                    row._refit_to_width()
        vp = self._scroll.viewport()
        vis = QRect(0, 0, vp.width(), vp.height())
        thumbs = []
        for row in self._rows:
            if row.isHidden():
                continue
            if not QRect(row.mapTo(vp, QPoint(0, 0)), row.size()).intersects(vis):
                continue
            thumbs += row.findChildren(_LazyThumb)
        photo_tile.wait_for(thumbs, self._SNAPSHOT_THUMB_WAIT_S)
        if getattr(self, "_entrance_pending", False) and not self._pending_rows:
            self._entrance_pending = False      # 전환이 곧 진입 모션 — 한 번만 등장

    def on_shown(self) -> None:
        """창이 이 페이지를 화면에 앉혔다(`main_window._show_page` 의 커밋 지점)."""
        self._maybe_play_entrance()

    def _maybe_play_entrance(self) -> None:
        if not getattr(self, "_entrance_pending", False):
            return
        if not self.isVisible():
            return                      # 아직 화면 밖 — 예약만 남겨 둔다
        self._entrance_pending = False
        self._play_entrance()

    def _play_entrance(self) -> None:
        """목록이 준비된 순간, 위쪽 8행이 **하나씩** 자리에 안착한다 (25안).

        ★ 왜 스태거인가.  매칭이 끝나면 행 수백 개가 **한 프레임에 통째로** 나타나
        어디부터 봐야 할지 시선의 출발점이 없었다.  첫 행이 가장 먼저 안착하면
        그 자리가 출발점이 된다.
        ★ 왜 8행뿐인가.  보이는 만큼만이면 충분하고(스크롤로 생기는 행은 애니 없음),
        600행 전체에 걸면 화면 밖 행까지 비용을 내고 마지막 행이 수십 초 뒤에
        나타난다.  이 앱의 'per-item 애니 금지' 예산은 '가시 8행 1회' 로 지킨다.
        ★ 이펙트는 재생이 끝나면 `motion.rise_in` 이 스스로 떼어 낸다 — 붙여 두면
        Qt 가 그 행을 계속 오프스크린으로 다시 그려 스크롤이 무거워진다."""
        from .. import motion
        rows = [r for r in self._rows if not r.isHidden()][:self._ENTRANCE_ROWS]
        for i, row in enumerate(rows):
            motion.rise_in(row, delay_ms=i * self._ENTRANCE_STEP_MS)

    def unmatched_keys(self) -> set:
        """사용자가 '매치 없음' 으로 표시한 매치 키들(결과↔검토 왕복 보존용)."""
        return set(self._unmatched_keys)

    def all_matches(self) -> list:
        """검토 대상 **전부** — '매치 없음' 으로 표시한 것까지 포함한다.

        ★ `finished` 가 싣는 ``kept`` 와 다르다.  결과 화면에서 검토로 되돌아올 때
        ``kept`` 를 기반으로 다시 들어가면 '매치 없음' 행이 애초에 없으므로 그 표시를
        복원할 수 없고, 다음 [검토 완료] 에서 그 사진들이 매치에도 미매칭에도 없는
        상태가 돼 **결과에서 통째로 사라진다.**  왕복의 기반은 이쪽이어야 한다."""
        return list(self._matches)

    def _on_size_changed(self, value: int) -> None:
        self._thumb_px = int(value)
        self.size_value.setText(f"{value} px")
        self._resize_timer.start(150)

    def _fit_name_w(self) -> None:
        """이름이 한 줄에 들어가는 폭.  창이 좁아 [매치 없음] 버튼이 밀려날 때만 그만큼 줄인다(이름은 줄을 바꾼다)."""
        w = self._name_want
        if self.isVisible():            # 아직 안 뜬 화면의 폭은 진짜가 아니다 — 뜨면 resizeEvent 가 다시 잰다
            room = self._scroll.width() - self._scroll.verticalScrollBar().sizeHint().width()
            w = max(_SLOT_W, min(w, room - _MatchRow.rest_px() - 2 * _SIZE_MIN_PX - _ROW_SLACK))
        self._name_w = w
        self._hdr_slot.setFixedWidth(w)

    def _apply_thumb_size(self) -> None:
        """슬라이더 · 창 폭 변경 적용 (#2) — 행 상태를 보존한 채 이름 열과 썸네일 크기만 갱신."""
        self._fit_name_w()
        for row in self._rows:
            row.set_name_w(self._name_w)
            row.set_thumb_size(self._thumb_px)
        self._sync_header_widths()      # 헤더가 따라가지 않으면 정렬이 깨진다

    # ------------------------------------------------------------------
    def _row_top(self, row) -> int:
        """스크롤 콘텐츠 좌표계에서 행 상단의 y (스크롤바 값과 같은 단위)."""
        return row.mapTo(self._scroll_host, QPoint(0, 0)).y()

    def _on_row_more(self, row) -> None:
        """‘후보 한 줄 더 보기’ 후 — 행이 화면에서 같은 자리에 있도록 스크롤 보정 (#6)."""
        sb = self._scroll.verticalScrollBar()
        delta = self._row_top(row) - sb.value()
        # 주인은 **행** 이다 — 재렌더로 행이 먼저 지워져도 예약이 함께 취소된다.
        call_later(row, 0, lambda: sb.setValue(max(0, self._row_top(row) - delta)))

    def _on_row_less(self, row) -> None:
        """‘접기’ 후 — 접은 행의 사진들이 최상단에 오도록 부드럽게 복귀 (#1/#6)."""
        from .. import motion
        sb = self._scroll.verticalScrollBar()
        call_later(row, 0, lambda: motion.animate_scroll(sb, self._row_top(row)))

    # ── 현재 행 표시 (스왑 뒤 그 행을 보이게 스크롤하는 용도) ────────────────
    def _visible_rows(self) -> list["_MatchRow"]:
        """레이아웃 순서 기준 행 목록.

        ※ '확인 필요만' 필터를 지운 뒤로 모든 행이 항상 보이므로 사실상 ``_rows`` 와
        같다.  그래도 레이아웃 순서로 정렬해 주는 역할이 남아 있다(스왑은 행을 새로
        만들어 append 하므로 `_rows` 순서가 화면 순서와 어긋난다)."""
        rows = [r for r in self._rows if not r.isHidden()]
        rows.sort(key=lambda r: self._list_layout.indexOf(r))
        return rows

    def _set_current(self, row: "_MatchRow | None") -> None:
        old = self._current_row
        if old is not None and old is not row:
            old.setProperty("current", "")
            old.style().unpolish(old)
            old.style().polish(old)
        self._current_row = row
        if row is not None:
            row.setProperty("current", "true")
            row.style().unpolish(row)
            row.style().polish(row)
            from .. import motion
            motion.ensure_visible_animated(self._scroll, self._scroll_host, row,
                                           margin=40)

    # ※ 키보드 상호작용(↑↓ 행 이동 · R 매치 없음 · Enter 검토 완료)은 제거했다.
    #   기능 손실은 없다 — '매치 없음'은 행마다 있는 ✕ 토글, '검토 완료'는 상단
    #   [검토 완료] 버튼이 한다.  Enter 가 페이지 전체를 완료시키던 것은 특히 위험했다:
    #   포커스가 페이지에 있는 동안 무심코 누른 Enter 한 번이 검토를 끝냈다.

    def resizeEvent(self, event):  # noqa: N802
        """창 크기 변경 시 각 행을 뷰포트 기준으로 재클램프 (가로 넘침 방지).

        큰 썸네일 상태에서 창을 줄이면 행 최소폭이 뷰포트보다 커져 행
        resizeEvent 만으로는 재클램프가 안 걸린다 — 페이지가 직접 구동한다.
        드래그 중 과호출은 슬라이더와 같은 debounce 타이머로 흡수."""
        super().resizeEvent(event)
        self._resize_timer.start(80)

    # ------------------------------------------------------------------
    # 기준 1 ↔ 검증 여러 장비 (`models/multi_val.py`)
    # ------------------------------------------------------------------
    _lanes = None

    def _multi_order(self) -> list:
        """행 순서 — 기준 사진마다 장비 순으로, 후보 없는 장비는 자리표 ``("missing", …)``."""
        from ...models import multi_val
        by_ref: dict = {}
        for m in multi_val.review_order(self._matches):
            by_ref.setdefault(str(m.ref_path), []).append(m)
        ordered: list = []
        for ms in by_ref.values():
            have = {m.equip for m in ms}
            first = True
            for k, lane in enumerate(self._lanes):
                for m in ms:
                    if m.equip == k:
                        ordered.append((m, first))
                        first = False
                if k not in have and ms[0].ref_path in lane.get("missing", ()):
                    ordered.append(("missing", k))
        return ordered

    def _lane_label(self, equip: int) -> str:
        if not self._lanes or equip >= len(self._lanes):
            return ""
        return self._lanes[equip].get("label", "")

    def _lane_ctx(self, match: MatchResult):
        """(후보 목록, val_pool) — 장비가 여럿이면 그 매치의 장비 것."""
        if self._lanes and match.equip < len(self._lanes):
            lane = self._lanes[match.equip]
            return lane.get("candidates_by_ref"), lane.get("val_pool")
        return self._candidates_by_ref, self._val_pool

    def _append_row(self, entry) -> "QWidget":
        show_ref = True
        if isinstance(entry, tuple):
            if entry[0] == "missing":
                lab = QLabel(i18n.KO.MULTI_VAL_NO_CANDIDATE_FMT.format(
                    machine=self._lane_label(entry[1])), self)
                lab.setProperty("role", "mutedPad")
                self._list_layout.addWidget(lab)
                return lab
            entry, show_ref = entry
        match = entry
        runners, similar = self._as_shown(
            match, self._lookup_runners_up(match, self._score_cache, self._val_pool))
        row = _MatchRow(match, runners_up=runners, parent=self, similar=similar,
                        thumb_px=self._thumb_px,
                        coord_mode=self._coord_mode,
                        tolerance=self._tolerance,
                        ref_caption_fmt=self._ref_caption_fmt(),
                        lane_label=self._lane_label(match.equip),
                        show_ref=show_ref,
                        no_coord=self._is_no_coord(match),
                        slot_no=self._slot_numbers.get(match.slot),
                        name_w=self._name_w)
        row.setProperty("_laneFollower", not show_ref)
        # ★ 결과 화면에서 되돌아오면 표시 집합(`_unmatched_keys`)만 되살아나고 행은 새로
        #   만들어진다 — 여기서 그리지 않으면 위 숫자는 '매치 없음 n' 인데 줄은 평범하게
        #   보이고, 그 줄의 버튼을 누르면 표시가 **풀렸다**(2026-11-11 발견).
        if match.key in self._unmatched_keys:
            row.set_unmatched(True)
        row.toggle_requested.connect(self._on_toggle)
        row.swap_requested.connect(self._on_swap)
        row.more_clicked.connect(self._on_row_more)
        row.less_clicked.connect(self._on_row_less)
        row.compare_requested.connect(self._open_compare)
        self._list_layout.addWidget(row)
        self._rows.append(row)
        self._rows_by_key[match.key] = row
        return row

    def _as_shown(self, match, runners: list) -> tuple[list, frozenset]:
        """좌표 실행의 점수를 **사실대로** — (거리로 고친 후보 목록, 유사도로 보일 후보 경로들).

        매치 없음 검토에서 확정한 줄은 후보 점수가 유사도다(매칭이 못 찾은 사진이라 거리 점수가 없다).
        그대로 거리로 읽으면 34.9% 가 '130 µm' 가 된다 — 거리로 말할 수 있는 짝은 매칭이 비교한 좌표의
        거리로 바꾸고(``coords.place.pair_score``), 나머지는 % 로 보인다.  매칭이 찾은 짝은 같은 값이 나온다."""
        coords = (self._lanes[match.equip].get("match_coords") if self._lanes and match.equip < len(self._lanes)
                  else self._match_coords)
        if not self._coord_mode or not coords or self._is_no_coord(match):
            return runners, frozenset()
        here = coords.get(match.ref_path)
        out, similar = [], set()
        for it, s in runners:
            d = pair_score(here, coords.get(it.path), self._tolerance)
            if d is None:
                similar.add(it.path)
            out.append((it, s if d is None else d))
        if pair_score(here, coords.get(match.val_path), self._tolerance) is None:
            similar.add(match.val_path)
        return out, frozenset(similar)

    def _is_no_coord(self, match) -> bool:
        """주 방식이 아닌 고전 채점으로 점수를 낸 기준 사진의 줄인가(좌표: 좌표 없음 · 고효율: 기본 방식)."""
        return _classical_hit(self._no_coord_refs, match)

    def _open_compare(self, row: "_MatchRow", start: int, origin) -> None:
        """좌우 비교 창 — 닫지 않고 목록 순서대로 앞 · 다음 줄로 간다(현택님 고르심 2026-12-31).

        줄을 지나가는 것만으로는 아무 판정도 바뀌지 않는다.  '매치 없음' 줄도 사선을 그은 채 지나가고,
        양 끝에서는 멈춘다 — 처음으로 돌아가면 다 본 줄 모른다."""
        viewer = SideBySideViewer(
            row.match.ref_path, row.compare_candidates(), start,
            ref_caption=row.compare_caption(), action_label=i18n.KO.BTN_MATCH_THIS, rows=True,
            parent=self.window())
        opened, changed = row, False

        def show(to: "_MatchRow", start: int = 0, same_row: bool = False) -> None:
            nonlocal row
            row = to
            order = self._visible_rows()
            at = order.index(row)
            lane = self._lane_label(row.match.equip)
            where = i18n.KO.COMPARE_ROW_AT_FMT.format(n=at + 1, total=len(order))
            viewer.show_row(
                row.match.ref_path, row.compare_candidates(), start, ref_caption=row.compare_caption(),
                row_text=f"{lane} · {where}" if lane else where,
                first=at == 0, last=at == len(order) - 1,
                unmatched=row.match.key in self._unmatched_keys, same_row=same_row)
            if not same_row:
                viewer.warm(p for r in order[at + 1:at + 2] for p in (r.match.ref_path, r.match.val_path))

        def step(by: int) -> None:
            order = self._visible_rows()
            at = order.index(row) + by
            if 0 <= at < len(order):
                show(order[at])

        # 고친 것은 **지금 창에 있는 줄**에 — 후보로 바꾸면 줄이 새로 만들어지므로 새 줄을 이어받는다.
        def take(item: ImageItem) -> None:
            nonlocal opened, changed
            new = self._on_swap(row.match, item, row._score_for(item))
            changed = True
            if opened is row:
                opened = new
            show(new, same_row=True)
        viewer.row_step.connect(step)
        viewer.action_requested.connect(take)
        show(row, start)
        sheets.set_origin(viewer, origin)       # 누른 사진 자리에서 커져 나온다(11안)
        sheets.run(viewer, full_bleed=True)
        if row is not opened:                   # 목록은 마지막에 보던 줄에
            self._set_current(row)
        if row is not opened or changed:
            motion.flash_outline(row, theme.ACCENT)

    def _on_swap(self,
                 old_match: MatchResult,
                 new_val_item,
                 new_score: float) -> "_MatchRow | None":
        """차순위 후보 클릭 시 매치 교체.  엔트리/행을 in-place 갱신 — 새로 만든 행을 돌려준다."""
        from ...models.result import MatchResult as _M
        new_match = _M(
            slot=old_match.slot,
            ref_path=old_match.ref_path,
            val_path=new_val_item.path,
            score=float(new_score),
            equip=old_match.equip,
        )
        # matches 리스트에서 old → new 교체
        for i, m in enumerate(self._matches):
            if m.key == old_match.key:
                self._matches[i] = new_match
                break
        # 새 매치를 고른 것이므로 unmatched 표시는 자동 해제 (빨간 테두리 제거).
        self._unmatched_keys.discard(old_match.key)
        # 행 위젯 제거 후 같은 자리에 새 행 삽입 (행은 옮기지 않는다, #1).
        old_row = self._rows_by_key.pop(old_match.key, None)
        if old_row is not None:
            layout_idx = self._list_layout.indexOf(old_row)
            self._rows = [r for r in self._rows if r is not old_row]
            old_row.setParent(None)
            old_row.deleteLater()
            runners, similar = self._as_shown(
                new_match, self._lookup_runners_up(new_match, self._score_cache, self._val_pool))
            new_row = _MatchRow(
                new_match,
                runners_up=runners,
                parent=self,
                similar=similar,
                thumb_px=self._thumb_px,
                coord_mode=self._coord_mode,
                tolerance=self._tolerance,
                ref_caption_fmt=self._ref_caption_fmt(),
                lane_label=self._lane_label(new_match.equip),
                show_ref=not (old_row.property("_laneFollower") or False),
                no_coord=self._is_no_coord(new_match),
                slot_no=self._slot_numbers.get(new_match.slot),
                name_w=self._name_w,
            )
            new_row.setProperty("_laneFollower", old_row.property("_laneFollower"))
            new_row.toggle_requested.connect(self._on_toggle)
            new_row.swap_requested.connect(self._on_swap)
            new_row.more_clicked.connect(self._on_row_more)
            new_row.less_clicked.connect(self._on_row_less)
            new_row.compare_requested.connect(self._open_compare)
            if old_row._visible_lines > 1:      # 펼쳐 고른 줄은 펼친 채 — 접히면 아래 줄이 튄다
                new_row._visible_lines = old_row._visible_lines
                new_row._layout_runner_tiles()
            if layout_idx >= 0:
                self._list_layout.insertWidget(layout_idx, new_row)
            else:
                self._list_layout.addWidget(new_row)
            self._rows.append(new_row)
            self._rows_by_key[new_match.key] = new_row
            # 교체된 행이 현재 행이었으면 새 행으로 이어받는다.
            if self._current_row is old_row:
                self._current_row = None
                self._set_current(new_row)
            # 교체는 행을 새로 만들어 상태 전환 펄스가 안 터진다 — 무엇이 바뀌었는지 파란 테두리로 한 번 알린다
            # ('매치 없음' 과 같은 붉은색은 쓰지 않는다).  테두리는 지금 크기로 그려지니 자리를 먼저 잡는다.
            from .. import motion
            new_row.setVisible(True)
            motion.settle_layout()
            motion.flash_outline(new_row, theme.ACCENT)
        self._update_summary()
        return new_row if old_row is not None else None

    def _lookup_runners_up(self, match: MatchResult, score_cache, val_pool) -> list:
        """주어진 매치의 ref 와 같은 slot 내 다른 val 들을 점수 내림차순으로 (자기 자신 제외).

        fast 모드 (#7): ``self._candidates_by_ref`` 에 ``(slot, ref_path.name)``
        키가 있으면 미리 정렬된 후보 목록에서 1위(현재 val) 를 제외하고 사용한다.
        그렇지 않으면 기존 score_cache + val_pool 로직으로 폴백한다 (basic 모드).

        _MatchRow 가 처음엔 한 줄만 보여주고 ‘후보 한 줄 더 보기’ 로 늘릴 수
        있도록 최대 ``_MAX_RUNNERS`` 개까지 보관해서 돌려준다 (#5/#16).
        """
        cbr, lane_pool = self._lane_ctx(match)
        if self._lanes:
            val_pool = lane_pool
        if cbr is not None:
            key = (match.slot, match.ref_path.name)
            if key in cbr:
                scored = [
                    (item, float(s))
                    for item, s in (cbr.get(key) or [])
                    if item.path != match.val_path
                ]
                return scored[:_MAX_RUNNERS]
        if score_cache is None or val_pool is None:
            return []
        slot_vals = val_pool.get(match.slot, []) or []
        scored: list[tuple] = []
        for v in slot_vals:
            if v.path == match.val_path:
                continue
            s = score_cache.get_pair(match.slot, match.ref_path, v.path)
            if s is None and self._review_scores is not None:
                # 실패 검토 창에서 확정한 매치는 그 창이 계산한 점수가 유일한
                # 출처다 — 안 보면 그 행만 차순위가 통째로 비어 보인다.
                s = self._review_scores.get_pair(
                    match.slot, match.ref_path, v.path)
            if s is None:
                continue
            scored.append((v, float(s)))
        scored.sort(key=lambda x: x[1], reverse=True)
        return scored[:_MAX_RUNNERS]

    def _on_toggle(self, match: MatchResult) -> None:
        key = match.key
        if key in self._unmatched_keys:
            self._unmatched_keys.remove(key)
            now_unmatched = False
        else:
            self._unmatched_keys.add(key)
            now_unmatched = True
        row = self._rows_by_key.get(key)
        if row is not None:
            # 행은 제자리에 두고 빨간 테두리 강조만 토글한다 (#1).
            motion.swap_over(row, lambda: row.set_unmatched(now_unmatched))
        self._update_summary()

    def _update_summary(self) -> None:
        """상단 통계 칩 갱신 — 매치는 항상, 예외(매치 없음/비교 못 함)는 0 이 아닐 때만 노출해
        시선을 예외로 모은다."""
        ok, over, none = tally(self._matches, self._unmatched_keys,
                               self._coord_mode)
        matched = ok + over                                  # 결과 화면과 같게 — 허용 초과도 매치
        missed = none + self._coord_failed_count             # 짝을 못 찾은 것 + 검토에서 되돌린 것
        text = i18n.KO.TALLY_OK_FMT.format(n=matched)
        if over:
            text += (f' <span style="color: {theme.DANGER};">'
                     f'{i18n.KO.TALLY_OVER_FMT.format(n=over)}</span>')
        self._set_chips([
            ("ok", text, theme.PASS, True, "over" if over else ""),
            ("none", i18n.KO.TALLY_NO_MATCH_FMT.format(n=missed), theme.INK2, missed > 0,
             "unmatched" if none else ""),
            ("cannot", i18n.KO.TALLY_CANNOT_FMT.format(n=self._cannot_count), theme.MUTE,
             self._cannot_count > 0, ""),
        ])
        self._pulse_changed_tally(
            [("ok", (matched, over)), ("none", missed), ("cannot", self._cannot_count)])

    def _set_chips(self, specs) -> None:
        """통계 칩.  0 인 예외 칩은 숨긴다.  갈 줄(``jump`` = ``_MatchRow.state``)이 있는 칩은 누르면
        그 줄로 간다(F15)."""
        for key, text, color, shown, jump in specs:
            chip = self._chips.get(key)
            if chip is None:
                chip = self._chips[key] = _TallyChip(self._chip_host)
                chip.clicked.connect(lambda c=chip: self.jump_to_state(c.jump_state))
                chip.setObjectName("tallyChip_" + key)
                c = QColor(color)
                chip.setStyleSheet(
                    f"QLabel#tallyChip_{key} {{ color: {color};"
                    f" background: rgba({c.red()},{c.green()},{c.blue()},36);"
                    " border-radius: 11px; padding: 3px 12px;"
                    " font-weight: 600; }")
                self._chip_lay.addWidget(chip)
            chip.jump_state = jump
            chip.set_jumpable(bool(jump))
            chip.setToolTip(i18n.KO.TALLY_TOOLTIP
                            + ("\n\n" + i18n.KO.TALLY_JUMP_TIP if jump else ""))
            chip.setText(text)
            # 0 ↔ n 에서 칩이 생기고 사라질 때 옆 칩이 툭 밀리지 않게 폭으로 연다.
            motion.reveal(chip, shown, horizontal=True, in_ms=motion.DUR_TILE_IN,
                          out_ms=motion.DUR_FADE_OUT, delay_ms=0)

    def jump_to_state(self, state: str) -> "_MatchRow | None":
        """지금 줄 **다음**의 ``state`` 줄로 가서 잠깐 반짝인다(끝이면 처음부터).  줄은 숨기지 않는다."""
        rows = [r for r in self._visible_rows() if r.state() == state]
        if not rows:
            return None
        cur = self._current_row
        nxt = rows[0]
        if cur is not None and cur in rows:
            nxt = rows[(rows.index(cur) + 1) % len(rows)]
        elif cur is not None:
            order = self._visible_rows()
            if cur in order:
                at = order.index(cur)
                nxt = next((r for r in rows if order.index(r) > at), rows[0])
        self._set_current(nxt)
        motion.flash_outline(nxt, theme.ACCENT)
        return nxt

    def _pulse_changed_tally(self, counts) -> None:
        """P14B — 바뀐 칩 뒤에만 연한 강조색이 한 번 지나간다.  숫자는 즉시 바뀐다(보간 없음).

        칩 = 매치는 늘, 나머지는 0 이 아닐 때.  처음 그릴 때와 같은 값이면 아무것도 안 한다."""
        segs = [(k, n) for k, n in counts if k == "ok" or n]
        old = getattr(self, "_tally_segs", None)
        self._tally_segs = segs
        host = self._chip_host
        if old is None or old == segs or not motion.enabled() or not host.isVisible():
            return
        prev = dict(old)
        changed = {k for k, n in segs if prev.get(k) != n}
        band = getattr(self, "_tally_band", None)
        if band is None:
            band = self._tally_band = _TallyPulse(host)
        host.layout().activate()
        band.setGeometry(host.rect())
        band.set_spans([QRectF(c.geometry()).adjusted(-3, 0, 3, 0)
                        for k, c in self._chips.items()
                        if k in changed and c.isVisibleTo(host)])
        band.show()
        band.raise_()
        motion.pulse(band, duration=motion.DUR_SLOW)

    def _on_done(self) -> None:
        kept: list[MatchResult] = []
        unmatched_refs: list[MissEntry] = []
        for m in self._matches:
            if m.key in self._unmatched_keys:
                unmatched_refs.append(MissEntry(
                    slot=m.slot, side="ref", path=m.ref_path,
                    note=i18n.KO.NOTE_UNMATCHED_BY_USER, equip=m.equip,
                ))
            else:
                kept.append(m)
        self.finished.emit(kept, unmatched_refs)


class _TallyPulse(QWidget):
    """탤리 칩 줄 위 투명 띠 — ``motion.pulse`` 가 모는 ``_pulse`` 만큼 칸 뒤를 물들인다(P14B)."""

    ALPHA = 0.22

    def __init__(self, label) -> None:
        super().__init__(label)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        self._spans: list = []
        self._pulse = 0.0

    def set_spans(self, spans) -> None:
        self._spans = spans

    def paintEvent(self, event):  # noqa: N802
        if self._pulse <= 0.0 or not self._spans:
            return
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        c = QColor(theme.ACCENT)
        c.setAlphaF(self.ALPHA * self._pulse)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(c)
        for r in self._spans:
            p.drawRoundedRect(r, 4, 4)
