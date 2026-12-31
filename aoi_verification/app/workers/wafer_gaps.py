"""덜 복사된 웨이퍼 찾기 — 사진을 고르시기 전에 이름과 장수를 말한다(현택님이 고르신 것, 2026-12-31).

장비가 폴더에 남긴 목록(Camtek ``ColorImageGrabingInfo.ini`` · KLA ``.001``)과 앱이 읽은 사진을 견준다.

* **Camtek** — 한 장이라도 모자라면 말한다.  받은 92폴더 중 온전한 83폴더는 모두 0장 차이였다.
* **KLA** — 온전한 LOT 에서도 1~2장 어긋난다(44폴더 중 4).  10% 넘게 모자라거나 정보파일이 중간에 끊겼을 때만 말한다.
* **Conder** — 목록이 없어 장수를 말하지 않는다(폴더가 없는 것만 안다).

잘못이라고 하지 않는다 — 일부러 덜어 낸 폴더일 수 있다.  폴더를 여는 일이라 일꾼에서 부른다."""

from __future__ import annotations

import logging
import os
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Optional

from .. import config
from ..coords import camtek_ini, kla_info
from ..coords.ini_text import read_failures
from ..models.lot_info import read_active_slot
from ..models.slot import _has_slot_content, _list_images, is_ignored_name
from .kla_info_read import _side_by_side

__all__ = ["Look", "Gap", "Survey", "survey", "SHORT", "CUT", "NO_FOLDER", "NO_PHOTO", "UNREAD"]

_LOG = logging.getLogger("aoi.coords")

SHORT = "short"            # 목록보다 사진이 적다
CUT = "cut"                # KLA 정보파일이 중간에 끊겼다
NO_FOLDER = "no_folder"    # 그 웨이퍼 폴더가 없다
NO_PHOTO = "no_photo"      # 폴더는 있는데 사진이 없다(목록도 없다)
UNREAD = "unread"          # 폴더를 못 읽었다 — 없다고 말하지 않는다

KLA_SLACK = 0.10           # KLA 는 목록의 이만큼까지 모자란 것은 말하지 않는다


@dataclass(frozen=True)
class Look:
    """볼 폴더 하나 — ``folder`` 가 None 이면 ``root`` 아래에 그 웨이퍼 폴더가 없던 것이다."""
    slot: str
    side: str                               # "ref" | "val" | 다음 검증 장비는 "+1", "+2" …
    label: str                              # 화면에 적을 웨이퍼 이름
    folder: Optional[Path]
    root: Optional[Path] = None
    paths: Optional[tuple] = None           # 앱이 읽은 사진.  None = 아직 읽지 않은 폴더(다음 검증 장비 · 좌표로 찾기)
    partner: bool = False                   # 상대 쪽에는 사진이 있나 — 있는데 여기 0장이면 말한다


@dataclass(frozen=True)
class Gap:
    look: Look                              # 다시 볼 때 그대로 쓴다
    kind: str
    have: int = 0
    total: int = 0
    open_at: Optional[Path] = None          # [폴더 열기] 가 열 곳 — 폴더가 없으면 윗 폴더


@dataclass
class Survey:
    gaps: list = field(default_factory=list)
    known: dict = field(default_factory=dict)       # {윗 폴더 → 그 안의 폴더 이름들}
    added: list = field(default_factory=list)       # 새로 온 것 [(Look, 폴더, 사진 경로들)] — ``gather`` 일 때만
    strangers: bool = False     # 이름으로 짝지을 수 없는 새 폴더가 왔다(KLA 등) — 처음부터 다시 읽어야 한다


def _stems(paths) -> set:
    return {Path(p).stem.lower() for p in paths}


def _photos(folder: Path) -> list:
    """폴더의 Defect 사진 — 못 열면 ``OSError``(빈 폴더로 보지 않는다)."""
    with os.scandir(folder):
        pass
    return _list_images(folder)


def _listed(folder: Path) -> Optional[tuple]:
    """장비 목록 → ``(사진 이름 줄기들, KLA 인가, 끊겼나)``.  목록이 없으면 None, 못 읽었으면 ``OSError``."""
    before = read_failures()
    names, kla, cut = list(camtek_ini.load_name_folder(folder).values()), False, False
    if not names:
        got = kla_info.listed_photos(folder)
        if got is not None:
            (names, cut), kla = got, True
    if read_failures() != before:
        raise OSError(f"{folder} — 목록을 읽지 못했다")
    if not names and not cut:
        return None
    return {Path(n).stem.lower() for n in names
            if config.CONFIG.is_image(n) and not is_ignored_name(n)}, kla, cut


