"""매칭 결과 데이터 클래스."""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

from .slot import lot_of, wafer_title

# `FinalResult.mode` 값 — Defect 추출(매칭 없이 한쪽 폴더에서 고른 사진만 엑셀로).
# 이때 ``unmatched_refs`` 가 고른 사진 목록이고 ``matches`` 는 비어 있다.
EXTRACT_MODE = "extract"

# `MissEntry.cannot` — 짝이 없는 것이 아니라 **견줄 수 없던** 까닭(상대 쪽을 못 읽음).  "" = 견줬는데 짝이 없음.
CANNOT_NO_COORD = "no_coord"      # 상대 쪽 웨이퍼의 사진 좌표를 하나도 못 읽음
CANNOT_FRAME = "frame"            # die 크기를 못 읽은 Camtek 웨이퍼 — 상대(KLA · Conder)와 좌표 기준이 다름


@dataclass
class MatchResult:
    """기준 사진 ↔ 검증 사진 1:1 매칭 한 줄."""
    slot: str
    ref_path: Path        # 기준 쪽 사진
    val_path: Path        # 검증 쪽 사진
    score: float
    # 검증 장비 번호(기준 1 ↔ 검증 여러 장비, `models/multi_val.py`).  0 = 첫 검증 장비
    # (장비가 하나면 늘 0).  다른 장비의 사진이 같은 이름이어도 키가 겹치지 않게 한다.
    equip: int = 0

    @property
    def key(self) -> tuple:
        # 장비가 하나일 때의 키는 예전과 똑같다(3칸) — 장비 번호는 0 이 아닐 때만 붙는다.
        base = (self.slot, self.ref_path.name, self.val_path.name)
        return base + (self.equip,) if self.equip else base


@dataclass
class MissEntry:
    """매칭되지 못해 상대 장비의 미탐(놓침)으로 기록되는 항목."""
    slot: str
    side: str            # "ref" or "val" (어느 장비에서 봤는데 상대가 못 봤는지)
    path: Path
    note: str = ""
    equip: int = 0       # 검증 장비 번호 — `MatchResult.equip` 과 같다
    cannot: str = ""     # 견줄 수 없던 까닭(`CANNOT_*`) — "" 이면 '매치 없음', 있으면 '비교 못 함'


@dataclass
class FinalResult:
    """엑셀 저장으로 전달되는 최종 결과 묶음."""
    mode: str                                            # "single" | "cross" | EXTRACT_MODE
    ref_machine: str                                     # 예) "1호기"
    val_machine: str                                     # 예) "3호기"
    # 입력한 폴더 주소 — 결과 화면이 '어느 폴더로 돌렸는지' 를 보인다(없으면 안 보임).
    ref_root: str = ""
    val_root: str = ""
    matches: list[MatchResult] = field(default_factory=list)
    slot_only_ref: list[str] = field(default_factory=list)
    slot_only_val: list[str] = field(default_factory=list)
    # 폴더는 있는데 못 읽은 웨이퍼 — [(slot명, "ref"/"val")].  위 두 목록에는 넣지 않는다.
    unread_slots: list[tuple[str, str]] = field(default_factory=list)
    # Stage 2 에서 매칭을 찾지 못한 (Skip + No-match) 기준 사진들 — 엑셀에
    # ‘기준 이미지 + 빨간 파일명’ 행으로 함께 표기 (#7).
    unmatched_refs: list[MissEntry] = field(default_factory=list)
    # KLA 장비 사용 시: {slot명(WaferID) → KLA 하위폴더명}.  엑셀 B열에 slot명 아래
    # 회색 글씨로 KLA 폴더명을 함께 표기한다.
    kla_folders: dict[str, str] = field(default_factory=dict)
    # {slot명 → 카세트 슬롯 번호(`WaferInfo.ini` 의 `ActiveSlot`)}.  엑셀 B열에 slot명
    # 아래 `(#6)` 으로 함께 표기한다.  못 읽은 슬롯은 아예 들어오지 않는다(표기 생략).
    slot_numbers: dict[str, str] = field(default_factory=dict)
    # Wafer map 용 — {slot명 → (기준 사진 경로들, 검증 사진 경로들)}.  스캔 결과에서
    # 옮겨 담는다(결과 화면·엑셀 시트가 같은 목록을 본다).  매치 여부는 ``matches`` 로.
    slot_images: dict[str, tuple[list[Path], list[Path]]] = field(default_factory=dict)
    # Defect 추출(여러 LOT) — {LOT 이름 → 호기}.  LOT 시트의 머리칸에 쓴다.
    lot_machines: dict[str, str] = field(default_factory=dict)
    # {(큐 쪽 "ref"|"val", slot명) → 좌표를 모르는 상대 사진 수} — 그 웨이퍼의 '매치 없음' 옆에 장수만 적는다.
    pool_unknown: dict[tuple[str, str], int] = field(default_factory=dict)
    # 후보 선별에서 [이 웨이퍼 빼기] 로 뺀 웨이퍼 — 말없이 사라지지 않게 결과 화면 · 엑셀에 이름을 남긴다.
    dropped: list[str] = field(default_factory=list)
    # 화면 · 엑셀에 slot명 대신 적을 {slot명 → (WaferID, 카세트 슬롯 번호)} — 짝 없는 KLA 웨이퍼는 slot명이 폴더 이름이다.
    names: dict[str, tuple[str, str]] = field(default_factory=dict)

    def name_of(self, slot: str) -> tuple[str, str]:
        return self.names.get(slot) or (slot, self.slot_numbers.get(slot, ""))

    def title(self, slot: str) -> str:
        return wafer_title(*self.name_of(slot))


