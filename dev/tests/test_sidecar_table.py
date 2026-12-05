"""사이드카(``*.flt.md`` · ``*.dat.md``) 해석은 한 곳(`surface_flt.sidecar_table`)이다 (A2, 사용자 결정 2026-12-05).

예전엔 사진 정보 · 엑셀(`coords.surface_flt`) · Height(`coords.height_flt`) · Overkill/Zone
(`threshold.preview`) · RichSurface(`threshold.rich`) 네 곳이 같은 XML 을 각자 정규식으로 풀었다.
공유하는 것은 **해석**뿐이다 — 어느 칸이 필요한지 · 레코드 밖 칸 · 파일을 못 읽을 때는 읽는 쪽 규칙이
그대로다(바꾸기 전 실물 사이드카 74개 + 경계 21건을 네 곳에 넣어 결과가 같음을 확인했다).

'.md 없는 152 배치' 폴더에서 사진 정보는 Defect 14개 · Overkill 은 0개인 것은 **의도된 차이**다:
사이드카 없는 152 배치에는 Overkill 이 쓰는 첫 분류 자리를 정하지 않았다(하드코딩 금지).
"""
from __future__ import annotations

import re
import shutil
from pathlib import Path

import pytest

from aoi_verification.app.coords import height_flt as hf
from aoi_verification.app.coords import surface_flt as sf

pv = pytest.importorskip("aoi_verification.app.threshold.preview")
rc = pytest.importorskip("aoi_verification.app.threshold.rich")

_ROOT = Path(__file__).resolve().parents[2]
_APP = _ROOT / "aoi_verification" / "app"
_UBM = _ROOT / "dev" / "Threshold 확인" / "T254 FS UBM" / "27125535EWA5"


def _f(name, vartype, offset):
    return f'<Field Name="{name}" Vartype="{vartype}" Offset="{offset}"/>'


_SURF = ("ActualX", "ActualY", "area", "BlobBreadth", "BlobFeretMax", "Contrast", "zone")


def _surface_md(*extra, size=200):
    return (f'<RecordSize Size="{size}"/>' + "".join(_f(n, 5, 8 * i) for i, n in enumerate(_SURF))
            + "".join(extra))


def test_table_keeps_order_and_marks_unreadable_values():
    raw = ('<RecordSize Size="16"/>' + _f("a", 3, 0) + _f("b", 99, 4)
           + '<Field Name="c" Vartype="2" Offset="x"/>' + _f("a", 2, 8)).encode()
    assert sf.sidecar_table(raw) == (16, [("a", 0, "i"), ("b", 4, None), ("c", None, "h"), ("a", 8, "h")])


@pytest.mark.parametrize("raw", [b"", _f("a", 3, 0).encode(), b'<RecordSize Size="0"/>' + _f("a", 3, 0).encode()])
def test_no_record_size_is_none(raw):
    assert sf.sidecar_table(raw) is None


def test_surface_tells_unreadable_recipe_from_absent(tmp_path):
    """recipe 칸이 있는데 못 읽으면 배치 전체를 버리고(틀린 칸으로 읽지 않게), 없으면 기본값."""
    flt = tmp_path / "Surface.flt"
    (tmp_path / "Surface.flt.md").write_text(_surface_md(_f("recipe", 99, 60)), encoding="utf-8")
    assert sf._sidecar_layout(flt) is None
    (tmp_path / "Surface.flt.md").write_text(_surface_md(), encoding="utf-8")
    size, fields = sf._sidecar_layout(flt)
    assert size == 200 and fields["recipe"] == (None, "B")


def test_odd_vartype_does_not_crash_the_overkill_readers(tmp_path):
    """'²' 처럼 숫자 모양인데 정수가 아닌 Vartype 에 preview · rich 가 예외로 죽던 것(필요 없는 칸이어도)."""
    md = tmp_path / "Surface.flt.md"
    md.write_text(_surface_md('<Field Name="Other" Vartype="²" Offset="1"/>'), encoding="utf-8")
    assert pv._layout(tmp_path / "Surface.flt") is None      # 필요한 칸이 모자라 None(죽지 않음)
    assert rc._dtype(md) is None


def test_height_reads_its_own_fields(tmp_path):
    md = tmp_path / "Height.flt.md"
    md.write_text('<RecordSize Size="64"/>' + _f("x", 5, 0) + _f("y", 5, 8) + _f("zone", 3, 16)
                  + _f("height", 4, 20), encoding="utf-8")
    size, fields = hf._layout(tmp_path / "Height.flt")
    assert size == 64 and fields["height"] == (20, "f")


@pytest.mark.skipif(not (_UBM / "Surface.flt").exists(), reason="실물 표본 없음")
def test_no_sidecar_152_folder_is_14_vs_0_on_purpose(tmp_path):
    """사진 정보는 152 배치 + 값 검사로 읽고, Overkill 은 사이드카 없이는 읽지 않는다(의도)."""
    w = tmp_path / "w"
    w.mkdir()
    shutil.copy(_UBM / "Surface.flt", w / "Surface.flt")
    sf.load_folder.cache_clear()
    assert len(sf.load_folder(w)) == 14
    assert pv.load_defects(w) == ((), "Surface.flt.md 없음 또는 못 읽음")


# 알고 남긴 예외 — die 맵(``s_DieLocation.dat.md``) 해석은 col/row 골든이 걸린 좌표 경로라 이번 통일
# (2026-12-05, Surface 사이드카)에서 옮기지 않았다.  옮기려면 좌표 골든 두 클래스를 전후로 돌린다.
_KNOWN_OTHER = {"coords/wafer_geometry.py"}


def test_sidecar_xml_is_parsed_in_one_place():
    hits = []
    pat = re.compile(r"\b_RE_(?:SIZE|FIELD|ATTR)\b|\b_VARTYPE_FMT\b|RecordSize\\?s|<RecordSize|<Field\b")
    for py in _APP.rglob("*.py"):
        rel = py.relative_to(_APP).as_posix()
        if rel == "coords/surface_flt.py" or rel in _KNOWN_OTHER:
            continue
        hits += [f"{rel}: {m.group(0)}" for m in pat.finditer(py.read_text(encoding="utf-8"))]
    assert not hits, "사이드카 XML 은 surface_flt.sidecar_table 로 푼다:\n" + "\n".join(hits)
