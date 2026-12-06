"""
Lectura por SNMP: la tabla de MACs de los Cisco VLAN a VLAN, las credenciales que no valen (sin que salga la clave)
y el cliente de pysnmp sin un agente (sus tipos, la autenticación, el contexto de cada VLAN y lo que hacen get y walk
con lo que responde pysnmp; y, con el bulk_walk_cmd de verdad sobre un agente de mentira, un noSuchName y un OID que no
avanza, también en la lectura entera). Todo inventado.
"""
import asyncio
import io
import traceback
from unittest import mock

import pysnmp.hlapi.v3arch.asyncio as h
from django.core.management import CommandError, call_command
from django.test import SimpleTestCase
from pyasn1.type import univ
from pyasn1.type.error import ValueConstraintError
from pysnmp.error import PySnmpError
from pysnmp.hlapi.v3arch.asyncio import cmdgen
from pysnmp.proto import errind, rfc1902, rfc1905

from . import lectura as L
from .cliente import AUTH, PRIV, Cliente, Credenciales, ErrorSNMP, FuenteFija, _oid, _valor
from .tests import falla_en, lee, mac_indice, switch_cisco
from .tests_arp_vlan import grabacion, por_ip

V3 = dict(version='3', usuario='lector', auth='SHA', auth_clave='secreta-auth-1', priv='AES',
          priv_clave='secreta-priv-1')


def con_mac_en_la_vlan_1(fuente):
    """El Cisco de las pruebas con una MAC en la VLAN 1: sale sin comunidad@vlan (la tabla de por defecto) y con
    comunidad@1."""
    m = mac_indice('02:dd:00:00:00:01')
    vlan_1 = {f'{L.PUERTO_A_IF}.48': 10148, f'{L.FDB_PUERTO}.{m}': 48, f'{L.FDB_ESTADO}.{m}': 3}
    fuente.datos.update({_oid(k): v for k, v in vlan_1.items()})
    fuente.vlans[1] = vlan_1
    return fuente


class SinAccesoPorVlan(FuenteFija):
    """Un Cisco que no deja leer esas VLANs con comunidad@vlan (o contexto vlan-N)."""

    def __init__(self, fuente, vlans):
        super().__init__({}, fuente.vlans)
        self.datos, self.sin_acceso = fuente.datos, set(vlans)

    def en_vlan(self, vlan):
        if vlan not in self.sin_acceso:
            return super().en_vlan(vlan)
        fuente = FuenteFija({})

        async def walk(oid):
            raise ErrorSNMP('no responde: ¿la IP, el puerto, la comunidad o un firewall?')
        fuente.walk = walk
        return fuente


class MacsDeCiscoPorVlan(SimpleTestCase):
    def macs(self, r):
        return sorted((m.mac, m.interfaz, m.vlan) for m in r.macs)

    def test_lee_cada_vlan_aunque_la_de_por_defecto_tenga_macs(self):
        # antes, con una sola MAC en la VLAN 1 ya no se leían las demás
        r = lee(con_mac_en_la_vlan_1(switch_cisco()))
        self.assertEqual(self.macs(r), [
            ('02:bb:00:00:00:01', 10101, 10), ('02:bb:00:00:00:03', 10148, 20), ('02:cc:00:00:00:09', 10148, 10),
            ('02:dd:00:00:00:01', 10148, 1)])                  # la de la VLAN 1, una vez y con su VLAN
        self.assertEqual(r.avisos, [])

    def test_sin_vtp_lee_la_tabla_de_por_defecto(self):
        fuente = con_mac_en_la_vlan_1(switch_cisco())
        for k in [k for k in fuente.datos if k[:len(_oid(L.CISCO_VLANS))] == _oid(L.CISCO_VLANS)]:
            del fuente.datos[k]
        self.assertEqual(self.macs(lee(fuente)), [('02:dd:00:00:00:01', 10148, None)])

    def test_una_vlan_sin_acceso_no_tira_las_demas(self):
        r = lee(SinAccesoPorVlan(con_mac_en_la_vlan_1(switch_cisco()), {20}))
        self.assertEqual([m[2] for m in self.macs(r)], [10, 10, 1])
        self.assertEqual(len(r.avisos), 1)
        self.assertIn('VLAN 20: no se ha podido leer', r.avisos[0])

    def test_si_no_se_deja_leer_ninguna_vlan_sale_la_de_por_defecto(self):
        r = lee(SinAccesoPorVlan(con_mac_en_la_vlan_1(switch_cisco()), {1, 10, 20}))
        self.assertEqual(self.macs(r), [('02:dd:00:00:00:01', 10148, None)])
        self.assertEqual(len(r.avisos), 1)
        self.assertIn('No se ha podido leer la tabla de MACs por VLAN', r.avisos[0])


