"""Utility helpers for URL validation, video count/range parsing, filenames, and logging."""

from __future__ import annotations

import logging
import re
from pathlib import Path
from urllib.parse import parse_qs, urlparse

YOUTUBE_HOSTS: frozenset[str] = frozenset(
    {
        "youtube.com",
        "www.youtube.com",
        "m.youtube.com",
        "music.youtube.com",
        "youtu.be",
    }
)

PLAYLIST_ID_PATTERN = re.compile(r"^[A-Za-z0-9_-]{2,128}$")
INVALID_FILENAME_CHARS = re.compile(r'[<>:"/\\|?*\x00-\x1f]')
WHITESPACE_PATTERN = re.compile(r"\s+")
WINDOWS_RESERVED_NAMES: frozenset[str] = frozenset(
    {
        "CON",
        "PRN",
        "AUX",
        "NUL",
        *(f"COM{i}" for i in range(1, 10)),
        *(f"LPT{i}" for i in range(1, 10)),
    }
)


class SelectionError(ValueError):
    """Raised when a user's video count or selection string is invalid."""


def validate_youtube_playlist_url(url: str) -> tuple[bool, str]:
    """Validate that a string is a YouTube URL containing a playlist ID.

    Args:
        url: Raw URL entered by the user.

    Returns:
        ``(True, playlist_id)`` when valid, or ``(False, error_message)`` when invalid.
    """
    cleaned = url.strip()
    if not cleaned:
        return False, "Please enter a YouTube playlist URL."

    parsed = urlparse(cleaned)
    if parsed.scheme.lower() not in {"http", "https"}:
        return False, "URL must start with http:// or https://."

    host = (parsed.hostname or "").lower()
    if host not in YOUTUBE_HOSTS:
        return (
            False,
            "Only YouTube URLs are supported (youtube.com, music.youtube.com, youtu.be).",
        )

    query_params = parse_qs(parsed.query, keep_blank_values=True)
    list_values = query_params.get("list")
    if not list_values or not list_values[0].strip():
        return (
            False,
            "URL must include a playlist ID ('list=' parameter).",
        )

    playlist_id = list_values[0].strip()
    if not PLAYLIST_ID_PATTERN.match(playlist_id):
        return False, f"Invalid YouTube playlist ID: '{playlist_id}'."

    return True, playlist_id


def parse_video_count_or_range(
    raw: str,
    max_index: int | None = None,
) -> list[int] | None:
    """Parse 'all', a single video count (e.g. '5' -> 1..5), or a range like '1-5,8'.

    Args:
        raw: Input text such as ``'all'``, ``'5'``, or ``'1-5,8,10-12'``.
        max_index: Optional total number of videos in the playlist.

    Returns:
        ``None`` when ``raw`` is ``'all'`` and ``max_index`` is ``None``;
        otherwise a sorted list of unique 1-based video indices.

    Raises:
        SelectionError: If syntax is invalid, ranges are reversed, or indices
            are below 1 or above ``max_index``.
    """
    cleaned = raw.strip()
    if not cleaned:
        cleaned = "all"

    if cleaned.lower() == "all":
        if max_index is not None:
            if max_index < 1:
                raise SelectionError("Playlist contains no videos.")
            return list(range(1, max_index + 1))
        return None

    # A single positive number (without commas or hyphens) means "first N videos".
    if "," not in cleaned and "-" not in cleaned:
        count = _parse_positive_int(cleaned, cleaned)
        if max_index is not None and count > max_index:
            raise SelectionError(
                f"Requested {count} videos, but the playlist only has {max_index} video(s)."
            )
        return list(range(1, count + 1))

    selected: set[int] = set()
    for part in cleaned.split(","):
        token = part.strip()
        if not token:
            raise SelectionError(
                f"Invalid selection '{raw}': empty item around a comma."
            )

        if "-" in token:
            bounds = token.split("-")
            if len(bounds) != 2 or not bounds[0].strip() or not bounds[1].strip():
                raise SelectionError(
                    f"Invalid range '{token}'. Use 'start-end', such as 1-5."
                )
            start = _parse_positive_int(bounds[0].strip(), token)
            end = _parse_positive_int(bounds[1].strip(), token)

            if start > end:
                raise SelectionError(
                    f"Reversed range '{token}': start ({start}) cannot exceed end ({end})."
                )
            if max_index is not None and end > max_index:
                raise SelectionError(
                    f"Out-of-range selection '{token}': playlist only has {max_index} video(s)."
                )
            selected.update(range(start, end + 1))
        else:
            index = _parse_positive_int(token, token)
            if max_index is not None and index > max_index:
                raise SelectionError(
                    f"Out-of-range video #{index}: playlist only has {max_index} video(s)."
                )
            selected.add(index)

    return sorted(selected)


