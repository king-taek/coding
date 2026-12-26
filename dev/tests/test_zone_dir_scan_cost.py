"""Zone 폴더 찾기 — 이름이 맞는 것만 폴더인지 묻는다(파일마다 stat 하지 않는다).  목록은 예전과 같다."""
from __future__ import annotations

import os

from aoi_verification.app.coords import zone_name as zn


def test_same_dirs_as_before_without_stat_per_file(tmp_path, monkeypatch):
    for d in ("Zones", "Recipe2-Zones", "Recipe10-Zones", "Recipe3-Zones", "recipe4-zones", "Other"):
        (tmp_path / d).mkdir()
    (tmp_path / "Recipe5-Zones").write_text("폴더가 아니라 파일")
    for i in range(50):
        (tmp_path / f"{i}.t.jpeg").write_bytes(b"")

    # 예전 식(폴더인지 먼저 묻기)의 결과 — 순서까지 같아야 한다
    old = sorted((d.name for d in tmp_path.iterdir()
                  if d.is_dir() and zn.ZONE_DIR_RE.match(d.name)
                  and d.name.lower() not in {x.lower() for x in zn._ZONE_SUBDIRS}),
                 key=lambda n: int(zn.ZONE_DIR_RE.match(n).group(1)))

    asked: list[str] = []
    real = os.stat

    def stat(p, *a, **k):
        asked.append(os.path.basename(os.fspath(p)))
        return real(p, *a, **k)
    monkeypatch.setattr(os, "stat", stat)
    got = zn._zone_dirs(tmp_path)
    monkeypatch.undo()

    assert got == [*zn._ZONE_SUBDIRS, *old]
    assert old == ["Recipe3-Zones", "recipe4-zones", "Recipe10-Zones"]
    assert not [n for n in asked if n.endswith(".jpeg")]
