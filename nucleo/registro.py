"""
El Registro de cambios (Administración → Registro de cambios) y las descargas del historial y de las notas: las
de todo, desde el Registro y con sus filtros, y las de un objeto, desde su pestaña Historial.

- En el Registro, cada foto con el nombre que tenía (también lo que no tiene campo de nombre: «Intranet en
  srv-web01»), el enlace a su ficha solo si todavía existe, «Importación (fichero)» enlazada a su resultado para quien
  puede verla y, junto a la Baja de un objeto, las notas que se quedaron sin él (un
  borrado que no pasó por Base.notas_objeto).
- El historial en CSV o Excel (nucleo.descargas): una fila por dato cambiado, con lo más reciente primero.
- Las notas en CSV o Excel. Para la administración, también las de una tabla que ya no existe (las de los roles de
  contacto, que quitó personas 0003): sin su nombre, con la tabla y el ID que tenían.

Lo que viene de otras tablas (los nombres, si sigue existiendo, la foto anterior con la que se compara) se busca de
una vez por tabla, no por fila; las descargas leen cada tabla de eventos en trozos.
"""
import heapq
from collections import defaultdict
from datetime import timedelta
from functools import reduce
from operator import itemgetter, or_
from types import SimpleNamespace

from django.contrib.auth import get_user_model
from django.db.models import OuterRef, Q, Subquery
from django.urls import reverse
from django.utils import timezone
from django.utils.text import capfirst

from . import descargas
from .ficha import permiso, url_de
from .filtros import un_id
from .historial import (ACCIONES, Nombres, campos_de, carga_relacionados, diferencias, modelos_eventos,
                        nombres_de_fotos, quien, seguido)

POR_TABLA = 400         # la página lee como mucho estas fotos de cada tabla...
EN_PAGINA = 400         # ... y enseña las más recientes de todas
TROZO = 2000            # las descargas leen cada tabla en trozos de estas filas
OPCIONES_DIAS = [(1, 'Último día'), (7, 'Últimos 7 días'), (30, 'Últimos 30 días'), (90, 'Últimos 90 días'),
                 (365, 'Último año'), (3650, 'Todo')]

COLUMNAS_HISTORIAL = ['Cuándo', 'Acción', 'Tabla', 'ID', 'Nombre', 'Campo', 'Antes', 'Después', 'Quién', 'Motivo',
                      'Página', 'Importación']
COLUMNAS_NOTAS = ['Cuándo', 'Quién', 'Tipo', 'Texto', 'Tabla', 'ID', 'Nombre']
YA_NO_EXISTE = ' (ya no existe)'
SIN_TABLA = '(ya no existe esa tabla)'
# en la página, cuando no se sabe sin leerlo todo si la descarga de los cambios se cortará (cada cambio da una fila por
# dato cambiado; contarlas es casi hacer la descarga): el fichero, si se corta, lo dice en su primera fila
AVISO_PUEDE = ('Puede que la descarga de los cambios pase de 100.000 filas (lleva una por cada dato cambiado): si '
               'pasa, trae las más recientes y lo dice en su primera fila. Filtra para descargar el resto.')


def aviso_cambios(minimo, maximo):
    """El aviso de la página sobre la descarga de los cambios: seguro que se corta (`minimo`, las filas que dará como
    poco: una por foto), puede que se corte (`maximo`, como mucho: una por dato de cada foto) o nada."""
    if descargas.hay_mas(minimo):
        return descargas.AVISO_TOPE
    return AVISO_PUEDE if descargas.hay_mas(maximo) else ''


def datos_por_foto(personalizados):
    """Para cada tabla de eventos (función), las filas que da como mucho una foto en la descarga: una por dato y por
    campo personalizado de su tabla. `personalizados`: {tabla: cuántos campos personalizados tiene}."""
    def cuantos(m):
        campos = campos_de(m)
        n = sum(1 for f in campos if f.name != 'campos_extra')
        if any(f.name == 'campos_extra' for f in campos):
            n += personalizados.get(seguido(m)._meta.label, 0)
        return max(1, n)
    return cuantos


def personalizados_por_tabla():
    """{tabla: cuántos campos personalizados tiene} (una consulta)."""
    from django.db.models import Count

    from .models import CampoPersonalizado
    return dict(CampoPersonalizado.objects.values_list('tabla').annotate(n=Count('pk')).order_by())


def tipos_sin_tabla():
    """Los tipos de objeto (ContentType) de las tablas que ya no existen (los deja una migración que borra una tabla,
    porque las notas apuntan a ellos): model_class() da None."""
    from django.contrib.contenttypes.models import ContentType
    return [t for t in ContentType.objects.all() if t.model_class() is None]


