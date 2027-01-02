"""결과 요약 / 엑셀 저장 페이지."""

from __future__ import annotations

import logging
from datetime import datetime
from pathlib import Path

from PyQt6.QtCore import Qt, QTimer, pyqtSignal
from PyQt6.QtWidgets import (QFrame, QHBoxLayout, QLabel,
                              QVBoxLayout, QWidget)

from ... import i18n
from .. import motion
from .. import theme
from ...models.result import FinalResult, cannot_lines
from ...workers.exporter import ExcelExporter
from ..detached import stop_export
from ..folder_picker import SavePicker
from ..widgets.app_logo import build_logo_label
from ..widgets.loading_overlay import LoadingOverlay
from ..widgets.neon_button import NeonButton
from ..widgets.neon_card import NeonCard
from ..widgets.wafer_map_view import render_map_png
from ..widgets import sheet_host as sheets
from ... import config as _config
from ..widgets.check_box import CheckBox

# 조용히 삼키던 사실을 남기는 로거 — `main._setup_logging` 이 캐시 폴더의 app.log 로
# 보낸다(`ui/main_window.py` 와 같은 이름 규칙).
_LOG = logging.getLogger("aoi.ui")

# 허용 오차 폴백 — 값이 안 들어왔을 때만 쓴다.  **단일 출처는 config** 다
# (예전엔 리터럴 500 이 곳곳에 박혀 있어 기본값을 바꿔도 옛 값이 되살아났다).
_DFLT_TOL = _config.DEFAULT_COORD_TOLERANCE


def _clear_layout(layout) -> None:
    """레이아웃을 비우고 **중첩 레이아웃 안의 위젯까지** 지운다.

    `item.widget()` 만 보면 `addLayout` 으로 들어간 것들을 놓친다 — 그 안의 위젯은
    부모(카드)를 그대로 두고 있어서 레이아웃에서 빠져도 화면에 남는다.
    """
    while layout.count():
        item = layout.takeAt(0)
        w = item.widget()
        if w is not None:
            w.setParent(None)          # 이벤트 루프를 안 돌려도 즉시 화면에서 빠지게
            w.deleteLater()
            continue
        child = item.layout()
        if child is not None:
            _clear_layout(child)
            child.deleteLater()


