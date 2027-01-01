// Run before the stylesheet is parsed so even a cold start uses the chosen theme.
(() => {
  const key = 'style-discovery.theme';
  const system = window.matchMedia('(prefers-color-scheme: dark)');
  const root = document.documentElement;
  let choice, button;
  try { choice = localStorage.getItem(key); } catch { /* Storage disabled. */ }

  function apply() {
    const dark = choice === 'dark' || (choice !== 'light' && system.matches);
    root.dataset.theme = dark ? 'dark' : 'light';
    if (!button) return;

    const label = dark ? '切换到浅色模式' : '切换到暗色模式';
    button.setAttribute('aria-label', label);
    button.title = label;
    const path = dark
      ? '<circle cx="12" cy="12" r="4"/><path d="M12 2v2m0 16v2M2 12h2m16 0h2M5 5l1.5 1.5m11 11L19 19M5 19l1.5-1.5m11-11L19 5"/>'
      : '<path d="M20.9 13.5a9 9 0 0 1-10.4-10.4 9 9 0 1 0 10.4 10.4Z"/>';
    button.innerHTML = `<svg class="icon" viewBox="0 0 24 24" aria-hidden="true">${path}</svg>`;
  }

  apply();
  system.addEventListener('change', apply);
  window.addEventListener('storage', event => {
    if (event.key === key || event.key === null) {
      choice = event.newValue;
      apply();
    }
  });
  document.addEventListener('DOMContentLoaded', () => {
    button = document.getElementById('themeBtn');
    apply();
    button.addEventListener('click', () => {
      choice = root.dataset.theme === 'light' ? 'dark' : 'light';
      apply();
      try { localStorage.setItem(key, choice); } catch { /* Keep the in-page choice. */ }
    });
  });
})();
