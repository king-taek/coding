"""결과 엑셀 제목 규칙 + 저장 직전 확인창 (UI 관련 PDF ⑥·⑧).

사용자 요청(처음):

    "Excel 파일제목의 형식을 고정하고자 함 … 그래서 `4F-AOI-03 RDL4_GFW
     검증(AOI-24 기준)` 이런 식으로 고정하자. '장비Layer_자재검증(장비기준)' …
     이 규칙으로 추천 파일제목을 작성해주고 사용자가 추천 파일제목에서 수정할 수
     있도록 창을 띄워줘."

사용자 결정(2026-10-30): 자재는 LOT 이름 앞글자(GFW)가 아니라 **제품 이름(TB500)** 이다.
Camtek Job 이름·제품코드, KLA DeviceID·StepID 에서 추천하고, 못 읽은 제품은 빈 칸으로
두어 저장 창에서 채운다(제품코드 → 이름 표는 만들지 않는다).  저장 창 이름 아래에 칸을
늘어놓고, 칸을 고치면 이름이 따라 바뀐다(손으로 고친 이름은 [제목 자동 생성] 을 눌러야 돌아간다).

사용자 요청(2026-10-30): 자재·Layer 뒤에 **S/M(스트립 마크, GFW)** 을 넣는다.  장비 LOT ID
(`TB500.INT895`)를 넣었더니 제품 이름이 두 번 들어갔다.
"""

from __future__ import annotations

import os
from pathlib import Path

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from aoi_verification.app.models.lot_info import (    # noqa: E402
    TitleParts, parse_title_parts, read_title_parts, strip_mark)

_REPO = Path(__file__).resolve().parents[2]
_SAMPLES = _REPO / "dev" / "좌표 확인"


# ---------------------------------------------------------------------------
# 장비 문자열 → 자재·Layer (순수 함수)
# ---------------------------------------------------------------------------
def _name(win, inp):
    from aoi_verification.app.ui.widgets.save_name_dialog import compose_title
    return compose_title(win._title_fields(inp))


@pytest.mark.parametrize("job, want", [
    # 저장소 샘플의 실제 Camtek Job 이름(Params_WaferInfo.ini SetupPath, 관측).
    ("TB500_RDL4 - Multi", ("TB500", "RDL4")),
    ("TB500_RDL4 - Multi - Swelling", ("TB500", "RDL4")),
    ("Test_TB500_RDL2 - Multi", ("TB500", "RDL2")),
    ("R_TB500_LIVE_PI4", ("TB500", "PI4")),
    ("R_T254 LIVE_0858711PD_FS UBM", ("T254", "")),
    # 자재 앞의 레시피 접두(R5·A01)는 Layer 로 잡지 않는다.
    ("2D@R5-AS-T254-A01_0857122AY-0B", ("T254", "")),
    # 제품 이름이 Job 에 없는 제품은 비워 둔다 — 틀린 값보다 빈 칸(사용자가 채움).
    ("2D@R2-15966TA0-BW2_0859654PD-0C", ("", "")),
    ("2D@RE-W97218SGB1K16_0860463PD-0A", ("", "")),
    ("TestProduct", ("", "")),
    # Layer 처럼 생긴 레시피 토큰은 Layer 가 아니다(아는 Layer 이름만).
    ("TB500_ECO3 - Multi", ("TB500", "")),
    ("TB500_PIDS3", ("TB500", "PIDS3")),
])
def test_camtek_job_name(job, want):
    tp = parse_title_parts(job=job)
    assert (tp.material, tp.layer) == want


def test_kla_device_and_step():
    """KLA 정보파일 헤더 — StepID 는 첫 토큰만(`RDL4_AUTO_RBB` → RDL4)."""
    tp = parse_title_parts(device="4DT-TB500-H-M1", step="RDL4_AUTO_RBB")
    assert (tp.material, tp.layer) == ("TB500", "RDL4")
    tp = parse_title_parts(device="4DT-T254-H-M1", step="RDL2_NEW(MULTI)")
    assert (tp.material, tp.layer) == ("T254", "RDL2")
    assert parse_title_parts(device="4DT-TB500-H-M1", step="AUTO1_RDL4").layer == ""


def test_job_name_wins_over_device_code():
    """Camtek 제품코드(`AST254-AG6S2-6CAA`)는 자재 토큰이 없어도 Job 이름으로 채운다."""
    tp = parse_title_parts(job="2D@R5-AS-T254-A01_0857122AY-0B",
                           device="AST254-AG6S2-6CAA")
    assert tp.material == "T254"


def test_input_lot_gives_only_the_strip_mark(tmp_path):
    """`InputLot=GFW-RDL4` 는 S/M(GFW) 만 준다 — GFW 는 자재가 아니고, 뒤의 RDL4 도
    Layer 로 쓰지 않는다(Layer 는 Job 이름·StepID 에서)."""
    slot = tmp_path / "S1"
    slot.mkdir()
    (slot / "WaferInfo.ini").write_text("[AutoCycleInfo]\nInputLot=GFW-RDL4\n",
                                        encoding="utf-8")
    assert read_title_parts(tmp_path) == TitleParts(sm="GFW")


