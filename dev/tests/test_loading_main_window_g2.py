"""로딩 · 메인 창 묶음 — 화면보호기 해제(B7), 업데이트 버튼(L5), 저장·OCR·설치 [중지](L7·L15),
KLA 정보파일 백그라운드 읽기(L4), 문구(C8·C24·C53·C55·C61·L6)."""
from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

import pytest

pytest.importorskip("PyQt6.QtWidgets")

from PyQt6.QtCore import QObject, pyqtSignal  # noqa: E402
from PyQt6.QtWidgets import QPushButton  # noqa: E402

from aoi_verification.app import i18n  # noqa: E402
from aoi_verification.app.ui import main_window as MW  # noqa: E402


class _Overlay:
    def __init__(self):
        self.hidden = 0
        self.progress: list = []

    def hide_overlay(self, *a, **k):
        self.hidden += 1

    def set_progress(self, d, t, m=""):
        self.progress.append((d, t, m))


class _Sig(QObject):
    progress = pyqtSignal(int, int, str)       # 진짜 저장 일꾼에 있는 신호
    done = pyqtSignal(str)
    failed = pyqtSignal(str)


class _Exp:
    def __init__(self):
        self.signals = _Sig()
        self.stopped = 0

    def isRunning(self):
        return True

    def stop(self):
        self.stopped += 1


# ── B7 ───────────────────────────────────────────────────────────────────
def test_scan_failure_releases_wakelock(styled_qapp, monkeypatch):
    rel: list = []
    monkeypatch.setattr(MW.wakelock, "release", lambda: rel.append(1))
    monkeypatch.setattr(MW.sheets, "warn", lambda *a, **k: None)
    win = MW.MainWindow.__new__(MW.MainWindow)
    win._scan_token, win._scan_worker, win._stage = 1, None, "scan"
    win._loading = _Overlay()
    win._multi = lambda: False
    win._leg_message = lambda m: m
    MW.MainWindow._on_scan_failed(win, 1, "boom")
    assert rel == [1]


def test_scan_failure_in_later_leg_keeps_wakelock(styled_qapp, monkeypatch):
    rel: list = []
    monkeypatch.setattr(MW.wakelock, "release", lambda: rel.append(1))
    monkeypatch.setattr(MW.sheets, "warn", lambda *a, **k: None)
    win = MW.MainWindow.__new__(MW.MainWindow)
    win._scan_token, win._scan_worker, win._stage = 1, None, "scan"
    win._loading = _Overlay()
    win._multi = lambda: True
    win._leg_idx = 1
    win._leg_message = lambda m: m
    win._multi_after_match_empty = lambda: None
    MW.MainWindow._on_scan_failed(win, 1, "boom")
    assert rel == []


def test_empty_queue_releases_wakelock(styled_qapp, monkeypatch):
    rel: list = []
    monkeypatch.setattr(MW.wakelock, "release", lambda: rel.append(1))
    monkeypatch.setattr(MW.sheets, "warn", lambda *a, **k: None)
    win = MW.MainWindow.__new__(MW.MainWindow)
    win._scan = SimpleNamespace(common_slot_names=[], slots={})
    win._input = object()
    MW.MainWindow._enter_stage2_auto_all(win)
    assert rel == [1]


# ── L5 ───────────────────────────────────────────────────────────────────
def test_update_button_shows_checking_text(styled_qapp):
    btn = QPushButton("업데이트 확인")
    win = MW.MainWindow.__new__(MW.MainWindow)
    win._setup_page = SimpleNamespace(update_btn=btn)
    MW.MainWindow._set_update_btn_busy(win, True)
    assert btn.text() == i18n.KO.UPDATE_BTN_CHECKING and not btn.isEnabled()
    MW.MainWindow._set_update_btn_busy(win, False)
    assert btn.text() == "업데이트 확인" and btn.isEnabled()


