"""
Pruebas del modelo del certificado: el nº de serie y la huella SHA-256
normalizados y comprobados (en el modelo, el formulario, la importación y los buscadores); la clave (la huella, o el
nombre, la caducidad y el nº de serie); el proveedor del catálogo (PROTECT); el Origen, que no se cambia; Sustituye a,
que retira al anterior y no admite ciclos; la renovación automática en Inicio y en el filtro «Por renovar»; el importe
anual, y el desplegable de responsable sin las personas que ya no están.
Nombres y proveedores inventados (example.org, «Acme»).
"""
from datetime import timedelta
from decimal import Decimal

from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction
from django.db.models import Q
from django.urls import reverse
from django.utils import timezone

from importacion import tests as pruebas
from importacion.plantillas import POR_CLAVE
from nucleo.ficha import url_de
from nucleo.historial import eventos
from nucleo.models import Proveedor, tal_cual
from nucleo.pruebas import ConsultasFijas, PruebaWeb
from personas.models import Contacto

from .models import Certificado, OrigenCertificado

HOY = timezone.localdate()
LISTA = reverse('certificados:certificado_lista')
HUELLA = 'AB' * 31 + 'CD'                                       # 64 cifras
CON_DOS_PUNTOS = ':'.join(HUELLA[i:i + 2].lower() for i in range(0, 64, 2))     # como la enseña un navegador
MENSAJE_HUELLA = 'Ya hay un certificado con esa huella SHA-256: es el mismo certificado.'
MENSAJE_CLAVE = ('Ya hay un certificado con ese nombre (CN), la misma caducidad y el mismo nº de serie (vacío también '
                 'cuenta).')


def columna(titulo):
    """La columna de la plantilla Certificados por su título (no por su posición: el motor puede añadir otras)."""
    return next(c for c in POR_CLAVE['certificados'].columnas if c.titulo == titulo)


def nuevo(**campos):
    """Lo que manda el formulario de alta de un certificado, con lo obligatorio."""
    return {'nombre_comun': 'nuevo.example.org', 'tipo': 'servidor', 'caducidad': f'{HOY + timedelta(days=400):%Y-%m-%d}',
            'renovacion': 'manual', **campos}


