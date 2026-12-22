"""
Plantillas automáticas: cada página de lista que no tiene una plantilla escrita a mano (segmentos, rangos, sedes,
fabricantes, MACs, accesos...) tiene la suya, sacada de su formulario de alta. Así toda página se puede cargar
desde CSV o Excel, y una tabla o un campo nuevos tienen plantilla sin escribir nada más.

- Columnas: una por campo del formulario, con el nombre que se ve en la web, si es obligatoria y su formato. Las
  listas desplegables salen de las opciones del campo o de lo que ya hay en el inventario.
- Cada fila se comprueba con el propio formulario (las mismas reglas que al dar de alta en la web). Lo que apunta a
  otra tabla se escribe como se ve en la web («Sede central», «Dell OptiPlex 7010») o por su nombre; una persona (el
  responsable de una sede, de una ubicación o de un grupo), como en las plantillas escritas (importacion.referencias:
  su login, su código o su correo); un grupo de personas, por su ruta o su nombre (personas.grupos); lo que tiene
  RETIRADOS (una máquina), primero entre lo que no está retirado, y una máquina retirada que se llama como otra en uso,
  también como «Nombre (retirada)». Los modelos
  pueden decir cómo se escriben y se buscan en una celda (los ganchos de_celda y en_celda, y BUSCA_DENTRO: busca()).
- Ya está en el inventario si coincide su clave natural (un campo único, una restricción única de varios campos o
  CLAVE_NATURAL del modelo): en «Solo altas» esas filas no se tocan; en «Altas y cambios», el formulario de su página
  se pasa sobre la fila que ya está, con lo que tiene y, encima, solo las columnas que trae la hoja (como editarla en
  la web): lo que cambia sale «Cambia».
- Una fila puede apuntar a algo que se crea en una hoja anterior del mismo fichero (la ubicación de una sede nueva):
  se busca al crearla.
- Lo creado en el mismo libro se completa siempre: en una importación global, el
  responsable (un enlace opcional a una persona) que da de alta la hoja Personas del mismo fichero, que va detrás
  (importacion.referencias.personas_del_libro), se pone al acabar (Segunda; proceso.Analisis._segundas_pasadas): la
  fila se crea sin él, con aviso.
- Un fabricante o un proveedor que no existe se crea al importar, con aviso y su permiso (CREA_SI_FALTA), en vez
  de ser un error: el modelo de equipo de un fabricante nuevo.
- En importa_global, cada fila pasa por el formulario tal_cual(): lo que trae el Excel de inventario entra igual,
  aunque el formulario de hoy no lo dejaría escribir.
"""
import copy
import re
from dataclasses import dataclass

from django import forms
from django.contrib.postgres.forms import SimpleArrayField
from django.core.exceptions import NON_FIELD_ERRORS, ValidationError
from django.db.models import NOT_PROVIDED, UniqueConstraint
from django.utils.datastructures import MultiValueDict
from django.utils.html import strip_tags
from django.utils.text import capfirst, slugify

from nucleo.filtros import un_id
from personas import busqueda, grupos

from . import referencias
from . import valores as v
from .plantillas import DE_UNA_PERSONA, Columna, Plantilla
from .reglas import (Cambio, Nuevo, Pendiente, ProveedorNuevo, Regla, campo_del_modelo, crea_nuevo, crea_proveedor,
                     iguales, largo, texto_de)
from .reglas import orden

MAX_INDICE = 5000           # objetos de una tabla que se miran para encontrar uno por cómo se ve en la web (en
                            # importa_global, todos)
MAX_LISTA = 2000            # valores de una lista desplegable

# lo que una columna nombra y, si no existe, se crea al importar (con aviso y su permiso): app.Modelo -> (permiso,
# cómo se crea por su nombre, si no lo creó ya otra fila)
CREA_SI_FALTA = {
    'maquinas.Fabricante': ('maquinas.add_fabricante', lambda nombre: crea_nuevo(Nuevo(nombre))),
    'nucleo.Proveedor': ('nucleo.add_proveedor', lambda nombre: crea_proveedor(ProveedorNuevo(nombre))),
}


def paginas():
    """{modelo: formulario} de todas las páginas de lista (las registra nucleo.rutas.rutas() al cargar las URLs)."""
    from django.urls import get_resolver

    from nucleo.rutas import PAGINAS
    get_resolver().url_patterns         # carga las URLs, si no se habían cargado aún
    return PAGINAS


def etiqueta(modelo):
    return modelo._meta.label


def campo_texto(modelo):
    """El campo por el que se busca un objeto escrito en una celda (además de por cómo se ve en la web)."""
    campos = campos_texto(modelo)
    return campos[0] if campos else None


def campos_texto(modelo):
    """Los campos por los que se busca un objeto escrito en una celda: su nombre y, si tiene, su login."""
    nombres = {f.name for f in modelo._meta.fields}
    return [n for n in ('nombre', 'login') if n in nombres]


def de_una_sede(modelo):
    """Lo que está en una sede y se nombra dentro de ella (una ubicación, un clúster...): en una celda, «Sede ·
    nombre». Una persona también tiene sede (dónde trabaja), pero no se nombra así (EN_SU_SEDE = False)."""
    return 'sede' in {f.name for f in modelo._meta.fields} and getattr(modelo, 'EN_SU_SEDE', True)


# lo que crean las hojas escritas a mano se apunta como pendiente con un tipo corto (reglas.PENDIENTES)
TIPOS_PENDIENTE = {'maquinas.Maquina': 'maquina', 'personas.Contacto': 'contacto', 'aplicaciones.Aplicacion': 'aplicacion'}
# lo que se busca como en las plantillas escritas, con su propia búsqueda (también lo que crea una hoja anterior del
# mismo libro): una persona (importacion.referencias.persona) y un grupo de personas, por su ruta o su nombre
# (personas.grupos.busca)
DE_PERSONAS = ('personas.Contacto', grupos.TIPO)


class SePoneAlAcabar(v.Invalido):
    """La persona que nombra la celda no está aún, pero la da de alta la hoja Personas de este mismo fichero, que va
    detrás (donde: referencias.EnElLibro): se pone al acabar de importar (ReglaFormulario.datos)."""

    def __init__(self, texto, donde):
        super().__init__(f'«{texto}» lo crea la {donde}')
        self.texto, self.donde = texto, donde


@dataclass
class Segunda:
    """Lo que se pone al acabar de importar (proceso.Analisis._segundas_pasadas): en lo que crea o cambia la fila
    revisada `fila` de la hoja de `regla`, su campo `campo`, la persona que nombra `texto`, que da de alta la fila
    `donde` (referencias.EnElLibro) de la hoja Personas del mismo fichero."""
    regla: object
    fila: object
    campo: str
    texto: str
    donde: str
NO_HAY = (busqueda.NoEncontrada, grupos.NoEncontrado)
VARIOS = (busqueda.Ambigua, grupos.Ambiguo)
# y así lo dice la ayuda de su columna
COMO_SE_ESCRIBE = {
    'personas.Contacto': DE_UNA_PERSONA,
    grupos.TIPO: 'Por su ruta («Informática / Sistemas») o solo por su nombre; tiene que existir (Personas → Grupos de '
                 'personas).',
}


