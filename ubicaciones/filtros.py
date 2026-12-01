from nucleo.filtros import FiltroBase, oculto, si_no
from personas.models import Contacto

from .models import Sede, TipoUbicacion, Ubicacion


class TipoUbicacionFiltro(FiltroBase):
    BUSCAR_EN = ('nombre', 'comentarios')

    class Meta:
        model = TipoUbicacion
        fields = ['q']


class SedeFiltro(FiltroBase):
    BUSCAR_EN = ('nombre', 'codigo', 'direccion')
    # las que lleva una persona (su tarjeta «Relacionado»)
    OCULTOS = {'responsable': Contacto}
    INICIALES = ('responsable',)

    responsable = oculto('responsable', 'Responsable')

    class Meta:
        model = Sede
        fields = ['q', 'estado', 'etiquetas', 'responsable']


class UbicacionFiltro(FiltroBase):
    OCULTOS = {'responsable': Contacto}
    INICIALES = ('sede', 'padre', 'tipo', 'responsable')

    responsable = oculto('responsable', 'Responsable')
    en_mapa = si_no('En el mapa')

    class Meta:
        model = Ubicacion
        fields = ['q', 'sede', 'padre', 'tipo', 'estado', 'en_mapa', 'etiquetas', 'responsable']
