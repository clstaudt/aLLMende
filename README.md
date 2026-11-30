![aLLMende](docs/banner.jpg)

This is a first UI/UX demo of the aLLMende desktop app. It shows how the app looks and behaves; everything behind the interface is simulated.

More information on the project is coming soon.

## Run the demo

The demo runs on macOS, Windows and Linux. You need [just](https://just.systems), [Node.js](https://nodejs.org) 20 or newer, and Python 3.9 or newer.

| System | Install the requirements |
| --- | --- |
| macOS | `brew install just node python` |
| Windows | `winget install Casey.Just OpenJS.NodeJS.LTS Python.Python.3.12` |
| Linux | just and Python 3 from your package manager (`sudo apt install just python3`), Node.js from [nodejs.org](https://nodejs.org) if your distribution's is older than 20 |

Then, in this folder (on Windows in PowerShell):

```sh
just start
```

The first run installs the dependencies, which takes a minute.

An icon appears in the menu bar (macOS) or the system tray (Windows, Linux) and the app's window opens.

- **macOS and Windows:** the window sits at the icon. Click anywhere else or press Esc, and it folds back into the icon. Click the icon to open it again, or right-click it for the menu.
- **Linux:** the window is an ordinary window; close it and the app stays in the tray. The tray icon opens a menu, with "Open aLLMende" to bring the window back. On GNOME, tray icons need the AppIndicator extension, which Ubuntu includes; on other GNOME systems, install "AppIndicator and KStatusNotifierItem Support".

Quit from the window or the menu.

## Other commands

```sh
just              # list all commands
just test-tray    # check automatically that the window folds into the icon and comes back
just dist         # build an installer for this system into dist/ (also needs uv)
```

`just dist` builds for the system it runs on. The GitHub workflow in `.github/workflows/build.yml` builds the installers for all three systems.

## License

[GPL-3.0-or-later](LICENSE)
