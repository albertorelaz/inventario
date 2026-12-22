"""
Pruebas de las personas con sus datos nuevos: el login y el correo sin mayúsculas, el login sin espacios, comas ni
puntos y comas, la clave con la que se reconoce a cada una (login, código o correo, sin repetirse), Activo y la
fecha de baja, los desplegables sin las que ya no están, la lista y sus filtros, la empresa (un proveedor que
no se deja borrar) y su tarjeta «Contactos», la sede y la ubicación, el formulario, la ficha y la plantilla.
"""
import datetime
from unittest import mock

from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction
from django.db.models import ProtectedError
from django.urls import reverse
from django.utils import timezone

from licencias.models import AsignacionLicencia
from maquinas.formularios import MaquinaFormulario
from nucleo.ficha import url_de
from nucleo.menu import MENU
from nucleo.models import Proveedor
from nucleo.pruebas import ConsultasFijas
from perifericos.formularios import PerifericoFormulario
from perifericos.models import Periferico
from ubicaciones.models import Sede, Ubicacion
from ubicaciones.tests_catalogo import ConCSV
from ubicaciones.tests_sedes import columnas, sin_ids

from .models import Contacto, ContactoEvent

HOY = datetime.date(2026, 3, 10)


def datos(**cambios):
    """Lo que manda el formulario de una persona nueva (con Activo marcado, como sale)."""
    return {'nombre': 'Ana Prueba', 'login': 'ana.prueba', 'tipo': 'plantilla', 'activo': 'on', **cambios}


class LoginYCorreo(ConCSV):
    def test_sin_mayusculas_ni_espacios_a_los_lados(self):
        c = Contacto(nombre='Ana Prueba', login='  Ana.Prueba ', correo='Ana.Prueba@Example.ORG', codigo=' E-1 ')
        c.full_clean()
        self.assertEqual((c.login, c.correo, c.codigo), ('ana.prueba', 'ana.prueba@example.org', 'E-1'))
        c = Contacto(nombre='Sin login', login='  ')
        c.full_clean()
        self.assertIsNone(c.login)                       # vacío: sin login (no un login vacío que se repetiría)

    def test_login_unico_sin_mayusculas(self):
        with self.assertRaisesMessage(ValidationError, 'Ya hay una persona con ese login (aunque cambien las '
                                                       'mayúsculas): «lucia.pruebas · Lucía Pruebas».'):
            Contacto(nombre='Otra Lucía', login='LUCIA.Pruebas').full_clean()
        r = self.client.post(url_de(Contacto, 'nuevo'), datos(login='Lucia.Pruebas'))
        self.assertContains(r, 'Ya hay una persona con ese login')
        with self.assertRaises(IntegrityError), transaction.atomic():      # también en la base de datos
            Contacto.objects.create(nombre='Otra Lucía', login='LUCIA.PRUEBAS')
        # sin login, las que hagan falta
        Contacto.objects.create(nombre='Sin login 1')
        Contacto.objects.create(nombre='Sin login 2')

    def test_login_sin_espacios_comas_ni_puntos_y_comas(self):
        for login, quita in (('ana prueba', 'Quita los espacios'), ('ana,prueba', 'Quita las comas'),
                             ('ana;prueba', 'Quita los puntos y comas'),
                             ('ana, prueba;x', 'Quita los espacios, las comas y los puntos y comas')):
            with self.subTest(login=login), self.assertRaisesMessage(ValidationError, quita):
                Contacto(nombre='Ana Prueba', login=login).full_clean()
        r = self.client.post(url_de(Contacto, 'nuevo'), datos(login='ana,prueba'))
        self.assertContains(r, 'Quita las comas: el login va sin espacios, comas ni puntos y comas')
        self.assertFalse(Contacto.objects.filter(nombre='Ana Prueba').exists())

    def test_correo_en_minusculas_desde_la_web(self):
        r = self.client.post(url_de(Contacto, 'nuevo'), datos(correo='Ana.Prueba@Example.org'))
        self.assertEqual(r.status_code, 302)
        self.assertEqual(Contacto.objects.get(login='ana.prueba').correo, 'ana.prueba@example.org')


