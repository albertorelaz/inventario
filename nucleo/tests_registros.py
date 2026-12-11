"""
Pruebas de los registros de comprobaciones y de limpiezas (nucleo/registros.py): cómo se descubren las de cada app
(con un módulo de prueba), que una que falla no tapa las demás, `manage.py comprueba_datos` y `manage.py
limpieza_diaria`, la página Administración → Comprobación de datos, y las comprobaciones y limpiezas de nucleo e
importacion (las notas «(migración)», los proveedores sin uso, las importaciones de hace más de 30 días).
"""
import io
import sys
import types
from contextlib import contextmanager
from datetime import date, timedelta
from unittest import mock

from django.contrib.auth import get_user_model
from django.contrib.auth.models import Permission
from django.core.management import CommandError, call_command
from django.db import connection
from django.test.utils import CaptureQueriesContext
from django.urls import reverse
from django.utils import timezone

from aplicaciones.models import Aplicacion
from certificados.models import Certificado
from importacion.limpiezas import importaciones_sin_importar
from importacion.models import Importacion
from licencias.models import Licencia
from maquinas.models import Fabricante
from personas.models import Contacto
from ubicaciones.models import Sede

from . import comprobaciones as nucleo_comprobaciones
from . import registros
from .historial import modelo_eventos
from .models import Etiqueta, Proveedor
from .pruebas import ConsultasFijas, PruebaWeb

# la app en la que se pone el módulo de prueba (una cualquiera de las instaladas)
APP = 'perifericos'


@contextmanager
def modulos_de_prueba(comprobaciones=None, limpiezas=None):
    """Durante el bloque, <APP>.comprobaciones y <APP>.limpiezas son unos módulos de prueba con esas listas, y los
    decoradores apuntan en un registro vacío (lo de fuera no cambia).

    Antes se importan los de verdad de todas las apps: uno que se importara por primera vez dentro del bloque se
    quitaría de sys.modules al salir, y la siguiente importación daría otras funciones que las que ya tiene quien lo
    importó antes (las pruebas que las buscan en el registro con «is» fallarían, según el orden en que se pasen)."""
    registros.comprobaciones()
    registros.limpiezas()
    modulos = {}
    for nombre, lista, funciones in (('comprobaciones', 'COMPROBACIONES', comprobaciones),
                                     ('limpiezas', 'LIMPIEZAS', limpiezas)):
        if funciones is not None:
            modulo = types.ModuleType(f'{APP}.{nombre}')
            setattr(modulo, lista, list(funciones))
            modulos[modulo.__name__] = modulo
    with mock.patch.dict(sys.modules, modulos), \
            mock.patch.dict(registros.DECORADAS, {'comprobaciones': [], 'limpiezas': []}):
        yield


def de_la_app(registradas, app='Periféricos'):
    return [r for r in registradas if r.app == app]


# --- comprobaciones y limpiezas de prueba (el módulo de prueba) -------------------------------------------------------

def sedes_sin_codigo():
    """Sedes de prueba

    Lo que dice la explicación,
    en dos líneas.
    """
    return [(s, 'Una sede.') for s in Sede.objects.order_by('pk')]


def sin_docstring():
    return [(None, 'Algo suelto, sin objeto.')]


def falla():
    """Una que falla"""
    raise ValueError('no sale')


def falla_en_la_base():
    """Una que rompe la consulta"""
    with connection.cursor() as cursor:
        cursor.execute('SELECT * FROM tabla_que_no_existe')
    return []


def borra_etiquetas(ahora):
    """Etiquetas de prueba"""
    return Etiqueta.objects.filter(nombre__startswith='Borrar').delete()


def borra_y_falla(ahora):
    """Una que borra y luego falla"""
    Etiqueta.objects.filter(nombre='Se queda').delete()
    raise RuntimeError('a medias')


def cuenta_tres(ahora):
    """Tres de mentira"""
    return 3


