import functools
import re
import unicodedata

import django_filters as df
from django import forms
from django.core.exceptions import FieldDoesNotExist
from django.db import models
from django.db.models import F, Func, Q, Value
from django.db.models.functions import Lower
from django.utils.text import capfirst

# lo que no cuenta al buscar el texto «junto»: espacios, guiones, guiones bajos, puntos y barras. «zentro gate»,
# «zentro-gate», «Zentro_Gate» y «zentro.gate» son «zentrogate», y encuentran «ZentroGate 200F» y «Zentro Gate 200F»
SEPARADORES = r'[\s\-_./]'
RE_SEPARADORES = re.compile(SEPARADORES)
# lo buscado junto, con al menos tantas letras o cifras: con menos encontraría cualquier cosa
MIN_JUNTO = 4
# un principio de IPv4 («10.20.1.20»): junto («1020120») no se busca, encontraría números de teléfono o de serie
RE_PRINCIPIO_IPV4 = re.compile(r'[0-9]{1,3}(\.[0-9]{0,3}){1,3}')
# los campos que se comparan juntos: los de texto corto (nombres, modelos, números de serie...), no los de una web o
# un correo ni los largos (comentarios, rutas: el texto entero de una ubicación ya lleva el nombre de cada nivel)
MAX_LARGO_JUNTO = 255
# Los campos de texto de una tabla se buscan en un solo texto, todos seguidos (TEXTO y JUNTO, calculados por PostgreSQL
# en la misma consulta): una función por fila y no una por campo. Entre campo y campo va ENTRE_CAMPOS, un carácter que
# no se escribe y no es un separador: una palabra o el texto junto no se encuentran a caballo entre dos campos.
ENTRE_CAMPOS = '\x01'
TEXTO, JUNTO = 'busqueda_texto', 'busqueda_junto'
# Los de las tablas de sus claves ajenas van en el mismo texto (un join por tabla) si son estas o menos; con más, cada
# tabla aparte (_en): una condición que mira a la vez una docena de joins le cuesta más a PostgreSQL planearla que
# hacerla.
MAX_JOINS_BUSQUEDA = 4


def junto(texto):
    """Lo buscado sin tildes, en minúsculas y sin separadores: «Zentro-Gate 200F» -> «zentrogate200f»."""
    sin_tildes = ''.join(c for c in unicodedata.normalize('NFKD', texto) if not unicodedata.combining(c))
    return RE_SEPARADORES.sub('', sin_tildes.lower())


def seguidos(rutas):
    """Los campos uno detrás de otro, con ENTRE_CAMPOS entre ellos (los vacíos no cuentan)."""
    return Func(Value(ENTRE_CAMPOS), *(F(r) for r in rutas), function='CONCAT_WS', output_field=models.TextField())


