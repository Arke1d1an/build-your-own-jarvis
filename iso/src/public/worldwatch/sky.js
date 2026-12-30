/* World Watch sky and sea: animated wind at four heights, satellite clouds, live rain, tides.
   Loaded by worldmap.html after its own scripts; uses its plug-in points (X), `on`, `world`, `ctl`, `getJSON`, `openSide`. */
"use strict";
(() => {
  // ---------------------------------------------------------------- panel rows
  Object.assign(on, { wind: true, clouds: true, rain: true, tide: true });
  const row = (k, color, text, n) => `<label class="layer"><input type="checkbox" data-l="${k}" checked><span class="dot" style="color:${color};background:${color}"></span>${text}<span class="n" id="n-${k}">${n || "…"}</span></label>`;
  const box = document.createElement("div");
  box.innerHTML = row("wind", "#9be7ff", "Wind (live)") +
    `<div id="windLv" style="display:flex;gap:4px;margin:2px 0 4px 21px"></div><div id="windKey"></div>` +
    row("clouds", "#e8f1f8", "Clouds (satellite)") + row("rain", "#3f8cff", "Rain radar (live)") + row("tide", "#2fd3c4", "Tides near me");
  document.querySelector('[data-l="civ"]').closest("label").before(...box.childNodes);     // weather first
  const css = document.createElement("style");      // the list is longer than most screens: let it scroll
  css.textContent = "#hud{max-height:calc(100% - 28px);overflow-y:auto;overflow-x:hidden;scrollbar-width:thin;scrollbar-color:rgba(79,216,255,.35) transparent;box-sizing:border-box}#side{scrollbar-width:thin;scrollbar-color:rgba(79,216,255,.35) transparent}@media (max-width:760px){#hud{max-height:60%}}"; document.head.appendChild(css);
  for (const k of ["wind", "clouds", "rain", "tide"]) document.querySelector(`[data-l="${k}"]`).onchange = e => { on[k] = e.target.checked; sky(); render(); };

  const LV = [["10m", "GROUND", "ground"], ["850", "5K FT", "5,000 ft"], ["500", "18K FT", "18,000 ft"], ["250", "34K FT", "34,000 ft (jet stream)"]];
  let lv = "10m"; try { const s = localStorage.getItem("wwWindLv"); if (LV.some(l => l[0] === s)) lv = s; } catch {}
  function levels() {
    $("windLv").innerHTML = LV.map(l => `<button data-lv="${l[0]}" title="Wind at ${l[2]}" style="flex:1;padding:3px 0;font-size:10px;letter-spacing:0;${l[0] === lv ? "background:rgba(79,216,255,.25);color:#fff" : ""}">${l[1]}</button>`).join("");
    $("windLv").querySelectorAll("button").forEach(b => b.onclick = e => { e.preventDefault(); lv = b.dataset.lv; try { localStorage.setItem("wwWindLv", lv); } catch {} levels(); hn.fill(0); });
  }
  const KT = 1.94384, BIN = [[7, "#5b8dd6"], [15, "#55d0e8"], [25, "#6bf0a0"], [40, "#ffe45e"], [64, "#ff9a3c"], [999, "#ff4f6d"]];   // knots -> colour
  $("windKey").innerHTML = BIN.map((b, i) => `<span style="color:${b[1]}">■</span>${i === 5 ? "64+" : "&lt;" + b[0]}`).join(" ") + " kt";
  $("windKey").style.cssText = "margin:0 0 4px 21px;font-size:10px;color:var(--dim);white-space:nowrap";

  // ---------------------------------------------------------------- wind field
  let W = null;
  async function loadWind() {
    try {
      [W] = await getJSON("/wind");
      const h = Math.round((W.time - Date.now() / 1000) / 3600);
      status("wind", "ok", `NOAA forecast for ${new Date(W.time * 1000).toLocaleTimeString([], { hour: "numeric" })}${Math.abs(h) > 4 ? " (old)" : ""}`);
    } catch (e) { if (!W) $("n-wind").textContent = "—"; status("wind", "bad", e.message); }
  }
  const uv = [0, 0];
  function wind(lat, lon) {      // m/s towards east / north, smoothly blended between grid points
    const L = W.levels[lv], y = Math.min(Math.max((90 - lat) / W.step, 0), W.nj - 1.001), x = (((lon % 360) + 360) % 360) / W.step;
    const j = y | 0, i = (x | 0) % W.ni, i2 = (i + 1) % W.ni, fy = y - j, fx = x - (x | 0), a = j * W.ni, b = a + W.ni;
    const f = g => ((g[a + i] * (1 - fx) + g[a + i2] * fx) * (1 - fy) + (g[b + i] * (1 - fx) + g[b + i2] * fx) * fy) / 10;
    uv[0] = f(L.u); uv[1] = f(L.v); return uv;
  }
  const said = (lat, lon) => { const [u, v] = wind(lat, lon); return `${Math.round(Math.hypot(u, v) * KT)} kt ${compass((Math.atan2(-u, -v) * 180 / Math.PI + 360) % 360)}`; };

  // ---------------------------------------------------------------- wind streaks: each keeps its own short track on the globe, so turning the globe never smears them
  const cv = document.createElement("canvas"); cv.style.cssText = "position:fixed;inset:0;pointer-events:none;z-index:1"; cv.id = "windCv";
  document.body.insertBefore(cv, document.querySelector(".fx"));
  const c2 = cv.getContext("2d"), N = innerWidth < 760 ? 700 : 1700, T = 14, D = Math.PI / 180;
  const la = new Float32Array(N), lo = new Float32Array(N), life = new Float32Array(N), sp = new Uint8Array(N), hn = new Uint8Array(N), hx = new Float32Array(N * T * 3);
  const M = new Float64Array(16), sx = new Float32Array(T), sy = new Float32Array(T);
  let dpr = 1, frame = 0, last = 0;
  function size() { dpr = Math.min(devicePixelRatio || 1, 1.5); cv.width = innerWidth * dpr; cv.height = innerHeight * dpr; cv.style.width = innerWidth + "px"; cv.style.height = innerHeight + "px"; }
  addEventListener("resize", size); size();
  const R0 = world.getGlobeRadius(), RW = R0 * 1.004;
  function xyz(lat, lon, o, k) { const p = (90 - lat) * D, t = (90 - lon) * D, s = Math.sin(p) * RW; o[k] = s * Math.cos(t); o[k + 1] = Math.cos(p) * RW; o[k + 2] = s * Math.sin(t); }

  function spawn(n, pv, cosR) {   // a random point in the part of the globe that is on screen
    const c = 1 - Math.random() * (1 - cosR), s = Math.sqrt(1 - c * c), az = Math.random() * 2 * Math.PI, a0 = pv.lat * D;
    const a = Math.asin(Math.min(1, Math.max(-1, Math.sin(a0) * c + Math.cos(a0) * s * Math.cos(az))));
    la[n] = a / D; lo[n] = pv.lng + Math.atan2(Math.sin(az) * s * Math.cos(a0), c - Math.sin(a0) * Math.sin(a)) / D;
    life[n] = 1 + Math.random() * 3; hn[n] = 0;
  }
  let shown = false;
  function draw(now) {
    requestAnimationFrame(draw);
    const dt = Math.min((now - last) / 1000, 0.05); last = now;
    const go = on.wind && W && !document.hidden && innerWidth > 60;
    if (!go) { if (shown) { c2.clearRect(0, 0, cv.width, cv.height); shown = false; } return; }
    shown = true; frame++;
    const cam = world.camera(), pv = world.pointOfView(), P = cam.projectionMatrix.elements, V = cam.matrixWorldInverse.elements, cp = cam.position;
    for (let c = 0; c < 4; c++) for (let r = 0; r < 4; r++) M[c * 4 + r] = P[r] * V[c * 4] + P[4 + r] * V[c * 4 + 1] + P[8 + r] * V[c * 4 + 2] + P[12 + r] * V[c * 4 + 3];
    const w = cv.width, h = cv.height, alt = Math.max(pv.altitude, 0.002), tf = Math.tan(cam.fov * D / 2), half = Math.atan(tf * Math.hypot(1, w / h));
    const q = (1 + alt) * Math.sin(half), seen = Math.acos(1 / (1 + alt)), rad = Math.min(seen, q < 1 ? Math.asin(q) - half : seen), cosR = Math.cos(rad);
    const pxRad = h / dpr / (2 * tf) / alt;                                     // screen pixels per radian of ground, looking straight down
    const step = dt * (lv === "10m" ? 7 : lv === "850" ? 4.5 : 3) / pxRad / D;     // degrees per (m/s): streaks move at the same visible speed at every zoom
    const push = frame % 3 === 0, paths = Array.from({ length: 18 }, () => new Path2D());
    for (let n = 0; n < N; n++) {
      life[n] -= dt;
      if (life[n] <= 0 || !(Math.abs(la[n]) < 88)) { spawn(n, pv, cosR); if (Math.abs(la[n]) >= 88) continue; }
      const [u, v] = wind(la[n], lo[n]), kt = Math.hypot(u, v) * KT;
      la[n] += v * step; lo[n] += u * step / Math.max(Math.cos(la[n] * D), 0.05);
      sp[n] = kt < 7 ? 0 : kt < 15 ? 1 : kt < 25 ? 2 : kt < 40 ? 3 : kt < 64 ? 4 : 5;
      const b = n * T * 3;
      if (push || hn[n] < 2) { hx.copyWithin(b + 3, b, b + (T - 1) * 3); if (hn[n] < T) hn[n]++; }
      xyz(la[n], lo[n], hx, b);
      if (hx[b] * cp.x + hx[b + 1] * cp.y + hx[b + 2] * cp.z < R0 * R0 * 1.004) { life[n] = 0; continue; }   // went over the horizon
      let k = 0;
      for (; k < hn[n]; k++) {
        const o = b + k * 3, X1 = hx[o], Y = hx[o + 1], Z = hx[o + 2], d = M[3] * X1 + M[7] * Y + M[11] * Z + M[15];
        if (d <= 0) break;
        sx[k] = ((M[0] * X1 + M[4] * Y + M[8] * Z + M[12]) / d + 1) * w / 2; sy[k] = (1 - (M[1] * X1 + M[5] * Y + M[9] * Z + M[13]) / d) * h / 2;
      }
      if (k < 2 || sx[0] < -40 || sy[0] < -40 || sx[0] > w + 40 || sy[0] > h + 40) { if (k >= 2) life[n] = Math.min(life[n], 0.3); continue; }
      const third = Math.ceil(k / 3);
      for (let g = 0; g < 3; g++) { const f = g * third, e = Math.min(k - 1, f + third); if (e <= f) continue; const p = paths[sp[n] * 3 + g]; p.moveTo(sx[f], sy[f]); for (let i = f + 1; i <= e; i++) p.lineTo(sx[i], sy[i]); }
    }
    c2.clearRect(0, 0, w, h); c2.lineCap = "round";
    for (let i = 0; i < 18; i++) {
      c2.strokeStyle = BIN[(i / 3) | 0][1]; c2.globalAlpha = [0.85, 0.45, 0.16][i % 3]; c2.lineWidth = [1.7, 1.3, 1][i % 3] * dpr; c2.stroke(paths[i]);
    }
    c2.globalAlpha = 1;
    if (frame % 30 === 0) $("n-wind").textContent = said(pv.lat, pv.lng);
  }

  // ---------------------------------------------------------------- clouds and rain: thin see-through shells just above the map
  let globeMesh = null; const shell = {};
  function base() {
    if (globeMesh) return globeMesh;
    world.scene().traverse(o => { if (!globeMesh && o.isMesh && o.geometry && /^Sphere/.test(o.geometry.type) && Math.abs((o.geometry.parameters || {}).radius - R0) < 0.01 && o.material && o.material.map) globeMesh = o; });
    return globeMesh;
  }
  function put(k, image, height, opacity) {
    const g = base(); if (!g) return setTimeout(put, 1000, k, image, height, opacity);
    const t = new (Object.getPrototypeOf(g.material.map.constructor).prototype?.isTexture ? Object.getPrototypeOf(g.material.map.constructor) : g.material.map.constructor)(image);
    t.colorSpace = g.material.map.colorSpace; t.needsUpdate = true;
    if (!shell[k]) {
      const m = shell[k] = new g.constructor(new g.geometry.constructor(R0 * height, 96, 64), new g.material.constructor({ transparent: true, depthWrite: false }));
      m.rotation.copy(g.rotation); m.raycast = () => {}; g.parent.add(m); m.userData.op = opacity;
    }
    const old = shell[k].material.map; shell[k].material.map = t; shell[k].material.needsUpdate = true; if (old) old.dispose(); sky();
  }
  function sky() {     // fade out when zoomed in, so streets, buses and planes stay readable
    const alt = world.pointOfView().altitude, f = Math.min(1, Math.max(0, (alt - 0.1) / 0.35));
    for (const k in shell) { shell[k].material.opacity = shell[k].userData.op * f; shell[k].visible = on[k] && f > 0; }
  }
  ctl.addEventListener("change", sky);
  const img = (src, cross) => new Promise((ok, no) => { const i = new Image(); if (cross) i.crossOrigin = "anonymous"; i.onload = () => ok(i); i.onerror = () => no(new Error("picture failed")); i.src = src; });

  async function loadClouds() {
    try { put("clouds", await img(`${API}/clouds.png?h=${Math.floor(Date.now() / 36e5)}`), 1.0035, 0.75); $("n-clouds").textContent = "3-hourly"; }
    catch (e) { $("n-clouds").textContent = "—"; status("clouds", "bad", e.message); }
  }
  async function loadRain() {
    try {
      const [rd] = await getJSON("/radar"), z = 3, n = 8, f = rd.frames.at(-1), S = 256 * n;
      const flat = document.createElement("canvas"); flat.width = flat.height = S; const fc = flat.getContext("2d");
      const got = await Promise.all(Array.from({ length: n * n }, (_, i) => img(`${rd.host}${f}/256/${z}/${i % n}/${i / n | 0}/2/1_1.png`, true).then(t => (fc.drawImage(t, i % n * 256, (i / n | 0) * 256), 1)).catch(() => 0)));
      if (!got.some(Boolean)) throw new Error("radar pictures failed");
      const out = document.createElement("canvas"); out.width = S; out.height = S / 2; const oc = out.getContext("2d");
      for (let y = 0; y < S / 2; y++) {      // web map -> globe picture, one line at a time
        const lat = (90 - (y + .5) / (S / 2) * 180) * D; if (Math.abs(lat) > 1.4835) continue;
        oc.drawImage(flat, 0, (1 - Math.asinh(Math.tan(lat)) / Math.PI) / 2 * S, S, 1, 0, y, S, 1);
      }
      put("rain", out, 1.0025, 0.95); $("n-rain").textContent = new Date(rd.times.at(-1) * 1000).toLocaleTimeString([], { hour: "numeric", minute: "2-digit" });
    } catch (e) { $("n-rain").textContent = "—"; status("rain", "bad", e.message); }
  }

  // ---------------------------------------------------------------- tides
  let TD = null; const ST = { kind: "tide", a: 0.002 };
  const clock = t => new Date(t * 1000).toLocaleTimeString([], { hour: "numeric", minute: "2-digit" });
  function level(t) {     // NOAA's half-hourly curve; without one, a smooth half wave between a high and a low
    const c = TD.curve || [], i0 = c.findIndex(p => p[0] > t);
    if (i0 > 0) { const a = c[i0 - 1], b = c[i0]; return a[1] + (b[1] - a[1]) * (t - a[0]) / (b[0] - a[0]); }
    const h = TD.hilo; for (let i = 1; i < h.length; i++) if (t >= h[i - 1].t && t <= h[i].t) { const a = h[i - 1], b = h[i]; return (a.ft + b.ft) / 2 + (a.ft - b.ft) / 2 * Math.cos(Math.PI * (t - a.t) / (b.t - a.t)); }
    return null;
  }
  const next = () => TD.hilo.find(x => x.t > Date.now() / 1000);
  let tideAt = "";
  async function loadTides(force) {
    const at = `${ME.lat.toFixed(1)},${ME.lon.toFixed(1)}`; if (!force && at === tideAt) return; tideAt = at;
    try {
      [TD] = await getJSON(`/tides?lat=${ME.lat.toFixed(2)}&lon=${ME.lon.toFixed(2)}`);
      if (!TD.station) { TD = null; $("n-tide").textContent = "no coast"; return; }
      Object.assign(ST, { lat: TD.lat, lon: TD.lon, name: TD.station }); const n = next();
      $("n-tide").textContent = n ? `${n.type === "H" ? "↑ high" : "↓ low"} ${clock(n.t)}` : "…";
    } catch (e) { tideAt = ""; $("n-tide").textContent = "—"; status("tides", "bad", e.message); }
  }
  function curve() {
    const t0 = Date.now() / 1000 - 6 * 3600, t1 = t0 + 36 * 3600, p = []; for (let t = t0; t <= t1; t += 900) { const f = level(t); if (f != null) p.push([t, f]); }
    if (p.length < 2) return "";
    const lo2 = Math.min(...p.map(x => x[1])) - 1.5, hi = Math.max(...p.map(x => x[1])) + 2.5, x = t => (t - t0) / (t1 - t0) * 310, y = f => 110 - (f - lo2) / (hi - lo2) * 100, now = Date.now() / 1000;
    const line = p.map((q, i) => (i ? "L" : "M") + x(q[0]).toFixed(1) + " " + y(q[1]).toFixed(1)).join("");
    return `<svg viewBox="0 0 310 122" style="width:100%;background:rgba(47,211,196,.05);border:1px solid var(--line)"><path d="${line}L${x(p.at(-1)[0])} 122L${x(p[0][0])} 122Z" fill="rgba(47,211,196,.18)"/><path d="${line}" fill="none" stroke="#2fd3c4" stroke-width="2"/>
      <line x1="${x(now)}" x2="${x(now)}" y1="0" y2="122" stroke="#fff" stroke-dasharray="3 3" opacity=".6"/><circle cx="${x(now)}" cy="${y(level(now) ?? 0)}" r="4" fill="#fff"/>
      ${TD.hilo.filter(h => h.t > t0 + 5400 && h.t < t1 - 5400).map(h => `<text x="${x(h.t)}" y="${h.type === "H" ? y(h.ft) - 6 : y(h.ft) + 11}" fill="#cfe8ff" font-size="9" text-anchor="middle">${clock(h.t)}</text>`).join("")}</svg>`;
  }
  function tideHtml() {
    if (!TD) return `<div class="sec">TIDES</div><small style="color:var(--dim)">No tide station within 75 miles of here (US coasts only).</small>`;
    const now = Date.now() / 1000, n = next();
    const p0 = TD.now && now - TD.now.t < 3600 ? level(TD.now.t) : null, off = p0 == null ? 0 : TD.now.ft - p0, lv0 = level(now), f = lv0 == null ? null : lv0 + off;
    return `<div class="sec">TIDES · ${esc(TD.station)}</div>${n ? `<div style="font-size:16px;color:#fff">${n.type === "H" ? "↑ Rising" : "↓ Falling"}${f != null ? " · about " + f.toFixed(1) + " ft now" : ""}</div>` : ""}
      ${Math.abs(off) >= 0.5 ? `<div style="color:${off > 0 ? "var(--amber)" : "var(--dim)"};margin:2px 0 6px">Water is running ${Math.abs(off).toFixed(1)} ft ${off > 0 ? "higher" : "lower"} than predicted. Times below are predictions, so expect the heights to be off by about that much.</div>` : ""}${curve()}
      ${TD.hilo.filter(h => h.t > now).slice(0, 5).map(h => `<div class="kv"><b>${h.type === "H" ? "High tide" : "Low tide"}</b><span>${new Date(h.t * 1000).toLocaleDateString([], { weekday: "short" })} ${clock(h.t)} · ${h.ft.toFixed(1)} ft</span></div>`).join("")}
      ${TD.now ? `<div class="kv"><b>Measured</b><span>${TD.now.ft.toFixed(1)} ft at ${clock(TD.now.t)}</span></div>` : ""}${TD.waterF ? `<div class="kv"><b>Water</b><span>${TD.waterF}°F</span></div>` : ""}
      <small style="color:var(--dim)">NOAA predictions, ${(TD.km * .6214).toFixed(1)} mi away. Not for navigation.</small>`;
  }
  function windHtml() {
    return `<div class="sec">WIND ABOVE ${ME.fix ? "YOU" : "HOME"}</div>` + (W ? LV.map(l => { const keep = lv; lv = l[0]; const s = said(ME.lat, ME.lon); lv = keep; return `<div class="kv"><b>${l[2].split(" (")[0]}</b><span>from ${s.split(" ")[2]} at ${s.split(" ")[0]} kt (${Math.round(parseInt(s) * 1.151)} mph)</span></div>`; }).join("") + `<small style="color:var(--dim)">NOAA GFS forecast</small>` : `<small>loading</small>`);
  }
  X.sets.push(() => on.tide && TD ? [{ pts: [ST], color: "#2fd3c4", size: 7 }] : []);
  X.label.tide = () => { const n = TD && next(); return `🌊 ${esc(ST.name)}${n ? `<br><span style="color:#7f9bb0">${n.type === "H" ? "High" : "Low"} tide ${clock(n.t)}, ${n.ft.toFixed(1)} ft</span>` : ""}`; };
  X.select.tide = () => openSide(`<h2>🌊 Tides</h2>${tideHtml()}${windHtml()}`, "tide");

  const inner = showWx;            // add tides and wind to the weather panel, above the radar
  showWx = function (refresh) {
    inner(refresh); const r = $("radar"); if (!r || $("skyWx")) return;
    const d = document.createElement("div"); d.id = "skyWx"; d.innerHTML = tideHtml() + windHtml(); r.previousElementSibling.before(d);
  };

  // ---------------------------------------------------------------- go
  levels(); loadWind(); loadClouds(); loadRain(); loadTides(); requestAnimationFrame(draw);
  setInterval(loadWind, 30 * 60e3); setInterval(loadClouds, 60 * 60e3); setInterval(loadRain, 10 * 60e3);
  setInterval(() => loadTides(), 60e3); setInterval(() => loadTides(true), 15 * 60e3);
  window.WWSky = { said, get W() { return W; }, shell, put, sky, loadWind, setLevel: x => { lv = x; levels(); hn.fill(0); } };
})();
