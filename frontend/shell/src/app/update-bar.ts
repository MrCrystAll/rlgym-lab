import { ChangeDetectionStrategy, Component, signal } from '@angular/core';
import { invoke, isTauri } from '@tauri-apps/api/core';

/** Offers a newer version of the app, when there is one. */
@Component({
  selector: 'app-update-bar',
  template: `
    @if (version(); as version) {
      <div role="status">
        @if (error(); as error) {
          <span>The update failed, and the app was not changed: {{ error }}</span>
        } @else {
          <span>Version {{ version }} is available.</span>
        }
        <button type="button" [disabled]="installing()" (click)="install()">
          {{ installing() ? 'Updating…' : error() ? 'Try again' : 'Update and restart' }}
        </button>
      </div>
    }
  `,
  styles: `
    div {
      display: flex;
      align-items: center;
      gap: 12px;
      padding: 8px 24px;
      border-bottom: 1px solid;
    }
  `,
  changeDetection: ChangeDetectionStrategy.OnPush,
})
export class UpdateBar {
  protected readonly version = signal<string | null>(null);
  protected readonly installing = signal(false);
  protected readonly error = signal<string | null>(null);

  constructor() {
    // Not in a plain browser, as with `pnpm dev:ui`.
    if (isTauri()) void this.check();
  }

  private async check(): Promise<void> {
    try {
      this.version.set(await invoke<string | null>('check_update'));
    } catch (error) {
      // Being offline is normal, so this is not shown.
      console.warn('Could not check for updates:', error);
    }
  }

  protected async install(): Promise<void> {
    this.installing.set(true);
    this.error.set(null);
    try {
      await invoke('install_update'); // the app restarts, so this only returns on failure
    } catch (error) {
      this.error.set(String(error));
      this.installing.set(false);
    }
  }
}
