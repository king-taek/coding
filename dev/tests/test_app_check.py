"""앱 점검(scripts/internal/app_check.py) — 셈법은 손으로 만든 값으로, 맨 아래 둘은 앱을 실제로 띄워 본다."""
from __future__ import annotations

import importlib.util
import time
import warnings
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
_spec = importlib.util.spec_from_file_location("app_check", ROOT / "scripts" / "internal" / "app_check.py")
AC = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(AC)

BOTH = {"매칭 · 펼침", "매칭 · 접힘"}
OPEN, FOLDED = {"매칭 · 펼침"}, {"매칭 · 접힘"}


# ── 화면 견주기 ─────────────────────────────────────────────────────
def test_same_app_says_nothing():
    a = {("단추", "Defect 정보 조회"): BOTH, ("그림", "appLogo"): OPEN}
    assert AC.changes(a, a, {"X": "Defect 정보 조회"}) == []


def test_lost_picture_is_reported_with_the_screens_it_left():
    """10-29 에 실제로 있었던 일: 제목 줄을 지우며 로고까지 사라졌다."""
    a = {("그림", "appLogo"): {"매칭 · 펼침", "추출 · 펼침"}, ("글자", "작업"): OPEN}
    assert AC.changes(a, {("글자", "작업"): OPEN}, {}) == ["사라짐: 그림 ‘appLogo’ (매칭(펼침), 추출(펼침))"]


def test_lost_on_one_screen_only():
    a, b = {("칸", "JourneyRail"): BOTH}, {("칸", "JourneyRail"): FOLDED}
    assert AC.changes(a, b, {}) == ["사라짐: 칸 ‘JourneyRail’ (매칭(펼침))"]


def test_new_thing_is_reported():
    a = {("글자", "작업"): BOTH}
    assert AC.changes(a, {**a, ("단추", "도움말"): BOTH}, {}) == ["새로 생김: 단추 ‘도움말’ (매칭)"]


def test_renamed_and_old_word_left_in_the_folded_menu():
    """11-25 에 실제로 있었던 일: 긴 이름만 바꾸고 접힌 메뉴의 짧은 이름을 남겼다."""
    a = {("단추", "Defect 정보 조회"): OPEN, ("글자", "정보 조회"): FOLDED}
    b = {("단추", "Defect 정보"): OPEN, ("글자", "정보 조회"): FOLDED}
    assert AC.changes(a, b, {"BTN": "Defect 정보", "SHORT": "정보 조회"}) == [
        "이름 바뀜: 단추 ‘Defect 정보 조회’ → ‘Defect 정보’ (매칭(펼침))",
        "옛 이름이 남음: ‘정보 조회’ (매칭(접힘))"]


def test_old_word_left_in_a_string_no_screen_showed():
    a, b = {("단추", "Defect 정보 조회"): OPEN}, {("단추", "Defect 정보"): OPEN}
    assert AC.changes(a, b, {"BTN": "Defect 정보", "MENU": "사진 정보 조회 열기"})[-1] == (
        "옛 이름이 남음: ‘사진 정보 조회 열기’ (열어 보지 않은 자리 MENU)")


def test_common_word_does_not_flood_and_whole_old_name_comes_first():
    a, b = {("단추", "폴더 선택"): OPEN}, {("단추", "폴더 고르기"): OPEN}
    words = {f"W{i}": f"선택 {i}번" for i in range(40)} | {"GUIDE": "‘폴더 선택’ 을 누르세요"}
    got = AC.changes(a, b, words)
    assert got[1] == "옛 이름이 남음: ‘‘폴더 선택’ 을 누르세요’ (열어 보지 않은 자리 GUIDE)"
    assert got[-1] == "옛 이름이 남음: 36곳 더 (‘선택’)" and len(got) == 7


def test_icon_of_a_renamed_button_is_not_a_second_line():
    a = {("단추", "Defect 정보 조회"): OPEN, ("그림", "Defect 정보 조회 아이콘"): OPEN}
    b = {("단추", "Defect 정보"): OPEN, ("그림", "Defect 정보 아이콘"): OPEN}
    assert AC.changes(a, b, {}) == ["이름 바뀜: 단추 ‘Defect 정보 조회’ → ‘Defect 정보’ (매칭(펼침))"]


def test_icon_that_really_went_away_is_reported():
    a = {("단추", "매칭"): OPEN, ("그림", "매칭 아이콘"): OPEN}
    assert AC.changes(a, {("단추", "매칭"): OPEN}, {}) == ["사라짐: 그림 ‘매칭 아이콘’ (매칭(펼침))"]


def test_two_renames_at_once_are_paired_by_likeness():
    a = {("단추", "사진 저장"): OPEN, ("단추", "폴더 열기"): OPEN}
    b = {("단추", "폴더 바로 열기"): OPEN, ("단추", "사진 모두 저장"): OPEN}
    assert AC.changes(a, b, {}) == ["이름 바뀜: 단추 ‘사진 저장’ → ‘사진 모두 저장’ (매칭(펼침))",
                                    "이름 바뀜: 단추 ‘폴더 열기’ → ‘폴더 바로 열기’ (매칭(펼침))"]


def test_places_are_written_short():
    every = [f"{p} · {s}" for p in AC.PAGES.values() for s in ("펼침", "접힘")]
    assert AC.where(every) == "모든 화면"
    assert AC.where([p for p in every if p.endswith("펼침")]) == "모든 화면(펼침)"
    assert AC.where(["매칭 · 펼침", "매칭 · 접힘", "GL · 접힘"]) == "매칭, GL(접힘)"


