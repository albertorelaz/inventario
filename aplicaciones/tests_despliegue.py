"""
Pruebas del despliegue: el entorno (Producción por defecto), la función en
texto libre con sus sugerencias, «Sobre» (un software del catálogo que no se borra mientras algo corre sobre él), el
puerto de 1 a 65535, la clave (aplicación, máquina, entorno y función sin mayúsculas), la plantilla «Despliegues» (los 9 de ejemplo exportados y reimportados ya
están) y «Desplegada en» de las aplicaciones, que solo añade. Todo inventado.
"""
import csv
import io

from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group
from django.core.exceptions import ValidationError
from django.core.files.uploadedfile import SimpleUploadedFile
from django.core.management import call_command
from django.db import IntegrityError, transaction
from django.test import TestCase, override_settings
from django.urls import reverse

from importacion.automaticas import valores_de_lista
from importacion.models import Importacion
from importacion.plantillas import POR_CLAVE
from importacion.proceso import Analisis
from importacion.reglas import SoftwareNuevo, orden
from ubicaciones.tests_sedes import sin_ids
from importacion.tests import excel_con
from importacion.vistas import TIPO_XLSX
from maquinas.models import Maquina
from nucleo.ficha import url_de
from nucleo.historial import eventos
from nucleo.pruebas import ConsultasFijas, PruebaWeb

from .models import Aplicacion, Despliegue, Entorno, Software


def columna(titulo):
    """La columna de la plantilla «Despliegues» por su título (no por su posición: el motor puede añadir otras)."""
    return next(c for c in POR_CLAVE['despliegues'].columnas if c.titulo == titulo)


@override_settings(SECURE_SSL_REDIRECT=False)
class LosDeEjemploExportadosYReimportados(TestCase):
    """Los 9 despliegues de los datos de ejemplo, exportados y vueltos a importar: todos «Ya está», sin mensajes."""

    @classmethod
    def setUpTestData(cls):
        call_command('datos_de_ejemplo', stdout=io.StringIO())
        cls.admin = get_user_model().objects.create_superuser('admin', '', None)

    def test_ya_estan(self):
        self.client.force_login(self.admin)
        r = self.client.get(reverse('aplicaciones:despliegue_exportar') + '?formato=csv')
        filas = list(csv.DictReader(io.StringIO(r.content.decode('utf-8-sig')), delimiter=';'))
        self.assertEqual(len(filas), 9)
        intranet = next(f for f in filas if f['Aplicación *'] == 'Intranet' and f['Máquina *'] == 'srv-bd01')
        self.assertEqual((intranet['Entorno'], intranet['Función'], intranet['Puerto'], intranet['Sobre']),
                         ('Producción', 'Base de datos', '5432', ''))
        # con la columna ID que lleva la exportación, por ella; sin ella, por su clave
        texto = r.content.decode('utf-8-sig')
        for contenido, por in ((texto, 'el mismo ID'), (sin_ids(texto), 'la misma aplicación, máquina, entorno y función')):
            with self.subTest(por):
                subida = self.client.post(reverse('importacion:subir'), {
                    'fichero': SimpleUploadedFile('despliegues.csv', contenido.encode('utf-8-sig')),
                    'plantilla': 'despliegues'})
                analisis = self.client.get(subida['Location']).context['analisis']
                filas = analisis.hojas[0].filas
                self.assertEqual(len(filas), 9)
                self.assertEqual({f.estado for f in filas}, {'existe'})
                self.assertEqual([m for f in filas for m in f.errores + f.avisos], [])
                self.assertEqual({f.por for f in filas}, {por})


