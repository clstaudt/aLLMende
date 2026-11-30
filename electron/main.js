'use strict';

// aLLMende desktop shell: tray icon, popover window, and the Python node core
// running as a child process. The renderer never talks to the core directly;
// it goes through IPC, so the control token stays in this process.

const {
  app, BrowserWindow, Tray, Menu, nativeImage, nativeTheme, ipcMain, clipboard, screen, powerMonitor,
} = require('electron');
const path = require('node:path');
const fs = require('node:fs');
const crypto = require('node:crypto');
const readline = require('node:readline');
const { spawn, spawnSync } = require('node:child_process');

const IS_MAC = process.platform === 'darwin';
const IS_WIN = process.platform === 'win32';
const IS_LINUX = process.platform === 'linux';

const ROOT = path.join(__dirname, '..');
const TOKEN = crypto.randomBytes(24).toString('hex');
const POLL_MS = 2000;
const POPOVER = { width: 380, height: 620 };

// Developer option: --snapshot=<file.png> [--view=main|settings] [--tab=pool|models|fair]
// [--theme=light|dark] renders the popover once, saves a screenshot and quits.
const argValue = (name) => {
  const hit = process.argv.find((a) => a.startsWith(`--${name}=`));
  return hit ? hit.slice(name.length + 3) : null;
};
const SNAPSHOT = argValue('snapshot');
const SHOW_ON_START = process.argv.includes('--show'); // open the popover once at launch
const SELF_TEST = process.argv.includes('--self-test'); // check the tray behaviour, then quit

let tray = null;
let popover = null;
let core = null; // { proc, port }
let lastState = null;
let lastHide = 0;
let menuSignature = '';
let quitting = false;

if (SNAPSHOT || SELF_TEST) {
  // Developer runs get a profile of their own, so they work while the app is open.
  app.setPath('userData', path.join(app.getPath('temp'), 'allmende-dev'));
}

if (!app.requestSingleInstanceLock()) {
  console.log('aLLMende is already running; its popover opens instead.');
  app.quit();
}

// --- node core -------------------------------------------------------------

let python; // found once: { cmd, args } or null

// In development the core runs from source, so it needs a Python 3.9+. On Windows the
// "python" on PATH can be the Microsoft Store placeholder; the py launcher comes first.
function findPython() {
  const candidates = process.env.ALLMENDE_PYTHON ? [[process.env.ALLMENDE_PYTHON]]
    : IS_WIN ? [['py', '-3'], ['python'], ['python3']]
      : [['python3'], ['python']];
  for (const [cmd, ...args] of candidates) {
    const probe = spawnSync(cmd, [...args, '-c', 'import sys; sys.exit(sys.version_info < (3, 9))'],
      { windowsHide: true, timeout: 10000 });
    if (probe.status === 0) return { cmd, args };
  }
  return null;
}

function coreCommand() {
  if (app.isPackaged) {
    const exe = IS_WIN ? 'allmende-node.exe' : 'allmende-node';
    return { cmd: path.join(process.resourcesPath, 'core', exe), args: [] };
  }
  if (python === undefined) python = findPython();
  if (!python) return null;
  return { cmd: python.cmd, args: [...python.args, path.join(ROOT, 'core', 'allmende_node.py')] };
}

let coreError = null;

