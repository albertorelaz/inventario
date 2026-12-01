"""
Pruebas de lo que la comprobación de datos lista de las personas (personas/comprobaciones.py), que nucleo encuentra
solo (nucleo/registros.py): los logins que la web no admite, los grupos con un separador en el nombre y las personas que
no se pueden citar en las plantillas (sin login, código ni correo, y con el nombre de otra sin login o el login, el
código o el correo de otra). También, el proveedor que es la empresa de una persona, que ya no sale entre los que no
usa nada.

Las filas se ponen con update(), sin pasar por clean(), como pueden estar en la base.
"""
import io

from django.apps import apps
from django.core.exceptions import ValidationError
from django.core.management import call_command
from django.db import connection
from django.test.utils import CaptureQueriesContext
from django.urls import reverse

from importacion import referencias
from nucleo import comprobaciones as nucleo_comprobaciones
from nucleo import registros
from nucleo.models import Proveedor
from nucleo.pruebas import PruebaWeb
from personas import busqueda

from . import comprobaciones
from .models import Contacto, GrupoContactos


def _registrada(funcion):
    return next(r for r in registros.comprobaciones() if r.funcion is funcion)


class Comun:
    """Lo que comprueban todas: salen en el registro, en manage.py comprueba_datos y en la página, con su enlace, y
    cada una es una sola consulta (no una por fila)."""
    funcion = None
    titulo = ''

    def crea(self, n):
        """Crea n filas que salen; devuelve la lista."""
        raise NotImplementedError

    def test_la_encuentra_el_registro(self):
        self.assertIn(self.titulo, [r.titulo for r in registros.comprobaciones()])
        encontrada = _registrada(self.funcion)
        self.assertEqual((encontrada.app, encontrada.titulo),
                         (str(apps.get_app_config('personas').verbose_name), self.titulo))
        self.assertTrue(encontrada.explicacion)

    def test_sale_en_comprueba_datos_y_en_la_pagina(self):
        obj = self.crea(1)[0]
        texto = dict(self.funcion())[obj]
        salida = io.StringIO()
        call_command('comprueba_datos', stdout=salida, no_color=True)
        self.assertIn(f'{self.titulo}: 1', salida.getvalue())
        self.assertIn(f'({obj.get_absolute_url()}): {texto}', salida.getvalue())
        r = self.abre(reverse('nucleo:comprobacion'))
        html = r.content.decode()
        self.assertIn(f'<a href="{obj.get_absolute_url()}">', html)
        self.assertContains(r, texto)
        self.assertEqual({x['r'].titulo: x['r'].n for x in r.context['resultados']}[self.titulo], 1)

    def test_una_consulta_por_comprobacion(self):
        self.crea(3)
        with CaptureQueriesContext(connection) as tres:
            self.assertEqual(len(self.funcion()), 3)
        self.crea(6)
        with CaptureQueriesContext(connection) as nueve:
            self.assertEqual(len(self.funcion()), 9)
        self.assertEqual((len(tres), len(nueve)), (1, 1))


class LoginsQueLaWebNoAdmite(Comun, PruebaWeb):
    funcion = staticmethod(comprobaciones.logins_que_la_web_no_admite)
    titulo = 'Personas con un login que la web no admite'

    def crea(self, n):
        primero = Contacto.objects.count()
        creadas = [Contacto.objects.create(nombre=f'Con Espacio {primero + i}', login=f'con.espacio.{primero + i}')
                   for i in range(n)]
        for p in creadas:
            Contacto.objects.filter(pk=p.pk).update(login=p.login.replace('.', ' ', 1))
            p.refresh_from_db()
        return creadas

    def test_con_su_texto(self):
        espacio = Contacto.objects.create(nombre='Con Espacio', login='con.espacio')
        comas = Contacto.objects.create(nombre='Con Comas', login='con.comas')
        Contacto.objects.filter(pk=espacio.pk).update(login='con espacio')
        Contacto.objects.filter(pk=comas.pk).update(login='con,comas;y')
        self.assertEqual(self.funcion(), [
            (comas, 'Su login «con,comas;y» lleva comas y puntos y comas: en las plantillas no se lee bien y desde la '
                    'web no se puede volver a guardar hasta corregirlo (y su cuenta del inventario, si la tiene).'),
            (espacio, 'Su login «con espacio» lleva espacios: en las plantillas no se lee bien y desde la web no se '
                      'puede volver a guardar hasta corregirlo (y su cuenta del inventario, si la tiene).')])
        # las que están bien no salen
        self.assertNotIn(self.d.lucia, [p for p, _ in self.funcion()])
        espacio.refresh_from_db()
        with self.assertRaises(ValidationError):
            espacio.full_clean()
        # corregido, deja de salir
        espacio.login = 'con.espacio'
        espacio.full_clean()
        espacio.save()
        self.assertEqual([p for p, _ in self.funcion()], [comas])

    def test_la_explicacion_dice_que_no_se_puede_guardar(self):
        self.assertIn('no se puede volver a guardar desde la web', _registrada(self.funcion).explicacion)


