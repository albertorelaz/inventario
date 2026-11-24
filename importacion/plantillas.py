"""
Plantillas para cargar datos en el inventario: una por cada página (Portátil, Monitores, Licencias...). Cada
plantilla dice qué columnas lleva, cuáles son obligatorias, en qué formato van y qué lista desplegable tienen. Con
esto se genera el Excel (o el CSV) que se descarga (excel.py) y se lee el que se sube.

- Las de máquinas salen del catálogo de categorías de cada organización (de_categorias()): una por categoría, con las
  columnas de su tipo (de usuario, servidor o dispositivo). Ponen solas la categoría, igual que filtra su opción del
  menú: quien rellena «Portátil» no tiene que escribir que es un portátil.
- Las de las páginas sin plantilla escrita aquí salen solas de su formulario (automaticas.py).
- Todas llevan delante la columna «ID» (Plantilla.en_fichero): la pone la exportación y dice qué fila es, aunque
  cambie lo demás. Sin «Usa VRF» en Ajustes, ninguna lleva columna VRF ni sale la plantilla VRF.
- Lo que dice el modelo de una tabla: NO_SE_IMPORTA = True (sin plantilla: solo se exporta), HOJAS_ANTES (los nombres
  que tuvo la hoja de su plantilla automática) y SOLO_EXPORTACION (columnas que añade la exportación y la importación
  reconoce sin leerlas: exportar.py).
Los ejemplos son inventados.
"""
from dataclasses import dataclass, field, replace

from django.utils.text import slugify


@dataclass(frozen=True)
class Alias:
    """Un título antiguo de una columna, con la conversión de su valor si hace falta (la unidad de «Memoria (MB)» en
    una columna en GB). La conversión recibe la celda y devuelve lo que diría la columna; lo que no sabe convertir lo
    devuelve tal cual (y lo rechaza el formato de la columna)."""
    titulo: str
    convierte: object = None


@dataclass(frozen=True)
class Columna:
    titulo: str                 # cabecera en el Excel
    campo: str                  # dato del inventario al que va
    ayuda: str = ''             # qué es: comentario de la cabecera, mensaje de la celda y hoja Léeme
    formato: str = 'Texto'
    ejemplo: str = ''
    obligatoria: bool = False
    lista: str = ''             # lista desplegable (LISTAS en excel.py)
    abierta: bool = False       # la lista solo sugiere: se puede escribir otro valor
    ancho: int = 16
    # otros nombres con los que se lee la cabecera, si un día cambia su título: 'Título' o Alias('Título',
    # conversión); el nombre del campo (memoria_mb) también se lee siempre
    alias: tuple = ()
    # «Comodidad: solo añade»: en lo que ya está, lo que dice la celda se añade a lo que tiene y nunca
    # quita nada (las MACs de una máquina). Las demás de varios valores son la lista entera en «Altas y cambios»
    solo_anade: bool = False

    @property
    def otros_nombres(self):
        """[Alias] de la columna: sus títulos antiguos y el nombre de su campo."""
        return [*(a if isinstance(a, Alias) else Alias(a) for a in self.alias), Alias(self.campo)]


# la primera columna de todas las plantillas y exportaciones
ID = Columna('ID', 'id', 'Lo pone la exportación (tabla-número@instalación): con él se reconoce la fila aunque cambie '
             'todo lo demás (por ejemplo, para renombrar en «Altas y cambios»). Vacío en lo nuevo. No lo copies a otra '
             'fila ni a otra hoja.', 'Texto (lo pone la exportación)', 'sede-3@…', ancho=20)


def es_de_vrf(plantilla, columna):
    """¿La columna apunta a una VRF (su lista, o un campo del modelo que es un enlace a red.VRF)?"""
    from django.apps import apps
    from django.core.exceptions import FieldDoesNotExist
    if columna.lista in ('vrf', 'objetos:red.VRF'):
        return True
    try:
        f = apps.get_model(plantilla.modelo)._meta.get_field(columna.campo)
    except (FieldDoesNotExist, LookupError):
        return False
    return bool(f.is_relation and f.related_model and f.related_model._meta.label == 'red.VRF')


@dataclass(frozen=True)
class Plantilla:
    clave: str                  # en la URL: /importar/plantillas/vdi/
    hoja: str                   # nombre de la hoja (Excel admite 31 caracteres como mucho)
    seccion: str                # sección del menú en la que está su opción
    menu: str                   # texto de su opción en el menú (las de máquinas: mismos filtros); '' si no tiene
    modelo: str                 # app.Modelo donde se guarda cada fila
    descripcion: str
    columnas: tuple
    fijos: dict = field(default_factory=dict)   # lo que pone la plantilla sin preguntar: tipo, rol, clúster
    antes: tuple = ()           # nombres que tuvo la hoja: los Excel ya descargados se siguen pudiendo importar
    formulario: object = None   # las automáticas (automaticas.py): el formulario de alta de su página

    @property
    def obligatorias(self):
        return [c for c in self.columnas if c.obligatoria]

    @property
    def en_fichero(self):
        """Las columnas del fichero (la plantilla, la exportación y lo que se lee al importar): el ID delante y las de
        la plantilla, sin las de VRF si no se usan (Ajustes). La regla sigue teniendo todas: lo que no trae el fichero
        se queda vacío (sin VRF = la tabla global)."""
        from nucleo.ajustes import usa_vrf
        columnas = self.columnas if usa_vrf() else tuple(c for c in self.columnas if not es_de_vrf(self, c))
        return (ID, *columnas)

    @property
    def pone_sola(self):
        """Lo que la plantilla pone sin preguntar, para explicarlo: «categoría Portátil», «Monitor»."""
        from maquinas.models import TipoMaquina
        from perifericos.models import TipoPeriferico
        partes = []
        if 'tipo' in self.fijos:
            tipos = TipoMaquina if self.modelo == 'maquinas.Maquina' else TipoPeriferico
            partes.append(str(tipos(self.fijos['tipo']).label))
        if 'categoria' in self.fijos:
            partes.append(f'categoría {self.fijos["categoria"]}')
        return ' · '.join(partes)


# ------------------------------------------------------------------------------------------------ comunes
COMENTARIOS = Columna('Comentarios', 'comentarios', 'Cualquier otra cosa que convenga saber.', ancho=30)
ETIQUETAS = Columna('Etiquetas', 'etiquetas', 'Separadas por comas. Tienen que existir (Catálogos → Etiquetas).',
                    'Nombres separados por comas', 'Informática', ancho=18)
FABRICANTE = Columna('Fabricante', 'fabricante', 'Si no existe en el inventario, se crea.', 'Lista (se puede escribir otro)',
                     'Dell', lista='fabricante', abierta=True)
MODELO = Columna('Modelo', 'modelo', 'Modelo del fabricante. Si no existe, se crea.', ejemplo='OptiPlex 7010', ancho=20)
NUM_SERIE = Columna('Nº de serie', 'num_serie', 'Número de serie del fabricante. Sirve para saber si ya está en el inventario.',
                    ejemplo='SERIE-0001')
NUM_INVENTARIO = Columna('Nº de inventario', 'num_inventario', 'Número de la etiqueta de inventario. También sirve para saber '
                         'si ya está en el inventario.', ejemplo='INV-0042')
UBICACION = Columna('Ubicación', 'ubicacion', 'Tiene que existir (Catálogos → Ubicaciones).', 'Lista', 'CPD', lista='ubicacion')
RESPONSABLE = Columna('Responsable', 'responsable', 'Login de la persona responsable; tiene que existir en Personas.', 'Login',
                      'lucia.pruebas', ancho=18)