def _parse_positive_int(value: str, context: str) -> int:
    """Parse a positive integer (>= 1) or raise SelectionError."""
    if not value.isdigit():
        raise SelectionError(
            f"Invalid number '{value}' in '{context}'. Use positive whole numbers."
        )
    parsed = int(value)
    if parsed < 1:
        raise SelectionError(
            f"Invalid number {parsed} in '{context}'. Values must be 1 or greater."
        )
    return parsed


def sanitize_filename(title: str, max_length: int = 120) -> str:
    """Convert a video title into a cross-platform safe filename stem."""
    cleaned = INVALID_FILENAME_CHARS.sub("_", title)
    cleaned = WHITESPACE_PATTERN.sub(" ", cleaned).strip(" .")

    if not cleaned:
        return "untitled_video"

    if len(cleaned) > max_length:
        cleaned = cleaned[:max_length].rstrip(" .")

    if not cleaned:
        return "untitled_video"

    if cleaned.upper() in WINDOWS_RESERVED_NAMES:
        cleaned = f"_{cleaned}"

    return cleaned


def build_unique_output_stem(
    title: str,
    position: int,
    total_videos: int,
    numbered: bool,
    save_dir: Path,
    used_stems: set[str] | None = None,
) -> str:
    """Build a unique, OS-safe output filename stem without overwriting files."""
    safe_title = sanitize_filename(title)
    if numbered:
        pad_width = max(2, len(str(max(1, total_videos))))
        base_stem = f"{position:0{pad_width}d} - {safe_title}"
    else:
        base_stem = safe_title

    claimed = used_stems if used_stems is not None else set()
    candidate = base_stem
    suffix_num = 2

    while (
        candidate.lower() in claimed
        or (save_dir / f"{candidate}.mp4").exists()
    ):
        candidate = f"{base_stem} ({suffix_num})"
        suffix_num += 1

    claimed.add(candidate.lower())
    return candidate


def format_duration(seconds: int | float | None) -> str:
    """Format a duration in seconds as 'Hh Mm Ss' or 'Mm Ss'."""
    if seconds is None or seconds < 0:
        return "unknown"

    total = int(round(seconds))
    hours, remainder = divmod(total, 3600)
    minutes, secs = divmod(remainder, 60)

    if hours > 0:
        return f"{hours}h {minutes:02d}m {secs:02d}s"
    return f"{minutes}m {secs:02d}s"


def format_short_duration(seconds: int | float | None) -> str:
    """Format a video duration concisely as HH:MM:SS or MM:SS."""
    if seconds is None or seconds < 0:
        return "--:--"

    total = int(round(seconds))
    hours, remainder = divmod(total, 3600)
    minutes, secs = divmod(remainder, 60)

    if hours > 0:
        return f"{hours}:{minutes:02d}:{secs:02d}"
    return f"{minutes:02d}:{secs:02d}"


def format_eta(seconds: int | float | None) -> str:
    """Format remaining seconds as HH:MM:SS or MM:SS."""
    if seconds is None or seconds < 0:
        return "--:--"

    total = int(round(seconds))
    hours, remainder = divmod(total, 3600)
    minutes, secs = divmod(remainder, 60)

    if hours > 0:
        return f"{hours:02d}:{minutes:02d}:{secs:02d}"
    return f"{minutes:02d}:{secs:02d}"


def format_bytes(num_bytes: int | float | None) -> str:
    """Format a byte count into a human-readable unit string."""
    if num_bytes is None or num_bytes < 0:
        return "unknown"

    value = float(num_bytes)
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if value < 1024.0 or unit == "TB":
            if unit == "B":
                return f"{int(value)} B"
            return f"{value:.2f} {unit}"
        value /= 1024.0
    return f"{value:.2f} TB"


def format_speed(bytes_per_sec: int | float | None) -> str:
    """Format download speed in bytes/sec as a concise rate string."""
    if bytes_per_sec is None or bytes_per_sec <= 0:
        return "--/s"
    return f"{format_bytes(bytes_per_sec)}/s"


def truncate_text(text: str, max_length: int = 44) -> str:
    """Truncate text for single-line status display."""
    if len(text) <= max_length:
        return text
    if max_length <= 3:
        return text[:max_length]
    return f"{text[: max_length - 3]}..."


def setup_logger(log_path: Path) -> logging.Logger:
    """Configure and return a UTF-8 file logger inside the save directory."""
    logger = logging.getLogger(f"yt_playlist_downloader_gui.{log_path.resolve()}")
    logger.setLevel(logging.DEBUG)
    logger.propagate = False

    for existing in list(logger.handlers):
        logger.removeHandler(existing)
        existing.close()

    handler = logging.FileHandler(log_path, mode="a", encoding="utf-8")
    handler.setLevel(logging.DEBUG)
    formatter = logging.Formatter(
        fmt="%(asctime)s | %(levelname)-8s | %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S",
    )
    handler.setFormatter(formatter)
    logger.addHandler(handler)
    return logger
