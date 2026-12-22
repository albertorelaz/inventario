"""
Lo leído por la API de Proxmox VE o de vCenter, en el inventario (escaner/hipervisores/aplica.py y ronda.py), y lo que
lo rodea (el perfil, el clúster, «Probar», manage.py lee_snmp y las páginas). Sin red: el lector de la ronda devuelve lo
que leería el cliente con las respuestas de tests_hipervisores.

- cada host, con su máquina física (por su IP o su nombre) y su clúster; cada virtual, con su máquina por su ID
  guardado, su MAC o su nombre (en ese orden), puesta al día (el anfitrión al moverse de host, el clúster, las vCPU, la
  memoria, el disco y Activa o Apagada), sin tocar lo que escribe una persona, y firmada en su historial;
- las nuevas, a la cola de equipos descubiertos (no se da de alta ninguna máquina); las que ya no están, un aviso;
- un VMID que Proxmox VE vuelve a usar no se confunde; las plantillas no cuentan; las excluidas y las retiradas no se
  tocan; simulando no se guarda nada;
- cada clúster deja su LecturaCluster (con su error o su aviso de configuración, sin perder lo de la última buena);
- el perfil de Proxmox VE o de vCenter (el formulario, el secreto cifrado y nunca enseñado), dónde se puede poner, y
  «Probar».

La clave del servidor, con override_settings (nunca la del entorno). IPs de documentación; MACs 02:…; nombres
inventados (example.org).
"""
import contextlib
import io
import ipaddress
import logging
import math
import time
from dataclasses import replace
from unittest import mock

from django.core.exceptions import ValidationError
from django.core.management import CommandError, call_command
from django.test import override_settings
from django.urls import reverse
from django.utils import timezone

from descubrimiento.models import EquipoDescubierto, PerfilAcceso
from maquinas.models import MAC, CategoriaMaquina, Cluster, Maquina
from nucleo.ficha import url_de
from nucleo.historial import eventos
from nucleo.pruebas import PruebaWeb
from red.models import DireccionIP, Segmento

from . import api_https
from .hipervisores import acceso as A
from .hipervisores import aplica, proxmox, ronda, vcenter
from .models import LecturaCluster, VirtualLeida
from .tests_hipervisores import (CONTRASENA, CUENTA, P, PROXMOX, SECRETO, TOKEN, UUID_101, UUID_102, V, VCENTER,
                                 Transporte, js, lee_cortada, pve)

CLAVE_SERVIDOR = 'clave-del-servidor-para-las-pruebas-1'
HUELLA = ':'.join(['AB'] * 32)
MOTIVO = 'Leído por la API de Proxmox VE en «Proxmox CPD»'


class Lector:
    """Un lector de la ronda de mentira: el cliente de verdad con un transporte de mentira (lo de tests_hipervisores,
    con los cambios que se digan). Apunta con qué se le llama."""

    def __init__(self, cambios=None, respuestas=None):
        self.cambios = cambios or {}
        self.respuestas = respuestas
        self.llamadas = []

    def __call__(self, acceso, cluster='', ligera=False, unico=True, pedidos=None):
        self.llamadas.append((acceso, cluster, ligera))
        lee = proxmox.lee if acceso.tipo == A.PROXMOX else vcenter.lee
        base = self.respuestas or (PROXMOX if acceso.tipo == A.PROXMOX else VCENTER)
        return lee(acceso, cluster, ligera=ligera, transporte=Transporte(base, self.cambios), unico=unico,
                   pedidos=pedidos)


@override_settings(INVENTARIO_CLAVE_CIFRADO=CLAVE_SERVIDOR)
class ConCluster(PruebaWeb):
    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        categoria = {c.nombre: c for c in CategoriaMaquina.objects.all()}
        with override_settings(INVENTARIO_CLAVE_CIFRADO=CLAVE_SERVIDOR):
            cls.perfil = PerfilAcceso(nombre='Proxmox CPD', tipo='proxmox', servidor='pve1.example.org', puerto=8006,
                                      espera=10, reintentos=1, usuario=TOKEN, huella_tls=HUELLA)
            cls.perfil.pon('clave_api', SECRETO)
            cls.perfil.save()
            cls.perfil_vc = PerfilAcceso(nombre='vCenter', tipo='vcenter', servidor='vcenter.example.org', puerto=443,
                                         espera=10, reintentos=1, usuario=CUENTA)
            cls.perfil_vc.pon('contrasena', CONTRASENA)
            cls.perfil_vc.save()
        cls.cluster = Cluster.objects.create(nombre='Proxmox CPD', plataforma='proxmox', perfil_de_acceso=cls.perfil)
        cls.hipervisor = categoria['Hipervisor']
        # los hosts: pve1 por su IP (en el inventario se llama de otra forma), pve2 por su nombre
        cls.pve1 = Maquina.objects.create(nombre='nodo-a.example.org', categoria=cls.hipervisor)
        DireccionIP.objects.create(direccion=ipaddress.ip_interface('192.0.2.11/24'), maquina=cls.pve1,
                                   estado='asignada')
        cls.pve2 = Maquina.objects.create(nombre='PVE2', categoria=cls.hipervisor)
        Segmento.objects.create(red=ipaddress.ip_network('192.0.2.0/24'), descripcion='Servidores')
        # web01, en el inventario alojada en pve2 y con otros recursos; con lo que ha escrito una persona
        cls.web = Maquina.objects.create(nombre='web01', tipo='virtual', host=cls.pve2, cpu=2, memoria_mb=4096,
                                         comentarios='La web de la intranet: no reiniciar en horario.')
        MAC.objects.create(direccion='02:00:00:00:01:00', maquina=cls.web)
        # db01, por su nombre corto (sin MAC en el inventario), Activa (en la API, apagada)
        cls.db = Maquina.objects.create(nombre='db01.example.org', tipo='virtual', estado='activa')
        # una del clúster que ya no está en la API
        cls.vieja = Maquina.objects.create(nombre='vm-vieja', tipo='virtual', cluster=cls.cluster)

    def setUp(self):
        super().setUp()
        self.ahora = timezone.now().replace(microsecond=0)

    def ronda(self, cambios=None, simular=False, clusteres=None, lector=None):
        lector = lector or Lector(cambios)
        leidos = ronda.Ronda(simular=simular, lector=lector).ejecuta(self.ahora, clusteres=clusteres)
        return {x.cluster.nombre: x for x in leidos}, lector

    def m(self, maquina):
        return Maquina.objects.get(pk=maquina.pk)


