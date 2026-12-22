"""좌표로 찾기 — Setup 입력 줄과 추출 흐름의 거르기 단계(헤드리스).

판정 규칙 자체는 `test_coord_query.py`.  여기 좌표는 전부 합성값이다."""

import pytest

pytest.importorskip("PyQt6.QtWidgets")

from aoi_verification.app import i18n                                   # noqa: E402
from aoi_verification.app.coords import coord_query as cq               # noqa: E402


def _live(folder, col, row, x, y):
    """Camtek LIVE 파일명 형식의 빈 사진 — 좌표는 이름에서만 읽는다."""
    folder.mkdir(parents=True, exist_ok=True)
    p = folder / f"SYN-RDL4_{folder.name}_{col}_{row}_{x}_{y}_Demo.jpg"
    p.write_bytes(b"x")
    return p


# ── Setup ──────────────────────────────────────────────────────────────
def test_setup_query_rows_only_in_extract_mode(qapp, tmp_path):
    from aoi_verification.app.ui.pages.setup_page import SetupPage

    (tmp_path / "a.jpg").write_bytes(b"x")
    page = SetupPage()
    try:
        page.ref_path_edit.setText(str(tmp_path))
        assert page._query_switch.isHidden()                 # 매칭 화면에는 없다
        page.set_extract_mode(True)
        assert not page._query_switch.isHidden()
        assert page._query_panel.isHidden()                  # 켜기 전에는 줄이 없다
        assert page._collect_input().coord_query is None     # 끄면 지금까지의 추출 그대로
        assert page.start_btn.text() == i18n.KO.BTN_EXTRACT_START

        page._query_switch.setChecked(True)
        assert not page._query_panel.isHidden()
        assert page.start_btn.text() == i18n.KO.BTN_COORD_QUERY_START
        # 넷 다 비면 시작할 수 없다.
        assert page._validate() is False
        assert page._start_hint.text() == i18n.KO.COORD_QUERY_BLOCKED_HINT

        page._query_edits["x"].setText("3120")
        page._query_edits["y"].setText("5410.5")
        assert page._validate() is True and page._start_hint.text() == ""
        q = page._collect_input().coord_query
        assert q == cq.CoordQuery(x=3120.0, y=5410.5, basis=cq.BASIS_CAMTEK, tolerance=200.0)

        page._query_edits["col"].setText("-1")               # 화면 번호는 음수도 있다
        page._query_edits["row"].setText("0")                # 0 은 값이다
        page.query_basis_group.set_current_key(cq.BASIS_KLA)
        page.query_tol_edit.setText("50")
        q = page.coord_query()
        assert (q.col, q.row, q.basis, q.tolerance) == (-1, 0, cq.BASIS_KLA, 50.0)

        page.query_tol_edit.setText("")                      # 허용 오차가 비면 막는다
        assert page._validate() is False
        assert page._start_hint.text() == i18n.KO.COORD_QUERY_TOL_HINT
        page.query_tol_edit.setText("200")
        assert page._validate() is True

        # 매칭으로 돌아가면 사라지고 꺼진 것으로 본다(적은 값은 남는다).
        page.set_extract_mode(False)
        assert page._query_switch.isHidden() and page._query_panel.isHidden()
        assert not page.is_query_mode() and page.start_btn.text() == i18n.KO.BTN_START
        page.set_extract_mode(True)
        assert not page._query_panel.isHidden()
        assert page._query_edits["x"].text() == "3120"
    finally:
        page.deleteLater()


def test_setup_query_fields_reject_letters(qapp):
    from PyQt6.QtGui import QValidator
    from aoi_verification.app.ui.pages.setup_page import SetupPage

    page = SetupPage()
    try:
        for key, bad in (("col", "1.5"), ("x", "abc"), ("x", "1e3")):
            state = page._query_edits[key].validator().validate(bad, 0)[0]
            assert state != QValidator.State.Acceptable, (key, bad)
    finally:
        page.deleteLater()


# ── 메인 창: 로딩 단계 · 거르기 ────────────────────────────────────────
@pytest.fixture
def win(qapp, monkeypatch):
    from aoi_verification.app.ui import main_window as mw

    monkeypatch.setattr(mw.MainWindow, "_start_backend_import_async", lambda self: None)
    w = mw.MainWindow()
    yield w
    w.close()


def _input(tmp_path, query):
    from aoi_verification.app.ui.pages.setup_page import SetupInput
    return SetupInput(mode="single", ref_root=tmp_path, val_root=tmp_path, ref_machine="3",
                      val_machine="", threshold=0.7, extract=True, coord_query=query)


def _scan(mw, tmp_path):
    w1, w2 = tmp_path / "W1", tmp_path / "W2"
    far = _live(w1, 1, 1, "3200.0", "5410.0")
    near = _live(w1, 2, 2, "3121.0", "5410.0")
    miss = _live(w1, 3, 3, "100.0", "100.0")
    other = _live(w2, 0, 0, "0.0", "0.0")
    w1.joinpath("review.jpg").write_bytes(b"x")              # 좌표를 못 읽는 이름
    from aoi_verification.app.models.slot import Slot
    slot = lambda name, ps: Slot(                            # noqa: E731
        name=name, ref_images=[mw.ImageItem(name, p, "ref") for p in ps])
    sr = mw.ScanResult(slots={"W1": slot("W1", [far, near, miss, w1 / "review.jpg"]),
                              "W2": slot("W2", [other])}, ref_only=[], val_only=[])
    return sr, near, far