class NumeroDeSerieYHuella(PruebaWeb):
    sube, comprueba, huella, filas, importa = (pruebas.Importar.sube, pruebas.Importar.comprueba,
                                               pruebas.Importar.huella, pruebas.Importar.filas, pruebas.Importar.importa)

    def test_en_el_modelo(self):
        c = Certificado(nombre_comun='x.example.org', caducidad=HOY, num_serie=' 0a:1b 2c-3d ', huella=CON_DOS_PUNTOS)
        c.full_clean()
        self.assertEqual((c.num_serie, c.huella), ('0A1B2C3D', HUELLA))
        for campos, campo, texto in (
                ({'num_serie': 'NO-ES-HEX'}, 'num_serie', 'El nº de serie son cifras hexadecimales (0-9 y A-F).'),
                ({'huella': HUELLA[:-2]}, 'huella', 'La huella SHA-256 son 64 cifras hexadecimales (0-9 y A-F).'),
                ({'huella': HUELLA[:-2] + 'ZZ'}, 'huella', 'La huella SHA-256 son 64 cifras hexadecimales (0-9 y A-F).'),
                ({'huella': HUELLA + 'AB'}, 'huella', 'tiene 66')):
            with self.subTest(campos):
                with self.assertRaises(ValidationError) as e:
                    Certificado(nombre_comun='x.example.org', caducidad=HOY, **campos).full_clean()
                self.assertIn(texto, ' '.join(e.exception.message_dict[campo]))
        # también al guardar sin validar (lo que da de alta el código: el escáner, más adelante)
        c = Certificado.objects.create(nombre_comun='y.example.org', caducidad=HOY, num_serie='0a 1b')
        self.assertEqual(Certificado.objects.get(pk=c.pk).num_serie, '0A1B')

    def test_en_el_formulario(self):
        r = self.client.post(url_de(Certificado, 'nuevo'), nuevo(num_serie='0a:1b:2c', huella=CON_DOS_PUNTOS))
        c = Certificado.objects.get(nombre_comun='nuevo.example.org')
        self.assertRedirects(r, c.get_absolute_url())
        self.assertEqual((c.num_serie, c.huella), ('0A1B2C', HUELLA))
        r = self.client.post(url_de(Certificado, 'nuevo'), nuevo(nombre_comun='otro.example.org', huella='ABC123',
                                                                 num_serie='0X'))
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.context['form'].errors, {
            'num_serie': ['El nº de serie son cifras hexadecimales (0-9 y A-F).'],
            'huella': ['La huella SHA-256 son 64 cifras hexadecimales (0-9 y A-F).']})
        self.assertNotIn('maxlength', r.context['form'].fields['huella'].widget.attrs)

    def test_al_importar(self):
        hojas = {'Certificados': [['Nombre (CN) *', 'Caduca *', 'Nº de serie', 'Huella SHA-256'],
                                  ['nuevo.example.org', '01/03/2027', '0a:1b', ' '.join(CON_DOS_PUNTOS.split(':'))],
                                  ['malo.example.org', '01/03/2027', 'NO-ES-HEX', '']]}
        importacion, analisis = self.comprueba(hojas)
        bueno, malo = self.filas(analisis, 'Certificados')
        self.assertEqual((bueno.estado, malo.estado), ('nueva', 'error'))
        self.assertTrue(any('El nº de serie son cifras hexadecimales' in e for e in malo.errores), malo.errores)
        self.importa(importacion)
        c = Certificado.objects.get(nombre_comun='nuevo.example.org')
        self.assertEqual((c.num_serie, c.huella, c.origen), ('0A1B', HUELLA, OrigenCertificado.A_MANO))
        self.assertIn('con «:» o espacios', columna('Huella SHA-256').ayuda)

    def test_los_buscadores_con_o_sin_separadores(self):
        d = self.d
        Certificado.objects.filter(pk=d.certificado.pk).update(num_serie='0A1B2C3D4E5F', huella=HUELLA)
        for texto in (CON_DOS_PUNTOS[:17], 'ab ab ab ab', HUELLA[-8:].lower(), '0a-1b-2c', '2C3D4E'):
            with self.subTest(texto):
                self.assertEqual(list(self.abre(LISTA, data={'q': texto}).context['table'].data), [d.certificado])
                self.assertContains(self.abre(reverse('buscar'), data={'q': texto}), 'web.example.org')
        # una palabra corta que parece hexadecimal no encuentra huellas en el buscador de arriba
        self.assertEqual(Certificado.por_serie_o_huella('cafe'), Q(pk__in=[]))
        self.assertEqual(list(Certificado.objects.filter(Certificado.por_serie_o_huella('ab:ab:ab'))), [d.certificado])