class Descubrimiento(PruebaWeb):
    def test_las_de_cada_app_en_su_orden_con_su_titulo(self):
        with modulos_de_prueba([sedes_sin_codigo, sin_docstring], [cuenta_tres]):
            todas = registros.comprobaciones()
            titulos = [r.titulo for r in todas]
            # las de nucleo (va antes en INSTALLED_APPS) y luego las del módulo de prueba, en el orden de su lista
            self.assertLess(titulos.index('Filas con una nota de la migración en sus Comentarios'),
                            titulos.index('Proveedores que no usa nada'))
            self.assertLess(titulos.index('Proveedores que no usa nada'), titulos.index('Sedes de prueba'))
            prueba = de_la_app(todas)
            self.assertEqual([(r.funcion, r.titulo) for r in prueba],
                             [(sedes_sin_codigo, 'Sedes de prueba'), (sin_docstring, 'Sin docstring')])
            self.assertEqual(prueba[0].explicacion, 'Lo que dice la explicación, en dos líneas.')
            self.assertEqual(prueba[1].explicacion, '')
            self.assertEqual([r.funcion for r in de_la_app(registros.limpiezas())], [cuenta_tres])
            self.assertIn('Importaciones que nadie importó en 30 días (se descartan)',
                          [r.titulo for r in registros.limpiezas()])
        # sin el módulo de prueba, no están
        self.assertNotIn(sedes_sin_codigo, [r.funcion for r in registros.comprobaciones()])
        self.assertEqual(de_la_app(registros.limpiezas()), [])

    def test_los_decoradores(self):
        with modulos_de_prueba([sedes_sin_codigo]):
            @registros.comprobacion
            def decorada():
                """Decorada"""
                return []

            @registros.comprobacion()
            def con_parentesis():
                """Con paréntesis"""
                return []

            @registros.limpieza
            def limpia_decorada(ahora):
                """Limpieza decorada"""
                return 0

            # una función en la lista y decorada sale una vez
            self.assertIs(registros.comprobacion(sedes_sin_codigo), sedes_sin_codigo)
            todas = registros.comprobaciones()
            self.assertEqual([r.funcion for r in todas].count(sedes_sin_codigo), 1)
            # están en este módulo (de nucleo): van con las de nucleo, después de su lista
            de_nucleo = [r.titulo for r in de_la_app(todas, 'Núcleo')]
            self.assertEqual(de_nucleo[-2:], ['Decorada', 'Con paréntesis'])
            self.assertEqual(de_la_app(registros.limpiezas(), 'Núcleo')[-1].funcion, limpia_decorada)
            self.assertEqual(decorada(), [])            # el decorador la deja como estaba
        self.assertNotIn('Decorada', [r.titulo for r in registros.comprobaciones()])

    def test_un_modulo_que_no_se_puede_importar_no_tapa_los_demas(self):
        de_verdad = registros.import_module

        def importa(nombre):
            if nombre == f'{APP}.comprobaciones':
                raise ModuleNotFoundError("No module named 'paquete_que_falta'", name='paquete_que_falta')
            return de_verdad(nombre)

        with mock.patch.object(registros, 'import_module', importa), self.assertLogs('nucleo.registros', 'ERROR'):
            todas = registros.comprobaciones()
            resultados = registros.comprueba(todas)
        roto = de_la_app(todas)
        self.assertEqual(len(roto), 1)
        self.assertEqual((roto[0].funcion, roto[0].titulo), (None, f'{APP}.comprobaciones'))
        self.assertIn('paquete_que_falta', roto[0].error)
        self.assertIn('Proveedores que no usa nada', [r.titulo for r in todas])
        self.assertIn('paquete_que_falta', next(r for r in resultados if r.titulo == f'{APP}.comprobaciones').error)


