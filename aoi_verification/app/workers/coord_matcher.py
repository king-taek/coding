"""좌표 기반 매칭 스케줄러 (v2).

이미지 유사도를 계산하지 않고 defect 좌표(col/row + x/y µm)로 직접 매칭한다.

매칭 규칙:
    1. col/row 가 **±1 이내**면 후보로 인정 (정답 도구 AOI Data Viewer VBA
       ``Module_Compare.AOIMapCompare`` 와 동일: ``Abs(col차)<=1 And Abs(row차)<=1``).
       KLA↔Camtek 처럼 두 장비의 die 인덱스가 1 어긋날 수 있어, 정확 일치만 하면
       매칭이 전멸한다(근거: ``dev/좌표 확인`` 샘플).
    2. dist = sqrt((x1-x2)²+(y1-y2)²)
       · dist ≤ tol              → 양수 score = 1 - dist/tol  (허용 오차 내)
       · tol < dist ≤ tol×3     → 음수 score = -(dist/tol)   (허용범위 초과)
       · dist > tol×3           → 매치 실패 (_failed_set 에 추가, 결과 빈 목록)
       표시 규칙(검토 화면): 최소 거리 ≤ CONFIDENT_DIST 면 '거의 정확히 일치'로
       보고 후보 1장만, 그렇지 않으면 tol×3 이내 후보를 모두 차순위로 보여준다.
    3. 좌표가 없는 ref 는 score_ref_classical 으로 폴백(기본 모드 동작 보존).
    4. 모든 이미지 좌표를 시작 전 일괄 프리패치해 INI/KLA 반복 파싱을 방지.

score 인코딩 (match_review_page 역산용):
    · score ≥ 0  →  dist = (1 - score) × tol  µm
    · score < 0  →  dist = (-score) × tol  µm  (허용범위 초과 표식)

시그널 계약은 EfficiencyScheduler / SlotPrecomputeWorker 와 동일:
    progress(done_pairs: int, total_pairs: int)
    slot_finished(slot: str, done_slots: int, total_slots: int)
    phase(phase_label: str)
    finished()
    failed(msg: str)

결과는 ``results[(slot, ref_path)] = [(val_path, score), ...]`` (내림차순) 에 저장.
실패 목록은 ``failed_set: frozenset[(slot, ref_path)]`` 속성으로 접근.

★ ``results`` 에는 **두 종류의 점수가 섞인다** — 위 거리 인코딩(2번)과 폴백이 매긴
진짜 유사도(3번)다.  값만 보고는 구분할 수 없다(0.83 은 '거리가 tol 의 17%' 일 수도,
'유사도 83%' 일 수도 있다).  그래서 폴백으로 채점한 ref 를 ``classical_refs`` 에
따로 남긴다 — 표시 쪽(실패 검토 창)이 유사도 %로 찍을지 '계산 안 함' 으로 찍을지
고르는 데 쓴다.  **점수 값에는 영향을 주지 않는 순수 표식**이다.
"""

from __future__ import annotations

import logging
import math
import threading
from pathlib import Path
from typing import Dict, List, Optional, Set, Tuple

from PyQt6.QtCore import QObject, QThread, pyqtSignal

from ..coords import keep_die_frame as _keep_die_frame
from ..coords import resolve_batch as _resolve_batch
from ..coords import number_risk as _number_risk
from ..coords import calibration as _calib
from ..coords import notch as _notch
from ..coords import scan_start as _scan_start
from ..coords.models import gate_cells
from ..coords.kla_info import is_adr_name
from ..coords.place import distance_score
from .. import i18n
from ..models.result import CANNOT_FRAME, CANNOT_NO_COORD
from ..models.slot import ImageItem
from ..utils import nas_wait
from .matcher import score_ref_classical
from .. import config as _config

_LOG = logging.getLogger("aoi.match")


# 좌표 차이가 이 값(좌표 단위, µm) 이하이면 '거의 정확히 일치'로 보고 후보 1장만
# 보여준다. 초과 시 tol×3 이내 후보를 모두 차순위로 노출해 사용자가 직접 고른다.
# die 가 작은 디바이스는 tol 을 20 µm 근처까지 낮춰 쓰게 되는데, 그때 이 값이 tol 을
# 넘으면 **모든 매치가 '확정'** 이 돼 차순위가 사라진다 → tol 의 절반으로 묶는다.
# 기본 tol(200)에서는 20 그대로다 — 클램프는 tol < 40 일 때만 발동한다.
CONFIDENT_DIST = 20.0


