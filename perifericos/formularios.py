from maquinas.models import Modelo
from nucleo.formularios import FormularioBase

from .models import Periferico


class PerifericoFormulario(FormularioBase):
    GRUPOS = [
        ('Periférico', ['tipo', 'modelo', 'num_inventario', 'num_serie', 'estado', 'conexiones']),
        ('Pantalla', ['pulgadas', 'resolucion'], 'monitor'),
        ('Quién lo usa y dónde está', ['usuario', 'ubicacion']),
        ('Compra y garantía', ['fecha_compra', 'fin_garantia']),
        ('Etiquetas y comentarios', ['etiquetas', 'comentarios']),
    ]

    class Meta:
        model = Periferico
        fields = ['tipo', 'modelo', 'num_inventario', 'num_serie', 'estado', 'conexiones', 'pulgadas', 'resolucion',
                  'usuario', 'ubicacion', 'fecha_compra', 'fin_garantia', 'etiquetas', 'comentarios']

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['modelo'].queryset = Modelo.objects.select_related('fabricante').order_by('fabricante__nombre', 'nombre')
        # del que ya tiene: sin las personas que ya no están (FormularioBase._sin_retirados)
        self.fields['usuario'].queryset = self.fields['usuario'].queryset.order_by('login', 'nombre')
