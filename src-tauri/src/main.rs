// OW VOD Slicer — Tauri desktop shell.
//
// Reconstructed from the v1.26.2 binary. The shell's job is small:
//   1. Pick a free localhost port and launch the bundled Python (FastAPI)
//      backend from `sidecar/` with the env vars it expects.
//   2. Expose a few commands to the UI: `get_backend_url`, `api_request`
//      (a JSON proxy to the backend), and `db_*_setting` helpers that read
//      and write the `app_settings` table in the shared SQLite database.
//   3. Shut the backend process tree down when the app exits.
#![cfg_attr(not(debug_assertions), windows_subsystem = "windows")]

use std::fs::OpenOptions;
use std::net::TcpListener;
use std::path::{Path, PathBuf};
use std::process::{Child, Command, Stdio};
use std::sync::Mutex;
use std::time::{Duration, Instant};

use rusqlite::{params, Connection, OptionalExtension};
use serde_json::Value;
use tauri::{AppHandle, Manager, RunEvent, State};

#[cfg(windows)]
use std::os::windows::process::CommandExt;
#[cfg(windows)]
const CREATE_NO_WINDOW: u32 = 0x0800_0000;

const DB_FILE: &str = "ow_vod_slicer.db";

struct BackendPort(u16);
struct BackendProcess(Mutex<Option<Child>>);

// ── Helpers ──────────────────────────────────────────────────────────────

fn pick_free_port() -> Result<u16, String> {
    TcpListener::bind("127.0.0.1:0")
        .and_then(|l| l.local_addr())
        .map(|a| a.port())
        .map_err(|_| "No free TCP port available".to_string())
}

fn app_data_dir(app: &AppHandle) -> Result<PathBuf, String> {
    app.path()
        .app_data_dir()
        .map_err(|_| "Failed to get app data dir".to_string())
}

fn db_path(app: &AppHandle) -> Result<PathBuf, String> {
    Ok(app_data_dir(app)?.join(DB_FILE))
}

fn open_db(app: &AppHandle) -> Result<Connection, String> {
    let path = db_path(app)?;
    if let Some(parent) = path.parent() {
        let _ = std::fs::create_dir_all(parent);
    }
    Connection::open(&path).map_err(|e| format!("Failed to open DB: {e}"))
}

fn ensure_settings_table(conn: &Connection) -> Result<(), String> {
    conn.execute(
        "CREATE TABLE IF NOT EXISTS app_settings (
            key VARCHAR(100) PRIMARY KEY,
            value TEXT NOT NULL,
            updated_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP
        )",
        [],
    )
    .map(|_| ())
    .map_err(|e| format!("Failed to create table: {e}"))
}

/// Locate the sidecar directory: bundled resources first, then the repo
/// layout (`src-tauri/sidecar`) when running `tauri dev`.
fn sidecar_dir(app: &AppHandle) -> Option<PathBuf> {
    let mut candidates = Vec::new();
    if let Ok(res) = app.path().resource_dir() {
        candidates.push(res.join("sidecar"));
    }
    candidates.push(PathBuf::from(env!("CARGO_MANIFEST_DIR")).join("sidecar"));
    candidates.into_iter().find(|p| p.is_dir())
}

fn find_python(sidecar: Option<&Path>) -> PathBuf {
    if let Some(dir) = sidecar {
        let win = dir.join("python").join("python.exe");
        if win.exists() {
            return win;
        }
        let unix = dir.join("python").join("bin").join("python3");
        if unix.exists() {
            return unix;
        }
    }
    PathBuf::from(if cfg!(windows) { "python" } else { "python3" })
}

