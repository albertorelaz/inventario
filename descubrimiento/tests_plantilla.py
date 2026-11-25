"""
La plantilla «Resultado de escaneo»: lo que da una herramienta de escaneo entra en la cola de equipos
descubiertos como si lo hubiera visto el descubrimiento (apuntar.apunta, fuente «Resultado de escaneo»).

- Con IP (sin registrar: se da de alta en Revisar), solo con MAC, con una IP de DHCP (aviso, no error), con una
  MAC aleatoria, con una MAC que ya es de una máquina (no crea fila y lo dice), con VRF y sin ella (la
  misma IP en dos VRF).
- Lo que ya está en la cola se pone al día al importar (como visto ahora); uno revisado cuya máquina ya no lo tiene
  vuelve a pendiente.
- Lo que da de alta una hoja anterior del mismo fichero (máquinas, Direcciones IP) ya estará en el inventario.
- Errores, permisos y la exportación de la lista (con lo que solo sale al exportar: SOLO_EXPORTACION).
- En importa_global (el Excel de todo el inventario) cada fila entra tal cual estaba, con lo que pusieron el
  descubrimiento y la revisión; en la web, eso no se lee.

Las columnas se buscan por su título (el motor de importar pone «ID» delante). MACs de documentación
(00:00:5E:00:53:xx) y fabricantes inventados.
"""
import io
from datetime import datetime, timedelta
from types import SimpleNamespace
from unittest import mock

from django.contrib.auth import get_user_model
from django.contrib.auth.models import Permission
from django.db import connection, transaction
from django.test.utils import CaptureQueriesContext
from django.urls import reverse
from django.utils import timezone
from openpyxl import load_workbook

from importacion import proceso
from importacion import tests as pruebas_importar
from importacion import tests_cambios
from importacion.paginas import de_la_pagina
from importacion.permisos import puede_importar
from importacion.plantillas import POR_CLAVE, por_clave, todas
from importacion.reglas import REGLAS, ReglaResultadoEscaneo, Revisada, orden, texto_id
from maquinas.models import MAC, Fabricante
from nucleo.ficha import url_de
from nucleo.historial import eventos
from nucleo.models import Ajustes, tal_cual
from nucleo.pruebas import ConsultasFijas, PruebaWeb, inet
from nucleo.pruebas import red as red_de
from red.models import DireccionIP, Segmento

from .apuntar import apunta
from .models import EquipoDescubierto

MAC_1, MAC_2, MAC_3 = '00:00:5e:00:53:01', '00:00:5e:00:53:02', '00:00:5e:00:53:03'
ALEATORIA = '06:00:5e:00:53:04'         # administrada localmente (segunda cifra 6): la de un móvil
HOJA = 'Resultado de escaneo'
CABECERA = ['IP', 'VRF', 'MAC', 'Nombre', 'Sistema operativo', 'Fabricante', 'Modelo', 'Nº de serie']
# con lo que ponen el descubrimiento y la revisión (solo lo lee importa_global)
COMPLETA = [*CABECERA, 'Comentarios', 'Fuente', 'Visto por', 'Primera vez visto', 'Última vez visto', 'Estado',
            'Motivo (si se ignora)', 'Máquina', 'Revisado por', 'Revisado el']
EXPORTAR = reverse('descubrimiento:equipodescubierto_exportar')


def registradas(*ips):
    """Las de esas IPs que están registradas (en cualquier VRF)."""
    return [ip for ip in ips if DireccionIP.objects.filter(direccion__host_es=ip).exists()]


def fila(ip='', mac='', nombre='', vrf='', sistema='', fabricante='', modelo='', serie=''):
    return [ip, vrf, mac, nombre, sistema, fabricante, modelo, serie]


class ConPlantilla(PruebaWeb):
    sube, comprueba, filas, importa = (pruebas_importar.Importar.sube, pruebas_importar.Importar.comprueba,
                                       pruebas_importar.Importar.filas, pruebas_importar.Importar.importa)
    huella = pruebas_importar.Importar.huella

    def setUp(self):
        super().setUp()
        # sus filas llevan la columna VRF (los datos de las pruebas tienen una IP en un VRF): sin «Usa VRF», la
        # plantilla no la lleva (lo mira SinUsaVRF)
        Ajustes.objects.update_or_create(pk=1, defaults={'usa_vrf': True})

    def escaneo(self, *filas, cabecera=CABECERA):
        """Sube un resultado de escaneo con esas filas: (importación, sus filas revisadas)."""
        importacion, analisis = self.comprueba({HOJA: [cabecera, *filas]})
        return importacion, self.filas(analisis, HOJA)

    @staticmethod
    def mensajes(f):
        return ' '.join(f.errores + f.avisos)

    @staticmethod
    def columna(filas, titulo):
        """Los valores de una columna, por su título (con o sin el «*» de las obligatorias)."""
        n = [str(c).removesuffix(' *') for c in filas[0]].index(titulo)
        return [f[n] for f in filas[1:]]


class LaPlantilla(ConPlantilla):
    def test_sus_columnas_y_su_sitio(self):
        p = POR_CLAVE['resultado-de-escaneo']
        self.assertEqual((p.hoja, p.modelo, p.seccion, p.menu), (HOJA, 'descubrimiento.EquipoDescubierto',
                                                                 'Descubrimiento', 'Equipos descubiertos'))
        columnas = {c.titulo: c for c in p.columnas}
        for titulo in CABECERA:
            self.assertIn(titulo, columnas)
        self.assertEqual(columnas['VRF'].lista, 'vrf')
        self.assertFalse(p.obligatorias)                    # ninguna: cada fila lleva la IP o la MAC
        self.assertIs(REGLAS['descubrimiento.EquipoDescubierto'], ReglaResultadoEscaneo)
        # «Uso diario» importa resultados de escaneo, pero no añade equipos a mano
        self.assertEqual(ReglaResultadoEscaneo.permiso_alta, 'descubrimiento.change_equipodescubierto')
        self.assertFalse(getattr(EquipoDescubierto, 'NO_SE_IMPORTA', False))
        # la única de su tabla (ya no sale la automática de su formulario), y su hoja va detrás de la de las IPs
        self.assertEqual([x.clave for x in todas() if x.modelo == 'descubrimiento.EquipoDescubierto'],
                         ['resultado-de-escaneo'])
        claves = orden()
        self.assertGreater(claves.index('resultado-de-escaneo'), claves.index('direcciones-ip'))
        self.assertGreater(claves.index('resultado-de-escaneo'), max(claves.index(x.clave) for x in todas()
                                                                       if x.modelo == 'maquinas.Maquina'))

    def test_es_la_de_su_lista(self):
        r = self.abre(url_de(EquipoDescubierto, 'lista'))
        self.assertEqual(r.context['importar'].clave, 'resultado-de-escaneo')
        self.assertEqual(de_la_pagina(EquipoDescubierto, r.wsgi_request).clave, 'resultado-de-escaneo')
        plantilla = self.abre(reverse('importacion:plantilla', args=['resultado-de-escaneo']))
        hoja = load_workbook(io.BytesIO(plantilla.content))[HOJA]
        # por su título: el motor de importar pone «ID» delante
        titulos = {str(c.value).removesuffix(' *') for c in hoja[1] if c.value}
        for titulo in CABECERA:
            self.assertIn(titulo, titulos)


