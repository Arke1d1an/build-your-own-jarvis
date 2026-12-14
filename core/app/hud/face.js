/* Jarvis face player: draws Jarvis's lip-synced face (from the face server) inside a holographic frame.
   window.JarvisFace.create(canvas, {base, token}) -> face
     face.prepare(blob)        start rendering a voice clip as soon as it exists (returns a render)
     face.attach(audioEl, r)   resolves when enough frames are buffered to play in sync; frames then follow audio.currentTime
     face.level                0..1 speaking intensity, for other effects
   Frame stream from the server: "JFS1" + uint32 total, then (uint32 len + JPEG) per frame, 25 fps. */
(() => {
  'use strict';
  if (window.JarvisFace) return;
  const FPS = 25;

  async function readFrames(resp, r) {
    const rd = resp.body.getReader(); let buf = new Uint8Array(0), gotHead = false;
    const take = n => { const out = buf.subarray(0, n); buf = buf.subarray(n); return out; };
    for (;;) {
      const {value, done} = await rd.read();
      if (value) { const nb = new Uint8Array(buf.length + value.length); nb.set(buf); nb.set(value, buf.length); buf = nb; }
      for (;;) {
        if (!gotHead) { if (buf.length < 8) break; const h = take(8); r.total = new DataView(h.buffer, h.byteOffset, 8).getUint32(4); gotHead = true; continue; }
        if (buf.length < 4) break;
        const len = new DataView(buf.buffer, buf.byteOffset, 4).getUint32(0);
        if (buf.length < 4 + len) break;
        take(4); const jpg = take(len).slice();
        const i = r.frames.length; r.frames.push(null); r.received++;
        r.pending.push(createImageBitmap(new Blob([jpg], {type: 'image/jpeg'})).then(b => { r.frames[i] = b; r.decoded++; r.tick(); }));
        if (r.received === 1) r.firstAt = performance.now();
      }
      if (done) break;
    }
    await Promise.all(r.pending); r.done = true; r.tick();
  }

  function newRender() {
    const r = {frames: [], pending: [], total: 0, received: 0, decoded: 0, done: false, failed: false, t0: performance.now(), firstAt: 0, waiters: []};
    r.tick = () => { r.waiters = r.waiters.filter(w => { if (w()) return false; return true; }); };
    // ready when the rest will arrive before it is needed: (total-received)/rate <= total/FPS (with slack)
    r.ready = () => {
      if (r.failed || r.done) return true;
      if (r.decoded >= r.total && r.total) return true;
      const el = (performance.now() - r.firstAt) / 1000;
      if (r.decoded < 10 || el < 0.15) return false;           // need a real rate measurement first
      const rate = Math.max(1, (r.decoded - 1) / el);
      return (r.total - r.decoded) / rate <= r.total / FPS - 0.25;
    };
    return r;
  }

  function create(cv, opts) {
    const o = Object.assign({base: '', token: () => ''}, opts || {});
    const ctx = cv.getContext('2d');
    const hdr = () => { const t = o.token(); return t ? {Authorization: 'Bearer ' + t} : {}; };
    const face = {idle: [], speaking: null, audio: null, level: 0, ok: false, error: ''};
    let idleIdx = 0, lastIdle = 0, idleBase = 0;

    face.load = async () => {
      try {
        const res = await fetch(o.base + '/face/idle', {headers: hdr(), cache: 'no-store'});
        if (!res.ok) throw new Error('idle ' + res.status);
        const r = newRender(); await readFrames(res, r); face.idle = r.frames.filter(Boolean); face.ok = face.idle.length > 0;
      } catch (e) { face.ok = false; face.error = String(e.message || e); }
      return face.ok;
    };

    face.prepare = blob => {
      const r = newRender();
      fetch(o.base + '/face/speak?start=' + idleIdx, {method: 'POST', headers: Object.assign({'Content-Type': blob.type || 'audio/mpeg'}, hdr()), body: blob})
        .then(res => { if (!res.ok) throw new Error('speak ' + res.status); return readFrames(res, r); })
        .catch(e => { r.failed = true; r.done = true; face.error = String(e.message || e); r.tick(); });
      return r;
    };

    face.attach = (audio, r, maxWait = 4000) => new Promise(res => {
      const go = () => { face.speaking = r.failed ? null : r; face.audio = audio; res(!r.failed); return true; };
      if (r.ready()) return go();
      r.waiters.push(() => r.ready() && go());
      setTimeout(() => { if (face.audio !== audio) { r.waiters = []; go(); } }, maxWait);
    });

    function current(now) {
      const a = face.audio, r = face.speaking;
      if (r && a && !a.paused && !a.ended) {
        const i = Math.min(r.frames.length - 1, Math.floor(a.currentTime * FPS));
        for (let k = i; k >= 0; k--) if (r.frames[k]) { idleIdx = (idleBase + k) % Math.max(1, face.idle.length); return r.frames[k]; }
      } else if (r && a && (a.ended || a.paused)) { idleBase = idleIdx; face.speaking = null; face.audio = null; }
      if (!face.idle.length) return null;
      if (now - lastIdle > 1000 / FPS) { idleIdx = (idleIdx + 1) % face.idle.length; lastIdle = now; idleBase = idleIdx; }
      return face.idle[idleIdx];
    }

    // ---- holographic frame
    let scan = 0;
    face.draw = (now, col = [90, 200, 255], busy = false, lay) => {
      const W = cv.width, H = cv.height, dpr = W / (cv.clientWidth || W) || 1;
      ctx.setTransform(1, 0, 0, 1, 0, 0); ctx.clearRect(0, 0, W, H);
      const img = current(now);
      const c = (a) => `rgba(${col[0] | 0},${col[1] | 0},${col[2] | 0},${a})`;
      const L = Object.assign({cy: 0.47, r: 0.40}, lay || {});
      const cx = W / 2, cy = H * L.cy, R = Math.min(W, H) * L.r;
      const speaking = !!(face.speaking && face.audio && !face.audio.paused);
      face.level += ((speaking ? 1 : 0) - face.level) * 0.1;
      // portrait in a soft round window
      if (img) {
        ctx.save(); ctx.beginPath(); ctx.arc(cx, cy, R, 0, Math.PI * 2); ctx.clip();
        const s = R * 2.25; ctx.globalAlpha = 0.96 + 0.04 * Math.sin(now / 90) * (Math.random() < 0.02 ? 6 : 0);
        ctx.drawImage(img, cx - s / 2, cy - s * 0.46, s, s); ctx.globalAlpha = 1;
        // cool hologram grade toward the edges, scanlines, sweep
        const g = ctx.createRadialGradient(cx, cy, R * 0.35, cx, cy, R);
        g.addColorStop(0, 'rgba(0,0,0,0)'); g.addColorStop(0.75, c(0.10)); g.addColorStop(1, c(0.55));
        ctx.fillStyle = g; ctx.fillRect(cx - R, cy - R, R * 2, R * 2);
        ctx.fillStyle = c(0.06); for (let y = cy - R; y < cy + R; y += 3 * dpr) ctx.fillRect(cx - R, y, R * 2, 1 * dpr);
        scan = (scan + (busy ? 2.2 : 0.9) * dpr) % (R * 2.4);
        const sy = cy - R * 1.2 + scan, sg = ctx.createLinearGradient(0, sy - 18 * dpr, 0, sy + 2 * dpr);
        sg.addColorStop(0, c(0)); sg.addColorStop(1, c(0.22)); ctx.fillStyle = sg; ctx.fillRect(cx - R, sy - 18 * dpr, R * 2, 20 * dpr);
        ctx.restore();
      } else {
        ctx.fillStyle = c(0.5); ctx.font = `${11 * dpr}px "Segoe UI",sans-serif`; ctx.textAlign = 'center';
        ctx.fillText(/(401)/.test(face.error) ? 'SIGN IN TO SEE JARVIS' : face.error ? 'FACE OFFLINE' : 'LOADING FACE...', cx, cy); ctx.textAlign = 'left';
      }
      // rings
      ctx.lineWidth = 1.5 * dpr;
      for (let k = 0; k < 3; k++) {
        const rr = R * (1.04 + k * 0.07), a0 = now / 1000 * (k % 2 ? -0.4 : 0.3) * (1 + k * 0.3);
        ctx.strokeStyle = c(0.55 - k * 0.13 + face.level * 0.25);
        for (let s = 0; s < 3 + k; s++) { const a = a0 + s * Math.PI * 2 / (3 + k); ctx.beginPath(); ctx.arc(cx, cy, rr, a, a + 0.8 - k * 0.12); ctx.stroke(); }
      }
      ctx.strokeStyle = c(0.25); ctx.lineWidth = 1 * dpr;
      for (let i = 0; i < 90; i++) { const a = i / 90 * Math.PI * 2 + now / 9000, r1 = R * 1.27, r2 = r1 + (i % 5 ? 3 : 7) * dpr;
        ctx.beginPath(); ctx.moveTo(cx + Math.cos(a) * r1, cy + Math.sin(a) * r1); ctx.lineTo(cx + Math.cos(a) * r2, cy + Math.sin(a) * r2); ctx.stroke(); }
      ctx.strokeStyle = c(0.9); ctx.lineWidth = 2 * dpr; ctx.shadowColor = c(0.9); ctx.shadowBlur = 10 * dpr;
      ctx.beginPath(); ctx.arc(cx, cy, R, 0, Math.PI * 2); ctx.stroke(); ctx.shadowBlur = 0;
      return speaking;
    };
    return face;
  }
  window.JarvisFace = {create};
})();
