/* El buscador del mapa de red (conexiones/mapa_buscar.py), en la barra del mapa. Se engancha a mapa.js por
   window.inventarioMapa y se carga detrás de él, con src (sin JavaScript en línea). Se escribe algo (un nombre, una IP,
   una MAC, un modelo, un fabricante, un número de serie, una categoría) y, con Intro:
   - el mapa se aleja hasta verse entero (siempre igual: por las esquinas de las sedes, no por sus etiquetas, que
     cambian con el zoom) y se resaltan a la vez todas las máquinas que coinciden, con un halo; lo demás se atenúa (no
     hay «1 de 3»: se ven todas);
   - las que en ese nivel no se dibujan (de lejos, casi todas; una virtual dentro de su hipervisor; una de un grupo
     «NAS ×7») se «sacan»: un nodo aparte (data.tipo 'sacada') con su icono (el de máquina virtual, una virtual), su
     nombre y su IP, de un tamaño fijo en la pantalla como lo demás de lejos, cerca de donde está (una virtual, junto a
     su hipervisor) y sin pisarse unas con otras, con lo hallado que se ve ni con los símbolos de lejos; todas dentro
     de lo que se ve y nunca debajo de las notas ni del panel. Si no caben, con el nombre solo, y si tampoco, solo su
     icono; si ni así (en una pantalla pequeña), con un icono más pequeño, y si tampoco, encima de los demás símbolos
     de lejos y de los nombres de las sedes. Las que aun así no caben no se sacan: la nota dice cuántas (salen al
     acercarse). Lo mismo un hipervisor o una pasarela cuyo símbolo de lejos es tan pequeño que su nombre no se lee.
     Solo ellas: lo demás, como siempre;
   - al pulsar una, el mapa se acerca a ella en el nivel en el que se ve (una virtual, de cerca, dentro de su
     hipervisor) y el panel dice sus datos;
   - al acercarse o alejarse, lo sacado crece o mengua con el mapa mientras se mueve el zoom y se vuelve a colocar
     cuando se para un momento (una vez, no a cada paso de la rueda: con cientos, colocarlo todo cuesta unas décimas
     de segundo; si cambia de nivel, en seguida);
   - abajo a la izquierda (debajo del aviso de las redes que de lejos no caben), cuántas hay en el mapa y las que
     coinciden pero no salen en él (en una ubicación oculta, fuera de los filtros, retiradas...), con su ficha y por
     qué: eso lo dice el servidor (data-buscar), con los filtros de la página;
   - Esc (en la caja, o en el mapa sin el panel abierto) o la × la quitan; al volver a leer el mapa (cada pocos
     minutos, o con otros filtros) se vuelve a aplicar, y al cambiar el tamaño del mapa (la ventana, un teléfono
     girado) o «Ver redes», lo sacado se vuelve a colocar (con «Ver redes», las redes y sus líneas, atenuadas).
   Busca en los datos del mapa ya leídos, con las reglas de mapa_buscar.Busqueda: sin tildes, mayúsculas ni
   separadores; varias palabras, todas; una IP entera, esa, y un principio de IP, las que empiezan así; MACs de
   cualquier forma. Con «Redes»: buscar quita la red resaltada, y elegir una red quita la búsqueda. Todo lo que
   escribe, como texto (textContent). */
