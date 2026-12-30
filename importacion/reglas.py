"""
Qué se comprueba en cada fila y cómo se crea (o se cambia) lo que hay en ella, según la plantilla (máquinas,
periféricos, usuarios, aplicaciones, licencias, certificados, IPs, el catálogo del software y el software de cada
máquina, los puertos de red, la tabla de MACs de switch y los enlaces; las demás, automaticas.ReglaFormulario).

Comprobar (sin guardar nada): se leen los valores con su formato, se buscan las referencias (logins, máquinas,
ubicaciones...), se mira si ya está en el inventario (por MAC, nº de serie, nombre...) o repetida en el propio
fichero y se valida con las mismas reglas que la web. Resultado de cada fila: nueva, ya está, cambia o error.
- «Solo altas» (el modo de siempre): se crean solo las nuevas; lo que ya está no se toca («Ya está»), salvo lo que
  se avisa antes: una IP o una MAC que estaban registradas sin equipo se asignan a la máquina nueva, el certificado
  que renueva uno nuevo («Sustituye a») pasa a Retirado, y lo que se ha vuelto a ver se pone al día: un puerto
  abierto de un escaneo, una MAC vista que ya estaba (cuándo se vio) y un equipo que ya está en la cola de equipos
  descubiertos (como visto otra vez). Lo hace completa(), que proceso._crea llama también en las filas que ya están
  cuando su fila lo pide (datos['completa']).
- «Altas y cambios»: además, cada fila que ya está se compara celda a celda, solo en las columnas que trae la hoja
  (Regla.cambios): lo distinto sale «Cambia» («Campo: antes → después») y se guarda con las mismas comprobaciones
  que la web; sin nada distinto, «Ya está». Una celda vacía deja el dato como está, también en las columnas
  obligatorias, y «(borrar)» lo vacía (en una obligatoria es un error). La columna que identifica la fila con
  otras mayúsculas se guarda como viene y sale como cambio. Una columna obligatoria que la hoja no trae solo es
  error en las filas nuevas.
Permisos de quien importa: las filas nuevas, el de dar de alta su tabla (add_ o permiso_alta); las que cambian, el de
cambiarla (change_); lo que se crea aparte, el suyo (Regla.permiso).

Columna ID: toda plantilla y exportación la lleva delante, «<tabla>-<número>@<instalación>»
(texto_id). El motor la lee antes que la regla (lee_ids): de esta instalación y tabla, la fila es esa aunque cambie
lo demás (renombrar en bloque en «Altas y cambios»; en «Solo altas», «Ya está») y gana a lo que diga su clave; de
otra instalación no vale (se avisa y la fila se busca por su clave); de otra tabla o de una fila borrada, la fila da
error. Una cabecera que no es de la plantilla bloquea su hoja (todas sus filas dan error) hasta marcarla «ignorar»
en la revisión.

Valores fijos: al importar desde una lista filtrada (las MACs de una máquina), sus filtros que son columnas
de la plantilla se ponen en todas las filas de su hoja (Regla.pon_fijos), también en las que ya están (en «Altas y
cambios» sale como cambio: «Máquina: Y → X»); una celda que dice otra cosa es un error de su fila.

Lo creado en el mismo libro se completa siempre, también en «Solo altas»: la fila de una hoja posterior
que es lo mismo (por su clave: unico) que una fila nueva de una hoja anterior de la misma tabla lo completa: rellena
lo que aquella deja vacío y lo que solo añade (rellena(), completa()); sale «Completa». Si dice otra cosa que aquella
en una columna que las dos traen, es un error (serían dos cosas distintas con la misma clave). importa_global no lo
hace: allí cada fila es una fila de la base de la que viene, y una repetida es un error.

Varios valores: en «Altas y cambios», la celda de un varios a varios es la lista entera y «(borrar)» los
quita todos; las columnas con Columna.solo_anade («Comodidad: solo añade», las MACs de una máquina) nunca quitan: lo
que la fila añade a lo que ya está lo guarda completa(existente, datos), si la regla lo tiene.

Se crea si falta (Ya resueltas): el fabricante (Regla.fabricante) y el proveedor (Regla.proveedor)
que no existen se crean al importar, con aviso y su permiso; el que crea una hoja anterior del mismo fichero se usa
sin aviso. En las plantillas automáticas, igual (automaticas.CREA_SI_FALTA).

Contrato de las reglas escritas (lo siguen todas; las de otras tablas lo cumplen igual):
- comprueba(l) construye el objeto completo (cada Columna.campo, el campo del modelo con ese nombre) antes de buscar
  si ya está, deja l.r.datos = {'objeto': el objeto, <cada varios a varios por el nombre de su campo>: [lo que dice
  la celda], <cada enlace que aún no existe por el de su campo>: Pendiente o Nuevo} también cuando ya está, y entonces
  llama a self.existe(l, existente, por) y vuelve. Si llama a existe() también cuando no la encuentra
  (`if self.existe(l, existente, por): return None`, con existente None), una fila reconocida solo por su ID no pasa
  por lo que se mira en una nueva (si no, el motor la da igual por la del ID, con esos errores);
- lo que una fila que ya está solo añade (sin quitar nada) va en completa(self, existente, datos);
- en el modelo: SOLO_EXPORTACION = [('Título', 'atributo')] (con un classmethod opcional para_exportar(qs)),
  IMPORTES = ('campo',), NO_SE_IMPORTA = True y HOJAS_ANTES = ('Nombre antiguo',) (el nombre que tuvo la hoja de
  una plantilla automática); en una regla, permiso_alta = 'app.permiso' si sus filas nuevas no piden add_;
- Pendiente, PENDIENTES y real() conservan su forma (cada tabla añade su línea a PENDIENTES); Regla.proveedor(l,
  campo='proveedor') da el Proveedor, ProveedorNuevo(nombre) o None, y crea_proveedor(valor) lo da al guardar (lo
  crea, o lo encuentra si lo creó otra fila);
- la columna «ID» va la primera y una cabecera desconocida bloquea la hoja: las columnas se buscan por su título;
  Columna.alias da los títulos antiguos (con su conversión, plantillas.Alias) y el nombre del campo se lee siempre;
- toda columna que apunta a una VRF (lista 'vrf' u 'objetos:red.VRF', o un enlace a red.VRF) sale solo con «Usa VRF»;
- los filtros ocultos de una lista se llaman como su campo, y van en INICIALES si sirven de valor fijo.
Las columnas que no son un campo del modelo (la MAC de una máquina, su IP...) las compara la propia regla
(cambios() y rellena() ampliados) o, si no, no se cambian. Los IMPORTES salen en las fichas, las listas y los CSV con
la moneda y el separador de Ajustes (nucleo/formato.py), y valores.decimal los lee igual.

Las hojas se procesan en el orden de orden(): así una fila puede referirse a algo que se crea en una hoja anterior
del mismo fichero (el PC de un usuario nuevo, la VM de un ESXi nuevo, la licencia de un software): eso es un
Pendiente, que se busca al crear.
"""
import copy
import re
import uuid
from collections import Counter
from dataclasses import dataclass
from datetime import UTC, date, datetime, time, timedelta
from decimal import Decimal
from functools import cached_property

from django.contrib.auth import get_user_model
from django.core.exceptions import NON_FIELD_ERRORS, FieldDoesNotExist, ValidationError
from django.db import models
from django.db.models import Case, Count, When
from django.utils import timezone
from django.utils.text import capfirst
from openpyxl.utils.datetime import from_excel

from aplicaciones.models import (Alojamiento, Aplicacion, Criticidad, Despliegue, Entorno, EstadoAplicacion,
                                 OrigenSoftware, Software, SoftwareInstalado)
from certificados.models import Certificado, Renovacion, TipoCertificado, normaliza_hex
from conexiones.campos import lee_rangos
from conexiones.models import (Enlace, EstadoPuertoRed, MacVista, MedioEnlace, ModoPuerto, OrigenEnlace, OrigenMacVista,
                               PuertoRed)
from descubrimiento.apuntar import apunta, mira
from descubrimiento.models import CON_MAQUINA, DETECTADOS, EquipoDescubierto, EstadoDescubierto, FuenteDescubierto
from licencias.models import (AsignacionLicencia, Licencia, Periodicidad, TipoLicencia, es_vigente,
                              periodicidad_por_defecto)
from maquinas import catalogo as catalogo_maquinas
from maquinas import recursos
from maquinas.models import (MAC, Acceso, CategoriaMaquina, Cluster, EstadoMaquina, Fabricante, Maquina, Modelo,
                             OrigenAlta, SistemaOperativo, TipoAcceso, TipoMaquina)
from nucleo.models import Etiqueta, Proveedor
from perifericos.models import EstadoPeriferico, Periferico, TipoPeriferico
from personas import busqueda, grupos
from personas.models import RECONOCE, Contacto, GrupoContactos, TipoPersona, clave_de_la_persona
from red.models import VRF, DireccionIP, EstadoIP, EstadoPuerto, Protocolo, PuertoAbierto
from ubicaciones import rutas
from ubicaciones.models import Sede, Ubicacion

from . import referencias
from . import valores as v
def orden():
    """Claves de las plantillas en el orden en que se importan sus hojas: el de importacion/orden.py, por capas
    (catálogos, campos personalizados, sedes, ubicaciones, grupos, personas, clústeres, segmentos, máquinas con los
    hipervisores y los servidores delante, periféricos, IPs, aplicaciones, licencias, certificados, software...).
    Una tabla nueva se pone en su capa en orden.CAPAS."""
    from .orden import ordena
    from .plantillas import todas
    return [p.clave for p in ordena(todas())]


@dataclass(frozen=True)
class Pendiente:
    """Algo que se crea en esta misma importación, en una hoja anterior: se busca al crear por el nombre con el que
    lo crea su fila (no por como lo escribe la fila que lo usa, que puede llevar otras tildes o mayúsculas)."""
    tipo: str          # 'contacto', 'maquina', 'aplicacion', 'licencia'
    nombre: str


@dataclass(frozen=True)
class Nuevo:
    """Fabricante (y modelo) que no existen: se crean al importar."""
    fabricante: str
    modelo: str = ''


PENDIENTES = {'contacto': (Contacto, 'login', 'el usuario'), 'maquina': (Maquina, 'nombre', 'la máquina'),
              'aplicacion': (Aplicacion, 'nombre', 'la aplicación'), 'licencia': (Licencia, 'producto', 'la licencia')}
# las personas, también por su código y por su correo (personas.busqueda)
PENDIENTES.update({'contacto-codigo': (Contacto, 'codigo', 'la persona'),
                   'contacto-correo': (Contacto, 'correo', 'la persona')})
# los grupos de personas, por su nombre, que no se repite (los cita por su ruta o su nombre: personas.grupos)
PENDIENTES[grupos.TIPO] = (GrupoContactos, 'nombre', 'el grupo de personas')


def real(valor):
    """El objeto de verdad: los Pendiente se buscan ahora (ya están creados, salvo que su fila haya fallado). Si el modelo
    tiene RETIRADOS, primero el que no está retirado: la máquina nueva del libro que se llama como una retirada que ya
    estaba (el nombre de una máquina solo es único entre las no retiradas)."""
    if not isinstance(valor, Pendiente):
        return valor
    modelo, campo, que = PENDIENTES[valor.tipo]
    consulta = modelo.objects.filter(**{f'{campo}__iexact': valor.nombre})
    retirados = getattr(modelo, 'RETIRADOS', None)
    if retirados is not None:
        consulta = consulta.alias(retirado=Case(When(retirados, then=1), default=0)).order_by('retirado', 'pk')
    objeto = consulta.first()
    if objeto is None:
        raise ValidationError(f'No se ha creado {que} «{valor.nombre}», que venía en este mismo Excel: mira su fila.')
    return objeto


def largo(l, campo, valor, modelo, nombre_campo='nombre'):
    """¿Cabe en su campo? Lo que se crea aparte (un fabricante, un modelo...) no pasa por la validación de la fila."""
    maximo = modelo._meta.get_field(nombre_campo).max_length
    if valor and len(valor) > maximo:
        l.error(campo, f'«{valor[:40]}…» es demasiado largo (como mucho {maximo} caracteres)')
        return False
    return True


def crea_nuevo(valor):
    """Fabricante o modelo: el que ya hay o, si es Nuevo, lo crea (o lo encuentra, si lo creó otra fila)."""
    if not isinstance(valor, Nuevo):
        return valor
    fabricante = (Fabricante.objects.filter(nombre__iexact=valor.fabricante).first()
                  or Fabricante.objects.create(nombre=valor.fabricante))
    if not valor.modelo:
        return fabricante
    return (Modelo.objects.filter(fabricante=fabricante, nombre__iexact=valor.modelo).first()
            or Modelo.objects.create(fabricante=fabricante, nombre=valor.modelo))


@dataclass(frozen=True)
class ProveedorNuevo:
    """Proveedor que no existe: se crea al importar. de_la_hoja: lo crea la hoja «Proveedores» de este mismo fichero
    (va antes), y si su fila falla no se crea aquí con menos datos."""
    nombre: str
    de_la_hoja: bool = False

    def __str__(self):
        return self.nombre


def crea_proveedor(valor):
    """El proveedor: el que ya hay o, si es ProveedorNuevo, lo crea (o lo encuentra, si lo creó otra fila o la hoja
    «Proveedores»)."""
    if not isinstance(valor, ProveedorNuevo):
        return valor
    proveedor = Proveedor.objects.filter(nombre__iexact=valor.nombre).first()
    if proveedor is not None:
        return proveedor
    if valor.de_la_hoja:
        raise ValidationError(f'No se ha creado el proveedor «{valor}», que venía en este mismo fichero: mira su fila.')
    proveedor = Proveedor(nombre=valor.nombre)
    proveedor.full_clean()
    proveedor.save()
    return proveedor


VACIO = '(vacío)'


@dataclass(frozen=True)
class Cambio:
    """Lo que cambia en un dato de una fila que ya está («Altas y cambios»)."""
    campo: str
    titulo: str
    antes: str
    despues: str

    def __str__(self):
        return f'{self.titulo}: {self.antes} → {self.despues}'


def campo_del_modelo(modelo, campo):
    """El campo del modelo con ese nombre, o None (una columna que no es un campo: la MAC de una máquina, o lo que
    apunta al modelo desde otra tabla: las asignaciones de una licencia)."""
    try:
        f = modelo._meta.get_field(campo)
    except FieldDoesNotExist:
        return None
    return None if f.auto_created and not f.concrete else f


def iguales(a, b):
    """¿El mismo dato? Vacío es vacío (None, '' o una lista vacía); lo demás, tal cual (con sus mayúsculas)."""
    vacios = (None, '', [], ())
    if a in vacios and b in vacios:
        return True
    return a == b


def clave_de(o):
    """Lo que identifica un elemento de un varios a varios: su pk, o lo que aún no existe tal cual."""
    return ('pk', o.pk) if isinstance(o, models.Model) else ('nuevo', str(o))


def texto_de(valor):
    """Un dato, como se lee en la revisión («Campo: antes → después»)."""
    if isinstance(valor, (list, tuple, set)):
        return ', '.join(texto_de(x) for x in valor) or VACIO
    if valor is None or valor == '':
        return VACIO
    if isinstance(valor, bool):
        return 'Sí' if valor else 'No'
    if isinstance(valor, datetime):
        # como la exportación: la hora que se repite al volver al horario de invierno, con su desfase (si no, el
        # cambio de una 02:30 a la otra diría lo mismo a los dos lados). exportar importa este módulo: aquí dentro
        from .exportar import con_hora
        return con_hora(valor)
    if isinstance(valor, date):
        return f'{valor:%d/%m/%Y}'
    if isinstance(valor, Decimal):
        return f'{valor.normalize():f}'
    if isinstance(valor, Pendiente):
        return valor.nombre
    if isinstance(valor, Nuevo):
        return f'{valor.fabricante} {valor.modelo}'.strip()
    return str(valor)


def texto_del_campo(objeto, f):
    """El dato de un campo de un objeto, con el texto de sus opciones."""
    from nucleo.campos import VariasOpcionesField
    if f.is_relation:
        return texto_de(getattr(objeto, f.name))
    valor = getattr(objeto, f.attname)
    if isinstance(f, VariasOpcionesField):
        return texto_de(f.texto(valor))
    if f.choices and valor not in (None, ''):
        return texto_de(str(dict(f.flatchoices).get(valor, valor)))
    return texto_de(valor)


def crea_luego(valor):
    """Lo que una fila que cambia nombra y aún no existe, al guardarla: lo que creó otra hoja (Pendiente; la licencia
    de la hoja «Licencias», LicenciaNueva), el fabricante o el modelo (Nuevo), el proveedor (ProveedorNuevo), el
    software (SoftwareNuevo) o el puerto de red de la hoja «Puertos» (PuertoNuevo, en su equipo). El «Sustituye a» que
    es otra fila de la hoja de certificados (AnteriorDeLaHoja) lo pone su regla (ReglaCertificado.guarda_cambios)."""
    if isinstance(valor, SoftwareNuevo):
        return software_real(valor)
    if isinstance(valor, PuertoNuevo):
        return puerto_real(valor)
    if isinstance(valor, ProveedorNuevo):
        return crea_proveedor(valor)
    if isinstance(valor, LicenciaNueva):
        return licencia_real(valor)
    return crea_nuevo(real(valor))


# lo que aún no existe y se crea al guardar la fila (en la revisión, «(se crea al importar)»)
def _sin_crear(valor):
    return isinstance(valor, (Pendiente, Nuevo, SoftwareNuevo, ProveedorNuevo, LicenciaNueva, AnteriorDeLaHoja,
                              PuertoNuevo))


def lo_mismo(a, b):
    """¿Dicen lo mismo dos filas? Como iguales(), y lo escrito (un nombre, lo que aún no existe) sin mirar mayúsculas,
    tildes ni espacios de más, como se reconocen las filas."""
    if iguales(a, b):
        return True
    if isinstance(a, models.Model) and isinstance(b, models.Model):
        return False                        # dos del inventario: o son el mismo o no (dos «CPD» de dos sedes)
    if isinstance(a, (str, models.Model)) or _sin_crear(a):
        return v.clave(texto_de(a)) == v.clave(texto_de(b))
    return False


@dataclass
class Revisada:
    """Una fila comprobada."""
    hoja: str
    numero: int
    valores: tuple = ()
    estado: str = 'nueva'               # nueva / existe / cambia / completa / error
    texto: str = ''                     # qué es: «OFICINAPC042»
    errores: list = None
    avisos: list = None
    existente: object = None
    por: str = ''                       # por qué se sabe que ya está: «la misma MAC»
    datos: dict = None
    cambios: list = None                # [Cambio] de una fila que cambia (o que completa lo que crea otra hoja)
    faltan: list = None                 # los errores de las obligatorias vacías: solo cuentan en las filas nuevas
    creada: object = None               # al crearla (proceso._crea_fila): el objeto, o el error si falló
    tareas: list = None                 # lo que hay que hacer con ella al acabar su hoja
    dice: frozenset = frozenset()       # las columnas que dicen algo en la fila (con «(borrar)»)
    fijos: dict = None                  # lo que pone sola su plantilla (Plantilla.fijos: la categoría, el tipo)
    del_libro: list = None              # [(fila de una hoja anterior que crea lo mismo, el error si no se completa)]
    completa_a: object = None           # «Completa»: la fila de una hoja anterior que crea lo que esta completa

    def __post_init__(self):
        self.errores, self.avisos, self.datos, self.cambios, self.faltan, self.tareas = [], [], {}, [], [], []
        self.fijos, self.del_libro = {}, []

    @property
    def color(self):
        return {'nueva': 'green', 'existe': 'azure', 'cambia': 'orange', 'completa': 'teal',
                'error': 'red'}[self.estado]

    @property
    def estado_texto(self):
        return {'nueva': 'Nueva', 'existe': 'Ya está', 'cambia': 'Cambia', 'completa': 'Completa',
                'error': 'Error'}[self.estado]


class Lector:
    """Los valores de una fila, convertidos según su formato, con los errores apuntados por columna."""

    def __init__(self, regla, fila, revisada):
        self.regla, self.fila, self.r = regla, fila, revisada
        self.con_error = set()
        self.errores_de = {}        # columna -> los errores de la fila que son de ella
        self.faltan = set()         # las obligatorias vacías (o que la hoja no trae)
        self.borrar = set(getattr(fila, 'borrar', ()))     # las celdas que dicen «(borrar)» (llegan vacías)
        self.ignoradas = set()      # las celdas que la regla no tiene en cuenta (ignora()): como si estuvieran vacías
        self.por_id = None          # lo que es la fila por su columna ID (de esta instalación y tabla), si la trae
        self.avisos_de = {}         # aviso -> su columna: en lo que ya está, solo si cambia (Regla.ya_no_esta)

    def __call__(self, campo, conversor=v.texto, *args):
        c = self.regla.columnas.get(campo)
        bruto = self.fila.datos.get(campo) if c else None
        if c and c.obligatoria and v.vacio(bruto):
            self.falta(campo)
            return conversor(None, *args)
        try:
            return conversor(bruto, *args)
        except v.Invalido as e:
            self.error(campo, str(e))
            return None

    def falta(self, campo):
        """Una columna obligatoria vacía (o que la hoja no trae): error, pero solo si la fila es nueva. En una que ya
        está, vacía es «no cambia» y que falte la columna, también."""
        antes = len(self.r.errores)
        self.faltan.add(campo)
        self.error(campo, 'falta (es obligatoria)' if campo in self.fila.datos
                   else 'falta: la hoja no tiene esta columna, y es obligatoria en las filas nuevas')
        self.r.faltan.extend(self.r.errores[antes:])

    def vacia(self, campo):
        """¿La celda no dice nada? (Vacía, o la hoja no tiene la columna, o la regla la ignora; «(borrar)» sí dice
        algo.)"""
        return campo not in self.borrar and (campo in self.ignoradas or v.vacio(self.fila.datos.get(campo)))

    def ignora(self, campo):
        """Lo que dice esa celda no cuenta: como si estuviera vacía (en «Altas y cambios», no cambia lo que ya está)."""
        self.ignoradas.add(campo)

    def con_valor(self):
        """Las columnas de la hoja que dicen algo en esta fila (con «(borrar)»): las que cambian lo que ya está."""
        return [campo for campo in self.fila.datos if not self.vacia(campo)]

    def titulo(self, campo):
        if campo in self.regla.columnas:
            return self.regla.columnas[campo].titulo
        try:
            return capfirst(self.regla.modelo._meta.get_field(campo).verbose_name)
        except Exception:       # noqa: BLE001
            return campo

    def error(self, campo, texto):
        """campo=None: un error de toda la fila (no de una columna)."""
        if campo:
            self.con_error.add(campo)
            self.errores_de.setdefault(campo, []).append(f'{self.titulo(campo)}: {texto}')
        self.r.errores.append(f'{self.titulo(campo)}: {texto}' if campo else texto)

    def aviso(self, texto):
        self.r.avisos.append(texto)

    def valida(self, objeto, excluir=(), apunta=True):
        """Las mismas comprobaciones que la web (las del modelo y las de la base de datos). Con apunta=False, no apunta
        los errores en la fila: devuelve el ValidationError (o None), para apuntarlo luego con apunta()."""
        try:
            objeto.full_clean(exclude=sorted(set(excluir) | self.con_error))
        except ValidationError as e:
            if not apunta:
                return e
            self.apunta(e)
        return None

    def apunta(self, error):
        for campo, mensajes in error.message_dict.items():
            for mensaje in mensajes:
                self.error(None if campo == NON_FIELD_ERRORS else campo, mensaje)


ID_EXPORTADO = re.compile(r'([a-z][a-z0-9_]*)-([0-9]{1,18})@([0-9a-f-]{32,36})', re.IGNORECASE)


def texto_id(objeto, instalacion):
    """La columna ID de una fila: «<tabla>-<número>@<id de la instalación>» (maquina-23@…)."""
    return f'{objeto._meta.model_name}-{objeto.pk}@{instalacion}'


def lee_texto_id(texto):
    """(tabla, número, instalación) de un ID, o None si no lo es."""
    encontrado = ID_EXPORTADO.fullmatch(texto.strip())
    if not encontrado:
        return None
    try:
        instalacion = uuid.UUID(encontrado.group(3))
    except ValueError:
        return None
    return encontrado.group(1).lower(), int(encontrado.group(2)), instalacion


