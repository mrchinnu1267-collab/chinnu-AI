use crate::capture::CaptureFrame;
use base64::{engine::general_purpose::STANDARD as B64, Engine as _};
use image::{codecs::jpeg::JpegEncoder, DynamicImage, ImageBuffer, Rgba};
use std::io::Cursor;

#[cfg(windows)]
use windows::{
    core::Interface,
    Win32::Graphics::Direct3D::D3D_DRIVER_TYPE_HARDWARE,
    Win32::Graphics::Direct3D11::{
        D3D11CreateDevice, ID3D11Device, ID3D11DeviceContext, ID3D11Texture2D,
        D3D11_CPU_ACCESS_READ, D3D11_CREATE_DEVICE_BGRA_SUPPORT, D3D11_MAPPED_SUBRESOURCE,
        D3D11_MAP_READ, D3D11_SDK_VERSION, D3D11_TEXTURE2D_DESC, D3D11_USAGE_STAGING,
    },
    Win32::Graphics::Dxgi::{
        IDXGIDevice, IDXGIOutput1, IDXGIResource, DXGI_OUTDUPL_FRAME_INFO,
    },
};

pub fn capture_dxgi_dda(max_edge: u32, quality: u8) -> Result<CaptureFrame, String> {
    #[cfg(windows)]
    {
        unsafe {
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
            .map_err(|e| format!("D3D11CreateDevice failed: {e}"))?;

            let device = device.ok_or("No D3D11 device")?;
            let context = context.ok_or("No D3D11 context")?;
            let dxgi_device: IDXGIDevice = device.cast().map_err(|e| format!("IDXGIDevice cast: {e}"))?;
            let adapter = dxgi_device.GetAdapter().map_err(|e| format!("GetAdapter: {e}"))?;
            let output = adapter.EnumOutputs(0).map_err(|e| format!("EnumOutputs(0): {e}"))?;
            let output1: IDXGIOutput1 = output.cast().map_err(|e| format!("IDXGIOutput1 cast: {e}"))?;
            let dupl = output1
                .DuplicateOutput(&device)
                .map_err(|e| format!("DuplicateOutput failed: {e}"))?;

            let mut frame_info = DXGI_OUTDUPL_FRAME_INFO::default();
            let mut resource: Option<IDXGIResource> = None;
            // Acquire next frame (up to 150ms wait for fresh desktop surface)
            dupl.AcquireNextFrame(150, &mut frame_info, &mut resource)
                .map_err(|e| format!("AcquireNextFrame failed: {e}"))?;

            let resource = resource.ok_or("No DXGI resource")?;
            let tex: ID3D11Texture2D = resource.cast().map_err(|e| format!("Texture2D cast: {e}"))?;
            let mut desc = D3D11_TEXTURE2D_DESC::default();
            tex.GetDesc(&mut desc);

            desc.Usage = D3D11_USAGE_STAGING;
            desc.BindFlags = 0;
            desc.CPUAccessFlags = D3D11_CPU_ACCESS_READ.0 as u32;
            desc.MiscFlags = 0;

            let mut staging: Option<ID3D11Texture2D> = None;
            device
                .CreateTexture2D(&desc, None, Some(&mut staging))
                .map_err(|e| format!("CreateTexture2D staging: {e}"))?;
            let staging = staging.ok_or("No staging texture")?;
            context.CopyResource(&staging, &tex);

            let mut mapped = D3D11_MAPPED_SUBRESOURCE::default();
            context
                .Map(&staging, 0, D3D11_MAP_READ, 0, Some(&mut mapped))
                .map_err(|e| format!("Map staging: {e}"))?;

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
                    px.swap(0, 2); // BGRA -> RGBA
                    px[3] = 255;
                }
            }
            context.Unmap(&staging, 0);
            let _ = dupl.ReleaseFrame();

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
        let _ = (max_edge, quality);
        Err("Not on Windows".into())
    }
}