def _contexto(e):
    return (e.pgh_context.metadata if e.pgh_context else None) or {}


def _texto_id(modelo, pk, instalacion):
    """El ID como en la columna ID de las exportaciones (maquina-23@…)."""
    from importacion.reglas import texto_id
    return texto_id(SimpleNamespace(_meta=modelo._meta, pk=pk), instalacion)


def _instalacion():
    from .models import Ajustes
    return Ajustes.actuales().id_instalacion


class Filtros:
    """Los filtros del Registro (?autor=&tipo=&dias=): los mismos en la página y en sus descargas. Solo las tablas que
    la cuenta puede ver."""

    def __init__(self, request):
        self.usuario = request.user
        self.autor = request.GET.get('autor', '')
        self.tipo = request.GET.get('tipo', '')
        try:
            self.dias = max(1, min(3650, int(request.GET.get('dias') or 7)))
        except ValueError:
            self.dias = 7
        self.desde = timezone.now() - timedelta(days=self.dias)
        # las tablas de eventos de lo que puede ver (todas: el desplegable «Qué») y las del filtro
        self.todas = sorted((m for m in modelos_eventos() if request.user.has_perm(permiso(seguido(m), 'view'))),
                            key=lambda m: seguido(m)._meta.verbose_name_plural)
        self.modelos = [m for m in self.todas if not self.tipo or self.tipo == seguido(m)._meta.label_lower]
        self.usuarios = {u.pk: u for u in get_user_model().objects.all()}

    def de_eventos(self):
        filtro = {'pgh_created_at__gte': self.desde}
        if self.autor.startswith('u'):
            filtro['pgh_context__metadata__user'] = un_id(self.autor[1:]) or 0
        elif self.autor:
            filtro['pgh_context__metadata__usuario'] = self.autor
        return filtro

    def notas(self):
        """Las notas de lo que puede ver, con los mismos filtros: «Quién» es su autor (una cuenta, por su nombre). Sin
        filtro de tabla, la administración ve también las de las tablas que ya no existen."""
        from django.contrib.contenttypes.models import ContentType

        from .models import Nota
        tipos = ContentType.objects.get_for_models(*(seguido(m) for m in self.modelos)) if self.modelos else {}
        tipos = list(tipos.values())
        if not self.tipo and self.usuario.has_perm('nucleo.change_ajustes'):
            tipos += tipos_sin_tabla()
        notas = Nota.objects.filter(tipo_objeto__in=tipos, creado__gte=self.desde)
        if self.autor.startswith('u'):
            cuenta = self.usuarios.get(un_id(self.autor[1:]) or 0)
            notas = notas.filter(autor=cuenta.get_full_name() or cuenta.username) if cuenta else notas.none()
        elif self.autor:
            notas = notas.filter(autor=self.autor)
        return notas

    def contexto(self):
        """Lo de los filtros que necesita la plantilla."""
        return {
            'autor': self.autor, 'tipo': self.tipo, 'dias': self.dias, 'opciones_dias': OPCIONES_DIAS,
            'autores': [('Escáner', 'Escáner'), ('SNMP', 'SNMP')]
                       # lo que apunta el descubrimiento de los informes de cada sonda (sondas/aplica.py)
                       + [(s.autor, s.autor) for s in _sondas()]
                       + [(f'u{u.pk}', u.get_full_name() or u.username) for u in self.usuarios.values()],
            'tipos': [(seguido(m)._meta.label_lower, capfirst(seguido(m)._meta.verbose_name_plural))
                      for m in self.todas],
        }


def _sondas():
    from sondas.models import Sonda
    return Sonda.objects.only('nombre').order_by('nombre')


def importaciones_visibles(usuario, ids):
    """De esas importaciones, las que la cuenta puede abrir (las suyas; un superusuario, todas): una consulta."""
    ids = {i for i in ids if isinstance(i, int)}
    if not ids:
        return set()
    from importacion.permisos import puede_importar
    if not puede_importar(usuario):
        return set()
    from importacion.vistas import visibles
    return set(visibles(usuario).filter(pk__in=ids).values_list('pk', flat=True))


def url_importacion(pk):
    return reverse('importacion:revision', args=[pk])


