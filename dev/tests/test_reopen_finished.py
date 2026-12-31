"""끝낸 검증 다시 열기(현택님 2026-12-31) — 받은 자료로 진짜 검증을 끝까지 돌리고, 앱을 껐다 켜서 다시 연다.

못 박는 것: 다시 연 결과에서 저장한 엑셀은 처음 저장한 엑셀과 **칸 · 그림까지 같다**.  그 사이 파일이 바뀌었으면
열지 않고 까닭을 말하고, 마치지 못한 검증의 이어하기는 건드리지 않는다.
"""
from __future__ import annotations

import gzip
import importlib.util
import json
import os
import re
import shutil
import threading
import time
import zipfile
from pathlib import Path

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
pytest.importorskip("PyQt6.QtWidgets")
pytest.importorskip("cv2")

from aoi_verification.app.models import session as session_mod     # noqa: E402
from aoi_verification.app.ui import finished_flow as ff            # noqa: E402
from aoi_verification.app.ui import main_window as mw              # noqa: E402
from aoi_verification.app.ui.widgets import sheet_host as sheets   # noqa: E402

ROOT = Path(__file__).resolve().parents[2]
SRC = ROOT / "dev" / "좌표 확인" / "화면시프트(T254 FS UBM)" / "Camtek_TSC-FS"
WAFERS = ("27125672EWF0", "27125635EWH1")


