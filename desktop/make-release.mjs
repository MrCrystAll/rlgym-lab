// Signs the installers in a folder and writes latest.json, the file installed apps read to find
// updates. Then it checks the signatures as an installed app would.
//
// Usage: node desktop/make-release.mjs <folder>. The key comes from TAURI_SIGNING_PRIVATE_KEY and
// TAURI_SIGNING_PRIVATE_KEY_PASSWORD. Tests can set RELEASE_CONFIG (a file merged into
// tauri.conf.json, as `tauri build --config` does) and RELEASE_URL.
import { execFileSync } from 'node:child_process';
import { createHash, createPublicKey, verify } from 'node:crypto';
import { readFileSync, readdirSync, writeFileSync } from 'node:fs';
import { createRequire } from 'node:module';
import { join, resolve } from 'node:path';

const folder = resolve(process.argv[2]);
const readJson = (path) => JSON.parse(readFileSync(path, 'utf8'));
const base = readJson(join(import.meta.dirname, 'tauri.conf.json'));
const changes = process.env.RELEASE_CONFIG ? readJson(process.env.RELEASE_CONFIG) : {};
const version = changes.version ?? base.version;
const pubkey = changes.plugins?.updater?.pubkey ?? base.plugins.updater.pubkey;
const address =
  process.env.RELEASE_URL ??
  `https://github.com/MrCrystAll/rlgym-lab/releases/download/app-v${version}`;
if (!pubkey) throw new Error('plugins.updater.pubkey is empty in tauri.conf.json');

const decode = (text) => Buffer.from(text, 'base64');
const lines = (text) => decode(text).toString('utf8').split('\n');

/** Throws unless `signature` was made for this file and version, by the app's key (minisign format). */
function check(file, signature) {
  const key = decode(lines(pubkey)[1]); // 2 bytes of algorithm, 8 of key id, then the key
  const [, first, comment, second] = lines(signature);
  const signed = decode(first);
  // Node only reads keys with this standard header in front.
  const der = Buffer.concat([Buffer.from('302a300506032b6570032100', 'hex'), key.subarray(10)]);
  const publicKey = createPublicKey({ key: der, format: 'der', type: 'spki' });
  const hash = createHash('blake2b512').update(readFileSync(file)).digest();
  const text = comment.trimEnd().replace('trusted comment: ', '');
  const good =
    key.subarray(2, 10).equals(signed.subarray(2, 10)) &&
    verify(null, hash, publicKey, signed.subarray(10)) &&
    verify(
      null,
      Buffer.concat([signed.subarray(10), Buffer.from(text)]),
      publicKey,
      decode(second),
    );
  if (!good) throw new Error(`${file}: not signed with the key in tauri.conf.json`);
  if (!text.split(/[\t :]/).includes(version))
    throw new Error(`${file}: not signed for ${version}`);
}

const cli = createRequire(import.meta.url).resolve('@tauri-apps/cli/tauri.js');
const platforms = {};
for (const [platform, ending] of [
  ['windows-x86_64', '-setup.exe'],
  ['linux-x86_64', '.AppImage'],
]) {
  const names = readdirSync(folder).filter((name) => name.endsWith(ending));
  if (names.length !== 1 || !names[0].includes(`_${version}_`)) {
    throw new Error(`expected one ${ending} file of version ${version}, found: ${names}`);
  }
  const file = join(folder, names[0]);
  execFileSync(process.execPath, [cli, 'signer', 'sign', '--app-version', version, file]);
  const signature = readFileSync(`${file}.sig`, 'utf8').trim();
  check(file, signature);
  platforms[platform] = { signature, url: `${address}/${encodeURIComponent(names[0])}` };
}
const latest = { version, notes: process.env.RELEASE_NOTES ?? '', platforms };
writeFileSync(join(folder, 'latest.json'), JSON.stringify(latest, null, 2));
console.log(`version ${version}: signed and checked ${Object.keys(platforms).join(', ')}`);
