"""폴더 여럿을 동시에 읽어도 **값 · 순서 · 진행 · 취소는 차례로 읽은 것과 같다** (속도 개선 2026-12-22).

좌표 매칭 · 엑셀 저장은 대부분 NAS 를 기다리는 시간이다 — 사용자 PC 에서 웨이퍼 폴더를 8곳씩 읽으면
폴더당 818 → 309 ms 였다.  지키는 계약:

- 값은 한 장씩 부른 것과 똑같다(실물 LOT 넷 — Camtek INI · Conder 파일명 · KLA 정보파일).
- 한 폴더를 두 스레드가 동시에 맡지 않고, LOT 마다 첫 폴더를 먼저 읽는다(LOT 전체를 훑는 계산을 겹쳐 하지 않게).
- 사진이 많은 폴더도 50장마다 알린다(진행 막대가 멈추지 않게).  취소하면 일꾼마다 읽던 사진 한 장까지만 읽는다.
- 읽는 도중 앱을 닫아도 남은 폴더를 읽느라 프로세스가 뒤에 남지 않는다(위험 점검 2026-12-22 에서 찾음).
- 엑셀은 정보를 미리 읽어도 셀 글자가 같고, 진행 총량은 하나이며 줄지 않는다.
- 사진마다 NAS 에 '폴더인가 · 파일이 있나' 를 다시 묻지 않는다(저장이 느렸던 숨은 원인).
"""
from __future__ import annotations

import os
import random
import shutil
import subprocess
import sys
import threading
import time
from pathlib import Path

import pytest

from aoi_verification.app import coords, i18n
from aoi_verification.app.coords import geometry, height_flt, surface_flt, zone_name

ROOT = Path(__file__).resolve().parents[1] / "좌표 확인"
CAMTEK = ROOT / "화면시프트(T254 FS UBM)" / "Camtek_TSC-FS"
LOTS = [CAMTEK, ROOT / "화면시프트(T254 FS UBM)" / "Conder_FS UBM",
        ROOT / "KLA_Camtek(TB500 RDL4)" / "VPK" / "Camtek",
        ROOT / "KLA_Camtek(TB500 RDL4)" / "VPK" / "KLA"]


def _names(folder: Path) -> list[str]:
    return [ln.strip() for ln in (folder / "사진목록.txt").read_text(encoding="utf-8").splitlines()
            if ln.strip() and not ln.startswith("#")]


def _photos(lot: Path, per_folder: int = 6) -> list[Path]:
    return [f / n for f in sorted(p.parent for p in lot.rglob("사진목록.txt")) for n in _names(f)[:per_folder]]


@pytest.fixture(autouse=True)
def _fresh():
    coords.clear_caches()
    yield
    coords.clear_caches()


# ── coords.by_folder · resolve_batch ────────────────────────────────────
@pytest.mark.parametrize("lot", LOTS, ids=lambda p: f"{p.parent.name[:4]}-{p.name}")
def test_values_are_the_same_as_one_by_one(lot):
    paths = _photos(lot)
    one_by_one = {p: coords.resolve(p) for p in paths}
    assert len({p.parent for p in paths}) >= 8 and any(one_by_one.values())
    coords.clear_caches()
    got: dict = {}
    coords.by_folder(coords.resolve, paths, got.update)
    assert got == one_by_one


def test_batch_keeps_the_input_order_and_fills_the_bar():
    paths = _photos(CAMTEK)
    random.Random(0).shuffle(paths)
    n = len(paths)
    seen: list = []
    out = coords.resolve_batch(paths + paths[:3], lambda d, t: seen.append((d, t)))    # 같은 사진이 두 번 와도
    assert list(out) == paths
    done = [d for d, _t in seen]
    assert done == sorted(done) and {t for _d, t in seen} == {n} and seen[-1] == (n, n)
    assert len(seen) >= len({p.parent for p in paths})                    # 적어도 폴더마다 한 번 — 바가 계속 움직인다


def test_one_thread_per_folder_and_first_folder_of_each_lot_first():
    paths = [Path(f"/x/{lot}/{w}/{i}.jpg") for lot in "AB" for w in range(6) for i in range(3)]
    lock, order, threads = threading.Lock(), [], {}

    def fn(p: Path) -> str:
        with lock:
            order.append(p.parent)
            threads.setdefault(p.parent, set()).add(threading.get_ident())
        time.sleep(0.002)
        return p.name

    out: dict = {}
    coords.by_folder(fn, paths, out.update)
    assert out == {p: p.name for p in paths}
    assert all(len(ids) == 1 for ids in threads.values())
    assert set(order[:6]) == {Path("/x/A/0"), Path("/x/B/0")}             # 두 LOT 의 첫 폴더(3장씩)가 먼저 끝난다


