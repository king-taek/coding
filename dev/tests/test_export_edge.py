"""번호표 상자가 웨이퍼 원보다 **딱 1칸** 넓은 실물 — 번호표를 쓰되 ⚠ 를 남긴다(사용자 결정 2026-12-06 '권장안대로').

출처(R3): ``dev/좌표 확인/번호표 1칸(QORVO·GA285)`` — 드라이브 점검 2차에서 모은 그 폴더 글자 파일 그대로(`파일`).
앱이 쓰던 값 (3, 324) · (3, 304) 는 그 PC 의 앱이 낸 값(`관측`) — die 맵 본체가 수집에 없어 여기서는 재현하지 못한다.
경쟁 가설(R1): '상자는 여유를 둔 다른 격자' — 음수 번호(작은 die 맵 기준 Defect 23 중 14)와 맞지 않지만
장비 화면 대조가 0 이라 구분 미완 → 신뢰 목록 밖(``table_edge`` 경고).  골든 기대값은 번호표 그 자체(`파일`)다.
"""
from __future__ import annotations

import shutil
from pathlib import Path

import pytest

from aoi_verification.app.coords import camtek_ini, clear_caches
from aoi_verification.app.coords import wafer_geometry as wg
from aoi_verification.app.coords.models import NUMBER_WARN_TABLE_EDGE

ROOT = Path(__file__).resolve().parents[2]
SAMP = ROOT / "dev" / "좌표 확인" / "번호표 1칸(QORVO·GA285)"
CASES = [("ST68C01-E3", (1, 327)), ("GCGWA01-E3", (2, 307)), ("K636426-01H0", (2, 163))]


@pytest.fixture(autouse=True)
def _fresh():
    clear_caches()
    yield
    clear_caches()


@pytest.mark.parametrize("name,origin", CASES)
def test_edge_table_is_used_but_still_warned(name, origin):
    g = wg.camtek_geometry(SAMP / name)
    assert (g.col_origin, g.row_total) == origin                 # = [ExportData] (cMin, rMax)
    assert wg.EXPORT_EDGE_SOURCE_TAG in g.source and not wg.is_trusted_source(g.source)
    coords = camtek_ini.load_folder(SAMP / name)
    assert coords and all(c.number_warn == NUMBER_WARN_TABLE_EDGE for c in coords.values())
    assert all(c.col >= 0 and c.row >= 0 for c in coords.values())   # 음수 번호 0


@pytest.mark.parametrize("name,_origin", CASES)
def test_strict_rule_is_unchanged(name, _origin):
    """원 안 조건(번호표 0순위)은 그대로 — 1칸 여유는 별도 단계(⚠)로만 받는다."""
    d = SAMP / name
    g = wg.camtek_geometry(d)
    dia = wg._read_diameter(d)
    cx, cy = wg._wafer_center(d)
    assert wg._export_origins(d, g.pitch_x, g.pitch_y, dia, cx, cy) is None


def test_two_cells_over_is_still_rejected(tmp_path):
    """2칸 이상 넘치면 다른 격자일 수 있어 지금처럼 쓰지 않는다(수집 834 · 드라이브에서 관측 0, 여기는 합성)."""
    d = shutil.copytree(SAMP / "ST68C01-E3", tmp_path / "ST68C01-E3")
    p = d / "ProductInfo.ini"
    text = p.read_text(encoding="utf-8", errors="replace")
    assert "cMax=327" in text
    p.write_text(text.replace("cMax=327", "cMax=328"), encoding="utf-8")
    g = wg.camtek_geometry(d)
    assert wg.EXPORT_EDGE_SOURCE_TAG not in g.source


def test_edge_warning_has_its_own_text():
    from aoi_verification.app import i18n
    from aoi_verification.app.coords import single_info
    assert single_info._NUMBER_WARN_TEXT[NUMBER_WARN_TABLE_EDGE] == "DEFECT_NUMBER_WARN_TABLE_EDGE"
    assert "1칸" in i18n.KO.DEFECT_NUMBER_WARN_TABLE_EDGE