class GruposConSeparadores(Comun, PruebaWeb):
    funcion = staticmethod(comprobaciones.grupos_con_separadores)
    titulo = 'Grupos de personas con un separador en el nombre'

    def crea(self, n):
        primero = GrupoContactos.objects.count()
        creados = [GrupoContactos.objects.create(nombre=f'Grupo {primero + i}') for i in range(n)]
        for g in creados:
            GrupoContactos.objects.filter(pk=g.pk).update(nombre=f'{g.nombre}, y otro')
            g.refresh_from_db()
        return creados

    def test_con_su_texto(self):
        nombres = {'coma': 'Compras, Contratos y Patrimonio', 'punto_y_coma': 'Comunicación; Prensa',
                   'barra': 'I+D / Innovación', 'barra_a_un_lado': 'Entrada /Salida', 'todo': 'A, B; C / D'}
        grupos = {}
        for clave, nombre in nombres.items():
            grupos[clave] = GrupoContactos.objects.create(nombre=clave)
            GrupoContactos.objects.filter(pk=grupos[clave].pk).update(nombre=nombre)
        # pegada a las dos palabras, la «/» es parte del nombre (como en GrupoContactos.clean)
        pegada = GrupoContactos.objects.create(nombre='Entrada/Salida')
        textos = dict(self.funcion())
        self.assertNotIn(pegada, textos)
        self.assertNotIn(self.d.grupo, textos)
        cola = 'en las plantillas, «A, B» se lee como dos grupos y «A / B» como una ruta: cámbialo por un guion.'
        self.assertEqual(textos[grupos['coma']], f'Su nombre «Compras, Contratos y Patrimonio» lleva comas: {cola}')
        self.assertEqual(textos[grupos['punto_y_coma']], f'Su nombre «Comunicación; Prensa» lleva puntos y comas: '
                                                         f'{cola}')
        self.assertEqual(textos[grupos['barra']], f'Su nombre «I+D / Innovación» lleva «/» entre espacios: {cola}')
        self.assertIn(grupos['barra_a_un_lado'], textos)
        self.assertEqual(textos[grupos['todo']], f'Su nombre «A, B; C / D» lleva comas, puntos y comas y «/» entre '
                                                 f'espacios: {cola}')
        # lo que sale es lo que GrupoContactos.clean no deja guardar
        for grupo in grupos.values():
            grupo.refresh_from_db()
            with self.assertRaises(ValidationError):
                grupo.clean()
        pegada.clean()
        # corregido, deja de salir
        grupo = grupos['barra']
        grupo.nombre = 'I+D - Innovación'
        grupo.full_clean()
        grupo.save()
        self.assertNotIn(grupo, dict(self.funcion()))
        self.assertEqual(len(self.funcion()), 4)


