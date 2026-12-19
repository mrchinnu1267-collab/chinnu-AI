use crate::capture::CaptureFrame;
use base64::{engine::general_purpose::STANDARD as B64, Engine as _};
use image::{codecs::jpeg::JpegEncoder, Rgb, RgbImage};
use std::io::Cursor;
use std::sync::mpsc::{self, SyncSender};
use std::sync::{Arc, Mutex, OnceLock};
use std::time::{Duration, Instant};

#[cfg(windows)]
use windows::{
    core::Interface,
    Foundation::TypedEventHandler,
    Graphics::Capture::{
        Direct3D11CaptureFramePool, GraphicsCaptureItem, GraphicsCaptureSession,
    },
    Graphics::DirectX::Direct3D11::IDirect3DDevice,
    Graphics::DirectX::DirectXPixelFormat,
    Win32::Foundation::POINT,
    Win32::Graphics::Direct3D::D3D_DRIVER_TYPE_HARDWARE,
    Win32::Graphics::Direct3D11::{
        D3D11CreateDevice, ID3D11Device, ID3D11DeviceContext, ID3D11Texture2D,
        D3D11_CPU_ACCESS_READ, D3D11_CREATE_DEVICE_BGRA_SUPPORT, D3D11_MAPPED_SUBRESOURCE,
        D3D11_MAP_READ, D3D11_SDK_VERSION, D3D11_TEXTURE2D_DESC, D3D11_USAGE_STAGING,
    },
    Win32::Graphics::Dxgi::IDXGIDevice,
    Win32::Graphics::Gdi::{MonitorFromPoint, MONITOR_DEFAULTTOPRIMARY},
    Win32::System::WinRT::{
        Direct3D11::{CreateDirect3D11DeviceFromDXGIDevice, IDirect3DDxgiInterfaceAccess},
        Graphics::Capture::IGraphicsCaptureItemInterop,
        RoInitialize, RO_INIT_MULTITHREADED,
    },
};

#[derive(Clone)]
struct RawDownscaledRgb {
    width: u32,
    height: u32,
    rgb: Vec<u8>,
    seq: u64,
    map_ms: f64,
}

#[derive(Clone)]
struct EncodedCacheEntry {
    seq: u64,
    map_ms: f64,
    enc_ms: f64,
    frame: CaptureFrame,
}

#[cfg(windows)]
struct PersistentWgcSession {
    _session: GraphicsCaptureSession,
    _pool: Direct3D11CaptureFramePool,
    latest_encoded: Arc<Mutex<Option<EncodedCacheEntry>>>,
}

#[cfg(windows)]
unsafe impl Send for PersistentWgcSession {}
#[cfg(windows)]
unsafe impl Sync for PersistentWgcSession {}

#[cfg(windows)]
static PERSISTENT_WGC: OnceLock<Mutex<Result<PersistentWgcSession, String>>> = OnceLock::new();

fn encode_downscaled_rgb(raw: RawDownscaledRgb, quality: u8) -> Result<EncodedCacheEntry, String> {
    let t_enc = Instant::now();
    let img: RgbImage =
        RgbImage::from_raw(raw.width, raw.height, raw.rgb).ok_or("Invalid RGB buffer")?;

    // Fast 16x16 luma hash directly from subsampled pixels
    let mut luma_hash: u64 = 0;
    let step_x = (raw.width / 16).max(1);
    let step_y = (raw.height / 16).max(1);
    let mut bit = 0;
    for gy in 0..8 {
        for gx in 0..8 {
            let px: &Rgb<u8> = img.get_pixel((gx * step_x).min(raw.width - 1), (gy * step_y).min(raw.height - 1));
            let luma = (px.0[0] as u32 * 77 + px.0[1] as u32 * 150 + px.0[2] as u32 * 29) >> 8;
            if luma > 127 {
                luma_hash |= 1u64 << bit;
            }
            bit += 1;
        }
    }

    let mut out = Cursor::new(Vec::with_capacity(65536));
    let mut enc = JpegEncoder::new_with_quality(&mut out, quality.clamp(20, 95));
    enc.encode_image(&img).map_err(|e| e.to_string())?;
    let enc_ms = t_enc.elapsed().as_secs_f64() * 1000.0;

    Ok(EncodedCacheEntry {
        seq: raw.seq,
        map_ms: raw.map_ms,
        enc_ms,
        frame: CaptureFrame {
            width: raw.width,
            height: raw.height,
            jpeg_base64: B64.encode(out.into_inner()),
            luma_hash,
        },
    })
}