USUARIO = Columna('Usuario', 'usuario', 'Login de la persona que lo usa (sin login, su nombre); tiene que existir en '
                  'Personas.', 'Login', 'lucia.pruebas', ancho=18)
DOCUMENTACION = Columna('Documentación', 'documentacion', 'Enlace al contrato, la wiki u otra documentación.', 'URL',
                        'https://wiki.example.org/contrato', ancho=28)
PROVEEDOR = Columna('Proveedor', 'proveedor', 'Quién lo vendió o da el soporte.', ejemplo='Distribuidora Ejemplo S.L.', ancho=22)
# la moneda es la de Ajustes: el título no la lleva
IMPORTE = Columna('Importe anual', 'importe_anual', '', 'Número con decimales', '1250,50', ancho=14)


def si_no(titulo, campo, ayuda=''):
    return Columna(titulo, campo, ayuda, 'Sí / No (vacía = No)', 'No', lista='si_no', ancho=12)


def fecha(titulo, campo, ayuda='', ejemplo='31/12/2026', obligatoria=False):
    return Columna(titulo, campo, ayuda, 'Fecha (dd/mm/aaaa)', ejemplo, obligatoria=obligatoria, ancho=13)


CON_HORA = 'Fecha y hora (dd/mm/aaaa hh:mm)'


# ------------------------------------------------------------------------------------------------ máquinas
NOMBRE = Columna('Nombre', 'nombre', 'Nombre del equipo, como se ve en la red. Sirve para saber si ya está en el inventario.',
                 ejemplo='OFICINAPC042', obligatoria=True, ancho=22)
TIPO = Columna('Física o virtual', 'tipo', 'Equipo físico o máquina virtual. Vacía: física, o virtual si lleva «Alojada en».',
               'Lista', 'Física', lista='tipo_maquina', ancho=12)
ESTADO = Columna('Estado', 'estado', 'Vacía = Activa.', 'Lista', 'Activa', lista='estado_maquina', ancho=14)
DESCRIPCION = Columna('Descripción', 'descripcion', 'Para qué sirve.', ejemplo='Servidor web de la intranet', ancho=30)
SO = Columna('Sistema operativo', 'sistema_operativo', '', ejemplo='Windows 11 Pro', ancho=20)
FIRMWARE = Columna('Versión (firmware)', 'sistema_operativo', 'Sistema o firmware del equipo.', ejemplo='FortiOS 7.4', ancho=18)
RAM = Columna('RAM (GB)', 'ram_gb', '', 'Número entero', '16', ancho=10)
DISCO = Columna('Disco (GB)', 'disco_gb', '', 'Número entero', '512', ancho=11)
ALOJADA_SI_VIRTUAL = Columna('Alojada en', 'host', 'Solo si es virtual: el hipervisor donde está (su nombre).',
                             'Lista (se puede escribir otro)', 'esxi01', lista='host', abierta=True, ancho=16)
CLUSTER = Columna('Clúster', 'cluster', 'Tiene que existir (Todo el inventario → Clústeres).', 'Lista', 'VMware',
                  lista='cluster', ancho=16)
VCPU = Columna('vCPU', 'vcpus', '', 'Número', '4', ancho=8)
MEMORIA = Columna('Memoria (MB)', 'memoria_mb', '', 'Número entero', '8192', ancho=13)
DISCO_MB = Columna('Disco (MB)', 'disco_mb', '', 'Número entero', '102400', ancho=12)
MAC = Columna('MAC', 'mac', 'MAC de su tarjeta de red, escrita de cualquier forma. Sirve para saber si ya está en el '
              'inventario. En una máquina que ya está, se añade a las suyas (nunca quita ninguna).', 'MAC',
              '02-AA-BB-CC-DD-01', ancho=19, solo_anade=True)
IP = Columna('IP', 'ip', 'Su dirección IP, con o sin máscara (sin máscara, se toma la de su segmento).', 'IP', '10.20.0.171', ancho=15)
USUARIO_ADMIN = Columna('Usuario admin', 'usuario_admin', 'Cuenta de administrador local. Nunca la contraseña.', ejemplo='administrador')
CREDENCIALES = si_no('Credenciales admin OK', 'credenciales_ok',
                     'Las credenciales de administrador están en el gestor de contraseñas y funcionan.')
SOFTWARE = Columna('Software', 'software', 'Lo que tiene instalado que importa (Tomcat, SQL Server...).',
                   ejemplo='Apache, PostgreSQL 17', ancho=26)
URL = Columna('URL de la aplicación', 'acceso', 'Se guarda como un acceso web de la máquina.', 'URL',
              'https://intranet.example.org', ancho=28)
URL_GESTION = Columna('URL de gestión', 'acceso', 'Página de administración del equipo: se guarda como un acceso de la '
                      'máquina.', 'URL', 'https://10.20.0.5', ancho=24)
ALMACENAMIENTO = Columna('Almacenamiento', 'almacenamiento', 'Capacidad o volúmenes.', ejemplo='4 × 8 TB en RAID 5', ancho=20)
SEDE = Columna('Sede', 'sede', 'Solo si no tiene ubicación (con ubicación, es la de su ubicación).', 'Lista',
               'Sede central', lista='objetos:ubicaciones.Sede', ancho=18)
CRITICIDAD = Columna('Criticidad', 'criticidad', 'Lo importante que es para la organización.', 'Lista', 'Media',
                     lista='criticidad', ancho=11)
COMPRA = fecha('Fecha de compra', 'fecha_compra', ejemplo='15/01/2026')
GARANTIA = fecha('Fin de garantía', 'fin_garantia', ejemplo='15/01/2029')
EXCLUIR = si_no('Excluir del descubrimiento', 'excluir_descubrimiento',
                'Sí = el escáner solo escucha ARP en sus IPs y el descubrimiento no la lee ni la cambia.')

# las columnas de las plantillas de máquinas, según el tipo de su categoría
# todas llevan todos los datos de una máquina (la web los deja poner en cualquiera: un NAS virtual tiene vCPU)
DE_USUARIO = (NOMBRE, TIPO, ESTADO, USUARIO, DESCRIPCION, CRITICIDAD, FABRICANTE, MODELO, NUM_SERIE, NUM_INVENTARIO,
              SEDE, UBICACION, COMPRA, GARANTIA, SO, RAM, DISCO, ALOJADA_SI_VIRTUAL, CLUSTER, VCPU, MEMORIA, DISCO_MB,
              MAC, IP, USUARIO_ADMIN, CREDENCIALES, EXCLUIR, SOFTWARE, ALMACENAMIENTO, ETIQUETAS, COMENTARIOS)
SERVIDOR = (NOMBRE, TIPO, ESTADO, DESCRIPCION, CRITICIDAD, FABRICANTE, MODELO, NUM_SERIE, NUM_INVENTARIO, SEDE,
            UBICACION, COMPRA, GARANTIA, ALOJADA_SI_VIRTUAL, CLUSTER, SO, RAM, DISCO, VCPU, MEMORIA, DISCO_MB, MAC, IP,
            USUARIO_ADMIN, CREDENCIALES, EXCLUIR, SOFTWARE, URL, ALMACENAMIENTO, ETIQUETAS, COMENTARIOS)
