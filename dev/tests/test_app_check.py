"""앱 점검(scripts/internal/app_check.py) — 견주는 법은 손으로 만든 걸음으로, 맨 아래 하나는 앱 둘을 실제로 띄워 본다."""
from __future__ import annotations

import hashlib
import importlib.util
import json
import shutil
import subprocess
from pathlib import Path

import pytest

np = pytest.importorskip("numpy")
cv2 = pytest.importorskip("cv2")

ROOT = Path(__file__).resolve().parents[2]
_spec = importlib.util.spec_from_file_location("app_check", ROOT / "scripts" / "internal" / "app_check.py")
AC = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(AC)

WINDOW = ["MainWindow", "", "", 0, 0, 200, 120]
BUTTON = ["NeonButton", "저장", "", 20, 20, 60, 20]


def step(key="매칭 › 처음", parts=(WINDOW, BUTTON), ink=(), film=(), **more) -> dict:
    """한 걸음.  ``ink`` = 칠한 네모 (x, y, 폭, 높이, 밝기), ``film`` = 움직이는 동안 장마다 칠한 네모."""
    return {"key": key, "parts": parts, "ink": ink, "film": film, "errors": [], "did": [], "blocked": 0.0, "opens": 0, **more}


def walked(folder: Path, *steps: dict) -> Path:
    def painted(ink):
        px = np.full((120, 200, 3), 255, np.uint8)
        for x, y, w, h, k in ink:
            px[y:y + h, x:x + w] = k
        return px
    shutil.rmtree(folder, ignore_errors=True)
    folder.mkdir(parents=True)
    with (folder / "steps.jsonl").open("w", encoding="utf-8") as f:
        for n, s in enumerate(steps):
            s = dict(s)
            px, parts, film = painted(s.pop("ink")), s.pop("parts"), s.pop("film")
            name = hashlib.md5(px.tobytes()).hexdigest()
            (folder / f"{name}.png").write_bytes(cv2.imencode(".png", px)[1].tobytes())
            (folder / f"{name}.json").write_text(json.dumps(parts, ensure_ascii=False), encoding="utf-8")
            if film:
                np.save(folder / f"{n}.npy", np.stack([AC.app_walk.tiles(painted(i)) for i in film]))
            f.write(json.dumps({**s, "n": n, "shots": [["MainWindow", name]], "frames": len(film)}, ensure_ascii=False) + "\n")
    return folder


@pytest.fixture
def said(tmp_path):
    """두 걸음을 견주어 나온 말."""
    def compare(old, new, **more) -> list[str]:
        old, new = (s if isinstance(s, list) else [s] for s in (old, new))
        return [f["무엇"] for f in AC.compare(walked(tmp_path / "옛", *old), walked(tmp_path / "새", *new), **more)]
    return compare


def test_same_app_says_nothing(said):
    a = step(ink=[(20, 20, 60, 20, 90)], film=[[(0, 0, 40, 40, 10)]], did=["파일 a.xlsx: 1"])
    assert said(a, a) == []


@pytest.mark.parametrize("change, words", [
    ({"parts": (WINDOW, ["NeonButton", "저장하기", "", 20, 20, 70, 20])}, "단추 ‘저장’ 이(가) ‘저장하기’ (으)로"),
    ({"parts": (WINDOW,)}, "단추 ‘저장’ 없어짐"),
    ({"parts": (WINDOW, BUTTON, ["QLabel", "새 글", "", 20, 60, 40, 10])}, "글자 ‘새 글’ 생김"),
    ({"parts": (WINDOW, ["NeonButton", "저장", "눌러요", 20, 20, 60, 20])}, "의 도움말이 ‘’ 에서 ‘눌러요’ (으)로"),
    ({"parts": (WINDOW, ["NeonButton", "저장", "", 28, 20, 60, 20])}, "자리나 크기가 달라짐(가로 +8)"),
    ({"ink": [(30, 25, 5, 5, 0)]}, "단추 ‘저장’ 모습이 달라짐"),              # 글자 하나 색만 달라도
    ({"ink": [(150, 90, 9, 9, 200)]}, "MainWindow 모습이 달라짐"),            # 칸이 없는 바탕 그림도
    ({"errors": ["ValueError: x"]}, "오류: ValueError: x"),
    ({"did": ["파일 a.xlsx: 2"]}, "한 일이 생김: 파일 a.xlsx: 2"),
    ({"blocked": 2.0}, "화면이 0.0초에서 2.0초로 더 오래 굳음"),
    ({"opens": 500}, "화면을 붙든 채 연 파일이 0번에서 500번으로"),
    ({"key": "매칭 › 다른 것"}, "할 수 있는 일이 없어짐: 처음"),
])
def test_each_kind_of_change_is_said(said, change, words):
    got = said(step(), step(**change))
    assert any(words in x for x in got), got


