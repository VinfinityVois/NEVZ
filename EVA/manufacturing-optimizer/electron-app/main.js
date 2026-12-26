const { app, BrowserWindow, ipcMain, dialog, Menu } = require('electron');
const path = require('path');
const { spawn, spawnSync } = require('child_process');
const http = require('http');
const fs = require('fs');
const net = require('net');

app.commandLine.appendSwitch('disable-gpu');
app.commandLine.appendSwitch('in-process-gpu');

app.commandLine.appendSwitch('high-dpi-support', '1');
app.commandLine.appendSwitch('force-device-scale-factor', '1'); // опционально: жёстко 100%

const APP_VERSION = '2.0.0';
const UI_QA_MODE = process.env.NEVZ_UI_QA === '1';
Menu.setApplicationMenu(null);   // убирает File Edit View…
const PYTHON_API_URL = 'http://127.0.0.1:8000';
const APP_ICON = path.join(__dirname, 'renderer', 'assets', 'icons', 'app-icon.ico');

let loginWindow = null;
let adminWindow = null;
let workerWindow = null;
let pythonProcess = null;
let brigadierWindow = null;

/** Кэш данных со старта (до открытия админки) */
let bootstrapCache = {
  ready: false,
  loading: false,
  error: null,
  loadedAt: null,
  health: null,
  operations: [],
  brigades: [],
  workers: [],
  brigadeGroups: [],
  aiStatus: null,
};


function broadcastBootstrapProgress(payload) {
  const data = {
    ...payload,
    operations: (bootstrapCache.operations && bootstrapCache.operations.length) || 0,
    brigades: (bootstrapCache.brigades && bootstrapCache.brigades.length) || 0,
    workers: (bootstrapCache.workers && bootstrapCache.workers.length) || 0,
    groups: (bootstrapCache.brigadeGroups && bootstrapCache.brigadeGroups.length) || 0,
    ready: !!bootstrapCache.ready,
    loading: !!bootstrapCache.loading,
  };
  for (const win of BrowserWindow.getAllWindows()) {
    try {
      if (!win.isDestroyed()) win.webContents.send('bootstrap:progress', data);
    } catch (_) {}
  }
}


const gotLock = app.requestSingleInstanceLock();
if (!gotLock) {
  app.quit();
} else {
  app.on('second-instance', () => {
    const win = adminWindow || loginWindow;
    if (win) {
      if (win.isMinimized()) win.restore();
      win.focus();
    }
  });
}

function log(level, ...args) {
    console.log(`[${new Date().toISOString()}] [${level}]`, ...args);
}

function isPortInUse(port) {
    // Probe the same IPv4 loopback address used by Uvicorn and the renderer.
    // Binding an unspecified IPv6/dual-stack address can miss a listener bound
    // specifically to 127.0.0.1 on Windows.
    return new Promise((resolve) => {
        const socket = net.createConnection({ host: '127.0.0.1', port });
        let settled = false;
        const finish = (inUse) => {
            if (settled) return;
            settled = true;
            socket.destroy();
            resolve(inUse);
        };
        socket.setTimeout(900, () => finish(false));
        socket.once('connect', () => finish(true));
        socket.once('error', () => finish(false));
    });
}

async function checkPythonApi() {
    return new Promise((resolve) => {
        const req = http.get(`${PYTHON_API_URL}/health`, { timeout: 2000 }, (res) => {
            resolve(res.statusCode === 200);
        });
        req.on('error', () => resolve(false));
        req.on('timeout', () => { req.destroy(); resolve(false); });
    });
}

async function waitForPythonApi(maxRetries = 30) {
    log('INFO', 'Waiting for Python API...');
    for (let i = 0; i < maxRetries; i++) {
        if (await checkPythonApi()) {
            log('INFO', 'Python API ready');
            return true;
        }
        await new Promise(r => setTimeout(r, 1000));
    }
    return false;
}

async function fetchJson(url, timeoutMs = 15000) {
  const ctrl = new AbortController();
  const t = setTimeout(() => ctrl.abort(), timeoutMs);
  try {
    const res = await fetch(url, { signal: ctrl.signal });
    if (!res.ok) throw new Error(`HTTP ${res.status} ${url}`);
    return await res.json();
  } finally {
    clearTimeout(t);
  }
}

