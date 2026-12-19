use crate::NativeResult;
use serde::{Deserialize, Serialize};

#[cfg(windows)]
use std::ffi::c_void;
#[cfg(windows)]
use std::mem::size_of;
#[cfg(windows)]
use std::sync::atomic::{AtomicI32, Ordering};
#[cfg(windows)]
use windows::{
    core::{w, Interface},
    Win32::{
        Foundation::{COLORREF, HINSTANCE, HWND, LPARAM, LRESULT, POINT, RECT, WPARAM},
        Graphics::{
            Direct2D::{
                Common::{D2D1_ALPHA_MODE_PREMULTIPLIED, D2D1_COLOR_F, D2D1_PIXEL_FORMAT, D2D_POINT_2F, D2D_RECT_F, D2D_SIZE_F},
                D2D1CreateFactory, ID2D1Device1, ID2D1DeviceContext, ID2D1Factory2,
                ID2D1RenderTarget, D2D1_BITMAP_OPTIONS_CANNOT_DRAW, D2D1_BITMAP_OPTIONS_TARGET,
                D2D1_BITMAP_PROPERTIES1, D2D1_DEVICE_CONTEXT_OPTIONS_NONE, D2D1_ELLIPSE,
                D2D1_FACTORY_TYPE_SINGLE_THREADED, D2D1_ROUNDED_RECT,
            },
            Direct3D::{D3D_DRIVER_TYPE_HARDWARE, D3D_FEATURE_LEVEL_11_0},
            Direct3D11::{
                D3D11CreateDevice, ID3D11Device, D3D11_CREATE_DEVICE_BGRA_SUPPORT,
                D3D11_SDK_VERSION,
            },
            DirectComposition::{
                DCompositionCreateDevice, IDCompositionDevice, IDCompositionSurface,
                IDCompositionTarget, IDCompositionVisual,
            },
            Dxgi::{
                Common::{DXGI_ALPHA_MODE_PREMULTIPLIED, DXGI_FORMAT_B8G8R8A8_UNORM},
                IDXGIDevice, IDXGISurface,
            },
        },
        System::LibraryLoader::GetModuleHandleW,
        UI::{
            HiDpi::{
                GetDpiForMonitor, SetProcessDpiAwarenessContext,
                DPI_AWARENESS_CONTEXT_PER_MONITOR_AWARE_V2, MDT_EFFECTIVE_DPI,
            },
            Input::KeyboardAndMouse::{
                SendInput, INPUT, INPUT_0, INPUT_MOUSE, MOUSEEVENTF_ABSOLUTE,
                MOUSEEVENTF_LEFTDOWN, MOUSEEVENTF_LEFTUP, MOUSEEVENTF_MOVE,
                MOUSEEVENTF_VIRTUALDESK, MOUSEINPUT,
            },
            WindowsAndMessaging::{
                CreateWindowExW, DefWindowProcW, DestroyWindow, DispatchMessageW,
                GetForegroundWindow, GetSystemMetrics, PeekMessageW, RegisterClassW,
                SetLayeredWindowAttributes, ShowWindow, SystemParametersInfoW,
                TranslateMessage, WindowFromPoint, CS_HREDRAW, CS_VREDRAW, HTTRANSPARENT,
                LWA_ALPHA, MSG, PM_REMOVE, SM_CXSCREEN, SM_CXVIRTUALSCREEN, SM_CYSCREEN,
                SM_CYVIRTUALSCREEN, SM_XVIRTUALSCREEN, SM_YVIRTUALSCREEN,
                SPI_GETCLIENTAREAANIMATION, SW_HIDE, SW_SHOWNOACTIVATE,
                SYSTEM_PARAMETERS_INFO_UPDATE_FLAGS, WM_DPICHANGED, WM_NCHITTEST, WNDCLASSW,
                WS_EX_LAYERED, WS_EX_NOACTIVATE, WS_EX_TOOLWINDOW, WS_EX_TOPMOST,
                WS_EX_TRANSPARENT, WS_POPUP,
            },
        },
        Graphics::Gdi::{MonitorFromWindow, MONITOR_DEFAULTTONEAREST},
    },
};

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct OverlayAnnotation {
    pub kind: String,
    pub x: i32,
    pub y: i32,
    pub width: i32,
    pub height: i32,
    pub label: String,
}

