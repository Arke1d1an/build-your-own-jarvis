// Build Your Own Jarvis - desktop app (Windows, macOS, Linux): your assistant in its own window, in the tray,
// on a hotkey (Ctrl/Cmd+Shift+J). The first time it asks for your assistant's address.
// Certificates: a Tailscale *.ts.net address has a real certificate (normal checks). For a home-network address the
// assistant uses its own certificate authority: the app can fetch it once, shows its fingerprint so you can compare
// it with `jarvisctl ca` on the server, and from then on accepts only certificates signed by it for that address.
const { app, BrowserWindow, Tray, Menu, globalShortcut, shell, session, nativeImage, dialog } = require('electron');
const path = require('path');
const fs = require('fs');
const https = require('https');
const crypto = require('crypto');
const dgram = require('dgram');

app.setPath('userData', path.join(app.getPath('appData'), 'byoj-desktop'));

// ---------- settings ----------
const DEFAULTS = { url: '', hotkey: 'CommandOrControl+Shift+J', closeToTray: true, bounds: { width: 1200, height: 850 } };
const settingsFile = () => path.join(app.getPath('userData'), 'settings.json');
function loadSettings() {
  try { return { ...DEFAULTS, ...JSON.parse(fs.readFileSync(settingsFile(), 'utf8')) }; } catch { return { ...DEFAULTS }; }
}
function saveSettings() { try { fs.writeFileSync(settingsFile(), JSON.stringify(settings, null, 2)); } catch {} }
let settings;

// ---------- the assistant's own certificate authority (home-network addresses) ----------
const rootsDir = () => path.join(app.getPath('userData'), 'trusted-roots');
let roots = [];
function loadRoots() {
  roots = [];
  try {
    for (const f of fs.readdirSync(rootsDir())) if (/\.(crt|pem)$/i.test(f)) {
      try { roots.push(new crypto.X509Certificate(fs.readFileSync(path.join(rootsDir(), f)))); } catch {}
    }
  } catch {}
}
function chainSignedBy(electronCert, hostname, root) {
  const chain = [];
  for (let c = electronCert; c && chain.length < 5; c = c.issuerCert) {
    try { chain.push(new crypto.X509Certificate(c.data)); } catch { return false; }
  }
  if (!chain.length) return false;
  const leaf = chain[0];
  if (!(/^\d+\.\d+\.\d+\.\d+$/.test(hostname) ? leaf.checkIP(hostname) : leaf.checkHost(hostname))) return false;
  const now = Date.now(), SKEW = 24 * 3600 * 1000;      // allow a day of clock difference
  for (let i = 0; i < chain.length; i++) {
    const cert = chain[i];
    if (now + SKEW < Date.parse(cert.validFrom) || now - SKEW > Date.parse(cert.validTo)) return false;
    if (cert.fingerprint256 === root.fingerprint256) return true;
    const issuer = chain[i + 1];
    if (issuer) { if (!cert.verify(issuer.publicKey)) return false; } else return cert.verify(root.publicKey);
  }
  return false;
}
const host = () => { try { return new URL(settings.url).hostname; } catch { return ''; } };

// Download the assistant's root certificate once (the connection can't be verified yet: that's why the
// fingerprint is shown for you to compare with `jarvisctl ca` on the server).
function fetchRoot() {
  return new Promise((resolve, reject) => {
    const req = https.get(new URL('/hands/ca.pem', settings.url), { rejectUnauthorized: false, timeout: 8000 }, (res) => {
      let b = ''; res.setEncoding('utf8');
      res.on('data', (d) => { b += d; if (b.length > 20000) req.destroy(); });
      res.on('end', () => res.statusCode === 200 ? resolve(b) : reject(new Error('HTTP ' + res.statusCode)));
    });
    req.on('error', reject); req.on('timeout', () => req.destroy(new Error('timed out')));
  });
}
async function trustAssistant() {
  try {
    const pem = await fetchRoot();
    const c = new crypto.X509Certificate(pem);
    if (!c.ca) throw new Error('What the server sent is not a certificate authority.');
    const r = await dialog.showMessageBox(win, {
      type: 'question', buttons: ['Trust it', 'Cancel'], defaultId: 1, cancelId: 1, title: 'Trust your assistant',
      message: `Trust this certificate for ${host()}?`,
      detail: `${c.subject.split('\n').join(', ')}\n\nSHA-256 fingerprint:\n${c.fingerprint256}\n\n` +
              'On the computer running your assistant, run "jarvisctl ca" and check the fingerprint is the same. ' +
              'If it is not, click Cancel: something else is answering at that address.' +
              (settings.expectCa ? (settings.expectCa === c.fingerprint256 ? '\n\n(It matches the fingerprint your assistant announced on the network.)'
                                                                          : '\n\nWARNING: it does NOT match the fingerprint announced on the network.') : ''),
    });
    if (r.response !== 0) return;
    fs.mkdirSync(rootsDir(), { recursive: true });
    fs.writeFileSync(path.join(rootsDir(), `assistant-${c.fingerprint256.replace(/:/g, '').slice(0, 16)}.crt`), pem);
    loadRoots(); win.loadURL(settings.url);
  } catch (e) { dialog.showErrorBox('Could not get the certificate', String(e.message || e)); }
}

