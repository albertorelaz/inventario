/* Tema claro u oscuro, antes de pintar la página (va en el <head>, sin defer): el que se eligió en este navegador o,
   si no, el del sistema. Fuera de la página para que la Content-Security-Policy no tenga que dejar scripts en línea. */
(function () {
  'use strict';
  var tema = null;
  try { tema = localStorage.getItem('inv-tema'); } catch (e) { /* sin almacenamiento */ }
  var oscuro = tema ? tema === 'dark' : window.matchMedia('(prefers-color-scheme: dark)').matches;
  document.documentElement.setAttribute('data-bs-theme', oscuro ? 'dark' : 'light');
})();
