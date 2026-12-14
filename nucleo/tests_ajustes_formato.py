"""
Ajustes de formato y plazos: los campos nuevos con sus valores por defecto y
su validación, su sitio en la página y en la configuración (JSON), la fila que crea su migración, los catálogos desde
Ajustes, la caducidad con los días de aviso de Ajustes, el separador decimal al leer y al escribir, los importes con
la moneda de Ajustes y la hora local de las fechas exportadas.
"""
import csv
import io
import json
from datetime import datetime, timedelta
from datetime import timezone as zona
from decimal import Decimal
from unittest import mock

import django_tables2 as tables
from django.contrib.auth import get_user_model
from django.contrib.auth.models import Permission
from django.core.exceptions import ValidationError
from django.core.files.uploadedfile import SimpleUploadedFile
from django.core.management import call_command
from django.db import connection
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone
from openpyxl import load_workbook

from importacion import valores
from importacion.models import Importacion
from licencias.models import Licencia
from licencias.tablas import LicenciaTabla
from maquinas.models import Fabricante
from ubicaciones.models import Sede

from . import ajustes as pagina, caducidad, formato
from .ajustes import configuracion
from .models import URL_PROYECTO, Ajustes
from .pruebas import PruebaWeb

NUEVOS = ('moneda', 'separador_decimal', 'dias_aviso', 'dias_ip_reciente', 'dias_candidata', 'minutos_escaner',
          'minutos_snmp')
POR_DEFECTO = ('EUR', ',', 90, 7, 45, 5, 60)


def pon(**valores):
    """Cambia los Ajustes sin pasar por la página (lo que se lea después, en otra petición, ya lo ve)."""
    Ajustes.objects.filter(pk=Ajustes.actuales().pk).update(**valores)


def nuevos(ajustes=None):
    ajustes = ajustes or Ajustes.actuales()
    return tuple(getattr(ajustes, campo) for campo in NUEVOS)


def filas_csv(contenido):
    return list(csv.reader(io.StringIO(contenido.decode('utf-8-sig')), delimiter=';'))


class CamposNuevos(PruebaWeb):
    BASE = {'nombre': '', 'subtitulo': 'Red e inventario', 'pie': '', 'enlace_codigo': 'on', 'url_codigo': URL_PROYECTO,
            'frecuencia_puertos': '3', 'puertos_escaner': ''}

    def guarda(self, **datos):
        return self.client.post(reverse('nucleo:ajustes'), {**self.BASE, **datos})

    def test_valores_por_defecto_los_del_contrato(self):
        self.assertEqual(nuevos(), POR_DEFECTO)
        self.assertEqual(nuevos(Ajustes()), POR_DEFECTO)

    def test_en_sus_bloques_de_la_pagina(self):
        r = self.abre(reverse('nucleo:ajustes'))
        bloques = {b['titulo']: [c.name for c in b['campos']] for b in r.context['form'].bloques()}
        self.assertEqual(bloques['Formato'], ['moneda', 'separador_decimal'])
        self.assertEqual(bloques['Licencias y certificados'], ['dias_aviso'])
        self.assertEqual(bloques['Red'], ['usa_vrf', 'dias_ip_reciente', 'dias_candidata'])
        self.assertEqual(bloques['Escáner'], ['minutos_escaner', 'horas_apagada', 'macs_por_puerto',
                                              'dias_avistamientos', 'minutos_snmp'])
        self.assertEqual(list(bloques)[:2], ['Organización', 'Formato'])
        for texto in ('Vacío: EUR.', 'Vacío: 90.', 'Vacío: 7.', 'Vacío: 45.', 'Vacío: 5.', 'Vacío: 60.',
                      'Coma: 1.250,50', 'Punto: 1,250.50', 'código ISO de tres letras'):
            self.assertContains(r, texto)

    def test_se_guardan_y_quedan_en_el_historial(self):
        r = self.guarda(moneda=' usd ', separador_decimal='.', dias_aviso='30', dias_ip_reciente='3',
                        dias_candidata='60', minutos_escaner='10', minutos_snmp='15')
        self.assertRedirects(r, reverse('nucleo:ajustes'))
        self.assertEqual(nuevos(), ('USD', '.', 30, 3, 60, 10, 15))
        ultima = Ajustes.pgh_event_model.objects.order_by('-pgh_id').first()
        self.assertEqual(nuevos(ultima), ('USD', '.', 30, 3, 60, 10, 15))

    def test_vacios_vuelven_a_su_valor_por_defecto(self):
        self.guarda(moneda='GBP', separador_decimal='.', dias_aviso='30', dias_ip_reciente='3', dias_candidata='60',
                    minutos_escaner='10', minutos_snmp='15')
        r = self.guarda(moneda='', dias_aviso='', dias_ip_reciente='', dias_candidata='', minutos_escaner='',
                        minutos_snmp='')
        self.assertRedirects(r, reverse('nucleo:ajustes'))
        self.assertEqual(nuevos(), POR_DEFECTO)

    def test_lo_que_no_vale(self):
        for datos in ({'moneda': 'EURO'}, {'moneda': 'E1R'}, {'moneda': '€'}, {'separador_decimal': ';'},
                      {'dias_aviso': '0'}, {'dias_aviso': '3651'}, {'dias_ip_reciente': '0'},
                      {'dias_ip_reciente': '366'}, {'dias_candidata': '3651'}, {'minutos_escaner': '0'},
                      {'minutos_escaner': '61'}, {'minutos_snmp': '4'}, {'minutos_snmp': '1441'},
                      {'dias_aviso': 'muchos'},
                      # una IP no puede estar en uso y ser candidata a liberar a la vez
                      {'dias_ip_reciente': '10', 'dias_candidata': '10'}, {'dias_candidata': '5'}):
            with self.subTest(**datos):
                r = self.guarda(**datos)
                self.assertEqual(r.status_code, 200)
                self.assertIn(list(datos)[-1], r.context['form'].errors)
                self.assertEqual(nuevos(), POR_DEFECTO)
        r = self.guarda(dias_candidata='5')
        self.assertIn('Tienen que ser más que los días de IP reciente (7).', r.context['form'].errors['dias_candidata'])

    def test_el_modelo_lo_comprueba_tambien(self):
        ajustes = Ajustes.actuales()
        ajustes.dias_candidata = 7
        with self.assertRaises(ValidationError) as error:
            ajustes.full_clean()
        self.assertIn('dias_candidata', error.exception.message_dict)
        ajustes.dias_candidata, ajustes.moneda = 45, 'usd'
        with self.assertRaises(ValidationError) as error:
            ajustes.full_clean()
        self.assertEqual(list(error.exception.message_dict), ['moneda'])


