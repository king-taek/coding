"""최근접 검색 — 고속 모드의 후보 검색.

대용량에서 ref 마다 전 val 과 정밀 비교하는 O(N×M) SSIM 을 피하려고, CNN
임베딩으로 top-K 후보만 추린 뒤 기존 ``pipeline.score()`` 로 재정렬한다.

**NumPy 브루트포스 cosine** 하나다 — 슬롯당 수천~수만 벡터 규모에서는 단일 행렬곱이라
정확하면서도 충분히 빠르다.  (배포본에 없는 근사 검색 라이브러리 갈래는 지웠다.)

임베딩은 embedder 가 L2 정규화해 주지만, 안전하게 한 번 더 정규화한다 (cosine = 내적).
"""

from __future__ import annotations

from typing import List, Optional, Tuple

import numpy as np


def _normalize(mat: np.ndarray) -> np.ndarray:
    arr = np.ascontiguousarray(mat, dtype=np.float32)
    if arr.ndim == 1:
        arr = arr.reshape(1, -1)
    norms = np.linalg.norm(arr, axis=1, keepdims=True) + 1e-9
    return arr / norms


class BruteForceIndex:
    """NumPy cosine 브루트포스 검색 — q·Mᵀ 한 번으로 정확한 top-K."""

    def __init__(self) -> None:
        self._mat: Optional[np.ndarray] = None     # (N, D) L2-정규화
        self._count = 0

    def add(self, ids: List[int], vecs: np.ndarray) -> None:
        # build_from 이 라벨 0..N-1 을 순서대로 주므로 행 순서가 곧 라벨.
        self._mat = _normalize(vecs)
        self._count = self._mat.shape[0]

    def query(self, vec: np.ndarray, k: int) -> List[Tuple[int, float]]:
        if self._count == 0 or self._mat is None:
            return []
        k = max(1, min(int(k), self._count))
        q = _normalize(vec)[0]                          # (D,)
        sims = self._mat @ q                            # (N,) cosine
        if k < self._count:
            cand = np.argpartition(-sims, k - 1)[:k]
        else:
            cand = np.arange(self._count)
        cand = cand[np.argsort(-sims[cand])]            # 점수 내림차순
        return [(int(i), float(sims[i])) for i in cand]


def build_from(embeddings: dict) -> Optional[Tuple[object, list]]:
    """{path: vec} → (인덱스, 라벨순 경로 리스트).  벡터 없으면 None.

    라벨 i 는 반환된 경로 리스트의 i 번째에 대응한다.
    """
    if not embeddings:
        return None
    paths = [p for p, v in embeddings.items() if v is not None and v.size > 0]
    if not paths:
        return None
    mat = np.stack([embeddings[p].astype(np.float32) for p in paths])
    idx = BruteForceIndex()
    idx.add(list(range(len(paths))), mat)
    return idx, paths
