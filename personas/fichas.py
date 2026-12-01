"""
Lo que reúne la ficha de un grupo de personas (tarjetas de nucleo/tarjetas.py; plantillas en personas/inc/):

- «Personas»: las del grupo que siguen (las TOPE primeras por nombre, con su cargo), cuántas ya no están y cuántas
  más siguen en los grupos de dentro (a cualquier nivel), contadas una vez.
- «Grupos de dentro»: los que tiene directamente dentro, con su responsable y cuántas personas tiene cada uno.
- «Lo que usa»: las aplicaciones en cuyo «Usada por» está, sin las retiradas, las más críticas primero.
- «A nombre del grupo»: lo de uso compartido del que es el Departamento responsable (espec., Detalles): las licencias,
  las máquinas y los periféricos, sin retirar.

No suma lo de cada persona: eso está en su ficha. Cada parte solo sale a quien puede ver su tabla.

Y la ficha de la persona, que es la página de usuario (pagina_de_usuario, para ContactoFicha y contacto_ficha.html):
arriba, si se va, «Se va» (cuándo, lo que todavía tiene, de lo que sigue siendo responsable y el botón
«Liberar sus licencias»); y a la derecha «Lo que tiene» (una tarjeta por cada cosa de lo_suyo, con sus botones),
«De lo que es responsable» (lo_suyo.responsable_de) y «Lo que tuvo».
"""
from urllib.parse import quote

from django.db.models import Case, Count, IntegerField, OuterRef, Value, When, Window
from django.urls import reverse
from django.utils import timezone
from django.utils.text import capfirst

from aplicaciones.fichas import criticidad
from aplicaciones.models import Aplicacion, Criticidad
from licencias.models import Licencia
from nucleo.ficha import permiso, url_de
from nucleo.tarjetas import TOPE, Tarjeta, cuenta, parte, puede_ver, retirados, sin_retirados, ver_las

from .models import SEPARA_NIVELES, Contacto, GrupoContactos

# «Lo que usa»: las más críticas primero (alta, media, baja y sin criticidad) y, dentro, por su nombre
ORDEN_CRITICIDAD = Case(*(When(criticidad=c, then=Value(i)) for i, c in enumerate(Criticidad.values)),
                        default=Value(len(Criticidad.values)), output_field=IntegerField())


def personas(grupo, peticion):
    """«Personas»: las que siguen en el grupo, las TOPE primeras con «Ver las N» a la lista de personas del grupo,
    cuántas ya no están (enlazadas a las de Activo = No) y cuántas más siguen en los grupos de dentro: las de los grupos
    cuya ruta empieza por la suya y « / » que no están también en este, cada una una vez."""
    if not puede_ver(peticion, Contacto):
        return None
    fuera = retirados(Contacto)
    numeros = grupo.contactos.order_by().aggregate(siguen=Count('pk', filter=~fuera),
                                                   no_estan=Count('pk', filter=fuera))
    siguen = numeros['siguen']
    primeras = list(sin_retirados(grupo.contactos.all()).order_by('nombre', 'pk')[:TOPE]) if siguen else []
    de_dentro = GrupoContactos.objects.filter(ruta__startswith=grupo.ruta + SEPARA_NIVELES)
    mas_dentro = (sin_retirados(Contacto.objects.filter(grupos__in=de_dentro)).exclude(grupos=grupo)
                  .order_by().distinct().count())
    lista = f'{url_de(Contacto, "lista")}?grupos={grupo.pk}'
    return {'primeras': primeras, 'n': siguen, 'mas': max(0, siguen - TOPE), 'ver': ver_las(Contacto, siguen),
            'url': lista, 'no_estan': numeros['no_estan'], 'url_no_estan': f'{lista}&activo=no',
            'de_dentro': mas_dentro}


def grupos_de_dentro(grupo, peticion):
    """«Grupos de dentro»: los que tiene directamente dentro (los TOPE primeros, con «Ver los N» a la lista), cada uno
    con su responsable, cuántas personas que siguen tiene (las que están directamente en él, las de su enlace) y
    cuántos grupos tiene dentro, todo en la consulta de la lista (con un COUNT por cosa). No sale si no tiene
    ninguno."""
    if not puede_ver(peticion, GrupoContactos):
        return None
    hijos = GrupoContactos.objects.filter(padre=grupo)
    n = hijos.count()
    if not n:
        return None
    ver_personas = puede_ver(peticion, Contacto)
    numeros = {'n_grupos': cuenta(GrupoContactos.objects.filter(padre=OuterRef('pk')))}
    if ver_personas:
        numeros['n_personas'] = cuenta(sin_retirados(Contacto.objects.filter(grupos=OuterRef('pk'))))
    qs = hijos.annotate(**numeros)
    if ver_personas:
        qs = qs.select_related('responsable')
    lista = url_de(Contacto, 'lista')
    filas = [{'g': g, 'responsable': g.responsable if ver_personas else None,
              'n_personas': getattr(g, 'n_personas', None), 'n_grupos': g.n_grupos,
              'url_personas': f'{lista}?grupos={g.pk}' if ver_personas else None}
             for g in qs.order_by('nombre', 'pk')[:TOPE]]
    return {'filas': filas, 'n': n, 'mas': max(0, n - TOPE), 'ver': ver_las(GrupoContactos, n),
            'url': f'{url_de(GrupoContactos, "lista")}?padre={grupo.pk}'}