class EnLaConfiguracion(PruebaWeb):
    """Descargar y cargar la configuración (los Ajustes en JSON) lleva los campos nuevos."""

    def carga(self, datos):
        fichero = SimpleUploadedFile('configuracion.json', json.dumps(datos).encode(), 'application/json')
        return self.client.post(reverse('nucleo:cargar_configuracion'), {'configuracion': fichero}, follow=True)

    def test_ida_y_vuelta(self):
        pon(moneda='CHF', separador_decimal='.', dias_aviso=30, dias_ip_reciente=3, dias_candidata=60,
            minutos_escaner=10, minutos_snmp=15)
        descargada = json.loads(self.abre(reverse('nucleo:descargar_configuracion')).content)
        self.assertEqual({c: descargada[c] for c in NUEVOS}, dict(zip(NUEVOS, ('CHF', '.', 30, 3, 60, 10, 15))))
        Ajustes.objects.all().delete()
        self.assertEqual(nuevos(), POR_DEFECTO)
        self.assertContains(self.carga(descargada), 'Configuración cargada.')
        self.assertEqual(nuevos(), ('CHF', '.', 30, 3, 60, 10, 15))
        # una configuración sin ellos: se quedan como están
        self.assertContains(self.carga({'nombre': 'Organización de prueba'}), 'Configuración cargada.')
        self.assertEqual(nuevos(), ('CHF', '.', 30, 3, 60, 10, 15))

    def test_lo_que_no_vale_no_cambia_nada(self):
        antes = configuracion(Ajustes.actuales())
        for datos, error in (({'separador_decimal': ';'}, 'separador_decimal: '), ({'moneda': 'euros'}, 'moneda: '),
                             ({'moneda': 978}, 'moneda: no es del tipo'), ({'dias_aviso': '30'}, 'dias_aviso: no es'),
                             ({'nombre': 'Otra', 'dias_candidata': 5}, 'dias_candidata: '),
                             ({'minutos_snmp': 0}, 'minutos_snmp: ')):
            with self.subTest(**datos):
                r = self.carga(datos)
                self.assertContains(r, 'No se ha cargado la configuración: ')
                self.assertContains(r, error)
                self.assertEqual(configuracion(Ajustes.actuales()), antes)