class Aplica(ConCluster):
    def test_casa_y_pone_al_dia(self):
        leidos, lector = self.ronda()
        x = leidos['Proxmox CPD']
        self.assertEqual(x.error, '', x.texto())
        # el lector, con el acceso del perfil y el plazo de la ronda
        (acceso, cluster, _), = lector.llamadas
        self.assertEqual((acceso.servidor, acceso.puerto, acceso.usuario, acceso.secreto, acceso.huella, acceso.plazo,
                          cluster), ('pve1.example.org', 8006, TOKEN, SECRETO, HUELLA, ronda.PLAZO, 'Proxmox CPD'))
        # los hosts, con su clúster
        self.assertEqual((self.m(self.pve1).cluster, self.m(self.pve2).cluster), (self.cluster, self.cluster))
        # web01: pasa al host en el que está, con su clúster y lo que dice la API; lo de la persona, igual
        web = self.m(self.web)
        self.assertEqual((web.host, web.cluster, web.cpu, web.memoria_mb, web.disco_mb),
                         (self.pve1, self.cluster, 4, 8192, 32 * 1024 + 512))
        self.assertEqual((web.nombre, web.comentarios, web.estado), ('web01', self.web.comentarios, 'activa'))
        # db01: por su nombre corto, Apagada (en la API, stopped), en pve2
        db = self.m(self.db)
        self.assertEqual((db.estado, db.host, db.cpu, db.memoria_mb), ('apagada', self.pve2, 2, 4096))
        # sus enlaces, con su ID
        self.assertEqual({(e.maquina.nombre, e.id_externo, e.host, e.estado_api, e.encendida_vista)
                          for e in VirtualLeida.objects.select_related('maquina')},
                         {('web01', '100', 'nodo-a.example.org', 'running', self.ahora),
                          ('db01.example.org', '101', 'PVE2', 'stopped', None)})
        # la nueva, a la cola (con su MAC, la IP que da su agente y su host como «visto por»): ninguna máquina nueva
        nueva = EquipoDescubierto.objects.get(mac='02:00:00:00:02:00')
        self.assertEqual((nueva.nombre, nueva.fuente, nueva.visto_por, str(nueva.ip.direccion.ip),
                          nueva.sistema_detectado), ('ct-dns', 'api_hipervisor', self.pve1, '192.0.2.53', 'Debian'))
        self.assertFalse(Maquina.objects.filter(nombre='ct-dns').exists())
        # su estado
        lec = LecturaCluster.objects.get(cluster=self.cluster)
        self.assertEqual((lec.estado, lec.perfil, lec.ultima, lec.ultima_buena, lec.version, lec.nombre_api),
                         ('bien', self.perfil, self.ahora, self.ahora, 'Proxmox VE 8.2.4', 'pve-cpd'))
        self.assertEqual((lec.hosts, lec.hosts_casados, lec.virtuales, lec.casadas, lec.cambiadas, lec.a_la_cola,
                          lec.plantillas), (2, 2, 3, 2, 2, 1, 2))
        # la que ya no está: un aviso, y sigue como estaba
        self.assertTrue(any('1 virtual del clúster en el inventario no está en la API: «vm-vieja»' in a
                            for a in lec.avisos), lec.avisos)
        self.assertEqual(self.m(self.vieja).estado, 'activa')
        self.assertIn('2 de 2 hosts y 2 de 3 virtuales en el inventario', x.texto())

    def test_su_historial(self):
        self.ronda()
        cambio = eventos(self.m(self.web))[0]
        self.assertEqual((cambio['quien'], cambio['motivo']), ('API', MOTIVO))
        self.assertEqual(eventos(self.m(self.db))[0]['motivo'], MOTIVO)
        self.assertEqual(eventos(self.m(self.pve2))[0]['motivo'], MOTIVO)
        # la IP de la nueva la da de alta la cola, con su propio motivo
        ip = DireccionIP.objects.get(direccion__host_es='192.0.2.53')
        self.assertIn('API de un hipervisor de «nodo-a.example.org»', eventos(ip)[0]['motivo'])
        # otra lectura igual no deja nada más
        antes = len(eventos(self.m(self.web)))
        leidos, _ = self.ronda()
        self.assertEqual(len(eventos(self.m(self.web))), antes)
        self.assertEqual(leidos['Proxmox CPD'].resultado.cambios, [])
        self.assertEqual(EquipoDescubierto.objects.filter(mac='02:00:00:00:02:00').count(), 1)

    def test_se_mueve_de_host(self):
        self.ronda()
        recursos = js({'data': [
            {'vmid': 100, 'name': 'web01', 'node': 'pve2', 'type': 'qemu', 'status': 'running', 'maxcpu': 4,
             'maxmem': 8 * 1024 ** 3}]})
        cambios = {f'{P}/cluster/resources?type=vm': recursos,
                   f'{P}/nodes/pve2/qemu/100/config': PROXMOX[f'{P}/nodes/pve1/qemu/100/config']}
        leidos, _ = self.ronda(cambios)
        self.assertEqual(self.m(self.web).host, self.pve2)
        self.assertEqual(VirtualLeida.objects.get(maquina=self.web).host, 'PVE2')
        cambio = next(c for c in leidos['Proxmox CPD'].resultado.cambios if c.maquina.pk == self.web.pk)
        self.assertIn('host: nodo-a.example.org → PVE2', cambio.texto())
        # y ahora no está db01: un aviso, sin borrarla ni retirarla
        self.assertEqual(self.m(self.db).estado, 'apagada')
        self.assertTrue(any('«db01.example.org»' in a for a in LecturaCluster.objects.get().avisos))

    def test_primero_por_su_id(self):
        self.ronda()
        # su MAC en la API es ahora la de otra virtual del inventario: manda su VMID (y la otra no se toca)
        otra = Maquina.objects.create(nombre='otra-vm', tipo='virtual')
        MAC.objects.create(direccion='02:00:00:00:05:05', maquina=otra)
        config = pve({'net0': 'virtio=02:00:00:00:05:05,bridge=vmbr0'})
        self.ronda({f'{P}/nodes/pve1/qemu/100/config': config})
        self.assertEqual(VirtualLeida.objects.get(id_externo='100').maquina, self.web)
        self.assertFalse(VirtualLeida.objects.filter(maquina=otra).exists())
        self.assertIsNone(self.m(otra).host)
        # se renombra en Proxmox VE: sigue siendo la misma, por su VMID, y su nombre en el inventario no se toca
        recursos = pve([{'vmid': 100, 'name': 'web01-nueva', 'node': 'pve1', 'type': 'qemu', 'status': 'running'}])
        self.ronda({f'{P}/cluster/resources?type=vm': recursos})
        self.assertEqual(VirtualLeida.objects.get(id_externo='100').maquina, self.web)
        self.assertEqual(VirtualLeida.objects.get(id_externo='100').nombre, 'web01-nueva')
        self.assertEqual(self.m(self.web).nombre, 'web01')
        self.assertFalse(EquipoDescubierto.objects.filter(nombre='web01-nueva').exists())

    def test_un_vmid_que_se_vuelve_a_usar_es_otra(self):
        self.ronda()
        # se borró web01 y su VMID lo lleva otra, con otro nombre y otra MAC: no es web01, va a la cola
        recursos = pve([{'vmid': 100, 'name': 'pruebas', 'node': 'pve1', 'type': 'qemu', 'status': 'stopped'}])
        config = pve({'net0': 'virtio=02:00:00:00:01:77,bridge=vmbr0'})
        self.ronda({f'{P}/cluster/resources?type=vm': recursos, f'{P}/nodes/pve1/qemu/100/config': config})
        self.assertFalse(VirtualLeida.objects.filter(maquina=self.web).exists())
        self.assertEqual(EquipoDescubierto.objects.get(mac='02:00:00:00:01:77').nombre, 'pruebas')
        self.assertEqual(self.m(self.web).estado, 'activa')
        self.assertTrue(any('«web01»' in a for a in LecturaCluster.objects.get().avisos))

    def test_lo_que_no_se_toca(self):
        # excluida del descubrimiento: casa, pero no se cambia ni se enlaza
        Maquina.objects.filter(pk=self.web.pk).update(excluir_descubrimiento=True)
        # retirada: un aviso; y una MAC de un equipo físico, otro
        Maquina.objects.filter(pk=self.db.pk).update(estado='retirada')
        MAC.objects.create(direccion='02:00:00:00:02:00', maquina=self.pve2)
        leidos, _ = self.ronda()
        web = self.m(self.web)
        self.assertEqual((web.host, web.cpu, web.memoria_mb), (self.pve2, 2, 4096))
        self.assertFalse(VirtualLeida.objects.filter(maquina=self.web).exists())
        self.assertEqual(self.m(self.db).estado, 'retirada')
        avisos = LecturaCluster.objects.get().avisos
        self.assertTrue(any('es de «PVE2», que es un equipo físico' in a for a in avisos), avisos)
        self.assertFalse(EquipoDescubierto.objects.filter(mac='02:00:00:00:02:00').exists())

    def test_un_host_que_no_esta_o_no_es_servidor(self):
        Maquina.objects.filter(pk=self.pve2.pk).update(nombre='otro-nombre')
        self.ronda()
        lec = LecturaCluster.objects.get()
        self.assertEqual(lec.hosts_casados, 1)
        self.assertTrue(any('1 host no está en el inventario' in a and '«pve2»' in a for a in lec.avisos))
        # db01 sigue sin anfitrión: se le pone el clúster
        self.assertEqual((self.m(self.db).host, self.m(self.db).cluster), (None, self.cluster))
        sobremesa = CategoriaMaquina.objects.get(nombre='Sobremesa')
        Maquina.objects.filter(pk=self.pve2.pk).update(nombre='pve2', categoria=sobremesa)
        self.ronda()
        self.assertTrue(any('que no es de una categoría de tipo Servidor' in a
                            for a in LecturaCluster.objects.get().avisos))

    def test_simulando_no_se_guarda_nada(self):
        leidos, _ = self.ronda(simular=True)
        x = leidos['Proxmox CPD']
        self.assertTrue(x.simulado)
        textos = [c.texto() for c in x.resultado.cambios]
        # web01 lleva el clúster de su host (PVE2, que entra en él) y se mueve de host: una línea, con todo
        self.assertIn('«web01»: clúster: — → Proxmox CPD (el de su host), host: PVE2 → nodo-a.example.org', textos[2])
        self.assertIn('4 máquinas cambiarían', x.texto())     # los dos hosts (su clúster), web01 y db01
        self.assertIn('1 nueva se propondría en la cola', x.texto())
        self.assertEqual(self.m(self.web).host, self.pve2)
        self.assertEqual(self.m(self.db).estado, 'activa')
        self.assertIsNone(self.m(self.pve1).cluster)
        self.assertFalse(LecturaCluster.objects.exists())
        self.assertFalse(VirtualLeida.objects.exists())
        self.assertFalse(EquipoDescubierto.objects.exists())
        self.assertFalse(DireccionIP.objects.filter(direccion__host_es='192.0.2.53').exists())
        self.assertEqual(eventos(self.m(self.web))[0]['accion'], eventos(self.web)[0]['accion'])
        self.assertEqual(len(eventos(self.m(self.web))), 1)

    def test_renombrada_sin_su_mac_en_el_inventario_sigue_siendo_ella(self):
        # db01 casó por su nombre (su MAC no está en el inventario): su enlace guarda las MACs que le dio la API
        self.ronda()
        self.assertEqual(VirtualLeida.objects.get(maquina=self.db).macs, ['02:00:00:00:01:01'])
        # se renombra en Proxmox VE, con la misma MAC: sigue siendo ella (no es un VMID que se vuelve a usar)
        recursos = pve([{'vmid': 101, 'name': 'db01-renombrada', 'node': 'pve2', 'type': 'qemu', 'status': 'stopped'}])
        self.ahora += timezone.timedelta(minutes=15)
        self.ronda({f'{P}/cluster/resources?type=vm': recursos})
        e = VirtualLeida.objects.get(maquina=self.db)
        self.assertEqual((e.id_externo, e.nombre), ('101', 'db01-renombrada'))
        self.assertFalse(EquipoDescubierto.objects.filter(nombre='db01-renombrada').exists())
        self.assertFalse(any('«db01.example.org»' in a for a in LecturaCluster.objects.get().avisos))
        # otra vez renombrada, con su nodo caído: sin su configuración no se sabe si es ella; el enlace no se usa ni se
        # borra, y no se dice que ya no está
        nodos = pve([{'node': 'pve1', 'status': 'online'}, {'node': 'pve2', 'status': 'offline'}])
        recursos = pve([{'vmid': 101, 'name': 'otro-nombre', 'node': 'pve2', 'type': 'qemu', 'status': 'unknown'}])
        self.ahora += timezone.timedelta(minutes=15)
        self.ronda({f'{P}/nodes': nodos, f'{P}/cluster/resources?type=vm': recursos})
        self.assertEqual(VirtualLeida.objects.get(maquina=self.db).nombre, 'db01-renombrada')
        avisos = LecturaCluster.objects.get().avisos
        self.assertFalse(any('«db01.example.org»' in a for a in avisos), avisos)
        self.assertFalse(EquipoDescubierto.objects.filter(nombre='otro-nombre').exists())

    def test_la_que_no_se_sabe_si_es_ella_no_se_la_lleva_otra(self):
        # web01 se renombra y su configuración no se lee: no se sabe si es ella (su VMID se vuelve a usar al borrarla),
        # y su máquina queda reservada: otra que se llama como ella (o con su MAC) no se la lleva en esa lectura
        self.ronda()
        antes = self.m(self.web)
        for otra in ({'vmid': 300, 'name': 'web01', 'node': 'pve2', 'type': 'qemu', 'status': 'stopped', 'maxcpu': 16,
                      'maxmem': 64 * 1024 ** 3},
                     {'vmid': 301, 'name': 'copia', 'node': 'pve2', 'type': 'qemu', 'status': 'stopped', 'maxcpu': 16}):
            with self.subTest(otra['name']):
                recursos = pve([{'vmid': 100, 'name': 'web01-vieja', 'node': 'pve1', 'type': 'qemu',
                                 'status': 'running', 'maxcpu': 4, 'maxmem': 8 * 1024 ** 3}, otra])
                self.ahora += timezone.timedelta(minutes=15)
                leidos, _ = self.ronda({f'{P}/cluster/resources?type=vm': recursos,
                                        f'{P}/nodes/pve1/qemu/100/config': (500, b''),
                                        f'{P}/nodes/pve2/qemu/300/config': (500, b''),
                                        f'{P}/nodes/pve2/qemu/301/config': pve({'net0': 'virtio=02:00:00:00:01:00'})})
                web = self.m(self.web)
                self.assertEqual((web.cpu, web.memoria_mb, web.host, web.estado),
                                 (antes.cpu, antes.memoria_mb, antes.host, antes.estado), leidos['Proxmox CPD'].texto())
                e = VirtualLeida.objects.get(maquina=self.web)
                self.assertEqual((e.id_externo, e.nombre), ('100', 'web01'))
                self.assertFalse(VirtualLeida.objects.filter(id_externo__in=['300', '301']).exists())
                # ni se dice que ya no está
                avisos = LecturaCluster.objects.get().avisos
                self.assertFalse(any('no están en la API' in a and '«web01»' in a for a in avisos), avisos)

    def test_sin_su_configuracion_el_disco_no_cambia(self):
        self.ronda()
        self.assertEqual(self.m(self.web).disco_mb, 32 * 1024 + 512)
        antes = len(eventos(self.m(self.web)))
        # su configuración no se puede leer: su disco no pasa al «maxdisk» de /cluster/resources (solo el de arranque)
        self.ahora += timezone.timedelta(minutes=15)
        self.ronda({f'{P}/nodes/pve1/qemu/100/config': (500, pve(None))})
        self.assertEqual(self.m(self.web).disco_mb, 32 * 1024 + 512)
        self.assertEqual(len(eventos(self.m(self.web))), antes)
        self.assertEqual(VirtualLeida.objects.get(maquina=self.web).macs, ['02:00:00:00:01:00', '02:00:00:00:01:10'])

    def test_si_se_acaba_el_plazo_se_guarda_lo_leido(self):
        def lector(acceso, cluster, unico=True, pedidos=None):
            return lee_cortada(proxmox.Cliente, PROXMOX, f'{P}/nodes/pve2/qemu/101/config', acceso,
                               pedidos=pedidos)[0]

        leidos, _ = self.ronda(lector=lector)
        lec = LecturaCluster.objects.get()
        self.assertEqual(lec.estado, 'bien', leidos['Proxmox CPD'].texto())
        self.assertTrue(any('Se ha acabado el plazo de la lectura' in a and '«db01»' in a for a in lec.avisos))
        # web01, leída entera; db01, con lo de /cluster/resources (sin su disco); ct-dns, sin su MAC, no va a la cola
        self.assertEqual((self.m(self.web).host, self.m(self.web).disco_mb), (self.pve1, 32 * 1024 + 512))
        self.assertEqual((self.m(self.db).estado, self.m(self.db).host, self.m(self.db).disco_mb),
                         ('apagada', self.pve2, None))
        self.assertFalse(EquipoDescubierto.objects.exists())

    def test_un_cluster_grande_se_lee_entero_en_unas_rondas(self):
        # el plazo solo llega para la configuración de N virtuales por ronda: cada ronda empieza por las que nunca se
        # han pedido y luego por las que hace más, así que todas se leen en ceil(total / N) rondas (y no siempre las
        # mismas primeras)
        total, n = 7, 3
        vmids = list(range(300, 300 + total))
        respuestas = {**PROXMOX, f'{P}/cluster/resources?type=vm': pve([
            {'vmid': i, 'name': f'vm{i}', 'node': 'pve1', 'type': 'qemu', 'status': 'stopped'} for i in vmids])}
        for i in [*vmids, 307]:
            respuestas[f'{P}/nodes/pve1/qemu/{i}/config'] = pve({'net0': f'virtio=02:00:00:00:0a:{i - 300:02x}'})
        pedidas = []

        class Cortado(Transporte):
            # a la configuración n + 1 de la lectura se le acaba el plazo (como SeAcabaElPlazo)
            def pide(self, metodo, ruta, cuerpo, cabeceras):
                if ruta.endswith('/config'):
                    if len(self.configuraciones) == n:
                        self.cliente.destino = replace(self.cliente.destino, hasta=time.monotonic() - 1)
                        raise api_https.ErrorHTTPS('no ha acabado de responder en el plazo de su lectura')
                    self.configuraciones.append(int(ruta.split('/')[-2]))
                return super().pide(metodo, ruta, cuerpo, cabeceras)

        def lector(acceso, cluster, unico=True, pedidos=None):
            t = Cortado(respuestas)
            t.configuraciones = []
            t.cliente = proxmox.Cliente(replace(acceso, plazo=100.0), t)
            lectura = t.cliente.lee(pedidos=pedidos)
            pedidas.append(t.configuraciones)
            return lectura

        for _ in range(math.ceil(total / n)):
            self.ahora += timezone.timedelta(minutes=15)
            leidos, _ = self.ronda(lector=lector)
            self.assertEqual(leidos['Proxmox CPD'].error, '')
        self.assertEqual(pedidas, [[300, 301, 302], [303, 304, 305], [306, 300, 301]])
        self.assertEqual(sorted({i for p in pedidas for i in p}), vmids)
        self.assertEqual(EquipoDescubierto.objects.filter(nombre__startswith='vm3').count(), total)
        # la nueva, la primera; luego, las que hace más
        respuestas[f'{P}/cluster/resources?type=vm'] = pve([
            {'vmid': i, 'name': f'vm{i}', 'node': 'pve1', 'type': 'qemu', 'status': 'stopped'} for i in [*vmids, 307]])
        self.ahora += timezone.timedelta(minutes=15)
        self.ronda(lector=lector)
        self.assertEqual(pedidas[-1], [307, 302, 303])
        pedidos = LecturaCluster.objects.get().detalles_pedidos
        self.assertEqual(set(pedidos), {str(i) for i in [*vmids, 307]})
        # simulando, el orden es el mismo (las de la segunda ronda; luego, las de la tercera en el orden de la API) y
        # no se apunta nada
        self.ronda(lector=lector, simular=True)
        self.assertEqual(pedidas[-1], [304, 305, 300])
        self.assertEqual(LecturaCluster.objects.get().detalles_pedidos, pedidos)
        # las que ya no están se olvidan
        respuestas[f'{P}/cluster/resources?type=vm'] = pve([
            {'vmid': 307, 'name': 'vm307', 'node': 'pve1', 'type': 'qemu', 'status': 'stopped'}])
        self.ahora += timezone.timedelta(minutes=15)
        self.ronda(lector=lector)
        self.assertEqual(list(LecturaCluster.objects.get().detalles_pedidos), ['307'])

    def test_las_virtuales_de_un_host_que_entra_salen_en_lo_que_cambia(self):
        # vm-x, alojada en pve1 y que la API no da, lleva el clúster de su host: lo dice, también simulando
        vmx = Maquina.objects.create(nombre='vm-x', tipo='virtual', host=self.pve1)
        leidos, _ = self.ronda(simular=True)
        x = leidos['Proxmox CPD']
        self.assertIn('«vm-x»: clúster: — → Proxmox CPD (el de su host)', [c.texto() for c in x.resultado.cambios])
        self.assertIn('5 máquinas cambiarían', x.texto())
        self.assertEqual(x.resultado.cambiadas, 3)          # vm-x, web01 y db01 (los hosts no cuentan)
        self.assertIsNone(self.m(vmx).cluster)
        self.ronda()
        self.assertEqual(self.m(vmx).cluster, self.cluster)
        self.assertEqual(LecturaCluster.objects.get().cambiadas, 3)

    def test_por_su_nombre_no_se_quita_la_de_otro_cluster(self):
        # db01 va con una virtual de otro clúster: aquí no casa por su nombre (si no, cada ronda se la quitarían)
        otro = Cluster.objects.create(nombre='Proxmox Pruebas', plataforma='proxmox')
        VirtualLeida.objects.create(maquina=self.db, cluster=otro, id_externo='555', nombre='db01', vista=self.ahora)
        self.ronda(clusteres=[self.cluster])
        self.assertEqual(VirtualLeida.objects.get(maquina=self.db).cluster, otro)
        self.assertEqual((self.m(self.db).host, self.m(self.db).estado), (None, 'activa'))
        self.assertEqual(LecturaCluster.objects.get(cluster=self.cluster).casadas, 1)

    def test_una_virtual_con_una_mac_de_dos_maquinas(self):
        otra = Maquina.objects.create(nombre='otra-vm', tipo='virtual')
        MAC.objects.create(direccion='02:00:00:00:01:10', maquina=otra)
        self.ronda()
        self.assertTrue(any('son de varias máquinas' in a for a in LecturaCluster.objects.get().avisos))
        self.assertEqual(self.m(self.web).host, self.pve2)


