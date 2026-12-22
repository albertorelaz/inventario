"""
Pruebas de los puertos de red: que no se repitan en una máquina (sin mirar mayúsculas), las VLANs con rangos, qué es un
equipo de red y dónde sale la pestaña «Puertos», los permisos de los dos grupos, sus páginas y que su lista
no hace una consulta por fila. Su plantilla, en tests_plantillas.py.
"""
import pghistory
from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction
from django.http import QueryDict
from django.test import SimpleTestCase
from django.urls import reverse
from django.utils import timezone

from maquinas.models import CategoriaMaquina, Maquina
from nucleo import iconos
from nucleo.historial import eventos
from nucleo.menu import MENU
from nucleo.pruebas import ConsultasFijas, PruebaWeb

from .campos import lee_rangos, rangos
from .equipos import categorias_de_red, de_red, es_de_red
from .formularios import PuertoRedFormulario
from .models import PuertoRed

LISTA = reverse('conexiones:puertored_lista')


class Rangos(SimpleTestCase):
    def test_de_lista_a_texto_y_vuelta(self):
        self.assertEqual(rangos([10, 1, 3, 2, 2]), '1-3,10')
        self.assertEqual(rangos([]), '')
        self.assertEqual(rangos([4094]), '4094')
        self.assertEqual(lee_rangos('1-3,10'), [1, 2, 3, 10])
        self.assertEqual(lee_rangos(' 10 ; 1 - 3 2 '), [1, 2, 3, 10])     # comas, puntos y comas o espacios
        self.assertEqual(lee_rangos(''), [])

    def test_lo_que_no_es_una_vlan(self):
        for texto, error in (('5000', 'las VLANs van de 1 a 4094'), ('0', 'las VLANs van de 1 a 4094'),
                             ('3-1', 'va al revés'), ('diez', 'no es una VLAN'), ('1-', 'no es una VLAN')):
            with self.subTest(texto), self.assertRaisesMessage(ValidationError, error):
                lee_rangos(texto)


