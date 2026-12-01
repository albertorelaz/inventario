"""
Comprobación e importación de un Excel.

- Analisis: lee el fichero y revisa todas las filas de las hojas que son plantillas, en el orden de reglas.orden()
  (por capas, orden.py: catálogos, campos personalizados, sedes, ubicaciones, grupos, personas, clústeres, segmentos,
  máquinas con los servidores delante, periféricos, IPs, aplicaciones, licencias, certificados, software...), en su
  modo: «Solo altas» o «Altas y cambios» (Importacion.Modo). No guarda nada: es lo que se enseña antes de importar. Con el usuario, cada fila mira también sus permisos: dar de alta lo de la hoja (las
  nuevas), cambiarlo (las que cambian) y lo que crea aparte (un fabricante, la MAC de una máquina...).
- Una hoja con cabeceras que no son de la plantilla no se importa (todas sus filas dan error) hasta marcarlas
  «ignorar» en la revisión (Importacion.ignoradas). La columna ID dice qué fila es (reglas.Regla.lee_ids).
- Desde una lista filtrada (Importacion.fijos), lo que fija la lista va en todas las filas de la hoja de su
  plantilla (reglas.Regla.pon_fijos); en las demás hojas de un Excel, nada.
- Lo creado en el mismo libro se completa siempre: la fila de una hoja posterior que es lo mismo que una
  fila nueva de una anterior sale «Completa» y, al importar, se pone en lo que crea aquella (después de crearlo). En
  una importación global, el responsable de una sede, una ubicación o un grupo que da de alta la hoja Personas, que va
  detrás, se pone al acabar (Analisis._segundas_pasadas).
- importa(): vuelve a comprobar y, si sale lo mismo que se revisó (la «huella» de la revisión: el modo, las cabeceras
  ignoradas, el resultado de cada fila y lo que cambia), crea las filas nuevas y guarda las que cambian, cada una en
  su propio punto de guardado (si una falla, las demás siguen). Si el inventario ha cambiado y ya no sale lo mismo,
  no importa nada (Cambiada): hay que volver a revisar. Todo queda en el historial con el usuario que importa y el
  motivo «Importación (fichero)». Después se borra el fichero guardado.
- La importación global: un Excel con más de una hoja de plantilla es todo o nada. Con filas con errores
  no se importa y, si una falla al crearse o al cambiarse, se deshace todo (Analisis.sin_errores(): NoImportada). Lo
  de antes de las máquinas se guarda hoja a hoja al revisarla, para que cada hoja encuentre lo que crean las
  anteriores, y lo de las categorías de máquina y los campos personalizados nuevos ya vale como hojas y columnas del
  resto (Analisis._revisa_global; en la revisión, en un punto de guardado que se deshace al acabar). Un CSV o un
  Excel de una sola hoja, no: sus filas con errores se saltan.
- «Usa VRF»: si el Excel trae VRFs (la hoja de los VRF, con filas) y «Usa VRF» está sin marcar en Ajustes, se
  revisa como si estuviera marcado (la hoja de los VRF y las columnas VRF se leen; marca_vrf, con_vrf) y la revisión
  lo avisa; al importar, se marca. Solo si quien importa puede cambiar los Ajustes o dar de alta VRF: si no, la
  revisión lo dice y lo de VRF no se lee.
- La orden importa_global (Analisis con grande=True) es todo o nada, sin límite de filas, y crea cada fila nada más
  revisarla, en su transacción: así las filas siguientes, de su hoja y de las demás, encuentran en el inventario lo
  que crean las anteriores (la ubicación de dentro de otra, la máquina virtual de un hipervisor...). Lo que encuentre
  ya creado por ella misma es un error («Repetida en el fichero»): serían dos filas en una. Lo que se hace al acabar
  cada hoja (las dependencias de una aplicación, el host de una virtual que va en una hoja de después), al acabar
  todas. Es para una instalación nueva y vacía: la columna ID no se mira (ningún ID de otra base es de una fila
  suya, y en la misma base, la fila ya no está).
- El Excel entero en una instalación con datos:
  «Fusionar» es «Altas y cambios» (en importa_global --fusionar, sin_topes); «Sobrescribir» vacía el inventario e
  importa como importa_global en la misma transacción, con la copia cifrada antes de guardar (sobrescribir.py,
  copia.py).
- En segundo plano (40.7; la cola de tareas): Analisis con segundo_plano lee sin los topes de la petición (de lo que
  ocupa el fichero, de filas leídas por hoja y de objetos que se miran para encontrar uno por su nombre), pero con el
  máximo de filas (lectura.comprueba_maximo); importa() lo hace así con las importaciones que están en la cola. Sin
  espera, si otra importación tiene BLOQUEO, Ocupada en vez de esperar a que acabe. Por dónde va, en avance.py (las
  fases «Leyendo el fichero», «Revisando», «Guardando»...: cada una con sus filas hechas de total); si lo paran,
  Parada, y la transacción lo deshace todo. La página y la cola (segundo_plano.py) dicen lo mismo: por qué no se ha
  importado (por_que_no) y qué hace el botón Importar (que_se_importa).
"""
import hashlib
import json
import logging
from collections import defaultdict
from contextlib import contextmanager

import pghistory
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import connection, transaction
from django.utils import timezone

from . import avance, lectura, referencias
from .models import Importacion
from .automaticas import PROPIAS, ReglaFormulario
from .orden import antes_de_los_campos, definen_las_hojas
from .reglas import REGLAS, orden

log = logging.getLogger(__name__)
BLOQUEO = 7203101       # pg_advisory_xact_lock: una importación cada vez (dos a la vez crearían dos veces lo mismo)


class Cambiada(Exception):
    """Lo que se importaría ya no es lo que se revisó: el inventario ha cambiado entretanto."""


