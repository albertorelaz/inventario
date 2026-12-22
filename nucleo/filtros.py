import functools
import operator
import re
import unicodedata

import django_filters as df
from django import forms
from django.core.exceptions import FieldDoesNotExist
from django.db import models
from django.db.models import F, Func, Q, Value
from django.http import QueryDict
from django.utils.text import capfirst
from django_filters.conf import settings as ajustes_de_filtros
from django_filters.fields import ModelMultipleChoiceField as CampoDeVariosObjetos

# lo que no cuenta al buscar el texto «junto»: espacios (también el que no parte la línea, el de lo pegado de una hoja
# de cálculo, y el tabulador), guiones, guiones bajos, puntos y barras. «zentro gate», «zentro-gate», «Zentro_Gate» y
# «zentro.gate» son «zentrogate», y encuentran «ZentroGate 200F» y «Zentro Gate 200F»
SEPARADORES = (' ', '\xa0', '\t', '-', '_', '.', '/')
RE_SEPARADORES = re.compile('[%s]' % re.escape(''.join(SEPARADORES)))
# lo buscado junto, con al menos tantas letras o cifras: con menos encontraría cualquier cosa
MIN_JUNTO = 4
# De lo escrito se buscan los MAX_LARGO_BUSQUEDA primeros caracteres y, de sus palabras (sin repetir), las
# MAX_PALABRAS primeras: cada palabra es una condición más en cada tabla, y sin tope una búsqueda de cientos de
# palabras tendría ocupada la base minutos.
MAX_LARGO_BUSQUEDA = 200
MAX_PALABRAS = 8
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
# el valor de la opción «Sin …» de un desplegable (la de su null_label: «Sin modelo»), la de las filas que no tienen
# ninguno: no es un valor que pasar a «Añadir» ni que fijar al importar desde la lista
SIN_NINGUNO = ajustes_de_filtros.NULL_CHOICE_VALUE
# Un LIMIT que no corta nada (nunca habrá tantas filas) en la subconsulta de las filas apuntadas (SOLO_APUNTADAS): así
# PostgreSQL no la deshace y saca primero esas pocas, y solo mira el texto de ellas, no el de toda su tabla.
SIN_TOPE = 10 ** 9
# un id escrito en la dirección, como mucho de tantas cifras (uno escrito a mano más largo no es de ninguno)
MAX_CIFRAS_ID = 9
# un desplegable de un filtro con más opciones que estas lleva una caja para buscar entre ellas (DesplegableVarios)
MIN_OPCIONES_BUSCAR = 10


def valores(datos, nombre):
    """Los valores de un filtro en los de la petición, sin los vacíos: ?modelo=3&modelo=5 -> ['3', '5'] (un filtro de
    varias opciones a la vez manda una por cada una marcada). `datos`: un QueryDict (la dirección) o un dict."""
    if hasattr(datos, 'getlist'):
        lista = datos.getlist(nombre)
    else:
        lista = datos.get(nombre)
        lista = lista if isinstance(lista, (list, tuple)) else [lista]
    return [str(v) for v in lista if v not in (None, '')]


def un_valor(datos, nombre):
    """El valor de un filtro si es uno solo, o None: con varias opciones marcadas no hay uno que pasar a «Añadir», que
    fijar al importar desde la lista ni que marcar en el menú."""
    distintos = list(dict.fromkeys(valores(datos, nombre)))
    return distintos[0] if len(distintos) == 1 else None


def alguna(queryset, condiciones):
    """Las filas que cumplen alguna de las condiciones (las de las opciones marcadas en un filtro); sin ninguna, todas."""
    condiciones = list(condiciones)
    return queryset.filter(functools.reduce(operator.or_, condiciones)) if condiciones else queryset


def un_id(valor):
    """El id que dice `valor` (un parámetro de la dirección: ?modelo=12, el «Relacionado» de una ficha), o None si no
    es uno: solo cifras del 0 al 9, como mucho MAX_CIFRAS_ID. str.isdigit() da por cifras también «²» o «①», que int()
    no lee: una dirección así no es de ningún objeto (y no un error 500)."""
    valor = '' if valor is None else str(valor)
    return int(valor) if valor.isascii() and valor.isdigit() and len(valor) <= MAX_CIFRAS_ID else None


