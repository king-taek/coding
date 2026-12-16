"""Overkill 튜닝 — 고른 것(꼭 잡기 · Overkill)을 CSV 한 장으로 저장한다(현택님 2026-11-24 안 B).

엑셀에서 열린다(UTF-8 BOM).  다른 사람에게 넘길 때 쓴다.  앱에서 다시 여는 길은 없앴다(현택님 2026-12-16, PR #258 정리).
열 이름은 파일 형식이라 화면 문구(ko.py)와 따로 둔다.
"""

from __future__ import annotations

import csv
from pathlib import Path

DEFECT, OVERKILL = "Defect", "Overkill"
HEAD = ("표시", "파일명", "웨이퍼", "LOT", "슬롯", "Zone", "번호", "X(µm)", "Y(µm)",
        "Area(µm²)", "Width(µm)", "Length(µm)", "Contrast")


def write_csv(path: Path, rows) -> None:
    """``rows`` = HEAD 순서의 값 묶음들."""
    with open(path, "w", encoding="utf-8-sig", newline="") as f:
        out = csv.writer(f)
        out.writerow(HEAD)
        out.writerows(rows)
