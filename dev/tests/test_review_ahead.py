"""매치 검토를 하시는 동안 뒤에서 준비 — 준비한 엑셀과 그렇지 않은 엑셀이 같다 · 조금이라도 의심되면 버린다
(현택님 코멘트 "이거는 버그가 있을 수 있겠는데", `workers/review_ahead`, 2026-12-31)."""
from __future__ import annotations

import errno
import os
import random
import time
import zipfile
from pathlib import Path

import pytest

np = pytest.importorskip("numpy")
Image = pytest.importorskip("PIL.Image")
pytest.importorskip("openpyxl")
pytest.importorskip("PyQt6.QtCore")

from aoi_verification.app import coords  # noqa: E402
from aoi_verification.app.coords import scan_image as si  # noqa: E402
from aoi_verification.app.models.result import FinalResult, MatchResult, MissEntry  # noqa: E402
from aoi_verification.app.workers import exporter as ex  # noqa: E402
from aoi_verification.app.workers.review_ahead import ReviewAhead  # noqa: E402

N = 4


@pytest.fixture(autouse=True)
def _fresh():
    coords.clear_caches()
    yield
    coords.clear_caches()


def wafer(folder: Path, seed: int, *, scans: bool = True) -> list[Path]:
    """합성 Camtek 웨이퍼 — Color 사진 N장과(있으면) 그 자리를 담은 Scan."""
    folder.mkdir(parents=True)
    rng = random.Random(seed)
    (folder / "ProductInfo.ini").write_text(
        "[Geometric]\nDiameter=300000\nCenter_X=150000\nCenter_Y=150000\nXDieIndex=10000\nYDieIndex=10000\n"
        "[General]\nDieStep_X=10000\nDieStep_Y=10000\n", encoding="utf-8")
    (folder / "Params_WaferInfo.ini").write_text("[Info]\nRefPixelSizeX=1.0\nRefPixelSizeY=1.0\n", encoding="utf-8")
    out, ini, rows = [], [], ["Version=1"]
    for i in range(N):
        x, y = rng.uniform(60000, 240000), rng.uniform(60000, 240000)
        p = folder / f"{int(x)}.{int(y)}.c.{i}.1.jpeg"
        Image.fromarray(np.random.default_rng(seed * 10 + i).integers(0, 256, (60, 80, 3), dtype=np.uint8)).save(p)
        ini.append(f"[{p.name}]\nX={x}\nY={y}\nCol={int(x // 10000)}\nRow={int(y // 10000)}\nRecipeNumber=1\nType=0\n")
        out.append(p)
        if scans:
            for k, dx in enumerate((10, 60)):               # 후보 둘 — 가까운 것이 먼저다
                name = f"{int(x)}.{int(y) + k}.t.1.jpeg"
                Image.fromarray(np.random.default_rng(seed * 100 + i * 2 + k).integers(
                    0, 256, (700, 700), dtype=np.uint8)).save(folder / name)
                rows.append(f"{name},{x + dx},{y}")
    (folder / "ColorImageGrabingInfo.ini").write_text("".join(ini), encoding="utf-8")
    if scans:
        (folder / si.SCAN_LIST_NAME).write_text("\n".join(rows) + "\n", encoding="utf-8")
    return out


@pytest.fixture
def run(tmp_path):
    ref, val = wafer(tmp_path / "ref" / "W1", 1), wafer(tmp_path / "val" / "W1", 2)
    plain = wafer(tmp_path / "ref" / "W2", 3, scans=False)
    result = FinalResult(
        mode="single", ref_machine="AOI-22", val_machine="AOI-5", ref_root=str(tmp_path / "ref"),
        val_root=str(tmp_path / "val"),
        matches=[MatchResult(slot="W1", ref_path=r, val_path=v, score=0.9) for r, v in zip(ref[:2], val[:2])],
        unmatched_refs=[MissEntry(slot="W1", path=p, side="ref") for p in ref[2:]]
        + [MissEntry(slot="W2", path=p, side="ref") for p in plain])
    return result, [*ref, *val[:2], *plain]


def ready(photos, **kw) -> ReviewAhead:
    a = ReviewAhead(photos, **kw)
    a.start()
    for t in (a._reader, a._scorer):
        t.join(30)
        assert not t.is_alive()
    return a


