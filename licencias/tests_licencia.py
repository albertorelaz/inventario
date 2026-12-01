"""
Pruebas del modelo de la licencia: el proveedor del catálogo
(PROTECT); la clave producto + nº de contrato o referencia sin mayúsculas, con el contrato vacío como uno más; la que se
renueva sola en Inicio y en el filtro «Por renovar»; el departamento y la aplicación (se dejan borrar); el importe, la
periodicidad y el coste anual con su suma al pie de la lista; las opciones de «Estado» con los días de aviso del
momento; y el desplegable de responsable sin las personas que ya no están. Licencias y fabricantes inventados
(«Suite ofimática E3», «Acme»).
"""
from datetime import timedelta
from decimal import Decimal

from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction
from django.urls import reverse
from django.utils import timezone

from aplicaciones.models import Aplicacion
from certificados.models import Certificado
from importacion import tests as pruebas
from importacion.plantillas import POR_CLAVE
from nucleo.ficha import url_de
from nucleo.models import Ajustes, Proveedor
from nucleo.pruebas import ConsultasFijas, PruebaWeb
from personas.models import Contacto, GrupoContactos

from .models import Licencia, LicenciaEvent, Periodicidad

HOY = timezone.localdate()
LISTA = reverse('licencias:licencia_lista')


def columna(titulo):
    """La columna de la plantilla Licencias por su título (no por su posición: el motor puede añadir otras)."""
    return next(c for c in POR_CLAVE['licencias'].columnas if c.titulo == titulo)


class ProveedorDelCatalogo(PruebaWeb):
    sube, comprueba, huella, filas, importa = (pruebas.Importar.sube, pruebas.Importar.comprueba,
                                               pruebas.Importar.huella, pruebas.Importar.filas, pruebas.Importar.importa)

    def test_no_se_borra_mientras_lo_usa_y_su_relacionado(self):
        d = self.d
        d.licencia_pronto.proveedor = d.proveedor
        d.licencia_pronto.save()
        r = self.client.post(url_de(Proveedor, 'borrar', d.proveedor.pk), follow=True)
        self.assertContains(r, f'No se puede borrar: lo usan Licencia «{self.d.licencia_pronto.producto}»')
        self.assertTrue(Proveedor.objects.filter(pk=d.proveedor.pk).exists())
        r = self.abre(d.proveedor.get_absolute_url())
        self.assertContains(r, f'{LISTA}?proveedor={d.proveedor.pk}')
        r = self.abre(f'{LISTA}?proveedor={d.proveedor.pk}')
        self.assertEqual(list(r.context['table'].data), [d.licencia_pronto])
        self.assertContains(r, 'Proveedor: Soporte Ejemplo S.L.')                   # el chip del filtro oculto
        self.assertContains(r, f'{url_de(Licencia, "nuevo")}?proveedor={d.proveedor.pk}')   # «Añadir» lo trae puesto
        # el buscador de la lista y el de arriba lo encuentran por el nombre del proveedor (sin tildes ni mayúsculas)
        self.assertEqual(list(self.abre(f'{LISTA}?q=soporte ejemplo').context['table'].data), [d.licencia_pronto])
        self.assertContains(self.abre(reverse('buscar') + '?q=soporte ejemplo'), self.d.licencia_pronto.producto)

    def test_formulario_y_ficha(self):
        d = self.d
        r = self.abre(url_de(Licencia, 'nuevo'))
        self.assertIn(d.proveedor, r.context['form'].fields['proveedor'].queryset)
        r = self.client.post(url_de(Licencia, 'nuevo'), {'producto': 'Suite ofimática E3', 'tipo': 'suscripcion',
                                                         'proveedor': d.proveedor.pk})
        suite = Licencia.objects.get(producto='Suite ofimática E3')
        self.assertRedirects(r, suite.get_absolute_url())
        self.assertEqual(suite.proveedor, d.proveedor)
        self.assertContains(self.abre(suite.get_absolute_url()),
                            f'<a href="{d.proveedor.get_absolute_url()}">Soporte Ejemplo S.L.</a>', html=True)

    def test_importar_con_el_proveedor_del_catalogo_o_uno_nuevo(self):
        hojas = {'Licencias': [['Producto *', 'Proveedor', 'Nº de contrato o referencia'],
                               ['Suite ofimática E3', 'soporte ejemplo s.l.', 'EXP-2026-0501'],
                               ['Gestor Acme', 'Distribuidora Acme', '']]}
        importacion, analisis = self.comprueba(hojas)
        suite, gestor = self.filas(analisis, 'Licencias')
        self.assertEqual((suite.estado, suite.avisos), ('nueva', []))
        self.assertEqual((gestor.estado, gestor.avisos), ('nueva', ['Se creará el proveedor «Distribuidora Acme».']))
        self.importa(importacion)
        self.assertEqual(Licencia.objects.get(producto='Suite ofimática E3').proveedor, self.d.proveedor)
        self.assertEqual(str(Licencia.objects.get(producto='Gestor Acme').proveedor), 'Distribuidora Acme')
        # la columna: del catálogo, se puede escribir otro
        self.assertTrue(columna('Proveedor').abierta)
        self.assertIn('se crea', columna('Proveedor').ayuda)