class UnaQueFallaNoTapaLasDemas(PruebaWeb):
    def test_comprobaciones(self):
        with modulos_de_prueba([falla, falla_en_la_base, sedes_sin_codigo]), \
                self.assertLogs('nucleo.registros', 'ERROR') as log:
            resultados = {r.titulo: r for r in registros.comprueba()}
        self.assertEqual(resultados['Una que falla'].error, 'ValueError: no sale')
        self.assertTrue(resultados['Una que rompe la consulta'].error.startswith('ProgrammingError'))
        # la de después consulta la base igual (la que falló en la base no deja la transacción rota)
        self.assertEqual(resultados['Sedes de prueba'].error, '')
        self.assertEqual([f.objeto for f in resultados['Sedes de prueba'].filas], list(Sede.objects.order_by('pk')))
        self.assertEqual(resultados['Proveedores que no usa nada'].error, '')
        self.assertEqual(len([m for m in log.output if 'ha fallado' in m]), 2)

    def test_limpiezas(self):
        Etiqueta.objects.create(nombre='Borrar 1')
        Etiqueta.objects.create(nombre='Se queda')
        with modulos_de_prueba(limpiezas=[borra_y_falla, borra_etiquetas]), \
                self.assertLogs('nucleo.registros', 'ERROR'):
            resultados = {r.titulo: r for r in registros.limpia()}
        self.assertEqual(resultados['Una que borra y luego falla'].error, 'RuntimeError: a medias')
        self.assertTrue(Etiqueta.objects.filter(nombre='Se queda').exists())       # lo suyo se deshace
        self.assertEqual(resultados['Etiquetas de prueba'].n, 1)       # la de después, sí
        self.assertFalse(Etiqueta.objects.filter(nombre='Borrar 1').exists())


class Ordenes(PruebaWeb):
    def test_comprueba_datos(self):
        sede = Sede.objects.create(nombre='Sede Norte (2)', comentarios='Se llamaba «Sede Norte» (migración).')
        salida = io.StringIO()
        call_command('comprueba_datos', stdout=salida, no_color=True)
        texto = salida.getvalue()
        self.assertIn('Filas con una nota de la migración en sus Comentarios: 1', texto)
        self.assertIn(f'  - Sede «Sede Norte (2)» ({sede.get_absolute_url()}): Se llamaba «Sede Norte» (migración). '
                      'Mira sus comentarios.', texto)
        self.assertIn('Proveedores que no usa nada: 1', texto)
        self.assertIn(f'  - Proveedor «Soporte Ejemplo S.L.» ({self.d.proveedor.get_absolute_url()})', texto)
        self.assertTrue(texto.rstrip().endswith('filas que mirar.'))

    def test_comprueba_datos_con_una_que_falla(self):
        salida = io.StringIO()
        with modulos_de_prueba([falla, sin_docstring]), self.assertLogs('nucleo.registros', 'ERROR'), \
                self.assertRaisesMessage(CommandError, '1 comprobación ha fallado'):
            call_command('comprueba_datos', stdout=salida, no_color=True)
        texto = salida.getvalue()
        self.assertIn('Una que falla: ha fallado (ValueError: no sale)', texto)
        self.assertIn('Sin docstring: 1\n  - Algo suelto, sin objeto.', texto)     # la de después sale entera
        self.assertIn('Proveedores que no usa nada: 1', texto)

    def test_limpieza_diaria(self):
        antigua = Importacion.objects.create(fichero='viejo.xlsx', contenido=b'datos',
                                             subida=timezone.now() - timedelta(days=31))
        salida = io.StringIO()
        with modulos_de_prueba(limpiezas=[cuenta_tres]):
            call_command('limpieza_diaria', stdout=salida, no_color=True)
        texto = salida.getvalue()
        self.assertIn('Importaciones que nadie importó en 30 días (se descartan): 1 fila\n', texto)
        self.assertIn('Tres de mentira: 3 filas', texto)
        self.assertIn('Limpieza diaria: 4 filas en', texto)
        antigua.refresh_from_db()
        self.assertEqual((antigua.estado, bytes(antigua.contenido)), ('descartada', b''))

    def test_limpieza_diaria_con_una_que_falla(self):
        salida = io.StringIO()
        with modulos_de_prueba(limpiezas=[borra_y_falla, cuenta_tres]), self.assertLogs('nucleo.registros', 'ERROR'), \
                self.assertRaisesMessage(CommandError, '1 limpieza ha fallado'):
            call_command('limpieza_diaria', stdout=salida, no_color=True)
        self.assertIn('Una que borra y luego falla: ha fallado (RuntimeError: a medias)', salida.getvalue())
        self.assertIn('Tres de mentira: 3 filas', salida.getvalue())

    def test_lo_que_borra_queda_en_el_historial_como_limpieza_diaria(self):
        etiqueta = Etiqueta.objects.create(nombre='Borrar 2')
        with modulos_de_prueba(limpiezas=[borra_etiquetas]):
            call_command('limpieza_diaria', stdout=io.StringIO())
        baja = modelo_eventos(Etiqueta).objects.get(pgh_obj_id=etiqueta.pk, pgh_label='delete')
        self.assertEqual(baja.pgh_context.metadata['usuario'], 'Limpieza diaria')
        self.assertEqual(baja.pgh_context.metadata['motivo'], 'Etiquetas de prueba')


