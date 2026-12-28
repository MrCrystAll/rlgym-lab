import * as core from '@angular/core';
import { Component, computed, DestroyRef, inject, signal } from '@angular/core';
import { FormsModule } from '@angular/forms';
import { SHELL } from '@spike/sdk';

@Component({
  selector: 'dummy-panel',
  imports: [FormsModule],
  styles: `.title { color: rgb(1, 2, 3); }`,
  template: `
    <h3 class="title">Angular {{ version }}</h3>
    @if (shell) { <p>Shell counter, doubled: <b class="doubled">{{ doubled() }}</b>, stream: <b class="stream">{{ stream() }}</b></p> }
    <input [(ngModel)]="text" /> <span class="echo">{{ text() }}</span>
    <button class="add" (click)="clicks.set(clicks() + 1)">clicked {{ clicks() }}</button>
    <button class="lazy" (click)="load()">lazy: {{ lazy() }}</button>
  `,
})
export class Panel {
  protected readonly version = core.VERSION.full;
  protected readonly shell = inject(SHELL, { optional: true });
  protected readonly doubled = computed(() => (this.shell?.counter() ?? NaN) * 2);
  protected readonly stream = signal(NaN);
  protected readonly text = signal('');
  protected readonly clicks = signal(0);
  protected readonly lazy = signal('no');

  /** Read by the shell's checks. */
  readonly info = {
    version: core.VERSION.full,
    sameAngular: this.shell?.core.Component === core.Component,
    injected: this.shell !== null,
  };

  constructor() {
    const subscription = this.shell?.counter$.subscribe((n) => this.stream.set(n));
    inject(DestroyRef).onDestroy(() => subscription?.unsubscribe());
  }

  protected async load(): Promise<void> {
    this.lazy.set((await import('./lazy')).message);
  }
}
