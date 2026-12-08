// Run before the stylesheets so the first frame respects the saved and system preferences.
(() => {
  const root = document.documentElement;
  const meta = document.querySelector('meta[name="theme-color"]');
  const systemDark = matchMedia('(prefers-color-scheme: dark)');
  const reduced = matchMedia('(prefers-reduced-transparency: reduce)');
  const forced = matchMedia('(forced-colors: active)');
  const contrast = matchMedia('(prefers-contrast: more)');
  const host = window === window.top ? window.chrome?.webview : null;
  // The first native reply supplies Windows' transparency setting, including on F5.
  let windowsSolid = Boolean(host);
  let scene = 'none';
  let lastMessage;

  function paint() {
    const mode = root.dataset.mode;
    const dark = mode === 'dark' || (mode === 'system' && systemDark.matches);
    const theme = dark ? 'dark' : 'light';
    const solid = root.dataset.material === 'solid' || windowsSolid || reduced.matches || forced.matches || contrast.matches;
    const material = solid ? 'solid' : 'glass';
    if (root.dataset.effectiveMaterial !== material) root.dataset.effectiveMaterial = material;
    if (root.dataset.theme !== theme) root.dataset.theme = theme;
    if (root.style.colorScheme !== theme) root.style.colorScheme = theme;
    const themeColor = dark ? '#28303d' : '#f1f3f6';
    if (meta && meta.content !== themeColor) meta.content = themeColor;
    const message = 'appearance:' + theme + ':' + (solid ? 'none' : scene);
    if (host && lastMessage !== message) {
      lastMessage = message;
      host.postMessage(message);
    }
  }

  window.addEventListener('prelude:scene-palette', ({detail}) => {
    if (detail === null) scene = 'none';
    else {
      const channels = ['r', 'g', 'b'];
      if (typeof detail !== 'object' || Object.keys(detail).length !== 3 ||
          !channels.every(key => Object.prototype.hasOwnProperty.call(detail, key) &&
              Number.isInteger(detail[key]) && detail[key] >= 0 && detail[key] <= 255)) return;
      scene = channels.map(key => detail[key].toString(16).padStart(2, '0')).join('');
    }
    paint();
  });
  host?.addEventListener('message', ({data}) => {
    if (data !== 'system-material:solid' && data !== 'system-material:glass') return;
    windowsSolid = data === 'system-material:solid';
    paint();
  });
  paint();
  new MutationObserver(paint).observe(root, {attributes: true, attributeFilter: ['data-mode', 'data-material']});
  for (const media of [systemDark, reduced, forced, contrast]) media.addEventListener('change', paint);
  window.addEventListener('focus', paint);
  window.addEventListener('pageshow', paint);
})();
