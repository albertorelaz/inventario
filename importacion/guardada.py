"""
La revisión guardada de una importación en segundo plano: lo que sale de revisarla en la cola de tareas
(segundo_plano.py) se guarda en la importación (Importacion.revision) y es lo que enseña su página, sin volver a
revisarla.

- de(analisis): lo que pinta revision.html de una revisión (proceso.Analisis o sobrescribir.Sobrescritura), en un dict
  que se puede guardar en JSON: el modo, los totales, el texto del botón Importar, la huella (la que se comprueba al
  importar), lo de sobrescribir (lo que se borra y lo que se queda vacío) y, por hoja, sus totales, sus cabeceras y
  sus filas: todas, si no pasan de FILAS_EN_LA_PAGINA (como la revisión al momento); si no, todas las que dicen algo
  (con errores, que cambian, que completan lo que crea otra hoja o con avisos), y las que solo son nuevas o ya están
  se cuentan. Los textos van tal como los pinta la plantilla.
- Revision(dic): lo vuelve a leer con los mismos nombres que Analisis, HojaRevisada y reglas.Revisada (color,
  estado_texto, existente.get_absolute_url, h.hoja.faltan, str() de cada cambio...): la misma plantilla lo pinta, y
  las pruebas que leen context['analisis'] siguen valiendo. En la página salen hasta FILAS_EN_LA_PAGINA filas por
  hoja (h.filas; h.no_se_ensenan, las demás que dicen algo, y h.sin_nada_que_decir, las que solo se cuentan); las que
  dicen algo, todas, en la descarga de la revisión (h.guardadas, con dice_algo).
"""
from types import SimpleNamespace

from django.template import Context
from django.template.base import render_value_in_context

from .proceso import que_se_importa
from .reglas import Revisada

FILAS_EN_LA_PAGINA = 500        # por hoja, de las que dicen algo
# los totales de una revisión y de cada hoja (los nombres de Analisis y HojaRevisada), y el estado de fila de cada uno
TOTALES = {'nuevas': 'nueva', 'existentes': 'existe', 'cambian': 'cambia', 'completan': 'completa', 'errores': 'error'}


def dice_algo(f):
    """¿La fila dice algo en la revisión (y se guarda una a una aunque la hoja sea grande)? Las que tienen errores,
    cambian, completan lo que crea otra hoja o tienen avisos; las que solo son nuevas o ya están, no: se cuentan. f:
    una fila revisada (reglas.Revisada) o la guardada (su dict)."""
    if isinstance(f, dict):
        return f['estado'] in ('error', 'cambia', 'completa') or bool(f.get('errores') or f.get('avisos')
                                                                         or f.get('cambios'))
    return f.estado in ('error', 'cambia', 'completa') or bool(f.errores or f.avisos or f.cambios)


_SIN_ESCAPAR = Context(autoescape=False)       # solo se lee (lo de la localización): vale para todos


def _texto(valor):
    """El valor como lo pinta la plantilla ({{ valor }}), sin escapar: lo escapa ella al pintarlo. Un texto, tal cual
    (es lo que hace render_value_in_context con él)."""
    if valor is None:
        return ''
    return valor if type(valor) is str else str(render_value_in_context(valor, _SIN_ESCAPAR))


def _existente(objeto):
    if objeto is None:
        return None
    url = getattr(objeto, 'get_absolute_url', None)
    return {'texto': _texto(objeto), 'url': str(url()) if callable(url) else ''}


def _fila(f):
    return {'numero': f.numero, 'texto': _texto(f.texto), 'estado': f.estado,
            'errores': [_texto(e) for e in f.errores], 'avisos': [_texto(a) for a in f.avisos],
            'existente': _existente(f.existente), 'por': _texto(f.por), 'completa': f.completa_a is not None,
            'cambios': [[_texto(c.titulo), _texto(c.antes), _texto(c.despues), str(c)] for c in f.cambios]}


def _hoja(h):
    return {'titulo': h.titulo, 'plantilla': h.plantilla.clave,
            **{total: getattr(h, total) for total in TOTALES}, 'filas_con_errores': h.filas_con_errores,
            'cabeceras': [_texto(c) for c in h.hoja.cabeceras], 'faltan': [_texto(c) for c in h.hoja.faltan],
            'sobran': [_texto(c) for c in h.hoja.sobran],
            'alias': [[_texto(cabecera), _texto(titulo)] for cabecera, titulo in h.hoja.alias],
            'no_se_leen': [_texto(c) for c in h.hoja.no_se_leen],
            'fijos': [[_texto(titulo), _texto(texto)] for titulo, texto in h.fijos],
            'bloquean': [_texto(c) for c in h.bloquean], 'ignoradas': [_texto(c) for c in h.ignoradas],
            'filas_total': len(h.filas),
            'filas': [_fila(f) for f in h.filas if len(h.filas) <= FILAS_EN_LA_PAGINA or dice_algo(f)]}


