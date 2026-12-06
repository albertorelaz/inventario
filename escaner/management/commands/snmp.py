"""
Prueba la lectura por SNMP de un equipo y enseña lo que se ha leído, sin guardar nada: sistema, puertos con sus
VLANs y MACs, vecinos (LLDP/CDP), tabla ARP, las direcciones del propio equipo, si enruta (las direcciones de los que
enrutan cuentan para la puerta de enlace de los segmentos) y, con --software, su software instalado. Sirve para
comprobar un switch antes de dar de alta su perfil.

    docker compose exec descubrimiento python manage.py snmp 192.0.2.1
    docker compose exec descubrimiento python manage.py snmp 192.0.2.1 --v3 --usuario lector --auth SHA --priv AES

La comunidad y las claves se preguntan sin que se vean (así no quedan en el historial de la consola). Lo que da el
equipo (su nombre, los de sus puertos, sus vecinos...) va en sus líneas: sus saltos de línea y demás caracteres de
control, escritos como en Python, como en la línea de lee_snmp (ronda.una_linea).
"""
import json
from collections import Counter
from dataclasses import asdict
from getpass import getpass

from django.core.management.base import BaseCommand, CommandError

from escaner.snmp.cliente import AUTH, PRIV, Credenciales, ErrorSNMP, lee_ya
from escaner.snmp.ronda import una_linea

# si enruta (lectura.Lectura.enruta, de su ipForwarding): solo las direcciones de los que enrutan cuentan para la
# puerta de enlace de los segmentos (red/snmp.py)
ENRUTA = {
    True: 'sí (ipForwarding): sus direcciones cuentan para la puerta de enlace de sus segmentos.',
    False: 'no (ipForwarding): sus direcciones no cuentan para la puerta de enlace de los segmentos.',
    None: 'no lo dice (no da ipForwarding): sus direcciones no cuentan para la puerta de enlace de los segmentos.',
}