async function bootstrapAppData() {
  if (bootstrapCache.loading) return bootstrapCache;

  bootstrapCache.loading = true;
  bootstrapCache.ready = false;
  bootstrapCache.error = null;
  bootstrapCache.operations = [];
  bootstrapCache.brigades = [];
  bootstrapCache.workers = [];
  bootstrapCache.brigadeGroups = [];
  bootstrapCache.aiStatus = null;

  const asArr = (x) => (Array.isArray(x) ? x : (x?.items || x?.data || []));

  log('INFO', 'Bootstrap: step by step...');
  broadcastBootstrapProgress({ stage: 'start', message: 'Подключение к API…', pct: 5 });
  await stepPause(500);

  try {
    broadcastBootstrapProgress({ stage: 'health', message: 'Проверка сервера…', pct: 10 });
    bootstrapCache.health = await fetchJson(`${PYTHON_API_URL}/health`).catch(() => ({ status: 'unknown' }));
    await stepPause(400);

    broadcastBootstrapProgress({ stage: 'operations', message: 'Загрузка операций…', pct: 20 });
    await stepPause(500);
    bootstrapCache.operations = asArr(
      await fetchJson(`${PYTHON_API_URL}/operations`).catch(() => [])
    );
    broadcastBootstrapProgress({
      stage: 'operations_done',
      message: `Операции: ${bootstrapCache.operations.length}`,
      pct: 40,
    });
    await stepPause(800);

    broadcastBootstrapProgress({ stage: 'brigades', message: 'Загрузка бригад…', pct: 50 });
    await stepPause(500);
    bootstrapCache.brigades = asArr(
      await fetchJson(`${PYTHON_API_URL}/brigades`).catch(() => [])
    );
    broadcastBootstrapProgress({
      stage: 'brigades_done',
      message: `Бригады: ${bootstrapCache.brigades.length}`,
      pct: 65,
    });
    await stepPause(800);

    broadcastBootstrapProgress({ stage: 'workers', message: 'Загрузка сотрудников…', pct: 72 });
    await stepPause(500);
    bootstrapCache.workers = asArr(
      await fetchJson(`${PYTHON_API_URL}/workers`).catch(() => [])
    );
    broadcastBootstrapProgress({
      stage: 'workers_done',
      message: `Сотрудники: ${bootstrapCache.workers.length}`,
      pct: 85,
    });
    await stepPause(700);

    broadcastBootstrapProgress({ stage: 'groups', message: 'Загрузка групп бригад…', pct: 90 });
    await stepPause(400);
    bootstrapCache.brigadeGroups = asArr(
      await fetchJson(`${PYTHON_API_URL}/brigade-groups`).catch(() => [])
    );
    broadcastBootstrapProgress({
      stage: 'groups_done',
      message: `Группы: ${bootstrapCache.brigadeGroups.length}`,
      pct: 95,
    });
    await stepPause(400);

    bootstrapCache.aiStatus = await fetchJson(`${PYTHON_API_URL}/ai/status`).catch(() => null);

    bootstrapCache.ready = true;
    bootstrapCache.loading = false;
    bootstrapCache.loadedAt = new Date().toISOString();

    broadcastBootstrapProgress({
      stage: 'done',
      message: `Загружено: ${bootstrapCache.operations.length} операций, ${bootstrapCache.brigades.length} бригад, ${bootstrapCache.workers.length} сотрудников`,
      pct: 100,
    });

    log(
      'INFO',
      `Bootstrap OK: ops=${bootstrapCache.operations.length} brigades=${bootstrapCache.brigades.length}`
    );
  } catch (e) {
    bootstrapCache.loading = false;
    bootstrapCache.ready = false;
    bootstrapCache.error = e.message || String(e);
    broadcastBootstrapProgress({
      stage: 'error',
      message: 'Ошибка: ' + bootstrapCache.error,
      pct: 100,
    });
    log('ERROR', 'Bootstrap failed:', bootstrapCache.error);
  }
  return bootstrapCache;
}

