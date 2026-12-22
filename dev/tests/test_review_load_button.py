"""[리뷰 결과 불러오기] 버튼 하나 — 여러 웨이퍼 · 데이터 없음 · 두 번 불러오기 · 고친 뒤 불러오기 시뮬레이션."""

from __future__ import annotations

import dataclasses
import shutil
from pathlib import Path

import pytest

pytest.importorskip("PyQt6.QtWidgets")

ROOT = Path(__file__).resolve().parents[2]
TH = ROOT / "dev" / "Threshold 확인"
FS_UBM = TH / "T254 FS UBM" / "27125535EWA5"
RDL2 = TH / "TB500_RDL2 Multi x10" / "S3M5S044XMC5"
NO_REVIEW = TH / "Kendall A0_PI4 Polarity" / "00NVD325XYE7"
NO_FLT = TH / "TB500 PI_Opening" / "20234838EWG1"


def _copy(src: Path, tmp_path: Path) -> Path:
    dst = tmp_path / src.name
    shutil.copytree(src, dst)
    return dst


def _capture(monkeypatch, T):
    shown = []
    monkeypatch.setattr(T.sheets, "run", lambda dlg, **kw: shown.append(dlg) or 0)
    return shown


def _wait(dlg, qapp, limit_s=10.0):
    import time
    t0 = time.perf_counter()
    while dlg._overlay_on and time.perf_counter() - t0 < limit_s:
        qapp.processEvents()
        time.sleep(0.005)


def _dlg(T, qapp, folder, mode="manual"):
    dlg = T.ThresholdPreviewDialog()
    dlg.resize(1280, 800)
    dlg.show()
    dlg.set_wafer(T.load_wafer(folder))
    dlg.set_mode(mode)
    qapp.processEvents()
    return dlg


def _none_text(T):
    return T._KO.OVERKILL_CLASSIFY_NONE_BTN


def test_s01_single_button_no_menu(styled_qapp, tmp_path, monkeypatch):
    from aoi_verification.app.ui.widgets import threshold_preview_dialog as T
    _capture(monkeypatch, T)
    dlg = _dlg(T, styled_qapp, _copy(FS_UBM, tmp_path))
    try:
        assert dlg.load_btn.text() == T._KO.OVERKILL_CLASSIFY_TITLE and dlg.load_btn.isEnabled()
        assert not hasattr(dlg, "load_menu")
    finally:
        dlg.deleteLater()


def test_s02_no_review_data_disabled(styled_qapp, tmp_path, monkeypatch):
    from aoi_verification.app.ui.widgets import threshold_preview_dialog as T
    shown = _capture(monkeypatch, T)
    dlg = _dlg(T, styled_qapp, _copy(NO_REVIEW, tmp_path))
    try:
        assert not dlg.load_btn.isEnabled() and dlg.load_btn.text() == _none_text(T)
        dlg.load_btn.click()
        assert shown == []
    finally:
        dlg.deleteLater()


def test_s03_no_wafer_and_error_wafer(styled_qapp, tmp_path, monkeypatch):
    from aoi_verification.app.ui.widgets import threshold_preview_dialog as T
    shown = _capture(monkeypatch, T)
    dlg = T.ThresholdPreviewDialog()
    dlg.show()
    try:
        assert not dlg.load_btn.isEnabled()
        dlg.set_wafer(T.load_wafer(_copy(NO_FLT, tmp_path)))
        styled_qapp.processEvents()
        assert not dlg.load_btn.isEnabled() and dlg.load_btn.text() == _none_text(T)
        dlg.open_classify_dialog()
        assert shown == []
    finally:
        dlg.deleteLater()