/// Backend source: bundled `sidecar/backend`, else `<repo>/backend`.
fn find_backend_dir(sidecar: Option<&Path>) -> Result<PathBuf, String> {
    if let Some(dir) = sidecar {
        let b = dir.join("backend");
        if b.join("desktop_startup.py").exists() {
            return Ok(b);
        }
    }
    let repo_backend = PathBuf::from(env!("CARGO_MANIFEST_DIR")).join("..").join("backend");
    if repo_backend.join("desktop_startup.py").exists() {
        return Ok(repo_backend);
    }
    let cwd = std::env::current_dir().map_err(|_| "Failed to get cwd".to_string())?;
    for c in [cwd.join("backend"), cwd.join("..").join("backend")] {
        if c.join("desktop_startup.py").exists() {
            return Ok(c);
        }
    }
    Err("Could not find backend directory".into())
}

/// SQLAlchemy wants forward slashes in sqlite URLs on Windows.
fn to_url_path(p: &Path) -> String {
    p.to_string_lossy().replace('\\', "/")
}

// ── Backend lifecycle ────────────────────────────────────────────────────

fn start_backend(app: &AppHandle, port: u16) -> Result<Child, String> {
    let sidecar = sidecar_dir(app);
    let python = find_python(sidecar.as_deref());
    let backend_dir = find_backend_dir(sidecar.as_deref())?;
    let data_dir = app_data_dir(app)?;
    let storage_dir = data_dir.join("storage");
    let temp_dir = data_dir.join("temp");
    let db_file = data_dir.join(DB_FILE);
    for d in [&data_dir, &storage_dir, &temp_dir] {
        let _ = std::fs::create_dir_all(d);
    }
    let database_url = format!("sqlite+aiosqlite:///{}", to_url_path(&db_file));

    println!("[Tauri] Starting backend on port {port}");
    println!("[Tauri] Python: {}", python.display());
    println!("[Tauri] Backend dir: {}", backend_dir.display());
    println!("[Tauri] App data: {}", data_dir.display());
    println!("[Tauri] Database: {}", db_file.display());
    println!("[Tauri] DATABASE_URL: {database_url}");

    let mut cmd = Command::new(&python);
    cmd.arg(backend_dir.join("desktop_startup.py"))
        .current_dir(&backend_dir)
        .env("DESKTOP_MODE", "true")
        .env("DATABASE_URL", &database_url)
        .env("STORAGE_DIR", to_url_path(&storage_dir))
        .env("TEMP_DIR", to_url_path(&temp_dir))
        .env("BACKEND_PORT", port.to_string())
        .stdin(Stdio::null());

    // The backend only accepts requests from the app's own origins. During
    // `tauri dev` the webview loads the Vite dev server, so allow it too.
    if cfg!(debug_assertions) {
        cmd.env("EXTRA_ALLOWED_ORIGINS", "http://localhost:5173");
    }

    if let Some(dir) = sidecar.as_deref() {
        let pkgs = dir.join("python-packages/");
        if pkgs.exists() {
            cmd.env("PYTHONPATH", pkgs);
        }
        let ffmpeg_dir = dir.join("ffmpeg");
        if ffmpeg_dir.is_dir() {
            let path = std::env::var_os("PATH").unwrap_or_default();
            let mut paths = vec![ffmpeg_dir.clone()];
            paths.extend(std::env::split_paths(&path));
            if let Ok(joined) = std::env::join_paths(paths) {
                cmd.env("PATH", joined);
            }
            println!("[Tauri] FFmpeg dir: {}", ffmpeg_dir.display());
        } else {
            println!("[Tauri] FFmpeg dir not found, using system PATH");
        }
    } else {
        println!("[Tauri] FFmpeg dir not found, using system PATH");
    }

    let log_path = data_dir.join("backend.log");
    let log = OpenOptions::new()
        .create(true)
        .write(true)
        .truncate(true)
        .open(&log_path)
        .map_err(|e| format!("Cannot create backend log file: {e}"))?;
    let log_err = log
        .try_clone()
        .map_err(|e| format!("Cannot clone backend log file handle: {e}"))?;
    println!("[Tauri] Backend log: {}", log_path.display());
    cmd.stdout(Stdio::from(log)).stderr(Stdio::from(log_err));

    #[cfg(windows)]
    cmd.creation_flags(CREATE_NO_WINDOW);

    let child = cmd
        .spawn()
        .map_err(|e| format!("Failed to start Python backend: {e}. Is Python installed?"))?;
    println!("[Tauri] Backend process started (PID: {})", child.id());
    Ok(child)
}

