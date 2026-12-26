"""KLA 장비 확인 — 그림 카드 넷 + 오른쪽 아래 [취소] (현택님 2026-11-24 K1 A안, 자리는 2026-12-05 Q4).

- 넷(기준/검증/둘 다/KLA 아님)을 모두 유지한다(CLAUDE.md 규칙).  대등하다 — 강조·기본값 없음.
- 카드를 누르면 바로 확정.  Enter 는 아무것도 누르지 않는다.
- [취소]·Esc 는 **검증 시작을 멈춘다** — 'KLA 아님'(None, 그냥 진행)과 다르다.
"""
from __future__ import annotations

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from types import SimpleNamespace

import pytest

pytest.importorskip("PyQt6.QtWidgets")

from PyQt6.QtCore import Qt                                          # noqa: E402
from PyQt6.QtTest import QTest                                       # noqa: E402
from PyQt6.QtWidgets import QDialog, QLabel                          # noqa: E402

from aoi_verification.app import i18n                                # noqa: E402
from aoi_verification.app.ui.widgets import kla_side_dialog as kd    # noqa: E402


@pytest.fixture
def dlg(styled_qapp):
    d = kd.KlaSideDialog()
    d.resize(680, 260)
    d.show()
    for _ in range(3):
        styled_qapp.processEvents()
    yield d
    d.hide()
    d.deleteLater()


def test_four_equal_picture_cards(dlg):
    K = i18n.KO
    assert list(dlg.cards) == ["ref", "val", "both", None]
    assert [c.label() for c in dlg.cards.values()] == \
        [K.KLA_SIDE_REF, K.KLA_SIDE_VAL, K.KLA_SIDE_BOTH, K.KLA_SIDE_NONE]
    for c in dlg.cards.values():
        assert c.property("role") == "option"
        assert not c.isDefault() and not c.autoDefault()
        assert c.accessibleName() == c.label()
        assert c.cursor().shape() == Qt.CursorShape.PointingHandCursor


def test_no_explanation_text(dlg):
    texts = [lb.text() for lb in dlg.findChildren(QLabel) if lb.text()]
    assert texts == [i18n.KO.KLA_ASK_TITLE]


@pytest.mark.parametrize("key", ["ref", "val", "both", None])
def test_one_click_confirms(dlg, key):
    dlg.cards[key].click()
    assert dlg.answer == key
    assert dlg.result() == QDialog.DialogCode.Accepted


@pytest.mark.parametrize("how", ["button", "esc"])
def test_cancel_and_escape_mean_stop(dlg, how):
    if how == "button":
        dlg.cancel_btn.click()
    else:
        QTest.keyClick(dlg, Qt.Key.Key_Escape)
    assert dlg.answer == kd.CANCEL
    assert dlg.answer is not None, "취소가 'KLA 아님' 과 같아졌다"
    assert dlg.result() == QDialog.DialogCode.Rejected


def test_enter_presses_nothing(dlg):
    dlg.cards["ref"].setFocus()
    QTest.keyClick(dlg.cards["ref"], Qt.Key.Key_Return)
    QTest.keyClick(dlg, Qt.Key.Key_Enter)
    assert dlg.isVisible() and dlg.answer == kd.CANCEL


def test_cancel_is_bottom_right(dlg):
    """Q4(사용자 결정 2026-12-05): 다른 팝업처럼 오른쪽 아래 — `popup_layout.dialog_row`."""
    from aoi_verification.app.ui import theme
    cancel = dlg.cancel_btn
    last = dlg.cards[None]
    assert cancel.geometry().right() >= last.geometry().right() - 2, "[취소] 가 오른쪽에 있지 않다"
    assert cancel.y() > last.y() + last.height(), "[취소] 가 카드 아래가 아니다"
    assert cancel.height() == theme.PROFILE.control_h_lg


# ── 메인 창: [취소] 는 시작을 멈추고, KLA 아님은 진행한다 ─────────────────────
def _scan_done_with(answer, detected=None, msgs=None):
    """``detected`` = 정보파일로 찾은 KLA 쪽(없으면 None → 묻는다)."""
    from aoi_verification.app.ui import main_window as mw
    calls = []
    sr = SimpleNamespace(slots={}, ref_only=["a"], val_only=["b"])
    me = SimpleNamespace(
        _scan_token=1, _scan_worker=None, _stage="scan", _scan=None,
        _stage_clock=lambda *a, **k: None,
        _input=SimpleNamespace(), _is_extract=lambda: False,
        _kla_machine_side=lambda inp: None,
        _detect_kla_side=lambda s, then: then(detected),
        _ask_kla_side=lambda: calls.append("ask") or answer,
        _loading=SimpleNamespace(hide_overlay=lambda: calls.append("hide")),    # 질문 창 뒤로 로딩 카드가 비치지 않게
        _cancel_scan=lambda: calls.append("cancel"),
        _resolve_and_merge_kla=lambda *a, **k: (calls.append("kla"),
                                                (msgs if msgs is not None else []).append(k.get("message"))),
        _after_slot_resolved=lambda s: calls.append("next"))
    me._on_kla_side_found = lambda *a: mw.MainWindow._on_kla_side_found(me, *a)
    me._kla_side_decided = lambda *a, **k: mw.MainWindow._kla_side_decided(me, *a, **k)
    mw.MainWindow._on_scan_done(me, 1, sr)
    return calls


