"""
Pruebas de los puertos abiertos:
- el formulario: la IP, el puerto y el protocolo se ven pero no se cambian, ni por POST; el estado solo pasa de
  Nuevo a Confirmado; servicio, descripción, aplicación y comentarios, sí;
- no hay alta a mano: ni su página ni «Añadir»;
- la máquina se calcula (la de su IP): su filtro, su columna ordenable y la pestaña de la ficha de la máquina; el
  filtro por aplicación (la tarjeta «Relacionado» de una aplicación);
- importar: sin la columna Estado es un resultado de escaneo (lo que ya está se ve otra vez; lo nuevo entra Nuevo
  con su aviso P); con ella, una exportación (lo que ya está no se toca; uno nuevo Cerrado es un error); la IP se busca
  entre todas (más de 5.000) en su VRF, o es la que da de alta otra hoja del mismo Excel (Direcciones IP o una de
  máquinas); exportar y volver a importar es todo «Ya está»;
- el escaneo propio solo rellena un servicio vacío.
Las columnas se buscan por su título y solo se suben las que hacen falta.
"""
import io
from datetime import timedelta
from ipaddress import ip_address, ip_interface
from unittest import mock

from django.db import connection
from django.test.utils import CaptureQueriesContext
from django.urls import reverse
from django.utils import timezone
from openpyxl import load_workbook

from escaner import identificacion, sondas, webs
from escaner.models import Aviso
from importacion import excel
from importacion.plantillas import por_clave
from importacion.reglas import REGLAS, ReglaPuertoAbierto, orden
from nucleo.ficha import url_de
from nucleo.models import Ajustes
from nucleo.pruebas import PruebaWeb

from . import tests_importar_ips as ips       # por el módulo: con su clase aquí, se volverían a pasar sus pruebas
from .fichas import pestana_puertos
from .models import DireccionIP, PuertoAbierto

ESCANEO = ['Dirección IP *', 'Puerto *', 'Protocolo', 'Servicio', 'Descripción', 'Aplicación', 'Comentarios']
EXPORTACION = ['Dirección IP *', 'Puerto *', 'Estado', 'Descripción']


class ConPuertos(PruebaWeb):
    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        hace = timezone.now() - timedelta(days=10)
        d = cls.d
        cls.nuevo = PuertoAbierto.objects.create(ip=d.ip_vm, puerto=443, servicio='https', primera=hace, ultima=hace)
        cls.cerrado = PuertoAbierto.objects.create(ip=d.ip_vm, puerto=8080, servicio='http-alt', estado='cerrado',
                                                   descripcion='Consola antigua', primera=hace, ultima=hace)
        cls.confirmado = PuertoAbierto.objects.create(ip=d.ip_pc, puerto=22, servicio='ssh', estado='confirmado',
                                                      aplicacion=d.wiki, descripcion='SSH de administración',
                                                      primera=hace, ultima=hace)

    def puerto(self, p):
        return PuertoAbierto.objects.get(pk=p.pk)