class Clave(PruebaWeb):
    """La huella, única si la tiene; el nombre (sin mayúsculas), la caducidad y el nº de serie (vacío también cuenta),
    siempre (detalle 13)."""

    def test_la_huella(self):
        Certificado.objects.create(nombre_comun='a.example.org', caducidad=HOY, huella=HUELLA)
        otro = Certificado(nombre_comun='b.example.org', caducidad=HOY, huella=CON_DOS_PUNTOS)
        with self.assertRaises(ValidationError) as e:
            otro.full_clean()
        self.assertEqual(e.exception.messages, [MENSAJE_HUELLA])
        with transaction.atomic(), self.assertRaises(IntegrityError):
            Certificado.objects.create(nombre_comun='b.example.org', caducidad=HOY, huella=HUELLA.lower())
        # sin huella, todos los que quieran (los de las pruebas no la tienen)
        Certificado(nombre_comun='c.example.org', caducidad=HOY).full_clean()

    def test_nombre_caducidad_y_serie(self):
        caduca = HOY + timedelta(days=200)
        Certificado.objects.create(nombre_comun='vpn.example.org', caducidad=caduca)
        Certificado.objects.create(nombre_comun='vpn.example.org', caducidad=caduca, num_serie='01')
        for nombre, serie in (('VPN.example.org', ''), ('vpn.example.org', '01')):
            with self.subTest(serie=serie):
                with self.assertRaises(ValidationError) as e:
                    Certificado(nombre_comun=nombre, caducidad=caduca, num_serie=serie).full_clean()
                self.assertEqual(e.exception.messages, [MENSAJE_CLAVE])
                with transaction.atomic(), self.assertRaises(IntegrityError):
                    Certificado.objects.create(nombre_comun=nombre, caducidad=caduca, num_serie=serie)
        # con otro nº de serie u otra caducidad, sí
        Certificado(nombre_comun='vpn.example.org', caducidad=caduca, num_serie='02').full_clean()
        Certificado(nombre_comun='vpn.example.org', caducidad=caduca + timedelta(days=1)).full_clean()

    def test_en_el_formulario(self):
        d = self.d
        Certificado.objects.filter(pk=d.certificado.pk).update(huella=HUELLA)
        r = self.client.post(url_de(Certificado, 'nuevo'), nuevo(huella=CON_DOS_PUNTOS))
        self.assertContains(r, MENSAJE_HUELLA)
        r = self.client.post(url_de(Certificado, 'nuevo'), nuevo(
            nombre_comun='Intranet.Example.org', caducidad=f'{d.certificado_pronto.caducidad:%Y-%m-%d}'))
        self.assertContains(r, MENSAJE_CLAVE)

    def test_los_datos_de_prueba_no_chocan(self):
        claves = [(c.nombre_comun.lower(), c.caducidad, c.num_serie) for c in Certificado.objects.all()]
        self.assertEqual(len(claves), len(set(claves)))


class ProveedorDelCatalogo(PruebaWeb):
    sube, comprueba, huella, filas, importa = NumeroDeSerieYHuella.sube, NumeroDeSerieYHuella.comprueba, \
        NumeroDeSerieYHuella.huella, NumeroDeSerieYHuella.filas, NumeroDeSerieYHuella.importa

    def test_no_se_borra_mientras_lo_usa_y_su_relacionado(self):
        d = self.d
        Certificado.objects.filter(pk=d.certificado_pronto.pk).update(proveedor=d.proveedor)
        r = self.client.post(url_de(Proveedor, 'borrar', d.proveedor.pk), follow=True)
        self.assertContains(r, 'No se puede borrar: lo usan Certificado «intranet.example.org»')
        relacionados = self.abre(d.proveedor.get_absolute_url()).context['relacionados']
        fila = next(x for x in relacionados if x['texto'] == 'Certificados')
        self.assertEqual((fila['n'], fila['url']), (1, f'{LISTA}?proveedor={d.proveedor.pk}'))
        r = self.abre(fila['url'])
        self.assertEqual(list(r.context['table'].data), [d.certificado_pronto])
        # el desplegable del filtro, con él marcado
        self.assertEqual(r.context['filter'].form['proveedor'].value(), [str(d.proveedor.pk)])
        self.assertContains(r, f'{url_de(Certificado, "nuevo")}?proveedor={d.proveedor.pk}')   # «Añadir» lo trae
        # el buscador de la lista y el de arriba lo encuentran por el nombre del proveedor (sin tildes ni mayúsculas)
        self.assertEqual(list(self.abre(LISTA, data={'q': 'soporte ejemplo'}).context['table'].data),
                         [d.certificado_pronto])
        self.assertContains(self.abre(reverse('buscar'), data={'q': 'soporte ejemplo'}), 'intranet.example.org')

    def test_formulario_y_ficha(self):
        d = self.d
        r = self.client.post(url_de(Certificado, 'nuevo'), nuevo(proveedor=d.proveedor.pk))
        c = Certificado.objects.get(nombre_comun='nuevo.example.org')
        self.assertRedirects(r, c.get_absolute_url())
        self.assertEqual(c.proveedor, d.proveedor)
        self.assertContains(self.abre(c.get_absolute_url()),
                            f'<a href="{d.proveedor.get_absolute_url()}">Soporte Ejemplo S.L.</a>', html=True)
        bloques = {b['titulo']: [x.name for x in b['campos']] for b in self.abre(url_de(Certificado, 'nuevo'))
                   .context['form'].bloques()}
        self.assertIn('proveedor', bloques['Contrato y quién lo lleva'])

    def test_importar_con_el_proveedor_del_catalogo_o_uno_nuevo(self):
        hojas = {'Certificados': [['Nombre (CN) *', 'Caduca *', 'Proveedor'],
                                  ['nuevo.example.org', '01/03/2027', 'soporte ejemplo s.l.'],
                                  ['otro.example.org', '01/03/2027', 'Distribuidora Acme']]}
        importacion, analisis = self.comprueba(hojas)
        nuevo_, otro = self.filas(analisis, 'Certificados')
        self.assertEqual((nuevo_.estado, nuevo_.avisos), ('nueva', []))
        self.assertEqual((otro.estado, otro.avisos), ('nueva', ['Se creará el proveedor «Distribuidora Acme».']))
        self.importa(importacion)
        self.assertEqual(Certificado.objects.get(nombre_comun='nuevo.example.org').proveedor, self.d.proveedor)
        self.assertEqual(str(Certificado.objects.get(nombre_comun='otro.example.org').proveedor), 'Distribuidora Acme')
        self.assertTrue(columna('Proveedor').abierta)
        self.assertIn('se crea', columna('Proveedor').ayuda)