# ---------------------------------------------------------------------------
# 폴더에서 읽기
# ---------------------------------------------------------------------------
def _camtek_slot(folder: Path, job: str, dev: str | None = None,
                 encoding: str = "utf-8") -> None:
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "Params_WaferInfo.ini").write_text(
        f"[Path]\nSetupPath=c:\\job\\{job}\\Setup1\\Recipes\\x20\\\n",
        encoding=encoding)
    if dev:
        (folder / "ProductInfo.ini").write_text(
            f"[GENERAL]\nJobDesc=DEV={dev}~LOT=X@1~ID=#FI\n", encoding=encoding)


@pytest.mark.parametrize("raw, want", [
    ("TBD-PIDS3", "TBD"),                       # `docs/WaferInfo.ini` 실물(관측)
    ("GFW-RDL4", "GFW"),                        # 사용자 예시
    ("GFW-RDL4-2", "GFW"),                      # 첫 하이픈에서 자른다
    ("FD V-RDL4", "FD V"),                      # 띄어쓰기가 든 값도 읽는다
    ("G/F:W-RDL4", "GFW"),                      # 파일 이름에 못 쓰는 글자는 뺀다
    ("GFW", ""),                                # 하이픈이 없으면 어디까지인지 모른다
    ("", ""),
])
def test_strip_mark(raw, want):
    assert strip_mark(raw) == want


def _input_lot(folder: Path, value: str) -> None:
    (folder / "WaferInfo.ini").write_text(
        f"[AutoCycleInfo]\nInputLot={value}\nActiveSlot=5\n", encoding="utf-8")


def test_camtek_strip_mark_is_read(tmp_path):
    """S/M 은 InputLot 에서 — 장비 LOT ID(`TB500.INT888`)는 제품 이름과 겹쳐 쓰지 않는다."""
    slot = tmp_path / "S1"
    _camtek_slot(slot, "TB500_RDL4 - Multi", dev="4DT-TB500-H-M1")
    _input_lot(slot, "GFW-RDL4")
    assert read_title_parts(tmp_path) == TitleParts("TB500", "RDL4", "GFW")


def test_camtek_folder_is_read(tmp_path):
    _camtek_slot(tmp_path / "19246095EWB7", "TB500_RDL4 - Multi")
    assert read_title_parts(tmp_path) == TitleParts("TB500", "RDL4")


def test_utf16_ini_is_read(tmp_path):
    """장비가 UTF-16 으로 쓴 INI 도 읽는다(`coords.ini_text` 를 쓰는 이유)."""
    _camtek_slot(tmp_path / "S1", "TB500_RDL4 - Multi", encoding="utf-16")
    assert read_title_parts(tmp_path).layer == "RDL4"


def test_kla_folder_is_read(tmp_path):
    slot = tmp_path / "2026-05-18-11-24_5"
    slot.mkdir()
    (slot / "abc_TB500INT.271@6324_W6459081XYE1.001").write_text(
        'FileVersion 1 2;\nLotID "TB500INT.271@6324";\n'
        'DeviceID "4DT-TB500-H-M1";\nStepID "RDL2_NEW(MULTI)";\n'
        'WaferID "W6459081XYE1";\nSlot 5;\n', encoding="utf-8")
    assert read_title_parts(tmp_path) == TitleParts("TB500", "RDL2")      # KLA 엔 S/M 이 없다


def test_system_folder_is_not_the_sample_slot(tmp_path):
    """`$RECYCLE.BIN` 은 이름순으로 슬롯보다 앞이라 표본이 되면 칸이 비었다(리뷰 지적)."""
    (tmp_path / "$RECYCLE.BIN").mkdir()
    _camtek_slot(tmp_path / "a", "TB500_RDL4 - Multi")
    assert read_title_parts(tmp_path) == TitleParts("TB500", "RDL4")


def test_unreadable_is_empty(tmp_path):
    assert read_title_parts(tmp_path) == TitleParts()          # 빈 폴더
    assert read_title_parts(tmp_path / "없는폴더") == TitleParts()


