"""
La importación en segundo plano: lo que no cabe en una petición se revisa y se importa en una
cola de tareas en la base (models.Tarea), que atiende un proceso aparte (manage.py atiende_tareas), una tarea cada vez
y por orden de llegada. La página enseña por dónde va y lo que salió de revisarla (guardada.py).

- encola(importacion, tipo, usuario, **datos): la pide (revisar o importar; al importar, datos lleva la huella de la
  revisión que se vio). Desde entonces la importación va siempre por la cola (en_segundo_plano). Si ya hay una de ese
  tipo esperando, es esa (una revisión: la de quien la pide ahora, en su mismo puesto); una revisión nueva para la
  importación que esperaba en la cola: lo revisado ya no vale.
- siguiente(): la más antigua en cola, ya en marcha (otro proceso no la toma: select_for_update con skip_locked).
- ejecuta(tarea, avance): el trabajo; devuelve (estado, texto) de cómo ha acabado y no escribe en la tarea (lo apunta
  quien la atiende, con termina()). Antes de nada comprueba que la importación sigue sin importar y con su fichero, y
  que la cuenta que la pidió sigue existiendo, activa y pudiendo hacerlo (sin usuario, el motor lo permitiría todo;
  sobrescribir, solo un administrador). Cuenta las filas sin leer el fichero (con más del máximo, ni lo lee) y revisa
  o importa como la página: con el almacén de una petición (nucleo.peticion.almacen) y, en el historial, la cuenta, la
  página de importar y el motivo de siempre. Si otra importación está en marcha (BLOQUEO), espera a que acabe sin
  bloquear nada, y se puede parar mientras. Si lo paran o se cae a mitad, la transacción lo deshace todo: no queda
  nada a medias.
- termina(tarea, estado, texto, avance): lo apunta en la tarea. Una revisión interrumpida vuelve a la cola.
- atiende_pendientes(): todas las de la cola, una detrás de otra, en este hilo: para las pruebas (las de los demás
  paquetes también: después de subir o de importar por la web lo que va a la cola).
- recupera(motivo, salvo): las que quedaron «en marcha» de un proceso que ya no está (se ha caído o reiniciado):
  importar queda «interrumpida» (se vuelve a lanzar desde su página, y la huella comprueba que se importa lo revisado);
  revisar vuelve a la cola, hasta INTENTOS_REVISAR veces.
- trabajador_en_marcha(): si hay un proceso atendiendo la cola (con el candado de sesión TRABAJADOR).
- va_a_la_cola(importacion, al_momento): por qué se revisa e importa en segundo plano, o '' si va al momento (la
  única que lo decide; la página, vistas.py). importando(importacion): si tiene una importación en marcha en la cola
  (su fila está bloqueada: las páginas no escriben en ella).
"""
import logging

import pghistory
from django.contrib.auth import get_user_model
from django.core.exceptions import PermissionDenied
from django.db import connection, transaction
from django.urls import reverse
from django.utils import timezone

from nucleo.peticion import almacen

from . import avance, copia, excel, guardada, lectura, proceso
from .models import Importacion, Tarea
from .permisos import puede_importar

log = logging.getLogger(__name__)

TRABAJADOR = 7203102        # pg_advisory_lock de sesión: el proceso que atiende la cola (uno solo a la vez)
INTENTOS_REVISAR = 2        # las veces que empieza una revisión que se corta antes de darla por fallida
ESPERA = 5                  # segundos entre dos intentos mientras otra importación está en marcha

CONTANDO = 'Contando las filas'
ESPERANDO = 'Esperando a que acabe otra importación'
GUARDANDO = 'Guardando la revisión'
PARADA_POR_QUIEN_LA_PIDIO = 'Parada por quien la pidió: no se ha guardado nada.'
YA_NO_VALE = 'Se ha pedido otra revisión: lo revisado ya no vale.'
CHOQUE = ('Ha chocado con otro proceso que cambiaba las mismas filas (el escáner, por ejemplo): no se ha guardado '
          'nada.')
INESPERADO = ('Ha fallado por un error inesperado: no se ha guardado nada. El detalle está en el registro del '
              'contenedor tareas.')
