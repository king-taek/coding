"""자동 저장 — 매칭 하나에 한 번만, 파일 바이트는 그대로(최적화 검토 A1).

예전엔 [확정] 한 번에 `match_confirmed`(→ 저장)와 곧이은 `skipped_changed`(→ 또 저장)가 같은 내용을
두 번 썼고, 저장마다 `asdict` 가 결정 수천 건을 통째로 깊은 복사했다."""
from __future__ import annotations

import json
from dataclasses import asdict
from pathlib import Path

import pytest

from aoi_verification.app.models import session as session_mod


def test_to_dict_writes_the_same_bytes_as_asdict():
    st = session_mod.SessionState(
        mode="single", ref_root="/r", val_root="/v", ref_machine="1호기", val_machine="2호기",
        threshold=0.55, session_id="s", stage="stage2",
        decisions={f"S/{i}": "verify" for i in range(50)},
        matches=[{"slot": "S", "ref_path": f"/r/{i}.jpg", "val_path": f"/v/{i}.jpg",
                  "score": i / 7} for i in range(50)],
        skipped=["S/a"], no_match=["S/b"], phase_a_matched_val_keys=["x"],
        phase_a_matches=[{"slot": "S", "ref_path": "/r/a", "val_path": "/v/a", "score": 0.5}])
    dump = lambda d: json.dumps(d, ensure_ascii=False, indent=2)  # noqa: E731
    assert dump(st.to_dict()) == dump(asdict(st))


def _page(monkeypatch):
    pytest.importorskip("PyQt6.QtWidgets")
    from aoi_verification.app.models.slot import ImageItem
    from aoi_verification.app.ui.pages.match_page import MatchPage
    from aoi_verification.app.ui.widgets.thumb_grid import ThumbEntry
    page = MatchPage()
    monkeypatch.setattr(page, "_start_precompute", lambda: None)
    monkeypatch.setattr(page, "_advance", lambda: None)
    monkeypatch.setattr(page, "isVisible", lambda: True)     # 되돌리기는 화면이 보일 때만
    ref = ImageItem(slot="S", path=Path("/r/a.jpg"), side="ref")
    val = ImageItem(slot="S", path=Path("/v/a.jpg"), side="val")
    page.load_state(queue=[ref], val_pool_by_slot={"S": [val]}, threshold=0.5, auto_mode=False)
    page._current = ref
    counts = {"confirmed": 0, "undone": 0, "skipped": 0}
    page.match_confirmed.connect(lambda m: counts.__setitem__("confirmed", counts["confirmed"] + 1))
    page.match_undone.connect(lambda m: counts.__setitem__("undone", counts["undone"] + 1))
    page.skipped_changed.connect(lambda: counts.__setitem__("skipped", counts["skipped"] + 1))
    return page, ThumbEntry(item=val, extra={"score": 0.9}), counts


def test_confirm_and_undo_each_trigger_one_save(styled_qapp, monkeypatch):
    page, entry, counts = _page(monkeypatch)
    try:
        page._on_pick(entry)
        assert counts == {"confirmed": 1, "undone": 0, "skipped": 0}   # 저장 신호 하나
        page._undo_match()
        assert counts == {"confirmed": 1, "undone": 1, "skipped": 0}
    finally:
        page.deleteLater()
