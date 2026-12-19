pub mod release_guard;

use crate::NativeResult;
use std::sync::atomic::{AtomicBool, Ordering};

static CANCEL_INPUT: AtomicBool = AtomicBool::new(false);

pub fn request_cancel_input() {
    CANCEL_INPUT.store(true, Ordering::SeqCst);
}

pub fn clear_cancel_input() {
    CANCEL_INPUT.store(false, Ordering::SeqCst);
}

#[cfg(windows)]
use windows::Win32::UI::Input::KeyboardAndMouse::{
    GetAsyncKeyState, SendInput, INPUT, INPUT_0, INPUT_KEYBOARD, INPUT_MOUSE, KEYBDINPUT,
    KEYBD_EVENT_FLAGS, KEYEVENTF_KEYUP, KEYEVENTF_UNICODE, MOUSEEVENTF_ABSOLUTE,
    MOUSEEVENTF_HWHEEL, MOUSEEVENTF_LEFTDOWN, MOUSEEVENTF_LEFTUP, MOUSEEVENTF_MIDDLEDOWN,
    MOUSEEVENTF_MIDDLEUP, MOUSEEVENTF_MOVE, MOUSEEVENTF_RIGHTDOWN, MOUSEEVENTF_RIGHTUP,
    MOUSEEVENTF_VIRTUALDESK, MOUSEEVENTF_WHEEL, MOUSEINPUT, VIRTUAL_KEY, VK_BACK, VK_CONTROL,
    VK_DELETE, VK_DOWN, VK_END, VK_ESCAPE, VK_HOME, VK_LEFT, VK_MENU, VK_NEXT, VK_PRIOR,
    VK_RETURN, VK_RIGHT, VK_SHIFT, VK_SPACE, VK_TAB, VK_UP, VK_LWIN,
};
#[cfg(windows)]
use windows::Win32::UI::WindowsAndMessaging::{
    GetSystemMetrics, SM_CXVIRTUALSCREEN, SM_CYVIRTUALSCREEN, SM_XVIRTUALSCREEN, SM_YVIRTUALSCREEN,
};

#[cfg(windows)]
fn to_abs_coords(x: i32, y: i32) -> (i32, i32) {
    unsafe {
        let vx = GetSystemMetrics(SM_XVIRTUALSCREEN);
        let vy = GetSystemMetrics(SM_YVIRTUALSCREEN);
        let vw = GetSystemMetrics(SM_CXVIRTUALSCREEN).max(1);
        let vh = GetSystemMetrics(SM_CYVIRTUALSCREEN).max(1);
        let nx = (((x - vx) as f64) * 65535.0 / (vw as f64 - 1.0).max(1.0)).round() as i32;
        let ny = (((y - vy) as f64) * 65535.0 / (vh as f64 - 1.0).max(1.0)).round() as i32;
        (nx.clamp(0, 65535), ny.clamp(0, 65535))
    }
}

#[cfg(windows)]
fn send_mouse(flags: windows::Win32::UI::Input::KeyboardAndMouse::MOUSE_EVENT_FLAGS, dx: i32, dy: i32, data: u32) -> Result<(), String> {
    let input = INPUT {
        r#type: INPUT_MOUSE,
        Anonymous: INPUT_0 {
            mi: MOUSEINPUT {
                dx,
                dy,
                mouseData: data,
                dwFlags: flags,
                time: 0,
                dwExtraInfo: 0x4149_5749, // "AIWI" tag
            },
        },
    };
    let sent = unsafe { SendInput(&[input], std::mem::size_of::<INPUT>() as i32) };
    if sent == 1 {
        Ok(())
    } else {
        Err("SendInput mouse failed".into())
    }
}

pub fn move_mouse(x: i32, y: i32) -> NativeResult {
    move_mouse_smooth(x, y)
}

