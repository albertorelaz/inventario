"""
Los ficheros de la exportación a Nagios: los .cfg (de 00 a 05), el LEEME.txt y el .zip con todo en la carpeta
«inventario». Los textos del inventario pasan por escapa al escribirlos; los nombres de los objetos y las órdenes ya
vienen listos de inventario.py. Los .cfg no llevan fecha (el LEEME.txt, sí) y salen siempre en el mismo orden: dos
exportaciones se comparan con «diff -r -x LEEME.txt».
"""
import io
import zipfile

from red.models import EstadoIP

from . import escapa
from .eleccion import COMPROBACIONES
from .tablas import (AVISO_CERTIFICADO, AVISO_CERTIFICADO_AUTO, COMANDOS, CONTACTOS, LARGO_ALIAS, LARGO_NOTAS,
                     LARGO_VISIBLE, MAX_LINEAS, ORDENES_CON_TLS, PLANTILLA_CERTIFICADO, PLANTILLA_EQUIPO,
                     PLANTILLA_PUESTO, PLANTILLA_SERVICIO, PLANTILLA_SNMP, PLANTILLAS, PREFIJO, PUERTOS_TCP,
                     PUERTOS_UDP)

CARPETA = 'inventario'
LEEME = 'LEEME.txt'
# los paquetes de Debian y Ubuntu con los plugins y lo que usan: snmpget (check_snmp) y nslookup (check_dns), que
# monitoring-plugins-standard solo recomienda
PAQUETES = 'monitoring-plugins-basic monitoring-plugins-standard snmp bind9-dnsutils'
# la comprobación, como el usuario con el que corre Nagios: también sale si no puede leer algún fichero
COMPROBAR = 'sudo -u nagios nagios4 -v /etc/nagios4/nagios.cfg'
# los .cfg, en su orden, y qué lleva cada uno (la cabecera del fichero y el LEEME.txt)
FICHEROS = (
    ('00-plantillas.cfg', 'las plantillas, el periodo y el grupo de contactos'),
    ('01-comandos.cfg', 'las órdenes de comprobación'),
    ('02-grupos-de-equipos.cfg', 'los grupos de equipos (hostgroups)'),
    ('03-equipos.cfg', 'los equipos (hosts): las máquinas y las webs'),
    ('04-servicios.cfg', 'lo que se comprueba de cada equipo y de cada web'),
    ('05-grupos-de-servicios.cfg', 'los grupos de servicios (servicegroups)'),
)

# «Lo que no va» del LEEME.txt, en su orden: (de dónde, clave, título, aclaración). Las de Exportacion.fuera, con su
# lista; las de Exportacion.cuentas, solo el número
FUERA = (
    ('fuera', 'averiadas', 'Máquinas averiadas', ''),
    ('fuera', 'excluidas', 'Máquinas marcadas como «Excluir del descubrimiento»', ''),
    ('fuera', 'sin_principal', 'Máquinas con IPs pero sin IP principal', 'ponle una en su ficha'),
    ('cuentas', 'sin_ip', 'Máquinas sin ninguna IP', ''),
    ('fuera', 'urls', 'URL que no se vigilan', ''),
    ('fuera', 'certificados', 'Certificados que no se pueden comprobar', ''),
    ('fuera', 'perfiles', 'Perfiles SNMP que no se pueden usar', ''),
    ('cuentas', 'udp', 'Puertos UDP que no se vigilan', 'los que no son ni DNS ni NTP'),
    ('fuera', 'despliegues_udp', 'Puertos de despliegues que suelen ir por UDP',
     'no se vigilan hasta que el escáner los vea abiertos por TCP'),
    ('cuentas', 'certificados_otros', 'Certificados de cliente, de firma y otros', 'no los sirve ningún equipo'),
)
# lo quitado en «Elegir qué va a Nagios» (Exportacion.elegido), en su orden: (clave, uno, varios). Solo cuántos
ELEGIDO = (('maquinas', 'máquina', 'máquinas'), ('puertos', 'puerto', 'puertos'),
           ('urls', 'URL de una aplicación', 'URL de aplicaciones'), ('certificados', 'certificado', 'certificados'))
