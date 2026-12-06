"""개발자 모드 '드라이브 훑기'(verify_sweep) — 뿌리 찾기 · 30일 · 사본 · 링크 건너뛰기 · 이상만 · zip 최대 4개 · 멈춰도 저장.

출처(R3): Camtek · KLA · Conder 폴더는 저장소 실물(`파일`, 사진은 이름대로 만든 빈 파일), 드라이브 배치와 날짜는 `합성`.
사본 폴더 이름(``Scanresult backup260904`` · ``Scanresult_0901``)은 수집 목록(AOI_capacity.csv)에 실제로 있던 이름이다(`관측`).
"""
from __future__ import annotations

import base64
import lzma
import os
import shutil
import time
import zipfile
from collections import Counter
from datetime import datetime
from pathlib import Path

import pytest

pytest.importorskip("PyQt6.QtCore")

from aoi_verification.app.coords import clear_caches            # noqa: E402
from aoi_verification.app.workers import verify_sweep as vs      # noqa: E402

ROOT = Path(__file__).resolve().parents[2]
SAMPLES = ROOT / "dev" / "좌표 확인"
VPK = SAMPLES / "KLA_Camtek(TB500 RDL4)" / "VPK"
ODD = SAMPLES / "다중레시피(이름표 차이)" / "GX57529995(T256 ROTATION AOI-13)"   # 번호표 · DieLut 를 안 쓰는 실물
FSUBM = SAMPLES / "화면시프트(T254 FS UBM)" / "Conder_FS UBM"                  # 시프트 −1 Conder LOT


@pytest.fixture(autouse=True)
def _fresh():
    clear_caches()
    yield
    clear_caches()


def _copy(src: Path, dst: Path) -> Path:
    """저장소 표본 → 원래 모양(사진은 ``사진목록.txt`` 이름대로 빈 파일, 압축 맵은 풀어서)."""
    shutil.copytree(src, dst)
    for t in dst.rglob("사진목록.txt"):
        for ln in t.read_text(encoding="utf-8").splitlines():
            if ln.strip() and not ln.startswith("#"):
                (t.parent / ln.strip()).touch()
        t.unlink()
    for z in dst.rglob("*.txt.xz.b64"):
        z.with_name(z.name[:-len(".xz.b64")]).write_bytes(lzma.decompress(base64.b64decode(z.read_text())))
        z.unlink()
    return dst


def _age(p: Path, days: float) -> None:
    t = time.time() - days * 86400
    os.utime(p, (t, t))


@pytest.fixture
def drives(tmp_path):
    """J:(Camtek 두 장비 + 사본 둘) · T:(KLA, 오늘 날짜) · K:(Conder)."""
    j, t, k = tmp_path / "J", tmp_path / "T", tmp_path / "K"
    setup = j / "AOI-20" / "Scanresult" / "4DT-TB500-H-M1" / "Setup1"
    cams = sorted(p for p in (VPK / "Camtek").iterdir() if p.is_dir())
    for w in cams:
        _copy(w, setup / "VPK" / w.name)
    _copy(cams[0], setup / "OLD" / cams[0].name)
    _age(setup / "OLD", 60)                               # 30일 밖 LOT — 들어가지 않는다
    _copy(ODD, j / "AOI-13" / "Scanresult" / "T256" / "Setup1" / "LOT1" / "GX57529995")
    for backup in ("Scanresult backup260904", "Scanresult_0901"):
        _copy(cams[1], j / "AOI-20" / backup / "JOB" / "S" / "L" / cams[1].name)
    day = t / datetime.now().strftime("%Y-%m-%d") / "TB500.INT895@6412"
    for w in sorted(p for p in (VPK / "KLA").iterdir() if p.is_dir()):
        _copy(w, day / w.name)
    _copy(FSUBM, k / "1. Conder Scan" / "T254" / "FS UBM" / "1. LOT")
    return [j, t, k]


def _report(zips) -> str:
    with zipfile.ZipFile(zips[0]) as z:
        return z.read("보고.txt").decode("utf-8")


def _table(zips) -> list[dict]:
    with zipfile.ZipFile(zips[0]) as z:
        head, *rows = z.read("이상표.tsv").decode("utf-8").splitlines()
    cols = head.split("\t")
    return [dict(zip(cols, r.split("\t"))) for r in rows]


