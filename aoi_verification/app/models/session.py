"""세션 상태(자동 저장/이어하기) 모델 + JSON 직렬화 헬퍼.

두 가지를 둔다 — 마치지 못한 검증 하나(``current_session.json``, 입력값만 되살린다)와 끝낸 검증 여러 개
(``finished/``, 결과 화면을 그대로 되살린다).  서로의 파일을 건드리지 않는다."""

from __future__ import annotations

import gzip
import hashlib
import json
import logging
import os
import time
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
from dataclasses import MISSING, dataclass, field, fields, is_dataclass
from pathlib import Path
from types import SimpleNamespace
from typing import Any

from .. import config
from ..utils import paths
from .slot import has_t_token

_LOG = logging.getLogger("aoi.session")


@dataclass
class SessionState:
    """현재 작업 중인 검증 세션의 모든 상태."""

    # ── 입력 ────────────────────────────────────────────────────────────
    mode: str = "single"                       # "single" | "cross"
    ref_root: str = ""
    val_root: str = ""
    ref_machine: str = ""
    val_machine: str = ""
    threshold: float = 0.7
    session_id: str = ""

    # ── Stage 1 진행 상태 ────────────────────────────────────────────────
    stage: str = "setup"                       # setup|stage1|stage2|result
    phase: str = "A"                           # cross 모드에서 "A" / "B"
    # ImageItem.key → "verify" | "exclude" (Stage 1 의 누적 결정)
    decisions: dict[str, str] = field(default_factory=dict)

    # ── Stage 2 진행 상태 ────────────────────────────────────────────────
    matches: list[dict[str, Any]] = field(default_factory=list)
    skipped: list[str] = field(default_factory=list)        # defer 풀
    no_match: list[str] = field(default_factory=list)       # 매칭 없음 확정

    # ── Phase A 진행 상태 ───────────────────────────────────────────────
    # ※ 교차 검증(양쪽을 서로 바꿔 한 번 더 도는 모드)이 제거되면서 그 전용 필드
    #   (decision_history·phase_a_decisions·phase_a_no_match·cross_*)는 쓰는 곳도
    #   읽는 곳도 없어져 함께 지웠다.  옛 세션 파일의 그 키들은 `from_dict` 가
    #   미지 키를 걸러 무시하므로 이어하기는 그대로 동작한다.
    phase_a_matched_val_keys: list[str] = field(default_factory=list)
    phase_a_matches: list[dict[str, Any]] = field(default_factory=list)

    # ── 메타 ────────────────────────────────────────────────────────────
    updated_at: float = field(default_factory=lambda: time.time())

    # ------------------------------------------------------------------
    # serialisation
    # ------------------------------------------------------------------
    def to_dict(self) -> dict[str, Any]:
        # 얕게 — json.dumps 만 쓰므로 깊은 복사(asdict)가 필요 없다.  필드가 전부 JSON 기본형이라
        # 파일 바이트는 같고, 결정 수천 건마다 통째로 복사하던 시간이 빠진다(최적화 검토 A1).
        return {f.name: getattr(self, f.name) for f in fields(self)}

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "SessionState":
        # 알 수 없는 키는 무시하여 하위 호환 유지
        valid = {k: data[k] for k in data if k in cls.__dataclass_fields__}
        return cls(**valid)


# ---------------------------------------------------------------------------
# Persistence — single shared file in cache dir
# ---------------------------------------------------------------------------
_SESSION_FILE = "current_session.json"


def session_path() -> Path:
    return paths.session_cache_dir() / _SESSION_FILE


def save(state: SessionState) -> None:
    state.updated_at = time.time()
    paths.write_json(session_path(), state.to_dict())


def load() -> SessionState | None:
    p = session_path()
    if not p.exists():
        return None
    try:
        data = json.loads(p.read_text(encoding="utf-8"))
        return SessionState.from_dict(data)
    except Exception:
        return None


def clear() -> None:
    p = session_path()
    try:
        if p.exists():
            p.unlink()
    except OSError:
        pass