class Entornos(PruebaWeb):
    def test_produccion_por_defecto_formulario_tabla_filtro_y_ficha(self):
        d = self.d
        self.assertEqual(d.despliegue.entorno, Entorno.PRODUCCION)
        self.assertEqual(Despliegue.objects.create(aplicacion=d.portal, maquina=d.vm).entorno, Entorno.PRODUCCION)
        r = self.client.post(url_de(Despliegue, 'nuevo'), {'aplicacion': d.wiki.pk, 'maquina': d.esxi.pk,
                                                           'entorno': 'pruebas', 'funcion': 'Frontal web'})
        pruebas = Despliegue.objects.get(aplicacion=d.wiki, maquina=d.esxi)
        self.assertRedirects(r, pruebas.get_absolute_url())
        self.assertEqual(pruebas.entorno, Entorno.PRUEBAS)
        lista = url_de(Despliegue, 'lista')
        r = self.abre(f'{lista}?entorno=pruebas')
        self.assertEqual(list(r.context['table'].data), [pruebas])
        self.assertIn('Entorno', [c.header for c in r.context['table'].columns])
        # «Añadir» desde la lista de un entorno lo trae puesto
        self.assertContains(r, f'{url_de(Despliegue, "nuevo")}?entorno=pruebas')
        # en la ficha de la aplicación, cada despliegue con su entorno; en el diagrama, el que no es Producción
        r = self.abre(d.wiki.get_absolute_url())
        self.assertContains(r, 'Producción · 10.20.0.145 · puerto 443')
        self.assertContains(r, 'Pruebas')
        wiki = next(c for c in r.context['grafo']['cajas'] if c['actual'])
        detalles = [m['detalle'] for m in wiki['maquinas']]
        self.assertEqual(detalles, ['Frontal web · puerto 443', 'Frontal web · Pruebas'])


class Funciones(PruebaWeb):
    def test_texto_libre_con_sugerencias_sin_repetir_mayusculas(self):
        d = self.d
        Despliegue.objects.create(aplicacion=d.portal, maquina=d.vm, funcion='base de datos')
        Despliegue.objects.create(aplicacion=d.portal, maquina=d.esxi, funcion='Base de datos')
        Despliegue.objects.create(aplicacion=d.wiki, maquina=d.esxi, funcion='Base de datos')
        Despliegue.objects.create(aplicacion=d.wiki, maquina=d.pc, funcion='')
        self.assertEqual(Despliegue.funciones_usadas(), ['Base de datos', 'Frontal web'])
        r = self.abre(url_de(Despliegue, 'nuevo'))
        self.assertContains(r, 'list="id_funcion-sugerencias"')
        self.assertContains(r, '<datalist id="id_funcion-sugerencias"><option value="Base de datos"></option>'
                               '<option value="Frontal web"></option></datalist>', html=True)
        # se puede escribir otra, y también dejarla vacía
        r = self.client.post(url_de(Despliegue, 'nuevo'), {'aplicacion': d.portal.pk, 'maquina': d.pc.pk,
                                                           'entorno': 'produccion', 'funcion': 'Caché'})
        self.assertEqual(r.status_code, 302)
        cache = Despliegue.objects.get(aplicacion=d.portal, maquina=d.pc)
        self.assertEqual((cache.funcion, cache.color_funcion()), ('Caché', 'secondary'))
        self.assertEqual(d.despliegue.color_funcion(), 'blue')
        self.assertEqual(Despliegue(funcion='BASE DE DATOS').color_funcion(), 'orange')

    def test_filtro_y_busqueda(self):
        d = self.d
        otra = Despliegue.objects.create(aplicacion=d.portal, maquina=d.vm, funcion='frontal web')
        Despliegue.objects.create(aplicacion=d.portal, maquina=d.esxi, funcion='Backend')
        lista = url_de(Despliegue, 'lista')
        r = self.abre(lista)
        self.assertEqual([v for v, _ in r.context['filter'].form.fields['funcion'].choices if v],
                         ['Backend', 'Frontal web'])
        r = self.abre(f'{lista}?funcion=Frontal web')
        self.assertEqual(set(r.context['table'].data), {d.despliegue, otra})      # sin mayúsculas
        r = self.abre(f'{lista}?q=backe')
        self.assertEqual([x.funcion for x in r.context['table'].data], ['Backend'])

    def test_diagrama_de_la_web_a_los_datos_y_sin_funcion(self):
        d = self.d
        sola = Aplicacion.objects.create(nombre='SOLITARIA')
        Despliegue.objects.create(aplicacion=sola, maquina=d.pc, funcion='Copias')
        Despliegue.objects.create(aplicacion=sola, maquina=d.esxi, funcion='base de datos', puerto=5432)
        Despliegue.objects.create(aplicacion=sola, maquina=d.vm)
        g = self.abre(sola.get_absolute_url()).context['grafo']
        maquinas = g['cajas'][0]['maquinas']
        # las de siempre en su orden; las demás detrás, por orden alfabético (la vacía, la primera)
        self.assertEqual([m['nombre'] for m in maquinas], ['esxi01', 'srv-web', 'OFICINAPC042'])
        self.assertEqual([m['detalle'] for m in maquinas], ['base de datos · puerto 5432', '', 'Copias'])
        self.assertEqual(maquinas[1]['etiqueta'], 'Desplegada en srv-web, máquina activa')