def test_roots_skip_backups_and_links(drives, tmp_path):
    link = drives[0] / "AOI-99"
    try:
        os.symlink(drives[0] / "AOI-20", link, target_is_directory=True)
    except (OSError, NotImplementedError):
        pytest.skip("링크를 만들 수 없는 환경")
    roots = vs.find_roots(drives)
    got = {(r.kind, r.label) for r in roots}
    assert ("camtek", "AOI-20") in got and ("camtek", "AOI-13") in got
    assert not any(r.label == "AOI-99" for r in roots)                 # 링크는 따라가지 않는다
    assert all(r.path.name.casefold() in ("scanresult", "scanresults") for r in roots if r.kind == "camtek")
    assert {r.kind for r in roots} == {"camtek", "kla", "conder"}


def test_sweep_collects_only_odd_folders(drives, tmp_path):
    out = tmp_path / "out"
    zips, summary = vs.sweep(out, bases=drives)
    assert 1 <= len(zips) <= vs.MAX_ZIPS
    rows = _table(zips)
    by_path = {Path(r["path"]).name: r for r in rows}
    assert "EXPORT_REJECTED" in by_path["GX57529995"]["codes"]          # 번호표가 있는데 안 씀 — 규칙 갈림길
    assert any(r["kind"] == "conder" and "LIVE_SHIFT" in r["codes"] for r in rows)
    assert not any("OLD" in r["lot"] or "backup" in r["path"] or "_0901" in r["path"] for r in rows)
    rep = _report(zips)
    assert "점검 폴더 Camtek" in rep and "KLA" in rep and "같은 웨이퍼 짝 1" in rep   # 묶음 쌍마다 짝 하나
    with zipfile.ZipFile(zips[0]) as z:
        names = z.namelist()
    assert not any(n.lower().endswith((".jpg", ".jpeg", ".png", ".bmp", ".tif", ".tiff")) for n in names)
    assert any(n.endswith("GX57529995/ProductInfo.ini") for n in names)   # 이상 폴더는 원재료까지
    assert any(n.endswith("/사진목록.txt") for n in names)
    assert not any(r["codes"] == "NUMBER_WARN" for r in rows)          # ⚠ 경로뿐인 폴더는 세기만(묶음별.tsv)
    assert "묶음별.tsv" in names


def test_second_run_skips_lots_already_seen(drives, tmp_path):
    out = tmp_path / "out"
    vs.sweep(out, bases=drives)
    clear_caches()
    _zips, summary = vs.sweep(out, bases=drives)
    assert summary[1].startswith("점검 폴더 Camtek 0 · KLA 0 · Conder LOT 0")


def test_stop_still_writes_what_was_found(drives, tmp_path):
    zips, summary = vs.sweep(tmp_path / "out", bases=drives, stop=lambda: True)
    assert summary[0].startswith("끝: 멈춤")
    assert "보고.txt" in zipfile.ZipFile(zips[0]).namelist()


def test_zip_count_is_capped(drives, tmp_path):
    zips, _s = vs.sweep(tmp_path / "out", bases=drives, max_zips=2, part_mb=0.002)
    assert len(zips) <= 2
    assert all(Path(z).is_file() for z in zips)


def test_time_budget_stops_the_walk(drives, tmp_path):
    t = [0.0]

    def clock():                         # 부를 때마다 10분씩 흐른다 — 60분 예산이 곧 끝난다
        t[0] += 600
        return t[0]
    zips, summary = vs.sweep(tmp_path / "out", bases=drives, clock=clock)
    assert summary[0].startswith("끝: 시간")
    assert zips


def test_progress_is_busy_until_the_first_lot(drives, tmp_path):
    seen = []
    vs.sweep(tmp_path / "out", bases=drives, progress=lambda d, t, m: seen.append((d, t)))
    assert seen[0] == (0, 0)                                    # 찾는 동안은 움직이는 busy(로딩바 규칙)
    assert any(t > 0 for _d, t in seen)                         # 단위를 찾은 뒤는 지난 시간


def test_many_photos_still_count_as_a_wafer(tmp_path):
    """사진 이름(숫자)이 표식 파일보다 앞에 오고 수백 장이어도 웨이퍼 폴더다."""
    w = _copy(sorted((VPK / "Camtek").iterdir())[0], tmp_path / "W")
    for i in range(600):
        (w / f"{100000 + i}.{200000 + i}.c.1.jpeg").touch()
    assert vs._is_camtek_wafer(w)
    k = _copy(sorted((VPK / "KLA").iterdir())[0], tmp_path / "K")
    for i in range(600):
        (k / f"0000{i:04d}_1_2_3_4.jpg").touch()
    assert vs._kla_info_name(k, verify=True)


