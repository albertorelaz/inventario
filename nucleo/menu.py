"""
Menú por secciones. Cada opción: (texto, nombre de la URL,
filtros, icono, permiso necesario, clave). El permiso puede ser también 'staff' (la marca «Es staff»), 'importar'
(poder dar de alta alguna tabla que se importa) o 'auditoria' (poder importar el software de una auditoría). La
opción marcada es la que mejor encaja con la página (misma dirección y los mismos filtros); en las fichas, la de su
tipo de objeto (clave), o la que diga el propio objeto (clave_menu(): un segmento, sus pestañas y sus IPs marcan su
segmento).
Algunas opciones despliegan debajo una lista sacada de la base de datos (HIJOS: los segmentos, bajo "Segmentos"),
que se puede plegar; el navegador recuerda si se plegó. Las secciones de máquinas (de usuario, servidores,
comunicaciones y seguridad y dispositivos) salen de las categorías de máquina: una opción por categoría; la de
periféricos, del catálogo de los tipos de periférico: una opción por tipo (secciones()).
"""
from urllib.parse import parse_qsl, urlencode

from django.db.models import F
from django.urls import reverse

from . import iconos
from .peticion import categorias, tipos_de_periferico, una_vez

MAQUINAS = 'maquinas:maquina_lista'
PERIFERICOS = 'perifericos:periferico_lista'


class Categorias:
    """Las opciones de una sección que salen de las categorías de máquina de un tipo: una por categoría, por nombre,
    con el icono que llevan sus máquinas (las categorías las define cada organización en su catálogo)."""

    def __init__(self, tipo):
        self.tipo = tipo

    def opciones(self):
        return [(c.nombre, MAQUINAS, urlencode({'categoria_nombre': c.nombre}), iconos.de_categoria(c, 'fisica'),
                 'maquinas.view_maquina', None)
                for c in categorias() if c.tipo == self.tipo]


class TiposDePeriferico:
    """La sección «Periféricos»: una opción por cada tipo del catálogo que va «En el menú», en su orden, con su plural
    y su icono, y detrás todos los periféricos (los tipos los define cada organización en su catálogo)."""

    def opciones(self):
        return [*((t.plural(), PERIFERICOS, urlencode({'tipo': t.pk}), t.icono_visible(), 'perifericos.view_periferico',
                   f'perifericos.periferico.{t.pk}') for t in tipos_de_periferico() if t.en_menu),
                ('Todos los periféricos', PERIFERICOS, '', 'ti-list', 'perifericos.view_periferico',
                 'perifericos.periferico')]