class Regla:
    modelo = None
    permiso_alta = None         # el permiso que piden sus filas nuevas, si no es el add_ de su modelo
    completa_del_libro = True   # lo que crea una hoja anterior del mismo fichero, una fila de esta lo completa

    def __init__(self, analisis, plantilla):
        self.a, self.p = analisis, plantilla
        self.columnas = {c.campo: c for c in plantilla.columnas}
        self.al_final = []
        self._catalogos = {}
        self.bloquean = []          # las cabeceras de la hoja que no son de la plantilla y no se han ignorado
        self._por_id = {}           # número de la fila -> (objeto de su ID, error del ID, aviso del ID)
        self.fijos = {}             # lo que fija la lista filtrada desde la que se importa: {campo: texto}
        self._fijos_mal = {}        # número de la fila -> [errores: la celda dice otra cosa que lo fijo]
        self._personas = {}         # lo encontrado de las personas en esta hoja: texto sin mayúsculas -> persona
        self._retiradas = set()     # las máquinas que busca_maquina encontró entre las retiradas (sus ids)
        self._varias_retiradas = set()      # y los nombres que eran de varias retiradas: (clave, física)

    def del_catalogo(self, modelo, cuantos=1, *condiciones, **filtro):
        """Lo que se busca en un catálogo (categorías, clústeres, fabricantes, modelos, ubicaciones, etiquetas), una
        vez por hoja: sus filas repiten los mismos nombres y mientras se revisa no se crea nada. cuantos=1: el primero
        (o None); si no, una lista de hasta `cuantos`. condiciones: Q además del filtro (sin las retiradas...)."""
        clave = (modelo, cuantos, condiciones, tuple(sorted(filtro.items())))
        if clave not in self._catalogos:
            encontrados = list(modelo.objects.filter(*condiciones, **filtro)
                               .select_related(*modelo.RELACIONADOS)[:cuantos])
            self._catalogos[clave] = (encontrados[0] if encontrados else None) if cuantos == 1 else encontrados
        return self._catalogos[clave]

    def nuevas(self, modelo):
        """Lo que crearán las hojas de ese modelo (app.Modelo) de este mismo fichero que ya se han revisado (van
        antes): los objetos de sus filas nuevas, como los escriben esas filas. Con grande, ya están creados."""
        return [f.datos['objeto'] for h in self.a.hojas if not self.a.grande and h.plantilla.modelo == modelo
                for f in h.filas if f.estado == 'nueva' and f.datos.get('objeto') is not None]

    @cached_property
    def personalizados(self):
        """Los campos personalizados de su tabla que lleva la hoja, leídos una vez por hoja (no en cada fila)."""
        from nucleo.peticion import campos_personalizados
        return [c for c in campos_personalizados(self.p.modelo) if c.nombre_campo in self.columnas]

    def prepara(self, hoja):
        """Antes de las filas (las aplicaciones apuntan los nombres de su hoja)."""

    def pon_fijos(self, hoja):
        """Lo que fija la lista filtrada desde la que se importa (self.fijos, {campo: texto como lo escribe la
        exportación}), en todas las filas de la hoja, antes de revisarlas: en una celda vacía (o una columna que la
        hoja no trae) se pone; una celda que dice otra cosa (también «(borrar)») es un error de su fila. Así vale
        para las filas nuevas y para las que ya están (en «Altas y cambios», «Máquina: Y → X»)."""
        fijos = {campo: texto for campo, texto in self.fijos.items() if campo in self.columnas}
        for fila in hoja.filas:
            for campo, texto in fijos.items():
                dice = '(borrar)' if campo in fila.borrar else v.texto(fila.datos.get(campo))
                if dice and v.clave(dice) != v.clave(texto):
                    self._fijos_mal.setdefault(fila.numero, []).append(
                        f'{self.columnas[campo].titulo}: dice «{dice}», y la lista filtrada desde la que se importa '
                        + (f'pone «{texto}» (valor fijo): déjala vacía o pon «{texto}».' if texto
                           else 'la deja vacía (valor fijo): déjala vacía.'))
                else:
                    fila.datos[campo] = texto
        # lo fijo ya no falta en ninguna fila
        puestas = {self.columnas[campo].titulo for campo in fijos}
        hoja.faltan = [t for t in hoja.faltan if t not in puestas]

    def lee_ids(self, hoja):
        """La columna ID de cada fila de la hoja, antes de revisarlas (lo de esta instalación y tabla, con una sola
        consulta para toda la hoja):
        - de esta instalación y de esta tabla: la fila es esa, aunque cambie todo lo demás (gana a su clave);
        - de otra instalación: no vale aquí; la fila se busca por su clave, con aviso;
        - de otra tabla (un ID copiado de otra hoja) o de una fila que ya no existe: error de la fila;
        - «(borrar)» o algo que no es un ID: error de la fila."""
        leidos, buscar = {}, set()
        for fila in hoja.filas:
            bruto = v.texto(fila.datos.get('id'))
            if 'id' in fila.borrar:
                leidos[fila.numero] = (None, 'ID: «(borrar)» no vale aquí: el ID no se borra (déjalo como salió al '
                                             'exportar, o vacío en lo nuevo).', None)
            elif bruto:
                partes = lee_texto_id(bruto)
                leidos[fila.numero] = (bruto, partes)
                if partes and partes[2] == self.a.instalacion and partes[0] == self.modelo._meta.model_name:
                    buscar.add(partes[1])
        encontrados = self.modelo._default_manager.in_bulk(sorted(buscar)) if buscar else {}
        tabla, que = self.modelo._meta.model_name, self.modelo._meta.verbose_name_plural
        for numero, leido in leidos.items():
            if len(leido) == 3:
                self._por_id[numero] = leido
                continue
            bruto, partes = leido
            if partes is None:
                self._por_id[numero] = (None, f'ID: «{bruto}» no es un ID de una exportación (tabla-número@'
                                              'instalación): en lo nuevo, déjalo vacío.', None)
            elif partes[2] != self.a.instalacion:
                self._por_id[numero] = (None, None, f'El ID «{bruto}» es de otra instalación: aquí no vale, y la fila '
                                                    'se busca por lo demás (su nombre, su nº de serie...).')
            elif partes[0] != tabla:
                self._por_id[numero] = (None, f'ID: «{bruto}» es de otra tabla ({partes[0]}), no de {que}: '
                                              '¿se copió de otra hoja?', None)
            elif partes[1] not in encontrados:
                self._por_id[numero] = (None, f'ID: «{bruto}» ya no está en el inventario (se borró): para darlo de '
                                              'alta otra vez, deja el ID vacío.', None)
            else:
                self._por_id[numero] = (encontrados[partes[1]], None, None)

    def revisa(self, hoja, fila):
        r = Revisada(hoja.titulo, fila.numero, fila.valores)
        l = Lector(self, fila, r)
        l.por_id, error_id, aviso_id = self._por_id.get(fila.numero, (None, None, None))
        # lo que impide importar la fila, sea nueva o ya esté (en «Solo altas» también)
        fatales = [error_id] if error_id else []
        fatales += self._fijos_mal.get(fila.numero, [])
        if self.bloquean:
            fatales.insert(0, 'La hoja tiene columnas que no son de la plantilla ('
                           + ', '.join(f'«{c}»' for c in self.bloquean)
                           + '): márcalas «Ignorar» en la revisión o corrígelas en el fichero.')
        r.fijos = dict(self.p.fijos)
        pendiente = self.comprueba(l)
        r.dice = frozenset(l.con_valor())
        if l.por_id is not None and r.existente != l.por_id:
            # la regla no lo ha mirado (no llamó a existe() sin encontrarla por su clave): gana el ID igual
            self.existe(l, r.existente, r.por)
        if r.existente is not None and self.a.grande:
            # importa_global: lo que ya ha creado ella misma no puede «estar ya» (serían dos filas en una) y una fila
            # con errores no se da por buena porque ya esté
            creada = self.a.creados.get((r.existente._meta.label, r.existente.pk))
            if creada:
                r.errores.append(f'Repetida en el fichero: es la misma que la {creada} ({r.por}).')
            r.existente = None if r.errores else r.existente
        antes = self.del_libro(l)
        if antes is None and r.existente is not None and not r.errores:
            # lo creado por esta misma fila en la primera lectura de su hoja, sin las columnas que aún no se conocían
            # (proceso.Analisis._revisa_global): esta lo completa con ellas, en los dos modos
            antes = getattr(self.a, 'de_la_primera', {}).get((r.existente._meta.label, r.existente.pk))
        if antes is not None:
            self.completa_lo_del_libro(l, antes)
        elif r.existente is not None:
            self.revisa_existente(l)
        elif motivo := self.sin_permiso('alta'):
            # dar de alta lo de la hoja (add_ o el permiso_alta de la regla): sin él, no hace falta mirar nada más
            r.estado, r.errores = 'error', [motivo]
        elif r.errores or fatales:
            r.estado = 'error'
        elif pendiente:
            self.a.pendientes[pendiente[0]][v.clave(pendiente[1])] = {
                'nombre': pendiente[1], 'tipo': pendiente[2] if len(pendiente) > 2 else None}
        if aviso_id:
            r.avisos.insert(0, aviso_id)
        if fatales:
            r.estado, r.cambios, r.errores = 'error', [], [*fatales, *r.errores]
        return r

    def revisa_existente(self, l):
        """Una fila que ya está. En «Solo altas» no se toca: «Ya está», sin los errores ni los avisos de lo que haría
        si fuera nueva. En «Altas y cambios», lo que cambian sus celdas (cambios()): «Cambia» si cambia algo y quien
        importa puede cambiar esa tabla; «Ya está» si no cambia nada; «Error» si algo de lo que trae no vale. Las
        obligatorias vacías (o que la hoja no trae) no cuentan; «(borrar)» en una obligatoria, sí."""
        r = l.r
        if not self.a.cambia:
            r.estado, r.errores, r.avisos = 'existe', [], []
            return
        r.errores = [e for e in r.errores if e not in r.faltan]
        # una celda que dice lo mismo que ya tiene (lo que se exportaría ahora) no es un error aunque hoy no valdría
        # (lo que entró tal cual con importa_global: una sede retirada, una IP en conflicto...): no cambia nada. Si la
        # fila cambia otra cosa, sí lo es (como en la web, que no deja guardar lo que no vale)
        quitados = [e for c in self.como_ahora(l, r.existente) for e in l.errores_de.get(c, ())]
        r.errores = [e for e in r.errores if e not in quitados]
        self.una_vez(l)
        for campo in sorted(l.borrar):
            if campo in self.columnas and self.columnas[campo].solo_anade:
                l.error(campo, '«(borrar)» no vale: esta columna solo añade (lo que ya tiene se quita en su ficha)')
            elif campo in self.columnas and self.no_se_vacia(campo):
                l.error(campo, '«(borrar)» no vale: no se puede quedar vacía')
        if not r.errores:
            r.cambios = self.cambios(l, r.existente, r.datos)
        if quitados and r.cambios:
            r.errores = [*quitados, *r.errores]
        # el aviso de una persona que ya no está (ya_no_esta), solo si su columna cambia
        cambian = {c.campo for c in r.cambios}
        r.avisos = [a for a in r.avisos if a not in l.avisos_de or l.avisos_de[a] in cambian]
        if r.errores:
            r.estado, r.cambios = 'error', []
        elif not r.cambios:
            r.estado = 'existe'
        elif motivo := self.sin_permiso('cambio'):
            r.estado, r.errores, r.cambios = 'error', [motivo], []
        else:
            r.estado = 'cambia'

    def como_ahora(self, l, existente):
        """Las columnas con errores de la fila cuya celda dice lo mismo que la exportación de lo que ya está (sin mirar
        mayúsculas, tildes ni espacios)."""
        return [c for c in l.con_error if c in self.columnas and c not in l.borrar and c != 'id'
                and v.clave(v.texto(l.fila.datos.get(c))) == v.clave(self.texto_ahora(existente, c))]

    def texto_ahora(self, existente, campo):
        """Lo que se exportaría ahora en esa columna de lo que ya está (exportar.Valores), como texto."""
        if not hasattr(self, '_valores'):
            from .exportar import Valores
            self._valores = Valores(None)
        return v.texto(self._valores.de(existente, campo))

    def dice_lo_mismo(self, l, campo, existente):
        """¿La celda de esa columna no dice nada (o la hoja no la trae) o dice justo lo que se exportaría ahora de lo
        que ya está? Entonces lo que cambia en ese campo no lo pide el fichero: es lo que corrige la web al validar
        (un color en minúsculas, el gris de uno vacío) y no cuenta como cambio (fusionar lo exportado de aquí no
        cambia nada). Al guardar otro cambio de la fila, se corrige igual que al editarla en la web."""
        if campo in l.borrar:
            return False
        return l.vacia(campo) or v.texto(l.fila.datos.get(campo)) == self.texto_ahora(existente, campo)

    def una_vez(self, l):
        """En «Altas y cambios», dos filas del fichero (de la misma hoja o de otra de la misma tabla) que son lo mismo
        que ya está: la segunda es un error, porque pisaría lo que cambia la primera. Las reglas escritas ya lo miran
        por su clave (unico); esto cubre también lo que se reconoce por otra clave y las automáticas."""
        r = l.r
        k = ('existente', self.modelo._meta.label, r.existente.pk)
        if k not in self.a.vistos:
            self.a.vistos[k] = f'hoja «{r.hoja}», fila {r.numero}'
        elif not any(e.startswith('Repetida en el fichero') for e in r.errores):
            l.error(None, f'Repetida en el fichero: «{r.existente}» ya está en la {self.a.vistos[k]}.')

    def no_se_vacia(self, campo):
        """¿La columna no admite «(borrar)»? Las obligatorias y las de un campo del modelo que no puede quedarse
        vacío (un estado; Sí / No sí: «(borrar)» es No)."""
        if self.columnas[campo].obligatoria:
            return True
        f = campo_del_modelo(self.modelo, campo)
        return f is not None and not f.blank and not isinstance(f, models.BooleanField)

    def cambios(self, l, existente, datos):
        """«Altas y cambios»: [Cambio] de una fila que ya está, comparando celda a celda solo las columnas que trae la
        hoja y dicen algo (vacía = no cambia; «(borrar)» = vacía). Los campos del modelo salen de datos['objeto'] (o de
        datos[campo], si lo que dice la celda aún no existe: Pendiente o Nuevo), los varios a varios de datos[campo] y
        los campos personalizados de campos_extra. Lo cambiado se valida como en la web (full_clean) sobre una copia
        de lo que ya está, que queda en datos['cambiado'] para guarda_cambios(); si no cambia nada, lo que no vale no
        es un error: lo que ya está no se toca, aunque hoy la web no dejaría escribirlo así (lo que entró tal cual con
        importa_global: una VLAN 0, un color de tres cifras...), y fusionar lo que se exportó de aquí no cambia nada.
        Las reglas lo amplían para sus columnas que no son campos del modelo."""
        if 'objeto' not in datos:
            # una regla que aún no sigue el contrato: no se sabe qué dice la fila
            l.aviso('Esta hoja todavía no cambia lo que ya está: la fila no se toca.')
            return []
        objeto, cambiado = datos['objeto'], copy.copy(existente)
        campos, varios, anade, luego, extras = [], {}, {}, {}, []
        personalizados = {c.nombre_campo: c for c in self.personalizados}
        for campo in l.con_valor():
            if campo in l.con_error:
                continue
            if campo in personalizados:
                extras.append(personalizados[campo])
                continue
            f = campo_del_modelo(self.modelo, campo)
            if f is None or f.primary_key or not (f.concrete or f.many_to_many):
                continue
            if f.many_to_many and campo in self.columnas and self.columnas[campo].solo_anade:
                anade[campo] = list(datos.get(campo) or [])     # «solo añade»: se suma a lo que tiene
                continue
            if f.many_to_many:
                varios[campo] = list(datos.get(campo) or [])    # la lista entera; «(borrar)», ninguno
                continue
            if f.is_relation:
                valor = datos[campo] if campo in datos else getattr(objeto, f.name)
                if _sin_crear(valor):
                    luego[campo] = valor
                else:
                    setattr(cambiado, f.name, valor)
            else:
                setattr(cambiado, f.attname, getattr(objeto, f.attname))
            campos.append(f)
        if extras:
            guardados = dict(existente.campos_extra or {})
            for c in extras:
                if c.nombre_campo in l.borrar:
                    guardados.pop(c.clave, None)
                elif c.clave in (objeto.campos_extra or {}):
                    guardados[c.clave] = objeto.campos_extra[c.clave]
            cambiado.campos_extra = guardados
        invalido = l.valida(cambiado, excluir=list(luego), apunta=False)
        salida = []
        for f in campos:
            if f.name in luego:
                salida.append(Cambio(f.name, l.titulo(f.name), texto_del_campo(existente, f),
                                     f'{texto_de(luego[f.name])} (se crea al importar)'))
            elif (not iguales(getattr(existente, f.attname), getattr(cambiado, f.attname))
                  and not self.dice_lo_mismo(l, f.name, existente)):
                salida.append(Cambio(f.name, l.titulo(f.name), self.texto_del_campo(existente, f),
                                     self.texto_del_campo(cambiado, f)))
                if f.name == 'ubicacion':
                    self.no_retirada(l, cambiado.ubicacion)     # como en lo nuevo: lo retirado ya no se ofrece
        for campo, nuevos in list(varios.items()):
            antes = list(getattr(existente, campo).all())
            if {clave_de(o) for o in antes} == {clave_de(o) for o in nuevos}:
                del varios[campo]
            else:
                salida.append(Cambio(campo, l.titulo(campo), texto_de(antes), texto_de(nuevos)))
        for campo, nuevos in list(anade.items()):
            antes = list(getattr(existente, campo).all())
            ya = {clave_de(o) for o in antes}
            anade[campo] = [o for o in nuevos if clave_de(o) not in ya]
            if anade[campo]:
                salida.append(Cambio(campo, l.titulo(campo), texto_de(antes), texto_de(antes + anade[campo])))
            else:
                del anade[campo]
        for c in extras:
            antes, despues = (existente.campos_extra or {}).get(c.clave), cambiado.campos_extra.get(c.clave)
            if not iguales(antes, despues) and not self.dice_lo_mismo(l, c.nombre_campo, existente):
                salida.append(Cambio(c.nombre_campo, l.titulo(c.nombre_campo), texto_de(c.visible(antes)),
                                     texto_de(c.visible(despues))))
        if invalido is not None:
            if salida:          # lo que no vale, si algo cambia: como en la web
                l.apunta(invalido)
            return []
        # lo que añaden las reglas después (completa(): la MAC de una máquina) no hace guardar la fila otra vez
        datos.update(cambiado=cambiado, varios=varios, anade=anade, luego=luego, guardar=bool(salida))
        return salida

    def texto_del_campo(self, objeto, f):
        """texto_del_campo(); una máquina, como la escribe la exportación (nombre_maquina): «PC-01 (retirada) → PC-01»."""
        valor = getattr(objeto, f.name) if f.is_relation else None
        return self.nombre_maquina(valor) if isinstance(valor, Maquina) else texto_del_campo(objeto, f)

    def guarda_cambios(self, existente, datos):
        """Guarda una fila que cambia (la copia de cambios()): crea lo que aún no existe, la valida otra vez y pone
        sus varios a varios (o les añade lo de las columnas «solo añade»). Si solo cambia lo que añade la regla
        (completa(), que llama el motor después), la fila no se vuelve a guardar."""
        objeto = datos['cambiado']
        if datos.get('guardar', True):
            for campo, valor in datos['luego'].items():
                setattr(objeto, campo, crea_luego(valor))
            objeto.full_clean()
            objeto.save()
        for campo, valores in datos['varios'].items():
            getattr(objeto, campo).set([crea_luego(x) for x in valores])
        for campo, valores in datos.get('anade', {}).items():
            getattr(objeto, campo).add(*[crea_luego(x) for x in valores])
        return objeto

    # ------------------------------------------------------------------ lo creado en el mismo libro
    def del_libro(self, l):
        """La fila nueva de una hoja anterior de este fichero que es lo mismo que esta (la ha visto unico() por su
        clave), si esta la puede completar; si no (se parece a dos, ya está en el inventario por otra clave o la regla
        no sigue el contrato: sin datos['objeto']), lo repetido vuelve a ser un error de la fila."""
        r = l.r
        if not r.del_libro:
            return None
        antes = {id(a): a for a, _ in r.del_libro}
        if self.completa_del_libro and len(antes) == 1 and r.existente is None and r.datos.get('objeto') is not None:
            a = next(iter(antes.values()))
            if a.datos.get('objeto') is not None:
                return a
        for _, error in r.del_libro:
            if error not in r.errores:
                l.error(None, error)
        return None

    def completa_lo_del_libro(self, l, antes):
        """La fila es lo que crea `antes`, una fila nueva de una hoja anterior de este fichero: lo completa, en los dos
        modos, con lo que aquella deja vacío (rellena()). «Completa» si aporta algo y «Ya está» si no. Una celda
        vacía (o una obligatoria que falta) no rellena nada. Pide el permiso de dar de alta su tabla, como
        lo nuevo: completa algo que se crea en esta importación."""
        r = l.r
        r.completa_a, r.por = antes, f'lo crea la hoja «{antes.hoja}», fila {antes.numero}'
        r.errores = [e for e in r.errores if e not in r.faltan]
        if not r.errores:
            r.cambios = self.rellena(l, antes)
            if r.errores:       # dice otra cosa que aquella: por qué se ha tomado por la misma
                r.errores[:0] = [error for _, error in r.del_libro if error not in r.errores]
        if r.errores:
            r.estado, r.cambios = 'error', []
        elif not r.cambios:
            r.estado = 'existe'
        elif motivo := self.sin_permiso('alta'):
            r.estado, r.errores, r.cambios = 'error', [motivo], []
        else:
            r.estado = 'completa'

    def rellena(self, l, antes):
        """[Cambio] de lo que esta fila pone en lo que crea `antes`: cada columna que dice algo aquí y que aquella
        dejó vacía (o no traía), los varios a varios que añade y los campos personalizados. Lo que las dos dicen y no
        es lo mismo (ni lo que pone sola cada plantilla: dos categorías) es un error: serían dos cosas distintas con
        la misma clave. Lo que se pone queda en datos (rellena, anade, extras) para guarda_relleno(). Las reglas lo
        amplían para sus columnas que no son campos del modelo (lo que solo añade, en completa())."""
        datos, suyos = l.r.datos, antes.datos
        objeto, suyo = datos['objeto'], suyos['objeto']
        donde = f'la hoja «{antes.hoja}», fila {antes.numero}, que lo crea'
        for k in sorted(set(self.p.fijos) & set(antes.fijos)):
            if v.clave(str(self.p.fijos[k])) != v.clave(str(antes.fijos[k])):
                que = {'categoria': 'categoría'}.get(k, k)
                l.error(None, f'Repetida en el fichero: la hoja «{antes.hoja}», fila {antes.numero}, crea lo mismo con '
                              f'otr{"a" if k == "categoria" else "o"} {que} («{antes.fijos[k]}»): serían dos distintos '
                              'con la misma clave.')
                return []
        personalizados = {c.nombre_campo: c for c in self.personalizados}
        salida, rellena, anade, extras = [], {}, {}, {}
        # lo que dice cada fila: sus celdas y lo que pone sola su plantilla (la categoría de la hoja «Sobremesa»)
        campos = [c for c in l.con_valor() if c not in l.con_error and c not in l.borrar and c != 'id']
        campos += [k for k in self.p.fijos if k not in campos and campo_del_modelo(self.modelo, k) is not None]
        dicen = antes.dice | set(antes.fijos)
        for campo in campos:
            titulo = l.titulo(campo)
            if campo in personalizados:
                c = personalizados[campo]
                mio, suyo_v = (objeto.campos_extra or {}).get(c.clave), (suyo.campos_extra or {}).get(c.clave)
                if campo not in dicen:
                    extras[c.clave] = mio
                    salida.append(Cambio(campo, titulo, VACIO, texto_de(c.visible(mio))))
                elif not lo_mismo(mio, suyo_v):
                    l.error(campo, f'dice «{texto_de(c.visible(mio))}» y {donde}, dice «{texto_de(c.visible(suyo_v))}»')
                continue
            f = campo_del_modelo(self.modelo, campo)
            if f is None or f.primary_key or not (f.concrete or f.many_to_many):
                continue
            if f.many_to_many:
                ya = list(suyos.get(campo) or [])
                claves = {clave_de(o) for o in ya}
                nuevos = [o for o in datos.get(campo) or [] if clave_de(o) not in claves]
                if nuevos:
                    anade[campo] = nuevos
                    salida.append(Cambio(campo, titulo, texto_de(ya), texto_de(ya + nuevos)))
                continue
            if f.is_relation:
                mio = datos[campo] if datos.get(campo) is not None else getattr(objeto, f.name)
                suyo_v = suyos[campo] if suyos.get(campo) is not None else getattr(suyo, f.name)
                texto_mio, texto_suyo = texto_de(mio), texto_de(suyo_v)
            else:
                mio, suyo_v = getattr(objeto, f.attname), getattr(suyo, f.attname)
                texto_mio, texto_suyo = texto_del_campo(objeto, f), texto_del_campo(suyo, f)
            if campo not in dicen:
                if not iguales(mio, suyo_v):
                    rellena[f.name if f.is_relation else f.attname] = mio
                    salida.append(Cambio(campo, titulo, texto_suyo, texto_mio))
            elif not lo_mismo(mio, suyo_v):
                l.error(campo, f'dice «{texto_mio}» y {donde}, dice «{texto_suyo}»')
        datos.update(rellena=rellena, anade=anade, extras=extras)
        return [] if l.r.errores else salida

    def guarda_relleno(self, objeto, datos):
        """Pone en `objeto` (lo que ha creado la fila de la hoja anterior) lo que rellena esta (rellena()), con las
        mismas comprobaciones que la web. Lo que solo añade lo pone después completa() (el motor)."""
        if datos['rellena'] or datos['extras']:
            for nombre, valor in datos['rellena'].items():
                setattr(objeto, nombre, crea_luego(valor))
            if datos['extras']:
                objeto.campos_extra = {**(objeto.campos_extra or {}), **datos['extras']}
            objeto.full_clean()
            objeto.save()
        for campo, valores in datos['anade'].items():
            getattr(objeto, campo).add(*[crea_luego(x) for x in valores])
        return objeto

    def repasa(self, filas):
        """Después de revisar todas las filas de la hoja (lo que depende de otras filas de la misma hoja)."""

    def sin_permiso(self, accion):
        """Por qué quien importa no puede dar de alta (accion='alta') o cambiar (accion='cambio') lo de esta hoja, o
        None si puede (o si no hay usuario: pruebas y scripts). Lo que crea aparte lo mira cada regla (permiso())."""
        from .permisos import permiso_alta, permiso_cambio
        usuario, modelo = self.a.usuario, self.modelo._meta.label
        if usuario is None or usuario.has_perm(permiso_alta(modelo) if accion == 'alta' else permiso_cambio(modelo)):
            return None
        que = 'dar de alta' if accion == 'alta' else 'cambiar'
        return f'No tienes permiso para {que} {self.modelo._meta.verbose_name_plural}.'

    def permiso(self, l, permiso, que):
        """Lo que crea una fila además de su objeto (un fabricante, la MAC de la máquina...) pide su propio permiso."""
        usuario = self.a.usuario
        if usuario is not None and not usuario.has_perm(permiso):
            l.error(None, f'No tienes permiso para {que}.')

    # ------------------------------------------------------------------ ayudas
    def unico(self, l, tipo, valor, que):
        """Lo mismo dos veces en el fichero: la segunda es un error (si no, se crearía dos veces). Salvo si la primera
        es una fila nueva de una hoja anterior de la misma tabla: entonces esta la completa (del_libro())."""
        if not valor:
            return
        k = (tipo, v.clave(valor))
        if k not in self.a.vistos:
            self.a.vistos[k] = f'hoja «{l.r.hoja}», fila {l.r.numero}'
            self.a.de_la_fila[k] = (self.modelo._meta.label, l.r)
            return
        error = f'Repetida en el fichero: {que} «{valor}» ya está en la {self.a.vistos[k]}.'
        tabla, antes = self.a.de_la_fila.get(k, (None, None))
        if antes is not None and antes.estado == 'completa':
            antes = antes.completa_a            # la de una hoja de antes que ya completa a otra: la primera
        if (not self.a.grande and antes is not None and tabla == self.modelo._meta.label and antes.hoja != l.r.hoja
                and antes.estado == 'nueva'):
            l.r.del_libro.append((antes, error))
        else:
            l.error(None, error)

    def existe(self, l, objeto, por):
        """La fila ya está: es `objeto`, que se ha encontrado por `por` («la misma MAC»). Si la columna ID dice otra
        cosa, gana el ID (con aviso). Con objeto=None (no se ha encontrado por su clave) vale lo que diga el ID.
        Devuelve si la fila ya está: así la regla no sigue con lo que solo se mira en una nueva."""
        if l.por_id is not None:
            if objeto is not None and objeto != l.por_id:
                l.aviso(f'Por su ID es «{l.por_id}»; por {por} sería «{objeto}»: vale el ID.')
            objeto, por = l.por_id, 'el mismo ID'
        if objeto is None:
            return False
        l.r.existente, l.r.por = objeto, por
        return True

    # ------------------------------------------------------------------ personas (importacion.referencias)
    def busca_persona(self, texto):
        """(la persona, None) que nombra el texto de una celda: el Contacto o, si es una de las que crea la hoja
        Personas de este mismo fichero, un Pendiente (referencias.persona: su clave, su login, su código o su correo,
        «clave · nombre» o, sin login, su nombre). (None, None) si la celda está vacía; (None, por qué) si no hay
        ninguna o hay varias."""
        persona, error = self._persona(texto)
        return persona, (str(error) if error is not None else None)

    def busca_contacto(self, texto):
        """La persona que nombra el texto (busca_persona); None si la celda está vacía, si no hay ninguna o si hay
        varias (contacto() apunta en la fila por qué)."""
        return self._persona(texto)[0]

    def contacto(self, l, campo):
        """La persona de esa columna de la fila (busca_persona): el Contacto, un Pendiente o None. Si no hay ninguna o
        hay varias, None con el error de la fila; si ya no está, con su aviso (ya_no_esta)."""
        texto = l(campo)
        persona, error = self._persona(texto)
        if error is not None:
            l.error(campo, str(error))
        self.ya_no_esta(l, campo, texto, persona)
        return persona

    def _persona(self, texto):
        """(persona o None, None) o (None, el NoEncontrada o el Ambigua de referencias.persona). Lo encontrado se guarda
        para toda la hoja (sus filas repiten las mismas personas); lo que no, se vuelve a buscar."""
        k = str(texto or '').strip().lower()
        if not k:
            return None, None
        if k not in self._personas:
            try:
                self._personas[k] = self._busca_la_persona(texto)
            except (busqueda.NoEncontrada, busqueda.Ambigua) as e:
                return None, e
        return self._personas[k], None

    def _busca_la_persona(self, texto, consulta=None, del_libro=True):
        """referencias.persona, también entre las que crea la hoja Personas de este mismo fichero (Analisis.pendientes,
        que las reconoce aunque cambien las tildes). En importa_global, sin ellas: cada fila ya está guardada. Si ya
        están guardadas (la primera parte de una importación global en la web: Analisis._revisa_global), primero en la
        base, donde ya están (con los pendientes contarían dos veces), y solo si no, entre las del libro. consulta:
        entre qué personas (las que ofrece el formulario de una plantilla automática); del_libro=False: solo en la
        base (al crear, lo del libro ya está en ella)."""
        if self.a.grande or not del_libro:
            return referencias.persona(texto, consulta=consulta)
        guardadas = any(getattr(h, 'hecha', False) for h in getattr(self.a, 'hojas', ())
                        if h.plantilla.modelo == Contacto._meta.label)
        if not guardadas:
            return referencias.persona(texto, self.a.pendientes, consulta)
        try:
            return referencias.persona(texto, consulta=consulta)
        except busqueda.NoEncontrada:
            return referencias.persona(texto, self.a.pendientes, consulta)

    def ya_no_esta(self, l, campo, texto, persona):
        """Una persona que ya no está (Activo = No: Contacto.RETIRADOS) se acepta, con el aviso «Columna: «x» ya no
        está.»: se ve antes de dar algo a quien se fue, y lo que ya terminó (una asignación de antes) se vuelve a
        importar. No se avisa en importa_global (lo de antes entra igual) ni en lo que ya está: en «Solo altas» no
        se toca (revisa_existente) y en «Altas y cambios», solo si esa columna cambia."""
        if not isinstance(persona, Contacto) or persona.activo or self.a.grande:
            return
        aviso = f'{l.titulo(campo)}: «{texto}» {Contacto.RETIRADO_COMO}.'
        if aviso not in l.r.avisos:
            l.aviso(aviso)
            l.avisos_de[aviso] = campo

    # ------------------------------------------------------------------ máquinas (importacion.referencias)
    def busca_maquina(self, nombre, fisica=False):
        """La máquina que nombra el texto de una celda, por su nombre (sin mirar mayúsculas; con fisica, solo las
        físicas), que solo es único entre las no retiradas («¿Cuál es la clave de una máquina?»). Por este
        orden: entre las que no están retiradas; si no hay ninguna, la que crea una hoja de máquinas de este mismo
        fichero (Pendiente: en la revisión de la web aún no está guardada, y gana a una retirada que se llame igual);
        si tampoco, entre las retiradas (busca_maquina apunta cuáles: maquina() lo avisa) y, por último, «Nombre
        (retirada)», como escribe la exportación la retirada que se llama como otra en uso. 'varias' si en el paso que
        la encuentra hay más de una; None si la celda está vacía o no hay ninguna. Sin el estado Retirada
        (referencias.retiradas()), entre todas, como si ninguna lo estuviera."""
        if not nombre:
            return None
        consulta = Maquina.objects.filter(nombre__iexact=nombre)
        if fisica:
            consulta = consulta.filter(tipo='fisica')
        retiradas = referencias.retiradas()
        encontradas = list((consulta if retiradas is None else consulta.filter(~retiradas))[:2])
        if len(encontradas) > 1:
            return 'varias'
        if encontradas:
            return encontradas[0]
        p = self.a.pendientes['maquina'].get(v.clave(nombre))
        if p and (not fisica or p['tipo'] == 'fisica'):
            return Pendiente('maquina', p['nombre'])
        if retiradas is None:
            return None
        encontradas = list(consulta.filter(retiradas)[:2])
        delante = referencias.sin_retirada(nombre) if not encontradas else None
        if delante:
            encontradas = list(Maquina.objects.filter(retiradas, nombre__iexact=delante,
                                                      **({'tipo': 'fisica'} if fisica else {}))[:2])
        if len(encontradas) > 1:
            self._varias_retiradas.add((v.clave(nombre), fisica))
            return 'varias'
        if encontradas:
            self._retiradas.add(encontradas[0].pk)
            return encontradas[0]
        return None

    def maquina(self, l, campo, nombre, fisica=False):
        """La máquina de esa columna de la fila (busca_maquina): la máquina, un Pendiente o None. Si no hay ninguna o hay
        varias, None con el error de la fila; si está retirada, con su aviso (retirada())."""
        m = self.busca_maquina(nombre, fisica)
        if m == 'varias':
            if (v.clave(nombre), fisica) in self._varias_retiradas:
                delante = referencias.sin_retirada(nombre) or nombre
                l.error(campo, f'hay varias máquinas retiradas que se llaman «{delante}»: cámbiale el nombre a una en su '
                               'ficha')
            else:
                l.error(campo, f'hay varias máquinas que se llaman «{nombre}»')
            return None
        if nombre and m is None:
            l.error(campo, f'no hay ninguna máquina{" física" if fisica else ""} que se llame «{nombre}»')
        self.retirada(l, campo, nombre, m)
        return m

    def retirada(self, l, campo, texto, maquina):
        """Una máquina retirada se acepta, con el aviso «Columna: «x» está retirada.»: su software, sus IPs y sus
        asignaciones son lo que tuvo, y lo exportado se vuelve a importar. No se avisa en importa_global (lo de antes
        entra igual) ni en lo que ya está: en «Solo altas» no se toca y en «Altas y cambios», solo si esa columna cambia
        (como ya_no_esta)."""
        if not isinstance(maquina, Maquina) or maquina.pk not in self._retiradas or self.a.grande:
            return
        aviso = f'{l.titulo(campo)}: «{texto}» está retirada.'
        if aviso not in l.r.avisos:
            l.aviso(aviso)
            l.avisos_de[aviso] = campo

    def nombre_maquina(self, maquina):
        """Cómo se escribe la máquina en una celda, como la exporta exportar.Valores.maquina (su nombre o, si está
        retirada y otra en uso se llama igual, «Nombre (retirada)»); la que crea otra hoja, como la escribe esa."""
        if isinstance(maquina, Pendiente):
            return maquina.nombre
        if not hasattr(self, '_valores'):
            from .exportar import Valores
            self._valores = Valores(None)
        return self._valores.maquina(maquina)

    def aplicacion(self, nombre):
        a = Aplicacion.objects.filter(nombre__iexact=nombre).first()
        if a is not None:
            return a
        p = self.a.pendientes['aplicacion'].get(v.clave(nombre))
        return Pendiente('aplicacion', p['nombre']) if p else None

    def grupo(self, nombre, l=None, campo=None):
        """El grupo de personas (un departamento) escrito en una celda, por su ruta («Informática / Sistemas», como lo
        exporta) o solo por su nombre, que no se repite en toda la base (personas.grupos.busca, la misma búsqueda que
        la columna Grupos de Personas y que las plantillas automáticas): el que hay o el que crea una hoja anterior de
        este mismo fichero (Pendiente; en importa_global ya está guardado). None si la celda está vacía, o si no hay
        ninguno o hay varios: entonces, con l, con el error de la fila en su columna (campo), que dice por qué (la
        «/» pegada, en qué ruta está ese nombre, las rutas de los que son)."""
        if isinstance(nombre, Lector):          # como se llamaba antes: grupo(l, campo, escrito)
            nombre, l, campo = campo, nombre, l
        try:
            return grupos.busca(nombre, None if self.a.grande else self.a.pendientes)
        except grupos.NoEncontrado as e:
            if l is not None:
                l.error(campo, f'{e}{referencias.DONDE_ESTAN_LOS_GRUPOS}')
        except grupos.Ambiguo as e:
            if l is not None:
                l.error(campo, str(e))
        return None

    def etiquetas(self, l):
        salida = []
        for nombre in l('etiquetas', v.nombres) or []:
            e = self.del_catalogo(Etiqueta, nombre__iexact=nombre)
            if e is None:
                l.error('etiquetas', f'no existe la etiqueta «{nombre}» (Catálogos → Etiquetas)')
            else:
                salida.append(e)
        return salida

    def ubicacion(self, l):
        """La ubicación de la fila. Se busca primero entre las que se ofrecen para lo nuevo (sin las retiradas ni
        las de una sede retirada, como en el formulario: un «CPD» repetido en una sede retirada no es «varias») y,
        si no está, entre las retiradas: la fila de algo que ya está en una sigue siendo «ya está»; si es nueva, la
        regla la rechaza después (no_retirada)."""
        nombre = l('ubicacion')
        if not nombre:
            return None
        sede, separador, sitio = nombre.partition(' · ')
        filtro = ({'sede__nombre__iexact': sede.strip(), 'nombre__iexact': sitio.strip()} if separador
                  else {'nombre__iexact': nombre})
        for donde in (~Ubicacion.RETIRADOS, Ubicacion.RETIRADOS):
            encontradas = self.del_catalogo(Ubicacion, 2, donde, **filtro)
            if len(encontradas) == 1:
                return encontradas[0]
            if encontradas:
                l.error('ubicacion', f'hay varias ubicaciones «{nombre}»: escribe «Sede · {nombre}»')
                return None
        l.error('ubicacion', f'no existe la ubicación «{nombre}» (Catálogos → Ubicaciones)')
        return None

    def no_retirada(self, l, ubicacion):
        """En una fila nueva, una ubicación retirada (o de una sede retirada) es un error: para lo nuevo ya no se
        ofrece, como en el formulario. Se mira después de saber si la fila ya está: lo que ya está no se cambia."""
        if ubicacion is not None and not self.a.grande and self.del_catalogo(Ubicacion, 1, Ubicacion.RETIRADOS,
                                                                             pk=ubicacion.pk):
            l.error('ubicacion', f'«{ubicacion}» está retirada o es de una sede retirada: para lo nuevo ya no se ofrece')

    def fabricante(self, l):
        nombre = l('fabricante')
        if not nombre or not largo(l, 'fabricante', nombre, Fabricante):
            return None
        f = self.del_catalogo(Fabricante, nombre__iexact=nombre)
        if f is None:
            l.aviso(f'Se creará el fabricante «{nombre}».')
            self.permiso(l, 'maquinas.add_fabricante', f'crear el fabricante «{nombre}»')
            return Nuevo(nombre)
        return f

    def proveedor(self, l, campo='proveedor'):
        """El proveedor de la fila («Ya resueltas»): el del inventario (sin mirar mayúsculas); si lo crea
        la hoja «Proveedores» de este mismo fichero (va antes), ProveedorNuevo sin aviso; si no existe, ProveedorNuevo
        con el aviso «Se creará el proveedor «X».» y el permiso de crear proveedores. None si la celda está vacía (o
        no cabe). Al guardar, crea_proveedor() da el de verdad."""
        nombre = l(campo)
        if not nombre or not largo(l, campo, nombre, Proveedor):
            return None
        p = self.del_catalogo(Proveedor, nombre__iexact=nombre)
        if p is not None:
            return p
        de_la_hoja = next((o.nombre for o in self.nuevas('nucleo.Proveedor') if v.clave(o.nombre) == v.clave(nombre)),
                          None)
        if de_la_hoja:
            # se busca al crear como lo escribe su fila (no como esta, que puede llevar otras tildes)
            return ProveedorNuevo(de_la_hoja, de_la_hoja=True)
        l.aviso(f'Se creará el proveedor «{nombre}».')
        self.permiso(l, 'nucleo.add_proveedor', f'crear el proveedor «{nombre}»')
        return ProveedorNuevo(nombre)

    def modelo_de_equipo(self, l):
        """(modelo, «fabricante modelo»): el modelo existente, Nuevo si hay que crearlo o None."""
        fab, mod = l('fabricante'), l('modelo')
        texto = f'{fab} {mod}'.strip()
        if mod and not fab:
            l.error('fabricante', 'falta: el modelo va con su fabricante')
            return None, texto
        if fab and not mod:
            l.aviso(f'«{fab}» sin modelo: el fabricante no se guarda (en el inventario va con el modelo).')
            return None, texto
        if not fab:
            return None, texto
        if not (largo(l, 'fabricante', fab, Fabricante) & largo(l, 'modelo', mod, Modelo)):
            return None, texto
        f = self.del_catalogo(Fabricante, nombre__iexact=fab)
        m = self.del_catalogo(Modelo, fabricante=f, nombre__iexact=mod) if f else None
        if m is not None:
            return m, texto
        l.aviso(f'Se creará el modelo «{texto}»' + ('.' if f else f' (y el fabricante «{fab}»).'))
        self.permiso(l, 'maquinas.add_modelo', f'crear el modelo «{texto}»')
        if f is None:
            self.permiso(l, 'maquinas.add_fabricante', f'crear el fabricante «{fab}»')
        return Nuevo(f.nombre if f else fab, mod), texto

    def ip_de_equipo(self, l, ip, campo='ip', vrf=None):
        """La IP de una fila: repetida en el fichero, de otro equipo (error) o registrada sin equipo (se asigna)."""
        if ip is None:
            return None
        self.unico(l, f'ip-{vrf.pk if vrf else 0}', str(ip.ip), 'la IP')
        registrada = (DireccionIP.objects.filter(direccion__host_es=str(ip.ip), vrf=vrf)
                      .select_related('maquina').first())
        if registrada is None:
            return ip
        if registrada.maquina_id:
            l.error(campo, f'la IP {ip.ip} ya es de {registrada.maquina}')
            return None
        l.aviso(f'La IP {ip.ip} ya estaba registrada sin equipo (estado {registrada.get_estado_display()}): se le asigna.')
        return registrada

    def extras(self, l, objeto):
        """Los campos personalizados de la fila, a campos_extra del objeto (con su tipo comprobado)."""
        from .automaticas import valor_extra
        valores = dict(objeto.campos_extra or {})
        for c in self.personalizados:
            bruto = l.fila.datos.get(c.nombre_campo)
            if v.vacio(bruto):
                # importa_global: un campo obligatorio desde después de dar de alta la fila
                if self.columnas[c.nombre_campo].obligatoria and not self.a.grande:
                    l.falta(c.nombre_campo)
                continue
            try:
                valores[c.clave] = valor_extra(c, bruto)
            except v.Invalido as e:
                l.error(c.nombre_campo, str(e))
        objeto.campos_extra = valores

    def comprueba(self, l):
        raise NotImplementedError

    def crea(self, datos):
        raise NotImplementedError