def junto_en_la_base(expresion):
    """La expresión como `junto`, calculada por PostgreSQL en la misma consulta (unaccent, lower y regexp_replace)."""
    sin_tildes = Func(Lower(expresion), function='unaccent', output_field=models.TextField())
    return Func(sin_tildes, Value(SEPARADORES), Value(''), Value('g'), function='regexp_replace',
                output_field=models.TextField())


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
        """«Buscar» de la lista (ver busqueda)."""
        valor = (valor or '').strip()
        return self.busqueda(queryset, valor) if valor else queryset

    # La búsqueda es de la clase (no depende de los filtros puestos ni de la petición): la usan la lista y el buscador
    # de arriba (nucleo.busqueda), que la llama sin crear el filtro.
    @classmethod
    def busqueda(cls, queryset, valor, ademas=None):
        """
        Las filas de `queryset` que encuentra `valor`: cada palabra tiene que estar en alguno de sus campos, en
        cualquier orden («globex 7010» encuentra la máquina del modelo GX-7010 de Globex aunque «globex» esté en el
        fabricante y «7010» en el modelo). También vale el texto entero tal cual (lo que se busca de una vez: un
        teléfono o una MAC con espacios) y el texto junto, sin separadores, en los campos de texto corto
        (busca_junto). `ademas`: otra condición que también vale (lo que el buscador de arriba busca de más).
        Cada lista dice qué es una palabra que se encuentra en `busca_palabra` (por defecto, que esté en uno de los
        campos de BUSCAR_EN) y lo que eso necesita calculado en `prepara_busqueda`.
        """
        valor = valor.replace(ENTRE_CAMPOS, '').strip()
        condicion = cls.condicion_busqueda(valor)
        if ademas is not None:
            condicion |= ademas
        queryset = cls.prepara_busqueda(queryset)
        # los campos de esta tabla, seguidos (con los de sus claves ajenas o, si son muchas, cada tabla aparte: _en)
        aqui = cls._por_tablas(cls.campos_texto()).get('')
        if aqui:
            queryset = queryset.alias(**{TEXTO: seguidos(aqui)})
        aqui = cls._por_tablas(cls.campos_junto()).get('')
        if aqui:
            queryset = queryset.alias(**{JUNTO: junto_en_la_base(seguidos(aqui))})
        queryset = queryset.filter(condicion)
        # buscar en una tabla de la que cuelgan varias filas de cada una de estas las repetiría
        return queryset.distinct() if cls.busqueda_repite_filas() else queryset

    @classmethod
    def condicion_busqueda(cls, valor):
        """La condición de `busqueda` (sin `ademas`)."""
        palabras = cls.palabras(valor)
        condicion = Q()
        for palabra in palabras:
            condicion &= cls.busca_palabra(palabra)
        if len(palabras) > 1:
            condicion |= cls.busca_palabra(valor)
        return condicion | cls.busca_junto(valor)

    @classmethod
    def palabras(cls, valor):
        """Las palabras que se buscan cada una por su lado (una lista que lo busca de una vez lo devuelve entero: un
        teléfono con espacios no son varias palabras)."""
        return valor.split()

    @classmethod
    def busca_palabra(cls, palabra):
        """Lo que tiene que cumplir una fila para que se encuentre esta palabra (o el texto entero): que esté en uno de
        los campos de BUSCAR_EN, sin tildes ni mayúsculas. Los de texto, en el TEXTO de su tabla (_en); los que van por
        una tabla de la que cuelgan varias filas de cada una de estas (las etiquetas, los despliegues de una
        aplicación), con una subconsulta de las filas que lo tienen (una vez, no una por fila): no repiten filas."""
        texto = cls.campos_texto()
        condicion = cls._en(texto, TEXTO, seguidos, 'unaccent__icontains', palabra)
        for ruta in cls.BUSCAR_EN:
            if ruta in texto:
                continue
            lookup = Q(**{f'{ruta}__unaccent__icontains': palabra})
            if cls._por_varias_filas(ruta):
                lookup = Q(pk__in=cls._meta.model._base_manager.filter(lookup).values('pk'))
            condicion |= lookup
        return condicion

    @classmethod
    def busca_junto(cls, valor):
        """El texto entero junto, sin separadores ni tildes ni mayúsculas (junto), dentro de los campos de texto corto
        de BUSCAR_EN también juntos (JUNTO): «zentrogate» encuentra «Zentro Gate 200F», y «sw core» o «SW_CORE»,
        «SW-CORE». Con menos de MIN_JUNTO letras o cifras, o si es el principio de una IP, nada."""
        buscado = junto(valor)
        if len(buscado) < MIN_JUNTO or RE_PRINCIPIO_IPV4.fullmatch(valor) or not cls.campos_junto():
            return Q(pk__in=[])
        return cls._en(cls.campos_junto(), JUNTO, lambda rutas: junto_en_la_base(seguidos(rutas)), 'contains',
                       buscado)

    @classmethod
    def _en(cls, rutas, nombre, expresion, lookup, valor):
        """
        Que `valor` cumpla `lookup` en el texto `nombre` (`expresion` de los campos seguidos) de alguna de las tablas
        de esas rutas (_por_tablas). El de esta tabla lo calcula busqueda; el de los campos de una clave ajena, si van
        aparte, en su tabla: la clave está entre las filas que lo cumplen (una subconsulta que PostgreSQL hace una vez,
        no una por fila).
        """
        condicion = Q()
        for clave, suyas in cls._por_tablas(rutas).items():
            if not clave:
                condicion |= Q(**{f'{nombre}__{lookup}': valor})
                continue
            tabla = cls._meta.model._meta.get_field(clave).related_model
            filas = tabla._base_manager.alias(**{nombre: expresion(suyas)}).filter(**{f'{nombre}__{lookup}': valor})
            condicion |= Q(**{f'{clave}__in': filas.values('pk')})
        return condicion

    @classmethod
    def _por_tablas(cls, rutas):
        """Las rutas por la tabla en la que se buscan: {'': las de esta tabla, 'modelo': las de su modelo desde él
        ('nombre', 'fabricante__nombre')...}. Con MAX_JOINS_BUSQUEDA joins o menos, todas en esta ({'': rutas})."""
        joins = {ruta.rpartition('__')[0] for ruta in cls.campos_texto()} - {''}
        if len(joins) <= MAX_JOINS_BUSQUEDA:
            return {'': list(rutas)} if rutas else {}
        tablas = {}
        for ruta in rutas:
            clave, _, resto = ruta.partition('__')
            tablas.setdefault(clave if resto else '', []).append(resto or ruta)
        return tablas

    @classmethod
    def campos_texto(cls):
        """Los campos de BUSCAR_EN que se buscan en el TEXTO de su tabla: los de texto de esta tabla o de una de sus
        claves ajenas (no los que van por varias filas). Se calculan una vez por lista."""
        return _campos_texto(cls)

    @classmethod
    def campos_junto(cls):
        """Los campos de BUSCAR_EN que se comparan juntos (busca_junto): los de texto corto (no una web, un correo o un
        texto largo)."""
        return _campos_junto(cls)

    @classmethod
    def _campo(cls, ruta):
        """El campo al que lleva una ruta de BUSCAR_EN (None si no es un campo: una clave de un JSON)."""
        modelo, campo = cls._meta.model, None
        for parte in ruta.split('__'):
            if modelo is None:
                return None
            try:
                campo = modelo._meta.get_field(parte)
            except FieldDoesNotExist:
                return None
            modelo = campo.related_model
        return campo

    @classmethod
    def _por_varias_filas(cls, ruta):
        """Si la ruta va por una tabla de la que cuelgan varias filas de cada una de estas (las de una clave ajena hacia
        aquí o las de una relación de muchos a muchos). Por una clave ajena de aquí (el modelo de la máquina, su
        fabricante) no se repite nada."""
        modelo = cls._meta.model
        for parte in ruta.split('__')[:-1]:
            if modelo is None:          # dentro de un campo (una clave de un JSON)
                break
            campo = modelo._meta.get_field(parte)
            if campo.many_to_many or campo.one_to_many:
                return True
            modelo = campo.related_model
        return False

    @classmethod
    def prepara_busqueda(cls, queryset):
        """Lo que necesita calculado `busca_palabra` (la IP o la MAC como texto...)."""
        return queryset

    @classmethod
    def busqueda_repite_filas(cls):
        """Si la búsqueda repetiría filas y necesita distinct(). Lo de BUSCAR_EN no: lo que va por varias filas va en
        una subconsulta (busca_palabra); una lista cuyo busca_palabra se une a otra tabla así lo dice aquí."""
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


@functools.cache
def _campos_texto(filtro):
    return tuple(r for r in filtro.BUSCAR_EN if isinstance(filtro._campo(r), (models.CharField, models.TextField))
                 and not filtro._por_varias_filas(r))


@functools.cache
def _campos_junto(filtro):
    return tuple(r for r in _campos_texto(filtro)
                 if isinstance(campo := filtro._campo(r), models.CharField)
                 and not isinstance(campo, (models.URLField, models.EmailField))
                 and (campo.max_length or 0) <= MAX_LARGO_JUNTO)


def oculto(campo, etiqueta):
    """Filtro por el id de un objeto, sin desplegable (ver FiltroBase.OCULTOS)."""
    return df.NumberFilter(field_name=campo, label=etiqueta, widget=forms.HiddenInput)


def si_no(etiqueta, **kwargs):
    return df.BooleanFilter(label=etiqueta, widget=forms.Select(choices=[('', 'Todos'), ('true', 'Sí'), ('false', 'No')]),
                            **kwargs)