class Origen(PruebaWeb):
    """Lo pone quien da de alta el certificado (la web y la importación, A mano) y no se cambia."""

    def test_no_se_cambia(self):
        d = self.d
        r = self.abre(url_de(Certificado, 'nuevo'))
        self.assertNotIn('origen', r.context['form'].fields)
        self.client.post(url_de(Certificado, 'nuevo'), nuevo(origen='escaner'))
        self.assertEqual(Certificado.objects.get(nombre_comun='nuevo.example.org').origen, OrigenCertificado.A_MANO)
        # uno del escáner sigue siéndolo al editarlo
        Certificado.objects.filter(pk=d.certificado.pk).update(origen=OrigenCertificado.ESCANER)
        datos = {**nuevo(nombre_comun='web.example.org', emisor='Otra CA'), 'otros_nombres': '', 'origen': 'a_mano',
                 'caducidad': f'{d.certificado.caducidad:%Y-%m-%d}'}
        r = self.client.post(url_de(Certificado, 'editar', d.certificado.pk), datos)
        self.assertRedirects(r, d.certificado.get_absolute_url())
        d.certificado.refresh_from_db()
        self.assertEqual((d.certificado.emisor, d.certificado.origen), ('Otra CA', OrigenCertificado.ESCANER))
        origen = next(c for c in self.abre(d.certificado.get_absolute_url()).context['campos']
                      if c['etiqueta'] == 'Origen')
        self.assertEqual(origen['valor'], 'Escáner')

    def test_solo_de_exportacion(self):
        d = self.d
        self.assertEqual(Certificado.SOLO_EXPORTACION, [('Origen', 'origen_texto'), ('Situación', 'situacion_texto')])
        self.assertNotIn('Origen', [c.titulo for c in POR_CLAVE['certificados'].columnas])
        self.assertEqual((d.certificado.origen_texto, d.certificado.situacion_texto), ('A mano', 'En vigor'))
        pronto = Certificado.objects.get(pk=d.certificado_pronto.pk)
        pronto.renovacion = 'automatica'
        self.assertEqual(pronto.situacion_texto, 'Caduca pronto')           # sin la marca
        for cambio, texto in (({'caducidad': HOY - timedelta(days=1)}, 'Caducado'), ({'retirado': True}, 'Retirado')):
            Certificado.objects.filter(pk=pronto.pk).update(**cambio)
            self.assertEqual(Certificado.objects.get(pk=pronto.pk).situacion_texto, texto)