pub fn move_mouse_smooth(x: i32, y: i32) -> NativeResult {
    #[cfg(windows)]
    {
        use windows::Win32::Foundation::POINT;
        use windows::Win32::UI::WindowsAndMessaging::GetCursorPos;
        let mut pt = POINT::default();
        let _ = unsafe { GetCursorPos(&mut pt) };
        let steps = 8;
        for i in 1..=steps {
            if CANCEL_INPUT.load(Ordering::SeqCst) {
                return NativeResult::failure("Move cancelled mid-loop");
            }
            // Logarithmic/ease-out curve via SendInput (no SetCursorPos teleport)
            let t = (i as f64) / (steps as f64);
            let ease = 1.0 - (1.0 - t).powi(2);
            let ix = (pt.x as f64 + ((x - pt.x) as f64) * ease).round() as i32;
            let iy = (pt.y as f64 + ((y - pt.y) as f64) * ease).round() as i32;
            let (nx, ny) = to_abs_coords(ix, iy);
            if let Err(e) = send_mouse(MOUSEEVENTF_MOVE | MOUSEEVENTF_ABSOLUTE | MOUSEEVENTF_VIRTUALDESK, nx, ny, 0) {
                return NativeResult::failure(e);
            }
            std::thread::sleep(std::time::Duration::from_millis(4));
        }
        NativeResult::success(format!("Moved mouse smoothly to ({x}, {y})"), None)
    }
    #[cfg(not(windows))]
    {
        let _ = (x, y);
        NativeResult::failure("Not on Windows")
    }
}

pub fn drag_mouse_smooth(x1: i32, y1: i32, x2: i32, y2: i32, steps: u32) -> NativeResult {
    #[cfg(windows)]
    {
        clear_cancel_input();
        let (sx, sy) = to_abs_coords(x1, y1);
        if let Err(e) = send_mouse(MOUSEEVENTF_MOVE | MOUSEEVENTF_ABSOLUTE | MOUSEEVENTF_VIRTUALDESK, sx, sy, 0) {
            return NativeResult::failure(e);
        }
        if let Err(e) = send_mouse(MOUSEEVENTF_LEFTDOWN, sx, sy, 0) {
            return NativeResult::failure(e);
        }
        let n = steps.max(1);
        let mut cancelled = false;
        for i in 1..=n {
            if CANCEL_INPUT.load(Ordering::SeqCst) {
                cancelled = true;
                break;
            }
            let t = (i as f64) / (n as f64);
            let ix = (x1 as f64 + ((x2 - x1) as f64) * t).round() as i32;
            let iy = (y1 as f64 + ((y2 - y1) as f64) * t).round() as i32;
            let (nx, ny) = to_abs_coords(ix, iy);
            let _ = send_mouse(MOUSEEVENTF_MOVE | MOUSEEVENTF_ABSOLUTE | MOUSEEVENTF_VIRTUALDESK, nx, ny, 0);
            std::thread::sleep(std::time::Duration::from_millis(8));
        }
        let (ex, ey) = to_abs_coords(x2, y2);
        let _ = send_mouse(MOUSEEVENTF_LEFTUP, ex, ey, 0);
        if cancelled {
            let _ = release_all_inputs();
            NativeResult::failure("Drag cancelled mid-loop; released buttons")
        } else {
            NativeResult::success(format!("Dragged ({x1},{y1}) -> ({x2},{y2}) in {n} steps"), None)
        }
    }
    #[cfg(not(windows))]
    {
        let _ = (x1, y1, x2, y2, steps);
        NativeResult::failure("Not on Windows")
    }
}

