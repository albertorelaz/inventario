"""
Adónde manda la lectura las credenciales de un perfil de acceso: el perfil de una máquina o de un clúster solo lo pone,
lo cambia o lo quita quien puede cambiar los perfiles (en el formulario, a los demás les sale sin poder tocarlo; en la
importación, es un error de la fila), y el destino de una máquina (su IP principal o, si no tiene, su nombre) que cambia
otro no recibe nada, ni de la lectura periódica ni de «Probar», hasta que él lo confirma en Lecturas SNMP
(Maquina.destino_confirmado, probar.comprueba_destino).

El de un clúster (la API de vCenter o de Proxmox VE) no se confirma: su destino es el servidor, el puerto y la huella de
su propio perfil, que solo cambia la administración (y con otro servidor, el secreto se vuelve a escribir); nada del
clúster ni de sus máquinas, que sí cambian otros, dice adónde se lee. Todo inventado.
"""
from unittest import mock

from django.contrib.auth.models import Permission
from django.test import override_settings
from django.urls import reverse

from escaner.hipervisores import ronda as ronda_api
from escaner.snmp import ronda
from importacion.tests_cambios import Cambios
from maquinas.models import Cluster, Maquina
from nucleo.ficha import url_de
from nucleo.pruebas import inet
from red.models import DireccionIP

from . import probar
from .models import PerfilAcceso

CLAVE = 'clave-del-servidor-para-las-pruebas-1'
COMUNIDAD = 'comunidad-de-prueba-1'
CUENTA_VC = 'lectura@vsphere.example.org'
CONTRASENA_VC = 'contrasena-de-pruebas-vc-1'
HUELLA_VC = ':'.join(['CD'] * 32)


def enviado(formulario):
    """Lo que manda un formulario tal como sale: cada campo con lo que enseña."""
    datos = {}
    for nombre in formulario.fields:
        valor = formulario[nombre].value()
        if valor is None or valor is False:
            continue
        if valor is True:
            datos[nombre] = 'on'
        elif isinstance(valor, (list, tuple)):
            datos[nombre] = [str(v) for v in valor]
        else:
            datos[nombre] = str(valor)
    return datos


@override_settings(INVENTARIO_CLAVE_CIFRADO=CLAVE)
class ConUnSwitch(Cambios):
    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        with override_settings(INVENTARIO_CLAVE_CIFRADO=CLAVE):
            cls.perfil = PerfilAcceso(nombre='Routers', tipo='snmp_v2c', espera=2, reintentos=1)
            cls.perfil.pon('comunidad', COMUNIDAD)
            cls.perfil.save()
            # el de un clúster: el de vCenter (el clúster de los datos de prueba es de VMware), con su servidor
            cls.perfil_vc = PerfilAcceso(nombre='vCenter CPD', tipo='vcenter', servidor='vcenter.example.org',
                                         puerto=443, huella_tls=HUELLA_VC, espera=10, reintentos=1, usuario=CUENTA_VC)
            cls.perfil_vc.pon('contrasena', CONTRASENA_VC)
            cls.perfil_vc.save()
        # un switch con perfil en su IP principal, confirmada (como si lo hubiera dejado así la administración)
        cls.sw = Maquina.objects.create(nombre='sw-planta3', perfil_de_acceso=cls.perfil)
        cls.ip_sw = DireccionIP.objects.create(direccion=inet('10.20.0.50/23'), maquina=cls.sw)
        cls.sw.ip_principal = cls.ip_sw
        cls.sw.save()
        probar.confirma_destino(cls.sw)
        # otra IP del mismo switch (o de un PC de quien edita las máquinas)
        cls.otra_ip = DireccionIP.objects.create(direccion=inet('10.20.0.60/23'), maquina=cls.sw)

    def setUp(self):
        super().setUp()
        # «Uso diario», y que además da de alta y cambia los clústeres (un grupo hecho a mano)
        self.diario = self.usuario_con_grupo('Uso diario')
        self.diario.user_permissions.add(*Permission.objects.filter(codename__in=('add_cluster', 'change_cluster')))

    def edita(self, objeto, usuario=None, **cambios):
        """Guarda el formulario de editar `objeto` (una máquina o un clúster) como sale, con esos cambios."""
        if usuario is not None:
            self.client.force_login(usuario)
        url = url_de(type(objeto), 'editar', objeto.pk)
        datos = {**enviado(self.abre(url).context['form']), **cambios}
        r = self.client.post(url, datos)
        self.assertEqual(r.status_code, 302, r.context['form'].errors if r.context else r)
        objeto.refresh_from_db()
        return r

    def lectura(self):
        return ronda.prepara(Maquina.objects.select_related('perfil_de_acceso', 'ip_principal').get(pk=self.sw.pk))


