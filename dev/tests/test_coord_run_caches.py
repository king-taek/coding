"""좌표 파일 실행 캐시 — 읽은 것만 기억하고, 검증 시작(`coords.clear_caches`) 때 비운다.

최적화 2묶음(2026-12-05): INI 를 키마다 다시 열고(`wafer_geometry._read_key`), Notch 자동이
방향마다 같은 폴더 틀을 다시 만들고, 사진마다 사이드카를 stat 하던 것을 실행 동안 기억한다.
NAS 순단으로 못 읽은 결과가 그 실행 내내 굳으면 안 되므로 '못 읽음' 은 기억하지 않는다."""
from __future__ import annotations

from pathlib import Path

from aoi_verification.app.coords import (clear_caches, excel_ref, notch,
                                         wafer_geometry as wg, wafer_map)


def test_ini_text_remembers_reads_but_not_misses(tmp_path):
    clear_caches()
    ini = tmp_path / "Params_WaferInfo.ini"
    assert wg._ini_text(ini) is None                   # 아직 없음 — 기억하지 않는다
    ini.write_text("Diameter=300000\n", encoding="utf-8")
    assert wg._ini_text(ini) == "Diameter=300000\n"    # 생기면 바로 읽힌다
    ini.write_text("Diameter=200000\n", encoding="utf-8")
    assert wg._ini_text(ini) == "Diameter=300000\n"    # 실행 동안은 처음 읽은 값
    clear_caches()
    assert wg._ini_text(ini) == "Diameter=200000\n"    # 검증 시작 때 다시 읽는다


def test_setup_hint_reads_fresh(tmp_path):
    """설정 화면 안내(`peek_die_pitch`)는 검증 시작 전에 돈다 — 실행 캐시를 거치지 않는다."""
    clear_caches()
    ini = tmp_path / "Params_WaferInfo.ini"
    ini.write_text("[Die]\nDieStep_X=37247.7\nDieStep_Y=44905.4\n", encoding="utf-8")
    wg._read_key(ini, "DieStep_X")                     # 매칭 쪽 읽기가 캐시를 채운다
    ini.write_text("[Die]\nDieStep_X=4160.9\nDieStep_Y=5294.0\n", encoding="utf-8")
    assert wg.peek_die_pitch(tmp_path)[:2] == (4160.9, 5294.0)


def test_notch_frame_is_not_remembered_when_missing(monkeypatch, tmp_path):
    clear_caches()
    frame = notch.Frame(100.0, 100.0, 5.0, 5.0, 1000.0)
    got = iter([None, frame])
    calls = []

    def _fake(folder, live):
        calls.append(folder)
        return next(got)
    monkeypatch.setattr(notch, "_camtek_frame", _fake)
    assert notch.folder_frame(tmp_path, "camtek_ini") is None     # 못 구함 — 기억하지 않는다
    assert notch.folder_frame(tmp_path, "camtek_ini") == frame
    assert notch.folder_frame(tmp_path, "camtek_ini") == frame    # 구한 틀은 다시 만들지 않는다
    assert len(calls) == 2


def test_clear_caches_resets_the_new_caches(monkeypatch, tmp_path):
    """새 캐시가 전부 `clear_caches` 의 자동 탐색(좌표 모듈의 lru_cache)에 걸린다."""
    clear_caches()
    (tmp_path / "a.ini").write_text("X=1\n", encoding="utf-8")
    monkeypatch.setattr(notch, "_camtek_frame",
                        lambda folder, live: notch.Frame(1.0, 1.0, 0.0, 0.0, 1.0))
    wg._ini_text(tmp_path / "a.ini")
    wg.lot_die_map_cells(tmp_path, 100.0, 100.0)
    notch.folder_frame(tmp_path, "camtek_ini")
    excel_ref.resolve(tmp_path / "slot" / "x.jpeg")
    wafer_map._folder_lot_key(tmp_path)
    caches = (wg._ini_text_cached, wg._lot_cells, notch._frame_cached,
              excel_ref._has_sidecar, wafer_map._folder_lot_key_cached)
    assert all(f.cache_info().currsize == 1 for f in caches)
    clear_caches()
    for f in caches:
        assert f.cache_info().currsize == 0, f.__name__