class Ocupada(Exception):
    """Sin espera: otra importación tiene BLOQUEO (importa_global, o una de la página), y no se espera a que acabe."""


def bloquea(espera=True):
    """Toma BLOQUEO hasta el final de la transacción en curso: una importación cada vez. Con espera (lo de siempre),
    espera a que acabe la que lo tenga; sin ella, si lo tiene otra, Ocupada (quien la llama lo vuelve a intentar)."""
    with connection.cursor() as cursor:
        if espera:
            cursor.execute('SELECT pg_advisory_xact_lock(%s)', [BLOQUEO])
            return
        cursor.execute('SELECT pg_try_advisory_xact_lock(%s)', [BLOQUEO])
        if not cursor.fetchone()[0]:
            raise Ocupada('Hay otra importación en marcha.')


class NoImportada(Exception):
    """Todo o nada: hay filas con errores, o alguna ha fallado al crearse, y no se guarda nada. filas: [(hoja, fila,
    motivo)]."""

    def __init__(self, filas, que=''):
        """que: lo que son, si no son filas con errores («hojas o columnas que no se leen»)."""
        self.filas = filas
        hoja, fila, motivo = filas[0]
        if que:
            super().__init__(f'Todo o nada: hay {que} ({len(filas)}); la hoja «{hoja}»: {motivo.rstrip(".")}.')
        else:
            super().__init__(f'Todo o nada: {len(filas)} fila{"s" if len(filas) != 1 else ""} con errores; la {fila} '
                             f'de la hoja «{hoja}»: {motivo.rstrip(".")}.')


def mensaje(error):
    """Texto legible de lo que falló al crear una fila."""
    if isinstance(error, ValidationError):
        return ' '.join(error.messages)
    return str(error).splitlines()[0] if str(error) else error.__class__.__name__


class HojaRevisada:
    def __init__(self, hoja, regla, filas):
        self.hoja, self.regla, self.filas = hoja, regla, filas
        self.titulo, self.plantilla = hoja.titulo, hoja.plantilla
        self.hecha = False          # ya se ha guardado lo suyo (Analisis._revisa_global)
        self.bloquean = regla.bloquean                     # las cabeceras que sobran y no se han ignorado
        self.ignoradas = [c for c in hoja.sobran if c not in regla.bloquean]
        # lo que fija la lista filtrada desde la que se importa: [(título de la columna, texto)]
        self.fijos = [(regla.columnas[campo].titulo, texto) for campo, texto in regla.fijos.items()
                      if campo in regla.columnas]

    def cuenta(self, estado):
        return sum(1 for f in self.filas if f.estado == estado)

    @property
    def nuevas(self):
        return self.cuenta('nueva')

    @property
    def existentes(self):
        return self.cuenta('existe')

    @property
    def cambian(self):
        return self.cuenta('cambia')

    @property
    def completan(self):
        return self.cuenta('completa')

    @property
    def errores(self):
        return self.cuenta('error')

    @property
    def filas_con_errores(self):
        """Los números de sus filas con errores (para el resumen de una importación global)."""
        return [f.numero for f in self.filas if f.estado == 'error']


def trae_vrf(contenido, con_filas=False, grande=False):
    """¿El Excel trae la hoja de los VRF (con alguna fila, si con_filas)? Sin «Usa VRF» no es de ninguna plantilla, así
    que se busca por el nombre de la hoja de su plantilla."""
    from red.models import VRF

    from .automaticas import paginas, plantilla_de
    from .valores import clave, vacio
    hoja = clave(plantilla_de(VRF, paginas()[VRF]).hoja)
    libro = lectura.abre(contenido, grande)
    try:
        ws = next((ws for ws in libro.worksheets if clave(ws.title) == hoja), None)
        if ws is None or not con_filas:
            return ws is not None
        ws.reset_dimensions()
        filas = ws.iter_rows(min_row=2, max_row=lectura.MAX_FILAS_LEIDAS, values_only=True)
        return any(not all(vacio(v) for v in fila) for fila in filas)
    except Exception as e:      # noqa: BLE001  openpyxl lee la hoja al recorrerla
        raise lectura.FicheroInvalido(f'No se puede leer el Excel: {e}') from None
    finally:
        libro.close()


def puede_marcar_vrf(usuario):
    """¿Puede la importación de este usuario marcar «Usa VRF» en Ajustes? Quien puede cambiar los Ajustes o dar de
    alta VRF (sin usuario, las órdenes de manage.py, sí)."""
    return usuario is None or usuario.has_perm('nucleo.change_ajustes') or usuario.has_perm('red.add_vrf')


def marca_vrf(contenido, plantilla='', usuario=None, grande=False):
    """(marcar, sin permiso): ¿el Excel trae VRFs (la hoja de los VRF, con filas) con «Usa VRF» sin marcar en
    Ajustes? Si quien importa puede marcarlo (puede_marcar_vrf), se lee como si estuviera marcado y al importar se
    marca; si no, se dice en la revisión y la hoja y las columnas de VRF no se leen. grande: sin el límite de la web
    de lo que ocupa el fichero."""
    from nucleo.ajustes import usa_vrf
    if plantilla or usa_vrf() or not trae_vrf(contenido, con_filas=True, grande=grande):
        return False, False
    return (True, False) if puede_marcar_vrf(usuario) else (False, True)


@contextmanager
def con_vrf(marca, guarda=False):
    """Con marca, lo de dentro ve «Usa VRF» marcado (las plantillas llevan la hoja de los VRF y sus columnas): se marca
    en Ajustes y, si no se guarda (guarda: lo llama importa(), en su transacción), se deshace al acabar. Lo leído una
    vez por petición (nucleo.peticion) se olvida antes y después."""
    if not marca:
        yield
        return
    from nucleo.models import Ajustes
    from nucleo.peticion import olvida
    try:
        with transaction.atomic():
            ajustes = Ajustes.actuales()
            ajustes.usa_vrf = True
            ajustes.save(update_fields=['usa_vrf', 'modificado'])
            olvida()
            yield
            if not guarda:
                transaction.set_rollback(True)
    finally:
        olvida()