def test_what_lies_under_a_vanished_window_is_not_repeated(said):
    old = [step(), step("매칭 › 창"), step("매칭 › 창 › 단추"), step("매칭 › 창 › 단추 › 또")]
    assert said(old, old[:1]) == ["할 수 있는 일이 없어짐: 창"]


STILL = [(0, 0, 40, 40, 10)]
SLIDE = [[(x, 40, 20, 20, 10)] for x in (0, 20, 40, 60)]


@pytest.mark.parametrize("new, words", [((WINDOW,), "없어짐"), ((WINDOW, ["QWidget", "", "", 20, 40, 60, 20], ["QLabel", "안내", "", 20, 40, 60, 20]), "세로 +20")])
def test_boxes_of_the_same_size_do_not_hide_each_other(said, new, words):
    """칸과 그 속이 똑같은 크기면 서로가 서로의 속이다 — 둘 다 빠뜨리면 안 된다."""
    old = (WINDOW, ["QWidget", "", "", 20, 20, 60, 20], ["QLabel", "안내", "", 20, 20, 60, 20])
    got = said(step(parts=old), step(parts=new))
    assert len(got) == 1 and words in got[0]


def test_what_lies_in_a_replaced_part_is_not_repeated(said):
    """화면이 통째로 다른 것으로 바뀌면, 두 화면에 우연히 같은 이름으로 있던 단추의 자리는 따로 적지 않는다."""
    old = (WINDOW, ["TimeMachineDialog", "", "", 0, 10, 200, 100], BUTTON, ["QFrame", "", "", 10, 60, 50, 30], ["QLabel", "보일 Step", "", 10, 90, 40, 10])
    new = (WINDOW, ["ZoneOriginDialog", "", "", 0, 10, 200, 110], ["NeonButton", "저장", "도움말", 90, 60, 80, 24], ["QFrame", "", "", 10, 60, 50, 30],
           ["QLabel", "0 개", "", 10, 90, 40, 10])
    assert said(step(parts=old), step(parts=new, ink=((10, 60, 50, 30, 200),))) == ["TimeMachineDialog 없어짐", "ZoneOriginDialog 생김"]


@pytest.mark.parametrize("new", [
    (WINDOW, ["NeonButton", "저장", "", 90, 60, 60, 20]),                                   # 단추를 옮김
    (["MainWindow", "", "", 0, 0, 190, 110], ["NeonButton", "저장", "", 90, 60, 60, 20]),   # 창 크기도 바뀜
])
def test_repaint_inside_a_moved_part_is_said(said, new):
    """부탁대로 옮긴 단추의 색이 부탁 없이 달라지면 그것도 적는다."""
    old = step(ink=((20, 20, 60, 20, 90), (30, 26, 20, 6, 10)))
    fine, bad = (said(old, step(parts=new, ink=((90, 60, 60, 20, 90), (100, 66, 20, 6, k)))) for k in (10, 60))
    assert "단추 ‘저장’ 모습이 달라짐" in bad and "단추 ‘저장’ 모습이 달라짐" not in fine and len(bad) == len(fine) + 1


def test_picture_of_a_moved_part_holds_both_places(tmp_path):
    """옮겨지거나 줄어든 칸의 전후 그림에는 옛 자리와 새 자리가 함께 보인다."""
    old, new = step(), step(parts=(WINDOW, ["NeonButton", "저장", "", 90, 60, 10, 20]))
    assert [f["자리"] for f in AC.compare(walked(tmp_path / "옛", old), walked(tmp_path / "새", new))] == [(20, 20, 100, 80)]