# 저장소 샘플 폴더(맨 위 이름) → 기대값.  샘플 폴더 이름표와 장비 파일(SetupPath·DeviceID)
# 로 확인한 값(관측, 2026-10-30).  읽은 값은 **이 중 하나**여야 한다 — 빈 칸은 허용.
_SAMPLE_EXPECT = {
    "KLA": {("TB500", "RDL2")},
    "KLA_Camtek(TB500 RDL4)": {("TB500", "RDL4")},
    "die맵": {("", ""), ("T254", ""), ("TB500", "RDL4")},
    "die목록(DieLut)": {("", ""), ("T254", ""), ("TB500", "RDL2")},
    "장비격자(ExportData)": {("", ""), ("T254", "")},
    "화면시프트(T254 FS UBM)": {("T254", "")},
    # HORNET CCU 번호 빌리기 골든 — WaferInfo.ini 를 담지 않아 제목 칸을 못 읽는다(2026-11-13).
    "빌리기(같은 셋업)": {("", "")},
    # 블록 제품 골든 — 경로가 Scanresult 구조가 아니라 자재·Layer 를 못 읽는다(2026-11-14).
    "블록제품(XP2100)": {("", "")},
    # 다중 레시피 이름표 골든 — 같은 이유로 Kendall 두 폴더는 못 읽고, T256 은 파일에서 읽힌다(2026-11-15).
    "다중레시피(이름표 차이)": {("", ""), ("T256", "")},
    # 멀티 레시피 Height 골든(AOI-16 T254) — 같은 이유로 경로가 Scanresult 구조가 아니다(2026-11-23).
    "멀티레시피(Height)": {("", ""), ("T254", "")},
    # 번호표 1칸 골든(QORVO W97218 · W96816 · GA285) — 같은 이유로 경로가 Scanresult 구조가 아니다(2026-12-06).
    "번호표 1칸(QORVO·GA285)": {("", "")},
    # 정보파일 없는 폴더 골든(T254 GX57526745 · TB500 PI4 35174144EWF6) — Scanresult 파일에서 읽힌다(2026-12-08).
    "정보파일 없음(Defects.csv)": {("T254", ""), ("TB500", "PI4")},
}


def test_real_samples_give_only_known_values():
    """저장소 실물 샘플 전부 — 틀린 값은 불허, 못 읽는 것(빈 칸)만 허용."""
    from aoi_verification.app.models.lot_info import _read_folder

    if not _SAMPLES.is_dir():
        pytest.skip("샘플 없음")
    seen = 0
    for d in sorted({p.parent for p in _SAMPLES.rglob("*")
                     if p.name in ("Params_WaferInfo.ini", "ProductInfo.ini")
                     or p.suffix == ".001"}):
        top = d.relative_to(_SAMPLES).parts[0]
        tp = _read_folder(d)
        assert top in _SAMPLE_EXPECT, f"새 샘플 폴더 — 기대값을 적어라: {top}"
        assert (tp.material, tp.layer) in _SAMPLE_EXPECT[top], (str(d), tp)
        assert "-" not in tp.sm and tp.sm == tp.sm.strip(), (str(d), tp)
        seen += bool(tp.material)
    assert seen >= 80, f"샘플에서 자재를 거의 못 읽었다: {seen}"


# ---------------------------------------------------------------------------
# 제목 조립
# ---------------------------------------------------------------------------
def test_compose_title():
    pytest.importorskip("PyQt6.QtWidgets")
    from aoi_verification.app.ui.widgets.save_name_dialog import compose_title

    f = {"val": "4F-AOI-03", "layer": "RDL4", "material": "TB500", "ref": "AOI-24"}
    assert compose_title(f) == "4F-AOI-03 TB500_RDL4 검증(AOI-24 기준).xlsx"
    assert compose_title({**f, "layer": ""}) == "4F-AOI-03 TB500 검증(AOI-24 기준).xlsx"
    assert compose_title({**f, "sm": "GFW"}) == \
        "4F-AOI-03 TB500_RDL4_GFW 검증(AOI-24 기준).xlsx"
    assert compose_title({**f, "material": "", "sm": "GFW"}) == \
        "4F-AOI-03 RDL4_GFW 검증(AOI-24 기준).xlsx"
    assert compose_title({**f, "layer": " ", "material": ""}) == \
        "4F-AOI-03 검증 (AOI-24 기준).xlsx"
    ex = {"machine": "17", "layer": "RDL4", "material": "TB500"}
    assert compose_title(ex) == "17 TB500_RDL4 Defect 추출.xlsx"
    assert compose_title({**ex, "sm": "GFW"}) == "17 TB500_RDL4_GFW Defect 추출.xlsx"
    assert compose_title({**ex, "layer": "", "material": ""}) == "AOI 17 Defect 추출.xlsx"
    # 호기에 AOI 가 이미 있으면 두 번 적지 않는다(엑셀 머리칸과 같게, 재점검 2026-12-31)
    assert compose_title({**ex, "machine": "AOI-5", "layer": "", "material": ""}) == "AOI-5 Defect 추출.xlsx"
    assert compose_title({"cross": "1", "ref": "AOI-3", "val": "AOI-5"}) == "AOI-3 vs AOI-5 교차검증.xlsx"
    assert compose_title({"ref": "3", "val": "5"}) == "AOI 5 검증 (3 기준).xlsx"
    # 장비 칸을 비워도 이름에 이중 공백이 남지 않는다.
    assert "  " not in compose_title({**f, "val": ""})


def _inp(ref, val):
    from aoi_verification.app.ui.pages.setup_page import SetupInput
    return SetupInput(mode="single", ref_root=ref, val_root=val,
                      ref_machine="AOI-24", val_machine="4F-AOI-03",
                      threshold=0.55)