CORTADA_DOS_VECES = 'La revisión se ha cortado dos veces: ¿es demasiado grande para este servidor?'
DESCARTADA = 'Se ha descartado la importación mientras se revisaba: no se ha guardado la revisión.'
PARADA_ANTES = 'Parada antes de empezar: no se ha hecho nada.'
CAMBIADA = ('El inventario ha cambiado desde la revisión: se está revisando otra vez; luego vuelve a pulsar Importar. '
            'No se ha importado nada.')

# por qué va a la cola (va_a_la_cola)
GRANDE = (f'Es grande: más de {lectura.FILAS_AL_MOMENTO} filas con datos o más de '
          f'{lectura.en_mb(lectura.MAX_BYTES_AL_MOMENTO)} MB.')
SOBRESCRIBIR = 'Sobrescribir se revisa e importa siempre en segundo plano.'
FUSIONAR = 'Fusionar un Excel de varias hojas se revisa e importa en segundo plano.'
YA = 'Ya está en segundo plano.'
OCUPADA = 'Hay otra importación en marcha: esta se revisa en segundo plano en cuanto acabe.'


def va_a_la_cola(importacion, al_momento=None):
    """Por qué esa importación se revisa e importa en segundo plano, o '' si va al momento (dentro de la petición, como
    siempre): todo «Sobrescribir», todo Excel de varias hojas en «Altas y cambios» («Fusionar»), lo que ya está en la
    cola (en_segundo_plano) y lo grande (lectura.al_momento: más de FILAS_AL_MOMENTO filas con datos o de
    MAX_BYTES_AL_MOMENTO). al_momento: lo que ha dicho ya lectura.al_momento de su fichero (si no, se mira; un fichero
    que no se puede leer va al momento, y su revisión lo explica). Lo que llega mientras otra importación está en
    marcha (proceso.Ocupada) lo manda a la cola la página, con OCUPADA."""
    if importacion.modo == Importacion.Modo.SOBRESCRIBIR:
        return SOBRESCRIBIR
    if importacion.es_global and importacion.modo == Importacion.Modo.CAMBIOS:
        return FUSIONAR
    if importacion.en_segundo_plano:
        return YA
    if al_momento is None:
        try:
            al_momento = lectura.al_momento(bytes(importacion.contenido), importacion.plantilla)[0]
        except lectura.FicheroInvalido:
            al_momento = True
    return '' if al_momento else GRANDE


def importando(importacion):
    """¿Se está importando en la cola? Entonces su fila está bloqueada (proceso.importa, select_for_update): quien
    escribiera en ella esperaría a que acabe. Se mira por la tarea, sin tocar la fila."""
    return Tarea.objects.filter(importacion_id=getattr(importacion, 'pk', importacion), tipo=Tarea.Tipo.IMPORTAR,
                                estado=Tarea.Estado.EN_MARCHA).exists()


# ------------------------------------------------------------------ la cola
def encola(importacion, tipo, usuario, **datos):
    """Pide revisar o importar (tipo, Tarea.Tipo) esa importación en segundo plano, a nombre de usuario (con sus
    permisos se hará), y devuelve su tarea. La importación pasa a ir por la cola (en_segundo_plano). Si ya hay una
    importación de ella en la cola o en marcha, es esa. Una revisión nueva para la importación que esperaba en la cola
    (lo revisado ya no vale) y, si ya había otra revisión esperando, es esa, ahora de quien la pide (la que está en
    marcha se revisó con lo de antes: la nueva va detrás y lo vuelve a revisar)."""
    ahora = timezone.now()
    with transaction.atomic():
        with connection.cursor() as cursor:     # las tareas de una importación, una petición cada vez
            cursor.execute('SELECT pg_advisory_xact_lock(%s::integer, %s::integer)', [TRABAJADOR, importacion.pk])
        Importacion.objects.filter(pk=importacion.pk, en_segundo_plano=False).update(en_segundo_plano=True)
        importacion.en_segundo_plano = True
        activas = list(Tarea.objects.filter(importacion_id=importacion.pk, estado__in=Tarea.ACTIVAS)
                       .order_by('pedida', 'pk'))
        en_cola = [t for t in activas if t.estado == Tarea.Estado.EN_COLA]
        if tipo == Tarea.Tipo.REVISAR:
            Tarea.objects.filter(pk__in=[t.pk for t in en_cola if t.tipo == Tarea.Tipo.IMPORTAR]).update(
                estado=Tarea.Estado.PARADA, terminada=ahora, error=YA_NO_VALE)
            ya = next((t for t in en_cola if t.tipo == Tarea.Tipo.REVISAR), None)
            if ya is not None:
                ya.pedida_por, ya.datos = usuario, datos
                ya.save(update_fields=['pedida_por', 'datos'])
                return ya
        elif (ya := next((t for t in activas if t.tipo == tipo), None)) is not None:
            return ya
        return Tarea.objects.create(importacion_id=importacion.pk, tipo=tipo, pedida_por=usuario, pedida=ahora,
                                    datos=datos)