def retirado(modelo, objeto):
    """¿Está retirado (RETIRADOS del modelo: una máquina retirada, una sede retirada...)?"""
    retirados = getattr(modelo, 'RETIRADOS', None)
    return retirados is not None and modelo._default_manager.filter(retirados, pk=objeto.pk).exists()


def tipo_pendiente(modelo):
    return TIPOS_PENDIENTE.get(etiqueta(modelo), etiqueta(modelo))


def clave_natural(modelo, campos):
    """Los campos que dicen si una fila ya está en el inventario (solo los que trae la plantilla)."""
    propia = getattr(modelo, 'CLAVE_NATURAL', None)
    if propia:
        return tuple(propia) if all(n in campos for n in propia) else ()
    for f in modelo._meta.fields:
        if f.unique and not f.primary_key and f.name in campos:
            return (f.name,)
    for r in modelo._meta.constraints:
        if isinstance(r, UniqueConstraint) and r.fields and not r.condition and all(n in campos for n in r.fields):
            return tuple(r.fields)
    for grupo in modelo._meta.unique_together:
        if all(n in campos for n in grupo):
            return tuple(grupo)
    return ()


def _tipo(campo):
    if isinstance(campo, forms.ModelMultipleChoiceField):
        return 'varios'
    if isinstance(campo, forms.ModelChoiceField):
        return 'objeto'
    if isinstance(campo, forms.BooleanField):
        return 'si_no'
    if isinstance(campo, (forms.ChoiceField, forms.TypedChoiceField)) and getattr(campo, 'choices', None):
        return 'opcion'
    if isinstance(campo, forms.DateField):
        return 'fecha'
    if isinstance(campo, (forms.DecimalField, forms.FloatField)):       # antes que el entero: en Django son uno
        return 'decimal'
    if isinstance(campo, forms.IntegerField):
        return 'entero'
    if isinstance(campo, SimpleArrayField):
        return 'lista'
    return 'texto'


FORMATOS = {'varios': 'Nombres separados por comas', 'objeto': 'Lista', 'si_no': 'Sí / No', 'opcion': 'Lista',
            'fecha': 'Fecha (dd/mm/aaaa)', 'entero': 'Número entero', 'decimal': 'Número con decimales',
            'lista': 'Lista separada por comas', 'texto': 'Texto'}


def opciones(campo):
    return [(valor, str(texto)) for valor, texto in campo.choices if valor not in ('', None)]


def defecto(modelo, nombre):
    """El valor por defecto del campo del modelo (el que se pone si la celda está vacía), o None."""
    try:
        f = modelo._meta.get_field(nombre)
    except Exception:       # noqa: BLE001  un campo solo del formulario
        return None
    if f.default is NOT_PROVIDED:
        return None
    return f.default() if callable(f.default) else f.default


def _columna(modelo, nombre, campo):
    f = modelo._meta.get_field(nombre)
    tipo = _tipo(campo)
    ayuda = strip_tags(str(campo.help_text or f.help_text or '')).strip()
    lista, ejemplo = '', ''
    if tipo == 'objeto':
        destino = campo.queryset.model
        lista = f'objetos:{etiqueta(destino)}'
        ayuda = (ayuda + ' ' if ayuda else '') + COMO_SE_ESCRIBE.get(
            etiqueta(destino), f'Tiene que existir ({destino._meta.verbose_name_plural}).')
    elif tipo == 'varios':
        destino = campo.queryset.model
        ayuda = (ayuda + ' ' if ayuda else '') + f'Tienen que existir ({destino._meta.verbose_name_plural}).'
    elif tipo == 'opcion':
        lista = f'opciones:{etiqueta(modelo)}.{nombre}'
        primera = opciones(campo)
        ejemplo = primera[0][1] if primera else ''
    elif tipo == 'si_no':
        lista, ejemplo = 'si_no', 'Sí'
    por_defecto = defecto(modelo, nombre)
    if tipo == 'opcion' and por_defecto not in (None, ''):
        visible = dict(opciones(campo)).get(por_defecto)
        if visible:
            ayuda = (ayuda + ' ' if ayuda else '') + f'Vacía: {visible}.'
    elif tipo == 'texto' and por_defecto not in (None, ''):
        ayuda = (ayuda + ' ' if ayuda else '') + f'Vacía: {por_defecto}.'
    elif tipo == 'si_no':
        # lo que pone si está vacía: el valor por defecto o, si lo calcula su regla, lo que diga el modelo (VACIAS)
        vacia = getattr(modelo, 'VACIAS', {}).get(nombre) or ('Sí' if por_defecto else 'No')
        ayuda = (ayuda + ' ' if ayuda else '') + f'Vacía: {vacia}.'
    ancho = 30 if nombre in ('comentarios', 'descripcion') else 20 if tipo in ('objeto', 'varios') else 16
    # con valor por defecto no es obligatoria: si la celda está vacía, se pone ese
    obligatoria = bool(campo.required) and tipo != 'si_no' and por_defecto in (None, '')
    return Columna(capfirst(str(f.verbose_name)), nombre, ayuda, FORMATOS[tipo], ejemplo, obligatoria=obligatoria,
                   lista=lista, ancho=ancho)


def _de_que_menu(modelo):
    """(sección, texto) de la opción del menú que es su lista sin filtros; ('Otros', '') si no tiene."""
    from django.urls import reverse

    from nucleo.menu import secciones
    url = reverse(f'{modelo._meta.app_label}:{modelo._meta.model_name}_lista')
    for seccion, _, entradas in secciones():
        for texto, nombre, filtros, *_ in entradas:
            if not filtros and reverse(nombre) == url:
                return seccion or 'Inicio', texto
    return 'Otros', ''


def _primera_frase(texto):
    """La primera frase del primer párrafo de un docstring, aunque ocupe varias líneas."""
    parrafo = ' '.join(texto.split('\n\n')[0].split())
    return re.split(r'(?<=[.!?])\s+(?=[A-ZÁÉÍÓÚÑ¿¡«(])', parrafo, maxsplit=1)[0]


def plantilla_de(modelo, formulario):
    campos = [(n, c) for n, c in formulario.base_fields.items() if not isinstance(c.widget, forms.HiddenInput)]
    columnas = tuple(_columna(modelo, n, c) for n, c in campos if n in {f.name for f in modelo._meta.get_fields()})
    seccion, menu = _de_que_menu(modelo)
    nombre = capfirst(str(modelo._meta.verbose_name_plural))
    documentacion = (modelo.__doc__ or '').strip()
    if documentacion and not documentacion.startswith(modelo.__name__ + '('):    # sin docstring, Django pone los campos
        descripcion = _primera_frase(documentacion)
    else:
        descripcion = f'Una fila por cada {modelo._meta.verbose_name}.'
    return Plantilla(slugify(str(modelo._meta.verbose_name_plural)), nombre[:31], seccion, menu, etiqueta(modelo),
                     descripcion, columnas, antes=tuple(getattr(modelo, 'HOJAS_ANTES', ()) or ()),
                     formulario=formulario)


