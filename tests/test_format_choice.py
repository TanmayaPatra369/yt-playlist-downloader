"""Offline tests for format selection rules."""

from __future__ import annotations

import pytest

from downloader import build_format_spec


@pytest.mark.parametrize(
    ("quality", "expected_height"),
    [("360p", 360), ("480p", 480), ("720p", 720), ("1080p", 1080)],
)
def test_1080p_and_below_prefers_h264_and_aac(
    quality: str,
    expected_height: int,
) -> None:
    spec = build_format_spec(quality, convert_to_h264=True)
    assert spec.max_height == expected_height
    assert spec.merge_output_format == "mp4"
    assert spec.prefer_h264_aac is True
    assert spec.convert_to_h264 is False
    assert "vcodec:h264" in spec.format_sort
    assert "acodec:aac" in spec.format_sort


@pytest.mark.parametrize("convert", [False, True])
@pytest.mark.parametrize(
    ("quality", "expected_height"),
    [("1440p", 1440), ("2160p", 2160), ("best", None)],
)
def test_above_1080p_respects_convert_choice(
    quality: str,
    expected_height: int | None,
    convert: bool,
) -> None:
    spec = build_format_spec(quality, convert_to_h264=convert)
    assert spec.max_height == expected_height
    assert spec.merge_output_format == "mp4"
    assert spec.prefer_h264_aac is False
    assert spec.convert_to_h264 is convert
    assert "vcodec:h264" not in spec.format_sort


def test_rejects_unknown_quality() -> None:
    with pytest.raises(ValueError):
        build_format_spec("4k")
