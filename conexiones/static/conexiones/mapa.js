/* Mapa de la red (conexiones/mapa.py), con Cytoscape.js (solo su núcleo) y cargado con src (sin JavaScript en línea).
   - Pide los datos a la dirección de data-datos (JSON: los elementos ya colocados, los niveles y las cifras) y los
     dibuja con sus posiciones: aquí no se calcula ninguna colocación.
   - Tres niveles por el zoom (los umbrales llegan con los datos: NIVELES de mapa.py): cada elemento dice en cuáles se
     ve (data.niveles: l, m, n) y al cruzar un umbral solo se enseña y se oculta (una clase), sin mover nada; lo que
     aparece entra con un fundido corto. El cambio espera a que el zoom se pare un momento.
   - Al pulsar algo, el panel de la derecha dice sus datos y enlaza a su ficha: todo con textContent, nunca como HTML.
   - Los filtros vuelven a pedir los datos (y cambian la dirección); cada pocos minutos se vuelven a leer solos sin
     cambiar el zoom ni lo que se mira.
   - Tema claro y oscuro: los colores salen de las variables de Tabler y se cambian al cambiar el tema. Los iconos de
     los nodos son los de Tabler Icons, pintados una vez en un canvas. */
(function () {
  'use strict';

  var raiz = document.getElementById('mapa-red');
  if (!raiz || typeof window.cytoscape !== 'function') { return; }
  var formulario = document.getElementById('mapa-filtros');
  var herramientas = document.getElementById('mapa-herramientas');
  var panel = document.getElementById('mapa-panel');
  var vacio = document.getElementById('mapa-vacio');
  var direccion = raiz.dataset.datos.split('?');
  var urlDatos = direccion[0], consulta = direccion[1] || '';
  var REFRESCO = (parseInt(raiz.dataset.refresco, 10) || 300) * 1000;
  var ESPERA = 90;            // ms sin zoom antes de cambiar de nivel
  var PASO = 1.35;
  var umbrales = {medio: 0.5, cerca: 1.1};
  var cy = null, nivel = null, porNivel = {}, temporizador = 0, pedido = 0;

  // ---------------------------------------------------------------------------------------------- colores
  function variable(nombre, defecto) {
    var valor = getComputedStyle(document.body).getPropertyValue(nombre).trim();
    return valor || defecto;
  }

  function colores() {
    var oscuro = document.documentElement.getAttribute('data-bs-theme') === 'dark';
    return {
      oscuro: oscuro,
      texto: variable('--tblr-body-color', oscuro ? '#dce1e7' : '#182433'),
      suave: variable('--tblr-secondary', '#6c7a91'),
      borde: variable('--tblr-border-color', oscuro ? '#2c3e50' : '#dadfe5'),
      fondo: variable('--tblr-bg-surface', oscuro ? '#182433' : '#ffffff'),
      fondo2: variable('--tblr-bg-surface-secondary', oscuro ? '#1f2e41' : '#f6f8fb'),
      primario: variable('--tblr-primary', '#066fd1'),
      peligro: variable('--tblr-danger', '#d63939'),
      cable: oscuro ? '#9aa6b8' : '#7b8594',
      letra: getComputedStyle(document.body).fontFamily || 'sans-serif',
      // los segmentos (data.color: 0-9) y los tipos de máquina (data.color: el tipo de su categoría)
      paleta: ['--tblr-blue', '--tblr-green', '--tblr-orange', '--tblr-purple', '--tblr-teal', '--tblr-red',
               '--tblr-cyan', '--tblr-pink', '--tblr-yellow', '--tblr-indigo'].map(function (v) {
        return variable(v, '#066fd1');
      }),
      tipos: {
        red: variable('--tblr-orange', '#f76707'), servidor: variable('--tblr-blue', '#066fd1'),
        dispositivo: variable('--tblr-purple', '#ae3ec9'), usuario: variable('--tblr-green', '#2fb344'),
        virtual: variable('--tblr-azure', '#4299e1'), otro: variable('--tblr-secondary', '#6c7a91')
      }
    };
  }

  // ---------------------------------------------------------------------------------------------- iconos
  // el carácter de cada icono de Tabler (lo dice su ::before) y, por icono y color, su imagen en un canvas
  var caracteres = {}, imagenes = {};

  function caracter(icono) {
    if (!(icono in caracteres)) {
      var i = document.createElement('i');
      i.className = 'ti ' + icono;
      i.setAttribute('aria-hidden', 'true');
      document.body.appendChild(i);
      var contenido = getComputedStyle(i, '::before').content || '';
      document.body.removeChild(i);
      caracteres[icono] = contenido === 'none' ? '' : contenido.replace(/^["']|["']$/g, '');
    }
    return caracteres[icono];
  }

  function imagen(icono, color) {
    var clave = icono + '|' + color;
    if (!(clave in imagenes)) {
      var letra = caracter(icono || 'ti-point');
      var lienzo = document.createElement('canvas');
      lienzo.width = lienzo.height = 96;
      var ctx = lienzo.getContext('2d');
      ctx.fillStyle = color;
      ctx.font = '76px "tabler-icons"';
      ctx.textAlign = 'center';
      ctx.textBaseline = 'middle';
      ctx.fillText(letra, 48, 50);
      imagenes[clave] = lienzo.toDataURL('image/png');
    }
    return imagenes[clave];
  }

  // los colores de cada elemento, en sus datos (el estilo los lee de ahí)
  function pinta(datos, c) {
    if (datos.tipo === 'segmento' || datos.tipo === 'l3') {
      datos.colorSeg = c.paleta[(datos.color || 0) % c.paleta.length];
    } else if (datos.tipo === 'maquina' || datos.tipo === 'grupo' || datos.tipo === 'lejano') {
      datos.colorBorde = c.tipos[datos.color] || c.tipos.otro;
      datos.img = imagen(datos.icono, datos.colorBorde);
    }
    return datos;
  }

  // ---------------------------------------------------------------------------------------------- estilo
  function estilo(c) {
    return [
      {selector: 'node', style: {label: '', 'font-family': c.letra, color: c.texto, 'min-zoomed-font-size': 7,
                                 'transition-property': 'opacity', 'transition-duration': '0.18s'}},
      {selector: 'edge', style: {'curve-style': 'straight', width: 1.5, 'line-color': c.suave, 'font-family': c.letra,
                                 color: c.suave, 'min-zoomed-font-size': 7, 'transition-property': 'opacity',
                                 'transition-duration': '0.18s'}},
      {selector: '.oculto', style: {display: 'none'}},
      {selector: '.entra', style: {opacity: 0}},
      {selector: 'node.ancla', style: {width: 1, height: 1, opacity: 0, events: 'no'}},
      {selector: 'node.sede', style: {shape: 'round-rectangle', 'background-color': c.fondo2, 'background-opacity': 0.6,
                                      'border-width': 2, 'border-style': 'dashed', 'border-color': c.borde, padding: 0,
                                      label: 'data(nombre)', 'text-valign': 'top', 'text-halign': 'center',
                                      'font-size': 26, 'font-weight': 700, color: c.suave, 'text-margin-y': -8}},
      {selector: 'node.sede.lejos', style: {'font-size': 'data(letra)'}},
      {selector: 'node.ubicacion', style: {shape: 'round-rectangle', 'background-color': c.primario,
                                           'background-opacity': 0.05, 'border-width': 1.5, 'border-color': c.borde,
                                           padding: 0, label: 'data(nombre)', 'text-valign': 'top',
                                           'text-halign': 'center', 'font-size': 16, 'font-weight': 600,
                                           'text-margin-y': -6}},
      {selector: 'node.ubicacion.arriba', style: {'border-width': 2.5, 'background-opacity': 0.08, 'font-size': 20}},
      {selector: 'node.ubicacion.lejos', style: {'text-opacity': 0}},
      {selector: 'node#u-sin', style: {'border-style': 'dashed', 'background-opacity': 0}},
      {selector: 'node.caja', style: {shape: 'round-rectangle', 'background-color': c.primario,
                                      'background-opacity': 0.04, 'border-width': 1, 'border-style': 'dashed',
                                      'border-color': c.suave, padding: 0, label: 'data(nombre)', 'text-valign': 'top',
                                      'text-halign': 'center', 'font-size': 12, color: c.suave, 'text-margin-y': -3}},
      {selector: 'node.resumen', style: {shape: 'round-rectangle', width: 'data(ancho)', height: 10,
                                         'background-opacity': 0, 'border-width': 0, label: 'data(etiqueta)',
                                         'text-wrap': 'wrap', 'text-max-width': 'data(ancho)',
                                         'font-size': 'data(letra)', 'font-weight': 600, 'text-valign': 'center',
                                         'text-halign': 'center', 'line-height': 1.3, 'min-zoomed-font-size': 4}},
      {selector: 'node.maquina, node.grupo', style: {
        shape: 'round-rectangle', width: 46, height: 46, 'background-color': c.fondo, 'border-width': 2,
        'border-color': 'data(colorBorde)', 'background-image': 'data(img)', 'background-fit': 'none',
        'background-width': '68%', 'background-height': '68%', 'background-clip': 'none', label: 'data(etiqueta)',
        'text-wrap': 'wrap', 'text-max-width': 182, 'text-valign': 'bottom',
        'text-halign': 'center', 'text-margin-y': 5, 'font-size': 14, 'line-height': 1.25,
        'text-background-color': c.fondo, 'text-background-opacity': 0.8, 'text-background-padding': 1,
        'text-background-shape': 'round-rectangle'}},
      // de lejos, las pasarelas y los hipervisores: su tamaño y su letra los pone letraDeLejos
      {selector: 'node.lejano', style: {
        shape: 'round-rectangle', width: 46, height: 46, 'background-color': c.fondo, 'border-width': 3,
        'border-color': 'data(colorBorde)', 'background-image': 'data(img)', 'background-fit': 'none',
        'background-width': '68%', 'background-height': '68%', 'background-clip': 'none', label: 'data(etiqueta)',
        'text-wrap': 'wrap', 'text-max-width': 'data(ancho)', 'text-valign': 'bottom', 'text-halign': 'center',
        'font-size': 14, 'font-weight': 600, 'line-height': 1.2, 'min-zoomed-font-size': 4,
        'text-background-color': c.fondo, 'text-background-opacity': 0.85, 'text-background-padding': 1,
        'text-background-shape': 'round-rectangle'}},
      {selector: 'node.lejano.de-red', style: {shape: 'round-hexagon'}},
      {selector: 'node.lejano.hipervisor', style: {'border-style': 'double', 'border-width': 6}},
      {selector: 'node.maquina.mv', style: {width: 38, height: 38, 'font-size': 13, 'text-max-width': 168}},
      {selector: 'node.maquina.de-red', style: {shape: 'round-hexagon', width: 52, 'border-width': 3}},
      {selector: 'node.maquina.apagada', style: {'border-style': 'dashed', opacity: 0.65}},
      {selector: 'node.maquina.averiada', style: {'border-color': c.peligro}},
      {selector: 'node.grupo', style: {width: 58, height: 58, 'border-width': 7, 'border-style': 'double',
                                       'font-size': 15, 'font-weight': 600}},
      {selector: 'node.maquina.medio', style: {width: 54, height: 54, 'font-size': 17, 'text-max-width': 236}},
      {selector: 'node.maquina.de-red.medio', style: {width: 60}},
      {selector: 'node.grupo.medio', style: {width: 66, height: 66, 'font-size': 18}},
      {selector: 'node.caja.medio', style: {'font-size': 15}},
      {selector: 'node.insignia', style: {shape: 'round-rectangle', width: 64, height: 24, 'background-color': c.primario,
                                          'border-width': 0, label: 'data(etiqueta)', color: '#ffffff',
                                          'font-size': 13, 'font-weight': 700, 'text-valign': 'center',
                                          'text-halign': 'center'}},
      {selector: 'node.segmento', style: {shape: 'round-rectangle', width: 250, height: 44,
                                          'background-color': 'data(colorSeg)', 'background-opacity': 0.16,
                                          'border-width': 2.5, 'border-color': 'data(colorSeg)',
                                          label: 'data(etiqueta)', 'text-wrap': 'wrap', 'text-max-width': 240,
                                          'text-valign': 'center', 'text-halign': 'center', 'font-size': 13,
                                          'font-weight': 600, 'line-height': 1.2}},
      {selector: 'node.segmento.lejos', style: {label: 'data(nombre)', 'text-valign': 'top', 'text-margin-y': -4,
                                                'text-max-width': 1000, 'text-wrap': 'none',
                                                'text-background-color': c.fondo, 'text-background-opacity': 0.85,
                                                'text-background-padding': 2}},
      {selector: 'node.segmento.lejos.abajo', style: {'text-valign': 'bottom', 'text-margin-y': 4}},
      {selector: 'edge.l3', style: {'line-style': 'dashed', 'line-color': 'data(colorSeg)',
                                    'line-dash-pattern': [7, 5]}},
      // de lejos: de cada pasarela, gruesa; de cada ubicación (lo demás que tiene), más fina y más clara
      {selector: 'edge.l3.lejos', style: {width: 'mapData(n, 1, 40, 3, 9)', 'line-dash-pattern': [14, 10],
                                          opacity: 0.55}},
      {selector: 'edge.l3.lejos.pasarela', style: {width: 10, 'line-dash-pattern': [20, 10], opacity: 0.95}},
      {selector: 'edge.l3.medio', style: {width: 'mapData(n, 1, 20, 2.5, 7)', opacity: 0.8}},
      {selector: 'edge.l3.medio.recuadro', style: {opacity: 0.5}},
      {selector: 'edge.l3.cerca', style: {width: 1.2, opacity: 0.3}},
      // los cables, un poco curvos: uno entre dos de la misma fila no pasa por encima de los de en medio
      {selector: 'edge.l2', style: {'curve-style': 'unbundled-bezier', 'control-point-distances': 46,
                                    'control-point-weights': 0.5, width: 2, 'line-color': c.cable, 'line-style': 'solid',
                                    label: 'data(etiqueta)', 'font-size': 10, 'font-weight': 600, color: c.texto,
                                    'text-background-color': c.fondo, 'text-background-opacity': 1,
                                    'text-background-padding': 2, 'source-label': 'data(pa)',
                                    'target-label': 'data(pb)', 'source-text-offset': 64, 'target-text-offset': 64,
                                    'text-rotation': 'none'}},
      // en la punta de una máquina con muchos cables, su puerto solo si está pulsada (si no, tapan su nombre)
      {selector: 'edge.l2.muchos-a', style: {'source-label': ''}},
      {selector: 'edge.l2.muchos-b', style: {'target-label': ''}},
      {selector: 'edge.l2.vecina', style: {'source-label': 'data(pa)', 'target-label': 'data(pb)'}},
      {selector: 'edge.l2.inalambrica', style: {'line-style': 'dotted'}},
      {selector: 'node.insignia.medio', style: {width: 86, height: 32, 'font-size': 17}},
      {selector: ':selected', style: {'overlay-color': c.primario, 'overlay-opacity': 0.2, 'overlay-padding': 6}},
      {selector: 'edge.vecina', style: {opacity: 1, width: 3, 'z-index': 10}}
    ];
  }

  // ---------------------------------------------------------------------------------------------- niveles
  function nivelDe(zoom) {
    return zoom < umbrales.medio ? 'l' : (zoom < umbrales.cerca ? 'm' : 'n');
  }

  // lo de cada nivel, en una lista y después una colección de una vez (unir uno a uno copia la colección cada vez:
  // con miles de elementos, un segundo parado en cada lectura)
  function indexa() {
    var listas = {l: [], m: [], n: []};
    cy.elements().forEach(function (e) {
      var niveles = e.data('niveles') || '';
      for (var i = 0; i < niveles.length; i++) {
        if (listas[niveles[i]]) { listas[niveles[i]].push(e); }
      }
    });
    porNivel = {l: cy.collection(listas.l), m: cy.collection(listas.m), n: cy.collection(listas.n)};
  }

  // solo cambia lo que cambia de un nivel a otro (lo que se ve en los dos no se toca); lo que entra, con un fundido
  // si no es mucho
  var FUNDIDO_HASTA = 400;
  function aplicaNivel(nuevo, forzar) {
    if (nuevo === nivel && !forzar) { return; }
    var antes = forzar ? null : nivel;
    nivel = nuevo;
    var entran = antes ? porNivel[nuevo].difference(porNivel[antes]) : porNivel[nuevo];
    var salen = antes ? porNivel[antes].difference(porNivel[nuevo]) : cy.elements().difference(porNivel[nuevo]);
    var funde = antes && entran.length <= FUNDIDO_HASTA;
    cy.batch(function () {
      salen.addClass('oculto');
      entran.removeClass('oculto');
      cy.nodes('.sede, .ubicacion.arriba, .segmento').toggleClass('lejos', nuevo === 'l');
      // en medio hay sitio (lo de cerca está oculto): los nodos y sus nombres, más grandes
      porNivel.m.nodes('.maquina, .grupo, .insignia, .caja').toggleClass('medio', nuevo === 'm');
      if (funde) { entran.addClass('entra'); }
    });
    if (funde) {
      window.requestAnimationFrame(function () { entran.removeClass('entra'); });
    }
    letraDeLejos();
    document.querySelectorAll('[data-mapa-nivel]').forEach(function (b) {
      b.setAttribute('aria-pressed', b.dataset.mapaNivel === nuevo ? 'true' : 'false');
    });
    document.querySelectorAll('[data-mapa-nivel-ley]').forEach(function (b) {
      b.classList.toggle('inv-actual', b.dataset.mapaNivelLey === nuevo);
    });
  }

  // de lejos, los nombres de las sedes, los resúmenes y los segmentos se leen a un tamaño fijo en la pantalla (el
  // de LETRA_LEJOS px, sin pasar del que cabe en su recuadro); al acercarse, vuelven al suyo
  var LETRA_LEJOS = 13;
  // y las pasarelas y los hipervisores, de LADO_LEJOS px, sin pasar del lado que cabe en su celda (data.tope)
  var LADO_LEJOS = 34;
  function letraDeLejos() {
    var lejos = nivel === 'l', z = cy.zoom();
    cy.batch(function () {
      cy.nodes('.sede, .resumen, .segmento').forEach(function (n) {
        if (!lejos) { n.removeStyle('font-size'); return; }
        n.style('font-size', Math.min(n.data('tope') || 60, LETRA_LEJOS / z));
      });
      if (!lejos) { return; }
      porNivel.l.nodes('.lejano').forEach(function (n) {
        var lado = Math.min(n.data('tope') || 46, LADO_LEJOS / z);
        n.style({width: lado, height: lado, 'font-size': Math.min(lado * 0.42, (LETRA_LEJOS - 1) / z)});
      });
    });
  }

  function alZoom() {
    window.clearTimeout(temporizador);
    temporizador = window.setTimeout(function () {
      aplicaNivel(nivelDe(cy.zoom()));
      if (nivel === 'l') { letraDeLejos(); }
    }, ESPERA);
  }

  function zoomA(nuevo) {
    cy.zoom({level: Math.max(cy.minZoom(), Math.min(cy.maxZoom(), nuevo)),
             renderedPosition: {x: cy.width() / 2, y: cy.height() / 2}});
  }

  // ---------------------------------------------------------------------------------------------- el panel
  function segura(url) { return typeof url === 'string' && /^\/(?!\/)/.test(url); }

  function fila(dl, nombre, valor) {
    if (valor === null || valor === undefined || valor === '') { return; }
    var dt = document.createElement('dt');
    dt.className = 'col-5';
    dt.textContent = nombre;
    var dd = document.createElement('dd');
    dd.className = 'col-7';
    dd.textContent = String(valor);
    dl.appendChild(dt);
    dl.appendChild(dd);
  }

  function elemento(lista, texto, url, detalle) {
    var li = document.createElement('li');
    if (segura(url)) {
      var a = document.createElement('a');
      a.href = url;
      a.textContent = texto;
      li.appendChild(a);
    } else {
      li.appendChild(document.createTextNode(texto));
    }
    if (detalle) {
      var s = document.createElement('span');
      s.className = 'text-secondary ms-1';
      s.textContent = detalle;
      li.appendChild(s);
    }
    lista.appendChild(li);
  }

  function muestra(e) {
    var d = e.data();
    if ((d.tipo === 'insignia' || d.tipo === 'resumen' || d.tipo === 'lejano') && d.de) {
      var de = cy.getElementById(d.de);
      if (de.nonempty()) { cy.elements(':selected').unselect(); de.select(); muestra(de); }
      return;
    }
    if (d.tipo === 'ancla') { return; }
    var info = d.info || {};
    var titulo = document.getElementById('mapa-panel-titulo');
    var tipo = document.getElementById('mapa-panel-tipo');
    var dl = document.getElementById('mapa-panel-datos');
    var lista = document.getElementById('mapa-panel-lista');
    var ficha = document.getElementById('mapa-panel-ficha');
    dl.replaceChildren();
    lista.replaceChildren();
    titulo.textContent = d.nombre || '';
    tipo.textContent = '';
    if (d.tipo === 'maquina') {
      tipo.textContent = [info.categoria, info.tipo].filter(Boolean).join(' · ');
      fila(dl, 'IP principal', info.ip);
      var otras = (info.ips || []).filter(function (i) { return i.ip !== info.ip; });
      fila(dl, 'Otras IPs', otras.map(function (i) {
        return i.ip + (i.segmento ? ' (' + i.segmento + ')' : '');
      }).join(', '));
      fila(dl, 'Fabricante', info.fabricante);
      fila(dl, 'Modelo', info.modelo);
      fila(dl, 'Estado', info.estado);
      fila(dl, 'Alojada en', info.host);
      fila(dl, 'Ubicación', info.ubicacion);
      fila(dl, 'Sede', info.sede);
      var segmentos = (info.ips || []).map(function (i) { return i.segmento; }).filter(Boolean);
      // los de una pasarela, como lo que une
      fila(dl, info.une ? 'Une los segmentos' : 'Segmentos',
           segmentos.filter(function (s, n) { return segmentos.indexOf(s) === n; }).join(', '));
      fila(dl, 'Cables', e.connectedEdges('.l2').length || '');
      fila(dl, 'Cables fuera del mapa', (info.fuera || []).length || '');
      (info.mv || []).forEach(function (v) { elemento(lista, v.nombre, v.url, 'MV'); });
      (info.fuera || []).forEach(function (f) {
        elemento(lista, f.nombre, f.url, 'cable fuera del mapa' + (f.puertos ? ' (' + f.puertos + ')' : ''));
      });
    } else if (d.tipo === 'grupo' || d.tipo === 'lejano') {
      tipo.textContent = d.tipo === 'grupo' ? 'Máquinas de la misma categoría sin cables (de cerca, cada una)'
        : 'Hipervisores (al acercarse, cada uno)';
      (d.miembros || []).forEach(function (m) { elemento(lista, m.nombre, m.url, m.ip); });
    } else if (d.tipo === 'ubicacion' || d.tipo === 'sede') {
      tipo.textContent = d.tipo === 'sede' ? 'Sede' : (info.tipo || 'Ubicación');
      fila(dl, 'Ruta', info.ruta);
      fila(dl, 'Sede', info.sede);
      fila(dl, 'Tiene', info.resumen);
      info = d.tipo === 'sede' ? {url: d.url} : info;
    } else if (d.tipo === 'caja') {
      tipo.textContent = 'Grupo';
    } else if (d.tipo === 'segmento') {
      tipo.textContent = 'Segmento';
      fila(dl, 'VRF', info.vrf || 'Global');
      fila(dl, 'VLAN', info.vlan);
      fila(dl, 'Descripción', info.descripcion);
      fila(dl, 'Puerta de enlace', info.puerta_enlace);
      fila(dl, 'Máquinas', e.connectedEdges('.l3.cerca').length);
    } else if (d.tipo === 'l2') {
      titulo.textContent = 'Enlace';
      tipo.textContent = 'Nivel 2: cable o enlace entre dos máquinas';
      fila(dl, info.a, info.puerto_a || 'Sin puerto');
      fila(dl, info.b, info.puerto_b || 'Sin puerto');
      fila(dl, 'Velocidad', info.velocidad);
      fila(dl, 'Medio', info.medio);
      fila(dl, 'Origen', info.origen);
    } else if (d.tipo === 'l3') {
      titulo.textContent = 'Nivel 3';
      tipo.textContent = 'Con IP en el segmento';
      fila(dl, 'Desde', e.source().data('nombre'));
      fila(dl, 'Segmento', e.target().data('nombre'));
      fila(dl, 'Máquinas', d.n);
    }
    ficha.hidden = !segura(info.url);
    if (segura(info.url)) { ficha.href = info.url; }
    panel.hidden = false;
    cy.edges('.vecina').removeClass('vecina');
    if (e.isNode()) { e.connectedEdges().addClass('vecina'); }
  }

  function oculta() {
    panel.hidden = true;
    if (cy) { cy.edges('.vecina').removeClass('vecina'); }
  }

  // ---------------------------------------------------------------------------------------------- los datos
  function cifras(datos) {
    document.querySelectorAll('[data-cifra]').forEach(function (el) {
      var valor = (datos.cifras || {})[el.dataset.cifra];
      el.textContent = valor === undefined ? '—' : String(valor);
    });
    var errores = document.getElementById('mapa-errores');
    var lista = errores.querySelector('ul');
    lista.replaceChildren();
    (datos.errores || []).forEach(function (texto) {
      var li = document.createElement('li');
      li.textContent = texto;
      lista.appendChild(li);
    });
    errores.hidden = !(datos.errores || []).length;
    document.getElementById('mapa-leido').textContent = 'Leído a las ' + datos.leido + '.';
  }

  function pon(datos, ajustar) {
    var c = colores();
    var seleccionado = cy.elements(':selected').map(function (e) { return e.id(); })[0];
    umbrales = datos.niveles || umbrales;
    var elementos = (datos.elementos || []).map(function (e) { pinta(e.data, c); return e; });
    cy.batch(function () {
      cy.elements().remove();
      cy.add(elementos);
    });
    indexa();
    if (ajustar) {
      cy.fit(undefined, 30);
    }
    aplicaNivel(nivelDe(cy.zoom()), true);
    vacio.hidden = elementos.some(function (e) { return e.data.tipo === 'maquina'; });
    cifras(datos);
    var antes = seleccionado ? cy.getElementById(seleccionado) : null;
    if (antes && antes.nonempty()) { antes.select(); muestra(antes); } else { oculta(); }
  }

  function carga(ajustar) {
    var este = ++pedido;
    raiz.setAttribute('aria-busy', 'true');
    return window.fetch(urlDatos + (consulta ? '?' + consulta : ''), {
      credentials: 'same-origin', headers: {Accept: 'application/json'}
    }).then(function (r) {
      if (!r.ok) { throw new Error(String(r.status)); }
      return r.json();
    }).then(function (datos) {
      if (este === pedido) { pon(datos, ajustar); }
    }).catch(function () {
      document.getElementById('mapa-leido').textContent = 'No se ha podido leer el mapa; se vuelve a intentar.';
    }).then(function () {
      raiz.removeAttribute('aria-busy');
    });
  }

  function recolorea() {
    if (!cy) { return; }
    var c = colores();
    cy.batch(function () {
      cy.elements().forEach(function (e) { e.data(pinta(Object.assign({}, e.data()), c)); });
    });
    cy.style(estilo(c));
  }

  function descarga() {
    var c = colores();
    var blob = cy.png({output: 'blob', full: true, scale: 2, maxWidth: 8000, maxHeight: 8000, bg: c.fondo});
    var url = URL.createObjectURL(blob);
    var a = document.createElement('a');
    a.href = url;
    a.download = 'mapa-de-red.png';
    document.body.appendChild(a);
    a.click();
    a.remove();
    window.setTimeout(function () { URL.revokeObjectURL(url); }, 2000);
  }

  // ---------------------------------------------------------------------------------------------- arranque
  function arranca() {
    cy = window.cytoscape({
      container: raiz, elements: [], style: estilo(colores()), minZoom: 0.02, maxZoom: 4,
      autoungrabify: true, boxSelectionEnabled: false, selectionType: 'single'
    });
    raiz.tabIndex = 0;
    herramientas.hidden = false;
    cy.on('zoom', alZoom);
    cy.on('tap', 'node, edge', function (ev) { muestra(ev.target); });
    cy.on('tap', function (ev) { if (ev.target === cy) { oculta(); } });
    carga(true);
    window.setInterval(function () { if (!document.hidden) { carga(false); } }, REFRESCO);
    new MutationObserver(recolorea).observe(document.documentElement, {attributes: true,
                                                                       attributeFilter: ['data-bs-theme']});
  }

  document.addEventListener('click', function (ev) {
    var boton = ev.target.closest('[data-mapa], [data-mapa-nivel]');
    if (!boton || !cy) { return; }
    var accion = boton.dataset.mapa;
    if (accion === 'ajustar') { cy.fit(undefined, 30); }
    else if (accion === 'acercar') { zoomA(cy.zoom() * PASO); }
    else if (accion === 'alejar') { zoomA(cy.zoom() / PASO); }
    else if (accion === 'png') { descarga(); }
    else if (accion === 'cerrar') { cy.elements(':selected').unselect(); oculta(); }
    else if (boton.dataset.mapaNivel) {
      // al centro de lo que se mira, con el zoom del medio de ese nivel
      var objetivo = {l: Math.min(cy.zoom(), umbrales.medio * 0.7), m: (umbrales.medio + umbrales.cerca) / 2,
                      n: umbrales.cerca * 1.25}[boton.dataset.mapaNivel];
      zoomA(objetivo);
    }
  });

  raiz.addEventListener('keydown', function (ev) {
    if (!cy) { return; }
    var teclas = {'+': function () { zoomA(cy.zoom() * PASO); }, '-': function () { zoomA(cy.zoom() / PASO); },
                  '0': function () { cy.fit(undefined, 30); }, Escape: function () { oculta(); }};
    if (teclas[ev.key]) { ev.preventDefault(); teclas[ev.key](); }
  });

  if (formulario) {
    var cambia = function (ev) {
      if (ev) { ev.preventDefault(); }
      var params = new URLSearchParams();
      new FormData(formulario).forEach(function (valor, clave) { if (valor) { params.append(clave, valor); } });
      consulta = params.toString();
      window.history.replaceState(null, '', window.location.pathname + (consulta ? '?' + consulta : ''));
      document.getElementById('mapa-quitar').hidden = !consulta;
      carga(true);
    };
    formulario.addEventListener('change', function () { cambia(); });
    formulario.addEventListener('submit', cambia);
  }

  // el icono de cada nodo es un carácter de Tabler Icons: se espera a tener la fuente
  if (document.fonts && document.fonts.load) {
    document.fonts.load('76px "tabler-icons"').then(arranca, arranca);
  } else {
    arranca();
  }
})();