def automaticas(escritas, otras=()):
    """Las plantillas de las páginas que no tienen una escrita a mano (otras = modelos con plantillas que se hacen
    de otra forma: las máquinas, una por categoría)."""
    con_plantilla = {p.modelo for p in escritas} | set(otras)
    # también las de NO_SE_IMPORTA y la VRF: si se importan o no se mira en cada petición (plantillas.se_importa)
    return [plantilla_de(modelo, formulario) for modelo, formulario in paginas().items()
            if etiqueta(modelo) not in con_plantilla]


def valores_de_lista(clave):
    """Los valores de una lista desplegable automática ('objetos:app.Modelo' u 'opciones:app.Modelo.campo'). Los de
    una tabla, sin lo retirado (su RETIRADOS, como en el formulario: la plantilla es para lo nuevo; las personas que
    ya no están), escritos como los busca la importación y como los escribe la exportación: lo que tiene en_celda(),
    con él; las personas, por su clave (importacion.referencias.texto_persona); los grupos de
    personas, por su ruta (personas.grupos.texto)."""
    from django.apps import apps
    tipo, _, resto = clave.partition(':')
    if tipo == 'extra':
        from nucleo.peticion import campos_personalizados
        campo = next((c for c in campos_personalizados() if str(c.pk) == resto), None)
        return campo.lista_valores if campo else []
    if tipo == 'objetos':
        modelo = apps.get_model(resto)
        objetos = modelo._default_manager.all()
        if getattr(modelo, 'RETIRADOS', None) is not None:
            objetos = objetos.filter(~modelo.RETIRADOS)
        if hasattr(modelo, 'en_celda'):
            return [o.en_celda() for o in objetos[:MAX_LISTA]]
        if resto == 'personas.Contacto':
            return [referencias.texto_persona(o) for o in objetos[:MAX_LISTA]]
        if resto == grupos.TIPO:
            return [grupos.texto(o) for o in objetos[:MAX_LISTA]]
        if hasattr(modelo, 'texto_completo'):
            # lo que no se entiende sin lo que lo rodea (una ubicación, con su sede), como en los desplegables de la web
            objetos = objetos.select_related(*modelo.LEE_TEXTO_COMPLETO)
            return [o.texto_completo() for o in objetos[:MAX_LISTA]]
        return [str(o) for o in objetos[:MAX_LISTA]]
    if tipo == 'opciones':
        app_modelo, _, campo = resto.rpartition('.')
        modelo = apps.get_model(app_modelo)
        return [texto for _, texto in opciones(paginas()[modelo].base_fields[campo])]
    return []


def tal_cual(formulario):
    """El formulario de una página para importa_global: sin lo que no deja escribir lo que trae el Excel de inventario:
    lo retirado, lo obligatorio que el Excel trae vacío y lo que las reglas de la web no admiten (una VLAN 0, un login
    con espacios, un color de tres cifras). Las del modelo tampoco se pasan (nucleo.models.tal_cual)."""
    class TalCual(formulario):
        def __init__(self, *args, **kwargs):
            super().__init__(*args, **kwargs)
            for campo in self.fields.values():
                campo.validators, campo.required = [], False

        def _sin_retirados(self):
            pass

    for nombre in formulario.base_fields:
        if hasattr(formulario, f'clean_{nombre}'):
            setattr(TalCual, f'clean_{nombre}', lambda self, n=nombre: self.cleaned_data[n])
    return TalCual


