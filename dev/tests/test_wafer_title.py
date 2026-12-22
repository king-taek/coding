"""웨이퍼 이름 표시의 한 모양 — `이름 · 슬롯 #N`, 번호를 모르면 이름만."""
import pytest

from aoi_verification.app.models.slot import wafer_title


@pytest.mark.parametrize("no", [None, "", "  "])
def test_unknown_number_gives_name_only(no):
    assert wafer_title("W_a", no) == "W_a"


def test_known_number():
    assert wafer_title("W_a", "5") == "W_a · 슬롯 #5"
    assert wafer_title("W_a", " 5 ") == "W_a · 슬롯 #5"
    assert wafer_title("W_a", "5 / 6") == "W_a · 슬롯 #5 / 6"
