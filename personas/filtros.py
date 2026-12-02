import django_filters as df
from django.http import QueryDict

from nucleo.filtros import FiltroBase, oculto, si_no
from nucleo.models import Proveedor
from ubicaciones.models import Ubicacion

from .models import Contacto, GrupoContactos

# el filtro Activo de la lista de personas: vacío, las que están
ACTIVO = (('si', 'Sí'), ('no', 'No'), ('todas', 'Todas'))


class ContactoFiltro(FiltroBase):
    # también su teléfono, sus grupos y sus etiquetas (en una subconsulta: no repiten personas)
    BUSCAR_EN = ('nombre', 'login', 'codigo', 'correo', 'telefono', 'cargo', 'descripcion', 'empresa__nombre',
                 'grupos__nombre', 'etiquetas__nombre')
    # las de un proveedor (su tarjeta «Relacionado» y la de «Contactos») y las que se sientan en una ubicación
    OCULTOS = {'empresa': Proveedor, 'ubicacion': Ubicacion}
    INICIALES = ('sede', 'tipo', 'empresa', 'ubicacion')

    # por defecto, solo las que están: con los años, las bajas llenarían la lista
    activo = df.ChoiceFilter(label='Activo', choices=ACTIVO, empty_label=None, method='filtra_activo')
    empresa = oculto('empresa', 'Empresa')
    ubicacion = oculto('ubicacion', 'Ubicación')
    # las que se van (ya no están o tienen una fecha de baja dentro de los días de aviso) y todavía tienen máquinas,
    # periféricos o licencias: el «Ver las N» de Inicio (personas/inicio.py)
    se_van = si_no('Se van con cosas', method='filtra_se_van')

    class Meta:
        model = Contacto
        fields = ['q', 'activo', 'sede', 'tipo', 'grupos', 'etiquetas', 'empresa', 'ubicacion', 'se_van']

    def __init__(self, data=None, *args, **kwargs):
        if not (data or {}).get('activo'):
            data = data.copy() if data is not None else QueryDict(mutable=True)
            data['activo'] = 'si'
        super().__init__(data, *args, **kwargs)

    def filtra_activo(self, queryset, nombre, valor):
        if valor == 'todas':
            return queryset
        return queryset.filter(Contacto.RETIRADOS) if valor == 'no' else queryset.exclude(Contacto.RETIRADOS)

    def filtra_se_van(self, queryset, nombre, valor):
        """Sí: las que se van con cosas (de lo que la cuenta puede ver); No: las demás."""
        from . import lo_suyo
        if valor is None:
            return queryset
        con_cosas = lo_suyo.con_cosas(Contacto.objects.filter(lo_suyo.se_van()), self.request)
        if valor:
            return queryset.filter(pk__in=con_cosas.values('pk'))
        return queryset.exclude(pk__in=con_cosas.values('pk'))


class GrupoContactosFiltro(FiltroBase):
    # la ruta: el nombre de los grupos que lo contienen («Informática / Sistemas»)
    BUSCAR_EN = ('nombre', 'descripcion', 'ruta', 'etiquetas__nombre')
    # los que dirige una persona (su tarjeta «Relacionado»)
    OCULTOS = {'responsable': Contacto}
    INICIALES = ('padre', 'responsable')

    responsable = oculto('responsable', 'Responsable')

    class Meta:
        model = GrupoContactos
        fields = ['q', 'padre', 'etiquetas', 'responsable']