#[cfg(windows)]
static CACHED_DPI_X: AtomicI32 = AtomicI32::new(96);
#[cfg(windows)]
static CACHED_DPI_Y: AtomicI32 = AtomicI32::new(96);

#[cfg(windows)]
unsafe extern "system" fn overlay_wnd_proc(
    hwnd: HWND,
    msg: u32,
    wparam: WPARAM,
    lparam: LPARAM,
) -> LRESULT {
    match msg {
        WM_NCHITTEST => LRESULT(HTTRANSPARENT as isize),
        WM_DPICHANGED => {
            let new_dpi_x = (wparam.0 & 0xFFFF) as i32;
            let new_dpi_y = ((wparam.0 >> 16) & 0xFFFF) as i32;
            if new_dpi_x > 0 {
                CACHED_DPI_X.store(new_dpi_x, Ordering::SeqCst);
            }
            if new_dpi_y > 0 {
                CACHED_DPI_Y.store(new_dpi_y, Ordering::SeqCst);
            }
            if lparam.0 != 0 {
                let suggested = &*(lparam.0 as *const RECT);
                let _ = windows::Win32::UI::WindowsAndMessaging::SetWindowPos(
                    hwnd,
                    None,
                    suggested.left,
                    suggested.top,
                    suggested.right - suggested.left,
                    suggested.bottom - suggested.top,
                    windows::Win32::UI::WindowsAndMessaging::SWP_NOZORDER
                        | windows::Win32::UI::WindowsAndMessaging::SWP_NOACTIVATE,
                );
            }
            LRESULT(0)
        }
        _ => DefWindowProcW(hwnd, msg, wparam, lparam),
    }
}

#[cfg(windows)]
pub struct DCompOverlay {
    hwnd: HWND,
    _d3d_device: ID3D11Device,
    d2d_context: ID2D1DeviceContext,
    dcomp_device: IDCompositionDevice,
    _dcomp_target: IDCompositionTarget,
    _root_visual: IDCompositionVisual,
    annotations_visual: IDCompositionVisual,
    cursor_visual: IDCompositionVisual,
    width: u32,
    height: u32,
    dpi_x: u32,
    dpi_y: u32,
    client_area_animations: bool,
}

