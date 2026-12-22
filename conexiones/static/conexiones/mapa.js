/* Mapa de la red (conexiones/mapa.py), con Cytoscape.js (solo su núcleo) y cargado con src (sin JavaScript en línea).
   - Pide los datos a la dirección de data-datos (JSON: los elementos ya colocados, los niveles y las cifras) y los
     dibuja con sus posiciones: aquí no se calcula ninguna colocación.
   - Tres niveles por el zoom (los umbrales llegan con los datos: NIVELES de mapa.py): cada elemento dice en cuáles se
     ve (data.niveles: l, m, n) y al cruzar un umbral solo se enseña y se oculta (una clase), sin mover nada; lo que
     aparece entra con un fundido corto (lo demás cambia sin animar: con miles de elementos, animar cuesta). El cambio
     espera a que el zoom se pare un momento.
   - Al pulsar algo, el panel de la derecha dice sus datos y enlaza a su ficha: todo con textContent, nunca como HTML.
   - Las redes (sus píldoras y sus líneas de nivel 3) llegan siempre, pero solo se ven con la casilla «Ver redes»
     (una clase; la casilla se recuerda en este navegador). Si de lejos no caben (redes_caben), solo salen en el medio
     y de cerca, y de lejos se dice. En el medio y de cerca, cada línea lleva junto a su máquina el nombre de su red.
     El desplegable «Redes» (y las redes del panel de una máquina) resalta lo que tiene una IP en una (data.redes: lo
     que se resalta en cada nivel), atenúa lo demás y deja solo las líneas de esa red; va en la dirección (?red=) como
     los filtros, pero no vuelve a pedir los datos. Solo se cambia lo que se ve y cambia (lo oculto, al aparecer).
   - Los filtros vuelven a pedir los datos (y cambian la dirección); cada pocos minutos se vuelven a leer solos sin
     cambiar el zoom ni lo que se mira.
   - Tema claro y oscuro: los colores salen de las variables de Tabler y se cambian al cambiar el tema. Los iconos de
     los nodos (su figura: el icono de la máquina o el logo de su plataforma, y sus insignias), pintados una vez en un
     canvas con los trazos que llegan con los datos (dibujos); los iconos propios que no vienen dibujados, con la
     fuente de Tabler Icons. Debajo del mapa, la leyenda de lo que sale (los iconos, las plataformas, los sistemas y
     los fabricantes), también con los datos.
   - Otros scripts del mapa (el buscador: mapa-buscar.js) se enganchan con window.inventarioMapa.extiende: ponen sus
     reglas de estilo y se les avisa al llegar los datos, al pararse el zoom, al cambiar de tamaño el mapa, al elegir
     una red, al cambiar «Ver redes» y con Esc. */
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
  // y si caben de lejos (redes_caben: si no, de lejos no salen)
  var verRedes = false, redes = [], caben = true;
  var resaltada = new URLSearchParams(window.location.search).get('red') || '';
  try { verRedes = window.localStorage.getItem(VER_REDES) === '1'; } catch (e) { verRedes = false; }
  // las extensiones (window.inventarioMapa, al final): sus reglas de estilo y lo que hacen en cada aviso
  var extensiones = [];
  function avisa(que) {
    var atendido = false;
    extensiones.forEach(function (x) { if (typeof x[que] === 'function' && x[que]()) { atendido = true; } });
    return atendido;
  }

  // ---------------------------------------------------------------------------------------------- colores
  // el color de una variable de Tabler, en rgb(): Tabler las da en oklch() y en light-dark() (el de claro o el de
  // oscuro), y Cytoscape no los entiende (pinta de gris lo de colores y de negro el fondo de los nombres), ni mezcla.
  // El navegador lo resuelve en un elemento de la página (con su tema) y lo pasa a rgb al pintarlo en un canvas. Sin
  // la variable, o si el canvas no lo entiende, defecto. El elemento, «testigo»: «muestra» es la función que enseña el
  // panel de lo pulsado (con el mismo nombre, esta variable la tapaba y pulsar algo fallaba)
  var testigo = null, pixel = null;
  function variable(nombre, defecto) {
    if (!getComputedStyle(document.body).getPropertyValue(nombre).trim()) { return defecto; }
    if (!testigo) {
      testigo = document.createElement('span');
      testigo.setAttribute('aria-hidden', 'true');
      pixel = document.createElement('canvas').getContext('2d', {willReadFrequently: true});
    }
    if (!testigo.isConnected) { document.body.appendChild(testigo); }
    testigo.style.color = 'var(' + nombre + ')';
    pixel.fillStyle = '#010203';
    pixel.fillStyle = getComputedStyle(testigo).color;
    if (pixel.fillStyle === '#010203') { return defecto; }
    pixel.clearRect(0, 0, 1, 1);
    pixel.fillRect(0, 0, 1, 1);
    var p = pixel.getImageData(0, 0, 1, 1).data;
    return p[3] === 255 ? 'rgb(' + p[0] + ', ' + p[1] + ', ' + p[2] + ')'
      : 'rgba(' + p[0] + ', ' + p[1] + ', ' + p[2] + ', ' + (p[3] / 255).toFixed(3) + ')';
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
  // La figura de una máquina (data.figura, de conexiones/simbolos.py: «grande|izquierda|derecha|iniciales»): en medio,
  // el icono de su categoría o el logo de su plataforma; arriba a la izquierda, una insignia con el icono de la máquina
  // (si en medio va su plataforma) o con el logo de su sistema operativo; arriba a la derecha, la de su fabricante (su
  // logo o sus iniciales). Los trazos de cada dibujo llegan una vez con los datos (dibujos: los de Tabler, de líneas;
  // los de Simple Icons, de relleno, con el color de su marca para cada tema) y se pintan con Path2D. Un icono que no
  // llega dibujado (el propio de una categoría), con su carácter de Tabler Icons (lo dice su ::before).
  // La figura va en capas (data.img: hasta CAPAS imágenes, una encima de otra): lo de en medio, los aros de sus
  // insignias (del color del nodo) y lo de dentro de cada insignia, cada cosa en su imagen, compartida por todos los
  // nodos que la llevan. Así hay una imagen por icono, por sistema y por fabricante (de cada tema; lo que no tiene el
  // color de su marca, también de cada color), unas pocas de aros por color, y no una por combinación: con cien
  // fabricantes y diez sistemas, unas decenas.
  // Cada capa se pinta una vez en un canvas, en una dirección corta (blob:, unos 60 caracteres) y no en data: (miles):
  // Cytoscape recorre letra a letra el valor de cada propiedad cada vez que calcula el estilo de un elemento (para su
  // caché), y con la imagen en data: calcular el de un nodo tardaba unas seis veces más (la Content-Security-Policy
  // deja blob: en img-src). Cada capa es AMPLIA veces el nodo, centrada: las insignias montan sobre su borde (se
  // pintan encima de él: background-image-containment over).
  var AMPLIA = 1.4, LIENZO = 168, CAPAS = 4;
  var NODO = LIENZO / AMPLIA;               // el nodo, en px del lienzo
  var GRANDE = 0.66, INSIGNIA = 0.23;       // el icono de en medio y el radio de una insignia, en veces el nodo
  var ROTULO = 0.92, PILDORA = 3;           // un rótulo en medio (en veces el nodo) y su píldora (en veces el radio)
  var caracteres = {}, imagenes = {}, dibujos = {};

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

  // el color de un dibujo: el de su marca en este tema o, sin marca (los iconos de Tabler), el que se le da
  function colorDe(nombre, color, c) {
    var d = dibujos[nombre];
    return (d && (c.oscuro ? d.o : d.c)) ? '#' + (c.oscuro ? d.o : d.c) : color;
  }

  // un dibujo centrado en (x, y), de lado px: los de Tabler (líneas de 2 en 24) dejan su margen; los logos de Simple
  // Icons llenan su cuadro y van un poco más pequeños, para que se vean del mismo tamaño; un rótulo (d.f: su franja,
  // y y alto en el cuadro de 24), con su franja centrada en (x, y) y todo su ancho en lado
  function dibuja(ctx, nombre, x, y, lado, color, c, rotulo) {
    var d = dibujos[nombre];
    ctx.save();
    if (rotulo && d && d.f) {
      ctx.translate(x - lado / 2, y - (d.f[0] + d.f[1] / 2) * lado / 24);
      ctx.scale(lado / 24, lado / 24);
      ctx.fillStyle = colorDe(nombre, color, c);
      d.d.forEach(function (trazo) { ctx.fill(new Path2D(trazo)); });
      ctx.restore();
      return;
    }
    if (!d) {
      ctx.fillStyle = color;
      ctx.font = Math.round(lado * 1.15) + 'px "tabler-icons"';
      ctx.textAlign = 'center';
      ctx.textBaseline = 'middle';
      ctx.fillText(caracter(nombre || 'ti-point'), x, y + lado * 0.03);
      ctx.restore();
      return;
    }
    var talla = d.r ? lado * 0.82 : lado;
    ctx.translate(x - talla / 2, y - talla / 2);
    ctx.scale(talla / 24, talla / 24);
    color = colorDe(nombre, color, c);
    d.d.forEach(function (trazo) {
      var camino = new Path2D(trazo);
      if (d.r) {
        ctx.fillStyle = color;
        ctx.fill(camino);
      } else {
        ctx.strokeStyle = color;
        ctx.lineWidth = 2;
        ctx.lineCap = ctx.lineJoin = 'round';
        ctx.stroke(camino);
      }
    });
    ctx.restore();
  }

  // una insignia: un círculo del fondo con un aro del color del nodo y, dentro, un dibujo o unas iniciales; un rótulo,
  // en una píldora con el borde derecho donde el del círculo. Su forma: 'p' (la píldora), 'o' (un círculo) o 'g' (un
  // círculo gris, el de unas iniciales). Van en dos capas: el aro, del color del nodo, y lo de dentro, del de su marca
  // (o, sin marca, del nodo) o del de la letra: así lo de dentro de cada logo es uno para todos los tipos de máquina
  function forma(nombre, pildora) {
    return pildora && dibujos[nombre] && dibujos[nombre].f ? 'p' : (nombre ? 'o' : 'g');
  }

  function aro(ctx, x, y, r, color, c, cual) {
    var ancho = r * PILDORA, alto = r * 1.6;
    ctx.save();
    ctx.beginPath();
    if (cual === 'p') {
      ctx.roundRect(x + r - ancho, y - alto / 2, ancho, alto, alto / 2);
    } else {
      ctx.arc(x, y, r, 0, 2 * Math.PI);
    }
    ctx.fillStyle = cual === 'g' ? mezcla(c.suave, c.fondo, c.oscuro ? 0.3 : 0.16) : c.fondo;
    ctx.fill();
    ctx.lineWidth = NODO * 0.034;
    ctx.strokeStyle = color;
    ctx.stroke();
    ctx.restore();
  }

  function dentro(ctx, x, y, r, color, c, nombre, letras, cual) {
    var d = dibujos[nombre], ancho = r * PILDORA;
    if (cual === 'p') {
      dibuja(ctx, nombre, x + r - ancho / 2, y, ancho - r * 0.8, color, c, true);
    } else if (nombre) {
      dibuja(ctx, nombre, x, y, r * (d && d.r ? 1.36 : 1.42), color, c);
    } else {
      ctx.save();
      ctx.fillStyle = c.texto;
      ctx.font = '700 ' + Math.round(r * [1.15, 1.15, 0.92, 0.72][Math.min(letras.length, 3)]) + 'px ' + c.letra;
      ctx.textAlign = 'center';
      ctx.textBaseline = 'middle';
      ctx.fillText(letras, x, y + r * 0.06);
      ctx.restore();
    }
  }

  // una capa de una figura (su clave, con el color y el tema): la que ya hay o, la primera vez, pintada en un canvas
  function capa(clave, color, c, pinta) {
    clave += '|' + color + '|' + (c.oscuro ? 'o' : 'c');
    if (!(clave in imagenes)) {
      var lienzo = document.createElement('canvas');
      lienzo.width = lienzo.height = LIENZO;
      pinta(lienzo.getContext('2d'));
      imagenes[clave] = enBlob(lienzo.toDataURL('image/png'));
    }
    return imagenes[clave];
  }

  // las capas de la figura de un nodo (sin figura: su icono), con el color de su tipo: lo de en medio y, encima, los
  // aros de sus insignias y lo de dentro de la de la izquierda y de la de la derecha, si las lleva. La clave de cada
  // una, con el color con el que se pinta (colorDe: el de su marca, si lo tiene), no con el del nodo
  function imagen(datos, color, c) {
    var partes = (datos.figura || (datos.icono || 'ti-point') + '|||').split('|');
    var medio = LIENZO / 2, r = NODO * INSIGNIA, esquina = NODO / 2 - r * 0.45;
    var izq = partes[1] ? 'o' : '', der = partes[2] || partes[3] ? forma(partes[2], true) : '';
    var capas = [capa('g|' + partes[0], colorDe(partes[0], color, c), c, function (ctx) {
      var rotulo = dibujos[partes[0]] && dibujos[partes[0]].f;
      dibuja(ctx, partes[0], medio, medio, NODO * (rotulo ? ROTULO : GRANDE), color, c, true);
    })];
    if (izq || der) {
      capas.push(capa('a|' + izq + '|' + der, color, c, function (ctx) {
        if (izq) { aro(ctx, medio - esquina, medio - esquina, r, color, c, izq); }
        if (der) { aro(ctx, medio + esquina, medio - esquina, r, color, c, der); }
      }));
    }
    if (izq) {
      capas.push(capa('i|' + partes[1], colorDe(partes[1], color, c), c, function (ctx) {
        dentro(ctx, medio - esquina, medio - esquina, r, color, c, partes[1], '', izq);
      }));
    }
    if (der) {
      // unas iniciales, del color de la letra (el del tema): sin color en su clave
      capas.push(capa('d|' + partes[2] + '|' + partes[3], partes[2] ? colorDe(partes[2], color, c) : '', c,
                      function (ctx) {
                        dentro(ctx, medio + esquina, medio - esquina, r, color, c, partes[2], partes[3], der);
                      }));
    }
    return capas;
  }

  // las propiedades de la imagen de un nodo: sus capas (data.img), cada una centrada, de AMPLIA veces el nodo (o de
  // tamano: '144%', o en px para el hexágono, más ancho que alto) y encima de su borde. Cytoscape pide cada propiedad
  // de las capas una vez por capa: si no, las que no son la primera irían con las de por defecto
  function porCapa(valor) {
    var lista = [];
    for (var i = 0; i < CAPAS; i++) { lista.push(valor); }
    return lista;
  }

  function tallaFondo(tamano) {
    return {'background-width': porCapa(tamano), 'background-height': porCapa(tamano)};
  }

  function fondo(tamano) {
    return Object.assign({'background-image': 'data(img)', 'background-fit': porCapa('none'),
                          'background-clip': porCapa('none'), 'background-image-containment': porCapa('over')},
                         tallaFondo(tamano || AMPLIA * 100 + '%'));
  }

  // una imagen en data: como blob: (la misma imagen; si el navegador no puede, se queda en data:)
  function enBlob(datos) {
    try {
      var bin = window.atob(datos.slice(datos.indexOf(',') + 1)), bytes = new Uint8Array(bin.length);
      for (var i = 0; i < bin.length; i++) { bytes[i] = bin.charCodeAt(i); }
      return URL.createObjectURL(new Blob([bytes], {type: 'image/png'}));
    } catch (e) {
      return datos;
    }
  }

  // un color mezclado con otro (t: cuánto del primero), para el fondo de las píldoras de las redes y de sus nombres en
  // las líneas: opaco, así las líneas que pasan por detrás no lo cruzan. Con un color que no se entiende, el segundo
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

  // dónde va el nombre de la red en una línea de nivel 3 (en el medio y de cerca): de una máquina, en la línea encima
  // de ella, uno encima de otro (data.orden; el primero cabe entre ella y lo de encima); de un recuadro (en el medio),
  // dentro, en su franja de arriba, de la esquina de la derecha hacia la izquierda (data.largo: el más largo, en
  // letras). Su letra: LETRA_NOMBRE (de cerca) o LETRA_NOMBRE_MEDIO
  var LETRA_NOMBRE = 11, LETRA_NOMBRE_MEDIO = 15;
  function sitioDelNombre(datos) {
    var k = datos.orden || 0;
    if (datos.niveles !== 'm') {
      datos.desfase = 18 + 22 * k;
    } else if (String(datos.source).charAt(0) !== 'u') {
      datos.desfase = 14 + 28 * k;
    } else {
      var ancho = 0.62 * LETRA_NOMBRE_MEDIO * (datos.largo || 18) + 10;
      datos.desfase = 0;
      datos.margenX = -Math.round(10 + ancho / 2 + k * (ancho + 8));
      datos.margenY = 15;
    }
  }

  // los colores de cada elemento, en sus datos (el estilo los lee de ahí)
  function pinta(datos, c) {
    if (datos.tipo === 'segmento' || datos.tipo === 'l3') {
      datos.colorSeg = colorDeRed(c, datos.color);
      datos.colorFondo = mezcla(datos.colorSeg, c.fondo, c.oscuro ? 0.28 : 0.14);
      if (datos.tipo === 'l3' && datos.red) { sitioDelNombre(datos); }
    } else if (/^(maquina|grupo|lejano|sacada)$/.test(datos.tipo)) {
      datos.colorBorde = c.tipos[datos.color] || c.tipos.otro;
      datos.img = imagen(datos, datos.colorBorde, c);
      if (datos.tipo === 'lejano' && !datos.halo) { datos.halo = 10; }
    }
    return datos;
  }

  // ---------------------------------------------------------------------------------------------- estilo
  function estilo(c) {
    return [
      {selector: 'node', style: {label: '', 'font-family': c.letra, color: c.texto, 'min-zoomed-font-size': 7}},
      {selector: 'edge', style: {'curve-style': 'straight', width: 1.5, 'line-color': c.suave, 'font-family': c.letra,
                                 color: c.suave, 'min-zoomed-font-size': 7}},
      // el fundido, solo en lo que aparece al cambiar de nivel (atenuar o resaltar miles de cosas, sin animar)
      {selector: '.fundido', style: {'transition-property': 'opacity', 'transition-duration': '0.18s'}},
      // sin «Ver redes», las redes; con una resaltada, las líneas de las demás
      {selector: '.oculto, .sin-redes, .otra-red', style: {display: 'none'}},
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
      {selector: 'node.maquina, node.grupo', style: Object.assign({
        shape: 'round-rectangle', width: 46, height: 46, 'background-color': c.fondo, 'border-width': 2,
        'border-color': 'data(colorBorde)', 'bounds-expansion': 10, label: 'data(etiqueta)',
        'text-wrap': 'wrap', 'text-max-width': 182, 'text-valign': 'bottom',
        'text-halign': 'center', 'text-margin-y': 5, 'font-size': 14, 'line-height': 1.25,
        'text-background-color': c.fondo, 'text-background-opacity': 0.8, 'text-background-padding': 1,
        'text-background-shape': 'round-rectangle'}, fondo())},
      // de lejos, las pasarelas y los hipervisores: su tamaño y su letra los pone letraDeLejos
      {selector: 'node.lejano', style: Object.assign({
        shape: 'round-rectangle', width: 46, height: 46, 'background-color': c.fondo, 'border-width': 3,
        'border-color': 'data(colorBorde)', 'bounds-expansion': 10, label: 'data(etiqueta)',
        'text-wrap': 'wrap', 'text-max-width': 'data(ancho)', 'text-valign': 'bottom', 'text-halign': 'center',
        'font-size': 14, 'font-weight': 600, 'line-height': 1.2, 'min-zoomed-font-size': 4,
        'text-background-color': c.fondo, 'text-background-opacity': 0.85, 'text-background-padding': 1,
        'text-background-shape': 'round-rectangle'}, fondo())},
      {selector: 'node.lejano.de-red', style: {shape: 'round-hexagon'}},
      {selector: 'node.lejano.hipervisor', style: {'border-style': 'double', 'border-width': 6}},
      {selector: 'node.maquina.mv', style: {width: 38, height: 38, 'font-size': 13, 'text-max-width': 168,
                                            'bounds-expansion': 8}},
      // el hexágono es más ancho que alto: la imagen, cuadrada (en px, del alto)
      {selector: 'node.maquina.de-red', style: Object.assign({shape: 'round-hexagon', width: 52, 'border-width': 3},
                                                             tallaFondo(46 * AMPLIA))},
      {selector: 'node.maquina.apagada', style: {'border-style': 'dashed', opacity: 0.65}},
      {selector: 'node.maquina.averiada', style: {'border-color': c.peligro}},
      {selector: 'node.grupo', style: {width: 58, height: 58, 'border-width': 7, 'border-style': 'double',
                                       'font-size': 15, 'font-weight': 600, 'bounds-expansion': 13}},
      {selector: 'node.maquina.medio', style: {width: 54, height: 54, 'font-size': 17, 'text-max-width': 236,
                                               'bounds-expansion': 12}},
      {selector: 'node.maquina.de-red.medio', style: Object.assign({width: 60}, tallaFondo(54 * AMPLIA))},
      {selector: 'node.grupo.medio', style: {width: 66, height: 66, 'font-size': 18, 'bounds-expansion': 15}},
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
      // nivel 3: finas, discontinuas, claras (la línea: su nombre, no) y del color de su red
      {selector: 'edge.l3', style: {'line-style': 'dashed', 'line-color': 'data(colorSeg)',
                                    'line-dash-pattern': [6, 6], width: 1.2, 'line-opacity': 0.4}},
      // de lejos: de cada pasarela, algo más gruesa; de cada ubicación (lo demás que tiene), más clara
      {selector: 'edge.l3.lejos', style: {width: 'mapData(n, 1, 40, 2.5, 6)', 'line-dash-pattern': [12, 10],
                                          'line-opacity': 0.35}},
      {selector: 'edge.l3.lejos.pasarela', style: {width: 5, 'line-dash-pattern': [14, 10], 'line-opacity': 0.6}},
      {selector: 'edge.l3.medio', style: {width: 'mapData(n, 1, 20, 1.5, 4)', 'line-opacity': 0.5}},
      {selector: 'edge.l3.medio.recuadro', style: {'line-opacity': 0.35}},
      {selector: 'edge.l3.cerca', style: {width: 1, 'line-opacity': 0.3}},
      // en el medio y de cerca, el nombre de su red junto a lo que sale (uno encima de otro: data.desfase), en una
      // etiqueta de su color: así se sabe a qué red va aunque su píldora quede fuera de la pantalla. De lo que va a
      // muchas, solo al pulsarlo
      {selector: 'edge.l3.medio, edge.l3.cerca', style: {
        'source-label': 'data(red)', 'source-text-offset': 'data(desfase)', 'source-text-rotation': 'none',
        'font-size': LETRA_NOMBRE, 'font-weight': 700, color: c.texto, 'text-background-color': 'data(colorFondo)',
        'text-background-opacity': 1, 'text-background-padding': 2, 'text-background-shape': 'round-rectangle',
        'text-border-width': 1, 'text-border-color': 'data(colorSeg)', 'text-border-opacity': 1}},
      {selector: 'edge.l3.medio', style: {'font-size': LETRA_NOMBRE_MEDIO}},
      // la de un recuadro sale de su esquina de arriba a la derecha (su nombre va arriba en el centro)
      {selector: 'edge.l3.medio.recuadro', style: {'source-endpoint': '50% -50%',
                                                   'source-text-margin-x': 'data(margenX)',
                                                   'source-text-margin-y': 'data(margenY)'}},
      {selector: 'edge.l3.muchas', style: {'source-label': ''}},
      {selector: 'edge.l3.muchas.vecina', style: {'source-label': 'data(red)'}},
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
      {selector: 'edge.l3.resaltada', style: {'line-opacity': 0.85}},
      {selector: '.entra', style: {opacity: 0}},
      {selector: ':selected', style: {'overlay-color': c.primario, 'overlay-opacity': 0.2, 'overlay-padding': 6}},
      {selector: 'edge.vecina', style: {opacity: 1, 'line-opacity': 1, width: 3, 'z-index': 10}}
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

  // solo cambia lo que cambia de un nivel a otro (lo que se ve en los dos no se toca; una clase que no cambia, no se
  // vuelve a poner: Cytoscape repinta todo a lo que se le pone); lo que entra, con un fundido si no es mucho, y con
  // lo de la red resaltada (a lo oculto no se le pone)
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
      if (!antes || (antes === 'l') !== (nuevo === 'l')) {
        cy.nodes('.sede, .ubicacion.arriba, .segmento').toggleClass('lejos', nuevo === 'l');
      }
      // en medio hay sitio (lo de cerca está oculto): los nodos y sus nombres, más grandes
      if (!antes || (antes === 'm') !== (nuevo === 'm')) {
        porNivel.m.nodes('.maquina, .grupo, .insignia, .caja').toggleClass('medio', nuevo === 'm');
      }
      marca(verRedes ? entran : entran.not('.segmento, .l3'));
      if (funde) { entran.addClass('entra fundido'); }
    });
    if (funde) {
      window.requestAnimationFrame(function () { entran.removeClass('entra'); });
      window.setTimeout(function () { entran.removeClass('fundido'); }, 250);
    }
    letraDeLejos();
    tallaRedes();
    avisoRedes();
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
  // con el zoom y el nivel de la última vez, nada que cambiar (al parar el zoom, al ir a una vista y al cambiar de
  // nivel se pide más de una vez); con datos nuevos, otra vez
  var letraPuesta = '';
  function letraDeLejos() {
    var lejos = nivel === 'l', z = cy.zoom();
    if ((lejos ? 'l' + z : nivel) === letraPuesta) { return; }
    letraPuesta = lejos ? 'l' + z : nivel;
    cy.batch(function () {
      cy.nodes('.sede, .resumen').forEach(function (n) {
        if (!lejos) { n.removeStyle('font-size'); return; }
        n.style('font-size', Math.min(n.data('tope') || 60, LETRA_LEJOS / z));
      });
      if (!lejos) { return; }
      porNivel.l.nodes('.lejano').forEach(function (n) {
        var lado = Math.min(n.data('tope') || 46, LADO_LEJOS / z);
        n.style({width: lado, height: lado, 'font-size': Math.min(lado * 0.42, (LETRA_LEJOS - 1) / z),
                 'bounds-expansion': lado * 0.22});
        // un dato, solo si cambia: cambiarlo vuelve a calcular todo su estilo (y el de las ubicaciones de encima)
        var halo = Math.round(lado * 0.22);
        if (n.data('halo') !== halo) { n.data('halo', halo); }
      });
    });
  }

  // la píldora de una red con ese zoom, de lejos (clave l) o no (n): su letra, la de LETRA_LEJOS px en la pantalla
  // (de cerca, como poco la suya: data.letra), sin pasar de la que cabe en su hueco (data.tope); y con ella su tamaño
  // (data.forma: ancho y alto en veces su letra; de lejos, con una línea)
  function talla(n, z, clave) {
    var forma = (n.data('forma') || {})[clave] || [12, 2.2];
    var tope = (n.data('tope') || {})[clave] || 40;
    var letra = Math.min(tope, Math.max(clave === 'l' ? 0 : n.data('letra') || 15, LETRA_LEJOS / z));
    return {letra: letra, ancho: letra * forma[0], alto: letra * forma[1]};
  }

  // las píldoras de las redes (si se ven), con el zoom de ahora
  function tallaRedes() {
    if (!cy || !verRedes) { return; }
    var clave = nivel === 'l' ? 'l' : 'n', z = cy.zoom();
    cy.batch(function () {
      cy.nodes('.segmento').forEach(function (n) {
        var t = talla(n, z, clave);
        n.style({'font-size': t.letra, width: t.ancho, height: t.alto, 'corner-radius': t.alto / 2});
      });
    });
  }

  // «Ver redes» con redes que de lejos no caben: de lejos no salen, y se dice encima del mapa
  function avisoRedes() {
    var aviso = document.getElementById('mapa-redes-aviso');
    if (!aviso) { return; }
    var sale = verRedes && !caben && nivel === 'l' && redes.length > 0;
    aviso.hidden = !sale;
    if (sale) {
      aviso.textContent = 'De lejos no caben las ' + redes.length + ' redes: se dibujan al acercarse (Medio o ' +
        'Cerca).' + (resaltada ? '' : ' Para ver las máquinas de una, elígela en «Redes».');
    }
  }

  // el zoom y el desplazamiento ({zoom, pan}) para ver todo el mapa, con ALREDEDOR px alrededor, sin mirar el zoom de
  // ahora: así, «ver todo» o buscar dos veces lo mismo deja el mapa igual. Lo que se dibuja de lejos, desde el nivel
  // que sea: las sedes, por sus esquinas (dos nodos fijos, Salida.esquinas en mapa.py) y no por su recuadro ni su
  // nombre, que cambian con el zoom; y con «Ver redes», las redes que se ven de lejos (sin las que de lejos no caben,
  // aunque se vean en el medio o de cerca: de lejos quedaría un hueco encima). Cada red, del tamaño que tendrá con ese
  // zoom (talla), que depende de él: primero, del más grande, y otra vez con el zoom que sale, hasta que no cambia (si
  // sale el medio, lo mismo con su tamaño allí). Arriba, sitio para el nombre de las sedes (de lejos, de un tamaño fijo
  // en la pantalla; si no, el suyo)
  var ALREDEDOR = 30, NOMBRE_SEDE = 20;
  function todoElMapa() {
    var sedes = {x1: Infinity, y1: Infinity, x2: -Infinity, y2: -Infinity}, letra = 0, pildoras = [];
    function junta(c, x1, y1, x2, y2) {
      return {x1: Math.min(c.x1, x1), y1: Math.min(c.y1, y1), x2: Math.max(c.x2, x2), y2: Math.max(c.y2, y2)};
    }
    cy.nodes('.sede').forEach(function (n) {
      var a = cy.getElementById(n.id() + '-a'), b = cy.getElementById(n.id() + '-b');
      if (a.empty() || b.empty()) { return; }
      var p = a.position(), q = b.position();
      sedes = junta(sedes, Math.min(p.x, q.x), Math.min(p.y, q.y), Math.max(p.x, q.x), Math.max(p.y, q.y));
      letra = Math.max(letra, n.data('letra') || 0);
    });
    if (verRedes) {
      cy.nodes('.segmento').forEach(function (n) {
        if ((n.data('niveles') || '').indexOf('l') >= 0) { pildoras.push(n); }
      });
    }
    var ancho = cy.width(), alto = cy.height();
    function ve(c, arriba, y1) {
      var z = Math.min((ancho - 2 * ALREDEDOR) / Math.max(1, c.x2 - c.x1),
                       (alto - ALREDEDOR - arriba) / Math.max(1, c.y2 - y1));
      z = Math.max(cy.minZoom(), Math.min(cy.maxZoom(), z));
      return {zoom: z, pan: {x: (ancho - (c.x2 - c.x1) * z) / 2 - c.x1 * z,
                             y: arriba + (alto - ALREDEDOR - arriba - (c.y2 - y1) * z) / 2 - y1 * z}};
    }
    // con las redes del tamaño que tienen con el zoom z
    function conZoom(z, clave) {
      var c = sedes;
      pildoras.forEach(function (n) {
        var t = talla(n, z, clave), p = n.position();
        c = junta(c, p.x - t.ancho / 2, p.y - t.alto / 2, p.x + t.ancho / 2, p.y + t.alto / 2);
      });
      if (!isFinite(c.x1)) { return null; }
      var vista = ve(c, ALREDEDOR + NOMBRE_SEDE, c.y1);
      // si no es de lejos, el nombre de las sedes es de su tamaño en el mapa (el de data.letra)
      if (vista.zoom >= umbrales.medio && letra) { vista = ve(c, ALREDEDOR, c.y1 - letra * 1.3 - 8); }
      return vista;
    }
    // desde el zoom más pequeño del nivel (las redes, de su tamaño más grande) el zoom solo crece: hasta que se para
    function desde(z, clave) {
      var vista = conZoom(z, clave);
      for (var i = 0; vista && i < 20; i++) {
        var otra = conZoom(vista.zoom, clave);
        if (otra.zoom - vista.zoom <= vista.zoom * 1e-9) { return otra; }
        vista = otra;
      }
      return vista;
    }
    var vista = desde(0, 'l');
    if (vista && vista.zoom >= umbrales.medio) { vista = desde(umbrales.medio, 'n'); }
    return vista;
  }

  // ver todo el mapa (todoElMapa)
  function ajusta() {
    var vista = todoElMapa();
    if (vista) { cy.viewport(vista); }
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
      fila(dl, 'Plataforma', info.plataforma);
      fila(dl, 'Sistema operativo', info.sistema);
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

  function maquinas(n) { return n === 1 ? '1 máquina' : n + ' máquinas'; }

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
      n.textContent = maquinas(equipos);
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

  // «Ver redes»: sus píldoras y sus líneas, o nada de ellas (y lo mismo en la leyenda); lo que aparece, con lo de la
  // red resaltada
  function aplicaRedes() {
    var casilla = document.getElementById('mapa-ver-redes');
    if (casilla) { casilla.checked = verRedes; }
    document.querySelectorAll('[data-mapa-con-redes]').forEach(function (el) { el.hidden = !verRedes; });
    avisoRedes();
    if (!cy) { return; }
    cy.batch(function () {
      var suyas = cy.elements('.segmento, .l3');
      suyas.toggleClass('sin-redes', !verRedes);
      if (verRedes && nivel) { marca(suyas.intersection(porNivel[nivel])); }
    });
    tallaRedes();
  }

  // lo que pide la red resaltada (deseo): sus cosas (data.redes[].resalta, en todos los niveles: su nodo id), su red
  // y sus líneas, con su halo; los cables entre dos de ellas, como están; las líneas de las demás redes, ocultas; lo
  // demás, atenuado
  var deseo = null;
  var ATENUABLES = {maquina: true, grupo: true, lejano: true, insignia: true, resumen: true, segmento: true,
                    ubicacion: true};

  function calculaDeseo(red) {
    if (!cy || !red) { deseo = null; return; }
    var suyos = {};
    red.resalta.forEach(function (i) { suyos[i] = true; });
    suyos[red.id] = true;
    cy.getElementById(red.id).connectedEdges().forEach(function (e) { suyos[e.id()] = true; });
    deseo = {suyos: suyos, color: colorDeRed(colores(), red.color)};
  }

  function quiere(e) {
    var d = e.data(), q = {resaltada: false, tenue: false, 'otra-red': false};
    if (!deseo) { return q; }
    if (deseo.suyos[d.id]) {
      q.resaltada = true;
    } else if (d.tipo === 'l3') {
      q['otra-red'] = true;
    } else if (d.tipo === 'l2') {
      q.tenue = !(deseo.suyos[d.source] && deseo.suyos[d.target]);
    } else {
      q.tenue = !!ATENUABLES[d.tipo];
    }
    return q;
  }

  // las clases del resaltado en unos elementos, solo en los que no las tienen ya como deben (cada clase que se pone
  // o se quita hace que Cytoscape vuelva a calcular el estilo del elemento: con miles, se nota)
  var CLASES_RESALTE = ['resaltada', 'tenue', 'otra-red'];
  function marca(eles) {
    if (!eles || eles.empty()) { return; }
    var poner = {}, quitar = {}, color = deseo ? deseo.color : null;
    CLASES_RESALTE.forEach(function (c) { poner[c] = []; quitar[c] = []; });
    eles.forEach(function (e) {
      var q = quiere(e);
      CLASES_RESALTE.forEach(function (c) {
        var tiene = e.hasClass(c);
        if (q[c] && !tiene) { poner[c].push(e); } else if (!q[c] && tiene) { quitar[c].push(e); }
      });
      if (q.resaltada && e.data('colorRes') !== color) { e.data('colorRes', color); }
    });
    cy.batch(function () {
      CLASES_RESALTE.forEach(function (c) {
        if (quitar[c].length) { cy.collection(quitar[c]).removeClass(c); }
        if (poner[c].length) { cy.collection(poner[c]).addClass(c); }
      });
    });
  }

  // lo que se ve ahora (en este nivel y, sin «Ver redes», sin las redes): a lo demás se le pone al aparecer
  function visibles() {
    if (!nivel || !porNivel[nivel]) { return cy.elements(); }
    return verRedes ? porNivel[nivel] : porNivel[nivel].not('.segmento, .l3');
  }

  // la red resaltada: en el lienzo, lo que se ve; el texto de encima del mapa, el desplegable y la dirección
  function aplicaResalte() {
    var red = resaltada ? redPorPk(resaltada) : null;
    if (cy) {
      calculaDeseo(red);
      cy.batch(function () { marca(visibles()); });
    }
    var aviso = document.getElementById('mapa-resalte');
    if (aviso) {
      var punto = document.getElementById('mapa-resalte-color');
      var texto = document.getElementById('mapa-resalte-texto');
      var detalle = document.getElementById('mapa-resalte-detalle');
      aviso.hidden = !resaltada;
      punto.hidden = !red;
      if (red) {
        punto.className = 'inv-mapa-color inv-red-' + (red.color % 10);
        texto.textContent = red.texto + (red.descripcion ? ' · ' + red.descripcion : '');
        detalle.textContent = '— ' + maquinas(red.equipos);
      } else {
        texto.textContent = 'La red pedida no tiene máquinas en el mapa' + (consulta ? ' con estos filtros' : '') + '.';
        detalle.textContent = '';
      }
    }
    var boton = document.getElementById('mapa-redes-texto');
    if (boton) {
      boton.textContent = red ? red.texto : 'Redes';
      var color = document.getElementById('mapa-redes-color');
      color.hidden = !red;
      if (red) { color.className = 'inv-mapa-color inv-red-' + (red.color % 10); }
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
    avisoRedes();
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

  // ---------------------------------------------------------------------------------------------- la leyenda
  // de los iconos: lo que sale en el mapa, por grupos (datos.leyenda: los iconos de cada categoría, las plataformas,
  // los sistemas operativos y los fabricantes), cada uno con su dibujo (con sus trazos, como el mapa; los logos, con el
  // color de su marca en cada tema: simbolos.css), su nombre y cuántas. Todo con textContent y atributos, nunca HTML
  var SVG = 'http://www.w3.org/2000/svg';
  function svgDe(nombre) {
    var d = dibujos[nombre];
    var svg = document.createElementNS(SVG, 'svg');
    // un rótulo, recortado a su franja y más ancho (como en la leyenda de la vista de cables: simbolos._en_leyenda)
    svg.setAttribute('viewBox', d.f ? '0 ' + d.f[0] + ' 24 ' + d.f[1] : '0 0 24 24');
    var ancho = d.f ? Math.min(56, Math.round(12 * 24 / d.f[1])) : 16;
    svg.setAttribute('width', ancho);
    svg.setAttribute('height', d.f ? Math.round(ancho * d.f[1] / 24 * 100) / 100 : 16);
    svg.setAttribute('aria-hidden', 'true');
    var g = document.createElementNS(SVG, 'g');
    if (d.r) {
      g.setAttribute('fill', 'currentColor');
    } else {
      [['fill', 'none'], ['stroke', 'currentColor'], ['stroke-width', '2'], ['stroke-linecap', 'round'],
       ['stroke-linejoin', 'round']].forEach(function (a) { g.setAttribute(a[0], a[1]); });
    }
    d.d.forEach(function (trazo) {
      var p = document.createElementNS(SVG, 'path');
      p.setAttribute('d', trazo);
      g.appendChild(p);
    });
    svg.appendChild(g);
    if (d.c) {
      svg.classList.add('inv-logo');
      svg.style.setProperty('--m', '#' + d.c);
      svg.style.setProperty('--mo', '#' + d.o);
    }
    return svg;
  }

  function leyenda(grupos) {
    var caja = document.getElementById('mapa-leyenda-simbolos');
    if (!caja) { return; }
    caja.replaceChildren();
    (Array.isArray(grupos) ? grupos : []).forEach(function (g) {
      if (!(g.filas || []).length) { return; }
      var div = document.createElement('div');
      div.className = 'inv-sl-grupo';
      var h = document.createElement('h5');
      h.className = 'inv-sl-titulo';
      h.textContent = g.titulo;
      div.appendChild(h);
      g.filas.forEach(function (f) {
        var span = document.createElement('span');
        span.className = 'inv-sl' + (f.tipo ? ' inv-t-' + f.tipo : '');
        var dibujo;
        if (f.dibujo && dibujos[f.dibujo]) {
          dibujo = svgDe(f.dibujo);
        } else if (f.dibujo) {
          dibujo = document.createElement('i');
          dibujo.className = 'ti ' + f.dibujo;
          dibujo.setAttribute('aria-hidden', 'true');
        } else {
          dibujo = document.createElement('span');
          dibujo.className = 'inv-sl-letras';
          dibujo.setAttribute('aria-hidden', 'true');
          dibujo.textContent = f.letras || '';
        }
        span.appendChild(dibujo);
        span.appendChild(document.createTextNode(f.nombre + ' '));
        var n = document.createElement('span');
        n.className = 'text-secondary';
        n.textContent = '(' + f.n + ')';
        span.appendChild(n);
        div.appendChild(span);
      });
      caja.appendChild(div);
    });
  }

  function pon(datos, ajustar) {
    var c = colores();
    var seleccionado = cy.elements(':selected').map(function (e) { return e.id(); })[0];
    umbrales = datos.niveles || umbrales;
    dibujos = datos.dibujos || {};
    var elementos = (datos.elementos || []).map(function (e) { pinta(e.data, c); return e; });
    cy.batch(function () {
      cy.elements().remove();
      cy.add(elementos);
    });
    indexa();
    letraPuesta = '';
    redes = datos.redes || [];
    caben = datos.redes_caben !== false;
    calculaDeseo(resaltada ? redPorPk(resaltada) : null);
    menuRedes();
    // sin «Ver redes», las redes ocultas antes de ajustar (el ajuste es a lo que se ve)
    aplicaRedes();
    if (ajustar) {
      ajusta();
    }
    aplicaNivel(nivelDe(cy.zoom()), true);
    aplicaResalte();
    vacio.hidden = elementos.some(function (e) { return e.data.tipo === 'maquina'; });
    cifras(datos);
    leyenda(datos.leyenda);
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

  // «Descargar PNG»: todo el mapa, al doble si cabe. Con la escala dada, Cytoscape no mira maxWidth ni maxHeight (solo
  // dejan de multiplicarla por la densidad de la pantalla), y con un lienzo más grande de lo que aguanta el navegador
  // da una imagen vacía (o un error): por eso la escala sale de aquí, con LADO_PNG px de lado como mucho. Si así no
  // sale (un teléfono aguanta menos), con AREA_PNG px en total, y si tampoco, se dice
  var LADO_PNG = 8000, AREA_PNG = 16e6;
  function enPng(escala, c) {
    try {
      var blob = cy.png({output: 'blob', full: true, scale: escala, maxWidth: LADO_PNG, maxHeight: LADO_PNG,
                         bg: c.fondo});
      return blob && blob.size ? blob : null;
    } catch (e) {
      return null;
    }
  }

  // Las imágenes de los nodos: Cytoscape lee la de un nodo la primera vez que lo pinta en la pantalla, y en el PNG solo
  // pone las que ya tiene leídas (no las espera): lo que aún no se ha visto (fuera de la pantalla, o de cerca cuando se
  // mira de lejos) saldría sin su icono. Antes de hacerlo, se le piden todas, con su misma caché (getCachedImage, como
  // al pintar un nodo), y se espera a que estén; luego, otra vez con las que lleven entonces los nodos (si mientras
  // tanto ha cambiado el tema, recolorea les ha puesto otras), hasta que estén todas o hasta ESPERA_PNG ms después de
  // pulsar (luego, con las que haya)
  var ESPERA_PNG = 5000;
  function leeImagenes(hasta) {
    var r = cy.renderer(), urls = {}, faltan = false;
    cy.nodes().forEach(function (n) {
      (n.pstyle('background-image').value || []).forEach(function (u) {
        if (u && u !== 'none') { urls[u] = true; }
      });
    });
    var esperas = Object.keys(urls).map(function (u) {
      return new Promise(function (lista) {
        var img = r.getCachedImage(u, 'anonymous', lista);
        if (img.complete) { lista(); } else { faltan = true; img.addEventListener('error', lista); }
      });
    });
    var queda = hasta - window.performance.now();
    if (!faltan || queda <= 0) { return Promise.resolve(); }
    return Promise.race([Promise.all(esperas), new Promise(function (lista) { window.setTimeout(lista, queda); })])
      .then(function () { return leeImagenes(hasta); });
  }

  // Un clic mientras se hace no hace otro. Tampoco uno que llega justo después: cy.png no suelta el hilo, y el segundo
  // clic de un doble clic espera a que acabe y llega ya sin nada en marcha (si las imágenes ya estaban, todo en el
  // mismo turno). Se mira cuándo se pulsó (ev.timeStamp, del mismo reloj que performance.now()): antes de que acabara
  // la anterior, nada
  var descargando = false, descargado = 0;
  function descarga(cuando) {
    if (descargando || (cuando && cuando < descargado)) { return; }
    descargando = true;
    var acaba = function () { descargando = false; descargado = window.performance.now(); };
    leeImagenes(window.performance.now() + ESPERA_PNG).then(function () {
      var c = colores();
      var caja = cy.elements().boundingBox();
      var ancho = Math.max(1, Math.ceil(caja.w)), alto = Math.max(1, Math.ceil(caja.h));
      var escala = Math.min(2, LADO_PNG / ancho, LADO_PNG / alto);
      var blob = enPng(escala, c) || enPng(Math.min(escala, Math.sqrt(AREA_PNG / (ancho * alto))), c);
      if (!blob) {
        document.getElementById('mapa-leido').textContent =
          'No se ha podido hacer la imagen del mapa en este navegador.';
        return;
      }
      var url = URL.createObjectURL(blob);
      var a = document.createElement('a');
      a.href = url;
      a.download = 'mapa-de-red.png';
      document.body.appendChild(a);
      a.click();
      a.remove();
      window.setTimeout(function () { URL.revokeObjectURL(url); }, 2000);
    }).then(acaba, acaba);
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
    // otro tamaño (la ventana, un teléfono girado): Cytoscape lo ve solo y avisa (resize)
    cy.on('resize', function () { avisa('tamano'); });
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
    if (accion === 'ajustar') { ajusta(); }
    else if (accion === 'acercar') { zoomA(cy.zoom() * PASO); }
    else if (accion === 'alejar') { zoomA(cy.zoom() / PASO); }
    else if (accion === 'png') { descarga(ev.timeStamp); }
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
                  '0': function () { ajusta(); },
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

  // «Ver redes»: se recuerda en este navegador. De lejos (viendo todo), el mapa se ajusta a lo que se ve (ajusta)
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
      if (nivel === 'l') { ajusta(); }
      // las extensiones (el buscador: lo que aparece, atenuado como lo demás)
      avisa('redes');
    });
  }

  // lo que ven las extensiones (mapa-buscar.js, cargado detrás): x.estilo(c) da sus reglas; x.datos, x.zoom,
  // x.tamano, x.red, x.redes («Ver redes») y x.escape, lo que hacen en cada aviso (escape: true si lo ha atendido).
  // Lo demás, para leer el mapa y moverse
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
    verRedes: function () { return verRedes; },
    resalta: resalta,
    colores: colores,
    variable: variable,
    pinta: pinta,
    // las propiedades de la imagen de un nodo (sus capas: data.img), de ese tamaño ('144%')
    fondo: fondo,
    // el zoom y el desplazamiento para ver todo el mapa (como «ver todo»)
    todo: function () { return cy ? todoElMapa() : null; },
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
