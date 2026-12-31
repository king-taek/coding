"""이전 결과 엑셀을 기준으로 쓸 때의 좌표 — 풀어 둔 폴더 옆의 사이드카 파일.

:mod:`~..utils.excel_ref` 가 엑셀을 ``<루트>/<슬롯>/<파일명>`` 사진으로 풀면서 루트에
``.excel_ref.json`` 을 함께 쓴다(사진마다 엑셀 셀에 적혀 있던 col/row · x/y).
풀어 둔 사진에는 옆에 INI·``.001`` 이 없어 다른 파서가 좌표를 못 읽으므로, 여기서 읽는다.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Optional

from ..utils import nas_wait
from .ini_text import cache_reads, is_file, note_read_failure
from .models import NUMBER_WARN_NO_GRID, DefectCoord

__all__ = ["NUMBER_WARN_NO_GRID", "SIDECAR_NAME", "resolve", "photo_key"]

SIDECAR_NAME = ".excel_ref.json"


def photo_key(slot: str, stem: str) -> str:
    return f"{slot}/{stem}".lower()


@cache_reads(8)
def _load_all(root: str) -> dict:
    try:
        data = json.loads(nas_wait.read_bytes(Path(root) / SIDECAR_NAME).decode("utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError) as e:
        note_read_failure(e)
        return {}


@cache_reads(256)
def _has_sidecar(root: str) -> bool:
    """루트에 사이드카가 있나 — 모든 사진이 이 파서를 먼저 거치므로 사진마다 stat 하지 않게
    루트 단위로 기억한다(검증 시작 때 비운다).  사이드카는 엑셀을 풀 때 임시 폴더에 쓰고
    폴더째 이름을 바꿔 생기므로, 그 루트의 사진 경로가 알려진 뒤에 새로 생기는 일은 없다."""
    return is_file(Path(root) / SIDECAR_NAME)


def _load(root: str) -> dict:
    return _load_all(root).get("photos", {})


def kla_slot_ids(folder: Path) -> tuple:
    """엑셀에서 푼 **KLA** 슬롯 폴더의 ``(WaferID, 카세트 슬롯 번호)`` — 아니면 ``(None, None)``.

    KLA 정보파일(.001)이 없는 폴더라 ``kla_info.read_header_ids`` 가 못 읽는다.  엑셀의 슬롯 칸이
    WaferID 이므로 폴더 이름이 곧 WaferID 다.  이게 KLA 로 인식돼야 KLA↔Camtek 좌표 보정·
    슬롯 번호 표기가 일반 KLA 폴더와 같게 돈다."""
    f = Path(folder)
    if not is_file(f.parent / SIDECAR_NAME):
        return None, None
    rec = _load_all(str(f.parent)).get("slots", {}).get(f.name)
    if not rec or not rec.get("kla"):
        return None, None
    return f.name.strip().upper(), rec.get("no")


def resolve(image_path: Path) -> Optional[DefectCoord]:
    """``<루트>/<슬롯>/<사진>`` 이고 루트에 사이드카가 있으면 그 좌표, 아니면 None."""
    p = Path(image_path)
    root = p.parent.parent
    if not _has_sidecar(str(root)):
        return None
    rec = _load(str(root)).get(photo_key(p.parent.name, p.stem))
    if not rec:
        return None
    try:
        return DefectCoord(
            col=int(rec["col"]), row=int(rec["row"]),
            x=float(rec["x"]), y=float(rec["y"]), source=str(rec["source"]),
            native_x=rec.get("native_x"), native_y=rec.get("native_y"),
            col_shift=int(rec.get("col_shift", 0)), row_shift=int(rec.get("row_shift", 0)),
            number_warn=str(rec.get("number_warn", "")))
    except (KeyError, TypeError, ValueError):
        return None