class EntreClusteres(ConCluster):
    def test_un_nodo_que_se_llama_como_el_de_otro_cluster(self):
        # otro clúster de Proxmox VE (su perfil, su servidor) con un nodo «pve2», con otra IP que no está en el
        # inventario
        perfil = PerfilAcceso(nombre='Lab', tipo='proxmox', servidor='lab.example.org', puerto=8006, espera=10,
                              usuario=TOKEN)
        perfil.pon('clave_api', SECRETO)
        perfil.save()
        lab = Cluster.objects.create(nombre='Lab', plataforma='proxmox', perfil_de_acceso=perfil)
        self.ronda(clusteres=[self.cluster])
        self.assertEqual((self.m(self.pve2).cluster, self.m(self.db).cluster), (self.cluster, self.cluster))
        estado = pve([{'type': 'cluster', 'name': 'lab'},
                      {'type': 'node', 'name': 'pve1', 'ip': '198.51.100.21'},
                      {'type': 'node', 'name': 'pve2', 'ip': '198.51.100.22'}])
        recursos = pve([{'vmid': 300, 'name': 'lab01', 'node': 'pve2', 'type': 'qemu', 'status': 'running'}])
        del_lab = {f'{P}/cluster/status': estado, f'{P}/cluster/resources?type=vm': recursos}
        antes = (len(eventos(self.m(self.pve2))), len(eventos(self.m(self.db))))
        for _ in range(2):
            self.ahora += timezone.timedelta(minutes=15)
            self.ronda(del_lab, clusteres=[lab])
            self.ronda(clusteres=[self.cluster])
        # por su nombre no se lo lleva: ni PVE2 ni lo que aloja cambian de clúster en cada ronda
        self.assertEqual((self.m(self.pve2).cluster, self.m(self.db).cluster), (self.cluster, self.cluster))
        self.assertEqual((len(eventos(self.m(self.pve2))), len(eventos(self.m(self.db)))), antes)
        avisos = LecturaCluster.objects.get(cluster=lab).avisos
        self.assertTrue(any('El host «pve2» se llama como «PVE2», que es del clúster «Proxmox CPD» (que también se lee '
                            'por su API y en su última lectura buena la sigue dando como host)' in a
                            for a in avisos), avisos)
        # tampoco por su IP, mientras «Proxmox CPD» lo siga dando
        DireccionIP.objects.create(direccion=ipaddress.ip_interface('198.51.100.22/24'), maquina=self.pve2,
                                   estado='asignada')
        self.ronda(del_lab, clusteres=[lab])
        self.assertEqual(self.m(self.pve2).cluster, self.cluster)
        self.assertTrue(any('El host «pve2» tiene la IP de «PVE2» (198.51.100.22), que es del clúster «Proxmox CPD»'
                            in a for a in LecturaCluster.objects.get(cluster=lab).avisos))
        # ha pasado de verdad a Lab: «Proxmox CPD» ya no lo da, y en la siguiente lectura de Lab pasa a él
        sin_pve2 = {f'{P}/nodes': pve([{'node': 'pve1', 'status': 'online'}])}
        self.ronda(sin_pve2, clusteres=[self.cluster])
        self.ronda(del_lab, clusteres=[lab])
        self.assertEqual(self.m(self.pve2).cluster, lab)

    def test_dos_sedes_que_repiten_las_ips_de_sus_nodos(self):
        # Sede2, otro clúster de Proxmox VE, da a su nodo la IP de corosync que en el inventario es de pve1 (la de
        # «Proxmox CPD»): por su IP no se lo lleva mientras «Proxmox CPD» lo siga dando. Su nodo, por su nombre, sí
        perfil = PerfilAcceso(nombre='Sede2', tipo='proxmox', servidor='sede2.example.org', puerto=8006, espera=10,
                              usuario=TOKEN)
        perfil.pon('clave_api', SECRETO)
        perfil.save()
        sede2 = Cluster.objects.create(nombre='Sede2', plataforma='proxmox', perfil_de_acceso=perfil)
        nodo = Maquina.objects.create(nombre='sede2-n1', categoria=self.hipervisor)
        de_sede2 = {f'{P}/cluster/status': pve([{'type': 'cluster', 'name': 'sede2'},
                                                {'type': 'node', 'name': 'sede2-n1', 'ip': '192.0.2.11'}]),
                    f'{P}/nodes': pve([{'node': 'sede2-n1', 'status': 'online'}]),
                    f'{P}/cluster/resources?type=vm': pve([])}
        historia = []
        for _ in range(3):
            self.ahora += timezone.timedelta(minutes=15)
            self.ronda(clusteres=[self.cluster])
            self.ronda(de_sede2, clusteres=[sede2])
            historia.append((self.m(self.pve1).cluster, self.m(self.web).cluster, self.m(nodo).cluster,
                             len(eventos(self.m(self.pve1))), len(eventos(self.m(self.web)))))
        self.assertEqual({h[:3] for h in historia}, {(self.cluster, self.cluster, sede2)})
        self.assertEqual(historia[1][3:], historia[2][3:])          # ni deja historial en cada ronda
        # sin su máquina en el inventario: su IP lleva a pve1, que «Proxmox CPD» sigue dando; un aviso, y nada cambia
        Maquina.objects.filter(pk=nodo.pk).update(nombre='otro-nombre', cluster=None)
        for _ in range(2):
            self.ahora += timezone.timedelta(minutes=15)
            self.ronda(clusteres=[self.cluster])
            self.ronda(de_sede2, clusteres=[sede2])
        self.assertEqual((self.m(self.pve1).cluster, len(eventos(self.m(self.pve1)))), (self.cluster, historia[2][3]))
        avisos = LecturaCluster.objects.get(cluster=sede2).avisos
        self.assertTrue(any('El host «sede2-n1» tiene la IP de «nodo-a.example.org» (192.0.2.11), que es del clúster '
                            '«Proxmox CPD»' in a for a in avisos), avisos)