class ReglaFormulario(Regla):
    """La regla de las plantillas automáticas: cada fila, al formulario de alta de su página. Lo creado en el mismo
    libro no se completa desde otra hoja (cada tabla tiene una sola hoja automática): una fila repetida es un error."""
    completa_del_libro = False

    def __init__(self, analisis, plantilla):
        from django.apps import apps
        super().__init__(analisis, plantilla)
        self.modelo = apps.get_model(plantilla.modelo)
        self.formulario = tal_cual(plantilla.formulario) if analisis.grande else plantilla.formulario
        self.natural = clave_natural(self.modelo, set(self.columnas))
        self.texto = campo_texto(self.modelo)
        self.indices = {}

    # ------------------------------------------------------------------ buscar lo que se escribe en una celda
    def _indice(self, modelo):
        if modelo not in self.indices:
            indice = {}
            objetos = modelo._default_manager.all()
            sin_tope = (self.a.grande or getattr(self.a, 'sin_topes', False)
                        or getattr(self.a, 'segundo_plano', False))
            for o in objetos if sin_tope else objetos[:MAX_INDICE]:
                indice.setdefault(v.clave(str(o)), []).append(o)
                if etiqueta(modelo) == 'licencias.Licencia' and o.contrato:
                    # dos con el mismo producto se exportan como «producto · contrato» (exportar.Valores)
                    indice.setdefault(v.clave(f'{o} · {o.contrato}'), []).append(o)
            self.indices[modelo] = indice
        return self.indices[modelo]

    def busca(self, modelo, texto, queryset=None):
        """El objeto escrito así, entre los de queryset (todos, si no se dice); None si no hay. Invalido si hay varios.
        - Lo que tiene el gancho de_celda(texto, consulta) (un periférico, por su nº de inventario o de
          serie): lo que diga él, y nada más (su Invalido sale tal cual).
        - Una persona, como en las plantillas escritas (importacion.referencias.persona: su clave, su login, su código
          o su correo, «clave · nombre» o, sin login, su nombre), y un grupo de personas, por su ruta o su nombre
          (personas.grupos.busca): también lo que crea una hoja anterior del mismo libro (un Pendiente: de_personas).
        - Lo demás, por su nombre, su login o como se ve en la web; lo que tiene sede, también como «Sede · nombre».
          Lo que tiene RETIRADOS (una máquina, una sede, una ubicación), primero entre lo que no está retirado y, si no
          hay, entre lo retirado (en lo nuevo lo rechaza el formulario, que no lo ofrece; lo que ya está en ello sigue
          siendo «Ya está»); una máquina, también como «Nombre (retirada)» (importacion.referencias), como la escribe
          la exportación cuando otra en uso se llama igual."""
        queryset = modelo._default_manager.all() if queryset is None else queryset
        if hasattr(modelo, 'de_celda'):
            return modelo.de_celda(texto, queryset)
        if etiqueta(modelo) in DE_PERSONAS:
            try:
                return self.de_personas(modelo, texto, queryset)
            except NO_HAY:
                return None
            except VARIOS as e:
                raise v.Invalido(str(e)) from None
        retirados = getattr(modelo, 'RETIRADOS', None)
        if retirados is None:
            return self._por_su_texto(modelo, texto, queryset)
        for donde in (~retirados, retirados):
            encontrado = self._por_su_texto(modelo, texto, queryset.filter(donde))
            if encontrado is not None:
                return encontrado
        delante = referencias.sin_retirada(texto) if etiqueta(modelo) == 'maquinas.Maquina' else None
        return self._por_su_texto(modelo, delante, queryset.filter(retirados)) if delante else None

    def _por_su_texto(self, modelo, texto, queryset):
        """busca(), entre los de queryset: por su nombre, su login o como se ve en la web."""
        con_sede = de_una_sede(modelo)
        if con_sede and ' · ' in texto:
            sede, _, nombre = texto.partition(' · ')
            queryset, texto = queryset.filter(sede__nombre__iexact=sede.strip()), nombre.strip()
        consejo = f': escribe «Sede · {texto}»' if con_sede else ': escríbelo como sale en la web'
        for campo in campos_texto(modelo):
            encontrados = list(queryset.filter(**{f'{campo}__iexact': texto})[:2])
            if len(encontrados) == 1:
                return encontrados[0]
            if encontrados:
                raise v.Invalido(f'hay varios «{texto}»{consejo}')
        candidatos = [o for o in self._indice(modelo).get(v.clave(texto), []) if queryset.filter(pk=o.pk).exists()]
        if len(candidatos) > 1 and etiqueta(modelo) == 'licencias.Licencia':    # la sin contrato, por su producto
            candidatos = [o for o in candidatos if not o.contrato] or candidatos
        if len(candidatos) > 1:
            raise v.Invalido(f'hay varios «{texto}»{consejo}')
        return candidatos[0] if candidatos else None

    def de_personas(self, modelo, texto, queryset=None, del_libro=True):
        """Una persona o un grupo de personas (DE_PERSONAS) escritos en una celda, como en las plantillas escritas: el
        que es, un Pendiente si lo crea una hoja anterior de este mismo libro (con del_libro; en importa_global, que
        guarda cada fila al revisarla, ya está en la base) o None si no se escribió nada. Lanza las de personas.busqueda
        y personas.grupos (NoEncontrada / NoEncontrado, Ambigua / Ambiguo), con su mensaje."""
        if etiqueta(modelo) == 'personas.Contacto':
            return self._busca_la_persona(texto, queryset, del_libro)
        return grupos.busca(texto, self.a.pendientes if del_libro and not self.a.grande else None, queryset)

    def de_personas_o_error(self, modelo, texto, queryset=None, del_libro=True):
        """de_personas(), con lo que no está o es ambiguo como el error de la celda (Invalido), con el mensaje de las
        plantillas escritas (qué se busca y dónde están)."""
        try:
            return self.de_personas(modelo, texto, queryset, del_libro)
        except busqueda.NoEncontrada as e:
            raise v.Invalido(str(e)) from None
        except grupos.NoEncontrado as e:
            raise v.Invalido(f'{e}{referencias.DONDE_ESTAN_LOS_GRUPOS}') from None
        except VARIOS as e:
            raise v.Invalido(str(e)) from None

    def dentro(self, nombre, queryset, datos):
        """Entre qué se busca lo que escribe la columna `nombre`. Con Modelo.BUSCA_DENTRO = {campo: campo de la fila}
        (la IP de un acceso, {'ip': 'maquina'}), entre lo de lo que ya dice la fila en ese otro campo
        (las IPs de su máquina), si va antes en el formulario y es algo que ya está (datos lo trae con su id): así dos
        10.0.0.5 de dos VRF, una de cada máquina, no son ambiguas. Si no (la fila no lo dice o lo crea una hoja
        anterior), entre todos, y lo comprueba el formulario."""
        de_la_fila = (getattr(self.modelo, 'BUSCA_DENTRO', None) or {}).get(nombre)
        pk = un_id((datos or {}).get(de_la_fila)) if de_la_fila else None
        return queryset.filter(**{f'{de_la_fila}_id': pk}) if pk is not None else queryset

    def pendiente(self, modelo, texto):
        """Lo crea una hoja anterior de este mismo fichero: {'nombre': como lo escribe la fila que lo crea}."""
        return self.a.pendientes[tipo_pendiente(modelo)].get(v.clave(texto))

    def lo_crea_despues(self, nombre, destino, texto):
        """Dónde da de alta la persona que nombra el texto la hoja Personas de este mismo fichero, si va detrás de esta
        (referencias.EnElLibro), o None. Solo en una importación global (Analisis.personas_del_libro) y en un enlace
        opcional a una persona (el responsable de una sede, de una ubicación o de un grupo), si no la encuentra
        (referencias.persona: ni está ni la crea una hoja anterior) o lo que encuentra es ambiguo por otra cosa."""
        if etiqueta(destino) != 'personas.Contacto':
            return None
        f = campo_del_modelo(self.modelo, nombre)
        donde = (getattr(self.a, 'personas_del_libro', None) or {}).get(v.clave(texto))
        if donde is None or f is None or not f.null or f.related_model is self.modelo:
            return None
        try:
            self.de_personas(destino, texto)
        except busqueda.NoEncontrada:
            pass
        except (*NO_HAY, *VARIOS):
            return None             # varias que ya están (o que crea una hoja anterior): el error lo dice
        else:
            return None
        if not hasattr(self, '_orden'):
            self._orden = orden()
        try:
            return donde if self._orden.index(self.p.clave) < self._orden.index(donde.plantilla) else None
        except ValueError:
            return None

    # ------------------------------------------------------------------ de la celda al formulario
    def convierte(self, nombre, campo, bruto, pendientes, datos=None, crear=None):
        """El valor de la celda tal como lo espera el formulario (texto o lista de textos). datos = lo ya leído de
        la fila (lo que es de una sede, como el «Dentro de» de una ubicación, se busca en la sede de la fila). crear:
        donde se apunta lo que no existe y se crea al importar (CREA_SI_FALTA), si la fila puede crearlo."""
        tipo = _tipo(campo)
        if tipo == 'objeto':
            texto = v.texto(bruto)
            destino, queryset = campo.queryset.model, self.dentro(nombre, campo.queryset, datos)
            if datos and datos.get('sede') and de_una_sede(destino) and ' · ' not in texto:
                queryset = queryset.filter(sede_id=datos.get('sede'))
            if etiqueta(destino) in DE_PERSONAS:
                # una persona o un grupo de personas, como en las plantillas escritas; lo que crea una hoja anterior
                # del mismo libro (una persona por su código o su correo, un grupo por su ruta) se busca igual al
                # crear, por como lo escribe la fila que lo crea. La persona que da de alta la hoja Personas del
                # mismo fichero, que va detrás, se pone al acabar (SePoneAlAcabar)
                try:
                    objeto = self.de_personas_o_error(destino, texto, queryset)
                except v.Invalido:
                    if (donde := self.lo_crea_despues(nombre, destino, texto)) is not None:
                        raise SePoneAlAcabar(texto, donde) from None
                    raise
                if isinstance(objeto, Pendiente):
                    pendientes[nombre] = (etiqueta(destino), objeto.nombre)
                    return ''
                if objeto is None:
                    raise v.Invalido(f'no existe «{texto}» ({destino._meta.verbose_name_plural})')
                return str(objeto.pk)
            objeto = self.busca(destino, texto, queryset)
            if (objeto is not None and getattr(destino, 'RETIRADOS', None) is not None
                    and self.pendiente(destino, texto) and retirado(destino, objeto)):
                objeto = None       # lo que crea una hoja anterior del libro gana a lo retirado que se llama igual
            if objeto is not None:
                return str(objeto.pk)
            creado = self.pendiente(destino, texto)
            if creado:
                # se busca al crear por el nombre con el que lo crea su fila (no como lo escribe esta)
                pendientes[nombre] = (etiqueta(destino), creado['nombre'])
                return ''
            if crear is not None and etiqueta(destino) in CREA_SI_FALTA:
                # se crea al importar (y hasta entonces cuenta como lo que crea otra hoja: el formulario no lo mira)
                pendientes[nombre] = (etiqueta(destino), texto)
                crear[nombre] = texto
                return ''
            raise v.Invalido(f'no existe «{texto}» ({destino._meta.verbose_name_plural})')
        if tipo == 'varios':
            pks, destino = [], campo.queryset.model
            for texto in v.nombres(bruto):
                if etiqueta(destino) in DE_PERSONAS:
                    # como en las plantillas escritas, entre los que ya están (sin Pendiente: lo de varios no espera a
                    # lo que crea el libro)
                    objeto = self.de_personas_o_error(destino, texto, campo.queryset, del_libro=False)
                else:
                    objeto = self.busca(destino, texto, campo.queryset)
                if objeto is None:
                    raise v.Invalido(f'no existe «{texto}» ({destino._meta.verbose_name_plural})')
                pks.append(str(objeto.pk))
            return pks
        if tipo == 'si_no':
            return 'on' if v.si_no(bruto) else ''
        if tipo == 'opcion':
            return v.opcion(bruto, opciones(campo))
        if tipo == 'fecha':
            return v.fecha(bruto).isoformat()
        if tipo == 'entero':
            return str(v.entero(bruto))
        if tipo == 'decimal':
            return str(v.decimal(bruto))
        if tipo == 'lista':
            return ','.join(v.nombres(bruto))
        return v.texto(bruto)

    def datos(self, l):
        """(datos del formulario, campos que apuntan a algo que se crea en este mismo fichero). Lo que no existe y se
        crea al importar (un fabricante, un proveedor: CREA_SI_FALTA) va también en los pendientes, con su aviso y su
        permiso, y en l.r.datos['crear'] ({campo: nombre})."""
        datos, pendientes, crear = MultiValueDict(), {}, {}
        l.despues = {}          # importa_global: lo que nombra una hoja de después, para ponerlo al acabar
        l.segundas = {}         # la persona que da de alta la hoja Personas del fichero, al acabar: {campo: texto}
        for nombre, campo in self.formulario.base_fields.items():
            if nombre not in self.columnas:
                continue
            bruto = l.fila.datos.get(nombre)
            if v.vacio(bruto):
                if self.columnas[nombre].obligatoria:
                    l.falta(nombre)
                    continue
                if self.a.grande:           # importa_global: vacía, como estaba (un color vacío no pasa a ser el gris)
                    if _tipo(campo) != 'varios':
                        datos[nombre] = ''
                    continue
                valor = defecto(self.modelo, nombre)
                if _tipo(campo) == 'si_no':
                    datos[nombre] = 'on' if valor else ''
                elif valor not in (None, ''):
                    datos[nombre] = str(valor)
                continue
            try:
                valor = self.convierte(nombre, campo, bruto, pendientes, datos, crear)
            except SePoneAlAcabar as e:
                # la fila se crea (o se cambia) sin ella, y se pone al acabar (proceso.Analisis._segundas_pasadas)
                self.se_pone_al_acabar(l, nombre, e)
                datos[nombre] = ''
                continue
            except v.Invalido as e:
                if self.al_acabar(nombre, campo, bruto):
                    l.despues[nombre] = v.texto(bruto)
                    if _tipo(campo) != 'varios':
                        datos[nombre] = ''
                    continue
                l.error(nombre, str(e))
                continue
            if nombre in crear:
                destino = campo.queryset.model
                que = destino._meta.verbose_name
                if largo(l, nombre, crear[nombre], destino):
                    l.aviso(f'Se creará el {que} «{crear[nombre]}».')
                    self.permiso(l, CREA_SI_FALTA[etiqueta(destino)][0], f'crear el {que} «{crear[nombre]}»')
            if isinstance(valor, list):
                datos.setlist(nombre, valor)
            else:
                datos[nombre] = valor
        # los campos personalizados (no están en base_fields: el formulario los añade al crearse)
        for c in self.personalizados:
            bruto = l.fila.datos.get(c.nombre_campo)
            if v.vacio(bruto):
                if self.columnas[c.nombre_campo].obligatoria and not self.a.grande:     # obligatorio desde después
                    l.falta(c.nombre_campo)
                continue
            try:
                datos[c.nombre_campo] = dato_extra(c, bruto)
            except v.Invalido as e:
                l.error(c.nombre_campo, str(e))
        return datos, pendientes, crear

    def se_pone_al_acabar(self, l, nombre, e):
        """La persona de la columna `nombre` la da de alta la hoja Personas de este fichero, que va detrás
        (SePoneAlAcabar): se apunta en la fila (l.segundas, que va a l.r.datos['segundas']) y en la importación
        (Analisis.segundas), con su aviso."""
        l.segundas[nombre] = e.texto
        l.aviso(f'{l.titulo(nombre)}: «{e.texto}» lo crea la hoja «{e.donde.hoja}» de este fichero (fila '
                f'{e.donde.fila}): se pone al acabar de importar.')
        self.a.segundas.append(Segunda(self, l.r, nombre, e.texto, e.donde))

    def al_acabar(self, nombre, campo, bruto):
        """importa_global (y sobrescribir): ¿se pone al acabar todas las hojas lo que nombra la celda? Un enlace
        opcional a una persona o a un grupo (el responsable de una sede, de una ubicación o de un grupo) no mueve
        ninguna hoja (orden.PERSONAS_Y_GRUPOS), así que puede nombrar a quien crea una hoja de después (la de las
        personas). Solo si no está (lo que es de varios sigue siendo un error), el campo admite vacío y no es de su
        misma tabla (el «Dentro de» de un grupo va antes en su hoja); si al acabar tampoco está, es un error de la
        fila (_pon_lo_de_despues). En la página de importar, no: es un error de su fila. La persona que da de alta la
        hoja Personas del mismo fichero no llega aquí: se pone al acabar en todos los casos (se_pone_al_acabar); esto
        queda para lo demás que nombre una hoja de después."""
        from .orden import PERSONAS_Y_GRUPOS
        if not self.a.grande or _tipo(campo) != 'objeto':
            return False
        f = campo_del_modelo(self.modelo, nombre)
        if (f is None or not f.null or f.related_model is self.modelo
                or etiqueta(f.related_model) not in PERSONAS_Y_GRUPOS):
            return False
        try:
            return self.busca(f.related_model, v.texto(bruto)) is None
        except v.Invalido:
            return False

    def _pon_lo_de_despues(self, objeto, despues):
        """importa_global: lo que la fila nombra de una hoja de después (al_acabar), ya creado, en lo que creó la
        fila (sin volver a pasar por el formulario: lo demás ya se comprobó)."""
        cambios = {}
        for nombre, texto in despues.items():
            destino = self.modelo._meta.get_field(nombre).related_model
            self.indices.pop(destino, None)         # el índice es de antes de crearlo
            try:
                # una persona o un grupo, con el mensaje de las plantillas escritas si no está
                encontrado = (self.de_personas_o_error(destino, texto, del_libro=False)
                              if etiqueta(destino) in DE_PERSONAS else self.busca(destino, texto))
            except v.Invalido as e:
                raise ValidationError(f'{self.columnas[nombre].titulo}: {e}.') from None
            if encontrado is None:
                raise ValidationError(f'{self.columnas[nombre].titulo}: no existe «{texto}» '
                                      f'({destino._meta.verbose_name_plural}).')
            cambios[nombre] = encontrado
        self.modelo._default_manager.filter(pk=objeto.pk).update(**cambios)

    def ya_esta(self, formulario, pendientes):
        """El objeto que ya está en el inventario con la misma clave natural, o None. Cada campo se limpia por su
        cuenta (si ya existe, el formulario lo da por erróneo y lo quita de cleaned_data) y con el campo del modelo
        (una MAC con guiones es la misma; un rango, por su primera dirección sin mirar la máscara). Si la clave
        apunta a algo que se crea en este mismo fichero, no puede estar aún."""
        from nucleo.campos import InetField
        if not self.natural or any(n in pendientes for n in self.natural):
            return None
        filtro = {}
        for n in self.natural:
            try:
                # con el campo de la clase: el del formulario ya no ofrece lo retirado (una sede retirada), pero una
                # fila que ya está en ella sigue siendo la misma
                valor = self.formulario.base_fields.get(n, formulario.fields[n]).clean(formulario[n].data)
                campo = self.modelo._meta.get_field(n)
                if not campo.is_relation and valor not in (None, ''):
                    valor = campo.to_python(valor)
            except ValidationError:
                return None
            if valor is None or valor == '' and campo.is_relation:
                filtro[f'{n}__isnull'] = True
            elif isinstance(campo, InetField):
                filtro[f'{n}__host_es'] = str(valor.ip)
            elif isinstance(valor, str):
                filtro[f'{n}__iexact'] = valor
            else:
                filtro[n] = valor
        return self.modelo._default_manager.filter(**filtro).first()

    def comprueba(self, l):
        datos, pendientes, crear = self.datos(l)
        formulario = self.formulario(data=datos)
        if pendientes:
            # las restricciones en las que está algo que aún no existe (un segmento de un VRF nuevo) se comprueban
            # al crear: ahora el campo va vacío y chocaría con lo que no tiene VRF
            excluye = formulario._get_validation_exclusions
            formulario._get_validation_exclusions = lambda: set(excluye()) | set(pendientes)
        valido = formulario.is_valid()
        # el nombre que escribe la fila, aunque el formulario lo rechace (el de una ubicación que ya está)
        texto = (formulario.cleaned_data.get(self.texto) or datos.get(self.texto) if self.texto else None) or next(
            (v.texto(x) for x in l.fila.valores if not v.vacio(x)), '')
        l.r.texto = str(texto)
        # el objeto, como lo escribe la fila (Regla.nuevas: lo que crea esta hoja, para las de después)
        l.r.datos = {'datos': datos, 'pendientes': pendientes, 'crear': crear, 'objeto': formulario.instance,
                     'despues': getattr(l, 'despues', {}), 'segundas': getattr(l, 'segundas', {})}
        existente = self.ya_esta(formulario, pendientes)
        if self.existe(l, existente, 'la misma ' + ' y '.join(
                str(self.modelo._meta.get_field(n).verbose_name) for n in self.natural)):
            if self.a.grande:
                # importa_global: lo que ya estaba toma lo del fichero (en una instalación nueva, solo lo que trae de
                # serie: las categorías de máquina y los tipos de ubicación, con la descripción y los comentarios del
                # Excel)
                l.r.datos['existente'] = l.r.existente
            return None
        if self.natural and not self.a.grande:      # importa_global: la repetida encuentra la otra ya creada
            # lo que apunta a algo que se crea en el fichero, por su nombre (dos sedes nuevas con su «Planta 1»)
            self.unico(l, etiqueta(self.modelo), ' · '.join(
                pendientes[n][1] if n in pendientes else str(formulario.cleaned_data.get(n) or datos.get(n, ''))
                for n in self.natural), 'la fila')
        if not valido:
            for campo, errores in formulario.errors.items():
                if campo in pendientes or campo in l.faltan:
                    continue                # lo crea una hoja anterior (se comprueba al crear) o ya se dijo que falta
                for error in errores:
                    l.error(None if campo == NON_FIELD_ERRORS else campo, error)
        # lo que el formulario guarda pero avisa (un segmento de un VRF marcado «Escanear»)
        for aviso in getattr(formulario, 'avisos', list)():
            l.aviso(aviso)
        if self.texto and texto:
            return tipo_pendiente(self.modelo), str(texto)
        return None

    def _con_lo_creado(self, datos, pendientes, crear=()):
        """Los datos del formulario con lo que crearon las hojas anteriores de este fichero, ya creado, y lo que se
        crea si falta (crear: un fabricante o un proveedor nuevos; si ya lo creó otra fila, ese). Una persona o un
        grupo de personas, con la misma búsqueda que al revisar, ya en la base (de_personas)."""
        from django.apps import apps
        datos = datos.copy()
        for nombre, (destino, texto) in pendientes.items():
            modelo = apps.get_model(destino)
            self.indices.pop(modelo, None)          # el índice es de antes de crearlo
            if destino in DE_PERSONAS:
                try:
                    objeto = self.de_personas(modelo, texto, del_libro=False)
                except (*NO_HAY, *VARIOS):
                    objeto = None
            else:
                objeto = self.busca(modelo, texto)
            if objeto is None and nombre in crear:
                objeto = CREA_SI_FALTA[destino][1](texto)
            if objeto is None:
                raise ValidationError(f'No se ha creado «{texto}», que venía en este mismo fichero: mira su fila.')
            datos[nombre] = str(objeto.pk)
        return datos

    def _guarda(self, formulario):
        if not formulario.is_valid():
            columnas = {c.campo: c.titulo for c in self.p.columnas}
            raise ValidationError(' '.join(
                (f'{columnas.get(campo, campo)}: ' if campo != NON_FIELD_ERRORS else '') + ' '.join(errores)
                for campo, errores in formulario.errors.items()))
        return formulario.save()

    def crea(self, d):
        # importa_global: lo que ya estaba (lo que trae de serie), con lo del fichero
        objeto = self._guarda(self.formulario(data=self._con_lo_creado(d['datos'], d['pendientes'], d.get('crear', ())),
                                              instance=d.get('existente')))
        if d.get('despues'):
            # importa_global: lo que nombra de una hoja de después (su responsable, una persona), al acabar todas
            self.al_final.append(lambda: self._pon_lo_de_despues(objeto, d['despues']))
        return objeto

    # ------------------------------------------------------------------ «Altas y cambios»
    def _sobre(self, existente, l, d):
        """Los datos del formulario para editar lo que ya está: lo que tiene y, encima, las columnas de la hoja que
        dicen algo («(borrar)» vacía). Lo que apunta a algo que se crea en este fichero se queda como está hasta
        guardar: (datos, {campo: pendiente})."""
        inicial = self.formulario(instance=existente)
        datos, luego = MultiValueDict(), {}
        for nombre in inicial.fields:
            valor = inicial[nombre].value()
            if isinstance(valor, (list, tuple)):
                datos.setlist(nombre, [str(x) for x in valor])
            elif isinstance(valor, bool):
                datos[nombre] = 'on' if valor else ''
            else:
                datos[nombre] = '' if valor is None else valor
        for nombre in l.con_valor():
            if nombre in l.con_error or nombre not in inicial.fields:
                continue
            if nombre in d['pendientes']:
                luego[nombre] = d['pendientes'][nombre]
            elif nombre in d.get('segundas', ()):
                continue        # lo que se pone al acabar de importar (se_pone_al_acabar): hasta entonces, como está
            elif nombre in l.borrar:
                if isinstance(inicial.fields[nombre], (forms.MultipleChoiceField, forms.ModelMultipleChoiceField)):
                    datos.setlist(nombre, [])
                else:
                    datos[nombre] = ''
            else:
                datos.setlist(nombre, d['datos'].getlist(nombre))
        return datos, luego

    def cambios(self, l, existente, d):
        """Lo que cambia la fila: el formulario de su página sobre una copia de lo que ya está (las mismas
        comprobaciones que al editarla en la web), comparando lo que queda guardado (con lo que el modelo corrige al
        validar: un icono escrito sin «ti-») con lo que había. Si no cambia nada, lo que no vale no es un error."""
        datos, luego = self._sobre(existente, l, d)
        copia = copy.copy(existente)
        formulario = self.formulario(data=datos, instance=copia)
        if luego:
            excluye = formulario._get_validation_exclusions
            formulario._get_validation_exclusions = lambda: set(excluye()) | set(luego)
        if not formulario.is_valid():
            # lo que cambia: lo que no vale y no es lo que ya tenía, y lo que vale y queda distinto (changed_data
            # también trae lo que solo se escribe de otra forma: una red como texto)
            cambia = [n for n in formulario.changed_data if n in formulario.errors
                      or not (f := campo_del_modelo(self.modelo, n)) or not f.concrete
                      or not iguales(getattr(existente, f.attname), getattr(copia, f.attname))]
            if not cambia:
                # nada cambia: lo que ya está se queda como está, aunque hoy la web no lo dejaría escribir así (lo que
                # entró tal cual con importa_global: una VLAN 0, un color de tres cifras...)
                return []
            for campo, errores in formulario.errors.items():
                for error in errores:
                    l.error(None if campo == NON_FIELD_ERRORS else campo, error)
            return []
        salida = []
        for nombre in formulario.fields:
            f = campo_del_modelo(self.modelo, nombre)
            if f is None or nombre in luego or nombre in d.get('segundas', ()):
                continue
            # lo que queda distinto sin que la celda lo pida (dice_lo_mismo) es lo que la web corrige al validar
            if f.many_to_many:
                antes = list(getattr(existente, nombre).all())
                despues = list(formulario.cleaned_data.get(nombre) or [])
                if {o.pk for o in antes} != {o.pk for o in despues} and not self.dice_lo_mismo(l, nombre, existente):
                    salida.append(Cambio(nombre, l.titulo(nombre), texto_de(antes), texto_de(despues)))
            elif (f.concrete and not iguales(getattr(existente, f.attname), getattr(copia, f.attname))
                  and not self.dice_lo_mismo(l, nombre, existente)):
                salida.append(Cambio(nombre, l.titulo(nombre), self.texto_del_campo(existente, f),
                                     self.texto_del_campo(copia, f)))
        for c in getattr(formulario, 'extras', ()):         # los campos personalizados (FormularioBase)
            antes, despues = (existente.campos_extra or {}).get(c.clave), (copia.campos_extra or {}).get(c.clave)
            if not iguales(antes, despues) and not self.dice_lo_mismo(l, c.nombre_campo, existente):
                salida.append(Cambio(c.nombre_campo, l.titulo(c.nombre_campo), texto_de(c.visible(antes)),
                                     texto_de(c.visible(despues))))
        for nombre, (_, texto) in luego.items():
            f = self.modelo._meta.get_field(nombre)
            salida.append(Cambio(nombre, l.titulo(nombre), self.texto_del_campo(existente, f),
                                 f'{texto} (se crea al importar)'))
        for nombre, texto in d.get('segundas', {}).items():
            # la persona que da de alta la hoja Personas de este fichero, que va detrás: se pone al acabar
            donde = self.a.personas_del_libro[v.clave(texto)]
            salida.append(Cambio(nombre, l.titulo(nombre),
                                 self.texto_del_campo(existente, self.modelo._meta.get_field(nombre)),
                                 f'{texto} (lo crea la hoja «{donde.hoja}»: se pone al acabar)'))
        if salida:
            # lo que el formulario guarda pero avisa, como en lo nuevo (un segmento de un VRF marcado «Escanear»)
            for aviso in getattr(formulario, 'avisos', list)():
                l.aviso(aviso)
        d.update(cambio=datos, luego=luego)
        return salida

    def guarda_cambios(self, existente, d):
        """Guarda lo que cambia con el formulario de su página (como editarla en la web)."""
        return self._guarda(self.formulario(data=self._con_lo_creado(d['cambio'], d['luego'], d.get('crear', ())),
                                            instance=copy.copy(existente)))