def de(analisis):
    """Lo que pinta revision.html de esta revisión, en un dict que se guarda en JSON (Importacion.revision)."""
    a = analisis
    dic = {'modo': a.modo, 'cambia': a.cambia, 'todo_o_nada': a.todo_o_nada, 'marca_vrf': a.marca_vrf,
           'vrf_sin_permiso': a.vrf_sin_permiso, 'otras': [_texto(o) for o in a.otras],
           **{total: getattr(a, total) for total in TOTALES}, 'que_se_importa': a.que_se_importa,
           'huella': a.huella(), 'usuario': getattr(a.usuario, 'pk', None), 'hojas': [_hoja(h) for h in a.hojas]}
    if hasattr(a, 'borradas'):          # Sobrescritura: lo que se borra y lo que se queda vacío
        dic.update(borradas=[[_texto(nombre), n] for nombre, n in a.borradas], total_borradas=a.total_borradas,
                   sin_hoja=[_texto(s) for s in a.sin_hoja])
    return dic


class Existente:
    """Lo que ya está en el inventario de una fila guardada: se pinta como el objeto, con su enlace."""

    def __init__(self, dic):
        self.texto, self.url = dic.get('texto', ''), dic.get('url', '')

    def __str__(self):
        return self.texto

    def get_absolute_url(self):
        return self.url


class CambioGuardado:
    """Un cambio de una fila guardada: titulo, antes y despues, y su texto (str(), el de reglas.Cambio)."""

    def __init__(self, titulo, antes, despues, texto):
        self.titulo, self.antes, self.despues, self.texto = titulo, antes, despues, texto

    def __str__(self):
        return self.texto


def fila(hoja, dic):
    """Una fila guardada, como reglas.Revisada (su color y el texto de su estado, los mismos)."""
    f = Revisada(hoja, dic['numero'], estado=dic['estado'], texto=dic.get('texto', ''), por=dic.get('por', ''))
    f.errores, f.avisos = list(dic.get('errores', ())), list(dic.get('avisos', ()))
    f.cambios = [CambioGuardado(*c) for c in dic.get('cambios', ())]
    f.existente = Existente(dic['existente']) if dic.get('existente') else None
    f.completa_a = True if dic.get('completa') else None
    return f


class HojaGuardada:
    """Una hoja de la revisión guardada, con los nombres de HojaRevisada."""

    def __init__(self, dic):
        self.titulo, self.clave = dic['titulo'], dic.get('plantilla', '')
        for total in TOTALES:
            setattr(self, total, dic.get(total, 0))
        self.filas_con_errores = list(dic.get('filas_con_errores', ()))
        self.hoja = SimpleNamespace(titulo=self.titulo, cabeceras=list(dic.get('cabeceras', ())),
                                    faltan=list(dic.get('faltan', ())), sobran=list(dic.get('sobran', ())),
                                    alias=[tuple(a) for a in dic.get('alias', ())],
                                    no_se_leen=list(dic.get('no_se_leen', ())))
        self.fijos = [tuple(f) for f in dic.get('fijos', ())]
        self.bloquean, self.ignoradas = list(dic.get('bloquean', ())), list(dic.get('ignoradas', ()))
        self.guardadas = list(dic.get('filas', ()))       # todas, o todas las que dicen algo (de()): la descarga
        self.filas = [fila(self.titulo, f) for f in self.guardadas[:FILAS_EN_LA_PAGINA]]
        self.no_se_ensenan = len(self.guardadas) - len(self.filas)
        self.sin_nada_que_decir = max(0, dic.get('filas_total', len(self.guardadas)) - len(self.guardadas))
        self._plantilla = None

    @property
    def plantilla(self):
        """Su plantilla (plantillas.por_clave), si aún existe."""
        if self._plantilla is None:
            from .plantillas import por_clave
            self._plantilla = por_clave(self.clave)
        return self._plantilla

    def cuenta(self, estado):
        return next((getattr(self, total) for total, suyo in TOTALES.items() if suyo == estado), 0)


class Revision:
    """La revisión guardada (de()), con los nombres de proceso.Analisis (y los de sobrescribir.Sobrescritura): lo que
    pinta revision.html."""

    def __init__(self, dic):
        self.dic = dic
        self.modo, self.cambia = dic.get('modo', ''), dic.get('cambia', False)
        self.todo_o_nada = dic.get('todo_o_nada', False)
        self.marca_vrf, self.vrf_sin_permiso = dic.get('marca_vrf', False), dic.get('vrf_sin_permiso', False)
        self.otras = list(dic.get('otras', ()))
        for total in TOTALES:
            setattr(self, total, dic.get(total, 0))
        self.borradas = [tuple(b) for b in dic.get('borradas', ())]
        self.total_borradas, self.sin_hoja = dic.get('total_borradas', 0), list(dic.get('sin_hoja', ()))
        self.usuario_id = dic.get('usuario')
        self.hojas = [HojaGuardada(h) for h in dic.get('hojas', ())]

    def huella(self):
        return self.dic.get('huella', '')

    @property
    def que_se_importa(self):
        return self.dic.get('que_se_importa', que_se_importa(self.nuevas, self.cambian, self.completan))

    @property
    def bloqueadas(self):
        return [h for h in self.hojas if h.bloquean]

    def total(self, estado):
        return sum(h.cuenta(estado) for h in self.hojas)