class LaRonda(ConCluster):
    def test_un_error_no_pierde_lo_de_la_ultima_buena(self):
        self.ronda()
        buena = LecturaCluster.objects.get()
        self.ahora += timezone.timedelta(minutes=15)
        self.ronda({f'{P}/version': (401, b'')})
        lec = LecturaCluster.objects.get()
        self.assertEqual((lec.estado, lec.configuracion, lec.corregir, lec.que_corregir),
                         ('aviso', True, A.TOKEN_NO_VALE, A.TOKEN_NO_VALE))
        self.assertIn('Rechaza el token (401)', lec.error)
        self.assertEqual((lec.ultima, lec.ultima_buena, lec.hosts, lec.virtuales, lec.avisos),
                         (self.ahora, buena.ultima_buena, 2, 3, buena.avisos))
        # uno que no responde: un error (se arregla solo), no un aviso de configuración
        self.ronda({f'{P}/version': A.ErrorHipervisor('no responde en 10 s')})
        self.assertEqual(LecturaCluster.objects.get().estado, 'error')
        # uno que va bien lo quita
        self.ronda()
        self.assertEqual(LecturaCluster.objects.get().estado, 'bien')

    def test_lo_que_no_vale_del_perfil_no_se_manda(self):
        PerfilAcceso.objects.filter(pk=self.perfil.pk).update(clave_api='', clave_api_escrita=None)
        leidos, lector = self.ronda()
        x = leidos['Proxmox CPD']
        self.assertEqual(lector.llamadas, [])
        self.assertEqual(x.error, 'El perfil «Proxmox CPD» no vale para leer: Falta el secreto del token.')
        self.assertTrue(x.configuracion)
        # de otra plataforma (puesto sin pasar por el formulario)
        PerfilAcceso.objects.filter(pk=self.perfil.pk).update(tipo='vcenter')
        leidos, lector = self.ronda()
        self.assertEqual((lector.llamadas, leidos['Proxmox CPD'].corregir), ([], ronda.PLATAFORMA))
        # con otra clave del servidor
        PerfilAcceso.objects.filter(pk=self.perfil.pk).update(tipo='proxmox')
        with override_settings(INVENTARIO_CLAVE_CIFRADO='otra-clave-del-servidor-para-las-pruebas-2'):
            PerfilAcceso.objects.filter(pk=self.perfil.pk).update(clave_api=self._cifrada())
        leidos, lector = self.ronda()
        self.assertEqual((lector.llamadas, leidos['Proxmox CPD'].corregir), ([], ronda.CLAVES_DEL_PERFIL))

    def _cifrada(self):
        from descubrimiento import cifrado
        return cifrado.cifra(SECRETO)

    def test_una_ronda_entera_borra_lo_de_los_que_ya_no_se_leen(self):
        self.ronda()
        self.assertTrue(VirtualLeida.objects.exists())
        Cluster.objects.filter(pk=self.cluster.pk).update(estado='retirado')
        self.assertEqual(list(ronda.que_leer()), [])
        self.ronda()
        self.assertFalse(LecturaCluster.objects.exists())
        self.assertFalse(VirtualLeida.objects.exists())
        # las máquinas, como estaban
        self.assertEqual(self.m(self.web).host, self.pve1)

    def test_lo_que_falla_al_guardar_no_para_la_ronda(self):
        with mock.patch.object(aplica, 'aplica', side_effect=RuntimeError('algo')):
            leidos, _ = self.ronda()
        self.assertIn('Se ha leído, pero no se ha podido guardar lo leído (RuntimeError', leidos['Proxmox CPD'].error)
        self.assertEqual(LecturaCluster.objects.get().estado, 'error')

    def test_lo_que_ve_encendido_cuenta_como_visto(self):
        from escaner import vivas
        self.ronda()
        vistos = vivas.vistos(Maquina.objects.filter(pk__in=[self.web.pk, self.db.pk]))
        self.assertEqual(vistos, {self.web.pk: self.ahora})


