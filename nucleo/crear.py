"""
Crear al vuelo: junto a cada desplegable de un formulario, el botón «+» que abre en una ventana el alta de lo que se
elige en él, sin salir de la página, y al guardar lo deja elegido (base.html, nucleo/ventana.html, inventario.js).

Es el alta de siempre (nucleo/vistas.py Nuevo): la misma vista, el mismo formulario, los mismos permisos y el mismo
historial. Con ?ventana=1 y por htmx responde solo con el formulario, con sus campos con el prefijo «ventana-» (para
no confundirse con los de la página), y al guardar, sin página: 204 y lo creado en la cabecera HX-Trigger (creado).
Lo que diría la página al guardar («Se ha guardado...» y los avisos) va ahí, no en los mensajes de la página siguiente.
"""
import json

from django.http import HttpResponse

# cómo se llama en el botón y en la ventana, si no es por el nombre de su tabla: «Crear IP», el corto, como en el menú
NOMBRE = {'red.direccionip': 'IP'}


def nombre(modelo):
    """El nombre de lo que se crea: «ubicación», «persona», «IP»."""
    return NOMBRE.get(modelo._meta.label_lower, str(modelo._meta.verbose_name))


def creado(obj, dicho):
    """La respuesta al guardar en la ventana: sin página (204) y, en la cabecera HX-Trigger, el evento inv-creado con su
    id, su texto (el de los desplegables: el completo, si lo tiene) y lo que diría la página al guardar
    ([{'nivel': 'success' o 'warning', 'texto': ...}]). json.dumps escapa las tildes: la cabecera va en ASCII."""
    texto = obj.texto_completo() if hasattr(obj, 'texto_completo') else str(obj)
    respuesta = HttpResponse(status=204)
    respuesta['HX-Trigger'] = json.dumps({'inv-creado': {'id': str(obj.pk), 'texto': texto, 'avisos': dicho}})
    return respuesta
