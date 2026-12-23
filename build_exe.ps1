<#
.SYNOPSIS
    Build a Windows desktop .exe for YouTube Playlist Downloader using PyInstaller.
.PARAMETER BundleTools
    Optional switch. When passed, builds a portable folder (dist\YouTubePlaylistDownloader\)
    with ffmpeg.exe, ffprobe.exe, and deno.exe copied into bin\ so it runs on PCs without
    FFmpeg or Deno installed.
#>
param(
    [switch]$BundleTools
)

$ErrorActionPreference = "Stop"
$ProjectRoot = Split-Path -Parent $MyInvocation.MyCommand.Path
Set-Location $ProjectRoot

$PythonExe = (Get-Command python -ErrorAction SilentlyContinue).Source
if (-not $PythonExe) {
    $FallbackPython = Join-Path $env:LOCALAPPDATA "Programs\Python\Python312\python.exe"
    if (Test-Path $FallbackPython) {
        $PythonExe = $FallbackPython
    } else {
        throw "Python 3.11+ was not found on PATH."
    }
}

Write-Host "Using Python: $PythonExe"
& $PythonExe -m PyInstaller --version | Out-Null

$CommonArgs = @(
    "-m", "PyInstaller",
    "--noconfirm",
    "--clean",
    "--windowed",
    "--name", "YouTubePlaylistDownloader",
    "--collect-all", "yt_dlp",
    "--collect-all", "yt_dlp_ejs",
    "app.py"
)

if ($BundleTools) {
    $Ffmpeg = (Get-Command ffmpeg -ErrorAction Stop).Source
    $Ffprobe = (Get-Command ffprobe -ErrorAction Stop).Source
    $Deno = (Get-Command deno -ErrorAction Stop).Source

    Write-Host "Building portable folder with bundled ffmpeg, ffprobe, and deno..."
    & $PythonExe @CommonArgs --onedir `
        --add-binary "$Ffmpeg;bin" `
        --add-binary "$Ffprobe;bin" `
        --add-binary "$Deno;bin"

    Write-Host "Build complete: $ProjectRoot\dist\YouTubePlaylistDownloader\YouTubePlaylistDownloader.exe"
} else {
    Write-Host "Building standalone single-file .exe..."
    & $PythonExe @CommonArgs --onefile

    Write-Host "Build complete: $ProjectRoot\dist\YouTubePlaylistDownloader.exe"
}