VENTANA = '«Elegir qué va a Nagios» (Ajustes → Exportar a Nagios)'
# cómo se llama SNMP en Exportacion.elegido['comprobaciones'] (si está quitado en la ventana)
SNMP = dict(COMPROBACIONES)['nagios_snmp']
# «Revisa»: (clave de Exportacion.revisa, título, aclaración)
REVISA = (
    ('apagadas', 'Máquinas que el escáner da por apagadas', 'saldrán caídas hasta que respondan'),
    ('dhcp_sin_nombre', 'Con IP dinámica y sin nombre', 'se usa la IP, que puede cambiar'),
    ('ip_repetida', 'La misma IP en más de un equipo', 'en VRF distintas'),
    ('ip_principal_rara', f'IP principal «{EstadoIP.CANDIDATA.label}» o «{EstadoIP.CONFLICTO.label}»', ''),
    ('tcp_sin_puerto', 'Solo responden a puertos TCP, pero no se sabe a cuál', 'van con ping'),
    ('dns_sin_nombre', 'Servidores DNS sin un nombre que preguntarles', 'su 53 va solo por UDP y no se vigila sin él'),
    ('snmp_falla', 'La última lectura SNMP del inventario falló', ''),
    ('snmp_por_confirmar', 'Sin SNMP porque ha cambiado adónde se leen y no lo ha confirmado la administración',
     'se confirma en Lecturas SNMP, «Destinos por confirmar»'),
    ('ciclos', 'Padres quitados para no hacer un ciclo', ''),
)


def define(tipo, directivas):
    """Un objeto de Nagios: «define tipo {», una línea por directiva ((directiva, valor); sin las que no tienen valor)
    y «}»."""
    lineas = [escapa.linea(directiva, valor) for directiva, valor in directivas if valor not in (None, '')]
    return '\n'.join([f'define {tipo} {{', *lineas, '}'])


def _fichero(que, partes):
    """Un .cfg: la cabecera y, detrás, cada parte (comentarios u objetos) separada por una línea en blanco."""
    cabecera = f'# Generado por el inventario: {que}.\n# No lo cambies a mano: cada exportación lo sustituye entero.'
    return '\n\n'.join([cabecera, *partes]) + '\n'


def _comandos(exportacion):
    if exportacion.macros:
        claves = ['# Las claves de SNMP no van aquí: son estas macros de resource.cfg (ver LEEME.txt).']
        claves += [f'#   $USER{m.numero}$: {escapa.comentario(m.que)}' for m in exportacion.macros]
    elif _sin_snmp(exportacion):
        claves = ['# No hace falta ninguna clave: SNMP está quitado en «Elegir qué va a Nagios».']
    else:
        claves = ['# No hace falta ninguna clave: ningún equipo tiene un perfil SNMP.']
    return ['\n'.join(claves), *(define('command', [('command_name', nombre), ('command_line', linea)])
                                 for nombre, linea in COMANDOS)]


def _grupo_de_equipos(g):
    return define('hostgroup', [('hostgroup_name', g.nombre), ('alias', escapa.texto(g.alias, LARGO_ALIAS)),
                                ('hostgroup_members', ','.join(g.miembros_grupos))])


