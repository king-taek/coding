"""GL 분석 — 히스토그램·ROI 통계·임계값 판정·화면 표시용 변환.

모두 **원본 비트심도 그대로** 계산한다.  8 bit 로 줄여 센 값은 쓰지 않는다
(이 앱은 검증 신뢰성이 우선이다).  화면 표시용 8 bit 변환은 ``to_display`` 하나뿐이고,
분석 함수는 그 결과를 보지 않는다.
"""

from __future__ import annotations

import numpy as np

from .roi import CIRCLE, Roi

LOW_RGB = (40, 128, 255)       # 하한 이하 — 파랑
HIGH_RGB = (255, 44, 36)       # 상한 이상 — 빨강
SCOPE_ALL, SCOPE_ROI, SCOPE_OFF = "all", "roi", "off"


def levels(bits: int) -> int:
    return 1 << int(bits)


# ---------------------------------------------------------------------------
# ROI → 값
# ---------------------------------------------------------------------------
def roi_mask(roi: Roi, shape_hw: tuple[int, int]) -> np.ndarray:
    """ROI 안쪽 픽셀 불리언 마스크(이미지 전체 크기).  원은 **픽셀 중심** 기준으로 판정한다."""
    h, w = shape_hw
    m = np.zeros((h, w), dtype=bool)
    x0, y0 = max(0, roi.x), max(0, roi.y)
    x1, y1 = min(w, roi.x + roi.w), min(h, roi.y + roi.h)
    if x1 <= x0 or y1 <= y0:
        return m
    if roi.kind == CIRCLE:
        cx, cy = roi.x + roi.w / 2.0, roi.y + roi.h / 2.0
        rx, ry = roi.w / 2.0, roi.h / 2.0
        ys, xs = np.mgrid[y0:y1, x0:x1]
        m[y0:y1, x0:x1] = (((xs + 0.5 - cx) / rx) ** 2 + ((ys + 0.5 - cy) / ry) ** 2) <= 1.0
    else:
        m[y0:y1, x0:x1] = True
    return m


def roi_values(img: np.ndarray, roi: Roi) -> np.ndarray:
    """ROI 안의 GL 값 1차원 배열(복사본 아님일 수 있다 — 읽기만 한다)."""
    h, w = img.shape
    x0, y0 = max(0, roi.x), max(0, roi.y)
    x1, y1 = min(w, roi.x + roi.w), min(h, roi.y + roi.h)
    if x1 <= x0 or y1 <= y0:
        return img[:0, 0]
    part = img[y0:y1, x0:x1]
    if roi.kind != CIRCLE:
        return part.reshape(-1)
    cx, cy = roi.x + roi.w / 2.0, roi.y + roi.h / 2.0
    ys, xs = np.mgrid[y0:y1, x0:x1]
    inside = (((xs + 0.5 - cx) / (roi.w / 2.0)) ** 2
              + ((ys + 0.5 - cy) / (roi.h / 2.0)) ** 2) <= 1.0
    return part[inside]


# ---------------------------------------------------------------------------
# 히스토그램·통계
# ---------------------------------------------------------------------------
def histogram(values: np.ndarray, bits: int) -> np.ndarray:
    """GL 값별 픽셀 수(길이 ``2**bits``).  범위 밖 값은 맨 끝에 모은다(조용히 버리지 않는다)."""
    n = levels(bits)
    v = np.asarray(values).reshape(-1)
    if v.size == 0:
        return np.zeros(n, dtype=np.int64)
    if int(v.max()) >= n:
        v = np.minimum(v, n - 1)
    return np.bincount(v.astype(np.int64, copy=False), minlength=n).astype(np.int64)


def stats(values: np.ndarray, lo: int, hi: int) -> dict:
    """픽셀 수·평균·표준편차(모집단)·최소·최대·하한 이하·상한 이상.

    비어 있으면 ``n == 0`` 이고 나머지는 ``None``/0 이다."""
    v = np.asarray(values).reshape(-1)
    n = int(v.size)
    if n == 0:
        return {"n": 0, "mean": None, "std": None, "min": None, "max": None,
                "below": 0, "above": 0}
    f = v.astype(np.float64)
    return {"n": n, "mean": float(f.mean()), "std": float(f.std()),
            "min": int(v.min()), "max": int(v.max()),
            "below": int((v <= lo).sum()), "above": int((v >= hi).sum())}


def zone_ratios(hist: np.ndarray, lo: int, hi: int) -> tuple[float, float, float]:
    """히스토그램을 세 구역(하한 이하 · 사이 · 상한 이상)의 % 로 — 화면 칠하기·``stats`` 와 같은 경계.

    하한·상한 값 자신은 각각 '이하'·'이상' 쪽이다.  비었으면 (0, 0, 0)."""
    h = np.asarray(hist, dtype=np.int64).reshape(-1)
    total = int(h.sum())
    if total == 0:
        return 0.0, 0.0, 0.0
    below = int(h[:max(0, lo + 1)].sum())
    above = int(h[max(0, hi):].sum())
    return (below / total * 100.0, (total - below - above) / total * 100.0,
            above / total * 100.0)


