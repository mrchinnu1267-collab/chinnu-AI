use crate::input::release_all_inputs;
use serde::{Deserialize, Serialize};

#[cfg(windows)]
use windows::Win32::UI::Input::KeyboardAndMouse::{
    GetAsyncKeyState, VK_CONTROL, VK_LWIN, VK_MENU, VK_SHIFT,
};

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct ModifierState {
    pub ctrl: bool,
    pub shift: bool,
    pub alt: bool,
    pub win: bool,
}

pub fn check_modifiers() -> ModifierState {
    #[cfg(windows)]
    {
        let down = |vk: u16| unsafe { (GetAsyncKeyState(vk as i32) & (0x8000u16 as i16)) != 0 };
        ModifierState {
            ctrl: down(VK_CONTROL.0),
            shift: down(VK_SHIFT.0),
            alt: down(VK_MENU.0),
            win: down(VK_LWIN.0),
        }
    }
    #[cfg(not(windows))]
    {
        ModifierState { ctrl: false, shift: false, alt: false, win: false }
    }
}

/// Ensures all agent-held keys and mouse buttons are released on drop, panic, or cancel.
pub struct ReleaseGuard;

impl Drop for ReleaseGuard {
    fn drop(&mut self) {
        let _ = release_all_inputs();
    }
}