class SustituyeA(PruebaWeb):
    """La renovación apunta al que sustituye; al guardarla, el anterior pasa solo a Retirado."""

    def renueva(self, anterior, **campos):
        return Certificado.objects.create(nombre_comun=anterior.nombre_comun, caducidad=anterior.caducidad
                                          + timedelta(days=365), sustituye_a=anterior, **campos)

    def test_la_renovacion_retira_al_anterior(self):
        d = self.d
        anterior = d.certificado_pronto
        renovacion = self.renueva(anterior)
        anterior.refresh_from_db()
        self.assertTrue(anterior.retirado)
        self.assertIn(('Retirado', 'No', 'Sí'), eventos(anterior)[0]['cambios'])
        # si alguien lo vuelve a poner en uso, guardar la renovación sin cambiar a cuál sustituye no lo retira otra vez
        Certificado.objects.filter(pk=anterior.pk).update(retirado=False)
        renovacion = Certificado.objects.get(pk=renovacion.pk)
        renovacion.emisor = 'Otra CA'
        renovacion.save()
        self.assertFalse(Certificado.objects.get(pk=anterior.pk).retirado)
        # cambiarlo, sí (también si se leyó sin ese campo)
        renovacion = Certificado.objects.only('pk', 'nombre_comun', 'caducidad').get(pk=renovacion.pk)
        renovacion.sustituye_a = d.certificado
        renovacion.save()
        self.assertTrue(Certificado.objects.get(pk=d.certificado.pk).retirado)
        # lo que carga importa_global entra tal cual
        with tal_cual():
            self.renueva(Certificado.objects.get(pk=anterior.pk), num_serie='02')
        self.assertFalse(Certificado.objects.get(pk=anterior.pk).retirado)
        # y si se borra el anterior, la renovación se queda sin él
        Certificado.objects.get(pk=d.certificado.pk).delete()
        self.assertIsNone(Certificado.objects.get(pk=renovacion.pk).sustituye_a)

    def test_en_la_web(self):
        d = self.d
        anterior = d.certificado_pronto
        # «Añadir» desde la lista de los que lo renuevan lo trae puesto
        r = self.abre(url_de(Certificado, 'nuevo'), data={'sustituye_a': anterior.pk})
        self.assertEqual(r.context['form'].initial.get('sustituye_a'), str(anterior.pk))
        campo = r.context['form'].fields['sustituye_a']
        self.assertEqual(campo.label_from_instance(anterior),
                         f'intranet.example.org (caduca el {anterior.caducidad:%d/%m/%Y})')
        r = self.client.post(url_de(Certificado, 'nuevo'), nuevo(nombre_comun='intranet.example.org',
                                                                 sustituye_a=anterior.pk))
        renovacion = Certificado.objects.get(sustituye_a=anterior)
        self.assertRedirects(r, renovacion.get_absolute_url())
        self.assertTrue(Certificado.objects.get(pk=anterior.pk).retirado)
        # en su formulario no se ofrece a sí mismo
        r = self.abre(url_de(Certificado, 'editar', renovacion.pk))
        self.assertNotIn(renovacion, r.context['form'].fields['sustituye_a'].queryset)
        # las fichas: «Sustituye a» en la renovación y «Lo renueva» en el anterior, con sus caducidades
        campos = {c['etiqueta']: c for c in self.abre(renovacion.get_absolute_url()).context['campos']}
        self.assertIn(anterior.get_absolute_url(), campos['Sustituye a']['valor'])
        self.assertIn(f'(caduca el {anterior.caducidad:%d/%m/%Y})', campos['Sustituye a']['valor'])
        self.assertTrue(campos['Lo renueva']['vacio'])
        ficha = self.abre(anterior.get_absolute_url())
        etiquetas = [c['etiqueta'] for c in ficha.context['campos']]
        self.assertEqual(etiquetas[etiquetas.index('Sustituye a') + 1], 'Lo renueva')
        lo_renueva = next(c for c in ficha.context['campos'] if c['etiqueta'] == 'Lo renueva')
        self.assertIn(renovacion.get_absolute_url(), lo_renueva['valor'])
        # y en su «Relacionado», con la lista filtrada
        fila = next(x for x in ficha.context['relacionados'] if x['texto'] == 'Certificados (que lo renuevan)')
        self.assertEqual((fila['n'], fila['url']), (1, f'{LISTA}?sustituye_a={anterior.pk}'))
        r = self.abre(fila['url'])
        self.assertEqual(list(r.context['table'].data), [renovacion])
        self.assertContains(r, 'Sustituye a: intranet.example.org')