class VCenter(ConCluster):
    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        cls.cpd = Cluster.objects.create(nombre='CPD Principal', plataforma='vmware', perfil_de_acceso=cls.perfil_vc)
        cls.esx01 = Maquina.objects.create(nombre='ESX01.example.org', categoria=cls.hipervisor)
        cls.esx02 = Maquina.objects.create(nombre='esx02', categoria=cls.hipervisor)
        DireccionIP.objects.create(direccion=ipaddress.ip_interface('198.51.100.12/24'), maquina=cls.esx02,
                                   estado='asignada')
        cls.app01 = Maquina.objects.create(nombre='aplicacion-uno', tipo='virtual')
        MAC.objects.create(direccion='02:00:00:00:03:01', maquina=cls.app01)

    def test_un_cluster_de_vcenter(self):
        leidos, lector = self.ronda(clusteres=[self.cpd])
        self.assertEqual(leidos['CPD Principal'].error, '')
        (acceso, cluster, _), = lector.llamadas
        self.assertEqual((acceso.usuario, acceso.secreto, cluster), (CUENTA, CONTRASENA, 'CPD Principal'))
        app01 = self.m(self.app01)
        self.assertEqual((app01.host, app01.cluster, app01.cpu, app01.memoria_mb, app01.disco_mb, app01.estado),
                         (self.esx01, self.cpd, 2, 4096, 50 * 1024, 'activa'))
        self.assertEqual(VirtualLeida.objects.get(maquina=self.app01).id_externo, UUID_101)
        self.assertEqual(self.m(self.esx02).cluster, self.cpd)
        # app02 (sin IP: apagada) a la cola por su MAC, alojada en esx02; app03 (sin MAC ni IP), sin proponer
        nueva = EquipoDescubierto.objects.get(mac='02:00:00:00:03:02')
        self.assertEqual((nueva.nombre, nueva.visto_por, nueva.ip, nueva.sistema_detectado),
                         ('app02', self.esx02, None, 'Windows'))
        self.assertTrue(any('1 virtual nueva sin proponer en la cola' in a and '«app03»' in a
                            for a in LecturaCluster.objects.get(cluster=self.cpd).avisos))
        self.assertEqual(eventos(app01)[0]['motivo'], 'Leído por la API de vCenter en «CPD Principal»')

    def test_su_uuid_vale_en_otro_cluster_de_vcenter(self):
        self.ronda(clusteres=[self.cpd])
        # la virtual pasa a otro clúster de vCenter (el del inventario se llama como el de vCenter): sigue siendo ella
        lab = Cluster.objects.create(nombre='Laboratorio', plataforma='vmware', perfil_de_acceso=self.perfil_vc)
        cambios = {('GET', f'{V}/host?clusters=domain-c9'): (200, js([{'host': 'host-11', 'name': 'esx01'}])),
                   ('GET', f'{V}/vm?clusters=domain-c9'): (200, js([{'vm': 'vm-101', 'name': 'app01-movida'}])),
                   ('GET', f'{V}/vm/vm-101'): (200, js({'identity': {'instance_uuid': UUID_101}, 'nics': {}}))}
        MAC.objects.filter(maquina=self.app01).delete()
        self.ronda(cambios, clusteres=[lab])
        self.assertEqual(VirtualLeida.objects.get(maquina=self.app01).cluster, lab)
        self.assertFalse(EquipoDescubierto.objects.filter(nombre='app01-movida').exists())

    def test_sin_su_detalle_no_cambia_su_enlace(self):
        self.ronda(clusteres=[self.cpd])
        e = VirtualLeida.objects.get(maquina=self.app01)
        self.assertEqual((e.id_externo, e.ref), (UUID_101, 'vm-101'))
        # su detalle no se puede leer: sigue con su máquina (por su ID de vCenter, aunque se haya renombrado) y lo de la
        # lista, y su enlace no pasa a su ID de vCenter («vm-101», que se repite entre un vCenter y otro)
        lista = js([{'vm': 'vm-101', 'name': 'app01-nueva', 'power_state': 'POWERED_OFF', 'cpu_count': 4,
                     'memory_size_MiB': 8192}, {'vm': 'vm-102', 'name': 'app02', 'power_state': 'POWERED_OFF'}])
        self.ahora += timezone.timedelta(minutes=15)
        self.ronda({('GET', f'{V}/vm?clusters=domain-c8'): (200, lista), ('GET', f'{V}/vm/vm-101'): (500, b''),
                    ('GET', f'{V}/vm/vm-102'): (500, b'')}, clusteres=[self.cpd])
        app01 = self.m(self.app01)
        self.assertEqual((app01.cpu, app01.memoria_mb, app01.estado, app01.disco_mb, app01.host),
                         (4, 8192, 'apagada', 50 * 1024, self.esx01))
        e = VirtualLeida.objects.get(maquina=self.app01)
        self.assertEqual((e.id_externo, e.vista, e.estado_api), (UUID_101, self.ahora, 'POWERED_OFF'))
        self.assertFalse(VirtualLeida.objects.filter(id_externo__startswith='vm-').exists())
        avisos = LecturaCluster.objects.get(cluster=self.cpd).avisos
        self.assertFalse(any('«aplicacion-uno»' in a for a in avisos), avisos)
        self.assertTrue(any('No se ha podido leer el detalle de 2 virtuales' in a for a in avisos), avisos)
        self.assertEqual(EquipoDescubierto.objects.filter(nombre='app02').count(), 1)       # la de la primera

    def test_una_nueva_que_se_llama_como_una_borrada_no_es_ella(self):
        # vm-101 (app01) se borra y se crea vm-150 con su mismo nombre (Terraform: destroy y create); su detalle no se
        # lee en esta vuelta, ni en la siguiente: no es app01, que no cambia y sigue con su enlace
        self.ronda(clusteres=[self.cpd])
        antes = self.m(self.app01)
        nueva = {('GET', f'{V}/vm?clusters=domain-c8'): (200, js([
                     {'vm': 'vm-150', 'name': 'app01', 'power_state': 'POWERED_OFF', 'cpu_count': 8,
                      'memory_size_MiB': 16384}])),
                 ('GET', f'{V}/vm?hosts=host-11'): (200, js([])),
                 ('GET', f'{V}/vm?hosts=host-12'): (200, js([{'vm': 'vm-150'}])),
                 ('GET', f'{V}/vm/vm-150'): (500, b'')}
        for _ in range(2):
            self.ahora += timezone.timedelta(minutes=15)
            self.ronda(nueva, clusteres=[self.cpd])
            app01 = self.m(self.app01)
            self.assertEqual((app01.cpu, app01.memoria_mb, app01.estado, app01.host),
                             (antes.cpu, antes.memoria_mb, antes.estado, antes.host))
            e = VirtualLeida.objects.get(maquina=self.app01)
            self.assertEqual((e.id_externo, e.ref, e.nombre), (UUID_101, 'vm-101', 'app01'))
            self.assertTrue(any('no está en la API: «aplicacion-uno»' in a
                                for a in LecturaCluster.objects.get(cluster=self.cpd).avisos))
        # con su detalle (otro UUID), tampoco: va a la cola, como nueva
        con_detalle = {**nueva, ('GET', f'{V}/vm/vm-150'): (200, js({
            'name': 'app01', 'power_state': 'POWERED_OFF', 'identity': {
                'instance_uuid': '5003a1b2-0000-4000-8000-000000000150'},
            'cpu': {'count': 8}, 'memory': {'size_MiB': 16384}, 'disks': {},
            'nics': {'4000': {'mac_address': '02:00:00:00:01:50'}}}))}
        self.ahora += timezone.timedelta(minutes=15)
        self.ronda(con_detalle, clusteres=[self.cpd])
        self.assertEqual(self.m(self.app01).cpu, antes.cpu)
        self.assertEqual(VirtualLeida.objects.get(maquina=self.app01).id_externo, UUID_101)
        self.assertTrue(EquipoDescubierto.objects.filter(nombre='app01').exists())

    def test_un_enlace_de_antes_de_guardar_su_id_de_vcenter(self):
        # el enlace sin su ID de vCenter (de antes de la migración): sin su detalle, por su nombre no se casa ni se
        # olvida (no cambia, ni se dice que ya no está); con su detalle, por su UUID, y guarda ya su ID de vCenter
        self.ronda(clusteres=[self.cpd])
        VirtualLeida.objects.update(ref='')
        antes = self.m(self.app01)
        lista = js([{'vm': 'vm-101', 'name': 'app01', 'power_state': 'POWERED_ON', 'cpu_count': 8,
                     'memory_size_MiB': 16384}])
        self.ahora += timezone.timedelta(minutes=15)
        self.ronda({('GET', f'{V}/vm?clusters=domain-c8'): (200, lista), ('GET', f'{V}/vm/vm-101'): (500, b'')},
                   clusteres=[self.cpd])
        self.assertEqual(self.m(self.app01).cpu, antes.cpu)
        self.assertFalse(any('aplicacion-uno' in a for a in LecturaCluster.objects.get(cluster=self.cpd).avisos))
        self.assertEqual(VirtualLeida.objects.get(maquina=self.app01).ref, '')
        self.ahora += timezone.timedelta(minutes=15)
        self.ronda(clusteres=[self.cpd])
        self.assertEqual(VirtualLeida.objects.get(maquina=self.app01).ref, 'vm-101')

    def test_una_copia_con_la_misma_mac_en_otro_cluster(self):
        # Laboratorio tiene una copia de app01 con su misma MAC (la de otro CPD, o una restaurada), apagada
        lab = Cluster.objects.create(nombre='Laboratorio', plataforma='vmware', perfil_de_acceso=self.perfil_vc)
        esx_lab = Maquina.objects.create(nombre='esx-lab.example.org', categoria=self.hipervisor)
        copia = '5003a1b2-0000-4000-8000-000000000901'

        def del_lab(estado):
            return {('GET', f'{V}/host?clusters=domain-c9'): (200, js([{'host': 'host-21',
                                                                        'name': 'esx-lab.example.org'}])),
                    ('GET', f'{V}/vm?clusters=domain-c9'): (200, js([{'vm': 'vm-901', 'name': 'app01-copia',
                                                                      'power_state': estado}])),
                    ('GET', f'{V}/vm?hosts=host-21'): (200, js([{'vm': 'vm-901'}])),
                    ('GET', f'{V}/vm/vm-901'): (200, js({'power_state': estado, 'identity': {'instance_uuid': copia},
                                                         'nics': {'4000': {'mac_address': '02:00:00:00:03:01'}}}))}

        def vuelta(del_cpd=None, lab_en=None):
            self.ahora += timezone.timedelta(minutes=15)
            self.ronda(del_cpd, clusteres=[self.cpd])
            self.ronda(del_lab(lab_en or 'POWERED_OFF'), clusteres=[lab])

        vuelta()
        antes = len(eventos(self.m(self.app01)))
        vuelta()
        app01 = self.m(self.app01)
        self.assertEqual((app01.host, app01.cluster, app01.estado), (self.esx01, self.cpd, 'activa'))
        self.assertEqual(VirtualLeida.objects.get(maquina=self.app01).id_externo, UUID_101)
        self.assertEqual(len(eventos(app01)), antes)
        avisos = LecturaCluster.objects.get(cluster=lab).avisos
        self.assertTrue(any('es de «aplicacion-uno», que va con la virtual «app01» del clúster «CPD Principal»' in a
                            for a in avisos), avisos)
        self.assertFalse(EquipoDescubierto.objects.filter(nombre='app01-copia').exists())
        # se apaga la de CPD y se enciende la copia (el otro CPD toma el relevo): la máquina pasa a la copia, y la de
        # antes, apagada, no se la vuelve a quitar
        apagada = {('GET', f'{V}/vm?clusters=domain-c8'): (200, js([{'vm': 'vm-101', 'name': 'app01',
                                                                       'power_state': 'POWERED_OFF'}])),
                   ('GET', f'{V}/vm/vm-101'): (200, js({'power_state': 'POWERED_OFF',
                                                        'identity': {'instance_uuid': UUID_101},
                                                        'nics': {'4000': {'mac_address': '02:00:00:00:03:01'}}}))}
        vuelta(apagada, 'POWERED_ON')
        antes = len(eventos(self.m(self.app01)))
        vuelta(apagada, 'POWERED_ON')
        app01 = self.m(self.app01)
        self.assertEqual((app01.host, app01.cluster, app01.estado), (esx_lab, lab, 'activa'))
        self.assertEqual((VirtualLeida.objects.get(maquina=self.app01).cluster, len(eventos(app01))), (lab, antes))
        self.assertTrue(any('que va con la virtual «app01-copia» del clúster «Laboratorio»' in a
                            for a in LecturaCluster.objects.get(cluster=self.cpd).avisos))

    def test_un_perfil_en_varios_clusteres_y_vcenter_con_uno_solo(self):
        # Sala Dos lleva el mismo perfil, y vCenter solo tiene «CPD Principal»: no lee ese (se quitarían sus virtuales)
        sala = Cluster.objects.create(nombre='Sala Dos', plataforma='vmware', perfil_de_acceso=self.perfil_vc)
        uno = {('GET', f'{V}/cluster'): (200, js([{'cluster': 'domain-c8', 'name': 'CPD Principal'}]))}
        leidos, _ = self.ronda(uno, clusteres=[self.cpd, sala])
        self.assertEqual(leidos['CPD Principal'].error, '')
        x = leidos['Sala Dos']
        self.assertEqual((x.configuracion, x.corregir), (True, A.CLUSTER_NO_ESTA))
        self.assertIn('el perfil lo tienen varios clústeres del inventario', x.error)
        self.assertEqual((self.m(self.app01).cluster, self.m(self.esx01).cluster), (self.cpd, self.cpd))
        # retirado el otro, el único con el perfil lee el único de vCenter, se llame como se llame
        Cluster.objects.filter(pk=self.cpd.pk).update(estado='retirado')
        leidos, _ = self.ronda(uno, clusteres=[sala])
        self.assertEqual(leidos['Sala Dos'].error, '')
        self.assertIn('En vCenter se llama «CPD Principal»', leidos['Sala Dos'].texto())

    def test_un_host_que_pasa_a_otro_cluster_del_mismo_vcenter(self):
        # esx01 (añadido a vCenter por su nombre: la API no da su IP) pasa de «CPD Principal» a «Laboratorio», con
        # app01: «Laboratorio» se lo lleva en cuanto «CPD Principal» deja de darlo (en la misma ronda si «CPD
        # Principal» se lee antes; si no, en la siguiente)
        lab = Cluster.objects.create(nombre='Laboratorio', plataforma='vmware', perfil_de_acceso=self.perfil_vc)
        vacio_c9 = {('GET', f'{V}/host?clusters=domain-c9'): (200, js([])),
                    ('GET', f'{V}/vm?clusters=domain-c9'): (200, js([]))}
        self.ronda(vacio_c9, clusteres=[self.cpd, lab])
        self.assertEqual((self.m(self.esx01).cluster, self.m(self.app01).cluster), (self.cpd, self.cpd))
        self.assertEqual(LecturaCluster.objects.get(cluster=self.cpd).hosts_leidos,
                         [{'nombre': 'esx01.example.org', 'ip': ''},
                          {'nombre': '198.51.100.12', 'ip': '198.51.100.12'}])
        movido = {('GET', f'{V}/host?clusters=domain-c8'): (200, js([
                      {'host': 'host-12', 'name': '198.51.100.12', 'connection_state': 'CONNECTED'}])),
                  ('GET', f'{V}/vm?clusters=domain-c8'): (200, js([
                      {'vm': 'vm-102', 'name': 'app02', 'power_state': 'POWERED_OFF'}])),
                  ('GET', f'{V}/host?clusters=domain-c9'): (200, js([
                      {'host': 'host-11', 'name': 'esx01.example.org', 'connection_state': 'CONNECTED'}])),
                  ('GET', f'{V}/vm?clusters=domain-c9'): (200, js([
                      {'vm': 'vm-101', 'name': 'app01', 'power_state': 'POWERED_ON', 'cpu_count': 2,
                       'memory_size_MiB': 4096}])),
                  ('GET', f'{V}/vm?hosts=host-11'): (200, js([{'vm': 'vm-101'}]))}
        # «Laboratorio» se lee antes: «CPD Principal» todavía lo daba en su última lectura buena (un aviso), y en la
        # ronda siguiente, ya no
        self.ahora += timezone.timedelta(minutes=15)
        self.ronda(movido, clusteres=[lab, self.cpd])
        self.assertEqual(self.m(self.esx01).cluster, self.cpd)
        self.assertTrue(any('El host «esx01.example.org» se llama como «ESX01.example.org», que es del clúster «CPD '
                            'Principal»' in a for a in LecturaCluster.objects.get(cluster=lab).avisos))
        for _ in range(2):
            self.ahora += timezone.timedelta(minutes=15)
            self.ronda(movido, clusteres=[lab, self.cpd])
            self.assertEqual((self.m(self.esx01).cluster, self.m(self.app01).cluster,
                              VirtualLeida.objects.get(maquina=self.app01).cluster), (lab, lab, lab))
            self.assertEqual(self.m(self.app01).host, self.esx01)
        self.assertFalse(any('ESX01' in a for a in LecturaCluster.objects.get(cluster=lab).avisos))
        self.assertFalse(any('aplicacion-uno' in a for a in LecturaCluster.objects.get(cluster=self.cpd).avisos))
        # vuelve a «CPD Principal»: si el que lo deja de dar se lee antes, en la misma ronda
        self.ahora += timezone.timedelta(minutes=15)
        self.ronda(vacio_c9, clusteres=[lab, self.cpd])
        self.assertEqual((self.m(self.esx01).cluster, self.m(self.app01).cluster), (self.cpd, self.cpd))

    def test_dos_clusteres_que_se_llaman_igual_sin_mirar_mayusculas(self):
        # el inventario no deja ponerle el perfil a uno que se llama como otro que ya lo lleva (los dos leerían el
        # mismo clúster de vCenter)
        with self.assertRaises(ValidationError) as e:
            Cluster(nombre='cpd  principal', plataforma='vmware', perfil_de_acceso=self.perfil_vc).full_clean()
        self.assertIn('se llama igual sin mirar mayúsculas', str(e.exception.message_dict['perfil_de_acceso']))
        Cluster(nombre='cpd principal', plataforma='vmware', perfil_de_acceso=self.perfil_vc,
                estado='retirado').full_clean()
        # si ya están (de antes, o sin pasar por el formulario): no se lee ninguno, y nada pasa del uno al otro
        self.ronda(clusteres=[self.cpd])
        buena = LecturaCluster.objects.get(cluster=self.cpd).ultima_buena
        otro = Cluster.objects.create(nombre='cpd principal', plataforma='vmware', perfil_de_acceso=self.perfil_vc)
        app02 = Maquina.objects.create(nombre='app02', tipo='virtual', host=self.esx02)
        maquinas = (self.esx01, self.esx02, self.app01, app02)
        antes = [(self.m(m).cluster_id, len(eventos(self.m(m)))) for m in maquinas]
        for _ in range(3):
            self.ahora += timezone.timedelta(minutes=15)
            _, lector = self.ronda(clusteres=[self.cpd])
            self.assertEqual(lector.llamadas, [])           # no se le manda nada a vCenter
            self.ronda(clusteres=[otro])
            self.ronda(clusteres=[otro, self.cpd])
            self.assertEqual([(self.m(m).cluster_id, len(eventos(self.m(m)))) for m in maquinas], antes)
        self.assertEqual(VirtualLeida.objects.get(maquina=self.app01).cluster, self.cpd)
        for cluster, el_otro in ((self.cpd, otro), (otro, self.cpd)):
            lec = LecturaCluster.objects.get(cluster=cluster)
            self.assertEqual((lec.estado, lec.corregir), ('aviso', ronda.MISMO_NOMBRE))
            self.assertIn(f'El clúster «{el_otro}» lleva el mismo perfil de vCenter y se llama igual sin mirar '
                          'mayúsculas', lec.error)
        self.assertEqual(LecturaCluster.objects.get(cluster=self.cpd).ultima_buena, buena)
        # retirado uno, el otro se lee
        Cluster.objects.filter(pk=otro.pk).update(estado='retirado')
        leidos, _ = self.ronda(clusteres=[self.cpd])
        self.assertEqual(leidos['CPD Principal'].error, '')

    def test_un_cluster_que_vcenter_no_tiene(self):
        Cluster.objects.filter(pk=self.cpd.pk).update(nombre='Otro')
        leidos, _ = self.ronda(clusteres=[Cluster.objects.get(pk=self.cpd.pk)])
        x = leidos['Otro']
        self.assertTrue(x.configuracion)
        self.assertEqual(x.corregir, A.CLUSTER_NO_ESTA)
        self.assertIn('no tiene un clúster que se llame «Otro»', x.error)
        self.assertNotIn(UUID_102, x.error)


