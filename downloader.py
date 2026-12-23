"""yt-dlp playlist extraction, downloading, retries, and H.264 transcoding for GUI."""

from __future__ import annotations

import logging
import subprocess
import threading
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable

import yt_dlp
from yt_dlp.utils import DownloadError

from checks import DependencyInfo, verify_media_streams, windows_no_window_kwargs
from utils import (
    build_unique_output_stem,
    format_eta,
    format_speed,
    truncate_text,
)

MAX_NETWORK_RETRIES = 3
RETRY_BASE_DELAY_SECONDS = 2
ARCHIVE_FILENAME = "download_archive.txt"
LOG_FILENAME = "playlist_downloader.log"
HIGH_QUALITY_CHOICES: frozenset[str] = frozenset({"1440p", "2160p", "best"})


class DownloadCancelledError(Exception):
    """Raised internally when the user clicks Cancel in the GUI."""


@dataclass(frozen=True)
class DownloadOptions:
    """User-chosen download configuration passed from the GUI."""

    quality: str
    convert_to_h264: bool
    save_dir: Path
    numbered_filenames: bool


@dataclass(frozen=True)
class FormatSpec:
    """Computed yt-dlp format selection and container settings."""

    quality: str
    max_height: int | None
    format_selector: str
    format_sort: list[str]
    merge_output_format: str
    prefer_h264_aac: bool
    convert_to_h264: bool


@dataclass(frozen=True)
class PlaylistEntry:
    """Metadata for a single video in a YouTube playlist."""

    position: int
    video_id: str | None
    title: str
    url: str | None
    duration: float | None
    estimated_bytes: int | None
    unavailable_reason: str | None = None


@dataclass(frozen=True)
class PlaylistInfo:
    """Summary metadata for a YouTube playlist."""

    title: str
    url: str
    total_videos: int
    entries: list[PlaylistEntry]


@dataclass
class ItemOutcome:
    """Record for a single skipped or failed video."""

    position: int
    title: str
    reason: str


@dataclass
class DownloadSummary:
    """Final counts and details for a playlist download session."""

    downloaded: list[str] = field(default_factory=list)
    skipped: list[ItemOutcome] = field(default_factory=list)
    failed: list[ItemOutcome] = field(default_factory=list)
    interrupted: bool = False


ProgressCallback = Callable[[int, int, str, float, str, str, str], None]
StatusCallback = Callable[[str], None]


class YtDlpLoggerAdapter:
    """Routes yt-dlp internal messages into the session log file."""

    def __init__(self, logger: logging.Logger) -> None:
        self._logger = logger

    def debug(self, msg: str) -> None:
        if msg.startswith("[debug] "):
            self._logger.debug("yt-dlp: %s", msg)
        else:
            self._logger.info("yt-dlp: %s", msg)

    def info(self, msg: str) -> None:
        self._logger.info("yt-dlp: %s", msg)

    def warning(self, msg: str) -> None:
        self._logger.warning("yt-dlp: %s", msg)

    def error(self, msg: str) -> None:
        self._logger.error("yt-dlp: %s", msg)


def build_format_spec(
    quality: str,
    convert_to_h264: bool = False,
) -> FormatSpec:
    """Build yt-dlp format selection rules for the chosen maximum quality."""
    normalized = quality.strip().lower()
    valid_qualities = {"360p", "480p", "720p", "1080p", "1440p", "2160p", "best"}
    if normalized not in valid_qualities:
        raise ValueError(f"Unsupported quality '{quality}'.")

    if normalized == "best":
        return FormatSpec(
            quality="best",
            max_height=None,
            format_selector="bestvideo+bestaudio/best",
            format_sort=["acodec:aac", "ext:mp4:m4a"],
            merge_output_format="mp4",
            prefer_h264_aac=False,
            convert_to_h264=convert_to_h264,
        )

    max_height = int(normalized[:-1])
    format_selector = (
        f"bestvideo[height<={max_height}]+bestaudio/"
        f"best[height<={max_height}]/best"
    )

    if max_height <= 1080:
        return FormatSpec(
            quality=normalized,
            max_height=max_height,
            format_selector=format_selector,
            format_sort=[
                f"res:{max_height}",
                "vcodec:h264",
                "acodec:aac",
                "ext:mp4:m4a",
            ],
            merge_output_format="mp4",
            prefer_h264_aac=True,
            convert_to_h264=False,
        )

    return FormatSpec(
        quality=normalized,
        max_height=max_height,
        format_selector=format_selector,
        format_sort=[f"res:{max_height}", "acodec:aac", "ext:mp4:m4a"],
        merge_output_format="mp4",
        prefer_h264_aac=False,
        convert_to_h264=convert_to_h264,
    )