class ElPerfilSoloLoPoneLaAdministracion(ConUnSwitch):
    def test_en_el_formulario_de_la_maquina_y_del_cluster(self):
        self.client.force_login(self.diario)
        form = self.abre(reverse('maquinas:maquina_nuevo')).context['form']
        self.assertTrue(form.fields['perfil_de_acceso'].disabled)
        self.assertIn('Solo lo pone o lo cambia quien puede cambiar los perfiles de acceso',
                      form.fields['perfil_de_acceso'].help_text)
        # lo que manda no cuenta: ni quitarlo, ni ponerlo en una nueva (por su nombre, en «su» equipo), ni en un clúster
        self.edita(self.sw, perfil_de_acceso='')
        self.assertEqual(self.sw.perfil_de_acceso, self.perfil)
        r = self.client.post(reverse('maquinas:maquina_nuevo'), {'nombre': 'pc-de-diario.example.org', 'tipo': 'fisica',
                                                                'estado': 'activa', 'perfil_de_acceso': self.perfil.pk})
        self.assertEqual(r.status_code, 302)
        self.assertIsNone(Maquina.objects.get(nombre='pc-de-diario.example.org').perfil_de_acceso)
        self.assertTrue(self.abre(url_de(Cluster, 'editar', self.d.cluster.pk)).context['form']
                        .fields['perfil_de_acceso'].disabled)
        self.edita(self.d.cluster, perfil_de_acceso=self.perfil_vc.pk)
        self.assertIsNone(self.d.cluster.perfil_de_acceso)
        # la administración, sí (en un clúster, uno de la API de su hipervisor)
        self.edita(self.d.cluster, self.admin, perfil_de_acceso=self.perfil_vc.pk)
        self.assertEqual(self.d.cluster.perfil_de_acceso, self.perfil_vc)
        # y quitarlo, tampoco quien no puede cambiar los perfiles
        self.edita(self.d.cluster, self.diario, perfil_de_acceso='')
        self.assertEqual(self.d.cluster.perfil_de_acceso, self.perfil_vc)
        self.edita(self.d.pc, self.admin, perfil_de_acceso=self.perfil.pk)
        self.assertEqual(self.d.pc.perfil_de_acceso, self.perfil)

    def test_lo_que_trae_la_url_al_anadir(self):
        """«Añadir» desde la lista filtrada por un perfil lleva ?perfil_de_acceso= (Nuevo.get_initial): a quien no puede
        cambiar los perfiles no le sirve para ponerlo (el campo, sin poder tocarlo, sale vacío y se guarda vacío)."""
        self.client.force_login(self.diario)
        lista = self.abre(f'{url_de(Maquina, "lista")}?perfil_de_acceso={self.perfil.pk}')
        url = f'{reverse("maquinas:maquina_nuevo")}?perfil_de_acceso={self.perfil.pk}'
        self.assertContains(lista, url.replace('&', '&amp;'))
        form = self.abre(url).context['form']
        self.assertTrue(form.fields['perfil_de_acceso'].disabled)
        self.assertIsNone(form['perfil_de_acceso'].value())
        r = self.client.post(url, {'nombre': 'atacante.example.org', 'tipo': 'fisica', 'estado': 'activa'})
        self.assertEqual(r.status_code, 302)
        m = Maquina.objects.get(nombre='atacante.example.org')
        self.assertEqual((m.perfil_de_acceso, m.destino_confirmado), (None, ''))
        url_cluster = f'{url_de(Cluster, "nuevo")}?perfil_de_acceso={self.perfil.pk}'
        r = self.client.post(url_cluster, {'nombre': 'Nube de diario', 'plataforma': 'azure', 'estado': 'activo'})
        self.assertEqual(r.status_code, 302)
        self.assertIsNone(Cluster.objects.get(nombre='Nube de diario').perfil_de_acceso)
        # a la administración sí le sale puesto
        self.client.force_login(self.admin)
        self.assertEqual(self.abre(url).context['form']['perfil_de_acceso'].value(), str(self.perfil.pk))
        self.assertEqual(self.abre(url_cluster).context['form']['perfil_de_acceso'].value(), str(self.perfil.pk))

    def test_al_dar_de_alta_un_equipo_descubierto(self):
        """«Dar de alta» un equipo descubierto es el formulario de la máquina: el perfil, igual. A la administración,
        su destino queda confirmado en la IP principal que recibe al darla de alta."""
        from .apuntar import apunta
        from .models import EquipoDescubierto
        equipo = apunta(fuente='escaner', mac='00:00:5e:00:53:21', ip='10.20.0.200', nombre='impresora-planta2').equipo
        url = url_de(EquipoDescubierto, 'alta', equipo.pk)
        self.client.force_login(self.diario)
        form = self.abre(url).context['form']
        self.assertTrue(form.fields['perfil_de_acceso'].disabled)
        r = self.client.post(url, {**enviado(form), 'nombre': '10.20.0.200', 'perfil_de_acceso': self.perfil.pk})
        self.assertEqual(r.status_code, 302, r.context['form'].errors if r.context else r)
        m = Maquina.objects.select_related('ip_principal').get(nombre='10.20.0.200')
        self.assertEqual((str(m.ip_principal), m.perfil_de_acceso, m.destino_confirmado), ('10.20.0.200', None, ''))
        # la administración
        m.delete()
        equipo = apunta(fuente='escaner', mac='00:00:5e:00:53:22', ip='10.20.0.200', nombre='impresora-planta2').equipo
        url = url_de(EquipoDescubierto, 'alta', equipo.pk)
        self.client.force_login(self.admin)
        form = self.abre(url).context['form']
        self.assertFalse(form.fields['perfil_de_acceso'].disabled)
        r = self.client.post(url, {**enviado(form), 'perfil_de_acceso': self.perfil.pk})
        self.assertEqual(r.status_code, 302, r.context['form'].errors if r.context else r)
        m = Maquina.objects.select_related('ip_principal').get(nombre='impresora-planta2')
        self.assertEqual((str(m.ip_principal), m.perfil_de_acceso, m.destino_confirmado),
                         ('10.20.0.200', self.perfil, '10.20.0.200'))
        self.assertIsNone(probar.destino_por_confirmar(m))

    def test_en_la_importacion(self):
        self.client.force_login(self.diario)
        _, analisis = self.sube({'Máquinas': [['Nombre *', 'Perfil de acceso'],
                                              ['pc-de-diario.example.org', self.perfil.nombre],
                                              [self.d.pc.nombre, self.perfil.nombre],
                                              [self.sw.nombre, self.perfil.nombre]]})
        nueva, cambia, igual = self.filas(analisis)
        no_puede = ('No tienes permiso para poner o cambiar el perfil de acceso («Perfil de acceso»: solo quien puede '
                    'cambiar los perfiles de acceso).')
        self.assertEqual((nueva.estado, cambia.estado, igual.estado), ('error', 'error', 'existe'))
        self.assertIn(no_puede, nueva.errores)
        self.assertIn(no_puede, cambia.errores)
        _, analisis = self.sube({'Máquinas': [['Nombre *', 'Perfil de acceso'], [self.sw.nombre, '(borrar)']]})
        self.assertIn(no_puede, self.filas(analisis)[0].errores)
        _, analisis = self.sube({'Clústeres': [['Nombre *', 'Plataforma *', 'Perfil de acceso'],
                                               ['Nube nueva', 'VMware', self.perfil_vc.nombre],
                                               [self.d.cluster.nombre, 'VMware', self.perfil_vc.nombre]]})
        for fila in self.filas(analisis):
            self.assertEqual(fila.estado, 'error')
            self.assertIn(no_puede, fila.errores)
        # ni quitárselo a uno que lo tiene
        Cluster.objects.filter(pk=self.d.cluster.pk).update(perfil_de_acceso=self.perfil_vc)
        _, analisis = self.sube({'Clústeres': [['Nombre *', 'Plataforma *', 'Perfil de acceso'],
                                               [self.d.cluster.nombre, 'VMware', '(borrar)']]})
        self.assertIn(no_puede, self.filas(analisis)[0].errores)
        # la administración: el de la máquina nueva, con la IP principal de su fila, queda confirmado
        self.client.force_login(self.admin)
        importacion, analisis = self.sube({'Máquinas': [['Nombre *', 'IP principal', 'Perfil de acceso'],
                                                        ['sw-nuevo', '10.20.0.70', self.perfil.nombre]]},
                                          cambios=False)
        self.assertEqual(self.filas(analisis)[0].estado, 'nueva')
        self.importa(importacion)
        nuevo = Maquina.objects.get(nombre='sw-nuevo')
        self.assertEqual((nuevo.perfil_de_acceso, nuevo.destino_confirmado), (self.perfil, '10.20.0.70'))
        self.assertIsNone(probar.destino_por_confirmar(nuevo))