class Clave(PruebaWeb):
    """Producto + nº de contrato o referencia, sin mirar las mayúsculas; el contrato vacío, un valor más."""
    MENSAJE = ('Ya hay una licencia de ese producto con el mismo nº de contrato o referencia (vacío también cuenta): '
               'pon otro para distinguirlas.')

    def test_en_la_base_y_al_validar(self):
        Licencia.objects.create(producto='Suite ofimática E3', contrato='EXP-2026-0001')
        Licencia.objects.create(producto='Suite ofimática E3')
        for producto, contrato in (('SUITE OFIMÁTICA E3', 'exp-2026-0001'), ('suite ofimática e3', '')):
            with self.subTest(contrato=contrato):
                with self.assertRaises(ValidationError) as e:
                    Licencia(producto=producto, contrato=contrato).full_clean()
                self.assertEqual(e.exception.messages, [self.MENSAJE])
                with transaction.atomic(), self.assertRaises(IntegrityError):
                    Licencia.objects.create(producto=producto, contrato=contrato)
        # con otro contrato, u otro producto, sí
        Licencia(producto='Suite ofimática E3', contrato='EXP-2026-0002').full_clean()
        Licencia(producto='Suite ofimática E5').full_clean()

    def test_formulario_y_textos(self):
        Licencia.objects.create(producto='Suite ofimática E3', contrato='EXP-2026-0001')
        r = self.client.post(url_de(Licencia, 'nuevo'), {'producto': 'suite ofimática e3', 'tipo': 'suscripcion',
                                                         'contrato': 'EXP-2026-0001'})
        self.assertContains(r, self.MENSAJE)
        campo = Licencia._meta.get_field('contrato')
        self.assertEqual(campo.verbose_name, 'nº de contrato o referencia')
        self.assertIn('nº de circuito', campo.help_text)
        self.assertIn('nº de circuito', columna('Nº de contrato o referencia').ayuda)

    def test_los_datos_de_prueba_y_de_ejemplo_no_chocan(self):
        claves = [(l.producto.lower(), l.contrato.lower()) for l in Licencia.objects.all()]
        self.assertEqual(len(claves), len(set(claves)))


