"""고르는 동안 좌표를 먼저 읽어도 매칭이 쓰는 값은 같다 · 못 읽으면 모두 버린다 (`workers/coord_prefetch`)."""
from __future__ import annotations

import errno
import io
import os
import pathlib
import shutil
from pathlib import Path

import pytest

from aoi_verification.app import coords
from aoi_verification.app.coords import kla_info, scan_start
from aoi_verification.app.workers.coord_prefetch import CoordPrefetch

ROOT = Path(__file__).resolve().parents[2]


def _names(folder: Path) -> list[Path]:
    """실측 폴더의 사진 경로 — 사진은 지우고 이름만 남겼다(CLAUDE.md 사진 파일 정책)."""
    lines = (folder / "사진목록.txt").read_text(encoding="utf-8").splitlines()
    return [folder / ln.strip() for ln in lines if ln.strip() and not ln.startswith("#")]


FOLDERS = sorted(p.parent for base in (ROOT / "dev" / "좌표 확인", ROOT / "docs") for p in base.rglob("사진목록.txt"))
CAMTEK = ROOT / "dev" / "좌표 확인" / "화면시프트(T254 FS UBM)" / "Camtek_TSC-FS"


@pytest.fixture(autouse=True)
def _fresh():
    coords.clear_caches()
    yield
    coords.clear_caches()


def _prefetch(paths) -> CoordPrefetch:
    p = CoordPrefetch(paths)
    p.start()
    p._thread.join(60)
    assert not p._thread.is_alive()
    return p


def _count_reads(monkeypatch) -> list:
    """파일을 여는 모든 길(``open`` · ``Path.open`` · ``read_bytes``)을 센다."""
    seen: list = []
    real = io.open

    def fake(file, *a, **k):
        seen.append(str(file))
        return real(file, *a, **k)
    monkeypatch.setattr(io, "open", fake)
    monkeypatch.setattr("builtins.open", fake)
    return seen


def test_every_real_folder_gives_the_same_coords_after_reading_ahead():
    """받은 자료 전부 — 미리 읽은 뒤의 좌표 · KLA 확인 · 번호 출발점이 지금 결과와 한 값도 다르지 않다."""
    paths = [p for f in FOLDERS for p in _names(f)]
    assert len(FOLDERS) > 150 and len(paths) > 2000

    def answers():
        return (coords.resolve_batch(paths), [kla_info.read_wafer_id(f) for f in FOLDERS],
                [scan_start.scan_start(f) for f in FOLDERS])
    want = answers()
    coords.clear_caches()
    _prefetch(paths)
    assert answers() == want


def test_matching_opens_no_file_after_reading_ahead(monkeypatch):
    paths = [p for f in sorted(CAMTEK.iterdir()) if f.is_dir() for p in _names(f)]
    _prefetch(paths)
    seen = _count_reads(monkeypatch)
    assert sum(c is not None for c in coords.resolve_batch(paths).values()) > 500
    assert seen == []


def test_one_failed_read_throws_everything_away(tmp_path, monkeypatch):
    """서버가 한 번 끊기면 — 그때까지 읽은 것도 버리고, 매칭은 처음부터 읽어 바른 값을 낸다."""
    src = sorted(f for f in CAMTEK.iterdir() if f.is_dir())[:3]
    folders = [Path(shutil.copytree(f, tmp_path / f.name)) for f in src]
    paths = [p for f in folders for p in _names(f)]
    want = coords.resolve_batch(paths)
    coords.clear_caches()
    real, left = pathlib.Path.read_bytes, [1]

    def flaky(self):
        if left[0] and self.parent == folders[1] and self.name == "ProductInfo.ini":
            left[0] = 0
            raise OSError(errno.EIO, "순단", str(self))
        return real(self)
    monkeypatch.setattr(pathlib.Path, "read_bytes", flaky)
    _prefetch(paths)
    assert left == [0]                       # 실패가 실제로 났다
    seen = _count_reads(monkeypatch)
    assert coords.resolve_batch(paths) == want
    assert any(str(folders[0]) in s for s in seen)      # 먼저 잘 읽은 폴더도 다시 읽었다


def test_stop_reads_no_further_folder(monkeypatch):
    folders = [f for f in sorted(CAMTEK.iterdir()) if f.is_dir()]
    p = CoordPrefetch([x for f in folders for x in _names(f)])
    seen: list = []
    real = coords.resolve

    def spy(path):
        seen.append(path.parent)
        p.stop()                             # 첫 폴더를 읽는 중에 [선택 종료]
        return real(path)
    monkeypatch.setattr(coords, "resolve", spy)
    p.start()
    p._thread.join(30)
    assert set(seen) == {folders[0]}


# ── 화면에 이어진 자리 ─────────────────────────────────────────────────────
@pytest.fixture
def _mw():
    pytest.importorskip("PyQt6.QtWidgets")
    from aoi_verification.app.ui import main_window
    return main_window


class _Win:
    """`_start_coord_prefetch` 가 보는 것만 가진 대역."""
    _coord_prefetch = None

    def __init__(self, mw, engine="", extract=False):
        from types import SimpleNamespace as NS
        slot = NS(ref_images=[NS(path=Path("r/a.jpg"))], val_images=[NS(path=Path("v/b.jpg"))])
        self._input = NS(engine_mode=engine or mw.EngineMode.COORDINATE)
        self._scan = NS(common_slot_names=["S1"], slots={"S1": slot})
        self._is_extract = lambda: extract


@pytest.mark.parametrize("engine, extract, starts", [
    ("", False, True), ("", True, False), ("efficiency", False, False)])
def test_only_coordinate_matching_reads_ahead(_mw, monkeypatch, engine, extract, starts):
    made: list = []

    class _Fake:
        def __init__(self, paths):
            made.append(list(paths))

        def start(self):
            made.append("start")
    monkeypatch.setattr("aoi_verification.app.workers.coord_prefetch.CoordPrefetch", _Fake)
    if engine:
        engine = getattr(_mw.EngineMode, "EFFICIENCY", engine)
    win = _Win(_mw, engine, extract)
    _mw.MainWindow._start_coord_prefetch(win)
    assert made == ([[Path("r/a.jpg"), Path("v/b.jpg")], "start"] if starts else [])


def test_selection_done_stops_reading_ahead_before_matching_starts(_mw):
    """[선택 종료] · 새 검증 · 앱 닫기 — 미리 읽기를 멈춘다(같은 폴더를 둘이 읽지 않게)."""
    order: list = []

    class _Pre:
        def stop(self):
            order.append("stop")
    win = _Win(_mw)
    win._coord_prefetch = _Pre()
    win._start_notch_auto = lambda: order.append("notch") or True
    win._stop_coord_prefetch = lambda: _mw.MainWindow._stop_coord_prefetch(win)
    _mw.MainWindow._calibrate_then(win, [], {})
    assert order == ["stop", "notch"] and win._coord_prefetch is None
    _mw.MainWindow._stop_coord_prefetch(win)          # 없으면 아무 일도 없다
