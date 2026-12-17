/* The guardian ninja (his name is made up on every install, or chosen by the owner), drawn in sumi-e ink on a paper scroll. Loaded by the network map (netmap.js).
   - window.JarvisNinja.toggle()      open/close the guardian's scroll: live animation, reports with REPLAY, blocks, threat intel
   - window.JarvisNinja.cams()        the camera hub (your camera consoles; you sign in on their own page)
   - window.JarvisNinja.update(g, admin, post)   fed by the map with /hud/systems -> guardian every 4 s
   - window.JarvisNinja.drawMini(ctx, x, y, h, t, dir, hot)   the tiny ninja walking the WAN line on the 3D map
   Voice: Kokoro, a deep English voice blended with Kokoro's Japanese male voice. No libraries. */
(() => {
  'use strict';
  if (window.JarvisNinja) return;
  const tok = () => localStorage.getItem('token') || '';
  const esc = s => String(s == null ? '' : s).replace(/[&<>"']/g, c => ({'&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;'}[c]));
  const reduce = matchMedia('(prefers-reduced-motion: reduce)').matches;
  const D = Math.PI / 180, lerp = (a, b, k) => a + (b - a) * k, ease = k => k < 0 ? 0 : k > 1 ? 1 : k * k * (3 - 2 * k);
  const VOICE = 'am_onyx(2)+jm_kumo(1)';

  // ------------------------------------------------------------------ skeleton + poses (degrees; facing +x; y up; units ~ body height 1.8)
  const L = {th: 0.44, sh: 0.44, tor: 0.5, ua: 0.3, fa: 0.28, sw: 0.86};
  const STAND = {x: 0, y: 0.88, tor: 4, head: 0, t1: 6, s1: 6, t2: -6, s2: 6, u1: 8, f1: 18, u2: -8, f2: 14, sw: 0, drawn: 0, grip: 0, sx: 1, sy: 1};
  const P = o => Object.assign({}, STAND, o);
  const POSE = {
    stand: P({}),
    crouch: P({y: 0.66, tor: 28, t1: 55, s1: 85, t2: -20, s2: 60, u1: -20, f1: 40, u2: -40, f2: 30}),
    ready: P({y: 0.8, tor: 14, t1: 24, s1: 30, t2: -18, s2: 18, u1: 40, f1: 60, u2: 30, f2: 70, drawn: 1, sw: 55}),
    raise: P({y: 0.88, tor: 0, u1: 165, f1: 10, u2: 150, f2: 20, drawn: 1, sw: 92}),
    salute: P({y: 0.88, tor: 2, head: -4, u1: 40, f1: 95, u2: 30, f2: 100, drawn: 1, sw: 90}),
    plant: P({y: 0.5, tor: 14, head: 28, t1: 82, s1: 84, t2: -8, s2: 98, u1: 40, f1: 30, u2: 46, f2: 26, drawn: 1, sw: -88}),
    kneel: P({y: 0.5, tor: 20, head: 30, t1: 82, s1: 84, t2: -8, s2: 98, u1: 62, f1: 24, u2: 58, f2: 30, drawn: 1, sw: 180, grip: 0.42}),
    seiza: P({y: 0.4, tor: 4, head: 6, t1: 86, s1: 172, t2: 80, s2: 170, u1: 40, f1: 10, u2: 34, f2: 16, drawn: 1, sw: 180, grip: 0.4}),
    bow: P({y: 0.86, tor: 48, head: 18, u1: 4, f1: 4, u2: -2, f2: 4}),
    slashHi: P({y: 0.74, tor: 10, t1: 40, s1: 40, t2: -30, s2: 20, u1: 175, f1: 20, u2: 160, f2: 30, drawn: 1, sw: 125}),
    slashLo: P({y: 0.64, tor: 34, t1: 60, s1: 60, t2: -40, s2: 30, u1: 80, f1: 10, u2: 60, f2: 30, drawn: 1, sw: -35}),
    throwBack: P({y: 0.8, tor: -6, t1: 20, s1: 20, t2: -20, s2: 20, u1: 150, f1: 60, u2: 40, f2: 50}),
    throwFwd: P({y: 0.78, tor: 22, t1: 30, s1: 30, t2: -25, s2: 25, u1: 90, f1: 4, u2: -30, f2: 30}),
    guard: P({y: 0.78, tor: 8, t1: 26, s1: 30, t2: -22, s2: 22, u1: 70, f1: 80, u2: 60, f2: 90, drawn: 1, sw: 70}),
    leap: P({y: 1.55, tor: 10, t1: 70, s1: 120, t2: 10, s2: 110, u1: 150, f1: 10, u2: 30, f2: 60}),
    catch: P({y: 1.5, tor: 4, t1: 50, s1: 90, t2: -10, s2: 60, u1: 160, f1: 4, u2: 70, f2: 40}),
    read: P({y: 0.5, tor: 14, head: 22, t1: 82, s1: 84, t2: -8, s2: 98, u1: 55, f1: 50, u2: 55, f2: 50})
  };
  const blend = (a, b, k) => { const o = {}; for (const key in a) o[key] = lerp(a[key], b[key] == null ? a[key] : b[key], k); return o; };
  // keyframes: [[time, pose(name|object), extra overrides]]
  function keys(t, ks) {
    if (t <= ks[0][0]) return mk(ks[0]);
    for (let i = 1; i < ks.length; i++) if (t <= ks[i][0]) {
      const a = ks[i - 1], b = ks[i], k = ease((t - a[0]) / (b[0] - a[0] || 1));
      return blend(mk(a), mk(b), k);
    }
    return mk(ks[ks.length - 1]);
  }
  const mk = k => Object.assign({}, typeof k[1] === 'string' ? POSE[k[1]] : k[1], k[2] || {});
  function walk(ph, speed = 1, extra) {
    const s = Math.sin(ph), c = Math.cos(ph), a = 24 * speed;
    return P(Object.assign({y: 0.86 + Math.abs(c) * 0.025 * speed, tor: 6 + 10 * (speed - 1), t1: a * s, s1: 8 + 30 * Math.max(0, -c) * speed, t2: -a * s,
      s2: 8 + 30 * Math.max(0, c) * speed, u1: -16 * s * speed, f1: 22, u2: 16 * s * speed, f2: 18}, extra || {}));
  }

  // ------------------------------------------------------------------ ink drawing
  function joints(p) {
    const r = Math.sin, q = Math.cos, H = [0, p.y], tr = p.tor * D;
    const N = [H[0] + L.tor * r(tr), H[1] + L.tor * q(tr)], hd = (p.tor + p.head) * D;
    const head = [N[0] + 0.15 * r(hd), N[1] + 0.15 * q(hd)], Sh = [H[0] + (L.tor - 0.05) * r(tr), H[1] + (L.tor - 0.05) * q(tr)];
    const leg = (t, s) => { const K = [H[0] + L.th * r(t * D), H[1] - L.th * q(t * D)], a = (t - s) * D; return [K, [K[0] + L.sh * r(a), K[1] - L.sh * q(a)]]; };
    const arm = (u, f) => { const E = [Sh[0] + L.ua * r(u * D), Sh[1] - L.ua * q(u * D)], a = (u + f) * D; return [E, [E[0] + L.fa * r(a), E[1] - L.fa * q(a)]]; };
    return {H, N, head, Sh, l1: leg(p.t1, p.s1), l2: leg(p.t2, p.s2), a1: arm(p.u1, p.f1), a2: arm(p.u2, p.f2), hd};
  }
  // brush stroke: thick core + dry-brush edges
  function brush(ctx, pts, w, col, alpha) {
    ctx.strokeStyle = col; ctx.lineCap = 'round'; ctx.lineJoin = 'round';
    for (let k = 0; k < 3; k++) {
      ctx.globalAlpha = alpha * (k ? 0.28 : 0.95); ctx.lineWidth = w * (k ? 0.55 : 1);
      ctx.beginPath(); pts.forEach((p, i) => { const o = k ? (k === 1 ? 0.18 : -0.18) * w : 0; i ? ctx.lineTo(p[0] + o, p[1] - o) : ctx.moveTo(p[0] + o, p[1] - o); }); ctx.stroke();
    }
    ctx.globalAlpha = 1;
  }
  /* figure at screen (bx, by) = feet on ground, scale s px/unit, facing dir (1 right, -1 left) */
  function figure(ctx, bx, by, s, p, dir, o) {
    o = o || {}; const ink = o.ink || '#15110e', al = o.alpha == null ? 1 : o.alpha, t = o.t || 0, J = joints(p);
    const X = v => [bx + dir * v[0] * s * p.sx, by - v[1] * s * p.sy];
    const w = s * 0.085;
    // scarf / headband tails flowing behind
    const hb = X(J.head), back = -dir;
    ctx.strokeStyle = o.band || '#b3121b'; ctx.globalAlpha = al * 0.9; ctx.lineWidth = s * 0.03; ctx.lineCap = 'round';
    for (let k = 0; k < 2; k++) { ctx.beginPath(); ctx.moveTo(hb[0] + back * s * 0.08, hb[1] - s * 0.02);
      for (let i = 1; i <= 6; i++) ctx.lineTo(hb[0] + back * s * (0.08 + i * 0.07), hb[1] - s * 0.02 + Math.sin(t * 7 + i * 0.9 + k * 1.7) * s * 0.025 * i / 3 + k * s * 0.03 + i * s * 0.008);
      ctx.stroke(); }
    ctx.globalAlpha = 1;
    // back limbs lighter (depth), then torso, then front limbs
    brush(ctx, [X(J.H), X(J.l2[0]), X(J.l2[1])], w * 1.05, ink, al * 0.75);
    brush(ctx, [X(J.Sh), X(J.a2[0]), X(J.a2[1])], w * 0.85, ink, al * 0.75);
    brush(ctx, [X(J.H), X([(J.H[0] + J.N[0]) / 2, (J.H[1] + J.N[1]) / 2]), X(J.N)], w * 1.9, ink, al);
    // sheath on the back (always), sword in hand when drawn
    const tr = p.tor * D, sb = [J.Sh[0] - 0.12 * Math.cos(tr) - 0.04, J.Sh[1] + 0.06], se = [J.H[0] - 0.36 * Math.cos(tr) - 0.1, J.H[1] - 0.08];
    brush(ctx, [X(se), X(sb)], w * 0.42, ink, al * 0.9);
    if (!p.drawn || p.drawn < 0.5) { const hi = [sb[0] + 0.05, sb[1] + 0.16]; brush(ctx, [X(sb), X(hi)], w * 0.5, '#3a1d12', al); }
    // head: filled ink ball, eye slit
    const hc = X(J.head);
    ctx.globalAlpha = al; ctx.fillStyle = ink; ctx.beginPath(); ctx.arc(hc[0], hc[1], s * 0.105, 0, Math.PI * 2); ctx.fill();
    ctx.strokeStyle = o.eye || 'rgba(245,232,210,.9)'; ctx.lineWidth = s * 0.014; ctx.beginPath();
    const ea = -(J.hd - Math.PI / 2) * dir; ctx.moveTo(hc[0] + dir * s * 0.02, hc[1] - s * 0.015); ctx.lineTo(hc[0] + dir * s * 0.095, hc[1] - s * 0.015 + Math.sin(ea) * s * 0.02); ctx.stroke();
    ctx.strokeStyle = o.band || '#b3121b'; ctx.lineWidth = s * 0.028; ctx.beginPath(); ctx.arc(hc[0], hc[1], s * 0.1, Math.PI * 1.08, Math.PI * 1.92); ctx.stroke();
    ctx.globalAlpha = 1;
    brush(ctx, [X(J.H), X(J.l1[0]), X(J.l1[1])], w * 1.1, ink, al);
    // feet
    [J.l1[1], J.l2[1]].forEach((f, i) => { const a = X(f); brush(ctx, [a, [a[0] + dir * s * 0.09, a[1]]], w * 0.8, ink, al * (i ? 0.75 : 1)); });
    brush(ctx, [X(J.Sh), X(J.a1[0]), X(J.a1[1])], w * 0.9, ink, al);
    if (p.drawn >= 0.5) {
      const hd = X(J.a1[1]), a = p.sw * D, dx = Math.cos(a) * dir, dy = -Math.sin(a);
      const g0 = [hd[0] - dx * s * (0.16 + p.grip), hd[1] - dy * s * (0.16 + p.grip)], tip = [hd[0] + dx * s * (L.sw - p.grip), hd[1] + dy * s * (L.sw - p.grip)];
      const gd = [hd[0] + dx * s * (0.02 - p.grip), hd[1] + dy * s * (0.02 - p.grip)];
      brush(ctx, [g0, gd], w * 0.55, '#3a1d12', al);
      ctx.save(); ctx.globalAlpha = al; ctx.shadowColor = o.glow || 'rgba(220,30,40,.85)'; ctx.shadowBlur = s * 0.12;
      ctx.strokeStyle = o.blade || '#e9e4da'; ctx.lineWidth = s * 0.026; ctx.lineCap = 'round';
      ctx.beginPath(); ctx.moveTo(gd[0], gd[1]); ctx.lineTo(tip[0], tip[1]); ctx.stroke(); ctx.restore();
      ctx.strokeStyle = ink; ctx.lineWidth = s * 0.05; ctx.beginPath(); ctx.moveTo(gd[0] - dy * s * 0.05, gd[1] + dx * s * 0.05); ctx.lineTo(gd[0] + dy * s * 0.05, gd[1] - dx * s * 0.05); ctx.stroke();
      return {tip, guard: gd};
    }
    return {hand: X(J.a1[1])};
  }

  // ------------------------------------------------------------------ the scenes (each: dur, f(t, W) -> {x, dir, pose, fx[]})
  const enemyPose = t => walk(t * 5, 0.7, {tor: 18});
  const A = {
    patrol: {dur: Infinity, f(t, W) {
      const span = W * 0.6, sp = 0.32, u = (t * sp) % (2 * span), fwd = u < span;
      return {x: W * 0.2 + (fwd ? u : 2 * span - u), dir: fwd ? 1 : -1, pose: walk(t * 5.2)};
    }},
    vow: {dur: 6.5, cap: 'I vow to keep this home safe.', f(t, W) {
      const pose = keys(t, [[0, 'stand'], [0.9, 'stand'], [1.7, 'raise'], [2.6, 'salute'], [3.8, 'salute'], [4.8, 'plant'], [6.5, 'plant']]);
      return {x: W * 0.5, dir: 1, pose, fx: t > 2.4 && t < 3.6 ? [{k: 'glint', a: Math.sin((t - 2.4) / 1.2 * Math.PI)}] : t > 4.6 ? [{k: 'sun', a: Math.min(1, (t - 4.6) / 0.6)}] : []};
    }},
    slash: {dur: 4.6, cap: 'Cut down.', f(t, W) {
      const ex = W * 0.86 - Math.min(t, 1.4) * 0.12;
      const pose = keys(t, [[0, 'stand'], [0.7, 'crouch'], [1.15, 'slashHi'], [1.5, 'slashLo'], [3.2, 'slashLo'], [4.2, 'stand']]);
      const x = t < 0.8 ? W * 0.42 : t < 1.25 ? lerp(W * 0.42, W * 0.64, ease((t - 0.8) / 0.45)) : W * 0.64;
      const fx = [];
      if (t < 1.5) fx.push({k: 'enemy', x: ex, pose: enemyPose(t), a: 1});
      else fx.push({k: 'split', x: ex, pose: enemyPose(1.5), u: (t - 1.5) / 1.6});
      if (t > 1.15 && t < 2.6) fx.push({k: 'arc', x: x, a: 1 - (t - 1.15) / 1.45, p: Math.min(1, (t - 1.15) / 0.35)});
      return {x, dir: 1, pose, fx};
    }},
    shuriken: {dur: 4.2, cap: 'Probes struck down.', f(t, W) {
      const throws = [0.7, 1.4, 2.1], fx = [];
      let pose = POSE.stand;
      throws.forEach((th, i) => {
        const yy = [1.45, 0.9, 1.2][i], start = th - 0.6;
        const ex = W * 0.95 - (t - start) * 0.5, hit = th + 0.35;
        if (t > start && t < hit) fx.push({k: 'probe', x: ex, y: yy});
        if (t > th && t < hit) { const k = (t - th) / 0.35; fx.push({k: 'star', x: lerp(W * 0.42, W * 0.95 - (hit - start) * 0.5, k), y: lerp(1.3, yy, k), r: t * 30}); }
        if (t >= hit && t < hit + 0.7) fx.push({k: 'burst', x: W * 0.95 - (hit - start) * 0.5, y: yy, u: (t - hit) / 0.7});
        if (t > th - 0.3 && t < th) pose = blend(POSE.stand, POSE.throwBack, ease((t - th + 0.3) / 0.3));
        else if (t >= th && t < th + 0.3) pose = blend(POSE.throwBack, POSE.throwFwd, ease((t - th) / 0.15));
      });
      if (t > 2.6) pose = blend(POSE.throwFwd, POSE.stand, ease((t - 2.6) / 0.8));
      return {x: W * 0.4, dir: 1, pose, fx};
    }},
    parry: {dur: 4.2, cap: 'The wall held.', f(t, W) {
      const fx = [], pose = keys(t, [[0, 'stand'], [0.4, 'guard'], [3.4, 'guard'], [4.2, 'stand']]);
      [0.5, 1.3, 2.1].forEach((s0, i) => {
        const hit = s0 + 0.6, y = 1.25 + i * 0.12;
        if (t > s0 && t < hit) fx.push({k: 'bolt', x: lerp(W * 1.02, W * 0.55, (t - s0) / 0.6), y, a: 1});
        if (t >= hit && t < hit + 0.8) { const u = (t - hit) / 0.8; fx.push({k: 'bolt', x: W * 0.55 + u * 0.5, y: y + u * 1.2, a: 1 - u, rot: -60 - u * 200});
          fx.push({k: 'spark', x: W * 0.53, y, u}); }
      });
      return {x: W * 0.45, dir: 1, pose, fx};
    }},
    intercept: {dur: 4.8, cap: 'Message intercepted.', f(t, W) {
      const fx = [], pose = keys(t, [[0, 'stand'], [0.6, 'crouch'], [1.1, 'leap'], [1.45, 'catch'], [2.0, 'stand'], [2.3, 'stand']]);
      const lx = lerp(W * 0.05, W * 0.52, Math.min(1, t / 1.45));
      if (t < 1.45) fx.push({k: 'letter', x: lx, y: 1.35 + Math.sin(t * 6) * 0.05, rot: t * 90});
      else if (t < 4.5) fx.push({k: 'burn', x: W * 0.45, y: t < 2 ? 1.6 - (t - 1.45) * 0.4 : 1.38, u: Math.max(0, (t - 2.2) / 2)});
      return {x: W * 0.52, dir: -1, pose, fx};
    }},
    scroll: {dur: 6, cap: 'Word from the outside.', f(t, W) {
      const pose = keys(t, [[0, 'stand'], [0.8, 'read'], [5.2, 'read'], [6, 'stand']]);
      const open = t < 0.9 ? 0 : t < 1.8 ? (t - 0.9) / 0.9 : t < 4.8 ? 1 : Math.max(0, 1 - (t - 4.8) / 0.5);
      return {x: W * 0.4, dir: 1, pose, fx: [{k: 'paper', x: W * 0.4, open, ink: Math.max(0, Math.min(1, (t - 1.8) / 2.6))}]};
    }},
    kneel: {dur: 4, loopHold: true, cap: '', f(t, W) {
      const pose = keys(t, [[0, 'stand'], [1.0, 'plant'], [1.9, 'kneel'], [4, 'kneel']]);
      const b = Math.sin(t * 2) * 0.006; pose.y += b;
      return {x: W * 0.5, dir: 1, pose, fx: t > 1.9 ? [{k: 'glint', a: 0.35 + 0.25 * Math.sin(t * 3)}] : []};
    }},
    bow: {dur: 2.8, cap: 'As you wish.', f(t, W) { return {x: W * 0.5, dir: 1, pose: keys(t, [[0, 'stand'], [0.9, 'bow'], [1.9, 'bow'], [2.8, 'stand']])}; }},
    vanish: {dur: 3.6, cap: 'Unseen.', f(t, W) {
      const fx = [], x = t < 1.6 ? W * 0.35 : W * 0.68;
      if (t > 0.6 && t < 1.8) fx.push({k: 'smoke', x: W * 0.35, u: (t - 0.6) / 1.2});
      if (t > 1.6 && t < 2.8) fx.push({k: 'smoke', x: W * 0.68, u: (t - 1.6) / 1.2});
      const vis = t < 0.95 || t > 2.0 ? 1 : 0;
      return {x, dir: t < 1.6 ? 1 : -1, pose: keys(t, [[0, 'stand'], [0.6, 'crouch'], [0.9, 'crouch'], [2.0, 'crouch'], [2.6, 'stand']]), fx, alpha: vis};
    }},
    meditate: {dur: 8, cap: 'Stillness. All quiet.', f(t, W) { const p = Object.assign({}, POSE.seiza); p.y += Math.sin(t * 1.4) * 0.008; return {x: W * 0.5, dir: 1, pose: p, fx: [{k: 'sun', a: 0.6 + 0.3 * Math.sin(t)}]}; }}
  };
  const GALLERY = [['vow', 'THE VOW'], ['slash', 'CUT DOWN AN ATTACKER'], ['shuriken', 'STRIKE DOWN A PORT SCAN'], ['parry', 'PARRY (THREAT LIST HELD)'],
                   ['intercept', 'INTERCEPT A BAD CALL'], ['scroll', 'READ THE THREAT SCROLL'], ['kneel', 'KNEEL AND REPORT'], ['vanish', 'VANISH'],
                   ['bow', 'BOW'], ['meditate', 'MEDITATE']];

  // ------------------------------------------------------------------ the scroll (stage)
  const petals = Array.from({length: 14}, () => [Math.random(), Math.random(), Math.random() * 6, 0.5 + Math.random()]);
  function stage(ctx, W, H, s, t, scene, st) {
    // paper
    const g = ctx.createLinearGradient(0, 0, 0, H); g.addColorStop(0, '#efe4cf'); g.addColorStop(1, '#e2d3b6');
    ctx.fillStyle = g; ctx.fillRect(0, 0, W, H);
    ctx.globalAlpha = 0.035; ctx.fillStyle = '#7a5a2c'; for (let i = 0; i < 70; i++) ctx.fillRect((i * 97) % W, (i * 53) % H, 1 + (i % 4) * 6, 1 + (i % 3)); ctx.globalAlpha = 1;
    const gy = H - s * 0.32, Wu = W / s;
    // red sun
    const sunA = (scene.fx || []).find(f => f.k === 'sun'), sunR = s * 0.42 * (1 + (sunA ? sunA.a * 0.12 : 0));
    ctx.fillStyle = `rgba(190,30,35,${0.78 + (sunA ? 0.2 * sunA.a : 0)})`; ctx.beginPath(); ctx.arc(W * 0.78, H * 0.3, sunR, 0, Math.PI * 2); ctx.fill();
    // far mountains in wash
    ctx.fillStyle = 'rgba(60,55,50,.16)'; ctx.beginPath(); ctx.moveTo(0, gy);
    for (let x = 0; x <= W; x += 8) ctx.lineTo(x, gy - s * (0.35 + 0.25 * Math.sin(x / W * 5 + 1) + 0.12 * Math.sin(x / W * 13)));
    ctx.lineTo(W, gy); ctx.fill();
    ctx.fillStyle = 'rgba(40,36,32,.22)'; ctx.beginPath(); ctx.moveTo(0, gy);
    for (let x = 0; x <= W; x += 8) ctx.lineTo(x, gy - s * (0.12 + 0.12 * Math.sin(x / W * 8 + 3)));
    ctx.lineTo(W, gy); ctx.fill();
    // gate (torii) on the right: the WAN
    ctx.fillStyle = 'rgba(150,25,30,.75)'; const tx = W * 0.92;
    ctx.fillRect(tx - s * 0.28, gy - s * 1.25, s * 0.05, s * 1.25); ctx.fillRect(tx + s * 0.23, gy - s * 1.25, s * 0.05, s * 1.25);
    ctx.fillRect(tx - s * 0.4, gy - s * 1.32, s * 0.8, s * 0.07); ctx.fillRect(tx - s * 0.32, gy - s * 1.12, s * 0.64, s * 0.04);
    // ground stroke
    brush(ctx, [[0, gy + 2], [W * 0.3, gy], [W * 0.7, gy + 3], [W, gy + 1]], s * 0.05, '#2a231d', 0.7);
    // petals
    if (!reduce) { ctx.fillStyle = 'rgba(205,80,95,.55)';
      petals.forEach(p => { const x = ((p[0] * W - t * 18 * p[3]) % W + W) % W, y = (p[1] * H + t * 10 * p[3] + Math.sin(t + p[2]) * 6) % H;
        ctx.beginPath(); ctx.ellipse(x, y, 3, 1.6, t + p[2], 0, Math.PI * 2); ctx.fill(); }); }
    // seal
    ctx.fillStyle = 'rgba(178,20,28,.85)'; ctx.fillRect(s * 0.12, s * 0.12, s * 0.34, s * 0.34);
    ctx.fillStyle = '#efe4cf'; ctx.font = `${s * 0.26}px "Yu Mincho","MS Mincho","Noto Serif JP",serif`; ctx.textAlign = 'center'; ctx.fillText('影', s * 0.29, s * 0.39); ctx.textAlign = 'left';
    // effects behind/in front, figure
    const X = x => x * s, Y = y => gy - y * s;
    (scene.fx || []).forEach(f => fxDraw(ctx, f, X, Y, s, t));
    const fig = figure(ctx, X(scene.x), gy, s, scene.pose, scene.dir, {t, alpha: scene.alpha});
    const gl = (scene.fx || []).find(f => f.k === 'glint'); if (gl && fig.tip) sparkle(ctx, fig.tip, gl.a, s);
    // caption
    if (st.caption) { ctx.font = `600 ${Math.max(12, s * 0.15)}px "Yu Mincho","Georgia",serif`; ctx.fillStyle = 'rgba(30,22,18,.85)'; ctx.textAlign = 'center';
      wrap(ctx, st.caption, W / 2, H - s * 0.08, W * 0.9, s * 0.18); ctx.textAlign = 'left'; }
    return Wu;
  }
  function wrap(ctx, text, x, y, maxW, lh) {
    const words = text.split(' '), lines = []; let cur = '';
    words.forEach(w => { const tr = cur ? cur + ' ' + w : w; if (ctx.measureText(tr).width > maxW && cur) { lines.push(cur); cur = w; } else cur = tr; });
    lines.push(cur); lines.slice(-2).forEach((l, i, a) => ctx.fillText(l, x, y - (a.length - 1 - i) * lh));
  }
  function fxDraw(ctx, f, X, Y, s, t) {
    const red = 'rgba(160,18,26,', ink = '#15110e';
    if (f.k === 'enemy' || f.k === 'split') {
      if (f.k === 'enemy') figure(ctx, X(f.x), Y(0), s, f.pose, -1, {ink: '#6d0f15', alpha: 0.85, band: '#2a0b0b', eye: '#ffcf4a', t});
      else { const u = f.u; ctx.save(); ctx.beginPath(); ctx.rect(0, 0, 99999, Y(0.9)); ctx.clip();
        figure(ctx, X(f.x) + u * s * 0.3, Y(0) - u * s * 0.25, s, f.pose, -1, {ink: '#6d0f15', alpha: Math.max(0, 0.85 - u), band: '#2a0b0b', t}); ctx.restore();
        ctx.save(); ctx.beginPath(); ctx.rect(0, Y(0.9), 99999, 9999); ctx.clip();
        figure(ctx, X(f.x), Y(0) + u * s * 0.1, s, f.pose, -1, {ink: '#6d0f15', alpha: Math.max(0, 0.85 - u * 1.2), band: '#2a0b0b', t}); ctx.restore();
        for (let i = 0; i < 10; i++) { const a = i * 0.63, r = u * s * (0.2 + (i % 3) * 0.15);
          ctx.fillStyle = red + Math.max(0, 0.7 - u) + ')'; ctx.beginPath(); ctx.arc(X(f.x) + Math.cos(a) * r, Y(0.9) + Math.sin(a) * r * 0.6, s * 0.02 * (1 + i % 2), 0, Math.PI * 2); ctx.fill(); } }
    } else if (f.k === 'arc') {
      ctx.strokeStyle = red + (0.75 * f.a) + ')'; ctx.lineCap = 'round';
      for (let k = 0; k < 3; k++) { ctx.lineWidth = s * (0.09 - k * 0.025); ctx.beginPath();
        ctx.arc(X(f.x) + s * 0.1, Y(1.0), s * (0.75 + k * 0.05), -Math.PI * 0.42, -Math.PI * 0.42 + Math.PI * 0.75 * f.p); ctx.stroke(); }
    } else if (f.k === 'probe') {
      ctx.fillStyle = red + '.9)'; ctx.beginPath(); ctx.arc(X(f.x), Y(f.y), s * 0.06, 0, Math.PI * 2); ctx.fill();
      ctx.strokeStyle = red + '.35)'; ctx.lineWidth = 2; ctx.beginPath(); ctx.moveTo(X(f.x), Y(f.y)); ctx.lineTo(X(f.x) + s * 0.4, Y(f.y)); ctx.stroke();
    } else if (f.k === 'star') {
      ctx.save(); ctx.translate(X(f.x), Y(f.y)); ctx.rotate(f.r); ctx.fillStyle = ink; ctx.beginPath();
      for (let i = 0; i < 8; i++) { const r = i % 2 ? s * 0.025 : s * 0.08, a = i / 8 * Math.PI * 2; i ? ctx.lineTo(Math.cos(a) * r, Math.sin(a) * r) : ctx.moveTo(r, 0); }
      ctx.fill(); ctx.restore();
    } else if (f.k === 'burst') {
      for (let i = 0; i < 12; i++) { const a = i / 12 * Math.PI * 2, r = s * 0.35 * f.u;
        ctx.fillStyle = (i % 2 ? red : 'rgba(21,17,14,') + (1 - f.u) + ')'; ctx.beginPath(); ctx.arc(X(f.x) + Math.cos(a) * r, Y(f.y) + Math.sin(a) * r, s * 0.025 * (1.5 - f.u), 0, Math.PI * 2); ctx.fill(); }
    } else if (f.k === 'bolt') {
      ctx.save(); ctx.globalAlpha = f.a; ctx.translate(X(f.x), Y(f.y)); ctx.rotate((f.rot || 0) * D); ctx.strokeStyle = ink; ctx.lineWidth = s * 0.02;
      ctx.beginPath(); ctx.moveTo(0, 0); ctx.lineTo(s * 0.45, 0); ctx.stroke(); ctx.fillStyle = red + '1)'; ctx.beginPath(); ctx.moveTo(-s * 0.06, 0); ctx.lineTo(0, -s * 0.03); ctx.lineTo(0, s * 0.03); ctx.fill();
      ctx.restore(); ctx.globalAlpha = 1;
    } else if (f.k === 'spark') {
      for (let i = 0; i < 8; i++) { const a = -Math.PI / 2 + (i - 4) * 0.35, r = s * 0.3 * f.u; ctx.strokeStyle = `rgba(255,190,90,${1 - f.u})`; ctx.lineWidth = 2;
        ctx.beginPath(); ctx.moveTo(X(f.x) + Math.cos(a) * r * 0.5, Y(f.y) + Math.sin(a) * r * 0.5); ctx.lineTo(X(f.x) + Math.cos(a) * r, Y(f.y) + Math.sin(a) * r); ctx.stroke(); }
    } else if (f.k === 'letter' || f.k === 'burn') {
      const u = f.u || 0; ctx.save(); ctx.translate(X(f.x), Y(f.y)); ctx.rotate((f.rot || 0) * D * 0.1);
      ctx.globalAlpha = 1 - u; ctx.fillStyle = '#f7f0e0'; ctx.strokeStyle = ink; ctx.lineWidth = 1.5; ctx.fillRect(-s * 0.13, -s * 0.08, s * 0.26, s * 0.16 * (1 - u)); ctx.strokeRect(-s * 0.13, -s * 0.08, s * 0.26, s * 0.16 * (1 - u));
      ctx.beginPath(); ctx.moveTo(-s * 0.13, -s * 0.08); ctx.lineTo(0, 0); ctx.lineTo(s * 0.13, -s * 0.08); ctx.stroke();
      ctx.fillStyle = red + '1)'; ctx.beginPath(); ctx.arc(0, s * 0.01, s * 0.025, 0, Math.PI * 2); ctx.fill();
      if (f.k === 'burn' && u > 0) for (let i = 0; i < 9; i++) { ctx.fillStyle = i % 2 ? `rgba(230,90,30,${1 - u})` : `rgba(40,30,25,${0.8 - u * 0.6})`;
        ctx.beginPath(); ctx.arc((i - 4) * s * 0.03, -u * s * (0.3 + (i % 3) * 0.2), s * 0.015, 0, Math.PI * 2); ctx.fill(); }
      ctx.restore(); ctx.globalAlpha = 1;
    } else if (f.k === 'paper') {
      if (f.open <= 0) return; const w = s * 0.9 * f.open, x0 = X(f.x) + s * 0.2, y0 = Y(0.95);
      ctx.fillStyle = '#f8f1e2'; ctx.fillRect(x0, y0 - s * 0.32, w, s * 0.4); ctx.fillStyle = '#5a3a20'; ctx.fillRect(x0 - 3, y0 - s * 0.35, 6, s * 0.46); ctx.fillRect(x0 + w - 3, y0 - s * 0.35, 6, s * 0.46);
      const n = Math.floor(f.ink * 18); ctx.strokeStyle = ink; ctx.lineWidth = 2;
      for (let i = 0; i < n; i++) { const cx = x0 + w - s * 0.1 - Math.floor(i / 4) * s * 0.14, cy = y0 - s * 0.25 + (i % 4) * s * 0.08; if (cx < x0 + 8) continue;
        ctx.beginPath(); ctx.moveTo(cx - 5, cy); ctx.lineTo(cx + 5, cy + (i % 3) - 1); if (i % 2) { ctx.moveTo(cx, cy - 4); ctx.lineTo(cx - 1, cy + 6); } ctx.stroke(); }
    } else if (f.k === 'smoke') {
      for (let i = 0; i < 9; i++) { const a = i * 0.7, r = s * (0.15 + f.u * 0.45) * (0.6 + (i % 3) * 0.2);
        ctx.fillStyle = `rgba(80,74,70,${0.45 * (1 - f.u)})`; ctx.beginPath(); ctx.arc(X(f.x) + Math.cos(a) * r * 0.8, Y(0.8) + Math.sin(a) * r * 0.6, r * 0.6, 0, Math.PI * 2); ctx.fill(); }
    }
  }
  function sparkle(ctx, p, a, s) {          // light catching the blade
    ctx.save(); ctx.translate(p[0], p[1]); ctx.fillStyle = `rgba(255,250,235,${0.9 * a})`; ctx.shadowColor = 'rgba(255,60,60,.9)'; ctx.shadowBlur = s * 0.2;
    const r = s * 0.16 * (0.6 + 0.4 * a); ctx.beginPath();
    for (let i = 0; i < 8; i++) { const rr = i % 2 ? r * 0.16 : r, an = i / 8 * Math.PI * 2; i ? ctx.lineTo(Math.cos(an) * rr, Math.sin(an) * rr) : ctx.moveTo(rr, 0); }
    ctx.fill(); ctx.restore();
  }

  // ------------------------------------------------------------------ the panel
  const css = `
  #kage{position:fixed;left:14px;bottom:14px;width:min(620px,calc(100vw - 28px));max-height:calc(100vh - 80px);z-index:2147483300;display:none;flex-direction:column;
    font:500 12px/1.4 "Inter","Segoe UI",system-ui,sans-serif;color:#2a1f18;background:#e9dcc2;border-radius:6px;overflow:hidden;
    box-shadow:0 0 0 1px #5a3a20,0 0 0 6px #2a1a10,0 18px 60px rgba(0,0,0,.6)}
  #kage.on{display:flex}
  #kage .k-bar{display:flex;align-items:center;gap:8px;padding:6px 10px;background:#2a1a10;color:#f2e6cf;letter-spacing:3px;font-size:11px}
  #kage .k-bar b{font-family:"Yu Mincho",Georgia,serif;font-size:14px;letter-spacing:4px;color:#ffd9b0}
  #kage .k-bar span{flex:1;min-width:0;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;letter-spacing:1px;font-size:10.5px;color:#d8c7a8}
  #kage button{all:unset;cursor:pointer;border:1px solid #8a5a30;border-radius:4px;padding:3px 8px;font-size:10px;letter-spacing:1.2px;color:#3a2414;background:#f4ead6}
  #kage button:hover{background:#fff8ea;border-color:#b3121b;color:#b3121b}
  #kage .k-bar button{background:transparent;color:#f2e6cf;border-color:#8a6040}
  #kage canvas{display:block;width:100%;height:230px;flex:none;cursor:pointer}
  #kage .k-body{overflow:auto;padding:8px 12px 12px;flex:1}
  #kage .k-tabs{display:flex;gap:6px;margin:2px 0 8px;flex-wrap:wrap}
  #kage .k-tabs button.on{background:#b3121b;color:#fff;border-color:#b3121b}
  #kage .k-stat{display:flex;gap:6px;flex-wrap:wrap;margin-bottom:6px}
  #kage .k-stat div{background:#f4ead6;border:1px solid #c9a97e;border-radius:4px;padding:3px 7px;font-size:10.5px}
  #kage .k-stat b{color:#b3121b;font-size:12px}
  #kage .k-inc{border-left:3px solid #8a6040;background:#f6eedd;margin:5px 0;padding:5px 8px;border-radius:0 4px 4px 0}
  #kage .k-inc.action,#kage .k-inc.crit{border-color:#b3121b}#kage .k-inc.warn{border-color:#d08a1a}
  #kage .k-inc h6{margin:0;font-size:11.5px;display:flex;gap:8px;align-items:center}
  #kage .k-inc h6 time{color:#7a5a3c;font-weight:500;font-size:10px}
  #kage .k-inc p{margin:2px 0 4px;font-size:11px;color:#3a2a1e}
  #kage .k-inc .k-say{font-family:"Yu Mincho",Georgia,serif;font-style:italic;color:#6a1a14}
  #kage .k-row{display:flex;gap:5px;flex-wrap:wrap}
  #kage table{width:100%;border-collapse:collapse;font-size:11px}#kage td{padding:3px 4px;border-bottom:1px solid #d8c4a0;vertical-align:top}
  #kage .k-note{font-size:10.5px;color:#6a4e36;margin:6px 0}
  #kage .k-gal{display:grid;grid-template-columns:repeat(auto-fill,minmax(170px,1fr));gap:6px}
  #kage .k-gal button{text-align:center;padding:7px 6px}
  #kage-cams{position:fixed;inset:0;z-index:2147483400;display:none;align-items:center;justify-content:center;background:rgba(0,6,10,.6)}
  #kage-cams.on{display:flex}
  #kage-cams .c-box{width:min(560px,92vw);max-height:84vh;overflow:auto;background:rgba(3,12,20,.96);border:1px solid rgba(90,200,255,.45);border-radius:14px;padding:16px 18px;
    color:#cfefff;font:500 12px/1.45 "Inter","Segoe UI",system-ui,sans-serif;box-shadow:0 0 40px rgba(40,160,255,.25)}
  #kage-cams h4{margin:0 0 4px;letter-spacing:3px;color:#e9fbff;font-size:14px}
  #kage-cams .c-it{display:flex;align-items:center;gap:8px;padding:8px;border:1px solid rgba(90,200,255,.2);border-radius:9px;margin:6px 0}
  #kage-cams .c-it b{color:#fff}#kage-cams .c-it small{display:block;color:#7fb2c4}
  #kage-cams button{all:unset;cursor:pointer;color:#7fdcff;border:1px solid rgba(90,200,255,.45);border-radius:7px;padding:4px 10px;font-size:10.5px;letter-spacing:1.4px}
  #kage-cams button:hover{color:#fff;border-color:#bfefff}
  #kage-cams input{all:unset;box-sizing:border-box;border:1px solid rgba(90,200,255,.35);border-radius:7px;padding:6px 9px;color:#fff;width:100%;margin:3px 0}
  #kage-cams p{color:#9fc9d8;margin:6px 0}`;

  let root, cv, ctx, body, bar, raf = 0, open = false, G = null, admin = false, post = null, tab = 'reports';
  let cur = null, curStart = 0, caption = '', lastSeen = null, queue = [], speaking = null, lastFrame = 0;
  const voiceOn = () => localStorage.getItem('kage.voice') !== 'off';

  function build() {
    if (root) return;
    const st = document.createElement('style'); st.textContent = css; document.head.appendChild(st);
    root = document.createElement('div'); root.id = 'kage';
    root.innerHTML = '<div class="k-bar"><b class="k-nm">影 GUARDIAN</b><span class="k-st">THE GUARDIAN · JARVIS IS THE KEEPER</span>' +
      '<button class="k-v" title="He speaks his reports">🔊 VOICE</button><button class="k-x" title="Close">✕</button></div>' +
      '<canvas title="Click to see the vow again"></canvas><div class="k-body"></div>';
    document.body.appendChild(root);
    cv = root.querySelector('canvas'); ctx = cv.getContext('2d'); body = root.querySelector('.k-body'); bar = root.querySelector('.k-st');
    root.querySelector('.k-x').onclick = close;
    const vb = root.querySelector('.k-v'), sv = () => vb.textContent = voiceOn() ? '🔊 VOICE' : '🔇 VOICE OFF';
    vb.onclick = () => { localStorage.setItem('kage.voice', voiceOn() ? 'off' : 'on'); sv(); if (!voiceOn() && speaking) { speaking.pause(); speaking = null; } }; sv();
    cv.onclick = () => play('vow', null);
    body.onclick = e => {
      const b = e.target.closest('button'); if (!b) return;
      if (b.dataset.tab) { tab = b.dataset.tab; render(); return; }
      if (b.dataset.play) { const inc = G && G.incidents.find(x => String(x.id) === b.dataset.inc); play(b.dataset.play, inc || null, !!inc); return; }
      if (b.dataset.g) { guard(b.dataset.g, b.dataset.ip); return; }
      if (b.dataset.cams) { cams(); return; }
      if (b.dataset.own) { owner(b.dataset.own); return; }
    };
  }
  async function guard(action, ip) {
    const txt = {unblock: 'Lift the block on ' + ip + '?', allow: 'Never block ' + ip + ' automatically again?', unallow: 'Remove ' + ip + ' from the allow list?',
                 block: 'Block ' + ip + ' at the WAN for 24 hours?'}[action];
    if (!confirm(txt)) return;
    try { const r = await fetch('/hud/systems/guard', {method: 'POST', headers: {'Content-Type': 'application/json', Authorization: 'Bearer ' + tok()}, body: JSON.stringify({action, ip})});
      const j = await r.json().catch(() => ({})); alert(j.message || ('Failed (' + r.status + ')')); if (j.ok && action === 'unblock') play('bow', null); } catch (e) { alert('Failed: ' + e.message); }
  }

  async function owner(action) {                      // rename / auto-block on-off (owner only; the server re-checks)
    let name = '';
    if (action === 'rename') { name = prompt('A new name for your guardian (letters only). Leave it empty for a new random one.', ''); if (name === null) return; }
    if (action === 'autoblock_on' && !confirm('Let ' + NM() + ' block attackers at your router for 24 hours on his own? Only public internet addresses, at most 40 a day, each one reported. Needs a pfSense router connected.')) return;
    try { const r = await fetch('/hud/systems/guard', {method: 'POST', headers: {'Content-Type': 'application/json', Authorization: 'Bearer ' + tok()}, body: JSON.stringify({action, name})});
      const j = await r.json().catch(() => ({})); alert(j.message || ('Failed (' + r.status + ')')); if (j.ok) play(action === 'rename' ? 'vow' : 'bow', null); } catch (e) { alert('Failed: ' + e.message); }
  }
  const NM = () => (G && G.name) || 'Your guardian';
  const ago = s => s < 90 ? Math.round(s) + ' s' : s < 5400 ? Math.round(s / 60) + ' min' : s < 172800 ? Math.round(s / 3600) + ' h' : Math.round(s / 86400) + ' days';
  const when = t => new Date(t * 1000).toLocaleString([], {month: 'short', day: 'numeric', hour: '2-digit', minute: '2-digit'});
  function render() {
    if (!root || !open) return;
    const g = G || {incidents: [], blocks: {}, stats: {}, wan: {}, intel: {}, suricata: {}}, st = g.stats || {}, w = g.wan || {}, now = Date.now() / 1000;
    bar.textContent = (g.error ? 'TROUBLE: ' + g.error : (speaking ? 'REPORTING' : cur && cur.name !== 'patrol' ? 'IN ACTION' : 'PATROLLING THE GATE') +
      (g.last_cycle ? ' · LAST LOOK ' + ago(now - g.last_cycle) + ' AGO' : '')).toUpperCase();
    root.querySelector('.k-nm').textContent = '影 ' + NM().toUpperCase();
    const h = [];
    h.push('<div class="k-tabs">' + [['reports', 'REPORTS'], ['wan', 'THE GATE (WAN)'], ['blocks', 'BLOCKED · ' + Object.keys(g.blocks || {}).length], ['intel', 'THREAT SCROLL'],
      ['gallery', 'ANIMATIONS'], ['cams', 'CAMERAS']].map(([k, l]) => `<button data-tab="${k}" class="${tab === k ? 'on' : ''}">${l}</button>`).join('') + '</div>');
    h.push('<div class="k-stat">' + [['knocks', 'internet knocks today'], ['blocks', 'blocked today'], ['feed_blocks', 'threat-list hits'], ['ids_alerts', 'IDS alerts'],
      ['ads', 'ads & trackers stopped']].map(([k, l]) => `<div><b>${st[k] || 0}</b> ${l}</div>`).join('') + '</div>');
    if (tab === 'reports') {
      const inc = (g.incidents || []).slice().reverse();
      h.push(inc.map(i => `<div class="k-inc ${esc(i.level)}"><h6><span>${esc(i.title)}</span><time>${when(i.t)}</time><span style="flex:1"></span>` +
        `<button data-play="${esc(i.anim)}" data-inc="${i.id}" title="Watch it again">▶ REPLAY</button></h6><p>${esc(i.text)}</p>` +
        (i.say ? `<p class="k-say">“${esc(i.say)}”</p>` : '') +
        (admin && i.ip && /^\d+\.\d+\.\d+\.\d+$/.test(i.ip) && (g.blocks || {})[i.ip] ? `<div class="k-row"><button data-g="unblock" data-ip="${esc(i.ip)}">UNBLOCK ${esc(i.ip)}</button><button data-g="allow" data-ip="${esc(i.ip)}">ALWAYS ALLOW</button></div>` : '') +
        '</div>').join('') || '<div class="k-note">No reports yet. ' + esc(NM()) + ' is patrolling.</div>');
    } else if (tab === 'wan') {
      h.push('<table>' + [['Router', g.router ? (w.os || 'connected') + (w.if ? ' · internet port ' + w.if : '') : 'not connected (optional: --router in the installer)'],
        ['Cable speed', w.speed], ['Router\'s internet address', w.ip], ['Upstream gateway', w.gateway],
        ['Traffic now', g.router ? (w.in_mbps != null ? '↓ ' + w.in_mbps + ' Mb/s · ↑ ' + w.out_mbps + ' Mb/s' : 'measuring...') : ''],
        ['Suricata (intrusion detector)', (g.suricata || {}).running ? 'running on ' + g.suricata.instances.join(', ') : w.suricata_running ? 'running' : g.router ? 'not running' : ''],
        ['Auto-block', g.autoblock ? (g.can_block ? 'ON: blocks attackers at the router for 24 h' : 'ON, but it needs a pfSense router connected to act') : 'OFF: watches and reports only']]
        .filter(r => r[1]).map(r => `<tr><td>${esc(r[0])}</td><td>${esc(r[1])}</td></tr>`).join('') + '</table>');
      h.push('<div class="k-note">' + (w.behind_nat ? 'Your router sits behind another one (your provider\'s box or a building network), so most unsolicited attacks are stopped before they reach this gate. ' : '') +
        esc(NM()) + ' watches who knocks at your assistant\'s front door and new devices joining your network' + (g.router ? ', plus your router\'s firewall log and every machine that tries to call a known-bad address.' : '.') + '</div>');
      if (admin) h.push('<div class="k-row"><button data-own="rename">✎ RENAME ' + esc(NM().toUpperCase()) + '</button>' +
        (g.autoblock ? '<button data-own="autoblock_off">WATCH ONLY</button>' : '<button data-own="autoblock_on">ALLOW AUTO-BLOCK</button>') + '</div>');
      if (g.watching && g.watching.length) h.push('<div class="k-note">Watching now: ' + g.watching.map(esc).join(', ') + '</div>');
    } else if (tab === 'blocks') {
      const b = Object.entries(g.blocks || {});
      h.push(b.length ? '<table>' + b.map(([ip, x]) => `<tr><td>${esc(ip)}</td><td>${esc(x.reason)}<br><small>by ${esc(x.by)} · ${when(x.at)} · lifts in ${ago(x.until - now)}</small>` +
        (admin ? `<div class="k-row"><button data-g="unblock" data-ip="${esc(ip)}">UNBLOCK</button><button data-g="allow" data-ip="${esc(ip)}">ALWAYS ALLOW</button></div>` : '') + '</td></tr>').join('') + '</table>'
        : '<div class="k-note">Nobody is blocked right now.' + (g.can_block ? ' Blocks last 24 hours, use pfSense\'s own EasyRule list (Firewall › Aliases › EasyRuleBlockHostsWAN), and only ever hit public internet addresses.' : ' ' + esc(NM()) + ' only watches and reports; blocking needs a pfSense router and auto-block switched on (THE GATE tab).') + '</div>');
      if ((g.allow || []).length) h.push('<h4>Always allowed</h4><table>' + g.allow.map(ip => `<tr><td>${esc(ip)}</td><td>${admin ? `<button data-g="unallow" data-ip="${esc(ip)}">REMOVE</button>` : ''}</td></tr>`).join('') + '</table>');
    } else if (tab === 'intel') {
      const it = g.intel || {}, f = it.feeds || {};
      h.push('<div class="k-note">Every day ' + esc(NM()) + ' reads CISA\'s list of flaws attackers are using right now (' + (it.total || '?') + ' total) and keeps the ones for software like yours. ' +
        (Object.keys(f).length ? 'pfBlockerNG on your router refreshes the attacker address lists on its own.' : '') + (it.at ? ' Last read ' + ago(now - it.at) + ' ago.' : '') + (it.error ? ' Problem: ' + esc(it.error) : '') + '</div>');
      h.push('<table>' + (it.items || []).map(x => `<tr><td>${esc(x.added)}</td><td><b>${esc(x.what)}</b> · ${esc(x.cve)}${x.ransom ? ' · <b style="color:#b3121b">used by ransomware</b>' : ''}<br><small>${esc(x.name)}</small></td></tr>`).join('') + '</table>');
      if (Object.keys(f).length) h.push('<h4 style="margin:10px 0 2px">Address lists (pfBlockerNG)</h4><table>' + Object.entries(f).map(([k, v]) => `<tr><td>${esc(k.replace(/_/g, ' '))}</td><td>updated ${ago(now - v)} ago</td></tr>`).join('') + '</table>');
    } else if (tab === 'gallery') {
      h.push('<div class="k-note">Every move ' + esc(NM()) + ' knows. Each report uses one of these, then he kneels and offers his sword while he reports. Press ▶ REPLAY on a report to see it again.</div>');
      h.push('<div class="k-gal">' + GALLERY.map(([k, l]) => `<button data-play="${k}">▶ ${l}</button>`).join('') + '</div>');
    } else if (tab === 'cams') {
      h.push('<div class="k-note">Your cameras live on their own console (UniFi Protect, an NVR...). Jarvis keeps only the addresses, in this browser; you sign in on the console\'s own page with whichever account it needs.</div><button data-cams="1">OPEN THE CAMERA HUB</button>');
    }
    const sc = body.scrollTop; body.innerHTML = h.join(''); body.scrollTop = sc;
  }

  // ------------------------------------------------------------------ playback + voice
  function play(name, inc, replay) {
    if (!A[name]) name = 'kneel';
    cur = {name, inc, replay}; curStart = performance.now(); caption = inc ? (inc.say || inc.title) : A[name].cap || '';
    if (inc && voiceOn() && (replay || !inc._spoken)) { inc._spoken = true; queue = [inc]; }
    render();
  }
  async function speak(text) {
    try {
      const r = await fetch('/api/v1/audio/speech', {method: 'POST', headers: {'Content-Type': 'application/json', Authorization: 'Bearer ' + tok()},
        body: JSON.stringify({input: text, model: 'kokoro', voice: VOICE, speed: 0.86})});
      if (!r.ok) throw new Error(r.status);
      const a = new Audio(URL.createObjectURL(await r.blob()));
      a.preservesPitch = false; a.playbackRate = 0.93;                 // a little lower and rougher
      speaking = a; render();
      await a.play(); await new Promise(ok => { a.onended = ok; a.onpause = ok; });
    } catch (e) { /* no voice: the caption still shows */ }
    speaking = null; render();
  }
  function frame(now) {
    if (!open) return; raf = requestAnimationFrame(frame);
    if (now - lastFrame < 30) return; lastFrame = now;
    const r = cv.getBoundingClientRect(), dpr = Math.min(2, devicePixelRatio || 1);
    if (cv.width !== Math.round(r.width * dpr)) { cv.width = Math.round(r.width * dpr); cv.height = Math.round(r.height * dpr); }
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    const W = r.width, H = r.height, s = H / 2.35, Wu = W / s, t = (now - curStart) / 1000;
    let scene;
    if (cur && A[cur.name]) {
      const a = A[cur.name];
      if (t < a.dur) scene = a.f(t, Wu);
      else if (cur.name !== 'kneel' && (cur.inc || speaking || queue.length)) { cur = {name: 'kneel', inc: cur.inc}; curStart = now; scene = A.kneel.f(0, Wu); }
      else if (cur.name === 'kneel' && (speaking || queue.length || t < a.dur + 2.5)) scene = a.f(Math.min(t, a.dur), Wu);
      else { cur = null; caption = ''; render(); }
    }
    if (!scene) scene = A.patrol.f(now / 1000, Wu);
    if (cur && cur.name === 'kneel' && queue.length && !speaking && t > 1.6) { const inc = queue.shift(); speak(inc.say || inc.title); }
    stage(ctx, W, H, s, now / 1000, scene, {caption});
  }

  // ------------------------------------------------------------------ data from the map
  function update(g, isAdmin, postFn) {
    G = g || G; admin = !!isAdmin; post = postFn;
    if (!G || !G.incidents) return;
    const ids = G.incidents.map(i => i.id), mx = ids.length ? Math.max(...ids) : 0;
    if (lastSeen == null) { lastSeen = +(localStorage.getItem('kage.seen') || 0) || mx; if (!localStorage.getItem('kage.vowSeen') && open) { localStorage.setItem('kage.vowSeen', 1); play('vow', G.incidents.find(i => i.kind === 'vow') || null); } }
    const fresh = G.incidents.filter(i => i.id > lastSeen);
    if (fresh.length) {
      lastSeen = mx; localStorage.setItem('kage.seen', mx);
      const top = fresh.find(i => /action|crit/.test(i.level)) || fresh.find(i => i.level === 'warn') || fresh[fresh.length - 1];
      window.JarvisNinja.lastAlert = {t: Date.now(), level: top.level};
      if (open) play(top.anim, top);
      else if (/action|crit/.test(top.level)) { toggle(true); play(top.anim, top); }       // something was blocked: he comes to report
    }
    render();
  }
  function toggle(force) {
    build(); open = force === true ? true : force === false ? false : !open;
    root.classList.toggle('on', open); cancelAnimationFrame(raf);
    if (open) { raf = requestAnimationFrame(frame); render();
      if (!localStorage.getItem('kage.vowSeen') && G) { localStorage.setItem('kage.vowSeen', 1); play('vow', G.incidents.find(i => i.kind === 'vow') || null); } }
    else if (speaking) { speaking.pause(); speaking = null; }
  }
  function close() { toggle(false); }

  // ------------------------------------------------------------------ camera hub (your camera consoles; sign in on their own pages)
  let camBox;
  const camList = () => { try { return JSON.parse(localStorage.getItem('jarvis.cams') || '[]'); } catch (e) { return []; } };
  function cams() {
    if (!camBox) { camBox = document.createElement('div'); camBox.id = 'kage-cams'; document.body.appendChild(camBox);
      camBox.onclick = e => { if (e.target === camBox) camBox.classList.remove('on');
        const b = e.target.closest('button'); if (!b) return;
        const L2 = camList();
        if (b.dataset.c === 'open') window.open(b.dataset.u, '_blank', 'noopener');
        if (b.dataset.c === 'del' && confirm('Remove ' + L2[b.dataset.i].name + ' from the camera hub?')) { L2.splice(+b.dataset.i, 1); localStorage.setItem('jarvis.cams', JSON.stringify(L2)); cams(); }
        if (b.dataset.c === 'add') { const n = camBox.querySelector('.c-n').value.trim(), u = camBox.querySelector('.c-u').value.trim();
          if (!/^https?:\/\/[^\s"'<>]+$/i.test(u)) { alert('Type the console address, starting with https:// (for example https://192.168.1.10/protect).'); return; }
          L2.push({name: n || u.replace(/^https?:\/\//, ''), url: u}); localStorage.setItem('jarvis.cams', JSON.stringify(L2)); cams(); }
        if (b.dataset.c === 'x') camBox.classList.remove('on'); }; }
    const L2 = camList();
    camBox.innerHTML = '<div class="c-box"><h4>◉ CAMERA HUB</h4><p>Your camera consoles (UniFi Protect, an NVR, a camera\'s own web page). OPEN takes you to each one\'s own sign-in page in a new window, where you pick the right account. ' +
      'Jarvis never sees or stores the passwords, and the consoles won\'t show their video inside another page, so each opens on its own.</p>' +
      L2.map((c, i) => `<div class="c-it"><div style="flex:1"><b>${esc(c.name)}</b><small>${esc(c.url)}</small></div><button data-c="open" data-u="${esc(c.url)}">OPEN ↗</button><button data-c="del" data-i="${i}">✕</button></div>`).join('') +
      `<div class="c-it"><div style="flex:1"><b>UniFi cloud sign-in</b><small>https://unifi.ui.com (if you use UniFi: any console, from anywhere)</small></div><button data-c="open" data-u="https://unifi.ui.com">OPEN ↗</button></div>` +
      '<p style="margin-top:12px">Add a console (saved in this browser only):</p><input class="c-n" placeholder="Name, e.g. Front door NVR" maxlength="40"><input class="c-u" placeholder="https://192.168.1.x  (its local address)">' +
      '<div style="display:flex;gap:8px;justify-content:flex-end;margin-top:8px"><button data-c="x">CLOSE</button><button data-c="add">+ ADD</button></div></div>';
    camBox.classList.add('on');
  }

  // ------------------------------------------------------------------ the tiny ninja on the 3D map (walks the WAN line)
  function drawMini(c, x, y, h, t, dir, hot) {
    const s = h / 1.8, p = hot ? keys((t * 1.6) % 2, [[0, 'slashHi'], [0.5, 'slashLo'], [1.2, 'slashLo'], [2, 'slashHi']]) : walk(t * 6);
    c.save(); c.globalCompositeOperation = 'source-over';
    c.shadowColor = hot ? 'rgba(255,60,60,.95)' : 'rgba(255,90,90,.7)'; c.shadowBlur = h * 0.5;
    figure(c, x, y, s, hot ? Object.assign({}, p, {drawn: 1}) : p, dir, {ink: '#0a0606', t, band: '#ff2a35', blade: '#fff', glow: 'rgba(255,40,50,1)'});
    c.restore();
  }

  window.JarvisNinja = {toggle, update, cams, drawMini, play: (n) => { toggle(true); play(n, null); }, get isOpen() { return open; }, lastAlert: null};
})();