class LaOrden(ConCluster):
    def lee_snmp(self, *args, lector=None):
        salida = io.StringIO()
        with mock.patch.dict(ronda.LECTORES, {'proxmox': lector or Lector(), 'vcenter': lector or Lector()}):
            call_command('lee_snmp', *args, stdout=salida)
        return salida.getvalue()

    def test_simular_un_cluster(self):
        texto = self.lee_snmp('--cluster', 'proxmox cpd', '--simular')
        self.assertIn('Clúster «Proxmox CPD» (pve1.example.org), Proxmox VE 8.2.4', texto)
        self.assertIn('2 hosts y 3 virtuales leídas (y 2 plantillas, que no cuentan).', texto)
        self.assertIn('  ~ «web01»: clúster: — → Proxmox CPD (el de su host), host: PVE2 → nodo-a.example.org', texto)
        self.assertIn('1 clúster leído, sin errores (simulado: no se ha guardado nada).', texto)
        self.assertNotIn(SECRETO, texto)
        self.assertFalse(LecturaCluster.objects.exists())
        self.assertEqual(self.m(self.web).host, self.pve2)

    def test_todo(self):
        texto = self.lee_snmp()
        self.assertIn('Clúster «Proxmox CPD»', texto)
        self.assertIn('Ninguna máquina tiene un perfil de acceso', texto)
        self.assertEqual(self.m(self.web).host, self.pve1)
        self.assertTrue(LecturaCluster.objects.filter(cluster=self.cluster).exists())

    def test_solo_el_cluster_y_sus_avisos(self):
        texto = self.lee_snmp('--cluster', 'Proxmox CPD', lector=Lector({f'{P}/nodes': (403, pve(None))}))
        self.assertIn('AVISO: Clúster «Proxmox CPD» (pve1.example.org): No deja leer al token (403)', texto)
        self.assertIn(f'Qué corregir: {A.SIN_PERMISO[A.PROXMOX]}.', texto)
        self.assertIn('1 clúster leído, 1 con un aviso de configuración.', texto)
        with self.assertRaisesRegex(CommandError, '«Otro» no se lee por la API de un hipervisor'):
            self.lee_snmp('--cluster', 'Otro')