def test_load_steps_gain_coordinate_stage_only_for_query(win, tmp_path):
    win._input = _input(tmp_path, None)
    assert win._journey_steps() == i18n.KO.EXTRACT_LOAD_JOURNEY_STEPS
    assert (win._load_step(1), win._load_step(2)) == ((1, 3), (2, 3))
    win._input = _input(tmp_path, cq.CoordQuery(x=1.0))
    assert win._journey_steps() == i18n.KO.COORD_QUERY_LOAD_JOURNEY_STEPS
    assert (win._load_step(1), win._load_step(2)) == ((1, 4), (3, 4))


def test_query_worker_filters_scan_before_select(win, tmp_path, monkeypatch):
    """스캔 → 좌표 읽기(일꾼) → 맞는 사진만 가까운 순으로 남기고 썸네일 단계로."""
    from aoi_verification.app.ui import main_window as mw

    sr, near, far = _scan(mw, tmp_path)
    query = cq.CoordQuery(x=3120.0, y=5410.0, tolerance=200.0)
    win._input, win._scan = _input(tmp_path, query), sr
    told, went = [], []
    monkeypatch.setattr(mw.sheets, "info", lambda _p, title, text, *a, **k: told.append((title, text)))
    monkeypatch.setattr(mw.MainWindow, "_continue_start_after_scan",
                        lambda self, names: went.append(list(names)))

    out = []
    worker = mw._CoordQueryWorker(
        {n: [it.path for it in s.ref_images] for n, s in sr.slots.items()}, query)
    worker.done.connect(lambda res, err: out.append((res, err)))
    worker.run()                                             # 스레드 없이 그 자리에서
    res, err = out[0]
    assert err == "" and (res.total, res.found, res.no_coord) == (5, 2, 1)

    win._on_coord_query_done(res, err)
    assert went == [["W1"]]                                  # 맞는 사진이 없는 W2 는 빠진다
    assert [it.path for it in sr.slots["W1"].ref_images] == [near, far]
    title, text = told[0]
    assert title == i18n.KO.COORD_QUERY_SWITCH
    assert i18n.KO.COORD_QUERY_FOUND_FMT.format(total=5, found=2, wafers=1) in text
    assert i18n.KO.COORD_QUERY_NO_COORD_FMT.format(n=1) in text


def test_query_with_no_hit_warns_and_stays_on_setup(win, tmp_path, monkeypatch):
    from aoi_verification.app.ui import main_window as mw

    sr, _near, _far = _scan(mw, tmp_path)
    query = cq.CoordQuery(col=9, row=9)
    win._input, win._scan = _input(tmp_path, query), sr
    warned, went = [], []
    monkeypatch.setattr(mw.sheets, "warn", lambda _p, _t, text, *a, **k: warned.append(text))
    monkeypatch.setattr(mw.MainWindow, "_continue_start_after_scan",
                        lambda self, names: went.append(names))
    win._on_coord_query_done(cq.SearchResult(total=5, no_coord=1), "")
    assert went == [] and i18n.KO.COORD_QUERY_NONE in warned[0]
    assert len(sr.slots["W1"].ref_images) == 4               # 스캔은 건드리지 않는다
    # 일꾼이 실패해도 같은 자리에서 멈춘다.
    win._on_coord_query_done(None, "boom")
    assert went == [] and "boom" in warned[1]


def test_extract_without_query_goes_straight_to_thumbnails(win, tmp_path, monkeypatch):
    from aoi_verification.app.ui import main_window as mw

    sr, _near, _far = _scan(mw, tmp_path)
    win._input, win._scan = _input(tmp_path, None), sr
    went = []
    monkeypatch.setattr(mw.MainWindow, "_continue_start_after_scan",
                        lambda self, names: went.append(list(names)))
    win._extract_after_names(sr)
    assert went == [["W1", "W2"]] and win._query_worker is None


def test_report_warns_when_basis_and_device_differ():
    from aoi_verification.app.ui.main_window import MainWindow

    res = cq.SearchResult(hits={"W1": [1, 2]}, total=10, found=2, no_pitch=3, cross=7)
    text = MainWindow._coord_query_report(res, cq.CoordQuery(x=1.0, basis=cq.BASIS_KLA), found=True)
    assert i18n.KO.COORD_QUERY_NO_PITCH_FMT.format(n=3) in text
    assert i18n.KO.COORD_QUERY_CROSS_FMT.format(basis=i18n.KO.COORD_QUERY_BASIS_KLA, n=7) in text
    assert i18n.KO.COORD_QUERY_NO_COORD_FMT.format(n=0) not in text