def test_the_suggested_title_reads_the_val_side_first(tmp_path):
    """검증 대상 폴더가 먼저, 못 읽은 Layer 는 **같은 제품일 때만** 기준 폴더에서."""
    pytest.importorskip("PyQt6.QtWidgets")
    from aoi_verification.app.ui.main_window import MainWindow

    ref, val = tmp_path / "ref", tmp_path / "val"
    _camtek_slot(ref / "S1", "TB500_RDL2 - Multi")
    _camtek_slot(val / "S1", "R_TB500_LIVE")                     # Layer 없음
    assert _name(MainWindow, _inp(ref, val)) == \
        "4F-AOI-03 TB500_RDL2 검증(AOI-24 기준).xlsx"
    assert MainWindow._title_fields(_inp(ref, val)) == {
        "val": "4F-AOI-03", "layer": "RDL2", "material": "TB500", "sm": "",
        "ref": "AOI-24"}


def test_other_products_are_not_mixed(tmp_path):
    """자재가 다르면 기준 폴더의 Layer 를 끌어오지 않는다 — 'T254_RDL2' 같은 없는 조합."""
    pytest.importorskip("PyQt6.QtWidgets")
    from aoi_verification.app.ui.main_window import MainWindow

    ref, val = tmp_path / "ref", tmp_path / "val"
    _camtek_slot(ref / "S1", "TB500_RDL2 - Multi")
    _camtek_slot(val / "S1", "R_T254 LIVE_0858711PD_FS UBM")
    assert _name(MainWindow, _inp(ref, val)) == \
        "4F-AOI-03 T254 검증(AOI-24 기준).xlsx"


def test_ref_side_is_used_when_val_side_has_nothing(tmp_path):
    pytest.importorskip("PyQt6.QtWidgets")
    from aoi_verification.app.ui.main_window import MainWindow

    ref, val = tmp_path / "ref", tmp_path / "val"
    _camtek_slot(ref / "S1", "TB500_RDL4 - Multi")
    (val / "S1").mkdir(parents=True)
    assert _name(MainWindow, _inp(ref, val)) == \
        "4F-AOI-03 TB500_RDL4 검증(AOI-24 기준).xlsx"


def test_strip_mark_comes_from_the_ref_side_only_for_the_same_product(tmp_path):
    """검증 폴더에 S/M 이 없으면(KLA) 기준 폴더의 S/M 을 쓰되, 자재가 같을 때만."""
    pytest.importorskip("PyQt6.QtWidgets")
    from aoi_verification.app.ui.main_window import MainWindow

    ref, val = tmp_path / "ref", tmp_path / "val"
    _camtek_slot(ref / "S1", "TB500_RDL4 - Multi")
    _input_lot(ref / "S1", "GFW-RDL4")
    _camtek_slot(val / "S1", "TB500_RDL4 - Multi")
    assert _name(MainWindow, _inp(ref, val)) == \
        "4F-AOI-03 TB500_RDL4_GFW 검증(AOI-24 기준).xlsx"
    _camtek_slot(val / "S1", "R_T254 LIVE_0858711PD_FS UBM")      # 다른 제품
    assert MainWindow._title_fields(_inp(ref, val))["sm"] == ""


def test_parent_of_the_chosen_folder_is_not_read(tmp_path):
    """고른 폴더의 **부모**는 관계없는 공용 폴더일 수 있다 — 거기 INI 를 읽지 않는다."""
    _camtek_slot(tmp_path, "TB500_RDL4 - Multi")                 # 부모에 놓인 INI
    (tmp_path / "LOT" / "S1").mkdir(parents=True)
    assert read_title_parts(tmp_path / "LOT") == TitleParts()


def test_the_title_falls_back_when_nothing_is_read(tmp_path):
    """못 읽어도 저장은 되어야 한다 — 예전 이름으로 폴백한다."""
    pytest.importorskip("PyQt6.QtWidgets")
    from aoi_verification.app import i18n
    from aoi_verification.app.ui.main_window import MainWindow
    from aoi_verification.app.ui.pages.setup_page import SetupInput

    inp = SetupInput(mode="single", ref_root=tmp_path, val_root=tmp_path,
                     ref_machine="AOI-24", val_machine="4F-AOI-03",
                     threshold=0.55)
    assert _name(MainWindow, inp) == \
        i18n.KO.RESULT_FILE_TITLE_FALLBACK_FMT.format(
            val="4F-AOI-03", ref="AOI-24")


# ---------------------------------------------------------------------------
# 이름 확인창
# ---------------------------------------------------------------------------
def test_name_rules(tmp_path):
    """순수 함수 — 파일시스템을 보지 않는다."""
    pytest.importorskip("PyQt6.QtWidgets")
    from aoi_verification.app.ui.widgets.save_name_dialog import sanitize_name

    ok, err = sanitize_name("4F-AOI-03 TB500_RDL4 검증(AOI-24 기준).xlsx")
    assert err == "" and ok.endswith(".xlsx")
    # 확장자를 지웠으면 되살린다 — 없으면 엑셀이 열지 못한다.
    assert sanitize_name("이름만") == ("이름만.xlsx", "")
    assert sanitize_name("이름.XLSX")[0] == "이름.XLSX"     # 대문자도 확장자다
    for bad in ("", "   ", ".xlsx"):
        assert sanitize_name(bad)[1], f"빈 이름을 통과시켰다: {bad!r}"
    for bad in ('a/b', 'a\\b', 'a:b', 'a*b', 'a?b', 'a"b', 'a<b', 'a>b', 'a|b'):
        assert sanitize_name(bad)[1], f"금지 문자를 통과시켰다: {bad!r}"


