import * as core from '@angular/core';
import { afterNextRender, Component, ElementRef, inject, Injector, signal, viewChild, ViewContainerRef } from '@angular/core';
import { loadRemoteModule } from '@angular-architects/native-federation';
import { SHELL } from '@spike/sdk';
import { BehaviorSubject } from 'rxjs';

interface Plugin { id: string; name: string; ui: { remote_entry: string; exposed: string } }

const pause = (ms: number) => new Promise((resolve) => setTimeout(resolve, ms));

@Component({
  selector: 'app-root',
  styles: `h1 { color: rgb(7, 8, 9); }`,
  template: `<h1>Shell, Angular {{ version }}</h1><ng-container #slot /><div #elements></div>`,
})
export class App {
  protected readonly version = core.VERSION.full;
  private readonly slot = viewChild.required('slot', { read: ViewContainerRef });
  private readonly elements = viewChild.required<ElementRef<HTMLElement>>('elements');
  private readonly parent = inject(Injector);
  private readonly counter = signal(1);
  private readonly counter$ = new BehaviorSubject(1);
  private readonly injector = Injector.create({
    parent: this.parent,
    providers: [{ provide: SHELL, useValue: { core, counter: this.counter, counter$: this.counter$ } }],
  });

  constructor() {
    afterNextRender(() => void this.run());
  }

  private async run(): Promise<void> {
    const w = window as any;
    const plugins: Plugin[] = await (await fetch(`${w.__SERVER__}/plugins`)).json();
    const results: Record<string, unknown> = {};
    for (const plugin of plugins) {
      const start = performance.now();
      try {
        const url = `${w.__SERVER__}/plugins/${plugin.id}/${plugin.ui.remote_entry}`;
        results[plugin.id] = plugin.ui.exposed.startsWith('./')
          ? await this.angular(url, plugin.ui.exposed)
          : await this.element(url, plugin.ui.exposed);
      } catch (error) {
        results[plugin.id] = { error: String(error) };
      }
      (results[plugin.id] as any).ms = Math.round(performance.now() - start);
    }
    w.report({
      origin: location.origin, agent: navigator.userAgent, angular: core.VERSION.full, results,
      shellStyled: getComputedStyle(document.querySelector('h1')!).color === 'rgb(7, 8, 9)',
    });
  }

  private async angular(remoteEntry: string, exposedModule: string): Promise<object> {
    const attempt = async (create: () => Promise<any>) => {
      try {
        return await this.check(await create());
      } catch (error) {
        return { error: String(error).slice(0, 300) };
      }
    };
    return {
      // The shell creates the plugin's component itself.
      component: await attempt(async () => {
        const module = await loadRemoteModule({ remoteEntry, exposedModule });
        return this.slot().createComponent<any>(module.Panel, { injector: this.injector });
      }),
      // The plugin starts its own small Angular app in an element of the shell.
      mount: await attempt(async () => {
        const { mount } = await loadRemoteModule({ remoteEntry, exposedModule: './mount' });
        const host = document.createElement('div');
        this.elements().nativeElement.append(host);
        return mount(host, { core, counter: this.counter, counter$: this.counter$ });
      }),
    };
  }

  private async check(ref: any): Promise<object> {
    const host: HTMLElement = ref.location.nativeElement;
    await pause(50);
    const text = (selector: string) => host.querySelector(selector)?.textContent?.trim();
    this.counter.update((n) => n + 1);
    this.counter$.next(this.counter());
    host.querySelector<HTMLButtonElement>('.add')!.click();
    host.querySelector<HTMLButtonElement>('.lazy')!.click();
    const input = host.querySelector('input')!;
    input.value = 'typed';
    input.dispatchEvent(new Event('input'));
    await pause(200);
    return {
      ...ref.instance.info,
      signals: text('.doubled') === String(this.counter() * 2),
      streams: text('.stream') === String(this.counter()),
      events: text('.add') === 'clicked 1',
      forms: text('.echo') === 'typed',
      lazyChunk: text('.lazy') === 'lazy: loaded',
      styled: getComputedStyle(host.querySelector('.title')!).color === 'rgb(1, 2, 3)',
    };
  }

  private async element(url: string, tag: string): Promise<object> {
    await import(/* @vite-ignore */ url);
    const element = document.createElement(tag);
    this.elements().nativeElement.append(element);
    const p = element.shadowRoot?.querySelector('p');
    return { rendered: p?.textContent === 'Plain web component', styled: !!p && getComputedStyle(p).color === 'rgb(4, 5, 6)' };
  }
}