DISPOSITIVO = (NOMBRE, TIPO, ESTADO, DESCRIPCION, CRITICIDAD, FABRICANTE, MODELO, NUM_SERIE, NUM_INVENTARIO, SEDE,
               UBICACION, COMPRA, GARANTIA, ALOJADA_SI_VIRTUAL, CLUSTER, FIRMWARE, RAM, DISCO, VCPU, MEMORIA, DISCO_MB,
               ALMACENAMIENTO, MAC, IP, USUARIO_ADMIN, CREDENCIALES, EXCLUIR, SOFTWARE, URL_GESTION, ETIQUETAS,
               COMENTARIOS)
COLUMNAS_POR_TIPO = {'usuario': DE_USUARIO, 'servidor': SERVIDOR, 'dispositivo': DISPOSITIVO}


# ------------------------------------------------------------------------------------------------ periféricos
ESTADO_PERIFERICO = Columna('Estado', 'estado', 'Vacía = En uso.', 'Lista', 'En uso', lista='estado_periferico', ancho=13)
CONEXIONES = Columna('Conexiones', 'conexiones', 'Separadas por comas.', 'Lista separada por comas', 'HDMI, DisplayPort', ancho=20)
PULGADAS = Columna('Pulgadas', 'pulgadas', '', 'Número con un decimal', '24', ancho=10)
RESOLUCION = Columna('Resolución', 'resolucion', '', ejemplo='1920×1080', ancho=12)
PERIFERICO_ID = (FABRICANTE, MODELO, NUM_INVENTARIO, NUM_SERIE, ESTADO_PERIFERICO, USUARIO, UBICACION, CONEXIONES,
                 PULGADAS, RESOLUCION)
PERIFERICO_FIN = (COMPRA, GARANTIA, ETIQUETAS, COMENTARIOS)


def perifericos(clave, hoja, menu, tipo, columnas, descripcion):
    return Plantilla(clave, hoja, 'Periféricos', menu, 'perifericos.Periferico', descripcion, columnas, {'tipo': tipo})


# ------------------------------------------------------------------------------------------------ el resto
PERSONAS = (
    Columna('Nombre', 'nombre', 'Nombre y apellidos.', ejemplo='Lucía Pruebas', obligatoria=True, ancho=24),
    Columna('Login', 'login', 'Usuario con el que entra en su equipo (nombre.apellido), sin espacios, comas ni puntos y '
            'comas. No se puede repetir. Con él se sabe si ya está en el inventario; si no tiene, con su código, y si '
            'tampoco, con su correo.', 'Login', 'lucia.pruebas', ancho=18),
    Columna('Nº de empleado o código', 'codigo', 'Nº de personal, NIU o código de proveedor. Sin login, con él se sabe '
            'si ya está en el inventario.', ejemplo='E-0042', ancho=14),
    Columna('Correo', 'correo', 'Sin login ni código, con él se sabe si ya está en el inventario.', 'Correo electrónico',
            'lucia.pruebas@example.org', ancho=26),
    Columna('Teléfono', 'telefono', '', ejemplo='910 000 000', ancho=14),
    Columna('Cargo', 'cargo', '', ejemplo='Técnica de sistemas', ancho=20),
    Columna('Tipo', 'tipo', 'Vacía = Plantilla.', 'Lista', 'Plantilla', lista='opciones:personas.Contacto.tipo',
            ancho=12),
    Columna('Empresa', 'empresa', 'Si es externa, la empresa de la que viene (un proveedor: Catálogos → Proveedores). Si '
            'no existe, se crea.', 'Lista (se puede escribir otro)', 'Distribuidora Ejemplo S.L.',
            lista='objetos:nucleo.Proveedor', abierta=True, ancho=22),
    Columna('Sede', 'sede', 'Dónde trabaja.', 'Lista', 'Sede central', lista='objetos:ubicaciones.Sede', ancho=18),
    Columna('Ubicación', 'ubicacion', 'Dónde se sienta: su ruta dentro de su sede («Edificio B / Planta 1») o, si es de '
            'otra, con la sede delante («Sede central · Edificio B / Planta 1»).', 'Lista', 'Sede central · Planta 1',
            lista='objetos:ubicaciones.Ubicacion', ancho=24),
    fecha('Fecha de alta', 'fecha_alta', ejemplo='15/01/2026'),
    fecha('Fecha de baja', 'fecha_baja', 'Cuándo se fue (con Activo = No).', ejemplo='30/06/2026'),
    Columna('Descripción', 'descripcion', '', ancho=24),
    Columna('Grupos', 'grupos', 'Sus grupos de personas (su departamento, su servicio...), por su ruta («Informática / '
            'Sistemas») o solo por su nombre, que no se repite; tienen que existir (Personas → Grupos de personas). Si '
            'son varios, separados por comas.', 'Lista', 'Informática',
            lista='departamento', ancho=24),
    Columna('Activo', 'activo', 'No = ya no está. Vacía = Sí.', 'Sí / No (vacía = Sí)', 'Sí', lista='si_no', ancho=9),
    ETIQUETAS, COMENTARIOS,
)

APLICACIONES = (
    Columna('Nombre', 'nombre', 'Nombre de la aplicación. No se puede repetir (aunque cambien las mayúsculas): sirve para '
            'saber si ya está en el inventario.', ejemplo='WIKI', obligatoria=True, ancho=20),
    Columna('Estado', 'estado', 'Vacía = Producción.', 'Lista', 'Producción', lista='estado_aplicacion', ancho=13),
    Columna('Criticidad', 'criticidad', '', 'Lista', 'Media', lista='criticidad', ancho=11),
    Columna('Alojamiento', 'alojamiento', 'Vacía = Propia. En la nube (SaaS), no tener despliegues es lo normal.', 'Lista',
            'Propia', lista='opciones:aplicaciones.Aplicacion.alojamiento', ancho=16),
    Columna('Descripción', 'descripcion', '', ejemplo='Documentación interna', ancho=26),
    Columna('URL de acceso', 'url', '', 'URL', 'https://wiki.example.org', ancho=26),
    replace(RESPONSABLE, titulo='Responsable técnico', ayuda='Login de quien la lleva técnicamente (normalmente, de '
            'Informática); tiene que existir en Personas.', ancho=20),
    Columna('Responsable funcional', 'responsable_funcional', 'Login de la persona del departamento que es dueña de la '
            'aplicación y decide sobre ella; tiene que existir en Personas.', 'Login', 'inigo.ejemplo', ancho=20),
    DOCUMENTACION,
    Columna('Depende de', 'depende_de', 'Otras aplicaciones que necesita para funcionar, separadas por comas.',
            'Nombres separados por comas', 'PORTAL', ancho=18),
    Columna('Desplegada en', 'despliegues', 'Máquinas donde está desplegada (sus nombres), separadas por comas. Solo '
            'añade: en las que aún no está, un despliegue en Producción; nunca quita ninguno.',
            'Nombres separados por comas', 'srv-web, srv-bd', ancho=22, solo_anade=True),
    Columna('Usada por', 'usada_por', 'Los grupos de personas (departamentos) que la usan (si falla, a quién afecta), '
            'por su ruta («Informática / Sistemas») o su nombre, separados por comas. Tienen que existir (Personas → '
            'Grupos de personas) o venir en este mismo fichero.', 'Nombres separados por comas', 'Informática',
            ancho=22),
    ETIQUETAS,
    Columna('Proveedor o soporte', 'proveedor', 'Quién la mantiene o le da soporte. Si no está en el catálogo (Catálogos → '
            'Proveedores), se crea.', 'Lista (se puede escribir otro)', 'Soporte Ejemplo S.L.',
            lista='objetos:nucleo.Proveedor', abierta=True, ancho=22),
    COMENTARIOS,
)

