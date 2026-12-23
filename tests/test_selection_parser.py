"""Offline tests for video count and range parsing."""

from __future__ import annotations

import pytest

from utils import SelectionError, parse_video_count_or_range


def test_parse_all() -> None:
    assert parse_video_count_or_range("all") is None
    assert parse_video_count_or_range("") is None
    assert parse_video_count_or_range("all", max_index=4) == [1, 2, 3, 4]


def test_parse_single_count_means_first_n() -> None:
    assert parse_video_count_or_range("5") == [1, 2, 3, 4, 5]
    assert parse_video_count_or_range("3", max_index=10) == [1, 2, 3]


def test_parse_ranges_and_deduplication() -> None:
    assert parse_video_count_or_range("1-5,8,10-12") == [1, 2, 3, 4, 5, 8, 10, 11, 12]
    assert parse_video_count_or_range("8, 1-3, 2") == [1, 2, 3, 8]


@pytest.mark.parametrize(
    "raw",
    ["0", "-3", "0-5", "5-1", "10-8", "1,,3", "1-2-3", "abc"],
)
def test_parse_rejects_invalid_and_reversed(raw: str) -> None:
    with pytest.raises(SelectionError):
        parse_video_count_or_range(raw)


@pytest.mark.parametrize(
    ("raw", "max_index"),
    [("6", 5), ("1-6", 5), ("3-10", 8), ("all", 0)],
)
def test_parse_rejects_out_of_range(raw: str, max_index: int) -> None:
    with pytest.raises(SelectionError):
        parse_video_count_or_range(raw, max_index=max_index)
