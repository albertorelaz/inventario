/* Tema claro u oscuro, antes de pintar la página (va en el <head>, sin defer): el que se eligió en este navegador o,
   si no, el del sistema. Fuera de la página para que la Content-Security-Policy no tenga que dejar scripts en línea.
   Va también en la página de entrar (a la que lleva «Salir») y en la del primer acceso: ahí y en todas, borra las
   copias de páginas que htmx guardaba en el navegador (localStorage) antes de no dejarle guardarlas (base.html). htmx
   solo las borra cuando él guarda una entrada del historial (al filtrar una lista): sin esto se quedaban, con las
   listas enteras, también tras «Salir». */
(function () {
  'use strict';
  var tema = null;
  try { tema = localStorage.getItem('inv-tema'); } catch (e) { /* sin almacenamiento */ }
  try { localStorage.removeItem('htmx-history-cache'); } catch (e) { /* sin almacenamiento */ }
  var oscuro = tema ? tema === 'dark' : window.matchMedia('(prefers-color-scheme: dark)').matches;
  document.documentElement.setAttribute('data-bs-theme', oscuro ? 'dark' : 'light');
})();