async function refreshBootstrapPartial(keys) {
  const map = {
    operations: '/operations',
    brigades: '/brigades',
    workers: '/workers',
    brigadeGroups: '/brigade-groups',
    health: '/health',
    aiStatus: '/ai/status',
  };
  const asArr = (x) => (Array.isArray(x) ? x : (x?.items || x?.data || []));
  for (const k of keys || Object.keys(map)) {
    if (!map[k]) continue;
    try {
      const data = await fetchJson(`${PYTHON_API_URL}${map[k]}`);
      if (k === 'operations') bootstrapCache.operations = asArr(data);
      else if (k === 'brigades') bootstrapCache.brigades = asArr(data);
      else if (k === 'workers') bootstrapCache.workers = asArr(data);
      else if (k === 'brigadeGroups') bootstrapCache.brigadeGroups = asArr(data);
      else if (k === 'health') bootstrapCache.health = data;
      else if (k === 'aiStatus') bootstrapCache.aiStatus = data;
    } catch (e) {
      log('WARN', 'refreshBootstrap', k, e.message);
    }
  }
  bootstrapCache.loadedAt = new Date().toISOString();
  bootstrapCache.ready = true;
  return bootstrapCache;
}



function isPackaged() {
  return app.isPackaged;
}

function pythonCandidates() {
  const backendRoot = path.join(__dirname, '..', 'python-backend');
  const appRoot = path.join(__dirname, '..');
  const platformBin = process.platform === 'win32' ? 'Scripts' : 'bin';
  const pythonName = process.platform === 'win32' ? 'python.exe' : 'python';
  return [
    process.env.NEVZ_PYTHON_EXECUTABLE,
    path.join(backendRoot, '.venv311', platformBin, pythonName),
    path.join(backendRoot, '.venv', platformBin, pythonName),
    path.join(backendRoot, '.venv-build', platformBin, pythonName),
    path.join(appRoot, '.venv', platformBin, pythonName)
  ].filter(Boolean);
}

function resolvePythonExecutable() {
  for (const candidate of pythonCandidates()) {
    const resolved = path.resolve(candidate);
    if (!fs.existsSync(resolved)) continue;
    const isVenvPython = /[\\/](Scripts|bin)[\\/]python(\.exe)?$/i.test(resolved);
    const venvRoot = path.dirname(path.dirname(resolved));
    if (isVenvPython && !fs.existsSync(path.join(venvRoot, 'pyvenv.cfg'))) {
      log('WARN', 'Ignoring broken Python environment (pyvenv.cfg missing):', resolved);
      continue;
    }
    return resolved;
  }
  return process.platform === 'win32' ? 'python' : 'python3';
}

function isDemoDataMode() {
  const mode = String(process.env.NEVZ_DATA_MODE || '').trim().toLowerCase();
  return mode === 'demo' || mode === 'test' || process.env.NEVZ_USE_DEMO_DATA === '1';
}

function ensureDemoDatabase() {
  const backendRoot = path.join(__dirname, '..', 'python-backend');
  const demoDb = path.join(backendRoot, 'data', 'demo', 'manufacturing_demo.db');
  const generator = path.join(backendRoot, 'scripts', 'create_demo_database.py');
  if (fs.existsSync(demoDb)) return demoDb;

  if (!fs.existsSync(generator)) {
    const packagedDemo = resourcePath('data', 'demo', 'manufacturing_demo.db');
    if (fs.existsSync(packagedDemo)) return packagedDemo;
    throw new Error('Не найдена демо-БД и генератор тестовых данных. Запустите scripts/create_demo_database.py.');
  }

  const python = resolvePythonExecutable();
  log('INFO', 'Creating isolated synthetic demo database:', demoDb);
  const generated = spawnSync(python, [generator], {
    cwd: backendRoot,
    env: { ...process.env, PYTHONUNBUFFERED: '1', PYTHONIOENCODING: 'utf-8' },
    encoding: 'utf8',
    windowsHide: true,
    timeout: 120000
  });
  if (generated.stdout) log('INFO', generated.stdout.trim());
  if (generated.stderr) log(generated.status === 0 ? 'INFO' : 'ERROR', generated.stderr.trim());
  if (generated.error || generated.status !== 0 || !fs.existsSync(demoDb)) {
    const reason = generated.error ? generated.error.message : (generated.stderr || ('exit ' + generated.status));
    throw new Error('Не удалось создать демо-БД: ' + reason);
  }
  return demoDb;
}

function resourcePath(...parts) {
  return path.join(process.resourcesPath, ...parts);
}

