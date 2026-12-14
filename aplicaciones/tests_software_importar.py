"""
Pruebas de la importación del software: el catálogo (con el fabricante que se crea si falta y la licencia que lo
cubre) y el software de cada máquina (lo que no está en el catálogo se crea, con aviso), también las dos hojas en
un mismo Excel, y que lo exportado se vuelve a importar como «ya está».
"""
from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group
from django.core.files.uploadedfile import SimpleUploadedFile
from django.urls import reverse
from django.utils import timezone

from importacion.models import Importacion
from importacion.plantillas import por_clave
from importacion.tests import excel_con
from importacion.vistas import TIPO_XLSX
from maquinas.models import Fabricante
from nucleo.ficha import url_de
from nucleo.pruebas import PruebaWeb

from .models import Software, SoftwareInstalado


class ConImportar(PruebaWeb):
    """Subir un fichero, revisarlo e importarlo (sin pruebas propias: también la usan las de otros módulos)."""

    def revisa(self, contenido, nombre='datos.csv', plantilla=''):
        """Sube un fichero y lo revisa: (importación, [filas revisadas], respuesta)."""
        tipo = TIPO_XLSX if nombre.endswith('.xlsx') else 'text/csv'
        datos = {'fichero': SimpleUploadedFile(nombre, contenido, content_type=tipo)}
        if plantilla:
            datos['plantilla'] = plantilla
        r = self.client.post(reverse('importacion:subir'), datos)
        self.assertEqual(r.status_code, 302, r.content.decode()[:2000] if r.status_code != 302 else '')
        importacion = Importacion.objects.order_by('-pk').first()
        respuesta = self.abre(r['Location'])
        return importacion, [f for h in respuesta.context['analisis'].hojas for f in h.filas], respuesta

    def importa(self, importacion, respuesta):
        self.client.post(reverse('importacion:importar', args=[importacion.pk]), {'huella': respuesta.context['huella']})
        importacion.refresh_from_db()
        return importacion.resultado

    def csv(self, texto, plantilla):
        return self.revisa(texto.encode('utf-8-sig'), plantilla=plantilla)