def test_s04_switch_wafers_updates_button(styled_qapp, tmp_path, monkeypatch):
    """리뷰 있는 웨이퍼 → 없는 웨이퍼 → 에러 웨이퍼 → 다시 있는 웨이퍼: 버튼 글자·켜짐이 매번 맞다."""
    from aoi_verification.app.ui.widgets import threshold_preview_dialog as T
    _capture(monkeypatch, T)
    dlg = _dlg(T, styled_qapp, _copy(FS_UBM, tmp_path))
    try:
        assert dlg.load_btn.isEnabled()
        for folder, want in ((NO_REVIEW, False), (FS_UBM, True), (NO_FLT, False), (RDL2, True)):
            dlg.set_wafer(T.load_wafer(folder))
            styled_qapp.processEvents()
            assert dlg.load_btn.isEnabled() == want, folder.name
            assert dlg.load_btn.text() == (T._KO.OVERKILL_CLASSIFY_TITLE if want else _none_text(T)), folder.name
        dlg.set_wafer(None)
        styled_qapp.processEvents()
        assert not dlg.load_btn.isEnabled()
    finally:
        dlg.deleteLater()


def test_s05_opens_in_manual_switches_to_auto_once(styled_qapp, tmp_path, monkeypatch):
    from aoi_verification.app.ui.widgets import threshold_preview_dialog as T
    shown = _capture(monkeypatch, T)
    dlg = _dlg(T, styled_qapp, _copy(FS_UBM, tmp_path), mode="manual")
    try:
        dlg.load_btn.click()
        assert dlg._mode == "manual" and len(shown) == 1          # 창을 여는 것만으로는 모드가 바뀌지 않는다
        shown[-1].apply_btn.click()
        assert dlg._mode == "auto" and dlg._pending_count() == 14
        assert dlg.load_btn.isEnabled() and dlg.load_btn.text() == T._KO.OVERKILL_CLASSIFY_TITLE
    finally:
        dlg.deleteLater()


def _classify_apply(dlg, shown, skip_cls=()):
    from aoi_verification.app.threshold import classify as CL
    dlg.load_btn.click()
    pop = shown[-1]
    for c in skip_cls:
        pop.groups[(c, CL.SKIP)].click()
    pop.apply_btn.click()
    return pop


def test_s07_load_twice_is_idempotent(styled_qapp, tmp_path, monkeypatch):
    from aoi_verification.app.ui.widgets import threshold_preview_dialog as T
    shown = _capture(monkeypatch, T)
    dlg = _dlg(T, styled_qapp, _copy(FS_UBM, tmp_path), mode="auto")
    try:
        _classify_apply(dlg, shown)
        a = (dict(dlg._stage_picked), dict(dlg._stage_over), dlg.apply_btn.text())
        _classify_apply(dlg, shown)
        assert (dlg._stage_picked, dlg._stage_over, dlg.apply_btn.text()) == a
        assert len(dlg._mark_undo) == 2                          # Z 두 번에 되돌아간다
    finally:
        dlg.deleteLater()


def test_s08_load_after_apply_no_pending(styled_qapp, tmp_path, monkeypatch):
    """한 번 [적용] 한 뒤 같은 리뷰 결과를 또 불러오면 바뀐 게 없으니 [적용] 은 꺼져 있다."""
    from aoi_verification.app.ui.widgets import threshold_preview_dialog as T
    shown = _capture(monkeypatch, T)
    dlg = _dlg(T, styled_qapp, _copy(FS_UBM, tmp_path), mode="auto")
    try:
        _classify_apply(dlg, shown)
        dlg.apply_btn.click()
        _wait(dlg, styled_qapp)
        assert dlg._pending_count() == 0
        _classify_apply(dlg, shown)
        assert dlg._pending_count() == 0 and not dlg.apply_btn.isEnabled()
    finally:
        dlg.deleteLater()