class Importar(ConPlantilla):
    def test_con_ip(self):
        """La IP que no está registrada se da de alta en Revisar, como la del escáner, y el equipo entra en la cola
        con lo detectado y la fuente «Resultado de escaneo»."""
        importacion, (f,) = self.escaneo(fila('10.20.0.60', MAC_1, 'impresora-planta2', sistema='Linux 6.1',
                                              fabricante='Acme', modelo='IMP-4000', serie='SERIE-0042'))
        self.assertEqual(f.estado, 'nueva', self.mensajes(f))
        self.assertIn('La IP 10.20.0.60 no está registrada: se dará de alta en Revisar.', f.avisos)
        self.assertFalse(DireccionIP.objects.filter(direccion__host_es='10.20.0.60').exists())   # aún nada
        self.assertEqual(self.importa(importacion)['creadas'], 1)
        e = EquipoDescubierto.objects.get(mac=MAC_1)
        self.assertEqual((e.ip.estado, str(e.ip.direccion), e.fuente, e.visto_por, e.estado),
                         ('revisar', '10.20.0.60/23', 'resultado', None, 'pendiente'))
        self.assertEqual((e.nombre, e.sistema_detectado, e.fabricante_detectado, e.modelo_detectado, e.num_serie),
                         ('impresora-planta2', 'Linux 6.1', 'Acme', 'IMP-4000', 'SERIE-0042'))
        self.assertEqual(e.ip.mac_vista, MAC_1)
        self.assertEqual(eventos(e)[0]['motivo'], f'Importación ({importacion.fichero})')

    def test_solo_con_mac(self):
        importacion, (f,) = self.escaneo(fila(mac='00-00-5E-00-53-01', nombre='camara-portal'))
        self.assertEqual(f.estado, 'nueva', self.mensajes(f))
        self.importa(importacion)
        e = EquipoDescubierto.objects.get()
        self.assertEqual((e.mac, e.ip, e.nombre), (MAC_1, None, 'camara-portal'))

    def test_con_ip_registrada_sin_mac(self):
        """Solo con una IP que ya está registrada (y no es de ninguna máquina): por su IP."""
        importacion, (f,) = self.escaneo(fila('10.20.0.200', nombre='equipo-enrutado'))
        self.assertEqual((f.estado, f.avisos), ('nueva', []))
        self.importa(importacion)
        self.assertEqual(EquipoDescubierto.objects.get().ip, self.d.ip_revisar)

    def test_con_ip_de_dhcp_es_un_aviso(self):
        """Una IP de un rango DHCP, la de red o la de difusión no se da de alta en Revisar: con una MAC que
        cuenta, el equipo se apunta solo por su MAC; sin ella, no se apunta, y es un aviso, no un error."""
        importacion, filas = self.escaneo(fila('10.20.1.250', MAC_1), fila('10.20.1.251'),
                                          fila('10.20.1.252', ALEATORIA), fila('10.20.1.255'), fila('10.20.0.0', MAC_2))
        self.assertEqual([f.estado for f in filas], ['nueva', 'existe', 'existe', 'existe', 'nueva'])
        self.assertTrue(all(not f.errores and f.existente is None for f in filas))
        por_mac, sin_mac, aleatoria, difusion, red = filas
        self.assertIn('La IP 10.20.1.250 es de un rango DHCP: no se da de alta en Revisar y el equipo se apunta solo '
                      'por su MAC.', por_mac.avisos)
        self.assertIn('La IP 10.20.1.251 es de un rango DHCP: no se da de alta en Revisar y, sin una MAC que cuente, '
                      'el equipo no se apunta.', sin_mac.avisos)
        self.assertIn('aleatoria', self.mensajes(aleatoria))
        self.assertIn('es la dirección de difusión de 10.20.0.0/23', self.mensajes(difusion))
        self.assertIn('es la dirección de red de 10.20.0.0/23', self.mensajes(red))
        resultado = self.importa(importacion)
        self.assertEqual((resultado['creadas'], resultado['existentes'], resultado['errores']), (2, 3, 0))
        self.assertEqual(sorted(EquipoDescubierto.objects.values_list('mac', 'ip')), [(MAC_1, None), (MAC_2, None)])
        self.assertFalse(registradas('10.20.1.250', '10.20.0.0'))

    def test_con_mac_aleatoria(self):
        """Una MAC aleatoria no identifica al equipo: con una IP que se registra, se apunta por su IP; sola, no se
        apunta (aviso). La de una máquina virtual QEMU/KVM sí cuenta."""
        importacion, filas = self.escaneo(fila('10.20.0.61', ALEATORIA, 'movil-visita'), fila(mac=ALEATORIA),
                                          fila(mac='52:54:00:12:34:56', nombre='vm-kvm'))
        por_ip, sola, kvm = filas
        self.assertEqual([f.estado for f in filas], ['nueva', 'existe', 'nueva'])
        self.assertIn('es aleatoria', self.mensajes(por_ip))
        self.assertIn('Sin una MAC que cuente ni una IP: no se apunta.', sola.avisos)
        self.importa(importacion)
        movil = EquipoDescubierto.objects.get(nombre='movil-visita')
        self.assertEqual((movil.mac, str(movil.ip)), (None, '10.20.0.61'))
        self.assertEqual(movil.ip.mac_vista, ALEATORIA)                 # la IP sí apunta la MAC con la que se vio
        self.assertEqual(EquipoDescubierto.objects.get(nombre='vm-kvm').mac, '52:54:00:12:34:56')
        self.assertEqual(EquipoDescubierto.objects.count(), 2)

    def test_lo_que_ya_es_de_una_maquina_no_crea_fila(self):
        """Una MAC que ya es de una máquina (o, sin MAC, una IP que es de una) no crea fila y lo dice. Su IP, si no
        está registrada, se da de alta como lo haría el escáner (Asignada a esa máquina); sin
        permiso para dar de alta IPs, no se registra (y no es un error)."""
        MAC.objects.create(direccion=MAC_3, maquina=self.d.pc)
        importacion, filas = self.escaneo(fila(mac='00-00-5E-00-53-03'), fila('10.20.0.145'),
                                          fila('10.20.0.62', '00-00-5E-00-53-03'))
        self.assertEqual([(f.estado, f.errores, f.existente) for f in filas],
                         [('existe', [], None)] * 2 + [('nueva', [], None)])
        self.assertIn('La MAC 00:00:5E:00:53:03 es de «OFICINAPC042»: ya está en el inventario.', filas[0].avisos)
        self.assertIn('La IP 10.20.0.145 es de «srv-web»: ya está en el inventario.', filas[1].avisos)
        self.assertIn('La IP 10.20.0.62 no está registrada: se dará de alta como Asignada, enlazada a «OFICINAPC042» '
                      'por su MAC.', filas[2].avisos)
        resultado = self.importa(importacion)
        self.assertEqual((resultado['creadas'], resultado['existentes'], resultado['errores']), (1, 2, 0))
        self.assertFalse(EquipoDescubierto.objects.exists())
        ip = DireccionIP.objects.get(direccion__host_es='10.20.0.62')
        self.assertEqual((ip.estado, ip.mac_vista, ip.maquina), ('asignada', MAC_3, self.d.pc))
        # sin permiso para dar de alta IPs
        usuario = get_user_model().objects.create_user('escaneos', '', None, is_staff=True)
        usuario.user_permissions.set(Permission.objects.filter(
            content_type__app_label='descubrimiento', codename__in=['add_equipodescubierto', 'change_equipodescubierto',
                                                                    'view_equipodescubierto']))
        self.client.force_login(usuario)
        importacion, (f,) = self.escaneo(fila('10.20.0.63', MAC_3))
        self.assertEqual((f.estado, f.errores), ('existe', []))
        self.assertIn('no tienes permiso para dar de alta IPs: no se registra', self.mensajes(f))
        self.importa(importacion)
        self.assertFalse(registradas('10.20.0.63'))

    def test_con_vrf_y_sin_ella(self):
        """Con VRF, la IP se busca en esa VRF; sin ella, en la tabla global. 10.20.0.171 está en las dos: en la
        global es del PC y en «Gestión», una reservada sin máquina."""
        Segmento.objects.create(red=red_de('10.30.0.0/24'), vrf=self.d.vrf, descripcion='Gestión')
        buenas = [fila('10.20.0.171', MAC_1, vrf='Gestión'), fila('10.20.0.171'), fila('10.20.0.171', vrf='gestión'),
                  fila('10.30.0.5', MAC_2, vrf='Gestión'), fila('10.30.0.6', MAC_3)]
        _, filas = self.escaneo(*buenas, fila('10.20.0.63', vrf='Otra'))
        en_vrf, global_del_pc, en_vrf_sin_mac, nueva_en_vrf, fuera_de_global, vrf_que_no_esta = filas
        self.assertEqual([f.estado for f in filas], ['nueva', 'existe', 'nueva', 'nueva', 'nueva', 'error'])
        self.assertIn('es de «OFICINAPC042»', self.mensajes(global_del_pc))
        self.assertEqual((en_vrf.avisos, en_vrf_sin_mac.avisos), ([], []))     # la de «Gestión» ya está registrada
        self.assertIn('La IP 10.30.0.5 no está registrada: se dará de alta en Revisar.', nueva_en_vrf.avisos)
        self.assertIn('La IP 10.30.0.6 no cae en ningún segmento: no se da de alta en Revisar y el equipo se apunta '
                      'solo por su MAC.', fuera_de_global.avisos)
        self.assertIn('VRF: no existe el VRF «Otra»', vrf_que_no_esta.errores)
        importacion, _ = self.escaneo(*buenas)
        self.importa(importacion)
        # la de «Gestión» sin MAC es la misma que la de la primera fila (la misma IP de la misma VRF)
        self.assertEqual(list(EquipoDescubierto.objects.filter(ip=self.d.ip_vrf).values_list('mac', flat=True)),
                         [MAC_1])
        self.assertFalse(EquipoDescubierto.objects.filter(ip=self.d.ip_pc).exists())
        nueva = DireccionIP.objects.get(direccion__host_es='10.30.0.5')
        self.assertEqual((nueva.vrf, nueva.estado, EquipoDescubierto.objects.get(mac=MAC_2).ip),
                         (self.d.vrf, 'revisar', nueva))
        self.assertIsNone(EquipoDescubierto.objects.get(mac=MAC_3).ip)
        self.assertFalse(DireccionIP.objects.filter(direccion__host_es='10.30.0.6').exists())

    def test_errores(self):
        importacion, filas = self.escaneo(fila(), fila(nombre='sin-nada'), fila('10.20.0.300', MAC_1),
                                          fila('10.20.0.64', 'no-es-una-mac'), fila('10.20.0.65', MAC_2),
                                          fila('10.20.0.66', '00-00-5E-00-53-02'), fila('10.20.0.67'),
                                          fila('10.20.0.67'))
        # la fila vacía no cuenta; la repetida (la misma MAC o, sin MAC, la misma IP) es un error
        self.assertEqual([f.estado for f in filas], ['error', 'error', 'error', 'nueva', 'error', 'nueva', 'error'])
        sin_nada, ip_mala, mac_mala, _, mac_repetida, _, ip_repetida = filas
        self.assertIn('Sin IP ni MAC: cada fila lleva al menos una de las dos.', sin_nada.errores)
        self.assertIn('IP: «10.20.0.300» no es una dirección IP', ip_mala.errores)
        self.assertIn('MAC: «no-es-una-mac» no es una MAC', ' '.join(mac_mala.errores))
        self.assertIn('Repetida en el fichero: la MAC «00:00:5E:00:53:02»', ' '.join(mac_repetida.errores))
        self.assertIn('Repetida en el fichero: la IP «10.20.0.67»', ' '.join(ip_repetida.errores))


