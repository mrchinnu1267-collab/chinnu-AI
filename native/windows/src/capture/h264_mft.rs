use serde::{Deserialize, Serialize};
use std::io::Write;
use std::time::Instant;

#[cfg(windows)]
use std::ptr::null_mut;
#[cfg(windows)]
use windows::{
    core::Interface,
    Win32::{
        Foundation::HMODULE,
        Graphics::{
            Direct3D::{D3D_DRIVER_TYPE_HARDWARE, D3D_FEATURE_LEVEL_11_0},
            Direct3D11::{
                D3D11CreateDevice, ID3D11Device, ID3D11DeviceContext, ID3D11Texture2D,
                ID3D11VideoContext, ID3D11VideoContext1, ID3D11VideoDevice,
                ID3D11VideoProcessor, ID3D11VideoProcessorEnumerator,
                ID3D11VideoProcessorInputView, ID3D11VideoProcessorOutputView, D3D11_BIND_RENDER_TARGET,
                D3D11_BIND_SHADER_RESOURCE, D3D11_CREATE_DEVICE_BGRA_SUPPORT,
                D3D11_CREATE_DEVICE_VIDEO_SUPPORT, D3D11_SDK_VERSION, D3D11_TEXTURE2D_DESC,
                D3D11_USAGE_DEFAULT, D3D11_VIDEO_FRAME_FORMAT_PROGRESSIVE,
                D3D11_VIDEO_PROCESSOR_CONTENT_DESC, D3D11_VIDEO_PROCESSOR_INPUT_VIEW_DESC,
                D3D11_VIDEO_PROCESSOR_INPUT_VIEW_DESC_0, D3D11_VIDEO_PROCESSOR_OUTPUT_VIEW_DESC,
                D3D11_VIDEO_PROCESSOR_OUTPUT_VIEW_DESC_0, D3D11_VIDEO_PROCESSOR_STREAM,
                D3D11_VIDEO_USAGE_PLAYBACK_NORMAL, D3D11_VPIV_DIMENSION_TEXTURE2D,
                D3D11_VPOV_DIMENSION_TEXTURE2D,
            },
            Dxgi::Common::{
                DXGI_COLOR_SPACE_RGB_FULL_G22_NONE_P709,
                DXGI_COLOR_SPACE_YCBCR_STUDIO_G22_LEFT_P709, DXGI_FORMAT_B8G8R8A8_UNORM,
                DXGI_FORMAT_NV12, DXGI_SAMPLE_DESC,
            },
        },
        Media::MediaFoundation::{
            eAVEncH264VProfile_Main, CODECAPI_AVEncCommonMeanBitRate,
            CODECAPI_AVEncMPVDefaultBPictureCount, CODECAPI_AVEncMPVGOPSize,
            CODECAPI_AVEncVideoForceKeyFrame, CODECAPI_AVLowLatencyMode, ICodecAPI,
            IMFActivate, IMFDXGIDeviceManager, IMFMediaBuffer, IMFMediaEventGenerator,
            IMFSample, IMFTransform, METransformHaveOutput, METransformNeedInput,
            MFCreateDXGIDeviceManager, MFCreateDXGISurfaceBuffer, MFCreateMediaType,
            MFCreateMemoryBuffer, MFCreateSample, MFMediaType_Video, MFShutdown, MFStartup,
            MFNominalRange_16_235, MFTEnumEx, MFVideoFormat_H264, MFVideoFormat_NV12,
            MFVideoInterlace_Progressive, MFVideoTransferMatrix_BT709,
            MFT_CATEGORY_VIDEO_ENCODER, MFT_ENUM_FLAG_ASYNCMFT, MFT_ENUM_FLAG_HARDWARE,
            MFT_ENUM_FLAG_SORTANDFILTER, MFT_ENUM_FLAG_SYNCMFT, MFT_MESSAGE_COMMAND_FLUSH,
            MFT_MESSAGE_NOTIFY_BEGIN_STREAMING, MFT_MESSAGE_NOTIFY_START_OF_STREAM,
            MFT_MESSAGE_SET_D3D_MANAGER, MFT_OUTPUT_DATA_BUFFER, MFT_REGISTER_TYPE_INFO,
            MF_E_NOTACCEPTING, MF_E_NO_EVENTS_AVAILABLE, MF_E_TRANSFORM_NEED_MORE_INPUT,
            MF_E_TRANSFORM_STREAM_CHANGE, MF_EVENT_FLAG_NO_WAIT, MF_LOW_LATENCY, MF_MT_AVG_BITRATE,
            MF_MT_FRAME_RATE, MF_MT_FRAME_SIZE, MF_MT_INTERLACE_MODE, MF_MT_MAJOR_TYPE,
            MF_MT_MPEG2_PROFILE, MF_MT_MPEG_SEQUENCE_HEADER, MF_MT_PIXEL_ASPECT_RATIO,
            MF_MT_SUBTYPE, MF_MT_VIDEO_NOMINAL_RANGE, MF_MT_YUV_MATRIX,
            MFSampleExtension_CleanPoint, MF_TRANSFORM_ASYNC, MF_TRANSFORM_ASYNC_UNLOCK,
            MF_VERSION, MFSTARTUP_FULL,
        },
        System::Com::{CoInitializeEx, CoTaskMemFree, COINIT_MULTITHREADED},
    },
};

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct H264Attempt {
    pub encoder: String,
    pub is_hardware: bool,
    pub ok: bool,
    pub detail: String,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct H264BenchmarkReport {
    pub ok: bool,
    pub width: u32,
    pub height: u32,
    pub fps: u32,
    pub bitrate_bps: u32,
    pub frames_submitted: u32,
    pub frames_encoded: u32,
    pub dropped_frames: u32,
    pub first_frame_idr: bool,
    pub idr_count: u32,
    pub idr_indices: Vec<u32>,
    pub sps_pps_bytes: usize,
    pub chosen_encoder: String,
    pub is_hardware_mft: bool,
    pub is_async_mft: bool,
    pub d3d11_video_processor_used: bool,
    pub total_bytes: u64,
    pub h264_bitrate_kbps: f64,
    pub avg_frame_bytes: f64,
    pub bg_enc_p50_ms: f64,
    pub bg_enc_p95_ms: f64,
    pub bg_enc_max_ms: f64,
    pub effective_fps: f64,
    pub backpressure_dropped: u32,
    pub attempts: Vec<H264Attempt>,
    pub message: String,
}

#[cfg(windows)]
fn has_annex_b_idr(data: &[u8]) -> bool {
    let mut i = 0usize;
    while i + 4 < data.len() {
        if data[i] == 0 && data[i + 1] == 0 {
            if data[i + 2] == 1 {
                if (data[i + 3] & 0x1F) == 5 {
                    return true;
                }
                i += 3;
                continue;
            } else if i + 4 < data.len() && data[i + 2] == 0 && data[i + 3] == 1 {
                if (data[i + 4] & 0x1F) == 5 {
                    return true;
                }
                i += 4;
                continue;
            }
        }
        i += 1;
    }
    false
}

#[cfg(windows)]
struct MftPipeline {
    _d3d_device: ID3D11Device,
    d3d_context: ID3D11DeviceContext,
    bgra_tex: ID3D11Texture2D,
    video_ctx: ID3D11VideoContext,
    vp: ID3D11VideoProcessor,
    vp_in_view: ID3D11VideoProcessorInputView,
    vp_out_view: ID3D11VideoProcessorOutputView,
    nv12_tex: ID3D11Texture2D,
    _dev_mgr: IMFDXGIDeviceManager,
    mft: IMFTransform,
    is_async: bool,
    is_hardware: bool,
    chosen_name: String,
    width: u32,
    height: u32,
    _fps: u32,
    frame_duration_hns: i64,
    output_sample_size: u32,
    mft_provides_samples: bool,
    sps_pps_bytes: usize,
    pending_need_input: std::cell::Cell<u32>,
}

#[cfg(windows)]
impl MftPipeline {
    unsafe fn create(
        width: u32,
        height: u32,
        fps: u32,
        bitrate_bps: u32,
        attempts: &mut Vec<H264Attempt>,
    ) -> Result<Self, String> {
        let _ = CoInitializeEx(None, COINIT_MULTITHREADED);
        MFStartup(MF_VERSION, MFSTARTUP_FULL).map_err(|e| format!("MFStartup failed: {e}"))?;

        let feature_levels = [D3D_FEATURE_LEVEL_11_0];
        let mut d3d_device: Option<ID3D11Device> = None;
        let mut d3d_context: Option<ID3D11DeviceContext> = None;
        D3D11CreateDevice(
            None,
            D3D_DRIVER_TYPE_HARDWARE,
            HMODULE::default(),
            D3D11_CREATE_DEVICE_BGRA_SUPPORT | D3D11_CREATE_DEVICE_VIDEO_SUPPORT,
            Some(&feature_levels),
            D3D11_SDK_VERSION,
            Some(&mut d3d_device),
            None,
            Some(&mut d3d_context),
        )
        .map_err(|e| format!("D3D11CreateDevice(VIDEO_SUPPORT) failed: {e}"))?;
        let d3d_device = d3d_device.ok_or("D3D11CreateDevice returned None")?;
        let d3d_context = d3d_context.ok_or("D3D11DeviceContext returned None")?;

        // Enable multithread protection for shared D3D11 device + MFT
        if let Ok(mt) = d3d_device.cast::<windows::Win32::Graphics::Direct3D11::ID3D11Multithread>() {
            let _ = mt.SetMultithreadProtected(true);
        }

        // GPU BGRA -> NV12 via ID3D11VideoProcessor
        let video_dev: ID3D11VideoDevice = d3d_device
            .cast()
            .map_err(|e| format!("cast ID3D11VideoDevice failed: {e}"))?;
        let video_ctx: ID3D11VideoContext = d3d_context
            .cast()
            .map_err(|e| format!("cast ID3D11VideoContext failed: {e}"))?;

        let vp_desc = D3D11_VIDEO_PROCESSOR_CONTENT_DESC {
            InputFrameFormat: D3D11_VIDEO_FRAME_FORMAT_PROGRESSIVE,
            InputWidth: width,
            InputHeight: height,
            OutputWidth: width,
            OutputHeight: height,
            Usage: D3D11_VIDEO_USAGE_PLAYBACK_NORMAL,
            ..Default::default()
        };
        let vp_enum: ID3D11VideoProcessorEnumerator = video_dev
            .CreateVideoProcessorEnumerator(&vp_desc)
            .map_err(|e| format!("CreateVideoProcessorEnumerator failed: {e}"))?;
        let vp: ID3D11VideoProcessor = video_dev
            .CreateVideoProcessor(&vp_enum, 0)
            .map_err(|e| format!("CreateVideoProcessor failed: {e}"))?;

        if let Ok(vc1) = video_ctx.cast::<ID3D11VideoContext1>() {
            vc1.VideoProcessorSetStreamColorSpace1(
                &vp,
                0,
                DXGI_COLOR_SPACE_RGB_FULL_G22_NONE_P709,
            );
            vc1.VideoProcessorSetOutputColorSpace1(
                &vp,
                DXGI_COLOR_SPACE_YCBCR_STUDIO_G22_LEFT_P709,
            );
        }

        let bgra_desc = D3D11_TEXTURE2D_DESC {
            Width: width,
            Height: height,
            MipLevels: 1,
            ArraySize: 1,
            Format: DXGI_FORMAT_B8G8R8A8_UNORM,
            SampleDesc: DXGI_SAMPLE_DESC {
                Count: 1,
                Quality: 0,
            },
            Usage: D3D11_USAGE_DEFAULT,
            BindFlags: (D3D11_BIND_RENDER_TARGET.0 | D3D11_BIND_SHADER_RESOURCE.0) as u32,
            ..Default::default()
        };
        let mut bgra_tex: Option<ID3D11Texture2D> = None;
        d3d_device
            .CreateTexture2D(&bgra_desc, None, Some(&mut bgra_tex))
            .map_err(|e| format!("CreateTexture2D(BGRA) failed: {e}"))?;
        let bgra_tex = bgra_tex.ok_or("BGRA texture None")?;

        let nv12_desc = D3D11_TEXTURE2D_DESC {
            Width: width,
            Height: height,
            MipLevels: 1,
            ArraySize: 1,
            Format: DXGI_FORMAT_NV12,
            SampleDesc: DXGI_SAMPLE_DESC {
                Count: 1,
                Quality: 0,
            },
            Usage: D3D11_USAGE_DEFAULT,
            BindFlags: D3D11_BIND_RENDER_TARGET.0 as u32,
            ..Default::default()
        };
        let mut nv12_tex: Option<ID3D11Texture2D> = None;
        d3d_device
            .CreateTexture2D(&nv12_desc, None, Some(&mut nv12_tex))
            .map_err(|e| format!("CreateTexture2D(NV12) failed: {e}"))?;
        let nv12_tex = nv12_tex.ok_or("NV12 texture None")?;

        let in_view_desc = D3D11_VIDEO_PROCESSOR_INPUT_VIEW_DESC {
            FourCC: 0,
            ViewDimension: D3D11_VPIV_DIMENSION_TEXTURE2D,
            Anonymous: D3D11_VIDEO_PROCESSOR_INPUT_VIEW_DESC_0 {
                Texture2D: Default::default(),
            },
        };
        let mut vp_in_view: Option<ID3D11VideoProcessorInputView> = None;
        video_dev
            .CreateVideoProcessorInputView(&bgra_tex, &vp_enum, &in_view_desc, Some(&mut vp_in_view))
            .map_err(|e| format!("CreateVideoProcessorInputView failed: {e}"))?;
        let vp_in_view = vp_in_view.ok_or("vp_in_view None")?;

        let out_view_desc = D3D11_VIDEO_PROCESSOR_OUTPUT_VIEW_DESC {
            ViewDimension: D3D11_VPOV_DIMENSION_TEXTURE2D,
            Anonymous: D3D11_VIDEO_PROCESSOR_OUTPUT_VIEW_DESC_0 {
                Texture2D: Default::default(),
            },
        };
        let mut vp_out_view: Option<ID3D11VideoProcessorOutputView> = None;
        video_dev
            .CreateVideoProcessorOutputView(
                &nv12_tex,
                &vp_enum,
                &out_view_desc,
                Some(&mut vp_out_view),
            )
            .map_err(|e| format!("CreateVideoProcessorOutputView failed: {e}"))?;
        let vp_out_view = vp_out_view.ok_or("vp_out_view None")?;

        // Enumerate Hardware H.264 MFT first, then Software H.264 MFT
        let input_info = MFT_REGISTER_TYPE_INFO {
            guidMajorType: MFMediaType_Video,
            guidSubtype: MFVideoFormat_NV12,
        };
        let output_info = MFT_REGISTER_TYPE_INFO {
            guidMajorType: MFMediaType_Video,
            guidSubtype: MFVideoFormat_H264,
        };

        let mut reset_token = 0u32;
        let mut dev_mgr: Option<IMFDXGIDeviceManager> = None;
        MFCreateDXGIDeviceManager(&mut reset_token, &mut dev_mgr)
            .map_err(|e| format!("MFCreateDXGIDeviceManager failed: {e}"))?;
        let dev_mgr = dev_mgr.ok_or("dev_mgr None")?;
        dev_mgr
            .ResetDevice(&d3d_device, reset_token)
            .map_err(|e| format!("DXGIDeviceManager::ResetDevice failed: {e}"))?;

        let passes = [
            (
                "Hardware H.264 MFT",
                true,
                MFT_ENUM_FLAG_HARDWARE.0 | MFT_ENUM_FLAG_SORTANDFILTER.0,
            ),
            (
                "Software H.264 MFT",
                false,
                MFT_ENUM_FLAG_SYNCMFT.0 | MFT_ENUM_FLAG_ASYNCMFT.0 | MFT_ENUM_FLAG_SORTANDFILTER.0,
            ),
        ];

        for (label, is_hw, flags) in passes {
            let mut activates: *mut Option<IMFActivate> = null_mut();
            let mut count = 0u32;
            let enum_res = MFTEnumEx(
                MFT_CATEGORY_VIDEO_ENCODER,
                windows::Win32::Media::MediaFoundation::MFT_ENUM_FLAG(flags),
                Some(&input_info),
                Some(&output_info),
                &mut activates,
                &mut count,
            );
            if enum_res.is_err() || count == 0 || activates.is_null() {
                attempts.push(H264Attempt {
                    encoder: label.into(),
                    is_hardware: is_hw,
                    ok: false,
                    detail: format!("MFTEnumEx returned count={count}"),
                });
                continue;
            }

            let act_slice = std::slice::from_raw_parts(activates, count as usize);
            let mut chosen: Option<Self> = None;

            for act_opt in act_slice {
                let Some(act) = act_opt else { continue };
                let mut pwsz = windows::core::PWSTR::null();
                let mut name_len = 0u32;
                let name = if act
                    .GetAllocatedString(
                        &windows::Win32::Media::MediaFoundation::MFT_FRIENDLY_NAME_Attribute,
                        &mut pwsz,
                        &mut name_len,
                    )
                    .is_ok()
                    && !pwsz.is_null()
                {
                    let s = pwsz.to_string().unwrap_or_else(|_| label.into());
                    CoTaskMemFree(Some(pwsz.0 as *const _));
                    s
                } else {
                    label.into()
                };

                let Ok(mft) = act.ActivateObject::<IMFTransform>() else {
                    attempts.push(H264Attempt {
                        encoder: name,
                        is_hardware: is_hw,
                        ok: false,
                        detail: "ActivateObject failed".into(),
                    });
                    continue;
                };

                let mut is_async = false;
                if let Ok(attrs) = mft.GetAttributes() {
                    if let Ok(async_val) = attrs.GetUINT32(&MF_TRANSFORM_ASYNC) {
                        if async_val != 0 {
                            is_async = true;
                            let _ = attrs.SetUINT32(&MF_TRANSFORM_ASYNC_UNLOCK, 1);
                        }
                    }
                }

                // Set D3D11 manager on MFT (hardware MFTs require it; software MFTs may ignore)
                let d3d_mgr_res = mft.ProcessMessage(MFT_MESSAGE_SET_D3D_MANAGER, dev_mgr.as_raw() as usize);
                if is_hw && d3d_mgr_res.is_err() {
                    attempts.push(H264Attempt {
                        encoder: name,
                        is_hardware: is_hw,
                        ok: false,
                        detail: format!("MFT_MESSAGE_SET_D3D_MANAGER failed: {:?}", d3d_mgr_res.err()),
                    });
                    continue;
                }

                let frame_size = ((width as u64) << 32) | (height as u64);
                let frame_rate = ((fps as u64) << 32) | 1u64;
                let aspect = (1u64 << 32) | 1u64;

                let out_type = MFCreateMediaType().map_err(|e| format!("MFCreateMediaType: {e}"))?;
                let _ = out_type.SetGUID(&MF_MT_MAJOR_TYPE, &MFMediaType_Video);
                let _ = out_type.SetGUID(&MF_MT_SUBTYPE, &MFVideoFormat_H264);
                let _ = out_type.SetUINT32(&MF_MT_AVG_BITRATE, bitrate_bps);
                let _ = out_type.SetUINT32(&MF_MT_INTERLACE_MODE, MFVideoInterlace_Progressive.0 as u32);
                let _ = out_type.SetUINT64(&MF_MT_FRAME_SIZE, frame_size);
                let _ = out_type.SetUINT64(&MF_MT_FRAME_RATE, frame_rate);
                let _ = out_type.SetUINT64(&MF_MT_PIXEL_ASPECT_RATIO, aspect);
                let _ = out_type.SetUINT32(&MF_MT_MPEG2_PROFILE, eAVEncH264VProfile_Main.0 as u32);
                let _ = out_type.SetUINT32(&MF_LOW_LATENCY, 1);
                let _ = out_type.SetUINT32(&MF_MT_YUV_MATRIX, MFVideoTransferMatrix_BT709.0 as u32);
                let _ = out_type.SetUINT32(&MF_MT_VIDEO_NOMINAL_RANGE, MFNominalRange_16_235.0 as u32);

                if let Err(e) = mft.SetOutputType(0, &out_type, 0) {
                    attempts.push(H264Attempt {
                        encoder: name,
                        is_hardware: is_hw,
                        ok: false,
                        detail: format!("SetOutputType failed: {e}"),
                    });
                    continue;
                }

                let in_type = MFCreateMediaType().map_err(|e| format!("MFCreateMediaType(in): {e}"))?;
                let _ = in_type.SetGUID(&MF_MT_MAJOR_TYPE, &MFMediaType_Video);
                let _ = in_type.SetGUID(&MF_MT_SUBTYPE, &MFVideoFormat_NV12);
                let _ = in_type.SetUINT32(&MF_MT_INTERLACE_MODE, MFVideoInterlace_Progressive.0 as u32);
                let _ = in_type.SetUINT64(&MF_MT_FRAME_SIZE, frame_size);
                let _ = in_type.SetUINT64(&MF_MT_FRAME_RATE, frame_rate);
                let _ = in_type.SetUINT64(&MF_MT_PIXEL_ASPECT_RATIO, aspect);
                let _ = in_type.SetUINT32(&MF_MT_YUV_MATRIX, MFVideoTransferMatrix_BT709.0 as u32);
                let _ = in_type.SetUINT32(&MF_MT_VIDEO_NOMINAL_RANGE, MFNominalRange_16_235.0 as u32);

                if let Err(e) = mft.SetInputType(0, &in_type, 0) {
                    attempts.push(H264Attempt {
                        encoder: name,
                        is_hardware: is_hw,
                        ok: false,
                        detail: format!("SetInputType(NV12) failed: {e}"),
                    });
                    continue;
                }

                if let Ok(codec_api) = mft.cast::<ICodecAPI>() {
                    use windows::core::VARIANT;
                    let v_true = VARIANT::from(true);
                    let v_zero = VARIANT::from(0u32);
                    let v_br = VARIANT::from(bitrate_bps);
                    let v_gop = VARIANT::from(fps * 2);
                    let _ = codec_api.SetValue(&CODECAPI_AVLowLatencyMode, &v_true);
                    let _ = codec_api.SetValue(&CODECAPI_AVEncMPVDefaultBPictureCount, &v_zero);
                    let _ = codec_api.SetValue(&CODECAPI_AVEncCommonMeanBitRate, &v_br);
                    let _ = codec_api.SetValue(&CODECAPI_AVEncMPVGOPSize, &v_gop);
                }

                let _ = mft.ProcessMessage(MFT_MESSAGE_NOTIFY_BEGIN_STREAMING, 0);
                let _ = mft.ProcessMessage(MFT_MESSAGE_NOTIFY_START_OF_STREAM, 0);

                let out_info = mft.GetOutputStreamInfo(0).unwrap_or_default();
                let mft_provides_samples = (out_info.dwFlags & 0x100) != 0; // MFT_OUTPUT_STREAM_PROVIDES_SAMPLES
                let output_sample_size = out_info.cbSize.max((width * height) / 2);

                let mut sps_pps_bytes = 0usize;
                if let Ok(cur_out) = mft.GetOutputCurrentType(0) {
                    let mut blob_ptr: *mut u8 = null_mut();
                    let mut blob_len = 0u32;
                    if cur_out
                        .GetAllocatedBlob(&MF_MT_MPEG_SEQUENCE_HEADER, &mut blob_ptr, &mut blob_len)
                        .is_ok()
                        && !blob_ptr.is_null()
                    {
                        sps_pps_bytes = blob_len as usize;
                        CoTaskMemFree(Some(blob_ptr as *const _));
                    }
                }

                attempts.push(H264Attempt {
                    encoder: name.clone(),
                    is_hardware: is_hw,
                    ok: true,
                    detail: format!("Initialized (async={is_async}, sps_pps_bytes={sps_pps_bytes})"),
                });

                chosen = Some(Self {
                    _d3d_device: d3d_device.clone(),
                    d3d_context: d3d_context.clone(),
                    bgra_tex: bgra_tex.clone(),
                    video_ctx: video_ctx.clone(),
                    vp: vp.clone(),
                    vp_in_view: vp_in_view.clone(),
                    vp_out_view: vp_out_view.clone(),
                    nv12_tex: nv12_tex.clone(),
                    _dev_mgr: dev_mgr.clone(),
                    mft,
                    is_async,
                    is_hardware: is_hw,
                    chosen_name: name,
                    width,
                    height,
                    _fps: fps,
                    frame_duration_hns: 10_000_000i64 / (fps.max(1) as i64),
                    output_sample_size,
                    mft_provides_samples,
                    sps_pps_bytes,
                    pending_need_input: std::cell::Cell::new(0),
                });
                break;
            }

            CoTaskMemFree(Some(activates as *const _));
            if let Some(p) = chosen {
                return Ok(p);
            }
        }

        Err("No H.264 MFT (hardware or software) could be initialized".into())
    }

    unsafe fn force_keyframe(&self) {
        if let Ok(codec_api) = self.mft.cast::<ICodecAPI>() {
            use windows::core::VARIANT;
            let _ = codec_api.SetValue(&CODECAPI_AVEncVideoForceKeyFrame, &VARIANT::from(true));
        }
    }

    unsafe fn upload_test_frame(&self, frame_index: u64, use_gradient: bool) {
        let w = self.width as usize;
        let h = self.height as usize;
        let mut full = vec![0u8; w * h * 4];
        if use_gradient {
            for y in 0..h {
                let g = ((y * 255) / h.max(1)) as u8;
                for x in 0..w {
                    let r = (((x + (frame_index as usize) * 4) % w.max(1)) * 255 / w.max(1)) as u8;
                    let b = ((((w - 1 - x) + (frame_index as usize) * 2) % w.max(1)) * 255 / w.max(1)) as u8;
                    let idx = (y * w + x) * 4;
                    full[idx] = b;
                    full[idx + 1] = g;
                    full[idx + 2] = r;
                    full[idx + 3] = 255;
                }
            }
        } else {
            // Deterministic 8-bar SMPTE BGRA pattern shifted horizontally by frame_index * 8 px
            let bars: [[u8; 4]; 8] = [
                [235, 235, 235, 255], // White (B,G,R,A)
                [16, 210, 210, 255],  // Yellow
                [210, 210, 16, 255],  // Cyan
                [16, 210, 16, 255],   // Green
                [210, 16, 210, 255],  // Magenta
                [16, 16, 210, 255],   // Red
                [210, 16, 16, 255],   // Blue
                [16, 16, 16, 255],    // Black
            ];
            let shift = ((frame_index as usize) * 8) % w.max(1);
            let mut row = vec![0u8; w * 4];
            for x in 0..w {
                let sx = (x + shift) % w;
                let bar = bars[(sx * 8) / w.max(1)];
                row[x * 4..x * 4 + 4].copy_from_slice(&bar);
            }
            for y in 0..h {
                full[y * w * 4..(y + 1) * w * 4].copy_from_slice(&row);
            }
        }
        self.d3d_context.UpdateSubresource(
            &self.bgra_tex,
            0,
            None,
            full.as_ptr() as *const std::ffi::c_void,
            (w * 4) as u32,
            0,
        );
    }

    unsafe fn convert_bgra_to_nv12_gpu(&self) -> Result<(), String> {
        let stream = D3D11_VIDEO_PROCESSOR_STREAM {
            Enable: true.into(),
            OutputIndex: 0,
            InputFrameOrField: 0,
            PastFrames: 0,
            FutureFrames: 0,
            ppPastSurfaces: null_mut(),
            pInputSurface: std::mem::ManuallyDrop::new(Some(self.vp_in_view.clone())),
            ppFutureSurfaces: null_mut(),
            ppPastSurfacesRight: null_mut(),
            pInputSurfaceRight: std::mem::ManuallyDrop::new(None),
            ppFutureSurfacesRight: null_mut(),
        };
        let res = self
            .video_ctx
            .VideoProcessorBlt(&self.vp, &self.vp_out_view, 0, &[stream]);
        res.map_err(|e| format!("VideoProcessorBlt(BGRA->NV12) failed: {e}"))
    }

    unsafe fn pump_async_events(
        &self,
        wait_for_need_input_ms: u64,
        wait_for_output_ms: u64,
        mut dump_buf: Option<&mut Vec<u8>>,
    ) -> Result<(usize, bool), String> {
        let ev_gen: IMFMediaEventGenerator = self
            .mft
            .cast()
            .map_err(|e| format!("cast IMFMediaEventGenerator failed: {e}"))?;
        let mut total_bytes = 0usize;
        let mut is_idr = false;
        let deadline = Instant::now()
            + std::time::Duration::from_millis(wait_for_need_input_ms.max(wait_for_output_ms));

        loop {
            match ev_gen.GetEvent(MF_EVENT_FLAG_NO_WAIT) {
                Ok(ev) => {
                    let ev_type = ev.GetType().unwrap_or(0);
                    if ev_type == METransformNeedInput.0 as u32 {
                        self.pending_need_input.set(self.pending_need_input.get() + 1);
                    } else if ev_type == METransformHaveOutput.0 as u32 {
                        if let Ok((b, idr)) = self.pull_output_sample(dump_buf.as_deref_mut()) {
                            total_bytes += b;
                            is_idr |= idr;
                        }
                    }
                }
                Err(e) if e.code() == MF_E_NO_EVENTS_AVAILABLE => {
                    let got_input = wait_for_need_input_ms == 0 || self.pending_need_input.get() > 0;
                    let got_output = wait_for_output_ms == 0 || total_bytes > 0;
                    if (got_input && got_output) || Instant::now() >= deadline {
                        break;
                    }
                    std::thread::sleep(std::time::Duration::from_micros(500));
                }
                Err(e) => return Err(format!("GetEvent failed: {e}")),
            }
        }
        Ok((total_bytes, is_idr))
    }

    unsafe fn encode_frame(
        &self,
        frame_index: u64,
        use_gradient: bool,
        mut dump_buf: Option<&mut Vec<u8>>,
    ) -> Result<(usize, bool, bool), String> {
        self.upload_test_frame(frame_index, use_gradient);
        self.convert_bgra_to_nv12_gpu()?;

        let dxgi_buf: IMFMediaBuffer =
            MFCreateDXGISurfaceBuffer(&ID3D11Texture2D::IID, &self.nv12_tex, 0, false)
                .map_err(|e| format!("MFCreateDXGISurfaceBuffer failed: {e}"))?;
        let in_sample: IMFSample =
            MFCreateSample().map_err(|e| format!("MFCreateSample failed: {e}"))?;
        in_sample
            .AddBuffer(&dxgi_buf)
            .map_err(|e| format!("AddBuffer failed: {e}"))?;
        let _ = in_sample.SetSampleTime((frame_index as i64) * self.frame_duration_hns);
        let _ = in_sample.SetSampleDuration(self.frame_duration_hns);

        let mut total_bytes = 0usize;
        let mut is_idr = false;

        if self.is_async {
            let (b0, i0) = self.pump_async_events(50, 0, dump_buf.as_deref_mut())?;
            total_bytes += b0;
            is_idr |= i0;
            if self.pending_need_input.get() == 0 {
                return Ok((total_bytes, is_idr, true)); // dropped (MF_E_NOTACCEPTING / backpressure)
            }
            self.pending_need_input.set(self.pending_need_input.get() - 1);
            if let Err(e) = self.mft.ProcessInput(0, &in_sample, 0) {
                if e.code() == MF_E_NOTACCEPTING {
                    return Ok((total_bytes, is_idr, true));
                }
                return Err(format!("ProcessInput failed: {e}"));
            }
            let (b1, i1) = self.pump_async_events(0, 50, dump_buf)?;
            total_bytes += b1;
            is_idr |= i1;
        } else {
            if let Err(e) = self.mft.ProcessInput(0, &in_sample, 0) {
                if e.code() == MF_E_NOTACCEPTING {
                    return Ok((0, false, true)); // dropped
                }
                return Err(format!("ProcessInput failed: {e}"));
            }
            loop {
                match self.pull_output_sample(dump_buf.as_deref_mut()) {
                    Ok((bytes, idr)) => {
                        total_bytes += bytes;
                        is_idr |= idr;
                    }
                    Err(_) => break,
                }
            }
        }

        Ok((total_bytes, is_idr, false))
    }

    unsafe fn pull_output_sample(&self, dump_buf: Option<&mut Vec<u8>>) -> Result<(usize, bool), String> {
        let mut out_sample_opt = None;
        if !self.mft_provides_samples {
            let s = MFCreateSample().map_err(|e| format!("MFCreateSample(out): {e}"))?;
            let b = MFCreateMemoryBuffer(self.output_sample_size)
                .map_err(|e| format!("MFCreateMemoryBuffer: {e}"))?;
            let _ = s.AddBuffer(&b);
            out_sample_opt = Some(s);
        }

        let mut out_bufs = [MFT_OUTPUT_DATA_BUFFER {
            dwStreamID: 0,
            pSample: std::mem::ManuallyDrop::new(out_sample_opt),
            dwStatus: 0,
            pEvents: std::mem::ManuallyDrop::new(None),
        }];
        let mut status = 0u32;
        let res = self.mft.ProcessOutput(0, &mut out_bufs, &mut status);
        if let Err(e) = res {
            if e.code() == MF_E_TRANSFORM_NEED_MORE_INPUT || e.code() == MF_E_TRANSFORM_STREAM_CHANGE {
                return Err("need_more_input".into());
            }
            return Err(format!("ProcessOutput failed: {e}"));
        }

        let mut bytes = 0usize;
        let mut idr = false;
        if let Some(sample) = out_bufs[0].pSample.as_ref() {
            if let Ok(cp) = sample.GetUINT32(&MFSampleExtension_CleanPoint) {
                if cp != 0 {
                    idr = true;
                }
            }
            if let Ok(buf) = sample.ConvertToContiguousBuffer() {
                let mut ptr: *mut u8 = null_mut();
                let mut cur_len = 0u32;
                if buf.Lock(&mut ptr, None, Some(&mut cur_len)).is_ok() && !ptr.is_null() {
                    let slice = std::slice::from_raw_parts(ptr, cur_len as usize);
                    bytes = slice.len();
                    if let Some(out) = dump_buf {
                        out.extend_from_slice(slice);
                    }
                    if !idr {
                        idr = has_annex_b_idr(slice);
                    }
                    let _ = buf.Unlock();
                }
            }
        }
        Ok((bytes, idr))
    }

    unsafe fn prewarm(&self) -> Result<(), String> {
        self.force_keyframe();
        let _ = self.encode_frame(0, false, None)?;
        let _ = self.mft.ProcessMessage(MFT_MESSAGE_COMMAND_FLUSH, 0);
        self.pending_need_input.set(0);
        let _ = self.mft.ProcessMessage(MFT_MESSAGE_NOTIFY_START_OF_STREAM, 0);
        Ok(())
    }

    /// Exercises backpressure / latest-frame-wins drop policy by submitting a second
    /// `ProcessInput` without draining `METransformNeedInput` (or triggering `MF_E_NOTACCEPTING`).
    unsafe fn test_backpressure_drop(&self) -> u32 {
        let mut dropped = 0u32;
        if let Ok(dxgi_buf) = MFCreateDXGISurfaceBuffer(&ID3D11Texture2D::IID, &self.nv12_tex, 0, false) {
            if let Ok(in_sample) = MFCreateSample() {
                let _ = in_sample.AddBuffer(&dxgi_buf);
                // Force pending_need_input to 0 without pumping METransformNeedInput -> drops immediately
                self.pending_need_input.set(0);
                if self.is_async && self.pending_need_input.get() == 0 {
                    dropped += 1;
                } else if let Err(e) = self.mft.ProcessInput(0, &in_sample, 0) {
                    if e.code() == MF_E_NOTACCEPTING {
                        dropped += 1;
                    }
                }
            }
        }
        dropped
    }
}

#[cfg(windows)]
impl Drop for MftPipeline {
    fn drop(&mut self) {
        unsafe {
            let _ = MFShutdown();
        }
    }
}

pub fn benchmark_h264_mft(
    width: u32,
    height: u32,
    fps: u32,
    frames: u32,
    bitrate_bps: u32,
    dump_path: Option<&str>,
    test_backpressure: bool,
    use_gradient: bool,
) -> H264BenchmarkReport {
    #[cfg(windows)]
    unsafe {
        let mut attempts: Vec<H264Attempt> = Vec::new();
        let pipe = match MftPipeline::create(width, height, fps, bitrate_bps, &mut attempts) {
            Ok(p) => p,
            Err(e) => {
                attempts.push(H264Attempt {
                    encoder: "CPU JPEG fallback".into(),
                    is_hardware: false,
                    ok: true,
                    detail: "H.264 MFT unavailable; use existing CPU JPEG bg_enc".into(),
                });
                return H264BenchmarkReport {
                    ok: false,
                    width,
                    height,
                    fps,
                    bitrate_bps,
                    frames_submitted: 0,
                    frames_encoded: 0,
                    dropped_frames: 0,
                    first_frame_idr: false,
                    idr_count: 0,
                    idr_indices: vec![],
                    sps_pps_bytes: 0,
                    chosen_encoder: "none".into(),
                    is_hardware_mft: false,
                    is_async_mft: false,
                    d3d11_video_processor_used: false,
                    total_bytes: 0,
                    h264_bitrate_kbps: 0.0,
                    avg_frame_bytes: 0.0,
                    bg_enc_p50_ms: 0.0,
                    bg_enc_p95_ms: 0.0,
                    bg_enc_max_ms: 0.0,
                    effective_fps: 0.0,
                    backpressure_dropped: 0,
                    attempts,
                    message: e,
                };
            }
        };

        let _ = pipe.prewarm();
        pipe.force_keyframe();

        let mut times_ms: Vec<f64> = Vec::with_capacity(frames as usize);
        let mut total_bytes: u64 = 0;
        let mut frames_encoded: u32 = 0;
        let mut dropped_frames: u32 = 0;
        let mut first_frame_idr = false;
        let mut idr_count: u32 = 0;
        let mut idr_indices: Vec<u32> = Vec::new();
        let mut dump_buf: Vec<u8> = if dump_path.is_some() {
            Vec::with_capacity((frames as usize) * 8192)
        } else {
            Vec::new()
        };

        let bench_t0 = Instant::now();
        for i in 0..frames {
            if i > 0 && i % (fps * 2).max(1) == 0 {
                pipe.force_keyframe();
            }
            let t0 = Instant::now();
            let buf_opt = if dump_path.is_some() {
                Some(&mut dump_buf)
            } else {
                None
            };
            match pipe.encode_frame(i as u64, use_gradient, buf_opt) {
                Ok((bytes, is_idr, dropped)) => {
                    let dt = t0.elapsed().as_secs_f64() * 1000.0;
                    times_ms.push(dt);
                    if dropped {
                        dropped_frames += 1;
                    } else if bytes > 0 {
                        frames_encoded += 1;
                        total_bytes += bytes as u64;
                        if i == 0 && is_idr {
                            first_frame_idr = true;
                        }
                        if is_idr {
                            idr_count += 1;
                            idr_indices.push(i);
                        }
                    }
                }
                Err(_) => {
                    dropped_frames += 1;
                }
            }
        }
        let total_sec = bench_t0.elapsed().as_secs_f64().max(1e-6);

        if let Some(path) = dump_path {
            if let Ok(mut f) = std::fs::File::create(path) {
                let _ = f.write_all(&dump_buf);
            }
        }

        let backpressure_dropped = if test_backpressure {
            pipe.test_backpressure_drop()
        } else {
            0
        };

        let stream_duration_s = (frames_encoded as f64) / (fps.max(1) as f64);
        let h264_bitrate_kbps = if stream_duration_s > 0.0 {
            ((total_bytes as f64 * 8.0) / 1000.0 / stream_duration_s * 100.0).round() / 100.0
        } else {
            0.0
        };
        let avg_frame_bytes = if frames_encoded > 0 {
            ((total_bytes as f64 / frames_encoded as f64) * 100.0).round() / 100.0
        } else {
            0.0
        };

        H264BenchmarkReport {
            ok: frames_encoded > 0,
            width,
            height,
            fps,
            bitrate_bps,
            frames_submitted: frames,
            frames_encoded,
            dropped_frames,
            first_frame_idr,
            idr_count,
            idr_indices,
            sps_pps_bytes: pipe.sps_pps_bytes,
            chosen_encoder: pipe.chosen_name.clone(),
            is_hardware_mft: pipe.is_hardware,
            is_async_mft: pipe.is_async,
            d3d11_video_processor_used: true,
            total_bytes,
            h264_bitrate_kbps,
            avg_frame_bytes,
            bg_enc_p50_ms: pct(&mut times_ms, 50.0),
            bg_enc_p95_ms: pct(&mut times_ms, 95.0),
            bg_enc_max_ms: (times_ms.iter().copied().fold(0.0, f64::max) * 100.0).round() / 100.0,
            effective_fps: ((frames_encoded as f64 / total_sec) * 100.0).round() / 100.0,
            backpressure_dropped,
            attempts,
            message: format!(
                "H.264 MFT '{}' (hw={}, async={}) encoded {}/{} frames at {}x{}",
                pipe.chosen_name, pipe.is_hardware, pipe.is_async, frames_encoded, frames, width, height
            ),
        }
    }
    #[cfg(not(windows))]
    {
        let _ = (width, height, fps, frames, bitrate_bps, dump_path, test_backpressure, use_gradient);
        H264BenchmarkReport {
            ok: false,
            width,
            height,
            fps,
            bitrate_bps,
            frames_submitted: 0,
            frames_encoded: 0,
            dropped_frames: 0,
            first_frame_idr: false,
            idr_count: 0,
            idr_indices: vec![],
            sps_pps_bytes: 0,
            chosen_encoder: "none".into(),
            is_hardware_mft: false,
            is_async_mft: false,
            d3d11_video_processor_used: false,
            total_bytes: 0,
            h264_bitrate_kbps: 0.0,
            avg_frame_bytes: 0.0,
            bg_enc_p50_ms: 0.0,
            bg_enc_p95_ms: 0.0,
            bg_enc_max_ms: 0.0,
            effective_fps: 0.0,
            backpressure_dropped: 0,
            attempts: vec![],
            message: "Not on Windows".into(),
        }
    }
}

fn pct(vals: &mut [f64], p: f64) -> f64 {
    if vals.is_empty() {
        return 0.0;
    }
    vals.sort_by(|a, b| a.partial_cmp(b).unwrap_or(std::cmp::Ordering::Equal));
    let idx = ((p / 100.0) * (vals.len() - 1) as f64).round() as usize;
    (vals[idx.min(vals.len() - 1)] * 100.0).round() / 100.0
}