/** Рабочая БД в AppData; при первом запуске копия из installer */
function ensureUserDatabase() {
  const userDir = app.getPath('userData');
  if (!fs.existsSync(userDir)) fs.mkdirSync(userDir, { recursive: true });
  const dest = path.join(userDir, 'manufacturing.db');
  if (!fs.existsSync(dest)) {
    const candidates = [
      resourcePath('data', 'manufacturing.db'),
      path.join(__dirname, '..', 'python-backend', 'manufacturing.db'),
      path.join(__dirname, '..', 'python-backend', 'data', 'manufacturing.db'),
      path.join(__dirname, '..', 'data', 'manufacturing.db'),
    ];
    for (const src of candidates) {
      try {
        if (fs.existsSync(src)) {
          fs.copyFileSync(src, dest);
          console.log('[DB] seeded', src, '->', dest);
          break;
        }
      } catch (e) {
        console.error('[DB]', e);
      }
    }
  }
  return dest;
}


async function startPythonBackend() {
    // A healthy API is authoritative. Check it before probing the port or
    // attempting to spawn another backend process.
    if (await checkPythonApi()) {
        if (UI_QA_MODE) {
            const message = 'Порт 8000 уже обслуживается другим API. Для UI QA требуется отдельный свободный порт.';
            log('ERROR', message);
            dialog.showErrorBox('NEVZ · UI QA', message);
            app.quit();
            return false;
        }
        log('INFO', process.env.NEVZ_EXTERNAL_API === '1'
            ? 'Using externally managed Python API (NEVZ_EXTERNAL_API=1)'
            : 'Python API already healthy, reusing existing backend');
        return true;
    }

    if (process.env.NEVZ_EXTERNAL_API === '1') {
        const message = 'NEVZ_EXTERNAL_API=1, но http://127.0.0.1:8000/health не отвечает. Внешний backend не запущен; второй процесс не будет стартовать.';
        log('ERROR', message);
        dialog.showErrorBox('NEVZ · Backend', message);
        app.quit();
        return false;
    }

    if (await isPortInUse(8000)) {
        const message = 'Порт 127.0.0.1:8000 занят, но NEVZ API не отвечает на /health. Закройте неизвестный процесс или проверьте его журналы.';
        log('ERROR', message);
        dialog.showErrorBox('NEVZ · Backend', message);
        app.quit();
        return false;
    }

    let dbPath;
    if (UI_QA_MODE) {
        const qaDbPath = (process.env.NEVZ_UI_QA_DB_PATH || '').trim();
        if (!qaDbPath || !fs.existsSync(path.resolve(qaDbPath))) {
            const message = 'Для UI QA требуется существующая изолированная БД. Задайте NEVZ_UI_QA_DB_PATH.';
            log('ERROR', message);
            dialog.showErrorBox('NEVZ · UI QA', message);
            app.quit();
            return false;
        }
        dbPath = path.resolve(qaDbPath);
    } else {
        const configuredPath = String(process.env.NEVZ_DB_PATH || '').trim();
        if (configuredPath) {
            dbPath = path.resolve(configuredPath);
            if (!fs.existsSync(dbPath)) {
                const message = 'NEVZ_DB_PATH указывает на отсутствующую БД: ' + dbPath;
                log('ERROR', message);
                dialog.showErrorBox('NEVZ · Database', message);
                app.quit();
                return false;
            }
        } else if (isDemoDataMode()) {
            dbPath = ensureDemoDatabase();
        } else {
            dbPath = ensureUserDatabase();
        }
    }
    const env = {
        ...process.env,
        PYTHONUNBUFFERED: '1',
        PYTHONIOENCODING: 'utf-8',
        NEVZ_DB_PATH: dbPath,
        NEVZ_HOST: '127.0.0.1',
        NEVZ_PORT: '8000',
    };

    if (isPackaged()) {
        const apiExe = resourcePath('nevz-api', 'nevz-api.exe');
        if (!fs.existsSync(apiExe)) {
            log('ERROR', 'nevz-api.exe not found:', apiExe);
            dialog.showErrorBox('MfgOptimizer', 'Не найден сервер API:\n' + apiExe + '\nПереустановите программу.');
            return;
        }
        log('INFO', 'Starting packaged API:', apiExe);
        pythonProcess = spawn(apiExe, [], {
            cwd: path.dirname(apiExe),
            env,
            windowsHide: true,
        });
    } else {
        const pythonCmd = resolvePythonExecutable();
        const apiScript = path.join(__dirname, '..', 'python-backend', 'api.py');
        if (!fs.existsSync(apiScript)) {
            log('ERROR', 'api.py not found:', apiScript);
            return;
        }
        log('INFO', 'Starting Python backend (dev)...');
        pythonProcess = spawn(pythonCmd, [apiScript], {
            cwd: path.join(__dirname, '..', 'python-backend'),
            env,
        });
    }

    if (!pythonProcess) return;

    pythonProcess.on('error', (error) => {
        log('ERROR', 'Could not start Python backend:', error.message);
        pythonProcess = null;
    });
    pythonProcess.stdout.on('data', d => {
        const text = d.toString().trim();
        if (text) console.log('[Python]', text);
    });
    pythonProcess.stderr.on('data', d => {
        const text = d.toString().trim();
        if (text) console.error('[Python Error]', text);
    });
    pythonProcess.on('exit', (code) => {
        log('INFO', 'Python process exited with code ' + code);
        pythonProcess = null;
    });
    return true;
}