# licencias, suscripciones y servicios; el producto y el nº de contrato o referencia (sin mayúsculas; vacío, uno más)
# dicen si ya está. «Asignada a personas» y «Asignada a máquinas» solo añaden (ReglaLicencia.completa)
LICENCIAS = (
    Columna('Producto', 'producto', 'Nombre y edición, o servicio. Con el nº de contrato o referencia, sirve para saber '
            'si ya está en el inventario.', ejemplo='Suite ofimática E3', obligatoria=True, ancho=24),
    FABRICANTE,
    Columna('Tipo', 'tipo', 'Vacía = Suscripción.', 'Lista', 'Suscripción', lista='tipo_licencia', ancho=14),
    Columna('Puestos', 'puestos', 'Cuántos usuarios o máquinas cubre. Vacía = sin límite.', 'Número entero', '25', ancho=9),
    Columna('Nº de contrato o referencia', 'contrato', 'Con el producto, sirve para saber si ya está en el inventario '
            '(vacío también cuenta: no puede haber dos del mismo producto sin él). En las líneas, el nº de circuito.',
            ejemplo='EXP-2026-0001', ancho=20),
    fecha('Inicio', 'inicio', ejemplo='01/01/2026'),
    fecha('Caducidad', 'caducidad', 'Vacía = no caduca.'),
    si_no('Se renueva sola', 'se_renueva_sola', 'Sí = mientras no caduca, «Caduca pronto» es un aviso suave (en azul) y '
          'no sale en las pendientes de Inicio.'),
    Columna('Dónde está la clave', 'donde_clave', 'Nunca la clave: solo dónde está guardada.',
            ejemplo='Gestor de contraseñas, carpeta Licencias', ancho=26),
    RESPONSABLE,
    Columna('Departamento', 'departamento', 'El grupo de personas (departamento) responsable, si es de uso compartido '
            '(además de la persona o en vez de ella), por su ruta («Informática / Sistemas») o su nombre. Tiene que '
            'existir (Personas → Grupos de personas) o venir en este mismo fichero.', 'Lista (se puede escribir otro)',
            'Informática', lista='departamento', abierta=True, ancho=22),
    replace(IMPORTE, titulo='Importe', ayuda='Lo de cada pago según la periodicidad; en las perpetuas, el pago único.'),
    Columna('Periodicidad del pago', 'periodicidad', 'Vacía = Anual (Único si es perpetua).', 'Lista', 'Anual',
            lista='opciones:licencias.Licencia.periodicidad', ancho=14),
    DOCUMENTACION,
    si_no('Retirada', 'retirada', 'Ya no se usa ni se renueva.'),
    Columna('Asignada a personas', 'asignada_a_personas', 'Logins de las personas que la tienen (sin login, su '
            'nombre), separados por comas; tienen que existir en Personas. Solo añade: a quien no la tiene se le asigna '
            'desde hoy, y nunca quita ninguna. Las máquinas van en «Asignada a máquinas».',
            'Logins separados por comas', 'lucia.pruebas, inigo.ejemplo', ancho=26, solo_anade=True),
    Columna('Asignada a máquinas', 'asignada_a_maquinas', 'Nombres de las máquinas que la tienen, separados por comas; '
            'tienen que existir (o venir en este mismo fichero). Solo añade, como «Asignada a personas».',
            'Nombres separados por comas', 'OFICINAPC042, srv-web', ancho=26, solo_anade=True),
    Columna('Para la aplicación', 'para_la_aplicacion', 'Opcional: la aplicación de la que es la licencia, por su '
            'nombre. Tiene que existir (o venir en la hoja Aplicaciones de este mismo fichero).',
            'Lista (se puede escribir otro)', 'WIKI', lista='objetos:aplicaciones.Aplicacion', abierta=True, ancho=20),
    ETIQUETAS,
    replace(PROVEEDOR, ayuda='Quién la vende u opera. Si no está en el catálogo (Catálogos → Proveedores), se crea.',
            formato='Lista (se puede escribir otro)', lista='objetos:nucleo.Proveedor', abierta=True),
    COMENTARIOS,
)

CERTIFICADOS = (
    Columna('Nombre (CN)', 'nombre_comun', 'Dominio principal del certificado.', ejemplo='intranet.example.org',
            obligatoria=True, ancho=24),
    Columna('Otros nombres (SAN)', 'otros_nombres', 'Separados por comas.', 'Nombres separados por comas',
            'www.intranet.example.org', ancho=26),
    Columna('Tipo', 'tipo', 'Vacía = Servidor (SSL/TLS).', 'Lista', 'Servidor (SSL/TLS)', lista='tipo_certificado', ancho=18),
    Columna('Emisor (CA)', 'emisor', '', ejemplo='Sectigo', ancho=16),
    fecha('Válido desde', 'inicio', ejemplo='01/03/2026'),
    fecha('Caduca', 'caducidad', 'Sin huella, con el nombre y el nº de serie sirve para saber si ya está en el '
          'inventario.', ejemplo='01/03/2027', obligatoria=True),
    Columna('Renovación', 'renovacion', 'Vacía = Manual.', 'Lista', 'Manual', lista='renovacion', ancho=12),
    Columna('Nº de serie', 'num_serie', 'En hexadecimal, con «:», espacios o guiones o sin ellos. Sin huella, con el '
            'nombre y la caducidad sirve para saber si ya está en el inventario.', ejemplo='0A1B2C3D', ancho=16),
    Columna('Huella SHA-256', 'huella', '64 cifras hexadecimales, con «:» o espacios o sin ellos. Si la lleva, es lo '
            'que dice si ya está en el inventario.', ancho=20),
    Columna('Dónde está la clave privada', 'donde_clave', 'Nunca la clave: solo dónde está guardada.',
            ejemplo='Servidor srv-web, /etc/ssl/private', ancho=26),
    Columna('Nº de contrato o pedido', 'contrato', '', ejemplo='PED-2026-0007', ancho=18),
    replace(IMPORTE, titulo='Importe anual'), RESPONSABLE, DOCUMENTACION,
    si_no('Retirado', 'retirado', 'Ya no se usa ni se renueva.'),
    Columna('Instalado en', 'maquinas', 'Máquinas donde está instalado (sus nombres), separadas por comas.',
            'Nombres separados por comas', 'srv-web', ancho=22),
    Columna('Lo usan', 'aplicaciones', 'Aplicaciones que lo usan (sus nombres), separadas por comas.',
            'Nombres separados por comas', 'WIKI', ancho=18),
    ETIQUETAS,
    replace(PROVEEDOR, ayuda='Quién lo vende. Si no está en el catálogo (Catálogos → Proveedores), se crea.',
            formato='Lista (se puede escribir otro)', lista='objetos:nucleo.Proveedor', abierta=True),
    Columna('Sustituye a', 'sustituye_a', 'El certificado que renueva, por su nombre y su caducidad: «CN», «CN (caduca '
            'dd/mm/aaaa)» o «CN (aaaa)». Puede ser otra fila de esta hoja. Al importar, ese pasa a Retirado.',
            'Lista (se puede escribir otro)', 'intranet.example.org (caduca 01/03/2026)', lista='certificado',
            abierta=True, ancho=30),
    COMENTARIOS,
)