# ---------------------------------------------------------------------------
# 끝낸 검증 — 같은 폴더를 다시 넣으면 결과 화면 그대로 연다(현택님 2026-12-31)
#
#   · 폴더 조합 하나에 파일 하나(``finished/<폴더 조합>.json.gz``) — 띠도 하나만 보인다.  같은 폴더를 다시
#     끝내면 새것이 옛것을 바꾼다.
#   · 첫 줄은 머리(띠에 쓸 말과 형식), 둘째 줄이 내용이다 — 띠는 첫 줄만 읽는다.
#   · 사진은 담지 않는다.  경로 · 짝 · 점수 · 좌표와, 그때 그 파일들의 크기 · 고친 때(지문)만 담는다.
#   · 자리는 캐시 폴더(사용자 홈)라 업데이트가 앱 폴더를 통째로 바꿔도 남는다.
# ---------------------------------------------------------------------------
# 담는 모양이나 뜻이 바뀌면 올린다 — 옛 기록은 띠가 뜨지 않고 로그만 남는다.  필드 이름이 바뀐 것은
# 머리의 ``shape`` 로 저절로 걸린다(:func:`_misfit`).
FINISHED_FORMAT = 1
KEEP_FINISHED = 30
KEEP_FINISHED_BYTES = 100 * 1024 * 1024
MAX_PAIRS = 1_000_000               # 구형 기본 모드의 점수 쌍 — 넘으면 남기지 않는다


class FinishedError(Exception):
    """끝낸 검증을 열 수 없다.  ``why`` = "changed" · "unreachable" · "broken"."""

    def __init__(self, why: str, detail: Any = None) -> None:
        super().__init__(f"{why}: {detail}")
        self.why, self.detail = why, detail


def finished_path(roots) -> Path:
    """넣은 폴더들(기준 · 검증 · 추가 검증 …)의 기록 파일 자리."""
    key = "\n".join(os.path.normcase(os.path.normpath(str(r).strip())) for r in roots)
    d = paths.session_cache_dir() / "finished"
    return d / f"{hashlib.sha1(key.encode('utf-8', 'replace')).hexdigest()[:20]}.json.gz"


# -- 담기 · 꺼내기 ------------------------------------------------------------
# 목록은 그대로, 나머지는 열쇠 하나짜리 사전으로 적는다.  경로와 바뀌지 않는(frozen) 것은 표에 한 번만 적고
# 번호로 가리킨다 — 같은 사진이 스캔 · 후보 풀 · 선별 · 매치에 거듭 나온다.
class Pack:
    """실행 상태를 JSON 으로.  화면 스레드에서 :meth:`put`, 일꾼에서 :meth:`body`.

    ``types`` = {이름: 클래스} — 여기 없는 것이 들어 있으면 ``TypeError``(조용히 빠뜨리지 않는다)."""

    def __init__(self, types: dict) -> None:
        self._name = {cls: name for name, cls in types.items()}
        self._paths: list[str] = []
        self._path_no: dict[str, int] = {}
        self._items: list = []
        self._item_no: dict[int, int] = {}
        self._keep: list = []                      # id 로 외우므로 다 담을 때까지 붙든다
        self._later: list = []
        self.used: dict[str, list[str]] = {}

    def put(self, x):
        t = type(x)
        if x is None or t in (str, int, float, bool):
            return x
        if t is list:
            return [self.put(v) for v in x]
        if isinstance(x, Path):
            s = str(x)
            n = self._path_no.get(s)
            if n is None:
                n = self._path_no[s] = len(self._paths)
                self._paths.append(s)
            return {"p": n}
        if t is tuple:
            return {"t": [self.put(v) for v in x]}
        if t in (set, frozenset):
            return {"s" if t is set else "z": [self.put(v) for v in x]}
        if t in (dict, defaultdict):
            flat: list = []
            for k, v in x.items():
                flat += (self.put(k), self.put(v))
            return {"d" if t is dict else "e": flat}
        if t is SimpleNamespace:
            return {"n": [self.put(vars(x))]}
        name = self._name.get(t)
        if name is None:
            if isinstance(x, float):               # numpy 실수 — 파이썬 실수와 같은 값
                return float(x)
            raise TypeError(f"끝낸 검증에 담을 수 없는 값: {t.__module__}.{t.__qualname__}")
        if not is_dataclass(t):                    # 점수 캐시 — 한 실행 안에서 여럿이 같은 것을 든다
            return {"i": self._shared(x, lambda n: self._later.append((n, name, x.dump(MAX_PAIRS))))}
        if t.__dataclass_params__.frozen:
            return {"i": self._shared(x, lambda n: self._items.__setitem__(n, self._fields(name, x)))}
        return self._fields(name, x)

    def _shared(self, x, write) -> int:
        n = self._item_no.get(id(x))
        if n is None:
            n = self._item_no[id(x)] = len(self._items)
            self._keep.append(x)
            self._items.append(None)
            write(n)
        return n

    def _fields(self, name: str, x) -> dict:
        names = self.used.get(name)
        if names is None:
            names = self.used[name] = [f.name for f in fields(x)]
        return {name: [self.put(getattr(x, n)) for n in names]}

    def body(self, state, prints) -> dict:
        for n, name, data in self._later:
            self._items[n] = {name: [self.put(data)]}
        self._later = []
        return {"paths": self._paths, "items": self._items, "state": state, "prints": prints}


