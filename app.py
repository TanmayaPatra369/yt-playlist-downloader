"""Desktop GUI application for downloading YouTube playlists as merged MP4s."""

from __future__ import annotations

import ctypes
import os
import queue
import sys
import threading
import tkinter as tk
from pathlib import Path
from tkinter import filedialog, messagebox, ttk
from typing import Any

from checks import (
    DependencyInfo,
    check_all_dependencies,
    default_save_directory,
    format_missing_dependencies_message,
    prepare_save_directory,
)
from downloader import (
    HIGH_QUALITY_CHOICES,
    LOG_FILENAME,
    DownloadOptions,
    DownloadSummary,
    PlaylistEntry,
    PlaylistInfo,
    download_playlist_entries,
    fetch_playlist_metadata,
)
from utils import (
    SelectionError,
    format_duration,
    format_short_duration,
    parse_video_count_or_range,
    setup_logger,
    truncate_text,
    validate_youtube_playlist_url,
)

QUALITY_OPTIONS: tuple[str, ...] = (
    "360p",
    "480p",
    "720p",
    "1080p",
    "1440p",
    "2160p",
    "best",
)


def _enable_windows_dpi_awareness() -> None:
    """Enable crisp scaling on high-DPI Windows displays when available."""
    if sys.platform != "win32":
        return
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(1)
    except (AttributeError, OSError):
        pass