def lee_al_subir(contenido, plantilla='', usuario=None):
    """(hojas, otras) del fichero que se sube, como las leerá la revisión: si trae VRFs con «Usa VRF» sin marcar y
    quien lo sube puede marcarlo, con la hoja de los VRF."""
    marca, _ = marca_vrf(contenido, plantilla, usuario)
    with con_vrf(marca):
        return lectura.lee(contenido, plantilla)


class Analisis:
    def __init__(self, contenido, usuario=None, plantilla='', modo=Importacion.Modo.ALTAS, ignoradas=None,
                 grande=False, solo=(), fijos=None, guarda=False, sin_topes=False, aparta=False, segundo_plano=False,
                 espera=True):
        """solo: las claves de las plantillas cuyas hojas se leen (si no se dice, todas). aparta: las columnas que no
        son de la plantilla de la hoja de las categorías no la bloquean, se apartan (primera_pasada). fijos: lo que
        fija la lista filtrada desde la que se importa, {clave de su plantilla: {campo: texto}} (Importacion.fijos).
        guarda: lo llama importa(): en una importación global, lo que se guarda al revisar la primera parte se queda
        guardado (_revisa_global); si no, se deshace al acabar de revisar. Si el Excel trae VRFs y «Usa VRF» está sin
        marcar (marca_vrf), se revisa como si estuviera marcado y, al importar, se marca (importa_global lo hace por su
        cuenta). sin_topes: importa_global --fusionar, como la web pero sin sus topes (de filas, de lo que ocupa el
        fichero y de objetos que se miran para encontrar uno por su nombre) y todo o nada aunque sea una sola hoja.
        segundo_plano: en la cola de tareas, como la web pero sin los topes de la petición (de lo que ocupa el fichero,
        de filas leídas por hoja y de objetos que se miran) y con el máximo de filas (lectura.comprueba_maximo); todo o
        nada solo con varias hojas, como en la web. Sin espera, Ocupada si otra importación tiene BLOQUEO."""
        self.sin_topes, self.aparta, self.segundo_plano, self.espera = sin_topes, aparta, segundo_plano, espera
        sin_tope = sin_topes or segundo_plano           # de lo que ocupa el fichero
        self.segundas = []          # lo que se pone al acabar (automaticas.Segunda): el responsable de la hoja Personas
        self.marca_vrf, self.vrf_sin_permiso = ((False, False) if grande
                                                else marca_vrf(contenido, plantilla, usuario, sin_tope))
        with con_vrf(self.marca_vrf, guarda):
            self._analiza(contenido, usuario, plantilla, modo, ignoradas, grande, solo, fijos, guarda)

    def _analiza(self, contenido, usuario, plantilla, modo, ignoradas, grande, solo, fijos, guarda):
        from nucleo.ajustes import leidos
        avance.fase('Leyendo el fichero')
        hojas, self.otras = lectura.lee(contenido, plantilla, grande or self.sin_topes or self.segundo_plano, solo)
        if self.segundo_plano:      # sin los topes de la petición, pero con el máximo de filas
            lectura.comprueba_maximo(hojas)
        if grande and not solo:
            # lo que no se lee se perdería (la hoja de una categoría que aquí no hay, la columna de un campo
            # personalizado que aquí no hay): se dice antes de crear nada
            if no_se_leen := sin_leer(hojas, self.otras):
                raise NoImportada(no_se_leen, 'hojas o columnas que no se leen')
        self.usuario, self.modo, self.grande = usuario, modo, grande
        self.cambia = modo == Importacion.Modo.CAMBIOS      # «Altas y cambios»: lo que ya está también se cambia
        self.instalacion = leidos().id_instalacion           # la de los ID de lo que se exportó aquí
        self.ignoradas = ignoradas or {}                     # {hoja: [cabeceras marcadas «ignorar»]}
        self.fijos = fijos or {}                             # {plantilla: {campo: texto}}: desde una lista filtrada
        self.resultado = {'hojas': [], 'creadas': 0, 'cambiadas': 0, 'completadas': 0, 'existentes': 0, 'errores': 0}
        self.pendientes = defaultdict(dict)      # lo que se creará en esta importación: tipo -> {clave: dato}
        self.vistos = {}                         # para encontrar lo repetido dentro del fichero
        self.de_la_fila = {}                     # lo mismo: (app.Modelo de la hoja, la fila que lo vio primero)
        self.creados = {}                        # grande: lo ya creado, (app.Modelo, pk) -> «hoja «X», fila N»
        # en la web, lo que ha creado la primera lectura de la hoja de las categorías, sin sus columnas apartadas:
        # (app.Modelo, pk) -> su fila. Al volver a leerla, esa fila lo completa (sus campos personalizados)
        self.de_la_primera = {}
        # importación global: un Excel con más de una hoja de plantilla, o importa_global. Todo o nada: con
        # alguna fila con errores no se importa nada y, si algo falla al guardarse, se deshace todo
        self.todo_o_nada = grande or self.sin_topes or (not plantilla and len(hojas) > 1)
        self.personas_del_libro = referencias.personas_del_libro(hojas) if self.todo_o_nada else {}
        self.hojas = []
        if self.todo_o_nada and not grande:
            self._revisa_global(contenido, _en_orden(hojas), guarda)
        else:
            self._revisa(_en_orden(hojas))
        if grande:      # lo que se hace al acabar cada hoja, al acabar todas (el host de otra hoja de después)
            _crea(self.hojas, self.resultado)
        if grande:      # el responsable que da de alta la hoja Personas, que va detrás
            self._segundas_pasadas(self.resultado)
        self.resultado['existentes'] = self.existentes

    def _revisa(self, hojas):
        """Revisa esas hojas (ya en el orden de orden()), una detrás de otra, y las añade a self.hojas."""
        from .valores import clave
        if hojas:
            avance.fase('Revisando', sum(len(h.filas) for h in hojas))
        for hoja in hojas:
            modelo = hoja.plantilla.modelo
            # las escritas a mano (reglas.REGLAS), las automáticas con regla propia (automaticas.PROPIAS) y las demás
            regla = (REGLAS.get(modelo) or PROPIAS.get(modelo, ReglaFormulario))(self, hoja.plantilla)
            ignoradas_hoja = {clave(c) for c in self.ignoradas.get(hoja.titulo, ())}
            if self.aparta and hoja.plantilla.clave in antes_de_los_campos():
                # pueden ser las de un campo personalizado de las categorías que crea el mismo fichero, que aún no
                # existe: se leen al volver a leer la hoja (junta())
                hoja.apartadas = [c for c in hoja.sobran if clave(c) not in ignoradas_hoja]
                hoja.sobran = [c for c in hoja.sobran if clave(c) in ignoradas_hoja]
            regla.bloquean = [c for c in hoja.sobran if clave(c) not in ignoradas_hoja]
            # en un Excel, lo fijo solo va a la hoja de la plantilla de la lista
            regla.fijos = dict(self.fijos.get(hoja.plantilla.clave) or {})
            regla.pon_fijos(hoja)
            if not self.grande:     # importa_global: en una instalación vacía, ningún ID es de una fila suya
                regla.lee_ids(hoja)
            regla.prepara(hoja)
            # si a la hoja le falta una columna obligatoria (hoja.faltan), solo dan error sus filas nuevas
            filas = []
            for f in hoja.filas:
                avance.fila(hoja.titulo)
                filas.append(regla.revisa(hoja, f))
                if self.grande:
                    self._guarda(regla, filas[-1])
            regla.repasa(filas)
            self.hojas.append(HojaRevisada(hoja, regla, filas))

    def _revisa_global(self, contenido, hojas, guarda):
        """La importación global en la web (más de una hoja de plantilla). Las hojas de la primera parte (orden.partes():
        categorías, campos personalizados, catálogos, sedes, ubicaciones, grupos, personas, clústeres y segmentos, lo
        que nombran las demás) se guardan una a una nada más revisarlas: así cada una encuentra en el inventario lo que
        crean las anteriores, igual que lo que ya estaba (la etiqueta o el departamento de una persona nueva). Después
        de las categorías de máquina y los campos personalizados (orden.definen_las_hojas()) el fichero se vuelve a
        leer: la hoja de una categoría nueva y la columna de un campo personalizado nuevo del mismo fichero se reconocen
        (no son una hoja ni una cabecera desconocidas) y se leen como las demás, también en los demás
        catálogos (van detrás). La hoja de las categorías, que va delante, se lee la primera vez sin las columnas que
        aún no se conocen (aparta) y, si las tenía, otra vez con ellas: lo que dice entonces va a la de la primera
        vez (junta()). Las demás hojas (las máquinas, los periféricos y lo que los nombra) se revisan todas antes de
        guardar nada, como en cualquier Excel: lo que crea una lo completa otra. En la revisión, todo en un
        punto de guardado que se deshace al acabar (no queda nada); al importar (guarda), en la transacción de
        importa(), que lo deshace todo si algo falla. Lo que falla al guardarse es un error de su fila."""
        from nucleo.peticion import olvida

        from .orden import partes
        from .plantillas import todas
        resultado = self.resultado if guarda else {'hojas': [], 'creadas': 0, 'cambiadas': 0, 'completadas': 0,
                                                    'errores': 0}
        try:
            with transaction.atomic():
                if not guarda:      # lo que se guarda y se deshace no choca con una importación a la vez
                    bloquea(self.espera)
                definen = definen_las_hojas()
                antes = [h for h in hojas if h.plantilla.clave in definen]
                # las de las categorías con columnas apartadas: clave -> (revisada, su resumen, lo que vio de lo
                # repetido en el fichero: al volver a leerla, sus filas no son otras que ya estaban)
                primeras = {}
                for hoja in antes:
                    vistos = set(self.vistos)
                    self.aparta = True
                    self._revisa([hoja])
                    self.aparta = False
                    self._guarda_hoja(self.hojas[-1], resultado)
                    if hoja.apartadas:
                        primeras[hoja.plantilla.clave] = (self.hojas[-1], resultado['hojas'][-1],
                                                          set(self.vistos) - vistos)
                        self.de_la_primera.update({(f.creada._meta.label, f.creada.pk): f for f in self.hojas[-1].filas
                                                   if f.estado == 'nueva' and getattr(f.creada, 'pk', None)})
                if antes:
                    # las demás (y las de las categorías con columnas apartadas), otra vez leídas: con las plantillas
                    # de lo que se acaba de guardar
                    avance.fase('Leyendo el resto del fichero')
                    hojas, self.otras = lectura.lee(contenido, '', self.sin_topes or self.segundo_plano,
                                                    [c for c in orden() if c not in definen or c in primeras])
                    if self.segundo_plano:      # con las hojas de las categorías nuevas
                        lectura.comprueba_maximo([*antes, *hojas])
                    hojas = _en_orden(hojas)
                    self.personas_del_libro = referencias.personas_del_libro(hojas)
                primera = {p.clave for p in partes(todas())[0]}
                while hojas and hojas[0].plantilla.clave in primera:
                    otra_vez = primeras.get(hojas[0].plantilla.clave)
                    if otra_vez:        # sin las filas que ya dieron error (no se han creado)
                        hojas[0].filas = [f for f in hojas[0].filas if f.numero not in otra_vez[0].filas_con_errores]
                        for k in otra_vez[2]:
                            self.vistos.pop(k, None)
                            self.de_la_fila.pop(k, None)
                    self._revisa(hojas[:1])
                    self._guarda_hoja(self.hojas[-1], resultado)
                    if otra_vez:
                        junta(*otra_vez[:2], self.hojas.pop(), resultado['hojas'].pop())
                        _suma(resultado)
                    hojas = hojas[1:]
                # las personas ya están guardadas: el responsable que da de alta la hoja Personas, en lo de antes
                self._segundas_pasadas(resultado)
                self._revisa(hojas)
                if not guarda:
                    transaction.set_rollback(True)
        finally:
            if not guarda:
                olvida()        # lo que se ha leído en esta petición con lo que se acaba de deshacer

    def _guarda_hoja(self, h, resultado):
        """Guarda lo de una hoja ya revisada (_revisa_global): lo que falla al guardarse es un error de su fila."""
        _crea([h], resultado)
        fallos = {e['fila']: e['motivo'] for e in resultado['hojas'][-1]['errores']}
        for f in h.filas:
            if f.estado != 'error' and f.numero in fallos:
                f.errores.append(fallos[f.numero])
                f.estado = 'error'
        h.hecha = True

    def _guarda(self, regla, r):
        """importa_global: crea la fila nada más revisarla o, si ya estaba y es de una automática, la pone al día con
        lo del fichero (ReglaFormulario.comprueba)."""
        if r.estado != 'nueva' and not (r.estado == 'existe' and r.datos.get('existente')):
            return
        _crea_fila(regla, r)
        if not isinstance(r.creada, Exception):
            self.creados[r.creada._meta.label, r.creada.pk] = f'hoja «{r.hoja}», fila {r.numero}'
        elif r.estado == 'existe':          # no se ha podido poner al día (las nuevas que fallan, las apunta _crea)
            r.errores.append(mensaje(r.creada))
            r.estado = 'error'

    def sin_errores(self):
        """Si es todo o nada y alguna fila tiene errores o ha fallado al crearse, lanza NoImportada: quien la ha
        creado, en una transacción, lo deshace todo."""
        filas = [(h['hoja'], e['fila'], e['motivo']) for h in self.resultado['hojas'] for e in h['errores']]
        if self.todo_o_nada and filas:
            raise NoImportada(filas)

    def huella(self):
        """Resumen de la revisión (el modo, las cabeceras ignoradas, lo fijo y qué fila sale nueva, ya está, cambia,
        completa o con error, y lo que cambia): se comprueba al importar."""
        filas = [(h.titulo, f.numero, f.estado, [(c.titulo, c.antes, c.despues) for c in f.cambios])
                 for h in self.hojas for f in h.filas]
        ignoradas = [(h.titulo, sorted(h.ignoradas)) for h in self.hojas if h.ignoradas]
        fijos = [(h.titulo, h.fijos) for h in self.hojas if h.fijos]
        return hashlib.sha256(json.dumps({'modo': self.modo, 'ignoradas': ignoradas, 'filas': filas,
                                          **({'fijos': fijos} if fijos else {})}).encode()).hexdigest()[:32]

    @property
    def bloqueadas(self):
        """Las hojas con cabeceras que no son de la plantilla sin marcar «ignorar»: no se importan."""
        return [h for h in self.hojas if h.bloquean]

    def total(self, estado):
        return sum(h.cuenta(estado) for h in self.hojas)

    @property
    def nuevas(self):
        return self.total('nueva')

    @property
    def existentes(self):
        return self.total('existe')

    @property
    def cambian(self):
        return self.total('cambia')

    @property
    def completan(self):
        return self.total('completa')

    @property
    def que_se_importa(self):
        """Lo que hace el botón Importar: «3 filas nuevas, 2 cambios y 1 que completa lo nuevo»."""
        return que_se_importa(self.nuevas, self.cambian, self.completan)

    @property
    def errores(self):
        return self.total('error')

    def _segundas_pasadas(self, resultado):
        """Lo creado en el mismo libro se completa siempre: el responsable de una sede, de
        una ubicación o de un grupo (de las hojas que van antes que Personas) que da de alta la hoja Personas de este
        mismo fichero se pone al acabar, cuando ya está guardada (automaticas.Segunda): en la importación global en la
        web (y Fusionar), al acabar la primera parte (_revisa_global; en la revisión, dentro de lo que se deshace), y
        en importa_global y Sobrescribir, al acabar todas las hojas. Se busca como al revisar (referencias.persona) y
        se pone en lo que creó su fila o en lo que cambia, con save(): en el historial, un cambio de la misma
        importación. Si no está (su fila tiene errores o no la crea), es un error de la fila que la nombra, en ella y
        en el resultado de su hoja: así, todo o nada, no se importa nada."""
        from personas import busqueda
        segundas, self.segundas = self.segundas, []
        for s in segundas:
            r = s.fila
            objeto = r.creada if r.estado == 'nueva' else r.existente if r.estado == 'cambia' else None
            if objeto is None or isinstance(objeto, Exception):
                continue        # no se ha creado ni cambiado (su error ya lo dice)
            titulo = s.regla.columnas[s.campo].titulo if s.campo in s.regla.columnas else s.campo
            try:
                persona = referencias.persona(s.texto)
                retirados = getattr(type(persona), 'RETIRADOS', None)
                if (not self.grande and retirados is not None
                        and type(persona)._default_manager.filter(retirados, pk=persona.pk).exists()):
                    # como su formulario (FormularioBase._sin_retirados): quien ya no está no se ofrece para lo nuevo
                    # (la persona es nueva en este fichero: no es la que ya tenía), en la web y al fusionar.
                    # importa_global y Sobrescribir (grande) lo cargan tal cual
                    como = getattr(type(persona), 'RETIRADO_COMO', 'está retirada')
                    raise ValueError(f'Esa opción no se puede elegir: {como} o no existe.')
                with transaction.atomic():
                    objeto = type(objeto)._default_manager.get(pk=objeto.pk)
                    setattr(objeto, s.campo, persona)
                    objeto.save(update_fields=[s.campo])
                continue
            except busqueda.NoEncontrada:
                motivo = (f'{titulo}: no se ha creado «{s.texto}» (la fila {s.donde.fila} de la hoja '
                          f'«{s.donde.hoja}»: mira su fila).')
            except busqueda.Ambigua as e:
                motivo = f'{titulo}: {e}.'
            except Exception as e:      # noqa: BLE001
                motivo = f'{titulo}: {mensaje(e)}'
            r.errores.append(motivo)
            r.estado, r.cambios = 'error', []
            resumen = next((h for h in reversed(resultado['hojas']) if h['hoja'] == r.hoja), None)
            if resumen is not None:
                for que in ('creadas', 'cambiadas'):
                    quedan = [x for x in resumen[que] if x['fila'] != r.numero]
                    resultado[que] -= len(resumen[que]) - len(quedan)
                    resumen[que] = quedan
                resumen['errores'].append({'fila': r.numero, 'texto': r.texto, 'motivo': motivo})
            resultado['errores'] += 1