class Sobre(PruebaWeb):
    def setUp(self):
        super().setUp()
        self.iis = Software.objects.create(nombre='IIS', version='10.0')

    def test_formulario_ficha_tabla_y_relacionado_del_software(self):
        d = self.d
        r = self.client.post(url_de(Despliegue, 'editar', d.despliegue.pk), {
            'aplicacion': d.wiki.pk, 'maquina': d.vm.pk, 'entorno': 'produccion', 'funcion': 'Frontal web',
            'sobre': self.iis.pk, 'puerto': 443})
        self.assertRedirects(r, d.despliegue.get_absolute_url())
        d.despliegue.refresh_from_db()
        self.assertEqual(d.despliegue.sobre, self.iis)
        r = self.abre(d.despliegue.get_absolute_url())
        datos = {f['etiqueta']: f['valor'] for f in r.context['campos']}
        self.assertIn('IIS 10.0', datos['Sobre'])
        r = self.abre(d.wiki.get_absolute_url())
        self.assertContains(r, f'sobre <a href="{self.iis.get_absolute_url()}" class="text-reset">IIS 10.0</a>')
        # el «Relacionado» del software, su lista filtrada (con su chip) y «Añadir» con él puesto
        lista = url_de(Despliegue, 'lista')
        r = self.abre(self.iis.get_absolute_url())
        relacionados = {x['texto']: (x['n'], x['url']) for x in r.context['relacionados']}
        self.assertEqual(relacionados['Despliegues'], (1, f'{lista}?sobre={self.iis.pk}'))
        r = self.abre(f'{lista}?sobre={self.iis.pk}')
        self.assertEqual(list(r.context['table'].data), [d.despliegue])
        self.assertContains(r, 'Sobre: IIS 10.0')
        self.assertContains(r, f'<a href="{self.iis.get_absolute_url()}">IIS 10.0</a>', html=True)
        self.assertContains(r, f'{url_de(Despliegue, "nuevo")}?sobre={self.iis.pk}')

    def test_no_se_borra_un_software_sobre_el_que_corre_algo(self):
        d = self.d
        d.despliegue.sobre = self.iis
        d.despliegue.save()
        r = self.client.post(url_de(Software, 'borrar', self.iis.pk), follow=True)
        self.assertContains(r, 'No se puede borrar: lo usan Despliegue «WIKI en srv-web».')
        self.assertTrue(Software.objects.filter(pk=self.iis.pk).exists())
        # sin despliegues sobre él, sí
        d.despliegue.sobre = None
        d.despliegue.save()
        self.client.post(url_de(Software, 'borrar', self.iis.pk))
        self.assertFalse(Software.objects.filter(pk=self.iis.pk).exists())

    def test_historial(self):
        d = self.d
        d.despliegue.sobre = self.iis
        d.despliegue.save()
        self.assertEqual(eventos(d.despliegue)[0]['cambios'], [('Sobre', '—', 'IIS 10.0')])


class PuertoYClave(PruebaWeb):
    def test_puerto_de_1_a_65535(self):
        d = self.d
        for puerto in (1, 65535, None):
            Despliegue(aplicacion=d.portal, maquina=d.vm, puerto=puerto).full_clean()
        for puerto in (0, 65536, 70000):
            with self.subTest(puerto=puerto), self.assertRaises(ValidationError) as error:
                Despliegue(aplicacion=d.portal, maquina=d.vm, puerto=puerto).full_clean()
            self.assertIn('puerto', error.exception.message_dict)

    def test_clave_aplicacion_maquina_entorno_y_funcion_sin_mayusculas(self):
        d = self.d
        mensaje = 'Esa aplicación ya está en esa máquina con esa función y en ese entorno.'
        with self.assertRaises(ValidationError) as error:
            Despliegue(aplicacion=d.wiki, maquina=d.vm, funcion='FRONTAL WEB').full_clean()
        self.assertEqual(error.exception.messages, [mensaje])
        d.despliegue.full_clean()                                   # la misma no choca consigo misma
        Despliegue(aplicacion=d.wiki, maquina=d.vm, funcion='Backend').full_clean()
        Despliegue(aplicacion=d.wiki, maquina=d.vm, funcion='Frontal web', entorno=Entorno.PRUEBAS).full_clean()
        r = self.client.post(url_de(Despliegue, 'nuevo'), {'aplicacion': d.wiki.pk, 'maquina': d.vm.pk,
                                                           'entorno': 'produccion', 'funcion': 'frontal web'})
        self.assertContains(r, mensaje)
        with self.assertRaises(IntegrityError), transaction.atomic():
            Despliegue.objects.create(aplicacion=d.wiki, maquina=d.vm, funcion='frontal web')   # ni la base