def test_big_folder_reports_every_fifty_photos():
    """폴더가 끝날 때만 알리면 사진이 수천 장인 폴더에서 막대가 멈춘다 — 50장마다 넘긴다."""
    big = [Path(f"/x/A/0/{i}.jpg") for i in range(170)]
    small = [Path(f"/x/A/1/{i}.jpg") for i in range(10)]
    chunks: list = []
    coords.by_folder(lambda p: p.name, big + small, lambda got: got and chunks.append(got))      # 빈 목록 = 아직 읽는 중
    assert max(map(len, chunks)) == 50
    assert [p for c in chunks for p, _v in c if p in big] == big                   # 한 폴더 안에서는 차례대로
    assert chunks[0][0][0] == big[0] and dict(sum(chunks, [])) == {p: p.name for p in big + small}


def test_error_while_reading_is_raised_not_swallowed():
    def fn(p: Path) -> int:
        return 1 // (int(p.parent.name) - 3)

    with pytest.raises(ZeroDivisionError):
        coords.by_folder(fn, [Path(f"/x/A/{w}/0.jpg") for w in range(9)], lambda pairs: None)


def test_slow_photos_are_reported_before_the_chunk_is_full():
    """느린 NAS 에서는 50장이 차기 전에도 알린다 — [중지] 는 알릴 때 먹는다."""
    chunks: list = []
    coords.by_folder(lambda p: time.sleep(0.04), [Path(f"/x/A/0/{i}.jpg") for i in range(30)],
                     lambda got: got and chunks.append(got))
    assert len(chunks) >= 3 and sum(map(len, chunks)) == 30


def test_cancel_stops_inside_a_folder_and_does_not_wait():
    """[중지] 뒤에는 일꾼마다 읽던 사진 한 장까지만 — 예전엔 폴더의 남은 사진(많아야 50장)을 다 읽고서야 놓아줬다."""
    paths = [Path(f"/x/{lot}/0/{i}.jpg") for lot in "ABCD" for i in range(50)]
    read: list = []

    def fn(p: Path) -> None:
        read.append(p)
        time.sleep(0.05)

    class Stop(Exception):
        pass

    def done(pairs) -> None:
        raise Stop

    with pytest.raises(Stop):
        coords.by_folder(fn, paths, done)
    n = len(read)
    time.sleep(0.3)
    assert n < 60 and len(read) <= n + 4                    # 200장 중 처음 0.3초어치만 읽었고, 뒤에도 이어 읽지 않는다


def test_closing_the_app_does_not_wait_for_the_remaining_folders():
    """좌표를 읽는 도중 창을 닫으면 프로세스가 바로 끝난다 — 스레드 풀이면 줄 선 폴더를 다 읽을 때까지 남는다."""
    code = ("import sys, threading, time; sys.path.insert(0, sys.argv[1])\n"
            "from pathlib import Path\n"
            "from aoi_verification.app import coords\n"
            "paths = [Path(f'/x/A/{w}/0.jpg') for w in range(400)]\n"
            "read = lambda p: time.sleep(0.4)\n"
            "threading.Thread(target=coords.by_folder, args=(read, paths, lambda got: None), daemon=True).start()\n"
            "time.sleep(1); print(time.time(), flush=True)\n")
    root = str(Path(__file__).resolve().parents[2])
    got = subprocess.run([sys.executable, "-c", code, root], capture_output=True, text=True, timeout=60)
    assert got.returncode == 0, got.stderr
    assert time.time() - float(got.stdout) < 5                                     # 다 읽으면 20초다


def test_cancel_leaves_the_remaining_folders_unread():
    paths = [Path(f"/x/A/{w}/0.jpg") for w in range(200)]
    read: list = []

    class Stop(Exception):
        pass

    def fn(p: Path) -> None:
        read.append(p)
        if p not in paths[:2]:
            time.sleep(0.3)                    # 취소되는 동안 읽던 폴더

    def done(pairs) -> None:
        if pairs and pairs[0][0] == paths[1]:
            raise Stop

    with pytest.raises(Stop):
        coords.by_folder(fn, paths, done)
    assert len(read) <= 2 + coords._FOLDER_WORKERS


