"""Dependency detection (bundled or PATH), folder checks, and ffprobe verification."""

from __future__ import annotations

import json
import shutil
import subprocess
import sys
import tempfile
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class DependencyInfo:
    """Resolved paths to verified external CLI dependencies."""

    ffmpeg: str
    ffprobe: str
    deno: str


@dataclass(frozen=True)
class MediaProbeResult:
    """Result of probing a downloaded media file with ffprobe."""

    valid: bool
    has_video: bool
    has_audio: bool
    video_codec: str | None = None
    audio_codec: str | None = None
    width: int | None = None
    height: int | None = None
    error: str | None = None


INSTALL_INSTRUCTIONS: dict[str, dict[str, str]] = {
    "ffmpeg": {
        "Windows": "winget install Gyan.FFmpeg",
        "macOS": "brew install ffmpeg",
        "Linux": "sudo apt update && sudo apt install ffmpeg",
    },
    "ffprobe": {
        "Windows": "Included with FFmpeg (winget install Gyan.FFmpeg)",
        "macOS": "Included with FFmpeg (brew install ffmpeg)",
        "Linux": "Included with FFmpeg (sudo apt install ffmpeg)",
    },
    "deno": {
        "Windows": "winget install DenoLand.Deno",
        "macOS": "brew install deno",
        "Linux": "curl -fsSL https://deno.land/install.sh | sh",
    },
}


def windows_no_window_kwargs() -> dict[str, int]:
    """Return subprocess creationflags on Windows to prevent flashing CMD windows."""
    if sys.platform == "win32":
        return {"creationflags": subprocess.CREATE_NO_WINDOW}
    return {}


def _candidate_tool_paths(executable_name: str) -> list[str]:
    """Return candidate paths for a tool: bundled dir, app dir, then PATH."""
    ext = ".exe" if sys.platform == "win32" else ""
    filename = f"{executable_name}{ext}"
    candidates: list[str] = []

    meipass = getattr(sys, "_MEIPASS", None)
    if meipass:
        meipass_path = Path(meipass)
        candidates.append(str(meipass_path / "bin" / filename))
        candidates.append(str(meipass_path / filename))

    if getattr(sys, "frozen", False):
        app_dir = Path(sys.executable).resolve().parent
    else:
        app_dir = Path(__file__).resolve().parent

    candidates.append(str(app_dir / "bin" / filename))
    candidates.append(str(app_dir / filename))

    path_hit = shutil.which(executable_name)
    if path_hit:
        candidates.append(path_hit)

    return candidates


def check_tool_available(executable_name: str, version_arg: str = "-version") -> str | None:
    """Verify an executable exists (bundled or on PATH) and runs cleanly."""
    for candidate in _candidate_tool_paths(executable_name):
        candidate_path = Path(candidate)
        if not candidate_path.is_file():
            continue
        try:
            completed = subprocess.run(
                [str(candidate_path), version_arg],
                capture_output=True,
                text=True,
                timeout=10,
                check=False,
                **windows_no_window_kwargs(),
            )
        except (OSError, subprocess.TimeoutExpired):
            continue

        if completed.returncode == 0:
            return str(candidate_path)

    return None


def check_all_dependencies() -> tuple[DependencyInfo | None, list[str]]:
    """Verify that ffmpeg, ffprobe, and deno are available and runnable."""
    ffmpeg_path = check_tool_available("ffmpeg", "-version")
    ffprobe_path = check_tool_available("ffprobe", "-version")
    deno_path = check_tool_available("deno", "--version")

    missing: list[str] = []
    if ffmpeg_path is None:
        missing.append("ffmpeg")
    if ffprobe_path is None:
        missing.append("ffprobe")
    if deno_path is None:
        missing.append("deno")

    if missing:
        return None, missing

    assert ffmpeg_path is not None and ffprobe_path is not None and deno_path is not None
    return DependencyInfo(ffmpeg=ffmpeg_path, ffprobe=ffprobe_path, deno=deno_path), []