def que_se_importa(nuevas, cambian, completan):
    """El texto del botón Importar: «3 filas nuevas, 2 cambios y 1 que completa lo nuevo» ('' si no hay nada). Lo usan
    la revisión al momento (Analisis.que_se_importa) y la guardada (guardada.py)."""
    partes = []
    if nuevas:
        partes.append(f'{nuevas} fila{"s" if nuevas != 1 else ""} nueva{"s" if nuevas != 1 else ""}')
    if cambian:
        partes.append(f'{cambian} cambio{"s" if cambian != 1 else ""}')
    if completan:
        partes.append(f'{completan} que completa{"n" if completan != 1 else ""} lo nuevo')
    return ', '.join(partes[:-1]) + (' y ' if len(partes) > 1 else '') + partes[-1] if partes else ''


def por_que_no(error):
    """Por qué no se ha importado, para quien importa (el mismo texto en la página y en la tarea de la cola): error es
    lo que ha lanzado importa() (SinCopia, Cambiada, FicheroInvalido, NoImportada o PermissionDenied) o None, lo que
    devuelve si ya estaba importada o descartada."""
    from .copia import SinCopia
    if error is None:
        return 'Este fichero ya se importó o se descartó.'
    if isinstance(error, SinCopia):
        return (f'No se ha podido hacer la copia cifrada de antes de sobrescribir ({error}): no se ha borrado ni '
                'importado nada.')
    if isinstance(error, Cambiada):
        return ('El inventario ha cambiado desde que revisaste este fichero y ya no sale lo mismo: revísalo otra vez '
                'antes de importar. No se ha importado nada.')
    if isinstance(error, PermissionDenied):
        return f'{str(error) or "No tienes permiso para importarlo."} No se ha importado nada.'
    return f'{error} No se ha importado nada.'


