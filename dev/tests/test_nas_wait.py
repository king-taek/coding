"""NAS 연결이 잠깐 끊기면 일꾼 스레드는 **기다렸다 그 파일을 다시 읽는다** (`utils/nas_wait.py`, 위험 점검 2026-12-22).

좌표 · 측정값 코드는 못 읽은 파일을 '없는 파일' 로 본다 — 그래서 끊기는 순간 읽던 웨이퍼의 사진이 안내 없이 '매치 없음' 이
되거나 번호가 달라졌고, 폴더 8곳을 함께 읽으면 한 번에 8곳이 걸렸다.  지키는 계약:

- 어느 파일을 읽다가 끊겨도 연결이 돌아오면 값은 온전한 때와 같다(좌표 · 엑셀 정보 줄 · 기본 모드 특징).
- 없는 파일 · 권한 없음 · 깨진 사진은 기다리지 않는다.  평소에 NAS 에 더 묻지도 않는다.
- 돌아오지 않으면 한 번만 기다리고 예전처럼 끝난다.  기다리는 동안에도 취소가 먹는다.
- 화면 스레드는 기다리지 않는다.
"""
from __future__ import annotations

import errno
import io
import os
import shutil
import threading
import time
from pathlib import Path

import pytest

from aoi_verification.app import coords
from aoi_verification.app.coords import recipe_name, single_info, zone_name
from aoi_verification.app.utils import nas_wait

SAMPLES = Path(__file__).resolve().parents[1] / "좌표 확인"
LOTS = {
    "번호표": "KLA_Camtek(TB500 RDL4)/VPK/Camtek/19246095EWB7",
    "DieLut": "die목록(DieLut)/NELA26-01C1(AVAGO)",
    "형제 die 맵": "die맵/NELA26(AVAGO LOT)",
    "Conder": "화면시프트(T254 FS UBM)/Conder_FS UBM",
    "Conder(줄인 이름)": "장비격자(ExportData)/Conder_UBM",
    "KLA": "KLA_Camtek(TB500 RDL4)/VPK/KLA/2026-10-03-04-14_14",
    "KLA(확장자 없음)": "KLA/예시4(확장자 없는 정보파일)",
    "측정값": "멀티레시피(Height)/GX57527979(T254 FLU-1122N AOI-16)",
}

HEIGHT_PHOTO = "274966.275667.c._11_.4.jpeg"             # '측정값' 표본에서 Height.flt 로 재는 사진


def _names(folder: Path) -> list[str]:
    return [x.strip() for x in (folder / "사진목록.txt").read_text(encoding="utf-8").splitlines()
            if x.strip() and not x.startswith("#")]


