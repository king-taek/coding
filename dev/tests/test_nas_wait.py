"""NAS 연결이 잠깐 끊기면 일꾼 스레드는 **기다렸다 그 파일을 다시 읽는다** (`utils/nas_wait.py`, 위험 점검 2026-12-22).

좌표 · 측정값 코드는 못 읽은 파일을 '없는 파일' 로 본다 — 그래서 끊기는 순간 읽던 웨이퍼의 사진이 안내 없이 '매치 없음' 이
되거나 번호가 달라졌고, 폴더 8곳을 함께 읽으면 한 번에 8곳이 걸렸다.  지키는 계약:

- 어느 파일을 읽다가 끊겨도 연결이 돌아오면 값은 온전한 때와 같다(좌표 · 엑셀 정보 줄 · 기본 모드 특징).
- 없는 파일 · 권한 없음 · 깨진 사진은 기다리지 않는다.  평소에 NAS 에 더 묻지도 않는다.
- 끝내 돌아오지 않으면 남은 것을 '없음' 으로 채우지 않고 **그 일 전체를 실패로** 끝낸다 — 화면이 다시 시도할지 묻는다.
  폴더는 열리는데 그 파일만 못 읽으면 연결 문제가 아니므로 그 파일만 예전처럼 넘어간다.
- 기다리는 동안에도 [중지] · 창 닫기가 바로 먹고, 멈춘 실행이 다음 실행을 건드리지 않는다.
- 화면 스레드는 기다리지 않는다.
"""
from __future__ import annotations

import builtins
import errno
import hashlib
import io
import os
import shutil
import sys
import threading
import time
import zipfile
from dataclasses import replace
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
    "측정값(설명 파일 없음)": "멀티레시피(Height)/GX57527979(T254 FLU-1122N AOI-16)",
}