class PlaylistDownloaderApp:
    """Simple Tkinter desktop GUI for selecting and downloading YouTube playlists."""

    def __init__(self, root: tk.Tk, deps: DependencyInfo) -> None:
        self.root = root
        self.deps = deps
        self.ui_queue: queue.Queue[tuple[str, Any]] = queue.Queue()
        self.cancel_event = threading.Event()
        self.is_busy = False

        self.playlist: PlaylistInfo | None = None
        self.video_vars: list[tuple[PlaylistEntry, tk.BooleanVar]] = []

        self.url_var = tk.StringVar()
        self.quality_var = tk.StringVar(value="1080p")
        self.convert_h264_var = tk.BooleanVar(value=False)
        self.count_var = tk.StringVar(value="all")
        self.numbered_var = tk.BooleanVar(value=True)
        self.save_dir_var = tk.StringVar(value=str(default_save_directory()))

        self.summary_var = tk.StringVar(
            value="Enter a playlist link above and click 'Get Details' to load videos."
        )
        self.selected_count_var = tk.StringVar(value="Selected: 0")
        self.progress_var = tk.DoubleVar(value=0.0)
        self.progress_label_var = tk.StringVar(value="Ready.")

        self._configure_window()
        self._build_ui()
        self._on_quality_changed()
        self.root.after(100, self._poll_queue)

    def _configure_window(self) -> None:
        self.root.title("YouTube Playlist MP4 Downloader")
        self.root.geometry("780x740")
        self.root.minsize(680, 600)

        style = ttk.Style(self.root)
        if sys.platform == "win32" and "vista" in style.theme_names():
            style.theme_use("vista")
        elif "clam" in style.theme_names():
            style.theme_use("clam")

        style.configure("Title.TLabel", font=("Segoe UI", 13, "bold"))
        style.configure("Hint.TLabel", foreground="#555555", font=("Segoe UI", 8))
        style.configure("Primary.TButton", font=("Segoe UI", 9, "bold"))

    def _build_ui(self) -> None:
        container = ttk.Frame(self.root, padding=14)
        container.pack(fill=tk.BOTH, expand=True)
        container.columnconfigure(0, weight=1)
        container.rowconfigure(1, weight=1)

        # --- Section 1: 4 Main Options + Save Folder + Details Button ---
        options_frame = ttk.LabelFrame(container, text="Playlist Settings", padding=12)
        options_frame.grid(row=0, column=0, sticky="ew", pady=(0, 10))
        options_frame.columnconfigure(1, weight=1)

        # Option 1: YouTube Playlist Link
        ttk.Label(options_frame, text="1. YouTube Playlist Link:").grid(
            row=0, column=0, sticky="w", padx=(0, 10), pady=4
        )
        url_row = ttk.Frame(options_frame)
        url_row.grid(row=0, column=1, sticky="ew", pady=4)
        url_row.columnconfigure(0, weight=1)
        self.url_entry = ttk.Entry(url_row, textvariable=self.url_var)
        self.url_entry.grid(row=0, column=0, sticky="ew", padx=(0, 6))
        self.paste_btn = ttk.Button(url_row, text="Paste", width=8, command=self._paste_url)
        self.paste_btn.grid(row=0, column=1)

        # Option 2: Video Quality
        ttk.Label(options_frame, text="2. Video Quality:").grid(
            row=1, column=0, sticky="w", padx=(0, 10), pady=4
        )
        quality_row = ttk.Frame(options_frame)
        quality_row.grid(row=1, column=1, sticky="ew", pady=4)
        self.quality_combo = ttk.Combobox(
            quality_row,
            textvariable=self.quality_var,
            values=QUALITY_OPTIONS,
            state="readonly",
            width=10,
        )
        self.quality_combo.grid(row=0, column=0, sticky="w")
        self.quality_combo.bind("<<ComboboxSelected>>", lambda _e: self._on_quality_changed())

        self.h264_check = ttk.Checkbutton(
            quality_row,
            text="Convert VP9/AV1 to H.264 (slower, more compatible)",
            variable=self.convert_h264_var,
        )
        self.h264_check.grid(row=0, column=1, sticky="w", padx=(12, 0))
        self.quality_hint = ttk.Label(
            quality_row,
            text="1080p & below prefers H.264 + AAC",
            style="Hint.TLabel",
        )
        self.quality_hint.grid(row=1, column=0, columnspan=2, sticky="w", pady=(2, 0))

        # Option 3: Number of Videos
        ttk.Label(options_frame, text="3. Number of Videos:").grid(
            row=2, column=0, sticky="w", padx=(0, 10), pady=4
        )
        count_row = ttk.Frame(options_frame)
        count_row.grid(row=2, column=1, sticky="ew", pady=4)
        count_row.columnconfigure(1, weight=1)
        self.count_entry = ttk.Entry(count_row, textvariable=self.count_var, width=18)
        self.count_entry.grid(row=0, column=0, sticky="w", padx=(0, 8))
        ttk.Label(
            count_row,
            text='Enter "all", a count like "5" (first 5), or range like "1-5,8"',
            style="Hint.TLabel",
        ).grid(row=0, column=1, sticky="w")

        # Option 4: Numbered Filenames
        ttk.Label(options_frame, text="4. File Naming:").grid(
            row=3, column=0, sticky="w", padx=(0, 10), pady=4
        )
        self.numbered_check = ttk.Checkbutton(
            options_frame,
            text="Number filenames by playlist position (e.g. 01 - Video Title.mp4)",
            variable=self.numbered_var,
        )
        self.numbered_check.grid(row=3, column=1, sticky="w", pady=4)

        # Save folder row
        ttk.Label(options_frame, text="Save Folder:").grid(
            row=4, column=0, sticky="w", padx=(0, 10), pady=4
        )
        folder_row = ttk.Frame(options_frame)
        folder_row.grid(row=4, column=1, sticky="ew", pady=4)
        folder_row.columnconfigure(0, weight=1)
        self.save_dir_entry = ttk.Entry(folder_row, textvariable=self.save_dir_var)
        self.save_dir_entry.grid(row=0, column=0, sticky="ew", padx=(0, 6))
        self.browse_btn = ttk.Button(
            folder_row, text="Browse...", width=10, command=self._browse_folder
        )
        self.browse_btn.grid(row=0, column=1, padx=(0, 4))
        self.open_folder_btn = ttk.Button(
            folder_row, text="Open", width=7, command=self._open_save_folder
        )
        self.open_folder_btn.grid(row=0, column=2)

        # Get Details button
        details_row = ttk.Frame(options_frame)
        details_row.grid(row=5, column=0, columnspan=2, sticky="ew", pady=(8, 0))
        self.details_btn = ttk.Button(
            details_row,
            text="Get Details",
            style="Primary.TButton",
            command=self._start_fetch_details,
            width=18,
        )
        self.details_btn.pack(side=tk.LEFT)
        ttk.Label(
            details_row,
            text="Extracts playlist videos so you can check/uncheck what to download.",
            style="Hint.TLabel",
        ).pack(side=tk.LEFT, padx=(10, 0))

        # --- Section 2: Video Checklist ---
        list_frame = ttk.LabelFrame(container, text="Videos in Playlist", padding=10)
        list_frame.grid(row=1, column=0, sticky="nsew", pady=(0, 10))
        list_frame.columnconfigure(0, weight=1)
        list_frame.rowconfigure(2, weight=1)

        ttk.Label(list_frame, textvariable=self.summary_var, wraplength=720).grid(
            row=0, column=0, sticky="w", pady=(0, 6)
        )

        toolbar = ttk.Frame(list_frame)
        toolbar.grid(row=1, column=0, sticky="ew", pady=(0, 6))
        self.select_all_btn = ttk.Button(
            toolbar, text="Select All", command=self._select_all, state=tk.DISABLED
        )
        self.select_all_btn.pack(side=tk.LEFT, padx=(0, 6))
        self.deselect_all_btn = ttk.Button(
            toolbar, text="Deselect All", command=self._deselect_all, state=tk.DISABLED
        )
        self.deselect_all_btn.pack(side=tk.LEFT)
        ttk.Label(toolbar, textvariable=self.selected_count_var).pack(side=tk.RIGHT)

        # Scrollable checkbox area
        canvas_container = ttk.Frame(list_frame, relief="sunken", borderwidth=1)
        canvas_container.grid(row=2, column=0, sticky="nsew")
        canvas_container.columnconfigure(0, weight=1)
        canvas_container.rowconfigure(0, weight=1)

        self.list_canvas = tk.Canvas(canvas_container, highlightthickness=0, bg="#ffffff")
        self.list_canvas.grid(row=0, column=0, sticky="nsew")
        scrollbar = ttk.Scrollbar(
            canvas_container, orient=tk.VERTICAL, command=self.list_canvas.yview
        )
        scrollbar.grid(row=0, column=1, sticky="ns")
        self.list_canvas.configure(yscrollcommand=scrollbar.set)

        self.checklist_inner = tk.Frame(self.list_canvas, bg="#ffffff")
        self.canvas_window_id = self.list_canvas.create_window(
            (0, 0), window=self.checklist_inner, anchor="nw"
        )
        self.checklist_inner.bind(
            "<Configure>",
            lambda _e: self.list_canvas.configure(scrollregion=self.list_canvas.bbox("all")),
        )
        self.list_canvas.bind(
            "<Configure>",
            lambda e: self.list_canvas.itemconfigure(self.canvas_window_id, width=e.width),
        )
        self.list_canvas.bind("<Enter>", lambda _e: self._bind_mousewheel(True))
        self.list_canvas.bind("<Leave>", lambda _e: self._bind_mousewheel(False))

        # --- Section 3: Download Actions, Progress, and Activity Log ---
        bottom_frame = ttk.Frame(container)
        bottom_frame.grid(row=2, column=0, sticky="ew")
        bottom_frame.columnconfigure(0, weight=1)

        action_row = ttk.Frame(bottom_frame)
        action_row.grid(row=0, column=0, sticky="ew", pady=(0, 6))
        self.download_btn = ttk.Button(
            action_row,
            text="Download Selected",
            style="Primary.TButton",
            command=self._start_download,
            state=tk.DISABLED,
            width=20,
        )
        self.download_btn.pack(side=tk.LEFT)
        self.cancel_btn = ttk.Button(
            action_row,
            text="Cancel",
            command=self._cancel_download,
            state=tk.DISABLED,
            width=12,
        )
        self.cancel_btn.pack(side=tk.LEFT, padx=(8, 0))

        self.progress_bar = ttk.Progressbar(
            bottom_frame, variable=self.progress_var, maximum=100.0
        )
        self.progress_bar.grid(row=1, column=0, sticky="ew", pady=(0, 4))

        ttk.Label(bottom_frame, textvariable=self.progress_label_var).grid(
            row=2, column=0, sticky="w", pady=(0, 6)
        )

        log_box_frame = ttk.Frame(bottom_frame)
        log_box_frame.grid(row=3, column=0, sticky="ew")
        log_box_frame.columnconfigure(0, weight=1)
        self.log_text = tk.Text(
            log_box_frame,
            height=5,
            wrap="word",
            state=tk.DISABLED,
            font=("Segoe UI", 8),
        )
        self.log_text.grid(row=0, column=0, sticky="ew")
        log_scroll = ttk.Scrollbar(
            log_box_frame, orient=tk.VERTICAL, command=self.log_text.yview
        )
        log_scroll.grid(row=0, column=1, sticky="ns")
        self.log_text.configure(yscrollcommand=log_scroll.set)

    def _bind_mousewheel(self, attach: bool) -> None:
        if attach:
            self.list_canvas.bind_all("<MouseWheel>", self._on_mousewheel)
        else:
            self.list_canvas.unbind_all("<MouseWheel>")

    def _on_mousewheel(self, event: tk.Event[Any]) -> None:
        if self.list_canvas.yview() != (0.0, 1.0):
            self.list_canvas.yview_scroll(int(-1 * (event.delta / 120)), "units")

    def _paste_url(self) -> None:
        try:
            text = self.root.clipboard_get().strip()
        except tk.TclError:
            return
        if text:
            self.url_var.set(text)

    def _browse_folder(self) -> None:
        chosen = filedialog.askdirectory(
            title="Select Save Folder",
            initialdir=self.save_dir_var.get() or str(Path.home()),
        )
        if chosen:
            self.save_dir_var.set(chosen)

    def _open_save_folder(self) -> None:
        save_dir, error = prepare_save_directory(self.save_dir_var.get())
        if save_dir is None:
            messagebox.showerror("Save Folder Error", error or "Cannot open folder.")
            return
        if sys.platform == "win32":
            os.startfile(str(save_dir))  # type: ignore[attr-defined]

    def _on_quality_changed(self) -> None:
        quality = self.quality_var.get()
        if quality in HIGH_QUALITY_CHOICES:
            self.h264_check.configure(state=tk.NORMAL)
            self.quality_hint.configure(
                text="Above 1080p, H.264 is usually unavailable (uses VP9/AV1 unless converted)"
            )
        else:
            self.convert_h264_var.set(False)
            self.h264_check.configure(state=tk.DISABLED)
            self.quality_hint.configure(text="1080p & below prefers H.264 + AAC")

    def _append_log(self, line: str) -> None:
        self.log_text.configure(state=tk.NORMAL)
        self.log_text.insert(tk.END, line + "\n")
        self.log_text.see(tk.END)
        self.log_text.configure(state=tk.DISABLED)

    def _set_busy(self, busy: bool, downloading: bool = False) -> None:
        self.is_busy = busy
        input_state = tk.DISABLED if busy else tk.NORMAL
        combo_state = tk.DISABLED if busy else "readonly"

        self.url_entry.configure(state=input_state)
        self.paste_btn.configure(state=input_state)
        self.quality_combo.configure(state=combo_state)
        self.count_entry.configure(state=input_state)
        self.numbered_check.configure(state=input_state)
        self.save_dir_entry.configure(state=input_state)
        self.browse_btn.configure(state=input_state)
        self.details_btn.configure(state=input_state)

        if busy:
            self.h264_check.configure(state=tk.DISABLED)
            self.select_all_btn.configure(state=tk.DISABLED)
            self.deselect_all_btn.configure(state=tk.DISABLED)
            self.download_btn.configure(state=tk.DISABLED)
        else:
            self._on_quality_changed()
            has_items = len(self.video_vars) > 0
            self.select_all_btn.configure(state=tk.NORMAL if has_items else tk.DISABLED)
            self.deselect_all_btn.configure(state=tk.NORMAL if has_items else tk.DISABLED)
            self._update_selected_counter()

        self.cancel_btn.configure(state=tk.NORMAL if downloading else tk.DISABLED)

    def _start_fetch_details(self) -> None:
        url = self.url_var.get().strip()
        is_valid, msg_or_id = validate_youtube_playlist_url(url)
        if not is_valid:
            messagebox.showwarning("Invalid Playlist URL", msg_or_id)
            self.url_entry.focus_set()
            return

        count_raw = self.count_var.get().strip() or "all"
        try:
            parse_video_count_or_range(count_raw, max_index=None)
        except SelectionError as exc:
            messagebox.showwarning("Invalid Number of Videos", str(exc))
            self.count_entry.focus_set()
            return

        self._set_busy(True, downloading=False)
        self.progress_var.set(0.0)
        self.progress_label_var.set("Fetching playlist details...")
        self._append_log("Fetching playlist details...")

        thread = threading.Thread(
            target=self._fetch_details_worker,
            args=(url, count_raw),
            daemon=True,
        )
        thread.start()

    def _fetch_details_worker(self, url: str, count_raw: str) -> None:
        try:
            playlist = fetch_playlist_metadata(url, self.deps.deno)
        except RuntimeError as exc:
            self.ui_queue.put(("details_err", str(exc)))
            return
        self.ui_queue.put(("details_ok", (playlist, count_raw)))

    def _populate_video_checklist(
        self,
        playlist: PlaylistInfo,
        preselected: set[int],
    ) -> None:
        for child in self.checklist_inner.winfo_children():
            child.destroy()
        self.video_vars.clear()

        pad = max(2, len(str(max(1, playlist.total_videos))))
        for entry in playlist.entries:
            is_available = entry.unavailable_reason is None
            var = tk.BooleanVar(
                value=(is_available and entry.position in preselected)
            )
            dur_str = format_short_duration(entry.duration)
            if is_available:
                label = f"{entry.position:0{pad}d}. {entry.title}  ({dur_str})"
            else:
                label = (
                    f"{entry.position:0{pad}d}. {entry.title}  "
                    f"[Unavailable: {entry.unavailable_reason}]"
                )

            cb = tk.Checkbutton(
                self.checklist_inner,
                text=label,
                variable=var,
                anchor="w",
                justify="left",
                bg="#ffffff",
                activebackground="#f0f4ff",
                command=self._update_selected_counter,
                wraplength=680,
                state=tk.NORMAL if is_available else tk.DISABLED,
            )
            cb.pack(fill=tk.X, anchor="w", padx=6, pady=1)
            self.video_vars.append((entry, var))

        self.list_canvas.yview_moveto(0.0)
        self._update_selected_counter()

    def _select_all(self) -> None:
        for entry, var in self.video_vars:
            if entry.unavailable_reason is None:
                var.set(True)
        self._update_selected_counter()

    def _deselect_all(self) -> None:
        for _entry, var in self.video_vars:
            var.set(False)
        self._update_selected_counter()

    def _update_selected_counter(self) -> None:
        total_avail = sum(1 for e, _v in self.video_vars if e.unavailable_reason is None)
        chosen = sum(1 for e, v in self.video_vars if e.unavailable_reason is None and v.get())
        self.selected_count_var.set(f"Selected: {chosen} / {total_avail} available")
        if not self.is_busy:
            self.download_btn.configure(state=tk.NORMAL if chosen > 0 else tk.DISABLED)

    def _start_download(self) -> None:
        if self.playlist is None:
            return

        selected_entries = [
            entry for entry, var in self.video_vars if var.get()
        ]
        if not selected_entries:
            messagebox.showinfo(
                "No Videos Selected",
                "Please check at least one video to download.",
            )
            return

        save_dir, error = prepare_save_directory(self.save_dir_var.get())
        if save_dir is None:
            messagebox.showerror("Save Folder Error", error or "Invalid save folder.")
            return

        options = DownloadOptions(
            quality=self.quality_var.get(),
            convert_to_h264=self.convert_h264_var.get(),
            save_dir=save_dir,
            numbered_filenames=self.numbered_var.get(),
        )

        self.cancel_event.clear()
        self._set_busy(True, downloading=True)
        self.progress_var.set(0.0)
        self.progress_label_var.set(f"Starting download of {len(selected_entries)} video(s)...")
        self._append_log(
            f"Downloading {len(selected_entries)} video(s) to {save_dir} ({options.quality})..."
        )

        thread = threading.Thread(
            target=self._download_worker,
            args=(self.playlist, selected_entries, options),
            daemon=True,
        )
        thread.start()

    def _download_worker(
        self,
        playlist: PlaylistInfo,
        selected_entries: list[PlaylistEntry],
        options: DownloadOptions,
    ) -> None:
        logger = setup_logger(options.save_dir / LOG_FILENAME)
        summary = download_playlist_entries(
            playlist=playlist,
            selected_entries=selected_entries,
            options=options,
            deps=self.deps,
            logger=logger,
            cancel_event=self.cancel_event,
            on_progress=lambda idx, total, title, pct, spd, eta, phase: self.ui_queue.put(
                ("progress", (idx, total, title, pct, spd, eta, phase))
            ),
            on_status=lambda msg: self.ui_queue.put(("status", msg)),
        )
        self.ui_queue.put(("download_done", (summary, options.save_dir)))

    def _cancel_download(self) -> None:
        if not self.cancel_event.is_set():
            self.cancel_event.set()
            self.cancel_btn.configure(state=tk.DISABLED)
            self.progress_label_var.set("Cancelling... finishing current step cleanly.")
            self._append_log("Cancelling download...")

    def _poll_queue(self) -> None:
        while True:
            try:
                event_type, payload = self.ui_queue.get_nowait()
            except queue.Empty:
                break

            if event_type == "details_err":
                self._set_busy(False)
                self.progress_label_var.set("Failed to load playlist.")
                self._append_log(f"Error: {payload}")
                messagebox.showerror("Playlist Error", str(payload))

            elif event_type == "details_ok":
                playlist, count_raw = payload
                self.playlist = playlist

                try:
                    indices = parse_video_count_or_range(
                        count_raw, max_index=playlist.total_videos
                    )
                    preselected = set(indices or [])
                except SelectionError as exc:
                    preselected = {
                        e.position
                        for e in playlist.entries
                        if e.unavailable_reason is None
                    }
                    messagebox.showwarning(
                        "Selection Adjusted",
                        f"{exc}\n\nAll available videos have been checked instead — "
                        "you can adjust the checkboxes below.",
                    )

                total_dur = sum(
                    e.duration for e in playlist.entries if e.duration is not None
                )
                self.summary_var.set(
                    f"Playlist: {playlist.title}   |   "
                    f"Total: {playlist.total_videos} videos   |   "
                    f"Duration: {format_duration(total_dur if total_dur > 0 else None)}"
                )
                self._populate_video_checklist(playlist, preselected)
                self._set_busy(False)
                self.progress_label_var.set(
                    "Playlist loaded. Check the videos you want and click 'Download Selected'."
                )
                self._append_log(
                    f"Loaded '{playlist.title}' ({playlist.total_videos} videos)."
                )

            elif event_type == "progress":
                idx, total, title, pct, spd, eta, phase = payload
                self.progress_var.set(pct)
                short_title = truncate_text(title, 36)
                self.progress_label_var.set(
                    f"[{idx}/{total}] {short_title} | {phase}: {pct:5.1f}% | {spd} | ETA {eta}"
                )

            elif event_type == "status":
                self._append_log(str(payload))

            elif event_type == "download_done":
                summary, save_dir = payload
                self._set_busy(False)
                self.progress_var.set(100.0 if not summary.interrupted else 0.0)
                status_word = "Cancelled" if summary.interrupted else "Finished"
                report = (
                    f"{status_word} — Downloaded: {len(summary.downloaded)}, "
                    f"Skipped: {len(summary.skipped)}, Failed: {len(summary.failed)}"
                )
                self.progress_label_var.set(report)
                self._append_log(report)
                self._append_log(f"Log saved to: {save_dir / LOG_FILENAME}")

                detail_lines = [report, f"\nSaved to: {save_dir}"]
                if summary.skipped:
                    detail_lines.append("\nSkipped:")
                    for item in summary.skipped[:8]:
                        detail_lines.append(f"  • #{item.position} {item.title}: {item.reason}")
                if summary.failed:
                    detail_lines.append("\nFailed:")
                    for item in summary.failed[:8]:
                        detail_lines.append(f"  • #{item.position} {item.title}: {item.reason}")

                messagebox.showinfo(f"Download {status_word}", "\n".join(detail_lines))

        self.root.after(100, self._poll_queue)


def main() -> None:
    """Application entry point."""
    _enable_windows_dpi_awareness()
    root = tk.Tk()

    deps, missing = check_all_dependencies()
    if deps is None:
        root.withdraw()
        messagebox.showerror(
            "Missing Dependencies",
            format_missing_dependencies_message(missing),
        )
        root.destroy()
        sys.exit(1)

    PlaylistDownloaderApp(root, deps)
    root.mainloop()


if __name__ == "__main__":
    main()
