"""
Pruebas de los clientes de la API de Proxmox VE y de vCenter (escaner/hipervisores) y de la sesión HTTPS que usan
(escaner/api_https.Sesion), sin red de verdad:

- lo que se lee de cada API (los nodos o los hosts, las virtuales con sus vCPU, su memoria, su disco, sus MACs y las
  IPs que da el agente), sin las plantillas, y lo que no para la lectura (el agente que no está, no responde o no deja);
- que solo lee: GET de una lista cerrada de rutas (y, en vCenter, abrir y cerrar su sesión), nunca otra cosa, y que
  todo lo que sale pasa por una sola puerta en cada cliente;
- lo que llega no se fía: JSON estricto (sin NaN, sin claves repetidas, sin anidar sin fin), textos sin caracteres de
  control, MACs e IPs que lo son, nodos e IDs que no se salen de su ruta, respuestas que pasan del tope;
- los errores: el token o la cuenta que no valen, la falta de permiso, las redirecciones (no se siguen), lo que no es
  la API, el clúster de vCenter que no está; ninguno lleva el secreto;
- contra un servidor TLS de mentira en 127.0.0.1 con certificados hechos aquí (tests_api_panos): con la huella del
  perfil se lee por una sola conexión (keep-alive), con otra no se manda nada y el error dice la que presenta.

Los datos son inventados: IPs de documentación, MACs 02:… y nombres de example.org.
"""
import contextlib
import json
import re
import ssl
import tempfile
import threading
import time
from dataclasses import replace
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest import mock

from django.test import SimpleTestCase

from . import api_https
from .hipervisores import acceso as A
from .hipervisores import proxmox, vcenter
from .tests_api_panos import _certificado

TOKEN = 'inventario@pve!lectura'
SECRETO = '0b6e2f4c-0000-4000-8000-00000000c0de'
CUENTA = 'lectura@vsphere.example.org'
CONTRASENA = 'contrasena-de-pruebas-vc-1'
SESION = 'sesion-de-pruebas-0123456789'


def js(valor):
    return json.dumps(valor).encode()


def pve(valor):
    return js({'data': valor})


# ---------------------------------------------------------------------------------------------------- Proxmox VE
P = '/api2/json'
PROXMOX = {
    f'{P}/version': pve({'version': '8.2.4', 'release': '8.2', 'repoid': 'abcdef12'}),
    f'{P}/cluster/status': pve([
        {'type': 'cluster', 'name': 'pve-cpd', 'nodes': 2, 'quorate': 1, 'id': 'cluster'},
        {'type': 'node', 'name': 'pve1', 'ip': '192.0.2.11', 'online': 1, 'id': 'node/pve1'},
        {'type': 'node', 'name': 'pve2', 'ip': '192.0.2.12', 'online': 1, 'id': 'node/pve2'}]),
    f'{P}/nodes': pve([{'node': 'pve1', 'status': 'online'}, {'node': 'pve2', 'status': 'online'}]),
    f'{P}/cluster/resources?type=vm': pve([
        {'vmid': 100, 'name': 'web01', 'node': 'pve1', 'type': 'qemu', 'status': 'running', 'maxcpu': 4,
         'maxmem': 8 * 1024 ** 3, 'maxdisk': 32 * 1024 ** 3, 'template': 0},
        {'vmid': 101, 'name': 'db01', 'node': 'pve2', 'type': 'qemu', 'status': 'stopped', 'maxcpu': 2,
         'maxmem': 4 * 1024 ** 3, 'maxdisk': 64 * 1024 ** 3},
        {'vmid': 200, 'name': 'ct-dns', 'node': 'pve1', 'type': 'lxc', 'status': 'running', 'maxcpu': 1,
         'maxmem': 512 * 1024 ** 2, 'maxdisk': 8 * 1024 ** 3},
        {'vmid': 9000, 'name': 'plantilla-debian', 'node': 'pve1', 'type': 'qemu', 'status': 'stopped',
         'template': 1},
        {'vmid': 9001, 'name': 'plantilla-ct', 'node': 'pve2', 'type': 'lxc', 'status': 'stopped', 'template': 1},
        {'id': 'storage/pve1/local', 'type': 'storage', 'node': 'pve1'}]),
    f'{P}/nodes/pve1/qemu/100/config': pve({
        'name': 'web01', 'net0': 'virtio=02:00:00:00:01:00,bridge=vmbr0,firewall=1',
        'net1': 'e1000=02:00:00:00:01:10,bridge=vmbr1', 'scsi0': 'local-lvm:vm-100-disk-0,size=32G',
        'scsi1': 'local-lvm:vm-100-disk-1,size=512M', 'ide2': 'none,media=cdrom',
        'efidisk0': 'local-lvm:vm-100-disk-2,size=4M', 'unused0': 'local-lvm:vm-100-disk-9,size=100G',
        'ostype': 'l26', 'agent': '1'}),
    f'{P}/nodes/pve2/qemu/101/config': pve({
        'name': 'db01', 'net0': 'virtio=02:00:00:00:01:01,bridge=vmbr0', 'virtio0': 'local-lvm:vm-101-disk-0,size=64G',
        'ostype': 'win10'}),
    f'{P}/nodes/pve1/lxc/200/config': pve({
        'hostname': 'ct-dns', 'net0': 'name=eth0,bridge=vmbr0,hwaddr=02:00:00:00:02:00,ip=dhcp',
        'rootfs': 'local-lvm:subvol-200-disk-0,size=8G', 'ostype': 'debian'}),
    f'{P}/nodes/pve1/qemu/100/agent/network-get-interfaces': pve({'result': [
        {'name': 'lo', 'hardware-address': '00:00:00:00:00:00', 'ip-addresses': [{'ip-address': '127.0.0.1'}]},
        {'name': 'eth0', 'hardware-address': '02:00:00:00:01:00', 'ip-addresses': [
            {'ip-address': 'fe80::1', 'ip-address-type': 'ipv6'},
            {'ip-address': '192.0.2.100', 'ip-address-type': 'ipv4', 'prefix': 24},
            {'ip-address': '2001:db8::100', 'ip-address-type': 'ipv6'}]}]}),
    f'{P}/nodes/pve1/lxc/200/interfaces': pve([
        {'name': 'lo', 'hwaddr': '00:00:00:00:00:00', 'inet': '127.0.0.1/8'},
        {'name': 'eth0', 'hwaddr': '02:00:00:00:02:00', 'inet': '192.0.2.53/24', 'inet6': '2001:db8::53/64'}]),
}

