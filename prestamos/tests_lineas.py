"""
Pruebas de las líneas móviles: el número en formato internacional, el
ICCID, un número y una SIM en una sola línea que no está de baja, la fecha de baja, la persona por defecto (la
del móvil), «Por renovar» con los días de aviso de Ajustes, la lista sin las de baja, el coste en la moneda de
Ajustes, el operador, la fila «Móvil» de la persona, la búsqueda, los permisos, las etiquetas, los campos
personalizados y que las consultas no crecen con las líneas.

Lo de otras ramas se mira sin esperarlo: la responsable de una máquina (b-maq), con
skipUnless del campo. Los números son de los reservados para la ficción (+44 7700 900xxx) y los ICCID llevan su dígito
de control.
"""
from datetime import timedelta
from unittest import mock, skipUnless

from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction
from django.db.models import ProtectedError
from django.urls import reverse
from django.utils import timezone

from maquinas.models import Maquina
from nucleo.ficha import url_de
from nucleo.historial import campos_nombre, nombres_de_fotos
from nucleo.models import Ajustes, CampoPersonalizado, Etiqueta, Proveedor, tablas_con_etiquetas
from nucleo.pruebas import ConsultasFijas, PruebaWeb
from personas.models import Contacto

from . import fichas
from .formularios import LineaMovilFormulario
from .lineas import ERROR_NUMERO, con_digito_de_control, digito_de_control, normaliza_numero
from .models import LineaMovil, LineaMovilEvent
from .tests_prestamos import retirada

HOY = timezone.localdate()
LISTA = reverse('prestamos:lineamovil_lista')


def dias(n):
    return HOY + timedelta(days=n)


def numero(n):
    """Un número de los reservados para la ficción: +44 7700 900000 a 900999."""
    return f'+447700900{n:03}'


def iccid(n, cifras=19):
    """Un ICCID inventado de 19 o 20 cifras, con su dígito de control."""
    return con_digito_de_control(f'8944{n:0{cifras - 5}}')


class ConLineas(PruebaWeb):
    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        cls.operador = Proveedor.objects.create(nombre='Operador Ejemplo', tipo=['operador'])
        cls.movil = Maquina.objects.create(nombre='MOVIL-0001')

    def linea(self, n=123, **datos):
        """Una línea guardada como desde la web (con sus comprobaciones)."""
        linea = LineaMovil(numero=datos.pop('numero', numero(n)), **datos)
        linea.full_clean()
        linea.save()
        return linea

    def error(self, linea):
        """Los errores de full_clean() de una línea sin guardar ({} si no tiene)."""
        try:
            linea.full_clean()
        except ValidationError as e:
            return e.message_dict
        return {}

    def datos(self, **cambios):
        """Lo que envía el formulario de alta."""
        return {'numero': '+44 7700 900123', 'tipo_sim': 'fisica', 'estado': 'activa', **cambios}