def test_a_part_outside_the_picture_is_still_said(tmp_path):
    """창이 커져 옛 그림에는 없는 자리, 창 밖에 놓인 칸이어도 멈추지 않고 적는다."""
    old, new = step(), step(parts=(WINDOW, ["NeonButton", "저장", "", 20, 20, 60, 20], ["QLabel", "밖", "", 20, 300, 60, 20]))
    kept, now = tmp_path / "옛", tmp_path / "새"
    found = [{**f, "장면": "매칭"} for f in AC.compare(walked(kept / "매칭", old), walked(now / "매칭", new))]
    got = AC.Check(tmp_path / "작업").show(kept, now, AC.group(found))
    assert [(g["무엇"], g["그림"]) for g in got] == [("글자 ‘밖’ 생김", ["1.png"])] and (tmp_path / "작업" / "달라진 곳" / "1.png").exists()


def test_motion_out_of_step_is_not_a_change(said):
    """뒤에서 하던 일이 먼저 끝나 한 장 덜 칠해지는 것은 때에 따라 다르다."""
    assert said(step(film=SLIDE), step(film=SLIDE[1:])) == []


@pytest.mark.parametrize("film, words", [
    ([*SLIDE[:2], [(20, 60, 20, 20, 10)], *SLIDE[2:]], "모습이 다름"),         # 가다가 아래로 튀었다 돌아옴
    ([], "모습이 다름"),                                                     # 움직임이 없어짐
    ([[], STILL] * 6, "깜빡임"),
])
def test_shake_and_flicker_are_said(said, film, words):
    before = [[], STILL] if words == "깜빡임" else SLIDE
    got = said(step(film=before), step(film=film))
    assert len(got) == 1 and words in got[0], got


def test_same_change_in_many_places_is_one_line(tmp_path):
    def app(name, word):
        return walked(tmp_path / name, *(step(f"매칭 › {i}", (WINDOW, ["QLabel", word, "", 20, 20, 60, 20])) for i in range(5)))
    got = AC.group([{**f, "장면": "매칭"} for f in AC.compare(app("옛", "판정 기준"), app("새", "판전 기준"))])
    assert [(g["무엇"], g["곳"]) for g in got] == [("글자 ‘판정 기준’ 이(가) ‘판전 기준’ (으)로", 5)]


# ── 업데이트 안내 ─────────────────────────────────────────────────────
NOTES = ({"id": "하나", "date": "2026-01-02", "headline": "앱이\n빨라졌습니다", "summary": "옛 설명", "others": [("결과", "옛 줄")], "notice": "옛 주의"},
         {"id": "둘", "date": "2026-02-03", "headline": "새 도구", "summary": "새 설명", "others": [("설정", "새 줄"), ("", "더")]})


def told(note: dict, *more, w=90, hide=(), button="확인", behind="검증 시작") -> tuple:
    """안내 창이 얹힌 화면의 칸들(``app_walk.parts`` 의 차례 — 메인 창의 칸 다음에 안내 창과 그 속)."""
    words = [f"업데이트 · {note['date'].replace('-', '.')}", note["headline"].replace("\n", " "), note["summary"], "그 밖에 달라진 점",
             *(x for a, b in note["others"] for x in ("", a, "·", b)), *(["주의", note["notice"]] if note.get("notice") else [])]
    return (WINDOW, ["NeonButton", behind, "", 150, 90, 40, 20], ["SheetHost", "", "", 0, 0, 200, 120], ["_SheetFrame", "", "", 10, 5, w, 100],
            ["_CloseIcon", "닫기", "닫기", 60, 6, 10, 5], ["WhatsNewDialog", "", "", 12, 12, w - 4, 90], ["QFrame", "whatsNewHero", "", 12, 12, w - 4, 20],
            *(["QLabel", x, "", 14, 14 + 5 * i, 50, 4] for i, x in enumerate(words) if x not in hide),
            *([["QFrame", "whatsNewNotice", "", 14, 80, 50, 8]] if note.get("notice") else []),
            *([["NeonButton", button, "", 50, 92, 20, 8]] if button else []), *more)


@pytest.fixture
def notice(said):
    """안내 글이 바뀐 두 앱을 견주어 나온 말."""
    def compare(new: dict = {}, **more):
        old, now = (step("[업데이트 안내] › 열림", ps, ink, did=[f'기억해 둔 설정이 바뀜: whats_new_seen = "{note["id"]}"'])
                    for note, ps, ink in ((NOTES[0], told(NOTES[0]), [(20, 20, 9, 9, 0)]), (NOTES[1], told(NOTES[1], w=80, **new), [(30, 50, 9, 9, 90)])))
        return said(old, now | more, notes=NOTES)
    return compare


def test_a_new_notice_is_one_line(notice):
    assert notice() == [AC.NOTICE_LINE]


