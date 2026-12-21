(() => {
  const root = document.documentElement;
  const button = document.getElementById('landing-theme');
  if (!button) return;
  function update() {
    const dark = root.dataset.theme === 'dark';
    button.textContent = dark ? '☀' : '☾';
    button.setAttribute('aria-label', 'Switch to ' + (dark ? 'light' : 'dark') + ' mode');
    button.setAttribute('aria-pressed', String(dark));
  }
  let transition;
  button.addEventListener('click', () => {
    const next = root.dataset.theme === 'dark' ? 'light' : 'dark';
    const apply = () => {
      root.dataset.theme = next;
      try {
        const prefs = JSON.parse(localStorage.getItem('qr_pref') || '{}');
        prefs.theme = next;
        localStorage.setItem('qr_pref', JSON.stringify(prefs));
      } catch (_) {}
      update();
    };
    if (document.startViewTransition && !matchMedia('(prefers-reduced-motion: reduce)').matches) {
      transition?.skipTransition();
      transition = document.startViewTransition(apply);
      transition.finished.catch(() => {});
    } else {
      apply();
    }
  });
  update();
  window.addEventListener('storage', event => {
    if (event.key !== 'qr_pref') return;
    try { root.dataset.theme = JSON.parse(event.newValue || '{}').theme || 'light'; update(); } catch (_) {}
  });
})();