def _equipo(e):
    # la comprobación de una máquina que no se ha visto por ping, con un puerto TCP (las webs ya la llevan en su
    # plantilla)
    por_tcp = e.maquina is not None and e.vivo_tcp is not None
    return define('host', [
        ('use', e.plantilla),
        ('host_name', e.nombre),
        ('display_name', escapa.texto(e.visible, LARGO_VISIBLE)),
        ('alias', escapa.texto(e.alias, LARGO_ALIAS)),
        ('address', escapa.direccion(e.direccion)),
        ('parents', ','.join(e.padres)),
        ('hostgroups', ','.join(e.grupos)),
        ('check_command', 'inv-vivo-tcp' if por_tcp else ''),
        # los puestos ya los tienen apagados en su plantilla
        ('notifications_enabled', '0' if not e.avisa and e.plantilla != PLANTILLA_PUESTO else ''),
        ('notes', escapa.texto(e.notas, LARGO_NOTAS)),
        ('notes_url', escapa.url_de_nota(e.url_notas)),
        ('action_url', escapa.url_de_nota(e.url_accion)),
        ('_PUERTO', '' if e.vivo_tcp is None else str(e.vivo_tcp)),
    ])


def _servicio(s):
    return define('service', [
        ('use', s.plantilla),
        ('host_name', s.equipo),
        ('service_description', s.descripcion),
        ('check_command', s.orden),
        ('servicegroups', ','.join(s.grupos)),
        ('notifications_enabled', '' if s.avisa else '0'),
        ('notes_url', escapa.url_de_nota(s.url_notas)),
    ])


def _grupo_de_servicios(g):
    return define('servicegroup', [('servicegroup_name', g.nombre), ('alias', escapa.texto(g.alias, LARGO_ALIAS))])


def ficheros(exportacion):
    """{nombre del .cfg: su texto}, en el orden de FICHEROS."""
    x = exportacion
    partes = (
        [define(tipo, directivas) for tipo, directivas in PLANTILLAS],
        _comandos(x),
        [_grupo_de_equipos(g) for g in sorted(x.grupos_de_equipos, key=lambda g: g.nombre)],
        [_equipo(e) for e in sorted(x.equipos, key=lambda e: e.nombre)],
        [_servicio(s) for s in sorted(x.servicios, key=lambda s: (s.equipo, s.descripcion))],
        [_grupo_de_servicios(g) for g in sorted(x.grupos_de_servicios, key=lambda g: g.nombre)],
    )
    return {nombre: _fichero(que, objetos) for (nombre, que), objetos in zip(FICHEROS, partes, strict=True)}


# ---------------------------------------------------------------------- el LEEME.txt
def _cuantos(n, uno, varios):
    return f'{n} {uno if n == 1 else varios}'


def _titulo(texto, raya='-'):
    return [texto, raya * len(texto)]


def _lista(titulo, aclaracion, lineas):
    """«Título (N): aclaración.» (o «Título (N):», sin aclaración) y una línea «  - …» por cada una, hasta MAX_LINEAS
    y «… y N más»."""
    n = len(lineas)
    salida = [f'{titulo} ({n}): {aclaracion}.' if aclaracion else f'{titulo} ({n}):',
              *(f'  - {escapa.plano(linea)}' for linea in lineas[:MAX_LINEAS])]
    if n > MAX_LINEAS:
        salida.append(f'  … y {n - MAX_LINEAS} más')
    return '\n'.join(salida)


def _plugin(comando):
    """El plugin de una orden (check_ssh...), con «con TLS» si lo lleva."""
    plugin = dict(COMANDOS)[comando].split()[0].rpartition('/')[2]
    return f'{plugin} con TLS' if comando in ORDENES_CON_TLS else plugin


def _que_lleva(x):
    de = {tipo: sum(1 for s in x.servicios if s.tipo == tipo) for tipo in ('puerto', 'url', 'certificado', 'snmp')}
    return [
        *_titulo('Qué lleva'),
        f'- {_cuantos(len(x.equipos), "equipo", "equipos")}: {_cuantos(x.cuantas_maquinas, "máquina", "máquinas")} y '
        f'{_cuantos(x.cuantas_webs, "web", "webs")}.',
        f'- {_cuantos(len(x.servicios), "servicio", "servicios")}: {_cuantos(de["puerto"], "puerto", "puertos")}, '
        f'{de["url"]} URL, {_cuantos(de["certificado"], "certificado", "certificados")} y {de["snmp"]} SNMP.',
        f'- {_cuantos(len(x.grupos_de_equipos), "grupo", "grupos")} de equipos y '
        f'{_cuantos(len(x.grupos_de_servicios), "grupo", "grupos")} de servicios.',
    ]


