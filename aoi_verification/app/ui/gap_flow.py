"""덜 복사된 웨이퍼 — 선별 화면 위 한 줄과 그 버튼의 흐름.  `MainWindow` 에 섞는다(`multi_val_flow` 와 같은 방식).

세는 규칙은 `workers/wafer_gaps.py`, 줄은 `ui/widgets/gap_bar.py`.  여기서는 때를 맞춘다:

· 폴더를 보는 일은 모두 일꾼에서.  늦게 온 답은 그 사이 선별이 끝났거나 웨이퍼를 뺐거나 새로 시작했으면 버린다.
· [다시 확인] 은 새로 온 사진만 **더한다** — 이미 정하신 것 · 뺀 웨이퍼는 건드리지 않는다.  썸네일이 만들어진 뒤에
  더하므로 가운데 사진이 서버를 기다리지 않는다.
· 이름으로 짝지을 수 없는 새 폴더(KLA)와 좌표로 찾기는 더하지 않고 [처음부터 다시 읽기] 를 준다."""

from __future__ import annotations

import logging
from dataclasses import replace
from pathlib import Path

from PyQt6.QtWidgets import QMessageBox

from .. import i18n
from ..coords import kla_info
from ..models.lot_info import wafer_name
from ..models.slot import LOT_SEP, ImageItem, Slot, lot_of, slot_label
from ..workers import wafer_gaps as wg
from . import deferred
from .detached import BgCall, start_detached
from .saved_file import open_path
from .widgets import sheet_host as sheets
from .widgets.gap_bar import gap_words

_LOG = logging.getLogger("aoi.ui")
_LIVE: set = set()                 # 도는 확인 — 창이 먼저 사라져도 끝날 때까지 산다


