"""'슬롯 매핑' 창의 바닥 버튼은 하는 일을 이름에 적는다(기능 UI 검토 A2).

예전 [취소] 는 닫기만 하고 검증이 그대로 이어졌다 — 바로 앞에 뜨는 'KLA 장비는 어느
쪽?' 창의 [취소] 는 멈추는데.  이제 [검증 중지] 는 멈추고(설정으로), [이대로 진행] 은
진행한다.  ✕·Esc 는 예전처럼 닫기만 한다(짝이 있으면 먼저 묻는다 — P2).
"""
from __future__ import annotations

import pytest

pytest.importorskip("PyQt6.QtWidgets")

from aoi_verification.app import i18n                                    # noqa: E402
from aoi_verification.app.ui.widgets import slot_mapping_dialog as SM    # noqa: E402
from aoi_verification.app.ui.widgets.neon_button import NeonButton       # noqa: E402


def _btn(dlg, text):
    found = [b for b in dlg.findChildren(NeonButton) if b.text() == text]
    assert found, [b.text() for b in dlg.findChildren(NeonButton)]
    return found[0]


def test_buttons_say_stop_and_proceed(styled_qapp):
    dlg = SM.SlotMappingDialog(["R1"], ["V1"])
    try:
        texts = {b.text() for b in dlg.findChildren(NeonButton)}
        assert i18n.KO.SLOT_MAP_STOP in texts and i18n.KO.SLOT_MAP_PROCEED in texts
        assert i18n.KO.BTN_CANCEL not in texts, "모호한 [취소] 가 남았다"
    finally:
        dlg.deleteLater()


def test_stop_closes_without_asking_even_with_pairs(styled_qapp, monkeypatch):
    asked = []
    monkeypatch.setattr("aoi_verification.app.ui.widgets.sheet_host.ask",
                        lambda *a, **k: asked.append(a))
    dlg = SM.SlotMappingDialog(["R1"], ["V1"])
    try:
        dlg._pairs = [("R1", "V1")]
        _btn(dlg, i18n.KO.SLOT_MAP_STOP).click()
        assert dlg.stopped is True
        assert dlg.result() == SM.QDialog.DialogCode.Rejected
        assert asked == [], "멈추는데 짝을 적용할지 물었다"
    finally:
        dlg.deleteLater()


def test_escape_close_does_not_stop(styled_qapp):
    dlg = SM.SlotMappingDialog(["R1"], ["V2"])
    try:
        dlg._pairs = []
        dlg.reject()                      # ✕·Esc 경로
        assert dlg.stopped is False
    finally:
        dlg.deleteLater()


def test_main_window_returns_to_setup_on_stop(qapp, monkeypatch):
    """[검증 중지] 면 `_after_slot_resolved` 가 스캔을 취소하고 더 가지 않는다."""
    import os
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from aoi_verification.app.ui import main_window as mw
    monkeypatch.setattr(mw.MainWindow, "_start_backend_import_async", lambda self: None)
    win = mw.MainWindow()
    try:
        went = []
        monkeypatch.setattr(mw.MainWindow, "_resolve_slot_mismatch",
                            lambda self, sr, notes=(): False)
        monkeypatch.setattr(mw.MainWindow, "_cancel_scan", lambda self: went.append("cancel"))
        monkeypatch.setattr(mw.MainWindow, "_continue_start_after_scan",
                            lambda self, common: went.append("continue"))
        monkeypatch.setattr(mw, "drop_empty_unmatched", lambda sr: None)
        monkeypatch.setattr(mw, "push_one_sided_to_unmatched", lambda sr: None)
        monkeypatch.setattr(mw.MainWindow, "_merge_wafer_id_typos", lambda self, sr: None)

        class _SR:
            ref_only = ["R1"]
            val_only = ["V1"]
            common_slot_names = ["S1"]
        win._after_slot_resolved(_SR())
        assert went == ["cancel"], went
    finally:
        win.close()


@pytest.mark.parametrize("ref,val", [(["R1"], []), ([], ["V1"])])
def test_no_dialog_when_nothing_to_pair(monkeypatch, ref, val):
    """한쪽이 비면 짝지을 상대가 없다 — 창 없이 지나간다(목록은 그대로)."""
    from types import SimpleNamespace
    from aoi_verification.app.ui import main_window as mw
    monkeypatch.setattr(mw.sheets, "run", lambda *a, **k: pytest.fail("창이 떴다"))
    sr = SimpleNamespace(ref_only=list(ref), val_only=list(val))
    assert mw.MainWindow._resolve_slot_mismatch(SimpleNamespace(), sr) is True
    assert (sr.ref_only, sr.val_only) == (ref, val)
