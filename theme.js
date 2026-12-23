/* Раннее применение темы до первой отрисовки (без «вспышки» неверной темы).
   Вынесено в отдельный файл: CSP сервера разрешает только script-src 'self'. */
(function () {
  var theme = 'light';
  try {
    var saved = localStorage.getItem('ks-theme');
    if (saved === 'light' || saved === 'dark') {
      theme = saved;
    } else if (window.matchMedia && window.matchMedia('(prefers-color-scheme: dark)').matches) {
      theme = 'dark';
    }
  } catch (e) { /* localStorage недоступен — остаётся светлая тема */ }
  document.documentElement.setAttribute('data-theme', theme);
})();