class SeRenuevaSola(PruebaWeb):
    """Mientras no caduca, «Caduca pronto» en azul con la marca, fuera de las pendientes de Inicio y dentro del
    filtro «Por renovar»; caducada, como cualquiera."""

    def pendiente(self):
        return next(p for p in self.abre('/').context['pendientes'] if p['texto'] == 'Licencias por renovar')

    def test_en_inicio_y_en_el_filtro(self):
        d = self.d
        self.assertEqual(self.pendiente()['n'], 2)          # la caducada y la que caduca pronto
        Licencia.objects.filter(pk=d.licencia_pronto.pk).update(se_renueva_sola=True)
        pronto = Licencia.objects.get(pk=d.licencia_pronto.pk)
        self.assertEqual((pronto.estado, pronto.color_estado(), pronto.get_estado_display()),
                         ('pronto', 'blue', 'Caduca pronto · se renueva sola'))
        self.assertEqual(list(Licencia.por_renovar()), [d.licencia_caducada])
        self.assertEqual((self.pendiente()['n'], self.pendiente()['color']), (1, 'red'))
        r = self.abre(f'{LISTA}?situacion=renovar')
        self.assertEqual({l.pk for l in r.context['table'].data}, {d.licencia_caducada.pk, d.licencia_pronto.pk})
        self.assertContains(r, '<span class="badge bg-blue-lt">Caduca pronto · se renueva sola</span>', html=True)
        self.assertContains(self.abre(pronto.get_absolute_url()), 'se renueva sola')
        # el filtro de la lista
        r = self.abre(f'{LISTA}?se_renueva_sola=true')
        self.assertEqual(list(r.context['table'].data), [pronto])

    def test_caducada_como_cualquiera(self):
        d = self.d
        Licencia.objects.filter(pk=d.licencia_caducada.pk).update(se_renueva_sola=True)
        caducada = Licencia.objects.get(pk=d.licencia_caducada.pk)
        self.assertEqual((caducada.color_estado(), caducada.get_estado_display()), ('red', 'Caducada'))
        self.assertEqual((self.pendiente()['n'], self.pendiente()['color']), (2, 'red'))
        # y la que no caduca pronto tampoco lleva la marca
        Licencia.objects.filter(pk=d.licencia_perpetua.pk).update(se_renueva_sola=True)
        perpetua = Licencia.objects.get(pk=d.licencia_perpetua.pk)
        self.assertEqual((perpetua.color_estado(), perpetua.get_estado_display()), ('green', 'En vigor'))


class DepartamentoYAplicacion(PruebaWeb):
    """El departamento y la aplicación de una licencia; se dejan borrar (la licencia se queda sin ese dato)."""

    def setUp(self):
        super().setUp()
        d = self.d
        self.suite = Licencia.objects.create(producto='Suite ofimática E3', departamento=d.grupo,
                                             para_la_aplicacion=d.wiki)

    def test_formulario_ficha_filtros_y_relacionado(self):
        d = self.d
        otro = GrupoContactos.objects.create(nombre='Contabilidad de pruebas')
        r = self.client.post(url_de(Licencia, 'nuevo'), {'producto': 'Gestor Acme', 'tipo': 'suscripcion',
                                                         'departamento': otro.pk, 'para_la_aplicacion': d.portal.pk})
        gestor = Licencia.objects.get(producto='Gestor Acme')
        self.assertRedirects(r, gestor.get_absolute_url())
        self.assertEqual((gestor.departamento, gestor.para_la_aplicacion), (otro, d.portal))
        ficha = self.abre(self.suite.get_absolute_url())
        self.assertContains(ficha, f'<a href="{d.grupo.get_absolute_url()}">{d.grupo}</a>', html=True)
        self.assertContains(ficha, f'<a href="{d.wiki.get_absolute_url()}">WIKI</a>', html=True)
        for objeto, filtro, texto in ((d.grupo, 'departamento', 'Licencias (del departamento)'),
                                      (d.wiki, 'para_la_aplicacion', 'Licencias (para la aplicación)')):
            with self.subTest(filtro):
                relacionados = self.abre(objeto.get_absolute_url()).context['relacionados']
                fila = next(x for x in relacionados if x['texto'] == texto)
                self.assertEqual((fila['n'], fila['url']), (1, f'{LISTA}?{filtro}={objeto.pk}'))
                r = self.abre(fila['url'])
                self.assertEqual(list(r.context['table'].data), [self.suite])
                self.assertContains(r, f'{url_de(Licencia, "nuevo")}?{filtro}={objeto.pk}')

    def test_se_dejan_borrar(self):
        d = self.d
        self.client.post(url_de(Aplicacion, 'borrar', d.wiki.pk))
        self.assertFalse(Aplicacion.objects.filter(pk=d.wiki.pk).exists())
        self.client.post(url_de(GrupoContactos, 'borrar', d.grupo.pk))
        self.assertFalse(GrupoContactos.objects.filter(pk=d.grupo.pk).exists())
        self.suite.refresh_from_db()
        self.assertEqual((self.suite.departamento, self.suite.para_la_aplicacion), (None, None))
        # lo que tenía sigue en su historial (la foto de antes apunta a ellos)
        self.assertEqual(LicenciaEvent.objects.filter(pgh_obj_id=self.suite.pk, departamento_id=d.grupo.pk,
                                                      para_la_aplicacion_id=d.wiki.pk).count(), 1)


