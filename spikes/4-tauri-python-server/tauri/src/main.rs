// Interpreter picker and server lifetime. Throwaway spike code.
// SPIKE_AUTO (JSON) makes the page run one scenario by itself and write what happened to files.
#![windows_subsystem = "windows"]
mod python;
mod server;
mod tree;

use serde_json::{json, Value};
use std::path::PathBuf;
use std::sync::{mpsc, Mutex};
use tauri::{AppHandle, Manager, RunEvent, State, WebviewWindow};
use tauri_plugin_dialog::DialogExt;
use tauri_plugin_updater::UpdaterExt;

#[derive(Default)]
struct Current(Mutex<Option<server::Server>>);

fn auto_config() -> Value {
    std::env::var("SPIKE_AUTO").ok().and_then(|t| serde_json::from_str(&t).ok()).unwrap_or(Value::Null)
}

fn write(name: &str, value: &Value) {
    if let Some(folder) = auto_config()["out"].as_str() {
        let target = PathBuf::from(folder).join(name);
        let _ = std::fs::write(target.with_extension("tmp"), value.to_string());
        let _ = std::fs::rename(target.with_extension("tmp"), target);
    }
}

#[tauri::command]
fn auto() -> Value {
    auto_config()
}

#[tauri::command]
fn report(name: String, value: Value) {
    write(&name, &value);
}

#[tauri::command]
fn go() -> bool {
    auto_config()["out"].as_str().is_some_and(|f| PathBuf::from(f).join("go").exists())
}

// `async` makes Tauri run a command off the main thread, so the window stays responsive.
#[tauri::command(async)]
fn list_interpreters(project: PathBuf) -> Vec<python::Interpreter> {
    python::list(&project)
}

#[tauri::command(async)]
fn browse(app: AppHandle) -> Option<python::Interpreter> {
    let file = app.dialog().file().set_title("Choose a Python interpreter").blocking_pick_file()?;
    Some(python::probe(&file.into_path().ok()?))
}

#[tauri::command(async)]
fn create_venv(base: PathBuf, folder: PathBuf, package: String) -> Result<python::Interpreter, String> {
    python::create(&base, &folder, &package)
}

#[tauri::command(async)]
fn start(app: AppHandle, current: State<Current>, python: PathBuf, args: Vec<String>, cwd: PathBuf) -> Result<u16, Value> {
    let mut slot = current.0.lock().unwrap();
    if let Some(mut old) = slot.take() {
        old.stop();
    }
    let (sender, receiver) = mpsc::channel();
    app.run_on_main_thread(move || {
        let _ = sender.send(server::Server::spawn(&python, &args, &cwd));
    }).map_err(|e| json!(e.to_string()))?;
    let mut server = receiver.recv().map_err(|e| json!(e.to_string()))?.map_err(|e| json!(e.to_string()))?;
    let port = server.wait_ready().map_err(|exit| json!(exit))?;
    *slot = Some(server);
    Ok(port)
}

#[tauri::command(async)]
fn exited(current: State<Current>) -> Option<server::Exit> {
    current.0.lock().unwrap().as_mut()?.exited()
}

#[tauri::command(async)]
fn stop(current: State<Current>) -> Option<server::Exit> {
    current.0.lock().unwrap().take().map(|mut s| s.stop())
}

#[tauri::command]
fn close(window: WebviewWindow) {
    let _ = window.close(); // same path as the window's X button
}

#[tauri::command]
fn quit(app: AppHandle) {
    app.exit(0);
}

#[tauri::command]
fn version(app: AppHandle) -> Value {
    json!({ "version": app.package_info().version.to_string(), "pid": std::process::id() })
}

/// Stops the server, if any. Called on every way out of the app.
fn stop_server(app: &AppHandle) {
    if let Some(mut server) = app.state::<Current>().0.lock().unwrap().take() {
        let name = if auto_config()["update"].is_null() { "stopped.json".into() } else { format!("stopped-{}.json", app.package_info().version) };
        write(&name, &json!(server.stop()));
    }
}

/// Returns None if there is nothing newer. After an update it doesn't return: the app restarts.
#[tauri::command]
async fn update(app: AppHandle, url: String) -> Result<Option<String>, String> {
    let handle = app.clone();
    let updater = app.updater_builder()
        .endpoints(vec![url.parse().map_err(|_| "bad address")?]).map_err(|e| e.to_string())?
        // On Windows, `install` ends the app abruptly: RunEvent::Exit is never sent.
        .on_before_exit(move || {
            if std::env::var_os("SPIKE_NAIVE").is_none() {
                stop_server(&handle);
            }
            handle.cleanup_before_exit();
        })
        .build().map_err(|e| e.to_string())?;
    let Some(update) = updater.check().await.map_err(|e| e.to_string())? else { return Ok(None) };
    let bytes = update.download(|_, _| {}, || {}).await.map_err(|e| e.to_string())?; // also checks the signature
    update.install(bytes).map_err(|e| e.to_string())?;
    app.restart(); // only reached on Linux
}

fn main() {
    tauri::Builder::default()
        .plugin(tauri_plugin_dialog::init())
        .plugin(tauri_plugin_updater::Builder::new().build())
        .manage(Current::default())
        .invoke_handler(tauri::generate_handler![
            auto, report, go, list_interpreters, browse, create_venv, start, exited, stop, close, quit, version, update])
        .build(tauri::generate_context!())
        .expect("tauri failed")
        .run(|app, event| {
            // Sent once, after the last window has closed and before the process ends.
            if let RunEvent::Exit = event {
                stop_server(app);
            }
        });
}
