"""
Pruebas de la plantilla «Licencias»: sus columnas (también Se renueva sola, Departamento, Periodicidad del pago y Para
la aplicación) y su sitio entre las hojas, cómo sabe que ya está (producto y contrato), «Asignada a personas» y
«Asignada a máquinas», que solo añaden (completa() se llama aquí a mano: el motor que la llama para las filas que ya
están es importacion/proceso.py) y se exportan con las vigentes, un nombre de «Asignada a personas» que es el de una
máquina (un error), las asignaciones de la hoja «Asignaciones de licencias» del mismo libro (en la web y en
importa_global), el proveedor nuevo con y sin permiso, la aplicación y el departamento que crean otras hojas del mismo
libro, la periodicidad vacía y la ida y vuelta con los datos de ejemplo («Ya está»). Licencias y fabricantes inventados
(«Suite ofimática E3», «Acme»).
"""
import csv
import io
from datetime import timedelta
from decimal import Decimal

from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from django.core.management import call_command
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from aplicaciones.models import Aplicacion
from aplicaciones.tests_software_importar import ConImportar
from importacion import excel
from importacion.automaticas import valores_de_lista
from importacion.plantillas import POR_CLAVE
from importacion.proceso import Analisis
from importacion.reglas import Pendiente, orden
from importacion.tests import excel_con
from maquinas.models import Maquina
from nucleo.models import Proveedor
from personas.models import Contacto, GrupoContactos
from ubicaciones.tests_sedes import sin_ids

from .models import AsignacionLicencia, Licencia, Periodicidad

HOY = timezone.localdate()
PLANTILLA = POR_CLAVE['licencias']
ASIGNACIONES = POR_CLAVE['asignaciones-de-licencias']


def dias(n):
    return HOY + timedelta(days=n)


def fecha(dia):
    return f'{dia:%d/%m/%Y}'


def columna(campo):
    """La columna de la plantilla «Licencias» de ese campo (las pruebas la buscan por él, no por su posición)."""
    return next(c for c in PLANTILLA.columnas if c.campo == campo)


def titulos(plantilla, *campos):
    return [next(c.titulo for c in plantilla.columnas if c.campo == campo) for campo in campos]


def exportadas(contenido):
    """Las filas de un CSV exportado de la lista de licencias, por su producto."""
    return {f['Producto *']: f for f in csv.DictReader(io.StringIO(contenido.decode('utf-8-sig')), delimiter=';')}


def periodos(licencia):
    """[(a quién, desde, hasta)] de las asignaciones de una licencia, ordenadas."""
    return sorted((str(a.destino()), a.desde, a.hasta) for a in licencia.asignaciones.all())