class ImporteYCosteAnual(PruebaWeb):
    """El importe es lo de cada pago; la periodicidad, vacía al crear, Anual (Único si es perpetua); el coste
    anual, el importe pasado a un año (vacío en Único, que no suma), en la ficha, en la lista con su suma y al exportar."""

    def test_periodicidad_vacia_al_crear(self):
        self.assertEqual(Licencia.objects.create(producto='Suite ofimática E3').periodicidad, Periodicidad.ANUAL)
        self.assertEqual(Licencia.objects.create(producto='Gestor Acme', tipo='perpetua').periodicidad,
                         Periodicidad.UNICO)
        self.assertEqual(Licencia.objects.create(producto='Mapas Acme', tipo='perpetua',
                                                 periodicidad='mensual').periodicidad, Periodicidad.MENSUAL)
        self.assertEqual(self.d.licencia_perpetua.periodicidad, Periodicidad.UNICO)
        # en el formulario, igual
        self.client.post(url_de(Licencia, 'nuevo'), {'producto': 'Antivirus Acme', 'tipo': 'perpetua',
                                                     'periodicidad': ''})
        self.assertEqual(Licencia.objects.get(producto='Antivirus Acme').periodicidad, Periodicidad.UNICO)

    def test_coste_anual(self):
        casos = {'mensual': Decimal('1200.00'), 'trimestral': Decimal('400.00'), 'semestral': Decimal('200.00'),
                 'anual': Decimal('100.00'), 'unico': None}
        for periodicidad, coste in casos.items():
            with self.subTest(periodicidad):
                lic = Licencia(producto='Suite ofimática E3', importe_anual=Decimal('100'), periodicidad=periodicidad)
                self.assertEqual(lic.coste_anual, coste)
        self.assertIsNone(Licencia(producto='Sin importe', periodicidad='mensual').coste_anual)
        self.assertEqual(Licencia(producto='Sin periodicidad', importe_anual=Decimal('50.5')).coste_anual,
                         Decimal('50.50'))
        self.assertEqual(Licencia(producto='Perpetua', tipo='perpetua', importe_anual=Decimal('50')).coste_anual, None)
        self.assertEqual(Licencia(importe_anual=Decimal('1250.5'), periodicidad='mensual').coste_anual_texto(),
                         '15.006,00 €')
        # lo dicen los campos y las columnas
        importe = Licencia._meta.get_field('importe_anual')
        self.assertEqual((importe.verbose_name, importe.help_text),
                         ('importe', 'Lo de cada pago según la periodicidad; en las perpetuas, el pago único.'))
        self.assertEqual(Licencia.IMPORTES, ('importe_anual', 'coste_anual'))
        self.assertEqual(Licencia.SOLO_EXPORTACION, [('Coste anual', 'coste_anual')])
        self.assertEqual(columna('Importe').campo, 'importe_anual')
        # la moneda es la de Ajustes: ningún título la lleva
        self.assertEqual([c.titulo for c in POR_CLAVE['licencias'].columnas if '€' in c.titulo], [])

    def test_ficha_lista_y_suma_de_lo_filtrado(self):
        crea = Licencia.objects.create
        mensual = crea(producto='Suite ofimática E3', importe_anual=Decimal('10.50'), periodicidad='mensual',
                       tipo='soporte')
        crea(producto='Gestor Acme', importe_anual=Decimal('1000'), tipo='soporte')
        crea(producto='Mapas Acme', importe_anual=Decimal('5000'), tipo='perpetua')         # único: no suma
        ficha = self.abre(mensual.get_absolute_url())
        coste = next(c for c in ficha.context['campos'] if c['etiqueta'] == 'Coste anual')
        self.assertEqual((coste['valor'], coste['vacio']), ('126,00 €', False))
        campos = [c['etiqueta'] for c in ficha.context['campos']]
        self.assertEqual(campos[campos.index('Importe'):campos.index('Importe') + 3],
                         ['Importe', 'Periodicidad del pago', 'Coste anual'])
        r = self.abre(f'{LISTA}?tipo=soporte')
        self.assertContains(r, '<span class="text-secondary small">Suma</span> 1.126,00 €', html=True)
        self.assertContains(r, '126,00 €')
        # la suma es de todo lo filtrado, no de la página que se ve
        r = self.abre(f'{LISTA}?tipo=soporte&per_page=1')
        self.assertContains(r, '<span class="text-secondary small">Suma</span> 1.126,00 €', html=True)
        r = self.abre(f'{LISTA}?tipo=perpetua')
        self.assertContains(r, '<span class="text-secondary small">Suma</span> 0,00 €', html=True)
        # se ordena por él (los que no tienen, al final)
        r = self.abre(f'{LISTA}?tipo=soporte&sort=-coste_anual')
        self.assertEqual([l.producto for l in r.context['table'].data][:2], ['Gestor Acme', 'Suite ofimática E3'])
        # el filtro de la periodicidad
        r = self.abre(f'{LISTA}?periodicidad=mensual')
        self.assertEqual(list(r.context['table'].data), [mensual])