(function () {
  'use strict';

  var mapa = window.inventarioMapa;
  var formulario = document.getElementById('mapa-buscar');
  if (!mapa || !formulario) { return; }
  var caja = document.getElementById('mapa-buscar-texto');
  var aviso = document.getElementById('mapa-busqueda');
  var urlFuera = formulario.dataset.buscar;
  // en la pantalla (px): el icono de una sacada, su letra, el aire entre dos, las letras de su nombre, el margen entre
  // el icono y el texto, el relleno del fondo del texto y el borde; solo con el icono, más pequeño y más juntas (y,
  // en un bloque que ni así cabe, aún más: el punto)
  var LADO = 26, LETRA = 12, HUECO = 5, LETRAS = 24, MARGEN = 5, RELLENO = 2, BORDE = 2;
  var LADO_ICONO = 18, HUECO_ICONO = 4, LADO_PUNTO = 12, HUECO_PUNTO = 3;
  // y su halo (solo con el icono, más fino); el grueso de la línea de un bloque hasta su sitio y el del marco de una
  // ubicación. Su texto no se parte: el ancho hasta el que se partiría, en unidades del mapa (con el mapa lo más
  // alejado posible, minZoom 0,02, 2000 px), y así no cambia con el zoom
  var HALO = 4, HALO_ICONO = 3, HALO_PUNTO = 2, LINEA = 1.5, MARCO = 3, MAXIMO = 100000;
  // las formas de una sacada: con su nombre y su IP, con su nombre solo, solo su icono o solo un icono más pequeño (el
  // punto). Cada una de las tres primeras, si lo sacado que se ve ocupa menos de esto de la pantalla (la tercera,
  // siempre); una más pequeña, un bloque que no cabe o, si alguna no cabe, todas (si así caben más: ver situa)
  var COMPLETA = 0, NOMBRE = 1, ICONO = 2, PUNTO = 3;
  var LLENO = [0.3, 0.5];
  // qué tapa a qué (z-index: data.capa, lo pone situa): lo sacado, en el orden en que se coloca (los fondos debajo de
  // todas las sacadas), y no en el orden en que entró en el mapa, que depende de lo buscado antes (lo que ya estaba
  // se queda). Las sacadas, desde CAPA_SACADAS; los fondos, desde 0
  var CAPA_SACADAS = 100000;
  var orden = new Intl.Collator('es', {numeric: true, sensitivity: 'base'});
  var buscada = null;         // la búsqueda activa: {q, palabras}
  var indice = null;          // las máquinas del mapa, para buscar (por nombre): [{id, pk, nombre, texto, ips, macs}]
  var halladas = [];          // las del índice que coinciden (por nombre)
  var fuera = null;           // lo que dice el servidor de las que no salen: {q, total, lista}
  var pedido = 0, version = 0, colocado = '';
  // el nivel en el que se colocó la última vez y la colocación que espera a que el zoom lleve un rato parado
  // (alPararse)
  var nivelColocado = null, espera = 0;
  // las clases de lo hallado y de lo atenuado no cambian con el zoom, sino con la búsqueda, los datos, el nivel y «Ver
  // redes»: con qué se pusieron, y lo atenuado (para tapadas)
  var marcado = '', atenuadas = null;
  // cuántas sacadas no cabían la última vez (lo dice la nota; al parar el zoom, casi siempre las mismas)
  var faltan = 0;

  // ---------------------------------------------------------------------------------------------- las reglas
  // las mismas que mapa_buscar.py (Palabra, Busqueda)
  var RE_RED = /^(?:\d{1,3}\.){3}\d{1,3}\/\d{1,2}$/;
  var RE_IP_ENTERA = /^(?:\d{1,3}\.){3}\d{1,3}$/;
  var RE_PRINCIPIO_IP = /^\d{1,3}(?:\.\d{0,3}){1,3}$/;
  var RE_NUMERO = /^\d{1,3}$/;
  var RE_IPV6 = /^[0-9a-f]*:[0-9a-f:]*$/;
  var RE_HEXA = /^[0-9a-f]+$/;

  function sinTildes(texto) {
    return String(texto || '').normalize('NFKD').replace(/\p{M}/gu, '').toLowerCase();
  }

  // 'Forti-Gate 60F' -> 'fortigate60f'
  function normaliza(texto) { return sinTildes(texto).replace(/[^\p{L}\p{N}]/gu, ''); }

  function ipv4(texto) {
    var partes = String(texto).split('.');
    if (partes.length !== 4) { return null; }
    var n = 0;
    for (var i = 0; i < 4; i++) {
      if (!/^\d{1,3}$/.test(partes[i]) || +partes[i] > 255) { return null; }
      n = n * 256 + (+partes[i]);
    }
    return n;
  }

  // '10.50.1.0/24' -> {desde, cuantas} (como ip_network con strict=False); null si no vale
  function red(texto) {
    var partes = texto.split('/'), ip = ipv4(partes[0]), largo = +partes[1];
    if (ip === null || largo > 32) { return null; }
    var cuantas = Math.pow(2, 32 - largo);
    return {desde: Math.floor(ip / cuantas) * cuantas, cuantas: cuantas};
  }

  function palabra(w) {
    w = sinTildes(w);
    var p = {texto: normaliza(w), ip: null, exacta: false, red: null, mac: null};
    if (RE_RED.test(w)) {
      var r = red(w);
      if (r) { p.red = r; p.texto = null; }
      return p;
    }
    if (RE_PRINCIPIO_IP.test(w)) {
      p.ip = w;
      p.exacta = RE_IP_ENTERA.test(w);
      p.texto = null;
      return p;
    }
    var hexa = w.replace(/[:.\-]/g, '');
    if (RE_NUMERO.test(w) || (RE_IPV6.test(w) && hexa)) { p.ip = w; }
    if (RE_HEXA.test(hexa) && hexa.length >= (hexa !== w ? 4 : 6)) { p.mac = hexa; }
    return p;
  }

  function palabras(q) {
    return String(q || '').trim().slice(0, 200).toLowerCase().split(/\s+/).map(palabra).filter(function (p) {
      return p.texto || p.ip || p.red || p.mac;
    });
  }

  function casa(p, m) {
    return !!((p.texto && m.texto.indexOf(p.texto) >= 0) ||
      (p.ip && m.ips.some(function (ip) { return p.exacta ? ip === p.ip : ip.indexOf(p.ip) === 0; })) ||
      (p.red && m.ips.some(function (ip) {
        var n = ipv4(ip);
        return n !== null && n >= p.red.desde && n < p.red.desde + p.red.cuantas;
      })) ||
      (p.mac && m.macs.some(function (mac) { return mac.indexOf(p.mac) >= 0; })));
  }

  // lo que se busca de cada máquina del mapa: su nombre, su categoría, su fabricante, su modelo y su número de serie
  // (normalizados), sus IPs y sus MACs (solo sus cifras). Por nombre: así lo hallado ya va en orden
  function indexa(cy) {
    return cy.nodes('.maquina').map(function (n) {
      var d = n.data(), info = d.info || {};
      return {
        id: d.id, pk: d.id.slice(1), nombre: d.nombre || '',
        texto: [d.nombre, info.categoria, info.fabricante, info.modelo, info.serie].filter(Boolean).map(normaliza)
          .join(' '),
        ips: (info.ips || []).map(function (i) { return String(i.ip).toLowerCase(); }),
        macs: (info.macs || []).map(function (m) { return String(m).toLowerCase().replace(/[^0-9a-f]/g, ''); })
      };
    }).sort(function (a, b) { return orden.compare(a.nombre, b.nombre); });
  }

  // ---------------------------------------------------------------------------------------------- el estilo
  function variable(nombre, defecto) {
    return getComputedStyle(document.body).getPropertyValue(nombre).trim() || defecto;
  }

  // lo hallado, con un halo amarillo (como un rotulador); lo demás que se ve, atenuado (las ubicaciones y las sedes no
  // se tocan: ver ATENUABLE), y el texto atenuado que tapa una sacada, sin él (no asoma a medias); el símbolo del
  // hipervisor de unas virtuales sacadas, a medias. Las sacadas, como una máquina de lejos pero con su nombre a la
  // derecha, de un tamaño fijo en la pantalla (lo pone coloca), y encima unas de otras (los halos de dos seguidas se
  // tocan) en el orden en que se colocan: CAPA_SACADAS
  function estilo(c) {
    var marca = variable('--tblr-yellow', '#f59f00');
    return [
      {selector: '.no-hallada', style: {opacity: 0.16}},
      {selector: 'node.tapada', style: {'text-opacity': 0}},
      {selector: 'node.anfitriona', style: {opacity: 0.55}},
      {selector: 'node.hallada', style: {'underlay-color': marca, 'underlay-opacity': 0.6, 'underlay-padding': 8,
                                         'underlay-shape': 'round-rectangle', 'z-index': 20}},
      {selector: 'node.lejano.hallada', style: {'underlay-padding': 'data(halo)'}},
      {selector: 'edge.hallada', style: {opacity: 1}},
      // su tamaño, fijo en la pantalla: en sus datos (lado, letra, borde...: ya divididos por el zoom; los pone coloca,
      // ver Tallas). Su texto es de una línea (su nombre y su IP, ya cortados) y no se parte: MAXIMO
      {selector: 'node.sacada', style: {
        shape: 'round-rectangle', width: 'data(lado)', height: 'data(lado)', 'background-color': c.fondo,
        'border-width': 'data(borde)', 'border-color': 'data(colorBorde)', 'background-image': 'data(img)',
        'background-fit': 'none',
        'background-width': '70%', 'background-height': '70%', 'background-clip': 'none', label: 'data(etiqueta)',
        'text-wrap': 'wrap', 'text-max-width': MAXIMO, 'text-halign': 'right', 'text-valign': 'center',
        'text-margin-x': 'data(margen)', 'font-size': 'data(letra)', 'font-weight': 600, 'line-height': 1.2,
        color: c.texto, 'min-zoomed-font-size': 0, 'text-background-color': c.fondo, 'text-background-opacity': 0.92,
        'text-background-padding': 'data(relleno)', 'text-background-shape': 'round-rectangle',
        'underlay-color': marca, 'underlay-opacity': 0.6, 'underlay-padding': 'data(halo)',
        'underlay-shape': 'round-rectangle', 'z-index': 'data(capa)', 'z-compound-depth': 'top'}},
      {selector: 'node.sacada.de-red', style: {shape: 'round-hexagon'}},
      {selector: 'node.sacada.apagada', style: {'border-style': 'dashed'}},
      {selector: 'node.sacada.averiada', style: {'border-color': c.peligro}},
      // detrás de un bloque de varias, un fondo; de un bloque lejos de su sitio, una línea fina hasta él
      {selector: 'node.fondo-sacadas', style: {shape: 'round-rectangle', 'background-color': c.fondo,
                                               'background-opacity': 0.9, 'border-color': marca, 'border-opacity': 0.7,
                                               'z-index': 'data(capa)', 'z-compound-depth': 'top', events: 'no'}},
      {selector: 'edge.linea-sacadas', style: {'line-color': marca, width: LINEA, opacity: 0.9,
                                               'curve-style': 'straight', 'z-index': 98, 'z-compound-depth': 'top',
                                               events: 'no'}},
      // de lejos, un marco del color del halo en cada ubicación con algo hallado (un nodo aparte: cambiar la clase de
      // una ubicación vuelve a calcular el estilo de todo lo de dentro)
      {selector: 'node.marco-halladas', style: {shape: 'round-rectangle', 'background-color': marca,
                                                'background-opacity': 0.05, 'border-color': marca, 'z-index': 1,
                                                'z-compound-depth': 'bottom', events: 'no'}}
    ];
  }

  // ---------------------------------------------------------------------------------------------- todo el mapa
  // el zoom y el desplazamiento para ver todo el mapa, como «ver todo» (con 30 px alrededor), pero por las esquinas
  // de lo de arriba (las sedes y los recuadros sueltos: dos nodos fijos, Salida.esquinas en mapa.py) y no por sus
  // etiquetas, cuyo tamaño cambia con el zoom: así, buscar dos veces lo mismo deja el mapa igual. Lo que se dibuja de
  // lejos, desde el nivel que sea (como ajusta en mapa.js): sin las redes que de lejos no caben (data.niveles sin
  // la l), aunque se vean en el medio o de cerca con «Ver redes» (si no, de lejos quedaría un hueco encima), ni las
  // redes sin «Ver redes», ni lo del buscador. Arriba, sitio para el nombre de las sedes (de lejos, de un tamaño fijo
  // en la pantalla; si no, el suyo)
  var ALREDEDOR = 30, NOMBRE_SEDE = 20;
  function todoElMapa(cy) {
    var c = {x1: Infinity, y1: Infinity, x2: -Infinity, y2: -Infinity}, letra = 0;
    cy.nodes().orphans().forEach(function (n) {
      if (n.hasClass('sin-redes') || (n.data('niveles') || 'l').indexOf('l') < 0 || PROPIO.test(n.data('tipo'))) {
        return;
      }
      var a = cy.getElementById(n.id() + '-a'), b = cy.getElementById(n.id() + '-b'), r;
      if (a.nonempty() && b.nonempty()) {
        var p = a.position(), q = b.position();
        r = {x1: Math.min(p.x, q.x), y1: Math.min(p.y, q.y), x2: Math.max(p.x, q.x), y2: Math.max(p.y, q.y)};
      } else {
        r = n.boundingBox({includeLabels: false, includeOverlays: false, includeUnderlays: false});
      }
      if (n.hasClass('sede')) { letra = Math.max(letra, n.data('letra') || 0); }
      c = {x1: Math.min(c.x1, r.x1), y1: Math.min(c.y1, r.y1), x2: Math.max(c.x2, r.x2), y2: Math.max(c.y2, r.y2)};
    });
    if (!isFinite(c.x1)) { return null; }
    var ancho = cy.width(), alto = cy.height();
    function ve(arriba, y1) {
      var z = Math.min((ancho - 2 * ALREDEDOR) / Math.max(1, c.x2 - c.x1),
                       (alto - ALREDEDOR - arriba) / Math.max(1, c.y2 - y1));
      z = Math.max(cy.minZoom(), Math.min(cy.maxZoom(), z));
      return {zoom: z, pan: {x: (ancho - (c.x2 - c.x1) * z) / 2 - c.x1 * z,
                             y: arriba + (alto - ALREDEDOR - arriba - (c.y2 - y1) * z) / 2 - y1 * z}};
    }
    var vista = ve(ALREDEDOR + NOMBRE_SEDE, c.y1);
    // si no es de lejos, el nombre de las sedes es de su tamaño en el mapa (el de data.letra)
    if (vista.zoom >= mapa.umbrales().medio && letra) { vista = ve(ALREDEDOR, c.y1 - letra * 1.3 - 8); }
    return vista;
  }

  // ---------------------------------------------------------------------------------------------- dónde va cada una
  // Se coloca en píxeles de la pantalla (las sacadas son de un tamaño fijo en ella, como sus obstáculos): sin mirar
  // el tamaño de cada sacada en Cytoscape (calcular su estilo, una a una, es lo que más tarda), sino con las cuentas
  // de Cytoscape para su caja. Al final, a las unidades del mapa: (px - desplazamiento) / zoom
  function seVe(nodo, nivel) {
    return (nodo.data('niveles') || '').indexOf(nivel) >= 0 && !nodo.hasClass('sin-redes');
  }

  // dónde se saca una que no se ve (en las unidades del mapa): de lejos, una virtual junto al símbolo de su hipervisor
  // (o el de «12 hipervisores» de su ubicación), y lo mismo un hipervisor sin símbolo propio; si no, donde está de
  // cerca (en su ubicación; en el medio, en el hueco de las virtuales o de su grupo)
  function ancla(cy, nodo, nivel) {
    var p = nodo.position();
    if (nivel === 'l') {
      var padre = nodo.parent(), host = null;
      if (padre.nonempty() && /^v\d+$/.test(padre.id())) {
        host = padre.id().slice(1);
      } else if (cy.getElementById('v' + nodo.id().slice(1)).nonempty()) {
        host = nodo.id().slice(1);
      }
      if (host !== null) {
        var simbolo = cy.getElementById('f' + host);
        if (simbolo.empty()) {
          var arriba = nodo.ancestors('.ubicacion.arriba');
          if (arriba.nonempty()) { simbolo = cy.getElementById('f' + arriba[0].id() + '-hv'); }
        }
        if (simbolo.nonempty()) {
          var s = simbolo.position();
          return {x: s.x, y: s.y, anfitrion: simbolo};
        }
      }
    }
    return {x: p.x, y: p.y};
  }

  function corta(texto) {
    texto = String(texto || '');
    return texto.length > LETRAS ? texto.slice(0, LETRAS - 1) + '…' : texto;
  }

  // el ancho de un texto con la letra de las sacadas, medido como lo mide Cytoscape (un canvas: el de la línea más
  // larga, redondeado hacia arriba); cada texto, una vez
  var medidor = null, anchos = {};
  function anchoDe(texto, familia) {
    var clave = familia + '\n' + texto;
    if (!(clave in anchos)) {
      if (!medidor) { medidor = document.createElement('canvas').getContext('2d'); }
      medidor.font = 'normal 600 ' + LETRA + 'px ' + familia;
      anchos[clave] = Math.max.apply(null, texto.split('\n').map(function (l) {
        return Math.ceil(medidor.measureText(l).width);
      }));
    }
    return anchos[clave];
  }

  // la caja de una sacada en la pantalla con una forma, como la calcula Cytoscape: su icono con su borde y, a su
  // derecha (a MARGEN), su texto con el relleno de su fondo y 2 px más; y dónde va su nodo (el centro del icono) desde
  // su esquina de arriba a la izquierda
  function mideTarjeta(t, forma, familia) {
    if (forma >= ICONO) {
      var lado = (forma === ICONO ? LADO_ICONO : LADO_PUNTO) + BORDE;
      return {ancho: lado, alto: lado, x: lado / 2};
    }
    var texto = t.etiquetas[forma], lineas = texto.split('\n').length;
    var alto = Math.max(LADO + BORDE, LETRA * (lineas + (lineas - 1) * 0.2) + 2 * RELLENO + 4);
    return {ancho: LADO + BORDE / 2 + MARGEN + anchoDe(texto, familia) + RELLENO + 2, alto: alto,
            x: (LADO + BORDE) / 2};
  }

  // un bloque con una forma: sus celdas, todas iguales (las de su sacada mayor); sus columnas, las que lo dejan algo
  // más ancho que alto sin pasar del 80 % del alto de lo que se ve (ni del 95 % de su ancho); y su tamaño, con el
  // borde de su fondo si son varias
  function mideBloque(b, forma, familia, vista) {
    var cw = 0, ch = 0, n = b.tarjetas.length, aire = [HUECO, HUECO, HUECO_ICONO, HUECO_PUNTO][forma];
    b.tarjetas.forEach(function (t) {
      t.caja = mideTarjeta(t, forma, familia);
      cw = Math.max(cw, t.caja.ancho);
      ch = Math.max(ch, t.caja.alto);
    });
    b.forma = forma;
    b.aire = aire;
    b.celda = [cw, ch];
    b.borde = n > 1 ? 2 * aire : 0;
    var alto = function (c) { return Math.ceil(n / c) * (ch + aire) - aire + 2 * b.borde; };
    var ancho = function (c) { return c * (cw + aire) - aire + 2 * b.borde; };
    var c = Math.min(n, Math.max(1, Math.round(Math.sqrt(n * (ch + aire) * 1.6 / (cw + aire)))));
    while (c < n && alto(c) > 0.8 * vista.alto) { c++; }
    while (c > 1 && ancho(c) > 0.95 * vista.ancho) { c--; }
    b.columnas = c;
    b.ancho = ancho(c);
    b.alto = alto(c);
  }

  // lo ocupado, en casillas (para no mirar todos los rectángulos con cada uno); lo que nunca se pisa (los bloques ya
  // colocados, lo hallado que se ve, y las notas de abajo a la izquierda y el panel: lo de debajo no se ve), marcado
  // como duro. Cada casilla, por un número (columna × 2^20 + fila) y no por un texto: buscar un hueco mira miles
  function Rejilla(celda) {
    this.celda = celda;
    this.casillas = new Map();
  }
  Rejilla.prototype.recorre = function (r, f) {
    var c = this.celda, j1 = Math.floor(r.y1 / c), j2 = Math.floor(r.y2 / c);
    for (var i = Math.floor(r.x1 / c), i2 = Math.floor(r.x2 / c); i <= i2; i++) {
      for (var j = j1; j <= j2; j++) {
        if (f(i * 1048576 + j) === false) { return false; }
      }
    }
    return true;
  };
  // si no pisa nada (con soloDuros, nada duro: lo demás no cuenta)
  Rejilla.prototype.libre = function (r, soloDuros) {
    var casillas = this.casillas;
    return this.recorre(r, function (k) {
      var lista = casillas.get(k);
      for (var n = 0; lista && n < lista.length; n++) {
        var o = lista[n];
        if ((!soloDuros || o.duro) && r.x1 < o.x2 && o.x1 < r.x2 && r.y1 < o.y2 && o.y1 < r.y2) { return false; }
      }
      return true;
    });
  };
  Rejilla.prototype.ocupa = function (r, duro) {
    var casillas = this.casillas, o = {x1: r.x1, y1: r.y1, x2: r.x2, y2: r.y2, duro: !!duro};
    this.recorre(o, function (k) {
      var lista = casillas.get(k);
      if (lista) { lista.push(o); } else { casillas.set(k, [o]); }
    });
  };

  function dentro(r, l) { return r.x1 >= l.x1 && r.x2 <= l.x2 && r.y1 >= l.y1 && r.y2 <= l.y2; }

  function corte(a, l) {
    return {x1: Math.max(a.x1, l.x1), y1: Math.max(a.y1, l.y1), x2: Math.min(a.x2, l.x2), y2: Math.min(a.y2, l.y2)};
  }

  function cabe(b, l) { return l.x2 - l.x1 >= b.ancho && l.y2 - l.y1 >= b.alto; }

  function une(a, r) {
    return a ? {x1: Math.min(a.x1, r.x1), y1: Math.min(a.y1, r.y1), x2: Math.max(a.x2, r.x2), y2: Math.max(a.y2, r.y2)}
      : {x1: r.x1, y1: r.y1, x2: r.x2, y2: r.y2};
  }

  // el primer sitio libre para un bloque alrededor de su ancla (dentro de la zona, si la hay: el ancla, llevada
  // dentro de ella), en anillos de PASO px, de más cerca a más lejos (en cada anillo, de lo recto a las esquinas)
  var PASO = 8, VUELTAS = 40;
  function alrededor(b, l, prueba) {
    var x0 = b.x - b.ancho / 2, y0 = b.y - b.alto / 2, vueltas = VUELTAS;
    if (l) {
      x0 = Math.min(Math.max(x0, l.x1), l.x2 - b.ancho);
      y0 = Math.min(Math.max(y0, l.y1), l.y2 - b.alto);
      vueltas = Math.ceil(Math.max(l.x2 - l.x1, l.y2 - l.y1) / PASO);
    }
    var r = prueba(x0, y0, l);
    for (var anillo = 1; !r && anillo <= vueltas; anillo++) {
      var e = anillo * PASO;
      for (var k = 0; !r && k <= anillo; k++) {
        for (var s = k ? -1 : 1; !r && s <= 1; s += 2) {
          var d = s * k * PASO;
          r = prueba(x0 + d, y0 + e, l) || prueba(x0 + d, y0 - e, l) || prueba(x0 + e, y0 + d, l) ||
            prueba(x0 - e, y0 + d, l);
        }
      }
    }
    return r;
  }

  // el primer hueco libre para un bloque. Uno que se ve, dentro de lo que se ve: primero dentro de su ubicación (si
  // cabe); uno pegado a un símbolo (las virtuales de un hipervisor, un hipervisor pequeño), pegado a él (debajo, a un
  // lado o encima: así se ve de cuál es) y si no, lo más cerca. Uno que no se ve (su ancla, fuera de la pantalla),
  // cerca de ella. Con soloDuros, pisando lo que no es duro (ver Rejilla)
  function hueco(b, rejilla, limites, soloDuros) {
    var zonas = [];
    if (b.visible) {
      if (b.recuadro) {
        var u = corte(b.recuadro, limites);
        if (cabe(b, u)) { zonas.push(u); }
      }
      if (cabe(b, limites)) { zonas.push(limites); }
    } else {
      zonas.push(null);
    }
    // con su aire alrededor: no se toca con otro bloque ni con un obstáculo
    function prueba(x1, y1, l) {
      var r = {x1: x1, y1: y1, x2: x1 + b.ancho, y2: y1 + b.alto};
      return (!l || dentro(r, l)) &&
        rejilla.libre({x1: x1 - b.aire, y1: y1 - b.aire, x2: r.x2 + b.aire, y2: r.y2 + b.aire}, soloDuros) ? r : null;
    }
    var r, i, k;
    if (b.junto) {
      var s = b.junto, cx = (s.x1 + s.x2) / 2, a = b.aire;
      var pegados = [[cx - b.ancho / 2, s.y2 + a], [s.x2 + a, s.y1], [s.x1 - a - b.ancho, s.y1],
                     [cx - b.ancho / 2, s.y1 - a - b.alto]];
      for (i = 0; i < zonas.length; i++) {
        for (k = 0; k < pegados.length; k++) {
          if ((r = prueba(pegados[k][0], pegados[k][1], zonas[i]))) { return r; }
        }
      }
    }
    for (i = 0; i < zonas.length; i++) {
      if ((r = alrededor(b, zonas[i], prueba))) { return r; }
    }
    return null;
  }

  // el rectángulo de una ubicación, por los dos nodos de sus esquinas (Salida.esquinas en mapa.py): sin calcular el
  // tamaño de todo lo de dentro. En las unidades del mapa
  function recuadro(cy, id) {
    var a = cy.getElementById(id + '-a'), b = cy.getElementById(id + '-b');
    if (a.empty() || b.empty()) { return null; }
    var p = a.position(), q = b.position();
    return {x1: Math.min(p.x, q.x), y1: Math.min(p.y, q.y), x2: Math.max(p.x, q.x), y2: Math.max(p.y, q.y)};
  }

  // los bloques: de lejos, las de cada ubicación de arriba juntas (por nombre), las virtuales de cada hipervisor
  // pegadas a su símbolo y los hipervisores y las pasarelas de símbolo pequeño de cada ubicación, pegados a los
  // suyos; en el medio, cada una sola, en su sitio. Su ancla y lo demás, en la pantalla (px)
  function bloques(cy, tarjetas, nivel, pantalla) {
    var porClave = {}, lista = [];
    tarjetas.forEach(function (t) {
      var clave = t.h.id, arriba = null;
      if (nivel === 'l') {
        arriba = (t.junto || t.nodo).ancestors('.ubicacion.arriba');
        arriba = arriba.nonempty() ? arriba[0].id() : null;
        clave = t.anfitrion ? 'h:' + t.anfitrion.id() : (t.junto ? 's:' : 'u:') + (arriba || t.h.id);
      }
      var b = porClave[clave];
      if (!b) {
        b = porClave[clave] = {clave: clave, tarjetas: [], x: 0, y: 0, arriba: arriba, junto: null,
                               hasta: t.junto || null};
        var u = arriba ? recuadro(cy, arriba) : null;
        if (u) { b.recuadro = pantalla.rect(u); }
        lista.push(b);
      }
      b.tarjetas.push(t);
      b.x += t.x;
      b.y += t.y;
      // lo que ocupan los símbolos a los que va pegado (cada uno, una vez)
      if (t.junto && !(b.juntos = b.juntos || {})[t.junto.id()]) {
        b.juntos[t.junto.id()] = true;
        b.junto = une(b.junto, t.junto.renderedBoundingBox(MEDIDA));
      }
    });
    lista.forEach(function (b) {
      b.x /= b.tarjetas.length;
      b.y /= b.tarjetas.length;
      b.visible = b.x >= 0 && b.y >= 0 && b.x <= pantalla.ancho && b.y <= pantalla.alto;
    });
    return lista;
  }

  // lo que tapa el mapa (la nota de la búsqueda y, encima, el aviso de las redes que de lejos no caben; el panel), en
  // la pantalla
  function tapado(cy, elemento, margen) {
    if (!elemento || elemento.hidden) { return null; }
    var caja = cy.container().getBoundingClientRect(), r = elemento.getBoundingClientRect();
    if (!r.width || !r.height) { return null; }
    return {x1: r.left - caja.left - margen, y1: r.top - caja.top - margen,
            x2: r.right - caja.left + margen, y2: r.bottom - caja.top + margen};
  }

  // ---------------------------------------------------------------------------------------------- aplicar
  // lo que se atenúa (data.tipo): las máquinas, los grupos, los símbolos de lejos, los «+N MV», los resúmenes, las
  // redes y las líneas. Las ubicaciones y las sedes, no: cambiar la clase de una vuelve a calcular el estilo de todo
  // lo que tiene dentro (cientos de nodos)
  var ATENUABLE = /^(maquina|grupo|lejano|insignia|resumen|segmento|l2|l3)$/;
  // lo atenuado con texto que puede quedar debajo de una sacada (los símbolos de lejos ya son obstáculos)
  var CON_TEXTO = /^(maquina|grupo|insignia|resumen)$/;
  var CLASES = 'hallada no-hallada anfitriona tapada';
  var PROPIOS = '.sacada, .fondo-sacadas, .marco-halladas, .linea-sacadas';   // los nodos del buscador
  var PROPIO = /^(sacada|fondo-sacadas|marco-halladas|linea-sacadas)$/;        // por su data.tipo
  var MEDIDA = {includeLabels: true, includeOverlays: false, includeUnderlays: false};
  var SOLO_TEXTO = {includeNodes: false, includeEdges: false, includeLabels: true, includeOverlays: false,
                    includeUnderlays: false};

  // una clase en esos y en nada más, cambiando solo lo que cambia (cada cambio vuelve a calcular su estilo)
  function marca(cy, clase, estos) {
    var tienen = cy.elements('.' + clase);
    tienen.difference(estos).removeClass(clase);
    estos.difference(tienen).addClass(clase);
  }

  // un símbolo de lejos tan pequeño que su nombre no se lee (mapa.js los encoge para que quepan en su sitio)
  function pequeno(simbolo, z) { return simbolo.numericStyle('font-size') * z < LETRA - 0.5; }

  // lo hallado en el nivel en el que se está: resalta lo que se ve, saca lo que no y atenúa lo demás. Solo si algo ha
  // cambiado (la búsqueda o los datos, el nivel, el zoom, lo que se mira, el tamaño del mapa); al parar el zoom en el
  // mismo nivel, las clases ya están y lo sacado se mueve y cambia de tamaño (sin quitarlo y volverlo a poner). Lo
  // que esperaba a que se parase el zoom (alPararse) ya no hace falta
  function coloca(forzar) {
    window.clearTimeout(espera);
    var cy = mapa.cy();
    if (!cy || !buscada) { return; }
    var nivel = mapa.nivel(), z = cy.zoom(), pan = cy.pan(), ancho = cy.width(), alto = cy.height();
    var clave = [version, nivel, z.toFixed(6), Math.round(pan.x), Math.round(pan.y), ancho, alto].join('|');
    if (!forzar && clave === colocado) { return; }
    colocado = clave;
    nivelColocado = nivel;
    var c = mapa.colores();
    var pantalla = {
      ancho: ancho, alto: alto,
      rect: function (r) {
        return {x1: r.x1 * z + pan.x, y1: r.y1 * z + pan.y, x2: r.x2 * z + pan.x, y2: r.y2 * z + pan.y};
      }
    };
    var vistas = [], tarjetas = [], anfitriones = [], marcos = {};
    halladas.forEach(function (h) {
      var nodo = cy.getElementById(h.id);
      if (nodo.empty()) { return; }
      if (nivel === 'l') {
        nodo.ancestors('.ubicacion.arriba').forEach(function (u) { marcos[u.id()] = true; });
      }
      if (seVe(nodo, nivel)) { vistas.push(nodo); return; }
      var simbolo = nivel === 'l' ? cy.getElementById('f' + h.pk) : cy.collection();
      if (simbolo.nonempty()) {
        // su símbolo de lejos, con el halo; si es pequeño, también sacada, pegada a él
        vistas.push(simbolo);
        if (!pequeno(simbolo, z)) { return; }
        var s = simbolo.renderedPosition();
        tarjetas.push({h: h, nodo: nodo, x: s.x, y: s.y, junto: simbolo});
        return;
      }
      var a = ancla(cy, nodo, nivel);
      if (a.anfitrion) { anfitriones.push(a.anfitrion); }
      tarjetas.push({h: h, nodo: nodo, x: a.x * z + pan.x, y: a.y * z + pan.y, anfitrion: a.anfitrion || null,
                     junto: a.anfitrion || null});
    });
    var conClases = [version, nivel, mapa.verRedes()].join('|');
    if (conClases !== marcado) {
      marcado = conClases;
      var resaltadas = cy.collection(vistas);
      var anfitrionas = cy.collection(anfitriones).difference(resaltadas);
      resaltadas = resaltadas.union(resaltadas.edgesWith(resaltadas));   // los cables entre dos halladas
      // lo demás que se ve en este nivel, atenuado (lo que no se ve, no: cambiarle la clase cuesta y no se ve)
      atenuadas = cy.elements().filter(function (e) {
        return ATENUABLE.test(e.data('tipo') || '') && seVe(e, nivel);
      }).difference(resaltadas).difference(anfitrionas);
      cy.batch(function () {
        marca(cy, 'hallada', resaltadas);
        marca(cy, 'anfitriona', anfitrionas);
        marca(cy, 'no-hallada', atenuadas);
      });
    }
    var tallas = new Tallas();
    cy.batch(function () { enmarca(cy, marcos, z, tallas); });
    var sitios = situa(cy, tarjetas, vistas, nivel, pantalla, c, tallas);
    // el texto atenuado que tapa algo sacado, sin él
    cy.batch(function () { marca(cy, 'tapada', tapadas(cy, sitios, atenuadas)); });
  }

  // los tamaños fijos en la pantalla de lo propio, solo donde han cambiado (con el zoom) y juntos los iguales. Los de
  // las sacadas, en sus datos (enDatos: el estilo los lee de ahí), con una llamada para todas las de una forma:
  // Cytoscape vuelve a calcular su estilo una vez, al pintar (con style(), lo calcula propiedad a propiedad: con
  // cientos de sacadas, el doble). Los de los fondos, los marcos y las líneas (pocos), con style()
  var tallasPuestas = new WeakMap();
  function Tallas() { this.grupos = {}; }
  Tallas.prototype.pide = function (e, valores, enDatos, firma) {
    firma = (enDatos ? 'datos ' : 'estilo ') + (firma || JSON.stringify(valores));
    if (tallasPuestas.get(e[0]) === firma) { return; }
    tallasPuestas.set(e[0], firma);
    (this.grupos[firma] = this.grupos[firma] || {valores: valores, enDatos: enDatos, eles: []}).eles.push(e[0]);
  };
  Tallas.prototype.pon = function (cy) {
    var grupos = this.grupos;
    Object.keys(grupos).forEach(function (k) {
      var g = grupos[k], eles = cy.collection(g.eles);
      if (g.enDatos) { eles.data(g.valores); } else { eles.style(g.valores); }
    });
    this.grupos = {};
  };

  // lo propio que había (por id), lo que sigue y lo que entra: uno con ese id que ya estaba se queda (con sus datos y
  // sus clases de ahora, si han cambiado, y en su sitio); si no, uno nuevo. Con cada elemento que entra o sale,
  // Cytoscape vuelve a ordenar todo el mapa para pintarlo. A igual z-index, Cytoscape pinta encima lo que entró después:
  // por eso el de lo sacado va en sus datos (capa), y lo que se queda no tapa distinto según lo buscado antes
  var firmas = new WeakMap();
  function Propios(cy, selector) {
    var habia = this.habia = {};
    this.cy = cy;
    this.sigue = {};
    cy.elements(selector).forEach(function (e) { habia[e.id()] = e; });
  }
  // (con, los datos que solo se ponen al crearlo: los demás los cambia Tallas)
  Propios.prototype.pon = function (def, posicion, con) {
    var d = def.data, e = this.habia[d.id];
    if (e && e.isEdge() && (e.data('source') !== d.source || e.data('target') !== d.target)) {
      e.remove();
      e = null;
    }
    this.sigue[d.id] = true;
    var firma = JSON.stringify(d) + '|' + (def.classes || '');
    if (!e) {
      e = this.cy.add(Object.assign({}, def, {data: Object.assign({}, d, con)}, posicion ? {position: posicion} : {}));
      firmas.set(e[0], firma);
      return e;
    }
    if (firmas.get(e[0]) !== firma) {
      firmas.set(e[0], firma);
      e.data(d);
      e.classes(def.classes || '');
    }
    if (posicion) {
      var p = e.position();
      if (Math.abs(p.x - posicion.x) > 1e-9 || Math.abs(p.y - posicion.y) > 1e-9) { e.position(posicion); }
    }
    return e;
  };
  // fuera lo que ya no está
  Propios.prototype.quita = function () {
    var habia = this.habia, sigue = this.sigue;
    Object.keys(habia).forEach(function (id) { if (!sigue[id]) { habia[id].remove(); } });
  };

  // de lejos, un marco en cada ubicación de arriba con algo hallado (su borde, de MARCO px en la pantalla)
  function enmarca(cy, marcos, z, tallas) {
    var propios = new Propios(cy, '.marco-halladas');
    Object.keys(marcos).forEach(function (id) {
      var r = recuadro(cy, id);
      if (!r) { return; }
      var n = propios.pon({group: 'nodes', classes: 'marco-halladas', data: {id: 'qm-' + id, tipo: 'marco-halladas'}},
                          {x: (r.x1 + r.x2) / 2, y: (r.y1 + r.y2) / 2});
      tallas.pide(n, {width: r.x2 - r.x1, height: r.y2 - r.y1, 'border-width': MARCO / z}, false);
    });
    tallas.pon(cy);
    propios.quita();
  }

  // dónde va cada sacada (en la pantalla) y sus nodos (en el mapa): los bloques, su forma, su hueco y sus sacadas en
  // filas. Devuelve dónde ha ido cada bloque (en la pantalla)
  function situa(cy, tarjetas, vistas, nivel, pantalla, c, tallas) {
    var z = cy.zoom(), pan = cy.pan(), familia = c.letra;
    var propios = new Propios(cy, '.sacada, .fondo-sacadas, .linea-sacadas');
    if (!tarjetas.length) {
      faltan = 0;
      muchas(false, 0);
      cy.batch(function () { propios.quita(); });
      return [];
    }
    tarjetas.forEach(function (t) {
      var d = t.nodo.data(), info = d.info || {};
      t.etiquetas = [corta(d.nombre) + (info.ip ? '\n' + info.ip : ''), corta(d.nombre)];
    });
    var lista = bloques(cy, tarjetas, nivel, pantalla);
    var limites = {x1: 8, y1: 8, x2: pantalla.ancho - 8, y2: pantalla.alto - 8};
    var vista = {ancho: limites.x2 - limites.x1, alto: limites.y2 - limites.y1};
    // la forma: la mayor con la que lo sacado que se ve no llena lo que se ve
    var forma = COMPLETA;
    for (;;) {
      var area = 0;
      lista.forEach(function (b) {
        mideBloque(b, forma, familia, vista);
        if (b.visible) { area += (b.ancho + b.aire) * (b.alto + b.aire); }
      });
      if (forma === ICONO || area <= LLENO[forma] * vista.ancho * vista.alto) { break; }
      forma++;
    }
    // los pegados a un símbolo primero; después, los que se ven, de arriba abajo
    lista.sort(function (p, q) {
      return (q.junto ? 1 : 0) - (p.junto ? 1 : 0) || (q.visible ? 1 : 0) - (p.visible ? 1 : 0) || p.y - q.y ||
        p.x - q.x;
    });
    // la nota (un obstáculo) dice si son muchas y cuántas no caben, primero las de la vez anterior. Si alguna no cabe,
    // todas más pequeñas (hasta el punto), mientras así quepan más. Si con lo que dice la nota cambia de alto, otra vez
    // con su alto nuevo
    muchas(forma >= ICONO, faltan);
    var alto = aviso ? aviso.offsetHeight : 0;
    faltan = reparte(cy, lista, vistas, nivel, forma, familia, limites, vista);
    while (faltan && forma < PUNTO) {
      var menos = reparte(cy, lista, vistas, nivel, forma + 1, familia, limites, vista);
      if (menos >= faltan) {
        reparte(cy, lista, vistas, nivel, forma, familia, limites, vista);
        break;
      }
      forma++;
      faltan = menos;
    }
    muchas(forma >= ICONO, faltan);
    for (var vez = 0; vez < 3 && aviso && aviso.offsetHeight !== alto; vez++) {
      alto = aviso.offsetHeight;
      faltan = reparte(cy, lista, vistas, nivel, forma, familia, limites, vista);
      muchas(forma >= ICONO, faltan);
    }
    // en el mapa: cada sacada, en su celda (en filas, por nombre); detrás de un bloque de varias, su fondo; de un
    // bloque lejos de su sitio (el símbolo al que va pegado, el marco de su ubicación), una línea fina hasta él. Lo
    // que ya estaba (al parar el zoom, casi todo), en su sitio nuevo y con el tamaño de este zoom (Propios, Tallas), y
    // cada una encima de las de antes (data.capa)
    var enMapa = function (x, y) { return {x: (x - pan.x) / z, y: (y - pan.y) / z}; };
    var tamanos = [LADO, LADO, LADO_ICONO, LADO_PUNTO].map(function (lado, forma) {
      var t = {lado: lado / z, letra: LETRA / z, borde: BORDE / z, margen: MARGEN / z, relleno: RELLENO / z,
               halo: [HALO, HALO, HALO_ICONO, HALO_PUNTO][forma] / z};
      return {datos: t, firma: JSON.stringify(t)};
    });
    var capaFondo = 0, capaSacada = CAPA_SACADAS;
    cy.batch(function () {
      lista.forEach(function (b) {
        var r = b.sitio, icono = b.forma >= ICONO, desde = null, tamano = tamanos[b.forma];
        if (!r) { return; }
        if (b.borde) {
          // un fondo: lo atenuado de debajo no asoma entre ellas
          desde = propios.pon({group: 'nodes', classes: 'fondo-sacadas', data: {id: 'qf' + b.clave,
                                                                                tipo: 'fondo-sacadas',
                                                                                capa: capaFondo++}},
                              enMapa((r.x1 + r.x2) / 2, (r.y1 + r.y2) / 2));
          tallas.pide(desde, {width: (r.x2 - r.x1) / z, height: (r.y2 - r.y1) / z, 'border-width': 1 / z}, false);
        }
        b.tarjetas.forEach(function (t, k) {
          var fila = Math.floor(k / b.columnas), columna = k % b.columnas;
          var x1 = r.x1 + b.borde + columna * (b.celda[0] + b.aire), y1 = r.y1 + b.borde + fila * (b.celda[1] + b.aire);
          var d = t.nodo.data();
          var datos = mapa.pinta({id: 'q' + t.h.pk, tipo: 'sacada', de: d.id, nombre: d.nombre,
                                  etiqueta: icono ? '' : t.etiquetas[b.forma], icono: d.icono, color: d.color,
                                  capa: capaSacada++}, c);
          var clases = ['sacada'].concat(['mv', 'de-red', 'apagada', 'averiada'].filter(function (x) {
            return t.nodo.hasClass(x);
          }));
          // sin seleccionarse ella: al pulsarla, mapa.js selecciona su máquina (y así sigue al volver a leer el mapa)
          var nodo = propios.pon({group: 'nodes', data: datos, classes: clases.join(' '), selectable: false},
                                 enMapa(x1 + t.caja.x, y1 + b.celda[1] / 2), tamano.datos);
          tallas.pide(nodo, tamano.datos, true, tamano.firma);
          desde = desde || nodo;
        });
        var hasta = b.hasta || (b.arriba ? cy.getElementById('qm-' + b.arriba) : null);
        var junto = b.junto || b.recuadro;
        if (!hasta || hasta.empty() || !junto) { return; }
        var m = 3 * b.aire;
        if (r.x1 < junto.x2 + m && junto.x1 - m < r.x2 && r.y1 < junto.y2 + m && junto.y1 - m < r.y2) { return; }
        var linea = propios.pon({group: 'edges', classes: 'linea-sacadas',
                                 data: {id: 'ql' + b.clave, source: desde.id(), target: hasta.id(),
                                        tipo: 'linea-sacadas'}});
        tallas.pide(linea, {width: LINEA / z}, false);
      });
      tallas.pon(cy);
      propios.quita();
    });
    return lista.filter(function (b) { return b.sitio; }).map(function (b) { return b.sitio; });
  }

  // el sitio de cada bloque (b.sitio, en la pantalla), uno a uno en el orden de la lista: con la forma de todos y, si
  // no hay hueco, con una más pequeña (hasta el punto); si ni así, pisando lo que no es duro (de lejos, los símbolos
  // no hallados de las pasarelas y los hipervisores y los nombres de las sedes). Si tampoco, uno que se ve no se saca
  // (b.sitio null: no cabe en la pantalla; al acercarse, sí) y uno que no se ve (fuera de la pantalla), en su ancla.
  // Devuelve cuántas sacadas no caben
  function reparte(cy, lista, vistas, nivel, forma, familia, limites, vista) {
    var rejilla = new Rejilla(64), sinSitio = 0;
    vistas.forEach(function (n) { rejilla.ocupa(n.renderedBoundingBox(MEDIDA), true); });
    [aviso, document.getElementById('mapa-redes-aviso'), document.getElementById('mapa-panel')].forEach(function (el) {
      var r = tapado(cy, el, 6);
      if (r) { rejilla.ocupa(r, true); }
    });
    if (nivel === 'l') {
      cy.nodes('.lejano').not('.oculto').forEach(function (n) { rejilla.ocupa(n.renderedBoundingBox(MEDIDA)); });
      cy.nodes('.sede').forEach(function (n) { rejilla.ocupa(n.renderedBoundingBox(SOLO_TEXTO)); });
    }
    lista.forEach(function (b) {
      if (b.forma !== forma) { mideBloque(b, forma, familia, vista); }
      var r = hueco(b, rejilla, limites, false);
      while (!r && b.forma < PUNTO) {
        mideBloque(b, b.forma + 1, familia, vista);
        r = hueco(b, rejilla, limites, false);
      }
      if (!r) { r = hueco(b, rejilla, limites, true); }
      if (!r && b.visible) {
        b.sitio = null;
        sinSitio += b.tarjetas.length;
        return;
      }
      if (!r) {
        var x1 = b.x - b.ancho / 2, y1 = b.y - b.alto / 2;
        r = {x1: x1, y1: y1, x2: x1 + b.ancho, y2: y1 + b.alto};
      }
      rejilla.ocupa(r, true);
      b.sitio = r;
    });
    return sinSitio;
  }

  // lo atenuado con texto que queda debajo de algo sacado (él o su texto: el de un grupo «NAS ×7» con una de sus NAS
  // encima parecería de ella): primero, por su sitio, lo que podría (sin medir nada); de eso, lo que de verdad toca un
  // bloque
  function tapadas(cy, sitios, tenues) {
    if (!sitios.length) { return cy.collection(); }
    var rejilla = new Rejilla(128);
    sitios.forEach(function (r) { rejilla.ocupa(r, true); });
    return tenues.nodes().filter(function (n) {
      if (!CON_TEXTO.test(n.data('tipo'))) { return false; }
      var p = n.renderedPosition(), w = Math.max(160, (n.data('ancho') || 0) * cy.zoom() / 2 + 20);
      if (rejilla.libre({x1: p.x - w, y1: p.y - 120, x2: p.x + w, y2: p.y + 160})) { return false; }
      var t = n.renderedBoundingBox(MEDIDA);
      return isFinite(t.x1) && t.w > 0 && !rejilla.libre(t);
    });
  }

  // la línea de la nota que dice que son muchas: para ver sus nombres (si, el texto de la página) o, si algunas no
  // caben en la pantalla, cuántas (solo lo que cambia: cambiar la nota vuelve a calcular la página)
  var lineaMuchas = document.getElementById('mapa-busqueda-muchas');
  var TEXTO_MUCHAS = lineaMuchas ? lineaMuchas.textContent : '';
  function muchas(si, sinSitio) {
    if (!lineaMuchas) { return; }
    var texto = sinSitio ? 'Son muchas para verlas todas: ' + (sinSitio === 1 ? '1 no cabe' : sinSitio + ' no caben') +
      ' en la pantalla; acércate o afina la búsqueda.' : TEXTO_MUCHAS;
    if (lineaMuchas.textContent !== texto) { lineaMuchas.textContent = texto; }
    var ver = !!(si || sinSitio);
    if (lineaMuchas.hidden === ver) { lineaMuchas.hidden = !ver; }
  }

  function aplica(ajustar) {
    var cy = mapa.cy();
    if (!cy || !buscada) { return; }
    if (!indice) { indice = indexa(cy); }
    halladas = indice.filter(function (m) {
      return buscada.palabras.every(function (p) { return casa(p, m); });
    });
    version++;
    if (ajustar) {
      // todo el mapa (si ya se ve así, como al buscar otra vez, nada: no se vuelve a pintar lo de lejos). Lo sacado de
      // antes no cuenta, y coloca lo pone a este zoom antes de pintarse; ni las que no cabían
      faltan = 0;
      var vista = todoElMapa(cy), pan = cy.pan();
      if (vista && (Math.abs(vista.zoom / cy.zoom() - 1) > 1e-6 || Math.abs(vista.pan.x - pan.x) > 0.5 ||
                    Math.abs(vista.pan.y - pan.y) > 0.5)) {
        mapa.mira(vista);
      }
    }
    escribe();
    coloca(true);
  }

  function busca(q) {
    var lista = palabras(q);
    if (!lista.length) { quita(); return; }
    buscada = {q: String(q).trim().slice(0, 200), palabras: lista};
    if (mapa.resaltada()) { mapa.resalta(''); }
    aplica(true);
    pideFuera();
  }

  // el zoom se ha parado (mapa.js avisa a los ESPERA ms sin moverse: con la rueda, tras cada paso): si ha cambiado el
  // nivel (lo que se ve), se coloca en seguida; si no, cuando lleve QUIETO ms más parado (si se sigue moviendo, nada:
  // ver arranca). Mientras, lo sacado crece o mengua con el mapa; al colocarlo, se mueve y cambia de tamaño
  var QUIETO = 250;
  function alPararse() {
    window.clearTimeout(espera);
    if (!buscada) { return; }
    if (mapa.nivel() !== nivelColocado) {
      coloca(false);
    } else {
      espera = window.setTimeout(function () { coloca(false); }, QUIETO);
    }
  }

  function quita() {
    window.clearTimeout(espera);
    buscada = null;
    halladas = [];
    fuera = null;
    pedido++;
    colocado = '';
    marcado = '';
    atenuadas = null;
    faltan = 0;
    caja.value = '';
    var cy = mapa.cy();
    if (cy) {
      cy.batch(function () {
        cy.remove(PROPIOS);
        cy.elements('.hallada, .no-hallada, .anfitriona, .tapada').removeClass(CLASES);
      });
    }
    muchas(false, 0);
    escribe();
  }

  // al pulsar una: el mapa, en el nivel en el que se ve, centrado en ella (el panel lo abre mapa.js: data.de)
  function va(nodo) {
    var cy = mapa.cy();
    var m = cy.getElementById(nodo.data('de') || '');
    if (m.empty() || !m.hasClass('maquina')) { return; }
    var u = mapa.umbrales();
    var z = (m.data('niveles') || '').indexOf('m') >= 0 ? (u.medio + u.cerca) / 2 : u.cerca * 1.25;
    var p = m.position();
    window.setTimeout(function () {
      // las sacadas, fuera mientras se acerca (con el zoom crecerían); al pararse, se vuelven a colocar
      cy.remove(PROPIOS);
      colocado = '';
      cy.stop();
      cy.animate({zoom: z, pan: {x: cy.width() / 2 - p.x * z, y: cy.height() / 2 - p.y * z}},
                 {duration: 450, easing: 'ease-in-out-cubic'});
    }, 0);
  }

  // ---------------------------------------------------------------------------------------------- la nota
  function segura(url) { return typeof url === 'string' && /^\/(?!\/)/.test(url); }

  function escribe() {
    document.querySelectorAll('[data-mapa-buscar-quitar]').forEach(function (b) {
      if (b.closest('#mapa-buscar')) { b.hidden = !buscada && !caja.value; }
    });
    if (!aviso) { return; }
    aviso.hidden = !buscada;
    if (!buscada) { return; }
    var n = halladas.length, q = '«' + buscada.q + '»';
    document.getElementById('mapa-busqueda-texto').textContent = n
      ? (n === 1 ? '1 máquina' : n + ' máquinas') + ' en el mapa con ' + q
      : 'Ninguna máquina del mapa con ' + q;
    var bloque = document.getElementById('mapa-busqueda-fuera');
    var lista = document.getElementById('mapa-busqueda-fuera-lista');
    lista.replaceChildren();
    var hay = fuera && fuera.q === buscada.q && fuera.total > 0;
    bloque.hidden = !hay;
    if (!hay) { return; }
    document.getElementById('mapa-busqueda-fuera-texto').textContent = fuera.total === 1
      ? '1 resultado no sale en el mapa:' : fuera.total + ' resultados no salen en el mapa:';
    (fuera.lista || []).forEach(function (f) {
      var li = document.createElement('li');
      if (segura(f.url)) {
        var a = document.createElement('a');
        a.href = f.url;
        a.textContent = f.nombre;
        li.appendChild(a);
      } else {
        li.appendChild(document.createTextNode(f.nombre));
      }
      var s = document.createElement('span');
      s.className = 'text-secondary ms-1';
      s.textContent = '(' + f.motivo + ')';
      li.appendChild(s);
      lista.appendChild(li);
    });
    var mas = fuera.total - (fuera.lista || []).length;
    if (mas > 0) {
      var li = document.createElement('li');
      li.className = 'text-secondary';
      li.textContent = 'y ' + mas + ' más';
      lista.appendChild(li);
    }
  }

  // las que coinciden y no salen en el mapa: las dice el servidor, con los filtros de la página. Al volver a leer el
  // mapa, la nota de antes sigue hasta que llega la nueva
  function pideFuera() {
    if (!buscada || !urlFuera) { return; }
    var este = ++pedido, q = buscada.q;
    if (fuera && fuera.q !== q) { fuera = null; }
    var params = new URLSearchParams(mapa.consulta());
    params.set('q', q);
    window.fetch(urlFuera + '?' + params.toString(), {
      credentials: 'same-origin', headers: {Accept: 'application/json'}
    }).then(function (r) {
      if (!r.ok) { throw new Error(String(r.status)); }
      return r.json();
    }).then(function (datos) {
      if (este === pedido && buscada && buscada.q === q) {
        var alto = aviso.offsetHeight;
        fuera = datos;
        escribe();
        if (aviso.offsetHeight !== alto) { coloca(true); }    // la nota tapa otra cosa: otra vez
      }
    }).catch(function () { /* sin la nota de lo que no sale: lo del mapa sigue */ });
  }

  // ---------------------------------------------------------------------------------------------- enganches
  mapa.extiende({
    estilo: estilo,
    // con el mapa: la caja (sin él no sirve) y, al pulsar algo hallado, acercarse a ello
    arranca: function () {
      formulario.hidden = false;
      mapa.cy().on('tap', 'node.sacada, node.lejano.hallada', function (ev) { va(ev.target); });
      // mientras se mueve el zoom (la rueda, el pellizco, al ir a una sacada), nada que espere a que se pare
      mapa.cy().on('zoom', function () { window.clearTimeout(espera); });
    },
    // datos nuevos (al volver a leer, o con otros filtros): la misma búsqueda, sin mover el mapa
    datos: function () {
      indice = null;
      if (buscada) {
        aplica(false);
        pideFuera();
      }
    },
    // el zoom parado (mapa.js avisa a los ESPERA ms): lo sacado, para ese zoom, cuando lleve un rato parado
    zoom: alPararse,
    // otro tamaño del mapa (la ventana, un teléfono girado): lo sacado, dentro de lo que se ve ahora
    tamano: function () { coloca(false); },
    // «Ver redes»: las redes y sus líneas que aparecen, atenuadas; y el aviso de las que de lejos no caben, que sale o
    // se va, es un obstáculo
    redes: function () { if (buscada) { coloca(true); } },
    red: function () { if (buscada) { quita(); } },
    escape: function () {
      if (!buscada) { return false; }
      quita();
      return true;
    }
  });

  formulario.addEventListener('submit', function (ev) {
    ev.preventDefault();
    busca(caja.value);
  });
  caja.addEventListener('keydown', function (ev) {
    if (ev.key === 'Escape') {
      ev.preventDefault();
      quita();
    }
  });
  caja.addEventListener('input', function () { escribe(); });
  document.addEventListener('click', function (ev) {
    var boton = ev.target.closest('[data-mapa-buscar-quitar]');
    if (!boton) { return; }
    ev.preventDefault();
    quita();
    if (boton.closest('#mapa-buscar')) { caja.focus(); }
  });
})();
