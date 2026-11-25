from collections import Counter

from django import forms
from django.db.models import Q
from django.utils.html import format_html

from nucleo.formularios import FormularioBase
from red.models import DireccionIP

from .models import MAC, SECCIONES, Acceso, CategoriaMaquina, Cluster, Fabricante, Maquina, Modelo, TipoMaquina


# los avisos de un tipo que no casa con la categoría (MaquinaFormulario.avisos): solo si la categoría tiene al menos
# estas máquinas, todas del otro tipo
MIN_PARA_AVISAR = 3
EN_PLURAL = {'fisica': 'equipos físicos', 'virtual': 'máquinas virtuales'}


class MaquinaFormulario(FormularioBase):
    """
    La categoría, según desde dónde se abre (seccion: la de las categorías de máquinas de usuario, servidores o
    dispositivos del menú; la vista la saca de la categoría de la lista desde la que se pulsó «Añadir»): solo las de
    esa sección, con un enlace a todas. Sin sección (desde «Todo el inventario», al editar), todas, agrupadas por
    sección. La sección viaja en un campo oculto y se comprueba al guardar: una categoría de otra sección no vale,
    salvo la que la máquina ya tenía.
    """
    # texto y no lista de opciones: una sección que no existe es como ninguna (no un error que no se ve, en un oculto)
    seccion = forms.CharField(required=False, max_length=20, widget=forms.HiddenInput)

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

    def __init__(self, *args, seccion=None, url_todas=None, **kwargs):
        super().__init__(*args, **kwargs)
        self._categorias(seccion, url_todas)
        self.fields['host'].queryset = Maquina.objects.filter(tipo='fisica').order_by('nombre')
        self.fields['modelo'].queryset = Modelo.objects.select_related('fabricante')
        self.fields['software'].widget.attrs['rows'] = 3
        if self.instance.pk:
            self.fields['ip_principal'].queryset = DireccionIP.objects.filter(maquina=self.instance)
        else:
            self.fields['ip_principal'].queryset = DireccionIP.objects.none()
            self.fields['ip_principal'].help_text = 'Se elige después de añadirle IPs.'

    def _categorias(self, seccion, url_todas):
        campo = self.fields['categoria']
        if self.is_bound:          # al guardar, la que viene en el formulario (la comprueba la base: no se fía)
            seccion = self.data.get(self.add_prefix('seccion')) or None
        self.seccion = seccion if seccion in SECCIONES else None
        self.initial['seccion'] = self.seccion or ''
        todas = CategoriaMaquina.objects.order_by('nombre')
        if self.seccion:
            # las de la sección y la que ya tenía (al editar, aunque sea de otra)
            actual = self.instance.categoria_id if self.instance.pk else None
            campo.queryset = todas.filter(Q(tipo=self.seccion) | Q(pk=actual))
            nombre = SECCIONES[self.seccion]
            campo.error_messages['invalid_choice'] = f'Esa categoría no es de «{nombre}».'
            campo.help_text = (format_html('Las de «{}». <a href="{}">Ver todas las categorías</a>', nombre, url_todas)
                               if url_todas else f'Las de «{nombre}».')
            return
        campo.queryset = todas
        grupos = [(SECCIONES[tipo], [(c.pk, c.nombre) for c in todas if c.tipo == tipo]) for tipo in SECCIONES]
        campo.widget.choices = [('', campo.empty_label), *(g for g in grupos if g[1])]

    def avisos(self):
        """Lo que se guarda pero conviene mirar: el tipo (física o virtual) que no es el de todas las demás máquinas de
        su categoría (una VDI física). Solo avisa: una categoría no dice de qué tipo son sus máquinas, y hay de las dos
        (servidores físicos y virtuales)."""
        m = self.instance
        if not m.categoria_id:
            return []
        tipos = Counter(Maquina.objects.filter(categoria_id=m.categoria_id).exclude(pk=m.pk)
                        .values_list('tipo', flat=True))
        if len(tipos) != 1 or m.tipo in tipos:
            return []
        (otro, n), = tipos.items()
        if n < MIN_PARA_AVISAR:
            return []
        return [f'Las otras {n} máquinas de la categoría «{m.categoria}» son {EN_PLURAL[otro]} y esta es '
                f'{TipoMaquina(m.tipo).label.lower()}: comprueba el tipo o la categoría.']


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
