# Fast Downloader (`v0.1 Beta`)

> [🇧🇷 Leia em Português](README.pt-BR.md)

A lightweight, multi-connection desktop download manager built in Python (`tkinter` + `requests`) designed to maximize your available bandwidth using parallel HTTP `Range` requests, with a download queue, editable item details, and persistent pause/resume.

## Features
- **Max Bandwidth (Multi-Connection):** Splits files into up to 32 concurrent byte-range connections (default: 16) with automatic fallback to single-stream download when a server does not support `Accept-Ranges`.
- **Download Queue:** Queue multiple files, control how many run concurrently (`1–3`), and monitor progress (`%`), size (`downloaded / total`), speed (`MB/s` and `Mbps`), and estimated time remaining (**ETA**).
- **Persistent Pause & Resume:** Progress is saved per chunk in `queue.json` alongside `.part` files, allowing you to pause, recover from network drops, or close and reopen the app without losing downloaded bytes.
- **Editable Item Details:** Click any item in the queue to inspect and edit its URL, filename, destination folder, and connection count.
- **Smart Link Resolution:** Automatically unwraps common dereferrers (e.g., `href.li/?...`) and follows HTML `<meta http-equiv="Refresh">` redirects.
- **Safe Removal & Directory Access:** Open the item's folder directly from the toolbar, and optionally move files to the Recycle Bin when removing items from the queue.

## Pre-built Release (Windows)
The pre-compiled executable available in **[GitHub Releases](https://github.com/felipe-cale/fast-downloader/releases)** (`FastDownloader-v0.1-beta-win64.zip`) is **for Windows (64-bit)**.

1. Download `FastDownloader-v0.1-beta-win64.zip` from the latest release.
2. Extract it to any folder and run `FastDownloader.exe`.

## Running from Source (Windows / Linux / macOS)

### Requirements
- Python **3.10+** with `tkinter` enabled

### Installation & Run
```bash
git clone https://github.com/felipe-cale/fast-downloader.git
cd fast-downloader
python -m venv .venv
```

Activate the virtual environment:
- **Windows (PowerShell):** `.\.venv\Scripts\Activate.ps1`
- **Linux / macOS:** `source .venv/bin/activate`

Install dependencies and run:
```bash
pip install -r requirements.txt
python app.py
```

## Compiling Standalone Executable (PyInstaller)

### Windows
```powershell
pyinstaller --noconfirm --onefile --windowed --name FastDownloader app.py
```
Output: `dist/FastDownloader.exe`

### Linux
> Make sure `python3-tk` is installed on your distribution (e.g. `sudo apt install python3-tk` on Ubuntu/Debian).
```bash
pyinstaller --noconfirm --onefile --windowed --name FastDownloader app.py
```
Output: `dist/FastDownloader`

### macOS
> Make sure Python includes Tk support (e.g. `brew install python-tk` if using Homebrew Python).
```bash
pyinstaller --noconfirm --onefile --windowed --name FastDownloader app.py
```
Output: `dist/FastDownloader.app` (and `dist/FastDownloader`)

---
**By Calé** | `v0.1 Beta` | [github.com/felipe-cale/fast-downloader](https://github.com/felipe-cale/fast-downloader)
