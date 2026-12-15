export function initSafariFix() {
  // --vh фіксуємо один раз і оновлюємо лише при зміні ширини / повороті екрана.
  // Зміна самої висоти (адресний рядок iOS/Android при скролі) більше не смикає hero й блоки на var(--vh).
  let lastWidth = window.innerWidth;
  const setVh = () => {
    document.documentElement.style.setProperty('--vh', window.innerHeight + 'px');
  };
  setVh();
  window.addEventListener('resize', () => {
    if (window.innerWidth === lastWidth) return;
    lastWidth = window.innerWidth;
    setVh();
  }, { passive: true });
  window.addEventListener('orientationchange', () => {
    window.setTimeout(() => {
      lastWidth = window.innerWidth;
      setVh();
    }, 150);
  }, { passive: true });
}
