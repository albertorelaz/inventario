"""El alta y la edición de una sonda: su nombre, su descripción y sus segmentos (los de la tabla global, IPv4, que no
agrupan otros y que no son de otra sonda)."""
from django import forms
from django.db import transaction

from .models import SegmentoDeSonda, Sonda


class SegmentosDeSonda(forms.ModelMultipleChoiceField):
    def label_from_instance(self, s):
        texto = f'{s.red}' + (f' · {s.descripcion}' if s.descripcion else '')
        return texto if s.escanear else f'{texto} (sin «Escanear»: no se recorre)'


class SondaFormulario(forms.ModelForm):
    segmentos = SegmentosDeSonda(
        queryset=None, required=False, widget=forms.SelectMultiple(attrs={'size': 12}),
        help_text='Los que lee esta sonda. El escáner del servidor central deja de recorrerlos mientras sean suyos (si '
                  'se quitan, vuelve a recorrerlos él). Solo salen los de la tabla global que no son de otra sonda y '
                  'no agrupan otros (de uno que agrupa, elige sus subsegmentos). Con «Escanear» desmarcado, la sonda '
                  'no lo recorre.')

    class Meta:
        model = Sonda
        fields = ['nombre', 'descripcion']

    def __init__(self, *args, **kwargs):
        from red.models import Segmento
        super().__init__(*args, **kwargs)
        libres = Segmento.objects.filter(vrf__isnull=True).exclude(sonda_asignada__isnull=False)
        if self.instance.pk:
            libres = Segmento.objects.filter(vrf__isnull=True).exclude(
                sonda_asignada__isnull=False, sonda_asignada__sonda__in=Sonda.objects.exclude(pk=self.instance.pk))
            self.initial.setdefault('segmentos', [a.segmento_id for a in self.instance.asignados.all()])
        candidatos = [s.pk for s in libres.order_by('red') if s.red.version == 4 and not s.es_contenedor]
        self.fields['segmentos'].queryset = Segmento.objects.filter(pk__in=candidatos).order_by('red')

    @transaction.atomic
    def save(self, commit=True):
        sonda = super().save()
        elegidos = set(s.pk for s in self.cleaned_data['segmentos'])
        SegmentoDeSonda.objects.filter(sonda=sonda).exclude(segmento_id__in=elegidos).delete()
        ya = set(SegmentoDeSonda.objects.filter(sonda=sonda).values_list('segmento_id', flat=True))
        for pk in sorted(elegidos - ya):
            SegmentoDeSonda.objects.create(sonda=sonda, segmento_id=pk)
        return sonda