class Plantilla(ConImportar):
    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        cls.suite = Licencia.objects.create(producto='Suite ofimática E3', contrato='EXP-2026-0601', puestos=3)

    def licencias(self, campos, *filas, **otras):
        """Sube un Excel con la hoja «Licencias» (y las otras hojas que se le den) y lo revisa: (importación, [filas
        revisadas de la hoja «Licencias»], respuesta)."""
        hojas = {**otras, PLANTILLA.hoja: [titulos(PLANTILLA, *campos), *filas]}
        importacion, revisadas, r = self.revisa(excel_con(hojas), nombre='licencias.xlsx')
        return importacion, [f for f in revisadas if f.hoja == PLANTILLA.hoja], r

    def test_columnas_listas_y_sitio(self):
        cabeceras = [c.titulo for c in PLANTILLA.columnas]
        for titulo in ('Producto', 'Fabricante', 'Tipo', 'Puestos', 'Nº de contrato o referencia', 'Inicio', 'Caducidad',
                       'Se renueva sola', 'Dónde está la clave', 'Responsable', 'Departamento', 'Importe',
                       'Periodicidad del pago', 'Documentación', 'Retirada', 'Asignada a personas',
                       'Asignada a máquinas', 'Para la aplicación', 'Etiquetas', 'Proveedor', 'Comentarios'):
            self.assertIn(titulo, cabeceras)
        self.assertEqual([c.titulo for c in PLANTILLA.obligatorias], ['Producto'])
        self.assertEqual(valores_de_lista(columna('periodicidad').lista),
                         ['Mensual', 'Trimestral', 'Semestral', 'Anual', 'Único'])
        # la aplicación y el departamento pueden venir en otra hoja del mismo libro: la lista solo sugiere
        self.assertTrue(columna('para_la_aplicacion').abierta and columna('departamento').abierta)
        listas = excel.listas([PLANTILLA])
        self.assertIn('WIKI', listas[columna('para_la_aplicacion').lista])
        self.assertIn('Unidad de Pruebas', listas[columna('departamento').lista])
        self.assertEqual(listas[columna('se_renueva_sola').lista], ['Sí', 'No'])
        # el coste anual se calcula: solo se exporta (lo escribe el motor de importar)
        self.assertIn(('Coste anual', 'coste_anual'), Licencia.SOLO_EXPORTACION)
        self.assertNotIn('coste_anual', [c.campo for c in PLANTILLA.columnas])
        # después de lo que nombra (grupos de personas, proveedores, personas, todas las máquinas y las aplicaciones) y
        # antes que las asignaciones y el catálogo del software
        claves = orden()
        sitio = claves.index('licencias')
        antes = ['grupos-de-personas', 'proveedores', 'personas', 'aplicaciones', 'maquinas']
        self.assertTrue(all(claves.index(c) < sitio for c in antes))
        self.assertTrue(all(sitio < claves.index(c) for c in ('software', 'asignaciones-de-licencias')))

    def test_filas_nuevas_con_todo(self):
        d = self.d
        importacion, filas, r = self.licencias(
            ('producto', 'contrato', 'fabricante', 'tipo', 'puestos', 'inicio', 'caducidad', 'se_renueva_sola',
             'donde_clave', 'responsable', 'departamento', 'importe_anual', 'periodicidad', 'documentacion', 'retirada',
             'para_la_aplicacion', 'etiquetas', 'proveedor', 'comentarios'),
            ['Gestor Acme', 'EXP-2026-0701', 'Acme', 'Suscripción', 10, '01/01/2026', fecha(dias(20)), 'Sí',
             'Gestor de contraseñas', 'lucia.pruebas', 'unidad de pruebas', '12,50', 'Mensual',
             'https://wiki.example.org/acme', 'No', 'wiki', 'Informática', 'Soporte Ejemplo S.L.', 'Inventada'])
        fila, = filas
        self.assertEqual((fila.estado, fila.errores, fila.avisos), ('nueva', [], ['Se creará el fabricante «Acme».']))
        self.assertEqual(self.importa(importacion, r)['creadas'], 1)
        gestor = Licencia.objects.get(producto='Gestor Acme')
        self.assertEqual(
            (gestor.contrato, gestor.fabricante.nombre, gestor.tipo, gestor.puestos, fecha(gestor.inicio),
             gestor.caducidad, gestor.se_renueva_sola, gestor.donde_clave, gestor.responsable, gestor.departamento,
             gestor.importe_anual, gestor.periodicidad, gestor.documentacion, gestor.retirada,
             gestor.para_la_aplicacion, gestor.proveedor, gestor.comentarios),
            ('EXP-2026-0701', 'Acme', 'suscripcion', 10, '01/01/2026', dias(20), True, 'Gestor de contraseñas', d.lucia,
             d.grupo, Decimal('12.50'), Periodicidad.MENSUAL, 'https://wiki.example.org/acme', False, d.wiki,
             d.proveedor, 'Inventada'))
        self.assertEqual(list(gestor.etiquetas.all()), [d.etiqueta])
        self.assertEqual(gestor.coste_anual, Decimal('150.00'))           # 12,50 € al mes
        self.assertTrue(gestor.solo_aviso())                              # caduca pronto, pero se renueva sola

    def test_periodicidad_vacia(self):
        """Vacía: Anual, o Único si es perpetua, ya en la fila revisada (lo que se guardará)."""
        importacion, filas, r = self.licencias(
            ('producto', 'tipo', 'periodicidad'), ['Copias Acme', '', ''], ['Licencia perpetua Acme', 'Perpetua', ''],
            ['Línea Acme', 'Soporte o mantenimiento', 'trimestral'], ['Mala Acme', '', 'Cada siglo'])
        self.assertEqual([f.estado for f in filas], ['nueva', 'nueva', 'nueva', 'error'])
        self.assertEqual([f.datos['objeto'].periodicidad for f in filas[:3]],
                         [Periodicidad.ANUAL, Periodicidad.UNICO, Periodicidad.TRIMESTRAL])
        self.assertEqual(filas[3].errores, ['Periodicidad del pago: «Cada siglo» no es ninguno de estos: Mensual, '
                                            'Trimestral, Semestral, Anual, Único'])
        self.assertEqual(self.importa(importacion, r)['creadas'], 3)
        self.assertEqual(dict(Licencia.objects.filter(producto__endswith=' Acme').values_list('producto', 'periodicidad')),
                         {'Copias Acme': 'anual', 'Licencia perpetua Acme': 'unico', 'Línea Acme': 'trimestral'})

    def test_asignada_a_personas_y_a_maquinas(self):
        """Las dos columnas: cada persona y cada máquina, una vez (sin mayúsculas), desde hoy; un nombre de las personas
        que es el de una máquina es un error que dice en qué columna va."""
        d = self.d
        for _ in range(2):
            Maquina.objects.create(nombre='PC-DOBLE', estado='retirada')     # solo las retiradas se llaman igual
        importacion, filas, r = self.licencias(
            ('producto', 'puestos', 'asignada_a_personas', 'asignada_a_maquinas'),
            ['Antivirus Acme', 2, 'lucia.pruebas, inigo.ejemplo, LUCIA.PRUEBAS', 'srv-web, OFICINAPC042, oficinapc042'],
            ['Copias Acme', '', 'nadie.nunca, OFICINAPC042, PC-DOBLE', 'servidor-que-no-esta'])
        nueva, mala = filas
        self.assertEqual(nueva.estado, 'nueva')
        self.assertEqual(nueva.avisos, ['Asignada a 4 y tiene 2 puestos: saldrá en rojo.'])
        self.assertEqual((nueva.datos['asignada_a_personas'], nueva.datos['asignada_a_maquinas']),
                         ([d.lucia, d.inigo], [d.vm, d.pc]))
        self.assertEqual(mala.errores, [
            'Asignada a personas: no hay ninguna persona con el login, el código o el correo «nadie.nunca» '
            '(Personas)',
            'Asignada a personas: no hay ninguna persona con el login, el código o el correo «OFICINAPC042» '
            '(Personas) (es el nombre de una máquina: va en «Asignada a máquinas»)',
            'Asignada a personas: no hay ninguna persona con el login, el código o el correo «PC-DOBLE» (Personas) '
            '(es el nombre de una máquina: va en «Asignada a máquinas»)',
            'Asignada a máquinas: no hay ninguna máquina que se llame «servidor-que-no-esta»'])
        self.assertEqual(self.importa(importacion, r)['creadas'], 1)
        self.assertEqual(periodos(Licencia.objects.get(producto='Antivirus Acme')),
                         sorted((str(x), HOY, None) for x in (d.lucia, d.inigo, d.pc, d.vm)))

    def test_solo_las_vigentes_al_exportar(self):
        """«Asignada a personas» y «Asignada a máquinas» llevan a quien la tiene ahora (también la que acaba o
        empieza más adelante); las terminadas van en la hoja de asignaciones."""
        d = self.d
        crea = AsignacionLicencia.objects.create
        crea(licencia=self.suite, contacto=d.lucia, desde=dias(-30))
        crea(licencia=self.suite, contacto=d.inigo, desde=dias(-400), hasta=dias(-300))     # terminada
        crea(licencia=self.suite, maquina=d.pc, desde=dias(-10), hasta=dias(20))            # acaba más adelante
        crea(licencia=self.suite, maquina=d.vm, desde=dias(-100), hasta=HOY)                # terminó hoy
        crea(licencia=self.suite, maquina=d.esxi, desde=dias(5))                            # empieza más adelante
        r = self.abre(reverse('licencias:licencia_exportar') + '?formato=csv')
        fila = exportadas(r.content)['Suite ofimática E3']
        self.assertEqual(fila['Asignada a personas'], 'lucia.pruebas')
        self.assertEqual(set(fila['Asignada a máquinas'].split(', ')), {'OFICINAPC042', 'esxi01'})
        # la que no tiene a nadie ahora, vacías
        self.assertEqual((exportadas(r.content)['Visio 2021']['Asignada a personas'],
                          exportadas(r.content)['Visio 2021']['Asignada a máquinas']), ('', ''))
        # y lo exportado ya está
        _, revisadas, _ = self.revisa(r.content, plantilla='licencias')
        self.assertEqual({f.estado for f in revisadas}, {'existe'})
        self.assertEqual([m for f in revisadas for m in f.errores + f.avisos], [])

    def test_completa_anade_y_no_quita(self):
        """En una fila que ya está, completa() da la licencia desde hoy a quien no la tiene ahora (también a quien la
        tuvo antes) y no quita ni repite ninguna."""
        d = self.d
        m365 = d.licencia_pronto        # lucia.pruebas y OFICINAPC042, vigentes
        AsignacionLicencia.objects.create(licencia=m365, contacto=d.inigo, desde=dias(-400), hasta=dias(-300))
        analisis = Analisis(excel_con({PLANTILLA.hoja: [
            titulos(PLANTILLA, 'producto', 'asignada_a_personas', 'asignada_a_maquinas'),
            [d.licencia_pronto.producto.lower(), 'inigo.ejemplo, lucia.pruebas', 'srv-web']]}), self.admin)
        hoja, = analisis.hojas
        fila, = hoja.filas
        self.assertEqual((fila.estado, fila.existente, fila.por), ('existe', m365, 'el mismo producto y contrato'))
        self.assertEqual((fila.datos['asignada_a_personas'], fila.datos['asignada_a_maquinas']), ([d.inigo, d.lucia],
                                                                                                  [d.vm]))
        creadas = hoja.regla.completa(m365, fila.datos)
        self.assertEqual(sorted((str(a.destino()), a.desde, a.hasta) for a in creadas),
                         sorted([(str(d.inigo), HOY, None), (str(d.vm), HOY, None)]))
        self.assertEqual(periodos(m365), sorted([
            (str(d.lucia), d.asig_licencia.desde, None), ('OFICINAPC042', HOY, None),      # siguen como estaban
            (str(d.inigo), dias(-400), dias(-300)), (str(d.inigo), HOY, None), (str(d.vm), HOY, None)]))
        self.assertEqual(hoja.regla.completa(m365, fila.datos), [])        # otra vez: nada

    def test_la_fila_que_ya_esta_deja_sus_datos(self):
        """El contrato del motor: la fila que ya está lleva la licencia entera, con lo que nombra tal como se buscará al
        guardar (lo que crean otras hojas, Pendiente)."""
        _, filas, _ = self.licencias(
            ('producto', 'contrato', 'responsable', 'departamento', 'para_la_aplicacion', 'periodicidad',
             'se_renueva_sola', 'asignada_a_personas'),
            ['Suite ofimática E3', 'exp-2026-0601', 'persona.nueva', 'Contabilidad', 'NÓMINAS', 'Semestral', 'Sí',
             'persona.nueva'],
            **{'Personas': [['Nombre *', 'Login *'], ['Persona Nueva', 'persona.nueva']],
               'Grupos de personas': [['Nombre *'], ['Contabilidad']], 'Aplicaciones': [['Nombre *'], ['NÓMINAS']]})
        fila, = filas
        self.assertEqual((fila.estado, fila.existente), ('existe', self.suite))
        datos = fila.datos
        self.assertEqual((datos['objeto'].periodicidad, datos['objeto'].se_renueva_sola, datos['objeto'].contrato),
                         (Periodicidad.SEMESTRAL, True, 'exp-2026-0601'))
        # las personas y los grupos van en la primera parte de la importación global en la web (importacion/orden.py):
        # se guardan al revisarlos (en la revisión, y se deshace al acabarla); la aplicación, aún no (Pendiente)
        persona, grupo = datos['responsable'], datos['departamento']
        self.assertEqual((type(persona), persona.login, type(grupo), grupo.nombre),
                         (Contacto, 'persona.nueva', GrupoContactos, 'Contabilidad'))
        self.assertEqual((datos['para_la_aplicacion'], datos['asignada_a_personas']),
                         (Pendiente('aplicacion', 'NÓMINAS'), [persona]))

    def test_la_aplicacion_y_el_departamento(self):
        """Por su nombre: los que hay o los que crean las hojas «Aplicaciones» y de departamentos del mismo libro."""
        d = self.d
        _, filas, _ = self.licencias(('producto', 'departamento', 'para_la_aplicacion'),
                                     ['Copias Acme', 'Departamento que no está', 'APLICACIÓN QUE NO ESTÁ'])
        self.assertEqual(filas[0].errores, ['Departamento: no hay ningún grupo de personas «Departamento que no está» '
                                            '(Personas → Grupos de personas)',
                                            'Para la aplicación: no hay ninguna aplicación que se llame «APLICACIÓN QUE '
                                            'NO ESTÁ»'])
        importacion, filas, r = self.licencias(
            ('producto', 'departamento', 'para_la_aplicacion'), ['Gestor Acme', 'contabilidad', 'nominas'],
            ['Copias Acme', 'UNIDAD DE PRUEBAS', 'wiki'],
            **{'Grupos de personas': [['Nombre *'], ['Contabilidad']], 'Aplicaciones': [['Nombre *'], ['NÓMINAS']]})
        gestor, copias = filas
        self.assertEqual(([gestor.estado, copias.estado], gestor.errores + copias.errores), (['nueva', 'nueva'], []))
        grupo = gestor.datos['departamento']
        self.assertEqual((type(grupo), grupo.nombre, gestor.datos['para_la_aplicacion']),
                         (GrupoContactos, 'Contabilidad', Pendiente('aplicacion', 'NÓMINAS')))
        self.assertEqual(self.importa(importacion, r)['creadas'], 4)    # el departamento, la aplicación y dos licencias
        gestor = Licencia.objects.get(producto='Gestor Acme')
        self.assertEqual((gestor.departamento, gestor.para_la_aplicacion),
                         (GrupoContactos.objects.get(nombre='Contabilidad'), Aplicacion.objects.get(nombre='NÓMINAS')))
        copias = Licencia.objects.get(producto='Copias Acme')
        self.assertEqual((copias.departamento, copias.para_la_aplicacion), (d.grupo, d.wiki))

    def test_con_la_hoja_de_asignaciones_del_mismo_libro(self):
        """Las personas y máquinas que una fila vigente de la hoja «Asignaciones de licencias» del mismo libro ya da
        (con su periodo) no se repiten; una terminada no estorba: la columna le da la de ahora."""
        d = self.d
        campos, fila, otras = self.con_asignaciones()
        importacion, filas, r = self.licencias(campos, fila, **otras)
        self.assertEqual([f.estado for f in filas], ['nueva'])
        resultado = self.importa(importacion, r)
        self.assertEqual((resultado['creadas'], resultado['errores']), (4, 0))
        self.assertEqual(periodos(Licencia.objects.get(producto='Gestor Acme')), self.esperado(d))

    def test_en_importa_global_tambien(self):
        """En importa_global cada fila se crea al revisarla: la licencia, antes que su hoja de asignaciones. Lo de las
        columnas se añade al acabar, así que también ganan las de esa hoja, con su periodo."""
        d = self.d
        campos, fila, otras = self.con_asignaciones()
        Analisis(excel_con({**otras, PLANTILLA.hoja: [titulos(PLANTILLA, *campos), fila]}), grande=True).sin_errores()
        self.assertEqual(periodos(Licencia.objects.get(producto='Gestor Acme')), self.esperado(d))

    def con_asignaciones(self):
        """(campos, fila de la licencia, otras hojas): una licencia nueva con dos personas y una máquina en sus
        columnas, y en la hoja de asignaciones, la persona y la máquina con su Desde y otra que la tuvo antes."""
        hoja = [titulos(ASIGNACIONES, 'licencia', 'licencia_contrato', 'contacto', 'maquina', 'desde', 'hasta'),
                ['Gestor Acme', 'EXP-2026-0801', 'lucia.pruebas', '', fecha(dias(-100)), ''],
                ['Gestor Acme', 'EXP-2026-0801', 'inigo.ejemplo', '', fecha(dias(-700)), fecha(dias(-400))],
                ['Gestor Acme', 'EXP-2026-0801', '', 'OFICINAPC042', fecha(dias(-50)), '']]
        return (('producto', 'contrato', 'asignada_a_personas', 'asignada_a_maquinas'),
                ['Gestor Acme', 'EXP-2026-0801', 'lucia.pruebas, inigo.ejemplo', 'OFICINAPC042'],
                {ASIGNACIONES.hoja: hoja})

    def esperado(self, d):
        return sorted([(str(d.lucia), dias(-100), None), (str(d.inigo), dias(-700), dias(-400)),
                       (str(d.inigo), HOY, None), ('OFICINAPC042', dias(-50), None)])

    def test_proveedor_nuevo_con_y_sin_permiso(self):
        diario = self.usuario_con_grupo('Uso diario')
        diario.is_staff = True          # «Es staff» no da ningún permiso: importar pide los de alta y de cambio
        diario.save()
        self.client.force_login(diario)
        importacion, filas, r = self.licencias(('producto', 'proveedor'), ['Copias Acme', 'soporte ejemplo s.l.'],
                                               ['Gestor Acme', 'Distribuidora Acme'])
        con, sin = filas
        self.assertEqual((con.estado, con.avisos), ('nueva', []))
        self.assertEqual((sin.estado, sin.errores),
                         ('error', ['No tienes permiso para crear el proveedor «Distribuidora Acme».']))
        self.importa(importacion, r)
        self.assertEqual(Licencia.objects.get(producto='Copias Acme').proveedor, self.d.proveedor)
        self.assertFalse(Licencia.objects.filter(producto='Gestor Acme').exists())
        self.assertFalse(Proveedor.objects.filter(nombre__iexact='Distribuidora Acme').exists())
        # quien puede añadir proveedores: se crea, con aviso
        self.client.force_login(self.admin)
        importacion, filas, r = self.licencias(('producto', 'proveedor'), ['Gestor Acme', 'Distribuidora Acme'])
        self.assertEqual(filas[0].avisos, ['Se creará el proveedor «Distribuidora Acme».'])
        self.importa(importacion, r)
        self.assertEqual(Licencia.objects.get(producto='Gestor Acme').proveedor.nombre, 'Distribuidora Acme')


