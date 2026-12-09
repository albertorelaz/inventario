import django_filters as df

from aplicaciones.models import Aplicacion
from maquinas.models import Fabricante, Maquina
from nucleo.caducidad import filtra_situacion, situaciones
from nucleo.filtros import FiltroBase, oculto, si_no
from nucleo.models import Proveedor
from personas.models import Contacto, GrupoContactos

from .models import AsignacionLicencia, Licencia


class LicenciaFiltro(FiltroBase):
    # dónde está la clave, no: no se busca por lo que lleva a un secreto
    BUSCAR_EN = ('producto', 'proveedor__nombre', 'fabricante__nombre', 'contrato', 'comentarios', 'etiquetas__nombre')
    # los del «Relacionado» de una persona, un proveedor, un departamento o una aplicación
    OCULTOS = {'responsable': Contacto, 'proveedor': Proveedor, 'departamento': GrupoContactos,
               'para_la_aplicacion': Aplicacion}
    INICIALES = ('responsable', 'proveedor', 'departamento', 'para_la_aplicacion')

    # las opciones, al pintar la página (no al cargar el módulo): su texto dice los días de aviso de ese momento
    situacion = df.ChoiceFilter(label='Estado', choices=lambda: situaciones(Licencia), method='por_situacion',
                                empty_label='Todos')
    fabricante = df.ModelChoiceFilter(label='Fabricante', empty_label='Todos',
                                      queryset=lambda request: Fabricante.objects.filter(licencias__isnull=False).distinct())
    se_renueva_sola = si_no('Se renueva sola')
    responsable = oculto('responsable', 'Responsable')
    proveedor = oculto('proveedor', 'Proveedor')
    departamento = oculto('departamento', 'Departamento')
    para_la_aplicacion = oculto('para_la_aplicacion', 'Para la aplicación')

    class Meta:
        model = Licencia
        fields = ['q', 'situacion', 'tipo', 'periodicidad', 'se_renueva_sola', 'fabricante', 'etiquetas',
                  'responsable', 'proveedor', 'departamento', 'para_la_aplicacion']

    def por_situacion(self, queryset, nombre, valores):
        return filtra_situacion(queryset, valores, Licencia.CAMPO_BAJA)


class AsignacionLicenciaFiltro(FiltroBase):
    BUSCAR_EN = ('licencia__producto', 'contacto__nombre', 'contacto__login', 'maquina__nombre', 'notas')
    OCULTOS = {'licencia': Licencia, 'contacto': Contacto, 'maquina': Maquina}
    INICIALES = ('licencia', 'contacto', 'maquina')

    # «usuario»: el valor de siempre en los enlaces (lo que se ve es «Personas»)
    destino = df.ChoiceFilter(label='Asignada a', choices=[('usuario', 'Personas'), ('maquina', 'Máquinas')],
                              method='por_destino', empty_label='Personas y máquinas')
    vigencia = df.ChoiceFilter(label='Vigencia', choices=[('vigentes', 'Vigentes'), ('terminadas', 'Terminadas')],
                               method='por_vigencia', empty_label='Todas')
    licencia = oculto('licencia', 'Licencia')
    contacto = oculto('contacto', 'Persona')
    maquina = oculto('maquina', 'Máquina')

    class Meta:
        model = AsignacionLicencia
        fields = ['q', 'destino', 'vigencia', 'licencia', 'contacto', 'maquina']

    def por_vigencia(self, queryset, nombre, valor):
        """Vigentes (Hasta vacía o posterior a hoy: ocupan puesto) o terminadas."""
        if valor == 'vigentes':
            return queryset.vigentes()
        if valor == 'terminadas':
            return queryset.terminadas()
        return queryset

    def por_destino(self, queryset, nombre, valor):
        if valor == 'usuario':
            return queryset.filter(contacto__isnull=False)
        if valor == 'maquina':
            return queryset.filter(maquina__isnull=False)
        return queryset