def _confident_dist(tol: float) -> float:
    """'거의 정확히 일치' 판정 반경 — 절대 20 µm 이되 tol 의 절반을 넘지 않는다."""
    return min(CONFIDENT_DIST, tol * 0.5) if tol > 0 else CONFIDENT_DIST


def _select_coord_candidates(
    within3: List[Tuple[Path, float]], tol: float
) -> List[Tuple[Path, float]]:
    """tol×3 이내 후보 ``(path, dist)`` 목록에서 검토 화면에 보여줄 후보를
    ``(path, score)`` 로 환산해 반환한다(거리 오름차순 = 점수 내림차순).

    · 최소 거리 ≤ :func:`_confident_dist`  → 가장 가까운 1장만 (확정에 가까움).
    · 그 외                                → 전부 노출(사용자가 직접 고름).

    score 인코딩은 ``_RunnerUpTile`` 역산과 round-trip 되게 유지한다:
    dist ≤ tol 은 양수(1-dist/tol), tol < dist ≤ tol×3 은 음수(-dist/tol).
    """
    ordered = sorted(within3, key=lambda x: x[1])
    if not ordered:
        return []
    if ordered[0][1] <= _confident_dist(tol):
        ordered = ordered[:1]
    return [(p, distance_score(d, tol)) for p, d in ordered]


def _match_neighbors(
    ref_x: float, ref_y: float, ref_col: int, ref_row: int,
    val_coord_map: Dict[Tuple[int, int], List[Tuple[Path, float, float]]],
    tol: float,
) -> List[Tuple[Path, float]]:
    """ref 결함 1개에 대해 **(col,row) ±1 이웃 9칸**의 val 후보를 모아 die-내부 (x,y)
    거리로 매칭, ``(path, score)`` 목록을 반환한다(비었으면 매치 실패).

    정답 도구(AOI Data Viewer VBA ``Module_Compare.AOIMapCompare``)가 die 인덱스를
    ``Abs(col차)<=1 And Abs(row차)<=1`` 로 ±1 허용하므로 그대로 따른다(정확 일치만 하면
    KLA↔Camtek 처럼 한쪽 인덱스가 1 어긋날 때 매칭이 전멸한다).  게이트 자체는
    :func:`~..coords.models.gate_cells` 한 곳이 정한다(보정 · Notch 자동과 공유).  거리 tol·후보 선택은
    기존 :func:`_select_coord_candidates` 를 재사용한다."""
    tol3 = tol * 3.0 if tol > 0 else 0.0
    within3: List[Tuple[Path, float]] = []
    for cell in gate_cells(ref_col, ref_row):
        for vpath, vx, vy in val_coord_map.get(cell, ()):
            dist = math.hypot(ref_x - vx, ref_y - vy)
            if dist <= tol3:
                within3.append((vpath, dist))
    return _select_coord_candidates(within3, tol)


# ---------------------------------------------------------------------------
class _CoordSignals(QObject):
    progress = pyqtSignal(int, int)            # done_pairs, total_pairs
    slot_finished = pyqtSignal(str, int, int)  # slot, done_slots(1-base), total_slots
    phase = pyqtSignal(str)
    finished = pyqtSignal()
    failed = pyqtSignal(str)
    # col/row 를 확실히 정하지 못한 슬롯 ((슬롯, 사진 수), ...) — 좌표 파싱 직후 1회.
    # 화면 위 큰 경고용(`coords.number_risk`, 사용자 지시 2026-11-13).
    number_risk = pyqtSignal(object)


