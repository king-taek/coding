"""GL 뷰어 계산부 — ROI 모델·분석·파일 읽기 (Qt 없이).

지키는 계약:

- 분석은 **원본 비트심도 그대로**다(16 bit 값을 8 bit 로 줄여 세지 않는다).
- 도형은 사각형·원뿐이고 이미지 밖으로 나가지 않는다.
- 원은 픽셀 중심 기준 판정이다.  하한 < 상한을 늘 지킨다.
- 되돌리기는 50 단계다.
"""

from __future__ import annotations

import pytest

np = pytest.importorskip("numpy")

from aoi_verification.app.gl import analysis, loader, roi  # noqa: E402
from aoi_verification.app.gl.roi import Roi, RoiSet         # noqa: E402


def _img(h=40, w=60, bits=16):
    rng = np.random.default_rng(7)
    return rng.integers(0, 1 << bits, size=(h, w)).astype(np.uint16)


# ---------------------------------------------------------------- ROI 모델
def test_only_rect_and_circle_kinds_exist():
    for gone in ("HLINE", "VLINE", "SQUARE", "LINE_KINDS"):
        assert not hasattr(roi, gone)
    assert not hasattr(roi, "resize") and not hasattr(RoiSet, "add_line")
    assert not hasattr(analysis, "profile")


def test_shape_move_stays_inside_image():
    r = Roi(1, roi.RECT, "a", "#fff", x=10, y=10, w=20, h=10)
    m = roi.move(r, 1000, 1000, 60, 40)
    assert (m.x, m.y) == (40, 30)
    m = roi.move(r, -1000, -1000, 60, 40)
    assert (m.x, m.y) == (0, 0)


def test_from_drag_all_quadrants_and_too_small():
    # 원은 긴 변에 맞추고 드래그 방향을 따른다(이미지 밖은 안으로 민다).
    cases = {(30, 30): (10, 10, 20), (0, 0): (0, 0, 10),
             (30, 0): (10, 0, 20), (0, 30): (0, 10, 20)}
    for p1, (x, y, s) in cases.items():
        c = roi.from_drag(roi.CIRCLE, (10, 10), p1, 60, 40)
        assert (c.x, c.y, c.w, c.h) == (x, y, s, s), p1
    assert roi.from_drag(roi.RECT, (10, 10), (11, 30), 60, 40) is None
    r = roi.from_drag(roi.RECT, (30, 20), (10, 5), 60, 40)
    assert (r.x, r.y, r.w, r.h) == (10, 5, 20, 15)


def _rect(x=1, y=1):
    return Roi(0, roi.RECT, "", "", x=x, y=y, w=4, h=4)


def test_roiset_undo_limit():
    s = RoiSet()
    for i in range(60):
        s.add(_rect(i % 40))
    n = 0
    while s.undo():
        n += 1
    assert n == roi.UNDO_LIMIT


def test_roiset_delete_clear_names_and_colors():
    s = RoiSet()
    a = s.add(_rect(1))
    b = s.add(_rect(2))
    assert (a.name, b.name) == ("사각형 1", "사각형 2")
    assert s.add(Roi(0, roi.CIRCLE, "", "", x=5, y=5, w=4, h=4)).name == "원 1"
    s.delete(s.rois[-1].id)
    assert a.color != b.color
    assert s.delete(a.id) and [r.id for r in s.rois] == [b.id]
    c = s.add(_rect(3))
    assert c.name == "사각형 2" or c.name == "사각형 3"
    assert len({r.name for r in s.rois}) == len(s.rois)
    assert s.clear() and s.rois == [] and s.selected is None
    assert s.undo() and len(s.rois) == 2


# ------------------------------------------------------------------ 분석
def test_histogram_uses_full_bit_depth():
    img = np.array([[0, 1, 65535], [65535, 40000, 40000]], dtype=np.uint16)
    h = analysis.histogram(img, 16)
    assert len(h) == 65536 and h[65535] == 2 and h[40000] == 2 and h.sum() == 6


def test_histogram_out_of_range_values_go_to_last_bin():
    img = np.array([[10, 5000]], dtype=np.uint16)
    h = analysis.histogram(img, 12)              # 12 bit 범위(0~4095) 밖의 5000
    assert len(h) == 4096 and h[4095] == 1 and h.sum() == 2