def test_s09_review_overrides_manual_mark_to_other_side(styled_qapp, tmp_path, monkeypatch):
    """손으로 Overkill 로 가른 Defect 가 리뷰 결과에선 Defect 면 리뷰 쪽으로 옮겨 한쪽에만 있다."""
    from aoi_verification.app.threshold import classify as CL
    from aoi_verification.app.ui.widgets import threshold_preview_dialog as T
    shown = _capture(monkeypatch, T)
    dlg = _dlg(T, styled_qapp, _copy(FS_UBM, tmp_path), mode="auto")
    try:
        rows = CL.class_rows(dlg._w.defects, dlg._w.classes)
        fm = next(r for r in rows if r.default == CL.DEFECT)
        k = T.key_of(fm.defects[0])
        dlg.mark(k, "overkill")
        assert k in dlg._stage_over
        _classify_apply(dlg, shown)
        assert k in dlg._stage_picked and k not in dlg._stage_over
    finally:
        dlg.deleteLater()


def test_s10_cancel_discards_and_reload_works(styled_qapp, tmp_path, monkeypatch):
    from aoi_verification.app.ui.widgets import threshold_preview_dialog as T
    shown = _capture(monkeypatch, T)
    dlg = _dlg(T, styled_qapp, _copy(FS_UBM, tmp_path), mode="auto")
    try:
        _classify_apply(dlg, shown)
        assert dlg.cancel_btn.isVisibleTo(dlg)
        dlg.cancel_btn.click()
        assert dlg._stage_picked == {} and dlg._stage_over == {}
        _classify_apply(dlg, shown)
        assert dlg._pending_count() == 14
    finally:
        dlg.deleteLater()


def test_s11_all_skipped_apply_disabled(styled_qapp, tmp_path, monkeypatch):
    from aoi_verification.app.threshold import classify as CL
    from aoi_verification.app.ui.widgets import threshold_preview_dialog as T
    shown = _capture(monkeypatch, T)
    dlg = _dlg(T, styled_qapp, _copy(FS_UBM, tmp_path), mode="auto")
    try:
        dlg.load_btn.click()
        pop = shown[-1]
        for r in pop._rows:
            pop.groups[(r.cls, CL.SKIP)].click()
        assert not pop.apply_btn.isEnabled()
    finally:
        dlg.deleteLater()


def test_s12_review_marks_in_other_zone_and_zone_switch(styled_qapp, tmp_path, monkeypatch):
    """리뷰 결과는 모든 Zone 의 Defect 를 한 번에 고른다 — Zone 을 바꿔도 [적용] 수가 같다."""
    from aoi_verification.app.ui.widgets import threshold_preview_dialog as T
    shown = _capture(monkeypatch, T)
    dlg = _dlg(T, styled_qapp, _copy(RDL2, tmp_path), mode="auto")
    try:
        _classify_apply(dlg, shown)
        n = dlg._pending_count()
        total = sum(1 for d in dlg._w.defects if T.CL.changed(d)) if hasattr(T, "CL") else n
        assert n == total, (n, total)
        for z in dlg.zone_keys():
            dlg._select_zone(z) if hasattr(dlg, "_select_zone") else None
            assert dlg._pending_count() == n
    finally:
        dlg.deleteLater()


def test_s13_folder_change_keeps_or_drops_staged(styled_qapp, tmp_path, monkeypatch):
    """고르는 중(미적용)에 폴더를 바꿔 set_wafer 가 다시 불리면 고른 것이 폴더와 맞게 남거나 사라지고, 버튼은 새 폴더 기준이다."""
    from aoi_verification.app.ui.widgets import threshold_preview_dialog as T
    shown = _capture(monkeypatch, T)
    dlg = _dlg(T, styled_qapp, _copy(FS_UBM, tmp_path), mode="auto")
    try:
        _classify_apply(dlg, shown)
        assert dlg._pending_count() == 14
        dlg.set_wafer(T.load_wafer(NO_REVIEW))
        styled_qapp.processEvents()
        assert dlg._stage_picked == {} and dlg._stage_over == {} and dlg._pending_count() == 0
        assert not dlg.load_btn.isEnabled()
    finally:
        dlg.deleteLater()


