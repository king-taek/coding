"""슬롯 단위 사전 계산 워커(QThread) — (ref, val) 쌍 점수를 슬롯 하나씩 계산해 ``SlotScoreCache`` 에 넣는다.

예전엔 :mod:`...similarity.slot_features` 안에 있었다.  계산 모듈이 PyQt6 를 맨 위에서 불러오면 Qt 없는
곳에서 캐시 · 점수 테스트까지 통째로 안 돌아서, Qt 를 쓰는 이 워커만 여기로 옮겼다(개선점 K2, 2026-12-16).
"""

from __future__ import annotations

import logging
import threading
from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait
from pathlib import Path
from typing import Dict, List, Optional, Tuple

from PyQt6.QtCore import QObject, QThread, pyqtSignal

from ..models.slot import ImageItem
from ..similarity import pipeline as _pipeline
from ..similarity.pipeline import Feature
from ..similarity.slot_features import (SlotFeatureCache, SlotScoreCache, _load_slot_scores,
                                        _save_slot_scores, _score_signature, _stat_mtime,
                                        _worker_count, extract_each)
from ..utils import nas_wait

_LOG = logging.getLogger("aoi.match")


# ---------------------------------------------------------------------------
# 사전 계산 워커 — 슬롯 단위 스트리밍 점수 계산
# ---------------------------------------------------------------------------
class _PrecomputeSignals(QObject):
    progress = pyqtSignal(int, int)            # done_pairs, total_pairs
    slot_finished = pyqtSignal(str, int, int)  # slot, idx (1-base), total_slots
    phase = pyqtSignal(str)                    # 현재 작업 단계 라벨 (#8)
    finished = pyqtSignal()
    failed = pyqtSignal(str)


