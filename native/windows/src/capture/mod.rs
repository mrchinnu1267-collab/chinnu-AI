pub mod dda;
pub mod h264_mft;
pub mod wgc;

use base64::{engine::general_purpose::STANDARD as B64, Engine as _};
use image::{codecs::jpeg::JpegEncoder, DynamicImage, ImageBuffer, Rgba};
use serde::{Deserialize, Serialize};
use std::io::Cursor;
use std::time::Instant;

#[cfg(windows)]
use windows::Win32::Graphics::Gdi::{
    BitBlt, CreateCompatibleBitmap, CreateCompatibleDC, DeleteDC, DeleteObject, GetDC, GetDIBits,
    ReleaseDC, SelectObject, BITMAPINFO, BITMAPINFOHEADER, BI_RGB, DIB_RGB_COLORS, SRCCOPY,
};
#[cfg(windows)]
use windows::Win32::UI::WindowsAndMessaging::{
    GetSystemMetrics, GetWindowRect, SM_CXSCREEN, SM_CYSCREEN,
};

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct CaptureFrame {
    pub width: u32,
    pub height: u32,
    pub jpeg_base64: String,
    pub luma_hash: u64,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct CaptureAttempt {
    pub backend: String,
    pub ok: bool,
    pub error: Option<String>,
    pub stage_timings: Option<String>,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct ArbitratedCapture {
    pub backend: String,
    pub reduced_fidelity: bool,
    pub fallback_reason: Option<String>,
    pub stage_timings: Option<String>,
    pub attempts: Vec<CaptureAttempt>,
    pub capture_ms: f64,
    pub frame: CaptureFrame,
}

pub fn capture_with_arbitration(max_edge: u32, quality: u8, hwnd_opt: Option<isize>) -> Result<ArbitratedCapture, String> {
    let t0 = Instant::now();
    let mut attempts: Vec<CaptureAttempt> = Vec::new();
    let mut fallback_reason: Option<String> = None;

    if hwnd_opt.is_none() {
        // 1. Primary: WGC (Windows.Graphics.Capture)
        match wgc::capture_wgc_primary(max_edge, quality) {
            Ok((frame, diag)) => {
                attempts.push(CaptureAttempt {
                    backend: "wgc".into(),
                    ok: true,
                    error: None,
                    stage_timings: Some(diag.clone()),
                });
                return Ok(ArbitratedCapture {
                    backend: "wgc".into(),
                    reduced_fidelity: false,
                    fallback_reason: None,
                    stage_timings: Some(diag),
                    attempts,
                    capture_ms: t0.elapsed().as_secs_f64() * 1000.0,
                    frame,
                });
            }
            Err(e) => {
                fallback_reason = Some(e.clone());
                attempts.push(CaptureAttempt {
                    backend: "wgc".into(),
                    ok: false,
                    error: Some(e),
                    stage_timings: None,
                });
            }
        }

        // 2. Secondary: DXGI Desktop Duplication (DDA)
        match dda::capture_dxgi_dda(max_edge, quality) {
            Ok((frame, diag)) => {
                attempts.push(CaptureAttempt {
                    backend: "dxgi_dda".into(),
                    ok: true,
                    error: None,
                    stage_timings: Some(diag.clone()),
                });
                return Ok(ArbitratedCapture {
                    backend: "dxgi_dda".into(),
                    reduced_fidelity: false,
                    fallback_reason,
                    stage_timings: Some(diag),
                    attempts,
                    capture_ms: t0.elapsed().as_secs_f64() * 1000.0,
                    frame,
                });
            }
            Err(reason) => {
                fallback_reason = Some(reason.clone());
                attempts.push(CaptureAttempt {
                    backend: "dxgi_dda".into(),
                    ok: false,
                    error: Some(reason),
                    stage_timings: None,
                });
            }
        }
    }

    // 3. Last-resort fallback: GDI BitBlt
    let frame = capture_screen(max_edge, quality, hwnd_opt)?;
    attempts.push(CaptureAttempt {
        backend: "gdi_bitblt_fallback".into(),
        ok: true,
        error: None,
        stage_timings: None,
    });
    Ok(ArbitratedCapture {
        backend: "gdi_bitblt_fallback".into(),
        reduced_fidelity: hwnd_opt.is_none(),
        fallback_reason,
        stage_timings: None,
        attempts,
        capture_ms: t0.elapsed().as_secs_f64() * 1000.0,
        frame,
    })
}

pub fn capture_screen(max_edge: u32, quality: u8, hwnd_opt: Option<isize>) -> Result<CaptureFrame, String> {
    #[cfg(windows)]
    {
        unsafe {
            let (src_x, src_y, src_w, src_h) = if let Some(hwnd_val) = hwnd_opt {
                let mut rect = windows::Win32::Foundation::RECT::default();
                let hwnd = windows::Win32::Foundation::HWND(hwnd_val as *mut _);
                if GetWindowRect(hwnd, &mut rect).is_ok() {
                    let w = (rect.right - rect.left).max(1);
                    let h = (rect.bottom - rect.top).max(1);
                    (rect.left, rect.top, w, h)
                } else {
                    (0, 0, GetSystemMetrics(SM_CXSCREEN).max(1), GetSystemMetrics(SM_CYSCREEN).max(1))
                }
            } else {
                (0, 0, GetSystemMetrics(SM_CXSCREEN).max(1), GetSystemMetrics(SM_CYSCREEN).max(1))
            };

            let hdc_screen = GetDC(None);
            let hdc_mem = CreateCompatibleDC(hdc_screen);
            let hbm = CreateCompatibleBitmap(hdc_screen, src_w, src_h);
            let old = SelectObject(hdc_mem, hbm);

            let _ = BitBlt(hdc_mem, 0, 0, src_w, src_h, hdc_screen, src_x, src_y, SRCCOPY);

            let mut bmi = BITMAPINFO {
                bmiHeader: BITMAPINFOHEADER {
                    biSize: std::mem::size_of::<BITMAPINFOHEADER>() as u32,
                    biWidth: src_w,
                    biHeight: -src_h, // top-down
                    biPlanes: 1,
                    biBitCount: 32,
                    biCompression: BI_RGB.0,
                    ..Default::default()
                },
                ..Default::default()
            };

            let mut buf = vec![0u8; (src_w * src_h * 4) as usize];
            let lines = GetDIBits(
                hdc_mem,
                hbm,
                0,
                src_h as u32,
                Some(buf.as_mut_ptr() as *mut _),
                &mut bmi,
                DIB_RGB_COLORS,
            );

            SelectObject(hdc_mem, old);
            let _ = DeleteObject(hbm);
            let _ = DeleteDC(hdc_mem);
            ReleaseDC(None, hdc_screen);

            if lines == 0 {
                return Err("GetDIBits failed".into());
            }

            // BGRA -> RGBA
            for chunk in buf.chunks_exact_mut(4) {
                chunk.swap(0, 2);
                chunk[3] = 255;
            }

            let img: ImageBuffer<Rgba<u8>, Vec<u8>> =
                ImageBuffer::from_raw(src_w as u32, src_h as u32, buf)
                    .ok_or_else(|| "Invalid image buffer".to_string())?;
            let mut dyn_img = DynamicImage::ImageRgba8(img);

            let longest = dyn_img.width().max(dyn_img.height());
            if max_edge > 0 && longest > max_edge {
                let scale = max_edge as f32 / longest as f32;
                let nw = ((dyn_img.width() as f32) * scale).round().max(1.0) as u32;
                let nh = ((dyn_img.height() as f32) * scale).round().max(1.0) as u32;
                dyn_img = dyn_img.resize_exact(nw, nh, image::imageops::FilterType::Triangle);
            }

            let rgb = dyn_img.to_rgb8();
            let thumb = DynamicImage::ImageRgb8(rgb.clone())
                .resize_exact(16, 16, image::imageops::FilterType::Nearest)
                .to_luma8();
            let mut luma_hash: u64 = 0;
            for (i, p) in thumb.pixels().enumerate().take(64) {
                if p.0[0] > 127 {
                    luma_hash |= 1u64 << i;
                }
            }

            let mut out = Cursor::new(Vec::new());
            let mut enc = JpegEncoder::new_with_quality(&mut out, quality.clamp(20, 95));
            enc.encode_image(&rgb).map_err(|e| e.to_string())?;

            Ok(CaptureFrame {
                width: rgb.width(),
                height: rgb.height(),
                jpeg_base64: B64.encode(out.into_inner()),
                luma_hash,
            })
        }
    }
    #[cfg(not(windows))]
    {
        let _ = (max_edge, quality, hwnd_opt);
        Err("Not on Windows".into())
    }
}
