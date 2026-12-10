"""
Crear al vuelo: junto a cada desplegable de un formulario, el botón «+» que abre en una ventana el alta de lo que se
elige en él, sin salir de la página, y al guardar lo deja elegido (base.html, nucleo/ventana.html, inventario.js).

Es el alta de siempre (nucleo/vistas.py Nuevo): la misma vista, el mismo formulario, los mismos permisos y el mismo
historial. Con ?ventana=1 y por htmx responde solo con el formulario, con sus campos con el prefijo «ventana-» (para
no confundirse con los de la página), y al guardar, sin página: 204 y lo creado en la cabecera HX-Trigger (creado).
Lo que diría la página al guardar («Se ha guardado...» y los avisos) va ahí, no en los mensajes de la página siguiente.

El botón (boton) solo sale en los desplegables de algo que tiene alta y que quien mira puede crear; la vista lo vuelve
a comprobar (403). Cada formulario dice qué desplegables no lo llevan (SIN_CREAR) y qué toma el alta de otros campos
(CREAR_CON) o lleva siempre (CREAR_FIJO): nucleo/formularios.py FormularioBase. Dentro de la ventana no hay botones:
una cosa cada vez.
"""
import json
from urllib.parse import urlencode

from django import forms
from django.http import HttpResponse
from django.utils.html import format_html

from .ficha import permiso, url_de
from .formularios import FormularioBase

# cómo se llama en el botón y en la ventana, si no es por el nombre de su tabla: «Crear IP», el corto, como en el menú
NOMBRE = {'red.direccionip': 'IP'}


def nombre(modelo):
    """El nombre de lo que se crea: «ubicación», «persona», «IP»."""
    return NOMBRE.get(modelo._meta.label_lower, str(modelo._meta.verbose_name))


def boton(campo, usuario):
    """El botón «+» de un campo de un formulario (un BoundField), o '' si no lleva: solo en un desplegable (de uno o
    de varios) de una tabla con alta que `usuario` puede crear, en un FormularioBase que no lo quite (SIN_CREAR). Ni en
    uno desactivado (el clúster de una virtual alojada) ni en uno oculto (la VRF sin «Usa VRF»)."""
    formulario, f = campo.form, campo.field
    if not isinstance(formulario, FormularioBase) or campo.name in formulario.SIN_CREAR:
        return ''
    if not isinstance(f, forms.ModelChoiceField) or f.disabled or not isinstance(f.widget, forms.Select):
        return ''
    modelo = getattr(f.queryset, 'model', None)
    url = url_de(modelo, 'nuevo') if modelo is not None else None
    if url is None or not usuario.has_perm(permiso(modelo, 'add')):
        return ''
    fijo = urlencode({'ventana': '1', **formulario.CREAR_FIJO.get(campo.name, {})})
    con = urlencode({param: formulario.add_prefix(otro)
                     for param, otro in formulario.CREAR_CON.get(campo.name, {}).items()})
    texto = f'Crear {nombre(modelo)}'
    return format_html('<button type="button" class="btn btn-icon inv-crear" data-inv-crear="{}?{}" '
                       'data-inv-crear-con="{}" aria-haspopup="dialog" title="{}" aria-label="{}">'
                       '<i class="ti ti-plus" aria-hidden="true"></i></button>', url, fijo, con, texto, texto)


def creado(obj, dicho):
    """La respuesta al guardar en la ventana: sin página (204) y, en la cabecera HX-Trigger, el evento inv-creado con su
    id, su texto (el de los desplegables: el completo, si lo tiene) y lo que diría la página al guardar
    ([{'nivel': 'success' o 'warning', 'texto': ...}]). json.dumps escapa las tildes: la cabecera va en ASCII."""
    texto = obj.texto_completo() if hasattr(obj, 'texto_completo') else str(obj)
    respuesta = HttpResponse(status=204)
    respuesta['HX-Trigger'] = json.dumps({'inv-creado': {'id': str(obj.pk), 'texto': texto, 'avisos': dicho}})
    return respuesta