# ---------------------------------------------------------------------------------------------------- vCenter
V = '/api/vcenter'
UUID_101 = '5003a1b2-0000-4000-8000-000000000101'
UUID_102 = '5003a1b2-0000-4000-8000-000000000102'
VCENTER = {
    ('POST', '/api/session'): (201, js(SESION)),
    ('DELETE', '/api/session'): (204, b''),
    ('GET', f'{V}/cluster'): (200, js([{'cluster': 'domain-c8', 'name': 'CPD Principal', 'ha_enabled': True},
                                       {'cluster': 'domain-c9', 'name': 'Laboratorio'}])),
    ('GET', f'{V}/host?clusters=domain-c8'): (200, js([
        {'host': 'host-11', 'name': 'esx01.example.org', 'connection_state': 'CONNECTED'},
        {'host': 'host-12', 'name': '198.51.100.12', 'connection_state': 'CONNECTED'}])),
    ('GET', f'{V}/vm?clusters=domain-c8'): (200, js([
        {'vm': 'vm-101', 'name': 'app01', 'power_state': 'POWERED_ON', 'cpu_count': 2, 'memory_size_MiB': 4096},
        {'vm': 'vm-102', 'name': 'app02', 'power_state': 'POWERED_OFF', 'cpu_count': 1, 'memory_size_MiB': 2048},
        {'vm': 'vm-103', 'name': 'app03', 'power_state': 'SUSPENDED', 'cpu_count': 1, 'memory_size_MiB': 1024}])),
    ('GET', f'{V}/host'): (200, js([{'host': 'host-11', 'name': 'esx01.example.org'},
                                    {'host': 'host-21', 'name': 'esx-lab.example.org'}])),
    ('GET', f'{V}/vm'): (200, js([{'vm': 'vm-101', 'name': 'app01', 'power_state': 'POWERED_ON'},
                                  {'vm': 'vm-201', 'name': 'lab01', 'power_state': 'POWERED_OFF'}])),
    ('GET', f'{V}/vm?hosts=host-11'): (200, js([{'vm': 'vm-101'}, {'vm': 'vm-103'}])),
    ('GET', f'{V}/vm?hosts=host-12'): (200, js([{'vm': 'vm-102'}])),
    ('GET', f'{V}/vm/vm-101'): (200, js({
        'name': 'app01', 'power_state': 'POWERED_ON', 'guest_OS': 'UBUNTU_64',
        'cpu': {'count': 2, 'cores_per_socket': 1}, 'memory': {'size_MiB': 4096},
        'identity': {'name': 'app01', 'instance_uuid': UUID_101, 'bios_uuid': '4203a1b2-0000-4000-8000-0000000001ff'},
        'disks': {'2000': {'label': 'Hard disk 1', 'capacity': 40 * 1024 ** 3},
                  '2001': {'label': 'Hard disk 2', 'capacity': 10 * 1024 ** 3}},
        'nics': {'4000': {'label': 'Network adapter 1', 'mac_address': '02:00:00:00:03:01', 'state': 'CONNECTED'}}})),
    ('GET', f'{V}/vm/vm-102'): (200, js({
        'name': 'app02', 'power_state': 'POWERED_OFF', 'guest_OS': 'WINDOWS_2019SERVER_64',
        'cpu': {'count': 1}, 'memory': {'size_MiB': 2048}, 'identity': {'instance_uuid': UUID_102},
        'disks': {'2000': {'capacity': 60 * 1024 ** 3}},
        'nics': {'4000': {'mac_address': '02:00:00:00:03:02'}, '4001': {'mac_address': '02:00:00:00:03:12'}}})),
    ('GET', f'{V}/vm/vm-103'): (200, js({'name': 'app03', 'power_state': 'SUSPENDED', 'cpu': {'count': 1},
                                         'memory': {'size_MiB': 1024}, 'nics': {}})),
    ('GET', f'{V}/vm/vm-101/guest/identity'): (200, js({
        'full_name': {'default_message': 'Ubuntu Linux (64-bit)', 'id': 'x'}, 'host_name': 'app01.example.org',
        'ip_address': '192.0.2.101'})),
    ('GET', f'{V}/vm/vm-101/guest/networking/interfaces'): (200, js([
        {'mac_address': '02:00:00:00:03:01', 'ip': {'ip_addresses': [
            {'ip_address': 'fe80::250:56ff:fe00:301', 'prefix_length': 64},
            {'ip_address': '192.0.2.101', 'prefix_length': 24, 'state': 'PREFERRED'}]}}])),
}


class Transporte:
    """Lo que manda las peticiones, de mentira: contesta lo de `respuestas` ({ruta: bytes} o {(método, ruta): (estado,
    bytes)}; lo que no está, 404) y apunta lo que se le pide (y los plazos que se le ponen)."""

    def __init__(self, respuestas, cambios=None):
        self.respuestas = {**respuestas, **(cambios or {})}
        self.pedidas = []
        self.cerrado = 0
        self.plazos = []

    def con_plazo(self, segundos):
        self.plazos.append(segundos)

    def pide(self, metodo, ruta, cuerpo, cabeceras):
        self.pedidas.append((metodo, ruta, cuerpo, dict(cabeceras or {})))
        r = self.respuestas.get((metodo, ruta), self.respuestas.get(ruta) if metodo == 'GET' else None)
        if isinstance(r, BaseException):
            raise r
        if r is None:
            return 404, b'{"data": null}'
        return r if isinstance(r, tuple) else (200, r)

    def cierra(self):
        self.cerrado += 1

    @property
    def rutas(self):
        return [r for _, r, _, _ in self.pedidas]


def acceso_pve(**datos):
    return A.Acceso(**{'tipo': A.PROXMOX, 'servidor': 'pve1.example.org', 'puerto': 8006, 'usuario': TOKEN,
                       'secreto': SECRETO, 'espera': 5.0, 'reintentos': 0, **datos})


def acceso_vc(**datos):
    return A.Acceso(**{'tipo': A.VCENTER, 'servidor': 'vcenter.example.org', 'puerto': 443, 'usuario': CUENTA,
                       'secreto': CONTRASENA, 'espera': 5.0, 'reintentos': 0, **datos})


def lee_pve(cambios=None, **kwargs):
    t = Transporte(PROXMOX, cambios)
    return proxmox.lee(acceso_pve(), transporte=t, **kwargs), t


def lee_vc(cambios=None, cluster='CPD Principal', **kwargs):
    t = Transporte(VCENTER, cambios)
    return vcenter.lee(acceso_vc(), cluster, transporte=t, **kwargs), t


class SeAcabaElPlazo(Transporte):
    """Un transporte que, al pedirle `ruta`, gasta el plazo de la lectura del cliente y no responde (como la
    api_https.Sesion de verdad cuando se acaba: _fuera_de_plazo)."""

    def __init__(self, respuestas, ruta, cambios=None):
        super().__init__(respuestas, cambios)
        self.ruta, self.cliente = ruta, None

    def pide(self, metodo, ruta, cuerpo, cabeceras):
        if ruta == self.ruta:
            self.pedidas.append((metodo, ruta, cuerpo, dict(cabeceras or {})))
            self.cliente.destino = replace(self.cliente.destino, hasta=time.monotonic() - 1)
            raise api_https.ErrorHTTPS('no ha acabado de responder en el plazo de su lectura')
        return super().pide(metodo, ruta, cuerpo, cabeceras)


def lee_cortada(cliente_de, respuestas, ruta, acceso, **kwargs):
    """Lo leído con un cliente (proxmox.Cliente o vcenter.Cliente) al que se le acaba el plazo al pedir `ruta`."""
    t = SeAcabaElPlazo(respuestas, ruta)
    cliente = t.cliente = cliente_de(replace(acceso, plazo=100.0), t)
    return cliente.lee(**kwargs), t