class CredencialesQueNoValen(SimpleTestCase):
    def test_cada_caso_con_su_mensaje_y_sin_la_clave(self):
        for datos, mensaje in [
                ({'comunidad': ''}, 'falta la comunidad'),
                ({'version': '1', 'comunidad': 'publica'}, 'versión de SNMP desconocida'),
                ({**V3, 'usuario': ''}, 'hace falta el usuario'),
                ({**V3, 'auth': 'sha'}, 'protocolo desconocido'),
                ({**V3, 'priv': 'AES512'}, 'protocolo desconocido'),
                ({**V3, 'auth': '', 'auth_clave': ''}, 'no hay cifrado sin autenticación'),
                ({**V3, 'auth_clave': 'corta77'}, 'la clave de autenticación tiene que tener al menos 8'),
                ({**V3, 'priv_clave': 'corta88'}, 'la clave de cifrado tiene que tener al menos 8')]:
            with self.subTest(mensaje), self.assertRaisesMessage(ErrorSNMP, mensaje) as error:
                Cliente('192.0.2.5', Credenciales(**datos))
            self.assertNotIn('corta', str(error.exception))

    def test_las_que_valen(self):
        for datos in ({'comunidad': 'publica'}, V3, {**V3, 'priv': '', 'priv_clave': ''},
                      {'version': '3', 'usuario': 'lector'}):
            Credenciales(**datos).comprueba()


class ErroresDePysnmp(SimpleTestCase):
    """Los errores de pysnmp y pyasn1 repiten el valor que rechazan: no pueden llegar tal cual."""

    def sin_rastro(self, error, *claves):
        completo = ''.join(traceback.format_exception(error))
        for clave in claves:
            self.assertNotIn(clave, completo)
        self.assertIsNone(error.__cause__)
        self.assertTrue(error.__suppress_context__)

    def test_una_clave_que_pysnmp_rechaza(self):
        # de verdad, sin pasar por comprueba(): pysnmp la rechaza antes de mandar nada
        async def pide():
            async with Cliente('127.0.0.1', Credenciales(**V3, puerto=9, espera=0.1, reintentos=0)) as cliente:
                cliente.credenciales = Credenciales(**{**V3, 'auth_clave': 'corta77'}, puerto=9, espera=0.1,
                                                    reintentos=0)
                return await cliente.get(L.SYS_NAME)
        with self.assertRaisesMessage(ErrorSNMP, 'pysnmp no acepta estas credenciales') as error:
            asyncio.run(pide())
        self.sin_rastro(error.exception, 'corta77')

    def test_en_un_walk(self):
        async def pide():
            async with Cliente('192.0.2.5', Credenciales(**V3)) as cliente:
                return await cliente.walk(L.IF_NAME)
        with mock.patch.object(h, 'bulk_walk_cmd', side_effect=ValueConstraintError(b'secreta-auth-1')), \
                mock.patch.object(h.UdpTransportTarget, 'create', new=mock.AsyncMock()), \
                self.assertRaises(ErrorSNMP) as error:
            asyncio.run(pide())
        self.sin_rastro(error.exception, 'secreta')

    def test_un_nombre_que_no_existe(self):
        fallo = PySnmpError('Bad IPv4/UDP transport address no-existe.invalid@161: [Errno -2] Name or service '
                            'not known')
        with mock.patch.object(h.UdpTransportTarget, 'create', side_effect=fallo), \
                mock.patch('escaner.management.commands.snmp.getpass', return_value='publica'), \
                self.assertRaisesMessage(CommandError, 'no-existe.invalid: no se encuentra: ¿el nombre o la IP?'):
            call_command('snmp', 'no-existe.invalid', stdout=io.StringIO())