class Pagina(PruebaWeb):
    url = reverse('nucleo:comprobacion')

    def test_con_permiso(self):
        sede = Sede.objects.create(nombre='Sede Sur (2)', comentarios='Se llamaba «Sede Sur» (migración).')
        r = self.abre(self.url)
        html = r.content.decode()
        self.assertContains(r, 'Comprobación de datos</h2>', html=False)
        self.assertIn('Filas con una nota de la migración en sus Comentarios', html)
        self.assertIn(f'<a href="{sede.get_absolute_url()}">Sede Sur (2)</a>', html)
        self.assertIn('Se llamaba «Sede Sur» (migración). Mira sus comentarios.', html)
        self.assertIn(f'<a href="{self.d.proveedor.get_absolute_url()}">Soporte Ejemplo S.L.</a>', html)
        self.assertIn('<span class="badge bg-yellow-lt ms-2">1</span>', html)
        por_titulo = {x['r'].titulo: x for x in r.context['resultados']}
        self.assertEqual(por_titulo['Proveedores que no usa nada']['r'].n, 1)
        # en el menú, en Administración
        self.assertIn('Comprobación de datos', [e['texto'] for s in r.context['menu'] for e in s['entradas']])
        self.assertEqual(r.context['menu_url_activa'], self.url)

    def test_sin_permiso(self):
        diario = self.usuario_con_grupo('Uso diario')
        self.client.force_login(diario)
        with self.assertLogs('django.request', 'WARNING'):
            self.abre(self.url, 403)
        menu = self.abre(reverse('inicio')).context['menu']
        self.assertNotIn('Comprobación de datos', [e['texto'] for s in menu for e in s['entradas']])
        self.client.logout()
        self.assertTrue(self.client.get(self.url)['Location'].startswith(reverse('login')))

    def test_solo_lo_que_la_cuenta_puede_ver(self):
        Sede.objects.create(nombre='Sede Este (2)', comentarios='Se llamaba «Sede Este» (migración).')
        cuenta = get_user_model().objects.create_user('ajustes', '', None)
        cuenta.user_permissions.add(Permission.objects.get(codename='change_ajustes'),
                                    Permission.objects.get(codename='view_sede'))
        self.client.force_login(cuenta)
        html = self.abre(self.url).content.decode()
        self.assertIn('Sede Este (2)', html)
        self.assertNotIn('Soporte Ejemplo S.L.', html)                 # no puede ver los proveedores
        self.assertIn('1 de tablas que tu cuenta no puede ver.', html)

    def test_una_que_falla_y_las_largas(self):
        with modulos_de_prueba([falla, sedes_sin_codigo]), self.assertLogs('nucleo.registros', 'ERROR'), \
                mock.patch('nucleo.vistas.MAX_COMPROBACION', 1):
            Sede.objects.create(nombre='Sede Oeste')
            html = self.abre(self.url).content.decode()
        self.assertIn('Una que falla', html)
        self.assertIn('Ha fallado', html)
        self.assertIn('No se ha podido hacer: ValueError: no sale.', html)
        self.assertIn('Sedes de prueba', html)
        self.assertIn('Y 1 más:', html)
        self.assertIn('Lo que dice la explicación, en dos líneas.', html)
        self.assertIn('1 ha fallado', html)


