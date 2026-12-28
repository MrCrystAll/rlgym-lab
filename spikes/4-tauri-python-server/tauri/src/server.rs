//! Starts and stops the Python server. Throwaway spike code.

use crate::{python, tree};
use serde::Serialize;
use std::collections::VecDeque;
use std::io::{BufRead, BufReader, Read};
use std::path::Path;
use std::process::{Child, ChildStdin, Stdio};
use std::sync::{mpsc, Arc, Mutex};
use std::time::{Duration, Instant};

const GRACE: Duration = Duration::from_secs(5);

pub struct Server {
    child: Child,
    stdin: Option<ChildStdin>,
    tree: tree::Tree,
    log: Arc<Mutex<VecDeque<String>>>,
    port: mpsc::Receiver<u16>,
}

#[derive(Serialize)]
pub struct Exit {
    code: Option<i32>,
    forced: bool,
    ms: u128,
    log: Vec<String>,
}

impl Server {
    /// Must run on a thread that lives as long as the app: Linux's "die with the parent" is
    /// tied to the thread that started the process.
    pub fn spawn(python: &Path, args: &[String], cwd: &Path) -> std::io::Result<Server> {
        let mut command = python::command(python);
        command.args(["-m", "spike_server", "--app-pid", &std::process::id().to_string()]).args(args).current_dir(cwd);
        command.stdin(Stdio::piped()).stdout(Stdio::piped()).stderr(Stdio::piped());
        tree::prepare(&mut command);
        let mut child = command.spawn()?;
        let tree = tree::adopt(&child)?;
        let log = Arc::new(Mutex::new(VecDeque::new()));
        let (sender, port) = mpsc::channel();
        let out: Box<dyn Read + Send> = Box::new(child.stdout.take().unwrap());
        let err: Box<dyn Read + Send> = Box::new(child.stderr.take().unwrap());
        for pipe in [out, err] {
            let (log, sender) = (log.clone(), sender.clone());
            // Both pipes are read until the end: a full pipe would block the server.
            std::thread::spawn(move || {
                let (mut reader, mut line) = (BufReader::new(pipe), Vec::new());
                while reader.read_until(b'\n', &mut line).is_ok_and(|n| n > 0) {
                    let text = String::from_utf8_lossy(&line).trim_end().to_string(); // plugins can print anything
                    line.clear();
                    if let Some(json) = text.strip_prefix("RLGYM_LAB ") {
                        let port = serde_json::from_str::<serde_json::Value>(json).ok().and_then(|v| v["port"].as_u64());
                        let _ = sender.send(port.unwrap_or(0) as u16);
                        continue;
                    }
                    let mut log = log.lock().unwrap();
                    log.push_back(text);
                    if log.len() > 200 {
                        log.pop_front();
                    }
                }
            });
        }
        Ok(Server { stdin: child.stdin.take(), child, tree, log, port })
    }

    /// Waits for the server's "ready" line.
    pub fn wait_ready(&mut self) -> Result<u16, Exit> {
        let start = Instant::now();
        loop {
            if let Ok(port) = self.port.recv_timeout(Duration::from_millis(50)) {
                return Ok(port);
            }
            if let Some(exit) = self.exited() {
                return Err(exit);
            }
            if start.elapsed() > Duration::from_secs(60) {
                return Err(self.stop());
            }
        }
    }

    /// If the server ended by itself, cleans up what it left and says how it ended.
    pub fn exited(&mut self) -> Option<Exit> {
        let status = self.child.try_wait().ok()??;
        self.tree.kill();
        std::thread::sleep(Duration::from_millis(100)); // let the readers finish
        Some(Exit { code: status.code(), forced: false, ms: 0, log: self.log.lock().unwrap().iter().cloned().collect() })
    }

    /// Closes stdin, which asks the server to stop, then kills what is left.
    pub fn stop(&mut self) -> Exit {
        let start = Instant::now();
        drop(self.stdin.take());
        while start.elapsed() < GRACE && matches!(self.child.try_wait(), Ok(None)) {
            std::thread::sleep(Duration::from_millis(10));
        }
        let forced = matches!(self.child.try_wait(), Ok(None));
        self.tree.kill();
        if forced {
            let _ = self.child.kill();
        }
        let code = self.child.wait().ok().and_then(|s| s.code());
        Exit { code, forced, ms: start.elapsed().as_millis(), log: self.log.lock().unwrap().iter().cloned().collect() }
    }
}
