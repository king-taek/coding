"""Slot 단위 in-RAM 특징 / 점수 캐시.  사전 계산 워커(QThread)는 :mod:`...workers.slot_precompute`.

Qt 를 import 하지 않는다 — PyQt6 없는 곳에서도 캐시 · 점수 로직을 시험할 수 있게(개선점 K2, 2026-12-16).

Stage 2 에서 한 슬롯의 모든 검증측 이미지 ``Feature`` 객체를 한 번만 추출하고,
같은 슬롯의 여러 reference 가 매칭될 때 디스크 재로드 없이 그대로 재사용한다.
나아가 (ref, val) 모든 쌍의 점수도 Stage 2 진입 시 미리 한 번에 계산해서
``SlotScoreCache`` 에 보관 → 매 reference 마다 점수 재계산 없이 즉시 응답.

설계 원칙:
- **per-image 디스크 캐시 (``feature_cache_dir`` 의 .npz) 는 그대로 사용**.
  이 모듈은 그 위에 ‘얼마 동안 RAM 에 들고 있을지’ 를 결정하는 매니저일 뿐이다.
- 메모리 규율을 위해 ‘활성 슬롯 1 개’ + 옵션으로 ‘미리 로드해둘 다음 슬롯 1 개’
  만 유지. 슬롯 변경 시 이전 슬롯의 dict 를 명시적으로 비워 RAM 을 빠르게
  돌려준다.
- thread-safe: ``threading.Lock`` 으로 보호.
"""

from __future__ import annotations

import gzip
import hashlib
import json
import logging
import os
import threading
from collections import OrderedDict
from concurrent.futures import Future, wait
from pathlib import Path
from typing import Dict, Iterable, Iterator, List, Optional, Tuple

from ..models.slot import ImageItem
from ..utils import cache as _cache
from ..utils import nas_wait
from . import pipeline as _pipeline
from .pipeline import Feature

_LOG = logging.getLogger("aoi.match")

# OpenCV 가 내부에서 multi-threading 하면 우리 ThreadPoolExecutor 와
# over-subscription 발생 → 오히려 느려짐.  외부에서만 병렬화하도록 끔.
try:
    import cv2 as _cv2
    _cv2.setNumThreads(1)
except Exception:
    pass


def _worker_count() -> int:
    """ThreadPoolExecutor 워커 수 — CPU 코어 -1 (UI 응답성 확보)."""
    return max(2, (os.cpu_count() or 2) - 1)


def extract_each(items: Iterable[ImageItem], *, cfg=None, side: Optional[str] = None,
                 failed: str) -> Iterator[Tuple[ImageItem, Optional[Feature]]]:
    """사진마다 ``(항목, Feature)`` 를 **들어온 순서대로** 낸다 — 추출은 여러 스레드가 나눠 한다.

    디코드 · ORB 가 GIL 을 놓아 스레드로 나뉜다.  예전엔 한 장씩 뽑았다(사용자 PC 실측 2026-12-22: 초당 18 → 114장,
    특징 값은 같음).  ``side`` 가 없으면 항목의 쪽을 쓴다.  실패한 사진은 ``failed`` 문구로 남기고 ``None`` 을 낸다.
    받는 쪽이 도중에 그만두거나 [중지] 되면 아직 시작하지 않은 사진은 뽑지 않는다(뽑던 사진은 기다리지 않는다).

    일꾼은 daemon 스레드다 — 스레드 풀은 파이썬이 끝날 때 줄 선 사진을 **전부** 뽑고서야 놓아줘, 도중에 창을
    닫으면 프로세스가 뒤에 남는다(``coords.by_folder`` 와 같은 이유)."""
    items = list(items)
    feats = [Future() for _ in items]
    order = iter(range(len(items)))                # 일꾼들이 번호를 하나씩 꺼내 간다
    stopped = threading.Event()

    def one(it: ImageItem) -> Optional[Feature]:
        try:
            return nas_wait.retry(
                lambda: _pipeline.extract(it.path, cfg=cfg, side=side or getattr(it, "side", "val")), it.path)
        except Exception:
            _LOG.warning(failed, it.path, exc_info=True)
            return None

    @nas_wait.wait_here(nas_wait.Job(stopped))     # 연결이 끊기면 그 사진을 빼지 않고 기다렸다 다시 뽑는다
    def work() -> None:
        for i in order:
            if stopped.is_set():
                return
            try:
                feats[i].set_result(one(items[i]))
            except BaseException as e:             # 삼키지 않는다 — 받는 쪽이 다시 낸다
                feats[i].set_exception(e)

    try:
        for _ in range(min(_worker_count(), len(items))):
            threading.Thread(target=work, name="extract", daemon=True).start()
        for it, feat in zip(items, feats):
            while not feat.done():                 # 연결이 끊겨 한 장도 안 끝나는 동안에도 [중지] 를 본다
                wait([feat], timeout=0.3)
                if nas_wait.asked_to_stop():
                    raise nas_wait.Stopped
            yield it, feat.result()
    finally:
        stopped.set()


