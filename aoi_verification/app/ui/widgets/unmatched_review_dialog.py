"""매치 실패 사진 검토 다이얼로그 (#8).

엑셀 저장 전, ``FinalResult.unmatched_refs`` 의 사진들을 하나씩 다시 검토.
같은 슬롯의 검증 장비 후보를 ``SlotScoreCache`` 점수 내림차순으로 보여주고,
사용자가 클릭으로 매칭을 확정하면 새 ``MatchResult`` 가 누적된다.

- 다이얼로그가 닫힐 때 ``new_matches`` 와 ``resolved_refs`` 가 호출자에게 노출.
- 점수 캐시에 없는 (ref, val) 쌍은 그 자리에서 ``pipeline.score`` 로 계산
  (대부분 Stage 2 precompute 단계에서 이미 캐싱되어 있음).
- 이미 다른 매칭에 쓰인 val 은 후보에서 자동 제외 → 중복 매칭 방지.
- 좌표로 매칭한 실행이면 타일이 후보의 **자리**('같은 die · 640 µm' · '옆 die')를 말하고 [가까운 순] 으로도
  볼 수 있다(현택님 2026-12-31).  매칭이 비교한 좌표 사본(``match_coords``)의 차이만 쓴다 — 새로 읽지 않는다.

★ 이 창이 **직접 계산한 점수는 공유 ``SlotScoreCache`` 에 넣지 않는다** (C-1).
  넣으면 ``match_page._launch_matcher`` 의 ``has_all_pairs`` 가 True 로 뒤집혀,
  같은 세션에서 매칭을 다시 돌릴 때 **Stage 2 를 건너뛰고 이 창이 남긴 값을
  정답으로 서빙**한다.  대신 ``MatchPage._review_scores``(같은 모양의 별도
  ``SlotScoreCache``)에 넣는다 — 읽기 순서는 공유 캐시 → 이 통이라 **표시
  점수는 종전 그대로**다.

  ※ 한때 이 자리에 "cfg 의 전처리 토글 때문에 특징 캐시 키가 갈라져 같은 쌍에
    다른 값이 나온다" 고 적혀 있었으나 **오늘 코드에서는 재현되지 않는다**:
    ``main_window._make_sim_cfg`` 가 만드는 두 cfg 모두 ``center_crop=False``·
    ``orb_nfeatures=0`` 이라 ``cache_extra()`` 가 빈 문자열이고, Stage 2 의
    ``SlotPrecomputeWorker`` 도 ``pipeline.score`` 를 cfg 없이 부른다(실측:
    특징 byte-identical, 점수 델타 0.000000).  확인한 해악만 위에 남긴다.

★ 보관처는 **창이 아니라 세션 수명**이어야 한다.  ``result_page`` 는 [실패 검토]
  를 누를 때마다 이 창을 **새로 만든다** — 창 인스턴스에 매달면 (a) 두 번째
  열기가 같은 쌍을 전부 다시 계산하고(실측 후보 40장 112 ms, 쌍당 2.8 ms),
  (b) 여기서 확정한 매치의 차순위 후보가 검토 화면에서 사라진다(실측 6 → 0 —
  좌표 모드에서 이웃을 못 찾은 ref 는 ``_fast_results`` 값이 빈 목록이라
  ``match_page.build_candidates_by_ref`` 가 점수 캐시로 내려오는데, 그 통에는
  아무것도 없기 때문).  그래서 ``review_scores`` 를 주입받는다.
"""

from __future__ import annotations

import logging
import threading
from pathlib import Path
from typing import Iterable, Optional

from PyQt6.QtCore import QEvent, QObject, QSize, Qt, QThread, QTimer, pyqtSignal
from PyQt6.QtGui import QColor, QCursor, QIcon, QPixmap
from PyQt6.QtWidgets import (QApplication, QDialog, QFrame, QGridLayout,
                              QHBoxLayout, QLabel, QListWidget,
                              QListWidgetItem, QMessageBox,
                              QScrollArea, QVBoxLayout, QWidget)

from ... import config, i18n
from .. import motion, theme
from ..score_fmt import fmt_score
from ..detached import start_detached
from ...coords.place import pair_score, place_of
from ...models.result import MatchResult, MissEntry
from ...models.slot import ImageItem
from ...utils import image_io
from .loading_overlay import LoadingOverlay
from .neon_button import NeonButton
from .option_group import steady_width
from . import photo_menu
from .photo_tile import PhotoClicks, PhotoLabel, fit
from . import sheet_host as sheets

# 허용 오차 폴백 — 값이 안 들어왔을 때만 쓴다.  **단일 출처는 config** 다
# (예전엔 리터럴 500 이 곳곳에 박혀 있어 기본값을 바꿔도 옛 값이 되살아났다).
_DFLT_TOL = config.DEFAULT_COORD_TOLERANCE
# 확정 토스트가 떠 있는 시간.  사진 정보 시트의 복사 토스트와 같은 값이다.
_TOAST_MS = 1800


_LIST_THUMB_PX = 56     # 좌측 ‘실패 목록’ 항목 썸네일 한 변(px).
_REF_PX = 320           # 좌측 기준 사진 기본 크기 — 후보를 3열로 놓으려고 줄였다(W51).
_CAND_PX = 165          # 우측 후보 타일 기본 크기(3열 기준)
_CAND_MAX_PX = 400      # 창을 키울 때 후보의 상한 — 중간 이미지(800px)를 흐리게 늘리지 않는다
_LIST_PANEL_W = 236     # 좌측 실패 목록 폭
_CAND_COLS = 3          # 후보 목표 열 수(폭이 모자라면 줄어든다)
_NAME_KEEP = 6          # 후보·목록 이름은 앞 6자만 보인다(전체는 툴팁)
_CAND_CAP_PX = 28       # 캡션 한 줄
_CAND_SCORE_PX = 28     # 사진 아래 % 한 줄


def _place_text(place) -> str:
    """후보의 자리 한 마디(``coords.place.Place`` 또는 None)."""
    if place is None:
        return i18n.KO.UNMATCHED_PLACE_NONE
    text = (i18n.KO.UNMATCHED_PLACE_SAME_FMT.format(dist=place.dist) if place.cells == 0 else
            i18n.KO.UNMATCHED_PLACE_NEXT if place.cells == 1 else
            i18n.KO.UNMATCHED_PLACE_FAR_FMT.format(n=place.cells))
    return i18n.KO.UNMATCHED_PLACE_UNSURE_FMT.format(place=text) if place.unsure else text


def _far(place) -> tuple:
    """[가까운 순] 의 차례 — 같은 die(거리 순) → 옆 die → 먼 die → 자리 모름."""
    if place is None:
        return (float("inf"), 0.0)
    return (place.cells, 0.0 if place.cells else place.dist)


def _short_name(name: str) -> str:
    """이름 앞 ``_NAME_KEEP`` 자 + '…' (짧으면 그대로)."""
    return name if len(name) <= _NAME_KEEP else name[:_NAME_KEEP] + "…"
# 크기 슬라이더 범위 (기준 사진 한 변, px) — 후보 타일은 비율로 파생 (#1).
_SIZE_MIN_PX = 250
_SIZE_MAX_PX = 700


_LOG = logging.getLogger("aoi.ui")
# `_lookup_or_compute_score` 가 '계산하다 실패했다' 를 알리는 표식 — None(재계산 불가로 제외)
# 과 구분한다.
_SCORE_FAILED = object()
# 후보가 이만큼 많으면 채점이 끝나기를 기다리게 하지 않는다 — 좌표가 있으면 가까운 순으로 먼저 다 보인다.
_MANY_CANDS = 300


# 채점 워커가 살아 있는 동안 파이썬 참조를 붙잡아 두는 곳 — 지역 변수로만 두면
# 함수가 끝나는 순간 GC 가 QThread 를 파괴해 "QThread: Destroyed while thread is
# still running" 으로 죽는다 (`pages/setup_page.py` 의 `_LIVE_DIE_SCANS` 와 같은 패턴).
_LIVE_SCORINGS: set = set()


class _CandidateScoring(QThread):
    """후보 점수를 **워커 스레드에서** 계산한다 (P-03).

    이 계산은 캐시에 없는 쌍마다 특징 추출 + 채점이라 후보 299장이면 초 단위다.
    GUI 스레드에서 돌던 때는 그동안 창이 통째로 굳었고, 진행을 보여 주려고
    콜백마다 ``processEvents`` 를 불러 **채점 도중에 사용자 입력이 재진입**할 수
    있었다(다른 항목을 클릭하면 렌더가 겹쳐 들어왔다).

    ``fn`` 은 다이얼로그의 바인딩된 ``_score_candidates`` 다 — **Qt 위젯을 전혀
    건드리지 않으므로** 워커에서 그대로 부를 수 있고, 다이얼로그가 먼저 파괴돼도
    안전하다.  건드리는 공유 상태는 셋뿐이다:

    - ``SlotScoreCache``(공유 캐시·``review_scores``) — 전 메서드가 자체 락을 든다.
    - ``pipeline`` — 전역 가변 상태를 만지지 않는다(디스크 특징 캐시는 파일 단위).
    - ``_pair_memo`` — **락 없는 평범한 dict** 다.  개별 get/set 이 원자적이고
      키가 ``(slot, ref, val)`` 로 완전 한정돼 있어 어느 세대가 써도 값이 같다
      (아래 ``_pair_memo`` 주석 참고).  락을 들었다고 적어 두었던 적이 있는데
      사실이 아니었다 — 새 상태를 여기 추가한다면 이 목록도 함께 고쳐라.

    ``token`` 은 늦게 도착한 옛 세대를 버리기 위한 번호다 — 사용자가 항목을
    연달아 넘기면 채점이 겹치는데, 옛 결과가 새 후보 그리드를 덮으면 안 된다."""

    class _Signals(QObject):
        progress = pyqtSignal(int, int)      # token, done
        done = pyqtSignal(int, object)       # token, list[(score, item)]

    def __init__(self, token: int, fn, cur, candidates: list,
                 allow_compute: bool) -> None:
        super().__init__()                  # 부모 없음(위 주석)
        self._token = token
        self._fn = fn
        self._cur = cur
        self._candidates = candidates
        self._allow_compute = allow_compute
        self.signals = self._Signals()

    def run(self) -> None:      # type: ignore[override]
        done = 0

        def _tick() -> None:
            # 25건마다만 보고한다 — 신호를 매 건 보내면 큐가 넘쳐 오히려 느려진다
            # (`similarity/slot_features.py` 와 같은 스로틀).
            nonlocal done
            done += 1
            if done % 25 == 0:
                self.signals.progress.emit(self._token, done)

        try:
            scored = self._fn(self._cur, self._candidates,
                              self._allow_compute, on_computed=_tick)
        except Exception:
            # 워커에서 예외가 새면 오버레이가 영영 '계산 중' 으로 남는다.
            scored = []
        self.signals.done.emit(self._token, scored)