def _en_gb(texto):
    """Lo que dice un Cambio de la memoria o el disco (en MB), en GB: «16384» -> «16»."""
    return texto if texto == VACIO else texto_de(recursos.en_gb(int(texto)))


# el sistema operativo de una máquina que crea la hoja «Sistemas operativos» del mismo fichero (ReglaMaquina)
PENDIENTES['sistema_operativo'] = (SistemaOperativo, 'nombre', 'el sistema operativo')


def perfil_de_acceso(regla, l, campo='perfil_de_acceso', no_vale=None):
    """El perfil de acceso que nombra la celda, por su nombre (sin mayúsculas), o None. Los perfiles no van en
    el Excel (sus claves no salen de la instalación: NO_SE_IMPORTA): uno que no existe es un error de la celda en una
    hoja suelta; en una importación todo o nada (importa_global, sobrescribir, fusionar, el Excel entero de la web), un
    aviso y la celda no cuenta (vacía en lo nuevo; en lo que ya está, no cambia), para que el libro de una instalación
    se pueda cargar en otra con los perfiles aún sin crear. Lo usan la hoja «Máquinas» y la de los clústeres.
    no_vale(perfil) = por qué ese perfil no vale en esa hoja ('' si vale): igual que uno que no existe, con su motivo
    (un Excel de antes de los perfiles de hipervisor puede traer un clúster con uno de SNMP)."""
    from descubrimiento.models import PerfilAcceso
    if l.vacia(campo) or campo in l.borrar:
        return None
    nombre = v.texto(l.fila.datos.get(campo))
    if getattr(regla, '_perfiles', None) is None:
        # leídos una vez por hoja, por su nombre sin mayúsculas (el más antiguo, si se repite)
        regla._perfiles = {}
        for p in PerfilAcceso.objects.order_by('pk'):
            regla._perfiles.setdefault(p.nombre.lower(), p)
    perfil = regla._perfiles.get(nombre.lower())
    motivo = no_vale(perfil) if perfil is not None and no_vale is not None else ''
    if perfil is not None and not motivo:
        return perfil
    todo_o_nada = getattr(regla.a, 'todo_o_nada', regla.a.grande)
    if motivo and todo_o_nada:
        l.aviso(f'{l.titulo(campo)}: {motivo}: se deja vacío.')
    elif motivo:
        l.error(campo, motivo)
    elif todo_o_nada:
        l.aviso(f'{l.titulo(campo)}: no existe el perfil de acceso «{nombre}» (los perfiles no van en el Excel): se '
                'deja vacío. Créalo en la web (Descubrimiento → Perfiles de acceso) y ponlo después.')
    else:
        l.error(campo, f'no existe el perfil de acceso «{nombre}»: créalo antes (Descubrimiento → Perfiles de '
                       'acceso): sus claves no van en el Excel')
    l.fila.datos[campo] = None
    l.ignora(campo)
    return None


def permiso_del_perfil(regla, l):
    """Poner, cambiar o quitar el perfil de acceso de una máquina o de un clúster pide el permiso de cambiar los
    perfiles (descubrimiento.probar.PERMISO), como en la web: con él se decide a qué equipo manda la lectura sus
    credenciales."""
    from descubrimiento.probar import PERMISO
    regla.permiso(l, PERMISO, f'poner o cambiar el perfil de acceso («{l.titulo("perfil_de_acceso")}»: solo quien '
                              'puede cambiar los perfiles de acceso)')


def no_vale_en_una_maquina(perfil):
    """Por qué un perfil no vale en la hoja «Máquinas» ('' si vale): el de un hipervisor va en el clúster y el de
    Redfish en la gestión remota de los servidores (Maquina.clean)."""
    if perfil.es_redfish:
        return f'«{perfil}» es de Redfish: va en la gestión remota de los servidores, no en una máquina'
    if not perfil.es_hipervisor:
        return ''
    return f'«{perfil}» es de la {perfil.get_tipo_display()}: va en el clúster, no en una máquina'


def no_vale_en_un_cluster(perfil):
    """Por qué un perfil no vale en la hoja de los clústeres ('' si vale): solo los de la API de un hipervisor
    (Cluster.clean; la plataforma la mira él)."""
    if perfil.es_hipervisor:
        return ''
    return (f'«{perfil}» es de {perfil.get_tipo_display()}: un clúster se lee con uno de la API de vCenter o de '
            'Proxmox VE')


def macs_de(valor):
    """Las MACs de una celda, separadas por comas (o punto y coma, o una por línea), normalizadas y sin repetir:
    «02-AA-BB-CC-DD-01, 02:aa:bb:cc:dd:02» -> ['02:aa:bb:cc:dd:01', '02:aa:bb:cc:dd:02']."""
    salida = []
    for trozo in v.nombres(valor):
        mac = v.mac(trozo)
        if mac not in salida:
            salida.append(mac)
    return salida


# lo que pone completa() en la IP principal de una máquina que ya está: ninguna («(borrar)»)
SIN_PRINCIPAL = object()