class SinCiclos(PruebaWeb):
    MENSAJE = 'ya es una renovación de este certificado: se sustituirían el uno al otro.'

    def test_ni_a_si_mismo_ni_en_ciclo(self):
        d = self.d
        a = d.certificado
        a.sustituye_a = a
        with self.assertRaises(ValidationError) as e:
            a.full_clean()
        self.assertEqual(e.exception.message_dict['sustituye_a'], ['Un certificado no se sustituye a sí mismo.'])
        # a ← b ← c: a no puede sustituir a c (ni a b)
        a = Certificado.objects.get(pk=d.certificado.pk)
        b = Certificado.objects.create(nombre_comun='b.example.org', caducidad=HOY, sustituye_a=a)
        c = Certificado.objects.create(nombre_comun='c.example.org', caducidad=HOY, sustituye_a=b)
        for otro in (b, c):
            with self.subTest(otro.nombre_comun):
                a.sustituye_a = otro
                with self.assertRaises(ValidationError) as e:
                    a.full_clean()
                self.assertEqual(e.exception.message_dict['sustituye_a'], [f'«b.example.org» {self.MENSAJE}'])
        # otro que no está en la cadena, sí
        a.sustituye_a = d.certificado_pronto
        a.full_clean()

    def test_en_el_formulario(self):
        d = self.d
        Certificado.objects.create(nombre_comun='b.example.org', caducidad=HOY, sustituye_a=d.certificado)
        b = Certificado.objects.get(nombre_comun='b.example.org')
        datos = {**nuevo(nombre_comun='web.example.org', caducidad=f'{d.certificado.caducidad:%Y-%m-%d}'),
                 'sustituye_a': b.pk}
        r = self.client.post(url_de(Certificado, 'editar', d.certificado.pk), datos)
        self.assertEqual(r.context['form'].errors['sustituye_a'], [f'«b.example.org» {self.MENSAJE}'])