def test_stats_matches_numpy_and_threshold_counts():
    img = _img()
    st = analysis.stats(img.reshape(-1), 1000, 60000)
    assert st["n"] == img.size
    assert st["mean"] == pytest.approx(float(img.mean()))
    assert st["std"] == pytest.approx(float(img.std()))
    assert st["below"] == int((img <= 1000).sum())
    assert st["above"] == int((img >= 60000).sum())
    e = analysis.stats(np.array([], dtype=np.uint16), 1, 2)
    assert e["n"] == 0 and e["mean"] is None


def test_rect_values_and_circle_is_pixel_center_based():
    img = _img()
    r = Roi(1, roi.RECT, "", "", x=5, y=4, w=10, h=6)
    assert np.array_equal(analysis.roi_values(img, r), img[4:10, 5:15].reshape(-1))
    c = Roi(2, roi.CIRCLE, "", "", x=10, y=10, w=10, h=10)
    m = analysis.roi_mask(c, img.shape)
    assert m.sum() == analysis.roi_values(img, c).size
    assert m[15, 15] and not m[10, 10]            # 지름 10 원: 모서리 픽셀은 밖
    assert m[:, :10].sum() == 0 and m[:10].sum() == 0
    # 정사각형 모양 영역보다 작고, 내접 원 면적(약 78.5)에 가깝다.
    assert 70 <= m.sum() <= 90


def test_mask_clips_to_image_for_shapes_outside():
    img = _img()
    r = Roi(1, roi.RECT, "", "", x=55, y=35, w=20, h=20)
    assert analysis.roi_values(img, r).size == 5 * 5
    far = Roi(2, roi.RECT, "", "", x=500, y=500, w=5, h=5)
    assert analysis.roi_values(img, far).size == 0


def test_auto_thresholds_and_clamp():
    img = _img(bits=12).astype(np.uint16)
    h = analysis.histogram(img, 12)
    lo, hi = analysis.auto_thresholds(h)
    assert 0 <= lo < hi <= 4095
    assert (img <= lo).mean() >= 0.004 and (img >= hi).mean() >= 0.004
    assert analysis.auto_thresholds(np.zeros(4096, dtype=np.int64)) == (0, 4095)
    assert analysis.clamp_thresholds(500, 100, 12) == (500, 501)
    assert analysis.clamp_thresholds(-5, 99999, 12) == (0, 4095)


def test_overlay_scope_all_roi_off_and_colors():
    img = np.full((10, 10), 500, dtype=np.uint16)
    img[0, 0] = 10
    img[9, 9] = 1000
    rng = (0, 1000)
    allv = analysis.overlay_rgb(img, rng, 100, 900, analysis.SCOPE_ALL, [])
    assert tuple(allv[0, 0]) == analysis.LOW_RGB and tuple(allv[9, 9]) == analysis.HIGH_RGB
    assert allv[5, 5, 0] == allv[5, 5, 1] == allv[5, 5, 2]
    off = analysis.overlay_rgb(img, rng, 100, 900, analysis.SCOPE_OFF, [])
    assert (off[..., 0] == off[..., 1]).all()
    r = Roi(1, roi.RECT, "", "", x=0, y=0, w=3, h=3)
    only = analysis.overlay_rgb(img, rng, 100, 900, analysis.SCOPE_ROI, [r])
    assert tuple(only[0, 0]) == analysis.LOW_RGB
    assert tuple(only[9, 9]) != analysis.HIGH_RGB          # ROI 밖은 칠하지 않는다


def test_display_is_view_only_analysis_untouched():
    img = _img()
    before = img.copy()
    analysis.to_display(img, analysis.display_range(16))
    assert np.array_equal(img, before)
    assert analysis.display_range(16) == (0, 65535)       # 늘 비트 전체 범위
    assert analysis.display_range(8) == (0, 255)


# ------------------------------------------------------------------ 파일
def test_load_16bit_tiff_keeps_values(tmp_path):
    cv2 = pytest.importorskip("cv2")
    a = _img(30, 40)
    p = tmp_path / "가나다 사진.tif"            # 한글 경로
    assert cv2.imencode(".tif", a)[0]
    p.write_bytes(cv2.imencode(".tif", a)[1].tobytes())
    g = loader.load_image(p)
    assert g.bits == 16 and np.array_equal(g.data, a) and not g.color