class Command(BaseCommand):
    help = 'Lee un equipo por SNMP y enseña lo que ve (no guarda nada).'

    def add_arguments(self, parser):
        parser.add_argument('host', help='IP o nombre del equipo.')
        parser.add_argument('--v3', action='store_true', help='SNMP v3 (sin esto, v2c con comunidad).')
        parser.add_argument('--puerto', type=int, default=161)
        parser.add_argument('--usuario', default='', help='SNMP v3.')
        parser.add_argument('--auth', choices=AUTH, help='SNMP v3: protocolo de autenticación.')
        parser.add_argument('--priv', choices=PRIV, help='SNMP v3: protocolo de cifrado.')
        parser.add_argument('--sin-macs', action='store_true', help='Sin la tabla de MACs (en equipos grandes tarda).')
        parser.add_argument('--software', action='store_true',
                            help='También el software instalado (HOST-RESOURCES-MIB, en servidores).')
        parser.add_argument('--json', action='store_true', help='Todo lo leído en JSON.')

    def handle(self, host, v3, puerto, usuario, auth, priv, sin_macs, software, json, **opciones):
        # lo que se puede comprobar antes de preguntar las claves
        if not v3:
            if usuario or auth or priv:     # si no, la clave que se iba a escribir saldría en claro como comunidad
                raise CommandError('--usuario, --auth y --priv son de SNMP v3: falta --v3.')
            credenciales = Credenciales(comunidad=getpass('Comunidad: '), puerto=puerto)
        else:
            if not usuario:
                raise CommandError('En SNMP v3 hace falta --usuario.')
            if priv and not auth:
                raise CommandError('--priv necesita --auth: en SNMP v3 no hay cifrado sin autenticación.')
            credenciales = Credenciales(
                version='3', usuario=usuario, puerto=puerto, auth=auth or '', priv=priv or '',
                auth_clave=getpass('Clave de autenticación: ') if auth else '',
                priv_clave=getpass('Clave de cifrado: ') if priv else '')
        try:
            credenciales.comprueba()
        except ErrorSNMP as e:
            texto = str(e)
            raise CommandError(f'{texto[:1].upper()}{texto[1:]}.') from None
        try:
            r = lee_ya(host, credenciales, macs=not sin_macs, software=software)
        except ErrorSNMP as e:
            raise CommandError(f'{host}: {e}') from e
        if json:
            self.stdout.write(_json(r))
            return
        self.resumen(r, software)

    def resumen(self, r, software=False):
        s = r.sistema
        escribe = self.stdout.write
        escribe(self.style.MIGRATE_HEADING(una_linea(s.nombre) or '(sin nombre)'))
        for etiqueta, valor in (('Descripción', s.descripcion), ('Fabricante', s.fabricante), ('Modelo', s.modelo),
                                ('Nº de serie', s.num_serie), ('Versión', s.version), ('Ubicación', s.ubicacion),
                                ('Encendido hace', _dias(s.activo_desde)),
                                ('Memoria', f'{s.memoria_kb // 1024} MB' if s.memoria_kb else '')):
            if valor:
                escribe(una_linea(f'  {etiqueta}: {valor}'))
        puertos = r.puertos()
        macs = Counter(m.interfaz for m in r.macs)
        escribe(self.style.MIGRATE_HEADING(f'\nPuertos ({len(puertos)})'))
        for p in puertos:
            vlans = (f'troncal {_rangos(p.vlans)}' if p.modo == 'troncal'
                     else f'VLAN {p.vlan_acceso}' if p.vlan_acceso else '')
            velocidad = f'{p.velocidad} Mb/s' if p.velocidad else ''
            escribe(una_linea(f'  {p.nombre:<14} {p.estado:<13} {velocidad:>11}  {vlans:<22} '
                              f'{macs.get(p.indice, 0):>4} MACs  {p.descripcion}'))
        sin_puerto = sum(n for i, n in macs.items() if i not in r.interfaces)
        escribe(f'\nMACs en la tabla: {len(r.macs)}' + (f' ({sin_puerto} sin puerto conocido)' if sin_puerto else ''))
        if r.vecinos:
            nombres = {i.indice: i.nombre for i in r.interfaces.values()}
            escribe(self.style.MIGRATE_HEADING(f'\nVecinos ({len(r.vecinos)})'))
            for v in r.vecinos:
                escribe(una_linea(f'  {nombres.get(v.interfaz, "?"):<14} → {v.nombre or v.chasis} {v.puerto}'
                                  f'{f" ({v.ip})" if v.ip else ""} [{v.protocolo}]'))
        escribe(f'\nTabla ARP: {len(r.arp)} entradas')
        if r.direcciones:
            nombres = {i.indice: i.nombre for i in r.interfaces.values()}
            escribe(self.style.MIGRATE_HEADING(f'\nDirecciones del equipo ({len(r.direcciones)})'))
            for d in r.direcciones:
                ip = f'{d.ip}/{d.prefijo}' if d.prefijo is not None else d.ip
                interfaz = nombres.get(d.interfaz) or (f'interfaz {d.interfaz}' if d.interfaz else '')
                escribe(una_linea(f'  {ip:<19} {interfaz}'.rstrip()))
        escribe(f'\nEnruta: {ENRUTA[r.enruta]}')
        if software:
            escribe(f'\nSoftware instalado: {len(r.software)}')
        for aviso in r.avisos:
            escribe(self.style.WARNING(una_linea(aviso)))


def _dias(centesimas):
    if not centesimas:
        return ''
    dias, resto = divmod(centesimas // 100, 86400)
    return f'{dias} días y {resto // 3600} horas'


def _rangos(numeros):
    """[1, 2, 3, 10] -> '1-3,10'."""
    salida, numeros = [], sorted(numeros)
    for n in numeros:
        if salida and n == salida[-1][1] + 1:
            salida[-1][1] = n
        else:
            salida.append([n, n])
    return ','.join(str(a) if a == b else f'{a}-{b}' for a, b in salida)


def _json(lectura):
    datos = asdict(lectura)
    datos['interfaces'] = list(datos['interfaces'].values())
    return json.dumps(datos, ensure_ascii=False, indent=1)
