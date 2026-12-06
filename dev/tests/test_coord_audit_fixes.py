"""좌표 점검(2026-12-05)에서 '규칙과 다르게 동작' 으로 확인된 버그들의 회귀 가드.

A1 DieLut 합집합 row +1 · A4/L6 읽기 실패 캐시 · L8 근거 칸 세기 · L9 이름이 줄어든 슬롯 · B3 보정 미정 경고.
(B4 는 test_coord_calibration.py, A9 는 test_scan_start.py 에 있다.)
출처(R3): A1 은 저장소 실물 폴더 사본(`파일`), 나머지는 `합성`.
"""
from __future__ import annotations

import shutil
from pathlib import Path
from types import SimpleNamespace

import pytest

from aoi_verification.app.coords import camtek_ini, camtek_live, clear_caches, wafer_txt
from aoi_verification.app.coords import wafer_geometry as wg

ROOT = Path(__file__).resolve().parents[2]
EWF5 = ROOT / "dev" / "좌표 확인" / "다중레시피(이름표 차이)" / "E5025794EWF5(KENDALL PI6 AOI-15)"
VPK = ROOT / "dev" / "좌표 확인" / "KLA_Camtek(TB500 RDL4)" / "VPK" / "Camtek" / "31266529EWF6"


@pytest.fixture(autouse=True)
def _fresh():
    clear_caches()
    yield
    clear_caches()


# ── A1 ─────────────────────────────────────────────────────────────────────
def test_dielut_is_trusted_when_the_label_shift_is_read():
    g = wg.camtek_geometry(EWF5)
    assert wg.DIELUT_SOURCE_TAG in g.source and g.row_total == 6


def test_dielut_is_not_trusted_when_the_label_shift_cannot_be_read(tmp_path):
    """이름표 파일이 없으면 레시피 2 칸이 옮겨진 채 합쳐져 row 가 1 컸다(24/24장) — 이제 DieLut 를 버리고 ⚠."""
    d = tmp_path / "w"
    shutil.copytree(EWF5, d)
    (d / "Recipe2-ProductInfo.ini").unlink()
    g = wg.camtek_geometry(d)
    assert wg.DIELUT_SOURCE_TAG not in g.source
    coords = camtek_ini.load_folder(d)
    assert coords and all(c.number_warn for c in coords.values())


# ── A4 ─────────────────────────────────────────────────────────────────────
def test_ini_read_failure_is_not_cached(tmp_path, monkeypatch):
    d = tmp_path / "w"
    shutil.copytree(VPK, d)
    real = camtek_ini.read_ini_text
    calls = []

    def flaky(p):
        calls.append(p)
        return None if len(calls) == 1 else real(p)
    monkeypatch.setattr(camtek_ini, "read_ini_text", flaky)
    assert camtek_ini.load_folder(d) == {}              # 순단 — 이번엔 비운다
    assert camtek_ini.load_folder(d)                     # clear_caches 없이 다시 읽는다


# ── LOT 맵 시프트(합성) ────────────────────────────────────────────────────
def _map(lot: Path, name: str, bad, cols: int = 9) -> None:
    row = " ".join("009" if c in bad else "000" for c in range(cols))
    (lot / f"{name}.txt").write_text(
        f"WAFER:{name}\nFNLOC:180\nROWCT:1\nCOLCT:{cols}\nBCEQU:000\nRowData:{row}\n", encoding="utf-8")


def _photos(slot: Path, cols, wafer="W1") -> None:
    slot.mkdir(parents=True, exist_ok=True)
    for i, c in enumerate(cols):
        (slot / f"R_DEV_REC_LOT_{wafer}_{c}_0_Foreign_{10.0 + i}_5.0.jpg").touch()


def _shifted_lot(tmp_path: Path) -> Path:
    """불량 칸 1·4·7, 사진은 2·5·8 — 파일명이 맵보다 col +1(시프트 (1, 0))."""
    lot = tmp_path / "LOT"
    lot.mkdir()
    _map(lot, "W1", {1, 4, 7})
    _photos(lot / "W1", (2, 5, 8))
    return lot


def test_shifted_lot_is_confirmed(tmp_path):
    lot = _shifted_lot(tmp_path)
    assert camtek_live.lot_display_shift(lot) == (1, 0)
    assert camtek_live.lot_shift_confirmed(lot)