class Numero(ConLineas):
    def test_con_espacios_y_con_00(self):
        for escrito in ('+44 7700 900123', '0044 7700 900123', '+44 (0)7700 900123', '+44-7700-900.123',
                        '(+44) 7700/900123', ' +44 7700 900123 '):
            with self.subTest(escrito=escrito):
                self.assertEqual(normaliza_numero(escrito), '+447700900123')
        linea = self.linea(numero='0044 7700 900 124')
        self.assertEqual(linea.numero, '+447700900124')
        self.assertEqual(str(linea), '+447700900124')

    def test_sin_prefijo_es_un_error_con_un_ejemplo(self):
        for escrito in ('7700 900123', '447700900123', '+0044 7700 900123', 'móvil de Lucía', '+44 7700 9001AB'):
            with self.subTest(escrito=escrito), self.assertRaisesMessage(ValueError, ERROR_NUMERO):
                normaliza_numero(escrito)
        self.assertIn('+44 7700 900123', ERROR_NUMERO)
        self.assertEqual(self.error(LineaMovil(numero='7700 900123')), {'numero': [ERROR_NUMERO]})

    def test_de_8_a_15_cifras(self):
        self.assertEqual(normaliza_numero('+44 770090'), '+44770090')                # 8
        self.assertEqual(normaliza_numero('+44 7700 900123 456'), '+447700900123456')    # 15
        for escrito in ('+44 77009', '+44 7700 900123 4567'):                        # 7 y 16
            with self.subTest(escrito=escrito), self.assertRaises(ValueError):
                normaliza_numero(escrito)

    def test_obligatorio(self):
        self.assertIn('numero', self.error(LineaMovil(numero='')))

    def test_el_formulario_lo_guarda_normalizado(self):
        """Lo escrito con espacios cabe aunque pase de lo que se guarda, y cleaned_data ya lleva el número sin ellos
        (así lo compara igual una plantilla)."""
        escrito = '+44 (0) 7700 - 900 - 123'
        self.assertGreater(len(escrito), LineaMovil._meta.get_field('numero').max_length)
        formulario = LineaMovilFormulario(self.datos(numero=escrito))
        self.assertTrue(formulario.is_valid(), formulario.errors)
        self.assertEqual(formulario.cleaned_data['numero'], '+447700900123')
        formulario = LineaMovilFormulario(self.datos(numero='7700 900123'))
        self.assertEqual(formulario.errors['numero'], [ERROR_NUMERO])
        r = self.client.post(url_de(LineaMovil, 'nuevo'), self.datos(numero='0044 7700 900125'))
        self.assertEqual(r.status_code, 302)
        self.assertTrue(LineaMovil.objects.filter(numero='+447700900125').exists())


class Iccid(ConLineas):
    def test_19_o_20_cifras(self):
        for n, cifras in ((1, 19), (2, 20)):
            with self.subTest(cifras=cifras):
                linea = self.linea(n, iccid=iccid(n, cifras))
                self.assertEqual(len(linea.iccid), cifras)

    def test_con_espacios(self):
        def con_espacios(sim):
            return ' '.join(sim[i:i + 4] for i in range(0, len(sim), 4))      # como viene impreso en la SIM

        self.assertEqual(self.linea(iccid=con_espacios(iccid(3))).iccid, iccid(3))
        formulario = LineaMovilFormulario(self.datos(numero=numero(124), iccid=f'{con_espacios(iccid(8, 20))}  '))
        self.assertTrue(formulario.is_valid(), formulario.errors)
        self.assertEqual(formulario.cleaned_data['iccid'], iccid(8, 20))

    def test_con_letras_o_de_otro_largo_es_un_error(self):
        for malo in (iccid(4)[:-1] + 'F', iccid(4)[:18], iccid(4) + '12'):
            with self.subTest(malo=malo):
                self.assertEqual(list(self.error(LineaMovil(numero=numero(125), iccid=malo))), ['iccid'])

    def test_el_digito_de_control_no_se_exige(self):
        """Algunos operadores imprimen el ICCID sin él: solo se miran las 19 o 20 cifras."""
        sin = iccid(5)[:-1] + str((int(iccid(5)[-1]) + 1) % 10)
        self.assertEqual(self.linea(iccid=sin).iccid, sin)
        self.assertEqual(digito_de_control('7992739871'), '3')      # el ejemplo de siempre de Luhn
        self.assertEqual(iccid(5)[-1], digito_de_control(iccid(5)[:-1]))


class UnaSolaViva(ConLineas):
    def test_el_mismo_numero(self):
        baja = self.linea(estado='baja')
        viva = self.linea()                                   # una de baja y una viva con el mismo número: sí
        self.assertEqual(LineaMovil.objects.filter(numero=numero(123)).count(), 2)
        errores = self.error(LineaMovil(numero='+44 7700 900123'))
        self.assertEqual(errores, {'numero': ['Ya hay una línea con ese número que no está de baja.']})
        self.assertEqual(self.error(LineaMovil(numero=numero(123), estado='baja')), {})   # otra de baja, sí
        with transaction.atomic(), self.assertRaises(IntegrityError):
            LineaMovil.objects.create(numero=numero(123), estado='suspendida')
        # la de baja no vuelve mientras la otra esté viva
        baja.estado = 'activa'
        self.assertIn('numero', self.error(baja))
        viva.estado = 'baja'
        viva.save()
        self.assertEqual(self.error(baja), {})

    def test_la_misma_sim(self):
        sim = iccid(6)
        self.linea(1, iccid=sim, estado='baja')
        self.linea(2, iccid=sim)
        self.assertEqual(self.error(LineaMovil(numero=numero(3), iccid=sim)),
                         {'iccid': ['Esa SIM (ICCID) ya es de otra línea.']})
        with transaction.atomic(), self.assertRaises(IntegrityError):
            LineaMovil.objects.create(numero=numero(4), iccid=sim)
        # sin ICCID, las que hagan falta
        self.linea(5)
        self.linea(6)


