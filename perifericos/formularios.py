from django import forms
from django.db.models import Q
from django.urls import reverse

from maquinas.models import Modelo
from nucleo.formularios import FormularioBase
from nucleo.selector_icono import SelectorIcono
from ubicaciones.models import Sede, Ubicacion

from .models import Periferico, TipoPeriferico


class TipoPerifericoFormulario(FormularioBase):
    class Meta:
        model = TipoPeriferico
        fields = ['nombre', 'nombre_plural', 'icono_propio', 'orden', 'en_menu', 'se_presta', 'comentarios']
        widgets = {'icono_propio': SelectorIcono()}


class PerifericoFormulario(FormularioBase):
    GRUPOS = [
        ('Periférico', ['tipo', 'modelo', 'num_inventario', 'num_serie', 'estado']),
        ('Quién lo tiene', ['responsable', 'departamento', 'conectado_a']),
        ('Dónde está', ['sede', 'ubicacion']),
        ('Compra y garantía', ['proveedor', 'fecha_compra', 'fin_garantia', 'ultima_verificacion', 'fecha_baja']),
        ('Etiquetas y comentarios', ['etiquetas', 'comentarios']),
    ]
    CREAR_CON = {'ubicacion': {'sede': 'sede'}}     # la ubicación nueva, en la sede elegida

    # auxiliar de la ubicación: no se guarda; solo deja en el desplegable las ubicaciones de esa sede
    sede = forms.ModelChoiceField(Sede.objects.all(), required=False, label='Sede',
                                  help_text='Para elegir la ubicación entre las suyas: no se guarda (la sede es la de '
                                            'su ubicación).')

    class Meta:
        model = Periferico
        fields = ['tipo', 'modelo', 'num_inventario', 'num_serie', 'estado', 'responsable', 'departamento',
                  'conectado_a', 'ubicacion', 'proveedor', 'fecha_compra', 'fin_garantia', 'ultima_verificacion',
                  'fecha_baja', 'etiquetas', 'comentarios']

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['modelo'].queryset = Modelo.objects.select_related('fabricante').order_by('fabricante__nombre', 'nombre')
        # del que ya tiene: sin las personas que ya no están (FormularioBase._sin_retirados)
        self.fields['responsable'].queryset = self.fields['responsable'].queryset.order_by('login', 'nombre')
        # las máquinas por su nombre (sin las retiradas en cuanto Maquina.RETIRADOS exista: FormularioBase)
        self.fields['conectado_a'].queryset = self.fields['conectado_a'].queryset.order_by('nombre')
        self._la_sede()

    def sede_elegida(self):
        """El id de la sede del formulario: la enviada, la inicial (?sede= de la lista) o la de su ubicación. None si
        no hay ninguna."""
        if self.is_bound:
            valor = self.data.get(self.add_prefix('sede'))
        elif 'sede' in self.initial:
            valor = self.initial['sede']
        else:
            ubicacion = self._valor_inicial('ubicacion')
            ubicacion = getattr(ubicacion, 'pk', ubicacion)
            valor = (Ubicacion.objects.filter(pk=ubicacion).values_list('sede_id', flat=True).first()
                     if str(ubicacion or '').isdigit() else None)
        valor = getattr(valor, 'pk', valor)
        return int(valor) if str(valor or '').isdigit() else None

    def _la_sede(self):
        """La sede, sin las retiradas (salvo la de su ubicación, si lo está), con la de su ubicación como valor
        inicial. Al cambiarla, htmx vuelve a pedir el desplegable de ubicaciones con solo las de esa sede (la vista
        ubicaciones_de_la_sede). Sin sede, salen todas, «Sede · ruta»."""
        campo, sede = self.fields['sede'], self.sede_elegida()
        if sede is not None and not self.is_bound:
            self.initial.setdefault('sede', sede)
        campo.queryset = Sede.objects.filter(~Sede.RETIRADOS | Q(pk=sede or 0))
        ubicacion = self.fields['ubicacion']
        if sede is not None:
            # solo lo que se enseña: lo que llega lo comprueba clean() (de esa sede)
            ubicacion.label_from_instance = str
            opciones = ubicacion.iterator(ubicacion)
            opciones.queryset = ubicacion.queryset.filter(sede_id=sede)
            ubicacion.widget.choices = opciones
        campo.widget.attrs.update({
            'hx-get': reverse('perifericos:ubicaciones_de_la_sede'), 'hx-trigger': 'change',
            'hx-target': f'#{self["ubicacion"].auto_id}', 'hx-swap': 'outerHTML',
            'hx-include': f'[name="{self.add_prefix("ubicacion")}"]',
            'hx-vals': self.hx_vals(**({'periferico': self.instance.pk} if self.instance.pk else {})),
        })

    def clean(self):
        datos = super().clean()
        sede, ubicacion = datos.get('sede'), datos.get('ubicacion')
        if sede is not None and ubicacion is not None and ubicacion.sede_id != sede.pk:
            self.add_error('ubicacion', f'Esa ubicación no es de la sede «{sede}».')
        return datos
