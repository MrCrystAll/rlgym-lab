import { TestBed } from '@angular/core/testing';
import { clearMocks, mockIPC } from '@tauri-apps/api/mocks';
import { UpdateBar } from './update-bar';

describe('UpdateBar', () => {
  /** Shows the bar in an app whose Rust side answers with `answers`. */
  async function show(answers: Record<string, () => unknown>) {
    (globalThis as { isTauri?: boolean }).isTauri = true;
    mockIPC((command) => answers[command]());
    const fixture = TestBed.createComponent(UpdateBar);
    const element: HTMLElement = fixture.nativeElement;
    const settle = async () => {
      await new Promise((done) => setTimeout(done));
      await fixture.whenStable();
    };
    await settle();
    return { element, settle };
  }

  afterEach(() => {
    clearMocks();
    delete (globalThis as { isTauri?: boolean }).isTauri;
  });

  it('shows nothing without a newer version', async () => {
    const { element } = await show({ check_update: () => null });
    expect(element.textContent?.trim()).toBe('');
  });

  it('shows nothing when the check fails', async () => {
    const warn = vi.spyOn(console, 'warn').mockImplementation(() => undefined);
    const { element } = await show({ check_update: () => Promise.reject('offline') });
    expect(element.textContent?.trim()).toBe('');
    expect(warn).toHaveBeenCalled();
    warn.mockRestore();
  });

  it('installs only after a click, and shows why it failed', async () => {
    const install = vi.fn(() => Promise.reject('bad signature'));
    const { element, settle } = await show({
      check_update: () => '0.0.2',
      install_update: install,
    });
    expect(element.textContent).toContain('Version 0.0.2 is available');
    expect(install).not.toHaveBeenCalled();
    element.querySelector('button')?.click();
    await settle();
    expect(install).toHaveBeenCalledOnce();
    expect(element.textContent).toContain('bad signature');
    expect(element.querySelector('button')?.disabled).toBe(false);
  });
});