class FechaDeBaja(ConLineas):
    def test_al_pasar_a_baja_y_al_volver(self):
        linea = self.linea(fecha_alta=dias(-400))
        linea.estado = 'suspendida'
        linea.save()
        self.assertIsNone(linea.fecha_baja)
        linea.estado = 'baja'
        linea.save()
        self.assertEqual(LineaMovil.objects.get(pk=linea.pk).fecha_baja, HOY)
        linea.estado = 'activa'
        linea.save()
        self.assertIsNone(LineaMovil.objects.get(pk=linea.pk).fecha_baja)
        # la de antes queda en el historial
        self.assertIn(HOY, LineaMovilEvent.objects.filter(pgh_obj_id=linea.pk).values_list('fecha_baja', flat=True))

    def test_una_fecha_ya_puesta_se_queda(self):
        linea = self.linea()
        linea.estado, linea.fecha_baja = 'baja', dias(-7)
        linea.save()
        self.assertEqual(LineaMovil.objects.get(pk=linea.pk).fecha_baja, dias(-7))

    def test_con_update_fields(self):
        linea = self.linea()
        linea.estado = 'baja'
        linea.save(update_fields=['estado'])
        self.assertEqual(LineaMovil.objects.get(pk=linea.pk).fecha_baja, HOY)

    def test_creada_ya_de_baja_sin_fecha(self):
        self.assertIsNone(self.linea(estado='baja').fecha_baja)

    def test_no_antes_del_alta(self):
        self.assertEqual(self.error(LineaMovil(numero=numero(1), fecha_alta=dias(-1), fecha_baja=dias(-2))),
                         {'fecha_baja': ['La fecha de baja es antes de la de alta.']})


class PersonaPorDefecto(ConLineas):
    def test_sin_dispositivo_ni_persona(self):
        self.assertIsNone(self.linea().persona)

    def test_la_del_movil_con_el_campo_simulado(self):
        """La regla con la responsable que pone b-maq simulada: vale tenga o no el campo."""
        d = self.d
        with mock.patch.object(Maquina, 'responsable', d.inigo, create=True):
            self.assertEqual(self.linea(1, dispositivo=self.movil).persona, d.inigo)
            # una persona ya puesta no cambia
            self.assertEqual(self.linea(2, dispositivo=self.movil, persona=d.lucia).persona, d.lucia)
            # ni una que ya no está se pone sola
            Contacto.objects.filter(pk=d.inigo.pk).update(activo=False)
            d.inigo.refresh_from_db()
            self.assertIsNone(self.linea(3, dispositivo=self.movil).persona)
        # sin la responsable (antes de b-maq), queda vacía
        if not hasattr(Maquina, 'responsable'):
            self.assertIsNone(self.linea(4, dispositivo=self.movil).persona)

    @skipUnless(hasattr(Maquina, 'responsable'), 'Maquina.responsable llega con b-maq')
    def test_la_responsable_del_movil(self):
        d = self.d
        Maquina.objects.filter(pk=self.movil.pk).update(responsable=d.inigo)
        self.movil.refresh_from_db()
        self.assertEqual(self.linea(1, dispositivo=self.movil).persona, d.inigo)
        self.assertEqual(self.linea(2, dispositivo=self.movil, persona=d.lucia).persona, d.lucia)
        # desde la web, igual
        r = self.client.post(url_de(LineaMovil, 'nuevo'), self.datos(numero=numero(3), dispositivo=self.movil.pk))
        self.assertEqual(r.status_code, 302)
        self.assertEqual(LineaMovil.objects.get(numero=numero(3)).persona, d.inigo)