def _instalarlo(zip_):
    return [
        *_titulo('Instalarlo'),
        f'Si tu navegador le cambió el nombre al .zip al bajarlo, usa el que tenga en vez de {zip_}.',
        '',
        '1. Los plugins y las herramientas de SNMP y de DNS (check_dns usa nslookup):',
        f'     sudo apt install {PAQUETES}',
        f'2. Descomprímelo en /etc/nagios4/ (crea la carpeta /etc/nagios4/{CARPETA}, que pueden leer todos):',
        f'     sudo unzip {zip_} -d /etc/nagios4/',
        '3. Añade esta línea a /etc/nagios4/nagios.cfg:',
        f'     cfg_dir=/etc/nagios4/{CARPETA}',
        '4. Pon las claves en /etc/nagios4/resource.cfg (ver «Las claves», más abajo).',
        f'5. A cada contacto que tenga que recibir los avisos, ponle el grupo {CONTACTOS} (detrás de una coma si ya',
        '   tiene grupos):',
        f'     contactgroups           {CONTACTOS}',
        '6. Compruébalo como el usuario de Nagios (así también sale si no puede leer algún fichero): tiene que',
        '   acabar con «Total Warnings: 0» y «Total Errors: 0».',
        f'     {COMPROBAR}',
        '7. Recarga Nagios:',
        '     sudo systemctl reload nagios4',
        '',
        'En otras instalaciones, nagios en vez de nagios4 y /usr/local/nagios/etc en vez de /etc/nagios4.',
        '',
        'Con Naemon: descomprímelo en /etc/naemon/conf.d/ (Naemon lee entera esa carpeta), pon las claves en',
        '/etc/naemon/resource.cfg, compruébalo con «sudo -u naemon naemon -v /etc/naemon/naemon.cfg» y recárgalo',
        'con «sudo systemctl reload naemon». Para actualizarlo, los pasos de «Actualizarlo» con /etc/naemon/conf.d',
        'en vez de /etc/nagios4, esa comprobación y ese systemctl.',
    ]


def _sin_snmp(x):
    """¿Está SNMP quitado en la ventana? (entonces no hay macros, aunque haya perfiles SNMP)"""
    return SNMP in x.elegido.get('comprobaciones', ())


def _claves(x):
    if not x.macros and _sin_snmp(x):
        return [*_titulo('Las claves (resource.cfg)'),
                f'SNMP está quitado en {VENTANA}: no hace falta ninguna clave.']
    if not x.macros:
        return [*_titulo('Las claves (resource.cfg)'),
                'No hay ningún equipo con un perfil SNMP: no hace falta ninguna clave.']
    return [
        *_titulo('Las claves (resource.cfg)'),
        'Las claves de SNMP (y los usuarios de SNMP v3) no van en estos ficheros: las órdenes usan estas macros de',
        'resource.cfg, que pones tú.',
        '',
        *(f'  $USER{m.numero}$  {escapa.plano(m.que)}' for m in x.macros),
        '',
        f'- Una línea por macro, así: $USER{x.macros[0].numero}$=…',
        '- Lo que va en cada una es lo que se puso en ese perfil de acceso del inventario (el inventario nunca lo',
        '  enseña). Sin comillas simples y sin saltos de línea.',
        '- Que solo lo lea Nagios:',
        '    sudo chown root:nagios /etc/nagios4/resource.cfg && sudo chmod 640 /etc/nagios4/resource.cfg',
        '  Con Naemon:',
        '    sudo chown root:naemon /etc/naemon/resource.cfg && sudo chmod 640 /etc/naemon/resource.cfg',
        '  En otras instalaciones, de root y del grupo con el que corre Nagios, con 640.',
        '- Mientras se hace una comprobación SNMP, las claves van en la línea de órdenes de check_snmp: cualquier',
        '  usuario del servidor de Nagios puede verlas con ps. Mejor un servidor de Nagios sin otros usuarios, o',
        '  /proc montado con hidepid=invisible.',
        '- La $USER1$ (la carpeta de los plugins) ya está en el resource.cfg de serie.',
        '- Cada perfil SNMP tiene sus tres números fijos: no cambian aunque se borren o cambien otros perfiles. Si se',
        '  borra uno (o deja de ser SNMP), los suyos quedan libres y, cuando ya no quedan otros, los puede recibir un',
        '  perfil SNMP nuevo. Un número puede seguir igual y cambiar lo que va en él (un perfil que pasa de v2c a',
        '  v3). En cada actualización, mira si ha cambiado esta lista (sale en la cabecera de 01-comandos.cfg) y, si',
        '  es así, cambia resource.cfg antes de recargar Nagios.',
        '- AES-192 y AES-256 van con la variante «-C» de net-snmp, la misma con la que lee el inventario: si el',
        '  inventario lo lee, Nagios también.',
    ]


