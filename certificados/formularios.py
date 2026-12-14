from django import forms
from django.core.validators import MaxLengthValidator

from nucleo.formularios import FormularioBase

from .models import Certificado


class CertificadoAnterior(forms.ModelChoiceField):
    """Sustituye a: el nombre y la caducidad (las renovaciones de un certificado se llaman igual)."""

    def label_from_instance(self, obj):
        return f'{obj.nombre_comun} (caduca el {obj.caducidad:%d/%m/%Y})'


class CertificadoFormulario(FormularioBase):
    GRUPOS = [
        ('Certificado', ['nombre_comun', 'otros_nombres', 'tipo', 'emisor', 'retirado']),
        ('Validez y renovación', ['inicio', 'caducidad', 'renovacion', 'sustituye_a', 'num_serie', 'huella']),
        ('Dónde está', ['maquinas', 'aplicaciones', 'donde_clave']),
        ('Contrato y quién lo lleva', ['proveedor', 'contrato', 'importe_anual', 'responsable', 'documentacion', 'etiquetas']),
        ('Comentarios', ['comentarios']),
    ]
    SIN_CREAR = ('sustituye_a',)        # el que este renueva ya existe

    class Meta:
        model = Certificado
        fields = ['nombre_comun', 'otros_nombres', 'tipo', 'emisor', 'retirado', 'inicio', 'caducidad', 'renovacion',
                  'sustituye_a', 'num_serie', 'huella', 'maquinas', 'aplicaciones', 'donde_clave', 'proveedor',
                  'contrato', 'importe_anual', 'responsable', 'documentacion', 'etiquetas', 'comentarios']
        field_classes = {'sustituye_a': CertificadoAnterior}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['maquinas'].queryset = self.fields['maquinas'].queryset.order_by('nombre')
        self.fields['maquinas'].widget.attrs['size'] = 12
        self.fields['maquinas'].help_text = 'Ctrl + clic para marcar varias.'
        # partiendo del que ya tiene: sin las personas que ya no están (FormularioBase._sin_retirados), salvo la suya
        self.fields['responsable'].queryset = self.fields['responsable'].queryset.order_by('nombre')
        # el que renueva: cualquier otro (no él mismo), los que caducan más tarde primero
        anteriores = self.fields['sustituye_a'].queryset.order_by('nombre_comun', '-caducidad')
        self.fields['sustituye_a'].queryset = anteriores.exclude(pk=self.instance.pk) if self.instance.pk else anteriores
        # el nº de serie y la huella se pegan con «:» o espacios (una huella así son 95 caracteres): el modelo los quita
        # al guardar y comprueba lo que queda (Certificado.clean_fields)
        for nombre in ('num_serie', 'huella'):
            campo = self.fields[nombre]
            campo.max_length = None
            campo.validators = [v for v in campo.validators if not isinstance(v, MaxLengthValidator)]
            campo.widget.attrs.pop('maxlength', None)