def format_missing_dependencies_message(missing_tools: list[str]) -> str:
    """Build a clear install message for any missing external tools."""
    lines = [
        "Missing required tool(s): " + ", ".join(missing_tools),
        "",
        "Install them (or place them in a 'bin' folder next to the app), then restart:",
        "",
    ]
    for tool in missing_tools:
        instructions = INSTALL_INSTRUCTIONS.get(tool, {})
        lines.append(f"{tool}:")
        for os_name in ("Windows", "macOS", "Linux"):
            lines.append(f"  {os_name}: {instructions.get(os_name, '')}")
        lines.append("")
    return "\n".join(lines).rstrip()


def default_save_directory() -> Path:
    """Return a user-friendly, writable default downloads folder."""
    downloads = Path.home() / "Downloads"
    if downloads.is_dir():
        return downloads / "YouTube Playlists"
    return Path.cwd() / "downloads"


def prepare_save_directory(folder_input: str) -> tuple[Path | None, str | None]:
    """Create the save directory if needed and verify it is writable."""
    cleaned = folder_input.strip()
    if not cleaned:
        return None, "Please select or enter a save folder."

    try:
        target = Path(cleaned).expanduser().resolve()
    except OSError as exc:
        return None, f"Invalid folder path '{cleaned}': {exc}"

    if target.exists() and not target.is_dir():
        return None, f"'{target}' already exists and is a file, not a folder."

    try:
        target.mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        return None, f"Could not create folder '{target}': {exc}"

    try:
        with tempfile.NamedTemporaryFile(
            mode="w",
            dir=target,
            prefix=".write_test_",
            delete=True,
            encoding="utf-8",
        ) as probe:
            probe.write("ok")
            probe.flush()
    except OSError as exc:
        return None, f"Folder '{target}' is not writable: {exc}"

    return target, None


def verify_media_streams(
    file_path: Path,
    ffprobe_executable: str = "ffprobe",
) -> MediaProbeResult:
    """Use ffprobe to confirm a media file contains both video and audio streams."""
    if not file_path.exists():
        return MediaProbeResult(
            valid=False,
            has_video=False,
            has_audio=False,
            error=f"Output file does not exist: {file_path}",
        )

    cmd = [
        ffprobe_executable,
        "-v",
        "error",
        "-show_entries",
        "stream=codec_type,codec_name,width,height",
        "-of",
        "json",
        str(file_path),
    ]

    try:
        completed = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            timeout=30,
            check=False,
            **windows_no_window_kwargs(),
        )
    except OSError as exc:
        return MediaProbeResult(
            valid=False,
            has_video=False,
            has_audio=False,
            error=f"Failed to run ffprobe: {exc}",
        )
    except subprocess.TimeoutExpired:
        return MediaProbeResult(
            valid=False,
            has_video=False,
            has_audio=False,
            error="ffprobe timed out while checking the file.",
        )

    if completed.returncode != 0:
        stderr_msg = completed.stderr.strip() or "unknown ffprobe error"
        return MediaProbeResult(
            valid=False,
            has_video=False,
            has_audio=False,
            error=f"ffprobe failed ({completed.returncode}): {stderr_msg}",
        )

    try:
        payload = json.loads(completed.stdout or "{}")
    except json.JSONDecodeError as exc:
        return MediaProbeResult(
            valid=False,
            has_video=False,
            has_audio=False,
            error=f"Could not parse ffprobe output: {exc}",
        )

    streams = payload.get("streams", [])
    video_stream = next(
        (s for s in streams if s.get("codec_type") == "video"),
        None,
    )
    audio_stream = next(
        (s for s in streams if s.get("codec_type") == "audio"),
        None,
    )

    has_video = video_stream is not None
    has_audio = audio_stream is not None
    valid = has_video and has_audio

    error_msg: str | None = None
    if not has_video and not has_audio:
        error_msg = "File has neither a video stream nor an audio stream."
    elif not has_video:
        error_msg = "File is missing a video stream."
    elif not has_audio:
        error_msg = "File is missing an audio stream."

    return MediaProbeResult(
        valid=valid,
        has_video=has_video,
        has_audio=has_audio,
        video_codec=video_stream.get("codec_name") if video_stream else None,
        audio_codec=audio_stream.get("codec_name") if audio_stream else None,
        width=video_stream.get("width") if video_stream else None,
        height=video_stream.get("height") if video_stream else None,
        error=error_msg,
    )
