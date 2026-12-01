"""
El impacto de que falle una aplicación o se pare una máquina: lo que enseñan las tarjetas «Si falla» de la ficha de
la aplicación y «Si se para» de la de la máquina (aplicaciones/fichas.py).

- afectadas(ids, aristas=None, limite=150): las aplicaciones que dejan de funcionar si fallan las de ids, es decir, las
  que las necesitan directa o indirectamente (su «Depende de», recorrido al revés), con su distancia y «a través de».
- de_aplicacion(app, peticion) y de_maquina(maquina, peticion): el Impacto, con las aplicaciones afectadas, los grupos
  de su «Usada por» y cuántas personas siguen en ellos o en los de dentro; en la máquina, también sus virtuales y lo
  desplegado en ella o en ellas. Cada parte solo para quien puede ver su tabla (si no, None).
- personas_de_grupos(ids_grupos): cuántas personas siguen en esos grupos o en los de dentro, cada una una vez.

Las aplicaciones retiradas no cuentan: ni salen ni llevan el fallo a las que dicen necesitarlas (no están en marcha).
En la máquina, solo los despliegues de Producción afectan a grupos y personas; los de los demás entornos se enseñan
aparte. No se calcula lo que se queda sin red cuando se para un switch: eso lo dicen sus pestañas Puertos y MACs vistas.
"""
from collections import defaultdict
from dataclasses import dataclass, field

from django.db.models import Case, IntegerField, Q, Value, When

from nucleo.tarjetas import puede_ver, retirados, sin_retirados

from .grafo import LIMITE, todas_las_dependencias
from .models import Aplicacion, Criticidad, Despliegue, Entorno

# el orden de las afectadas: las más críticas primero (alta, media, baja y sin criticidad)
ORDEN_CRITICIDAD = {c: i for i, c in enumerate(Criticidad.values)}


@dataclass
class Impacto:
    """Lo que se resiente. Cada parte es None si la cuenta no puede ver su tabla.

    - aplicaciones: [(aplicación, distancia, a_traves_de)], sin las retiradas, las más críticas primero. En la
      aplicación, las que la necesitan (no ella); en la máquina, también las desplegadas en Producción en ella o en
      sus virtuales (distancia 0). a_traves_de: para las de distancia 1, la que necesitan de las que fallan; para las
      demás, la de distancia 1 por la que les llega el fallo (la primera de la cadena).
    - grupos: los de «Usada por» de todas ellas (y de la aplicación misma), por su ruta.
    - personas: cuántas siguen en esos grupos o en los de dentro, cada una una vez.
    - sin_usada_por: las que fallan que no dicen quién las usa (también la aplicación misma).
    - cortado: se ha llegado al límite (LIMITE) y hay más que no se cuentan.
    Solo en la máquina:
    - virtuales: cuántas tiene alojadas, sin las retiradas;
    - despliegues: los de ella y los de sus virtuales, con su aplicación y su máquina;
    - otros_entornos: los de esos despliegues que no son de Producción, de aplicaciones que no están en Producción en
      ella: se enseñan aparte y no cuentan para grupos ni personas.
    """
    aplicaciones: list | None = None
    grupos: list | None = None
    personas: int | None = None
    sin_usada_por: list | None = None
    virtuales: int | None = None
    despliegues: list | None = None
    otros_entornos: list | None = None
    cortado: bool = False
    # para el enlace de «N personas»: los grupos que cuenta (los de dentro también) cuando es un único grupo
    grupos_contados: list = field(default_factory=list)


def afectadas(ids, aristas=None, limite=LIMITE):
    """
    Las aplicaciones que dejan de funcionar si fallan las de ids: {pk: (distancia, pk de a_traves_de)} y si se ha
    cortado. Las de ids van con (0, None); las que las necesitan directamente, con (1, la de ids que necesitan); las
    demás, con su distancia y la de distancia 1 por la que les llega (la primera de la cadena).

    aristas: [(a, b): a depende de b] (si no, todas: grafo.todas_las_dependencias(), en una consulta). Se recorren al
    revés, de las más cercanas a las más lejanas, sin dar vueltas en los círculos; como mucho `limite` además de las
    de ids (cortado = True si hay más).
    """
    if aristas is None:
        aristas = todas_las_dependencias()
    la_necesitan = defaultdict(set)
    for a, b in aristas:
        la_necesitan[b].add(a)
    salida = {pk: (0, None) for pk in sorted(set(ids))}
    frente, distancia, nuevas = list(salida), 0, 0
    while frente:
        distancia += 1
        siguiente = []
        for b in frente:
            d_b, via_b = salida[b]
            for a in sorted(la_necesitan[b]):
                if a in salida:
                    continue
                if nuevas >= limite:
                    return salida, True
                salida[a] = (distancia, b if d_b <= 1 else via_b)
                nuevas += 1
                siguiente.append(a)
        frente = siguiente
    return salida, False


