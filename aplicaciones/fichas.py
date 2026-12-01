"""
Lo que enseñan de las aplicaciones las tarjetas de las fichas (nucleo/tarjetas.py):

- criticidad(): su insignia, la misma en todas.
- «Si falla», en la ficha de la aplicación: las que dejan de funcionar con ella (las que la necesitan, directa o
  indirectamente), los grupos de su «Usada por» y del de todas ellas, y cuántas personas siguen en ellos.
- «Si se para», en la ficha de la máquina (solo si tiene máquinas alojadas o algo desplegado): cuántas alojadas se
  paran con ella y lo mismo que «Si falla» con lo desplegado en Producción en ella o en ellas; lo de los demás
  entornos, aparte.

Las cuentas, en aplicaciones/impacto.py; las plantillas, en aplicaciones/inc/impacto_*.html.
"""
from urllib.parse import urlencode

from nucleo.ficha import url_de
from nucleo.tarjetas import Tarjeta, puede_ver, ver_las

from . import impacto


def criticidad(aplicacion):
    """Lo que pinta nucleo/inc/partes.html al lado de una aplicación: su criticidad, con su color
    (COLORES_CRITICIDAD); nada si no la tiene."""
    if not aplicacion.criticidad:
        return {}
    return {'insignias': [{'color': aplicacion.color_criticidad(),
                           'texto': f'Criticidad {aplicacion.get_criticidad_display().lower()}'}]}


def _filas(i, desplegada=None):
    """Las aplicaciones afectadas, para aplicaciones/inc/impacto_filas.html: cada una con su criticidad y cómo le
    llega el fallo («la necesita», «necesita WIKI», «a través de PORTAL»). En la máquina, desplegada dice dónde está
    lo que se para con ella: {pk de la aplicación: 'aquí y en srv-web'}."""
    sin = {a.pk for a in i.sin_usada_por}
    filas = []
    for app, distancia, via in i.aplicaciones:
        if distancia == 0:
            detalle = f'desplegada {desplegada[app.pk]}'
        elif distancia == 1:
            detalle = 'la necesita' if desplegada is None else f'necesita {via}'
        else:
            detalle = f'a través de {via}'
        filas.append({'o': app, 'distancia': distancia, 'via': via, 'detalle': detalle,
                      'sin_usada_por': app.pk in sin, **criticidad(app)})
    return filas


def _a_quien(i):
    """Los grupos y las personas a los que afecta, para aplicaciones/inc/impacto_a_quien.html. «N personas» abre la
    lista de personas de sus grupos cuando es uno solo (con los de dentro, para que cuadre con el número)."""
    from personas.models import Contacto
    datos = {'grupos': i.grupos, 'personas': i.personas, 'url_personas': None}
    contados = i.grupos_contados
    if i.personas and contados and len(contados) <= impacto.MAX_GRUPOS_EN_ENLACE:
        datos['url_personas'] = f'{url_de(Contacto, "lista")}?{urlencode([("grupos", pk) for pk in contados])}'
    return datos


def si_falla(aplicacion, peticion):
    """«Si falla»: sale siempre que se pueda ver la aplicación; si no hay nada que enseñar, lo dice."""
    from .models import Aplicacion
    if not puede_ver(peticion, Aplicacion):
        return None
    i = impacto.de_aplicacion(aplicacion, peticion)
    filas = _filas(i)
    return {'filas': filas, 'n': len(filas), 'cortado': i.cortado, 'limite': impacto.LIMITE,
            'ella_sin_usada_por': aplicacion in i.sin_usada_por,
            'otras_sin_usada_por': sum(1 for f in filas if f['sin_usada_por']), **_a_quien(i)}


def _donde(despliegues, maquina):
    """{pk de la aplicación: 'aquí', 'en srv-web' o 'aquí y en srv-web, srv-bd'}: dónde está desplegada en Producción,
    en la máquina o en las alojadas en ella."""
    from .models import Entorno
    sitios = {}
    for d in despliegues:
        if d.entorno == Entorno.PRODUCCION:
            sitio = None if d.maquina_id == maquina.pk else str(d.maquina)
            lista = sitios.setdefault(d.aplicacion_id, [])
            if sitio not in lista:
                lista.append(sitio)
    salida = {}
    for pk, lista in sitios.items():
        partes = ['aquí'] if None in lista else []
        otras = [s for s in lista if s is not None]
        if otras:
            partes.append(f'en {", ".join(otras)}')
        salida[pk] = ' y '.join(partes)
    return salida


def si_se_para(maquina, peticion):
    """«Si se para»: solo si tiene máquinas alojadas o algo desplegado en ella o en ellas (un PC normal no la lleva)."""
    from maquinas.models import Maquina
    i = impacto.de_maquina(maquina, peticion)
    if not i.virtuales and not i.despliegues:
        return None
    datos = {'virtuales': i.virtuales, 'cortado': i.cortado, 'limite': impacto.LIMITE,
             'url_virtuales': f'{url_de(Maquina, "lista")}?host={maquina.pk}',
             'ver_virtuales': ver_las(Maquina, i.virtuales) if (i.virtuales or 0) > 1 else 'Verla',
             'filas': None, 'otros': i.otros_entornos, 'hay_despliegues': bool(i.despliegues)}
    if i.aplicaciones is not None:
        filas = _filas(i, _donde(i.despliegues, maquina))
        datos.update({'filas': filas, 'n': len(filas),
                      'otras_sin_usada_por': sum(1 for f in filas if f['sin_usada_por']), **_a_quien(i)})
    return datos


TARJETAS = [
    Tarjeta('aplicaciones.Aplicacion', 'aplicaciones/inc/impacto_aplicacion.html', si_falla, orden=10),
    Tarjeta('maquinas.Maquina', 'aplicaciones/inc/impacto_maquina.html', si_se_para, orden=20),
]