class PorRenovar(ConLineas):
    def setUp(self):
        super().setUp()
        Ajustes.objects.update(dias_aviso=30)       # la caché de Ajustes es por petición

    def test_el_fin_de_permanencia_en_los_dias_de_aviso(self):
        hoy = self.linea(1, fin_permanencia=HOY)
        pronto = self.linea(2, fin_permanencia=dias(30), estado='suspendida')
        self.linea(3, fin_permanencia=dias(31))
        self.linea(4, fin_permanencia=dias(-1))                  # ya pasó: no cuenta
        self.linea(5, fin_permanencia=dias(10), estado='baja')
        self.linea(6)
        self.assertEqual(set(LineaMovil.por_renovar()), {hoy, pronto})
        self.assertTrue(pronto.es_por_renovar())
        self.assertFalse(LineaMovil.objects.get(numero=numero(4)).es_por_renovar())

    def test_caducadas_va_vacia(self):
        """Con ella, el aviso de Inicio (nucleo.vistas.inicio.por_renovar) sale siempre en naranja."""
        self.linea(1, fin_permanencia=dias(-100))
        self.linea(2, fin_permanencia=dias(5))
        self.assertFalse(LineaMovil.caducadas().exists())
        self.assertEqual(LineaMovil.por_renovar().count(), 1)

    def test_el_filtro_y_lo_que_falta(self):
        self.linea(1, fin_permanencia=dias(1))
        self.linea(2, fin_permanencia=dias(20))
        self.linea(3, fin_permanencia=dias(-3))
        self.linea(4, fin_permanencia=dias(90))
        r = self.abre(f'{LISTA}?situacion=renovar')
        self.assertEqual({l.numero for l in r.context['table'].data}, {numero(1), numero(2)})
        self.assertContains(r, 'Por renovar (fin de permanencia en 30 días o menos)')
        self.assertContains(r, 'falta 1 día')
        self.assertContains(r, '<span class="text-orange small">· faltan 20 días</span>', html=True)
        r = self.abre(LISTA)
        self.assertContains(r, 'acabó hace 3 días')
        self.assertContains(r, '<span class="text-secondary small">· faltan 90 días</span>', html=True)
        Ajustes.objects.update(dias_aviso=100)
        self.assertEqual(len(self.abre(f'{LISTA}?situacion=renovar').context['table'].data), 3)


