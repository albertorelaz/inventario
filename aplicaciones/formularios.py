from django import forms
from django.utils.html import format_html, format_html_join

from maquinas.models import Maquina
from nucleo.formularios import FormularioBase

from .models import Aplicacion, Despliegue, Software, SoftwareInstalado


class TextoConSugerencias(forms.TextInput):
    """Texto libre que, al escribir, sugiere los valores que ya se usan (con un <datalist> del navegador): así no
    acaban «Base de datos» y «BBDD» para lo mismo. Se puede escribir otro."""

    def __init__(self, sugerencias=(), attrs=None):
        super().__init__(attrs)
        self.sugerencias = list(sugerencias)

    def render(self, name, value, attrs=None, renderer=None):
        attrs = dict(attrs or {})
        lista = f'{attrs.get("id") or name}-sugerencias'
        attrs.update(list=lista, autocomplete='off')
        opciones = format_html_join('', '<option value="{}"></option>', ((s,) for s in self.sugerencias))
        return super().render(name, value, attrs, renderer) + format_html('<datalist id="{}">{}</datalist>', lista,
                                                                          opciones)


class AplicacionFormulario(FormularioBase):
    GRUPOS = [
        ('Aplicación', ['nombre', 'estado', 'criticidad', 'alojamiento', 'descripcion', 'url']),
        ('Quién y dónde se documenta', ['responsable', 'responsable_funcional', 'proveedor', 'documentacion']),
        ('Relaciones', ['depende_de', 'usada_por', 'etiquetas']),
        ('Comentarios', ['comentarios']),
    ]

    class Meta:
        model = Aplicacion
        fields = ['nombre', 'estado', 'criticidad', 'alojamiento', 'descripcion', 'url', 'responsable',
                  'responsable_funcional', 'proveedor', 'documentacion', 'depende_de', 'usada_por', 'etiquetas',
                  'comentarios']

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        if self.instance.pk:
            self.fields['depende_de'].queryset = Aplicacion.objects.exclude(pk=self.instance.pk)


class DespliegueFormulario(FormularioBase):
    class Meta:
        model = Despliegue
        fields = ['aplicacion', 'maquina', 'entorno', 'funcion', 'sobre', 'puerto', 'notas', 'comentarios']

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['maquina'].queryset = Maquina.objects.order_by('nombre')
        largo = Despliegue._meta.get_field('funcion').max_length
        self.fields['funcion'].widget = TextoConSugerencias(Despliegue.funciones_usadas(), attrs={'maxlength': largo})


class SoftwareFormulario(FormularioBase):
    class Meta:
        model = Software
        fields = ['nombre', 'version', 'fabricante', 'fin_soporte', 'licencia', 'etiquetas', 'comentarios']


class SoftwareInstaladoFormulario(FormularioBase):
    class Meta:
        model = SoftwareInstalado
        fields = ['maquina', 'software', 'desde', 'comentarios']

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['maquina'].queryset = Maquina.objects.order_by('nombre')