class Formulario(ConPuertos):
    def editar(self, p, **datos):
        base = {'servicio': p.servicio, 'descripcion': p.descripcion, 'aplicacion': p.aplicacion_id or '',
                'comentarios': p.comentarios}
        return self.client.post(url_de(PuertoAbierto, 'editar', p.pk), {**base, **datos})

    def test_ip_puerto_y_protocolo_se_ven_pero_no_se_cambian(self):
        r = self.abre(url_de(PuertoAbierto, 'editar', self.nuevo.pk))
        form = r.context['form']
        for campo, valor in (('ip', '10.20.0.145'), ('puerto', 443), ('protocolo', 'tcp')):
            with self.subTest(campo):
                self.assertTrue(form.fields[campo].disabled)
                self.assertEqual(form[campo].value(), valor)
        self.assertContains(r, 'value="10.20.0.145"')
        Aviso.objects.create(tipo='P', ip='10.20.0.145', texto='Puerto 443/tcp nuevo en 10.20.0.145 (srv-web) · https.')
        # un POST que intenta cambiar la IP, el puerto y el protocolo: no se guardan; lo demás, sí
        r = self.editar(self.nuevo, ip=self.d.ip_pc.pk, puerto=9999, protocolo='udp', servicio='https-alt',
                        estado='confirmado', descripcion='Portal', aplicacion=self.d.portal.pk, comentarios='Revisado')
        self.assertEqual(r.status_code, 302, r.content.decode()[:2000])
        p = self.puerto(self.nuevo)
        self.assertEqual((p.ip, p.puerto, p.protocolo), (self.d.ip_vm, 443, 'tcp'))
        self.assertEqual((p.servicio, p.estado, p.descripcion, p.aplicacion, p.comentarios),
                         ('https-alt', 'confirmado', 'Portal', self.d.portal, 'Revisado'))
        # confirmado, su aviso de puerto nuevo está visto
        self.assertFalse(Aviso.objects.filter(tipo='P', revisado__isnull=True).exists())

    def test_el_estado_solo_pasa_de_nuevo_a_confirmado(self):
        form = self.abre(url_de(PuertoAbierto, 'editar', self.nuevo.pk)).context['form']
        self.assertEqual([v for v, _ in form.fields['estado'].choices], ['nuevo', 'confirmado'])
        r = self.editar(self.nuevo, estado='cerrado')                  # cerrarlo a mano, no
        self.assertEqual(r.status_code, 200)
        self.assertIn('estado', r.context['form'].errors)
        self.assertEqual(self.puerto(self.nuevo).estado, 'nuevo')
        # Confirmado y Cerrado no cambian de estado a mano: el campo no sale y lo que llegue no se guarda
        for p, volver_a in ((self.confirmado, 'nuevo'), (self.cerrado, 'confirmado')):
            with self.subTest(p.get_estado_display()):
                self.assertNotIn('estado', self.abre(url_de(PuertoAbierto, 'editar', p.pk)).context['form'].fields)
                r = self.editar(p, estado=volver_a, descripcion='Cambiada')
                self.assertEqual(r.status_code, 302)
                self.assertEqual((self.puerto(p).estado, self.puerto(p).descripcion), (p.estado, 'Cambiada'))


class SinAltaAMano(ConPuertos):
    def test_ni_su_pagina_ni_anadir(self):
        self.assertIsNone(url_de(PuertoAbierto, 'nuevo'))
        r = self.abre(url_de(PuertoAbierto, 'lista'))
        self.assertIsNone(r.context['url_nuevo'])
        self.assertNotContains(r, 'Añadir</a>')
        self.abre(url_de(PuertoAbierto, 'lista') + 'nuevo/', 404)
        # editar, sí
        self.abre(url_de(PuertoAbierto, 'editar', self.nuevo.pk))


