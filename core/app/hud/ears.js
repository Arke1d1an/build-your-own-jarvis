/* Ears (HUD side, optional): wake word "Jarvis", teach my voice, teach my face.
   Loaded by hud.js. Audio is cut into utterances here (simple voice-activity detection) and sent only to Jarvis
   (/hud/ears/*, same server). Nothing is recorded while Jarvis is talking. */
(() => {
  'use strict';
  if (window.JarvisEars) return;
  const api = window.__jarvisHudApi;
  const tok = () => localStorage.getItem('token') || '';
  const AC = window.AudioContext || window.webkitAudioContext;
  const SENTENCES = [
    'Jarvis, give me a quick health check of the whole network.',
    'Please remind me tomorrow morning to look at the storage pool.',
    'The quick brown fox jumps over the lazy dog near the river bank.',
    'How hot is the processor on my computer right now, and are the fans okay?',
    'Open the dashboard, show me who is online, and read me the summary.',
    'My voice sounds a little different in the morning, so learn it well.'
  ];

  // ------------------------------------------------------------ audio capture: PCM ring buffer + voice activity detection
  function capture(onFrame) {
    let stream, ctx, src, proc, mute;
    return {
      async start() {
        stream = await api.rawMic({audio: {echoCancellation: true, noiseSuppression: true, autoGainControl: true}});
        ctx = new AC(); if (ctx.state !== 'running') await ctx.resume().catch(() => {});
        src = ctx.createMediaStreamSource(stream);
        proc = ctx.createScriptProcessor(2048, 1, 1); mute = ctx.createGain(); mute.gain.value = 0;
        proc.onaudioprocess = e => onFrame(new Float32Array(e.inputBuffer.getChannelData(0)), ctx.sampleRate);
        src.connect(proc); proc.connect(mute); mute.connect(ctx.destination);
        return this;
      },
      stop() { try { proc && proc.disconnect(); src && src.disconnect(); ctx && ctx.close(); } catch (e) {}
        if (stream) stream.getTracks().forEach(t => t.stop()); stream = null; },
      get live() { return !!stream; }
    };
  }
  function wav(chunks, rate) {                          // mono float -> 16 kHz 16-bit WAV
    let n = 0; chunks.forEach(c => n += c.length);
    const all = new Float32Array(n); let o = 0; chunks.forEach(c => { all.set(c, o); o += c.length; });
    const k = rate / 16000, m = Math.floor(n / k), pcm = new Int16Array(m);
    for (let i = 0; i < m; i++) {
      const a = Math.floor(i * k), b = Math.min(n, Math.floor((i + 1) * k)); let s = 0;
      for (let j = a; j < b; j++) s += all[j];
      pcm[i] = Math.max(-1, Math.min(1, s / Math.max(1, b - a))) * 32767;
    }
    const buf = new ArrayBuffer(44 + pcm.length * 2), v = new DataView(buf), w = (p, s) => [...s].forEach((c, i) => v.setUint8(p + i, c.charCodeAt(0)));
    w(0, 'RIFF'); v.setUint32(4, 36 + pcm.length * 2, true); w(8, 'WAVEfmt '); v.setUint32(16, 16, true); v.setUint16(20, 1, true);
    v.setUint16(22, 1, true); v.setUint32(24, 16000, true); v.setUint32(28, 32000, true); v.setUint16(32, 2, true); v.setUint16(34, 16, true);
    w(36, 'data'); v.setUint32(40, pcm.length * 2, true); new Int16Array(buf, 44).set(pcm);
    return new Blob([buf], {type: 'audio/wav'});
  }
  const rms = f => { let s = 0; for (let i = 0; i < f.length; i++) s += f[i] * f[i]; return Math.sqrt(s / f.length); };
  const post = (path, body, type) => fetch(path, {method: 'POST', headers: {Authorization: 'Bearer ' + tok(), 'Content-Type': type || 'application/octet-stream'}, body})
    .then(r => r.json().catch(() => ({ok: false, message: 'HTTP ' + r.status})));

  // ------------------------------------------------------------ wake word
  const W = {cap: null, noise: 0.004, speech: false, pre: [], seg: [], loud: 0, quiet: 0, follow: 0, busy: false, rate: 48000};
  function onFrame(f, rate) {
    W.rate = rate;
    const quietNow = api.speaking() || api.owuiRecording() || W.busy;
    const r = rms(f), th = Math.max(0.012, W.noise * 3.2);
    if (quietNow) { W.speech = false; W.seg = []; W.pre = []; return; }
    if (!W.speech) {
      W.noise = W.noise * 0.97 + Math.min(r, 0.05) * 0.03;
      W.pre.push(f); if (W.pre.length > 8) W.pre.shift();                        // ~0.35 s kept from before the speech
      W.loud = r > th ? W.loud + 1 : 0;
      if (W.loud >= 2) { W.speech = true; W.seg = W.pre.slice(); W.pre = []; W.quiet = 0; api.status('HEARING YOU', 1500); }
    } else {
      W.seg.push(f);
      W.quiet = r < th * 0.7 ? W.quiet + 1 : 0;
      const secs = W.seg.length * f.length / rate;
      if (W.quiet * f.length / rate > 0.75 || secs > 14) { W.speech = false; const seg = W.seg; W.seg = []; if (secs > 0.6) utterance(seg); }
    }
  }
  function chime(up) {
    try { const c = new AC(), o = c.createOscillator(), g = c.createGain(); o.type = 'sine';
      o.frequency.setValueAtTime(up ? 660 : 520, c.currentTime); o.frequency.linearRampToValueAtTime(up ? 990 : 390, c.currentTime + 0.12);
      g.gain.setValueAtTime(0.0001, c.currentTime); g.gain.exponentialRampToValueAtTime(0.12, c.currentTime + 0.02);
      g.gain.exponentialRampToValueAtTime(0.0001, c.currentTime + 0.25); o.connect(g); g.connect(c.destination); o.start(); o.stop(c.currentTime + 0.3);
      setTimeout(() => c.close(), 500); } catch (e) {}
  }
  async function utterance(seg) {
    const follow = performance.now() < W.follow;
    W.busy = true;
    try {
      const r = await post('/hud/ears/listen' + (follow ? '?follow=1' : ''), wav(seg, W.rate), 'audio/wav');
      if (!r || !(r.wake || follow)) return;
      const p = api.prefs, v = r.voice || {};
      if (p.earsOnlyMe && v.label === 'someone else') { api.status('Not your voice - ignored', 4000); chime(false); return; }
      if (!r.command) {                                     // "Jarvis" alone: wait for the request
        W.follow = performance.now() + 8000; chime(true); api.status('YES? (listening for 8 s)', 8000); return;
      }
      W.follow = 0; chime(true);
      if (p.earsEyes) await lookOnce();
      api.status('“' + r.command.slice(0, 60) + '”', 5000);
      sendToChat(r.command);
    } catch (e) { api.status('Ears: ' + (e.message || e), 4000); }
    finally { W.busy = false; }
  }
  function sendToChat(text) {
    const box = document.querySelector('#chat-input');
    if (!box) { api.status('Open a chat first, then say it again.', 5000); return; }
    box.focus();
    if (box.isContentEditable) { document.execCommand('selectAll', false); document.execCommand('insertText', false, text); }
    else { const set = Object.getOwnPropertyDescriptor(HTMLTextAreaElement.prototype, 'value').set; set.call(box, text);
      box.dispatchEvent(new Event('input', {bubbles: true})); }
    setTimeout(() => {
      const b = document.querySelector('#send-message-button');
      if (b && !b.disabled) b.click();
      else box.dispatchEvent(new KeyboardEvent('keydown', {key: 'Enter', code: 'Enter', keyCode: 13, bubbles: true}));
    }, 250);
  }

  // ------------------------------------------------------------ camera (eyes)
  async function snap(stream, video) {
    const v = video || document.createElement('video');
    if (!video) { v.muted = true; v.playsInline = true; v.srcObject = stream; await v.play(); await new Promise(r => setTimeout(r, 500)); }
    const c = document.createElement('canvas'); c.width = v.videoWidth || 640; c.height = v.videoHeight || 480;
    c.getContext('2d').drawImage(v, 0, 0, c.width, c.height);
    return new Promise(r => c.toBlob(r, 'image/jpeg', 0.9));
  }
  async function lookOnce() {                    // one picture when you say "Jarvis": who is there? (camera on for ~1 s)
    let s;
    try { s = await api.rawMic({video: true}); const j = await post('/hud/ears/face', await snap(s), 'image/jpeg');
      if (j && j.ok) api.status(j.label === 'owner' ? 'I see you' : 'I don\'t recognise that face', 2500);
    } catch (e) {} finally { if (s) s.getTracks().forEach(t => t.stop()); }
  }

  // ------------------------------------------------------------ teaching (gear panel)
  async function teachVoice(ui) {
    let ok = 0;
    for (let i = 0; i < 5; i++) {
      const sent = SENTENCES[i];
      ui(`<b>${i + 1}/5</b> When the dot turns green, read:<br><i>“${sent}”</i>`, 'GET READY...');
      await new Promise(r => setTimeout(r, 1800));
      const chunks = []; let rate = 48000, t0 = 0, heard = false, quiet = 0;
      const cap = capture((f, sr) => { rate = sr; chunks.push(f); const r = rms(f);
        if (r > 0.02) { heard = true; quiet = 0; } else if (heard) quiet += f.length / sr; });
      await cap.start(); t0 = performance.now();
      ui(`<b>${i + 1}/5</b> <span style="color:#45f0a0">&#9679;</span> Read now:<br><i>“${sent}”</i>`, 'RECORDING');
      await new Promise(r => { const iv = setInterval(() => { const el = (performance.now() - t0) / 1000;
        if ((heard && quiet > 1.0 && el > 2.5) || el > 9) { clearInterval(iv); r(); } }, 100); });
      cap.stop();
      const j = await post('/hud/ears/enroll/voice', wav(chunks, rate), 'audio/wav');
      if (j.ok) ok++; else { ui(`<b>${i + 1}/5</b> ${j.message || 'That did not work'} - again.`, 'RETRY'); i--; await new Promise(r => setTimeout(r, 1800)); continue; }
      ui(`<b>${i + 1}/5</b> Heard: “${(j.heard || '').slice(0, 90)}”`, 'OK');
      await new Promise(r => setTimeout(r, 900));
    }
    return ok;
  }
  async function teachFace(ui, video) {
    let s, ok = 0;
    try {
      s = await api.rawMic({video: true}); video.srcObject = s; video.classList.add('on'); await video.play();
      const tips = ['look at the screen', 'turn a little left', 'turn a little right', 'chin up a little', 'chin down a little', 'look at the screen again'];
      for (let i = 0; i < tips.length; i++) {
        ui(`<b>${i + 1}/${tips.length}</b> ${tips[i]}`, 'HOLD STILL'); await new Promise(r => setTimeout(r, 1400));
        const j = await post('/hud/ears/enroll/face', await snap(s, video), 'image/jpeg');
        if (j.ok) ok++; else { ui(`${j.message}`, 'RETRY'); await new Promise(r => setTimeout(r, 1400)); i--; if (ok + i > 14) break; }
      }
    } finally { if (s) s.getTracks().forEach(t => t.stop()); video.srcObject = null; video.classList.remove('on'); }
    return ok;
  }

  window.JarvisEars = {
    async setWake(on) {
      if (on && !W.cap) { W.cap = capture(onFrame); try { await W.cap.start(); api.status('Say “Jarvis, ...”', 3000); } catch (e) { W.cap = null; throw e; } }
      if (!on && W.cap) { W.cap.stop(); W.cap = null; }
      return !!W.cap;
    },
    get listening() { return !!(W.cap && W.cap.live); },
    teachVoice, teachFace,
    profile: () => fetch('/hud/ears/profile', {headers: {Authorization: 'Bearer ' + tok()}}).then(r => r.ok ? r.json() : null).catch(() => null),
    reset: what => post('/hud/ears/reset?what=' + what, '')
  };
})();