class RenovacionAutomatica(PruebaWeb):
    """Mientras no caduca, «Caduca pronto» en azul con la marca, fuera de las pendientes de Inicio y dentro del
    filtro «Por renovar»; caducado, como cualquiera."""

    def pendiente(self):
        return next(p for p in self.abre('/').context['pendientes'] if p['texto'] == 'Certificados por renovar')

    def test_en_inicio_y_en_el_filtro(self):
        d = self.d
        self.assertEqual((self.pendiente()['n'], self.pendiente()['color']), (1, 'orange'))
        Certificado.objects.filter(pk=d.certificado_pronto.pk).update(renovacion='automatica')
        pronto = Certificado.objects.get(pk=d.certificado_pronto.pk)
        self.assertEqual((pronto.estado, pronto.color_estado(), pronto.get_estado_display()),
                         ('pronto', 'blue', 'Caduca pronto · renovación automática'))
        self.assertEqual(list(Certificado.por_renovar()), [])
        self.assertEqual(self.pendiente()['n'], 0)
        r = self.abre(LISTA, data={'situacion': 'renovar'})
        self.assertEqual(list(r.context['table'].data), [pronto])
        self.assertContains(r, '<span class="badge bg-blue-lt">Caduca pronto · renovación automática</span>', html=True)
        self.assertContains(self.abre(pronto.get_absolute_url()), 'renovación automática')
        r = self.abre(LISTA, data={'renovacion': 'automatica'})
        self.assertEqual(list(r.context['table'].data), [pronto])

    def test_caducado_como_cualquiera(self):
        d = self.d
        Certificado.objects.filter(pk=d.certificado_pronto.pk).update(renovacion='automatica',
                                                                       caducidad=HOY - timedelta(days=1))
        caducado = Certificado.objects.get(pk=d.certificado_pronto.pk)
        self.assertEqual((caducado.color_estado(), caducado.get_estado_display()), ('red', 'Caducado'))
        self.assertEqual((self.pendiente()['n'], self.pendiente()['color']), (1, 'red'))
        # el que no caduca pronto tampoco lleva la marca
        Certificado.objects.filter(pk=d.certificado.pk).update(renovacion='automatica')
        lejos = Certificado.objects.get(pk=d.certificado.pk)
        self.assertEqual((lejos.color_estado(), lejos.get_estado_display()), ('green', 'En vigor'))


class ImporteYResponsable(PruebaWeb):
    def test_importe_anual(self):
        campo = Certificado._meta.get_field('importe_anual')
        self.assertEqual(campo.verbose_name, 'importe anual')
        self.assertEqual(Certificado.IMPORTES, ('importe_anual',))
        self.assertEqual(columna('Importe anual').campo, 'importe_anual')
        # la moneda es la de Ajustes: ningún título la lleva
        self.assertEqual([c.titulo for c in POR_CLAVE['certificados'].columnas if '€' in c.titulo], [])
        r = self.client.post(url_de(Certificado, 'nuevo'), nuevo(importe_anual='120.50'))
        self.assertEqual(r.status_code, 302, r.context and r.context['form'].errors)
        self.assertEqual(Certificado.objects.get(nombre_comun='nuevo.example.org').importe_anual, Decimal('120.50'))

    def test_el_desplegable_no_ofrece_a_quien_ya_no_esta(self):
        d = self.d
        Contacto.objects.filter(pk=d.inigo.pk).update(activo=False)        # se ha ido (Contacto.RETIRADOS)
        ofrecidos = self.abre(url_de(Certificado, 'nuevo')).context['form'].fields['responsable'].queryset
        self.assertNotIn(d.inigo, ofrecidos)
        self.assertIn(d.lucia, ofrecidos)
        # el que ya lo tiene lo sigue ofreciendo (para poder cambiarlo)
        Certificado.objects.filter(pk=d.certificado.pk).update(responsable=d.inigo)
        ofrecidos = self.abre(url_de(Certificado, 'editar', d.certificado.pk)).context['form'] \
            .fields['responsable'].queryset
        self.assertIn(d.inigo, ofrecidos)


class SinConsultasDeMas(ConsultasFijas):
    def crea(self, desde, cuantas):
        """Renovaciones del certificado que caduca pronto, con proveedor, nº de serie y huella."""
        d = self.d
        for i in range(desde, desde + cuantas):
            Certificado.objects.create(nombre_comun=f'web{i}.example.org', caducidad=HOY + timedelta(days=30 + i),
                                       proveedor=d.proveedor, sustituye_a=d.certificado_pronto,
                                       num_serie=f'{i:04X}', huella=f'{i:064X}', renovacion='automatica')

    def test_lista_y_ficha(self):
        d = self.d
        self.no_crecen([LISTA, f'{LISTA}?situacion=renovar', f'{LISTA}?proveedor={d.proveedor.pk}',
                        f'{LISTA}?sustituye_a={d.certificado_pronto.pk}', f'{LISTA}?q=00:00:00',
                        d.certificado_pronto.get_absolute_url()], self.crea)