class NotasDeLaMigracion(PruebaWeb):
    def test_una_sede_con_la_nota(self):
        sede = Sede.objects.create(nombre='Sede Norte (2)',
                                   comentarios='Llave en conserjería.\n\nSe llamaba «Sede Norte» (migración).')
        filas = nucleo_comprobaciones.filas_con_nota_de_la_migracion()
        self.assertEqual(filas, [(sede, 'Se llamaba «Sede Norte» (migración). Mira sus comentarios.')])
        # borrada la nota, deja de salir
        sede.comentarios = 'Llave en conserjería.'
        sede.save()
        self.assertEqual(nucleo_comprobaciones.filas_con_nota_de_la_migracion(), [])

    def test_en_cualquier_tabla_y_con_varias_notas(self):
        pc = self.d.pc
        pc.comentarios = ('Tenía nº de serie «SERIE-0001», el de «esxi01» (migración).\n'
                          'Su IP principal era 10.20.0.9, que no es suya (migración).')
        pc.save()
        etiqueta = Etiqueta.objects.create(nombre='Red - WiFi', comentarios='Se llamaba «Red, WiFi»: lleva comas '
                                                                            '(migración).')
        filas = dict(nucleo_comprobaciones.filas_con_nota_de_la_migracion())
        self.assertEqual(filas[pc], 'Tenía nº de serie «SERIE-0001», el de «esxi01» (migración). Su IP principal era '
                                    '10.20.0.9, que no es suya (migración). Mira sus comentarios.')
        self.assertIn(etiqueta, filas)
        self.assertEqual(len(filas), 2)
        self.assertIn(Sede, nucleo_comprobaciones.tablas_del_inventario())

    def test_las_que_deja_exporta_global(self):
        """exporta_global renombra lo que la importación no distinguiría y lo apunta en sus Comentarios."""
        from importacion.management.commands.exporta_global import _apana
        # dos sedes que solo cambian en mayúsculas ya no pueden estar (ubicaciones 0004 y 0005): una con el « · » que
        # separa la sede de la ruta en su nombre
        rara = Sede.objects.create(nombre='Almacén · Polígono')
        _apana(lambda texto: None)
        rara.refresh_from_db()
        self.assertEqual(rara.nombre, 'Almacén - Polígono')
        self.assertIn((rara, 'Se llamaba «Almacén · Polígono» (migración). Mira sus comentarios.'),
                      nucleo_comprobaciones.filas_con_nota_de_la_migracion())

    def test_una_nota_muy_larga_se_corta(self):
        texto = nucleo_comprobaciones.notas_de_migracion('Se llamaba «' + 'x' * 400 + '» (migración).')
        self.assertEqual(len(texto), nucleo_comprobaciones.LARGO_NOTA)
        self.assertTrue(texto.endswith('…'))


class SinUso(PruebaWeb):
    def test_proveedor_sin_uso(self):
        nuevo = Proveedor.objects.create(nombre='Acme Distribución')
        filas = nucleo_comprobaciones.proveedores_sin_uso()
        # su historial (las tablas de eventos) no cuenta como uso
        self.assertTrue(modelo_eventos(Proveedor).objects.filter(pgh_obj_id=nuevo.pk).exists())
        self.assertEqual([p for p, _ in filas], [nuevo, self.d.proveedor])
        self.assertEqual(filas[0][1], 'No lo usa nada; si no hace falta, se puede borrar.')
        self.assertFalse(any(r.related_model is modelo_eventos(Proveedor)
                             for r in nucleo_comprobaciones.enlaces(Proveedor)))

    def test_el_que_usa_una_licencia_un_certificado_una_aplicacion_o_una_persona_no_sale(self):
        """Lo que apunta a un proveedor desde otras apps (_meta.related_objects) cuenta solo: el proveedor de una
        licencia, de un certificado o de una aplicación y la empresa de una persona."""
        usos = (lambda p: Licencia.objects.create(producto='Gestor Ejemplo', proveedor=p),
                lambda p: Certificado.objects.create(nombre_comun='uso.example.org', caducidad=date(2027, 1, 1),
                                                     proveedor=p),
                lambda p: Aplicacion.objects.create(nombre='Aplicación de ejemplo', proveedor=p),
                lambda p: Contacto.objects.create(nombre='Externa de ejemplo', tipo='externa', empresa=p))
        usados = set()
        for n, usa in enumerate(usos):
            proveedor = Proveedor.objects.create(nombre=f'Proveedor usado {n}')
            usa(proveedor)
            usados.add(proveedor)
        suelto = Proveedor.objects.create(nombre='Proveedor suelto')
        sin_uso = {p for p, _ in nucleo_comprobaciones.proveedores_sin_uso()}
        self.assertIn(suelto, sin_uso)
        self.assertEqual(usados & sin_uso, set())

    def test_lo_que_apunta_por_clave_ajena_o_varios_a_varios(self):
        """Con otras tablas que también tienen enlaces (fabricantes, etiquetas)."""
        acme = Fabricante.objects.create(nombre='Acme')
        self.assertEqual(set(nucleo_comprobaciones.sin_usar(Fabricante)), {acme})    # los demás tienen modelos
        suelta = Etiqueta.objects.create(nombre='Sin usar')
        sin_usar = set(nucleo_comprobaciones.sin_usar(Etiqueta))
        self.assertIn(suelta, sin_usar)
        self.assertNotIn(self.d.etiqueta, sin_usar)                     # la lleva el PC


