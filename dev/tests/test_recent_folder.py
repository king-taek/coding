"""빈 화면의 '쓰던 폴더' — 방금 다른 도구에서 연 폴더를 한 번에 연다 (현택님이 고르신 '쓰던 폴더 그대로')."""
from __future__ import annotations

from pathlib import Path, PureWindowsPath

import pytest

pytest.importorskip("PyQt6.QtWidgets")

from PyQt6.QtWidgets import QWidget  # noqa: E402

from aoi_verification.app import i18n  # noqa: E402
from aoi_verification.app.ui.widgets import tool_open_save as T  # noqa: E402


@pytest.fixture(autouse=True)
def _forget(monkeypatch):
    monkeypatch.setattr(T, "_recent", None)


@pytest.mark.parametrize("path, label", [
    (r"\\AOI-16\Scanresult\T254.INT406@6324\TSC-FS", "AOI-16 / T254.INT406@6324 / TSC-FS"),
    (r"Z:\4F-AOI-3\Scanresult\6324\FLU-1122N\GX57527979", "4F-AOI-3 / FLU-1122N / GX57527979"),
    (r"D:\샘플\GX57526745", "샘플 / GX57526745"),
    (r"D:\AOI-16\TSC-FS", "AOI-16 / TSC-FS"),
])
def test_label_says_which_equipment_and_upper_folder(path, label):
    assert T.folder_label(PureWindowsPath(path)) == label


def _empty(open_recent=None):
    host = QWidget()
    host.resize(900, 600)
    eo = T.EmptyOpen(host, "폴더 선택", lambda: None, "끌어다 놓기 가능", open_recent=open_recent)
    eo.set_empty(True)
    host.show()
    return host, eo


def test_nothing_is_offered_until_a_tool_opened_a_folder(styled_qapp):
    host, eo = _empty(lambda f: None)
    assert eo.recent.isHidden()
    host.hide()
    T.remember_folder(r"D:/lot/TSC-FS")
    host.show()                                   # 다른 도구에 갔다가 돌아왔다
    assert eo.recent.isVisible() and eo.recent.text() == i18n.KO.EMPTY_RECENT_FMT.format(folder="lot / TSC-FS")
    assert eo.recent.toolTip() == str(Path("D:/lot/TSC-FS"))
    assert eo.recent.height() == 24
    host.close()


def _wait(until) -> None:
    from PyQt6.QtTest import QTest
    for _ in range(300):
        if until():
            return
        QTest.qWait(10)
    raise AssertionError("기다린 일이 일어나지 않았다")


def test_folder_that_is_gone_is_said_so_and_not_opened(styled_qapp, tmp_path):
    """그새 없어진 폴더 — Overkill · Zone 은 '분류 정보 없음' · 'Defect 0개' 라고만 했다(따로 검토에서 찾음, 2026-12-31)."""
    T.remember_folder(tmp_path / "지운 LOT")
    got: list = []
    host, eo = _empty(got.append)
    eo.recent.click()
    _wait(eo.recent.isEnabled)
    assert got == [] and eo.note.text() == i18n.KO.WAFER_MAP_FOLDER_MISSING
    host.close()


@pytest.mark.parametrize("what", ["folder", "photo"])
def test_what_is_put_in_while_checking_wins(styled_qapp, tmp_path, what):
    """느린 서버 — [… 열기] 를 누르고 확인을 기다리다 다른 것을 넣었다.  옛 폴더가 뒤따라 열리면 안 된다."""
    from aoi_verification.app.ui.widgets.loading_overlay import LoadingOverlay
    T.remember_folder(tmp_path)
    got: list = []
    host, eo = _empty(got.append)
    eo.recent.click()
    if what == "folder":
        T.remember_folder(tmp_path / "나중에 넣은 것")     # 도구가 연 순간 부른다 — 읽는 동안 빈 화면은 아직 보인다
    else:
        LoadingOverlay(host).show_overlay("읽는 중")        # 사진은 폴더로 기억하지 않는다
    _wait(eo.recent.isEnabled)
    assert got == [] and eo.note.text() == ""
    host.close()


def test_one_click_opens_the_folder_and_photo_only_tools_do_not_offer_it(styled_qapp, tmp_path):
    T.remember_folder(tmp_path)
    got: list = []
    host, eo = _empty(got.append)
    eo.recent.click()
    eo.recent.click()                             # 확인하는 동안 한 번 더 — 한 번만 연다
    _wait(lambda: got)
    assert got == [tmp_path]
    host.close()
    host, eo = _empty()                           # GL — 사진 한 장만 받는다
    assert eo.recent.isHidden()
    host.close()


def _tools():
    from aoi_verification.app.ui.widgets.image_info_dialog import ImageInfoDialog
    from aoi_verification.app.ui.widgets.threshold_preview_dialog import ThresholdPreviewDialog
    from aoi_verification.app.ui.widgets.time_machine_dialog import TimeMachineDialog
    from aoi_verification.app.ui.widgets.wafer_map_dialog import WaferMapDialog
    from aoi_verification.app.ui.widgets.zone_origin_dialog import ZoneOriginDialog
    return [(WaferMapDialog, "show_folder", lambda f: f), (ThresholdPreviewDialog, "add_folders", lambda f: [f]),
            (ZoneOriginDialog, "add_folders", lambda f: [f]), (TimeMachineDialog, "open_path", lambda f: f),
            (ImageInfoDialog, "open_many", lambda f: [f])]


@pytest.mark.parametrize("i", range(5))
def test_every_tool_remembers_what_it_opened_and_offers_it_when_empty(styled_qapp, tmp_path, i):
    cls, opener, arg = _tools()[i]
    lot = tmp_path / "T254" / "TSC-FS"
    lot.mkdir(parents=True)
    dlg = cls()
    getattr(dlg, opener)(arg(lot))
    assert T._recent == lot
    dlg.close()
    dlg.deleteLater()
    other = cls()
    other.resize(1200, 800)
    other.show()
    assert other._empty_open.recent.isVisible()
    other.close()
    other.deleteLater()