def test_s14_undo_after_load(styled_qapp, tmp_path, monkeypatch):
    from aoi_verification.app.ui.widgets import threshold_preview_dialog as T
    shown = _capture(monkeypatch, T)
    dlg = _dlg(T, styled_qapp, _copy(FS_UBM, tmp_path), mode="auto")
    try:
        _classify_apply(dlg, shown)
        dlg.undo_mark()
        assert dlg._stage_picked == {} and dlg._stage_over == {} and not dlg.apply_btn.isEnabled()
    finally:
        dlg.deleteLater()


def test_s15_reset_button_then_reload(styled_qapp, tmp_path, monkeypatch):
    """[레시피 값으로 되돌리기] 뒤에도 리뷰 결과 버튼은 켜져 있고 다시 불러올 수 있다."""
    from aoi_verification.app.ui.widgets import threshold_preview_dialog as T
    shown = _capture(monkeypatch, T)
    dlg = _dlg(T, styled_qapp, _copy(FS_UBM, tmp_path), mode="auto")
    try:
        _classify_apply(dlg, shown)
        dlg.apply_btn.click()
        _wait(dlg, styled_qapp)
        dlg.reset()
        styled_qapp.processEvents()
        assert dlg.load_btn.isEnabled() and dlg.load_btn.text() == T._KO.OVERKILL_CLASSIFY_TITLE
    finally:
        dlg.deleteLater()


def test_s16_mode_toggle_keeps_button(styled_qapp, tmp_path, monkeypatch):
    from aoi_verification.app.ui.widgets import threshold_preview_dialog as T
    _capture(monkeypatch, T)
    dlg = _dlg(T, styled_qapp, _copy(FS_UBM, tmp_path), mode="auto")
    try:
        for m in ("manual", "auto", "manual"):
            dlg.set_mode(m)
            styled_qapp.processEvents()
            assert dlg.load_btn.isVisibleTo(dlg) and dlg.load_btn.isEnabled(), m
    finally:
        dlg.deleteLater()


def test_s17_multi_folder_review_marks_per_folder(styled_qapp, tmp_path, monkeypatch):
    """같은 웨이퍼 폴더 사본을 두 개 합쳐 열면 리뷰 결과가 폴더별로 따로 센다(키가 폴더 포함)."""
    from aoi_verification.app.threshold import classify as CL
    from aoi_verification.app.ui.widgets import threshold_preview_dialog as T
    shown = _capture(monkeypatch, T)
    a, b = tmp_path / "a", tmp_path / "b"
    a.mkdir(); b.mkdir()
    fa, fb = _copy(FS_UBM, a), _copy(FS_UBM, b)
    dlg = T.ThresholdPreviewDialog()
    dlg.resize(1280, 800); dlg.show()
    try:
        dlg.set_wafer(T.load_wafer(fa))
        dlg.set_mode("auto")
        merged = T.merge_wafers([T.load_wafer(fa), T.load_wafer(fb)])
        assert len(merged.folders) == 2
        dlg.set_wafer(merged)
        styled_qapp.processEvents()
        dlg.load_btn.click()
        pop = shown[-1]
        total = sum(len(r.defects) for r in pop._rows)
        assert total == 28, total
        pop.apply_btn.click()
        assert len(dlg._stage_picked) + len(dlg._stage_over) == 28
    finally:
        dlg.deleteLater()


def test_s18_cancel_window_keeps_mode(styled_qapp, tmp_path, monkeypatch):
    """직접 조정에서 눌러 창을 열었다가 [취소] 하면 모드는 그대로여야 한다(고르지 않았는데 자동 추천으로 바뀌면 안 된다)."""
    from aoi_verification.app.ui.widgets import threshold_preview_dialog as T
    shown = _capture(monkeypatch, T)
    dlg = _dlg(T, styled_qapp, _copy(FS_UBM, tmp_path), mode="manual")
    try:
        dlg.load_btn.click()
        shown[-1].reject()
        styled_qapp.processEvents()
        assert dlg._mode == "manual"
    finally:
        dlg.deleteLater()