def test_gray_saved_as_rgb_is_not_color_but_real_color_is(tmp_path):
    cv2 = pytest.importorskip("cv2")
    g3 = np.dstack([np.full((16, 16), 90, np.uint8)] * 3)
    (tmp_path / "g.png").write_bytes(cv2.imencode(".png", g3)[1].tobytes())
    assert not loader.load_image(tmp_path / "g.png").color
    c = g3.copy()
    c[..., 2] = 200
    (tmp_path / "c.png").write_bytes(cv2.imencode(".png", c)[1].tobytes())
    lc = loader.load_image(tmp_path / "c.png")
    assert lc.color and loader.W_COLOR in lc.warnings and lc.data.ndim == 2


def test_is_color_matches_load_image(tmp_path):
    """GL 보기 버튼 판정(`is_color`)은 뷰어가 쓰는 `load_image().color` 와 같아야 한다."""
    cv2 = pytest.importorskip("cv2")
    gray = np.full((16, 16), 90, np.uint8)
    g3 = np.dstack([gray] * 3)
    c = g3.copy()
    c[..., 2] = 200
    a16 = _img(16, 16)
    cases = {"g.png": gray, "g3.png": g3, "c.png": c, "c.jpg": c, "g16.tif": a16}
    for name, arr in cases.items():
        p = tmp_path / name
        p.write_bytes(cv2.imencode(p.suffix, arr)[1].tobytes())
        assert loader.is_color(p) == loader.load_image(p).color, name
    assert loader.is_color(tmp_path / "c.png") and not loader.is_color(tmp_path / "g16.tif")
    bad = tmp_path / "bad.png"
    bad.write_bytes(b"not an image")
    with pytest.raises(loader.GlLoadError):
        loader.is_color(bad)


def test_load_missing_or_garbage_raises_korean_error(tmp_path):
    with pytest.raises(loader.GlLoadError):
        loader.load_image(tmp_path / "없음.png")
    bad = tmp_path / "bad.png"
    bad.write_bytes(b"not an image")
    with pytest.raises(loader.GlLoadError):
        loader.load_image(bad)


def test_raw_little_big_endian_header_and_short_file(tmp_path):
    a = np.arange(12, dtype=np.uint16).reshape(3, 4) * 1000
    le = tmp_path / "le.raw"
    le.write_bytes(b"\x00" * 8 + a.astype("<u2").tobytes())
    assert np.array_equal(loader.load_raw(le, 4, 3, 16, True, 8).data, a)
    be = tmp_path / "be.raw"
    be.write_bytes(a.astype(">u2").tobytes())
    assert np.array_equal(loader.load_raw(be, 4, 3, 16, False, 0).data, a)
    with pytest.raises(loader.GlLoadError):
        loader.load_raw(be, 40, 30, 16)
    assert loader.guess_raw_side(64 * 64 * 2, 16) == 64
    assert loader.guess_raw_side(1000, 16) == 0


# ------------------------------------------------------- 손잡이 크기 조절
def test_resize_handle_fixed_opposite_corner_and_flip():
    r = Roi(1, roi.RECT, "", "", x=10, y=10, w=20, h=10)
    g = roi.resize_handle(r, "se", 50, 30, 100, 100)
    assert (g.x, g.y, g.w, g.h) == (10, 10, 40, 20)
    g = roi.resize_handle(r, "nw", 0, 0, 100, 100)
    assert (g.x, g.y, g.x + g.w, g.y + g.h) == (0, 0, 30, 20)
    g = roi.resize_handle(r, "e", 5, 0, 100, 100)        # 반대편을 넘기면 뒤집힌다
    assert (g.x, g.w) == (5, 5)
    g = roi.resize_handle(r, "n", 0, 5, 100, 100)        # 변 손잡이는 한 축만 바꾼다
    assert (g.x, g.w, g.y, g.h) == (10, 20, 5, 15)