class Lista(ConLineas):
    def test_sin_las_de_baja_por_defecto(self):
        activa = self.linea(1)
        suspendida = self.linea(2, estado='suspendida')
        baja = self.linea(3, estado='baja')
        for consulta, esperado in (('', {activa, suspendida}), ('estado=', {activa, suspendida}),
                                   ('estado=todas', {activa, suspendida, baja}), ('estado=baja', {baja}),
                                   ('estado=suspendida', {suspendida}), ('estado=activa', {activa})):
            with self.subTest(consulta=consulta):
                self.assertEqual(set(self.abre(f'{LISTA}?{consulta}').context['table'].data), esperado)

    def test_filtros_y_busqueda(self):
        d = self.d
        de_lucia = self.linea(1, persona=d.lucia, dispositivo=self.movil, operador=self.operador, extension='4123',
                              contrato='EXP-0042', tipo_sim='esim', iccid=iccid(9))
        del_inigo = self.linea(2, persona=d.inigo, tarifa='Datos 20 GB')
        de_lucia.etiquetas.add(d.etiqueta)
        for consulta, esperado in (
                (f'persona={d.lucia.pk}', {de_lucia}), (f'dispositivo={self.movil.pk}', {de_lucia}),
                (f'operador={self.operador.pk}', {de_lucia}), ('tipo_sim=esim', {de_lucia}),
                (f'etiquetas={d.etiqueta.pk}', {de_lucia}), ('q=EXP-0042', {de_lucia}), ('q=4123', {de_lucia}),
                ('q=datos+20', {del_inigo}), ('q=Inigo', {del_inigo}), ('q=MOVIL-0001', {de_lucia}),
                ('q=7700+900+002', {del_inigo}), ('q=0044+7700+900001', {de_lucia}),
                ('q=447700900002', {del_inigo}), (f'q={iccid(9)[:4]}+{iccid(9)[4:8]}', {de_lucia})):
            with self.subTest(consulta=consulta):
                self.assertEqual(set(self.abre(f'{LISTA}?{consulta}').context['table'].data), esperado)
        r = self.abre(f'{LISTA}?persona={d.lucia.pk}')
        self.assertEqual(r.context['filter'].chips()[0]['texto'], 'Persona: lucia.pruebas · Lucía Pruebas')
        self.assertIn(f'persona={d.lucia.pk}', r.context['url_nuevo'])     # «Añadir» ya la trae
        self.assertEqual(self.abre(r.context['url_nuevo']).context['form'].initial['persona'], str(d.lucia.pk))
        # el desplegable del operador: los que operan alguna línea
        self.assertEqual(list(r.context['filter'].filters['operador'].get_queryset(r.wsgi_request)), [self.operador])

    def test_las_columnas(self):
        self.linea(1, persona=self.d.lucia, dispositivo=self.movil, operador=self.operador, extension='4123',
                   tarifa='Voz y datos')
        r = self.abre(LISTA)
        for texto in ('+447700900001', 'ext. 4123', self.d.lucia.get_absolute_url(), self.movil.get_absolute_url(),
                      self.operador.get_absolute_url(), 'Voz y datos', '<span class="badge bg-green-lt">Activa</span>'):
            with self.subTest(texto=texto):
                self.assertContains(r, texto)

    def test_relacionado_cuenta_todas(self):
        """El operador, el dispositivo y la persona: la tarjeta «Relacionado» cuenta también las de baja, y su enlace
        abre la lista con todas."""
        d = self.d
        self.linea(1, operador=self.operador, dispositivo=self.movil, persona=d.lucia)
        self.linea(2, operador=self.operador, dispositivo=self.movil, persona=d.lucia, estado='baja')
        for obj, campo, texto in ((self.operador, 'operador', 'Líneas móviles (como operador)'),
                                  (self.movil, 'dispositivo', 'Líneas móviles (en este equipo)'),
                                  (d.lucia, 'persona', 'Líneas móviles (que usa)')):
            with self.subTest(campo=campo):
                tarjeta = next(t for t in self.abre(obj.get_absolute_url()).context['relacionados']
                               if t['url'] and t['url'].startswith(LISTA))
                self.assertEqual((tarjeta['texto'], tarjeta['n'], tarjeta['url']),
                                 (texto, 2, f'{LISTA}?{campo}={obj.pk}&estado=todas'))
                self.assertEqual(len(self.abre(tarjeta['url']).context['table'].data), 2)
        # el de un proveedor sin líneas también abre (vacía)
        otro = Proveedor.objects.create(nombre='Sin líneas S.L.')
        r = self.abre(f'{LISTA}?operador={otro.pk}&estado=todas')
        self.assertEqual(len(r.context['table'].data), 0)
        self.assertFalse(r.context['filter'].errors)

    def test_el_menu(self):
        r = self.abre(LISTA)
        seccion = next(s for s in r.context['menu'] if s['titulo'] == 'Todo el inventario')
        textos = [e['texto'] for e in seccion['entradas']]
        self.assertEqual(textos[textos.index('Accesos') + 1], 'Líneas móviles')
        self.assertEqual(r.context['menu_url_activa'], LISTA)


class Ficha(ConLineas):
    def test_ficha_e_historial(self):
        linea = self.linea(persona=self.d.lucia, operador=self.operador, fin_permanencia=dias(400),
                           fecha_alta=dias(-30))
        linea.tarifa = 'Ilimitada'
        linea.save()
        self.assertEqual(LineaMovilEvent.objects.filter(pgh_obj_id=linea.pk).count(), 2)
        r = self.abre(linea.get_absolute_url())
        datos = {c['etiqueta']: c['valor'] for c in r.context['campos']}
        self.assertEqual(r.context['titulo'], '+447700900123')
        self.assertIn(self.d.lucia.get_absolute_url(), datos['Persona'])
        self.assertIn(self.operador.get_absolute_url(), datos['Operador'])
        self.assertEqual(datos['Tipo de SIM'], 'Física')
        self.assertIn('faltan 400 días', datos['Fin de permanencia'])
        self.assertContains(r, '<span class="badge bg-green-lt">Activa</span>', html=True)
        self.assertContains(self.abre(url_de(LineaMovil, 'historial', linea.pk)), 'Ilimitada')

    def test_borrada_se_nombra_por_su_numero(self):
        linea = self.linea()
        pk = linea.pk
        linea.delete()
        borrada = LineaMovilEvent.objects.get(pgh_obj_id=pk, pgh_label='delete')
        self.assertEqual(campos_nombre(LineaMovilEvent), ['numero'])
        self.assertEqual(nombres_de_fotos([(borrada, LineaMovil)]), ['+447700900123'])