class LoDeProxmox(SimpleTestCase):
    def test_el_cluster_sus_nodos_y_sus_virtuales(self):
        lec, t = lee_pve()
        self.assertEqual((lec.plataforma, lec.version, lec.nombre), ('proxmox', 'Proxmox VE 8.2.4', 'pve-cpd'))
        self.assertEqual([(h.id, h.nombre, h.ip, h.conectado) for h in lec.hosts],
                         [('pve1', 'pve1', '192.0.2.11', True), ('pve2', 'pve2', '192.0.2.12', True)])
        # las plantillas no son máquinas: se cuentan y no se leen (ni su configuración)
        self.assertEqual(lec.plantillas, 2)
        self.assertEqual([v.id for v in lec.virtuales], ['100', '101', '200'])
        self.assertFalse(any('/9000/' in r or '/9001/' in r for r in t.rutas))
        web, db, ct = lec.virtuales
        self.assertEqual((web.nombre, web.host, web.clase, web.encendida, web.estado, web.cpu, web.memoria_mb),
                         ('web01', 'pve1', 'qemu', True, 'running', 4, 8192))
        # el disco: la suma de sus discos (sin el CD-ROM, el de EFI ni los que no están conectados)
        self.assertEqual(web.disco_mb, 32 * 1024 + 512)
        self.assertEqual(web.macs, ['02:00:00:00:01:00', '02:00:00:00:01:10'])
        self.assertEqual(web.sistema, 'Linux')
        # las IPs que da el agente, de su tarjeta (sin las de bucle local ni de enlace local); la IPv4, la primera
        self.assertEqual(web.tarjetas[0].ips, ['192.0.2.100', '2001:db8::100'])
        self.assertEqual(web.ip_de('02:00:00:00:01:00'), '192.0.2.100')
        self.assertEqual(web.ip_de('02:00:00:00:01:10'), '')
        self.assertEqual((db.encendida, db.disco_mb, db.macs, db.sistema),
                         (False, 64 * 1024, ['02:00:00:00:01:01'], 'Windows'))
        self.assertEqual((ct.clase, ct.nombre_dns, ct.sistema, ct.disco_mb, ct.memoria_mb), ('lxc', 'ct-dns', 'Debian',
                                                                                             8 * 1024, 512))
        self.assertEqual(ct.tarjetas[0].ips, ['192.0.2.53', '2001:db8::53'])
        self.assertEqual(lec.avisos, [])
        self.assertEqual(t.cerrado, 1)

    def test_el_token_va_en_su_cabecera_y_solo_se_pide_con_get(self):
        _, t = lee_pve()
        for metodo, ruta, cuerpo, cabeceras in t.pedidas:
            self.assertEqual((metodo, cuerpo), ('GET', None))
            self.assertTrue(proxmox.permitida(metodo, ruta), ruta)
            self.assertEqual(cabeceras['Authorization'], f'PVEAPIToken={TOKEN}={SECRETO}')
            self.assertNotIn(SECRETO, ruta)
        # la apagada (db01) no tiene agente: no se le pregunta; la encendida sin agente activado, tampoco
        self.assertNotIn(f'{P}/nodes/pve2/qemu/101/agent/network-get-interfaces', t.rutas)

    def test_la_ligera_no_lee_la_configuracion(self):
        lec, t = lee_pve(ligera=True)
        self.assertEqual(t.rutas, [f'{P}/version', f'{P}/cluster/status', f'{P}/nodes',
                                   f'{P}/cluster/resources?type=vm'])
        self.assertEqual((len(lec.virtuales), lec.plantillas, lec.virtuales[0].macs), (3, 2, []))

    def test_sin_agente_o_sin_permiso_para_el_se_lee_igual(self):
        agente = f'{P}/nodes/pve1/qemu/100/agent/network-get-interfaces'
        # el agente no está en marcha (Proxmox VE responde 500): esa virtual, sin IPs, y sin aviso
        lec, _ = lee_pve({agente: (500, pve(None))})
        self.assertEqual((lec.virtuales[0].tarjetas[0].ips, lec.avisos), ([], []))
        self.assertEqual(lec.virtuales[2].tarjetas[0].ips[0], '192.0.2.53')
        # el token no puede (403, con solo PVEAuditor): se dice una vez y no se pregunta a los demás
        lec, t = lee_pve({agente: (403, pve(None))})
        self.assertEqual(lec.virtuales[0].macs, ['02:00:00:00:01:00', '02:00:00:00:01:10'])
        self.assertIn('El token no puede leer los agentes de las virtuales (403)', lec.avisos[0])
        self.assertNotIn(f'{P}/nodes/pve1/lxc/200/interfaces', t.rutas)

    def test_un_nodo_caido_no_para_la_lectura(self):
        estado = pve([{'node': 'pve1', 'status': 'online'}, {'node': 'pve2', 'status': 'offline'}])
        lec, t = lee_pve({f'{P}/nodes': estado})
        self.assertEqual([h.conectado for h in lec.hosts], [True, False])
        # la de pve2 no se pregunta (esperaría para nada) y se queda con lo de /cluster/resources, sin su disco (su
        # «maxdisk» es solo el de arranque: el disco es la suma de los de su configuración)
        self.assertNotIn(f'{P}/nodes/pve2/qemu/101/config', t.rutas)
        self.assertEqual((lec.virtuales[1].macs, lec.virtuales[1].memoria_mb, lec.virtuales[1].disco_mb,
                          lec.virtuales[1].completa), ([], 4096, None, False))
        self.assertTrue(lec.virtuales[0].completa)
        self.assertIn('No se ha podido leer la configuración de 1 virtual', lec.avisos[0])
        # uno que no responde (595 del proxy de Proxmox VE): lo mismo
        lec, _ = lee_pve({f'{P}/nodes/pve2/qemu/101/config': (595, b'')})
        self.assertEqual(lec.virtuales[1].macs, [])

    def test_si_se_acaba_el_plazo_lo_leido_vale(self):
        # se acaba al pedir la configuración de db01: lo leído vale y las que faltan se quedan sin ella, con un aviso
        lec, t = lee_cortada(proxmox.Cliente, PROXMOX, f'{P}/nodes/pve2/qemu/101/config', acceso_pve())
        self.assertEqual([(v.nombre, v.completa) for v in lec.virtuales],
                         [('web01', True), ('db01', False), ('ct-dns', False)])
        self.assertEqual(lec.virtuales[0].macs, ['02:00:00:00:01:00', '02:00:00:00:01:10'])
        self.assertEqual((lec.virtuales[2].memoria_mb, lec.virtuales[2].disco_mb, lec.virtuales[2].macs),
                         (512, None, []))
        self.assertNotIn(f'{P}/nodes/pve1/lxc/200/config', t.rutas)
        aviso, = lec.avisos
        self.assertIn('Se ha acabado el plazo de la lectura (100 s) antes de leer la configuración de 2 virtuales '
                      '(«ct-dns», «db01»)', aviso)
        self.assertEqual(t.cerrado, 1)

    def test_un_nodo_suelto_se_llama_como_el(self):
        lec, _ = lee_pve({f'{P}/cluster/status': pve([{'type': 'node', 'name': 'pve1', 'ip': '192.0.2.11'}]),
                          f'{P}/nodes': pve([{'node': 'pve1', 'status': 'online'}])})
        self.assertEqual((lec.nombre, len(lec.hosts)), ('pve1', 1))

    def test_lo_que_llega_no_se_fia(self):
        recursos = pve([
            # un nodo que se saldría de su ruta, un VMID que no es un número y textos con caracteres de control
            {'vmid': 300, 'name': 'mala', 'node': 'pve1/../../access', 'type': 'qemu', 'status': 'running'},
            {'vmid': '30a', 'name': 'mala2', 'node': 'pve1', 'type': 'qemu'},
            {'vmid': 301, 'name': 'bien\x1b[31m\u202eal\u200brevés' + 'x' * 500, 'node': 'pve1', 'type': 'qemu',
             'status': 'running', 'maxcpu': 1.5, 'maxmem': -1, 'maxdisk': 'mucho'},
            'no soy un objeto'])
        config = pve({'net0': 'virtio=ZZ:00:00:00:00:00,bridge=vmbr0', 'net1': 'virtio=02:00:00:00:04:01',
                      'net2': 'virtio=02:00:00:00:04:01', 'agent': 'enabled=1'})
        lec, t = lee_pve({f'{P}/cluster/resources?type=vm': recursos, f'{P}/nodes/pve1/qemu/301/config': config})
        self.assertEqual([v.id for v in lec.virtuales], ['301'])
        v = lec.virtuales[0]
        self.assertEqual(len(v.nombre), A.LARGO_TEXTO)
        self.assertTrue(v.nombre.startswith('bien [31m al revés'))
        self.assertTrue(all(c.isprintable() and c not in '\u202e\u200b' for c in v.nombre))
        self.assertEqual((v.cpu, v.memoria_mb, v.disco_mb), (None, None, None))
        self.assertEqual(v.macs, ['02:00:00:00:04:01'])
        self.assertFalse(any('access' in r for r in t.rutas))

    def test_los_errores(self):
        casos = [
            ({f'{P}/version': (401, b'')}, 'rechaza el token (401)', A.TOKEN_NO_VALE),
            ({f'{P}/nodes': (403, pve(None))}, 'no deja leer al token (403)', A.SIN_PERMISO[A.PROXMOX]),
            ({f'{P}/version': (301, b'')}, 'responde con una redirección (HTTP 301), que no se sigue', ''),
            ({f'{P}/version': (500, b'')}, 'responde HTTP 500 al pedirle /version', ''),
            ({f'{P}/version': (200, b'<html>login</html>')}, 'no es JSON válido', ''),
            ({f'{P}/version': (200, js({'version': '8'}))}, 'no trae «data»', ''),
            ({f'{P}/nodes': (200, pve({'no': 'es una lista'}))}, 'no es una lista', ''),
            ({f'{P}/version': api_https.ErrorHTTPS(f'no responde en 5 s {SECRETO}')}, 'no responde en 5 s', ''),
        ]
        for cambios, texto, corregir in casos:
            with self.subTest(texto):
                with self.assertRaises(A.ErrorHipervisor) as e:
                    lee_pve(cambios)
                self.assertIn(texto, str(e.exception))
                self.assertEqual(e.exception.corregir, corregir)
                self.assertNotIn(SECRETO, str(e.exception))
                self.assertNotIn(SECRETO, repr(e.exception.args))

    def test_demasiadas_virtuales_no_se_leen(self):
        muchas = pve([{'vmid': 1, 'node': 'pve1', 'type': 'qemu'}] * (A.MAS_VIRTUALES + 1))
        with self.assertRaisesRegex(A.ErrorHipervisor, 'y más de 20000 no se leen'):
            lee_pve({f'{P}/cluster/resources?type=vm': muchas})


