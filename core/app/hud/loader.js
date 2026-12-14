/* Loaded by Open WebUI as /static/loader.js (the proxy sends it here). Starts the first-run setup panel and the HUD. */
(() => {
  for (const f of ['setup.js', 'hud.js']) {
    const s = document.createElement('script'); s.src = '/hud/' + f; s.defer = true; document.head.appendChild(s);
  }
})();
