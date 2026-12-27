# YouTube Playlist MP4 Downloader (Desktop GUI)

A simple Windows desktop app (with `.exe` packaging) for downloading YouTube playlists as merged MP4 files.
**Link: https://tanmayapatra369.github.io/yt-playlist-downloader**

## Features

- **Simple 4-option setup**:
  1. **YouTube Playlist Link** (with 1-click **Paste** button)
  2. **Video Quality** (`360p` / `480p` / `720p` / `1080p` / `1440p` / `2160p` / `best`, with optional H.264 conversion for >1080p)
  3. **Number of Videos** (`all`, a count like `5` for the first 5 videos, or a range like `1-5,8`)
  4. **File Naming** (numbered by playlist position by default, e.g. `01 - Video Title.mp4`)
- **Get Details & Checkbox Selector**:
  - Fetches playlist metadata without downloading videos.
  - Displays all videos in a scrollable checklist so you can check/uncheck individual videos before downloading.
- **Reliable Downloads**:
  - Merges video + audio into `.mp4`, verifies both streams with `ffprobe`, retries network errors up to 3 times, skips private/deleted/age-restricted/region-blocked videos with reasons, resumes partial downloads, tracks completed videos in `download_archive.txt`, and writes `playlist_downloader.log`.

---

## Running from Source

```powershell
pip install -r requirements.txt
python app.py
```

Run offline tests:

```powershell
pytest
```

---

## Building the `.exe`

### Option A: Single-file `.exe` (requires `ffmpeg`, `ffprobe`, and `deno` installed on the user's PC, or placed in a `bin\` folder beside the `.exe`)

```powershell
powershell -ExecutionPolicy Bypass -File .\build_exe.ps1
```

Output: `dist\YouTubePlaylistDownloader.exe`

### Option B: Portable self-contained folder (bundles `ffmpeg.exe`, `ffprobe.exe`, and `deno.exe` inside `bin\` for sharing with anyone)

```powershell
powershell -ExecutionPolicy Bypass -File .\build_exe.ps1 -BundleTools
```

Output: `dist\YouTubePlaylistDownloader\YouTubePlaylistDownloader.exe` — zip the `dist\YouTubePlaylistDownloader` folder to share with others so they don't need to install Python, FFmpeg, or Deno.
