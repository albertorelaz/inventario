/* Diagrama de la red (conexiones/diagrama.py), sin dependencias y cargado con src (sin JavaScript en línea):
   - acercar, alejar, ajustar al ancho y tamaño real (los botones con data-inv-zoom y Ctrl+rueda sobre el dibujo): se
     cambian el ancho y el alto del svg, no su viewBox;
   - arrastrar el fondo desplaza el dibujo (el scroll del .inv-diagrama); desde un enlace no se arrastra;
   - «Buscar en el diagrama»: lleva la caja al centro, la marca un momento y le pasa el foco;
   - al pasar el ratón o el foco por una caja, se atenúa lo que no está unido a ella (los data-a y data-b);
   - al volver a leerse sola la página (htmx, cada pocos minutos), las listas abiertas, el tamaño y el desplazamiento
     de cada dibujo siguen como estaban; al cambiar un filtro, el dibujo se centra en la máquina de la que se mira.
   Vale para cualquier .inv-diagrama con data-inv-zoom. Sin JavaScript, el dibujo se ve igual, a tamaño real y con
   barras de desplazamiento (los botones y el buscador no salen). */
(function () {
  'use strict';

  var ID = 'diagrama-vivo';
  var PASO = 1.25, MAXIMO = 3, MINIMO = 0.25;
  var abiertas = null, desplazados = null, escalas = null;

  // ---------------------------------------------------------------------------------------------- el tamaño
  function svgDe(caja) { return caja.querySelector(':scope > svg'); }

  function natural(svg) {
    if (!svg.dataset.ancho) {
      svg.dataset.ancho = svg.getAttribute('width');
      svg.dataset.alto = svg.getAttribute('height');
    }
    return [parseFloat(svg.dataset.ancho) || 1, parseFloat(svg.dataset.alto) || 1];
  }

  function escalaDe(caja) { return parseFloat(caja.dataset.escala) || 1; }

  // lo que cabe a lo ancho (como mucho, el tamaño real): también es lo más que se puede alejar si es menos de MINIMO
  function alAncho(caja) {
    var svg = svgDe(caja);
    return svg ? Math.min(1, Math.max(0.01, (caja.clientWidth - 8) / natural(svg)[0])) : 1;
  }

  /* pone la escala manteniendo quieto el punto (px, py) de la caja (por defecto, su centro) */
  function escala(caja, nueva, px, py) {
    var svg = svgDe(caja);
    if (!svg) { return; }
    var medidas = natural(svg), antes = escalaDe(caja);
    nueva = Math.max(Math.min(MINIMO, alAncho(caja)), Math.min(MAXIMO, nueva));
    if (px === undefined) { px = caja.clientWidth / 2; py = caja.clientHeight / 2; }
    var x = (caja.scrollLeft + px) / antes, y = (caja.scrollTop + py) / antes;
    svg.setAttribute('width', (medidas[0] * nueva).toFixed(1));
    svg.setAttribute('height', (medidas[1] * nueva).toFixed(1));
    caja.dataset.escala = String(nueva);
    caja.scrollLeft = x * nueva - px;
    caja.scrollTop = y * nueva - py;
    var texto = document.querySelector('[data-inv-escala="' + caja.id + '"]');
    if (texto) { texto.textContent = Math.round(nueva * 100) + ' %'; }
  }

  function haz(caja, accion) {
    if (accion === 'acercar') { escala(caja, escalaDe(caja) * PASO); }
    else if (accion === 'alejar') { escala(caja, escalaDe(caja) / PASO); }
    else if (accion === 'ajustar') { escala(caja, alAncho(caja)); caja.scrollLeft = 0; }
    else if (accion === 'real') { escala(caja, 1); }
  }

  function preparadas(raiz) {
    (raiz || document).querySelectorAll('[data-inv-herramientas]').forEach(function (h) { h.hidden = false; });
    (raiz || document).querySelectorAll('.inv-diagrama[data-inv-zoom]').forEach(function (caja) {
      caja.classList.add('inv-arrastrable');
    });
  }

  document.addEventListener('click', function (ev) {
    var boton = ev.target.closest('button[data-inv-zoom]');
    if (!boton) { return; }
    var caja = document.getElementById(boton.getAttribute('aria-controls'));
    if (caja) { haz(caja, boton.dataset.invZoom); }
  });

  // Ctrl+rueda (y el gesto de pellizcar del panel táctil, que llega igual) acerca o aleja donde está el ratón
  document.addEventListener('wheel', function (ev) {
    if (!ev.ctrlKey) { return; }
    var caja = ev.target.closest && ev.target.closest('.inv-diagrama[data-inv-zoom]');
    if (!caja || !svgDe(caja)) { return; }
    ev.preventDefault();
    var fuera = caja.getBoundingClientRect();
    escala(caja, escalaDe(caja) * Math.pow(PASO, -ev.deltaY / 100), ev.clientX - fuera.left, ev.clientY - fuera.top);
  }, { passive: false });

  // con el foco en el dibujo: + acerca, - aleja, 0 tamaño real
  document.addEventListener('keydown', function (ev) {
    var caja = ev.target;
    if (!caja.matches || !caja.matches('.inv-diagrama[data-inv-zoom]') || ev.ctrlKey || ev.metaKey || ev.altKey) {
      return;
    }
    var accion = { '+': 'acercar', '=': 'acercar', '-': 'alejar', '0': 'real' }[ev.key];
    if (accion) { ev.preventDefault(); haz(caja, accion); }
  });

  // ---------------------------------------------------------------------------------------------- arrastrar
  var arrastre = null;
  document.addEventListener('pointerdown', function (ev) {
    if (ev.pointerType !== 'mouse' || ev.button !== 0) { return; }     // con el dedo, el navegador ya desplaza
    var caja = ev.target.closest('.inv-diagrama[data-inv-zoom]');
    if (!caja || ev.target.closest('a')) { return; }
    arrastre = { caja: caja, x: ev.clientX, y: ev.clientY, izquierda: caja.scrollLeft, arriba: caja.scrollTop,
                 movido: false };
    try { caja.setPointerCapture(ev.pointerId); } catch (e) { /* sin captura, se arrastra igual dentro */ }
  });
  document.addEventListener('pointermove', function (ev) {
    if (!arrastre) { return; }
    var dx = ev.clientX - arrastre.x, dy = ev.clientY - arrastre.y;
    if (!arrastre.movido && Math.abs(dx) + Math.abs(dy) < 4) { return; }
    arrastre.movido = true;
    arrastre.caja.classList.add('inv-arrastrando');
    arrastre.caja.scrollLeft = arrastre.izquierda - dx;
    arrastre.caja.scrollTop = arrastre.arriba - dy;
    ev.preventDefault();
  });
  function suelta() {
    if (!arrastre) { return; }
    arrastre.caja.classList.remove('inv-arrastrando');
    arrastre = null;
  }
  document.addEventListener('pointerup', suelta);
  document.addEventListener('pointercancel', suelta);

  // ---------------------------------------------------------------------------------------------- resaltar
  function apaga(svg) {
    svg.classList.remove('inv-resaltando');
    svg.querySelectorAll('.inv-vecino').forEach(function (el) { el.classList.remove('inv-vecino'); });
  }

  function resalta(nodo) {
    var svg = nodo.closest('svg'), clave = nodo.dataset.clave;
    if (!svg || !clave) { return; }
    apaga(svg);
    var vecinos = {};
    vecinos[clave] = true;
    svg.querySelectorAll('[data-a="' + clave + '"], [data-b="' + clave + '"]').forEach(function (el) {
      el.classList.add('inv-vecino');
      vecinos[el.dataset.a] = vecinos[el.dataset.b] = true;
    });
    svg.querySelectorAll('.inv-red-nodo[data-clave]').forEach(function (el) {
      if (vecinos[el.dataset.clave]) { el.classList.add('inv-vecino'); }
    });
    svg.classList.add('inv-resaltando');
  }

  function alEntrar(ev) {
    if (arrastre && arrastre.movido) { return; }
    var nodo = ev.target.closest && ev.target.closest('.inv-diagrama[data-inv-zoom] .inv-red-nodo');
    if (nodo) { resalta(nodo); }
  }
  function alSalir(ev) {
    var nodo = ev.target.closest && ev.target.closest('.inv-diagrama[data-inv-zoom] .inv-red-nodo');
    if (!nodo || (ev.relatedTarget && nodo.contains(ev.relatedTarget))) { return; }
    var svg = nodo.closest('svg');
    if (svg) { apaga(svg); }
  }
  document.addEventListener('mouseover', alEntrar);
  document.addEventListener('focusin', alEntrar);
  document.addEventListener('mouseout', alSalir);
  document.addEventListener('focusout', alSalir);

  // ---------------------------------------------------------------------------------------------- buscar
  function sinMayusculas(texto) { return (texto || '').trim().toLocaleLowerCase(); }

  function centra(caja, el) {
    var dentro = el.getBoundingClientRect(), fuera = caja.getBoundingClientRect();
    caja.scrollLeft += dentro.left + dentro.width / 2 - (fuera.left + fuera.width / 2);
    caja.scrollTop += dentro.top + dentro.height / 2 - (fuera.top + fuera.height / 2);
  }

  function busca(entrada) {
    var caja = document.getElementById(entrada.dataset.invBuscar);
    var lista = entrada.list, aviso = document.getElementById(entrada.getAttribute('aria-describedby'));
    var buscado = sinMayusculas(entrada.value);
    if (!caja || !lista || !buscado) { if (aviso) { aviso.textContent = ''; } return; }
    var opciones = Array.prototype.slice.call(lista.options);
    // el nombre entero; si no, el primero que empieza así; si no, el primero que lo lleva dentro
    var claves = opciones.filter(function (o) { return sinMayusculas(o.value) === buscado; });
    if (!claves.length) { claves = opciones.filter(function (o) { return sinMayusculas(o.value).indexOf(buscado) === 0; }); }
    if (!claves.length) { claves = opciones.filter(function (o) { return sinMayusculas(o.value).indexOf(buscado) >= 0; }); }
    if (!claves.length) {
      if (aviso) { aviso.textContent = 'No está en este dibujo.'; }
      return;
    }
    // con varios del mismo nombre, cada vez el siguiente
    var vuelta = entrada.dataset.vuelta === buscado ? (parseInt(entrada.dataset.indice, 10) || 0) + 1 : 0;
    var opcion = claves[vuelta % claves.length];
    entrada.dataset.vuelta = buscado;
    entrada.dataset.indice = String(vuelta);
    var el = caja.querySelector('[data-clave="' + opcion.dataset.clave + '"]');
    if (!el) { return; }
    if (aviso) {
      aviso.textContent = opcion.value + (claves.length > 1 ? ' (' + (vuelta % claves.length + 1) + ' de ' +
                                          claves.length + ')' : '');
    }
    centra(caja, el);
    el.classList.remove('inv-encontrada');
    void el.getBoundingClientRect();        // para que la marca vuelva a empezar si ya estaba
    el.classList.add('inv-encontrada');
    setTimeout(function () { el.classList.remove('inv-encontrada'); }, 2500);
    if (!el.hasAttribute('tabindex') && el.tagName.toLowerCase() !== 'a') { el.setAttribute('tabindex', '-1'); }
    el.focus({ preventScroll: true });
  }

  document.addEventListener('keydown', function (ev) {
    if (ev.key === 'Enter' && ev.target.matches && ev.target.matches('input[data-inv-buscar]')) {
      ev.preventDefault();
      busca(ev.target);
    }
  });
  // al elegir un nombre del datalist llega un input sin tecla: se busca solo si es un nombre entero
  document.addEventListener('input', function (ev) {
    var entrada = ev.target;
    if (!entrada.matches || !entrada.matches('input[data-inv-buscar]') || !entrada.list) { return; }
    var buscado = sinMayusculas(entrada.value);
    var entero = Array.prototype.some.call(entrada.list.options, function (o) { return sinMayusculas(o.value) === buscado; });
    if (entero && (!ev.inputType || ev.inputType === 'insertReplacementText')) {
      busca(entrada);
    }
  });

  // ---------------------------------------------------------------------------------------------- htmx
  function centraActual(raiz) {
    raiz.querySelectorAll('.inv-diagrama').forEach(function (caja) {
      var actual = caja.querySelector('.inv-actual');
      if (actual && caja.scrollWidth > caja.clientWidth) { centra(caja, actual); }
    });
  }

  function vivo(ev) { return ev.detail && ev.detail.target && ev.detail.target.id === ID; }
  // la vuelta de cada pocos minutos la pide el propio #diagrama-vivo; un filtro, el formulario
  function deRefresco(ev) {
    var quien = ev.detail.requestConfig && ev.detail.requestConfig.elt;
    return !!quien && quien.id === ID;
  }

  document.addEventListener('htmx:beforeSwap', function (ev) {
    if (!vivo(ev)) { return; }
    var respuesta = ev.detail.serverResponse || '';
    var dentro = document.getElementById(ID);
    // si la sesión ha caducado llega otra página: no se toca lo que hay. Tampoco si se está recorriendo con el
    // teclado (se perdería dónde está el foco): ya se leerá en la siguiente vuelta
    if (respuesta.indexOf('id="' + ID + '"') < 0 || (deRefresco(ev) && dentro && dentro.contains(document.activeElement) &&
                                                       document.activeElement !== document.body)) {
      ev.detail.shouldSwap = false;
      return;
    }
    abiertas = null;
    if (!deRefresco(ev) || !dentro) { return; }
    abiertas = [];
    desplazados = {};
    escalas = {};
    dentro.querySelectorAll('details[id]').forEach(function (d) { if (d.open) { abiertas.push(d.id); } });
    dentro.querySelectorAll('.inv-diagrama[id]').forEach(function (c) {
      desplazados[c.id] = [c.scrollLeft, c.scrollTop];
      if (c.dataset.escala) { escalas[c.id] = parseFloat(c.dataset.escala); }
    });
  });

  // las listas abiertas siguen abiertas y cada dibujo, del tamaño y desplazado donde estaba
  document.addEventListener('htmx:afterSettle', function (ev) {
    if (!vivo(ev)) { return; }
    var nuevo = document.getElementById(ID);
    if (!nuevo) { return; }
    preparadas(nuevo);
    if (abiertas === null) {            // un filtro: se centra en la máquina de la que se mira
      centraActual(nuevo);
      return;
    }
    abiertas.forEach(function (id) { var d = document.getElementById(id); if (d) { d.open = true; } });
    Object.keys(desplazados).forEach(function (id) {
      var c = document.getElementById(id);
      if (!c) { return; }
      if (escalas[id] && escalas[id] !== 1) { escala(c, escalas[id], 0, 0); }
      c.scrollLeft = desplazados[id][0];
      c.scrollTop = desplazados[id][1];
    });
    abiertas = desplazados = escalas = null;
  });

  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', function () { preparadas(); });
  } else {
    preparadas();
  }
})();
