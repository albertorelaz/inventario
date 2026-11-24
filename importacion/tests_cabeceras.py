"""
Pruebas de las cabeceras:
- una cabecera que no es de la plantilla bloquea su hoja hasta marcarla «Ignorar» en la revisión (se guarda en la
  importación y entra en la huella); los títulos antiguos (Columna.alias, con su conversión) y el nombre del campo se
  leen como el título, y la revisión lo dice; la columna «Errores» del Excel de errores y las que solo salen al
  exportar se reconocen y no se leen;
- lo que dice el modelo: SOLO_EXPORTACION (columnas que añade la exportación), NO_SE_IMPORTA (sin plantilla ni botón
  Importar) y HOJAS_ANTES (los nombres que tuvo la hoja de su plantilla automática), con mock.patch.object;
- «Usa VRF»: sin él, ninguna plantilla, exportación ni Léeme lleva columna VRF ni sale la plantilla VRF; con él,
  sí, y vacía = la tabla global (Segmentos, Rangos y Direcciones IP; también los puertos abiertos y el resultado de
  escaneo).
Todo con datos inventados.
"""
import io
from unittest import mock

from django.db import connection
from django.db.models import Count
from django.test.utils import CaptureQueriesContext
from django.urls import reverse
from openpyxl import load_workbook

from descubrimiento.models import EquipoDescubierto
from nucleo.ficha import url_de
from nucleo.models import Ajustes, Etiqueta, Nota
from red.models import VRF, DireccionIP, PuertoAbierto, Rango, Segmento
from ubicaciones.models import Sede, Ubicacion

from . import excel, lectura, proceso, tests_cambios
from .models import Importacion
from .permisos import importables
from .plantillas import Alias, Columna, Plantilla, por_clave, todas
from .tests import excel_con


class CabecerasDesconocidas(tests_cambios.Cambios):
    HOJA = {'Sedes': [['Nombre *', 'Color favorito', 'Comentarios'], ['Sede norte', 'azul', 'Nueva']]}

    def test_bloquea_hasta_ignorarla(self):
        importacion, analisis = self.sube(self.HOJA, cambios=False)
        fila, = self.filas(analisis)
        self.assertEqual((fila.estado, fila.errores), ('error', [
            'La hoja tiene columnas que no son de la plantilla («Color favorito»): márcalas «Ignorar» en la revisión '
            'o corrígelas en el fichero.']))
        self.assertEqual([h.titulo for h in analisis.bloqueadas], ['Sedes'])
        r = self.abre(importacion.get_absolute_url())
        self.assertContains(r, 'La hoja «Sedes» tiene columnas que no son de la plantilla')
        self.assertContains(r, 'name="ignorar" value="Color favorito"')
        huella = r.context['huella']
        # se marca «Ignorar»: se guarda en la importación y la hoja ya se puede importar, sin leer esa columna
        r = self.client.post(reverse('importacion:ignorar', args=[importacion.pk]),
                             {'hoja': 'Sedes', 'ignorar': ['Color favorito']})
        self.assertRedirects(r, importacion.get_absolute_url())
        importacion.refresh_from_db()
        self.assertEqual(importacion.ignoradas, {'Sedes': ['Color favorito']})
        r = self.abre(importacion.get_absolute_url())
        fila, = self.filas(r.context['analisis'])
        self.assertEqual((fila.estado, r.context['analisis'].bloqueadas), ('nueva', []))
        self.assertContains(r, 'marcadas «Ignorar»: no se leen')
        self.assertNotEqual(r.context['huella'], huella)
        # con la huella de antes no se importa: hay que volver a revisar
        self.client.post(reverse('importacion:importar', args=[importacion.pk]), {'huella': huella})
        self.assertFalse(Sede.objects.filter(nombre='Sede norte').exists())
        self.assertEqual(self.importa(importacion)['creadas'], 1)
        self.assertEqual(Sede.objects.get(nombre='Sede norte').comentarios, 'Nueva')

    def test_desmarcarla_vuelve_a_bloquear(self):
        importacion, _ = self.sube(self.HOJA)
        url = reverse('importacion:ignorar', args=[importacion.pk])
        self.client.post(url, {'hoja': 'Sedes', 'ignorar': ['Color favorito']})
        self.client.post(url, {'hoja': 'Sedes'})                               # sin ninguna marcada
        importacion.refresh_from_db()
        self.assertEqual(importacion.ignoradas, {})
        self.assertEqual(self.filas(self.abre(importacion.get_absolute_url()).context['analisis'])[0].estado, 'error')

    def test_la_huella_cambia_con_lo_ignorado(self):
        contenido = excel_con(self.HOJA)
        sin = proceso.Analisis(contenido)
        con = proceso.Analisis(contenido, ignoradas={'Sedes': ['color FAVORITO']})       # sin mirar mayúsculas
        self.assertNotEqual(sin.huella(), con.huella())
        self.assertEqual(self.filas(con)[0].estado, 'nueva')
        self.assertEqual(proceso.Analisis(contenido, ignoradas={'Otra hoja': ['Color favorito']}).huella(), sin.huella())

    def test_una_columna_repetida_tambien_bloquea(self):
        _, analisis = self.sube({'Sedes': [['Nombre *', 'Comentarios', 'comentarios'], ['Sede norte', 'a', 'b']]})
        hoja = analisis.hojas[0]
        self.assertEqual((hoja.hoja.sobran, self.filas(analisis)[0].estado), (['comentarios'], 'error'))

    def test_no_son_desconocidas_las_del_excel_de_errores(self):
        importacion, _ = self.sube({'Sedes': [['Nombre *', 'Estado'], ['Sede norte', 'Inventado']]})
        errores = self.abre(reverse('importacion:errores', args=[importacion.pk])).content
        hoja = load_workbook(io.BytesIO(errores))['Sedes']
        self.assertEqual([c.value for c in hoja[1]], ['Nombre *', 'Estado', 'Errores'])
        hoja['B2'] = 'Activa'                                   # corregida, con su columna «Errores»
        salida = io.BytesIO()
        hoja.parent.save(salida)
        analisis = proceso.Analisis(salida.getvalue())
        h, = analisis.hojas
        self.assertEqual((h.hoja.sobran, h.hoja.no_se_leen, h.filas[0].estado), ([], ['Errores'], 'nueva'))


