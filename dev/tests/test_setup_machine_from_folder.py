"""설정 · 추출 — 호기는 폴더에서 읽는다(현택님 고르심 2026-12-31).

폴더를 바꿔도 호기가 옛 이름 그대로라, 그대로 저장하면 파일 이름과 엑셀에 다른 장비 이름이 찍혔다."""

from __future__ import annotations

import pytest

from aoi_verification.app.i18n import KO
from aoi_verification.app.threshold.rules import equip_in_path

A16 = r"\\AOI-16\Scanresult\TB500_RDL4 - Multi\Setup1\VPK-0815N"
A3 = r"P:\AOI-3\Scanresult\T254\Setup1\TSC-FS"
CONDER = r"H:\2026-10-03\Conder\T254"


@pytest.mark.parametrize("path, name", [
    (A16, "AOI-16"), (A3, "AOI-3"), (CONDER, ""), ("", ""),
    ("//192.0.2.10/4F-AOI-03/Scanresult/J/S/L", "4F-AOI-03"),
    (r"P:\AOI-22 복사\LOT", ""),                       # 폴더 이름이 통째로 장비 이름일 때만
    (r"H:\2026-10-03\2026-10-03-02-08_1", "")])
def test_name_in_the_address(path, name):
    assert equip_in_path(path) == name


@pytest.fixture
def page(styled_qapp, monkeypatch):
    from aoi_verification.app.ui.pages import setup_page as M
    monkeypatch.setattr(M._prefs, "patch", lambda **k: None)
    p = M.SetupPage()
    yield p
    p.deleteLater()


def test_machine_follows_the_folder(page):
    page._put_folder(page.val_path_edit, A16)
    assert page.val_machine_edit.text() == "AOI-16"
    page._put_folder(page.val_path_edit, A3)
    assert page.val_machine_edit.text() == "AOI-3"
    page._put_folder(page.val_path_edit, CONDER)
    assert page.val_machine_edit.text() == "", "주소에 없으면 지난 LOT 의 이름을 지운다"


def test_swapping_the_two_folders_swaps_the_machines(page):
    page._put_folder(page.ref_path_edit, A16)
    page._put_folder(page.val_path_edit, A3)
    page._put_folder(page.ref_path_edit, A3)
    page._put_folder(page.val_path_edit, A16)
    assert (page.ref_machine_edit.text(), page.val_machine_edit.text()) == ("AOI-3", "AOI-16")


def test_hand_written_name_stays(page):
    from PyQt6.QtTest import QTest
    QTest.keyClicks(page.ref_machine_edit, "K-6")
    page._put_folder(page.ref_path_edit, A16)
    assert page.ref_machine_edit.text() == "K-6"
    page._put_folder(page.val_path_edit, A16)
    page.val_machine_edit.setText("16 (RE)")           # 저절로 적힌 것을 고치셨다
    page._put_folder(page.val_path_edit, A3)
    assert page.val_machine_edit.text() == "16 (RE)"
    page.val_machine_edit.setText("")                  # 지우시면 다음 폴더부터 다시 따라간다
    page._put_folder(page.val_path_edit, A16)
    assert page.val_machine_edit.text() == "AOI-16"


def test_every_row_follows(page):
    page._add_val_row(A3)
    page._add_val_row(A3, "K-1")
    assert [r["machine"].text() for r in page._val_rows] == ["AOI-3", "K-1"]
    page._put_folder(page._val_rows[0]["edit"], A16)
    assert page._val_rows[0]["machine"].text() == "AOI-16"
    page.set_extract_mode(True)
    page.add_extract_folders([A16, A3])
    assert page.ref_machine_edit.text() == "AOI-16"
    assert page._lot_rows[1]["machine"].text() == "AOI-3"


def test_name_read_from_the_first_folder_is_not_lent_to_another(page, tmp_path):
    """추출에서 비운 LOT 줄은 첫 줄 호기를 따른다 — 첫 줄 이름이 그 주소에서 온 것이면 아니다."""
    a, b = tmp_path / "AOI-16" / "L1", tmp_path / "L2"
    a.mkdir(parents=True)
    b.mkdir()
    page.set_extract_mode(True)
    page.add_extract_folders([str(a), str(b)])
    assert page._collect_extract_input().extract_machines == ["AOI-16", KO.DEFAULT_REF_MACHINE]
    page.ref_machine_edit.setText("17")                # 손으로 적으신 이름은 지금처럼 모든 줄에
    assert page._collect_extract_input().extract_machines == ["17", "17"]


def test_resume_keeps_what_was_written(page):
    page.apply_state(A16, A3, "K-6", KO.DEFAULT_VAL_MACHINE, 0.6)
    assert page.ref_machine_edit.text() == "K-6"
    assert page.val_machine_edit.text() == "AOI-3", "비워 두셨던 칸은 폴더에서 읽는다"
    page._put_folder(page.ref_path_edit, A3)
    assert page.ref_machine_edit.text() == "K-6", "되살린 이름도 손으로 적으신 것이다"
    page.apply_state(A16, CONDER, "AOI-16", KO.DEFAULT_VAL_MACHINE, 0.6)
    assert (page.ref_machine_edit.text(), page.val_machine_edit.text()) == ("AOI-16", "")
    page._put_folder(page.ref_path_edit, A3)
    assert page.ref_machine_edit.text() == "AOI-3", "저절로 적혔던 이름은 되살린 뒤에도 따라간다"


def test_excel_reference_name_gives_way_to_the_next_folder(page, tmp_path):
    page._put_folder(page.ref_path_edit, A16)
    page.apply_excel_ref("결과.xlsx", str(tmp_path), "AOI-22", 3, 1, 3)
    assert page.ref_machine_edit.text() == "AOI-22"
    page._put_folder(page.ref_path_edit, A3)
    assert page.ref_machine_edit.text() == "AOI-3"