class PersonasQueNoSePuedenCitar(Comun, PruebaWeb):
    funcion = staticmethod(comprobaciones.personas_que_no_se_pueden_citar)
    titulo = 'Personas que no se pueden citar en las plantillas'

    def crea(self, n):
        # de dos en dos, cada una se llama como la otra: n filas
        primero = Contacto.objects.count()
        creadas = []
        for i in range(n):
            nombre = f'Sin Nada {primero + i // 2}'
            creadas.append(Contacto.objects.create(nombre=nombre if i % 2 else nombre.upper()))
        if n % 2:           # la última, con otra que tiene código (esa sí se puede citar)
            Contacto.objects.create(nombre=creadas[-1].nombre, codigo=f'C-{primero}')
        return creadas

    def test_con_su_texto(self):
        ana = Contacto.objects.create(nombre='Ana Pérez')
        otra_ana = Contacto.objects.create(nombre='ana pérez')
        con_codigo = Contacto.objects.create(nombre='Ana Pérez', codigo='E-100')
        con_correo = Contacto.objects.create(nombre='Ana Pérez', correo='ana.perez@example.org')
        con_login = Contacto.objects.create(nombre='Luis Gómez', login='luis.gomez')
        sola = Contacto.objects.create(nombre='Luis Gómez')        # la otra tiene login: por su nombre se encuentra
        unica = Contacto.objects.create(nombre='Marta Ruiz')
        textos = dict(self.funcion())
        self.assertEqual(textos, {
            ana: 'Se llama como «ana pérez», que tampoco tiene login: ponle un login, un código o un correo.',
            otra_ana: 'Se llama como «Ana Pérez», que tampoco tiene login: ponle un login, un código o un correo.'})
        for bien in (con_codigo, con_correo, con_login, sola, unica):
            self.assertNotIn(bien, textos)
        # es lo que importacion.referencias no encuentra: una celda con su nombre es ambigua
        with self.assertRaises(busqueda.Ambigua):
            referencias.persona('Ana Pérez')
        self.assertEqual(referencias.persona('Luis Gómez'), sola)
        self.assertEqual(referencias.persona('Marta Ruiz'), unica)
        # con un código, deja de salir; la otra sigue saliendo: se llama como ella (que tampoco tiene login)
        Contacto.objects.filter(pk=ana.pk).update(codigo='E-200')
        self.assertEqual(dict(self.funcion()), {
            otra_ana: 'Se llama como «Ana Pérez», que tampoco tiene login: ponle un login, un código o un correo.'})
        Contacto.objects.filter(pk=otra_ana.pk).update(login='ana.perez')
        self.assertEqual(self.funcion(), [])

    def test_su_nombre_es_el_login_el_codigo_o_el_correo_de_otra(self):
        """Lo que exporta de ella (su nombre) lo encuentra la búsqueda en la otra (su clave): no vuelve a ella."""
        con_login = Contacto.objects.create(nombre='Ana Con Login', login='ana')
        ana = Contacto.objects.create(nombre='ANA')
        con_codigo = Contacto.objects.create(nombre='Con Código', codigo='E-300')
        e300 = Contacto.objects.create(nombre='e-300')
        con_correo = Contacto.objects.create(nombre='Con Correo', login='otra', correo='buzon@example.org')
        buzon = Contacto.objects.create(nombre='Buzon@example.org')
        textos = dict(self.funcion())
        self.assertEqual(textos, {
            ana: 'Su nombre es el login, el código o el correo de «Ana Con Login»: una celda con él la encuentra a '
                 'ella. Ponle un login, un código o un correo.',
            e300: 'Su nombre es el login, el código o el correo de «Con Código»: una celda con él la encuentra a ella. '
                  'Ponle un login, un código o un correo.',
            buzon: 'Su nombre es el login, el código o el correo de «Con Correo»: una celda con él la encuentra a '
                   'ella. Ponle un login, un código o un correo.'})
        # es lo que importacion.referencias encuentra con lo que se exporta de ella
        for sin_nada, otra in ((ana, con_login), (e300, con_codigo), (buzon, con_correo)):
            self.assertEqual(referencias.persona(referencias.texto_persona(sin_nada)), otra)
        # con un código, deja de salir
        Contacto.objects.filter(pk=ana.pk).update(codigo='E-400')
        self.assertNotIn(ana, dict(self.funcion()))
        self.assertEqual(referencias.persona(referencias.texto_persona(Contacto.objects.get(pk=ana.pk))).pk, ana.pk)


class EmpresaDeUnaPersona(PruebaWeb):
    def test_no_sale_entre_los_proveedores_sin_uso(self):
        empresa = Proveedor.objects.create(nombre='Externa Ejemplo S.L.')
        self.assertIn(empresa, [p for p, _ in nucleo_comprobaciones.proveedores_sin_uso()])
        Contacto.objects.create(nombre='Técnica Externa', tipo='externa', empresa=empresa)
        self.assertNotIn(empresa, [p for p, _ in nucleo_comprobaciones.proveedores_sin_uso()])
