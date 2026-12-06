(() => {
  const key = document.querySelector('meta[name="prelude-key"]')?.content;
  if (!key) return;
  // The native host process owns its lifetime, including reloads and suspended windows.
  if (new URLSearchParams(location.search).get('window') === 'desktop') return;
  const id = crypto.randomUUID();
  const report = (action) => fetch('/api', {
    method: 'POST', keepalive: true,
    headers: {'Content-Type': 'application/json', 'X-Prelude-Key': key},
    body: JSON.stringify({action, payload: {id}}),
  }).catch(() => {});
  const ping = () => report('window.ping');
  window.addEventListener('pageshow', ping);
  document.addEventListener('visibilitychange', ping);
  window.addEventListener('pagehide', () => report('window.close'));
  setInterval(ping, 20000);
  ping();
})();