IPS = (
    Columna('Dirección', 'direccion', 'Con o sin máscara: sin máscara, se toma la de su segmento. Con el VRF, sirve para saber '
            'si ya está en el inventario.', 'IP', '10.20.0.77', obligatoria=True, ancho=16),
    Columna('VRF', 'vrf', 'Vacía = la tabla global (lo normal).', 'Lista', '', lista='vrf', ancho=12),
    Columna('Estado', 'estado', 'Vacía = Asignada. «Conflicto de IP» se ignora: lo pone y lo quita el escáner.', 'Lista',
            'Reservada', lista='estado_ip', ancho=18),
    Columna('Última respuesta', 'ultima_respuesta', 'Cuándo respondió por última vez, en la hora de aquí (como sale al '
            'exportar). La pone al día el escáner cada vez que responde; al importar entra tal cual, así que una '
            '«Candidata a liberar» llega con desde cuándo no responde. Vacía: no se sabe (como si nunca hubiera '
            'respondido). Con solo el día, a las 00:00; en el futuro, un error. También con su desfase o Z '
            '(2026-09-15T10:30:00+02:00, 2026-09-15T08:30:00Z): así sale al exportar la hora que se repite al cambiar '
            'la hora («25/10/2026 02:30 +01:00»); la que se salta no existe y es un error.', CON_HORA,
            '15/09/2026 10:30', ancho=17),
    Columna('Máquina', 'maquina', 'Nombre de la máquina que la usa; tiene que existir (o crearse en otra hoja de este '
            'mismo Excel).', ejemplo='OFICINAPC042', ancho=20),
    Columna('Nombre DNS', 'nombre_dns', 'Lo pone al día el escaneo de puertos (DNS inverso).',
            ejemplo='oficinapc042.example.org', ancho=24),
    Columna('Descripción', 'descripcion', '', ancho=24),
    si_no('Principal', 'principal', 'Sí = la IP principal de su máquina (si la máquina ya tiene otra, se avisa y no '
          'se cambia; si la crea otra hoja de este mismo Excel con otra IP, gana esta hoja).'),
    Columna('Reserva DHCP: nombre', 'reserva_nombre', 'El nombre de la reserva en el servidor DHCP.', ejemplo='OFICINAPC042',
            ancho=22),
    Columna('Reserva DHCP: MAC', 'reserva_mac', 'La MAC de la reserva.', 'MAC', '02:AA:BB:CC:DD:01', ancho=20),
    ETIQUETAS, COMENTARIOS,
)

# los puertos abiertos los rellena el escáner o un resultado de escaneo: sin la columna Estado, el fichero es un
# escaneo; con ella, una exportación de la lista
PUERTOS = (
    Columna('Dirección IP', 'ip', 'La IP donde está abierto, sin máscara; tiene que estar registrada (Direcciones IP, '
            'o la crea otra hoja de este mismo Excel). Con el VRF, el puerto y el protocolo, sirve para saber si ya '
            'está en el inventario.', 'IP', '10.20.0.145', obligatoria=True),
    Columna('VRF', 'vrf', 'El de la IP. Vacía = la tabla global (lo normal).', 'Lista', '', lista='vrf', ancho=12),
    Columna('Puerto', 'puerto', 'De 1 a 65535.', 'Número entero', '443', obligatoria=True, ancho=9),
    Columna('Protocolo', 'protocolo', 'Vacía: TCP.', 'Lista', 'TCP', lista='opciones:red.PuertoAbierto.protocolo',
            ancho=10),
    Columna('Servicio', 'servicio', 'Lo que hay detrás (ssh, https...). En un escaneo, sustituye al que tenía el '
            'puerto.', ejemplo='https', ancho=14),
    Columna('Estado', 'estado', 'Solo en una exportación de la lista: con esta columna, lo que ya está no se toca y lo '
            'nuevo entra Nuevo con su aviso (uno Cerrado es un error). En un resultado de escaneo, quita la columna.',
            'Lista', 'Nuevo', lista='opciones:red.PuertoAbierto.estado', ancho=12),
    Columna('Descripción', 'descripcion', 'Qué hay en ese puerto. En un puerto que ya está, un escaneo solo la rellena '
            'si estaba vacía.', ejemplo='app1 de Tomcat', ancho=26),
    Columna('Aplicación', 'aplicacion', 'La que corre ahí; tiene que existir (Aplicaciones, o la crea otra hoja de '
            'este mismo Excel). En un puerto que ya está, un escaneo solo la pone si no tenía.', 'Lista', 'WIKI',
            lista='objetos:aplicaciones.Aplicacion', ancho=18),
    replace(COMENTARIOS, ayuda='Cualquier otra cosa que convenga saber. En un puerto que ya está, un escaneo solo los '
            'pone si no tenía.'),
)


# ------------------------------------------------------------------------------------------------ conexiones
# los puertos, la tabla de MACs y los cables de los equipos que no tienen SNMP (los que lo tienen los rellena él); sus
# hojas van después de las de las máquinas, y la de los puertos antes que las que los nombran (importacion/orden.py)
def equipo(titulo, campo, ayuda, ejemplo):
    return Columna(titulo, campo, f'{ayuda} Por su nombre; tiene que existir (o crearse en otra hoja del mismo fichero).',
                   'Lista (se puede escribir otro)', ejemplo, obligatoria=True, lista='objetos:maquinas.Maquina',
                   abierta=True, ancho=20)


PUERTOS_RED = (
    equipo('Máquina', 'maquina', 'El switch (o router, firewall...) al que pertenece.', 'sw-planta1'),
    Columna('Puerto', 'puerto', 'Como lo llama el equipo. Con la máquina, sirve para saber si ya está en el inventario '
            '(sin mirar mayúsculas).', ejemplo='Gi1/0/12', obligatoria=True, ancho=14),
    Columna('Descripción', 'descripcion', 'La configurada en el equipo.', ejemplo='Puesto 12', ancho=24),
    Columna('Estado', 'estado', 'Vacía: no se sabe.', 'Lista', 'Conectado', lista='opciones:conexiones.PuertoRed.estado',
            ancho=14),
    Columna('Velocidad (Mb/s)', 'velocidad', 'La del enlace: 1000 = 1G, 10000 = 10G.', 'Número entero', '1000', ancho=12),
    si_no('Es enlace (a mano)', 'es_enlace_manual', 'Sí = uplink o troncal hacia otro equipo de red que no lo anuncia por '
          'LLDP/CDP. El que está en un enlace entre dos equipos de red ya es enlace sin marcarlo.'),
    Columna('Modo', 'modo', 'Vacía: no se sabe.', 'Lista', 'Acceso', lista='opciones:conexiones.PuertoRed.modo', ancho=11),
    Columna('VLAN de acceso', 'vlan_acceso', 'De 1 a 4094.', 'Número entero', '10', ancho=12),
    Columna('VLANs permitidas', 'vlans_permitidas', 'Las de un troncal, sueltas o en rangos, de 1 a 4094.',
            'VLANs y rangos separados por comas', '1-3,10', ancho=16),
    COMENTARIOS,
)

# la Fecha es la última vez que se vio
TABLA_DE_MACS = (
    equipo('Switch', 'switch', 'El switch (o router, punto de acceso...) de cuya tabla de MACs es.', 'sw-planta1'),
    Columna('Puerto', 'puerto', 'Uno de ese switch (Conexiones → Puertos de red, o la hoja «Puertos»). Vacía: el switch '
            'la da en un puerto interno, sin interfaz.', ejemplo='Gi1/0/12', ancho=14),
    Columna('MAC', 'mac', 'Escrita de cualquier forma, con sus 12 cifras. Con el switch, el puerto y la VLAN, sirve para '
            'saber si ya está en el inventario.', 'MAC', '02-00-00-00-12-01', obligatoria=True, ancho=19),
    Columna('VLAN', 'vlan', 'De 1 a 4094.', 'Número entero', '10', ancho=8),
    Columna('Fecha', 'ultima_vez', 'Cuándo se vio, en la hora de aquí. Vacía: al importar. Con solo el día (o una '
            'fecha de Excel sin hora), a las 12:00, y si es hoy, la hora de la importación (nunca en el futuro). Si ya '
            'estaba vista, se pone al día cuándo se vio.', 'Día y hora (dd/mm/aaaa hh:mm)', '21/11/2026 09:30',
            ancho=17),
    COMENTARIOS,
)