class ClienteSinAgente(SimpleTestCase):
    def test_valores(self):
        for valor, python in [
                (rfc1902.OctetString(b'sw\x00'), b'sw\x00'), (rfc1902.OctetString(bytes.fromhex('02aa00000001')),
                                                               bytes.fromhex('02aa00000001')),
                (rfc1902.IpAddress('192.0.2.1'), '192.0.2.1'), (rfc1902.Counter64(2 ** 40), 2 ** 40),
                (rfc1902.Counter32(7), 7), (rfc1902.Gauge32(1000), 1000), (rfc1902.Integer32(-3), -3),
                (rfc1902.TimeTicks(123456), 123456), (rfc1902.ObjectIdentifier('1.3.6.1.4.1.9.1.1208'),
                                                      '1.3.6.1.4.1.9.1.1208'),
                (rfc1902.Bits(b'\x80'), b'\x80'), (rfc1902.Opaque(b'x'), b'x'),
                (rfc1905.NoSuchInstance(), None), (rfc1905.NoSuchObject(), None), (rfc1905.EndOfMibView(), None),
                (univ.Null(''), None)]:
            with self.subTest(type(valor).__name__):
                self.assertEqual(_valor(valor), python)

    def test_v2c_la_vlan_va_en_la_comunidad(self):
        cliente = Cliente('192.0.2.5', Credenciales(comunidad='publica'))
        self.assertEqual(cliente._autenticacion().communityName, 'publica')
        self.assertEqual(cliente._autenticacion().message_processing_model, 1)          # v2c
        otro = cliente.en_vlan(20)
        self.assertEqual((otro.host, otro.credenciales, otro.contexto), ('192.0.2.5', cliente.credenciales, 20))
        self.assertEqual(otro._autenticacion().communityName, 'publica@20')
        self.assertEqual(otro._contexto().contextName, b'')

    def test_v3_la_vlan_va_en_el_contexto(self):
        cliente = Cliente('192.0.2.5', Credenciales(**V3))
        self.assertEqual(cliente._contexto().contextName, b'')
        self.assertEqual(cliente.en_vlan(10)._contexto().contextName, b'vlan-10')
        u = cliente.en_vlan(10)._autenticacion()
        self.assertEqual((u.userName, u.security_level), ('lector', 'authPriv'))

    def test_cada_protocolo_de_v3(self):
        def usuario(**datos):
            return Cliente('192.0.2.5', Credenciales(version='3', usuario='lector', **datos))._autenticacion()
        autenticaciones = {a: usuario(auth=a, auth_clave='secreta-auth-1').authentication_protocol for a in AUTH}
        cifrados = {p: usuario(auth='SHA', auth_clave='secreta-auth-1', priv=p, priv_clave='secreta-priv-1')
                    .privacy_protocol for p in PRIV}
        self.assertEqual(len(set(autenticaciones.values())), len(AUTH))                # cada uno el suyo
        self.assertEqual(len(set(cifrados.values())), len(PRIV))
        self.assertNotIn(h.usmNoAuthProtocol, autenticaciones.values())
        self.assertNotIn(h.usmNoPrivProtocol, cifrados.values())
        self.assertEqual((autenticaciones['SHA'], autenticaciones['SHA256'], autenticaciones['MD5']),
                         (h.usmHMACSHAAuthProtocol, h.usmHMAC192SHA256AuthProtocol, h.usmHMACMD5AuthProtocol))
        self.assertEqual((cifrados['AES'], cifrados['AES256'], cifrados['DES']),
                         (h.usmAesCfb128Protocol, h.usmAesCfb256Protocol, h.usmDESPrivProtocol))
        self.assertEqual(usuario().security_level, 'noAuthNoPriv')
        self.assertEqual(usuario(auth='SHA', auth_clave='secreta-auth-1').security_level, 'authNoPriv')


def fila(oid, valor):
    """Una fila como las devuelve pysnmp con lookupMib=False: (ObjectName, valor)."""
    return rfc1902.ObjectName(oid), valor