class ClaveDeLaPersona(ConCSV):
    """Cada persona se reconoce por el primero que tenga de login, código y correo, sin mayúsculas: no puede ser el de
    otra."""

    def test_el_correo_de_una_sin_login_no_puede_ser_el_login_de_otra(self):
        Contacto.objects.create(nombre='Luis Ortega', login='luis.ortega@example.org')
        with self.assertRaisesMessage(ValidationError, '«luis.ortega@example.org» es el login de '
                                                       '«luis.ortega@example.org · Luis Ortega»'):
            Contacto(nombre='Luis Ortega Calvo', correo='Luis.Ortega@example.org').full_clean()
        sin_login = Contacto.objects.create(nombre='Ana sin login', correo='ana@example.org')
        with self.assertRaisesMessage(ValidationError, '«ana@example.org» es el correo de «Ana sin login»'):
            Contacto(nombre='Otra Ana', login='ana@example.org').full_clean()
        with self.assertRaises(IntegrityError), transaction.atomic():      # también en la base de datos
            Contacto.objects.create(nombre='Otra Ana', login='ANA@example.org')
        # con login, el correo puede ser el de otra (se reconoce por el login)
        Contacto(nombre='Ana con login', login='ana.login', correo=sin_login.correo).full_clean()

    def test_el_codigo_cuenta_si_no_hay_login(self):
        Contacto.objects.create(nombre='Externo 1', codigo='PRV-7')
        with self.assertRaisesMessage(ValidationError, '«prv-7» es el código de «Externo 1»'):
            Contacto(nombre='Externo 2', codigo='prv-7').full_clean()
        # el código no es único por sí solo: con login, se reconoce por él
        Contacto(nombre='Empleada', login='empleada.uno', codigo='PRV-7').full_clean()
        # ni se mira el correo si hay código
        Contacto(nombre='Externo 3', codigo='PRV-8', correo='lucia.pruebas@example.org').full_clean()

    def test_el_error_en_el_formulario(self):
        Contacto.objects.create(nombre='Externo 1', codigo='PRV-7')
        r = self.client.post(url_de(Contacto, 'nuevo'), datos(login='', codigo='PRV-7'))
        self.assertContains(r, '«PRV-7» es el código de «Externo 1»')

    def test_sin_ninguno_vale(self):
        Contacto.objects.create(nombre='Nadie')
        Contacto(nombre='Nadie más').full_clean()


class ActivoYFechaDeBaja(ConCSV):
    def test_la_fecha_de_baja_se_pone_sola_y_se_vacia_al_volver(self):
        ana = Contacto.objects.create(nombre='Ana Prueba', login='ana.prueba')
        self.assertIsNone(ana.fecha_baja)
        with mock.patch('django.utils.timezone.localdate', return_value=HOY):
            ana.activo = False
            ana.save()
        ana.refresh_from_db()
        self.assertEqual(ana.fecha_baja, HOY)
        ana.activo = True
        ana.save()
        ana.refresh_from_db()
        self.assertIsNone(ana.fecha_baja)
        # el historial guarda la que tenía
        self.assertIn(HOY, ContactoEvent.objects.filter(pgh_obj=ana).values_list('fecha_baja', flat=True))

    def test_si_ya_tiene_fecha_no_se_toca(self):
        ana = Contacto.objects.create(nombre='Ana Prueba', login='ana.prueba')
        ana.activo, ana.fecha_baja = False, datetime.date(2025, 12, 31)
        ana.save()
        ana.refresh_from_db()
        self.assertEqual(ana.fecha_baja, datetime.date(2025, 12, 31))
        # y se puede cambiar a mano
        ana.fecha_baja = datetime.date(2026, 1, 15)
        ana.save()
        ana.refresh_from_db()
        self.assertEqual(ana.fecha_baja, datetime.date(2026, 1, 15))

    def test_lo_que_se_da_de_alta_sin_estar_entra_como_viene(self):
        ida = Contacto.objects.create(nombre='Se fue', login='se.fue', activo=False)
        self.assertIsNone(Contacto.objects.get(pk=ida.pk).fecha_baja)

    def test_desde_la_web(self):
        r = self.client.post(url_de(Contacto, 'editar', self.d.inigo.pk),
                             {'nombre': self.d.inigo.nombre, 'login': self.d.inigo.login, 'tipo': 'plantilla'})
        self.assertEqual(r.status_code, 302)
        self.d.inigo.refresh_from_db()
        self.assertEqual((self.d.inigo.activo, self.d.inigo.fecha_baja), (False, timezone.localdate()))
        r = self.abre(self.d.inigo.get_absolute_url())
        self.assertContains(r, f'Ya no está desde el {timezone.localdate():%d/%m/%Y}')