def classify_download_error(message: str) -> tuple[str, str]:
    """Classify a yt-dlp error message as ('skip' | 'network' | 'fatal', reason)."""
    lower = message.lower()

    if "private video" in lower or "granted access" in lower:
        return "skip", "Private video"
    if (
        "video unavailable" in lower
        or "has been removed" in lower
        or "deleted" in lower
        or "does not exist" in lower
        or "account associated with this video has been terminated" in lower
    ):
        return "skip", "Deleted or unavailable video"
    if "confirm your age" in lower or "age-restricted" in lower or "inappropriate for some users" in lower:
        return "skip", "Age-restricted video"
    if (
        "not available in your country" in lower
        or "blocked it in your country" in lower
        or "geo-restricted" in lower
        or "made this video available in your country" in lower
    ):
        return "skip", "Region-blocked video"
    if "members-only" in lower or "join this channel" in lower:
        return "skip", "Members-only video"
    if "copyright" in lower:
        return "skip", "Blocked due to copyright"
    if "premieres in" in lower or "live event will begin" in lower:
        return "skip", "Upcoming premiere or live stream"

    network_indicators = (
        "timed out",
        "timeout",
        "connection",
        "temporary failure in name resolution",
        "name or service not known",
        "getaddrinfo failed",
        "network is unreachable",
        "remote end closed",
        "remotedisconnected",
        "incompleteread",
        "reset by peer",
        "http error 429",
        "http error 500",
        "http error 502",
        "http error 503",
        "http error 504",
        "ssl",
        "eof occurred",
        "unable to download webpage",
        "unable to download api page",
        "fragment",
    )
    if any(indicator in lower for indicator in network_indicators):
        return "network", _condense_error(message)

    return "fatal", _condense_error(message)


def _condense_error(message: str, limit: int = 160) -> str:
    """Keep the core line of an error message concise."""
    first_line = message.strip().splitlines()[-1] if message.strip() else "Unknown error"
    clean = first_line.removeprefix("ERROR:").strip()
    return truncate_text(clean, limit)


def load_archive_ids(archive_path: Path) -> set[str]:
    """Read previously completed YouTube video IDs from the archive file."""
    if not archive_path.exists():
        return set()

    ids: set[str] = set()
    try:
        content = archive_path.read_text(encoding="utf-8")
    except OSError:
        return ids

    for line in content.splitlines():
        parts = line.strip().split()
        if len(parts) >= 2 and parts[0].lower() == "youtube":
            ids.add(parts[1])
    return ids


def append_archive_id(archive_path: Path, video_id: str) -> None:
    """Record a successfully downloaded and verified video ID in the archive."""
    with archive_path.open("a", encoding="utf-8") as handle:
        handle.write(f"youtube {video_id}\n")


def _detect_flat_unavailable_reason(raw_entry: dict[str, Any] | None) -> str | None:
    """Return a skip reason if flat playlist metadata already flags unavailability."""
    if raw_entry is None:
        return "Unavailable or deleted video"

    title = str(raw_entry.get("title") or "").strip()
    availability = str(raw_entry.get("availability") or "").strip().lower()

    if title == "[Private video]" or availability == "private":
        return "Private video"
    if title == "[Deleted video]":
        return "Deleted video"
    if availability in {"needs_auth", "subscriber_only"}:
        return f"Restricted ({availability})"

    return None


