"""
Sobrescribir el inventario con el Excel entero. Al subir un Excel de varias hojas a una instalación que ya tiene datos
se elige qué hacer con lo que ya está: «Fusionar» (el modo «Altas y cambios»: se añade lo nuevo y se cambia lo que ya
está, con la revisión de cada cambio, todo o nada) o «Sobrescribir» (esto):

- solo un administrador (un superusuario; en manage.py, quien tiene el servidor) y con una confirmación escrita
  (CONFIRMACION);
- el inventario se vacía (vacia()) y el Excel se importa como importa_global en una instalación nueva y vacía (sin la
  columna ID, todo o nada, lo que trae tal cual), en la MISMA transacción: si el Excel tiene un error, o algo
  falla al guardarse, no se borra nada;
- antes de guardar, la copia cifrada de la base (copia.py): si en el servidor no se puede, lo dice y no sigue. Se hace
  cuando ya se sabe que el Excel se puede importar y con la transacción aún abierta: pg_dump copia lo que está
  guardado, es decir, el inventario de antes;
- se quedan las cuentas, los Ajustes (salvo «Usa VRF», que se marca si el Excel trae la hoja de los VRF, como en
  importa_global), el historial (lo borrado queda en él como baja, con el motivo «Sobrescribir (fichero)»), las
  importaciones, las notas (sin su objeto: el registro de cambios las enseña junto a su baja), lo que trae de serie
  una instalación nueva (las categorías de máquina y los tipos de ubicación: el Excel los pone al día) y lo que no va
  en el Excel (NO_SE_IMPORTA, y lo que no tiene plantilla y no apunta al inventario: los avisos del escáner...).

Qué se vacía: las tablas de las plantillas (inventario()) y lo que no puede quedarse sin ellas (que_se_borra(): lo
que les apunta y no puede quedarse vacío, como el estado de los segmentos del escáner; lo que puede, se pone a vacío).
Se borra con SQL (los disparadores del historial apuntan cada baja) y al acabar se comprueban las restricciones: si
algo sigue apuntando a lo borrado, falla ahí y no se borra nada.
"""
from collections import defaultdict

from django.apps import apps
from django.db import connection, models, transaction
from pghistory.models import Event

from nucleo.models import tal_cual

from . import avance, lectura, proceso
from .management.commands.importa_global import DE_SERIE
from .models import Importacion
from .plantillas import todas

CONFIRMACION = 'SOBRESCRIBIR'
# lo que se queda siempre (si apunta al inventario, se pone a vacío): las cuentas y lo de Django, el historial, los
# Ajustes, las notas y las importaciones (con sus tareas de la cola)
QUEDAN_APPS = {'auth', 'contenttypes', 'sessions', 'admin', 'pghistory'}
QUEDAN = {'nucleo.Ajustes', 'nucleo.Nota', 'importacion.Importacion', 'importacion.Tarea'}


def confirmado(texto):
    """¿Ha escrito la confirmación? (sin mirar mayúsculas ni espacios a los lados)."""
    return (texto or '').strip().upper() == CONFIRMACION


def inventario():
    """Los modelos que se vacían al sobrescribir: los de las plantillas (los VRF también, aunque «Usa VRF» esté sin
    marcar y no tengan plantilla), sin lo que trae de serie una instalación nueva (DE_SERIE: el Excel lo pone al día)
    ni lo que no se importa (NO_SE_IMPORTA: no va en el Excel, y se perdería)."""
    from red.models import VRF
    modelos = {apps.get_model(p.modelo)._meta.concrete_model for p in todas() if p.modelo not in DE_SERIE} | {VRF}
    return {m for m in modelos if not getattr(m, 'NO_SE_IMPORTA', False)}


def _se_queda(m):
    return m._meta.app_label in QUEDAN_APPS or m._meta.label in QUEDAN


def _apunta(m, a):
    """Los campos de m que apuntan a alguno de los modelos de `a` (sus claves ajenas)."""
    return [f for f in m._meta.concrete_fields
            if f.is_relation and f.related_model is not None and f.related_model._meta.concrete_model in a]


