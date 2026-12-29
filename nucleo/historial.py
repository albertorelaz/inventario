"""
Historial de cambios con triggers de PostgreSQL (django-pghistory).

Cada alta, cambio o baja de un modelo marcado con @seguir() deja una foto de la fila en su tabla de eventos.
Lo hace la propia base de datos, así que queda apuntado aunque el cambio venga del escáner, de un script o de
psql. Quién y por qué se guarda en el "contexto": la web pone el usuario y la página; los procesos ponen
pghistory.context(usuario='Escáner', motivo='...').
"""
from collections import defaultdict

import pghistory
import pghistory.models
from django.apps import apps
from django.contrib.auth import get_user_model
from django.db import models
from django.utils import timezone
from django.utils.text import capfirst

from .campos import VariasOpcionesField

NO_SEGUIR = ('creado', 'modificado')
ACCIONES = {'insert': ('Alta', 'green'), 'update': ('Cambio', 'azure'), 'delete': ('Baja', 'red')}


def seguir(*excluir):
    """Decorador de modelo: foto de la fila en cada alta, cambio y baja. `excluir` = campos que no cuentan
    como cambio (por ejemplo la última respuesta de una IP, que el escáner toca cada 5 minutos)."""
    def decorador(modelo):
        return pghistory.track(
            pghistory.InsertEvent(),
            pghistory.UpdateEvent(),
            pghistory.DeleteEvent(),
            exclude=[*NO_SEGUIR, *excluir],
        )(modelo)
    return decorador


def seguido(evento):
    """El modelo del que guarda fotos una tabla de eventos."""
    return getattr(evento, 'pgh_tracked_model', None) or evento._meta.get_field('pgh_obj').related_model


def modelos_eventos():
    """Todas las tablas de eventos (una por cada modelo con @seguir)."""
    return [m for m in apps.get_models() if issubclass(m, pghistory.models.Event) and not m._meta.proxy
            and any(f.name == 'pgh_obj' for f in m._meta.get_fields())]


def modelo_eventos(modelo):
    """La tabla de eventos de un modelo seguido (por defecto se llama <Modelo>Event), o None."""
    for m in apps.get_models():
        if issubclass(m, pghistory.models.Event) and getattr(m, 'pgh_tracked_model', None) is modelo:
            return m
    try:
        m = apps.get_model(modelo._meta.app_label, f'{modelo.__name__}Event')
    except LookupError:
        return None
    return m if issubclass(m, pghistory.models.Event) else None


# los campos que dan nombre a un objeto en una foto (el primero que tenga; «nombre» antes que «direccion»: la de una
# sede es la postal). Lo que no tiene ninguno (un despliegue, una asignación de licencia...) se llama como en su ficha
CAMPOS_NOMBRE = ('nombre', 'direccion', 'red', 'login', 'producto', 'nombre_comun', 'inicio',
                 'numero')


def campos_nombre(evento):
    """Los de CAMPOS_NOMBRE que tiene una tabla de eventos (o los de CAMPOS_NOMBRE_HISTORIAL de su modelo: () si se
    llama como en su ficha aunque tenga uno de esos campos, como el producto de un puerto abierto)."""
    lista = getattr(seguido(evento), 'CAMPOS_NOMBRE_HISTORIAL', CAMPOS_NOMBRE)
    return [c for c in lista if any(f.name == c for f in evento._meta.concrete_fields)]


def _nombre_por_campos(e, campos):
    for campo in campos:
        valor = getattr(e, campo, None)
        if valor:
            if e._meta.get_field(campo).get_internal_type() == 'MacField':
                return str(valor).upper()       # como en la ficha, la lista y el historial
            return str(getattr(valor, 'ip', valor))
    return None


class _Apunte:
    """Primera pasada de un nombre compuesto («Intranet en srv-web01»): lo que su __str__ lee de otra tabla no se busca,
    se apunta, para buscarlo luego de una vez con lo de las demás fotos (una consulta por tabla, no por fila)."""

    def __init__(self, apuntes, modelo, pk):
        self._apunte = (apuntes, modelo, pk)

    def _apunta(self):
        apuntes, modelo, pk = self._apunte
        apuntes.setdefault(modelo, set()).add(pk)
        return ''

    def __str__(self):
        return self._apunta()

    def __format__(self, formato):
        return self._apunta()

    def __getattr__(self, nombre):
        if nombre.startswith('__'):
            raise AttributeError(nombre)
        return self._apunta()


class _YaNoExiste(str):
    """En la segunda pasada, lo que ya se borró: su nombre (el de su última foto), aunque __str__ le pida otro dato."""

    def __getattr__(self, nombre):
        if nombre.startswith('__'):
            raise AttributeError(nombre)
        return str(self)