class LoQueYaEsta(ConPlantilla):
    def test_lo_que_ya_esta_en_la_cola_se_pone_al_dia(self):
        """Como el descubrimiento al volver a verlo: la última vez visto, la fuente, la IP y lo detectado (lo vacío no
        borra nada). Sale «Ya está» con su fila, y se pone al día también en «Solo altas»."""
        antes = timezone.now() - timedelta(days=20)
        e = apunta(fuente='snmp_macs', mac=MAC_1, ip='10.20.0.200', visto_por=self.d.esxi, ahora=antes,
                   nombre='impresora-vieja', modelo_detectado='IMP-3000').equipo
        importacion, (f,) = self.escaneo(fila('10.20.0.68', MAC_1, 'impresora-planta2'))
        self.assertEqual((f.estado, f.existente, f.por), ('existe', e, 'la misma MAC'))
        self.assertIn('Ya está en la cola (pendiente): al importar se pone al día como visto ahora (la última vez '
                      'visto, la IP y lo detectado).', f.avisos)
        resultado = self.importa(importacion)
        self.assertEqual((resultado['creadas'], resultado['existentes'], resultado['errores']), (0, 1, 0))
        e.refresh_from_db()
        self.assertEqual((str(e.ip), e.ip.estado, e.fuente, e.visto_por, e.nombre, e.modelo_detectado, e.primera_vez),
                         ('10.20.0.68', 'revisar', 'resultado', None, 'impresora-planta2', 'IMP-3000', antes))
        self.assertGreater(e.ultima_vez, antes + timedelta(days=19))
        self.assertEqual(EquipoDescubierto.objects.count(), 1)

    def test_solo_lo_que_pide_su_fila_se_pone_al_dia(self):
        """En «Solo altas», lo ya existente no se cambia: el motor pone al día una fila «Ya está» (completa()) solo si
        su fila lo pide (datos['completa']: la de un equipo que ya está en la cola, como el puerto abierto de un
        escaneo y la MAC vista que se vuelve a ver); lo que completan las demás reglas (las asignaciones y los
        despliegues) no se llama en sus filas que ya están."""
        class OtraRegla:
            completa = mock.Mock()
        f = Revisada('Licencias', 2, estado='existe', existente=object())
        f.datos = {'objeto': object()}
        hoja = SimpleNamespace(titulo='Licencias', regla=OtraRegla(), filas=[f], existentes=1, hecha=False)
        resultado = {'hojas': [], 'creadas': 0, 'cambiadas': 0, 'errores': 0}
        proceso._crea([hoja], resultado)
        OtraRegla.completa.assert_not_called()
        self.assertEqual(resultado['errores'], 0)
        self.assertFalse(hasattr(ReglaResultadoEscaneo, 'pon_al_dia'))      # un solo mecanismo: completa()
        e = apunta(fuente='escaner', mac=MAC_1).equipo
        _, (f,) = self.escaneo(fila(mac=MAC_1))
        self.assertEqual((f.estado, f.existente, f.datos.get('completa')), ('existe', e, True))

    def test_uno_revisado_cuya_maquina_ya_no_lo_tiene_vuelve_a_pendiente(self):
        """También desde un resultado de escaneo."""
        e = apunta(fuente='escaner', mac=MAC_1).equipo
        mac = MAC.objects.create(direccion=MAC_1, maquina=self.d.pc)
        EquipoDescubierto.objects.filter(pk=e.pk).update(estado='asociado', maquina=self.d.pc,
                                                         revisado=timezone.now())
        importacion, (f,) = self.escaneo(fila(mac=MAC_1))
        self.assertEqual((f.estado, f.existente), ('existe', e))
        self.assertFalse(any('Vuelve a pendiente' in a for a in f.avisos))      # su máquina aún lo tiene
        mac.delete()
        importacion, (f,) = self.escaneo(fila(mac=MAC_1))
        self.assertIn('Vuelve a pendiente: «OFICINAPC042» ya no lo tiene.', f.avisos)
        self.importa(importacion)
        e.refresh_from_db()
        self.assertEqual((e.estado, e.maquina), ('pendiente', self.d.pc))

    def test_lo_que_da_de_alta_una_hoja_anterior_del_mismo_fichero(self):
        """Las máquinas y las IPs de las hojas de antes (se importan antes: reglas.orden()) ya estarán en el
        inventario: su MAC o su IP no entran en la cola, y una IP que registra la hoja «Direcciones IP» no se da de
        alta en Revisar. Todo el libro se importa de una vez (todo o nada)."""
        hojas = {
            'Sobremesa': [['Nombre *', 'MAC', 'IP'], ['PC-NUEVO-77', MAC_1, '10.20.0.77']],
            'Direcciones IP': [['Dirección *', 'Máquina'], ['10.20.0.78', 'srv-web'], ['10.20.0.79', '']],
            HOJA: [CABECERA, fila('10.20.0.77', MAC_1), fila('10.20.0.78'), fila('10.20.0.79', nombre='sin-maquina'),
                   fila('10.20.0.77')],
        }
        importacion, analisis = self.comprueba(hojas)
        filas = self.filas(analisis, HOJA)
        self.assertEqual([f.estado for f in filas], ['existe', 'existe', 'nueva', 'existe'], [f.avisos for f in filas])
        self.assertIn('La MAC 00:00:5E:00:53:01 es de «PC-NUEVO-77», que se da de alta en este mismo fichero: ya '
                      'estará en el inventario.', filas[0].avisos)
        self.assertIn('La IP 10.20.0.78 es de «srv-web», que se da de alta en este mismo fichero',
                      self.mensajes(filas[1]))
        self.assertFalse(any('Revisar' in a for a in filas[2].avisos), filas[2].avisos)
        self.assertIn('es de «PC-NUEVO-77»', self.mensajes(filas[3]))
        resultado = self.importa(importacion)
        self.assertEqual(resultado['errores'], 0, resultado)
        e = EquipoDescubierto.objects.get()
        self.assertEqual((e.nombre, e.ip.estado, e.ip.maquina), ('sin-maquina', 'asignada', None))


