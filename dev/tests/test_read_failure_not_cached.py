"""읽기 실패(NAS 순단)는 기억하지 않는다 — 첫 읽기만 실패하게 흉내 내면 다음 호출은 바른 값을 낸다.

'파일이 원래 없음' 은 지금처럼 기억한다(속도).
"""
from __future__ import annotations

import errno
import os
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
    """``Path.<method>``(목록 읽기 ``scandir`` 는 ``os.scandir``)가 ``match`` 인 경로에서 **처음 한 번만** OSError."""
    owner = os if method == "scandir" else pathlib.Path
    real = getattr(owner, method)
    left = [1]

    def fake(self, *a, **k):
        if left[0] and match(Path(self)):
            left[0] -= 1
            raise exc or OSError(errno.EIO, "순단", str(self))
        return real(self, *a, **k)
    monkeypatch.setattr(owner, method, fake)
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


@pytest.mark.parametrize("method", ["scandir", "open", "read_bytes"])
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


def test_a_file_that_never_opens_is_not_reread_for_every_photo(tmp_path, monkeypatch):
    """늘 못 읽는 파일(권한 없음)이 있어도 사진마다 폴더를 다시 계산하지 않는다 — 5,000장에 1분 걸렸다."""
    d = _copy(SHIFTED, tmp_path)
    photos = [d / f"{stem}.jpeg" for stem in camtek_ini.load_folder(d)] * 100
    assert len(photos) >= 200
    coords.clear_caches()
    real, reads = pathlib.Path.read_bytes, []

    def fake(self):
        reads.append(self)
        if self.name == "Recipe.ini":
            raise PermissionError(errno.EACCES, "잠김", str(self))
        return real(self)
    monkeypatch.setattr(pathlib.Path, "read_bytes", fake)
    got = coords.resolve_batch(photos)
    assert all(c is not None for c in got.values())
    assert len(reads) < 60, f"사진 {len(photos)}장에 파일을 {len(reads)}번 읽었다"


def test_existence_check_during_an_outage_is_not_remembered(tmp_path, monkeypatch):
    """끊긴 순간의 '없음'(WinError 53)도 기억하지 않는다 — ``exists()`` 는 조용히 False 를 준다."""
    d = _copy(SHIFTED, tmp_path)
    want = camtek_ini.load_folder(d)
    coords.clear_caches()
    real = ini_text.os.stat

    def gone(p, *a, **k):
        if str(p).startswith(str(d)):
            e = FileNotFoundError(errno.ENOENT, "network path", str(p))
            e.winerror = 53
            raise e
        return real(p, *a, **k)
    with monkeypatch.context() as m:
        m.setattr(ini_text.os, "stat", gone)
        assert camtek_ini.load_folder(d) == {}
    assert camtek_ini.load_folder(d) == want


def test_every_parser_cache_follows_the_same_rule():
    """폴더 파일을 읽는 캐시는 ``cache_reads`` 하나만 쓴다.  예외는 까닭을 적은 것뿐이다."""
    import re
    app = Path(ini_text.__file__).resolve().parents[1]
    allowed = {
        "ini_text.py": "본체",
        "scan_image.py": "사진 한 장이 깨졌다고 폴더의 Scan 수천 장을 다시 열지 않게",
        "camtek_ini.py": "읽기 실패는 예외로 올린다", "wafer_geometry.py": "읽기 실패는 예외로 올린다",
        "camtek_live.py": "읽기 실패는 예외로 올린다", "wafer_map.py": "파일을 읽지 않는 계산",
    }
    bad = [f"{p.name}:{i}" for d in ("coords", "threshold", "models") for p in sorted((app / d).glob("*.py"))
           if p.name not in allowed
           for i, ln in enumerate(p.read_text(encoding="utf-8").splitlines(), 1)
           if re.match(r"\s*@(functools\.)?(lru_cache|cache)\b", ln)]
    assert bad == []