MENU = [
    (None, 'ti-home', [
        ('Inicio', 'inicio', '', 'ti-home', None, 'inicio'),
    ]),
    # las IPs se recorren por segmentos (sus pestañas: Direcciones IP, Avisos...); las listas de IPs a revisar y de
    # candidatas a liberar están en Inicio
    ('IPs', 'ti-sitemap', [
        ('Segmentos', 'red:segmento_lista', '', 'ti-sitemap', 'red.view_segmento', 'red.segmento'),
        ('Conflictos de IP', 'escaner:conflictos', '', 'ti-alert-triangle', 'red.view_direccionip', 'escaner.conflictos'),
        ('Puertos abiertos', 'red:puertoabierto_lista', '', 'ti-plug', 'red.view_puertoabierto', 'red.puertoabierto'),
        ('Avisos del escáner', 'escaner:escaner', '', 'ti-radar', 'red.view_direccionip', 'escaner.escaner'),
    ]),
    # qué está enchufado a qué (lo rellena el SNMP)
    ('Conexiones', 'ti-topology-bus', [
        ('Puertos de red', 'conexiones:puertored_lista', '', 'ti-network', 'conexiones.view_puertored',
         'conexiones.puertored'),
        ('MACs vistas', 'conexiones:macvista_lista', '', 'ti-list-search', 'conexiones.view_macvista',
         'conexiones.macvista'),
        ('Enlaces', 'conexiones:enlace_lista', '', 'ti-arrows-left-right', 'conexiones.view_enlace',
         'conexiones.enlace'),
        # los cables que seguramente hay y no están apuntados (conexiones/sugerencias.py)
        ('Enlaces sugeridos', 'conexiones:sugerencias', '', 'ti-bulb', 'conexiones.view_enlace',
         'conexiones.sugerencias'),
        # el mapa (ubicaciones, segmentos y enlaces, por niveles) y los equipos con sus cables en detalle
        ('Mapa de red', 'conexiones:mapa', '', 'ti-map-2', 'conexiones.view_enlace', 'conexiones.mapa'),
        ('Vista de cables', 'conexiones:diagrama', '', 'ti-topology-complex', 'conexiones.view_enlace',
         'conexiones.diagrama'),
    ]),
    # lo que encuentra la red y no está en el inventario (las listas abren lo que falta por revisar: los equipos y las
    # webs de los puertos abiertos) y cómo entra la aplicación a leer los equipos
    ('Descubrimiento', 'ti-zoom-scan', [
        ('Equipos descubiertos', 'descubrimiento:equipodescubierto_lista', '', 'ti-zoom-question',
         'descubrimiento.view_equipodescubierto', 'descubrimiento.equipodescubierto'),
        ('Apps encontradas', 'descubrimiento:webencontrada_lista', '', 'ti-world-search',
         'descubrimiento.view_webencontrada', 'descubrimiento.webencontrada'),
        # los puertos abiertos con algo peligroso de tener abierto a la red (escaner/identificacion.py)
        ('Servicios expuestos', 'red:servicios_expuestos', '', 'ti-shield-exclamation', 'red.view_puertoabierto',
         'red.serviciosexpuestos'),
        ('Perfiles de acceso', 'descubrimiento:perfilacceso_lista', '', 'ti-key', 'descubrimiento.view_perfilacceso',
         'descubrimiento.perfilacceso'),
    ]),
    ('Máquinas de usuario', 'ti-device-desktop-analytics', Categorias('usuario')),
    ('Periféricos', 'ti-devices', TiposDePeriferico()),
    ('Personas', 'ti-users', [
        ('Personas', 'personas:contacto_lista', '', 'ti-user', 'personas.view_contacto', 'personas.contacto'),
        ('Grupos de personas', 'personas:grupocontactos_lista', '', 'ti-users-group', 'personas.view_grupocontactos',
         'personas.grupocontactos'),
        ('Préstamos', 'prestamos:prestamo_lista', '', 'ti-arrows-exchange', 'prestamos.view_prestamo',
         'prestamos.prestamo'),
        ('Por devolver', 'prestamos:prestamo_lista', 'estado=por_devolver', 'ti-clock', 'prestamos.view_prestamo', None),
        ('Vencidos', 'prestamos:prestamo_lista', 'estado=vencido', 'ti-clock-exclamation', 'prestamos.view_prestamo',
         None),
    ]),
    ('Servidores', 'ti-server', Categorias('servidor')),
    ('Aplicaciones', 'ti-apps', [
        ('Aplicaciones', 'aplicaciones:aplicacion_lista', '', 'ti-apps', 'aplicaciones.view_aplicacion', 'aplicaciones.aplicacion'),
        ('Despliegues (qué hay en cada servidor)', 'aplicaciones:despliegue_lista', '', 'ti-server-bolt',
         'aplicaciones.view_despliegue', 'aplicaciones.despliegue'),
        ('Software', 'aplicaciones:software_lista', '', 'ti-package', 'aplicaciones.view_software', 'aplicaciones.software'),
        ('Mapa de dependencias', 'aplicaciones:mapa', '', 'ti-affiliate', 'aplicaciones.view_aplicacion',
         'aplicaciones.mapa'),
    ]),
    ('Licencias', 'ti-license', [
        ('Licencias', 'licencias:licencia_lista', '', 'ti-license', 'licencias.view_licencia', 'licencias.licencia'),
        ('Asignaciones', 'licencias:asignacionlicencia_lista', '', 'ti-link',
         'licencias.view_asignacionlicencia', 'licencias.asignacionlicencia'),
        ('Por renovar', 'licencias:licencia_lista', 'situacion=renovar', 'ti-calendar-exclamation',
         'licencias.view_licencia', None),
    ]),
    ('Certificados', 'ti-certificate', [
        ('Certificados', 'certificados:certificado_lista', '', 'ti-certificate', 'certificados.view_certificado',
         'certificados.certificado'),
        ('Por renovar', 'certificados:certificado_lista', 'situacion=renovar', 'ti-calendar-exclamation',
         'certificados.view_certificado', None),
    ]),
    # los equipos de red y de seguridad (switches, routers, firewalls, wifi, WAF...), junto a los demás dispositivos
    ('Comunicaciones y seguridad', 'ti-router', Categorias('red')),
    ('Dispositivos', 'ti-devices-2', Categorias('dispositivo')),
    ('Todo el inventario', 'ti-list-details', [
        ('Equipos físicos', MAQUINAS, 'tipo=fisica', 'ti-device-desktop', 'maquinas.view_maquina', 'maquinas.maquina.fisica'),
        ('Máquinas virtuales', MAQUINAS, 'tipo=virtual', 'ti-box', 'maquinas.view_maquina', 'maquinas.maquina.virtual'),
        ('MACs', 'maquinas:mac_lista', '', 'ti-fingerprint', 'maquinas.view_mac', 'maquinas.mac'),
        ('Accesos', 'maquinas:acceso_lista', '', 'ti-plug-connected', 'maquinas.view_acceso', 'maquinas.acceso'),
        ('Líneas móviles', 'prestamos:lineamovil_lista', '', 'ti-device-sim', 'prestamos.view_lineamovil',
         'prestamos.lineamovil'),
        ('Clústeres', 'maquinas:cluster_lista', '', iconos.CLUSTER, 'maquinas.view_cluster', 'maquinas.cluster'),
        # cada clúster con sus hosts y las virtuales de cada host, en un diagrama
        ('Virtualización', 'maquinas:virtualizacion', '', 'ti-hierarchy-2', 'maquinas.view_maquina',
         'maquinas.virtualizacion'),
    ]),
    ('Catálogos', 'ti-books', [
        ('Categorías de máquina', 'maquinas:categoriamaquina_lista', '', 'ti-category', 'maquinas.view_categoriamaquina',
         'maquinas.categoriamaquina'),
        ('Tipos de periférico', 'perifericos:tipoperiferico_lista', '', 'ti-devices', 'perifericos.view_tipoperiferico',
         'perifericos.tipoperiferico'),
        ('Fabricantes', 'maquinas:fabricante_lista', '', 'ti-building-factory-2', 'maquinas.view_fabricante', 'maquinas.fabricante'),
        ('Proveedores', 'nucleo:proveedor_lista', '', 'ti-truck-delivery', 'nucleo.view_proveedor', 'nucleo.proveedor'),
        ('Modelos de equipo', 'maquinas:modelo_lista', '', 'ti-cpu', 'maquinas.view_modelo', 'maquinas.modelo'),
        ('Sistemas operativos', 'maquinas:sistemaoperativo_lista', '', 'ti-brand-windows', 'maquinas.view_sistemaoperativo', 'maquinas.sistemaoperativo'),
        ('Sedes', 'ubicaciones:sede_lista', '', 'ti-building', 'ubicaciones.view_sede', 'ubicaciones.sede'),
        ('Ubicaciones', 'ubicaciones:ubicacion_lista', '', 'ti-map-pin', 'ubicaciones.view_ubicacion', 'ubicaciones.ubicacion'),
        ('Tipos de ubicación', 'ubicaciones:tipoubicacion_lista', '', 'ti-category-2', 'ubicaciones.view_tipoubicacion',
         'ubicaciones.tipoubicacion'),
        ('Etiquetas', 'nucleo:etiqueta_lista', '', 'ti-tags', 'nucleo.view_etiqueta', 'nucleo.etiqueta'),
        ('Rangos y DHCP', 'red:rango_lista', '', 'ti-arrows-horizontal', 'red.view_rango', 'red.rango'),
        ('VRF', 'red:vrf_lista', '', 'ti-route', 'red.view_vrf', 'red.vrf'),
    ]),
    ('Administración', 'ti-settings', [
        ('Registro de cambios', 'nucleo:registro', '', 'ti-history', None, 'registro'),
        # quien puede dar de alta alguna tabla que se importa (importacion.permisos)
        ('Importar CSV o Excel', 'importacion:inicio', '', 'ti-table-import', 'importar', 'importacion'),
        # el software instalado de los servidores, del fichero de una auditoría (importacion/auditoria.py)
        ('Software de la auditoría', 'importacion:auditoria', '', 'ti-file-search', 'auditoria',
         'importacion.auditoria'),
        ('Usuarios y permisos', 'admin:index', '', 'ti-users', 'staff', 'admin'),
        ('Campos personalizados', 'nucleo:campopersonalizado_lista', '', 'ti-forms', 'nucleo.change_campopersonalizado',
         'nucleo.campopersonalizado'),
        ('Ajustes', 'nucleo:ajustes', '', 'ti-adjustments', 'nucleo.change_ajustes', 'ajustes'),
        # las máquinas pequeñas que leen los segmentos lejanos y se lo mandan a este servidor (sondas/)
        ('Sondas', 'sondas:lista', '', 'ti-access-point', 'sondas.view_sonda', 'sondas'),
        # lo que hay que mirar a mano en los datos (nucleo/registros.py)
        ('Comprobación de datos', 'nucleo:comprobacion', '', 'ti-list-check', 'nucleo.change_ajustes', 'comprobacion'),
    ]),
]