def filas_de_la_pagina(f):
    """(filas, total, aviso) del Registro: las EN_PAGINA fotos más recientes de todas las tablas, con su nombre, sus
    enlaces (solo a lo que existe) y, en las bajas, sus notas huérfanas; total, las que se han leído (como mucho
    POR_TABLA de cada tabla); aviso, el de la descarga de los cambios si se cortará o puede cortarse (aviso_cambios)."""
    from django.contrib.contenttypes.models import ContentType

    from .models import Nota
    filtro = f.de_eventos()
    claves, minimo, maximo = [], 0, 0
    por_foto = datos_por_foto(personalizados_por_tabla()) if f.modelos else None
    for m in f.modelos:
        de_esta = list(m.objects.filter(**filtro).order_by('-pgh_created_at', '-pgh_id')
                       .values_list('pgh_created_at', 'pgh_id')[:POR_TABLA])
        claves.extend((cuando, pgh_id, m) for cuando, pgh_id in de_esta)
        # para el aviso de la descarga: si se ha llegado al tope de la tabla, cuántas hay (sin contarlas todas)
        n = (len(de_esta) if len(de_esta) < POR_TABLA
             else m.objects.filter(**filtro)[:descargas.TOPE_DESCARGAS + 1].count())
        minimo, maximo = minimo + n, maximo + n * por_foto(m)
    total = len(claves)
    claves.sort(key=itemgetter(0, 1), reverse=True)
    claves = claves[:EN_PAGINA]

    # las fotos enteras, solo de las que se enseñan (una consulta por tabla)
    por_tabla = defaultdict(list)
    for _, pgh_id, m in claves:
        por_tabla[m].append(pgh_id)
    fotos = {}
    for m, ids in por_tabla.items():
        fotos.update({(m, e.pgh_id): e for e in m.objects.filter(pgh_id__in=ids).select_related('pgh_context')})
    lista = [(fotos[(m, pgh_id)], m) for _, pgh_id, m in claves]
    nombres = nombres_de_fotos([(e, seguido(m)) for e, m in lista])

    # lo que sigue existiendo (una consulta por tabla): lo demás va sin enlace, también en sus altas y cambios
    existen = {}
    for m, ids in por_tabla.items():
        modelo = seguido(m)
        existen[modelo] = set(modelo._default_manager.filter(pk__in={fotos[(m, i)].pgh_obj_id for i in ids})
                              .values_list('pk', flat=True))
    contextos = [_contexto(e) for e, _ in lista]
    visibles = importaciones_visibles(f.usuario, {c.get('importacion') for c in contextos})

    filas, bajas = [], defaultdict(set)
    for (e, m), nombre, contexto in zip(lista, nombres, contextos):
        modelo = seguido(m)
        vive = e.pgh_obj_id in existen[modelo]
        importacion = contexto.get('importacion')
        filas.append({
            'cuando': e.pgh_created_at, 'accion': e.pgh_label, 'tipo': capfirst(modelo._meta.verbose_name),
            'nombre': nombre, 'objeto': modelo, 'id': e.pgh_obj_id,
            'quien': quien(contexto, f.usuarios), 'motivo': contexto.get('motivo', ''),
            'url': url_de(modelo, None, e.pgh_obj_id) if vive else None,
            'url_historial': url_de(modelo, 'historial', e.pgh_obj_id) if vive else None,
            'url_importacion': url_importacion(importacion) if importacion in visibles else None,
            'notas': [],
        })
        if e.pgh_label == 'delete' and not vive:
            bajas[modelo].add(e.pgh_obj_id)

    # junto a la baja de un objeto, las notas que se quedaron sin él (una consulta)
    if bajas:
        tipos = ContentType.objects.get_for_models(*bajas)
        huerfanas = defaultdict(list)
        for n in Nota.objects.filter(reduce(or_, (Q(tipo_objeto=tipos[m], id_objeto__in=ids)
                                                   for m, ids in bajas.items()))):
            huerfanas[(n.tipo_objeto_id, n.id_objeto)].append(n)
        for fila in filas:
            if fila['accion'] == 'delete' and fila['url'] is None:
                fila['notas'] = huerfanas.get((tipos[fila['objeto']].pk, fila['id']), [])
    return filas, total, aviso_cambios(minimo, maximo)


def _previa(m):
    """La foto anterior del mismo objeto (la que se compara con esta para saber qué cambió)."""
    return Subquery(m.objects.filter(pgh_obj=OuterRef('pgh_obj'))
                    .filter(Q(pgh_created_at__lt=OuterRef('pgh_created_at'))
                            | Q(pgh_created_at=OuterRef('pgh_created_at'), pgh_id__lt=OuterRef('pgh_id')))
                    .order_by('-pgh_created_at', '-pgh_id').values('pgh_id')[:1])