// function createAdminWindow() {
//     if (adminWindow) {
//         adminWindow.focus();
//         return;
//     }
    
//     adminWindow = new BrowserWindow({
//         width: 1440, height: 900, minWidth: 1200, minHeight: 700,
//         webPreferences: {
//             nodeIntegration: false,
//             contextIsolation: true,
//             preload: path.join(__dirname, 'preload.js')
//         }
//     });
//     adminWindow.loadFile(path.join(__dirname, 'renderer', 'admin.html'));
//     adminWindow.on('closed', () => { adminWindow = null; });
// }

function registerIpcHandlers() {
    ipcMain.handle('get-app-version', () => APP_VERSION);
    ipcMain.handle('get-python-status', checkPythonApi);
    
    ipcMain.handle('open-admin', () => {
      createAdminWindow();
      if (loginWindow && !loginWindow.isDestroyed()) loginWindow.close();
  });

  ipcMain.handle('open-worker', (_e, userId, brigadeId) => {
      createWorkerWindow(userId, brigadeId);
      if (loginWindow && !loginWindow.isDestroyed()) loginWindow.close();
  });

  ipcMain.handle('open-brigadier', (_e, userId, brigadeId) => {
    createBrigadierWindow(userId, brigadeId);
    if (loginWindow && !loginWindow.isDestroyed()) loginWindow.close();
  });
    
       
    // Legacy AI
    ipcMain.handle('python:optimize', async (e, data) => {
        try {
            const res = await fetch(`${PYTHON_API_URL}/optimize`, {
                method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(data)
            });
            return res.ok ? res.json() : { status: 'error', detail: res.statusText };
        } catch (e) { return { status: 'error', detail: e.message }; }
    });
    
    ipcMain.handle('python:predict', async (e, data) => {
        try {
            const res = await fetch(`${PYTHON_API_URL}/predict`, {
                method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(data)
            });
            return res.ok ? res.json() : { status: 'error' };
        } catch (e) { return { status: 'error', detail: e.message }; }
    });
    
    ipcMain.handle('python:train-model', async (e, data) => {
        try {
            const res = await fetch(`${PYTHON_API_URL}/train`, {
                method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(data)
            });
            return res.ok ? res.json() : { status: 'error' };
        } catch (e) { return { status: 'error', detail: e.message }; }
    });
    
    ipcMain.handle('python:statistics', async () => {
        try {
            const res = await fetch(`${PYTHON_API_URL}/statistics`);
            return res.ok ? res.json() : { status: 'error' };
        } catch (e) { return { status: 'error', detail: e.message }; }
    });
    
    ipcMain.handle('python:calculate-cpm', async (e, ops) => {
        try {
            const res = await fetch(`${PYTHON_API_URL}/calculate-cpm`, {
                method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ operations: ops })
            });
            return res.ok ? res.json() : { status: 'error' };
        } catch (e) { return { status: 'error', detail: e.message }; }
    });
    
    // AI Engine (без дублей!)
    ipcMain.handle('python:ai-status', async () => {
        try {
            const res = await fetch(`${PYTHON_API_URL}/ai/status`, { signal: AbortSignal.timeout(3000) });
            return res.ok ? res.json() : { status: 'error', detail: 'API returned ' + res.status };
        } catch (e) { return { status: 'offline', detail: e.message }; }
    });
    
    ipcMain.handle('python:ai-build-plan', async (e, data) => {
        try {
            const res = await fetch(`${PYTHON_API_URL}/ai/build-plan`, {
                method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(data),
                signal: AbortSignal.timeout(15000)
            });
            return res.ok ? res.json() : { success: false, error: res.statusText };
        } catch (e) { return { success: false, error: e.message }; }
    });
    
    ipcMain.handle('python:ai-bottlenecks', async (e, data) => {
        try {
            const res = await fetch(`${PYTHON_API_URL}/ai/bottlenecks`, {
                method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(data),
                signal: AbortSignal.timeout(10000)
            });
            return res.ok ? res.json() : { bottlenecks: [] };
        } catch (e) { return { bottlenecks: [] }; }
    });
    
    ipcMain.handle('python:ai-train-delay', async () => {
        try {
            await fetch(`${PYTHON_API_URL}/ai/sync-training-data`, { method: 'POST', signal: AbortSignal.timeout(5000) });
            const res = await fetch(`${PYTHON_API_URL}/ai/train/delay-model-from-db`, { method: 'POST', signal: AbortSignal.timeout(30000) });
            return res.ok ? res.json() : { status: 'error' };
        } catch (e) { return { status: 'offline', message: e.message }; }
    });

    ipcMain.handle('bootstrap:get', () => bootstrapCache);

    ipcMain.handle('bootstrap:refresh', async (_e, keys) => {
      return refreshBootstrapPartial(keys);
    });

    ipcMain.handle('bootstrap:wait', async () => {
      if (bootstrapCache.ready) return bootstrapCache;
      if (!bootstrapCache.loading) await bootstrapAppData();
      let n = 0;
      while (bootstrapCache.loading && n < 40) {
        await new Promise((r) => setTimeout(r, 250));
        n++;
      }
      return bootstrapCache;
    });

    ipcMain.handle('select-excel-file', async () => {
        const result = await dialog.showOpenDialog({
            properties: ['openFile'],
            filters: [{ name: 'Excel Files', extensions: ['xlsx', 'xls', 'xlsb', 'csv'] }]
        });
        return result.canceled ? null : result.filePaths[0];
    });
}

