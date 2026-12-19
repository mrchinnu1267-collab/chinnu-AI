use ai_windows_native::{accessibility, applications, audio, capture, input, security, NativeResult};
use std::process::{Child, Command};
use std::sync::Mutex;
use tauri::{
    menu::{Menu, MenuItem},
    tray::TrayIconBuilder,
    Manager, State,
};

struct BrainState(Mutex<Option<Child>>);

#[tauri::command]
fn native_capture_screen(max_edge: u32, quality: u8, hwnd: Option<isize>) -> Result<capture::CaptureFrame, String> {
    capture::capture_screen(max_edge, quality, hwnd)
}

#[tauri::command]
fn native_list_windows() -> Vec<applications::WindowInfo> {
    applications::list_windows()
}

#[tauri::command]
fn native_focus_window(hwnd: isize) -> NativeResult {
    applications::focus_window(hwnd)
}

#[tauri::command]
fn native_window_action(hwnd: isize, action: String) -> NativeResult {
    applications::window_action(hwnd, &action)
}

#[tauri::command]
fn native_launch_app(target: String, args: Option<String>) -> NativeResult {
    applications::launch_app(&target, args.as_deref())
}

#[tauri::command]
fn native_inspect_uia(max_elements: usize) -> Result<Vec<accessibility::UiElementInfo>, String> {
    accessibility::inspect_foreground_elements(max_elements)
}

#[tauri::command]
fn native_uia_invoke(target_name: String) -> NativeResult {
    accessibility::uia_invoke_by_name(&target_name)
}

#[tauri::command]
fn native_uia_set_value(target_name: String, value: String) -> NativeResult {
    accessibility::uia_set_value_by_name(&target_name, &value)
}

#[tauri::command]
fn native_release_all_inputs() -> NativeResult {
    input::release_all_inputs()
}

#[tauri::command]
fn native_store_secret(provider: String, secret: String) -> NativeResult {
    security::store_secret(&provider, &secret)
}

#[tauri::command]
fn native_has_secret(provider: String) -> bool {
    security::read_secret(&provider).is_ok()
}

#[tauri::command]
fn native_delete_secret(provider: String) -> NativeResult {
    security::delete_secret(&provider)
}

#[tauri::command]
fn native_speak(text: String, rate: i32, volume: i32) -> NativeResult {
    audio::speak_windows_tts(&text, rate, volume)
}

#[tauri::command]
fn start_python_brain(state: State<'_, BrainState>) -> NativeResult {
    let mut guard = state.0.lock().unwrap();
    if let Some(child) = guard.as_mut() {
        if child.try_wait().ok().flatten().is_none() {
            return NativeResult::success("Python brain already running", None);
        }
    }
    let candidates = [
        "..\\..\\backend\\.venv\\Scripts\\python.exe",
        "backend\\.venv\\Scripts\\python.exe",
        "python",
    ];
    for py in candidates {
        if let Ok(child) = Command::new(py).args(["-m", "ai_windows.cli", "serve"]).spawn() {
            *guard = Some(child);
            return NativeResult::success(format!("Started Python brain using {py}"), None);
        }
    }
    NativeResult::failure("Could not launch Python brain")
}

#[tauri::command]
fn stop_python_brain(state: State<'_, BrainState>) -> NativeResult {
    let mut guard = state.0.lock().unwrap();
    if let Some(mut child) = guard.take() {
        let _ = child.kill();
        return NativeResult::success("Stopped Python brain", None);
    }
    NativeResult::success("Python brain was not running", None)
}

#[cfg_attr(mobile, tauri::mobile_entry_point)]
pub fn run() {
    tauri::Builder::default()
        .plugin(tauri_plugin_dialog::init())
        .plugin(tauri_plugin_notification::init())
        .plugin(tauri_plugin_global_shortcut::Builder::new().build())
        .manage(BrainState(Mutex::new(None)))
        .setup(|app| {
            let show_i = MenuItem::with_id(app, "show", "Show Chinnu AI", true, None::<&str>)?;
            let stop_i = MenuItem::with_id(app, "estop", "Emergency Stop (Esc+Esc)", true, None::<&str>)?;
            let quit_i = MenuItem::with_id(app, "quit", "Exit Completely", true, None::<&str>)?;
            let menu = Menu::with_items(app, &[&show_i, &stop_i, &quit_i])?;

            let _tray = TrayIconBuilder::new()
                .icon(app.default_window_icon().unwrap().clone())
                .menu(&menu)
                .on_menu_event(|app, event| match event.id.as_ref() {
                    "show" => {
                        if let Some(w) = app.get_webview_window("main") {
                            let _ = w.show();
                            let _ = w.set_focus();
                        }
                    }
                    "estop" => {
                        let _ = input::release_all_inputs();
                    }
                    "quit" => {
                        let state = app.state::<BrainState>();
                        let mut guard = state.0.lock().unwrap();
                        if let Some(mut child) = guard.take() {
                            let _ = child.kill();
                        }
                        app.exit(0);
                    }
                    _ => {}
                })
                .build(app)?;
            Ok(())
        })
        .on_window_event(|window, event| {
            if let tauri::WindowEvent::CloseRequested { api, .. } = event {
                let _ = window.hide();
                api.prevent_close();
            }
        })
        .invoke_handler(tauri::generate_handler![
            native_capture_screen,
            native_list_windows,
            native_focus_window,
            native_window_action,
            native_launch_app,
            native_inspect_uia,
            native_uia_invoke,
            native_uia_set_value,
            native_release_all_inputs,
            native_store_secret,
            native_has_secret,
            native_delete_secret,
            native_speak,
            start_python_brain,
            stop_python_brain
        ])
        .run(tauri::generate_context!())
        .expect("error while running AI WINDOWS");
}