class FilaDeLaMigracion(TestCase):
    """nucleo 0002_datos_iniciales: la fila de Ajustes la crea su migración, con los valores por defecto y un
    identificador de la instalación nuevo; si ya está, no la toca."""

    def migra(self, destino=None):
        """Lleva nucleo hasta destino (sin él, hasta su última migración)."""
        from django.db.migrations.executor import MigrationExecutor
        ejecutor = MigrationExecutor(connection)
        ejecutor.loader.build_graph()
        destino = destino or ejecutor.loader.graph.leaf_nodes('nucleo')[0][1]
        # deshacer nucleo también deshace (borra) las tablas que dependen de sus últimas migraciones, como las de
        # prestamos: lo que se ha guardado en la prueba se comprueba ya, o PostgreSQL no deja borrar la tabla
        with connection.cursor() as cursor:
            cursor.execute('SET CONSTRAINTS ALL IMMEDIATE')
        ejecutor.migrate([('nucleo', destino)])

    def otra_vez(self):
        """Deshace 0002 (no hace nada) y la vuelve a pasar, con las de después: las que añaden campos a Ajustes
        (0006_ajustes_software) le ponen a la fila los suyos por defecto."""
        self.migra('0001_initial')
        self.migra('0002_datos_iniciales')
        self.migra()

    def test_esta_en_la_base_recien_instalada(self):
        # la base de las pruebas sale de migrate en una base vacía: nadie ha leído aún los Ajustes
        fila = Ajustes.objects.get()
        self.assertEqual((fila.pk, *nuevos(fila)), (1, *POR_DEFECTO))
        self.assertIsNotNone(fila.id_instalacion)
        # su alta, en el historial (sin contexto, como cuando se creaba al leerla)
        alta = Ajustes.pgh_event_model.objects.get(pgh_obj_id=1, pgh_label='insert')
        self.assertEqual((alta.moneda, alta.dias_aviso, alta.pgh_context), ('EUR', 90, None))

    def test_en_una_base_vacia(self):
        antes = Ajustes.objects.get().id_instalacion
        Ajustes.objects.all().delete()
        self.otra_vez()
        fila = Ajustes.objects.get()
        self.assertEqual((fila.pk, fila.nombre, fila.subtitulo, fila.usa_vrf, *nuevos(fila)),
                         (1, '', 'Red e inventario', False, *POR_DEFECTO))
        self.assertNotEqual(fila.id_instalacion, antes)
        self.assertEqual(Ajustes.actuales(), fila)

    def test_la_que_ya_esta_no_se_toca(self):
        pon(nombre='Organización de prueba', moneda='USD', dias_aviso=30)
        antes = Ajustes.objects.values().get()
        self.otra_vez()
        self.assertEqual(Ajustes.objects.values().get(), antes)

    def test_con_los_datos_de_ejemplo(self):
        call_command('datos_de_ejemplo', stdout=io.StringIO())
        antes = Ajustes.objects.values().get()
        self.otra_vez()
        self.assertEqual(Ajustes.objects.values().get(), antes)
        self.assertTrue(Sede.objects.exists())