class ReglaMaquina(Regla):
    """La hoja «Máquinas»: todas, con su categoría en una columna. Las hojas de antes, una por categoría («Portátil»,
    plantillas.HojaAntigua), ponen la suya en todas sus filas, como lo fijo desde la lista de una categoría. Cada
    fila se reconoce por su ID y, si no lo lleva, por su nombre (sin mayúsculas) entre las que no están retiradas: ni
    la MAC, ni el nº de serie ni el de inventario dicen qué máquina es. «Alojada en» se busca aquí: en la
    web, entre las físicas sin retirar de una categoría de tipo Servidor y las físicas de la misma hoja (se pone al
    acabarla); en importa_global, también lo que ya estaba (una retirada, una virtual)."""
    modelo = Maquina
    # la columna que solo se exporta (Maquina.SOLO_EXPORTACION) y que importa_global sí lee (_origen)
    ORIGEN = 'Origen del alta'

    def prepara(self, hoja):
        """Los nombres de las físicas sin retirar de la hoja de una categoría de tipo Servidor (sin mayúsculas ni
        tildes), que pueden alojar las virtuales de otras filas de la misma hoja, también de las de antes."""
        self.fisicas_de_la_hoja = {}
        # el tipo de cada categoría, por su nombre sin mayúsculas ni tildes (una consulta por hoja)
        servidores = {v.clave(n) for n in CategoriaMaquina.objects.filter(tipo='servidor').values_list('nombre', flat=True)}
        # el Origen del alta, que solo se exporta: importa_global lo lee de su columna y lo guarda tal cual
        origen = v.clave(self.ORIGEN)
        self.columna_origen = next((i for i, c in enumerate(hoja.cabeceras) if v.clave(c.replace('*', '')) == origen),
                                   None)
        for fila in hoja.filas:
            d = fila.datos
            nombre, tipo, estado = v.texto(d.get('nombre')), v.clave(v.texto(d.get('tipo'))), v.clave(v.texto(d.get('estado')))
            fisica = tipo in (v.clave(TipoMaquina.FISICA), v.clave(TipoMaquina.FISICA.label)) or (
                not tipo and v.vacio(d.get('host')))
            servidor = v.clave(v.texto(d.get('categoria'))) in servidores
            if nombre and fisica and servidor and estado not in (v.clave(EstadoMaquina.RETIRADA),
                                                                 v.clave(EstadoMaquina.RETIRADA.label)):
                self.fisicas_de_la_hoja.setdefault(v.clave(nombre), nombre)

    def pon_fijos(self, hoja):
        """Lo fijo de la lista filtrada desde la que se importa (Regla.pon_fijos) y, en una hoja de antes de una
        categoría («Portátil»), su categoría en todas sus filas: en la celda vacía se pone (así también cambia la de
        las que ya están, en «Altas y cambios»), y la que dice otra es un error de su fila."""
        super().pon_fijos(hoja)
        categoria = self.p.fijos.get('categoria')
        if not categoria:
            return
        for fila in hoja.filas:
            dice = '(borrar)' if 'categoria' in fila.borrar else v.texto(fila.datos.get('categoria'))
            if dice and v.clave(dice) != v.clave(categoria):
                self._fijos_mal.setdefault(fila.numero, []).append(
                    f'{self.columnas["categoria"].titulo}: dice «{dice}», y la hoja «{hoja.titulo}» es de las máquinas '
                    f'de la categoría «{categoria}»: déjala vacía o pon «{categoria}».')
            else:
                fila.datos['categoria'] = categoria

    def comprueba(self, l):
        p = self.p
        nombre = l('nombre')
        l.r.texto = nombre
        nombre_host = l('host')
        tipo = l('tipo', v.opcion, TipoMaquina.choices, 'virtual' if nombre_host else 'fisica')
        categoria, nombre_categoria = None, l('categoria')
        if nombre_categoria:
            # sin mayúsculas ni tildes, como no se repiten
            categoria = self.del_catalogo(CategoriaMaquina, nombre__unaccent__iexact=nombre_categoria)
            if categoria is None:
                l.error('categoria', f'no existe la categoría «{nombre_categoria}» (Catálogos → Categorías de máquina)')
        cluster = None
        nombre_cluster = p.fijos.get('cluster') or l('cluster')
        if nombre_cluster:
            cluster = self.del_catalogo(Cluster, nombre__iexact=nombre_cluster)
            if cluster is None:
                l.error('cluster', f'no existe el clúster «{nombre_cluster}»')
        sede, nombre_sede = None, l('sede')
        if nombre_sede:
            # como en el formulario, sin las retiradas (importa_global: lo que ya está, entra igual)
            sede = self.del_catalogo(Sede, 1, *([] if self.a.grande else [~Sede.RETIRADOS]), nombre__iexact=nombre_sede)
            if sede is None:
                l.error('sede', f'no existe la sede «{nombre_sede}» (o está retirada)')
        modelo, _ = self.modelo_de_equipo(l)
        so = self._sistema_operativo(l)
        host = self._host(l, nombre_host, nombre)
        if host is not None and tipo != 'virtual':
            l.error('host', 'solo una máquina virtual puede estar alojada en otra')
        elif isinstance(host, Maquina):
            # su clúster es el de su anfitrión (Maquina.save() lo copia)
            if cluster is not None and cluster.pk != host.cluster_id and not self.a.grande:
                l.aviso(f'{l.titulo("cluster")}: el de una virtual alojada es el de su anfitrión «{host}» ('
                        + (f'«{host.cluster}»' if host.cluster_id else 'ninguno') + '): no se pone «'
                        f'{cluster}».')
            cluster = host.cluster
        perfil = perfil_de_acceso(self, l, no_vale=no_vale_en_una_maquina)
        # quién responde de ella: la persona (Regla.contacto, como en todas las columnas que nombran a una) y el
        # departamento (personas.grupos.busca); lo que crea una hoja anterior del mismo libro, Pendiente
        responsable = self.contacto(l, 'responsable')
        departamento = self._departamento(l)
        proveedor = self.proveedor(l)
        # el nº de serie, como lo guarda Maquina.clean(): sin espacios a los lados y vacío si es de relleno
        macs, num_inventario = l('macs', macs_de) or [], l('num_inventario')
        num_serie = catalogo_maquinas.serie_util(l('num_serie'))
        vrf_ip = self._vrf_ip(l)
        estado = l('estado', v.opcion, EstadoMaquina.choices, 'activa')
        recursos_ = {campo: self._en_mb(l, campo, tipo) for campo in ('memoria_mb', 'disco_mb')}
        objeto = Maquina(
            tipo=tipo, nombre=nombre, estado=estado, categoria=categoria,
            fecha_baja=l('fecha_baja', v.fecha),
            descripcion=l('descripcion'), sistema_operativo=so if isinstance(so, SistemaOperativo) else None,
            responsable=responsable if isinstance(responsable, Contacto) else None,
            departamento=departamento if isinstance(departamento, GrupoContactos) else None,
            cluster=cluster,
            criticidad=l('criticidad', v.opcion, Maquina._meta.get_field('criticidad').choices, ''), sede=sede,
            ubicacion=self._ubicacion(l, sede), modelo=modelo if isinstance(modelo, Modelo) else None,
            fecha_compra=l('fecha_compra', v.fecha), fin_garantia=l('fin_garantia', v.fecha),
            excluir_descubrimiento=bool(l('excluir_descubrimiento', v.si_no)),
            num_serie=num_serie, num_inventario=num_inventario, imei=l('imei'), imei_2=l('imei_2'),
            proveedor=proveedor if isinstance(proveedor, Proveedor) else None,
            host=host if isinstance(host, Maquina) else None, cpu=l('cpu', v.decimal),
            memoria_mb=recursos_['memoria_mb'][0], disco_mb=recursos_['disco_mb'][0],
            usuario_admin=l('usuario_admin'), entrada_gestor=l('entrada_gestor'), almacenamiento=l('almacenamiento'),
            perfil_de_acceso=perfil, origen_alta=self._origen(l), comentarios=l('comentarios'))
        acceso = l('acceso')
        etiquetas = self.etiquetas(l)
        software = self._software(l)
        # los campos personalizados: los generales y los de su categoría (si la que dice no existe, ya es un error)
        self.extras(l, objeto, categoria, sin_categoria=bool(nombre_categoria) and categoria is None)
        l.r.datos = {'objeto': objeto, 'modelo': modelo, 'host': host, 'responsable': responsable,
                     'departamento': departamento, 'proveedor': proveedor, 'macs': macs, 'ip': None, 'vrf_ip': vrf_ip,
                     'etiquetas': etiquetas, 'acceso': acceso, 'software': software,
                     'avisos_mb': {campo: avisos for campo, (_, avisos) in recursos_.items()}}
        if isinstance(so, Pendiente):
            l.r.datos['sistema_operativo'] = so     # lo crea la hoja «Sistemas operativos» (cambios() y crea())

        retirada = estado == EstadoMaquina.RETIRADA
        if not retirada:                # el nombre de una retirada se puede volver a usar
            self.unico(l, 'maquina', nombre, 'la máquina')
        for mac in macs:
            self.unico(l, 'mac', mac, 'la MAC')
        self.unico(l, 'inventario-maquina', num_inventario, 'el nº de inventario')
        if tipo != TipoMaquina.VIRTUAL:     # en las virtuales se puede repetir
            self.unico(l, 'serie-maquina', num_serie, 'el nº de serie')
        if self.existe(l, *(self._por_el_nombre(l, nombre, retirada) or (None, ''))):
            return None
        for avisos in l.r.datos['avisos_mb'].values():     # en una que ya está, solo si cambia (cambios())
            for aviso in avisos:
                l.aviso(aviso)
        if acceso and not acceso.lower().startswith(('http://', 'https://')):
            l.aviso(f'«{acceso}» no empieza por http:// ni https://: se guarda como un acceso «Otro».')
        self.no_retirada(l, objeto.ubicacion)
        sueltas = self._macs_que_no_son_de_otra(l, macs)
        ip = None if 'vrf_ip' in l.con_error else self.ip_de_equipo(l, l('ip', v.ip), vrf=vrf_ip)
        if len(sueltas) < len(macs):
            self.permiso(l, 'maquinas.add_mac', 'añadir MACs')
        if sueltas:
            self.permiso(l, 'maquinas.change_mac', 'añadir MACs')
        if ip is not None:
            self.permiso(l, 'red.change_direccionip' if isinstance(ip, DireccionIP) else 'red.add_direccionip',
                         'añadir IPs')
        if acceso:
            # la URL se guarda como un acceso: pide su propio permiso, como en la web («Uso diario» no lo tiene)
            self.permiso(l, 'maquinas.add_acceso', f'añadir accesos («{l.titulo("acceso")}»)')
        if software:
            self.permiso(l, 'aplicaciones.add_softwareinstalado', 'añadir software a las máquinas')
        if perfil is not None:
            permiso_del_perfil(self, l)
        l.valida(objeto, excluir=[campo for campo, valor in (('host', host), ('sistema_operativo', so),
                                                             ('responsable', responsable), ('departamento', departamento))
                                  if isinstance(valor, Pendiente)])
        l.r.datos['ip'] = ip
        if tipo == TipoMaquina.FISICA and categoria is not None and categoria.tipo == 'servidor' and not retirada:
            # puede alojar las virtuales de las hojas de después de este libro (_host)
            self._servidores_del_libro().add(v.clave(nombre))
        return 'maquina', nombre, tipo

    def _servidores_del_libro(self):
        """Los nombres (v.clave) de las físicas sin retirar de una categoría de tipo Servidor que dan de alta las hojas
        de máquinas de este libro ya revisadas (también las de antes, una por categoría)."""
        if not hasattr(self.a, 'servidores_del_libro'):
            self.a.servidores_del_libro = set()
        return self.a.servidores_del_libro

    def extras(self, l, objeto, categoria=None, sin_categoria=False):
        """Los campos personalizados de la fila (Regla.extras): los generales y los de su categoría
        (Maquina.CAMPOS_DE_TIPO). Uno de su categoría que es obligatorio, si falta, solo en las filas nuevas (en una que
        ya está, vacía es «no cambia»); un valor en uno de otra categoría es un error de su celda, salvo en
        importa_global, donde todo entra tal cual (es lo que la base ya tenía). Si la categoría que dice la fila no
        existe (ya es un error), no se sabe cuáles son: se leen todos."""
        todos = self.personalizados
        if self.a.grande or sin_categoria:
            return super().extras(l, objeto)
        categoria_id = getattr(categoria, 'pk', None)
        suyos = [c for c in todos if not c.categoria_id or c.categoria_id == categoria_id]
        que = Maquina._meta.get_field('categoria').verbose_name
        for c in todos:
            if c not in suyos and not v.vacio(l.fila.datos.get(c.nombre_campo)):
                l.error(c.nombre_campo, f'solo es de los de {que} «{c.categoria.nombre}»')
            elif (c in suyos and c.categoria_id and c.obligatorio and c.tipo != 'si_no'
                  and v.vacio(l.fila.datos.get(c.nombre_campo))):
                l.falta(c.nombre_campo)
        self.__dict__['personalizados'] = suyos
        try:
            super().extras(l, objeto)
        finally:
            self.__dict__['personalizados'] = todos

    def _macs_que_no_son_de_otra(self, l, macs, maquina=None):
        """Las MACs de la fila que ya estaban registradas sin máquina (se le asignan, con aviso). La de otra máquina
        es un error de la fila: la MAC no dice qué máquina es, y se mueve desde su ficha o desde la lista de MACs."""
        sueltas = []
        for registrada in MAC.objects.filter(direccion__in=macs).select_related('maquina').order_by('direccion'):
            if registrada.maquina_id and registrada.maquina_id != getattr(maquina, 'pk', None):
                l.error('macs', f'la MAC {registrada} ya es de {registrada.maquina}: muévela desde su ficha o desde la '
                                'lista de MACs')
            elif not registrada.maquina_id:
                sueltas.append(registrada)
                l.aviso(f'La MAC {registrada} ya estaba registrada sin equipo: se le asigna.')
        return sueltas

    def _vrf_ip(self, l):
        """El VRF de la IP principal de la fila (la columna solo sale con «Usa VRF»; vacía, la tabla global)."""
        nombre = l('vrf_ip')
        if not nombre:
            return None
        vrf = self.del_catalogo(VRF, nombre__iexact=nombre)
        if vrf is None:
            l.error('vrf_ip', f'no existe el VRF «{nombre}» (Red → VRF)')
        elif l.vacia('ip'):
            l.aviso(f'{l.titulo("vrf_ip")}: va con la IP principal, y la fila no la trae: no cambia nada.')
        return vrf

    def _origen(self, l):
        """Cómo entró en el inventario: en la web, Importación (la columna «Origen del alta» solo se exporta); en
        importa_global (y al sobrescribir), lo que dice esa columna, tal cual, para que no se pierda de dónde salió
        cada máquina (vacía, Importación; lo que no es ninguno, Importación con aviso)."""
        i = getattr(self, 'columna_origen', None)
        if not self.a.grande or i is None:
            return OrigenAlta.IMPORTACION
        valores = l.fila.valores
        escrito = valores[i] if i < len(valores) else None
        try:
            return v.opcion(escrito, OrigenAlta.choices, OrigenAlta.IMPORTACION)
        except v.Invalido as e:
            l.aviso(f'{self.ORIGEN}: {e}; se guarda Importación.')
            return OrigenAlta.IMPORTACION

    def _departamento(self, l):
        """El departamento de la fila, un grupo de personas por su ruta («Informática / Sistemas», como se exporta) o
        por su nombre, que no se repite (personas.grupos.busca, la misma búsqueda que Regla.grupo): el que hay o, en la
        web, el que crea la hoja de los grupos de este mismo fichero (Pendiente; importa_global guarda cada hoja antes de
        la siguiente). Si no hay ninguno o hay varios, None con el error de la celda."""
        try:
            return grupos.busca(l('departamento'), None if self.a.grande else self.a.pendientes)
        except grupos.NoEncontrado as e:
            l.error('departamento', f'{e} (Personas → Grupos de personas)')
        except grupos.Ambiguo as e:
            l.error('departamento', str(e))
        return None

    def _ubicacion(self, l, sede):
        """La ubicación de la fila por su ruta: dentro de la sede de la fila o, si es de otra o la fila no la dice,
        «Sede · ruta» (ubicaciones.rutas, como la de una persona: ubicacion_de_la_persona). Se busca primero entre las
        que se ofrecen para lo nuevo (un «CPD» repetido en una sede retirada no es «varias») y, si no está, también
        entre las retiradas: la fila de una que ya está sigue siendo «ya está»; en una fila nueva, la regla la rechaza
        después (no_retirada). Si no hay una, None con el error de la celda. Cada texto se busca una vez por hoja."""
        escrita = l('ubicacion')
        if not escrita:
            return None
        if not hasattr(self, '_ubicaciones'):
            self._ubicaciones = {}
        k = (v.clave(escrita), getattr(sede, 'pk', None))
        if k not in self._ubicaciones:
            try:
                try:
                    self._ubicaciones[k] = (ubicacion_de_la_persona(escrita, sede), None)
                except rutas.NoEncontrada:
                    self._ubicaciones[k] = (ubicacion_de_la_persona(escrita, sede, todas=True), None)
            except (rutas.NoEncontrada, rutas.Ambigua) as e:
                self._ubicaciones[k] = (None, str(e))
        ubicacion, error = self._ubicaciones[k]
        if error:
            l.error('ubicacion', error)
        return ubicacion

    def _sistema_operativo(self, l):
        """El sistema operativo de la fila, del catálogo: el que se llama así o tiene ese texto entre sus «Textos que lo
        identifican», sin mayúsculas, tildes ni signos (maquinas.catalogo.sistema_operativo con exacto); Pendiente si lo
        crea la hoja «Sistemas operativos» de este fichero (va antes). Si no está, es un error: no se crea de pasada,
        porque su familia es obligatoria. El catálogo se lee una vez por hoja."""
        texto = l('sistema_operativo')
        if not texto:
            return None
        if not hasattr(self, '_sistemas'):
            self._sistemas = catalogo_maquinas.Sistemas()
            self._sistemas_del_libro = catalogo_maquinas.Sistemas(self.nuevas('maquinas.SistemaOperativo'))
        so = catalogo_maquinas.sistema_operativo(texto, exacto=True, catalogo=self._sistemas)
        if so is not None:
            return so
        del_libro = self._sistemas_del_libro.busca(texto, exacto=True)
        if del_libro is not None:
            return Pendiente('sistema_operativo', del_libro.nombre)
        l.error('sistema_operativo', f'no existe el sistema operativo «{texto}»: créalo en Catálogos → Sistemas '
                                     'operativos o añade ese texto a uno')
        return None

    def _software(self, l):
        """El software de la fila, del catálogo: los que dice la celda, separados por comas y escritos como se ven en
        la web («Tomcat 9.0.85»: su nombre y su versión) o solo por su nombre si no hay otro que se llame igual (un
        nombre con comas también vale: se prueba primero lo más largo). Tienen que estar en el catálogo: el que no
        está, o el que puede ser varios (dos versiones del mismo nombre), es un error de la celda, con las opciones. No
        se crea de pasada (con el nombre y la versión juntos no se sabe dónde acaba uno): lo crea la hoja «Software
        instalado» o el catálogo, que van después de las máquinas. El catálogo se lee una vez por hoja."""
        texto = l('software')
        if not texto:
            return []
        if not hasattr(self, '_catalogo_software'):
            self._catalogo_software, self._software_por_nombre = {}, {}
            for s in Software.objects.order_by('nombre', 'version'):
                self._catalogo_software.setdefault(v.clave(str(s)), []).append(s)
                self._software_por_nombre.setdefault(v.clave(s.nombre), []).append(s)

        def busca(escrito):
            return self._catalogo_software.get(v.clave(escrito)) or self._software_por_nombre.get(v.clave(escrito))

        def opcion(s):
            return f'«{s.nombre}» versión «{s.version}»' if s.version else f'«{s.nombre}» sin versión'

        trozos = [t.strip() for t in texto.split(',')]
        salida, i = {}, 0
        while i < len(trozos):
            if not trozos[i]:
                i += 1
                continue
            j = next((j for j in range(len(trozos), i, -1) if busca(', '.join(trozos[i:j]))), None)
            if j is None:
                l.error('software', f'no está en el catálogo el software «{trozos[i]}» (créalo en Aplicaciones → '
                                    'Software, o ponlo en la hoja «Software instalado», que lo crea)')
                i += 1
                continue
            escrito, encontrados = ', '.join(trozos[i:j]), busca(', '.join(trozos[i:j]))
            if len(encontrados) > 1:
                l.error('software', f'«{escrito}» es más de un software del catálogo: '
                                    f'{", ".join(opcion(s) for s in encontrados)}; escribe el que es, con su versión')
            else:
                salida.setdefault(encontrados[0].pk, encontrados[0])
            i = j
        return list(salida.values())

    def _en_mb(self, l, campo, tipo):
        """La memoria o el disco de la fila: la celda en GB (con decimales), en MB (× 1024, redondeando al MB), con
        los avisos si no da un número exacto o es improbable, que comprueba() da en una nueva y cambios() en
        una que ya está si cambia: (MB, [avisos]). Si la hoja trae la columna en dos unidades (las
        de antes: «RAM (GB)» y «Memoria (MB)») y dicen cosas distintas, vale la del campo de su tipo, como al pasar a
        una sola forma: en GB en las físicas y en MB en las virtuales, con aviso."""
        distintas = l.fila.distintas.get(campo) if campo not in l.con_error else None
        if distintas:
            leidas = []             # (cabecera, lo que dice, en GB, si estaba en MB)
            for cabecera, valor, en_mb in distintas:
                try:
                    leidas.append((cabecera, valor, v.decimal(valor), en_mb))
                except v.Invalido:
                    leidas.append((cabecera, valor, None, en_mb))
            if all(x[2] is not None for x in leidas) and leidas[0][2] != leidas[1][2]:
                virtual = tipo == TipoMaquina.VIRTUAL
                elegida = next((x for x in leidas if x[3] == virtual), leidas[0])
                otra = next(x for x in leidas if x is not elegida)
                l.fila.datos[campo] = elegida[1]
                l.aviso(f'{l.titulo(campo)}: «{elegida[0]}» y «{otra[0]}» dicen cosas distintas; se queda «{elegida[0]}», '
                        f'la de una máquina {"virtual" if virtual else "física"}.')
        gb = l(campo, v.decimal)
        if gb is None:
            return None, []
        if gb * recursos.MB_POR_GB > recursos.MAX_MB:
            l.error(campo, 'es un número demasiado grande')
            return None, []
        mb = recursos.a_mb(gb)
        return mb, [f'{l.titulo(campo)}: {aviso}' for aviso in recursos.avisos(campo, gb, mb)]

    def _host(self, l, nombre, suyo):
        """La máquina en la que está alojada la de la fila («Alojada en»), por su nombre (sin mayúsculas), o Pendiente
        si la crea otra fila de este fichero (se pone al acabar la hoja: crea()). En la web, solo una física sin
        retirar de una categoría de tipo Servidor, o una física de esta hoja o de una anterior; en importa_global
        (grande), también lo que ya estaba alojado en una retirada o en una virtual (primero, la que no está retirada;
        «Nombre (retirada)», como la escribe la exportación cuando hace falta)."""
        if not nombre:
            return None
        k = v.clave(nombre)
        if self.a.grande:
            escrito = re.sub(r'\s*\(retirada\)\s*$', '', nombre, flags=re.IGNORECASE).strip()
            retirada = escrito != nombre.strip()
            # primero, la que no está retirada (con «(retirada)», la retirada)
            orden = models.Case(models.When(Maquina.RETIRADOS, then=0 if retirada else 1), default=1 if retirada else 0)
            hay = Maquina.objects.filter(nombre__iexact=escrito).order_by(orden, 'pk').first()
            if hay is not None:
                return hay
            if v.clave(escrito) == v.clave(suyo or ''):
                l.error('host', 'una máquina no puede estar alojada en sí misma')
                return None
            # el host puede ir más abajo en la hoja: se pone al acabarla (crea())
            return Pendiente('maquina', escrito)
        servidor = self.del_catalogo(Maquina, 1, ~Maquina.RETIRADOS, tipo=TipoMaquina.FISICA,
                                     categoria__tipo='servidor', nombre__iexact=nombre)
        if servidor is not None:
            return servidor
        otra = self.del_catalogo(Maquina, 1, ~Maquina.RETIRADOS, nombre__iexact=nombre)
        if otra is not None:
            # la que ya está (su fila de esta hoja la cambia, no la crea): no es donde se puede alojar una virtual
            l.error('host', f'«{otra}» no es un equipo físico de una categoría de tipo Servidor: solo en uno de esos se '
                            'puede alojar una máquina virtual')
            return None
        de_la_hoja = getattr(self, 'fisicas_de_la_hoja', {}).get(k)
        if de_la_hoja and k != v.clave(suyo or ''):
            return Pendiente('maquina', de_la_hoja)
        apuntada = self.a.pendientes['maquina'].get(k)
        if apuntada and apuntada['tipo'] == TipoMaquina.FISICA and k in self._servidores_del_libro():
            return Pendiente('maquina', apuntada['nombre'])
        l.error('host', f'no hay ningún equipo físico (sin retirar, de una categoría de tipo Servidor) que se llame '
                        f'«{nombre}», ni en esta hoja')
        return None

    def cambios(self, l, existente, datos):
        """Los campos de la máquina, como en todas (también el responsable y el departamento). Las MACs, el acceso y el
        software solo añaden (Columna.solo_anade): lo que no tiene se le añade (completa()) y nunca se le quita nada;
        una MAC de otra máquina es un error (se mueve desde su ficha o la lista de MACs). La IP principal:
        la de la columna pasa a ser la principal (registrada sin máquina, se le asigna; suya, se marca; nueva, se crea;
        de otra máquina, error); «(borrar)» la deja sin principal, y la IP sigue siendo suya."""
        from dataclasses import replace
        salida = super().cambios(l, existente, datos)
        # la memoria y el disco se guardan en MB y se leen en GB, como la columna
        salida = [replace(c, antes=_en_gb(c.antes), despues=_en_gb(c.despues)) if c.campo in ('memoria_mb', 'disco_mb')
                  else c for c in salida]
        for c in salida:            # lo que avisa de su valor (no es exacto, es improbable), solo si cambia
            for aviso in datos.get('avisos_mb', {}).get(c.campo, ()):
                l.aviso(aviso)
        self._anade_software(l, datos, salida)
        if any(c.campo == 'perfil_de_acceso' for c in salida):
            permiso_del_perfil(self, l)
        con_valor = [campo for campo in l.con_valor() if campo not in l.con_error]
        if 'macs' in con_valor and 'macs' not in l.borrar:
            suyas = list(existente.macs.all())
            ya = {m.direccion for m in suyas}
            nuevas = [m for m in datos['macs'] if m not in ya]
            if nuevas:
                salida += self._anade_macs(l, existente, datos, [m.direccion for m in suyas], nuevas)
        if 'acceso' in con_valor and 'acceso' not in l.borrar and not self._ya_lo_tiene(l, existente, 'acceso'):
            salida += self._anade_acceso(l, datos, [a.direccion for a in existente.accesos.all()])
        if 'ip' in con_valor and 'vrf_ip' not in l.con_error:
            salida += self._ip_principal(l, existente, datos)
        return [] if l.r.errores else salida

    def _ip_principal(self, l, maquina, datos):
        """La IP principal que pone la fila en una máquina que ya está: [Cambio] y datos['principal'] (lo pone
        completa(): la IP, la dirección de una nueva o SIN_PRINCIPAL), o [] si ya es esa."""
        antes = str(maquina.ip_principal.direccion.ip) if maquina.ip_principal_id else VACIO
        titulo = l.titulo('ip')
        if 'ip' in l.borrar:
            if not maquina.ip_principal_id:
                return []
            datos['principal'] = SIN_PRINCIPAL
            return [Cambio('ip', titulo, antes, VACIO)]
        ip, vrf = v.ip(l.fila.datos.get('ip')), datos.get('vrf_ip')
        registrada = (DireccionIP.objects.filter(direccion__host_es=str(ip.ip), vrf=vrf)
                      .select_related('maquina').first())
        if registrada is not None and registrada.pk == maquina.ip_principal_id:
            return []
        if registrada is not None and registrada.maquina_id and registrada.maquina_id != maquina.pk:
            l.error('ip', f'la IP {ip.ip} ya es de {registrada.maquina}')
            return []
        self.unico(l, f'ip-{vrf.pk if vrf else 0}', str(ip.ip), 'la IP')
        if registrada is None:
            self.permiso(l, 'red.add_direccionip', 'añadir IPs')
        else:
            self.permiso(l, 'red.change_direccionip', 'cambiar IPs')
            if not registrada.maquina_id:
                l.aviso(f'La IP {ip.ip} ya estaba registrada sin equipo (estado {registrada.get_estado_display()}): se '
                        'le asigna.')
        datos['principal'] = registrada if registrada is not None else ip
        return [Cambio('ip', titulo, antes, str(ip.ip))]

    def _anade_macs(self, l, maquina, datos, suyas, nuevas):
        """Las MACs de la fila que la máquina (que ya tiene `suyas`) no tiene, para añadírselas: [Cambio] y
        datos['anade_macs']. La de otra máquina es un error."""
        sueltas = self._macs_que_no_son_de_otra(l, nuevas, maquina if maquina.pk else None)
        if 'macs' in l.con_error:
            return []
        if maquina.pk or sueltas:
            if len(sueltas) < len(nuevas):
                self.permiso(l, 'maquinas.add_mac', 'añadir MACs')
            if sueltas:
                self.permiso(l, 'maquinas.change_mac', 'añadir MACs')
        datos['anade_macs'] = nuevas
        antes = [str(m).upper() for m in suyas]
        return [Cambio('macs', l.titulo('macs'), texto_de(antes), texto_de([*antes, *(str(m).upper() for m in nuevas)]))]

    def _anade_acceso(self, l, datos, suyos):
        """El acceso de la fila, para añadirlo a la máquina (que ya tiene `suyos`): [Cambio] y datos['anade_acceso']."""
        self.permiso(l, 'maquinas.add_acceso', f'añadir accesos («{l.titulo("acceso")}»)')
        datos['anade_acceso'] = datos['acceso']
        return [Cambio('acceso', l.titulo('acceso'), texto_de(suyos), texto_de([*suyos, datos['acceso']]))]

    def _anade_software(self, l, datos, salida):
        """El software que la fila añade a la máquina (el motor lo deja en datos['anade'], como lo que añade un varios
        a varios «solo añade»): lo pone completa(), con origen Importación, y no hace guardar la fila otra vez si es lo
        único que cambia. Pide su permiso."""
        nuevos = datos.get('anade', {}).pop('software', None)
        if not nuevos:
            return
        datos['anade_software'] = nuevos
        if 'guardar' in datos:
            datos['guardar'] = any(c.campo != 'software' for c in salida)
        self.permiso(l, 'aplicaciones.add_softwareinstalado', 'añadir software a las máquinas')

    def rellena(self, l, antes):
        """Como en todas, y lo que solo añade (las MACs, el acceso y el software): lo de esta fila que no pone la de la
        hoja anterior se le añade. La IP principal, si aquella no la pone (completa() la pone si la máquina aún no
        tiene ninguna); si pone otra, se avisa: no se cambia."""
        salida = super().rellena(l, antes)
        if l.r.errores:
            return []
        d, suyos = l.r.datos, antes.datos
        if 'macs' not in l.con_error:
            nuevas = [m for m in d.get('macs') or () if m not in (suyos.get('macs') or ())]
            if nuevas:
                salida += self._anade_macs(l, Maquina(), d, list(suyos.get('macs') or ()), nuevas)
        if d.get('acceso') and 'acceso' not in l.con_error and not lo_mismo(d['acceso'], suyos.get('acceso')):
            salida += self._anade_acceso(l, d, [suyos['acceso']] if suyos.get('acceso') else [])
        self._anade_software(l, d, salida)

        def escrito(valor):         # la IP, como se escribe (una registrada sin equipo o una nueva)
            if isinstance(valor, DireccionIP):
                return str(valor.direccion.ip)
            return str(valor.ip) if hasattr(valor, 'ip') else valor
        if 'ip' in l.r.dice and 'ip' not in l.con_error and d.get('ip') is not None:
            if suyos.get('ip') is None:
                d['principal_si_no_tiene'] = d['ip']
                salida.append(Cambio('ip', l.titulo('ip'), VACIO, escrito(d['ip'])))
            elif not lo_mismo(escrito(d['ip']), escrito(suyos['ip'])):
                l.aviso(f'{l.titulo("ip")}: no se cambia desde otra hoja (la pone la fila que la crea, la de la hoja '
                        f'«{antes.hoja}»).')
        if any(c.campo == 'perfil_de_acceso' for c in salida):
            permiso_del_perfil(self, l)
        return [] if l.r.errores else salida

    def completa(self, maquina, datos):
        """Lo que la fila solo añade a la máquina (el motor la llama al guardarla): sus MACs, su acceso y su software,
        si no los tiene (el software, con origen Importación, desde hoy), y su IP principal: la que pone una fila que ya
        está (o ninguna, con «(borrar)») y la de una fila «Completa», si la máquina aún no tiene ninguna."""
        for s in datos.get('anade_software') or ():
            SoftwareInstalado.objects.get_or_create(maquina=maquina, software=s,
                                                    defaults={'origen': OrigenSoftware.IMPORTACION})
        for mac in datos.get('anade_macs') or ():
            self._asigna_mac(maquina, mac)
        acceso = datos.get('anade_acceso')
        if acceso and not maquina.accesos.filter(direccion=acceso).exists():
            web = acceso.lower().startswith(('http://', 'https://'))
            nuevo = Acceso(maquina=maquina, tipo=TipoAcceso.WEB if web else TipoAcceso.OTRO, direccion=acceso)
            nuevo.full_clean()
            nuevo.save()
        principal = datos.get('principal')
        if principal is None and datos.get('principal_si_no_tiene') is not None:
            if not Maquina.objects.filter(pk=maquina.pk, ip_principal__isnull=False).exists():
                principal = datos['principal_si_no_tiene']
        if principal is SIN_PRINCIPAL:
            maquina.ip_principal = None
            maquina.save(update_fields=['ip_principal', 'modificado'])
        elif principal is not None:
            self._pon_principal(maquina, principal, datos.get('vrf_ip'))

    @staticmethod
    def _asigna_mac(maquina, mac):
        """La MAC, de la máquina: la que ya estaba registrada sin equipo se le asigna; si no estaba, se crea."""
        if maquina.macs.filter(direccion=mac).exists():
            return
        registrada = MAC.objects.filter(direccion=mac).first() or MAC(direccion=mac)
        if registrada.maquina_id and registrada.maquina_id != maquina.pk:
            raise ValidationError(f'La MAC {registrada} ya es de {registrada.maquina}.')
        registrada.maquina = maquina
        registrada.full_clean()
        registrada.save()

    @staticmethod
    def _pon_principal(maquina, ip, vrf=None):
        """La IP principal de la máquina: la registrada (vuelta a leer: puede haber cambiado al importar) o una nueva
        (la dirección, en ese VRF). La que es de otra máquina no se le quita."""
        if isinstance(ip, DireccionIP):
            ip = DireccionIP.objects.filter(pk=ip.pk).first() or ip
        else:
            ip = (DireccionIP.objects.filter(direccion__host_es=str(ip.ip), vrf=vrf).first()
                  or DireccionIP(direccion=ip, vrf=vrf))
        if ip.maquina_id and ip.maquina_id != maquina.pk:
            raise ValidationError(f'La IP {ip.direccion.ip} ya es de {ip.maquina}.')
        if ip.maquina_id != maquina.pk:
            ip.maquina = maquina
            ip.full_clean()
            ip.save()
        maquina.ip_principal = ip
        maquina.save(update_fields=['ip_principal', 'modificado'])

    def _ya_lo_tiene(self, l, maquina, campo):
        """¿La máquina ya tiene lo que dice esa columna (lo que sale al exportarla)?"""
        if campo in l.borrar:
            return False
        d = l.r.datos
        if campo == 'macs':
            return not set(d['macs']) - {m.direccion for m in maquina.macs.all()}
        if campo == 'ip':
            try:
                ip = v.ip(l.fila.datos.get('ip'))
            except v.Invalido:
                return False
            return (bool(maquina.ip_principal_id) and maquina.ip_principal.direccion.ip == ip.ip
                    and maquina.ip_principal.vrf_id == getattr(d.get('vrf_ip'), 'pk', None))
        return maquina.accesos.filter(direccion=d['acceso']).exists()

    def _por_el_nombre(self, l, nombre, retirada):
        """(máquina, por) de la que ya se llama como la fila (sin mayúsculas), o None. El nombre no se repite entre
        las que no están retiradas: es esa. Si solo se llaman así retiradas, la fila que dice Retirada es
        la retirada (si son varias, no se sabe cuál: hace falta su ID); la que no, una nueva (el nombre de una retirada
        se puede volver a usar), con aviso. En importa_global, lo que ha creado él mismo solo cuenta entre las que no
        están retiradas: dos retiradas, o una retirada y otra que no, pueden llamarse igual."""
        if not nombre:
            return None
        creadas = self.a.creados if self.a.grande else {}
        mismas = [m for m in Maquina.objects.filter(nombre__iexact=nombre).order_by('pk')
                  if not ((m._meta.label, m.pk) in creadas and (retirada or m.estado == EstadoMaquina.RETIRADA))]
        sin_retirar = [m for m in mismas if m.estado != EstadoMaquina.RETIRADA]
        if sin_retirar:
            return sin_retirar[0], 'el mismo nombre'
        if not mismas or l.por_id is not None:      # con su ID, es la del ID (existe())
            return None
        if not retirada:
            l.aviso(f'Ya hay una máquina retirada que se llama «{mismas[0]}»: se da de alta otra (el nombre de una '
                    'retirada se puede volver a usar).')
            return None
        if len(mismas) > 1:
            l.error('nombre', f'hay {len(mismas)} máquinas retiradas que se llaman así: para saber cuál es, la fila '
                              'tiene que llevar su ID (el de una exportación)')
            return None
        return mismas[0], 'el mismo nombre (retirada)'

    def crea(self, d):
        objeto = d['objeto']
        objeto.modelo = crea_nuevo(d['modelo']) if d['modelo'] else None
        if d.get('sistema_operativo') is not None:
            objeto.sistema_operativo = real(d['sistema_operativo'])
        objeto.responsable, objeto.departamento = real(d['responsable']), real(d['departamento'])
        objeto.proveedor = crea_proveedor(d['proveedor'])
        nombre_host = d['host'].nombre if isinstance(d['host'], Pendiente) else None
        if nombre_host:
            grande = self.a.grande

            def alojada():
                # el host que va más abajo en la hoja (o en una de después, en importa_global), al acabarla
                # (proceso._crea): primero, la que no está retirada
                host = (Maquina.objects.filter(nombre__iexact=nombre_host)
                        .order_by(models.Case(models.When(Maquina.RETIRADOS, then=1), default=0), 'pk').first())
                if host is None:
                    raise ValidationError(f'{self.columnas["host"].titulo}: no hay ninguna máquina que se llame '
                                          f'«{nombre_host}» (si venía en este mismo fichero, mira su fila).')
                if host.pk == objeto.pk:
                    raise ValidationError(f'{self.columnas["host"].titulo}: una máquina no puede estar alojada en sí '
                                          'misma.')
                if not grande and (host.tipo != TipoMaquina.FISICA or host.estado == EstadoMaquina.RETIRADA
                                   or host.categoria is None or host.categoria.tipo != 'servidor'):
                    raise ValidationError(f'{self.columnas["host"].titulo}: «{host}» no es un equipo físico sin retirar '
                                          'de una categoría de tipo Servidor: solo en uno de esos se puede alojar una '
                                          'máquina virtual.')
                # con el clúster de su anfitrión, como al guardarla (Maquina.save)
                Maquina.objects.filter(pk=objeto.pk).update(host=host, cluster=host.cluster_id)
            self.al_final.append(alojada)
        objeto.host = None if nombre_host else real(d['host'])
        objeto.full_clean()
        objeto.save()
        objeto.etiquetas.set(d['etiquetas'])
        for mac in d['macs']:
            self._asigna_mac(objeto, mac)
        if d['ip'] is not None:
            ip = d['ip'] if isinstance(d['ip'], DireccionIP) else DireccionIP(direccion=d['ip'], vrf=d.get('vrf_ip'))
            ip.maquina = objeto
            ip.full_clean()
            ip.save()
            objeto.ip_principal = ip
            objeto.save()
        if d.get('acceso'):
            web = d['acceso'].lower().startswith(('http://', 'https://'))
            Acceso.objects.create(maquina=objeto, tipo=TipoAcceso.WEB if web else TipoAcceso.OTRO, direccion=d['acceso'])
        for s in d.get('software') or ():
            SoftwareInstalado.objects.get_or_create(maquina=objeto, software=s,
                                                    defaults={'origen': OrigenSoftware.IMPORTACION})
        if objeto.perfil_de_acceso_id:
            # su perfil lo ha puesto quien puede cambiar los perfiles (permiso_del_perfil), con la IP principal de la
            # misma fila: ese es su destino (Maquina.save confirmó el de antes de ponerle la IP)
            from descubrimiento.probar import confirma_destino
            confirma_destino(objeto)
        return objeto


class ReglaPeriferico(Regla):
    """La hoja «Periféricos» (una para todos, con su tipo en la columna Tipo) y las de antes, una por tipo
    («Monitores»: plantillas.HojaAntigua), que ponen su tipo en todas sus filas. Cada fila se reconoce por su ID, por
    su nº de inventario o, si no lo trae (o no está), por su nº de serie entre los que no tienen nº de inventario
    (como perifericos.busqueda). La ubicación va por su ruta dentro de la sede de la columna Sede, que no se guarda.
    Los campos personalizados de un tipo, solo en los de ese tipo (extras). El responsable (la columna
    «Usuario» de antes) se busca como toda persona de una plantilla (Regla.contacto), el departamento por su ruta o su
    nombre, la máquina a la que está conectado por su nombre (Regla.maquina) y el proveedor se crea si falta
    (Regla.proveedor). El nº de inventario no puede ser el de una máquina (Periferico.clean) ni el de una fila de una
    hoja de máquinas del mismo fichero (no_es_de_una_maquina). Las pulgadas, la resolución y las conexiones son campos
    personalizados (perifericos.pantalla)."""
    modelo = Periferico

    def comprueba(self, l):
        modelo, texto = self.modelo_de_equipo(l)
        num_inventario, num_serie = l('num_inventario'), l('num_serie')
        l.r.texto = ' · '.join(x for x in (texto, num_inventario or num_serie) if x)
        tipo = self.tipo(l)
        # quién lo tiene: las personas, los grupos y las máquinas que crea una hoja anterior de este mismo fichero
        # llegan como Pendiente (se buscan al crear, con real()); el proveedor que no existe, como ProveedorNuevo
        responsable = self.contacto(l, 'responsable')
        departamento = self.departamento(l)
        conectado_a = self.maquina(l, 'conectado_a', l('conectado_a'))
        proveedor = self.proveedor(l)
        objeto = Periferico(
            tipo=tipo, modelo=modelo if isinstance(modelo, Modelo) else None,
            num_inventario=num_inventario, num_serie=num_serie,
            estado=l('estado', v.opcion, EstadoPeriferico.choices, 'en_uso'), fecha_baja=l('fecha_baja', v.fecha),
            responsable=responsable if isinstance(responsable, Contacto) else None,
            departamento=departamento if isinstance(departamento, GrupoContactos) else None,
            conectado_a=conectado_a if isinstance(conectado_a, Maquina) else None, ubicacion=self.donde(l),
            proveedor=proveedor if isinstance(proveedor, Proveedor) else None,
            fecha_compra=l('fecha_compra', v.fecha), fin_garantia=l('fin_garantia', v.fecha),
            ultima_verificacion=l('ultima_verificacion', v.fecha), comentarios=l('comentarios'))
        etiquetas = self.etiquetas(l)
        existente, por, otro = self._ya_esta(num_inventario, num_serie)
        # los campos de su tipo: el de la fila o, si no lo dice (la hoja no lo trae o la celda va vacía), el que ya tiene
        ya = l.por_id or existente
        self.extras(l, objeto, tipo.pk if tipo is not None and (ya is None or not l.vacia('tipo'))
                    else getattr(ya, 'tipo_id', None))
        l.r.datos = {'objeto': objeto, 'modelo': modelo, 'responsable': responsable, 'departamento': departamento,
                     'conectado_a': conectado_a, 'proveedor': proveedor, 'etiquetas': etiquetas}
        self.unico(l, 'inventario-periferico', num_inventario, 'el nº de inventario')
        self.no_es_de_una_maquina(l, num_inventario)
        # el nº de serie solo dice cuál es en los que no tienen nº de inventario: solo se repite entre ellos
        self.unico(l, 'serie-periferico', '' if num_inventario else num_serie, 'el nº de serie')
        if self.existe(l, existente, por):
            return None
        if otro is not None:
            l.aviso(f'El nº de serie «{num_serie}» es también el de «{otro}» (nº de inventario {otro.num_inventario}): '
                    'se da de alta como otro periférico.')
        self.no_retirada(l, objeto.ubicacion)
        if not num_serie and not num_inventario:
            l.aviso('Sin nº de serie ni de inventario (ni ID): no se puede saber si ya está en el inventario.')
        l.valida(objeto, excluir=[campo for campo, valor in (('responsable', responsable), ('departamento', departamento),
                                                             ('conectado_a', conectado_a))
                                  if isinstance(valor, Pendiente)] + ([] if tipo else ['tipo']))
        return None

    def _ya_esta(self, num_inventario, num_serie):
        """(periférico, por qué, otro): el que tiene el nº de inventario de la fila o, si no lo trae o no está, el que
        tiene su nº de serie y no tiene nº de inventario (otro: el que tiene ese nº de serie con un nº de inventario,
        que no es este). En importa_global, con nº de inventario solo por él: cada fila es la que es en la base de la
        que viene, y el nº de serie se repite en los que tienen nº de inventario."""
        if num_inventario:
            p = Periferico.objects.filter(num_inventario__iexact=num_inventario).first()
            if p is not None:
                return p, 'el mismo nº de inventario', None
            if self.a.grande:
                return None, '', None
        if not num_serie:
            return None, '', None
        p = Periferico.objects.filter(num_serie__iexact=num_serie, num_inventario='').first()
        if p is not None:
            return p, 'el mismo nº de serie', None
        return None, '', Periferico.objects.filter(num_serie__iexact=num_serie).exclude(num_inventario='').first()

    def no_es_de_una_maquina(self, l, num_inventario):
        """El nº de inventario es único también frente a las máquinas: el de una del inventario lo
        dice Periferico.clean (l.valida); aquí, el de una fila de una hoja de máquinas de este mismo fichero (la clave
        que deja ReglaMaquina en vistos)."""
        donde = self.a.vistos.get(('inventario-maquina', v.clave(num_inventario))) if num_inventario else None
        if donde:
            l.error('num_inventario', f'es el de la máquina de la {donde}')

    def departamento(self, l):
        """El grupo de personas (departamento) de la fila, por su ruta o por su nombre (personas.grupos.busca, la misma
        búsqueda que Regla.grupo); el que crea la hoja «Grupos de personas» de este mismo fichero, como Pendiente
        (importa_global ya lo ha creado). Si no hay ninguno o hay varios, None con el error de la celda."""
        try:
            return grupos.busca(l('departamento'), None if self.a.grande else self.a.pendientes)
        except grupos.NoEncontrado as e:
            l.error('departamento', f'{e} (Personas → Grupos de personas)')
        except grupos.Ambiguo as e:
            l.error('departamento', str(e))
        return None

    def tipo(self, l):
        """El tipo de la fila, del catálogo por su nombre, sin tildes ni mayúsculas (también la clave de antes,
        «camara»): el que pone la hoja (la de antes «Monitores», HojaAntigua) o, si no pone ninguno, el de su celda Tipo.
        Si la celda dice otro que la hoja, o no existe, es un error de la celda."""
        fijo = self.p.fijos.get('tipo')
        escrito = v.texto(l.fila.datos.get('tipo')) if fijo else l('tipo')
        if fijo and escrito and v.clave(escrito) != v.clave(fijo):
            l.error('tipo', f'dice «{escrito}» y la hoja «{l.r.hoja}» es la de los de tipo «{fijo}»: déjala vacía o pon '
                            f'«{fijo}»')
            return None
        nombre = fijo or escrito
        if not nombre:
            return None
        tipo = self.del_catalogo(TipoPeriferico, nombre__unaccent__iexact=nombre)
        if tipo is None:
            l.error('tipo', f'no existe el tipo de periférico «{nombre}» (Catálogos → Tipos de periférico)')
        return tipo

    def donde(self, l):
        """La ubicación de la fila, por su ruta dentro de la sede de la columna Sede, que no se guarda (la de un
        periférico es la de su ubicación) o, sin ella, «Sede · ruta» (ubicaciones.rutas). La sede, sin las retiradas
        (en importa_global, todas); la ubicación, primero entre las que no están retiradas y, si no está, entre todas:
        lo que ya está en una retirada sigue siendo «ya está», y en una fila nueva es un error (no_retirada)."""
        nombre_sede, escrita = l('sede'), l('ubicacion')
        sede = None
        if nombre_sede:
            sede = self.del_catalogo(Sede, 1, *([] if self.a.grande else [~Sede.RETIRADOS]), nombre__iexact=nombre_sede)
            if sede is None:
                l.error('sede', f'no existe la sede «{nombre_sede}» (o está retirada)')
        if not escrita:
            if nombre_sede:
                l.aviso('La sede sola no se guarda: es auxiliar de la ubicación.')
            return None
        consultas = [Ubicacion.objects.all()] if self.a.grande else [Ubicacion.objects.filter(~Ubicacion.RETIRADOS),
                                                                      Ubicacion.objects.all()]
        primero = None
        for consulta in consultas:
            try:
                return rutas.busca(escrita, sede, consulta)
            except rutas.Ambigua as e:
                l.error('ubicacion', str(e))
                return None
            except rutas.NoEncontrada as e:
                primero = primero or e
        l.error('ubicacion', str(primero))
        return None

    def extras(self, l, objeto, tipo_id=None):
        """Los campos personalizados de la fila (Regla.extras) con los de su tipo (Periferico.CAMPOS_DE_TIPO;
        tipo_id: el de la fila). Se guardan los generales y los de su tipo; uno de su tipo que es obligatorio, si
        falta, solo en las filas nuevas (en una que ya está, vacía es «no cambia»). Un valor en uno de otro
        tipo es un error de su celda, salvo en importa_global: allí todo entra tal cual (es lo que la base ya
        tenía)."""
        todos = self.personalizados
        if self.a.grande or tipo_id is None:      # sin tipo (la fila ya da error por él), no se sabe cuáles son
            return super().extras(l, objeto)
        suyos = [c for c in todos if not c.tipo_periferico_id or c.tipo_periferico_id == tipo_id]
        que = Periferico._meta.get_field('tipo').verbose_name
        for c in todos:
            if c not in suyos and not v.vacio(l.fila.datos.get(c.nombre_campo)):
                l.error(c.nombre_campo, f'solo es de los de {que} «{c.tipo_periferico.nombre}»')
            elif (c in suyos and c.tipo_periferico_id and c.obligatorio and c.tipo != 'si_no'
                  and v.vacio(l.fila.datos.get(c.nombre_campo))):
                l.falta(c.nombre_campo)
        self.__dict__['personalizados'] = suyos
        try:
            super().extras(l, objeto)
        finally:
            self.__dict__['personalizados'] = todos

    def crea(self, d):
        objeto = d['objeto']
        objeto.modelo = crea_nuevo(d['modelo']) if d['modelo'] else None
        objeto.responsable = real(d['responsable'])
        objeto.departamento = real(d['departamento'])
        objeto.conectado_a = real(d['conectado_a'])
        objeto.proveedor = crea_proveedor(d['proveedor'])
        objeto.full_clean()
        objeto.save()
        objeto.etiquetas.set(d['etiquetas'])
        return objeto