class LoDeVCenter(SimpleTestCase):
    def test_el_cluster_sus_hosts_y_sus_virtuales(self):
        lec, t = lee_vc()
        self.assertEqual((lec.plataforma, lec.nombre, lec.clusteres), ('vmware', 'CPD Principal',
                                                                       ['CPD Principal', 'Laboratorio']))
        self.assertEqual([(h.id, h.nombre, h.ip, h.conectado) for h in lec.hosts],
                         [('host-11', 'esx01.example.org', '', True), ('host-12', '198.51.100.12', '198.51.100.12',
                                                                       True)])
        app01, app02, app03 = lec.virtuales
        # su ID, el UUID de instancia (el de vCenter, «vm-101», se queda como referencia)
        self.assertEqual((app01.id, app01.ref, app01.host, app01.encendida, app01.cpu, app01.memoria_mb),
                         (UUID_101, 'vm-101', 'host-11', True, 2, 4096))
        self.assertEqual((app01.disco_mb, app01.macs, app01.sistema, app01.nombre_dns),
                         (50 * 1024, ['02:00:00:00:03:01'], 'Ubuntu Linux (64-bit)', 'app01.example.org'))
        self.assertEqual(app01.ip_de('02:00:00:00:03:01'), '192.0.2.101')
        # apagada: sin preguntar a VMware Tools; su sistema, el de su configuración
        self.assertEqual((app02.id, app02.host, app02.encendida, app02.sistema, app02.macs),
                         (UUID_102, 'host-12', False, 'Windows', ['02:00:00:00:03:02', '02:00:00:00:03:12']))
        self.assertNotIn(f'{V}/vm/vm-102/guest/identity', t.rutas)
        # suspendida: ni encendida ni apagada
        self.assertEqual((app03.encendida, app03.estado), (None, 'SUSPENDED'))

    def test_abre_y_cierra_su_sesion_y_lo_demas_es_get(self):
        _, t = lee_vc()
        self.assertEqual(t.pedidas[0][:2], ('POST', '/api/session'))
        self.assertEqual(t.pedidas[0][3]['Authorization'].split()[0], 'Basic')
        self.assertEqual(t.pedidas[-1][:2], ('DELETE', '/api/session'))
        self.assertEqual(t.pedidas[-1][3]['vmware-api-session-id'], SESION)
        for metodo, ruta, cuerpo, cabeceras in t.pedidas[1:-1]:
            self.assertEqual((metodo, cuerpo), ('GET', None))
            self.assertEqual(cabeceras['vmware-api-session-id'], SESION)
            self.assertNotIn('Authorization', cabeceras)
        self.assertEqual(t.cerrado, 1)

    def test_la_sesion_se_cierra_tambien_si_algo_falla(self):
        with self.assertRaises(A.ErrorHipervisor):
            lee_vc({('GET', f'{V}/vm?clusters=domain-c8'): (500, b'')})
        # (y si no se pudo abrir, no hay nada que cerrar)

    def test_la_sesion_se_cierra_si_algo_falla(self):
        t = Transporte(VCENTER, {('GET', f'{V}/vm?clusters=domain-c8'): (500, b'')})
        with self.assertRaises(A.ErrorHipervisor):
            vcenter.lee(acceso_vc(), 'CPD Principal', transporte=t)
        self.assertEqual(t.pedidas[-1][:2], ('DELETE', '/api/session'))
        t = Transporte(VCENTER, {('POST', '/api/session'): (401, b'')})
        with self.assertRaises(A.ErrorHipervisor) as e:
            vcenter.lee(acceso_vc(), 'CPD Principal', transporte=t)
        self.assertEqual([m for m, *_ in t.pedidas], ['POST'])
        self.assertEqual(e.exception.corregir, A.CUENTA_NO_VALE)
        self.assertNotIn(CONTRASENA, str(e.exception))

    def test_el_cluster_por_su_nombre(self):
        # sin mirar mayúsculas ni espacios de más
        lec, _ = lee_vc(cluster='  cpd   principal ')
        self.assertEqual((lec.nombre, lec.avisos), ('CPD Principal', []))
        # uno que no está, entre varios: de la configuración, con los que hay
        with self.assertRaises(A.ErrorHipervisor) as e:
            lee_vc(cluster='Otro')
        self.assertIn('no tiene un clúster que se llame «Otro»; tiene «CPD Principal», «Laboratorio»', str(e.exception))
        self.assertEqual(e.exception.corregir, A.CLUSTER_NO_ESTA)
        # con uno solo, ese, y lo dice
        uno = {('GET', f'{V}/cluster'): (200, js([{'cluster': 'domain-c8', 'name': 'CPD Principal'}]))}
        lec, _ = lee_vc(uno, cluster='Otro nombre')
        self.assertEqual(lec.nombre, 'CPD Principal')
        self.assertIn('En vCenter se llama «CPD Principal»', lec.avisos[0])
        # salvo que el perfil lo tengan varios clústeres del inventario: todos leerían ese y se quitarían sus virtuales
        with self.assertRaises(A.ErrorHipervisor) as e:
            lee_vc(uno, cluster='Otro nombre', unico=False)
        self.assertIn('no tiene un clúster que se llame «Otro nombre»; tiene «CPD Principal» (el perfil lo tienen '
                      'varios clústeres del inventario', str(e.exception))
        self.assertEqual(e.exception.corregir, A.CLUSTER_NO_ESTA)
        lec, _ = lee_vc(uno, cluster='cpd principal', unico=False)
        self.assertEqual((lec.nombre, lec.avisos), ('CPD Principal', []))
        # dos de vCenter que se llaman igual sin mirar mayúsculas: el que se llama exactamente así o, si no, error
        dos = {('GET', f'{V}/cluster'): (200, js([{'cluster': 'domain-c8', 'name': 'CPD Principal'},
                                                 {'cluster': 'domain-c18', 'name': 'CPD PRINCIPAL'}]))}
        lec, t = lee_vc(dos, cluster='CPD Principal')
        self.assertIn(f'{V}/host?clusters=domain-c8', t.rutas)
        vacio = {('GET', f'{V}/host?clusters=domain-c18'): (200, js([])),
                 ('GET', f'{V}/vm?clusters=domain-c18'): (200, js([]))}
        lec, t = lee_vc({**dos, **vacio}, cluster='CPD PRINCIPAL')
        self.assertIn(f'{V}/host?clusters=domain-c18', t.rutas)
        with self.assertRaises(A.ErrorHipervisor) as e:
            lee_vc(dos, cluster='cpd principal')
        self.assertIn('vCenter tiene 2 clústeres que se llaman «cpd principal» sin mirar mayúsculas («CPD PRINCIPAL», '
                      '«CPD Principal»): no se sabe cuál es este', str(e.exception))
        self.assertEqual(e.exception.corregir, vcenter.CLUSTER_IGUAL)
        # la ligera sin nombre (Probar): todo vCenter, sin el detalle
        lec, t = lee_vc(cluster='', ligera=True)
        self.assertEqual(([v.ref for v in lec.virtuales], len(lec.hosts)), (['vm-101', 'vm-201'], 2))
        self.assertFalse(any(r.startswith(f'{V}/vm/') for r in t.rutas))

    def test_el_detalle_primero_de_las_que_nunca_se_han_pedido(self):
        # luego, las que hace más; lo pedido, en Lectura.pedidas (también la que no se ha podido leer)
        lec, t = lee_vc({('GET', f'{V}/vm/vm-102'): (500, b'')}, pedidos={'vm-101': 200, 'vm-102': 100})
        detalles = [r for r in t.rutas if r.count('/') == 4 and r.startswith(f'{V}/vm/')]
        self.assertEqual(detalles, [f'{V}/vm/vm-103', f'{V}/vm/vm-102', f'{V}/vm/vm-101'])
        self.assertEqual(lec.pedidas, ['vm-103', 'vm-102', 'vm-101'])
        self.assertEqual([v.ref for v in lec.virtuales], ['vm-101', 'vm-102', 'vm-103'])      # en el orden de la API
        lec, t = lee_pve(pedidos={'100': 5})
        self.assertEqual([r for r in t.rutas if r.endswith('/config')],
                         [f'{P}/nodes/pve2/qemu/101/config', f'{P}/nodes/pve1/lxc/200/config',
                          f'{P}/nodes/pve1/qemu/100/config'])
        self.assertEqual(lec.pedidas, ['101', '200', '100'])

    def test_sin_vmware_tools_o_sin_permiso_se_lee_igual(self):
        cambios = {('GET', f'{V}/vm/vm-101/guest/identity'): (503, js({'error_type': 'SERVICE_UNAVAILABLE'}))}
        lec, _ = lee_vc(cambios)
        self.assertEqual((lec.virtuales[0].sistema, lec.virtuales[0].tarjetas[0].ips, lec.avisos),
                         ('Ubuntu', [], []))
        lec, _ = lee_vc({('GET', f'{V}/vm/vm-101/guest/identity'): (403, b'')})
        self.assertIn('La cuenta no puede leer lo que da VMware Tools (403)', lec.avisos[0])
        # el detalle de una que no se puede leer: se queda con lo de la lista, sin su UUID (su ID de vCenter, «vm-102»,
        # no es estable: se repite entre un vCenter y otro), y lo dice
        lec, _ = lee_vc({('GET', f'{V}/vm/vm-102'): (404, b'')})
        app02 = lec.virtuales[1]
        self.assertEqual((app02.id, app02.ref, app02.completa, app02.memoria_mb, app02.macs),
                         ('', 'vm-102', False, 2048, []))
        self.assertIn('No se ha podido leer el detalle de 1 virtual («app02»)', lec.avisos[0])

    def test_si_se_acaba_el_plazo_lo_leido_vale_y_la_sesion_se_cierra(self):
        lec, t = lee_cortada(vcenter.Cliente, VCENTER, f'{V}/vm/vm-102', acceso_vc(), cluster='CPD Principal')
        self.assertEqual([(v.nombre, v.id, v.completa) for v in lec.virtuales],
                         [('app01', UUID_101, True), ('app02', '', False), ('app03', '', False)])
        self.assertNotIn(f'{V}/vm/vm-103', t.rutas)
        self.assertEqual(len(lec.avisos), 1)
        self.assertIn('Se ha acabado el plazo de la lectura (100 s) antes de leer el detalle de 2 virtuales '
                      '(«app02», «app03»)', lec.avisos[0])
        # la sesión se cierra con su propio plazo, aunque se haya acabado el de la lectura
        self.assertEqual(t.pedidas[-1][:2], ('DELETE', '/api/session'))
        self.assertEqual(t.plazos, [vcenter.CIERRE])

    def test_la_sesion_https_con_otro_plazo(self):
        sesion = api_https.Sesion(api_https.Destino('127.0.0.1', 1, '', 10.0, 0).con_plazo(0.001))
        time.sleep(0.01)
        self.assertLessEqual(sesion.destino.queda(), 0)
        sesion.con_plazo(5)
        self.assertGreater(sesion.destino.queda(), 4)

    def test_los_errores(self):
        casos = [
            ({('POST', '/api/session'): (403, b'')}, 'no deja leer a la cuenta (403)', A.SIN_PERMISO[A.VCENTER]),
            ({('POST', '/api/session'): (404, b'')}, 'Un ESXi suelto no la tiene', A.PERFIL),
            ({('POST', '/api/session'): (302, b'')}, 'redirección (HTTP 302), que no se sigue', ''),
            ({('POST', '/api/session'): (201, js({'value': SESION}))}, 'no da un ID de sesión que valga', ''),
            ({('POST', '/api/session'): (201, js('con espacios'))}, 'no da un ID de sesión que valga', ''),
            ({('GET', f'{V}/cluster'): (401, b'')}, 'ha cerrado la sesión a media lectura', ''),
            ({('GET', f'{V}/cluster'): (200, js([]))}, 'vCenter no tiene ningún clúster', A.SIN_PERMISO[A.VCENTER]),
            ({('GET', f'{V}/vm?clusters=domain-c8'): (400, b'')}, '¿tiene el clúster más de 4000 virtuales?', ''),
        ]
        for cambios, texto, corregir in casos:
            with self.subTest(texto):
                with self.assertRaises(A.ErrorHipervisor) as e:
                    lee_vc(cambios)
                self.assertIn(texto, str(e.exception))
                self.assertEqual(e.exception.corregir, corregir)
                self.assertNotIn(CONTRASENA, str(e.exception))