class Permisos(ConPlantilla):
    def test_dar_de_alta_la_ip_en_revisar_pide_su_permiso(self):
        """Lo que se crea aparte (la IP en Revisar) pide su propio permiso: sin él, una fila nueva es un error y una
        que ya está en la cola se pone al día sin la IP."""
        usuario = get_user_model().objects.create_user('escaneos', '', None, is_staff=True)
        usuario.user_permissions.set(Permission.objects.filter(
            content_type__app_label='descubrimiento', codename__in=['add_equipodescubierto',
                                                                    'change_equipodescubierto',
                                                                    'view_equipodescubierto']))
        ya = apunta(fuente='escaner', mac=MAC_2).equipo
        self.client.force_login(usuario)
        importacion, (nueva, existente, sin_ip) = self.escaneo(fila('10.20.0.80', MAC_1), fila('10.20.0.81', MAC_2),
                                                               fila(mac=MAC_3))
        self.assertEqual([f.estado for f in (nueva, existente, sin_ip)], ['error', 'existe', 'nueva'])
        self.assertIn('No tienes permiso para dar de alta la IP 10.20.0.80 en Revisar.', nueva.errores)
        self.assertIn('no tienes permiso para dar de alta IPs: se pone al día sin ella', self.mensajes(existente))
        self.importa(importacion)
        ya.refresh_from_db()
        self.assertEqual((ya.ip, ya.fuente), (None, 'resultado'))
        self.assertFalse(registradas('10.20.0.80', '10.20.0.81'))
        self.assertTrue(EquipoDescubierto.objects.filter(mac=MAC_3).exists())

    def test_uso_diario_importa_sin_es_staff(self):
        """Con permiso_alta: «Uso diario», sin la marca «Es staff», tiene el botón Importar de
        la lista y la plantilla, e importa un resultado de escaneo (nuevo y ya en la cola), aunque no puede añadir
        equipos descubiertos a mano. «Solo lectura», no."""
        lectura = self.usuario_con_grupo('Solo lectura')
        diario = self.usuario_con_grupo('Uso diario')
        self.assertFalse(diario.is_staff or diario.has_perm('descubrimiento.add_equipodescubierto'))
        self.assertTrue(puede_importar(diario, 'descubrimiento.EquipoDescubierto'))
        self.assertFalse(puede_importar(lectura, 'descubrimiento.EquipoDescubierto'))
        ya = apunta(fuente='escaner', mac=MAC_2).equipo
        self.client.force_login(diario)
        self.assertIsNotNone(self.abre(url_de(EquipoDescubierto, 'lista')).context['importar'])
        self.abre(reverse('importacion:plantilla', args=['resultado-de-escaneo']))
        importacion, (nueva, existente) = self.escaneo(fila('10.20.0.60', MAC_1), fila(mac=MAC_2, nombre='visto'))
        self.assertEqual([f.estado for f in (nueva, existente)], ['nueva', 'existe'], self.mensajes(nueva))
        self.assertTrue(existente.datos.get('completa'))
        self.importa(importacion)
        ya.refresh_from_db()
        self.assertEqual((ya.nombre, ya.fuente), ('visto', 'resultado'))
        self.assertEqual(str(EquipoDescubierto.objects.get(mac=MAC_1).ip), '10.20.0.60')
        self.client.force_login(lectura)
        self.abre(reverse('importacion:plantilla', args=['resultado-de-escaneo']), 403)

    def test_sin_permiso_para_cambiarlos_no_se_pone_al_dia(self):
        """Quien importa otras tablas (la página Importar acepta cualquier hoja) pero no puede cambiar los equipos
        descubiertos: lo nuevo es un error y lo que ya está en la cola no se pone al día (se avisa)."""
        usuario = get_user_model().objects.create_user('sin-descubrimiento', '', None)
        usuario.user_permissions.set(Permission.objects.filter(codename__in=['add_maquina', 'view_maquina',
                                                                             'view_equipodescubierto']))
        ya = apunta(fuente='escaner', mac=MAC_2).equipo
        antes = ya.ultima_vez
        self.client.force_login(usuario)
        importacion, (nueva, existente) = self.escaneo(fila(mac=MAC_1), fila(mac=MAC_2, nombre='otro-nombre'))
        self.assertEqual([f.estado for f in (nueva, existente)], ['error', 'existe'])
        self.assertIn('No tienes permiso para dar de alta equipos descubiertos.', nueva.errores)
        self.assertIn('Ya está en la cola, pero no tienes permiso para cambiar equipos descubiertos: no se pone al '
                      'día.', existente.avisos)
        self.assertNotIn('completa', existente.datos)