# ---------------------------------------------------------------------------
# 점수 디스크 영속 캐시 (#5B) — 옵션. 슬롯당 1 파일(gzip-JSON).
#
# 한 쌍의 점수는 (전처리 cfg, 엔진, active 모델, 가중치) 에 따라 달라지므로
# 이 모든 요소를 묶은 ``signature`` 로 파일을 분리한다.  개별 엔트리 키에는
# ref/val 의 절대경로 + mtime 을 박아두어, 사진이 바뀌면 키가 달라져 자동으로
# 무효화(재계산)된다 (utils/cache.py 와 동일한 패턴).
# ---------------------------------------------------------------------------
def _score_signature(cfg) -> str:
    """점수에 영향을 주는 모든 설정을 묶은 sha1 시그니처."""
    from .. import config as _config
    src = "|".join([
        # 특징 추출·점수 공식이 바뀌면 옛 점수 파일이 적중하지 않게 한다(pipeline 참고).
        _pipeline._FEATURE_VERSION,
        getattr(cfg, "engine", "basic"),
        cfg.cache_extra("ref") if cfg is not None else "",
        cfg.cache_extra("val") if cfg is not None else "",
        # 재채점 항 선택·중앙가중도 점수를 바꾸므로 시그니처에 포함(캐시 분리).
        repr(sorted(getattr(cfg, "rerank_components", None) or [])) if cfg is not None else "",
        repr(float(getattr(cfg, "orb_center_weight", 0.0) or 0.0)) if cfg is not None else "",
        repr(_config.CONFIG.similarity.normalized()),
    ])
    return hashlib.sha1(src.encode("utf-8")).hexdigest()


def _stat_mtime(path: Path, cache: Dict[Path, int]) -> int:
    """저장 점수 키의 mtime — **특징을 만든 것과 같은 값**(`utils.cache.memo_mtime`, 실행 동안 기억).

    예전엔 여기서 새로 stat 했다.  실행 중 사진이 다시 쓰이면 옛 사진 특징으로 낸 점수가 새 mtime
    이름으로 저장돼 다음 실행부터 계속 옛 값이 맞았다(최적화 검토 5).  바뀌지 않은 사진은 같은
    정수라(둘 다 ``int(st_mtime)``) 이미 저장된 점수가 그대로 맞는다.  실패는 예전처럼 0."""
    m = cache.get(path)
    if m is None:
        m = int(_cache.memo_mtime(path))
        cache[path] = m
    return m


def _slot_score_file(slot: str, sig: str) -> Path:
    from ..utils import paths as _paths
    name = hashlib.sha1(slot.encode("utf-8")).hexdigest()
    return _paths.score_cache_dir() / f"{name}_{sig[:16]}.json.gz"


def _load_slot_scores(slot: str, sig: str) -> Dict[str, float]:
    """슬롯의 디스크 점수 맵 로드. 없거나 손상되면 빈 dict (손상 파일은 삭제)."""
    f = _slot_score_file(slot, sig)
    try:
        if not f.exists() or f.stat().st_size == 0:
            return {}
        with gzip.open(f, "rt", encoding="utf-8") as fh:
            data = json.load(fh)
        if isinstance(data, dict):
            return {str(k): float(v) for k, v in data.items()}
    except Exception:
        try:
            f.unlink()
        except OSError:
            pass
    return {}


def _save_slot_scores(slot: str, sig: str, mapping: Dict[str, float]) -> None:
    if not mapping:
        return
    f = _slot_score_file(slot, sig)
    tmp = f.parent / (f.name + ".tmp")
    try:
        with gzip.open(tmp, "wt", encoding="utf-8") as fh:
            json.dump(mapping, fh)
        tmp.replace(f)
    except OSError:
        try:
            tmp.unlink()
        except OSError:
            pass


