"""결과 화면의 '비교 못 함' — [다시 읽기] 흐름.  `MainWindow` 에 섞는다(`multi_val_flow` 와 같은 방식).

그 웨이퍼들의 좌표만 다시 읽고 그 웨이퍼의 짝 없는 사진만 다시 매칭한다.  이미 정하신 짝은 건드리지 않는다.
새로 나온 짝은 매칭 때와 같이 **검토 화면에서 확인한 뒤** 결과에 더한다 — 그 짝들만 보인다."""

from __future__ import annotations

import logging
from dataclasses import replace
from pathlib import Path

from .. import i18n
from ..coords import number_risk
from ..models import cross_check
from ..models.result import MatchResult, cannot_lines
from ..models.slot import ImageItem
from .detached import start_detached
from .widgets import sheet_host as sheets

_LOG = logging.getLogger("aoi.ui")
_LIVE: set = set()              # 도는 다시 읽기 — 창이 먼저 사라져도 QThread 가 끝날 때까지 산다


class RereadFlow:
    _reread = None              # 도는 `RereadWorker` — 늦게 온 옛 결과를 가른다
    _reread_todo: list = []     # 검토를 기다리는 새 짝 [(방향, 짝들, Part)]

    # -- 까닭 --------------------------------------------------------------
    def _cannot_of(self, side: str) -> tuple:
        """그 방향 매칭이 남긴 ``(견줄 수 없던 사진 → 까닭, 슬롯 → 자리 모르는 상대 사진 수)`` — 고칠 수 있는 원본."""
        if side == "ref" and self._ctx_a is not None:
            return self._ctx_a[3] if len(self._ctx_a) > 3 else ({}, {})
        if side == "val" and self._cross_stage != "B":
            return {}, {}
        ctx = self._review_ctx()
        return getattr(ctx, "cannot", None) or {}, getattr(ctx, "pool_unknown", None) or {}

    def _mark_cannot(self, unmatched: list) -> tuple:
        """짝 없는 사진에 까닭을 적는다 → ``(새 목록, FinalResult.pool_unknown)``."""
        by_side = {s: self._cannot_of(s) for s in {u.side for u in unmatched}}
        out = [replace(u, cannot=by_side[u.side][0].get((u.slot, Path(u.path)), "")) for u in unmatched]
        left = {(u.side, u.slot) for u in out if not u.cannot}
        return out, {(s, slot): n for s, (_c, unknown) in by_side.items() for slot, n in unknown.items()
                     if (s, slot) in left}

    # -- [다시 읽기] --------------------------------------------------------
    def _on_reread_requested(self) -> None:
        if self._reread is not None or self._scan is None or self._input is None:
            return
        from ..workers.coord_reread import RereadWorker
        result = self._build_final_result()
        jobs = []
        for side, pool in (("ref", "val_images"), ("val", "ref_images")):
            want: dict = {}
            for u in result.unmatched_refs:
                if u.side == side and u.slot in self._scan.slots \
                        and (u.cannot or (side, u.slot) in result.pool_unknown):
                    want.setdefault(u.slot, []).append(ImageItem(u.slot, Path(u.path), side))
            if want:
                jobs.append((side, [(s, want[s], list(getattr(self._scan.slots[s], pool)))
                                    for s in sorted(want)]))
        if not jobs:
            return
        self._kept_export = self._result_page.export_state()      # 고르신 저장 이름은 그대로
        self._loading.show_overlay(i18n.KO.LOAD_REREAD, cancelable=True)
        self._loading.set_progress(0, 0, i18n.KO.LOAD_REREAD)      # busy — 0 에 멈추지 않는다
        w = RereadWorker(jobs, self._make_sim_cfg(), self._reread_offset_of(),
                         self._multi_slot_numbers if self._multi() else self._slot_numbers)
        w.progress.connect(self._on_reread_progress)
        w.done.connect(self._on_reread_done)
        self._reread = w
        start_detached(w, _LIVE)

    def _reread_offset_of(self):
        """KLA ↔ Camtek 보정값을 이번에 정할 함수(``(보정값, 정하지 못했나)``) — **좌표로 맞은 짝이 하나도 없을 때만**.

        KLA 쪽을 통째로 못 읽은 실행은 보정값도 못 정했다.  좌표로 맞은 짝이 이미 있으면 그때의 보정(없음 포함)을
        그대로 쓴다 — 웨이퍼마다 다른 보정이 섞이지 않게."""
        ctx = self._review_ctx()
        fast, classical = ((self._ctx_a[0], self._ctx_a[1]) if self._ctx_a is not None
                           else (ctx.fast_results, ctx.coord_classical_refs))
        if self._coord_offset is not None or any(v for k, v in fast.items() if k not in classical):
            return None
        sr, dirs = self._scan, self._notch_dirs
        groups = [(list(sr.slots[n].ref_images), list(sr.slots[n].val_images)) for n in sr.common_slot_names]

        def offset():
            from ..coords import calibration as cal
            from .main_window import _CalibPrepWorker
            side = self._kla_camtek_side()
            if side is None:
                return None, False
            got: list = []
            prep = _CalibPrepWorker(groups, side, None, dirs)
            prep.ready.connect(lambda r: got.append(r))
            prep._prepare()                     # 이미 일꾼 스레드다 — 같은 계산을 그 자리에서([중지] 도 이 일꾼의 것)
            auto = got[0][1] if got else None
            return (auto.offset, False) if cal.is_confident(auto) else (None, True)
        return offset

    def _on_reread_progress(self, done: int, total: int) -> None:
        if self.sender() is self._reread:
            self._loading.set_progress(done, total, i18n.KO.LOAD_REREAD)

    def _cancel_reread(self) -> None:
        """[중지] — 결과는 누르기 전 그대로다(늦게 온 답은 버린다)."""
        w, self._reread = self._reread, None
        self._kept_export = None
        w.stop()
        self._loading.hide_overlay()

    def _on_reread_done(self, out) -> None:
        if self.sender() is not self._reread:
            return
        self._reread = None
        self._loading.hide_overlay()
        if self._scan is None or self._input is None:
            return
        if not out.parts:
            self._kept_export = None
            sheets.warn(self, i18n.KO.BTN_REREAD, out.error)
            return
        if out.undecided:
            self._warn_calibration_undecided(i18n.KO.COORD_CAL_UNDECIDED_NO_CAND)
        if out.offset:
            self._coord_offset = out.offset
            _LOG.info("다시 읽기: 좌표 보정 적용(KLA→Camtek, 매칭 전용) dx=%.1f dy=%.1f µm", *out.offset)
        todo, taken = [], set()
        for side, part in out.parts.items():
            self._absorb_reread(side, part)
            new = []
            for (slot, path), cands in part.results.items():
                if cands and path not in taken:          # 1차에서 방금 짝지은 검증 사진은 2차에서 또 잇지 않는다
                    best = max(cands, key=lambda c: c[1])
                    new.append(MatchResult(slot=slot, ref_path=path, val_path=best[0], score=float(best[1])))
            if new:
                taken |= {m.val_path for m in new}
                todo.append((side, new, part))
        self._result_page.mark_changed()
        self._finished_reread({s for part in out.parts.values() for s in part.slots})
        self._keep_finished()
        self._reread_todo = todo
        if todo:
            self._review_reread()
            return
        self._show_result_again()
        left = cannot_lines(self._build_final_result())
        sheets.info(self, i18n.KO.BTN_REREAD, "\n".join([i18n.KO.REREAD_NONE, *left]))

    def _absorb_reread(self, side: str, part) -> None:
        """다시 읽은 답을 그 방향의 매칭 결과에 덮어쓴다 — 결과 · 검토 화면이 같은 것을 다시 읽어도 새 값이 나오게."""
        ctx = self._review_ctx()
        first = side == "ref" and self._ctx_a is not None
        fast, coords = ((self._ctx_a[0], self._ctx_a[2]) if first
                        else (ctx.fast_results, getattr(ctx, "match_coords", {})))
        fast.update(part.results)
        coords.update(part.match_coords)
        cannot, unknown = self._cannot_of(side)
        for key, cands in part.results.items():
            if not cands:                   # 새 짝이 나온 사진은 검토하실 때까지 까닭을 둔다 — 검토하다 나가도 '비교 못 함'
                cannot.pop(key, None)
        cannot.update(part.cannot)
        for slot in part.slots:
            unknown.pop(slot, None)
        unknown.update(part.pool_unknown)
        # 번호가 틀렸을 수 있는 웨이퍼 — 검토로 돌아가도 큰 경고가 뜨게.
        leg = self._leg_ctx
        if leg is None:
            self._match_page.add_number_risk(part.number_risk)
            return
        leg.ctx = replace(leg.ctx, number_risk=number_risk.merge(leg.ctx.number_risk, part.number_risk))
        if leg.candidates_by_ref is not None and not first:
            leg.candidates_by_ref.update(self._reread_candidates(side, part))

    def _reread_candidates(self, side: str, part) -> dict:
        """검토 화면의 후보 줄 ``{(슬롯, 파일명): [(사진, 점수)]}``."""
        pool = "val_images" if side == "ref" else "ref_images"
        items = {it.path: it for s in part.slots for it in getattr(self._scan.slots[s], pool)}
        return {(slot, path.name): [(items[p], float(sc)) for p, sc in cands if p in items]
                for (slot, path), cands in part.results.items() if cands}

    # -- 새 짝만 검토 --------------------------------------------------------
    def _review_reread(self) -> None:
        side, new, part = self._reread_todo[0]
        ctx = self._review_ctx()
        pool = "val_images" if side == "ref" else "ref_images"
        page = self._match_review_page
        page.set_reverse(side == "val", cross=bool(self._cross_stage))
        page.load_state(
            new, score_cache=ctx.score_cache,
            val_pool={s: list(getattr(self._scan.slots[s], pool)) for s in part.slots},
            review_scores=ctx.review_scores,
            candidates_by_ref=self._reread_candidates(side, part),
            coord_mode=ctx.coord_mode, tolerance=ctx.tolerance, coord_failed_count=0,
            number_risk=part.number_risk, match_coords=part.match_coords, slot_numbers=self._slot_numbers())
        self._show_page(page)

    def _reread_reviewed(self, kept: list) -> None:
        """새 짝 검토가 끝났다 — 남기신 짝만 결과에 더한다('매치 없음' 으로 바꾸신 것은 짝 없는 사진 그대로)."""
        side, _new, part = self._reread_todo.pop(0)
        cannot, _unknown = self._cannot_of(side)
        for key in part.results:
            cannot.pop(key, None)
        new = [cross_check.swap(m) for m in kept] if side == "val" else list(kept)
        before = self._build_final_result()
        matches = before.matches + new
        got = {"ref": {Path(m.ref_path) for m in matches}, "val": {Path(m.val_path) for m in matches}}
        self._on_result_edited(matches, [u for u in before.unmatched_refs
                                         if Path(u.path) not in got[u.side]])
        if self._reread_todo:
            self._review_reread()
        else:
            self._show_result_again()

    def _show_result_again(self) -> None:
        if self._multi():
            self._multi_show_result(self._leg_idx)
        else:
            self._show_final_result(self._build_final_result())