def ids_de(datos, nombre):
    """Los ids que dice un filtro en la petición (?modelo=3&modelo=5: [3, 5]), sin los que no son un id."""
    return [pk for v in valores(datos, nombre) if (pk := un_id(v)) is not None]


def junto(texto):
    """Lo buscado sin tildes, en minúsculas y sin separadores: «Zentro-Gate 200F» -> «zentrogate200f». Para ver si es
    bastante largo (MIN_JUNTO): lo que se compara lo calcula PostgreSQL (junto_en_la_base), igual que lo guardado."""
    sin_tildes = ''.join(c for c in unicodedata.normalize('NFKD', texto) if not unicodedata.combining(c))
    return RE_SEPARADORES.sub('', sin_tildes.lower())


# el tipo de las expresiones de texto de la búsqueda (uno para todas: crear un campo por expresión cuesta)
_TEXTO = models.TextField()


def seguidos(rutas):
    """Los campos uno detrás de otro, con ENTRE_CAMPOS (chr(1)) entre ellos (los vacíos no cuentan)."""
    return Func(*(F(r) for r in rutas), template='CONCAT_WS(chr(1), %(expressions)s)', output_field=_TEXTO)


# Cada expresión, un solo nodo con su SQL (y no uno por función): la búsqueda de una tabla lleva decenas y Django las
# copia al montar cada consulta.
_PLANTILLA_JUNTO = 'unaccent(lower(%(expressions)s))'
for _separador in SEPARADORES:
    _PLANTILLA_JUNTO = f"replace({_PLANTILLA_JUNTO}, '{_separador}', '')"


def junto_en_la_base(expresion):
    """La expresión como `junto`, calculada por PostgreSQL en la misma consulta: unaccent, lower y un replace por
    separador (varios replace le cuestan a cada fila menos que un regexp_replace)."""
    return Func(expresion, template=_PLANTILLA_JUNTO, output_field=_TEXTO)


def normalizado(expresion):
    """La expresión sin tildes y en mayúsculas, como la compara «Buscar» (lo mismo que unaccent__icontains)."""
    return Func(expresion, template='upper(unaccent(%(expressions)s))', output_field=_TEXTO)


class UnaVez(Func):
    """La expresión (sin columnas) calculada una vez por consulta y no una por fila: una subconsulta sin tablas, que
    PostgreSQL hace antes que lo demás."""
    template = '(SELECT %(expressions)s)'
    output_field = _TEXTO


class Contiene(Func):
    """El texto contiene el patrón (un LIKE)."""
    arg_joiner = ' LIKE '
    template = '(%(expressions)s)'
    output_field = models.BooleanField()


def patron(valor, normaliza, quita=''):
    """
    El patrón de LIKE que encuentra `valor` dentro de un texto pasado por `normaliza` (normalizado o
    junto_en_la_base, que quita los caracteres de `quita`): lo buscado pasa por lo mismo que lo guardado (las mismas
    tildes, letras y separadores cuentan igual en los dos lados) y lo calcula PostgreSQL una vez por consulta (UnaVez),
    no una por fila como haría unaccent__icontains. Los caracteres especiales de LIKE, escapados antes (no los cambian
    ni unaccent ni las mayúsculas; uno que se quita, como el guion bajo al juntar, no se escapa).
    """
    for especial in ('\\', '%', '_'):
        if especial not in quita:
            valor = valor.replace(especial, '\\' + especial)
    return UnaVez(normaliza(Value(f'%{valor}%', output_field=_TEXTO)))


def contiene(expresion, valor):
    """La condición: `expresion` (un campo, por su ruta, o una expresión de texto) contiene `valor`, sin tildes ni
    mayúsculas (como unaccent__icontains, con lo buscado normalizado una vez por consulta: patron)."""
    if isinstance(expresion, str):
        expresion = F(expresion)
    return Q(Contiene(normalizado(expresion), patron(valor, normalizado)))