class LaMaquina(ConPuertos):
    """La máquina de un puerto es la de su IP: filtro, columna y pestaña en la ficha de la máquina."""

    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        otra = DireccionIP.objects.create(direccion=ip_interface('10.20.0.146/23'), maquina=cls.d.vm)
        cls.rdp = PuertoAbierto.objects.create(ip=otra, puerto=3389, servicio='rdp')

    def filas(self, url):
        return list(self.abre(url).context['table'].data)

    def test_filtro_por_maquina(self):
        url = url_de(PuertoAbierto, 'lista') + f'?maquina={self.d.vm.pk}'
        self.assertEqual(set(self.filas(url)), {self.nuevo, self.cerrado, self.rdp})       # de sus dos IPs
        self.assertContains(self.abre(url), 'Máquina: srv-web')
        self.assertEqual(self.filas(url_de(PuertoAbierto, 'lista') + f'?maquina={self.d.pc.pk}'), [self.confirmado])

    def test_filtro_por_puerto(self):
        """Con tope de cifras (nucleo.filtros.entero): «-1e1500000» no se pasa a int() (tardaría minutos), la lista
        sale vacía; tampoco al exportar."""
        lista = url_de(PuertoAbierto, 'lista')
        self.assertEqual(self.filas(lista + '?puerto=3389'), [self.rdp])
        for valor in ('-1e1500000', '1e-1500000', '123456', '22.5', 'NaN'):
            with self.subTest(valor):
                self.assertEqual(self.filas(f'{lista}?puerto={valor}'), [])
        r = self.abre(reverse('red:puertoabierto_exportar') + '?puerto=-1e1500000&formato=csv')
        self.assertEqual(len(r.content.decode('utf-8-sig').strip().splitlines()), 1)

    def test_columna_ordenable_por_su_nombre(self):
        lista = url_de(PuertoAbierto, 'lista')
        self.assertEqual([p.ip.maquina.nombre for p in self.filas(lista + '?sort=maquina')],
                         ['OFICINAPC042', 'srv-web', 'srv-web', 'srv-web'])
        self.assertEqual(self.filas(lista + '?sort=-maquina')[-1], self.confirmado)

    def test_pestana_en_la_ficha_de_la_maquina(self):
        pestana, = [p for p in self.abre(self.d.vm.get_absolute_url()).context['pestanas'] if p['clave'] == 'puertos']
        self.assertEqual(pestana['texto'], 'Puertos abiertos')
        self.assertEqual(pestana['n'], 2)                       # los no cerrados de todas sus IPs
        # la lista de sus puertos dentro de su ficha (maquinas.vistas.MaquinaPuertos)
        self.assertEqual(pestana['url'], reverse('maquinas:maquina_puertos', args=[self.d.vm.pk]))
        with self.assertNumQueries(1):                          # una sola consulta, tenga las IPs que tenga
            pestana_puertos(self.d.vm)
        self.assertEqual(pestana_puertos(self.d.esxi)[3], 0)

    def test_filtro_por_aplicacion(self):
        """La tarjeta «Relacionado» de una aplicación lleva a sus puertos (y solo a esos)."""
        r = self.abre(self.d.wiki.get_absolute_url())
        lista = url_de(PuertoAbierto, 'lista')
        enlace, = [x for x in r.context['relacionados'] if x['url'] and x['url'].startswith(lista)]
        self.assertEqual(enlace['n'], 1)
        self.assertEqual(self.filas(enlace['url']), [self.confirmado])