def fetch_playlist_metadata(
    url: str,
    deno_path: str,
    logger: logging.Logger | None = None,
) -> PlaylistInfo:
    """Fetch playlist title and video entries without downloading media."""
    ydl_opts: dict[str, Any] = {
        "quiet": True,
        "no_warnings": True,
        "extract_flat": "in_playlist",
        "noplaylist": False,
        "ignoreerrors": True,
        "js_runtimes": {"deno": {"path": deno_path}},
    }
    if logger is not None:
        ydl_opts["logger"] = YtDlpLoggerAdapter(logger)

    try:
        with yt_dlp.YoutubeDL(ydl_opts) as ydl:
            info = ydl.extract_info(url, download=False)
    except DownloadError as exc:
        raise RuntimeError(f"Failed to fetch playlist info: {_condense_error(str(exc))}") from exc

    if not info:
        raise RuntimeError("Could not retrieve playlist details. Check the URL and internet connection.")

    raw_entries = list(info.get("entries") or [])
    if not raw_entries:
        raise RuntimeError("This playlist appears to be empty or inaccessible.")

    playlist_title = str(info.get("title") or "Untitled Playlist").strip()
    entries: list[PlaylistEntry] = []

    for idx, raw_entry in enumerate(raw_entries, start=1):
        unavailable_reason = _detect_flat_unavailable_reason(raw_entry)
        if raw_entry is None:
            entries.append(
                PlaylistEntry(
                    position=idx,
                    video_id=None,
                    title=f"[Unavailable video #{idx}]",
                    url=None,
                    duration=None,
                    estimated_bytes=None,
                    unavailable_reason=unavailable_reason,
                )
            )
            continue

        video_id = raw_entry.get("id")
        title = str(raw_entry.get("title") or f"Video {idx}").strip()
        entry_url = raw_entry.get("webpage_url") or raw_entry.get("url")
        if not entry_url and video_id:
            entry_url = f"https://www.youtube.com/watch?v={video_id}"
        elif entry_url and not str(entry_url).startswith(("http://", "https://")) and video_id:
            entry_url = f"https://www.youtube.com/watch?v={video_id}"

        duration = raw_entry.get("duration")
        est_size = raw_entry.get("filesize") or raw_entry.get("filesize_approx")

        entries.append(
            PlaylistEntry(
                position=idx,
                video_id=str(video_id) if video_id else None,
                title=title,
                url=str(entry_url) if entry_url else None,
                duration=float(duration) if isinstance(duration, (int, float)) else None,
                estimated_bytes=int(est_size) if isinstance(est_size, (int, float)) else None,
                unavailable_reason=unavailable_reason,
            )
        )

    return PlaylistInfo(
        title=playlist_title,
        url=url,
        total_videos=len(entries),
        entries=entries,
    )


def _transcode_to_h264(
    file_path: Path,
    ffmpeg_executable: str,
    logger: logging.Logger,
) -> Path:
    """Transcode a non-H.264 MP4 file to H.264 video and AAC audio."""
    temp_path = file_path.with_name(f"{file_path.stem}.h264_tmp.mp4")
    if temp_path.exists():
        temp_path.unlink()

    cmd = [
        ffmpeg_executable,
        "-y",
        "-i",
        str(file_path),
        "-c:v",
        "libx264",
        "-preset",
        "medium",
        "-crf",
        "18",
        "-pix_fmt",
        "yuv420p",
        "-c:a",
        "aac",
        "-b:a",
        "192k",
        "-movflags",
        "+faststart",
        str(temp_path),
    ]

    logger.info("Transcoding '%s' to H.264/AAC...", file_path.name)
    completed = subprocess.run(
        cmd,
        capture_output=True,
        text=True,
        check=False,
        **windows_no_window_kwargs(),
    )

    if completed.returncode != 0 or not temp_path.exists():
        if temp_path.exists():
            temp_path.unlink()
        err_tail = (completed.stderr or "").strip().splitlines()[-1:] or ["ffmpeg failed"]
        raise RuntimeError(f"H.264 conversion failed: {err_tail[0]}")

    temp_path.replace(file_path)
    return file_path


