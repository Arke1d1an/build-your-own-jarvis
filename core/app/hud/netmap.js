/* Jarvis network map: a holographic, neuron-like 3D map of your home network and everything on it.
   Opened from the HUD (click the JARVIS title, or Ctrl+Alt+N). Drag to turn, wheel/pinch to zoom, click anything for
   its parts list, MAC addresses and live temps. The left-hand menu (&#9776;) lists every system.
   Data: /hud/systems (the Hands hub: scan + telemetry + guardian), polled every 4 s while open. No libraries. */
(() => {
  'use strict';
  if (window.JarvisNet) return;
  const tok = () => localStorage.getItem('token') || '';
  const esc = s => String(s == null ? '' : s).replace(/[&<>"']/g, c => ({'&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;'}[c]));
  const reduce = matchMedia('(prefers-reduced-motion: reduce)').matches;
  const rgba = (c, a) => `rgba(${c[0] | 0},${c[1] | 0},${c[2] | 0},${Math.max(0, Math.min(1, a)).toFixed(3)})`;
  const mix = (a, b, k) => a.map((v, i) => v + (b[i] - v) * k);
  const COL = {jarvis: [255, 215, 120], host: [120, 210, 255], vm: [110, 190, 255], nas: [130, 200, 255], router: [90, 240, 230],
               computer: [70, 255, 190], device: [150, 160, 255], internet: [90, 200, 255], building: [170, 190, 255], off: [105, 115, 125], wait: [255, 180, 70]};
  const tempCol = t => t == null ? [90, 200, 255] : t < 60 ? [70, 255, 170] : t < 75 ? [255, 215, 90] : t < 85 ? [255, 150, 60] : [255, 70, 70];

  // ------------------------------------------------------------------ 3D models (unit size, line segments)
  const S = (a, b) => [a[0], a[1], a[2], b[0], b[1], b[2]];
  function box(w, h, d, cx = 0, cy = 0, cz = 0) {
    const x = w / 2, y = h / 2, z = d / 2, v = [];
    for (const sx of [-1, 1]) for (const sy of [-1, 1]) for (const sz of [-1, 1]) v.push([cx + sx * x, cy + sy * y, cz + sz * z]);
    return [[0, 1], [2, 3], [4, 5], [6, 7], [0, 2], [1, 3], [4, 6], [5, 7], [0, 4], [1, 5], [2, 6], [3, 7]].map(([a, b]) => S(v[a], v[b]));
  }
  function ring(r, axis, c = [0, 0, 0], n = 18, sy = 1) {
    const out = [];
    for (let i = 0; i < n; i++) {
      const p = k => { const a = k / n * Math.PI * 2, u = Math.cos(a) * r, w = Math.sin(a) * r * sy;
        return axis === 'y' ? [c[0] + u, c[1], c[2] + w] : axis === 'x' ? [c[0], c[1] + w, c[2] + u] : [c[0] + u, c[1] + w, c[2]]; };
      out.push(S(p(i), p(i + 1)));
    }
    return out;
  }
  const line = (a, b) => [S(a, b)];
  const MODELS = {
    tower: () => [...box(0.5, 1.05, 0.95), ...line([0.25, 0.38, -0.3], [0.25, 0.38, 0.3]), ...line([0.25, 0.28, -0.3], [0.25, 0.28, 0.3]),
                  ...ring(0.16, 'x', [-0.25, 0.1, 0.05]), ...ring(0.16, 'x', [-0.25, -0.25, 0.05]), ...line([0.25, -0.45, -0.4], [0.25, -0.45, 0.4])],
    host: () => [...box(0.75, 1.35, 1.15), ...[0.48, 0.38, 0.28].flatMap(y => line([0.375, y, -0.45], [0.375, y, 0.45])),
                 ...ring(0.2, 'x', [-0.375, 0.25, 0.25]), ...ring(0.2, 'x', [-0.375, 0.25, -0.25]), ...ring(0.2, 'x', [-0.375, -0.2, 0.25]),
                 ...ring(0.2, 'x', [-0.375, -0.2, -0.25]), ...box(0.05, 0.25, 0.9, 0.2, -0.45, 0)],
    vm: () => [...box(0.55, 0.55, 0.55), ...box(0.26, 0.26, 0.26).map(s => rotY(s, Math.PI / 4))],
    nas: () => [...box(0.85, 0.75, 0.85), ...[-0.22, -0.07, 0.08, 0.23].flatMap(y => line([0.425, y, -0.33], [0.425, y, 0.33])),
                ...ring(0.03, 'x', [0.43, 0.3, 0.3], 6)],
    router: () => [...box(1.0, 0.16, 0.62), ...line([-0.35, 0.08, -0.25], [-0.42, 0.55, -0.3]), ...line([0, 0.08, -0.25], [0, 0.6, -0.3]),
                   ...line([0.35, 0.08, -0.25], [0.42, 0.55, -0.3]), ...[-0.3, -0.15, 0, 0.15, 0.3].flatMap(x => line([x, 0, 0.31], [x + 0.04, 0, 0.31]))],
    laptop: () => [...box(0.95, 0.05, 0.62, 0, -0.2, 0.05), ...box(0.95, 0.6, 0.03).map(s => tilt(s, -0.3, [0, -0.2, -0.26]))],
    imac: () => [...box(1.05, 0.66, 0.06, 0, 0.18, 0), ...box(0.9, 0.5, 0.01, 0, 0.21, 0.03), ...line([0, -0.15, -0.02], [0, -0.38, -0.1]),
                 ...box(0.35, 0.02, 0.25, 0, -0.39, -0.05)],
    phone: () => [...box(0.3, 0.6, 0.04), ...box(0.24, 0.46, 0.01, 0, 0.02, 0.025)],
    speaker: () => [...ring(0.26, 'y', [0, 0.02, 0], 16), ...ring(0.2, 'y', [0, 0.12, 0], 14), ...ring(0.2, 'y', [0, -0.08, 0], 14), ...ring(0.26, 'z', [0, 0.02, 0], 16, 0.45)],
    bulb: () => [...ring(0.22, 'z', [0, 0.1, 0], 16), ...ring(0.22, 'x', [0, 0.1, 0], 16), ...box(0.16, 0.16, 0.16, 0, -0.2, 0)],
    printer: () => [...box(0.9, 0.4, 0.6), ...box(0.6, 0.05, 0.4, 0, 0.25, -0.05), ...line([-0.3, 0.05, 0.3], [0.3, 0.05, 0.3])],
    camera: () => [...box(0.5, 0.3, 0.3, 0, 0.1, 0), ...ring(0.11, 'z', [0, 0.1, 0.16], 12), ...line([0, -0.05, 0], [0, -0.4, -0.1]), ...box(0.3, 0.03, 0.3, 0, -0.41, -0.1)],
    tv: () => [...box(1.1, 0.64, 0.04, 0, 0.12, 0), ...line([-0.35, -0.2, 0], [-0.45, -0.35, 0.1]), ...line([0.35, -0.2, 0], [0.45, -0.35, 0.1])],
    // your home (set in the setup panel): built by homeModel() below from its type, floors and, if found on
    // OpenStreetMap, its real outline. Your own window is lit in drawNode (HOME_LIT).
    home: () => homeModel(HOME),
    globe: () => [...ring(0.6, 'y', [0, 0, 0], 24), ...ring(0.6, 'x', [0, 0, 0], 24), ...ring(0.6, 'z', [0, 0, 0], 24),
                  ...ring(0.42, 'y', [0, 0.42, 0], 18), ...ring(0.42, 'y', [0, -0.42, 0], 18)],
    star: () => { const p = [[0.3, 0, 0], [-0.3, 0, 0], [0, 0.3, 0], [0, -0.3, 0], [0, 0, 0.3], [0, 0, -0.3]], o = [];
                  for (const a of [0, 1]) for (const b of [2, 3, 4, 5]) o.push(S(p[a], p[b])); o.push(S(p[2], p[4]), S(p[4], p[3]), S(p[3], p[5]), S(p[5], p[2])); return o; }
  };
  // ------------------------------------------------------------------ the owner's home
  let HOME = {type: 'house', levels: 2, floor: 1, label: '', footprint: null}, HOME_LIT = [0.35, -0.3, 0.56];
  const HOME_NAMES = {house: 'House', apartment: 'Apartment building', office: 'Office', cabin: 'Cabin'};
  function homeModel(h) {
    const o = [], lv = Math.max(1, Math.min(80, h.levels | 0 || 1)), fl = Math.max(1, Math.min(lv, h.floor | 0 || 1));
    const fp = Array.isArray(h.footprint) && h.footprint.length >= 3 ? h.footprint : null;
    if (fp) {                                   // the real outline from OpenStreetMap, extruded floor by floor
      const mx = Math.max(...fp.map(p => Math.max(Math.abs(p[0]), Math.abs(p[1])))) || 1, k = 0.75 / mx;
      const pts = fp.map(p => [p[0] * k, -p[1] * k]), H = Math.min(2.8, 0.25 + lv * (lv > 8 ? 2.4 / lv : 0.32)), y0 = -0.9, fh = H / lv;
      const ringAt = y => pts.forEach((p, i) => { const q = pts[(i + 1) % pts.length]; o.push(S([p[0], y, p[1]], [q[0], y, q[1]])); });
      ringAt(y0); ringAt(y0 + H);
      const every = Math.ceil(lv / 10); for (let f = every; f < lv; f += every) ringAt(y0 + f * fh);
      const step = Math.ceil(pts.length / 24); pts.forEach((p, i) => { if (i % step === 0) o.push(S([p[0], y0, p[1]], [p[0], y0 + H, p[1]])); });
      const front = pts.reduce((a, b) => b[1] > a[1] ? b : a);
      HOME_LIT = [front[0] * 0.92, y0 + (fl - 0.5) * fh, front[1] * 0.92 + 0.02];
      return o;
    }
    if (h.type === 'apartment' || h.type === 'office') {
      const off = h.type === 'office', W = off ? 1.5 : 1.3, D = off ? 1.1 : 0.9, H = Math.min(2.8, 0.3 + lv * (lv > 8 ? 2.5 / lv : 0.36)), y0 = -1.0, fh = H / lv;
      o.push(...box(W, H, D, 0, y0 + H / 2, 0));
      const every = Math.ceil(lv / 10);
      for (let f = every; f < lv; f += every) { const y = y0 + f * fh; o.push(...line([-W / 2, y, D / 2], [W / 2, y, D / 2]), ...line([W / 2, y, D / 2], [W / 2, y, -D / 2])); }
      for (const x of off ? [-0.45, -0.15, 0.15, 0.45] : [-0.39, -0.13, 0.13, 0.39]) o.push(...line([x, y0, D / 2], [x, y0 + H, D / 2]));
      o.push(...line([-W / 2 - 0.1, y0, D / 2 + 0.15], [W / 2 + 0.1, y0, D / 2 + 0.15]));
      if (off) o.push(...box(0.7, 0.18, 0.04, 0, y0 + H + 0.14, D / 2)); else o.push(...box(0.5, 0.25, 0.4, 0.2, y0 + H + 0.13, 0));
      HOME_LIT = [-0.26, y0 + (fl - 0.5) * fh, D / 2 + 0.01];
      return o;
    }
    const cabin = h.type === 'cabin', W = cabin ? 1.1 : 1.4, D = cabin ? 0.9 : 1.1, two = !cabin && lv >= 2, Hw = two ? 1.15 : 0.75, y0 = -0.8, ridge = y0 + Hw + (cabin ? 0.75 : 0.55);
    o.push(...box(W, Hw, D, 0, y0 + Hw / 2, 0));
    for (const sx of [-1, 1]) for (const sz of [-1, 1]) o.push(...line([sx * W / 2, y0 + Hw, sz * D / 2], [sx * W / 2, ridge, 0]));
    o.push(...line([-W / 2, ridge, 0], [W / 2, ridge, 0]));
    if (two) o.push(...line([-W / 2, y0 + Hw / 2, D / 2], [W / 2, y0 + Hw / 2, D / 2]));
    o.push(...line([-0.1, y0, D / 2], [-0.1, y0 + 0.4, D / 2]), ...line([0.1, y0, D / 2], [0.1, y0 + 0.4, D / 2]), ...line([-0.1, y0 + 0.4, D / 2], [0.1, y0 + 0.4, D / 2]));
    o.push(...box(0.24, 0.2, 0.01, W * 0.27, y0 + 0.45, D / 2), ...box(0.24, 0.2, 0.01, -W * 0.27, y0 + 0.45, D / 2));
    if (!cabin) o.push(...box(0.14, 0.3, 0.14, W * 0.25, ridge - 0.12, -0.2));
    o.push(...line([-W / 2 - 0.15, y0, D / 2 + 0.2], [W / 2 + 0.15, y0, D / 2 + 0.2]));
    HOME_LIT = two && fl >= 2 ? [W * 0.27, y0 + Hw * 0.75, D / 2 + 0.01] : [W * 0.27, y0 + 0.45, D / 2 + 0.01];
    return o;
  }
  function setHome(h) {
    if (!h) return; const key = JSON.stringify([h.type, h.levels, h.floor, h.footprint]);
    if (key === setHome.k) return; setHome.k = key;
    HOME = Object.assign({}, HOME, h); MODELS.home = () => homeModel(HOME); delete modelCache.home;
  }
  function rotY(s, a) { const c = Math.cos(a), n = Math.sin(a); return [s[0] * c + s[2] * n, s[1], -s[0] * n + s[2] * c, s[3] * c + s[5] * n, s[4], -s[3] * n + s[5] * c]; }
  function tilt(s, a, piv) {   // rotate about X through a pivot
    const c = Math.cos(a), n = Math.sin(a), f = (x, y, z) => { y -= piv[1]; z -= piv[2]; return [x, piv[1] + y * c - z * n, piv[2] + y * n + z * c]; };
    return [...f(s[0], s[1], s[2]), ...f(s[3], s[4], s[5])];
  }
  // Jarvis: the same point-cloud head as the HUD, smaller
  const HEAD = (() => {
    const R = 16, G = 26, rings = [], segs = [];
    const g = (x, w) => Math.exp(-(x * x) / (w * w));
    const rad = y => y > -0.35 ? 0.86 * Math.sqrt(Math.max(0, 1 - Math.pow((y - 0.1) / 1.06, 2))) : y > -0.98 ? 0.80 - 0.40 * Math.pow((y + 0.35) / -0.63, 2) : 0.34;
    for (let j = 0; j <= R; j++) {
      const y = 1.16 - j * (2.6 / R), rr = [];
      for (let i = 0; i < G; i++) {
        const t = i / G * Math.PI * 2, r = rad(y); let x = Math.sin(t) * r * 0.95, z = Math.cos(t) * r * 0.98;
        const fr = Math.max(0, Math.cos(t)), ax = Math.abs(x);
        if (y > -1 && y < 0.75) { z -= fr * 0.12 * g(ax - 0.27, 0.13) * g(y - 0.12, 0.11); z += fr * 0.22 * g(x, 0.07) * (y < 0.16 && y > -0.36 ? 1 - Math.abs(y + 0.1) / 0.26 : 0);
          z += fr * 0.06 * g(x, 0.22) * g(y + 0.86, 0.08); }
        rr.push([x * 0.6, y * 0.6, z * 0.6]);
      }
      rings.push(rr);
    }
    rings.forEach((rr, j) => rr.forEach((p, i) => { segs.push(S(p, rr[(i + 1) % G])); if (i % 3 === 0 && j < R) segs.push(S(p, rings[j + 1][i])); }));
    return segs;
  })();
  const modelCache = {};
  const model = k => modelCache[k] || (modelCache[k] = k === 'head' ? HEAD : (MODELS[k] || MODELS.star)());

  // ------------------------------------------------------------------ DOM
  const css = `
  #jarvis-net{position:fixed;inset:0;z-index:2147483100;display:none;font:500 12px/1.35 "Inter","Segoe UI Variable Text","Segoe UI",Roboto,system-ui,sans-serif;color:#bfefff;
    background:radial-gradient(ellipse at 50% 45%,rgba(8,34,52,.97),rgba(2,7,12,.985) 70%);user-select:none}
  #jarvis-net.on{display:block}
  #jarvis-net canvas{position:absolute;inset:0;width:100%;height:100%;cursor:grab;touch-action:none}
  #jarvis-net canvas.drag{cursor:grabbing}
  #jarvis-net .jn-top{position:absolute;left:0;right:0;top:0;display:flex;align-items:center;gap:12px;padding:12px 16px;pointer-events:none}
  #jarvis-net .jn-top>*{pointer-events:auto}
  #jarvis-net .jn-title{letter-spacing:4px;font-weight:600;color:#7fdcff;font-size:13px;white-space:nowrap}
  #jarvis-net .jn-stat{color:#8fc9dd;font-size:11px;letter-spacing:1px;flex:1;min-width:0;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
  @media (max-width:900px){#jarvis-net .jn-title,#jarvis-net .jn-home{display:none}#jarvis-net .jn-det{left:14px;width:auto;top:auto;bottom:14px;height:48%}}
  #jarvis-net button{all:unset;cursor:pointer;color:#7fdcff;border:1px solid rgba(90,200,255,.4);border-radius:7px;padding:4px 10px;font-size:10.5px;letter-spacing:1.5px;background:rgba(3,14,22,.7)}
  #jarvis-net button:hover{color:#fff;border-color:rgba(140,220,255,.9)}
  #jarvis-net .jn-side{position:absolute;left:0;top:52px;bottom:14px;width:290px;transform:translateX(-310px);transition:transform .25s ease;
    background:rgba(3,12,20,.88);border:1px solid rgba(90,200,255,.28);border-left:0;border-radius:0 14px 14px 0;overflow:auto;padding:10px 12px;backdrop-filter:blur(6px)}
  #jarvis-net.menu .jn-side{transform:none}
  #jarvis-net .jn-side input{all:unset;box-sizing:border-box;width:100%;border:1px solid rgba(90,200,255,.3);border-radius:7px;padding:5px 8px;color:#dff7ff;font-size:11.5px;margin-bottom:6px}
  #jarvis-net h5{margin:12px 0 4px;font-size:9.5px;letter-spacing:2px;color:#7fdcff;font-weight:600;display:flex;justify-content:space-between}
  #jarvis-net .jn-it{display:flex;gap:8px;align-items:center;padding:5px 6px;border-radius:7px;cursor:pointer}
  #jarvis-net .jn-it:hover,#jarvis-net .jn-it.sel{background:rgba(60,160,220,.14)}
  #jarvis-net .jn-dot{flex:none;width:8px;height:8px;border-radius:50%;background:#56606a}
  #jarvis-net .jn-it b{color:#e9fbff;font-weight:600;font-size:12px}
  #jarvis-net .jn-it small{display:block;color:#7fb2c4;font-size:10px}
  #jarvis-net .jn-it .jn-t{margin-left:auto;font-size:10.5px;font-variant-numeric:tabular-nums}
  #jarvis-net .jn-det{position:absolute;right:14px;top:52px;bottom:14px;width:340px;display:none;background:rgba(3,12,20,.9);border:1px solid rgba(90,200,255,.3);
    border-radius:14px;overflow:auto;padding:14px 16px;backdrop-filter:blur(6px);user-select:text}
  #jarvis-net .jn-det.on{display:block}
  #jarvis-net .jn-det h3{margin:0;font-size:16px;letter-spacing:2px;color:#e9fbff}
  #jarvis-net .jn-det .jn-sub{color:#8fc9dd;font-size:11px;margin:2px 0 8px}
  #jarvis-net .jn-bar{margin:6px 0}
  #jarvis-net .jn-bar span{display:flex;justify-content:space-between;font-size:10.5px;color:#9fd6e8;letter-spacing:.5px}
  #jarvis-net .jn-bar i{display:block;height:5px;border-radius:3px;background:rgba(90,200,255,.15);margin-top:3px;overflow:hidden}
  #jarvis-net .jn-bar i b{display:block;height:100%;border-radius:3px}
  #jarvis-net table{width:100%;border-collapse:collapse;font-size:11px}
  #jarvis-net td{padding:3px 4px;border-bottom:1px solid rgba(90,200,255,.08);vertical-align:top}
  #jarvis-net td:first-child{color:#7fb2c4;white-space:nowrap;width:1%}
  #jarvis-net .mac{font-family:Consolas,"Cascadia Mono",monospace;color:#bfefff;cursor:copy}
  #jarvis-net .jn-help{position:absolute;left:50%;bottom:14px;transform:translateX(-50%);font-size:10.5px;color:#6fa9bd;letter-spacing:1px;pointer-events:none;text-align:center}
  #jarvis-net .jn-tab{position:absolute;left:0;top:50%;transform:translateY(-50%);writing-mode:vertical-rl;padding:10px 5px;border-left:0;border-radius:0 8px 8px 0}
  #jarvis-net.menu .jn-tab{display:none}
  #jarvis-net svg.spark{width:100%;height:34px;display:block;margin-top:4px}
  #jarvis-net.mini{inset:auto;right:12px;bottom:calc(12px + env(safe-area-inset-bottom,0px));width:auto;height:auto;background:none;display:none}
  #jarvis-net.mini.on{display:block}
  #jarvis-net.mini>*:not(.jn-restore){display:none!important}
  #jarvis-net .jn-restore{display:none}
  #jarvis-net.mini .jn-restore{display:block;padding:10px 14px;font-size:11px;box-shadow:0 6px 24px rgba(0,0,0,.55)}
  @media (max-width:900px){#jarvis-net .jn-top{flex-wrap:wrap;gap:8px;padding:calc(10px + env(safe-area-inset-top,0px)) 12px 10px}}
  #jarvis-net .jn-det{background-image:repeating-linear-gradient(0deg,rgba(127,220,255,.022) 0 1px,transparent 1px 3px);box-shadow:0 0 0 1px rgba(90,200,255,.08),0 0 30px rgba(40,160,255,.12) inset}
  #jarvis-net .jn-det h3{text-shadow:0 0 10px rgba(127,220,255,.55)}
  #jarvis-net .jn-chip{white-space:nowrap;font-size:10.5px;letter-spacing:1.5px;padding:4px 10px;border-radius:7px;border:1px solid rgba(70,255,170,.45);color:#7dffc4;cursor:pointer;background:rgba(3,22,16,.6)}
  #jarvis-net .jn-chip.warn{border-color:rgba(255,190,80,.6);color:#ffd27a;background:rgba(30,20,3,.6);animation:jnblink 1.6s ease-in-out infinite}
  #jarvis-net .jn-chip.crit{border-color:rgba(255,80,80,.75);color:#ff9d9d;background:rgba(34,6,6,.65);animation:jnblink .9s ease-in-out infinite}
  @keyframes jnblink{50%{box-shadow:0 0 14px currentColor}}
  #jarvis-net .jn-log{position:absolute;left:14px;bottom:36px;width:min(460px,44vw);max-height:34vh;overflow:auto;display:none;background:rgba(3,12,20,.9);border:1px solid rgba(90,200,255,.3);
    border-radius:12px;padding:8px 10px;font:11px/1.45 Consolas,"Cascadia Mono",monospace;backdrop-filter:blur(6px);user-select:text}
  #jarvis-net.log .jn-log{display:block}
  #jarvis-net .jn-log div{padding:2px 0;border-bottom:1px solid rgba(90,200,255,.06)}
  #jarvis-net .jn-log time{color:#5f93a6;margin-right:8px}
  #jarvis-net .lv-new{color:#ffd27a}#jarvis-net .lv-warn{color:#ffb35c}#jarvis-net .lv-crit{color:#ff8080}#jarvis-net .lv-action{color:#7dffc4}#jarvis-net .lv-info{color:#9fd6e8}
  #jarvis-net .jn-alert{position:absolute;left:50%;top:58px;transform:translateX(-50%);display:flex;flex-direction:column;gap:6px;align-items:center;pointer-events:none;z-index:3}
  #jarvis-net .jn-alert div{pointer-events:auto;cursor:pointer;max-width:min(640px,80vw);padding:8px 16px;border-radius:10px;font-size:12px;letter-spacing:.6px;background:rgba(18,14,3,.92);
    border:1px solid rgba(255,200,90,.7);color:#ffe2a3;box-shadow:0 0 24px rgba(255,190,80,.25);animation:jnin .35s ease-out}
  #jarvis-net .jn-alert div.crit,#jarvis-net .jn-alert div.warn{background:rgba(26,6,6,.92);border-color:rgba(255,90,90,.75);color:#ffc0c0;box-shadow:0 0 24px rgba(255,80,80,.3)}
  #jarvis-net .jn-alert div.action,#jarvis-net .jn-alert div.info{background:rgba(3,20,16,.92);border-color:rgba(70,255,170,.6);color:#c4ffe6;box-shadow:0 0 24px rgba(70,255,170,.2)}
  @keyframes jnin{from{opacity:0;transform:translateY(-10px) scale(.97)}}
  #jarvis-net .jn-gauges{display:flex;gap:4px;justify-content:space-around;margin:10px 0 4px}
  #jarvis-net .jn-g{width:72px;text-align:center;font-size:9px;letter-spacing:1.5px;color:#7fb2c4}
  #jarvis-net .jn-g svg{width:72px;height:72px;display:block}
  #jarvis-net .jn-pw{display:flex;flex-wrap:wrap;gap:6px;margin:6px 0}
  #jarvis-net .jn-pw button.high{border-color:rgba(255,90,90,.55);color:#ff9d9d}
  #jarvis-net .jn-pw button.high:hover{background:rgba(80,10,10,.6);color:#fff}
  #jarvis-net .jn-pw button.mid{border-color:rgba(255,190,80,.55);color:#ffd27a}
  #jarvis-net .jn-pw button.go{border-color:rgba(70,255,170,.55);color:#7dffc4}
  #jarvis-net .jn-modal{position:absolute;inset:0;display:none;align-items:center;justify-content:center;background:rgba(0,4,8,.6);z-index:5;backdrop-filter:blur(2px)}
  #jarvis-net .jn-modal.on{display:flex}
  #jarvis-net .jn-box{width:min(460px,90vw);background:rgba(8,6,10,.96);border:1px solid rgba(255,90,90,.65);border-radius:14px;padding:18px 20px;box-shadow:0 0 40px rgba(255,60,60,.25)}
  #jarvis-net .jn-box.low{border-color:rgba(90,200,255,.6);box-shadow:0 0 40px rgba(60,160,255,.25)}
  #jarvis-net .jn-box h4{margin:0 0 4px;font-size:15px;letter-spacing:2.5px;color:#fff}
  #jarvis-net .jn-box p{color:#e8cfcf;font-size:12px;line-height:1.5;margin:8px 0}
  #jarvis-net .jn-box.low p{color:#cfe8f2}
  #jarvis-net .jn-box input{all:unset;box-sizing:border-box;width:100%;border:1px solid rgba(255,120,120,.5);border-radius:8px;padding:7px 10px;color:#fff;font:600 13px Consolas,monospace;letter-spacing:2px;margin:6px 0 10px}
  #jarvis-net .jn-box .row{display:flex;gap:8px;justify-content:flex-end}
  #jarvis-net .jn-box button[disabled]{opacity:.35;cursor:not-allowed}
  #jarvis-net .jn-badge{font-size:8.5px;letter-spacing:1px;padding:1px 5px;border-radius:4px;background:rgba(255,190,80,.18);color:#ffd27a;margin-left:6px;vertical-align:1px}
  #jarvis-net .jn-boot{position:absolute;left:50%;top:42%;transform:translate(-50%,-50%);font:12px/1.9 Consolas,"Cascadia Mono",monospace;color:#8fe3ff;letter-spacing:2.5px;
    pointer-events:none;text-shadow:0 0 10px rgba(90,200,255,.9);transition:opacity .8s;white-space:pre;text-align:left}
  #jarvis-net details summary{cursor:pointer;color:#9fd6e8;font-size:10.5px;margin:4px 0}
  #jarvis-net .ok{color:#7dffc4}#jarvis-net .wn{color:#ffd27a}`;

  let root, cv, ctx, side, det, stat, help, W = 0, H = 0, dpr = 1, open = false, raf = 0, last = 0;
  let SYS = null, nodes = [], edges = [], byKey = {}, sel = null, hover = null, filter = '', admin = false, msg = '';
  let CTL = {}, DEV = {}, EVS = [], lastEv = null, alertBox, logBox, modal, boot, flash = {}, GD = {};
  const cam = {yaw: 0.65, pitch: 0.42, dist: 21, t: [0, -0.3, 0], goal: null, idle: 0};
  const stars = Array.from({length: 420}, () => { const u = Math.random() * 2 - 1, a = Math.random() * Math.PI * 2, r = Math.sqrt(1 - u * u);
    return [Math.cos(a) * r * 60, u * 60, Math.sin(a) * r * 60, Math.random()]; });

  function build() {
    if (root) return;
    const st = document.createElement('style'); st.textContent = css; document.head.appendChild(st);
    root = document.createElement('div'); root.id = 'jarvis-net';
    root.innerHTML = '<canvas></canvas><div class="jn-top"><button class="jn-menu" title="All systems">&#9776; SYSTEMS</button>' +
      '<span class="jn-title">JARVIS · NETWORK</span><span class="jn-stat"></span><span class="jn-chip" title="Alerts - click for the event log">◉ SYSTEMS NOMINAL</span>' +
      '<button class="jn-evb" title="Everything Jarvis noticed: new devices, alerts, power commands">◎ EVENTS</button>' +
      '<button class="jn-kage" title="Your guardian ninja: who knocks, new devices, blocks, threat scroll">影 GUARDIAN</button>' +
      '<button class="jn-cams" title="Camera hub: your camera consoles">◉ CAMERAS</button><button class="jn-rescan">RESCAN</button>' +
      '<button class="jn-home" title="Back to the whole map">RESET VIEW</button><button class="jn-min" title="Minimize - keep the map in a small tab">&#8212; MINIMIZE</button><button class="jn-x" title="Close (Esc)">&#215; CLOSE</button></div>' +
      '<div class="jn-side"><input class="jn-q" placeholder="Find a system, IP or MAC..."><div class="jn-list"></div></div>' +
      '<button class="jn-tab">&#9776; SYSTEMS</button><div class="jn-det"></div>' +
      '<div class="jn-log"></div><div class="jn-alert"></div><div class="jn-modal"></div><div class="jn-boot"></div>' +
      '<button class="jn-restore" title="Show the map again">&#9635; MAP</button><div class="jn-help">DRAG TO TURN · SCROLL OR PINCH TO ZOOM · CLICK ANYTHING FOR DETAILS · ESC TO CLOSE</div>';
    document.body.appendChild(root);
    cv = root.querySelector('canvas'); ctx = cv.getContext('2d'); side = root.querySelector('.jn-list'); det = root.querySelector('.jn-det');
    stat = root.querySelector('.jn-stat'); help = root.querySelector('.jn-help');
    const toggleMenu = () => { root.classList.toggle('menu'); renderList(); };
    root.querySelector('.jn-menu').onclick = toggleMenu; root.querySelector('.jn-tab').onclick = toggleMenu;
    root.querySelector('.jn-x').onclick = close;
    root.querySelector('.jn-min').onclick = minimize; root.querySelector('.jn-restore').onclick = restore;
    root.querySelector('.jn-home').onclick = () => { select(null); cam.goal = {t: [0, -0.3, 0], dist: 21}; };
    root.querySelector('.jn-rescan').onclick = () => act('rescan');
    const kage = document.createElement('script'); kage.src = '/hud/ninja.js?v=' + Date.now();
    kage.onload = () => { if (SYS) window.JarvisNinja.update(SYS.guardian, SYS.admin); }; document.head.appendChild(kage);
    root.querySelector('.jn-kage').onclick = () => window.JarvisNinja && window.JarvisNinja.toggle();
    root.querySelector('.jn-cams').onclick = () => window.JarvisNinja && window.JarvisNinja.cams();
    root.querySelector('.jn-q').oninput = e => { filter = e.target.value.toLowerCase(); renderList(); };
    side.onclick = e => { const it = e.target.closest('[data-k]'); if (it) focus(byKey[it.dataset.k]); };
    det.onclick = e => {
      const m = e.target.closest('.mac'); if (m) { navigator.clipboard && navigator.clipboard.writeText(m.textContent); m.style.color = '#45f0a0'; setTimeout(() => m.style.color = '', 700); }
      const b = e.target.closest('button[data-a]'); if (!b) return;
      const a = b.dataset.a;
      if (a === 'power') askPower(b.dataset.k, b.dataset.p);
      else if (a === 'ask') askJarvis(b.dataset.q);
      else if (a === 'name') askName(b.dataset.m, b.dataset.cur || '');
      else if (a === 'probe') post('probe', {mac: b.dataset.m});
      else if (a === 'home') homeDialog();
      else if (a === 'kage') window.JarvisNinja && window.JarvisNinja.toggle(true);
      else if (a === 'cams') window.JarvisNinja && window.JarvisNinja.cams();
      else act(a, b.dataset.n);
    };
    const toggleLog = () => { root.classList.toggle('log'); renderLog(); };
    root.querySelector('.jn-evb').onclick = toggleLog; root.querySelector('.jn-chip').onclick = toggleLog;
    alertBox = root.querySelector('.jn-alert'); logBox = root.querySelector('.jn-log'); modal = root.querySelector('.jn-modal'); boot = root.querySelector('.jn-boot');
    alertBox.onclick = e => { const d = e.target.closest('div'); if (!d) return; const n = d.dataset.mac && nodes.find(x => x.f && x.f.mac === d.dataset.mac); if (n) focus(n); d.remove(); };
    modal.onclick = e => { if (e.target === modal) modal.classList.remove('on'); };
    addEventListener('keydown', e => { if (!open) return; if (e.key === 'Escape') { if (modal.classList.contains('on')) modal.classList.remove('on'); else if (sel) select(null); else close(); e.stopPropagation(); } }, true);
    addEventListener('resize', size);
    input();
  }

  // ------------------------------------------------------------------ data -> nodes
  const OUI = {'d4:f5:47': 'Google', '00:02:c9': 'Mellanox', 'bc:24:11': 'Proxmox virtual NIC', '00:1b:21': 'Intel', '78:6d:eb': 'GE Lighting'};
  const vendor = mac => { if (!mac) return ''; const dv = DEV[mac]; if (dv && dv.vendor) return dv.vendor; const o = OUI[mac.slice(0, 8)]; if (o) return o;
    return parseInt(mac[1], 16) & 2 ? 'private (randomised) address - usually a phone, tablet or watch' : ''; };
  function devKind(f) {
    const w = ((DEV[f.mac || 'ip:' + f.ip] || {}).what || '').toLowerCase();
    if (/cast|nest/.test(w)) return 'speaker'; if (/tv/.test(w)) return 'tv'; if (/router|mesh|network equipment|smart-home hub/.test(w)) return 'router';
    if (/smart-home device/.test(w)) return 'bulb'; if (/iphone|phone/.test(w)) return 'phone'; if (/windows computer/.test(w)) return 'tower';
    if (/printer/.test(w)) return 'printer'; if (/camera/.test(w)) return 'camera';
    const n = ((f.name || '') + ' ' + (f.dns || '')).toLowerCase(), v = vendor(f.mac);
    if (/nest|speaker|echo|sonos|homepod|google-home/.test(n)) return 'speaker';
    if (/light|bulb|lamp|hue|lifx|gelight/.test(n)) return 'bulb';
    if (/samsung|tv|roku|chromecast|firetv|appletv|lg-|bravia|vizio/.test(n)) return 'tv';
    if (/iphone|ipad|android|pixel|galaxy|phone|watch|wlan0/.test(n) || /private/.test(v)) return 'phone';
    if (/hub|bridge|starling/.test(n)) return 'router';
    if (/laptop|book/.test(n)) return 'laptop';
    return 'star';
  }
  const byKeyIn = (arr, k) => arr.some(n => n.key === k);
  const clean = s => String(s || '').replace(/\s*\(.*$/, '').trim();
  const paren = s => (String(s || '').match(/\((.*)\)/) || [])[1] || '';
  function rebuild(d) {
    SYS = d; admin = !!d.admin; CTL = d.controls || {}; DEV = d.devices || {}; EVS = d.events || [];
    newEvents();
    const tel = (d.telemetry && d.telemetry.nodes) || {}, T = {};
    Object.keys(tel).forEach(k => T[k.toLowerCase()] = tel[k]);
    const sysBy = {}; d.systems.forEach(s => sysBy[s.name.toLowerCase()] = s);
    const keep = {}; nodes.forEach(n => keep[n.key] = n);
    const out = [], add = n => { const o = keep[n.key]; if (o) { n.spin = o.spin; n.p = o.p; n.sp = o.sp; } else n.spin = Math.random() * 6; out.push(n); return n; };
    add({key: 'jarvis-core', name: 'JARVIS', kind: 'jarvis', model: 'head', sub: 'Assistant · the brain', online: true});
    GD = d.guardian || {}; const wn = GD.wan || {};
    if (d.home) setHome(d.home);
    add({key: 'building', name: 'HOME' + (HOME.label ? ' · ' + HOME.label.toUpperCase() : ''), kind: 'building', model: 'home', online: true,
         sub: (HOME_NAMES[HOME.type] || 'Home') + (HOME.type === 'apartment' || HOME.type === 'office' ? ' · ' + HOME.levels + ' floors · you are on floor ' + HOME.floor : '') +
              (HOME.footprint ? ' · outline from OpenStreetMap' : '')});
    add({key: 'internet', name: 'Internet', kind: 'internet', model: 'globe', sub: 'Through your internet provider', online: true});
    if (window.JarvisNinja) window.JarvisNinja.update(GD, d.admin);
    if (GD.name) root.querySelector('.jn-kage').textContent = '影 ' + GD.name.toUpperCase();
    const seen = new Set(), agoS = t => t < 3600 ? Math.max(1, Math.round(t / 60)) + ' MIN' : t < 172800 ? Math.round(t / 3600) + ' H' : Math.round(t / 86400) + ' DAYS';
    const pveT = T[String((d.telemetry || {}).pve_host || '').toLowerCase()];
    d.found.forEach(f => {
      const name = clean(f.name) || f.dns || f.ip, lname = name.toLowerCase();
      let kind, mdl, t0 = null;
      if (f.kind === 'router') { kind = 'router'; mdl = 'router'; t0 = T.router; }
      else if (f.kind === 'host') { kind = 'host'; mdl = 'host'; t0 = pveT; }
      else if (f.kind === 'self') { kind = 'vm-jarvis'; mdl = 'host'; t0 = T.self; }
      else if (f.kind === 'vm') { kind = /truenas|nas\b|storage/i.test(name) ? 'nas' : 'vm'; mdl = kind === 'nas' ? 'nas' : 'vm'; }
      else if (f.kind === 'lab') { const s = sysBy[(f.enrolled || '').toLowerCase()]; kind = 'computer';
        mdl = s && s.os === 'macos' ? 'imac' : /port|laptop|book/i.test(name + paren(f.name)) ? 'laptop' : 'tower'; }
      else { kind = 'device'; mdl = devKind(f); }
      const key = kind === 'device' ? 'ip:' + (f.ip || f.mac) : kind === 'router' || kind === 'vm-jarvis' ? 'k:' + kind : 'n:' + lname;
      if (seen.has(key)) return; seen.add(key);
      const s = f.enrolled ? sysBy[f.enrolled.toLowerCase()] : sysBy[lname];
      const t = t0 || T[lname] || (s && T[s.name.toLowerCase()]);
      const dk = f.mac || 'ip:' + f.ip, dv = DEV[dk] || {};
      add({key, dk, name: kind === 'vm-jarvis' ? 'JARVIS SERVER' : kind === 'router' && !f.name ? 'ROUTER' : (s ? s.name : kind === 'device' && dv.name && !/^\s*$/.test(dv.name) ? clean(dv.name) : name), kind, model: mdl, f, s, t, dv,
           sub: (paren(f.name) || (f.vmid ? 'VM ' + f.vmid : kind === 'device' ? dv.what || '' : '')) + (f.kind === 'lab' && f.up === false ? ' · OFFLINE' + (f.last ? ' · LAST SEEN ' + agoS(Date.now() / 1000 - f.last) + ' AGO' : '') : ''),
           isNew: !dv.seed && dv.first && Date.now() / 1000 - dv.first < 86400,
           online: s ? s.online : f.up !== false && (!t || t.live.running !== false), hands: !!s});
    });
    // the assistant's own server and the router are always on the map, even when network scanning is off
    if (!byKeyIn(out, 'k:vm-jarvis') && T.self) add({key: 'k:vm-jarvis', name: 'JARVIS SERVER', kind: 'vm-jarvis', model: 'host', t: T.self, online: true, sub: 'Where your assistant runs'});
    if (!byKeyIn(out, 'k:router') && T.router) add({key: 'k:router', name: 'ROUTER', kind: 'router', model: 'router', t: T.router, online: true, sub: 'Your router'});
    d.systems.forEach(s => {                                   // connected computers the scan didn't see (offline, other network)
      if (out.some(n => n.s === s)) return;
      add({key: 'n:' + s.name.toLowerCase(), name: s.name, kind: 'computer', model: s.os === 'macos' ? 'imac' : /port|laptop|book/i.test(s.name) ? 'laptop' : 'tower',
           s, t: T[s.name.toLowerCase()], online: s.online, hands: true, sub: ({windows: 'Windows', macos: 'Mac', linux: 'Linux'})[s.os] || s.os});
    });
    d.pending.forEach(p => add({key: 'p:' + p.name, name: p.name, kind: 'pending', model: /mac/.test(p.os) ? 'imac' : 'laptop', pend: p, online: false,
                                sub: 'WAITING FOR YOUR OK · asked ' + p.asked}));
    nodes = out; byKey = {}; nodes.forEach(n => byKey[n.key] = n);
    layout(); link();
    // keep the selection across refreshes; an approved request ('p:NAME') becomes its computer ('n:name'),
    // and the details panel is always redrawn, so a stale APPROVE button never stays on screen
    if (sel) { const k = sel.key; sel = byKey[k] || (k.startsWith('p:') ? byKey['n:' + k.slice(2).toLowerCase()] : null) || null; }
    renderList(); renderDetails();
    const on = d.systems.filter(s => s.online).length;
    stat.textContent = `${d.systems.length ? on + '/' + d.systems.length + ' CONNECTED ONLINE · ' : ''}${nodes.length - 3} ON THE MAP ·` +
      (msg || (d.scan_error ? 'SCAN: ' + d.scan_error : 'CHECKED ' + (d.scanned == null ? '-' : d.scanned < 60 ? 'JUST NOW' : Math.round(d.scanned / 60) + ' MIN AGO'))) +
      (d.pending.length ? ` · ${d.pending.length} WAITING FOR YOUR OK` : '');
    root.querySelector('.jn-rescan').style.display = admin ? '' : 'none';
    // status chip: hot parts, lab machines that are down, recent warnings
    const probs = [];
    nodes.forEach(n => { const tt = temps(n);
      if (n.online && ((tt.cpu || 0) >= 85 || (tt.gpu || 0) >= 83 || (L(n).hottest_disk || 0) >= 50 || (L(n).nvme_temp || 0) >= 70)) probs.push(n.name + ' hot');
      if (!n.online && /^(host|router|nas|vm-jarvis)$/.test(n.kind)) probs.push(n.name + ' down'); });
    const crit = nodes.some(n => n.online && ((temps(n).cpu || 0) >= 95 || (temps(n).gpu || 0) >= 90)) || probs.some(p => / down$/.test(p));
    const chip = root.querySelector('.jn-chip');
    chip.className = 'jn-chip' + (probs.length ? crit ? ' crit' : ' warn' : '');
    chip.textContent = probs.length ? `▲ ${probs.length} ALERT${probs.length > 1 ? 'S' : ''}: ${probs.slice(0, 2).join(' · ').toUpperCase()}` : '◉ ALL SYSTEMS NOMINAL';
    chip.title = probs.join('\n') || 'Nothing needs attention. Click for the event log.';
    renderLog();
  }
  // ------------------------------------------------------------------ events: toasts + log
  const clock = t => new Date(t * 1000).toLocaleTimeString([], {hour: '2-digit', minute: '2-digit'});
  function newEvents() {
    if (lastEv == null) { lastEv = EVS.length ? EVS[EVS.length - 1].t : 0; return; }      // first load: no toasts for old news
    EVS.filter(e => e.t > lastEv).forEach(e => {
      const mac = ((e.key || '').match(/^(?:new|id|off|on|rp):(.*)$/) || [])[1];
      if (mac) flash[mac] = performance.now();
      toast(e.text, e.level, mac);
    });
    if (EVS.length) lastEv = Math.max(lastEv, EVS[EVS.length - 1].t);
  }
  function toast(text, level, mac) {
    if (!alertBox) return;
    const d = document.createElement('div'); d.className = level || 'new'; if (mac) d.dataset.mac = mac;
    d.textContent = ({new: '◈ ', warn: '▲ ', crit: '▲ ', action: '⏻ ', info: '◉ '})[level || 'new'] + text;
    alertBox.prepend(d); while (alertBox.children.length > 3) alertBox.lastChild.remove();
    setTimeout(() => d.remove(), level === 'crit' ? 30000 : 12000);
  }
  function renderLog() {
    if (!logBox || !root.classList.contains('log')) return;
    logBox.innerHTML = '<h5><span>EVENT LOG</span><span>' + EVS.length + '</span></h5>' + (EVS.slice().reverse().map(e =>
      `<div class="lv-${esc(e.level)}"><time>${clock(e.t)}</time>${esc(e.text)}</div>`).join('') || '<div>Nothing yet. New devices, alerts and power commands show up here.</div>');
  }
  async function post(path, body) {
    msg = 'WORKING...';
    try {
      const r = await fetch('/hud/systems/' + path, {method: 'POST', headers: {'Content-Type': 'application/json', Authorization: 'Bearer ' + tok()}, body: JSON.stringify(body)});
      const j = await r.json().catch(() => ({})); msg = ''; toast(j.message || (r.ok ? 'Done' : 'Failed (' + r.status + ')'), j.ok ? 'action' : 'warn');
      return j;
    } catch (e) { msg = ''; toast('Failed: ' + (e.message || e), 'warn'); }
    finally { setTimeout(poll, 1500); }
  }
  // ------------------------------------------------------------------ power (owner only; the server re-checks everything)
  function ctlFor(n) {
    if (!n) return null;
    const ks = [n.kind === 'router' && 'router', n.kind === 'host' && 'host:pve', n.f && clean(n.f.name).toLowerCase(), n.s && n.s.name.toLowerCase(), n.name.toLowerCase(), n.f && n.f.mac && 'mac:' + n.f.mac];
    for (const k of ks) if (k && CTL[k]) return [k, CTL[k]];
    return null;
  }
  function askPower(key, a) {
    const c = CTL[key]; if (!c) return;
    const x = c.actions.find(y => y.a === a); if (!x) return;
    const high = x.level === 'high';
    modal.innerHTML = `<div class="jn-box${high ? '' : ' low'}"><h4>${esc(x.label)} · ${esc(c.name)}</h4><div class="jn-sub">via ${esc(x.how)}</div>` +
      (x.warn ? `<p>⚠ ${esc(x.warn)}</p>` : '') +
      (high ? `<p>Type <b>${esc(c.name)}</b> to confirm:</p><input class="jn-cf" spellcheck="false" autocomplete="off">` : '<p>Send it now?</p>') +
      `<div class="row"><button class="jn-no">CANCEL</button><button class="jn-yes${high ? '' : ' go'}" ${high ? 'disabled' : ''}>${esc(x.label)}</button></div></div>`;
    modal.classList.add('on');
    const inp = modal.querySelector('.jn-cf'), yes = modal.querySelector('.jn-yes');
    if (inp) { inp.focus(); inp.oninput = () => yes.disabled = inp.value.trim().toLowerCase() !== c.name.toLowerCase();
      inp.onkeydown = e => { if (e.key === 'Enter' && !yes.disabled) yes.click(); }; }
    modal.querySelector('.jn-no').onclick = () => modal.classList.remove('on');
    yes.onclick = () => { modal.classList.remove('on'); post('power', {key, action: a, confirm: inp ? inp.value : ''}); };
  }
  function askName(mac, cur) {
    modal.innerHTML = `<div class="jn-box low"><h4>NAME THIS DEVICE</h4><div class="jn-sub">${esc(mac)} · ${esc(vendor(mac))}</div>` +
      `<p>What is it? (for example "Living room TV"). Leave empty to remove the name.</p><input class="jn-cf" maxlength="40" spellcheck="false" style="border-color:rgba(90,200,255,.5)">` +
      `<div class="row"><button class="jn-no">CANCEL</button><button class="jn-yes go">SAVE</button></div></div>`;
    modal.classList.add('on');
    const inp = modal.querySelector('.jn-cf'); inp.value = cur; inp.focus(); inp.select();
    const save = () => { modal.classList.remove('on'); post('name', {mac, label: inp.value}); };
    inp.onkeydown = e => { if (e.key === 'Enter') save(); };
    modal.querySelector('.jn-no').onclick = () => modal.classList.remove('on'); modal.querySelector('.jn-yes').onclick = save;
  }
  // ------------------------------------------------------------------ your home (owner only): type, floors, real outline
  async function homeApi(body) {
    const r = await fetch('/hud/home', {method: 'POST', headers: {'Content-Type': 'application/json', Authorization: 'Bearer ' + tok()}, body: JSON.stringify(body)});
    return r.json().catch(() => ({ok: false, message: 'Failed (' + r.status + ')'}));
  }
  function homeDialog() {
    const h = Object.assign({}, HOME), opt = Object.entries(HOME_NAMES).map(([k, v]) => `<option value="${k}"${k === h.type ? ' selected' : ''}>${v}</option>`).join('');
    modal.innerHTML = `<div class="jn-box low"><h4>YOUR HOME ON THE MAP</h4><div class="jn-sub">Only the shape is kept. Your address is never saved.</div>` +
      `<p>Type <select class="h-t">${opt}</select> &nbsp; Label <input class="h-l" maxlength="40" placeholder="e.g. your city" style="width:150px"></p>` +
      `<p class="h-fl">Floors <input class="h-v" type="number" min="1" max="80" style="width:60px"> &nbsp; You are on floor <input class="h-f" type="number" min="1" max="80" style="width:60px"></p>` +
      `<div class="jn-pw"><button class="h-d">⌖ GUESS MY CITY</button></div>` +
      `<p>Optional: type your address to draw your real building from OpenStreetMap (sent to OpenStreetMap once, never stored):</p>` +
      `<input class="jn-cf h-a" maxlength="200" spellcheck="false" autocomplete="off" placeholder="Street, number, city" style="border-color:rgba(90,200,255,.5)">` +
      `<div class="jn-pw"><button class="h-o">⌂ FIND MY BUILDING</button><button class="h-c">✕ NO OUTLINE</button></div><div class="jn-sub h-m"></div>` +
      `<div class="row"><button class="jn-no">CANCEL</button><button class="jn-yes go">SAVE</button></div></div>`;
    modal.classList.add('on');
    const $ = s => modal.querySelector(s), m = $('.h-m');
    $('.h-l').value = h.label || ''; $('.h-v').value = h.levels || 1; $('.h-f').value = h.floor || 1;
    const showFl = () => { $('.h-fl').style.opacity = /apartment|office/.test($('.h-t').value) || h.footprint ? 1 : 0.5; };
    $('.h-t').onchange = showFl; showFl();
    $('.h-d').onclick = async () => { m.textContent = 'Looking...'; const j = await homeApi({action: 'detect'}); m.textContent = j.message || '';
      if (j.ok && j.label) $('.h-l').value = j.city || j.label; };
    $('.h-o').onclick = async () => { m.textContent = 'Asking OpenStreetMap...'; const j = await homeApi({action: 'lookup', address: $('.h-a').value});
      $('.h-a').value = ''; m.textContent = j.message || '';
      if (j.ok) { h.footprint = j.footprint; $('.h-t').value = j.type; $('.h-v').value = j.levels; showFl(); } };
    $('.h-c').onclick = () => { h.footprint = null; m.textContent = 'The outline will be removed when you save.'; };
    $('.jn-no').onclick = () => modal.classList.remove('on');
    $('.jn-yes').onclick = async () => {
      const j = await homeApi({action: 'save', type: $('.h-t').value, label: $('.h-l').value, levels: +$('.h-v').value || 1, floor: +$('.h-f').value || 1, footprint: h.footprint});
      if (j.ok) { modal.classList.remove('on'); setHome(j.home); toast(j.message, 'action'); poll(); } else m.textContent = j.message || 'Failed';
    };
  }
  function askJarvis(q) {
    const box = document.querySelector('#chat-input');
    if (!box) { toast('Open a chat first, then press it again.', 'warn'); return; }
    minimize(); box.focus();
    if (box.isContentEditable) { document.execCommand('selectAll', false); document.execCommand('insertText', false, q); }
    else { const set = Object.getOwnPropertyDescriptor(HTMLTextAreaElement.prototype, 'value').set; set.call(box, q); box.dispatchEvent(new Event('input', {bubbles: true})); }
    toast('Request written in the chat box. Read it, then press Enter to send.', 'info');
  }
  function layout() {
    const host = nodes.find(n => n.kind === 'host'), router = nodes.find(n => n.kind === 'router');
    const P = (n, p, size) => { n.goalP = p; if (!n.p) n.p = p.slice(); n.size = size; };
    P(byKey['jarvis-core'], [0, 1.5, 0], 1.35);
    const hp = [0, -2.4, 0]; if (host) P(host, hp, 1.2);
    const rp = [8.0, -2.2, 0.2]; if (router) P(router, rp, 1.0);
    P(byKey.building, [10.6, 0.6, 3.8], 1.5);
    P(byKey.internet, [13.6, 4.6, 5.6], 0.95);
    const vms = nodes.filter(n => /^(vm|nas|vm-jarvis)$/.test(n.kind));
    vms.forEach((n, i) => { const a = i / vms.length * Math.PI * 2 + 0.3; P(n, [hp[0] + Math.cos(a) * 3.9, hp[1] - 0.5 + Math.sin(i * 1.7) * 0.6, hp[2] + Math.sin(a) * 3.9], n.kind === 'nas' ? 0.95 : 0.8); });
    const pcs = nodes.filter(n => n.kind === 'computer');
    pcs.forEach((n, i) => { const a = Math.PI * (0.62 + 0.9 * (pcs.length === 1 ? 0.5 : i / (pcs.length - 1))); P(n, [Math.cos(a) * 7, 2.4 + (i % 2) * 1.1, Math.sin(a) * 7], 1.0); });
    nodes.filter(n => n.kind === 'pending').forEach((n, i) => P(n, [-2.8 - i * 1.5, 3.6, 0.8], 0.9));
    const devs = nodes.filter(n => n.kind === 'device'), N = devs.length;
    devs.forEach((n, i) => {                               // a loose shell of small stars around the router (fibonacci sphere)
      const y = 1 - (i + 0.5) / N * 2, r = Math.sqrt(1 - y * y), a = i * 2.39996;
      P(n, [rp[0] * 0.4 + Math.cos(a) * r * 13, y * 5.5 + 0.8, rp[2] * 0.3 + Math.sin(a) * r * 13], 0.6);
    });
  }
  function link() {
    const E = [], host = nodes.find(n => n.kind === 'host'), router = nodes.find(n => n.kind === 'router'), j = byKey['jarvis-core'];
    const wn = GD.wan || {};
    E.push({a: byKey.building, b: byKey.internet, k: 'isp', lbl: 'INTERNET'});
    if (router) { E.push({a: router, b: byKey.building, k: 'wan', lbl: 'WAN' + (wn.speed ? ' · ' + wn.speed : ''), w: 1.6});
      if (host) E.push({a: router, b: host, k: 'lan', w: 2.4, lbl: wn.lan_speed || 'LAN'});
      nodes.forEach(n => { if (n.kind === 'device' || n.kind === 'computer') E.push({a: router, b: n, k: n.kind === 'device' ? 'dev' : 'lan', lbl: linkOf(n)}); }); }
    if (host) nodes.forEach(n => { if (/^(vm|nas)$/.test(n.kind) || (n.kind === 'vm-jarvis' && n.f && n.f.vmid)) E.push({a: host, b: n, k: 'host'}); });
    const hostless = nodes.filter(n => /^(vm|nas|vm-jarvis)$/.test(n.kind) && !(host && (n.kind !== 'vm-jarvis' || (n.f && n.f.vmid))));
    if (router) hostless.forEach(n => E.push({a: router, b: n, k: 'lan', lbl: linkOf(n)}));
    const jv = nodes.find(n => n.kind === 'vm-jarvis'); if (jv) E.push({a: j, b: jv, k: 'self'});
    nodes.forEach(n => { if (n.hands) E.push({a: j, b: n, k: 'hands', on: n.online}); if (n.kind === 'pending') E.push({a: j, b: n, k: 'wait'}); });
    E.forEach(e => e.ph = Math.random());
    edges = E;
  }

  // how a machine is connected: its own network card when Hands reports it, else a good guess
  function linkOf(n) {
    const inv = (n.t && n.t.inv) || {}, ip = n.f && n.f.ip, nics = inv.nics || [];
    const nic = nics.find(x => ip && String(x.ip || '').includes(ip)) || nics.find(x => x.up !== false && (x.ip || x.speed));
    const txt = nic ? [nic.name, nic.model, nic.desc].join(' ') : '';
    if (/wi-?fi|wireless|wlan|802\.11|airport/i.test(txt)) return 'WI-FI';
    if (nic && nic.speed) { const m = String(nic.speed).match(/([\d.]+)\s*(G|M)/i), v = m ? +m[1] * (/g/i.test(m[2]) ? 1000 : 1) : +nic.speed;
      if (v) return (v >= 1000 ? v / 1000 + ' Gb' : v + ' Mb') + ' WIRED'; }
    if (/laptop|book/i.test(n.name)) return 'WI-FI';
    if (n.kind === 'device' && n.f && n.f.mac && parseInt(n.f.mac[1], 16) & 2) return 'WI-FI';
    if (n.kind === 'device' && /phone|speaker|bulb/.test(n.model)) return 'WI-FI';
    return '';
  }
  // ------------------------------------------------------------------ live numbers
  const L = n => (n.t && n.t.live) || {};
  function temps(n) {
    const l = L(n), g = (l.gpus || []).find(x => x.temp != null);
    return {cpu: l.cpu_temp, gpu: l.gpu_temp != null ? l.gpu_temp : g && g.temp, disk: l.hottest_disk || l.nvme_temp};
  }
  function hot(n) { const t = temps(n); return Math.max(t.cpu || 0, t.gpu || 0, t.disk ? t.disk - 10 : 0) || null; }
  function liveLine(n) {
    const l = L(n), t = temps(n), p = [];
    if (t.cpu != null) p.push('CPU ' + Math.round(t.cpu) + '°');
    if (t.gpu != null) p.push('GPU ' + Math.round(t.gpu) + '°');
    if (l.cpu_pct != null) p.push(Math.round(l.cpu_pct) + '% load');
    if (l.mem_pct != null) p.push('RAM ' + Math.round(l.mem_pct) + '%');
    if (l.battery != null) p.push('🔋' + l.battery + '%');
    if (l.running === false) p.push('stopped');
    return p.join(' · ');
  }
  function colorOf(n) {
    if (n.kind === 'pending') return COL.wait;
    if (!n.online) return COL.off;
    let c = n.kind === 'vm-jarvis' ? COL.jarvis : n.kind === 'computer' ? (n.hands ? COL.computer : COL.host) : COL[n.kind] || COL.vm;
    const h = hot(n); if (h && h >= 80) c = mix(c, [255, 70, 70], Math.min(1, (h - 78) / 10));
    return c;
  }

  // ------------------------------------------------------------------ camera + projection
  let cy, sy, cpi, spi, foc;
  function setCam() { cy = Math.cos(cam.yaw); sy = Math.sin(cam.yaw); cpi = Math.cos(cam.pitch); spi = Math.sin(cam.pitch); foc = Math.min(W, H) * 0.95; }
  function proj(x, y, z, noT) {
    if (!noT) { x -= cam.t[0]; y -= cam.t[1]; z -= cam.t[2]; }
    const x1 = x * cy - z * sy, z1 = x * sy + z * cy, y1 = y * cpi - z1 * spi, z2 = y * spi + z1 * cpi + (noT ? 0 : cam.dist);
    if (z2 < 0.3) return null;
    const f = foc / z2; return [W / 2 + x1 * f, H / 2 - y1 * f, z2, f];
  }

  // ------------------------------------------------------------------ drawing
  function frame(now) {
    if (!open) return;
    raf = requestAnimationFrame(frame);
    const dt = Math.min(0.1, (now - (last || now)) / 1000), t = now / 1000; last = now;
    if (cv.width !== W * dpr) size();
    cam.idle += dt;
    if (cam.goal) { const k = Math.min(1, dt * 3.2); cam.t = mix(cam.t, cam.goal.t, k); cam.dist += (cam.goal.dist - cam.dist) * k;
      if (Math.abs(cam.goal.dist - cam.dist) < 0.02 && Math.hypot(...cam.t.map((v, i) => v - cam.goal.t[i])) < 0.01) cam.goal = null; }
    if (!reduce && cam.idle > 4 && !drag) cam.yaw += dt * (sel ? 0.035 : 0.06);
    if (sel && !cam.goal) cam.t = mix(cam.t, sel.p, Math.min(1, dt * 4));
    nodes.forEach(n => { if (n.goalP) n.p = mix(n.p, n.goalP, Math.min(1, dt * 2)); n.spin += dt * (n.kind === 'jarvis' ? 0.5 : n.online ? 0.25 : 0.05); });
    setCam();
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0); ctx.clearRect(0, 0, W, H);

    // star field (rotates with the camera, no zoom: far away)
    for (const s of stars) { const p = proj(s[0], s[1], s[2], true); if (!p) continue;
      ctx.fillStyle = rgba([170, 220, 255], 0.15 + 0.35 * s[3] * (0.6 + 0.4 * Math.sin(t * 0.7 + s[3] * 20))); ctx.fillRect(p[0], p[1], 1.2, 1.2); }
    // holographic floor under the host
    ctx.lineWidth = 1;
    for (let r = 1; r <= 5; r++) { ctx.strokeStyle = rgba([90, 200, 255], 0.05 + (r === 3 ? 0.03 : 0)); ctx.beginPath();
      for (let i = 0; i <= 64; i++) { const a = i / 64 * Math.PI * 2, p = proj(Math.cos(a) * r * 2.2, -3.4, Math.sin(a) * r * 2.2); if (!p) continue; i ? ctx.lineTo(p[0], p[1]) : ctx.moveTo(p[0], p[1]); }
      ctx.stroke(); }
    for (let i = 0; i < 12; i++) { const a = i / 12 * Math.PI * 2 + t * 0.02, p1 = proj(Math.cos(a) * 2.2, -3.4, Math.sin(a) * 2.2), p2 = proj(Math.cos(a) * 11, -3.4, Math.sin(a) * 11);
      if (p1 && p2) { ctx.strokeStyle = rgba([90, 200, 255], 0.04); ctx.beginPath(); ctx.moveTo(p1[0], p1[1]); ctx.lineTo(p2[0], p2[1]); ctx.stroke(); } }

    // radar sweep across the floor
    if (!reduce) { const sa = t * 0.55; for (let k = 0; k < 14; k++) { const a = sa - k * 0.035, p1 = proj(Math.cos(a) * 1.2, -3.4, Math.sin(a) * 1.2), p2 = proj(Math.cos(a) * 11, -3.4, Math.sin(a) * 11);
      if (p1 && p2) { ctx.strokeStyle = rgba([90, 220, 255], 0.16 * (1 - k / 14)); ctx.beginPath(); ctx.moveTo(p1[0], p1[1]); ctx.lineTo(p2[0], p2[1]); ctx.stroke(); } } }
    ctx.globalCompositeOperation = 'lighter';
    // synapses (edges) with travelling pulses
    for (const e of edges) {
      const a = proj(...e.a.p), b = proj(...e.b.p); if (!a || !b) continue;
      const focus = sel && (e.a === sel || e.b === sel), dim = sel && !focus ? 0.35 : 1;
      const kh = e.k === 'wan' && KAGE_HOT();
      const c = kh ? [255, 70, 80] : e.k === 'hands' ? (e.on ? [70, 255, 190] : [120, 130, 140]) : e.k === 'wait' ? COL.wait : e.k === 'wan' ? [255, 120, 120] : e.k === 'isp' ? [170, 190, 255] : e.k === 'dev' ? [140, 150, 255] : [90, 200, 255];
      const al = (e.k === 'dev' ? 0.07 : e.k === 'hands' ? 0.45 : e.k === 'wait' ? 0.5 : e.k === 'wan' ? 0.42 : 0.2) * dim * (focus ? 2 : 1);
      // curved like an axon: bend toward the centre
      const mx = (a[0] + b[0]) / 2 + (H / 2 - (a[1] + b[1]) / 2) * 0.08, my = (a[1] + b[1]) / 2 - Math.abs(a[0] - b[0]) * 0.06;
      e.sa = a; e.sb = b; e.smx = mx; e.smy = my; e.focus = focus;
      ctx.strokeStyle = rgba(c, al); ctx.lineWidth = (e.w || 1) * (e.k === 'hands' ? 1.6 : 1);
      if (e.k === 'wan' || e.k === 'wait') ctx.setLineDash([5, 6]);
      ctx.beginPath(); ctx.moveTo(a[0], a[1]); ctx.quadraticCurveTo(mx, my, b[0], b[1]); ctx.stroke(); ctx.setLineDash([]);
      const live = e.k === 'hands' ? e.on : e.k !== 'dev' && e.a.online && e.b.online;
      if (live && !reduce) {
        const n = e.k === 'hands' ? 3 : 1, sp = e.k === 'hands' ? 0.45 : 0.18;
        for (let i = 0; i < n; i++) {
          let u = (t * sp + e.ph + i / n) % 1; if (e.k === 'hands' && i % 2) u = 1 - u;        // both directions: commands out, answers back
          const x = (1 - u) * (1 - u) * a[0] + 2 * (1 - u) * u * mx + u * u * b[0], y = (1 - u) * (1 - u) * a[1] + 2 * (1 - u) * u * my + u * u * b[1];
          const r = (e.k === 'hands' ? 3.2 : 2) * Math.min(a[3], b[3]) / 60 + 1;
          const g = ctx.createRadialGradient(x, y, 0, x, y, r * 3); g.addColorStop(0, rgba(c, 0.9 * dim)); g.addColorStop(1, rgba(c, 0));
          ctx.fillStyle = g; ctx.beginPath(); ctx.arc(x, y, r * 3, 0, Math.PI * 2); ctx.fill();
        }
      }
    }
    // nodes, far to near
    const vis = [];
    for (const n of nodes) { const c = proj(...n.p); if (c) vis.push([n, c]); }
    vis.sort((x, y) => y[1][2] - x[1][2]);
    for (const [n, c] of vis) drawNode(n, c, t);
    ctx.globalCompositeOperation = 'source-over';
    for (const [n, c] of vis) label(n, c);
    // link speeds on the lines (1 Gb / 10 Gb / Wi-Fi), when close enough or the line is selected
    ctx.font = '600 9px "Inter","Segoe UI",system-ui,sans-serif'; ctx.textAlign = 'center';
    for (const e of edges) { if (!e.lbl || !e.sa) continue;
      const big = e.k === 'wan' || e.k === 'isp' || (e.k === 'lan' && e.b.kind === 'host');
      if (!(e.focus || (big && cam.dist < 30) || cam.dist < 11)) continue;
      const u = 0.5, x = (1 - u) * (1 - u) * e.sa[0] + 2 * (1 - u) * u * e.smx + u * u * e.sb[0], y = (1 - u) * (1 - u) * e.sa[1] + 2 * (1 - u) * u * e.smy + u * u * e.sb[1];
      const w = ctx.measureText(e.lbl).width + 10;
      ctx.fillStyle = 'rgba(2,10,16,.82)'; ctx.fillRect(x - w / 2, y - 8, w, 14);
      ctx.strokeStyle = e.k === 'wan' ? 'rgba(255,120,120,.6)' : 'rgba(90,200,255,.45)'; ctx.strokeRect(x - w / 2 + 0.5, y - 7.5, w - 1, 13);
      ctx.fillStyle = e.k === 'wan' ? '#ffc4c4' : /WI-FI/.test(e.lbl) ? '#ffe08a' : '#bfefff'; ctx.fillText(e.lbl, x, y + 3); }
    ctx.textAlign = 'left';
    // Kage, the guardian, walks the WAN line (red when he has just blocked someone)
    const we = edges.find(e => e.k === 'wan');
    if (window.JarvisNinja && we && we.sa && !reduce) {
      const per = 14, ph = (t / per) % 2, u = 0.15 + 0.7 * (ph < 1 ? ph : 2 - ph), hot = KAGE_HOT();
      const uu = hot ? 0.82 : u;
      const x = (1 - uu) * (1 - uu) * we.sa[0] + 2 * (1 - uu) * uu * we.smx + uu * uu * we.sb[0], y = (1 - uu) * (1 - uu) * we.sa[1] + 2 * (1 - uu) * uu * we.smy + uu * uu * we.sb[1];
      const h = Math.max(14, Math.min(44, Math.min(we.sa[3], we.sb[3]) * 0.55));
      window.JarvisNinja.drawMini(ctx, x, y - 2, h, t, (ph < 1) === (we.sb[0] > we.sa[0]) ? 1 : -1, hot);
      kageAt = [x, y - h / 2, h];
    } else kageAt = null;
  }
  let kageAt = null;
  const KAGE_HOT = () => { const a = window.JarvisNinja && window.JarvisNinja.lastAlert; return !!(a && /action|crit/.test(a.level) && Date.now() - a.t < 90000); };

  function drawNode(n, c, t) {
    const col = colorOf(n), segs = model(n.model), sc = n.size * (n === hover || n === sel ? 1.12 : 1);
    const dim = sel && sel !== n && !edges.some(e => (e.a === sel && e.b === n) || (e.b === sel && e.a === n)) ? 0.4 : 1;
    const a = n.spin, ca = Math.cos(a), sa = Math.sin(a), bob = Math.sin(t * 0.8 + a) * 0.06;
    const P = (x, y, z) => proj(n.p[0] + (x * ca + z * sa) * sc, n.p[1] + y * sc + bob, n.p[2] + (-x * sa + z * ca) * sc);
    // halo
    const R = c[3] * 0.75 * sc;
    const g = ctx.createRadialGradient(c[0], c[1], 0, c[0], c[1], R * 1.6);
    g.addColorStop(0, rgba(col, (n.kind === 'device' ? 0.12 : 0.22) * dim)); g.addColorStop(1, rgba(col, 0));
    ctx.fillStyle = g; ctx.beginPath(); ctx.arc(c[0], c[1], R * 1.6, 0, Math.PI * 2); ctx.fill();
    ctx.lineWidth = n.kind === 'device' ? 0.8 : 1;
    ctx.beginPath();
    for (const s of segs) { const p = P(s[0], s[1], s[2]), q = P(s[3], s[4], s[5]); if (!p || !q) continue; ctx.moveTo(p[0], p[1]); ctx.lineTo(q[0], q[1]); }
    ctx.strokeStyle = rgba(col, (n.kind === 'device' ? 0.45 : 0.62) * dim); ctx.stroke();
    if (n.model === 'head') {               // Jarvis's eyes
      for (const ex of [-0.17, 0.17]) { const p = P(ex, 0.07, 0.42); if (!p) continue;
        const r = c[3] * 0.06, gr = ctx.createRadialGradient(p[0], p[1], 0, p[0], p[1], r * 2.4);
        gr.addColorStop(0, rgba([255, 255, 255], 0.95)); gr.addColorStop(0.35, rgba(col, 0.8)); gr.addColorStop(1, rgba(col, 0));
        ctx.fillStyle = gr; ctx.beginPath(); ctx.arc(p[0], p[1], r * 2.4, 0, Math.PI * 2); ctx.fill(); }
      for (let k = 0; k < 2; k++) { ctx.strokeStyle = rgba(col, 0.25); ctx.beginPath(); const r = R * (1.25 + k * 0.22), s0 = t * (k ? -0.6 : 0.4);
        for (let i = 0; i < 4; i++) { ctx.moveTo(c[0] + Math.cos(s0 + i * 1.57) * r, c[1] + Math.sin(s0 + i * 1.57) * r); ctx.arc(c[0], c[1], r, s0 + i * 1.57, s0 + i * 1.57 + 0.9); }
        ctx.stroke(); }
    }
    if (n.model === 'home') {               // your own window, lit on the front face
      const p = P(HOME_LIT[0], HOME_LIT[1], HOME_LIT[2]), u = (Math.sin(t * 2.2) + 1) / 2;
      if (p) { const r = c[3] * 0.07 * sc, gr = ctx.createRadialGradient(p[0], p[1], 0, p[0], p[1], r * 3);
        gr.addColorStop(0, rgba([255, 230, 150], 0.95)); gr.addColorStop(0.4, rgba([255, 190, 80], 0.5 + 0.3 * u)); gr.addColorStop(1, rgba([255, 190, 80], 0));
        ctx.fillStyle = gr; ctx.beginPath(); ctx.arc(p[0], p[1], r * 3, 0, Math.PI * 2); ctx.fill();
        if (cam.dist < 26 || n === sel) { ctx.font = '600 9px "Inter","Segoe UI",sans-serif'; ctx.fillStyle = rgba([255, 220, 150], 0.95);
          ctx.fillText(HOME.type === 'apartment' || HOME.type === 'office' ? 'YOU · FLOOR ' + HOME.floor : 'YOU', p[0] + r * 2.4, p[1] + 3); } }
    }
    // temperature gauge ring: the hottest of CPU / GPU / disks
    const h = hot(n);
    if (h && n.online) {
      const tc = tempCol(h), r = R * 1.25, k = Math.min(1, h / 100), a0 = -Math.PI * 0.75;
      ctx.lineWidth = 2.2; ctx.strokeStyle = rgba(tc, 0.18 * dim); ctx.beginPath(); ctx.arc(c[0], c[1], r, a0, a0 + Math.PI * 1.5); ctx.stroke();
      ctx.strokeStyle = rgba(tc, 0.85 * dim); ctx.beginPath(); ctx.arc(c[0], c[1], r, a0, a0 + Math.PI * 1.5 * k); ctx.stroke(); ctx.lineWidth = 1;
    }
    // load ticks (CPU %)
    const l = L(n);
    if (l.cpu_pct != null && n.online && n.kind !== 'device') {
      const r = R * 1.42, m = Math.round(Math.min(100, l.cpu_pct) / 100 * 24);
      for (let i = 0; i < 24; i++) { const a = -Math.PI / 2 + i / 24 * Math.PI * 2 + t * 0.1;
        ctx.strokeStyle = rgba(i < m ? col : [90, 200, 255], (i < m ? 0.7 : 0.1) * dim); ctx.beginPath();
        ctx.moveTo(c[0] + Math.cos(a) * r, c[1] + Math.sin(a) * r); ctx.lineTo(c[0] + Math.cos(a) * (r + 3), c[1] + Math.sin(a) * (r + 3)); ctx.stroke(); }
    }
    // new device: amber sonar rings (first day, and a burst right when it joins)
    const fl = n.f && n.f.mac && flash[n.f.mac], burst = fl && performance.now() - fl < 60000;
    if ((n.isNew || burst) && !reduce) for (let k = 0; k < (burst ? 3 : 1); k++) {
      const u = (t * 0.6 + k / 3) % 1; ctx.strokeStyle = rgba([255, 200, 90], (burst ? 0.8 : 0.45) * (1 - u)); ctx.lineWidth = 1.5;
      ctx.beginPath(); ctx.arc(c[0], c[1], R * (1 + u * (burst ? 3 : 1.6)), 0, Math.PI * 2); ctx.stroke(); ctx.lineWidth = 1; }
    // hot: red warning pulse
    if (h && h >= 85 && n.online && !reduce) { const u = (Math.sin(t * 4) + 1) / 2; ctx.strokeStyle = rgba([255, 70, 70], 0.25 + 0.45 * u); ctx.lineWidth = 2;
      ctx.beginPath(); ctx.arc(c[0], c[1], R * (1.62 + 0.08 * u), 0, Math.PI * 2); ctx.stroke(); ctx.lineWidth = 1; }
    // selected: rotating target brackets + crosshair ticks
    if (n === sel) { const r = R * 1.85, s0 = reduce ? 0 : t * 0.8; ctx.strokeStyle = rgba([150, 230, 255], 0.85); ctx.lineWidth = 1.6;
      for (let i = 0; i < 4; i++) { const a = s0 + i * Math.PI / 2; ctx.beginPath(); ctx.arc(c[0], c[1], r, a - 0.28, a + 0.28); ctx.stroke();
        ctx.beginPath(); ctx.moveTo(c[0] + Math.cos(a) * (r + 4), c[1] + Math.sin(a) * (r + 4)); ctx.lineTo(c[0] + Math.cos(a) * (r + 12), c[1] + Math.sin(a) * (r + 12)); ctx.stroke(); }
      ctx.lineWidth = 1; }
    n.sx = c[0]; n.sy = c[1]; n.sr = Math.max(9, R * 1.1);
  }
  function label(n, c) {
    const big = n.kind !== 'device';
    const show = n === hover || n === sel || (big && (cam.dist < 34 || n.kind === 'jarvis' || n.kind === 'host')) || (!big && cam.dist < 7.5);
    const detail = n === hover || n === sel || cam.dist < 12.5 || n.kind === 'pending';
    if (!show) return;
    const dim = sel && sel !== n && n !== hover ? 0.55 : 1, y = c[1] + n.sr + 14;
    ctx.textAlign = 'center';
    ctx.font = `600 ${big ? 11.5 : 10}px "Inter","Segoe UI",system-ui,sans-serif`; ctx.fillStyle = rgba([233, 251, 255], 0.95 * dim);
    ctx.fillText(n.name, c[0], y);
    const ll0 = n.kind === 'pending' ? 'waiting for your OK' : liveLine(n) || (n.f ? n.f.ip : '') || n.sub, ll = ll0 === n.name ? (n.f && n.f.mac ? vendor(n.f.mac).split(' - ')[0] : '') : ll0;
    if (ll && detail) { ctx.font = '10px "Inter","Segoe UI",system-ui,sans-serif'; ctx.fillStyle = rgba(n.kind === 'pending' ? COL.wait : [143, 201, 221], 0.9 * dim); ctx.fillText(ll, c[0], y + 13); }
    ctx.textAlign = 'left';
  }

  // ------------------------------------------------------------------ menu (left) and details (right)
  function group(n) {
    return n.kind === 'pending' ? '0WAITING FOR YOUR OK' : n.hands ? '1CONNECTED TO JARVIS' : /^(jarvis|host|router|vm|nas|vm-jarvis|computer)$/.test(n.kind) ? '2YOUR MACHINES' :
           n.kind === 'device' ? '3OTHER DEVICES' : '4OUTSIDE';
  }
  function renderList() {
    if (!root || !root.classList.contains('menu')) return;
    const g = {};
    nodes.filter(n => n.kind !== 'jarvis').forEach(n => {
      const hay = [n.name, n.sub, n.f && n.f.ip, n.f && n.f.mac, n.f && n.f.dns].join(' ').toLowerCase();
      if (filter && !hay.includes(filter)) return;
      (g[group(n)] = g[group(n)] || []).push(n);
    });
    const h = [];
    Object.keys(g).sort().forEach(k => {
      h.push(`<h5><span>${k.slice(1)}</span><span>${g[k].length}</span></h5>`);
      g[k].sort((a, b) => a.name.localeCompare(b.name)).forEach(n => {
        const tc = hot(n), c = colorOf(n);
        h.push(`<div class="jn-it${n === sel ? ' sel' : ''}" data-k="${esc(n.key)}"><i class="jn-dot" style="background:${rgba(c, 1)};box-shadow:0 0 6px ${rgba(c, n.online ? 0.9 : 0)}"></i>` +
          `<div><b>${esc(n.name)}</b>${n.isNew ? '<span class="jn-badge">NEW</span>' : ''}<small>${esc([n.sub, n.f && n.f.ip].filter(Boolean).join(' · '))}</small></div>` +
          (tc ? `<span class="jn-t" style="color:${rgba(tempCol(tc), 1)}">${Math.round(tc)}°</span>` : '') + '</div>');
      });
    });
    side.innerHTML = h.join('') || '<div style="color:#7fb2c4">Nothing matches.</div>';
  }
  const bar = (label, v, max, unit, col) => v == null ? '' :
    `<div class="jn-bar"><span><em>${label}</em><b>${typeof v === 'number' ? (Math.round(v * 10) / 10) : v}${unit || ''}</b></span><i><b style="width:${Math.min(100, 100 * v / (max || 100))}%;background:${rgba(col || [90, 200, 255], 0.9)}"></b></i></div>`;
  function spark(h, col) {
    if (!h || h.length < 3) return '';
    const mn = Math.min(...h), mx = Math.max(...h), r = mx - mn || 1, pts = h.map((v, i) => `${(i / (h.length - 1) * 100).toFixed(1)},${(30 - (v - mn) / r * 26).toFixed(1)}`).join(' ');
    return `<svg class="spark" viewBox="0 0 100 32" preserveAspectRatio="none"><polyline fill="none" stroke="${rgba(col, 0.9)}" stroke-width="1.2" vector-effect="non-scaling-stroke" points="${pts}"/></svg>`;
  }
  const up = s => s == null ? '' : s < 3600 ? Math.round(s / 60) + ' min' : s < 172800 ? Math.round(s / 3600) + ' h' : Math.round(s / 86400) + ' days';
  function renderDetails() {
    if (!sel) { det.classList.remove('on'); return; }
    const n = sel, l = L(n), inv = (n.t && n.t.inv) || {}, t = temps(n), f = n.f || {}, s = n.s, h = [];
    h.push(`<h3>${esc(n.name)}</h3><div class="jn-sub">${esc([({jarvis: 'Your assistant', host: 'Proxmox host', router: 'Router / firewall', vm: 'Virtual machine',
      nas: 'Storage server (VM)', 'vm-jarvis': "Jarvis's own server", computer: 'Computer', device: 'Device on the network', internet: 'Outside world', pending: 'New computer',
      building: 'Your home'})[n.kind],
      n.sub && !/^proxmox host$/i.test(n.sub) ? n.sub : '', n.online ? 'online' : n.kind === 'pending' ? 'waiting' : 'offline', s ? (s.online ? 'Jarvis can see and control it' : 'connected to Jarvis, last seen ' + (s.last_seen == null ? 'never' : up(s.last_seen) + ' ago')) : ''].filter(Boolean).join(' · '))}</div>`);
    if (n.kind === 'pending') {
      h.push(`<p>${esc(n.pend.name)} (${esc(n.pend.os)}) asked to connect at ${esc(n.pend.asked)} from ${esc(n.pend.from || '?')}.<br>Only approve it if you just installed Hands on it yourself.</p>`);
      if (admin) h.push(`<button data-a="approve" data-n="${esc(n.pend.name)}">APPROVE</button> <button data-a="reject" data-n="${esc(n.pend.name)}">REJECT</button>`);
    }
    if (n.kind === 'jarvis') h.push('<p>The brain: Claude Code, with Hands (computers it can see and control, green lines), ' +
      (SYS && SYS.ears ? 'Ears (wake word, voice and face ID) ' : '') + 'and this map. Click JARVIS SERVER for the machine it runs on.</p>');
    if (n.kind === 'building' || n.kind === 'internet') {
      const w = GD.wan || {}, st = GD.stats || {}, bl = Object.keys(GD.blocks || {}).length, nm = GD.name || 'The guardian';
      if (n.kind === 'building') h.push('<p>Your home: everything on this map lives here, and the router connects it to the internet. ' +
        (HOME.type === 'apartment' || HOME.type === 'office' ? 'Your window on floor ' + HOME.floor + ' is lit in amber. ' : 'Your window is lit in amber. ') +
        esc(nm) + ', the figure walking the line to the router, guards the way in; Jarvis watches everything.</p>' +
        (admin ? '<div class="jn-pw"><button data-a="home">⌂ CHANGE YOUR HOME</button></div>' : ''));
      else h.push('<p>Everything outside your home. ' + esc(nm) + ' watches who knocks from out here' +
        (GD.can_block && GD.autoblock ? ' and blocks attackers at your router for 24 hours (public internet addresses only), reporting each one.</p>' : ' and reports it to you.</p>'));
      const rows = [['WAN cable', w.speed], ['Router\'s internet address', w.ip], ['Upstream gateway', w.gateway], ['Behind another router', w.behind_nat == null ? null : w.behind_nat ? 'yes (your provider\'s box or a building network)' : 'no'],
        ['Traffic now', w.in_mbps != null && '↓ ' + w.in_mbps + ' · ↑ ' + w.out_mbps + ' Mb/s'], ['Internet knocks today', st.knocks || 0], ['Blocked now', bl],
        ['Threat-list hits today', st.feed_blocks || 0], ['Ads & trackers stopped', st.ads || 0]].filter(r => r[1] != null && r[1] !== '' && r[1] !== false);
      h.push('<h5><span>THE GATE</span><span>' + esc(nm.toUpperCase()) + '</span></h5><table>' + rows.map(r => `<tr><td>${esc(r[0])}</td><td>${esc(r[1])}</td></tr>`).join('') + '</table>' +
        '<div class="jn-pw"><button class="go" data-a="kage">影 OPEN ' + esc(nm.toUpperCase()) + '\'S SCROLL</button><button data-a="cams">◉ CAMERA HUB</button></div>');
    }
    // big round gauges, like a cockpit
    const gs = [];
    if (t.cpu != null) gs.push(gauge('CPU', t.cpu, 100, '°', tempCol(t.cpu)));
    if (t.gpu != null) gs.push(gauge('GPU', t.gpu, 100, '°', tempCol(t.gpu)));
    if (l.cpu_pct != null && n.online) gs.push(gauge('LOAD', l.cpu_pct, 100, '%', l.cpu_pct > 85 ? [255, 150, 60] : [90, 200, 255]));
    if (l.mem_pct != null && n.online) gs.push(gauge('RAM', l.mem_pct, 100, '%', l.mem_pct > 90 ? [255, 150, 60] : [120, 170, 255]));
    if (gs.length < 4 && l.hottest_disk != null) gs.push(gauge('DISKS', l.hottest_disk, 70, '°', tempCol(l.hottest_disk + 15)));
    if (gs.length) h.push('<div class="jn-gauges">' + gs.slice(0, 4).join('') + '</div>');
    const live = [];
    (l.gpus || []).forEach(g => { live.push(bar((g.name || 'GPU').replace(/NVIDIA GeForce /, '') + ' temperature', g.temp, 100, '°C', tempCol(g.temp)));
      if (g.util != null) live.push(bar('GPU load', g.util, 100, '%')); if (g.mem_used_mb != null) live.push(bar('GPU memory', Math.round(g.mem_used_mb / 1024 * 10) / 10, g.mem_total_mb / 1024, ' GB'));
      if (g.power_w != null) live.push(bar('GPU power', g.power_w, 170, ' W')); });
    if (l.ccd_temps) Object.entries(l.ccd_temps).forEach(([k, v]) => live.push(bar('CPU die ' + k.replace('Tccd', '#'), v, 100, '°C', tempCol(v))));
    live.push(bar('NVMe (hottest)', l.nvme_temp, 90, '°C', tempCol(l.nvme_temp)));
    if (l.disk_temps) Object.entries(l.disk_temps).sort().forEach(([k, v]) => live.push(bar('Disk ' + k, v, 70, '°C', tempCol(v + 15))));
    if (l.net_in_mbps != null) live.push(kv('Network in / out', `↓ ${l.net_in_mbps}  ↑ ${l.net_out_mbps} Mb/s`, Math.log10(1 + l.net_in_mbps + l.net_out_mbps) * 33, [70, 255, 190]));
    if (l.disk_r_mbs != null) live.push(kv('Disk read / write', `${l.disk_r_mbs} / ${l.disk_w_mbs} MB/s`, Math.log10(1 + l.disk_r_mbs + l.disk_w_mbs) * 40, [255, 215, 90]));
    const st = ((n.dv || {}).probe || {}).snmp;
    if (st && st.temps) st.temps.forEach(x => live.push(bar(x.n, x.c, 100, '°C', tempCol(x.c))));
    if (l.mem_total_gb) live.push(bar('Memory', l.mem_used_gb, l.mem_total_gb, ' / ' + l.mem_total_gb + ' GB'));
    if (l.battery != null) live.push(bar('Battery' + (l.charging ? ' (charging)' : ''), l.battery, 100, '%', [70, 255, 170]));
    (l.fans || []).forEach(x => live.push(bar('Fan ' + String(x.n).replace(/^fan/, ''), x.rpm, 3000, ' rpm')));
    const hs = n.t && n.t.hist;
    if (live.join('') || (hs && (hs.cpu_temp || hs.gpu_temp))) {
      h.push('<h5><span>LIVE</span><span>' + (n.t && n.t.live_at ? 'updated ' + Math.max(0, Math.round(Date.now() / 1000 - n.t.live_at)) + ' s ago' : '') + '</span></h5>' + live.join(''));
      if (hs && hs.cpu_temp) h.push('<div class="jn-sub">CPU temperature, last 15 min</div>' + spark(hs.cpu_temp, tempCol(t.cpu)));
      if (hs && hs.gpu_temp) h.push('<div class="jn-sub">GPU temperature, last 15 min</div>' + spark(hs.gpu_temp, tempCol(t.gpu)));
      if (hs && !hs.cpu_temp && hs.cpu_pct) h.push('<div class="jn-sub">CPU load, last 15 min</div>' + spark(hs.cpu_pct, [90, 200, 255]));
    } else if (n.online && !/internet|pending|jarvis|building/.test(n.kind)) h.push('<h5><span>SENSORS</span></h5><div class="jn-sub">' +
      (n.kind === 'computer' && !n.hands ? 'No readings yet: run the Hands installer on it (ask Jarvis for the one-line command), approve it here, and its temperatures, load, updates and power buttons show up.' :
       n.kind === 'device' ? (n.dv && n.dv.probe ? "This device doesn't share temperatures or load on the network (no SNMP sensors answered). Jarvis keeps checking." :
                              'Identifying this device...') : 'Waiting for the first readings...') + '</div>');
    const rows = [];
    const row = (k, v) => { if (v != null && v !== '' && !(Array.isArray(v) && !v.length)) rows.push(`<tr><td>${k}</td><td>${Array.isArray(v) ? v.map(esc).join('<br>') : esc(v)}</td></tr>`); };
    row('Model', inv.model); row('OS', inv.os || ({win11: 'Windows', win10: 'Windows', l26: 'Linux', other: ''})[inv.os_type] || (s && s.os)); row('Processor', inv.cpu_model); row('Cores', inv.cores);
    row('Memory', inv.ram_gb != null ? inv.ram_gb + ' GB' : inv.ram); if (Array.isArray(inv.ram)) row('Memory sticks', inv.ram);
    row('Board', (inv.board || '').trim()); row('BIOS', inv.bios); row('Graphics', inv.gpus); row('Passed through', inv.passthrough);
    row('Pinned to cores', inv.affinity);
    row('Disks', (inv.disks || []).map(d => typeof d === 'string' ? d : [d.name, d.model, d.size_gb ? d.size_gb + ' GB' : d.size, d.type, d.pool && 'pool ' + d.pool].filter(Boolean).join(' · ')));
    row('Other parts', inv.pci); row('Uptime', up(l.uptime_s)); row('Signed-in user', s && s.user);
    if (s && s.screen) row('Screen', s.screen[0] + ' × ' + s.screen[1]);
    if (rows.length) h.push('<h5><span>HARDWARE</span></h5><table>' + rows.join('') + '</table>');
    const nics = (inv.nics || []).concat((inv.nics_guest || []).map(x => Object.assign({guest: true}, x)));
    const nr = nics.filter(x => x.mac || x.ip).map(x => `<tr><td>${esc(x.name)}${x.guest ? ' (inside)' : ''}</td><td>${x.mac ? `<span class="mac" title="Click to copy">${esc(x.mac)}</span>` : ''}` +
      `${x.ip ? '<br>' + esc(x.ip) : ''}${x.model || x.speed || x.bridge ? '<br><small>' + esc([x.model, x.speed, x.bridge && 'on ' + x.bridge, x.desc, x.up === false ? 'down' : ''].filter(Boolean).join(' · ')) + '</small>' : ''}</td></tr>`);
    if (!nr.length && (f.mac || f.ip)) nr.push(`<tr><td>Network</td><td>${f.mac ? `<span class="mac" title="Click to copy">${esc(f.mac)}</span><br>` : ''}${esc(f.ip || '')}${vendor(f.mac) ? '<br><small>' + esc(vendor(f.mac)) + '</small>' : ''}</td></tr>`);
    else if (f.ip && !nics.some(x => (x.ip || '').includes(f.ip))) nr.unshift(`<tr><td>Seen at</td><td>${esc(f.ip)}${f.mac ? ` · <span class="mac">${esc(f.mac)}</span>` : ''}</td></tr>`);
    if (l.nics) l.nics.forEach(x => nr.push(`<tr><td>${esc(x.name)}</td><td>${esc([x.model, x.role, x.state, x.speed && x.speed / 1000 + ' Gb/s', x.rx_mbps != null && '↓' + x.rx_mbps + ' ↑' + x.tx_mbps + ' Mb/s'].filter(Boolean).join(' · '))}</td></tr>`));
    if (f.dns && f.dns !== n.name) nr.push(`<tr><td>Name on network</td><td>${esc(f.dns)}</td></tr>`);
    if (nr.length) h.push('<h5><span>NETWORK</span><span>click a MAC to copy</span></h5><table>' + nr.join('') + '</table>');
    if (n.kind === 'host') {
      const vms = nodes.filter(x => /^(vm|nas|vm-jarvis)$/.test(x.kind));
      h.push('<h5><span>RUNNING HERE</span></h5><table>' + vms.map(v => `<tr><td>${esc(v.name)}</td><td>${esc(liveLine(v) || (v.online ? 'running' : 'stopped'))}</td></tr>`).join('') + '</table>');
    }
    // what Jarvis worked out about a device (vendor, services, model, firmware)
    const dv = n.dv && n.dv.first ? n.dv : (n.dk && DEV[n.dk]);
    if (dv && (n.kind === 'device' || n.kind === 'computer' && !n.hands)) {
      const p = dv.probe || {}, id = [], r = (k, v) => { if (v) id.push(`<tr><td>${k}</td><td>${esc(v)}</td></tr>`); };
      const md = p.samsung || p.cast || p.upnp || {};
      r('What it is', dv.what); r('Maker', dv.vendor || md.maker); r('Model', [md.model, md.model_no].filter(Boolean).join(' ')); r('Its own name', md.name || p.netbios || (p.snmp || {}).name);
      r('Software', md.os); r('Firmware', dv.firmware || md.firmware); r('Screen', md.resolution);
      r('Services', (p.services || []).filter((x, i, a) => a.indexOf(x) === i).join(', ') || (p.at ? 'none open (it ignores scans)' : ''));
      Object.entries(p.web || {}).forEach(([port, w]) => r('Web page :' + port, [w.title, w.server].filter(Boolean).join(' · ') || 'HTTP ' + w.status));
      if (p.snmp) r('SNMP', p.snmp.descr); if (p.snmp && p.snmp.uptime_s) r('Up for', up(p.snmp.uptime_s));
      r('First seen', dv.seed ? 'already here when Jarvis started watching' : new Date(dv.first * 1000).toLocaleString());
      r('Last seen', dv.last ? (n.online ? 'now' : new Date(dv.last * 1000).toLocaleString()) : ''); r('Checked', p.at ? new Date(p.at * 1000).toLocaleString() : 'not yet');
      h.push('<h5><span>IDENTIFIED</span><span>' + (p.at ? 'scan ' + up(Date.now() / 1000 - p.at) + ' ago' : '') + '</span></h5><table>' + id.join('') + '</table>');
      if (admin) h.push(`<div class="jn-pw"><button data-a="probe" data-m="${esc(n.dk)}">⟳ SCAN IT AGAIN</button><button data-a="name" data-m="${esc(n.dk)}" data-cur="${esc(clean(dv.name || ''))}">✎ NAME IT</button></div>`);
    }
    // firmware + updates
    const fw = inv.fw;
    if (fw) {
      const u = fw.updates || {}, fr = (fw.items || []).map(([k, v]) => `<tr><td>${esc(k)}</td><td>${esc(v)}</td></tr>`).join('');
      let line = '';
      if (u.count != null || u.names) {
        line = u.count === 0 ? '<span class="ok">✓ Up to date</span>' : u.count == null ? '<span class="wn">Could not check</span>' : `<span class="wn">▲ ${u.count} update${u.count > 1 ? 's' : ''} waiting</span>`;
        line += u.checked ? ` <small style="color:#6fa9bd">· checked ${up(Date.now() / 1000 - u.checked)} ago</small>` : '';
        if (u.names && u.names.length) line += `<details data-id="upd:${esc(n.key)}"><summary>show the list</summary><div class="jn-sub">${u.names.map(esc).join('<br>')}</div></details>`;
        if (u.how) line += `<div class="jn-sub">${esc(u.how)}</div>`;
        if (admin && u.count) line += `<div class="jn-pw"><button class="mid" data-a="ask" data-q="${esc(`Install the ${u.count} pending update${u.count > 1 ? 's' : ''} on ${n.name}. Check first what they are, tell me if anything needs a restart and who it would affect, and wait for my OK before restarting anything.`)}">⇪ ASK JARVIS TO UPDATE</button></div>`;
      }
      h.push('<h5><span>FIRMWARE &amp; SOFTWARE</span></h5>' + (fr ? '<table>' + fr + '</table>' : '') + line);
    }
    // power
    const cf = ctlFor(n);
    if (cf && admin) {
      const [key, c] = cf;
      h.push(`<h5><span>POWER</span><span>${esc(c.actions[0].how)}</span></h5><div class="jn-pw">` +
        c.actions.map(x => `<button class="${x.level === 'high' ? 'high' : x.level === 'mid' ? 'mid' : 'go'}" data-a="power" data-k="${esc(key)}" data-p="${esc(x.a)}">⏻ ${esc(x.label)}</button>`).join('') + '</div>');
    } else if (admin && !/internet|jarvis|pending|building/.test(n.kind)) h.push('<h5><span>POWER</span></h5><div class="jn-sub">' +
      (n.kind === 'device' ? 'Jarvis has no way to switch this device on or off.' : n.kind === 'computer' && !n.hands ? 'Connect it with Hands to get restart / shut down / lock here.' : 'No power control available right now.') + '</div>');
    const opened = new Set([...det.querySelectorAll('details[open]')].map(x => x.dataset.id)), sc = det.scrollTop;
    det.innerHTML = h.join(''); det.classList.add('on');
    det.querySelectorAll('details').forEach(x => { if (opened.has(x.dataset.id)) x.open = true; }); det.scrollTop = sc;
  }
  function gauge(label, v, max, unit, col) {
    const k = Math.max(0, Math.min(1, v / max)), r = 28, C = 2 * Math.PI * r, arc = 0.75;
    return `<div class="jn-g"><svg viewBox="0 0 72 72"><g transform="rotate(135 36 36)">` +
      `<circle cx="36" cy="36" r="${r}" fill="none" stroke="${rgba(col, 0.15)}" stroke-width="5" stroke-dasharray="${C * arc} ${C}"/>` +
      `<circle cx="36" cy="36" r="${r}" fill="none" stroke="${rgba(col, 0.95)}" stroke-width="5" stroke-linecap="round" stroke-dasharray="${C * arc * k} ${C}" style="filter:drop-shadow(0 0 4px ${rgba(col, 0.8)})"/>` +
      `<circle cx="36" cy="36" r="${r - 8}" fill="none" stroke="${rgba(col, 0.25)}" stroke-width="1" stroke-dasharray="2 3"/></g>` +
      `<text x="36" y="40" text-anchor="middle" fill="#eafcff" font-size="15" font-weight="600" font-family="Inter,Segoe UI,sans-serif">${Math.round(v)}${unit}</text></svg>${esc(label)}</div>`;
  }
  const kv = (label, text, pct, col) => `<div class="jn-bar"><span><em>${esc(label)}</em><b>${esc(text)}</b></span><i><b style="width:${Math.max(0, Math.min(100, pct || 0))}%;background:${rgba(col, 0.85)}"></b></i></div>`;
  function select(n) { sel = n || null; renderDetails(); renderList(); }
  function focus(n) {
    if (!n) return;
    select(n); cam.idle = 0;
    cam.goal = {t: n.p.slice(), dist: n.kind === 'device' ? 3.2 : n.kind === 'jarvis' ? 5 : 4.6};
  }
  async function act(a, n) {
    if (a === 'reject' && !confirm('Reject ' + n + '? It will not be able to connect.')) return;
    msg = a === 'rescan' ? 'SCANNING THE NETWORK...' : (a === 'approve' ? 'APPROVING ' : 'REJECTING ') + n + '...';
    try {
      const r = await fetch('/hud/systems/' + a, {method: 'POST', headers: {'Content-Type': 'application/json', Authorization: 'Bearer ' + tok()}, body: JSON.stringify({name: n || ''})});
      const j = await r.json().catch(() => ({})); msg = a === 'rescan' ? 'SCANNING THE NETWORK...' : (j.message || (r.ok ? 'DONE' : 'FAILED')).toUpperCase();
    } catch (e) { msg = 'FAILED: ' + (e.message || e); }
    setTimeout(() => { msg = ''; }, a === 'rescan' ? 25000 : 6000); poll();
  }

  // ------------------------------------------------------------------ input
  let drag = null;
  const pinch = new Map();
  function input() {
    cv.addEventListener('pointerdown', e => { cv.setPointerCapture(e.pointerId); pinch.set(e.pointerId, [e.clientX, e.clientY]);
      drag = {x: e.clientX, y: e.clientY, moved: 0}; cv.classList.add('drag'); cam.idle = 0; });
    cv.addEventListener('pointermove', e => {
      if (pinch.size === 2 && pinch.has(e.pointerId)) {
        const [a, b] = [...pinch.values()], d0 = Math.hypot(a[0] - b[0], a[1] - b[1]); pinch.set(e.pointerId, [e.clientX, e.clientY]);
        const [c, d] = [...pinch.values()], d1 = Math.hypot(c[0] - d[0], c[1] - d[1]); zoom(d0 / Math.max(1, d1)); return;
      }
      if (drag) { const dx = e.clientX - drag.x, dy = e.clientY - drag.y; drag.moved += Math.abs(dx) + Math.abs(dy); drag.x = e.clientX; drag.y = e.clientY;
        cam.yaw -= dx * 0.006; cam.pitch = Math.max(-0.2, Math.min(1.35, cam.pitch + dy * 0.005)); cam.idle = 0; return; }
      const r = cv.getBoundingClientRect(); hover = pick(e.clientX - r.left, e.clientY - r.top); cv.style.cursor = hover ? 'pointer' : '';
    });
    const end = e => { pinch.delete(e.pointerId); cv.classList.remove('drag');
      if (drag && drag.moved < 6) { const r = cv.getBoundingClientRect(), px = e.clientX - r.left, py = e.clientY - r.top;
        if (kageAt && Math.hypot(px - kageAt[0], py - kageAt[1]) < Math.max(16, kageAt[2] * 0.7)) { window.JarvisNinja.toggle(true); drag = null; return; }
        const n = pick(px, py); if (n) focus(n); else if (sel) select(null); }
      drag = null; };
    cv.addEventListener('pointerup', end); cv.addEventListener('pointercancel', end);
    cv.addEventListener('dblclick', e => { if (!pick(e.offsetX, e.offsetY)) { select(null); cam.goal = {t: [0, -0.3, 0], dist: 21}; } });
    cv.addEventListener('wheel', e => { e.preventDefault(); zoom(Math.exp(e.deltaY * 0.0012)); }, {passive: false});
  }
  function zoom(k) { cam.goal = null; cam.dist = Math.max(2.2, Math.min(45, cam.dist * k)); cam.idle = 0; }
  function pick(x, y) {
    let best = null, bd = 1e9;
    for (const n of nodes) { if (n.sx == null) continue; const d = Math.hypot(n.sx - x, n.sy - y); if (d < n.sr && d < bd) { bd = d; best = n; } }
    return best;
  }
  function size() { dpr = Math.min(2, devicePixelRatio || 1); W = root.clientWidth; H = root.clientHeight; cv.width = W * dpr; cv.height = H * dpr; }

  // ------------------------------------------------------------------ open / close / poll
  let pollT = 0;
  async function poll() {
    try {
      const r = await fetch('/hud/systems', {headers: {Authorization: 'Bearer ' + tok()}, cache: 'no-store'});
      if (r.ok) rebuild(await r.json()); else stat.textContent = r.status === 401 ? 'SIGN IN TO SEE THE MAP' : 'MAP DATA UNAVAILABLE (' + r.status + ')';
    } catch (e) { stat.textContent = 'MAP DATA UNAVAILABLE'; }
  }
  function openMap(focusName) {
    build(); open = true; root.classList.add('on'); size(); last = 0; cancelAnimationFrame(raf); raf = requestAnimationFrame(frame);
    const lan = (SYS && SYS.lan) || '';
    const lines = ['JARVIS · NETWORK INTELLIGENCE', '> LINKING TELEMETRY ............ ', lan ? '> SWEEPING ' + lan + ' ...... ' : '> NETWORK SCAN OFF ........... ', '> SENSORS · FIRMWARE · POWER ... '];
    if (!reduce && boot) { boot.style.opacity = 1; boot.textContent = ''; let i = 0;
      const step = () => { if (i < lines.length) { boot.textContent += (i ? '\n' : '') + lines[i] + (i ? 'OK' : ''); i++; setTimeout(step, 280); }
        else setTimeout(() => { boot.style.opacity = 0; }, 500); };
      step(); }
    poll().then(() => { if (focusName) focus(nodes.find(n => n.name.toLowerCase() === String(focusName).toLowerCase()));
      if (boot && SYS) boot.textContent = boot.textContent.replace('LINKING TELEMETRY ............ OK', 'LINKING TELEMETRY · ' + nodes.length + ' NODES ... OK'); });
    clearInterval(pollT); pollT = setInterval(() => { if (!document.hidden) poll(); }, 4000);
    setTimeout(() => { if (help) help.style.opacity = 0.45; }, 6000);
  }
  function minimize() { if (!root) return; root.classList.add('mini'); cancelAnimationFrame(raf); clearInterval(pollT); }
  function restore() { root.classList.remove('mini'); size(); last = 0; cancelAnimationFrame(raf); raf = requestAnimationFrame(frame); poll(); clearInterval(pollT); pollT = setInterval(() => { if (!document.hidden) poll(); }, 4000); }
  function close() { open = false; if (root) root.classList.remove('on', 'mini'); cancelAnimationFrame(raf); clearInterval(pollT);
    if (window.JarvisNinja && window.JarvisNinja.isOpen) window.JarvisNinja.toggle(false); }
  window.JarvisNet = {open: openMap, close, home: () => { if (!open) openMap(); setTimeout(homeDialog, 400); }, toggle: f => open ? (root.classList.contains('mini') ? restore() : close()) : openMap(f), minimize, get isOpen() { return open; }};
})();