#[cfg(windows)]
impl DCompOverlay {
    pub fn create(x: i32, y: i32, width: u32, height: u32) -> Result<Self, String> {
        unsafe {
            let _ = SetProcessDpiAwarenessContext(DPI_AWARENESS_CONTEXT_PER_MONITOR_AWARE_V2);

            let mut anim_enabled: i32 = 1;
            let _ = SystemParametersInfoW(
                SPI_GETCLIENTAREAANIMATION,
                0,
                Some(&mut anim_enabled as *mut i32 as *mut c_void),
                SYSTEM_PARAMETERS_INFO_UPDATE_FLAGS(0),
            );

            let hinstance = GetModuleHandleW(None)
                .map(|m| HINSTANCE(m.0))
                .unwrap_or_default();
            let class_name = w!("ChinnuDCompClickThroughOverlay");
            let wc = WNDCLASSW {
                style: CS_HREDRAW | CS_VREDRAW,
                lpfnWndProc: Some(overlay_wnd_proc),
                hInstance: hinstance,
                lpszClassName: class_name,
                ..Default::default()
            };
            let _ = RegisterClassW(&wc);

            // WS_EX_LAYERED is required on the DComp HWND for cross-process click-through
            // and CreateTargetForHwnd composition.
            let ex_style = WS_EX_LAYERED
                | WS_EX_TRANSPARENT
                | WS_EX_TOOLWINDOW
                | WS_EX_NOACTIVATE
                | WS_EX_TOPMOST;

            let hwnd = CreateWindowExW(
                ex_style,
                class_name,
                w!("Chinnu DComp Overlay"),
                WS_POPUP,
                x,
                y,
                width as i32,
                height as i32,
                None,
                None,
                hinstance,
                None,
            )
            .map_err(|e| format!("CreateWindowExW failed: {e}"))?;

            // Call SetLayeredWindowAttributes once so WS_EX_LAYERED does not make the window
            // invisible while DComp surfaces carry their own per-pixel alpha.
            SetLayeredWindowAttributes(hwnd, COLORREF(0), 255, LWA_ALPHA)
                .map_err(|e| format!("SetLayeredWindowAttributes failed: {e}"))?;

            let mut dpi_x: u32 = 96;
            let mut dpi_y: u32 = 96;
            let hmon = MonitorFromWindow(hwnd, MONITOR_DEFAULTTONEAREST);
            let _ = GetDpiForMonitor(hmon, MDT_EFFECTIVE_DPI, &mut dpi_x, &mut dpi_y);
            CACHED_DPI_X.store(dpi_x as i32, Ordering::SeqCst);
            CACHED_DPI_Y.store(dpi_y as i32, Ordering::SeqCst);

            let feature_levels = [D3D_FEATURE_LEVEL_11_0];
            let mut d3d_device: Option<ID3D11Device> = None;
            D3D11CreateDevice(
                None,
                D3D_DRIVER_TYPE_HARDWARE,
                None,
                D3D11_CREATE_DEVICE_BGRA_SUPPORT,
                Some(&feature_levels),
                D3D11_SDK_VERSION,
                Some(&mut d3d_device),
                None,
                None,
            )
            .map_err(|e| format!("D3D11CreateDevice failed: {e}"))?;
            let d3d_device = d3d_device.ok_or("D3D11CreateDevice returned None")?;
            let dxgi_device: IDXGIDevice = d3d_device
                .cast()
                .map_err(|e| format!("ID3D11Device -> IDXGIDevice failed: {e}"))?;

            let d2d_factory: ID2D1Factory2 =
                D2D1CreateFactory(D2D1_FACTORY_TYPE_SINGLE_THREADED, None)
                    .map_err(|e| format!("D2D1CreateFactory failed: {e}"))?;
            let d2d_device: ID2D1Device1 = d2d_factory
                .CreateDevice(&dxgi_device)
                .map_err(|e| format!("ID2D1Factory2::CreateDevice failed: {e}"))?;
            let d2d_context: ID2D1DeviceContext = d2d_device
                .CreateDeviceContext(D2D1_DEVICE_CONTEXT_OPTIONS_NONE)
                .map_err(|e| format!("CreateDeviceContext failed: {e}"))?
                .into();

            let dcomp_device: IDCompositionDevice = DCompositionCreateDevice(&dxgi_device)
                .map_err(|e| format!("DCompositionCreateDevice failed: {e}"))?;
            let dcomp_target: IDCompositionTarget = dcomp_device
                .CreateTargetForHwnd(hwnd, true)
                .map_err(|e| format!("CreateTargetForHwnd failed: {e}"))?;

            let root_visual = dcomp_device
                .CreateVisual()
                .map_err(|e| format!("CreateVisual(root) failed: {e}"))?;
            let annotations_visual = dcomp_device
                .CreateVisual()
                .map_err(|e| format!("CreateVisual(annotations) failed: {e}"))?;
            let cursor_visual = dcomp_device
                .CreateVisual()
                .map_err(|e| format!("CreateVisual(cursor) failed: {e}"))?;

            dcomp_target
                .SetRoot(&root_visual)
                .map_err(|e| format!("SetRoot failed: {e}"))?;
            root_visual
                .AddVisual(&annotations_visual, false, None)
                .map_err(|e| format!("AddVisual(annotations) failed: {e}"))?;
            root_visual
                .AddVisual(&cursor_visual, true, Some(&annotations_visual))
                .map_err(|e| format!("AddVisual(cursor) failed: {e}"))?;

            Ok(Self {
                hwnd,
                _d3d_device: d3d_device,
                d2d_context,
                dcomp_device,
                _dcomp_target: dcomp_target,
                _root_visual: root_visual,
                annotations_visual,
                cursor_visual,
                width,
                height,
                dpi_x,
                dpi_y,
                client_area_animations: anim_enabled != 0,
            })
        }
    }

