"""SSIM 빠른 길 — skimage ``structural_similarity`` 와 **비트까지** 같아야 한다.

최적화(2026-12-05): 채점 쌍 하나 시간의 약 80% 가 SSIM 이었다.  기준 사진에만 달린 통계를
쌍마다 다시 구하지 않게 다시 썼다.  같은 연산 · 같은 순서라 값이 같다 — skimage 가 바뀌어
값이 갈리면 이 테스트가 먼저 깨진다(점수가 달라지면 임계값 · 디스크 점수 캐시가 어긋난다)."""
from __future__ import annotations

import threading

import numpy as np
import pytest

pytest.importorskip("skimage")
cv2 = pytest.importorskip("cv2")

from skimage.metrics import structural_similarity  # noqa: E402

from aoi_verification.app.similarity import ssim  # noqa: E402


def _images():
    rng = np.random.default_rng(7)
    noise = lambda h, w: rng.integers(0, 256, (h, w), dtype=np.uint8)  # noqa: E731
    grad = np.clip(np.linspace(0, 255, 384)[None, :] + rng.normal(0, 20, (288, 384)),
                   0, 255).astype(np.uint8)
    return [noise(288, 384), cv2.GaussianBlur(noise(288, 384), (9, 9), 0),
            np.full((288, 384), 128, np.uint8), np.zeros((288, 384), np.uint8), grad,
            noise(250, 384), noise(288, 300), noise(7, 9), noise(20, 7), noise(100, 100)]


def _expected(a, b):
    if a.shape != b.shape:
        h, w = min(a.shape[0], b.shape[0]), min(a.shape[1], b.shape[1])
        a = cv2.resize(a, (w, h), interpolation=cv2.INTER_AREA)
        b = cv2.resize(b, (w, h), interpolation=cv2.INTER_AREA)
    return max(0.0, min(1.0, float(structural_similarity(a, b, data_range=255))))


def test_same_bits_as_skimage_with_the_ref_memo():
    imgs = _images()
    for a in imgs:                       # 기준 하나에 검증 여럿 — 기억한 통계를 다시 쓴다
        for b in imgs:
            assert ssim.ssim_score(a, b) == _expected(a, b)
        for b in imgs:                   # 순서를 바꿔도(기억이 b 쪽이 아니어도) 같다
            assert ssim.ssim_score(b, a) == _expected(b, a)


def test_raw_value_before_the_clamp_is_identical():
    imgs = _images()[:5]
    for a in imgs:
        for b in imgs:
            assert ssim._ssim_uint8(a, b) == structural_similarity(a, b, data_range=255)


def test_memo_does_not_mix_threads_or_reused_ids():
    a, b, c = _images()[:3]
    want = {(id(x), id(y)): _expected(x, y) for x in (a, b, c) for y in (a, b, c)}
    errors = []

    def _run(order):
        for x, y in order * 20:
            if ssim.ssim_score(x, y) != want[(id(x), id(y))]:
                errors.append((id(x), id(y)))
    ts = [threading.Thread(target=_run, args=([(a, b), (a, c)],)),
          threading.Thread(target=_run, args=([(b, a), (c, a)],)),
          threading.Thread(target=_run, args=([(c, b), (b, c)],))]
    for t in ts:
        t.start()
    for t in ts:
        t.join()
    assert errors == []
    # 같은 값의 새 배열(다른 객체)도 기억과 섞이지 않는다
    a2 = a.copy()
    a2[0, 0] ^= 1
    assert ssim.ssim_score(a2, b) == _expected(a2, b)


def test_small_or_float_images_still_go_through_skimage():
    tiny = np.zeros((6, 9), np.uint8)
    with pytest.raises(ValueError):          # 7 px 미만 — 예전처럼 채점 실패(후보에서 빠진다)
        ssim.ssim_score(tiny, tiny)
    f = np.linspace(0, 255, 64 * 64, dtype=np.float32).reshape(64, 64)
    assert not ssim._fast_ok(f, f)
    assert ssim.ssim_score(f, f) == pytest.approx(1.0)