def _download_single_video_with_retries(
    entry: PlaylistEntry,
    display_index: int,
    display_total: int,
    output_stem: str,
    options: DownloadOptions,
    format_spec: FormatSpec,
    deps: DependencyInfo,
    logger: logging.Logger,
    cancel_event: threading.Event | None,
    on_progress: ProgressCallback | None,
    on_status: StatusCallback | None,
) -> tuple[bool, str | None, str]:
    """Download one video with retries, ffprobe verification, and optional H.264 conversion."""
    if not entry.url:
        return False, "skip", "Missing video URL"

    outtmpl = str(options.save_dir / f"{output_stem}.%(ext)s")
    last_info: dict[str, Any] = {}

    def progress_hook(status_dict: dict[str, Any]) -> None:
        if cancel_event is not None and cancel_event.is_set():
            raise DownloadCancelledError()

        status = status_dict.get("status")
        if status == "downloading":
            total = status_dict.get("total_bytes") or status_dict.get("total_bytes_estimate")
            downloaded = status_dict.get("downloaded_bytes") or 0
            pct = (downloaded / total) * 100.0 if total and total > 0 else 0.0
            speed = format_speed(status_dict.get("speed"))
            eta = format_eta(status_dict.get("eta"))
            if on_progress is not None:
                on_progress(
                    display_index,
                    display_total,
                    entry.title,
                    min(100.0, max(0.0, pct)),
                    speed,
                    eta,
                    "Downloading",
                )
        elif status == "finished":
            if on_progress is not None:
                on_progress(
                    display_index,
                    display_total,
                    entry.title,
                    100.0,
                    "--/s",
                    "00:00",
                    "Merging / verifying",
                )

    ydl_opts: dict[str, Any] = {
        "format": format_spec.format_selector,
        "format_sort": format_spec.format_sort,
        "merge_output_format": format_spec.merge_output_format,
        "outtmpl": outtmpl,
        "noplaylist": True,
        "continuedl": True,
        "nopart": False,
        "quiet": True,
        "no_warnings": True,
        "ffmpeg_location": deps.ffmpeg,
        "js_runtimes": {"deno": {"path": deps.deno}},
        "progress_hooks": [progress_hook],
        "logger": YtDlpLoggerAdapter(logger),
    }

    max_attempts = MAX_NETWORK_RETRIES + 1
    for attempt in range(1, max_attempts + 1):
        if cancel_event is not None and cancel_event.is_set():
            raise DownloadCancelledError()

        try:
            with yt_dlp.YoutubeDL(ydl_opts) as ydl:
                extracted = ydl.extract_info(entry.url, download=True)
                if isinstance(extracted, dict):
                    last_info = extracted
            break
        except DownloadCancelledError:
            raise
        except DownloadError as exc:
            if cancel_event is not None and cancel_event.is_set():
                raise DownloadCancelledError() from exc

            category, reason = classify_download_error(str(exc))
            if category == "skip":
                logger.warning("Skipping #%d '%s': %s", entry.position, entry.title, reason)
                return False, "skip", reason

            if category == "network" and attempt < max_attempts:
                delay = RETRY_BASE_DELAY_SECONDS * (2 ** (attempt - 1))
                msg = (
                    f"Network error on #{entry.position} '{truncate_text(entry.title, 32)}': "
                    f"retrying in {delay}s ({attempt + 1}/{max_attempts})..."
                )
                logger.warning("%s (%s)", msg, reason)
                if on_status is not None:
                    on_status(msg)
                if cancel_event is not None:
                    if cancel_event.wait(delay):
                        raise DownloadCancelledError()
                continue

            logger.error(
                "Failed #%d '%s' after %d attempt(s): %s",
                entry.position,
                entry.title,
                attempt,
                reason,
            )
            return False, "fail", reason
        except Exception as exc:
            if cancel_event is not None and cancel_event.is_set():
                raise DownloadCancelledError() from exc
            logger.exception("Unexpected error downloading #%d '%s'", entry.position, entry.title)
            return False, "fail", f"Unexpected error: {exc}"

    final_path = options.save_dir / f"{output_stem}.mp4"
    probe = verify_media_streams(final_path, deps.ffprobe)
    if not probe.valid:
        reason = probe.error or "ffprobe verification failed"
        logger.error("ffprobe failed for '%s': %s", final_path.name, reason)
        return False, "fail", reason

    actual_height = probe.height or last_info.get("height")
    if (
        format_spec.max_height is not None
        and isinstance(actual_height, int)
        and actual_height < format_spec.max_height
    ):
        msg = (
            f"Requested {format_spec.max_height}p unavailable for '{entry.title}'; "
            f"downloaded {actual_height}p instead."
        )
        logger.info(msg)
        if on_status is not None:
            on_status(msg)

    if format_spec.convert_to_h264 and probe.video_codec != "h264":
        if on_progress is not None:
            on_progress(
                display_index,
                display_total,
                entry.title,
                100.0,
                "--/s",
                "--:--",
                f"Converting ({probe.video_codec} -> H.264)",
            )
        try:
            _transcode_to_h264(final_path, deps.ffmpeg, logger)
        except RuntimeError as exc:
            logger.error("Conversion failed for '%s': %s", final_path.name, exc)
            return False, "fail", str(exc)

        probe = verify_media_streams(final_path, deps.ffprobe)
        if not probe.valid:
            reason = probe.error or "ffprobe verification failed after H.264 conversion"
            logger.error("Post-conversion ffprobe failed for '%s': %s", final_path.name, reason)
            return False, "fail", reason

    logger.info(
        "Completed #%d '%s' -> '%s' (video=%s %sx%s, audio=%s)",
        entry.position,
        entry.title,
        final_path.name,
        probe.video_codec,
        probe.width,
        probe.height,
        probe.audio_codec,
    )
    return True, None, final_path.name