def extract_result(machine: str, picked: dict, *, kla_folders=None,
                   slot_numbers=None, lot_machines=None) -> FinalResult:
    """Defect 추출의 엑셀 입력 — ``picked`` : {slot명 → 고른 사진 경로들}.

    고른 사진은 ``unmatched_refs`` 로 싣는다.  exporter 가 미매칭 행과 **같은 모양**
    (C=사진, D=파일명·계측·좌표 글자)으로 적게 하려는 것이고(사용자 결정), '미매칭'
    표시는 ``mode`` 를 보고 exporter 가 뺀다.  Wafer map 에는 **고른 사진만** 찍힌다."""
    rows: list[MissEntry] = []
    images: dict[str, tuple[list[Path], list[Path]]] = {}
    for slot in sorted(picked):
        paths = [Path(p) for p in picked[slot]]
        if not paths:
            continue
        rows += [MissEntry(slot=slot, side="ref", path=p) for p in paths]
        images[slot] = (paths, [])
    # 고른 사진이 LOT 하나에만 있으면 그 LOT 의 호기가 결과 전체의 호기다(LOT 시트가 안 갈린다).
    picked_lots = {lot_of(slot) for slot in images}
    if len(picked_lots) == 1:
        machine = (lot_machines or {}).get(picked_lots.pop()) or machine
    return FinalResult(mode=EXTRACT_MODE, ref_machine=machine, val_machine="",
                       unmatched_refs=rows,
                       kla_folders=dict(kla_folders or {}),
                       slot_numbers=dict(slot_numbers or {}),
                       slot_images=images,
                       lot_machines=dict(lot_machines or {}))



NAMES_SHOWN = 3        # 한 줄에 이름은 셋까지 — 나머지는 장수로


def short_names(names) -> str:
    """웨이퍼 이름들을 한 줄로 — ``A, B, C 외 2장``."""
    from ..i18n import KO
    names = list(names)
    head = ", ".join(names[:NAMES_SHOWN])
    more = len(names) - NAMES_SHOWN
    return KO.NAMES_MORE_FMT.format(names=head, n=more) if more > 0 else head


def cannot_reason(side: str, code: str) -> str:
    """'비교 못 함' 의 까닭 한마디 — 못 읽은 것은 큐의 **상대** 쪽이다."""
    from ..i18n import KO
    if code == CANNOT_FRAME:
        return KO.CANNOT_FRAME
    return KO.CANNOT_NO_COORD_FMT.format(side=KO.KLA_FOUND_SIDE["val" if side == "ref" else "ref"])


def unknown_reason(side: str, n: int) -> str:
    """상대 사진 일부의 자리를 모르는 웨이퍼의 '매치 없음' 에 붙이는 말 — ``검증 31장 자리 모름``."""
    from ..i18n import KO
    return KO.POOL_UNKNOWN_FMT.format(side=KO.KLA_FOUND_SIDE["val" if side == "ref" else "ref"], n=n)


def cannot_lines(result: FinalResult) -> list[str]:
    """결과 화면의 '비교 못 함' 줄들 — ``웨이퍼 · 까닭``.  까닭이 같은 웨이퍼는 한 줄로 모은다."""
    from ..i18n import KO
    by_why: dict[str, dict] = {}
    for u in result.unmatched_refs:
        if u.cannot:
            by_why.setdefault(cannot_reason(u.side, u.cannot), {})[u.slot] = None
    for (side, slot), n in sorted(result.pool_unknown.items()):
        by_why.setdefault(unknown_reason(side, n), {})[slot] = None
    return [KO.CANNOT_LINE_FMT.format(names=short_names(map(result.title, sorted(slots))), why=why) for why, slots in by_why.items()]
