import ipaddress

from django import forms, template
from django.utils.html import format_html

from .. import crear, iconos
from ..acceso import entra_con_ldap as _entra_con_ldap
from ..fabricantes import fabricante as _fabricante
from ..ficha import badge_estado, boton_copiar, es_web, html_mac
from ..ficha import hace as _hace

register = template.Library()


def _activa(opcion, url_activa, clave):
    return (opcion['url'] == url_activa) if url_activa else bool(opcion['clave'] and opcion['clave'] == clave)


@register.simple_tag
def marca_menu(menu, url_activa, clave):
    """Marca la opción del menú de la página actual (o el segmento en el que se está) y abre su sección.
    `dentro` = la página es la de uno de sus hijos: su lista se despliega aunque se plegara."""
    salida = []
    for seccion in menu or []:
        entradas, abierta = [], False
        for e in seccion['entradas']:
            hijos = [{**h, 'activo': _activa(h, url_activa, clave)} for h in e.get('hijos', ())]
            activo, dentro = _activa(e, url_activa, clave), any(h['activo'] for h in hijos)
            abierta = abierta or activo or dentro
            entradas.append({**e, 'activo': activo, 'hijos': hijos, 'dentro': dentro})
        salida.append({**seccion, 'entradas': entradas, 'abierta': abierta})
    return salida


@register.simple_tag
def icono(nombre, color=None, clase=''):
    """Un icono por su nombre (ti-... de Tabler, o logo-vmware / logo-proxmox)."""
    return iconos.html(nombre, color, clase=clase)


@register.simple_tag
def icono_de(obj, clase=''):
    """El icono propio de una máquina, periférico, clúster o rol ('' si el objeto no tiene)."""
    return iconos.de(obj, clase)


@register.simple_tag
def estado(obj):
    """Etiqueta de color con el estado de un objeto."""
    return badge_estado(obj) if obj is not None and hasattr(obj, 'get_estado_display') else ''


@register.simple_tag
def actividad(ip):
    """● / ◐ / ○ según cuándo respondió la IP por última vez."""
    from red.models import actividades
    simbolo, color, texto = actividades()[ip.actividad]
    return format_html('<span class="inv-actividad text-{}" title="{}">{}</span>', color, texto, simbolo)


@register.simple_tag
def ayuda_ips():
    """Lo que explica la ayuda de las IPs (red/inc/ayuda_ips.html): cada estado con su color y su explicación (los de
    la barra de ocupación, en su orden) y cada actividad con su símbolo, con los días de Ajustes."""
    from escaner.parametros import Plazos
    from red import ocupacion
    from red.models import actividades
    from red.vistas import explicacion
    plazos = Plazos()
    otros = {'libre': 'Sin registrar en el inventario. Las de un rango DHCP dinámico o reservado no se proponen como '
                      'libres.'}
    estados = [{'clave': e, 'color': ocupacion.COLORES[e][0], 'texto': ocupacion.COLORES[e][1],
                'explicacion': explicacion(e, plazos) or otros.get(e, '')} for e in ocupacion.ORDEN]
    return {'estados': estados, 'actividades': [{'simbolo': s, 'color': c, 'texto': t}
                                                for s, c, t in actividades(plazos).values()]}


@register.filter
def entra_con_ldap(cuenta):
    """{{ user|entra_con_ldap }}: si la cuenta entra con la contraseña del dominio, que no se cambia aquí
    (nucleo.acceso.entra_con_ldap)."""
    return _entra_con_ldap(cuenta)


@register.filter
def hace(momento):
    return _hace(momento)


@register.filter
def solo_ip(valor):
    """10.20.0.5/23 -> 10.20.0.5"""
    if isinstance(valor, (ipaddress.IPv4Interface, ipaddress.IPv6Interface)):
        return str(valor.ip)
    return valor


@register.filter
def mac(valor):
    return str(valor).upper() if valor else ''


@register.filter
def fabricante(valor):
    """El fabricante de una MAC (nucleo/fabricantes.py): «Cisco Systems, Inc», «MAC aleatoria o local» o ''."""
    return _fabricante(valor)


@register.simple_tag
def mac_fabricante(valor, copiar=True):
    """Una MAC en mayúsculas, con su botón de copiar y su fabricante debajo, en gris."""
    return html_mac(valor, copiar=copiar)


@register.simple_tag
def copiar(valor):
    """El botón de copiar `valor` (sale al pasar el ratón o con el teclado; inventario.js)."""
    return boton_copiar(valor)


register.filter('es_web', es_web)


@register.filter
def alerta(etiquetas):
    """Clase de alerta de Tabler para un mensaje de Django."""
    for clase in ('danger', 'warning', 'success', 'info'):
        if clase in (etiquetas or ''):
            return clase
    return 'info'


@register.filter
def campo(campo_formulario):
    """Pinta un campo de formulario con las clases de Tabler (y en rojo si tiene errores). Un desplegable que enseña lo
    suyo con el texto corto (el «Dentro de» de una ubicación, sin la sede delante) lo dice (data-inv-corto): lo creado
    al vuelo se añade con ese (nucleo/crear.py con_texto_corto)."""
    widget = campo_formulario.field.widget
    if isinstance(widget, forms.CheckboxInput):
        clase = 'form-check-input'
    elif isinstance(widget, (forms.Select, forms.SelectMultiple)) and not isinstance(widget, forms.RadioSelect):
        clase = 'form-select'
    else:
        clase = 'form-control'
    if campo_formulario.errors:
        clase += ' is-invalid'
    attrs = {'class': f'{widget.attrs.get("class", "")} {clase}'.strip()}
    if crear.con_texto_corto(campo_formulario):
        attrs['data-inv-corto'] = True
    return campo_formulario.as_widget(attrs=attrs)


@register.filter
def es_casilla(campo_formulario):
    return isinstance(campo_formulario.field.widget, forms.CheckboxInput)


@register.simple_tag(takes_context=True)
def boton_crear(context, campo_formulario):
    """El botón «+» de crear al vuelo de un campo (nucleo/crear.py) para quien ve la página; dentro de la ventana,
    ninguno (una cosa cada vez)."""
    peticion = context.get('request')
    if context.get('ventana') or peticion is None:
        return ''
    return crear.boton(campo_formulario, peticion.user)


@register.simple_tag
def barra_de_filtros(filtro, fijo=None):
    """Los campos de los filtros de una lista (nucleo/inc/lista_tarjeta.html), para su barra de una línea: «Buscar»
    (q), los ocultos (los que van como chips) y el resto, que va en el panel plegable «Búsqueda avanzada»; `activos` =
    cuántos de ese panel están puestos (el panel se abre solo si hay alguno y el botón dice cuántos). `fijo` = el que
    fija la pestaña de una ficha (nucleo.vistas.PestanaLista): no se pinta."""
    salida = {'q': None, 'ocultos': [], 'otros': [], 'activos': 0}
    for c in filtro.form:
        if c.name == fijo:
            continue
        if c.name == 'q':
            salida['q'] = c
        elif c.is_hidden:
            salida['ocultos'].append(c)
        else:
            salida['otros'].append(c)
            # con errores también cuenta: si no, el campo en rojo quedaría escondido en el panel plegado
            valor = c.value()
            if c.errors or (valor not in (None, '') and (not isinstance(valor, (list, tuple)) or any(valor))):
                salida['activos'] += 1
    return salida
