use crate::NativeResult;
use serde::{Deserialize, Serialize};

#[cfg(windows)]
use windows::Win32::System::Com::{
    CoCreateInstance, CoInitializeEx, CLSCTX_INPROC_SERVER, COINIT_MULTITHREADED,
};
#[cfg(windows)]
use windows::Win32::UI::Accessibility::{
    CUIAutomation, IUIAutomation, IUIAutomationElement, IUIAutomationInvokePattern,
    IUIAutomationValuePattern, TreeScope_Descendants, UIA_InvokePatternId, UIA_ValuePatternId,
};

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct UiElementInfo {
    pub id: usize,
    pub name: String,
    pub control_type: String,
    pub x: i32,
    pub y: i32,
    pub width: i32,
    pub height: i32,
    pub is_password: bool,
    pub is_enabled: bool,
}

pub fn inspect_foreground_elements(max_elements: usize) -> Result<Vec<UiElementInfo>, String> {
    #[cfg(windows)]
    {
        unsafe {
            let _ = CoInitializeEx(None, COINIT_MULTITHREADED);
            let uia: IUIAutomation = CoCreateInstance(&CUIAutomation, None, CLSCTX_INPROC_SERVER)
                .map_err(|e| format!("CoCreateInstance CUIAutomation failed: {e}"))?;
            let root: IUIAutomationElement = uia
                .GetFocusedElement()
                .or_else(|_| uia.GetRootElement())
                .map_err(|e| format!("Failed to get root/focused element: {e}"))?;

            let cond = uia
                .CreateTrueCondition()
                .map_err(|e| format!("CreateTrueCondition failed: {e}"))?;
            let arr = root
                .FindAll(TreeScope_Descendants, &cond)
                .map_err(|e| format!("FindAll failed: {e}"))?;
            let len = arr.Length().unwrap_or(0).min(max_elements as i32);
            let mut elements = Vec::new();
            for i in 0..len {
                if let Ok(el) = arr.GetElement(i) {
                    let is_pw = el.CurrentIsPassword().map(|b| b.as_bool()).unwrap_or(false);
                    if is_pw {
                        // Never expose password fields or values
                        continue;
                    }
                    let name = el.CurrentName().map(|s| s.to_string()).unwrap_or_default();
                    let rect = el.CurrentBoundingRectangle().unwrap_or_default();
                    let w = rect.right - rect.left;
                    let h = rect.bottom - rect.top;
                    if name.trim().is_empty() || w <= 0 || h <= 0 {
                        continue;
                    }
                    let ct = el.CurrentLocalizedControlType().map(|s| s.to_string()).unwrap_or_default();
                    let enabled = el.CurrentIsEnabled().map(|b| b.as_bool()).unwrap_or(true);
                    elements.push(UiElementInfo {
                        id: elements.len() + 1,
                        name,
                        control_type: ct,
                        x: rect.left + w / 2,
                        y: rect.top + h / 2,
                        width: w,
                        height: h,
                        is_password: false,
                        is_enabled: enabled,
                    });
                }
            }
            Ok(elements)
        }
    }
    #[cfg(not(windows))]
    {
        let _ = max_elements;
        Ok(Vec::new())
    }
}