fn stop_backend(state: &BackendProcess) {
    let Some(mut child) = state.0.lock().ok().and_then(|mut g| g.take()) else {
        return;
    };
    let pid = child.id();
    println!("[Tauri] Shutting down backend (PID: {pid})");

    // Ask Windows to end the whole tree (uvicorn + worker processes).
    #[cfg(windows)]
    {
        let _ = Command::new("taskkill")
            .args(["/PID", &pid.to_string(), "/T"])
            .creation_flags(CREATE_NO_WINDOW)
            .status();
    }

    let started = Instant::now();
    while started.elapsed() < Duration::from_secs(3) {
        match child.try_wait() {
            Ok(Some(status)) => {
                println!("[Tauri] Backend exited (status: {status}) after {:?}", started.elapsed());
                return;
            }
            Ok(None) => std::thread::sleep(Duration::from_millis(100)),
            Err(e) => {
                println!("[Tauri] Error checking backend status: {e}");
                break;
            }
        }
    }
    println!("[Tauri] Backend didn't exit in 3s, force killing");
    #[cfg(windows)]
    {
        let _ = Command::new("taskkill")
            .args(["/F", "/PID", &pid.to_string(), "/T"])
            .creation_flags(CREATE_NO_WINDOW)
            .status();
    }
    let _ = child.kill();
    let _ = child.wait();
    println!("[Tauri] Backend force-terminated");
}

// ── Commands ─────────────────────────────────────────────────────────────

#[tauri::command]
fn get_backend_url(port: State<'_, BackendPort>) -> String {
    format!("http://127.0.0.1:{}", port.0)
}

/// Proxy a JSON request to the backend. `path` already includes `/api`.
/// Errors come back as a JSON string `{detail, status}` the UI parses.
#[tauri::command]
async fn api_request(
    port: State<'_, BackendPort>,
    method: String,
    path: String,
    body: Option<String>,
) -> Result<Value, String> {
    let url = format!("http://127.0.0.1:{}{}", port.0, path);
    let client = reqwest::Client::new();
    let method = match method.to_uppercase().as_str() {
        m @ ("GET" | "POST" | "PUT" | "PATCH" | "DELETE") => reqwest::Method::from_bytes(m.as_bytes()).unwrap(),
        other => return Err(format!("Unsupported method: {other}")),
    };

    // The UI fires its first queries before Python has finished booting.
    // While the backend isn't accepting connections yet, keep retrying
    // briefly instead of surfacing "Couldn't reach the server".
    let started = Instant::now();
    let resp = loop {
        let mut req = client.request(method.clone(), &url);
        if let Some(b) = &body {
            req = req.header("Content-Type", "application/json").body(b.clone());
        }
        match req.send().await {
            Ok(r) => break r,
            Err(e) if e.is_connect() && started.elapsed() < Duration::from_secs(30) => {
                tokio::time::sleep(Duration::from_millis(250)).await;
            }
            Err(e) => {
                return Err(serde_json::json!({ "detail": format!("Request failed: {e}"), "status": 0 }).to_string())
            }
        }
    };
    let status = resp.status();
    let text = resp
        .text()
        .await
        .map_err(|e| serde_json::json!({ "detail": format!("Read body failed: {e}"), "status": status.as_u16() }).to_string())?;
    let parsed: Value = if text.is_empty() {
        Value::Null
    } else {
        serde_json::from_str(&text).unwrap_or(Value::String(text))
    };
    if status.is_success() {
        Ok(parsed)
    } else {
        let detail = parsed
            .get("detail")
            .cloned()
            .unwrap_or_else(|| Value::String(status.canonical_reason().unwrap_or("Error").to_string()));
        Err(serde_json::json!({ "detail": detail, "status": status.as_u16(), "data": parsed }).to_string())
    }
}

