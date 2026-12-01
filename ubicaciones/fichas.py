"""
Lo que reúnen las fichas de la sede y de la ubicación (tarjetas de nucleo/tarjetas.py; plantillas en
ubicaciones/inc/):

- Sede: «Ubicaciones», su árbol con lo que hay directamente en cada una, y «Qué hay en la sede»: las máquinas por
  categoría, contadas por su sede calculada, y los periféricos de sus ubicaciones. Las personas, los
  segmentos y los clústeres ya salen en «Relacionado», con su número.
- Ubicación: «Dónde está» (la sede y cada nivel de arriba), «Qué hay aquí» (lo que está directamente en ella y el
  total contando lo de dentro) y «Dentro» (sus hijas, cada una con lo que tiene dentro).

Lo retirado no cuenta: ni las máquinas ni los periféricos retirados, ni las personas que ya no están
(nucleo.tarjetas.sin_retirados). Cada parte solo sale a quien puede ver su tabla.
"""
from django.contrib.postgres.fields import ArrayField
from django.db.models import Count, F, Func, OuterRef, Q, TextField, Value
from django.db.models.functions import Concat

from nucleo.ficha import permiso, url_de
from nucleo.tarjetas import TOPE, Tarjeta, cuenta, sin_retirados, ver_las

from .models import SEPARA_NIVELES, Ubicacion

# las ubicaciones que enseña el árbol de una sede y la tarjeta «Dentro»; el resto, con «Ver las N» a la lista
MAX_ARBOL = 200
# la ruta partida en sus niveles: ordenar por ella deja cada ubicación justo debajo de la que la contiene («Planta 1 /
# Aula 2» antes que «Planta 1 - Norte», que con la ruta como texto iría en medio)
NIVELES = Func(F('ruta'), Value(SEPARA_NIVELES), function='string_to_array', output_field=ArrayField(TextField()))
# el orden de las categorías: el del menú (de usuario, servidores, comunicaciones y seguridad, dispositivos) y, dentro,
# por su nombre
ORDEN_TIPOS = ('usuario', 'servidor', 'red', 'dispositivo')


def partes(peticion):
    """Lo que puede estar en una ubicación y la cuenta puede ver: [(clave, modelo)]."""
    from maquinas.models import Maquina
    from perifericos.models import Periferico
    from personas.models import Contacto
    return [(clave, modelo) for clave, modelo in (('maquinas', Maquina), ('perifericos', Periferico),
                                                  ('personas', Contacto))
            if peticion.user.has_perm(permiso(modelo, 'view'))]


def _texto(modelo, n):
    meta = modelo._meta
    return f'{n} {meta.verbose_name if n == 1 else meta.verbose_name_plural}'


def en_ella_y_dentro(modelo, ubicacion):
    """Lo no retirado de modelo que está en la ubicación o en alguna de dentro: las de la misma sede cuya ruta empieza
    por la suya y « / »."""
    return sin_retirados(modelo.objects.filter(
        Q(ubicacion=ubicacion)
        | Q(ubicacion__sede_id=ubicacion.sede_id, ubicacion__ruta__startswith=ubicacion.ruta + SEPARA_NIVELES)))


def con_numeros(qs, peticion, con_dentro=False):
    """Las ubicaciones de qs con cuántas máquinas, periféricos y personas hay en cada una (n_maquinas...): las que
    están directamente en ella o, con con_dentro, también las de dentro. En la misma consulta, con una subconsulta por
    tabla. Devuelve (qs, partes)."""
    vistas = partes(peticion)
    numeros = {}
    for clave, modelo in vistas:
        donde = Q(ubicacion=OuterRef('pk'))
        if con_dentro:
            donde |= Q(ubicacion__sede_id=OuterRef('sede_id'), ubicacion__ruta__startswith=Concat(
                OuterRef('ruta'), Value(SEPARA_NIVELES), output_field=TextField()))
        numeros[f'n_{clave}'] = cuenta(sin_retirados(modelo.objects.filter(donde)))
    return qs.select_related('tipo').annotate(**numeros), vistas


