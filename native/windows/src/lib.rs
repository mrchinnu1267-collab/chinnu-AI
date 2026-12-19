pub mod accessibility;
pub mod applications;
pub mod audio;
pub mod capture;
pub mod input;
pub mod overlay;
pub mod security;

use serde::{Deserialize, Serialize};

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct NativeResult {
    pub ok: bool,
    pub message: String,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub data: Option<serde_json::Value>,
}

impl NativeResult {
    pub fn success(message: impl Into<String>, data: Option<serde_json::Value>) -> Self {
        Self {
            ok: true,
            message: message.into(),
            data,
        }
    }

    pub fn failure(message: impl Into<String>) -> Self {
        Self {
            ok: false,
            message: message.into(),
            data: None,
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn test_release_guard_and_modifiers_clear() {
        {
            let _guard = input::release_guard::ReleaseGuard;
        }
        let mods = input::release_guard::check_modifiers();
        assert!(!mods.ctrl && !mods.alt && !mods.win);
    }

    #[test]
    fn test_wasapi_and_overlay_and_capture_arbiter() {
        let wasapi = audio::wasapi_loopback::probe_wasapi_endpoints();
        assert_eq!(wasapi.sample_rate_hz, 48000);
        let ov = overlay::verify_click_through_overlay();
        assert!(ov.ok, "Overlay failed: {}", ov.message);
        let cap = capture::capture_with_arbitration(1280, 70, None);
        assert!(cap.is_ok(), "Capture arbiter failed: {:?}", cap.err());
    }
}
