"""WaferID 오타 짝짓기(`models.slot.typo_pairs`) 회귀 가드.

사용자 확정(2026-12-06): 이름만으로 2글자, 카세트 슬롯 번호가 같으면 4글자까지 오타로 본다.
여기에 체크 문자 · 후보 하나 · 슬롯 번호 다르면 안 묶음 안전장치를 더했다.
⚠ '슬롯 번호가 같으면 같은 웨이퍼' 는 아직 실물로 확인하지 못한 **가정**이다(저장소 자료에 짝이 없음).
안전장치 근거(R3):
  - 같은 LOT 의 서로 다른 웨이퍼가 2글자만 다른 쌍 57/927 — `관측` (저장소 실물 WaferID 64개)
  - 실물 WaferID 76개 전부 SEMI 체크 문자 통과 — `관측`
  - 오타 예시 문자열 — `합성` (실물 ID 에서 글자를 바꾼 것)
"""
from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

import pytest

from aoi_verification.app.models.slot import (ImageItem, ScanResult, Slot, edit_distance,
                                              merge_unmatched_by_wafer_id, semi_id_ok,
                                              typo_pairs)

REAL = ["27125628EWA5", "27125630EWA5", "00MEU018XYG1", "W6459076XYG1",
        "31266516EWD2", "19246095EWB7", "08235234EWA1", "00NVD325XYE7"]


class TestChecksum:
    @pytest.mark.parametrize("wid", REAL)
    def test_real_ids_pass(self, wid):
        assert semi_id_ok(wid)
        assert semi_id_ok(f" {wid.lower()} ")        # 대소문자 · 앞뒤 공백 무시

    @pytest.mark.parametrize("typo", [
        "27125629EWA5",     # 숫자 하나 바뀜
        "27125682EWA5",     # 두 글자 자리 바뀜
        "2712562EWA5",      # 한 글자 빠짐
        "271256288EWA5",    # 한 글자 더해짐
        "27125628EWA6",     # 체크 문자 오타
        "00MEU0I8XYG1",     # 1 ↔ I
    ])
    def test_typos_fail(self, typo):
        assert not semi_id_ok(typo)

    @pytest.mark.parametrize("name", ["", "slot01", "A0", "2026-12-04-10-20_4"])
    def test_non_ids_fail(self, name):
        assert not semi_id_ok(name)

    def test_edit_distance(self):
        assert edit_distance("27125628EWA5", "27125630EWA5") == 2
        assert edit_distance("2712562EWA5", "27125628EWA5") == 1
        assert edit_distance("abc", "abc") == 0


def _pairs(ref, val):
    return [(r, v, g, d) for r, v, g, d, _n in typo_pairs(ref, val)]


class TestTypoPairs:
    def test_one_char_typo_name_only(self):
        assert _pairs({"27125629EWA5": ("27125629EWA5", None)},
                      {"27125628EWA5": ("27125628EWA5", None)}) == [
            ("27125629EWA5", "27125628EWA5", "27125628EWA5", 1)]

    def test_typo_on_either_side(self):
        """오타는 기준 · 검증 어느 쪽에도 날 수 있다(사용자 확인 '둘 다')."""
        got = _pairs({"27125628EWA5": ("27125628EWA5", None)},
                     {"27125682EWA5": ("27125682EWA5", None)})
        assert got == [("27125628EWA5", "27125682EWA5", "27125628EWA5", 2)]

    def test_name_only_limit_is_two(self):
        typo3 = "27135639EWA5"          # 27125628EWA5 에서 3글자
        assert edit_distance(typo3, "27125628EWA5") == 3 and not semi_id_ok(typo3)
        assert _pairs({typo3: (typo3, None)}, {"27125628EWA5": ("27125628EWA5", None)}) == []
        assert _pairs({typo3: (typo3, "5")}, {"27125628EWA5": ("27125628EWA5", None)}) == []

    def test_same_slot_allows_four(self):
        typo4 = "27135639EVA5"          # 4글자
        assert edit_distance(typo4, "27125628EWA5") == 4 and not semi_id_ok(typo4)
        assert _pairs({typo4: (typo4, "5")}, {"27125628EWA5": ("27125628EWA5", "5")}) == [
            (typo4, "27125628EWA5", "27125628EWA5", 4)]
        typo5 = "27135639EVA6"
        assert edit_distance(typo5, "27125628EWA5") == 5
        assert _pairs({typo5: (typo5, "5")}, {"27125628EWA5": ("27125628EWA5", "5")}) == []

    def test_different_slot_never_pairs(self):
        assert _pairs({"27125629EWA5": ("27125629EWA5", "4")},
                      {"27125628EWA5": ("27125628EWA5", "5")}) == []

    def test_two_real_ids_are_different_wafers(self):
        """2글자만 달라도 둘 다 체크가 맞으면 서로 다른 웨이퍼다(실물 57쌍) — 슬롯이 같아도."""
        assert _pairs({"27125628EWA5": ("27125628EWA5", "5")},
                      {"27125630EWA5": ("27125630EWA5", "5")}) == []

    def test_two_typos_are_not_paired(self):
        assert _pairs({"27125629EWA5": ("27125629EWA5", None)},
                      {"27125627EWA5": ("27125627EWA5", None)}) == []

    def test_ambiguous_candidates_are_left_alone(self):
        """오타 이름에서 2글자 안에 진짜 ID 가 둘이면 고르지 않는다."""
        typo = "27125620EWA5"           # 28 과도 30 과도 1글자
        assert not semi_id_ok(typo)
        assert _pairs({typo: (typo, None)},
                      {"27125628EWA5": ("27125628EWA5", None),
                       "27125630EWA5": ("27125630EWA5", None)}) == []

    def test_slot_breaks_the_tie(self):
        typo = "27125620EWA5"
        assert _pairs({typo: (typo, "5")},
                      {"27125628EWA5": ("27125628EWA5", "5"),
                       "27125630EWA5": ("27125630EWA5", "6")}) == [
            (typo, "27125628EWA5", "27125628EWA5", 1)]

    def test_two_typos_claiming_one_id_are_left_alone(self):
        assert _pairs({"27125629EWA5": ("27125629EWA5", None),
                       "27125627EWA5": ("27125627EWA5", None)},
                      {"27125628EWA5": ("27125628EWA5", None)}) == []

    def test_unread_key_is_skipped(self):
        assert _pairs({"2026-12-04_4": (None, "4")},
                      {"27125628EWA5": ("27125628EWA5", "4")}) == []