class GapFlow:
    _gaps: list = []
    _gap_known: dict = {}          # {윗 폴더 → 아는 폴더 이름들} — 새 폴더를 알아보는 데 쓴다
    _gap_restart = False
    _gap_call = None               # 도는 확인(`BgCall`) — 늦게 온 답을 가른다
    _gap_adding = False            # 그것이 [다시 확인] 인가 — 선별에 사진을 더하는 것은 이것뿐이다
    _gap_pool = None               # 새로 온 기준 사진의 썸네일
    _gap_empty_ids: dict = {}      # 그중 KLA 폴더 → WaferID — 사진이 오면 처음 읽을 때처럼 slot명으로 쓴다
    _gap_empty_names: dict = {}    # 그 폴더 → (폴더 이름, WaferID, 번호) — 확인하는 일꾼이 읽어 온다
    _gap_empty: dict = {}          # 추출에서 사진이 없어 빠진 폴더 {이름 → 폴더}

    # -- 무엇을 볼까 --------------------------------------------------------
    def _gap_looks(self) -> list:
        sr, inp = self._scan, self._input
        if self._is_extract():
            query = self._coord_query() is not None         # 거른 뒤라 앱의 목록과 견줄 수 없다
            out = [wg.Look(n, "ref", n, s.ref_dir, None,
                           None if query else tuple(it.path for it in s.ref_images))
                   for n, s in sorted(sr.slots.items()) if s.ref_dir]
            return out + [wg.Look(n, "ref", n, d, None, None if query else ())
                          for n, d in sorted(self._gap_empty.items()) if n not in sr.dropped and n not in sr.slots]
        out = []
        for n, s in sorted(sr.slots.items()):
            for side, folder, mine, other, root in (
                    ("ref", s.ref_dir, s.ref_images, s.val_images, inp.ref_root),
                    ("val", s.val_dir, s.val_images, s.ref_images, inp.val_root)):
                if folder is None and n not in sr.ref_only and n not in sr.val_only:
                    continue
                meta = (getattr(self, "_slot_meta_ref", None) or {}).get(n) \
                    or (getattr(self, "_slot_meta_val", None) or {}).get(n) or {}
                out.append(wg.Look(n, side, meta.get("slot") or n, folder, Path(root),
                                   tuple(it.path for it in mine), partner=bool(other)))
        # 다음 검증 장비는 아직 스캔 전이다 — 기준과 이름이 같은 폴더만 미리 본다.
        for k, leg in enumerate(self._legs[1:], 1):
            out += [wg.Look(s.ref_dir.name, f"+{k}", n, None, Path(leg["input"].val_root))
                    for n, s in sorted(sr.slots.items()) if s.ref_dir and s.ref_images]
        return out

    def _gap_sides(self) -> dict:
        if self._is_extract():
            return {}
        names = dict(i18n.KO.KLA_FOUND_SIDE)
        if self._multi():
            names["val"] = self._legs[0]["input"].val_machine
            names.update({f"+{k}": leg["input"].val_machine for k, leg in enumerate(self._legs[1:], 1)})
        return names

    # -- 처음 확인 ----------------------------------------------------------
    def _start_gap_check(self) -> None:
        """선별 화면에 들어갈 때 한 번 — 끝나면 줄이 나타난다(온전하면 아무 일도 없다)."""
        self._reset_gaps()
        if self._scan is None:
            return
        known: dict = {}
        if not self._is_extract():
            part = getattr(self._input, "selected_slots", None) is not None    # 고른 것만 스캔했다 — 나머지를 모른다
            for root, attr in ((self._input.ref_root, "ref_dir"), (self._input.val_root, "val_dir")):
                known[Path(root)] = None if part else frozenset(
                    d.name for s in self._scan.slots.values() if (d := getattr(s, attr)) is not None)
        self._gap_known = known
        self._gap_restart = self._coord_query() is not None
        self._run_gap_survey(False)
        self._show_gaps()                   # 선별로 돌아온 때 — 이미 뺀 웨이퍼는 바로 보인다

    def _reset_gaps(self) -> None:
        self._gaps = []
        self._cancel_gap_recheck()
        self._gap_call = None
        self._gaps, self._gap_known, self._gap_restart = [], {}, False
        self._select_page.gap_bar.show_state((), (), side_names={})

    def _run_gap_survey(self, gather: bool) -> None:
        looks, known = self._gap_looks(), dict(self._gap_known)
        if gather:                          # 다시 확인은 말한 것만 다시 본다
            said = {(g.look.slot, g.look.side) for g in self._gaps}
            looks = [k for k in looks if (k.slot, k.side) in said]
        empty = dict(self._gap_empty)
        # 다시 읽는 동안에도 아는 이름을 쓴다.
        names = {n: v for n, v in self._gap_empty_names.items() if n in empty}
        ids = {n: v for n, v in self._gap_empty_ids.items() if n in empty}
        self._gap_empty_names, self._gap_empty_ids = names, ids

        def work():
            for n, d in empty.items():
                lot = lot_of(n)
                head = f"{lot}{LOT_SEP}" if lot else ""
                shown, no = wafer_name(d)
                names[n] = (n, head + shown, no)
                wid = kla_info.read_wafer_id(d)
                if wid:
                    ids[n] = head + wid
            return wg.survey(looks, known, gather=gather)
        w = BgCall(work, gen=int(gather))
        w.done.connect(self._on_gap_survey)
        self._gap_call, self._gap_adding = w, gather
        start_detached(w, _LIVE)

    def _on_gap_survey(self, gather: int, res, _err: str = "") -> None:
        if self.sender() is not self._gap_call:
            return                          # 그 사이 새로 시작했거나 · 웨이퍼를 뺐거나 · 선별이 끝났다
        self._gap_call, self._gap_adding = None, False
        if res is None or self._scan is None:
            self._show_gaps()
            return
        if not gather:
            self._gaps, self._gap_known = res.gaps, res.known
            self._gap_restart = self._gap_restart or res.strangers
            self._show_gaps()
            return
        # 새로 선별에 들어올 기준 사진 — 새로 온 것, 그리고 짝 폴더가 이제야 온 웨이퍼의 기준 사진 전부.
        fresh: list = []
        for look, _folder, paths in res.added:
            slot = self._scan.slots.get(look.slot)
            if look.side == "ref":
                fresh += [ImageItem(look.slot, p, "ref") for p in paths]
            elif slot is not None and not slot.val_images:
                fresh += slot.ref_images
        if not fresh:
            self._apply_gap_recheck(res)
            return
        pool = self._gap_pool = self._new_thumb_pool(low_priority=True)
        pool.enqueue(fresh)
        # finished 콜백 안에서 화면을 바꾸지 않는다(`_on_thumbs_ready` 와 같은 이유).
        pool.signals.finished.connect(lambda: deferred.call_later(self, 0, lambda: self._on_gap_thumbs(pool, res)))
        pool.start()

    def _on_gap_thumbs(self, pool, res) -> None:
        if pool is self._gap_pool:
            self._gap_pool = None
            self._apply_gap_recheck(res)

    def _apply_gap_recheck(self, res) -> None:
        """새로 온 사진을 짝과 선별에 더한다 — 이미 정하신 것은 그대로."""
        sr, one_side = self._scan, self._is_extract()
        photos, count = [], 0
        if one_side:
            self._name_new_kla(res)
        for look, folder, paths in res.added:
            slot = sr.slots.setdefault(look.slot, Slot(look.slot))
            paired = slot.has_both
            images = getattr(slot, f"{look.side}_images")
            have = {it.path for it in images}
            new = [ImageItem(look.slot, p, look.side) for p in paths if p not in have]
            setattr(slot, f"{look.side}_images", sorted(images + new, key=lambda it: it.filename.lower()))
            setattr(slot, f"{look.side}_dir", folder)
            count += len(new)
            if one_side:
                photos += new
            elif slot.has_both:
                for only in (sr.ref_only, sr.val_only):
                    if look.slot in only:
                        only.remove(look.slot)
                photos += (new if look.side == "ref" else []) if paired else slot.ref_images
        self._gaps = res.gaps
        self._gap_restart = self._gap_restart or res.strangers
        if res.added:
            self._finished_reread({look.slot for look, _f, _p in res.added})   # 더한 사진이 '바뀐 폴더' 로 걸리지 않게
            self._select_page.set_slot_numbers(self._slot_numbers())
            self._select_page.add_photos(photos)
        self._show_gaps()
        self._status_bar.showMessage(i18n.KO.GAP_ADDED_FMT.format(n=f"{count:,}") if count
                                     else i18n.KO.GAP_NOTHING_NEW, 6000)

    def _name_new_kla(self, res) -> None:
        """사진이 없어 빠졌던 KLA 폴더에 사진이 왔다 — slot명을 WaferID 로(`rename_slots_by_wafer_id` 와 같은 규칙:
        그 이름이 이미 있으면 바꾸지 않는다)."""
        new: dict = {}
        for look, _f, _p in res.added:
            name = self._gap_empty_ids.get(look.slot)
            taken = (*self._scan.slots, *self._scan.dropped, *new.values())     # 뺀 웨이퍼도 — [다시 넣기] 가 그 이름을 되살린다
            if name and look.slot not in taken and name not in taken:
                new[look.slot] = name

        def fix(look):
            name = new.get(look.slot)
            return replace(look, slot=name, label=name) if name else look
        res.added = [(fix(look), f, p) for look, f, p in res.added]
        res.gaps = [replace(g, look=fix(g.look)) for g in res.gaps]
        for old, name in new.items():
            self._gap_empty.pop(old, None)
            self._kla_folders[name] = slot_label(old)

    def _on_gap_recheck(self) -> None:
        if self._gap_call is None and self._gap_pool is None and self._scan is not None:
            self._run_gap_survey(True)
            self._show_gaps()

    def _cancel_gap_recheck(self) -> None:
        """도는 [다시 확인] 을 버린다 — 새로 시작 · 웨이퍼 빼기 · 선별 끝에서.  들어올 때의 첫 확인은 줄만 고치므로 둔다."""
        pool, self._gap_pool = self._gap_pool, None
        if pool is not None:
            pool.stop()
        if self._gap_adding:
            self._gap_call, self._gap_adding = None, False
        elif pool is None:
            return
        self._show_gaps()                   # '확인 중' 으로 꺼 둔 버튼을 되살린다

    # -- 줄 ----------------------------------------------------------------
    @staticmethod
    def _gap_wafer(gap) -> str:
        """빼기에 쓰는 웨이퍼 이름 — 다음 검증 장비의 것은 폴더 이름으로 찾으므로 ``label`` 이 우리 이름이다."""
        return gap.look.label if gap.look.side.startswith("+") else gap.look.slot

    def _seen_gaps(self) -> list:
        dropped = self._scan.dropped if self._scan is not None else {}
        return [g for g in self._gaps if self._gap_wafer(g) not in dropped]

    def _gap_titles(self) -> dict:
        return self._wafer_names(self._gap_empty_names)

    def _show_gaps(self) -> None:
        if self._cross_stage == "B":        # 2차 선별 화면에는 이 줄이 없다
            return
        names = self._gap_titles()

        def shown(n):
            return names.get(n, n)
        dropped = [shown(n) for n in sorted(self._scan.dropped)] if self._scan is not None else []
        busy = self._gap_pool is not None or self._gap_adding
        gaps = [replace(g, look=replace(g.look, label=shown(self._gap_wafer(g)))) for g in self._seen_gaps()]
        self._select_page.gap_bar.show_state(gaps, dropped, side_names=self._gap_sides(),
                                             restart=self._gap_restart, busy=busy)

    # -- 버튼 --------------------------------------------------------------
    def _pick_wafers(self, names: list, title: str, *, all_on: bool = False) -> list:
        """하나면 그것, 여럿이면 고르시게 한다(취소면 빈 목록).  ``all_on`` 이면 모두 골라진 채 연다."""
        if len(names) < 2:
            return names
        from .widgets.slot_select_dialog import SlotSelectDialog
        words: dict = {}
        for g in self._seen_gaps():             # 한 웨이퍼가 양쪽 다 모자랄 수 있다
            # 이름은 타일에 이미 있다 — 까닭만 적어야 한 줄에 들어간다.
            words.setdefault(self._gap_wafer(g), []).append(replace(g, look=replace(g.look, label="")))
        words = {n: "\n".join(" ".join(w.split()) for w in gap_words(gs, self._gap_sides())) for n, gs in words.items()}
        dlg = SlotSelectDialog(names, preselected=names if all_on else (), title=title, parent=self,
                               notes={n: words.get(n, "") for n in names},
                               titles=self._gap_titles())
        sheets.run(dlg)
        return sorted(dlg.selected) if dlg.accepted_ok else []

    def _on_gap_drop(self) -> None:
        names = self._pick_wafers(sorted({self._gap_wafer(g) for g in self._seen_gaps()}), i18n.KO.BTN_GAP_DROP_SOME)
        if not names or self._scan is None:
            return
        self._cancel_gap_recheck()
        self._select_page.drop_slots(names)
        for n in names:
            self._scan.drop(n)
        self._show_gaps()

    def _on_gap_undrop(self) -> None:
        names = self._pick_wafers(sorted(self._scan.dropped), i18n.KO.BTN_GAP_UNDROP, all_on=True)
        if not names or self._scan is None:
            return
        self._cancel_gap_recheck()
        for n in names:
            self._scan.undrop(n)
        self._select_page.undrop_slots(names)
        self._show_gaps()
        self._run_gap_survey(False)         # 빼 둔 동안은 보지 않았다 — 덜 온 웨이퍼면 다시 말한다

    def _on_gap_open(self, folder) -> None:
        open_path(folder)

    def _on_gap_restart(self) -> None:
        """[처음부터 다시 읽기] — 정하신 것이 지워지므로 한 번 묻는다.  검증으로 고른 사진은 기록해 두어 다시 쓸 수 있다."""
        st, inp = self._select_page.get_state(), self._input
        if st is None or inp is None:
            return
        picked = sum(len(v) for v in st.targets.values())
        n = picked + sum(len(v) for v in st.excluded.values())
        if n:
            body = i18n.KO.GAP_RESTART_CONFIRM_FMT.format(n=f"{n:,}")
            if picked and not self._is_extract():
                body += "\n" + i18n.KO.GAP_RESTART_KEEP_FMT.format(n=f"{picked:,}")
            if sheets.ask(self, i18n.KO.BTN_GAP_RESTART, body,
                          QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                          QMessageBox.StandardButton.No,
                          labels={QMessageBox.StandardButton.Yes: i18n.KO.BTN_GAP_RESTART,
                                  QMessageBox.StandardButton.No: i18n.KO.BTN_CANCEL},
                          ) != QMessageBox.StandardButton.Yes:
                return
        if not self._is_extract():
            self._save_ref_selection(st.targets)
        self._reset_gaps()
        self._on_start(inp)

    # -- 다음 검증 장비 --------------------------------------------------------
    def _drop_in_this_leg(self, sr) -> None:
        """첫 구간에서 뺀 웨이퍼는 다음 검증 장비에서도 뺀다 — 이름은 구간마다 다를 수 있어 기준 폴더로 찾는다."""
        if not self._multi() or self._leg_idx == 0:
            return
        first = ((self._legs[0]["state"] or {}).get("_scan"))
        gone = {slot.ref_dir for slot, _only in getattr(first, "dropped", {}).values() if slot is not None}
        for n in [n for n, s in sr.slots.items() if s.ref_dir is not None and s.ref_dir in gone]:
            sr.drop(n)