class ElDestinoQueCambiaOtro(ConUnSwitch):
    def test_al_poner_o_quitar_el_perfil(self):
        m = Maquina.objects.create(nombre='sw-planta4.example.org', perfil_de_acceso=self.perfil)
        self.assertEqual(m.destino_confirmado, 'sw-planta4.example.org')
        m.perfil_de_acceso = None
        m.save()
        self.assertEqual(Maquina.objects.get(pk=m.pk).destino_confirmado, '')
        self.assertEqual(self.lectura().error, '')

    def test_su_ip_principal_no_recibe_nada_hasta_que_se_confirma(self):
        # quien edita las máquinas le pone otra IP principal (una suya, en el caso malo)
        self.edita(self.sw, self.diario, ip_principal=self.otra_ip.pk)
        equipo = self.lectura()
        self.assertEqual(equipo.error, 'Ha cambiado adónde se lee: ahora sería 10.20.0.60 (antes, 10.20.0.50), y no lo '
                                       'ha confirmado nadie que pueda cambiar los perfiles de acceso. No se le ha '
                                       'mandado nada.')
        self.assertEqual((equipo.configuracion, equipo.corregir, equipo.credenciales),
                         (True, ronda.CONFIRMAR_DESTINO, None))
        # tampoco «Probar» (la administración)
        self.client.force_login(self.admin)
        with mock.patch('descubrimiento.probar.lee_ya') as lee_ya:
            r = self.client.post(url_de(PerfilAcceso, 'probar', self.perfil.pk), {'maquina': self.sw.pk})
        lee_ya.assert_not_called()
        self.assertIn('Sw-planta3: ha cambiado adónde se lee', ' '.join(r.context['form'].errors['maquina']))
        # Lecturas SNMP lo dice; quien no puede cambiar los perfiles lo ve, pero no lo confirma
        url = reverse('escaner:lecturas_snmp')
        confirmar = reverse('escaner:confirmar_destino', args=[self.sw.pk])
        r = self.abre(url)
        self.assertContains(r, 'Destinos por confirmar (1)')
        self.assertContains(r, f'action="{confirmar}"')
        self.client.force_login(self.diario)
        r = self.abre(url)
        self.assertContains(r, 'Destinos por confirmar (1)')
        self.assertNotContains(r, f'action="{confirmar}"')
        self.assertEqual(self.client.post(confirmar, {'destino': '10.20.0.60'}).status_code, 403)
        self.assertIsNotNone(probar.destino_por_confirmar(self.sw))
        # la administración, solo el que vio: si ha vuelto a cambiar, no confirma nada
        self.client.force_login(self.admin)
        r = self.client.post(confirmar, {'destino': '10.20.0.50'}, follow=True)
        self.assertContains(r, 'ha vuelto a cambiar: ahora es 10.20.0.60')
        self.assertIsNotNone(probar.destino_por_confirmar(Maquina.objects.get(pk=self.sw.pk)))
        with self.assertLogs('nucleo.auditoria', 'INFO') as registro:
            r = self.client.post(confirmar, {'destino': '10.20.0.60'}, follow=True)
        self.assertContains(r, 'Confirmado: «sw-planta3» se lee en 10.20.0.60.')
        self.assertIn("destino='10.20.0.60'", registro.output[0])
        self.assertNotContains(r, 'Destinos por confirmar')
        with override_settings(INVENTARIO_CLAVE_CIFRADO=CLAVE):
            equipo = self.lectura()
        self.assertEqual((equipo.error, equipo.donde, equipo.credenciales.comunidad), ('', '10.20.0.60', COMUNIDAD))

    def test_por_su_nombre(self):
        # sin IP principal se lee por su nombre: quitársela y cambiárselo tampoco lleva las credenciales a otro sitio
        self.edita(self.sw, self.diario, ip_principal='', nombre='atacante.example.org')
        self.assertIn('ahora sería atacante.example.org (antes, 10.20.0.50)', self.lectura().error)
        # ni cambiar la dirección de su IP principal (en la ficha de la IP)
        self.sw.ip_principal = self.ip_sw
        self.sw.nombre = 'sw-planta3'
        self.sw.save()
        self.assertEqual(self.lectura().error, '')
        DireccionIP.objects.filter(pk=self.ip_sw.pk).update(direccion=inet('10.20.0.80/23'))
        self.assertIn('ahora sería 10.20.0.80', self.lectura().error)

    def test_cambiarle_el_perfil_no_confirma_el_que_cambio_otro(self):
        """Uno que cambió otro sigue por confirmar aunque la administración le cambie el perfil (en su formulario o con
        una importación): se confirma aparte, mirándolo. Si estaba confirmado, con el perfil nuevo sigue estándolo."""
        with override_settings(INVENTARIO_CLAVE_CIFRADO=CLAVE):
            otro = PerfilAcceso(nombre='Routers v2', tipo='snmp_v2c', espera=2, reintentos=1)
            otro.pon('comunidad', COMUNIDAD)
            otro.save()
        self.edita(self.sw, self.diario, ip_principal=self.otra_ip.pk)
        self.edita(self.sw, self.admin, perfil_de_acceso=otro.pk)
        self.assertEqual((self.sw.perfil_de_acceso, self.sw.destino_confirmado), (otro, '10.20.0.50'))
        self.assertEqual(probar.destino_por_confirmar(self.sw), '10.20.0.60')
        self.assertIn('ahora sería 10.20.0.60 (antes, 10.20.0.50)', self.lectura().error)
        importacion, analisis = self.sube({'Máquinas': [['Nombre *', 'Perfil de acceso'],
                                                        [self.sw.nombre, self.perfil.nombre]]})
        self.assertEqual(self.filas(analisis)[0].estado, 'cambia')
        self.importa(importacion)
        self.sw.refresh_from_db()
        self.assertEqual((self.sw.perfil_de_acceso, self.sw.destino_confirmado), (self.perfil, '10.20.0.50'))
        self.assertIn('ahora sería 10.20.0.60 (antes, 10.20.0.50)', self.lectura().error)
        # confirmado, el perfil nuevo lo deja como está
        probar.confirma_destino(self.sw)
        self.edita(self.sw, self.admin, perfil_de_acceso=otro.pk)
        self.assertEqual((self.sw.perfil_de_acceso, self.sw.destino_confirmado), (otro, '10.20.0.60'))
        self.assertEqual(self.lectura().error, '')

    def test_lo_que_cambia_la_administracion_en_su_formulario(self):
        self.edita(self.sw, self.admin, ip_principal=self.otra_ip.pk)
        self.assertEqual((self.sw.destino_confirmado, self.lectura().error), ('10.20.0.60', ''))
        # pero no lo que cambió otro antes: guardar otra cosa no lo confirma (se confirma mirándolo, en Lecturas SNMP)
        self.edita(self.sw, self.diario, ip_principal=self.ip_sw.pk)
        self.edita(self.sw, self.admin, comentarios='Revisado.')
        self.assertEqual(probar.destino_por_confirmar(self.sw), '10.20.0.50')


