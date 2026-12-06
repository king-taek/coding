"""`dev/collect_scan_offset.py`(혼자 도는 Scan 찍기 도구) 회귀 가드.

* 도구 안에 옮겨 둔 앱 식이 **앱 결과와 같은가**(`coords.scan_image.resolve`) — 레시피 2 Scan ·
  파일명 좌표 폴백 · 후보 순서까지.  다르면 사람이 찍은 값과 비교할 '앱 예측' 이 틀린다.
* 초록 추천이 넣어 둔 어긋남 · 뒤집힘 · 배율을 재는가, KLA 맵 점검 줄, zip 에 사진이 없는가, 화면 클릭.
자료 출처(R3): 합성 Scan/Color 는 `합성`, KLA 는 저장소 실물 `.001`(`파일`).
"""
from __future__ import annotations

import importlib.util
import statistics as st
import zipfile
from pathlib import Path

import pytest

np = pytest.importorskip("numpy")
cv2 = pytest.importorskip("cv2")

from aoi_verification.app.coords import clear_caches, scan_image  # noqa: E402

ROOT = Path(__file__).resolve().parents[2]
_spec = importlib.util.spec_from_file_location("collect_scan_offset", ROOT / "dev" / "collect_scan_offset.py")
cso = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(cso)

W, H, SPX, SPX2, CPX = 3168, 1024, 0.77, 1.538, 0.1725
CENTER = (100000.0, 200000.0)
T254 = ROOT / "docs" / "KLA 좌표 예시(TB500, T254)" / "2026-08-02-23-09_4"


def _base(seed=0):
    rng = np.random.default_rng(seed)
    a = cv2.GaussianBlur((rng.random((H, W)) * 255).astype(np.float32), (0, 0), 3)
    return cv2.normalize(a, None, 0, 255, cv2.NORM_MINMAX).astype(np.uint8)


def _wafer(tmp_path: Path, dx_um=0.0, dy_um=0.0, flip=False, px_factor=1.0, recipe2=False) -> Path:
    w = tmp_path / "LOT" / "W1"
    w.mkdir(parents=True)
    base = _base()
    cv2.imwrite(str(w / "100.200.t.jpeg"), base, [cv2.IMWRITE_JPEG_QUALITY, 95])
    rows = [f"100.200.t.jpeg,{CENTER[0]},{CENTER[1]}"]
    if recipe2:                                   # 배율이 다른 레시피 2 Scan — 픽셀 크기는 Recipe2- 파일
        cv2.imwrite(str(w / "101.201.t.2.jpeg"), _base(1))
        rows.append(f"101.201.t.2.jpeg,{CENTER[0] + 400},{CENTER[1] - 100}")
        (w / "Recipe2-ProductInfo.ini").write_text(f"[G]\nScan2DPixelSize={SPX2}\n")
    (w / "ScanResultImageList.txt").write_text("Version=1\n" + "\n".join(rows) + "\n")
    (w / "Params_WaferInfo.ini").write_text(
        f"[x]\nRefPixelSizeX={SPX * px_factor}\nRefPixelSizeY={SPX * px_factor}\n")
    ini = []
    for i, (ox, oy) in enumerate([(-300, -100), (200, 50), (500, 120), (-800, 60)]):
        X, Y = CENTER[0] + ox, CENTER[1] + oy
        u = W / 2 + (X + dx_um - CENTER[0]) / SPX
        v = H / 2 + (Y + dy_um - CENTER[1]) / SPX
        sw, sh, k = 1380 * CPX / SPX, 1036 * CPX / SPX, SPX / CPX
        m = np.float32([[k, 0, -(u - sw / 2) * k], [0, k, -(v - sh / 2) * k]])
        col = cv2.warpAffine(base, m, (1380, 1036), flags=cv2.INTER_CUBIC)
        col = cv2.flip(col, 0) if flip else col
        name = f"{int(X)}.{int(Y)}.c.{i}.jpeg"
        cv2.imwrite(str(w / name), cv2.cvtColor(col, cv2.COLOR_GRAY2BGR))
        if i == 3:
            continue                              # INI 항목 없음 — 파일명 점표기 좌표로 물러선다
        ini += [f"[{name}]", f"X={X + 0.37}", f"Y={Y - 0.21}", f"PixelSizeX={CPX}", f"PixelSizeY={CPX}",
                "RecipeNumber=1"]
    (w / "ColorImageGrabingInfo.ini").write_text("\n".join(ini) + "\n")
    clear_caches()
    return w


class TestSameAsApp:
    @pytest.mark.parametrize("recipe2", [False, True])
    def test_prediction_matches_scan_image(self, tmp_path, recipe2):
        w = _wafer(tmp_path, recipe2=recipe2)
        got = cso.cases_for(w, per=99)
        assert len(got) == 4
        for c in got:
            m = scan_image.resolve(c["color"])
            assert m.ok
            assert c["scan"].name == m.best.path.name
            assert c["uv"] == pytest.approx(m.best.uv, abs=1e-9)
            assert tuple(c["box"]) == tuple(m.best.box)
            assert c["n_cand"] == len(m.candidates)
            assert c["defect"] == pytest.approx(m.defect_xy, abs=1e-9)

    def test_recipe2_scan_is_used_with_its_own_pixel(self, tmp_path):
        w = _wafer(tmp_path, recipe2=True)
        assert cso.pixel_xy(w, 2) == (SPX2, SPX2)
        assert cso.pixel_xy(w, 3) is None               # 레시피 1 값으로 대신하지 않는다(앱과 같다)
        assert cso.pixel_xy(w, None) == (SPX, SPX)

    def test_jpeg_size_reads_header(self, tmp_path):
        w = _wafer(tmp_path)
        assert cso.jpeg_size(w / "100.200.t.jpeg") == (W, H)


