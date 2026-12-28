const { invoke } = window.__TAURI__.core;
const $ = (id) => document.getElementById(id);
const log = (value) => ($('log').textContent = JSON.stringify(value, null, 2));
const pause = (ms) => new Promise((resolve) => setTimeout(resolve, ms));

async function talk(port) {
  const who = await (await fetch(`http://127.0.0.1:${port}/whoami`)).json();
  const ticks = await new Promise((resolve, reject) => {
    const socket = new WebSocket(`ws://127.0.0.1:${port}/ws`); // stays open on purpose
    let n = 0;
    socket.onmessage = () => ++n === 3 && resolve(n);
    socket.onerror = () => reject(new Error('WebSocket failed'));
  });
  return { ...who, ticks };
}

function show(items) {
  $('list').replaceChildren(...items.map((item) => {
    const row = document.createElement('tr');
    for (const text of [item.path, item.status, item.detail]) row.insertCell().textContent = text;
    const button = document.createElement('button');
    button.textContent = 'Start';
    button.disabled = item.status !== 'ready';
    button.onclick = () => begin(item.path).then(log, log);
    row.insertCell().append(button);
    return row;
  }));
}

async function begin(python) {
  const cwd = $('project').value || '.';
  return talk(await invoke('start', { python, args: ['--marker', `${cwd}/stopped.txt`], cwd }));
}

$('search').onclick = async () => show(await invoke('list_interpreters', { project: $('project').value }));
$('browse').onclick = async () => { const found = await invoke('browse'); if (found) show([found]); };
$('stop').onclick = async () => log(await invoke('stop'));

async function updateScenario(auto) {
  const app = await invoke('version');
  const args = ['--marker', `${auto.out}/clean stop ${app.version}.txt`];
  const port = await invoke('start', { python: auto.python, args, cwd: auto.cwd });
  const server = await talk(port);
  await invoke('report', { name: `running-${app.version}.json`, value: { ...app, server } });
  if (app.version === auto.from) {
    while (!(await invoke('go'))) await pause(50);
    const result = await invoke('update', { url: auto.update }).then((offer) => ({ offer }), (error) => ({ error }));
    result.serverStillWorks = (await talk(port)).pid === server.pid;
    await invoke('report', { name: 'result.json', value: result });
  }
  await invoke('close');
}

async function scenario(auto) {
  const result = {};
  const start = (python) => invoke('start', { python, args: auto.args, cwd: auto.cwd });
  if (auto.project) result.list = await invoke('list_interpreters', { project: auto.project });
  if (auto.browse) result.browsed = await invoke('browse');
  if (auto.create) result.created = await invoke('create_venv', auto.create).catch((error) => ({ error }));
  if (auto.first) {
    result.first = await talk(await start(auto.first));
    result.firstExit = await invoke('stop');
  }
  if (auto.python) {
    const before = performance.now();
    try {
      const port = await start(auto.python);
      result.startMs = Math.round(performance.now() - before);
      result.server = await talk(port);
      if (auto.do) await fetch(`http://127.0.0.1:${port}/do/${auto.do}`, { method: 'POST' });
      if (auto.do) await pause(1000);
    } catch (error) {
      result.startError = error instanceof Error ? String(error) : error;
    }
  }
  await invoke('report', { name: 'running.json', value: result });
  while (!(await invoke('go'))) await pause(50);
  if (auto.end === 'report exit') await invoke('report', { name: 'exited.json', value: await invoke('exited') });
  if (auto.end === 'close') await invoke('close');
  if (auto.end === 'quit') await invoke('quit');
}

const auto = await invoke('auto');
if (auto) (auto.update ? updateScenario : scenario)(auto).catch((error) => invoke('report', { name: 'running.json', value: { failed: String(error) } }));