class ReglaContacto(Regla):
    """La plantilla Personas. Cada fila se reconoce por lo primero que tenga de login, código y correo
    (personas.busqueda.identifica); sin ninguno de los tres se crea igual, con un aviso. Lo que se crea en el mismo
    libro se cita por su login, su código o su correo (personas.busqueda.busca)."""
    modelo = Contacto

    def comprueba(self, l):
        nombre = l('nombre')
        login, codigo, correo = l('login'), l('codigo'), l('correo')
        if not self.a.grande:               # importa_global: como estaban (la web los guarda en minúsculas)
            login, correo = login.lower(), correo.lower()
        l.r.texto = f'{login} · {nombre}' if login else nombre
        sus_grupos = self.sus_grupos(l)
        sede, ubicacion = self.donde(l)
        empresa = self.proveedor(l, 'empresa')
        objeto = Contacto(nombre=nombre, login=login or None, codigo=codigo, correo=correo, telefono=l('telefono'),
                          cargo=l('cargo'), tipo=l('tipo', v.opcion, TipoPersona.choices, TipoPersona.PLANTILLA),
                          empresa=empresa if isinstance(empresa, Proveedor) else None, sede=sede, ubicacion=ubicacion,
                          fecha_alta=l('fecha_alta', v.fecha), fecha_baja=l('fecha_baja', v.fecha),
                          activo=l('activo', lambda x: v.vacio(x) or v.si_no(x)),
                          descripcion=l('descripcion'), comentarios=l('comentarios'))
        etiquetas = self.etiquetas(l)
        l.r.datos = {'objeto': objeto, 'grupos': sus_grupos, 'etiquetas': etiquetas, 'empresa': empresa}
        campo, valor = busqueda.clave(login, codigo, correo)
        self.unico(l, 'persona', valor, dict(RECONOCE).get(campo, ''))
        try:
            # importa_global: cada fila es una persona (dos pueden compartir el código o el correo)
            existente = busqueda.identifica(login, codigo, correo, solo_su_clave=self.a.grande)
        except busqueda.Ambigua as e:
            l.error(campo, f'{e}; si es una de ellas, escribe su login, y si es otra, ponle un login o un código')
            existente = None
        # también la que solo se reconoce por su ID (la de una exportación de aquí)
        if self.existe(l, existente, self.por(campo, valor, existente) if existente is not None else ''):
            return None
        if campo is None:
            l.aviso('Sin login, código ni correo (ni ID): se crea, pero al volver a importarla solo se reconocerá por '
                    'su ID (el que le pone la exportación).')
        elif not self.a.grande:
            self.otra_con_lo_mismo(l, campo, {'login': login, 'codigo': codigo, 'correo': correo})
        self.extras(l, objeto)
        l.valida(objeto)
        return ('contacto', login) if login else None

    @staticmethod
    def por(campo, valor, existente):
        """Por qué se sabe que ya está: «el mismo código» o, si lo de la fila es otro dato suyo, cuál («el correo de la
        fila es su login»)."""
        nombres, (suyo, su_valor) = dict(RECONOCE), existente.clave()
        if suyo != campo and su_valor.lower() == valor.lower():
            return f'{nombres[campo]} de la fila es su {nombres[suyo].removeprefix("el ")}'
        return nombres[campo].replace('el ', 'el mismo ', 1)

    def otra_con_lo_mismo(self, l, campo, datos):
        """Un aviso si otro dato de la fila (su código o su correo) es con lo que se reconoce a otra persona: se crea
        otra, pero quizá sea la misma."""
        otros = {c: valor for c, valor in datos.items() if valor and c != campo}
        if not otros:
            return
        claves = {valor.lower(): c for c, valor in otros.items()}
        for persona in (Contacto.objects.alias(clave=clave_de_la_persona())
                        .filter(clave__in=list(claves)).order_by('pk')[:2]):
            suyo, valor = persona.clave()
            que = dict(RECONOCE)[claves.get(valor.lower(), suyo)]
            l.aviso(f'{capfirst(que)} «{valor}» es con lo que se reconoce a «{persona}»: se crea otra persona; si es la '
                    'misma, cámbiala a ella en vez de importar esta fila.')

    def sus_grupos(self, l):
        """Sus grupos, cada uno por su ruta («Informática / Sistemas») o por su nombre, que no se repite
        (personas.grupos.busca); también los que crea una hoja anterior del mismo libro (la de los grupos va antes que
        esta: importacion/orden.py)."""
        sus_grupos = []
        for escrito in l('grupos', v.nombres) or []:
            try:
                sus_grupos.append(grupos.busca(escrito, self.a.pendientes))
            except grupos.NoEncontrado as e:
                l.error('grupos', f'{e} (Personas → Grupos de personas)')
            except grupos.Ambiguo as e:
                l.error('grupos', str(e))
        return sus_grupos

    def revisa(self, hoja, fila):
        r = super().revisa(hoja, fila)
        if r.estado == 'nueva':
            # lo que se crea en este mismo libro se cita también por su código y por su correo (el login lo apunta
            # Regla.revisa): personas.busqueda.busca
            objeto = r.datos['objeto']
            texto = f'{objeto} (hoja «{r.hoja}», fila {r.numero})'
            for campo in ('codigo', 'correo'):
                valor = getattr(objeto, campo)
                if valor:
                    apuntadas = self.a.pendientes[busqueda.PENDIENTES[campo]]
                    antes = apuntadas.get(v.clave(valor))
                    apuntadas[v.clave(valor)] = {'nombre': valor, 'tipo': None,
                                                 'textos': [*(antes['textos'] if antes else ()), texto]}
        return r

    def donde(self, l):
        """(sede, ubicación): la sede por su nombre y la ubicación por su ruta en esa sede o «Sede · ruta» (no tiene
        por qué ser de su sede), sin las retiradas, como en el formulario; en importa_global, lo que ya estaba entra
        igual. Las hojas de las sedes y de las ubicaciones van antes que esta (importacion/orden.py): lo que crean en
        el mismo libro ya está."""
        nombre_sede, escrita = l('sede'), l('ubicacion')
        sede = None
        if nombre_sede:
            sede = self.del_catalogo(Sede, 1, *([] if self.a.grande else [~Sede.RETIRADOS]), nombre__iexact=nombre_sede)
            if sede is None:
                l.error('sede', f'no existe la sede «{nombre_sede}» (o está retirada)')
        try:
            return sede, ubicacion_de_la_persona(escrita, sede, todas=self.a.grande)
        except (rutas.NoEncontrada, rutas.Ambigua) as e:
            l.error('ubicacion', str(e))
        return sede, None

    def crea(self, d):
        objeto = d['objeto']
        objeto.empresa = crea_proveedor(d['empresa']) if d.get('empresa') else None
        objeto.full_clean()
        objeto.save()
        objeto.grupos.set([real(g) for g in d['grupos']])
        objeto.etiquetas.set(d['etiquetas'])
        return objeto


def ubicacion_de_la_persona(escrita, sede, todas=False):
    """La ubicación escrita en la fila de una persona (None si no hay nada): su ruta dentro de su sede o, si es de otra
    (no tiene por qué ser de la suya) o no tiene sede, «Sede · ruta». todas: también las retiradas (lo que ya estaba).
    rutas.NoEncontrada o rutas.Ambigua si no hay una."""
    nombre_sede, _ = rutas.separa(escrita)
    otra = bool(nombre_sede) and rutas.sede_llamada(nombre_sede) is not None
    consulta = Ubicacion.objects.all() if todas else Ubicacion.objects.filter(~Ubicacion.RETIRADOS)
    return rutas.busca(escrita, None if otra else sede, consulta)


class ReglaAplicacion(Regla):
    modelo = Aplicacion

    def prepara(self, hoja):
        # una aplicación puede depender de otra que está más abajo en la misma hoja
        self.en_hoja = {v.clave(v.texto(f.datos.get('nombre'))) for f in hoja.filas}

    def usada_por(self, l):
        """Los grupos de personas de «Usada por», por su ruta o por su nombre (Regla.grupo): los que ya hay o los que
        crea una hoja anterior de este mismo fichero (Pendiente)."""
        return [g for g in (self.grupo(escrito, l, 'usada_por') for escrito in l('usada_por', v.nombres) or [])
                if g is not None]

    def comprueba(self, l):
        nombre = l('nombre')
        l.r.texto = nombre
        responsable = self.contacto(l, 'responsable')
        funcional = self.contacto(l, 'responsable_funcional')
        proveedor = self.proveedor(l)
        depende = []
        for otra in l('depende_de', v.nombres) or []:
            if v.clave(otra) == v.clave(nombre) and not self.a.grande:
                l.error('depende_de', 'no puede depender de sí misma')
                continue
            app = self.aplicacion(otra)
            if app is None and v.clave(otra) in self.en_hoja:
                app = Pendiente('aplicacion', otra)     # más abajo en esta hoja: repasa() la confirma
            if app is None:
                l.error('depende_de', f'no hay ninguna aplicación que se llame «{otra}»')
            else:
                depende.append(app)
        servidores = [m for m in (self.maquina(l, 'despliegues', s) for s in l('despliegues', v.nombres) or []) if m]
        if servidores:
            self.permiso(l, 'aplicaciones.add_despliegue', 'indicar dónde está desplegada una aplicación')
        usada_por = self.usada_por(l)
        objeto = Aplicacion(
            nombre=nombre, estado=l('estado', v.opcion, EstadoAplicacion.choices, EstadoAplicacion.PRODUCCION),
            criticidad=l('criticidad', v.opcion, Criticidad.choices, ''),
            alojamiento=l('alojamiento', v.opcion, Alojamiento.choices, Alojamiento.PROPIA),
            descripcion=l('descripcion'), url=l('url'),
            responsable=responsable if isinstance(responsable, Contacto) else None,
            responsable_funcional=funcional if isinstance(funcional, Contacto) else None,
            proveedor=proveedor if isinstance(proveedor, Proveedor) else None,
            documentacion=l('documentacion'), comentarios=l('comentarios'))
        etiquetas = self.etiquetas(l)
        self.extras(l, objeto)
        # lo que se crea aparte o se busca al crear (Pendiente, ProveedorNuevo), y lo de varios por su campo
        l.r.datos = {'objeto': objeto, 'responsable': responsable, 'responsable_funcional': funcional,
                     'proveedor': proveedor, 'depende_de': depende, 'usada_por': usada_por, 'etiquetas': etiquetas,
                     'despliegues': servidores}
        self.unico(l, 'aplicacion', nombre, 'la aplicación')
        existente = Aplicacion.objects.filter(nombre__iexact=nombre).first() if nombre else None
        if self.existe(l, existente, 'el mismo nombre'):
            return None
        l.valida(objeto, excluir=[campo for campo, valor in (('responsable', responsable),
                                                             ('responsable_funcional', funcional))
                                  if isinstance(valor, Pendiente)])
        return 'aplicacion', nombre

    def cambios(self, l, existente, datos):
        """Como en todas, y «Desplegada en», que solo añade (Columna.solo_anade): las máquinas de la celda en las que la
        aplicación aún no está salen como cambio, y al guardar las pone completa() (nunca quita ninguna)."""
        salida = super().cambios(l, existente, datos)
        if l.r.errores or 'cambiado' not in datos or 'despliegues' not in l.con_valor() or 'despliegues' in l.con_error:
            return salida
        suyas = [d.maquina for d in existente.despliegues.select_related('maquina')]
        antes = sorted({self.nombre_maquina(m) for m in suyas}, key=v.clave)
        # por cuál es (una retirada y otra en uso se llaman igual), no por su nombre
        ya = {_cual(m) for m in suyas}
        nuevas = list(dict.fromkeys(self.nombre_maquina(m) for m in datos.get('despliegues', ()) if _cual(m) not in ya))
        if nuevas:
            salida.append(Cambio('despliegues', l.titulo('despliegues'), texto_de(antes), texto_de([*antes, *nuevas])))
        return salida

    def repasa(self, filas):
        # una aplicación que depende de otra de esta hoja que no se va a crear (tiene errores) tampoco se crea: se
        # quedaría sin esa dependencia. Y entonces tampoco las que dependen de ella, por eso se repite.
        creadas = self.a.pendientes['aplicacion']
        cambia = True
        while cambia:
            cambia = False
            for f in filas:
                if f.estado != 'nueva':
                    continue
                faltan = [o.nombre for o in f.datos.get('depende_de', ())
                          if isinstance(o, Pendiente) and v.clave(o.nombre) not in creadas]
                if faltan:
                    f.errores.append('Depende de: ' + ', '.join(f'«{o}»' for o in faltan)
                                     + ' tiene errores en esta hoja y no se creará')
                    f.estado = 'error'
                    creadas.pop(v.clave(f.datos['objeto'].nombre), None)
                    cambia = True
        # las de más abajo, con el nombre con el que las crea su fila (puede llevar otras tildes o mayúsculas)
        for f in filas:
            if f.datos.get('depende_de'):
                f.datos['depende_de'] = [
                    Pendiente('aplicacion', creadas[v.clave(o.nombre)]['nombre'])
                    if isinstance(o, Pendiente) and v.clave(o.nombre) in creadas else o
                    for o in f.datos['depende_de']]

    def crea(self, d):
        objeto = d['objeto']
        objeto.responsable = real(d['responsable'])
        objeto.responsable_funcional = real(d['responsable_funcional'])
        objeto.proveedor = crea_proveedor(d['proveedor'])
        objeto.full_clean()
        objeto.save()
        objeto.usada_por.set([real(g) for g in d['usada_por']])
        objeto.etiquetas.set(d['etiquetas'])
        self.completa(objeto, d)

        def dependencias():
            # al final de la hoja: la aplicación de la que depende puede estar más abajo en la misma hoja
            otras, faltan = [], []
            for app in d['depende_de']:
                try:
                    otras.append(real(app))
                except ValidationError:
                    faltan.append(app.nombre)
            if faltan:
                raise ValidationError(f'«{objeto}» se ha creado sin sus dependencias: no se encuentra '
                                      + ', '.join(f'«{n}»' for n in faltan) + '.')
            objeto.depende_de.set(otras)
        self.al_final.append(dependencias)
        return objeto

    def completa(self, existente, datos):
        """«Desplegada en» solo añade: un despliegue (en Producción y sin función) en cada máquina de la celda en la
        que la aplicación aún no está, ni la pone una fila de la hoja «Despliegues» de este mismo fichero (esa lo crea
        con su entorno y su función). Nunca quita ninguno. Devuelve los que crea."""
        ya = set(existente.despliegues.values_list('maquina_id', flat=True))
        de_la_hoja = {_cual(f.datos['maquina']) for h in self.a.hojas
                      if h.plantilla.modelo == 'aplicaciones.Despliegue' for f in h.filas
                      if f.estado == 'nueva' and v.clave(f.datos['aplicacion'].nombre) == v.clave(existente.nombre)}
        creados = []
        for servidor in datos.get('despliegues', ()):
            maquina = real(servidor)
            if maquina.pk in ya or _cual(servidor) in de_la_hoja:
                continue
            despliegue = Despliegue(aplicacion=existente, maquina=maquina, entorno=Entorno.PRODUCCION)
            despliegue.full_clean()
            despliegue.save()
            ya.add(maquina.pk)
            creados.append(despliegue)
        return creados


def _cual(maquina):
    """Cómo se compara una máquina de una fila con otra: la del inventario, por cuál es (una retirada y otra en uso
    pueden llamarse igual); la que crea otra hoja de este mismo fichero (Pendiente), por su nombre."""
    return ('nombre', v.clave(maquina.nombre)) if isinstance(maquina, Pendiente) else ('id', maquina.pk)


def _destino(x):
    """('contacto' o 'maquina', la persona o máquina) de algo a lo que se asigna una licencia: la de verdad o la que
    crea otra hoja de este mismo fichero (Pendiente; una persona, por su login, su código o su correo)."""
    if isinstance(x, Pendiente):
        return ('contacto' if PENDIENTES[x.tipo][0] is Contacto else 'maquina'), x
    return ('contacto' if isinstance(x, Contacto) else 'maquina'), x


class ReglaLicencia(Regla):
    """Las licencias: el producto con su nº de contrato o referencia dicen si ya está (sin mayúsculas; el contrato
    vacío, uno más). El fabricante y el proveedor se crean si faltan; el departamento (un grupo de personas), por
    su ruta o por su nombre; la aplicación, también la que crea la hoja «Aplicaciones» de este mismo fichero. «Asignada
    a personas» y «Asignada a máquinas» solo añaden (Columna.solo_anade; cambios() y completa())."""
    modelo = Licencia

    def departamento(self, l):
        """El grupo de personas responsable, por su ruta o por su nombre (Regla.grupo)."""
        return self.grupo(l('departamento'), l, 'departamento')

    def para_la_aplicacion(self, l):
        nombre = l('para_la_aplicacion')
        app = self.aplicacion(nombre) if nombre else None
        if nombre and app is None:
            l.error('para_la_aplicacion', f'no hay ninguna aplicación que se llame «{nombre}»')
        return app

    def asignadas(self, l):
        """(personas, máquinas) de «Asignada a personas» y «Asignada a máquinas»: las que hay o las que crean otras hojas
        de este mismo fichero (Pendiente), cada una una vez. Cada persona, como en todas las columnas que nombran a una
        (Regla.busca_persona); uno que es de varias personas es un error que las nombra, y uno que no es de ninguna
        persona, pero sí el nombre de una máquina, un error que dice que va en «Asignada a máquinas»."""
        personas, maquinas = [], []
        for nombre in l('asignada_a_personas', v.nombres) or []:
            persona, error = self._persona(nombre)
            if persona is not None:
                self.ya_no_esta(l, 'asignada_a_personas', nombre, persona)
                personas += [] if persona in personas else [persona]
            elif isinstance(error, busqueda.Ambigua):
                l.error('asignada_a_personas', str(error))
            else:
                # el nombre de una máquina: su columna es la de al lado
                es_maquina = self.busca_maquina(nombre) is not None
                l.error('asignada_a_personas', str(error) + (
                    ' (es el nombre de una máquina: va en «Asignada a máquinas»)' if es_maquina else ''))
        for nombre in l('asignada_a_maquinas', v.nombres) or []:
            maquina = self.maquina(l, 'asignada_a_maquinas', nombre)
            if maquina is not None and maquina not in maquinas:
                maquinas.append(maquina)
        return personas, maquinas

    def comprueba(self, l):
        producto, contrato = l('producto'), l('contrato')
        l.r.texto = producto + (f' · {contrato}' if contrato else '')
        fabricante = self.fabricante(l)
        responsable = self.contacto(l, 'responsable')
        departamento, aplicacion = self.departamento(l), self.para_la_aplicacion(l)
        proveedor = self.proveedor(l)
        puestos = l('puestos', v.entero)
        personas, maquinas = self.asignadas(l)
        if personas or maquinas:
            self.permiso(l, 'licencias.add_asignacionlicencia', 'asignar licencias')
        tipo = l('tipo', v.opcion, TipoLicencia.choices, TipoLicencia.SUSCRIPCION)
        objeto = Licencia(
            producto=producto, fabricante=fabricante if isinstance(fabricante, Fabricante) else None, tipo=tipo,
            puestos=puestos, contrato=contrato, inicio=l('inicio', v.fecha), caducidad=l('caducidad', v.fecha),
            se_renueva_sola=bool(l('se_renueva_sola', v.si_no)), donde_clave=l('donde_clave'),
            responsable=responsable if isinstance(responsable, Contacto) else None,
            departamento=departamento if isinstance(departamento, GrupoContactos) else None,
            importe_anual=l('importe_anual', v.decimal),
            # vacía: Anual, o Único si es perpetua, como al guardar en la web
            periodicidad=l('periodicidad', v.opcion, Periodicidad.choices, '') or periodicidad_por_defecto(tipo),
            documentacion=l('documentacion'), retirada=bool(l('retirada', v.si_no)),
            para_la_aplicacion=aplicacion if isinstance(aplicacion, Aplicacion) else None,
            proveedor=proveedor if isinstance(proveedor, Proveedor) else None, comentarios=l('comentarios'))
        etiquetas = self.etiquetas(l)
        self.extras(l, objeto)
        # lo que se crea aparte o se busca al crear (Nuevo, ProveedorNuevo, Pendiente), también si la fila ya está; las
        # personas y las máquinas a las que solo se añade (completa)
        l.r.datos = {'objeto': objeto, 'fabricante': fabricante, 'responsable': responsable, 'departamento': departamento,
                     'para_la_aplicacion': aplicacion, 'proveedor': proveedor, 'etiquetas': etiquetas,
                     'asignada_a_personas': personas, 'asignada_a_maquinas': maquinas}
        self.unico(l, 'licencia', f'{producto} | {contrato}', 'la licencia (producto y contrato)')
        existente = Licencia.objects.filter(producto__iexact=producto, contrato__iexact=contrato).first() if producto else None
        if self.existe(l, existente, 'el mismo producto y contrato'):
            return None
        if puestos is not None and len(personas) + len(maquinas) > puestos:
            l.aviso(f'Asignada a {len(personas) + len(maquinas)} y tiene {puestos} puesto{"s" if puestos != 1 else ""}: '
                    'saldrá en rojo.')
        l.valida(objeto, excluir=[campo for campo, valor in (('responsable', responsable), ('departamento', departamento),
                                                             ('para_la_aplicacion', aplicacion))
                                  if isinstance(valor, Pendiente)])
        return None

    def cambios(self, l, existente, datos):
        """Como en todas, y «Asignada a personas» y «Asignada a máquinas», que solo añaden (Columna.solo_anade): quien no
        la tiene ahora (una vigente) sale como cambio, y al guardar completa() se la asigna desde hoy (nunca quita
        ninguna). Si así pasa de sus puestos, se avisa, como en lo nuevo."""
        salida = super().cambios(l, existente, datos)
        if l.r.errores or 'cambiado' not in datos:
            return salida
        vigentes = list(existente.asignaciones.vigentes().select_related('contacto', 'maquina'))
        nombre = lambda x: texto_de(x) if isinstance(x, Pendiente) else (     # noqa: E731
            referencias.texto_persona(x) if isinstance(x, Contacto) else self.nombre_maquina(x))
        anadidas = 0
        for campo, tipo in (('asignada_a_personas', 'contacto'), ('asignada_a_maquinas', 'maquina')):
            suyas = [getattr(a, tipo) for a in vigentes if getattr(a, f'{tipo}_id')]
            ya = {x.pk for x in suyas}
            nuevas = [x for x in datos.get(campo, ()) if isinstance(x, Pendiente) or x.pk not in ya]
            if nuevas:
                antes = list(dict.fromkeys(nombre(x) for x in suyas))
                salida.append(Cambio(campo, l.titulo(campo), texto_de(antes),
                                     texto_de([*antes, *(nombre(x) for x in nuevas)])))
                anadidas += len(nuevas)
        puestos = datos['cambiado'].puestos
        if anadidas and puestos is not None and len(vigentes) + anadidas > puestos:
            l.aviso(f'Asignada a {len(vigentes) + anadidas} y tiene {puestos} puesto{"s" if puestos != 1 else ""}: '
                    'saldrá en rojo.')
        return salida

    def crea(self, d):
        objeto = d['objeto']
        objeto.fabricante = crea_nuevo(d['fabricante']) if d['fabricante'] else None
        objeto.responsable = real(d['responsable'])
        objeto.departamento = real(d['departamento'])
        objeto.para_la_aplicacion = real(d['para_la_aplicacion'])
        objeto.proveedor = crea_proveedor(d['proveedor'])
        objeto.full_clean()
        objeto.save()
        objeto.etiquetas.set(d['etiquetas'])
        if self.a.grande:
            # importa_global: al acabar todas las hojas, cuando ya están las de la hoja «Asignaciones de licencias»
            # (van después y llevan su periodo): solo se añade a quien aún no la tenga
            self.al_final.append(lambda: self.completa(objeto, d))
        else:
            self.completa(objeto, d)
        return objeto

    def de_la_hoja_de_asignaciones(self, licencia):
        """Las personas y máquinas a las que una fila nueva y vigente de la hoja «Asignaciones de licencias» de este
        mismo fichero da esa licencia: {(tipo, pk)}. Se mira al crear (completa()), cuando ya está creado lo que crean
        las hojas de antes: lo de otras hojas (Pendiente) es lo que han creado, aunque cada hoja nombre a la persona de
        otra forma (por su login o por su código); lo que no se ha creado (su fila falló) no cuenta."""
        salida = set()
        for h in self.a.hojas:
            if h.plantilla.modelo != 'licencias.AsignacionLicencia':
                continue
            for f in h.filas:
                suya, objeto = f.datos.get('licencia'), f.datos.get('objeto')
                if f.estado != 'nueva' or objeto is None or not es_vigente(objeto.desde, objeto.hasta):
                    continue
                if isinstance(suya, LicenciaNueva):
                    suya = (v.clave(suya.producto), v.clave(suya.contrato)) == (v.clave(licencia.producto),
                                                                                v.clave(licencia.contrato))
                else:
                    suya = getattr(suya, 'pk', None) == licencia.pk
                destino = f.datos.get('contacto') or f.datos.get('maquina')
                if suya and destino is not None:
                    tipo, x = _destino(destino)
                    try:
                        salida.add((tipo, real(x).pk))
                    except ValidationError:
                        pass
        return salida

    def completa(self, existente, datos):
        """«Asignada a personas» y «Asignada a máquinas» solo añaden: a cada persona o máquina de las celdas que no
        tiene ahora la licencia (una vigente) se le asigna desde hoy, salvo si se la da una fila de la hoja «Asignaciones
        de licencias» de este mismo fichero (esa la crea con su periodo). Nunca quita ninguna. Devuelve las que crea."""
        ya = {('contacto', c) if c else ('maquina', m) for c, m in
              existente.asignaciones.vigentes().values_list('contacto_id', 'maquina_id')}
        de_la_hoja = self.de_la_hoja_de_asignaciones(existente)
        creadas, destinos = [], [*datos.get('asignada_a_personas', ()), *datos.get('asignada_a_maquinas', ())]
        for tipo, destino in map(_destino, destinos):
            destino = real(destino)
            if (tipo, destino.pk) in ya or (tipo, destino.pk) in de_la_hoja:
                continue
            asignacion = AsignacionLicencia(licencia=existente, **{tipo: destino})
            asignacion.full_clean()
            asignacion.save()
            ya.add((tipo, destino.pk))
            creadas.append(asignacion)
        return creadas


@dataclass(frozen=True)
class CertificadoDeLaHoja:
    """Lo que dice de sí misma una fila de la hoja de certificados (ReglaCertificado.prepara): para encontrarla desde
    el «Sustituye a» de otra fila, por su nombre y su caducidad, y saber si es uno que ya está (identifica)."""
    numero: int
    nombre: str             # como lo escribe la fila
    caducidad: object       # date, o None si falta o no se entiende
    num_serie: str          # normalizados (normaliza_hex)
    huella: str

    def identifica(self, certificado):
        """¿Es ese certificado (de la base)? Por la huella o por el nombre, la caducidad y el nº de serie, como sabe la
        importación si una fila ya está."""
        return bool(self.huella) and self.huella == certificado.huella or (
            (v.clave(self.nombre), self.caducidad, self.num_serie)
            == (v.clave(certificado.nombre_comun), certificado.caducidad, certificado.num_serie))

    @property
    def nombre_y_caducidad(self):
        return f'{self.nombre} (caduca {self.caducidad:%d/%m/%Y})'


@dataclass(frozen=True)
class AnteriorDeLaHoja:
    """«Sustituye a» que es otra fila nueva de esta misma hoja: se busca al crear, por su número de fila."""
    numero: int
    texto: str              # «intranet.example.org (caduca 01/03/2026)»

    def __str__(self):
        return self.texto


# «Sustituye a»: «CN», «CN (caduca dd/mm/aaaa)» (también «caduca el») o «CN (aaaa)», el año de su caducidad
SUSTITUYE_A = re.compile(r'(?P<nombre>.+?)\s*\(\s*(?:caduca\s+(?:el\s+)?)?(?P<cuando>[0-9]{1,2}/[0-9]{1,2}/[0-9]{4}|[0-9]{4})\s*\)',
                         re.IGNORECASE)


