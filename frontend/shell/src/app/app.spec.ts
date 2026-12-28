import { TestBed } from '@angular/core/testing';
import { SDK_VERSION } from '@rlgym-lab/sdk';
import { App } from './app';

describe('App', () => {
  it('shows the SDK version', async () => {
    const fixture = TestBed.createComponent(App);
    await fixture.whenStable();
    expect(fixture.nativeElement.textContent).toContain(SDK_VERSION);
  });
});