def test_stopped_match_does_not_keep_reading_behind(monkeypatch):
    """[중지] 뒤에도 옛 실행이 남은 폴더를 계속 읽었다 — 바로 다시 시작하면 NAS 를 함께 쓰고, 못 읽은 값이 새 실행의 캐시에 들어간다."""
    pytest.importorskip("PyQt6.QtCore")
    from aoi_verification.app.models.slot import ImageItem
    from aoi_verification.app.workers.coord_matcher import CoordScheduler
    read: list = []
    monkeypatch.setattr(coords, "resolve", lambda p: (read.append(p), time.sleep(0.05))[0])
    refs = [ImageItem(slot="S", side="ref", path=Path(f"/x/A/{w}/{i}.jpg")) for w in range(20) for i in range(20)]
    w = CoordScheduler([("S", refs, [])])
    t = threading.Thread(target=w.run)                      # 앱에서는 QThread 가 부른다
    t.start()
    time.sleep(1.2)
    w.stop()
    t.join(2)
    n = len(read)
    time.sleep(0.2)
    assert not t.is_alive() and 0 < n < 300 and len(read) <= n + coords._FOLDER_WORKERS


# ── 사진마다 NAS 에 다시 묻지 않는다 ────────────────────────────────────
def test_zone_folders_ask_is_dir_only_for_matching_names(tmp_path, monkeypatch):
    """예전엔 폴더 안 **모든 항목**에 is_dir 을 물었다 — 사진 400장이면 NAS 왕복 400번."""
    for i in range(30):
        (tmp_path / f"{i}.c.jpeg").touch()
    (tmp_path / "Recipe3-Zones").mkdir()
    (tmp_path / "Recipe4-Zones").touch()                    # 이름만 같은 파일은 여전히 뺀다
    asked: list = []
    real = Path.is_dir
    monkeypatch.setattr(Path, "is_dir", lambda self, *a, **k: (asked.append(self.name), real(self, *a, **k))[1])
    assert zone_name._zone_dirs(tmp_path) == [*zone_name._ZONE_SUBDIRS, "Recipe3-Zones"]
    assert sorted(asked) == ["Recipe3-Zones", "Recipe4-Zones"]


def test_measurements_ask_once_per_folder_whether_the_file_exists(monkeypatch):
    """Surface.flt · Height.flt 가 있다고 확인했으면 사진마다 다시 묻지 않는다."""
    folder = ROOT / "멀티레시피(Height)" / "GX57527979(T254 FLU-1122N AOI-16)"
    asked: list = []
    for mod in (surface_flt, height_flt):
        real = mod.has_flt
        monkeypatch.setattr(mod, "has_flt", lambda f, real=real: (asked.append(f), real(f))[1])
    got = [geometry.resolve(folder / n).status for n in _names(folder)]
    assert got.count("ok") > 100 and len(asked) == 2                              # Surface.flt 한 번 · Height.flt 한 번


def test_measurement_file_written_later_is_noticed(tmp_path):
    """장비가 스캔을 마치며 나중에 쓴 결과 파일을 알아본다 — '없다' 는 기억하지 않는다."""
    src = ROOT / "멀티레시피(Height)" / "GX57527979(T254 FLU-1122N AOI-16)"
    folder = tmp_path / "W"
    shutil.copytree(src, folder, ignore=shutil.ignore_patterns("*.flt"))
    photos = _names(src)
    assert {geometry.resolve(folder / n).status for n in photos} == {"no_flt"}
    for name in ("Surface.flt", "Height.flt"):
        shutil.copy(src / name, folder / name)
    later = [geometry.resolve(folder / n) for n in photos]
    assert later == [geometry.resolve(src / n) for n in photos]
    assert [g.status for g in later].count("ok") > 100


def test_new_run_asks_again_whether_the_measurement_file_exists(tmp_path):
    """'있다' 는 한 번의 검증 동안만 기억한다 — 그 사이 사라졌으면 예전처럼 '미지원 자재' 로 적는다."""
    src = ROOT / "멀티레시피(Height)" / "GX57527979(T254 FLU-1122N AOI-16)"
    folder = tmp_path / "W"
    shutil.copytree(src, folder)
    photos = _names(src)
    assert "ok" in {geometry.resolve(folder / n).status for n in photos}
    for name in ("Surface.flt", "Height.flt"):
        (folder / name).unlink()
    coords.clear_caches()
    assert {geometry.resolve(folder / n).status for n in photos} == {"no_flt"}