class ReglaCertificado(Regla):
    """Los certificados. Si ya está lo dice la huella SHA-256 o, sin ella (o si no es de ninguno), el nombre (CN, sin
    mayúsculas), la caducidad y el nº de serie (vacío, uno más), normalizados como en la base (detalle 13). El
    proveedor se crea si falta. «Sustituye a» es el que renueva, por su nombre y su caducidad, y puede ser otra fila de
    esta misma hoja; si la fila de ese falla, la renovación se crea sin él y el resultado lo dice."""
    modelo = Certificado

    def prepara(self, hoja):
        self.revisadas = {}         # número de fila -> Revisada (las ya revisadas)
        self.en_hoja = []
        for f in hoja.filas:
            try:
                caducidad = v.fecha(f.datos.get('caducidad'))
            except v.Invalido:
                caducidad = None
            self.en_hoja.append(CertificadoDeLaHoja(f.numero, v.texto(f.datos.get('nombre_comun')), caducidad,
                                                    normaliza_hex(v.texto(f.datos.get('num_serie'))),
                                                    normaliza_hex(v.texto(f.datos.get('huella')))))

    def anterior(self, l, esta):
        """El certificado que renueva la fila (Sustituye a): el que ya hay, la fila nueva de esta hoja que lo crea
        (AnteriorDeLaHoja) o None. Error si no hay ninguno o si encajan varios (con las opciones)."""
        texto = l('sustituye_a')
        if not texto:
            return None
        partes = SUSTITUYE_A.fullmatch(texto)
        nombre, cuando = (partes['nombre'], partes['cuando']) if partes else (texto, '')
        if len(cuando) == 4:
            encaja = lambda caducidad: caducidad is not None and caducidad.year == int(cuando)     # noqa: E731
        else:
            try:
                fecha = v.fecha(cuando)
            except v.Invalido as e:
                l.error('sustituye_a', str(e))
                return None
            encaja = lambda caducidad: fecha is None or caducidad == fecha      # noqa: E731
        en_la_base = [c for c in Certificado.objects.filter(nombre_comun__iexact=nombre.strip()).order_by('caducidad', 'pk')
                      if encaja(c.caducidad) and not esta.identifica(c)]
        # las filas de esta hoja que no son uno de esos (las que ya están y las que importa_global ya ha creado)
        en_la_hoja = [f for f in self.en_hoja if f.numero != esta.numero and v.clave(f.nombre) == v.clave(nombre)
                      and encaja(f.caducidad) and not any(f.identifica(c) for c in en_la_base)]
        if len(en_la_base) + len(en_la_hoja) == 1:
            return en_la_base[0] if en_la_base else AnteriorDeLaHoja(en_la_hoja[0].numero, texto)
        if en_la_base or en_la_hoja:
            opciones = dict.fromkeys([*(c.nombre_y_caducidad for c in en_la_base),
                                      *(f'{f.nombre_y_caducidad} (fila {f.numero})' for f in en_la_hoja)])
            l.error('sustituye_a', f'hay varios certificados «{texto}»: ' + ' o '.join(f'«{o}»' for o in opciones))
        elif v.clave(nombre) == v.clave(esta.nombre) and encaja(esta.caducidad):
            l.error('sustituye_a', 'un certificado no se sustituye a sí mismo')
        else:
            l.error('sustituye_a', f'no hay ningún certificado «{texto}» (ni en esta hoja)')
        return None

    def comprueba(self, l):
        self.revisadas[l.r.numero] = l.r
        nombre, caducidad = l('nombre_comun'), l('caducidad', v.fecha)
        l.r.texto = nombre + (f' · caduca el {caducidad:%d/%m/%Y}' if caducidad else '')
        # el nº de serie y la huella, como se guardan (también para saber si ya está); el origen, A mano
        num_serie, huella = normaliza_hex(l('num_serie')), normaliza_hex(l('huella'))
        esta = CertificadoDeLaHoja(l.r.numero, nombre, caducidad, num_serie, huella)
        responsable = self.contacto(l, 'responsable')
        maquinas = [m for m in (self.maquina(l, 'maquinas', n) for n in l('maquinas', v.nombres) or []) if m]
        aplicaciones = []
        for app in l('aplicaciones', v.nombres) or []:
            encontrada = self.aplicacion(app)
            if encontrada is None:
                l.error('aplicaciones', f'no hay ninguna aplicación que se llame «{app}»')
            else:
                aplicaciones.append(encontrada)
        proveedor = self.proveedor(l)
        anterior = self.anterior(l, esta)
        objeto = Certificado(
            nombre_comun=nombre, otros_nombres=l('otros_nombres', v.nombres) or [],
            tipo=l('tipo', v.opcion, TipoCertificado.choices, 'servidor'), emisor=l('emisor'), inicio=l('inicio', v.fecha),
            caducidad=caducidad, renovacion=l('renovacion', v.opcion, Renovacion.choices, 'manual'),
            num_serie=num_serie, huella=huella, donde_clave=l('donde_clave'),
            proveedor=proveedor if isinstance(proveedor, Proveedor) else None,
            contrato=l('contrato'), importe_anual=l('importe_anual', v.decimal),
            responsable=responsable if isinstance(responsable, Contacto) else None, documentacion=l('documentacion'),
            retirado=bool(l('retirado', v.si_no)), comentarios=l('comentarios'),
            sustituye_a=anterior if isinstance(anterior, Certificado) else None)
        etiquetas = self.etiquetas(l)
        self.extras(l, objeto)
        # lo que se crea aparte o se busca al crear (Pendiente, ProveedorNuevo, AnteriorDeLaHoja), también si la fila ya
        # está, y lo de varios por su campo
        l.r.datos = {'objeto': objeto, 'responsable': responsable, 'maquinas': maquinas, 'aplicaciones': aplicaciones,
                     'etiquetas': etiquetas, 'proveedor': proveedor, 'sustituye_a': anterior}
        if huella:
            self.unico(l, 'certificado-huella', huella, 'el certificado con la huella SHA-256')
        if nombre and caducidad:
            self.unico(l, 'certificado', f'{l.r.texto} · nº de serie {num_serie or "(sin él)"}',
                       'el certificado (nombre, caducidad y nº de serie)')
        existente = Certificado.objects.filter(huella=huella).first() if huella else None
        por = 'la misma huella SHA-256'
        if existente is None and nombre and caducidad:
            existente = Certificado.objects.filter(nombre_comun__iexact=nombre.strip(), caducidad=caducidad,
                                                   num_serie=num_serie).first()
            por = 'el mismo nombre, caducidad y nº de serie' if num_serie else 'el mismo nombre y caducidad, sin nº de serie'
        if self.existe(l, existente, por):
            return None
        if isinstance(anterior, Certificado) and not anterior.retirado and not self.a.grande:
            # lo que ya está se cambia: se avisa antes y pide su permiso (importa_global lo carga tal cual)
            l.aviso(f'Al importarlo, «{anterior.nombre_y_caducidad}» pasa a Retirado: lo sustituye.')
            self.permiso(l, 'certificados.change_certificado', f'retirar el certificado «{anterior}»')
        l.valida(objeto, excluir=['responsable'] if isinstance(responsable, Pendiente) else [])
        return None

    def cambios(self, l, existente, datos):
        """Como en todas, con «Sustituye a» escrito como lo lee la plantilla (con su caducidad: las renovaciones se
        llaman igual). Uno nuevo retira al guardar el certificado que renueva (Certificado.save): se avisa antes, como en
        lo nuevo (cambiarlo ya pide poder cambiar certificados)."""
        def escrito(c):
            return c.nombre_y_caducidad if isinstance(c, Certificado) else texto_de(c)
        salida = super().cambios(l, existente, datos)
        anterior = datos.get('sustituye_a')
        for n, c in enumerate(salida):
            if c.campo == 'sustituye_a':
                despues = escrito(anterior) + (' (se crea al importar)' if _sin_crear(anterior) else '')
                salida[n] = Cambio(c.campo, c.titulo, escrito(existente.sustituye_a), despues)
                if not getattr(anterior, 'retirado', False):
                    l.aviso(f'Al importarlo, «{escrito(anterior)}» pasa a Retirado: lo sustituye.')
        return salida

    def guarda_cambios(self, existente, datos):
        """Como en todas; un «Sustituye a» que es otra fila de esta hoja (AnteriorDeLaHoja) tiene que estar ya creado
        (una fila de más arriba): si no, la fila no se cambia y dice por qué."""
        anterior = datos['luego'].get('sustituye_a')
        if isinstance(anterior, AnteriorDeLaHoja):
            previo = self.de_la_hoja(anterior)
            if previo is None:
                raise ValidationError(f'Sustituye a: no se ha creado «{anterior.texto}» (fila {anterior.numero}): mira '
                                      'su fila; si va más abajo en la hoja, ponla antes que esta.')
            del datos['luego']['sustituye_a']
            datos['cambiado'].sustituye_a = previo
        return super().guarda_cambios(existente, datos)

    def repasa(self, filas):
        # la renovación de una fila de esta hoja que no se va a crear (tiene errores) se crea igual, sin «Sustituye a»,
        # y se avisa antes de importar
        estados = {f.numero: f.estado for f in filas}
        for f in filas:
            anterior = f.datos.get('sustituye_a')
            if f.estado == 'nueva' and isinstance(anterior, AnteriorDeLaHoja) and estados.get(anterior.numero) == 'error':
                f.avisos.append(f'Sustituye a: «{anterior.texto}» (fila {anterior.numero}) tiene errores; si no se '
                                'corrigen, este certificado se crea sin «Sustituye a».')

    def de_la_hoja(self, anterior):
        """El certificado que ha creado (o que ya era) la fila de esta hoja de un AnteriorDeLaHoja; None si aún no se ha
        creado o si ha fallado."""
        fila = self.revisadas.get(anterior.numero)
        creada = getattr(fila, 'creada', None)
        return creada if isinstance(creada, Certificado) else getattr(fila, 'existente', None)

    def pon_anterior(self, objeto, anterior):
        """Al acabar la hoja, el «Sustituye a» que es una fila de más abajo (ya creada) o una que ha fallado: entonces
        la renovación se queda sin él y el resultado lo dice."""
        previo = self.de_la_hoja(anterior)
        if previo is None:
            raise ValidationError(f'«{objeto}» se ha creado sin «Sustituye a»: no se ha creado «{anterior.texto}» '
                                  f'(fila {anterior.numero}), mira su fila.')
        objeto.sustituye_a = previo
        objeto.full_clean()
        objeto.save()

    def crea(self, d):
        objeto = d['objeto']
        objeto.responsable = real(d['responsable'])
        objeto.proveedor = crea_proveedor(d['proveedor'])
        anterior = d.get('sustituye_a')
        if isinstance(anterior, AnteriorDeLaHoja):
            # una fila de más arriba ya está creada; una de más abajo (o una que falla), al acabar la hoja
            objeto.sustituye_a = self.de_la_hoja(anterior)
            if objeto.sustituye_a is None:
                self.al_final.append(lambda: self.pon_anterior(objeto, anterior))
        objeto.full_clean()
        objeto.save()
        objeto.maquinas.set([real(m) for m in d['maquinas']])
        objeto.aplicaciones.set([real(a) for a in d['aplicaciones']])
        objeto.etiquetas.set(d['etiquetas'])
        return objeto


class ReglaIP(Regla):
    """Direcciones IP. Su hoja va después de todas las de máquinas (orden()): la máquina puede ser una que se crea en
    el mismo fichero y, si su fila le pone una IP principal, gana la que marca esta hoja (con aviso). En una que ya
    está, «Altas y cambios» cambia sus campos (Regla.cambios) y la columna Principal no cambia nada: es de la máquina
    (si dice otra cosa, se avisa). La Última respuesta (la pone al día el escáner) entra tal cual, en la hora de aquí:
    una «Candidata a liberar» llega con desde cuándo no responde, y el escáner no la cambia de estado por eso
    (solo pasa a candidata una Asignada que no responde: motor.Pasada._callada)."""
    modelo = DireccionIP
    ESTADOS = [e for e in EstadoIP.choices if e[0] != EstadoIP.CONFLICTO]

    def comprueba(self, l):
        ip = l('direccion', v.ip)
        l.r.texto = str(ip.ip) if ip else ''
        vrf, nombre_vrf = None, l('vrf')
        if nombre_vrf:
            vrf = VRF.objects.filter(nombre__iexact=nombre_vrf).first()
            if vrf is None:
                l.error('vrf', f'no existe el VRF «{nombre_vrf}»')
        estado = self.estado(l)
        maquina = self.maquina(l, 'maquina', l('maquina'))
        principal = l('principal', v.si_no)
        # la máquina puede ser una que se crea en esta misma importación: se pone al crear la IP
        objeto = DireccionIP(direccion=ip, vrf=vrf, estado=estado, maquina=maquina if isinstance(maquina, Maquina) else None,
                             nombre_dns=l('nombre_dns'), descripcion=l('descripcion'), reserva_nombre=l('reserva_nombre'),
                             reserva_mac=l('reserva_mac', v.mac) or None, comentarios=l('comentarios'),
                             ultima_respuesta=l('ultima_respuesta', ya_pasado))
        etiquetas = self.etiquetas(l)
        self.extras(l, objeto)
        l.r.datos = {'objeto': objeto, 'maquina': maquina, 'etiquetas': etiquetas, 'principal': principal}
        existente = None
        if ip is not None:
            self.unico(l, f'ip-{vrf.pk if vrf else 0}', str(ip.ip), 'la IP')
            # con un VRF que no existe no se busca en la tabla global: sería otra IP
            existente = (None if nombre_vrf and vrf is None
                         else DireccionIP.objects.filter(direccion__host_es=str(ip.ip), vrf=vrf).first())
        # la que ya está (por su dirección o por su ID): en «Altas y cambios», lo que cambian sus celdas
        # (Regla.cambios, con datos['objeto'])
        if self.existe(l, existente, 'la misma dirección'):
            if self.a.cambia:
                self.principal_de_la_que_ya_esta(l, l.r.existente, principal)
            return None
        if principal and maquina is None:
            l.error('principal', 'para ser la principal tiene que tener máquina')
        elif principal and isinstance(maquina, Maquina) and maquina.ip_principal_id:
            l.aviso(f'{maquina} ya tiene IP principal ({maquina.ip_principal}): no se cambia.')
            principal = l.r.datos['principal'] = False
        if principal and isinstance(maquina, Maquina):
            # ponerla de principal cambia una máquina que ya estaba, como hacerlo en su formulario
            self.permiso(l, 'maquinas.change_maquina', f'cambiar la IP principal de {maquina}')
        if principal and maquina is not None:
            l.r.datos['gana'] = self.gana_a_su_hoja(l, ip, maquina)
        l.valida(objeto, excluir=['maquina'])
        return None

    def principal_de_la_que_ya_esta(self, l, existente, principal):
        """«Altas y cambios»: en una IP que ya está, Principal no cambia nada (se cambia en la ficha de la máquina); si
        dice otra cosa que lo que hay, se avisa."""
        if l.vacia('principal') or 'principal' in l.con_error:
            return
        es = existente.maquina_id is not None and Maquina.objects.filter(pk=existente.maquina_id,
                                                                         ip_principal=existente).exists()
        if principal != es:
            l.aviso(f'Principal: el fichero dice «{"Sí" if principal else "No"}» y {"no " if not es else ""}es la IP '
                    'principal de su máquina; en una IP que ya está no se cambia (se cambia en la ficha de la máquina).')

    def estado(self, l):
        """«Conflicto de IP» lo pone y lo quita el escáner: escrito (una exportación lo trae) se ignora, como si la celda
        estuviera vacía (la IP nueva entra Asignada; la que ya está no cambia). En importa_global entra tal cual, también
        en conflicto (es lo que tenía la base de la que viene); como el Excel no trae lo del escáner, la pasa a Revisar
        la primera pasada buena de su segmento que no vea en ella ningún conflicto real (motor.Pasada._conflictos)."""
        if self.a.grande:
            return l('estado', v.opcion, EstadoIP.choices, EstadoIP.ASIGNADA)
        if v.clave(l.fila.datos.get('estado') or '') in (v.clave(EstadoIP.CONFLICTO.label), EstadoIP.CONFLICTO):
            l.aviso('«Conflicto de IP» lo pone y lo quita el escáner: se ignora.')
            l.ignora('estado')          # en «Altas y cambios», la que ya está se queda con el suyo
            return EstadoIP.ASIGNADA
        return l('estado', v.opcion, self.ESTADOS, EstadoIP.ASIGNADA)

    def gana_a_su_hoja(self, l, ip, maquina):
        """Principal = Sí en una fila nueva. Si otra fila de esta hoja ya la marca para la misma máquina, gana la
        primera (aviso). Si la máquina se crea en este fichero y su fila le pone otra IP, gana esta hoja (aviso). Devuelve si hay que quitarle a la máquina la principal que le ponga su hoja."""
        nombre = maquina.nombre
        k = ('principal', v.clave(nombre))
        if k in self.a.vistos:
            l.aviso(f'La IP principal de {nombre} ya la marca la {self.a.vistos[k]}: no se cambia.')
            l.r.datos['principal'] = False
            return False
        self.a.vistos[k] = f'fila {l.r.numero}'
        if not isinstance(maquina, Pendiente) or ip is None:
            return False
        suya = self.ip_de_su_hoja(maquina)
        if suya and suya != str(ip.ip):
            l.aviso(f'La IP principal de {nombre} pasa a ser {ip.ip} (la hoja de máquinas decía {suya}).')
            return True
        return False

    def ip_de_su_hoja(self, pendiente):
        """La IP que le pone la fila de su hoja a una máquina que se crea en este fichero (texto), o ''."""
        for h in self.a.hojas:
            if h.plantilla.modelo != 'maquinas.Maquina':
                continue
            for f in h.filas:
                if f.estado == 'nueva' and v.clave(f.datos['objeto'].nombre) == v.clave(pendiente.nombre):
                    ip = f.datos.get('ip')
                    if isinstance(ip, DireccionIP):
                        return str(ip.direccion.ip)
                    return str(ip.ip) if ip is not None else ''
        return ''

    def crea(self, d):
        objeto = d['objeto']
        objeto.maquina = real(d['maquina'])
        objeto.full_clean()
        objeto.save()
        objeto.etiquetas.set(d['etiquetas'])
        if d.get('principal') and objeto.maquina and (d.get('gana') or not objeto.maquina.ip_principal_id):
            objeto.maquina.ip_principal = objeto
            objeto.maquina.save(update_fields=['ip_principal', 'modificado'])
        return objeto


@dataclass(frozen=True)
class IPDelLibro:
    """La IP de un puerto que da de alta otra hoja de este mismo fichero (va antes): la de «Direcciones IP» o la
    columna IP de una hoja de máquinas. Se busca al crear."""
    direccion: str
    vrf: int = None

    def __str__(self):
        return self.direccion

    def real(self):
        ip = (DireccionIP.objects.filter(direccion__host_es=self.direccion, vrf_id=self.vrf)
              .select_related('maquina').first())
        if ip is None:
            raise ValidationError(f'No se ha creado la IP {self.direccion}, que venía en este mismo fichero: mira su '
                                  'fila.')
        return ip


class ReglaPuertoAbierto(Regla):
    """
    Puertos abiertos. Su hoja va después de las IPs y de las aplicaciones (orden()). La IP se busca por su
    dirección, sin mirar la máscara, en su VRF (columna VRF), entre todas las registradas. Lo nuevo entra siempre Nuevo,
    con Primera y Última vez visto = ahora y su aviso P de puerto nuevo. Lo que ya está, según el fichero:
    - sin la columna Estado es un resultado de escaneo: el puerto cuenta como visto otra vez (completa(): Última vez
      visto = ahora y, si estaba Cerrado, vuelve a Nuevo con su aviso P «abierto otra vez»), el servicio del fichero
      sustituye al que tenía (es un dato del escáner) y la descripción, la aplicación y los comentarios solo se ponen si
      no tenía (los escribe una persona);
    - con ella es una exportación de la lista: «Ya está» y no se toca (ni su estado, ni sus fechas, ni sus avisos); si
      trae otro servicio, descripción, aplicación o comentarios, se avisa de que eso se cambia en el propio puerto. Uno
      nuevo que viene Cerrado es un error (lo cierra el escáner).
    En importa_global, cada fila entra tal cual (con su estado, también Cerrado) y sin avisos: es lo que tenía la base
    de la que viene.
    """
    modelo = PuertoAbierto

    def prepara(self, hoja):
        # la exportación de la lista trae la columna Estado; un resultado de escaneo, no
        self.exportacion = any('estado' in f.datos for f in hoja.filas)
        self.ahora = timezone.now()
        self.ips = {}           # (dirección, VRF) -> la IP registrada o None: un escaneo trae muchos puertos de cada IP
        # las IPs que dan de alta las hojas de este mismo fichero (van antes): la de «Direcciones IP» y la columna IP
        # de las de máquinas (en la tabla global)
        self.ips_del_libro = {(str(ip.direccion.ip), ip.vrf_id) for ip in self.nuevas('red.DireccionIP')
                              if ip.direccion is not None}
        self.ips_del_libro |= {(str(f.datos['ip'].ip), None) for h in self.a.hojas if not self.a.grande
                               and h.plantilla.modelo == 'maquinas.Maquina' for f in h.filas
                               if f.estado == 'nueva' and f.datos.get('ip') is not None
                               and not isinstance(f.datos['ip'], DireccionIP)}

    def direccion(self, l, ip, vrf):
        """La IP del puerto: la registrada con esa dirección en ese VRF, IPDelLibro si la da de alta este mismo fichero
        o None (con su error)."""
        k = (str(ip.ip), vrf.pk if vrf else None)
        if k not in self.ips:
            self.ips[k] = DireccionIP.objects.filter(direccion__host_es=k[0], vrf=vrf).select_related('maquina').first()
        if self.ips[k] is not None:
            return self.ips[k]
        if k in self.ips_del_libro:
            return IPDelLibro(*k)
        l.error('ip', f'la IP {ip.ip} no está registrada{f" en el VRF «{vrf}»" if vrf else ""} (Direcciones IP)')
        return None

    def de_la_aplicacion(self, l):
        """La aplicación de la fila (o Pendiente, si la crea la hoja «Aplicaciones» de este mismo fichero)."""
        nombre = l('aplicacion')
        if not nombre:
            return None
        encontrada = self.del_catalogo(Aplicacion, nombre__iexact=nombre)
        if encontrada is not None:
            return encontrada
        p = self.a.pendientes['aplicacion'].get(v.clave(nombre))
        if p:
            return Pendiente('aplicacion', p['nombre'])
        l.error('aplicacion', f'no hay ninguna aplicación que se llame «{nombre}»')
        return None

    def comprueba(self, l):
        ip, puerto = l('ip', v.ip), l('puerto', v.entero, 1, 65535)
        protocolo = l('protocolo', v.opcion, Protocolo.choices, Protocolo.TCP)
        l.r.texto = ' '.join(x for x in (str(ip.ip) if ip else '', f'{puerto}/{protocolo}' if puerto else '') if x)
        vrf, nombre_vrf = None, l('vrf')
        if nombre_vrf:
            vrf = self.del_catalogo(VRF, nombre__iexact=nombre_vrf)
            if vrf is None:
                l.error('vrf', f'no existe el VRF «{nombre_vrf}»')
        # con un VRF que no existe no se busca en la tabla global: sería otra IP
        direccion = self.direccion(l, ip, vrf) if ip is not None and not (nombre_vrf and vrf is None) else None
        aplicacion = self.de_la_aplicacion(l)
        estado = l('estado', v.opcion, EstadoPuerto.choices, EstadoPuerto.NUEVO)
        objeto = PuertoAbierto(
            ip=direccion if isinstance(direccion, DireccionIP) else None, puerto=puerto, protocolo=protocolo,
            servicio=l('servicio'), estado=estado if self.a.grande else EstadoPuerto.NUEVO,
            descripcion=l('descripcion'), aplicacion=aplicacion if isinstance(aplicacion, Aplicacion) else None,
            comentarios=l('comentarios'), primera=self.ahora, ultima=self.ahora)
        self.extras(l, objeto)
        l.r.datos = {'objeto': objeto, 'ip': direccion, 'aplicacion': aplicacion}
        errores = len(l.r.errores)
        if ip is not None and puerto is not None:
            self.unico(l, f'puerto-{vrf.pk if vrf else 0}', f'{ip.ip} {puerto}/{protocolo}', 'el puerto')
        repetida = len(l.r.errores) > errores
        existente = (PuertoAbierto.objects.filter(ip=direccion, puerto=puerto, protocolo=protocolo)
                     .select_related('ip__maquina', 'aplicacion').first()
                     if isinstance(direccion, DireccionIP) and puerto is not None else None)
        if self.existe(l, existente, 'la misma IP, puerto y protocolo'):
            existente = l.r.existente           # por su ID, si lo trae
            if not (self.a.grande or repetida):
                if (existente.ip_id, existente.puerto, existente.protocolo) != (
                        getattr(direccion, 'pk', None), puerto, protocolo):
                    l.aviso(f'Por su ID es el puerto {existente.puerto}/{existente.protocolo} de {existente.ip}: la '
                            'IP, el puerto y el protocolo no se cambian.')
                (self.ya_estaba if self.exportacion else self.visto_otra_vez)(l, existente, objeto)
            return None
        if not self.a.grande and estado == EstadoPuerto.CERRADO:
            l.error('estado', 'un puerto que no está en el inventario no entra Cerrado (lo cierra el escáner cuando '
                              'deja de verlo)')
        elif not self.a.grande and estado == EstadoPuerto.CONFIRMADO:
            l.aviso('Entra Nuevo, con su aviso de puerto nuevo: se confirma en su ficha.')
        # lo que aún no existe (lo crea este mismo fichero) se comprueba al crear
        l.valida(objeto, excluir=[c for c, falta in (('ip', not isinstance(direccion, DireccionIP)),
                                                     ('aplicacion', isinstance(aplicacion, Pendiente))) if falta])
        return None

    def revisa_existente(self, l):
        """Un puerto que ya está, en los dos modos: «Ya está», con los avisos de lo que le hace un escaneo
        (visto_otra_vez(): lo pone completa() al importar, también en «Solo altas») o de lo que el fichero dice
        distinto (ya_estaba()). Nunca «Cambia» con lo del fichero (el servicio de un escaneo sustituye al que
        tenía y lo demás solo se pone si no tenía). En «Solo altas», sin los errores de lo que haría si fuera nuevo (lo
        de una columna con errores no se pone); en «Altas y cambios», con ellos (como cualquier fila que ya está) y la
        segunda fila del mismo puerto es un error."""
        r = l.r
        r.cambios = []
        if not self.a.cambia:
            r.estado, r.errores = 'existe', []
            return
        r.errores = [e for e in r.errores if e not in r.faltan]
        self.una_vez(l)
        r.estado = 'error' if r.errores else 'existe'

    def visto_otra_vez(self, l, existente, objeto):
        """Un resultado de escaneo con un puerto que ya está: lo que le pondrá completa() al importar, con su aviso (lo
        de una columna con errores no se pone). Poner al día un puerto que ya está pide cambiar puertos abiertos (dar
        de alta los nuevos, añadirlos: lo mira proceso._sin_permiso)."""
        usuario = self.a.usuario
        if usuario is not None and not usuario.has_perm('red.change_puertoabierto'):
            l.aviso('Visto otra vez, pero no tienes permiso para cambiar puertos abiertos: no se toca.')
            return
        cambios = {'ultima': self.ahora}
        l.aviso('Visto otra vez: su «Última vez visto» pasa a ser ahora.')
        if existente.estado == EstadoPuerto.CERRADO:
            cambios['estado'] = EstadoPuerto.NUEVO
            l.aviso('Estaba Cerrado: vuelve a Nuevo, con su aviso de puerto abierto otra vez.')
        if objeto.servicio and 'servicio' not in l.con_error and objeto.servicio != existente.servicio:
            cambios['servicio'] = objeto.servicio
            l.aviso(f'Servicio: «{existente.servicio}» → «{objeto.servicio}».' if existente.servicio
                    else f'Servicio: no tenía; se pone «{objeto.servicio}».')
        aplicacion = l.r.datos['aplicacion']
        for campo, nuevo, tiene in (('descripcion', objeto.descripcion, existente.descripcion.strip()),
                                    ('aplicacion', aplicacion, existente.aplicacion),
                                    ('comentarios', objeto.comentarios, existente.comentarios.strip())):
            if not nuevo or campo in l.con_error:
                continue
            if not tiene:
                cambios[campo] = nuevo
                l.aviso(f'{l.titulo(campo)}: se pone lo del fichero (no tenía).')
            elif _distinto(nuevo, tiene):
                l.aviso(f'{l.titulo(campo)}: ya tiene otro valor y lo del fichero no lo sustituye (se cambia en la '
                        'ficha del puerto).')
        l.r.datos['completa'] = cambios

    def ya_estaba(self, l, existente, objeto):
        """Una exportación de la lista con un puerto que ya está: no se toca; si dice otra cosa de lo que se escribe en
        el puerto, se avisa."""
        distintos = [l.titulo(campo) for campo, nuevo, tiene in (
            ('servicio', objeto.servicio, existente.servicio),
            ('descripcion', objeto.descripcion, existente.descripcion),
            ('aplicacion', l.r.datos['aplicacion'], existente.aplicacion),
            ('comentarios', objeto.comentarios, existente.comentarios)) if nuevo and _distinto(nuevo, tiene)]
        if distintos:
            l.aviso(f'{", ".join(distintos)}: el fichero dice otra cosa que el puerto; al importar no se cambia (se '
                    'cambia en la ficha del puerto).')

    def completa(self, existente, datos):
        """Al importar, lo que pone un escaneo en un puerto que ya está (visto_otra_vez()); si vuelve a abrirse, su
        aviso P."""
        cambios = datos.get('completa')
        if not cambios:
            return
        from escaner.puertos import avisa
        reabierto = existente.estado == EstadoPuerto.CERRADO and cambios.get('estado') == EstadoPuerto.NUEVO
        for campo, valor in cambios.items():
            setattr(existente, campo, real(valor) if campo == 'aplicacion' else valor)
        existente.full_clean()
        existente.save()
        if reabierto:
            avisa(existente, 'abierto otra vez')

    def crea(self, d):
        from escaner.puertos import avisa
        objeto = d['objeto']
        objeto.ip = d['ip'].real() if isinstance(d['ip'], IPDelLibro) else d['ip']
        objeto.aplicacion = real(d['aplicacion'])
        objeto.full_clean()
        objeto.save()
        if not self.a.grande:           # importa_global: lo que tenía la base de la que viene, sin avisos
            avisa(objeto, 'nuevo')
        return objeto


def _distinto(nuevo, tiene):
    """¿Dice otra cosa? Los textos, sin los espacios de los lados; lo que apunta a otra tabla, por su fila (lo que se
    crea en este mismo fichero, siempre)."""
    if isinstance(nuevo, str) or isinstance(tiene, str):
        return str(nuevo or '').strip() != str(tiene or '').strip()
    return isinstance(nuevo, Pendiente) or getattr(nuevo, 'pk', None) != getattr(tiene, 'pk', None)


# lo que ponen el descubrimiento y la revisión de un equipo descubierto: solo lo lee importa_global
DEL_DESCUBRIMIENTO = ('fuente', 'visto_por', 'primera_vez', 'ultima_vez', 'estado', 'motivo', 'maquina', 'revisado_por',
                      'revisado')


def ya_pasado(valor):
    """fecha_y_hora() de lo que ya ha pasado (la última respuesta de una IP): en el futuro, un error."""
    momento = fecha_y_hora(valor)
    if momento is not None and momento > timezone.now():
        raise v.Invalido(f'{timezone.localtime(momento):%d/%m/%Y %H:%M} está en el futuro')
    return momento


def fecha_y_hora(valor):
    """Una fecha con su hora, o None: el texto como lo exporta la lista (dd/mm/aaaa hh:mm, en la hora de aquí,
    con o sin los segundos), solo el día (a las 00:00), una celda de fecha de Excel o un texto con su desfase o Z
    (con_desfase(): ISO 8601 o como sale al exportar la hora que se repite al cambiar la hora). Lee como dia_y_hora()
    (la Fecha de la tabla de MACs), sin inventar la hora que falta; la hora de aquí, con de_aqui()."""
    if v.vacio(valor):
        return None
    if isinstance(valor, datetime) and timezone.is_aware(valor):
        return valor
    momento = con_desfase(valor)
    if momento is not None:
        return momento
    try:
        dia, hora = dia_y_hora(valor)
    except v.Invalido:
        raise v.Invalido(f'«{v.texto(valor)}» no es una fecha con su hora (dd/mm/aaaa hh:mm, o con su desfase: '
                         '2026-09-15T10:30:00+02:00)') from None
    return de_aqui(dia, hora or time(0))


def de_aqui(dia, hora):
    """El momento de un día y una hora en la hora de aquí. La hora que se salta al pasar al horario de verano (con
    Europe/Madrid, las 02:30 del último domingo de marzo) no existe: un error, en vez de moverla. De la que se repite al
    volver (dos veces las 02:30), la primera; la exportación escribe las dos con su desfase (exportar.con_hora), y así
    no hay duda."""
    zona = timezone.get_current_timezone()
    momento = datetime.combine(dia, hora, tzinfo=zona)
    if momento.astimezone(UTC).astimezone(zona).replace(tzinfo=None) != momento.replace(tzinfo=None):
        raise v.Invalido(f'{momento:%d/%m/%Y %H:%M} no existe en la hora de aquí: es la hora que se salta al pasar al '
                         'horario de verano')
    return momento


# un texto con su desfase o Z (o z) detrás de la hora: «2026-09-15T10:30:00+02:00», «… 08:30Z», «25/10/2026 02:30
# +01:00»; con él valen las mismas formas que sin él (CON_DESFASE, detrás de CON_HORA)
_DESFASE = re.compile(r'[0-9]:[0-9][0-9](:[0-9][0-9](\.[0-9]+)?)?\s*(Z|[+-][0-9][0-9]:?[0-9][0-9])$', re.IGNORECASE)