#[cfg(windows)]
fn init_persistent_wgc(max_edge: u32, quality: u8) -> Result<PersistentWgcSession, String> {
    unsafe {
        let _ = RoInitialize(RO_INIT_MULTITHREADED);
        if !GraphicsCaptureSession::IsSupported().unwrap_or(false) {
            return Err("GraphicsCaptureSession::IsSupported() returned false".into());
        }

        let mut device: Option<ID3D11Device> = None;
        let mut context: Option<ID3D11DeviceContext> = None;
        D3D11CreateDevice(
            None,
            D3D_DRIVER_TYPE_HARDWARE,
            None,
            D3D11_CREATE_DEVICE_BGRA_SUPPORT,
            None,
            D3D11_SDK_VERSION,
            Some(&mut device),
            None,
            Some(&mut context),
        )
        .map_err(|e| format!("WGC D3D11CreateDevice hr=0x{:08X}", e.code().0 as u32))?;

        let device = device.ok_or("No D3D11 device")?;
        let context = context.ok_or("No D3D11 context")?;
        let dxgi_device: IDXGIDevice = device.cast().map_err(|e| format!("IDXGIDevice cast: {e}"))?;
        let inspectable = CreateDirect3D11DeviceFromDXGIDevice(&dxgi_device)
            .map_err(|e| format!("CreateDirect3D11DeviceFromDXGIDevice hr=0x{:08X}", e.code().0 as u32))?;
        let d3d_winrt: IDirect3DDevice = inspectable.cast().map_err(|e| format!("IDirect3DDevice cast: {e}"))?;

        let hmon = MonitorFromPoint(POINT { x: 0, y: 0 }, MONITOR_DEFAULTTOPRIMARY);
        let interop = windows::core::factory::<GraphicsCaptureItem, IGraphicsCaptureItemInterop>()
            .map_err(|e| format!("IGraphicsCaptureItemInterop hr=0x{:08X}", e.code().0 as u32))?;
        let item: GraphicsCaptureItem = interop
            .CreateForMonitor(hmon)
            .map_err(|e| format!("CreateForMonitor hr=0x{:08X}", e.code().0 as u32))?;
        let size = item.Size().map_err(|e| format!("item.Size: {e}"))?;

        let pool = Direct3D11CaptureFramePool::CreateFreeThreaded(
            &d3d_winrt,
            DirectXPixelFormat::B8G8R8A8UIntNormalized,
            3,
            size,
        )
        .map_err(|e| format!("CreateFreeThreaded hr=0x{:08X}", e.code().0 as u32))?;

        let session = pool
            .CreateCaptureSession(&item)
            .map_err(|e| format!("CreateCaptureSession hr=0x{:08X}", e.code().0 as u32))?;
        let _ = session.SetIsCursorCaptureEnabled(false);

        let latest_encoded: Arc<Mutex<Option<EncodedCacheEntry>>> = Arc::new(Mutex::new(None));
        let latest_enc_worker = Arc::clone(&latest_encoded);

        // Bounded channel (cap=2): decouples JPEG encode off the capture critical path
        let (tx, rx): (SyncSender<RawDownscaledRgb>, _) = mpsc::sync_channel(2);
        std::thread::spawn(move || {
            for raw in rx {
                if let Ok(entry) = encode_downscaled_rgb(raw, quality) {
                    if let Ok(mut g) = latest_enc_worker.lock() {
                        *g = Some(entry);
                    }
                }
            }
        });

        let mut staging_cache: Option<(u32, u32, ID3D11Texture2D)> = None;
        let mut seq_counter: u64 = 0;

        let _token = pool
            .FrameArrived(&TypedEventHandler::<Direct3D11CaptureFramePool, windows::core::IInspectable>::new(
                move |p, _| {
                    if let Some(p) = p.as_ref() {
                        if let Ok(frame) = p.TryGetNextFrame() {
                            if let Ok(surface) = frame.Surface() {
                                if let Ok(access) = surface.cast::<IDirect3DDxgiInterfaceAccess>() {
                                    if let Ok(tex) = access.GetInterface::<ID3D11Texture2D>() {
                                        let t_map = Instant::now();
                                        let mut desc = D3D11_TEXTURE2D_DESC::default();
                                        tex.GetDesc(&mut desc);
                                        let need_new = match &staging_cache {
                                            Some((cw, ch, _)) => *cw != desc.Width || *ch != desc.Height,
                                            None => true,
                                        };
                                        if need_new {
                                            let mut sdesc = desc;
                                            sdesc.Usage = D3D11_USAGE_STAGING;
                                            sdesc.BindFlags = 0;
                                            sdesc.CPUAccessFlags = D3D11_CPU_ACCESS_READ.0 as u32;
                                            sdesc.MiscFlags = 0;
                                            let mut stg: Option<ID3D11Texture2D> = None;
                                            if device.CreateTexture2D(&sdesc, None, Some(&mut stg)).is_ok() {
                                                if let Some(st) = stg {
                                                    staging_cache = Some((desc.Width, desc.Height, st));
                                                }
                                            }
                                        }
                                        if let Some((sw, sh, stg)) = &staging_cache {
                                            context.CopyResource(stg, &tex);
                                            let mut mapped = D3D11_MAPPED_SUBRESOURCE::default();
                                            if context.Map(stg, 0, D3D11_MAP_READ, 0, Some(&mut mapped)).is_ok() {
                                                // Single-pass downscale + BGRA->RGB directly from mapped surface
                                                let longest = (*sw).max(*sh);
                                                let (dw, dh) = if max_edge > 0 && longest > max_edge {
                                                    let s = max_edge as f64 / longest as f64;
                                                    (((*sw as f64 * s).round() as u32).max(1), ((*sh as f64 * s).round() as u32).max(1))
                                                } else {
                                                    (*sw, *sh)
                                                };
                                                let mut rgb = vec![0u8; (dw * dh * 3) as usize];
                                                let pitch = mapped.RowPitch as usize;
                                                let src_ptr = mapped.pData as *const u8;
                                                for dy in 0..dh {
                                                    let sy = ((dy as u64 * *sh as u64) / dh as u64) as usize;
                                                    let src_row = std::slice::from_raw_parts(src_ptr.add(sy * pitch), (*sw as usize) * 4);
                                                    let dst_row_off = (dy * dw * 3) as usize;
                                                    for dx in 0..dw {
                                                        let sx = ((dx as u64 * *sw as u64) / dw as u64) as usize;
                                                        let sp = sx * 4;
                                                        let dp = dst_row_off + (dx as usize) * 3;
                                                        rgb[dp] = src_row[sp + 2];     // R
                                                        rgb[dp + 1] = src_row[sp + 1]; // G
                                                        rgb[dp + 2] = src_row[sp];     // B
                                                    }
                                                }
                                                context.Unmap(stg, 0);
                                                seq_counter += 1;
                                                let map_ms = t_map.elapsed().as_secs_f64() * 1000.0;
                                                // Drop frame if encoder channel is full (non-blocking)
                                                let _ = tx.try_send(RawDownscaledRgb {
                                                    width: dw,
                                                    height: dh,
                                                    rgb,
                                                    seq: seq_counter,
                                                    map_ms,
                                                });
                                            }
                                        }
                                    }
                                }
                            }
                        }
                    }
                    Ok(())
                },
            ))
            .map_err(|e| format!("FrameArrived attach: {e}"))?;

        session.StartCapture().map_err(|e| format!("StartCapture hr=0x{:08X}", e.code().0 as u32))?;
        Ok(PersistentWgcSession {
            _session: session,
            _pool: pool,
            latest_encoded,
        })
    }
}