function startCore() {
  if (core) return;
  const command = coreCommand();
  if (!command) {
    coreError = 'Python 3.9 or newer is needed.';
    console.error(`[core] ${coreError}`);
    publish();
    return;
  }
  coreError = null;
  const { cmd, args } = command;
  const proc = spawn(cmd, [...args, '--data-dir', app.getPath('userData'), '--exit-on-stdin-close'], {
    env: {
      ...process.env,
      ALLMENDE_TOKEN: TOKEN,
      PYTHONUNBUFFERED: '1',
      PYTHONIOENCODING: 'utf-8',
      // Screenshots show a made-up machine, not the one they were taken on.
      ...(SNAPSHOT && !process.env.ALLMENDE_MACHINE ? { ALLMENDE_MACHINE: 'MacBook Pro|Apple M4 Pro · 48 GB' } : {}),
    },
    stdio: ['pipe', 'pipe', 'pipe'],
    windowsHide: true,
  });
  core = { proc, port: null };

  readline.createInterface({ input: proc.stdout }).on('line', (line) => {
    let msg = null;
    try { msg = JSON.parse(line); } catch { /* not a status line */ }
    if (msg && msg.event === 'ready' && core && core.proc === proc) {
      core.port = msg.port;
      refresh();
    } else {
      console.log(`[core] ${line}`);
    }
  });
  proc.stderr.on('data', (data) => process.stderr.write(`[core] ${data}`));

  const gone = (why) => {
    if (core && core.proc === proc) core = null;
    if (quitting) return;
    console.error(`[core] ${why}`);
    lastState = null;
    publish();
  };
  proc.on('error', (err) => gone(`could not start: ${err.message}`));
  proc.on('exit', (code, signal) => gone(`exited (${signal || code})`));
}

function stopCore() {
  if (!core) return;
  core.proc.stdin.end(); // the core exits when its stdin closes
  core.proc.kill();
  core = null;
}

async function coreRequest(method, route, body) {
  if (!core || !core.port) throw new Error('node core is not running');
  const res = await fetch(`http://127.0.0.1:${core.port}${route}`, {
    method,
    headers: { 'Content-Type': 'application/json', 'X-Allmende-Token': TOKEN },
    body: body === undefined ? undefined : JSON.stringify(body),
  });
  if (!res.ok) throw new Error(`${route}: ${res.status} ${await res.text()}`);
  return res.json();
}

// Send what the operating system knows (idle time, battery) to the core,
// then fetch the state the core derives from it.
async function refresh() {
  if (quitting) return;
  if (!core || !core.port) return publish();
  try {
    await coreRequest('POST', '/api/signals', {
      idle_seconds: powerMonitor.getSystemIdleTime(),
      on_battery: SNAPSHOT ? false : powerMonitor.isOnBatteryPower(), // screenshots: always on power
    });
    lastState = await coreRequest('GET', '/api/state');
  } catch (err) {
    console.error(err.message);
    lastState = null;
  }
  publish();
}

async function applyCore(method, route, body) {
  lastState = await coreRequest(method, route, body);
  publish();
  return payload();
}

// --- tray --------------------------------------------------------------------

// Tray icon: the parrot's strength says whether the pool can serve you, the perch
// whether your machine is shared (solid), held back (faint) or paused (none).
function trayKey() {
  if (!lastState) return 'offline';
  const pool = lastState.pool.inference.available ? 'available' : 'unavailable';
  return `${pool}-${lastState.sharing.state}`;
}

function poolLine() {
  if (!lastState) return 'Pool unknown';
  const { available, machines } = lastState.pool.inference;
  return available ? `${machines} available` : 'None available';
}

function statusLine() {
  if (!lastState) return core ? 'Starting…' : 'Not running';
  return lastState.sharing.reason;
}

function trayImage(key) {
  // Monochrome, like any menu bar item. macOS tints template images ("…Template.png")
  // itself. Windows: white on a dark taskbar, black on a light one. Linux: white, as
  // panels there are mostly dark (the GNOME top bar always is).
  // createFromPath also picks up the @2x file next to it.
  const darkBar = IS_LINUX
    || (nativeTheme.shouldUseDarkColorsForSystemIntegratedUI ?? nativeTheme.shouldUseDarkColors);
  const file = IS_MAC || !darkBar ? `${key}Template.png` : `${key}Light.png`;
  return nativeImage.createFromPath(path.join(ROOT, 'assets', 'tray', file));
}