class DesplegablesSinLasQueYaNoEstan(ConCSV):
    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        Contacto.objects.filter(pk=cls.d.inigo.pk).update(activo=False)

    def test_periferico_maquina_y_sede(self):
        from ubicaciones.formularios import SedeFormulario
        for formulario, campo in ((PerifericoFormulario(), 'responsable'), (MaquinaFormulario(), 'responsable'),
                                  (SedeFormulario(), 'responsable')):
            with self.subTest(formulario=type(formulario).__name__):
                opciones = list(formulario.fields[campo].queryset)
                self.assertIn(self.d.lucia, opciones)
                self.assertNotIn(self.d.inigo, opciones)

    def test_lo_que_ya_la_tiene_la_sigue_ofreciendo_con_un_aviso(self):
        monitor = Periferico.objects.create(tipo=self.d.tipo_monitor, num_inventario='MON-0099', responsable=self.d.inigo)
        formulario = PerifericoFormulario(instance=monitor)
        self.assertIn(self.d.inigo, formulario.fields['responsable'].queryset)
        self.assertIn('ya no está; para lo nuevo ya no se ofrece', formulario.fields['responsable'].help_text)
        r = self.client.post(url_de(Periferico, 'nuevo'), {'tipo': self.d.tipo_monitor.pk, 'estado': 'en_uso',
                                                           'num_inventario': 'MON-0100', 'responsable': self.d.inigo.pk})
        self.assertContains(r, 'Esa opción no se puede elegir: ya no está o no existe.')