# ---------------------------------------------------------------------------
class CoordScheduler(QThread):
    """슬롯 순차로 좌표 매칭(v2) → ``results`` 저장.

    SlotPrecomputeWorker / EfficiencyScheduler 와 동일 시그널 계약이므로
    match_page 의 신호 연결 코드를 수정하지 않아도 된다.

    완료 후 ``failed_set`` 속성으로 매치 실패(tolerance×3 초과) ref 목록 조회,
    ``classical_refs`` 속성으로 '좌표가 없어 고전 유사도로 폴백한' ref 목록 조회.
    """

    def __init__(self,
                 tasks: List[Tuple[str, List[ImageItem], List[ImageItem]]],
                 *,
                 cfg=None,
                 threshold: float = 0.0,
                 results: Optional[dict] = None,
                 parent: Optional[QObject] = None) -> None:
        super().__init__(parent)
        self._tasks = [(s, list(r), list(v)) for s, r, v in tasks]
        self._cfg = cfg
        self._threshold = float(threshold)
        self._results = results if results is not None else {}
        self._stop = threading.Event()
        self.signals = _CoordSignals()
        self.failed_set: Set[Tuple[str, Path]] = set()
        # 좌표가 없어 **고전 유사도로 폴백 채점**한 ref — 그 점수는 거리 인코딩이
        # 아니라 진짜 유사도다(모듈 docstring 참고).  값은 건드리지 않고 출처만 남긴다.
        self.classical_refs: Set[Tuple[str, Path]] = set()
        # col/row 를 확실히 정하지 못한 슬롯 — ``signals.number_risk`` 와 같은 값.
        self.number_risk: tuple = ()
        # 매칭이 실제로 비교한 좌표 사본(번호 출발점 · notch · 보정까지) — 매치 없음 검토가 후보의 자리를
        # 말할 때 쓴다(`coords.place`).  화면 · 엑셀 번호로 쓰지 마라.
        self.match_coords: dict = {}
        # 상대 쪽을 못 읽어 **견줄 수 없던** ref → 까닭(``CANNOT_*``).  짝이 없다는 뜻(`failed_set`)과 다르다.
        self.cannot: Dict[Tuple[str, Path], str] = {}
        # 상대 사진 **일부**의 좌표를 모르는 슬롯 → 그 장수.  짝 없는 사진은 '매치 없음' 그대로 두고 장수만 말한다.
        self.pool_unknown: Dict[str, int] = {}
        # 두 Scanresult 스캔의 번호 출발점이 달라 매칭에서만 맞춘 슬롯 → (dc, dr)(`_scan_start`).
        self.start_shifts: Dict[str, Tuple[int, int]] = {}

        _dflt = _config.DEFAULT_COORD_TOLERANCE
        tol = getattr(cfg, "coord_tolerance", _dflt) if cfg is not None else _dflt
        self._tolerance = float(tol) if tol and tol > 0.0 else _dflt
        # KLA↔Camtek 보정값 — 매칭용 사본에만 적용한다(`_calib.apply_offset`).
        off = getattr(cfg, "coord_offset", None) if cfg is not None else None
        self._offset = (float(off[0]), float(off[1])) if off else _calib.ZERO
        # notch 방향 보정 — 이것도 매칭용 사본에만 적용한다(`_notch.apply_notch`).
        self._notch_dirs = tuple(getattr(cfg, "notch_dirs", None) or ()) if cfg is not None else ()

    def stop(self) -> None:
        self._stop.set()

    def run(self) -> None:        # type: ignore[override]
        try:
            with nas_wait.wait_here(nas_wait.Job(self._stop)):
                self._run()
        except nas_wait.Stopped:
            return                       # 서버를 기다리다 [중지] — 조용히 끝낸다
        except Exception as exc:
            self.signals.failed.emit(str(exc))

    # ------------------------------------------------------------------
    def _score_fallback(self, slot: str, refs: List[ImageItem], vals: List[ImageItem],
                        done_pairs: int, total_pairs: int) -> int:
        """좌표 없는 기준 사진을 고전 유사도로 — 슬롯의 검증 특징을 **한 번** 읽고 여러 스레드로
        채점한다.  예전엔 한 장씩, 장마다 검증 사진 특징을 디스크에서 다시 읽었다(최적화 검토 11).
        쌍마다 같은 계산이라 점수 · 후보 순서는 그대로다.  돌려주는 값은 갱신된 ``done_pairs``."""
        from concurrent.futures import ThreadPoolExecutor
        from ..similarity import pipeline as sim
        from ..similarity.slot_features import _worker_count

        def _feature(v: ImageItem):
            if self._stop.is_set():
                return v.path, None
            try:
                return v.path, sim.extract(v.path, cfg=self._cfg, side="val", need_orb=True)
            except Exception:
                return v.path, None        # 채점이 다시 읽어 보고 실패로 빼며 경고를 남긴다(예전과 같다)

        lock = threading.Lock()
        counter = [done_pairs]

        def _on_pair(_idx: int, _total: int) -> None:
            # 잠근 채 보낸다 — 여러 스레드의 tick 이 순서가 뒤바뀌어 바가 뒤로 튀지 않게.
            with lock:
                counter[0] += 1
                # emit 폭주를 막는다 — 후보 수백 장이면 tick 이 그만큼 나온다.
                if counter[0] % 25 == 0:
                    self.signals.progress.emit(min(counter[0], total_pairs), total_pairs)

        def _one(ref: ImageItem):
            if self._stop.is_set():
                return None
            try:
                cands = score_ref_classical(
                    ref, vals, threshold=0.0, cfg=self._cfg, val_features=feats,
                    progress_cb=_on_pair, stop_cb=self._stop.is_set,
                )
            except Exception:
                # 기준 사진 1장이 못 읽히면(깨진 파일) ``sim.extract`` 가 던져
                # 예전엔 **실행 전체가 중단**됐다.  좌표 경로와 똑같이 이 ref 만
                # 빈 결과 + 실패 목록으로 처리하고 나머지는 계속한다.
                _LOG.warning("좌표 폴백 채점 실패 — 이 기준은 매치 실패로 처리합니다: %s",
                             ref.path, exc_info=True)
                return None, True
            return [(c.item.path, float(c.score)) for c in cands], False

        with ThreadPoolExecutor(max_workers=_worker_count()) as pool:
            feats = {p: f for p, f in pool.map(nas_wait.inherit(_feature), vals) if f is not None}
            outcomes = list(pool.map(nas_wait.inherit(_one), refs))
        for ref, got in zip(refs, outcomes):          # 기준 순서대로 기록(예전과 같은 순서)
            if got is None:                            # 멈춤 — 시작하지 않은 기준은 남기지 않는다
                break
            pairs, failed = got
            self._results[(slot, ref.path)] = pairs or []
            if failed:
                self.failed_set.add((slot, ref.path))
            # 이 ref 의 점수는 유사도다 — 거리 인코딩과 섞이지 않게 표식을 남긴다.
            self.classical_refs.add((slot, ref.path))
            done_pairs += len(vals)
        self.signals.progress.emit(min(done_pairs, total_pairs), total_pairs)
        return done_pairs

    def _run(self) -> None:
        total_slots = len(self._tasks)

        # ── 좌표 일괄 프리패치 ──────────────────────────────────────────
        self.signals.phase.emit(i18n.KO.PHASE_COORD_PARSE)
        all_paths: List[Path] = []
        for _slot, refs, vals in self._tasks:
            for r in refs:
                all_paths.append(r.path)
            for v in vals:
                all_paths.append(v.path)
        # ★ 파싱 진행을 **반드시 보고한다**(CLAUDE.md 로딩 계약: "0 에서 안 움직이다
        #   갑자기 완료" 금지).  폴더마다 첫 장이 INI/KLA 파싱으로 느려 수천 장이면
        #   이 단계만 수십 초인데, ``progress`` 를 안 넘겨 그동안 바가 '좌표 파싱 중…'
        #   라벨만 띄운 채 멈춰 있었다.  ``resolve_batch`` 는 이미 콜백 계약을 갖고
        #   있다(웨이퍼 맵이 쓰는 그것) — 여기서 안 쓰고 있었을 뿐이다.
        coord_cache: Dict[Path, object] = _resolve_batch(
            all_paths,
            lambda done, total: self.signals.progress.emit(done, total),
        )
        # 상대가 KLA · Conder 인 슬롯은 die 단위 좌표로 — die 크기를 못 읽은 웨이퍼만 ``frame_off`` 로 빠진다.
        coord_cache, frame_off = _keep_die_frame(
            coord_cache, [([r.path for r in refs], [v.path for v in vals]) for _s, refs, vals in self._tasks])
        # 번호 경고는 **원래 좌표**로 센다 — 아래 보정 사본은 매칭 전용이다.
        self.number_risk = _number_risk.count_by_slot(
            ((slot, [it.path for it in (*refs, *vals)]) for slot, refs, vals in self._tasks),
            coord_cache.get)
        if self.number_risk:
            self.signals.number_risk.emit(self.number_risk)
        # ★ 번호 출발점 맞춤은 notch 회전보다 먼저다 — 장비 번호 그대로의 틀에서 빼야 한다(매칭 사본에만).
        # notch 를 돌릴 사진이 있는 슬롯은 뺀다 — 회전이 번호를 웨이퍼 중심에서 다시 매긴다.
        coord_cache, self.start_shifts = _scan_start.apply_start_shift(
            coord_cache, self._tasks,
            (lambda p: not _notch.is_none(_notch.notch_for_path(self._notch_dirs, p)))
            if self._notch_dirs else None)
        # ★ notch 방향 보정이 먼저다 — KLA↔Camtek 평행이동은 같은 방향으로 맞춘 좌표 위에서 의미가 있다.
        if self._notch_dirs:
            try:
                coord_cache = _notch.apply_notch(
                    coord_cache, lambda p: _notch.notch_for_path(self._notch_dirs, p))
            except _notch.NotchError as exc:
                self.signals.failed.emit(i18n.KO.NOTCH_FAIL_FMT.format(detail=exc))
                return
        # ★ 사용자 보정값은 **이 사본에만** 더한다 — resolve 캐시·엑셀·화면 좌표는 원래 값.
        coord_cache = _calib.apply_offset(coord_cache, self._offset)
        self.match_coords = coord_cache

        # ── 좌표 없는 경우 조기 종료 ────────────────────────────────────
        total_refs = sum(len(refs) for _, refs, _ in self._tasks)
        coords_ok = sum(
            1 for _, refs, _ in self._tasks
            for r in refs if coord_cache.get(r.path) is not None or r.path in frame_off
        )
        if total_refs > 0 and coords_ok == 0:
            self.signals.failed.emit(i18n.KO.COORD_NO_DATA_MSG)
            return

        total_pairs = sum(len(r) * len(v) for _, r, v in self._tasks)
        done_pairs = 0
        tol = self._tolerance
        self.signals.phase.emit(i18n.KO.PHASE_COORD)
        # 파싱 단계의 총량(사진 장수)과 여기서 쓰는 총량(쌍 수)이 다르다 — 바가
        # '파싱 100%' 자리에 걸린 채 매칭을 시작하지 않도록 새 범위로 즉시 되돌린다
        # (LoadingOverlay 는 범위가 바뀌면 tween 없이 스냅한다).
        self.signals.progress.emit(0, total_pairs)

        for slot_idx, (slot, refs, vals) in enumerate(self._tasks):
            if self._stop.is_set():
                break

            # val 좌표 캐시 — (col, row) → [(path, x, y), ...]
            val_coord_map: Dict[Tuple[int, int], List[Tuple[Path, float, float]]] = {}
            for v in vals:
                coord = coord_cache.get(v.path)
                if coord is not None:
                    key = (coord.col, coord.row)
                    val_coord_map.setdefault(key, []).append((v.path, coord.x, coord.y))

            # 상대 쪽을 못 읽었나 — KLA 의 ``FrontSideADRImg_*`` 는 원래 좌표가 없어 세지 않는다.
            defects = [v for v in vals if not is_adr_name(v.path.name)]
            unknown = [v for v in defects if coord_cache.get(v.path) is None]
            blocked = ""
            if unknown and len(unknown) == len(defects):
                blocked = CANNOT_FRAME if any(v.path in frame_off for v in unknown) else CANNOT_NO_COORD
            elif unknown:
                self.pool_unknown[slot] = len(unknown)

            fallback_refs: List[ImageItem] = []

            for ref in refs:
                if self._stop.is_set():
                    break

                ref_coord = coord_cache.get(ref.path)

                if ref.path in frame_off:       # die 크기를 몰라 상대와 좌표 기준이 다르다
                    self._results[(slot, ref.path)] = []
                    self.failed_set.add((slot, ref.path))
                    self.cannot[(slot, ref.path)] = CANNOT_FRAME
                    done_pairs += len(vals)
                    continue

                if ref_coord is None:
                    # ★ 여기서 진행분을 **미리 빼지 않는다**.  폴백(유사도 계산)은 이
                    #   슬롯 루프가 끝난 뒤에야 도는데, 그 몫을 앞당겨 보고하면 바가
                    #   끝까지 차오른 채 "좌표 매칭 중" 문구로 수십 초~수 분 멈춰 보인다
                    #   — 실제로는 가장 비싼 작업이 그 뒤에서 돌고 있었다.
                    fallback_refs.append(ref)
                    continue

                # (col,row) ±1 이웃 후보를 모아 die-내부 거리로 매칭.
                result = _match_neighbors(
                    ref_coord.x, ref_coord.y, ref_coord.col, ref_coord.row,
                    val_coord_map, tol,
                )
                self._results[(slot, ref.path)] = result
                if not result:
                    self.failed_set.add((slot, ref.path))
                    if blocked:
                        self.cannot[(slot, ref.path)] = blocked

                done_pairs += len(vals)
                self.signals.progress.emit(done_pairs, total_pairs)

            # 폴백 — 좌표 없는 ref 를 고전 유사도로 처리.
            # ★ 단계 라벨을 바꾼다.  여기서 도는 것은 좌표 매칭이 아니라 유사도 계산이고,
            #   슬롯당 후보 수만큼 걸리므로 사용자가 '왜 안 끝나지' 를 알아야 한다.
            if fallback_refs:
                self.signals.phase.emit(i18n.KO.PHASE_SCORING)
                done_pairs = self._score_fallback(slot, fallback_refs, vals,
                                                  done_pairs, total_pairs)
            if fallback_refs and not self._stop.is_set():
                self.signals.phase.emit(i18n.KO.PHASE_COORD)   # 다음 슬롯을 위해 되돌린다

            self.signals.slot_finished.emit(slot, slot_idx + 1, total_slots)

        self.signals.finished.emit()