class Coste(ConLineas):
    def test_con_la_moneda_y_el_separador_de_ajustes(self):
        linea = self.linea(coste_mensual='1250.5')
        for moneda, separador, esperado in (('EUR', ',', '1.250,50 €'), ('USD', '.', '1,250.50 $')):
            with self.subTest(moneda=moneda):
                Ajustes.objects.update(moneda=moneda, separador_decimal=separador)
                self.assertContains(self.abre(LISTA), esperado)
                datos = {c['etiqueta']: c['valor'] for c in self.abre(linea.get_absolute_url()).context['campos']}
                self.assertEqual(datos['Coste mensual'], esperado)


class Borrar(ConLineas):
    def test_el_operador_no_se_borra(self):
        self.linea(operador=self.operador, estado='baja')
        with self.assertRaises(ProtectedError):
            self.operador.delete()
        r = self.client.post(url_de(Proveedor, 'borrar', self.operador.pk), follow=True)
        self.assertContains(r, 'No se puede borrar')
        self.assertTrue(Proveedor.objects.filter(pk=self.operador.pk).exists())

    def test_el_dispositivo_y_la_persona_si(self):
        persona = Contacto.objects.create(nombre='Persona de paso')
        linea = self.linea(dispositivo=self.movil, persona=persona)
        self.movil.delete()
        persona.delete()
        linea.refresh_from_db()
        self.assertEqual((linea.dispositivo, linea.persona), (None, None))


class FilaMovil(ConLineas):
    def campos(self, persona):
        return self.abre(persona.get_absolute_url()).context['campos']

    def test_detras_de_telefono_con_sus_lineas_vivas(self):
        d = self.d
        Contacto.objects.filter(pk=d.lucia.pk).update(telefono='+44 20 7946 0000')
        primera = self.linea(1, persona=d.lucia, extension='4123')
        segunda = self.linea(2, persona=d.lucia, estado='suspendida')
        self.linea(3, persona=d.lucia, estado='baja')
        self.linea(4, persona=d.inigo)
        campos = self.campos(d.lucia)
        etiquetas = [c['etiqueta'] for c in campos]
        movil = campos[etiquetas.index('Teléfono') + 1]
        self.assertEqual((movil['etiqueta'], movil['vacio']), ('Móvil', False))
        self.assertEqual(str(movil['valor']),
                         f'<a href="{primera.get_absolute_url()}">+447700900001</a> <span class="text-secondary small">'
                         f'· ext. 4123</span>, <a href="{segunda.get_absolute_url()}">+447700900002</a>')
        self.assertEqual(campos[etiquetas.index('Teléfono')]['valor'], '+44 20 7946 0000')   # el Teléfono, igual

    def test_sin_lineas_vacia(self):
        movil = next(c for c in self.campos(self.d.inigo) if c['etiqueta'] == 'Móvil')
        self.assertEqual((movil['valor'], movil['vacio']), (None, True))

    def test_una_consulta_y_la_registra_ready(self):
        from django.apps import apps

        from nucleo import ficha
        self.linea(1, persona=self.d.lucia)
        with self.assertNumQueries(1):
            fichas.fila_movil(self.d.lucia)
        apps.get_app_config('prestamos').ready()
        self.assertEqual(ficha.CAMPOS_DE_FUERA['personas.Contacto'].count(fichas.fila_movil), 1)
        self.assertEqual(LineaMovil.moviles_de(self.d.lucia).get().numero, numero(1))