@pytest.mark.parametrize("new, more, words", [
    ({"hide": ("새 도구",)}, {}, "안내에 적은 글이 안 보임: 새 도구"),
    ({"hide": ("새 줄",)}, {}, "안내에 적은 글이 안 보임: 새 줄"),
    ({"button": None}, {}, "안내 창의 단추 ‘확인’ 없어짐"),
    ({"button": "닫음"}, {}, "안내 창의 단추 ‘닫음’ 생김"),
    ({"behind": "시작"}, {}, "단추 ‘검증 시작’ 이(가) ‘시작’ (으)로"),                                     # 안내 창 뒤의 화면
    ({}, {"ink": [(30, 50, 9, 9, 90), (155, 95, 9, 9, 0)]}, "단추 ‘검증 시작’ 모습이 달라짐"),
    ({}, {"did": []}, "한 일이(가) 없어짐: 기억해 둔 설정이 바뀜: whats_new_seen = 맨 위 안내"),             # 켤 때마다 다시 뜬다
    ({}, {"errors": ["ValueError: x"]}, "오류: ValueError: x"),
])
def test_a_broken_notice_is_not_folded_away(notice, new, more, words):
    assert words in notice(new, **more)


def test_a_notice_that_never_opens_is_said(said):
    old = [step("켜짐"), step("[업데이트 안내] › 열림", told(NOTES[0]), ink=[(20, 20, 9, 9, 0)])]
    assert said(old, old[:1], notes=NOTES) == ["할 수 있는 일이 없어짐: 열림"]


def test_the_same_notice_is_compared_as_any_window(said):
    """안내 글이 그대로면 그 창도 다른 창처럼 견준다."""
    got = said(step(parts=told(NOTES[0])), step(parts=told(NOTES[0], w=80)), notes=(NOTES[0], NOTES[0]))
    assert any("_SheetFrame" in x for x in got) and AC.NOTICE_LINE not in got


def test_the_notice_comes_last(notice):
    got = AC.fold(AC.group([{"무엇": x, "어디": "매칭 › 처음", "장면": "매칭", "옛": None, "새": None, "모습": "", "자리": None}
                            for x in (AC.NOTICE_LINE, "글자 ‘가’ 생김", "오류: x", AC.NOTICE_LINE)]))
    assert [(g["무엇"], g["곳"]) for g in got] == [("오류: x", 1), ("글자 ‘가’ 생김", 1), (AC.NOTICE_LINE, 2)]


# ── 앱 둘을 실제로 ─────────────────────────────────────────────────────
def test_lost_steps_of_one_screen_are_one_line(tmp_path):
    """한 화면에서 할 수 있던 일이 여럿 없어지면 이름을 모아 한 줄로 적는다."""
    keys = ["매칭", "매칭 › 누름 ‘열기’", "매칭 › 누름 ‘열기’ … 조금 뒤", "매칭 › 글쇠 B", "검토 › 글쇠 F"]
    old = walked(tmp_path / "옛" / "매칭", *(step(key=k) for k in keys))
    new = walked(tmp_path / "새" / "매칭", step(key="매칭"))
    got = AC.fold(AC.group([{**f, "장면": "매칭"} for f in AC.compare(old, new)]))
    assert [(g["무엇"], g["곳"]) for g in got] == [("할 수 있는 일 2가지가 없어짐: 누름 ‘열기’ · 글쇠 B", 3), ("할 수 있는 일이 없어짐: 글쇠 F", 1)]


