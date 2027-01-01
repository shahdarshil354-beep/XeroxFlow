const { app, BrowserWindow, Tray, Menu, nativeImage, dialog } = require('electron');
const { spawn } = require('child_process');
const path = require('path');
const http = require('http');

const BACKEND_PORT = process.env.XEROXFLOW_PORT || '8765';
const BACKEND_URL = `http://127.0.0.1:${BACKEND_PORT}`;
const PROJECT_ROOT = path.resolve(__dirname, '..');

let mainWindow = null;
let tray = null;
let backendProc = null;
let isQuitting = false;

function waitForBackend(timeoutMs = 20000) {
  const started = Date.now();
  return new Promise((resolve, reject) => {
    const check = () => {
      http
        .get(`${BACKEND_URL}/api/health`, (res) => {
          res.resume();
          if (res.statusCode === 200) return resolve();
          retry();
        })
        .on('error', retry);
    };
    const retry = () => {
      if (Date.now() - started > timeoutMs) {
        return reject(new Error('Backend did not respond in time.'));
      }
      setTimeout(check, 400);
    };
    check();
  });
}

function startBackend() {
  const pyCmd = process.platform === 'win32' ? 'python' : 'python3';
  backendProc = spawn(
    pyCmd,
    ['-m', 'uvicorn', 'app.main:app', '--host', '127.0.0.1', '--port', BACKEND_PORT],
    {
      cwd: path.join(PROJECT_ROOT, 'backend'),
      windowsHide: true,
      stdio: 'pipe',
    }
  );
  backendProc.stdout?.on('data', (d) => process.stdout.write(`[backend] ${d}`));
  backendProc.stderr?.on('data', (d) => process.stderr.write(`[backend] ${d}`));
}

function createWindow() {
  mainWindow = new BrowserWindow({
    width: 1360,
    height: 860,
    minWidth: 1024,
    minHeight: 680,
    title: 'XeroxFlow — Smart WhatsApp-to-Print Automation',
    autoHideMenuBar: true,
    webPreferences: {
      preload: path.join(__dirname, 'preload.js'),
      contextIsolation: true,
      nodeIntegration: false,
    },
  });

  mainWindow.loadURL(BACKEND_URL);

  // Minimize to system tray so XeroxFlow keeps monitoring WhatsApp in background
  mainWindow.on('close', (event) => {
    if (!isQuitting) {
      event.preventDefault();
      mainWindow.hide();
    }
  });
}

function createTray() {
  // Simple 16x16 blue square PNG data URL icon (works without external .ico file)
  const icon = nativeImage.createFromDataURL(
    'data:image/png;base64,iVBORw0KGgoAAAANSUhEUgAAABAAAAAQCAYAAAAf8/9hAAAAKElEQVR42mP8z8BQz0BAwMDAwMDDwMDAwMjIyMgI18DAwMDAwEBKAQBRgQX8M4s2/QAAAABJRU5ErkJggg=='
  );
  tray = new Tray(icon);
  tray.setToolTip('XeroxFlow — Running in background');
  const contextMenu = Menu.buildFromTemplate([
    { label: 'Open XeroxFlow Dashboard', click: () => mainWindow?.show() },
    { type: 'separator' },
    {
      label: 'Quit XeroxFlow Completely',
      click: () => {
        isQuitting = true;
        app.quit();
      },
    },
  ]);
  tray.setContextMenu(contextMenu);
  tray.on('double-click', () => mainWindow?.show());
}

app.whenReady().then(async () => {
  startBackend();
  try {
    await waitForBackend();
  } catch (err) {
    dialog.showErrorBox('XeroxFlow Startup Error', String(err));
    isQuitting = true;
    app.quit();
    return;
  }
  createWindow();
  createTray();
});

app.on('before-quit', () => {
  isQuitting = true;
  if (backendProc) {
    backendProc.kill();
    backendProc = null;
  }
});

app.on('window-all-closed', () => {
  // Stay resident in system tray on Windows
  if (process.platform === 'darwin') app.quit();
});