def lo_que_usa(grupo, peticion):
    """«Lo que usa»: las aplicaciones en cuyo «Usada por» está, sin las retiradas, con su criticidad y su estado, las
    más críticas primero. No sale si no usa ninguna."""
    if not puede_ver(peticion, Aplicacion):
        return None
    qs = sin_retirados(grupo.aplicaciones.all()).order_by(ORDEN_CRITICIDAD, 'nombre', 'pk')
    p = parte('aplicaciones', qs, f'{url_de(Aplicacion, "lista")}?usada_por={grupo.pk}', criticidad)
    return {'partes': [p]} if p['n'] else None


def _de_su_departamento(clave, modelo, grupo, peticion, fila=None):
    """La parte de las máquinas o los periféricos cuyo Departamento es el grupo, sin lo retirado, con «Ver las N» a su
    lista con ?departamento=, o None si no se pueden ver."""
    if not puede_ver(peticion, modelo):
        return None
    return parte(clave, sin_retirados(modelo.objects.filter(departamento=grupo)),
                 f'{url_de(modelo, "lista")}?departamento={grupo.pk}', fila)


def _caduca(licencia):
    return {'detalle': licencia.falta()} if licencia.caducidad else {}


def _categoria(maquina):
    return {'detalle': str(maquina.categoria)} if maquina.categoria_id else {}


def a_nombre_del_grupo(grupo, peticion):
    """«A nombre del grupo»: lo de uso compartido del que es el Departamento responsable, sin lo retirado: sus
    licencias, con su situación, y sus máquinas y periféricos. No sale si no tiene nada."""
    from maquinas.models import Maquina
    from perifericos.models import Periferico
    partes = []
    if puede_ver(peticion, Licencia):
        partes.append(parte('licencias', sin_retirados(Licencia.objects.filter(departamento=grupo)),
                            f'{url_de(Licencia, "lista")}?departamento={grupo.pk}', _caduca))
    partes += [_de_su_departamento('maquinas', Maquina, grupo, peticion, _categoria),
               _de_su_departamento('perifericos', Periferico, grupo, peticion)]
    partes = [p for p in partes if p and p['n']]
    return {'partes': partes} if partes else None


def se_va(persona, peticion, a_cargo=None):
    """«Se va»: cuándo se fue o se va, lo que todavía tiene y hay que recoger, de lo que sigue siendo responsable (hay
    que pasarlo a otra persona) y, para quien puede cambiar asignaciones de licencias, el botón «Liberar sus licencias
    (N)» si le queda alguna. Solo sale si ya no está o tiene Fecha de baja. a_cargo: lo_suyo.responsable_de ya
    calculado (la ficha lo usa también abajo); sin él, se calcula aquí."""
    from . import lo_suyo
    if persona.activo and not persona.fecha_baja:
        return None
    baja = persona.fecha_baja
    if not persona.activo:
        cuando = f'Ya no está desde el {baja:%d/%m/%Y}' if baja else 'Ya no está'
    elif baja >= timezone.localdate():
        cuando = f'Se va el {baja:%d/%m/%Y}'
    else:
        cuando = f'Su fecha de baja fue el {baja:%d/%m/%Y}, pero sigue como activa'
    liberar = None
    if peticion.user.has_perm('licencias.change_asignacionlicencia'):
        n = lo_suyo.licencias_que_sigue(persona).count()
        if n:
            liberar = {'n': n, 'url': reverse('licencias:liberar_sus_licencias', args=[persona.pk])}
    return {'cuando': cuando, 'cosas': lo_suyo.de(persona, peticion),
            'a_cargo': lo_suyo.responsable_de(persona, peticion) if a_cargo is None else a_cargo,
            'liberar': liberar}


# ------------------------------------------------------------------ la página de usuario: la ficha de la persona
# las tarjetas de «Lo que tiene», en su orden: (clave de lo_suyo.TIENE, su título, el texto sin ninguna, cómo se
# ordenan (vacío: el orden de su tabla), el campo de la persona en el formulario de añadir)
LO_QUE_TIENE = (
    ('maquinas', 'Máquinas', 'No tiene máquinas a su cargo.', ('nombre', 'pk'), 'responsable'),
    ('perifericos', 'Periféricos', 'No tiene periféricos a su cargo.', (), 'responsable'),
    ('prestamos', 'Préstamos', 'No tiene nada prestado.', ('devolucion_prevista', 'desde', 'pk'), 'persona'),
    ('lineas_moviles', 'Líneas móviles', 'No usa ninguna línea móvil.', ('numero', 'pk'), 'persona'),
    ('licencias', 'Licencias', 'No tiene licencias vigentes.', ('licencia__producto', 'desde', 'pk'), 'contacto'),
)


