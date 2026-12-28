// Opens the packaged app and checks that its page is shown with its styles.
//
// Dev mode and the unit tests can't see this: only the packaged app has the content security
// policy, which can block Angular's styles without any error.
//
// Usage: node desktop/check-app.mjs [program]. On Linux it needs WebKitWebDriver.
import { execFileSync, spawn } from 'node:child_process';
import { mkdtempSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join, resolve } from 'node:path';

const windows = process.platform === 'win32';
const target = process.env.CARGO_TARGET_DIR ?? join(import.meta.dirname, 'target');
const program = resolve(
  process.argv[2] ?? join(target, 'release', `rlgym-lab-desktop${windows ? '.exe' : ''}`),
);
const PORT = 9377;
const LOOK = `(() => {
  const main = document.querySelector('app-root main');
  return main && { title: main.querySelector('h1')?.textContent, padding: getComputedStyle(main).padding };
})()`;

const json = async (path, body) => {
  const options = body && {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(body),
  };
  const response = await fetch(`http://127.0.0.1:${PORT}${path}`, options);
  const result = await response.json();
  if (!response.ok) throw new Error(JSON.stringify(result));
  return result;
};

/** Try again until it works: the app needs a moment to start, more on a fresh CI machine. */
async function retry(action) {
  const end = Date.now() + 90_000;
  for (;;) {
    try {
      const result = await action();
      if (result) return result;
    } catch (error) {
      if (Date.now() > end) throw error;
    }
    if (Date.now() > end) throw new Error('the page never appeared');
    await new Promise((done) => setTimeout(done, 200));
  }
}

/** Windows: WebView2 is Chromium, so it can open a debugging port. */
async function lookOnWindows() {
  const pages = await json('/json');
  const socket = new WebSocket(pages.find((page) => page.type === 'page').webSocketDebuggerUrl);
  await new Promise((done, fail) => Object.assign(socket, { onopen: done, onerror: fail }));
  const answer = new Promise(
    (done) => (socket.onmessage = (event) => done(JSON.parse(event.data))),
  );
  const params = { expression: LOOK, returnByValue: true };
  socket.send(JSON.stringify({ id: 1, method: 'Runtime.evaluate', params }));
  const { result } = await answer;
  socket.close();
  return result.result.value;
}

/** Windows, after a failure: did the webview start, and did it get the debugging port? */
function webviews() {
  const query = `Get-CimInstance Win32_Process -Filter "Name='msedgewebview2.exe'" | ForEach-Object CommandLine`;
  const lines = execFileSync('powershell', ['-NoProfile', '-Command', query], { encoding: 'utf8' });
  const all = lines.split('\n').filter((line) => line.trim());
  return `${all.length} webview processes, ${all.filter((line) => line.includes(PORT)).length} with the port`;
}

const env = windows
  ? {
      WEBVIEW2_ADDITIONAL_BROWSER_ARGUMENTS: `--remote-debugging-port=${PORT}`,
      WEBVIEW2_USER_DATA_FOLDER: mkdtempSync(join(tmpdir(), 'rlgym-lab-check-')),
    }
  : { TAURI_WEBVIEW_AUTOMATION: 'true' };
const command = windows ? [program, []] : ['WebKitWebDriver', [`--port=${PORT}`]];
const child = spawn(...command, { env: { ...process.env, ...env }, stdio: 'inherit' });
child.on('error', (error) => {
  console.error(`could not start ${command[0]}: ${error.message}`);
  process.exit(1);
});

let session;
try {
  let look = lookOnWindows;
  if (!windows) {
    // Linux: WebKitGTK's driver starts the app itself.
    const alwaysMatch = { 'webkitgtk:browserOptions': { binary: program, args: [] } };
    await retry(() => json('/status'));
    session = (await json('/session', { capabilities: { alwaysMatch } })).value.sessionId;
    const script = { script: `return ${LOOK}`, args: [] };
    look = async () => (await json(`/session/${session}/execute/sync`, script)).value;
  }
  const seen = await retry(look);
  console.log(seen);
  if (seen.title !== 'rlgym-lab') throw new Error('unexpected page');
  if (seen.padding === '0px') throw new Error("the page's styles are blocked");
  console.log('ok: the app shows its page, with its styles');
} catch (error) {
  const alive = child.exitCode === null && child.signalCode === null;
  const state = alive ? 'still running' : `ended with code ${child.exitCode ?? child.signalCode}`;
  let message = `${error.message} (${command[0].split(/[\\/]/).pop()} ${state}`;
  if (windows) {
    const pages = await json('/json').catch((reason) => `none, ${reason.cause?.code ?? reason}`);
    message += `; pages: ${JSON.stringify(pages.map?.((page) => [page.type, page.url]) ?? pages)}; ${webviews()}`;
  }
  // "::error::" makes GitHub show the message on the run's summary.
  console.error(`${process.env.GITHUB_ACTIONS ? '::error::' : ''}FAILED: ${message})`);
  process.exitCode = 1;
} finally {
  if (session) await fetch(`http://127.0.0.1:${PORT}/session/${session}`, { method: 'DELETE' });
  child.kill();
}