@override_settings(INVENTARIO_CLAVE_CIFRADO=CLAVE_SERVIDOR)
class ElPerfil(ConCluster):
    def alta(self, **datos):
        base = {'nombre': 'Nuevo', 'tipo': 'proxmox', 'puerto': '161', 'espera': '2', 'reintentos': '1'}
        return self.client.post(url_de(PerfilAcceso, 'nuevo'), {**base, **datos})

    def test_uno_de_proxmox(self):
        r = self.alta(id_token=TOKEN, nuevo_secreto_token=f' {SECRETO}\n', servidor=' PVE1.Example.org. ')
        self.assertEqual(r.status_code, 302, r.context and r.context['form'].errors)
        p = PerfilAcceso.objects.get(nombre='Nuevo')
        # el puerto y la espera de serie de SNMP pasan a los de Proxmox VE
        self.assertEqual((p.usuario, p.servidor, p.puerto, p.espera), (TOKEN, 'pve1.example.org', 8006, 10))
        self.assertNotEqual(p.clave_api, SECRETO)
        self.assertEqual(p.lee('clave_api'), SECRETO)
        self.assertEqual(p.acceso_hipervisor().secreto, SECRETO)
        for url in (p.get_absolute_url(), url_de(PerfilAcceso, 'lista'), url_de(PerfilAcceso, 'editar', p.pk),
                    url_de(PerfilAcceso, 'historial', p.pk)):
            html = self.abre(url).content.decode()
            self.assertNotIn(SECRETO, html)
            self.assertNotIn(p.clave_api, html)
        # al editar, vacío = el que había
        r = self.client.post(url_de(PerfilAcceso, 'editar', p.pk), {
            'nombre': 'Nuevo', 'tipo': 'proxmox', 'puerto': '8006', 'espera': '10', 'reintentos': '1',
            'id_token': TOKEN, 'servidor': 'pve1.example.org'})
        self.assertEqual(r.status_code, 302, r.context and r.context['form'].errors)
        self.assertEqual(PerfilAcceso.objects.get(pk=p.pk).lee('clave_api'), SECRETO)

    def test_uno_de_vcenter(self):
        r = self.alta(tipo='vcenter', cuenta=CUENTA, nueva_contrasena=CONTRASENA, servidor='vcenter.example.org')
        self.assertEqual(r.status_code, 302, r.context and r.context['form'].errors)
        p = PerfilAcceso.objects.get(nombre='Nuevo')
        self.assertEqual((p.usuario, p.puerto, p.lee('contrasena'), p.clave_api), (CUENTA, 443, CONTRASENA, ''))
        self.assertNotIn(CONTRASENA, self.abre(p.get_absolute_url()).content.decode())

    def test_lo_que_no_vale(self):
        casos = [({'id_token': 'inventario@pve', 'nuevo_secreto_token': SECRETO, 'servidor': 'pve1.example.org'},
                  'id_token', 'Un ID de token es usuario@reino!nombre'),
                 ({'id_token': TOKEN, 'nuevo_secreto_token': 'con espacio', 'servidor': 'pve1.example.org'},
                  'nuevo_secreto_token', 'El secreto del token no lleva espacios'),
                 ({'id_token': TOKEN, 'nuevo_secreto_token': SECRETO, 'servidor': 'https://pve1.example.org:8006'},
                  'servidor', ''),
                 ({'id_token': TOKEN, 'nuevo_secreto_token': SECRETO, 'servidor': '127.0.0.1'},
                  'servidor', 'de bucle local'),
                 ({'id_token': TOKEN, 'nuevo_secreto_token': SECRETO, 'servidor': 'LocalHost'},
                  'servidor', 'localhost es el propio servidor'),
                 ({'id_token': TOKEN, 'nuevo_secreto_token': SECRETO, 'servidor': 'pve.localhost'},
                  'servidor', 'pve.localhost es el propio servidor'),
                 ({'id_token': TOKEN, 'nuevo_secreto_token': SECRETO, 'servidor': '0x7f.1'},
                  'servidor', 'No es una IP válida'),
                 ({'tipo': 'vcenter', 'cuenta': 'a:b', 'nueva_contrasena': CONTRASENA, 'servidor': 'vc.example.org'},
                  'cuenta', 'no lleva «:»')]
        for datos, campo, texto in casos:
            with self.subTest(campo=campo, texto=texto):
                r = self.alta(**datos)
                self.assertEqual(r.status_code, 200)
                self.assertIn(texto, ' '.join(r.context['form'].errors.get(campo, ['(sin error)'])))
                self.assertNotIn(SECRETO, r.content.decode())
                self.assertNotIn(CONTRASENA, r.content.decode())
        self.assertFalse(PerfilAcceso.objects.filter(nombre='Nuevo').exists())

    def test_al_cambiar_de_tipo_la_clave_no_pasa_al_nuevo(self):
        # un perfil del cortafuegos con su clave, sin máquinas: a Proxmox VE, sin escribir el secreto, no se queda con
        # ella (se mandaría al servidor del perfil)
        perfil = PerfilAcceso(nombre='Cortafuegos', tipo='panos', puerto=443, espera=10)
        perfil.pon('clave_api', 'CLAVE-DEL-CORTAFUEGOS-1')
        perfil.save()
        editar = url_de(PerfilAcceso, 'editar', perfil.pk)
        datos = {'nombre': 'Cortafuegos', 'tipo': 'proxmox', 'puerto': '443', 'espera': '10', 'reintentos': '1',
                 'id_token': TOKEN, 'servidor': 'otro.example.org'}
        r = self.client.post(editar, datos)
        self.assertEqual(r.status_code, 200)
        self.assertIn('Escribe el secreto del token otra vez',
                      ' '.join(r.context['form'].errors['nuevo_secreto_token']))
        self.assertEqual(PerfilAcceso.objects.get(pk=perfil.pk).tipo, 'panos')
        r = self.client.post(editar, {**datos, 'nuevo_secreto_token': SECRETO})
        self.assertEqual(r.status_code, 302, r.context and r.context['form'].errors)
        self.assertEqual(PerfilAcceso.objects.get(pk=perfil.pk).acceso_hipervisor().secreto, SECRETO)
        # y al revés: al cortafuegos sin escribir la clave, se queda sin ninguna (no con el secreto del token)
        r = self.client.post(editar, {'nombre': 'Cortafuegos', 'tipo': 'panos', 'puerto': '8006', 'espera': '10',
                                      'reintentos': '1'})
        self.assertEqual(r.status_code, 302, r.context and r.context['form'].errors)
        perfil = PerfilAcceso.objects.get(pk=perfil.pk)
        self.assertEqual((perfil.tipo, perfil.puerto, perfil.clave_api, perfil.clave_api_escrita), ('panos', 443, '',
                                                                                                    None))
        # también sin el formulario: la del tipo de antes no se queda; una escrita (pon), sí
        perfil.pon('clave_api', 'CLAVE-DEL-CORTAFUEGOS-2')
        perfil.save()
        perfil.tipo, perfil.servidor, perfil.usuario = 'proxmox', 'otro.example.org', TOKEN
        perfil.save()
        self.assertEqual(PerfilAcceso.objects.get(pk=perfil.pk).clave_api, '')
        perfil.pon('clave_api', SECRETO)
        perfil.save()
        self.assertEqual(PerfilAcceso.objects.get(pk=perfil.pk).lee('clave_api'), SECRETO)

    def test_con_otro_servidor_el_secreto_se_vuelve_a_escribir(self):
        editar = url_de(PerfilAcceso, 'editar', self.perfil.pk)
        datos = {'nombre': 'Proxmox CPD', 'tipo': 'proxmox', 'puerto': '8006', 'espera': '10', 'reintentos': '1',
                 'id_token': TOKEN, 'huella_tls': HUELLA}
        r = self.client.post(editar, {**datos, 'servidor': 'otro.example.org'})
        self.assertEqual(r.status_code, 200)
        self.assertIn('Escribe el secreto del token otra vez',
                      ' '.join(r.context['form'].errors['nuevo_secreto_token']))
        self.assertEqual(PerfilAcceso.objects.get(pk=self.perfil.pk).servidor, 'pve1.example.org')
        # el mismo, escrito de otra forma: se queda con el que tenía
        r = self.client.post(editar, {**datos, 'servidor': ' PVE1.Example.org. '})
        self.assertEqual(r.status_code, 302, r.context and r.context['form'].errors)
        self.assertEqual(PerfilAcceso.objects.get(pk=self.perfil.pk).lee('clave_api'), SECRETO)
        # en vCenter, la contraseña
        r = self.client.post(url_de(PerfilAcceso, 'editar', self.perfil_vc.pk), {
            'nombre': 'vCenter', 'tipo': 'vcenter', 'puerto': '443', 'espera': '10', 'reintentos': '1',
            'cuenta': CUENTA, 'servidor': 'otro-vcenter.example.org'})
        self.assertEqual(r.status_code, 200)
        self.assertIn('Escribe la contraseña otra vez', ' '.join(r.context['form'].errors['nueva_contrasena']))
        self.assertNotIn(CONTRASENA, r.content.decode())

    def test_con_una_huella_nueva_o_sin_ninguna_el_secreto_se_vuelve_a_escribir(self):
        # con una huella nueva, el secreto iría a quien presente ese certificado; sin ninguna, a quien valide la cadena
        # del sistema: las dos cosas piden volver a escribirlo. Quitar una de varias, o cambiar el puerto, no
        otra = ':'.join(['CD'] * 32)
        editar = url_de(PerfilAcceso, 'editar', self.perfil.pk)
        datos = {'nombre': 'Proxmox CPD', 'tipo': 'proxmox', 'puerto': '8006', 'espera': '10', 'reintentos': '1',
                 'id_token': TOKEN, 'servidor': 'pve1.example.org'}
        for huellas in (otra, f'{HUELLA}\n{otra}', ''):
            with self.subTest(huellas=huellas):
                r = self.client.post(editar, {**datos, 'huella_tls': huellas})
                self.assertEqual(r.status_code, 200)
                self.assertIn('Escribe el secreto del token otra vez: con otro tipo de perfil, otro servidor, una '
                              'huella del certificado nueva o sin ninguna',
                              ' '.join(r.context['form'].errors['nuevo_secreto_token']))
                p = PerfilAcceso.objects.get(pk=self.perfil.pk)
                self.assertEqual((p.huella_tls, p.lee('clave_api')), (HUELLA, SECRETO))
        r = self.client.post(editar, {**datos, 'huella_tls': f'{HUELLA}\n{otra}', 'nuevo_secreto_token': 'otro-1'})
        self.assertEqual(r.status_code, 302, r.context and r.context['form'].errors)
        p = PerfilAcceso.objects.get(pk=self.perfil.pk)
        self.assertEqual((p.huellas, p.lee('clave_api')), ((HUELLA, otra), 'otro-1'))
        # una de las dos fuera, y otro puerto: se queda con el que tenía
        r = self.client.post(editar, {**datos, 'puerto': '8007', 'huella_tls': otra})
        self.assertEqual(r.status_code, 302, r.context and r.context['form'].errors)
        p = PerfilAcceso.objects.get(pk=self.perfil.pk)
        self.assertEqual((p.puerto, p.huella_tls, p.lee('clave_api')), (8007, otra, 'otro-1'))
        # en vCenter (sin huella), la contraseña al ponerle la primera
        editar = url_de(PerfilAcceso, 'editar', self.perfil_vc.pk)
        datos = {'nombre': 'vCenter', 'tipo': 'vcenter', 'puerto': '443', 'espera': '10', 'reintentos': '1',
                 'cuenta': CUENTA, 'servidor': 'vcenter.example.org'}
        r = self.client.post(editar, {**datos, 'huella_tls': HUELLA})
        self.assertEqual(r.status_code, 200)
        self.assertIn('Escribe la contraseña otra vez', ' '.join(r.context['form'].errors['nueva_contrasena']))
        self.assertNotIn(CONTRASENA, r.content.decode())
        self.assertEqual(PerfilAcceso.objects.get(pk=self.perfil_vc.pk).huella_tls, '')
        r = self.client.post(editar, {**datos, 'puerto': '8443'})
        self.assertEqual(r.status_code, 302, r.context and r.context['form'].errors)
        self.assertEqual(PerfilAcceso.objects.get(pk=self.perfil_vc.pk).lee('contrasena'), CONTRASENA)

    def test_la_migracion_quita_a_los_clusteres_los_perfiles_de_otro_tipo(self):
        # antes, un clúster podía llevar uno de SNMP (el formulario y el Excel no miraban su tipo): con él no se podía
        # guardar ni el clúster ni el perfil
        import importlib

        from django.apps import apps
        snmp = PerfilAcceso.objects.create(nombre='SNMP del clúster viejo', tipo='snmp_v2c')
        viejo = Cluster.objects.create(nombre='CPD viejo', plataforma='vmware', perfil_de_acceso=snmp)
        with self.assertRaises(ValidationError):
            snmp.full_clean()
        migracion = importlib.import_module('maquinas.migrations.0022_clusteres_sin_perfil_de_otro_tipo')
        with contextlib.redirect_stdout(io.StringIO()):
            migracion.quita_los_de_otro_tipo(apps, None)
        viejo = Cluster.objects.get(pk=viejo.pk)
        self.assertIsNone(viejo.perfil_de_acceso)
        motivo = 'Un clúster solo se lee con un perfil de vCenter o de Proxmox VE: se le quita el de otro tipo'
        self.assertEqual((eventos(viejo)[0]['quien'], eventos(viejo)[0]['motivo']), ('Migración', motivo))
        self.assertEqual(Cluster.objects.get(pk=self.cluster.pk).perfil_de_acceso, self.perfil)
        snmp.full_clean()
        viejo.full_clean()

    def test_donde_se_puede_poner(self):
        snmp = PerfilAcceso.objects.create(nombre='Switches', tipo='snmp_v2c')
        casos = [(Cluster(nombre='C1', plataforma='proxmox', perfil_de_acceso=snmp), 'perfil_de_acceso'),
                 (Cluster(nombre='C2', plataforma='vmware', perfil_de_acceso=self.perfil), 'perfil_de_acceso'),
                 (Cluster(nombre='C3', plataforma='proxmox', perfil_de_acceso=self.perfil), 'perfil_de_acceso'),
                 (Maquina(nombre='m1', perfil_de_acceso=self.perfil), 'perfil_de_acceso')]
        for objeto, campo in casos:
            with self.subTest(str(objeto)):
                with self.assertRaises(ValidationError) as e:
                    objeto.full_clean()
                self.assertIn(campo, e.exception.message_dict)
        # uno de vCenter sí puede ir en varios clústeres de vCenter
        Cluster(nombre='C4', plataforma='vmware', perfil_de_acceso=self.perfil_vc).full_clean()
        # y el perfil de un clúster no se puede cambiar a uno de SNMP
        self.perfil.tipo = 'snmp_v2c'
        with self.assertRaises(ValidationError):
            self.perfil.full_clean()