class Alias_(tests_cambios.Cambios):
    def test_el_nombre_del_campo_se_lee_como_el_titulo(self):
        importacion, analisis = self.sube({'Sedes': [['nombre', 'DIRECCION', 'Comentarios'],
                                                     ['Sede norte', 'Calle del Ejemplo 3', '']]})
        h, = analisis.hojas
        self.assertEqual((h.hoja.sobran, h.hoja.alias), ([], [('DIRECCION', 'Dirección postal')]))
        self.assertContains(self.abre(importacion.get_absolute_url()), '«DIRECCION» como «Dirección postal»')
        self.importa(importacion)
        self.assertEqual(Sede.objects.get(nombre='Sede norte').direccion, 'Calle del Ejemplo 3')

    def test_un_titulo_antiguo_con_su_conversion(self):
        def de_mb(valor):
            return str(int(valor) // 1024) if str(valor).isdigit() else valor
        p = Plantilla('prueba', 'Prueba', 'Pruebas', 'Pruebas', 'maquinas.Maquina', '', (
            Columna('Nombre', 'nombre', '', 'Texto', 'PC-1', obligatoria=True),
            Columna('Memoria (GB)', 'memoria_gb', '', 'Número', '8', alias=('RAM', Alias('Memoria (MB)', de_mb))),
            Columna('Comentarios', 'comentarios', '', 'Texto', '')))
        for cabecera, valor, leido in (('Memoria (MB)', 8192, '8'), ('RAM', '16', '16'), ('memoria_gb', '4', '4'),
                                       ('Memoria (MB)', '(borrar)', None), ('Memoria (MB)', 'mucha', 'mucha')):
            with self.subTest(cabecera=cabecera, valor=valor):
                hoja = lectura._filas('Prueba', p, ['ID', 'Nombre', cabecera], [['', 'PC-1', valor]])
                self.assertEqual((hoja.sobran, hoja.alias), ([], [(cabecera, 'Memoria (GB)')]))
                self.assertEqual(hoja.filas[0].datos['memoria_gb'], leido)
        # el título de una columna gana al nombre del campo o al título antiguo de otra
        p = Plantilla('prueba', 'Prueba', 'Pruebas', 'Pruebas', 'maquinas.Maquina', '', (
            Columna('Nombre', 'nombre', '', 'Texto', ''), Columna('Antes', 'otro', '', 'Texto', '', alias=('Nombre',))))
        hoja = lectura._filas('Prueba', p, ['Nombre', 'Antes'], [['a', 'b']])
        self.assertEqual((hoja.filas[0].datos, hoja.alias), ({'nombre': 'a', 'otro': 'b'}, []))


class LoQueDiceElModelo(tests_cambios.Cambios):
    def test_solo_exportacion(self):
        Ubicacion.objects.create(sede=self.d.sede, nombre='Almacén')
        for n in range(5):
            Sede.objects.create(nombre=f'Sede {n}')
        para_exportar = classmethod(lambda cls, qs: qs.annotate(num_ubicaciones=Count('ubicaciones')))
        with (mock.patch.object(Sede, 'SOLO_EXPORTACION', [('Nº de ubicaciones', 'num_ubicaciones')], create=True),
              mock.patch.object(Sede, 'para_exportar', para_exportar, create=True)):
            with CaptureQueriesContext(connection) as consultas:
                r = self.abre(reverse('ubicaciones:sede_exportar') + '?formato=xlsx')
            hoja = load_workbook(io.BytesIO(r.content))['Sedes']
            cabeceras = [c.value for c in hoja[1]]
            self.assertEqual(cabeceras[-1], 'Nº de ubicaciones')             # detrás de las de la plantilla
            self.assertIn('Solo sale al exportar', hoja.cell(1, len(cabeceras)).comment.text)
            filas = {f[cabeceras.index('Nombre *')]: f[-1] for f in hoja.iter_rows(min_row=2, values_only=True)}
            self.assertEqual((filas['Sede central'], filas['Sede 0']), (2, 0))
            # sin una consulta por fila
            self.assertLess(sum('ubicaciones_ubicacion' in q['sql'] for q in consultas.captured_queries), 3)
            # al volver a importarla, se reconoce y no se lee
            importacion, analisis = self.sube_libro(r.content)
            h, = analisis.hojas
            self.assertEqual((h.hoja.sobran, h.hoja.no_se_leen), ([], ['Nº de ubicaciones']))
            self.assertEqual({f.estado for f in h.filas}, {'existe'})
            self.assertContains(self.abre(importacion.get_absolute_url()), 'Se reconocen y no se leen')
        # y sin para_exportar, atributo a atributo
        with mock.patch.object(Sede, 'SOLO_EXPORTACION', [('Texto', '__str__')], create=True):
            texto = self.abre(reverse('ubicaciones:sede_exportar') + '?formato=csv').content.decode('utf-8-sig')
            self.assertTrue(texto.splitlines()[0].endswith(';Texto'))
            self.assertIn(';Sede central\r\n', texto)

    def test_no_se_importa(self):
        self.assertFalse({'nucleo.Nota', 'nucleo.Ajustes', 'importacion.Importacion'} & importables())
        self.assertTrue(Nota.NO_SE_IMPORTA and Ajustes.NO_SE_IMPORTA and Importacion.NO_SE_IMPORTA)
        lista = url_de(Etiqueta, 'lista')
        self.assertTrue(self.abre(lista).context.get('puede_importar'))
        with mock.patch.object(Etiqueta, 'NO_SE_IMPORTA', True, create=True):
            self.assertIsNone(por_clave('etiquetas'))
            self.assertNotIn('nucleo.Etiqueta', importables())
            self.assertFalse(self.abre(lista).context.get('puede_importar'))      # sin botón Importar
            self.abre(reverse('importacion:plantilla', args=['etiquetas']), 404)
            self.assertNotIn('Hoja «Etiquetas»', self.abre(reverse('importacion:inicio')).content.decode())
            # se exporta igual, con las columnas de su plantilla automática
            texto = self.abre(url_de(Etiqueta, 'exportar') + '?formato=csv').content.decode('utf-8-sig')
            self.assertTrue(texto.startswith('ID;Nombre *;'), texto[:80])
            # y una hoja que se llame como ella no es de ninguna plantilla
            _, analisis = self.sube({'Etiquetas': [['Nombre *'], ['Nueva']], 'Sedes': [['Nombre *'], ['Sede norte']]})
            self.assertEqual(analisis.otras, ['Etiquetas'])

    def test_hojas_antes(self):
        with mock.patch.object(Etiqueta, 'HOJAS_ANTES', ('Marcas de color',), create=True):
            self.assertEqual(por_clave('etiquetas').antes, ('Marcas de color',))
            importacion, analisis = self.sube({'Marcas de color': [['Nombre *'], ['Préstamo nuevo']]})
            self.assertEqual([(h.titulo, h.plantilla.clave) for h in analisis.hojas],
                             [('Marcas de color', 'etiquetas')])
            self.importa(importacion)
        self.assertTrue(Etiqueta.objects.filter(nombre='Préstamo nuevo').exists())
        self.assertEqual(por_clave('etiquetas').antes, ())

    def sube_libro(self, contenido):
        from django.core.files.uploadedfile import SimpleUploadedFile

        from .vistas import TIPO_XLSX
        r = self.client.post(reverse('importacion:subir'), {
            'fichero': SimpleUploadedFile('sedes.xlsx', contenido, content_type=TIPO_XLSX)})
        return Importacion.objects.order_by('-pk').first(), self.abre(r['Location']).context['analisis']


class UsaVRF(tests_cambios.Cambios):
    PLANTILLAS = ('segmentos', 'rangos-de-ips', 'direcciones-ip', 'puertos-abiertos', 'resultado-de-escaneo')

    def vrf(self, si):
        Ajustes.objects.update_or_create(pk=1, defaults={'usa_vrf': si})

    def titulos(self, clave):
        return [c.titulo for c in por_clave(clave).en_fichero]

    def test_sin_usa_vrf(self):
        self.vrf(False)
        for clave in self.PLANTILLAS:
            with self.subTest(clave):
                self.assertNotIn('VRF', self.titulos(clave))
                hoja = load_workbook(io.BytesIO(self.abre(reverse('importacion:plantilla', args=[clave])).content))
                self.assertNotIn('VRF', [c.value for c in hoja[por_clave(clave).hoja][1]])
                self.assertNotIn('vrf', [c.value for c in hoja['Listas'][1]])
        self.assertNotIn('vrf', [p.clave for p in todas()])
        self.assertNotIn('objetos:red.VRF', excel.listas(todas()))
        libro = load_workbook(io.BytesIO(self.abre(reverse('importacion:plantillas')).content))
        self.assertNotIn('VRF', libro.sheetnames)
        leeme = [c.value for fila in libro['Léeme'].iter_rows() for c in fila]
        self.assertNotIn('VRF', leeme)
        for modelo in (Segmento, Rango, DireccionIP, PuertoAbierto, EquipoDescubierto):
            with self.subTest(modelo=modelo._meta.label):
                texto = self.abre(url_de(modelo, 'exportar') + '?formato=csv').content.decode('utf-8-sig')
                self.assertNotIn('VRF', texto.splitlines()[0].split(';'))
        # una columna VRF es una que no es de la plantilla; sin ella, la IP es la de la tabla global
        _, analisis = self.sube({'Direcciones IP': [['Dirección *', 'VRF'], ['10.20.0.171', 'Gestión']]})
        self.assertEqual(analisis.hojas[0].hoja.sobran, ['VRF'])
        _, analisis = self.sube({'Direcciones IP': [['Dirección *', 'Descripción'], ['10.20.0.171', '']]},
                                cambios=False)
        self.assertEqual(self.filas(analisis)[0].existente, self.d.ip_pc)

    def test_con_usa_vrf(self):
        self.vrf(True)
        for clave in self.PLANTILLAS:
            with self.subTest(clave):
                self.assertIn('VRF', self.titulos(clave))
        self.assertIn('vrf', [p.clave for p in todas()])
        wb = load_workbook(io.BytesIO(self.abre(reverse('importacion:plantilla', args=['segmentos'])).content))
        self.assertIn('Gestión', [c.value for fila in wb['Listas'].iter_rows() for c in fila])
        for modelo in (Segmento, Rango, DireccionIP, PuertoAbierto, EquipoDescubierto):
            with self.subTest(modelo=modelo._meta.label):
                texto = self.abre(url_de(modelo, 'exportar') + '?formato=csv').content.decode('utf-8-sig')
                self.assertIn('VRF', texto.splitlines()[0].split(';'))
        # con la columna: la IP de su VRF; vacía, la de la tabla global
        _, analisis = self.sube({'Direcciones IP': [['Dirección *', 'VRF'], ['10.20.0.171', 'Gestión'],
                                                    ['10.20.0.145', '']]}, cambios=False)
        en_vrf, global_ = self.filas(analisis)
        self.assertEqual((en_vrf.existente, global_.existente), (self.d.ip_vrf, self.d.ip_vm))
        importacion, analisis = self.sube({'Segmentos': [['Red *', 'VRF', 'Descripción'],
                                                         ['10.20.0.0/23', 'Gestión', 'La de gestión'],
                                                         ['172.16.5.0/24', '', 'Global']]}, cambios=False)
        self.assertEqual([f.estado for f in self.filas(analisis)], ['nueva', 'nueva'])
        self.importa(importacion)
        self.assertEqual(Segmento.objects.get(red='10.20.0.0/23', vrf=self.d.vrf).descripcion, 'La de gestión')
        self.assertIsNone(Segmento.objects.get(red='172.16.5.0/24').vrf)
        # el rango, dentro del segmento de su VRF (el de la tabla global ya tiene el DHCP)
        importacion, analisis = self.sube({'Rangos de IPs': [
            ['Primera dirección *', 'Última dirección *', 'VRF', 'Uso *'],
            ['10.20.1.241', '10.20.1.254', 'Gestión', 'DHCP dinámico'], ['10.20.1.241', '10.20.1.254', '', '']]},
            cambios=False)
        nuevo, ya = self.filas(analisis)
        self.assertEqual((nuevo.estado, ya.estado, ya.existente), ('nueva', 'existe', self.d.dhcp), nuevo.errores)
        self.importa(importacion)
        self.assertEqual(Rango.objects.get(vrf=self.d.vrf).uso, 'dhcp')
        self.assertEqual(VRF.objects.count(), 1)
