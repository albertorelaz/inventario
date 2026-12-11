import django_filters as df
from django.db.models import Exists, OuterRef
from django.utils import timezone

from licencias.models import Licencia
from maquinas.models import Maquina
from nucleo.filtros import FiltroBase, oculto, si_no
from nucleo.models import Proveedor
from nucleo.tarjetas import retirados
from personas.models import Contacto, GrupoContactos

from .models import Aplicacion, Despliegue, Responde, Software, SoftwareInstalado


class AplicacionFiltro(FiltroBase):
    # las máquinas donde está desplegada y sus etiquetas, en una subconsulta (no repiten aplicaciones)
    BUSCAR_EN = ('nombre', 'descripcion', 'url', 'proveedor__nombre', 'despliegues__maquina__nombre',
                 'etiquetas__nombre')
    # los del «Relacionado» de una persona, un proveedor o un departamento
    OCULTOS = {'responsable': Contacto, 'responsable_funcional': Contacto, 'proveedor': Proveedor,
               'usada_por': GrupoContactos}
    INICIALES = ('responsable', 'responsable_funcional', 'proveedor')

    responsable = oculto('responsable', 'Responsable técnico')
    responsable_funcional = oculto('responsable_funcional', 'Responsable funcional')
    proveedor = oculto('proveedor', 'Proveedor o soporte')
    usada_por = oculto('usada_por', 'Usada por')

    class Meta:
        model = Aplicacion
        fields = ['q', 'estado', 'criticidad', 'alojamiento', 'etiquetas', 'depende_de', 'responsable',
                  'responsable_funcional', 'proveedor', 'usada_por']


def funciones():
    """Las funciones que ya se usan (sin repetir mayúsculas), para el desplegable del filtro."""
    return [(f, f) for f in Despliegue.funciones_usadas()]


class DespliegueFiltro(FiltroBase):
    BUSCAR_EN = ('aplicacion__nombre', 'maquina__nombre', 'funcion', 'notas')
    # los del «Relacionado» de una aplicación, una máquina o un software
    OCULTOS = {'aplicacion': Aplicacion, 'maquina': Maquina, 'sobre': Software}
    INICIALES = ('aplicacion', 'maquina', 'entorno', 'funcion', 'sobre')

    aplicacion = oculto('aplicacion', 'Aplicación')
    maquina = oculto('maquina', 'Máquina')
    sobre = oculto('sobre', 'Sobre')
    funcion = df.ChoiceFilter(choices=funciones, lookup_expr='iexact', label='Función')
    responde = df.ChoiceFilter(choices=Responde.choices, method='filtra_responde', label='¿Responde?')

    class Meta:
        model = Despliegue
        fields = ['q', 'entorno', 'funcion', 'responde', 'aplicacion', 'maquina', 'sobre']

    def filtra_responde(self, queryset, nombre, valores):
        """Sí / No / Sin datos (uno o varios), como la columna: en la misma consulta."""
        if not valores:
            return queryset
        if 'responde' not in queryset.query.annotations:
            queryset = queryset.con_responde()
        return queryset.filter(responde__in=valores)


def instalado():
    """El Exists de un programa del catálogo instalado en alguna máquina sin retirar (lo que se lee en una consulta
    de Software)."""
    en = SoftwareInstalado.objects.filter(software=OuterRef('pk'))
    q = retirados(Maquina)
    return Exists(en if q is None else en.exclude(maquina__in=Maquina.objects.filter(q)))


class SoftwareFiltro(FiltroBase):
    BUSCAR_EN = ('nombre', 'version', 'fabricante__nombre', 'etiquetas__nombre')
    OCULTOS = {'licencia': Licencia}

    licencia = oculto('licencia', 'Licencia')
    sin_soporte = si_no('Sin soporte', method='filtra_sin_soporte')
    instalado = si_no('Instalado', method='filtra_instalado')
    # lo que dio de alta la lectura SNMP (Sí) o una persona (No)
    automatico = si_no('Alta automática')

    class Meta:
        model = Software
        fields = ['q', 'fabricante', 'sin_soporte', 'instalado', 'automatico', 'etiquetas', 'licencia']

    def filtra_sin_soporte(self, queryset, nombre, valor):
        """Sí: su fin de soporte ya pasó; No: lo tiene (o no se sabe cuándo acaba)."""
        if valor is None:
            return queryset
        pasado = {'fin_soporte__lt': timezone.localdate()}
        return queryset.filter(**pasado) if valor else queryset.exclude(**pasado)

    def filtra_instalado(self, queryset, nombre, valor):
        """Sí: instalado en alguna máquina sin retirar; No: en ninguna (o solo en las retiradas)."""
        if valor is None:
            return queryset
        return queryset.filter(instalado() if valor else ~instalado())


class SoftwareInstaladoFiltro(FiltroBase):
    BUSCAR_EN = ('software__nombre', 'software__version', 'maquina__nombre')
    OCULTOS = {'software': Software, 'maquina': Maquina}
    INICIALES = ('software', 'maquina')

    software = oculto('software', 'Software')
    maquina = oculto('maquina', 'Máquina')
    origen = df.ChoiceFilter(choices=SoftwareInstalado._meta.get_field('origen').choices, label='Origen')

    class Meta:
        model = SoftwareInstalado
        fields = ['q', 'origen', 'software', 'maquina']