_APP = str(Path(coords.__file__).parents[1])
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
            if "설명 파일 없음" in key:
                (w / "Surface.flt.md").unlink()
        first = [p for p in photos if p.parent == wafers[0]]
        out[key] = first[::max(1, len(first) // 4)][:4] + [p for p in first if p.name == HEIGHT_PHOTO]
    return out


class _Nas:
    """``roots`` 아래를 읽는 ``start`` 번째 일부터 ``fails`` 번을 윈도우와 같은 모양으로 실패시킨다.

    stat · 목록 예외에는 윈도우 오류 번호가 있고 ``open()`` · ``read()`` 예외에는 없다(C 런타임에만 남는다).  53(경로 없음)은
    FileNotFoundError 로 온다 — 윈도우용 파이썬 3.11 에서 확인(관측)."""

    def __init__(self, monkeypatch, *roots: Path) -> None:
        self._roots, self._lock, self._last = tuple(map(str, roots)), threading.Lock(), threading.local()
        self.drop(64)
        for name in ("stat", "listdir", "scandir"):
            monkeypatch.setattr(os, name, self._wrap(name, getattr(os, name)))
        for mod in (io, builtins):                               # pathlib 는 io.open, PIL 은 builtins.open 을 쓴다
            monkeypatch.setattr(mod, "open", self._opener(mod.open))
        monkeypatch.setattr(nas_wait, "_last_code", lambda: getattr(self._last, "code", 0))

    def drop(self, code: int, start: int = 0, fails: float = 0, only: str = "", each: bool = False) -> None:
        """``only`` 를 주면 이름이 그것인 파일만 끊긴다(폴더는 열린다).  ``each`` 면 앱이 읽는 자리마다 · 파일마다 처음 한 번씩."""
        self.code, self.start, self.fails, self.only = code, start, fails, only
        self.seen = set() if each else None
        self.log: list = []                                      # (스레드, 하던 일, 경로, 끊겼나)

    def _mine(self, path) -> bool:
        return isinstance(path, (str, os.PathLike)) and os.fspath(path).startswith(self._roots)

    def ask(self, kind: str, path, real):
        """NAS 에 한 번 묻는다 — 끊겼으면 윈도우처럼 실패한다."""
        numbered = kind not in ("open", "read")
        with self._lock:
            if self.seen is None:
                lost = (self.start <= len(self.log) < self.start + self.fails
                        and os.path.basename(path) == (self.only or os.path.basename(path)))
            else:
                at = (kind, os.fspath(path), _app_lines())
                lost = at not in self.seen
                self.seen.add(at)
            self.log.append((threading.get_ident(), kind, os.fspath(path), lost))
        if lost:
            time.sleep(0.002)                                    # 끊긴 연결은 곧바로 실패하지도 않는다
            raise self._number(FileNotFoundError(errno.ENOENT, "끊김") if self.code in (53, 67)
                               else OSError(errno.EINVAL, "끊김"), self.code, numbered)
        try:
            return real()
        except FileNotFoundError as e:                           # 정말 없는 파일
            raise self._number(e, 2, numbered)

    def _wrap(self, kind: str, real):
        def call(path=".", *a, **k):
            return self.ask(kind, path, lambda: real(path, *a, **k)) if self._mine(path) else real(path, *a, **k)
        return call

    def _opener(self, real):
        def call(path, mode="r", buffering=-1, encoding=None, *a, **k):
            if not self._mine(path) or mode not in ("r", "rb"):
                return real(path, mode, buffering, encoding, *a, **k)
            f = io.BufferedReader(self.ask("open", path, lambda: _NasFile(self, path)))
            return f if mode == "rb" else io.TextIOWrapper(f, encoding)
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
                if a[2] and ("open" if a[0] == "read" else a[0], a[1]) != b[:2]]       # 읽다 끊긴 파일은 다시 연다

    def tried(self) -> int:
        """끊긴 채로 읽어 보려 한 파일 · 폴더 수 — 그만둔 뒤에도 줄 선 것을 하나씩 해 보면 사진 수만큼 커진다."""
        return len({path for *_op, path, lost in self.log if lost})


def _app_lines() -> tuple:
    """지금 읽고 있는 앱 코드의 줄들(부른 쪽부터 읽는 곳까지)."""
    f, out = sys._getframe(2), []
    while f is not None:
        if f.f_code.co_filename.startswith(_APP) and f.f_code.co_filename != nas_wait.__file__:
            out.append((f.f_code.co_filename, f.f_lineno))
        f = f.f_back
    return tuple(out)


class _NasFile(io.FileIO):
    """읽는 도중에도 끊기는 파일 — 사진은 여는 것보다 읽는 데 오래 걸려 대부분 여기서 끊긴다."""

    def __init__(self, nas: _Nas, path) -> None:
        super().__init__(path, "rb")
        self._nas, self._path = nas, path

    def readinto(self, buf):
        return self._nas.ask("read", self._path, lambda: super(_NasFile, self).readinto(buf))

    def readall(self):
        return self._nas.ask("read", self._path, lambda: super(_NasFile, self).readall())


@pytest.fixture
def nas(monkeypatch, lots):
    monkeypatch.setattr(nas_wait, "_PAUSE_S", 0.0)
    return _Nas(monkeypatch, next(iter(lots.values()))[0].parents[2])


@pytest.fixture(autouse=True)
def _fresh():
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


def _job() -> nas_wait.Job:
    return nas_wait.Job(threading.Event())


def _as_worker(fn):
    """기다리기를 켠 스레드에서 부른 값(예외면 그대로 올린다)."""
    box: dict = {}

    def go() -> None:
        try:
            with nas_wait.wait_here(_job()):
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


@pytest.mark.parametrize("code", sorted(nas_wait._LOST))
def test_every_lost_number_is_waited_for(monkeypatch, code):
    """stat · 목록의 예외에는 번호가 있고, open() · read() 의 예외에는 C 런타임이 바꾼 errno 만 있다(ucrt 의 errno.cpp 표)."""
    monkeypatch.setattr(nas_wait, "_PAUSE_S", 0.0)
    monkeypatch.setattr(nas_wait, "_last_code", lambda: code)
    no = {53: errno.ENOENT, 67: errno.ENOENT, 6: errno.EBADF}.get(code, errno.EINVAL)
    for winerror in (code, None):
        left = [1, 1]

        def op():
            if left:
                left.pop()
                e = OSError(no, "끊김")
                e.winerror = winerror
                raise e
            return "읽음"
        assert _as_worker(lambda: nas_wait.retry(op, "x")) == "읽음"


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
    with nas_wait.wait_here(_job()):
        pass
    nas.drop(53, 0, float("inf"))
    assert coords.resolve(lots["번호표"][0]) is None
    assert len(nas.log) < 60                                   # 기다렸다면 끝없이 다시 물었다


# ── 돌아오지 않을 때 ────────────────────────────────────────────────────
@pytest.fixture
def soon(monkeypatch):
    """30초 대신 0.3초만 기다린다."""
    monkeypatch.setattr(nas_wait, "_PAUSE_S", 0.02)
    monkeypatch.setattr(nas_wait, "LIMIT_S", 0.3)


def test_a_lasting_loss_ends_the_whole_read(nas, lots, soon):
    """남은 사진을 '좌표 없음' 으로 채우지 않고 실패로 끝낸다 — 폴더마다 다시 기다리지도 않는다."""
    paths = [p for ps in lots.values() for p in ps]
    for read, error in ((_batch, ConnectionError), (lambda ps: _as_worker(lambda: _batch(ps)), nas_wait.Lost)):
        nas.drop(53, 0, float("inf"))
        t0 = time.monotonic()
        with pytest.raises(error, match="연결"):
            read(paths)
        assert 0.3 <= time.monotonic() - t0 < 1.5
        _join_workers()


def test_one_unreadable_file_is_skipped_like_before(nas, lots, soon, caplog):
    """폴더는 열리는데 그 파일만 연결 오류를 내면 연결 문제가 아니다 — 예전처럼 그 파일만 없는 것으로 보고 이어 간다."""
    paths = lots["번호표"]
    nas.drop(64, 0, float("inf"), only="Recipe.ini")
    before = {p: coords.resolve(p) for p in paths}                # 기다리지 않는 예전 동작
    t0 = time.monotonic()
    with caplog.at_level("WARNING", logger="aoi.nas"):
        assert _batch(paths) == before and any(before.values())
    assert 0.3 <= time.monotonic() - t0 < 2                       # 한 번만 오래 기다린다
    assert sum("이것만" in r.getMessage() for r in caplog.records) == 1


@pytest.mark.parametrize("opens, error", [(True, OSError), (False, nas_wait.Lost)])
def test_a_job_waits_only_once(monkeypatch, soon, tmp_path, opens, error):
    """그 파일의 문제로 본 것도, 이미 포기한 일도 다시 오래 기다리지 않는다 — 스레드 넷이 30초씩 차례로 기다리면 2분이다."""
    monkeypatch.setattr(nas_wait, "_opens", lambda _folder: opens)
    asked: list = []

    def op():
        asked.append(1)
        e = OSError(errno.EINVAL, "끊김")
        e.winerror = 64
        raise e
    job = _job()
    for _ in range(2):
        asked.clear()
        with nas_wait.wait_here(job), pytest.raises(error):
            nas_wait.retry(op, tmp_path / "a.ini")
    assert asked == [1]


# ── [중지] · 창 닫기 ────────────────────────────────────────────────────
def _join_workers() -> None:
    for t in [t for t in threading.enumerate() if t.name in ("coords", "extract")]:
        t.join(5)
        assert not t.is_alive()


def test_cancel_by_callback_works_while_waiting(nas, lots, monkeypatch):
    """Wafer map · 타임머신은 진행 콜백이 예외를 던져 멈춘다 — 첫 사진을 읽기 전에 끊겨도 먹어야 한다."""
    monkeypatch.setattr(nas_wait, "_PAUSE_S", 0.5)
    nas.drop(64, 0, float("inf"))
    said: list = []

    class Stop(Exception):
        pass

    def progress(done: int, total: int) -> None:
        said.append((done, total))
        raise Stop
    t0 = time.monotonic()
    with pytest.raises(Stop):
        coords.resolve_batch(lots["번호표"], progress)
    assert said == [(0, 0)] and time.monotonic() - t0 < 2         # (0, 0) = busy — 0 에 멈춘 막대가 아니다
    _join_workers()                                               # 기다리던 일꾼도 바로 끝난다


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


def test_a_file_given_up_once_is_not_waited_for_again(nas, lots, soon):
    """폴더는 열리는데 못 읽는 파일 — 안쪽 일(Notch 감지 안의 좌표 읽기 등)도, 같은 묶음을 받은 다음 일도 바로 넘어간다."""
    path, tries, shared = lots["번호표"][0], [], set()
    nas.drop(64, 0, float("inf"), only=path.name)

    def read(job: nas_wait.Job) -> int:
        nas.log.clear()
        with nas_wait.wait_here(job), pytest.raises(OSError):
            nas_wait.retry(path.read_bytes, path)
        return sum(lost for *_op, lost in nas.log)
    outer = nas_wait.Job(threading.Event(), shared)
    assert read(outer) > 3 and shared == {str(path)}
    with nas_wait.wait_here(outer):
        tries.append(read(_job()))                               # 안에서 새로 시작한 일
    tries.append(read(nas_wait.Job(threading.Event(), shared)))  # 기준 사진마다 새로 뜨는 일꾼
    assert tries == [1, 1]
    assert read(_job()) > 3                                      # 상관없는 새 일은 다시 기다려 본다


# ── 앱의 실제 일꾼(QThread) — 좌표 매칭 · 기본 모드 · 한 장 다시 찾기 · 엑셀 저장 ─────────────
@pytest.fixture
def wafers(tmp_path) -> dict:
    """사진 · Scan 이 든 웨이퍼 폴더 여섯 곳(픽셀 1㎛) — {웨이퍼: 사진 넷}."""
    np, Image = pytest.importorskip("numpy"), pytest.importorskip("PIL.Image")
    from aoi_verification.app.coords import scan_image
    rng, out = np.random.default_rng(3), {}
    for w in range(6):
        d = tmp_path / "nas" / "LOT" / f"W{w}"
        d.mkdir(parents=True)
        (d / "Params_WaferInfo.ini").write_text("[I]\nRefPixelSizeX=1.0\nRefPixelSizeY=1.0\n")
        rows, out[d.name] = ["Version=1"], []
        for i in range(4):
            x = 5000 + i * 3000
            for name, size in ((f"0.{i}.t.jpeg", (300, 400)), (f"{x + 10}.{5005 + w}.c.1.jpeg", (120, 160))):
                Image.fromarray(rng.integers(0, 255, size, dtype=np.uint8), "L").save(d / name)
            rows.append(f"0.{i}.t.jpeg,{x},5000")
            out[d.name].append(d / name)
        if w == 5:                                               # 깨진 Scan — 가까운 것만으로 못 정해 폴더 전체를 본다
            (d / "0.0.t.jpeg").write_bytes(b"broken")
        (d / scan_image.SCAN_LIST_NAME).write_text("\n".join(rows) + "\n")
    return out


def _map_png(data, _px) -> bytes:
    """Wafer map 그림 대신 — 맵이 조금이라도 다르면 다른 그림이다."""
    from PIL import Image
    out = io.BytesIO()
    Image.frombytes("L", (4, 8), hashlib.sha256(repr(data).encode()).digest()).save(out, "PNG")
    return out.getvalue()


def _workers(lots: dict, wafers: dict, dst: Path) -> dict:
    """{이름: 일꾼을 새로 만드는 함수} — 화면이 만드는 것과 같은 클래스."""
    from aoi_verification.app.config import DEFAULT_SIM_CONFIG
    from aoi_verification.app.models.result import FinalResult, MatchResult, MissEntry, extract_result
    from aoi_verification.app.models.slot import ImageItem
    from aoi_verification.app.similarity.slot_features import SlotFeatureCache, SlotScoreCache
    from aoi_verification.app.workers.coord_matcher import CoordScheduler
    from aoi_verification.app.workers.exporter import ExcelExporter
    from aoi_verification.app.workers.matcher import MatcherWorker
    from aoi_verification.app.workers.slot_precompute import SlotPrecomputeWorker

    def items(photos, side) -> list:
        return [ImageItem(slot=p.parent.name, side=side, path=p) for p in photos]
    w0 = next(iter(wafers.values()))
    notch = replace(DEFAULT_SIM_CONFIG, notch_dirs=((lots["KLA"][0].parent, "right"), (lots["번호표"][0].parent, "up")))
    slots = {**wafers, "KLA": lots["KLA"], "Conder": lots["Conder"]}         # 뒤의 둘은 Wafer map 이 읽는 것이 다르다
    res = FinalResult(mode="single", ref_machine="1", val_machine="2", slot_images={s: (ps, ps) for s, ps in slots.items()},
                      matches=[MatchResult(slot=s, ref_path=ps[0], val_path=ps[1], score=1.0) for s, ps in slots.items()],
                      unmatched_refs=[MissEntry(slot=s, side="ref", path=p) for s, ps in slots.items() for p in ps[2:]])

    def export(result, **kw) -> ExcelExporter:
        return ExcelExporter(result, dst_path=dst, template_path=None, map_renderer=_map_png, **kw)
    return {
        # 마지막 슬롯(W0)은 좌표가 없어 사진 유사도로 채점한다.
        "좌표 매칭": lambda: CoordScheduler([(ps[0].parent.name, items(ps[:1], "ref"), items(ps, "val"))
                                        for ps in (*lots.values(), w0)], results={}, cfg=notch),
        "기본 모드": lambda: SlotPrecomputeWorker([("W0", items(w0[:2], "ref"), items(w0, "val"))],
                                              SlotFeatureCache(keep_lookahead=False), SlotScoreCache()),
        "한 장 다시 찾기": lambda: MatcherWorker(items(w0[:1], "ref")[0], items(w0, "val"), threshold=0.0),
        "엑셀 저장": lambda: export(res),
        "엑셀 저장(원본)": lambda: export(res, original_quality=True),
        "Defect 추출 저장": lambda: export(extract_result("1", slots)),
    }


WORKERS = ("좌표 매칭", "기본 모드", "한 장 다시 찾기", "엑셀 저장", "Defect 추출 저장")


@pytest.fixture
def app(monkeypatch, lots, wafers, tmp_path):
    """``app.run(이름)`` — 그 일꾼을 앱처럼 제 스레드에서 끝까지 돌리고 결과를 돌려준다.  사진 폴더가 모두 흉내 NAS 다."""
    pytest.importorskip("PyQt6.QtCore")
    pytest.importorskip("cv2")
    pytest.importorskip("openpyxl")
    from PyQt6.QtCore import Qt
    from aoi_verification.app.coords import scan_image
    from aoi_verification.app.utils import cache, paths
    dst = tmp_path / "결과.xlsx"
    make, leaked = _workers(lots, wafers, dst), []
    monkeypatch.setattr(threading, "excepthook", lambda a: leaked.append(a.exc_type))

    class App:
        nas = _Nas(monkeypatch, next(iter(lots.values()))[0].parents[2], wafers["W0"][0].parents[2])

        def places(self) -> list:
            """방금 돌린 일의 처음 · 1/3 · 2/3 · 첫 사진(Scan 아님)을 여는 자리 — 단계마다 끊어 본다."""
            photo = next((i for i, (_who, kind, path, _lost) in enumerate(self.nas.log) if kind == "open" and ".c." in path), 0)
            return sorted({0, len(self.nas.log) // 3, len(self.nas.log) * 2 // 3, photo})

        def start(self, name: str) -> None:
            coords.clear_caches()
            scan_image.clear_caches()
            cache.reset_mtime_cache()
            shutil.rmtree(paths.cache_root(), ignore_errors=True)            # 디스크에 남은 특징 · 사진 사본
            dst.unlink(missing_ok=True)
            self.w, self.said = make[name](), []
            for sig in ("failed", "done", "finished"):
                if hasattr(self.w.signals, sig):         # 다른 스레드에서 온다 — 이벤트 루프가 없어 바로 받아야 보인다
                    getattr(self.w.signals, sig).connect(lambda *a, s=sig: self.said.append((s, *a)),
                                                         type=Qt.ConnectionType.DirectConnection)
            self.t = threading.Thread(target=self.w.run)                     # 앱에서는 QThread 가 부른다
            self.t.start()

        def finish(self) -> list:
            self.t.join(30)
            assert not self.t.is_alive() and leaked == []                    # 예외가 새면 앱이 꺼진다
            return self.said

        def result(self):
            """화면이 쓰는 결과 — 좌표 매칭 · 기본 모드는 점수표, 한 장 찾기는 후보, 엑셀은 파일 속 내용 전부."""
            w = self.w
            if dst.exists():
                with zipfile.ZipFile(dst) as z:                              # core.xml 에는 저장한 시각이 든다
                    return {n: z.read(n) for n in z.namelist() if n != "docProps/core.xml"}
            if hasattr(w, "failed_set"):
                return w._results, w.failed_set, w.classical_refs, w.number_risk
            if hasattr(w, "_score_cache"):
                return dict(w._score_cache._scores)
            return [(c.item.path, c.score) for c in self.said[0][1]]

        def run(self, name: str):
            self.start(name)
            assert [m[0] for m in self.finish()][-1:] in (["done"], ["finished"]), self.said
            return self.result()
    return App()


@pytest.mark.parametrize("code", [53, 64])
@pytest.mark.parametrize("name", WORKERS)
def test_a_short_loss_does_not_change_the_result(app, monkeypatch, name, code):
    """매칭 · 엑셀 저장이 파일을 읽는 **모든 자리**에서 한 번씩 끊겨도 결과가 온전한 때와 같다(엑셀은 그림 · 글자까지)."""
    monkeypatch.setattr(nas_wait, "_PAUSE_S", 0.0)
    whole = app.run(name)
    app.nas.drop(code, each=True)
    assert app.run(name) == whole and whole
    assert sum(lost for *_op, lost in app.nas.log) >= 10
    assert app.nas.swallowed() == []


def test_original_photos_are_waited_for_too(app, monkeypatch):
    """원본 화질 저장은 사진을 칸에 넣을 때 열고, 결과 파일을 쓸 때 **다시** 연다 — 앞에서 끊기면 사진 자리에 파일 이름만
    남고, 뒤에서 끊기면 저장이 통째로 실패했다."""
    monkeypatch.setattr(nas_wait, "_PAUSE_S", 0.0)
    whole = app.run("엑셀 저장(원본)")
    last = len(app.nas.log) - 1
    assert app.nas.log[last][2].endswith(".jpeg")                # 마지막으로 읽는 것이 결과 파일에 넣는 사진이다
    for start in (*app.places(), last - 20, last - 1, last):
        app.nas.drop(64, start, 3)
        assert app.run("엑셀 저장(원본)") == whole


@pytest.mark.parametrize("name", WORKERS)
def test_a_lasting_loss_is_reported(app, soon, name):
    """돌아오지 않으면 빠진 채로 '완료' 라고 하지 않는다 — 실패로 알리고, 엑셀 파일은 남기지 않는다."""
    app.run(name)
    for start in app.places():
        app.nas.drop(53, start, float("inf"))
        t0 = time.monotonic()
        app.start(name)
        (kind, msg), = app.finish()
        assert kind == "failed" and "연결" in msg, (start, app.said)
        assert getattr(app.w, "nas_lost", True)                              # 화면이 다시 시도할지 묻는 표시
        assert time.monotonic() - t0 < 3 and app.nas.tried() <= 16           # 남은 사진을 하나씩 더 해 보지 않는다
        assert "저장" not in name or not list(app.w._dst.parent.glob("*.xlsx"))


@pytest.mark.parametrize("name", WORKERS)
def test_stop_works_while_waiting(app, monkeypatch, name):
    """끊겨서 기다리는 중의 [중지] · 창 닫기 — 오류 창도, 새는 예외도 없이 바로 끝난다.

    창을 닫을 때는 0.5초만 기다린다(``QThread`` 가 도는 채로 지워지면 앱이 강제 종료된다)."""
    monkeypatch.setattr(nas_wait, "_PAUSE_S", 0.5)
    app.run(name)
    for start in app.places():
        app.nas.drop(64, start, float("inf"))
        app.start(name)
        time.sleep(0.5)
        assert app.t.is_alive()                                              # 기다리는 중
        t0 = time.monotonic()
        app.w.stop()
        assert app.finish() == [] and time.monotonic() - t0 < 0.45 and app.nas.tried() <= 16
        _join_workers()


def test_a_stopped_run_does_not_touch_the_next_one(app, monkeypatch):
    """끊긴 채로 [중지] 하고 곧바로 다시 시작했다 — 멈춘 실행이 포기한 것이 새 실행까지 못 기다리게 만들었다."""
    monkeypatch.setattr(nas_wait, "_PAUSE_S", 0.02)
    whole = app.run("좌표 매칭")
    monkeypatch.setattr(nas_wait, "LIMIT_S", 0.6)
    app.nas.drop(53, 0, float("inf"))
    app.start("좌표 매칭")
    time.sleep(0.4)
    app.w.stop()
    app.finish()
    threading.Timer(0.4, app.nas.drop, [64]).start()                         # 새 실행이 기다리는 동안 돌아온다
    assert app.run("좌표 매칭") == whole