class ImportacionesAntiguas(PruebaWeb):
    def test_la_de_hace_31_dias_se_descarta(self):
        ahora = timezone.now()

        def subida(dias, **campos):
            return Importacion.objects.create(fichero=f'{dias}.xlsx', contenido=b'datos',
                                              subida=ahora - timedelta(days=dias), **campos)
        antigua, reciente = subida(31), subida(29)
        hecha = subida(40, estado=Importacion.Estado.HECHA, importada=ahora - timedelta(days=40))
        self.assertEqual(importaciones_sin_importar(ahora), 1)
        estados = {i.pk: (i.estado, bytes(i.contenido)) for i in Importacion.objects.all()}
        self.assertEqual(estados, {antigua.pk: ('descartada', b''), reciente.pk: ('comprobada', b'datos'),
                                   hecha.pk: ('hecha', b'datos')})
        # con el momento que se le pasa: dentro de dos días, la de hace 29 ya tiene 31
        self.assertEqual(importaciones_sin_importar(ahora + timedelta(days=2)), 1)
        self.assertEqual(importaciones_sin_importar(ahora + timedelta(days=2)), 0)
        self.assertIn(f'{Importacion.DIAS_SIN_IMPORTAR} días', importaciones_sin_importar.__doc__)


class Rendimiento(ConsultasFijas):
    """Las notas de la migración pueden ser cientos: la página y `manage.py comprueba_datos` hacen las mismas consultas
    con 4 filas que con 12, también en las tablas cuyo nombre sale de sus claves ajenas (despliegues, asignaciones de
    licencias y software instalado)."""
    NOTA = 'Se llamaba «X» (migración).'

    def crea(self, desde, hasta):
        from aplicaciones.models import Aplicacion, Despliegue, Software, SoftwareInstalado
        from licencias.models import AsignacionLicencia, Licencia
        from maquinas.models import Maquina
        from personas.models import Contacto
        for i in range(desde, hasta):
            maquina = Maquina.objects.create(nombre=f'pc-nota-{i:02}', tipo='fisica',
                                             categoria=self.d.categorias['Sobremesa'])
            contacto = Contacto.objects.create(nombre=f'Persona Nota {i:02}', login=f'persona.nota{i:02}')
            licencia = Licencia.objects.create(producto=f'Suite ofimática E3 {i:02}', puestos=2)
            Despliegue.objects.create(aplicacion=Aplicacion.objects.create(nombre=f'APP-NOTA-{i:02}'), maquina=maquina,
                                      comentarios=self.NOTA)
            AsignacionLicencia.objects.create(licencia=licencia, maquina=maquina, comentarios=self.NOTA)
            AsignacionLicencia.objects.create(licencia=licencia, contacto=contacto, comentarios=self.NOTA)
            SoftwareInstalado.objects.create(maquina=maquina, comentarios=self.NOTA,
                                             software=Software.objects.create(nombre=f'Paquete Nota {i:02}'))

    def test_la_pagina(self):
        self.no_crecen([reverse('nucleo:comprobacion')], self.crea)
        html = self.abre(reverse('nucleo:comprobacion')).content.decode()
        self.assertIn('APP-NOTA-00 en pc-nota-00', html)
        self.assertIn('Suite ofimática E3 00 → persona.nota00 · Persona Nota 00', html)

    def test_la_orden(self):
        def consultas():
            with CaptureQueriesContext(connection) as capturadas:
                call_command('comprueba_datos', stdout=io.StringIO(), no_color=True)
            return len(capturadas.captured_queries)
        self.crea(0, self.N)
        antes = consultas()
        self.crea(self.N, 3 * self.N)
        self.assertEqual(consultas(), antes)
