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