class Global(ConPlantilla):
    """En importa_global (el Excel de todo el inventario) cada fila entra tal cual estaba, con lo que pusieron el
    descubrimiento y la revisión (de dónde salió cada máquina), sin las reglas de apunta(). En la web, eso no se
    lee."""

    def importa_global(self, *filas):
        contenido = pruebas_importar.excel_con({HOJA: [COMPLETA, *filas]})
        with transaction.atomic(), tal_cual():
            analisis = proceso.Analisis(contenido, grande=True)
            analisis.sin_errores()
        return analisis

    def test_entra_como_estaba(self):
        MAC.objects.create(direccion=MAC_1, maquina=self.d.pc)     # asociado: su MAC ya es de su máquina
        self.importa_global(
            [*fila('10.20.0.200', MAC_1, 'impresora-planta2', sistema='Linux 6.1', fabricante='Acme',
                   modelo='IMP-4000', serie='SERIE-0042'),
             'La de la planta 2', 'SNMP: tabla de MACs', 'esxi01', '01/09/2026 08:00', '20/11/2026 18:45:10',
             'Asociado', '', 'OFICINAPC042', 'admin', '01/10/2026 09:30'],
            [*fila(mac=MAC_2), 'Ya miré', 'Escáner (ARP o ping)', '', '02/09/2026 08:00', '02/09/2026 08:00',
             'Ignorado', 'Es de una visita', '', 'cuenta-de-antes', '02/10/2026 10:00'],
            [*fila('10.20.1.10'), '', '', '', '', '', '', '', '', '', ''])
        e = EquipoDescubierto.objects.get(mac=MAC_1)
        aqui = timezone.get_current_timezone()
        self.assertEqual((e.ip, e.nombre, e.sistema_detectado, e.fabricante_detectado, e.modelo_detectado,
                          e.num_serie, e.comentarios, e.fuente, e.visto_por, e.estado, e.maquina, e.revisado_por),
                         (self.d.ip_revisar, 'impresora-planta2', 'Linux 6.1', 'Acme', 'IMP-4000', 'SERIE-0042',
                          'La de la planta 2', 'snmp_macs', self.d.esxi, 'asociado', self.d.pc, self.admin))
        self.assertEqual((e.primera_vez, e.ultima_vez, e.revisado),
                         (datetime(2026, 9, 1, 8, 0, tzinfo=aqui), datetime(2026, 11, 20, 18, 45, 10, tzinfo=aqui),
                          datetime(2026, 10, 1, 9, 30, tzinfo=aqui)))
        ignorado = EquipoDescubierto.objects.get(mac=MAC_2)
        self.assertEqual((ignorado.estado, ignorado.motivo, ignorado.fuente, ignorado.ip, ignorado.revisado_por),
                         ('ignorado', 'Es de una visita', 'escaner', None, None))
        # quien lo revisó no tiene cuenta en esta instalación (las cuentas no pasan): queda en sus comentarios
        self.assertEqual(ignorado.comentarios, 'Ya miré\n\nLo revisó «cuenta-de-antes», una cuenta que no hay en esta '
                                               'instalación (importación).')
        # vacío: pendiente, visto al importar
        solo_ip = EquipoDescubierto.objects.get(mac=None)
        self.assertEqual((solo_ip.ip, solo_ip.estado, solo_ip.fuente), (self.d.ip_candidata, 'pendiente', 'resultado'))
        self.assertLess(timezone.now() - solo_ip.ultima_vez, timedelta(minutes=5))

    def test_errores(self):
        """Lo que no está (su IP, su máquina) es un error, como una fecha mal escrita o el mismo equipo dos veces: con
        uno, no se guarda nada."""
        def errores(*filas):
            with self.assertRaises(proceso.NoImportada) as e:
                self.importa_global(*filas)
            return [motivo for _, _, motivo in e.exception.filas]
        vacias = [''] * 10
        self.assertEqual(errores([*fila('10.20.0.90', MAC_1), *vacias]),
                         ['IP: la IP 10.20.0.90 no está registrada (va en la hoja Direcciones IP)'])
        self.assertEqual(errores([*fila(mac=MAC_1), '', '', '', '', '', 'Asociado', '', 'NO-ESTA', '', '']),
                         ['Máquina: no hay ninguna máquina que se llame «NO-ESTA»'])
        self.assertEqual(errores([*fila(mac=MAC_1), '', '', '', 'ayer', '', '', '', '', '', '']),
                         ['Primera vez visto: «ayer» no es una fecha con su hora (dd/mm/aaaa hh:mm, o con su desfase: '
                          '2026-09-15T10:30:00+02:00)'])
        self.assertIn('Repetida en el fichero', errores([*fila(mac=MAC_3), *vacias],
                                                        [*fila('10.20.0.200', MAC_3), *vacias])[0])
        self.assertFalse(EquipoDescubierto.objects.exists())

    def test_en_la_web_no_se_lee(self):
        """En la web, la fuente, quién lo vio, cuándo y la revisión no se leen (lo ponen el descubrimiento y los botones
        de su ficha): entra pendiente, como lo ve el descubrimiento. Sus comentarios, sí."""
        importacion, (f,) = self.escaneo([*fila(mac=MAC_1), 'Junto a la puerta', 'SNMP: tabla ARP', 'esxi01',
                                          '01/09/2026 08:00', '', 'Ignorado', 'No es nuestro', 'OFICINAPC042', 'admin',
                                          '01/10/2026 09:30'], cabecera=COMPLETA)
        self.assertEqual(f.estado, 'nueva', self.mensajes(f))
        self.assertIn('La fuente, quién lo vio, cuándo y la revisión no se leen aquí: los ponen el descubrimiento y los '
                      'botones de su ficha.', f.avisos)
        self.importa(importacion)
        e = EquipoDescubierto.objects.get()
        self.assertEqual((e.estado, e.motivo, e.fuente, e.visto_por, e.maquina, e.revisado_por, e.revisado,
                          e.comentarios),
                         ('pendiente', '', 'resultado', None, None, None, None, 'Junto a la puerta'))
        # uno que ya está no cambia sus comentarios (lo ya existente no se cambia; solo se pone al día como visto)
        importacion, (f,) = self.escaneo([*fila(mac=MAC_1), 'Otro comentario'],
                                         cabecera=[*CABECERA, 'Comentarios'])
        self.importa(importacion)
        e.refresh_from_db()
        self.assertEqual(e.comentarios, 'Junto a la puerta')

    def test_va_en_el_excel_global(self):
        from django.core.management import call_command
        apunta(fuente='escaner', mac=MAC_1)
        with mock.patch('importacion.management.commands.exporta_global.Path.write_bytes') as escribe:
            salida = io.StringIO()
            call_command('exporta_global', 'todo.xlsx', stdout=salida)
        self.assertIn(f'\n{HOJA}: 1\n', salida.getvalue())
        hoja = load_workbook(io.BytesIO(escribe.call_args.args[0]))[HOJA]
        titulos = [str(c.value).removesuffix(' *') for c in hoja[1]]
        for titulo in COMPLETA:
            self.assertIn(titulo, titulos)


