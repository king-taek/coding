"""덜 복사된 웨이퍼 — 선별 화면 위 한 줄과 [다시 확인] · [이 웨이퍼 빼기] · [폴더 열기](현택님이 고르신 것, 2026-12-31)."""

import time
from collections import Counter
from pathlib import Path

import pytest

pytest.importorskip("PyQt6.QtWidgets")
pytest.importorskip("PIL.Image")

from aoi_verification.app import config, i18n
from aoi_verification.app.coords import camtek_ini, kla_info
from aoi_verification.app.models.slot import ImageItem, is_ignored_name
from aoi_verification.app.ui import main_window as mw
from aoi_verification.app.ui.pages.select_page import Stage1State
from aoi_verification.app.ui.pages.setup_page import SetupInput
from aoi_verification.app.utils.prefs import AutomationLevel
from aoi_verification.app.workers import wafer_gaps as wg

from .test_cannot_compare import N, camtek
from .test_reread_flow import lot, real_photos, spin, win  # noqa: F401 — win 은 픽스처

KO = i18n.KO
ROOT = Path(__file__).resolve().parents[2]


# -- 세는 규칙 -----------------------------------------------------------------
def test_received_folders_say_nothing_unless_photos_are_missing():
    """받은 자료 전부 — 온전한 폴더에서는 한 번도 뜨지 않는다.  뜨는 것은 몇 장만 골라 받은 견본과 끊긴 KLA 둘뿐이다."""
    n, kinds = Counter(), Counter()
    for top in ("dev", "docs"):
        for f in (ROOT / top).rglob("사진목록.txt"):
            d = f.parent
            names = [s.strip() for s in f.read_text(encoding="utf-8").splitlines() if s.strip() and s[0] != "#"]
            paths = tuple(d / x for x in names if config.CONFIG.is_image(x) and not is_ignored_name(x))
            gap = wg._gap(wg.Look(d.name, "ref", d.name, d, paths=paths), d, paths)
            kind = "Camtek" if camtek_ini.has_ini(d) else "KLA" if kla_info.listed_photos(d) else "없음"
            n[kind] += 1
            if gap:
                kinds[kind, gap.kind] += 1
    assert kinds == {("Camtek", wg.SHORT): 9, ("KLA", wg.SHORT): 2, ("KLA", wg.CUT): 2}
    assert n["Camtek"] >= 92 and n["KLA"] >= 49 and n["없음"] > 0


def _kla(folder: Path, names, *, end=True, have=None):
    folder.mkdir(parents=True)
    rows = "".join(f"TiffFileName {n};\nDefectList\n 1 1 1 1 1 0 0;\n" for n in names)
    (folder / "x.001").write_text(f'WaferID "{folder.name}";\nDiePitch 1 1;\n{rows}' + ("EndOfFile;" if end else ""),
                                  encoding="utf-8")
    return tuple(folder / n for n in (names if have is None else have))


def test_kla_small_differences_are_not_said(tmp_path):
    names = [f"p{i}.jpg" for i in range(20)]
    for k, (missing, end, want) in enumerate([(0, True, None), (2, True, None), (3, True, wg.SHORT),
                                              (0, False, wg.CUT)]):
        d = tmp_path / f"K{k}"
        got = wg._gap(wg.Look("K", "val", "K", d), d, _kla(d, names, end=end, have=names[missing:]))
        assert (got.kind if got else None) == want, (missing, end)
    empty = tmp_path / "E" / "D_L_59295774EWF1.001"           # 빈 정보파일(LSU 에서 본 것)
    empty.parent.mkdir()
    empty.write_text("", encoding="utf-8")
    assert wg._gap(wg.Look("E", "val", "E", empty.parent), empty.parent, ()).kind == wg.CUT