def test_the_dialog_locks_confirm_on_a_bad_name(styled_qapp, tmp_path,
                                                isolated_cache):
    """누르기 **전에** 이유를 말한다 — OS 오류로 저장이 실패하고 나서가 아니라."""
    from aoi_verification.app.ui.widgets.save_name_dialog import SaveNameDialog

    dlg = SaveNameDialog("결과.xlsx", tmp_path)
    dlg.show()
    styled_qapp.processEvents()
    assert dlg.btn_ok.isEnabled()
    dlg.edit.setText("a/b")
    styled_qapp.processEvents()
    assert not dlg.btn_ok.isEnabled(), "쓸 수 없는 이름인데 확인이 열려 있다"
    assert dlg._err.text(), "이유를 말하지 않는다"
    dlg.deleteLater()


def test_the_dialog_preselects_the_stem_not_the_extension(styled_qapp, tmp_path,
                                                          isolated_cache):
    """바로 타이핑해도 `.xlsx` 는 살아남아야 한다."""
    from aoi_verification.app.ui.widgets.save_name_dialog import SaveNameDialog

    dlg = SaveNameDialog("결과 파일.xlsx", tmp_path)
    dlg.show()
    styled_qapp.processEvents()
    assert dlg.edit.selectedText() == "결과 파일", \
        f"선택 범위가 확장자를 먹었다: {dlg.edit.selectedText()!r}"
    dlg.deleteLater()


def test_confirming_returns_the_name(styled_qapp, tmp_path, isolated_cache):
    from aoi_verification.app.ui.widgets.save_name_dialog import SaveNameDialog

    dlg = SaveNameDialog("결과.xlsx", tmp_path)
    dlg.show()
    styled_qapp.processEvents()
    dlg.edit.setText("내 결과")
    dlg.btn_ok.click()
    assert dlg.chosen == "내 결과.xlsx"
    dlg.deleteLater()


def test_cancelling_returns_nothing(styled_qapp, tmp_path, isolated_cache):
    from aoi_verification.app.ui.widgets.save_name_dialog import SaveNameDialog

    dlg = SaveNameDialog("결과.xlsx", tmp_path)
    dlg.show()
    styled_qapp.processEvents()
    dlg.btn_cancel.click()
    assert dlg.chosen is None
    dlg.deleteLater()


# ---------------------------------------------------------------------------
# 결과 파일은 [검증 시작] 때 만들지 않는다 — 저장할 때 생긴다
#
# 사용자 신고: "지금은 검증 시작하자마자 양식 파일 생성되는데, 마지막에 저장버튼
# 누르면 그때 저장하도록.  안그러면 빈 파일이 너무 많아짐."  저장까지 안 간 세션
# (도중에 접거나 그냥 닫은 경우)마다 양식 그대로인 xlsx 가 결과 폴더에 남았다.
# ---------------------------------------------------------------------------
def _stub_window(monkeypatch, tmp_path: Path):
    """`MainWindow` 를 통째로 띄우지 않고 `_prepare_working_file` 만 떼어 시험한다."""
    pytest.importorskip("PyQt6.QtWidgets")
    from aoi_verification.app.ui import main_window as mw
    from aoi_verification.app.utils import paths

    results = tmp_path / "결과"
    results.mkdir()
    monkeypatch.setattr(paths, "results_dir", lambda: results)
    win = mw.MainWindow.__new__(mw.MainWindow)
    win._working_xlsx = None
    win._template_used = None
    win._result_page = _FakeResultPage()
    return win, results


class _FakeResultPage:
    """저장 창에 넘길 제목 칸을 받아 두기만 한다."""
    fields = None

    def set_title_fields(self, fields):
        self.fields = fields


def _input(tmp_path: Path):
    from aoi_verification.app.ui.pages.setup_page import SetupInput

    _camtek_slot(tmp_path / "val" / "Slot_01", "TB500_RDL4 - Multi")
    return SetupInput(mode="single", ref_root=tmp_path / "ref",
                      val_root=tmp_path / "val", ref_machine="AOI-24",
                      val_machine="4F-AOI-03", threshold=0.55)


def test_starting_a_run_creates_no_file(monkeypatch, tmp_path, isolated_cache):
    """★ [검증 시작] 뒤 결과 폴더는 **비어 있다** — 경로만 정해진다."""
    from aoi_verification.app.ui import main_window as mw

    win, results = _stub_window(monkeypatch, tmp_path)
    mw.MainWindow._prepare_working_file(win, _input(tmp_path))
    assert list(results.iterdir()) == [], \
        f"검증 시작만 했는데 파일이 생겼다: {[p.name for p in results.iterdir()]}"
    assert win._working_xlsx == \
        results / "4F-AOI-03 TB500_RDL4 검증(AOI-24 기준).xlsx"
    assert win._template_used is not None and win._template_used.exists(), \
        "양식 원본은 저장 때 필요하다 — 경로를 잃으면 안 된다"
    assert win._result_page.fields == {"val": "4F-AOI-03", "layer": "RDL4",
                                       "material": "TB500", "sm": "", "ref": "AOI-24"}