# ── 엑셀 저장 ────────────────────────────────────────────────────────────
pytest.importorskip("PyQt6.QtWidgets")
pytest.importorskip("openpyxl")
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from aoi_verification.app.models.result import FinalResult, MatchResult, MissEntry  # noqa: E402
from aoi_verification.app.utils import paths as app_paths                           # noqa: E402
from aoi_verification.app.workers import exporter as ex                             # noqa: E402


def _result(tmp_path: Path) -> FinalResult:
    """실물 웨이퍼 폴더 3곳(INI 만)을 기준 · 검증 두 벌로 — 웨이퍼마다 매치 1 · 매치 없음 1."""
    from PIL import Image
    matches, missed = [], []
    for w in sorted(p.parent for p in CAMTEK.rglob("사진목록.txt"))[:3]:
        a, b = _names(w)[:2]
        for side in ("ref", "val"):
            shutil.copytree(w, tmp_path / side / w.name)
            for n in (a, b):
                Image.new("RGB", (60, 40), (40, 90, 60)).save(tmp_path / side / w.name / n)
        matches.append(MatchResult(slot=w.name, ref_path=tmp_path / "ref" / w.name / a,
                                   val_path=tmp_path / "val" / w.name / a, score=0.9))
        missed.append(MissEntry(slot=w.name, side="ref", path=tmp_path / "ref" / w.name / b, note=""))
    return FinalResult(mode="single", ref_machine="17", val_machine="23", matches=matches, unmatched_refs=missed)


def _export(res: FinalResult, dst: Path):
    e = ex.ExcelExporter(res, dst_path=dst, template_path=app_paths.template_path())
    seen: list = []
    e.signals.progress.connect(lambda d, t, m: seen.append((d, t, m)))
    e.run()
    return e, seen


def _cells(dst: Path) -> dict:
    from openpyxl import load_workbook
    return {(ws.title, c.coordinate): str(c.value)
            for ws in load_workbook(dst, rich_text=True) for row in ws.iter_rows() for c in row
            if c.value is not None}


def test_excel_text_is_the_same_as_reading_row_by_row(isolated_cache, tmp_path, monkeypatch):
    res = _result(tmp_path)
    (tmp_path / "a").mkdir()
    (tmp_path / "b").mkdir()
    _e, seen = _export(res, tmp_path / "a" / "out.xlsx")
    coords.clear_caches()
    monkeypatch.setattr(ex.ExcelExporter, "_info_paths", lambda self: [])        # 예전처럼 행을 채우며 읽기
    _export(res, tmp_path / "b" / "out.xlsx")
    ahead = _cells(tmp_path / "a" / "out.xlsx")
    assert ahead == _cells(tmp_path / "b" / "out.xlsx")
    colrow = i18n.KO.DEFECT_COLROW_FMT.split("{")[0]
    assert sum(colrow in t for t in ahead.values()) >= 9                          # 사진 9장의 좌표 줄이 실제로 들어 있다

    bar = [(d, t) for d, t, m in seen if m != i18n.KO.EXPORT_WRITING]
    done = [d for d, _t in bar]
    assert len({t for _d, t in bar}) == 1 and done == sorted(done) and done[-1] == bar[0][1]
    info = [d for d, _t, m in seen if m == i18n.KO.EXPORT_INFO_PHASE]
    assert len(info) >= 6 and info[-1] == 9                                       # 폴더 6곳 · 사진 9장


def test_one_folder_is_not_read_ahead(tmp_path):
    res = FinalResult(mode="single", ref_machine="1", val_machine="2",
                      matches=[MatchResult(slot="S", ref_path=tmp_path / "a.jpg", val_path=tmp_path / "b.jpg", score=1.0)],
                      unmatched_refs=[])
    assert ex.ExcelExporter(res, dst_path=tmp_path / "o.xlsx", template_path=None)._info_paths() == []


def test_cancel_while_reading_ahead_writes_nothing(isolated_cache, tmp_path, monkeypatch):
    from aoi_verification.app.coords import single_info
    res = _result(tmp_path)
    e = ex.ExcelExporter(res, dst_path=tmp_path / "out.xlsx", template_path=app_paths.template_path())
    real, read = single_info.defect_lines, []
    monkeypatch.setattr(single_info, "defect_lines", lambda p: (read.append(p), real(p))[1])
    ended: list = []
    e.signals.done.connect(ended.append)
    e.signals.failed.connect(ended.append)
    e.signals.progress.connect(lambda d, t, m: e.stop())                          # 첫 폴더가 끝나자마자 [취소]
    e.run()
    assert not ended and not (tmp_path / "out.xlsx").exists()
    assert len({p.parent for p in read}) <= 2                                     # 두 LOT 의 첫 폴더까지만