ENLACES = (
    equipo('Equipo A', 'equipo_a', 'Un extremo del cable.', 'sw-core'),
    Columna('Puerto A', 'puerto_a', 'Si se sabe: uno del equipo A.', ejemplo='Gi1/0/48', ancho=14),
    equipo('Equipo B', 'equipo_b', 'El otro extremo.', 'sw-planta1'),
    Columna('Puerto B', 'puerto_b', 'Si se sabe: uno del equipo B. Los dos equipos con sus puertos, en cualquier orden, '
            'sirven para saber si ya está en el inventario.', ejemplo='Gi1/0/48', ancho=14),
    Columna('Medio', 'medio', 'Vacía: no se sabe.', 'Lista', 'Fibra', lista='opciones:conexiones.Enlace.medio', ancho=12),
    COMENTARIOS,
)

NO_SE_LEE_AQUI = ('Al importar aquí no se lee (lo ponen el descubrimiento y los botones de su ficha); solo lo carga el '
                  'Excel de todo el inventario.')


def _del_descubrimiento(titulo, campo, ayuda='', formato='Texto', ancho=16):
    """Una columna de lo que ponen el descubrimiento y la revisión de un equipo descubierto: solo la lee
    importa_global (reglas.ReglaResultadoEscaneo). Sin lista desplegable: su formulario no las lleva."""
    return Columna(titulo, campo, ' '.join(x for x in (ayuda, NO_SE_LEE_AQUI) if x), formato, ancho=ancho)


# lo que da una herramienta de escaneo de la red (una fila por equipo): cada fila entra en la cola de equipos
# descubiertos como si la hubiera visto el descubrimiento (reglas.ReglaResultadoEscaneo). Ninguna columna es
# obligatoria, pero cada fila lleva la IP o la MAC
RESULTADO_ESCANEO = (
    Columna('IP', 'ip', 'La dirección que ha respondido, con o sin máscara. Si no está registrada, se da de alta en '
            '«Revisar» (Asignada, si su MAC es de una máquina), salvo la de un rango DHCP y la de red o la de difusión '
            'de su segmento. Lleva la IP, la MAC o las dos.', 'IP', '10.20.0.150', ancho=15),
    Columna('VRF', 'vrf', 'Vacía = la tabla global (lo normal). Con una VRF, la IP se busca en ella.', 'Lista', '',
            lista='vrf', ancho=12),
    Columna('MAC', 'mac', 'Escrita de cualquier forma. Es lo que reconoce al equipo: las aleatorias (las de los '
            'móviles) no cuentan. Lleva la IP, la MAC o las dos.', 'MAC', '00-00-5E-00-53-10', ancho=19),
    Columna('Nombre', 'nombre', 'Hostname, DNS o NetBIOS, como lo da la herramienta.', ejemplo='impresora-planta2',
            ancho=22),
    Columna('Sistema operativo', 'sistema_detectado', 'Tal cual lo da la herramienta.', ejemplo='Linux 6.1', ancho=20),
    Columna('Fabricante', 'fabricante_detectado', 'Tal cual lo da la herramienta (vacía: se saca de la MAC).',
            ejemplo='Acme', ancho=16),
    Columna('Modelo', 'modelo_detectado', 'Tal cual lo da la herramienta.', ejemplo='IMP-4000', ancho=18),
    Columna('Nº de serie', 'num_serie', 'Sirve para proponer la máquina a la que asociarlo.', ejemplo='SERIE-0042',
            ancho=16),
    COMENTARIOS,
    # lo que ponen el descubrimiento y la revisión (sale al exportar la lista): aquí no se lee, pero el Excel de
    # todo el inventario (importa_global) lo carga tal cual, para no perder de dónde salió cada máquina
    _del_descubrimiento('Fuente', 'fuente', 'Qué lo descubrió la última vez que se vio, como sale al exportar la '
                        'lista.', ancho=20),
    _del_descubrimiento('Visto por', 'visto_por', 'El switch o el router de cuya tabla sale (su nombre).'),
    _del_descubrimiento('Primera vez visto', 'primera_vez', formato=CON_HORA),
    _del_descubrimiento('Última vez visto', 'ultima_vez', formato=CON_HORA),
    _del_descubrimiento('Estado', 'estado', 'Pendiente, Dado de alta, Asociado o Ignorado.', ancho=13),
    _del_descubrimiento('Motivo (si se ignora)', 'motivo', ancho=24),
    _del_descubrimiento('Máquina', 'maquina', 'La creada o asociada al revisarlo (su nombre).', ancho=18),
    _del_descubrimiento('Revisado por', 'revisado_por', 'La cuenta que lo revisó.'),
    _del_descubrimiento('Revisado el', 'revisado', formato=CON_HORA),
)


# ------------------------------------------------------------------------------------------------ software
SOFTWARE = (
    Columna('Nombre', 'nombre', 'Nombre del software, sin la versión. Con la versión, sirve para saber si ya está en el '
            'catálogo.', ejemplo='Tomcat', obligatoria=True, ancho=22),
    Columna('Versión', 'version', 'Vacía si no se distingue la versión.', ejemplo='9.0.85', ancho=12),
    replace(FABRICANTE, ejemplo='Apache'),
    fecha('Fin de soporte', 'fin_soporte', 'Cuando el fabricante deja de darle soporte.', ejemplo='31/03/2027'),
    Columna('Licencia', 'licencia', 'Si es de pago: la licencia que lo cubre, por su producto; si hay varias de ese '
            'producto, «Producto · nº de contrato» (solo el producto: la que no tiene contrato). Tiene que existir '
            '(Licencias, o la hoja Licencias de este mismo fichero).', 'Lista', 'Suite ofimática E3', lista='licencia',
            ancho=22),
    ETIQUETAS, COMENTARIOS,
)

# a quién o a qué está asignada cada licencia y durante qué periodo (la licencia, por su producto y su contrato)
ASIGNACIONES_LICENCIAS = (
    Columna('Licencia (producto)', 'licencia', 'El producto de la licencia; tiene que existir (o venir en la hoja '
            'Licencias de este mismo fichero). Si hay varias de ese producto, su nº de contrato en la columna de al '
            'lado (vacía: la que no tiene contrato).', 'Lista (se puede escribir otro)', 'Suite ofimática E3',
            obligatoria=True, lista='producto_licencia', abierta=True, ancho=24),
    Columna('Licencia (nº de contrato o referencia)', 'licencia_contrato', 'Solo si hay varias licencias de ese '
            'producto: el nº de contrato o la referencia de la que es.', ejemplo='EXP-2026-0001', ancho=20),
    Columna('Persona', 'contacto', 'Login de la persona que la tiene (sin login, su nombre); tiene que existir en '
            'Personas. Una persona o una máquina, no las dos.', 'Login', 'lucia.pruebas', ancho=18),
    Columna('Máquina', 'maquina', 'Nombre de la máquina que la tiene; tiene que existir (o venir en este mismo '
            'fichero). Una persona o una máquina, no las dos.', ejemplo='OFICINAPC042', ancho=20),
    fecha('Desde', 'desde', 'Vacía: hoy.', ejemplo='15/01/2026'),
    fecha('Hasta', 'hasta', 'El día en que deja de tenerla. Vacía: la sigue teniendo (ocupa un puesto). Con Hasta, '
          'la licencia, la persona o máquina y Desde dicen si ya está; sin ella, si la tiene ahora.', ejemplo=''),
    Columna('Notas', 'notas', 'Nota corta.', ancho=24),
    COMENTARIOS,
)

