"""매칭 · 설정 A안(현택님 선택 2026-12-31) — 넣은 폴더가 무엇인지 그 자리에서 답한다.

맞으면 칸 안에 '웨이퍼 폴더 25개', 웨이퍼 한 장 폴더면 한 칸 위 LOT 폴더로 바꿔 넣고(말씀: "Wafer폴더를
넣으면 자동으로 LOT폴더로 지정되게는 안되나?") 칸 아래에 그 사실을 남긴다.  윗 폴더가 LOT 로 보이지
않으면 바꾸지 않고 빨간 한 줄로 알린다."""
from __future__ import annotations

from pathlib import Path

import pytest

from aoi_verification.app import i18n
from aoi_verification.app.models.slot import look_for_match

KO = i18n.KO
_T254 = Path(__file__).resolve().parents[1] / "좌표 확인" / "화면시프트(T254 FS UBM)" / "Camtek_TSC-FS"


def _wafer(d: Path, photos: int = 2, subs=()) -> Path:
    d.mkdir(parents=True)
    for i in range(photos):
        (d / f"{i}.2.c.3.jpg").write_bytes(b"")
    for s in subs:
        (d / s).mkdir()
    return d


def _lot(d: Path, n: int = 5, **kw) -> Path:
    for i in range(n):
        _wafer(d / f"GX5752800{i}", **kw)
    return d


# ── 폴더 판정(순수) ───────────────────────────────────────────────────────
def test_lot_folder_counts_wafer_folders(tmp_path):
    lot = _lot(tmp_path / "FLU-1122N", 5)
    (lot / ".aoi_verification_cache").mkdir()          # 숨은 폴더는 웨이퍼가 아니다
    look = look_for_match(lot)
    assert (look.state, look.n) == ("", 5)


def test_wafer_folder_points_to_the_lot_above(tmp_path):
    lot = _lot(tmp_path / "FLU-1122N", 5, subs=("_recipe_files_1", "Zones"))
    look = look_for_match(lot / "GX57528002")
    assert (look.state, look.lot) == ("wafer", str(lot))


def test_real_lot_sample_every_wafer_points_to_its_lot(tmp_path):
    """받은 실물 T254 FS UBM(웨이퍼 18장) — 폴더 · 파일 이름 그대로."""
    lot = tmp_path / "TSC-FS"
    names = sorted(p.name for p in _T254.iterdir() if p.is_dir())
    for n in names:
        (lot / n).mkdir(parents=True)
        for ln in (_T254 / n / "사진목록.txt").read_text(encoding="utf-8").splitlines():
            if ln.strip() and not ln.startswith("#"):
                (lot / n / ln.strip()).write_bytes(b"")
    assert len(names) == 18
    assert look_for_match(lot).n == 18
    assert {look_for_match(lot / n).lot for n in names} == {str(lot)}


def test_only_child_folder_counts_as_a_lot_of_one(tmp_path):
    w = _wafer(tmp_path / "LOT" / "W1")
    assert look_for_match(w).lot == str(tmp_path / "LOT")


@pytest.mark.parametrize("others", [
    ("문서", "새 폴더"),                    # 바탕화면
    ("A 메모", "zz 백업"),
])
def test_mixed_parent_is_not_a_lot(tmp_path, others):
    """바탕화면처럼 여러 가지가 섞인 곳 — 웨이퍼 폴더가 여러 개 있어도 바꾸지 않는다."""
    desk = _lot(tmp_path / "Desktop", 6)
    for o in others:
        (desk / o).mkdir()
    look = look_for_match(desk / "GX57528001")
    assert (look.state, look.lot) == ("wafer", "")


def test_lot_with_a_stray_photo_is_still_a_lot(tmp_path):
    """KLA LOT 바로 안에 안내 사진(REPORT.JPG)이 있어도 웨이퍼 폴더로 보지 않는다."""
    lot = _lot(tmp_path / "LOT", 1)
    (lot / "REPORT.JPG").write_bytes(b"")
    look = look_for_match(lot)
    assert (look.state, look.n) == ("", 1)


def test_folder_above_the_lots(tmp_path):
    for name in ("FLU-1122N", "TSC-FS", "UFM-FS", "UBM"):
        _lot(tmp_path / "6324" / name, 3)
    look = look_for_match(tmp_path / "6324")
    assert (look.state, look.n) == ("lots", 4)


def test_empty_folder_has_no_photos(tmp_path):
    (tmp_path / "a").mkdir()
    assert look_for_match(tmp_path / "a").state == "nophoto"
    assert look_for_match(tmp_path / "a" / "없음").state == "nophoto"


# ── 설정 화면 ─────────────────────────────────────────────────────────────
@pytest.fixture
def page(styled_qapp):
    pytest.importorskip("PyQt6.QtWidgets")
    from aoi_verification.app.ui.pages.setup_page import SetupPage
    p = SetupPage()
    p.set_backend_ready(True)
    yield p
    p.deleteLater()


def _line(edit) -> tuple:
    err = edit.property("_errLabel")
    return err.text(), err.property("role")


