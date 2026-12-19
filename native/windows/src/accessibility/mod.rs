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
