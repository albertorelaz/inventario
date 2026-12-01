"""
Los equipos descubiertos de los datos de ejemplo (manage.py datos_de_ejemplo; lo llama nucleo/ejemplo.py): lo que la
red enseña y aún no está en el inventario, para ver la cola y cómo se revisa. Todo entra como lo apunta el
descubrimiento (apuntar.apunta y, lo del SNMP, escaner/cola.a_la_cola), con MACs de documentación
(00:00:5E:00:53:xx: las 02:... de los demás datos de ejemplo son aleatorias para la cola):

- uno que ha visto el escáner, con su IP dada de alta en Revisar y su aviso B, que apunta a su fila;
- uno de la tabla de MACs de sw-planta1, con su aviso U (a_la_cola los une por la MAC);
- un vecino LLDP de sw-core que no es ninguna máquina;
- uno ignorado, de un resultado de escaneo.

Busca los switches por su nombre: si alguno no está, lo dice y sigue con lo demás.
"""
from datetime import timedelta

ESCANER = ('10.10.20.78', '00:00:5e:00:53:e1')
TABLA_DE_MACS = ('sw-planta1', '14', 20, '00:00:5e:00:53:e2')       # switch, puerto, VLAN, MAC
VECINO = ('sw-core', '00:00:5e:00:53:e3')
IGNORADO = '00:00:5e:00:53:e4'


def crea(ejemplo):
    from django.db.models import F

    from conexiones.snmp import FUENTE_TABLA_MACS, FUENTE_VECINO, ParaLaCola
    from escaner.cola import a_la_cola
    from escaner.models import Aviso, EstadoSegmento
    from maquinas.models import Maquina

    from .apuntar import apunta
    from .models import EstadoDescubierto, FuenteDescubierto

    ahora = ejemplo.ahora
    faltan = []

    # el escáner: una IP que responde sin estar registrada, dada de alta en Revisar, y su aviso B
    ip, mac = ESCANER
    cuando = ahora - timedelta(minutes=4)
    visto = apunta(fuente=FuenteDescubierto.ESCANER, ip=ip, mac=mac, ahora=cuando, fabricante_detectado='Acme Redes',
                   nombre='impresora-sala-2')
    Aviso.objects.create(tipo='B', ip=ip, mac=mac, creado=cuando, equipo_descubierto=visto.equipo,
                         texto=f'Responde {ip} ({mac.upper()}, Acme Redes) y no estaba registrada. Dada de alta en '
                               f'Revisar.')
    # la ha visto la última pasada del escáner (la de nucleo/ejemplo.py): cuenta en las respuestas de su segmento
    EstadoSegmento.objects.filter(segmento__red__contiene=ip, segmento__vrf__isnull=True).update(
        respuestas=F('respuestas') + 1, media=F('media') + 1)

    # la tabla de MACs de un switch: un equipo desconocido en un puerto, con su aviso U
    nombre, puerto, vlan, mac = TABLA_DE_MACS
    switch = Maquina.objects.filter(nombre=nombre).first()
    if switch is None:
        faltan.append(nombre)
    else:
        cuando = ahora - timedelta(minutes=20)
        donde = f'«{switch} · {puerto}» (VLAN {vlan})'
        aviso = Aviso.objects.create(tipo='U', mac=mac, creado=cuando, texto=(
            f'Equipo desconocido en {donde}: la MAC {mac.upper()} no es de ninguna máquina del inventario.'))
        a_la_cola([ParaLaCola(fuente=FUENTE_TABLA_MACS, visto_por=switch, ahora=cuando, mac=mac,
                              motivo=f'MAC sin máquina en {donde}.')], [aviso])

    # un vecino LLDP que no es ninguna máquina
    nombre, mac = VECINO
    switch = Maquina.objects.filter(nombre=nombre).first()
    if switch is None:
        faltan.append(nombre)
    else:
        a_la_cola([ParaLaCola(fuente=FUENTE_VECINO, visto_por=switch, ahora=ahora - timedelta(minutes=35), mac=mac,
                              nombre='telefono-recepcion', modelo_detectado='Teléfono IP 3000',
                              motivo=f'Vecino LLDP de «{switch}»: no es ninguna máquina.')])

    # uno ignorado, de un resultado de escaneo (sin los botones de la revisión: su motivo en el historial pisaría el de
    # los datos de ejemplo)
    ignorado = apunta(fuente=FuenteDescubierto.RESULTADO, mac=IGNORADO, ahora=ahora - timedelta(days=2),
                      nombre='portatil-visita', sistema_detectado='Windows 11 Pro').equipo
    ignorado.estado, ignorado.revisado = EstadoDescubierto.IGNORADO, ahora - timedelta(days=1)
    ignorado.motivo = 'Portátil de una visita: no es del inventario.'
    ignorado.save()

    ejemplo.salida('Equipos descubiertos' + (f' (falta {", ".join(faltan)}: sin lo que vio)' if faltan else ''))