    pub fn logical_size(&self) -> (u32, u32) {
        let dpi_x = CACHED_DPI_X.load(Ordering::SeqCst).max(96) as u32;
        let dpi_y = CACHED_DPI_Y.load(Ordering::SeqCst).max(96) as u32;
        ((self.width * 96) / dpi_x, (self.height * 96) / dpi_y)
    }

    pub fn show_no_activate(&self) {
        unsafe {
            let _ = ShowWindow(self.hwnd, SW_SHOWNOACTIVATE);
            self.pump_messages();
        }
    }

    pub fn hide(&self) {
        unsafe {
            let _ = ShowWindow(self.hwnd, SW_HIDE);
            self.pump_messages();
        }
    }

    pub fn pump_messages(&self) {
        unsafe {
            let mut msg = MSG::default();
            while PeekMessageW(&mut msg, self.hwnd, 0, 0, PM_REMOVE).as_bool() {
                let _ = TranslateMessage(&msg);
                DispatchMessageW(&msg);
            }
        }
    }

    fn render_surface_with<F>(&self, visual: &IDCompositionVisual, draw_fn: F) -> Result<(), String>
    where
        F: FnOnce(&ID2D1DeviceContext, D2D_SIZE_F) -> Result<(), String>,
    {
        unsafe {
            let surface: IDCompositionSurface = self
                .dcomp_device
                .CreateSurface(
                    self.width.max(1),
                    self.height.max(1),
                    DXGI_FORMAT_B8G8R8A8_UNORM,
                    DXGI_ALPHA_MODE_PREMULTIPLIED,
                )
                .map_err(|e| format!("CreateSurface failed: {e}"))?;

            let mut offset = POINT::default();
            let dxgi_surface: IDXGISurface = surface
                .BeginDraw(None, &mut offset)
                .map_err(|e| format!("Surface::BeginDraw failed: {e}"))?;

            let bmp_props = D2D1_BITMAP_PROPERTIES1 {
                pixelFormat: D2D1_PIXEL_FORMAT {
                    format: DXGI_FORMAT_B8G8R8A8_UNORM,
                    alphaMode: D2D1_ALPHA_MODE_PREMULTIPLIED,
                },
                dpiX: self.dpi_x as f32,
                dpiY: self.dpi_y as f32,
                bitmapOptions: D2D1_BITMAP_OPTIONS_TARGET | D2D1_BITMAP_OPTIONS_CANNOT_DRAW,
                ..Default::default()
            };

            let bitmap = self
                .d2d_context
                .CreateBitmapFromDxgiSurface(&dxgi_surface, Some(&bmp_props))
                .map_err(|e| format!("CreateBitmapFromDxgiSurface failed: {e}"))?;

            self.d2d_context.SetTarget(&bitmap);
            self.d2d_context.BeginDraw();
            self.d2d_context.Clear(Some(&D2D1_COLOR_F {
                r: 0.0,
                g: 0.0,
                b: 0.0,
                a: 0.0,
            }));

            let (lw, lh) = self.logical_size();
            let draw_res = draw_fn(
                &self.d2d_context,
                D2D_SIZE_F {
                    width: lw as f32,
                    height: lh as f32,
                },
            );

            let end_d2d = self.d2d_context.EndDraw(None, None);
            self.d2d_context.SetTarget(None);
            let end_surf = surface.EndDraw();

            draw_res?;
            end_d2d.map_err(|e| format!("D2D EndDraw failed: {e}"))?;
            end_surf.map_err(|e| format!("Surface EndDraw failed: {e}"))?;

            visual
                .SetContent(&surface)
                .map_err(|e| format!("Visual::SetContent failed: {e}"))?;
            Ok(())
        }
    }