def choca(error):
    """¿Es un choque con otro proceso que cambia las mismas filas a la vez (el escáner, por ejemplo): un interbloqueo
    o un candado que no llega (DeadlockDetected, LockNotAvailable)? PostgreSQL deshace la transacción, y se puede
    volver a intentar. Mira también lo que lo causó (Django envuelve el error de psycopg)."""
    vistos = set()
    while error is not None and id(error) not in vistos:
        vistos.add(id(error))
        if getattr(error, 'sqlstate', None) in ('40P01', '55P03'):
            return True
        error = error.__cause__ or error.__context__
    return False


def primera_pasada(contenido, usuario=None):
    """importa_global y sobrescribir (grande): lo que dice qué hojas y qué columnas tiene el resto del fichero (las
    categorías de máquina y los campos personalizados, orden.definen_las_hojas()), guardado antes de leerlo entero.
    Las columnas de la hoja de las categorías que aún no se conocen (las de un campo personalizado de las categorías
    que crea el mismo fichero) se apartan: la segunda pasada, que lee el fichero entero, la pone al día con ellas (lo
    que ya estaba toma lo del fichero: automaticas.ReglaFormulario.comprueba) y dice lo que no se lee."""
    return Analisis(contenido, usuario, grande=True, solo=definen_las_hojas(), aparta=True)


