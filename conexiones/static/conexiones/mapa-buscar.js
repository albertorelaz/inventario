/* El buscador del mapa de red (conexiones/mapa_buscar.py), en la barra del mapa. Se engancha a mapa.js por
   window.inventarioMapa y se carga detrás de él, con src (sin JavaScript en línea). Se escribe algo (un nombre, una IP,
   una MAC, un modelo, un fabricante, un número de serie, una categoría) y, con Intro:
   - el mapa se aleja hasta verse entero y se resaltan a la vez todas las máquinas que coinciden, con un halo; lo
     demás se atenúa (no hay «1 de 3»: se ven todas);
   - las que en ese nivel no se dibujan (de lejos, casi todas; una virtual dentro de su hipervisor; una de un grupo
     «NAS ×7») se «sacan»: un nodo aparte (data.tipo 'sacada') con su icono (el de máquina virtual, una virtual), su
     nombre y su IP, de un tamaño fijo en la pantalla como lo demás de lejos, cerca de donde está (una virtual, junto a
     su hipervisor) y sin pisarse unas con otras ni con los símbolos de lejos. Solo ellas: lo demás, como siempre;
   - al pulsar una, el mapa se acerca a ella en el nivel en el que se ve (una virtual, de cerca, dentro de su
     hipervisor) y el panel dice sus datos;
   - abajo a la izquierda, cuántas hay en el mapa y las que coinciden pero no salen en él (en una ubicación oculta,
     fuera de los filtros, retiradas...), con su ficha y por qué: eso lo dice el servidor (data-buscar), con los
     filtros de la página;
   - Esc (en la caja, o en el mapa sin el panel abierto) o la × la quitan; al volver a leer el mapa (cada pocos
     minutos, o con otros filtros) se vuelve a aplicar.
   Busca en los datos del mapa ya leídos (al momento), con las reglas de mapa_buscar.Busqueda: sin tildes, mayúsculas
   ni separadores; varias palabras, todas; IPs por su principio; MACs de cualquier forma. Con «Redes»: buscar quita la
   red resaltada, y elegir una red quita la búsqueda. Todo lo que escribe, como texto (textContent). */