class _Unpack:
    def __init__(self, types: dict, used: dict, body: dict) -> None:
        self._types, self._used = types, used
        self._paths = [Path(p) for p in body["paths"]]
        self._raw = body["items"]
        self._items: dict[int, Any] = {}

    def get(self, x):
        if type(x) is list:
            return [self.get(v) for v in x]
        if type(x) is not dict:
            return x
        (tag, v), = x.items()
        if tag == "p":
            return self._paths[v]
        if tag == "i":
            if v not in self._items:
                self._items[v] = self.get(self._raw[v])
            return self._items[v]
        got = [self.get(e) for e in v]
        if tag == "t":
            return tuple(got)
        if tag == "s":
            return set(got)
        if tag == "z":
            return frozenset(got)
        if tag in ("d", "e"):
            d = dict(zip(got[::2], got[1::2]))
            return d if tag == "d" else defaultdict(list, d)
        if tag == "n":
            return SimpleNamespace(**got[0])
        cls = self._types[tag]
        return cls(**dict(zip(self._used[tag], got))) if is_dataclass(cls) else cls.load(got[0])


def _misfit(head: dict, types: dict, keys: list) -> str:
    """지금 앱이 그대로 되살릴 수 없는 까닭 — 되살릴 수 있으면 ``""``."""
    if head.get("format") != FINISHED_FORMAT:
        return f"형식 {head.get('format')} (지금 {FINISHED_FORMAT})"
    if head["keys"] != keys:
        return f"실행 상태 항목이 다름: {sorted(set(head['keys']) ^ set(keys))}"
    for name, had in head["shape"].items():
        cls = types.get(name)
        if cls is None:
            return f"없어진 종류: {name}"
        now = {f.name: f for f in fields(cls)}
        odd = [n for n in had if n not in now]
        odd += [n for n, f in now.items()
                if n not in had and f.default is MISSING and f.default_factory is MISSING]
        if odd:
            return f"{name} 의 항목이 다름: {odd}"
    return ""


def save_finished(roots, head: dict, pack: Pack, state, prints: dict, keys: list) -> None:
    """기록 하나를 쓰고 오래된 것을 치운다.  실패는 예외로 올린다(부르는 쪽이 로그만 남긴다)."""
    out = finished_path(roots)
    body = pack.body(state, prints)
    head = {**head, "format": FINISHED_FORMAT, "keys": keys, "shape": pack.used}
    text = json.dumps(head, ensure_ascii=False) + "\n" + json.dumps(body, ensure_ascii=False)

    def write(tmp: Path) -> None:
        with gzip.open(tmp, "wt", encoding="utf-8", compresslevel=5) as f:
            f.write(text)
    out.parent.mkdir(parents=True, exist_ok=True)
    paths.save_via_temp(out, write)
    _prune_finished(out)


def forget_finished(roots) -> None:
    try:
        finished_path(roots).unlink(missing_ok=True)
    except OSError as exc:
        _LOG.warning("끝낸 검증의 옛 기록을 지우지 못했습니다: %s", exc)


def _prune_finished(newest: Path) -> None:
    """최근 :data:`KEEP_FINISHED` 개 · 모두 합쳐 :data:`KEEP_FINISHED_BYTES` 까지만 둔다(방금 쓴 것은 늘 둔다)."""
    try:
        found = sorted(((p.stat().st_mtime, p.stat().st_size, p) for p in newest.parent.iterdir()),
                       key=lambda t: (t[2] == newest, t[0]), reverse=True)
        total = 0
        for i, (_at, size, p) in enumerate(found):
            total += size
            if i and (i >= KEEP_FINISHED or total > KEEP_FINISHED_BYTES):
                p.unlink()
    except OSError as exc:
        _LOG.warning("오래된 끝낸 검증 기록을 치우지 못했습니다: %s", exc)


_told: set = set()                  # 못 읽은 기록 — 폴더를 확인할 때마다 같은 로그를 쌓지 않게


