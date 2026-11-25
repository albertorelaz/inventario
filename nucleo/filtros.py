import django_filters as df
from django import forms
from django.db.models import Q
from django.utils.text import capfirst


class FiltroBase(df.FilterSet):
    """
    Filtros de una lista. Todos llevan "Buscar" (texto sin tildes ni mayúsculas en los campos de BUSCAR_EN).
    OCULTOS = {filtro: modelo}: filtros por un objeto concreto (la máquina de unas MACs...) que no se pintan
      como desplegable (serían cientos de opciones) sino como una etiqueta con su nombre y una X para quitarlo.
    INICIALES = filtros que, si están puestos, pasan como valor inicial al botón "Añadir".
    """
    BUSCAR_EN = ('nombre',)
    OCULTOS = {}
    OCULTOS_TEXTO = ()    # filtros ocultos por texto (categoria_nombre=VDI): su chip enseña el texto tal cual
    INICIALES = ()

    q = df.CharFilter(method='buscar', label='Buscar',
                      widget=forms.TextInput(attrs={'type': 'search', 'placeholder': 'Buscar…', 'autocomplete': 'off'}))

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self._filtros_personalizados()
        self._solo_sus_etiquetas()
        self._textos_completos()
        # sin VRF en Ajustes, su filtro no sale
        if 'vrf' in self.filters:
            from .ajustes import usa_vrf
            if not usa_vrf():
                del self.filters['vrf']

    def _solo_sus_etiquetas(self):
        """El desplegable de etiquetas, con las de su tabla (Etiqueta.de_la_tabla) y las que lleva alguna de sus
        filas (se pueden buscar aunque luego se quitara la tabla de su «Se usa en»)."""
        from django.db.models import ManyToManyField, QuerySet

        from .models import Etiqueta
        modelo = self._meta.model
        for filtro in self.filters.values():
            if not isinstance(getattr(filtro, 'queryset', None), QuerySet) or filtro.queryset.model is not Etiqueta:
                continue
            campo = next((f for f in modelo._meta.many_to_many if f.name == filtro.field_name), None)
            if not isinstance(campo, ManyToManyField):
                continue
            puestas = campo.remote_field.through.objects.values(campo.m2m_reverse_field_name())
            filtro.queryset = Etiqueta.de_la_tabla(modelo._meta.label, puestas)

    def _textos_completos(self):
        """Como en los formularios (FormularioBase._textos_completos): el desplegable de una tabla cuyo nombre no
        basta sin lo que lo rodea (las ubicaciones de todas las sedes), con el texto completo de cada opción."""
        from django.db.models import QuerySet
        for filtro in self.filters.values():
            consulta = getattr(filtro, 'queryset', None)
            if isinstance(consulta, QuerySet) and hasattr(consulta.model, 'texto_completo'):
                filtro.queryset = consulta.select_related(*consulta.model.LEE_TEXTO_COMPLETO)
                filtro.field.label_from_instance = consulta.model.texto_completo

    def _filtros_personalizados(self):
        """Los campos personalizados marcados «Se puede filtrar»: texto (contiene), lista (uno de sus valores) o
        sí/no."""
        modelo = getattr(self._meta, 'model', None)
        if modelo is None or not hasattr(modelo, 'campos_extra'):
            return
        from .models import TipoDato
        from .peticion import campos_personalizados
        for c in (c for c in campos_personalizados(modelo._meta.label) if c.filtrable):
            campo = f'campos_extra__{c.clave}'
            if c.tipo == TipoDato.SI_NO:
                filtro = si_no(c.nombre, field_name=campo)
            elif c.tipo == TipoDato.LISTA:
                filtro = df.ChoiceFilter(field_name=campo, label=c.nombre, choices=[(v, v) for v in c.lista_valores])
            else:
                filtro = df.CharFilter(field_name=campo, lookup_expr='icontains', label=c.nombre)
            filtro.model = modelo
            filtro.parent = self
            self.filters[c.nombre_campo] = filtro

    def buscar(self, queryset, nombre, valor):
        valor = (valor or '').strip()
        if not valor:
            return queryset
        condicion = Q()
        for campo in self.BUSCAR_EN:
            condicion |= Q(**{f'{campo}__unaccent__icontains': valor})
        # buscar en tablas relacionadas puede repetir filas
        return queryset.filter(condicion).distinct() if any('__' in c for c in self.BUSCAR_EN) else queryset.filter(condicion)

    # los que fija la página y no se pueden quitar (el segmento en su pestaña de IPs, nucleo.vistas.PestanaLista)
    fijos = frozenset()

    def chips(self):
        salida = []
        for nombre in (*self.OCULTOS, *self.OCULTOS_TEXTO):
            valor = self.data.get(nombre)
            if not valor or nombre in self.fijos:
                continue
            modelo = self.OCULTOS.get(nombre)
            obj = (modelo.objects.select_related(*getattr(modelo, 'LEE_TEXTO_COMPLETO', ())).filter(pk=valor).first()
                   if modelo and str(valor).isdigit() else None)
            resto = self.data.copy()
            for quitar in (nombre, 'page', *self.fijos):
                resto.pop(quitar, None)
            # lo que no se entiende sin lo que lo rodea (una ubicación, con su sede), con su texto completo
            texto = valor if obj is None else obj.texto_completo() if hasattr(obj, 'texto_completo') else obj
            salida.append({'texto': f'{capfirst(self.filters[nombre].label)}: {texto}', 'url': '?' + resto.urlencode()})
        return salida


def oculto(campo, etiqueta):
    """Filtro por el id de un objeto, sin desplegable (ver FiltroBase.OCULTOS)."""
    return df.NumberFilter(field_name=campo, label=etiqueta, widget=forms.HiddenInput)


def si_no(etiqueta, **kwargs):
    return df.BooleanFilter(label=etiqueta, widget=forms.Select(choices=[('', 'Todos'), ('true', 'Sí'), ('false', 'No')]),
                            **kwargs)