class TestSuggest:
    def _meds(self, tmp_path, **kw):
        cases = cso.cases_for(_wafer(tmp_path, **kw), per=99)
        got = [cso.suggest(c) for c in cases]
        # INI 항목이 없는 사진(파일명 좌표)은 Color 픽셀 크기를 몰라 추천하지 않는다.
        assert [g is None for g in got] == [c["cpx"] is None for c in cases]
        assert sum(g is None for g in got) == 1
        keep = [i for i, g in enumerate(got) if g is not None]
        return [cases[i] for i in keep], [got[i] for i in keep]

    def test_offset(self, tmp_path):
        cases, got = self._meds(tmp_path, dx_um=30.0, dy_um=-20.0)
        du = st.median((a["u"] - c["uv"][0]) * SPX for a, c in zip(got, cases))
        dv = st.median((a["v"] - c["uv"][1]) * SPX for a, c in zip(got, cases))
        assert du == pytest.approx(30.0, abs=1.5) and dv == pytest.approx(-20.0, abs=1.5)

    def test_flip(self, tmp_path):
        _c, got = self._meds(tmp_path, flip=True)
        assert {a["orient"] for a in got} == {"상하반전"}

    def test_pixel_size_error(self, tmp_path):
        _c, got = self._meds(tmp_path, px_factor=1.05)
        assert {a["scale"] for a in got} == {1.05}


def test_kla_check_on_real_t254():
    got = cso.kla_info_text(T254)
    assert got is not None
    cols = cso.kla_check(T254, got[1]).split("\t")
    # folder · wafer_id · slot · plan · computed · computed_only · defects · off_plan
    assert cols[1:] == ["00MEU018XYG1", "4", "127", "131", "4", "4", "0"]


def test_checksum_matches_app():
    from aoi_verification.app.models.slot import semi_id_ok
    for s in ("27125628EWA5", "27125629EWA5", "00MEU018XYG1", "W1", "2712562EWA5"):
        assert cso.semi_id_ok(s) == semi_id_ok(s)


def test_zip_holds_no_photos(tmp_path):
    w = _wafer(tmp_path, dx_um=10.0)
    cases = cso.cases_for(w, per=99)
    res = [{"click": (c["uv"][0] + 5, c["uv"][1] - 3), "status": "찍음"} for c in cases]
    kla = tmp_path / "KLA"
    (kla / T254.name).mkdir(parents=True)
    src = next(T254.glob("*.001"))
    (kla / T254.name / src.name).write_bytes(src.read_bytes())
    dst = tmp_path / "out.zip"
    summ = cso.write_zip(dst, cases, res, [w], kla, [])
    names = zipfile.ZipFile(dst).namelist()
    assert {"측정.tsv", "수집_보고.txt", "KLA맵점검.tsv", "슬롯번호대조.tsv"} <= set(names)
    assert not [n for n in names if Path(n).suffix.lower() in cso.IMAGE_EXT]
    tsv = zipfile.ZipFile(dst).read("측정.tsv").decode().splitlines()
    head = tsv[0].split("\t")
    assert tsv[1].split("\t")[head.index("du_click_px")] == "+5.00"
    assert "찍은 사진 4장" in summ[0]


def test_window_click_records_scan_pixel(tmp_path, styled_qapp, monkeypatch):
    from PyQt6.QtCore import QPoint, Qt
    from PyQt6.QtTest import QTest
    from PyQt6.QtWidgets import QMessageBox
    monkeypatch.setattr(QMessageBox, "information", lambda *a, **k: None)
    w = _wafer(tmp_path)
    cases = cso.cases_for(w, per=99)
    win = cso.make_window(cases, [w], None, tmp_path / "out", [])
    win.resize(1200, 700)
    win.show()
    styled_qapp.processEvents()
    view = win.scan
    QTest.mouseClick(view, Qt.MouseButton.LeftButton, pos=QPoint(view.width() // 2, view.height() // 2))
    cu, cv = win.results[0]["click"]
    u, v = cases[0]["uv"]
    assert abs(cu - u) <= 2 and abs(cv - v) <= 2       # 가운데 = 앱 예측 자리(반 픽셀 반올림)
    QTest.keyClick(win, Qt.Key.Key_Return)               # 다음
    QTest.keyClick(win, Qt.Key.Key_S)                    # 둘째 장은 '안 보임'
    assert win.i == 2 and win.results[1]["status"] == "안 보임"
    assert win.results[0]["status"] == "찍음"
    QTest.keyClick(win, Qt.Key.Key_Escape)
    styled_qapp.processEvents()
    assert win.saved is not None and win.saved.exists()