class Busqueda(ConLineas):
    def test_por_el_numero_escrito_con_espacios(self):
        d = self.d
        linea = self.linea(persona=d.lucia, dispositivo=self.movil, extension='4123', iccid=iccid(7))
        self.linea(200, persona=d.inigo)
        for q in ('+44 7700 900123', '7700 900123', '0044 7700 900 123', '447700900123', '4123',
                  ' '.join(iccid(7)[i:i + 4] for i in range(0, 19, 4))):
            with self.subTest(q=q):
                r = self.abre(reverse('buscar'), data={'q': q})
                grupo = next(g for g in r.context['grupos'] if g['titulo'] == 'Líneas móviles')
                self.assertEqual([f['url'] for f in grupo['filas']], [linea.get_absolute_url()])
                self.assertEqual(grupo['filas'][0]['detalle'], 'lucia.pruebas · Lucía Pruebas · MOVIL-0001')
        # y por quien la usa, como «Buscar» de la lista
        r = self.abre(reverse('buscar'), data={'q': 'Lucía'})
        grupo = next(g for g in r.context['grupos'] if g['titulo'] == 'Líneas móviles')
        self.assertEqual([f['url'] for f in grupo['filas']], [linea.get_absolute_url()])

    def test_sin_permiso_no_sale(self):
        self.linea()
        self.client.force_login(self.usuario_con_grupo('Solo lectura'))
        r = self.abre(reverse('buscar'), data={'q': '7700 900123'})
        self.assertIn('Líneas móviles', [g['titulo'] for g in r.context['grupos']])
        from django.contrib.auth import get_user_model
        self.client.force_login(get_user_model().objects.create_user('sin.grupo', '', None))
        r = self.abre(reverse('buscar'), data={'q': '7700 900123'})
        self.assertNotIn('Líneas móviles', [g['titulo'] for g in r.context['grupos']])


class Permisos(ConLineas):
    def test_lo_ven_los_dos_y_solo_uso_diario_lo_cambia(self):
        linea = self.linea(1)
        datos = self.datos(numero=numero(2), operador=self.operador.pk)
        lectura = self.usuario_con_grupo('Solo lectura')
        self.client.force_login(lectura)
        for url in (LISTA, linea.get_absolute_url(), url_de(LineaMovil, 'historial', linea.pk)):
            self.abre(url)
        for url in (url_de(LineaMovil, 'nuevo'), url_de(LineaMovil, 'editar', linea.pk),
                    url_de(LineaMovil, 'borrar', linea.pk)):
            self.abre(url, codigo=403)
            self.assertEqual(self.client.post(url, datos).status_code, 403)
        diario = self.usuario_con_grupo('Uso diario')
        self.client.force_login(diario)
        self.assertEqual(self.client.post(url_de(LineaMovil, 'nuevo'), datos).status_code, 302)
        nueva = LineaMovil.objects.get(numero=numero(2))
        self.assertEqual(self.client.post(url_de(LineaMovil, 'editar', nueva.pk), {**datos, 'tarifa': 'x'}).status_code,
                         302)
        self.assertEqual(self.client.post(url_de(LineaMovil, 'borrar', nueva.pk)).status_code, 302)
        self.assertEqual(list(LineaMovil.objects.all()), [linea])
        # un operador nuevo es un proveedor nuevo: «Uso diario» no lo crea
        self.assertFalse(diario.has_perm('nucleo.add_proveedor'))
        self.assertTrue(diario.has_perm('prestamos.add_lineamovil'))


class Formulario(ConLineas):
    def test_sin_las_maquinas_retiradas_ni_las_personas_que_ya_no_estan(self):
        """El dispositivo, sin lo retirado (Maquina.RETIRADOS, de b-maq: mientras no esté, Averiada hace de
        Retirada); la persona, sin las que ya no están."""
        parche, estado = retirada()
        vieja = Maquina.objects.create(nombre='MOVIL-VIEJO', estado=estado)
        ida = Contacto.objects.create(nombre='Persona que se fue', activo=False)
        with parche:
            formulario = LineaMovilFormulario()
            self.assertIn(self.movil, formulario.fields['dispositivo'].queryset)
            self.assertNotIn(vieja, formulario.fields['dispositivo'].queryset)
            self.assertNotIn(ida, formulario.fields['persona'].queryset)

    def test_los_grupos_del_formulario(self):
        r = self.abre(url_de(LineaMovil, 'nuevo'))
        bloques = {b['titulo']: [c.name for c in b['campos']] for b in r.context['form'].bloques()}
        self.assertEqual(bloques['Línea'], ['numero', 'iccid', 'tipo_sim', 'estado', 'extension'])
        self.assertEqual(bloques['Quién la usa'], ['persona', 'dispositivo'])
        self.assertEqual(bloques['Contrato'], ['operador', 'tarifa', 'coste_mensual', 'contrato', 'fecha_alta',
                                               'fin_permanencia', 'fecha_baja'])
        self.assertNotIn('Otros datos', bloques)

    def test_por_defecto_fisica_y_activa(self):
        linea = self.linea()
        self.assertEqual((linea.tipo_sim, linea.estado), ('fisica', 'activa'))