class SoloLee(SimpleTestCase):
    """Los clientes solo piden lo de su lista cerrada (GET; en vCenter, además, abrir y cerrar la sesión), y todo lo
    que sale pasa por una sola puerta."""

    def test_proxmox_solo_get_de_sus_rutas(self):
        for metodo, ruta in [('POST', f'{P}/version'), ('PUT', f'{P}/nodes'), ('DELETE', f'{P}/nodes'),
                             ('GET', f'{P}/nodes/pve1/qemu/100/status/start'),
                             ('GET', f'{P}/nodes/pve1/qemu/100/agent/exec'),
                             ('GET', f'{P}/nodes/pve1/qemu/100/vncproxy'), ('GET', f'{P}/access/users'),
                             ('GET', f'{P}/nodes/pve1/../../access/users'), ('GET', f'{P}/version?x=1'),
                             ('GET', f'{P}/nodes\n'), ('GET', f'{P}/version\n'), ('GET', '/api2/extjs/version')]:
            with self.subTest(metodo=metodo, ruta=ruta):
                self.assertFalse(proxmox.permitida(metodo, ruta))
        cliente = proxmox.Cliente(acceso_pve(), Transporte(PROXMOX))
        with self.assertRaisesRegex(A.ErrorHipervisor, 'no está en lo que la aplicación puede pedir'):
            cliente._pide(f'{P}/nodes/pve1/qemu/100/status/start')
        self.assertEqual(cliente.transporte.pedidas, [])

    def test_vcenter_solo_get_y_su_sesion(self):
        for metodo, ruta in [('POST', f'{V}/vm/vm-101/power?action=start'), ('PATCH', f'{V}/vm/vm-101'),
                             ('DELETE', f'{V}/vm/vm-101'), ('POST', f'{V}/vm'), ('PUT', '/api/session'),
                             ('GET', f'{V}/vm/vm-101/console'), ('GET', f'{V}/vm/vm-1/../../x'),
                             ('GET', f'{V}/vm?names=app01'), ('POST', '/rest/com/vmware/cis/session'),
                             ('GET', f'{V}/cluster\n')]:
            with self.subTest(metodo=metodo, ruta=ruta):
                self.assertFalse(vcenter.permitida(metodo, ruta))
        cliente = vcenter.Cliente(acceso_vc(), Transporte(VCENTER))
        with self.assertRaisesRegex(A.ErrorHipervisor, 'no está en lo que la aplicación puede pedir'):
            cliente._manda('POST', f'{V}/vm/vm-101/power?action=stop', {})
        self.assertEqual(cliente.transporte.pedidas, [])

    def test_una_sola_puerta_en_cada_cliente(self):
        carpeta = Path(__file__).parent / 'hipervisores'
        for nombre, puerta in (('proxmox.py', '_pide'), ('vcenter.py', '_manda')):
            with self.subTest(nombre):
                codigo = (carpeta / nombre).read_text(encoding='utf-8')
                llamadas = re.findall(r'\btransporte\.pide\(', codigo)
                self.assertEqual(len(llamadas), 1)
                # y está dentro de la puerta, que antes mira la lista
                cuerpo = codigo.split(f'def {puerta}(', 1)[1].split('\n    def ', 1)[0]
                self.assertIn('self.transporte.pide(', cuerpo)
                self.assertIn('permitida(', cuerpo.split('self.transporte.pide(', 1)[0])
        for nombre in ('acceso.py', 'aplica.py', 'lectura.py', 'ronda.py', '__init__.py'):
            codigo = (carpeta / nombre).read_text(encoding='utf-8')
            self.assertNotRegex(codigo, r'\.pide\(|api_https\.post\(|http\.client|urllib|socket\.')


