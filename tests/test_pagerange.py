import pytest

from pdfcore.pagerange import parse_ranges


def test_parse_ranges_basic():
    assert parse_ranges("1-3, 5", 10) == [0, 1, 2, 4]
    assert parse_ranges("", 4) == [0, 1, 2, 3] == parse_ranges(" all ", 4)
    assert parse_ranges("3,1", 5) == [2, 0]
    assert parse_ranges("8-", 10) == [7, 8, 9]


@pytest.mark.parametrize("bad", ["0", "9-3", "1-999", "1,,3", "x", "-"])
def test_parse_ranges_bad(bad):
    with pytest.raises(ValueError) as e:
        parse_ranges(bad, 50)
    assert "page" in str(e.value).lower()


def test_parse_ranges_message_out_of_range():
    with pytest.raises(ValueError, match="Page 999 does not exist. This file has 50 pages."):
        parse_ranges("1-999", 50)


def test_format_ranges_is_what_parse_ranges_reads():
    from pdfcore.pagerange import format_ranges
    assert format_ranges([0, 1, 2, 4]) == "1-3, 5" and format_ranges([]) == "" and format_ranges([3, 3, 1]) == "2, 4"
    assert parse_ranges(format_ranges([0, 1, 2, 4, 9]), 10) == [0, 1, 2, 4, 9]