def test_date_folders_without_klarf_are_not_kla(tmp_path):
    """날짜 이름 폴더만으로 KLA 라고 보지 않는다 — 첫 줄이 FileVersion 인 파일이 있어야 한다."""
    d = tmp_path / "D"
    w = d / datetime.now().strftime("%Y-%m-%d") / "x" / "y"
    w.mkdir(parents=True)
    (w / "README").write_text("hello\n", encoding="utf-8")
    zips, summary = vs.sweep(tmp_path / "out", bases=[d])
    assert "KLA 0" in summary[1]
    with zipfile.ZipFile(zips[0]) as z:
        assert not any("README" in n for n in z.namelist())


def test_lots_cut_by_the_zip_cap_are_checked_again(drives, tmp_path):
    out = tmp_path / "out"
    vs.sweep(out, bases=drives, max_zips=1, part_mb=0.002)     # 첫 zip 이 바로 차서 원재료를 못 담는다
    seen = vs._load_seen(out, vs.DAYS)
    assert not any("LOT1" in s or "1. LOT" in s for s in seen)  # 이상 LOT 은 다음에 다시 본다
    assert any(s.endswith("VPK") for s in seen)                # 세기만 한 LOT 은 본 곳


def test_kla_checks_flag_rule_branches(tmp_path):
    """검사 목록이 없으면(옛 계산 격자로 그림) 걸린다 — 정상 KLA 폴더는 안 걸린다."""
    ok = _copy(SAMPLES / "KLA" / "예시1", tmp_path / "ok")
    assert vs.check_kla(ok)[0] == []
    bad = tmp_path / "bad"
    bad.mkdir()
    src = next(ok.glob("*.001"))
    text = src.read_text(encoding="utf-8", errors="replace")
    i = text.find("SampleTestPlan")
    assert i > 0
    (bad / src.name).write_text(text[:i] + text[i:].replace("SampleTestPlan", "XSampleTestPlanX", 1),
                                encoding="utf-8")
    assert "KLA_PLAN_MISSING" in vs.check_kla(bad)[0]


def test_nas_trash_and_nested_date_folders_are_not_roots(tmp_path):
    """첫 실제 실행(2026-12-06, `관측`): ``Q:\\#recycle\\Scanresult`` 를 뿌리로 잡았고, ``K:\\2026-09-19`` 가
    날짜 폴더를 품고 있어 KLA 뿌리가 둘(K:\\ · K:\\2026-09-19)로 잡혔다."""
    q, k = tmp_path / "Q", tmp_path / "K"
    (q / "#recycle" / "Scanresult" / "JOB").mkdir(parents=True)
    (q / "Scanresult" / "JOB").mkdir(parents=True)
    (k / "2026-09-19" / "2026-09-18").mkdir(parents=True)
    (k / "2026-12-01").mkdir(parents=True)
    roots = vs.find_roots([q, k])
    assert [(r.kind, r.path) for r in roots] == [("camtek", q / "Scanresult"), ("kla", k)]


def test_examples_of_one_reason_come_from_every_root(tmp_path):
    """같은 이유 조합이면 뿌리를 번갈아 담는다 — 첫 실행에서 KLA 목록 폴백 6폴더가 전부 Z:(Kendall)였고
    K:(TB500) 원본이 없었다(`관측`)."""
    recs = []
    for i in range(8):
        f = tmp_path / ("Z" if i < 6 else "K") / f"lot{i}" / f"w{i}"
        f.mkdir(parents=True)
        (f / "x.001").write_text("FileVersion 1 2;\n", encoding="utf-8")
        recs.append(vs.Record("kla", (f"KLA {f.parents[1].name}", f"lot{i}"), f, ("KLA_PLAN_MISSING",), {}, f.parent))
    (tmp_path / "out").mkdir()
    zips, _skipped, _covered = vs.write_zips(tmp_path / "out", recs, ["끝"], [], {},
                                             Counter({"KLA_PLAN_MISSING": 8}), {})
    with zipfile.ZipFile(zips[0]) as z:
        tops = {n.split("/")[0] for n in z.namelist() if "/" in n}
    got = {t.rsplit("_", 1)[-1] for t in tops}
    assert len(tops) == vs.PER_CODES and {"w6", "w7"} & got and {"w0", "w1"} & got