class JSONEstricto(SimpleTestCase):
    def test_lo_que_no_vale(self):
        for datos in (b'{"a": NaN}', b'{"a": Infinity}', b'{"a": 1, "a": 2}', b'\xef\xbb\xbf{"a": 1}',
                      b'{"a": "\xff"}', b'[' * 40 + b']' * 40, b'{"a": 1} x', b''):
            with self.subTest(datos=datos[:20]):
                with self.assertRaisesRegex(A.ErrorHipervisor, 'no es JSON válido'):
                    A.json_de(datos, '/version')
        anidado = A.json_de(b'[' * 30 + b']' * 30, 'x')        # lo que sí puede venir
        for _ in range(29):
            anidado = anidado[0]
        self.assertEqual(anidado, [])
        self.assertEqual(A.json_de(b'{"a": [1, "\\u00f1"]}'), {'a': [1, 'ñ']})

    def test_textos_numeros_y_macs(self):
        self.assertEqual(A.texto('  dos\t espacios\n'), 'dos espacios')
        self.assertEqual(A.texto(True), '')
        self.assertEqual(A.texto({'a': 1}), '')
        self.assertEqual(A.texto(12), '12')
        self.assertEqual(A.numero(4.0, 1, 10), 4)
        self.assertIsNone(A.numero(4.5, 1, 10))
        self.assertIsNone(A.numero(True, 0, 10))
        self.assertIsNone(A.numero(11, 1, 10))
        self.assertEqual(A.mac('02-00-00-00-01-AA'), '02:00:00:00:01:aa')
        self.assertEqual(A.mac('00:00:00:00:00:00'), '')
        self.assertEqual(A.mac('x' * 100), '')

    def test_el_acceso_no_ensena_el_secreto(self):
        acceso = acceso_pve()
        self.assertNotIn(SECRETO, repr(acceso))
        self.assertNotIn(SECRETO, str(acceso))
        self.assertNotIn(CONTRASENA, repr(acceso_vc()))

    def test_lo_que_no_vale_del_acceso(self):
        casos = [(acceso_pve(servidor=''), 'falta el servidor'),
                 (acceso_pve(servidor='https://pve1.example.org'), 'no es un nombre ni una IP'),
                 (acceso_pve(usuario='inventario@pve'), 'no es usuario@reino!nombre'),
                 (acceso_pve(secreto='con espacio'), 'el secreto del token tiene espacios'),
                 (acceso_pve(secreto=''), 'falta el secreto del token'),
                 (acceso_vc(usuario='a:b'), 'lleva «:»'),
                 (acceso_vc(secreto='dos\nlineas'), 'saltos de línea'),
                 (acceso_vc(usuario=''), 'falta el usuario')]
        for acceso, texto in casos:
            with self.subTest(texto):
                with self.assertRaisesRegex(A.ErrorHipervisor, texto) as e:
                    acceso.comprueba()
                self.assertEqual(e.exception.corregir, A.PERFIL)

    def test_el_id_del_token(self):
        self.assertTrue(A.token_valido(TOKEN))
        for malo in ('inventario@pve', 'inventario!lectura', f'{TOKEN}\n', f' {TOKEN}', 'a b@pve!lectura',
                     'inventario@pve!lectura=secreto', 'inventario@pve!1lectura', ''):
            with self.subTest(malo):
                self.assertFalse(A.token_valido(malo))

    def test_el_servidor(self):
        for escrito, guardado in (('PVE1.Example.org.', 'pve1.example.org'), (' 192.0.2.11 ', '192.0.2.11'),
                                  ('[2001:db8::11]', '2001:db8::11'), ('', '')):
            self.assertEqual(api_https.normaliza_servidor(escrito), guardado)
        # una IPv4 mal escrita (la resolución de nombres lee «0x7f.1» como 127.0.0.1) no es un nombre
        for malo in ('https://pve1.example.org', 'pve1.example.org:8006', 'pve1.example.org/api2', 'con espacio',
                     '-pve.example.org', 'a' * 300, '0x7f.1', '0x7f000001', '127.1', '1.2.3.4.5'):
            with self.subTest(malo):
                with self.assertRaises(ValueError):
                    api_https.normaliza_servidor(malo)