def de_plantilla(nombre, directiva):
    """El valor de una directiva en una plantilla de PLANTILLAS, o en la que usa (use) si no lo lleva."""
    plantillas = {dict(d).get('name'): dict(d) for _, d in PLANTILLAS}
    while directiva not in plantillas[nombre]:
        nombre = plantillas[nombre]['use']
    return plantillas[nombre][directiva]


def _cada(minutos):
    minutos = int(minutos)
    if minutos % 60:
        return f'cada {minutos} minutos'
    return 'cada hora' if minutos == 60 else f'cada {minutos // 60} horas'


# lo que se añade a algunos puertos en «Cómo se vigila cada cosa» (las mismas aclaraciones en docs/guia/nagios.md)
NOTA_DE_ORDEN = {
    'inv-http': ' (que conteste por HTTP: vale cualquier respuesta; lo que responde cada web lo miran sus URL)',
    'inv-https': ' (igual, con TLS)',
    'inv-ntp': ' (aviso con 0,5 s de diferencia y crítico con 1 s)',
}


def _como_se_vigila():
    aviso, critico = AVISO_CERTIFICADO
    aviso_auto, critico_auto = AVISO_CERTIFICADO_AUTO
    intentos = de_plantilla(PLANTILLA_EQUIPO, 'max_check_attempts')
    puestos = _cada(de_plantilla(PLANTILLA_PUESTO, 'check_interval'))
    lineas = [
        *_titulo('Cómo se vigila cada cosa'),
        f'- Los equipos: un ping {_cada(de_plantilla(PLANTILLA_EQUIPO, "check_interval"))}; caído tras {intentos} '
        'fallos seguidos. Las máquinas que el escáner no ha',
        '  visto por ping (solo por ARP o por sus puertos), con uno de sus puertos TCP abiertos, si se sabe alguno.',
        '  Avisan de caído y de recuperado, no de inalcanzable (lo que queda detrás de un equipo caído: ver «Padres»).',
        f'- Los PCs, portátiles, tablets, móviles y teléfonos IP: {puestos} y sin avisos.',
        '- Las webs: bien con 2xx y 3xx, aviso con 4xx y crítico con 5xx o si no contesta. De cada URL solo se usa lo',
        '  que va antes de «?», nunca el usuario y la contraseña. Si la URL lleva usuario (la web pide entrar), bien',
        '  también con 401, y crítico con cualquier otra respuesta. Las de aplicaciones que no están en producción,',
        '  sin avisos.',
        f'- Los certificados: aviso a {aviso} días de caducar y crítico a {critico} ({aviso_auto} y {critico_auto} si '
        f'se renuevan solos), {_cada(de_plantilla(PLANTILLA_CERTIFICADO, "check_interval"))}, con',
        '  check_tcp (solo la conexión TLS: vale en cualquier puerto). En cada máquina donde está instalado o, si no',
        '  está en ninguna, en la que lleva su nombre o en una web con su nombre: en el 443 o en el primero con TLS.',
        '- Los puertos, cada uno con su plugin:',
    ]
    con_tls = []
    for puerto, (etiqueta, comando) in sorted(PUERTOS_TCP.items()):
        if comando == 'inv-tcp-tls':
            con_tls.append(str(puerto))
        elif comando != 'inv-tcp':
            nota = (' (si se sabe el nombre del equipo; si no, check_tcp si está abierto por TCP)'
                    if puerto == 53 else NOTA_DE_ORDEN.get(comando, ''))
            lineas.append(f'    {puerto} {etiqueta}: {_plugin(comando)}{nota}')
    lineas += [f'    {puerto}/udp {etiqueta}: {_plugin(comando)}{NOTA_DE_ORDEN.get(comando, "") * (puerto != 53)}'
               for puerto, (etiqueta, comando) in sorted(PUERTOS_UDP.items())]
    lineas += [
        f'    {", ".join(con_tls[:-1])} y {con_tls[-1]}: check_tcp con TLS',
        '    Los demás: check_tcp (que acepte conexiones)',
        '  Los que llevan TLS piden el nombre de la máquina (SNI) si se sabe: el de su certificado o su nombre DNS.',
        '- Los puertos de los despliegues, por TCP. Los que suelen ir por UDP (RADIUS, syslog, IPsec...), solo si el',
        '  escáner los ha visto abiertos por TCP; el 123, con check_ntp_time.',
        f'- SNMP: que responda, {_cada(de_plantilla(PLANTILLA_SNMP, "check_interval"))}, y aviso si el equipo o su '
        'agente SNMP se ha reiniciado en la',
        '  última hora (en un servidor, también al reiniciar snmpd). El contador de tiempo encendido vuelve a cero',
        '  cada 497 días: ese día también avisa durante una hora.',
        f'- Lo demás (puertos y webs): {_cada(de_plantilla(PLANTILLA_SERVICIO, "check_interval"))}; crítico tras '
        f'{de_plantilla(PLANTILLA_SERVICIO, "max_check_attempts")} fallos seguidos.',
        f'- Los avisos van al grupo de contactos {CONTACTOS}.',
    ]
    return lineas