class SlotPrecomputeWorker(QThread):
    """주어진 슬롯들의 (ref, val) 쌍 점수를 슬롯 하나씩 계산해서
    ``SlotScoreCache`` 에 저장한다.

    슬롯 하나의 점수 계산이 끝날 때마다 ``slot_finished`` 시그널을 발생.
    ``release_after_slot=True`` 면 그 슬롯의 features 를 즉시 RAM 에서 폐기
    (점수만 남기고 메모리 회수) → 백그라운드에서 돌아도 메모리 사용 최소화.
    """

    def __init__(self,
                 tasks: List[Tuple[str, List[ImageItem], List[ImageItem]]],
                 slot_cache: SlotFeatureCache,
                 score_cache: SlotScoreCache,
                 *,
                 release_after_slot: bool = False,
                 cfg=None,
                 parent: Optional[QObject] = None) -> None:
        super().__init__(parent)
        # (slot 이름, ref ImageItem 리스트, val ImageItem 리스트)
        self._tasks = [
            (slot, list(refs), list(vals)) for slot, refs, vals in tasks
        ]
        self._slot_cache = slot_cache
        self._score_cache = score_cache
        self._release_after_slot = bool(release_after_slot)
        self._cfg = cfg                 # 강화/KLA 전처리 설정 (extract 에 전달)
        self._stop = threading.Event()
        self.nas_lost = False           # ``failed`` 가 NAS 끊김 때문인가 — 화면이 다시 시도할지 묻는다
        self.unreadable: set[str] = set()     # 못 읽는 사진(`nas_wait.Job.bad`) — 화면이 한 검증의 일꾼들에게 같은 것을 준다
        self.signals = _PrecomputeSignals()

    def stop(self) -> None:
        self._stop.set()

    def run(self) -> None:        # type: ignore[override]
        try:
            with nas_wait.wait_here(nas_wait.Job(self._stop, self.unreadable)):
                self._run_sequential()
        except nas_wait.Stopped:
            return                       # [중지] — 조용히 끝낸다
        except nas_wait.Lost as exc:
            self.nas_lost = True
            self.signals.failed.emit(str(exc))

    # ------------------------------------------------------------------
    def _run_sequential(self) -> None:
        """슬롯마다 임베딩 완료 후 스코어링 — 이 워커의 유일한 실행 경로.

        ※ 한때 생산자/소비자 파이프라인 경로가 함께 있었으나, 그 선택 조건이
          CNN 임베딩 가용 여부였고 그 기능이 제거되면서 도달 불가가 되어 지웠다.
        """
        try:
            total = sum(len(r) * len(v) for _, r, v in self._tasks)
            total_slots = len(self._tasks)
            if total == 0:
                self.signals.finished.emit()
                return
            # 점수 디스크 캐시 옵션 (#5B) — active 모델은 실행 중 불변이므로
            # 시그니처는 한 번만 계산한다.
            persist = bool(getattr(self._cfg, "persist_scores", False))
            score_sig = _score_signature(self._cfg) if persist else ""
            done = 0
            for slot_idx, (slot, refs, vals) in enumerate(self._tasks):
                if self._stop.is_set():
                    return
                if not refs or not vals:
                    self.signals.slot_finished.emit(
                        slot, slot_idx + 1, total_slots,
                    )
                    continue
                # 1) val features 빌드 (디스크 캐시 있으면 빠름)
                from .. import i18n
                # 특징 분석 단계도 진행률을 표시해 '0 에서 멈춘 것처럼' 보이지 않게
                # 한다(#2) — 이미지 장수(ref+val) 기준 카운트.
                self.signals.phase.emit(i18n.KO.PHASE_FEATURE)
                feat_total = len(refs) + len(vals)
                self.signals.progress.emit(0, feat_total)
                # ★ val 특징 추출은 이 슬롯에서 가장 오래 걸리는 구간이다.  콜백
                #   없이 build() 를 통째로 기다리면 바가 0 에 얼어붙어 있다가
                #   len(vals) 로 튄다 — 사진 1장마다 중계해 계속 움직이게 한다.
                val_feats = self._slot_cache.build(
                    slot, vals, cfg=self._cfg,
                    progress=lambda done, _t: self.signals.progress.emit(
                        done, feat_total),
                )
                # 2) ref features (sim.extract 가 디스크 캐시 자동 사용)
                ref_feats: Dict[Path, Feature] = {}
                for ri, (r, feat) in enumerate(extract_each(
                        refs, cfg=self._cfg, side="ref",
                        failed="기준 특징 추출 실패 — 이 기준은 점수가 없습니다: %s"), start=1):
                    if self._stop.is_set():
                        return
                    if feat is not None:
                        ref_feats[r.path] = feat
                    self.signals.progress.emit(len(vals) + ri, feat_total)

                # 3) 모든 (ref, val) 쌍 점수 — ThreadPoolExecutor 로 병렬 (#5).
                # _pipeline.score 의 cv2/numpy/skimage 호출은 GIL 을 잘 양보
                # 하므로 thread 가 실제 병렬 처리 가능.  cv2 내부 multi-thread
                # 는 over-subscription 회피 위해 외부에서만 병렬화한다.
                self.signals.phase.emit(i18n.KO.PHASE_SCORING)
                # 디스크 캐시가 켜져 있으면 슬롯의 기존 점수를 불러와 재계산을
                # 건너뛰고, 새로 계산한 점수까지 합쳐 다시 저장한다 (#5B).
                disk_scores = (_load_slot_scores(slot, score_sig)
                               if persist else None)
                out_map = self._score_pairs_parallel(
                    slot, refs, vals, ref_feats, val_feats,
                    done_offset=done, total=total, disk_scores=disk_scores,
                )
                done += len(refs) * len(vals)
                if persist and out_map:
                    _save_slot_scores(slot, score_sig, out_map)
                # 슬롯 단위로 진행률 + 슬롯 완료 emit.
                self.signals.progress.emit(done, total)
                self.signals.slot_finished.emit(
                    slot, slot_idx + 1, total_slots,
                )
                # 메모리 절약: 점수 계산이 끝났으니 features 는 더 이상
                # 필요 없음 (점수 캐시만 남으면 _launch_matcher 가 즉시 응답).
                if self._release_after_slot:
                    self._slot_cache.release(slot)
                    # ref features 도 같이 회수.
                    ref_feats.clear()
                    val_feats.clear()
            self.signals.finished.emit()
        except Exception as exc:        # pragma: no cover — 안전망
            self.signals.failed.emit(str(exc))

    def _score_pairs_parallel(self,
                               slot: str,
                               refs: List[ImageItem],
                               vals: List[ImageItem],
                               ref_feats: Dict[Path, Feature],
                               val_feats: Dict[Path, Feature],
                               *,
                               done_offset: int,
                               total: int,
                               disk_scores: Optional[Dict[str, float]] = None,
                               ) -> Optional[Dict[str, float]]:
        """(ref × val) 모든 쌍을 ThreadPoolExecutor 로 병렬 계산해 score_cache 에 저장.

        쌍을 한꺼번에 전부 제출하지 않고 in-flight future 를 ``window`` 개로
        제한한다(#5A) — 50,000+ 쌍에서도 ``pair_args``/``futures`` 리스트가
        한꺼번에 메모리를 점유하지 않아 속도 저하/메모리 급증을 막는다.

        ``disk_scores`` 가 주어지면(#5B) 이미 계산된 쌍은 계산을 건너뛰고
        캐시 값을 그대로 사용하며, 슬롯의 전체 점수 맵을 돌려줘 호출자가 다시
        디스크에 저장하게 한다.  ``None`` 이면 영속 캐시 비활성(반환값 None).
        """
        persist = disk_scores is not None
        out_map: Optional[Dict[str, float]] = {} if persist else None
        mtime_cache: Dict[Path, int] = {}
        done = done_offset

        def _key(rp: Path, vp: Path) -> str:
            return (f"{rp}|{_stat_mtime(rp, mtime_cache)}"
                    f"|{vp}|{_stat_mtime(vp, mtime_cache)}")

        def _iter_miss_pairs():
            """미계산 쌍만 yield. 디스크 캐시 hit 은 즉석에서 처리(진행 카운트 포함)."""
            nonlocal done
            for r in refs:
                rf = ref_feats.get(r.path)
                if rf is None:
                    continue
                for v in vals:
                    vf = val_feats.get(v.path)
                    if vf is None:
                        continue
                    rp, vp = r.path, v.path
                    if persist:
                        k = _key(rp, vp)
                        cached = disk_scores.get(k)
                        if cached is not None:
                            self._score_cache.put(slot, rp, vp, cached)
                            out_map[k] = cached
                            done += 1
                            if done % 25 == 0:
                                self.signals.progress.emit(done, total)
                            continue
                    yield (rp, vp, rf, vf)

        # 점수 시그니처(`_score_signature`)가 키로 삼는 재채점 항·중앙가중을 **실제 채점에도
        # 똑같이** 넘긴다 — 키에는 있는데 채점엔 안 쓰면, 다른 설정으로 만든 점수가 이
        # 설정의 이름으로 디스크에 저장된다.  중앙가중 해석은 ``score_ref_classical`` 과 같은
        # ``pipeline.score_pair`` 하나다.
        _comps = getattr(self._cfg, "rerank_components", None)
        comps = set(_comps) if _comps else None

        def _score(args):
            rp, vp, rf, vf = args
            try:
                return rp, vp, float(_pipeline.score_pair(rf, vf, self._cfg, components=comps))
            except Exception:
                _LOG.warning("점수 계산 실패 — 이 쌍은 건너뜁니다: %s ↔ %s",
                             rp, vp, exc_info=True)
                return rp, vp, None

        n_workers = _worker_count()
        window = max(8, n_workers * 4)
        miss = _iter_miss_pairs()
        inflight: set = set()
        with ThreadPoolExecutor(max_workers=n_workers) as pool:
            for _ in range(window):
                try:
                    inflight.add(pool.submit(_score, next(miss)))
                except StopIteration:
                    break
            while inflight:
                if self._stop.is_set():
                    pool.shutdown(wait=False, cancel_futures=True)
                    return out_map
                finished, inflight = wait(
                    inflight, timeout=0.5,
                    return_when=FIRST_COMPLETED,
                )
                for fut in finished:
                    rp, vp, s = fut.result()
                    done += 1
                    if s is not None:
                        self._score_cache.put(slot, rp, vp, s)
                        if persist:
                            out_map[_key(rp, vp)] = s
                    if done % 25 == 0:
                        self.signals.progress.emit(done, total)
                    try:
                        inflight.add(pool.submit(_score, next(miss)))
                    except StopIteration:
                        pass
        return out_map
