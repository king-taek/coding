"""개발자 모드 '좌표 검증 자료' — 버튼 노출 · 자료 모으기(실물 VPK) · LOT 시프트 표 · Scan 위치 찍기.

출처(R3): VPK 는 저장소 실물 폴더(사진은 이름대로 만든 빈 파일, `파일`), 시프트 · Scan 은 `합성`.
"""
from __future__ import annotations

import importlib.util
import shutil
import zipfile
from pathlib import Path

import pytest

from aoi_verification.app.coords import clear_caches, scan_image
from aoi_verification.app.utils import prefs

ROOT = Path(__file__).resolve().parents[2]
VPK = ROOT / "dev" / "좌표 확인" / "KLA_Camtek(TB500 RDL4)" / "VPK"
_IMG = {".jpg", ".jpeg", ".png", ".bmp", ".tif", ".tiff", ".gif"}


@pytest.fixture(autouse=True)
def _fresh():
    clear_caches()
    yield
    clear_caches()


def _materialize(src: Path, dst: Path) -> Path:
    shutil.copytree(src, dst)
    for t in dst.rglob("사진목록.txt"):
        for ln in t.read_text(encoding="utf-8").splitlines():
            if ln.strip() and not ln.startswith("#"):
                (t.parent / ln.strip()).touch()
    return dst


# ── 버튼 ───────────────────────────────────────────────────────────────────
def test_verify_button_shows_only_in_dev_mode(styled_qapp, monkeypatch):
    from aoi_verification.app.ui import main_window as mw
    monkeypatch.setattr(mw.MainWindow, "_open_dev_mode", lambda self: None)
    win = mw.MainWindow()
    try:
        assert not win._verify_btn.isVisibleTo(win)
        win._toggle_dev_mode()
        assert prefs.load().dev_mode and win._verify_btn.isVisibleTo(win)
        win._toggle_dev_mode()
        assert not win._verify_btn.isVisibleTo(win)
    finally:
        win.close()


def test_dialog_needs_both_folders_to_collect(styled_qapp, tmp_path):
    from aoi_verification.app.ui.widgets.verify_collect_dialog import VerifyCollectDialog
    dlg = VerifyCollectDialog()
    dlg.ref_edit.setText(str(tmp_path))
    dlg.val_edit.setText("")
    dlg._on_collect()
    assert dlg.action is None and dlg.status.text()
    dlg.val_edit.setText(str(tmp_path))
    dlg._on_collect()
    assert dlg.action == "collect" and dlg.ref == tmp_path
    dlg.deleteLater()


# ── 자료 모으기(실물 VPK: KLA 4F-K1 ↔ Camtek AOI-20) ───────────────────────
def test_collect_on_real_kla_camtek(tmp_path):
    from aoi_verification.app.workers import verify_collect as vc
    base = _materialize(VPK, tmp_path / "vpk")
    dst = tmp_path / "out.zip"
    summ = vc.collect(base / "KLA", base / "Camtek", dst)
    text = "\n".join(summ)
    assert "짝지은 슬롯 24" in text
    assert "번호 차 분포 {(0, 0):" in text               # 장비 간 번호 차 0(관측과 같다)
    assert "경계 띠 짝(B1) 0쌍" in text
    z = zipfile.ZipFile(dst)
    names = z.namelist()
    assert {"좌표표.tsv", "기하표.tsv", "짝표.tsv", "시프트표.tsv", "슬롯번호.tsv", "보고.txt"} <= set(names)
    assert not [n for n in names if Path(n).suffix.lower() in _IMG]
    assert len(names) == len(set(names))
    head = z.read("기하표.tsv").decode().splitlines()[0].split("\t")
    assert {"source", "center_col_origin", "center_row_total", "test_plan", "map_cells"} <= set(head)


def test_refold_moves_across_die_edges():
    from aoi_verification.app.workers.verify_collect import refold
    assert refold(37248.0, 15336.0, 4, 1, 37247.9, 44905.3)[2:] == (5, 1)     # 오른쪽 옆 die
    assert refold(-1.0, 10.0, 4, 1, 100.0, 100.0)[2:] == (3, 1)
    assert refold(10.0, 101.0, 4, 1, 100.0, 100.0)[2:] == (4, 0)              # y 는 아래로 → row 하나 작게
    assert refold(10.0, -1.0, 4, 1, 100.0, 100.0)[2:] == (4, 2)


# ── Conder LOT 시프트 표 ────────────────────────────────────────────────────
def _map(lot: Path, name: str, bad, cols: int = 9) -> None:
    row = " ".join("009" if c in bad else "000" for c in range(cols))
    (lot / f"{name}.txt").write_text(
        f"WAFER:{name}\nFNLOC:180\nROWCT:1\nCOLCT:{cols}\nBCEQU:000\nRowData:{row}\n", encoding="utf-8")


def _photos(slot: Path, cols, wafer="W1") -> None:
    slot.mkdir(parents=True, exist_ok=True)
    for i, c in enumerate(cols):
        (slot / f"R_DEV_REC_LOT_{wafer}_{c}_0_Foreign_{10.0 + i}_5.0.jpg").touch()


def _total(lot):
    from aoi_verification.app.workers.verify_collect import shift_rows
    return next(r for r in shift_rows(lot) if r["job"] == "(전체)")


def test_shift_table_agrees_when_the_map_is_clear(tmp_path):
    lot = tmp_path / "LOT"
    lot.mkdir()
    _map(lot, "W1", {1, 5, 12, 17}, cols=20)
    _photos(lot / "W1", (2, 6, 13, 18))
    t = _total(lot)
    assert t["now_shift"] == (1, 0) and t["now_confirmed"] is True
    assert t["proposal_shift"] == (1, 0) and t["best_cells"] == 4 and t["second_hits"] == 0


