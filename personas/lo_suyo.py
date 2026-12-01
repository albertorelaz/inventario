"""
Lo que tiene una persona y lo que está a su cargo: lo que hay que recoger o pasar a otro cuando se va.

- TIENE: lo que tiene y hay que recoger. Las máquinas de las que es responsable y los periféricos, sin lo retirado, los
  préstamos sin devolver, las líneas móviles que no están de baja y las licencias que sigue teniendo después de su
  Fecha de baja (las vigentes; las liberadas con esa fecha ya no cuentan).
- de(persona, peticion): lo que tiene, [Cosa(clave, texto, n, url, primeras)], solo con lo que la cuenta puede ver.
- con_cosas(qs, peticion): las personas de qs que tienen algo, con n_<clave> anotado (una subconsulta por cosa, en la
  misma consulta).
- se_van(hoy=None): el Q de las personas que se van: ya no están o tienen una Fecha de baja ya pasada o dentro de los
  días de aviso de Ajustes.
- responsable_de(persona, peticion): de lo que es responsable (aplicaciones, licencias, certificados, sedes,
  ubicaciones y grupos): no hay que recogerlo, pero sí cambiar el responsable.
- licencias_que_sigue(persona): las asignaciones de licencias que «Liberar sus licencias» termina.
"""
from dataclasses import dataclass, field
from datetime import date, timedelta

from django.apps import apps
from django.db.models import DateField, OuterRef, Q, Value
from django.db.models.functions import Coalesce
from django.utils import timezone

from nucleo.ficha import url_de
from nucleo.tarjetas import TOPE, cuenta, puede_ver, sin_retirados


@dataclass(frozen=True)
class Cosa:
    clave: str
    texto: str
    n: int
    url: str | None             # su lista ya filtrada
    primeras: list = field(default_factory=list)    # las TOPE primeras (para de(); responsable_de() también)


def _sin_retirar(qs, baja):
    return sin_retirados(qs)


def _por_devolver(qs, baja):
    return qs.por_devolver()


def _vivas(qs, baja):
    return qs.vivas()


def _las_que_sigue(qs, baja):
    """Las asignaciones vigentes que no terminan en su fecha de baja o antes: las que ya se liberaron con esa
    fecha no cuentan aunque todavía no haya llegado. baja es la fecha de baja (un Value o un OuterRef; vacía, cuentan
    todas las vigentes)."""
    return qs.vigentes().filter(Q(hasta__isnull=True) | Q(hasta__gt=Coalesce(baja, Value(date.min))))


@dataclass(frozen=True)
class Tiene:
    clave: str
    texto: str
    modelo_de: str              # 'app.Modelo'
    campo: str                  # su campo hacia la persona (también el filtro de su lista)
    sigue: object               # sigue(qs, baja) -> lo que todavía tiene
    mas_url: str = ''           # lo que va detrás en el enlace a su lista

    @property
    def modelo(self):
        return apps.get_model(self.modelo_de)

    def puede(self, peticion):
        return puede_ver(peticion, self.modelo)

    def qs(self, persona):
        baja = Value(persona.fecha_baja, output_field=DateField())
        return self.sigue(self.modelo.objects.filter(**{self.campo: persona}), baja)

    def subconsulta(self):
        return self.sigue(self.modelo.objects.filter(**{self.campo: OuterRef('pk')}), OuterRef('fecha_baja'))

    def url(self, persona):
        """Su lista con lo de la persona."""
        return f'{url_de(self.modelo, "lista")}?{self.campo}={persona.pk}{self.mas_url}'


TIENE = (
    # sin retirar es lo que enseñan las listas de máquinas por defecto; la de periféricos enseña
    # también los retirados
    Tiene('maquinas', 'Máquinas', 'maquinas.Maquina', 'responsable', _sin_retirar),
    Tiene('perifericos', 'Periféricos', 'perifericos.Periferico', 'responsable', _sin_retirar),
    # los préstamos sin devolver (en curso o vencidos) y las líneas que no están de baja: la lista de líneas, sin
    # estado, ya deja fuera las de baja
    Tiene('prestamos', 'Préstamos', 'prestamos.Prestamo', 'persona', _por_devolver, '&estado=por_devolver'),
    Tiene('lineas_moviles', 'Líneas móviles', 'prestamos.LineaMovil', 'persona', _vivas),
    Tiene('licencias', 'Licencias', 'licencias.AsignacionLicencia', 'contacto', _las_que_sigue,
          '&vigencia=vigentes'),
)


