"""Stage 2 — 유사도 기반 매칭 화면.

기준 사진 1장을 보여 주며, 사전 계산한 점수로 **자동** 매치한다(최고 점수 확정, 후보가
없으면 '매치 없음').  이 화면에서 사용자가 누를 것은 [중지] 뿐이다.

'매치 없음' 사진들은 상단 [매치 없음 사진 보기 (n)] 버튼으로 팝업에서 모아 본다.
"""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass, field
from functools import partial
from typing import Optional

from PyQt6.QtCore import Qt, pyqtSignal
from PyQt6.QtWidgets import (QHBoxLayout, QLabel, QProgressBar, QScrollArea,
                              QSizePolicy, QVBoxLayout, QWidget)

from ... import config, i18n
from .. import theme
from ..deferred import call_later
from ...models.result import MatchResult
from ...models.slot import ImageItem, wafer_title
from ...similarity.slot_features import SlotFeatureCache, SlotScoreCache
from ...workers.matcher import Candidate, MatcherWorker
from ...workers.slot_precompute import SlotPrecomputeWorker
from ...workers import efficiency_matcher as _eff
from ...workers import coord_matcher as _coord
from ...coords import number_risk as _number_risk
from ...workers import thumb_plan
from ...utils.prefs import EngineMode
from .progress_row import ProgressRowMixin
from ..widgets.app_logo import build_logo_label
from ..widgets.loading_overlay import LoadingOverlay
from ..widgets.neon_button import NeonButton
from ..widgets.neon_card import NeonCard
from ..widgets.scalable_image import ScalableImage
from ..widgets.slot_section import SlotSection
from ..widgets.thumb_grid import ThumbEntry
from ..widgets import sheet_host as sheets


# ---------------------------------------------------------------------------
@dataclass
class Stage2State:
    queue: list[ImageItem]                        # 매칭해야 할 기준 사진 큐
    matches: list[MatchResult] = field(default_factory=list)
    # ‘매칭 없음 확정’ — 미탐으로 영구 기록
    no_match: dict[str, list[ImageItem]] = field(default_factory=lambda: defaultdict(list))
    # slot → 매칭에 사용할 검증 후보 풀
    val_pool: dict[str, list[ImageItem]] = field(default_factory=dict)


def _stage2_title(sim_cfg) -> str:
    """Stage 2 표제 — 좌표 매칭 모드면 전용 제목.

    ★ 표제의 주인인 이 파일이 갖는다.  예전에는 `main_window` 가 이 문자열을 만들어
    **부제 라벨**로 넘겼고, 큰 표제는 "유사도 기반" 으로 굳어 있었다 — 좌표 모드에서
    화면이 스스로 모순됐다.  이제 `load_state` 가 이 함수로 표제를 갱신한다.
    """
    if EngineMode.is_coordinate(getattr(sim_cfg, "engine", "")):
        dx, dy = tuple(getattr(sim_cfg, "coord_offset", None) or (0.0, 0.0))
        if dx or dy:                # 좌표 보정(KLA ↔ Camtek)을 적용했으면 값을 보인다
            return i18n.KO.STAGE2_TITLE_COORD + i18n.KO.STAGE2_COORD_OFFSET_FMT.format(
                dx=dx, dy=dy)
        return i18n.KO.STAGE2_TITLE_COORD
    return i18n.KO.STAGE2_TITLE


@dataclass(frozen=True)
class ReviewContext:
    """매칭이 끝난 뒤 **검토·결과 화면이 필요로 하는** MatchPage 상태 묶음.

    이전에는 `main_window` 가 MatchPage 의 비공개 속성을 여덟 군데에서 `getattr`
    로 찔렀고, 엔진 설정을 푸는 블록이 두 벌 복붙돼 있었다(한쪽만 좌표 실패
    개수를 세는 등 이미 갈라져 있었다).

    ★ 허용 오차 기본값을 **여기 한 곳**에서만 정한다 — 호출부마다 따로 두면 값이
    어긋났을 때 좌표 모드 검토 후보 노출 규칙(허용 오차의 3배까지)이 조용히
    달라진다.
    """

    score_cache: object
    fast_results: dict
    coord_mode: bool
    tolerance: float
    coord_failed_count: int
    elapsed_s: float
    # 실패 검토 창이 계산한 점수의 **세션 수명 보관처**(`MatchPage._review_scores`).
    # 창은 열 때마다 새로 만들어지므로 여기에 매달아야 재계산도, 차순위 소실도 없다.
    review_scores: object = None
    # 세션의 주 방식이 아닌 고전 채점으로 점수를 낸 ref 집합 {(slot, ref_path)}.
    # 좌표 세션: 좌표가 없어 고전 유사도로 채점 — `fast_results` 안의 점수가 거리인지 유사도인지
    # 가르는 유일한 근거다.  고효율 세션: 임베딩 없이 기본 모드 방식으로 채점(A1) — 융합 점수와
    # 척도가 달라 검토 화면이 표식을 단다.  이름은 좌표 모드 때 생긴 그대로 둔다.
    coord_classical_refs: frozenset = frozenset()
    # col/row 를 확실히 정하지 못한 슬롯 ((슬롯, 사진 수), ...) — 검토 화면 큰 경고용.
    number_risk: tuple = ()
    # 좌표 매칭이 실제로 비교한 좌표 사본 {사진 경로: DefectCoord | None} — 좌표를 안 쓴 실행이면 비어 있다.
    # 매치 없음 검토의 후보 자리와, 거기서 확정한 짝의 거리 표기에만 쓴다(`coords.place`).
    match_coords: dict = field(default_factory=dict)
    # 상대 쪽을 못 읽어 견줄 수 없던 기준 {(슬롯, 경로): 까닭} · 상대 사진 일부의 좌표를 모르는 슬롯 {슬롯: 장수} —
    # 결과의 '비교 못 함'(`models.result.CANNOT_*`).  좌표를 안 쓴 실행이면 비어 있다.
    cannot: dict = field(default_factory=dict)
    pool_unknown: dict = field(default_factory=dict)


# 중지·다음 사진으로 넘길 때 아직 도는 MatcherWorker 의 수명을 잡아 둔다(끝나면 놓음).
_LIVE_MATCHERS: set = set()


def stop_live_matchers(wait_ms: int = 500) -> None:
    """창을 닫을 때 남은 매칭 스레드를 멈춘다."""
    for w in list(_LIVE_MATCHERS):
        try:
            w.stop()
            w.wait(wait_ms)
        except RuntimeError:
            pass


def merge_scores(val_items, cached_scores: dict, computed) -> list:
    """사전 계산 점수(``cached_scores`` = 경로 → 점수, 임계값 통과분)와 빠진 쌍을 새로 채점한
    후보(``computed``)를 합친다.  전부 다시 채점한 결과와 같은 순서 — ``val_items`` 순서로 늘어놓고
    점수 내림차순 **안정** 정렬(동점 · 자동 선택까지 같다)."""
    got = dict(cached_scores)
    got.update((c.item.path, float(c.score)) for c in computed)
    out = [Candidate(item=v, score=got[v.path]) for v in val_items if v.path in got]
    out.sort(key=lambda c: c.score, reverse=True)
    return out