def con_desfase(valor):
    """El momento (con su zona) de un texto que lleva su desfase o Z: ISO 8601 (2026-09-15T10:30:00+02:00,
    2026-09-15T08:30:00Z o z; también el str() de Python, con espacio y fracción de segundo), como lo exporta la lista
    en la hora que se repite al cambiar la hora (25/10/2026 02:30 +01:00) o cualquier otra forma de CON_HORA con su
    desfase detrás (15-09-2026 10:30 +02:00, 15/09/26 10:30 +02:00). Es un momento sin dudas: no se pasa por la hora
    de aquí. None si el texto no lleva desfase o no se puede leer (lo dice dia_y_hora())."""
    if not isinstance(valor, str):
        return None
    texto = ' '.join(valor.split())
    if not _DESFASE.search(texto):
        return None
    texto = re.sub(r'\s+(?=(Z|[+-][0-9][0-9]:?[0-9][0-9])$)', '', texto, flags=re.IGNORECASE)
    if texto.endswith('z'):             # la z de ISO 8601 y RFC 3339 también va en minúscula
        texto = texto[:-1] + 'Z'
    for formato in CON_DESFASE:
        try:
            return datetime.strptime(texto, formato)
        except ValueError:
            continue
    try:
        momento = datetime.fromisoformat(texto)
    except ValueError:
        return None
    return momento if momento.tzinfo is not None else None


class ReglaResultadoEscaneo(Regla):
    """
    Resultado de escaneo: lo que da una herramienta de escaneo de la red, una fila por equipo. Cada fila
    entra en la cola de equipos descubiertos como si la hubiera visto el descubrimiento (descubrimiento.apuntar.apunta,
    con la fuente «Resultado de escaneo»); lo que va a hacer se ve antes, sin guardar nada (mira()):
    - Nueva: entra en la cola (y su IP, si no estaba registrada, en «Revisar»). También la que no entra porque su MAC
      ya es de una máquina, pero trae una IP sin registrar: esa IP se da de alta como lo hace el escáner (Asignada
      a esa máquina; en «Revisar» si está excluida del descubrimiento).
    - Ya está, con su fila: ya está en la cola (por su MAC o, sin MAC, por su IP). Al importar se pone al día como
      visto ahora (completa(), que proceso._crea llama porque la fila lo pide con datos['completa'], también en «Solo
      altas», donde la fila conserva sus avisos): la última vez visto, la fuente, la IP y lo detectado; uno revisado
      cuya máquina ya no lo tiene vuelve a pendiente. Ponerlo al día pide cambiar los equipos descubiertos; sin
      ese permiso, se avisa y no se toca. Nunca «Cambia» celda a celda (cambios()), tampoco en «Altas y cambios». La
      fila con el ID de esta instalación (lo exportado de la lista o del Excel de todo el inventario, que vuelve) ya
      está y no se pone al día: no es un equipo que se ha vuelto a ver, y fusionar lo de aquí no cambia nada.
    - Ya está, sin fila: lo que no se apunta, con un aviso que dice por qué: una MAC (o, sin MAC, una IP) que ya es de
      una máquina, o que no identifica al equipo: una MAC aleatoria sin IP, o una IP de un rango DHCP, la de red
      o la de difusión de su segmento sin una MAC que cuente (aviso y no error, que un escaneo de una red con
      DHCP da muchas).
    - Error: sin IP ni MAC, una IP o una MAC mal escritas, una VRF que no existe o el mismo equipo dos veces.
    Con una VRF, la IP se busca en ella; vacía, en la tabla global. Sus filas nuevas piden cambiar los equipos
    descubiertos, no añadirlos (permiso_alta: «Uso diario» importa resultados de escaneo, pero no los añade a
    mano). Lo que ponen el descubrimiento y la revisión (la fuente, quién lo vio, cuándo, el estado, el motivo, la
    máquina, quién lo revisó y cuándo: DEL_DESCUBRIMIENTO) sale al exportar y aquí no se lee.
    En importa_global (el Excel de todo el inventario, exporta_global) cada fila entra tal cual estaba, con todo eso y
    sin pasar por apunta() (_como_estaba): la cola y de dónde salió cada máquina no se pierden al pasar a otra
    instalación.
    """
    modelo = EquipoDescubierto
    permiso_alta = 'descubrimiento.change_equipodescubierto'

    def __init__(self, analisis, plantilla):
        super().__init__(analisis, plantilla)
        self.ahora = timezone.now()         # cuándo se ve cada equipo del fichero: al importarlo

    def prepara(self, hoja):
        # lo que crean las hojas de antes de este mismo fichero (las de máquinas y Direcciones IP): al importar, ya
        # estará en el inventario (importa_global ya lo ha creado)
        self.macs_del_libro, self.ips_del_libro = {}, {}
        for h in [] if self.a.grande else self.a.hojas:
            for f in h.filas:
                d = f.datos
                if f.estado != 'nueva' or d.get('objeto') is None:
                    continue
                if h.plantilla.modelo == 'maquinas.Maquina':
                    for mac in d.get('macs') or ():         # la hoja «Máquinas» trae varias
                        self.macs_del_libro[mac] = d['objeto'].nombre
                    if d.get('ip') is not None:
                        ip = d['ip'].direccion if isinstance(d['ip'], DireccionIP) else d['ip']
                        self.ips_del_libro[getattr(d.get('vrf_ip'), 'pk', None), str(ip.ip)] = d['objeto'].nombre
                elif h.plantilla.modelo == 'red.DireccionIP' and d['objeto'].direccion is not None:
                    o, maquina = d['objeto'], d.get('maquina')
                    self.ips_del_libro[o.vrf_id, str(o.direccion.ip)] = (
                        maquina.nombre if isinstance(maquina, Pendiente) else str(maquina or ''))

    def comprueba(self, l):
        ip, mac = l('ip', v.ip), l('mac', v.mac)
        vrf, nombre_vrf = None, l('vrf')
        if nombre_vrf:
            vrf = self.del_catalogo(VRF, nombre__iexact=nombre_vrf)
            if vrf is None:
                l.error('vrf', f'no existe el VRF «{nombre_vrf}»')
        detectado = {campo: ' '.join((l(campo) or '').split()) for campo in DETECTADOS}
        l.r.texto = ' · '.join(x for x in (str(ip.ip) if ip else '', (mac or '').upper(), detectado['nombre']) if x)
        largo_de = {campo: EquipoDescubierto._meta.get_field(campo).max_length for campo in DETECTADOS}
        objeto = EquipoDescubierto(fuente=FuenteDescubierto.RESULTADO, primera_vez=self.ahora, ultima_vez=self.ahora,
                                   comentarios=l('comentarios'),
                                   **{campo: valor[:largo_de[campo]] for campo, valor in detectado.items()})
        # la IP como la escribe la fila y la MAC tal cual (aunque no cuente: la IP que se da de alta la apunta)
        l.r.datos = {'objeto': objeto, 'direccion': str(ip) if ip else None, 'vrf': vrf, 'mac_vista': mac}
        if {'ip', 'mac', 'vrf'} & l.con_error:
            return None
        if ip is None and not mac:
            l.error(None, 'Sin IP ni MAC: cada fila lleva al menos una de las dos.')
            return None
        if self.a.grande:
            return self._como_estaba(l, ip, mac, vrf, objeto)
        if any(not v.vacio(l.fila.datos.get(campo)) for campo in DEL_DESCUBRIMIENTO):
            l.aviso('La fuente, quién lo vio, cuándo y la revisión no se leen aquí: los ponen el descubrimiento y los '
                    'botones de su ficha.')
        plan = mira(ip=str(ip) if ip else None, mac=mac, vrf=vrf)
        objeto.mac, objeto.ip = plan.mac, plan.registrada
        for aviso in plan.avisos:
            l.aviso(aviso)
        donde_vrf = vrf.pk if vrf else None
        if plan.solo_la_ip:
            # su MAC ya es de una máquina: no entra en la cola, pero su IP no estaba registrada y se da de alta como lo
            # hace el escáner (Asignada a esa máquina), salvo si la registra una hoja de antes del mismo fichero
            usuario = self.a.usuario
            if (donde_vrf, str(plan.direccion)) in self.ips_del_libro:
                l.r.estado = 'existe'
            elif usuario is not None and not usuario.has_perm('red.add_direccionip'):
                l.aviso(f'La IP {plan.direccion} no está registrada y no tienes permiso para dar de alta IPs: no se '
                        'registra.')
                l.r.estado = 'existe'
            else:
                l.aviso(f'La IP {plan.direccion} no está registrada: se dará de alta {plan.alta_de_la_ip}'
                        + (f' (puede ser otra IP de «{plan.dueno}»).' if plan.enlace is None else '.'))
            return None
        if not plan.se_apunta:
            # no se apunta y no es un error: no se toca nada
            l.r.estado = 'existe'
            return None
        if not self.a.grande:           # importa_global: la repetida encuentra la otra ya creada
            if plan.mac:
                self.unico(l, 'descubierto-mac', plan.mac.upper(), 'la MAC')
            else:
                self.unico(l, f'descubierto-ip-{donde_vrf or 0}', str(plan.direccion), 'la IP')
        if plan.nuevo:
            # lo que crea una hoja de antes de este mismo fichero ya estará en el inventario al importar
            dueno = (self.macs_del_libro.get(plan.mac) if plan.mac
                     else self.ips_del_libro.get((donde_vrf, str(plan.direccion))))
            if dueno:
                que = f'La MAC {plan.mac.upper()}' if plan.mac else f'La IP {plan.direccion}'
                l.aviso(f'{que} es de «{dueno}», que se da de alta en este mismo fichero: ya estará en el '
                        'inventario.')
                l.r.estado = 'existe'
                return None
        if plan.segmento is not None and (donde_vrf, str(plan.direccion)) not in self.ips_del_libro:
            usuario = self.a.usuario
            if usuario is None or usuario.has_perm('red.add_direccionip'):
                l.aviso(f'La IP {plan.direccion} no está registrada: se dará de alta {plan.alta_de_la_ip}.')
            elif plan.equipo is not None:
                # ya está en la cola (por su MAC): se pone al día sin su IP
                l.r.datos['direccion'] = None
                l.aviso(f'La IP {plan.direccion} no está registrada y no tienes permiso para dar de alta IPs: se pone '
                        'al día sin ella.')
            else:
                self.permiso(l, 'red.add_direccionip', f'dar de alta la IP {plan.direccion} en Revisar')
        if plan.equipo is not None:
            e = plan.equipo
            self.existe(l, e, 'la misma MAC' if plan.mac and e.mac == plan.mac else 'la misma IP')
            usuario = self.a.usuario
            if l.r.existente != e:
                return None         # por su ID es otro (lo avisa existe()): apunta() pondría al día este, no se toca
            if l.por_id is not None:
                # con el ID de esta instalación es lo exportado de su lista (o del Excel de todo el inventario) que
                # vuelve, no un equipo que se ha vuelto a ver: se queda como está (fusionar lo de aquí no cambia nada)
                return None
            l.r.datos['en_la_cola'] = True
            if usuario is not None and not usuario.has_perm(self.permiso_alta):
                l.aviso('Ya está en la cola, pero no tienes permiso para cambiar equipos descubiertos: no se pone al '
                        'día.')
            else:
                l.aviso(f'Ya está en la cola ({e.get_estado_display().lower()}): al importar se pone al día como visto '
                        'ahora (la última vez visto, la IP y lo detectado).')
                if e.estado in CON_MAQUINA and e.ya_no_lo_tiene():
                    cual = e.revisado_con()
                    l.aviso(f'Vuelve a pendiente: {f"«{cual[0]}»" if cual else "su máquina"} ya no lo tiene.')
                l.r.datos['completa'] = True
            return None
        if self.existe(l, None, None):
            return None             # solo por su ID (lo que dice la fila no lo encuentra en la cola): no se pone al día
        self.extras(l, objeto)
        return None

    def revisa_existente(self, l):
        """Como en las demás; en «Solo altas», la que ya está en la cola (por su MAC o su IP) con sus avisos: lo que
        pone al día completa() al volver a verlo (vuelve a pendiente, su IP se da de alta...) o por qué no."""
        avisos = list(l.r.avisos) if l.r.datos.get('en_la_cola') else []
        super().revisa_existente(l)
        if not self.a.cambia:
            l.r.avisos = avisos

    def cambios(self, l, existente, datos):
        """«Altas y cambios»: lo que ya está en la cola no se compara celda a celda (lo detectado se corrige con
        Editar, y la revisión solo con los botones de su ficha); lo pone al día completa(), como el
        descubrimiento al volver a verlo."""
        return []

    def completa(self, existente, datos):
        """Uno que ya está en la cola se ha vuelto a ver: se pone al día como lo hace el descubrimiento (apunta). Lo
        llama proceso._crea en sus filas «Ya está» que lo piden (datos['completa']), también en «Solo altas»."""
        if isinstance(existente, EquipoDescubierto) and datos.get('objeto') is not None:
            self._apunta(datos)

    def _como_estaba(self, l, ip, mac, vrf, objeto):
        """importa_global: la fila tal cual estaba en la instalación de la que sale el Excel (exporta_global), con lo
        que pusieron el descubrimiento y la revisión, y sin las reglas de apunta() (ya pasó por ellas al entrar en la
        cola; las de ahora no la dejarían entrar asociada a su máquina). Su IP ya está registrada: va en la hoja
        Direcciones IP, que se importa antes. Quien lo revisó, por su cuenta; si no la hay en esta instalación (las
        cuentas no pasan), queda en sus comentarios."""
        objeto.mac = mac or None
        if ip is not None:
            objeto.ip = DireccionIP.objects.filter(direccion__host_es=str(ip.ip), vrf=vrf).first()
            if objeto.ip is None:
                l.error('ip', f'la IP {ip.ip} no está registrada (va en la hoja Direcciones IP)')
        objeto.fuente = l('fuente', v.opcion, FuenteDescubierto.choices, FuenteDescubierto.RESULTADO)
        objeto.estado = l('estado', v.opcion, EstadoDescubierto.choices, EstadoDescubierto.PENDIENTE)
        objeto.primera_vez = l('primera_vez', fecha_y_hora) or self.ahora
        objeto.ultima_vez = l('ultima_vez', fecha_y_hora) or self.ahora
        objeto.revisado, objeto.motivo = l('revisado', fecha_y_hora), l('motivo')
        for campo in ('visto_por', 'maquina'):
            maquina = self.maquina(l, campo, l(campo))
            setattr(objeto, campo, maquina if isinstance(maquina, Maquina) else None)
        quien = l('revisado_por')
        objeto.revisado_por = get_user_model().objects.filter(username=quien).first() if quien else None
        if quien and objeto.revisado_por is None:
            nota = f'Lo revisó «{quien}», una cuenta que no hay en esta instalación (importación).'
            objeto.comentarios = f'{objeto.comentarios.rstrip()}\n\n{nota}' if objeto.comentarios.strip() else nota
            l.aviso(f'Revisado por: no hay ninguna cuenta «{quien}» en esta instalación: queda en sus comentarios.')
        if l.r.errores:
            return None
        if objeto.mac:
            existente = EquipoDescubierto.objects.filter(mac=objeto.mac).first()
        else:
            existente = EquipoDescubierto.objects.filter(ip=objeto.ip, mac__isnull=True).first()
        if existente is not None:       # importa_global: la que ha creado otra fila de este fichero (Repetida)
            self.existe(l, existente, 'la misma MAC' if objeto.mac else 'la misma IP')
            return None
        self.extras(l, objeto)
        l.r.datos['como_estaba'] = True
        return None

    def _apunta(self, d):
        o = d['objeto']
        apunte = apunta(fuente=FuenteDescubierto.RESULTADO, ip=d['direccion'], mac=d['mac_vista'], vrf=d['vrf'],
                        ahora=self.ahora, **{campo: getattr(o, campo) for campo in DETECTADOS})
        if apunte.equipo is None and apunte.ip is not None:
            # su MAC ya es de una máquina: no entra en la cola, solo se da de alta su IP (Asignada a esa
            # máquina o, si está excluida del descubrimiento, en Revisar)
            return apunte.ip
        if apunte.equipo is None:
            raise ValidationError(apunte.texto or 'No se ha apuntado.')
        # lo que la fila pone además en uno nuevo: sus comentarios y sus campos personalizados (en uno que ya estaba
        # en la cola, solo estos, que se añaden)
        cambia = ['campos_extra'] if o.campos_extra else []
        if o.campos_extra:
            apunte.equipo.campos_extra = {**(apunte.equipo.campos_extra or {}), **o.campos_extra}
        if apunte.nuevo and o.comentarios:
            apunte.equipo.comentarios = o.comentarios
            cambia.append('comentarios')
        if cambia:
            apunte.equipo.save(update_fields=[*cambia, 'modificado'])
        return apunte.equipo

    def crea(self, d):
        if d.get('como_estaba'):            # importa_global
            objeto = d['objeto']
            objeto.full_clean()
            objeto.save()
            return objeto
        return self._apunta(d)


def clave_software(nombre, version):
    """Cómo se apunta un software que se crea en este mismo fichero (nombre y versión, sin mayúsculas ni tildes)."""
    return v.clave(f'{nombre} | {version}')


@dataclass(frozen=True)
class SoftwareNuevo:
    """Software que no está en el catálogo: se crea al importar (o lo crea la hoja «Software» del mismo fichero)."""
    nombre: str
    version: str
    de_la_hoja: bool = False

    def __str__(self):
        return f'{self.nombre} {self.version}'.strip()


def software_real(valor):
    """El software de verdad: el del catálogo o, si es nuevo, el que ya creó otra fila o uno que se crea ahora."""
    if not isinstance(valor, SoftwareNuevo):
        return valor
    s = Software.objects.filter(nombre__iexact=valor.nombre, version__iexact=valor.version).first()
    if s is not None:
        return s
    if valor.de_la_hoja:
        raise ValidationError(f'No se ha creado el software «{valor}», que venía en este mismo fichero: mira su fila.')
    s = Software(nombre=valor.nombre, version=valor.version)
    s.full_clean()
    s.save()
    return s


@dataclass(frozen=True)
class LicenciaNueva:
    """Licencia que crea la hoja «Licencias» de este mismo fichero: al crear se busca por su producto y su contrato,
    como los escribe su fila (el contrato vacío es un valor más)."""
    producto: str
    contrato: str = ''

    def __str__(self):
        return f'{self.producto} · {self.contrato}' if self.contrato else self.producto


def licencia_real(valor):
    """La licencia de verdad: la del inventario o la que ya ha creado su fila de la hoja «Licencias»."""
    if not isinstance(valor, LicenciaNueva):
        return real(valor)
    licencia = Licencia.objects.filter(producto__iexact=valor.producto, contrato__iexact=valor.contrato).first()
    if licencia is None:
        raise ValidationError(f'No se ha creado la licencia «{valor}», que venía en este mismo Excel: mira su fila.')
    return licencia


class ConLicencias:
    """Para las reglas que nombran una licencia por su producto y su contrato (el catálogo del software, las
    asignaciones): la del inventario o la que crea la hoja «Licencias» de este mismo fichero (licencias_de())."""

    @cached_property
    def licencias_nuevas(self):
        """Las licencias que crea la hoja «Licencias» de este mismo fichero (va antes), por su producto."""
        salida = {}
        for licencia in self.nuevas('licencias.Licencia'):
            salida.setdefault(v.clave(licencia.producto), []).append(licencia)
        return salida

    def licencias_de(self, producto, contrato=None):
        """Las licencias de ese producto (y de ese contrato, si no es None), sin mayúsculas: las del inventario y las
        que crea la hoja «Licencias» de este mismo fichero (LicenciaNueva). [(contrato, licencia)]"""
        filtro = {'producto__iexact': producto} if contrato is None else {'producto__iexact': producto,
                                                                          'contrato__iexact': contrato}
        salida = [(x.contrato, x) for x in self.del_catalogo(Licencia, 20, **filtro)]
        salida += [(x.contrato, LicenciaNueva(x.producto, x.contrato))
                   for x in self.licencias_nuevas.get(v.clave(producto), [])
                   if contrato is None or v.clave(x.contrato) == v.clave(contrato)]
        return salida

    def elige_licencia(self, l, campo, producto, contrato, texto, opciones):
        """La licencia de ese producto (y de ese contrato, si no es None). Con el producto solo y varias, la que no
        tiene contrato, con aviso; si ninguna está sin contrato, error con las que hay (opciones(producto, contratos)
        dice cómo escribirlas). None si no hay ninguna o hay varias (con su error)."""
        encontradas = self.licencias_de(producto, contrato)
        if len(encontradas) == 1:
            return encontradas[0][1]
        if not encontradas:
            l.error(campo, f'no existe la licencia «{texto}» (Licencias)')
            return None
        sin_contrato = [x for c, x in encontradas if not c]
        if contrato is None and len(sin_contrato) == 1:
            l.aviso(f'Hay más licencias «{producto}»: se usa la que no tiene contrato.')
            return sin_contrato[0]
        if contrato is not None or sin_contrato:
            l.error(campo, f'hay varias licencias «{texto}»' + ('' if contrato is not None else ' sin contrato'))
            return None
        contratos = sorted({c for c, _ in encontradas}, key=v.clave)
        l.error(campo, f'hay varias licencias «{texto}»: {opciones(producto, contratos)}')
        return None


class ReglaSoftware(ConLicencias, Regla):
    modelo = Software
    # la columna que solo se exporta (Software.SOLO_EXPORTACION) y que importa_global sí lee (_automatico)
    ALTA_AUTOMATICA = 'Alta automática'

    def prepara(self, hoja):
        alta = v.clave(self.ALTA_AUTOMATICA)
        self.columna_automatico = next((i for i, c in enumerate(hoja.cabeceras)
                                        if v.clave(str(c or '').replace('*', '')) == alta), None)

    def _automatico(self, l):
        """¿Lo dio de alta la lectura SNMP? En la web, No: la columna «Alta automática» solo se exporta y lo
        importado es como lo escrito a mano. En importa_global (y al sobrescribir), lo que dice esa columna, para que
        siga siendo lo que dio de alta la lectura y se quite del catálogo cuando ya no esté en ninguna máquina
        (vacía, No; lo que no es Sí ni No, No con aviso). Solo en el que se crea: el que ya está no lo cambia."""
        i = getattr(self, 'columna_automatico', None)
        if not self.a.grande or i is None:
            return False
        valores = l.fila.valores
        try:
            return v.si_no(valores[i] if i < len(valores) else None)
        except v.Invalido as e:
            l.aviso(f'{self.ALTA_AUTOMATICA}: {e}; se guarda No.')
            return False

    def licencia(self, l, campo='licencia'):
        """La licencia que lo cubre, escrita «Producto» o «Producto · contrato» (como la exporta, y como sale en
        su lista desplegable): la del inventario o, si la crea la hoja «Licencias» de este mismo fichero, LicenciaNueva.
        Con el producto solo y varias licencias de ese producto, la que no tiene contrato, con aviso; si ninguna está sin
        contrato, error con las que hay."""
        texto = l(campo)
        if not texto:
            return None
        producto, contrato = texto, None
        if not self.licencias_de(producto) and '·' in texto:
            producto, _, contrato = (x.strip() for x in texto.rpartition('·'))
            if not producto:
                l.error(campo, f'no existe la licencia «{texto}» (Licencias)')
                return None

        def opciones(producto, contratos):
            escritas = [f'«{producto} · {c}»' for c in contratos]
            return f'escribe {", ".join(escritas[:-1])} o {escritas[-1]}'
        return self.elige_licencia(l, campo, producto, contrato, texto, opciones)

    def comprueba(self, l):
        nombre, version = l('nombre'), l('version')
        l.r.texto = f'{nombre} {version}'.strip()
        fabricante, licencia = self.fabricante(l), self.licencia(l)
        objeto = Software(nombre=nombre, version=version,
                          fabricante=fabricante if isinstance(fabricante, Fabricante) else None,
                          fin_soporte=l('fin_soporte', v.fecha), licencia=licencia if isinstance(licencia, Licencia) else None,
                          comentarios=l('comentarios'))
        etiquetas = self.etiquetas(l)
        self.extras(l, objeto)
        # lo que se crea aparte o se busca al crear (Nuevo, LicenciaNueva), también si la fila ya está; el software
        # instalado de la hoja siguiente lo busca entre las filas nuevas de esta (Regla.nuevas)
        l.r.datos = {'objeto': objeto, 'fabricante': fabricante, 'licencia': licencia, 'etiquetas': etiquetas}
        self.unico(l, 'software', f'{nombre} | {version}', 'el software (nombre y versión)')
        existente = (Software.objects.filter(nombre__iexact=nombre, version__iexact=version).first()
                     if nombre else None)
        if self.existe(l, existente, 'el mismo nombre y versión'):
            return None
        objeto.automatico = self._automatico(l)
        l.valida(objeto, excluir=['licencia'] if isinstance(licencia, LicenciaNueva) else [])
        return None

    def crea(self, d):
        objeto = d['objeto']
        objeto.fabricante = crea_nuevo(d['fabricante']) if d['fabricante'] else None
        objeto.licencia = licencia_real(d['licencia'])
        objeto.full_clean()
        objeto.save()
        objeto.etiquetas.set(d['etiquetas'])
        return objeto


class ReglaSoftwareInstalado(Regla):
    """El software de cada máquina (lo que dan los scripts): un software que no está en el catálogo se crea, con
    aviso. Lo importado queda con origen «Importación»; en importa_global, con el de su columna Origen y la última vez
    que se vio, de la suya (_origen, _ultima_vez)."""
    modelo = SoftwareInstalado
    # las columnas que solo se exportan (SoftwareInstalado.SOLO_EXPORTACION) y que importa_global sí lee
    ORIGEN = 'Origen'
    ULTIMA_VEZ = 'Última vez visto'

    def prepara(self, hoja):
        # el software que crea la hoja «Software» de este mismo fichero (va antes), por su nombre y versión
        self.de_la_hoja = {clave_software(s.nombre, s.version): s for s in self.nuevas('aplicaciones.Software')}
        cabeceras = [v.clave(str(c or '').replace('*', '')) for c in hoja.cabeceras]
        self.columna_origen, self.columna_ultima_vez = (cabeceras.index(v.clave(t)) if v.clave(t) in cabeceras else None
                                                        for t in (self.ORIGEN, self.ULTIMA_VEZ))

    def _de_su_columna(self, l, i):
        """Lo que trae la fila en una de las columnas que solo se exportan, tal cual; None si la hoja no la trae."""
        valores = l.fila.valores
        return valores[i] if i is not None and i < len(valores) else None

    def _origen(self, l):
        """Cómo llegó a la máquina: en la web, Importación (la columna Origen solo se exporta); en importa_global (y al
        sobrescribir), lo que dice esa columna, tal cual: lo que apuntó la lectura SNMP lo sigue siendo, y se quita
        cuando deja de verse (vacía, Importación; lo que no es ninguno, Importación con aviso)."""
        if not self.a.grande or getattr(self, 'columna_origen', None) is None:
            return OrigenSoftware.IMPORTACION
        try:
            return v.opcion(self._de_su_columna(l, self.columna_origen), OrigenSoftware.choices,
                            OrigenSoftware.IMPORTACION)
        except v.Invalido as e:
            l.aviso(f'{self.ORIGEN}: {e}; se guarda Importación.')
            return OrigenSoftware.IMPORTACION

    def _ultima_vez(self, l):
        """La última vez que lo vio la lectura SNMP: en la web, vacía (la columna solo se exporta); en importa_global,
        la de su columna como la exporta (dd/mm/aaaa hh:mm en la hora de aquí, o con su desfase), y con solo el día,
        a las 12:00. Lo que no es una fecha con su hora, vacía con aviso (entonces cuenta desde que se crea la fila)."""
        if not self.a.grande or getattr(self, 'columna_ultima_vez', None) is None:
            return None
        bruto = self._de_su_columna(l, self.columna_ultima_vez)
        if v.vacio(bruto):
            return None
        try:
            momento = con_desfase(bruto)
            if momento is None:
                dia, hora = dia_y_hora(bruto)
                momento = de_aqui(dia, hora or time(12))
        except v.Invalido as e:
            l.aviso(f'{self.ULTIMA_VEZ}: {e}; se guarda vacía.')
            return None
        return momento

    def software(self, l, nombre, version):
        """El del catálogo, o SoftwareNuevo si hay que crearlo; None si falta o no cabe."""
        if not nombre or not (largo(l, 'software', nombre, Software) & largo(l, 'version', version, Software, 'version')):
            return None
        s = self.del_catalogo(Software, nombre__iexact=nombre, version__iexact=version)
        if s is not None:
            return s
        creado = self.de_la_hoja.get(clave_software(nombre, version))
        if creado is not None:
            # lo crea la hoja «Software»: al crear se busca como lo escribe su fila (no como esta, que puede llevar
            # otras tildes o mayúsculas)
            return SoftwareNuevo(creado.nombre, creado.version, de_la_hoja=True)
        nuevo = SoftwareNuevo(nombre, version)
        l.aviso(f'Se creará el software «{nuevo}» en el catálogo.')
        self.permiso(l, 'aplicaciones.add_software', f'crear el software «{nuevo}»')
        return nuevo

    def comprueba(self, l):
        nombre_maquina, nombre, version = l('maquina'), l('software'), l('version')
        software = self.software(l, nombre, version)
        l.r.texto = f'{f"{nombre} {version}".strip()} en {nombre_maquina}'
        maquina = self.maquina(l, 'maquina', nombre_maquina)
        objeto = SoftwareInstalado(maquina=maquina if isinstance(maquina, Maquina) else None,
                                   software=software if isinstance(software, Software) else None,
                                   origen=OrigenSoftware.IMPORTACION, desde=l('desde', v.fecha) or timezone.localdate(),
                                   comentarios=l('comentarios'))
        self.extras(l, objeto)
        # lo que se busca o se crea al crear (Pendiente, SoftwareNuevo), también si la fila ya está
        l.r.datos = {'objeto': objeto, 'maquina': maquina, 'software': software}
        self.unico(l, 'software-instalado', f'{nombre_maquina} | {nombre} | {version}', 'el software de la máquina')
        existente = (SoftwareInstalado.objects.filter(maquina=maquina, software=software).first()
                     if isinstance(maquina, Maquina) and isinstance(software, Software) else None)
        if self.existe(l, existente, 'la misma máquina y software'):
            return None
        objeto.origen, objeto.ultima_vez = self._origen(l), self._ultima_vez(l)
        l.valida(objeto, excluir=[campo for campo, valor in (('maquina', maquina), ('software', software))
                                  if not isinstance(valor, (Maquina, Software))])
        return None

    def crea(self, d):
        objeto = d['objeto']
        objeto.maquina = real(d['maquina'])
        objeto.software = software_real(d['software'])
        objeto.full_clean()
        objeto.save()
        return objeto