class ReglaSegmento(ReglaFormulario):
    """Segmentos: «En el menú» vacía = Sí, salvo que el segmento contenga otros (un /16 con sus /24), contando
    los de la base y los de las filas de la hoja sin errores: se decide al acabar de leerlas (repasa), así que da lo
    mismo que el /16 vaya antes o después de sus /24. Un «Sí» o un «No» escritos se respetan. Solo en lo nuevo: en
    «Altas y cambios», la celda vacía de un segmento que ya está no lo cambia. En importa_global la celda vacía
    sigue siendo la de antes (la exportación siempre escribe Sí o No)."""

    def __init__(self, analisis, plantilla):
        super().__init__(analisis, plantilla)
        self.redes = []             # (fila revisada, red, VRF) de todas las filas de la hoja que se leen
        self.automaticas = []       # (fila revisada, red, VRF, id del VRF en la base) con «En el menú» vacía

    def comprueba(self, l):
        import ipaddress
        pendiente = super().comprueba(l)
        try:
            red = ipaddress.ip_network(v.texto(l.fila.datos.get('red')), strict=False)
        except ValueError:
            return pendiente
        datos = l.r.datos.get('datos') or {}
        nuevo_vrf = (l.r.datos.get('pendientes') or {}).get('vrf')
        vrf_id = None if nuevo_vrf else datos.get('vrf') or None
        vrf = ('nuevo', v.clave(nuevo_vrf[1])) if nuevo_vrf else vrf_id
        self.redes.append((l.r, red, vrf))
        if 'en_menu' in self.columnas and v.vacio(l.fila.datos.get('en_menu')) and not self.a.grande and datos:
            self.automaticas.append((l.r, red, vrf, False if nuevo_vrf else vrf_id))
        return pendiente

    def repasa(self, filas):
        from red.models import Segmento
        super().repasa(filas)
        for r, red, vrf, vrf_id in self.automaticas:
            if r.estado != 'nueva':
                continue
            # las filas con errores no se crean: no cuentan (las que ya están y las que cambian, sí)
            en_el_fichero = any(otra_r.estado in ('nueva', 'existe', 'cambia') and otro_vrf == vrf
                                and otra.version == red.version and otra != red and otra.subnet_of(red)
                                for otra_r, otra, otro_vrf in self.redes)
            # un VRF que se crea en este fichero aún no tiene segmentos en la base
            en_la_base = vrf_id is not False and Segmento.objects.filter(red__dentro_de_estricto=str(red),
                                                                         vrf_id=vrf_id).exists()
            if en_el_fichero or en_la_base:
                r.datos['datos']['en_menu'] = ''
                r.avisos.append('En el menú: vacía y contiene otros segmentos, así que No.')