class Restricciones(PruebaWeb):
    def setUp(self):
        super().setUp()
        self.switch = Maquina.objects.create(nombre='sw-planta1', categoria=CategoriaMaquina.objects.get(nombre='Switch'))

    def test_un_puerto_por_nombre_en_cada_maquina_sin_mirar_mayusculas(self):
        PuertoRed.objects.create(maquina=self.switch, puerto='Gi1/0/1')
        repetido = PuertoRed(maquina=self.switch, puerto=' gi1/0/1 ')
        with self.assertRaisesMessage(ValidationError, 'Esa máquina ya tiene ese puerto (aunque cambien las mayúsculas).'):
            repetido.full_clean()
        self.assertEqual(repetido.puerto, 'gi1/0/1')                              # sin espacios
        with transaction.atomic(), self.assertRaises(IntegrityError):          # y la base tampoco lo deja
            PuertoRed.objects.create(maquina=self.switch, puerto='GI1/0/1')
        PuertoRed(maquina=self.d.esxi, puerto='Gi1/0/1').full_clean()            # en otra máquina, sí

    def test_vlans(self):
        puerto = PuertoRed(maquina=self.switch, puerto='Gi1/0/48', vlan_acceso=4095)
        with self.assertRaises(ValidationError) as error:
            puerto.full_clean()
        self.assertIn('vlan_acceso', error.exception.message_dict)
        puerto = PuertoRed(maquina=self.switch, puerto='Gi1/0/48', vlans_permitidas=[20, 10, 10])
        puerto.full_clean()
        self.assertEqual(puerto.vlans_permitidas, [10, 20])                       # ordenadas y sin repetir
        puerto.vlans_permitidas = [10, 5000]
        with self.assertRaises(ValidationError) as error:
            puerto.full_clean()
        self.assertEqual(error.exception.message_dict,
                         {'vlans_permitidas': ['Las VLANs van de 1 a 4094 (no vale 5000).']})

    def test_formulario_con_rangos(self):
        datos = {'maquina': self.switch.pk, 'puerto': 'Te1/1/1', 'modo': 'troncal', 'vlans_permitidas': '1-3, 10'}
        formulario = PuertoRedFormulario(data=datos)
        self.assertTrue(formulario.is_valid(), formulario.errors)
        puerto = formulario.save()
        self.assertEqual(puerto.vlans_permitidas, [1, 2, 3, 10])
        self.assertIn('value="1-3,10"', str(PuertoRedFormulario(instance=puerto)['vlans_permitidas']))
        malo = PuertoRedFormulario(data={**datos, 'puerto': 'Te1/1/2', 'vlans_permitidas': '1-3,9999'})
        self.assertFalse(malo.is_valid())
        self.assertEqual(malo.errors['vlans_permitidas'], ['«9999»: las VLANs van de 1 a 4094.'])
        repetido = PuertoRedFormulario(data={**datos, 'puerto': 'TE1/1/1'})
        self.assertFalse(repetido.is_valid())
        self.assertEqual(repetido.errors['puerto'], ['Esa máquina ya tiene ese puerto (aunque cambien las mayúsculas).'])

    def test_se_borran_con_su_maquina(self):
        PuertoRed.objects.create(maquina=self.switch, puerto='Gi1/0/1')
        self.switch.delete()
        self.assertFalse(PuertoRed.objects.filter(puerto='Gi1/0/1').exists())

    def test_orden_natural(self):
        for nombre in ('Gi1/0/10', 'Gi1/0/2', 'Gi1/0/1', 'Te1/1/1'):
            PuertoRed.objects.create(maquina=self.switch, puerto=nombre)
        self.assertEqual(list(self.switch.puertos_red.values_list('puerto', flat=True)),
                         ['Gi1/0/1', 'Gi1/0/2', 'Gi1/0/10', 'Te1/1/1'])

    def test_historial_sin_visto_por_ultima_vez(self):
        puerto = PuertoRed.objects.create(maquina=self.switch, puerto='Gi1/0/5')
        with pghistory.context(usuario='SNMP'):
            puerto.visto_por_ultima_vez = timezone.now()
            puerto.save()
        self.assertEqual([e['accion'] for e in eventos(puerto)], ['Alta'])     # el SNMP lo pone en cada lectura
        puerto.vlans_permitidas = [1, 2, 3, 10]
        puerto.save()
        cambio = eventos(puerto)[0]
        self.assertEqual(cambio['cambios'], [('VLANs permitidas', '—', '1-3,10')])


class EquipoDeRed(PruebaWeb):
    def categoria(self, nombre, **extra):
        return CategoriaMaquina.objects.create(nombre=nombre, tipo='dispositivo', **extra)

    def test_por_el_icono_de_su_nombre(self):
        for nombre in ('Switch', 'Router', 'Firewall', 'Punto de acceso wifi', 'WAF'):
            with self.subTest(nombre):
                maquina = Maquina(nombre='x', categoria=CategoriaMaquina.objects.get(nombre=nombre))
                self.assertTrue(es_de_red(maquina))
        for nombre in ('VPN',):                 # no la trae la instalación: con el icono que se le elige
            with self.subTest(nombre):
                categoria = self.categoria(nombre, icono_propio=iconos.POR_CATEGORIA[nombre.lower()])
                self.assertTrue(es_de_red(Maquina(nombre='x', categoria=categoria)))
        for maquina in (self.d.pc, self.d.esxi, self.d.vm, Maquina(nombre='sin categoría')):
            with self.subTest(maquina.nombre):
                self.assertFalse(es_de_red(maquina))

    def test_por_su_icono_propio(self):
        nucleo = self.categoria('Núcleo', icono_propio='ti-topology-star-3')
        self.assertTrue(es_de_red(Maquina(nombre='core01', categoria=nucleo)))
        # el que lleva hoy: un «Switch» con el icono de una impresora sigue siendo de red por su tipo (Comunicaciones
        # y seguridad); en Dispositivos, ya no
        switch = CategoriaMaquina.objects.get(nombre='Switch')
        switch.icono_propio = 'ti-printer'
        switch.save()
        self.assertTrue(es_de_red(Maquina(nombre='sw', categoria=switch)))
        switch.tipo = 'dispositivo'
        switch.save()
        self.assertFalse(es_de_red(Maquina(nombre='sw', categoria=switch)))
        # también una virtual (un firewall virtual)
        firewall = CategoriaMaquina.objects.get(nombre='Firewall')
        self.assertTrue(es_de_red(Maquina(nombre='fw-virtual', tipo='virtual', categoria=firewall)))

    def test_para_las_listas_sin_una_consulta_por_fila(self):
        switch = Maquina.objects.create(nombre='sw-planta1', categoria=CategoriaMaquina.objects.get(nombre='Switch'))
        router = Maquina.objects.create(nombre='rt-sede', categoria=CategoriaMaquina.objects.get(nombre='Router'))
        with self.assertNumQueries(1):
            categorias = categorias_de_red()
        with self.assertNumQueries(1):
            self.assertEqual(set(Maquina.objects.filter(de_red(categorias=categorias))), {switch, router})
        puerto = PuertoRed.objects.create(maquina=switch, puerto='Gi1/0/1')
        self.assertEqual(set(PuertoRed.objects.filter(de_red('maquina__'))), {puerto})