pub fn uia_invoke_by_name(target_name: &str) -> NativeResult {
    #[cfg(windows)]
    {
        unsafe {
            let _ = CoInitializeEx(None, COINIT_MULTITHREADED);
            let Ok(uia) = CoCreateInstance::<_, IUIAutomation>(&CUIAutomation, None, CLSCTX_INPROC_SERVER) else {
                return NativeResult::failure("CUIAutomation init failed");
            };
            let Ok(root) = uia.GetRootElement() else {
                return NativeResult::failure("GetRootElement failed");
            };
            let Ok(cond) = uia.CreateTrueCondition() else {
                return NativeResult::failure("CreateTrueCondition failed");
            };
            let Ok(arr) = root.FindAll(TreeScope_Descendants, &cond) else {
                return NativeResult::failure("FindAll failed");
            };
            let len = arr.Length().unwrap_or(0).min(120);
            for i in 0..len {
                if let Ok(el) = arr.GetElement(i) {
                    if el.CurrentIsPassword().map(|b| b.as_bool()).unwrap_or(false) {
                        continue;
                    }
                    let name = el.CurrentName().map(|s| s.to_string()).unwrap_or_default();
                    if name.eq_ignore_ascii_case(target_name) {
                        if let Ok(pat) = el.GetCurrentPatternAs::<IUIAutomationInvokePattern>(UIA_InvokePatternId) {
                            if pat.Invoke().is_ok() {
                                return NativeResult::success(format!("Invoked UIA element '{target_name}'"), None);
                            }
                        }
                        if el.SetFocus().is_ok() {
                            return NativeResult::success(format!("Focused UIA element '{target_name}'"), None);
                        }
                    }
                }
            }
            NativeResult::failure(format!("UIA element '{target_name}' not found"))
        }
    }
    #[cfg(not(windows))]
    {
        let _ = target_name;
        NativeResult::failure("Not on Windows")
    }
}

pub fn uia_set_value_by_name(target_name: &str, value: &str) -> NativeResult {
    #[cfg(windows)]
    {
        unsafe {
            let _ = CoInitializeEx(None, COINIT_MULTITHREADED);
            let Ok(uia) = CoCreateInstance::<_, IUIAutomation>(&CUIAutomation, None, CLSCTX_INPROC_SERVER) else {
                return NativeResult::failure("CUIAutomation init failed");
            };
            let Ok(root) = uia.GetRootElement() else {
                return NativeResult::failure("GetRootElement failed");
            };
            let Ok(cond) = uia.CreateTrueCondition() else {
                return NativeResult::failure("CreateTrueCondition failed");
            };
            let Ok(arr) = root.FindAll(TreeScope_Descendants, &cond) else {
                return NativeResult::failure("FindAll failed");
            };
            let len = arr.Length().unwrap_or(0).min(120);
            for i in 0..len {
                if let Ok(el) = arr.GetElement(i) {
                    if el.CurrentIsPassword().map(|b| b.as_bool()).unwrap_or(false) {
                        return NativeResult::failure("Refusing to write into password field via automation");
                    }
                    let name = el.CurrentName().map(|s| s.to_string()).unwrap_or_default();
                    if name.eq_ignore_ascii_case(target_name) {
                        if let Ok(pat) = el.GetCurrentPatternAs::<IUIAutomationValuePattern>(UIA_ValuePatternId) {
                            let bstr = windows::core::BSTR::from(value);
                            if pat.SetValue(&bstr).is_ok() {
                                return NativeResult::success(format!("Set UIA value on '{target_name}'"), None);
                            }
                        }
                    }
                }
            }
            NativeResult::failure(format!("UIA value element '{target_name}' not found"))
        }
    }
    #[cfg(not(windows))]
    {
        let _ = (target_name, value);
        NativeResult::failure("Not on Windows")
    }
}

#[cfg(windows)]
unsafe fn runtime_id_to_string(el: &IUIAutomationElement) -> Option<String> {
    use windows::Win32::System::Ole::{
        SafeArrayDestroy, SafeArrayGetElement, SafeArrayGetLBound, SafeArrayGetUBound,
    };
    let psa = el.GetRuntimeId().ok()?;
    if psa.is_null() {
        return None;
    }
    let lbound = SafeArrayGetLBound(psa, 1).unwrap_or(0);
    let ubound = SafeArrayGetUBound(psa, 1).unwrap_or(-1);
    let mut parts = Vec::new();
    for i in lbound..=ubound {
        let mut val: i32 = 0;
        if SafeArrayGetElement(psa, &i, &mut val as *mut i32 as *mut core::ffi::c_void).is_ok() {
            parts.push(val.to_string());
        }
    }
    let _ = SafeArrayDestroy(psa);
    if parts.is_empty() {
        None
    } else {
        Some(parts.join("."))
    }
}

