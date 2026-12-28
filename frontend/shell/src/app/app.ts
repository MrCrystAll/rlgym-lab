import { ChangeDetectionStrategy, Component } from '@angular/core';
import { SDK_VERSION } from '@rlgym-lab/sdk';

@Component({
  selector: 'app-root',
  templateUrl: './app.html',
  styleUrl: './app.css',
  changeDetection: ChangeDetectionStrategy.OnPush,
})
export class App {
  protected readonly sdkVersion = SDK_VERSION;
}
