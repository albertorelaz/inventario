"""
Los puertos y enlaces de los datos de ejemplo (manage.py datos_de_ejemplo, nucleo/ejemplo.py): el cableado inventado
de los equipos de red que ya trae el ejemplo, para que el diagrama de la red (conexiones/diagrama.py) y su guía
tengan algo que enseñar en una instalación de prueba:
- el núcleo (sw-core) con los dos switches de planta: sw-planta1 a 10G por fibra y sw-planta2 a 100 Mb/s por cobre,
  el uplink lento que se destaca;
- los tres hipervisores (pve01 y pve02 a 10G por fibra, pve03 a 1G) y el cortafuegos (fw01) en el núcleo;
- un punto de acceso en cada switch de planta y unos puertos desconectados más;
- sw-norte, con sus puertos y sin enlaces: sale en «Equipos de red sin enlaces».

Las máquinas se buscan por su nombre (no las crea: las de nucleo/ejemplo.py siguen siendo las mismas). Si falta
alguna, lo dice en su salida y sigue sin sus puertos ni sus enlaces: nunca falla. Los nombres de los puertos (49,
eno1, port1, LAN...) no son los de las pruebas del Excel global (Gi1/0/48, eth0...), que añaden los suyos encima.
"""
from .models import Enlace, PuertoRed

TRONCAL = [10, 20, 30, 99]      # las VLANs de los segmentos de la sede central (nucleo/ejemplo.py: red())

# (máquina, puerto): sus campos. Velocidad en Mb/s, como la deja el SNMP.
PUERTOS = {
    ('sw-core', '1'): {'velocidad': 1000, 'modo': 'acceso', 'vlan_acceso': 10, 'descripcion': 'pve03'},
    ('sw-core', '47'): {'velocidad': 1000, 'modo': 'troncal', 'vlans_permitidas': TRONCAL, 'descripcion': 'fw01'},
    ('sw-core', '48'): {'velocidad': 100, 'modo': 'troncal', 'vlans_permitidas': TRONCAL,
                        'descripcion': 'Hacia la planta 2'},
    ('sw-core', '49'): {'velocidad': 10000, 'modo': 'troncal', 'vlans_permitidas': TRONCAL,
                        'descripcion': 'Hacia la planta 1'},
    ('sw-core', '51'): {'velocidad': 10000, 'modo': 'troncal', 'vlans_permitidas': [10], 'descripcion': 'pve01'},
    ('sw-core', '52'): {'velocidad': 10000, 'modo': 'troncal', 'vlans_permitidas': [10], 'descripcion': 'pve02'},
    ('sw-planta1', '1'): {'velocidad': 1000, 'modo': 'troncal', 'vlans_permitidas': [20, 50, 99],
                          'descripcion': 'ap-planta1'},
    ('sw-planta1', '49'): {'velocidad': 10000, 'modo': 'troncal', 'vlans_permitidas': TRONCAL},
    ('sw-planta2', '1'): {'velocidad': 1000, 'modo': 'troncal', 'vlans_permitidas': [20, 50, 99],
                          'descripcion': 'ap-planta2'},
    ('sw-planta2', '48'): {'velocidad': 100, 'modo': 'troncal', 'vlans_permitidas': TRONCAL},
    ('pve01', 'eno1'): {'velocidad': 10000},
    ('pve02', 'eno1'): {'velocidad': 10000},
    ('pve03', 'eno1'): {'velocidad': 1000},
    ('fw01', 'port1'): {'velocidad': 1000},
    ('ap-planta1', 'LAN'): {'velocidad': 1000},
    ('ap-planta2', 'LAN'): {'velocidad': 1000},
}
# los desconectados: los puestos de las plantas (VLAN 20) y los de la oficina norte
for _switch in ('sw-planta1', 'sw-planta2'):
    for _n in (2, 3, 4):
        PUERTOS[(_switch, str(_n))] = {'estado': 'desconectado', 'modo': 'acceso', 'vlan_acceso': 20}
PUERTOS[('sw-norte', '1')] = {'estado': 'desconectado', 'modo': 'acceso', 'vlan_acceso': 20}
PUERTOS[('sw-norte', '2')] = {'estado': 'desconectado', 'modo': 'acceso', 'vlan_acceso': 20}
PUERTOS[('sw-norte', '49')] = {'estado': 'desconectado', 'modo': 'troncal', 'vlans_permitidas': [20]}

# (máquina A, puerto A, máquina B, puerto B, medio): sus dos puertos, conectados
ENLACES = [
    ('sw-core', '49', 'sw-planta1', '49', 'fibra'),
    ('sw-core', '48', 'sw-planta2', '48', 'cobre'),         # a 100 Mb/s en los dos lados: el uplink lento
    ('sw-core', '51', 'pve01', 'eno1', 'fibra'),
    ('sw-core', '52', 'pve02', 'eno1', 'fibra'),
    ('sw-core', '1', 'pve03', 'eno1', 'cobre'),
    ('sw-core', '47', 'fw01', 'port1', 'cobre'),
    ('sw-planta1', '1', 'ap-planta1', 'LAN', 'cobre'),
    ('sw-planta2', '1', 'ap-planta2', 'LAN', 'cobre'),
]
NOMBRES = sorted({m for m, _ in PUERTOS} | {e[0] for e in ENLACES} | {e[2] for e in ENLACES})


def crea(ejemplo):
    """Los puertos y enlaces de ejemplo, sobre las máquinas que ya ha creado ejemplo (nucleo.ejemplo.Ejemplo). Dice
    por ejemplo.salida cuántos ha creado y, antes, qué máquina falta (sin sus puertos ni sus enlaces)."""
    from maquinas.models import Maquina
    maquinas = {}
    for m in Maquina.objects.filter(nombre__in=NOMBRES).order_by('-pk'):
        maquinas[m.nombre] = m                  # con dos que se llaman igual, la primera que se dio de alta
    faltan = [n for n in NOMBRES if n not in maquinas]
    if faltan:
        ejemplo.salida(f'Puertos y enlaces de ejemplo: {"falta" if len(faltan) == 1 else "faltan"} '
                       f'{", ".join(faltan)}')
    enlazados = {(e[0], e[1]) for e in ENLACES} | {(e[2], e[3]) for e in ENLACES}
    puertos = {}
    for (nombre, puerto), campos in PUERTOS.items():
        if nombre in maquinas:
            campos = {'estado': 'conectado' if (nombre, puerto) in enlazados else '', **campos}
            puertos[(nombre, puerto)] = PuertoRed.objects.create(maquina=maquinas[nombre], puerto=puerto, **campos)
    enlaces = 0
    for a, puerto_a, b, puerto_b, medio in ENLACES:
        if a in maquinas and b in maquinas:
            Enlace.objects.create(equipo_a=maquinas[a], puerto_a=puertos[(a, puerto_a)], equipo_b=maquinas[b],
                                  puerto_b=puertos[(b, puerto_b)], medio=medio)
            enlaces += 1
    ejemplo.salida(f'{len(puertos)} puertos y {enlaces} enlaces')
