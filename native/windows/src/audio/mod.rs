pub mod wasapi_loopback;

use crate::NativeResult;
use std::process::Command;

pub fn speak_windows_tts(text: &str, rate: i32, volume: i32) -> NativeResult {
    #[cfg(windows)]
    {
        let safe_text = text.replace('\'', "''");
        let clamped_rate = rate.clamp(-10, 10);
        let clamped_vol = volume.clamp(0, 100);
        let script = format!(
            "Add-Type -AssemblyName System.Speech; $s = New-Object System.Speech.Synthesis.SpeechSynthesizer; $s.Rate = {clamped_rate}; $s.Volume = {clamped_vol}; $s.Speak('{safe_text}')"
        );
        match Command::new("powershell")
            .args(["-NoProfile", "-Command", &script])
            .spawn()
        {
            Ok(_) => NativeResult::success("Started Windows SAPI speech", None),
            Err(e) => NativeResult::failure(format!("Failed to start Windows SAPI speech: {e}")),
        }
    }
    #[cfg(not(windows))]
    {
        let _ = (text, rate, volume);
        NativeResult::failure("Not on Windows")
    }
}