def test_count_sits_inside_the_field(page, tmp_path):
    a, b = _lot(tmp_path / "a", 5), _lot(tmp_path / "b", 3)
    page._put_folder(page.ref_path_edit, str(a))
    page._put_folder(page.val_path_edit, str(b))
    assert page._validate() is True
    assert page.ref_path_edit.note() == "웨이퍼 폴더 5개"
    assert page.val_path_edit.note() == "웨이퍼 폴더 3개"
    assert _line(page.ref_path_edit)[0] == "", "맞는 답은 줄을 늘리지 않는다"
    page.ref_path_edit.setText("")
    page._validate()
    assert page.ref_path_edit.note() == ""


def test_wafer_folder_becomes_its_lot_and_says_so(page, tmp_path):
    lot = _lot(tmp_path / "FLU-1122N", 5)
    page._put_folder(page.ref_path_edit, str(lot))
    page._put_folder(page.val_path_edit, str(lot / "GX57528001"))
    assert page._validate() is True
    assert page.val_path_edit.text() == str(lot)
    assert page.val_path_edit.note() == "웨이퍼 폴더 5개"
    assert _line(page.val_path_edit) == ("윗 LOT 폴더로 바꿈 · GX57528001\n기준과 같은 웨이퍼 5장", "muted")
    # 같은 LOT 를 직접 넣으면 그 말은 사라진다.
    page._put_folder(page.val_path_edit, str(lot))
    page._validate()
    assert _line(page.val_path_edit)[0] == "기준과 같은 웨이퍼 5장"


def test_photo_dropped_on_a_row_ends_at_the_lot(page, tmp_path):
    lot = _lot(tmp_path / "LOT", 3)
    page._apply_match_paths([str(lot / "GX57528000" / "0.2.c.3.jpg")], page.ref_path_edit)
    page._validate()
    assert page.ref_path_edit.text() == str(lot)


def test_wafer_folder_without_a_lot_above_blocks_start(page, tmp_path):
    desk = _lot(tmp_path / "Desktop", 3)
    (desk / "문서").mkdir()
    lot = _lot(tmp_path / "LOT", 3)
    page._put_folder(page.ref_path_edit, str(lot))
    page._put_folder(page.val_path_edit, str(desk / "GX57528000"))
    assert page._validate() is False
    assert page.val_path_edit.text() == str(desk / "GX57528000"), "모르는 곳으로 바꾸지 않는다"
    assert _line(page.val_path_edit) == (KO.SETUP_WAFER_FOLDER, "fieldError")
    assert page.val_path_edit.property("state") == "invalid"
    assert not page.start_btn.isEnabled()
    assert page._start_hint.text() == "", "칸이 까닭을 말하는 동안 '먼저 지정하세요' 는 비운다"


def test_folder_above_the_lots_says_how_many(page, tmp_path):
    for name in ("L1", "L2"):
        _lot(tmp_path / "6324" / name, 3)
    page._put_folder(page.ref_path_edit, str(tmp_path / "6324"))
    assert page._validate() is False
    assert _line(page.ref_path_edit)[0] == "LOT 폴더 2개가 들어 있음 · 그중 하나를 넣으세요"


def test_photoless_folder_does_not_ask_for_a_folder(page, tmp_path):
    """흠 8 — '사진 0장' 이라고 하면서 옆에서 '폴더를 먼저 지정하세요' 라고 하지 않는다."""
    (tmp_path / "e").mkdir()
    page._put_folder(page.ref_path_edit, str(tmp_path / "e"))
    page._put_folder(page.val_path_edit, str(tmp_path / "e"))
    assert page._validate() is False
    assert _line(page.ref_path_edit)[0] == KO.SETUP_NO_PHOTOS
    assert page._start_hint.text() == ""
    page.ref_path_edit.setText("")
    page.val_path_edit.setText("")
    page._validate()
    assert page._start_hint.text() == KO.START_BLOCKED_HINT


def test_typing_never_swaps_until_it_is_done(page, tmp_path):
    from PyQt6.QtCore import Qt
    from PyQt6.QtTest import QTest
    lot = _lot(tmp_path / "LOT", 3)
    wafer = lot / "GX57528001"
    e = page.ref_path_edit
    e.setText(str(wafer)[:-1])
    QTest.keyClicks(e, str(wafer)[-1])               # 한 글자씩 친다
    page._validate()
    assert e.text() == str(wafer), "치는 도중에 글자를 바꾸면 안 된다"
    assert _line(e)[0] == KO.SETUP_WAFER_FOLDER
    QTest.keyClick(e, Qt.Key.Key_Return)             # 입력이 끝났다
    page._validate()
    assert e.text() == str(lot)


def test_pasted_text_counts_as_done(page, tmp_path):
    from PyQt6.QtWidgets import QApplication
    lot = _lot(tmp_path / "LOT", 3)
    QApplication.clipboard().setText(str(lot / "GX57528001"))
    page.ref_path_edit.paste()
    page._validate()
    assert page.ref_path_edit.text() == str(lot)