def junta(primera, resumen, segunda, otro):
    """Lo que dice de una hoja la segunda pasada (la que la vuelve a leer, ya con los campos personalizados del
    fichero: segunda, con su resumen de _crea, otro), en la primera (primera y resumen, que quedan con lo de las
    dos): sus errores, lo que cambia de lo que ya estaba y las columnas que siguen sin ser de la plantilla. Lo que la
    primera creó y la segunda completa (sus campos personalizados) sigue siendo nuevo."""
    filas = {f.numero: f for f in primera.filas}
    for f in segunda.filas:
        p = filas.get(f.numero)
        if p is None:
            continue
        if f.estado == 'error':
            p.errores += [e for e in f.errores if e not in p.errores]
            p.estado, p.cambios = 'error', []
        elif f.estado == 'cambia' and p.estado in ('existe', 'cambia'):
            p.estado, p.cambios = 'cambia', [*p.cambios, *f.cambios]
    primera.bloquean, primera.hoja.sobran = segunda.bloquean, segunda.hoja.sobran
    ya = {(e['fila'], e['motivo']) for e in resumen['errores']}
    resumen['errores'] += [e for e in otro['errores'] if (e['fila'], e['motivo']) not in ya]
    cambiadas = {c['fila']: c for c in resumen['cambiadas']}
    for c in otro['cambiadas']:
        if c['fila'] in cambiadas:
            cambiadas[c['fila']]['cambios'] = [*cambiadas[c['fila']]['cambios'], *c['cambios']]
        else:
            resumen['cambiadas'].append(c)