function buildMenu() {
  const s = lastState;
  const loginItem = app.isPackaged && !IS_LINUX;
  return Menu.buildFromTemplate([
    { label: s ? s.pool.name : 'aLLMende', enabled: false },
    { label: poolLine(), enabled: false },
    { label: statusLine(), enabled: false },
    { type: 'separator' },
    {
      label: 'Share',
      type: 'checkbox',
      checked: !!(s && s.sharing.enabled),
      enabled: !!s,
      click: (item) => applyCore('POST', '/api/sharing', { enabled: item.checked }).catch(console.error),
    },
    { label: 'Open aLLMende', click: showPopover },
    { type: 'separator' },
    {
      label: 'Copy endpoint',
      enabled: !!s,
      click: () => clipboard.writeText(s.endpoint.base_url),
    },
    { label: 'Copy invite', enabled: !!s, click: () => createInvite().catch(console.error) },
    { type: 'separator' },
    ...(core ? [] : [{ label: 'Restart', click: startCore }]),
    ...(loginItem ? [{
      label: 'Start at login',
      type: 'checkbox',
      checked: app.getLoginItemSettings().openAtLogin,
      click: (item) => app.setLoginItemSettings({ openAtLogin: item.checked }),
    }] : []),
    { label: 'Quit aLLMende', accelerator: IS_MAC ? 'Command+Q' : undefined, click: () => app.quit() },
  ]);
}

function updateTray() {
  if (!tray || tray.isDestroyed()) return;
  const key = trayKey();
  const signature = JSON.stringify([key, poolLine(), statusLine(), lastState && lastState.sharing.enabled, !!core]);
  if (signature === menuSignature) return;
  menuSignature = signature;
  tray.setImage(trayImage(key));
  tray.setToolTip(`aLLMende · ${poolLine()} · ${statusLine()}`);
  // Linux tray icons only show a menu; it has to be set again after each change.
  if (IS_LINUX) tray.setContextMenu(buildMenu());
}

function createTray() {
  tray = new Tray(trayImage('offline'));
  tray.setToolTip('aLLMende');
  if (IS_LINUX) {
    tray.setContextMenu(buildMenu());
  } else {
    tray.on('click', togglePopover);
    tray.on('right-click', () => tray.popUpContextMenu(buildMenu()));
  }
}

// --- popover -------------------------------------------------------------------

function createPopover() {
  popover = new BrowserWindow({
    ...POPOVER,
    show: false,
    frame: IS_LINUX, // Linux gets an ordinary window: tray positions are unknown there
    resizable: false,
    movable: IS_LINUX,
    minimizable: false,
    maximizable: false,
    fullscreenable: false,
    skipTaskbar: !IS_LINUX,
    alwaysOnTop: !IS_LINUX,
    title: 'aLLMende',
    ...(IS_MAC ? {} : { icon: path.join(ROOT, 'assets', 'app-icon.png') }), // taskbar and window switcher
    useContentSize: true,
    backgroundColor: IS_MAC ? '#00000000' : nativeTheme.shouldUseDarkColors ? '#1c1c1e' : '#f5f5f4',
    ...(IS_MAC ? { vibrancy: 'popover', visualEffectState: 'active', transparent: true } : {}),
    webPreferences: {
      preload: path.join(__dirname, 'preload.js'),
      contextIsolation: true,
      sandbox: true,
      nodeIntegration: false,
    },
  });
  if (IS_MAC) popover.setVisibleOnAllWorkspaces(true, { visibleOnFullScreen: true });
  else popover.removeMenu(); // no menu bar in the Windows and Linux window
  popover.loadFile(path.join(ROOT, 'ui', 'index.html'));

  popover.on('blur', () => {
    if (IS_LINUX || SNAPSHOT || popover.webContents.isDevToolsOpened()) return;
    popover.hide();
    lastHide = Date.now();
  });
  popover.on('close', (event) => {
    if (!quitting) {
      event.preventDefault();
      popover.hide();
    }
  });
  // Block navigation away from the bundled page.
  popover.webContents.on('will-navigate', (event) => event.preventDefault());
  popover.webContents.setWindowOpenHandler(() => ({ action: 'deny' }));
}