class ListaYFiltros(ConCSV):
    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        cls.norte = Sede.objects.create(nombre='Sede norte')
        cls.empresa = Proveedor.objects.create(nombre='Externa Ejemplo S.L.')
        cls.ida = Contacto.objects.create(nombre='Persona Que Se Fue', login='se.fue', codigo='E-0099', activo=False,
                                          fecha_baja=datetime.date(2025, 6, 30))
        cls.externa = Contacto.objects.create(nombre='Técnica Externa', codigo='PRV-12', tipo='externa',
                                              empresa=cls.empresa, sede=cls.norte, ubicacion=cls.d.cpd)

    def nombres(self, filtros=''):
        r = self.abre(url_de(Contacto, 'lista') + filtros)
        return r, sorted(c.nombre for c in r.context['table'].data)

    def test_por_defecto_sin_las_que_ya_no_estan(self):
        r, nombres = self.nombres()
        self.assertEqual(nombres, ['Lucía Pruebas', 'Técnica Externa', 'Íñigo Ejemplo'])
        self.assertNotContains(r, 'Ya no está')
        r, nombres = self.nombres('?activo=no')
        self.assertEqual(nombres, ['Persona Que Se Fue'])
        self.assertContains(r, 'Ya no está')
        _, nombres = self.nombres('?activo=todas')
        self.assertEqual(len(nombres), 4)
        # también al exportar lo que se ve
        texto = self.abre(url_de(Contacto, 'exportar') + '?formato=csv').content.decode('utf-8-sig')
        self.assertNotIn('Persona Que Se Fue', texto)
        texto = self.abre(url_de(Contacto, 'exportar') + '?formato=csv&activo=todas').content.decode('utf-8-sig')
        self.assertIn('Persona Que Se Fue', texto)

    def test_columnas_codigo_tipo_y_sede(self):
        r = self.abre(url_de(Contacto, 'lista'))
        for texto in ('PRV-12', 'Externa', f'<a href="{self.norte.get_absolute_url()}">Sede norte</a>'):
            self.assertContains(r, texto)

    def test_filtros(self):
        for filtros, esperadas in ((f'?sede={self.norte.pk}', ['Técnica Externa']),
                                   ('?tipo=externa', ['Técnica Externa']),
                                   ('?tipo=plantilla', ['Lucía Pruebas', 'Íñigo Ejemplo']),
                                   (f'?empresa={self.empresa.pk}', ['Técnica Externa']),
                                   (f'?ubicacion={self.d.cpd.pk}', ['Técnica Externa']),
                                   ('?q=prv-12', ['Técnica Externa']),
                                   ('?q=e-0099&activo=todas', ['Persona Que Se Fue'])):
            with self.subTest(filtros=filtros):
                self.assertEqual(self.nombres(filtros)[1], esperadas)
        r = self.abre(url_de(Contacto, 'lista') + f'?empresa={self.empresa.pk}')
        self.assertContains(r, 'Empresa: Externa Ejemplo S.L.')           # su etiqueta, con la X para quitarla
        self.assertIn(f'empresa={self.empresa.pk}', r.context['url_nuevo'])        # «Añadir» ya la trae
        r = self.abre(url_de(Contacto, 'lista') + f'?ubicacion={self.d.cpd.pk}')
        self.assertContains(r, 'Ubicación: Sede central · CPD')

    def test_la_tarjeta_relacionado_cuenta_todas_y_lleva_a_todas(self):
        Contacto.objects.filter(pk=self.ida.pk).update(sede=self.norte)
        r = self.abre(self.norte.get_absolute_url())
        tarjeta = next(t for t in r.context['relacionados'] if t['texto'] == 'Personas')
        self.assertEqual(tarjeta['n'], 2)
        self.assertEqual(sorted(c.nombre for c in self.abre(tarjeta['url']).context['table'].data),
                         ['Persona Que Se Fue', 'Técnica Externa'])

    def test_menu(self):
        seccion = next(entradas for titulo, _, entradas in MENU if titulo == 'Personas')
        self.assertEqual([e[0] for e in seccion][:2], ['Personas', 'Grupos de personas'])
        r = self.abre(url_de(Contacto, 'lista'))
        self.assertContains(r, '<title>Personas')