class SinUsaVRF(ConPlantilla):
    """Sin «Usa VRF»: la plantilla y la lista exportada no llevan la columna VRF, cada IP es la
    de la tabla global y una columna VRF es una que no es de la plantilla (bloquea la hoja). Con él, ConPlantilla."""

    def setUp(self):
        super().setUp()
        Ajustes.objects.update_or_create(pk=1, defaults={'usa_vrf': False})

    def test_sin_la_columna_vrf(self):
        self.assertNotIn('VRF', [c.titulo for c in por_clave('resultado-de-escaneo').en_fichero])
        sin_vrf = [c for c in CABECERA if c != 'VRF']
        importacion, (f, ya) = self.escaneo(['10.20.0.60', MAC_1, 'impresora-planta2', '', '', '', ''],
                                            ['10.20.0.171', '', '', '', '', '', ''], cabecera=sin_vrf)
        self.assertEqual(f.estado, 'nueva', self.mensajes(f))
        self.assertIn('es de «OFICINAPC042»', self.mensajes(ya))     # la de la tabla global, no la de «Gestión»
        self.importa(importacion)
        e = EquipoDescubierto.objects.get(mac=MAC_1)
        self.assertEqual((str(e.ip.direccion), e.ip.vrf, e.ip.estado), ('10.20.0.60/23', None, 'revisar'))
        hoja = load_workbook(io.BytesIO(self.abre(f'{EXPORTAR}?estado=&formato=xlsx').content)).active
        self.assertNotIn('VRF', [str(c.value).removesuffix(' *') for c in hoja[1]])
        # con la columna VRF, la hoja no se importa hasta marcarla «Ignorar»
        _, (f,) = self.escaneo(fila('10.20.0.61', MAC_2, vrf='Gestión'))
        self.assertEqual(f.estado, 'error')
        self.assertIn('«VRF»', self.mensajes(f))