class Catalogos(PruebaWeb):
    """Desde Ajustes, los enlaces a los catálogos que tienen página y se pueden ver."""

    def usuario(self, *permisos):
        usuario = get_user_model().objects.create_user('ajustes.prueba', '', None)
        for permiso in ('nucleo.change_ajustes', *permisos):
            app, codigo = permiso.split('.')
            usuario.user_permissions.add(Permission.objects.get(content_type__app_label=app, codename=codigo))
        return usuario

    def enlaces(self, r):
        return [(c['nombre'], c['url']) for c in r.context['catalogos']]

    def test_los_que_existen(self):
        r = self.abre(reverse('nucleo:ajustes'))
        self.assertEqual(self.enlaces(r), [
            ('Categorías de máquina', reverse('maquinas:categoriamaquina_lista')),
            ('Sistemas operativos', reverse('maquinas:sistemaoperativo_lista')),
            ('Tipos de periférico', reverse('perifericos:tipoperiferico_lista')),
            ('Ubicaciones', reverse('ubicaciones:ubicacion_lista')),
            ('Campos personalizados', reverse('nucleo:campopersonalizado_lista'))])
        self.assertContains(r, 'Catálogos')
        self.assertContains(r, f'href="{reverse("ubicaciones:ubicacion_lista")}"')

    def test_solo_los_que_puede_ver(self):
        self.client.force_login(self.usuario('ubicaciones.view_ubicacion'))
        r = self.abre(reverse('nucleo:ajustes'))
        self.assertEqual(self.enlaces(r), [('Ubicaciones', reverse('ubicaciones:ubicacion_lista'))])
        solo_ajustes = get_user_model().objects.create_user('ajustes.solo', '', None)
        solo_ajustes.user_permissions.add(Permission.objects.get(content_type__app_label='nucleo',
                                                                 codename='change_ajustes'))
        self.client.force_login(solo_ajustes)
        r = self.abre(reverse('nucleo:ajustes'))
        self.assertEqual(self.enlaces(r), [])
        self.assertNotContains(r, '<h3 class="card-title">Catálogos</h3>')

    def test_sin_tabla_o_sin_pagina_no_sale(self):
        with mock.patch.object(pagina, 'CATALOGOS', [('Etiquetas', 'nucleo.Etiqueta', 'ti-tags'),
                                                     ('No existe', 'nucleo.NoExiste', 'ti-x'),
                                                     ('Notas', 'nucleo.Nota', 'ti-note')]):
            r = self.abre(reverse('nucleo:ajustes'))
        self.assertEqual(self.enlaces(r), [('Etiquetas', reverse('nucleo:etiqueta_lista'))])


class CaducidadConLosDiasDeAjustes(PruebaWeb):
    def test_con_30_dias_de_aviso(self):
        hoy = timezone.localdate()
        en_40 = Licencia.objects.create(producto='Suite ofimática E3', caducidad=hoy + timedelta(days=40))
        self.assertEqual(caducidad.situacion(hoy + timedelta(days=40), False), 'pronto')
        self.assertIn(en_40, Licencia.por_renovar())
        pon(dias_aviso=30)
        self.assertEqual(caducidad.dias_aviso(), 30)
        self.assertEqual(caducidad.situacion(hoy + timedelta(days=31), False), 'vigente')
        self.assertEqual(caducidad.situacion(hoy + timedelta(days=30), False), 'pronto')
        self.assertEqual(en_40.estado, 'vigente')
        self.assertNotIn(en_40, Licencia.por_renovar())
        self.assertIn(self.d.licencia_pronto, Licencia.por_renovar())       # caduca en 30 días
        self.assertIn(en_40, caducidad.filtra_situacion(Licencia.objects.all(), 'vigente', 'retirada'))

    def test_el_filtro_dice_los_dias_del_momento(self):
        hoy = timezone.localdate()
        Licencia.objects.create(producto='Suite ofimática E3', caducidad=hoy + timedelta(days=40))
        lista = reverse('licencias:licencia_lista')
        for dias, salen in ((90, True), (30, False)):
            with self.subTest(dias=dias):
                pon(dias_aviso=dias)
                r = self.abre(f'{lista}?situacion=renovar')
                opciones = dict(r.context['filter'].form.fields['situacion'].choices)
                self.assertEqual(str(opciones['renovar']), f'Por renovar (caducada o caduca en {dias} días)')
                productos = [f.record.producto for f in r.context['table'].rows]
                self.assertEqual('Suite ofimática E3' in productos, salen)
                self.assertIn(self.d.licencia_pronto.producto, productos)
        # sin leer la base al cargar el filtro: el texto se escribe al pintarlo
        self.assertEqual(str(caducidad.situaciones(Licencia)[0][1]), 'Por renovar (caducada o caduca en 30 días)')


