# PlayFetch Download Website

Modern static landing & download page for `YouTubePlaylistDownloader.exe`.

## Preview Locally (with working `.exe` download)

Serve the parent `yt-playlist-downloader-2` folder so `../dist/YouTubePlaylistDownloader.exe` resolves cleanly:

```powershell
cd C:\Users\tanma\.gemini\antigravity\scratch\yt-playlist-downloader-2
python -m http.server 8000
```

Then open: `http://localhost:8000/website/`

## Deploy Publicly for Everyone (Free)

1. Host `YouTubePlaylistDownloader.exe` (and optionally a zipped `-BundleTools` portable folder) on **GitHub Releases** (free, supports large files up to 2 GB).
2. Update the download URLs in [config.js](config.js):
   ```js
   exeUrl: "https://github.com/<you>/<repo>/releases/download/v2.0.0/YouTubePlaylistDownloader.exe",
   portableZipUrl: "https://github.com/<you>/<repo>/releases/download/v2.0.0/YouTubePlaylistDownloader-Portable.zip",
   ```
3. Deploy the `website/` folder to **GitHub Pages**, **Netlify**, **Vercel**, or **Cloudflare Pages**.