app.whenReady().then(async () => {
    log('INFO', 'Starting Manufacturing Optimizer v' + APP_VERSION);

    // Показываем splash до холодного старта Python, а не после него.
    registerIpcHandlers();
    const splash = createSplashWindow();

    ipcMain.once('splash-done', () => {
      if (splash && !splash.isDestroyed()) splash.close();
      createLoginWindow();
    });

    const backendStartAllowed = await startPythonBackend();
    if (backendStartAllowed === false) {
      broadcastBootstrapProgress({ stage: 'error', message: 'Не удалось запустить backend', pct: 100 });
      if (splash && !splash.isDestroyed()) {
        splash.close();
        createLoginWindow();
      }
      return;
    }

    const apiOk = await waitForPythonApi();
    broadcastBootstrapProgress({
      stage: apiOk ? 'ready' : 'offline',
      message: apiOk ? 'Сервер готов. Ожидание входа…' : 'API не ответил. Проверьте журнал backend.',
      pct: 100
    });

    // Не загружаем защищённые API-данные до входа администратора.
    // Данные загружаются авторизованным renderer после login.
    if (!apiOk) {
      log('ERROR', 'Python API did not become ready before login window timeout');
      setTimeout(() => {
        if (splash && !splash.isDestroyed() && !loginWindow) {
          splash.close();
          createLoginWindow();
        }
      }, 1200);
    }
  });

app.on('window-all-closed', () => {
    if (process.platform !== 'darwin') app.quit();
});

app.on('before-quit', () => {
    if (pythonProcess) {
        log('INFO', 'Killing Python process...');
        pythonProcess.kill();
        pythonProcess = null;
    }
});

function blockDevShortcuts(win) {
  if (!win || !win.webContents || UI_QA_MODE) return;
  win.webContents.on('before-input-event', (event, input) => {
    if (input.type === 'keyDown' && input.key === 'F12') {
      event.preventDefault();
      if (!win.webContents.isDevToolsOpened()) {
        win.webContents.openDevTools({ mode: 'detach' });
      }
      return;
    }
    const key = (input.key || '').toUpperCase();
    if (input.control && input.shift && ['I', 'J', 'C'].includes(key)) {
      event.preventDefault();
    }
    // Ctrl+U / Ctrl+Shift+U — на всякий случай
    if (input.control && !input.shift && key === 'U') {
      event.preventDefault();
    }
  });
}

