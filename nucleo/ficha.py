"""Piezas comunes de las fichas: los datos del objeto, sus pestañas y lo que tiene relacionado."""
import ipaddress
from collections import defaultdict

import pghistory.models
from django.db import models
from django.urls import NoReverseMatch, reverse
from django.utils import timezone
from django.utils.html import format_html, format_html_join
from django.utils.text import capfirst

from .campos import VariasOpcionesField
from .formato import importe, importes

NO_MOSTRAR = {'id', 'creado', 'modificado', 'comentarios', 'campos_extra'}
# los datos que se copian a menudo para pegarlos en otro sitio (una consola, un ticket, el DHCP): en la ficha llevan
# el botón de copiar (además de las IPs, las redes y las MACs, por su tipo de campo)
COPIABLES = {'nombre_dns', 'num_serie', 'num_inventario', 'huella', 'login', 'usuario_admin', 'hostname', 'fqdn',
             'nombre_host', 'imei', 'imei_2', 'iccid', 'entrada_gestor'}

# Lo que otras apps ponen en la ficha de una tabla que no es suya, sin tocar su modelo ni su plantilla:
# 'app.Modelo' -> [función(obj)]. Las registra cada app en su ready() (los préstamos, en la máquina, el periférico y
# la persona). Cada función devuelve None si en esa ficha no pone nada. Lo que enseña de otra tabla solo lo ve quien
# puede ver esa tabla: la función lleva su permiso en `funcion.permiso` ('prestamos.view_lineamovil') y, sin él, la
# ficha no la pone (como las pestañas de pestanas_extra() con PERMISO_DE_PESTANA en el modelo).
# - PESTANAS_DE_FUERA: (clave, texto, url, n), detrás de las de pestanas_extra() y delante de Historial.
# - CAMPOS_DE_FUERA: (detrás de qué campo, {'campo', 'etiqueta', 'valor', 'vacio'}); si la ficha no tiene ese campo,
#   al final de los datos, delante de los campos personalizados.
PESTANAS_DE_FUERA = defaultdict(list)
CAMPOS_DE_FUERA = defaultdict(list)


def _de_fuera(registro, obj, usuario=None):
    """Lo que ponen las funciones de otras apps registradas para la tabla del objeto, sin las que no ponen nada ni, con
    `usuario`, las de una tabla que no puede ver (su `permiso`)."""
    salida = []
    for funcion in registro.get(obj._meta.concrete_model._meta.label, ()):
        if usuario is not None and getattr(funcion, 'permiso', None) and not usuario.has_perm(funcion.permiso):
            continue
        puesto = funcion(obj)
        if puesto is not None:
            salida.append(puesto)
    return salida


def permiso(modelo, accion):
    return f'{modelo._meta.app_label}.{accion}_{modelo._meta.model_name}'


def es_web(valor):
    """Se puede enlazar: empieza por http:// o https://, en mayúsculas o minúsculas. Lo demás (javascript:, data:...)
    se enseña como texto: un enlace así ejecutaría código en la sesión de quien lo pinche. La misma regla en las
    fichas, las listas y las plantillas (el filtro es_web), para que un mismo campo no salga de tres maneras."""
    return isinstance(valor, str) and valor.lower().startswith(('http://', 'https://'))


def url_de(modelo, vista, *args):
    """URL de una vista de un modelo ('lista', 'nuevo', 'editar'...), o None si no la tiene."""
    nombre = f'{modelo._meta.app_label}:{modelo._meta.model_name}' + (f'_{vista}' if vista else '')
    try:
        return reverse(nombre, args=args)
    except NoReverseMatch:
        return None


def hace(momento, ahora=None):
    """'hace 3 min', 'hoy 10:36', 'ayer 23:10', '07/10/2026 (hace 5 días)'. Los días son de calendario: a la
    01:00, algo de las 22:00 es de ayer (no de hoy, aunque solo hayan pasado 3 horas)."""
    if not momento:
        return ''
    ahora = ahora or timezone.now()
    delta = ahora - momento
    local = timezone.localtime(momento)
    if delta.total_seconds() < 3600:
        return f'hace {max(0, int(delta.total_seconds() // 60))} min'
    dias = (timezone.localtime(ahora).date() - local.date()).days
    if dias <= 0:
        return f'hoy {local:%H:%M}'
    if dias == 1:
        return f'ayer {local:%H:%M}'
    return f'{local:%d/%m/%Y} (hace {dias} días)'


def boton_copiar(valor):
    """El botón discreto que copia `valor` al portapapeles (inventario.js, data-inv-copiar): sale al pasar el ratón o
    con el teclado, junto a lo que se copia. Sin código en la página (la Content-Security-Policy no lo deja): el valor
    va escapado en el atributo. '' si no hay nada que copiar."""
    if valor is None or str(valor).strip() == '':
        return ''
    return format_html('<button type="button" class="inv-copiar" data-inv-copiar="{}" title="Copiar" '
                       'aria-label="Copiar"><i class="ti ti-copy" aria-hidden="true"></i></button>', str(valor).strip())