function positionPopover() {
  const trayBounds = tray ? tray.getBounds() : { x: 0, y: 0, width: 0, height: 0 };
  const { width, height } = popover.getBounds();
  if (!trayBounds.width) {
    popover.center();
    return;
  }
  const anchor = { x: trayBounds.x + trayBounds.width / 2, y: trayBounds.y + trayBounds.height / 2 };
  const area = screen.getDisplayNearestPoint(anchor).workArea;
  const gap = 4;
  let x = Math.round(anchor.x - width / 2);
  // Menu bar at the top (macOS) → open below; taskbar at the bottom (Windows) → open above.
  let y = anchor.y < area.y + area.height / 2
    ? trayBounds.y + trayBounds.height + gap
    : trayBounds.y - height - gap;
  x = Math.max(area.x + gap, Math.min(x, area.x + area.width - width - gap));
  y = Math.max(area.y + gap, Math.min(y, area.y + area.height - height - gap));
  popover.setPosition(x, Math.round(y), false);
}

function showPopover() {
  if (!popover) return;
  positionPopover();
  popover.show();
  // A menu bar app has no Dock icon and is not activated by a tray click; without
  // focus the popover would never get the blur that folds it back into the icon.
  if (IS_MAC) app.focus({ steal: true });
  popover.focus();
  refresh();
}

function togglePopover() {
  if (popover.isVisible()) {
    popover.hide();
  } else if (Date.now() - lastHide > 250) {
    // A click on the tray icon blurs the open popover first; don't reopen it at once.
    showPopover();
  }
}

// --- state to the renderer -------------------------------------------------------

function payload() {
  return {
    state: lastState,
    app: {
      version: app.getVersion(),
      coreRunning: !!core,
      coreError,
      packaged: app.isPackaged,
      loginItemSupported: app.isPackaged && !IS_LINUX,
      openAtLogin: app.isPackaged && !IS_LINUX ? app.getLoginItemSettings().openAtLogin : false,
    },
  };
}

function publish() {
  if (quitting) return;
  updateTray();
  if (popover && !popover.isDestroyed() && popover.isVisible()) {
    popover.webContents.send('allmende:state', payload());
  }
}

async function createInvite() {
  const invite = await coreRequest('POST', '/api/invite');
  clipboard.writeText(invite.link);
  refresh();
  return invite;
}

// --- IPC -----------------------------------------------------------------------

function registerIpc() {
  ipcMain.handle('allmende:get-state', () => payload());
  ipcMain.handle('allmende:set-sharing', (_e, enabled) =>
    applyCore('POST', '/api/sharing', { enabled: !!enabled }));
  ipcMain.handle('allmende:update-settings', (_e, patch) =>
    applyCore('PUT', '/api/settings', patch && typeof patch === 'object' ? patch : {}));
  ipcMain.handle('allmende:create-invite', () => createInvite());
  ipcMain.handle('allmende:copy', (_e, text) => clipboard.writeText(String(text)));
  ipcMain.handle('allmende:set-login-item', (_e, on) => {
    if (app.isPackaged && !IS_LINUX) app.setLoginItemSettings({ openAtLogin: !!on });
    return payload();
  });
  ipcMain.handle('allmende:restart-core', () => {
    stopCore();
    startCore();
  });
  ipcMain.handle('allmende:hide', () => { if (!IS_LINUX) popover.hide(); });
  ipcMain.handle('allmende:quit', () => app.quit());
}

// --- snapshot (developer option) -------------------------------------------------

async function takeSnapshot() {
  const view = argValue('view') || 'main';
  const tab = argValue('tab') || 'pool';
  const started = Date.now();
  while (!lastState && Date.now() - started < 10000) {
    await new Promise((r) => setTimeout(r, 200));
  }
  showPopover();
  popover.webContents.send('allmende:show-view', { view, tab });
  await new Promise((r) => setTimeout(r, 1200));
  const image = await popover.webContents.capturePage();
  fs.writeFileSync(path.resolve(SNAPSHOT), image.toPNG());
  console.log(`snapshot written to ${SNAPSHOT}`);
  app.quit();
}

// --- self-test (developer option) ------------------------------------------------
// Drives the popover the way a person would and checks that it folds into the
// tray icon and comes back. Events are emitted in-process; the OS is not clicked.

