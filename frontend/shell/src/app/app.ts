import { ChangeDetectionStrategy, Component } from '@angular/core';
import { SDK_VERSION } from '@rlgym-lab/sdk';
import { UpdateBar } from './update-bar';

@Component({
  selector: 'app-root',
  imports: [UpdateBar],
  templateUrl: './app.html',
  styleUrl: './app.css',
  changeDetection: ChangeDetectionStrategy.OnPush,
})
export class App {
  protected readonly sdkVersion = SDK_VERSION;
}