def test_shift_table_shows_the_ring_ambiguity(tmp_path):
    """불량 칸이 3칸 간격이면 시프트 −2 도 3장 중 2장을 맞힌다 — 지금은 ±1 을 먼저 봐 (1, 0) 으로 확정하고,
    강화안(±2 까지 한꺼번에 · 2등 10% 이하)은 '헷갈림 → 미확인' 이다(좌표 점검 L4)."""
    lot = tmp_path / "LOT"
    lot.mkdir()
    _map(lot, "W1", {1, 4, 7})
    _photos(lot / "W1", (2, 5, 8))
    t = _total(lot)
    assert t["now_shift"] == (1, 0) and t["now_confirmed"] is True
    assert t["proposal_shift"] == "미확인" and t["second"] == (-2, 0) and t["second_hits"] == 2


# ── Scan 위치 찍기 ─────────────────────────────────────────────────────────
def _synthetic_wafer(tmp_path: Path):
    spec = importlib.util.spec_from_file_location("t_cso", ROOT / "dev" / "tests" / "test_collect_scan_offset.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod._wafer(tmp_path, dx_um=30.0, dy_um=-20.0)


def test_scan_cases_use_the_app_prediction(tmp_path):
    pytest.importorskip("cv2")
    from aoi_verification.app.workers import scan_click
    w = _synthetic_wafer(tmp_path)
    cases, wafers, _log = scan_click.prepare(w.parent)
    assert wafers == [w] and len(cases) == 4
    for c in cases:
        m = scan_image.resolve(c["color"])
        assert c["cand"].uv == m.best.uv and c["cand"].box == m.best.box
    got = [scan_click.suggest(c) for c in cases if c["cpx"]]
    assert got and all(abs((a["u"] - c["cand"].uv[0]) * 0.77 - 30.0) < 2.0
                       for a, c in zip(got, [c for c in cases if c["cpx"]]))


def test_scan_click_dialog_records_the_click_and_saves(styled_qapp, tmp_path):
    pytest.importorskip("cv2")
    from PyQt6.QtCore import QPoint, Qt
    from PyQt6.QtTest import QTest
    from aoi_verification.app.ui.widgets.scan_click_dialog import ScanClickDialog
    from aoi_verification.app.workers import scan_click
    w = _synthetic_wafer(tmp_path)
    cases, wafers, log = scan_click.prepare(w.parent)
    dlg = ScanClickDialog(cases, wafers, log, tmp_path / "out")
    dlg.resize(1200, 700)
    dlg.show()
    styled_qapp.processEvents()
    v = dlg.scan
    QTest.mouseClick(v, Qt.MouseButton.LeftButton, pos=QPoint(v.width() // 2, v.height() // 2))
    cu, cv = dlg.results[0]["click"]
    u, vv = cases[0]["cand"].uv
    assert abs(cu - u) <= 2 and abs(cv - vv) <= 2
    QTest.keyClick(dlg, Qt.Key.Key_Return)
    QTest.keyClick(dlg, Qt.Key.Key_S)
    assert dlg.i == 2 and dlg.results[1]["status"] == "안 보임"
    dlg.finish()
    assert dlg.saved is not None and dlg.saved.exists()
    names = zipfile.ZipFile(dlg.saved).namelist()
    assert "측정.tsv" in names and not [n for n in names if Path(n).suffix.lower() in _IMG]
    assert "찍은 사진 1장" in dlg.summary[0]


# ── 버튼: 기본은 드라이브 훑기(묻지 않음), Shift 는 두 폴더 창 ─────────────────
def test_button_runs_the_drive_sweep_without_asking(styled_qapp, monkeypatch):
    """사용자 요청(2026-12-06): 누르면 연결된 드라이브를 훑는다 — 폴더를 묻지 않는다."""
    from types import SimpleNamespace

    from PyQt6.QtCore import Qt
    from PyQt6.QtWidgets import QApplication

    from aoi_verification.app.ui import main_window as mw
    sweeps, dialogs = [], []
    fake = SimpleNamespace(_start_verify_sweep=lambda: sweeps.append(1),
                           _start_verify_collect=lambda r, v: dialogs.append((r, v)))
    monkeypatch.setattr(QApplication, "keyboardModifiers", staticmethod(lambda: Qt.KeyboardModifier.NoModifier))
    mw.MainWindow._open_verify_collect(fake)
    assert sweeps == [1] and dialogs == []


def test_sweep_done_shows_zips_and_opens_folder(styled_qapp, tmp_path, monkeypatch):
    from types import SimpleNamespace

    from aoi_verification.app.ui import main_window as mw
    shown, opened = [], []
    monkeypatch.setattr(mw.sheets, "info", lambda *a, **k: shown.append(a[2]))
    fake = SimpleNamespace(_loading=SimpleNamespace(hide_overlay=lambda: None),
                           _open_folder=lambda d: opened.append(d))
    mw.MainWindow._on_sweep_done(fake, [str(tmp_path / "a.zip"), str(tmp_path / "a_2.zip")], ["끝: 끝까지"])
    assert "a_2.zip" in shown[0] and "끝: 끝까지" in shown[0] and opened == [tmp_path]
    assert fake._sweep_worker is None


def test_dialog_prefills_the_known_folders(styled_qapp):
    from aoi_verification.app.ui.widgets.verify_collect_dialog import VerifyCollectDialog
    from aoi_verification.app.workers import verify_collect as vc
    dlg = VerifyCollectDialog()
    assert dlg.ref_edit.text() == vc.KNOWN_REF and dlg.val_edit.text() == vc.KNOWN_VAL
    dlg.deleteLater()