def _samples():
    spec = importlib.util.spec_from_file_location("app_samples", ROOT / "scripts" / "internal" / "app_samples.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


@pytest.fixture(scope="module")
def lots(tmp_path_factory):
    """같은 웨이퍼 두 장을 세 번 찍은 LOT — 기준 · 검증 · 검증 2.  검증 쪽은 몇 장이 빠지고 더 있다."""
    s, root = _samples(), tmp_path_factory.mktemp("lots")
    for name in WAFERS:
        a = s.wafer(SRC / name, root / "ref" / name, 7)
        s.scan_tiles(a, s._spots(a, 3))
        for k, lot in enumerate(("val", "val2"), start=1):
            b = s.wafer(SRC / name, root / lot / name, 8, again=k)
            min(b.glob("*.c.*")).unlink()
            ini = b / "ColorImageGrabingInfo.ini"
            ini.write_text(re.sub(r"^((?:Fault)?X)=([\d.]+)$", lambda m: f"{m[1]}={float(m[2]) + 6.5 * k}",
                                  ini.read_text(encoding="utf-8"), flags=re.M), encoding="utf-8")
        for lot in ("ref", "val", "val2"):
            (root / lot / name / "WaferInfo.ini").write_text(f"[AutoCycleInfo]\nActiveSlot={len(name)}\n")
    # KLA 와 Camtek 이 찍은 같은 LOT — 웨이퍼 둘(좌표 보정 · KLA 폴더 이름이 걸린다)
    pair = ROOT / "dev" / "좌표 확인" / "KLA_Camtek(TB500 RDL4)" / "LSU"
    for w in sorted((pair / "Camtek").iterdir())[:2]:
        kla = next(p.parent for p in sorted((pair / "KLA").rglob("*"))
                   if p.is_file() and f'"{w.name}"' in p.read_text(encoding="utf-8", errors="replace"))
        s.wafer(w, root / "camtek" / w.name, 99, again=1)
        s.wafer(kla, root / "kla" / kla.name, 99)
    return root


@pytest.fixture
def folders(lots, tmp_path):
    shutil.copytree(lots, tmp_path / "lots")
    return tmp_path / "lots"


class App:
    """창 하나 — 사람이 누르는 순서대로 누른다."""

    def __init__(self, qapp, monkeypatch):
        self.qapp, self.said, self.mp = qapp, [], monkeypatch
        monkeypatch.setattr(mw.MainWindow, "_start_backend_import_async", lambda self: None)
        monkeypatch.setattr(sheets, "info", lambda _p, title, body, *a, **k: self.said.append((title, body)))
        monkeypatch.setattr(sheets, "warn", lambda _p, title, body, *a, **k: self.said.append((title, body)))
        monkeypatch.setattr(sheets, "choose", lambda *a, **k: None)
        monkeypatch.setattr(sheets, "ask_open_saved", lambda *a, **k: None)
        monkeypatch.setattr(sheets, "run", self._sheet)
        self.win = mw.MainWindow()
        self.win._on_backend_loaded()
        self.setup = self.win._setup_page

    def _sheet(self, dlg, **_k):
        from PyQt6.QtWidgets import QDialog
        kind = type(dlg).__name__
        self.said.append((kind, ""))
        if kind == "SaveNameDialog":
            dlg._chosen = self.save_as
        return QDialog.DialogCode.Accepted

    def wait(self, ok, what: str, s: float = 60):
        end = time.monotonic() + s
        while not ok():
            assert time.monotonic() < end, f"기다리다 멈춤: {what} · 창이 한 말 {self.said}"
            self.qapp.processEvents()
            time.sleep(0.002)

    def page(self):
        return self.win._going_to or self.win._stack.currentWidget()

    def put(self, ref, *vals):
        s = self.setup
        s.ref_path_edit.setText(str(ref))
        s.val_path_edit.setText(str(vals[0]))
        s.ref_machine_edit.setText("AOI-22")
        s.val_machine_edit.setText("AOI-5")
        for k, v in enumerate(vals[1:], start=6):
            s._add_val_row(str(v), f"AOI-{k}")
        s._validate()

    def finish(self, folders, *vals, cross=False, ref="ref"):
        """폴더 넣기 → 시작 → 두 장 빼고 고르기 → 매칭 → 검토에서 한 줄 '매치 없음' → 결과."""
        w = self.win
        self.put(folders / ref, *(folders / v for v in vals or ("val",)))
        if cross:
            self.setup._cross_switch.setChecked(True)
        self.setup._on_start()
        self.wait(lambda: self.page() is w._select_page, "선별")
        self._pick(skip=2)
        self.wait(lambda: self.page() is w._match_review_page, "검토")
        self._review()
        while cross and self.page() is not w._result_page:
            self.wait(lambda: self.page() in (w._select_page, w._result_page), "2차 선별")
            if self.page() is w._result_page:
                break
            self._pick(skip=0)
            self.wait(lambda: self.page() in (w._match_review_page, w._result_page), "2차 검토")
            if self.page() is w._match_review_page:
                self._review(mark=False)
        self.wait(lambda: self.page() is w._result_page, "결과")
        self.kept()

    def _pick(self, skip: int):
        st = self.win._select_page.get_state()
        items = list(st.queue)
        for k, it in enumerate(items):
            pool = st.excluded if k < skip else st.targets
            pool.setdefault(it.slot, []).append(it)
            st.history.append(("exclude" if k < skip else "verify", it))
        st.queue.clear()
        self.win._select_page.finished.emit()

    def _review(self, mark=True):
        page = self.win._match_review_page
        rows = page.all_matches()
        if mark and rows:
            page._unmatched_keys.add(rows[0].key)
        page._on_done()

    def kept(self):
        self.wait(lambda: self.win._keep_call is None, "기록 남기기")

    def save(self, name: str) -> Path:
        """[엑셀로 저장] — 이름 창에 ``name`` 을 적은 것처럼."""
        page = self.win._result_page
        self.save_as = name
        done = []
        page.saved.connect(lambda: done.append(1))
        page._on_export()
        self.wait(lambda: done, "엑셀 저장", 120)
        self.kept()
        return page._save_path

    def close(self):
        self.win._close_without_asking = True
        self.win.close()
        self.win.deleteLater()

    def band(self) -> str:
        """띠에 보이는 글 — 안 보이면 빈 글."""
        s = self.setup
        return "" if s._resume_bar.isHidden() else s._resume_text.text()

    def reopen(self):
        self.setup._reopen_btn.click()
        self.wait(lambda: self.win._reopen_call is None, "다시 열기")


@pytest.fixture
def start(styled_qapp, monkeypatch, tmp_path):
    apps = []
    (tmp_path / "결과").mkdir()
    monkeypatch.setattr(mw.paths, "results_dir", lambda: tmp_path / "결과")

    def new() -> App:
        if apps:
            apps[-1].close()
        apps.append(App(styled_qapp, monkeypatch))
        return apps[-1]
    yield new
    apps[-1].close()


def _parts(xlsx: Path) -> dict:
    """엑셀 속 파일 이름 → 바이트.  만든 때만 뺀다."""
    with zipfile.ZipFile(xlsx) as z:
        return {n: z.read(n) for n in z.namelist() if n != "docProps/core.xml"}


def _facts(win) -> dict:
    """되살아나야 하는 것 — 결과 화면과 그 뒤가 읽는 값."""
    r = win._result_page._result
    snap = win._stage1_a_snapshot
    return {
        "매치": r.matches, "매치 없음": r.unmatched_refs, "호기": (r.ref_machine, r.val_machine),
        "뺀 사진": {k: v for k, v in snap["excluded"].items() if v}, "고른 사진": dict(snap["targets"]),
        "보정": win._coord_offset, "Notch": win._notch_dirs, "허용 오차": win._input.coord_tolerance,
        "표시": win._reviewed_unmatched_keys, "후보": win._match_page._fast_results,
        "좌표": win._match_page._match_coords, "양방향": (win._cross_stage, win._b_kept, win._b_misses),
        "KLA": (win._kla_folders, win._slot_meta_ref, win._slot_meta_val), "슬롯 번호": r.slot_numbers,
        "이름": win._result_page._target_path.name, "제목 칸": win._result_page._title_fields,
    }


def _review(win) -> dict:
    """[검토 화면으로] 를 눌렀을 때 그 화면이 받는 것 — 줄 · 표시 · 후보 · 좌표 · 장비별 줄."""
    win._reenter_review()
    page = win._match_review_page
    return {"줄": page.all_matches(), "표시": page.unmatched_keys(),
            "점수": win._match_page._score_cache.dump(10**6), **{a: getattr(page, a) for a in ("_candidates_by_ref", "_val_pool", "_match_coords", "_lanes",
                                             "_slot_numbers", "_tolerance", "_coord_mode")}}


RUNS = {"한 방향": (("val",), False), "교차검증": (("val",), True),
        "여러 장비": (("val", "val2"), False), "여러 장비 교차검증": (("val", "val2"), True),
        "KLA": (("camtek",), False), "유사도 매치": (("val",), False)}


@pytest.mark.parametrize("kind", RUNS)
def test_reopened_result_saves_the_same_excel(start, folders, kind):
    vals, cross = RUNS[kind]
    a = start()
    ref = "kla" if kind == "KLA" else "ref"
    if kind == "유사도 매치":
        a.setup.legacy_group.set_current_key("basic")
        a.setup.legacy_switch.setChecked(True)
        a.setup.slider.setValue(30)
    a.finish(folders, *vals, cross=cross, ref=ref)
    assert bool(a.win._result_page._result.kla_folders) == (kind == "KLA")
    a.win._coord_offset = (87.25, -91.5)          # 매칭 전용 값도 함께 남는지
    a.win._notch_dirs = ((str(folders / "ref"), "right"), (str(folders / "val"), "down"))
    a.win._result_page.unmatched_original_chk.setChecked(True)
    first = _parts(a.save("그때 이름.xlsx"))       # 시트 이름이 파일 이름을 따라가 같은 이름으로 견준다
    was, n = _facts(a.win), a.win._result_page._result
    assert n.matches and n.unmatched_refs and was["뺀 사진"], "비어 있으면 되살아났는지 볼 수 없다"
    assert was["양방향"][0] == ("B" if cross else "")

    rail = a.win._rail._criteria
    review = _review(a.win)
    assert review["줄"] and any((review["_candidates_by_ref"] or review["_lanes"][-1]["candidates_by_ref"]).values())

    b = start()                                    # 앱을 껐다 켬
    b.setup.legacy_switch.setChecked(False)        # 지금 화면의 방식이 달라도 그때 방식으로 열린다
    b.put(folders / ref, *(folders / v for v in vals))
    m, u = (sum(len(x) for x in part) for part in zip(*(
        (r.matches, r.unmatched_refs) for r in (a.win._multi_all_results() if len(vals) > 1 else [n]))))
    when = time.strftime("%m-%d")
    assert re.fullmatch(rf"{when} \d\d:\d\d 에 끝낸 검증 · 매치 {m} · 매치 없음 {u}", b.band())
    b.reopen()
    assert b.page() is b.win._result_page, b.said
    assert _facts(b.win) == was
    assert b.win._rail._criteria == rail
    assert not b.win._result_page.has_unsaved_result(), "저장해 둔 결과를 그냥 닫는데 '저장 안 한 결과' 라고 묻는다"
    again = _parts(b.save("그때 이름.xlsx"))
    assert sorted(first) == sorted(again)
    assert [n for n in first if first[n] != again[n]] == []
    assert any(n.startswith("xl/media/") for n in first)
    assert _review(b.win) == review


def _records() -> list:
    return sorted((session_mod.session_path().parent / "finished").glob("*"))


def test_one_row_can_be_fixed_after_reopening(start, folders):
    """검토로 돌아가 한 줄만 고쳐 다시 저장한다 — 표시 · 후보 · 뺀 사진이 그때 그대로 있어야 된다."""
    a = start()
    a.finish(folders)
    n_match, n_miss = (len(x) for x in (a.win._result_page._result.matches, a.win._result_page._result.unmatched_refs))
    rows = a.win._match_review_page.all_matches()
    marked = a.win._match_review_page.unmatched_keys()
    cands = a.win._match_page.build_candidates_by_ref(rows)

    b = start()
    b.put(folders / "ref", folders / "val")
    b.reopen()
    b.win._result_page.review_btn.click()
    page = b.win._match_review_page
    assert b.page() is page
    assert page.all_matches() == rows and page.unmatched_keys() == marked and len(marked) == 1
    assert b.win._match_page.build_candidates_by_ref(rows) == cands and any(cands.values())
    page._unmatched_keys.clear()                    # '매치 없음' 을 도로 매치로
    page._on_done()
    assert b.page() is b.win._result_page
    r = b.win._result_page._result
    assert (len(r.matches), len(r.unmatched_refs)) == (n_match + 1, n_miss - 1)
    assert b.win._result_page.has_unsaved_result(), "고친 뒤에는 저장 안 한 결과다"
    b.kept()

    c = start()                                     # 고친 것도 다시 열린다
    c.put(folders / "ref", folders / "val")
    assert f"매치 {n_match + 1} · 매치 없음 {n_miss - 1}" in c.band()
    c.reopen()
    assert c.win._result_page._result.matches == r.matches


def test_reopen_then_back_to_select_keeps_what_was_left_out(start, folders, monkeypatch):
    from PyQt6.QtWidgets import QMessageBox
    a = start()
    a.finish(folders)
    was = _facts(a.win)
    b = start()
    b.put(folders / "ref", folders / "val")
    b.reopen()
    b.win._reenter_review()
    monkeypatch.setattr(sheets, "ask", lambda *a, **k: QMessageBox.StandardButton.Yes)
    b.win._back_to_select()
    assert b.page() is b.win._select_page
    left = {k: v for k, v in b.win._select_page.get_state().excluded.items() if v}
    assert left == was["뺀 사진"]
    assert not b.win._reopened, "여기서부터는 보통 실행이다"
    b._pick(skip=0)
    b.wait(lambda: b.page() is b.win._match_review_page, "검토")


def test_pairs_confirmed_in_unmatched_review_come_back(start, folders):
    from aoi_verification.app.models.result import MatchResult
    a = start()
    a.finish(folders)
    page = a.win._result_page
    miss = page._result.unmatched_refs[0]
    val = next(iter(a.win._scan.slots[miss.slot].val_images)).path
    page._result.matches.append(MatchResult(miss.slot, miss.path, val, 0.5))
    page._result.unmatched_refs.remove(miss)
    page.result_edited.emit(list(page._result.matches), list(page._result.unmatched_refs))
    a.kept()
    b = start()
    b.put(folders / "ref", folders / "val")
    b.reopen()
    r = b.win._result_page._result
    assert sorted(m.key for m in r.matches) == sorted(m.key for m in page._result.matches)
    assert miss not in r.unmatched_refs


CHANGES = {
    "사진이 없어짐": (lambda f: next((f / "val").rglob("*.c.*")).unlink(), "없어짐 1"),
    "사진이 바뀜": (lambda f: next((f / "ref").rglob("*.c.*")).write_bytes(b"x"), "바뀜 1"),
    "고친 때만 바뀜": (lambda f: os.utime(next((f / "ref").rglob("*.c.*")), (1, 1)), "바뀜 1"),
    "정보파일이 바뀜": (lambda f: os.utime(f / "val" / WAFERS[0] / "ColorImageGrabingInfo.ini", (1, 1)), "바뀜 1"),
    "Scan 사진이 없어짐": (lambda f: next((f / "ref").rglob("*.t.*")).unlink(), "바뀜 1"),
    "사진이 새로 생김": (lambda f: shutil.copy(p := next((f / "val").rglob("*.c.*")), p.with_name("1.2.c.9.1.jpeg")),
                     "새로 생김 1"),
    "웨이퍼가 통째로 없어짐": (lambda f: shutil.rmtree(f / "val" / WAFERS[0]), "없어짐"),
}


@pytest.mark.parametrize("what", CHANGES)
def test_changed_files_are_not_opened(start, folders, what):
    a = start()
    a.finish(folders)
    b = start()
    change, says = CHANGES[what]
    change(folders)
    b.put(folders / "ref", folders / "val")
    b.said.clear()
    b.reopen()
    assert b.page() is b.setup and b.win._result_page._result is None
    (title, body), = b.said
    assert title == "다시 열 수 없습니다" and says in body and "예: " in body
    assert b.setup.start_btn.isEnabled(), "새로 검증은 할 수 있어야 한다"


def test_leftovers_from_explorer_and_excel_are_not_changes(start, folders):
    a = start()
    a.finish(folders)
    for name in ("Thumbs.db", "desktop.ini", "~$결과.xlsx", "메모.xlsx"):
        (folders / "val" / WAFERS[0] / name).write_bytes(b"x")
    b = start()
    b.put(folders / "ref", folders / "val")
    b.reopen()
    assert b.page() is b.win._result_page, b.said


def test_a_dropped_server_is_not_called_a_change(start, folders):
    """잠깐 안 보이는 서버를 '없어졌다' 고 하지 않는다 — 이어지면 다시 눌러 열 수 있다."""
    a = start()
    a.finish(folders)
    b = start()
    b.put(folders / "ref", folders / "val")
    folders.rename(folders.with_name("끊김"))
    b.said.clear()
    b.reopen()
    assert "서버 연결" in b.said[0][1] and b.page() is b.setup
    folders.with_name("끊김").rename(folders)
    assert b.band()
    b.reopen()
    assert b.page() is b.win._result_page


def test_slot_number_lost_to_a_blink_is_not_written_as_empty(start, folders, monkeypatch):
    """지문을 본 바로 뒤에 서버가 끊겨 슬롯 번호를 못 읽었으면 열지 않는다 — 번호 빠진 엑셀이 된다."""
    a = start()
    a.finish(folders)
    assert a.win._result_page._result.slot_numbers
    b = start()
    b.put(folders / "ref", folders / "val")
    b.said.clear()
    with monkeypatch.context() as m:
        m.setattr(ff, "slot_numbers_of", lambda *a: {})
        b.reopen()
    assert "서버 연결" in b.said[0][1] and b.page() is b.setup
    b.reopen()
    assert b.win._result_page._result.slot_numbers == a.win._result_page._result.slot_numbers


def test_band_of_the_previous_folder_cannot_be_pressed(start, folders):
    """폴더를 고친 뒤 확인이 끝나기 전 — 띠는 아직 앞 폴더 것이다.  눌러도 앞 폴더의 결과를 열지 않는다."""
    a = start()
    a.finish(folders)
    b = start()
    b.put(folders / "ref", folders / "val")
    b.setup.val_path_edit.setText(str(folders / "val2"))       # 아직 `_validate` 전
    b.setup._reopen_btn.click()
    assert b.win._reopen_call is None


def test_everything_the_review_reads_is_kept():
    """검토 · 결과가 읽는 MatchPage 상태를 새로 더하고 RUN_ATTRS 에 안 적으면 다시 연 화면에서 조용히 빠진다."""
    import ast
    import inspect
    import textwrap
    from aoi_verification.app.ui.pages.match_page import MatchPage
    for fn in (MatchPage.review_context, MatchPage.build_candidates_by_ref, MatchPage.get_state):
        tree = ast.parse(textwrap.dedent(inspect.getsource(fn)))
        read = {n.attr for n in ast.walk(tree) if isinstance(n, ast.Attribute)
                and isinstance(n.value, ast.Name) and n.value.id == "self"}
        assert read <= set(MatchPage.RUN_ATTRS), fn.__name__


def test_other_folders_or_extract_mode_have_no_band(start, folders):
    a = start()
    a.finish(folders)
    b = start()
    b.put(folders / "ref", folders / "val2")
    assert b.band() == ""
    b.put(folders / "ref", folders / "val")
    assert b.band()
    b.setup.set_extract_mode(True)
    b.setup._validate()
    assert b.band() == ""


def test_unfinished_run_is_neither_overwritten_nor_deleted(start, folders):
    """마치지 못한 다른 검증이 있을 때 끝낸 검증을 열고 · 고치고 · 저장하고 · 나와도 이어하기가 그대로다."""
    a = start()
    a.finish(folders)
    session_mod.save(session_mod.SessionState(ref_root="//s/기준", val_root="//s/검증", stage="stage1", threshold=0.4))
    left = session_mod.session_path().read_bytes()
    b = start()
    b.win._maybe_resume()
    assert b.band().startswith("마치지 못한 검증")
    b.put(folders / "ref", folders / "val")
    assert "끝낸 검증" in b.band() and not b.setup._resume_load_btn.isVisibleTo(b.setup._resume_bar)
    b.setup.val_path_edit.setText(str(folders / "val2"))
    b.setup._validate()
    assert b.band().startswith("마치지 못한 검증"), "폴더를 바꾸면 돌아와야 한다"
    b.put(folders / "ref", folders / "val")
    b.reopen()
    b.win._autosave()
    b.win._reenter_review()
    b.win._autosave()
    b.win._match_review_page._on_done()
    b.save("고침.xlsx")
    b.win._new_session()
    assert session_mod.session_path().read_bytes() == left
    b.setup.val_path_edit.setText(str(folders / "val2"))
    b.setup._validate()
    b.setup._resume_load_btn.click()
    assert b.setup.ref_path_edit.text() == "//s/기준"


def _rewrite(head=None, body=None) -> None:
    p, = _records()
    with gzip.open(p, "rt", encoding="utf-8") as f:
        h, d = json.loads(f.readline()), f.readline()
    with gzip.open(p, "wt", encoding="utf-8") as f:
        f.write(json.dumps({**h, **(head or {})}) + "\n" + (d if body is None else body))


@pytest.mark.parametrize("head", [{"format": 0}, {"keys": ["옛것"]}, {"shape": {"SetupInput": ["없는 칸"]}},
                                  {"shape": {"없는 종류": []}}])
def test_record_of_another_app_version_is_logged_and_hidden(start, folders, caplog, head):
    a = start()
    a.finish(folders)
    _rewrite(head)
    caplog.clear()
    b = start()
    b.put(folders / "ref", folders / "val")
    b.setup._validate()
    assert b.band() == ""
    said = [r for r in caplog.records if "끝낸 검증 기록을 쓰지 않습니다" in r.getMessage()]
    assert len(said) == 1, "로그는 남기되 폴더를 확인할 때마다 쌓지 않는다"


def test_broken_record_never_stops_the_app(start, folders):
    a = start()
    a.finish(folders)
    _rewrite(body="{깨짐")
    b = start()
    b.put(folders / "ref", folders / "val")
    b.said.clear()
    b.reopen()
    assert "읽지 못했습니다" in b.said[0][1] and b.page() is b.setup
    _records()[0].write_bytes(b"\x00" * 50)
    b.setup._validate()
    assert b.band() == "" and b.setup.start_btn.isEnabled()


@pytest.mark.parametrize("where", ["save_finished", "take_prints"])
def test_full_disk_or_dead_server_does_not_stop_the_run(start, folders, monkeypatch, where):
    def broke(*_a, **_k):
        raise OSError(28, "No space left on device")
    monkeypatch.setattr(session_mod, where, broke)
    a = start()
    a.finish(folders)
    assert a.page() is a.win._result_page and _records() == []
    assert not a.win._result_page.is_kept(), "안 남았는데 '다시 열 수 있습니다' 라고 말하면 안 된다"
    assert a.save("그래도.xlsx").exists()


def test_photos_changed_while_the_result_is_open_are_still_caught(start, folders):
    """지문은 끝낸 그때 한 번만 뜬다 — 저장할 때 다시 뜨면 그 사이 바뀐 사진이 '그대로' 가 된다."""
    a = start()
    a.finish(folders)
    os.utime(next((folders / "ref").rglob("*.c.*")), (1, 1))
    a.save("나중.xlsx")
    b = start()
    b.put(folders / "ref", folders / "val")
    b.said.clear()
    b.reopen()
    assert "바뀜 1" in b.said[0][1]


def test_late_answer_after_stop_is_thrown_away(start, folders, monkeypatch):
    a = start()
    a.finish(folders)
    b = start()
    b.put(folders / "ref", folders / "val")
    real, go = session_mod.take_prints, threading.Event()
    monkeypatch.setattr(session_mod, "take_prints", lambda d: go.wait(10) and real(d))
    b.setup._reopen_btn.click()
    call = b.win._reopen_call
    assert b.win._loading.isVisibleTo(b.win)
    b.win._on_loading_cancel()                      # [중지]
    go.set()
    assert call.wait(5000)
    for _ in range(20):
        b.qapp.processEvents()
    assert b.page() is b.setup and b.win._input is None


def test_closing_while_reading_is_quiet(start, folders, monkeypatch):
    a = start()
    a.finish(folders)
    b = start()
    b.put(folders / "ref", folders / "val")
    real, go = session_mod.take_prints, threading.Event()
    monkeypatch.setattr(session_mod, "take_prints", lambda d: go.wait(10) and real(d))
    b.setup._reopen_btn.click()
    call = b.win._reopen_call
    b.close()
    go.set()
    assert call.wait(5000)
    b.qapp.processEvents()
    assert b.win._input is None


def test_closing_right_after_saving_still_keeps_the_name(start, folders):
    a = start()
    a.finish(folders)
    page = a.win._result_page
    a.save_as, done = "바로 닫음.xlsx", []
    page.saved.connect(lambda: done.append(1))
    page._on_export()
    a.wait(lambda: done, "저장", 120)
    b = start()                                     # 기다리지 않고 창을 닫는다
    b.put(folders / "ref", folders / "val")
    b.reopen()
    assert b.win._result_page._target_path.name == "바로 닫음.xlsx"


def test_unsaved_result_that_is_kept_is_not_called_lost(start, folders, monkeypatch):
    """기록이 남은 결과는 닫거나 새로 시작해도 다시 열린다 — '사라집니다' 라고 하지 않는다."""
    from PyQt6.QtWidgets import QMessageBox
    a = start()
    a.finish(folders)
    a.win._close_without_asking, asked = False, []
    monkeypatch.setattr(sheets, "choose", lambda _p, _t, body, *a, **k: asked.append(body) or "keep")
    monkeypatch.setattr(sheets, "ask", lambda _p, _t, body, *a, **k: asked.append(body) or QMessageBox.StandardButton.No)
    a.win._confirm_close()
    a.win._result_page._on_new_session()
    a.win._result_page.set_kept(False)
    a.win._confirm_close()
    a.win._result_page._on_new_session()
    assert ["다시 열 수 있습니다" in t for t in asked] == [True, True, False, False]
    assert ["사라" in t for t in asked] == [False, False, True, True]


def test_overwriting_the_old_excel_is_asked(start, folders):
    a = start()
    a.finish(folders)
    a.save("메모함.xlsx")
    b = start()
    b.put(folders / "ref", folders / "val")
    b.reopen()
    b.said.clear()
    b.save("메모함.xlsx")
    assert ("SaveNameDialog", "") in b.said, "며칠 전에 저장한 파일을 묻지 않고 덮었다"


def test_equipment_switch_and_export_do_not_change_the_finished_time(start, folders):
    a = start()
    a.finish(folders, "val", "val2")
    when = a.win._finished_run["when"]
    a.win._on_equip_requested(1)
    a.save("둘.xlsx")
    assert a.win._finished_run["when"] == when


def test_old_records_are_cleared(tmp_path, monkeypatch):
    monkeypatch.setattr(session_mod, "KEEP_FINISHED", 3)
    session_mod.save(session_mod.SessionState(ref_root="그대로"))
    for i in range(6):
        session_mod.save_finished([f"/r{i}", "/v"], {}, session_mod.Pack({}), None, {}, [])
        os.utime(session_mod.finished_path([f"/r{i}", "/v"]), (1000 + i, 1000 + i))
    assert _records() == sorted(session_mod.finished_path([f"/r{i}", "/v"]) for i in (3, 4, 5))
    monkeypatch.setattr(session_mod, "KEEP_FINISHED_BYTES", 1)
    session_mod.save_finished(["/r0", "/v"], {}, session_mod.Pack({}), None, {}, [])
    assert _records() == [session_mod.finished_path(["/r0", "/v"])], "방금 쓴 것은 늘 남는다"
    assert session_mod.load().ref_root == "그대로"


def test_unknown_values_are_refused_not_dropped():
    class New:
        pass
    with pytest.raises(TypeError, match="New"):
        session_mod.Pack({}).put([{"a": (New(),)}])


def test_record_holds_no_pictures(start, folders):
    a = start()
    a.finish(folders)
    p, = _records()
    assert p.stat().st_size < 40_000
    assert p.is_relative_to(session_mod.paths.cache_root()), "앱 폴더 안이면 업데이트 때 사라진다"