pub fn click_mouse(x: i32, y: i32, button: &str, count: u32) -> NativeResult {
    #[cfg(windows)]
    {
        let (nx, ny) = to_abs_coords(x, y);
        if let Err(e) = send_mouse(MOUSEEVENTF_MOVE | MOUSEEVENTF_ABSOLUTE | MOUSEEVENTF_VIRTUALDESK, nx, ny, 0) {
            return NativeResult::failure(e);
        }
        let (down, up) = match button {
            "right" => (MOUSEEVENTF_RIGHTDOWN, MOUSEEVENTF_RIGHTUP),
            "middle" => (MOUSEEVENTF_MIDDLEDOWN, MOUSEEVENTF_MIDDLEUP),
            _ => (MOUSEEVENTF_LEFTDOWN, MOUSEEVENTF_LEFTUP),
        };
        for _ in 0..count.max(1) {
            if let Err(e) = send_mouse(down, nx, ny, 0) {
                return NativeResult::failure(e);
            }
            if let Err(e) = send_mouse(up, nx, ny, 0) {
                return NativeResult::failure(e);
            }
        }
        NativeResult::success(format!("Clicked {button} x{count} at ({x}, {y})"), None)
    }
    #[cfg(not(windows))]
    {
        let _ = (x, y, button, count);
        NativeResult::failure("Not on Windows")
    }
}

pub fn scroll_mouse(dx: i32, dy: i32) -> NativeResult {
    #[cfg(windows)]
    {
        if dy != 0 {
            if let Err(e) = send_mouse(MOUSEEVENTF_WHEEL, 0, 0, (dy * 120) as u32) {
                return NativeResult::failure(e);
            }
        }
        if dx != 0 {
            if let Err(e) = send_mouse(MOUSEEVENTF_HWHEEL, 0, 0, (dx * 120) as u32) {
                return NativeResult::failure(e);
            }
        }
        NativeResult::success(format!("Scrolled ({dx}, {dy})"), None)
    }
    #[cfg(not(windows))]
    {
        let _ = (dx, dy);
        NativeResult::failure("Not on Windows")
    }
}

pub fn type_text(text: &str) -> NativeResult {
    #[cfg(windows)]
    {
        let mut inputs: Vec<INPUT> = Vec::with_capacity(text.len() * 2);
        for code in text.encode_utf16() {
            inputs.push(INPUT {
                r#type: INPUT_KEYBOARD,
                Anonymous: INPUT_0 {
                    ki: KEYBDINPUT {
                        wVk: VIRTUAL_KEY(0),
                        wScan: code,
                        dwFlags: KEYEVENTF_UNICODE,
                        time: 0,
                        dwExtraInfo: 0x4149_5749,
                    },
                },
            });
            inputs.push(INPUT {
                r#type: INPUT_KEYBOARD,
                Anonymous: INPUT_0 {
                    ki: KEYBDINPUT {
                        wVk: VIRTUAL_KEY(0),
                        wScan: code,
                        dwFlags: KEYEVENTF_UNICODE | KEYEVENTF_KEYUP,
                        time: 0,
                        dwExtraInfo: 0x4149_5749,
                    },
                },
            });
        }
        if inputs.is_empty() {
            return NativeResult::success("Typed empty string", None);
        }
        let sent = unsafe { SendInput(&inputs, std::mem::size_of::<INPUT>() as i32) };
        if sent as usize == inputs.len() {
            NativeResult::success(format!("Typed {} chars", text.chars().count()), None)
        } else {
            NativeResult::failure(format!("SendInput typed {sent}/{} events", inputs.len()))
        }
    }
    #[cfg(not(windows))]
    {
        let _ = text;
        NativeResult::failure("Not on Windows")
    }
}

#[cfg(windows)]
fn parse_vk(key: &str) -> Option<VIRTUAL_KEY> {
    match key.to_lowercase().as_str() {
        "enter" | "return" => Some(VK_RETURN),
        "tab" => Some(VK_TAB),
        "esc" | "escape" => Some(VK_ESCAPE),
        "space" => Some(VK_SPACE),
        "backspace" | "back" => Some(VK_BACK),
        "delete" | "del" => Some(VK_DELETE),
        "ctrl" | "control" => Some(VK_CONTROL),
        "shift" => Some(VK_SHIFT),
        "alt" | "menu" => Some(VK_MENU),
        "win" | "lwin" | "super" | "meta" => Some(VK_LWIN),
        "up" => Some(VK_UP),
        "down" => Some(VK_DOWN),
        "left" => Some(VK_LEFT),
        "right" => Some(VK_RIGHT),
        "home" => Some(VK_HOME),
        "end" => Some(VK_END),
        "pageup" | "pgup" => Some(VK_PRIOR),
        "pagedown" | "pgdn" => Some(VK_NEXT),
        k if k.len() == 1 => {
            let ch = k.chars().next().unwrap().to_ascii_uppercase();
            if ch.is_ascii_alphanumeric() {
                Some(VIRTUAL_KEY(ch as u16))
            } else {
                None
            }
        }
        _ => None,
    }
}