def siguiente():
    """La tarea que toca (la más antigua en cola), ya en marcha (con cuándo empezó, su latido y un intento más), o
    None si no hay. La que esté tomando otro proceso a la vez no se toca (skip_locked)."""
    with transaction.atomic():
        tarea = (Tarea.objects.select_for_update(skip_locked=True).filter(estado=Tarea.Estado.EN_COLA)
                 .order_by('pedida', 'pk').first())
        if tarea is None:
            return None
        ahora = timezone.now()
        tarea.estado, tarea.empezada, tarea.latido, tarea.terminada = Tarea.Estado.EN_MARCHA, ahora, ahora, None
        tarea.intentos += 1
        tarea.fase, tarea.hoja, tarea.hechas, tarea.total = '', '', 0, 0
        tarea.save(update_fields=['estado', 'empezada', 'latido', 'terminada', 'intentos', 'fase', 'hoja', 'hechas',
                                  'total'])
        return tarea


def termina(tarea, estado, texto, avance_=None):
    """Apunta en la tarea cómo ha acabado (lo que ha devuelto ejecuta()): su estado, el texto (si no ha ido bien),
    cuándo y, con su avance, por dónde iba. Una revisión interrumpida vuelve a la cola: si la ha cortado el proceso que
    la atiende al pararse (una actualización, un reinicio), sin contar como intento; si no (un choque con otro
    proceso), hasta INTENTOS_REVISAR. Devuelve el estado en que queda."""
    ahora = timezone.now()
    campos = {'latido': ahora}
    if avance_ is not None:
        va = avance_.como_va()
        campos.update(fase=va['fase'][:120], hoja=va['hoja'][:100], hechas=va['hechas'], total=va['total'])
    if tarea.tipo == Tarea.Tipo.REVISAR and estado == Tarea.Estado.INTERRUMPIDA:
        por_el_proceso = avance_ is not None and avance_.parado and avance_.interrumpida
        intentos = max(0, tarea.intentos - 1) if por_el_proceso else tarea.intentos
        if por_el_proceso or intentos < INTENTOS_REVISAR:
            estado = Tarea.Estado.EN_COLA
            campos.update(intentos=intentos, terminada=None)
    if estado != Tarea.Estado.EN_COLA:
        campos['terminada'] = ahora
    campos.update(estado=estado, error=texto)
    Tarea.objects.filter(pk=tarea.pk).update(**campos)
    for campo, valor in campos.items():
        setattr(tarea, campo, valor)
    return estado


def atiende_pendientes():
    """Atiende todas las tareas de la cola, una detrás de otra, en este hilo, y devuelve cuántas. Apunta en cada una su
    estado al empezar y al acabar, pero no su avance a mitad: en el mismo hilo iría dentro de la transacción de la
    importación (y dejaría la fila de la tarea bloqueada para Parar). Es para las pruebas: las de una página que manda
    algo a la cola lo llaman después de subirlo (y de importarlo)."""
    hechas = 0
    while (tarea := siguiente()) is not None:
        suyo = avance.Avance()
        termina(tarea, *ejecuta(tarea, suyo), suyo)
        hechas += 1
    return hechas


