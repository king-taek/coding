"""좌표로 찾기 판정 규칙(`coords/coord_query.py`) — 순수 로직, Qt 없음.

규칙 표는 그 모듈 docstring 이 출처다.  여기 좌표는 전부 규칙을 보이려고 만든 합성값이다
(장비 화면 · 파일에서 읽은 값이 아니다)."""

from pathlib import Path

import pytest

from aoi_verification.app.coords import coord_query as cq
from aoi_verification.app.coords.models import DefectCoord

PITCH_Y = 9000.0


def cam(col, row, x, y, **kw):
    return DefectCoord(col=col, row=row, x=x, y=y, source=kw.pop("source", "camtek_ini"), **kw)


def kla(col, row, xrel, yrel):
    """KLA 사진 — `kla_info` 처럼 x=XREL, y=DiePitchY−YREL 로 바꾸고 원본을 native 에 둔다."""
    return DefectCoord(col=col, row=row, x=float(round(xrel)), y=float(round(PITCH_Y - yrel)),
                       source="kla", native_x=xrel, native_y=yrel)


# ── 규칙 표 다섯 줄 ────────────────────────────────────────────────────
def test_xy_only_matches_same_spot_in_any_die():
    q = cq.CoordQuery(x=3120, y=5410, tolerance=200)
    assert cq.distance(cam(0, 0, 3120, 5410), q) == 0
    assert cq.distance(cam(11, 7, 3180, 5490), q) == pytest.approx(100.0)
    assert cq.distance(cam(5, 5, 3120, 5611), q) is None        # 201 µm — 허용 오차 밖


def test_col_row_only_is_exact_and_ignores_xy():
    q = cq.CoordQuery(col=6, row=4)
    assert cq.distance(cam(6, 4, 10, 8000), q) == 0
    # ★ col · row 만 적었을 때는 ±1 을 허용하지 않는다 — 허용하면 die 9칸이 다 나온다.
    assert cq.distance(cam(7, 4, 10, 8000), q) is None
    assert cq.distance(cam(6, 5, 10, 8000), q) is None


def test_all_four_allows_neighbor_die_like_coord_matching():
    q = cq.CoordQuery(col=6, row=4, x=3120, y=5410, tolerance=200)
    assert cq.distance(cam(6, 4, 3120, 5410), q) == 0
    assert cq.distance(cam(7, 3, 3120, 5410), q) == 0           # 번호 ±1 (매칭 게이트와 같다)
    assert cq.distance(cam(8, 4, 3120, 5410), q) is None        # 2칸
    assert cq.distance(cam(6, 4, 3120, 5700), q) is None        # 거리 밖


def test_single_axis_is_a_line():
    assert cq.distance(cam(1, 1, 6500, 12), cq.CoordQuery(x=6510, tolerance=20)) == pytest.approx(10.0)
    assert cq.distance(cam(1, 1, 6500, 12), cq.CoordQuery(x=6530, tolerance=20)) is None
    assert cq.distance(cam(1, 1, 12, 400), cq.CoordQuery(y=390, tolerance=20)) == pytest.approx(10.0)


def test_single_index_is_a_column_or_a_row():
    assert cq.distance(cam(9, 2, 1, 1), cq.CoordQuery(col=9)) == 0
    assert cq.distance(cam(9, 2, 1, 1), cq.CoordQuery(col=8)) is None
    assert cq.distance(cam(9, 2, 1, 1), cq.CoordQuery(row=2)) == 0
    # 한쪽 번호 + x, y — 넷 다가 아니므로 번호는 정확히 같아야 한다.
    assert cq.distance(cam(9, 2, 100, 100), cq.CoordQuery(col=8, x=100, y=100)) is None


def test_empty_query():
    assert cq.CoordQuery().is_empty
    assert not cq.CoordQuery(row=0).is_empty                    # 0 은 값이다


# ── 화면 번호 ──────────────────────────────────────────────────────────
def test_col_row_compare_screen_numbers():
    """시프트 −1 레시피: 실제 die col 5 는 장비 화면에 4 로 보인다 — 사용자는 4 를 적는다."""
    c = cam(5, 3, 10, 10, col_shift=-1)
    assert cq.distance(c, cq.CoordQuery(col=4, row=3)) == 0
    assert cq.distance(c, cq.CoordQuery(col=5, row=3)) is None