def _filas(ubicaciones, vistas, nivel_de=None):
    """Lo que pinta inc/fila_ubicacion.html de cada una: su nivel de sangría y sus números, enlazados a cada lista
    filtrada por ella."""
    listas = {clave: url_de(modelo, 'lista') for clave, modelo in vistas}
    filas = []
    for u in ubicaciones:
        numeros = []
        for clave, modelo in vistas:
            n = getattr(u, f'n_{clave}')
            if n:
                numeros.append({'n': n, 'icono': modelo.ICONO, 'texto': _texto(modelo, n),
                                'url': f'{listas[clave]}?ubicacion={u.pk}' if listas[clave] else None})
        filas.append({'u': u, 'nivel': nivel_de(u) if nivel_de else 0, 'numeros': numeros})
    return filas


def ubicaciones_de_la_sede(sede, peticion):
    """«Ubicaciones»: el árbol de la sede, cada una debajo de la que la contiene y con lo que hay directamente en
    ella. Como mucho MAX_ARBOL; el resto, en la lista de ubicaciones de la sede."""
    if not peticion.user.has_perm('ubicaciones.view_ubicacion'):
        return None
    todas = Ubicacion.objects.filter(sede=sede)
    qs, vistas = con_numeros(todas, peticion)
    ubicaciones = list(qs.order_by(NIVELES.asc(), 'pk')[:MAX_ARBOL + 1])
    n = len(ubicaciones) if len(ubicaciones) <= MAX_ARBOL else todas.count()
    return {'filas': _filas(ubicaciones[:MAX_ARBOL], vistas, lambda u: u.ruta.count(SEPARA_NIVELES)), 'n': n,
            'mas': n - min(n, MAX_ARBOL), 'url_lista': f'{url_de(Ubicacion, "lista")}?sede={sede.pk}'}


def _orden_categoria(fila):
    """Las categorías como en el menú (por su tipo y su nombre) y las máquinas sin categoría al final."""
    c = fila['categoria']
    if c is None:
        return (1, 0, '')
    return (0, ORDEN_TIPOS.index(c.tipo) if c.tipo in ORDEN_TIPOS else len(ORDEN_TIPOS), c.nombre.lower())


def que_hay_en_la_sede(sede, peticion):
    """«Qué hay en la sede»: las máquinas sin retirar por categoría, por su sede calculada
    (Maquina.objects.con_sede(), la misma que usa el filtro Sede de su lista), y los periféricos sin retirar de sus
    ubicaciones (el periférico no guarda la sede). Cada número, enlazado a su lista filtrada por la sede."""
    from maquinas.models import CategoriaMaquina, Maquina
    from perifericos.models import Periferico
    salida = {}
    if peticion.user.has_perm(permiso(Maquina, 'view')):
        lista = f'{url_de(Maquina, "lista")}?sede={sede.pk}'
        por_categoria = dict(sin_retirados(Maquina.objects.con_sede().filter(sede_calculada=sede.pk)).order_by()
                             .values_list('categoria').annotate(n=Count('pk')))
        categorias = CategoriaMaquina.objects.in_bulk([pk for pk in por_categoria if pk])
        filas = sorted(({'categoria': categorias.get(pk), 'n': n,
                         'url': f'{lista}&categoria={pk}' if pk in categorias else None}
                        for pk, n in por_categoria.items()), key=_orden_categoria)
        salida['maquinas'] = {'n': sum(por_categoria.values()), 'url': lista, 'categorias': filas,
                              'texto': _texto(Maquina, sum(por_categoria.values()))}
    if peticion.user.has_perm(permiso(Periferico, 'view')):
        n = sin_retirados(Periferico.objects.filter(ubicacion__sede=sede)).count()
        salida['perifericos'] = {'n': n, 'url': f'{url_de(Periferico, "lista")}?sede={sede.pk}',
                                 'texto': _texto(Periferico, n)}
    return salida or None


