/* Jarvis HUD - an animated holographic head inside the Jarvis chat window.
   Served by the Jarvis bridge as Open WebUI's /static/loader.js, so it appears in the browser and the desktop app.
   Shows what Jarvis is doing (thinking, running commands, reading, writing, researching, using helper agents),
   moves its mouth and draws a live waveform while it speaks, and a green wave while you speak.
   No libraries, no network calls except /hud/status on this same server. */
(() => {
  'use strict';
  if (window.__jarvisHud) return; window.__jarvisHud = 1;
  const LS = 'jarvisHud.v1';
  const prefs = (() => { try { return JSON.parse(localStorage.getItem(LS)) || {}; } catch (e) { return {}; } })();
  const savePrefs = () => { try { localStorage.setItem(LS, JSON.stringify(prefs)); } catch (e) {} };
  const reduceMotion = matchMedia('(prefers-reduced-motion: reduce)').matches;

  // ------------------------------------------------------------------ audio taps (voice in and out)
  const AC = window.AudioContext || window.webkitAudioContext;
  let ac = null, outAn = null, micAn = null;
  const tapped = new WeakSet(), playing = new Set();
  const sameOrigin = el => { const s = el.currentSrc || el.src || ''; if (!s || s.startsWith('blob:') || s.startsWith('data:')) return true;
    try { return new URL(s, location.href).origin === location.origin; } catch (e) { return false; } };
  // Passive tap: a copy of the sound (captureStream) feeds the analyser; the real sound path is never touched,
  // so Jarvis can never go silent because of the HUD. Firefox's mozCaptureStream would mute, so it is not used.
  function tap(el) {
    if (tapped.has(el) || !AC || !sameOrigin(el) || typeof el.captureStream !== 'function') return;
    try {
      const st = el.captureStream();
      if (!st.getAudioTracks().length) return;
      ac = ac || new AC();
      if (ac.state !== 'running') ac.resume();
      if (!outAn) { outAn = ac.createAnalyser(); outAn.fftSize = 1024; outAn.smoothingTimeConstant = 0.6; }
      ac.createMediaStreamSource(st).connect(outAn); tapped.add(el);
    } catch (e) { /* no tap - the head uses a synthetic mouth instead */ }
  }
  function track(el) {
    if (!(el instanceof HTMLMediaElement) || el instanceof HTMLVideoElement) return;
    if (el.__jh) return;
    el.__jh = 1;
    el.addEventListener('playing', () => { playing.add(el); tap(el); });
    ['pause', 'ended', 'emptied', 'abort', 'error'].forEach(e => el.addEventListener(e, () => playing.delete(el)));
  }
  // Jarvis's face: every voice clip (an audio Blob turned into a URL) is sent to the face server the moment it exists,
  // so his lip-synced face is ready by the time the clip plays. Falls back to plain audio if the face is unavailable.
  let face = null;                                   // set in mount() when face mode is on and the face server answers
  let faceSince = 0;                                 // when the first face load started
  const faceShown = () => prefs.face !== false && !!face && (face.ok || performance.now() - faceSince < 90000);
  const faceOn = () => prefs.face !== false && face && face.ok;
  const audioBlobs = new Map(), renders = new Map();
  const origCOU = URL.createObjectURL, origROU = URL.revokeObjectURL;
  URL.createObjectURL = function (obj) {
    const url = origCOU.apply(this, arguments);
    try {
      if (obj instanceof Blob && /^audio\//.test(obj.type || '')) {
        audioBlobs.set(url, obj);
        if (faceOn()) renders.set(url, face.prepare(obj));
        if (audioBlobs.size > 40) { const k = audioBlobs.keys().next().value; audioBlobs.delete(k); renders.delete(k); }
      }
    } catch (e) {}
    return url;
  };
  URL.revokeObjectURL = function (url) { setTimeout(() => { audioBlobs.delete(url); renders.delete(url); }, 60000); return origROU.apply(this, arguments); };
  function faceRenderFor(el) {
    if (!faceOn() || el instanceof HTMLVideoElement) return null;
    const src = el.currentSrc || el.src || '';
    let r = renders.get(src);
    if (!r && audioBlobs.has(src)) r = face.prepare(audioBlobs.get(src));
    renders.delete(src);
    return r || null;
  }

  // Speaker choice: every sound Jarvis plays goes to the speaker picked in the HUD (prefs.sink).
  const origPlay = HTMLMediaElement.prototype.play;
  HTMLMediaElement.prototype.play = function () {
    try { track(this); } catch (e) {}
    const el = this, args = arguments;
    const sink = (prefs.sink && typeof el.setSinkId === 'function' && el.sinkId !== prefs.sink && !(el instanceof HTMLVideoElement))
      ? el.setSinkId(prefs.sink).catch(() => {}) : null;
    let r = null; try { r = faceRenderFor(el); } catch (e) {}
    if (r) return Promise.all([sink, face.attach(el, r)]).then(() => origPlay.apply(el, args));
    if (sink) return sink.then(() => origPlay.apply(el, args));
    return origPlay.apply(this, arguments);
  };
  const md = navigator.mediaDevices;
  const ogUM = md && md.getUserMedia ? md.getUserMedia.bind(md) : null;
  let pageTracks = [];                                   // microphones Open WebUI itself opened (its own voice button / call)
  // Mic and camera choice: fill in the picked device unless the page asked for a specific one itself.
  const withPicks = c => {
    if (!c || typeof c !== 'object') return c;
    const pick = (want, id) => {
      if (!want || !id) return want;
      const o = typeof want === 'object' ? Object.assign({}, want) : {};
      if (!o.deviceId) o.deviceId = {exact: id};
      return o;
    };
    return Object.assign({}, c, {audio: pick(c.audio, prefs.mic), video: pick(c.video, prefs.cam)});
  };
  if (ogUM && AC) {
    const og = async c => {
      try { return await ogUM(withPicks(c)); }
      catch (e) { if (e && (e.name === 'OverconstrainedError' || e.name === 'NotFoundError')) return ogUM(c); throw e; }
    };
    md.getUserMedia = async c => {
      const s = await og(c);
      try { s.getAudioTracks().forEach(t => pageTracks.push(t)); pageTracks = pageTracks.filter(t => t.readyState === 'live'); } catch (e) {}
      try { if (s.getAudioTracks().length) { ac = ac || new AC(); const src = ac.createMediaStreamSource(s);
        micAn = ac.createAnalyser(); micAn.fftSize = 1024; src.connect(micAn);
        s.getAudioTracks()[0].addEventListener('ended', () => { micAn = null; }); } } catch (e) {}
      return s;
    };
  }
  const buf = new Float32Array(1024);
  window.__jarvisHudDebug = () => ({audio: ac && ac.state, voiceTap: !!outAn, mic: !!micAn, playing: playing.size, level: level(outAn)});
  function level(an) { if (!an) return 0; an.getFloatTimeDomainData(buf); let s = 0; for (let i = 0; i < buf.length; i++) s += buf[i] * buf[i]; return Math.sqrt(s / buf.length); }

  // ------------------------------------------------------------------ the head (point cloud)
  const RINGS = 30, SEG = 44, rings = [];
  const g = (x, w) => Math.exp(-(x * x) / (w * w));
  function radius(y) {                       // side profile: cranium -> jaw -> chin -> neck
    if (y > -0.35) return 0.86 * Math.sqrt(Math.max(0, 1 - Math.pow((y - 0.1) / 1.06, 2)));
    if (y > -0.98) { const k = (y + 0.35) / -0.63; return 0.80 - 0.40 * k * k; }
    return 0.34;
  }
  for (let j = 0; j <= RINGS; j++) {
    const y = 1.16 - j * (2.6 / RINGS), ring = [];
    for (let i = 0; i < SEG; i++) {
      const t = i / SEG * Math.PI * 2, r = radius(y);
      let x = Math.sin(t) * r * 0.95, z = Math.cos(t) * r * 0.98;
      const front = Math.max(0, Math.cos(t)), ax = Math.abs(x);
      if (y > -1.0 && y < 0.75) {
        z -= front * 0.12 * g(ax - 0.27, 0.13) * g(y - 0.12, 0.11);              // eye sockets
        z += front * 0.05 * g(y - 0.3, 0.06) * g(ax - 0.25, 0.22);                // brow
        z += front * 0.22 * g(x, 0.07) * (y < 0.16 && y > -0.36 ? 1 - Math.abs(y + 0.1) / 0.26 : 0); // nose
        z += front * 0.04 * g(ax - 0.45, 0.12) * g(y + 0.12, 0.12);               // cheekbones
        z += front * 0.05 * g(x, 0.2) * g(y + 0.52, 0.05);                        // lips
        z += front * 0.06 * g(x, 0.22) * g(y + 0.86, 0.08);                       // chin
      }
      if (y < -0.98) { z *= 0.9; if (front > 0.2) z -= 0.05; }
      ring.push({x, y, z, jaw: y < -0.5 && y > -1.0 ? front * Math.min(1, (-0.5 - y) / 0.35) : 0, t});
    }
    rings.push(ring);
  }
  const EYES = [[-0.29, 0.12, 0.71], [0.29, 0.12, 0.71]];

  // ------------------------------------------------------------------ panel
  const css = `
  #jarvis-hud{position:fixed;z-index:2147483000;width:250px;user-select:none;font:500 11px/1.3 "Inter","Segoe UI Variable Text","Segoe UI",Roboto,system-ui,sans-serif;
    color:#bfefff;background:radial-gradient(ellipse at 50% 35%,rgba(10,40,60,.92),rgba(3,10,16,.94));border:1px solid rgba(90,200,255,.35);
    border-radius:16px;box-shadow:0 10px 40px rgba(0,0,0,.55),0 0 24px rgba(60,180,255,.15) inset;backdrop-filter:blur(6px);overflow:hidden}
  #jarvis-hud.min{width:84px;border-radius:42px}
  #jarvis-hud .jh-bar{display:flex;align-items:center;gap:6px;padding:7px 10px 0;cursor:move;letter-spacing:2.5px;font-weight:600;color:#7fdcff}
  #jarvis-hud.min .jh-bar{padding:0;position:absolute;inset:0;z-index:2;opacity:0}
  #jarvis-hud .jh-bar span{flex:1}
  #jarvis-hud button{all:unset;cursor:pointer;color:#7fdcff;padding:0 4px;font-size:14px;line-height:1}
  #jarvis-hud button:hover{color:#fff}
  #jarvis-hud canvas{display:block;width:250px;height:270px}
  #jarvis-hud.min canvas{width:84px;height:84px}
  #jarvis-hud .jh-txt{padding:0 12px 10px;min-height:30px}
  #jarvis-hud.min .jh-txt{display:none}
  #jarvis-hud .jh-state{letter-spacing:2px;font-weight:600;color:#e9fbff}
  #jarvis-hud .jh-label{color:#8fc9dd;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
  #jarvis-hud.hidden{display:none}
  #jarvis-hud .jh-dev{display:none;padding:2px 12px 10px;border-top:1px solid rgba(90,200,255,.2)}
  #jarvis-hud.dev .jh-dev{display:block}
  #jarvis-hud.min .jh-dev{display:none}
  #jarvis-hud .jh-dev label{display:block;margin:7px 0 2px;letter-spacing:1.5px;font-size:9px;color:#7fdcff}
  #jarvis-hud .jh-dev select{width:100%;box-sizing:border-box;background:rgba(5,20,30,.95);color:#dff7ff;border:1px solid rgba(90,200,255,.35);
    border-radius:6px;padding:3px 4px;font:inherit;font-size:11px}
  #jarvis-hud .jh-dev .jh-row{display:flex;gap:6px;margin-top:9px}
  #jarvis-hud .jh-dev .jh-btn{flex:1;text-align:center;padding:5px 0;border:1px solid rgba(90,200,255,.45);border-radius:6px;font-size:10px;letter-spacing:1px}
  #jarvis-hud .jh-dev .jh-note{margin-top:6px;font-size:9.5px;color:#8fc9dd;min-height:12px}
  #jarvis-hud .jh-dev video{display:none;width:100%;margin-top:7px;border-radius:6px;border:1px solid rgba(90,200,255,.3)}
  #jarvis-hud .jh-dev video.on{display:block}
  #jarvis-hud.min .jh-gear{display:none}
  #jarvis-hud.face{width:300px}
  #jarvis-hud.face canvas{width:300px;height:370px}
  #jarvis-hud.face.min{width:84px}
  #jarvis-hud.face.min canvas{width:84px;height:84px}
  #jarvis-hud .jh-dev .jh-chk{display:flex;align-items:center;gap:6px;margin-top:8px;font-size:10px;letter-spacing:1px;color:#7fdcff;cursor:pointer}
  #jarvis-hud .jh-chip{font-size:9px;letter-spacing:1px;color:#8fc9dd;font-weight:500;cursor:pointer;padding:1px 6px;border:1px solid rgba(90,200,255,.25);border-radius:9px}
  #jarvis-hud .jh-chip:hover{color:#fff;border-color:rgba(90,200,255,.6)}
  #jarvis-hud.min .jh-chip,#jarvis-hud.min .jh-sysb{display:none}
  #jarvis-hud .jh-sys{display:none;padding:4px 10px 10px;border-top:1px solid rgba(90,200,255,.2);max-height:max(140px,calc(100vh - 400px));overflow:auto}  #jarvis-hud.sys .jh-sys{display:block}
  #jarvis-hud.min .jh-sys{display:none}
  #jarvis-hud .jh-sys h4{margin:8px 0 4px;font-size:9px;letter-spacing:1.5px;color:#7fdcff;font-weight:600;display:flex;justify-content:space-between}
  #jarvis-hud .jh-sys .jh-s{display:flex;align-items:flex-start;gap:7px;padding:4px 2px;border-bottom:1px solid rgba(90,200,255,.08)}
  #jarvis-hud .jh-sys .jh-dot{flex:none;width:8px;height:8px;border-radius:50%;margin-top:3px;background:#56606a}
  #jarvis-hud .jh-sys .on{background:#45f0a0;box-shadow:0 0 6px #45f0a0}
  #jarvis-hud .jh-sys .wait{background:#ffb347;box-shadow:0 0 6px #ffb347}
  #jarvis-hud .jh-sys .seen{background:#5ac8ff}
  #jarvis-hud .jh-sys .jh-n{color:#e9fbff;font-weight:600}
  #jarvis-hud .jh-sys .jh-d{color:#8fc9dd;font-size:10px}
  #jarvis-hud .jh-sys .jh-act{display:flex;gap:5px;margin-top:4px}
  #jarvis-hud .jh-sys .jh-act button{font-size:9.5px;letter-spacing:1px;padding:2px 7px;border:1px solid rgba(90,200,255,.45);border-radius:5px}
  #jarvis-hud .jh-sys details summary{cursor:pointer;font-size:9px;letter-spacing:1.5px;color:#7fdcff;margin-top:8px}
  #jarvis-hud .jh-sys .jh-foot{margin-top:8px;font-size:9.5px;color:#6fa9bd;display:flex;justify-content:space-between;gap:6px}
  #jarvis-hud .jh-title{cursor:pointer}
  #jarvis-hud .jh-title:hover{color:#fff;text-shadow:0 0 8px rgba(127,220,255,.8)}
  #jarvis-hud .jh-ears{display:none}
  #jarvis-hud.ears .jh-ears{display:block}
  #jarvis-hud .jh-teach{font-size:10.5px;color:#dff7ff;margin-top:7px;line-height:1.45}
  #jarvis-hud .jh-teach:empty{display:none}
  #jarvis-hud .jh-teach i{color:#9fe8ff}
  #jarvis-hud .jh-prof{font-size:9.5px;color:#8fc9dd;margin-top:6px}
  #jarvis-hud-tab{position:fixed;z-index:2147483000;right:0;top:120px;padding:8px 6px;writing-mode:vertical-rl;cursor:pointer;
    font:600 10px "Segoe UI",system-ui,sans-serif;letter-spacing:2px;color:#7fdcff;background:rgba(3,10,16,.9);border:1px solid rgba(90,200,255,.35);
    border-right:0;border-radius:8px 0 0 8px;display:none}`;
  const style = document.createElement('style'); style.textContent = css;
  const box = document.createElement('div'); box.id = 'jarvis-hud'; box.setAttribute('role', 'status'); box.setAttribute('aria-live', 'polite');
  box.innerHTML = '<div class="jh-bar"><span><b class="jh-title" title="Open the network map (Ctrl+Alt+N)">JARVIS</b></span><b class="jh-chip" title="Systems connected to Jarvis">&#8212;</b><button class="jh-mapb" title="Network map and your guardian (Ctrl+Alt+N)">&#9673;</button><button class="jh-sysb" title="Systems connected">&#9638;</button><button class="jh-gear" title="Speaker, microphone and camera">&#9881;</button><button class="jh-min" title="Shrink / expand">&#8211;</button><button class="jh-x" title="Hide (bring back with the JARVIS tab on the right)">&#215;</button></div>' +
    '<canvas></canvas><div class="jh-txt"><div class="jh-state">ONLINE</div><div class="jh-label"></div></div>' +
    '<div class="jh-dev"><div class="jh-chk"><input type="checkbox" class="jh-facechk"> SHOW JARVIS\'S FACE</div>' +
    '<label>SPEAKER (JARVIS\'S VOICE)</label><select class="jh-sink"></select>' +
    '<label>MICROPHONE</label><select class="jh-mic"></select><label>CAMERA</label><select class="jh-cam"></select>' +
    '<div class="jh-row"><button class="jh-btn jh-tspk">TEST SPEAKER</button><button class="jh-btn jh-tcam">TEST CAMERA</button></div>' +
    '<video class="jh-prev" muted playsinline></video><div class="jh-note"></div>' +
    '<div class="jh-ears"><label>VOICE &amp; EYES (EARS)</label>' +
    '<div class="jh-chk"><input type="checkbox" class="jh-wake"> LISTEN FOR \u201cJARVIS\u201d</div>' +
    '<div class="jh-chk"><input type="checkbox" class="jh-onlyme"> ONLY ANSWER MY VOICE</div>' +
    '<div class="jh-chk"><input type="checkbox" class="jh-eyes"> LOOK WHO\'S THERE WHEN I CALL</div>' +
    '<div class="jh-row"><button class="jh-btn jh-tvoice">TEACH MY VOICE</button><button class="jh-btn jh-tface">TEACH MY FACE</button></div>' +
    '<div class="jh-teach"></div><div class="jh-prof"></div></div></div>' +
    '<div class="jh-sys"></div>';
  const tab = document.createElement('div'); tab.id = 'jarvis-hud-tab'; tab.textContent = 'JARVIS';
  const cv = box.querySelector('canvas'), ctx = cv.getContext('2d');
  const elState = box.querySelector('.jh-state'), elLabel = box.querySelector('.jh-label');
  function place() {
    const W = box.offsetWidth || 250, H = box.offsetHeight || 320;
    const x = Math.max(0, Math.min(Math.max(0, prefs.x ?? innerWidth - W - 18), innerWidth - W)),
          y = Math.max(0, Math.min(Math.max(0, prefs.y ?? 70), innerHeight - H));   // never above the top: the bar must stay reachable
    box.style.left = x + 'px'; box.style.top = y + 'px';
  }
  function applyPrefs() {
    box.classList.toggle('min', !!prefs.min); box.classList.toggle('hidden', !!prefs.hidden);
    box.classList.toggle('face', faceShown());
    tab.style.display = prefs.hidden ? 'block' : 'none'; place();
  }
  // ------------------------------------------------------------------ device picker (speaker, mic, camera)
  const dev = sel => box.querySelector(sel);
  const note = txt => { dev('.jh-note').textContent = txt || ''; };
  let camStream = null;
  const stopCam = () => { if (camStream) camStream.getTracks().forEach(t => t.stop()); camStream = null;
    const v = dev('.jh-prev'); v.srcObject = null; v.classList.remove('on'); dev('.jh-tcam').textContent = 'TEST CAMERA'; };
  async function fillDevices(ask) {
    if (!md || !md.enumerateDevices) { note('This window cannot list devices.'); return; }
    let list = await md.enumerateDevices();
    if (ask && ogUM && !list.some(d => d.label)) {   // labels only appear after access is allowed once
      try { const s = await ogUM({audio: true, video: true}).catch(() => ogUM({audio: true})); s.getTracks().forEach(t => t.stop()); } catch (e) {}
      list = await md.enumerateDevices();
    }
    const fill = (sel, kind, key, def) => {
      const el = dev(sel), ds = list.filter(d => d.kind === kind && d.deviceId !== 'communications');
      el.innerHTML = '';
      const o0 = document.createElement('option'); o0.value = ''; o0.textContent = def; el.appendChild(o0);
      ds.filter(d => d.deviceId !== 'default').forEach((d, i) => {
        const o = document.createElement('option'); o.value = d.deviceId; o.textContent = d.label || (kind + ' ' + (i + 1)); el.appendChild(o); });
      if (prefs[key] && !ds.some(d => d.deviceId === prefs[key])) { prefs[key] = ''; savePrefs(); }
      el.value = prefs[key] || '';
    };
    fill('.jh-sink', 'audiooutput', 'sink', 'Windows default speaker');
    fill('.jh-mic', 'audioinput', 'mic', 'Windows default microphone');
    fill('.jh-cam', 'videoinput', 'cam', 'Default camera');
    if (!HTMLMediaElement.prototype.setSinkId) note('This window cannot pick a speaker; Windows default is used.');
  }
  const pickName = sel => { const el = dev(sel); return el.options[el.selectedIndex] ? el.options[el.selectedIndex].textContent : ''; };
  dev('.jh-sink').onchange = e => { prefs.sink = e.target.value; savePrefs(); note('Jarvis will speak through: ' + pickName('.jh-sink')); };
  dev('.jh-mic').onchange = e => { prefs.mic = e.target.value; savePrefs(); note('Microphone set. It is used from your next voice call.'); };
  dev('.jh-cam').onchange = e => { prefs.cam = e.target.value; savePrefs(); note('Camera set.'); if (camStream) { stopCam(); dev('.jh-tcam').click(); } };
  dev('.jh-tspk').onclick = async e => {
    e.stopPropagation(); note('Asking Jarvis to speak...');
    try {
      const r = await fetch('/api/v1/audio/speech', {method: 'POST', headers: {'Content-Type': 'application/json', Authorization: 'Bearer ' + localStorage.getItem('token')},
        body: JSON.stringify({input: 'Testing. If you can hear me, this is the right speaker.', model: 'kokoro', voice: 'bm_george'})});
      if (!r.ok) throw new Error('HTTP ' + r.status);
      const a = new Audio(URL.createObjectURL(await r.blob()));
      await a.play(); note('Playing on: ' + pickName('.jh-sink'));
    } catch (err) { note('Speaker test failed: ' + (err.message || err)); }
  };
  dev('.jh-tcam').onclick = async e => {
    e.stopPropagation();
    if (camStream) { stopCam(); note(''); return; }
    try {
      camStream = await ogUM(withPicks({video: true}));
      const v = dev('.jh-prev'); v.srcObject = camStream; v.classList.add('on'); await v.play();
      dev('.jh-tcam').textContent = 'STOP CAMERA'; note('This is what Jarvis sees in a video call.'); place();
    } catch (err) { note('Camera failed: ' + (err.message || err.name)); }
  };
  dev('.jh-facechk').checked = prefs.face !== false;
  dev('.jh-facechk').onchange = e => { prefs.face = e.target.checked; savePrefs(); applyPrefs();
    if (prefs.face && !(face && face.ok)) loadFace(); note(prefs.face ? (face && face.ok ? 'Face on.' : 'Loading face...') : 'Hologram head on.'); };
  box.querySelector('.jh-gear').onclick = e => {
    e.stopPropagation(); const on = !box.classList.contains('dev'); box.classList.toggle('dev', on);
    if (on) fillDevices(true).then(place); else { stopCam(); place(); }
  };
  if (md && md.addEventListener) md.addEventListener('devicechange', () => { if (box.classList.contains('dev')) fillDevices(false); });
  box.querySelector('.jh-min').onclick = e => { e.stopPropagation(); prefs.min = !prefs.min; savePrefs(); applyPrefs(); };
  box.querySelector('.jh-x').onclick = e => { e.stopPropagation(); prefs.hidden = true; savePrefs(); applyPrefs(); };
  tab.onclick = () => { prefs.hidden = false; savePrefs(); applyPrefs(); };
  box.addEventListener('dblclick', () => { if (prefs.min) { prefs.min = false; savePrefs(); applyPrefs(); } });
  (() => {   // drag by the title bar (or anywhere when shrunk)
    let d = null;
    box.addEventListener('pointerdown', e => {
      if (!e.target.closest('.jh-bar') || e.target.closest('button, .jh-chip, .jh-title')) return;
      d = [e.clientX - box.offsetLeft, e.clientY - box.offsetTop, 0]; box.setPointerCapture(e.pointerId);
    });
    box.addEventListener('pointermove', e => { if (!d) return; d[2]++; prefs.x = e.clientX - d[0]; prefs.y = e.clientY - d[1]; place(); });
    box.addEventListener('pointerup', () => { if (d) { if (d[2] < 3 && prefs.min) { prefs.min = false; applyPrefs(); } savePrefs(); } d = null; });
  })();
  addEventListener('resize', place);

  // ------------------------------------------------------------------ network map + guardian: the ◉ button, the title, or Ctrl+Alt+N
  function loadScript(src) {
    return new Promise((ok, no) => { const s = document.createElement('script'); s.src = src + '?v=' + Date.now(); s.onload = ok; s.onerror = no; document.head.appendChild(s); });
  }
  async function openMap() {
    try { if (!window.JarvisNet) await loadScript('/hud/netmap.js'); window.JarvisNet.toggle(); }
    catch (e) { elLabel.textContent = 'Network map unavailable'; }
  }
  window.__jarvisOpenHome = async () => { try { if (!window.JarvisNet) await loadScript('/hud/netmap.js'); window.JarvisNet.home(); } catch (e) {} };
  box.querySelector('.jh-title').onclick = e => { e.stopPropagation(); openMap(); };
  box.querySelector('.jh-mapb').onclick = e => { e.stopPropagation(); openMap(); };
  addEventListener('keydown', e => { if (e.ctrlKey && e.altKey && (e.key === 'n' || e.key === 'N')) { e.preventDefault(); openMap(); } });

  // ------------------------------------------------------------------ Ears (optional): wake word, teach my voice / face (ears.js)
  let statusTxt = '', statusUntil = 0;
  window.__jarvisHudApi = {
    prefs, savePrefs,
    speaking: () => playing.size > 0,
    owuiRecording: () => pageTracks.some(t => t.readyState === 'live'),
    rawMic: c => ogUM ? ogUM(withPicks(c)).catch(e => (e && (e.name === 'OverconstrainedError' || e.name === 'NotFoundError')) ? ogUM(c) : Promise.reject(e)) : Promise.reject(new Error('no microphone access')),
    status: (txt, ms) => { statusTxt = txt; statusUntil = performance.now() + (ms || 3000); }
  };
  const earsReady = () => window.JarvisEars ? Promise.resolve() : loadScript('/hud/ears.js');
  const teachEl = dev('.jh-teach'), profEl = dev('.jh-prof');
  async function showProfile() {
    try { await earsReady(); const p = await window.JarvisEars.profile();
      profEl.textContent = p ? `Voice: ${p.voice_samples ? p.voice_samples + ' samples' + (p.voice_learned ? ' + ' + p.voice_learned + ' learned' : '') : 'not taught'} · ` +
        `Face: ${p.face_samples ? p.face_samples + ' samples' : 'not taught'} · hearing on ${p.device}` : 'Ears is not answering.';
    } catch (e) { profEl.textContent = 'Ears is not answering.'; }
  }
  const setWake = async on => {
    try { await earsReady(); const ok = await window.JarvisEars.setWake(on); prefs.earsWake = ok; savePrefs(); dev('.jh-wake').checked = ok;
      note(ok ? 'Listening for \u201cJarvis\u201d. Audio goes only to your own server, never stored.' : 'Wake word off.'); }
    catch (e) { prefs.earsWake = false; savePrefs(); dev('.jh-wake').checked = false; note('Microphone not available: ' + (e.message || e.name)); }
  };
  dev('.jh-wake').checked = !!prefs.earsWake; dev('.jh-onlyme').checked = !!prefs.earsOnlyMe; dev('.jh-eyes').checked = !!prefs.earsEyes;
  dev('.jh-wake').onchange = e => setWake(e.target.checked);
  dev('.jh-onlyme').onchange = e => { prefs.earsOnlyMe = e.target.checked; savePrefs();
    note(prefs.earsOnlyMe ? 'Jarvis will ignore \u201cJarvis, ...\u201d from other voices. Teach your voice first.' : 'Any voice can call Jarvis.'); };
  dev('.jh-eyes').onchange = e => { prefs.earsEyes = e.target.checked; savePrefs();
    note(prefs.earsEyes ? 'The camera turns on for about a second when you call, to see who it is. Teach your face first.' : 'Camera stays off.'); };
  let teaching = false;
  const teach = async (kind) => {
    if (teaching) return; teaching = true;
    const ui = (html, state) => { teachEl.innerHTML = html; if (state) window.__jarvisHudApi.status(state, 4000); };
    const wasWake = !!prefs.earsWake;
    try {
      await earsReady(); if (wasWake) await window.JarvisEars.setWake(false);
      const n = kind === 'voice' ? await window.JarvisEars.teachVoice(ui) : await window.JarvisEars.teachFace(ui, dev('.jh-prev'));
      ui(`Done: ${n} new ${kind} sample${n === 1 ? '' : 's'}. Jarvis keeps learning your voice from now on when it is sure it is you.`);
      setTimeout(() => { teachEl.innerHTML = ''; place(); }, 9000);
    } catch (e) { ui('Could not finish: ' + (e.message || e.name)); }
    finally { teaching = false; if (wasWake) await window.JarvisEars.setWake(true); showProfile(); place(); }
  };
  dev('.jh-tvoice').onclick = e => { e.stopPropagation(); teach('voice'); };
  dev('.jh-tface').onclick = e => { e.stopPropagation(); teach('face'); };
  box.querySelector('.jh-gear').addEventListener('click', () => { if (box.classList.contains('dev') && box.classList.contains('ears')) showProfile(); });
  fetch('/hud/config', {headers: {Authorization: 'Bearer ' + (localStorage.getItem('token') || '')}, cache: 'no-store'})
    .then(r => r.ok ? r.json() : {}).then(c => {
      box.classList.toggle('ears', !!c.ears);
      if (c.ears && prefs.earsWake) {                  // turn the wake word back on after a reload (needs the page to be allowed the mic)
        const start = () => setWake(true).then(place);
        if (navigator.permissions) navigator.permissions.query({name: 'microphone'}).then(p => { if (p.state === 'granted') start(); else addEventListener('pointerdown', start, {once: true}); }).catch(() => addEventListener('pointerdown', start, {once: true}));
        else addEventListener('pointerdown', start, {once: true});
      }
    }).catch(() => {});

  // ------------------------------------------------------------------ systems connected (Jarvis Hands + network scan)
  const sysEl = box.querySelector('.jh-sys'), chip = box.querySelector('.jh-chip');
  const esc = s => String(s == null ? '' : s).replace(/[&<>"']/g, c => ({'&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;'}[c]));
  const ago = s => s == null ? 'never' : s < 60 ? 'just now' : s < 3600 ? (s / 60 | 0) + ' min ago' : s < 86400 ? (s / 3600 | 0) + ' h ago' : (s / 86400 | 0) + ' d ago';
  const OSN = {windows: 'Windows', macos: 'Mac', linux: 'Linux'};
  let SYS = null, sysNote = '';
  async function pollSystems() {
    const tok = localStorage.getItem('token'); if (!tok) return;
    try {
      const r = await fetch('/hud/systems', {headers: {Authorization: 'Bearer ' + tok}, cache: 'no-store'});
      if (!r.ok) { SYS = SYS || null; chip.textContent = '—'; return; }
      SYS = await r.json();
    } catch (e) { return; }
    const on = SYS.systems.filter(s => s.online).length, all = SYS.systems.length;
    chip.textContent = on + '/' + all + (SYS.pending.length ? ' +' + SYS.pending.length : '');
    chip.title = on + ' of ' + all + ' connected computers online' + (SYS.pending.length ? ', ' + SYS.pending.length + ' waiting for your approval' : '');
    if (box.classList.contains('sys') && !sysHover) renderSystems();     // never redraw under the pointer: a click would be lost
  }
  let sysHover = false;
  sysEl.addEventListener('pointerenter', () => { sysHover = true; });
  sysEl.addEventListener('pointerleave', () => { sysHover = false; if (box.classList.contains('sys')) renderSystems(); });
  function renderSystems() {
    if (!SYS) { sysEl.innerHTML = '<h4>SYSTEMS CONNECTED</h4><div class="jh-d">Loading...</div>'; return; }
    const S2 = SYS, h = [];
    const on = S2.systems.filter(s => s.online).length;
    h.push(`<h4><span>SYSTEMS CONNECTED</span><span>${on}/${S2.systems.length} ONLINE</span></h4>`);
    if (!S2.systems.length) h.push('<div class="jh-d">No computers connected yet.</div>');
    S2.systems.forEach(s => {
      const d = [OSN[s.os] || s.os, s.online ? 'online' : 'offline, last seen ' + ago(s.last_seen), s.ip, s.screen ? s.screen[0] + '×' + s.screen[1] : '', s.paused ? 'PAUSED' : ''].filter(Boolean).join(' · ');
      h.push(`<div class="jh-s"><i class="jh-dot ${s.online ? 'on' : ''}"></i><div><div class="jh-n">${esc(s.name)}</div><div class="jh-d">${esc(d)}</div></div></div>`);
    });
    if (S2.pending.length) {
      h.push('<h4><span>WAITING FOR YOUR OK</span></h4>');
      S2.pending.forEach(p => h.push(`<div class="jh-s"><i class="jh-dot wait"></i><div><div class="jh-n">${esc(p.name)}</div>` +
        `<div class="jh-d">${esc((OSN[p.os] || p.os) + ' · asked ' + p.asked + ' from ' + (p.from || '?'))}</div>` +
        (S2.admin ? `<div class="jh-act"><button data-a="approve" data-n="${esc(p.name)}">APPROVE</button><button data-a="reject" data-n="${esc(p.name)}">REJECT</button></div>` : '') +
        '</div></div>'));
    }
    const lab = S2.found.filter(f => !f.enrolled && f.kind !== 'device'), other = S2.found.filter(f => !f.enrolled && f.kind === 'device');
    if (lab.length) {
      h.push('<h4><span>LAB MACHINES, NOT CONNECTED</span></h4>');
      lab.forEach(f => h.push(`<div class="jh-s"><i class="jh-dot ${f.up ? 'seen' : ''}"></i><div><div class="jh-n">${esc(f.name || f.ip)}</div>` +
        `<div class="jh-d">${esc([f.vmid ? 'VM ' + f.vmid : '', f.up ? 'on the network' : (f.status || 'not answering'), f.ip].filter(Boolean).join(' · '))}</div></div></div>`));
    }
    if (other.length) {
      h.push(`<details><summary>OTHER DEVICES ON THE NETWORK (${other.length})</summary>`);
      other.forEach(f => h.push(`<div class="jh-s"><i class="jh-dot seen"></i><div><div class="jh-n">${esc(f.name || 'Unknown device')}</div><div class="jh-d">${esc(f.ip + (f.mac ? ' · ' + f.mac : ''))}</div></div></div>`));
      h.push('</details>');
    }
    const ins = S2.installers || {};
    if (S2.admin && (ins.windows || ins.macos)) {
      h.push('<details><summary>ADD A COMPUTER</summary><div class="jh-d" style="margin:4px 0">Run this on the computer, then approve it here. It checks the download\'s SHA-384 checksum before installing.</div>');
      [['windows', 'WINDOWS (PowerShell)'], ['macos', 'MAC (Terminal)']].forEach(([k, label]) => { if (ins[k]) h.push(
        `<div class="jh-d" style="margin-top:6px;color:#7fdcff;letter-spacing:1px">${label}</div>` +
        `<textarea readonly rows="3" style="width:100%;box-sizing:border-box;font:10px/1.3 monospace;background:rgba(5,20,30,.95);color:#dff7ff;border:1px solid rgba(90,200,255,.35);border-radius:5px">${esc(ins[k])}</textarea>` +
        `<div class="jh-act"><button data-a="copy" data-n="${k}">COPY</button></div>`); });
      h.push('</details>');
    }
    h.push(`<div class="jh-foot"><span>${esc(sysNote || (S2.scan_error ? 'Scan: ' + S2.scan_error : 'Network checked ' + ago(S2.scanned)))}</span>` +
      (S2.admin ? '<button data-a="rescan">RESCAN</button>' : '') + '</div>');
    sysEl.innerHTML = h.join('');
  }
  sysEl.addEventListener('click', async e => {
    const b = e.target.closest('button[data-a]'); if (!b) return; e.stopPropagation();
    const a = b.dataset.a, n = b.dataset.n || '';
    if (a === 'copy') { try { await navigator.clipboard.writeText((SYS.installers || {})[n] || ''); b.textContent = 'COPIED'; } catch (err) { b.textContent = 'SELECT + COPY'; } return; }
    if (a === 'reject' && !confirm('Reject ' + n + '? It will not be able to connect.')) return;
    b.disabled = true; b.textContent = a === 'approve' ? 'APPROVING...' : a === 'reject' ? 'REJECTING...' : 'SCANNING...';
    try {
      const r = await fetch('/hud/systems/' + a, {method: 'POST', headers: {'Content-Type': 'application/json', Authorization: 'Bearer ' + localStorage.getItem('token')}, body: JSON.stringify({name: n})});
      const j = await r.json().catch(() => ({}));
      sysNote = a === 'rescan' ? 'Scanning the network...' : (j.message || (r.ok ? 'Done' : 'Failed'));
    } catch (err) { sysNote = 'Failed: ' + (err.message || err); }
    setTimeout(() => { sysNote = ''; pollSystems(); }, a === 'rescan' ? 25000 : 6000);
    sysHover = false; await pollSystems(); renderSystems();
  });
  const toggleSys = e => { e.stopPropagation(); const on = !box.classList.contains('sys'); box.classList.toggle('sys', on);
    if (on) { renderSystems(); pollSystems(); } place(); };
  box.querySelector('.jh-sysb').onclick = toggleSys; chip.onclick = toggleSys;
  setInterval(() => { if (!document.hidden && !prefs.hidden && (box.classList.contains('sys') || Math.random() < 0.25)) pollSystems(); }, 15000);

  // ------------------------------------------------------------------ status from the bridge
  let S = {phase: 'offline', kind: 'idle', label: '', agents: []}, lastOk = 0;
  async function poll() {
    const tok = localStorage.getItem('token');
    if (!tok) { S = {phase: 'signed-out', kind: 'idle', label: '', agents: []}; return; }
    try {
      const r = await fetch('/hud/status', {headers: {Authorization: 'Bearer ' + tok}, cache: 'no-store'});
      if (r.status === 401) { S = {phase: 'signed-out', kind: 'idle', label: 'Sign in to Jarvis', agents: []}; return; }
      if (!r.ok) throw 0;
      const n = await r.json();
      if (n.kind !== S.kind && n.kind === 'done') flashAt = performance.now();
      S = n; lastOk = Date.now();
    } catch (e) { if (Date.now() - lastOk > 6000) S = {phase: 'offline', kind: 'idle', label: 'Brain offline', agents: []}; }
  }
  setInterval(() => { if (!document.hidden && !prefs.hidden) poll(); }, 800);

  // ------------------------------------------------------------------ drawing
  const PAL = {idle: [90, 200, 255], think: [120, 210, 255], shell: [70, 255, 190], read: [110, 190, 255], write: [255, 178, 70],
               web: [90, 240, 230], agent: [255, 205, 90], error: [255, 80, 80], done: [255, 215, 110]};
  let liveAt = -1e9, col = [90, 200, 255], yaw = 0, mouth = 0, micLvl = 0, flashAt = -1e9, spin = 0, scanY = 0;
  const glyphs = [], drones = [];
  const mix = (a, b, k) => a.map((v, i) => v + (b[i] - v) * k);
  const rgba = (c, a) => `rgba(${c[0] | 0},${c[1] | 0},${c[2] | 0},${a})`;
  let last = performance.now();

  function frame(now) {
    requestAnimationFrame(frame);
    if (document.hidden || prefs.hidden) return;
    const dt = Math.min(0.1, (now - last) / 1000); last = now;
    const t = now / 1000, mini = !!prefs.min;
    const faceMode = faceShown();                      // also in the small (minimized) panel
    if (box.classList.contains('face') !== faceMode) applyPrefs();
    const dpr = Math.min(2, devicePixelRatio || 1), W = mini ? 84 : faceMode ? 300 : 250, H = mini ? 84 : faceMode ? 370 : 270;
    if (cv.width !== W * dpr || cv.height !== H * dpr) { cv.width = W * dpr; cv.height = H * dpr; }
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0); ctx.clearRect(0, 0, W, H);

    const speaking = playing.size > 0, outL = level(outAn), inL = level(micAn);
    let kind = S.kind || 'idle';
    if (S.phase === 'offline' || S.phase === 'signed-out') kind = 'idle';
    const target = S.phase === 'offline' ? [110, 120, 130] : (PAL[kind] || PAL.idle);
    col = mix(col, speaking && kind === 'idle' ? [150, 225, 255] : target, Math.min(1, dt * 4));
    const flash = Math.max(0, 1 - (now - flashAt) / 900);
    if (outL > 0.003) liveAt = now;
    const live = speaking && now - liveAt < 600;   // real voice data, otherwise a synthetic mouth
    const amp = live ? Math.min(1, outL * 7) : (speaking ? 0.35 + 0.3 * Math.abs(Math.sin(t * 13) * Math.sin(t * 7.3)) : 0);
    mouth += ((speaking ? amp : 0) - mouth) * Math.min(1, dt * 18);
    micLvl += (Math.min(1, inL * 9) - micLvl) * Math.min(1, dt * 12);

    const busy = S.phase === 'working', rate = reduceMotion ? 0.15 : busy ? (kind === 'think' ? 1.3 : 0.9) : 0.35;
    spin += dt * rate;
    yaw = Math.sin(t * (busy ? 0.6 : 0.3)) * (kind === 'read' ? 0.25 : 0.55) + (kind === 'agent' ? Math.sin(t * 0.9) * 0.25 : 0);
    const pitch = -0.08 + Math.sin(t * 0.45) * 0.05 + (kind === 'read' ? 0.12 : 0);
    const cx = W / 2, cy = mini ? H * 0.52 : 112, scale = mini ? 30 : 66, breathe = 1 + Math.sin(t * 1.7) * 0.012;
    const cyaw = Math.cos(yaw), syaw = Math.sin(yaw), cp = Math.cos(pitch), sp = Math.sin(pitch);
    const proj = (x, y, z) => {
      const x1 = x * cyaw + z * syaw, z1 = -x * syaw + z * cyaw, y1 = y * cp - z1 * sp, z2 = y * sp + z1 * cp;
      const f = 3.2 / (3.2 - z2 * 0.9);
      return [cx + x1 * scale * f * breathe, cy - y1 * scale * f * breathe, z2];
    };

    if (faceMode) {   // Jarvis's real face in its holographic frame, instead of the point-cloud head
      face.draw(now, col, busy, mini ? {cy: 0.5, r: 0.44} : {cy: 150 / 370, r: 0.35});
      ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    } else {
    // background rings (HUD)
    ctx.save(); ctx.translate(cx, cy);
    const R = scale * 1.55;
    for (let k = 0; k < 3; k++) {
      const rr = R * (0.86 + k * 0.12), a0 = spin * (k % 2 ? -1 : 1) * (1 + k * 0.4);
      ctx.strokeStyle = rgba(col, 0.18 + 0.1 * k + flash * 0.4); ctx.lineWidth = k === 1 ? 2 : 1;
      for (let s = 0; s < 3 + k; s++) { const a = a0 + s * Math.PI * 2 / (3 + k); ctx.beginPath(); ctx.arc(0, 0, rr, a, a + 0.9 - k * 0.15); ctx.stroke(); }
    }
    if (!mini) {
      ctx.strokeStyle = rgba(col, 0.22);
      for (let i = 0; i < 72; i++) { const a = i / 72 * Math.PI * 2 + spin * 0.2, r1 = R * 1.18, r2 = r1 + (i % 6 ? 3 : 7);
        ctx.beginPath(); ctx.moveTo(Math.cos(a) * r1, Math.sin(a) * r1); ctx.lineTo(Math.cos(a) * r2, Math.sin(a) * r2); ctx.stroke(); }
    }
    ctx.restore();

    // web: a wire globe orbiting the head
    if (kind === 'web') for (let k = 0; k < 3; k++) {
      ctx.strokeStyle = rgba(col, 0.35); ctx.beginPath();
      for (let i = 0; i <= 48; i++) { const a = i / 48 * Math.PI * 2, tilt = k * 1.05 + spin * 0.6;
        const p = proj(Math.cos(a) * 1.35, Math.sin(a) * Math.sin(tilt) * 1.35, Math.sin(a) * Math.cos(tilt) * 1.35);
        i ? ctx.lineTo(p[0], p[1]) : ctx.moveTo(p[0], p[1]); }
      ctx.stroke();
    }

    // the head: contour lines + points
    scanY = kind === 'shell' ? Math.sin(t * 2.2) * 1.2 : scanY;
    const jawOpen = mouth * 0.16;
    const P = rings.map(ring => ring.map(v => {
      let y = v.y - v.jaw * jawOpen, x = v.x, z = v.z;
      if (kind === 'think' && !reduceMotion) { const n = Math.sin(v.t * 5 + v.y * 9 + t * 6) * 0.012; x += n; z += n; }
      if (kind === 'error') x += (Math.random() - 0.5) * 0.03;
      const p = proj(x, y, z); p.push(v.y); return p;
    }));
    ctx.lineWidth = 1;
    for (let j = 0; j < P.length; j++) {
      const ring = P[j];
      for (let i = 0; i < SEG; i++) {
        const a = ring[i], b = ring[(i + 1) % SEG], dep = (a[2] + b[2]) / 2;
        let al = 0.07 + 0.38 * Math.max(0, (dep + 0.9) / 1.8);
        let c = col;
        if (kind === 'shell' && Math.abs(a[3] - scanY) < 0.09) { c = [180, 255, 220]; al = 0.95; }
        ctx.strokeStyle = rgba(c, al); ctx.beginPath(); ctx.moveTo(a[0], a[1]); ctx.lineTo(b[0], b[1]); ctx.stroke();
        if (i % 4 === 0 && j < P.length - 1) {
          const d = P[j + 1][i]; ctx.strokeStyle = rgba(c, al * 0.55); ctx.beginPath(); ctx.moveTo(a[0], a[1]); ctx.lineTo(d[0], d[1]); ctx.stroke();
        }
      }
    }
    if (!mini) for (let j = 0; j < P.length; j += 2) for (let i = 0; i < SEG; i += 2) {
      const p = P[j][i]; if (p[2] < 0) continue;
      const tw = kind === 'think' ? 0.5 + 0.5 * Math.sin(i * 3.1 + j * 1.7 + t * 9) : 1;
      ctx.fillStyle = rgba(mix(col, [255, 255, 255], 0.5), (0.25 + 0.5 * p[2]) * tw); ctx.fillRect(p[0] - 0.7, p[1] - 0.7, 1.4, 1.4);
    }
    // eyes
    for (const e of EYES) {
      const p = proj(e[0], e[1], e[2]); if (p[2] < 0.1) continue;
      const br = (S.phase === 'offline' ? 0.25 : 0.7) + (speaking ? 0.3 * amp : 0) + (busy ? 0.15 * Math.sin(t * 5) : 0) + flash * 0.5;
      const rad = (mini ? 3 : 6) * (1 + 0.3 * br);
      const gr = ctx.createRadialGradient(p[0], p[1], 0, p[0], p[1], rad * 2.2);
      gr.addColorStop(0, rgba([255, 255, 255], Math.min(1, br))); gr.addColorStop(0.3, rgba(col, Math.min(1, br * 0.9))); gr.addColorStop(1, rgba(col, 0));
      ctx.fillStyle = gr; ctx.beginPath(); ctx.arc(p[0], p[1], rad * 2.2, 0, Math.PI * 2); ctx.fill();
    }
    // scan plane edge (shell)
    if (kind === 'shell') { const p = proj(0, scanY, 0); ctx.strokeStyle = rgba([180, 255, 220], 0.5); ctx.beginPath();
      ctx.ellipse(p[0], p[1], scale * 1.05, scale * 0.16, 0, 0, Math.PI * 2); ctx.stroke(); }
    // read: glyphs streaming into the head
    if (kind === 'read' || kind === 'shell') {
      if (glyphs.length < (mini ? 6 : 26) && Math.random() < 0.6) { const a = Math.random() * Math.PI * 2;
        glyphs.push({x: cx + Math.cos(a) * W * 0.6, y: cy + Math.sin(a) * H * 0.5, c: '01ABCDEF<>/{}$#'[(Math.random() * 15) | 0], life: 1}); }
    }
    ctx.font = '10px Consolas,monospace';
    for (let i = glyphs.length - 1; i >= 0; i--) {
      const q = glyphs[i]; q.x += (cx - q.x) * dt * 2.2; q.y += (cy - q.y) * dt * 2.2; q.life -= dt * 0.9;
      if (q.life <= 0 || Math.hypot(q.x - cx, q.y - cy) < 12) { glyphs.splice(i, 1); continue; }
      ctx.fillStyle = rgba(col, q.life * 0.8); ctx.fillText(q.c, q.x, q.y);
    }
    // agents: orbiting drones, one per helper
    const nAg = kind === 'agent' || (S.agents && S.agents.length) ? Math.max(1, Math.min(6, (S.agents || []).length)) : 0;
    while (drones.length < nAg) drones.push({a: Math.random() * 6.28, e: 0});
    drones.forEach((d, i) => {
      d.e += ((i < nAg ? 1 : 0) - d.e) * Math.min(1, dt * 3); d.a += dt * (0.9 + i * 0.13);
      if (d.e < 0.02) return;
      const tilt = 0.5 + i * 0.7, p = proj(Math.cos(d.a) * 1.45, Math.sin(d.a) * Math.sin(tilt) * 0.6, Math.sin(d.a) * Math.cos(tilt) * 1.45);
      const r = (mini ? 2.5 : 5) * (0.8 + 0.3 * p[2]) * d.e;
      ctx.fillStyle = rgba([255, 215, 120], 0.85 * d.e); ctx.beginPath(); ctx.arc(p[0], p[1], r, 0, Math.PI * 2); ctx.fill();
      ctx.strokeStyle = rgba([255, 215, 120], 0.35 * d.e); ctx.beginPath(); ctx.arc(p[0], p[1], r * 2, 0, Math.PI * 2); ctx.stroke();
      if (!mini && S.agents && S.agents[i]) { ctx.fillStyle = rgba([255, 230, 170], 0.75 * d.e); ctx.font = '9px "Segoe UI",system-ui,sans-serif';
        ctx.fillText(String(S.agents[i]).slice(0, 18), p[0] + 8, p[1] + 3); }
    });
    while (drones.length > nAg && drones[drones.length - 1].e < 0.02) drones.pop();
    // write: amber pulse ring
    if (kind === 'write') { const k = (t * 1.2) % 1; ctx.strokeStyle = rgba(col, 0.6 * (1 - k)); ctx.lineWidth = 2;
      ctx.beginPath(); ctx.arc(cx, cy, scale * (0.9 + k * 0.9), 0, Math.PI * 2); ctx.stroke(); ctx.lineWidth = 1; }
    // done: gold ripple
    if (flash > 0) { ctx.strokeStyle = rgba(PAL.done, flash); ctx.lineWidth = 2; ctx.beginPath(); ctx.arc(cx, cy, scale * (2.1 - flash), 0, Math.PI * 2); ctx.stroke(); ctx.lineWidth = 1; }
    }   // end of point-cloud head

    // waveform strip: Jarvis's voice (blue) and yours (green)
    if (!mini) {
      const wy = faceMode ? 330 : 236, ww = W - 28, x0 = 14;
      ctx.strokeStyle = rgba(col, 0.15); ctx.beginPath(); ctx.moveTo(x0, wy); ctx.lineTo(x0 + ww, wy); ctx.stroke();
      const drawWave = (an, c, gain, fake) => {
        ctx.strokeStyle = rgba(c, 0.9); ctx.lineWidth = 1.6; ctx.shadowColor = rgba(c, 0.9); ctx.shadowBlur = 8; ctx.beginPath();
        if (an) an.getFloatTimeDomainData(buf);
        for (let i = 0; i <= 120; i++) {
          let v;
          if (an) v = buf[Math.floor(i / 120 * (buf.length - 1))] * gain;
          else v = fake * Math.sin(i * 0.42 + t * 22) * Math.sin(i * 0.07 + t * 3) * Math.sin(i / 120 * Math.PI);
          const x = x0 + i / 120 * ww, y = wy - Math.max(-1, Math.min(1, v)) * 20;
          i ? ctx.lineTo(x, y) : ctx.moveTo(x, y);
        }
        ctx.stroke(); ctx.shadowBlur = 0; ctx.lineWidth = 1;
      };
      if (micAn && micLvl > 0.03) drawWave(micAn, [80, 255, 140], 3.5);
      if (speaking) drawWave(live ? outAn : null, [120, 220, 255], 3.2, 0.25 + amp * 0.6);
      else if (busy) { ctx.strokeStyle = rgba(col, 0.5); ctx.beginPath();
        for (let i = 0; i <= 120; i++) { const x = x0 + i / 120 * ww, y = wy - Math.sin(i * 0.3 - t * 8) * 2.5 * Math.sin(i / 120 * Math.PI); i ? ctx.lineTo(x, y) : ctx.moveTo(x, y); } ctx.stroke(); }
      ctx.fillStyle = rgba(col, 0.5); ctx.font = '9px "Segoe UI",system-ui,sans-serif';
      ctx.fillText(speaking ? 'VOICE OUT' : micLvl > 0.03 ? 'LISTENING' : 'AUDIO', x0, wy + 26);
      if (busy && S.seconds != null) { const s = S.seconds | 0, txt = (s >= 60 ? (s / 60 | 0) + 'm ' : '') + (s % 60) + 's';
        ctx.textAlign = 'right'; ctx.fillText(txt, x0 + ww, wy + 26); ctx.textAlign = 'left'; }
    }

    // text
    const name = {idle: 'ONLINE', think: 'THINKING', shell: 'WORKING ON THE LAB', read: 'READING', write: 'MAKING CHANGES', web: 'RESEARCHING',
                  agent: 'DIRECTING AGENTS', error: 'PROBLEM', done: 'DONE'}[kind] || 'WORKING';
    const st = S.phase === 'offline' ? 'OFFLINE' : S.phase === 'signed-out' ? 'STANDBY' : speaking ? 'SPEAKING' : micLvl > 0.05 ? 'LISTENING' : name;
    if (elState.textContent !== st) elState.textContent = st;
    const lb = (now < statusUntil ? statusTxt : '') || S.label || (S.runs > 1 ? S.runs + ' conversations' : '');
    if (elLabel.textContent !== lb) { elLabel.textContent = lb; elLabel.title = lb; }
  }

  // load face.js (served next to this script) and the idle loop; retry every 30 s while the face server is away
  let faceLoading = false;
  function loadFace() {
    if (faceLoading || (face && face.ok)) return; faceLoading = true; if (!faceSince) faceSince = performance.now();
    const start = () => {
      if (!face) face = window.JarvisFace.create(cv, {base: '', token: () => localStorage.getItem('token') || ''});
      face.load().then(ok => { faceLoading = false; applyPrefs(); if (!ok) setTimeout(() => { if (prefs.face !== false) loadFace(); }, 8000); });
    };
    if (window.JarvisFace) return start();
    const s = document.createElement('script'); s.src = '/hud/face.js'; s.onload = start;
    s.onerror = () => { faceLoading = false; }; document.head.appendChild(s);
  }

  function mount() {
    if (!document.body) return setTimeout(mount, 200);
    if (location.pathname.startsWith('/auth')) return setTimeout(mount, 1500);
    document.head.appendChild(style); document.body.appendChild(box); document.body.appendChild(tab);
    applyPrefs(); poll(); pollSystems(); requestAnimationFrame(frame);
    if (prefs.face !== false) loadFace();
    new MutationObserver(() => { if (!box.isConnected) { document.body.appendChild(box); document.body.appendChild(tab); } })
      .observe(document.body, {childList: true});
  }
  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', mount); else mount();
})();