def _primeras(qs):
    """Las TOPE primeras de qs y cuántas hay, en una sola consulta: el total va en cada fila (COUNT(*) OVER (), que la
    base calcula antes del LIMIT)."""
    filas = list(qs.annotate(_total=Window(Count('pk')))[:TOPE])
    return filas, filas[0]._total if filas else 0


def lo_que_tiene(persona, peticion):
    """«Lo que tiene»: una tarjeta por cada cosa de lo_suyo que la cuenta puede ver, con
    sus TOPE primeras y «Ver las N» a su lista filtrada (una consulta por tarjeta: _primeras). Las máquinas y los periféricos sin retirar, los préstamos sin
    devolver, las líneas que no están de baja y las licencias vigentes (todas, también las que terminan después de su
    fecha de baja: aquí se puede liberar cada una). Una tarjeta sin nada solo sale a quien puede añadir (con su botón);
    a los demás, no."""
    from . import lo_suyo
    volver = persona.get_absolute_url()
    tarjetas = []
    for clave, titulo, vacio, orden, campo_nuevo in LO_QUE_TIENE:
        t = next(x for x in lo_suyo.TIENE if x.clave == clave)
        modelo = t.modelo
        if not t.puede(peticion):
            continue
        # las licencias, las vigentes, como la pestaña Licencias; lo demás, lo que todavía tiene
        qs = (persona.asignaciones_licencia.vigentes() if clave == 'licencias'
              else t.sigue(modelo.objects.filter(**{t.campo: persona}), None))
        qs = qs.select_related(*modelo.RELACIONADOS)
        filas, n = _primeras(qs.order_by(*orden) if orden else qs)
        nuevo = url_de(modelo, 'nuevo')
        anadir = (f'{nuevo}?{campo_nuevo}={persona.pk}&volver={quote(volver)}'
                  if nuevo and peticion.user.has_perm(permiso(modelo, 'add')) else None)
        if not n and not anadir:
            continue
        tarjetas.append({'clave': clave, 'titulo': titulo, 'icono': modelo.ICONO, 'filas': filas, 'n': n,
                         'mas': max(0, n - TOPE), 'url': t.url(persona) if clave != 'licencias' else
                         f'{url_de(modelo, "lista")}?contacto={persona.pk}&vigencia=vigentes',
                         'ver': ver_las(modelo, n), 'vacio': vacio, 'anadir': anadir,
                         'texto_anadir': capfirst(modelo._meta.verbose_name)})
    return tarjetas


def lo_que_tuvo(persona, peticion):
    """«Lo que tuvo»: cuántos préstamos devolvió y cuántas licencias ya terminaron, cada número enlazado a su lista
    filtrada. Sin nada, no sale."""
    from licencias.models import AsignacionLicencia
    from prestamos.models import Prestamo
    filas = []
    if puede_ver(peticion, Prestamo):
        n = Prestamo.objects.filter(persona=persona).devueltos().count()
        if n:
            filas.append({'texto': 'Préstamos devueltos', 'icono': Prestamo.ICONO, 'n': n,
                          'url': f'{url_de(Prestamo, "lista")}?persona={persona.pk}&estado=devuelto'})
    if puede_ver(peticion, AsignacionLicencia):
        n = persona.asignaciones_licencia.terminadas().count()
        if n:
            filas.append({'texto': 'Licencias terminadas', 'icono': AsignacionLicencia.ICONO, 'n': n,
                          'url': f'{url_de(AsignacionLicencia, "lista")}?contacto={persona.pk}'
                                 f'&vigencia=terminadas'})
    return filas


def pagina_de_usuario(persona, peticion):
    """Lo que la ficha de la persona reúne (plan.md «persona = página de usuario»): «Se va» arriba si se va, «Lo que
    tiene», «De lo que es responsable» y «Lo que tuvo». Cada parte, solo con lo que la cuenta puede ver."""
    from . import lo_suyo
    a_cargo = lo_suyo.responsable_de(persona, peticion)
    return {'se_va': se_va(persona, peticion, a_cargo), 'lo_que_tiene': lo_que_tiene(persona, peticion),
            'a_cargo': a_cargo, 'lo_que_tuvo': lo_que_tuvo(persona, peticion)}


TARJETAS = [
    Tarjeta('personas.GrupoContactos', 'personas/inc/grupo_personas.html', personas, orden=10),
    Tarjeta('personas.GrupoContactos', 'personas/inc/grupo_dentro.html', grupos_de_dentro, orden=20),
    Tarjeta('personas.GrupoContactos', 'personas/inc/grupo_usa.html', lo_que_usa, orden=30),
    Tarjeta('personas.GrupoContactos', 'personas/inc/grupo_a_su_nombre.html', a_nombre_del_grupo, orden=40),
    # la de la persona, «Se va», no va aquí: la pone arriba su ficha (pagina_de_usuario), una sola vez
]
