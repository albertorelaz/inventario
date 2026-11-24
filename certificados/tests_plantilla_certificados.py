"""
Pruebas de la plantilla «Certificados» y de sus filtros: sus columnas (Proveedor como enlace,
Importe anual, Sustituye a); cómo sabe que ya está (la huella o, sin ella, el nombre, la caducidad y el nº de serie,
normalizados) y lo que deja la fila que ya está; «Sustituye a» escrito «CN», «CN (caduca dd/mm/aaaa)» o «CN (aaaa)»,
con otra fila de la misma hoja (más arriba o más abajo, también en importa_global), varios que encajan (error con las
opciones) y la fila del anterior que falla (la renovación se crea sin él y el resultado lo dice); el proveedor nuevo;
la ida y vuelta de lo exportado («Ya está»), y los filtros Proveedor, Origen y Sustituye a. Todo inventado
(example.org, «Acme»).
"""
import csv
import io
from datetime import timedelta

from django.contrib.auth import get_user_model
from django.contrib.auth.models import Permission
from django.core.files.uploadedfile import SimpleUploadedFile
from django.urls import reverse
from django.utils import timezone

from aplicaciones.tests_software_importar import ConImportar
from importacion import excel
from importacion.plantillas import POR_CLAVE
from importacion.proceso import Analisis
from importacion.reglas import AnteriorDeLaHoja, ProveedorNuevo
from importacion.tests import excel_con
from nucleo.historial import eventos
from nucleo.models import Proveedor
from nucleo.pruebas import ConsultasFijas

from .models import Certificado, OrigenCertificado

HOY = timezone.localdate()
PLANTILLA = POR_CLAVE['certificados']
LISTA = reverse('certificados:certificado_lista')
HUELLA = 'C0FFEE' * 10 + 'ABCD'                                 # 64 cifras
HUELLA_CON_PUNTOS = ':'.join(HUELLA[i:i + 2].lower() for i in range(0, 64, 2))


def dias(n):
    return HOY + timedelta(days=n)


def fecha(dia):
    return f'{dia:%d/%m/%Y}'


def titulos(*campos):
    """Las cabeceras de esos campos (las pruebas buscan las columnas por su campo, no por su posición)."""
    return [next(c.titulo for c in PLANTILLA.columnas if c.campo == campo) for campo in campos]


CAMPOS = ('nombre_comun', 'caducidad', 'num_serie', 'huella', 'sustituye_a')