def _padres(x):
    servidor = escapa.plano(x.servidor)
    if x.padres_de_red == 'con-servidor':
        texto = ['Salen de los enlaces entre equipos y de dónde ve cada MAC un switch, desde el servidor de Nagios',
                 f'({servidor}): los equipos de red que tiene al lado van sin padres y cada uno de los demás cuelga',
                 'del que lo conecta con él (de todos, si hay varios caminos igual de cortos). Las máquinas virtuales',
                 'cuelgan de su anfitrión. Dos puntos de acceso con un enlace entre ellos (un radioenlace) cuentan',
                 'como equipos de red.']
    elif x.padres_de_red == 'no-conectado':
        texto = [f'No se sabe a qué equipo de red está conectado el servidor de Nagios ({servidor}): los equipos de',
                 'red van sin padres. Pon en el inventario el enlace con su switch.']
    else:
        texto = ['No se eligió el servidor de Nagios al exportar: los switches, routers, cortafuegos y radioenlaces',
                 '(dos puntos de acceso con un enlace entre ellos) van sin padres; los demás equipos cuelgan del',
                 'equipo de red con el que tienen un enlace o del switch que ve su MAC, y las máquinas virtuales, de',
                 'su anfitrión. Para que los equipos de red también los tengan, vuelve a exportar eligiéndolo.']
    if x.elegido.get('servidor'):
        texto += ['', f'El servidor de Nagios no va como equipo: está quitado en {VENTANA}. Los padres salen igual',
                  'desde él.']
    sin_camino = x.cuentas.get('red_sin_camino')
    if sin_camino:
        texto += ['', f'{_cuantos(sin_camino, "equipo", "equipos")} de red sin un camino conocido hasta el servidor '
                      f'de Nagios: {"va" if sin_camino == 1 else "van"} sin padres (o del anfitrión, si es virtual).']
    return [*_titulo('Padres'), *texto]