class EmpresaSedeYUbicacion(ConCSV):
    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        cls.empresa = Proveedor.objects.create(nombre='Externa Ejemplo S.L.')
        cls.norte = Sede.objects.create(nombre='Sede norte')
        cls.puesto = Ubicacion.objects.create(sede=cls.norte, nombre='Planta 1')
        cls.externa = Contacto.objects.create(nombre='Técnica Externa', login='tecnica.externa', tipo='externa',
                                              empresa=cls.empresa, sede=cls.norte, ubicacion=cls.d.cpd)

    def test_la_empresa_no_se_deja_borrar(self):
        self.puesto.delete()
        with self.assertRaises(ProtectedError):
            self.empresa.delete()
        r = self.client.post(url_de(Proveedor, 'borrar', self.empresa.pk), follow=True)
        self.assertContains(r, 'No se puede borrar: lo usan Persona «tecnica.externa · Técnica Externa».')
        # la ubicación tampoco; la sede sí, y la persona se queda sin ella
        with self.assertRaises(ProtectedError):
            self.d.cpd.delete()
        self.norte.delete()
        self.externa.refresh_from_db()
        self.assertIsNone(self.externa.sede)

    def test_la_tarjeta_contactos_del_proveedor(self):
        Contacto.objects.create(nombre='Otra Externa', empresa=self.empresa, activo=False)
        r = self.abre(self.empresa.get_absolute_url())
        self.assertEqual(sorted(c.nombre for c in r.context['contactos']), ['Otra Externa', 'Técnica Externa'])
        self.assertContains(r, 'Contactos')
        self.assertContains(r, f'href="{self.externa.get_absolute_url()}"')
        r = self.abre(self.d.proveedor.get_absolute_url())
        self.assertContains(r, 'Todavía no hay ninguna persona de este proveedor.')

    def test_tipo_y_empresa_van_sueltos(self):
        """Una externa puede no tener empresa y una de plantilla puede tenerla."""
        Contacto(nombre='Externa sin empresa', tipo='externa').full_clean()
        Contacto(nombre='De plantilla con empresa', tipo='plantilla', empresa=self.empresa).full_clean()

    def test_formulario_y_ficha(self):
        r = self.abre(url_de(Contacto, 'nuevo'))
        formulario = r.context['form']
        for campo in ('codigo', 'tipo', 'empresa', 'sede', 'ubicacion', 'fecha_alta', 'activo', 'fecha_baja'):
            self.assertIn(campo, formulario.fields)
        self.assertEqual(formulario['tipo'].value(), 'plantilla')
        self.assertTrue(formulario['activo'].value())
        # la ubicación, con su sede en el desplegable (puede ser de otra)
        self.assertIn('Sede norte · Planta 1', [t for _, t in formulario.fields['ubicacion'].choices])
        r = self.client.post(url_de(Contacto, 'nuevo'), datos(
            codigo='E-0042', tipo='externa', empresa=self.empresa.pk, sede=self.d.sede.pk, ubicacion=self.puesto.pk,
            fecha_alta='2026-01-15', correo='ana.prueba@example.org', cargo='Técnica de sistemas'))
        self.assertEqual(r.status_code, 302)
        ana = Contacto.objects.get(login='ana.prueba')
        self.assertEqual((ana.codigo, ana.tipo, ana.empresa, ana.sede, ana.ubicacion, ana.fecha_alta, ana.activo),
                         ('E-0042', 'externa', self.empresa, self.d.sede, self.puesto, datetime.date(2026, 1, 15), True))
        r = self.abre(ana.get_absolute_url())
        self.assertContains(r, f'<a href="{self.empresa.get_absolute_url()}">Externa Ejemplo S.L.</a>', html=True)
        # su ubicación es de otra sede: con la suya delante
        self.assertContains(r, f'<a href="{self.puesto.get_absolute_url()}">Sede norte · Planta 1</a>', html=True)
        self.assertContains(r, '15/01/2026')
        self.assertNotContains(r, 'Ya no está')
        r = self.abre(self.externa.get_absolute_url())
        self.assertContains(r, f'<a href="{self.d.cpd.get_absolute_url()}">Sede central · CPD</a>', html=True)