class _NearScoring(QThread):
    """후보를 다 보인 채 **가까운 것부터** 유사도를 하나씩 채운다(후보가 많은 좌표 실행, 2026-12-31).

    다른 사진으로 가거나 창을 닫으면 :meth:`stop` — 도는 한 장만 마치고 끝난다.  아는 점수는 보관돼 있어
    돌아오면 남은 것만 이어서 잰다.  ``fn`` 은 ``_lookup_or_compute_score`` 다(Qt 를 만지지 않는다)."""

    scored = pyqtSignal(int, object, object)     # token, 후보 경로, 점수(_SCORE_FAILED = 실패)
    ended = pyqtSignal(int)                      # token — 끝까지 다 잰 때만

    def __init__(self, token: int, fn, cur, items: list) -> None:
        super().__init__()                       # 부모 없음(`start_detached`)
        self._token, self._fn, self._cur, self._items = token, fn, cur, items
        self._stop = threading.Event()

    def stop(self) -> None:
        self._stop.set()

    def run(self) -> None:      # type: ignore[override]
        self.setPriority(QThread.Priority.LowestPriority)      # 보고 고르시는 동안 화면이 먼저다
        for v in self._items:
            if self._stop.is_set():
                return
            self.scored.emit(self._token, v.path, self._fn(self._cur, v))
        self.ended.emit(self._token)


# ---------------------------------------------------------------------------


def _reuses_coord_scores(session_coord_mode: bool, allow_compute: bool,
                         fast_results, slot: str, ref_path: Path,
                         classical_refs=()) -> bool:
    """이 렌더가 **좌표 거리 점수를 그대로 재사용**하는가 (C-2).

    후보가 300장 이상이면 이 창은 CPU 재계산을 포기하고 선계산 결과
    (``_fast_results``)를 그대로 쓴다(:meth:`_score_candidates`).  좌표 매칭
    세션에서 그 값은 ``workers/coord_matcher`` 의 **거리 인코딩**이라
    (dist ≤ tol → 1-dist/tol, tol < dist ≤ 3tol → **음수** -(dist/tol))
    유사도 백분율로 찍으면 거짓 수치가 된다 — 실측 tol=200 µm 에서 480 µm 떨어진
    후보는 score −2.4 → 화면에 **"-240.0 %"** 로 나온다.

    ★ 그런데 **좌표 세션이라고 전부 거리 점수인 것은 아니다.**  좌표가 없는 ref 는
    ``coord_matcher`` 가 고전 유사도로 폴백 채점해 **같은** ``_fast_results`` 에
    넣는다(그 파일의 `_run` 폴백 구간).  그 값은 진짜 유사도라 %로 보여야 하는데
    한때 이 함수가 좌표 세션이면 무조건 True 를 내는 바람에 실측 0.83·0.61(=83%·
    61%)이 '계산 안 함' 으로 표시되고 요약에도 "좌표 거리 순" 이라고 거짓으로
    적혔다.  그래서 ``classical_refs``(= ``CoordScheduler.classical_refs``, 값이
    아니라 **출처 표식**)로 그 ref 들을 걸러낸다.

    Qt 없이 시험할 수 있도록 순수 함수로 분리한다(``_select_coord_candidates``
    ·``_match_neighbors`` 와 같은 처방)."""
    if not session_coord_mode or allow_compute:
        return False
    if (slot, Path(ref_path)) in (classical_refs or ()):
        return False                      # 고전 폴백이 매긴 진짜 유사도다.
    return bool((fast_results or {}).get((slot, Path(ref_path))))


def _load_full_pixmap_scaled(path: Path, size: int) -> QPixmap:
    """원본 파일을 그대로 디코드한 뒤 ``size`` 박스에 맞춰 축소.

    캐시된 썸네일/mid 가 아닌 ‘원본 화질’ 을 그대로 보고 싶을 때 사용 — JPEG
    압축이 한 번만 적용된 결과를 사용자가 보게 된다.  full pixmap 은 함수
    스코프 안에서만 살아 있다가 GC 되므로 메모리는 축소된 사본만 유지.
    """
    fallback = QPixmap(size, size)
    fallback.fill(QColor(theme.PANEL))
    try:
        full = QPixmap(str(path))
        if full.isNull():
            return fallback
        return full.scaled(
            size, size,
            Qt.AspectRatioMode.KeepAspectRatio,
            Qt.TransformationMode.SmoothTransformation,
        )
    except Exception:
        return fallback


class _CandidateTile(PhotoClicks, QFrame):
    """후보 사진 타일.

    - 클릭 = 선택(파란 테두리)만, 즉시 매칭하지 않는다 (#1a).
    - 더블클릭 · 우클릭 [크게 보기] = 좌우(기준·후보) 비교 크게보기 (#1e).
    - 이미지는 중간 이미지를 소스로(#1c), 슬라이더는 재디코드 없이 다시 맞춘다.
    """

    selected = pyqtSignal(object)          # ImageItem (클릭 선택)
    view_requested = pyqtSignal(object)    # ImageItem (크게보기)

    def __init__(self, item: ImageItem, score: float, parent=None,
                 *, size: int = _CAND_PX,
                 coord_mode: bool = False, tolerance: float = _DFLT_TOL,
                 score_unknown: bool = False) -> None:
        super().__init__(parent)
        self.item = item
        # None = 이 쌍의 점수 계산이 실패했다(0% 와 다르다 — `score_text` 가 따로 표기).
        self.score = None if score is None else float(score)
        # 점수가 '유사도' 가 아닐 때(좌표 거리 재사용, C-2) — 수치 대신 계산 안 함을
        # 표시한다.  정렬에는 그대로 쓴다(거리 오름차순 = 이 값 내림차순).
        self._score_unknown = bool(score_unknown)
        self._coord_mode = bool(coord_mode)
        self._tolerance = float(tolerance) if tolerance > 0 else _DFLT_TOL
        self._size = int(size)
        self._is_selected = False
        self.setObjectName("candTile")
        self.setProperty("role", "card-soft")
        self.init_clicks()                      # 우클릭 → 좌우 비교 크게보기 (#1e)
        self.setFixedSize(self._size + 16,
                          self._size + _CAND_CAP_PX + _CAND_SCORE_PX + 24)

        lay = QVBoxLayout(self)
        lay.setContentsMargins(8, 8, 8, 8)
        lay.setSpacing(4)

        self._img_label = PhotoLabel(item.path, self._size, parent=self, mid=True, fill=theme.PANEL)
        lay.addWidget(self._img_label, alignment=Qt.AlignmentFlag.AlignCenter)

        self._score_label = QLabel(self.score_text(), self)
        self._score_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._score_label.setFixedHeight(_CAND_SCORE_PX)   # 사진과 이름 사이에 또렷이
        # ★ 후보 유사도는 '합격 판정' 이 아니다 — 매치 검토 화면과 같은 중립색을 쓴다
        #   (성공색은 판정 칩 전용).
        self._score_label.setProperty("role", "tileScore")
        lay.addWidget(self._score_label)

        cap = QLabel(self)
        cap.setFixedHeight(_CAND_CAP_PX)
        cap.setAlignment(Qt.AlignmentFlag.AlignCenter)
        # 파일명 캡션 등급 — 썸네일 그리드와 같은 role 을 쓴다(대비·크기 한 자리에서).
        cap.setProperty("role", "fileCaption")
        cap.setWordWrap(False)
        cap.setText(_short_name(item.filename))
        cap.setToolTip(item.filename)
        self._cap = cap
        lay.addWidget(cap)
        self.rank = 0                           # 점수 순서에서 몇 번째 — [유사도 순] 으로 돌아올 자리
        self.place = None                       # 매칭 좌표로 본 자리(``coords.place.Place``)

    def show_place(self, place) -> None:
        """이름 줄 대신 지금 기준 사진에서 본 자리를 적는다(좌표로 매칭한 실행) — 파일명은 툴팁에."""
        self.place = place
        self._cap.setText(_place_text(place))
        unsure = "true" if place is not None and place.unsure else "false"
        if self._cap.property("unsure") != unsure:      # 후보가 많으면 타일마다 스타일을 다시 재는 값이 크다
            self._cap.setProperty("role", "tilePlace")
            self._cap.setProperty("unsure", unsure)
            self._cap.style().unpolish(self._cap)
            self._cap.style().polish(self._cap)

    def set_display_size(self, size: int) -> None:
        """슬라이더로 타일 크기 변경 (#1) — 재생성/재디코드 없이."""
        self._size = int(size)
        self.setFixedSize(self._size + 16,
                          self._size + _CAND_CAP_PX + _CAND_SCORE_PX + 24)
        self._img_label.set_side(self._size)

    def score_text(self) -> str:
        """타일·비교뷰가 함께 쓰는 점수 표기 — **한 곳에서만** 만든다.

        갈라 두면 타일은 '계산 안 함' 인데 크게보기 캡션만 거짓 백분율을
        띄우는 식으로 조용히 어긋난다 (C-2)."""
        if self._score_unknown:
            return i18n.KO.SCORE_NOT_COMPUTED
        if self.score is None:
            return i18n.KO.SCORE_FAILED
        return fmt_score(self.score, self._coord_mode, self._tolerance)

    def set_score(self, score: float, *, unknown: bool | None = None) -> None:
        """같은 슬롯 재사용 시 새 기준 사진 기준으로 점수만 갱신 (#1b)."""
        self.score = None if score is None else float(score)
        if unknown is not None:
            self._score_unknown = bool(unknown)
        self._score_label.setText(self.score_text())

    def set_selected(self, selected: bool) -> None:
        if selected == self._is_selected:
            return
        self._is_selected = bool(selected)
        theme.set_picked(self, self._is_selected)   # 고른 모양은 QSS 한 규칙(E1a · C8)

    # 더블클릭의 첫 누름이 이미 골랐다 — 고른 뒤 크게 보는 것은 괜찮다(현택님 2026-11-24).
    def on_click(self) -> None:
        self.selected.emit(self.item)

    def on_view(self) -> None:
        self.view_requested.emit(self.item)


class _RefPhoto(QLabel):
    """왼쪽 기준 사진 — 더블클릭 = 크게 보기(현택님 2026-11-24, 모든 사진과 같게)."""

    double_clicked = pyqtSignal()

    def mouseDoubleClickEvent(self, event):  # noqa: N802
        if event.button() == Qt.MouseButton.LeftButton:
            self.double_clicked.emit()
            event.accept()
            return
        super().mouseDoubleClickEvent(event)


