from maquinas.models import Modelo
from nucleo.filtros import FiltroBase, oculto, si_no
from personas.models import Contacto
from ubicaciones.models import Ubicacion

from .models import Periferico


class PerifericoFiltro(FiltroBase):
    BUSCAR_EN = ('num_inventario', 'num_serie', 'resolucion', 'modelo__nombre', 'modelo__fabricante__nombre',
                 'usuario__nombre', 'usuario__login', 'comentarios')
    OCULTOS = {'usuario': Contacto, 'ubicacion': Ubicacion, 'modelo': Modelo}
    INICIALES = ('tipo', 'usuario', 'ubicacion', 'modelo')

    sin_usuario = si_no('Sin usuario', field_name='usuario', lookup_expr='isnull')
    usuario = oculto('usuario', 'Usuario')
    ubicacion = oculto('ubicacion', 'Ubicación')
    modelo = oculto('modelo', 'Modelo')

    class Meta:
        model = Periferico
        fields = ['q', 'tipo', 'estado', 'sin_usuario', 'etiquetas', 'usuario', 'ubicacion', 'modelo']
