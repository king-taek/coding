"""Structural Similarity Index (SSIM) — 중심 ROI 에 대해 계산."""

from __future__ import annotations

import threading

import numpy as np

try:
    from scipy.ndimage import uniform_filter as _uniform  # type: ignore
    from skimage.metrics import structural_similarity as _ssim  # type: ignore
    from skimage.util import crop as _crop  # type: ignore
    _HAS_SKIMAGE = True
except Exception:  # pragma: no cover
    _HAS_SKIMAGE = False

# skimage 기본값(uniform 7×7 · 표본 공분산 · K1 0.01 · K2 0.03 · data_range 255) 그대로.
_WIN = 7
_COV_NORM = _WIN ** 2 / (_WIN ** 2 - 1)
_C1 = (0.01 * 255) ** 2
_C2 = (0.03 * 255) ** 2
_tls = threading.local()       # 스레드마다 마지막 기준(a) 사진의 통계 하나


def ssim_score(a_gray: np.ndarray, b_gray: np.ndarray) -> float:
    """SSIM 점수 — 0.0 ~ 1.0 (음수가 나올 수 있어 0 으로 클램프)."""
    if a_gray.size == 0 or b_gray.size == 0:
        return 0.0

    # 모양을 맞춰주기 위해 작은 쪽으로 리사이즈
    if a_gray.shape != b_gray.shape:
        import cv2  # local import — heavy
        h = min(a_gray.shape[0], b_gray.shape[0])
        w = min(a_gray.shape[1], b_gray.shape[1])
        a_gray = cv2.resize(a_gray, (w, h), interpolation=cv2.INTER_AREA)
        b_gray = cv2.resize(b_gray, (w, h), interpolation=cv2.INTER_AREA)

    if _HAS_SKIMAGE:
        if _fast_ok(a_gray, b_gray):
            score = float(_ssim_uint8(a_gray, b_gray))
        else:
            score = float(_ssim(a_gray, b_gray, data_range=255))
    else:
        score = _ssim_fallback(a_gray, b_gray)
    return max(0.0, min(1.0, score))


def _fast_ok(a: np.ndarray, b: np.ndarray) -> bool:
    """skimage 와 비트까지 같게 다시 쓸 수 있는 입력 — uint8 2차원 · 같은 크기 · 창(7)보다 큼.
    그 밖(다른 dtype · 작은 사진의 ValueError 등)은 skimage 를 그대로 부른다."""
    return (a.dtype == np.uint8 and b.dtype == np.uint8 and a.ndim == 2
            and a.shape == b.shape and min(a.shape) >= _WIN)


def _stats(img: np.ndarray):
    """한 사진에만 달린 항 ``(x, ux, ux², vx)`` — skimage 와 같은 연산 · 같은 순서."""
    x = img.astype(np.float64, copy=False)
    ux = _uniform(x, size=_WIN)
    vx = _COV_NORM * (_uniform(x * x, size=_WIN) - ux * ux)
    return x, ux, ux ** 2, vx


def _ref_stats(img: np.ndarray):
    """채점 루프는 기준 하나에 검증 여럿을 차례로 붙인다(스레드 풀도 기준 순서로 나눈다) —
    기준 쪽 통계를 스레드마다 하나 기억한다.  `is` 로 비교하고 사진을 함께 쥐고 있어 다른
    사진과 섞이지 않는다.  검증 쪽까지 기억하면 사진마다 3.5 MB 라 기억하지 않는다."""
    memo = getattr(_tls, "memo", None)
    if memo is not None and memo[0] is img:
        return memo[1]
    st = _stats(img)
    _tls.memo = (img, st)
    return st


def _ssim_uint8(a: np.ndarray, b: np.ndarray) -> float:
    """``skimage.metrics.structural_similarity(a, b, data_range=255)`` 와 비트까지 같다
    (skimage 0.26 · 회귀 가드 `test_ssim_fast_path`).  기준 사진 통계를 쌍마다 다시 구하지 않는다."""
    x, ux, ux2, vx = _ref_stats(a)
    y, uy, uy2, vy = _stats(b)
    vxy = _COV_NORM * (_uniform(x * y, size=_WIN) - ux * uy)
    A1, A2, B1, B2 = (
        2 * ux * uy + _C1,
        2 * vxy + _C2,
        ux2 + uy2 + _C1,
        vx + vy + _C2,
    )
    S = (A1 * A2) / (B1 * B2)
    return _crop(S, (_WIN - 1) // 2).mean(dtype=np.float64)


def _ssim_fallback(a: np.ndarray, b: np.ndarray) -> float:
    """skimage 없을 때를 위한 단순 SSIM (글로벌)."""
    a = a.astype(np.float64)
    b = b.astype(np.float64)
    mu_a = a.mean(); mu_b = b.mean()
    va = a.var(); vb = b.var()
    cov = ((a - mu_a) * (b - mu_b)).mean()
    c1 = (0.01 * 255) ** 2
    c2 = (0.03 * 255) ** 2
    num = (2 * mu_a * mu_b + c1) * (2 * cov + c2)
    den = (mu_a ** 2 + mu_b ** 2 + c1) * (va + vb + c2)
    if den == 0:
        return 0.0
    return num / den