def visibles(peticion):
    """Lo de TIENE que la cuenta puede ver."""
    return [t for t in TIENE if t.puede(peticion)]


def de(persona, peticion):
    """Lo que tiene la persona y hay que recoger: una Cosa por cada tipo del que tiene algo, con las TOPE primeras.
    Dos consultas por cada una (una si no tiene nada de ese tipo)."""
    salida = []
    for t in visibles(peticion):
        qs = t.qs(persona)
        n = qs.count()
        if n:
            primeras = list(qs.select_related(*t.modelo.RELACIONADOS)[:TOPE])
            salida.append(Cosa(t.clave, t.texto, n, t.url(persona), primeras))
    return salida


def con_cosas(qs, peticion):
    """Las personas de qs que tienen algo de lo que la cuenta puede ver, con n_<clave> anotado para cada cosa
    visible (en la misma consulta)."""
    que = visibles(peticion)
    if not que:
        return qs.none()
    qs = qs.annotate(**{f'n_{t.clave}': cuenta(t.subconsulta()) for t in que})
    alguna = Q()
    for t in que:
        alguna |= Q(**{f'n_{t.clave}__gt': 0})
    return qs.filter(alguna)


def se_van(hoy=None):
    """Las personas que se van: las que ya no están (Activo = No) y las que tienen una Fecha de baja ya pasada o
    dentro de los días de aviso de Ajustes."""
    from nucleo.caducidad import dias_aviso
    hoy = hoy or timezone.localdate()
    return Q(activo=False) | Q(fecha_baja__lte=hoy + timedelta(days=dias_aviso()))


def licencias_que_sigue(persona):
    """Las asignaciones de licencias que la persona sigue teniendo después de su fecha de baja: las que «Liberar sus
    licencias» termina."""
    return _las_que_sigue(persona.asignaciones_licencia.all(), Value(persona.fecha_baja, output_field=DateField()))


# (modelo, su campo de responsable, el related_name en la persona, el texto)
A_SU_CARGO = (
    ('aplicaciones.Aplicacion', 'responsable', 'aplicaciones', 'Aplicaciones (responsable técnico)'),
    ('aplicaciones.Aplicacion', 'responsable_funcional', 'aplicaciones_funcional',
     'Aplicaciones (responsable funcional)'),
    ('licencias.Licencia', 'responsable', 'licencias_a_cargo', 'Licencias'),
    ('certificados.Certificado', 'responsable', 'certificados_a_cargo', 'Certificados'),
    ('ubicaciones.Sede', 'responsable', 'sedes_a_cargo', 'Sedes'),
    ('ubicaciones.Ubicacion', 'responsable', 'ubicaciones_a_cargo', 'Ubicaciones'),
    ('personas.GrupoContactos', 'responsable', 'grupos_a_cargo', 'Grupos de personas'),
)


def responsable_de(persona, peticion):
    """De lo que es responsable, sin lo retirado: una Cosa por tipo del que es responsable de algo, con las TOPE
    primeras y el enlace a su lista filtrada por el responsable. Solo lo que la cuenta puede ver."""
    salida = []
    for modelo_de, campo, relacion, texto in A_SU_CARGO:
        modelo = apps.get_model(modelo_de)
        if not puede_ver(peticion, modelo):
            continue
        qs = sin_retirados(getattr(persona, relacion).all())
        n = qs.count()
        if n:
            salida.append(Cosa(relacion, texto, n, f'{url_de(modelo, "lista")}?{campo}={persona.pk}',
                               list(qs.select_related(*modelo.RELACIONADOS)[:TOPE])))
    return salida
