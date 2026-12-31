"""끝낸 검증 다시 열기 — `MainWindow` 의 흐름 조각(믹스인).

결과 화면에 닿으면 실행 상태를 `models/session.py` 의 기록으로 남기고(``finished/``), 설정 화면에 같은
폴더를 넣으면 '마치지 못한 검증' 과 같은 띠로 권한다(현택님 2026-12-31).  [다시 열기] 는 상태를 창에 그대로
끼우고 **보통 실행과 같은 길**(`_finish_session` · `_multi_show_result`)로 결과 화면을 그린다 — 결과를 따로
저장하지 않으므로 검토로 돌아가기 · 매치 없음 검토 · 엑셀 저장이 방금 끝낸 실행과 똑같이 돈다.

  · 담는 것 = 구간 상태(`multi_val_flow._LEG_ATTRS`) + `MatchPage.RUN_ATTRS` + 결과 화면의 이름 · 옵션.
  · 지문(파일 크기 · 고친 때)은 **끝낸 그때 한 번만** 뜬다 — 결과를 고칠 때마다 다시 뜨면 그 사이 바뀐
    사진을 '그대로' 로 만든다.
  · 남기기는 실패해도 검증을 멈추지 않는다 — 로그만 남긴다.
"""

from __future__ import annotations

import logging
import time
from datetime import datetime
from types import SimpleNamespace

from .. import config, i18n
from ..models import session as session_mod
from ..models.lot_info import slot_numbers_of
from ..utils import paths, wakelock
from ..utils.prefs import EngineMode
from ..workers import thumb_plan
from .detached import BgCall, start_detached
from .multi_val_flow import _LEG_ATTRS
from .widgets import sheet_host as sheets

_LOG = logging.getLogger("aoi.ui")

_LIVE_KEEPS: set = set()

_CLOSE_WAIT_MS = 2000            # 닫을 때 남기는 일을 기다리는 만큼 — 서버가 느려도 종료를 붙들지 않는다


def _types() -> dict:
    """기록에 담기는 클래스 — 무거운 화면 모듈은 여기서 불러온다(시작 속도)."""
    from ..coords.models import DefectCoord
    from ..models.result import MatchResult, MissEntry
    from ..models.slot import ImageItem, ScanResult, Slot
    from ..similarity.slot_features import SlotScoreCache
    from .pages.match_page import ReviewContext, Stage2State
    from .pages.select_page import Dropped, Moved
    from .pages.setup_page import SetupInput
    return {c.__name__: c for c in (
        SetupInput, ScanResult, Slot, ImageItem, MatchResult, MissEntry, ReviewContext, Stage2State,
        Moved, Dropped, DefectCoord, config.SimilarityConfig, SlotScoreCache)}


def _keys() -> list:
    from .pages.match_page import MatchPage
    return [*_LEG_ATTRS, "|", *MatchPage.RUN_ATTRS]


def _roots_of(inp) -> list:
    return [inp.ref_root, inp.val_root, *(root for root, _m in (inp.extra_vals or ()))]