def test_unreachable_folder_is_not_called_missing(tmp_path, monkeypatch):
    """서버가 끊긴 것을 '폴더 없음' 이라고 하지 않는다 — 스캔 때 안 보였는데 지금 있는 폴더도 그렇다."""
    root = tmp_path / "val"
    real_photos(camtek(root / "W1", 1))
    look = wg.Look("W1", "val", "W1", None, root, ())
    known = {root: frozenset()}
    assert [g.kind for g in wg.survey([look], known).gaps] == [wg.UNREAD]
    gone = wg.Look("W9", "val", "W9", None, root, ())
    assert [g.kind for g in wg.survey([gone], known).gaps] == [wg.NO_FOLDER]
    real = wg.os.scandir

    def cut(p="."):
        if str(p).startswith(str(root)):
            raise OSError(5, "끊김")
        return real(p)
    monkeypatch.setattr(wg.os, "scandir", cut)
    here = wg.Look("W1", "val", "W1", root / "W1", root, ())
    assert [g.kind for g in wg.survey([gone, here], known, gather=True).gaps] == [wg.UNREAD, wg.UNREAD]


# -- 빼기 · 다시 넣기(선별 상태) -----------------------------------------------------
def _items():
    return [ImageItem(s, Path(f"/r/{s}/{i}.jpg"), "ref") for s in ("A", "B", "C") for i in range(3)]


def _pick(st, action, it):
    st.queue.remove(it)
    (st.targets if action == "verify" else st.excluded).setdefault(it.slot, []).append(it)
    st.history.append((action, it))


def test_drop_and_put_back_is_exact():
    its = _items()
    st = Stage1State(queue=list(its), targets={}, excluded={})
    _pick(st, "verify", its[0])
    _pick(st, "exclude", its[3])
    before = (list(st.queue), {k: list(v) for k, v in st.targets.items()}, {k: list(v) for k, v in st.excluded.items()},
              list(st.history))
    st.drop("B")
    assert all(it.slot != "B" for it in st.queue) and "B" not in st.excluded
    st.undrop("B")
    assert (st.queue, st.targets, st.excluded, st.history) == before


def test_undo_skips_the_dropped_wafer_and_ends():
    its = _items()
    st = Stage1State(queue=list(its), targets={}, excluded={})
    _pick(st, "verify", its[0])          # A
    _pick(st, "verify", its[3])          # B
    st.drop("B")
    assert st.undo() and st.queue[0] is its[0]          # B 를 건너뛰고 A 를 되돌린다
    assert not st.undo()                                # 남은 기록은 뺀 웨이퍼의 것뿐 — 끝난다
    st.undrop("B")
    assert st.targets["B"] == [its[3]] and st.undo() and st.queue[0] is its[3]


def test_undo_of_a_mixed_batch_keeps_the_dropped_share():
    from aoi_verification.app.ui.pages.select_page import Moved
    its = _items()
    st = Stage1State(queue=list(its), targets={}, excluded={})
    moved = [its[1], its[4]]                             # A 하나 · B 하나를 한 번에
    st.history.append(("move", Moved(moved, "queue", {"": list(st.queue)})))
    for it in moved:
        st.queue.remove(it)
        st.targets.setdefault(it.slot, []).append(it)
    st.drop("B")
    assert st.undo() and st.queue[:3] == its[:3] and not st.targets["A"]
    st.undrop("B")
    assert st.targets["B"] == [its[4]]
    assert st.undo() and st.queue == its


# -- 화면에서 끝까지 -----------------------------------------------------------------
def go(app, w, tmp_path, **kw):
    w._on_start(SetupInput(mode="single", ref_root=tmp_path / "ref", val_root=tmp_path / "val",
                           ref_machine="AOI-22", val_machine="AOI-5", threshold=0.7,
                           automation_level=AutomationLevel.USER_SELECT, **kw))
    page = w._select_page
    spin(app, lambda: w._stack.currentWidget() is page and w._gap_call is None)
    return page, page.gap_bar


def short_lot(tmp_path):
    """검증 W2 는 12장 중 2장만, W3 은 폴더가 없다.  반환은 감춘 것 {경로 → 내용}."""
    lot(tmp_path, ("W1", "W2", "W3"), broken=())
    later = {p: p.read_bytes() for p in sorted((tmp_path / "val/W2").glob("*.jpeg"))[2:]}
    for p in later:
        p.unlink()
    (tmp_path / "val/W3").rename(tmp_path / "W3")
    return later