    pub fn render_annotations_and_cursor(
        &self,
        annotations: &[OverlayAnnotation],
        cursor_pos: Option<(f32, f32)>,
    ) -> Result<(), String> {
        self.render_surface_with(&self.annotations_visual, |ctx, _size| unsafe {
            let rt: ID2D1RenderTarget = ctx
                .cast()
                .map_err(|e| format!("cast ID2D1RenderTarget failed: {e}"))?;
            let brush = rt
                .CreateSolidColorBrush(
                    &D2D1_COLOR_F {
                        r: 0.16,
                        g: 0.56,
                        b: 1.0,
                        a: 0.85,
                    },
                    None,
                )
                .map_err(|e| format!("CreateSolidColorBrush failed: {e}"))?;
            let dpi_scale = (self.dpi_x as f32) / 96.0;
            for ann in annotations {
                let left = (ann.x as f32) / dpi_scale;
                let top = (ann.y as f32) / dpi_scale;
                let right = ((ann.x + ann.width) as f32) / dpi_scale;
                let bottom = ((ann.y + ann.height) as f32) / dpi_scale;
                if ann.kind == "circle" {
                    let rx = (right - left) * 0.5;
                    let ry = (bottom - top) * 0.5;
                    ctx.DrawEllipse(
                        &D2D1_ELLIPSE {
                            point: D2D_POINT_2F {
                                x: left + rx,
                                y: top + ry,
                            },
                            radiusX: rx,
                            radiusY: ry,
                        },
                        &brush,
                        2.5,
                        None,
                    );
                } else {
                    ctx.DrawRoundedRectangle(
                        &D2D1_ROUNDED_RECT {
                            rect: D2D_RECT_F {
                                left,
                                top,
                                right,
                                bottom,
                            },
                            radiusX: 10.0,
                            radiusY: 10.0,
                        },
                        &brush,
                        2.5,
                        None,
                    );
                }
            }
            Ok(())
        })?;

        self.render_surface_with(&self.cursor_visual, |ctx, _size| unsafe {
            if let Some((cx, cy)) = cursor_pos {
                let dpi_scale = (self.dpi_x as f32) / 96.0;
                let lx = cx / dpi_scale;
                let ly = cy / dpi_scale;
                let rt: ID2D1RenderTarget = ctx
                    .cast()
                    .map_err(|e| format!("cast ID2D1RenderTarget failed: {e}"))?;
                let ring_brush = rt
                    .CreateSolidColorBrush(
                        &D2D1_COLOR_F {
                            r: 0.25,
                            g: 0.72,
                            b: 1.0,
                            a: 0.92,
                        },
                        None,
                    )
                    .map_err(|e| format!("CreateSolidColorBrush(cursor) failed: {e}"))?;
                ctx.DrawEllipse(
                    &D2D1_ELLIPSE {
                        point: D2D_POINT_2F { x: lx, y: ly },
                        radiusX: 12.0,
                        radiusY: 12.0,
                    },
                    &ring_brush,
                    2.5,
                    None,
                );
            }
            Ok(())
        })?;

        unsafe {
            self.dcomp_device
                .Commit()
                .map_err(|e| format!("DCompositionDevice::Commit failed: {e}"))?;
        }
        Ok(())
    }
}

#[cfg(windows)]
impl Drop for DCompOverlay {
    fn drop(&mut self) {
        unsafe {
            let _ = DestroyWindow(self.hwnd);
        }
    }
}