# ---------------------------------------------------------------------------
class UnmatchedReviewDialog(QDialog):
    """매치 실패한 ref 들을 하나씩 검토해 신규 매칭을 만든다."""

    def __init__(self,
                 unmatched: list[MissEntry],
                 val_pool,
                 already_used_vals: Iterable[Path] = (),
                 score_cache=None,
                 fast_results: dict | None = None,
                 parent=None,
                 *,
                 coord_mode: bool = False,
                 tolerance: float = _DFLT_TOL,
                 review_scores=None,
                 coord_classical_refs=(),
                 match_coords: dict | None = None,
                 title_of=str) -> None:
        """``val_pool`` 키는 두 형태를 모두 지원:

        - ``(slot, side)`` → list[ImageItem]  : 후보 풀
        - ``slot``          → list[ImageItem]  : 단일 모드 호환 (side 무시)

        ``review_scores`` 는 이 창이 계산한 점수를 담을 **세션 수명 보관처**
        (``MatchPage._review_scores``).  주지 않으면 창 하나짜리 통을 만들어 쓰지만,
        그러면 창을 다시 열 때 전부 재계산하고 확정한 매치의 차순위가 사라진다
        (모듈 docstring 참고) — 실제 호출부(`result_page`)는 반드시 준다.
        ``coord_classical_refs`` 는 좌표 세션에서 **고전 유사도로 폴백 채점된**
        {(slot, ref_path)} 집합이다(C-2).
        ``match_coords`` 는 ``{"ref"|"val": {사진 경로: DefectCoord | None}}`` — 그 쪽 미매칭을 낸 방향의
        매칭이 비교한 좌표 사본이다.  없으면 자리는 모두 '자리 모름' 이다.
        """
        super().__init__(parent)
        self._unmatched = list(unmatched)
        self._title_of = title_of               # slot명 → 화면에 적을 웨이퍼 이름(WaferID · 슬롯 번호)
        # [눈으로 비교] 로 연 때 — 모두 견줄 수 없던 사진이면 창도 그렇게 부른다.
        self._cannot_only = bool(self._unmatched) and all(getattr(u, "cannot", "") for u in self._unmatched)
        # (slot, side) 또는 slot 키 모두 받아들이도록 통일.
        self._val_pool_keyed: dict = {}
        for k, v in (val_pool or {}).items():
            self._val_pool_keyed[k] = list(v)
        self._used_vals: set[Path] = {Path(p) for p in already_used_vals}
        self._score_cache = score_cache
        # 이 창이 직접 계산한 (slot, ref, val) → score 의 보관처.  공유 캐시와
        # **분리**하되 **세션 수명**이다(C-1, 모듈 docstring 참고).  읽기는 공유
        # 캐시 → 여기 순이라 표시되는 점수는 종전과 같다.
        if review_scores is None:
            # 주입이 없을 때만 만든다 — 여기서만 필요한 무거운 import 라 지연시킨다
            # (`_lookup_or_compute_score` 의 pipeline import 와 같은 처방).
            from ...similarity.slot_features import SlotScoreCache
            review_scores = SlotScoreCache()
        self._review_scores = review_scores
        # 좌표 세션에서 고전 유사도로 폴백 채점된 ref 들 — 점수 표기를 가른다 (C-2).
        self._coord_classical_refs = frozenset(coord_classical_refs or ())
        self._match_coords = match_coords or {}
        self._near = False                  # [가까운 순] 을 골랐나 — 다음 사진에도 이어진다(기본은 유사도 순)
        # 쌍당 캐시 조회 1회 (C-5) — `_count_recompute`·`_score_candidates`·
        # `_lookup_or_compute_score` 가 같은 쌍을 세 번 물어 `SlotScoreCache` 의
        # 락을 후보 1장당 3번 잡았다(후보 299장이면 897회).  렌더 세대마다 **새
        # dict 를 만들어** 메모가 한 화면 안에서만 살게 한다.
        # ★ 이것이 옛 세대의 쓰기를 막아 주지는 **않는다** — 워커는 호출 시점에
        #   `self._pair_memo` 를 다시 읽으므로 늦게 끝난 옛 세대도 새 dict 에 쓴다.
        #   키가 `(slot, ref, val)` 로 완전 한정돼 어느 세대가 써도 값이 같아
        #   무해하다(한때 "옛 세대가 덮지 않게" 라고 적혀 있었으나 사실이 아니다).
        self._pair_memo: dict[tuple, Optional[float]] = {}
        # 효율 모드 선계산 top-K {(slot, ref_path): [(val_path, score)]} — 후보 풀이
        # 300장 이상이면 CPU 재계산 대신 이걸 재사용한다 (#1).
        self._fast_results = fast_results or {}
        # 이 다이얼로그는 항상 이미지 유사도(pipeline.score)로 후보를 채점하므로
        # 좌표 거리가 아닌 유사도 백분율로 표시한다.
        self._coord_mode = False
        # ★ 위와 별개로 **세션이** 좌표로 매칭했는지는 기억해 둔다 — 그 경우에만
        #   "여기는 유사도 순" 이라고 알려 준다(U-18).  둘을 한 필드로 합치면
        #   점수 표기가 좌표 거리 형식으로 바뀌어 버린다.
        self._session_coord_mode = bool(coord_mode)
        self._by_distance = False           # 지금 후보의 점수가 좌표 거리인가(후보 300장 이상, C-2)
        # 채점 워커 (P-03) — 세대 번호로 늦게 온 옛 결과를 버린다.
        self._score_token = 0
        self._scoring: _CandidateScoring | None = None
        self._near_scoring: _NearScoring | None = None      # 후보를 보인 채 뒤에서 채우는 채점
        # 헤드리스(offscreen)에서는 동기로 채점한다 — 테스트가 `_render_current()`
        # 직후에 후보 타일을 검사하므로 한 틱 뒤로 미루면 성립하지 않는다.
        # (`widgets/zoom_window.py` 의 원본 로더가 쓰는 것과 같은 게이트.)
        import os
        self._sync_scoring = (
            os.environ.get("QT_QPA_PLATFORM", "") == "offscreen")
        self._tolerance = float(tolerance) if tolerance > 0 else _DFLT_TOL
        self._idx = 0
        # 사진 크기 (#1) — 슬라이더로 조절. 후보 타일은 비율로 파생.
        self._ref_px = _REF_PX
        self._cand_px = _CAND_PX
        # 기준 사진 원본(최대크기) 픽스맵 — 슬라이더 변경 시 재디코드 없이 재스케일.
        self._ref_source: QPixmap | None = None
        # 결과: 호출자가 다이얼로그가 끝난 뒤 가져갈 데이터.
        self.new_matches: list[MatchResult] = []
        self.resolved_refs: list[MissEntry] = []     # 매칭 찾음
        # 선택(파란 테두리) 보류 상태 — ref 인덱스 → 선택한 후보 (확정 전, #1a).
        self._pending: dict[int, ImageItem] = {}
        # 현재 후보 타일들 + 후보 집합 키(같은 슬롯 재사용 판단, #1b).
        self._cand_tiles: list[_CandidateTile] = []
        self._last_cand_key: tuple | None = None
        self._tile_by_path: dict = {}
        self._close_prompted = False
        # 확정 토스트를 지우는 타이머 — 첫 확정 때 만들어 재사용한다(`_show_toast`).

        # 닫는 즉시 C++ 위젯 해제 — 매번 열 때마다 부모에 누적되지 않도록.
        # exec() 직후엔 Python 측 new_matches/resolved_refs 접근이 여전히 안전.
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        self.setWindowTitle(
            (i18n.KO.CANNOT_REVIEW_TITLE if self._cannot_only else i18n.KO.UNMATCHED_REVIEW_TITLE).format(
                n=len(self._unmatched))
        )
        self.setModal(True)
        scr = (self.parent().screen() if self.parent() is not None
               and hasattr(self.parent(), "screen") else None) \
            or QApplication.primaryScreen()
        if scr is not None:
            g = scr.availableGeometry()
            self.resize(min(1400, int(g.width() * 0.92)),
                        min(900, int(g.height() * 0.88)))
        else:
            self.resize(1400, 900)
        # ★ 창 제어(최소화/최대화/F11) 헬퍼를 부르지 않는다 — 이 다이얼로그는
        #   별도 OS 창이 아니라 **메인 창 안의 시트**로 뜬다(widgets/sheet_host.py).
        #   최대화·전체화면은 메인 창이 담당한다.
        self._build()
        # 후보 풀이 작아(<300) 캐시 miss 를 그 자리에서 CPU 재계산할 때 띄우는 로딩 오버레이.
        # 다이얼로그 전체를 덮어 '계산 중'을 알린다(부모 위젯 size 추적).
        self._loading = LoadingOverlay(self)
        self._loading.cancel_requested.connect(self._on_scoring_cancel)
        self._scoring_ctx = None
        # ★ 첫 렌더를 여기서 부르지 **않는다.**  `_render_current` 는 원본 풀 디코드 +
        #   후보 점수 계산(캐시 miss 면 최대 299쌍의 extract+score)을 GUI 스레드에서
        #   동기로 수행하는데, 이 생성자는 `sheets.run(dlg)` 이 위젯을 show() 하기
        #   **전에** 끝나야 한다.  그래서 팝업이 뜨지도 않은 채 앱이 멈춘 것처럼
        #   보였고, 안에서 부르는 `show_overlay` 도 그려질 화면이 없어 무용지물이었다.
        #   표시 직후 한 틱 뒤로 미루면 시트가 먼저 뜨고 그 위에서 로딩이 보인다.
        self._first_render_done = False

    # ------------------------------------------------------------------
    def _build(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(16, 16, 16, 16)
        root.setSpacing(10)

        # 상단 진행 + 안내
        head = QHBoxLayout()
        self.progress_label = QLabel("", self)
        self.progress_label.setProperty("role", "slotHead")
        head.addWidget(self.progress_label)
        # 확정 결과를 알리는 자리 — 모달 대신 여기서 잠깐 뜬다.
        # ★ **늘어나는 여백보다 앞**에 둔다.  여백 뒤(버튼 바로 앞)에 두면 문구가
        #   붙는 순간 그 폭만큼 오른쪽 버튼 넷이 통째로 왼쪽으로 밀린다 — 150px 예약으로
        #   막을 수 없다(확정 문구는 250px 쯤 된다).  연속 확정을 하는 사용자에겐 커서
        #   아래에서 [확정]이 [닫기]로 바뀌는 셈이라 오클릭을 만든다.  여백 앞에 두면
        #   늘어나는 쪽은 여백이므로 버튼은 붙박이다(자리 예약이 따로 필요 없다).
        self._toast = QLabel("", self)
        self._toast.setProperty("role", "statusPass")
        head.addWidget(self._toast)
        head.addStretch(1)
        # 네비게이션 버튼
        self.btn_prev = NeonButton(i18n.KO.BTN_UNMATCHED_PREV, role="ghost")
        self.btn_prev.clicked.connect(self._go_prev)
        head.addWidget(self.btn_prev)
        # warn(주의색)은 예외 상태 경고 전용이다 — 다음 항목으로 넘어가는 단순 탐색에
        # 쓰면 '위험한 동작' 처럼 읽혀 클릭을 주저하게 한다([← 이전]과 짝을 맞춘다).
        self.btn_skip = NeonButton(i18n.KO.BTN_UNMATCHED_NEXT, role="ghost")
        self.btn_skip.clicked.connect(self._skip)
        head.addWidget(self.btn_skip)
        # 선택한 후보들을 실제 매칭으로 확정 (#1a) — 별도 액션.
        # ★ 고른 짝을 **모두** 확정한다(다른 사진에서 골라 둔 것까지) — 그래서 이름에
        #   고른 수를 달고, 고른 것이 없으면 끈다(`_refresh_list_colors`).
        self.btn_confirm = NeonButton(
            i18n.KO.BTN_UNMATCHED_CONFIRM_FMT.format(n=0), role="primary")
        self.btn_confirm.setEnabled(False)
        self.btn_confirm.clicked.connect(self._on_confirm)
        head.addWidget(self.btn_confirm)
        # [검토 종료] 는 두지 않는다 — 나가기는 제목줄 [닫기]·Esc 가 하고, 둘 다
        # `reject` 를 거쳐 미확정 선택을 묻는다(현택님 2026-11-24).
        root.addLayout(head)

        # 좌표로 매칭한 세션에서만 — 후보 순서의 기준이 좌표가 아님을 밝힌다 (U-18).
        # ★ 이건 접지 않는다.  '사용법' 이 아니라 점수의 뜻을 바로잡는 고지라서,
        #   숨기면 후보 순서를 좌표 거리로 오해한 채 판단하게 된다.
        if self._session_coord_mode:
            self.coord_note = QLabel(i18n.KO.UNMATCHED_REVIEW_COORD_NOTE, self)
            self.coord_note.setWordWrap(True)
            self.coord_note.setProperty("role", "muted")
            root.addWidget(self.coord_note)

        # 본문: 좌(실패 목록) + 중(기준 사진) + 우(후보 그리드)
        body = QHBoxLayout()
        body.setSpacing(16)

        # LIST: 매치 실패 ref 전체 목록 (#12) — 클릭하면 해당 항목으로 점프.
        list_panel = QFrame(self)
        list_panel.setProperty("role", "section")
        lpl = QVBoxLayout(list_panel)
        lpl.setContentsMargins(12, 12, 12, 12)
        lpl.setSpacing(6)
        list_title = QLabel(i18n.KO.STAT_CANNOT if self._cannot_only else i18n.KO.UNMATCHED_FAIL_LIST_TITLE, list_panel)
        list_title.setProperty("role", "paneTitle")
        lpl.addWidget(list_title)
        self.fail_list = QListWidget(list_panel)
        self.fail_list.setIconSize(QSize(_LIST_THUMB_PX, _LIST_THUMB_PX))
        self.fail_list.setProperty("role", "pickList")
        self.fail_list.itemClicked.connect(self._on_list_item_clicked)
        lpl.addWidget(self.fail_list, stretch=1)
        list_panel.setFixedWidth(_LIST_PANEL_W)
        body.addWidget(list_panel)
        # display-row → self._unmatched 인덱스 매핑 (#14 분리 정렬용).
        self._row_to_idx: dict[int, int] = {}
        self._idx_to_row: dict[int, int] = {}
        self._populate_list()

        # LEFT: 기준 사진
        left = QFrame(self)
        left.setProperty("role", "section")
        ll = QVBoxLayout(left)
        ll.setContentsMargins(12, 12, 12, 12)
        ll.setSpacing(6)
        ref_title = QLabel(i18n.KO.PANEL_MATCH_REF, left)
        ref_title.setProperty("role", "paneTitle")
        ref_title.setAlignment(Qt.AlignmentFlag.AlignCenter)
        ll.addWidget(ref_title)
        self._ref_title = ref_title          # 검증 쪽 미매칭이면 문구가 바뀐다
        self.ref_filename = QLabel("", left)
        self.ref_filename.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.ref_filename.setProperty("role", "mutedPad2")
        self.ref_filename.setWordWrap(True)
        ll.addWidget(self.ref_filename)
        self.ref_img = _RefPhoto(left)
        self.ref_img.setFixedSize(self._ref_px, self._ref_px)
        self.ref_img.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.ref_img.setProperty("role", "photoFrame")
        # 더블클릭 · 우클릭 ‘크게 보기’ — 후보와 동일한 좌우 비교 창을 열되, 기준 사진은 가장
        # 유사도가 높은 후보부터(start=0) 보여준다 (#13).
        self.ref_img.double_clicked.connect(lambda: self._open_compare(0, self.ref_img))
        self.ref_img.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.ref_img.customContextMenuRequested.connect(self._on_ref_context_menu)
        ll.addWidget(self.ref_img, alignment=Qt.AlignmentFlag.AlignCenter)
        ll.addStretch(1)
        self._left_panel = left
        left.setFixedWidth(self._ref_px + 40)
        body.addWidget(left)

        # RIGHT: 후보 그리드 (스크롤)
        right = QFrame(self)
        right.setProperty("role", "section")
        rl = QVBoxLayout(right)
        rl.setContentsMargins(12, 12, 12, 12)
        rl.setSpacing(6)
        cand_head = QHBoxLayout()
        cand_title = QLabel(i18n.KO.PANEL_MATCH_CANDIDATES, right)
        cand_title.setProperty("role", "paneTitle")
        cand_head.addWidget(cand_title)
        self._cand_title = cand_title
        # '검증 장비 후보' 옆 '크게 보기' — 선택 후보(없으면 1순위)부터 좌우 비교.
        self.btn_zoom_cand = NeonButton(i18n.KO.BTN_VIEW_LARGER, role="ghost")
        self.btn_zoom_cand.setProperty("grade", "soft")       # 아래 [유사도 순] 과 같은 높이
        self.btn_zoom_cand.clicked.connect(self._open_compare_selected)
        cand_head.addWidget(self.btn_zoom_cand)
        cand_head.addStretch(1)
        rl.addLayout(cand_head)
        self.candidates_summary = QLabel("", right)
        self.candidates_summary.setProperty("role", "mutedPad2")
        count_row = QHBoxLayout()
        count_row.setSpacing(6)
        count_row.addWidget(self.candidates_summary)
        if self._session_coord_mode:
            self.btn_order_sim = NeonButton(i18n.KO.UNMATCHED_ORDER_SIM, role="ghost")
            self.btn_order_near = NeonButton(i18n.KO.UNMATCHED_ORDER_NEAR, role="ghost")
            for b, near in ((self.btn_order_sim, False), (self.btn_order_near, True)):
                b.setProperty("grade", "soft")
                b.setCheckable(True)
                b.clicked.connect(lambda _on=False, n=near: self._on_order(n))
                count_row.addWidget(b)
            self._show_order(False, known=False)
        count_row.addStretch(1)
        rl.addLayout(count_row)
        self._scroll = QScrollArea(right)
        self._scroll.setWidgetResizable(True)
        self._scroll.setFrameShape(QScrollArea.Shape.NoFrame)
        self._host = QWidget()
        self._grid = QGridLayout(self._host)
        self._grid.setContentsMargins(4, 4, 4, 4)
        self._grid.setSpacing(10)
        self._grid.setAlignment(Qt.AlignmentFlag.AlignTop | Qt.AlignmentFlag.AlignHCenter)
        self._scroll.setWidget(self._host)
        rl.addWidget(self._scroll, stretch=1)
        body.addWidget(right, stretch=1)

        root.addLayout(body, stretch=1)

    # ------------------------------------------------------------------
    def _clear_grid(self) -> None:
        while self._grid.count():
            it = self._grid.takeAt(0)
            w = it.widget()
            if w is not None:
                w.deleteLater()

    # ------------------------------------------------------------------
    @staticmethod
    def _is_cancelled(entry: MissEntry) -> bool:
        """‘매칭 취소’ 로 발생한 실패인지 (#14).

        문자열은 `i18n.KO.CANCELLED_NOTE_MARK` 한 곳에서만 정의한다(양쪽에 하드코딩하면
        조용히 갈라진다).

        ⚠ **지금 이 표시를 note 에 남기는 생산자는 없다.**  옛 주석은 `result_page` 를
        가리켰지만 `result_page._on_review_matches` 는 저장소에 존재하지 않고, note 를
        쓰는 곳은 NOTE_UNMATCHED / NOTE_UNMATCHED_BY_USER 둘뿐이라 둘 다 이 표식을 담지
        않는다 — 즉 이 판정은 항상 False 이고 아래 구분선도 그려지지 않는다.  소비자만
        살아 있는 **휴면 경로**다(근거·판단은 `i18n/ko.py` 의 CANCELLED_NOTE_MARK 주석,
        회귀 가드는 `dev/tests/test_unmatched_cancelled_order.py`)."""
        return i18n.KO.CANCELLED_NOTE_MARK in (getattr(entry, "note", "") or "")

    def _display_order(self) -> tuple[list[int], list[int]]:
        """리스트에 표시할 ``self._unmatched`` 인덱스 순서 (#14).

        ``(normal, cancelled)`` 두 인덱스 리스트를 돌려준다 — 일반 매치 실패가
        먼저, 그 다음 ‘매칭 취소’ 항목.  ``self._unmatched`` 자체는 재정렬하지
        않고(인덱싱 보존) 표시 순서만 만든다.  매치 확정된 항목은 목록에서
        제외한다(확정 시 사라지게).
        """
        # 확정한 기준 사진을 한 번 집합으로 — 항목마다 확정 목록 전체를 다시 훑으면 [확정] 할수록
        # 느려졌다(최적화 검토 A5).  Path 의 같음 · 해시는 같은 규칙(Windows 대소문자)이라 결과가 같다.
        # `_entry_resolved` 는 그대로 둔다 — `_finalize_pending` 은 도는 중에 목록이 늘어난다.
        done = {(r.slot, Path(r.path)) for r in self.resolved_refs}
        normal, cancelled = [], []
        for i, e in enumerate(self._unmatched):
            if (e.slot, Path(e.path)) in done:
                continue
            (cancelled if self._is_cancelled(e) else normal).append(i)
        return normal, cancelled

    def _entry_resolved(self, idx: int) -> bool:
        """해당 인덱스의 ref 가 신규 매칭으로 확정됐는지 (#12 진행 표시)."""
        if idx < 0 or idx >= len(self._unmatched):
            return False
        e = self._unmatched[idx]
        ep = Path(e.path)
        for r in self.resolved_refs:
            if r.slot == e.slot and Path(r.path) == ep:
                return True
        return False

    def _list_label(self, idx: int) -> str:
        """파일명 앞 6자 + 슬롯 2줄.  (확정 항목은 목록에서 빠지므로 ✓ 표시는 없다.)

        ★ 슬롯 태그만 적던 시절엔 같은 슬롯의 실패가 여러 장일 때 항목들이 **같은
          이름**으로 보여, 특정 사진으로 돌아가려면 썸네일을 육안 대조하거나 항목마다
          호버해 툴팁을 봐야 했다.  파일명은 앞 6자만 보이고(전체
          이름은 툴팁이 계속 보여 준다) 슬롯은 전체를 적는다."""
        entry = self._unmatched[idx]
        # 번호는 다음 줄로 — 한 줄이면 가로 스크롤이 생기고, 목록을 넓히면 1264px 창에서 후보가 3열에서 2열이 된다.
        name = self._title_of(entry.slot).replace("(#", "\n(#", 1)
        return f"{_short_name(Path(entry.path).name)}\n{name}"

    def _populate_list(self) -> None:
        """전체 실패 목록을 채운다 — 일반 → 구분선 → 매칭 취소 (#12/#14)."""
        if not hasattr(self, "fail_list"):
            return
        self.fail_list.blockSignals(True)
        self.fail_list.clear()
        self._row_to_idx.clear()
        self._idx_to_row.clear()
        normal, cancelled = self._display_order()

        def _add_entry_row(idx: int) -> None:
            row = self.fail_list.count()
            it = QListWidgetItem(self._list_label(idx))
            # 파일명 텍스트 대신 작은 썸네일로 표시 — 파일명은 툴팁으로.
            path = Path(self._unmatched[idx].path)
            thumb = image_io.load_thumb_qpixmap(path, _LIST_THUMB_PX)
            icon = QIcon()
            for mode in (QIcon.Mode.Normal, QIcon.Mode.Selected):   # 골라도 사진 색은 그대로
                icon.addPixmap(thumb, mode)
            it.setIcon(icon)
            it.setToolTip(str(path))
            self.fail_list.addItem(it)
            self._row_to_idx[row] = idx
            self._idx_to_row[idx] = row

        for idx in normal:
            _add_entry_row(idx)

        if cancelled:
            # 구분선/헤더 — 선택 불가, 클릭해도 점프하지 않음.
            sep = QListWidgetItem(i18n.KO.UNMATCHED_CANCELLED_SEPARATOR)
            sep.setFlags(Qt.ItemFlag.NoItemFlags)
            sep.setForeground(QColor(theme.DANGER))
            self.fail_list.addItem(sep)
            for idx in cancelled:
                _add_entry_row(idx)

        self.fail_list.blockSignals(False)

    def _sync_list_selection(self) -> None:
        """현재 ``self._idx`` 항목을 리스트에서 강조 + 라벨 갱신 (#12)."""
        if not hasattr(self, "fail_list"):
            return
        # 진행 상태(✓)가 바뀌었을 수 있으므로 라벨을 모두 새로 그린다.
        self.fail_list.blockSignals(True)
        for row in range(self.fail_list.count()):
            idx = self._row_to_idx.get(row)
            if idx is None:
                continue          # 구분선 행
            self.fail_list.item(row).setText(self._list_label(idx))
        row = self._idx_to_row.get(self._idx)
        if row is not None:
            self.fail_list.setCurrentRow(row)
        else:
            self.fail_list.clearSelection()
        self.fail_list.blockSignals(False)
        self._refresh_list_colors()

    def _refresh_list_colors(self) -> None:
        """후보를 선택(보류)한 ref 는 실패 목록에서 파일명을 강조색으로 표시 (#4).

        위 [고른 짝 확정 (n)] 의 수 · 켜짐도 여기서 맞춘다 — 고른 것이 바뀌는 곳은
        모두 이 함수를 거친다."""
        if not hasattr(self, "fail_list"):
            return
        n = len(self._pending)
        self.btn_confirm.setText(i18n.KO.BTN_UNMATCHED_CONFIRM_FMT.format(n=n))
        self.btn_confirm.setEnabled(n > 0)
        for row in range(self.fail_list.count()):
            idx = self._row_to_idx.get(row)
            if idx is None:
                continue                              # 구분선 행.
            item = self.fail_list.item(row)
            if idx in self._pending:
                item.setForeground(QColor(theme.ACCENT))
            else:
                item.setForeground(QColor(theme.INK2))

    def _on_list_item_clicked(self, item: QListWidgetItem) -> None:
        row = self.fail_list.row(item)
        idx = self._row_to_idx.get(row)
        if idx is None:
            return                # 구분선/헤더 클릭은 무시.
        self._idx = idx
        self._render_current()

    # ------------------------------------------------------------------
    def _current(self) -> Optional[MissEntry]:
        if self._idx < 0 or self._idx >= len(self._unmatched):
            return None
        return self._unmatched[self._idx]

    def _render_current(self) -> None:
        # 리스트 강조/진행 표시를 항상 현재 idx 와 동기화 (#12).
        self._sync_list_selection()
        cur = self._current()
        if cur is None:
            return

        # ★ 진행 글 · 이전/다음은 **목록의 행** 기준이다.  내부 번호(`_idx`)는 확정해
        #   목록에서 빠진 사진까지 세어 "3 / 10" 의 10 이 목록(9장)과 달랐다.
        rows = self._entry_rows()
        row = self._idx_to_row.get(self._idx)
        k = rows.index(row) + 1 if row in rows else 1
        self.progress_label.setText(
            i18n.KO.UNMATCHED_REVIEW_PROGRESS_FMT.format(
                left=len(rows), k=k, slot=self._title_of(cur.slot),
            )
        )
        self.btn_prev.setEnabled(k > 1)
        self.btn_skip.setEnabled(k < len(rows))
        # 교차검증의 검증 쪽 미매칭은 왼쪽이 검증 사진, 후보가 기준 사진이다.
        on_val = cur.side == "val"
        self._ref_title.setText(i18n.KO.PANEL_MATCH_REF_REVERSE if on_val
                                else i18n.KO.PANEL_MATCH_REF)
        self._cand_title.setText(i18n.KO.PANEL_MATCH_CANDIDATES_REVERSE if on_val
                                 else i18n.KO.PANEL_MATCH_CANDIDATES)
        self.ref_filename.setText(Path(cur.path).name)

        # 현재 슬라이더 크기를 ref 패널에 반영 (#1).
        self.ref_img.setFixedSize(self._ref_px, self._ref_px)
        self._left_panel.setFixedWidth(self._ref_px + 40)
        # 기준 사진 — 원본을 최대 크기로 한 번만 디코드해 보관하고, 현재 크기로
        # 재스케일해 표시 (슬라이더 변경 시 재디코드 없이 재사용).
        self._ref_source = _load_full_pixmap_scaled(Path(cur.path), _SIZE_MAX_PX)
        self.ref_img.setPixmap(fit(self._ref_source, self._ref_px, self._ref_px, self.devicePixelRatioF()))

        # 후보 = 같은 슬롯의 val_pool 중 (a) 이미 다른 매칭에 쓰이지 않은 항목.
        pool = (self._val_pool_keyed.get((cur.slot, cur.side))
                or self._val_pool_keyed.get(cur.slot)
                or [])
        candidates = [
            v for v in pool
            if Path(v.path) not in self._used_vals
        ]
        cand_key = (cur.slot, frozenset(Path(v.path) for v in candidates))
        # 새 세대 — 아직 돌고 있는 옛 채점의 결과는 이 번호가 달라 버려진다.
        self._score_token += 1
        token = self._score_token
        self._stop_near_scoring()
        # 쌍당 조회 1회(C-5)의 메모는 **세대마다 새로** 시작한다.
        self._pair_memo = {}
        scored: list[tuple[float, ImageItem]] = []
        coord_reuse = False
        if candidates:
            # 후보 풀이 300장 이상이면 기다리게 하지 않는다 (#1):
            #   · 좌표로 견줄 수 있으면 가까운 순으로 **모두** 보이고 유사도는 뒤에서 채운다
            #     (좌표 실행은 이웃이 없는 사진의 선계산이 빈 목록이라 후보가 0장이었다).
            #   · 아니면 선계산 점수를 그대로 쓴다.  그것도 없을 때만 아래 로딩([중지] 있음)으로 계산한다.
            many = len(candidates) >= _MANY_CANDS
            if many and self._has_places(cur, candidates):
                known = [(self._known_score(cur.slot, Path(cur.path), Path(v.path)), v)
                         for v in candidates]
                missing = any(s is None for s, _v in known)
                self._apply_scored(token, cur, cand_key, known, fill_later=missing)
                if missing:
                    self._start_near_scoring(token, cur)
                return
            allow_compute = not many or not self._has_precomputed(cur, candidates)
            # 그 재사용이 **좌표 거리 점수**면 유사도 %로 찍지 않는다 (C-2).
            coord_reuse = _reuses_coord_scores(
                self._session_coord_mode, allow_compute, self._fast_results,
                cur.slot, Path(cur.path), self._coord_classical_refs)
            # 캐시에 없어 **실제로 다시 계산**해야 하는 후보 수를 먼저 센다 — 0 이면
            # 로딩을 띄우지 않고(즉시), >0 이면 로딩 오버레이로 진행을 보여준다 (#로딩).
            need = self._count_recompute(cur, candidates) if allow_compute else 0
            if need > 0 and not self._sync_scoring:
                # 무거운 쪽 — 워커에 넘기고 그리기는 결과가 올 때 이어서 한다 (P-03).
                # (이 경로는 allow_compute=True 뿐이라 점수는 항상 유사도다.)
                self._loading.show_overlay(i18n.KO.LOAD_SCORING, cancelable=True)
                self._loading.set_progress(0, need, i18n.KO.LOAD_SCORING)
                self._scoring_ctx = (cur, cand_key, candidates)
                self._start_scoring(token, cur, candidates, allow_compute,
                                    need, cand_key)
                return
            QApplication.setOverrideCursor(QCursor(Qt.CursorShape.WaitCursor))
            try:
                scored = self._score_candidates(cur, candidates, allow_compute)
            finally:
                QApplication.restoreOverrideCursor()
        self._apply_scored(token, cur, cand_key, scored,
                           score_unknown=coord_reuse)

    # ------------------------------------------------------------------
    def _has_places(self, cur: MissEntry, candidates: list) -> bool:
        """이 사진과 후보의 자리를 매칭 좌표로 견줄 수 있는가(하나라도)."""
        coords = self._match_coords.get(cur.side) or {}
        here = coords.get(Path(cur.path)) if self._session_coord_mode else None
        return here is not None and any(
            place_of(here, coords.get(Path(v.path))) is not None for v in candidates)

    def _has_precomputed(self, cur: MissEntry, candidates: list) -> bool:
        """점수 없이도 보일 후보가 있는가 — 선계산 목록이나 점수 캐시에."""
        ref_path = Path(cur.path)
        paths = {Path(v.path) for v in candidates}
        if any(Path(vp) in paths
               for vp, _s in self._fast_results.get((cur.slot, ref_path)) or ()):
            return True
        return any(self._known_score(cur.slot, ref_path, p) is not None for p in paths)

    def _start_near_scoring(self, token: int, cur: MissEntry) -> None:
        """점수가 비어 있는 타일을 **화면 순서대로** 뒤에서 채운다."""
        w = _NearScoring(token, self._lookup_or_compute_score, cur,
                         [t.item for t in self._cand_tiles if t.score is None])
        w.scored.connect(self._on_near_scored)
        w.ended.connect(self._on_near_ended)
        self._near_scoring = w
        start_detached(w, _LIVE_SCORINGS)

    def _on_near_scored(self, token: int, path, score) -> None:
        if token != self._score_token:
            return                                # 다른 사진으로 갔다 — 옛 사진의 점수다
        t = self._tile_by_path.get(path)
        if t is not None:
            t.set_score(None if score is _SCORE_FAILED else score, unknown=False)

    def _on_near_ended(self, token: int) -> None:
        """다 쟀다 — 이제 [유사도 순] 도 고를 수 있다.  보시던 순서는 그대로 둔다."""
        if token != self._score_token:
            return
        self._near_scoring = None
        order = sorted(self._cand_tiles, key=lambda t: (t.score is None, -(t.score or 0.0)))
        for i, t in enumerate(order):
            t.rank = i
        self._by_distance = False
        self._show_order(True, known=True)

    def _stop_near_scoring(self) -> None:
        w, self._near_scoring = self._near_scoring, None
        if w is not None:
            w.stop()

    def _start_scoring(self, token: int, cur: MissEntry, candidates: list,
                       allow_compute: bool, need: int, cand_key: tuple) -> None:
        """채점 워커를 띄운다 — 결과가 오면 `_on_scoring_done` 이 이어서 그린다."""
        worker = _CandidateScoring(token, self._score_candidates, cur,
                                   candidates, allow_compute)
        worker.signals.progress.connect(
            lambda tk, done, n=need: self._on_scoring_progress(tk, done, n))
        worker.signals.done.connect(
            lambda tk, scored, c=cur, k=cand_key:
                self._on_scoring_done(tk, c, k, scored))
        self._scoring = worker
        start_detached(worker, _LIVE_SCORINGS)

    def _on_scoring_cancel(self) -> None:
        """L11 [중지] — 계산을 버리고 아는 점수만으로 후보 목록을 그린다(못 매긴 후보는 점수 없음)."""
        ctx, self._scoring_ctx = self._scoring_ctx, None
        if self._scoring is None or ctx is None:
            return
        cur, cand_key, candidates = ctx
        self._score_token += 1
        self._scoring = None
        self._loading.hide_overlay()
        self._pair_memo = {}
        scored = [(self._known_score(cur.slot, Path(cur.path), Path(v.path)), v)
                  for v in candidates]
        self._apply_scored(self._score_token, cur, cand_key, scored)

    def _on_scoring_progress(self, token: int, done: int, need: int) -> None:
        if token != self._score_token:
            return
        self._loading.set_progress(done, need, i18n.KO.LOAD_SCORING)

    def _on_scoring_done(self, token: int, cur: MissEntry, cand_key: tuple,
                         scored: list) -> None:
        """워커가 끝났다 — **최신 세대만** 그린다(옛 결과는 조용히 버린다)."""
        if token != self._score_token:
            return
        self._scoring = None
        self._loading.hide_overlay()
        self._apply_scored(token, cur, cand_key, scored)

    # ------------------------------------------------------------------
    def _apply_scored(self, token: int, cur: MissEntry, cand_key: tuple,
                      scored: list, *, score_unknown: bool = False,
                      fill_later: bool = False) -> None:
        """점수가 나온 뒤의 그리기 — 동기·워커 두 경로가 함께 쓴다.

        ``score_unknown`` 이면 점수가 유사도가 아니므로(좌표 거리 재사용, C-2)
        수치 대신 '계산 안 함' 을 보여 준다.  정렬은 그대로다.
        ``fill_later`` 면 점수 없는 후보는 뒤에서 채울 것이라 '계산 안 함' 이고, 다 찰 때까지 가까운 순이다."""
        if token != self._score_token:
            return
        # 계산에 실패한 후보(점수 None)는 실제 점수들 뒤로 보낸다.
        scored = sorted(scored, key=lambda x: (x[0] is not None, x[0] or 0.0),
                        reverse=True)
        self._by_distance = (score_unknown or fill_later) and bool(scored)      # 점수가 곧 좌표 거리 — 유사도 순은 없다(C-2)
        if not scored:
            self._clear_grid()
            self._cand_tiles = []
            self._last_cand_key = None
            empty = QLabel(i18n.KO.UNMATCHED_REVIEW_NO_CANDIDATES, self._host)
            empty.setProperty("role", "mutedPad")
            self._grid.addWidget(empty, 0, 0)
            self.candidates_summary.setText(i18n.KO.UNMATCHED_CAND_NONE)
            if self._session_coord_mode:
                self._show_order(False, known=False)
            return

        if cand_key == self._last_cand_key and self._cand_tiles:
            # 같은 슬롯 → 이미지 재로딩 없이 점수만 갱신 후 재정렬 (#1b).
            by_path = {t.item.path: t for t in self._cand_tiles}
            ordered: list[_CandidateTile] = []
            for s, v in scored:
                t = by_path.get(v.path)
                if t is None:
                    continue
                t.set_score(s, unknown=score_unknown or (fill_later and s is None))
                ordered.append(t)
            self._cand_tiles = ordered
        else:
            # 후보 집합이 달라졌으면 새로 빌드.
            self._clear_grid()
            self._cand_tiles = []
            for s, v in scored:
                tile = _CandidateTile(v, s, parent=self._host,
                                      size=self._cand_px,
                                      coord_mode=self._coord_mode,
                                      tolerance=self._tolerance,
                                      score_unknown=score_unknown or (fill_later and s is None))
                tile.selected.connect(self._on_tile_selected)
                tile.view_requested.connect(self._on_tile_view)
                self._cand_tiles.append(tile)
            self._last_cand_key = cand_key
            self._tile_by_path = {t.item.path: t for t in self._cand_tiles}

        fmt = (i18n.KO.UNMATCHED_CAND_COUNT_PLAIN_FMT if self._session_coord_mode
               else i18n.KO.UNMATCHED_CAND_COUNT_FMT)
        self.candidates_summary.setText(fmt.format(n=len(self._cand_tiles)))
        if self._session_coord_mode:
            coords = self._match_coords.get(cur.side) or {}
            here = coords.get(Path(cur.path))
            for i, t in enumerate(self._cand_tiles):
                t.rank = i
                t.show_place(place_of(here, coords.get(Path(t.item.path))))
            self._sort_tiles()
        # 현재 ref 의 선택(보류) 상태를 테두리로 반영 (#1a).
        sel = self._pending.get(self._idx)
        for t in self._cand_tiles:
            t.set_selected(sel is not None and t.item.path == sel.path)
        self._relayout_candidates()
        # 다음 사진으로 넘어오면 스크롤 최상단 복귀 (#1d).
        self._scroll.verticalScrollBar().setValue(0)

    # ------------------------------------------------------------------
    # 후보 순서 — 유사도 순(기본) · 가까운 순(좌표로 매칭한 실행만)
    # ------------------------------------------------------------------
    def _on_order(self, near: bool) -> None:
        self._near = near

        def change() -> None:
            self._sort_tiles()
            self._relayout_candidates()
            self._scroll.verticalScrollBar().setValue(0)
        motion.swap_over(self._scroll, change)

    def _sort_tiles(self) -> None:
        known = any(t.place is not None for t in self._cand_tiles)
        near = known and (self._near or self._by_distance)
        self._cand_tiles.sort(key=lambda t: (_far(t.place) if near else (), t.rank))
        self._show_order(near or self._by_distance, known=known)

    def _show_order(self, near: bool, *, known: bool) -> None:
        """버튼과 위 안내를 **지금 실제 순서**에 맞춘다 — 자리를 하나도 모르는 사진에서는 [가까운 순] 을 끈다."""
        self.btn_order_sim.setChecked(not near)
        self.btn_order_near.setChecked(near)
        self.btn_order_sim.setEnabled(not self._by_distance)
        self.btn_order_near.setEnabled(known or near)
        self.coord_note.setText(i18n.KO.UNMATCHED_REVIEW_NEAR_NOTE if near
                                else i18n.KO.UNMATCHED_REVIEW_COORD_NOTE)

    # ------------------------------------------------------------------
    def _relayout_candidates(self) -> None:
        """viewport 폭에 맞춰 후보 열 수를 계산해 기존 타일을 재배치.

        목표는 ``_CAND_COLS``(3)열이고, 창이 좁으면 타일을 줄여 **최소 2열**은
        유지한다(가로 스크롤 없음).  타일 위젯은 재사용(재생성/재디코드 없음)."""
        if not self._cand_tiles:
            return
        while self._grid.count():
            self._grid.takeAt(0)
        spacing = self._grid.spacing()
        margins = 8                      # 그리드 좌우 contentsMargins(4+4)
        frame = 16                       # 타일 1개의 chrome (set_display_size: size+16)
        vp = steady_width(self._scroll)

        def side(n: int) -> int:         # n 열이 들어가는 최대 타일 한 변
            return (vp - margins - spacing * (n - 1)) // n - frame

        display_px = max(60, min(self._cand_px, side(2)))
        # 열 수는 세로 막대가 없을 때의 폭으로 센다 — 막대 폭(8 px) 때문에 한 열이 줄지 않게, 그만큼은 타일이 줄어든다.
        full = self._scroll.maximumViewportSize().width()
        cols = max(2, min(_CAND_COLS, (full - margins + spacing) // (display_px + frame + spacing)))
        display_px = max(60, min(display_px, side(cols)))
        for t in self._cand_tiles:
            if t._size != display_px:
                t.set_display_size(display_px)
            t.setVisible(True)
        for i, t in enumerate(self._cand_tiles):
            self._grid.addWidget(t, i // cols, i % cols)
        # 자리를 지금 잡는다 — 다음 이벤트까지 두면 새 타일이 모두 왼쪽 위에 겹친 채 한 번 그려져, 안 보이는
        # 수백 장까지 사진을 읽느라 보이는 9장이 맨 나중에 떴다(325장: 3.3초 → 0.4초).
        QApplication.sendEvent(self._scroll, QEvent(QEvent.Type.LayoutRequest))

    def _fit_photos(self) -> None:
        """창 크기에 맞춰 기준 사진과 후보 사진을 함께 키운다(기본 크기보다 작아지지는 않는다)."""
        # 사진 밖의 폭: 창 여백 32 · 목록 · 칸 사이 32 · 기준 칸 여백 40 · 후보 칸(여백 24+8 · 타일 간격 20 ·
        # 타일 테두리 16×3 · 스크롤 막대 8).
        free = self.width() - (32 + _LIST_PANEL_W + 32 + 40 + 24 + 8 + 20 + 16 * _CAND_COLS + 8)
        ratio = _REF_PX / _CAND_PX
        ref = int(free / (_CAND_COLS + ratio) * ratio)
        ref = max(_REF_PX, min(ref, _SIZE_MAX_PX, self.height() - 220))    # 220 = 머리·제목·파일명·여백
        self._cand_px = max(_CAND_PX, min((free - ref) // _CAND_COLS, _CAND_MAX_PX))
        if ref == self._ref_px:
            return
        self._ref_px = ref
        self.ref_img.setFixedSize(ref, ref)
        self._left_panel.setFixedWidth(ref + 40)
        if self._ref_source is not None:
            self.ref_img.setPixmap(fit(self._ref_source, ref, ref, self.devicePixelRatioF()))

    def resizeEvent(self, event):  # noqa: N802
        super().resizeEvent(event)
        self._fit_photos()
        self.layout().activate()          # 후보 칸 폭이 정해진 뒤에 열을 센다
        self._relayout_candidates()

    def showEvent(self, event):  # noqa: N802
        """시트가 **뜬 뒤에** 첫 사진을 렌더한다(생성자에서 하지 않는다).

        첫 렌더는 후보 점수 계산까지 포함해 수 초가 걸릴 수 있다.  생성자에서 하면
        `sheets.run` 이 show() 하기 전이라 팝업 없이 앱이 멈춘 것처럼 보였다.
        한 틱 뒤로 미뤄 시트를 먼저 그리고, 그 위에서 기존 LoadingOverlay 가
        정상적으로 보이게 한다."""
        super().showEvent(event)
        if self._first_render_done:
            return
        self._first_render_done = True
        QTimer.singleShot(0, self._render_first_if_alive)

    def _render_first_if_alive(self) -> None:
        """지연 첫 렌더 — 그 사이 창이 닫혔으면 조용히 포기한다."""
        try:
            if not self.isVisible():
                return
            self._render_current()
        except RuntimeError:
            pass                      # 이미 파괴된 C++ 객체

    # ------------------------------------------------------------------
    def _known_score(self, slot: str, ref_path: Path, val_path: Path):
        """이 쌍에 대해 **이미 아는 점수** (없으면 None).

        읽는 순서는 공유 ``SlotScoreCache``(Stage 2 가 채운 값) → 실패 검토가
        계산해 둔 값 — 종전에 둘이 한 통에 들어 있던 때와 **같은 값이 나온다**
        (C-1).  조회 결과는 렌더 세대 동안 기억해 쌍당 락을 한 번만 잡는다 (C-5)."""
        key = (slot, ref_path, val_path)
        memo = self._pair_memo
        if key in memo:
            return memo[key]
        s = None
        if self._score_cache is not None:
            s = self._score_cache.get_pair(slot, ref_path, val_path)
        if s is None:
            s = self._review_scores.get_pair(slot, ref_path, val_path)
        s = None if s is None else float(s)
        memo[key] = s
        return s

    def _remember_score(self, slot: str, ref_path: Path, val_path: Path,
                        score: float) -> None:
        """이 창이 계산한 점수를 보관 — **공유 캐시에는 넣지 않는다** (C-1).

        대신 세션 수명 보관처(``review_scores``)에 넣어, 창을 다시 열어도 재계산이
        없고 여기서 확정한 매치의 차순위 후보가 검토 화면에 그대로 남게 한다."""
        self._review_scores.put(slot, ref_path, val_path, float(score))
        self._pair_memo[(slot, ref_path, val_path)] = float(score)

    def _count_recompute(self, cur: MissEntry, candidates: list) -> int:
        """캐시에 없어 그 자리에서 CPU 재계산해야 하는 후보 수(로딩 표시 여부 판단).

        ★ 여기서 한 조회는 `_pair_memo` 에 남아 뒤따르는 채점이 그대로 쓴다 (C-5)."""
        ref_path = Path(cur.path)
        n = 0
        for v in candidates:
            if self._known_score(cur.slot, ref_path, Path(v.path)) is None:
                n += 1
        return n

    def _score_candidates(self, cur: MissEntry, candidates: list,
                          allow_compute: bool,
                          on_computed=None) -> list[tuple[float, ImageItem]]:
        """후보들의 (score, item) 목록 — 내림차순 정렬 전.

        ``allow_compute=False``(후보 300장 이상 · 선계산 있음)면 효율 모드 선계산
        top-K(``_fast_results``)를 그대로 재사용하고, 그게 없으면 점수 캐시 hit
        만 사용한다(둘 다 **CPU 재계산 없음**).  그 밖에는 캐시 miss 를
        그 자리에서 계산한다 (#1)."""
        if not allow_compute:
            fres = self._fast_results.get((cur.slot, Path(cur.path)))
            if fres:
                by_path = {Path(v.path): v for v in candidates}
                out = []
                for vp, s in fres:
                    vi = by_path.get(Path(vp))
                    if vi is not None:
                        out.append((float(s), vi))
                return out
        out = []
        for v in candidates:
            # ★ 조회는 **쌍당 한 번**이다 (C-5).  아는 값이면 그대로 쓰고, 그때만
            #   `_lookup_or_compute_score` 로 내려간다 — 그 함수도 첫 줄이 같은
            #   조회라 예전엔 같은 쌍을 두 번(+`_count_recompute` 까지 세 번) 물었다.
            known = self._known_score(cur.slot, Path(cur.path), Path(v.path))
            cached = known is not None
            s = (known if cached else
                 self._lookup_or_compute_score(cur, v,
                                               allow_compute=allow_compute))
            # ★ 진행 보고를 **점수 성공 여부와 분리한다.**  이전에는 `s is None` 이면
            #   `continue` 로 빠져 보고도 건너뛰었다 — 건너뛴 후보가 하나라도 있으면
            #   done 이 need 에 **영원히 못 닿아** 바가 98% 에서 멈춘 채 창이 내려간다.
            #   need 는 '캐시에 없던 개수'이므로, 계산을 시도했으면 결과와 무관하게 센다.
            if on_computed is not None and not cached:
                on_computed()
            if s is None:
                continue                     # ≥300 & 캐시 miss → 재계산 없이 제외.
            # 계산이 **실패한** 후보는 0% 로 둔갑시키지 않고 점수 없음(None)으로 싣는다.
            out.append((None if s is _SCORE_FAILED else float(s), v))
        return out

    # ------------------------------------------------------------------
    def _lookup_or_compute_score(self,
                                  ref: MissEntry,
                                  val: ImageItem,
                                  allow_compute: bool = True):
        """캐시 우선, 없으면(``allow_compute``) 즉석 계산. 재계산 불가 시 None."""
        ref_path = Path(ref.path)
        val_path = Path(val.path)
        s = self._known_score(ref.slot, ref_path, val_path)
        if s is not None:
            return s
        if not allow_compute:
            return None                    # ≥300: CPU 재계산 금지.
        # 캐시 miss — pipeline 으로 직접 계산.  재방문 시 빠르도록 보관하되,
        # **공유 캐시가 아니라 이 창의 통**에 넣는다(C-1, 모듈 docstring 참고).
        try:
            from ...similarity import pipeline as _pipeline
            rf = _pipeline.extract(ref_path)
            vf = _pipeline.extract(val_path)
            s = float(_pipeline.score(rf, vf))
        except Exception:
            # ★ 0.0 으로 기억하면 다음 방문에도 '유사도 0%' 로 굳는다 — 기록하지 않는다.
            _LOG.warning("후보 점수 계산 실패: %s ↔ %s", ref_path.name, val_path.name,
                         exc_info=True)
            return _SCORE_FAILED
        self._remember_score(ref.slot, ref_path, val_path, s)
        return s

    # ------------------------------------------------------------------
    # 선택(보류) → 확정 흐름 (#1a)
    # ------------------------------------------------------------------
    def _on_tile_selected(self, val_item: ImageItem, toggle: bool = True) -> None:
        """후보 클릭 — 현재 ref 의 보류 선택을 토글 (파란 테두리).

        ``toggle=False``(좌우 비교의 [이 후보로 선택])는 **고르기만** 한다 — 비교 창은
        고른 후보부터 열리므로 토글이면 [선택] 이 방금 고른 것을 풀었다."""
        cur = self._current()
        if cur is None:
            return
        prev = self._pending.get(self._idx)
        if prev is not None and Path(prev.path) == Path(val_item.path):
            if toggle:
                # 같은 후보 재선택 → 해제.
                self._pending.pop(self._idx, None)
        else:
            # 다른 사진이 이미 고른 후보면 그 선택을 옮긴다 — 둘 다 두면 확정 때 하나가
            # 말없이 빠졌다(`_finalize_pending` 이 쓴 후보를 건너뛴다).
            moved = [i for i, v in self._pending.items()
                     if i != self._idx and Path(v.path) == Path(val_item.path)]
            for i in moved:
                self._pending.pop(i, None)
            if moved:
                self._show_toast(i18n.KO.UNMATCHED_PICK_MOVED)
            self._pending[self._idx] = val_item
        sel = self._pending.get(self._idx)
        for t in self._cand_tiles:
            t.set_selected(sel is not None and t.item.path == sel.path)
        # 선택한 후보가 있으면 좌측 실패 목록에서 그 ref 를 파란색으로 (#4).
        self._refresh_list_colors()

    def _open_compare_selected(self) -> None:
        """'크게 보기' 버튼 — 선택한 후보(없으면 1순위)부터 좌우 비교 뷰어를 연다."""
        sel = self._pending.get(self._idx)
        start = 0
        if sel is not None:
            start = next((i for i, t in enumerate(self._cand_tiles)
                          if t.item.path == sel.path), 0)
        self._open_compare(start)

    def _open_compare(self, start_index: int, origin=None) -> None:
        """좌(기준)·우(후보) 비교 크게보기 — 후보 우클릭 및 기준 우클릭
        공용.  차례는 화면의 타일 순서 그대로라 start_index=0 이면 맨 앞 후보부터 보인다
        (기준 우클릭용 — 기본은 가장 유사한 후보)."""
        from .side_by_side_viewer import SideBySideViewer
        cur = self._current()
        if cur is None or not self._cand_tiles:
            return
        candidates = [(t.item, f"{t.score_text()} · {_place_text(t.place)}" if self._session_coord_mode
                       else t.score_text()) for t in self._cand_tiles]
        start = max(0, min(int(start_index), len(candidates) - 1))
        viewer = SideBySideViewer(
            Path(cur.path), candidates, start,
            ref_caption=i18n.KO.UNMATCHED_REF_PREFIX + Path(cur.path).name,
            action_label=i18n.KO.BTN_UNMATCHED_SELECT_THIS,
            parent=self,
        )
        viewer.action_requested.connect(self._on_compare_pick)
        # 누른 칸 자리에서 커져 나온다 — 매치 검토 비교 창과 같은 움직임(S17).
        if origin is None and 0 <= start < len(self._cand_tiles):
            origin = self._cand_tiles[start]
        sheets.set_origin(viewer, origin)
        sheets.run(viewer, full_bleed=True)

    def _on_compare_pick(self, val_item: ImageItem) -> None:
        """좌우 비교 [이 후보로 선택] — 고르기만 한다(토글 아님)."""
        self._on_tile_selected(val_item, toggle=False)

    def _on_tile_view(self, val_item: ImageItem) -> None:
        """후보 크게보기 — 클릭한 후보 위치부터."""
        start = next((i for i, t in enumerate(self._cand_tiles)
                      if t.item.path == val_item.path), 0)
        self._open_compare(start)

    def _on_ref_context_menu(self, pos) -> None:
        """기준 사진 우클릭 → 모든 사진과 같은 메뉴, [크게 보기] 는 유사도순 좌우 비교."""
        cur = self._current()
        path = Path(cur.path) if cur is not None else None
        if photo_menu.ask(self.ref_img, self.ref_img.mapToGlobal(pos), path):
            self._open_compare(0, self.ref_img)

    def _make_match(self, ref_entry: MissEntry, val_item: ImageItem) -> None:
        """선택된 (ref, 후보) 한 쌍을 MatchResult 로 확정 (side 별 ref/val 교환)."""
        cur_path = Path(ref_entry.path)
        cand_path = Path(val_item.path)
        # ★ 좌표로 매칭한 실행의 점수는 거리로 읽힌다(`score_fmt`) — 유사도를 그대로 남기면 검토 화면에서
        #   34.9% 가 '130 µm' 로 보였다.  거리로 말할 수 있는 짝이면 그 거리를 남기고, 아니면 유사도를 남긴다
        #   (검토 화면이 같은 기준 `pair_score` 로 갈라 % 로 보인다).
        score = None
        if self._session_coord_mode:
            coords = self._match_coords.get(ref_entry.side) or {}
            score = pair_score(coords.get(cur_path), coords.get(cand_path), self._tolerance)
        if score is None:
            score = self._lookup_or_compute_score(ref_entry, val_item)
            if score is _SCORE_FAILED:
                score = float("nan")        # 사진을 못 읽어 유사도가 없다 — 짝은 눈으로 보고 정한 것이다
        if ref_entry.side == "val":
            ref_path, val_path = cand_path, cur_path
        else:
            ref_path, val_path = cur_path, cand_path
        self.new_matches.append(MatchResult(
            slot=ref_entry.slot, ref_path=ref_path, val_path=val_path,
            score=float(score),
        ))
        self.resolved_refs.append(ref_entry)
        self._used_vals.add(cand_path)
        # ★ 교차검증에서는 짝이 된 후보도 **반대쪽 미매칭**일 수 있다(기준 r1 ↔ 검증 v1,
        #   v1 은 '검증에만 있음').  그 항목도 함께 해결로 처리하고, 이번에 쓴 사진은 다른
        #   항목의 후보에서 뺀다 — 안 그러면 v1 이 매치와 미매칭에 같이 남고, v1 항목에서
        #   r1 을 다시 골라 같은 쌍이 두 번 생긴다.
        self._used_vals.add(cur_path)
        other = "ref" if ref_entry.side == "val" else "val"
        for e in self._unmatched:
            if (e.side == other and e.slot == ref_entry.slot
                    and Path(e.path) == cand_path
                    and not any(r is e for r in self.resolved_refs)):
                self.resolved_refs.append(e)

    def _finalize_pending(self) -> int:
        """보류 선택을 모두 실제 매칭으로 확정. 확정한 건수를 돌려준다."""
        n = 0
        for idx in sorted(self._pending.keys()):
            if idx < 0 or idx >= len(self._unmatched):
                continue
            if self._entry_resolved(idx):
                continue
            val_item = self._pending[idx]
            if Path(val_item.path) in self._used_vals:
                continue                      # 이미 다른 ref 에 쓰인 후보.
            self._make_match(self._unmatched[idx], val_item)
            n += 1
        self._pending.clear()
        return n

    def _show_toast(self, text: str) -> None:
        """확정 결과를 헤더에서 잠깐 알린다(자리는 예약돼 있어 레이아웃 불변).

        페이드인 → 유지 → 페이드아웃은 `motion.flash_text` 가 한다(라벨 소유 타이머
        하나를 재사용 — 시트가 먼저 닫혀도 라벨과 함께 죽는다)."""
        motion.flash_text(self._toast, text, hold_ms=_TOAST_MS)

    def _on_confirm(self) -> None:
        # 확정 직전 현재 항목의 표시 행 — 확정 후 그 자리로 올라온 다음
        # 미해결 항목으로 자연스럽게 이동하기 위해.
        prev_row = self._idx_to_row.get(self._idx, 0)
        n = self._finalize_pending()
        if n:
            # ★ 모달을 띄우지 않는다.  확정 결과는 이미 화면이 말한다(그 항목이
            #   실패 목록에서 사라진다) — 반복 검토에 건당 [확인] 클릭 1회와 시선
            #   이동을 얹지 않기 위해 자리 예약 토스트로 알린다(U-14 원칙).
            self._show_toast(i18n.KO.UNMATCHED_REVIEW_DONE_FMT.format(n=n))
        # 확정으로 used_vals 가 바뀌어 후보 집합이 달라졌을 수 있으니 키 무효화.
        self._last_cand_key = None
        # 확정된 항목은 목록에서 사라진다(재생성) → 다음 미해결 항목으로 이동.
        self._populate_list()
        if not self._entry_rows():
            self.accept()             # 다 확정하면 닫는다 — 확정 수는 결과 화면이 알린다.
            return
        self._idx = self._next_idx_after(prev_row)
        self._render_current()

    def _next_idx_after(self, prev_row: int) -> int:
        """``_populate_list`` 재생성 후, ``prev_row`` 위치(또는 그 다음/이전)에
        남아 있는 첫 유효 항목의 ``self._unmatched`` 인덱스(부르기 전에 남은 것이 있다)."""
        count = self.fail_list.count()
        for row in range(prev_row, count):
            idx = self._row_to_idx.get(row)
            if idx is not None:
                return idx
        for row in range(min(prev_row, count) - 1, -1, -1):
            idx = self._row_to_idx.get(row)
            if idx is not None:
                return idx
        return len(self._unmatched)

    def _maybe_prompt_pending(self) -> None:
        """미확정(파란 테두리) 선택이 남은 채 창을 닫으면 매칭 여부를 묻는다 (#1a)."""
        if self._close_prompted or not self._pending:
            return
        self._close_prompted = True
        r = sheets.ask(
            self, i18n.KO.UNMATCHED_SHEET_TITLE, i18n.KO.UNMATCHED_CONFIRM_ON_CLOSE,
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.Yes,
            labels={QMessageBox.StandardButton.Yes: i18n.KO.BTN_CONFIRM_MATCHES,
                    QMessageBox.StandardButton.No: i18n.KO.BTN_CLOSE_WITHOUT},
        )
        if r == QMessageBox.StandardButton.Yes:
            self._finalize_pending()

    def accept(self) -> None:  # noqa: D401
        self._maybe_prompt_pending()
        self._detach_scoring()      # [닫기] 로 나가는 경로도 ✕ 와 똑같이 끊는다.
        super().accept()

    def reject(self) -> None:  # noqa: D401
        # Esc·제목줄 [닫기] 도 같은 질문을 거친다 — 묻지 않고 나가면 고른 후보가
        # 말없이 버려진다(현택님 2026-11-24).
        self._maybe_prompt_pending()
        self._detach_scoring()
        super().reject()

    def closeEvent(self, event):  # noqa: N802
        self._maybe_prompt_pending()
        self._detach_scoring()
        super().closeEvent(event)

    def _detach_scoring(self) -> None:
        """죽어 가는 위젯으로 채점 결과가 들어오지 않게 연결만 끊는다 (P-03).

        스레드가 끝나기를 **기다리지 않는다** — 채점이 끝날 때까지 닫기를 붙잡아
        두면 그게 곧 이 변경이 없애려던 그 멈춤이다.  수명은 `_LIVE_SCORINGS` 가
        책임지고, 워커가 부르는 `_score_candidates` 는 Qt 를 만지지 않으므로
        C++ 객체가 먼저 사라져도 안전하다(`widgets/zoom_window.py` 와 같은 처방).
        ``_score_token`` 을 올려 두면 혹시 남은 연결이 있어도 옛 세대로 버려진다."""
        self._score_token += 1
        self._stop_near_scoring()
        w = self._scoring
        if w is None:
            return
        self._scoring = None
        # 잠금이 걸린 채 오버레이가 파괴되면 앱 전역 이벤트 필터가 주인 없이 남는다
        # — 내려 두고 나간다(LoadingOverlay.hideEvent 가 잠금을 푼다).
        self._loading.hide()
        try:
            w.signals.progress.disconnect()
            w.signals.done.disconnect()
        except (TypeError, RuntimeError):
            pass

    # ------------------------------------------------------------------
    def _entry_rows(self) -> list[int]:
        """목록에서 사진 항목이 있는 행(구분선 제외), 위에서부터."""
        return sorted(self._row_to_idx)

    def _skip(self) -> None:
        """목록의 다음 행 사진으로 (확정하지 않음 — 보류 선택은 유지).

        ★ 내부 번호를 +1 하지 않는다 — 확정해 목록에서 빠진 사진으로 들어가 버렸다.
        마지막 행에서는 그대로다."""
        rows = self._entry_rows()
        row = self._idx_to_row.get(self._idx)
        later = [r for r in rows if row is None or r > row]
        if later:
            self._idx = self._row_to_idx[later[0]]
            self._render_current()

    def _go_prev(self) -> None:
        """목록의 앞 행 사진으로."""
        rows = self._entry_rows()
        if not rows:
            return
        row = self._idx_to_row.get(self._idx)
        earlier = [r for r in rows if row is None or r < row]
        if not earlier:
            return
        self._idx = self._row_to_idx[earlier[-1]]
        self._render_current()

    # ------------------------------------------------------------------
    @staticmethod
    def show_empty_message(parent) -> None:
        sheets.info(
            parent, i18n.KO.UNMATCHED_SHEET_TITLE, i18n.KO.UNMATCHED_REVIEW_EMPTY,
        )
