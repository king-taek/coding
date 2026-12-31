"""맞는 짝인지 시작 전에 말한다(현택님 고르심 2026-12-31) — 공정이 다르거나 같은 웨이퍼가 없을 때.

RDL4 와 RDL2 를 넣어도 둘 다 '웨이퍼 폴더 25개' 라 맞아 보여, 끝까지 가서야 전부 '매치 없음' 인 것을 봤다."""

from __future__ import annotations

from pathlib import Path

import pytest

from aoi_verification.app.models.folder_pair import look_at_pair
from aoi_verification.app.models.lot_info import read_layer
from aoi_verification.app.models.slot import FolderLook, look_for_match

DATA = Path(__file__).resolve().parents[1] / "좌표 확인" / "KLA_Camtek(TB500 RDL4)"
VPK = tuple(f"312665{i}EWC1" for i in range(14, 30))
KUH = tuple(f"592957{i}EWA7" for i in range(60, 76))
KLA = tuple(f"2026-10-03-02-{i}_{i}" for i in range(10, 26))


def _look(names, layer="", kla=False):
    return FolderLook("", n=len(names), names=tuple(names), layer=layer, kla=kla)


# ── 순수 판단 ─────────────────────────────────────────────────────────────
def test_other_process_and_other_lot():
    assert look_at_pair(_look(VPK, "RDL4"), _look(VPK, "RDL2")) == (True, 16)
    assert look_at_pair(_look(VPK, "RDL4"), _look(KUH, "RDL4")) == (False, 0)
    assert look_at_pair(_look(VPK, "RDL4"), _look(VPK, "RDL4")) == (False, 16)
    assert look_at_pair(_look(VPK, "RDL4"), _look(VPK, "PI4")).other_layer


def test_pi_recipe_number_is_not_the_process_number():
    """받은 주소에서 PIDS3 을 한 장비는 PI3, 다른 장비는 PI4 레시피로 찍었다 — 견주면 맞는 짝에 경고가 뜬다."""
    for a, b in (("PI3", "PI4"), ("PI2", "PIDS7"), ("PIDS3", "PI4")):
        assert not look_at_pair(_look(VPK, a), _look(VPK, b)).other_layer


def test_says_nothing_when_it_cannot_know():
    assert look_at_pair(_look(VPK, "RDL4"), _look(VPK, "")).other_layer is False      # T254 · Conder
    assert look_at_pair(_look(VPK), _look(KLA, kla=True)).same is None
    assert look_at_pair(_look(KLA), _look(KUH)).same is None, "정보파일이 깨져도 이름이 검사 시각이면 KLA 다"
    assert look_at_pair(_look(VPK), _look(["KLA 에서 옮긴 것 001122"], kla=True)).same is None
    slots = [f"SLOT {i}" for i in range(1, 26)]
    assert look_at_pair(_look(slots), _look(slots)).same is None, "번호만으로 같은 웨이퍼라 하지 않는다"
    assert look_at_pair(_look(VPK), _look(slots)).same is None


@pytest.mark.parametrize("ref, val", [
    ("00NUR031XY", "00NUR031XYE5"),             # Conder 가 줄인 이름
    ("31266514EWC1", "31266514EWC1 재리뷰"),
    ("31266514EWC1", "31266541EWC1")])          # 오타(체크 문자가 깨졌다)
def test_nearly_the_same_name_is_not_called_missing(ref, val):
    assert look_at_pair(_look([ref]), _look([val])).same is None


def test_folder_check_brings_what_is_needed(tmp_path):
    for i, n in enumerate(VPK[:3]):
        d = tmp_path / n
        d.mkdir()
        (d / "0.1.c.1.jpg").write_bytes(b"x")
        (d / "Params_WaferInfo.ini").write_text(
            f"SetupPath=c:\\job\\TB500_RDL{i + 2} - Multi\\Setup1\\Recipes\\x20\\\n")
    look = look_for_match(tmp_path)
    assert (look.names, look.layer, look.kla) == (VPK[:3], "RDL2", False), "첫 웨이퍼 하나만 연다"


# ── 받은 자료 ─────────────────────────────────────────────────────────────
def _real_pairs():
    from aoi_verification.app.coords import kla_info
    for lot in ("VPK", "LSU"):
        cam = {d.name: d for d in (DATA / lot / "Camtek").iterdir() if d.is_dir()}
        kla = [d for d in (DATA / lot / "KLA").iterdir() if d.is_dir()]
        for k in kla:
            wid = kla_info.read_wafer_id(k) or kla_info.wafer_id_from_info_name(k)
            if wid in cam:
                yield _look([d.name for d in kla], *read_layer(k)), _look(cam, *read_layer(cam[wid]))