class ConElMotor(ConPlantilla):
    """Lo del motor de importar con esta tabla: «Altas y cambios» (lo que ya está en la cola se pone al día y nunca
    «Cambia»), la columna ID (gana a la MAC y a la IP; de otra tabla, error) y la cabecera desconocida que bloquea la
    hoja. Y los perfiles de acceso (NO_SE_IMPORTA): sin plantilla ni botón Importar, pero se exportan."""
    sube_en_modo = tests_cambios.Cambios.sube

    def test_altas_y_cambios(self):
        e = apunta(fuente='escaner', mac=MAC_1, nombre='impresora-vieja').equipo
        antes = e.ultima_vez
        importacion, analisis = self.sube_en_modo({HOJA: [CABECERA, fila(mac=MAC_1, nombre='impresora-nueva'),
                                                          fila(mac=MAC_2)]})
        self.assertEqual(importacion.modo, 'cambios')
        ya, nueva = self.filas(analisis, HOJA)
        self.assertEqual((ya.estado, ya.existente, ya.cambios, ya.datos.get('completa')), ('existe', e, [], True))
        self.assertIn('Ya está en la cola (pendiente): al importar se pone al día como visto ahora (la última vez '
                      'visto, la IP y lo detectado).', ya.avisos)
        self.assertEqual(nueva.estado, 'nueva', self.mensajes(nueva))
        resultado = self.importa(importacion)
        self.assertEqual((resultado['creadas'], resultado['cambiadas'], resultado['errores']), (1, 0, 0))
        e.refresh_from_db()
        self.assertEqual(e.nombre, 'impresora-nueva')
        self.assertGreater(e.ultima_vez, antes)

    def test_la_columna_id(self):
        e = apunta(fuente='escaner', mac=MAC_1, nombre='impresora-planta2').equipo
        apunta(fuente='escaner', mac=MAC_2)         # el de la MAC de la tercera fila
        instalacion = Ajustes.actuales().id_instalacion
        cabecera = ['ID', *CABECERA]
        importacion, (exportada, por_id, gana_el_id, de_otra_tabla) = self.escaneo(
            [texto_id(e, instalacion), *fila(mac=MAC_1, nombre='impresora-planta2')],
            [texto_id(e, instalacion), *fila(mac=MAC_3)],
            [texto_id(e, instalacion), *fila(mac=MAC_2)],
            [texto_id(self.d.pc, instalacion), *fila(mac='00:00:5e:00:53:09')], cabecera=cabecera)
        # lo exportado de aquí que vuelve (con su ID): ya está, y no es un equipo que se ha vuelto a ver
        self.assertEqual((exportada.estado, exportada.existente, exportada.datos.get('completa')), ('existe', e, None))
        # solo por su ID (lo que dice la fila no está en la cola): ya está y no se pone al día
        self.assertEqual((por_id.estado, por_id.existente, por_id.por, por_id.datos.get('completa')),
                         ('existe', e, 'el mismo ID', None))
        # por su MAC sería otro: vale el ID, y no se pone al día ninguno (apunta() pondría al día el de la MAC)
        self.assertEqual((gana_el_id.estado, gana_el_id.existente, gana_el_id.datos.get('completa')),
                         ('existe', e, None))
        self.assertEqual(de_otra_tabla.estado, 'error')
        self.assertIn('es de otra tabla (maquina)', self.mensajes(de_otra_tabla))
        # sin la fila con error, se importa y no cambia nada
        antes = EquipoDescubierto.objects.values_list('pk', 'ultima_vez', 'fuente').order_by('pk')
        antes = list(antes)
        importacion, _ = self.escaneo([texto_id(e, instalacion), *fila(mac=MAC_1, nombre='impresora-planta2')],
                                      cabecera=cabecera)
        self.importa(importacion)
        self.assertEqual(list(EquipoDescubierto.objects.values_list('pk', 'ultima_vez', 'fuente').order_by('pk')),
                         antes)

    def test_una_cabecera_desconocida_bloquea_la_hoja(self):
        _, (f,) = self.escaneo([*fila('10.20.0.60', MAC_1), 'azul'], cabecera=[*CABECERA, 'Color'])
        self.assertEqual(f.estado, 'error')
        self.assertIn('La hoja tiene columnas que no son de la plantilla («Color»)', self.mensajes(f))

    def test_los_perfiles_de_acceso_no_se_importan(self):
        from importacion.permisos import importables
        from .models import PerfilAcceso
        self.assertTrue(PerfilAcceso.NO_SE_IMPORTA)
        self.assertNotIn('descubrimiento.PerfilAcceso', importables())
        self.assertFalse([p for p in todas() if p.modelo == 'descubrimiento.PerfilAcceso'])
        r = self.abre(url_de(PerfilAcceso, 'lista'))
        self.assertNotIn('importar', r.context)
        self.assertIn(self.d.perfil.nombre, self.abre(url_de(PerfilAcceso, 'exportar') + '?formato=csv')
                      .content.decode('utf-8-sig'))