class Historial:
    """Las filas de la descarga del historial (COLUMNAS_HISTORIAL): una por dato cambiado (sin ninguno, como en una
    baja, una sola fila), con lo más reciente primero. Los datos, como en la pestaña Historial; vacío, una celda
    vacía; la hora, la local."""

    def __init__(self, usuarios=None):
        from .models import CampoPersonalizado
        self.usuarios = usuarios if usuarios is not None else {u.pk: u for u in get_user_model().objects.all()}
        self.nombres = Nombres()
        self.instalacion = _instalacion()
        self.personalizados = defaultdict(dict)
        for c in CampoPersonalizado.objects.all():
            self.personalizados[c.tabla][c.clave] = c

    def filas(self, modelos, filtro):
        """Las de esas tablas de eventos con ese filtro, todas juntas y de la más reciente a la más antigua."""
        de_cada_una = [self._de_la_tabla(m, filtro) for m in modelos]
        for _, filas in heapq.merge(*de_cada_una, key=itemgetter(0), reverse=True):
            yield from filas

    def _de_la_tabla(self, m, filtro):
        """((cuándo, id), filas) de cada foto de la tabla, de la más reciente a la más antigua, leídas por trozos."""
        base = (m.objects.filter(**filtro).select_related('pgh_context').annotate(id_previa=_previa(m))
                .order_by('-pgh_created_at', '-pgh_id'))
        corte = None
        while True:
            consulta = base if corte is None else base.filter(
                Q(pgh_created_at__lt=corte[0]) | Q(pgh_created_at=corte[0], pgh_id__lt=corte[1]))
            trozo = list(consulta[:TROZO])
            yield from self._del_trozo(m, trozo)
            if len(trozo) < TROZO:
                return
            corte = trozo[-1].pgh_created_at, trozo[-1].pgh_id

    def _del_trozo(self, m, trozo):
        if not trozo:
            return
        modelo, campos = seguido(m), campos_de(m)
        previas = {e.pgh_id: e for e in trozo}
        faltan = {e.id_previa for e in trozo if e.id_previa and e.id_previa not in previas}
        if faltan:
            previas.update({e.pgh_id: e for e in m.objects.filter(pgh_id__in=faltan)})
        carga_relacionados(campos, list(previas.values()), self.nombres)
        nombres = nombres_de_fotos([(e, modelo) for e in trozo], self.nombres)
        tabla, personalizados = capfirst(modelo._meta.verbose_name), self.personalizados.get(modelo._meta.label, {})
        for e, nombre in zip(trozo, nombres):
            contexto = _contexto(e)
            cambios = diferencias(modelo, campos, previas.get(e.id_previa), e, self.nombres, personalizados, vacio='')
            delante = [e.pgh_created_at, ACCIONES.get(e.pgh_label, (e.pgh_label,))[0], tabla,
                       _texto_id(modelo, e.pgh_obj_id, self.instalacion), nombre]
            detras = [quien(contexto, self.usuarios), contexto.get('motivo', ''), contexto.get('url', ''),
                      contexto.get('importacion')]
            filas = [delante + [dato, antes or '', despues] + detras for dato, antes, despues in cambios]
            yield (e.pgh_created_at, e.pgh_id), filas or [delante + ['', '', ''] + detras]


def filas_notas(notas):
    """Las filas de la descarga de notas (COLUMNAS_NOTAS), de la más reciente a la más antigua, leídas por trozos. El
    nombre, el de hoy; de lo que ya se borró (una nota que se quedó sin su objeto), el de su última
    foto y «(ya no existe)»."""
    nombres, instalacion = Nombres(), _instalacion()
    base = notas.select_related('tipo_objeto').order_by('-creado', '-pk')
    corte = None
    while True:
        consulta = base if corte is None else base.filter(Q(creado__lt=corte[0]) | Q(creado=corte[0], pk__lt=corte[1]))
        trozo = [(n, n.tipo_objeto.model_class()) for n in consulta[:TROZO]]
        por_tabla = defaultdict(set)
        for n, modelo in trozo:
            if modelo is not None:
                por_tabla[modelo].add(n.id_objeto)
        for modelo, ids in por_tabla.items():
            nombres.carga(modelo, ids)
        for n, modelo in trozo:
            if modelo is None:      # de una tabla que ya no existe en la aplicación: la tabla y el ID que tenía
                t = n.tipo_objeto
                yield [n.creado, n.autor or 'Sistema', n.get_tipo_display(), n.texto, f'{t.app_label}.{t.model}',
                       n.id_objeto, SIN_TABLA]
                continue
            nombre = nombres.texto(modelo, n.id_objeto) + ('' if nombres.existe(modelo, n.id_objeto) else YA_NO_EXISTE)
            yield [n.creado, n.autor or 'Sistema', n.get_tipo_display(), n.texto, capfirst(modelo._meta.verbose_name),
                   _texto_id(modelo, n.id_objeto, instalacion), nombre]
        if len(trozo) < TROZO:
            return
        corte = trozo[-1][0].creado, trozo[-1][0].pk