class TestMerge:
    def _sr(self, ref_names, val_names):
        slots = {}
        for n in ref_names:
            slots[n] = Slot(name=n, ref_images=[ImageItem(n, Path(f"r/{n}/a.jpg"), "ref")],
                            ref_dir=Path(f"r/{n}"))
        for n in val_names:
            slots[n] = Slot(name=n, val_images=[ImageItem(n, Path(f"v/{n}/b.jpg"), "val")],
                            val_dir=Path(f"v/{n}"))
        return ScanResult(slots=slots, ref_only=list(ref_names), val_only=list(val_names))

    def test_kla_typo_is_merged_under_the_good_id(self):
        """KLA(기준, 폴더명은 시각) WaferID 오타 ↔ Camtek 폴더명 — slot명은 바른 ID."""
        sr = self._sr(["2026-12-04-10-20_5"], ["27125628EWA5"])
        ref = {"2026-12-04-10-20_5": ("27125629EWA5", "5")}
        val = {"27125628EWA5": ("27125628EWA5", "5")}
        pairs = typo_pairs(ref, val)
        merged = merge_unmatched_by_wafer_id(sr, {r: g for r, _v, g, *_ in pairs},
                                             {v: g for _r, v, g, *_ in pairs})
        assert merged == [("2026-12-04-10-20_5", "27125628EWA5")]
        assert sr.ref_only == [] and sr.val_only == []
        slot = sr.slots["27125628EWA5"]
        assert slot.has_both and slot.ref_dir == Path("r/2026-12-04-10-20_5")


class TestMainWindowHook:
    def test_merges_and_moves_kla_folder_label(self, monkeypatch):
        mw = pytest.importorskip("aoi_verification.app.ui.main_window")
        shown = []
        monkeypatch.setattr(mw.sheets, "info", lambda *a, **k: shown.append(a[2]))
        sr = TestMerge()._sr(["2026-12-04-10-20_5"], ["27125628EWA5"])
        fake = SimpleNamespace(
            _slot_meta_ref={"2026-12-04-10-20_5": {"slot": "27125629EWA5", "method": "info",
                                                   "slot_no": "5"}},
            _slot_meta_val={"27125628EWA5": {"slot": None, "method": "plain"}},
            _kla_folders={"27125629EWA5": "2026-12-04-10-20_5"},
            _loading=SimpleNamespace(hide_overlay=lambda: None))
        # 검증 폴더의 ActiveSlot 은 없는 폴더라 None — 이름만 1글자라 2글자 규칙으로 묶인다.
        note = mw.MainWindow._merge_wafer_id_typos(fake, sr)
        assert "27125628EWA5" in sr.slots and sr.slots["27125628EWA5"].has_both
        assert fake._kla_folders == {"27125628EWA5": "2026-12-04-10-20_5"}
        # P11 — 시트를 따로 띄우지 않고 안내 글을 돌려준다('스캔 확인' 한 장에 모인다).
        assert shown == []
        assert "27125629EWA5" in note and "1글자" in note

    def test_multi_lot_names_are_left_alone(self, monkeypatch):
        """여러 LOT 은 slot명에 LOT 접두가 붙는다 — 묶으면 접두가 빠지므로 손대지 않는다."""
        mw = pytest.importorskip("aoi_verification.app.ui.main_window")
        monkeypatch.setattr(mw.sheets, "info", lambda *a, **k: None)
        sr = TestMerge()._sr(["L1/27125629EWA5"], ["L1/27125628EWA5"])
        fake = SimpleNamespace(_slot_meta_ref=None, _slot_meta_val=None, _kla_folders={},
                               _loading=SimpleNamespace(hide_overlay=lambda: None))
        mw.MainWindow._merge_wafer_id_typos(fake, sr)
        assert sr.ref_only == ["L1/27125629EWA5"] and sr.val_only == ["L1/27125628EWA5"]

    def test_nothing_to_do_shows_nothing(self, monkeypatch):
        mw = pytest.importorskip("aoi_verification.app.ui.main_window")
        shown = []
        monkeypatch.setattr(mw.sheets, "info", lambda *a, **k: shown.append(a))
        sr = TestMerge()._sr(["27125628EWA5"], ["27125630EWA5"])
        fake = SimpleNamespace(_slot_meta_ref=None, _slot_meta_val=None, _kla_folders={},
                               _loading=SimpleNamespace(hide_overlay=lambda: None))
        mw.MainWindow._merge_wafer_id_typos(fake, sr)
        assert sr.ref_only == ["27125628EWA5"] and sr.val_only == ["27125630EWA5"]
        assert shown == []