def _suma(resultado):
    """Los totales del resultado, otra vez, de lo de cada hoja (después de junta())."""
    for k in ('creadas', 'cambiadas', 'completadas', 'errores'):
        resultado[k] = sum(len(h[k]) for h in resultado['hojas'])


def sin_leer(hojas, otras):
    """Lo que no se leería de un Excel, [(hoja, 1, motivo)]: las hojas que no son de ninguna plantilla y las columnas
    que no son de la suya (lectura.Hoja.sobran). importa_global no sigue con nada de eso: se perdería."""
    return [(hoja, 1, 'no es de ninguna plantilla') for hoja in otras] + [
        (h.titulo, 1, f'columnas que no son de su plantilla: {", ".join(h.sobran)}') for h in hojas if h.sobran]


def _en_orden(hojas):
    """Las hojas en el orden de orden()."""
    posicion = {clave: n for n, clave in enumerate(orden())}
    return sorted(hojas, key=lambda h: posicion[h.plantilla.clave])


def analiza(contenido, usuario=None, plantilla='', modo=Importacion.Modo.ALTAS, ignoradas=None, fijos=None,
            guarda=False, segundo_plano=False, espera=True):
    """Analisis, pero un fallo inesperado (un Excel raro que openpyxl o una conversión no esperaban) sale como
    FicheroInvalido: la página lo explica y deja descartar el fichero, en vez de dar un error 500. Con plantilla, el
    fichero es un CSV de esa plantilla. En «Sobrescribir», la de sobrescribir.py (vacía el inventario e importa como en
    una instalación nueva; en la revisión, lo deshace). segundo_plano y espera, los de Analisis: Ocupada (y Parada, si
    lo paran: avance.py) no son un fallo del fichero, y salen tal cual; en segundo plano, un choque con otro proceso
    (choca()), tampoco."""
    try:
        if modo == Importacion.Modo.SOBRESCRIBIR:
            from .sobrescribir import Sobrescritura
            return Sobrescritura(contenido, usuario, guarda, segundo_plano=segundo_plano, espera=espera)
        return Analisis(contenido, usuario, plantilla, modo, ignoradas, fijos=fijos, guarda=guarda,
                        segundo_plano=segundo_plano, espera=espera)
    except (lectura.FicheroInvalido, Ocupada):
        raise
    except NoImportada as e:        # al sobrescribir: lo que no se leería (se perdería)
        raise lectura.FicheroInvalido(f'{e} Para sobrescribir no puede quedar nada sin leer: corrige el fichero (o '
                                      'elige «Fusionar»).') from None
    except Exception as e:      # noqa: BLE001
        if segundo_plano and choca(e):      # no es del fichero: la cola lo vuelve a intentar (segundo_plano.py)
            raise
        log.exception('No se puede comprobar un Excel subido')
        raise lectura.FicheroInvalido(f'No se puede comprobar el Excel: {mensaje(e)}') from None


def guarda(analisis):
    """Guarda lo revisado (las filas nuevas, las que cambian y las que completan lo nuevo) y, si es todo o nada y algo
    falla, NoImportada: para quien ya está en su transacción (importa_global --fusionar)."""
    _crea(analisis.hojas, analisis.resultado)
    analisis.sin_errores()


def importa(importacion, usuario=None, huella=None, espera=True):
    """Crea las filas nuevas del Excel de una importación (y guarda las que cambian, en «Altas y cambios») y la marca
    como hecha. Devuelve el resultado, o None si ya estaba importada o descartada (la fila queda bloqueada mientras
    tanto: dos clics seguidos no importan dos veces). Con huella (la de la revisión que vio el usuario), lanza
    Cambiada si ahora no sale lo mismo; si es todo o nada y no se puede, NoImportada (y no queda nada).
    «Sobrescribir» (sobrescribir.py): solo un superusuario (si no, PermissionDenied); el inventario se vacía y se
    importa el Excel en esta misma transacción y, antes de guardar, se hace la copia cifrada de la base (copia.py: si
    no se puede, SinCopia y no se guarda nada); el resultado lleva lo borrado y la copia. Una importación en la cola de
    tareas (en_segundo_plano) se lee como en ella (Analisis con segundo_plano). Sin espera, si otra importación tiene
    BLOQUEO, Ocupada (y no se hace nada)."""
    sobrescribe = importacion.modo == Importacion.Modo.SOBRESCRIBIR
    if sobrescribe and usuario is not None and not usuario.is_superuser:
        raise PermissionDenied('Sobrescribir el inventario solo lo puede hacer un administrador.')
    with transaction.atomic():
        bloquea(espera)
        importacion = Importacion.objects.select_for_update().get(pk=importacion.pk)
        if importacion.estado != Importacion.Estado.COMPROBADA:
            return None
        # en el contexto de la importación también lo que la global guarda antes de revisar el resto (los campos
        # personalizados nuevos...); si luego no sale lo mismo que se revisó, se deshace con todo lo demás
        motivo = f'{"Sobrescribir" if sobrescribe else "Importación"} ({importacion.fichero})'
        with pghistory.context(motivo=motivo, importacion=importacion.pk):
            analisis = analiza(bytes(importacion.contenido), usuario, importacion.plantilla, importacion.modo,
                               importacion.ignoradas, importacion.fijos, guarda=True,
                               segundo_plano=importacion.en_segundo_plano, espera=espera)
            if huella is not None and analisis.huella() != huella:
                raise Cambiada
            _crea(analisis.hojas, analisis.resultado)
        analisis.sin_errores()
        resultado = analisis.resultado
        if sobrescribe:
            # la copia de lo que se sobrescribe, ya sabiendo que el Excel se puede importar: pg_dump copia lo que está
            # guardado (lo de esta transacción aún no lo está). Si no se puede, no se guarda nada. Mientras se hace no
            # se para: si acaba, la importación sigue hasta el final
            from .copia import haz
            avance.fase('Haciendo la copia cifrada')
            resultado['copia'] = str(haz())
        if analisis.marca_vrf:
            resultado['usa_vrf'] = True         # se ha marcado «Usa VRF» en Ajustes: el fichero traía VRFs
        importacion.estado = Importacion.Estado.HECHA
        importacion.importada = timezone.now()
        importacion.resultado = resultado
        # lo que de verdad se ha leído (las hojas de una categoría nueva del mismo fichero también)
        importacion.entidad = Importacion.entidad_de(h.plantilla.clave for h in analisis.hojas)
        importacion.es_global = analisis.todo_o_nada
        importacion.contenido = b''         # el fichero lleva datos personales: no se guarda más de lo necesario
        importacion.revision, importacion.errores_excel = {}, b''      # lo que salió de revisarlo, también
        importacion.save()
    return resultado