def settle(app, w):
    spin(app, lambda: w._gap_call is None and w._gap_pool is None)


def shown(bar) -> str:
    return bar.label.full_text()


def test_whole_lot_shows_no_line(styled_qapp, win, tmp_path):
    lot(tmp_path, broken=())
    _page, bar = go(styled_qapp, win, tmp_path)
    assert bar.isHidden() and win._gaps == []


def test_line_names_the_wafers_and_recheck_adds_what_arrived(styled_qapp, win, tmp_path):
    later = short_lot(tmp_path)
    page, bar = go(styled_qapp, win, tmp_path)
    assert shown(bar) == f"검증 W2 {N}장 중 2장만 있음 · W3 폴더 없음" and not bar.isHidden()
    assert page._total_count() == 2 * N                       # W3 은 짝이 없어 선별에 없다
    page._decide("verify")
    page._decide("exclude")
    decided = (dict(page.get_state().targets), dict(page.get_state().excluded), page._current)

    bar.btn_recheck.click()
    assert not bar.btn_recheck.isEnabled()
    settle(styled_qapp, win)
    assert bar.btn_recheck.isEnabled() and shown(bar).startswith("검증 W2")     # 아직 안 왔다

    for p, data in later.items():
        p.write_bytes(data)
    (tmp_path / "W3").rename(tmp_path / "val/W3")
    bar.btn_recheck.click()
    settle(styled_qapp, win)
    assert bar.isHidden()                                     # 다 왔으니 줄을 거둔다
    st = page.get_state()
    assert (dict(st.targets), dict(st.excluded), page._current) == decided
    assert page._total_count() == 3 * N and page.get_state().queue[0] is page._current
    assert [it.slot for it in st.queue] == sorted(it.slot for it in st.queue)
    sr = win._scan
    assert sr.common_slot_names == ["W1", "W2", "W3"] and not sr.ref_only
    assert len(sr.slots["W2"].val_images) == N and sr.slots["W3"].val_dir == tmp_path / "val/W3"

    # 끝까지 — 새로 온 사진이 후보에 들어 있다.
    page._on_batch_action(page.PANEL_LEFT, "batch_verify", list(st.queue))
    spin(styled_qapp, lambda: win._stack.currentWidget() is win._match_review_page)
    win._match_review_page._on_done()
    spin(styled_qapp, lambda: win._stack.currentWidget() is win._result_page)
    res = win._build_final_result()
    assert len(res.matches) == 3 * N - 1 and not res.unmatched_refs and not res.slot_only_ref


def test_dropped_wafer_leaves_the_run_and_is_named_in_the_result(styled_qapp, win, tmp_path, monkeypatch):
    short_lot(tmp_path)
    page, bar = go(styled_qapp, win, tmp_path)
    monkeypatch.setattr(win, "_pick_wafers", lambda names, title, **k: ["W2"] if "W2" in names else names)
    page._decide("verify")
    bar.btn_drop.click()
    assert {it.slot for it in page.get_state().queue} == {"W1"} and page._total_count() == N
    assert shown(bar) == "검증 W3 폴더 없음" and bar.dropped.full_text() == "뺀 웨이퍼 W2"
    bar.btn_undrop.click()                                    # 되돌리면 처음과 같다
    assert page._total_count() == 2 * N and "W2" in shown(bar) and bar.dropped.isHidden()
    bar.btn_drop.click()
    page._on_batch_action(page.PANEL_LEFT, "batch_verify", list(page.get_state().queue))
    spin(styled_qapp, lambda: win._stack.currentWidget() is win._match_review_page)
    win._match_review_page._on_done()
    spin(styled_qapp, lambda: win._stack.currentWidget() is win._result_page)
    res = win._build_final_result()
    assert res.dropped == ["W2"] and res.slot_only_ref == ["W3"]
    assert {m.slot for m in res.matches} == {"W1"} and "W2" not in res.slot_images
    from PyQt6.QtWidgets import QLabel
    assert "뺀 웨이퍼: W2" in [x.text() for x in win._result_page._summary_card.findChildren(QLabel)]
    # 엑셀에도 이름이 남는다
    openpyxl = pytest.importorskip("openpyxl")
    from aoi_verification.app.workers.exporter import ExcelExporter
    ExcelExporter(res, dst_path=tmp_path / "o.xlsx", template_path=tmp_path / "none.xlsx").run()
    ws = openpyxl.load_workbook(tmp_path / "o.xlsx")[KO.SLOT_MISMATCH_SHEET]
    assert ["뺀 웨이퍼", "W2"] in [[c.value for c in r] for r in ws.iter_rows()]


