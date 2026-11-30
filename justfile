# aLLMende prototype: runs on macOS, Windows and Linux

# Windows has no sh; run the recipes in PowerShell there.
set windows-shell := ["powershell.exe", "-NoLogo", "-NoProfile", "-Command"]

# Ubuntu 23.10 and later block Electron's sandbox for apps run from node_modules.
electron_flags := if os() == "linux" { "--no-sandbox" } else { "" }

# List the recipes
default:
    @just --list

# Start the app; its window opens once, click elsewhere or press Esc to fold it into the tray icon
start: _deps
    npx electron . --show {{electron_flags}}

# Start the app quietly: only the icon appears in the menu bar or tray
start-quiet: _deps
    npx electron . {{electron_flags}}

# Check that the window folds into the tray icon and comes back, then quit
test-tray: _deps
    npx electron . --self-test {{electron_flags}}

# Build the installer for this platform into dist/
dist: _deps
    npm run dist

# Redraw the icons from the vector parrot in assets/parrot.svg
icons:
    uv run --with pillow python scripts/make_icons.py

# Trace the parrot artwork into assets/parrot.svg, then redraw the icons
trace-parrot:
    uv run --with pillow --with numpy --with scipy --with potracer python scripts/trace_parrot.py
    just icons

# Retake the README screenshots in docs/
screenshots: _deps
    uv run --with pillow python scripts/make_screenshots.py

_deps:
    npm install --no-audit --no-fund --loglevel=error