// 1.0 = как системные 100%; 1.1 = чуть крупнее (как нужно)
const UI_ZOOM = 1.1;
const UI_ZOOM_ADMIN = 0.95; // меньше = мельче; попробуйте 0.9 … 1.0
const UI_QA_WINDOW_OPTIONS = UI_QA_MODE
  ? { fullscreen: false, frame: true, width: 1366, height: 900, minWidth: 390, minHeight: 640, resizable: true }
  : { fullscreen: true };

function applyWindowScale(win, factor = UI_ZOOM) {
  if (!win || !win.webContents) return;
  const apply = () => {
    try {
      win.webContents.setZoomFactor(UI_QA_MODE ? 1 : factor);
      win.webContents.setVisualZoomLevelLimits(1, 1);
    } catch (_) {}
  };
  apply();
  win.webContents.on('did-finish-load', apply);
}

  function createSplashWindow() {
    const splash = new BrowserWindow({
      ...UI_QA_WINDOW_OPTIONS,
      frame: UI_QA_MODE,
      autoHideMenuBar: true,
      icon: APP_ICON,
      webPreferences: {
        preload: path.join(__dirname, 'preload.js'),
        contextIsolation: true,
        nodeIntegration: false,
        devTools: UI_QA_MODE
      }
    });
    splash.loadFile(path.join(__dirname, 'renderer', 'splash.html'));
    blockDevShortcuts(splash);
    applyWindowScale(splash);
    return splash;
    // return splash;
  }
  
  function createLoginWindow() {
    loginWindow = new BrowserWindow({
      ...UI_QA_WINDOW_OPTIONS,
      width: UI_QA_MODE ? 1366 : 1280,
      height: UI_QA_MODE ? 900 : 800,
      frame: UI_QA_MODE,
      autoHideMenuBar: true,
      icon: APP_ICON,
      webPreferences: {
        nodeIntegration: false,
        contextIsolation: true,
        preload: path.join(__dirname, 'preload.js'),
        devTools: UI_QA_MODE
      }
    });
    loginWindow.loadFile(path.join(__dirname, 'renderer', 'index.html'));
    blockDevShortcuts(loginWindow);
    // blockDevShortcuts(loginWindow);
    applyWindowScale(loginWindow);
    loginWindow.on('closed', () => { loginWindow = null; });
  }
  