class GetYWalkSinAgente(SimpleTestCase):
    """get() y walk() con respuestas de pysnmp de mentira: en el pipeline no hay snmpd y sin esto no se probaba
    dónde acaba una tabla ni cómo se traducen los errores."""

    def pide(self, metodo, *argumentos, get=None, walk=()):
        async def bloques(*args, **kwargs):
            for bloque in walk:
                yield bloque

        async def pide():
            async with Cliente('192.0.2.5', Credenciales(comunidad='publica')) as cliente:
                return await getattr(cliente, metodo)(*argumentos)
        with mock.patch.object(h.UdpTransportTarget, 'create', new=mock.AsyncMock()), \
                mock.patch.object(h, 'get_cmd', new=mock.AsyncMock(return_value=get)), \
                mock.patch.object(h, 'bulk_walk_cmd', new=bloques):
            return asyncio.run(pide())

    def test_get_con_los_oids_en_texto_y_sin_los_que_no_hay(self):
        r = self.pide('get', L.SYS_NAME, L.SYS_OBJECT, L.SYS_LOCATION, get=(None, rfc1905.errorStatus.clone(0), 0, [
            fila(L.SYS_NAME, rfc1902.OctetString(b'sw-ejemplo')),
            fila(L.SYS_OBJECT, rfc1902.ObjectIdentifier('1.3.6.1.4.1.9.1.1208')),
            fila(L.SYS_LOCATION, rfc1905.NoSuchObject())]))
        self.assertEqual(r, {L.SYS_NAME: b'sw-ejemplo', L.SYS_OBJECT: '1.3.6.1.4.1.9.1.1208'})

    def test_walk_acaba_donde_acaba_la_columna(self):
        bien = rfc1905.errorStatus.clone(0)
        r = self.pide('walk', L.IF_NAME, walk=[
            (None, bien, 0, [fila(f'{L.IF_NAME}.1', rfc1902.OctetString(b'Gi1/0/1')),
                             fila(f'{L.IF_NAME}.2', rfc1905.NoSuchInstance())]),
            # la columna 10 empieza por los mismos números que la 1 (1.3.6.1.2.1.31.1.1.1.1...), pero ya es otra
            (None, bien, 0, [fila(f'{L.IF_NAME}.3', rfc1902.OctetString(b'Gi1/0/3')),
                             fila('1.3.6.1.2.1.31.1.1.1.10.1', rfc1902.Counter64(5)),
                             fila(f'{L.IF_NAME}.4', rfc1902.OctetString(b'no llega'))])])
        self.assertEqual(r, {(1,): b'Gi1/0/1', (3,): b'Gi1/0/3'})

    def test_los_errores_de_pysnmp_en_cristiano(self):
        with self.assertRaisesMessage(ErrorSNMP, 'no responde: ¿la IP, el puerto, la comunidad o un firewall?'):
            self.pide('get', L.SYS_NAME, get=(errind.requestTimedOut, 0, 0, []))
        with self.assertRaisesMessage(ErrorSNMP, 'el equipo responde con error authorizationError (posición 1)'):
            self.pide('walk', L.IF_NAME, walk=[(None, rfc1905.errorStatus.clone(16), 1, [])])

    def test_walk_con_un_oid_que_no_avanza(self):
        # pysnmp 7 no da OidNotIncreasing en bulk_walk_cmd: una respuesta que no acaba más allá de la anterior (el mismo
        # OID, uno de antes, la misma respuesta otra vez) hacía pedir lo mismo sin fin. En la ronda, el equipo entero
        # acababa en error al LIMITE (300 s), y manage.py snmp no acababa nunca
        for siguiente, ultimo in ((['11.2'], '11.2'), (['10.2'], '10.2'), (['10.2', '11.2'], '11.2'),
                                  (['12.5', '10.2'], '10.2')):
            with self.subTest(siguiente=siguiente), \
                    self.assertRaisesMessage(ErrorSNMP, f'el equipo da un OID que no avanza ({L.IF_STACK}.{ultimo})'):
                self.pide('walk', L.IF_STACK, walk=[pila('10.2', '11.2'), pila(*siguiente), pila('12.5')])
        # el de la primera respuesta, el propio OID de la tabla (con un valor: no es la petición que devuelve pysnmp)
        with self.assertRaisesMessage(ErrorSNMP, f'el equipo da un OID que no avanza ({L.IF_STACK})'):
            self.pide('walk', L.IF_STACK, walk=[(None, rfc1905.errorStatus.clone(0), 0,
                                                 [fila(L.IF_STACK, rfc1902.Integer32(1))])])

    def test_walk_con_una_fila_repetida_en_una_respuesta_que_avanza(self):
        # un FortiGate con un snmp-index repetido da una fila dos veces, pero cada respuesta acaba más allá: se lee
        r = self.pide('walk', L.IF_STACK, walk=[pila('10.2', '11.2', '11.2'), pila('11.2', '12.5')])
        self.assertEqual(r, {(10, 2): 1, (11, 2): 1, (12, 5): 1})