def test_extract_keeps_the_wafer_folder(page, tmp_path):
    """Defect 추출은 웨이퍼 폴더도 받는다 — 매칭으로 옮겨 와도 몰래 바꾸지 않는다."""
    lot = _lot(tmp_path / "LOT", 3)
    page.set_extract_mode(True)
    page._put_folder(page.ref_path_edit, str(lot / "GX57528001"))
    assert page._validate() is True
    assert page.ref_path_edit.text() == str(lot / "GX57528001")
    assert page.ref_path_edit.note() == ""
    page.set_extract_mode(False)
    page._validate()
    assert page.ref_path_edit.text() == str(lot / "GX57528001")
    assert _line(page.ref_path_edit)[0] == KO.SETUP_WAFER_FOLDER


def test_extra_machine_rows_answer_too(page, tmp_path):
    lot = _lot(tmp_path / "LOT", 3)
    desk = _lot(tmp_path / "Desktop", 3)
    (desk / "문서").mkdir()
    page._put_folder(page.ref_path_edit, str(lot))
    page._put_folder(page.val_path_edit, str(lot))
    page._add_val_row()
    row = page._val_rows[0]["edit"]
    page._put_folder(row, str(lot / "GX57528002"))
    assert page._validate() is True
    assert row.text() == str(lot) and row.note() == "웨이퍼 폴더 3개"
    page._put_folder(row, str(desk / "GX57528000"))
    assert page._validate() is False, "둘째 검증 장비의 칸이 빨간데 시작이 켜졌다"
    assert _line(row)[0] == KO.SETUP_WAFER_FOLDER


def test_removing_the_red_row_turns_start_back_on(page, tmp_path):
    """빨간 검증 줄을 ✕ 로 지웠는데 [검증 시작] 이 꺼진 채 까닭도 안 나왔다(따로 검토에서 찾음, 2026-12-31)."""
    from PyQt6.QtTest import QTest
    lot = _lot(tmp_path / "LOT", 3)
    page._put_folder(page.ref_path_edit, str(lot))
    page._put_folder(page.val_path_edit, str(lot))
    page._add_val_row(str(tmp_path / "없는 폴더"))
    assert page._validate() is False and not page.start_btn.isEnabled()
    page._remove_val_row(page._val_rows[0])
    QTest.qWait(400)                         # 250 ms 뒤 다시 본다
    assert page.start_btn.isEnabled()


def test_worker_answer_swaps_and_counts(page, tmp_path):
    """실제 앱의 길 — 폴더를 읽는 일은 뒤 일꾼이 하고, 답이 오면 바꾼다."""
    import time
    from PyQt6.QtWidgets import QApplication
    lot = _lot(tmp_path / "LOT", 3)
    page._sync_probe = False
    page._put_folder(page.ref_path_edit, str(lot))
    page._put_folder(page.val_path_edit, str(lot / "GX57528001"))
    page._validate()
    assert page.val_path_edit.text() == str(lot / "GX57528001"), "화면 스레드에서 폴더를 읽었다"
    end = time.monotonic() + 5
    while time.monotonic() < end and not page.start_btn.isEnabled():
        QApplication.processEvents()
        time.sleep(.005)
    assert page.start_btn.isEnabled()
    assert page.val_path_edit.text() == str(lot)
    assert page.val_path_edit.note() == "웨이퍼 폴더 3개"


def test_path_copied_from_an_excel_cell_is_answered(page, tmp_path):
    """엑셀 칸을 복사하면 끝에 줄바꿈이 붙는다 — '폴더를 확인하는 중' 에서 끝나지 않던 것."""
    import time
    from PyQt6.QtWidgets import QApplication
    a, b = _lot(tmp_path / "a", 3), _lot(tmp_path / "b", 3)
    page._sync_probe = False
    QApplication.clipboard().setText(str(a) + "\r\n")
    page.ref_path_edit.paste()
    page._put_folder(page.val_path_edit, str(b))
    page._validate()
    end = time.monotonic() + 5
    while time.monotonic() < end and not page.start_btn.isEnabled():
        QApplication.processEvents()
        time.sleep(.005)
    assert page.start_btn.isEnabled()


def test_worker_recount_is_shown(page, tmp_path):
    """같은 폴더를 다시 볼 때 웨이퍼가 늘었으면 새 수를 적는다(상태는 그대로라도)."""
    import time
    from PyQt6.QtWidgets import QApplication
    lot = _lot(tmp_path / "LOT", 3)
    page._sync_probe = False

    def settle():
        end = time.monotonic() + 5
        while time.monotonic() < end:
            QApplication.processEvents()
            time.sleep(.005)
            if page._probing_for is None:
                break
    page._put_folder(page.ref_path_edit, str(lot))
    page._put_folder(page.val_path_edit, str(lot))
    page._validate()
    settle()
    _wafer(lot / "GX57528099")
    page._validate()
    settle()
    assert page.ref_path_edit.note() == "웨이퍼 폴더 4개"
