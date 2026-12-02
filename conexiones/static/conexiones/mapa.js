/* Mapa de la red (conexiones/mapa.py), con Cytoscape.js (solo su núcleo) y cargado con src (sin JavaScript en línea).
   - Pide los datos a la dirección de data-datos (JSON: los elementos ya colocados, los niveles y las cifras) y los
     dibuja con sus posiciones: aquí no se calcula ninguna colocación.
   - Tres niveles por el zoom (los umbrales llegan con los datos: NIVELES de mapa.py): cada elemento dice en cuáles se
     ve (data.niveles: l, m, n) y al cruzar un umbral solo se enseña y se oculta (una clase), sin mover nada; lo que
     aparece entra con un fundido corto. El cambio espera a que el zoom se pare un momento.
   - Al pulsar algo, el panel de la derecha dice sus datos y enlaza a su ficha: todo con textContent, nunca como HTML.
   - Las redes (sus píldoras y sus líneas de nivel 3) llegan siempre, pero solo se ven con la casilla «Ver redes»
     (una clase; la casilla se recuerda en este navegador). El desplegable «Redes» (y las redes del panel de una
     máquina) resalta lo que tiene una IP en una (data.redes: lo que se resalta en cada nivel) y atenúa lo demás; va
     en la dirección (?red=) como los filtros, pero no vuelve a pedir los datos.
   - Los filtros vuelven a pedir los datos (y cambian la dirección); cada pocos minutos se vuelven a leer solos sin
     cambiar el zoom ni lo que se mira.
   - Tema claro y oscuro: los colores salen de las variables de Tabler y se cambian al cambiar el tema. Los iconos de
     los nodos son los de Tabler Icons, pintados una vez en un canvas.
   - Otros scripts del mapa (el buscador: mapa-buscar.js) se enganchan con window.inventarioMapa.extiende: ponen sus
     reglas de estilo y se les avisa al llegar los datos, al pararse el zoom, al elegir una red y con Esc. */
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
  // las redes: si se dibujan (la casilla, recordada en este navegador), las del mapa y la resaltada (su pk, o '')
  var VER_REDES = 'inv-mapa-ver-redes';
  var verRedes = false, redes = [], resaltada = new URLSearchParams(window.location.search).get('red') || '';
  try { verRedes = window.localStorage.getItem(VER_REDES) === '1'; } catch (e) { verRedes = false; }
  // las extensiones (window.inventarioMapa, al final): sus reglas de estilo y lo que hacen en cada aviso
  var extensiones = [];
  function avisa(que) {
    var atendido = false;
    extensiones.forEach(function (x) { if (typeof x[que] === 'function' && x[que]()) { atendido = true; } });
    return atendido;
  }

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

  // un color mezclado con otro (t: cuánto del primero), para el fondo de las píldoras de las redes: opaco, así las
  // líneas que pasan por detrás no lo cruzan. Con un color que no se entiende, el segundo
  function rgb(color) {
    var m = /^#([0-9a-f]{3}|[0-9a-f]{6})$/i.exec(String(color || '').trim());
    if (m) {
      var h = m[1].length === 3 ? m[1].replace(/./g, '$&$&') : m[1];
      return [0, 2, 4].map(function (i) { return parseInt(h.substr(i, 2), 16); });
    }
    m = /^rgba?\(\s*(\d+)[\s,]+(\d+)[\s,]+(\d+)/i.exec(String(color || '').trim());
    return m ? [+m[1], +m[2], +m[3]] : null;
  }

  function mezcla(color, otro, t) {
    var a = rgb(color), b = rgb(otro);
    if (!a || !b) { return otro; }
    return 'rgb(' + a.map(function (v, i) { return Math.round(v * t + b[i] * (1 - t)); }).join(', ') + ')';
  }

  function colorDeRed(c, n) { return c.paleta[(n || 0) % c.paleta.length]; }

  // los colores de cada elemento, en sus datos (el estilo los lee de ahí)
  function pinta(datos, c) {
    if (datos.tipo === 'segmento' || datos.tipo === 'l3') {
      datos.colorSeg = colorDeRed(c, datos.color);
      if (datos.tipo === 'segmento') { datos.colorFondo = mezcla(datos.colorSeg, c.fondo, c.oscuro ? 0.28 : 0.14); }
    } else if (/^(maquina|grupo|lejano|sacada)$/.test(datos.tipo)) {
      datos.colorBorde = c.tipos[datos.color] || c.tipos.otro;
      datos.img = imagen(datos.icono, datos.colorBorde);
      if (datos.tipo === 'lejano' && !datos.halo) { datos.halo = 10; }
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
      {selector: '.oculto, .sin-redes', style: {display: 'none'}},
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
      // las redes (con «Ver redes»): una píldora con «Red 10.10.10.0/24» y, si no es de lejos, su descripción. Su
      // tamaño y su letra los pone tallaRedes
      {selector: 'node.segmento', style: {shape: 'round-rectangle', width: 240, height: 52, 'corner-radius': 26,
                                          'background-color': 'data(colorFondo)', 'border-width': 2,
                                          'border-color': 'data(colorSeg)', label: 'data(etiqueta)',
                                          'text-wrap': 'wrap', 'text-max-width': 4000, 'text-valign': 'center',
                                          'text-halign': 'center', 'font-size': 15, 'font-weight': 700,
                                          'line-height': 1.3, color: c.texto, 'min-zoomed-font-size': 4}},
      {selector: 'node.segmento.lejos', style: {label: 'data(nombre)'}},
      // nivel 3: finas, discontinuas, claras y del color de su red (por detrás de lo demás)
      {selector: 'edge.l3', style: {'line-style': 'dashed', 'line-color': 'data(colorSeg)',
                                    'line-dash-pattern': [6, 6], width: 1.2, opacity: 0.4}},
      // de lejos: de cada pasarela, algo más gruesa; de cada ubicación (lo demás que tiene), más clara
      {selector: 'edge.l3.lejos', style: {width: 'mapData(n, 1, 40, 2.5, 6)', 'line-dash-pattern': [12, 10],
                                          opacity: 0.35}},
      {selector: 'edge.l3.lejos.pasarela', style: {width: 5, 'line-dash-pattern': [14, 10], opacity: 0.6}},
      {selector: 'edge.l3.medio', style: {width: 'mapData(n, 1, 20, 1.5, 4)', opacity: 0.5}},
      {selector: 'edge.l3.medio.recuadro', style: {opacity: 0.35}},
      {selector: 'edge.l3.cerca', style: {width: 1, opacity: 0.3}},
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
      // una red resaltada («Redes»): lo que tiene una IP en ella, con un halo de su color (data.colorRes); de
      // lejos, el recuadro de su ubicación; lo demás, atenuado (un recuadro, sin tocar su opacidad: pasaría a lo de
      // dentro)
      {selector: '.tenue', style: {opacity: 0.16}},
      {selector: 'node.ubicacion.tenue', style: {opacity: 1, 'background-opacity': 0.02, 'border-opacity': 0.35,
                                                 'text-opacity': 0.4}},
      {selector: 'node.ubicacion.lejos.tenue', style: {'text-opacity': 0}},
      {selector: 'node.resaltada.maquina, node.resaltada.grupo, node.resaltada.lejano, node.resaltada.insignia',
       style: {'underlay-color': 'data(colorRes)', 'underlay-opacity': 0.4, 'underlay-padding': 8,
               'underlay-shape': 'round-rectangle'}},
      {selector: 'node.lejano.resaltada', style: {'underlay-padding': 'data(halo)'}},
      {selector: 'node.ubicacion.arriba.lejos.resaltada', style: {'border-color': 'data(colorRes)', 'border-width': 12,
                                                                  'background-color': 'data(colorRes)',
                                                                  'background-opacity': 0.12}},
      {selector: 'node.segmento.resaltada', style: {'border-width': 4}},
      {selector: 'edge.l3.resaltada', style: {opacity: 0.85}},
      {selector: '.entra', style: {opacity: 0}},
      {selector: ':selected', style: {'overlay-color': c.primario, 'overlay-opacity': 0.2, 'overlay-padding': 6}},
      {selector: 'edge.vecina', style: {opacity: 1, width: 3, 'z-index': 10}}
    ].concat(extensiones.reduce(function (reglas, x) { return x.estilo ? reglas.concat(x.estilo(c)) : reglas; }, []));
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
    tallaRedes();
    document.querySelectorAll('[data-mapa-nivel]').forEach(function (b) {
      b.setAttribute('aria-pressed', b.dataset.mapaNivel === nuevo ? 'true' : 'false');
    });
    document.querySelectorAll('[data-mapa-nivel-ley]').forEach(function (b) {
      b.classList.toggle('inv-actual', b.dataset.mapaNivelLey === nuevo);
    });
  }

  // de lejos, los nombres de las sedes y los resúmenes se leen a un tamaño fijo en la pantalla (el de LETRA_LEJOS
  // px, sin pasar del que cabe en su recuadro); al acercarse, vuelven al suyo
  var LETRA_LEJOS = 13;
  // y las pasarelas y los hipervisores, de LADO_LEJOS px, sin pasar del lado que cabe en su celda (data.tope)
  var LADO_LEJOS = 34;
  function letraDeLejos() {
    var lejos = nivel === 'l', z = cy.zoom();
    cy.batch(function () {
      cy.nodes('.sede, .resumen').forEach(function (n) {
        if (!lejos) { n.removeStyle('font-size'); return; }
        n.style('font-size', Math.min(n.data('tope') || 60, LETRA_LEJOS / z));
      });
      if (!lejos) { return; }
      porNivel.l.nodes('.lejano').forEach(function (n) {
        var lado = Math.min(n.data('tope') || 46, LADO_LEJOS / z);
        n.style({width: lado, height: lado, 'font-size': Math.min(lado * 0.42, (LETRA_LEJOS - 1) / z)});
        n.data('halo', Math.round(lado * 0.22));
      });
    });
  }

  // las píldoras de las redes (si se ven): su letra, la de LETRA_LEJOS px en la pantalla (de cerca, como poco la
  // suya: data.letra), sin pasar de la que cabe en su hueco (data.tope); y con ella su tamaño (data.forma: ancho y
  // alto en veces su letra; de lejos, con una línea)
  function tallaRedes() {
    if (!cy || !verRedes) { return; }
    var clave = nivel === 'l' ? 'l' : 'n', z = cy.zoom();
    cy.batch(function () {
      cy.nodes('.segmento').forEach(function (n) {
        var forma = (n.data('forma') || {})[clave] || [12, 2.2];
        var tope = (n.data('tope') || {})[clave] || 40;
        var letra = Math.min(tope, Math.max(clave === 'l' ? 0 : n.data('letra') || 15, LETRA_LEJOS / z));
        var alto = letra * forma[1];
        n.style({'font-size': letra, width: letra * forma[0], height: alto, 'corner-radius': alto / 2});
      });
    });
  }

  function alZoom() {
    window.clearTimeout(temporizador);
    temporizador = window.setTimeout(function () {
      aplicaNivel(nivelDe(cy.zoom()));
      if (nivel === 'l') { letraDeLejos(); }
      tallaRedes();
      avisa('zoom');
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
    if (Array.isArray(valor)) {
      // una lista (de enlaces): uno en cada línea
      valor.forEach(function (nodo) {
        var linea = document.createElement('div');
        linea.appendChild(nodo);
        dd.appendChild(linea);
      });
    } else {
      dd.textContent = String(valor);
    }
    dl.appendChild(dt);
    dl.appendChild(dd);
  }

  // el punto del color de una red (la clase inv-red-N: el mismo color que en el lienzo)
  function pastilla(color) {
    var s = document.createElement('span');
    s.className = 'inv-mapa-color inv-red-' + ((color || 0) % 10);
    s.setAttribute('aria-hidden', 'true');
    return s;
  }

  function redPorPk(pk) {
    return redes.filter(function (r) { return String(r.pk) === String(pk); })[0] || null;
  }

  // la dirección de la página con una red resaltada (o sin ninguna)
  function direccionCon(pk) {
    var params = new URLSearchParams(consulta);
    if (pk) { params.set('red', pk); }
    var texto = params.toString();
    return window.location.pathname + (texto ? '?' + texto : '');
  }

  // un enlace que resalta una red (lo atiende el clic de data-mapa-red, sin volver a cargar la página)
  function enlaceRed(pk, texto) {
    var a = document.createElement('a');
    a.href = direccionCon(pk);
    a.dataset.mapaRed = String(pk);
    a.title = 'Resaltar en el mapa lo que tiene una IP en esta red';
    var red = redPorPk(pk);
    if (red) { a.appendChild(pastilla(red.color)); }
    a.appendChild(document.createTextNode(texto));
    return a;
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
    if ((d.tipo === 'insignia' || d.tipo === 'resumen' || d.tipo === 'lejano' || d.tipo === 'sacada') && d.de) {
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
      fila(dl, 'Nº de serie', info.serie);
      fila(dl, 'MAC', (info.macs || []).join(', ').toUpperCase());
      fila(dl, 'Estado', info.estado);
      fila(dl, 'Alojada en', info.host);
      fila(dl, 'Ubicación', info.ubicacion);
      fila(dl, 'Sede', info.sede);
      // sus redes, cada una una vez y con el enlace que la resalta; las de una pasarela, como lo que une
      var vistas = {};
      var suyas = (info.ips || []).filter(function (i) {
        if (!i.red || vistas[i.red]) { return false; }
        vistas[i.red] = true;
        return true;
      });
      if (suyas.length) {
        fila(dl, info.une ? 'Une las redes' : 'Redes', suyas.map(function (i) { return enlaceRed(i.red, i.segmento); }));
      }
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
      tipo.textContent = 'Red (segmento)';
      fila(dl, 'VRF', info.vrf || 'Global');
      fila(dl, 'VLAN', info.vlan);
      fila(dl, 'Descripción', info.descripcion);
      fila(dl, 'Puerta de enlace', info.puerta_enlace);
      fila(dl, 'Máquinas', e.connectedEdges('.l3.cerca').length);
      if (info.pk) {
        var li = document.createElement('li');
        li.appendChild(enlaceRed(info.pk, 'Resaltar sus máquinas en el mapa'));
        lista.appendChild(li);
      }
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
      tipo.textContent = 'Con IP en la red';
      fila(dl, 'Desde', e.source().data('nombre'));
      fila(dl, 'Red', e.target().data('nombre'));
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

  // ---------------------------------------------------------------------------------------------- las redes
  // la dirección de la página: los filtros y la red resaltada
  function ponDireccion() {
    window.history.replaceState(null, '', direccionCon(resaltada));
  }

  // el desplegable «Redes»: «Ninguna» y las del mapa, cada una con su color, su descripción y cuántas máquinas
  function opcionRed(valor, texto, detalle, color, equipos) {
    var b = document.createElement('button');
    b.type = 'button';
    b.className = 'dropdown-item';
    b.dataset.mapaRed = valor;
    if (color !== null) { b.appendChild(pastilla(color)); }
    b.appendChild(document.createTextNode(texto));
    if (detalle) {
      var s = document.createElement('span');
      s.className = 'text-secondary ms-2';
      s.textContent = detalle;
      b.appendChild(s);
    }
    if (equipos !== null) {
      var n = document.createElement('span');
      n.className = 'ms-auto ps-3 text-secondary small';
      n.textContent = String(equipos);
      n.title = equipos === 1 ? '1 máquina' : equipos + ' máquinas';
      b.appendChild(n);
    }
    return b;
  }

  function menuRedes() {
    var menu = document.getElementById('mapa-redes-menu');
    if (!menu) { return; }
    menu.replaceChildren(opcionRed('', 'Ninguna', '', null, null));
    if (!redes.length) {
      var vacia = document.createElement('span');
      vacia.className = 'dropdown-item disabled';
      vacia.textContent = 'Ninguna red con máquinas en el mapa';
      menu.appendChild(vacia);
      return;
    }
    var raya = document.createElement('div');
    raya.className = 'dropdown-divider';
    menu.appendChild(raya);
    redes.forEach(function (r) {
      var detalle = [r.descripcion, r.vrf ? 'VRF ' + r.vrf : ''].filter(Boolean).join(' · ');
      menu.appendChild(opcionRed(String(r.pk), r.red, detalle, r.color, r.equipos));
    });
  }

  // «Ver redes»: sus píldoras y sus líneas, o nada de ellas (y lo mismo en la leyenda)
  function aplicaRedes() {
    var casilla = document.getElementById('mapa-ver-redes');
    if (casilla) { casilla.checked = verRedes; }
    document.querySelectorAll('[data-mapa-con-redes]').forEach(function (el) { el.hidden = !verRedes; });
    if (!cy) { return; }
    cy.batch(function () { cy.elements('.segmento, .l3').toggleClass('sin-redes', !verRedes); });
    tallaRedes();
  }

  // la red resaltada: lo suyo con su halo (data.redes[].resalta, en todos los niveles) y lo demás atenuado; el
  // texto de encima del mapa, el desplegable y la dirección
  function aplicaResalte() {
    var red = resaltada ? redPorPk(resaltada) : null;
    if (cy) {
      var color = red ? colorDeRed(colores(), red.color) : null;
      cy.batch(function () {
        cy.elements('.resaltada, .tenue').removeClass('resaltada tenue');
        if (!red) { return; }
        var nodo = cy.getElementById(red.id);
        var suyos = cy.collection(red.resalta.map(function (i) { return cy.getElementById(i); })
          .filter(function (n) { return n.nonempty(); })).union(nodo).union(nodo.connectedEdges());
        suyos.data('colorRes', color);
        cy.nodes('.maquina, .grupo, .lejano, .insignia, .resumen, .segmento, .ubicacion').union(cy.edges())
          .difference(suyos).addClass('tenue');
        suyos.addClass('resaltada');
        // los cables entre dos de la red, sin atenuar
        cy.edges('.l2').filter(function (e) {
          return e.source().hasClass('resaltada') && e.target().hasClass('resaltada');
        }).removeClass('tenue');
      });
    }
    var aviso = document.getElementById('mapa-resalte');
    if (aviso) {
      var marca = document.getElementById('mapa-resalte-color');
      var texto = document.getElementById('mapa-resalte-texto');
      var detalle = document.getElementById('mapa-resalte-detalle');
      aviso.hidden = !resaltada;
      marca.hidden = !red;
      if (red) {
        marca.className = 'inv-mapa-color inv-red-' + (red.color % 10);
        texto.textContent = red.texto + ': ' + (red.equipos === 1 ? '1 equipo' : red.equipos + ' equipos');
        detalle.textContent = red.descripcion || '';
      } else {
        texto.textContent = 'La red pedida no tiene máquinas en el mapa' + (consulta ? ' con estos filtros' : '') + '.';
        detalle.textContent = '';
      }
    }
    var boton = document.getElementById('mapa-redes-texto');
    if (boton) {
      boton.textContent = red ? red.texto : 'Redes';
      var punto = document.getElementById('mapa-redes-color');
      punto.hidden = !red;
      if (red) { punto.className = 'inv-mapa-color inv-red-' + (red.color % 10); }
    }
    document.querySelectorAll('#mapa-redes-menu [data-mapa-red]').forEach(function (b) {
      var esta = b.dataset.mapaRed === (red ? String(red.pk) : '');
      b.classList.toggle('active', esta);
      if (esta) { b.setAttribute('aria-current', 'true'); } else { b.removeAttribute('aria-current'); }
    });
  }

  function resalta(pk) {
    resaltada = pk ? String(pk) : '';
    if (resaltada) { avisa('red'); }
    aplicaResalte();
    ponDireccion();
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
    redes = datos.redes || [];
    menuRedes();
    // sin «Ver redes», las redes ocultas antes de ajustar (el ajuste es a lo que se ve)
    aplicaRedes();
    if (ajustar) {
      cy.fit(undefined, 30);
    }
    aplicaNivel(nivelDe(cy.zoom()), true);
    aplicaResalte();
    vacio.hidden = elementos.some(function (e) { return e.data.tipo === 'maquina'; });
    cifras(datos);
    var antes = seleccionado ? cy.getElementById(seleccionado) : null;
    if (antes && antes.nonempty()) { antes.select(); muestra(antes); } else { oculta(); }
    avisa('datos');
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
    aplicaResalte();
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
    avisa('arranca');
    carga(true);
    window.setInterval(function () { if (!document.hidden) { carga(false); } }, REFRESCO);
    new MutationObserver(recolorea).observe(document.documentElement, {attributes: true,
                                                                       attributeFilter: ['data-bs-theme']});
  }

  document.addEventListener('click', function (ev) {
    // una red que resaltar (el desplegable, el panel de una máquina) o ninguna: sin ir a la página del enlace
    var red = ev.target.closest('[data-mapa-red]');
    if (red && cy) {
      ev.preventDefault();
      resalta(red.dataset.mapaRed);
      return;
    }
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
    // Esc: cierra el panel; sin panel, lo que haga una extensión (el buscador: quita la búsqueda)
    var teclas = {'+': function () { zoomA(cy.zoom() * PASO); }, '-': function () { zoomA(cy.zoom() / PASO); },
                  '0': function () { cy.fit(undefined, 30); },
                  Escape: function () { if (panel.hidden) { avisa('escape'); } else { oculta(); } }};
    if (teclas[ev.key]) { ev.preventDefault(); teclas[ev.key](); }
  });

  if (formulario) {
    var cambia = function (ev) {
      if (ev) { ev.preventDefault(); }
      var params = new URLSearchParams();
      new FormData(formulario).forEach(function (valor, clave) { if (valor) { params.append(clave, valor); } });
      consulta = params.toString();
      ponDireccion();
      document.getElementById('mapa-quitar').hidden = !consulta;
      carga(true);
    };
    formulario.addEventListener('change', function () { cambia(); });
    formulario.addEventListener('submit', cambia);
  }

  // «Ver redes»: se recuerda en este navegador. De lejos (viendo todo), el mapa se ajusta a lo que se ve
  var casillaRedes = document.getElementById('mapa-ver-redes');
  if (casillaRedes) {
    casillaRedes.checked = verRedes;
    casillaRedes.addEventListener('change', function () {
      verRedes = casillaRedes.checked;
      try { window.localStorage.setItem(VER_REDES, verRedes ? '1' : '0'); } catch (e) { /* solo esta vez */ }
      aplicaRedes();
      if (!cy) { return; }
      var pulsado = cy.elements(':selected');
      if (pulsado.nonempty() && pulsado.hasClass('sin-redes')) { pulsado.unselect(); oculta(); }
      if (nivel === 'l') { cy.fit(undefined, 30); }
    });
  }

  // lo que ven las extensiones (mapa-buscar.js, cargado detrás): x.estilo(c) da sus reglas; x.datos, x.zoom, x.red y
  // x.escape, lo que hacen en cada aviso (escape: true si lo ha atendido). Lo demás, para leer el mapa y moverse
  window.inventarioMapa = {
    extiende: function (x) {
      extensiones.push(x);
      // si el mapa ya ha arrancado (la fuente de los iconos ya estaba), sus reglas y su arranque, ahora
      if (cy) {
        cy.style(estilo(colores()));
        if (typeof x.arranca === 'function') { x.arranca(); }
      }
    },
    cy: function () { return cy; },
    nivel: function () { return nivel; },
    umbrales: function () { return umbrales; },
    consulta: function () { return consulta; },
    resaltada: function () { return resaltada; },
    resalta: resalta,
    colores: colores,
    pinta: pinta,
    // el mapa con ese zoom y ese desplazamiento ({zoom, pan}), ya con su nivel y con lo de lejos de su tamaño (sin
    // esperar a que se pare el zoom)
    mira: function (vista) {
      if (!cy) { return; }
      var antes = nivel;
      cy.viewport(vista);
      aplicaNivel(nivelDe(cy.zoom()));
      if (nivel === antes) {
        letraDeLejos();
        tallaRedes();
      }
    }
  };

  // el icono de cada nodo es un carácter de Tabler Icons: se espera a tener la fuente
  if (document.fonts && document.fonts.load) {
    document.fonts.load('76px "tabler-icons"').then(arranca, arranca);
  } else {
    arranca();
  }
})();
