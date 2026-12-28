//! Finds Python interpreters and says what each one lacks. Throwaway spike code.

use crate::tree;
use serde::Serialize;
use std::collections::HashSet;
use std::io::Read;
use std::path::{Path, PathBuf};
use std::process::{Command, Stdio};
use std::time::{Duration, Instant};

/// Runs in every candidate, so it must work on old versions too.
const PROBE: &str = r#"
import sys, json
r = {"version": "%d.%d.%d" % sys.version_info[:3], "prefix": sys.prefix,
     "venv": sys.prefix != getattr(sys, "base_prefix", sys.prefix), "core": None}
try:
    from importlib.metadata import version
    r["core"] = version("spike-server")
except Exception:
    pass
print("PROBE " + json.dumps(r))
"#;

#[derive(Serialize, Clone)]
pub struct Interpreter {
    path: PathBuf,
    /// "ready", "no core", "too old" or "not working"
    status: &'static str,
    detail: String,
    info: serde_json::Value,
}

/// An AppImage adds its own folders to LD_LIBRARY_PATH, PYTHONPATH, PATH and more. The user's
/// Python must not see them, or it would load the app's libraries instead of the system's.
fn remove_appimage(command: &mut Command) {
    let Ok(folder) = std::env::var("APPDIR") else { return };
    for (key, value) in std::env::vars().filter(|(_, value)| value.contains(&folder)) {
        let kept: Vec<&str> = value.split(':').filter(|p| !p.is_empty() && !p.starts_with(&folder)).collect();
        if kept.is_empty() {
            command.env_remove(key);
        } else {
            command.env(key, kept.join(":"));
        }
    }
    command.env_remove("APPDIR").env_remove("APPIMAGE");
}

pub fn command(python: &Path) -> Command {
    let mut command = Command::new(python);
    // PYTHONHOME would point every interpreter at another one's standard library.
    remove_appimage(&mut command);
    command.env_remove("PYTHONHOME").env("PYTHONUTF8", "1").env("PYTHONUNBUFFERED", "1");
    command
}

/// Runs a command to the end, killing it after `limit`. Returns success and its output.
pub fn output(mut command: Command, limit: Duration) -> Result<(bool, String), String> {
    tree::prepare(&mut command);
    command.stdin(Stdio::null()).stdout(Stdio::piped()).stderr(Stdio::piped());
    let mut child = command.spawn().map_err(|e| e.to_string())?;
    let tree = tree::adopt(&child).map_err(|e| e.to_string())?;
    let read = |mut pipe: Box<dyn Read + Send>| {
        std::thread::spawn(move || {
            let mut bytes = Vec::new();
            let _ = pipe.read_to_end(&mut bytes);
            String::from_utf8_lossy(&bytes).into_owned()
        })
    };
    let out = read(Box::new(child.stdout.take().unwrap()));
    let err = read(Box::new(child.stderr.take().unwrap()));
    let start = Instant::now();
    let status = loop {
        match child.try_wait().map_err(|e| e.to_string())? {
            Some(status) => break Some(status),
            None if start.elapsed() > limit => {
                tree.kill();
                let _ = child.wait();
                break None;
            }
            None => std::thread::sleep(Duration::from_millis(10)),
        }
    };
    let text = out.join().unwrap() + &err.join().unwrap();
    match status {
        Some(status) => Ok((status.success(), text)),
        None => Err(format!("no answer after {} s", limit.as_secs())),
    }
}

pub fn probe(path: &Path) -> Interpreter {
    let mut command = command(path);
    command.args(["-c", PROBE]).current_dir(std::env::temp_dir()); // "-c" puts the current folder on sys.path
    let result = |status, detail: String, info| Interpreter { path: path.into(), status, detail, info };
    let text = match output(command, Duration::from_secs(10)) {
        Err(error) => return result("not working", error, serde_json::Value::Null),
        Ok((_, text)) => text,
    };
    let Some(info) = text.lines().find_map(|l| l.strip_prefix("PROBE ")).and_then(|j| serde_json::from_str::<serde_json::Value>(j).ok())
    else {
        return result("not working", text.trim().chars().take(300).collect(), serde_json::Value::Null);
    };
    let version = info["version"].as_str().unwrap_or("").to_string();
    let parts: Vec<u32> = version.split('.').filter_map(|p| p.parse().ok()).collect();
    if parts < vec![3, 10] {
        return result("too old", format!("Python {version}; 3.10 or newer is needed"), info);
    }
    match info["core"].as_str() {
        Some(core) => result("ready", format!("Python {version}, core {core}"), info.clone()),
        None => result("no core", format!("Python {version}; run: pip install spike-server"), info),
    }
}

