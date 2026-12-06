"""KLA Wafer map 칸 = 검사한 die 목록(``SampleTestPlan``) 회귀 가드.

예전엔 KLA 칸을 '원 안에 네 모서리가 다 드는 die' 로 **계산**해 검사하지 않은 die 도 그렸다.
골든 출처(R3):
  - T254 00MEU018XYG1 ``.001`` — `파일` (docs/KLA 좌표 예시, 검사 목록 127 · 계산 131)
  - 계산 격자에만 있는 네 모서리 die (±3, ±4) — `유도` (지금 계산 규칙의 결과)
  - 결함 칸 = 파일의 (XINDEX, YINDEX) — `파일`
"""
from __future__ import annotations

import re
from dataclasses import replace
from pathlib import Path

import pytest

from aoi_verification.app.coords import clear_caches, kla_info
from aoi_verification.app.coords import wafer_geometry as wg
from aoi_verification.app.coords import wafer_map as wm

ROOT = Path(__file__).resolve().parents[2]
T254 = ROOT / "docs" / "KLA 좌표 예시(TB500, T254)" / "2026-08-02-23-09_4"


@pytest.fixture(autouse=True)
def _fresh():
    clear_caches()
    yield
    clear_caches()


def _drawn(frame, lo=-20, hi=20) -> set:
    return {(i, j) for i in range(lo, hi + 1) for j in range(lo, hi + 1)
            if wm._cell_drawn(frame, (i, j))}


class TestRealT254:
    def test_cells_are_the_test_plan(self):
        frame = wm.frame_for_folder(T254, "kla")
        assert frame is not None and len(frame.die_cells) == 127
        assert _drawn(frame) == set(frame.die_cells)

    def test_uninspected_corner_dies_are_gone(self):
        """계산 격자로는 131칸 — 검사 안 한 네 모서리 die 가 더 그려졌다(사용자 지적)."""
        frame = wm.frame_for_folder(T254, "kla")
        computed = _drawn(replace(frame, die_cells=None))
        assert len(computed) == 131
        assert computed - set(frame.die_cells) == {(-3, -4), (-3, 4), (3, -4), (3, 4)}
        assert set(frame.die_cells) <= computed

    def test_every_defect_lands_in_its_own_inspected_die(self):
        text = next(T254.glob("*.001")).read_text(encoding="utf-8", errors="replace")
        rows = re.findall(r"TiffFileName\s+(\S+?)\s*;\s*DefectList\s*\n\s*\d+\s+\S+\s+\S+\s+"
                          r"\S+\s+\S+\s+(-?\d+)\s+(-?\d+)", text)
        assert rows
        frame = wm.frame_for_folder(T254, "kla")
        coords = kla_info.load_folder(T254)
        for name, xi, yi in rows:
            xy = wm.to_plane(coords[Path(name).stem.lower()], T254)
            cell = wm.cell_of(frame, *xy)
            assert cell == (int(xi), int(yi))
            assert cell in frame.die_cells

    def test_no_off_die_warning(self):
        coords = kla_info.load_folder(T254)
        data = wm.build_map({T254 / f"{stem}.jpg": c for stem, c in coords.items()})
        assert data.points
        assert wm.WARN_OFF_DIE not in dict(wm.map_warnings(data))


class TestParse:
    PLAN = "SampleTestPlan 3\n  -1 0 \n  0 0 \n  1 0 ;\n"

    def test_reads_pairs(self):
        assert wg.parse_kla_test_plan(self.PLAN) == {(-1, 0), (0, 0), (1, 0)}

    @pytest.mark.parametrize("text", [
        "SampleTestPlan 4\n  -1 0 \n  0 0 \n  1 0 ;\n",      # 적힌 개수와 다름(잘림)
        "SampleTestPlan 3\n  -1 0 \n  0 0 \n  0 0 ;\n",      # 중복
        "SampleTestPlan 3\n  -1 0 \n  0 0 \n  1 ",           # ';' 전에 파일이 끝남
        "SampleTestPlan 0\n ;\n",
        "DiePitch 1 2;\n",                                   # 목록 없음
        "",
    ])
    def test_untrusted_lists_fall_back(self, text):
        assert wg.parse_kla_test_plan(text) is None

    def test_several_blocks_are_merged(self):
        text = self.PLAN + "SampleTestPlan 1\n  5 5 ;\n"
        assert wg.parse_kla_test_plan(text) == {(-1, 0), (0, 0), (1, 0), (5, 5)}

    def test_list_beyond_header_window_is_read(self, tmp_path):
        """작은 die 제품은 목록이 헤더 64 KB 를 넘는다 — 파일 전체에서 읽는다."""
        n = 9000
        pairs = "".join(f"  {i % 100} {i // 100} \n" for i in range(n))
        (tmp_path / "W1.001").write_text(
            "FileVersion 1 2;\nDiePitch 1.0e+003 1.0e+003;\nWaferID \"W1\";\n"
            f"SampleTestPlan {n}\n{pairs};\nEndOfFile;\n", encoding="utf-8")
        assert (tmp_path / "W1.001").stat().st_size > kla_info._HEAD_BYTES
        assert len(wg.kla_test_plan(tmp_path)) == n

    def test_frame_without_list_keeps_computed_grid(self, tmp_path):
        (tmp_path / "W1.001").write_text(
            "FileVersion 1 2;\nDiePitch 3.7e+004 4.4e+004;\nSampleSize 1 300;\n"
            "WaferID \"W1\";\nSampleCenterLocation 1.8e+004 0.0e+000;\nEndOfFile;\n",
            encoding="utf-8")
        frame = wm.frame_for_folder(tmp_path, "kla")
        assert frame is not None and frame.die_cells is None
