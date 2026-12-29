//! Self-update from GitHub Releases. The page asks; nothing is installed without a click.

use tauri::AppHandle;
use tauri_plugin_updater::{Update, UpdaterExt};

async fn newer(app: &AppHandle) -> Result<Option<Update>, String> {
    // The address and the public key are in tauri.conf.json, under plugins.updater.
    let updater = app.updater().map_err(|e| e.to_string())?;
    updater.check().await.map_err(|e| e.to_string())
}

/// The version to update to, if there is one.
#[tauri::command]
pub async fn check_update(app: AppHandle) -> Result<Option<String>, String> {
    if tauri::is_dev() {
        return Ok(None);
    }
    Ok(newer(&app).await?.map(|update| update.version))
}

/// Downloads the update, checks its signature, installs it and restarts the app.
#[tauri::command]
pub async fn install_update(app: AppHandle) -> Result<(), String> {
    let Some(update) = newer(&app).await? else {
        return Err("there is no newer version any more".into());
    };
    // On Windows this ends the app at once, and RunEvent::Exit is never sent. When the app runs a
    // Python server, it must be stopped in the updater's `on_before_exit` hook (see spike 4).
    update
        .download_and_install(|_, _| {}, || {})
        .await
        .map_err(|e| e.to_string())?;
    app.restart() // only reached on Linux
}