def test_resize_handle_circle_keeps_ratio():
    c = Roi(1, roi.CIRCLE, "", "", x=10, y=10, w=20, h=20)
    g = roi.resize_handle(c, "se", 50, 40, 100, 100)
    assert g.w == g.h == 40 and (g.x, g.y) == (10, 10)
    g = roi.resize_handle(c, "e", 50, 0, 100, 100)       # 변 손잡이: 다른 축은 가운데
    assert g.w == g.h == 40 and g.y == 0
    g = roi.resize_handle(c, "nw", 0, 5, 100, 100)
    assert g.w == g.h == 30 and (g.x, g.y) == (0, 0)


def test_resize_handle_never_leaves_image():
    r = Roi(1, roi.RECT, "", "", x=10, y=10, w=20, h=10)
    g = roi.resize_handle(r, "se", 9999, 9999, 100, 80)
    assert g.x + g.w <= 100 and g.y + g.h <= 80


# ----------------------------------------------- 컬러 → Scan 자동 확대
def test_color_photo_switches_to_scan_and_returns_defect_box(tmp_path, monkeypatch):
    cv2 = pytest.importorskip("cv2")
    Image = pytest.importorskip("PIL.Image")
    from aoi_verification.app.coords import scan_image

    col = np.zeros((20, 20, 3), np.uint8)
    col[..., 2] = 200
    cpath = tmp_path / "defect.jpg"
    cpath.write_bytes(cv2.imencode(".jpg", col)[1].tobytes())
    scan = tmp_path / "scan.t.jpg"
    Image.fromarray(np.full((50, 80), 77, np.uint8)).save(scan)
    cand = scan_image.Candidate(scan, (0.0, 0.0), (80, 50), (30.0, 20.0), (20, 10, 20, 20), 1.0)
    match = scan_image.ScanMatch(scan_image.OK, cpath, (1.0, 2.0), (1.0, 1.0), (cand,))
    monkeypatch.setattr(scan_image, "resolve", lambda p: match)
    scan_image.clear_caches()
    v = loader.load_for_view(cpath)
    assert v.scan_name == "scan.t.jpg" and v.target_box == (20, 10, 20, 20)
    assert v.image.shape == (50, 80) and int(v.image.data[0, 0]) == 77 and not v.image.color
    assert not v.scan_missing and v.source_path == str(cpath)


def test_color_photo_without_scan_falls_back_to_luminance(tmp_path, monkeypatch):
    cv2 = pytest.importorskip("cv2")
    from aoi_verification.app.coords import scan_image
    col = np.zeros((20, 20, 3), np.uint8)
    col[..., 2] = 200
    cpath = tmp_path / "defect.png"
    cpath.write_bytes(cv2.imencode(".png", col)[1].tobytes())
    monkeypatch.setattr(scan_image, "resolve",
                        lambda p: scan_image.ScanMatch(scan_image.NO_MANIFEST, cpath))
    v = loader.load_for_view(cpath)
    assert v.scan_missing and v.target_box is None and v.image.color
    assert v.scan_status == scan_image.NO_MANIFEST


def test_scan_failure_never_blocks_opening(tmp_path, monkeypatch):
    cv2 = pytest.importorskip("cv2")
    from aoi_verification.app.coords import scan_image
    col = np.zeros((20, 20, 3), np.uint8)
    col[..., 0] = 90
    cpath = tmp_path / "d.png"
    cpath.write_bytes(cv2.imencode(".png", col)[1].tobytes())

    def boom(p):
        raise RuntimeError("scan broke")
    monkeypatch.setattr(scan_image, "resolve", boom)
    v = loader.load_for_view(cpath)
    assert v.scan_missing and v.scan_status == scan_image.UNREADABLE


def test_gray_photo_is_not_sent_to_scan(tmp_path, monkeypatch):
    cv2 = pytest.importorskip("cv2")
    from aoi_verification.app.coords import scan_image
    called = []
    monkeypatch.setattr(scan_image, "resolve", lambda p: called.append(p))
    g = np.full((16, 16), 90, np.uint8)
    (tmp_path / "g.png").write_bytes(cv2.imencode(".png", g)[1].tobytes())
    v = loader.load_for_view(tmp_path / "g.png")
    assert not called and v.scan_name == "" and not v.scan_missing