def pestanas(maquina):
    return {clave: n for clave, _, _, n in maquina.pestanas_extra()}


class Pestana(PruebaWeb):
    def test_en_los_equipos_de_red_y_en_las_que_ya_tienen_puertos(self):
        switch = Maquina.objects.create(nombre='sw-planta1', categoria=CategoriaMaquina.objects.get(nombre='Switch'))
        self.assertEqual(pestanas(switch)['puertos_red'], 0)                     # de red: aunque no tenga ninguno
        self.assertNotIn('puertos_red', pestanas(self.d.pc))                     # un PC sin puertos, no
        self.assertEqual(pestanas(self.d.esxi)['puertos_red'], 1)                # un hipervisor con sus puertos, sí
        r = self.abre(switch.get_absolute_url())
        puertos = next(p for p in r.context['pestanas'] if p['clave'] == 'puertos_red')
        self.assertEqual(puertos['url'], f'{LISTA}?maquina={switch.pk}')
        self.assertContains(r, f'href="{LISTA}?maquina={switch.pk}"')
        self.assertNotIn('puertos_red', [p['clave'] for p in self.abre(self.d.pc.get_absolute_url()).context['pestanas']])


class Permisos(PruebaWeb):
    def test_uso_diario_crea_cambia_y_borra(self):
        self.client.force_login(self.usuario_con_grupo('Uso diario'))
        r = self.client.post(reverse('conexiones:puertored_nuevo'),
                             {'maquina': self.d.esxi.pk, 'puerto': 'vmnic1', 'vlan_acceso': 10})
        self.assertEqual(r.status_code, 302)
        puerto = PuertoRed.objects.get(maquina=self.d.esxi, puerto='vmnic1')
        r = self.client.post(reverse('conexiones:puertored_editar', args=[puerto.pk]),
                             {'maquina': self.d.esxi.pk, 'puerto': 'vmnic1', 'descripcion': 'Al switch de planta'})
        self.assertEqual(r.status_code, 302)
        puerto.refresh_from_db()
        self.assertEqual(puerto.descripcion, 'Al switch de planta')
        self.client.post(reverse('conexiones:puertored_borrar', args=[puerto.pk]))
        self.assertFalse(PuertoRed.objects.filter(pk=puerto.pk).exists())

    def test_solo_lectura_los_ve(self):
        self.client.force_login(self.usuario_con_grupo('Solo lectura'))
        puerto = self.d.puerto_esxi
        for url in (LISTA, puerto.get_absolute_url(), reverse('conexiones:puertored_historial', args=[puerto.pk])):
            self.abre(url)
        for url in (reverse('conexiones:puertored_nuevo'), reverse('conexiones:puertored_editar', args=[puerto.pk]),
                    reverse('conexiones:puertored_borrar', args=[puerto.pk])):
            self.abre(url, 403)
        self.assertEqual(self.client.post(reverse('conexiones:puertored_borrar', args=[puerto.pk])).status_code, 403)
        self.assertTrue(PuertoRed.objects.filter(pk=puerto.pk).exists())


