import django_filters as df
from django.http import QueryDict

from maquinas.models import Maquina
from nucleo.filtros import FiltroBase, oculto
from nucleo.models import Proveedor
from ubicaciones.models import Ubicacion

from .models import Asignacion, Contacto, GrupoContactos, RolContacto

# el filtro Activo de la lista de personas: vacío, las que están
ACTIVO = (('si', 'Sí'), ('no', 'No'), ('todas', 'Todas'))


class ContactoFiltro(FiltroBase):
    BUSCAR_EN = ('nombre', 'login', 'codigo', 'correo', 'cargo', 'descripcion')
    # las de un proveedor (su tarjeta «Relacionado» y la de «Contactos») y las que se sientan en una ubicación
    OCULTOS = {'empresa': Proveedor, 'ubicacion': Ubicacion}
    INICIALES = ('sede', 'tipo', 'empresa', 'ubicacion')

    # por defecto, solo las que están: con los años, las bajas llenarían la lista
    activo = df.ChoiceFilter(label='Activo', choices=ACTIVO, empty_label=None, method='filtra_activo')
    empresa = oculto('empresa', 'Empresa')
    ubicacion = oculto('ubicacion', 'Ubicación')

    class Meta:
        model = Contacto
        fields = ['q', 'activo', 'sede', 'tipo', 'grupos', 'etiquetas', 'empresa', 'ubicacion']

    def __init__(self, data=None, *args, **kwargs):
        if not (data or {}).get('activo'):
            data = data.copy() if data is not None else QueryDict(mutable=True)
            data['activo'] = 'si'
        super().__init__(data, *args, **kwargs)

    def filtra_activo(self, queryset, nombre, valor):
        if valor == 'todas':
            return queryset
        return queryset.filter(Contacto.RETIRADOS) if valor == 'no' else queryset.exclude(Contacto.RETIRADOS)


class GrupoContactosFiltro(FiltroBase):
    BUSCAR_EN = ('nombre', 'descripcion')
    # los que dirige una persona (su tarjeta «Relacionado»)
    OCULTOS = {'responsable': Contacto}
    INICIALES = ('padre', 'responsable')

    responsable = oculto('responsable', 'Responsable')

    class Meta:
        model = GrupoContactos
        fields = ['q', 'padre', 'etiquetas', 'responsable']


class RolContactoFiltro(FiltroBase):
    class Meta:
        model = RolContacto
        fields = ['q']


class AsignacionFiltro(FiltroBase):
    BUSCAR_EN = ('contacto__nombre', 'contacto__login', 'maquina__nombre')
    OCULTOS = {'maquina': Maquina, 'contacto': Contacto}
    INICIALES = ('maquina', 'contacto', 'rol')

    maquina = oculto('maquina', 'Máquina')
    contacto = oculto('contacto', 'Contacto')

    class Meta:
        model = Asignacion
        fields = ['q', 'rol', 'prioridad', 'maquina', 'contacto']
