"""
La lista de importaciones: las que puede ver cada uno (vistas.visibles: las suyas; un superusuario, todas), con
filtros por estado, modo, entidad y quién (este, solo a un superusuario: los demás solo ven las suyas) y su
exportación en CSV o Excel (nucleo.descargas: quién, cuándo, entidad, modo, si fue global, estado y el resultado; de
las que sobrescribieron el inventario, lo que borraron y su copia cifrada; y si fue en segundo plano). En el Estado,
lo que hace su tarea de la cola («En cola», «Revisando 45 %», «Importando 12 %»). Ni la lista ni su exportación cargan
el resultado, que en una importación grande lleva miles de filas (ligeras()).
"""
import django_filters as df
import django_tables2 as tables
from django.contrib.auth import get_user_model
from django.db import models
from django.db.models.fields.json import KT, KeyTransform
from django.db.models.functions import JSONObject
from django.utils.html import format_html

from nucleo.filtros import FiltroBase, si_no
from nucleo.tablas import TablaBase

from .models import Importacion, Tarea, entidad_texto


class _HojasDelResultado(models.Func):
    """Los nombres de las hojas del resultado, sin sacar sus filas (jsonb_path_query_array)."""
    template = "jsonb_path_query_array(%(expressions)s, '$.hojas[*].hoja')"
    output_field = models.JSONField()


def ligeras(importaciones):
    """Las importaciones sin lo que pesa (Importacion.PESADOS y el resultado): de su resultado, solo sus totales, los
    nombres de sus hojas, lo borrado y la copia (ligero: Importacion.lo_importado) y, de la cola, su tarea activa
    (tarea_activa: Importacion.en_la_cola, la que está en marcha antes que la que espera), en la misma consulta."""
    activa = (Tarea.objects.filter(importacion=models.OuterRef('pk'), estado__in=Tarea.ACTIVAS)
              .order_by('-estado', 'pedida', 'pk')
              .values(j=JSONObject(estado='estado', tipo='tipo', hechas='hechas', total='total'))[:1])
    totales = {k: KeyTransform(k, 'resultado') for k in ('creadas', 'cambiadas', 'completadas', 'existentes',
                                                         'errores', 'usa_vrf', 'borradas')}
    return importaciones.defer('resultado', *Importacion.PESADOS).annotate(
        ligero=JSONObject(**totales, copia=KT('resultado__copia'), hojas=_HojasDelResultado('resultado')),
        tarea_activa=models.Subquery(activa, output_field=models.JSONField()))


def _quien(usuario):
    return (usuario.get_full_name() or usuario.username) if usuario is not None else ''


class FiltroImportaciones(FiltroBase):
    BUSCAR_EN = ('fichero',)

    estado = df.ChoiceFilter(choices=Importacion.Estado.choices, label='Estado', empty_label='Todos')
    modo = df.ChoiceFilter(choices=Importacion.Modo.choices, label='Modo', empty_label='Todos')
    entidad = df.ChoiceFilter(label='Entidad', empty_label='Todas')
    es_global = si_no('Global')
    usuario = df.ModelChoiceFilter(queryset=get_user_model().objects.none(), label='Subida por', empty_label='Todos')

    class Meta:
        model = Importacion
        fields = ['q', 'estado', 'modo', 'entidad', 'es_global', 'usuario']

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        # solo lo que hay en las que se ven (queryset: las visibles)
        visibles = self.queryset
        entidades = {e: entidad_texto(e) for e in visibles.order_by().values_list('entidad', flat=True).distinct()}
        self.filters['entidad'].extra['choices'] = sorted(entidades.items(), key=lambda e: (e[0] == 'varias', e[1]))
        usuario = getattr(self.request, 'user', None)
        if usuario is not None and usuario.is_superuser:
            self.filters['usuario'].queryset = get_user_model().objects.filter(
                pk__in=visibles.exclude(usuario=None).values('usuario')).order_by('username')
        else:
            del self.filters['usuario']         # solo ve las suyas


class TablaImportaciones(TablaBase):
    fichero = tables.Column(verbose_name='Fichero', linkify=True)
    subida = tables.DateTimeColumn(verbose_name='Subida', format='d/m/Y H:i')
    usuario = tables.Column(verbose_name='Subida por', default='—', order_by=('usuario__username',))
    entidad = tables.Column(verbose_name='Entidad')
    modo = tables.Column(verbose_name='Modo')
    es_global = tables.BooleanColumn(verbose_name='Global', yesno=('Sí', '—'))
    estado = tables.Column(verbose_name='Estado')
    resumen = tables.Column(verbose_name='Resultado', empty_values=(), orderable=False)

    class Meta(TablaBase.Meta):
        model = Importacion
        fields = ('fichero', 'subida', 'usuario', 'entidad', 'modo', 'es_global', 'estado', 'resumen')
        empty_text = 'No hay importaciones con estos filtros.'

    def render_usuario(self, value):
        return _quien(value) or '—'

    def render_entidad(self, record):
        return record.entidad_texto

    def render_estado(self, record):
        estado = format_html('<span class="badge bg-{}-lt">{}</span>', record.color, record.get_estado_display())
        if cola := record.en_la_cola:
            return format_html('{} <span class="badge bg-azure-lt">{}</span>', estado, cola)
        return estado

    def render_resumen(self, record):
        return format_html('<span class="small text-secondary">{}</span>', record.resumen or '—')


COLUMNAS = ['Nº', 'Fichero', 'Subida', 'Subida por', 'Entidad', 'Hojas', 'Modo', 'Global', 'En segundo plano',
            'Estado', 'Importada', 'Altas', 'Cambios', 'Completadas', 'Ya estaban', 'Con errores', 'Marcó «Usa VRF»',
            'Borradas', 'Copia cifrada']


def filas(importaciones):
    """Las filas de la exportación, en el orden de la lista (las más recientes primero), sin cargar el resultado
    (ligeras())."""
    for i in ligeras(importaciones.select_related('usuario')).order_by('-subida', '-pk'):
        r = i.lo_importado if i.estado == Importacion.Estado.HECHA else {}
        cuenta = [r.get(k, 0) if r else None for k in ('creadas', 'cambiadas', 'completadas', 'existentes', 'errores')]
        estado = i.get_estado_display() + (f' · {cola}' if (cola := i.en_la_cola) else '')
        yield [i.pk, i.fichero, i.subida, _quien(i.usuario), i.entidad_texto, ', '.join(r.get('hojas', ())),
               i.get_modo_display(), i.es_global, i.en_segundo_plano, estado, i.importada, *cuenta,
               bool(r.get('usa_vrf')), i.borradas if r.get('borradas') else None, r.get('copia', '')]
