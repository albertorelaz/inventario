from nucleo.formularios import FormularioBase

from .models import AsignacionLicencia, Licencia


class LicenciaFormulario(FormularioBase):
    GRUPOS = [
        ('Licencia', ['producto', 'fabricante', 'tipo', 'puestos', 'para_la_aplicacion', 'retirada']),
        ('Contrato y fechas', ['proveedor', 'contrato', 'inicio', 'caducidad', 'se_renueva_sola', 'importe_anual',
                               'periodicidad']),
        ('Quién la lleva y dónde está la clave', ['responsable', 'departamento', 'donde_clave', 'documentacion',
                                                  'etiquetas']),
        ('Comentarios', ['comentarios']),
    ]

    class Meta:
        model = Licencia
        fields = ['producto', 'fabricante', 'tipo', 'puestos', 'para_la_aplicacion', 'retirada', 'proveedor',
                  'contrato', 'inicio', 'caducidad', 'se_renueva_sola', 'importe_anual', 'periodicidad', 'responsable',
                  'departamento', 'donde_clave', 'documentacion', 'etiquetas', 'comentarios']

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        # partiendo del que ya tiene: sin las personas que ya no están (FormularioBase._sin_retirados), salvo la suya
        self.fields['responsable'].queryset = self.fields['responsable'].queryset.order_by('nombre')
        self.fields['para_la_aplicacion'].queryset = self.fields['para_la_aplicacion'].queryset.order_by('nombre')


class AsignacionLicenciaFormulario(FormularioBase):
    GRUPOS = [
        ('Licencia', ['licencia', 'desde', 'hasta']),
        ('Asignada a (una persona o una máquina)', ['contacto', 'maquina']),
        ('Notas', ['notas', 'comentarios']),
    ]

    class Meta:
        model = AsignacionLicencia
        fields = ['licencia', 'desde', 'hasta', 'contacto', 'maquina', 'notas', 'comentarios']

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['licencia'].queryset = Licencia.objects.order_by('producto')
        # partiendo del que ya tienen: sin lo que ya no está (FormularioBase._sin_retirados), salvo lo suyo
        self.fields['contacto'].queryset = self.fields['contacto'].queryset.order_by('login', 'nombre')
        self.fields['maquina'].queryset = self.fields['maquina'].queryset.select_related('categoria').order_by('nombre')