class Paginas(ConCluster):
    def test_probar(self):
        url = reverse('descubrimiento:perfilacceso_probar', args=[self.perfil.pk])
        self.assertContains(self.abre(self.perfil.get_absolute_url()), url)
        html = self.abre(url).content.decode()
        self.assertIn('Lee la API de Proxmox VE en <b>pve1.example.org</b>', html)
        lector = Lector()
        with mock.patch.dict(ronda.LECTORES, {'proxmox': lector}), \
                self.assertLogs('nucleo.auditoria', logging.INFO) as registro:
            r = self.client.post(url)
        html = r.content.decode()
        self.assertIn('Proxmox VE 8.2.4', html)
        self.assertIn('pve1, pve2', html)
        self.assertIn('3 (2 encendidas)', html)
        self.assertNotIn(SECRETO, html)
        (acceso, _, ligera), = lector.llamadas
        self.assertTrue(ligera)
        self.assertEqual((acceso.espera, acceso.reintentos), (10.0, 0))
        self.assertIn("perfil='Proxmox CPD'", registro.output[0])
        self.assertNotIn(SECRETO, registro.output[0])
        # un certificado que no se acepta: su huella
        error = A.ErrorHipervisor('el certificado no vale', huella=HUELLA, certificado=A.CERTIFICADO_OTRO)
        with mock.patch.dict(ronda.LECTORES, {'proxmox': mock.Mock(side_effect=error)}):
            self.assertContains(self.client.post(url), HUELLA)
        self.assertFalse(LecturaCluster.objects.exists())

    def test_las_fichas_y_lecturas_snmp(self):
        self.ronda()
        html = self.abre(self.cluster.get_absolute_url()).content.decode()
        self.assertIn('Lectura por la API', html)
        self.assertIn('2 de 2 hosts y 2 de 3 virtuales en el inventario', html)
        html = self.abre(reverse('escaner:lecturas_snmp')).content.decode()
        self.assertIn('Clústeres que se leen por la API de su hipervisor (1)', html)
        self.assertIn('vm-vieja', html)
        html = self.abre(self.perfil.get_absolute_url()).content.decode()
        self.assertIn('Clústeres que se leen con este perfil (1)', html)
        self.assertNotIn(SECRETO, html)