def recupera(motivo, salvo=()):
    """Las tareas «en marcha» de un proceso que ya no está (se ha caído, o lo han reiniciado a mitad), salvo las de
    salvo (tareas o sus pk: las que lleva un hilo de este proceso): importar queda «interrumpida» (no se ha guardado
    nada; se vuelve a lanzar desde su página); revisar vuelve a la cola hasta INTENTOS_REVISAR veces y luego queda
    «fallida» (algo la corta cada vez: ¿es demasiado grande para el servidor?). motivo: lo que pasó. Devuelve
    cuántas."""
    salvo = [getattr(t, 'pk', t) for t in salvo]
    ahora = timezone.now()
    with transaction.atomic():
        tareas = list(Tarea.objects.select_for_update(skip_locked=True).filter(estado=Tarea.Estado.EN_MARCHA)
                      .exclude(pk__in=salvo))
        for t in tareas:
            if t.tipo == Tarea.Tipo.IMPORTAR:
                t.estado, t.error, t.terminada = Tarea.Estado.INTERRUMPIDA, motivo, ahora
            elif t.intentos < INTENTOS_REVISAR:
                t.estado, t.error = Tarea.Estado.EN_COLA, motivo
            else:
                t.estado, t.error, t.terminada = Tarea.Estado.FALLIDA, f'{CORTADA_DOS_VECES} {motivo}', ahora
            t.save(update_fields=['estado', 'error', 'terminada'])
    return len(tareas)


def trabajador_en_marcha():
    """¿Hay un proceso atendiendo la cola? Lo dice el candado de sesión TRABAJADOR, tomado en esta base (pg_locks)."""
    with connection.cursor() as cursor:
        cursor.execute("SELECT EXISTS (SELECT 1 FROM pg_locks WHERE locktype = 'advisory' AND granted "
                       'AND database = (SELECT oid FROM pg_database WHERE datname = current_database()) '
                       'AND classid = %s AND objid = %s AND objsubid = 1)',
                       [TRABAJADOR >> 32, TRABAJADOR & 0xFFFFFFFF])
        return cursor.fetchone()[0]


# ------------------------------------------------------------------ el trabajo
def ejecuta(tarea, avance_):
    """Hace la tarea (revisar o importar su importación) y devuelve (estado, texto): «hecha» (texto vacío) o por qué
    no («fallida», «parada» o «interrumpida»). No escribe en la tarea (lo apunta quien la atiende); la revisión se
    guarda en la importación (guardada.de, o {'error': texto} si el fichero no se puede importar). avance_: por dónde
    va (avance.Avance), y la forma de pararlo."""
    with almacen(), avance.con(avance_):
        try:
            return _ejecuta(tarea)
        except avance.Parada as e:
            return (Tarea.Estado.INTERRUMPIDA if e.interrumpida else Tarea.Estado.PARADA), e.motivo
        except Exception as e:      # noqa: BLE001  lo que sea, la tarea acaba y la cola sigue
            if proceso.choca(e):
                log.warning('La tarea %s ha chocado con otro proceso: %s', tarea.pk, e)
                return Tarea.Estado.INTERRUMPIDA, CHOQUE
            log.exception('Ha fallado la tarea %s (%s de la importación %s)', tarea.pk, tarea.tipo,
                          tarea.importacion_id)
            return Tarea.Estado.FALLIDA, INESPERADO


def _ejecuta(tarea):
    fallida = Tarea.Estado.FALLIDA
    if Tarea.objects.filter(pk=tarea.pk, parar=True).exists():
        return Tarea.Estado.PARADA, PARADA_POR_QUIEN_LA_PIDIO
    importacion = Importacion.objects.filter(pk=tarea.importacion_id).first()
    if importacion is None or importacion.estado != Importacion.Estado.COMPROBADA:
        return fallida, proceso.por_que_no(None)
    if not importacion.contenido:
        return fallida, 'El fichero de esta importación ya no está guardado: súbelo otra vez.'
    usuario, porque = _quien(tarea, importacion)
    if usuario is None:
        return fallida, porque
    if not importacion.en_segundo_plano:        # revisada e importada igual: sin los topes de la petición
        Importacion.objects.filter(pk=importacion.pk).update(en_segundo_plano=True)
        importacion.en_segundo_plano = True
    contenido = bytes(importacion.contenido)
    try:
        # antes de leerlo: con más filas que el máximo, ni se lee (se deja de contar al pasarlo)
        avance.fase(CONTANDO)
        filas, _, _ = lectura.cuenta(contenido, importacion.plantilla, hasta=lectura.MAX_FILAS + 1, grande=True)
        if filas > lectura.MAX_FILAS:
            raise lectura.FicheroInvalido(lectura.maximo_superado(lectura.MAX_FILAS, mas=True))
    except lectura.FicheroInvalido as e:
        if tarea.tipo == Tarea.Tipo.REVISAR:
            return _guarda(importacion, {'error': str(e)})
        return fallida, proceso.por_que_no(e)
    if tarea.tipo == Tarea.Tipo.REVISAR:
        return _revisa(importacion, usuario, contenido)
    return _importa(tarea, importacion, usuario)