class Nombres:
    """
    Los nombres de los objetos a los que apuntan las fotos, buscados de una vez por tabla (carga): los de hoy, como en
    su ficha; de lo que ya se borró, el de su última foto; y si tampoco la hay, «#id».
    """

    def __init__(self):
        self.objetos = {}       # (modelo, pk) -> el objeto de hoy
        self.textos = {}        # (modelo, pk) -> su nombre

    def carga(self, modelo, pks):
        faltan = {pk for pk in pks if pk is not None and (modelo, pk) not in self.textos}
        if not faltan:
            return
        for o in modelo._base_manager.select_related(*getattr(modelo, 'RELACIONADOS', ())).filter(pk__in=faltan):
            self.objetos[(modelo, o.pk)] = o
            self.textos[(modelo, o.pk)] = str(o)
        borrados = {pk for pk in faltan if (modelo, pk) not in self.textos}
        for pk in borrados:
            self.textos[(modelo, pk)] = f'#{pk}'        # mientras tanto (y si no hay foto)
        evento = modelo_eventos(modelo) if borrados else None
        if evento is not None:
            ultimas = list(evento.objects.filter(pgh_obj_id__in=borrados)
                           .order_by('pgh_obj_id', '-pgh_created_at', '-pgh_id').distinct('pgh_obj_id'))
            for e, nombre in zip(ultimas, nombres_de_fotos([(e, modelo) for e in ultimas], self)):
                self.textos[(modelo, e.pgh_obj_id)] = nombre

    def texto(self, modelo, pk):
        if (modelo, pk) not in self.textos:
            self.carga(modelo, [pk])
        return self.textos[(modelo, pk)]

    def existe(self, modelo, pk):
        return (modelo, pk) in self.objetos


def _relaciones(modelo):
    return [f for f in modelo._meta.concrete_fields if f.is_relation and (f.many_to_one or f.one_to_one)]


def _como_era(e, modelo):
    """El objeto como estaba en la foto, sin guardarlo ni leer nada (solo sus campos; lo de otras tablas, aparte)."""
    propios = {f.attname for f in modelo._meta.concrete_fields}
    valores = {f.attname: getattr(e, f.attname) for f in e._meta.concrete_fields
               if f.attname in propios and not f.name.startswith('pgh_')}
    valores[modelo._meta.pk.attname] = e.pgh_obj_id
    return modelo(**valores)


def nombres_de_fotos(fotos, nombres=None):
    """
    Cómo se llamaba el objeto de cada foto [(evento, modelo seguido)]: por su campo de nombre (CAMPOS_NOMBRE) o, si no
    tiene, como en su ficha (su __str__ con lo que había en la foto: «Intranet en srv-web01», «Suite → PC-0001»). Lo
    de otras tablas se busca de una vez para todas las fotos (Nombres). Si no sale nada, «#id».
    """
    nombres = nombres if nombres is not None else Nombres()
    salida, compuestos, apuntes = [], [], {}
    for n, (e, modelo) in enumerate(fotos):
        campos = campos_nombre(type(e))
        salida.append(_nombre_por_campos(e, campos) if campos else None)
        # con su campo de nombre vacío (los Ajustes sin el de la organización), también como en su ficha
        if salida[-1] is not None or modelo.__str__ is models.Model.__str__:
            continue
        try:
            obj = _como_era(e, modelo)
            for f in _relaciones(modelo):
                pk = getattr(obj, f.attname)
                if pk is not None:
                    f.set_cached_value(obj, _Apunte(apuntes, f.related_model, pk))
            str(obj)
        except Exception:
            continue
        compuestos.append((n, modelo, obj))
    for modelo, pks in apuntes.items():
        nombres.carga(modelo, pks)
    for n, modelo, obj in compuestos:
        try:
            for f in _relaciones(modelo):
                pk = getattr(obj, f.attname)
                if pk is not None:
                    f.set_cached_value(obj, nombres.objetos.get((f.related_model, pk))
                                       or _YaNoExiste(nombres.texto(f.related_model, pk)))
            salida[n] = str(obj)
        except Exception:
            pass
    return [texto or f'#{e.pgh_obj_id}' for texto, (e, _) in zip(salida, fotos)]


def campos_de(evento):
    """Los campos de una tabla de eventos que son datos del objeto (sin los de pghistory ni el id)."""
    return [f for f in evento._meta.concrete_fields if not f.name.startswith('pgh_') and f.name != 'id']


def carga_relacionados(campos, fotos, nombres):
    """Busca de una vez (una consulta por tabla) los nombres de lo que apuntan esas fotos."""
    ids = defaultdict(set)
    for f in campos:
        if f.is_relation:
            for e in fotos:
                valor = getattr(e, f.attname)
                if valor is not None:
                    ids[f.related_model].add(valor)
    for modelo, pks in ids.items():
        nombres.carga(modelo, pks)


def _formatea(campo, valor, nombres, vacio='—'):
    if valor is None or valor == '' or valor == [] or valor == {}:
        return vacio
    if campo.is_relation:
        return nombres.texto(campo.related_model, valor)
    if campo.choices:
        return str(dict(campo.flatchoices).get(valor, valor))
    if isinstance(campo, models.BooleanField):
        return 'Sí' if valor else 'No'
    if isinstance(campo, models.DateTimeField):
        return f'{timezone.localtime(valor):%d/%m/%Y %H:%M}'
    if isinstance(campo, models.DateField) and hasattr(valor, 'strftime'):
        return f'{valor:%d/%m/%Y}'      # como en la ficha, no 2024-05-29
    if isinstance(campo, VariasOpcionesField):
        return campo.texto(valor)       # «Distribuidor, Soporte», como en la ficha
    if isinstance(valor, list):
        return ', '.join(str(v) for v in valor)
    if campo.get_internal_type() == 'MacField':
        return str(valor).upper()
    return str(valor)