def aristas_vivas():
    """[(a, b): a depende de b] sin las que salen de una aplicación retirada (no está en marcha: no la tumba que falle
    lo que necesitaba), en una consulta."""
    relacion = Aplicacion.depende_de.through
    qs = relacion.objects.all()
    fuera = retirados(Aplicacion)
    if fuera is not None:
        qs = qs.exclude(from_aplicacion__in=Aplicacion.objects.filter(fuera))
    return [(a, b) for a, b in qs.values_list('from_aplicacion_id', 'to_aplicacion_id') if a != b]


def _sin_retiradas(qs, campo='aplicacion'):
    """Los despliegues (o lo que apunte a una aplicación por campo) sin los de aplicaciones retiradas."""
    fuera = retirados(Aplicacion)
    return qs if fuera is None else qs.exclude(**{f'{campo}__in': Aplicacion.objects.filter(fuera)})


def _orden(app, distancia):
    return ORDEN_CRITICIDAD.get(app.criticidad, len(ORDEN_CRITICIDAD)), distancia, app.nombre.lower(), app.pk


def _en_o_dentro(ids, rutas):
    """Q de los grupos de ids y de los que tienen dentro, a cualquier nivel (su ruta empieza por la de uno de ellos y
    « / »)."""
    from personas.models import SEPARA_NIVELES
    q = Q(pk__in=list(ids))
    arriba = []
    for ruta in sorted(r for r in rutas if r):
        if not any(ruta.startswith(a + SEPARA_NIVELES) for a in arriba):     # los de dentro de otro ya van con él
            arriba.append(ruta)
    for ruta in arriba:
        q |= Q(ruta__startswith=ruta + SEPARA_NIVELES)
    return q


def _cuenta_personas(grupos):
    """Cuántas personas que siguen están en alguno de esos grupos (un queryset o unas pk), cada una una vez."""
    from personas.models import Contacto
    en_ellos = Contacto.grupos.through.objects.filter(grupocontactos__in=grupos).values('contacto_id')
    return sin_retirados(Contacto.objects.filter(pk__in=en_ellos)).count()


def personas_de_grupos(ids_grupos):
    """Cuántas personas siguen (Activo) en esos grupos o en los que tienen dentro, cada una una vez aunque esté en
    varios: un departamento incluye sus subgrupos. Dos consultas."""
    from personas.models import GrupoContactos
    ids = list(ids_grupos)
    if not ids:
        return 0
    rutas = GrupoContactos.objects.filter(pk__in=ids).values_list('ruta', flat=True)
    return _cuenta_personas(GrupoContactos.objects.filter(_en_o_dentro(ids, rutas)))


# los grupos que puede llevar el enlace de «N personas» (?grupos=1&grupos=2...): con más, la dirección sería muy larga
MAX_GRUPOS_EN_ENLACE = 50


def _a_quien(impacto, ids, peticion):
    """Pone en el impacto los grupos de «Usada por» de las aplicaciones de ids, cuántas personas siguen en ellos y en
    los de dentro, y las que no dicen quién las usa. Una consulta a la tabla intermedia, otra a los grupos y una o dos
    para las personas."""
    from personas.models import Contacto, GrupoContactos
    from ubicaciones.fichas import NIVELES
    usada_por = defaultdict(set)
    if ids:
        relacion = Aplicacion.usada_por.through
        for app, grupo in relacion.objects.filter(aplicacion_id__in=ids).values_list('aplicacion_id',
                                                                                     'grupocontactos_id'):
            usada_por[app].add(grupo)
    impacto.sin_usada_por = [pk for pk in ids if not usada_por[pk]]
    if not puede_ver(peticion, GrupoContactos):
        return
    ids_grupos = {g for grupos in usada_por.values() for g in grupos}
    impacto.grupos = (list(GrupoContactos.objects.filter(pk__in=ids_grupos).order_by(NIVELES, 'pk'))
                      if ids_grupos else [])
    if not puede_ver(peticion, Contacto):
        return
    if not impacto.grupos:
        impacto.personas = 0
        return
    contados = GrupoContactos.objects.filter(_en_o_dentro(ids_grupos, [g.ruta for g in impacto.grupos]))
    if len(impacto.grupos) == 1:
        # uno solo: el enlace lleva sus grupos de dentro, para que la lista de personas cuadre con el número
        impacto.grupos_contados = list(contados.order_by('pk').values_list('pk', flat=True))
        contados = impacto.grupos_contados
    impacto.personas = _cuenta_personas(contados)


