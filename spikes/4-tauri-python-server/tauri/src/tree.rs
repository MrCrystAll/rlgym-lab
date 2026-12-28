//! Kills a process together with everything it started. Throwaway spike code.
//!
//! Killing only the process we started is not enough: the server has env processes, and on
//! Windows a venv's `python.exe` is a small launcher that starts the real Python.

use std::process::{Child, Command};

#[cfg(windows)]
mod imp {
    use super::*;
    use std::os::windows::{io::AsRawHandle, process::CommandExt};
    use windows_sys::Win32::Foundation::{CloseHandle, HANDLE, INVALID_HANDLE_VALUE};
    use windows_sys::Win32::System::Diagnostics::ToolHelp::*;
    use windows_sys::Win32::System::{JobObjects::*, Threading::*};

    /// A Windows "job object": a group that child processes join automatically. The system kills
    /// the whole group when the last handle closes, so also when the app itself crashes.
    pub struct Tree(isize);

    pub fn prepare(command: &mut Command) {
        // Started suspended, so it can't start a child before it is in the job.
        // Without CREATE_NO_WINDOW, a console window would open next to the app.
        let window = if std::env::var_os("SPIKE_CONSOLE").is_some() { 0 } else { CREATE_NO_WINDOW };
        command.creation_flags(CREATE_SUSPENDED | window);
    }

    pub fn adopt(child: &Child) -> std::io::Result<Tree> {
        unsafe {
            let job = CreateJobObjectW(std::ptr::null(), std::ptr::null());
            let mut info: JOBOBJECT_EXTENDED_LIMIT_INFORMATION = std::mem::zeroed();
            info.BasicLimitInformation.LimitFlags = JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE;
            let size = std::mem::size_of_val(&info) as u32;
            if job.is_null()
                || SetInformationJobObject(job, JobObjectExtendedLimitInformation, &info as *const _ as *const _, size) == 0
                || (std::env::var_os("SPIKE_NAIVE").is_none()
                    && AssignProcessToJobObject(job, child.as_raw_handle() as HANDLE) == 0)
            {
                return Err(std::io::Error::last_os_error());
            }
            resume(child.id());
            Ok(Tree(job as isize))
        }
    }

    /// The standard library hides the main thread's handle, so look the thread up.
    unsafe fn resume(pid: u32) {
        let snapshot = CreateToolhelp32Snapshot(TH32CS_SNAPTHREAD, 0);
        if snapshot == INVALID_HANDLE_VALUE {
            return;
        }
        let mut entry: THREADENTRY32 = std::mem::zeroed();
        entry.dwSize = std::mem::size_of::<THREADENTRY32>() as u32;
        let mut more = Thread32First(snapshot, &mut entry);
        while more != 0 {
            if entry.th32OwnerProcessID == pid {
                let thread = OpenThread(THREAD_SUSPEND_RESUME, 0, entry.th32ThreadID);
                ResumeThread(thread);
                CloseHandle(thread);
            }
            more = Thread32Next(snapshot, &mut entry);
        }
        CloseHandle(snapshot);
    }

    impl Tree {
        pub fn kill(&self) {
            unsafe { TerminateJobObject(self.0 as HANDLE, 1) };
        }
    }

    impl Drop for Tree {
        fn drop(&mut self) {
            unsafe { CloseHandle(self.0 as HANDLE) };
        }
    }
}

#[cfg(unix)]
mod imp {
    use super::*;
    use std::os::unix::process::CommandExt;

    /// A process group. Unlike a Windows job it survives the app, so the Python side also asks
    /// the kernel to kill it when its parent dies (see `lifetime.py`).
    pub struct Tree(i32);

    pub fn prepare(command: &mut Command) {
        command.process_group(0);
    }

    pub fn adopt(child: &Child) -> std::io::Result<Tree> {
        Ok(Tree(child.id() as i32))
    }

    impl Tree {
        pub fn kill(&self) {
            if std::env::var_os("SPIKE_NAIVE").is_none() {
                unsafe { libc::killpg(self.0, libc::SIGKILL) };
            }
        }
    }
}

pub use imp::*;