class FiltroBase(df.FilterSet):
    """
    Filtros de una lista. Todos llevan "Buscar" (texto sin tildes ni mayúsculas en los campos de BUSCAR_EN).
    OCULTOS = {filtro: modelo}: filtros por un objeto concreto (la máquina de unas MACs...) que no se pintan
      como desplegable (serían cientos de opciones) sino como una etiqueta con su nombre y una X para quitarlo.
    INICIALES = filtros que, si están puestos (con una sola opción), pasan como valor inicial al botón "Añadir".
    Los desplegables de opciones (un catálogo, un estado...) dejan marcar varias a la vez (a_varios): salen las filas
    con cualquiera de ellas. UNA_SOLA = los que no (además de los de sí/no y los de dos opciones fijas).
    """
    BUSCAR_EN = ('nombre',)
    # Claves ajenas a una tabla grande (las máquinas) cuyos campos de BUSCAR_EN se buscan aparte, en su tabla (una
    # subconsulta: _en), aunque haya pocos joins: unir cada fila con la suya le cuesta más a PostgreSQL. En las de
    # SOLO_APUNTADAS (el anfitrión de una máquina, el switch de una MAC vista), solo entre las filas a las que apunta
    # alguna de estas, que son pocas.
    APARTE = ()
    SOLO_APUNTADAS = ()
    OCULTOS = {}
    OCULTOS_TEXTO = ()    # filtros ocultos por texto (categoria_nombre=VDI): su chip enseña el texto tal cual
    INICIALES = ()
    UNA_SOLA = ()

    q = df.CharFilter(method='buscar', label='Buscar',
                      widget=forms.TextInput(attrs={'type': 'search', 'placeholder': 'Buscar…', 'autocomplete': 'off'}))

    @classmethod
    def get_filters(cls):
        """Los filtros de la clase (los declarados y los de Meta.fields, como en django-filter), con los desplegables
        de opciones de varias a la vez (a_varios) salvo los de UNA_SOLA. Una vez, al crear la clase."""
        filtros = super().get_filters()
        if not cls._meta.model:         # esta misma clase (solo «Buscar»)
            return filtros
        for nombre, filtro in filtros.items():
            if nombre not in cls.UNA_SOLA:
                filtros[nombre] = a_varios(filtro, cls._meta.model)
        return filtros

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self._ids_sin_ceros()
        self._filtros_personalizados()
        self._solo_sus_etiquetas()
        self._textos_completos()
        # sin VRF en Ajustes, su filtro no sale
        if 'vrf' in self.filters:
            from .ajustes import usa_vrf
            if not usa_vrf():
                del self.filters['vrf']

    def _ids_sin_ceros(self):
        """Un id de un desplegable escrito a mano con ceros delante (?modelo=0012) filtra por el 12: se queda como
        «12», como lo escribe la página. Si no, el desplegable no lo enseñaba elegido (no tiene una opción «0012»: leía
        «Todos») y al cambiar otro filtro se perdía."""
        if not isinstance(self.data, QueryDict):
            return
        cambiados = {}
        for nombre, filtro in self.filters.items():
            if isinstance(filtro, (df.ModelChoiceFilter, df.ModelMultipleChoiceFilter)) and nombre in self.data:
                valores = self.data.getlist(nombre)
                limpios = [v if (pk := un_id(v)) is None else str(pk) for v in valores]
                if limpios != valores:
                    cambiados[nombre] = limpios
        if cambiados:
            self.data = self.data.copy()
            for nombre, limpios in cambiados.items():
                self.data.setlist(nombre, limpios)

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
        """Los campos personalizados marcados «Se puede filtrar»: texto (contiene), lista (uno o varios de sus valores)
        o sí/no."""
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
                filtro = df.MultipleChoiceFilter(field_name=campo, label=c.nombre, distinct=False,
                                                 choices=[(v, v) for v in c.lista_valores], widget=DesplegableVarios())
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
        campos de BUSCAR_EN) y lo que eso necesita calculado en `prepara_busqueda`. De un texto muy largo, solo su
        principio (MAX_LARGO_BUSQUEDA y MAX_PALABRAS).
        """
        valor = valor.replace(ENTRE_CAMPOS, '').strip()[:MAX_LARGO_BUSQUEDA].strip()
        condicion = cls.condicion_busqueda(valor)
        if ademas is not None:
            condicion |= ademas
        queryset = cls.prepara_busqueda(queryset)
        # los campos de esta tabla, seguidos (con los de sus claves ajenas o, si son muchas, cada tabla aparte: _en)
        aqui = cls._por_tablas(cls.campos_texto()).get('')
        if aqui:
            queryset = queryset.alias(**{TEXTO: normalizado(seguidos(aqui))})
        aqui = cls._por_tablas(cls.campos_junto()).get('')
        if aqui:
            queryset = queryset.alias(**{JUNTO: junto_en_la_base(seguidos(aqui))})
        queryset = queryset.filter(condicion)
        # buscar en una tabla de la que cuelgan varias filas de cada una de estas las repetiría
        return queryset.distinct() if cls.busqueda_repite_filas() else queryset

    @classmethod
    def condicion_busqueda(cls, valor):
        """La condición de `busqueda` (sin `ademas`): cada palabra una vez y, como mucho, MAX_PALABRAS; con varias,
        también lo que la lista busca con el texto entero (busca_palabra) y, siempre, el texto junto (busca_junto)."""
        palabras = list(dict.fromkeys(cls.palabras(valor)))[:MAX_PALABRAS]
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
        aplicación), con una subconsulta de las filas que lo tienen (una vez, no una por fila): no repiten filas.
        El texto entero de varias palabras, aquí no: si está entero en un campo, también lo está cada una de sus
        palabras, que ya se buscan cada una por su lado (solo cuenta lo que una lista busca de más con el texto entero:
        una MAC con espacios en las MACs de una máquina...)."""
        if len(cls.palabras(palabra)) > 1:
            return Q(pk__in=[])
        texto = cls.campos_texto()
        condicion = cls._en(texto, TEXTO, lambda rutas: normalizado(seguidos(rutas)), patron(palabra, normalizado))
        for ruta in cls.BUSCAR_EN:
            if ruta in texto:
                continue
            lookup = contiene(ruta, palabra)
            if cls._por_varias_filas(ruta):
                lookup = Q(pk__in=cls._meta.model._base_manager.filter(lookup).values('pk'))
            condicion |= lookup
        return condicion

    @classmethod
    def busca_junto(cls, valor):
        """El texto entero junto, sin separadores ni tildes ni mayúsculas (junto), dentro de los campos de texto corto
        de BUSCAR_EN también juntos (JUNTO): «zentrogate» encuentra «Zentro Gate 200F», y «sw core» o «SW_CORE»,
        «SW-CORE». Con menos de MIN_JUNTO letras o cifras, o si es el principio de una IP, nada. Lo buscado lo junta
        PostgreSQL como lo guardado (patron)."""
        if len(junto(valor)) < MIN_JUNTO or RE_PRINCIPIO_IPV4.fullmatch(valor) or not cls.campos_junto():
            return Q(pk__in=[])
        return cls._en(cls.campos_junto(), JUNTO, lambda rutas: junto_en_la_base(seguidos(rutas)),
                       patron(valor, junto_en_la_base, ''.join(SEPARADORES)))

    @classmethod
    def _en(cls, rutas, nombre, expresion, buscado):
        """
        Que el texto `nombre` (`expresion` de los campos seguidos) de alguna de las tablas de esas rutas (_por_tablas)
        contenga `buscado` (un patrón: patron). El de esta tabla lo calcula busqueda; el de los campos de una clave
        ajena, si van aparte, en su tabla: la clave está entre las filas que lo cumplen (una subconsulta que PostgreSQL
        hace una vez, no una por fila; en las de SOLO_APUNTADAS, solo entre las filas a las que apunta alguna de
        estas).
        """
        condicion = Q()
        for clave, suyas in cls._por_tablas(rutas).items():
            if not clave:
                condicion |= Q(Contiene(F(nombre), buscado))
                continue
            tabla = cls._meta.model._meta.get_field(clave).related_model
            filas = tabla._base_manager.all()
            if clave in cls.SOLO_APUNTADAS:
                apuntadas = cls._meta.model._base_manager.order_by().values(clave).distinct()[:SIN_TOPE]
                filas = filas.filter(pk__in=apuntadas)
            filas = filas.alias(**{nombre: expresion(suyas)}).filter(Contiene(F(nombre), buscado))
            condicion |= Q(**{f'{clave}__in': filas.values('pk')})
        return condicion

    @classmethod
    def _por_tablas(cls, rutas):
        """Las rutas por la tabla en la que se buscan: {'': las de esta tabla, 'modelo': las de su modelo desde él
        ('nombre', 'fabricante__nombre')...}. Con MAX_JOINS_BUSQUEDA joins o menos, todas en esta ({'': rutas}) salvo
        las de APARTE y SOLO_APUNTADAS."""
        joins = {ruta.rpartition('__')[0] for ruta in cls.campos_texto()} - {''}
        todas = len(joins) > MAX_JOINS_BUSQUEDA
        tablas = {}
        for ruta in rutas:
            clave, _, resto = ruta.partition('__')
            if resto and (todas or clave in cls.APARTE or clave in cls.SOLO_APUNTADAS):
                tablas.setdefault(clave, []).append(resto)
            else:
                tablas.setdefault('', []).append(ruta)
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
        """Encima de la tabla, con su X (la dirección sin él): los filtros de OCULTOS y OCULTOS_TEXTO puestos
        («Alojada en: srv-01») y los demás que no valen, como uno de un enlace guardado a algo que ya se borró
        («Modelo: 74 (no existe)»: sin él, la lista salía vacía y su desplegable decía «Todos»)."""
        salida = []
        for nombre in (*self.OCULTOS, *self.OCULTOS_TEXTO):
            valor = self.data.get(nombre)
            if not valor or nombre in self.fijos:
                continue
            modelo, pk = self.OCULTOS.get(nombre), un_id(valor)
            obj = (modelo.objects.select_related(*getattr(modelo, 'LEE_TEXTO_COMPLETO', ())).filter(pk=pk).first()
                   if modelo and pk is not None else None)
            # lo que no se entiende sin lo que lo rodea (una ubicación, con su sede), con su texto completo
            if obj is None:
                texto = f'{valor} (no existe)' if modelo else valor
            else:
                texto = obj.texto_completo() if hasattr(obj, 'texto_completo') else obj
            salida.append(self._chip(nombre, texto))
        if self.is_bound:
            for nombre, errores in self.form.errors.as_data().items():
                if nombre not in self.filters or nombre in (*self.OCULTOS, *self.OCULTOS_TEXTO, *self.fijos):
                    continue
                # en uno de varias opciones, un id que no es un número también es una opción que no hay
                que = ('no existe' if any(e.code in ('invalid_choice', 'invalid_pk_value') for e in errores)
                       else 'no vale')
                salida.append(self._chip(nombre, f'{", ".join(valores(self.data, nombre))} ({que})'))
        return salida

    def _chip(self, nombre, texto):
        resto = self.data.copy()
        for quitar in (nombre, 'page', *self.fijos):
            resto.pop(quitar, None)
        return {'texto': f'{capfirst(self.filters[nombre].label)}: {texto}', 'url': '?' + resto.urlencode()}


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


