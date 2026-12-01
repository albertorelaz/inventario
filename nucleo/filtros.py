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
        """
        Cada palabra tiene que estar en alguno de sus campos, en cualquier orden: «globex 7010» encuentra la máquina
        del modelo GX-7010 de Globex aunque «globex» esté en el fabricante y «7010» en el modelo. También vale el
        texto entero tal cual (lo que se busca de una vez: un teléfono o una MAC con espacios).
        Cada lista dice qué es una palabra que se encuentra en `busca_palabra` (por defecto, que esté en uno de los
        campos de BUSCAR_EN) y lo que eso necesita calculado en `prepara_busqueda`.
        """
        valor = (valor or '').strip()
        if not valor:
            return queryset
        palabras = self.palabras(valor)
        condicion = Q()
        for palabra in palabras:
            condicion &= self.busca_palabra(palabra)
        if len(palabras) > 1:
            condicion |= self.busca_palabra(valor)
        queryset = self.prepara_busqueda(queryset).filter(condicion)
        # buscar en una tabla de la que cuelgan varias filas (los despliegues de una aplicación) las repetiría
        return queryset.distinct() if self.busqueda_repite_filas() else queryset

    def palabras(self, valor):
        """Las palabras que se buscan cada una por su lado (una lista que lo busca de una vez lo devuelve entero: un
        teléfono con espacios no son varias palabras)."""
        return valor.split()

    def busca_palabra(self, palabra):
        """Lo que tiene que cumplir una fila para que se encuentre esta palabra (o el texto entero)."""
        condicion = Q()
        for campo in self.BUSCAR_EN:
            condicion |= Q(**{f'{campo}__unaccent__icontains': palabra})
        return condicion

    def prepara_busqueda(self, queryset):
        """Lo que necesita calculado `busca_palabra` (la IP o la MAC como texto...)."""
        return queryset

    def busqueda_repite_filas(self):
        """Si algún campo de BUSCAR_EN va por una tabla de la que cuelgan varias filas de cada una de estas (las
        de una clave ajena hacia aquí o las de una relación de muchos a muchos): con eso, una fila saldría repetida.
        Por una clave ajena de aquí (el modelo de la máquina, su fabricante) no se repite nada."""
        for ruta in self.BUSCAR_EN:
            modelo = self._meta.model
            for parte in ruta.split('__')[:-1]:
                if modelo is None:          # dentro de un campo (una clave de un JSON)
                    break
                campo = modelo._meta.get_field(parte)
                if campo.many_to_many or campo.one_to_many:
                    return True
                modelo = campo.related_model
        return False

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