def pila(*filas):
    """Una respuesta de bulk_walk_cmd con esas filas de ifStackTable («arriba.abajo»), todas activas."""
    return None, rfc1905.errorStatus.clone(0), 0, [fila(f'{L.IF_STACK}.{f}', rfc1902.Integer32(1)) for f in filas]


def tipo_de_pysnmp(valor):
    """El valor de una FuenteFija como lo daría el agente (los tipos de pysnmp)."""
    if isinstance(valor, bytes):
        return rfc1902.OctetString(valor)
    if isinstance(valor, int):
        return rfc1902.Integer32(valor) if -2 ** 31 <= valor < 2 ** 31 else rfc1902.Counter64(valor)
    partes = valor.split('.')
    if len(partes) == 4 and all(p.isdigit() and int(p) < 256 for p in partes):
        return rfc1902.IpAddress(valor)
    return rfc1902.ObjectIdentifier(valor)


class Agente:
    """Un agente de mentira por debajo de pysnmp: cada GETBULK de bulk_walk_cmd (cmdgen.bulk_cmd) da las filas de una
    FuenteFija que siguen a la que se pide, como un agente de verdad (también las de la tabla siguiente). En las tablas
    de `falla` ({oid: cómo}): 'no_avanza' da el mismo OID que se pide y 'atras' vuelve a las primeras filas de la
    tabla (las dos, como mucho TOPE veces: sin el arreglo, el recorrido acababa y la prueba no se colgaba);
    'nosuchname' da ese error (con 'nosuchname_luego', desde la segunda petición) y 'calla' no responde. Con
    'fin_de_la_vista', la tabla es lo último que deja ver: da noSuchName (como en v1) donde no hay nada detrás.
    A un GETNEXT (next_cmd), la fila que sigue, salvo en 'fin_de_la_vista' detrás de la tabla."""
    TOPE = 300

    def __init__(self, fuente, falla=None):
        self.filas = sorted((k, tipo_de_pysnmp(v)) for k, v in fuente.datos.items())
        self.falla = {_oid(k): v for k, v in (falla or {}).items()}
        self.en_la_tabla = 0            # las peticiones dentro de las tablas de falla
        self.getnext = 0

    def _falla(self, desde):
        return next(((o, c) for o, c in self.falla.items() if desde[:len(o)] == o), (None, None))

    async def next_cmd(self, motor, autenticacion, destino, contexto, *pedido, **op):
        self.getnext += 1
        pedido = cmdgen.VB_PROCESSOR.make_varbinds(motor.cache, pedido)       # como el next_cmd de pysnmp
        desde = tuple(pedido[0][0])
        tabla, como = self._falla(desde)
        siguiente = next(((k, v) for k, v in self.filas if k > desde), None)
        if siguiente is None or (como == 'fin_de_la_vista' and siguiente[0][:len(tabla)] != tabla):
            return None, 2, 1, tuple(pedido)
        return None, 0, 0, ((rfc1902.ObjectName(siguiente[0]), siguiente[1]),)

    async def bulk_cmd(self, motor, autenticacion, destino, contexto, no_repetidores, repeticiones, *pedido, **op):
        desde = tuple(pedido[0][0])
        tabla, como = self._falla(desde)
        if como is not None:
            self.en_la_tabla += 1
        if como == 'calla':
            return errind.requestTimedOut, 0, 0, []
        if como == 'nosuchname' or (como == 'nosuchname_luego' and self.en_la_tabla > 1):
            return None, 2, 1, []
        if como == 'fin_de_la_vista':
            filas = [(rfc1902.ObjectName(k), v) for k, v in self.filas if k > desde and k[:len(tabla)] == tabla]
            return (None, 0, 0, filas[:repeticiones]) if filas else (None, 2, 1, [])
        if como == 'no_avanza' and self.en_la_tabla <= self.TOPE:
            return None, 0, 0, [(rfc1902.ObjectName(desde), rfc1902.Integer32(1))] * repeticiones
        if como == 'atras' and self.en_la_tabla <= self.TOPE:
            desde = tabla
        filas = [(rfc1902.ObjectName(k), v) for k, v in self.filas if k > desde][:repeticiones]
        if len(filas) < repeticiones:
            filas.append((rfc1902.ObjectName(filas[-1][0] if filas else desde), rfc1905.endOfMibView))
        return None, 0, 0, filas