# dónde está cada aplicación; la aplicación, la máquina, el entorno y la función (sin mayúsculas) dicen si ya está
DESPLIEGUES = (
    Columna('Aplicación', 'aplicacion', 'Nombre de la aplicación; tiene que existir (o venir en la hoja Aplicaciones '
            'de este mismo fichero).', 'Lista (se puede escribir otro)', 'WIKI', obligatoria=True,
            lista='objetos:aplicaciones.Aplicacion', abierta=True, ancho=20),
    Columna('Máquina', 'maquina', 'Nombre de la máquina; tiene que existir (o venir en este mismo fichero).',
            ejemplo='srv-web', obligatoria=True, ancho=20),
    Columna('Entorno', 'entorno', 'Vacía = Producción.', 'Lista', 'Producción',
            lista='opciones:aplicaciones.Despliegue.entorno', ancho=14),
    Columna('Función', 'funcion', 'El papel de esa máquina en la aplicación, en texto libre (Frontal web, Base de '
            'datos...). Con la aplicación, la máquina y el entorno, sirve para saber si ya está en el inventario.',
            ejemplo='Frontal web', ancho=18),
    Columna('Sobre', 'sobre', 'El software sobre el que corre en esa máquina, como se ve en la web (nombre y versión). '
            'Tiene que estar en el catálogo (Aplicaciones → Software) o venir en la hoja Software de este mismo '
            'fichero.', 'Lista (se puede escribir otro)', 'Tomcat 9.0.85', lista='objetos:aplicaciones.Software',
            abierta=True, ancho=20),
    Columna('Puerto', 'puerto', 'De 1 a 65535.', 'Número entero', '443', ancho=9),
    Columna('Notas', 'notas', 'Nota corta.', ancho=24),
    COMENTARIOS,
)

# lo que dan los scripts de inventario: máquina, software y versión (lo que no está en el catálogo, se crea)
SOFTWARE_INSTALADO = (
    Columna('Máquina', 'maquina', 'Nombre de la máquina; tiene que existir.', ejemplo='srv-web', obligatoria=True,
            ancho=20),
    Columna('Software', 'software', 'Nombre del software, sin la versión. Si no está en el catálogo (Aplicaciones → '
            'Software), se crea.', ejemplo='Tomcat', obligatoria=True, ancho=22),
    Columna('Versión', 'version', 'La del software instalado.', ejemplo='9.0.85', ancho=12),
    fecha('Desde', 'desde', 'Vacía: hoy.', ejemplo='15/01/2026'),
    COMENTARIOS,
)


# ------------------------------------------------------------------------------------------------ todas (primero las máquinas)
PLANTILLAS = (
    perifericos('monitores', 'Monitores', 'Monitores', 'monitor', PERIFERICO_ID + PERIFERICO_FIN,
                'Monitores, con la persona que los usa.'),
    perifericos('camaras', 'Cámaras', 'Cámaras', 'camara', PERIFERICO_ID + PERIFERICO_FIN, 'Cámaras web y de sala.'),
    perifericos('microfonos', 'Micrófonos', 'Micrófonos', 'microfono', PERIFERICO_ID + PERIFERICO_FIN, 'Micrófonos.'),
    perifericos('otros-perifericos', 'Otros periféricos', 'Otros', 'otro', PERIFERICO_ID + PERIFERICO_FIN,
                'Cualquier otro periférico (auriculares, bases de conexión...): di qué es en Modelo o Comentarios.'),
    Plantilla('personas', 'Personas', 'Personas', 'Personas', 'personas.Contacto',
              'Las personas de la organización o de fuera, con su login, su código o su correo y sus grupos.',
              PERSONAS),
    Plantilla('aplicaciones', 'Aplicaciones', 'Aplicaciones', 'Aplicaciones', 'aplicaciones.Aplicacion',
              'Aplicaciones, con las máquinas donde están desplegadas y quién las usa.', APLICACIONES),
    Plantilla('licencias', 'Licencias', 'Licencias', 'Licencias', 'licencias.Licencia',
              'Licencias, suscripciones y servicios, con las personas y las máquinas que las tienen ahora.', LICENCIAS),
    # su hoja se importa después de las licencias, de los usuarios y de todas las máquinas (reglas.orden())
    Plantilla('asignaciones-de-licencias', 'Asignaciones de licencias', 'Licencias', 'Asignaciones',
              'licencias.AsignacionLicencia', 'A qué persona o máquina está asignada cada licencia, desde cuándo y '
              'hasta cuándo.', ASIGNACIONES_LICENCIAS),
    Plantilla('certificados', 'Certificados', 'Certificados', 'Certificados', 'certificados.Certificado',
              'Certificados (sobre todo SSL), con las máquinas donde están instalados.', CERTIFICADOS),
    # las IPs no tienen opción propia en el menú: se ven por segmentos
    Plantilla('direcciones-ip', 'Direcciones IP', 'IPs', '', 'red.DireccionIP',
              'Direcciones IP sueltas (las de las máquinas también se pueden poner en la plantilla de cada máquina), '
              'con su estado y su última respuesta: una «Candidata a liberar» llega con desde cuándo no responde.', IPS),
    # su hoja se importa después de las IPs y de las aplicaciones (reglas.orden())
    Plantilla('puertos-abiertos', 'Puertos abiertos', 'IPs', 'Puertos abiertos', 'red.PuertoAbierto',
              'Los puertos abiertos de cada IP (los rellena el escáner). Sin la columna Estado, el fichero es un '
              'resultado de escaneo: un puerto que ya está cuenta como visto otra vez (Última vez visto = ahora; si '
              'estaba Cerrado, vuelve a Nuevo con su aviso), su servicio se sustituye y la descripción, la aplicación '
              'y los comentarios solo se ponen si no tenía. Con la columna Estado, es una exportación de la lista: lo '
              'que ya está no se toca (ni su estado ni sus fechas). Lo nuevo entra siempre Nuevo, con su aviso de '
              'puerto nuevo; en una exportación, uno Cerrado es un error.', PUERTOS),
    # las de conexiones, después de las de las máquinas; la de los puertos, antes que las que los nombran
    # (importacion/orden.py)
    Plantilla('puertos', 'Puertos', 'Conexiones', 'Puertos de red', 'conexiones.PuertoRed',
              'Los puertos de los equipos de red que no tienen SNMP (los que lo tienen los rellena él).', PUERTOS_RED),
    Plantilla('tabla-de-macs', 'Tabla de MACs de switch', 'Conexiones', 'MACs vistas', 'conexiones.MacVista',
              'La tabla de MACs de un switch sin SNMP: qué MAC se ha visto en qué puerto y VLAN, y cuándo.',
              TABLA_DE_MACS),
    Plantilla('enlaces', 'Enlaces', 'Conexiones', 'Enlaces', 'conexiones.Enlace',
              'Los cables entre equipos que no los anuncian por LLDP/CDP (un cortafuegos, el router del operador).',
              ENLACES),
    # su hoja se importa la última (importacion/orden.py): las máquinas y las IPs que registra el mismo fichero ya
    # están
    Plantilla('resultado-de-escaneo', 'Resultado de escaneo', 'Descubrimiento', 'Equipos descubiertos',
              'descubrimiento.EquipoDescubierto',
              'Lo que encuentra una herramienta de escaneo de la red, una fila por equipo: entra en la cola de equipos '
              'descubiertos para revisarlo, como lo que ve el descubrimiento.', RESULTADO_ESCANEO),
    Plantilla('software', 'Software', 'Aplicaciones', 'Software', 'aplicaciones.Software',
              'El catálogo del software que se instala en las máquinas, con su versión y su fin de soporte.', SOFTWARE),
    # su hoja se importa después de las aplicaciones, de las máquinas y del catálogo del software (reglas.orden())
    Plantilla('despliegues', 'Despliegues', 'Aplicaciones', 'Despliegues (qué hay en cada servidor)',
              'aplicaciones.Despliegue', 'En qué máquina está cada aplicación, en qué entorno, con qué función y en '
              'qué puerto.', DESPLIEGUES),
    # sin opción propia en el menú (se ve en la ficha de cada software y de cada máquina); su hoja se importa después
    # de las de las máquinas y la del catálogo (reglas.orden())
    Plantilla('software-instalado', 'Software instalado', 'Todo el inventario', '', 'aplicaciones.SoftwareInstalado',
              'El software de cada máquina, del catálogo (por ejemplo, lo que sacan los scripts de inventario).',
              SOFTWARE_INSTALADO),
)