class PlantillaDespliegues(PruebaWeb):
    def comprueba(self, hojas):
        fichero = SimpleUploadedFile('despliegues.xlsx', excel_con(hojas), content_type=TIPO_XLSX)
        r = self.client.post(reverse('importacion:subir'), {'fichero': fichero})
        self.assertEqual(r.status_code, 302, r.content.decode()[:3000] if r.status_code != 302 else '')
        return Importacion.objects.order_by('-pk').first(), self.abre(r['Location']).context['analisis']

    def filas(self, analisis, hoja):
        return next(h for h in analisis.hojas if h.titulo == hoja).filas

    def importa(self, importacion):
        huella = self.abre(importacion.get_absolute_url()).context['huella']
        self.client.post(reverse('importacion:importar', args=[importacion.pk]), {'huella': huella})
        importacion.refresh_from_db()
        return importacion.resultado

    def test_columnas_y_orden(self):
        p = POR_CLAVE['despliegues']
        self.assertEqual((p.hoja, p.modelo, p.formulario), ('Despliegues', 'aplicaciones.Despliegue', None))
        titulos = [c.titulo for c in p.columnas]
        for titulo in ('Aplicación', 'Máquina', 'Entorno', 'Función', 'Sobre', 'Puerto', 'Notas', 'Comentarios'):
            self.assertIn(titulo, titulos)
        self.assertEqual([c.titulo for c in p.columnas if c.obligatoria], ['Aplicación', 'Máquina'])
        self.assertEqual(valores_de_lista(columna('Entorno').lista),
                         ['Producción', 'Preproducción', 'Pruebas', 'Desarrollo', 'Formación'])
        self.assertTrue(columna('Sobre').abierta)
        self.assertIn('Tomcat 9.0.85', valores_de_lista(columna('Sobre').lista))
        # después de las aplicaciones, de todas las máquinas y del catálogo del software
        claves = orden()
        for antes in ('aplicaciones', 'software', *(c for c in claves if c.startswith('categoria-'))):
            self.assertLess(claves.index(antes), claves.index('despliegues'), antes)

    def test_filas_nuevas_ya_estan_y_errores(self):
        d = self.d
        importacion, analisis = self.comprueba({'Despliegues': [
            ['Aplicación *', 'Máquina *', 'Entorno', 'Función', 'Sobre', 'Puerto', 'Notas'],
            ['WIKI', 'esxi01', '', 'Base de datos', 'tomcat 9.0.85', 5432, 'Réplica'],
            ['wiki', 'SRV-WEB', '', 'frontal WEB', '', 443, ''],
            ['WIKI', 'srv-web', 'Pruebas', 'Frontal web', '', '', ''],
            ['NO EXISTE', 'srv-nada', 'Laboratorio', '', 'Oracle 19', 70000, ''],
            ['WIKI', 'esxi01', 'Producción', 'base de datos', '', '', ''],
        ]})
        nueva, ya, pruebas, mala, repetida = self.filas(analisis, 'Despliegues')
        self.assertEqual([f.estado for f in (nueva, ya, pruebas, mala, repetida)],
                         ['nueva', 'existe', 'nueva', 'error', 'error'])
        self.assertEqual((nueva.errores, nueva.avisos), ([], []))
        self.assertEqual((ya.existente, ya.por), (d.despliegue, 'la misma aplicación, máquina, entorno y función'))
        errores = ' | '.join(mala.errores)
        for texto in ('Aplicación: no hay ninguna aplicación que se llame «NO EXISTE»',
                      'Máquina: no hay ninguna máquina que se llame «srv-nada»',
                      'Entorno: «Laboratorio» no es ninguno de estos: Producción, Preproducción, Pruebas, Desarrollo, '
                      'Formación',
                      'Sobre: no está en el catálogo el software «Oracle 19» (Aplicaciones → Software)',
                      'Puerto: tiene que estar entre 1 y 65535'):
            self.assertIn(texto, errores)
        self.assertIn('Repetida en el fichero', ' '.join(repetida.errores))
        # la fila que ya está lleva el objeto entero y lo que se busca al crear (para «Altas y cambios»)
        self.assertEqual((ya.datos['aplicacion'], ya.datos['maquina'], ya.datos['sobre']), (d.wiki, d.vm, None))
        self.assertEqual((ya.datos['objeto'].pk, ya.datos['objeto'].funcion, ya.datos['objeto'].puerto),
                         (None, 'frontal WEB', 443))

        self.assertEqual(self.importa(importacion)['creadas'], 2)
        bd = Despliegue.objects.get(aplicacion=d.wiki, maquina=d.esxi)
        self.assertEqual((bd.entorno, bd.funcion, bd.sobre, bd.puerto, bd.notas),
                         (Entorno.PRODUCCION, 'Base de datos', d.tomcat, 5432, 'Réplica'))
        self.assertTrue(Despliegue.objects.filter(aplicacion=d.wiki, maquina=d.vm, entorno=Entorno.PRUEBAS).exists())

    def test_lo_que_crean_otras_hojas_del_mismo_fichero(self):
        importacion, analisis = self.comprueba({
            'Aplicaciones': [['Nombre *'], ['Nueva App']],
            'Servidor': [['Nombre *'], ['srv-nuevo']],
            'Software': [['Nombre *', 'Versión'], ['IIS', '10.0']],
            'Despliegues': [['Aplicación *', 'Máquina *', 'Función', 'Sobre'],
                            ['NUEVA APP', 'SRV-NUEVO', 'Backend', 'iis 10.0']],
        })
        fila, = self.filas(analisis, 'Despliegues')
        self.assertEqual((fila.estado, fila.errores, fila.avisos), ('nueva', [], []))
        self.assertEqual(fila.datos['sobre'], SoftwareNuevo('IIS', '10.0', de_la_hoja=True))
        self.assertEqual(self.importa(importacion)['creadas'], 4)
        d = Despliegue.objects.get(aplicacion__nombre='Nueva App')
        self.assertEqual((d.maquina.nombre, d.funcion, str(d.sobre)), ('srv-nuevo', 'Backend', 'IIS 10.0'))

    def test_sobre_ambiguo(self):
        Software.objects.create(nombre='Tomcat 9.0.85')            # se escribe igual que «Tomcat» «9.0.85»
        _, analisis = self.comprueba({'Despliegues': [['Aplicación *', 'Máquina *', 'Sobre'],
                                                      ['WIKI', 'esxi01', 'Tomcat 9.0.85']]})
        fila, = self.filas(analisis, 'Despliegues')
        self.assertEqual(fila.errores, ['Sobre: hay varios software que se escriben «Tomcat 9.0.85»'])

    def test_permisos(self):
        """«Uso diario» crea, cambia y borra despliegues y ve el catálogo del software (para elegir «Sobre»), sin
        cambiarlo; «Solo lectura» solo los ve."""
        diario = self.usuario_con_grupo('Uso diario')
        for permiso in ('add', 'change', 'delete', 'view'):
            self.assertTrue(diario.has_perm(f'aplicaciones.{permiso}_despliegue'), permiso)
        self.assertTrue(diario.has_perm('aplicaciones.view_software'))
        self.assertFalse(diario.has_perm('aplicaciones.change_software'))
        lectura = get_user_model().objects.create_user('lectura', '', None)
        lectura.groups.add(Group.objects.get(name='Solo lectura'))
        self.assertTrue(lectura.has_perm('aplicaciones.view_despliegue'))
        self.assertFalse(lectura.has_perm('aplicaciones.add_despliegue'))