class PlantillaDeUsuarios(ConCSV):
    """La plantilla de las personas con los datos nuevos (su hoja, su identificación y la empresa que se crea si falta:
    tests_plantilla.py)."""

    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        cls.empresa = Proveedor.objects.create(nombre='Externa Ejemplo S.L.')
        cls.planta = Ubicacion.objects.create(sede=cls.d.sede, nombre='Planta 1')
        cls.puesto = Ubicacion.objects.create(sede=cls.d.sede, nombre='Puesto 4', padre=cls.planta)

    def test_columnas_nuevas(self):
        from importacion.plantillas import por_clave
        titulos = [c.titulo for c in por_clave('personas').columnas]
        esperadas = ['Nombre', 'Login', 'Nº de empleado o código', 'Correo', 'Teléfono', 'Cargo', 'Tipo', 'Empresa',
                     'Sede', 'Ubicación', 'Fecha de alta', 'Fecha de baja', 'Descripción', 'Activo', 'Etiquetas',
                     'Comentarios']
        self.assertEqual([t for t in titulos if t in esperadas], esperadas)

    def test_importa_lo_nuevo(self):
        filas, resultado = self.importa_csv(
            'Nombre *;Login *;Nº de empleado o código;Tipo;Empresa;Sede;Ubicación;Fecha de alta;Fecha de baja;Activo\r\n'
            'Ana Prueba;Ana.Prueba;E-1;Externa;externa ejemplo s.l.;Sede central;Planta 1 / Puesto 4;15/01/2026;;\r\n'
            'Se Fue;se.fue;;;;;;;30/06/2025;No\r\n'
            'Mala Empresa;mala.empresa;;;Nadie S.A.;;;;;\r\n'
            'Mala Sede;mala.sede;;;;Sede inventada;;;;\r\n'
            'Mala Ubicación;mala.ubicacion;;;;Sede central;Puesto 4;;;\r\n'
            'Malo Activo;malo.activo;;;;;;;;Quizá\r\n', 'personas')
        self.assertEqual([f.estado for f in filas], ['nueva', 'nueva', 'nueva', 'error', 'error', 'error'])
        self.assertIn('Se creará el proveedor «Nadie S.A.».', filas[2].avisos)        # la empresa se crea si falta
        self.assertIn('no existe la sede «Sede inventada»', ' '.join(filas[3].errores))
        self.assertIn('se escribe con la ruta desde la sede', ' '.join(filas[4].errores))
        self.assertIn('«Quizá» no es Sí ni No', ' '.join(filas[5].errores))
        self.assertEqual(resultado['creadas'], 3)
        ana = Contacto.objects.get(login='ana.prueba')
        self.assertEqual((ana.codigo, ana.tipo, ana.empresa, ana.sede, ana.ubicacion, ana.fecha_alta, ana.activo),
                         ('E-1', 'externa', self.empresa, self.d.sede, self.puesto, datetime.date(2026, 1, 15), True))
        ida = Contacto.objects.get(login='se.fue')
        self.assertEqual((ida.tipo, ida.activo, ida.fecha_baja), ('plantilla', False, datetime.date(2025, 6, 30)))

    def test_lo_exportado_se_reimporta_como_ya_esta(self):
        norte = Sede.objects.create(nombre='Sede norte')
        Contacto.objects.filter(pk=self.d.lucia.pk).update(
            codigo='E-7', tipo='externa', empresa=self.empresa, sede=norte, ubicacion=self.puesto,
            fecha_alta=datetime.date(2024, 9, 1))
        Contacto.objects.filter(pk=self.d.inigo.pk).update(sede=self.d.sede, ubicacion=self.puesto, activo=False,
                                                          fecha_baja=datetime.date(2025, 6, 30))
        texto = self.abre(url_de(Contacto, 'exportar') + '?formato=csv&activo=todas').content.decode('utf-8-sig')
        filas = {f['Nombre']: f for f in columnas(texto)}
        lucia, inigo = filas['Lucía Pruebas'], filas['Íñigo Ejemplo']
        self.assertEqual((lucia['Nº de empleado o código'], lucia['Tipo'], lucia['Empresa'], lucia['Sede'],
                          lucia['Ubicación'], lucia['Fecha de alta'], lucia['Activo']),
                         ('E-7', 'Externa', 'Externa Ejemplo S.L.', 'Sede norte', 'Sede central · Planta 1 / Puesto 4',
                          '01/09/2024', 'Sí'))
        # su ubicación es de su sede: solo la ruta
        self.assertEqual((inigo['Ubicación'], inigo['Activo'], inigo['Fecha de baja']),
                         ('Planta 1 / Puesto 4', 'No', '30/06/2025'))
        filas, resultado = self.importa_csv(texto, 'personas')
        self.assertEqual({f.estado for f in filas}, {'existe'})
        self.assertEqual(resultado['creadas'], 0)
        # y en una base sin ellas (sin su ID, que sería el de una fila borrada), vuelven igual
        AsignacionLicencia.objects.filter(contacto__in=[self.d.lucia, self.d.inigo]).delete()      # si no, no se borran
        Contacto.objects.filter(pk__in=[self.d.lucia.pk, self.d.inigo.pk]).delete()
        filas, resultado = self.importa_csv(sin_ids(texto), 'personas')
        self.assertEqual(resultado['creadas'], 2, [f.errores for f in filas])
        lucia = Contacto.objects.get(login='lucia.pruebas')
        self.assertEqual((lucia.codigo, lucia.empresa, lucia.sede, lucia.ubicacion, lucia.fecha_alta),
                         ('E-7', self.empresa, norte, self.puesto, datetime.date(2024, 9, 1)))
        inigo = Contacto.objects.get(login='inigo.ejemplo')
        self.assertEqual((inigo.sede, inigo.ubicacion, inigo.activo, inigo.fecha_baja),
                         (self.d.sede, self.puesto, False, datetime.date(2025, 6, 30)))

    def test_la_clave_al_importar(self):
        Contacto.objects.create(nombre='Ana sin login', correo='ana@example.org')
        filas, _ = self.importa_csv('Nombre *;Login *\r\nOtra Ana;ANA@example.org\r\nCon Comas;con,comas\r\n',
                                    'personas')
        self.assertEqual([f.estado for f in filas], ['existe', 'error'])
        # lo que la reconoce es su correo, sin mayúsculas: ya está (tests_plantilla.py)
        self.assertEqual(filas[0].existente.nombre, 'Ana sin login')
        self.assertIn('Quita las comas', ' '.join(filas[1].errores))