def peek_finished(roots, types: dict, keys: list) -> dict | None:
    """그 폴더들로 끝낸 검증의 머리.  없거나 지금 앱이 되살릴 수 없으면 ``None``(까닭은 로그)."""
    p = finished_path(roots)
    try:
        with gzip.open(p, "rt", encoding="utf-8") as f:
            head = json.loads(f.readline())
        why = _misfit(head, types, keys)
        if not why:
            return head
    except FileNotFoundError:
        return None
    except Exception as exc:
        why = f"읽지 못함: {exc!r}"
    if (p, why) not in _told:
        _told.add((p, why))
        _LOG.warning("끝낸 검증 기록을 쓰지 않습니다(%s) — %s", p.name, why)
    return None


def open_finished(roots, types: dict, keys: list) -> tuple[dict, dict, dict]:
    """``(머리, 상태, 지문)`` — 그 사이 파일이 바뀌었거나 읽을 수 없으면 :class:`FinishedError`.

    폴더(NAS)를 훑으므로 일꾼에서만 부른다."""
    try:
        with gzip.open(finished_path(roots), "rt", encoding="utf-8") as f:
            head, body = json.loads(f.readline()), json.loads(f.readline())
        why = _misfit(head, types, keys)
        if why:
            raise ValueError(why)
        prints = body["prints"]
        state = _Unpack(types, head["shape"], body).get(body["state"])
    except Exception as exc:
        _LOG.warning("끝낸 검증 기록을 열지 못했습니다", exc_info=True)
        raise FinishedError("broken", str(exc)) from exc
    now = take_prints(prints)
    gone, changed, added = _differ(prints, now)
    if gone or changed or added:
        _LOG.info("끝낸 검증을 열지 않음 — 없어짐 %s · 바뀜 %s · 새로 생김 %s", gone[:5], changed[:5], added[:5])
        raise FinishedError("changed", (gone, changed, added))
    return head, state, now


# -- 지문 — 그때 그 파일들인가 -------------------------------------------------
# 앱이 결과에 쓰지 않는 파일 — 탐색기 · 엑셀이 만들어 두는 것까지 '바뀌었다' 고 하면 멀쩡한 결과를 못 연다.
_NOT_OURS = (".db", ".pass", ".lnk", ".tmp", ".xlsx", ".xls", ".pptx")
_SCANS = "*.t.*"                     # Scan 사진은 수천 장이라 한 줄로 묶는다


def take_prints(dirs) -> dict:
    """{폴더: {이름: [크기, 고친 때]}} — 폴더 목록 한 번씩만 읽는다(파일마다 묻지 않는다).

    없는 폴더는 빈 채로 둔다.  서버에 닿지 못하면 :class:`FinishedError` ``unreachable`` —
    '없어졌다' 와 가려야 잠깐 끊긴 것을 바뀐 것으로 말하지 않는다."""
    dirs = list(dirs)
    with ThreadPoolExecutor(max_workers=8) as pool:
        return dict(zip(dirs, pool.map(_prints_of, dirs)))


def _prints_of(folder: str) -> dict:
    out: dict = {}
    scans: list = []
    try:
        with os.scandir(folder) as it:
            for e in it:
                name = e.name
                if (name.startswith((".", "~$")) or name.lower() == "desktop.ini"
                        or name.lower().endswith(_NOT_OURS) or not e.is_file()):
                    continue
                st = e.stat()
                if config.CONFIG.is_image(name) and has_t_token(name):
                    scans.append((name, st.st_size, int(st.st_mtime)))
                else:
                    out[name] = [st.st_size, st.st_mtime]
    except FileNotFoundError as exc:
        up = os.path.dirname(folder)
        try:                             # 윗 폴더가 보이고 거기 없어야 '없어졌다' 다
            if os.path.basename(folder) not in os.listdir(up):
                return {}
        except OSError:
            pass
        raise FinishedError("unreachable", folder) from exc
    except OSError as exc:
        raise FinishedError("unreachable", folder) from exc
    if scans:
        out[_SCANS] = [len(scans), hashlib.sha1(repr(sorted(scans)).encode("utf-8", "replace")).hexdigest()]
    return out


def _differ(was: dict, now: dict) -> tuple[list, list, list]:
    """(없어진 · 바뀐 · 새로 생긴) 파일 이름들."""
    def same(a, b) -> bool:
        return a[0] == b[0] and (a[1] == b[1] if isinstance(a[1], str) else int(a[1]) == int(b[1]))
    gone, changed, added = [], [], []
    for d, had in was.items():
        has = now.get(d, {})
        gone += [n for n in had if n not in has]
        changed += [n for n in had if n in has and not same(had[n], has[n])]
        added += [n for n in has if n not in had]
    return gone, changed, added