# ── 모션 켜짐: 두 줄은 높이로 펼쳐지고 접힌다 ──────────────────────────
# 그냥 setVisible 로 바꾸면 카드 높이가 한두 프레임 늦게 줄어 남은 줄이 벌어졌다 붙었다
# ('지지직', 사용자 신고 2026-12-22).  헤드리스 기본(모션 꺼짐)은 위 테스트가 본다.
def _spin(qapp, ms: int) -> None:
    from PyQt6.QtCore import QElapsedTimer
    t = QElapsedTimer()
    t.start()
    while t.elapsed() < ms:
        qapp.processEvents()


@pytest.fixture
def shown_extract_page(styled_qapp, monkeypatch, tmp_path):
    from aoi_verification.app.ui import motion
    from aoi_verification.app.ui.pages.setup_page import SetupPage

    (tmp_path / "a.jpg").write_bytes(b"x")
    page = SetupPage()
    page.resize(1280, 900)
    page.show()
    page.ref_path_edit.setText(str(tmp_path))
    page.set_extract_mode(True)
    _spin(styled_qapp, 30)
    monkeypatch.setattr(motion, "enabled", lambda: True)
    yield page
    page.deleteLater()


def test_query_panel_opens_and_collapses_by_height(styled_qapp, shown_extract_page):
    from aoi_verification.app.ui import motion

    page, panel = shown_extract_page, shown_extract_page._query_panel
    top = page.auto_group.mapTo(page, page.auto_group.rect().topLeft()).y()

    page._query_switch.setChecked(True)
    assert not panel.isHidden() and panel.height() == 0          # 0 에서 열린다(툭 나타나지 않는다)
    _spin(styled_qapp, motion.DUR_ROW_RESIZE + 150)
    full = panel.sizeHint().height()
    assert panel.height() == full and panel.graphicsEffect() is None
    assert panel.maximumHeight() > full                          # 높이 묶음이 풀렸다

    page._query_switch.setChecked(False)
    assert not panel.isHidden() and panel.height() == full       # 접히는 동안은 아직 보인다
    seen = set()
    for _ in range(12):
        _spin(styled_qapp, 15)
        seen.add(page.auto_group.mapTo(page, page.auto_group.rect().topLeft()).y())
    _spin(styled_qapp, motion.DUR_ROW_SHRINK + 150)
    assert panel.isHidden() and panel.graphicsEffect() is None
    assert seen == {top}                                         # 위쪽 줄은 한 번도 움직이지 않는다


def test_query_panel_survives_rapid_toggling(styled_qapp, shown_extract_page):
    from aoi_verification.app.ui import motion

    page, panel = shown_extract_page, shown_extract_page._query_panel
    for on in (True, False, True, False, True):                  # 움직이는 도중에 뒤집는다
        page._query_switch.setChecked(on)
        _spin(styled_qapp, 40)
    _spin(styled_qapp, motion.DUR_ROW_RESIZE + 200)
    assert not panel.isHidden() and panel.height() == panel.sizeHint().height()
    page._query_switch.setChecked(False)
    page._query_switch.setChecked(True)
    page._query_switch.setChecked(False)
    _spin(styled_qapp, motion.DUR_ROW_RESIZE + 200)
    assert panel.isHidden() and panel.graphicsEffect() is None


def test_start_button_label_crossfades_on_toggle(styled_qapp, shown_extract_page, monkeypatch):
    from aoi_verification.app.ui import motion

    page = shown_extract_page
    page._query_edits["x"].setText("3120")                       # 켜도 시작할 수 있는 상태
    faded = []
    monkeypatch.setattr(motion, "crossfade_over",
                        lambda w, pm, **k: faded.append((w, k.get("delay_ms"))))
    page._query_switch.setChecked(True)
    assert (page.start_btn, motion.DEP_DELAY_MS) in faded        # 체크가 먼저, 글자가 뒤따라
    assert page.start_btn.text() == i18n.KO.BTN_COORD_QUERY_START


def test_switching_match_and_extract_settles_layout_in_the_same_tick(styled_qapp, tmp_path):
    """매칭 ↔ Defect 추출 전환 — 바꾼 그 자리에서 줄들이 이미 제자리여야 한다.

    밀린 재배치를 다음 프레임으로 넘기면 몇 프레임 동안 줄이 벌어지고 밀렸다(칠해진 프레임 4장,
    2026-12-22).  이벤트를 돌리기 **전**의 자리와 돌린 **뒤**의 자리가 같아야 한다."""
    from aoi_verification.app.ui.pages.setup_page import SetupPage

    (tmp_path / "a.jpg").write_bytes(b"x")
    page = SetupPage()
    page.resize(1280, 900)
    page.show()
    page.ref_path_edit.setText(str(tmp_path))
    _spin(styled_qapp, 30)

    def spots():
        return [w.mapTo(page, w.rect().topLeft())
                for w in (page.auto_group, page._map_switch, page._query_switch, page._sec_mode)
                if not w.isHidden()]
    try:
        for on in (True, False, True):
            page.set_extract_mode(on)
            now = spots()
            _spin(styled_qapp, 40)
            assert now == spots(), on
    finally:
        page.deleteLater()