# ---------------------------------------------------------------- 구역 비율(히스토그램 위 글자)
def test_zone_ratios_follow_the_same_rule_as_the_overlay_and_stats():
    h = np.zeros(256, np.int64)
    h[10], h[70], h[71], h[199], h[200], h[255] = 2, 3, 5, 7, 11, 13
    lo, mid, hi = analysis.zone_ratios(h, 70, 200)
    tot = h.sum()
    assert lo == pytest.approx((2 + 3) / tot * 100)         # 하한 '이하' — 하한 값 자신 포함
    assert hi == pytest.approx((11 + 13) / tot * 100)       # 상한 '이상' — 상한 값 자신 포함
    assert mid == pytest.approx((5 + 7) / tot * 100)
    assert lo + mid + hi == pytest.approx(100.0)
    vals = np.repeat(np.arange(256), h)
    st = analysis.stats(vals, 70, 200)
    assert lo == pytest.approx(st["below"] / st["n"] * 100)
    assert hi == pytest.approx(st["above"] / st["n"] * 100)


def test_zone_ratios_empty_histogram_is_all_zero():
    assert analysis.zone_ratios(np.zeros(256, np.int64), 70, 200) == (0.0, 0.0, 0.0)


def _old_overlay(img, rng, lo, hi, scope, rois):
    """LUT 이전 구현(최적화 검토 A3 전) — 바이트 비교 기준."""
    g = analysis.to_display(img, rng)
    rgb = np.repeat(g[:, :, None], 3, axis=2)
    if scope == analysis.SCOPE_OFF:
        return rgb
    low = img <= lo
    high = img >= hi
    if scope == analysis.SCOPE_ROI:
        inside = np.zeros(img.shape, dtype=bool)
        for r in rois:
            inside |= analysis.roi_mask(r, img.shape)
        low &= inside
        high &= inside
    rgb[low] = analysis.LOW_RGB
    rgb[high] = analysis.HIGH_RGB
    return rgb


@pytest.mark.parametrize("bits", [8, 16])
def test_overlay_lut_is_byte_identical(bits):
    rng_ = np.random.default_rng(bits)
    top = 255 if bits == 8 else 65535
    img = rng_.integers(0, top + 1, (64, 80), dtype=np.uint8 if bits == 8 else np.uint16)
    rois = [Roi(1, roi.RECT, "", "", x=5, y=5, w=30, h=20)]
    for rng in ((0, top), (10, top // 3), analysis.display_range(bits)):
        for lo, hi in ((0, top), (top // 4, top // 2), (top // 2, top // 2 + 1)):
            for scope in (analysis.SCOPE_ALL, analysis.SCOPE_ROI, analysis.SCOPE_OFF):
                new = analysis.overlay_rgb(img, rng, lo, hi, scope, rois)
                old = _old_overlay(img, rng, lo, hi, scope, rois)
                assert new.dtype == old.dtype and new.shape == old.shape
                assert np.array_equal(new, old), (rng, lo, hi, scope)


def test_near_band_is_fifteen_levels_of_8_bit_and_scales_with_bits():
    assert analysis.near_band(134, 256) == (127, 141)
    assert analysis.near_band(3, 256) == (0, 10) and analysis.near_band(255, 256) == (248, 255)
    assert analysis.near_band(2000, 4096) == (1888, 2112)             # 12 bit — 그래프에서 같은 폭
    assert analysis.near_band(65535, 65536) == (63743, 65535)


@pytest.mark.parametrize("bits", [8, 12, 16])
def test_near_gray_keeps_only_that_brightness(bits):
    """그 밝기의 화소는 화면에 보이던 회색 그대로, 나머지는 30% 로 — 판정은 원본 비트로 한다."""
    pytest.importorskip("cv2")
    top = (1 << bits) - 1
    img = np.random.default_rng(1).integers(0, top + 1, (60, 70)).astype(np.uint8 if bits == 8 else np.uint16)
    gray = analysis.overlay_rgb(img, analysis.display_range(bits), 0, top, analysis.SCOPE_OFF, [])[:, :, 0].copy()
    a, b = analysis.near_band(top // 3, top + 1)
    out = analysis.near_gray(img, gray, a, b)
    on = (img >= a) & (img <= b)
    assert on.any() and not on.all()
    assert out.dtype == np.uint8 and np.array_equal(out[on], gray[on])
    assert np.abs(out[~on].astype(int) - gray[~on] * analysis.NEAR_KEEP).max() <= 1
