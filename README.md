# OW VOD Slicer

Overwatch VOD Slicer: auto-slice your streams into YouTube-ready clips.

A Tauri 2 desktop app that bundles:

- **frontend/**: React 19 + Vite + Tailwind 4 UI (react-router, TanStack Query)
- **backend/**: Python FastAPI service (SQLite in desktop mode). It handles detection with Claude Vision + OpenCV, slicing with ffmpeg, and YouTube upload.
- **src-tauri/**: Rust shell. It starts the backend on a free localhost port, proxies JSON API calls (`api_request`), stores app settings, and shuts the backend down when the app exits.

## Recovery notes (2026-11-28)

The original repository was lost. This project was rebuilt from the installed v1.26.2 app:

| Part | Source |
|---|---|
| `backend/` | Copied verbatim from `C:\Program Files\OW VOD Slicer\sidecar\backend` (original source files) |
| `src-tauri/src/main.rs`, config | Rewritten from strings left in the compiled `ow-vod-slicer.exe` (commands, env vars, SQL, log messages) |
| `frontend/src/` | Rewritten as readable React from the minified bundle embedded in the exe |
| `recovered/frontend-dist/` | The original compiled UI exactly as extracted, kept for reference/comparison |

One change from the original: `api_request` retries while the backend is still starting up, so the first dashboard load doesn't show "Couldn't reach the server".

## Prerequisites

- Node 20+ and npm
- Rust (stable) with the MSVC toolchain
- Python 3.12 (only needed to build the sidecar from scratch)

## Setup

```powershell
npm install
npm --prefix frontend install

# Assemble src-tauri/sidecar (embedded Python, pip packages, ffmpeg, backend copy).
# Quickest: copy the runtime from an existing install.
powershell -ExecutionPolicy Bypass -File scripts/prepare-sidecar.ps1 -FromInstalled
# Or build it fresh (downloads embeddable Python; needs ffmpeg/ffprobe on PATH):
powershell -ExecutionPolicy Bypass -File scripts/prepare-sidecar.ps1
```

Re-run `prepare-sidecar.ps1` after changing backend code. It always refreshes `sidecar/backend`.

## Run / build

```powershell
npm run dev     # tauri dev: Vite dev server + desktop window
npm run build   # tauri build: release exe + MSI in src-tauri/target/release/bundle/msi
```

The app keeps its data in `%APPDATA%\com.owvodslicer.desktop`: `ow_vod_slicer.db`, `storage/`, `temp/` and `backend.log`.

### Backend only (browser dev)

```powershell
cd backend
$env:DESKTOP_MODE="true"; $env:DATABASE_URL="sqlite+aiosqlite:///./dev.db"; $env:STORAGE_DIR="./storage"; $env:TEMP_DIR="./temp"
$env:EXTRA_ALLOWED_ORIGINS="http://localhost:5173"   # the backend rejects other origins
python desktop_startup.py      # serves http://127.0.0.1:8000
npm --prefix ../frontend run dev   # http://localhost:5173, proxies /api to :8000
```