def con_el_agente(agente, corrutina, repeticiones=Cliente.REPETICIONES):
    """corrutina(cliente) con un cliente.Cliente de verdad (su walk, con el bulk_walk_cmd de pysnmp) sobre el agente."""
    async def pide():
        async with Cliente('192.0.2.5', Credenciales(comunidad='publica')) as cliente:
            return await corrutina(cliente)
    with mock.patch.object(h.UdpTransportTarget, 'create', new=mock.AsyncMock()), \
            mock.patch.object(cmdgen, 'bulk_cmd', new=agente.bulk_cmd), \
            mock.patch.object(h, 'next_cmd', new=agente.next_cmd), \
            mock.patch.object(Cliente, 'REPETICIONES', repeticiones):
        return asyncio.run(pide())


class WalkConPysnmp(SimpleTestCase):
    """walk() con el bulk_walk_cmd de verdad de pysnmp (en el pipeline no hay snmpd), sobre un agente de mentira: lo
    que hace pysnmp con un noSuchName, que walk() da como el final de la tabla (en SNMP v1, «no hay nada detrás»), y
    una respuesta que no avanza."""

    def walk(self, falla):
        self.agente = Agente(grabacion(), {L.IF_STACK: falla})
        return con_el_agente(self.agente, lambda cliente: cliente.walk(L.IF_STACK), repeticiones=4)

    def test_un_nosuchname_acaba_la_tabla(self):
        # pysnmp lo esconde: da otra vez la respuesta anterior (la misma lista) y acaba; en la primera petición, la
        # propia petición (el OID de la tabla, sin valor). No es un OID que no avanza: si de verdad no hay más (un
        # GETNEXT desde la última fila también da noSuchName), la tabla acaba ahí, entera
        self.assertEqual(self.walk('fin_de_la_vista'), asyncio.run(grabacion().walk(L.IF_STACK)))
        self.assertGreater(self.agente.en_la_tabla, 2)
        self.assertEqual(self.agente.getnext, 1)
        # en la primera petición, sin fila de la que seguir: ninguna (sin GETNEXT)
        self.assertEqual(self.walk('nosuchname'), {})
        self.assertEqual((self.agente.en_la_tabla, self.agente.getnext), (1, 0))

    def test_un_nosuchname_a_media_tabla_es_un_error(self):
        # y si el GETNEXT da otra fila de la tabla, el equipo la ha cortado: ni media tabla sin avisar (en ifStackTable,
        # un puerto de debajo que no es) ni pedirla otra vez
        with self.assertRaisesMessage(ErrorSNMP, 'el equipo corta la tabla con un error noSuchName (sigue detrás de '
                                                 f'{L.IF_STACK}.5.4)'):
            self.walk('nosuchname_luego')
        self.assertEqual((self.agente.en_la_tabla, self.agente.getnext), (2, 1))

    def test_una_respuesta_que_no_avanza_acaba_enseguida(self):
        for como, ultimo in (('no_avanza', L.IF_STACK), ('atras', f'{L.IF_STACK}.5.4')):
            with self.subTest(como):
                with self.assertRaisesMessage(ErrorSNMP, f'el equipo da un OID que no avanza ({ultimo})'):
                    self.walk(como)
                self.assertLessEqual(self.agente.en_la_tabla, 2)       # sin pedir lo mismo otra vez