class Exportar(ConPlantilla):
    def exportado(self, filtros=''):
        hoja = load_workbook(io.BytesIO(self.abre(f'{EXPORTAR}?{filtros}formato=xlsx').content)).active
        return hoja.title, [[c.value for c in f] for f in hoja.iter_rows()]

    def test_lo_exportado_ya_esta(self):
        """La lista se exporta con las columnas de su plantilla (la VRF, la de su IP) y, al volver a importarla, cada
        fila ya está en la cola."""
        apunta(fuente='escaner', mac=MAC_1, ip='10.20.0.200', nombre='impresora-planta2', fabricante_detectado='Acme')
        apunta(fuente='snmp_arp', mac=MAC_2, ip=self.d.ip_vrf)
        apunta(fuente='escaner', ip='10.20.1.10')
        titulo, filas = self.exportado('estado=&')
        self.assertEqual(titulo, HOJA)
        por_ip = dict(zip(self.columna(filas, 'IP'), zip(self.columna(filas, 'VRF'), self.columna(filas, 'MAC'),
                                                         self.columna(filas, 'Nombre'))))
        self.assertEqual(por_ip, {'10.20.0.200': (None, '00:00:5e:00:53:01', 'impresora-planta2'),
                                  '10.20.0.171': ('Gestión', '00:00:5e:00:53:02', None),
                                  '10.20.1.10': (None, None, None)})
        _, revisadas = self.escaneo(*filas[1:], cabecera=filas[0])
        self.assertEqual([(f.estado, f.existente is not None) for f in revisadas], [('existe', True)] * 3)

    def test_lo_que_solo_sale_al_exportar(self):
        """SOLO_EXPORTACION (lo lee el motor de importar): lo que se calcula, con una consulta por tabla para
        todas las filas (para_exportar), no unas cuantas por fila. Lo que ponen el descubrimiento y la revisión va en
        las columnas de la plantilla (lo carga importa_global)."""
        titulos = [t for t, _ in EquipoDescubierto.SOLO_EXPORTACION]
        de_la_plantilla = {c.titulo for c in por_clave('resultado-de-escaneo').columnas}
        self.assertEqual(len(set(titulos)), len(titulos))
        self.assertFalse(set(titulos) & de_la_plantilla)        # la importación no las toma por las suyas
        self.assertEqual(titulos, ['Fabricante (calculado)', 'Sistema operativo (calculado)', 'Segmento'])
        nimbo = Fabricante.objects.create(nombre='Nimbo Redes')
        Fabricante.objects.create(nombre='Acmenet')
        apunta(fuente='snmp_macs', mac=MAC_1, ip='10.20.0.200', visto_por=self.d.esxi, sistema_detectado='Linux 6.1',
               fabricante_detectado='NIMBO REDES, S.L.')
        e = apunta(fuente='escaner', mac=MAC_2).equipo
        EquipoDescubierto.objects.filter(pk=e.pk).update(estado='asociado', maquina=self.d.pc, revisado_por=self.admin,
                                                         revisado=timezone.now())

        def lee(objetos):
            """Como la exportación del motor de importar: el valor de cada atributo (o lo que devuelve, si es un
            método)."""
            salida = {}
            for o in EquipoDescubierto.para_exportar(objetos):
                valores = [getattr(o, atributo) for _, atributo in EquipoDescubierto.SOLO_EXPORTACION]
                salida[o.mac] = dict(zip(titulos, [v() if callable(v) else v for v in valores]))
            return salida

        with mock.patch('nucleo.fabricantes.tabla', return_value=({'00005E': 'Acmenet Systems, Inc.'}, [6])):
            filas = lee(EquipoDescubierto.objects.all())
        impresora, asociado = filas[MAC_1], filas[MAC_2]
        self.assertEqual((impresora['Fabricante (calculado)'], impresora['Sistema operativo (calculado)'],
                          impresora['Segmento']), (str(nimbo), 'Sin clasificar', '10.20.0.0/23'))
        self.assertEqual((asociado['Fabricante (calculado)'], asociado['Segmento']), ('Acmenet', ''))
        # lo que pusieron el descubrimiento y la revisión, en las columnas de la plantilla (como lo lee importa_global)
        _, exportadas = self.exportado('estado=&')
        por_mac = {mac: dict(zip(exportadas[0], f)) for mac, f in zip(self.columna(exportadas, 'MAC'), exportadas[1:])}
        self.assertEqual({k: por_mac[MAC_1][k] for k in ('Fuente', 'Visto por', 'Estado')},
                         {'Fuente': 'SNMP: tabla de MACs', 'Visto por': 'esxi01', 'Estado': 'Pendiente'})
        self.assertEqual({k: por_mac[MAC_2][k] for k in ('Fuente', 'Estado', 'Máquina', 'Revisado por')},
                         {'Fuente': 'Escáner (ARP o ping)', 'Estado': 'Asociado', 'Máquina': 'OFICINAPC042',
                          'Revisado por': 'admin'})
        self.assertRegex(por_mac[MAC_2]['Revisado el'], r'^\d\d/\d\d/\d{4} \d\d:\d\d$')
        # sin el catálogo, lo que dice la lista de la MAC
        with mock.patch('nucleo.fabricantes.tabla', return_value=({'00005E': 'Fabricante Desconocido Ltd'}, [6])):
            self.assertEqual(lee(EquipoDescubierto.objects.filter(pk=e.pk))[MAC_2]['Fabricante (calculado)'],
                             'Fabricante Desconocido Ltd (por la MAC)')

        def consultas():
            with CaptureQueriesContext(connection) as capturadas:
                lee(EquipoDescubierto.objects.all())
            return len(capturadas)
        pocas = consultas()
        for n in range(4):
            apunta(fuente='escaner', mac=f'00:00:5e:00:53:1{n}', ip=f'10.20.0.10{n}', fabricante_detectado='Acme')
        self.assertEqual(consultas(), pocas)


class ExportarSinUnaConsultaPorFila(ConsultasFijas):
    def test_exportar(self):
        def crea(desde, cuantas):
            for i in range(desde, desde + cuantas):
                vrf = self.d.vrf if i % 2 else None
                ip = DireccionIP.objects.create(direccion=inet(f'10.20.0.{30 + i}/23'), vrf=vrf, estado='revisar')
                apunta(fuente='snmp_macs', mac=f'00:00:5e:00:53:{i + 48:02x}', ip=ip, visto_por=self.d.esxi,
                       nombre=f'equipo-{i}')
        self.no_crecen([f'{EXPORTAR}?estado=&formato=csv', f'{EXPORTAR}?formato=xlsx'], crea)