def con_copiar(valor):
    """El valor como texto (se puede seleccionar) con su botón de copiar."""
    return format_html('<span class="inv-copiable">{}{}</span>', valor, boton_copiar(valor))


def mac_bonita(valor):
    """'aabb.ccdd.eeff', 'aa-bb-...' -> 'AA:BB:CC:DD:EE:FF' (lo que no parece una MAC, tal cual en mayúsculas)."""
    from .fabricantes import limpia
    m = limpia(valor)
    return ':'.join(m[i:i + 2] for i in range(0, 12, 2)) if m else str(valor or '').upper()


def html_mac(valor, copiar=True, fabricante=True):
    """Una MAC en mayúsculas, con su botón de copiar y, debajo y en gris, su fabricante (nucleo/fabricantes.py) o
    «MAC aleatoria o local». '' si no hay MAC."""
    if not valor:
        return ''
    from .fabricantes import fabricante as de_la_mac
    texto = mac_bonita(valor)
    nombre = de_la_mac(valor) if fabricante else ''
    return format_html('<span class="inv-copiable"><span class="font-monospace">{}</span>{}</span>{}', texto,
                       boton_copiar(texto) if copiar else '',
                       format_html('<span class="inv-fabricante">{}</span>', nombre) if nombre else '')


def badge_estado(obj):
    return format_html('<span class="badge bg-{}-lt">{}</span>', obj.color_estado(), obj.get_estado_display())


def valor_html(obj, campo):
    """Valor de un campo listo para la ficha, o None si está vacío (las casillas en "no" cuentan como vacías)."""
    valor = getattr(obj, campo.name)
    if isinstance(campo, models.BooleanField):
        return 'Sí' if valor else None
    if valor is None or valor == '' or valor == []:
        return None
    propio = getattr(obj, f'html_{campo.name}', None)      # el modelo sabe pintarlo (el logo del sistema operativo)
    if propio:
        return propio()
    if campo.name in importes(type(obj)):                   # con la moneda y el separador de Ajustes
        return importe(valor)
    if campo.name == 'estado' and hasattr(obj, 'get_estado_display'):
        return badge_estado(obj)
    if isinstance(campo, VariasOpcionesField):
        return campo.texto(valor)
    if campo.choices:
        return getattr(obj, f'get_{campo.name}_display')()
    if isinstance(campo, (models.ForeignKey, models.OneToOneField)):
        url = valor.get_absolute_url() if hasattr(valor, 'get_absolute_url') else None
        enlace = format_html('<a href="{}">{}</a>', url, valor) if url else str(valor)
        if getattr(valor, 'COPIABLE', False):      # la IP principal de una máquina, la máquina de una IP...
            return format_html('<span class="inv-copiable">{}{}</span>', enlace, boton_copiar(valor))
        return enlace
    if isinstance(campo, models.DateTimeField):
        return format_html('{} <span class="text-secondary">· {}</span>',
                           f'{timezone.localtime(valor):%d/%m/%Y %H:%M}', hace(valor))
    if isinstance(campo, models.DateField):
        return f'{valor:%d/%m/%Y}'
    if campo.get_internal_type() == 'MacField':
        return html_mac(valor)
    if isinstance(valor, list):
        return ', '.join(str(v) for v in valor)
    if isinstance(valor, (ipaddress.IPv4Interface, ipaddress.IPv6Interface, ipaddress.IPv4Network, ipaddress.IPv6Network)):
        # se copia sin la máscara si es una dirección (10.20.0.5/23 -> 10.20.0.5): es lo que se pega en otro sitio
        copia = valor.ip if isinstance(valor, (ipaddress.IPv4Interface, ipaddress.IPv6Interface)) else valor
        return format_html('<span class="inv-copiable">{}{}</span>', valor, boton_copiar(copia))
    if es_web(valor):
        return format_html('<a href="{}" target="_blank" rel="noopener">{}</a>', valor, valor)
    if campo.name in COPIABLES:
        return con_copiar(valor)
    return str(valor)


def varios_html(obj, campo):
    """Valor de un campo de varios (etiquetas, grupos, dependencias...): etiquetas de color o enlaces."""
    objetos = list(getattr(obj, campo.name).all())
    if not objetos:
        return None
    if campo.related_model._meta.model_name == 'etiqueta':
        return format_html_join(' ', '<a href="{}" class="badge inv-etiqueta" style="--c:#{}">{}</a>',
                                ((o.get_absolute_url(), o.color, o) for o in objetos))
    return format_html_join(', ', '<a href="{}">{}</a>', ((o.get_absolute_url(), o) for o in objetos))