def test_no_false_alarm_on_the_same_lot():
    pairs = list(_real_pairs())
    assert len(pairs) == 44
    for k, c in pairs:
        assert k.layer == c.layer == "RDL4" and k.kla and not c.kla
        assert look_at_pair(k, c) == look_at_pair(c, k) == (False, None)


# ── 설정 화면 ─────────────────────────────────────────────────────────────
def _lot(root: Path, names, layer: str = "RDL4") -> Path:
    for n in names:
        (root / n).mkdir(parents=True)
        (root / n / "0.1.c.1.jpg").write_bytes(b"x")
    (root / names[0] / "Params_WaferInfo.ini").write_text(
        f"SetupPath=c:\\job\\TB500_{layer} - Multi\\Setup1\\Recipes\\x20\\\n")
    return root


@pytest.fixture
def page(styled_qapp):
    from aoi_verification.app.ui.pages.setup_page import SetupPage
    p = SetupPage()
    p.set_backend_ready(True)
    yield p
    p.deleteLater()


@pytest.fixture
def lots(tmp_path):
    return {"ref": _lot(tmp_path / "ref", VPK), "same": _lot(tmp_path / "same", VPK),
            "rdl2": _lot(tmp_path / "rdl2", VPK, "RDL2"), "kuh": _lot(tmp_path / "kuh", KUH),
            "both": _lot(tmp_path / "both", KUH, "RDL2")}


def _line(edit) -> tuple:
    err = edit.property("_errLabel")
    return err.text(), err.property("role")


def test_line_under_the_check_folder(page, lots):
    page._put_folder(page.ref_path_edit, str(lots["ref"]))
    for key, want in (("rdl2", ("기준 RDL4 · 검증 RDL2 — 공정이 다릅니다", "warn")),
                      ("kuh", ("기준과 같은 웨이퍼 없음", "warn")),
                      ("both", ("기준 RDL4 · 검증 RDL2 — 공정이 다릅니다 · 기준과 같은 웨이퍼 없음", "warn")),
                      ("same", ("기준과 같은 웨이퍼 16장", "muted"))):
        page._put_folder(page.val_path_edit, str(lots[key]))
        assert page._validate() is True, "[검증 시작] 은 막지 않는다"
        assert _line(page.val_path_edit) == want
        assert _line(page.ref_path_edit)[0] == ""


def test_line_goes_when_its_reason_goes(page, lots, tmp_path):
    page._put_folder(page.ref_path_edit, str(lots["ref"]))
    page._put_folder(page.val_path_edit, str(lots["rdl2"]))
    page._validate()
    page._put_folder(page.ref_path_edit, str(lots["rdl2"]))      # 기준을 바꿔 맞췄다
    page._validate()
    assert _line(page.val_path_edit) == ("기준과 같은 웨이퍼 16장", "muted")
    page.ref_path_edit.setText("")
    page._validate()
    assert _line(page.val_path_edit)[0] == ""
    page._put_folder(page.ref_path_edit, str(tmp_path / "없음"))
    page._validate()
    assert _line(page.val_path_edit)[0] == ""
    page._put_folder(page.ref_path_edit, str(lots["ref"]))
    page._validate()
    page.set_extract_mode(True)
    assert _line(page.val_path_edit)[0] == "", "추출은 견줄 기준이 없다"


def test_every_check_row_is_compared(page, lots):
    page._put_folder(page.ref_path_edit, str(lots["ref"]))
    page._put_folder(page.val_path_edit, str(lots["same"]))
    page._add_val_row(str(lots["rdl2"]))
    page._add_val_row(str(lots["kuh"]))
    assert page._validate() is True
    assert [_line(r["edit"]) for r in page._val_rows] == [
        ("기준 RDL4 · 검증 RDL2 — 공정이 다릅니다", "warn"), ("기준과 같은 웨이퍼 없음", "warn")]


def test_late_answer_of_the_reference_updates_every_row(page, lots):
    """실제 앱의 길 — 폴더는 뒤 일꾼이 읽고, 기준의 답이 늦게 와도 줄마다 다시 견준다."""
    import time
    from PyQt6.QtWidgets import QApplication

    def until(ok):
        end = time.monotonic() + 5
        while time.monotonic() < end and not ok():
            QApplication.processEvents()
            time.sleep(.005)
        return ok()
    page._sync_probe = False
    page._put_folder(page.ref_path_edit, str(lots["ref"]))
    page._put_folder(page.val_path_edit, str(lots["same"]))
    page._add_val_row(str(lots["same"]))
    page._validate()
    row = page._val_rows[0]["edit"]
    assert until(lambda: _line(row) == ("기준과 같은 웨이퍼 16장", "muted"))
    page._put_folder(page.ref_path_edit, str(lots["both"]))
    assert until(lambda: _line(row)[1] == "warn" and _line(page.val_path_edit)[1] == "warn")
    assert page.start_btn.isEnabled() or until(page.start_btn.isEnabled)