class ElDeUnClusterVaAlServidorDeSuPerfil(ConUnSwitch):
    """Un clúster se lee en el servidor de su perfil de vCenter o de Proxmox VE (el que lo pone es la administración,
    y solo ella cambia el perfil): lo que cambian los demás en el clúster o en sus máquinas no lleva el secreto a otro
    sitio, y no hay nada que confirmar."""

    def setUp(self):
        super().setUp()
        Cluster.objects.filter(pk=self.d.cluster.pk).update(perfil_de_acceso=self.perfil_vc)
        # uno de sus hosts, con su IP principal
        self.host = self.d.esxi
        ip = DireccionIP.objects.create(direccion=inet('10.20.0.90/23'), maquina=self.host)
        Maquina.objects.filter(pk=self.host.pk).update(ip_principal=ip, cluster=self.d.cluster)

    def acceso(self):
        with override_settings(INVENTARIO_CLAVE_CIFRADO=CLAVE):
            leido = ronda_api.prepara(Cluster.objects.select_related('perfil_de_acceso').get(pk=self.d.cluster.pk))
        self.assertEqual(leido.error, '')
        a = leido.acceso
        return a.servidor, a.puerto, a.huella, a.usuario, a.secreto

    def test_lo_que_cambian_otros_en_el_cluster_o_sus_maquinas_no_lo_lleva_a_otro_sitio(self):
        de_su_perfil = ('vcenter.example.org', 443, HUELLA_VC, CUENTA_VC, CONTRASENA_VC)
        self.assertEqual(self.acceso(), de_su_perfil)
        # quien edita los clústeres y las máquinas: su nombre y sus comentarios, otra IP y otro nombre a su host
        self.edita(self.d.cluster, self.diario, nombre='VMware CPD', comentarios='Cambiado por Uso diario.')
        self.edita(self.host, self.diario, ip_principal='', nombre='atacante.example.org')
        DireccionIP.objects.filter(maquina=self.host).update(direccion=inet('10.20.0.91/23'))
        self.assertEqual(self.acceso(), de_su_perfil)
        # y la ronda manda lo suyo solo ahí
        llamadas = []

        def lector(acceso, cluster, unico=True, pedidos=None):
            llamadas.append((acceso.servidor, acceso.puerto, acceso.huella))
            raise ronda_api.ErrorHipervisor('no responde')
        with override_settings(INVENTARIO_CLAVE_CIFRADO=CLAVE):
            ronda_api.Ronda(lector=lector).ejecuta(clusteres=[Cluster.objects.select_related('perfil_de_acceso')
                                                              .get(pk=self.d.cluster.pk)])
        self.assertEqual(llamadas, [('vcenter.example.org', 443, HUELLA_VC)])
        # nada por confirmar: ni el clúster ni su host salen en «Destinos por confirmar»
        self.client.force_login(self.admin)
        self.assertNotContains(self.abre(reverse('escaner:lecturas_snmp')), 'Destinos por confirmar')

    def test_su_perfil_y_su_prueba_solo_la_administracion(self):
        self.client.force_login(self.diario)
        # ni editar el perfil (su servidor) ni probarlo, que le manda el secreto
        self.assertEqual(self.client.get(url_de(PerfilAcceso, 'editar', self.perfil_vc.pk)).status_code, 403)
        probar_url = url_de(PerfilAcceso, 'probar', self.perfil_vc.pk)
        lector = mock.Mock(side_effect=ronda_api.ErrorHipervisor('no responde'))
        with mock.patch.dict(ronda_api.LECTORES, {'vcenter': lector}):
            self.assertEqual(self.client.post(probar_url).status_code, 403)
            lector.assert_not_called()
            # la administración: en el servidor de su perfil
            self.client.force_login(self.admin)
            with override_settings(INVENTARIO_CLAVE_CIFRADO=CLAVE):
                self.client.post(probar_url)
        (acceso,), _ = lector.call_args
        self.assertEqual((acceso.servidor, acceso.puerto, acceso.huella), ('vcenter.example.org', 443, HUELLA_VC))
        # «Obtener la clave de API» es de los cortafuegos: con este perfil no se manda nada a nadie
        with mock.patch('escaner.api_panos.pide_clave') as pide_clave:
            r = self.client.post(url_de(PerfilAcceso, 'clave_api', self.perfil_vc.pk),
                                 {'maquina': self.host.pk, 'usuario': 'admin', 'contrasena': 'x'}, follow=True)
        pide_clave.assert_not_called()
        self.assertContains(r, 'no es un perfil de la API de un cortafuegos')

    def test_una_maquina_no_lo_lleva(self):
        """Un perfil de hipervisor en una máquina la leería en su IP principal o su nombre (que cambian otros): no se
        puede poner, ni la administración, ni en el formulario ni en la importación."""
        from django.core.exceptions import ValidationError
        self.client.force_login(self.admin)
        form = self.abre(url_de(Maquina, 'editar', self.host.pk)).context['form']
        self.assertNotIn(self.perfil_vc, form.fields['perfil_de_acceso'].queryset)
        maquina = Maquina.objects.get(pk=self.host.pk)
        maquina.perfil_de_acceso = self.perfil_vc
        with self.assertRaises(ValidationError):
            maquina.full_clean()
        _, analisis = self.sube({'Máquinas': [['Nombre *', 'Perfil de acceso'], ['pc-nuevo', self.perfil_vc.nombre],
                                              [self.host.nombre, self.perfil_vc.nombre]]})
        nueva, ya_esta = self.filas(analisis)
        self.assertEqual(nueva.estado, 'error')
        self.assertIn('va en el clúster, no en una máquina', ' '.join(nueva.errores))
        # en la que ya está, la celda no cuenta: no cambia nada
        self.assertEqual((ya_esta.estado, ya_esta.cambios), ('existe', []))
