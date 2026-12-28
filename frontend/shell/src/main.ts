import { initFederation } from '@angular-architects/native-federation';

// No module UI is known at startup: the shell will ask the Python server for the list.
initFederation({}, { hostRemoteEntry: { url: './remoteEntry.json' } })
  .then(() => import('./bootstrap'))
  .catch((error) => console.error(error));