class MatchPage(ProgressRowMixin, QWidget):
    """Stage 2 의 메인 페이지."""

    match_confirmed = pyqtSignal(object)        # MatchResult
    skipped_changed = pyqtSignal()              # '매치 없음' 확정 — 외부 자동 저장 트리거
    finished = pyqtSignal()                     # 모든 큐 처리 완료
    cancelled = pyqtSignal()                    # #8 사용자가 중지 버튼 누름
    # 좌표 매칭이 슬롯 하나를 끝냈다 — (슬롯, 그 슬롯의 후보로 나온 사진들).
    # 본창이 그 사진들의 썸네일만 뒤에서 만든다(`workers/thumb_plan`).
    coord_candidates_ready = pyqtSignal(str, object)

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self._state: Stage2State | None = None
        self._current: Optional[ImageItem] = None
        self._slot_numbers: dict = {}
        self._threshold = config.CONFIG.default_threshold
        self._build()
        self._loading = LoadingOverlay(self)
        self._loading.cancel_requested.connect(self._on_cancel_requested)
        self._worker: Optional[MatcherWorker] = None
        # 슬롯 단위 검증측 특징 캐시 — 같은 슬롯의 reference 들이 공유.
        self._slot_cache = SlotFeatureCache()
        # (ref, val) 쌍 점수 사전 계산 캐시 — load_state 시 한 번에 채워서
        # 매 reference 마다 점수 재계산을 회피한다.
        self._score_cache = SlotScoreCache()
        self._precompute_worker: Optional[SlotPrecomputeWorker] = None
        # 유사도 엔진 설정 (기본/고효율 + 중앙 crop 토글).  기본값 = 현행 동작.
        self._engine_cfg = config.DEFAULT_SIM_CONFIG
        # 고효율 모드 활성 여부 — 결과를 _fast_results 에 선계산해 즉시 응답.
        self._fast_mode: bool = False
        self._efficiency_mode: bool = False
        self._coord_mode: bool = False
        # 고효율 선계산 결과: {(slot, ref_path): [(val_path, score), ...]}.
        self._fast_results: dict = {}
        # 현재 사전 계산 단계 라벨 (#8).
        self._precompute_phase: str = ""
        # 마지막으로 받은 사전 계산 진행도(라벨만 바뀔 때 진행 바 유지용).
        self._precompute_done: int = 0
        self._precompute_total: int = 0
        # 좌표 매칭 실패 목록 — 검토 화면으로 전달용
        self._coord_failed_set: set = set()
        # 세션의 주 방식이 아닌 고전 채점으로 점수를 낸 ref 들 (slot, ref_path).
        #   좌표 모드: 좌표가 없어 고전 유사도로 채점 — `_fast_results` 에 거리 인코딩과 유사도가
        #     섞여 들어오는데 값만으로는 구분이 안 된다(실패 검토 창이 %로 찍을지 정한다).
        #   고효율 모드: 임베딩 없이 기본 모드 방식으로 채점 — 융합 점수와 척도가 다르다(A1).
        #   검토 화면은 두 경우 모두 그 줄에 표식을 단다.
        self._coord_classical_refs: set = set()
        # 좌표 매칭이 비교한 좌표 사본 — 실행마다 새 dict 로 갈아 끼운다(비우지 않는다: 여러 검증 장비면 앞
        # 구간의 `ReviewContext` 가 그 dict 를 들고 있다).
        self._match_coords: dict = {}
        self._cannot: dict = {}
        self._pool_unknown: dict = {}
        # col/row 를 확실히 정하지 못한 슬롯 — 좌표 매칭 워커가 알려 준다(`coords.number_risk`).
        self._number_risk: tuple = ()
        # 실패 검토 창이 **그 자리에서 계산한** (ref, val) 점수의 보관처.
        # ★ `_score_cache` 와 **다른 통**이다 — 그래야 `_launch_matcher` 의
        #   `has_all_pairs` 가 이 값들 때문에 True 로 뒤집혀 2회차 매칭이 낡은
        #   값을 정답으로 서빙하는 일이 없다.  그러면서 **세션 수명**이라
        #   (창은 [실패 검토] 를 누를 때마다 새로 만들어진다) 두 번째 열기가
        #   같은 쌍을 다시 계산하지 않고, 확정된 매치의 차순위 후보도
        #   `build_candidates_by_ref` 가 그대로 찾아낸다.
        self._review_scores = SlotScoreCache()
        # 매칭(사전 계산) 소요시간 — run_log 통계용.  매칭을 한 번도 돌리지 않고
        # 세션이 끝날 수 있으므로 여기서 만들어 둔다(읽는 쪽이 getattr 로 방어하지
        # 않아도 되게).
        self._precompute_elapsed: float = 0.0
        # 사용자가 [중지] 로 이 세션을 버렸는가 — 자동 사슬을 멈추는 유일한 표식.
        # ★ 워커를 멈추는 것만으로는 사슬이 안 멈춘다: 자동 매치는 워커가 아니라
        #   `QTimer.singleShot(0, _on_pick)` 사슬로 돈다.  중지 시점에 이미 예약된
        #   콜백이 남아 있어, 실측으로 150장 중 41장에서 중지했는데도 끝까지 돌아
        #   `finished` 까지 나갔다 — 상위는 `_phase` 가 그대로라 **버린 세션의 검토
        #   화면을 열었다.**  `load_state` 가 새 세션마다 되돌린다.
        self._aborted: bool = False

    # ------------------------------------------------------------------
    def _build(self) -> None:
        root = QVBoxLayout(self)
        pm = theme.PROFILE.page_margin
        root.setContentsMargins(pm, 16, pm, 16)
        root.setSpacing(10)

        # 로고는 표제 줄 왼쪽 끝 — 설정 화면과 같은 머리말.
        top = QHBoxLayout()
        top.addWidget(build_logo_label(self))
        top.addSpacing(16)
        # ★ [← 설정으로] 는 없앴다 — 여정 레일이 복귀를 통일해서 맡는다
        #   (구조개편 1안-A).  폐기 확인은 `_on_cancel_requested` 에 그대로 남아
        #   있고, 레일이 `request_back_to_setup()` 으로 그것을 부른다.
        self.title = QLabel(_stage2_title(None), self)
        self.title.setProperty("role", "title")
        top.addWidget(self.title)
        # 진행 상태는 표제 바로 옆 (구조개편 2안-B) — 다섯 화면이 같은 자리를 쓴다.
        top.addSpacing(14)
        self.progress_label = QLabel("", self)
        self.progress_label.setProperty("role", "muted")
        top.addWidget(self.progress_label)
        self.progress_count = QLabel("", self)
        self.progress_count.setProperty("role", "progressCountLg")
        top.addWidget(self.progress_count)
        top.addSpacing(16)
        # 사전 계산 상태 — 무엇으로 계산하는지와 끝났는지를 알린다.
        # ★ pass(제도 녹색)는 **판정 성공 전용**이다 — 진행 중인 계산을 초록으로
        #   띄우면 '이미 성공했다' 는 거짓 신호가 되고, '강조 하나' 원칙의 시선
        #   경쟁자가 늘어난다.  수치가 든 상태 문구이므로 모노+보조색으로 적는다.
        self.bg_status_label = QLabel("", self)
        self.bg_status_label.setProperty("role", "monoMuted")
        top.addWidget(self.bg_status_label)
        top.addStretch(1)
        # [보류된 사진 보기 (n)] — 좌측 패널 대신 팝업으로 모아 보기.
        self.btn_view_skipped = NeonButton(
            i18n.KO.BTN_VIEW_SKIPPED_FMT.format(n=0), role="ghost",
        )
        self.btn_view_skipped.clicked.connect(self._open_skipped_dialog)
        self.btn_view_skipped.setVisible(False)        # (#3) — 기본 숨김
        top.addWidget(self.btn_view_skipped)
        # ※ [보류 재시도] 는 뺐다(점검 F5 — 보류를 만드는 곳이 0건이라 뜬 적이 없다).
        root.addLayout(top)

        # 제목 줄 바로 아래 폭 전체 진행 눈금 — 표시 전용(텍스트 없음, 채움 스냅).
        self.progress_bar = QProgressBar(self)
        self.progress_bar.setProperty("role", "pageProgress")
        self.progress_bar.setTextVisible(False)
        self.progress_bar.setVisible(False)
        root.addWidget(self.progress_bar)

        # col/row 를 확실히 정하지 못한 웨이퍼 — 빨간 큰 경고(사용자 지시 2026-11-13
        # "경고가 나오는 웨이퍼를 진행할 때에는 경고를 크게").  평소엔 숨김.
        self.risk_banner = QLabel("", self)
        self.risk_banner.setProperty("role", "dangerBanner")
        self.risk_banner.setWordWrap(True)
        self.risk_banner.hide()
        root.addWidget(self.risk_banner)

        # CENTER: 기준 사진 1장
        center = NeonCard(role="card", parent=self)
        cl = center.body()
        title = QLabel(i18n.KO.PANEL_MATCH_REF, center)
        title.setProperty("role", "paneTitle")
        title.setAlignment(Qt.AlignmentFlag.AlignCenter)
        cl.addWidget(title)
        self._ref_pane_title = title        # 교차검증 역방향에서 문구를 바꾼다

        # Slot 명만 표시 (파일명 미표시) -------------------------------
        self.slot_label = QLabel("", center)
        self.slot_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.slot_label.setProperty("role", "slotLabel")
        cl.addWidget(self.slot_label)

        # 이미지 (스크롤 영역) -----------------------------------------
        self.center_img = ScalableImage(center)
        self.center_img.set_target_size(ScalableImage.auto_fit_long_edge())     # 모니터에 맞춘 크기
        self.center_img.enable_photo_mouse()             # 더블클릭 = 크게 · 우클릭 = 사진 메뉴(현택님 2026-11-24)
        self._img_scroll = QScrollArea(center)
        self._img_scroll.setWidgetResizable(False)
        self._img_scroll.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._img_scroll.setWidget(self.center_img)
        self.center_img.fit_until_moved(self._img_scroll)
        # 색은 QSS 가 준다 — 인스턴스 스타일시트로 굽지 않는다.
        self._img_scroll.setProperty("role", "imageViewport")
        self._img_scroll.setMinimumHeight(300)
        self._img_scroll.setSizePolicy(QSizePolicy.Policy.Expanding,
                                       QSizePolicy.Policy.Expanding)
        cl.addWidget(self._img_scroll, stretch=1)
        cl.addSpacing(6)
        # ★ 이 화면에는 누를 것을 두지 않는다('매치 없음' 버튼 · N · 되돌리기) — 2단계는 늘
        #   자동이라, 사슬이 도는 동안 눌리면 처리 중이던 사진이 조용히 미탐으로 확정되거나
        #   ref↔val 이 한 칸씩 밀렸다(실측).
        center.setMinimumWidth(360)
        root.addWidget(center, stretch=1)

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------
    # 교차검증 두 번째 방향(검증 → 기준)인가 — 큐가 검증 사진, 후보가 기준 사진이다.
    #   계산은 방향을 모른다(큐 쪽을 ``ref_path`` 로 담는다).  바뀌는 것은 문구뿐이다.
    _reverse = False
    _cross = False

    def set_reverse(self, on: bool, cross: bool = False) -> None:
        """교차검증 방향 표기 — ``load_state`` **전에** 부른다(표제는 거기서 갱신)."""
        self._reverse = bool(on)
        self._cross = bool(cross)
        self._ref_pane_title.setText(i18n.KO.PANEL_MATCH_REF_REVERSE if on
                                     else i18n.KO.PANEL_MATCH_REF)

    def load_state(self,
                   queue: list[ImageItem],
                   val_pool_by_slot: dict[str, list[ImageItem]],
                   threshold: float,
                   *,
                   matches: list[MatchResult] | None = None,
                   session_id: str = "",
                   engine_cfg=None,
                   slot_numbers: dict | None = None) -> None:
        self._slot_numbers = dict(slot_numbers or {})
        self._state = Stage2State(
            queue=list(queue),
            matches=list(matches or []),
            val_pool={k: list(v) for k, v in val_pool_by_slot.items()},
        )
        self._threshold = threshold
        self._session_id = session_id or ""
        self._aborted = False              # 새 세션 — 중지 표식 해제
        self._engine_cfg = engine_cfg or config.DEFAULT_SIM_CONFIG
        self._fast_results.clear()
        self._coord_classical_refs = set()
        self._match_coords = {}
        self._cannot, self._pool_unknown = {}, {}
        self.title.setText(_stage2_title(self._engine_cfg)
                           + i18n.direction_suffix(self._reverse, self._cross))
        self._refresh_skipped_panel()
        # 모든 (ref, val) 쌍 점수를 미리 계산 → 이후 매칭은 캐시 조회만.
        self._start_precompute()

    # ------------------------------------------------------------------
    def _start_precompute(self) -> None:
        """슬롯별 (ref, val) 점수를 **전부** 사전 계산한 뒤 자동 매치를 시작한다."""
        if self._state is None:
            return
        # 매칭(사전 계산) 소요시간 측정 시작 — run_log 통계용.
        import time as _t
        self._precompute_t0 = _t.perf_counter()
        self._precompute_elapsed = 0.0
        # 사전 계산은 항상 첫 매칭(_advance)보다 앞선다 — 진행 바 갱신 가드
        # (_current is None) 가 직전 세션의 잔여 상태에 흔들리지 않도록 초기화.
        self._current = None
        # ★ 진행도도 함께 리셋한다.  이 둘은 어디서도 초기화되지 않아, 2회차
        #   실행에서 `_on_precompute_phase` 가 **직전 세션의 done/total** 로
        #   set_progress 를 불러 바가 엉뚱한 위치에서 시작했다.
        self._precompute_done = 0
        self._precompute_total = 0
        self._precompute_phase = ""
        self._set_number_risk(())
        # 슬롯별 ref 수집 — queue 순서를 따라 사용자가 마주칠 순서대로 처리.
        refs_by_slot: dict[str, list[ImageItem]] = defaultdict(list)
        for r in self._state.queue:
            refs_by_slot[r.slot].append(r)
        tasks: list[tuple[str, list[ImageItem], list[ImageItem]]] = []
        for slot, refs in refs_by_slot.items():
            vals = self._state.val_pool.get(slot, [])
            if refs and vals:
                tasks.append((slot, refs, vals))
        total_pairs = sum(len(r) * len(v) for _, r, v in tasks)
        if total_pairs == 0:
            # 계산할 게 없으면 바로 진행
            self.bg_status_label.setText("")
            self._streaming_precompute = False
            self._waiting_for_slot = None
            self._advance()
            return

        # 이전 워커가 살아있으면 시그널 끊은 뒤 중단 — 늦게 도착할 ``slot_finished``
        # 가 새 워커의 상태(_streaming_precompute / _waiting_for_slot) 를 건드리지
        # 않도록 (MatcherWorker 의 동일 패턴 참고).
        self._stop_precompute_worker()

        # 엔진 모드 판별
        _engine = self._engine_cfg.engine
        eff_mode = EngineMode.is_efficiency(_engine)
        coord_mode = EngineMode.is_coordinate(_engine)
        self._efficiency_mode = eff_mode
        self._coord_mode = coord_mode
        self._fast_mode = eff_mode or coord_mode
        # 좌표 모드에서는 하드웨어 가속 라벨 숨김
        if coord_mode:
            self.bg_status_label.setVisible(False)
        else:
            self.bg_status_label.setVisible(True)
        if eff_mode and not _eff.has_accel_units():
            # 가속 장치 없음 → CPU 단독으로 고효율 모드 실행 (안내 로그).
            import logging
            logging.getLogger("aoi.match").info(i18n.KO.ENGINE_EFFICIENCY_CPU_ONLY)

        # 전체 진행을 하나의 차단 오버레이로 표시.
        self._loading.show_overlay(
            i18n.KO.LOAD_COORD if coord_mode else i18n.KO.LOAD_SCORING,
            cancelable=True,
        )
        self.bg_status_label.setText("")

        if coord_mode:
            # 좌표 매칭 모드(v2) — 유사도 계산 없이 좌표로 직접 매칭.
            self.bg_status_label.setText(i18n.KO.PHASE_COORD)
            self._precompute_worker = _coord.CoordScheduler(
                tasks, cfg=self._engine_cfg, threshold=self._threshold,
                results=self._fast_results, parent=self,
            )
        elif eff_mode:
            # 고효율 모드 — CPU+GPU 가 협업해 ref 를 처리, 결과를 _fast_results 에 저장.
            self.bg_status_label.setText(_eff.describe_active_units(self._engine_cfg))
            self._precompute_worker = _eff.EfficiencyScheduler(
                tasks, cfg=self._engine_cfg, threshold=self._threshold,
                results=self._fast_results, parent=self,
            )
        else:
            self._precompute_worker = SlotPrecomputeWorker(
                tasks, slot_cache=self._slot_cache,
                score_cache=self._score_cache,
                # 점수만 남기고 슬롯 특징은 바로 놓는다(최적화 검토 14) — 안 놓으면 모든 슬롯 특징이
                # 실행 내내 RAM 에 남는다(수백 장 × 슬롯 → GB).
                # 점수가 빠진 쌍만 다시 채점할 때(`_launch_matcher`)는 그 몇 장만 다시 읽는다.
                release_after_slot=True,
                cfg=self._engine_cfg,
                parent=self,
            )
        self._precompute_worker.signals.progress.connect(
            self._on_precompute_progress
        )
        self._precompute_worker.signals.slot_finished.connect(
            self._on_precompute_slot_finished
        )
        self._precompute_worker.signals.finished.connect(
            self._on_precompute_finished
        )
        self._precompute_worker.signals.failed.connect(self._on_precompute_failed)
        if coord_mode:
            self._precompute_worker.signals.number_risk.connect(self._on_number_risk)
        try:
            self._precompute_worker.signals.phase.connect(self._on_precompute_phase)
        except (AttributeError, TypeError):
            pass
        self._precompute_worker.start()

    def showEvent(self, e):  # noqa: N802
        """페이지가 실제로 보이는 순간, 사전 계산 중이면 오버레이를 다시 세운다.

        ★ ``main_window`` 는 ``load_state``(→ ``show_overlay``) 를 부른 **뒤에**
        ``_show_page`` 로 전환하는데, 그 전환은 ``w.grab()`` 스냅샷으로 ≈240ms
        진행된다.  스냅샷을 뜨는 시점의 오버레이는 페이드 0 이라 **그림에 안
        찍히고**, 사전 계산이 그 사이에 끝나버리면 사용자는 로딩을 한 번도 못
        본다.  전환 순서를 바꾸면 '보이지 않는 동안에도 자동 진행'(
        test_stage2_autostart) 계약을 건드리므로, 여기서 한 번 더 세우기만 한다.
        이미 떠 있으면 ``show_overlay`` 는 무해하고, 끝났으면 워커가 None 이라
        아무 일도 하지 않는다."""
        super().showEvent(e)
        if self._precompute_worker is None or self._current is not None:
            return
        self._loading.show_overlay(
            getattr(self, "_precompute_phase", "") or self._default_phase(),
            cancelable=True,
        )
        if self._precompute_total > 0:
            self._loading.set_progress(
                self._precompute_done, self._precompute_total,
                getattr(self, "_precompute_phase", "") or self._default_phase(),
            )

    def _precompute_signal_is_current(self) -> bool:
        """이 시그널이 **현재 활성** precompute 워커에서 온 것인지 (#B2).

        정지된 구 워커가 disconnect 직전 이벤트 루프에 이미 쌓아둔 늦은 시그널이
        새 워커의 상태를 건드리는 race 를 차단한다.  단, 판별이 불확실하면(sender
        없음/워커 참조 없음) 막지 않아 정상 시그널은 절대 누락되지 않게 한다.
        """
        w = self._precompute_worker
        if w is None:
            return True
        s = self.sender()
        if s is None:
            return True
        return s is w.signals

    def _default_phase(self) -> str:
        """단계 신호가 오기 전 기본 라벨 — 좌표 모드는 유사도를 계산하지 않는다."""
        return (i18n.KO.PHASE_COORD_PARSE if self._coord_mode
                else i18n.KO.PHASE_SCORING)

    def _on_precompute_phase(self, phase: str) -> None:
        """현재 작업 단계 라벨 갱신 (#8) — '이미지 특징 분석'/'유사도 계산' 등.

        선행 단계(특징 분석/임베딩)에서 progress emit 이 늦어도 라벨은 **즉시**
        오버레이에 반영해, '유사도 계산 0' 처럼 보이던 문제를 없앤다.
        """
        if not self._precompute_signal_is_current():
            return
        self._precompute_phase = phase or self._default_phase()
        if self._current is None:
            # 마지막으로 받은 진행도를 유지하며 라벨만 바꾼다(아직 없으면 busy 표시).
            self._loading.set_progress(
                self._precompute_done, self._precompute_total,
                self._precompute_phase,
            )

    def _on_number_risk(self, risk) -> None:
        if not self._precompute_signal_is_current():
            return
        self._set_number_risk(risk)

    def _set_number_risk(self, risk) -> None:
        """큰 경고 배너 갱신 — 경고할 슬롯이 없으면 숨긴다."""
        self._number_risk = tuple(risk or ())
        text = _number_risk.banner_text(self._number_risk)
        self.risk_banner.setText(text)
        from .. import motion
        motion.reveal(self.risk_banner, bool(text))     # 툭 나타나 화면을 밀지 않게 높이로 펼친다

    def add_number_risk(self, risk) -> None:
        """결과 화면의 [다시 읽기] 로 새로 읽은 웨이퍼의 번호 경고를 더한다 — 검토로 돌아갈 때 쓴다."""
        if risk:
            self._set_number_risk(_number_risk.merge(self._number_risk, risk))

    def _on_precompute_progress(self, done: int, total: int) -> None:
        if not self._precompute_signal_is_current():
            return
        # 매칭이 시작되면(_current 설정) 늦게 온 progress 는 매칭 오버레이를 건드리지 않는다.
        # (set_progress 는 hidden 오버레이를 다시 show 하지 않으므로 안전.)
        self._precompute_done = done
        self._precompute_total = total
        if self._current is None:
            phase = getattr(self, "_precompute_phase", "") or self._default_phase()
            # 라벨엔 현재 작업명, 진행도는 처리 갯수(done / total)로 표시.
            self._loading.set_progress(done, total, phase)

    def _on_precompute_slot_finished(self,
                                      slot: str,
                                      idx: int,
                                      total: int) -> None:
        """슬롯 1 개의 점수 계산이 끝났을 때 — 상태 줄 갱신 · 좌표 모드 후보 썸네일 예약."""
        if not self._precompute_signal_is_current():
            return
        self.bg_status_label.setText(
            i18n.KO.PRECOMPUTE_BG_STATUS_FMT.format(idx=idx, total=total)
        )
        if self._coord_mode and self._state is not None:
            self.coord_candidates_ready.emit(slot, thumb_plan.candidate_items(
                self._fast_results, slot, self._state.val_pool.get(slot, [])))
    def _on_precompute_failed(self, msg: str) -> None:
        """사전 계산 워커가 실패로 종료 — 사용자가 오버레이에 갇히지 않도록
        덮개를 풀고 ``_advance`` 로 폴백 (MatcherWorker 가 lazy 계산)."""
        if not self._precompute_signal_is_current():
            return
        try:
            self._loading.hide_overlay()
        except Exception:
            pass
        # 좌표 매칭 모드에서 좌표 없음 오류 — 사용자에게 안내 후 설정 화면 복귀.
        # 좌표 모드는 어떤 실패든(Notch · 예외 포함) 멈춘다 — 사진 유사도로 몰래 넘어가지 않는다.
        if self._coord_mode:
            sheets.warn(self, i18n.KO.TITLE_COORD_MATCH_STOPPED,
                        msg or i18n.KO.COORD_MISSING)
            self.cancelled.emit()
            return
        if self.bg_status_label is not None:
            self.bg_status_label.setText(msg or "")
        self._take_classical_refs()             # 실패 전까지 기본 방식으로 채점한 ref 도 표식
        if self._current is not None or (self._state and self._state.queue):
            # 실패해도 **자동 사슬은 계속 돈다** — 그러면 덮개도 계속 있어야 한다.
            # (위 `hide_overlay` 는 좌표 없음 안내 시트를 가리지 않기 위한 것이다.)
            self._update_auto_progress()
            self._advance()
            return
        # 큐도 비었고 현재 ref 도 없다 — 여기서 그냥 반환하면 main_window 는 아무
        # 신호도 못 받아 Stage 2 에 갇힌다.  빈 큐는 '끝'과 같으므로 그렇게 알린다.
        if self._state is not None:
            self._advance()             # queue 가 비어 있으므로 finished 를 낸다

    def _on_precompute_finished(self) -> None:
        if not self._precompute_signal_is_current():
            return
        import time as _t
        if getattr(self, "_precompute_t0", None):
            self._precompute_elapsed = _t.perf_counter() - self._precompute_t0
        # 좌표 매칭 실패 목록 수집 — 검토 화면 통계용.
        if self._coord_mode and self._precompute_worker is not None:
            fs = getattr(self._precompute_worker, "failed_set", set())
            self._coord_failed_set = set(fs)
            self._match_coords = getattr(self._precompute_worker, "match_coords", {})
            self._cannot = getattr(self._precompute_worker, "cannot", {})
            self._pool_unknown = getattr(self._precompute_worker, "pool_unknown", {})
        else:
            self._coord_failed_set = set()
        self._take_classical_refs()
        self.bg_status_label.setText(i18n.KO.PRECOMPUTE_BG_DONE)
        # 모든 계산이 끝났으니 이제 매칭 시작.
        # ★ **덮개를 내리지 않는다 — 이어받는다.**  선계산이 끝난 것이지 작업이 끝난 것이
        #   아니다.  여기서 `hide_overlay()` 를 부르면 뒤이어 도는 자동 매치 사슬 전체가
        #   무방비가 된다(실측 88.6%) — `_update_auto_progress` 주석 참조.
        #   해제는 `_advance` 의 빈-큐 분기 한 곳뿐이다.
        self._update_auto_progress()
        self._advance()

    def get_state(self) -> Stage2State | None:
        return self._state

    def review_context(self) -> ReviewContext:
        """검토·결과 화면에 넘길 상태를 한 번에 (`ReviewContext` 참고)."""
        cfg = self._engine_cfg
        coord_mode = EngineMode.is_coordinate(getattr(cfg, "engine", ""))
        return ReviewContext(
            score_cache=self._score_cache,
            fast_results=self._fast_results,
            coord_mode=coord_mode,
            tolerance=float(getattr(cfg, "coord_tolerance",
                                    config.DEFAULT_SIM_CONFIG.coord_tolerance)),
            # 좌표 모드가 아니면 실패 집합은 의미가 없다(직전 세션 잔재일 수 있다).
            coord_failed_count=len(self._coord_failed_set) if coord_mode else 0,
            elapsed_s=float(self._precompute_elapsed),
            review_scores=self._review_scores,
            # 좌표 · 고효율 모드에서만 의미가 있다(기본 모드는 늘 기본 방식이다).
            coord_classical_refs=(frozenset(self._coord_classical_refs)
                                  if coord_mode or EngineMode.is_efficiency(getattr(cfg, "engine", ""))
                                  else frozenset()),
            number_risk=self._number_risk if coord_mode else (),
            match_coords=self._match_coords,
            cannot=self._cannot,
            pool_unknown=self._pool_unknown,
        )

    # 끝낸 검증을 다시 열 때 필요한 것 전부 — ★ 검토 · 결과가 읽는 상태를 더하면 여기에도 적는다.
    RUN_ATTRS = ("_state", "_threshold", "_engine_cfg", "_slot_numbers", "_reverse", "_cross",
                 "_fast_mode", "_efficiency_mode", "_coord_mode", "_fast_results",
                 "_score_cache", "_review_scores", "_coord_classical_refs", "_coord_failed_set",
                 "_match_coords", "_number_risk", "_precompute_elapsed", "_cannot", "_pool_unknown")

    def run_state(self) -> dict:
        return {a: getattr(self, a) for a in self.RUN_ATTRS}

    def restore_run(self, state: dict) -> None:
        """끝낸 검증의 매칭 결과를 되돌려 놓는다 — 계산은 시작하지 않는다."""
        self._stop_precompute_worker()
        self._detach_worker()
        self._worker = None
        self._current = None
        for a in self.RUN_ATTRS:
            setattr(self, a, state[a])

    def build_candidates_by_ref(self, matches) -> dict:
        """매치 검토 화면(#7)용 — 각 ref 의 후보 [(ImageItem, score), ...] 산출.

        고속 모드는 _fast_results(선계산 top-K)에서, 기본 모드는 score_cache
        에서 가져온다.  키는 (slot, ref_path.name) — 점수 내림차순.
        """
        out: dict = {}
        if self._state is None:
            return out
        maps: dict = {}             # 슬롯 → {경로: 사진} — 매칭마다 다시 만들면 화면 스레드가 멈췄다(검토 A4)
        for m in matches:
            key = (m.slot, m.ref_path.name)
            if key in out:
                continue
            vitems = self._state.val_pool.get(m.slot, []) or []
            by_path = maps.get(m.slot)
            if by_path is None:
                by_path = maps[m.slot] = {v.path: v for v in vitems}
            scored: list = []
            fres = self._fast_results.get((m.slot, m.ref_path))
            if fres:
                for vp, s in fres:
                    vi = by_path.get(vp)
                    if vi is not None:
                        scored.append((vi, float(s)))
            else:
                for vi in vitems:
                    s = self._score_cache.get_pair(m.slot, m.ref_path, vi.path)
                    if s is None:
                        # ★ 실패 검토 창이 계산한 점수도 본다.  좌표 모드에서
                        #   이웃을 못 찾은 ref 는 `_fast_results` 에 **빈 목록**이
                        #   들어가(falsy) 이쪽으로 오는데, 그 ref 를 실패 검토에서
                        #   확정하면 유일한 점수 출처가 여기다 — 안 보면 확정한
                        #   매치의 차순위 후보가 통째로 사라진다(실측 6 → 0).
                        s = self._review_scores.get_pair(
                            m.slot, m.ref_path, vi.path)
                    if s is not None:
                        scored.append((vi, float(s)))
            scored.sort(key=lambda x: x[1], reverse=True)
            out[key] = scored
        return out

    # ------------------------------------------------------------------
    def request_back_to_setup(self) -> None:
        """창(여정 레일)이 부르는 복귀 진입점 — 중지와 같은 길이다.

        ★ 화면 안의 [← 설정으로] 버튼은 없앴다(구조개편 1안-A).  '계산을 전부
        폐기한다' 는 사실은 이 화면만 아는 것이라 확인은 `_confirm_cancel` 에 남는다."""
        self._on_cancel_requested()

    def _on_cancel_requested(self) -> None:
        """#8 중지 — 진행 중인 사전계산/매칭 워커를 안전하게 멈추고 세션 중단."""
        if not self._confirm_cancel():
            return
        self.discard_run()
        self.cancelled.emit()

    def discard_run(self) -> None:
        """계산·워커를 전부 버린다(묻지 않음) — 중지와 '선별로 돌아가기'(F2)가 같이 쓴다."""
        # ★ 표식을 **워커를 멈추기 전에** 세운다 — 아래 정리 도중에도 예약된
        #   `_on_pick` 이 배달될 수 있고, 그것까지 막아야 사슬이 진짜로 선다.
        self._aborted = True
        self._stop_precompute_worker()
        self._detach_worker()
        self._worker = None
        # ★ 다음 실행이 **처음처럼** 시작되게 계산 결과를 전부 버린다.
        #   특히 `_score_cache` 를 남기면 2회차의 `has_all_pairs` 가 True 가 되어
        #   `_launch_matcher` 가 **1회차 후보를 그대로 재사용**한다 — 설정(허용 오차·
        #   엔진)을 바꿔 다시 돌려도 옛 결과가 나오는 정확도 사고다.
        self._score_cache.clear()
        # 실패 검토가 계산해 둔 점수도 같은 세션의 계산 결과다 — 함께 버린다.
        self._review_scores.clear()
        self._slot_cache.clear()
        self._coord_failed_set = set()
        self._coord_classical_refs = set()
        self._match_coords = {}
        self._cannot, self._pool_unknown = {}, {}
        self._loading.hide_overlay()

    def _confirm_cancel(self) -> bool:
        """진행 중이면 한 번 묻는다 — 중단은 '잠깐 멈춤' 이 아니라 계산 전부 폐기다.

        ★ 로딩 오버레이는 시트보다 **위**에 있다(main_window 가 그렇게 만든다).
        띄운 채 물으면 확인창이 어두운 화면 뒤에 가려 보이지 않으므로, 물어보는 동안만
        내렸다가 '아니오' 면 그대로 되돌린다."""
        done, total = self._cancel_progress()
        # ★ 교차검증 2차는 아직 한 게 없어도 묻는다 — 중지하면 끝낸 **1차 매칭·검토**
        #   까지 사라진다(B1).  문구 첫 줄도 그 사실을 말한다.
        cross_b = self._reverse and self._cross
        if done <= 0 and not cross_b:
            return True                      # 아직 한 것이 없다 — 묻지 않는다
        from PyQt6.QtWidgets import QMessageBox
        was_visible = self._loading.isVisible()
        msg = getattr(self._loading, "_label", None)
        keep_msg = msg.text() if msg is not None else ""
        if was_visible:
            self._loading.hide()
        r = sheets.ask(
            self, i18n.KO.MATCH_CANCEL_CONFIRM_TITLE,
            ((i18n.KO.CROSS_FIRST_LOSS_LINE + "\n\n") if cross_b else "")
            + i18n.KO.MATCH_CANCEL_CONFIRM_FMT.format(done=done, total=total),
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
            labels={QMessageBox.StandardButton.Yes: i18n.KO.BTN_STOP_MATCHING,
                    QMessageBox.StandardButton.No: i18n.KO.BTN_KEEP_MATCHING},
        )
        if r == QMessageBox.StandardButton.Yes:
            return True
        # ★ 되돌리기 전에 **이 페이지가 아직 화면에 있는지** 확인한다.  위 `ask` 는
        #   중첩 이벤트 루프라 그동안 워커 시그널이 계속 배달된다 — 확인창을 읽는 몇 초
        #   사이에 매칭이 끝나 검토 화면으로 넘어가 있을 수 있다.  그때 오버레이를
        #   되살리면 부모가 숨겨져 있어 화면에는 안 나타나면서 앱 전역 입력 잠금만
        #   걸리고, 보상 해제인 hideEvent 도 오지 않아 **키보드가 통째로 죽는다.**
        #   이미 다음 단계로 넘어갔다면 되돌릴 것도 없다.
        if was_visible and self.isVisible():  # 되돌린다 — 작업은 계속 돌고 있다
            self._loading.show_overlay(keep_msg, cancelable=True)
            if total > 0:
                self._loading.set_progress(done, total, keep_msg)
        return False

    def _cancel_progress(self) -> tuple[int, int]:
        """확인창에 넣을 '지금까지 얼마나 했는가' — 단계에 따라 출처가 다르다.

        ★ **매칭이 시작된 뒤에는 매칭 진행을 보고한다.**  선계산 총량을 그대로 쓰면
        자동 매치 사슬이 도는 동안 [중지] 를 눌렀을 때 이미 100% 인 선계산 수치
        ('400 / 400')가 뜬다 — 사용자가 무엇을 버리는지 알 수 없다.  덮개를 사슬
        구간까지 이어받으면서 [중지] 가 그 구간 내내 보이게 됐으므로 함께 맞춘다.
        """
        state = self._state
        if state is not None and self._current is not None:
            done = len(state.matches) + sum(
                len(v) for v in state.no_match.values()
            )
            return done, done + len(state.queue)
        done = int(getattr(self, "_precompute_done", 0) or 0)
        total = int(getattr(self, "_precompute_total", 0) or 0)
        if total > 0:
            return done, total
        if state is not None:
            done = len(state.matches)
            return done, done + len(state.queue)
        return 0, 0

    # ------------------------------------------------------------------
    def _detach_worker(self) -> None:
        """살아있는 매칭 워커의 시그널을 끊고 중단 + 대기.

        wait() 가 timeout 으로 끝나도 ‘늦게 도착한 done’ 이 새 후보 리스트를
        덮어쓰지 않게 시그널부터 끊는다.  참조는 호출자가 정리한다."""
        w = self._worker
        if w is None:
            return
        try:
            w.signals.progress.disconnect()
            w.signals.done.disconnect()
            w.signals.failed.disconnect()
        except (TypeError, RuntimeError):
            pass
        if w.isRunning():
            w.stop()
            w.wait(500)
        if w.isRunning():
            # 아직 도는 QThread 는 참조를 버리면 파괴돼 앱이 꺼진다 — 끝날 때까지 붙든다.
            _LIVE_MATCHERS.add(w)
            w.finished.connect(lambda x=w: _LIVE_MATCHERS.discard(x))

    def clear_session_caches(self) -> None:
        """새 검증을 시작할 때 — 지난 실행의 점수 · 특징을 버린다(최적화 검토 2).

        캐시 키는 (기준, 검증) 경로뿐이라, 장비가 같은 경로로 사진을 다시 쓰면 다음 실행이 옛 점수를
        썼다(실패 검토 점수 · 기본 모드 자동 매칭).  **새 객체로 바꾼다** — 끝나지 않은 옛 워커가 늦게
        쓰더라도 옛 객체에 쓰고 새 실행에는 닿지 않는다.  교차검증 2차 · 다중 장비 구간은
        ``_on_start`` 를 거치지 않으므로 한 실행 안에서는 지금처럼 함께 쓴다(그래서 ``load_state`` 에서
        비우지 않는다)."""
        self._stop_precompute_worker()
        self._slot_cache = SlotFeatureCache()
        self._score_cache = SlotScoreCache()
        self._review_scores = SlotScoreCache()

    def _stop_precompute_worker(self) -> None:
        """현재 precompute 워커의 시그널을 모두 끊고 중단 + 대기.

        - 다음 _start_precompute 호출 전에 호출되어 ‘이전 워커의 늦은 시그널이
          새 워커 상태를 건드리는’ race 를 방지.
        - 매칭 완료 (queue 비움) 시점에도 호출되어 단일 모드 → 결과 페이지로
          넘어갈 때 백그라운드 워커가 헛돌지 않도록 정리.

        상단 상태 라벨은 워커가 없어도 항상 비운다.
        """
        w = self._precompute_worker
        if w is not None:
            # ★ `phase` 도 포함한다 — 빠져 있어서 죽은 워커가 계속 `_on_precompute_phase`
            #   에 연결된 채 남았다(지금은 `_precompute_signal_is_current` 가 막아 주지만,
            #   '끊는다'고 적어 놓고 하나만 안 끊는 건 다음 사람을 오도한다).
            for sig in (w.signals.progress, w.signals.slot_finished,
                        w.signals.finished, w.signals.failed, w.signals.phase):
                try:
                    sig.disconnect()
                except (TypeError, RuntimeError):
                    pass
            if w.isRunning():
                w.stop()
                w.wait(500)
            # 죽은 워커 핸들을 남기지 않는다 — `_on_precompute_finished` 의 failed_set 조회와
            # `showEvent` 가 이걸 그대로 읽는다.
            self._precompute_worker = None
        self.bg_status_label.setText("")

    # ------------------------------------------------------------------
    def _take_classical_refs(self) -> None:
        """사전 계산 워커가 주 방식이 아닌 고전 채점으로 점수를 낸 ref 를 모은다(좌표 · 고효율)."""
        w = self._precompute_worker
        if (self._coord_mode or self._efficiency_mode) and w is not None:
            self._coord_classical_refs |= set(getattr(w, "classical_refs", ()) or ())

    def _advance(self) -> None:
        if self._state is None or self._aborted:
            return                           # 중지된 세션 — 사슬을 잇지 않는다
        if not self._state.queue:
            self._current = None
            self.center_img.clear_image()
            self.slot_label.setText("")
            self._clear_progress()
            # ★ 23안 — 이 앱에서 '수 분짜리 작업의 끝' 은 여기 한 곳이다(자동 매칭).
            #   눈금이 완료색으로 200ms 머문 **뒤** 오버레이가 걷힌다 — 다른 창을
            #   보던 사용자의 주변시에 걸리라고 둔 단 하나의 틱이다.  스캔·썸네일·
            #   엑셀 저장 같은 짧은 작업에는 달지 않는다(시안 명시).
            self._loading.finish_tick(then=self._loading.hide_overlay)
            # 백그라운드 사전 계산이 아직 돌고 있으면 즉시 중단 — 매칭이 끝났으니
            # 이후 슬롯 점수는 더 이상 필요 없음 (CPU/RAM 회수).
            self._stop_precompute_worker()
            self.finished.emit()
            return

        self._current = self._state.queue[0]
        self._show_center(self._current)
        self._set_progress(self._current.slot, len(self._state.matches),
                           len(self._state.matches) + len(self._state.queue))

        val_items = self._state.val_pool.get(self._current.slot, [])
        if not val_items:
            self._confirm_no_match()          # 모달 없이 조용히 (Bug #4 — 모달 폭격)
            return
        self._launch_matcher(self._current, val_items)

    def _launch_matcher(self,
                        ref: ImageItem,
                        val_items: list[ImageItem]) -> None:
        self._detach_worker()

        # 고속 모드 자동 — 선계산된 결과(_fast_results)가 있으면 즉시 응답
        # (사진 한 장씩 백그라운드 계산 없이 바로 매칭, #2/#3).
        if self._fast_mode:
            key = (ref.slot, ref.path)
            if key in self._fast_results:
                by_path = {v.path: v for v in val_items}
                cands = []
                # 좌표 모드: 음수 score(허용범위 초과 근접 1장)도 포함
                effective_threshold = -float("inf") if self._coord_mode else self._threshold
                for vp, s in self._fast_results[key]:
                    vitem = by_path.get(vp)
                    if vitem is not None and s >= effective_threshold:
                        cands.append(Candidate(item=vitem, score=float(s)))
                cands.sort(key=lambda c: c.score, reverse=True)
                self._on_matcher_done(cands)
                return

        # 점수 사전 계산이 끝나 있으면 캐시 조회만으로 즉시 응답.
        val_paths = [v.path for v in val_items]
        if self._score_cache.has_all_pairs(ref.slot, ref.path, val_paths):
            cached: list = []
            for v in val_items:
                s = self._score_cache.get_pair(ref.slot, ref.path, v.path)
                if s is not None and s >= self._threshold:
                    cached.append(Candidate(item=v, score=float(s)))
            cached.sort(key=lambda c: c.score, reverse=True)
            self._on_matcher_done(cached)
            return

        # 사전 계산이 안 됐거나 누락된 경우 — 기존 워커 fallback.
        # 일부 쌍만 빠졌으면(사전 계산에서 검증 사진 하나가 깨지는 등) **빠진 쌍만** 채점해 합친다 —
        # 예전엔 그 슬롯의 기준 사진마다 검증 사진 전부를 한 스레드로 다시 채점했다(최적화 검토 10).
        # 기본 모드만 — 점수 캐시를 채우는 사전 계산과 이 워커가 같은 설정으로 채점하는 건 그때뿐이다.
        todo = val_items
        cached_scores: dict = {}
        if not self._efficiency_mode:
            todo = []
            for v in val_items:
                s = self._score_cache.get_pair(ref.slot, ref.path, v.path)
                if s is None:
                    todo.append(v)
                elif s >= self._threshold:
                    cached_scores[v.path] = float(s)
            if len(todo) == len(val_items):
                todo = val_items
        self._slot_cache.set_active(ref.slot)
        val_features = self._slot_cache.get_features(ref.slot) or {}
        # 모든 val 이 이미 캐시에 들어 있으면 ‘유사도 계산’ 모드.
        # 누락이 있으면 ‘특징 추출’ 모드로 표시.
        self._slot_features_ready = (
            len(val_features) >= len(todo)
            and all(it.path in val_features for it in todo)
        )
        loading_fmt = (
            i18n.KO.LOAD_SCORING if self._slot_features_ready
            else i18n.KO.LOAD_FEATURE
        )
        self._loading.show_overlay(
            loading_fmt,
            cancelable=True,
        )
        self._current_loading_fmt = loading_fmt

        cfg = self._engine_cfg
        if self._efficiency_mode:
            # 고효율인데 선계산 결과가 없다(사전 계산 실패 · 중단) — 임베딩 없이 기본 모드와 같게
            # 채점하고 그 줄에 '기본 방식 점수' 표식을 단다(A1).  고효율 cfg 를 그대로 넘기면
            # '전체 항 + 중앙가중 0.5' 라는 어느 모드에도 없는 점수가 나왔다.
            cfg = config.basic_scoring(cfg)
            self._coord_classical_refs.add((ref.slot, ref.path))
        part = todo is not val_items
        self._worker = MatcherWorker(
            ref, todo, threshold=self._threshold,
            val_features=val_features,
            # 일부만 채점할 때는 슬롯 특징 캐시를 그 일부로 채우지 않는다(다음 기준이 덜 찬 캐시를 본다).
            slot_cache=None if part else self._slot_cache,
            cfg=cfg,
        )
        self._worker.signals.progress.connect(self._on_matcher_progress)
        self._worker.signals.done.connect(
            partial(self._on_partial_matcher_done, val_items, cached_scores) if part
            else self._on_matcher_done)
        self._worker.signals.failed.connect(self._on_matcher_failed)
        self._worker.start()

    def _on_partial_matcher_done(self, val_items, cached_scores, computed) -> None:
        self._on_matcher_done(merge_scores(val_items, cached_scores, computed))

    def _on_matcher_failed(self, msg: str) -> None:
        """매칭 워커 실패 — **오버레이를 풀고 다음 ref 로 넘어간다.**

        ``MatcherWorker.run`` 은 ``done`` 또는 ``failed`` 중 하나만 낸다.  예전엔
        여기서 오버레이 문구만 갈아 끼워서, ref 하나의 특징 추출이 실패하면
        차단 오버레이가 뜬 채 **영구히 멈췄다**.  ``_on_precompute_failed`` 가
        같은 함정(Bug #6)을 이미 고쳤는데 이쪽만 남아 있었다 — 같은 규칙을 쓴다:
        **실패도 하나의 결과다.  후보 0개로 취급하고 진행을 계속한다.**"""
        try:
            self._loading.hide_overlay()
        except Exception:
            pass
        if self.bg_status_label is not None and msg:
            self.bg_status_label.setText(msg)
        # 후보 0개와 동일 경로 — '매칭 없음' 확정.
        self._on_matcher_done([])

    def _on_matcher_progress(self, done: int, total: int) -> None:
        msg = getattr(self, "_current_loading_fmt", i18n.KO.LOAD_FEATURE)
        self._loading.set_progress(done, total, msg)

    def _on_matcher_done(self, candidates: list) -> None:
        self._update_auto_progress()
        # 이벤트 루프에 한 번 양보해 진행 라벨이 보이도록 QTimer.singleShot 으로 defer.
        if not candidates:
            call_later(self, 0, self._confirm_no_match)
            return
        top = candidates[0]                  # 최고 점수 후보를 확정하고 다음 ref 로
        call_later(self, 0, lambda: self._on_pick(
            ThumbEntry(item=top.item, extra={"score": float(top.score)})
        ))

    def _update_auto_progress(self) -> None:
        """자동 매치 진행 표시 — done / total ref.  **덮개도 여기서 책임진다.**

        ★ 예전엔 `set_progress` 만 불렀다.  그런데 `set_progress` 는 **숨은 오버레이를
        다시 띄우지 않는다** — 선계산이 끝나며 오버레이를 내린 뒤로는 자동 매치 사슬이
        끝까지 **덮개 없이** 돌았다(실측 ref 400장: 오버레이는 479ms 에 사라지고 사슬은
        3.0초에 끝나 **88.6%** 가 무방비였다).  그 구간에 남아 있던 Ctrl+Z / [되돌리기]
        가 한 번만 눌려도, 이미 예약돼 있던 `singleShot(0, _on_pick)` 이 바뀐 `_current`
        에 적용돼 **ref↔val 이 한 칸씩 밀린 채 끝까지 복구되지 않는다**(실측 200쌍 중
        157쌍이 엉뚱한 val 로 확정 — 개수·중복·누락은 정상이라 엑셀에서 티가 안 난다).

        그래서 '작업 중에는 덮는다' 는 이 저장소의 로딩 계약을 그대로 지킨다: 진행을
        보고하는 이 한 곳이 덮개도 다시 세운다.  해제는 `_advance` 의 빈-큐 분기
        **한 곳**뿐이다(끝은 한 곳).  ``is_retiring`` 까지 보는 이유는 최소 표시 래치·
        퇴장 페이드 중에는 `isVisible()` 이 아직 True 이기 때문이다.
        """
        if self._state is None:
            return
        if (not self._loading.isVisible()) or self._loading.is_retiring():
            self._loading.show_overlay(i18n.KO.LOAD_AUTO_MATCH, cancelable=True)
        done = len(self._state.matches) + sum(
            len(v) for v in self._state.no_match.values()
        )
        total = done + len(self._state.queue)
        # 총량을 모르는 경우(total<=0)엔 set_progress 가 busy 로 떨어진다 — 0 에 멈추지 않는다.
        self._loading.set_progress(
            done, total,
            i18n.KO.LOAD_AUTO_MATCH,
        )

    # ------------------------------------------------------------------
    def _show_center(self, item: ImageItem) -> None:
        self.center_img.set_image(item.path)
        # Stage 2 도 파일명은 미표시, Slot 만 노출 (요청 사항).
        self.slot_label.setText(wafer_title(item.slot, self._slot_numbers.get(item.slot)))

    def _on_pick(self, entry: ThumbEntry) -> None:
        # 중지된 세션에는 아무것도 확정하지 않는다 — 이미 예약된 콜백이 남아 있다.
        if self._state is None or self._current is None or self._aborted:
            return
        ref = self._current
        val = entry.item
        score = float(entry.extra.get("score", 0.0)) if entry.extra else 0.0
        match = MatchResult(
            slot=ref.slot,
            ref_path=ref.path,
            val_path=val.path,
            score=score,
        )
        self._state.matches.append(match)
        self._state.queue.pop(0)
        self.match_confirmed.emit(match)     # 상위가 이걸로 자동 저장한다 — skipped_changed 를 또 보내면 두 번 저장
        self._advance()

    # ------------------------------------------------------------------
    def _confirm_no_match(self) -> None:
        """매칭 없음 확정 — 미탐 시트에 들어간다.

        ★ 가시성(`isVisible`)을 보지 않는다 — 페이지 전환 애니메이션 동안에는 False 라,
        보면 자동 사슬이 조용히 끊겼다('가끔 매칭이 안 도는' 버그).
        """
        if self._state is None or self._current is None:
            return
        item = self._current
        self._state.queue.pop(0)
        self._state.no_match[item.slot].append(item)
        self._refresh_skipped_panel()
        self.skipped_changed.emit()
        self._advance()

    # ------------------------------------------------------------------
    def _refresh_skipped_panel(self) -> None:
        """상단 [매치 없음 사진 보기 (n)] 버튼 — 0 이면 완전히 숨긴다."""
        if self._state is None:
            self.btn_view_skipped.setText(
                i18n.KO.BTN_VIEW_SKIPPED_FMT.format(n=0)
            )
            self.btn_view_skipped.setVisible(False)
            return
        total = sum(len(v) for v in self._state.no_match.values())
        self.btn_view_skipped.setText(
            i18n.KO.BTN_VIEW_SKIPPED_FMT.format(n=total)
        )
        self.btn_view_skipped.setVisible(total > 0)

    def _open_skipped_dialog(self) -> None:
        """[매치 없음 사진 보기] 클릭 → 큰 팝업에 모아 표시."""
        if self._state is None:
            return
        from PyQt6.QtWidgets import QDialog as _QDialog
        dlg = _QDialog(self)
        # 닫는 즉시 C++ 위젯 해제 — 버튼 클릭마다 누적되지 않도록.
        dlg.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        dlg.setWindowTitle(i18n.KO.SKIPPED_DIALOG_TITLE)
        dlg.setModal(True)
        from PyQt6.QtWidgets import QApplication as _QA
        scr = (self.screen() if hasattr(self, "screen") else None) \
            or _QA.primaryScreen()
        if scr is not None:
            g = scr.availableGeometry()
            dlg.resize(min(1200, int(g.width() * 0.9)),
                       min(800, int(g.height() * 0.85)))
        else:
            dlg.resize(1200, 800)
        layout = QVBoxLayout(dlg)
        layout.setContentsMargins(16, 16, 16, 16)
        layout.setSpacing(10)

        none_slots = sorted(s for s, v in self._state.no_match.items() if v)
        if not none_slots:
            lab = QLabel(i18n.KO.SKIPPED_DIALOG_EMPTY, dlg)
            lab.setProperty("role", "muted")
            layout.addWidget(lab)
        else:
            scroll = QScrollArea(dlg)
            scroll.setWidgetResizable(True)
            scroll.setFrameShape(QScrollArea.Shape.NoFrame)
            host = QWidget()
            hl = QVBoxLayout(host)
            hl.setContentsMargins(4, 4, 4, 4)
            hl.setSpacing(10)
            n = sum(len(self._state.no_match[s]) for s in none_slots)
            hdr = QLabel(i18n.KO.SKIPPED_SECTION_NO_MATCH_FMT.format(n=n), host)
            hdr.setProperty("role", "sectionDanger")
            hl.addWidget(hdr)
            for slot in none_slots:
                sec = SlotSection(slot, columns=4, select_mode=False, parent=host)
                sec.set_entries([ThumbEntry(item=it) for it in self._state.no_match[slot]])
                hl.addWidget(sec)
            hl.addStretch(1)
            scroll.setWidget(host)
            layout.addWidget(scroll, stretch=1)

        bar = QHBoxLayout()
        bar.addStretch(1)
        close = NeonButton(i18n.KO.MSG_BTN_CLOSE, role="ghost")      # S14 — 닫기만 한다
        close.clicked.connect(dlg.accept)
        bar.addWidget(close)
        layout.addLayout(bar)
        sheets.run(dlg, full_bleed=True)
