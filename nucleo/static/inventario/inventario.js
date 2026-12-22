/* Inventario: pequeños comportamientos de las páginas (sin dependencias). */
(function () {
  'use strict';

  // «Atrás» y «Adelante» entre las direcciones que pone htmx al filtrar (una lista, el diagrama): htmx no guarda
  // copias de las páginas (base.html), así que se pide la página de esa dirección como al abrirla, desde arriba y con
  // los estilos y los scripts de la caché del navegador. Se registra aquí, antes de que htmx ponga su
  // window.onpopstate (al cargar la página), y no le deja actuar: su location.reload(true) volvía a la altura de la
  // página de la que se salía (Chrome, Edge: a media tabla, sin los filtros a la vista) y Firefox, con ese true, se
  // saltaba la caché y volvía a bajar todos los estilos, los scripts y la fuente de los iconos en cada paso. Con un #
  // en la dirección, replace() solo iría a ese ancla, sin pedir la página: entonces, reload() (sin el true)
  window.addEventListener('popstate', function (ev) {
    if (!ev.state || !ev.state.htmx) { return; }
    ev.stopImmediatePropagation();
    if (location.hash) { location.reload(); } else { location.replace(location.href); }
  });

  // Al filtrar, htmx añade la dirección nueva al historial. Si es la que ya se ve («Buscar»: lo escrito filtra al
  // pararse y otra vez, igual, al salir del campo), la pone en la misma entrada en vez de añadir otra igual: si no,
  // un «Atrás» más volvía a pedir la misma página
  document.addEventListener('htmx:beforeHistoryUpdate', function (ev) {
    var cambio = ev.detail.history;
    if (cambio && cambio.type === 'push' && cambio.path === location.pathname + location.search + location.hash) {
      cambio.type = 'replace';
    }
  });

  // Tema claro / oscuro (se recuerda en este navegador)
  document.addEventListener('click', function (ev) {
    var boton = ev.target.closest('[data-inv-tema]');
    if (!boton) { return; }
    var oscuro = document.documentElement.getAttribute('data-bs-theme') !== 'dark';
    document.documentElement.setAttribute('data-bs-theme', oscuro ? 'dark' : 'light');
    try { localStorage.setItem('inv-tema', oscuro ? 'dark' : 'light'); } catch (e) { /* sin almacenamiento */ }
  });

  // Fichas: mostrar u ocultar los campos vacíos
  document.addEventListener('click', function (ev) {
    var enlace = ev.target.closest('[data-inv-vacios]');
    if (!enlace) { return; }
    ev.preventDefault();
    var caja = document.getElementById(enlace.getAttribute('data-inv-vacios'));
    if (!caja) { return; }
    var ver = caja.classList.toggle('inv-ver-vacios');
    enlace.textContent = ver ? enlace.dataset.ocultar : enlace.dataset.ver;
  });

  // Un botón de una lista que actúa sobre lo que se ve («Marcar verificados»): al filtrar, htmx cambia la dirección
  // sin repintarlo; al enviarlo, lleva los filtros de ahora
  document.addEventListener('submit', function (ev) {
    var formulario = ev.target.closest('form[data-inv-filtros-actuales]');
    if (!formulario || !formulario.elements.namedItem('filtros')) { return; }
    formulario.elements.namedItem('filtros').value = window.location.search.replace(/^\?/, '');
  });

  // Listas (nucleo/inc/lista_tarjeta.html): «Exportar» lo que se ve. Al filtrar, htmx solo repinta la tabla: al pulsar
  // el enlace se le ponen «Buscar» y los filtros de ahora (los del formulario, sin los vacíos) y los que fija la
  // pestaña de una ficha (data-inv-exportar-fijos). Sin JS vale el enlace tal cual (los filtros al pintar la página).
  // «Lo que ves» (data-inv-exportar-como="exportar") va por la lista, con el orden de ahora (?sort=)
  document.addEventListener('click', function (ev) {
    var enlace = ev.target.closest('a[data-inv-exportar]');
    var formulario = enlace && enlace.closest('form');
    if (!formulario) { return; }
    var datos = new URLSearchParams();
    new FormData(formulario).forEach(function (valor, nombre) {
      if (typeof valor === 'string' && valor.trim() !== '') { datos.append(nombre, valor); }
    });
    new URLSearchParams(enlace.getAttribute('data-inv-exportar-fijos') || '').forEach(function (valor, nombre) {
      datos.set(nombre, valor);
    });
    var como = enlace.getAttribute('data-inv-exportar-como') || 'formato';
    datos.set(como, enlace.getAttribute('data-inv-exportar'));
    var orden = new URLSearchParams(window.location.search).get('sort');
    if (como === 'exportar' && orden) { datos.set('sort', orden); }
    enlace.setAttribute('href', enlace.pathname + '?' + datos.toString());
  });

  // Listas: las casillas de «Columnas» van dentro del formulario de los filtros (en su línea), pero no son filtros:
  // lo que escriben no llega a él (si no, htmx volvería a filtrar). Su «change» lo recoge el panel (hx-trigger
  // «change consume», nucleo/inc/lista_tarjeta.html)
  document.addEventListener('input', function (ev) {
    if (ev.target.closest && ev.target.closest('[data-inv-columnas]')) { ev.stopPropagation(); }
  }, true);

  // Tablas compactas (una línea por fila): la celda que no cabe acaba en «…»; al pasar el ratón, su texto entero
  document.addEventListener('mouseover', function (ev) {
    var celda = ev.target.closest && ev.target.closest('.inv-tabla-compacta td');
    if (!celda || celda.hasAttribute('title') || celda.scrollWidth <= celda.clientWidth) { return; }
    // los trozos separados por un espacio (la MAC y su fabricante van en elementos seguidos), sin los botones
    var trozos = [];
    var recorrido = document.createTreeWalker(celda, NodeFilter.SHOW_TEXT);
    while (recorrido.nextNode()) {
      var texto = recorrido.currentNode.nodeValue.replace(/\s+/g, ' ').trim();
      if (texto && !recorrido.currentNode.parentNode.closest('button')) { trozos.push(texto); }
    }
    celda.setAttribute('title', trozos.join(' '));
  });

  // Listas: el botón «Búsqueda avanzada» dice cuántos hay puestos en su panel (al cambiarlos, htmx no lo repinta). Un
  // filtro de varias opciones cuenta una vez, con las que tenga marcadas (sus casillas se llaman como él)
  document.addEventListener('change', function (ev) {
    var panel = ev.target.closest('#inv-mas-filtros');
    var contador = panel && document.querySelector('[data-inv-filtros-activos]');
    if (!contador) { return; }
    var puestos = {};
    panel.querySelectorAll('input, select, textarea').forEach(function (campo) {
      if (!campo.name || campo.type === 'hidden' || campo.disabled) { return; }
      var puesto = campo.multiple ? campo.selectedOptions.length > 0
        : (campo.type === 'checkbox' || campo.type === 'radio') ? campo.checked
          : campo.value.trim() !== '';
      if (puesto) { puestos[campo.name] = true; }
    });
    var cuantos = Object.keys(puestos).length;
    contador.textContent = cuantos;
    contador.hidden = !cuantos;
  });

  // Listas: los filtros en los que se marcan varias opciones (nucleo.filtros.DesplegableVarios). Su botón dice lo
  // marcado: nada («Todos»), la opción o la primera «y 2 más» (lo mismo que nucleo.filtros.resumen al pintarlo)
  function resumenVarios(caja) {
    var boton = caja.querySelector('[data-inv-vacio]'), texto = caja.querySelector('.inv-varios-texto');
    if (!boton || !texto) { return; }
    var marcadas = [];
    caja.querySelectorAll('.inv-varios-opcion input').forEach(function (c) {
      if (c.checked) { marcadas.push(c.parentNode.textContent.trim()); }
    });
    texto.textContent = !marcadas.length ? boton.getAttribute('data-inv-vacio')
      : marcadas.length === 1 ? marcadas[0] : marcadas[0] + ' y ' + (marcadas.length - 1) + ' más';
  }

  // lo elegido en un campo de un formulario: lo de sus casillas marcadas o lo de su desplegable
  function elegidosEn(formulario, nombre) {
    var elegidos = [];
    Array.prototype.forEach.call(formulario.elements, function (c) {
      if (c.name !== nombre || c.disabled) { return; }
      if (c.type === 'checkbox' || c.type === 'radio') {
        if (c.checked) { elegidos.push(c.value); }
      } else if (c.tagName === 'SELECT') {
        Array.prototype.forEach.call(c.selectedOptions, function (o) { if (o.value) { elegidos.push(o.value); } });
      } else if (c.value) {
        elegidos.push(c.value);
      }
    });
    return elegidos;
  }

  // Sus opciones que dependen de otro filtro (data-inv-depende: los modelos y los sistemas de los fabricantes
  // marcados): las que van con alguno de los marcados en él (data-de) o, sin ninguno, todas (data-inv-depende-todas).
  // Al abrir la página se queda marcada la que no va (es lo que filtra la tabla); al cambiar el otro, se desmarca
  function variosQueDependen(formulario, alCambiar) {
    formulario.querySelectorAll('[data-inv-varios][data-inv-depende]').forEach(function (caja) {
      var delOtro = elegidosEn(formulario, caja.getAttribute('data-inv-depende'));
      var todas = caja.hasAttribute('data-inv-depende-todas');
      var desmarcada = false;
      caja.querySelectorAll('input[data-de]').forEach(function (c) {
        var de = c.getAttribute('data-de').split(' ');
        var vale = (todas && !delOtro.length) || delOtro.some(function (v) { return de.indexOf(v) !== -1; });
        if (!vale && c.checked) {
          if (alCambiar || !todas) { c.checked = false; desmarcada = true; } else { vale = true; }
        }
        c.closest('.inv-varios-opcion').hidden = !vale;
        c.disabled = !vale;
      });
      if (desmarcada) { resumenVarios(caja); }
    });
  }

  // Al marcar una casilla: lo que dice su botón y, si de él dependen las opciones de otro, esas (antes de que htmx
  // pida la tabla: en la fase de captura, que llega antes que al formulario)
  document.addEventListener('change', function (ev) {
    var campo = ev.target, formulario = campo.form;
    var caja = campo.closest && campo.closest('[data-inv-varios]');
    if (caja) { resumenVarios(caja); }
    if (formulario && campo.name &&
        formulario.querySelector('[data-inv-varios][data-inv-depende="' + campo.name.replace(/"/g, '') + '"]')) {
      variosQueDependen(formulario, true);
    }
  }, true);

  // La caja para buscar entre sus opciones: no es un filtro (ni filtra ni llega a htmx). Enseña las que llevan lo
  // escrito, sin mirar tildes ni mayúsculas, y al cerrar el desplegable se vacía
  function sinTildes(texto) {
    return texto.normalize('NFD').replace(/[\u0300-\u036f]/g, '').toLowerCase();
  }

  function buscaEnVarios(entrada) {
    var buscado = sinTildes(entrada.value.trim());
    entrada.closest('[data-inv-varios]').querySelectorAll('.inv-varios-opcion').forEach(function (o) {
      o.classList.toggle('inv-varios-fuera', buscado !== '' && sinTildes(o.textContent).indexOf(buscado) === -1);
    });
  }

  ['input', 'change'].forEach(function (tipo) {
    document.addEventListener(tipo, function (ev) {
      if (!ev.target.matches || !ev.target.matches('[data-inv-varios-buscar]')) { return; }
      ev.stopPropagation();
      if (tipo === 'input') { buscaEnVarios(ev.target); }
    }, true);
  });
  document.addEventListener('keydown', function (ev) {
    if (ev.key === 'Enter' && ev.target.matches && ev.target.matches('[data-inv-varios-buscar]')) { ev.preventDefault(); }
  });
  document.addEventListener('hidden.bs.dropdown', function (ev) {
    var caja = ev.target.closest && ev.target.closest('[data-inv-varios]');
    var entrada = caja && caja.querySelector('[data-inv-varios-buscar]');
    if (entrada && entrada.value) { entrada.value = ''; buscaEnVarios(entrada); }
  });

  function filtrosDeVarios() {
    document.querySelectorAll('form').forEach(function (formulario) {
      if (formulario.querySelector('[data-inv-varios][data-inv-depende]')) { variosQueDependen(formulario, false); }
    });
  }

  // Listas: un filtro que no vale (el de un enlace a algo que ya se borró) sale en rojo al abrir la página, y encima
  // de la tabla («Modelo: 74 (no existe)»). Al filtrar, el formulario manda lo que se ve (su desplegable, «Todos») y
  // htmx no lo repinta: se le quita el rojo. Lo que siga sin valer lo dice la tabla nueva
  document.addEventListener('htmx:beforeRequest', function (ev) {
    var formulario = ev.detail.elt;
    if (!formulario.matches || !formulario.matches('form.inv-lista-filtros')) { return; }
    formulario.querySelectorAll('.is-invalid').forEach(function (campo) { campo.classList.remove('is-invalid'); });
  });

  // Los bloques que dependen del tipo elegido (data-inv-tipo: "Equipo físico" / "Máquina virtual" de una máquina, los de
  // SNMP o la API de un perfil de acceso), en cada formulario: el de la página y el de la ventana de crear al vuelo,
  // cuyos campos llevan delante «ventana-» (data-inv-prefijo). Un bloque de varios tipos los lleva separados por
  // espacios (el certificado HTTPS, en todos los perfiles de una API)
  function bloquesPorTipo(formulario) {
    var bloques = formulario.querySelectorAll('[data-inv-tipo]');
    var tipo = formulario.elements.namedItem((formulario.getAttribute('data-inv-prefijo') || '') + 'tipo');
    if (!bloques.length || !tipo || !tipo.addEventListener) { return; }
    var aplica = function () {
      bloques.forEach(function (b) {
        b.hidden = b.getAttribute('data-inv-tipo').split(' ').indexOf(tipo.value) === -1;
      });
    };
    tipo.addEventListener('change', aplica);
    aplica();
  }

  // Desplegables que dependen de otro (nucleo.filtros.SelectQueDepende): solo las opciones que van con lo elegido en
  // él (data-de: uno o varios valores, separados por espacios). En un formulario (los puertos de un enlace, los de su
  // equipo), con el otro vacío, ninguna; en los filtros de una lista (data-inv-depende-todas: los modelos y los
  // sistemas del fabricante elegido), todas, y al abrir la página se queda la elegida aunque no vaya con el otro (es
  // lo que filtra la tabla). Al cambiar el otro, la elegida que ya no va se quita antes de que htmx pida la tabla
  // (este «change» es del propio campo: llega antes que al formulario)
  function opcionesQueDependen() {
    document.querySelectorAll('select[data-inv-depende]').forEach(function (hijo) {
      var padre = hijo.form && hijo.form.elements.namedItem(hijo.getAttribute('data-inv-depende'));
      if (!padre) { return; }
      var todas = hijo.hasAttribute('data-inv-depende-todas');
      var aplica = function (alCambiar) {
        hijo.querySelectorAll('option[data-de]').forEach(function (o) {
          var vale = (todas && padre.value === '') ||
            o.getAttribute('data-de').split(' ').indexOf(padre.value) !== -1;
          if (!vale && o.selected) {
            if (alCambiar || !todas) { hijo.value = ''; } else { vale = true; }
          }
          o.hidden = !vale;
          o.disabled = !vale;
        });
      };
      padre.addEventListener('change', function () { aplica(true); });
      aplica(false);
    });
  }

  // Mapa de ocupación: al pasar por la leyenda se resaltan sus casillas
  function leyendaDelMapa() {
    document.querySelectorAll('.inv-mapa').forEach(function (mapa) {
      mapa.querySelectorAll('.inv-ley[data-e]').forEach(function (ley) {
        ley.addEventListener('mouseenter', function () {
          var estado = ley.dataset.e;
          mapa.querySelectorAll('.inv-c').forEach(function (c) { c.classList.toggle('inv-sel', c.dataset.e === estado); });
          mapa.classList.add('inv-filtrando');
        });
        ley.addEventListener('mouseleave', function () { mapa.classList.remove('inv-filtrando'); });
      });
    });
  }

  // Ir a una tarjeta enlazada con # (p. ej. #libres) y marcarla un momento
  function resaltaAncla() {
    if (!location.hash) { return; }
    var destino = document.getElementById(location.hash.slice(1));
    if (destino && destino.classList.contains('card')) {
      destino.style.boxShadow = '0 0 0 2px var(--tblr-primary)';
      setTimeout(function () { destino.style.boxShadow = ''; }, 2500);
    }
  }

  // Ayuda de la página (nucleo/inc/ayuda.html): el panel de la derecha que explica la página (qué es cada color,
  // cada aviso...). Se recuerda en este navegador si se dejó abierto, por tipo de página (data-inv-ayuda); cerrado
  // si no se sabe. Al abrirlo con el botón, el foco pasa al panel; al cerrarlo, vuelve al botón. Esc lo cierra
  // aunque el foco esté en la página (el panel no la bloquea). En una pantalla ancha, la página le deja sitio.
  // el Offcanvas de Bootstrap: el JS de Tabler lo deja en window.tabler (no en window.bootstrap)
  function panelDeBootstrap(panel) {
    var Panel = (window.tabler && window.tabler.Offcanvas) || (window.bootstrap && window.bootstrap.Offcanvas);
    return Panel ? Panel.getOrCreateInstance(panel) : null;
  }

  function ayuda() {
    document.querySelectorAll('.offcanvas[data-inv-ayuda]').forEach(function (panel) {
      var clave = 'inv-ayuda-' + panel.dataset.invAyuda;
      var boton = document.querySelector('[aria-controls="' + panel.id + '"]');
      var recordado = false;
      var guarda = function (valor) {
        try { localStorage.setItem(clave, valor); } catch (e) { /* sin almacenamiento */ }
      };
      panel.addEventListener('show.bs.offcanvas', function () {
        document.body.classList.add('inv-con-ayuda');
        if (boton) { boton.setAttribute('aria-expanded', 'true'); }
      });
      panel.addEventListener('shown.bs.offcanvas', function () {
        if (!recordado) { panel.focus(); }
        recordado = false;
        guarda('abierta');
      });
      panel.addEventListener('hide.bs.offcanvas', function () {
        document.body.classList.remove('inv-con-ayuda');
        if (boton) { boton.setAttribute('aria-expanded', 'false'); }
      });
      panel.addEventListener('hidden.bs.offcanvas', function () {
        guarda('cerrada');
        if (boton && (panel.contains(document.activeElement) || document.activeElement === document.body)) { boton.focus(); }
      });
      var abierta = false;
      try { abierta = localStorage.getItem(clave) === 'abierta'; } catch (e) { /* sin almacenamiento */ }
      var instancia = abierta && panelDeBootstrap(panel);
      if (instancia) {
        recordado = true;           // se abre solo: el foco se queda donde está
        instancia.show();
      }
    });
  }

  document.addEventListener('keydown', function (ev) {
    if (ev.key !== 'Escape') { return; }
    // con la ventana de crear al vuelo abierta, Esc es suyo: Bootstrap la cierra y el panel se queda
    if (document.body.classList.contains('modal-open')) { return; }
    var abierta = document.querySelector('.offcanvas.show[data-inv-ayuda]');
    // dentro del panel ya lo cierra Bootstrap; un desplegable abierto de la página (los del menú lateral están siempre
    // «abiertos») se cierra antes que el panel
    if (abierta && !abierta.contains(ev.target) && !document.querySelector('.page-wrapper .dropdown-menu.show')) {
      var instancia = panelDeBootstrap(abierta);
      if (instancia) { instancia.hide(); }
    }
  });

  // Listas plegables del menú lateral (los segmentos): se recuerda en este navegador si se plegaron, salvo que la
  // página sea una de las suyas (entonces se ven siempre). Va antes de pintar la página para que no parpadee.
  function recuerdaMenu() {
    document.querySelectorAll('.inv-lateral .collapse[data-recordar]').forEach(function (lista) {
      var clave = 'inv-menu-' + lista.dataset.recordar;
      var boton = document.querySelector('[data-bs-target="#' + lista.id + '"]');
      try {
        if (!lista.dataset.actual && localStorage.getItem(clave) === 'plegada') {
          lista.classList.remove('show');
          if (boton) { boton.setAttribute('aria-expanded', 'false'); boton.classList.add('collapsed'); }
        }
      } catch (e) { /* sin almacenamiento */ }
      lista.addEventListener('shown.bs.collapse', function () {
        try { localStorage.setItem(clave, 'desplegada'); } catch (e) { /* sin almacenamiento */ }
      });
      lista.addEventListener('hidden.bs.collapse', function () {
        try { localStorage.setItem(clave, 'plegada'); } catch (e) { /* sin almacenamiento */ }
      });
    });
  }
  recuerdaMenu();

  // Diagramas que no caben (en el móvil): se abren desplazados hasta la caja de la ficha en la que se está
  function centraDiagramas() {
    document.querySelectorAll('.inv-diagrama').forEach(function (caja) {
      var actual = caja.querySelector('.inv-actual');
      if (!actual || caja.scrollWidth <= caja.clientWidth) { return; }
      var dentro = actual.getBoundingClientRect(), fuera = caja.getBoundingClientRect();
      caja.scrollLeft += dentro.left + dentro.width / 2 - (fuera.left + fuera.width / 2);
    });
  }

  // Confirmar antes de enviar un formulario (data-inv-confirma="¿...?") y enviar el suyo al cambiar un desplegable
  // (data-inv-envia). En atributos de datos y no en onsubmit/onchange: la Content-Security-Policy no deja ejecutar
  // código escrito en la página (nucleo/cabeceras.py). El texto sale escapado de la plantilla y se lee como texto.
  document.addEventListener('submit', function (ev) {
    var formulario = ev.target.closest('[data-inv-confirma]');
    if (formulario && !window.confirm(formulario.getAttribute('data-inv-confirma'))) {
      ev.preventDefault();
      ev.stopPropagation();
    }
  }, true);
  document.addEventListener('change', function (ev) {
    var campo = ev.target.closest('[data-inv-envia]');
    if (campo && campo.form) { campo.form.submit(); }
  });

  // Copiar un dato (data-inv-copiar="<valor>", nucleo/ficha.py boton_copiar): al portapapeles, y «Copiado» un momento
  // en el propio botón (lo leen también los lectores de pantalla). La aplicación va por HTTPS, donde el navegador deja
  // usar navigator.clipboard; si no lo deja, se copia como siempre (un texto seleccionado y «copiar»).
  function copiaComoAntes(texto) {
    var caja = document.createElement('textarea');
    caja.value = texto;
    caja.setAttribute('readonly', '');
    caja.style.position = 'fixed';
    caja.style.opacity = '0';
    document.body.appendChild(caja);
    caja.select();
    var hecho = false;
    try { hecho = document.execCommand('copy'); } catch (e) { hecho = false; }
    document.body.removeChild(caja);
    return hecho ? Promise.resolve() : Promise.reject(new Error('sin portapapeles'));
  }

  document.addEventListener('click', function (ev) {
    var boton = ev.target.closest('[data-inv-copiar]');
    if (!boton) { return; }
    ev.preventDefault();
    ev.stopPropagation();
    var texto = boton.getAttribute('data-inv-copiar');
    var copia = navigator.clipboard && window.isSecureContext ? navigator.clipboard.writeText(texto) : copiaComoAntes(texto);
    copia.catch(function () { return copiaComoAntes(texto); }).then(function () {
      var aviso = boton.querySelector('.inv-aviso-copiado');
      if (!aviso) {
        aviso = document.createElement('span');
        aviso.className = 'inv-aviso-copiado';
        aviso.setAttribute('role', 'status');
        boton.appendChild(aviso);
      }
      aviso.textContent = 'Copiado';
      boton.classList.add('inv-copiado');
      clearTimeout(boton.invEspera);
      boton.invEspera = setTimeout(function () {
        boton.classList.remove('inv-copiado');
        aviso.textContent = '';
      }, 1500);
    }, function () { /* sin portapapeles: el texto se sigue pudiendo seleccionar */ });
  });

  // Los datos que son un enlace (la sede, la IP principal, un acceso web...) se pueden seleccionar arrastrando el
  // ratón, como el resto del texto: sin esto, arrastrar sobre un enlace lo arrastra a él y no selecciona nada. Al
  // soltar el ratón tras seleccionar, el enlace no se abre (un clic sin arrastrar, sí)
  var ENLACES_SELECCIONABLES = '.datagrid-content a, .inv-copiable a, .inv-seleccionable a';

  function enlacesSeleccionables(raiz) {
    (raiz || document).querySelectorAll(ENLACES_SELECCIONABLES).forEach(function (a) { a.setAttribute('draggable', 'false'); });
  }
  document.addEventListener('htmx:load', function (ev) { enlacesSeleccionables(ev.target); });

  document.addEventListener('click', function (ev) {
    var enlace = ev.target.closest(ENLACES_SELECCIONABLES);
    var seleccion = window.getSelection();
    if (enlace && seleccion && !seleccion.isCollapsed && enlace.contains(seleccion.anchorNode)) { ev.preventDefault(); }
  });

  // El buscador de iconos (nucleo/selector_icono.py, nucleo/templates/nucleo/inc/selector_icono.html): por
  // delegación, así vale también para un formulario que llegue después por htmx
  var ICONOS_MAXIMO = 60, nombresIconos = null;

  // los iconos que carga la página: las reglas .ti-<nombre>::before de la hoja de estilos de Tabler Icons
  function iconos() {
    if (nombresIconos) { return nombresIconos; }
    var vistos = {};
    nombresIconos = [];
    Array.prototype.forEach.call(document.styleSheets, function (hoja) {
      var reglas;
      try { reglas = hoja.cssRules; } catch (e) { return; }
      Array.prototype.forEach.call(reglas || [], function (regla) {
        var m = /^\.ti-([a-z0-9-]+)::?before$/.exec(regla.selectorText || '');
        if (m && !vistos[m[1]]) { vistos[m[1]] = true; nombresIconos.push(m[1]); }
      });
    });
    return nombresIconos;
  }

  function limpioIcono(texto) {
    return (texto || '').trim().toLowerCase().replace(/^ti-/, '');
  }

  function muestraIcono(caja) {
    var entrada = caja.querySelector('input'), vista = caja.querySelector('[data-inv-icono-vista]');
    if (!entrada || !vista) { return; }
    var nombre = limpioIcono(entrada.value);
    vista.className = 'ti ' + (nombre && iconos().indexOf(nombre) >= 0 ? 'ti-' + nombre : 'ti-question-mark');
  }

  function buscaIcono(caja) {
    var entrada = caja.querySelector('input'), lista = caja.querySelector('[data-inv-icono-resultados]');
    if (!entrada || !lista) { return; }
    var buscado = limpioIcono(entrada.value);
    lista.textContent = '';
    if (buscado.length < 2) { lista.hidden = true; return; }
    var empiezan = [], contienen = [];
    iconos().forEach(function (n) {
      if (n.indexOf(buscado) === 0) { empiezan.push(n); } else if (n.indexOf(buscado) > 0) { contienen.push(n); }
    });
    var encontrados = empiezan.concat(contienen);
    encontrados.slice(0, ICONOS_MAXIMO).forEach(function (n) {
      var boton = document.createElement('button');
      boton.type = 'button';
      boton.className = 'btn btn-icon btn-ghost-secondary';
      boton.title = 'ti-' + n;
      boton.setAttribute('aria-label', 'ti-' + n);
      boton.dataset.icono = n;
      var icono = document.createElement('i');
      icono.className = 'ti ti-' + n;
      icono.setAttribute('aria-hidden', 'true');
      boton.appendChild(icono);
      lista.appendChild(boton);
    });
    var nota = document.createElement('span');
    nota.className = 'small text-secondary align-self-center px-2';
    nota.textContent = !encontrados.length ? 'Ningún icono se llama así (los nombres van en inglés).'
      : encontrados.length > ICONOS_MAXIMO ? 'Y ' + (encontrados.length - ICONOS_MAXIMO) + ' más: escribe más para afinar.' : '';
    if (nota.textContent) { lista.appendChild(nota); }
    lista.hidden = false;
  }

  document.addEventListener('input', function (ev) {
    var caja = ev.target.closest('[data-inv-iconos]');
    if (caja && ev.target === caja.querySelector('input')) { muestraIcono(caja); buscaIcono(caja); }
  });
  // con su lista abierta, Esc solo la cierra: en la fase de captura, antes de que llegue a la ventana de crear al vuelo
  // (que se cerraría con él)
  document.addEventListener('keydown', function (ev) {
    if (ev.key !== 'Escape' || !ev.target.closest) { return; }
    var caja = ev.target.closest('[data-inv-iconos]');
    var lista = caja && caja.querySelector('[data-inv-icono-resultados]');
    if (lista && !lista.hidden) {
      lista.hidden = true;
      ev.stopPropagation();
    }
  }, true);
  document.addEventListener('click', function (ev) {
    var boton = ev.target.closest('[data-inv-iconos] [data-icono]');
    if (!boton) { return; }
    var caja = boton.closest('[data-inv-iconos]'), entrada = caja.querySelector('input');
    entrada.value = 'ti-' + boton.dataset.icono;
    caja.querySelector('[data-inv-icono-resultados]').hidden = true;
    muestraIcono(caja);
    entrada.focus();
  });

  function preparaIconos(raiz) {
    (raiz || document).querySelectorAll('[data-inv-iconos]').forEach(muestraIcono);
  }
  document.addEventListener('htmx:load', function (ev) { preparaIconos(ev.target); });

  // Crear al vuelo (nucleo/crear.py): el botón «+» de un desplegable trae el alta de lo que se elige en él
  // (nucleo/ventana.html, por htmx) a la ventana de base.html y la abre, sin salir de la página. Al guardar, la vista
  // responde sin página y dice qué ha creado (el evento inv-creado, de su cabecera HX-Trigger): se añade al
  // desplegable y se elige (en uno de varios, se suma a lo elegido), se dice debajo y la ventana se cierra. Con
  // errores, htmx pone otra vez el formulario, con ellos. Al cerrarla, con algo creado o sin nada, el foco vuelve al
  // desplegable. Lo que llega del servidor se pone como texto (textContent): solo htmx pinta HTML, el del formulario
  var crear = null;           // la ventana abierta: el «+» que la abrió y si ya se ha guardado

  // la Modal de Bootstrap: el JS de Tabler la deja en window.tabler (como el Offcanvas de la ayuda)
  function ventanaDeBootstrap(ventana) {
    var Ventana = (window.tabler && window.tabler.Modal) || (window.bootstrap && window.bootstrap.Modal);
    return Ventana && ventana ? Ventana.getOrCreateInstance(ventana) : null;
  }

  // el desplegable de un «+» (htmx puede haberlo cambiado por otro igual: se busca cada vez)
  function desplegableDe(boton) {
    var caja = boton.closest('[data-inv-con-crear]');
    return caja ? caja.querySelector('select') : null;
  }

  function enLaVentana(elemento) {
    var ventana = document.getElementById('inv-ventana');
    return !!(ventana && elemento && ventana.contains(elemento));
  }

  // el foco en la ventana: el primer campo con error o, si no hay, el primero que se ve
  function primerCampo(formulario) {
    var campos = Array.prototype.filter.call(formulario.querySelectorAll('input, select, textarea'), function (c) {
      return c.type !== 'hidden' && !c.disabled && c.getClientRects().length > 0;
    });
    var campo = campos.filter(function (c) { return c.classList.contains('is-invalid'); })[0] || campos[0];
    if (campo) { campo.focus(); }
  }

  // cómo se llama un campo de la página: el texto de su etiqueta
  function etiquetaDe(campo) {
    var etiqueta = campo.labels && campo.labels[0];
    return etiqueta ? etiqueta.textContent.trim() : campo.name;
  }

  // los campos de la página que el «+» pasó a la ventana (data-inv-crear-con: «maquina=equipo_a»), con lo que se eligió
  // en ella para lo nuevo. choca: la página tiene otro (un puerto de otro equipo) o no puede tener ese
  function conLaPagina(boton, formulario) {
    var prefijo = formulario.getAttribute('data-inv-prefijo') || '', pares = [];
    new URLSearchParams(boton.getAttribute('data-inv-crear-con') || '').forEach(function (nombre, param) {
      var campo = boton.form && boton.form.elements.namedItem(nombre);
      var enLaVentana = formulario.elements.namedItem(prefijo + param);
      if (!campo || !campo.tagName || !enLaVentana) { return; }
      var valor = enLaVentana.value || '';
      var cabe = campo.tagName !== 'SELECT' || Array.prototype.some.call(campo.options, function (o) {
        return o.value === valor && !o.disabled;
      });
      pares.push({ nombre: nombre, campo: campo, valor: valor,
                   choca: valor !== campo.value && (campo.value !== '' || !cabe) });
    });
    return pares;
  }

  // de qué es lo nuevo en un desplegable que depende de otro campo (data-inv-depende: los puertos de un enlace, los de
  // su equipo): lo elegido para ello en la ventana o, si el «+» no se lo pasó, lo de la página
  function deDelNuevo(desplegable, pares) {
    var otro = desplegable.getAttribute('data-inv-depende');
    if (!otro) { return ''; }
    var par = pares.filter(function (p) { return p.nombre === otro; })[0];
    var enLaPagina = desplegable.form && desplegable.form.elements.namedItem(otro);
    return (par && par.valor) || (enLaPagina && enLaPagina.value) || '';
  }

  // la opción de lo nuevo en un desplegable (la que ya tenga o una al final), con el texto con el que enseña las suyas
  // (el corto, sin la sede delante, si lo dice: data-inv-corto) y, si depende de otro campo, de qué es (data-de)
  function opcionNueva(desplegable, datos, de) {
    var id = String(datos.id);
    var opcion = Array.prototype.filter.call(desplegable.options, function (o) { return o.value === id; })[0];
    if (!opcion) {
      opcion = document.createElement('option');
      opcion.value = id;
      opcion.textContent = String(desplegable.hasAttribute('data-inv-corto') && datos.corto ? datos.corto :
                                  datos.texto);
      if (de) { opcion.setAttribute('data-de', de); }
      desplegable.appendChild(opcion);
    }
    return opcion;
  }

  // elegida (en uno de varios, sin quitar las otras), y su «change» como si se hubiera elegido a mano: lo que
  // depende de él se pone al día (el «Dentro de» de una ubicación, los puertos de un equipo)
  function eligeNuevo(desplegable, opcion) {
    opcion.hidden = false;
    opcion.disabled = false;
    opcion.selected = true;
    desplegable.classList.remove('is-invalid');
    desplegable.dispatchEvent(new Event('change', { bubbles: true }));
  }

  // sin elegir: en otro desplegable de la página que crea lo mismo, o en el suyo si no va con lo elegido en la página.
  // En uno que depende de otro campo (data-inv-depende) se ve solo con lo suyo elegido en él; en uno que htmx vuelve a
  // llenar al cambiar otro campo (el «Dentro de» de una ubicación, con las de su sede), no se pone: ya lo traerá él
  function anadeSinElegir(desplegable, datos, de) {
    var pagina = desplegable.form;
    if (!pagina || pagina.querySelector('[hx-target="#' + CSS.escape(desplegable.id) + '"]')) { return; }
    var opcion = opcionNueva(desplegable, datos, de);
    var otro = desplegable.getAttribute('data-inv-depende');
    var padre = otro && pagina.elements.namedItem(otro);
    if (padre && !opcion.selected) {
      var vale = (opcion.getAttribute('data-de') || '').split(' ').indexOf(padre.value) !== -1;
      opcion.hidden = !vale;
      opcion.disabled = !vale;
    }
  }

  // el alta que abre un «+», sin para qué desplegable es (?para=)
  function altaDe(boton) {
    var url = new URL(boton.getAttribute('data-inv-crear'), window.location.href);
    url.searchParams.delete('para');
    return url.pathname + url.search;
  }

  // los otros «+» del formulario de la página que abren la misma alta con lo mismo (Responsable y Responsable funcional
  // de una aplicación, Equipo A y Equipo B de un enlace): lo nuevo también va en sus desplegables, sin elegir
  function hermanos(boton) {
    var alta = altaDe(boton), con = boton.getAttribute('data-inv-crear-con') || '';
    return Array.prototype.filter.call(boton.form ? boton.form.querySelectorAll('[data-inv-crear]') : [], function (b) {
      return b !== boton && altaDe(b) === alta && (b.getAttribute('data-inv-crear-con') || '') === con;
    });
  }

  // la respuesta a un alta pedida para la ventana por un «+» que ya no es el suyo: con el servidor lento, dos «+»
  // seguidos piden dos, y solo vale la del último (con la otra, lo creado iría al desplegable de otro campo)
  function deOtroBoton(detalle) {
    var destino = detalle && detalle.target;
    return !!(destino && destino.id === 'inv-ventana-dialogo') &&
      !(crear && detalle.requestConfig && detalle.requestConfig.elt === crear.boton);
  }

  // lo que la página diría al guardar («Se ha guardado «...».» y los avisos), debajo del desplegable, en vez del error
  // que tuviera (el de un formulario enviado sin él)
  function avisaJunto(caja, avisos) {
    var campo = caja && caja.parentNode;
    if (!campo) { return; }
    Array.prototype.slice.call(campo.children).forEach(function (hijo) {
      if (hijo.hasAttribute('data-inv-creado') || hijo.classList.contains('invalid-feedback')) { campo.removeChild(hijo); }
    });
    if (!avisos.length) { return; }
    var nota = document.createElement('div');
    nota.className = 'form-hint';
    nota.setAttribute('role', 'status');
    nota.setAttribute('data-inv-creado', '');
    avisos.forEach(function (aviso) {
      var linea = document.createElement('div');
      linea.className = aviso.nivel === 'warning' ? 'text-warning' : 'text-success';
      linea.textContent = aviso.texto;
      nota.appendChild(linea);
    });
    campo.insertBefore(nota, caja.nextSibling);
  }

  // un fallo al abrir o al guardar: se dice arriba en la ventana (se abre, si aún no lo estaba); el desplegable, igual
  function errorEnLaVentana(texto) {
    var ventana = document.getElementById('inv-ventana'), dialogo = document.getElementById('inv-ventana-dialogo');
    if (!ventana || !dialogo) { return; }
    var cuerpo = dialogo.querySelector('.modal-body');
    if (!cuerpo) {
      var contenido = document.createElement('div'), cabecera = document.createElement('div');
      var titulo = document.createElement('h2'), cerrar = document.createElement('button');
      contenido.className = 'modal-content';
      cabecera.className = 'modal-header';
      titulo.className = 'modal-title';
      titulo.id = 'inv-ventana-titulo';
      titulo.textContent = 'No se ha podido abrir';
      cerrar.type = 'button';
      cerrar.className = 'btn-close';
      cerrar.setAttribute('data-bs-dismiss', 'modal');
      cerrar.setAttribute('aria-label', 'Cerrar');
      cuerpo = document.createElement('div');
      cuerpo.className = 'modal-body';
      cabecera.appendChild(titulo);
      cabecera.appendChild(cerrar);
      contenido.appendChild(cabecera);
      contenido.appendChild(cuerpo);
      dialogo.textContent = '';
      dialogo.appendChild(contenido);
    }
    var aviso = cuerpo.querySelector('[data-inv-ventana-error]');
    if (!aviso) {
      aviso = document.createElement('div');
      aviso.className = 'alert alert-danger';
      aviso.setAttribute('role', 'alert');
      aviso.setAttribute('data-inv-ventana-error', '');
      cuerpo.insertBefore(aviso, cuerpo.firstChild);
    }
    aviso.textContent = texto;
    var instancia = ventanaDeBootstrap(ventana);
    if (instancia && !ventana.classList.contains('show')) { instancia.show(); }
  }

  // el «+»: pide el alta, con lo que toma de otros campos del formulario (data-inv-crear-con: «sede=sede»), si están
  // puestos
  document.addEventListener('click', function (ev) {
    var boton = ev.target.closest('[data-inv-crear]');
    if (!boton || !window.htmx) { return; }
    ev.preventDefault();
    var url = new URL(boton.getAttribute('data-inv-crear'), window.location.href);
    new URLSearchParams(boton.getAttribute('data-inv-crear-con') || '').forEach(function (campo, param) {
      var otro = boton.form && boton.form.elements.namedItem(campo);
      if (otro && otro.value) { url.searchParams.set(param, otro.value); }
    });
    crear = { boton: boton, guardado: false };
    window.htmx.ajax('GET', url.pathname + url.search,
                     { source: boton, target: '#inv-ventana-dialogo', swap: 'innerHTML' })
      .catch(function () { /* ya lo dice la ventana (htmx:sendError) */ });
  });

  // llega el formulario: a la ventana (si no estaba abierta, se abre), con el ancho que pide y el foco en su sitio
  document.addEventListener('htmx:load', function (ev) {
    var formulario = ev.target;
    if (!formulario.matches || !formulario.matches('[data-inv-ventana-formulario]')) { return; }
    var ventana = document.getElementById('inv-ventana'), dialogo = document.getElementById('inv-ventana-dialogo');
    if (!ventana || !dialogo) { return; }
    var ancho = !!formulario.querySelector('.inv-bloques-varios');
    dialogo.classList.toggle('modal-xl', ancho);
    dialogo.classList.toggle('modal-lg', !ancho);
    bloquesPorTipo(formulario);
    if (ventana.classList.contains('show')) {
      primerCampo(formulario);
    } else {
      var instancia = ventanaDeBootstrap(ventana);
      if (instancia) { instancia.show(); }
    }
  });

  document.addEventListener('shown.bs.modal', function (ev) {
    if (ev.target.id !== 'inv-ventana') { return; }
    var formulario = ev.target.querySelector('[data-inv-ventana-formulario]');
    var cerrar = ev.target.querySelector('.btn-close');
    if (formulario) { primerCampo(formulario); } else if (cerrar) { cerrar.focus(); }
  });

  // mientras se guarda no se cierra (lo creado se quedaría sin elegir); al haberse guardado, sí
  document.addEventListener('hide.bs.modal', function (ev) {
    if (ev.target.id !== 'inv-ventana') { return; }
    var formulario = ev.target.querySelector('[data-inv-ventana-formulario]');
    if (formulario && formulario.classList.contains('htmx-request') && !(crear && crear.guardado)) {
      ev.preventDefault();
    }
  });

  // cerrada: se vacía y el foco vuelve al desplegable (o a su «+»)
  document.addEventListener('hidden.bs.modal', function (ev) {
    if (ev.target.id !== 'inv-ventana') { return; }
    var dialogo = document.getElementById('inv-ventana-dialogo');
    dialogo.textContent = '';
    dialogo.classList.remove('modal-lg', 'modal-xl');
    var vuelta = crear && (desplegableDe(crear.boton) || crear.boton);
    crear = null;
    if (vuelta && document.body.contains(vuelta)) { vuelta.focus(); }
  });

  // guardado (nucleo/crear.py creado): lo nuevo, elegido en su desplegable y, sin elegir, en los otros de la página que
  // crean lo mismo; lo que se dice, debajo; y se cierra. Si en la ventana se eligió para lo nuevo algo distinto de lo
  // que tiene la página en un campo que el «+» le pasó (un puerto de otro equipo, una ubicación de otra sede), no se
  // elige y debajo se dice por qué; si ese campo de la página estaba vacío, se le pone lo de la ventana (y su «change»)
  document.addEventListener('inv-creado', function (ev) {
    var formulario = ev.target.closest && ev.target.closest('[data-inv-ventana-formulario]');
    if (!crear || !formulario || !enLaVentana(formulario)) { return; }
    crear.guardado = true;
    var boton = crear.boton, desplegable = desplegableDe(boton), datos = ev.detail || {};
    var pares = conLaPagina(boton, formulario), choca = pares.filter(function (p) { return p.choca; })[0];
    if (desplegable) {
      var avisos = (datos.avisos || []).slice(), de = deDelNuevo(desplegable, pares);
      if (choca) {
        anadeSinElegir(desplegable, datos, de);
        avisos.push({ nivel: 'warning', texto: 'No se ha elegido: no va con lo elegido en «' + etiquetaDe(choca.campo) +
                                               '».' });
      } else {
        eligeNuevo(desplegable, opcionNueva(desplegable, datos, de));
        pares.forEach(function (p) {
          if (p.campo.value === '' && p.valor !== '') {
            p.campo.value = p.valor;
            p.campo.dispatchEvent(new Event('change', { bubbles: true }));
          }
        });
      }
      avisaJunto(desplegable.closest('[data-inv-con-crear]'), avisos);
    }
    hermanos(boton).forEach(function (otro) {
      var suyo = desplegableDe(otro);
      if (suyo) { anadeSinElegir(suyo, datos, deDelNuevo(suyo, pares)); }
    });
    var instancia = ventanaDeBootstrap(document.getElementById('inv-ventana'));
    if (instancia) { instancia.hide(); }
  });

  // lo que llega a la ventana tiene que ser su formulario, el del último «+» pulsado (deOtroBoton): otra cosa (la
  // página de entrar, si la sesión ha caducado) no se pinta dentro
  document.addEventListener('htmx:beforeSwap', function (ev) {
    var destino = ev.detail.target;
    if (!ev.detail.shouldSwap || !destino || !destino.matches ||
        !(destino.id === 'inv-ventana-dialogo' || destino.matches('[data-inv-ventana-formulario]'))) { return; }
    if (deOtroBoton(ev.detail)) {
      ev.detail.shouldSwap = false;
    } else if ((ev.detail.serverResponse || '').indexOf('data-inv-ventana-formulario') === -1) {
      ev.detail.shouldSwap = false;
      errorEnLaVentana('No se ha podido abrir o guardar: puede que la sesión haya caducado. Recarga la página.');
    }
  });

  document.addEventListener('htmx:responseError', function (ev) {
    if (!enLaVentana(ev.detail.target) || deOtroBoton(ev.detail)) { return; }
    var estado = ev.detail.xhr ? ev.detail.xhr.status : 0;
    errorEnLaVentana(estado === 403 ? 'No tienes permiso para crear esto, o la sesión ha cambiado: recarga la página.'
      : 'Algo ha fallado en el servidor (error ' + estado + '). Inténtalo otra vez.');
  });

  document.addEventListener('htmx:sendError', function (ev) {
    if (enLaVentana(ev.detail.target) && !deOtroBoton(ev.detail)) {
      errorEnLaVentana('El servidor no responde. Comprueba la conexión e inténtalo otra vez.');
    }
  });

  document.addEventListener('DOMContentLoaded', function () {
    document.querySelectorAll('form.inv-formulario').forEach(bloquesPorTipo);
    opcionesQueDependen();
    filtrosDeVarios();
    leyendaDelMapa();
    resaltaAncla();
    ayuda();
    centraDiagramas();
    preparaIconos();
    enlacesSeleccionables();
  });
})();