class SlotFeatureCache:
    """슬롯명 → ``{Path: Feature}`` 매핑. ``set_active`` 로 활성 슬롯만 유지."""

    def __init__(self, *, keep_lookahead: bool = True) -> None:
        self._lock = threading.Lock()
        self._slots: Dict[str, Dict[Path, Feature]] = {}
        self._active: Optional[str] = None
        self._lookahead: Optional[str] = None
        self._keep_lookahead = bool(keep_lookahead)

    # ------------------------------------------------------------------
    def active_slot(self) -> Optional[str]:
        return self._active

    def has(self, slot: str) -> bool:
        with self._lock:
            return slot in self._slots

    def get_features(self, slot: str) -> Optional[Dict[Path, Feature]]:
        with self._lock:
            d = self._slots.get(slot)
            return None if d is None else dict(d)

    def size(self) -> int:
        with self._lock:
            return sum(len(d) for d in self._slots.values())

    # ------------------------------------------------------------------
    def set_active(self, slot: str) -> None:
        """``slot`` 을 활성으로 표시. 활성 + (옵션) lookahead 외의 슬롯은 제거."""
        with self._lock:
            self._active = slot
            keep = {slot}
            if self._keep_lookahead and self._lookahead:
                keep.add(self._lookahead)
            for k in list(self._slots.keys()):
                if k not in keep:
                    del self._slots[k]

    def set_lookahead(self, slot: Optional[str]) -> None:
        """다음에 진입할 가능성이 높은 슬롯을 표시. 활성/lookahead 외 슬롯 제거."""
        with self._lock:
            self._lookahead = slot
            keep = {self._active or "", slot or ""}
            for k in list(self._slots.keys()):
                if k not in keep:
                    del self._slots[k]

    def clear(self) -> None:
        """전부 비운다 — 세션이 끝났을 때(검증 중단 후 재실행) 쓴다.

        ``set_active`` 는 **활성 슬롯 하나는 남기므로** 세션 초기화에 못 쓴다.
        특징은 전처리 설정(cfg)에 따라 달라지는데 메모리 캐시엔 그 시그니처가
        박혀 있지 않다 — 설정을 바꿔 다시 돌릴 때 옛 특징이 남아 있으면 안 된다
        (디스크 캐시는 ``_score_signature`` 로 분리돼 있어 안전하다)."""
        with self._lock:
            self._slots.clear()
            self._active = None
            self._lookahead = None

    # ------------------------------------------------------------------
    def build(self, slot: str, items: Iterable[ImageItem],
              *, cfg=None, progress=None) -> Dict[Path, Feature]:
        """슬롯의 ``Feature`` 들을 추출(또는 캐시 로드) 해서 dict 로 반환·저장.

        이미 빌드된 슬롯은 그대로 반환한다 (idempotent). 항목이 추가됐다면
        새 path 만 추가 추출한다.  ``cfg`` 는 강화/KLA 전처리를 extract 에 전달.

        ``progress(done, total)`` 콜백이 주어지면 **사진 1장을 처리할 때마다**
        호출한다.  이 함수는 슬롯의 val 특징을 전부 뽑는 구간이라 콜드 캐시·NAS
        에서 가장 오래 걸리는데, 그동안 호출자가 진행을 보고할 방법이 없어
        로딩 바가 0 에 멈춰 있다가 튀었다(CLAUDE.md 로딩 계약 위반).
        캐시 hit 로 건너뛴 항목도 세어 done 이 단조 증가하게 한다.
        """
        items_list = list(items)
        existing: Dict[Path, Feature] = {}
        with self._lock:
            existing = dict(self._slots.get(slot, {}))

        total = len(items_list)

        def _tick(done: int) -> None:
            if progress is None:
                return
            try:
                progress(done, total)
            except Exception:
                # 진행 보고 실패가 추출을 막으면 안 된다 — 보조 기능이다.
                pass

        # 누락된 항목만 새로 추출 (디스크 캐시가 있다면 거의 무비용).
        # 검증측 특징 캐시이므로 side='val' (중앙 30% crop 의 side 별 적용).
        todo = [it for it in items_list if it.path not in existing]
        done = total - len(todo)
        for i in range(1, done + 1):
            _tick(i)
        # 단일 이미지 실패는 이 사진만 빠진다 — 호출자가 빈 dict 로 처리.
        # 조용히 삼키면 '왜 이 후보가 없지' 를 추적할 수 없으므로 남긴다.
        for it, feat in extract_each(todo, cfg=cfg, failed="특징 추출 실패 — 이 사진은 후보에서 빠집니다: %s"):
            if feat is not None:
                existing[it.path] = feat
            done += 1
            _tick(done)

        with self._lock:
            self._slots[slot] = existing
            # 만약 set_active 가 아직 호출되지 않았으면 이 슬롯을 활성으로 간주.
            if self._active is None:
                self._active = slot
        return dict(existing)

    # ------------------------------------------------------------------
    def release(self, slot: str) -> None:
        """슬롯의 RAM features 를 즉시 폐기.

        점수 계산이 끝나 더는 features 가 필요 없을 때 (스트리밍 사전 계산
        워커가 다음 슬롯으로 넘어갈 때) 호출. 점수 캐시는 별도 객체에 남아
        있어 그대로 유지되고, RAM 만 비운다.
        """
        with self._lock:
            self._slots.pop(slot, None)
            if self._active == slot:
                self._active = None
            if self._lookahead == slot:
                self._lookahead = None

    def known_slots(self) -> List[str]:
        with self._lock:
            return list(self._slots.keys())