def _gap(look: Look, folder: Path, paths) -> Optional[Gap]:
    listed = _listed(folder)
    if listed is not None:
        want, kla, cut = listed
        have = len(want & _stems(paths))
        if cut:
            return Gap(look, CUT, have, len(want), folder)
        if len(want) - have > (KLA_SLACK * len(want) if kla else 0):
            return Gap(look, SHORT, have, len(want), folder)
    if not paths and look.partner:
        return Gap(look, NO_PHOTO, 0, 0, folder)
    return None


def _check(look: Look, listing, gather: bool) -> tuple:
    """폴더 하나 → ``(Gap | None, 새로 온 것 | None)``."""
    folder = look.folder
    if folder is None:
        if listing is None:
            return Gap(look, UNREAD, open_at=look.root), None
        if look.slot not in listing:
            return Gap(look, NO_FOLDER, open_at=look.root), None
        folder = look.root / look.slot
    try:
        paths = look.paths
        if paths is None:                           # 아직 읽지 않은 폴더 — 지금 있는 사진으로 센다
            return _gap(look, folder, _photos(folder)), None
        if not gather:
            if look.folder is None:                 # 스캔은 '없음' 이라 했는데 지금은 있다 — 못 읽었던 것이다
                return Gap(look, UNREAD, open_at=folder), None
            return _gap(look, folder, paths), None
        mine = set(paths)
        new = [p for p in _photos(folder) if p not in mine]
        gap = _gap(look, folder, (*paths, *new))
        if new:
            read_active_slot(folder)                # 카세트 번호 — 화면 스레드가 서버를 읽지 않게 미리
            return (replace(gap, look=replace(look, folder=folder, paths=(*paths, *new))) if gap else None,
                    (look, folder, new))
        return gap, None
    except FileNotFoundError:
        # 서버가 끊겨도 윈도는 같은 예외를 낸다(winerror 53) — 윗 폴더가 열릴 때만 '없다' 고 말한다.
        try:
            with os.scandir(folder.parent):
                return Gap(look, NO_FOLDER, open_at=folder.parent), None
        except OSError:
            return Gap(look, UNREAD, open_at=folder), None
    except OSError:
        return Gap(look, UNREAD, open_at=folder), None


def survey(looks, known: dict, *, gather: bool = False) -> Survey:
    """``looks`` 를 모두 본다.  ``gather`` 면(다시 확인) 그 사이 새로 온 사진 · 폴더도 모은다.

    ``known`` = ``{윗 폴더 → 이미 아는 폴더 이름들}``.  값이 None 이면 지금 있는 것을 아는 것으로 친다('일부 슬롯만')."""
    looks = list(looks)
    listings: dict = {}
    out = Survey()
    for root in dict.fromkeys(k.root for k in looks if k.folder is None and k.root is not None):
        try:
            with os.scandir(root) as it:
                listings[root] = frozenset(e.name for e in it if e.is_dir())
        except OSError:
            listings[root] = None
    # 아직 스캔하지 않은 장비의 폴더 이름이 하나도 안 맞으면 이름 규칙이 다른 것(KLA)이다 — '없음' 이라고 말할 수 없다.
    same_names = {k.root for k in looks if k.folder is None and k.slot in (listings.get(k.root) or ())}
    looks = [k for k in looks if k.folder is not None or k.paths is not None or k.root in same_names]
    for answer in _side_by_side(lambda k: _check(k, listings.get(k.root), gather), looks):
        try:
            gap, new = answer.result()
        except Exception:               # 한 폴더의 뜻밖의 모양이 나머지를 막지 않게
            _LOG.exception("덜 복사된 웨이퍼 확인 실패 — 이 폴더는 말하지 않습니다")
            continue
        if gap is not None:
            out.gaps.append(gap)
        if new is not None:
            out.added.append(new)
    waiting = {g.look.root for g in out.gaps if g.kind == NO_FOLDER and g.look.paths is not None}
    for root, now in listings.items():
        before = known.get(root)
        out.known[root] = before if before is not None else now
        if root in waiting and now and before is not None:
            slots = {k.slot for k in looks}
            out.strangers |= any(_has_slot_content(root / n) for n in now - before - slots)
    return out
