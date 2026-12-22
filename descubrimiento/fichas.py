"""
Lo que el descubrimiento añade a la ficha de una máquina (tarjetas de nucleo/tarjetas.py): «Apps encontradas», las webs
que el escáner ha encontrado en los puertos abiertos de sus IPs (todas menos las «Sin web», las que nunca han respondido
como web), cada una con su situación (por revisar, ya en el inventario...: descubrimiento/encontradas.py). Solo sale si
hay alguna y a quien puede verlas; «Ver las N» abre la lista con las de la máquina, de todos los estados menos «Sin
web»: las mismas N.
"""
from urllib.parse import urlencode

from nucleo.ficha import url_de
from nucleo.tarjetas import TOPE, Tarjeta, puede_ver, ver_las

from . import encontradas
from .models import WebEncontrada


def webs_de_la_maquina(maquina, peticion):
    if not puede_ver(peticion, WebEncontrada):
        return None
    webs = (WebEncontrada.objects.filter(puerto__ip__maquina=maquina)
            .exclude(encontradas.CONDICIONES[encontradas.Situacion.SIN_WEB]))
    n = webs.count()
    if not n:
        return None
    primeras = list(webs.select_related(*WebEncontrada.RELACIONADOS).order_by('puerto__puerto', 'host', 'pk')[:TOPE])
    casan = encontradas.en_el_inventario(primeras, encontradas.indice(peticion))
    filas = []
    for w in primeras:
        situacion = encontradas.situacion(w, bool(casan.get(w.pk)))
        filas.append({'o': w, 'situacion': situacion.label, 'color': encontradas.COLORES[situacion]})
    estados = [s for s in encontradas.Situacion if s != encontradas.Situacion.SIN_WEB]
    url = f'{url_de(WebEncontrada, "lista")}?{urlencode([("maquina", maquina.pk), *(("estado", s) for s in estados)])}'
    return {'filas': filas, 'n': n, 'mas': max(0, n - TOPE), 'url': url, 'ver': ver_las(WebEncontrada, n)}


TARJETAS = [Tarjeta('maquinas.Maquina', 'descubrimiento/inc/maquina_webs.html', webs_de_la_maquina, orden=70)]