def auto_thresholds(hist: np.ndarray, tail: float = 0.005) -> tuple[int, int]:
    """하위·상위 ``tail`` 비율 지점 → (하한, 상한).  하한 < 상한을 보장한다."""
    total = int(hist.sum())
    n = len(hist)
    if total == 0:
        return 0, n - 1
    c = np.cumsum(hist)
    lo = int(np.searchsorted(c, total * tail, side="left"))
    hi = int(np.searchsorted(c, total * (1.0 - tail), side="left"))
    lo = max(0, min(lo, n - 2))
    hi = max(lo + 1, min(hi, n - 1))
    return lo, hi


def clamp_thresholds(lo: int, hi: int, bits: int) -> tuple[int, int]:
    """범위 안으로 가두고 하한 < 상한을 지킨다(어긋나면 상한을 하한+1 로)."""
    top = levels(bits) - 1
    lo = max(0, min(int(lo), top - 1))
    hi = max(lo + 1, min(int(hi), top))
    return lo, hi


# ---------------------------------------------------------------------------
# 화면 표시
# ---------------------------------------------------------------------------
def display_range(bits: int) -> tuple[int, int]:
    """화면 대비 범위 — 늘 비트 전체 범위다(보기 전용 — 분석 값은 그대로)."""
    return 0, levels(bits) - 1


def to_display(img: np.ndarray, rng: tuple[int, int]) -> np.ndarray:
    """원본 → 화면용 8 bit 회색(uint8).  분석에는 쓰지 않는다."""
    lo, hi = rng
    span = max(1, hi - lo)
    f = (img.astype(np.float32) - lo) * (255.0 / span)
    return np.clip(f, 0, 255).astype(np.uint8)


def _apply_lut(img: np.ndarray, lut: np.ndarray) -> np.ndarray:
    """``lut[img]`` 과 같은 H×W×3 uint8 — 더 빠른 길로(2차원 팬시 인덱싱은 느리다)."""
    if img.dtype == np.uint8:
        try:
            import cv2
            return cv2.LUT(cv2.merge([img, img, img]), lut.reshape(256, 1, 3))
        except Exception:
            pass
    return np.take(lut, img, axis=0)


def overlay_rgb(img: np.ndarray, rng: tuple[int, int], lo: int, hi: int,
                scope: str, rois: list[Roi]) -> np.ndarray:
    """화면용 RGB(H×W×3 uint8): 회색 위에 하한 이하=파랑, 상한 이상=빨강.

    ``scope`` — 전체 / ROI 안쪽만(``rois`` 합집합) / 끄기.  하한<상한이라 두 색은 겹치지 않는다.

    8 · 16 bit 는 값마다 색을 한 번 정한 표(LUT)로 칠한다 — 문턱을 끌 때마다 화소 전체를 float 로
    바꾸던 것을 피한다(4000² 한 번: 8-bit 약 400 → 40 ms, 16-bit 약 290 → 100 ms, 최적화 검토 A3).
    값마다 같은 계산이라 바이트가 같다(`test_overlay_lut_is_byte_identical`)."""
    if img.dtype in (np.uint8, np.uint16):
        values = np.arange(np.iinfo(img.dtype).max + 1, dtype=img.dtype)
        lut = np.repeat(to_display(values, rng)[:, None], 3, axis=1)
        if scope == SCOPE_ALL:
            lut[values <= lo] = LOW_RGB
            lut[values >= hi] = HIGH_RGB
        rgb = _apply_lut(img, lut)
        if scope != SCOPE_ROI:
            return rgb
    else:
        g = to_display(img, rng)
        rgb = np.repeat(g[:, :, None], 3, axis=2)
        if scope == SCOPE_OFF:
            return rgb
    low = img <= lo
    high = img >= hi
    if scope == SCOPE_ROI:
        inside = np.zeros(img.shape, dtype=bool)
        for r in rois:
            inside |= roi_mask(r, img.shape)
        low &= inside
        high &= inside
    rgb[low] = LOW_RGB
    rgb[high] = HIGH_RGB
    return rgb


# ---------------------------------------------------------------------------
# 그래프에서 가리킨 밝기가 사진의 어디인지 (현택님 2026-12-31 'B안. 이 밝기는 어디')
# ---------------------------------------------------------------------------
NEAR_LEVELS = 7                # 가리킨 GL 의 양옆 — 8 bit 기준.  비트가 많으면 그래프에서 같은 폭이 되게 늘린다
NEAR_KEEP = 0.3                # 그 밖의 화소에 남기는 밝기


def near_band(gl: int, n_levels: int) -> tuple[int, int]:
    """그래프에서 ``gl`` 을 가리켰을 때 '그 밝기' 로 보는 범위(양 끝 포함)."""
    half = round(NEAR_LEVELS * n_levels / 256)
    return max(0, int(gl) - half), min(n_levels - 1, int(gl) + half)


def near_gray(img: np.ndarray, gray: np.ndarray, a: int, b: int) -> np.ndarray:
    """GL ``a``~``b`` 인 화소만 제 밝기, 나머지는 어둡게 — 화면용 8 bit 회색(보기 전용).

    ``gray`` 는 그 사진의 화면용 회색(:func:`to_display` 와 같은 값).  범위는 원본 비트로 가른다.
    마우스가 움직일 때마다 부르므로 빠른 길로만 한다(4000² 한 번에 8 · 16 bit 약 10 ms)."""
    import cv2
    out = cv2.convertScaleAbs(gray, alpha=NEAR_KEEP)
    cv2.copyTo(gray, cv2.inRange(img, int(a), int(b)), out)
    return out
