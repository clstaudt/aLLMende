<p align="center">
  <img src="docs/banner.webp" alt="aLLMende" width="100%">
</p>

<p align="center">
  <strong>A first look at the aLLMende desktop app.</strong><br>
  More information on the project is coming soon.
</p>

<p align="center">
  <a href="https://github.com/clstaudt/aLLMende/actions/workflows/build.yml"><img src="https://github.com/clstaudt/aLLMende/actions/workflows/build.yml/badge.svg" alt="build"></a>
  <img src="https://img.shields.io/badge/status-UI%2FUX%20demo-8e8e93" alt="status: UI/UX demo">
  <img src="https://img.shields.io/badge/runs%20on-macOS%20%C2%B7%20Windows%20%C2%B7%20Linux-3a3a3c" alt="runs on macOS, Windows and Linux">
  <a href="LICENSE"><img src="https://img.shields.io/badge/license-GPL--3.0--or--later-3a3a3c" alt="license: GPL-3.0-or-later"></a>
</p>

> [!NOTE]
> This is a UI/UX demo. It shows how the app looks and behaves; everything behind the interface is simulated.

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="docs/screenshot-dark.webp">
    <img src="docs/screenshot-light.webp" alt="The aLLMende window" width="428">
  </picture>
</p>

## Quick start

```sh
just start
```

An icon appears in the menu bar or system tray, and the app's window opens beneath it. Click anywhere else and the window folds back into the icon; click the icon to bring it back, or right-click it for the menu. The first start installs the dependencies, which takes a minute.

<details>
<summary><b>Requirements</b>: just, Node.js 20+, Python 3.9+</summary>
<br>

| System | Install |
| --- | --- |
| macOS | `brew install just node python` |
| Windows | `winget install Casey.Just OpenJS.NodeJS.LTS Python.Python.3.12`, then run `just` in PowerShell |
| Linux | `sudo apt install just python3` or your distribution's equivalent; Node.js from [nodejs.org](https://nodejs.org) if your distribution's is older than 20 |

</details>

<details>
<summary><b>On Linux</b></summary>
<br>

The window is an ordinary window there: close it and the app stays in the tray, and "Open aLLMende" in the tray menu brings it back. On GNOME, tray icons need the AppIndicator extension, which Ubuntu includes; elsewhere, install "AppIndicator and KStatusNotifierItem Support".

</details>

## Commands

| Command | What it does |
| --- | --- |
| `just start` | Start the app with its window open |
| `just start-quiet` | Start the app with only the icon showing |
| `just test-tray` | Check that the window folds into the icon and comes back |
| `just dist` | Build an installer for this system into `dist/` (needs [uv](https://docs.astral.sh/uv/)) |
| `just screenshots` | Retake the screenshots in this README |
| `just icons` | Redraw the icons from the vector parrot |

The [build workflow](.github/workflows/build.yml) checks the app and builds installers for macOS, Windows and Linux on every push.

## License

[GPL-3.0-or-later](LICENSE)