#[tauri::command]
fn db_save_setting(app: AppHandle, key: String, value: String) -> Result<String, String> {
    println!("[Tauri] db_save_setting: key={key}");
    let conn = open_db(&app)?;
    ensure_settings_table(&conn)?;
    conn.execute(
        "INSERT INTO app_settings (key, value, updated_at) VALUES (?1, ?2, datetime('now'))
         ON CONFLICT(key) DO UPDATE SET value = ?2, updated_at = datetime('now')",
        params![key, value],
    )
    .map_err(|e| format!("Failed to upsert: {e}"))?;
    let stored: String = conn
        .query_row("SELECT value FROM app_settings WHERE key = ?1", params![key], |r| r.get(0))
        .map_err(|e| format!("Verify read failed: {e}"))?;
    println!("[Tauri] db_save_setting: wrote and verified key={key}, len={}", stored.len());
    Ok(format!("Saved {key} (len={})", stored.len()))
}

#[tauri::command]
fn db_load_setting(app: AppHandle, key: String) -> Result<Option<String>, String> {
    let conn = open_db(&app)?;
    ensure_settings_table(&conn)?;
    conn.query_row("SELECT value FROM app_settings WHERE key = ?1", params![key], |r| r.get(0))
        .optional()
        .map_err(|e| format!("Read failed: {e}"))
}

#[tauri::command]
fn db_delete_setting(app: AppHandle, key: String) -> Result<String, String> {
    let conn = open_db(&app)?;
    ensure_settings_table(&conn)?;
    conn.execute("DELETE FROM app_settings WHERE key = ?1", params![key])
        .map_err(|e| format!("Delete failed: {e}"))?;
    Ok(format!("Deleted {key}"))
}

#[tauri::command]
fn db_list_settings(app: AppHandle) -> Result<Vec<(String, String)>, String> {
    let conn = open_db(&app)?;
    ensure_settings_table(&conn)?;
    let mut stmt = conn
        .prepare("SELECT key, value FROM app_settings")
        .map_err(|e| format!("Prepare failed: {e}"))?;
    let rows = stmt
        .query_map([], |r| Ok((r.get::<_, String>(0)?, r.get::<_, String>(1)?)))
        .map_err(|e| format!("Query failed: {e}"))?;
    rows.collect::<Result<Vec<_>, _>>()
        .map_err(|e| format!("Row read failed: {e}"))
}

// ── Entry point ──────────────────────────────────────────────────────────

fn main() {
    let port = pick_free_port().expect("No free TCP port available");

    let app = tauri::Builder::default()
        .plugin(tauri_plugin_shell::init())
        .plugin(tauri_plugin_dialog::init())
        .plugin(tauri_plugin_fs::init())
        .plugin(tauri_plugin_process::init())
        .manage(BackendPort(port))
        .manage(BackendProcess(Mutex::new(None)))
        .setup(move |app| {
            let handle = app.handle().clone();
            match start_backend(&handle, port) {
                Ok(child) => {
                    *app.state::<BackendProcess>().0.lock().unwrap() = Some(child);
                }
                Err(e) => eprintln!("[Tauri] {e}"),
            }
            Ok(())
        })
        .invoke_handler(tauri::generate_handler![
            get_backend_url,
            api_request,
            db_save_setting,
            db_load_setting,
            db_delete_setting,
            db_list_settings
        ])
        .build(tauri::generate_context!())
        .expect("error while building tauri application");

    app.run(|handle, event| {
        if let RunEvent::Exit = event {
            stop_backend(&handle.state::<BackendProcess>());
        }
    });
}