POR_CLAVE = {p.clave: p for p in PLANTILLAS}

# las máquinas que no tienen categoría (la web lo permite), con todas las columnas
SIN_CATEGORIA = Plantilla('sin-categoria', 'Máquinas sin categoría', 'Todo el inventario', '', 'maquinas.Maquina',
                          'Las máquinas que no tienen categoría.', SERVIDOR)

_FIJAS = []


def _hojas_de_categorias(nombres, ocupadas):
    """{nombre de la categoría: nombre de su hoja}. El de la categoría (hasta 31 caracteres, lo que admite Excel), si no
    es el de otra hoja (ocupadas, como las compara la lectura: valores.clave) ni el de otra categoría (que solo cambia
    en mayúsculas o tildes, o en lo que pasa de 31 caracteres: la primera por nombre se lo queda); si no, «Nombre
    (máquinas)» y, si también está, con un número. Dos hojas que se llaman igual no caben en un Excel: openpyxl cambia
    el nombre de la segunda («Accesos1») y el fichero ya no se puede importar."""
    from .valores import clave
    ocupadas, salida, despues = set(ocupadas), {}, []
    for nombre in nombres:
        if clave(nombre[:31]) in ocupadas:
            despues.append(nombre)
        else:
            salida[nombre] = nombre[:31]
            ocupadas.add(clave(nombre[:31]))
    for nombre in despues:
        hoja, n = f'{nombre[:19]} (máquinas)', 2
        while clave(hoja) in ocupadas:
            hoja, n = f'{nombre[:16]} (máquinas {n})', n + 1
        salida[nombre] = hoja
        ocupadas.add(clave(hoja))
    return salida


def de_categorias(fijas=()):
    """Una plantilla por categoría de máquina, con las columnas de su tipo; salen del catálogo de cada organización.
    Su hoja, la de _hojas_de_categorias(), sin el nombre de ninguna otra plantilla (fijas: las automáticas)."""
    from maquinas.models import SECCIONES
    from nucleo.peticion import categorias

    from .valores import clave
    lista = categorias()
    hojas = _hojas_de_categorias([c.nombre for c in lista],
                                 {clave(p.hoja) for p in (*PLANTILLAS, *fijas, SIN_CATEGORIA)})
    claves, salida = set(), []
    for c in lista:
        hoja = hojas[c.nombre]
        codigo = f'categoria-{slugify(c.nombre) or c.pk}'
        codigo = codigo if codigo not in claves else f'{codigo}-{c.pk}'
        claves.add(codigo)
        salida.append(Plantilla(codigo, hoja, SECCIONES[c.tipo], c.nombre, 'maquinas.Maquina',
                                c.descripcion or f'Una fila por cada máquina de la categoría {c.nombre}.',
                                COLUMNAS_POR_TIPO[c.tipo], {'categoria': c.nombre}))
    return [*salida, SIN_CATEGORIA]


def todas():
    """Las escritas a mano, las de las categorías de máquina y las automáticas (una por cada página que no tiene la
    suya), en el orden del menú. Se calculan una vez por petición (las piden el botón Importar, Exportar...)."""
    from nucleo.peticion import una_vez
    return list(una_vez('plantillas', _todas))


def se_importa(modelo):
    """¿La tabla (app.Modelo o la clase) tiene plantilla? Las que dicen NO_SE_IMPORTA = True solo se exportan; la VRF,
    solo con «Usa VRF» en Ajustes."""
    from django.apps import apps

    from nucleo.ajustes import usa_vrf
    modelo = apps.get_model(modelo) if isinstance(modelo, str) else modelo
    if getattr(modelo, 'NO_SE_IMPORTA', False):
        return False
    return modelo._meta.label != 'red.VRF' or usa_vrf()


def _de_su_modelo(p):
    """La plantilla con lo que dice su modelo ahora: los nombres antiguos de la hoja de una automática (HOJAS_ANTES)."""
    from django.apps import apps
    antes = tuple(getattr(apps.get_model(p.modelo), 'HOJAS_ANTES', ()) or ())
    return replace(p, antes=antes) if p.formulario is not None and antes != p.antes else p


def _todas():
    from nucleo.menu import secciones

    if not _FIJAS:
        from .automaticas import automaticas
        # de una vez y no con extend: dos peticiones a la vez (el servidor con hilos) la llenaban dos veces y cada
        # plantilla salía repetida en Importar
        _FIJAS[:] = [*PLANTILLAS, *automaticas(PLANTILLAS, otras=['maquinas.Maquina'])]
    menu = secciones()
    orden = {(s, texto): (i, j) for i, (s, _, entradas) in enumerate(menu) for j, (texto, *_) in enumerate(entradas)}
    secciones_menu = {s: i for i, (s, _, _) in enumerate(menu)}
    from .automaticas import campos_por_tabla, columnas_extra
    # lo del modelo se mira en cada petición (no se guarda en _FIJAS): «Usa VRF» cambia desde Ajustes
    lista = [_de_su_modelo(p) for p in [*_FIJAS, *de_categorias(_FIJAS)] if se_importa(p.modelo)]
    # los campos personalizados de cada una (se definen desde la aplicación: no se guardan en _FIJAS)
    campos = campos_por_tabla()
    if campos:
        lista = [replace(p, columnas=(*p.columnas, *extra)) if (extra := columnas_extra(p, campos)) else p for p in lista]
    posicion = {id(p): n for n, p in enumerate(lista)}
    lista.sort(key=lambda p: (*orden.get((p.seccion, p.menu), (secciones_menu.get(p.seccion, len(menu)), 999)),
                              posicion[id(p)]))
    return lista


def por_clave(clave):
    return next((p for p in todas() if p.clave == clave), None)


def secciones():
    """[(sección, [plantillas])] en el orden del menú."""
    salida = []
    for p in todas():
        if not salida or salida[-1][0] != p.seccion:
            salida.append((p.seccion, []))
        salida[-1][1].append(p)
    return salida