def test_error_while_opening_a_screen_is_told_first():
    items = AC.parse(AC.SCREEN_LIST.read_text(encoding="utf-8"))
    same = {"screens": [[*item, sorted(at)] for item, at in items.items()], "words": {}}
    assert AC.screen_changes({**same, "errors": []}) == []
    assert AC.screen_changes({**same, "errors": ["KeyError: 'x'"]}) == ["화면을 여는 중 오류: KeyError: 'x'"]


def test_list_file_round_trip():
    every = {f"{p} · {s}" for p in AC.PAGES.values() for s in ("펼침", "접힘")}
    items = {("단추", "매칭"): every, ("그림", "appLogo"): {p for p in every if p.endswith("펼침")},
             ("글자", "기준 장비"): BOTH, ("칸", "NeonCard"): {"매칭 · 펼침", "GL · 접힘"}}
    text = AC.dump(items)
    assert AC.parse(text) == items
    assert "단추\t매칭\t모든 화면" in text.splitlines()


# ── 실제 조건으로 앱 띄워 보기 ──────────────────────────────────────
def measured(**over):
    return {"errors": [], "fold": {}, "sizes": {}, "folders": {}, **over}


def folder(**over):
    return {"폴더": {"opens": 0, "color": 0, "flt": 0, "points": 5, "freeze": 0.1, **over}}


def test_nothing_wrong_is_empty():
    assert AC.problems(measured(fold={"매칭": [100.0, 101.0, 100.0]}, sizes={"가장 작은 창": []}, folders=folder())) == {}


def test_error_while_starting():
    assert AC.problems(measured(errors=["KeyError: 'x'"])) == {"켜기: KeyError: 'x'": 1}


def test_icon_that_jumped_back_while_folding():
    """접은 뒤 자리가 달라진 것은 골든이 본다.  여기는 도중에 튀는 것만."""
    got = AC.problems(measured(fold={"매칭": [100.0, 112.0, 100.0], "추출": [140.0, 134.0, 125.0]}))
    assert got == {"접히는 도중: ‘매칭’ 아이콘이 튐(px)": 12}


def test_overlapping_buttons():
    got = AC.problems(measured(sizes={"가장 작은 창": [["매칭", "추출", 4]]}))
    assert got == {"가장 작은 창: ‘매칭’ · ‘추출’ 겹침(px)": 4}


def test_folder_that_opens_too_many_photos_or_shows_nothing():
    """12-13 에 실제로 있었던 일: 지도가 뜨기 전에 사진 수천 장을 하나씩 열었다."""
    assert AC.problems(measured(folders=folder(opens=3000))) == {"[폴더] 지도가 뜨기 전에 연 사진(장)": 3000}
    for kind in ("flt", "color"):
        assert AC.problems(measured(folders=folder(**{kind: 200}, points=0))) == {"[폴더] Defect 가 있는데 지도에 점이 없음": 1}
    assert AC.problems(measured(folders=folder(freeze=2.4))) == {"[폴더] 화면이 멈춤(초)": 2.4}


def test_frozen_time_leaves_out_a_busy_computer_but_not_a_long_wait(monkeypatch):
    """사진이나 회사 서버를 기다리며 굳은 것은 계산을 하지 않는다 — 계산한 시간만 재면 놓친다."""
    assert AC._held(lambda: time.sleep(0.05)) < 0.04
    monkeypatch.setattr(AC, "STUCK_S", 0.03)
    assert AC._held(lambda: time.sleep(0.05)) >= 0.05


def test_overlap_is_measured_on_real_buttons(styled_qapp):
    from PyQt6.QtWidgets import QPushButton, QWidget
    win = QWidget()
    for name, y in {"가": 0, "나": 30, "다": 100}.items():
        QPushButton(name, win).setGeometry(0, y, 80, 40)
    win.show()
    styled_qapp.processEvents()
    assert AC._overlaps(win) == [["가", "나", 10]]
    win.hide()


def test_only_new_or_grown_problems_count():
    known = {"가": 200, "나": 4}
    assert AC.compare({"가": 200, "나": 4}, known) == ([], [])
    assert AC.compare({"가": 3000, "나": 5, "다": 1}, known) == (["가: 3000 (전에는 200)", "다: 1"], [])
    assert AC.compare({"가": 200}, known) == ([], ["나"])


# ── 앱을 실제로 띄워 본다 ───────────────────────────────────────────
@pytest.fixture
def launch(tmp_path):
    pytest.importorskip("PyQt6.QtWidgets")
    pytest.importorskip("cv2")
    return lambda kind: AC.measure(kind, tmp_path)


def test_screens_show_what_the_list_says(launch):
    lines = AC.screen_changes(launch("screens"))
    assert not lines, "화면에서 보이는 것이 달라졌다:\n  " + "\n  ".join(lines) + "\n" + AC.WHEN_CHANGED


def test_no_new_problem_under_real_conditions(launch, tmp_path):
    got = launch("conditions")
    assert got["fold"] and (len(got["sizes"]), len(got["folders"])) == (3, 7), "재지 못한 것이 있다"
    new, gone = AC.compare(AC.problems(got), AC.KNOWN)
    if gone:                                       # 컴퓨터마다 몇 px 씩 다를 수 있어 막지는 않는다
        warnings.warn(AC.WHEN_GONE + "\n  ".join(["", *gone]), stacklevel=1)
    assert not new, f"실제 조건으로 띄우니 문제가 있다(그림: {tmp_path}):\n  " + "\n  ".join(new) + "\n" + (AC.WHEN_GONE if gone else "")