# ── 입력 기준 ──────────────────────────────────────────────────────────
def test_kla_basis_uses_native_values_on_kla_photos():
    q = cq.CoordQuery(x=3120, y=3590, basis=cq.BASIS_KLA, tolerance=50)
    assert cq.distance(kla(2, 2, 3120.4, 3589.6), q) == pytest.approx(0.566, abs=1e-3)
    # 같은 사진을 Camtek 기준으로 적으면 y 가 뒤집힌 값(9000 − 3590 = 5410)이어야 맞는다.
    assert cq.distance(kla(2, 2, 3120.4, 3589.6), cq.CoordQuery(x=3120, y=5410, tolerance=50)) is not None
    assert cq.distance(kla(2, 2, 3120.4, 3589.6), cq.CoordQuery(x=3120, y=3590, tolerance=50)) is None


def test_kla_basis_flips_y_on_camtek_photos_with_folder_pitch():
    q = cq.CoordQuery(x=3120, y=3590, basis=cq.BASIS_KLA, tolerance=50)
    assert cq.distance(cam(2, 2, 3120, 5410), q, PITCH_Y) == 0
    assert cq.distance(cam(2, 2, 3120, 5410), q, None) is None  # 간격을 모르면 판정하지 않는다
    # x 만 적으면 간격이 필요 없다.
    assert cq.distance(cam(2, 2, 3120, 5410), cq.CoordQuery(x=3120, basis=cq.BASIS_KLA)) == 0


# ── search ─────────────────────────────────────────────────────────────
def _paths(*names):
    return [Path("lot") / "w1" / n for n in names]


def test_search_sorts_by_distance_and_drops_empty_slots():
    a, b, c, d = _paths("a.jpg", "b.jpg", "c.jpg", "d.jpg")
    other = Path("lot") / "w2" / "z.jpg"
    coords = {a: cam(1, 1, 3200, 5410), b: cam(2, 2, 3121, 5410), c: cam(3, 3, 3121, 5410),
              d: cam(4, 4, 100, 100), other: cam(0, 0, 0, 0)}
    res = cq.search({"w1": [a, b, c, d], "w2": [other]}, coords,
                    cq.CoordQuery(x=3120, y=5410, tolerance=200))
    assert res.hits == {"w1": [b, c, a]}                        # 가까운 순, 같으면 이름순
    assert (res.total, res.found, res.no_coord, res.no_pitch, res.cross) == (5, 3, 0, 0, 0)


def test_search_counts_photos_it_could_not_judge():
    a, b, c = _paths("a.jpg", "b.jpg", "c.jpg")
    coords = {a: None,                                           # 좌표 없음
              b: cam(0, 0, 150000.0, 150000.0, source="camtek_abs"),   # die 좌표가 아님
              c: cam(1, 1, 3120, 5410, source="camtek_live")}
    res = cq.search({"w1": [a, b, c]}, coords, cq.CoordQuery(x=3120, y=5410))
    assert res.hits == {"w1": [c]}
    assert (res.total, res.found, res.no_coord) == (3, 1, 2)


def test_search_cross_device_is_counted_and_pitch_is_required():
    a, b, k = _paths("a.jpg", "b.jpg", "k.jpg")
    coords = {a: cam(2, 2, 3120, 5410), b: cam(2, 2, 3120, 5410, source="camtek_live"),
              k: kla(2, 2, 3120.0, 3590.0)}
    q = cq.CoordQuery(x=3120, y=3590, basis=cq.BASIS_KLA, tolerance=50)
    res = cq.search({"w1": [a, b, k]}, coords, q,
                    lambda p, c: PITCH_Y if c.source == "camtek_ini" else None)
    assert res.hits == {"w1": [a, k]}
    assert res.cross == 1                                        # a — Camtek 사진을 KLA 값으로
    assert res.no_pitch == 1                                     # b — LIVE 파일명은 간격을 모른다
    # col · row 만 적으면 간격 없이도 판정한다(장비가 다르다는 것은 여전히 센다).
    res = cq.search({"w1": [a, b, k]}, coords, cq.CoordQuery(col=2, row=2, basis=cq.BASIS_KLA))
    assert res.found == 3 and res.no_pitch == 0 and res.cross == 2
    # Camtek 기준으로 KLA 사진을 보는 쪽도 '다른 장비' 다.
    res = cq.search({"w1": [k]}, coords, cq.CoordQuery(x=3120, y=5410, tolerance=50))
    assert res.found == 1 and res.cross == 1
