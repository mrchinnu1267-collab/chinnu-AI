use ai_windows_native::{accessibility, applications, audio, capture, input, overlay, security, NativeResult};
use serde::{Deserialize, Serialize};
use std::io::{self, BufRead, Write};

#[derive(Debug, Deserialize)]
struct EngineRequest {
    id: String,
    token: String,
    op: String,
    #[serde(default)]
    params: serde_json::Value,
}

#[derive(Debug, Serialize)]
struct EngineResponse {
    id: String,
    ok: bool,
    message: String,
    #[serde(skip_serializing_if = "Option::is_none")]
    data: Option<serde_json::Value>,
}

fn handle(req: EngineRequest) -> EngineResponse {
    let ok_res = |r: NativeResult| EngineResponse {
        id: req.id.clone(),
        ok: r.ok,
        message: r.message,
        data: r.data,
    };

    match req.op.as_str() {
        "ping" => EngineResponse {
            id: req.id,
            ok: true,
            message: "ai-windows-engine ready".into(),
            data: None,
        },
        "capture_screen" => {
            let max_edge = req.params["max_edge"].as_u64().unwrap_or(1280) as u32;
            let quality = req.params["quality"].as_u64().unwrap_or(70) as u8;
            let hwnd = req.params["hwnd"].as_i64().map(|v| v as isize);
            match capture::capture_screen(max_edge, quality, hwnd) {
                Ok(frame) => EngineResponse {
                    id: req.id,
                    ok: true,
                    message: "Captured frame".into(),
                    data: serde_json::to_value(frame).ok(),
                },
                Err(e) => EngineResponse {
                    id: req.id,
                    ok: false,
                    message: e,
                    data: None,
                },
            }
        }
        "capture_fast" => {
            let max_edge = req.params["max_edge"].as_u64().unwrap_or(1280) as u32;
            let quality = req.params["quality"].as_u64().unwrap_or(70) as u8;
            let hwnd = req.params["hwnd"].as_i64().map(|v| v as isize);
            match capture::capture_with_arbitration(max_edge, quality, hwnd) {
                Ok(arb) => EngineResponse {
                    id: req.id,
                    ok: true,
                    message: format!("Captured via {} in {:.2} ms", arb.backend, arb.capture_ms),
                    data: serde_json::to_value(arb).ok(),
                },
                Err(e) => EngineResponse {
                    id: req.id,
                    ok: false,
                    message: e,
                    data: None,
                },
            }
        }
        "check_modifiers" => EngineResponse {
            id: req.id,
            ok: true,
            message: "Modifier state".into(),
            data: serde_json::to_value(input::release_guard::check_modifiers()).ok(),
        },
        "verify_overlay" => ok_res(overlay::verify_click_through_overlay()),
        "register_hotkey_check" => {
            let id = req.params["id"].as_i64().unwrap_or(9001) as i32;
            let modifiers = req.params["modifiers"].as_u64().unwrap_or(0x0007) as u32; // MOD_ALT|MOD_CONTROL|MOD_SHIFT
            let vk = req.params["vk"].as_u64().unwrap_or(0x7B) as u32; // VK_F12
            let fallback = req.params["allow_ll_hook_fallback"].as_bool().unwrap_or(false);
            ok_res(input::register_hotkey_check(id, modifiers, vk, fallback))
        }
        "verify_overlay_focus_steal" => {
            let x = req.params["x"].as_i64().unwrap_or(500) as i32;
            let y = req.params["y"].as_i64().unwrap_or(500) as i32;
            let send_click = req.params["send_click"].as_bool().unwrap_or(true);
            ok_res(overlay::verify_overlay_focus_steal(x, y, send_click))
        }
        "probe_wasapi" => {
            let st = audio::wasapi_loopback::probe_wasapi_endpoints();
            EngineResponse {
                id: req.id,
                ok: st.render_loopback_available || st.capture_mic_available,
                message: st.message.clone(),
                data: serde_json::to_value(st).ok(),
            }
        }
        "run_wasapi_session" => {
            let duration_ms = req.params["duration_ms"].as_u64().unwrap_or(5000);
            let include_mic = req.params["include_mic"].as_bool().unwrap_or(true);
            let raw_mode = req.params["raw_mode"].as_bool().unwrap_or(true);
            let rep = audio::wasapi_loopback::run_wasapi_session(duration_ms, include_mic, raw_mode);
            EngineResponse {
                id: req.id,
                ok: rep.ok,
                message: rep.message.clone(),
                data: serde_json::to_value(rep).ok(),
            }
        }
        "benchmark_h264_mft" => {
            let width = req.params["width"].as_u64().unwrap_or(1280) as u32;
            let height = req.params["height"].as_u64().unwrap_or(720) as u32;
            let fps = req.params["fps"].as_u64().unwrap_or(30) as u32;
            let frames = req.params["frames"].as_u64().unwrap_or(60) as u32;
            let bitrate_bps = req.params["bitrate_bps"].as_u64().unwrap_or(3_000_000) as u32;
            let dump_path = req.params["dump_path"].as_str();
            let test_backpressure = req.params["test_backpressure"].as_bool().unwrap_or(false);
            let use_gradient = req.params["use_gradient"].as_bool().unwrap_or(false);
            let rep = capture::h264_mft::benchmark_h264_mft(
                width,
                height,
                fps,
                frames,
                bitrate_bps,
                dump_path,
                test_backpressure,
                use_gradient,
            );
            EngineResponse {
                id: req.id,
                ok: rep.ok,
                message: rep.message.clone(),
                data: serde_json::to_value(rep).ok(),
            }
        }
        "move_smooth" => {
            let x = req.params["x"].as_i64().unwrap_or(0) as i32;
            let y = req.params["y"].as_i64().unwrap_or(0) as i32;
            ok_res(input::move_mouse_smooth(x, y))
        }
        "click" => {
            let x = req.params["x"].as_i64().unwrap_or(0) as i32;
            let y = req.params["y"].as_i64().unwrap_or(0) as i32;
            let btn = req.params["button"].as_str().unwrap_or("left");
            let count = req.params["count"].as_u64().unwrap_or(1) as u32;
            ok_res(input::click_mouse(x, y, btn, count))
        }
        "type_text" => {
            let text = req.params["text"].as_str().unwrap_or("");
            ok_res(input::type_text(text))
        }
        "press_key" => {
            let key = req.params["key"].as_str().unwrap_or("");
            if key.is_empty() {
                EngineResponse {
                    id: req.id,
                    ok: false,
                    message: "Missing key parameter".into(),
                    data: None,
                }
            } else {
                ok_res(input::press_hotkey(&[key.to_string()]))
            }
        }
        "hotkey" => {
            let keys: Vec<String> = req.params["keys"]
                .as_array()
                .map(|a| a.iter().filter_map(|v| v.as_str().map(String::from)).collect())
                .unwrap_or_default();
            if keys.is_empty() {
                EngineResponse {
                    id: req.id,
                    ok: false,
                    message: "Missing keys parameter".into(),
                    data: None,
                }
            } else {
                ok_res(input::press_hotkey(&keys))
            }
        }
        "release_all" => {
            input::request_cancel_input();
            let res = input::release_all_inputs();
            input::clear_cancel_input();
            ok_res(res)
        }
        "cancel_input" => {
            input::request_cancel_input();
            ok_res(input::release_all_inputs())
        }
        "drag_smooth" => {
            let x1 = req.params["x1"].as_i64().unwrap_or(0) as i32;
            let y1 = req.params["y1"].as_i64().unwrap_or(0) as i32;
            let x2 = req.params["x2"].as_i64().unwrap_or(0) as i32;
            let y2 = req.params["y2"].as_i64().unwrap_or(0) as i32;
            let steps = req.params["steps"].as_u64().unwrap_or(60) as u32;
            let is_async = req.params["async"].as_bool().unwrap_or(false);
            if is_async {
                std::thread::spawn(move || {
                    let _ = input::drag_mouse_smooth(x1, y1, x2, y2, steps);
                });
                EngineResponse {
                    id: req.id,
                    ok: true,
                    message: "drag started".into(),
                    data: Some(serde_json::json!({ "async": true, "steps": steps })),
                }
            } else {
                ok_res(input::drag_mouse_smooth(x1, y1, x2, y2, steps))
            }
        }
        "detect_environment" => {
            #[cfg(windows)]
            {
                use windows::Win32::UI::WindowsAndMessaging::{
                    GetForegroundWindow, GetSystemMetrics, GetWindowLongW, GetWindowRect,
                    GWL_EXSTYLE, GWL_STYLE, SM_CXSCREEN, SM_CYSCREEN, SM_REMOTESESSION,
                    WS_EX_TOPMOST, WS_POPUP, WS_VISIBLE,
                };
                use windows::Win32::Foundation::RECT;
                unsafe {
                    let is_rdp = GetSystemMetrics(SM_REMOTESESSION) != 0;
                    let sw = GetSystemMetrics(SM_CXSCREEN);
                    let sh = GetSystemMetrics(SM_CYSCREEN);
                    let fg = GetForegroundWindow();
                    let mut fullscreen_exclusive = false;
                    if !fg.0.is_null() {
                        let mut r = RECT::default();
                        if GetWindowRect(fg, &mut r).is_ok() {
                            let covers = (r.right - r.left) >= sw && (r.bottom - r.top) >= sh;
                            let style = GetWindowLongW(fg, GWL_STYLE) as u32;
                            let ex_style = GetWindowLongW(fg, GWL_EXSTYLE) as u32;
                            let is_popup = (style & WS_POPUP.0) != 0 && (style & WS_VISIBLE.0) != 0;
                            let is_topmost = (ex_style & WS_EX_TOPMOST.0) != 0;
                            fullscreen_exclusive = covers && (is_popup || is_topmost);
                        }
                    }
                    let warning = if is_rdp {
                        Some("RDP session detected; fall back to GDI capture with degraded fidelity")
                    } else if fullscreen_exclusive {
                        Some("Fullscreen-exclusive/borderless topmost window detected; capture may degrade")
                    } else {
                        None
                    };
                    EngineResponse {
                        id: req.id,
                        ok: true,
                        message: "environment detected".into(),
                        data: Some(serde_json::json!({
                            "is_rdp": is_rdp,
                            "fullscreen_exclusive": fullscreen_exclusive,
                            "screen_w": sw,
                            "screen_h": sh,
                            "warning": warning,
                        })),
                    }
                }
            }
            #[cfg(not(windows))]
            EngineResponse {
                id: req.id,
                ok: true,
                message: "non-windows".into(),
                data: Some(serde_json::json!({ "is_rdp": false, "fullscreen_exclusive": false })),
            }
        }
        "hold_keys_test" => {
            let keys: Vec<String> = req.params["keys"]
                .as_array()
                .map(|a| a.iter().filter_map(|v| v.as_str().map(String::from)).collect())
                .unwrap_or_default();
            ok_res(input::hold_keys_for_test(&keys))
        }
        "hold_mouse_test" => ok_res(input::hold_mouse_left_for_test()),
        "trigger_panic_test" => {
            panic!("Simulated engine panic during held-key test");
        }
        "list_windows" => EngineResponse {
            id: req.id,
            ok: true,
            message: "Listed windows".into(),
            data: serde_json::to_value(applications::list_windows()).ok(),
        },
        "inspect_uia" => {
            let max_el = req.params["max_elements"].as_u64().unwrap_or(40) as usize;
            match accessibility::inspect_foreground_elements(max_el) {
                Ok(els) => EngineResponse {
                    id: req.id,
                    ok: true,
                    message: "UIA elements".into(),
                    data: serde_json::to_value(els).ok(),
                },
                Err(e) => EngineResponse {
                    id: req.id,
                    ok: false,
                    message: e,
                    data: None,
                },
            }
        }
        "uia_element_exists_scoped" => {
            let rid = req.params["runtime_id"].as_str();
            let name = req.params["name"].as_str();
            let hwnd = req.params["hwnd"].as_i64().map(|v| v as isize);
            let (exists, uia_ms) = accessibility::uia_element_exists_scoped(rid, name, hwnd);
            EngineResponse {
                id: req.id,
                ok: true,
                message: if exists { "exists".into() } else { "missing".into() },
                data: Some(serde_json::json!({ "exists": exists, "uia_ms": uia_ms })),
            }
        }
        "store_secret" => {
            let p = req.params["provider"].as_str().unwrap_or("");
            let s = req.params["secret"].as_str().unwrap_or("");
            ok_res(security::store_secret(p, s))
        }
        "speak" => {
            let t = req.params["text"].as_str().unwrap_or("");
            ok_res(audio::speak_windows_tts(t, 1, 95))
        }
        _ => EngineResponse {
            id: req.id,
            ok: false,
            message: format!("Unknown engine op: {}", req.op),
            data: None,
        },
    }
}

fn main() {
    std::panic::set_hook(Box::new(|_| {
        let _ = input::release_all_inputs();
    }));
    let expected_token = std::env::var("AI_WINDOWS_ENGINE_TOKEN").unwrap_or_default();
    let stdin = io::stdin();
    let mut stdout = io::stdout();

    for line in stdin.lock().lines().map_while(Result::ok) {
        let trimmed = line.trim();
        if trimmed.is_empty() {
            continue;
        }
        let resp = match serde_json::from_str::<EngineRequest>(trimmed) {
            Ok(req) => {
                if !expected_token.is_empty() && req.token != expected_token {
                    EngineResponse {
                        id: req.id,
                        ok: false,
                        message: "Invalid per-launch engine token".into(),
                        data: None,
                    }
                } else {
                    handle(req)
                }
            }
            Err(e) => EngineResponse {
                id: "parse_error".into(),
                ok: false,
                message: format!("Invalid NDJSON request: {e}"),
                data: None,
            },
        };
        if let Ok(json_line) = serde_json::to_string(&resp) {
            let _ = writeln!(stdout, "{json_line}");
            let _ = stdout.flush();
        }
    }
}
