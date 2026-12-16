"""합치기 전 검사 스크립트(개선점 M3) — 순수 판단 부분만 본다(git · pytest 는 돌리지 않는다)."""
from __future__ import annotations

import importlib.util
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
_spec = importlib.util.spec_from_file_location(
    "check_before_merge", ROOT / "scripts" / "internal" / "check_before_merge.py")
CBM = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(CBM)


def test_default_branch_matches_updater_constant():
    from aoi_verification.app.utils import updater
    assert CBM.default_branch() == updater.DEFAULT_BRANCH


def test_ui_change_without_whats_new_warns():
    msg = CBM.whats_new_warning({"aoi_verification/app/ui/pages/match_page.py"})
    assert msg and "whats_new.py" in msg and "match_page.py" in msg


def test_ko_change_without_whats_new_warns():
    assert CBM.whats_new_warning({"aoi_verification/app/i18n/ko.py"})


def test_whats_new_written_or_internal_only_is_quiet():
    assert CBM.whats_new_warning({"aoi_verification/app/ui/x.py", CBM.WHATS_NEW}) is None
    assert CBM.whats_new_warning({"aoi_verification/app/coords/notch.py", "dev/tests/test_x.py"}) is None


def test_many_files_are_counted_not_listed():
    files = {f"aoi_verification/app/ui/w{i}.py" for i in range(5)}
    assert "외 2개" in CBM.whats_new_warning(files)


def test_script_is_not_shipped():
    from aoi_verification.app.utils import updater
    assert "check_before_merge.py" not in updater._UPDATE_KEEP_ONLY["scripts"]