@pytest.mark.parametrize("answer,want", [
    (kd.CANCEL, ["hide", "ask", "cancel"]),
    (None, ["hide", "ask", "next"]),
    ("ref", ["hide", "ask", "kla"]),
])
def test_main_window_cancel_stops_but_not_kla_goes_on(styled_qapp, answer, want):
    assert _scan_done_with(answer) == want


@pytest.mark.parametrize("found", ["ref", "val", "both"])
def test_info_file_decides_without_asking(styled_qapp, found):
    """B9 · R6(사용자 결정 2026-12-05): 정보파일로 KLA 쪽이 확인되면 묻지 않고, 진행 화면에 알린다."""
    msgs = []
    assert _scan_done_with(kd.CANCEL, detected=found, msgs=msgs) == ["kla"]
    assert msgs == [i18n.KO.KLA_FOUND_FMT.format(side=i18n.KO.KLA_FOUND_SIDE[found])]


def test_late_detection_after_cancel_is_dropped(styled_qapp):
    """읽는 중에 [중지] 로 스캔 세대가 바뀌면 늦게 온 판정은 버린다."""
    from aoi_verification.app.ui import main_window as mw
    calls = []
    me = SimpleNamespace(_scan_token=2, _stage="scan",
                         _kla_side_decided=lambda *a, **k: calls.append("go"))
    mw.MainWindow._on_kla_side_found(me, 1, SimpleNamespace(), "val")
    assert calls == []


def test_detect_reads_the_info_header_of_unpaired_folders(styled_qapp, tmp_path):
    """판정은 `kla_info.read_wafer_id`(좌표 보정 단계와 같은 함수) — 헤더가 없으면 None(→ 묻기)."""
    from aoi_verification.app.coords import kla_info
    from aoi_verification.app.ui import main_window as mw

    def folder(name, header):
        d = tmp_path / name
        d.mkdir()
        (d / "a.jpg").write_bytes(b"")
        if header is not None:
            (d / f"{name}.001").write_text(header, encoding="ascii")
        return d

    def run(ref_hdr, val_hdr):
        kla_info.read_header_ids.cache_clear()
        r, v = folder(f"r{len(list(tmp_path.iterdir()))}", ref_hdr), folder(f"v{len(list(tmp_path.iterdir()))}", val_hdr)
        sr = SimpleNamespace(ref_only=["s1"], val_only=["s2"],
                             slots={"s1": SimpleNamespace(ref_dir=r, val_dir=None),
                                    "s2": SimpleNamespace(ref_dir=None, val_dir=v)})
        got = []

        def read(jobs, then, message=None):
            then({(sd, n): w for sd, n, d in jobs if (w := kla_info.read_wafer_id(d))})

        me = SimpleNamespace(_stage="", _loading=SimpleNamespace(set_progress=lambda *a: None),
                             _read_kla_info=read)
        mw.MainWindow._detect_kla_side(me, sr, got.append)
        return got[0]

    hdr = 'WaferID "AB12345";\nSlot 3;\n'
    assert run(None, hdr) == "val"
    assert run(hdr, None) == "ref"
    assert run(hdr, hdr) == "both"
    assert run(None, None) is None
    assert run("", "") is None                     # 빈 .001(깨진 정보파일) — 묻는다


def test_main_window_asks_with_the_card_dialog(styled_qapp, monkeypatch):
    from aoi_verification.app.ui import main_window as mw
    seen = []

    def fake_run(d, **_k):
        seen.append(type(d).__name__)
        d.cards["val"].click()
        return d.result()

    monkeypatch.setattr(mw.sheets, "run", fake_run)
    assert mw.MainWindow._ask_kla_side(None) == "val"
    assert seen == ["KlaSideDialog"]


def test_all_camtek_folders_are_not_asked(styled_qapp, tmp_path):
    """짝 없는 폴더가 모두 Camtek 정보파일을 가지면 KLA 일 수 없다 — 'KLA 아님' 길로."""
    from aoi_verification.app.workers.kla_info_read import KlaInfoReadWorker

    def run(*names):
        jobs = []
        for i, name in enumerate(names):
            d = tmp_path / f"{len(list(tmp_path.iterdir()))}_{i}"
            d.mkdir()
            if name:
                (d / name).write_text("", encoding="ascii")
            jobs.append(("ref" if i else "val", d.name, d))
        w = KlaInfoReadWorker(jobs)
        w.run()
        return w.all_camtek

    assert run("ColorImageGrabingInfo.ini", "WaferInfo.ini")
    assert not run("WaferInfo.ini", None)      # 하나라도 없으면 지금처럼 묻는다
    assert not run()
    assert _scan_done_with(kd.CANCEL, detected="camtek") == ["next"]