class LecturaConPysnmp(SimpleTestCase):
    """La lectura entera (lectura.lee) con el walk de verdad (cliente.Cliente y bulk_walk_cmd de pysnmp) sobre un
    agente de mentira con el FortiGate de tests_arp_vlan: un error de SNMP en ifStackTable, que solo afina lo leído,
    es un aviso y no un error del equipo (Lector._opcional); en una tabla de las que sale una parte, de todo el
    equipo. Así se prueba lo que da el cliente de verdad, no un error puesto a mano (tests.falla_en)."""

    def lee(self, falla, **op):
        fuente = grabacion()
        self.agente = Agente(fuente, falla)

        async def lectura(cliente):
            cliente.get = fuente.get            # lo que se prueba son los walks
            return await L.lee(cliente)
        return con_el_agente(self.agente, lectura, **op)

    def test_un_oid_que_no_avanza_en_ifstacktable(self):
        lectura = self.lee({L.IF_STACK: 'no_avanza'})
        self.assertEqual(lectura.avisos, [f'No se ha podido leer ifStackTable (el equipo da un OID que no avanza '
                                          f'({L.IF_STACK})): las entradas ARP de las VLANs van sin el puerto de '
                                          'debajo.'])
        self.assertEqual(self.agente.en_la_tabla, 1)
        # lo demás, como sin la pila: la tabla ARP, sin el puerto de debajo
        sin_pila = lee(falla_en(grabacion(), L.IF_STACK))
        self.assertEqual(por_ip(lectura), por_ip(sin_pila))
        self.assertEqual((lectura.sistema, lectura.interfaces), (sin_pila.sistema, sin_pila.interfaces))
        # y sin el fallo, con el puerto de debajo (el agente da lo mismo que la FuenteFija)
        self.assertEqual(por_ip(self.lee({})), por_ip(lee(grabacion())))

    def test_si_no_responde_a_tiempo_a_ifstacktable(self):
        # el requestTimedOut de pysnmp solo en esa tabla: lo demás ha respondido, así que el aviso no manda a mirar la
        # IP, el puerto, la comunidad o un firewall
        lectura = self.lee({L.IF_STACK: 'calla'})
        self.assertEqual(lectura.avisos, ['No se ha podido leer ifStackTable (el equipo responde, pero no a tiempo a '
                                          'esa tabla): las entradas ARP de las VLANs van sin el puerto de debajo.'])
        self.assertEqual(por_ip(lectura), por_ip(lee(falla_en(grabacion(), L.IF_STACK))))

    def test_un_nosuchname_a_media_ifstacktable(self):
        # el equipo corta la tabla (detrás, un GETNEXT da otra fila de ella): como si no la diera, con el aviso
        lectura = self.lee({L.IF_STACK: 'nosuchname_luego'}, repeticiones=4)
        self.assertEqual(lectura.avisos, ['No se ha podido leer ifStackTable (el equipo corta la tabla con un error '
                                          f'noSuchName (sigue detrás de {L.IF_STACK}.5.4)): las entradas ARP de las '
                                          'VLANs van sin el puerto de debajo.'])
        self.assertEqual(por_ip(lectura), por_ip(lee(falla_en(grabacion(), L.IF_STACK))))

    def test_un_oid_que_no_avanza_en_la_tabla_arp_es_de_todo_el_equipo(self):
        with self.assertRaisesMessage(ErrorSNMP, f'el equipo da un OID que no avanza ({L.ARP_NUEVA})'):
            self.lee({L.ARP_NUEVA: 'no_avanza'})
        self.assertEqual(self.agente.en_la_tabla, 1)


class ComandoConCredencialesQueNoValen(SimpleTestCase):
    def llama(self, *argumentos, clave='secreta-auth-1'):
        with mock.patch('escaner.management.commands.snmp.getpass', return_value=clave) as pregunta, \
                mock.patch('escaner.management.commands.snmp.lee_ya') as lectura:
            try:
                call_command('snmp', '192.0.2.5', *argumentos, stdout=io.StringIO())
            finally:
                self.preguntas, self.lecturas = pregunta.call_count, lectura.call_count

    def test_cifrado_sin_autenticacion_sin_preguntar_nada(self):
        with self.assertRaisesMessage(CommandError, '--priv necesita --auth'):
            self.llama('--v3', '--usuario', 'lector', '--priv', 'AES')
        self.assertEqual((self.preguntas, self.lecturas), (0, 0))

    def test_opciones_de_v3_sin_v3(self):
        # si no, la clave que se iba a escribir saldría en claro por la red como comunidad
        with self.assertRaisesMessage(CommandError, 'falta --v3'):
            self.llama('--usuario', 'lector', '--auth', 'SHA')
        self.assertEqual((self.preguntas, self.lecturas), (0, 0))

    def test_clave_corta(self):
        with self.assertRaisesMessage(CommandError, 'La clave de autenticación tiene que tener al menos 8') as error:
            self.llama('--v3', '--usuario', 'lector', '--auth', 'SHA', clave='corta77')
        self.assertNotIn('corta77', ''.join(traceback.format_exception(error.exception)))
        self.assertEqual(self.lecturas, 0)