class SinConsultasDeMas(ConsultasFijas):
    def crea(self, desde, cuantas):
        d = self.d
        for i in range(desde, desde + cuantas):
            Licencia.objects.create(producto=f'Producto {i}', importe_anual=Decimal(i + 1), periodicidad='trimestral',
                                    proveedor=d.proveedor, departamento=d.grupo, para_la_aplicacion=d.wiki,
                                    caducidad=HOY + timedelta(days=i), se_renueva_sola=bool(i % 2))

    def test_lista_con_su_suma_y_ficha(self):
        self.no_crecen([LISTA, f'{LISTA}?sort=coste_anual', f'{LISTA}?situacion=renovar&se_renueva_sola=true',
                        f'{LISTA}?proveedor={self.d.proveedor.pk}', self.d.licencia_pronto.get_absolute_url()],
                       self.crea)


class Situaciones(PruebaWeb):
    """Las opciones del filtro «Estado» se calculan al pintar la página: dicen los días de aviso de ese momento (los de
    Ajustes)."""

    def test_con_los_dias_del_momento(self):
        ajustes = Ajustes.objects.filter(pk=Ajustes.actuales().pk)
        for modelo in (Licencia, Certificado):
            with self.subTest(modelo.__name__):
                url = url_de(modelo, 'lista')
                for dias in (30, 90):
                    ajustes.update(dias_aviso=dias)
                    opciones = dict(self.abre(url).context['filter'].form.fields['situacion'].choices)
                    self.assertIn(f'caduca en {dias} días', opciones['renovar'])


class Responsable(PruebaWeb):
    def test_el_desplegable_no_ofrece_a_quien_ya_no_esta(self):
        d = self.d
        Contacto.objects.filter(pk=d.inigo.pk).update(activo=False)        # se ha ido (Contacto.RETIRADOS)
        ofrecidos = self.abre(url_de(Licencia, 'nuevo')).context['form'].fields['responsable'].queryset
        self.assertNotIn(d.inigo, ofrecidos)
        self.assertIn(d.lucia, ofrecidos)
        # la que ya lo tiene lo sigue ofreciendo (para poder cambiarlo)
        Licencia.objects.filter(pk=d.licencia_perpetua.pk).update(responsable=d.inigo)
        ofrecidos = self.abre(url_de(Licencia, 'editar', d.licencia_perpetua.pk)).context['form'] \
            .fields['responsable'].queryset
        self.assertIn(d.inigo, ofrecidos)
