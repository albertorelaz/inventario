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

Con --software también compara lo leído con el inventario, sin guardar nada: lo que se daría de alta en el catálogo de
software, lo que casa con uno escrito a mano, lo que no se apunta por Ajustes y, en la máquina que tiene esa IP
principal o ese nombre (o la de --maquina), lo que se apuntaría y lo que se quitaría (snmp/software.planifica).

    docker compose exec descubrimiento python manage.py snmp 192.0.2.10 --software --maquina srv-ejemplo
"""
import ipaddress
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
                            help='También el software instalado (HOST-RESOURCES-MIB, en servidores), comparado con el '
                                 'catálogo y con la máquina del inventario (no guarda nada).')
        parser.add_argument('--maquina', metavar='NOMBRE',
                            help='Con --software: la máquina del inventario con la que se compara lo leído (sin ella, '
                                 'la que tiene esa IP principal o ese nombre).')
        parser.add_argument('--json', action='store_true', help='Todo lo leído en JSON.')

    def handle(self, host, v3, puerto, usuario, auth, priv, sin_macs, software, json, maquina=None, **opciones):
        # lo que se puede comprobar antes de preguntar las claves
        if maquina and not software:
            raise CommandError('--maquina va con --software.')
        if maquina and json:
            raise CommandError('--maquina no va con --json: el JSON es lo leído, sin compararlo con el inventario.')
        comparar = software and not json
        la_maquina, aviso = busca_maquina(host, maquina) if comparar else (None, '')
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
        if comparar:
            self.compara(r.software, la_maquina, aviso)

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

    def compara(self, leidos, maquina, aviso=''):
        """El software leído comparado con el catálogo y, si la hay, con la máquina del inventario, sin guardar nada
        (software.planifica): lo que se daría de alta, lo que casa, lo que se apuntaría y lo que se quitaría."""
        from django.utils import timezone

        from escaner.snmp.software import Reglas, huerfanos_previstos, planifica
        escribe = self.stdout.write
        if aviso:
            escribe(una_linea(aviso))
        plan = planifica(maquina, leidos, timezone.now(), Reglas.actuales())
        bloques = [
            ('Se darían de alta en el catálogo',
             [f'{p}' + (f'  (leído «{p.texto}»)' if p.texto != str(p) else '') for p in plan.altas]),
            ('Casan con uno del catálogo escrito a mano',
             [f'{f"{s.nombre} {s.version}".strip()} ← «{p.texto}»' for p, s in plan.capturados.values()]),
            ('Ya en el catálogo tal cual', [f'{nombre} {version}'.strip() for _, _, nombre, version in
                                            plan.exactos.values()]),
            ('No se apuntan, por «Programas que no se apuntan» de Ajustes', [str(p) for p in plan.saltados]),
        ]
        for titulo, lineas in bloques:
            if lineas:
                escribe(self.style.MIGRATE_HEADING(f'\n{titulo} ({len(lineas)}):'))
                for linea in lineas:
                    escribe(una_linea(f'  {linea}'))
        if plan.no_se_entienden:
            escribe(f'{plan.no_se_entienden} textos sin letras ni cifras no se apuntan.')
        if maquina is not None:
            self.en_la_maquina(plan)
        previstos = huerfanos_previstos([plan])
        if previstos.quitados:
            escribe(f'Se quitarían del catálogo {previstos.quitados} que ya no estarían en ninguna máquina.')

    def en_la_maquina(self, plan):
        """Lo que se apuntaría y lo que se quitaría en la máquina del inventario."""
        from django.utils import timezone

        from escaner.snmp.software import QUEDAN, TOPE_SOFTWARE, motivo_sin_hueco
        escribe, m = self.stdout.write, plan.maquina.nombre
        otros = f'; {len(plan.de_otro_origen)} ya están apuntados a mano o importados' if plan.de_otro_origen else ''
        escribe('')
        escribe(una_linea(f'En «{m}»: se apuntarían {plan.nuevos} y se pondrían al día {len(plan.al_dia)}{otros}.'))
        if plan.sin_hueco:
            escribe(una_linea(f'No se apuntarían {plan.sin_hueco} en «{m}»: {motivo_sin_hueco()}.'))
        if not plan.buena:
            por = (f'da más de {TOPE_SOFTWARE} programas' if plan.cortada
                   else 'la lectura no trae ningún programa que se entienda')
            escribe(una_linea(f'No se quitaría nada de «{m}»: {por}.'))
            return
        if plan.pasan:
            escribe(self.style.MIGRATE_HEADING(una_linea(
                f'Pasarían a uno del catálogo escrito a mano en «{m}» ({len(plan.pasan)}):')))
            for f, software in plan.pasan:
                escribe(una_linea(f'  {f"{f.nombre} {f.version}".strip()}: a «{software}».'))
        filas = ([(f, 'no se ve desde hace más de {} (visto por última vez el {})'.format(
                     plan.texto_dias, timezone.localtime(f.ultima_vez or f.creado).strftime('%d/%m/%Y')))
                  for f in plan.viejos]
                 + [(f, 'está en «Programas que no se apuntan» de Ajustes') for f in plan.en_la_lista]
                 + [(f, 'ahora casa con uno del catálogo escrito a mano') for f in plan.reemplazados])
        if filas:
            escribe(self.style.MIGRATE_HEADING(una_linea(f'Se quitarían de «{m}» ({len(filas)}):')))
            for f, por in filas:
                escribe(una_linea(f'  {f"{f.nombre} {f.version}".strip()}: {por}.'))
        if plan.se_quedan:
            escribe(self.style.MIGRATE_HEADING(una_linea(
                f'No se quitarían de «{m}» ({len(plan.se_quedan)}): {QUEDAN}.')))
            for f in plan.se_quedan:
                escribe(una_linea(f'  {f"{f.nombre} {f.version}".strip()}.'))


def busca_maquina(host, nombre=None):
    """La máquina del inventario (sin retirar) con la que se compara el software leído: la de --maquina o, sin ella,
    la que tiene esa IP principal o ese nombre. Devuelve (máquina o None, lo que se dice después de leer si no hay
    una). Lo que no tiene arreglo (no está, es un equipo de red, hay varias), un CommandError antes de leer."""
    from django.db.models import Q

    from escaner.snmp.aplica import es_para_apuntar
    from maquinas.models import Maquina
    sin_retirar = Maquina.objects.exclude(Maquina.RETIRADOS)
    red = 'no se le apunta software: es un equipo de red (o ya tiene puertos de red apuntados)'
    if nombre:
        maquina = sin_retirar.filter(nombre__iexact=nombre.strip()).first()
        if maquina is None:
            raise CommandError(una_linea(f'No hay ninguna máquina «{nombre}» sin retirar en el inventario.'))
        if es_para_apuntar(maquina):
            raise CommandError(una_linea(f'A «{maquina.nombre}» {red}.'))
        return maquina, ''
    filtro = Q(nombre__iexact=host)
    try:
        ipaddress.ip_address(host)
    except ValueError:
        pass                # el filtro por IP la pasa a inet: con otra cosa, la base da error
    else:
        filtro |= Q(ip_principal__direccion__host_es=host)
    maquinas = list(sin_retirar.filter(filtro).order_by('nombre').distinct()[:6])
    if len(maquinas) > 1:
        nombres = ', '.join(m.nombre for m in maquinas[:5])
        raise CommandError(una_linea(f'Hay varias máquinas con esa IP principal o ese nombre ({nombres}): di cuál con '
                                     '--maquina.'))
    if not maquinas:
        return None, ('Ninguna máquina sin retirar tiene esa IP principal o ese nombre: solo se enseña lo del catálogo '
                      '(con --maquina se elige una).')
    if es_para_apuntar(maquinas[0]):
        return None, f'A «{maquinas[0].nombre}» {red}. Solo se enseña lo del catálogo.'
    return maquinas[0], ''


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