class GuiaYDondeEstaCadaCosa(ConCSV):
    def test_la_fila_personas_de_la_guia(self):
        from django.conf import settings
        guia = (settings.BASE_DIR / 'docs' / 'guia' / 'README.md').read_text(encoding='utf-8')
        self.assertIn('| Personas | Las personas', guia)
        self.assertNotIn('| Usuarios |', guia)

    def test_la_lista_se_llama_personas(self):
        r = self.abre(reverse('personas:contacto_nuevo'))
        self.assertContains(r, 'persona')


class ConsultasConLosDatosNuevos(ConsultasFijas):
    """La lista, su exportación y la ficha, con personas que tienen empresa, sede y ubicación (de otra sede, con su
    ruta): las mismas consultas con N que con 3N."""

    def crea(self, desde, cuantas):
        planta = Ubicacion.objects.get_or_create(sede=self.d.sede, nombre='Planta 1')[0]
        for i in range(desde, desde + cuantas):
            sede = Sede.objects.create(nombre=f'Sede {i}')
            Contacto.objects.create(nombre=f'Persona {i}', login=f'persona.{i}', codigo=f'E-{i}', tipo='externa',
                                    empresa=Proveedor.objects.create(nombre=f'Empresa {i}'), sede=sede,
                                    ubicacion=Ubicacion.objects.create(sede=self.d.sede, nombre=f'Puesto {i}',
                                                                       padre=planta), activo=bool(i % 2))

    def test_lista_exportar_y_ficha(self):
        lista, exportar = url_de(Contacto, 'lista'), url_de(Contacto, 'exportar')
        self.no_crecen([lista, f'{lista}?activo=todas', f'{lista}?activo=no&q=persona', f'{exportar}?formato=csv',
                        f'{exportar}?formato=xlsx&activo=todas', self.d.lucia.get_absolute_url()], self.crea)