class FinishedFlow:
    """`MainWindow` 에 섞는다."""

    _going_to = None                  # `MainWindow` 가 채운다 — 창을 다 만들기 전에 읽혀도 안전하게
    _reopened = False                 # 지금 결과가 다시 연 것인가 — 이어하기 파일을 건드리지 않는다
    _finished_run = None              # 이번 실행의 {"prints", "when"} — 실행마다 새 것
    _keep_call = None                 # 지금 남기는 일꾼
    _keep_next = None                 # 그 뒤에 남길 것(마지막 것만)
    _reopen_call = None               # 지금 여는 일꾼

    def _begin_finished_run(self) -> None:
        self._reopened = False
        self._finished_run = {"prints": None, "when": 0.0}
        if self._result_page is not None:
            self._result_page.mark_changed(False)

    # -- 남기기 ----------------------------------------------------------
    def _keep_finished(self, *, touched: bool = True) -> None:
        """결과 화면에 닿았거나 결과를 고쳤거나(``touched``) 엑셀로 저장했을 때 — 기록을 새로 쓴다."""
        run = self._finished_run
        if run is None or self._input is None or self._is_extract():
            return
        if touched:
            run["when"] = time.time()
        self._result_page.set_kept(False)
        try:
            t0 = time.perf_counter()
            job = self._finished_job(run)
            _LOG.info("끝낸 검증 담기: %.2f초(화면 스레드)", time.perf_counter() - t0)
        except Exception:
            _LOG.warning("끝낸 검증을 남기지 못했습니다 — 다시 열기 띠가 뜨지 않습니다", exc_info=True)
            self._forget_finished()
            return
        self._keep_next = job
        if self._keep_call is None:
            self._start_keep()

    def _finished_reread(self, slots) -> None:
        """[다시 읽기] 로 새로 읽은 웨이퍼 — 고쳐진 정보파일이 '바뀐 폴더' 로 걸리지 않게 그 폴더의 지문만 다시 뜬다."""
        run, sr = self._finished_run, self._scan
        if run is None or run["prints"] is None or sr is None:
            return
        dirs = {str(it.path.parent) for n in slots if n in sr.slots
                for it in (*sr.slots[n].ref_images, *sr.slots[n].val_images)}
        dirs |= {str(d) for n in slots if n in sr.slots for d in (sr.slots[n].ref_dir, sr.slots[n].val_dir) if d}
        run["prints"] = {d: p for d, p in run["prints"].items() if d not in dirs}

    def _forget_finished(self) -> None:
        """이번 결과를 못 남겼다 — 같은 폴더의 **옛 기록**이 이번 것인 양 다시 열리지 않게 지운다."""
        inp = self._legs[0]["input"] if self._multi() and self._legs else self._input
        if inp is not None:
            session_mod.forget_finished(_roots_of(inp))

    def _on_result_saved(self) -> None:
        self._keep_finished(touched=False)

    def _finished_job(self, run: dict) -> SimpleNamespace:
        """지금 상태를 떠서 일꾼이 쓸 것으로 — 여기서 다 떠 두므로 그 뒤 화면이 바뀌어도 상관없다."""
        multi = self._multi()
        if multi:
            results = self._multi_all_results()
            self._save_leg()
            legs = self._legs
        else:
            results = [self._build_final_result()]
            legs = [{"input": self._input, "b_done": False,
                     "state": {a: getattr(self, a, None) for a in _LEG_ATTRS}}]
        dirs: dict = {}
        for leg in legs:
            inp, sr = leg["input"], leg["state"]["_scan"]
            dirs.update({str(inp.ref_root): None, str(inp.val_root): None})
            for s in sr.slots.values():
                dirs.update({str(d): None for d in (s.ref_dir, s.val_dir) if d is not None})
                dirs.update({str(it.path.parent): None for it in (*s.ref_images, *s.val_images)})
        pack = session_mod.Pack(_types())
        state = pack.put({
            "multi": multi, "legs": legs, "leg_idx": self._leg_idx,
            "result_idx": self._multi_result_idx, "session_id": self._session_id,
            "match": self._match_page.run_state(), "result": self._result_page.saved_state(),
            "slot_numbers": [r.slot_numbers for r in results]})
        head = {"when": run["when"], "matches": sum(len(r.matches) for r in results),
                "misses": sum(not u.cannot for r in results for u in r.unmatched_refs),
                "cannot": sum(bool(u.cannot) for r in results for u in r.unmatched_refs)}
        # 여러 장비면 구간의 `_input` 은 추가 검증 폴더를 모른다 — 첫 구간의 것이 넣으신 그대로다.
        return SimpleNamespace(roots=_roots_of(legs[0]["input"]), head=head, pack=pack, state=state,
                               dirs=list(dirs), run=run, keys=_keys())

    def _start_keep(self) -> None:
        job, self._keep_next = self._keep_next, None

        def work() -> SimpleNamespace:
            prints = job.run["prints"] or {}
            missing = [d for d in job.dirs if d not in prints]      # 처음이면 전부, [다시 읽기] 뒤면 그 웨이퍼만
            if missing:
                job.run["prints"] = {**prints, **session_mod.take_prints(missing)}
            session_mod.save_finished(job.roots, job.head, job.pack, job.state, job.run["prints"], job.keys)
            return job

        def keep() -> SimpleNamespace:
            try:
                return work()
            except Exception:                  # 옛 기록이 이번 것인 양 다시 열리지 않게
                session_mod.forget_finished(job.roots)
                raise

        call = self._keep_call = BgCall(keep)
        call.done.connect(self._on_kept)
        start_detached(call, _LIVE_KEEPS)

    def _on_kept(self, _gen: int, job, err: str) -> None:
        if self.sender() is not self._keep_call:
            return
        self._keep_call = None
        if self._keep_next is not None:
            self._start_keep()
            return
        if err:
            _LOG.warning("끝낸 검증을 남기지 못했습니다 — 다시 열기 띠가 뜨지 않습니다: %s", err)
        elif job.run is self._finished_run:
            self._result_page.set_kept(True)
        self._setup_page.refresh_finished()

    def _finish_keeping(self) -> None:
        """창을 닫을 때 — 남기던 것을 잠깐 기다린다.  여는 중이던 것은 버린다."""
        self._reopen_call = None
        for _ in range(2):                 # 도는 것 하나, 그 뒤에 기다리던 것 하나
            call = self._keep_call
            if call is None:
                return
            call.wait(_CLOSE_WAIT_MS)
            self._keep_call = None
            if not call.isFinished() or self._keep_next is None:
                return
            self._start_keep()

    # -- 띠 --------------------------------------------------------------
    def _finished_text(self, roots: list) -> str:
        """설정 화면의 띠에 쓸 글 — 없으면 ``""``.  이 PC 의 파일 하나만 본다(서버를 읽지 않는다)."""
        if self._keep_call is not None or len(roots) < 2:
            return ""                      # 남기는 중 — 끝나면 다시 불린다(옛 기록을 보이지 않게)
        head = session_mod.peek_finished(roots, _types(), _keys())
        if head is None:
            return ""
        text = i18n.KO.REOPEN_BAR_FMT.format(
            when=datetime.fromtimestamp(head["when"]).strftime("%m-%d %H:%M"),
            matches=head["matches"], misses=head["misses"])
        return text + (i18n.KO.REOPEN_BAR_CANNOT_FMT.format(n=head["cannot"]) if head["cannot"] else "")

    # -- 다시 열기 --------------------------------------------------------
    def _reopen_finished(self, roots: list) -> None:
        if self._reopen_call is not None or (
                self._going_to or self._stack.currentWidget()) is not self._setup_page:
            return
        self._loading.show_overlay(i18n.KO.LOAD_REOPEN, cancelable=True)
        self._loading.set_progress(0, 0, i18n.KO.LOAD_REOPEN)
        # 새 실행(`_on_start`)과 같은 비우기 — 옛 실행이 읽어 둔 좌표 · 점수가 남지 않게.
        from .. import coords
        from ..utils import cache, image_io
        cache.reset_mtime_cache()
        coords.clear_caches()
        self._shown_nos = {}
        image_io.clear_tile_cache()
        self._stop_lazy_thumb_pools()
        types, keys = _types(), _keys()

        def work():
            try:
                head, state, prints = session_mod.open_finished(roots, types, keys)
            except session_mod.FinishedError as exc:
                return exc
            for folder, files in prints.items():
                for name, (_size, mtime) in files.items():
                    if not isinstance(mtime, str):
                        cache.remember_mtime(f"{folder}/{name}", mtime)
            # 결과 화면이 바로 쓰는 슬롯 번호를 여기서 읽어 둔다(화면 스레드가 서버를 읽지 않게).  파일은 그대로인데
            # 번호가 다르면 그 사이 서버가 끊긴 것이다 — 번호 빠진 엑셀을 만들지 않게 열지 않는다.
            for leg, was in zip(state["legs"], state["slot_numbers"]):
                sr, kla = leg["state"]["_scan"], leg["state"]["_kla_folders"]
                now = slot_numbers_of(sr, kla)
                gone = {n: s for n, (s, _only) in getattr(sr, "dropped", {}).items() if s is not None}
                slot_numbers_of(SimpleNamespace(slots=gone), kla)       # 뺀 웨이퍼도 결과 줄에 번호를 적는다
                if any(now.get(slot) != no for slot, no in was.items()):
                    coords.clear_caches()
                    return session_mod.FinishedError("unreachable", leg["input"].ref_root)
            return head, state, prints

        call = self._reopen_call = BgCall(work)
        call.done.connect(self._on_reopen_read)
        start_detached(call, _LIVE_KEEPS)

    def _cancel_reopen(self) -> None:
        self._reopen_call = None           # 늦게 온 답은 `_on_reopen_read` 가 버린다
        self._loading.hide_overlay()

    def _on_reopen_read(self, _gen: int, got, err: str) -> None:
        if self.sender() is not self._reopen_call:
            return
        self._reopen_call = None
        self._loading.hide_overlay()
        if err:
            got = session_mod.FinishedError("broken", err)
        if isinstance(got, session_mod.FinishedError):
            sheets.info(self, i18n.KO.REOPEN_FAILED_TITLE, _why(got))
            return
        head, state, prints = got
        self._reopened = True              # ★ 먼저 — 결과 화면이 이어하기 파일을 지우지 않게
        self._apply_finished(state)
        self._finished_run = {"prints": prints, "when": head["when"]}
        self._result_page.set_kept(True)
        _LOG.info("끝낸 검증을 다시 열었습니다: %s", _roots_of(state["legs"][0]["input"]))

    def _apply_finished(self, state: dict) -> None:
        """떠 둔 상태를 창에 끼우고 보통 실행의 길로 결과 화면을 연다."""
        self._finished_run = None          # 끼우는 동안 `_keep_finished` 가 다시 쓰지 않게
        self._drop_match_state()
        self._reset_cross_state()
        self._stage1_a_snapshot = None
        self._kept_export = None
        self._thumbs_handled = True
        self._run_log_written = True       # 사용 통계는 처음 끝냈을 때 적었다
        self._session_id = state["session_id"]
        self._legs = state["legs"] if state["multi"] else []
        self._leg_idx = state["leg_idx"]
        self._leg_detached = False
        for a, v in state["legs"][self._leg_idx]["state"].items():
            setattr(self, a, v)
        self._match_page.restore_run(state["match"])
        template = paths.template_path()
        self._template_used = template if template.exists() else None
        saved = state["result"]
        self._working_xlsx = saved["target"]
        self._title_fields_now = saved["fields"]
        wakelock.acquire()
        self._refresh_rail_criteria()
        if state["multi"]:
            self._multi_show_result(state["result_idx"])
        else:
            self._finish_session()
        self._result_page.restore_saved_state(saved)
        self._warm_reopened_thumbs()

    def _warm_reopened_thumbs(self) -> None:
        """검토 화면이 쓸 사진을 뒤에서 — 썸네일은 하루가 지나면 지워져 다시 만들어야 한다.

        무엇을 만드나는 보통 실행과 같다: 좌표 매칭이면 기준 사진과 후보로 나온 사진만.  유사도 매치는
        화면이 그때그때 만든다(전부 만들면 수천 장이다)."""
        from ..utils import image_io
        self._sizing_tier = config.pick_tier(0, speed_mode=True)
        image_io.set_active_tier(self._sizing_tier)
        self._lazy_val_thumbs = EngineMode.is_coordinate(self._input.engine_mode)
        if not self._lazy_val_thumbs:
            return
        items: dict = {}
        for leg in (self._legs or [{"state": {"_scan": self._scan}}]):
            sr, lc = leg["state"]["_scan"], leg["state"].get("_leg_ctx")
            fast = (lc.ctx if lc else self._match_page.review_context()).fast_results
            names = sr.common_slot_names
            items.update(dict.fromkeys(thumb_plan.startup_items(sr.slots, names, lazy_val=True)))
            for n in names:
                pool = (*sr.slots[n].ref_images, *sr.slots[n].val_images)
                items.update(dict.fromkeys(thumb_plan.candidate_items(fast, n, pool)))
        self._cand_pool = None
        self._on_coord_candidates("", list(items))


def _why(exc) -> str:
    """열지 않는 까닭 — 사람이 읽는 두어 줄."""
    KO = i18n.KO
    if exc.why == "unreachable":
        return KO.REOPEN_UNREACHABLE_FMT.format(path=exc.detail)
    if exc.why != "changed":
        return KO.REOPEN_BROKEN
    counts = [fmt.format(n=len(names)) for fmt, names in zip(
        (KO.REOPEN_GONE_FMT, KO.REOPEN_CHANGED_FMT, KO.REOPEN_ADDED_FMT), exc.detail) if names]
    first = next(names for names in exc.detail if names)[0]
    return KO.REOPEN_FILES_FMT.format(counts=" · ".join(counts), name=first)
