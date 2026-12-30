"""
Lo que puede hacer en la base el escáner (el contenedor descubrimiento: manage.py descubrimiento, que lanza escaner,
puertos y escucha). Entra con su propia cuenta, «escaner», que crea docker/servidor/cuenta_bd.sh sin ningún permiso: es
root, va con la red del servidor y lee lo que le llega de la red, así que si cayera solo podría tocar lo suyo.

- Lee las tablas de las apps de LEE, menos las de NO_LEE: nada de cuentas, sesiones, contraseñas ni claves (ni
  cifradas), ni personas, licencias o préstamos.
- Escribe solo lo de ESCRIBE: en las tablas de lo que ve en la red (sus avisos, lo que ha visto, la cola de los equipos
  descubiertos, los puertos abiertos, cuándo ha pedido cada nombre nuevo de un puerto...) todo lo que hace falta; de
  las apps encontradas, solo lo que lee de cada web (su estado y su revisión son de quien las revisa); en las del
  inventario, solo las columnas que pone él (de una máquina, su estado y cuándo se vio; de Ajustes, cuándo fueron el
  último escaneo de puertos y el último amplio). De los puertos abiertos, también lo que ha identificado en cada uno
  (escaner/identificacion.py). De los informes de las sondas, lo que sale de apuntarlos (lo que traen lo guarda la
  web, y las huellas de sus tokens ni las lee).
- Del historial, añade lo de lo que escribe (las tablas de los cambios de esos modelos y la de los contextos); como la
  aplicación, no cambia ni borra nada de lo que ya está.

Los permisos los da la aplicación, que es la dueña de las tablas, al acabar cada migrate (apps.py: post_migrate), así
que una tabla nueva sale ya con los suyos. Si la cuenta no existe (en el PC sin Docker, en las pruebas), no hace nada.
Lo comprueban escaner/tests_cuenta.py (las pruebas del escáner otra vez, con cada consulta suya como «escaner») y
nucleo/tests_cuentas_bd.py.
"""
from django.apps import apps
from django.db import DEFAULT_DB_ALIAS, connections, transaction

ESCANER = 'escaner'

# las apps de lo que lee (lo de la red y del inventario de equipos, Ajustes, las sondas y sus informes, y el historial
# de todo eso)
LEE = ('aplicaciones', 'certificados', 'conexiones', 'contenttypes', 'descubrimiento', 'escaner', 'maquinas', 'nucleo',
       'pghistory', 'red', 'sondas', 'ubicaciones')
# y lo que no, aunque sea de esas: las claves (cifradas, pero claves), lo de las cuentas, las huellas de los tokens de
# las sondas y la lectura por Redfish de la gestión remota de los servidores (con qué perfil y a qué certificado van
# sus credenciales: no lo usa y, si cayera, no sabría adónde las manda el contenedor lecturas)
NO_LEE = ('descubrimiento.PerfilAcceso', 'descubrimiento.GestionRedfish', 'nucleo.Dominio', 'nucleo.PreferenciaLista',
          'nucleo.Nota', 'sondas.TokenSonda')

# lo que escribe: (modelo, lo que puede en toda la tabla, las columnas que puede cambiar). Lo ha sacado de las pruebas
# (cada consulta de escaner/motor.py, puertos.py, escucha.py y sondas/aplica.py) y lo comprueba escaner/tests_cuenta.py
ESCRIBE = (
    ('escaner.Aviso', ('INSERT', 'UPDATE'), ()),
    ('escaner.Avistamiento', ('INSERT', 'UPDATE'), ()),
    ('escaner.EstadoSegmento', ('INSERT', 'UPDATE'), ()),
    ('escaner.IPEnConflicto', ('INSERT', 'UPDATE', 'DELETE'), ()),
    ('descubrimiento.EquipoDescubierto', ('INSERT', 'UPDATE'), ()),
    ('descubrimiento.WebEncontrada', ('INSERT',),          # lo leído (escaner/webs.py: apunta), no el estado
     ('esquema', 'codigo', 'url', 'titulo', 'servidor', 'tipo', 'redirige_a', 'certificado', 'huella', 'error',
      'leida', 'ultima_vez', 'modificado',
      # qué es (escaner/clasificacion.py) y su máquina, si es la gestión remota de un servidor
      # (descubrimiento/gestion.py)
      'pistas', 'certificado_visto', 'lectura_gestion', 'cifrado_debil', 'categoria', 'producto', 'confianza',
      'identificadores', 'clasificada', 'maquina_gestionada', 'gestion', 'gestion_motivo', 'gestion_por',
      'gestion_el')),
    # cuándo se pidió cada nombre nuevo de un puerto (escaner/nombres.py: apunta_probados)
    ('descubrimiento.NombresProbados', ('INSERT', 'UPDATE'), ()),
    ('red.PuertoAbierto', ('INSERT', 'UPDATE'), ()),
    ('maquinas.Acceso', ('INSERT',), ()),
    ('red.DireccionIP', ('INSERT',),
     ('estado', 'ultima_respuesta', 'visto_por', 'mac_vista', 'maquina', 'nombre_dns', 'modificado')),
    ('maquinas.Maquina', (), ('estado', 'visto_por_ultima_vez', 'ip_principal', 'modificado')),
    ('certificados.Certificado', ('INSERT',), ('huella', 'retirado', 'modificado')),
    ('certificados.Certificado_maquinas', ('INSERT',), ()),
    ('nucleo.Ajustes', (), ('ultimo_escaneo_puertos', 'ultimo_escaneo_amplio')),
    # de los informes de las sondas, lo que sale de apuntarlos (sondas/aplica.py); lo que traen lo pone la web
    ('sondas.ReporteSonda', (), ('estado', 'procesado', 'descartados', 'errores', 'resumen')),
)