class SelectQueDepende(forms.Select):
    """Un desplegable cuyas opciones van con lo elegido en otro campo del mismo formulario (`depende`): cada opción
    lleva en data-de con qué valores del otro va (uno o varios, separados por espacios: los que da `de` de su objeto)
    y la página enseña solo esas (inventario.js, data-inv-depende). Con el otro vacío, ninguna o, en los filtros de una
    lista (`todas`), todas. Las opciones sin objeto («Todos», «Sin modelo») salen siempre."""

    def __init__(self, depende, de, todas=False, attrs=None):
        super().__init__(attrs)
        self.attrs['data-inv-depende'] = depende
        if todas:
            self.attrs['data-inv-depende-todas'] = True
        self.de = de

    def create_option(self, name, value, label, selected, index, subindex=None, attrs=None):
        opcion = super().create_option(name, value, label, selected, index, subindex, attrs)
        instancia = getattr(value, 'instance', None)
        if instancia is not None:
            opcion['attrs']['data-de'] = ' '.join(str(v) for v in self.de(instancia) if v is not None)
        return opcion


# el texto del botón de un filtro de varias opciones con ninguna marcada en los que no tienen opción vacía (los de una
# relación de muchos a muchos, que ya eran de varias); en los demás, su opción vacía («Todos», «Sin las retiradas»)
VACIO_DE = {'etiquetas': 'Todas', 'depende_de': 'Todas'}