# ---------------------------------------------------------------------------------------------------- por la red
class _Manejador(BaseHTTPRequestHandler):
    protocol_version = 'HTTP/1.1'           # keep-alive

    def _responde(self):
        largo = int(self.headers.get('Content-Length') or 0)
        cuerpo = self.rfile.read(largo) if largo else b''
        s = self.server
        s.peticiones.append({'metodo': self.command, 'ruta': self.path, 'cabeceras': dict(self.headers),
                             'cuerpo': cuerpo, 'conexion': id(self.connection)})
        if self.headers.get('Authorization') != f'PVEAPIToken={TOKEN}={SECRETO}':
            estado, datos = 401, b''
        elif self.command != 'GET':
            estado, datos = 501, b''
        else:
            r = s.respuestas.get(self.path)
            estado, datos = (404, b'') if r is None else (r if isinstance(r, tuple) else (200, r))
        self.send_response(estado)
        self.send_header('Content-Type', 'application/json')
        self.send_header('Content-Length', str(len(datos)))
        if s.cierra_sin_avisar:
            self.close_connection = True        # la cierra sin decirlo (como un servidor tras un rato sin usarla)
        self.end_headers()
        self.wfile.write(datos)

    do_GET = do_POST = do_DELETE = do_PUT = _responde

    def log_message(self, *args):
        pass


class _Servidor(ThreadingHTTPServer):
    daemon_threads = True

    def handle_error(self, request, client_address):
        pass


@contextlib.contextmanager
def proxmox_de_mentira(cert_pem, clave_pem, respuestas=None, cierra_sin_avisar=False):
    """Un nodo de Proxmox VE de mentira en 127.0.0.1 (puerto libre), con ese certificado: (servidor, puerto)."""
    with tempfile.TemporaryDirectory() as d:
        Path(d, 'cert.pem').write_bytes(cert_pem)
        Path(d, 'clave.pem').write_bytes(clave_pem)
        contexto = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        contexto.load_cert_chain(Path(d, 'cert.pem'), Path(d, 'clave.pem'))
    servidor = _Servidor(('127.0.0.1', 0), _Manejador)
    servidor.peticiones, servidor.respuestas = [], respuestas or PROXMOX
    servidor.cierra_sin_avisar = cierra_sin_avisar
    servidor.socket = contexto.wrap_socket(servidor.socket, server_side=True)
    hilo = threading.Thread(target=servidor.serve_forever, kwargs={'poll_interval': 0.05}, daemon=True)
    hilo.start()
    try:
        yield servidor, servidor.server_address[1]
    finally:
        servidor.shutdown()
        servidor.server_close()