class ResultPage(QWidget):
    """검증 결과 요약 + 저장."""

    new_session_requested = pyqtSignal()
    # 결과 → 검토 화면 복귀(U-10).  main_window 가 검토 결과를 보존한 채 되돌린다.
    back_to_review_requested = pyqtSignal()
    # 결과 화면에서 결과가 바뀌었음(실패 검토로 신규 매치 확정 등).
    # ★ 이걸 상위로 되돌리지 않으면, 검토로 갔다 재완료할 때 새 FinalResult 가
    #   만들어지며 여기서 만든 매치가 조용히 사라진다.
    result_edited = pyqtSignal(list, list)      # (matches, unmatched_refs)
    # 기준 1 ↔ 검증 여러 장비 — 위 장비 버튼(번호)을 눌렀다(`set_equipments`).
    equip_requested = pyqtSignal(int)
    # 엑셀을 저장했다 — 끝낸 검증 기록이 파일 이름을 따라간다(`ui/finished_flow.py`).
    saved = pyqtSignal()
    # '비교 못 함' 웨이퍼의 [다시 읽기] — 스캔 · 설정을 든 창이 한다(`ui/reread_flow.py`).
    reread_requested = pyqtSignal()

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self._result: FinalResult | None = None
        self._template_path: Path | None = None
        # 결과 파일이 놓일 경로 — [검증 시작] 이 정해 둔 이름.  ★ 파일은 아직 없다:
        # [엑셀로 저장] 에서 이름을 확정하는 순간 exporter 가 그 자리에 만든다.
        self._target_path: Path | None = None
        # 저장 창 이름 아래 칸(장비·Layer·자재)의 추천값 — `set_title_fields`.
        self._title_fields: dict[str, str] | None = None
        self._save_path: Path | None = None
        # 매치 실패 사진 검토(#8) 에 필요한 외부 데이터 — main_window 가 주입.
        self._val_pool: dict | None = None
        self._score_cache = None
        # 효율 모드 선계산 top-K — 실패 검토에서 후보 풀≥300 일 때 재사용 (#1).
        self._fast_results: dict | None = None
        self._review_scores = None
        self._coord_classical_refs: frozenset = frozenset()
        self._match_coords: dict = {}           # {"ref"|"val": 그 방향 매칭이 비교한 좌표 사본}
        self._coord_mode: bool = False
        self._tolerance: float = _DFLT_TOL
        self._loading = LoadingOverlay(self)
        self._loading.cancel_requested.connect(self._on_export_cancel)
        self._exporter: ExcelExporter | None = None
        # 이번 결과를 한 번이라도 저장했는가 — [새 검증 시작] 확인의 근거(U-06).
        self._exported = False
        # 전에 저장한 결과를 다시 열어 아직 고치지 않았다 — 버려도 잃는 것이 없다.
        self._untouched = False
        # 이 결과가 끝낸 검증 기록에 남았다 — 같은 폴더를 넣으면 다시 열린다.
        self._kept = False
        # 저장한 뒤에 결과가 바뀌었다 — 저장한 파일은 옛 결과다(`mark_changed`).  다시 저장하면 지운다.
        self._resave = False
        self._saved_picks = None            # 마지막으로 저장한 짝들(:meth:`_picks`) — 검토를 다녀온 결과와 견준다
        # 검토하시는 동안 뒤에서 준비한 것(`workers/review_ahead.ReviewAhead`, 없으면 None) — 창이 넣고 뺀다.
        self._ahead = None
        # 여러 검증 장비 — 엑셀 저장 때 장비마다의 결과를 받아 오는 함수(None = 한 장비).
        self._results_provider = None
        # 세션 없이 결과만 보일 때의 저장 위치 창 — 비동기(`ui/folder_picker.py`).
        self._save_picker = SavePicker(self, purpose="result_save")
        self._save_picker.picked.connect(self._on_save_picked)
        self._build()

    # ------------------------------------------------------------------
    def _build(self) -> None:
        root = QVBoxLayout(self)
        pm = theme.PROFILE.page_margin
        root.setContentsMargins(pm, 16, pm, pm)
        root.setSpacing(20)

        # 로고는 표제 줄 왼쪽 끝 — 설정 화면과 같은 머리말.
        head = QHBoxLayout()
        head.setSpacing(16)
        head.addWidget(build_logo_label(self))
        self.title = QLabel(i18n.KO.RESULT_TITLE, self)
        self.title.setProperty("role", "title")
        head.addWidget(self.title)
        head.addStretch(1)
        root.addLayout(head)

        # 기준 1 ↔ 검증 여러 장비 — 어느 장비의 결과를 볼지(사용자 결정 2026-10-26).
        #   장비가 하나면 줄째 숨는다.
        self._equip_host = QWidget(self)
        self._equip_lay = QHBoxLayout(self._equip_host)
        self._equip_lay.setContentsMargins(0, 0, 0, 0)
        self._equip_lay.setSpacing(8)
        self._equip_host.setVisible(False)
        root.addWidget(self._equip_host)

        # 요약 카드 — ★ 폭을 묶는다.  1600px 창에서 카드가 화면 끝까지 늘어나면
        #   짧은 문장 몇 줄이 가로로 흩어져 '빈 카드' 처럼 보인다.  읽기 좋은 폭으로
        #   제한하면 남는 여백이 사고가 아니라 의도로 읽힌다.
        self._summary_card = NeonCard(role="card", parent=self)
        self._summary_card.setMaximumWidth(820)
        self._summary_layout = self._summary_card.body()
        # ★ `addWidget(..., alignment=AlignLeft)` 로 왼쪽에 붙이지 **않는다.**  정렬 플래그를
        #   주면 Qt 는 위젯을 늘리지 않고 **sizeHint 크기 그대로** 놓는데(실측 폭 306px),
        #   그러면 안쪽 줄바꿈 라벨이 좁아져 줄 수가 늘고 — 높이는 이미 정해진 뒤라 —
        #   통계 숫자와 파일 경로가 세로로 잘린다(실측 타일 35px / 필요 69px).
        #   대신 스트레치로 밀어 왼쪽에 두면 폭은 maximumWidth 까지 정상적으로 늘어난다.
        card_row = QHBoxLayout()
        card_row.setContentsMargins(0, 0, 0, 0)
        # 카드가 먼저 늘어나 maximumWidth 에서 멈추고, **남는 폭은 오른쪽 스페이서**가
        # 가져간다 — 그래야 카드가 왼쪽에 붙는다(스페이서가 없으면 남는 폭이 양쪽으로
        # 갈려 카드가 가운데로 밀린다).
        card_row.addWidget(self._summary_card, 100)
        card_row.addStretch(1)
        root.addLayout(card_row)

        # 엑셀 저장 — 옵션 · 파일 이름 · 저장 버튼을 요약 바로 아래 한 묶음으로.
        self._save_card = NeonCard(role="card", parent=self)
        self._save_card.setMaximumWidth(820)
        save_row = QHBoxLayout()
        save_row.setContentsMargins(0, 0, 0, 0)
        save_row.addWidget(self._save_card, 100)
        save_row.addStretch(1)
        root.addLayout(save_row)
        root.addStretch(1)

        # ★ 엑셀 저장 옵션을 **모두 한 줄에** 모은다(사용자 선택 1안).
        #   전에는 '원본 화질' 은 버튼 줄 위, '전체 양식' 은 버튼 줄 아래로 갈라져
        #   110px 떨어져 있었다(실측).  전부 '엑셀로 저장' 에만 걸리는 옵션인데
        #   버튼 줄이 사이를 가르니, 원본 화질이 저장 옵션인지 화면 보기 옵션인지
        #   알 수 없었다.  옵션 → 실행 순서로 위에서 아래로 읽히게 한다.
        #   기본은 모두 해제 — 가볍고 빠른 출력이 기본값이다.
        #   ★ 옵션과 [엑셀로 저장] 을 한 카드(`_save_card`)에 담아 소속을 보인다 —
        #     떨어져 있을 때 '화면 보기 옵션' 으로 오독됐다.  앞에 캡션을 세워
        #     무엇에 걸리는 옵션인지 밝힌다.
        opt_row = QHBoxLayout()
        opt_row.setSpacing(24)
        opt_caption = QLabel(i18n.KO.EXPORT_OPTIONS_CAPTION, self)
        opt_caption.setProperty("role", "colHead")
        opt_row.addWidget(opt_caption)
        self.unmatched_original_chk = CheckBox(
            i18n.KO.EXPORT_UNMATCHED_ORIGINAL_LABEL, self,
        )
        self.unmatched_original_chk.setChecked(False)
        # 시작부터 포커스 테두리가 뜨지 않게 — 눌렀을 때만 포커스를 받는다.
        self.unmatched_original_chk.setFocusPolicy(Qt.FocusPolicy.ClickFocus)
        self.unmatched_original_chk.setToolTip(
            i18n.KO.EXPORT_UNMATCHED_ORIGINAL_TOOLTIP
        )
        opt_row.addWidget(self.unmatched_original_chk)

        self.original_quality_chk = CheckBox(
            i18n.KO.EXPORT_ORIGINAL_QUALITY_LABEL, self,
        )
        self.original_quality_chk.setChecked(False)
        self.original_quality_chk.setFocusPolicy(Qt.FocusPolicy.ClickFocus)
        self.original_quality_chk.setToolTip(
            i18n.KO.EXPORT_ORIGINAL_QUALITY_TOOLTIP
        )
        opt_row.addWidget(self.original_quality_chk)
        opt_row.addStretch(1)

        # ★ 29안 — '사진을 원본 화질로' 는 '미매칭만 원본' 을 **삼킨다**
        #   (`exporter._embed_image_path` 가 전역 옵션에서 먼저 끊는다).  지금까지는
        #   둘 다 켤 수 있었고, 그때 앞의 체크는 **아무 일도 하지 않으면서 켜져**
        #   있었다 — 화면이 사실과 다른 상태를 보여 준 것이다.  삼켜지는 쪽을
        #   비활성으로 내려 '지금은 의미 없음' 을 화면이 직접 말하게 한다.
        #   (묶음 캡션은 사용자 결정으로 삭제 — 배치·순서는 현행 그대로다.)
        self.original_quality_chk.toggled.connect(self._sync_option_dependency)

        self._sync_option_dependency(self.original_quality_chk.isChecked())

        # ★ 31안 — 누르기 **전에** 목적지를 말한다.  [엑셀로 저장] 을 눌러야
        #   저장 대화상자에서 파일명을 처음 봤고, 두 번째 저장부터는 대화상자
        #   없이 같은 경로에 **덮어쓰는데** 그 사실이 버튼에 드러나지 않았다.
        #   덮어쓰기가 놀람이 아니라 예고가 된다.
        target_row = QHBoxLayout()
        self.save_target_label = QLabel("", self)
        self.save_target_label.setProperty("role", "muted")
        target_row.addWidget(self.save_target_label)
        # '저장 완료 HH:MM' — 목적지 바로 옆.  예전엔 같은 경로를 요약 카드에도 한 번 더
        # 적었다(한 화면에 같은 경로가 두 번).  같은 줄 안이라 숨겨도 높이는 그대로다 —
        # 비어 있을 때 숨기는 것은 빈 칸의 간격이 경로를 버튼 끝선에서 밀어내서다.
        self._saved_label = QLabel("", self)
        self._saved_label.setProperty("role", "statusPass")
        self._saved_label.setVisible(False)
        target_row.addWidget(self._saved_label)
        self._resave_label = QLabel(i18n.KO.RESAVE_NEEDED, self)
        self._resave_label.setProperty("role", "warn")
        self._resave_label.setVisible(False)
        target_row.addWidget(self._resave_label)
        target_row.addStretch(1)

        bar = QHBoxLayout()
        self.new_btn = NeonButton(i18n.KO.BTN_NEW_SESSION, role="ghost")
        self.new_btn.clicked.connect(self._on_new_session)
        bar.addWidget(self.new_btn)

        # ★ 예전엔 여기서 별도의 '매칭 결과 검토' 다이얼로그를 열었다.  그런데 전용
        #   검토 페이지가 이미 상위 기능(스왑·차순위·매치 없음)을 갖고 있어, 결과
        #   화면이 기능이 더 적은 다른 검토를 또 권하는 꼴이었다('검토' 가 세 이름·세
        #   화면으로 갈렸다).  다이얼로그를 없애고 **그 검토 화면으로 되돌아간다**.
        self.review_btn = NeonButton(i18n.KO.BTN_BACK_TO_REVIEW, role="ghost")
        self.review_btn.clicked.connect(self.back_to_review_requested.emit)
        bar.addSpacing(24)
        bar.addWidget(self.review_btn)
        bar.addStretch(1)      # F10 — 왼쪽 '돌아가기·끝내기' | 오른쪽 '이 결과로 할 일'

        # Wafer map — 슬롯별/LOT 합산 결함 분포(매치됨/미매치).  엑셀에도 같은 그림이 간다.
        self.wafer_map_btn = NeonButton(i18n.KO.WAFER_MAP_BUTTON, role="ghost")
        self.wafer_map_btn.clicked.connect(self._on_wafer_map)
        bar.addWidget(self.wafer_map_btn)

        # 매치 실패 사진 검토 — 엑셀 저장 직전, 마지막 한 번 더 매칭 기회 (#8).
        # ★ warn(주의색)은 예외 상태 경고 전용이다 — 권장 이동 액션에 쓰면
        #   '위험한 동작' 처럼 읽힌다.  검토 권장은 상단 안내문이 담당한다.
        self.review_unmatched_btn = NeonButton(
            i18n.KO.BTN_REVIEW_UNMATCHED, role="ghost",
        )
        # ★ 고정 최소 폭을 두지 않는다 — 200/240 px 하한 때문에 800×600 창에서 버튼 줄이
        #   창보다 넓어져 [엑셀로 저장] 이 오른쪽 끝에서 잘렸다(실측 2026-11-24).
        self.review_unmatched_btn.clicked.connect(self._on_review_unmatched)
        bar.addWidget(self.review_unmatched_btn)

        self.export_btn = NeonButton(i18n.KO.BTN_EXPORT_EXCEL, role="primary")
        self.export_btn.setMinimumWidth(160)      # 주 버튼은 조금 넓게 — 줄이 창을 넘지 않는 만큼만
        self.export_btn.setMinimumHeight(46)
        self.export_btn.clicked.connect(self._on_export)
        target_row.addWidget(self.export_btn)
        # 옵션 줄과 실행 줄은 한 덩어리로 읽혀야 한다 — 요약 바로 아래 카드 하나에 담는다.
        self._save_card.body().addLayout(opt_row)
        self._save_card.body().addLayout(target_row)
        root.addLayout(bar)

        # ★ 크레딧은 여기 두지 않는다 — 상태바(`main_window._credit_label`)가 모든
        #   화면에 공통으로 띄운다.  둘 다 두면 한 화면에 두 번 보인다.

    # ------------------------------------------------------------------
    def show_result(self, result: FinalResult,
                    template_path: Path | None = None,
                    target_path: Path | None = None,
                    val_pool: dict | None = None,
                    score_cache=None,
                    fast_results: dict | None = None,
                    coord_mode: bool = False,
                    tolerance: float = _DFLT_TOL,
                    review_scores=None,
                    coord_classical_refs=(),
                    match_coords: dict | None = None) -> None:
        # ★ 새 결과가 들어오면 '저장했음' 은 무효다.  검토로 되돌아가 결과를 바꾼 뒤
        #   다시 들어오는 경로도 여기를 지나므로 자연히 리셋된다.
        if result is not self._result:
            self._exported = False
            self._untouched = False
            # ★ 저장 경로도 함께 버린다.  ResultPage 는 세션마다 새로 만들지 않고
            #   하나를 재사용하므로, 남겨 두면 새 검증의 목적지 캡션이 **지난
            #   세션에 저장한 파일**을 가리킨다("다시 저장: 같은 파일에 덮어씀 ·
            #   옛 경로") — 누르기 전에 목적지를 보여주려던 것이 거짓말이 된다.
            self._save_path = None
        self._result = result
        # 교차검증은 2차 검토로만 돌아간다 — 버튼 이름 · 툴팁이 그것을 말한다(B2).
        cross = result.mode == "cross"
        self.review_btn.setText(i18n.KO.BTN_BACK_TO_REVIEW_CROSS if cross
                                else i18n.KO.BTN_BACK_TO_REVIEW)
        self.review_btn.setToolTip(i18n.KO.BACK_TO_REVIEW_CROSS_TIP if cross else "")
        self._template_path = template_path
        self._target_path = target_path
        # 매치 실패 검토에 사용할 후보 풀 / 점수 캐시 / 선계산 결과 (#8/#1).
        self._val_pool = val_pool
        self._score_cache = score_cache
        self._fast_results = fast_results
        # 실패 검토 창이 계산한 점수의 세션 보관처 + 좌표 세션의 고전 폴백 표식.
        # ★ 둘 다 **창보다 오래 산다** — [실패 검토] 는 누를 때마다 창을 새로 만든다.
        self._review_scores = review_scores
        self._coord_classical_refs = frozenset(coord_classical_refs or ())
        self._match_coords = match_coords or {}
        self._coord_mode = bool(coord_mode)
        self._tolerance = float(tolerance) if tolerance > 0 else _DFLT_TOL
        # 기존 요약 비우기 — ★ **중첩 레이아웃 안까지** 훑어야 한다.  통계 타일은
        #   `addLayout` 으로 들어간 QHBoxLayout 안에 있어서 `item.widget()` 이 None 이고,
        #   예전에는 그래서 지워지지 않았다.  타일은 카드를 부모로 두므로 레이아웃에서
        #   빠져도 **그 자리에 그대로 남아** 새 타일 뒤로 삐져나왔다(결과를 다시 그릴
        #   때마다 누적).  재귀로 위젯까지 확실히 지운다.
        _clear_layout(self._summary_layout)

        # 라인 헬퍼
        def line(text: str, role: str = "subtitle"):
            lab = QLabel(text, self._summary_card)
            lab.setProperty("role", role)
            lab.setWordWrap(True)
            self._summary_layout.addWidget(lab)

        line(i18n.KO.RESULT_MACHINES_FMT.format(ref=result.ref_machine,
                                                val=result.val_machine))

        # ★ 검증의 종착 화면인데 핵심 수치가 비슷한 크기의 문장 속에 묻혀 있었다.
        #   '몇 장이 맞았고 몇 장이 문제인가' 를 스크롤 없이 2초 안에 읽히게 타일로 낸다.
        self._summary_layout.addLayout(self._build_stat_tiles(result))

        # 견줄 수 없던 웨이퍼와 까닭 — 다시 읽거나 눈으로 견줄 수 있게 바로 옆에 버튼을 둔다.
        first, *rest = cannot_lines(result) or [""]
        if first:
            self._summary_layout.addLayout(self._build_cannot_row(first))
        for text in rest:
            line(text, role="warn")

        # 어느 폴더로 돌린 결과인지 — 타일 아래, 기준·검증 한 줄씩(드래그해 복사할 수 있다).
        if result.ref_root and result.val_root:
            for fmt, root in ((i18n.KO.RESULT_REF_ROOT_FMT, result.ref_root),
                              (i18n.KO.RESULT_VAL_ROOT_FMT, result.val_root)):
                path_lab = QLabel(fmt.format(path=root), self._summary_card)
                path_lab.setProperty("role", "muted")
                path_lab.setWordWrap(True)
                path_lab.setTextInteractionFlags(
                    Qt.TextInteractionFlag.TextSelectableByMouse)
                self._summary_layout.addWidget(path_lab)

        # 빈 쪽은 적지 않는다 — '검증 전용: 없음' 같은 줄은 읽을 것이 없다.
        if result.slot_only_ref:
            line(i18n.KO.RESULT_SLOT_ONLY_REF_FMT.format(
                names=", ".join(map(result.title, result.slot_only_ref))), role="muted")
        if result.slot_only_val:
            line(i18n.KO.RESULT_SLOT_ONLY_VAL_FMT.format(
                names=", ".join(map(result.title, result.slot_only_val))), role="muted")
        if result.dropped:
            line(i18n.KO.RESULT_DROPPED_FMT.format(names=", ".join(map(result.title, result.dropped))), role="muted")
        for side, fmt in (("ref", i18n.KO.RESULT_UNREAD_REF_FMT), ("val", i18n.KO.RESULT_UNREAD_VAL_FMT)):
            names = [result.title(n) for n, s in result.unread_slots if s == side]
            if names:
                line(fmt.format(names=", ".join(names)), role="muted")

        # 새 결과 — 저장 완료 표시를 비운다.  ★ 저장 성공 시트를 닫고 나면 화면에
        # '내가 저장을 했던가?' 에 답할 것이 아무것도 없었다(_exported 는 내부
        # 플래그였다).  자리는 [엑셀로 저장] 위 목적지 줄에 늘 있다.
        self._saved_label.setText("")
        self._saved_label.setVisible(False)
        self._resave_label.setVisible(self._resave)

        # 검토 가능한 매치 실패 사진이 있을 때만 검토 버튼 활성.
        n_unmatched = len(result.unmatched_refs)
        self.review_unmatched_btn.setEnabled(
            n_unmatched > 0 and self._val_pool is not None
        )
        if n_unmatched > 0:
            n_cannot = sum(1 for u in result.unmatched_refs if u.cannot)       # 위 숫자처럼 '매치 없음' 과 따로 센다
            self.review_unmatched_btn.setText(
                f"{i18n.KO.BTN_REVIEW_UNMATCHED} ({n_unmatched - n_cannot})"
                + (f" · {i18n.KO.STAT_CANNOT} ({n_cannot})" if n_cannot else ""))
        else:
            self.review_unmatched_btn.setText(i18n.KO.BTN_REVIEW_UNMATCHED)

        self._refresh_save_target()      # 31안 — 누르기 전에 목적지를

    # ------------------------------------------------------------------
    def _on_wafer_map(self) -> None:
        """Wafer map 시트 — 이번 결과의 슬롯별/LOT 합산 결함 위치."""
        if self._result is None:
            return
        from ..widgets.wafer_map_dialog import WaferMapDialog
        dlg = WaferMapDialog(self, result=self._result)
        sheets.run(dlg, full_bleed=True)
        dlg.dispose()

    # ------------------------------------------------------------------
    def _build_cannot_row(self, text: str) -> QHBoxLayout:
        """까닭과 버튼을 **한 줄에** — 낮은 창(800×640)에서 위 숫자가 눌려 잘리지 않게 줄을 늘리지 않는다."""
        row = QHBoxLayout()
        row.setSpacing(8)
        lab = QLabel(text, self._summary_card)
        lab.setProperty("role", "warn")
        row.addWidget(lab)
        row.addSpacing(4)
        self.reread_btn = NeonButton(i18n.KO.BTN_REREAD, role="ghost")
        self.reread_btn.clicked.connect(self.reread_requested.emit)
        self.eye_btn = NeonButton(i18n.KO.BTN_EYE_COMPARE, role="ghost")
        self.eye_btn.clicked.connect(self._on_eye_compare)
        self.eye_btn.setEnabled(self._val_pool is not None)
        for b in (self.reread_btn, self.eye_btn):
            b.setProperty("grade", "soft")
            b.setFocusPolicy(Qt.FocusPolicy.ClickFocus)     # 결과가 뜨자마자 포커스 테두리가 서지 않게
            row.addWidget(b)
        row.addStretch(1)
        return row

    def _on_eye_compare(self) -> None:
        """[눈으로 비교] — '비교 못 함' 사진만 골라 연다.  일부만 자리를 모르는 웨이퍼뿐이면 그 웨이퍼의 짝 없는 사진."""
        if self._result is None:
            return
        res = self._result
        self._review_unmatched_photos(
            [u for u in res.unmatched_refs if u.cannot]
            or [u for u in res.unmatched_refs if (u.side, u.slot) in res.pool_unknown])

    # ------------------------------------------------------------------
    def _on_review_unmatched(self) -> None:
        """매치 실패 사진을 하나씩 검토 (#8). 신규 매칭이 생기면 result 에 합친다."""
        self._review_unmatched_photos(None)

    def _review_unmatched_photos(self, only: list | None) -> None:
        """``only`` 를 주면 그 사진들만 연다(없으면 짝 없는 사진 전부)."""
        if self._result is None:
            return
        from ..widgets.unmatched_review_dialog import UnmatchedReviewDialog
        if not (self._result.unmatched_refs if only is None else only):
            UnmatchedReviewDialog.show_empty_message(self)
            return
        if self._val_pool is None:
            sheets.info(
                self, i18n.KO.UNMATCHED_SHEET_TITLE, i18n.KO.UNMATCHED_REVIEW_EMPTY,
            )
            return
        # 이미 결과에 들어간 모든 경로 — 중복 매칭 방지용. cross 모드에서
        # side="val" 미매칭의 후보가 ref 측 사진이라 ref_path 도 포함해야 한다.
        already_used = set()
        for m in self._result.matches:
            already_used.add(m.val_path)
            already_used.add(m.ref_path)
        dlg = UnmatchedReviewDialog(
            unmatched=self._result.unmatched_refs if only is None else only,
            val_pool=self._val_pool,
            already_used_vals=already_used,
            score_cache=self._score_cache,
            fast_results=self._fast_results,
            parent=self,
            coord_mode=self._coord_mode,
            tolerance=self._tolerance,
            review_scores=self._review_scores,
            coord_classical_refs=self._coord_classical_refs,
            match_coords=self._match_coords,
            title_of=self._result.title,
        )
        sheets.run(dlg, full_bleed=True)
        if not dlg.new_matches:
            return
        # ★ 저장한 뒤에 결과를 바꿨다 — '저장했음' 은 여기서 무효가 된다.
        #   아래 `show_result` 는 **같은 객체**를 그대로 넘기므로(제자리 수정)
        #   그쪽의 `result is not self._result` 리셋에 걸리지 않는다.
        self.mark_changed()
        self._exported = False
        self._untouched = False
        # 신규 매칭을 결과에 합치고 미매칭 리스트에서 해당 ref 들을 제거.
        self._result.matches.extend(dlg.new_matches)
        resolved_paths = {Path(r.path) for r in dlg.resolved_refs}
        # ★ 짝을 찾은 사진은 **그 쪽** 미매칭에 남을 수 없다(교차검증은 양쪽에 미매칭이
        #   있다 — `cross_check.merge` 와 같은 불변식).  창이 반대쪽 항목을 놓쳐도 여기서 막는다.
        matched = {"ref": {Path(m.ref_path) for m in self._result.matches},
                   "val": {Path(m.val_path) for m in self._result.matches}}
        self._result.unmatched_refs = [
            u for u in self._result.unmatched_refs
            if Path(u.path) not in resolved_paths
            and Path(u.path) not in matched.get(u.side, ())
        ]
        # ★ 상위(main_window)에 되돌려 준다 — 검토 화면으로 갔다 재완료하면
        #   새 FinalResult 가 만들어지므로, 여기서 확정한 매치가 사라진다.
        self.result_edited.emit(list(self._result.matches),
                                list(self._result.unmatched_refs))
        sheets.info(
            self, i18n.KO.UNMATCHED_SHEET_TITLE,
            i18n.KO.UNMATCHED_REVIEW_DONE_FMT.format(n=len(dlg.new_matches)),
        )
        # 요약 다시 그리기 (매칭 수 / 미매칭 수 갱신).
        # ★ 실패 검토가 쓰는 값은 **전부** 다시 넘긴다.  `fast_results` 가 빠져 있어서
        #   한 번 검토하고 나면 두 번째 [실패 검토] 는 후보 풀 ≥300 인 슬롯에서 후보가
        #   0 장이 되고(재계산 금지 + 선계산 결과 없음), 좌표 세션이면 점수 분류
        #   (C-2)도 함께 무너진다.
        self.show_result(self._result,
                         template_path=self._template_path,
                         target_path=self._target_path,
                         val_pool=self._val_pool,
                         score_cache=self._score_cache,
                         fast_results=self._fast_results,
                         coord_mode=self._coord_mode,
                         tolerance=self._tolerance,
                         review_scores=self._review_scores,
                         coord_classical_refs=self._coord_classical_refs,
                         match_coords=self._match_coords)

    # ------------------------------------------------------------------
    def _build_stat_tiles(self, result: FinalResult) -> QHBoxLayout:
        """핵심 수치를 큰 모노 숫자 타일로 — 매치 · 매치 없음 · 슬롯 불일치.

        ★ '허용 초과' 타일은 없다(현택님 2026-11-24 — 검토 뒤에는 매치 / 매치 없음만).
          그 수는 `result.matches` 중 좌표 차이가 허용 오차를 넘은 **남긴 매치**의
          부분집합이라 이미 '매치' 에 들어 있다 — 따로 더하거나 빼지 않는다."""
        n_match = len(result.matches)
        n_cannot = sum(1 for u in result.unmatched_refs if u.cannot)
        n_miss = len(result.unmatched_refs) - n_cannot
        n_slot = len(result.slot_only_ref) + len(result.slot_only_val)

        row = QHBoxLayout()
        row.setSpacing(40)
        specs = [
            (n_match, i18n.KO.STAT_MATCHED, "ok"),
            (n_miss, i18n.KO.STAT_NO_MATCH, "over" if n_miss else "none"),
            (n_slot, i18n.KO.STAT_SLOT_MISMATCH, "none"),
        ]
        if result.mode == "cross":
            # 교차검증 — '매치 없음' 을 어느 장비에만 있었는지로 나눠 보인다.
            n_val = sum(1 for u in result.unmatched_refs if u.side == "val" and not u.cannot)
            n_ref = n_miss - n_val
            specs[1:2] = [
                (n_ref, i18n.KO.STAT_ONLY_REF, "over" if n_ref else "none"),
                (n_val, i18n.KO.STAT_ONLY_VAL, "over" if n_val else "none"),
            ]
        if n_cannot:                    # '매치 없음' 바로 옆 — 없으면 안 보인다
            specs.insert(-1, (n_cannot, i18n.KO.STAT_CANNOT, "warn"))
        for value, caption, tone in specs:
            row.addWidget(self._stat_tile(value, caption, tone))
        row.addStretch(1)
        return row

    def _stat_tile(self, value: int, caption: str, tone: str) -> QFrame:
        tile = QFrame(self._summary_card)
        tile.setProperty("role", "statTile")
        lay = QVBoxLayout(tile)
        lay.setContentsMargins(0, 4, 0, 4)
        lay.setSpacing(2)
        num = QLabel(f"{value:,}", tile)
        num.setProperty("role", "statValue")
        num.setProperty("tone", tone)
        cap = QLabel(caption, tile)
        cap.setProperty("role", "statCaption")
        lay.addWidget(num)
        lay.addWidget(cap)
        return tile

    def _on_new_session(self) -> None:
        """★ 엑셀로 저장하기 전에 누르면 이번 세션 결과가 통째로 사라진다.

        바로 옆이 검토 버튼이라 오클릭 소지가 크고, 같은 앱의 다른 파괴적 동작
        ([선택 종료]·검토 닫기)은 전부 확인을 받는다 — 여기만 예외였다."""
        if self.has_unsaved_result():
            from PyQt6.QtWidgets import QMessageBox
            r = sheets.ask(
                self, i18n.KO.NEW_SESSION_CONFIRM_TITLE,
                (i18n.KO.NEW_SESSION_CONFIRM_KEPT_BODY if self._kept
                 else i18n.KO.NEW_SESSION_CONFIRM_BODY),
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No,
                labels={QMessageBox.StandardButton.Yes: i18n.KO.BTN_START_NEW,
                        QMessageBox.StandardButton.No: i18n.KO.BTN_GO_BACK},
            )
            if r != QMessageBox.StandardButton.Yes:
                return
        self.new_session_requested.emit()

    def set_equipments(self, labels: list, current: int, provider) -> None:
        """여러 검증 장비의 장비 버튼 줄.  ``labels`` 가 2개 미만이면 숨긴다.

        ``provider()`` 는 장비마다의 ``FinalResult`` 목록 — [엑셀로 저장] 이 부른다
        (결과 화면에서 고친 것이 반영된 최신 값이어야 해서 목록이 아니라 함수를 받는다)."""
        _clear_layout(self._equip_lay)
        multi = len(labels) > 1
        self._results_provider = provider if multi else None
        self._equip_host.setVisible(multi)
        if not multi:
            return
        cap = QLabel(i18n.KO.MULTI_VAL_RESULT_PICK, self._equip_host)
        cap.setProperty("role", "muted")
        self._equip_lay.addWidget(cap)
        for k, label in enumerate(labels):
            btn = NeonButton(label, role="primary" if k == current else "ghost")
            btn.clicked.connect(lambda _c=False, k=k: self.equip_requested.emit(k))
            self._equip_lay.addWidget(btn)
        self._equip_lay.addStretch(1)

    def export_state(self) -> tuple:
        """장비를 바꿔 볼 때 '저장했음' 을 이어 가려고 — `restore_export_state` 와 짝."""
        return (self._exported, self._save_path, self._target_path, self._untouched)

    def restore_export_state(self, state: tuple) -> None:
        self._exported, self._save_path, self._target_path = state[:3]
        self._untouched = any(state[3:])
        self._refresh_save_target()

    def _picks(self) -> set:
        """엑셀에 적히는 판정 전부 — 매치 · 짝 없는 사진 · 못 읽음과 뺀 웨이퍼 알림(장비가 여럿이면 모두)."""
        results = self._results_provider() if self._results_provider else [self._result]
        return {(i, *x) for i, r in enumerate(getattr(r, "result", r) for r in results) if r is not None
                for x in ([(m.slot, m.ref_path, m.val_path) for m in r.matches]
                          + [(u.slot, u.path, u.side, u.cannot) for u in r.unmatched_refs]
                          + [("pool_unknown", *k, n) for k, n in r.pool_unknown.items()]
                          + [("unread", *u) for u in r.unread_slots]
                          + [("ref_only", s) for s in r.slot_only_ref] + [("val_only", s) for s in r.slot_only_val]
                          + [("dropped", s) for s in r.dropped])}

    def return_from_review(self, target: Path) -> None:
        """검토를 다녀와 결과가 다시 그려졌다 — 고른 이름을 잇고, 저장한 것과 같으면 '저장했음' 도 잇는다.
        달라졌으면 저장한 파일은 옛 결과라 '다시 저장 필요' 를 남긴다.
        ★ 묻지 않고 덮는 것은 **이번에 저장한 그 파일**일 때만이다 — 다른 이름을 고르고 저장을 멈췄으면 다시 묻는다."""
        path, before = self._saved_picks or (None, None)
        now = path is not None and path == target
        same = before is not None and self._picks() == before
        if before is not None:
            self._resave = not same
            self._resave_label.setVisible(self._resave)
        self.restore_export_state((same and now, target if same and now else None, target, same and not now))

    # -- 끝낸 검증 다시 열기(`ui/finished_flow.py`) ---------------------
    def saved_state(self) -> dict:
        return {"target": self._target_path, "fields": self._title_fields,
                "exported": self._exported or self._untouched,
                "options": [self.unmatched_original_chk.isChecked(),
                            self.original_quality_chk.isChecked()]}

    def restore_saved_state(self, state: dict) -> None:
        """이름 · 옵션을 그때대로.  ★ '저장했음' 은 잇지 않는다 — 이으면 며칠 전에 저장한 파일(손으로 메모를
        적으셨을 수 있다)을 묻지 않고 덮는다.  이름 창이 그 이름으로 열리고, 같은 파일이 있으면 거기서 묻는다."""
        self._resave = False
        self._title_fields = state["fields"]
        for chk, on in zip((self.unmatched_original_chk, self.original_quality_chk), state["options"]):
            chk.setChecked(on)
        self.restore_export_state((False, None, state["target"], state["exported"]))
        self._saved_picks = (None, self._picks()) if state["exported"] else None

    def set_ahead(self, ahead) -> None:
        self._ahead = ahead

    def set_kept(self, on: bool) -> None:
        self._kept = on

    def is_kept(self) -> bool:
        return self._kept

    def mark_changed(self, changed: bool = True) -> None:
        """결과가 바뀌었다 — 이미 저장했으면 '다시 저장 필요' 가 저장 줄에 남는다(다시 저장할 때까지).  새 실행이면 끈다."""
        self._resave = changed and (self._resave or self._exported)

    def has_unsaved_result(self) -> bool:
        """보여 줄 결과가 있는데 아직 한 번도 저장하지 않았는가."""
        return self._result is not None and not self._exported and not self._untouched

    def _on_export(self) -> None:
        if self._result is None:
            return
        # [검증 시작] 이 결과 파일의 경로를 정해 두었다(파일은 아직 없다 — 여기서
        # 저장하는 순간 생긴다).  경로가 없다면(=세션 없이 결과만 보인 경우) 사용자에게
        # 위치를 물어본다.
        if self._target_path is not None:
            # ★ **이름만** 확인받는다(사용자 요청).  이 창은 저장을 기다리게 하지
            #   않고 최종 이름만 정한다.  '다시 저장'(이미 한 번 저장한 뒤)에는 묻지
            #   않는다: 같은 파일에 덮어쓰는 것이 그때의 약속이다.
            if self._exported:
                self._save_path = self._target_path
            else:
                chosen = self._ask_save_name(self._target_path)
                if chosen is None:
                    return                  # 취소 — 아무것도 하지 않는다
                self._save_path = chosen
                self._target_path = chosen
        else:
            ts = datetime.now().strftime("%Y%m%d_%H%M%S")
            filename = i18n.KO.SAVE_FILENAME_FMT.format(
                ref=self._result.ref_machine,
                val=self._result.val_machine,
                ts=ts,
            )
            # 비동기 OS 창 — `exec()` 는 Windows 에서 UI 스레드를 세운다.  고르면
            # `_on_save_picked` 가 저장을 시작하고, 취소하면 아무 일도 없다.
            # 기본 폴더는 다른 저장과 같은 결과 폴더(현택님 2026-11-25 Q3 A안).
            from ...utils import paths
            self._save_picker.open(i18n.KO.SAVE_DIALOG_TITLE,
                                   str(paths.results_dir() / filename),
                                   "Excel (*.xlsx)", "xlsx")
            return
        self._start_export()

    def _on_save_picked(self, dst: str) -> None:
        if not dst or self._result is None:
            return
        self._save_path = Path(dst)
        self._start_export()

    def _start_export(self) -> None:
        self._loading.show_overlay(i18n.KO.LOAD_EXPORT, cancelable=True)
        self._exporter = ExcelExporter(
            self._result, self._save_path, template_path=self._template_path,
            original_quality=self.original_quality_chk.isChecked(),
            unmatched_original_quality=self.unmatched_original_chk.isChecked(),
            map_renderer=render_map_png,          # Wafer Map 시트(화면과 같은 렌더러)
            legs=(self._results_provider() if self._results_provider else None),
            ahead=self._ahead,
        )
        # ★ 30안 — 워커가 보내는 문구(어느 시트·어느 슬롯)를 **그대로 띄운다**.
        #   예전엔 `msg` 를 버리고 고정 문구만 썼다.  행 수치는 여전히 오버레이의
        #   진행 라벨 몫이라 문구에 숫자가 들어가지 않는다(ko.py 단일 출처 규칙).
        self._exporter.signals.progress.connect(
            lambda d, t, msg: self._loading.set_progress(
                d, t, msg or i18n.KO.LOAD_EXPORT)
        )
        self._exporter.signals.done.connect(self._on_export_done)
        self._exporter.signals.failed.connect(self._on_export_failed)
        self._exporter.start()

    def _sync_option_dependency(self, original_on: bool) -> None:
        """'사진을 원본 화질로' 가 켜지면 '미매칭만 원본' 은 의미가 없다 (29안).

        비활성으로 내리되 **체크 상태는 건드리지 않는다** — 전역 옵션을 껐을 때
        사용자가 원래 두었던 선택이 그대로 돌아와야 한다(끄는 순간 값이 바뀌면
        '내가 언제 저걸 껐지' 가 된다).  툴팁은 그대로 유지한다(시안 명시)."""
        self.unmatched_original_chk.setEnabled(not bool(original_on))

    def _refresh_save_target(self) -> None:
        """[엑셀로 저장] 위에 **목적지**를 적는다 (31안).

        두 상태다 — 저장 전에는 '무엇이 생기는가', 한 번 저장한 뒤에는 '같은
        파일에 덮어쓴다'.  두 번째 저장이 조용히 덮어쓰던 것이 이 화면에서
        가장 놀라운 동작이었다."""
        lab = getattr(self, "save_target_label", None)
        if lab is None:
            return
        path = self._save_path or self._target_path
        if path is None:
            lab.setText("")
            lab.setToolTip("")
            return
        if self._exported:
            lab.setText(i18n.KO.SAVE_TARGET_AGAIN_FMT.format(path=path))
        else:
            lab.setText(i18n.KO.SAVE_TARGET_FMT.format(name=path.name))
        lab.setToolTip(str(path))

    def set_title_fields(self, fields: dict[str, str] | None) -> None:
        """[검증 시작] 때 정한 제목 칸 추천값 — 저장 창이 이름 아래에 보여 준다."""
        self._title_fields = dict(fields) if fields else None
        self._resave = False                # 새 검증 — 지난 결과의 표시를 물려받지 않는다
        self._saved_picks = None

    def _ask_save_name(self, target: Path):
        """저장 직전에 이름을 확인받는다 — 취소면 ``None``, 아니면 저장할 경로.

        같은 폴더 안에서 이름만 바뀐다.  ★ 옮길 파일은 없다 — 결과 파일은 이 뒤의
        저장이 처음 만든다(검증 시작 때 미리 만들지 않는다: 저장까지 안 간 세션마다
        빈 xlsx 가 남았다)."""
        from ..widgets.save_name_dialog import SaveNameDialog

        dlg = SaveNameDialog(target.name, target.parent, parent=self,
                             fields=self._title_fields)
        if not sheets.run(dlg) or dlg.chosen is None:
            return None
        if self._title_fields:
            self._title_fields = dlg.field_values()     # 검토를 다녀와 다시 열려도 적은 Layer 가 그대로 있게
        return target.with_name(dlg.chosen)

    def _on_export_cancel(self) -> None:
        """덮개 [중지] — 워커의 멈춤 장치(`stop`)를 건다.  워커는 임시 파일(.part)에만 쓰고
        멈추면 그것을 지우므로 반쯤 쓴 결과 파일이 남지 않는다(이전 파일도 그대로)."""
        stop_export(self._exporter)
        self._loading.hide_overlay()

    def _on_export_done(self, path: str) -> None:
        self._loading.hide_overlay()
        self._exported = True
        self._saved_picks = (Path(path), self._picks())     # (이번에 저장한 파일, 저장한 판정들)
        self._resave = False
        self._resave_label.setVisible(False)
        # 시트를 닫아도 '저장했다' 는 사실이 화면에 남는다(자리 예약 라벨).
        self._saved_label.setText(i18n.KO.RESULT_SAVED_AT_FMT.format(
            time=datetime.now().strftime("%H:%M")))
        self._saved_label.setVisible(True)
        self._play_saved_tick()
        # 이제부터는 '다시 저장 = 덮어쓰기' 다 — 캡션이 그 사실로 바뀐다(31안).
        self._refresh_save_target()
        # ★ 워커 시그널 슬롯에서 곧바로 모달을 열면 중첩 이벤트 루프가 생긴다 —
        #   한 틱 미뤄 워커가 완전히 빠져나간 뒤에 띄운다.
        self._pending_saved_path = Path(path)
        self.saved.emit()
        QTimer.singleShot(0, self._offer_open_saved_file)

    def _play_saved_tick(self) -> None:
        """P9A — '저장 완료' 앞에 체크가 그어지고 **남는다**, 문구는 6px 떠오른다.

        곧바로 '파일 열기' 시트가 떠도 저장했다는 사실이 화면에 표시로 남는다.
        (`flash_text` 는 사라지는 토스트라 체크만 꺼내 쓴다.)"""
        if not motion.enabled():
            return
        lab = self._saved_label
        tick = getattr(lab, "_motionToastTick", None)
        if tick is None:
            tick = motion._ToastTick(lab)
            lab._motionToastTick = tick
            m = lab.contentsMargins()            # 체크 자리를 글자 앞에 비워 둔다
            lab.setContentsMargins(m.left() + motion._ToastTick.W + 2, m.top(),
                                   m.right(), m.bottom())
        tick.play()
        motion.rise_in(lab, rise_px=motion.TOAST_RISE_PX, duration=motion.DUR_TOAST_IN)

    def _offer_open_saved_file(self) -> None:
        """저장 다음 행동은 예외 없이 '그 파일을 여는 것' 이다 — 경로만 보여 주면
        사용자가 긴 문자열을 외워 탐색기에서 다시 찾아가야 한다."""
        path = getattr(self, "_pending_saved_path", None)
        if path is None:
            return
        notes = self._exporter.missed_notes() if self._exporter is not None else ()
        sheets.ask_open_saved(self, path, notes=notes)

    def _on_export_failed(self, msg: str) -> None:
        self._loading.hide_overlay()
        # ★ 가장 흔한 실패는 '결과 파일이 엑셀에서 열려 있음'(PermissionError) 이다.
        #   OS 원문("[Errno 13] Permission denied: C:\…")만 보여 주면 무엇을 해야
        #   할지 알 수 없다 — 다음 행동을 먼저 말하고, 바로 다시 시도할 수 있게 한다.
        if sheets.save_failed(self, msg):
            self._on_export()