def test_the_name_still_avoids_last_sessions_file(monkeypatch, tmp_path,
                                                  isolated_cache):
    """지난 세션의 결과가 같은 이름으로 있으면 덮지 않는다 — 타임스탬프를 붙인다."""
    from aoi_verification.app.ui import main_window as mw

    win, results = _stub_window(monkeypatch, tmp_path)
    (results / "4F-AOI-03 TB500_RDL4 검증(AOI-24 기준).xlsx").write_bytes(b"old")
    mw.MainWindow._prepare_working_file(win, _input(tmp_path))
    assert win._working_xlsx.parent == results
    assert win._working_xlsx.name.startswith("4F-AOI-03 TB500_RDL4 검증(AOI-24 기준)_")
    assert not win._working_xlsx.exists(), "여전히 파일을 미리 만든다"


def test_the_file_appears_only_when_saving(monkeypatch, tmp_path, isolated_cache):
    """실제 저장기(exporter)가 그 경로에 파일을 **처음** 만든다 — 미리 만든 사본에
    기대지 않는다."""
    pytest.importorskip("openpyxl")
    from aoi_verification.app.models.result import FinalResult
    from aoi_verification.app.utils import paths
    from aoi_verification.app.workers.exporter import ExcelExporter

    dst = tmp_path / "결과" / "없던 파일.xlsx"
    dst.parent.mkdir()
    result = FinalResult(mode="single", ref_machine="1호기", val_machine="2호기")
    assert not dst.exists()
    ExcelExporter(result, dst_path=dst, template_path=paths.template_path()).run()
    assert dst.exists(), "저장이 파일을 만들지 못했다(미리 복사한 사본에 기대고 있었다)"


# ---------------------------------------------------------------------------
# 저장 흐름 — 창은 **이름만** 정하고, 저장을 기다리게 하지 않는다
# ---------------------------------------------------------------------------
def _result_page(qapp, monkeypatch, target: Path, chosen):
    """결과 페이지 + 이름 확인창 대역.  `chosen=None` 이면 취소한 것.

    ★ `target` 에 파일을 만들지 않는다 — 검증 시작 때 파일은 없다(위 참조)."""
    from aoi_verification.app.ui.pages import result_page as rp

    page = rp.ResultPage()
    page._result = object()                 # `_on_export` 는 None 여부만 본다
    page._target_path = target
    page._exported = False

    asked: list = []

    class _Dlg:
        def __init__(self, suggested, folder, parent=None, fields=None):
            asked.append((suggested, Path(folder)))
            self.chosen = chosen

    import aoi_verification.app.ui.widgets.save_name_dialog as mod
    monkeypatch.setattr(mod, "SaveNameDialog", _Dlg)
    monkeypatch.setattr(rp.sheets, "run", lambda *a, **k: 1)

    started: list = []
    monkeypatch.setattr(rp, "ExcelExporter",
                        lambda *a, **k: started.append(a) or _NoExporter())
    return page, asked, started


class _NoExporter:
    """내보내기 워커 대역 — 시그널만 흉내 낸다."""

    class _S:
        def __init__(self):
            for n in ("progress", "done", "failed"):
                setattr(self, n, _Sig())

    def __init__(self):
        self.signals = self._S()

    def start(self):
        pass


class _Sig:
    def connect(self, *a, **k):
        pass


def test_export_asks_for_the_name_first(styled_qapp, monkeypatch, tmp_path,
                                        isolated_cache):
    """저장 직전에 추천 이름을 보여주고 고칠 기회를 준다(사용자 결정: 마지막 저장 직전)."""
    target = tmp_path / "4F-AOI-03 TB500_RDL4 검증(AOI-24 기준).xlsx"
    page, asked, started = _result_page(styled_qapp, monkeypatch, target,
                                        chosen="내가 고친 이름.xlsx")
    page._on_export()
    assert asked, "이름을 묻지 않고 저장했다"
    assert asked[0][0] == target.name, f"추천 이름이 아니다: {asked[0][0]}"
    assert asked[0][1] == tmp_path, "저장 폴더를 잘못 보여 준다"
    assert page._save_path == tmp_path / "내가 고친 이름.xlsx"
    assert started, "이름을 정했는데 저장이 시작되지 않았다"
    page.deleteLater()


def test_a_new_name_is_just_a_new_path(styled_qapp, monkeypatch, tmp_path,
                                       isolated_cache):
    """이름을 고치면 그 이름이 곧 저장 경로다 — 옮길 파일도, 남는 파일도 없다.

    (예전에는 검증 시작 때 만든 작업 파일을 새 이름으로 옮겼다.  파일을 미리 만들지
    않으므로 그 단계 자체가 사라졌다.)"""
    results = tmp_path / "결과"
    results.mkdir()
    target = results / "추천.xlsx"
    page, _asked, started = _result_page(styled_qapp, monkeypatch, target,
                                         chosen="확정.xlsx")
    page._on_export()
    assert page._save_path == results / "확정.xlsx"
    assert page._target_path == results / "확정.xlsx", \
        "다음 '다시 저장' 이 옛 이름으로 간다"
    assert started[0][1] == results / "확정.xlsx", "저장기가 다른 경로로 간다"
    assert list(results.iterdir()) == [], \
        "저장기(대역)가 돌기 전인데 결과 폴더에 파일이 생겼다"
    page.deleteLater()