def _con_aplicaciones(impacto, afectadas_, ya):
    """Las aplicaciones afectadas en el impacto ([(aplicación, distancia, a_traves_de)], las más críticas primero):
    las de `ya` ({pk: aplicación}, que ya se tienen) y las demás, que se piden en una consulta (sin las retiradas)."""
    faltan = [pk for pk in afectadas_ if pk not in ya]
    por_pk = dict(ya)
    if faltan:
        por_pk.update((a.pk, a) for a in sin_retirados(Aplicacion.objects.filter(pk__in=faltan)))
    filas = [(por_pk[pk], d, por_pk.get(via)) for pk, (d, via) in afectadas_.items() if pk in por_pk]
    impacto.aplicaciones = sorted(filas, key=lambda f: _orden(f[0], f[1]))
    return por_pk


def de_aplicacion(app, peticion):
    """«Si falla» de la aplicación: las que la necesitan, directa o indirectamente (como mucho LIMITE, sin las
    retiradas), los grupos de «Usada por» de ella y de todas ellas, cuántas personas siguen en ellos (y en los de
    dentro) y las que no dicen quién las usa."""
    impacto = Impacto()
    todas, impacto.cortado = afectadas([app.pk], aristas_vivas(), LIMITE)
    por_pk = _con_aplicaciones(impacto, todas, {app.pk: app})
    impacto.aplicaciones = [f for f in impacto.aplicaciones if f[0].pk != app.pk]
    ids = [app.pk] + [f[0].pk for f in impacto.aplicaciones]
    _a_quien(impacto, ids, peticion)
    impacto.sin_usada_por = [por_pk[pk] for pk in impacto.sin_usada_por]
    if not puede_ver(peticion, Aplicacion):
        impacto.aplicaciones = impacto.sin_usada_por = None
    return impacto


def de_maquina(maquina, peticion):
    """«Si se para» de la máquina: sus virtuales (cuántas, sin las retiradas), lo desplegado en ella o en ellas (sin
    las aplicaciones retiradas) y, de lo de Producción, las aplicaciones que dejan de funcionar (ellas y las que las
    necesitan), los grupos de su «Usada por» y cuántas personas siguen en ellos. Lo de los demás entornos, aparte."""
    from maquinas.models import Maquina
    impacto = Impacto()
    virtuales = list(sin_retirados(maquina.alojadas.all()).values_list('pk', flat=True))
    despliegues = list(_sin_retiradas(Despliegue.objects.filter(maquina_id__in=[maquina.pk, *virtuales]))
                       .select_related('aplicacion', 'maquina')
                       .order_by(Case(When(maquina_id=maquina.pk, then=Value(0)), default=Value(1),
                                      output_field=IntegerField()), 'maquina__nombre', 'aplicacion__nombre', 'pk'))
    if puede_ver(peticion, Maquina):
        impacto.virtuales = len(virtuales)
    en_produccion = {d.aplicacion_id: d.aplicacion for d in despliegues if d.entorno == Entorno.PRODUCCION}
    todas, impacto.cortado = afectadas(en_produccion, aristas_vivas(), LIMITE) if en_produccion else ({}, False)
    por_pk = _con_aplicaciones(impacto, todas, en_produccion)
    _a_quien(impacto, [f[0].pk for f in impacto.aplicaciones], peticion)
    impacto.sin_usada_por = [por_pk[pk] for pk in impacto.sin_usada_por]
    impacto.despliegues = despliegues
    impacto.otros_entornos = [d for d in despliegues
                              if d.entorno != Entorno.PRODUCCION and d.aplicacion_id not in en_produccion]
    if not puede_ver(peticion, Aplicacion):
        impacto.aplicaciones = impacto.sin_usada_por = impacto.despliegues = impacto.otros_entornos = None
    return impacto