class Importar(ConPuertos, ips.ConImportar):
    def filas(self, analisis, hoja='Puertos abiertos'):
        return super().filas(analisis, hoja)

    def avisos_p(self):
        return list(Aviso.objects.filter(tipo='P').order_by('pk').values_list('texto', flat=True))

    def test_escaneo_lo_que_ya_esta_se_ve_otra_vez(self):
        antes = timezone.now()
        importacion, analisis = self.comprueba({'Puertos abiertos': [
            ESCANEO,
            ['10.20.0.145', 443, 'TCP', 'https-nuevo', 'Portal web', 'wiki', 'Visto por un escaneo'],
            ['10.20.0.145/23', '8080', '', '', 'Otra', '', ''],
        ]})
        nuevo, cerrado = self.filas(analisis)
        self.assertEqual([(f.estado, f.existente, f.errores) for f in (nuevo, cerrado)],
                         [('existe', self.nuevo, []), ('existe', self.cerrado, [])])
        self.assertEqual(nuevo.avisos, ['Visto otra vez: su «Última vez visto» pasa a ser ahora.',
                                        'Servicio: «https» → «https-nuevo».',
                                        'Descripción: se pone lo del fichero (no tenía).',
                                        'Aplicación: se pone lo del fichero (no tenía).',
                                        'Comentarios: se pone lo del fichero (no tenía).'])
        self.assertEqual(cerrado.avisos, ['Visto otra vez: su «Última vez visto» pasa a ser ahora.',
                                          'Estaba Cerrado: vuelve a Nuevo, con su aviso de puerto abierto otra vez.',
                                          'Descripción: ya tiene otro valor y lo del fichero no lo sustituye (se '
                                          'cambia en la ficha del puerto).'])
        self.assertEqual(self.importa(importacion)['creadas'], 0)
        p = self.puerto(self.nuevo)
        self.assertGreaterEqual(p.ultima, antes)
        self.assertEqual(p.primera, self.nuevo.primera)
        self.assertEqual((p.estado, p.servicio, p.descripcion, p.aplicacion, p.comentarios),
                         ('nuevo', 'https-nuevo', 'Portal web', self.d.wiki, 'Visto por un escaneo'))
        p = self.puerto(self.cerrado)
        self.assertEqual((p.estado, p.servicio, p.descripcion), ('nuevo', 'http-alt', 'Consola antigua'))
        self.assertGreaterEqual(p.ultima, antes)
        self.assertEqual(self.avisos_p(), ['Puerto 8080/tcp abierto otra vez en 10.20.0.145 (srv-web) · http-alt.'])

    def test_escaneo_sin_permiso_para_cambiar_puertos_no_toca_lo_que_ya_esta(self):
        # dar de alta puertos (add_) no basta para poner al día los que ya están (change_)
        from django.contrib.auth.models import Permission
        usuario = self.usuario_con_grupo('Uso diario')
        usuario.is_staff = True
        usuario.save()
        usuario.user_permissions.add(Permission.objects.get(codename='add_puertoabierto'))
        self.client.force_login(usuario)
        importacion, analisis = self.comprueba({'Puertos abiertos': [
            ['Dirección IP', 'Puerto', 'Servicio'], ['10.20.0.145', 8080, 'otro'], ['10.20.0.145', 9090, '']]})
        ya, nuevo = self.filas(analisis)
        self.assertEqual((ya.estado, ya.avisos), ('existe', [
            'Visto otra vez, pero no tienes permiso para cambiar puertos abiertos: no se toca.']))
        self.assertEqual((nuevo.estado, nuevo.errores), ('nueva', []))
        self.assertEqual(self.importa(importacion)['creadas'], 1)
        p = self.puerto(self.cerrado)
        self.assertEqual((p.estado, p.ultima, p.servicio), ('cerrado', self.cerrado.ultima, 'http-alt'))

    def test_escaneo_lo_nuevo_entra_nuevo_con_su_aviso(self):
        importacion, analisis = self.comprueba({'Puertos abiertos': [
            ['Dirección IP', 'Puerto', 'Servicio'], ['10.20.0.171', 3306, 'mysql'], ['10.20.0.200', 161, '']]})
        self.assertEqual([(f.estado, f.errores) for f in self.filas(analisis)], [('nueva', []), ('nueva', [])])
        antes = timezone.now()
        self.assertEqual(self.importa(importacion)['creadas'], 2)
        p = PuertoAbierto.objects.get(ip=self.d.ip_pc, puerto=3306)
        self.assertEqual((p.estado, p.protocolo, p.servicio), ('nuevo', 'tcp', 'mysql'))
        self.assertEqual(p.primera, p.ultima)
        self.assertLess(abs(p.ultima - antes), timedelta(minutes=1))
        self.assertEqual(self.avisos_p(), ['Puerto 3306/tcp nuevo en 10.20.0.171 (OFICINAPC042) · mysql.',
                                           'Puerto 161/tcp nuevo en 10.20.0.200.'])

    def test_exportacion_lo_que_ya_esta_no_se_toca(self):
        importacion, analisis = self.comprueba({'Puertos abiertos': [
            EXPORTACION + ['Servicio'],
            ['10.20.0.145', 8080, 'Cerrado', 'Otra descripción', 'http-alt'],
            ['10.20.0.145', 443, 'Confirmado', '', 'https'],
            ['10.20.0.171', 22, 'Confirmado', 'SSH de administración', 'ssh-cambiado'],
        ]})
        filas = self.filas(analisis)
        self.assertEqual([f.estado for f in filas], ['existe'] * 3)
        self.assertEqual([f.avisos for f in filas], [
            ['Descripción: el fichero dice otra cosa que el puerto; al importar no se cambia (se cambia en la ficha '
             'del puerto).'], [],
            ['Servicio: el fichero dice otra cosa que el puerto; al importar no se cambia (se cambia en la ficha '
             'del puerto).']])
        self.importa(importacion)
        for p in (self.cerrado, self.nuevo, self.confirmado):
            with self.subTest(p.puerto):
                ahora = self.puerto(p)
                self.assertEqual((ahora.estado, ahora.ultima, ahora.descripcion, ahora.servicio),
                                 (p.estado, p.ultima, p.descripcion, p.servicio))
        self.assertEqual(self.avisos_p(), [])

    def test_exportacion_lo_nuevo(self):
        importacion, analisis = self.comprueba({'Puertos abiertos': [
            EXPORTACION, ['10.20.0.171', 80, 'Cerrado', ''], ['10.20.0.171', 443, 'Confirmado', ''],
            ['10.20.0.171', 8443, 'Nuevo', ''], ['10.20.0.171', 3389, '', '']]})
        filas = self.filas(analisis)
        self.assertEqual([f.estado for f in filas], ['error', 'nueva', 'nueva', 'nueva'])
        self.assertEqual(filas[0].errores, ['Estado: un puerto que no está en el inventario no entra Cerrado (lo '
                                            'cierra el escáner cuando deja de verlo)'])
        self.assertEqual(filas[1].avisos, ['Entra Nuevo, con su aviso de puerto nuevo: se confirma en su ficha.'])
        self.assertEqual(self.importa(importacion)['creadas'], 3)
        self.assertEqual(set(PuertoAbierto.objects.filter(ip=self.d.ip_pc).exclude(puerto=22)
                             .values_list('puerto', 'estado')), {(443, 'nuevo'), (8443, 'nuevo'), (3389, 'nuevo')})
        self.assertEqual(len(self.avisos_p()), 3)

    def test_la_ip_tiene_que_estar_registrada(self):
        self.usa_vrf()
        _, analisis = self.comprueba({'Puertos abiertos': [
            ['Dirección IP', 'Puerto', 'VRF'], ['10.20.0.99', 22, ''], ['10.20.0.145', 22, 'Inventado'],
            ['10.20.0.145', 22, 'Gestión']]})
        self.assertEqual([f.errores for f in self.filas(analisis)], [
            ['Dirección IP: la IP 10.20.0.99 no está registrada (Direcciones IP)'],
            ['VRF: no existe el VRF «Inventado»'],                      # y no se busca en la tabla global
            ['Dirección IP: la IP 10.20.0.145 no está registrada en el VRF «Gestión» (Direcciones IP)']])

    def test_mas_de_5000_ips(self):
        DireccionIP.objects.bulk_create(DireccionIP(direccion=ip_interface(f'{ip_address("10.30.0.1") + n}/16'))
                                        for n in range(5001))
        self.assertGreater(DireccionIP.objects.count(), 5000)
        importacion, analisis = self.comprueba({'Puertos abiertos': [['Dirección IP', 'Puerto'], ['10.30.19.137', 22]]})
        fila, = self.filas(analisis)
        self.assertEqual((fila.estado, fila.errores), ('nueva', []))
        self.importa(importacion)
        self.assertTrue(PuertoAbierto.objects.filter(ip__direccion__host_es='10.30.19.137', puerto=22).exists())

    def test_la_misma_direccion_en_dos_vrf(self):
        self.usa_vrf()
        importacion, analisis = self.comprueba({'Puertos abiertos': [
            ['Dirección IP', 'VRF', 'Puerto'], ['10.20.0.171', '', 443], ['10.20.0.171', 'gestión', 443]]})
        self.assertEqual([(f.estado, f.errores) for f in self.filas(analisis)], [('nueva', []), ('nueva', [])])
        self.importa(importacion)
        self.assertEqual({p.ip for p in PuertoAbierto.objects.filter(puerto=443, ip__direccion__host_es='10.20.0.171')},
                         {self.d.ip_pc, self.d.ip_vrf})

    def test_repetido_en_el_fichero(self):
        _, analisis = self.comprueba({'Puertos abiertos': [['Dirección IP', 'Puerto'], ['10.20.0.171', 25],
                                                           ['10.20.0.171', '25']]})
        self.assertEqual([f.estado for f in self.filas(analisis)], ['nueva', 'error'])
        self.assertIn('Repetida en el fichero', self.filas(analisis)[1].errores[0])

    def test_la_ip_y_la_aplicacion_del_mismo_excel(self):
        importacion, analisis = self.comprueba({
            'Puertos abiertos': [['Dirección IP', 'Puerto', 'Aplicación'], ['10.20.0.77', 443, 'app-nueva']],
            'Direcciones IP': [['Dirección *'], ['10.20.0.77']],
            'Aplicaciones': [['Nombre *'], ['APP-NUEVA']]})
        self.assertEqual([h.titulo for h in analisis.hojas][-1], 'Puertos abiertos')
        fila, = self.filas(analisis)
        self.assertEqual((fila.estado, fila.errores), ('nueva', []))
        self.assertEqual(self.importa(importacion)['creadas'], 3)
        p = PuertoAbierto.objects.get(puerto=443, ip__direccion__host_es='10.20.0.77')
        self.assertEqual(p.aplicacion.nombre, 'APP-NUEVA')

    def test_la_ip_de_una_hoja_de_maquinas_del_mismo_excel(self):
        # la columna IP de la hoja de una máquina nueva la da de alta, como la hoja Direcciones IP (la ayuda lo dice)
        portatil = ips.MaquinaDelMismoExcel.PORTATIL
        importacion, analisis = self.comprueba({
            'Puertos abiertos': [['Dirección IP', 'Puerto'], ['10.20.0.160', 22]],
            'Portátil': [portatil, ['PORT-REV-01', '', '', '10.20.0.160']]})
        fila, = self.filas(analisis)
        self.assertEqual((fila.estado, fila.errores), ('nueva', []))
        self.assertEqual(self.importa(importacion)['creadas'], 2)
        p = PuertoAbierto.objects.get(puerto=22, ip__direccion__host_es='10.20.0.160')
        self.assertEqual((p.ip.maquina.nombre, p.estado), ('PORT-REV-01', 'nuevo'))
        # la de una fila de máquina con errores no se crea: su puerto, tampoco
        _, analisis = self.comprueba({
            'Puertos abiertos': [['Dirección IP', 'Puerto'], ['10.20.0.162', 22]],
            'Portátil': [portatil, ['PORT-REV-02', '', '', ''], ['port-rev-02', '', '', '10.20.0.162']]})
        self.assertEqual(self.filas(analisis, 'Portátil')[1].estado, 'error')
        self.assertEqual(self.filas(analisis)[0].errores,
                         ['Dirección IP: la IP 10.20.0.162 no está registrada (Direcciones IP)'])

    def test_exportar_y_volver_a_importar_es_todo_ya_esta(self):
        self.usa_vrf()
        PuertoAbierto.objects.create(ip=self.d.ip_vrf, puerto=443, comentarios='En la VRF de gestión')
        # con lo que identificó el escáner (solo se exporta: al importar no se lee)
        PuertoAbierto.objects.filter(pk=self.nuevo.pk).update(
            servicio_visto='https', producto='nginx', version='1.24.0', detalle='HTTP 200, título «Inicio»',
            riesgo='docker', tls=True, http=True, identificado=timezone.now())
        r = self.abre(url_de(PuertoAbierto, 'exportar') + '?formato=xlsx')
        hoja = load_workbook(io.BytesIO(r.content))['Puertos abiertos']
        cabeceras = [c.value for c in hoja[1]]
        self.assertTrue({'Estado', 'VRF', 'Dirección IP *', 'Puerto *', 'Producto', 'Riesgo', 'Habla TLS'}
                        <= set(cabeceras))
        fila = next(f for f in hoja.iter_rows(min_row=2, values_only=True) if f[cabeceras.index('Producto')])
        self.assertEqual((fila[cabeceras.index('Versión')], fila[cabeceras.index('Riesgo')],
                          fila[cabeceras.index('Habla TLS')]), ('1.24.0', 'API de Docker sin protección', 'Sí'))
        vrfs = {fila[cabeceras.index('VRF')] for fila in hoja.iter_rows(min_row=2, values_only=True)}
        self.assertEqual(vrfs, {None, 'Gestión'})
        def como_esta():
            return {p.pk: (p.estado, p.ultima, p.servicio, p.descripcion, p.producto, p.riesgo, p.tls, p.identificado)
                    for p in PuertoAbierto.objects.all()}
        antes = como_esta()
        avisos = Aviso.objects.count()
        importacion, analisis = self.comprueba(contenido=r.content)
        filas = self.filas(analisis)
        self.assertEqual([(f.estado, f.avisos, f.errores) for f in filas], [('existe', [], [])] * len(antes))
        self.assertEqual(self.importa(importacion)['creadas'], 0)
        self.assertEqual(como_esta(), antes)
        self.assertEqual(Aviso.objects.count(), avisos)