def que_se_borra(modelos=None):
    """(borrar, donde, anular): los modelos que se vacían enteros (inventario() y lo que no puede quedarse sin él: lo
    de varios a varios, lo que le apunta sin poder quedarse vacío), {modelo: campos} de los que se borran solo las
    filas que apuntan al inventario (lo que le apunta con CASCADE y puede ir vacío, si nada le apunta a él) y
    {modelo: campos} que se ponen a vacío (lo demás que apunta y puede ir vacío, también en lo que se queda siempre).
    modelos: todos los de la aplicación (con los de varios a varios), si no se dice."""
    modelos = [m for m in (modelos if modelos is not None else apps.get_models(include_auto_created=True))
               if not issubclass(m, Event) and not m._meta.proxy and m._meta.managed]
    borrar = set(inventario())
    while True:
        donde, anular, mas = defaultdict(list), defaultdict(list), set()
        for m in modelos:
            if m in borrar:
                continue
            for f in _apunta(m, borrar):
                if _se_queda(m):
                    if not f.null:
                        raise RuntimeError(f'{m._meta.label}.{f.name} apunta al inventario y no puede ir vacío: no se '
                                           'puede sobrescribir.')
                    anular[m].append(f)
                elif m._meta.auto_created or not f.null:
                    mas.add(m)
                elif f.remote_field.on_delete is models.CASCADE:
                    donde[m].append(f)
                else:
                    anular[m].append(f)
        # de lo que se borra en parte, lo que tiene algo que le apunta se borra entero (y eso, como lo demás)
        mas |= {m for m in donde if any(_apunta(r, {m}) for r in modelos if r is not m and r not in borrar)}
        if not mas:
            return borrar, {m: c for m, c in donde.items() if m not in mas}, dict(anular)
        borrar |= mas


def vacia():
    """Vacía el inventario en la transacción de quien la llama (no guarda nada por su cuenta) y comprueba las
    restricciones. Devuelve [(nombre en plural, filas borradas)] de las tablas que tenían filas (sin las de varios a
    varios), por orden de las plantillas."""
    borrar, donde, anular = que_se_borra()
    q = connection.ops.quote_name
    borradas = defaultdict(int)
    with connection.cursor() as cursor:
        for m, campos in sorted(anular.items(), key=lambda x: x[0]._meta.label):
            for f in campos:
                cursor.execute(f'UPDATE {q(m._meta.db_table)} SET {q(f.column)} = NULL WHERE {q(f.column)} IS NOT NULL')
        for m, campos in sorted(donde.items(), key=lambda x: x[0]._meta.label):
            condicion = ' OR '.join(f'{q(f.column)} IS NOT NULL' for f in campos)
            cursor.execute(f'DELETE FROM {q(m._meta.db_table)} WHERE {condicion}')
            borradas[m] += cursor.rowcount
        for m in sorted(borrar, key=lambda m: m._meta.label):
            cursor.execute(f'DELETE FROM {q(m._meta.db_table)}')
            borradas[m] += cursor.rowcount
        # las restricciones, ya: si algo sigue apuntando a lo borrado, falla aquí (y no se borra nada)
        cursor.execute('SET CONSTRAINTS ALL IMMEDIATE')
        cursor.execute('SET CONSTRAINTS ALL DEFERRED')
    orden = {apps.get_model(p.modelo)._meta.concrete_model: n for n, p in reversed(list(enumerate(todas())))}
    return [(str(m._meta.verbose_name_plural), n) for m, n in
            sorted(borradas.items(), key=lambda x: (orden.get(x[0], len(orden)), x[0]._meta.label))
            if n and not m._meta.auto_created]


def _sin_hoja(hojas):
    """Lo que tiene filas y se va a quedar vacío porque el Excel no trae su hoja: [«licencias», «máquinas de la
    categoría Impresora»...]. Antes de vaciar."""
    from django.db.models import Count

    from maquinas.models import Maquina
    en_el_excel = {h.plantilla.modelo for h in hojas}
    salida = [str(m._meta.verbose_name_plural) for m in sorted(inventario(), key=lambda m: m._meta.label)
              if m._meta.label not in en_el_excel and m._default_manager.exists()]
    if 'maquinas.Maquina' in en_el_excel:
        categorias = {h.plantilla.fijos.get('categoria') for h in hojas if h.plantilla.modelo == 'maquinas.Maquina'}
        for nombre, n in Maquina.objects.order_by('categoria__nombre').values_list('categoria__nombre').annotate(
                n=Count('pk')):
            if nombre not in categorias:
                salida.append(f'máquinas {"de la categoría " + nombre if nombre else "sin categoría"} ({n})')
    return salida