class PorLaRed(SimpleTestCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        _, _, cls.cert, cls.clave, der = _certificado('pve1.example.org', ip='127.0.0.1')
        cls.huella = api_https.huella_de(der)
        cls.huella_otra = api_https.huella_de(_certificado('otro.example.org')[4])
        # el servidor de mentira está en 127.0.0.1, que en la aplicación no vale (IPDelServidor)
        cls.enterClassContext(api_https.bucle_local_en_pruebas())

    def acceso(self, puerto, **datos):
        return acceso_pve(servidor='127.0.0.1', puerto=puerto, **datos)

    def test_con_la_huella_del_perfil_se_lee_por_una_sola_conexion(self):
        with proxmox_de_mentira(self.cert, self.clave) as (servidor, puerto):
            lec = proxmox.lee(self.acceso(puerto, huella=self.huella))
        self.assertEqual((lec.nombre, len(lec.virtuales), lec.virtuales[0].macs[0]),
                         ('pve-cpd', 3, '02:00:00:00:01:00'))
        self.assertEqual({p['metodo'] for p in servidor.peticiones}, {'GET'})
        self.assertEqual(len({p['conexion'] for p in servidor.peticiones}), 1)      # keep-alive
        self.assertGreater(len(servidor.peticiones), 5)
        for p in servidor.peticiones:
            self.assertNotIn(SECRETO, p['ruta'])
            self.assertEqual(p['cuerpo'], b'')

    def test_si_cierra_la_conexion_sin_avisar_se_abre_otra(self):
        with proxmox_de_mentira(self.cert, self.clave, cierra_sin_avisar=True) as (servidor, puerto):
            lec = proxmox.lee(self.acceso(puerto, huella=self.huella))
        self.assertEqual(len(lec.virtuales), 3)
        self.assertGreater(len({p['conexion'] for p in servidor.peticiones}), 1)

    def test_con_otra_huella_no_se_manda_nada(self):
        with proxmox_de_mentira(self.cert, self.clave) as (servidor, puerto):
            with self.assertRaises(A.ErrorHipervisor) as e:
                proxmox.lee(self.acceso(puerto, huella=self.huella_otra))
        self.assertIn('el certificado que presenta no es el de la huella del perfil', str(e.exception))
        self.assertEqual((e.exception.huella, e.exception.certificado), (self.huella, A.CERTIFICADO_OTRO))
        self.assertEqual(e.exception.corregir, A.CORREGIR_CERTIFICADO[A.CERTIFICADO_OTRO])
        self.assertEqual(servidor.peticiones, [])
        self.assertNotIn(SECRETO, str(e.exception))

    def test_sin_huella_uno_autofirmado_dice_su_huella(self):
        with proxmox_de_mentira(self.cert, self.clave) as (servidor, puerto):
            with self.assertRaises(A.ErrorHipervisor) as e:
                proxmox.lee(self.acceso(puerto))
        self.assertIn(self.huella, str(e.exception))
        self.assertEqual(e.exception.certificado, A.CERTIFICADO_SIN_COMPROBAR)
        self.assertEqual(servidor.peticiones, [])

    def test_una_respuesta_que_pasa_del_tope_no_se_lee(self):
        grande = pve([{'vmid': n, 'name': 'x' * 100, 'node': 'pve1', 'type': 'qemu'} for n in range(1, 200)])
        with proxmox_de_mentira(self.cert, self.clave, {**PROXMOX, f'{P}/cluster/resources?type=vm': grande}) as \
                (servidor, puerto), mock.patch.object(A, 'MAXIMO_RESPUESTA', 4096):
            with self.assertRaisesRegex(A.ErrorHipervisor, 'su respuesta pasa de 0.00390625 MB: no se lee'):
                proxmox.lee(self.acceso(puerto, huella=self.huella))

    def test_un_token_que_no_vale(self):
        with proxmox_de_mentira(self.cert, self.clave) as (servidor, puerto):
            with self.assertRaises(A.ErrorHipervisor) as e:
                proxmox.lee(self.acceso(puerto, huella=self.huella, secreto='otro-secreto-que-no-vale'))
        self.assertIn('rechaza el token (401)', str(e.exception))
        self.assertEqual(len(servidor.peticiones), 1)

    def test_la_sesion_solo_manda_sus_metodos(self):
        with api_https.Sesion(api_https.Destino('127.0.0.1', 1, '', 1.0, 0)) as s:
            with self.assertRaisesRegex(api_https.ErrorHTTPS, 'el método PUT no está entre los que la aplicación'):
                s.pide('PUT', '/api2/json/nodes')


class IPDelServidor(SimpleTestCase):
    """La IP a la que lleva el servidor de un hipervisor (que puede ser un nombre: lo resuelve el DNS) se mira al abrir
    la conexión, antes del saludo TLS y de mandar nada: ni del propio servidor, ni de enlace local, de multidifusión o
    sin especificar; y una pública, solo con la huella del certificado en el perfil."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        _, _, cls.cert, cls.clave, der = _certificado('pve1.example.org', ip='127.0.0.1')
        cls.huella = api_https.huella_de(der)

    def test_un_nombre_que_lleva_al_propio_servidor_no_vale(self):
        # pve1.example.org, en el DNS, apunta a 127.0.0.1 (el servidor del inventario): no se le manda nada, ni con la
        # huella de su certificado
        with proxmox_de_mentira(self.cert, self.clave) as (servidor, puerto):
            bucle = [(2, 1, 6, '', ('127.0.0.1', puerto))]
            for huella in ('', self.huella):
                with self.subTest(huella=huella), mock.patch('socket.getaddrinfo', return_value=bucle):
                    with self.assertRaises(A.ErrorHipervisor) as e:
                        proxmox.lee(acceso_pve(puerto=puerto, huella=huella))
                    self.assertIn('pve1.example.org (en 127.0.0.1) es una dirección de bucle local (el propio '
                                  'servidor): ahí no se mandan las credenciales del perfil. No se le ha mandado nada',
                                  str(e.exception))
                    self.assertEqual((e.exception.corregir, e.exception.certificado), (A.PERFIL, ''))
                    self.assertNotIn(SECRETO, str(e.exception))
            # la de vCenter, igual (y su sesión ni se abre)
            with mock.patch('socket.getaddrinfo', return_value=bucle):
                with self.assertRaisesRegex(A.ErrorHipervisor, r'vcenter.example.org \(en 127.0.0.1\) es una '
                                                               'dirección de bucle local'):
                    vcenter.lee(acceso_vc(puerto=puerto), 'CPD Principal')
        self.assertEqual(servidor.peticiones, [])

    def test_las_que_no_son_de_un_equipo(self):
        import ipaddress
        for ip in ('127.0.0.1', '127.0.1.1', '::1', '0.0.0.0', '::', '169.254.169.254', 'fe80::1', '224.0.0.1',
                   'ff02::1', '240.0.0.1'):
            with self.subTest(ip):
                self.assertTrue(api_https.no_es_de_un_equipo(ipaddress.ip_address(ip)))
        for ip in ('192.0.2.21', '198.51.100.7', '10.20.0.5', '2001:db8::21'):
            with self.subTest(ip):
                self.assertEqual(api_https.no_es_de_un_equipo(ipaddress.ip_address(ip)), '')
        # en las pruebas, la de bucle local vale (sus servidores de mentira); las demás, tampoco
        with api_https.bucle_local_en_pruebas():
            self.assertEqual(api_https.no_es_de_un_equipo(ipaddress.ip_address('127.0.0.1')), '')
            self.assertTrue(api_https.no_es_de_un_equipo(ipaddress.ip_address('169.254.169.254')))
        self.assertTrue(api_https.no_es_de_un_equipo(ipaddress.ip_address('127.0.0.1')))

    def test_una_ip_publica_solo_con_huella(self):
        import ipaddress
        publica = ipaddress.ip_address('203.0.113.21')      # (de documentación: aquí, como si fuera pública)
        es_publica = mock.patch.object(ipaddress.IPv4Address, 'is_global', new=property(lambda ip: True))
        en_la_publica = mock.patch.object(api_https, '_ip_del_par', return_value=publica)
        with api_https.bucle_local_en_pruebas(), proxmox_de_mentira(self.cert, self.clave) as (servidor, puerto), \
                es_publica, en_la_publica:
            # sin huella: no se manda nada, y el error dice la huella que presenta (para compararla y copiarla)
            with self.assertRaises(A.ErrorHipervisor) as e:
                proxmox.lee(acceso_pve(servidor='127.0.0.1', puerto=puerto))
            self.assertIn('127.0.0.1 (en 203.0.113.21) es una IP pública y el perfil no tiene la huella de su '
                          'certificado', str(e.exception))
            self.assertIn(f'La huella SHA-256 del certificado que presenta es {self.huella}', str(e.exception))
            self.assertEqual((e.exception.huella, e.exception.certificado), (self.huella, A.CERTIFICADO_SIN_COMPROBAR))
            self.assertEqual(servidor.peticiones, [])
            # con la huella del perfil, se lee
            lec = proxmox.lee(acceso_pve(servidor='127.0.0.1', puerto=puerto, huella=self.huella))
        self.assertEqual(len(lec.virtuales), 3)
        self.assertTrue(servidor.peticiones)
        # sin comprobar su IP (la de un cortafuegos, que se elige antes: probar.donde_api), no se mira
        destino = api_https.Destino('127.0.0.1', 1, '', 1.0, 0)
        self.assertFalse(destino.comprueba_ip)
        self.assertTrue(acceso_pve().destino().comprueba_ip)

    def test_lo_de_las_pruebas_no_lo_usa_la_aplicacion(self):
        raiz = Path(__file__).resolve().parent.parent
        usan = [str(f.relative_to(raiz)) for f in raiz.glob('*/**/*.py')
                if not f.name.startswith('tests') and 'migrations' not in f.parts
                and 'bucle_local_en_pruebas' in f.read_text(encoding='utf-8')]
        self.assertEqual(usan, ['escaner/api_https.py'])


class ConOtroPlazo(SimpleTestCase):
    """Sesion.con_plazo llega también a la conexión que ya está abierta: el DELETE de la sesión de vCenter sale aunque
    se haya acabado el plazo de la lectura, sin reintentos."""

    def test_la_conexion_abierta_espera_con_el_nuevo(self):
        _, _, cert, clave, der = _certificado('pve1.example.org', ip='127.0.0.1')
        cabeceras = {'Authorization': f'PVEAPIToken={TOKEN}={SECRETO}'}
        with proxmox_de_mentira(cert, clave) as (servidor, puerto):
            destino = api_https.Destino('127.0.0.1', puerto, api_https.huella_de(der), 5.0, 0).con_plazo(0.5)
            with api_https.Sesion(destino) as s:
                self.assertEqual(s.pide('GET', f'{P}/version', None, cabeceras)[0], 200)
                time.sleep(0.6)                 # se acaba el plazo de la lectura con la conexión abierta
                s.con_plazo(5)                  # como vcenter.Cliente._cierra
                s.pide('DELETE', '/api/session', None, cabeceras)
        self.assertEqual([(p['metodo'], p['ruta']) for p in servidor.peticiones],
                         [('GET', f'{P}/version'), ('DELETE', '/api/session')])
        self.assertEqual(len({p['conexion'] for p in servidor.peticiones}), 1)      # por la misma conexión
