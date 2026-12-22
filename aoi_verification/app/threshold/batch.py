"""한 Zone 의 Defect 를 한꺼번에 판정한다 — :func:`preview.why_dropped` 의 배열판.

사진 수만 장에서 슬라이더 한 칸 · [적용] 마다 Defect 를 하나씩 판정해 렉이 났다.  판정 규칙의 **기준은
``preview.why_dropped``** 이고 여기는 결과(빠짐 · 까닭)가 Defect 하나하나 똑같아야 한다 — 규칙을 고치면 둘 다
고친다(가드: ``dev/tests/test_overkill_lag.py``).
"""

from __future__ import annotations

import math
from operator import attrgetter

import numpy as np

from . import preview as P
from . import rich as RS
from .rules import FEATURE_AREA, FEATURE_CONTRAST, FEATURE_LENGTH, FEATURE_WIDTH, Filter

__all__ = ["Batch"]

_KEEP = 8           # 기억해 두는 기준 조합 수


class Batch:
    """``defects`` 는 **한 Zone 키**(``key``)의 것 — 열은 한 번만 만든다."""

    def __init__(self, defects, zones: dict, key: tuple) -> None:
        self.defects, self.zones, self.key = defects, zones, key
        self.zone = zones.get(key)
        n = len(defects)

        def col(get, dtype=float):
            return np.fromiter(map(get, defects), dtype, n)

        self._bin = col(attrgetter("bin"), np.int64)
        self._by_filter = col(attrgetter("by_filter"), bool)
        self._stage = np.array([d.stage for d in defects], dtype=object)
        area, width, contrast = col(attrgetter("area")), col(attrgetter("width")), col(attrgetter("contrast"))
        self._detect = (("area", area), ("width", width), ("length", col(attrgetter("length"))))
        blob = col(lambda d: math.nan if d.blob_length is None else d.blob_length)
        # FeatureType → (값, 그 값을 보는 행) — BlobLength 없음 · Contrast 0('안 잼')은 안 본다
        self._values = {FEATURE_AREA: (area, np.ones(n, bool)), FEATURE_WIDTH: (width, np.ones(n, bool)),
                        FEATURE_LENGTH: (blob, col(lambda d: d.blob_length is not None, bool)),
                        FEATURE_CONTRAST: (contrast, contrast != 0)}
        self._own = None            # 자기 분류 묶음을 레시피 값에서 통과하는 행
        self._rows = None           # (wafer, index) → 행
        self._judged: dict = {}     # 이 Zone 의 바꾼 값 → [codes, reasons, 빠진 목록 | None]

    def why(self, overrides: dict | None = None) -> tuple:
        """``(codes, reasons)`` — 행의 code 가 0 이면 남음, k 면 ``reasons[k - 1]`` 때문에 빠짐."""
        return tuple(self._entry(overrides)[:2])

    def dropped(self, overrides: dict | None = None) -> list:
        """빠지는 것 ``[(Defect, 까닭)]`` — ``defects`` 순서.  같은 기준이면 같은 목록을 돌려준다."""
        got = self._entry(overrides)
        if got[2] is None:
            codes, reasons = got[:2]
            hit = np.flatnonzero(codes)
            got[2] = [(self.defects[i], reasons[c - 1]) for i, c in zip(hit.tolist(), codes[hit].tolist())]
        return got[2]

    def rows(self, marks) -> np.ndarray:
        """Defect 들 → 행 번호.  이 목록에 없는 것은 -1."""
        if self._rows is None:
            self._rows = {(d.wafer, d.index): i for i, d in enumerate(self.defects)}

        def row(d):
            i = self._rows.get((d.wafer, d.index), -1)
            return i if i >= 0 and (self.defects[i] is d or self.defects[i] == d) else -1

        return np.fromiter(map(row, marks), np.intp, len(marks))

    def gone(self, marks, rows: np.ndarray, overrides: dict | None = None) -> list:
        """``marks`` 마다 빠지나 — ``rows`` 는 :meth:`rows` 의 결과.  목록에 없는 것은 하나씩 판정한다."""
        out = np.zeros(len(marks), bool)
        found = rows >= 0
        out[found] = self.why(overrides)[0][rows[found]] > 0
        for i in np.flatnonzero(~found).tolist():
            out[i] = not P.is_kept(marks[i], self.zones, overrides)
        return out.tolist()

    def _entry(self, overrides: dict | None) -> list:
        sig = frozenset((k, v) for k, v in (overrides or {}).items() if k[:2] == self.key)
        got = self._judged.get(sig)
        if got is None:
            if len(self._judged) >= _KEEP:
                self._judged.clear()
            with np.errstate(all="ignore"):
                got = self._judged[sig] = [*self._judge(dict(sig)), None]
        return got

    def _judge(self, overrides: dict) -> tuple:
        n, z = len(self.defects), self.zone
        out = np.zeros(n, np.intp)
        reasons: list = []
        if z is None:
            return out, reasons
        if z.bundles:
            if self._own is None:
                self._own = np.zeros(n, bool)
                for cls, filters in z.bundles.items():
                    ok = self._bin == cls
                    for f in filters:
                        if f.feature in self._values:
                            v, seen = self._values[f.feature]
                            ok &= ~seen | RS._mask(f, v, f.low)
                    self._own |= ok
            kept = np.zeros(n, bool)
            mine = np.zeros(n, np.intp)         # 자기 분류 묶음에서 떨어진 까닭
            for cls, filters in z.bundles.items():
                bad = np.zeros(n, np.intp)
                for own in z.bundles:
                    if own != cls and (why := P._ruled_out_by_own(z, own, cls)):
                        reasons.append(why)
                        bad[(self._bin == own) & self._own] = len(reasons)
                for f in filters:
                    if f.feature not in self._values:
                        continue
                    v, seen = self._values[f.feature]
                    low = overrides.get((*self.key, cls, f.feature), f.low)
                    fail = (bad == 0) & seen & ~RS._mask(Filter(f.feature, f.ftype, low, max(low, f.high)), v, low)
                    if fail.any():
                        reasons.append((cls, f.feature))
                        bad[fail] = len(reasons)
                kept |= bad == 0
                sel = self._bin == cls
                mine[sel] = bad[sel]
            applies = self._by_filter & np.isin(self._bin, list(z.bundles))
            out = np.where(applies & ~kept, mine, 0)
        by_stage = ~self._by_filter             # 검출 단계가 잡은 것 — preview._detect_why 와 같은 순서
        for stage in {s for s in self._stage[by_stage].tolist() if s is not None}:
            rows = by_stage & (self._stage == stage)
            ok, lows = {}, {}
            for kind, v in self._detect:
                key = (*self.key, stage, kind)
                low = overrides[key] if key in overrides else z.detect.get((stage, kind))
                if low is not None:
                    lows[kind], ok[kind] = low, (v >= low) | RS._same(v, low)
            if "width" in ok:
                reasons.append((stage, "width"))
                out[rows & ~ok["width"]] = len(reasons)
                rows &= ok["width"]
            seen_kinds = [k for k in ("area", "length") if k in ok]
            if seen_kinds:
                reasons.append((stage, next((k for k in seen_kinds if lows[k] != math.inf), seen_kinds[0])))
                out[rows & ~np.logical_or.reduce([ok[k] for k in seen_kinds])] = len(reasons)
        return out, reasons