def campos_ficha(obj, usuario=None):
    """Las filas de Datos: sus campos, los que ponen otras apps (con `usuario`, solo los de las tablas que puede ver)
    y los personalizados."""
    from .ajustes import usa_vrf
    filas = []
    sin_vrf = not usa_vrf()
    for campo in obj._meta.concrete_fields:
        if campo.name in NO_MOSTRAR or campo.name in obj.NO_FICHA or (sin_vrf and campo.name == 'vrf'):
            continue
        valor = valor_html(obj, campo)
        filas.append({'campo': campo.name, 'etiqueta': capfirst(campo.verbose_name), 'valor': valor,
                      'vacio': valor is None})
    for campo in obj._meta.many_to_many:
        if campo.name in obj.NO_FICHA:
            continue
        valor = varios_html(obj, campo)
        filas.append({'campo': campo.name, 'etiqueta': capfirst(campo.verbose_name), 'valor': valor,
                      'vacio': valor is None})
    # las de otras apps, cada una detrás de su campo (y de las que ya se pusieron detrás de él) o, si no, al final
    detras = {}
    for campo, fila in _de_fuera(CAMPOS_DE_FUERA, obj, usuario):
        sitio = next((i + 1 for i, f in enumerate(filas) if f.get('campo') == campo), None)
        sitio = len(filas) if sitio is None else sitio + detras.get(campo, 0)
        detras[campo] = detras.get(campo, 0) + 1
        filas.insert(sitio, fila)
    filas.extend(campos_personalizados(obj))
    return filas


def campos_personalizados(obj):
    """Las filas de sus campos personalizados (los de su tabla y los de su categoría o tipo)."""
    from .models import CampoPersonalizado
    from .peticion import campos_de
    if not hasattr(obj, 'campos_extra') or isinstance(obj, CampoPersonalizado):
        return []
    categoria = getattr(obj, 'categoria_id', None) if obj._meta.label == 'maquinas.Maquina' else None
    tipo = getattr(obj, 'tipo_id', None) if obj._meta.label == 'perifericos.Periferico' else None
    valores = obj.campos_extra or {}
    filas = []
    for c in campos_de(obj.__class__, categoria, tipo):
        valor = c.visible(valores.get(c.clave))
        filas.append({'etiqueta': c.nombre, 'valor': valor, 'vacio': valor is None})
    return filas


def relacionados(obj, usuario):
    """Lo que apunta a este objeto (máquinas de un rol, IPs de un VRF...) con su número y enlace a la lista filtrada."""
    salida = []
    for rel in obj._meta.related_objects:
        modelo = rel.related_model
        if not (rel.one_to_many or rel.many_to_many) or issubclass(modelo, pghistory.models.Event):
            continue
        if not usuario.has_perm(permiso(modelo, 'view')):
            continue
        n = modelo.objects.filter(**{rel.field.name: obj}).count()
        url = url_de(modelo, 'lista')
        texto = capfirst(modelo._meta.verbose_name_plural)
        como = getattr(modelo, 'RELACIONADO_COMO', {}).get(rel.field.name)
        if como:
            texto += f' ({como})'
        elif modelo is type(obj) or sum(1 for r in obj._meta.related_objects if r.related_model is modelo) > 1:
            texto += f' ({rel.field.verbose_name})'
        # una lista que por defecto oculta parte de sus filas (las personas que ya no están) se abre con todas, las
        # que se cuentan aquí
        completa = f'&{modelo.LISTA_COMPLETA}' if getattr(modelo, 'LISTA_COMPLETA', '') else ''
        salida.append({'texto': texto, 'n': n, 'url': f'{url}?{rel.field.name}={obj.pk}{completa}' if url else None,
                       'icono': getattr(modelo, 'ICONO', 'ti-point')})
    return salida


def pestanas(obj, activa, usuario=None):
    """Las pestañas de la ficha. Con `usuario`, sin las de una tabla que no puede ver: las de pestanas_extra() con su
    permiso en PERMISO_DE_PESTANA del modelo ({clave: permiso}) y las de otras apps con el suyo (_de_fuera): ni su
    número dice cuántas filas tiene de esa tabla."""
    lista = [{'clave': 'general', 'texto': 'General', 'url': obj.get_absolute_url(), 'n': None}]
    permisos = getattr(obj, 'PERMISO_DE_PESTANA', {})
    for clave, texto, url, n in [*obj.pestanas_extra(), *_de_fuera(PESTANAS_DE_FUERA, obj, usuario)]:
        if usuario is not None and clave in permisos and not usuario.has_perm(permisos[clave]):
            continue
        lista.append({'clave': clave, 'texto': texto, 'url': url, 'n': n})
    lista.append({'clave': 'historial', 'texto': 'Historial', 'url': url_de(type(obj), 'historial', obj.pk), 'n': None})
    for p in lista:
        p['activa'] = p['clave'] == activa
    return lista