(function () {
  'use strict';

  var mapa = window.inventarioMapa;
  var formulario = document.getElementById('mapa-buscar');
  if (!mapa || !formulario) { return; }
  var caja = document.getElementById('mapa-buscar-texto');
  var aviso = document.getElementById('mapa-busqueda');
  var urlFuera = formulario.dataset.buscar;
  // en la pantalla (px): el icono de una sacada, su letra, el aire entre dos y las letras de su nombre
  var LADO = 26, LETRA = 12, HUECO = 5, LETRAS = 24;
  var LLENO = 0.25;           // si lo sacado ocuparía más que esto de lo que se ve, con el nombre solo
  var ALEJA = 0.5;            // para que quepa lo sacado, como mucho hasta este zoom (por el de todo el mapa)
  var buscada = null;         // la búsqueda activa: {q, palabras}
  var indice = null;          // las máquinas del mapa, para buscar: [{id, pk, texto, ips, macs}]
  var halladas = [];          // las del índice que coinciden
  var fuera = null;           // lo que dice el servidor de las que no salen: {q, total, lista}
  var pedido = 0, version = 0, colocado = '';

  // ---------------------------------------------------------------------------------------------- las reglas
  // las mismas que mapa_buscar.py (Palabra, Busqueda)
  var RE_RED = /^(?:\d{1,3}\.){3}\d{1,3}\/\d{1,2}$/;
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
    var p = {texto: normaliza(w), ip: null, red: null, mac: null};
    if (RE_RED.test(w)) {
      var r = red(w);
      if (r) { p.red = r; p.texto = null; }
      return p;
    }
    if (RE_PRINCIPIO_IP.test(w)) {
      p.ip = w;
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
      (p.ip && m.ips.some(function (ip) { return ip.indexOf(p.ip) === 0; })) ||
      (p.red && m.ips.some(function (ip) {
        var n = ipv4(ip);
        return n !== null && n >= p.red.desde && n < p.red.desde + p.red.cuantas;
      })) ||
      (p.mac && m.macs.some(function (mac) { return mac.indexOf(p.mac) >= 0; })));
  }

  // lo que se busca de cada máquina del mapa: su nombre, su categoría, su fabricante, su modelo y su número de serie
  // (normalizados), sus IPs y sus MACs (solo sus cifras)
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
    });
  }

  // ---------------------------------------------------------------------------------------------- el estilo
  function variable(nombre, defecto) {
    return getComputedStyle(document.body).getPropertyValue(nombre).trim() || defecto;
  }

  // lo hallado, con un halo amarillo (como un rotulador); lo demás que se ve, atenuado (las ubicaciones y las sedes no
  // se tocan: ver ATENUABLE); el símbolo del hipervisor de unas virtuales sacadas, a medias. Las sacadas, como una
  // máquina de lejos pero con su nombre a la derecha, de un tamaño fijo en la pantalla (coloca lo pone en sus datos)
  function estilo(c) {
    var marca = variable('--tblr-yellow', '#f59f00');
    return [
      {selector: '.no-hallada', style: {opacity: 0.16}},
      {selector: 'node.anfitriona', style: {opacity: 0.55}},
      {selector: 'node.hallada', style: {'underlay-color': marca, 'underlay-opacity': 0.6, 'underlay-padding': 8,
                                         'underlay-shape': 'round-rectangle', 'z-index': 20}},
      {selector: 'node.lejano.hallada', style: {'underlay-padding': 'data(halo)'}},
      {selector: 'edge.hallada', style: {opacity: 1}},
      // su tamaño, fijo en la pantalla: en sus datos (lado, letra, borde...: ya divididos por el zoom)
      {selector: 'node.sacada', style: {
        shape: 'round-rectangle', width: 'data(lado)', height: 'data(lado)', 'background-color': c.fondo,
        'border-width': 'data(borde)', 'border-color': 'data(colorBorde)', 'background-image': 'data(img)',
        'background-fit': 'none',
        'background-width': '70%', 'background-height': '70%', 'background-clip': 'none', label: 'data(etiqueta)',
        'text-wrap': 'wrap', 'text-max-width': 1000, 'text-halign': 'right', 'text-valign': 'center',
        'text-margin-x': 'data(margen)', 'font-size': 'data(letra)', 'font-weight': 600, 'line-height': 1.2,
        color: c.texto, 'min-zoomed-font-size': 0, 'text-background-color': c.fondo, 'text-background-opacity': 0.92,
        'text-background-padding': 'data(relleno)', 'text-background-shape': 'round-rectangle',
        'underlay-color': marca, 'underlay-opacity': 0.6, 'underlay-padding': 'data(halo)',
        'underlay-shape': 'round-rectangle', 'z-index': 100, 'z-compound-depth': 'top'}},
      {selector: 'node.sacada.de-red', style: {shape: 'round-hexagon'}},
      {selector: 'node.sacada.apagada', style: {'border-style': 'dashed'}},
      {selector: 'node.sacada.averiada', style: {'border-color': c.peligro}},
      // detrás de un bloque de varias, un fondo; de un bloque lejos de su sitio, una línea fina hasta él
      {selector: 'node.fondo-sacadas', style: {shape: 'round-rectangle', 'background-color': c.fondo,
                                               'background-opacity': 0.9, 'border-color': marca, 'border-opacity': 0.7,
                                               'z-index': 99, 'z-compound-depth': 'top', events: 'no'}},
      {selector: 'edge.linea-sacadas', style: {'line-color': marca, width: 'data(ancho)', opacity: 0.9,
                                               'curve-style': 'straight', 'z-index': 98, 'z-compound-depth': 'top',
                                               events: 'no'}},
      // de lejos, un marco del color del halo en cada ubicación con algo hallado (un nodo aparte: cambiar la clase de
      // una ubicación vuelve a calcular el estilo de todo lo de dentro)
      {selector: 'node.marco-halladas', style: {shape: 'round-rectangle', 'background-color': marca,
                                                'background-opacity': 0.05, 'border-color': marca, 'z-index': 1,
                                                'z-compound-depth': 'bottom', events: 'no'}}
    ];
  }

  // ---------------------------------------------------------------------------------------------- dónde va cada una
  function seVe(nodo, nivel) {
    return (nodo.data('niveles') || '').indexOf(nivel) >= 0 && !nodo.hasClass('sin-redes');
  }

  // dónde se saca una que no se ve: de lejos, una virtual junto al símbolo de su hipervisor (o el de «12
  // hipervisores» de su ubicación), y lo mismo un hipervisor sin símbolo propio; si no, donde está de cerca (en su
  // ubicación; en el medio, en el hueco de las virtuales o de su grupo)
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

  // dónde van las sacadas (en las unidades del mapa), en bloques: de lejos, las de cada ubicación de arriba juntas,
  // en filas y por nombre, donde están de cerca, y las virtuales de cada hipervisor justo debajo de su símbolo; en el
  // medio, cada una en su sitio. Cada bloque, en el primer hueco libre alrededor de su ancla (de una fila o una
  // columna en otra, de más cerca a más lejos), sin pisar otro bloque ni un obstáculo y, si su ancla se ve, dentro de
  // lo que se ve. Sin hueco, con el nombre solo (sin la IP); si tampoco, en su ancla
  var VUELTAS = 12;
  var desplazamientos = {};
  function alrededor(ancho, alto) {
    var clave = Math.max(1, Math.min(40, Math.round(ancho / alto * 4)));
    if (!desplazamientos[clave]) {
      var lista = [], r = clave / 4;
      for (var i = -VUELTAS; i <= VUELTAS; i++) {
        for (var j = -VUELTAS; j <= VUELTAS; j++) { lista.push([i, j]); }
      }
      lista.sort(function (a, b) {
        return (a[0] * a[0] * r * r + a[1] * a[1]) - (b[0] * b[0] * r * r + b[1] * b[1]) || a[1] - b[1] || a[0] - b[0];
      });
      desplazamientos[clave] = lista;
    }
    return desplazamientos[clave];
  }

  // lo ocupado, en casillas (para no mirar todos los rectángulos con cada uno)
  function Rejilla(celda) {
    this.celda = celda;
    this.casillas = {};
  }
  Rejilla.prototype.recorre = function (r, f) {
    var c = this.celda;
    for (var i = Math.floor(r.x1 / c); i <= Math.floor(r.x2 / c); i++) {
      for (var j = Math.floor(r.y1 / c); j <= Math.floor(r.y2 / c); j++) {
        if (f(i + ',' + j) === false) { return false; }
      }
    }
    return true;
  };
  Rejilla.prototype.libre = function (r) {
    var casillas = this.casillas;
    return this.recorre(r, function (k) {
      return !(casillas[k] || []).some(function (o) {
        return r.x1 < o.x2 && o.x1 < r.x2 && r.y1 < o.y2 && o.y1 < r.y2;
      });
    });
  };
  Rejilla.prototype.ocupa = function (r) {
    var casillas = this.casillas;
    this.recorre(r, function (k) { (casillas[k] = casillas[k] || []).push(r); });
  };

  function dentro(r, l) { return r.x1 >= l.x1 && r.x2 <= l.x2 && r.y1 >= l.y1 && r.y2 <= l.y2; }

  function rectangulo(bb) { return {x1: bb.x1, y1: bb.y1, x2: bb.x2, y2: bb.y2}; }

  var MEDIDA = {includeLabels: true, includeOverlays: false, includeUnderlays: false};

  // el tamaño de cada sacada de un bloque (su icono y su nombre a la derecha), el de sus celdas (todas iguales) y el
  // del bloque, en filas de como mucho `maximo` y con su borde (el del fondo, si son varias)
  function mideBloque(b, aire) {
    b.celda = [0, 0];
    b.tarjetas.forEach(function (t) {
      var bb = t.tarjeta.boundingBox(MEDIDA), p = t.tarjeta.position();
      t.ancho = bb.x2 - bb.x1;
      t.alto = bb.y2 - bb.y1;
      t.izquierda = p.x - bb.x1;      // de su borde izquierdo (el del icono) a su nodo
      t.arriba = p.y - bb.y1;
      b.celda = [Math.max(b.celda[0], t.ancho), Math.max(b.celda[1], t.alto)];
    });
    var n = b.tarjetas.length;
    b.borde = n > 1 ? 2 * aire : 0;
    b.columnas = Math.max(1, Math.min(n, b.maximo || n, Math.round(Math.sqrt(n / 2)) || 1));
    b.filas = Math.ceil(n / b.columnas);
    b.ancho = b.columnas * b.celda[0] + (b.columnas - 1) * aire + 2 * b.borde;
    b.alto = b.filas * b.celda[1] + (b.filas - 1) * aire + 2 * b.borde;
  }

  function corte(a, l) {
    return {x1: Math.max(a.x1, l.x1), y1: Math.max(a.y1, l.y1), x2: Math.min(a.x2, l.x2), y2: Math.min(a.y2, l.y2)};
  }

  // el primer hueco libre para un bloque. Las virtuales de un hipervisor, pegadas a su símbolo (debajo, a un lado o
  // encima: así se ve de cuál son), dentro de su ubicación o, si no caben, de lo que se ve. Si no, alrededor de su
  // ancla: dentro de su ubicación (si cabe), de lo que se ve (si su ancla se ve) y, con dondeSea, donde sea
  function hueco(b, rejilla, limites, aire, dondeSea) {
    var x0 = b.x - b.ancho / 2, y0 = b.y - b.alto / 2;
    var intentos = [];
    if (b.recuadro) { intentos.push(corte(b.recuadro, limites)); }
    if (dentro({x1: x0, y1: y0, x2: x0 + b.ancho, y2: y0 + b.alto}, limites)) { intentos.push(limites); }
    intentos = intentos.filter(function (l) { return l.x2 - l.x1 >= b.ancho && l.y2 - l.y1 >= b.alto; });
    if (dondeSea || !intentos.length) { intentos.push(null); }
    function prueba(x1, y1, l) {
      var r = {x1: x1, y1: y1, x2: x1 + b.ancho, y2: y1 + b.alto};
      return (!l || dentro(r, l)) && rejilla.libre(r) ? r : null;
    }
    var r, i, k;
    if (b.anfitrion) {
      var s = rectangulo(b.anfitrion.boundingBox(MEDIDA)), cx = (s.x1 + s.x2) / 2;
      var pegados = [[cx - b.ancho / 2, s.y2 + aire], [s.x2 + aire, s.y1], [s.x1 - aire - b.ancho, s.y1],
                     [cx - b.ancho / 2, s.y1 - aire - b.alto]];
      for (i = 0; i < intentos.length; i++) {
        for (k = 0; intentos[i] && k < pegados.length; k++) {
          if ((r = prueba(pegados[k][0], pegados[k][1], intentos[i]))) { return r; }
        }
      }
    }
    var paso = [b.celda[0] + aire, b.celda[1] + aire], lista = alrededor(paso[0], paso[1]);
    for (i = 0; i < intentos.length; i++) {
      for (k = 0; k < lista.length; k++) {
        if ((r = prueba(x0 + lista[k][0] * paso[0], y0 + lista[k][1] * paso[1], intentos[i]))) { return r; }
      }
    }
    return null;
  }

  // de lejos, los bloques: las de cada ubicación de arriba, juntas (no más anchas que ella), y las virtuales de cada
  // hipervisor, debajo de su símbolo; en el medio, cada una sola, en su sitio
  function bloques(cy, tarjetas, nivel, aire) {
    var porClave = {}, lista = [];
    tarjetas.forEach(function (t) {
      var clave = t.h.id, arriba = null;
      if (nivel === 'l') {
        arriba = (t.anfitrion || t.nodo).ancestors('.ubicacion.arriba');
        clave = t.anfitrion ? 'h:' + t.anfitrion.id() : 'u:' + (arriba.nonempty() ? arriba[0].id() : t.h.id);
      }
      var b = porClave[clave];
      if (!b) {
        b = porClave[clave] = {tarjetas: [], anfitrion: t.anfitrion || null, x: 0, y: 0, maximo: 0,
                               arriba: arriba && arriba.nonempty() ? arriba[0].id() : null,
                               recuadro: arriba && arriba.nonempty() ? recuadro(cy, arriba[0].id()) : null};
        lista.push(b);
      }
      b.tarjetas.push(t);
      b.x += t.x;
      b.y += t.y;
    });
    lista.forEach(function (b) {
      b.tarjetas.sort(function (p, q) { return p.h.nombre.localeCompare(q.h.nombre, 'es', {numeric: true}); });
      b.x /= b.tarjetas.length;
      b.y /= b.tarjetas.length;
      mideBloque(b, aire);
      var u = b.recuadro, m = 3 * aire;
      if (u) {
        // no más ancho que su ubicación y, si cabe, dentro de ella
        b.maximo = Math.max(1, Math.floor(((u.x2 - u.x1) * 0.9 - 2 * b.borde + aire) / (b.celda[0] + aire)));
        mideBloque(b, aire);
      }
      if (b.anfitrion) {
        // las virtuales, debajo del símbolo de su hipervisor (y de su nombre)
        b.x = b.anfitrion.position('x');
        b.y = b.anfitrion.boundingBox(MEDIDA).y2 + aire + b.alto / 2;
      }
      if (u && u.x2 - u.x1 > b.ancho + 2 * m) {
        b.x = Math.min(Math.max(b.x, u.x1 + m + b.ancho / 2), u.x2 - m - b.ancho / 2);
      }
      if (u && u.y2 - u.y1 > b.alto + 2 * m) {
        b.y = Math.min(Math.max(b.y, u.y1 + m + b.alto / 2), u.y2 - m - b.alto / 2);
      }
    });
    return lista;
  }

  // el rectángulo de una ubicación, por los dos nodos de sus esquinas (Salida.esquinas en mapa.py): sin calcular el
  // tamaño de todo lo de dentro
  function recuadro(cy, id) {
    var a = cy.getElementById(id + '-a'), b = cy.getElementById(id + '-b');
    if (a.empty() || b.empty()) { return null; }
    var p = a.position(), q = b.position();
    return {x1: Math.min(p.x, q.x), y1: Math.min(p.y, q.y), x2: Math.max(p.x, q.x), y2: Math.max(p.y, q.y)};
  }

  // lo que tapa el mapa (la nota de la búsqueda, el panel), en las unidades del mapa
  function tapado(cy, elemento, margen) {
    if (!elemento || elemento.hidden) { return null; }
    var caja = cy.container().getBoundingClientRect(), r = elemento.getBoundingClientRect();
    var z = cy.zoom(), pan = cy.pan();
    if (!r.width || !r.height) { return null; }
    return {x1: (r.left - caja.left - margen - pan.x) / z, y1: (r.top - caja.top - margen - pan.y) / z,
            x2: (r.right - caja.left + margen - pan.x) / z, y2: (r.bottom - caja.top + margen - pan.y) / z};
  }

  // ---------------------------------------------------------------------------------------------- aplicar
  // lo que se atenúa (data.tipo): las máquinas, los grupos, los símbolos de lejos, los «+N MV», los resúmenes, las
  // redes y las líneas. Las ubicaciones y las sedes, no: cambiar la clase de una vuelve a calcular el estilo de todo
  // lo que tiene dentro (cientos de nodos)
  var ATENUABLE = /^(maquina|grupo|lejano|insignia|resumen|segmento|l2|l3)$/;
  var CLASES = 'hallada no-hallada anfitriona';
  var PROPIOS = '.sacada, .fondo-sacadas, .marco-halladas, .linea-sacadas';   // los nodos del buscador

  // una clase en esos y en nada más, cambiando solo lo que cambia (cada cambio vuelve a calcular su estilo)
  function marca(cy, clase, estos) {
    var tienen = cy.elements('.' + clase);
    tienen.difference(estos).removeClass(clase);
    estos.difference(tienen).addClass(clase);
  }

  // lo hallado en el nivel en el que se está: resalta lo que se ve, saca lo que no y atenúa lo demás
  function coloca(forzar) {
    var cy = mapa.cy();
    if (!cy || !buscada) { return; }
    var nivel = mapa.nivel(), z = cy.zoom();
    var clave = version + '|' + nivel + '|' + z.toFixed(6) + '|' + cy.width() + 'x' + cy.height();
    if (!forzar && clave === colocado) { return; }
    colocado = clave;
    var c = mapa.colores();
    var vistas = [], tarjetas = [], anfitriones = [], marcos = {};
    var tamanos = {lado: LADO / z, letra: LETRA / z, borde: 2 / z, margen: 5 / z, relleno: 2 / z, halo: 4 / z};
    cy.batch(function () {
      cy.remove(PROPIOS);
      halladas.forEach(function (h) {
        var nodo = cy.getElementById(h.id);
        if (nodo.empty()) { return; }
        if (nivel === 'l') {
          nodo.ancestors('.ubicacion.arriba').forEach(function (u) { marcos[u.id()] = true; });
        }
        if (seVe(nodo, nivel)) { vistas.push(nodo); return; }
        var simbolo = nivel === 'l' ? cy.getElementById('f' + h.pk) : cy.collection();
        if (simbolo.nonempty()) { vistas.push(simbolo); return; }
        var a = ancla(cy, nodo, nivel);
        if (a.anfitrion) { anfitriones.push(a.anfitrion); }
        tarjetas.push({h: h, nodo: nodo, x: a.x, y: a.y, anfitrion: a.anfitrion});
      });
      var resaltadas = cy.collection(vistas);
      var anfitrionas = cy.collection(anfitriones).difference(resaltadas);
      resaltadas = resaltadas.union(resaltadas.edgesWith(resaltadas));   // los cables entre dos halladas
      // lo demás que se ve en este nivel, atenuado (lo que no se ve, no: cambiarle la clase cuesta y no se ve)
      var tenues = cy.elements().filter(function (e) {
        return ATENUABLE.test(e.data('tipo') || '') && seVe(e, nivel);
      }).difference(resaltadas).difference(anfitrionas);
      marca(cy, 'hallada', resaltadas);
      marca(cy, 'anfitriona', anfitrionas);
      marca(cy, 'no-hallada', tenues);
      Object.keys(marcos).forEach(function (id) {
        var r = recuadro(cy, id);
        if (!r) { return; }
        cy.add({group: 'nodes', classes: 'marco-halladas', data: {id: 'qm-' + id, tipo: 'marco-halladas'},
                position: {x: (r.x1 + r.x2) / 2, y: (r.y1 + r.y2) / 2}})
          .style({width: r.x2 - r.x1, height: r.y2 - r.y1, 'border-width': 3 / z});
      });
      tarjetas.forEach(function (t) {
        var d = t.nodo.data(), info = d.info || {};
        t.etiquetas = [corta(d.nombre), corta(d.nombre) + (info.ip ? '\n' + info.ip : '')];
        var datos = mapa.pinta(Object.assign({id: 'q' + t.h.pk, tipo: 'sacada', de: d.id, nombre: d.nombre,
                                              etiqueta: t.etiquetas[1], icono: d.icono, color: d.color}, tamanos), c);
        var clases = ['sacada'].concat(['mv', 'de-red', 'apagada', 'averiada'].filter(function (k) {
          return t.nodo.hasClass(k);
        }));
        t.tarjeta = cy.add({group: 'nodes', data: datos, classes: clases.join(' '), position: {x: t.x, y: t.y}});
      });
    });
    if (!tarjetas.length) { return; }
    var aire = HUECO / z;
    var lista = bloques(cy, tarjetas, nivel, aire);
    // los obstáculos: lo hallado que se ve, la nota de la búsqueda y el panel; de lejos, también los símbolos de las
    // pasarelas y los hipervisores y los nombres de las sedes
    var rejilla = new Rejilla(Math.max.apply(null, lista.map(function (b) { return b.celda[1]; })) * 4);
    cy.collection(vistas).forEach(function (n) { rejilla.ocupa(rectangulo(n.boundingBox(MEDIDA))); });
    [aviso, document.getElementById('mapa-panel')].forEach(function (el) {
      var r = tapado(cy, el, 6);
      if (r) { rejilla.ocupa(r); }
    });
    if (nivel === 'l') {
      cy.nodes('.lejano').not('.oculto').forEach(function (n) { rejilla.ocupa(rectangulo(n.boundingBox(MEDIDA))); });
      cy.nodes('.sede').forEach(function (n) {
        rejilla.ocupa(rectangulo(n.boundingBox({includeNodes: false, includeEdges: false, includeLabels: true})));
      });
    }
    var e = cy.extent(), margen = 8 / z;
    var limites = {x1: e.x1 + margen, y1: e.y1 + margen, x2: e.x2 - margen, y2: e.y2 - margen};
    // muchas (más de lo que cabe holgado en lo que se ve), con el nombre solo
    var area = lista.reduce(function (suma, b) { return suma + b.ancho * b.alto; }, 0);
    if (area > LLENO * (e.x2 - e.x1) * (e.y2 - e.y1)) {
      lista.forEach(function (b) { soloNombre(b, aire); });
    }
    // los de las virtuales primero (van pegados a su símbolo); después, de arriba abajo
    lista.sort(function (p, q) { return (q.anfitrion ? 1 : 0) - (p.anfitrion ? 1 : 0) || p.y - q.y || p.x - q.x; });
    lista.forEach(function (b) {
      var r = hueco(b, rejilla, limites, aire, false);
      if (!r && soloNombre(b, aire)) { r = hueco(b, rejilla, limites, aire, false); }
      if (!r) { r = hueco(b, rejilla, limites, aire, true); }
      if (!r) { r = {x1: b.x - b.ancho / 2, y1: b.y - b.alto / 2, x2: b.x + b.ancho / 2, y2: b.y + b.alto / 2}; }
      rejilla.ocupa(r);
      b.sitio = r;
      b.tarjetas.forEach(function (t, i) {
        var fila = Math.floor(i / b.columnas), columna = i % b.columnas;
        var x1 = r.x1 + b.borde + columna * (b.celda[0] + aire), y1 = r.y1 + b.borde + fila * (b.celda[1] + aire);
        t.destino = {x: x1 + t.izquierda, y: y1 + (b.celda[1] - t.alto) / 2 + t.arriba};
      });
    });
    cy.batch(function () {
      tarjetas.forEach(function (t) { t.tarjeta.position(t.destino); });
      lista.forEach(function (b, i) {
        var r = b.sitio, desde = b.tarjetas[0].tarjeta;
        if (b.borde) {
          // detrás de un bloque de varias, un fondo: lo atenuado de debajo no asoma entre ellas
          desde = cy.add({group: 'nodes', classes: 'fondo-sacadas', data: {id: 'qf' + i, tipo: 'fondo-sacadas'},
                          position: {x: (r.x1 + r.x2) / 2, y: (r.y1 + r.y2) / 2}})
            .style({width: r.x2 - r.x1, height: r.y2 - r.y1, 'border-width': 1 / z});
        }
        // lejos de su sitio (el símbolo de su hipervisor, el marco de su ubicación), una línea fina hasta él
        var hasta = b.anfitrion || (b.arriba ? cy.getElementById('qm-' + b.arriba) : null);
        if (!hasta || hasta.empty()) { return; }
        var d = hasta.boundingBox(MEDIDA), m = 3 * aire;
        if (r.x1 < d.x2 + m && d.x1 - m < r.x2 && r.y1 < d.y2 + m && d.y1 - m < r.y2) { return; }
        cy.add({group: 'edges', classes: 'linea-sacadas',
                data: {id: 'ql' + i, source: desde.id(), target: hasta.id(), tipo: 'linea-sacadas', ancho: 1.5 / z}});
      });
    });
  }

  // un bloque con el nombre solo (sin la IP): false si ya lo estaba
  function soloNombre(b, aire) {
    var cambia = false;
    b.tarjetas.forEach(function (t) {
      if (t.tarjeta.data('etiqueta') !== t.etiquetas[0]) {
        t.tarjeta.data('etiqueta', t.etiquetas[0]);
        cambia = true;
      }
    });
    if (cambia) { mideBloque(b, aire); }
    return cambia;
  }

  // si todo lo sacado se ve en la pantalla
  function cabe(cy) {
    var propios = cy.nodes(PROPIOS);
    if (propios.empty()) { return true; }
    var bb = propios.boundingBox(MEDIDA), e = cy.extent();
    return bb.x1 >= e.x1 && bb.x2 <= e.x2 && bb.y1 >= e.y1 && bb.y2 <= e.y2;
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
      cy.remove(PROPIOS);
      mapa.ajusta();
    }
    escribe();
    coloca(true);
    // si lo sacado no cabe en la pantalla, un poco más lejos: lo sacado no encoge (su tamaño es de la pantalla), así
    // que alrededor del mapa queda sitio. Como mucho, hasta la mitad del zoom de todo el mapa (más lejos, el mapa ya
    // no se reconoce)
    var lejos = cy.zoom() * ALEJA;
    for (var i = 0; ajustar && i < 3 && !cabe(cy) && cy.zoom() > lejos * 1.01; i++) {
      mapa.ajusta(lejos);
      coloca(true);
    }
  }

  function busca(q) {
    var lista = palabras(q);
    if (!lista.length) { quita(); return; }
    buscada = {q: String(q).trim().slice(0, 200), palabras: lista};
    if (mapa.resaltada()) { mapa.resalta(''); }
    aplica(true);
    pideFuera();
  }

  function quita() {
    buscada = null;
    halladas = [];
    fuera = null;
    pedido++;
    colocado = '';
    caja.value = '';
    var cy = mapa.cy();
    if (cy) {
      cy.batch(function () {
        cy.remove(PROPIOS);
        cy.elements('.hallada, .no-hallada, .anfitriona').removeClass(CLASES);
      });
    }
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
    },
    // datos nuevos (al volver a leer, o con otros filtros): la misma búsqueda, sin mover el mapa
    datos: function () {
      indice = null;
      if (buscada) {
        aplica(false);
        pideFuera();
      }
    },
    zoom: function () { coloca(false); },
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