fn exe(folder: &Path) -> PathBuf {
    folder.join(if cfg!(windows) { "Scripts/python.exe" } else { "bin/python" })
}

fn run_tool(program: &Path, args: &[&str]) -> String {
    let mut command = Command::new(program);
    remove_appimage(&mut command);
    command.args(args);
    output(command, Duration::from_secs(10)).map(|r| r.1).unwrap_or_default()
}

/// Lists interpreters from the project folder, PATH, uv, the `py` launcher and conda.
pub fn list(project: &Path) -> Vec<Interpreter> {
    let mut found: Vec<PathBuf> = Vec::new();
    for entry in std::fs::read_dir(project).into_iter().flatten().flatten() {
        if entry.path().join("pyvenv.cfg").is_file() {
            found.push(exe(&entry.path()));
        }
    }
    let home = PathBuf::from(std::env::var_os(if cfg!(windows) { "USERPROFILE" } else { "HOME" }).unwrap_or_default());
    let path = std::env::var_os("PATH").unwrap_or_default();
    // An app started from a desktop menu may not have the user's shell PATH.
    let folders: Vec<PathBuf> = std::env::split_paths(&path).chain([home.join(".local/bin"), home.join(".cargo/bin")]).collect();
    let names: &[&str] = if cfg!(windows) { &["python.exe"] } else { &["python3", "python"] };
    for folder in &folders {
        found.extend(names.iter().map(|n| folder.join(n)).filter(|p| p.exists()));
    }
    let tool = |name: &str| folders.iter().map(|f| f.join(name)).find(|p| p.exists());
    if let Some(uv) = tool(if cfg!(windows) { "uv.exe" } else { "uv" }) {
        let text = run_tool(&uv, &["python", "list", "--only-installed", "--output-format", "json"]);
        let start = text.find('[').unwrap_or(0);
        let mut stream = serde_json::Deserializer::from_str(&text[start..]).into_iter::<serde_json::Value>();
        if let Some(Ok(serde_json::Value::Array(items))) = stream.next() {
            found.extend(items.iter().filter_map(|i| i["path"].as_str()).map(PathBuf::from));
        }
    }
    if let Some(py) = tool("py.exe") {
        for line in run_tool(&py, &["-0p"]).lines() {
            if let Some(at) = line.find(":\\") {
                found.push(PathBuf::from(line[at - 1..].trim()));
            }
        }
    }
    if let Ok(text) = std::fs::read_to_string(home.join(".conda/environments.txt")) {
        found.extend(text.lines().map(|l| if cfg!(windows) { Path::new(l).join("python.exe") } else { exe(Path::new(l)) }));
    }
    let mut seen = HashSet::new();
    found.retain(|p| seen.insert(p.clone()));
    let threads: Vec<_> = found.into_iter().map(|p| std::thread::spawn(move || probe(&p))).collect();
    // Several paths can lead to the same interpreter. sys.prefix tells them apart; resolving the
    // links would not, since a Linux venv's python is a link to the base one.
    let mut prefixes = HashSet::new();
    threads.into_iter().filter_map(|t| t.join().ok())
        .filter(|i| i.info["prefix"].as_str().is_none_or(|p| prefixes.insert(p.to_lowercase()))).collect()
}

/// Creates a venv and installs the core in it.
pub fn create(base: &Path, folder: &Path, package: &str) -> Result<Interpreter, String> {
    let step = |mut c: Command, args: &[&std::ffi::OsStr]| {
        c.args(args);
        match output(c, Duration::from_secs(300)) {
            Ok((true, _)) => Ok(()),
            Ok((false, text)) => Err(text),
            Err(error) => Err(error),
        }
    };
    step(command(base), &["-m".as_ref(), "venv".as_ref(), folder.as_os_str()])?;
    step(command(&exe(folder)), &["-m".as_ref(), "pip".as_ref(), "install".as_ref(), "-q".as_ref(), package.as_ref()])?;
    Ok(probe(&exe(folder)))
}
