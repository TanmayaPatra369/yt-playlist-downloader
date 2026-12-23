"""Offline tests for YouTube playlist URL validation."""

from __future__ import annotations

import pytest

from utils import validate_youtube_playlist_url


@pytest.mark.parametrize(
    ("url", "expected_id"),
    [
        (
            "https://www.youtube.com/playlist?list=PLrAXtmErZgOeiKm4sgNOknGvNjby9efdf",
            "PLrAXtmErZgOeiKm4sgNOknGvNjby9efdf",
        ),
        (
            "https://youtube.com/watch?v=dQw4w9WgXcQ&list=PL1234567890_abc-XYZ",
            "PL1234567890_abc-XYZ",
        ),
        (
            "https://music.youtube.com/playlist?list=OLAK5uy_kL9x8mN7pQ",
            "OLAK5uy_kL9x8mN7pQ",
        ),
        (
            "https://youtu.be/dQw4w9WgXcQ?list=PLabcdef123456",
            "PLabcdef123456",
        ),
    ],
)
def test_valid_youtube_playlist_urls(url: str, expected_id: str) -> None:
    is_valid, result = validate_youtube_playlist_url(url)
    assert is_valid is True
    assert result == expected_id


@pytest.mark.parametrize(
    "url",
    [
        "",
        "not a url",
        "https://vimeo.com/12345?list=PL12345",
        "https://www.youtube.com/watch?v=dQw4w9WgXcQ",
        "https://www.youtube.com/playlist?list=",
        "https://www.youtube.com/playlist?list=bad$id!",
    ],
)
def test_invalid_youtube_playlist_urls(url: str) -> None:
    is_valid, error_msg = validate_youtube_playlist_url(url)
    assert is_valid is False
    assert error_msg
