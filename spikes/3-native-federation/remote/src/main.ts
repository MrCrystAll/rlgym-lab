import { bootstrapApplication } from '@angular/platform-browser';
import { Panel } from './app/panel';

// Only used when the module author runs the UI on its own.
bootstrapApplication(Panel).catch((error) => console.error(error));