def test_a_whole_screen_repainted_is_one_line(tmp_path):
    """화면을 통째로 손본 변경은 달리 칠해진 칸을 장면마다 한 줄에 모으되 이름은 모두 적고, 글자가 바뀐 것은 따로 둔다."""
    def app(name, n, ink, word):
        rows = [["QLabel", f"칸{'가나다라마바사아자차'[i]}", "", i % 3 * 30, i // 3 * 30, 20, 10] for i in range(n)]
        return walked(tmp_path / name, step(ink=[(x, y + 2, 9, 5, ink) for *_, x, y, _, _ in rows], parts=(WINDOW, *rows, ["QLabel", word, "", 100, 20, 60, 20])))
    for n, lines in ((AC.MANY, AC.MANY + 1), (AC.MANY + 1, 2)):
        got = AC.fold(AC.group([{**f, "장면": "매칭"} for f in AC.compare(app("옛", n, 10, "저장"), app("새", n, 90, "지움"))]))
        assert len(got) == lines and "글자 ‘저장’ 이(가) ‘지움’ (으)로" in [g["무엇"] for g in got], got
    many = next(g for g in got if "모습이" in g["무엇"])
    assert many["무엇"].startswith("모습이 달라짐 9가지: 글자 ‘칸가’ · 글자 ‘칸나’") and "칸자" in many["무엇"] and len(many["모습"]) == many["곳"] == 9


def test_only_the_app_itself_decides_whether_to_walk_again(tmp_path):
    def app(name, text, **more):
        (tmp_path / name / "__pycache__").mkdir(parents=True)
        for f, x in {"main.py": text, **more}.items():
            (tmp_path / name / f).write_text(x)
        return AC.content(tmp_path / name)
    first = app("하나", "a", **{"__pycache__/main.pyc": "1"})
    assert first == app("둘", "a", **{"__pycache__/main.pyc": "2"}) != app("셋", "b") and app("넷", "a", other="") != first


def test_stamps_see_every_file(tmp_path):
    """걸음마다 파일을 훑는 빠른 길이 하나도 빠뜨리지 않는다 — 빠뜨리면 앱이 남긴 파일이 견주기에서 사라진다."""
    import app_walk
    for name in ("a.txt", "가 나/b.xlsx", "가 나/깊이/.숨김", "빈 폴더/x/y.png"):
        p = tmp_path / name
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(name, encoding="utf-8")
    want = {(str(p), (p.stat().st_mtime_ns, p.stat().st_size)) for p in tmp_path.rglob("*") if p.is_file()}
    assert set(app_walk.stamps(str(tmp_path))) == want and len(want) == 4
    assert not list(app_walk.stamps(str(tmp_path / "없음")))


@pytest.fixture
def laid(tmp_path):
    """보관해 둔 자료(폴더 셋 · 파일 하나)와 빈 작업 자리.  → (자료, 자리, 걸음마다 새로 생긴 파일을 말하는 함수, saw)."""
    import app_walk
    for name in ("가/a.txt", "가/속/b.txt", "나/c.txt", "다/d.txt", "메모.txt"):
        p = tmp_path / "보관" / name
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(name, encoding="utf-8")
    root, saw = tmp_path / "자리" / "자료", {"did": [], "opens": 0, "files": {}}
    root.mkdir(parents=True)
    paths = {"가": root / "가" / "속", "나": root / "나", "자료": root, "저장": root.parent / "저장", "결과": root.parent / "결과"}
    samples = app_walk.Samples({k: str(v) for k, v in paths.items()}, tmp_path / "보관", saw)
    walk = type("Walk", (), {"samples": samples, "saw": saw, "at_start": False, "files": app_walk.Walk.files})()
    return samples, root, walk.files, saw


def test_only_what_a_scene_names_is_laid(laid):
    samples, root, files, _ = laid
    assert files() == [] and not any(root.iterdir())
    assert Path(samples["가"], "b.txt").read_text(encoding="utf-8") == "가/속/b.txt"
    assert sorted(p.name for p in root.iterdir()) == ["가"] and (root / "가" / "a.txt").exists()      # 옆의 것도 함께
    assert files() == []                                    # 우리가 놓은 것은 앱이 만든 파일이 아니다


def test_a_file_the_app_leaves_or_changes_anywhere_is_seen(laid):
    samples, root, files, _ = laid
    samples["가"]
    files()
    for p in (root / "맨 위.txt", root / "가" / "속" / "몰래.txt", root / "새 폴더" / "x.txt", root.parent / "저장" / "y.csv", root.parent / "결과" / "z.csv"):
        p.parent.mkdir(exist_ok=True)
        p.write_text("몰래", encoding="utf-8")
    (root / "가" / "a.txt").write_text("앱이 고침", encoding="utf-8")
    assert sorted(x.split(":")[0] for x in files()) == ["파일 a.txt", "파일 x.txt", "파일 y.csv", "파일 z.csv", "파일 맨 위.txt", "파일 몰래.txt"]
    samples["나"]                                          # 나중에 놓은 자료도 그때부터 본다
    (root / "나" / "c.txt").write_text("앱이 고침", encoding="utf-8")
    assert [x.split(":")[0] for x in files()] == ["파일 c.txt"]


@pytest.mark.parametrize("path, laid_now", [("", ["가", "나", "다", "메모.txt"]), ("다/d.txt", ["가", "다"]), ("없는 것", ["가"])])
def test_what_no_scene_named_is_laid_when_the_app_looks_for_it(laid, path, laid_now):
    """앱이 자료 폴더 맨 위를 훑거나 안 놓인 것을 열면, 읽기 직전에 놓이고 한 일에 적힌다 — 조용히 빠지지 않는다."""
    samples, root, files, saw = laid
    samples["가"]
    samples.peek(root / path if path else root)
    assert sorted(p.name for p in root.iterdir()) == laid_now and files() == []
    assert saw["did"] == ([f"이 장면에 넣지 않은 자료 {len(laid_now) - 1}개까지 읽음"] if len(laid_now) > 1 else [])


def test_a_stopped_check_goes_on_from_there(tmp_path, monkeypatch):
    """도중에 멈춘 장면만 다시 걷는다 — 걸음을 쓰다 만 폴더를 다 걸은 것으로 여기지 않는다."""
    walks = []
    monkeypatch.setattr(AC, "walk", lambda tree, scene, samples, at, out: walks.append(scene))
    walked(tmp_path / "앱" / "매칭", step())
    walked(tmp_path / "앱" / "검토", step())
    (tmp_path / "앱" / "검토" / AC.WALKED).write_text("")
    for scene in ("매칭", "검토"):
        AC.Check(tmp_path).once(tmp_path, scene, tmp_path / "앱")
    assert walks == ["매칭"]


WIDE, FAR, FAR_WIDE = ({"parts": (WINDOW, ["NeonButton", "저장", "", x, 20, w, 20])} for x, w in ((20, 72), (60, 60), (60, 72)))


def test_two_real_apps(tmp_path, monkeypatch):
    """지금 앱과, 거기서 문구 한 줄을 바꾸고 업데이트 안내를 더한 앱 — 가장 짧은 장면 하나를 걷는다."""
    pytest.importorskip("PyQt6.QtWidgets")
    if subprocess.run(["git", "rev-parse", "HEAD"], cwd=ROOT, capture_output=True).returncode:
        pytest.skip("git 저장소가 아니다")
    ko, news = "aoi_verification/app/i18n/ko.py", AC.NOTICE_FILE
    text, note = ((ROOT / f).read_text(encoding="utf-8") for f in (ko, news))
    old = 'WAFER_MAP_BUTTON = "Defect Map"'
    assert text.count(old) == note.count("ENTRIES = [\n") == 1

    def tree(files: dict) -> str:
        env = {"GIT_INDEX_FILE": str(tmp_path / "index")}

        def git(*args, **more):
            return subprocess.run(["git", *args], cwd=ROOT, env={**AC.os.environ, **env}, check=True, capture_output=True,
                                  text=True, encoding="utf-8", **more).stdout.strip()
        git("read-tree", "HEAD")
        git("add", "-A")
        for name, words in files.items():
            blob = git("hash-object", "-w", "--stdin", input=words)
            git("update-index", "--cacheinfo", f"100644,{blob},{name}")
        return git("write-tree")
    monkeypatch.setattr(AC, "SCENES", ("폴더 모양",))
    got = AC.Check(tmp_path / "점검").run(
        tree({}), tree({ko: text.replace(old, old.replace("Map", "Mop")), news: note.replace("ENTRIES = [\n", f"ENTRIES = [\n    {NOTES[1]!r},\n")}),
        say=lambda *_, **__: None)
    assert got.pop()["무엇"] == AC.NOTICE_LINE, got            # 안내 글이 바뀐 것은 맨 아래 한 줄
    # 모습 · 움직임 줄은 붐비면 같은 앱끼리도 난다(참고 줄) — 글 · 단추 줄에 남의 것이 없는지만 본다
    assert any("Mop" in g["무엇"] for g in got) and all("Mop" in g["무엇"] or "모습" in g["무엇"] for g in got), got


def test_a_matching_scene_that_never_reaches_results_is_reported(tmp_path):
    """양쪽이 똑같이 결과 화면까지 못 가면 달라진 곳이 0 이 된다 — 그 자체를 한 줄로 알린다."""
    for side in ("옛", "새"):
        walked(tmp_path / side / "매칭", step("매칭 › 시작"))
    found = AC.compare(tmp_path / "옛" / "매칭", tmp_path / "새" / "매칭")
    assert [f["어디"] for f in found] == ["매칭"] and "결과 화면까지 못 감" in found[0]["무엇"]