class ReglaDespliegue(Regla):
    """Dónde está desplegada cada aplicación. La aplicación, la máquina, el entorno y la función (sin mayúsculas)
    dicen si ya está. «Sobre» es un software del catálogo escrito como se ve en la web («Tomcat 9.0.85»)."""
    modelo = Despliegue

    def prepara(self, hoja):
        # el catálogo del software y el que crea la hoja «Software» de este mismo fichero (va antes), como se ven en
        # la web: una vez por hoja
        self.catalogo, self.software_de_la_hoja = {}, {}
        for s in Software.objects.all():
            self.catalogo.setdefault(v.clave(str(s)), []).append(s)
        for s in self.nuevas('aplicaciones.Software'):
            self.software_de_la_hoja.setdefault(v.clave(str(s)), []).append(s)

    def sobre(self, l):
        """El software de «Sobre»: el del catálogo o, si lo crea la hoja «Software», SoftwareNuevo; None si está vacía.
        No se crea si falta: con el nombre y la versión juntos no se sabe dónde acaba uno y empieza la otra."""
        texto = l('sobre')
        if not texto:
            return None
        encontrados = self.catalogo.get(v.clave(texto), [])
        nuevos = self.software_de_la_hoja.get(v.clave(texto), [])
        if len(encontrados) + len(nuevos) == 1:
            if encontrados:
                return encontrados[0]
            return SoftwareNuevo(nuevos[0].nombre, nuevos[0].version, de_la_hoja=True)
        l.error('sobre', f'hay varios software que se escriben «{texto}»' if encontrados or nuevos
                else f'no está en el catálogo el software «{texto}» (Aplicaciones → Software)')
        return None

    def comprueba(self, l):
        nombre_app, nombre_maquina = l('aplicacion'), l('maquina')
        aplicacion = self.aplicacion(nombre_app) if nombre_app else None
        if nombre_app and aplicacion is None:
            l.error('aplicacion', f'no hay ninguna aplicación que se llame «{nombre_app}»')
        maquina = self.maquina(l, 'maquina', nombre_maquina)
        entorno, funcion = l('entorno', v.opcion, Entorno.choices, Entorno.PRODUCCION), l('funcion')
        sobre = self.sobre(l)
        # importa_global: el puerto que ya estaba fuera de 1-65535 (antes no se comprobaba) entra igual
        puerto = l('puerto', v.entero) if self.a.grande else l('puerto', v.entero, 1, 65535)
        objeto = Despliegue(aplicacion=aplicacion if isinstance(aplicacion, Aplicacion) else None,
                            maquina=maquina if isinstance(maquina, Maquina) else None, entorno=entorno,
                            funcion=funcion, sobre=sobre if isinstance(sobre, Software) else None,
                            puerto=puerto, notas=l('notas'), comentarios=l('comentarios'))
        l.r.texto = ' · '.join(x for x in (f'{nombre_app} en {nombre_maquina}', funcion,
                                           Entorno(entorno).label if entorno and entorno != Entorno.PRODUCCION else '')
                               if x)
        self.extras(l, objeto)
        # lo que se busca al crear (Pendiente, SoftwareNuevo)
        l.r.datos = {'objeto': objeto, 'aplicacion': aplicacion, 'maquina': maquina, 'sobre': sobre}
        self.unico(l, 'despliegue', ' | '.join((nombre_app, nombre_maquina, entorno or '', funcion)),
                   'el despliegue (aplicación, máquina, entorno y función)')
        existente = (Despliegue.objects.filter(aplicacion=aplicacion, maquina=maquina, entorno=entorno,
                                               funcion__iexact=funcion).first()
                     if isinstance(aplicacion, Aplicacion) and isinstance(maquina, Maquina) and entorno else None)
        if self.existe(l, existente, 'la misma aplicación, máquina, entorno y función'):
            return None
        l.valida(objeto, excluir=[campo for campo, valor, modelo in (('aplicacion', aplicacion, Aplicacion),
                                                                     ('maquina', maquina, Maquina),
                                                                     ('sobre', sobre, Software))
                                  if valor is not None and not isinstance(valor, modelo)])
        return None

    def crea(self, d):
        objeto = d['objeto']
        objeto.aplicacion = real(d['aplicacion'])
        objeto.maquina = real(d['maquina'])
        objeto.sobre = software_real(d['sobre'])
        objeto.full_clean()
        objeto.save()
        return objeto


class ReglaAsignacionLicencia(ConLicencias, Regla):
    """A quién o a qué está asignada cada licencia y desde cuándo hasta cuándo. La licencia, por su producto y su
    contrato (con el contrato vacío, por el producto solo). Una persona o una máquina, una sola. Ya está: si
    hay una de esa licencia y esa persona o máquina con el mismo Desde (así caben varios periodos de la misma, y la de
    ahora y otra que empieza más adelante son dos); y una vigente que ya ha empezado, también si esa persona o máquina
    tiene ahora esa licencia aunque empezara otro día. En el fichero, dos filas se repiten si tienen la misma
    licencia, persona o máquina y Desde (vacía, hoy). Avisa si pasa los puestos."""
    modelo = AsignacionLicencia

    def prepara(self, hoja):
        # los puestos que ya usa cada licencia (sus vigentes) al empezar la hoja, y los que van sumando sus filas
        self.usados = dict(AsignacionLicencia.objects.vigentes().order_by().values('licencia')
                           .annotate(n=Count('pk')).values_list('licencia', 'n'))
        self.anadidas = Counter()

    def puestos(self, licencia):
        """(clave para contar sus filas, puestos comprados, los que usa ya en el inventario)."""
        if isinstance(licencia, Licencia):
            return ('licencia', licencia.pk), licencia.puestos, self.usados.get(licencia.pk, 0)
        nueva = next((x for x in self.licencias_nuevas.get(v.clave(licencia.producto), [])
                      if v.clave(x.contrato) == v.clave(licencia.contrato)), None)
        return ('nueva', v.clave(licencia.producto), v.clave(licencia.contrato)), getattr(nueva, 'puestos', None), 0

    def comprueba(self, l):
        producto, contrato = l('licencia'), l('licencia_contrato')
        texto = f'{producto} · {contrato}' if contrato else producto
        columna_contrato = l.titulo('licencia_contrato')

        def opciones(producto, contratos):
            escritos = [f'«{c}»' for c in contratos]
            return f'escribe en «{columna_contrato}» {", ".join(escritos[:-1])} o {escritos[-1]}'
        licencia = self.elige_licencia(l, 'licencia', producto, contrato or None, texto, opciones) if producto else None
        persona, nombre_maquina = l('contacto'), l('maquina')
        contacto = self.contacto(l, 'contacto')
        maquina = self.maquina(l, 'maquina', nombre_maquina)
        if persona and nombre_maquina:
            l.error('maquina', 'una persona o una máquina, no las dos')
        elif not persona and not nombre_maquina:
            l.error('contacto', 'falta (una persona o una máquina)')
        desde, hasta = l('desde', v.fecha) or timezone.localdate(), l('hasta', v.fecha)
        objeto = AsignacionLicencia(licencia=licencia if isinstance(licencia, Licencia) else None,
                                    contacto=contacto if isinstance(contacto, Contacto) else None,
                                    maquina=maquina if isinstance(maquina, Maquina) else None, desde=desde,
                                    hasta=hasta, notas=l('notas'), comentarios=l('comentarios'))
        self.extras(l, objeto)
        vigente = es_vigente(desde, hasta)
        l.r.texto = f'{texto} → {persona or nombre_maquina}' + ('' if vigente else f' ({objeto.periodo()})')
        # lo que se busca al crear (LicenciaNueva, Pendiente), también si la fila ya está
        l.r.datos = {'objeto': objeto, 'licencia': licencia, 'contacto': contacto, 'maquina': maquina}
        campo, destino = ('contacto', contacto) if persona else ('maquina', maquina)
        # la persona, como la escribe la exportación: la misma en dos filas aunque una la nombre por su login y otra
        # por su código
        quien = referencias.texto_persona(contacto) if isinstance(contacto, Contacto) else persona or nombre_maquina
        self.unico(l, 'asignacion-licencia', ' | '.join((texto, campo, quien, str(desde))),
                   'la asignación (licencia, persona o máquina y Desde)')
        existente = None
        if isinstance(licencia, Licencia) and isinstance(destino, (Contacto, Maquina)) and not (persona and nombre_maquina):
            suyas = AsignacionLicencia.objects.filter(licencia=licencia, **{campo: destino})
            existente = suyas.filter(desde=desde).first()
            if existente is None and vigente and desde <= timezone.localdate():
                existente = suyas.vigentes().order_by('desde').first()
        quien = 'persona' if campo == 'contacto' else 'máquina'
        if self.existe(l, existente, f'esa {quien} ya la tiene' if existente is not None and existente.vigente
                       else f'la misma licencia, {quien} y Desde'):
            return None
        l.valida(objeto, excluir=[c for c, x, modelo in (('licencia', licencia, Licencia), ('contacto', contacto, Contacto),
                                                         ('maquina', maquina, Maquina))
                                  if x is not None and not isinstance(x, modelo)])
        if vigente and licencia is not None and not l.r.errores:
            clave, puestos, usados = self.puestos(licencia)
            self.anadidas[clave] += 1
            total = usados + self.anadidas[clave]
            if puestos is not None and total > puestos:
                l.aviso(f'«{texto}» tiene {puestos} puesto{"s" if puestos != 1 else ""} y quedará asignada a {total}: '
                        'saldrá en rojo.')
        return None

    def crea(self, d):
        objeto = d['objeto']
        objeto.licencia = licencia_real(d['licencia'])
        objeto.contacto = real(d['contacto'])
        objeto.maquina = real(d['maquina'])
        objeto.full_clean()
        objeto.save()
        return objeto


# ------------------------------------------------------------------------------------------------ conexiones
# Puertos, Tabla de MACs de switch y Enlaces: lo de los equipos que no tienen SNMP. Cada puerto se
# nombra dentro de su equipo («Gi1/0/12» de sw-planta1) y puede ser uno que crea la hoja «Puertos» del mismo fichero
# (va antes: orden.CAPAS). Lo nuevo queda con origen «Plantilla»; cuándo se vio un puerto, una MAC vista (salvo su
# Fecha) o un enlace, y de dónde llegaron, solo se exportan (SOLO_EXPORTACION de sus modelos). En «Altas y cambios», lo
# que ya está cambia como en las demás (Regla.cambios), y lo que lo hace distinto va en cada regla: un puerto con
# enlace o MACs vistas no se pasa a otra máquina, la Fecha de una MAC vista solo la pone al día completa()
# y un enlace con A y B al revés se lee al revés (no cambia de lado).

@dataclass(frozen=True)
class PuertoNuevo:
    """Un puerto de red que crea la hoja «Puertos» de este mismo fichero: se busca al crear, en el equipo de la fila,
    por el nombre con el que lo crea su fila. Un puerto solo es único dentro de su equipo, así que no es un Pendiente
    (PENDIENTES busca por un solo campo): lleva su equipo (la máquina, o el Pendiente de la que crea otra hoja), y así
    crea_luego() lo encuentra también al guardar una fila que cambia («Altas y cambios»)."""
    puerto: str
    equipo: object = None

    def __str__(self):
        return self.puerto


def puerto_real(valor, equipo=None):
    """El puerto de verdad: el del inventario o el que ya ha creado la hoja «Puertos» (salvo que su fila haya fallado).
    Sin equipo, el que lleva el PuertoNuevo."""
    if not isinstance(valor, PuertoNuevo):
        return valor
    if equipo is None:
        equipo = real(valor.equipo)
    puerto = PuertoRed.objects.filter(maquina=equipo, puerto__iexact=valor.puerto).first() if equipo else None
    if puerto is None:
        raise ValidationError(f'No se ha creado el puerto «{valor.puerto}» de «{equipo}», que venía en este mismo '
                              'fichero: mira su fila.')
    return puerto


def vlans(bruto):
    """Las VLANs de un troncal, sueltas o en rangos («1-3,10»), como en el formulario."""
    try:
        return lee_rangos(v.texto(bruto))
    except ValidationError as e:
        raise v.Invalido(' '.join(e.messages)) from None


# una fecha con hora escrita como texto (sin hora, valores.fecha; con su desfase, con_desfase)
CON_HORA = ('%d/%m/%Y %H:%M', '%d/%m/%Y %H:%M:%S', '%d-%m-%Y %H:%M', '%d-%m-%Y %H:%M:%S', '%d.%m.%Y %H:%M',
            '%d/%m/%y %H:%M', '%Y-%m-%d %H:%M', '%Y-%m-%d %H:%M:%S', '%Y-%m-%d %H:%M:%S.%f', '%Y-%m-%dT%H:%M',
            '%Y-%m-%dT%H:%M:%S', '%Y-%m-%dT%H:%M:%S.%f')
# las mismas con su desfase o Z detrás (con_desfase)
CON_DESFASE = tuple(f'{formato}%z' for formato in CON_HORA)


def dia_y_hora(valor):
    """(día, hora) de una celda; la hora es None si solo trae el día. Una fecha de Excel a las 00:00 es solo el día
    (así llega la que se escribe sin hora en una celda de fecha); escrita como texto, «… 00:00» es esa hora."""
    if isinstance(valor, datetime):
        if valor.microsecond:               # Excel guarda la hora en fracciones de día: 09:29:59.999 son las 09:30
            valor = (valor + timedelta(microseconds=500000)).replace(microsecond=0)
        return valor.date(), (valor.time() if valor.time() != time(0) else None)
    if isinstance(valor, date):
        return valor, None
    if isinstance(valor, (int, float)) and not isinstance(valor, bool) and 20000 < valor < 80000:
        return dia_y_hora(from_excel(valor))
    texto = ' '.join(str(valor).split())
    for formato in CON_HORA:
        try:
            momento = datetime.strptime(texto, formato)
        except ValueError:
            continue
        return momento.date(), momento.time()
    try:
        return v.fecha(texto), None
    except v.Invalido:
        raise v.Invalido(f'«{texto}» no es una fecha (dd/mm/aaaa, con la hora si se sabe: dd/mm/aaaa hh:mm)') from None


class ReglaConPuertos(Regla):
    """Lo común de las que nombran equipos y sus puertos (la tabla de MACs y los enlaces). Las máquinas y los puertos
    se buscan una vez por hoja: una tabla de MACs repite su switch y sus puertos en muchas filas."""

    def __init__(self, analisis, plantilla):
        super().__init__(analisis, plantilla)
        self._maquinas = {}

    def busca_maquina(self, nombre, fisica=False):
        clave = (v.clave(nombre or ''), fisica)
        if clave not in self._maquinas:
            self._maquinas[clave] = super().busca_maquina(nombre, fisica)
        return self._maquinas[clave]

    def puerto(self, l, campo, equipo, nombre_equipo):
        """El puerto de la fila, por su nombre entre los de su equipo (también «equipo · puerto», como sale en la web):
        el del inventario, PuertoNuevo si lo crea la hoja «Puertos» de este mismo fichero, o None (vacío, o error)."""
        texto = l(campo)
        if not texto or equipo is None:
            return None             # sin equipo ya hay un error en su columna
        delante, separador, detras = texto.rpartition(' · ')
        if separador and v.clave(delante) == v.clave(nombre_equipo):
            texto = detras.strip()
        if isinstance(equipo, Maquina):
            puerto = self.del_catalogo(PuertoRed, maquina=equipo, puerto__iexact=texto)
            if puerto is not None:
                return puerto
        nuevo = self.a.pendientes['puerto'].get(v.clave(f'{nombre_equipo} · {texto}'))
        if nuevo:
            return PuertoNuevo(nuevo['tipo'][1], equipo)
        l.error(campo, f'«{nombre_equipo}» no tiene el puerto «{texto}» (Conexiones → Puertos de red, o la hoja '
                       '«Puertos» del mismo fichero)')
        return None


class ReglaPuertoRed(Regla):
    """Los puertos de los equipos que no tienen SNMP. Ya está si su máquina ya tiene ese puerto, sin mirar mayúsculas.
    «Es enlace (a mano)» es la marca a mano: lo calculado ni se importa ni se exporta. En «Altas y cambios», un
    puerto con enlace o con MACs vistas no se pasa a otra máquina (como en su formulario)."""
    modelo = PuertoRed

    def comprueba(self, l):
        nombre_maquina, nombre = l('maquina'), l('puerto')
        l.r.texto = ' · '.join(x for x in (nombre_maquina, nombre) if x)
        maquina = self.maquina(l, 'maquina', nombre_maquina)
        objeto = PuertoRed(
            maquina=maquina if isinstance(maquina, Maquina) else None, puerto=nombre, descripcion=l('descripcion'),
            estado=l('estado', v.opcion, EstadoPuertoRed.choices, ''), velocidad=l('velocidad', v.entero),
            es_enlace_manual=bool(l('es_enlace_manual', v.si_no)), modo=l('modo', v.opcion, ModoPuerto.choices, ''),
            vlan_acceso=l('vlan_acceso', v.entero), vlans_permitidas=l('vlans_permitidas', vlans) or [],
            comentarios=l('comentarios'))
        self.extras(l, objeto)
        l.r.datos = {'objeto': objeto, 'maquina': maquina}
        if not self.a.grande:           # importa_global: la repetida encuentra la otra ya creada
            self.unico(l, 'puerto-red', f'{nombre_maquina} · {nombre}' if nombre_maquina and nombre else '', 'el puerto')
        existente = (PuertoRed.objects.filter(maquina=maquina, puerto__iexact=nombre).first()
                     if isinstance(maquina, Maquina) and nombre else None)
        if self.existe(l, existente, 'la misma máquina y puerto'):
            return None
        l.valida(objeto, excluir=['maquina'] if isinstance(maquina, Pendiente) else [])
        # la tabla de MACs y los enlaces de las hojas de después lo encuentran por su equipo y su nombre
        return 'puerto', f'{nombre_maquina} · {nombre}', (nombre_maquina, nombre)

    def cambios(self, l, existente, datos):
        """Como en las demás; la máquina de un puerto con enlace o con MACs vistas no cambia: es un error."""
        salida = super().cambios(l, existente, datos)
        if any(c.campo == 'maquina' for c in salida) and (tiene := existente.lo_que_no_se_mueve()):
            l.error('maquina', f'no se puede pasar a otra máquina: tiene {tiene} de «{existente.maquina}» (da de alta '
                               'el puerto en la otra máquina)')
            return []
        return salida

    def crea(self, d):
        objeto = d['objeto']
        objeto.maquina = real(d['maquina'])
        objeto.full_clean()
        objeto.save()
        return objeto


class ReglaMacVista(ReglaConPuertos):
    """La tabla de MACs de un switch sin SNMP: la Fecha es la última vez que se vio. Ya está si ese switch ya
    tiene esa MAC vista en ese puerto y esa VLAN (también sin puerto o sin VLAN): entonces se pone al día cuándo se vio
    (completa(), en los dos modos: la fila lo pide con datos['completa'] y lo dice un aviso). La Fecha no cambia celda
    a celda en «Altas y cambios»: la última vez nunca va hacia atrás y la primera, nunca hacia delante (al_dia()).
    Llegan con origen «Plantilla», salvo en importa_global las que su columna Origen (que solo se exporta) dice «Tabla
    ARP»: lo visto en la tabla ARP de un router sigue siendo menos preciso que la tabla de MACs de un switch (_origen)."""
    modelo = MacVista
    # la columna que solo se exporta (MacVista.SOLO_EXPORTACION) y que importa_global sí lee (_origen)
    ORIGEN = 'Origen'

    def __init__(self, analisis, plantilla):
        super().__init__(analisis, plantilla)
        self.ahora = timezone.now()     # el momento de la importación
        self.columna_origen = None

    def prepara(self, hoja):
        origen = v.clave(self.ORIGEN)
        self.columna_origen = next((i for i, c in enumerate(hoja.cabeceras)
                                    if v.clave(str(c or '').replace('*', '')) == origen), None)

    def _origen(self, l):
        """De dónde llegó: «Plantilla» o, en importa_global (y al sobrescribir), «Tabla ARP» si lo dice su columna
        Origen. Así una MAC vista en la tabla ARP de un router o un cortafuegos sigue siéndolo tras exportar e importar
        el Excel entero: «Conectada a» prefiere la de un switch, no cuenta como que el equipo responda, la siguiente
        lectura la pone al día y la limpieza de los 365 días la borra si ya no se ve. Las demás (SNMP, a mano)
        vuelven «Plantilla», como siempre."""
        i = self.columna_origen
        if not self.a.grande or i is None:
            return OrigenMacVista.PLANTILLA
        valores = l.fila.valores
        try:
            escrito = v.opcion(valores[i] if i < len(valores) else None, OrigenMacVista.choices)
        except v.Invalido:
            return OrigenMacVista.PLANTILLA
        return OrigenMacVista.ARP if escrito == OrigenMacVista.ARP else OrigenMacVista.PLANTILLA

    def cuando(self, bruto):
        """Vacía, ahora; con solo el día, a las 12:00, salvo si es hoy, que es ahora (así nunca queda en el futuro y
        no altera lo que el switch ve «a la vez»); con la hora, esa (la de aquí). En el futuro es un error, salvo
        en importa_global (lo que ya estaba entra igual)."""
        if v.vacio(bruto):
            return self.ahora
        momento = con_desfase(bruto)
        if momento is None:
            dia, hora = dia_y_hora(bruto)
            if hora is None and dia == timezone.localdate(self.ahora):
                return self.ahora
            momento = de_aqui(dia, hora or time(12))
        if momento > self.ahora and not self.a.grande:
            raise v.Invalido(f'{timezone.localtime(momento):%d/%m/%Y %H:%M} está en el futuro')
        return momento

    def comprueba(self, l):
        nombre_switch, mac = l('switch'), l('mac', v.mac)
        switch = self.maquina(l, 'switch', nombre_switch)
        puerto = self.puerto(l, 'puerto', switch, nombre_switch)
        vlan, cuando = l('vlan', v.entero), l('ultima_vez', self.cuando) or self.ahora     # (con error, no se crea)
        # en lo que ya está, la Fecha la pone al día completa() (al_dia()), no Regla.cambios
        l.ignora('ultima_vez')
        nombre_puerto = (puerto.puerto if isinstance(puerto, PuertoRed) else str(puerto)) if puerto else ''
        l.r.texto = f'{mac.upper()} en {nombre_switch}' if mac else nombre_switch
        if nombre_puerto:
            l.r.texto += f' · {nombre_puerto}'
        objeto = MacVista(switch=switch if isinstance(switch, Maquina) else None,
                          puerto=puerto if isinstance(puerto, PuertoRed) else None, mac=mac, vlan=vlan,
                          primera_vez=cuando, ultima_vez=cuando, origen=self._origen(l),
                          comentarios=l('comentarios'))
        self.extras(l, objeto)
        l.r.datos = {'objeto': objeto, 'switch': switch, 'puerto': puerto}
        if not self.a.grande:
            self.unico(l, 'mac-vista', f'{nombre_switch} · {nombre_puerto} · {mac} · {vlan}' if nombre_switch and mac
                       else '', 'la MAC vista (switch, puerto, MAC y VLAN)')
        # con un puerto que no se encuentra no se sabe cuál es (sin él sería otra), y con una fecha que no vale no se
        # puede poner al día
        se_sabe = isinstance(switch, Maquina) and mac and not {'puerto', 'vlan', 'ultima_vez'} & l.con_error
        existente = None
        if se_sabe and not isinstance(puerto, PuertoNuevo):
            existente = MacVista.objects.filter(switch=switch, puerto=puerto, mac=mac, vlan=vlan).first()
        if self.existe(l, existente, 'el mismo switch, puerto, MAC y VLAN'):
            if 'ultima_vez' not in l.con_error:
                self.vista_otra_vez(l, l.r.existente, cuando)
            return None
        l.valida(objeto, excluir=[campo for campo, valor in (('switch', switch), ('puerto', puerto))
                                  if isinstance(valor, (Pendiente, PuertoNuevo))])
        return None

    def vista_otra_vez(self, l, existente, cuando):
        """La que ya estaba se ha vuelto a ver en ese momento: lo que le pondrá completa() al importar (datos['completa'],
        que proceso._crea mira también en las filas que ya están), con su aviso. Poner al día una que ya está pide
        cambiar MACs vistas."""
        if not self.al_dia(existente, cuando):
            return
        usuario = self.a.usuario
        if usuario is not None and not usuario.has_perm('conexiones.change_macvista'):
            l.aviso('Ya estaba vista, pero no tienes permiso para cambiar MACs vistas: no se pone al día cuándo se vio.')
            return
        l.r.datos.update(completa=True, cuando=cuando)
        l.aviso(f'Ya estaba vista: se pone al día cuándo se vio ({timezone.localtime(cuando):%d/%m/%Y %H:%M}).')

    def revisa_existente(self, l):
        """Como en las demás; en «Solo altas», con el aviso de lo que pone al día completa() (volver a pegar la
        tabla de MACs de un switch la pone al día, como el SNMP)."""
        avisos = [a for a in l.r.avisos if a.startswith('Ya estaba vista')]
        super().revisa_existente(l)
        if not self.a.cambia:
            l.r.avisos = avisos

    @staticmethod
    def al_dia(existente, cuando):
        """Lo que cambia en la que ya estaba si se ha vuelto a ver en ese momento: {campo: valor}. La última vez, la más
        reciente; la primera, la más antigua (al minuto: volver a importar lo exportado, que va sin segundos, no la
        cambia)."""
        cambia = {}
        if cuando > existente.ultima_vez:
            cambia['ultima_vez'] = cuando
        if cuando < existente.primera_vez.replace(second=0, microsecond=0):
            cambia['primera_vez'] = cuando
        return cambia

    def completa(self, existente, datos):
        """La que ya estaba se ha vuelto a ver: se pone al día cuándo (al_dia()). También después de guardar lo que
        cambia de ella en «Altas y cambios» (el motor la llama con lo guardado)."""
        cambia = self.al_dia(existente, datos['cuando']) if datos.get('cuando') is not None else {}
        for campo, valor in cambia.items():
            setattr(existente, campo, valor)
        if cambia:
            existente.save(update_fields=[*cambia, 'modificado'])

    def crea(self, d):
        objeto = d['objeto']
        objeto.switch = real(d['switch'])
        objeto.puerto = puerto_real(d['puerto'], objeto.switch)
        objeto.full_clean()
        objeto.save()
        return objeto


class ReglaEnlace(ReglaConPuertos):
    """Los cables que no anuncia LLDP/CDP (un cortafuegos sin LLDP, el router del operador). Ya está si hay uno entre
    esos dos equipos con esos puertos, sin mirar el orden A/B (también sin puertos). En «Altas y cambios», la fila de
    uno que ya está con A y B al revés se lee al revés (al_reves()): así se compara cada extremo con el suyo."""
    modelo = Enlace

    def comprueba(self, l):
        lados = {}
        for letra in ('a', 'b'):
            nombre = l(f'equipo_{letra}')
            equipo = self.maquina(l, f'equipo_{letra}', nombre)
            lados[letra] = (nombre, equipo, self.puerto(l, f'puerto_{letra}', equipo, nombre))
        (nombre_a, equipo_a, puerto_a), (nombre_b, equipo_b, puerto_b) = lados['a'], lados['b']

        def lado(nombre, puerto):
            return f'{nombre} · {puerto.puerto if isinstance(puerto, PuertoRed) else puerto}' if puerto else nombre
        l.r.texto = f'{lado(nombre_a, puerto_a)} ↔ {lado(nombre_b, puerto_b)}'
        objeto = Enlace(equipo_a=equipo_a if isinstance(equipo_a, Maquina) else None,
                        puerto_a=puerto_a if isinstance(puerto_a, PuertoRed) else None,
                        equipo_b=equipo_b if isinstance(equipo_b, Maquina) else None,
                        puerto_b=puerto_b if isinstance(puerto_b, PuertoRed) else None,
                        medio=l('medio', v.opcion, MedioEnlace.choices, ''), origen=OrigenEnlace.PLANTILLA,
                        comentarios=l('comentarios'))
        self.extras(l, objeto)
        l.r.datos = {'objeto': objeto, 'equipo_a': equipo_a, 'puerto_a': puerto_a, 'equipo_b': equipo_b,
                     'puerto_b': puerto_b}
        nuevos = [x for x in (equipo_a, equipo_b) if isinstance(x, Pendiente)]
        if nuevos and nombre_a and nombre_b and v.clave(nombre_a) == v.clave(nombre_b):
            l.error('equipo_b', 'un enlace une dos equipos distintos')      # con los dos ya creados, lo dice clean()
        if not self.a.grande:
            # el mismo enlace dos veces (también con A y B al revés) o un puerto en dos enlaces
            extremos = sorted(v.clave(lado(n, p)) for n, _, p in lados.values())
            antes = len(l.r.errores)
            self.unico(l, 'enlace', ' ↔ '.join(extremos) if nombre_a and nombre_b else '', 'el enlace')
            if len(l.r.errores) == antes:
                for n, _, p in lados.values():
                    self.unico(l, 'puerto-enlace', lado(n, p) if p else '', 'el puerto')
        conocidos = all(isinstance(x, Maquina) for x in (equipo_a, equipo_b)) and not any(
            isinstance(x, PuertoNuevo) for x in (puerto_a, puerto_b)) and not {'puerto_a', 'puerto_b'} & l.con_error
        existente = Enlace.objects.iguales(equipo_a, puerto_a, equipo_b, puerto_b).first() if conocidos else None
        if self.existe(l, existente, 'los mismos equipos y puertos'):
            if self.a.cambia:
                self.al_reves(l, l.r.existente)
            return None
        l.valida(objeto, excluir=[campo for campo, valor in l.r.datos.items()
                                  if isinstance(valor, (Pendiente, PuertoNuevo))])
        return None

    # lo que se lee al revés: cada columna de A con la de B
    LADOS = {'equipo_a': 'equipo_b', 'puerto_a': 'puerto_b', 'equipo_b': 'equipo_a', 'puerto_b': 'puerto_a'}

    def al_reves(self, l, existente):
        """Si la fila nombra con A y B al revés el enlace que ya está (su equipo A es el B de aquel, o su B el A, y
        ninguno coincide en su sitio), se lee al revés: sus celdas, lo que dicen y sus errores. Si no, Regla.cambios
        cambiaría los dos extremos de sitio sin que cambie nada."""
        d = l.r.datos

        def es(x, pk):
            return isinstance(x, Maquina) and x.pk == pk
        cruzado = es(d['equipo_a'], existente.equipo_b_id) or es(d['equipo_b'], existente.equipo_a_id)
        derecho = es(d['equipo_a'], existente.equipo_a_id) or es(d['equipo_b'], existente.equipo_b_id)
        if not cruzado or derecho:
            return
        cambia = self.LADOS

        def gira(campo):
            return cambia.get(campo, campo)
        l.fila = copy.copy(l.fila)
        l.fila.datos = {gira(c): valor for c, valor in l.fila.datos.items()}
        l.borrar, l.con_error, l.faltan, l.ignoradas = ({gira(c) for c in x} for x in (l.borrar, l.con_error, l.faltan,
                                                                                       l.ignoradas))
        l.errores_de = {gira(c): x for c, x in l.errores_de.items()}
        objeto = d['objeto']
        valores = {c: getattr(objeto, c) if getattr(objeto, f'{c}_id') is not None else None for c in cambia}
        for c, valor in valores.items():
            setattr(objeto, gira(c), valor)
        d.update({gira(c): d[c] for c in cambia})

    def crea(self, d):
        objeto = d['objeto']
        for letra in ('a', 'b'):
            equipo = real(d[f'equipo_{letra}'])
            setattr(objeto, f'equipo_{letra}', equipo)
            setattr(objeto, f'puerto_{letra}', puerto_real(d[f'puerto_{letra}'], equipo))
        objeto.full_clean()
        objeto.save()
        return objeto


REGLAS = {
    'maquinas.Maquina': ReglaMaquina,
    'perifericos.Periferico': ReglaPeriferico,
    'personas.Contacto': ReglaContacto,
    'aplicaciones.Aplicacion': ReglaAplicacion,
    'licencias.Licencia': ReglaLicencia,
    'certificados.Certificado': ReglaCertificado,
    'red.DireccionIP': ReglaIP,
    'red.PuertoAbierto': ReglaPuertoAbierto,
    'descubrimiento.EquipoDescubierto': ReglaResultadoEscaneo,
    'aplicaciones.Software': ReglaSoftware,
    'aplicaciones.SoftwareInstalado': ReglaSoftwareInstalado,
    'aplicaciones.Despliegue': ReglaDespliegue,
    'licencias.AsignacionLicencia': ReglaAsignacionLicencia,
    'conexiones.PuertoRed': ReglaPuertoRed,
    'conexiones.MacVista': ReglaMacVista,
    'conexiones.Enlace': ReglaEnlace,
}