class Plantilla(ConPuertos):
    def test_escrita_con_su_vrf_y_detras_de_las_ips_y_las_aplicaciones(self):
        p = por_clave('puertos-abiertos')
        self.assertIsNone(p.formulario)                         # no la automática
        self.assertIs(REGLAS[p.modelo], ReglaPuertoAbierto)
        self.assertEqual(next(c for c in p.columnas if c.titulo == 'VRF').lista, 'vrf')
        claves = orden()
        self.assertGreater(claves.index('puertos-abiertos'), claves.index('direcciones-ip'))
        self.assertGreater(claves.index('puertos-abiertos'), claves.index('aplicaciones'))

    def test_el_leeme_lo_explica(self):
        p = por_clave('puertos-abiertos')
        leeme = load_workbook(io.BytesIO(excel.libro([p])))['Léeme']
        texto = ' '.join(str(c.value) for fila in leeme.iter_rows() for c in fila if c.value)
        for frase in ('Sin la columna Estado, el fichero es un resultado de escaneo', 'Con la columna Estado, es una '
                      'exportación de la lista', 'uno Cerrado es un error'):
            self.assertIn(frase, texto)
        listas = excel.listas([p])
        self.assertEqual(listas['opciones:red.PuertoAbierto.estado'], ['Nuevo', 'Confirmado', 'Cerrado'])
        self.assertEqual(listas['opciones:red.PuertoAbierto.protocolo'], ['TCP', 'UDP'])

    def test_solo_exportacion(self):
        self.assertEqual([t for t, _ in PuertoAbierto.SOLO_EXPORTACION], [
            'Máquina', 'Primera vez visto', 'Última vez visto', 'Servicio identificado', 'Producto', 'Versión',
            'Lo que contesta', 'Riesgo', 'Habla TLS', 'Habla HTTP', 'Identificado'])
        with CaptureQueriesContext(connection) as consultas:
            maquinas = {str(p.maquina) for p in PuertoAbierto.para_exportar(PuertoAbierto.objects.all())}
        self.assertEqual(len(consultas), 1)                     # la máquina de todos, sin una consulta por fila
        self.assertEqual(maquinas, {'srv-web', 'OFICINAPC042'})


class EscaneoPropio(ConPuertos):
    def test_solo_rellena_un_servicio_vacio(self):
        from escaner.puertos import EscaneoPuertos
        PuertoAbierto.objects.filter(pk=self.nuevo.pk).update(servicio='')
        PuertoAbierto.objects.filter(pk=self.confirmado.pk).update(servicio='ssh-corregido')     # a mano
        abiertos = {'10.20.0.145': {443}, '10.20.0.171': {22}}
        with mock.patch.object(sondas, 'abiertos', side_effect=lambda o: {ip: abiertos.get(ip, set()) for ip in o}), \
                mock.patch.object(sondas, 'nombres_dns', return_value={}), \
                mock.patch.object(sondas, 'certificado', return_value=None), \
                mock.patch.object(identificacion, 'lee', return_value=identificacion.Resultado()), \
                mock.patch.object(webs, 'lee', return_value=webs.Resultado()):       # sin leer las webs
            EscaneoPuertos(salida=lambda *_: None).ejecuta(Ajustes.actuales())
        self.assertEqual(self.puerto(self.nuevo).servicio, 'https')
        self.assertEqual(self.puerto(self.confirmado).servicio, 'ssh-corregido')
