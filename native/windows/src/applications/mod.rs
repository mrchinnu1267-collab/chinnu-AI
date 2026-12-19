use crate::NativeResult;
use serde::{Deserialize, Serialize};

#[cfg(windows)]
use windows::{
    core::PCWSTR,
    Win32::Foundation::{BOOL, HWND, LPARAM, RECT, WPARAM},
    Win32::System::Threading::{OpenProcess, PROCESS_QUERY_LIMITED_INFORMATION},
    Win32::UI::Shell::ShellExecuteW,
    Win32::UI::WindowsAndMessaging::{
        EnumWindows, GetForegroundWindow, GetWindowRect, GetWindowTextLengthW, GetWindowTextW,
        GetWindowThreadProcessId, IsIconic, IsWindowVisible, PostMessageW, SetForegroundWindow,
        ShowWindow, SW_MAXIMIZE, SW_MINIMIZE, SW_RESTORE, SW_SHOW, WM_CLOSE,
    },
};

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct WindowInfo {
    pub hwnd: isize,
    pub pid: u32,
    pub title: String,
    pub x: i32,
    pub y: i32,
    pub width: i32,
    pub height: i32,
    pub is_foreground: bool,
    pub is_minimized: bool,
}

fn to_wide(s: &str) -> Vec<u16> {
    s.encode_utf16().chain(std::iter::once(0)).collect()
}

pub fn list_windows() -> Vec<WindowInfo> {
    #[cfg(windows)]
    {
        let mut results: Vec<WindowInfo> = Vec::new();
        let fg = unsafe { GetForegroundWindow() };

        unsafe extern "system" fn enum_cb(hwnd: HWND, lparam: LPARAM) -> BOOL {
            if !IsWindowVisible(hwnd).as_bool() {
                return BOOL(1);
            }
            let len = GetWindowTextLengthW(hwnd);
            if len <= 0 {
                return BOOL(1);
            }
            let mut buf = vec![0u16; (len + 1) as usize];
            let read = GetWindowTextW(hwnd, &mut buf);
            if read <= 0 {
                return BOOL(1);
            }
            let title = String::from_utf16_lossy(&buf[..read as usize]);
            if title.trim().is_empty() {
                return BOOL(1);
            }
            let mut rect = RECT::default();
            let _ = GetWindowRect(hwnd, &mut rect);
            let width = rect.right - rect.left;
            let height = rect.bottom - rect.top;
            if width <= 0 || height <= 0 {
                return BOOL(1);
            }
            let mut pid: u32 = 0;
            GetWindowThreadProcessId(hwnd, Some(&mut pid));
            let list = &mut *(lparam.0 as *mut Vec<WindowInfo>);
            list.push(WindowInfo {
                hwnd: hwnd.0 as isize,
                pid,
                title,
                x: rect.left,
                y: rect.top,
                width,
                height,
                is_foreground: false,
                is_minimized: IsIconic(hwnd).as_bool(),
            });
            BOOL(1)
        }

        unsafe {
            let _ = EnumWindows(Some(enum_cb), LPARAM(&mut results as *mut _ as isize));
        }
        for w in &mut results {
            if w.hwnd == fg.0 as isize {
                w.is_foreground = true;
            }
        }
        results
    }
    #[cfg(not(windows))]
    {
        Vec::new()
    }
}

pub fn launch_app(target: &str, args: Option<&str>) -> NativeResult {
    #[cfg(windows)]
    {
        let op = to_wide("open");
        let file = to_wide(target);
        let params = args.map(to_wide);
        let params_ptr = params
            .as_ref()
            .map(|p| PCWSTR(p.as_ptr()))
            .unwrap_or(PCWSTR::null());
        let hinst = unsafe {
            ShellExecuteW(
                HWND::default(),
                PCWSTR(op.as_ptr()),
                PCWSTR(file.as_ptr()),
                params_ptr,
                PCWSTR::null(),
                SW_SHOW,
            )
        };
        if (hinst.0 as isize) > 32 {
            NativeResult::success(format!("Launched {target}"), None)
        } else {
            NativeResult::failure(format!("ShellExecuteW failed for {target} (code {:?})", hinst.0))
        }
    }
    #[cfg(not(windows))]
    {
        let _ = (target, args);
        NativeResult::failure("Not on Windows")
    }
}

pub fn focus_window(hwnd_val: isize) -> NativeResult {
    #[cfg(windows)]
    {
        let hwnd = HWND(hwnd_val as *mut _);
        unsafe {
            if IsIconic(hwnd).as_bool() {
                let _ = ShowWindow(hwnd, SW_RESTORE);
            }
            if SetForegroundWindow(hwnd).as_bool() {
                NativeResult::success("Focused window", None)
            } else {
                NativeResult::failure("SetForegroundWindow returned false")
            }
        }
    }
    #[cfg(not(windows))]
    {
        let _ = hwnd_val;
        NativeResult::failure("Not on Windows")
    }
}

pub fn window_action(hwnd_val: isize, action: &str) -> NativeResult {
    #[cfg(windows)]
    {
        let hwnd = HWND(hwnd_val as *mut _);
        unsafe {
            match action {
                "minimize" => {
                    let _ = ShowWindow(hwnd, SW_MINIMIZE);
                    NativeResult::success("Minimized window", None)
                }
                "maximize" => {
                    let _ = ShowWindow(hwnd, SW_MAXIMIZE);
                    NativeResult::success("Maximized window", None)
                }
                "restore" => {
                    let _ = ShowWindow(hwnd, SW_RESTORE);
                    NativeResult::success("Restored window", None)
                }
                "close" => {
                    let res = PostMessageW(hwnd, WM_CLOSE, WPARAM(0), LPARAM(0));
                    match res {
                        Ok(_) => NativeResult::success("Sent WM_CLOSE to window", None),
                        Err(e) => NativeResult::failure(format!("WM_CLOSE failed: {e}")),
                    }
                }
                _ => NativeResult::failure(format!("Unknown window action: {action}")),
            }
        }
    }
    #[cfg(not(windows))]
    {
        let _ = (hwnd_val, action);
        NativeResult::failure("Not on Windows")
    }
}

pub fn verify_process_alive(pid: u32) -> bool {
    #[cfg(windows)]
    {
        unsafe {
            if let Ok(handle) = OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, false, pid) {
                let _ = windows::Win32::Foundation::CloseHandle(handle);
                return true;
            }
        }
        false
    }
    #[cfg(not(windows))]
    {
        let _ = pid;
        false
    }
}
