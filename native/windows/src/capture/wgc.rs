use crate::capture::CaptureFrame;
use base64::{engine::general_purpose::STANDARD as B64, Engine as _};
use image::{codecs::jpeg::JpegEncoder, DynamicImage, ImageBuffer, Rgba};
use std::io::Cursor;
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
struct CachedRawFrame {
    width: u32,
    height: u32,
    rgba: Vec<u8>,
    seq: u64,
    map_ms: f64,
}

#[derive(Clone)]
struct CachedEncodedFrame {
    seq: u64,
    frame: CaptureFrame,
}

#[cfg(windows)]
static ENCODED_CACHE: OnceLock<Mutex<Option<CachedEncodedFrame>>> = OnceLock::new();

#[cfg(windows)]
struct PersistentWgcSession {
    _session: GraphicsCaptureSession,
    _pool: Direct3D11CaptureFramePool,
    latest: Arc<Mutex<Option<CachedRawFrame>>>,
}

#[cfg(windows)]
unsafe impl Send for PersistentWgcSession {}
#[cfg(windows)]
unsafe impl Sync for PersistentWgcSession {}

#[cfg(windows)]
static PERSISTENT_WGC: OnceLock<Mutex<Result<PersistentWgcSession, String>>> = OnceLock::new();

#[cfg(windows)]
fn init_persistent_wgc() -> Result<PersistentWgcSession, String> {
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

        // >=2 buffers (3) with CreateFreeThreaded so FrameArrived fires without UI dispatcher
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

        let latest: Arc<Mutex<Option<CachedRawFrame>>> = Arc::new(Mutex::new(None));
        let latest_cb = Arc::clone(&latest);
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
                                        if let Some((w, h, stg)) = &staging_cache {
                                            context.CopyResource(stg, &tex);
                                            let mut mapped = D3D11_MAPPED_SUBRESOURCE::default();
                                            if context.Map(stg, 0, D3D11_MAP_READ, 0, Some(&mut mapped)).is_ok() {
                                                let wu = *w as usize;
                                                let hu = *h as usize;
                                                let pitch = mapped.RowPitch as usize;
                                                let mut rgba = vec![0u8; wu * hu * 4];
                                                let src_ptr = mapped.pData as *const u8;
                                                for row in 0..hu {
                                                    let src_row = std::slice::from_raw_parts(src_ptr.add(row * pitch), wu * 4);
                                                    let dst_row = &mut rgba[row * wu * 4..(row + 1) * wu * 4];
                                                    dst_row.copy_from_slice(src_row);
                                                    for px in dst_row.chunks_exact_mut(4) {
                                                        px.swap(0, 2);
                                                        px[3] = 255;
                                                    }
                                                }
                                                context.Unmap(stg, 0);
                                                seq_counter += 1;
                                                let map_ms = t_map.elapsed().as_secs_f64() * 1000.0;
                                                if let Ok(mut guard) = latest_cb.lock() {
                                                    *guard = Some(CachedRawFrame {
                                                        width: *w,
                                                        height: *h,
                                                        rgba,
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
                    }
                    Ok(())
                },
            ))
            .map_err(|e| format!("FrameArrived attach: {e}"))?;

        session.StartCapture().map_err(|e| format!("StartCapture hr=0x{:08X}", e.code().0 as u32))?;
        Ok(PersistentWgcSession {
            _session: session,
            _pool: pool,
            latest,
        })
    }
}

pub fn capture_wgc_primary(max_edge: u32, quality: u8) -> Result<(CaptureFrame, String), String> {
    #[cfg(windows)]
    {
        let t0 = Instant::now();
        let holder = PERSISTENT_WGC.get_or_init(|| Mutex::new(init_persistent_wgc()));
        let latest_arc = {
            let guard = holder.lock().map_err(|_| "WGC mutex poisoned".to_string())?;
            match &*guard {
                Ok(sess) => Arc::clone(&sess.latest),
                Err(e) => return Err(e.clone()),
            }
        };

        // Return latest cached frame immediately (or wait up to 800ms for first frame on cold start)
        let mut raw_opt = latest_arc.lock().ok().and_then(|g| g.clone());
        let deadline = Instant::now() + Duration::from_millis(800);
        while raw_opt.is_none() && Instant::now() < deadline {
            std::thread::sleep(Duration::from_millis(5));
            raw_opt = latest_arc.lock().ok().and_then(|g| g.clone());
        }
        let raw = raw_opt.ok_or_else(|| "WGC FrameArrived initial timeout (800ms)".to_string())?;
        let wait_ms = t0.elapsed().as_secs_f64() * 1000.0;

        // Return cached encoded frame immediately when screen seq has not changed
        let enc_cache = ENCODED_CACHE.get_or_init(|| Mutex::new(None));
        if let Ok(g) = enc_cache.lock() {
            if let Some(cached) = &*g {
                if cached.seq == raw.seq {
                    let diag = format!("seq={}, wait={wait_ms:.2}ms, map={:.2}ms, enc=0.00ms(cached)", raw.seq, raw.map_ms);
                    return Ok((cached.frame.clone(), diag));
                }
            }
        }

        let t_enc = Instant::now();
        let img: ImageBuffer<Rgba<u8>, Vec<u8>> =
            ImageBuffer::from_raw(raw.width, raw.height, raw.rgba).ok_or("Invalid WGC buffer")?;
        let mut dyn_img = DynamicImage::ImageRgba8(img);
        let longest = dyn_img.width().max(dyn_img.height());
        if max_edge > 0 && longest > max_edge {
            let scale = max_edge as f32 / longest as f32;
            let nw = ((dyn_img.width() as f32) * scale).round().max(1.0) as u32;
            let nh = ((dyn_img.height() as f32) * scale).round().max(1.0) as u32;
            dyn_img = dyn_img.resize_exact(nw, nh, image::imageops::FilterType::Nearest);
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
        let enc_ms = t_enc.elapsed().as_secs_f64() * 1000.0;

        let cap_frame = CaptureFrame {
            width: rgb.width(),
            height: rgb.height(),
            jpeg_base64: B64.encode(out.into_inner()),
            luma_hash,
        };
        if let Ok(mut g) = enc_cache.lock() {
            *g = Some(CachedEncodedFrame {
                seq: raw.seq,
                frame: cap_frame.clone(),
            });
        }

        let diag = format!("seq={}, wait={wait_ms:.2}ms, map={:.2}ms, enc={enc_ms:.2}ms", raw.seq, raw.map_ms);
        Ok((cap_frame, diag))
    }
    #[cfg(not(windows))]
    {
        let _ = (max_edge, quality);
        Err("Not on Windows".into())
    }
}