def download_playlist_entries(
    playlist: PlaylistInfo,
    selected_entries: list[PlaylistEntry],
    options: DownloadOptions,
    deps: DependencyInfo,
    logger: logging.Logger,
    cancel_event: threading.Event | None = None,
    on_progress: ProgressCallback | None = None,
    on_status: StatusCallback | None = None,
) -> DownloadSummary:
    """Download all checked entries, handling archive, skips, retries, and cancel."""
    summary = DownloadSummary()
    archive_path = options.save_dir / ARCHIVE_FILENAME
    archived_ids = load_archive_ids(archive_path)
    used_stems: set[str] = set()
    format_spec = build_format_spec(
        options.quality,
        convert_to_h264=(
            options.convert_to_h264 and options.quality in HIGH_QUALITY_CHOICES
        ),
    )

    logger.info(
        "Starting GUI download for '%s' (%d/%d selected). Quality=%s, convert_to_h264=%s, numbered=%s",
        playlist.title,
        len(selected_entries),
        playlist.total_videos,
        options.quality,
        format_spec.convert_to_h264,
        options.numbered_filenames,
    )

    total_selected = len(selected_entries)

    try:
        for display_idx, entry in enumerate(selected_entries, start=1):
            if cancel_event is not None and cancel_event.is_set():
                raise DownloadCancelledError()

            if entry.unavailable_reason is not None:
                msg = f"[{display_idx}/{total_selected}] Skipped '{entry.title}': {entry.unavailable_reason}"
                logger.warning(msg)
                if on_status is not None:
                    on_status(msg)
                summary.skipped.append(
                    ItemOutcome(entry.position, entry.title, entry.unavailable_reason)
                )
                continue

            if entry.video_id and entry.video_id in archived_ids:
                reason = "Already downloaded (in archive)"
                msg = f"[{display_idx}/{total_selected}] Skipped '{entry.title}': {reason}"
                logger.info(msg)
                if on_status is not None:
                    on_status(msg)
                summary.skipped.append(ItemOutcome(entry.position, entry.title, reason))
                continue

            output_stem = build_unique_output_stem(
                title=entry.title,
                position=entry.position,
                total_videos=playlist.total_videos,
                numbered=options.numbered_filenames,
                save_dir=options.save_dir,
                used_stems=used_stems,
            )

            if on_progress is not None:
                on_progress(
                    display_idx,
                    total_selected,
                    entry.title,
                    0.0,
                    "--/s",
                    "--:--",
                    "Starting",
                )

            ok, outcome_type, detail = _download_single_video_with_retries(
                entry=entry,
                display_index=display_idx,
                display_total=total_selected,
                output_stem=output_stem,
                options=options,
                format_spec=format_spec,
                deps=deps,
                logger=logger,
                cancel_event=cancel_event,
                on_progress=on_progress,
                on_status=on_status,
            )

            if ok:
                summary.downloaded.append(detail)
                if entry.video_id:
                    append_archive_id(archive_path, entry.video_id)
                    archived_ids.add(entry.video_id)
                if on_status is not None:
                    on_status(f"[{display_idx}/{total_selected}] Downloaded: {detail}")
            elif outcome_type == "skip":
                summary.skipped.append(ItemOutcome(entry.position, entry.title, detail))
                if on_status is not None:
                    on_status(f"[{display_idx}/{total_selected}] Skipped '{entry.title}': {detail}")
            else:
                summary.failed.append(ItemOutcome(entry.position, entry.title, detail))
                if on_status is not None:
                    on_status(f"[{display_idx}/{total_selected}] Failed '{entry.title}': {detail}")

    except DownloadCancelledError:
        logger.warning("Download cancelled by user.")
        summary.interrupted = True

    return summary
