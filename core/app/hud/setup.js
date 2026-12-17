/* First-run setup panel. Shown once to the owner (the first account = Open WebUI admin) after signing in, or any time
   at  <address>/#assistant-setup .  The API key goes from this form straight to the assistant's server, which checks
   it with Anthropic and stores it encrypted (AES-256-GCM). It never enters a chat, so it is never in chat history.
   Or the owner picks their Claude plan (Pro/Max): they sign in once on the server with  ./jarvisctl login .
   Then this page connects the chat window to the brain (installs the "Assistant Brain" function in Open WebUI),
   makes it the default model, and turns on spoken replies. */
(() => {
  'use strict';
  if (window.__byojSetup) return; window.__byojSetup = 1;
  const tok = () => localStorage.getItem('token');
  const H = () => ({'Content-Type': 'application/json', Authorization: 'Bearer ' + tok()});
  const esc = s => String(s == null ? '' : s).replace(/[&<>"']/g, c => ({'&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;'}[c]));
  const FN = 'assistant_brain', MODEL = FN + '.assistant';

  async function owui(method, path, body) {
    const r = await fetch(path, {method, headers: H(), body: body ? JSON.stringify(body) : undefined});
    let j = null; try { j = await r.json(); } catch (e) {}
    return {ok: r.ok, status: r.status, j};
  }

  // Connect Open WebUI to the brain: install/refresh the pipe function, activate it, name it, make it the default.
  async function wireOpenWebUI(name, note) {
    note('Connecting the chat window to the brain...');
    const code = await (await fetch('/hud/owui/brain_pipe.py', {headers: H(), cache: 'no-store'})).text();
    const fn = {id: FN, name: name + ' Brain', content: code, meta: {description: 'Connects the chat to ' + name + "'s brain (Claude)."}};
    let r = await owui('GET', '/api/v1/functions/id/' + FN);
    r = r.ok ? await owui('POST', '/api/v1/functions/id/' + FN + '/update', fn) : await owui('POST', '/api/v1/functions/create', fn);
    if (!r.ok) throw new Error('Open WebUI refused the brain function (' + r.status + '): ' + JSON.stringify(r.j || {}).slice(0, 200));
    r = await owui('GET', '/api/v1/functions/id/' + FN);
    if (r.ok && r.j && !r.j.is_active) await owui('POST', '/api/v1/functions/id/' + FN + '/toggle');
    await owui('POST', '/api/v1/functions/id/' + FN + '/valves/update', {assistant_name: name});
    note('Making ' + name + ' your default and turning on spoken replies...');
    const s = await owui('GET', '/api/v1/users/user/settings');
    const settings = (s.ok && s.j) || {};
    settings.ui = Object.assign({}, settings.ui || {}, {models: [MODEL], responseAutoPlayback: true});
    await owui('POST', '/api/v1/users/user/settings/update', settings);
  }

  function panel(st, me) {
    const wrap = document.createElement('div');
    wrap.id = 'byoj-setup';
    wrap.innerHTML = `
<style>
#byoj-setup{position:fixed;inset:0;z-index:2147483600;background:rgba(3,8,12,.82);display:flex;align-items:center;justify-content:center;
  font:14px/1.45 "Inter","Segoe UI",Roboto,system-ui,sans-serif;color:#dff7ff}
#byoj-setup .p{width:min(520px,94vw);max-height:92vh;overflow:auto;background:#0b1118;border:1px solid rgba(90,200,255,.4);border-radius:14px;
  box-shadow:0 0 40px rgba(60,180,255,.25);padding:22px 24px}
#byoj-setup h2{margin:0 0 4px;font-size:20px;letter-spacing:2px;color:#7fdcff}
#byoj-setup p{margin:6px 0;color:#9fd3e6}
#byoj-setup label{display:block;margin:14px 0 4px;font-size:11px;letter-spacing:1.5px;color:#7fdcff}
#byoj-setup input,#byoj-setup select{width:100%;box-sizing:border-box;background:#06121a;color:#e9fbff;border:1px solid rgba(90,200,255,.35);
  border-radius:8px;padding:9px 10px;font:inherit}
#byoj-setup .row{display:flex;gap:10px}#byoj-setup .row>div{flex:1}
#byoj-setup button{margin-top:18px;width:100%;padding:11px;border-radius:9px;border:1px solid rgba(90,200,255,.7);background:#0f2533;color:#fff;
  font:600 14px inherit;letter-spacing:2px;cursor:pointer}
#byoj-setup button:disabled{opacity:.5;cursor:wait}
#byoj-setup .note{margin-top:10px;min-height:20px;color:#ffd27f}
#byoj-setup .ok{color:#45f0a0}
#byoj-setup a{color:#7fdcff}
#byoj-setup code{font-size:11px;word-break:break-all;color:#bfefff}
#byoj-setup .x{float:right;cursor:pointer;color:#7fdcff;font-size:18px;line-height:1}
#byoj-setup .seg{display:flex;gap:8px;margin-top:4px}#byoj-setup .seg label{flex:1;margin:0;padding:9px;border:1px solid rgba(90,200,255,.35);border-radius:8px;
  cursor:pointer;font-size:12px;letter-spacing:.5px;color:#dff7ff}#byoj-setup .seg input{width:auto;margin-right:6px}
#byoj-setup .sm{font-size:12px}#byoj-setup button.sec{margin-top:8px;padding:8px;font-size:12px;background:transparent}
#byoj-setup .chk{display:flex;align-items:center;gap:8px;margin-top:12px;font-size:12px}#byoj-setup .chk input{width:auto}
</style>
<div class="p">
  ${st.configured ? '<span class="x" title="Close">&times;</span>' : ''}
  <h2>${st.configured ? 'SETTINGS' : 'SET UP YOUR ASSISTANT'}</h2>
  <p>${st.configured ? 'Change your assistant\'s name, brain or voice. Leave the key empty to keep the current one.'
      : 'One minute and you\'re done. Your API key goes straight to your own server, is checked with Anthropic, and is stored encrypted (AES-256). It never goes into a chat.'}</p>
  <div class="row">
    <div><label>ASSISTANT'S NAME</label><input class="n" maxlength="30" value="${esc(st.name || 'Jarvis')}"></div>
    <div><label>YOUR NAME</label><input class="o" maxlength="40" value="${esc(st.owner || me.name || '')}"></div>
  </div>
  <label>HOW THE BRAIN SIGNS IN TO CLAUDE</label>
  <div class="seg"><label><input type="radio" name="au" value="api" ${st.auth !== 'subscription' ? 'checked' : ''}>API key (pay per use)</label>
    <label><input type="radio" name="au" value="subscription" ${st.auth === 'subscription' ? 'checked' : ''}>My Claude plan (Pro / Max)</label></div>
  <div class="api">
    <label>ANTHROPIC API KEY ${st.has_api_key ? '(saved - leave empty to keep)' : ''}</label>
    <input class="k" type="password" autocomplete="off" spellcheck="false" placeholder="sk-ant-...">
    <p class="sm">Get one at <a href="https://console.anthropic.com/settings/keys" target="_blank" rel="noopener">console.anthropic.com</a> (API usage is billed by Anthropic to your account).</p>
  </div>
  <div class="plan">
    <p class="sm">${st.plan_signed_in ? '<span class="ok">✓ Signed in to your Claude plan on the server.</span>' : 'Not signed in yet.'}
      Chats then count toward your plan's usage limits instead of a bill. To sign in (once), run this on the server and open the link it shows:</p>
    <p><code>./jarvisctl login</code></p>
  </div>
  <div class="row">
    <div><label>BRAIN</label><select class="m">${Object.entries(st.models || {}).map(([k, v]) => `<option value="${esc(k)}" ${k === st.model ? 'selected' : ''}>${esc(v)}</option>`).join('')}</select></div>
    <div><label>VOICE</label><select class="v">${Object.entries(st.voices || {}).map(([k, v]) => `<option value="${esc(k)}" ${k === st.voice ? 'selected' : ''}>${esc(v)}</option>`).join('')}</select></div>
  </div>
  <label>YOUR HOME ON THE NETWORK MAP</label>
  <p class="sm">${esc(st.home && st.home.label ? (st.home.type || 'house') + ' · ' + st.home.label : 'Not set yet: a house is drawn.')}
    <button class="sec hm" type="button">⌂ SET YOUR HOME (house, apartment, office...)</button></p>
  <div class="row">
    <div><label>YOUR GUARDIAN NINJA'S NAME</label><input class="nj" maxlength="24" value="${esc(st.ninja || '')}" placeholder="made up on first start"></div>
    <div><label>NIGHTLY SELF-REVIEW</label><select class="rf"><option value="on" ${st.reflect !== false ? 'selected' : ''}>On, at ${esc(st.reflect_hour)}:00</option><option value="off" ${st.reflect === false ? 'selected' : ''}>Off</option></select></div>
  </div>
  <p class="sm">Fast lane (instant answers from a small local model): ${st.fast_lane ? 'on · ' + esc(st.fast_lane_note || '') : 'off (install with --ollama to turn it on)'}.
    Ears (wake word, voice and face ID): ${st.ears ? 'on' : 'off (install with --ears)'}.</p>
  <button class="go">${st.configured ? 'SAVE' : 'FINISH SETUP'}</button>
  <div class="note"></div>
  <details style="margin-top:12px"><summary style="cursor:pointer;color:#7fdcff;font-size:12px;letter-spacing:1px">MORE: ADDRESS AND SSH KEY</summary>
    <p style="font-size:12px">Your devices reach your assistant at: <code>${esc(st.public_url || '(set by the installer)')}</code></p>
    <p style="font-size:12px">To let it manage a server or NAS, add its SSH public key to that machine's <code>~/.ssh/authorized_keys</code>:</p>
    <p><code>${esc(st.ssh_public_key || '(created on first start)')}</code></p>
    <p style="font-size:11px;color:#6fa9bd">Build Your Own Jarvis ${esc(st.version || '')}</p>
  </details>
</div>`;
    document.body.appendChild(wrap);
    const q = s => wrap.querySelector(s), note = (t, ok) => { q('.note').textContent = t; q('.note').className = 'note' + (ok ? ' ok' : ''); };
    const close = () => { wrap.remove(); if (location.hash === '#assistant-setup') history.replaceState(null, '', location.pathname); };
    if (q('.x')) q('.x').onclick = close;
    const au = () => (wrap.querySelector('input[name=au]:checked') || {}).value || 'api';
    const showAu = () => { q('.api').style.display = au() === 'api' ? '' : 'none'; q('.plan').style.display = au() === 'api' ? 'none' : ''; };
    wrap.querySelectorAll('input[name=au]').forEach(x => x.onchange = showAu); showAu();
    q('.hm').onclick = () => { if (window.__jarvisOpenHome) { close(); window.__jarvisOpenHome(); } else note('The HUD is still loading - try again in a moment.'); };
    q('.go').onclick = async () => {
      const body = {name: q('.n').value.trim(), owner: q('.o').value.trim(), api_key: au() === 'api' ? q('.k').value.trim() : '', model: q('.m').value,
                    voice: q('.v').value, auth: au(), ninja: q('.nj').value.trim(), reflect: q('.rf').value === 'on'};
      if (au() === 'api' && !st.has_api_key && !body.api_key) return note('Paste your Anthropic API key first.');
      q('.go').disabled = true; note(body.api_key ? 'Checking your key with Anthropic...' : 'Saving...');
      try {
        const r = await fetch('/hud/setup', {method: 'POST', headers: H(), body: JSON.stringify(body)});
        const j = await r.json().catch(() => ({}));
        q('.k').value = '';
        if (!r.ok || !j.ok) { q('.go').disabled = false; return note(j.message || ('Setup failed (' + r.status + ')')); }
        await wireOpenWebUI(j.state.name, note);
        note(j.message + ' Reloading...', true);
        setTimeout(() => location.reload(), 1500);
      } catch (e) { q('.go').disabled = false; note('Problem: ' + (e.message || e)); }
    };
  }

  async function check() {
    if (!tok()) return false;
    let c;
    try { const r = await fetch('/hud/config', {headers: H(), cache: 'no-store'}); if (!r.ok) return false; c = await r.json(); }
    catch (e) { return false; }
    const want = location.hash === '#assistant-setup';
    if (!c.admin || (c.setup_done && c.configured && !want)) return true;
    if (document.getElementById('byoj-setup')) return true;
    const st = await (await fetch('/hud/setup', {headers: H(), cache: 'no-store'})).json();
    const me = (await owui('GET', '/api/v1/auths/')).j || {};
    panel(st, me);
    return true;
  }

  // Wait until the owner has signed in (the token appears in localStorage), then check once.
  let tries = 0;
  const timer = setInterval(async () => { if (await check() || ++tries > 600) clearInterval(timer); }, 2000);
  addEventListener('hashchange', () => { if (location.hash === '#assistant-setup') check(); });
})();