async function selfTest() {
  const wait = (ms) => new Promise((r) => setTimeout(r, ms));
  const until = async (condition, ms = 3000) => { // poll instead of guessing how long things take
    const end = Date.now() + ms;
    while (!condition() && Date.now() < end) await wait(50);
    return condition();
  };
  const results = [];
  const check = (name, ok, detail) => {
    results.push(ok);
    console.log(`${ok ? 'PASS' : 'FAIL'}  ${name}${detail ? `  (${detail})` : ''}`);
  };
  const shown = () => popover.isVisible();
  const hidden = () => !popover.isVisible();

  if (popover.webContents.isLoading()) await new Promise((r) => popover.webContents.once('did-finish-load', r));
  check('node core answers', await until(() => !!lastState, 15000));
  check('tray icon shows the pool and sharing state', trayKey() !== 'offline', trayKey());

  showPopover();
  check('popover opens', await until(shown));
  const t = tray.getBounds();
  const w = popover.getBounds();
  if (t.width) {
    const centred = Math.abs(w.x + w.width / 2 - (t.x + t.width / 2)) < w.width / 2;
    check('popover sits at the tray icon', centred, `icon at ${t.x},${t.y} · popover at ${w.x},${w.y}`);
  }

  if (IS_LINUX) {
    // Linux: an ordinary window, opened again from the tray menu.
    popover.emit('blur');
    await wait(300);
    check('click elsewhere leaves the Linux window open', shown());
    popover.close();
    check('closing the window folds it into the tray', await until(hidden));
    buildMenu().items.find((item) => item.label === 'Open aLLMende').click();
    check('"Open aLLMende" in the tray menu brings it back', await until(shown));
  } else {
    popover.emit('blur'); // a click anywhere else
    check('click elsewhere folds it into the tray icon', await until(hidden));

    await wait(300); // past the guard that ignores a click right after a blur
    tray.emit('click'); // a click on the parrot
    check('click on the tray icon brings it back', await until(shown));

    popover.emit('blur'); // clicking the parrot while open: blur first, then the click
    tray.emit('click');
    await wait(500); // it must stay folded, not bounce back
    check('click on the tray icon while open folds it', hidden());

    await wait(300);
    tray.emit('click');
    await until(shown);
    popover.focus();
    popover.webContents.sendInputEvent({ type: 'keyDown', keyCode: 'Escape' });
    popover.webContents.sendInputEvent({ type: 'keyUp', keyCode: 'Escape' });
    check('Esc folds it', await until(hidden));
  }

  showPopover();
  await until(shown);
  popover.close(); // Cmd+W, or the close button of the Linux window
  check('closing the window keeps the app in the tray',
    (await until(hidden)) && !popover.isDestroyed() && !tray.isDestroyed());

  const passed = results.every(Boolean);
  console.log(passed ? `all ${results.length} checks passed` : 'some checks failed');
  quitting = true;
  stopCore();
  app.exit(passed ? 0 : 1);
}

// --- app lifecycle ---------------------------------------------------------------

app.on('second-instance', () => showPopover());

app.whenReady().then(() => {
  if (IS_WIN) app.setAppUserModelId('org.allmende.demo');
  if (SNAPSHOT && argValue('theme')) nativeTheme.themeSource = argValue('theme');
  if (IS_MAC && app.dock) app.dock.hide(); // a menu bar app: no Dock icon
  registerIpc();
  createTray();
  createPopover();
  startCore();
  setInterval(refresh, POLL_MS);
  powerMonitor.on('on-battery', refresh);
  powerMonitor.on('on-ac', refresh);
  nativeTheme.on('updated', () => {
    menuSignature = ''; // redraw the tray icon for the new taskbar colour
    updateTray();
  });
  if (SNAPSHOT) takeSnapshot();
  else if (SELF_TEST) selfTest();
  else if (SHOW_ON_START) setTimeout(showPopover, 600); // the tray icon needs a moment to get its place
});

app.on('window-all-closed', () => {
  // Stay in the tray.
});

app.on('before-quit', () => {
  quitting = true;
  stopCore();
});
