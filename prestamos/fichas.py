"""
Lo que los préstamos y las líneas móviles ponen en las fichas de otras tablas: la pestaña «Préstamos»
de la máquina, el periférico y la persona, y la fila «Móvil» de la persona. Las registra PrestamosConfig.ready() en
nucleo.ficha (PESTANAS_DE_FUERA y CAMPOS_DE_FUERA); al importarse, este módulo no registra nada.
"""
from django.db.models import Count, Q
from django.urls import reverse
from django.utils.html import format_html, format_html_join

from .models import CAMPO_DE, LineaMovil, Prestamo

# las fichas que llevan la pestaña «Préstamos»
CON_PESTANA = ('maquinas.Maquina', 'perifericos.Periferico', 'personas.Contacto')


def _condicion_se_presta(etiqueta):
    """La condición de lo que se puede prestar de esa tabla (se_presta.py), o None en la persona."""
    from . import se_presta
    return {'maquinas.Maquina': se_presta.condicion_maquinas,
            'perifericos.Periferico': se_presta.condicion_perifericos}.get(etiqueta, lambda: None)()


def pestana_prestamos(obj):
    """La pestaña «Préstamos» de una máquina, un periférico o una persona: cuenta los que están por devolver (en curso
    o vencidos) y enlaza a esos, como la de Licencias, que cuenta las vigentes; los devueltos salen en la lista
    con el filtro Estado. En la persona sale siempre; en una máquina o un periférico, solo si se presta o ya tiene
    algún préstamo (como la de Certificados en la máquina). Todo en una consulta: los préstamos y, en lo que se presta,
    si cumple hoy la condición de se_presta.py (su categoría o su tipo, y que no esté retirado)."""
    etiqueta = obj._meta.concrete_model._meta.label
    campo = CAMPO_DE.get(etiqueta)
    if campo is None or obj.pk is None:
        return None
    url = f'{reverse("prestamos:prestamo_lista")}?{campo}={obj.pk}&estado=por_devolver'
    condicion = _condicion_se_presta(etiqueta)
    if condicion is None:
        return ('prestamos', 'Préstamos', url, Prestamo.objects.de(obj).por_devolver().count())
    cuentas = type(obj)._default_manager.filter(pk=obj.pk).aggregate(
        n=Count('prestamos', filter=Q(prestamos__devuelto_el__isnull=True)), alguno=Count('prestamos'),
        se_presta=Count('pk', filter=condicion, distinct=True))
    if not (cuentas['alguno'] or cuentas['se_presta']):
        return None
    return ('prestamos', 'Préstamos', url, cuentas['n'])


pestana_prestamos.permiso = 'prestamos.view_prestamo'       # sin él, la ficha no la pone (nucleo.ficha._de_fuera)


def fila_movil(contacto):
    """La fila «Móvil» de la ficha de una persona, detrás de «Teléfono»: el móvil sale de sus líneas móviles,
    no del Teléfono, que no cambia. Los números de las líneas que usa y no están de
    baja, cada uno enlazado a su línea y con su extensión corta; sin ninguna, la fila va vacía (cuenta con los datos
    vacíos de la ficha). Una consulta. La página de usuario (d-fic) la usa también, sin calcular el móvil otra vez."""
    lineas = list(LineaMovil.moviles_de(contacto).only('pk', 'numero', 'extension')) if contacto.pk else []
    valor = format_html_join(', ', '<a href="{}">{}</a>{}', (
        (linea.get_absolute_url(), linea.numero,
         format_html(' <span class="text-secondary small">· ext. {}</span>', linea.extension) if linea.extension else '')
        for linea in lineas)) if lineas else None
    return ('telefono', {'campo': 'movil', 'etiqueta': 'Móvil', 'valor': valor, 'vacio': valor is None})


fila_movil.permiso = 'prestamos.view_lineamovil'
