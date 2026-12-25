"""읽기 실패(NAS 순단)는 기억하지 않는다 — 첫 읽기만 실패하게 흉내 내면 다음 호출은 바른 값을 낸다.

'파일이 원래 없음' 은 지금처럼 기억한다(속도).
"""
from __future__ import annotations

import errno
import pathlib
import shutil
from pathlib import Path

import pytest

from aoi_verification.app import coords
from aoi_verification.app.coords import camtek_ini, ini_text, kla_info, scan_start, wafer_geometry as wg

ROOT = Path(__file__).resolve().parents[2] / "dev" / "좌표 확인"
SHIFTED = ROOT / "화면시프트(T254 FS UBM)" / "Camtek_TSC-FS" / "27125631EWE7"
EXPORT = ROOT / "장비격자(ExportData)" / "Camtek_CTX" / "SQ67P01-D1"
KLA = Path(__file__).resolve().parents[2] / "docs"


@pytest.fixture(autouse=True)
def _fresh():
    coords.clear_caches()
    yield
    coords.clear_caches()


def _fail_first(monkeypatch, method: str, match, exc=None):
    """``Path.<method>`` 가 ``match`` 인 경로에서 **처음 한 번만** OSError."""
    real = getattr(pathlib.Path, method)
    left = [1]

    def fake(self, *a, **k):
        if left[0] and match(self):
            left[0] -= 1
            raise exc or OSError(errno.EIO, "순단", str(self))
        return real(self, *a, **k)
    monkeypatch.setattr(pathlib.Path, method, fake)
    return left


def _copy(src: Path, tmp_path: Path) -> Path:
    d = tmp_path / "w"
    shutil.copytree(src, d)
    return d


@pytest.mark.parametrize("name", ["Recipe.ini", "ColorImageGrabingInfo.ini", "Wafer2Table.ini", "Params_WaferInfo.ini"])
def test_camtek_numbers_recover_after_one_failed_read(tmp_path, monkeypatch, name):
    d = _copy(SHIFTED, tmp_path)
    want = camtek_ini.load_folder(d)
    assert next(iter(want.values())).col_shift == -1
    coords.clear_caches()
    left = _fail_first(monkeypatch, "read_bytes", lambda p: p.name == name)
    camtek_ini.load_folder(d)
    assert left == [0]                                 # 실패가 실제로 났다
    assert camtek_ini.load_folder(d) == want


def test_export_table_and_start_number_recover(tmp_path, monkeypatch):
    d = _copy(EXPORT, tmp_path)
    want = (wg.camtek_geometry(d), scan_start.scan_start(d))
    for name in ("ProductInfo.ini", "WaferMapRecipe.ini"):
        coords.clear_caches()
        with monkeypatch.context() as m:
            left = _fail_first(m, "read_bytes", lambda p: p.name == name)
            scan_start.scan_start(d)
            assert left == [0]
        assert (wg.camtek_geometry(d), scan_start.scan_start(d)) == want, name


@pytest.mark.parametrize("method", ["glob", "open", "read_bytes"])
def test_kla_coords_recover_after_one_failed_read(tmp_path, monkeypatch, method):
    src = next(p.parent for p in sorted(KLA.rglob("*.001")) if p.stat().st_size > 1000)
    d = _copy(src, tmp_path)
    want = (kla_info.load_folder(d), kla_info.read_header_ids(d))
    assert want[0]
    coords.clear_caches()
    left = _fail_first(monkeypatch, method, lambda p: p == d or p.parent == d)
    kla_info.read_header_ids(d)
    kla_info.load_folder(d)
    assert left == [0]
    assert (kla_info.load_folder(d), kla_info.read_header_ids(d)) == want


def test_missing_file_is_still_remembered(tmp_path):
    """원래 없는 파일은 다시 읽지 않는다 — 네트워크 경로 오류(WinError 53)는 '없음' 이 아니다."""
    calls = []

    @ini_text.cache_reads(4)
    def read(p):
        calls.append(p)
        return ini_text.read_ini_text(p)

    read(tmp_path / "none.ini")
    read(tmp_path / "none.ini")
    assert len(calls) == 1
    gone = FileNotFoundError(errno.ENOENT, "network path")
    gone.winerror = 53

    @ini_text.cache_reads(4)
    def net(p):
        calls.append(p)
        ini_text.note_read_failure(gone)

    net(1)
    net(1)
    assert len(calls) == 3
