// Without this, Windows would open a console window next to the installed app.
#![cfg_attr(not(debug_assertions), windows_subsystem = "windows")]

mod updates;

fn main() {
    tauri::Builder::default()
        .plugin(tauri_plugin_updater::Builder::new().build())
        // The Rust functions the page may call, with `invoke`.
        .invoke_handler(tauri::generate_handler![
            updates::check_update,
            updates::install_update
        ])
        // Reads tauri.conf.json at compile time and embeds the built UI in the program.
        .run(tauri::generate_context!())
        .expect("the app could not start");
}
