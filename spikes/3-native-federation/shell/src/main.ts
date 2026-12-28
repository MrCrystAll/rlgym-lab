import { initFederation } from '@angular-architects/native-federation';

async function start(): Promise<void> {
  // No remote is known here: they come later, from the server's list of plugins.
  await initFederation({}, { hostRemoteEntry: { url: './remoteEntry.json' } });
  await import('./bootstrap');
}

start().catch((error) =>
  (window as any).report({ fatal: String(error) }));