class DesplegadaEnSoloAnade(PruebaWeb):
    """La columna «Desplegada en» de la plantilla «Aplicaciones»: completa() se llama aquí a mano (el motor que la
    llama para las filas que ya están es importacion/proceso.py)."""

    def analiza(self, hojas):
        return Analisis(excel_con(hojas), self.admin)

    def test_anade_en_produccion_sin_funcion_y_nunca_quita(self):
        d = self.d
        otra = Maquina.objects.create(nombre='srv-otra', tipo='virtual')
        Despliegue.objects.create(aplicacion=d.wiki, maquina=otra, funcion='Backend')
        analisis = self.analiza({'Aplicaciones': [['Nombre *', 'Desplegada en'], ['WIKI', 'srv-web, ESXI01']]})
        hoja, = analisis.hojas
        fila, = hoja.filas
        self.assertEqual(fila.estado, 'existe')
        creados = hoja.regla.completa(d.wiki, fila.datos)
        self.assertEqual([(x.maquina, x.entorno, x.funcion) for x in creados], [(d.esxi, Entorno.PRODUCCION, '')])
        # la de srv-web sigue como estaba y la de srv-otra no se quita
        self.assertEqual(set(d.wiki.despliegues.values_list('maquina__nombre', 'funcion')),
                         {('srv-web', 'Frontal web'), ('esxi01', ''), ('srv-otra', 'Backend')})
        self.assertEqual(hoja.regla.completa(d.wiki, fila.datos), [])        # otra vez: nada

    def test_filas_nuevas_igual_y_sin_repetir_lo_de_la_hoja_despliegues(self):
        d = self.d
        r = self.client.post(reverse('importacion:subir'), {'fichero': SimpleUploadedFile(
            'aplicaciones.xlsx', excel_con({
                'Aplicaciones': [['Nombre *', 'Desplegada en'], ['NUEVA', 'srv-web'], ['OTRA', 'srv-web, esxi01']],
                'Despliegues': [['Aplicación *', 'Máquina *', 'Entorno', 'Función'],
                                ['otra', 'SRV-WEB', 'Pruebas', 'Frontal web']]}), content_type=TIPO_XLSX)})
        importacion = Importacion.objects.order_by('-pk').first()
        analisis = self.abre(r['Location']).context['analisis']
        self.assertEqual([f.estado for h in analisis.hojas for f in h.filas], ['nueva', 'nueva', 'nueva'])
        huella = self.abre(importacion.get_absolute_url()).context['huella']
        self.client.post(reverse('importacion:importar', args=[importacion.pk]), {'huella': huella})
        importacion.refresh_from_db()
        self.assertEqual((importacion.resultado['creadas'], importacion.resultado['errores']), (3, 0))
        nueva = Aplicacion.objects.get(nombre='NUEVA')
        self.assertEqual(list(nueva.despliegues.values_list('maquina__nombre', 'entorno', 'funcion')),
                         [('srv-web', Entorno.PRODUCCION, '')])                 # ya no «Otro»
        # la de srv-web la pone la hoja «Despliegues», con su entorno y su función: «Desplegada en» no la repite
        self.assertEqual(set(Aplicacion.objects.get(nombre='OTRA').despliegues.values_list(
            'maquina__nombre', 'entorno', 'funcion')),
            {('srv-web', Entorno.PRUEBAS, 'Frontal web'), ('esxi01', Entorno.PRODUCCION, '')})
        self.assertFalse(d.vm.despliegues.filter(funcion='Otro').exists())


class Rendimiento(ConsultasFijas):
    def crea(self, desde, cuantas):
        d = self.d
        for i in range(desde, desde + cuantas):
            app = Aplicacion.objects.create(nombre=f'APP{i}')
            sobre = Software.objects.create(nombre='Tomcat', version=f'9.0.{i}')
            Despliegue.objects.create(aplicacion=app, maquina=d.vm, entorno=Entorno.PRUEBAS, funcion=f'Función {i}',
                                      sobre=sobre, puerto=8000 + i)

    def test_lista_exportar_y_formulario(self):
        lista = reverse('aplicaciones:despliegue_lista')
        self.no_crecen([lista, f'{lista}?entorno=pruebas', f'{lista}?sort=sobre',
                        reverse('aplicaciones:despliegue_exportar') + '?formato=csv', url_de(Despliegue, 'nuevo')],
                       self.crea)
