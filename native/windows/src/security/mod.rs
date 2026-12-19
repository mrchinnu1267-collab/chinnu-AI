use crate::NativeResult;

#[cfg(windows)]
use windows::{
    core::{PCWSTR, PWSTR},
    Win32::Security::Credentials::{
        CredDeleteW, CredFree, CredReadW, CredWriteW, CREDENTIALW, CRED_PERSIST_LOCAL_MACHINE,
        CRED_TYPE_GENERIC,
    },
};

const TARGET_PREFIX: &str = "AI_WINDOWS_KEY_";

fn to_wide(s: &str) -> Vec<u16> {
    s.encode_utf16().chain(std::iter::once(0)).collect()
}

pub fn store_secret(provider: &str, secret: &str) -> NativeResult {
    #[cfg(windows)]
    {
        let target_name = format!("{}{}", TARGET_PREFIX, provider.to_uppercase());
        let mut target_wide = to_wide(&target_name);
        let mut user_wide = to_wide("ai-windows");
        let secret_bytes = secret.as_bytes();
        let cred = CREDENTIALW {
            Flags: Default::default(),
            Type: CRED_TYPE_GENERIC,
            TargetName: PWSTR(target_wide.as_mut_ptr()),
            Comment: PWSTR::null(),
            LastWritten: Default::default(),
            CredentialBlobSize: secret_bytes.len() as u32,
            CredentialBlob: secret_bytes.as_ptr() as *mut u8,
            Persist: CRED_PERSIST_LOCAL_MACHINE,
            AttributeCount: 0,
            Attributes: std::ptr::null_mut(),
            TargetAlias: PWSTR::null(),
            UserName: PWSTR(user_wide.as_mut_ptr()),
        };
        let res = unsafe { CredWriteW(&cred, 0) };
        match res {
            Ok(_) => NativeResult::success(format!("Stored credential for {provider}"), None),
            Err(e) => NativeResult::failure(format!("CredWriteW failed: {e}")),
        }
    }
    #[cfg(not(windows))]
    {
        let _ = (provider, secret);
        NativeResult::failure("Windows Credential Manager is only available on Windows")
    }
}

pub fn read_secret(provider: &str) -> Result<String, String> {
    #[cfg(windows)]
    {
        let target_name = format!("{}{}", TARGET_PREFIX, provider.to_uppercase());
        let target_wide = to_wide(&target_name);
        let mut cred_ptr: *mut CREDENTIALW = std::ptr::null_mut();
        let res = unsafe { CredReadW(PCWSTR(target_wide.as_ptr()), CRED_TYPE_GENERIC, 0, &mut cred_ptr) };
        if let Err(e) = res {
            return Err(format!("Credential not found for {provider}: {e}"));
        }
        let secret = unsafe {
            let cred = &*cred_ptr;
            let slice = std::slice::from_raw_parts(cred.CredentialBlob, cred.CredentialBlobSize as usize);
            String::from_utf8_lossy(slice).to_string()
        };
        unsafe { CredFree(cred_ptr as *const _) };
        Ok(secret)
    }
    #[cfg(not(windows))]
    {
        let _ = provider;
        Err("Not on Windows".into())
    }
}

pub fn delete_secret(provider: &str) -> NativeResult {
    #[cfg(windows)]
    {
        let target_name = format!("{}{}", TARGET_PREFIX, provider.to_uppercase());
        let target_wide = to_wide(&target_name);
        let res = unsafe { CredDeleteW(PCWSTR(target_wide.as_ptr()), CRED_TYPE_GENERIC, 0) };
        match res {
            Ok(_) => NativeResult::success(format!("Deleted credential for {provider}"), None),
            Err(e) => NativeResult::failure(format!("CredDeleteW failed: {e}")),
        }
    }
    #[cfg(not(windows))]
    {
        let _ = provider;
        NativeResult::failure("Not on Windows")
    }
}