def _modelo(etiqueta):
    """El modelo de una etiqueta «app.Modelo» (o «app.Modelo_campo», la tabla de un ManyToMany)."""
    app, nombre = etiqueta.split('.')
    return apps.get_app_config(app).get_model(nombre)


def _eventos(modelo):
    """Las tablas del historial (pghistory) de un modelo."""
    from pghistory.models import Event
    return [m for m in apps.get_models() if issubclass(m, Event) and getattr(m, 'pgh_tracked_model', None) is modelo]


def permisos():
    """{tabla: (lo que puede en toda la tabla, columnas que puede cambiar)}: lo que puede hacer el escáner en cada
    tabla de la aplicación (las que no salen, nada)."""
    no_lee = set()
    for etiqueta in NO_LEE:
        no_lee.update(m._meta.db_table for m in (_modelo(etiqueta), *_eventos(_modelo(etiqueta))))
    salen = {}
    for modelo in apps.get_models(include_auto_created=True):
        tabla = modelo._meta.db_table
        if modelo._meta.app_label in LEE and modelo._meta.managed and not modelo._meta.proxy and tabla not in no_lee:
            salen[tabla] = ({'SELECT'}, set())
    for etiqueta, tabla_entera, columnas in ESCRIBE:
        modelo = _modelo(etiqueta)
        privilegios, cols = salen[modelo._meta.db_table]
        privilegios.update(tabla_entera)
        cols.update(modelo._meta.get_field(c).column for c in columnas)
        for evento in _eventos(modelo):
            salen[evento._meta.db_table][0].add('INSERT')
    from pghistory.models import Context
    salen[Context._meta.db_table][1].update({'metadata', 'updated_at'})
    salen[Context._meta.db_table][0].add('INSERT')
    return {t: (tuple(sorted(p)), tuple(sorted(c))) for t, (p, c) in salen.items()}


def da_permisos(using=DEFAULT_DB_ALIAS):
    """Le pone al escáner sus permisos en las tablas de las que es dueña la cuenta con la que se entra (las demás, las
    del historial cuando son de «historial», se quedan con los que tenían: cuenta_bd.sh --para-migrar se las devuelve
    a la aplicación antes de migrar). Primero le quita todo y luego le da lo suyo, en una transacción. False si la
    cuenta del escáner no existe."""
    conexion = connections[using]
    with transaction.atomic(using=using), conexion.cursor() as cursor:
        cursor.execute('SELECT 1 FROM pg_roles WHERE rolname = %s', [ESCANER])
        if cursor.fetchone() is None:
            return False
        cursor.execute("""SELECT c.relname FROM pg_class c
                           WHERE c.relnamespace = 'public'::regnamespace AND c.relkind IN ('r', 'p', 'v', 'm')
                             AND c.relowner = (SELECT oid FROM pg_roles WHERE rolname = current_user)""")
        mias = {fila[0] for fila in cursor.fetchall()}
        nombre = conexion.ops.quote_name
        quien = nombre(ESCANER)
        cuales = permisos()
        for tabla in sorted(mias):
            cursor.execute(f'REVOKE ALL ON TABLE {nombre(tabla)} FROM {quien}')
            if tabla not in cuales:
                continue
            tabla_entera, columnas = cuales[tabla]
            if tabla_entera:
                cursor.execute(f'GRANT {", ".join(tabla_entera)} ON TABLE {nombre(tabla)} TO {quien}')
            if columnas:
                cursor.execute(f'GRANT UPDATE ({", ".join(nombre(c) for c in columnas)}) ON TABLE {nombre(tabla)} '
                               f'TO {quien}')
    return True


def al_migrar(sender, using=DEFAULT_DB_ALIAS, **kwargs):
    """post_migrate (apps.py): los permisos del escáner, al día con las tablas que acaban de quedar."""
    if connections[using].vendor == 'postgresql':
        da_permisos(using)