def _elegido(x):
    """Lo quitado en la ventana, solo cuántos (sin nombres): [] si nada."""
    lineas = [f'  - {_cuantos(x.elegido[clave], uno, varios)}.' for clave, uno, varios in ELEGIDO
              if x.elegido.get(clave)]
    if x.elegido.get('comprobaciones'):
        lineas.append(f'  - Sin comprobar: {", ".join(x.elegido["comprobaciones"])}.')
    if not lineas:
        return []
    return ['\n'.join([f'Quitado en {VENTANA}, para todas las descargas:', *lineas])]


def _lo_que_no_va(x):
    bloques = _elegido(x)
    for de, clave, titulo, aclaracion in FUERA:
        if de == 'cuentas' and x.cuentas.get(clave):
            que = f'{titulo} ({aclaracion})' if aclaracion else titulo
            bloques.append(f'{que}: {x.cuentas[clave]}.')
        elif de == 'fuera' and x.fuera.get(clave):
            bloques.append(_lista(titulo, aclaracion, x.fuera[clave]))
    return bloques


def nombre_del_zip(cuando):
    """Con la hora: dos exportaciones del mismo día no se llaman igual."""
    return f'nagios_{cuando:%Y%m%d-%H%M}.zip'


def leeme(exportacion, cuando):
    """El LEEME.txt: qué lleva, cómo instalarlo y actualizarlo, las claves que hay que poner, cómo se vigila cada cosa,
    los padres, lo que no va y lo que conviene revisar. Los apartados sin nada que decir no salen. Sin claves, sin
    errores de SNMP y sin URL con usuario o consulta."""
    x = exportacion
    zip_ = nombre_del_zip(cuando)
    desde = f' desde {escapa.plano(x.raiz)}' if x.raiz else ''
    apartados = [
        [*_titulo('Configuración de Nagios del inventario', '='),
         f'Exportada el {cuando:%d/%m/%Y} a las {cuando:%H:%M}{desde}.',
         f'Para Nagios Core 4 (vale también para Naemon). Todo lo que define empieza por «{PREFIJO}», para no chocar',
         'con lo que ya tengas en el servidor.',
         'Los textos del inventario (alias, notas y URL) no llevan nada que la shell interprete; aun así, si los usas',
         'en tus órdenes ($HOSTALIAS$, $HOSTNOTES$, $HOSTACTIONURL$...), ponlos entre comillas dobles.'],
        _que_lleva(x),
        [*_titulo('Ficheros'), *(f'- {nombre}: {que}.' for nombre, que in FICHEROS)],
        _instalarlo(zip_),
        _claves(x),
        _como_se_vigila(),
        _padres(x),
    ]
    fuera = _lo_que_no_va(x)
    if fuera:
        apartados.append([*_titulo('Lo que no va'), '\n\n'.join(fuera)])
    revisa = [_lista(titulo, aclaracion, x.revisa[clave]) for clave, titulo, aclaracion in REVISA
              if x.revisa.get(clave)]
    if revisa:
        apartados.append([*_titulo('Revisa'), '\n\n'.join(revisa)])
    apartados += [
        [*_titulo('Actualizarlo'),
         'Cada exportación sustituye la carpeta entera: no cambies estos ficheros a mano ni pongas otros en ella.',
         'Lo tuyo, en tus propios ficheros fuera de esta carpeta (por ejemplo en /etc/nagios4/conf.d), sin contar',
         'con los grupos de esta carpeta: uno que se queda sin nada desaparece.',
         '',
         'El nombre de un equipo solo cambia si cambia el de su máquina en el inventario o si aparece otra que se',
         'llama igual (sin tildes, en minúsculas y con guiones): entonces las dos llevan detrás su número («-12»).',
         'Un nombre con número es siempre de la misma máquina. Nagios guarda el estado, los comentarios y las',
         'paradas programadas por el nombre: en el diff, mira las líneas host_name y address.',
         '',
         'Todo en la misma terminal (la carpeta nueva queda en $d):',
         '1. Descomprime el .zip nuevo en una carpeta nueva, solo de root:',
         f'     d=$(sudo mktemp -d) && sudo unzip -q {zip_} -d "$d"',
         '2. Mira qué cambia (el LEEME.txt cambia siempre: lleva la fecha):',
         f'     sudo diff -r -x {LEEME} /etc/nagios4/{CARPETA} "$d/{CARPETA}"',
         '3. Si ha cambiado la lista de «Las claves» (en el diff, la cabecera de 01-comandos.cfg: un número o lo que',
         '   va en él), o si has cambiado una clave en el inventario, cambia resource.cfg antes de seguir: nagios4 -v',
         '   no lo comprueba.',
         '4. Pon la carpeta nueva en lugar de la otra, que se queda en $d por si hay que volver a ella, y compruébalo:',
         f'     sudo mv /etc/nagios4/{CARPETA} "$d/la-que-funciona" && sudo mv "$d/{CARPETA}" /etc/nagios4/',
         f'     {COMPROBAR}',
         '   Si usas check_curl (más abajo), vuelve a cambiarlo antes de comprobarlo.',
         '5. Sin errores, recarga Nagios y borra la otra:',
         '     sudo systemctl reload nagios4 && sudo rm -r "$d"',
         '   Con errores, vuelve a la que funcionaba (Nagios sigue con ella hasta que lo recargues):',
         f'     sudo rm -r /etc/nagios4/{CARPETA} && sudo mv "$d/la-que-funciona" /etc/nagios4/{CARPETA}'],
        [*_titulo('check_http y check_curl'),
         '- Las webs y los puertos HTTP y HTTPS usan check_http, que está en todas las instalaciones de los',
         '  monitoring-plugins.',
         '- check_curl es el que lo sustituye y admite las mismas opciones. Para usarlo (y otra vez en cada',
         '  actualización, en el paso 4, antes de comprobarlo):',
         f"    sudo sed -i 's|/check_http |/check_curl |' /etc/nagios4/{CARPETA}/01-comandos.cfg",
         '- Los certificados van con check_tcp: el cambio no les afecta.'],
    ]
    return '\n\n\n'.join('\n'.join(a) for a in apartados) + '\n'


def comprimido(exportacion, cuando):
    """El .zip: la carpeta «inventario» (que pueden leer todos) con el LEEME.txt y los .cfg (rw-r--r--), con la
    fecha y la hora de cuando."""
    salida = io.BytesIO()
    textos = [(LEEME, leeme(exportacion, cuando)), *ficheros(exportacion).items()]
    with zipfile.ZipFile(salida, 'w', zipfile.ZIP_DEFLATED) as z:
        # la carpeta, con sus permisos (rwxr-xr-x): sin ella, unzip la crea con la umask de quien lo descomprime y,
        # con una estricta (027), Nagios, que no corre como root, no la puede leer al recargarse y se para
        carpeta = zipfile.ZipInfo(f'{CARPETA}/', date_time=cuando.timetuple()[:6])
        carpeta.external_attr = (0o40755 << 16) | 0x10
        z.writestr(carpeta, b'')
        for nombre, texto in textos:
            info = zipfile.ZipInfo(f'{CARPETA}/{nombre}', date_time=cuando.timetuple()[:6])
            info.external_attr = 0o644 << 16
            info.compress_type = zipfile.ZIP_DEFLATED
            z.writestr(info, texto.encode('utf-8'))
    return salida.getvalue()