def secciones():
    """El menú con las opciones de las categorías y de los tipos de periférico ya sacadas de la base de datos (lo que
    tiene opciones()): [(sección, icono, opciones)]."""
    return [(titulo, icono, opciones.opciones() if hasattr(opciones, 'opciones') else opciones)
            for titulo, icono, opciones in MENU]


def _segmentos():
    """Los segmentos marcados «En el menú», para desplegarlos bajo "Segmentos": primero los de la tabla global,
    cada grupo por su red. La opción misma lleva a todos."""
    from red.models import Segmento
    return [{'texto': str(s.red), 'detalle': s.descripcion, 'url': s.get_absolute_url(), 'clave': s.clave_menu()}
            for s in Segmento.objects.filter(en_menu=True).order_by(F('vrf__nombre').asc(nulls_first=True), 'red')]


# opción del menú (nombre de su URL) -> lista que se despliega debajo de ella
HIJOS = {'red:segmento_lista': _segmentos}


def _encaje(ruta, filtros, request):
    """Cuánto se parece la página a una opción: -1 si no es; más alto, más concreta."""
    if ruta != request.path:
        return -1
    # con varias opciones marcadas en uno de sus filtros, la página no es la de esa opción
    from .filtros import un_valor
    if any(un_valor(request.GET, k) != v for k, v in filtros):
        return -1
    return len(filtros)