@pytest.fixture(scope="module")
def lots(tmp_path_factory) -> dict:
    """{이름: 첫 웨이퍼의 사진 4~5장} — 표본 사본에 사진 이름으로 빈 파일을 만들어 둔다(LIVE 는 폴더 안 이름도 읽는다)."""
    root, out = tmp_path_factory.mktemp("nas"), {}
    for i, (key, rel) in enumerate(LOTS.items()):
        lot = root / f"L{i}" / Path(rel).name
        shutil.copytree(SAMPLES / rel, lot)
        wafers = [f.parent for f in sorted(lot.rglob("사진목록.txt"))]
        photos = [w / n for w in wafers for n in _names(w)]
        for p in photos:
            p.touch()
        for w in wafers:
            (w / "사진목록.txt").unlink()               # 실제 폴더에는 없다
        first = [p for p in photos if p.parent == wafers[0]]
        out[key] = first[::max(1, len(first) // 4)][:4] + [p for p in first if p.name == HEIGHT_PHOTO]
    return out


class _Nas:
    """``root`` 아래를 읽는 ``start`` 번째 일부터 ``fails`` 번을 윈도우와 같은 모양으로 실패시킨다.

    stat · 목록 예외에는 윈도우 오류 번호가 있고 ``open()`` 예외에는 없다(C 런타임에만 남는다).  53(경로 없음)은
    FileNotFoundError 로 온다 — 윈도우용 파이썬 3.11 에서 확인(관측)."""

    def __init__(self, monkeypatch, root: Path) -> None:
        self._root, self._lock, self._last = str(root), threading.Lock(), threading.local()
        self.drop(64)
        for name in ("stat", "listdir", "scandir"):
            monkeypatch.setattr(os, name, self._wrap(name, getattr(os, name), numbered=True))
        monkeypatch.setattr(io, "open", self._wrap("open", io.open, numbered=False))
        monkeypatch.setattr(nas_wait, "_last_code", lambda: getattr(self._last, "code", 0))

    def drop(self, code: int, start: int = 0, fails: float = 0) -> None:
        self.code, self.start, self.fails = code, start, fails
        self.log: list = []                                      # (스레드, 하던 일, 경로, 끊겼나)

    def _wrap(self, kind: str, real, *, numbered: bool):
        def call(path=".", *a, **k):
            if not (isinstance(path, (str, os.PathLike)) and os.fspath(path).startswith(self._root)):
                return real(path, *a, **k)
            with self._lock:
                lost = self.start <= len(self.log) < self.start + self.fails
                self.log.append((threading.get_ident(), kind, os.fspath(path), lost))
            if lost:
                raise self._number(FileNotFoundError(errno.ENOENT, "끊김") if self.code in (53, 67)
                                   else OSError(errno.EINVAL, "끊김"), self.code, numbered)
            try:
                return real(path, *a, **k)
            except FileNotFoundError as e:                       # 정말 없는 파일
                raise self._number(e, 2, numbered)
        return call

    def _number(self, e: OSError, code: int, numbered: bool) -> OSError:
        if numbered:
            e.winerror = code
        else:
            self._last.code = code
        return e

    def swallowed(self) -> list:
        """끊긴 뒤 **같은 스레드가 곧바로 같은 일을 다시 하지 않은** 자리 — 못 읽은 것을 '없음' 으로 넘긴 곳이다."""
        by: dict = {}
        for who, kind, path, lost in self.log:
            by.setdefault(who, []).append((kind, path, lost))
        return [a[:2] for ops in by.values() for a, b in zip(ops, [*ops[1:], (None, None, False)])
                if a[2] and a[:2] != b[:2]]


@pytest.fixture
def nas(monkeypatch, lots):
    monkeypatch.setattr(nas_wait, "_PAUSE_S", 0.0)
    return _Nas(monkeypatch, next(iter(lots.values()))[0].parents[2])


@pytest.fixture(autouse=True)
def _fresh(monkeypatch):
    monkeypatch.setattr(nas_wait, "_gave_up", float("-inf"))
    coords.clear_caches()
    yield
    coords.clear_caches()


def _by_folder(one):
    def read(paths) -> dict:
        coords.clear_caches()
        out: dict = {}
        coords.by_folder(one, paths, out.update)
        return out
    return read


def _batch(paths) -> dict:
    coords.clear_caches()
    return coords.resolve_batch(paths)


READ = {"좌표": _batch, "정보 줄": _by_folder(single_info.defect_lines),
        "이름표": _by_folder(lambda p: (zone_name.zone_map(p.parent), recipe_name.recipe_map(p.parent)))}


def _as_worker(fn):
    """기다리기를 켠 스레드에서 부른 값(예외면 그대로 올린다)."""
    box: dict = {}

    def go() -> None:
        try:
            with nas_wait.wait_here(threading.Event()):
                box["value"] = fn()
        except BaseException as e:
            box["error"] = e
    t = threading.Thread(target=go)
    t.start()
    t.join(30)
    if "error" in box:
        raise box["error"]
    return box["value"]


# ── 끊겼다 돌아오면 값이 같다 ───────────────────────────────────────────
@pytest.mark.parametrize("what", READ)
@pytest.mark.parametrize("key", LOTS)
def test_a_drop_at_any_file_gives_the_same_values(nas, lots, key, what):
    """그 폴더를 읽는 **모든** 자리에서 한 번씩 끊어 본다 — 못 읽은 것을 '없음' 으로 넘기는 자리가 없다."""
    read, paths = READ[what], lots[key]
    whole, asked = read(paths), len(nas.log)
    assert set(whole) == set(paths) and asked >= 3
    if what == "좌표":
        assert any(whole.values())
    for k in range(asked):
        nas.drop(53 if k % 2 else 64, k, 3)
        assert read(paths) == whole and nas.swallowed() == [], f"{k}번째 파일에서 끊겼을 때"


@pytest.mark.parametrize("code", [53, 64])
def test_a_drop_across_many_folders_gives_the_same_values(nas, lots, code):
    """여러 폴더를 동시에 읽다가 함께 끊겨도 같다."""
    paths = [p for ps in lots.values() for p in ps]
    whole, asked = READ["좌표"](paths), len(nas.log)
    for start in range(0, asked, max(1, asked // 6)):
        nas.drop(code, start, 40)
        assert READ["좌표"](paths) == whole and nas.swallowed() == []


def test_basic_mode_keeps_the_photo(monkeypatch):
    """기본 모드 — 끊기는 순간 뽑던 사진이 후보에서 빠지지 않는다.  깨진 사진은 예전처럼 바로 뺀다."""
    pytest.importorskip("cv2")
    from PIL import UnidentifiedImageError
    from aoi_verification.app.models.slot import ImageItem
    from aoi_verification.app.similarity import slot_features
    monkeypatch.setattr(nas_wait, "_PAUSE_S", 0.0)
    left, asked = {"b.jpg": 3}, []

    def extract(path, **_k):
        asked.append(path.name)
        if path.name == "broken.jpg":
            raise UnidentifiedImageError("깨진 사진")
        if left.get(path.name, 0) > 0:
            left[path.name] -= 1
            e = OSError(errno.EINVAL, "끊김")
            e.winerror = 64
            raise e
        return path.name
    monkeypatch.setattr(slot_features._pipeline, "extract", extract)
    items = [ImageItem(slot="S", side="val", path=Path(n)) for n in ("a.jpg", "b.jpg", "broken.jpg", "c.jpg")]
    got = [f for _it, f in slot_features.extract_each(items, failed="실패 %s")]
    assert got == ["a.jpg", "b.jpg", None, "c.jpg"]
    assert asked.count("b.jpg") == 4 and asked.count("broken.jpg") == 1


# ── 평소에는 예전과 같다 ────────────────────────────────────────────────
@pytest.mark.parametrize("key", LOTS)
def test_normally_the_nas_is_not_asked_more(nas, lots, key):
    """기다리기를 켠 스레드도 평소에는 NAS 에 더 묻지 않는다(속도 개선이 되돌아가지 않게)."""
    for one, many in ((coords.resolve, READ["좌표"]), (single_info.defect_lines, READ["정보 줄"])):
        coords.clear_caches()
        nas.drop(64)
        plain, n = {p: one(p) for p in lots[key]}, len(nas.log)
        nas.drop(64)
        assert many(lots[key]) == plain and len(nas.log) <= n


def test_same_answers_as_pathlib(tmp_path):
    (tmp_path / "a.ini").touch()
    (tmp_path / ".b.ini").touch()
    (tmp_path / "c.txt").touch()
    (tmp_path / "d.ini").mkdir()
    (tmp_path / "gone").symlink_to(tmp_path / "없는 곳")
    for p in (tmp_path, tmp_path / "a.ini", tmp_path / "gone", tmp_path / "없음", tmp_path / "a.ini" / "x"):
        assert _as_worker(lambda: (nas_wait.exists(p), nas_wait.is_file(p), nas_wait.is_dir(p))) == \
            (p.exists(), p.is_file(), p.is_dir()), p
        assert sorted(_as_worker(lambda: nas_wait.glob(p, "*.ini"))) == sorted(p.glob("*.ini")), p


@pytest.mark.parametrize("cls, no, winerror, left", [
    (FileNotFoundError, errno.ENOENT, 2, 0), (FileNotFoundError, errno.ENOENT, None, 2),       # 없는 파일
    (PermissionError, errno.EACCES, 5, 0), (PermissionError, errno.EACCES, None, 64),          # 권한 없음 · 잠김
    (OSError, errno.EINVAL, None, 123),                                                        # 이름이 틀림
    (OSError, None, None, 64),                    # 깨진 사진(PIL) — 앞서 끊겼던 번호가 남아 있어도 기다리지 않는다
])
def test_other_failures_do_not_wait(monkeypatch, cls, no, winerror, left):
    monkeypatch.setattr(nas_wait, "_last_code", lambda: left)
    asked: list = []

    def op():
        asked.append(1)
        e = cls(no, "실패")
        e.winerror = winerror
        raise e
    with pytest.raises(cls):
        _as_worker(lambda: nas_wait.retry(op, "x"))
    assert len(asked) == 1


def test_other_threads_do_not_wait(nas, lots):
    """화면 스레드가 부르면 예전처럼 바로 돌아온다 — 기다리면 창이 멈춘다.  켰던 것도 그 일이 끝나면 꺼진다."""
    with nas_wait.wait_here(threading.Event()):
        pass
    nas.drop(53, 0, float("inf"))
    assert coords.resolve(lots["번호표"][0]) is None
    assert len(nas.log) < 60                                   # 기다렸다면 끝없이 다시 물었다


# ── 돌아오지 않을 때 · 취소 ─────────────────────────────────────────────
def test_gives_up_once_and_ends_like_before(nas, lots, monkeypatch, caplog):
    monkeypatch.setattr(nas_wait, "_PAUSE_S", 0.02)
    monkeypatch.setattr(nas_wait, "LIMIT_S", 0.3)
    paths = [p for ps in lots.values() for p in ps]
    nas.drop(53, 0, float("inf"))
    before = {p: coords.resolve(p) for p in paths}             # 기다리지 않는 예전 동작
    t0 = time.monotonic()
    with caplog.at_level("WARNING", logger="aoi.nas"):
        assert _batch(paths) == before
    assert 0.3 <= time.monotonic() - t0 < 3                    # 파일마다 기다렸다면 훨씬 길다
    assert 1 <= sum("그만둔다" in r.getMessage() for r in caplog.records) <= len(lots)


def test_cancel_works_while_waiting(nas, lots, monkeypatch):
    monkeypatch.setattr(nas_wait, "_PAUSE_S", 0.5)
    nas.drop(64, 0, float("inf"))
    got: list = []

    class Stop(Exception):
        pass

    def done(pairs) -> None:
        got.append(pairs)
        raise Stop
    t0 = time.monotonic()
    with pytest.raises(Stop):
        coords.by_folder(coords.resolve, lots["번호표"], done)
    assert got == [[]] and time.monotonic() - t0 < 2
    _join_workers()                                            # 기다리던 일꾼도 바로 끝난다


def _join_workers() -> None:
    for t in [t for t in threading.enumerate() if t.name == "coords"]:
        t.join(5)
        assert not t.is_alive()


@pytest.mark.parametrize("key", LOTS)
def test_cancelled_workers_leave_no_missing_answer(nas, lots, monkeypatch, key):
    """[중지] 때 못 읽던 파일을 '없는 파일' 로 답하면 그 답이 캐시에 남는다 — 바로 다시 시작한 검증이 그 웨이퍼를 잃었다."""
    monkeypatch.setattr(coords, "_FLUSH_S", 0.02)

    def both(p: Path) -> tuple:
        return coords.resolve(p), single_info.defect_lines(p)

    def stop_when_waiting(pairs) -> None:
        if not pairs:                                            # 끊겨서 기다리는 중 — [중지]
            raise InterruptedError
    whole = _by_folder(both)(lots[key])
    for start in range(0, len(nas.log), 2):
        coords.clear_caches()
        nas.drop(53 if start % 4 else 64, start, float("inf"))
        with pytest.raises(InterruptedError):
            coords.by_folder(both, lots[key], stop_when_waiting)
        _join_workers()
        nas.drop(64)                                             # 연결이 돌아왔다
        assert {p: both(p) for p in lots[key]} == whole, start


def test_new_run_waits_again_after_giving_up(nas, lots, monkeypatch):
    """돌아오지 않아 그만둔 뒤 **새 검증**을 시작하면 처음처럼 기다린다 — 예전엔 1분 동안 그냥 넘어갔다."""
    monkeypatch.setattr(nas_wait, "_gave_up", time.monotonic())
    paths = lots["번호표"]
    coords.clear_caches()                                        # 새 검증
    nas.drop(64, 1, 3)
    out: dict = {}
    coords.by_folder(coords.resolve, paths, out.update)
    assert all(out.values()) and nas.swallowed() == []


def test_excel_save_can_be_cancelled_while_waiting(nas, lots, monkeypatch, tmp_path):
    pytest.importorskip("PyQt6.QtWidgets")
    from aoi_verification.app.models.result import FinalResult
    from aoi_verification.app.workers import exporter as ex
    monkeypatch.setattr(nas_wait, "_PAUSE_S", 0.5)
    e = ex.ExcelExporter(FinalResult(mode="single", ref_machine="1", val_machine="2", matches=[], unmatched_refs=[]),
                         dst_path=tmp_path / "out.xlsx", template_path=None)
    nas.drop(64, 0, float("inf"))
    threading.Timer(0.4, e.stop).start()
    t0 = time.monotonic()
    with pytest.raises(ex._Cancelled):
        e._info_prepass([ps[0] for ps in lots.values()])
    assert time.monotonic() - t0 < 3
    _join_workers()


def test_save_and_match_stop_quietly_while_waiting(nas, lots, monkeypatch):
    """일꾼이 **직접** 읽다 기다리는 중의 [중지] — 오류 창도, 예외가 새어 앱이 꺼지는 일도 없이 끝난다."""
    pytest.importorskip("PyQt6.QtCore")
    from aoi_verification.app.models.result import FinalResult
    from aoi_verification.app.workers.coord_matcher import CoordScheduler
    from aoi_verification.app.workers.exporter import ExcelExporter
    monkeypatch.setattr(nas_wait, "_PAUSE_S", 0.5)
    photo, said, leaked = lots["측정값"][0], [], []
    monkeypatch.setattr(threading, "excepthook", lambda a: leaked.append(a.exc_type))
    monkeypatch.setattr(ExcelExporter, "_do_export", lambda self: single_info.defect_lines(photo))
    monkeypatch.setattr(CoordScheduler, "_run", lambda self: single_info.defect_lines(photo))
    empty = FinalResult(mode="single", ref_machine="1", val_machine="2", matches=[], unmatched_refs=[])
    for w in (ExcelExporter(empty, dst_path=Path("x.xlsx"), template_path=None), CoordScheduler([])):
        w.signals.failed.connect(lambda msg: said.append(msg))
        if isinstance(w, ExcelExporter):
            w.signals.done.connect(lambda path: said.append(path))
        coords.clear_caches()
        nas.drop(64, 0, float("inf"))
        t = threading.Thread(target=w.run)                       # 앱에서는 QThread 가 부른다
        t.start()
        time.sleep(0.2)
        assert t.is_alive()                                      # 기다리는 중
        w.stop()
        t.join(2)
        assert not t.is_alive()
    assert said == [] and leaked == []


@pytest.fixture
def workers(monkeypatch):
    """엑셀 저장 · 좌표 매칭 일꾼을 앱처럼 제 스레드에서 돌리되, 할 일은 ``job(일꾼)`` 으로 바꾼다 → 돌려준 값들."""
    pytest.importorskip("PyQt6.QtCore")
    from aoi_verification.app.models.result import FinalResult, MissEntry
    from aoi_verification.app.workers.coord_matcher import CoordScheduler
    from aoi_verification.app.workers.exporter import ExcelExporter

    def run(job, photo: Path, which=(ExcelExporter, CoordScheduler)) -> list:
        out: list = []
        monkeypatch.setattr(ExcelExporter, "_do_export", lambda self: out.append(job(self)))
        monkeypatch.setattr(CoordScheduler, "_run", lambda self: out.append(job(self)))
        res = FinalResult(mode="single", ref_machine="1", val_machine="2", matches=[],
                          unmatched_refs=[MissEntry(slot="S", side="ref", path=photo, note="")])
        make = {ExcelExporter: lambda: ExcelExporter(res, dst_path=Path("x.xlsx"), template_path=None),
                CoordScheduler: lambda: CoordScheduler([])}
        for cls in which:
            coords.clear_caches()
            t = threading.Thread(target=make[cls]().run)
            t.start()
            t.join(20)
        return out
    return run


def test_save_and_match_workers_wait_for_their_own_reads(nas, lots, workers):
    """폴더가 하나인 저장 · 번호 출발점 맞춤처럼 일꾼이 **직접** 읽는 것도 기다린다."""
    photo = lots["측정값"][-1]
    want = single_info.defect_lines(photo)
    steps = len(nas.log)
    assert len(want) > 2 and steps > 5
    for start in range(steps):
        nas.drop(64, start, 1)
        assert workers(lambda _w: single_info.defect_lines(photo), photo) == [want, want], start


def test_scan_columns_survive_a_short_loss(nas, lots, workers):
    """Scan 목록이 있는지 물을 때 끊기면(53 은 '없는 파일' 로 온다) 엑셀에서 그 폴더의 Scan 이 통째로 빠졌다."""
    from aoi_verification.app.workers.exporter import ExcelExporter
    photo = lots["측정값"][-1]
    nas.drop(53, 0, 1)
    assert workers(lambda w: w._scan_paths(), photo, [ExcelExporter]) == [[photo]]


def test_progress_is_silent_until_something_is_read(nas, lots, monkeypatch):
    """읽은 것이 없을 때 (0, 전체) 를 보내면 로딩 막대가 0 에 멈춘 것처럼 보인다 — 첫 값부터 보낸다."""
    monkeypatch.setattr(nas_wait, "_PAUSE_S", 0.05)
    monkeypatch.setattr(coords, "_FLUSH_S", 0.02)
    nas.drop(64, 0, 5)
    seen: list = []
    n = len(lots["번호표"])
    coords.resolve_batch(lots["번호표"], lambda d, t: seen.append((d, t)))
    assert seen[0][0] > 0 and seen[-1] == (n, n)