pub fn capture_wgc_primary(max_edge: u32, quality: u8) -> Result<(CaptureFrame, String), String> {
    #[cfg(windows)]
    {
        let t0 = Instant::now();
        let holder = PERSISTENT_WGC.get_or_init(|| Mutex::new(init_persistent_wgc(max_edge, quality)));
        let latest_arc = {
            let guard = holder.lock().map_err(|_| "WGC mutex poisoned".to_string())?;
            match &*guard {
                Ok(sess) => Arc::clone(&sess.latest_encoded),
                Err(e) => return Err(e.clone()),
            }
        };

        let mut enc_opt = latest_arc.lock().ok().and_then(|g| g.clone());
        let deadline = Instant::now() + Duration::from_millis(900);
        while enc_opt.is_none() && Instant::now() < deadline {
            std::thread::sleep(Duration::from_millis(3));
            enc_opt = latest_arc.lock().ok().and_then(|g| g.clone());
        }
        let entry = enc_opt.ok_or_else(|| "WGC FrameArrived initial timeout (900ms)".to_string())?;
        let get_ms = t0.elapsed().as_secs_f64() * 1000.0;

        let diag = format!(
            "seq={}, get_cached={get_ms:.2}ms, bg_map={:.2}ms, bg_enc={:.2}ms",
            entry.seq, entry.map_ms, entry.enc_ms
        );
        Ok((entry.frame, diag))
    }
    #[cfg(not(windows))]
    {
        let _ = (max_edge, quality);
        Err("Not on Windows".into())
    }
}