def resumen(marcadas, vacio):
    """Lo que dice el botón de un filtro de varias opciones: `vacio` sin ninguna marcada, la marcada si es una y, si
    son más, la primera y cuántas más («FortiOS 7.4.11 y 2 más»). Lo mismo escribe inventario.js al marcarlas."""
    if not marcadas:
        return vacio
    return marcadas[0] if len(marcadas) == 1 else f'{marcadas[0]} y {len(marcadas) - 1} más'


class DesplegableVarios(forms.SelectMultiple):
    """
    El desplegable de un filtro de lista en el que se marcan varias opciones a la vez (nucleo/widgets/varios.html): un
    botón que dice lo marcado (resumen) y abre sus opciones, cada una con su casilla (un desplegable de Bootstrap que
    no se cierra al marcar). Cada casilla marcada manda su valor (?modelo=3&modelo=5), como un <select multiple>. Con
    más de MIN_OPCIONES_BUSCAR, una caja para buscar entre ellas (no es un filtro: inventario.js). `vacio`: lo que dice
    el botón sin ninguna marcada. Como SelectQueDepende, sus opciones pueden ir con lo marcado en otro filtro
    (depende_de: los modelos de los fabricantes marcados).
    """
    template_name = 'nucleo/widgets/varios.html'
    option_template_name = 'nucleo/widgets/varios_opcion.html'
    checked_attribute = {'checked': True}

    def __init__(self, vacio=None, attrs=None):
        # el campo|campo de las plantillas le añade form-select: un botón con la pinta de un desplegable
        super().__init__({'class': 'inv-varios-boton', **(attrs or {})})
        self.vacio = vacio or ajustes_de_filtros.EMPTY_CHOICE_LABEL
        self.depende, self.de, self.todas = None, None, False

    def depende_de(self, otro, de, todas=False):
        """Sus opciones, las que van con lo marcado en el filtro `otro` (cada una lleva en data-de los valores de él
        con los que va: los que da `de` de su objeto). Con nada marcado en él, ninguna o, con `todas`, todas."""
        self.depende, self.de, self.todas = otro, de, todas

    def create_option(self, name, value, label, selected, index, subindex=None, attrs=None):
        opcion = super().create_option(name, value, label, selected, index, subindex, attrs)
        instancia = getattr(value, 'instance', None)
        if self.de is not None and instancia is not None:
            opcion['attrs']['data-de'] = ' '.join(str(v) for v in self.de(instancia) if v is not None)
        return opcion

    def id_for_label(self, id_, index=None):
        # la etiqueta del filtro es la del botón (al pulsarla se abre), no la de una casilla
        return id_

    def value_from_datadict(self, data, files, name):
        # sin los vacíos: un enlace de antes, con «?estado=» (el desplegable de una opción mandaba así «Todos»), no es
        # una opción que no existe; y un valor suelto (un dict, no la dirección), una lista de uno
        return valores(data, name)

    def get_context(self, name, value, attrs):
        contexto = super().get_context(name, value, attrs)
        w = contexto['widget']
        w['attrs'].pop('multiple', None)        # es un botón: las casillas ya van cada una con su valor
        opciones = [o for _, grupo, _ in w['optgroups'] for o in grupo]
        textos = [str(o['label']) for o in opciones]
        w['vacio'] = self.vacio
        w['resumen'] = resumen([t for o, t in zip(opciones, textos) if o['selected']], self.vacio)
        # el texto más largo, invisible dentro del botón: así es tan ancho como lo era el desplegable (como su opción
        # más larga) y no cambia de ancho al marcar
        w['ancho'] = max([self.vacio, *textos], key=len)
        w['buscar'] = len(opciones) > MIN_OPCIONES_BUSCAR
        w['depende'], w['todas'] = self.depende, self.todas
        # lo marcado lo dice el botón, pero su nombre es la etiqueta del filtro: lo marcado, como su descripción
        if w['attrs'].get('id'):
            w['id_resumen'] = f'{w["attrs"]["id"]}-marcadas'
            w['attrs']['aria-describedby'] = ' '.join(filter(None, (w['attrs'].get('aria-describedby'),
                                                                    w['id_resumen'])))
        return contexto


