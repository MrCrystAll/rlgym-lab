import { createComponent } from '@angular/core';
import { createApplication } from '@angular/platform-browser';
import { SHELL, Shell } from '@spike/sdk';
import { Panel } from './panel';

/** Runs the panel as its own small Angular app, with whichever Angular copy this remote got. */
export async function mount(host: HTMLElement, shell: Shell) {
  const app = await createApplication({ providers: [{ provide: SHELL, useValue: shell }] });
  const ref = createComponent(Panel, { environmentInjector: app.injector, hostElement: host });
  app.attachView(ref.hostView);
  return ref;
}