def _quien(tarea, importacion):
    """(la cuenta que pidió la tarea, '') si aún puede hacerla; si no, (None, por qué no). Sin usuario el motor lo
    permitiría todo: si la cuenta ya no está, nada."""
    usuario = get_user_model().objects.filter(pk=tarea.pedida_por_id).first() if tarea.pedida_por_id else None
    if usuario is None:
        return None, 'La cuenta que la pidió ya no existe: no se ha hecho nada.'
    if not usuario.is_active:
        return None, 'La cuenta que la pidió está desactivada: no se ha hecho nada.'
    if not puede_importar(usuario):
        return None, ('La cuenta que la pidió ya no puede importar (hace falta poder dar de alta alguna tabla del '
                      'inventario): no se ha hecho nada.')
    if not (usuario.is_superuser or importacion.usuario_id == usuario.pk):
        return None, ('La cuenta que la pidió ya no puede ver esta importación (la subió otra cuenta): no se ha hecho '
                      'nada.')
    if importacion.modo == Importacion.Modo.SOBRESCRIBIR and not usuario.is_superuser:
        return None, ('Sobrescribir el inventario solo lo puede hacer un administrador, y la cuenta que lo pidió ya no '
                      'lo es: no se ha hecho nada.')
    return usuario, ''


def _sin_ocupar(hace):
    """hace(): lo que revisa o importa sin esperar a BLOQUEO. Si otra importación lo tiene (Ocupada: importa_global,
    o una pequeña de la página), lo dice en su fase y lo vuelve a intentar cada ESPERA segundos; mientras tanto se
    puede parar."""
    while True:
        try:
            return hace()
        except proceso.Ocupada:
            avance.fase(ESPERANDO)
            avance.espera(ESPERA)


def _revisa(importacion, usuario, contenido):
    """Revisa la importación como la página (proceso.analiza, sin los topes de la petición) y guarda lo que sale."""
    try:
        a = _sin_ocupar(lambda: proceso.analiza(contenido, usuario, importacion.plantilla, importacion.modo,
                                                 importacion.ignoradas, importacion.fijos, segundo_plano=True,
                                                 espera=False))
    except lectura.FicheroInvalido as e:
        return _guarda(importacion, {'error': str(e)})
    avance.fase(GUARDANDO)
    return _guarda(importacion, guardada.de(a), errores_excel=excel.errores(a) if a.errores else b'',
                   entidad=Importacion.entidad_de(h.plantilla.clave for h in a.hojas), es_global=a.todo_o_nada)


def _guarda(importacion, revision, **campos):
    """Guarda en la importación lo que ha salido de revisarla, si sigue sin importar (si la han descartado entretanto,
    no escribe nada)."""
    campos = {'errores_excel': b'', **campos}
    hecho = Importacion.objects.filter(pk=importacion.pk, estado=Importacion.Estado.COMPROBADA).update(
        revision=revision, revisada=timezone.now(), **campos)
    return (Tarea.Estado.HECHA, '') if hecho else (Tarea.Estado.PARADA, DESCARTADA)


def _importa(tarea, importacion, usuario):
    """La importa con la huella de la revisión que se vio (proceso.importa), como la página: en el historial, la cuenta
    que la pidió, la página de importar y el motivo de siempre («Importación (fichero)»)."""
    url = reverse('importacion:importar', args=[importacion.pk])
    try:
        with pghistory.context(user=usuario.pk, url=url):
            resultado = _sin_ocupar(lambda: proceso.importa(importacion, usuario, tarea.datos.get('huella', ''),
                                                            espera=False))
    except proceso.Cambiada:       # lo revisado ya no vale: otra revisión, con la cuenta que pulsó Importar
        encola(importacion, Tarea.Tipo.REVISAR, usuario, porque=CAMBIADA)
        return Tarea.Estado.FALLIDA, CAMBIADA
    except (copia.SinCopia, lectura.FicheroInvalido, proceso.NoImportada, PermissionDenied) as e:
        return Tarea.Estado.FALLIDA, proceso.por_que_no(e)
    if resultado is None:
        return Tarea.Estado.FALLIDA, proceso.por_que_no(None)
    return Tarea.Estado.HECHA, ''