class Plantilla(ConImportar):
    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        # intranet.example.org: el de la base, que caduca dentro de 10 días (Datos), y una renovación anterior, retirada
        cls.pronto = cls.d.certificado_pronto
        cls.viejo = Certificado.objects.create(nombre_comun='intranet.example.org', caducidad=dias(-355), retirado=True)

    def hoja(self, *filas, campos=CAMPOS):
        return {PLANTILLA.hoja: [titulos(*campos), *filas]}

    def certificados(self, *filas, campos=CAMPOS):
        """Sube un Excel con la hoja «Certificados» y lo revisa: (importación, [filas revisadas], respuesta)."""
        return self.revisa(excel_con(self.hoja(*filas, campos=campos)), nombre='certificados.xlsx')

    def assertMensaje(self, fila, texto):
        mensajes = fila.errores + fila.avisos
        self.assertTrue(any(texto in m for m in mensajes), f'«{texto}» no está en {mensajes}')

    # ------------------------------------------------------------------ columnas
    def test_columnas_y_lista(self):
        nombres = [c.titulo for c in PLANTILLA.columnas]
        for titulo in ('Proveedor', 'Importe anual', 'Sustituye a', 'Nº de serie', 'Huella SHA-256'):
            self.assertIn(titulo, nombres)
        self.assertEqual([n for n in nombres if '€' in n], [])          # la moneda es la de Ajustes
        # en este orden: … Etiquetas, Proveedor, Sustituye a, Comentarios
        self.assertEqual(nombres[nombres.index('Etiquetas'):], ['Etiquetas', 'Proveedor', 'Sustituye a', 'Comentarios'])
        sustituye = next(c for c in PLANTILLA.columnas if c.campo == 'sustituye_a')
        self.assertEqual((sustituye.lista, sustituye.abierta), ('certificado', True))
        # su desplegable, como lo escribe la exportación
        self.assertIn(f'intranet.example.org (caduca {fecha(self.pronto.caducidad)})', excel.listas()['certificado'])

    # ------------------------------------------------------------------ cómo sabe que ya está
    def test_por_la_huella(self):
        Certificado.objects.filter(pk=self.pronto.pk).update(huella=HUELLA, num_serie='0A1B')
        importacion, filas, r = self.certificados(
            # la misma huella, con «:» y en minúsculas, aunque el resto no sea igual: es el mismo certificado
            ['otro-nombre.example.org', fecha(dias(400)), '', HUELLA_CON_PUNTOS, ''],
            # sin huella: por el nombre (sin mayúsculas), la caducidad y el nº de serie (con separadores)
            ['INTRANET.example.org', fecha(self.pronto.caducidad), '0a:1b', '', ''],
            # el mismo nombre y caducidad con otro nº de serie es otro certificado
            ['intranet.example.org', fecha(self.pronto.caducidad), '0A1C', '', ''],
            # sin nº de serie, el de la base sin nº de serie (vacío cuenta como uno más)
            ['web.example.org', fecha(self.d.certificado.caducidad), '', '', ''])
        por_huella, por_nombre, otro, sin_serie = filas
        self.assertEqual((por_huella.estado, por_huella.existente, por_huella.por),
                         ('existe', self.pronto, 'la misma huella SHA-256'))
        self.assertEqual((por_nombre.estado, por_nombre.existente, por_nombre.por),
                         ('existe', self.pronto, 'el mismo nombre, caducidad y nº de serie'))
        self.assertEqual((otro.estado, otro.errores), ('nueva', []))
        self.assertEqual((sin_serie.estado, sin_serie.existente, sin_serie.por),
                         ('existe', self.d.certificado, 'el mismo nombre y caducidad, sin nº de serie'))
        resultado = self.importa(importacion, r)
        self.assertEqual((resultado['creadas'], resultado['errores']), (1, 0))
        self.assertEqual(Certificado.objects.get(num_serie='0A1C').nombre_comun, 'intranet.example.org')

    def test_repetida_en_el_fichero(self):
        importacion, filas, r = self.certificados(
            ['a.example.org', fecha(dias(400)), '', HUELLA, ''],
            ['b.example.org', fecha(dias(400)), '', HUELLA_CON_PUNTOS, ''],      # la misma huella
            ['c.example.org', fecha(dias(400)), '0A', '', ''],
            ['C.example.org', fecha(dias(400)), '0a', '', ''],                    # el mismo nombre, caducidad y serie
            ['c.example.org', fecha(dias(400)), '0B', '', ''])                    # otro nº de serie: otro
        self.assertEqual([f.estado for f in filas], ['nueva', 'error', 'nueva', 'error', 'nueva'])
        self.assertMensaje(filas[1], 'Repetida en el fichero: el certificado con la huella SHA-256')
        self.assertMensaje(filas[3], 'Repetida en el fichero: el certificado (nombre, caducidad y nº de serie)')

    def test_la_fila_que_ya_esta_deja_sus_datos(self):
        """Lo que lleva la fila, entero (para «Altas y cambios»), también cuando ya está."""
        d = self.d
        Certificado.objects.filter(pk=self.pronto.pk).update(huella=HUELLA)
        campos = ('nombre_comun', 'caducidad', 'huella', 'emisor', 'proveedor', 'responsable', 'maquinas',
                  'aplicaciones', 'etiquetas', 'sustituye_a', 'comentarios')
        importacion, filas, r = self.certificados(
            ['intranet.example.org', fecha(self.pronto.caducidad), HUELLA, 'Otra CA', 'Distribuidora Acme',
             'lucia.pruebas', 'OFICINAPC042', 'WIKI', 'Informática', f'intranet.example.org ({self.viejo.caducidad.year})',
             'Cambiado'], campos=campos)
        fila = filas[0]
        self.assertEqual((fila.estado, fila.existente), ('existe', self.pronto))
        objeto = fila.datos['objeto']
        self.assertEqual((objeto.emisor, objeto.comentarios, objeto.huella, objeto.sustituye_a),
                         ('Otra CA', 'Cambiado', HUELLA, self.viejo))
        self.assertEqual((fila.datos['proveedor'], fila.datos['responsable'], fila.datos['sustituye_a']),
                         (ProveedorNuevo('Distribuidora Acme'), d.lucia, self.viejo))
        self.assertEqual((fila.datos['maquinas'], fila.datos['aplicaciones'], fila.datos['etiquetas']),
                         ([d.pc], [d.wiki], [d.etiqueta]))
        # «Solo altas»: lo que ya está no se toca
        self.importa(importacion, r)
        self.assertEqual(Certificado.objects.get(pk=self.pronto.pk).emisor, 'CA de pruebas')
        self.assertIsNone(Certificado.objects.get(pk=self.pronto.pk).sustituye_a)

    # ------------------------------------------------------------------ Sustituye a
    def test_sustituye_a_uno_de_la_base(self):
        cad = fecha(self.pronto.caducidad)
        importacion, filas, r = self.certificados(
            ['intranet.example.org', fecha(dias(375)), '01', '', f'intranet.example.org (caduca {cad})'],
            ['intranet.example.org', fecha(dias(376)), '02', '', f'Intranet.Example.org (caduca el {cad})'],
            ['intranet.example.org', fecha(dias(377)), '03', '', f'intranet.example.org ({self.pronto.caducidad.year})'],
            ['web.example.org', fecha(dias(4000)), '', '', 'web.example.org'],     # solo el nombre: hay uno
            # solo el nombre y hay dos: error con las opciones
            ['intranet.example.org', fecha(dias(378)), '04', '', 'intranet.example.org'],
            ['intranet.example.org', fecha(dias(379)), '05', '', 'nada.example.org (caduca 01/01/2027)'],
            ['intranet.example.org', fecha(dias(380)), '06', '', 'intranet.example.org (caduca 31/02/2027)'],
            # a sí mismo
            ['solo.example.org', fecha(dias(381)), '', '', f'solo.example.org (caduca {fecha(dias(381))})'])
        self.assertEqual([f.estado for f in filas], ['nueva'] * 4 + ['error'] * 4)
        self.assertEqual({f.datos['sustituye_a'] for f in filas[:3]}, {self.pronto})
        # lo que ya está se cambia (pasa a Retirado): se avisa antes
        self.assertEqual(filas[0].avisos, [f'Al importarlo, «intranet.example.org (caduca {cad})» pasa a Retirado: '
                                           'lo sustituye.'])
        self.assertEqual(filas[3].datos['sustituye_a'], self.d.certificado)
        # las opciones: los de la base y las otras filas de la hoja que se llaman así
        self.assertEqual(len(filas[4].errores), 1)
        self.assertTrue(filas[4].errores[0].startswith(
            'Sustituye a: hay varios certificados «intranet.example.org»: '
            f'«intranet.example.org (caduca {fecha(self.viejo.caducidad)})» o «intranet.example.org (caduca {cad})» o '
            f'«intranet.example.org (caduca {fecha(dias(375))}) (fila {filas[0].numero})» o '), filas[4].errores)
        self.assertNotIn(f'(fila {filas[4].numero})', filas[4].errores[0])
        self.assertEqual(filas[5].errores,
                         ['Sustituye a: no hay ningún certificado «nada.example.org (caduca 01/01/2027)» (ni en esta hoja)'])
        self.assertMensaje(filas[6], 'Sustituye a: «31/02/2027» no es una fecha')
        self.assertEqual(filas[7].errores, ['Sustituye a: un certificado no se sustituye a sí mismo'])
        # al importar, el anterior pasa a Retirado (queda en su historial)
        self.importa(importacion, r)
        self.assertEqual(Certificado.objects.get(num_serie='01').sustituye_a, self.pronto)
        self.pronto.refresh_from_db()
        self.assertTrue(self.pronto.retirado)
        self.assertIn(('Retirado', 'No', 'Sí'), eventos(self.pronto)[0]['cambios'])

    def test_retirar_el_anterior_pide_poder_cambiarlo(self):
        usuario = get_user_model().objects.create_user('altas.certificados', '', None, is_staff=True)
        usuario.user_permissions.add(*Permission.objects.filter(codename__in=('add_certificado', 'view_certificado')))
        self.client.force_login(usuario)
        cad = fecha(self.pronto.caducidad)
        importacion, filas, r = self.certificados(
            ['intranet.example.org', fecha(dias(375)), '01', '', f'intranet.example.org (caduca {cad})'],
            ['nuevo.example.org', fecha(dias(375)), '', '', ''])
        self.assertEqual([f.estado for f in filas], ['error', 'nueva'])
        self.assertMensaje(filas[0], 'No tienes permiso para retirar el certificado «intranet.example.org».')

    def test_otra_fila_de_la_misma_hoja(self):
        """El anterior puede ir más arriba o más abajo en la hoja; el que ya está en la base no cuenta dos veces."""
        importacion, filas, r = self.certificados(
            # la renovación antes que el certificado que renueva
            ['tienda.example.org', fecha(dias(700)), '02', '', 'tienda.example.org (caduca ' + fecha(dias(335)) + ')'],
            ['tienda.example.org', fecha(dias(335)), '01', '', ''],
            # y al revés, con el año
            ['correo.example.org', fecha(dias(300)), '', '', ''],
            ['correo.example.org', fecha(dias(665)), '', '', f'correo.example.org ({dias(300).year})'],
            # una que ya está (la de la base) y la renovación que la nombra: es la de la base
            ['intranet.example.org', fecha(self.pronto.caducidad), '', '', ''],
            ['intranet.example.org', fecha(dias(375)), '', '', f'intranet.example.org (caduca {fecha(self.pronto.caducidad)})'])
        self.assertEqual([f.estado for f in filas], ['nueva', 'nueva', 'nueva', 'nueva', 'existe', 'nueva'])
        self.assertEqual(filas[0].datos['sustituye_a'], AnteriorDeLaHoja(filas[1].numero,
                                                                         f'tienda.example.org (caduca {fecha(dias(335))})'))
        self.assertEqual(filas[3].datos['sustituye_a'].numero, filas[2].numero)
        self.assertEqual(filas[5].datos['sustituye_a'], self.pronto)
        resultado = self.importa(importacion, r)
        self.assertEqual((resultado['creadas'], resultado['errores']), (5, 0))
        for nombre, anterior, nueva in (('tienda.example.org', dias(335), dias(700)),
                                        ('correo.example.org', dias(300), dias(665)),
                                        ('intranet.example.org', self.pronto.caducidad, dias(375))):
            with self.subTest(nombre):
                renovacion = Certificado.objects.get(nombre_comun=nombre, caducidad=nueva)
                self.assertEqual(renovacion.sustituye_a.caducidad, anterior)
                self.assertTrue(renovacion.sustituye_a.retirado)

    def test_varias_filas_de_la_hoja_encajan(self):
        importacion, filas, r = self.certificados(
            ['tienda.example.org', fecha(dias(335)), '01', '', ''],
            ['tienda.example.org', fecha(dias(335)), '02', '', ''],
            ['tienda.example.org', fecha(dias(700)), '03', '', f'tienda.example.org ({dias(335).year})'])
        self.assertEqual(filas[2].errores, [
            f'Sustituye a: hay varios certificados «tienda.example.org ({dias(335).year})»: '
            f'«tienda.example.org (caduca {fecha(dias(335))}) (fila {filas[0].numero})» o '
            f'«tienda.example.org (caduca {fecha(dias(335))}) (fila {filas[1].numero})»'])

    def test_si_la_fila_del_anterior_falla(self):
        """La renovación se crea igual, sin «Sustituye a», y se dice antes (aviso) y en el resultado."""
        importacion, filas, r = self.certificados(
            ['tienda.example.org', fecha(dias(335)), 'NO-ES-HEX', '', ''],
            ['tienda.example.org', fecha(dias(700)), '02', '', f'tienda.example.org (caduca {fecha(dias(335))})'])
        mala, renovacion = filas
        self.assertEqual((mala.estado, renovacion.estado), ('error', 'nueva'))
        self.assertEqual(renovacion.avisos, [
            f'Sustituye a: «tienda.example.org (caduca {fecha(dias(335))})» (fila {mala.numero}) tiene errores; si no '
            'se corrigen, este certificado se crea sin «Sustituye a».'])
        resultado = self.importa(importacion, r)
        self.assertEqual(resultado['creadas'], 1)
        hoja = resultado['hojas'][0]
        self.assertEqual([e['fila'] for e in hoja['errores']], [mala.numero, renovacion.numero])
        self.assertEqual(hoja['errores'][1]['motivo'], f'«tienda.example.org» se ha creado sin «Sustituye a»: no se ha '
                                                       f'creado «tienda.example.org (caduca {fecha(dias(335))})» '
                                                       f'(fila {mala.numero}), mira su fila.')
        self.assertIsNone(Certificado.objects.get(nombre_comun='tienda.example.org').sustituye_a)

    def test_en_importa_global(self):
        """Cada fila se crea al revisarla: el anterior de más arriba ya está en la base; el de más abajo se pone al
        acabar. Lo que carga importa_global entra tal cual (sin retirar a nadie), pero aquí se llama sin él."""
        Analisis(excel_con(self.hoja(
            ['tienda.example.org', fecha(dias(700)), '02', '', f'tienda.example.org (caduca {fecha(dias(335))})'],
            ['tienda.example.org', fecha(dias(335)), '01', '', ''],
            ['correo.example.org', fecha(dias(300)), '', '', ''],
            ['correo.example.org', fecha(dias(665)), '', '', f'correo.example.org (caduca {fecha(dias(300))})'])),
            grande=True).sin_errores()
        for nombre, anterior, nueva in (('tienda.example.org', dias(335), dias(700)),
                                        ('correo.example.org', dias(300), dias(665))):
            with self.subTest(nombre):
                renovacion = Certificado.objects.get(nombre_comun=nombre, caducidad=nueva)
                self.assertEqual(renovacion.sustituye_a, Certificado.objects.get(nombre_comun=nombre, caducidad=anterior))

    # ------------------------------------------------------------------ proveedor
    def test_proveedor_nuevo(self):
        importacion, filas, r = self.certificados(
            ['nuevo.example.org', fecha(dias(400)), 'Distribuidora Acme'],
            ['otro.example.org', fecha(dias(400)), 'distribuidora acme'],
            ['tercero.example.org', fecha(dias(400)), 'soporte ejemplo s.l.'], campos=('nombre_comun', 'caducidad',
                                                                                      'proveedor'))
        self.assertEqual([f.avisos for f in filas], [['Se creará el proveedor «Distribuidora Acme».'],
                                                     ['Se creará el proveedor «distribuidora acme».'], []])
        self.importa(importacion, r)
        acme = Proveedor.objects.get(nombre__iexact='Distribuidora Acme')
        self.assertEqual(Proveedor.objects.filter(nombre__iexact='Distribuidora Acme').count(), 1)
        self.assertEqual({c.nombre_comun: c.proveedor for c in Certificado.objects.filter(proveedor__isnull=False)},
                         {'nuevo.example.org': acme, 'otro.example.org': acme, 'tercero.example.org': self.d.proveedor})

    # ------------------------------------------------------------------ lo exportado, «Ya está»
    def test_lo_exportado_ya_esta(self):
        d = self.d
        Certificado.objects.create(nombre_comun='intranet.example.org', caducidad=dias(375), sustituye_a=self.pronto,
                                   num_serie='0a:1b', huella=HUELLA, proveedor=d.proveedor,
                                   origen=OrigenCertificado.ESCANER)
        Certificado.objects.create(nombre_comun='web.example.org', caducidad=d.certificado.caducidad, num_serie='0C')
        for formato, nombre in (('csv', 'certificados.csv'), ('xlsx', 'certificados.xlsx')):
            with self.subTest(formato):
                r = self.client.get(reverse('certificados:certificado_exportar') + f'?formato={formato}')
                if formato == 'csv':
                    exportadas = list(csv.DictReader(io.StringIO(r.content.decode('utf-8-sig')), delimiter=';'))
                    self.assertEqual(sorted(f['Sustituye a'] for f in exportadas if f['Sustituye a']),
                                     [f'intranet.example.org (caduca {fecha(self.pronto.caducidad)})'])
                subida = self.client.post(reverse('importacion:subir'), {
                    'fichero': SimpleUploadedFile(nombre, r.content, content_type='application/octet-stream'),
                    'plantilla': 'certificados'})
                filas = self.abre(subida['Location']).context['analisis'].hojas[0].filas
                self.assertEqual(len(filas), Certificado.objects.count())
                self.assertEqual({f.estado for f in filas}, {'existe'})
                self.assertEqual([m for f in filas for m in f.errores + f.avisos], [])
                for f in filas:
                    self.assertEqual(f.datos['sustituye_a'], f.existente.sustituye_a)
                    self.assertEqual(f.datos['objeto'].proveedor_id, f.existente.proveedor_id)


