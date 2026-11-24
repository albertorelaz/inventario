"""La plantilla de cada página de lista, para su botón «Importar», y lo que fija la lista si está filtrada."""
from urllib.parse import parse_qsl

from django.urls import reverse

from .plantillas import todas

# lo que una columna fija lleva escrito en otra (el modelo va sin su fabricante; el software, sin su versión)
JUNTO_CON = {'modelo': ('fabricante',), 'software': ('version',)}


def de_la_pagina(modelo, request, ruta=None):
    """La plantilla de la lista que se está viendo: la de su opción del menú (los mismos filtros: «Portátil» en la
    lista de máquinas) o, si su tabla solo tiene una, esa. None si no hay una sola que encaje (todas las máquinas).
    ruta = la dirección de la lista, si no es la de la petición (al exportar)."""
    ruta = ruta or request.path
    from nucleo.menu import secciones
    suyas = [p for p in todas() if p.modelo == modelo._meta.label]
    mejor, encaje = None, -1
    for seccion, _, entradas in secciones():
        for texto, nombre, filtros, *_ in entradas:
            if reverse(nombre) != ruta:
                continue
            pares = dict(parse_qsl(filtros))
            if any(request.GET.get(k) != valor for k, valor in pares.items()):
                continue
            p = next((p for p in suyas if (p.seccion, p.menu) == (seccion, texto)), None)
            if p is not None and len(pares) > encaje:
                mejor, encaje = p, len(pares)
    if mejor is not None:
        return mejor
    return suyas[0] if len(suyas) == 1 else None


def filtros_fijos(plantilla, filtros):
    """{filtro: valor} de los filtros puestos en una lista que fijan algo en su plantilla: los que la lista da como
    valor inicial al botón «Añadir» (INICIALES de sus filtros) y son una columna del fichero."""
    from django.apps import apps

    from nucleo.rutas import FILTROS
    if plantilla is None:
        return {}
    clase = FILTROS.get(apps.get_model(plantilla.modelo))
    columnas = {c.campo for c in plantilla.en_fichero}
    return {k: filtros.get(k) for k in getattr(clase, 'INICIALES', ()) if filtros.get(k) and k in columnas}


def fijos_de_la_lista(plantilla, filtros):
    """{campo: texto}: lo que pone en todas las filas de su plantilla una lista filtrada desde la que se importa:
    sus filtros_fijos(), escritos como los escribe la exportación de esa lista (la máquina, por su nombre; un
    estado, por su texto), con lo que va con ellos en otra columna (el fabricante de un modelo, la versión de un
    software: JUNTO_CON). Lo que no se encuentra (una fila que ya no está, una opción que no hay) no se fija."""
    from django.apps import apps

    from .exportar import Valores
    from .reglas import campo_del_modelo
    puestos = filtros_fijos(plantilla, filtros)
    if not puestos:
        return {}
    modelo = apps.get_model(plantilla.modelo)
    columnas = {c.campo for c in plantilla.en_fichero}
    falso, salida = modelo(), {}           # una fila con lo que fijan los filtros, para escribirlo como al exportar
    validos = []
    for campo, valor in puestos.items():
        f = campo_del_modelo(modelo, campo)
        if f is None or not f.concrete or f.many_to_many:
            continue
        if f.is_relation:
            objeto = f.related_model._default_manager.filter(pk=valor).first() if str(valor).isdigit() else None
            if objeto is None:
                continue
            setattr(falso, f.name, objeto)
        elif f.choices and str(valor) in {str(k) for k, _ in f.flatchoices}:
            setattr(falso, f.attname, f.to_python(valor))
        else:
            continue
        validos.append(campo)
    valores = Valores(modelo._default_manager.none())
    for campo in validos:
        texto = valores.de(falso, campo)
        if texto in ('', None):
            continue
        salida[campo] = str(texto)
        for otro in JUNTO_CON.get(campo, ()):
            if otro in columnas:
                salida[otro] = str(valores.de(falso, otro) or '')     # también vacía: la versión de uno sin versión
    return salida