@override_settings(SECURE_SSL_REDIRECT=False)
class LosDeEjemploExportadosYReimportados(TestCase):
    """Las licencias de los datos de ejemplo (y una con lo que ellos no tienen), exportadas en CSV y en Excel y vueltas
    a importar: todas «Ya está», sin errores ni avisos, y cada fila lleva la licencia entera y a quién la tiene ahora."""

    @classmethod
    def setUpTestData(cls):
        call_command('datos_de_ejemplo', stdout=io.StringIO())
        cls.admin = get_user_model().objects.create_superuser('admin', '', None)
        m365 = Licencia.objects.get(producto='Suite ofimática Empresa')
        persona = m365.asignaciones.filter(contacto__isnull=False).first()
        persona.libera()                        # la tuvo hasta hoy: ya no sale en «Asignada a personas»
        Licencia.objects.create(producto='Suite ofimática E3', contrato='EJ-2026-090', periodicidad='mensual',
                                importe_anual=Decimal('12.50'), se_renueva_sola=True, caducidad=dias(20),
                                departamento=GrupoContactos.objects.order_by('pk').first(),
                                para_la_aplicacion=Aplicacion.objects.order_by('pk').first())
        cls.liberada = persona.contacto

    def test_ya_estan(self):
        self.client.force_login(self.admin)
        campos = ('producto', 'contrato', 'fabricante_id', 'tipo', 'puestos', 'inicio', 'caducidad', 'se_renueva_sola',
                  'donde_clave', 'responsable_id', 'departamento_id', 'importe_anual', 'periodicidad', 'documentacion',
                  'retirada', 'para_la_aplicacion_id', 'proveedor_id', 'comentarios')
        for formato, nombre, tipo in (('csv', 'licencias.csv', 'text/csv'),
                                      ('xlsx', 'licencias.xlsx', 'application/octet-stream')):
            with self.subTest(formato):
                r = self.client.get(reverse('licencias:licencia_exportar') + f'?formato={formato}')
                subida = self.client.post(reverse('importacion:subir'), {
                    'fichero': SimpleUploadedFile(nombre, r.content, content_type=tipo), 'plantilla': 'licencias'})
                filas = self.client.get(subida['Location']).context['analisis'].hojas[0].filas
                self.assertEqual(len(filas), Licencia.objects.count())
                self.assertEqual({f.estado for f in filas}, {'existe'})
                self.assertEqual([m for f in filas for m in f.errores + f.avisos], [])
                self.assertEqual({f.por for f in filas}, {'el mismo ID'})      # la exportación lleva su ID
                for f in filas:
                    licencia, objeto, vigentes = f.existente, f.datos['objeto'], f.existente.asignaciones.vigentes()
                    self.assertEqual({c: getattr(objeto, c) for c in campos}, {c: getattr(licencia, c) for c in campos})
                    self.assertEqual(set(f.datos['asignada_a_personas']), {a.contacto for a in vigentes if a.contacto_id})
                    self.assertEqual(set(f.datos['asignada_a_maquinas']), {a.maquina for a in vigentes if a.maquina_id})
                m365 = next(f for f in filas if f.existente.producto == 'Suite ofimática Empresa')
                self.assertNotIn(self.liberada, m365.datos['asignada_a_personas'])
        # sin la columna ID, por su producto y su contrato
        r = self.client.get(reverse('licencias:licencia_exportar') + '?formato=csv')
        subida = self.client.post(reverse('importacion:subir'), {
            'fichero': SimpleUploadedFile('licencias.csv', sin_ids(r.content.decode('utf-8-sig')).encode('utf-8-sig')),
            'plantilla': 'licencias'})
        filas = self.client.get(subida['Location']).context['analisis'].hojas[0].filas
        self.assertEqual(({f.estado for f in filas}, [m for f in filas for m in f.errores + f.avisos]), ({'existe'}, []))
        self.assertEqual({f.por for f in filas}, {'el mismo producto y contrato'})