# ---------------------------------------------------------------------------
# 점수 캐시 — (slot, ref_path, val_path) → score
# ---------------------------------------------------------------------------
class SlotScoreCache:
    """Stage 2 에서 모든 reference 와 모든 검증 후보 사이의 유사도 점수를
    미리 계산해 보관. 매 reference 마다 점수를 다시 매길 필요 없음.

    메모리 비용: 한 항목 ≈ 수십~수백 bytes(tuple+Path 참조).  대용량(슬롯
    수백 개 × 수백만 쌍)에서 무제한 증가하면 GB 단위가 되므로 **슬롯 LRU
    상한**(``max_pairs``)을 둔다.  상한 초과 시 가장 오래 접근하지 않은
    슬롯부터 제거 — 제거된 슬롯이 다시 필요해지면 matcher 폴백이 재계산
    하므로 정확도는 유지되고 메모리만 절약된다 (#17).
    """

    def __init__(self, *, max_pairs: int = 3_000_000) -> None:
        self._lock = threading.Lock()
        self._scores: "OrderedDict[str, Dict[Tuple[Path, Path], float]]" = OrderedDict()
        self._max_pairs = int(max_pairs)
        self._total = 0

    def _evict_locked(self, protect: str) -> None:
        """상한 초과 시 LRU 슬롯 제거 (``protect`` 슬롯은 보존)."""
        while self._total > self._max_pairs and len(self._scores) > 1:
            # OrderedDict 앞쪽 = 가장 오래 접근한 슬롯.
            victim = next(iter(self._scores))
            if victim == protect:
                # 보호 슬롯이 앞에 있으면 뒤로 미루고 다음 후보 평가.
                self._scores.move_to_end(victim)
                victim2 = next(iter(self._scores))
                if victim2 == protect:
                    break
                victim = victim2
            d = self._scores.pop(victim, None)
            if d:
                self._total -= len(d)

    def put(self, slot: str, ref_path: Path, val_path: Path, score: float) -> None:
        with self._lock:
            d = self._scores.get(slot)
            if d is None:
                d = {}
                self._scores[slot] = d
            self._scores.move_to_end(slot)
            key = (ref_path, val_path)
            if key not in d:
                self._total += 1
            d[key] = float(score)
            if self._total > self._max_pairs:
                self._evict_locked(protect=slot)

    def has_pair(self, slot: str, ref_path: Path, val_path: Path) -> bool:
        with self._lock:
            return (slot in self._scores
                    and (ref_path, val_path) in self._scores[slot])

    def get_pair(self, slot: str, ref_path: Path, val_path: Path) -> Optional[float]:
        with self._lock:
            d = self._scores.get(slot)
            if d is None:
                return None
            self._scores.move_to_end(slot)        # LRU 갱신
            return d.get((ref_path, val_path))

    def has_all_pairs(self,
                      slot: str,
                      ref_path: Path,
                      val_paths: Iterable[Path]) -> bool:
        """ref 와 주어진 모든 val 쌍 점수가 캐시에 있는지."""
        with self._lock:
            slot_scores = self._scores.get(slot)
            if not slot_scores:
                return False
            for v in val_paths:
                if (ref_path, v) not in slot_scores:
                    return False
            self._scores.move_to_end(slot)        # LRU 갱신
            return True

    def has_slot(self, slot: str) -> bool:
        with self._lock:
            return slot in self._scores

    def clear_slot(self, slot: str) -> None:
        with self._lock:
            d = self._scores.pop(slot, None)
            if d:
                self._total -= len(d)

    def clear(self) -> None:
        with self._lock:
            self._scores.clear()
            self._total = 0

    def size(self) -> int:
        with self._lock:
            return self._total
