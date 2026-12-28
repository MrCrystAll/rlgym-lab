// Without this, Windows would open a console window next to the installed app.
#![cfg_attr(not(debug_assertions), windows_subsystem = "windows")]

fn main() {
    tauri::Builder::default()
        // Reads tauri.conf.json at compile time and embeds the built UI in the program.
        .run(tauri::generate_context!())
        .expect("the app could not start");
}