def _cambios_extra(antes, despues, personalizados, alta=False, vacio='—'):
    """Los campos personalizados, uno a uno como los demás: con su nombre, su valor como en la ficha (29/05/2024,
    Sí) y solo los que cambian. Con el JSON entero salían la clave, True y 2024-05-29, y todos cada vez."""
    def ver(c, v):
        if v in (None, ''):
            return vacio
        return c.visible(v) if c else str(v)        # un campo que ya se borró: su valor tal cual

    antes, despues = antes or {}, despues or {}
    posicion = {clave: n for n, clave in enumerate(personalizados)}     # en el orden de la ficha
    salida = []
    for clave in sorted({*antes, *despues}, key=lambda k: (posicion.get(k, len(posicion)), k)):
        a, d = antes.get(clave), despues.get(clave)
        if a == d or (alta and d in (None, '')):
            continue
        c = personalizados.get(clave)
        salida.append((c.nombre if c else clave, None if alta else ver(c, a), ver(c, d)))
    return salida


def diferencias(modelo, campos, previo, e, nombres, personalizados, vacio='—'):
    """
    [(dato, antes, después)] de una foto de `modelo` comparada con la anterior del mismo objeto: los datos que
    cambiaron, con su valor como en la ficha. Sin anterior (el alta), los que no están vacíos, con antes None. En la
    baja, ninguno. `vacio`: lo que se escribe por un valor vacío ('—' en la página, '' en los ficheros).
    """
    if e.pgh_label == 'delete':
        return []
    cambios = []
    for f in campos:
        try:
            etiqueta = capfirst(modelo._meta.get_field(f.name).verbose_name)
        except Exception:
            etiqueta = f.name
        despues = getattr(e, f.attname)
        if f.name == 'campos_extra':
            cambios.extend(_cambios_extra(previo and previo.campos_extra, despues, personalizados,
                                          alta=previo is None, vacio=vacio))
            continue
        if previo is None:
            if despues not in (None, '', [], {}):
                cambios.append((etiqueta, None, _formatea(f, despues, nombres, vacio)))
        else:
            antes = getattr(previo, f.attname)
            if antes != despues:
                cambios.append((etiqueta, _formatea(f, antes, nombres, vacio), _formatea(f, despues, nombres, vacio)))
    return cambios


def personalizados_de(modelo, campos, fotos):
    """Los campos personalizados de su tabla, por su clave (en campos_extra van por la clave, no por el nombre)."""
    if any(f.name == 'campos_extra' for f in campos) and any(e.campos_extra for e in fotos):
        from .models import CampoPersonalizado
        return {c.clave: c for c in CampoPersonalizado.objects.filter(tabla=modelo._meta.label)}
    return {}


def quien(contexto, usuarios):
    """Quién hizo el cambio: la cuenta de la web (su nombre), el proceso («Escáner») o «Sistema» si no se sabe."""
    usuario = usuarios.get(contexto.get('user'))
    return contexto.get('usuario') or (usuario.get_full_name() or usuario.username if usuario else None) or 'Sistema'


def eventos(obj, limite=500):
    """Lista de cambios de un objeto, del más reciente al más antiguo, con lo que cambió en cada uno: los `limite` más
    recientes (None: todos)."""
    evento = modelo_eventos(type(obj))
    if evento is None:
        return []
    campos = campos_de(evento)
    # los más recientes y la foto de antes del primero de ellos, para saber qué cambió en él
    consulta = evento.objects.filter(pgh_obj_id=obj.pk).select_related('pgh_context').order_by('-pgh_created_at',
                                                                                                '-pgh_id')
    filas = list(consulta if limite is None else consulta[:limite + 1])[::-1]
    previo = filas.pop(0) if limite is not None and len(filas) > limite else None

    nombres = Nombres()
    carga_relacionados(campos, filas + [previo] * (previo is not None), nombres)
    personalizados = personalizados_de(type(obj), campos, filas + [previo] * (previo is not None))

    contextos = [(e.pgh_context.metadata if e.pgh_context else None) or {} for e in filas]
    usuarios = {u.pk: u for u in get_user_model().objects.filter(pk__in={c.get('user') for c in contextos if c.get('user')})}

    salida = []
    for e, contexto in zip(filas, contextos):
        texto, color = ACCIONES.get(e.pgh_label, (e.pgh_label, 'secondary'))
        salida.append({
            'cuando': e.pgh_created_at, 'quien': quien(contexto, usuarios), 'accion': texto, 'color': color,
            'cambios': diferencias(type(obj), campos, previo, e, nombres, personalizados),
            'motivo': contexto.get('motivo', ''), 'pagina': contexto.get('url', ''),
            'importacion': contexto.get('importacion'),
        })
        previo = e
    salida.reverse()
    return salida