pub fn press_hotkey(keys: &[String]) -> NativeResult {
    #[cfg(windows)]
    {
        let mut vks = Vec::new();
        for k in keys {
            if let Some(vk) = parse_vk(k) {
                vks.push(vk);
            } else {
                return NativeResult::failure(format!("Unsupported key: {k}"));
            }
        }
        let mut inputs = Vec::with_capacity(vks.len() * 2);
        for &vk in &vks {
            inputs.push(INPUT {
                r#type: INPUT_KEYBOARD,
                Anonymous: INPUT_0 {
                    ki: KEYBDINPUT {
                        wVk: vk,
                        wScan: 0,
                        dwFlags: KEYBD_EVENT_FLAGS(0),
                        time: 0,
                        dwExtraInfo: 0x4149_5749,
                    },
                },
            });
        }
        for &vk in vks.iter().rev() {
            inputs.push(INPUT {
                r#type: INPUT_KEYBOARD,
                Anonymous: INPUT_0 {
                    ki: KEYBDINPUT {
                        wVk: vk,
                        wScan: 0,
                        dwFlags: KEYEVENTF_KEYUP,
                        time: 0,
                        dwExtraInfo: 0x4149_5749,
                    },
                },
            });
        }
        let sent = unsafe { SendInput(&inputs, std::mem::size_of::<INPUT>() as i32) };
        if sent as usize == inputs.len() {
            NativeResult::success(format!("Pressed {:?}", keys), None)
        } else {
            NativeResult::failure("SendInput hotkey failed")
        }
    }
    #[cfg(not(windows))]
    {
        let _ = keys;
        NativeResult::failure("Not on Windows")
    }
}

pub fn release_all_inputs() -> NativeResult {
    #[cfg(windows)]
    {
        let _ = send_mouse(MOUSEEVENTF_LEFTUP, 0, 0, 0);
        let _ = send_mouse(MOUSEEVENTF_RIGHTUP, 0, 0, 0);
        let _ = send_mouse(MOUSEEVENTF_MIDDLEUP, 0, 0, 0);
        let modifiers = [VK_CONTROL, VK_SHIFT, VK_MENU, VK_LWIN];
        let inputs: Vec<INPUT> = modifiers
            .iter()
            .map(|&vk| INPUT {
                r#type: INPUT_KEYBOARD,
                Anonymous: INPUT_0 {
                    ki: KEYBDINPUT {
                        wVk: vk,
                        wScan: 0,
                        dwFlags: KEYEVENTF_KEYUP,
                        time: 0,
                        dwExtraInfo: 0x4149_5749,
                    },
                },
            })
            .collect();
        unsafe { SendInput(&inputs, std::mem::size_of::<INPUT>() as i32) };
        NativeResult::success("Released all mouse buttons and modifier keys", None)
    }
    #[cfg(not(windows))]
    {
        NativeResult::success("No-op on non-Windows", None)
    }
}