class SeparadorDecimal(PruebaWeb):
    def test_leer_con_la_coma(self):
        for texto, numero in (('1.250,50', '1250.50'), ('1.250', '1250'), ('12.500.000', '12500000'), ('1,5', '1.5'),
                              ('1.5', '1.5'), ('0.250', '0.250'), ('1250,50 €', '1250.50'), ('1.250,50 CHF', '1250.50'),
                              ('€ 1.250,50', '1250.50'), ('1 250,50', '1250.50'), (1250.5, '1250.5'), (3, '3')):
            with self.subTest(texto=texto):
                self.assertEqual(valores.decimal(texto), Decimal(numero))

    def test_leer_con_el_punto(self):
        pon(separador_decimal='.')
        for texto, numero in (('1,250.50', '1250.50'), ('1.250', '1.250'), ('1,250', '1250'), ('12,500,000', '12500000'),
                              ('1,5', '1.5'), ('1.5', '1.5'), ('1,250.50 $', '1250.50'), ('USD 1,250.50', '1250.50'),
                              (1250.5, '1250.5')):
            with self.subTest(texto=texto):
                self.assertEqual(valores.decimal(texto), Decimal(numero))

    def test_lo_que_no_es_un_numero(self):
        for separador in (',', '.'):
            for texto in ('mil', 'NaN', 'Infinity', '1,2,3,4', '1.2.3.4', '-5', 'EUR', '12 €uros'):
                with self.subTest(separador=separador, texto=texto), self.assertRaises(valores.Invalido):
                    valores.decimal(texto, separador)

    def exporta(self, formato):
        return self.abre(reverse('licencias:licencia_exportar') + f'?formato={formato}&q=Suite').content

    def test_escribir_el_csv_con_el_de_ajustes(self):
        Licencia.objects.create(producto='Suite ofimática E3', fabricante=Fabricante.objects.create(nombre='Acme'),
                                importe_anual=Decimal('1250.50'))
        # un número con decimales que no es un importe (el de la licencia, sin sus IMPORTES)
        for separador, esperado in ((',', '1250,5'), ('.', '1250.5')):
            with self.subTest(separador=separador), mock.patch.object(Licencia, 'IMPORTES', ()):
                pon(separador_decimal=separador)
                cabecera, fila = filas_csv(self.exporta('csv'))
                self.assertEqual(fila[cabecera.index('Importe')], esperado)
                # el Excel, un número
                hoja = load_workbook(io.BytesIO(self.exporta('xlsx'))).active
                columna = [c.value for c in hoja[1]].index('Importe') + 1
                self.assertEqual(hoja.cell(2, columna).value, 1250.5)

    def test_las_descargas_que_no_son_plantillas_tambien(self):
        from .descargas import _texto
        for separador, esperado in ((',', '1250,5'), ('.', '1250.5')):
            with self.subTest(separador=separador):
                pon(separador_decimal=separador)
                self.assertEqual(_texto(Decimal('1250.5')), esperado)
                self.assertEqual(_texto(Decimal('1E+3')), '1000')


