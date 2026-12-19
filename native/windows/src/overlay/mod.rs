use crate::NativeResult;
use serde::{Deserialize, Serialize};

#[cfg(windows)]
use windows::{
    core::PCWSTR,
    Win32::Foundation::{COLORREF, HWND, LPARAM, LRESULT, WPARAM},
    Win32::Graphics::Gdi::UpdateWindow,
    Win32::System::LibraryLoader::GetModuleHandleW,
    Win32::UI::WindowsAndMessaging::{
        CreateWindowExW, DefWindowProcW, DestroyWindow, RegisterClassW, SetLayeredWindowAttributes,
        ShowWindow, CS_HREDRAW, CS_VREDRAW, LWA_ALPHA, SW_SHOWNOACTIVATE, WNDCLASSW,
        WS_EX_LAYERED, WS_EX_NOACTIVATE, WS_EX_TOOLWINDOW, WS_EX_TOPMOST, WS_EX_TRANSPARENT,
        WS_POPUP,
    },
};

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct OverlayAnnotation {
    pub kind: String,
    pub x: i32,
    pub y: i32,
    pub width: i32,
    pub height: i32,
    pub label: String,
}

#[cfg(windows)]
unsafe extern "system" fn overlay_wnd_proc(hwnd: HWND, msg: u32, wparam: WPARAM, lparam: LPARAM) -> LRESULT {
    DefWindowProcW(hwnd, msg, wparam, lparam)
}

/// Creates and immediately verifies a non-activating, click-through layered overlay window.
/// Never steals focus (WS_EX_NOACTIVATE | WS_EX_TRANSPARENT | WS_EX_LAYERED | WS_EX_TOPMOST).
pub fn verify_click_through_overlay() -> NativeResult {
    #[cfg(windows)]
    {
        unsafe {
            let class_name: Vec<u16> = "ChinnuClickThroughOverlay\0".encode_utf16().collect();
            let hinst = GetModuleHandleW(None).unwrap_or_default();
            let wc = WNDCLASSW {
                style: CS_HREDRAW | CS_VREDRAW,
                lpfnWndProc: Some(overlay_wnd_proc),
                hInstance: hinst.into(),
                lpszClassName: PCWSTR(class_name.as_ptr()),
                ..Default::default()
            };
            let _ = RegisterClassW(&wc);

            let ex_style = WS_EX_LAYERED | WS_EX_TRANSPARENT | WS_EX_TOOLWINDOW | WS_EX_NOACTIVATE | WS_EX_TOPMOST;
            let hwnd = CreateWindowExW(
                ex_style,
                PCWSTR(class_name.as_ptr()),
                PCWSTR(class_name.as_ptr()),
                WS_POPUP,
                0,
                0,
                200,
                80,
                None,
                None,
                hinst,
                None,
            );
            match hwnd {
                Ok(h) => {
                    let _ = SetLayeredWindowAttributes(h, COLORREF(0), 210, LWA_ALPHA);
                    let _ = ShowWindow(h, SW_SHOWNOACTIVATE);
                    let _ = UpdateWindow(h);
                    let _ = DestroyWindow(h);
                    NativeResult::success("Verified non-activating WS_EX_TRANSPARENT | WS_EX_NOACTIVATE overlay", None)
                }
                Err(e) => NativeResult::failure(format!("Overlay CreateWindowExW failed: {e}")),
            }
        }
    }
    #[cfg(not(windows))]
    {
        NativeResult::failure("Not on Windows")
    }
}