# las automáticas con una regla propia (las escritas a mano van en reglas.REGLAS)
PROPIAS = {'red.Segmento': ReglaSegmento}


# ------------------------------------------------------------------ campos personalizados
FORMATOS_EXTRA = {'texto': 'Texto', 'texto_largo': 'Texto', 'numero': 'Número con decimales', 'si_no': 'Sí / No',
                  'fecha': 'Fecha (dd/mm/aaaa)', 'lista': 'Lista', 'url': 'URL', 'correo': 'Correo'}


def campos_por_tabla():
    """{app.Modelo: [campos personalizados]} con el nombre de su categoría ya puesto (una consulta para todas)."""
    from nucleo.peticion import campos_personalizados
    salida = {}
    for c in campos_personalizados():
        salida.setdefault(c.tabla, []).append(c)
    return salida


def campos_de_tipo(modelo):
    """(campo del modelo, campo de CampoPersonalizado) de lo que limita un campo personalizado a una parte de su tabla
    (Modelo.CAMPOS_DE_TIPO): el tipo de los periféricos, la categoría de las máquinas. (None, None) si no hay."""
    from django.apps import apps
    clase = apps.get_model(modelo) if isinstance(modelo, str) else modelo
    # las máquinas, con su categoría, aunque su modelo aún no lo diga
    defecto = ('categoria', 'categoria') if clase._meta.label == 'maquinas.Maquina' else (None, None)
    return getattr(clase, 'CAMPOS_DE_TIPO', defecto)