def save(result, dst: Path, ahead=None) -> dict:
    dst.mkdir()
    dst = dst / "결과.xlsx"                                          # 시트 이름이 파일 이름을 따라간다
    ex.ExcelExporter(result, dst, ahead=ahead)._do_export()
    with zipfile.ZipFile(dst) as z:
        return {n: z.read(n) for n in z.namelist() if n != "docProps/core.xml"}


def test_the_prepared_excel_is_byte_for_byte_the_same(run, tmp_path, monkeypatch):
    result, photos = run
    want = save(result, tmp_path / "a")
    assert sum(n.startswith("xl/media/") for n in want) > N          # Scan 조각이 실제로 들어 있다
    coords.clear_caches()
    ahead = ready(photos)
    assert len(ahead._crops) == N + 2
    monkeypatch.setattr(ex, "scan_crop", lambda p: pytest.fail(f"다시 읽었다: {p}"))
    assert save(result, tmp_path / "b", ahead) == want
    assert save(result, tmp_path / "c", ahead) == want          # 다시 저장


def test_photos_without_a_scan_are_looked_at_again(run, tmp_path):
    """'없음' 은 들고 있지 않는다 — 검토하시는 동안 Scan 이 마저 복사됐을 수 있다."""
    result, photos = run
    lst = photos[0].parent / si.SCAN_LIST_NAME
    text = lst.read_text(encoding="utf-8")
    lst.write_text("Version=1\n", encoding="utf-8")
    ahead = ready(photos)
    assert not any(k.startswith(str(photos[0].parent)) for k in ahead._crops)
    lst.write_text(text, encoding="utf-8")
    coords.clear_caches()
    want = save(result, tmp_path / "a")
    assert save(result, tmp_path / "b", ahead) == want


@pytest.mark.parametrize("change", ["정보파일", "사진 늘어남", "폴더 없음"])
def test_changed_folder_throws_everything_away(run, tmp_path, change):
    result, photos = run
    ahead = ready(photos)
    folder = photos[-1].parent                                        # Scan 이 없는 폴더만 바뀌어도 전부 버린다
    if change == "정보파일":
        (folder / "Params_WaferInfo.ini").write_text("[Info]\nRefPixelSizeX=2.0\nRefPixelSizeY=2.0\n", encoding="utf-8")
    elif change == "사진 늘어남":
        time.sleep(0.02)
        (folder / "1.2.t.1.jpeg").write_bytes(b"x")
    else:
        os.rename(folder, tmp_path / "옮김")
    assert ahead.finish() == {} and ahead.finish() == {}


@pytest.mark.parametrize("where", ["첫 폴더", "읽는 중"])
def test_one_failed_read_throws_everything_away(run, tmp_path, monkeypatch, where):
    """서버가 끊긴 순간에 읽은 것은 하나도 엑셀로 가지 않는다."""
    result, photos = run
    want = save(result, tmp_path / "a")
    coords.clear_caches()
    real = Path.read_bytes
    bad = photos[0].parent if where == "첫 폴더" else photos[N].parent

    def flaky(self):
        if self.parent == bad and self.suffix == ".ini":
            raise OSError(errno.EIO, "순단", str(self))
        return real(self)
    monkeypatch.setattr(Path, "read_bytes", flaky)
    ahead = ready(photos)
    monkeypatch.undo()
    assert ahead._bad and save(result, tmp_path / "b", ahead) == want


def test_second_best_scan_is_not_kept(run, monkeypatch):
    """첫 후보를 못 읽어 다음 후보로 만든 조각 — 저장할 때는 첫 후보가 읽힐 수 있으니 들고 있지 않는다."""
    _result, photos = run
    real, best = si._decode, si.resolve(photos[0]).best.path

    def flaky(path):
        if Path(path) == best:
            raise ValueError("잠깐 못 읽음")
        return real(path)
    monkeypatch.setattr(si, "_decode", flaky)
    (status, blob, _name), first = ex.scan_crop(photos[0])
    assert status == si.OK and blob and not first
    ahead = ready(photos)
    assert str(photos[0]) not in ahead._crops and str(photos[1]) in ahead._crops


def test_failures_in_pool_threads_are_counted_for_the_caller():
    """Scan 머리는 여러 스레드가 연다 — 거기서 난 실패를 몰라 차순위 Scan 조각이 엑셀용에 남았다(따로 검토에서 찾음)."""
    import inspect
    from concurrent.futures import ThreadPoolExecutor
    from aoi_verification.app.coords.ini_text import note_read_failure, pool_map, read_failures

    def one(x):
        if x % 2:
            note_read_failure(OSError(errno.EIO, "순단"))
        return x * 10
    before = read_failures()
    with ThreadPoolExecutor(max_workers=2) as pool:
        assert pool_map(pool, one, range(5)) == [0, 10, 20, 30, 40]
    assert read_failures() - before == 2
    assert "list(pool.map" not in inspect.getsource(si)               # Scan 쪽은 모두 이것으로 부른다


