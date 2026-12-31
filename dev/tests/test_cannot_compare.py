"""상대 쪽을 못 읽어 **견줄 수 없던** 사진 — '매치 없음' 과 가른다(현택님이 고르신 것, 2026-12-31).

좌표 · 폴더는 모두 합성이다(값의 근거가 아니라 갈래를 못 박는 시험)."""

import random
from pathlib import Path

import pytest

pytest.importorskip("PyQt6.QtCore")

from aoi_verification.app import coords
from aoi_verification.app.coords import keep_die_frame, resolve_batch
from aoi_verification.app.models.result import CANNOT_FRAME, CANNOT_NO_COORD
from aoi_verification.app.models.slot import ImageItem
from aoi_verification.app.workers import coord_matcher as cm

N = 12


@pytest.fixture(autouse=True)
def _fresh_caches():
    coords.clear_caches()
    yield
    coords.clear_caches()


def camtek(folder: Path, seed: int, *, pitch: bool = True, info: bool = True, off=(0.0, 0.0)) -> list[Path]:
    """합성 Camtek 웨이퍼 — ``pitch=False`` 면 die 크기를 적은 파일이 없다(절대좌표로 떨어진다)."""
    folder.mkdir(parents=True)
    rng = random.Random(seed)
    if pitch:
        (folder / "ProductInfo.ini").write_text(
            "[Geometric]\nDiameter=300000\nCenter_X=150000\nCenter_Y=150000\nXDieIndex=10000\nYDieIndex=10000\n"
            "[General]\nDieStep_X=10000\nDieStep_Y=10000\n", encoding="utf-8")
    out, ini = [], []
    for i in range(N):
        x, y = rng.uniform(60000, 240000) + off[0], rng.uniform(60000, 240000) + off[1]
        p = folder / f"{int(x)}.{int(y)}.c.{i}.1.jpeg"
        p.touch()
        out.append(p)
        ini.append(f"[{p.name}]\nX={x}\nY={y}\nCol={int(x // 10000)}\nRow={int(y // 10000)}\nRecipeNumber=1\nType=0\n")
    if info:
        (folder / "ColorImageGrabingInfo.ini").write_text("".join(ini), encoding="utf-8")
    return out


def conder(folder: Path, like: Path) -> list[Path]:
    """``like``(die 크기를 아는 Camtek 웨이퍼)와 같은 Defect 를 LIVE 파일명으로 적은 Conder 웨이퍼."""
    folder.mkdir(parents=True)
    out = []
    for i, p in enumerate(sorted(like.glob("*.jpeg"))):
        c = coords.resolve(p)
        q = folder / f"JOB_LOT_{folder.name}_{c.col}_{c.row}_{c.x:.0f}_{c.y:.0f}_{i}.jpg"
        q.touch()
        out.append(q)
    return out


def run(slots: dict):
    tasks = [(s, [ImageItem(s, p, "ref") for p in r], [ImageItem(s, p, "val") for p in v])
             for s, (r, v) in slots.items()]
    res: dict = {}
    w = cm.CoordScheduler(tasks, results=res)
    w._score_fallback = lambda slot, refs, vals, done, total: (
        w.classical_refs.update((slot, r.path) for r in refs), done)[1]
    w._run()
    return w, res


def matched(res: dict, slot: str) -> int:
    return sum(1 for (s, _p), v in res.items() if s == slot and v and v[0][1] >= 0)


# -- 웨이퍼 한 장의 die 크기를 못 읽음 ------------------------------------------
def test_one_wafer_without_pitch_does_not_kill_the_others(tmp_path):
    """상대가 Conder 일 때 — 못 읽은 그 한 장만 '좌표 기준이 다름' 이고 나머지는 그대로 맞는다."""
    good, bad = camtek(tmp_path / "ref/W1", 1), camtek(tmp_path / "ref/W2", 2, pitch=False)
    twin = camtek(tmp_path / "twin/W2", 2)
    v1, v2 = conder(tmp_path / "val/W1", good[0].parent), conder(tmp_path / "val/W2", twin[0].parent)
    alone, want = run({"W1": (good, v1)})
    w, res = run({"W1": (good, v1), "W2": (bad, v2)})
    assert matched(want, "W1") == N
    assert {k: v for k, v in res.items() if k[0] == "W1"} == want      # 그 한 장이 없을 때와 값까지 같다
    assert matched(res, "W2") == 0
    assert w.cannot == {("W2", p): CANNOT_FRAME for p in bad}
    assert not w.classical_refs                                         # 사진 유사도로 몰래 넘어가지 않는다


def test_pitchless_wafer_on_the_other_side(tmp_path):
    """큐가 Conder, 후보가 die 크기를 못 읽은 Camtek — 반대로 놓아도 같은 까닭이다."""
    good, bad = camtek(tmp_path / "c/W1", 1), camtek(tmp_path / "c/W2", 2, pitch=False)
    twin = camtek(tmp_path / "twin/W2", 2)
    v1, v2 = conder(tmp_path / "l/W1", good[0].parent), conder(tmp_path / "l/W2", twin[0].parent)
    w, res = run({"W1": (v1, good), "W2": (v2, bad)})
    assert matched(res, "W1") == N and matched(res, "W2") == 0
    assert w.cannot == {("W2", p): CANNOT_FRAME for p in v2}