class Sobrescritura(proceso.Analisis):
    """La revisión de un Excel que sobrescribe el inventario (Importacion.Modo.SOBRESCRIBIR) y, con guarda (la llaman
    proceso.importa() e importa_global, en su transacción), la importación: se vacía el inventario y se importa como
    importa_global en una instalación vacía (primero las categorías de máquina y los campos personalizados; cada fila,
    nada más revisarla; lo que trae, tal cual; sin la columna ID). Sin guarda, todo en un punto de guardado que
    se deshace al acabar. Tiene lo de una revisión (hojas, nuevas, errores, huella()...) y, además, borradas (lo que se
    borra) y sin_hoja (lo que se queda vacío porque el Excel no trae su hoja). Lo que no se leería (una hoja que no es
    de ninguna plantilla, una columna que no es de la suya) se perdería: NoImportada, antes de guardar nada."""

    def __init__(self, contenido, usuario=None, guarda=False, segundo_plano=False, espera=True):
        """segundo_plano: en la cola de tareas, con el máximo de filas (lectura.comprueba_maximo). Sin espera, si otra
        importación tiene BLOQUEO, proceso.Ocupada (en la revisión: al importar ya lo tiene proceso.importa())."""
        from nucleo.ajustes import usa_vrf
        from nucleo.models import Ajustes
        from nucleo.peticion import olvida
        self.usuario, self.modo, self.grande = usuario, Importacion.Modo.SOBRESCRIBIR, True
        self.cambia, self.todo_o_nada, self.vrf_sin_permiso, self.marca_vrf = False, True, False, False
        self.ignoradas, self.fijos, self.otras = {}, {}, []
        self.sin_topes, self.segundo_plano, self.espera = False, segundo_plano, espera
        try:
            with transaction.atomic():
                if not guarda:      # lo que se borra y se deshace no choca con una importación a la vez
                    proceso.bloquea(espera)
                if not usa_vrf() and proceso.trae_vrf(contenido, grande=True):
                    # como importa_global: sin «Usa VRF», las plantillas no llevan VRF
                    ajustes = Ajustes.actuales()
                    ajustes.usa_vrf = True
                    ajustes.save(update_fields=['usa_vrf', 'modificado'])
                    self.marca_vrf = True
                    olvida()
                avance.fase('Leyendo el fichero')
                hojas, _ = lectura.lee(contenido, '', True)
                if segundo_plano:
                    lectura.comprueba_maximo(hojas)
                self.sin_hoja = _sin_hoja(hojas)
                avance.fase('Vaciando el inventario')
                self.borradas = vacia()
                olvida()            # lo leído en la petición (los campos personalizados) ya no está
                with tal_cual():
                    antes = proceso.primera_pasada(contenido, usuario)
                    olvida()
                    resto = proceso.Analisis(contenido, usuario, grande=True)
                self._junta(antes, resto)
                if not guarda:
                    transaction.set_rollback(True)
        finally:
            olvida()

    def _junta(self, antes, resto):
        """Las dos pasadas en una (las hojas de la primera, con lo que creó ella y lo que dice de ellas la segunda: sus
        errores, proceso.junta), con las filas que han fallado al crearse como errores de su fila (para la revisión y
        la huella)."""
        primeras = {h.titulo: (h, r) for h, r in zip(antes.hojas, antes.resultado['hojas'])}
        self.hojas, hojas = [], []
        for h, r in zip(resto.hojas, resto.resultado['hojas']):
            if h.titulo in primeras:
                proceso.junta(*primeras[h.titulo], h, r)
                h, r = primeras[h.titulo]
            self.hojas.append(h)
            hojas.append(r)
        for h, r in zip(self.hojas, hojas):
            h.hecha = True          # ya guardada: proceso.importa() no la vuelve a guardar
            fallos = {e['fila']: e['motivo'] for e in r['errores']}
            for f in h.filas:
                if f.estado != 'error' and f.numero in fallos:
                    f.errores.append(fallos[f.numero])
                    f.estado = 'error'
        self.resultado = {'hojas': hojas, 'creadas': sum(len(r['creadas']) for r in hojas),
                          'cambiadas': sum(len(r['cambiadas']) for r in hojas), 'completadas': 0,
                          'existentes': self.existentes, 'errores': sum(len(r['errores']) for r in hojas),
                          'borradas': self.borradas}

    @property
    def total_borradas(self):
        return sum(n for _, n in self.borradas)