def _crea_fila(regla, f):
    """Crea una fila nueva en su propio punto de guardado: f.creada es el objeto o, si falla, el error (una fila que
    falla no para las demás); f.tareas, lo que hay que hacer con ella al acabar su hoja."""
    antes = len(regla.al_final)
    try:
        with transaction.atomic():
            f.creada = regla.crea(f.datos)
    except Exception as e:      # noqa: BLE001
        f.creada = e
    f.tareas = regla.al_final[antes:]


# las filas que _crea() guarda (las de las fases «Guardando» del avance)
SE_GUARDAN = ('nueva', 'cambia', 'completa')


def _crea(hojas, resultado):
    """Crea las filas nuevas de esas hojas que no se han creado ya (importa_global las crea al revisarlas) y guarda
    las que cambian, cada una en su propio punto de guardado, y apunta en el resultado qué se creó, qué cambió (con
    lo que cambió) y qué no. Las ya guardadas (HojaRevisada.hecha) no se vuelven a guardar."""
    if por_guardar := sum(f.estado in SE_GUARDAN for h in hojas if not h.hecha for f in h.filas):
        avance.fase('Guardando', por_guardar)
    for h in hojas:
        if h.hecha:
            continue
        resumen = {'hoja': h.titulo, 'creadas': [], 'cambiadas': [], 'completadas': [], 'errores': [],
                   'existentes': h.existentes}
        tareas = []         # lo que se hace al acabar la hoja (lo que depende de otras filas de la misma hoja)
        # lo que la fila solo añade a lo que ya está (Columna.solo_anade), si la regla lo tiene
        completa = getattr(h.regla, 'completa', None)
        for f in h.filas:
            if f.estado in SE_GUARDAN:
                avance.fila(h.titulo)
            if f.estado == 'error':
                resumen['errores'].append({'fila': f.numero, 'texto': f.texto, 'motivo': ' '.join(f.errores)})
            if f.estado in ('cambia', 'completa'):
                try:
                    with transaction.atomic():
                        if f.estado == 'cambia':
                            objeto = h.regla.guarda_cambios(f.existente, f.datos)
                        else:
                            objeto = h.regla.guarda_relleno(_lo_que_completa(f), f.datos)
                        if completa is not None:
                            completa(objeto, f.datos)
                except Exception as e:      # noqa: BLE001  una fila que falla no para las demás
                    resumen['errores'].append({'fila': f.numero, 'texto': f.texto, 'motivo': mensaje(e)})
                    continue
                resumen['cambiadas' if f.estado == 'cambia' else 'completadas'].append(
                    {'fila': f.numero, 'texto': str(objeto), 'url': objeto.get_absolute_url(),
                     'cambios': [str(c) for c in f.cambios]})
            if f.estado == 'existe' and f.datos.get('completa') and completa is not None:
                # lo que pone al día en lo que ya está, en los dos modos, si su fila lo pide (datos['completa']): el
                # puerto que vuelve a ver un escaneo (ReglaPuertoAbierto.revisa_existente), la MAC vista que se
                # ha vuelto a ver (ReglaMacVista) y el equipo que ya está en la cola de equipos descubiertos
                # (ReglaResultadoEscaneo: como visto otra vez). Lo dicen los avisos de su fila
                try:
                    with transaction.atomic():
                        completa(f.existente, f.datos)
                except Exception as e:      # noqa: BLE001
                    resumen['errores'].append({'fila': f.numero, 'texto': f.texto, 'motivo': mensaje(e)})
            if f.estado != 'nueva':
                continue
            if f.creada is None:
                _crea_fila(h.regla, f)
            if isinstance(f.creada, Exception):
                resumen['errores'].append({'fila': f.numero, 'texto': f.texto, 'motivo': mensaje(f.creada)})
                continue
            objeto = f.creada
            tareas.extend((f, objeto, tarea) for tarea in f.tareas)
            resumen['creadas'].append({'fila': f.numero, 'texto': str(objeto), 'url': objeto.get_absolute_url()})
        for f, objeto, tarea in tareas:
            try:
                with transaction.atomic():
                    tarea()
            except Exception as e:      # noqa: BLE001
                resumen['errores'].append({'fila': f.numero, 'texto': str(objeto), 'motivo': mensaje(e)})
        resultado['creadas'] += len(resumen['creadas'])
        resultado['cambiadas'] += len(resumen['cambiadas'])
        resultado['completadas'] = resultado.get('completadas', 0) + len(resumen['completadas'])
        resultado['errores'] += len(resumen['errores'])
        resultado['hojas'].append(resumen)


def _lo_que_completa(f):
    """Lo que ha creado la fila de la hoja anterior que completa esta («Completa»): se crea antes (su hoja va antes)."""
    antes = f.completa_a
    if antes.creada is None or isinstance(antes.creada, Exception):
        raise ValidationError(f'No se ha creado lo que completa (la fila {antes.numero} de la hoja «{antes.hoja}»): '
                              'mira su fila.')
    return antes.creada