/// Creates and verifies a DirectComposition + D3D11 + D2D click-through layered overlay window
/// and confirms it never steals foreground focus.
pub fn verify_click_through_overlay() -> NativeResult {
    #[cfg(windows)]
    unsafe {
        let before_fg = GetForegroundWindow();
        let w = (GetSystemMetrics(SM_CXSCREEN).max(320)) as u32;
        let h = (GetSystemMetrics(SM_CYSCREEN).max(240)) as u32;
        match DCompOverlay::create(0, 0, w.min(640), h.min(480)) {
            Ok(overlay) => {
                let sample = [OverlayAnnotation {
                    kind: "highlight".to_string(),
                    x: 40,
                    y: 40,
                    width: 180,
                    height: 60,
                    label: "DComp Verification".to_string(),
                }];
                let render_res = overlay.render_annotations_and_cursor(&sample, Some((130.0, 70.0)));
                overlay.show_no_activate();
                let after_fg = GetForegroundWindow();
                overlay.hide();
                let preserved = before_fg == after_fg;
                let (lw, lh) = overlay.logical_size();
                match render_res {
                    Ok(()) if preserved => NativeResult::success(
                        "Verified DirectComposition + D3D11 + D2D click-through WS_EX_LAYERED | WS_EX_TRANSPARENT | WS_EX_NOACTIVATE overlay",
                        Some(serde_json::json!({
                            "dcomp_active": true,
                            "d2d_active": true,
                            "ws_ex_layered": true,
                            "ws_ex_transparent": true,
                            "ws_ex_noactivate": true,
                            "ws_ex_toolwindow": true,
                            "ws_ex_topmost": true,
                            "dpi_x": overlay.dpi_x,
                            "dpi_y": overlay.dpi_y,
                            "logical_size": [lw, lh],
                            "client_area_animations": overlay.client_area_animations,
                            "foreground_preserved": preserved,
                            "before_hwnd": format!("{:?}", before_fg.0),
                            "after_hwnd": format!("{:?}", after_fg.0),
                        })),
                    ),
                    Ok(()) => NativeResult::failure(format!(
                        "Overlay stole focus! before={:?} after={:?}",
                        before_fg.0, after_fg.0
                    )),
                    Err(e) => NativeResult::failure(format!("DComp/D2D render failed: {e}")),
                }
            }
            Err(e) => NativeResult::failure(format!("DCompOverlay::create failed: {e}")),
        }
    }
    #[cfg(not(windows))]
    {
        NativeResult::failure("Overlay verification requires Windows")
    }
}