# ── L7 · L15 ─────────────────────────────────────────────────────────────
def test_extract_export_cancel_stops_worker_and_ignores_late_result(styled_qapp):
    exp = _Exp()
    got: list = []
    exp.signals.done.connect(got.append)
    win = MW.MainWindow.__new__(MW.MainWindow)
    win._extract_exporter = exp
    win._stage = ""
    win._loading = _Overlay()
    win._select_page = object()
    win._stack = SimpleNamespace(currentWidget=lambda: win._select_page)
    win._sync_rail = lambda w: None
    MW.MainWindow._on_loading_cancel(win)
    assert exp.stopped == 1 and win._loading.hidden == 1
    exp.signals.done.emit("x.xlsx")
    assert got == []                       # 늦은 완료가 화면을 되살리지 않는다


def test_cancel_stops_ocr_worker(styled_qapp):
    w = _Exp()
    win = MW.MainWindow.__new__(MW.MainWindow)
    win._stage = ""
    win._extract_exporter = None
    win._ocr_worker = w
    MW.MainWindow._on_loading_cancel(win)
    assert w.stopped == 1


def test_exporter_reports_file_write_before_saving(tmp_path):
    from aoi_verification.app.workers.exporter import ExcelExporter
    ex = ExcelExporter.__new__(ExcelExporter)
    import threading
    ex._stop = threading.Event()
    ex._dst = tmp_path / "out.xlsx"
    ex._prog_done = ex._prog_total = 7
    msgs: list = []
    ex.signals = SimpleNamespace(progress=SimpleNamespace(
        emit=lambda d, t, m: msgs.append((d, t, m))))

    class _Wb:
        sheetnames: list = []

        def __getitem__(self, k):
            raise KeyError(k)

        def save(self, p):
            msgs.append("save")
            open(p, "wb").write(b"x")

    import aoi_verification.app.workers.exporter as E
    E._strip_corporate_metadata = lambda p: None
    ex._save_workbook(_Wb(), 0.0)
    assert msgs[0] == (0, 0, i18n.KO.EXPORT_WRITING) and msgs[1] == "save"   # 쓰기는 양을 몰라 busy(L2)
    assert not (tmp_path / "out.xlsx.part").exists()


def test_exporter_stop_during_save_leaves_no_file(tmp_path):
    import threading
    import aoi_verification.app.workers.exporter as E
    ex = E.ExcelExporter.__new__(E.ExcelExporter)
    ex._stop = threading.Event()
    ex._dst = tmp_path / "out.xlsx"
    ex._prog_done = ex._prog_total = 0
    ex.signals = SimpleNamespace(progress=SimpleNamespace(emit=lambda *a: None))

    class _Wb:
        def __getitem__(self, k):
            raise KeyError(k)

        def save(self, p):
            open(p, "wb").write(b"half")
            ex._stop.set()                     # 쓰는 도중 [중지]

    E._strip_corporate_metadata = lambda p: None
    with pytest.raises(E._Cancelled):
        ex._save_workbook(_Wb(), 0.0)
    assert list(tmp_path.iterdir()) == []      # 반쯤 쓴 파일도, 결과 파일도 없다


# ── L4 ───────────────────────────────────────────────────────────────────
def test_kla_info_worker_reports_progress_and_reads(styled_qapp, tmp_path, monkeypatch):
    from aoi_verification.app.workers import kla_info_read as K
    monkeypatch.setattr(K.kla_info, "read_wafer_id",
                        lambda d: "WID" + d.name if d.name != "b" else None)
    jobs = [("ref", n, tmp_path / n) for n in ("a", "b", "c")]
    w = K.KlaInfoReadWorker(jobs)
    prog: list = []
    out: list = []
    w.signals.progress.connect(lambda d, t: prog.append((d, t)))
    w.signals.done.connect(out.append)
    w.run()
    assert prog[0] == (0, 3) and prog[-1] == (3, 3)
    assert out == [{("ref", "a"): "WIDa", ("ref", "c"): "WIDc"}]


def test_kla_info_worker_survives_a_folder_that_raises(styled_qapp, tmp_path, monkeypatch):
    """폴더 하나가 예외를 내도 나머지는 읽고 ``done`` 은 나간다 — 안 나가면 로딩이 끝나지 않는다."""
    from aoi_verification.app.workers import kla_info_read as K

    def read(d):
        if d.name == "b":
            raise RuntimeError("boom")
        return "WID" + d.name
    monkeypatch.setattr(K.kla_info, "read_wafer_id", read)
    w = K.KlaInfoReadWorker([("val", n, tmp_path / n) for n in ("a", "b", "c")])
    out: list = []
    w.signals.done.connect(out.append)
    w.run()
    assert out == [{("val", "a"): "WIDa", ("val", "c"): "WIDc"}] and not w.all_camtek