class Filtros(ConImportar):
    """Proveedor (desplegable), Origen y Sustituye a (oculto, el del «Relacionado»)."""

    def test_proveedor_origen_y_sustituye_a(self):
        d = self.d
        Certificado.objects.filter(pk=d.certificado.pk).update(proveedor=d.proveedor, origen=OrigenCertificado.ESCANER)
        renovacion = Certificado.objects.create(nombre_comun='intranet.example.org', caducidad=dias(375),
                                                sustituye_a=d.certificado_pronto)
        r = self.abre(LISTA)
        form = r.context['filter'].form
        self.assertEqual([texto for _, texto in form.fields['origen'].choices], ['Todos', 'A mano', 'Escáner'])
        self.assertIn(d.proveedor, form.fields['proveedor'].queryset)
        self.assertNotIn('sustituye_a', [c.name for c in form.visible_fields()])
        for datos, esperados in (({'proveedor': d.proveedor.pk}, [d.certificado]),
                                 ({'origen': 'escaner'}, [d.certificado]),
                                 ({'origen': 'a_mano'}, [d.certificado_pronto, renovacion]),
                                 ({'sustituye_a': d.certificado_pronto.pk}, [renovacion])):
            with self.subTest(datos):
                self.assertEqual(sorted(self.abre(LISTA, data=datos).context['table'].data, key=lambda c: c.pk),
                                 sorted(esperados, key=lambda c: c.pk))
        # y la exportación, con los mismos filtros
        r = self.abre(reverse('certificados:certificado_exportar') + '?formato=csv&origen=escaner')
        self.assertEqual([f['Nombre (CN) *'] for f in csv.DictReader(io.StringIO(r.content.decode('utf-8-sig')),
                                                                       delimiter=';')], ['web.example.org'])


class SinConsultasDeMas(ConsultasFijas):
    def test_exportar_con_sus_renovaciones(self):
        """«Sustituye a» lee el anterior en la misma consulta que las filas."""
        def crea(desde, cuantas):
            for i in range(desde, desde + cuantas):
                anterior = Certificado.objects.create(nombre_comun=f'web{i}.example.org', caducidad=dias(30 + i))
                Certificado.objects.create(nombre_comun=f'web{i}.example.org', caducidad=dias(400 + i),
                                           sustituye_a=anterior)
        exportar = reverse('certificados:certificado_exportar')
        self.no_crecen([f'{exportar}?formato=csv', f'{exportar}?formato=xlsx'], crea)
