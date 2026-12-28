import { InjectionToken, Signal } from '@angular/core';
import { Observable } from 'rxjs';

export interface Shell {
  /** The shell's own copy of the Angular core module. */
  core: typeof import('@angular/core');
  counter: Signal<number>;
  /** The same value as a stream. */
  counter$: Observable<number>;
}
export declare const SHELL: InjectionToken<Shell>;