def test_camtek_only_runs_do_not_change_at_all(tmp_path):
    """양쪽 다 Camtek 이면 예전처럼 전부 절대좌표 — 같은 dict 를 그대로 돌려준다(한 값도 안 바뀐다)."""
    slots = {"W1": (camtek(tmp_path / "ref/W1", 1), camtek(tmp_path / "val/W1", 1, off=(3, -4))),
             "W2": (camtek(tmp_path / "ref/W2", 2, pitch=False), camtek(tmp_path / "val/W2", 2, off=(3, -4)))}
    base = resolve_batch([p for r, v in slots.values() for p in (*r, *v)])
    got, off = keep_die_frame(base, list(slots.values()))
    assert got is base and not off
    assert {c.source for c in base.values()} == {"camtek_abs"}
    w, res = run(slots)
    assert matched(res, "W1") == matched(res, "W2") == N and not w.cannot


def test_camtek_only_slot_in_a_mixed_run_keeps_its_frame(tmp_path):
    """한 실행에 Conder 웨이퍼와 Camtek 웨이퍼가 섞여도, Camtek 끼리인 슬롯의 좌표는 예전 값 그대로다."""
    w1 = camtek(tmp_path / "ref/W1", 1)
    slots = [(w1, conder(tmp_path / "val/W1", w1[0].parent)),
             (camtek(tmp_path / "ref/W2", 2, pitch=False), camtek(tmp_path / "val/W2", 2, off=(3, -4)))]
    base = resolve_batch([p for r, v in slots for p in (*r, *v)])
    got, off = keep_die_frame(base, slots)
    assert not off
    assert all(got[p] == base[p] for side in slots[1] for p in side)
    assert {got[p].source for p in w1} == {"camtek_ini"}


# -- 검증 쪽 좌표를 못 읽음 ----------------------------------------------------
def test_val_wafer_without_coords_is_cannot_not_missed(tmp_path):
    a = (camtek(tmp_path / "ref/W1", 1), camtek(tmp_path / "val/W1", 1))
    b = (camtek(tmp_path / "ref/W2", 2), camtek(tmp_path / "val/W2", 2, info=False))
    w, res = run({"W1": a, "W2": b})
    assert matched(res, "W1") == N
    assert w.cannot == {("W2", p): CANNOT_NO_COORD for p in b[0]}
    assert not w.pool_unknown


def test_partly_unread_val_stays_missed_with_a_count(tmp_path):
    r, v = camtek(tmp_path / "ref/W1", 1), camtek(tmp_path / "val/W1", 1)
    extra = [v[0].parent / f"later{i}.jpeg" for i in range(3)]
    w, _res = run({"W1": (r, v + extra)})
    assert not w.cannot and w.pool_unknown == {"W1": 3}


def test_adr_photos_are_not_counted(tmp_path):
    """KLA ``FrontSideADRImg_*`` 는 Defect 목록에 원래 없는 사진이다 — 못 읽은 것으로 세지 않는다."""
    r, v = camtek(tmp_path / "ref/W1", 1), camtek(tmp_path / "val/W1", 1)
    adr = [v[0].parent / f"FrontSideADRImg_{i}.jpg" for i in range(4)]
    w, _ = run({"W1": (r, v + adr)})
    assert not w.cannot and not w.pool_unknown
    w, _ = run({"W1": (r, adr)})                    # Defect 사진이 한 장도 없는 웨이퍼 — 견줄 것이 없을 뿐 못 읽은 게 아니다
    assert not w.cannot


# -- 엑셀 -----------------------------------------------------------------
def test_excel_says_cannot_apart_from_missed(isolated_cache, tmp_path):
    openpyxl = pytest.importorskip("openpyxl")
    from aoi_verification.app.i18n import ko
    from aoi_verification.app.models.result import FinalResult, MissEntry
    from aoi_verification.app.utils.excel_ref import _cell_lines
    from aoi_verification.app.workers.exporter import ExcelExporter
    res = FinalResult("cross", "AOI-22", "AOI-5", unmatched_refs=[
        MissEntry("W1", "ref", tmp_path / "a.jpg"),
        MissEntry("W2", "ref", tmp_path / "b.jpg", cannot=CANNOT_NO_COORD),
        MissEntry("W3", "ref", tmp_path / "c.jpg", cannot=CANNOT_FRAME),
        MissEntry("W4", "ref", tmp_path / "d.jpg"),
        MissEntry("W5", "val", tmp_path / "e.jpg", cannot=CANNOT_NO_COORD)], pool_unknown={("ref", "W4"): 31})
    ExcelExporter(res, dst_path=tmp_path / "o.xlsx", template_path=tmp_path / "none.xlsx").run()
    ws = openpyxl.load_workbook(tmp_path / "o.xlsx", rich_text=True)[ko.SHEET_UNMATCHED]
    got = {}
    for r in range(3, 8):
        cell = ws[f"C{r}"] if "e.jpg" in str(ws[f"D{r}"].value) else ws[f"D{r}"]
        got[str(ws[f"B{r}"].value)] = (str(cell.value).split("\n")[0], cell.comment.text)
        assert _cell_lines(cell.value)[0].endswith(".jpg")       # 이전 엑셀로 다시 넣어도 첫 줄은 사진 이름이다
    assert got == {"W1": ("매치 없음", ko.NOTE_UNMATCHED),
                   "W2": ("비교 못 함 · 검증 좌표 없음",) * 2,
                   "W3": ("비교 못 함 · 좌표 기준이 다름",) * 2,
                   "W4": ("매치 없음 · 검증 31장 자리 모름", ko.NOTE_UNMATCHED),
                   "W5": ("비교 못 함 · 기준 좌표 없음",) * 2}