// ---------- find assistants on this network (3.0) ----------
// UDP broadcast "BYOJ-DISCOVER 1" to port 47474; assistants answer with name, https address and their certificate
// authority's fingerprint. Only a hint: the app still requires a certificate it trusts.
function discover() {
  return new Promise((resolve) => {
    const found = new Map(), s = dgram.createSocket('udp4'), ask = Buffer.from('BYOJ-DISCOVER 1');
    const targets = ['255.255.255.255'];
    for (const list of Object.values(require('os').networkInterfaces())) for (const i of list || []) {
      if (i.family !== 'IPv4' || i.internal || !i.netmask) continue;
      const a = i.address.split('.').map(Number), m = i.netmask.split('.').map(Number);
      targets.push(a.map((x, k) => (x & m[k]) | (~m[k] & 255)).join('.'));
    }
    s.on('message', (msg) => {
      try { const o = JSON.parse(msg.toString()); if (o.byoj === 1 && /^https:\/\//.test(o.url)) found.set(o.url, { name: String(o.name || 'Assistant').slice(0, 40), url: o.url, ca: o.ca || '' }); } catch {}
    });
    s.on('error', () => {});
    s.bind(() => {
      s.setBroadcast(true);
      const send = () => targets.forEach((t) => s.send(ask, 47474, t, () => {}));
      send(); setTimeout(send, 700); setTimeout(send, 1400);
      setTimeout(() => { try { s.close(); } catch {} resolve([...found.values()]); }, 2500);
    });
  });
}

// ---------- window ----------
let win, tray, quitting = false;
const origin = () => { try { return new URL(settings.url).origin; } catch { return 'about:invalid'; } };
const isAssistant = (u) => { try { return new URL(u).origin === origin(); } catch { return false; } };
const openOutside = (u) => { try { if (['http:', 'https:', 'mailto:'].includes(new URL(u).protocol)) shell.openExternal(u); } catch {} };
const showStart = (reason) => win.loadFile(path.join(__dirname, 'start.html'), { query: { reason: reason || '', url: settings.url } });

function setUrl(v) {
  let t = String(v || '').trim(); if (!/^[a-z]+:\/\//i.test(t)) t = 'https://' + t;
  try {
    const u = new URL(t);
    if (u.protocol !== 'https:' || !u.hostname) return false;
    settings.url = u.origin; saveSettings(); buildTrayMenu(); win.loadURL(settings.url); return true;
  } catch { return false; }
}

function fitBounds(b) {        // keep the window on a screen that exists now
  const { screen } = require('electron');
  const w = Math.max(480, b.width || 1200), h = Math.max(500, b.height || 850);
  if (b.x === undefined || b.y === undefined) return { width: w, height: h };
  const visible = screen.getAllDisplays().some((d) => { const a = d.workArea;
    return b.x + 100 <= a.x + a.width && b.x + w - 100 >= a.x && b.y >= a.y && b.y + 40 <= a.y + a.height; });
  if (visible) return { x: b.x, y: b.y, width: w, height: h };
  const a = screen.getPrimaryDisplay().workArea, fw = Math.min(w, a.width), fh = Math.min(h, a.height);
  return { x: a.x + Math.round((a.width - fw) / 2), y: a.y + Math.round((a.height - fh) / 2), width: fw, height: fh };
}

function createWindow() {
  const ses = session.fromPartition('persist:assistant');
  ses.setCertificateVerifyProc((req, cb) => {
    if (req.hostname === host() && req.verificationResult !== 'net::OK') {
      return cb(roots.some((r) => chainSignedBy(req.certificate, req.hostname, r)) ? 0 : -2);
    }
    cb(-3);                                               // normal Chromium checks
  });
  const allowed = new Set(['media', 'notifications', 'clipboard-read', 'clipboard-sanitized-write', 'fullscreen']);
  ses.setPermissionRequestHandler((wc, p, cb, d) => cb(allowed.has(p) && isAssistant(d.requestingUrl || wc.getURL())));
  ses.setPermissionCheckHandler((wc, p, o) => allowed.has(p) && o === origin());

  win = new BrowserWindow({
    ...fitBounds(settings.bounds), minWidth: 480, minHeight: 500, title: 'Jarvis', icon: path.join(__dirname, 'icon.png'),
    backgroundColor: '#0b0f14', autoHideMenuBar: true, show: false,
    webPreferences: { partition: 'persist:assistant', contextIsolation: true, sandbox: true, spellcheck: true },
  });
  win.once('ready-to-show', () => win.show());
  win.webContents.on('page-title-updated', (e, t) => { if (tray) tray.setToolTip(t || 'Jarvis'); });
  win.webContents.setWindowOpenHandler(({ url }) => { if (!isAssistant(url)) { openOutside(url); return { action: 'deny' }; } return { action: 'allow' }; });
  win.webContents.on('will-navigate', (e, url) => {
    const fromStart = win.webContents.getURL().startsWith('file:');
    if (url.startsWith('byoj://')) {                      // the built-in start page's buttons
      e.preventDefault(); if (!fromStart) return;
      const u = new URL(url);
      if (u.hostname === 'retry' && settings.url) win.loadURL(settings.url);
      if (u.hostname === 'set' && !setUrl(u.searchParams.get('url'))) showStart('bad-url');
      if (u.hostname === 'trust') trustAssistant();
      if (u.hostname === 'discover') discover().then((list) => {
        win.loadFile(path.join(__dirname, 'start.html'), { query: { reason: 'found', url: settings.url, found: JSON.stringify(list) } });
      });
      if (u.hostname === 'pick') { settings.expectCa = u.searchParams.get('ca') || ''; if (!setUrl(u.searchParams.get('url'))) showStart('bad-url'); }
      return;
    }
    if (!isAssistant(url) && !url.startsWith('file:')) { e.preventDefault(); openOutside(url); }
  });
  win.webContents.on('did-fail-load', (e, code, desc, url, main) => {
    if (main && code !== -3 && isAssistant(url)) showStart(code <= -200 && code > -300 ? 'cert' : desc);
  });
  const saveBounds = () => { if (!win.isMaximized() && !win.isMinimized()) { settings.bounds = win.getBounds(); saveSettings(); } };
  win.on('resize', saveBounds); win.on('move', saveBounds);
  win.on('close', (e) => { if (!quitting && settings.closeToTray) { e.preventDefault(); win.hide(); } });
  if (settings.url) win.loadURL(settings.url); else showStart('');
}

function toggleWindow() {
  if (!win) return;
  if (win.isVisible() && win.isFocused()) win.hide(); else { if (win.isMinimized()) win.restore(); win.show(); win.focus(); }
}

function buildTrayMenu() {
  if (!tray) return;
  tray.setContextMenu(Menu.buildFromTemplate([
    { label: 'Show', click: () => { win.show(); win.focus(); } },
    { label: 'Reload', click: () => { loadRoots(); settings.url ? win.loadURL(settings.url) : showStart(''); } },
    { type: 'separator' },
    ...(process.platform === 'linux' ? [] : [
      { label: process.platform === 'darwin' ? 'Start at login' : 'Start with Windows', type: 'checkbox',
        checked: app.getLoginItemSettings().openAtLogin,
        click: (i) => { app.setLoginItemSettings({ openAtLogin: i.checked, args: ['--hidden'] }); buildTrayMenu(); } }]),
    { label: 'Keep running when closed', type: 'checkbox', checked: settings.closeToTray,
      click: (i) => { settings.closeToTray = i.checked; saveSettings(); buildTrayMenu(); } },
    { label: `Show/hide: ${settings.hotkey.replace('CommandOrControl', process.platform === 'darwin' ? 'Cmd' : 'Ctrl')}`, enabled: false },
    { type: 'separator' },
    { label: `Address: ${settings.url || '(not set)'}`, enabled: false },
    { label: 'Change address...', click: () => { win.show(); showStart('change'); } },
    { label: "Trust this assistant's certificate...", enabled: !!settings.url, click: trustAssistant },
    { type: 'separator' },
    { label: 'Quit', click: () => { quitting = true; app.quit(); } },
  ]));
}

if (!app.requestSingleInstanceLock()) {
  app.quit();
} else {
  app.setAppUserModelId('io.github.byoj.desktop');
  app.on('second-instance', () => { if (win) { win.show(); if (win.isMinimized()) win.restore(); win.focus(); } });
  app.on('activate', () => { if (win) { win.show(); win.focus(); } });
  app.whenReady().then(() => {
    settings = loadSettings(); loadRoots();
    Menu.setApplicationMenu(Menu.buildFromTemplate([
      { label: 'Assistant', submenu: [
        { label: 'Home', accelerator: 'Alt+Home', click: () => settings.url ? win.loadURL(settings.url) : showStart('') },
        { role: 'reload' }, { type: 'separator' },
        { label: 'Quit', accelerator: 'CommandOrControl+Q', click: () => { quitting = true; app.quit(); } }] },
      { role: 'editMenu' },
      { label: 'View', submenu: [{ role: 'zoomIn' }, { role: 'zoomOut' }, { role: 'resetZoom' }, { type: 'separator' },
        { role: 'togglefullscreen' }, { role: 'toggleDevTools' }] },
    ]));
    createWindow();
    tray = new Tray(nativeImage.createFromPath(path.join(__dirname, 'icon.png')).resize({ width: 16, height: 16 }));
    tray.setToolTip('Jarvis'); buildTrayMenu(); tray.on('click', toggleWindow);
    if (process.argv.includes('--hidden')) win.once('ready-to-show', () => win.hide());
    if (!globalShortcut.register(settings.hotkey, toggleWindow)) console.warn('Hotkey already in use:', settings.hotkey);
  });
  app.on('before-quit', () => { quitting = true; });
  app.on('will-quit', () => globalShortcut.unregisterAll());
  app.on('window-all-closed', () => {});
}