def test_going_back_to_select_keeps_the_dropped_wafer_out(styled_qapp, win, tmp_path, monkeypatch):
    short_lot(tmp_path)
    page, bar = go(styled_qapp, win, tmp_path)
    monkeypatch.setattr(win, "_pick_wafers", lambda names, title, **k: ["W2"] if "W2" in names else names)
    page._decide("verify")
    bar.btn_drop.click()
    page._on_batch_action(page.PANEL_LEFT, "batch_verify", list(page.get_state().queue))
    spin(styled_qapp, lambda: win._stack.currentWidget() is win._match_review_page)
    monkeypatch.setattr(mw.sheets, "ask", lambda *a, **k: mw.QMessageBox.StandardButton.Yes)
    win._back_to_select()
    spin(styled_qapp, lambda: win._stack.currentWidget() is page and win._gap_call is None)
    assert "W2" not in {it.slot for it in page.get_state().queue} and bar.dropped.full_text() == "뺀 웨이퍼 W2"
    assert shown(bar) == "검증 W3 폴더 없음"
    bar.btn_undrop.click()
    assert page._total_count() == 2 * N


def test_dropping_everything_left_does_not_finish_by_itself(styled_qapp, win, tmp_path, monkeypatch):
    """남은 사진이 전부 뺀 웨이퍼의 것이면 저절로 넘어가지 않고, [선택 종료] · [다시 넣기] 를 고를 수 있다."""
    short_lot(tmp_path)
    page, bar = go(styled_qapp, win, tmp_path)
    monkeypatch.setattr(win, "_pick_wafers", lambda names, title, **k: ["W2"] if "W2" in names else names)
    for it in [it for it in page.get_state().queue if it.slot == "W1"]:
        page._decide("verify")
    bar.btn_drop.click()
    assert win._stack.currentWidget() is page and page._current is None
    assert page.btn_end_selection.isEnabled()
    bar.btn_undrop.click()
    assert page._current is not None and page._current.slot == "W2"
    bar.btn_drop.click()
    page.btn_end_selection.click()
    spin(styled_qapp, lambda: win._stack.currentWidget() is win._match_review_page)


# -- 때 --------------------------------------------------------------------------
def test_late_recheck_does_not_touch_a_finished_or_new_selection(styled_qapp, win, tmp_path):
    later = short_lot(tmp_path)
    page, bar = go(styled_qapp, win, tmp_path)
    for p, data in later.items():
        p.write_bytes(data)
    bar.btn_recheck.click()
    call = win._gap_call
    page._on_batch_action(page.PANEL_LEFT, "batch_verify", list(page.get_state().queue))   # 답이 오기 전에 선별을 끝냈다
    call.wait(5000)
    spin(styled_qapp, lambda: win._stack.currentWidget() is win._match_review_page)
    assert len(win._scan.slots["W2"].val_images) == 2 and win._gap_pool is None


def test_new_start_clears_the_old_line(styled_qapp, win, tmp_path):
    short_lot(tmp_path)
    _page, bar = go(styled_qapp, win, tmp_path)
    bar.btn_recheck.click()
    old = win._gap_call
    win._on_start(win._input)                         # 확인이 도는 중에 새로 시작
    assert win._gaps == [] and win._gap_call is None and not bar._revealShown
    old.wait(5000)
    spin(styled_qapp, lambda: win._stack.currentWidget() is win._select_page and win._gap_call is None and win._gaps)
    assert bar.btn_recheck.isEnabled()


