# Pulse

Repeat a click or keystroke on Windows. Stay in one spot or draw a path across your desktop.

[![Download Pulse.exe for Windows x64](docs/download.svg)](https://github.com/belws/Pulse/releases/download/v0.3.0-alpha/Pulse.exe)

**v0.3.0-alpha** · Windows x64 · [Release notes](https://github.com/belws/Pulse/releases/tag/v0.3.0-alpha)

![Pulse in Advanced mode with three positions and twelve clicks per loop](docs/advanced.png)

## First run

Put `Pulse.exe` in a folder you can write to and open it. Pulse saves your keys and positions in `settings.json` beside the app. No installer or Python needed.

Click **Repeat input** and press the key or mouse button you want to repeat. Set the interval in milliseconds. Try **3 repeats** first, switch to the window you want to use, then press **F8**. **F9** stops playback. Set repeats to **0** to keep going until you stop.

<details>
<summary>Simple mode</summary>

![Simple mode with the default start and stop keys](docs/simple.png)

</details>

## Make a path

1. Switch to **Advanced**. Hover over each spot and press **F6** to add it.
2. Select a row, set **Presses**, and click **Apply**. Use the arrows to change the order.
3. Click **Show targets** to drag the numbered crosshairs into place. Right-click a marker to hide them all.
4. Set **Loops** to **1** for a test run. Press **F8** to start.

**Glide** controls travel time. **After arrival** adds a pause before the first press at each spot. Pulse sends nothing while the pointer moves. In the screenshot, one loop sends 4 clicks, then 2, then 6.

Positions use screen coordinates. If you move a window, check the targets again. The counter tracks presses sent by Pulse. Some apps ignore simulated input.

## Run from source

Use 64-bit Python on Windows with Tkinter. Tested on Python 3.15.

```powershell
python pulse.py
```

The loop test uses simulated inputs. To run it and build a portable executable in `dist`:

```powershell
python pulse.py --test
python -m pip install pyinstaller==6.22.3
.\build.ps1
```

## Code signing policy

The current alpha is unsigned. We plan to use [SignPath.io](https://about.signpath.io/) with a certificate from the [SignPath Foundation](https://signpath.org/), subject to approval.

[belws](https://github.com/belws) maintains Pulse, reviews contributions and approves signing requests. Release builds submitted for signing must come from the matching Git tag through GitHub Actions.

Pulse runs offline. It stores settings locally and sends no data over the network. To uninstall, close Pulse and delete the executable, its settings file and any shortcuts you created.