def test_cancelling_the_name_cancels_the_save(styled_qapp, monkeypatch,
                                              tmp_path, isolated_cache):
    """취소는 **아무것도 하지 않는다** — 파일도 생기지 않는다."""
    results = tmp_path / "결과"
    results.mkdir()
    target = results / "추천.xlsx"
    page, _asked, started = _result_page(styled_qapp, monkeypatch, target,
                                         chosen=None)
    page._on_export()
    assert started == [], "취소했는데 저장이 시작됐다"
    assert list(results.iterdir()) == [], "취소했는데 파일이 생겼다"
    assert page._target_path == target, "취소했는데 저장 경로가 바뀌었다"
    page.deleteLater()


def test_saving_again_does_not_ask_twice(styled_qapp, monkeypatch, tmp_path,
                                         isolated_cache):
    """'다시 저장' 은 같은 파일에 덮어쓰는 것이 약속이다 — 매번 묻지 않는다."""
    target = tmp_path / "확정.xlsx"
    target.write_bytes(b"saved")            # 첫 저장이 만든 파일
    page, asked, started = _result_page(styled_qapp, monkeypatch, target,
                                        chosen="다른 이름.xlsx")
    page._exported = True                   # 이미 한 번 저장했다
    page._on_export()
    assert asked == [], "다시 저장인데 또 물었다"
    assert page._save_path == target
    assert started
    page.deleteLater()


_FIELDS = {"val": "4F-AOI-03", "layer": "", "material": "TB500", "sm": "", "ref": "AOI-24"}
_NAME = "4F-AOI-03 TB500 검증(AOI-24 기준).xlsx"


def _name_dialog(app, tmp_path, suggested=_NAME, **fields):
    from aoi_verification.app.ui.widgets.save_name_dialog import SaveNameDialog
    dlg = SaveNameDialog(suggested, tmp_path, fields={**_FIELDS, **fields})
    dlg.show()
    app.processEvents()
    return dlg


def test_editing_a_field_renames_the_file(styled_qapp, tmp_path, isolated_cache):
    """결과 B안(현택님 선택 2026-12-31) — Layer 를 치면 위 이름이 그 자리에서 따라 바뀐다.

    예전에는 [제목 자동 생성] 을 안 누르고 저장하면 Layer 가 이름에서 조용히 빠졌다(흠 2)."""
    from PyQt6.QtTest import QTest
    dlg = _name_dialog(styled_qapp, tmp_path)
    try:
        assert dlg._fields["material"].text() == "TB500"
        assert not dlg.btn_auto.isVisible(), "이름을 손대지 않았는데 단추가 보인다"
        QTest.keyClicks(dlg._fields["layer"], "RDL4")
        assert dlg.edit.text() == "4F-AOI-03 TB500_RDL4 검증(AOI-24 기준).xlsx"
        dlg.btn_ok.click()
        assert dlg.chosen == "4F-AOI-03 TB500_RDL4 검증(AOI-24 기준).xlsx"
    finally:
        dlg.deleteLater()


def test_fields_never_touch_a_name_typed_by_hand(styled_qapp, tmp_path, isolated_cache):
    """이름을 손으로 고치면 그 이름을 지킨다 — 그때만 [제목 자동 생성] 이 나타난다."""
    from PyQt6.QtTest import QTest
    dlg = _name_dialog(styled_qapp, tmp_path)
    try:
        dlg.edit.setCursorPosition(0)
        QTest.keyClicks(dlg.edit, "R2 ")
        assert dlg.btn_auto.isVisible()
        dlg._fields["sm"].setText("GFW")
        assert dlg.edit.text() == "R2 " + _NAME
        dlg.btn_auto.click()
        assert dlg.edit.text() == "4F-AOI-03 TB500_GFW 검증(AOI-24 기준).xlsx"
        assert not dlg.btn_auto.isVisible()
        assert dlg.focusWidget() is dlg.edit, "사라진 단추의 포커스가 [취소] 로 넘어가면 안 된다"
        dlg._fields["sm"].setText("")                 # 다시 칸을 따라간다
        assert dlg.edit.text() == _NAME
        # 칸에 금지 문자를 넣으면 확인이 잠긴다(이름 검사를 그대로 탄다).
        dlg._fields["material"].setText("TB/500")
        assert not dlg.btn_ok.isEnabled()
    finally:
        dlg.deleteLater()


