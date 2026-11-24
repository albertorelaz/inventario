from nucleo.formularios import FormularioBase
from red.models import DireccionIP

from .models import MAC, Acceso, CategoriaMaquina, Cluster, Fabricante, Maquina, Modelo


class MaquinaFormulario(FormularioBase):
    GRUPOS = [
        ('Datos generales', ['tipo', 'nombre', 'estado', 'categoria', 'descripcion', 'criticidad', 'sistema_operativo',
                             'cluster', 'ip_principal', 'etiquetas']),
        ('Equipo físico', ['sede', 'ubicacion', 'modelo', 'num_serie', 'num_inventario', 'fecha_compra', 'fin_garantia',
                           'ram_gb', 'disco_gb'], 'fisica'),
        ('Máquina virtual', ['host', 'vcpus', 'memoria_mb', 'disco_mb'], 'virtual'),
        ('Software y administración', ['software', 'almacenamiento', 'usuario_admin', 'credenciales_ok',
                                       'excluir_descubrimiento']),
        ('Comentarios', ['comentarios']),
    ]

    class Meta:
        model = Maquina
        fields = ['tipo', 'nombre', 'estado', 'categoria', 'descripcion', 'criticidad', 'sistema_operativo', 'cluster',
                  'ip_principal', 'sede', 'ubicacion', 'modelo', 'num_serie', 'num_inventario', 'fecha_compra',
                  'fin_garantia', 'ram_gb', 'disco_gb', 'host', 'vcpus', 'memoria_mb', 'disco_mb', 'usuario_admin',
                  'software', 'almacenamiento', 'credenciales_ok', 'excluir_descubrimiento', 'etiquetas', 'comentarios']

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['host'].queryset = Maquina.objects.filter(tipo='fisica').order_by('nombre')
        self.fields['modelo'].queryset = Modelo.objects.select_related('fabricante')
        self.fields['software'].widget.attrs['rows'] = 3
        if self.instance.pk:
            self.fields['ip_principal'].queryset = DireccionIP.objects.filter(maquina=self.instance)
        else:
            self.fields['ip_principal'].queryset = DireccionIP.objects.none()
            self.fields['ip_principal'].help_text = 'Se elige después de añadirle IPs.'


class MACFormulario(FormularioBase):
    class Meta:
        model = MAC
        fields = ['direccion', 'maquina', 'descripcion', 'comentarios']
        help_texts = {'direccion': 'Como quieras: AA:BB:CC:00:11:22, aa-bb-cc-00-11-22, aabb.cc00.1122...',
                      'descripcion': 'Si la máquina tiene varias tarjetas, cuál es (eth1, iLO, wifi...).'}


class ClusterFormulario(FormularioBase):
    class Meta:
        model = Cluster
        fields = ['nombre', 'plataforma', 'estado', 'sede', 'comentarios']


class CategoriaMaquinaFormulario(FormularioBase):
    class Meta:
        model = CategoriaMaquina
        fields = ['nombre', 'tipo', 'icono_propio', 'descripcion', 'comentarios']


class FabricanteFormulario(FormularioBase):
    class Meta:
        model = Fabricante
        fields = ['nombre', 'comentarios']


class ModeloFormulario(FormularioBase):
    class Meta:
        model = Modelo
        fields = ['fabricante', 'nombre', 'part_number', 'comentarios']




class AccesoFormulario(FormularioBase):
    class Meta:
        model = Acceso
        fields = ['maquina', 'tipo', 'direccion', 'ip', 'descripcion', 'comentarios']

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['maquina'].queryset = Maquina.objects.order_by('nombre')
        self.fields['ip'].queryset = DireccionIP.objects.filter(maquina__isnull=False).select_related('maquina')
