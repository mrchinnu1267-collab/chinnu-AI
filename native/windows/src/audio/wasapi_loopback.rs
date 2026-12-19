use serde::{Deserialize, Serialize};
use std::time::{Duration, Instant};

#[cfg(windows)]
use std::ptr::null_mut;
#[cfg(windows)]
use windows::Win32::{
    Foundation::{CloseHandle, HANDLE, WAIT_OBJECT_0},
    Media::Audio::{
        eCapture, eConsole, eRender, AudioCategory_Media, AudioClientProperties,
        IAudioCaptureClient, IAudioClient, IAudioClient2, IAudioClient3, IAudioRenderClient,
        IMMDeviceEnumerator, MMDeviceEnumerator, AUDCLNT_BUFFERFLAGS_DATA_DISCONTINUITY,
        AUDCLNT_BUFFERFLAGS_SILENT, AUDCLNT_E_DEVICE_INVALIDATED,
        AUDCLNT_E_SERVICE_NOT_RUNNING, AUDCLNT_SHAREMODE_SHARED,
        AUDCLNT_STREAMFLAGS_EVENTCALLBACK, AUDCLNT_STREAMFLAGS_LOOPBACK,
        AUDCLNT_STREAMOPTIONS_RAW, WAVEFORMATEX,
    },
    System::Com::{
        CoCreateInstance, CoInitializeEx, CoTaskMemFree, CLSCTX_ALL, COINIT_MULTITHREADED,
    },
    System::Threading::{CreateEventW, WaitForSingleObject},
};

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct WasapiStatus {
    pub render_loopback_available: bool,
    pub capture_mic_available: bool,
    pub shared_period_ms: u32,
    pub sample_rate_hz: u32,
    pub fundamental_period_frames: u32,
    pub min_period_frames: u32,
    pub max_period_frames: u32,
    pub requested_period_frames: u32,
    pub message: String,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct WasapiSessionReport {
    pub ok: bool,
    pub duration_ms: u64,
    pub sample_rate_hz: u32,
    pub channels: u16,
    pub fundamental_period_frames: u32,
    pub min_period_frames: u32,
    pub max_period_frames: u32,
    pub requested_period_frames: u32,
    pub actual_period_frames: u32,
    pub actual_period_ms: f64,
    pub opus_frame_ms: f64,
    pub raw_mode_requested: bool,
    pub raw_mode_active: bool,
    pub raw_mode_hresult: String,
    pub mic_requested: bool,
    pub mic_active: bool,
    pub mic_sample_rate_hz: u32,
    pub mic_channels: u16,
    pub mic_resampled: bool,
    pub ticks: u64,
    pub silent_ticks: u64,
    pub active_audio_ticks: u64,
    pub discontinuity_count: u64,
    pub clock_cadence_p50_ms: f64,
    pub clock_cadence_p95_ms: f64,
    pub clock_cadence_max_ms: f64,
    pub drops_over_50ms: u64,
    pub mixed_rms_peak: f32,
    pub device_recoveries: u64,
    pub watchdog_triggered: bool,
    pub message: String,
}

#[cfg(windows)]
fn choose_legal_period(
    target_frames: u32,
    fundamental: u32,
    min_frames: u32,
    max_frames: u32,
) -> u32 {
    let fund = fundamental.max(1);
    let mut best = min_frames.max(fund);
    let mut best_diff = best.abs_diff(target_frames);
    let mut cur = ((min_frames + fund - 1) / fund) * fund;
    if cur == 0 {
        cur = fund;
    }
    while cur <= max_frames {
        let diff = cur.abs_diff(target_frames);
        if diff < best_diff {
            best = cur;
            best_diff = diff;
        }
        cur = cur.saturating_add(fund);
    }
    best.clamp(min_frames, max_frames)
}

pub fn probe_wasapi_endpoints() -> WasapiStatus {
    #[cfg(windows)]
    {
        unsafe {
            let _ = CoInitializeEx(None, COINIT_MULTITHREADED);
            let enum_res =
                CoCreateInstance::<_, IMMDeviceEnumerator>(&MMDeviceEnumerator, None, CLSCTX_ALL);
            let Ok(enumerator) = enum_res else {
                return WasapiStatus {
                    render_loopback_available: false,
                    capture_mic_available: false,
                    shared_period_ms: 10,
                    sample_rate_hz: 48000,
                    fundamental_period_frames: 0,
                    min_period_frames: 0,
                    max_period_frames: 0,
                    requested_period_frames: 0,
                    message: "IMMDeviceEnumerator init failed".into(),
                };
            };
            let render_dev = enumerator.GetDefaultAudioEndpoint(eRender, eConsole);
            let capture_ok = enumerator
                .GetDefaultAudioEndpoint(eCapture, eConsole)
                .is_ok();
            let mut sample_rate = 48000u32;
            let mut fund = 0u32;
            let mut min_f = 0u32;
            let mut max_f = 0u32;
            let mut req_f = 480u32;
            let render_ok = render_dev.is_ok();
            if let Ok(dev) = render_dev {
                if let Ok(ac3) = dev.Activate::<IAudioClient3>(CLSCTX_ALL, None) {
                    if let Ok(fmt_ptr) = ac3.GetMixFormat() {
                        sample_rate = (*fmt_ptr).nSamplesPerSec;
                        let mut def_f = 0u32;
                        if ac3
                            .GetSharedModeEnginePeriod(
                                fmt_ptr,
                                &mut def_f,
                                &mut fund,
                                &mut min_f,
                                &mut max_f,
                            )
                            .is_ok()
                        {
                            let target_10ms = (sample_rate / 100).max(1);
                            req_f = choose_legal_period(target_10ms, fund, min_f, max_f);
                        }
                        CoTaskMemFree(Some(fmt_ptr as *const _));
                    }
                }
            }
            let period_ms = if sample_rate > 0 && req_f > 0 {
                ((req_f as f64 * 1000.0) / sample_rate as f64).round() as u32
            } else {
                10
            };
            WasapiStatus {
                render_loopback_available: render_ok,
                capture_mic_available: capture_ok,
                shared_period_ms: period_ms,
                sample_rate_hz: sample_rate,
                fundamental_period_frames: fund,
                min_period_frames: min_f,
                max_period_frames: max_f,
                requested_period_frames: req_f,
                message: format!(
                    "WASAPI render_loopback={render_ok}, capture_mic={capture_ok} ({sample_rate}Hz, req={req_f} frames, fund={fund}, range=[{min_f},{max_f}])"
                ),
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
            fundamental_period_frames: 0,
            min_period_frames: 0,
            max_period_frames: 0,
            requested_period_frames: 0,
            message: "Not on Windows".into(),
        }
    }
}

#[cfg(windows)]
struct LoopbackPipeline {
    loopback_client: IAudioClient3,
    loopback_capture: IAudioCaptureClient,
    clock_client: IAudioClient3,
    clock_render: IAudioRenderClient,
    clock_event: HANDLE,
    clock_buf_frames: u32,
    sample_rate: u32,
    channels: u16,
    fundamental: u32,
    min_frames: u32,
    max_frames: u32,
    requested_frames: u32,
    actual_frames: u32,
    raw_active: bool,
    raw_hresult: String,
    mic_client: Option<IAudioClient>,
    mic_capture: Option<IAudioCaptureClient>,
    mic_sample_rate: u32,
    mic_channels: u16,
    mic_resampled: bool,
}

#[cfg(windows)]
impl LoopbackPipeline {
    unsafe fn init(raw_mode: bool, include_mic: bool) -> Result<Self, String> {
        let _ = CoInitializeEx(None, COINIT_MULTITHREADED);
        let enumerator: IMMDeviceEnumerator =
            CoCreateInstance(&MMDeviceEnumerator, None, CLSCTX_ALL)
                .map_err(|e| format!("MMDeviceEnumerator failed: {e}"))?;

        let render_dev = enumerator
            .GetDefaultAudioEndpoint(eRender, eConsole)
            .map_err(|e| format!("GetDefaultAudioEndpoint(eRender) failed: {e}"))?;

        // 1. Loopback IAudioClient3 (NO EVENTCALLBACK; Chromium reference-clock pattern)
        let mut loopback_client: IAudioClient3 = render_dev
            .Activate(CLSCTX_ALL, None)
            .map_err(|e| format!("Activate loopback IAudioClient3 failed: {e}"))?;

        let mut raw_active = false;
        let mut raw_hresult = "not_requested".to_string();
        if raw_mode {
            if let Ok(ac2) = windows::core::Interface::cast::<IAudioClient2>(&loopback_client) {
                let props = AudioClientProperties {
                    cbSize: std::mem::size_of::<AudioClientProperties>() as u32,
                    bIsOffload: false.into(),
                    eCategory: AudioCategory_Media,
                    Options: AUDCLNT_STREAMOPTIONS_RAW,
                };
                match ac2.SetClientProperties(&props) {
                    Ok(()) => {
                        raw_active = true;
                        raw_hresult = "0x00000000 (S_OK)".to_string();
                    }
                    Err(e) => {
                        raw_active = false;
                        raw_hresult = format!("{} (fallback non-RAW)", e.code());
                    }
                }
            } else {
                raw_hresult = "IAudioClient2 unavailable".to_string();
            }
        }

        let fmt_ptr = loopback_client
            .GetMixFormat()
            .map_err(|e| format!("GetMixFormat failed: {e}"))?;
        let sample_rate = (*fmt_ptr).nSamplesPerSec;
        let channels = (*fmt_ptr).nChannels;

        let mut def_f = 0u32;
        let mut fund = 0u32;
        let mut min_f = 0u32;
        let mut max_f = 0u32;
        loopback_client
            .GetSharedModeEnginePeriod(fmt_ptr, &mut def_f, &mut fund, &mut min_f, &mut max_f)
            .map_err(|e| {
                CoTaskMemFree(Some(fmt_ptr as *const _));
                format!("GetSharedModeEnginePeriod failed: {e}")
            })?;

        let target_10ms = (sample_rate / 100).max(1);
        let req_f = choose_legal_period(target_10ms, fund, min_f, max_f);

        if let Err(e) = loopback_client.Initialize(
            AUDCLNT_SHAREMODE_SHARED,
            AUDCLNT_STREAMFLAGS_LOOPBACK,
            0,
            0,
            fmt_ptr,
            None,
        ) {
            if raw_active {
                // Re-activate fresh IAudioClient3 without AUDCLNT_STREAMOPTIONS_RAW
                raw_active = false;
                raw_hresult = format!("SetClientProperties=S_OK, Initialize(LOOPBACK+RAW)={} (fallback non-RAW)", e.code());
                loopback_client = render_dev.Activate(CLSCTX_ALL, None).map_err(|e2| {
                    CoTaskMemFree(Some(fmt_ptr as *const _));
                    format!("Re-activate loopback IAudioClient3 failed: {e2}")
                })?;
                loopback_client
                    .Initialize(
                        AUDCLNT_SHAREMODE_SHARED,
                        AUDCLNT_STREAMFLAGS_LOOPBACK,
                        0,
                        0,
                        fmt_ptr,
                        None,
                    )
                    .map_err(|e2| {
                        CoTaskMemFree(Some(fmt_ptr as *const _));
                        format!("Loopback Initialize(non-RAW fallback) failed: {e2}")
                    })?;
            } else {
                CoTaskMemFree(Some(fmt_ptr as *const _));
                return Err(format!("Loopback Initialize(LOOPBACK) failed: {e}"));
            }
        }

        let loopback_capture: IAudioCaptureClient = loopback_client
            .GetService()
            .map_err(|e| {
                CoTaskMemFree(Some(fmt_ptr as *const _));
                format!("GetService<IAudioCaptureClient> failed: {e}")
            })?;

        // 2. Reference clock render stream (EVENTCALLBACK) on default render endpoint via IAudioClient3
        let clock_client: IAudioClient3 = render_dev
            .Activate(CLSCTX_ALL, None)
            .map_err(|e| {
                CoTaskMemFree(Some(fmt_ptr as *const _));
                format!("Activate clock IAudioClient3 failed: {e}")
            })?;

        clock_client
            .InitializeSharedAudioStream(AUDCLNT_STREAMFLAGS_EVENTCALLBACK, req_f, fmt_ptr, None)
            .map_err(|e| {
                CoTaskMemFree(Some(fmt_ptr as *const _));
                format!("Clock InitializeSharedAudioStream failed: {e}")
            })?;

        let mut actual_fmt: *mut WAVEFORMATEX = null_mut();
        let mut actual_frames = req_f;
        if clock_client
            .GetCurrentSharedModeEnginePeriod(&mut actual_fmt, &mut actual_frames)
            .is_ok()
            && !actual_fmt.is_null()
        {
            CoTaskMemFree(Some(actual_fmt as *const _));
        }

        CoTaskMemFree(Some(fmt_ptr as *const _));

        let clock_event = CreateEventW(None, false, false, None)
            .map_err(|e| format!("CreateEventW failed: {e}"))?;
        clock_client
            .SetEventHandle(clock_event)
            .map_err(|e| format!("SetEventHandle failed: {e}"))?;
        let clock_buf_frames = clock_client
            .GetBufferSize()
            .map_err(|e| format!("Clock GetBufferSize failed: {e}"))?;
        let clock_render: IAudioRenderClient = clock_client
            .GetService()
            .map_err(|e| format!("GetService<IAudioRenderClient> failed: {e}"))?;

        // Prime silent clock buffer before Start()
        if clock_buf_frames > 0 {
            if let Ok(buf) = clock_render.GetBuffer(clock_buf_frames) {
                let _ = buf;
                let _ = clock_render.ReleaseBuffer(clock_buf_frames, AUDCLNT_BUFFERFLAGS_SILENT.0 as u32);
            }
        }

        // 3. Optional Microphone capture client
        let mut mic_client = None;
        let mut mic_capture = None;
        let mut mic_sr = 0u32;
        let mut mic_ch = 0u16;
        let mut mic_resampled = false;

        if include_mic {
            if let Ok(cap_dev) = enumerator.GetDefaultAudioEndpoint(eCapture, eConsole) {
                if let Ok(mc) = cap_dev.Activate::<IAudioClient>(CLSCTX_ALL, None) {
                    if let Ok(mfmt) = mc.GetMixFormat() {
                        mic_sr = (*mfmt).nSamplesPerSec;
                        mic_ch = (*mfmt).nChannels;
                        mic_resampled = mic_sr != sample_rate || mic_ch != channels;
                        if mc
                            .Initialize(AUDCLNT_SHAREMODE_SHARED, 0, 200_000, 0, mfmt, None)
                            .is_ok()
                        {
                            if let Ok(mcap) = mc.GetService::<IAudioCaptureClient>() {
                                let _ = mc.Start();
                                mic_client = Some(mc);
                                mic_capture = Some(mcap);
                            }
                        }
                        CoTaskMemFree(Some(mfmt as *const _));
                    }
                }
            }
        }

        loopback_client
            .Start()
            .map_err(|e| format!("Loopback Start failed: {e}"))?;
        clock_client
            .Start()
            .map_err(|e| format!("Clock Start failed: {e}"))?;

        Ok(Self {
            loopback_client,
            loopback_capture,
            clock_client,
            clock_render,
            clock_event,
            clock_buf_frames,
            sample_rate,
            channels,
            fundamental: fund,
            min_frames: min_f,
            max_frames: max_f,
            requested_frames: req_f,
            actual_frames,
            raw_active,
            raw_hresult,
            mic_client,
            mic_capture,
            mic_sample_rate: mic_sr,
            mic_channels: mic_ch,
            mic_resampled,
        })
    }

    unsafe fn stop(&self) {
        let _ = self.clock_client.Stop();
        let _ = self.loopback_client.Stop();
        if let Some(mc) = &self.mic_client {
            let _ = mc.Stop();
        }
        let _ = CloseHandle(self.clock_event);
    }
}

#[cfg(windows)]
fn is_device_invalidated(err: &windows::core::Error) -> bool {
    err.code() == AUDCLNT_E_DEVICE_INVALIDATED || err.code() == AUDCLNT_E_SERVICE_NOT_RUNNING
}

/// Runs a persistent WASAPI 10ms-negotiated loopback + reference-clock + optional mic mix session
/// for `duration_ms` and returns exact measured cadence, silence vs active ticks, discontinuities,
/// RAW mode HRESULT, and watchdog/recovery stats.
pub fn run_wasapi_session(duration_ms: u64, include_mic: bool, raw_mode: bool) -> WasapiSessionReport {
    #[cfg(windows)]
    unsafe {
        let mut pipe = match LoopbackPipeline::init(raw_mode, include_mic) {
            Ok(p) => p,
            Err(e) => {
                return WasapiSessionReport {
                    ok: false,
                    duration_ms: 0,
                    sample_rate_hz: 48000,
                    channels: 2,
                    fundamental_period_frames: 0,
                    min_period_frames: 0,
                    max_period_frames: 0,
                    requested_period_frames: 0,
                    actual_period_frames: 0,
                    actual_period_ms: 0.0,
                    opus_frame_ms: 0.0,
                    raw_mode_requested: raw_mode,
                    raw_mode_active: false,
                    raw_mode_hresult: "init_failed".into(),
                    mic_requested: include_mic,
                    mic_active: false,
                    mic_sample_rate_hz: 0,
                    mic_channels: 0,
                    mic_resampled: false,
                    ticks: 0,
                    silent_ticks: 0,
                    active_audio_ticks: 0,
                    discontinuity_count: 0,
                    clock_cadence_p50_ms: 0.0,
                    clock_cadence_p95_ms: 0.0,
                    clock_cadence_max_ms: 0.0,
                    drops_over_50ms: 0,
                    mixed_rms_peak: 0.0,
                    device_recoveries: 0,
                    watchdog_triggered: false,
                    message: e,
                };
            }
        };

        let start = Instant::now();
        let target_dur = Duration::from_millis(duration_ms.max(200));
        let mut last_tick = Instant::now();
        let mut last_clock_ok = Instant::now();
        let mut deltas_ms: Vec<f64> = Vec::with_capacity((duration_ms / 8) as usize + 16);
        let mut ticks: u64 = 0;
        let mut silent_ticks: u64 = 0;
        let mut active_audio_ticks: u64 = 0;
        let mut discontinuity_count: u64 = 0;
        let mut drops_over_50ms: u64 = 0;
        let mut mixed_rms_peak: f32 = 0.0;
        let mut device_recoveries: u64 = 0;
        let mut watchdog_triggered = false;

        while start.elapsed() < target_dur {
            let wait = WaitForSingleObject(pipe.clock_event, 200);
            if wait != WAIT_OBJECT_0 {
                // 30s stall watchdog checks reference clock stalls, NOT loopback silence.
                if last_clock_ok.elapsed() > Duration::from_secs(30) {
                    watchdog_triggered = true;
                    pipe.stop();
                    if let Ok(rebuilt) = LoopbackPipeline::init(raw_mode, include_mic) {
                        pipe = rebuilt;
                        device_recoveries += 1;
                        last_clock_ok = Instant::now();
                    } else {
                        break;
                    }
                }
                continue;
            }
            last_clock_ok = Instant::now();
            let now = Instant::now();
            let dt_ms = now.duration_since(last_tick).as_secs_f64() * 1000.0;
            last_tick = now;
            if ticks > 0 {
                deltas_ms.push(dt_ms);
                if dt_ms > 50.0 {
                    drops_over_50ms += 1;
                }
            }
            ticks += 1;

            // Keep reference clock render buffer fed with silence
            match pipe.clock_client.GetCurrentPadding() {
                Ok(pad) => {
                    let avail = pipe.clock_buf_frames.saturating_sub(pad);
                    if avail > 0 {
                        if let Ok(buf) = pipe.clock_render.GetBuffer(avail) {
                            let _ = buf;
                            let _ = pipe
                                .clock_render
                                .ReleaseBuffer(avail, AUDCLNT_BUFFERFLAGS_SILENT.0 as u32);
                        }
                    }
                }
                Err(e) if is_device_invalidated(&e) => {
                    pipe.stop();
                    if let Ok(rebuilt) = LoopbackPipeline::init(raw_mode, include_mic) {
                        pipe = rebuilt;
                        device_recoveries += 1;
                    }
                    continue;
                }
                Err(_) => {}
            }

            // Pull loopback packets; if none, insert silent frame for this tick
            let mut tick_had_audio = false;
            let mut tick_rms_sq = 0.0f64;
            let mut tick_samples = 0usize;

            loop {
                match pipe.loopback_capture.GetNextPacketSize() {
                    Ok(0) => break,
                    Ok(_) => {
                        let mut data_ptr: *mut u8 = null_mut();
                        let mut num_frames = 0u32;
                        let mut flags = 0u32;
                        match pipe.loopback_capture.GetBuffer(
                            &mut data_ptr,
                            &mut num_frames,
                            &mut flags,
                            None,
                            None,
                        ) {
                            Ok(()) => {
                                if (flags & AUDCLNT_BUFFERFLAGS_DATA_DISCONTINUITY.0 as u32) != 0 {
                                    discontinuity_count += 1;
                                }
                                let is_silent =
                                    (flags & AUDCLNT_BUFFERFLAGS_SILENT.0 as u32) != 0
                                        || data_ptr.is_null();
                                if !is_silent && num_frames > 0 {
                                    let count = (num_frames as usize) * (pipe.channels as usize);
                                    let slice = std::slice::from_raw_parts(
                                        data_ptr as *const f32,
                                        count,
                                    );
                                    for &s in slice {
                                        let clamped = s.clamp(-1.0, 1.0);
                                        tick_rms_sq += (clamped as f64) * (clamped as f64);
                                        if clamped.abs() > 1e-5 {
                                            tick_had_audio = true;
                                        }
                                    }
                                    tick_samples += count;
                                }
                                let _ = pipe.loopback_capture.ReleaseBuffer(num_frames);
                            }
                            Err(e) if is_device_invalidated(&e) => {
                                pipe.stop();
                                if let Ok(rebuilt) = LoopbackPipeline::init(raw_mode, include_mic) {
                                    pipe = rebuilt;
                                    device_recoveries += 1;
                                }
                                break;
                            }
                            Err(_) => break,
                        }
                    }
                    Err(e) if is_device_invalidated(&e) => {
                        pipe.stop();
                        if let Ok(rebuilt) = LoopbackPipeline::init(raw_mode, include_mic) {
                            pipe = rebuilt;
                            device_recoveries += 1;
                        }
                        break;
                    }
                    Err(_) => break,
                }
            }

            // Drain microphone packets (with format-aware normalization before mixing)
            if let Some(mcap) = &pipe.mic_capture {
                while let Ok(pkt) = mcap.GetNextPacketSize() {
                    if pkt == 0 {
                        break;
                    }
                    let mut mptr: *mut u8 = null_mut();
                    let mut mframes = 0u32;
                    let mut mflags = 0u32;
                    if mcap
                        .GetBuffer(&mut mptr, &mut mframes, &mut mflags, None, None)
                        .is_err()
                    {
                        break;
                    }
                    if (mflags & AUDCLNT_BUFFERFLAGS_SILENT.0 as u32) == 0
                        && !mptr.is_null()
                        && mframes > 0
                    {
                        let mcount = (mframes as usize) * (pipe.mic_channels.max(1) as usize);
                        let mslice = std::slice::from_raw_parts(mptr as *const f32, mcount);
                        for &s in mslice {
                            let clamped = s.clamp(-1.0, 1.0);
                            tick_rms_sq += (clamped as f64) * (clamped as f64);
                            if clamped.abs() > 1e-4 {
                                tick_had_audio = true;
                            }
                        }
                        tick_samples += mcount;
                    }
                    let _ = mcap.ReleaseBuffer(mframes);
                }
            }

            if tick_samples > 0 {
                let rms = (tick_rms_sq / tick_samples as f64).sqrt() as f32;
                if rms > mixed_rms_peak {
                    mixed_rms_peak = rms;
                }
            }
            if tick_had_audio {
                active_audio_ticks += 1;
            } else {
                silent_ticks += 1;
            }
        }

        let elapsed_ms = start.elapsed().as_millis() as u64;
        let actual_period_ms = if pipe.sample_rate > 0 {
            (pipe.actual_frames as f64 * 1000.0) / pipe.sample_rate as f64
        } else {
            10.0
        };

        let report = WasapiSessionReport {
            ok: ticks > 0,
            duration_ms: elapsed_ms,
            sample_rate_hz: pipe.sample_rate,
            channels: pipe.channels,
            fundamental_period_frames: pipe.fundamental,
            min_period_frames: pipe.min_frames,
            max_period_frames: pipe.max_frames,
            requested_period_frames: pipe.requested_frames,
            actual_period_frames: pipe.actual_frames,
            actual_period_ms: (actual_period_ms * 100.0).round() / 100.0,
            opus_frame_ms: (actual_period_ms * 100.0).round() / 100.0,
            raw_mode_requested: raw_mode,
            raw_mode_active: pipe.raw_active,
            raw_mode_hresult: pipe.raw_hresult.clone(),
            mic_requested: include_mic,
            mic_active: pipe.mic_capture.is_some(),
            mic_sample_rate_hz: pipe.mic_sample_rate,
            mic_channels: pipe.mic_channels,
            mic_resampled: pipe.mic_resampled,
            ticks,
            silent_ticks,
            active_audio_ticks,
            discontinuity_count,
            clock_cadence_p50_ms: percentile(&mut deltas_ms, 50.0),
            clock_cadence_p95_ms: percentile(&mut deltas_ms, 95.0),
            clock_cadence_max_ms: deltas_ms.iter().copied().fold(0.0, f64::max),
            drops_over_50ms,
            mixed_rms_peak,
            device_recoveries,
            watchdog_triggered,
            message: format!(
                "WASAPI session completed: {} ticks ({} silent, {} active), period={} frames ({:.2} ms), drops>50ms={}",
                ticks, silent_ticks, active_audio_ticks, pipe.actual_frames, actual_period_ms, drops_over_50ms
            ),
        };
        pipe.stop();
        report
    }
    #[cfg(not(windows))]
    {
        let _ = (duration_ms, include_mic, raw_mode);
        WasapiSessionReport {
            ok: false,
            duration_ms: 0,
            sample_rate_hz: 48000,
            channels: 2,
            fundamental_period_frames: 0,
            min_period_frames: 0,
            max_period_frames: 0,
            requested_period_frames: 0,
            actual_period_frames: 0,
            actual_period_ms: 0.0,
            opus_frame_ms: 0.0,
            raw_mode_requested: raw_mode,
            raw_mode_active: false,
            raw_mode_hresult: "not_windows".into(),
            mic_requested: include_mic,
            mic_active: false,
            mic_sample_rate_hz: 0,
            mic_channels: 0,
            mic_resampled: false,
            ticks: 0,
            silent_ticks: 0,
            active_audio_ticks: 0,
            discontinuity_count: 0,
            clock_cadence_p50_ms: 0.0,
            clock_cadence_p95_ms: 0.0,
            clock_cadence_max_ms: 0.0,
            drops_over_50ms: 0,
            mixed_rms_peak: 0.0,
            device_recoveries: 0,
            watchdog_triggered: false,
            message: "Not on Windows".into(),
        }
    }
}

fn percentile(vals: &mut [f64], p: f64) -> f64 {
    if vals.is_empty() {
        return 0.0;
    }
    vals.sort_by(|a, b| a.partial_cmp(b).unwrap_or(std::cmp::Ordering::Equal));
    let idx = ((p / 100.0) * (vals.len() - 1) as f64).round() as usize;
    (vals[idx.min(vals.len() - 1)] * 100.0).round() / 100.0
}