# ── L6 ─────────────────────────────────────────────────────────────────────
def test_lot_map_read_failure_is_not_cached(tmp_path, monkeypatch):
    lot = _shifted_lot(tmp_path)
    real = wafer_txt.load_strict
    calls = []

    def flaky(slot):
        calls.append(slot)
        if len(calls) == 1:
            raise OSError("NAS 순단(합성)")
        return real(slot)
    monkeypatch.setattr(wafer_txt, "load_strict", flaky)
    assert camtek_live.lot_display_shift(lot) == (0, 0)          # 이번엔 정하지 못함
    assert not camtek_live.lot_shift_confirmed(lot) or len(calls) > 1
    assert camtek_live.lot_display_shift(lot) == (1, 0)          # clear_caches 없이 다시 본다


def test_wafer_map_read_failure_is_not_cached(tmp_path, monkeypatch):
    lot = _shifted_lot(tmp_path)
    real = Path.read_bytes
    calls = []

    def flaky(self):
        if self.suffix == ".txt":
            calls.append(self)
            if len(calls) == 1:
                raise OSError("NAS 순단(합성)")
        return real(self)
    monkeypatch.setattr(Path, "read_bytes", flaky)
    assert wafer_txt.load(lot / "W1") is None
    assert wafer_txt.load(lot / "W1") is not None


# ── L8 ─────────────────────────────────────────────────────────────────────
def test_same_physical_cell_on_three_wafers_is_one_piece_of_evidence(tmp_path):
    """세 웨이퍼가 같은 칸 하나만 맞히면 근거는 칸 1개다 — 예전엔 (웨이퍼, 칸) 으로 세어 3개로 확정했다."""
    lot = tmp_path / "LOT"
    lot.mkdir()
    for w in ("W1", "W2", "W3"):
        _map(lot, w, {4})
        _photos(lot / w, (5,), wafer=w)
    assert camtek_live.lot_display_shift(lot) == (0, 0)
    assert not camtek_live.lot_shift_confirmed(lot)


# ── L9 ─────────────────────────────────────────────────────────────────────
def test_slot_whose_map_is_found_by_a_shorter_name_votes(tmp_path):
    """폴더 ``00NUR031XY`` ↔ 맵 ``00NUR031XYE5.txt`` — 맵은 그리기에 쓰이는데 시프트 투표에서는 빠졌었다."""
    lot = tmp_path / "LOT"
    lot.mkdir()
    _map(lot, "00NUR031XYE5", {1, 4, 7})
    _map(lot, "00NUR043XYC7", set())                             # LOT 맵이 2장 이상이어야 이름 겹침을 쓴다
    _photos(lot / "00NUR031XY", (2, 5, 8), wafer="00NUR031XY")
    assert wafer_txt.load(lot / "00NUR031XY").path.name == "00NUR031XYE5.txt"
    assert camtek_live.lot_display_shift(lot) == (1, 0)
    assert camtek_live.lot_shift_confirmed(lot)


# ── B3 ─────────────────────────────────────────────────────────────────────
def test_matching_without_calibration_is_announced(monkeypatch):
    """KLA↔Camtek 보정값을 못 정하면 화면 경고 — 예전엔 로그 한 줄뿐이었다."""
    mw = pytest.importorskip("aoi_verification.app.ui.main_window")
    shown, started = [], []
    monkeypatch.setattr(mw.sheets, "warn", lambda _p, title, text, *a, **k: shown.append((title, text)))
    worker = object()
    fake = SimpleNamespace(
        _calib_worker=worker, sender=lambda: worker, _input=SimpleNamespace(coord_tolerance=200.0),
        _scan=object(), _loading=SimpleNamespace(hide_overlay=lambda: None),
        _start_stage2=lambda: started.append(True))
    fake._warn_calibration_undecided = lambda why: mw.MainWindow._warn_calibration_undecided(fake, why)
    mw.MainWindow._on_calib_ready(fake, ([], None))
    assert len(shown) == 1 and "보정" in shown[0][0] and "200" in shown[0][1]
    assert started == [True]                                     # 막지 않고 매칭으로 간다
