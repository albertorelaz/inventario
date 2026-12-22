from django import forms
from django.utils.html import format_html, format_html_join

from nucleo.formularios import FormularioBase

from .models import LEIDOS, Aplicacion, Despliegue, OrigenSoftware, Software, SoftwareInstalado


def solo_lo_escrito_a_mano(formulario, nombre):
    """El desplegable de software del campo nombre enseña el catálogo escrito a mano y el que la fila ya tiene, el que
    trae la URL (?software= desde la ficha de un software) o el que se ha enviado: lo que da de alta la lectura SNMP
    son miles. Es solo lo que se enseña, como en las etiquetas: se puede guardar cualquiera del catálogo."""
    from django.db.models import Q

    from nucleo.filtros import un_id
    campo = formulario.fields[nombre]
    valores = [getattr(formulario.instance, f'{nombre}_id', None), formulario.initial.get(nombre)]
    if formulario.is_bound:
        valores.append(formulario.data.get(formulario.add_prefix(nombre)))
    ids = [pk for v in valores if (pk := un_id(getattr(v, 'pk', v))) is not None]
    opciones = campo.iterator(campo)
    opciones.queryset = campo.queryset.filter(Q(automatico=False) | Q(pk__in=ids))
    campo.widget.choices = opciones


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
        self.fields['maquina'].queryset = self.fields['maquina'].queryset.order_by('nombre')
        largo = Despliegue._meta.get_field('funcion').max_length
        self.fields['funcion'].widget = TextoConSugerencias(Despliegue.funciones_usadas(), attrs={'maxlength': largo})
        solo_lo_escrito_a_mano(self, 'sobre')


class SoftwareFormulario(FormularioBase):
    class Meta:
        model = Software
        fields = ['nombre', 'version', 'fabricante', 'fin_soporte', 'licencia', 'etiquetas', 'comentarios']

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        # lo que dio de alta la lectura SNMP o una auditoría se reconoce por su nombre y su versión, tal cual: no se
        # cambian (lo demás, sí; con algo puesto ya no se quita del catálogo al quedarse sin máquinas). La ayuda, una
        # vez: van juntos
        if self.instance.pk and self.instance.automatico:
            self.fields['nombre'].disabled = self.fields['version'].disabled = True
            self.fields['nombre'].help_text = ('Lo dio de alta la lectura SNMP o una auditoría: el nombre y la '
                                               'versión son los que lee, y así lo reconoce en cada lectura. Para '
                                               'llamarlo de otra forma, escribe en el catálogo uno que case con lo '
                                               'leído.')


class SoftwareInstaladoFormulario(FormularioBase):
    class Meta:
        model = SoftwareInstalado
        fields = ['maquina', 'software', 'desde', 'comentarios']

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['maquina'].queryset = self.fields['maquina'].queryset.order_by('nombre')
        solo_lo_escrito_a_mano(self, 'software')
        # lo que apuntó la lectura SNMP o una auditoría (LEIDOS) es lo que se lee de esa máquina: no se cambia de
        # máquina ni de software (lo demás, sí; con comentarios, campos o notas, ya no se quita solo al dejar de verse).
        # La ayuda, una vez: van juntos
        if self.instance.pk and self.instance.origen in LEIDOS:
            self.fields['maquina'].disabled = self.fields['software'].disabled = True
            quien = 'la lectura SNMP' if self.instance.origen == OrigenSoftware.AUTOMATICO else 'una auditoría'
            self.fields['software'].help_text = (f'Lo apuntó {quien}: la máquina y el software son los que lee. Para '
                                                 'llamarlo de otra forma, escribe en el catálogo uno que case con lo '
                                                 'leído.')
