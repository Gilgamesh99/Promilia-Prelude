// Run before the stylesheets so the very first frame matches the saved appearance.
(() => {
  const root = document.documentElement;
  const system = matchMedia('(prefers-color-scheme: dark)');
  const paint = () => {
    const mode = root.dataset.mode;
    const light = mode === 'light' || (mode === 'system' && !system.matches);
    const theme = light ? 'light' : 'dark';
    if (root.dataset.theme === theme) return;
    root.dataset.theme = theme;
    root.style.colorScheme = theme;
    document.querySelector('meta[name="theme-color"]').content = light ? '#f6f3ed' : '#20211f';
    window.chrome?.webview?.postMessage('appearance:' + theme);
  };
  paint();
  new MutationObserver(paint).observe(root, { attributes: true, attributeFilter: ['data-mode'] });
  system.addEventListener('change', paint);
})();