/// Fast in-process scoped UIA existence check inside `hwnd` (or `GetForegroundWindow()` if None).
/// Returns `(exists, uia_ms)`. Never walks the full Desktop root tree.
pub fn uia_element_exists_scoped(
    runtime_id: Option<&str>,
    name: Option<&str>,
    hwnd: Option<isize>,
) -> (bool, f64) {
    let t0 = std::time::Instant::now();
    #[cfg(windows)]
    {
        use windows::core::VARIANT;
        use windows::Win32::Foundation::HWND;
        use windows::Win32::UI::Accessibility::UIA_NamePropertyId;
        use windows::Win32::UI::WindowsAndMessaging::GetForegroundWindow;

        if runtime_id.is_none() && name.is_none() {
            return (true, t0.elapsed().as_secs_f64() * 1000.0);
        }
        unsafe {
            let _ = CoInitializeEx(None, COINIT_MULTITHREADED);
            let target_hwnd = match hwnd {
                Some(h) if h != 0 => HWND(h as *mut core::ffi::c_void),
                _ => GetForegroundWindow(),
            };
            if target_hwnd.0.is_null() {
                return (false, t0.elapsed().as_secs_f64() * 1000.0);
            }
            let Ok(uia) = CoCreateInstance::<_, IUIAutomation>(
                &CUIAutomation,
                None,
                CLSCTX_INPROC_SERVER,
            ) else {
                return (false, t0.elapsed().as_secs_f64() * 1000.0);
            };
            let Ok(root) = uia.ElementFromHandle(target_hwnd) else {
                return (false, t0.elapsed().as_secs_f64() * 1000.0);
            };

            // Fast path: match by Name property condition first when name is supplied
            if let Some(target_name) = name {
                let var = VARIANT::from(windows::core::BSTR::from(target_name));
                if let Ok(cond) = uia.CreatePropertyCondition(UIA_NamePropertyId, &var) {
                    if let Some(target_rid) = runtime_id {
                        if let Ok(arr) = root.FindAll(TreeScope_Descendants, &cond) {
                            let len = arr.Length().unwrap_or(0);
                            for i in 0..len {
                                if let Ok(el) = arr.GetElement(i) {
                                    if runtime_id_to_string(&el).as_deref() == Some(target_rid) {
                                        return (true, t0.elapsed().as_secs_f64() * 1000.0);
                                    }
                                }
                            }
                        }
                        return (false, t0.elapsed().as_secs_f64() * 1000.0);
                    } else if let Ok(el) = root.FindFirst(TreeScope_Descendants, &cond) {
                        let _ = el;
                        return (true, t0.elapsed().as_secs_f64() * 1000.0);
                    } else {
                        return (false, t0.elapsed().as_secs_f64() * 1000.0);
                    }
                }
            }

            // RuntimeId-only scan scoped to target_hwnd descendants
            if let Some(target_rid) = runtime_id {
                if let Ok(cond) = uia.CreateTrueCondition() {
                    if let Ok(arr) = root.FindAll(TreeScope_Descendants, &cond) {
                        let len = arr.Length().unwrap_or(0);
                        for i in 0..len {
                            if let Ok(el) = arr.GetElement(i) {
                                if runtime_id_to_string(&el).as_deref() == Some(target_rid) {
                                    return (true, t0.elapsed().as_secs_f64() * 1000.0);
                                }
                            }
                        }
                    }
                }
                return (false, t0.elapsed().as_secs_f64() * 1000.0);
            }
            (false, t0.elapsed().as_secs_f64() * 1000.0)
        }
    }
    #[cfg(not(windows))]
    {
        let _ = (runtime_id, name, hwnd);
        (true, t0.elapsed().as_secs_f64() * 1000.0)
    }
}