/// Behavioral focus-steal verification:
/// 1. Shows the full-screen DirectComposition overlay over existing desktop windows.
/// 2. Verifies `GetForegroundWindow()` did not change on show or DComp Commit.
/// 3. Sends a real `SendInput` click at `(x, y)` through the overlay onto the target app.
/// 4. Verifies `WindowFromPoint(x, y)` is NOT the overlay HWND and reports `GetForegroundWindow()` before/after.
pub fn verify_overlay_focus_steal(x: i32, y: i32, send_click: bool) -> NativeResult {
    #[cfg(windows)]
    unsafe {
        let vx = GetSystemMetrics(SM_XVIRTUALSCREEN);
        let vy = GetSystemMetrics(SM_YVIRTUALSCREEN);
        let vw = GetSystemMetrics(SM_CXVIRTUALSCREEN).max(GetSystemMetrics(SM_CXSCREEN)).max(320) as u32;
        let vh = GetSystemMetrics(SM_CYVIRTUALSCREEN).max(GetSystemMetrics(SM_CYSCREEN)).max(240) as u32;

        let before_show_fg = GetForegroundWindow();
        let overlay = match DCompOverlay::create(vx, vy, vw, vh) {
            Ok(o) => o,
            Err(e) => return NativeResult::failure(format!("DCompOverlay::create failed: {e}")),
        };

        let sample = [OverlayAnnotation {
            kind: "circle".to_string(),
            x: (x - vx - 30).max(0),
            y: (y - vy - 30).max(0),
            width: 60,
            height: 60,
            label: "Click-through target".to_string(),
        }];
        if let Err(e) = overlay.render_annotations_and_cursor(&sample, Some(((x - vx) as f32, (y - vy) as f32))) {
            return NativeResult::failure(format!("DComp render failed: {e}"));
        }

        overlay.show_no_activate();
        std::thread::sleep(std::time::Duration::from_millis(60));
        overlay.pump_messages();

        let after_show_fg = GetForegroundWindow();
        let pt_hwnd_during_overlay = WindowFromPoint(POINT { x, y });
        let hit_overlay = pt_hwnd_during_overlay == overlay.hwnd;

        let mut after_click_fg = after_show_fg;
        if send_click {
            let norm_x = (((x - vx) as f64) * 65535.0 / (vw.max(2) as f64 - 1.0)).round() as i32;
            let norm_y = (((y - vy) as f64) * 65535.0 / (vh.max(2) as f64 - 1.0)).round() as i32;
            let inputs = [
                INPUT {
                    r#type: INPUT_MOUSE,
                    Anonymous: INPUT_0 {
                        mi: MOUSEINPUT {
                            dx: norm_x,
                            dy: norm_y,
                            mouseData: 0,
                            dwFlags: MOUSEEVENTF_MOVE | MOUSEEVENTF_ABSOLUTE | MOUSEEVENTF_VIRTUALDESK,
                            time: 0,
                            dwExtraInfo: 0,
                        },
                    },
                },
                INPUT {
                    r#type: INPUT_MOUSE,
                    Anonymous: INPUT_0 {
                        mi: MOUSEINPUT {
                            dx: norm_x,
                            dy: norm_y,
                            mouseData: 0,
                            dwFlags: MOUSEEVENTF_LEFTDOWN | MOUSEEVENTF_ABSOLUTE | MOUSEEVENTF_VIRTUALDESK,
                            time: 0,
                            dwExtraInfo: 0,
                        },
                    },
                },
                INPUT {
                    r#type: INPUT_MOUSE,
                    Anonymous: INPUT_0 {
                        mi: MOUSEINPUT {
                            dx: norm_x,
                            dy: norm_y,
                            mouseData: 0,
                            dwFlags: MOUSEEVENTF_LEFTUP | MOUSEEVENTF_ABSOLUTE | MOUSEEVENTF_VIRTUALDESK,
                            time: 0,
                            dwExtraInfo: 0,
                        },
                    },
                },
            ];
            let _ = SendInput(&inputs, size_of::<INPUT>() as i32);
            std::thread::sleep(std::time::Duration::from_millis(120));
            overlay.pump_messages();
            after_click_fg = GetForegroundWindow();
        }

        overlay.hide();

        let show_preserved = before_show_fg == after_show_fg;
        let not_overlay_after_click = after_click_fg != overlay.hwnd;
        let ok = show_preserved && !hit_overlay && not_overlay_after_click;

        let data = serde_json::json!({
            "ok": ok,
            "show_preserved_foreground": show_preserved,
            "hit_overlay_on_window_from_point": hit_overlay,
            "not_overlay_after_click": not_overlay_after_click,
            "before_show_hwnd": format!("{:?}", before_show_fg.0),
            "after_show_hwnd": format!("{:?}", after_show_fg.0),
            "after_click_hwnd": format!("{:?}", after_click_fg.0),
            "overlay_hwnd": format!("{:?}", overlay.hwnd.0),
            "point_hwnd": format!("{:?}", pt_hwnd_during_overlay.0),
            "dpi_x": overlay.dpi_x,
            "dpi_y": overlay.dpi_y,
        });

        if ok {
            NativeResult::success("Behavioral click-through and focus preservation verified", Some(data))
        } else {
            NativeResult::failure(format!("Overlay focus-steal/click-through check failed: {}", data))
        }
    }
    #[cfg(not(windows))]
    {
        let _ = (x, y, send_click);
        NativeResult::failure("Overlay verification requires Windows")
    }
}