def columnas_extra(plantilla, campos=None):
    """Las columnas de los campos personalizados que lleva una plantilla: los generales de su tabla y los de un tipo
    (CAMPOS_DE_TIPO: un tipo de periférico, una categoría de máquina). Con el tipo fijo en la plantilla (la hoja de una
    categoría), los de ese tipo; sin él, la hoja que lleva la columna del tipo (la de todos los periféricos) lleva los
    de todos, y uno que se llama como el de otro tipo (lo que llega tal cual de una base de antes: hoy no se puede
    repetir el nombre en una tabla) lleva el tipo detrás: «Marco (Monitor)». La cabecera de uno de un tipo nunca es
    obligatoria (no se exige a toda la hoja): lo es en las filas nuevas de su tipo (la regla, fila a fila). Uno que
    se llama como otra columna lleva « (personalizado)». campos = campos_por_tabla(), si ya se tiene."""
    from collections import Counter
    campos = campos_por_tabla() if campos is None else campos
    suyos = campos.get(plantilla.modelo, ())
    if not suyos:
        return []
    del_modelo, del_campo = campos_de_tipo(plantilla.modelo)
    fijo = v.clave(plantilla.fijos.get(del_modelo, '')) if del_modelo else ''
    todos_los_tipos = not fijo and del_modelo in {c.campo for c in plantilla.columnas}

    def tipo_de(c):
        return getattr(c, del_campo) if del_campo and getattr(c, f'{del_campo}_id', None) else None
    van = [c for c in suyos if tipo_de(c) is None or todos_los_tipos or v.clave(tipo_de(c).nombre) == fijo]
    repetidos = Counter(v.clave(c.nombre) for c in van)
    titulos = {v.clave(c.titulo) for c in plantilla.columnas}
    salida = []
    for c in van:
        tipo = tipo_de(c)
        titulo = f'{c.nombre} ({tipo.nombre})' if tipo is not None and repetidos[v.clave(c.nombre)] > 1 else c.nombre
        titulo = titulo if v.clave(titulo) not in titulos else f'{titulo} (personalizado)'
        lista = 'si_no' if c.tipo == 'si_no' else f'extra:{c.pk}' if c.tipo == 'lista' else ''
        salida.append(Columna(titulo, c.nombre_campo, 'Campo personalizado' + (
            f' de los de {campo_de_tipo_texto(plantilla.modelo)} «{tipo.nombre}»' if tipo is not None else '') + '.' + (
            f' Uno de estos: {", ".join(c.lista_valores)}.' if c.tipo == 'lista' else ''),
            FORMATOS_EXTRA.get(c.tipo, 'Texto'), obligatoria=c.obligatorio and c.tipo != 'si_no' and tipo is None,
            lista=lista, ancho=18))
    return salida


