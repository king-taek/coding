"""목록 썸네일 일꾼의 경합 — 화면을 다시 그리는 사이 건너뛴 사진은 다시 맡긴다(C6, 2026-12-05).

일꾼은 '아직 이 화면에 필요한가'(``_wanted``)를 보고 아니면 건너뛴다.  그런데 그 순간 화면이 막 다시 그려져
``_wanted`` 가 비어 있고, 새 그리기가 같은 사진을 다시 원하면(아직 '맡긴 중'(``_pending``)이라 새로 맡기지 않는다)
아무도 그 사진을 만들지 않아 칸이 회색 자리표시로 남았다.  Zone 은 고쳐져 있었고 Overkill 튜닝에는 없었다 —
두 화면이 같은 규칙을 지키는지 여기서 함께 본다.
"""
from __future__ import annotations

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest

pytest.importorskip("PyQt6.QtWidgets")


def _dialogs():
    from aoi_verification.app.ui.widgets import threshold_preview_dialog as T
    from aoi_verification.app.ui.widgets import zone_origin_dialog as Z
    return [("overkill", T.ThresholdPreviewDialog), ("zone", Z.ZoneOriginDialog)]


@pytest.mark.parametrize("name", ["overkill", "zone"])
def test_thumb_skipped_while_screen_redraws_is_requeued(styled_qapp, tmp_path, monkeypatch, name):
    cls = dict(_dialogs())[name]
    dlg = cls()
    try:
        submits = []
        monkeypatch.setattr(dlg._thumb_pool, "submit", lambda fn, *a: submits.append(a))
        photo, size = tmp_path / "a.c.jpeg", 118
        key = (str(photo), size, "thumb")
        dlg._want(photo, size, "thumb")
        assert len(submits) == 1 and key in dlg._pending

        class _Gap(set):
            """일꾼이 '아직 필요한가' 를 보는 순간 — 화면이 막 다시 그려져 비었고, 새 그리기가 같은 사진을 다시
            원한다(그때는 '맡긴 중' 이라 새로 맡기지 않았다)."""
            def __contains__(self, k):
                dlg._wanted = {key}
                return False
        dlg._wanted = _Gap()
        dlg._thumb_job(photo, size, "thumb")
        assert len(submits) == 2, "건너뛴 사진을 다시 맡기지 않아 칸이 자리표시로 남는다"
        assert key in dlg._pending
    finally:
        dlg.deleteLater()


@pytest.mark.parametrize("name", ["overkill", "zone"])
def test_thumb_no_longer_wanted_is_not_requeued(styled_qapp, tmp_path, monkeypatch, name):
    """정말 화면에서 빠진 사진은 다시 맡기지 않는다(스크롤로 지나간 사진을 끝없이 만들지 않게)."""
    cls = dict(_dialogs())[name]
    dlg = cls()
    try:
        submits = []
        monkeypatch.setattr(dlg._thumb_pool, "submit", lambda fn, *a: submits.append(a))
        photo, size = tmp_path / "a.c.jpeg", 118
        dlg._want(photo, size, "thumb")
        dlg._wanted = set()
        dlg._thumb_job(photo, size, "thumb")
        assert len(submits) == 1 and (str(photo), size, "thumb") not in dlg._pending
    finally:
        dlg.deleteLater()


@pytest.mark.parametrize("name", ["overkill", "zone"])
def test_broken_photo_is_not_requeued_forever(styled_qapp, tmp_path, monkeypatch, name):
    """못 읽는 사진은 자리표시로 남는다 — 다시 맡기는 것은 '건너뛴' 경우뿐이다."""
    cls = dict(_dialogs())[name]
    dlg = cls()
    try:
        submits = []
        monkeypatch.setattr(dlg._thumb_pool, "submit", lambda fn, *a: submits.append(a))
        photo, size = tmp_path / "broken.c.jpeg", 118
        photo.write_bytes(b"not a jpeg")
        dlg._want(photo, size, "thumb")
        dlg._thumb_job(photo, size, "thumb")
        assert len(submits) == 1
    finally:
        dlg.deleteLater()