def test_throwing_away_keeps_what_the_window_thread_needs(run, monkeypatch):
    """버릴 때 좌표 · 슬롯 번호 기억까지 지우면, 저장 직후 화면 스레드가 서버를 다시 읽는다(따로 검토에서 찾음)."""
    _result, photos = run
    ahead = ready(photos)
    (photos[0].parent / "Params_WaferInfo.ini").write_text("[Info]\nRefPixelSizeX=2\nRefPixelSizeY=2\n", encoding="utf-8")
    wiped = []
    with monkeypatch.context() as m:
        m.setattr(coords, "clear_caches", lambda: wiped.append(1))
        assert ahead.finish() == {}
    assert wiped == []


def test_saving_in_the_middle_reads_the_rest_itself(run, tmp_path, monkeypatch):
    result, photos = run
    want = save(result, tmp_path / "a")
    coords.clear_caches()
    real = ex.scan_crop

    def slow(p):
        time.sleep(0.05)
        return real(p)
    monkeypatch.setattr(ex, "scan_crop", slow)
    ahead = ReviewAhead(photos)
    ahead.start()
    time.sleep(0.12)
    assert save(result, tmp_path / "b", ahead) == want
    assert not ahead._reader.is_alive() and 0 < len(ahead._crops) < N + 2


def test_scores_go_only_to_the_review_store_and_are_the_same(run, tmp_path, monkeypatch):
    from aoi_verification.app.similarity import pipeline
    from aoi_verification.app.similarity.slot_features import SlotScoreCache
    _result, photos = run
    ref, cands = photos[2], photos[N:N + 2]
    cache, store = SlotScoreCache(), SlotScoreCache()
    cache.put("W1", ref, cands[0], 0.5)                                # 매칭이 이미 아는 점수는 다시 재지 않는다
    broken = tmp_path / "깨짐.jpeg"
    broken.write_bytes(b"x")
    ready([], pairs=[("W1", ref, [*cands, broken])], known=cache.get_pair, keep=store.put)
    assert store.dump(9)[0][2] == [cands[1]] and cache.size() == 1     # 못 읽은 후보는 0% 로 남기지 않는다
    want = float(pipeline.score(pipeline.extract(ref), pipeline.extract(cands[1])))
    assert store.get_pair("W1", ref, cands[1]) == want


# ── 화면에 이어진 자리 ─────────────────────────────────────────────────────
def test_the_window_prepares_during_review_and_stops_with_the_run(styled_qapp, tmp_path, monkeypatch):
    """매칭 → 검토(뒤에서 준비) → 저장이 그것을 쓴다 → 새 검증이면 멈추고 버린다."""
    from aoi_verification.app.ui import main_window as mw
    from .test_reread_flow import real_photos, spin, start
    from .test_cannot_compare import camtek
    monkeypatch.setattr(mw.MainWindow, "_start_backend_import_async", lambda self: None)
    (tmp_path / "결과").mkdir()
    for name in ("warn", "info"):
        monkeypatch.setattr(mw.sheets, name, lambda *a, **k: None)
    monkeypatch.setattr(mw.paths, "results_dir", lambda: tmp_path / "결과")
    for name, seeds in (("W1", (1, 1)), ("W2", (5, 6))):               # W2 는 서로 다른 Defect — 짝이 없다
        for side, seed in zip(("ref", "val"), seeds):
            real_photos(camtek(tmp_path / side / name, seed))
    w = mw.MainWindow()
    try:
        w._on_backend_loaded()
        w.show()
        start(styled_qapp, w, tmp_path)
        ahead = w._review_ahead
        assert ahead is not None and w._result_page._ahead is ahead and ahead._pairs
        spin(styled_qapp, lambda: not ahead._scorer.is_alive())
        ctx = w._review_ctx()
        slot, photo, cands = ahead._pairs[0]
        assert ctx.review_scores.get_pair(slot, photo, cands[0]) is not None
        assert ctx.score_cache.get_pair(slot, photo, cands[0]) is None
        w._new_session()
        assert w._review_ahead is None and w._result_page._ahead is None and ahead._stop.is_set()
    finally:
        w._close_without_asking = True
        w.close()