class CampoVariosDeUnaTabla(CampoDeVariosObjetos):
    """El de VariosDeUnaTabla: sin nada marcado, una lista vacía. El de Django da entonces queryset.none(), que
    django-filter no tiene por vacío: llamaría al método del filtro con él (la Sede de las máquinas: ninguna fila)."""

    def clean(self, value):
        return super().clean(value) if value else []


class VariosDeUnaTabla(df.ModelMultipleChoiceFilter):
    """El filtro de varias opciones de una tabla en que a_varios convierte el de una sola (ModelChoiceFilter)."""
    field_class = CampoVariosDeUnaTabla


def _repite_filas(modelo, ruta):
    """Si la ruta de un filtro pasa por una relación de muchos (las MACs de una máquina): con dos opciones marcadas, una
    fila que tiene las dos saldría dos veces."""
    opciones = modelo._meta
    for parte in ruta.split('__'):
        try:
            campo = opciones.get_field(parte)
        except FieldDoesNotExist:
            return False
        if not campo.is_relation:
            return False
        if campo.many_to_many or campo.one_to_many:
            return True
        opciones = campo.related_model._meta
    return False


def a_varios(filtro, modelo=None):
    """
    El filtro de un desplegable de opciones (ChoiceFilter, ModelChoiceFilter), de varias a la vez (DesplegableVarios):
    las filas con cualquiera de las marcadas, también «Sin …» (la de su null_label) con las demás. Su método, si lo
    tiene (method), las recibe todas en una lista. Los que ya eran de varias (los de una relación de muchos a muchos:
    las etiquetas), con el mismo desplegable. Se quedan como están los que no son de opciones (texto, sí/no, los
    ocultos...), los que llevan su propio widget, los que no tienen opción vacía (siempre hay una elegida: Activo, que
    sin decir nada es «Sí») y los de una o dos opciones fijas (una u otra: marcar las dos es no filtrar). `modelo`: el
    de la lista (por una relación de muchos, sin filas repetidas: _repite_filas).
    """
    if isinstance(filtro, (df.ModelMultipleChoiceFilter, df.MultipleChoiceFilter)):
        filtro.extra.setdefault('widget', DesplegableVarios(VACIO_DE.get(filtro.field_name)))
        return filtro
    if isinstance(filtro, df.ModelChoiceFilter):
        clase = VariosDeUnaTabla
    elif isinstance(filtro, df.ChoiceFilter):
        clase = df.MultipleChoiceFilter
    else:
        return filtro
    extra = dict(filtro.extra)
    opciones = extra.get('choices')
    vacio = extra.pop('empty_label', ajustes_de_filtros.EMPTY_CHOICE_LABEL)
    if 'widget' in extra or vacio is None or (isinstance(opciones, (list, tuple)) and 0 < len(opciones) <= 2):
        return filtro
    distinct = filtro.distinct or bool(modelo and filtro.field_name and _repite_filas(modelo, filtro.field_name))
    nuevo = clase(field_name=filtro.field_name, lookup_expr=filtro.lookup_expr, label=filtro._label,
                  method=filtro.method, distinct=distinct, exclude=filtro.exclude, widget=DesplegableVarios(vacio),
                  **extra)
    nuevo.creation_counter = filtro.creation_counter
    return nuevo


def entero(cifras, **kwargs):
    """Un filtro por un número entero de como mucho `cifras` cifras. El NumberFilter de django-filter (un DecimalField
    con un tope de 1e50 y nada más) deja pasar «-1e1500000» o «1e-1500000», y pasarlo a int() (el filtro, o la base al
    buscar ese id) tarda minutos: el proceso de gunicorn se corta y la aplicación deja de atender. Con max_digits y
    sin decimales, el formulario lo rechaza antes, solo mirando cuántas cifras tiene (y la lista sale vacía)."""
    return df.NumberFilter(max_digits=cifras, decimal_places=0, **kwargs)


def oculto(campo, etiqueta):
    """Filtro por el id de un objeto, sin desplegable (ver FiltroBase.OCULTOS)."""
    return entero(MAX_CIFRAS_ID, field_name=campo, label=etiqueta, widget=forms.HiddenInput)


def si_no(etiqueta, **kwargs):
    return df.BooleanFilter(label=etiqueta, widget=forms.Select(choices=[('', 'Todos'), ('true', 'Sí'), ('false', 'No')]),
                            **kwargs)