class EtiquetasYCamposPersonalizados(ConLineas):
    def test_las_etiquetas_en_se_usa_en(self):
        self.assertIn(('prestamos.LineaMovil', 'Líneas móviles'), tablas_con_etiquetas())
        solo_lineas = Etiqueta.objects.create(nombre='Flota', se_usa_en=['prestamos.LineaMovil'])
        de_otra = Etiqueta.objects.create(nombre='Solo máquinas', se_usa_en=['maquinas.Maquina'])
        opciones = [o for o, _ in LineaMovilFormulario().fields['etiquetas'].widget.choices]
        valores = {getattr(o, 'value', o) for o in opciones}
        self.assertIn(solo_lineas.pk, valores)
        self.assertNotIn(de_otra.pk, valores)

    def test_un_campo_personalizado_en_el_formulario_y_en_la_ficha(self):
        campo = CampoPersonalizado.objects.create(tabla='prestamos.LineaMovil', nombre='Centro de coste')
        r = self.abre(url_de(LineaMovil, 'nuevo'))
        self.assertIn(campo.nombre_campo, r.context['form'].fields)
        r = self.client.post(url_de(LineaMovil, 'nuevo'), self.datos(**{campo.nombre_campo: 'CC-07'}))
        self.assertEqual(r.status_code, 302)
        linea = LineaMovil.objects.get()
        self.assertEqual(linea.campos_extra, {campo.clave: 'CC-07'})
        datos = {c['etiqueta']: c['valor'] for c in self.abre(linea.get_absolute_url()).context['campos']}
        self.assertEqual(datos['Centro de coste'], 'CC-07')


class Rendimiento(ConsultasFijas):
    def crea(self, desde, cuantas):
        """Líneas de todo tipo: con persona, dispositivo, operador, etiquetas y permanencia; vivas y de baja."""
        d = self.d
        operador = Proveedor.objects.get_or_create(nombre='Operador Ejemplo')[0]
        for i in range(desde, desde + cuantas):
            movil = Maquina.objects.create(nombre=f'MOVIL-{i:04}', categoria=d.categorias['Sobremesa'])
            # la primera, de las que salen en todas las listas de la prueba (viva, de Lucía y por renovar)
            linea = LineaMovil.objects.create(numero=numero(i), persona=d.inigo if i % 2 else d.lucia,
                                              dispositivo=movil, operador=operador, extension=str(4000 + i),
                                              estado='baja' if i % 3 == 2 else 'activa', coste_mensual='12.50',
                                              fin_permanencia=dias(i * 10))
            linea.etiquetas.add(d.etiqueta)

    def test_con_1_y_con_20(self):
        d = self.d
        urls = [LISTA, f'{LISTA}?estado=todas', f'{LISTA}?situacion=renovar', f'{LISTA}?sort=persona',
                f'{LISTA}?q=7700+900', f'{LISTA}?persona={d.lucia.pk}', d.lucia.get_absolute_url(),
                d.inigo.get_absolute_url()]
        self.crea(0, 1)
        antes = {url: self.consultas(url) for url in urls}
        primera = LineaMovil.objects.order_by('pk').first()
        ficha = self.consultas(primera.get_absolute_url())
        self.crea(1, 19)
        for url in urls:
            with self.subTest(url=url):
                self.assertEqual(self.consultas(url), antes[url], f'{url}: las consultas crecen con las filas')
        self.assertEqual(self.consultas(primera.get_absolute_url()), ficha)
