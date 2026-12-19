use crate::capture::CaptureFrame;
use base64::{engine::general_purpose::STANDARD as B64, Engine as _};
use image::{codecs::jpeg::JpegEncoder, DynamicImage, ImageBuffer, Rgba};
use std::io::Cursor;
use std::sync::mpsc;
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
    Win32::Graphics::Direct3D::D3D_DRIVER_TYPE_HARDWARE,
    Win32::Graphics::Direct3D11::{
        D3D11CreateDevice, ID3D11Device, ID3D11DeviceContext, ID3D11Texture2D,
        D3D11_CPU_ACCESS_READ, D3D11_CREATE_DEVICE_BGRA_SUPPORT, D3D11_MAPPED_SUBRESOURCE,
        D3D11_MAP_READ, D3D11_SDK_VERSION, D3D11_TEXTURE2D_DESC, D3D11_USAGE_STAGING,
    },
    Win32::Graphics::Dxgi::IDXGIDevice,
    Win32::Graphics::Gdi::{MonitorFromPoint, MONITOR_DEFAULTTOPRIMARY},
    Win32::Foundation::POINT,
    Win32::System::WinRT::{
        Direct3D11::{CreateDirect3D11DeviceFromDXGIDevice, IDirect3DDxgiInterfaceAccess},
        Graphics::Capture::IGraphicsCaptureItemInterop,
        RoInitialize, RO_INIT_MULTITHREADED,
    },
};

pub fn capture_wgc_primary(max_edge: u32, quality: u8) -> Result<(CaptureFrame, String), String> {
    #[cfg(windows)]
    {
        unsafe {
            let t0 = Instant::now();
            let _ = RoInitialize(RO_INIT_MULTITHREADED);

            let supported = GraphicsCaptureSession::IsSupported().unwrap_or(false);
            if !supported {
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
                .map_err(|e| format!("IGraphicsCaptureItemInterop factory hr=0x{:08X}", e.code().0 as u32))?;
            let item: GraphicsCaptureItem = interop
                .CreateForMonitor(hmon)
                .map_err(|e| format!("CreateForMonitor hr=0x{:08X}", e.code().0 as u32))?;
            let size = item.Size().map_err(|e| format!("item.Size: {e}"))?;

            let frame_pool = Direct3D11CaptureFramePool::CreateFreeThreaded(
                &d3d_winrt,
                DirectXPixelFormat::B8G8R8A8UIntNormalized,
                1,
                size,
            )
            .map_err(|e| format!("CreateFreeThreaded hr=0x{:08X}", e.code().0 as u32))?;

            let session = frame_pool
                .CreateCaptureSession(&item)
                .map_err(|e| format!("CreateCaptureSession hr=0x{:08X}", e.code().0 as u32))?;
            let _ = session.SetIsCursorCaptureEnabled(false);

            let (tx, rx) = mpsc::channel();
            let token = frame_pool
                .FrameArrived(&TypedEventHandler::<Direct3D11CaptureFramePool, windows::core::IInspectable>::new(
                    move |pool, _| {
                        if let Some(pool) = pool.as_ref() {
                            if let Ok(frame) = pool.TryGetNextFrame() {
                                let _ = tx.send(frame);
                            }
                        }
                        Ok(())
                    },
                ))
                .map_err(|e| format!("FrameArrived attach: {e}"))?;

            session.StartCapture().map_err(|e| format!("StartCapture hr=0x{:08X}", e.code().0 as u32))?;

            let frame = rx
                .recv_timeout(Duration::from_millis(600))
                .map_err(|_| "WGC FrameArrived timeout (600ms)".to_string())?;
            let wgc_wait_ms = t0.elapsed().as_secs_f64() * 1000.0;

            let surface = frame.Surface().map_err(|e| format!("frame.Surface: {e}"))?;
            let access: IDirect3DDxgiInterfaceAccess = surface.cast().map_err(|e| format!("InterfaceAccess: {e}"))?;
            let tex: ID3D11Texture2D = access.GetInterface().map_err(|e| format!("GetInterface Texture2D: {e}"))?;

            let mut desc = D3D11_TEXTURE2D_DESC::default();
            tex.GetDesc(&mut desc);
            desc.Usage = D3D11_USAGE_STAGING;
            desc.BindFlags = 0;
            desc.CPUAccessFlags = D3D11_CPU_ACCESS_READ.0 as u32;
            desc.MiscFlags = 0;

            let t_map = Instant::now();
            let mut staging: Option<ID3D11Texture2D> = None;
            device
                .CreateTexture2D(&desc, None, Some(&mut staging))
                .map_err(|e| format!("WGC staging CreateTexture2D: {e}"))?;
            let staging = staging.ok_or("No staging texture")?;
            context.CopyResource(&staging, &tex);

            let mut mapped = D3D11_MAPPED_SUBRESOURCE::default();
            context
                .Map(&staging, 0, D3D11_MAP_READ, 0, Some(&mut mapped))
                .map_err(|e| format!("WGC Map: {e}"))?;

            let w = desc.Width as usize;
            let h = desc.Height as usize;
            let pitch = mapped.RowPitch as usize;
            let mut rgba = vec![0u8; w * h * 4];
            let src_ptr = mapped.pData as *const u8;
            for row in 0..h {
                let src_row = std::slice::from_raw_parts(src_ptr.add(row * pitch), w * 4);
                let dst_row = &mut rgba[row * w * 4..(row + 1) * w * 4];
                dst_row.copy_from_slice(src_row);
                for px in dst_row.chunks_exact_mut(4) {
                    px.swap(0, 2);
                    px[3] = 255;
                }
            }
            context.Unmap(&staging, 0);
            let map_ms = t_map.elapsed().as_secs_f64() * 1000.0;

            let _ = frame_pool.RemoveFrameArrived(token);
            let _ = session.Close();
            let _ = frame_pool.Close();

            let t_enc = Instant::now();
            let img: ImageBuffer<Rgba<u8>, Vec<u8>> =
                ImageBuffer::from_raw(w as u32, h as u32, rgba).ok_or("Invalid WGC buffer")?;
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
            let enc_ms = t_enc.elapsed().as_secs_f64() * 1000.0;

            let diag = format!("wgc_wait={wgc_wait_ms:.1}ms, map={map_ms:.1}ms, enc={enc_ms:.1}ms");
            Ok((
                CaptureFrame {
                    width: rgb.width(),
                    height: rgb.height(),
                    jpeg_base64: B64.encode(out.into_inner()),
                    luma_hash,
                },
                diag,
            ))
        }
    }
    #[cfg(not(windows))]
    {
        let _ = (max_edge, quality);
        Err("Not on Windows".into())
    }
}