def test_kla_flags_keep_order_and_stop_early(tmp_path, monkeypatch):
    """나란히 읽어도 준 순서대로 답하고, 받는 쪽이 그만두면 줄 선 폴더는 읽지 않는다."""
    import time
    from aoi_verification.app.workers import kla_info_read as K
    read: list = []

    def slow(d):
        read.append(d.name)
        time.sleep(0.05 if d.name == "0" else 0.01)      # 첫 폴더가 가장 늦게 끝난다
        return "W" if int(d.name) % 2 == 0 else None
    monkeypatch.setattr(K.kla_info, "read_wafer_id", slow)
    dirs = [tmp_path / str(i) for i in range(4)]
    assert list(K.kla_flags([*dirs, None])) == [True, False, True, False, False]
    read.clear()
    assert any(K.kla_flags(tmp_path / str(i) for i in range(200)))
    time.sleep(0.1)
    assert len(read) < 60


def test_closing_the_app_while_reading_kla_info_ends_at_once():
    """읽는 중에 앱을 닫으면 줄 선 폴더를 기다리지 않고 바로, 조용히 끝난다 — 스레드 풀이면 다 읽고서야 강제 종료됐다."""
    import subprocess
    import sys
    code = """
import sys, time
from PyQt6.QtCore import QCoreApplication, QTimer
from aoi_verification.app.workers import kla_info_read as K
K.kla_info.read_wafer_id = lambda d: time.sleep(600)
app = QCoreApplication([])
keep = {K.KlaInfoReadWorker([("ref", str(i), str(i)) for i in range(20)])}
for w in keep: w.start()
QTimer.singleShot(200, app.quit)
app.exec()
sys.exit(0)
"""
    r = subprocess.run([sys.executable, "-c", code], cwd=Path(__file__).resolve().parents[2], timeout=60, capture_output=True)
    assert r.returncode == 0, r.stderr.decode(errors="replace")[-800:]


def test_kla_camtek_side_is_decided_by_the_first_differing_slot(tmp_path, monkeypatch):
    kla = {"r1", "v1", "v2", "r3"}                        # 1: 둘 다 KLA · 2: 검증만 · 3: 기준만
    monkeypatch.setattr(MW.kla_info, "read_wafer_id", lambda d: "W" if d.name in kla else None)

    def side(*names):
        win = SimpleNamespace(_scan=SimpleNamespace(common_slot_names=list(names), slots={
            n: SimpleNamespace(ref_images=[], val_images=[], ref_dir=tmp_path / f"r{n}", val_dir=tmp_path / f"v{n}")
            for n in names}))
        return MW.MainWindow._kla_camtek_side(win)
    assert side("1", "2", "3") == "val" and side("1", "3", "2") == "ref"
    assert side("1", "4") is None and side() is None


def test_read_kla_info_without_jobs_is_synchronous(styled_qapp):
    win = MW.MainWindow.__new__(MW.MainWindow)
    got: list = []
    MW.MainWindow._read_kla_info(win, [], got.append)
    assert got == [{}]


# ── 문구 ─────────────────────────────────────────────────────────────────
def test_wording():
    k = i18n.KO
    assert k.LOAD_KLA_INFO == "KLA 정보파일 읽는 중"
    assert k.LOAD_KLA_OCR == "KLA 웨이퍼 번호 읽는 중"
    assert "pip" not in k.UPDATE_DEPS_CHANGED and "git" not in k.UPDATE_DEPS_CHANGED
    assert "관리자에게 새 배포본을 요청하세요" in k.UPDATE_DEPS_CHANGED
    assert k.UPDATE_CONNECT_FAILED == "업데이트 서버에 연결하지 못했습니다. 인터넷·프록시를 확인하세요."
    assert k.WHATS_NEW_OK == "확인" and k.WHATS_NEW_KICKER_FMT.startswith("업데이트 · ")