class Paginas(PruebaWeb):
    def setUp(self):
        super().setUp()
        self.switch = Maquina.objects.create(nombre='sw-planta1', categoria=CategoriaMaquina.objects.get(nombre='Switch'))
        self.acceso = PuertoRed.objects.create(maquina=self.switch, puerto='Gi1/0/2', estado='conectado', velocidad=1000,
                                               modo='acceso', vlan_acceso=10, descripcion='Puesto 12')
        self.uplink = PuertoRed.objects.create(maquina=self.switch, puerto='Gi1/0/48', estado='conectado',
                                               velocidad=10000, modo='troncal', vlan_acceso=1, es_enlace_manual=True,
                                               vlans_permitidas=[1, 2, 3, 10])
        self.apagado = PuertoRed.objects.create(maquina=self.switch, puerto='Gi1/0/10', estado='deshabilitado')

    def filtra(self, filtros):
        return set(self.abre(f'{LISTA}?{filtros}').context['filter'].qs)

    def test_lista(self):
        r = self.abre(f'{LISTA}?maquina={self.switch.pk}')
        self.assertEqual([c.header for c in r.context['table'].columns],
                         ['Máquina', 'Puerto', 'Descripción', 'Estado', 'Velocidad', 'Es enlace', 'Modo', 'VLAN'])
        # en orden natural: Gi1/0/2, Gi1/0/10, Gi1/0/48
        self.assertEqual([f.record for f in r.context['table'].rows], [self.acceso, self.apagado, self.uplink])
        html = r.content.decode()
        for texto in ('10G', '1G', 'Deshabilitado', 'Troncal', '1-3,10', 'Puesto 12'):
            self.assertIn(texto, html)
        self.assertEqual(r.context['filter'].chips()[0]['texto'], 'Máquina: sw-planta1')
        self.assertIn(f'maquina={self.switch.pk}', r.context['url_nuevo'])         # «Añadir» ya lleva su máquina
        self.assertEqual(self.abre(r.context['url_nuevo']).context['form'].initial['maquina'], str(self.switch.pk))

    def test_filtros(self):
        self.assertEqual(self.filtra('estado=deshabilitado'), {self.apagado})
        self.assertEqual(self.filtra(f'es_enlace=true&maquina={self.switch.pk}'), {self.uplink})
        self.assertEqual(self.filtra(f'es_enlace=false&maquina={self.switch.pk}'), {self.acceso, self.apagado})
        self.assertEqual(self.filtra('modo=troncal'), {self.uplink, self.d.puerto_esxi})
        # los que no tienen modo (el equipo no lo dice, o da un PVID que no es una VLAN): «No se sabe»
        self.assertEqual(self.filtra(f'modo=no_se_sabe&maquina={self.switch.pk}'), {self.apagado})
        r = self.abre(f'{LISTA}?modo=no_se_sabe&maquina={self.switch.pk}')
        self.assertInHTML('<label class="inv-varios-opcion"><input type="checkbox" class="form-check-input" name="modo" '
                          'value="no_se_sabe" checked><span>No se sabe</span></label>', r.content.decode())
        self.assertEqual([f.get_cell('modo') for f in r.context['table'].rows], ['—'])
        self.assertEqual(self.filtra('vlan=10'), {self.acceso, self.uplink, self.d.puerto_esxi})   # acceso o permitida
        self.assertEqual(self.filtra('vlan=3'), {self.uplink})
        # no es una VLAN: la lista, vacía (sin error)
        self.assertEqual(list(self.abre(f'{LISTA}?vlan=99999').context['table'].rows), [])
        self.assertEqual(self.filtra('vlan=1e1'), {self.acceso, self.uplink, self.d.puerto_esxi})
        self.assertEqual(self.filtra('q=puesto'), {self.acceso})
        self.assertEqual(self.filtra('q=sw-planta'), {self.acceso, self.uplink, self.apagado})
        # «Es enlace» también al exportar lo filtrado
        r = self.abre(reverse('conexiones:puertored_exportar') + f'?es_enlace=true&maquina={self.switch.pk}&formato=csv')
        self.assertEqual(len(r.content.decode('utf-8-sig').strip().splitlines()), 2)

    def test_un_numero_enorme_no_se_calcula(self):
        """«-1e1500000» pasa el tope de django-filter (1e50), y pasarlo a int() tarda minutos (el proceso de gunicorn
        se corta): el formulario lo rechaza antes, por sus cifras (nucleo.filtros.entero), y la lista sale vacía."""
        from maquinas.filtros import MaquinaFiltro

        from .filtros import EnlaceFiltro, MacVistaFiltro, PuertoRedFiltro
        filtros = ((PuertoRedFiltro, 'vlan'), (PuertoRedFiltro, 'maquina'), (MacVistaFiltro, 'vlan'),
                   (MacVistaFiltro, 'maquina'), (MacVistaFiltro, 'puerto'), (EnlaceFiltro, 'maquina'),
                   (EnlaceFiltro, 'puerto'), (EnlaceFiltro, 'equipo_a'), (MaquinaFiltro, 'responsable'))
        for filtro, nombre in filtros:
            for valor in ('-1e1500000', '1e1500000', '1e-1500000', '1234567890', '5.5', 'NaN'):
                with self.subTest(filtro=filtro.__name__, nombre=nombre, valor=valor):
                    datos = QueryDict(mutable=True)
                    datos[nombre] = valor
                    self.assertFalse(filtro(datos, queryset=filtro._meta.model.objects.all()).is_valid())
        for url in (f'{LISTA}?vlan=-1e1500000', f'{LISTA}?maquina=1e1500000',
                    reverse('conexiones:macvista_lista') + '?vlan=-1e1500000',
                    reverse('conexiones:enlace_lista') + '?puerto=-1e1500000'):
            with self.subTest(url):
                self.assertEqual(list(self.abre(url).context['table'].rows), [])
        self.assertEqual(self.filtra(f'maquina={self.switch.pk:04d}'), {self.acceso, self.uplink, self.apagado})

    def test_ficha_e_historial(self):
        r = self.abre(self.uplink.get_absolute_url())
        datos = {c['etiqueta']: c['valor'] for c in r.context['campos']}
        self.assertEqual((datos['VLANs permitidas'], datos['Es enlace (a mano)'], datos['Modo']),
                         ('1-3,10', 'Sí', 'Troncal'))
        self.assertIsNone(datos['Visto por última vez'])
        self.assertEqual(r.context['titulo'], 'sw-planta1 · Gi1/0/48')
        self.abre(reverse('conexiones:puertored_historial', args=[self.uplink.pk]))

    def test_menu(self):
        secciones = [titulo for titulo, _, _ in MENU]
        self.assertEqual(secciones.index('Conexiones'), secciones.index('IPs') + 1)
        r = self.abre(LISTA)
        self.assertEqual(r.context['menu_url_activa'], LISTA)


