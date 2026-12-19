use crate::capture::CaptureFrame;
use base64::{engine::general_purpose::STANDARD as B64, Engine as _};
use image::{codecs::jpeg::JpegEncoder, DynamicImage, ImageBuffer, Rgba};
use std::io::Cursor;
use std::time::{Duration, Instant};

#[cfg(windows)]
use windows::{
    core::Interface,
    Win32::Graphics::Direct3D::D3D_DRIVER_TYPE_UNKNOWN,
    Win32::Graphics::Direct3D11::{
        D3D11CreateDevice, ID3D11Device, ID3D11DeviceContext, ID3D11Texture2D,
        D3D11_CPU_ACCESS_READ, D3D11_CREATE_DEVICE_BGRA_SUPPORT, D3D11_MAPPED_SUBRESOURCE,
        D3D11_MAP_READ, D3D11_SDK_VERSION, D3D11_TEXTURE2D_DESC, D3D11_USAGE_STAGING,
    },
    Win32::Graphics::Dxgi::{
        CreateDXGIFactory1, IDXGIAdapter1, IDXGIFactory1, IDXGIOutput1, IDXGIOutputDuplication,
        IDXGIResource, DXGI_OUTDUPL_FRAME_INFO,
    },
};

#[cfg(windows)]
struct FrameGuard<'a>(&'a IDXGIOutputDuplication);

#[cfg(windows)]
impl Drop for FrameGuard<'_> {
    fn drop(&mut self) {
        unsafe {
            let _ = self.0.ReleaseFrame();
        }
    }
}

pub fn capture_dxgi_dda(max_edge: u32, quality: u8) -> Result<(CaptureFrame, String), String> {
    #[cfg(windows)]
    {
        unsafe {
            let t0 = Instant::now();
            let factory: IDXGIFactory1 =
                CreateDXGIFactory1().map_err(|e| format!("CreateDXGIFactory1 hr=0x{:08X}: {}", e.code().0 as u32, e))?;

            // Find the adapter that owns output 0 (critical on hybrid iGPU + dGPU laptops)
            let mut chosen_adapter: Option<IDXGIAdapter1> = None;
            let mut chosen_output: Option<IDXGIOutput1> = None;
            let mut idx = 0u32;
            while let Ok(adapter) = factory.EnumAdapters1(idx) {
                idx += 1;
                if let Ok(output) = adapter.EnumOutputs(0) {
                    if let Ok(out1) = output.cast::<IDXGIOutput1>() {
                        chosen_adapter = Some(adapter);
                        chosen_output = Some(out1);
                        break;
                    }
                }
            }

            let adapter = chosen_adapter.ok_or_else(|| "No DXGI adapter with active output 0".to_string())?;
            let output1 = chosen_output.ok_or_else(|| "No IDXGIOutput1 on adapter".to_string())?;

            let mut device: Option<ID3D11Device> = None;
            let mut context: Option<ID3D11DeviceContext> = None;
            D3D11CreateDevice(
                &adapter,
                D3D_DRIVER_TYPE_UNKNOWN,
                None,
                D3D11_CREATE_DEVICE_BGRA_SUPPORT,
                None,
                D3D11_SDK_VERSION,
                Some(&mut device),
                None,
                Some(&mut context),
            )
            .map_err(|e| format!("D3D11CreateDevice hr=0x{:08X}: {}", e.code().0 as u32, e))?;

            let device = device.ok_or("No D3D11 device")?;
            let context = context.ok_or("No D3D11 context")?;

            // Bounded retry for E_ACCESSDENIED (0x80070005) async duplication teardown race
            let mut dupl: Option<IDXGIOutputDuplication> = None;
            let mut last_hr = String::new();
            for attempt in 0..5u32 {
                match output1.DuplicateOutput(&device) {
                    Ok(d) => {
                        dupl = Some(d);
                        break;
                    }
                    Err(e) => {
                        let hr = e.code().0 as u32;
                        last_hr = format!("DuplicateOutput hr=0x{hr:08X} ({e})");
                        if hr == 0x80070005 && attempt < 4 {
                            std::thread::sleep(Duration::from_millis(1 << (attempt + 1)));
                            continue;
                        }
                        return Err(last_hr);
                    }
                }
            }
            let dupl = dupl.ok_or(last_hr)?;
            let dupl_ms = t0.elapsed().as_secs_f64() * 1000.0;

            let t_acq = Instant::now();
            let mut frame_info = DXGI_OUTDUPL_FRAME_INFO::default();
            let mut resource: Option<IDXGIResource> = None;
            dupl.AcquireNextFrame(200, &mut frame_info, &mut resource)
                .map_err(|e| format!("AcquireNextFrame hr=0x{:08X}: {}", e.code().0 as u32, e))?;
            let _guard = FrameGuard(&dupl);
            let acq_ms = t_acq.elapsed().as_secs_f64() * 1000.0;

            let resource = resource.ok_or("No DXGI resource")?;
            let tex: ID3D11Texture2D = resource.cast().map_err(|e| format!("Texture2D cast: {e}"))?;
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
                .map_err(|e| format!("CreateTexture2D staging hr=0x{:08X}: {}", e.code().0 as u32, e))?;
            let staging = staging.ok_or("No staging texture")?;
            context.CopyResource(&staging, &tex);

            let mut mapped = D3D11_MAPPED_SUBRESOURCE::default();
            context
                .Map(&staging, 0, D3D11_MAP_READ, 0, Some(&mut mapped))
                .map_err(|e| format!("Map staging hr=0x{:08X}: {}", e.code().0 as u32, e))?;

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

            let t_enc = Instant::now();
            let img: ImageBuffer<Rgba<u8>, Vec<u8>> =
                ImageBuffer::from_raw(w as u32, h as u32, rgba).ok_or("Invalid DDA buffer")?;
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

            let diag = format!("dupl={dupl_ms:.1}ms, acq={acq_ms:.1}ms, map={map_ms:.1}ms, enc={enc_ms:.1}ms");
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