def test_block_product_with_table_is_not_export_rejected(tmp_path):
    """블록 제품은 번호표를 칸 간격으로 읽는다 — die 간격으로 다시 따져 '안 씀' 이라 하면 거짓(첫 점검 6건, `관측`)."""
    w = _copy(SAMPLES / "블록제품(XP2100)" / "7-8WW058SOD2", tmp_path / "W")
    codes, info = vs.check_camtek(w)
    assert "BLOCK" in codes and "EXPORT_REJECTED" not in codes and "DIELUT_REJECTED" not in codes
    assert "[ExportData]" in info["source"]


def test_hash_named_wafer_is_kept_but_nas_trash_is_not(tmp_path):
    """수집 목록에 '#GT5700210' 이라는 웨이퍼가 실제로 있다(`관측`) — 머리 글자로 거르지 않는다."""
    lot = tmp_path / "LOT"
    for n in ("#GT5700210", "#recycle", "@eaDir", "W1"):
        (lot / n).mkdir(parents=True)
    assert sorted(n for n, _p, _t in vs._subdirs(lot)) == ["#GT5700210", "W1"]



def _kla_lot(drive: Path, lot: str, *, broken: bool) -> Path:
    """드라이브 아래 ``오늘 \\ LOT \\ 웨이퍼`` — ``broken`` 이면 검사 목록을 못 읽게(목록 폴백)."""
    src = SAMPLES / "KLA" / "예시1"
    w = _copy(src, drive / datetime.now().strftime("%Y-%m-%d") / lot / "2026-12-04-10-00_1")
    if broken:
        f = next(w.glob("*.001"))
        t = f.read_text(encoding="utf-8", errors="replace")
        f.write_text(t.replace("SampleTestPlan", "XSampleTestPlanX", 1), encoding="utf-8")
    return w.parent


def test_revisit_lots_are_checked_first_then_skipped(tmp_path, monkeypatch):
    """사용자 요청(2026-12-06): '본 곳' 에 든 TB500 다섯 LOT 도 알아서 다시 본다 — 한 번만."""
    k = tmp_path / "K"
    lot = _kla_lot(k, "TB500.INT1608@6412", broken=True)
    out = tmp_path / "out"
    out.mkdir()
    (out / "좌표검증_본곳.txt").write_text(f"{datetime.now():%Y-%m-%d}\t{lot}\n", encoding="utf-8")
    monkeypatch.setattr(vs, "REVISIT", (str(lot), str(tmp_path / "없는LOT")))
    zips, summary = vs.sweep(out, bases=[k])
    assert "다시 봄" in _report(zips) and "KLA 1" in summary[1]
    assert any("KLA_PLAN_MISSING" in r["codes"].split() for r in _table(zips))
    seen_text = (out / "좌표검증_본곳.txt").read_text(encoding="utf-8")
    assert vs.REVISIT_TAG not in seen_text               # 없는 LOT 이 남아 다음에 또 시도한다
    monkeypatch.setattr(vs, "REVISIT", (str(lot),))
    clear_caches()
    zips, _s = vs.sweep(out, bases=[k])
    assert vs.REVISIT_TAG in (out / "좌표검증_본곳.txt").read_text(encoding="utf-8")
    clear_caches()
    zips, summary = vs.sweep(out, bases=[k])
    assert "다시 봄" not in _report(zips) and "KLA 0" in summary[1]


def test_lots_of_a_root_without_any_example_stay_unseen(tmp_path, monkeypatch):
    """같은 이유가 두 드라이브에 있는데 원재료 상한이 한쪽만 담으면, 못 담은 쪽 LOT 은 '본 곳' 에 넣지 않는다
    (첫 실행의 TB500 이 그렇게 원재료 없이 건너뛰어졌다, `관측`)."""
    monkeypatch.setattr(vs, "PER_CODES", 1)
    z, k = tmp_path / "Z", tmp_path / "K"
    lz = _kla_lot(z, "INTP-KENDALL-221@6412", broken=True)
    lk = _kla_lot(k, "TB500.INT1608@6412", broken=True)
    monkeypatch.setattr(vs, "REVISIT", ())
    out = tmp_path / "out"
    vs.sweep(out, bases=[z, k])
    seen = vs._load_seen(out, vs.DAYS)
    assert (str(lz) in seen) != (str(lk) in seen)          # 담긴 쪽만 본 곳