def donde_esta(ubicacion, peticion):
    """«Dónde está»: la sede y cada nivel de arriba hasta ella, enlazados. Los de arriba, en una consulta por los
    principios de su ruta (los nombres no llevan « / »: BARRA_DE_NIVEL)."""
    niveles = ubicacion.ruta.split(SEPARA_NIVELES) if ubicacion.ruta else []
    principios = [SEPARA_NIVELES.join(niveles[:i]) for i in range(1, len(niveles))]
    arriba = ({u.ruta: u for u in Ubicacion.objects.filter(sede_id=ubicacion.sede_id, ruta__in=principios)
               .select_related('tipo')} if principios else {})
    cadena = [arriba[p] for p in principios if p in arriba]
    return {'sede': ubicacion.sede, 'ver_sede': peticion.user.has_perm('ubicaciones.view_sede'),
            'arriba': [{'u': u, 'nivel': i + 1} for i, u in enumerate(cadena)], 'nivel': len(cadena) + 1}


def que_hay_aqui(ubicacion, peticion):
    """«Qué hay aquí»: las máquinas y los periféricos sin retirar y las personas que siguen que están directamente en
    ella (las TOPE primeras de cada uno, con «Ver las N» a su lista filtrada por la ubicación) y cuántos hay contando
    lo de dentro."""
    salida = []
    for clave, modelo in partes(peticion):
        qs = en_ella_y_dentro(modelo, ubicacion)
        numeros = qs.aggregate(aqui=Count('pk', filter=Q(ubicacion=ubicacion)), con_dentro=Count('pk'))
        primeras = (list(qs.filter(ubicacion=ubicacion).select_related(*modelo.RELACIONADOS)[:TOPE])
                    if numeros['aqui'] else [])
        lista = url_de(modelo, 'lista')
        salida.append({'clave': clave, 'titulo': modelo._meta.verbose_name_plural.capitalize(),
                       'icono': modelo.ICONO, 'primeras': primeras, 'n': numeros['aqui'],
                       'con_dentro': numeros['con_dentro'], 'mas': max(0, numeros['aqui'] - TOPE),
                       'ver': ver_las(modelo, numeros['aqui']),
                       'url': f'{lista}?ubicacion={ubicacion.pk}' if lista else None})
    return {'partes': salida} if salida else None


def dentro(ubicacion, peticion):
    """«Dentro»: sus hijas, cada una con lo que tiene (también en las de dentro de ella). No sale si no tiene."""
    hijas = Ubicacion.objects.filter(padre=ubicacion)
    qs, vistas = con_numeros(hijas, peticion, con_dentro=True)
    filas = list(qs.order_by(NIVELES.asc(), 'pk')[:MAX_ARBOL + 1])
    if not filas:
        return None
    n = len(filas) if len(filas) <= MAX_ARBOL else hijas.count()
    return {'filas': _filas(filas[:MAX_ARBOL], vistas), 'n': n, 'mas': n - min(n, MAX_ARBOL),
            'url_lista': f'{url_de(Ubicacion, "lista")}?padre={ubicacion.pk}'}


TARJETAS = [
    Tarjeta('ubicaciones.Sede', 'ubicaciones/inc/sede_que_hay.html', que_hay_en_la_sede, orden=10),
    Tarjeta('ubicaciones.Sede', 'ubicaciones/inc/sede_ubicaciones.html', ubicaciones_de_la_sede, orden=20),
    Tarjeta('ubicaciones.Ubicacion', 'ubicaciones/inc/donde_esta.html', donde_esta, orden=10),
    Tarjeta('ubicaciones.Ubicacion', 'ubicaciones/inc/que_hay_aqui.html', que_hay_aqui, orden=20),
    Tarjeta('ubicaciones.Ubicacion', 'ubicaciones/inc/dentro.html', dentro, orden=30),
]