def test_unmatched_new_folder_offers_a_restart(styled_qapp, win, tmp_path, monkeypatch):
    """이름으로 짝지을 수 없는 새 폴더(KLA) — 더하지 않고 [처음부터 다시 읽기] 를 준다."""
    short_lot(tmp_path)
    page, bar = go(styled_qapp, win, tmp_path)
    assert bar.btn_recheck.text() == KO.BTN_GAP_RECHECK
    page._decide("verify")
    _kla(tmp_path / "val/2026-09-24-16-03_2", ["a.jpg"])
    bar.btn_recheck.click()
    settle(styled_qapp, win)
    assert bar.btn_recheck.text() == KO.BTN_GAP_RESTART and page._total_count() == 2 * N
    asked, started = [], []
    monkeypatch.setattr(win, "_on_start", lambda inp: started.append(inp))
    monkeypatch.setattr(mw.sheets, "ask", lambda _p, _t, body, *a, **k: (asked.append(body),
                                                                       mw.QMessageBox.StandardButton.No)[1])
    bar.btn_recheck.click()
    assert asked and not started                          # 정하신 것이 지워지므로 먼저 묻는다
    monkeypatch.setattr(mw.sheets, "ask", lambda *a, **k: mw.QMessageBox.StandardButton.Yes)
    bar.btn_recheck.click()
    assert started == [win._input]
    from aoi_verification.app.utils import ref_history
    assert sum(len(v) for v in ref_history.get_chosen(tmp_path / "ref").values()) == 1     # 고른 사진은 다시 쓸 수 있다


def test_open_folder_goes_to_the_parent_when_missing(styled_qapp, win, tmp_path):
    short_lot(tmp_path)
    _page, bar = go(styled_qapp, win, tmp_path)
    assert dict(bar._places) == {"검증 W2": tmp_path / "val/W2", "검증 W3": tmp_path / "val"}
    opened = []
    bar.open_folder.disconnect()
    bar.open_folder.connect(opened.append)
    win._gaps = [g for g in win._gaps if g.kind == wg.NO_FOLDER]
    win._show_gaps()
    bar.btn_open.click()
    assert opened == [tmp_path / "val"]


# -- 추출 · 여러 검증 장비 -------------------------------------------------------------
def test_extract_says_short_and_empty_wafers(styled_qapp, win, tmp_path):
    lot(tmp_path, ("W1", "W2"), broken=())
    for p in (tmp_path / "ref/W2").glob("*.jpeg"):
        p.unlink()
    hidden = camtek(tmp_path / "x/W2", 2)
    page, bar = go(styled_qapp, win, tmp_path, extract=True)
    assert shown(bar) == f"W2 {N}장 중 0장만 있음"             # 예전엔 말없이 빠졌다
    for p in hidden:
        real_photos([tmp_path / "ref/W2" / p.name])
    bar.btn_recheck.click()
    settle(styled_qapp, win)
    assert bar.isHidden() and page._total_count() == 2 * N and set(win._scan.slots) == {"W1", "W2"}


def test_next_val_machine_is_checked_by_name(styled_qapp, win, tmp_path):
    lot(tmp_path, ("W1", "W2"), broken=())
    real_photos(camtek(tmp_path / "val2/W1", 1))
    _page, bar = go(styled_qapp, win, tmp_path, extra_vals=[(tmp_path / "val2", "AOI-7")])
    assert shown(bar) == "AOI-7 W2 폴더 없음"
    real_photos(camtek(tmp_path / "kla2/2026-01-01_1", 1))
    _page, bar = go(styled_qapp, win, tmp_path, extra_vals=[(tmp_path / "kla2", "K-1")])
    assert bar.isHidden() or not bar._revealShown             # 이름 규칙이 다르면(KLA) 없다고 말하지 않는다