def _puede(usuario, permiso):
    if permiso == 'staff':
        return usuario.is_staff
    if permiso == 'importar':
        from importacion.permisos import puede_importar
        return puede_importar(usuario)
    if permiso == 'auditoria':
        from importacion.permisos import puede_auditar
        return puede_auditar(usuario)
    return not permiso or usuario.has_perm(permiso)


def contexto(request):
    usuario = getattr(request, 'user', None)
    if not usuario or not usuario.is_authenticated:
        return {}
    # una vez por petición: la tabla de las listas ({% render_table %}) vuelve a pasar por los procesadores de contexto
    return una_vez('menu', lambda: _menu(request, usuario))


def _menu(request, usuario):
    from .ajustes import usa_vrf
    sin_vrf = not usa_vrf()
    menu, mejor, url_mejor = [], -1, None
    for titulo, icono_seccion, opciones in secciones():
        entradas = []
        for texto, nombre, filtros, icono, permiso, clave in opciones:
            if not _puede(usuario, permiso) or (sin_vrf and nombre == 'red:vrf_lista'):
                continue
            ruta = reverse(nombre)
            pares = parse_qsl(filtros)
            url = ruta + (f'?{urlencode(pares)}' if pares else '')
            hijos = HIJOS[nombre]() if nombre in HIJOS else []
            # la página puede ser la de la opción o la de uno de sus hijos (la ficha de un segmento)
            for destino, ruta_destino, pares_destino in [(url, ruta, pares), *((h['url'], h['url'], []) for h in hijos)]:
                encaje = _encaje(ruta_destino, pares_destino, request)
                if encaje > mejor:
                    mejor, url_mejor = encaje, destino
            entradas.append({'texto': texto, 'url': url, 'icono': icono, 'clave': clave, 'hijos': hijos})
        if entradas:
            menu.append({'titulo': titulo, 'icono': icono_seccion, 'entradas': entradas})
    return {'menu': menu, 'menu_url_activa': url_mejor}
