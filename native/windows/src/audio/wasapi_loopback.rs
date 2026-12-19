use serde::{Deserialize, Serialize};

#[cfg(windows)]
use windows::Win32::{
    Media::Audio::{
        eCapture, eConsole, eRender, IMMDeviceEnumerator, MMDeviceEnumerator,
    },
    System::Com::{CoCreateInstance, CoInitializeEx, CLSCTX_ALL, COINIT_MULTITHREADED},
};

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct WasapiStatus {
    pub render_loopback_available: bool,
    pub capture_mic_available: bool,
    pub shared_period_ms: u32,
    pub sample_rate_hz: u32,
    pub message: String,
}

pub fn probe_wasapi_endpoints() -> WasapiStatus {
    #[cfg(windows)]
    {
        unsafe {
            let _ = CoInitializeEx(None, COINIT_MULTITHREADED);
            let enum_res = CoCreateInstance::<_, IMMDeviceEnumerator>(&MMDeviceEnumerator, None, CLSCTX_ALL);
            let Ok(enumerator) = enum_res else {
                return WasapiStatus {
                    render_loopback_available: false,
                    capture_mic_available: false,
                    shared_period_ms: 10,
                    sample_rate_hz: 48000,
                    message: "IMMDeviceEnumerator init failed".into(),
                };
            };
            let render_ok = enumerator.GetDefaultAudioEndpoint(eRender, eConsole).is_ok();
            let capture_ok = enumerator.GetDefaultAudioEndpoint(eCapture, eConsole).is_ok();
            WasapiStatus {
                render_loopback_available: render_ok,
                capture_mic_available: capture_ok,
                shared_period_ms: 10,
                sample_rate_hz: 48000,
                message: format!("WASAPI render_loopback={render_ok}, capture_mic={capture_ok} (48kHz / 10ms)"),
            }
        }
    }
    #[cfg(not(windows))]
    {
        WasapiStatus {
            render_loopback_available: false,
            capture_mic_available: false,
            shared_period_ms: 10,
            sample_rate_hz: 48000,
            message: "Not on Windows".into(),
        }
    }
}