def test_the_auto_button_adds_the_time_when_the_name_is_taken(styled_qapp, tmp_path, isolated_cache):
    """같은 이름의 파일이 이미 있으면 덮지 않게 시각을 붙인다 — 단추를 눌렀을 때만."""
    (tmp_path / _NAME).write_bytes(b"")
    dlg = _name_dialog(styled_qapp, tmp_path)
    try:
        dlg.btn_auto.click()
        assert dlg.edit.text().startswith(_NAME[:-5] + "_") and dlg.edit.text() != _NAME
        dlg._fields["layer"].setText("RDL4")
        assert dlg.edit.text() == "4F-AOI-03 TB500_RDL4 검증(AOI-24 기준).xlsx"
    finally:
        dlg.deleteLater()


@pytest.mark.parametrize("suggested, follows", [
    (_NAME, True),
    (_NAME[:-5] + "_20261231_091500.xlsx", True),      # 같은 이름이 있어 앱이 시각을 붙인 추천
    ("월요일 회의용.xlsx", False),                      # 지난번에 손으로 정한 이름으로 다시 열림
])
def test_a_name_chosen_before_is_kept(styled_qapp, tmp_path, isolated_cache, suggested, follows):
    dlg = _name_dialog(styled_qapp, tmp_path, suggested)
    try:
        assert dlg.btn_auto.isVisible() is not follows
        dlg._fields["layer"].setText("RDL4")
        assert (dlg.edit.text() == suggested) is not follows
    finally:
        dlg.deleteLater()


def test_result_page_remembers_the_fields(styled_qapp, monkeypatch, tmp_path, isolated_cache):
    """검토를 다녀와 다시 저장할 때 — 이름은 RDL4 인데 Layer 칸만 비어 있으면 안 된다."""
    from aoi_verification.app.ui.pages import result_page as rp
    page = rp.ResultPage()
    try:
        page.set_title_fields(_FIELDS)

        def run(dlg):
            dlg._fields["layer"].setText("RDL4")
            dlg._on_ok()
            return True
        monkeypatch.setattr(rp.sheets, "run", run)
        assert page._ask_save_name(tmp_path / _NAME).name == "4F-AOI-03 TB500_RDL4 검증(AOI-24 기준).xlsx"
        assert page._title_fields["layer"] == "RDL4"
    finally:
        page.deleteLater()


def test_no_fields_no_auto_button(styled_qapp, tmp_path, isolated_cache):
    """칸 정보가 없으면(세션 없이 결과만 보인 경우) 예전 창 그대로다."""
    from aoi_verification.app.ui.widgets.save_name_dialog import SaveNameDialog

    dlg = SaveNameDialog("결과.xlsx", tmp_path)
    assert not hasattr(dlg, "btn_auto") and dlg._fields == {}
    dlg.deleteLater()


# ---------------------------------------------------------------------------
# 교차검증은 양방향이라 '(기준 장비 기준)' 이 없다 — 기준 vs 검증으로 묶는다.
# ---------------------------------------------------------------------------
def test_cross_check_title_is_bidirectional():
    from aoi_verification.app.ui.widgets.save_name_dialog import compose_title
    f = {"val": "4F-AOI-03", "ref": "AOI-24", "material": "TB500",
         "layer": "RDL4", "sm": "GFW"}
    assert compose_title(f) == "4F-AOI-03 TB500_RDL4_GFW 검증(AOI-24 기준).xlsx"
    assert compose_title({**f, "cross": "1"}) == "AOI-24 vs 4F-AOI-03 TB500_RDL4_GFW 교차검증.xlsx"
    assert compose_title({"val": "B", "ref": "A", "cross": "1"}) == "AOI A vs B 교차검증.xlsx"


def test_extract_without_machine_leaves_it_out_of_the_name(tmp_path):
    """호기를 비운 추출 — 파일 이름이 '기준호기 …' 로 시작하지 않는다."""
    from types import SimpleNamespace
    pytest.importorskip("PyQt6.QtWidgets")
    from aoi_verification.app import i18n
    from aoi_verification.app.ui.main_window import MainWindow
    from aoi_verification.app.ui.widgets.save_name_dialog import compose_title
    inp = SimpleNamespace(extract=True, ref_root=tmp_path, ref_machine=i18n.KO.DEFAULT_REF_MACHINE)
    fields = MainWindow._title_fields(inp)
    assert fields["machine"] == ""
    assert i18n.KO.DEFAULT_REF_MACHINE not in compose_title(fields)


def test_a_name_from_before_the_aoi_fix_still_follows_the_fields(styled_qapp, tmp_path):
    """끝낸 검증을 다시 열면 옛 이름(``AOI AOI-3 …``)이 온다 — 손으로 정한 이름으로 보면 Layer 를 적어도 안 바뀐다."""
    from aoi_verification.app.ui.widgets.save_name_dialog import SaveNameDialog, compose_title
    f = {"val": "AOI-3", "ref": "AOI-5", "material": "", "layer": "", "sm": ""}
    for name, by_hand in ((f"AOI {compose_title(f)}", False), (compose_title(f), False), ("내가 정한 이름.xlsx", True)):
        dlg = SaveNameDialog(name, tmp_path, fields=f)
        assert dlg._by_hand is by_hand, name
        dlg.deleteLater()