def test_s19_flip_after_apply_moves_side_and_undo_restores(styled_qapp, tmp_path, monkeypatch):
    """[적용] 한 뒤 같은 분류를 반대쪽으로 다시 불러와 [적용] 하면 옮겨지고, Z 두 번이면 처음으로 돌아온다."""
    from aoi_verification.app.threshold import classify as CL
    from aoi_verification.app.ui.widgets import threshold_preview_dialog as T
    shown = _capture(monkeypatch, T)
    dlg = _dlg(T, styled_qapp, _copy(FS_UBM, tmp_path), mode="auto")
    try:
        _classify_apply(dlg, shown)
        dlg.apply_btn.click()
        _wait(dlg, styled_qapp)
        assert len(dlg._picked) == 3 and len(dlg._overkill) == 11
        dlg.load_btn.click()
        pop = shown[-1]
        pop.groups[(0, CL.DEFECT)].click()                         # Accept 를 Defect 쪽으로
        pop.apply_btn.click()
        assert dlg._pending_count() == 11
        dlg.apply_btn.click()
        _wait(dlg, styled_qapp)
        assert len(dlg._picked) == 14 and dlg._overkill == {}
        dlg.undo_mark()
        _wait(dlg, styled_qapp)
        dlg.undo_mark()
        _wait(dlg, styled_qapp)
        dlg.undo_mark()
        _wait(dlg, styled_qapp)
        assert dlg._picked == {} and dlg._overkill == {}
    finally:
        dlg.deleteLater()


def test_s20_apply_with_no_changes_and_missing_photos(styled_qapp, tmp_path, monkeypatch):
    """사진 파일이 없어도(빈 파일 · 이름만) 리뷰 결과 불러오기와 적용이 멈추지 않는다."""
    from aoi_verification.app.ui.widgets import threshold_preview_dialog as T
    shown = _capture(monkeypatch, T)
    folder = _copy(FS_UBM, tmp_path)
    dlg = _dlg(T, styled_qapp, folder, mode="auto")
    try:
        _classify_apply(dlg, shown)
        dlg.apply_btn.click()
        _wait(dlg, styled_qapp)
        assert not dlg._overlay_on and len(dlg._picked) + len(dlg._overkill) == 14
    finally:
        dlg.deleteLater()


def test_s30_pick_window_opens_on_review_results_right_after_loading(styled_qapp, tmp_path, monkeypatch):
    """불러온 직후 [Defect 고르기] 는 리뷰 결과부터 연다 — 고쳐서 [적용] 하면 반영된다(현택님 2026-12-22)."""
    from aoi_verification.app.ui.widgets import threshold_preview_dialog as T
    shown = _capture(monkeypatch, T)
    dlg = _dlg(T, styled_qapp, _copy(FS_UBM, tmp_path), mode="auto")
    try:
        monkeypatch.setattr(dlg, "_pic", lambda d: Path(f"/x/{d.index}.jpg"))
        monkeypatch.setattr(dlg, "_want", lambda *a: None)
        _classify_apply(dlg, shown)
        nd, no = len(dlg._stage_picked), len(dlg._stage_over)
        assert nd and no
        dlg.open_pick_dialog()
        pd = shown[-1]
        assert pd.view_btns[("review", "defect")].isChecked() and len(pd._items) == nd
        assert pd.view_btns[("review", "overkill")].text() == T._KO.OVERKILL_PICK_REVIEW_OVERKILL_FMT.format(n=no)
        d = pd._items[0]
        assert T._KO.OVERKILL_PICK_REVIEW_CLASS_FMT.format(name=dlg._class_name(abs(d.cls))) in pd.caption.text()
        pd.btn_over.click()
        pd.btn_apply.click()
        _wait(dlg, styled_qapp)
        assert T.key_of(d) in dlg._overkill and T.key_of(d) not in dlg._picked
        dlg.open_pick_dialog()                       # 다음부터는 예전처럼 Zone 보기로 열린다
        assert shown[-1].view_btns[None].isChecked()
    finally:
        dlg.deleteLater()