class Importes(PruebaWeb):
    """Los campos de IMPORTES de cada modelo, con la moneda y el separador de Ajustes en la ficha, las listas y
    el CSV (y el CSV se vuelve a importar igual)."""
    CASOS = (('EUR', ',', '1.250,50 €'), ('USD', '.', '1,250.50 $'), ('CHF', ',', '1.250,50 CHF'))

    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        cls.licencia = Licencia.objects.create(producto='Suite ofimática E3', importe_anual=Decimal('1250.50'),
                                               fabricante=Fabricante.objects.create(nombre='Acme'))

    def test_la_ayuda_de_formato(self):
        for valor, moneda, separador, esperado in (
                (Decimal('1250.5'), 'EUR', ',', '1.250,50 €'), (1250.5, 'USD', '.', '1,250.50 $'),
                (Decimal('1250.505'), 'CHF', ',', '1.250,51 CHF'), (Decimal('1234567.8'), 'GBP', '.', '1,234,567.80 £'),
                (Decimal('950'), 'JPY', ',', '950,00 ¥'), (0, 'EUR', ',', '0,00 €')):
            with self.subTest(esperado=esperado):
                self.assertEqual(formato.importe(valor, moneda, separador), esperado)
        self.assertEqual(formato.importe(None), '')
        pon(moneda='CHF', separador_decimal='.')
        self.assertEqual(formato.importe(Decimal('1250.5')), '1,250.50 CHF')

    def test_en_la_ficha(self):
        for moneda, separador, esperado in self.CASOS:
            with self.subTest(moneda=moneda):
                pon(moneda=moneda, separador_decimal=separador)
                self.assertContains(self.abre(self.licencia.get_absolute_url()), esperado)

    def test_sin_importes_como_antes(self):
        # de pago único: sin coste anual, que sale siempre con la moneda (licencias.models.importe_texto)
        Licencia.objects.filter(pk=self.licencia.pk).update(periodicidad='unico')
        with mock.patch.object(Licencia, 'IMPORTES', (), create=True):
            r = self.abre(self.licencia.get_absolute_url())
        self.assertContains(r, '1250.50')
        self.assertNotContains(r, '1.250,50 €')

    def test_en_las_listas(self):
        class ConImporte(LicenciaTabla):
            def render_importe_anual(self, value):
                return f'propio {value}'

        for moneda, separador, esperado in self.CASOS:
            with self.subTest(moneda=moneda):
                pon(moneda=moneda, separador_decimal=separador)
                tabla = LicenciaTabla(Licencia.objects.filter(pk=self.licencia.pk),
                                      extra_columns=[('importe_anual', tables.Column())])
                self.assertEqual(tabla.rows[0].get_cell('importe_anual'),
                                 f'<span class="text-nowrap">{esperado}</span>')
        # la tabla que lo pinta a su manera, se queda con la suya
        tabla = ConImporte(Licencia.objects.filter(pk=self.licencia.pk), extra_columns=[('importe_anual', tables.Column())])
        self.assertEqual(tabla.rows[0].get_cell('importe_anual'), 'propio 1250.50')

    def sube(self, filas):
        """Sube como CSV esas filas (como las escribe la exportación) en «Solo altas» y las importa."""
        salida = io.StringIO(newline='')
        csv.writer(salida, delimiter=';', lineterminator='\r\n').writerows(filas)
        r = self.client.post(reverse('importacion:subir'), {'fichero': SimpleUploadedFile(
            'licencias_20261123.csv', ('\ufeff' + salida.getvalue()).encode(), content_type='text/csv')})
        self.assertEqual(r.status_code, 302, r.content.decode()[:2000] if r.status_code != 302 else '')
        importacion = Importacion.objects.order_by('-pk').first()
        huella = self.abre(importacion.get_absolute_url()).context['huella']
        self.client.post(reverse('importacion:importar', args=[importacion.pk]), {'huella': huella})
        importacion.refresh_from_db()
        return importacion.resultado

    def test_en_el_csv_y_se_vuelve_a_importar(self):
        url = reverse('licencias:licencia_exportar') + '?formato=csv&q=Suite'
        for moneda, separador, esperado in self.CASOS:
            with self.subTest(moneda=moneda):
                pon(moneda=moneda, separador_decimal=separador)
                cabecera, fila = filas_csv(self.abre(url).content)
                self.assertEqual(fila[cabecera.index('Importe')], esperado)
                # la misma fila, sin su ID y con la licencia ya borrada: se vuelve a crear con el mismo importe
                Licencia.objects.filter(producto='Suite ofimática E3').delete()
                fila[cabecera.index('ID')] = ''
                resultado = self.sube([cabecera, fila])
                self.assertEqual((resultado['creadas'], resultado['errores']), (1, 0), resultado)
                self.assertEqual(Licencia.objects.get(producto='Suite ofimática E3').importe_anual, Decimal('1250.50'))

    def test_las_columnas_que_solo_salen_al_exportar_tambien(self):
        # el coste anual de la licencia (Licencia.SOLO_EXPORTACION), también un importe: anual, lo mismo que el importe
        self.assertIn('coste_anual', Licencia.IMPORTES)
        cabecera, fila = filas_csv(self.abre(reverse('licencias:licencia_exportar') + '?formato=csv&q=Suite').content)
        self.assertEqual(fila[cabecera.index('Coste anual')], '1.250,50 €')


@override_settings(TIME_ZONE='Europe/Madrid')
class HoraLocal(PruebaWeb):
    """Las fechas con hora de las exportaciones, en la hora local (como se ven en la web)."""

    def test_una_fecha_a_las_23_30_utc(self):
        sede = Sede.objects.create(nombre='Sede de la hora')
        Sede.objects.filter(pk=sede.pk).update(modificado=datetime(2026, 1, 15, 23, 30, tzinfo=zona.utc))
        url = reverse('ubicaciones:sede_exportar') + '?q=hora'
        with mock.patch.object(Sede, 'SOLO_EXPORTACION', [('Modificada', 'modificado')], create=True):
            cabecera, fila = filas_csv(self.abre(f'{url}&formato=csv').content)
            hoja = load_workbook(io.BytesIO(self.abre(f'{url}&formato=xlsx').content)).active
        self.assertEqual(fila[cabecera.index('Modificada')], '16/01/2026 00:30')
        columna = [c.value for c in hoja[1]].index('Modificada') + 1
        self.assertEqual(hoja.cell(2, columna).value, '16/01/2026 00:30')
        # una sin zona se escribe tal cual
        from importacion.exportar import Valores
        self.assertEqual(Valores(Sede.objects.none()).texto(datetime(2026, 1, 15, 23, 30)), '15/01/2026 23:30')