class Importar(ConImportar):
    def test_plantillas(self):
        software, instalado = por_clave('software'), por_clave('software-instalado')
        self.assertEqual((software.hoja, software.seccion, software.menu), ('Software', 'Aplicaciones', 'Software'))
        self.assertEqual([c.titulo for c in software.columnas],
                         ['Nombre', 'Versión', 'Fabricante', 'Fin de soporte', 'Licencia', 'Etiquetas', 'Comentarios'])
        self.assertEqual([(c.titulo, c.obligatoria) for c in instalado.columnas],
                         [('Máquina', True), ('Software', True), ('Versión', False), ('Desde', False),
                          ('Comentarios', False)])
        self.assertEqual((instalado.seccion, instalado.menu), ('Todo el inventario', ''))
        # el botón «Importar» de cada lista lleva la suya
        r = self.abre(url_de(SoftwareInstalado, 'lista'))
        self.assertEqual(r.context['importar'].clave, 'software-instalado')

    def test_catalogo(self):
        importacion, filas, r = self.csv(
            'Nombre *;Versión;Fabricante;Fin de soporte;Licencia;Etiquetas\r\n'
            'PostgreSQL;16;PostgreSQL Global Development Group;09/11/2028;;Informática\r\n'
            'tomcat;9.0.85;;;;\r\n'                                    # ya está (sin distinguir mayúsculas)
            'Visio;2021;;;Visio 2021;\r\n'
            'Office;2019;;;Office 2019;\r\n'                          # esa licencia no existe
            'PostgreSQL;16;;;;\r\n', 'software')                      # repetida en el fichero
        self.assertEqual([f.estado for f in filas], ['nueva', 'existe', 'nueva', 'error', 'error'])
        self.assertIn('Se creará el fabricante «PostgreSQL Global Development Group».', filas[0].avisos)
        self.assertIn('Licencia: no existe la licencia «Office 2019» (Licencias)', filas[3].errores)
        self.assertTrue(any('Repetida en el fichero' in e for e in filas[4].errores))
        self.assertEqual(self.importa(importacion, r)['creadas'], 2)
        postgres = Software.objects.get(nombre='PostgreSQL')
        self.assertEqual((str(postgres), postgres.fabricante.nombre, f'{postgres.fin_soporte:%d/%m/%Y}',
                          [e.nombre for e in postgres.etiquetas.all()]),
                         ('PostgreSQL 16', 'PostgreSQL Global Development Group', '09/11/2028', ['Informática']))
        self.assertEqual(Software.objects.get(nombre='Visio').licencia, self.d.licencia_perpetua)

    def test_software_de_cada_maquina(self):
        importacion, filas, r = self.csv(
            'Máquina *;Software *;Versión;Desde\r\n'
            'srv-web;Tomcat;9.0.85;\r\n'                               # ya está
            'srv-web;Nginx;1.26;01/02/2026\r\n'                       # no está en el catálogo: se crea
            'esxi01;nginx;1.26;\r\n'                                  # el mismo, en otra máquina
            'srv-nada;Tomcat;9.0.85;\r\n', 'software-instalado')     # esa máquina no existe
        self.assertEqual([f.estado for f in filas], ['existe', 'nueva', 'nueva', 'error'])
        self.assertIn('Se creará el software «Nginx 1.26» en el catálogo.', filas[1].avisos)
        self.assertIn('Máquina: no hay ninguna máquina que se llame «srv-nada»', filas[3].errores)
        self.assertEqual(self.importa(importacion, r)['creadas'], 2)
        nginx = Software.objects.get(nombre__iexact='nginx')
        instalados = {i.maquina.nombre: i for i in nginx.instalaciones.select_related('maquina')}
        self.assertEqual(set(instalados), {'srv-web', 'esxi01'})
        self.assertEqual((instalados['srv-web'].origen, f'{instalados["srv-web"].desde:%d/%m/%Y}'),
                         ('importacion', '01/02/2026'))
        self.assertEqual(instalados['esxi01'].desde, timezone.localdate())          # vacía: hoy

    def test_las_dos_hojas_en_un_excel(self):
        contenido = excel_con({
            'Software instalado': [['Máquina *', 'Software *', 'Versión'], ['srv-web', 'Redis', '7.2']],
            'Software': [['Nombre *', 'Versión', 'Fabricante'], ['Redis', '7.2', 'Redis Ejemplo']],
        })
        importacion, filas, r = self.revisa(contenido, nombre='inventario.xlsx')
        self.assertEqual([h.titulo for h in r.context['analisis'].hojas], ['Software', 'Software instalado'])
        self.assertEqual([f.estado for f in filas], ['nueva', 'nueva'])
        self.assertFalse(any('Se creará el software' in a for a in filas[1].avisos))   # lo crea la otra hoja
        self.assertEqual(self.importa(importacion, r)['creadas'], 2)
        redis = Software.objects.get(nombre='Redis')
        self.assertEqual((redis.fabricante.nombre, [i.maquina.nombre for i in redis.instalaciones.all()]),
                         ('Redis Ejemplo', ['srv-web']))

    def test_lo_exportado_se_vuelve_a_importar(self):
        apache = Fabricante.objects.create(nombre='Apache')
        Software.objects.filter(pk=self.d.tomcat.pk).update(fabricante=apache)
        for lista, plantilla in ((url_de(SoftwareInstalado, 'exportar'), 'software-instalado'),
                                 (url_de(Software, 'exportar'), 'software')):
            with self.subTest(plantilla):
                texto = self.abre(lista + '?formato=csv').content.decode('utf-8-sig')
                if plantilla == 'software-instalado':
                    cabecera, fila = texto.splitlines()[:2]
                    id_, fila = fila.split(';', 1)                   # delante, el ID de la fila (importacion)
                    # y detrás, lo que solo se exporta: cómo llegó y cuándo lo vio la lectura SNMP
                    self.assertEqual((cabecera, fila),
                                     ('ID;Máquina *;Software *;Versión;Desde;Comentarios;Origen;Última vez visto',
                                      f'srv-web;Tomcat;9.0.85;{timezone.localdate():%d/%m/%Y};;A mano;'))
                    self.assertTrue(id_.startswith('softwareinstalado-'), id_)
                _, filas, _ = self.csv(texto, plantilla)
                self.assertEqual([f.estado for f in filas], ['existe'])

    def test_sin_permiso_para_el_catalogo_no_lo_crea(self):
        usuario = get_user_model().objects.create_user('importa', '', None, is_staff=True)
        self.usuario_con_grupo('Uso diario')
        usuario.groups.add(Group.objects.get(name='Uso diario'))
        self.client.force_login(usuario)
        importacion, filas, r = self.csv('Máquina *;Software *;Versión\r\nsrv-web;Nginx;1.26\r\n'
                                         'esxi01;Tomcat;9.0.85\r\n', 'software-instalado')
        self.assertEqual([f.estado for f in filas], ['error', 'nueva'])
        self.assertIn('No tienes permiso para crear el software «Nginx 1.26».', filas[0].errores)
        self.assertEqual(self.importa(importacion, r)['creadas'], 1)
        self.assertFalse(Software.objects.filter(nombre='Nginx').exists())