def test_button_comes_back_when_the_recheck_is_dropped(styled_qapp, win, tmp_path, monkeypatch):
    """[다시 확인] 이 도는 중에 한 장도 안 고르고 끝냈다가 [계속 고르기] — '확인 중' 으로 꺼진 채 남지 않는다."""
    short_lot(tmp_path)
    page, bar = go(styled_qapp, win, tmp_path)
    monkeypatch.setattr(mw.sheets, "ask", lambda *a, **k: mw.QMessageBox.StandardButton.Yes)
    bar.btn_recheck.click()
    assert not bar.btn_recheck.isEnabled()
    page._on_batch_action(page.PANEL_LEFT, "batch_exclude", list(page.get_state().queue))
    assert win._stack.currentWidget() is page and page.get_state().queue
    assert bar.btn_recheck.isEnabled() and bar.btn_recheck.text() == KO.BTN_GAP_RECHECK


def test_server_gone_is_not_a_missing_folder(tmp_path, monkeypatch):
    """윈도는 끊긴 서버에도 '파일 없음' 예외를 낸다(winerror 53) — 윗 폴더까지 안 열리면 없다고 하지 않는다."""
    folder = tmp_path / "gone" / "W1"
    look = wg.Look("W1", "val", "W1", folder, folder.parent, ())
    assert [g.kind for g in wg.survey([look], {}, gather=True).gaps] == [wg.UNREAD]
    folder.parent.mkdir()
    assert [g.kind for g in wg.survey([look], {}, gather=True).gaps] == [wg.NO_FOLDER]


def test_a_wafer_short_on_both_sides_names_both(styled_qapp, win, tmp_path, monkeypatch):
    """기준도 검증도 모자란 웨이퍼 — 고르는 창의 까닭에 한쪽만 남았다(재점검 2026-12-31)."""
    from aoi_verification.app.ui.widgets import slot_select_dialog as ssd
    short_lot(tmp_path)
    for p in sorted((tmp_path / "ref/W2").glob("*.jpeg"))[3:]:
        p.unlink()
    _page, _bar = go(styled_qapp, win, tmp_path)
    got = {}
    real = ssd.SlotSelectDialog

    def make(names, **k):
        got.update(k["notes"])
        return real(names, **k)
    monkeypatch.setattr(ssd, "SlotSelectDialog", make)
    monkeypatch.setattr("aoi_verification.app.ui.gap_flow.sheets.run", lambda *a, **k: 0)
    win._pick_wafers(["W2", "W3"], "제목")
    assert [x[:2] for x in got["W2"].split("\n")] == ["검증", "기준"]
    assert "3장" in got["W2"] and "2장" in got["W2"] and "W2" not in got["W2"]


def test_both_reasons_fit_on_the_tile(styled_qapp):
    """까닭 두 줄이 가장 좁은 타일에서도 다 보이고 이름과 겹치지 않는다 — 전체는 툴팁(따로 검토 2026-12-31)."""
    from aoi_verification.app.ui.widgets import slot_select_dialog as ssd
    names = ["34155087EWC0", "34155085EWA7", "34155082EWH2", "34155086EWH4"]
    note = "기준 137장 중 14장만 있음\n검증 235장 중 18장만 있음"
    dlg = ssd.SlotSelectDialog(names, preselected=(), title="빼기", notes={**dict.fromkeys(names, "검증 폴더 없음"), names[1]: note})
    try:
        dlg.show()
        spin(styled_qapp, lambda: dlg._tiles[names[1]].width() > 150)      # 첫 배치가 끝날 때까지
        tall = {t.height() for t in dlg._tiles.values()}
        assert len(tall) == 1, "같은 줄의 타일 높이가 다르다"
        t = dlg._tiles[names[1]]
        lab = t._count
        assert lab.text() == note and note in t.toolTip()
        assert max(lab.fontMetrics().horizontalAdvance(x) for x in note.split("\n")) <= lab.width()
        assert lab.geometry().bottom() < t.height()
        name_h = t.fontMetrics().height()
        assert lab.geometry().top() >= 6 + name_h - 2
    finally:
        dlg.deleteLater()