pub fn hold_keys_for_test(keys: &[String]) -> NativeResult {
    #[cfg(windows)]
    {
        let mut inputs = Vec::new();
        for k in keys {
            if let Some(vk) = parse_vk(k) {
                inputs.push(INPUT {
                    r#type: INPUT_KEYBOARD,
                    Anonymous: INPUT_0 {
                        ki: KEYBDINPUT {
                            wVk: vk,
                            wScan: 0,
                            dwFlags: KEYBD_EVENT_FLAGS(0),
                            time: 0,
                            dwExtraInfo: 0x4149_5749,
                        },
                    },
                });
            }
        }
        if inputs.is_empty() {
            return NativeResult::failure("No valid keys");
        }
        unsafe { SendInput(&inputs, std::mem::size_of::<INPUT>() as i32) };
        NativeResult::success(format!("Held {:?}", keys), None)
    }
    #[cfg(not(windows))]
    {
        let _ = keys;
        NativeResult::failure("Not on Windows")
    }
}

pub fn hold_mouse_left_for_test() -> NativeResult {
    #[cfg(windows)]
    {
        match send_mouse(MOUSEEVENTF_LEFTDOWN, 0, 0, 0) {
            Ok(_) => NativeResult::success("Held left mouse button", None),
            Err(e) => NativeResult::failure(e),
        }
    }
    #[cfg(not(windows))]
    {
        NativeResult::failure("Not on Windows")
    }
}

pub fn is_escape_pressed() -> bool {
    #[cfg(windows)]
    {
        unsafe { (GetAsyncKeyState(VK_ESCAPE.0 as i32) & (0x8000u16 as i16)) != 0 }
    }
    #[cfg(not(windows))]
    {
        false
    }
}

/// Registers a global hotkey via `RegisterHotKey` and surfaces `ERROR_HOTKEY_ALREADY_REGISTERED (1409)`
/// explicitly instead of silently choosing another hotkey or silently falling back.
pub fn register_hotkey_check(
    id: i32,
    modifiers: u32,
    vk: u32,
    allow_ll_hook_fallback: bool,
) -> NativeResult {
    #[cfg(windows)]
    unsafe {
        use windows::Win32::Foundation::{GetLastError, ERROR_HOTKEY_ALREADY_REGISTERED};
        use windows::Win32::UI::Input::KeyboardAndMouse::{
            RegisterHotKey, UnregisterHotKey, HOT_KEY_MODIFIERS,
        };
        match RegisterHotKey(None, id, HOT_KEY_MODIFIERS(modifiers), vk) {
            Ok(()) => {
                let _ = UnregisterHotKey(None, id);
                NativeResult::success(
                    "Global hotkey registered cleanly",
                    Some(serde_json::json!({
                        "registered": true,
                        "conflict": false,
                        "error_code": 0,
                        "ll_hook_fallback_active": false,
                    })),
                )
            }
            Err(e) => {
                let code = GetLastError().0;
                let is_conflict = code == ERROR_HOTKEY_ALREADY_REGISTERED.0 || e.code().0 as u32 == 0x80070581;
                if is_conflict && allow_ll_hook_fallback {
                    NativeResult::success(
                        "Hotkey conflict (1409); WH_KEYBOARD_LL fallback enabled by explicit user choice (both apps will receive the key)",
                        Some(serde_json::json!({
                            "registered": false,
                            "conflict": true,
                            "error_code": 1409,
                            "ll_hook_fallback_active": true,
                        })),
                    )
                } else {
                    NativeResult {
                        ok: false,
                        message: if is_conflict {
                            "Hotkey in use by another app (ERROR_HOTKEY_ALREADY_REGISTERED 1409). Choose a different hotkey or enable WH_KEYBOARD_LL hook fallback (both apps will receive the key).".into()
                        } else {
                            format!("RegisterHotKey failed: {e} (code={code})")
                        },
                        data: Some(serde_json::json!({
                            "registered": false,
                            "conflict": is_conflict,
                            "error_code": if is_conflict { 1409 } else { code },
                            "ll_hook_fallback_active": false,
                        })),
                    }
                }
            }
        }
    }
    #[cfg(not(windows))]
    {
        let _ = (id, modifiers, vk, allow_ll_hook_fallback);
        NativeResult::failure("Not on Windows")
    }
}