function attachAdminDiagnostics(win) {
  const logPath = path.join(app.getPath('temp'), 'nevz-renderer-debug.log');

  const write = (eventName, details = {}) => {
    try {
      const entry = {
        timestamp: new Date().toISOString(),
        event: eventName,
        ...details
      };

      fs.appendFileSync(logPath, JSON.stringify(entry) + '\n', 'utf8');
    } catch (error) {
      console.error('[ADMIN-DIAGNOSTICS] Log write failed:', error);
    }
  };

  write('SESSION_START', {
    pid: process.pid,
    platform: process.platform,
    url: 'renderer/admin.html'
  });

  win.webContents.on('console-message', (_event, level, message, line, sourceId) => {
    write('CONSOLE_MESSAGE', {
      level,
      message: String(message),
      line,
      source: String(sourceId || '')
    });
  });

  win.webContents.on('did-start-loading', () => write('DID_START_LOADING'));
  win.webContents.on('dom-ready', () => write('DOM_READY'));

  win.webContents.on('did-finish-load', () => {
    write('DID_FINISH_LOAD', { url: win.webContents.getURL() });
  });

  win.webContents.on('did-fail-load', (_event, errorCode, errorDescription, validatedURL, isMainFrame) => {
    write('DID_FAIL_LOAD', {
      errorCode,
      errorDescription,
      validatedURL,
      isMainFrame
    });
  });

  win.webContents.on('render-process-gone', (_event, details) => {
    write('RENDER_PROCESS_GONE', details || {});
  });

  win.on('unresponsive', () => write('WINDOW_UNRESPONSIVE'));
  win.on('responsive', () => write('WINDOW_RESPONSIVE'));

  return logPath;
}
  function createAdminWindow() {
    if (adminWindow) {
      adminWindow.focus();
      return;
    }
    adminWindow = new BrowserWindow({
      ...UI_QA_WINDOW_OPTIONS,
      autoHideMenuBar: true,
      icon: APP_ICON,
      webPreferences: {
        nodeIntegration: false,
        contextIsolation: true,
        preload: path.join(__dirname, 'preload.js'),
        devTools: true,
      },
    });
    const diagnosticLog = attachAdminDiagnostics(adminWindow);
    log('INFO', 'Admin renderer diagnostics:', diagnosticLog);

    if (UI_QA_MODE) {
      // Open DevTools before renderer startup so F12 is not required for diagnosis.
      adminWindow.webContents.openDevTools({ mode: 'detach' });
      adminWindow.webContents.on('before-input-event', (event, input) => {
        const key = String(input.key || '').toLowerCase();
        if (
          input.type === 'keyDown' &&
          (key === 'f12' || (input.control && input.shift && key === 'i'))
        ) {
          event.preventDefault();
          adminWindow.webContents.openDevTools({ mode: 'detach' });
        }
      });
      log('INFO', 'Admin DevTools forced open (UI_QA_MODE=1)');
    }

    adminWindow.loadFile(
      path.join(__dirname, 'renderer', 'admin.html')
    ).catch((error) => {
      log('ERROR', 'Admin HTML load failed:', error);
    });
    blockDevShortcuts(adminWindow);
    applyWindowScale(adminWindow, UI_ZOOM_ADMIN);
    adminWindow.on('closed', () => {
      adminWindow = null;
    });
  }
  

  function createWorkerWindow(userId, brigadeId) {
    if (workerWindow && !workerWindow.isDestroyed()) {
      workerWindow.focus();
      return;
    }
    workerWindow = new BrowserWindow({
      ...UI_QA_WINDOW_OPTIONS,
      autoHideMenuBar: true,
      icon: APP_ICON,
      webPreferences: {
        nodeIntegration: false,
        contextIsolation: true,
        preload: path.join(__dirname, 'preload.js'),
        devTools: UI_QA_MODE
      }
    });
    const q = new URLSearchParams({
      userId: String(userId ?? ''),
      brigadeId: String(brigadeId ?? ''),
    }).toString();
    workerWindow.loadFile(
      path.join(__dirname, 'renderer', 'worker.html'),
      { search: q }
    );
    blockDevShortcuts(workerWindow);
    applyWindowScale(workerWindow);;
    workerWindow.on('closed', () => { workerWindow = null; });
  }

  function createBrigadierWindow(userId, brigadeId) {
    const q = new URLSearchParams({
      userId: String(userId ?? ''),
      brigadeId: String(brigadeId ?? ''),
    }).toString();
  
    if (brigadierWindow && !brigadierWindow.isDestroyed()) {
      try {
        brigadierWindow.close();
      } catch (_) {}
      brigadierWindow = null;
    }
  
    brigadierWindow = new BrowserWindow({
      ...UI_QA_WINDOW_OPTIONS,
      autoHideMenuBar: true,
      icon: APP_ICON,
      webPreferences: {
        nodeIntegration: false,
        contextIsolation: true,
        preload: path.join(__dirname, 'preload.js'),
        devTools: UI_QA_MODE,
      },
    });
  
    const filePath = path.join(__dirname, 'renderer', 'brigadier.html');
    const fileUrl =
      'file:///' +
      filePath.replace(/\\/g, '/') +
      '?userId=' +
      encodeURIComponent(String(userId ?? '')) +
      '&brigadeId=' +
      encodeURIComponent(String(brigadeId ?? ''));
  
    brigadierWindow.loadURL(fileUrl);
    blockDevShortcuts(brigadierWindow);
    applyWindowScale(brigadierWindow);
    brigadierWindow.webContents.on('did-finish-load', () => {
      console.log('[main] brigadier loaded', q);
    });
    brigadierWindow.on('closed', () => {
      brigadierWindow = null;
    });
  }
  
  // logout: закрыть админ → открыть логин (не закрывать приложение)
  ipcMain.handle('logout', () => {
    if (adminWindow && !adminWindow.isDestroyed()) {
      adminWindow.close();
      adminWindow = null;
    }
    if (workerWindow && !workerWindow.isDestroyed()) {
      workerWindow.close();
      workerWindow = null;
    }
    // ОБЯЗАТЕЛЬНО:
    if (typeof brigadierWindow !== 'undefined' && brigadierWindow && !brigadierWindow.isDestroyed()) {
      brigadierWindow.close();
      brigadierWindow = null;
    }
    if (!loginWindow || loginWindow.isDestroyed()) {
      createLoginWindow();
    } else {
      loginWindow.focus();
    }
  });
  
  ipcMain.handle('app-quit', () => {
    app.quit();
  });
  
  