class Rendimiento(ConsultasFijas):
    def crea(self, desde, cuantas):
        switch = CategoriaMaquina.objects.get(nombre='Switch')
        for i in range(desde, desde + cuantas):
            maquina = Maquina.objects.create(nombre=f'sw-{i}', categoria=switch)
            PuertoRed.objects.create(maquina=maquina, puerto='Gi1/0/1', modo='troncal', vlans_permitidas=[1, 10],
                                     es_enlace_manual=bool(i % 2), campos_extra={'roseta': f'R-{i}'})
            # los del hipervisor llevan el logo de su clúster
            PuertoRed.objects.create(maquina=self.d.esxi, puerto=f'vmnic{i + 1}', vlan_acceso=10)

    def test_lista_y_exportar(self):
        from nucleo.models import CampoPersonalizado
        CampoPersonalizado.objects.create(tabla='conexiones.PuertoRed', nombre='Roseta', en_lista=True)
        exportar = reverse('conexiones:puertored_exportar')
        self.no_crecen([LISTA, f'{LISTA}?es_enlace=true', f'{LISTA}?vlan=10', f'{LISTA}?sort=-es_enlace',
                        f'{LISTA}?q=sw-', f'{exportar}?formato=csv', f'{exportar}?vlan=10&formato=xlsx'], self.crea)

    def test_ficha_de_un_switch(self):
        switch = Maquina.objects.create(nombre='sw-ficha', categoria=CategoriaMaquina.objects.get(nombre='Switch'))

        def crea(desde, cuantas):
            for i in range(desde, desde + cuantas):
                PuertoRed.objects.create(maquina=switch, puerto=f'Gi1/0/{i + 1}')
        self.no_crecen([switch.get_absolute_url(), f'{LISTA}?maquina={switch.pk}'], crea)