def campo_de_tipo_texto(modelo):
    """Cómo se llama lo que limita un campo personalizado a una parte de su tabla: «tipo», «categoría»."""
    from django.apps import apps
    del_modelo, _ = campos_de_tipo(modelo)
    return str(apps.get_model(modelo)._meta.get_field(del_modelo).verbose_name) if del_modelo else ''


def valor_extra(campo, bruto):
    """El valor de una celda para un campo personalizado, como se guarda en campos_extra. Invalido si no vale."""
    from django.core.exceptions import ValidationError
    from django.core.validators import EmailValidator, URLValidator
    tipo = campo.tipo
    if tipo == 'si_no':
        return v.si_no(bruto)
    if tipo == 'numero':
        numero = v.decimal(bruto)
        if numero is not None:      # como en el formulario: los decimales de más, redondeados; las cifras enteras de
            try:                    # más (CampoPersonalizado.CIFRAS), error de la celda
                numero = campo.redondea(numero)
            except ValidationError as e:
                raise v.Invalido(' '.join(e.messages)) from None
        return campo.a_guardar(numero)
    if tipo == 'fecha':
        return v.fecha(bruto).isoformat()
    texto = v.texto(bruto)
    if tipo == 'lista':
        return v.opcion(texto, [(x, x) for x in campo.lista_valores])
    try:
        if tipo == 'url':
            URLValidator()(texto)
        elif tipo == 'correo':
            EmailValidator()(texto)
    except ValidationError:
        raise v.Invalido(f'«{texto}» no es {"una URL" if tipo == "url" else "un correo"} válido') from None
    return texto


def dato_extra(campo, bruto):
    """Lo mismo, como lo espera el formulario (para las plantillas automáticas)."""
    valor = valor_extra(campo, bruto)
    if campo.tipo == 'si_no':
        return 'on' if valor else ''
    return str(valor)
