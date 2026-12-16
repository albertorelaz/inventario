"""
Proveedor, IMEI, gestor de contraseñas, garantía y Origen del alta de una máquina:
- el IMEI y el IMEI 2: sin espacios, guiones ni puntos, 15 cifras con su dígito de control (Luhn); ninguno es el IMEI ni
  el IMEI 2 de otra máquina; en el formulario, en la plantilla, en «Buscar» y en el buscador general;
- el proveedor: en el formulario, la ficha, el filtro y el «Relacionado» del proveedor; al importar, si falta, se crea
  con aviso y pide su permiso («Uso diario» no lo tiene); un proveedor con máquinas no sale entre los que no usa nada;
- la entrada en el gestor de contraseñas, en la ficha; «Credenciales admin OK» ya no es una columna: bloquea la hoja
  hasta marcarla «Ignorar»;
- la garantía: el aviso «caduca pronto» con los días de aviso de Ajustes, en la ficha y en la lista; el fin no puede ir
  antes de la compra; el filtro Garantía (pronto, vencida, vigente, sin_fecha); el botón «Comprobar garantía», con el nº
  de serie codificado, en otra pestaña;
- el Origen del alta: en la web solo se exporta (al importar, Importación); importa_global lo guarda tal cual;
- 0014: desde 0013, la casilla «Credenciales admin OK» marcada pasa a los comentarios.
Todo inventado: los IMEI, generados con su dígito de control; example.org.
"""
from datetime import timedelta

from django.contrib.auth.models import Permission
from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction
from django.urls import reverse
from django.utils import timezone

from importacion import proceso
from importacion.tests import excel_con
from importacion.tests_cambios import Cambios
from nucleo.comprobaciones import proveedores_sin_uso
from nucleo.historial import eventos
from nucleo.models import Ajustes, Proveedor
from nucleo.pruebas import PruebaWeb

from .formularios import MaquinaFormulario
from .models import Fabricante, Garantia, Maquina, Modelo, imei_valido, normaliza_imei
from .pruebas import DesdeLaMigracion
from .vistas import boton_garantia


def con_control(catorce):
    """Un IMEI inventado: las 14 cifras y su dígito de control (Luhn)."""
    suma = 0
    for i, cifra in enumerate(int(c) for c in reversed(catorce)):
        if i % 2 == 0:
            cifra *= 2
            cifra -= 9 if cifra > 9 else 0
        suma += cifra
    return catorce + str((10 - suma % 10) % 10)


IMEI_1, IMEI_2, IMEI_3 = (con_control(f'3500000000{n:04d}') for n in (1, 2, 3))


def mal_control(imei):
    """El mismo IMEI con otro dígito de control."""
    return imei[:-1] + str((int(imei[-1]) + 1) % 10)


class Imei(Cambios):
    def test_formato_y_digito_de_control(self):
        self.assertEqual(normaliza_imei(' 35-000000.000001 4 '), '350000000000014')
        self.assertTrue(imei_valido(IMEI_1))
        for malo in (mal_control(IMEI_1), IMEI_1[:-1], IMEI_1 + '0', 'A' + IMEI_1[1:], ''):
            with self.subTest(malo):
                self.assertFalse(imei_valido(malo))

    def test_se_guarda_sin_espacios_guiones_ni_puntos(self):
        movil = Maquina(nombre='MOVIL-A', imei=f'{IMEI_1[:2]} {IMEI_1[2:8]}-{IMEI_1[8:14]}.{IMEI_1[14]}')
        movil.full_clean()
        movil.save()
        self.assertEqual(Maquina.objects.get(pk=movil.pk).imei, IMEI_1)

    def test_el_formulario(self):
        datos = {'tipo': 'fisica', 'nombre': 'MOVIL-WEB', 'estado': 'activa', 'imei': mal_control(IMEI_1)}
        formulario = MaquinaFormulario(data=datos)
        self.assertFalse(formulario.is_valid())
        self.assertIn('dígito de control', formulario.errors['imei'][0])
        r = self.client.post(reverse('maquinas:maquina_nuevo'), {**datos, 'imei': IMEI_1, 'imei_2': IMEI_2})
        self.assertEqual(r.status_code, 302)
        self.assertEqual(Maquina.objects.filter(nombre='MOVIL-WEB').values_list('imei', 'imei_2').get(), (IMEI_1, IMEI_2))

    def test_no_se_repite_ni_cruzado(self):
        Maquina.objects.create(nombre='MOVIL-A', imei=IMEI_1, imei_2=IMEI_2)
        for imei, imei_2, campo, dice in ((IMEI_1, '', 'imei', 'el IMEI de la máquina «MOVIL-A»'),
                                          (IMEI_2, '', 'imei', 'el IMEI 2 de la máquina «MOVIL-A»'),
                                          (IMEI_3, IMEI_1, 'imei_2', 'el IMEI de la máquina «MOVIL-A»'),
                                          (IMEI_3, IMEI_3, 'imei_2', 'el mismo que el IMEI')):
            with self.subTest(imei=imei, imei_2=imei_2):
                with self.assertRaises(ValidationError) as e:
                    Maquina(nombre='MOVIL-B', imei=imei, imei_2=imei_2).full_clean()
                self.assertIn(dice, e.exception.message_dict[campo][0])
        # y en la base, cada uno cuando tiene valor (muchas sin IMEI)
        Maquina.objects.create(nombre='SIN-IMEI-1')
        Maquina.objects.create(nombre='SIN-IMEI-2')
        with transaction.atomic(), self.assertRaises(IntegrityError):
            Maquina.objects.create(nombre='MOVIL-C', imei=IMEI_1)
        with transaction.atomic(), self.assertRaises(IntegrityError):
            Maquina.objects.create(nombre='MOVIL-D', imei_2=IMEI_2)

    def test_buscar_por_imei(self):
        movil = Maquina.objects.create(nombre='MOVIL-PERDIDO', imei=IMEI_1, imei_2=IMEI_2)
        escrito = f'{IMEI_2[:6]} {IMEI_2[6:]}'
        r = self.abre(reverse('maquinas:maquina_lista') + f'?q={IMEI_1[3:12]}')
        self.assertEqual(list(r.context['filter'].qs), [movil])
        r = self.abre(reverse('buscar') + f'?q={escrito}', follow=True)
        self.assertContains(r, 'MOVIL-PERDIDO')

    def test_en_la_plantilla(self):
        Maquina.objects.create(nombre='MOVIL-YA-ESTA', imei_2=IMEI_3)
        _, analisis = self.sube({'Máquinas': [
            ['Nombre *', 'IMEI', 'IMEI 2'],
            ['MOVIL-1', f'{IMEI_1[:8]} {IMEI_1[8:]}', IMEI_2],
            ['MOVIL-2', mal_control(IMEI_1), ''],
            ['MOVIL-3', IMEI_3, '']]}, cambios=False)
        bien, mal, repetido = self.filas(analisis)
        self.assertEqual(bien.estado, 'nueva', bien.errores)
        for fila in (mal, repetido):
            self.assertEqual(fila.estado, 'error')
            self.assertTrue(any(e.startswith('IMEI: ') for e in fila.errores), fila.errores)
        self.assertIn('Ese IMEI es el IMEI 2 de la máquina «MOVIL-YA-ESTA».', ' '.join(repetido.errores))


class ProveedorDeLaMaquina(Cambios):
    def test_formulario_ficha_filtro_y_relacionado(self):
        proveedor = self.d.proveedor
        r = self.client.post(reverse('maquinas:maquina_nuevo'), {'tipo': 'fisica', 'nombre': 'PC-COMPRADO',
                                                                 'estado': 'activa', 'proveedor': proveedor.pk})
        self.assertEqual(r.status_code, 302, r.content.decode()[:2000])
        pc = Maquina.objects.get(nombre='PC-COMPRADO')
        self.assertEqual(pc.proveedor, proveedor)
        self.assertContains(self.abre(pc.get_absolute_url()), proveedor.get_absolute_url())
        r = self.abre(reverse('maquinas:maquina_lista') + f'?proveedor={proveedor.pk}')
        self.assertEqual(list(r.context['filter'].qs), [pc])
        # «Añadir» desde esa lista: con su proveedor
        self.assertIn(f'proveedor={proveedor.pk}', r.context['url_nuevo'])
        # «Relacionado» de la ficha del proveedor: sus máquinas, con todas (también las retiradas)
        pc.estado = 'retirada'
        pc.save()
        maquinas = next(x for x in self.abre(proveedor.get_absolute_url()).context['relacionados']
                        if x['texto'] == 'Máquinas')
        self.assertEqual((maquinas['n'], maquinas['url']),
                         (1, reverse('maquinas:maquina_lista') + f'?proveedor={proveedor.pk}&estado=todas'))
        # y no se puede borrar mientras la tenga (PROTECT)
        from django.db.models import ProtectedError
        with self.assertRaises(ProtectedError):
            proveedor.delete()

    def test_un_proveedor_con_maquinas_se_usa(self):
        usado = Proveedor.objects.create(nombre='Tienda Ejemplo S.L.')
        Maquina.objects.create(nombre='PC-DE-LA-TIENDA', proveedor=usado)
        self.assertNotIn(usado, [p for p, _ in proveedores_sin_uso()])
        suelto = Proveedor.objects.create(nombre='Nadie Ejemplo S.L.')
        self.assertIn(suelto, [p for p, _ in proveedores_sin_uso()])

    def test_al_importar_se_crea_con_aviso(self):
        importacion, analisis = self.sube({'Máquinas': [['Nombre *', 'Proveedor'],
                                                        ['PC-COMPRADO', 'Distribuidora Nueva Ejemplo S.L.'],
                                                        ['PC-DEL-DE-SIEMPRE', self.d.proveedor.nombre.upper()]]},
                                          cambios=False)
        nuevo, de_siempre = self.filas(analisis)
        self.assertEqual((nuevo.estado, nuevo.errores), ('nueva', []))
        self.assertIn('Se creará el proveedor «Distribuidora Nueva Ejemplo S.L.».', nuevo.avisos)
        self.assertEqual((de_siempre.estado, de_siempre.avisos), ('nueva', []))
        self.importa(importacion)
        self.assertEqual(Maquina.objects.get(nombre='PC-COMPRADO').proveedor.nombre, 'Distribuidora Nueva Ejemplo S.L.')
        self.assertEqual(Maquina.objects.get(nombre='PC-DEL-DE-SIEMPRE').proveedor, self.d.proveedor)

    def test_crearlo_pide_su_permiso(self):
        diario = self.usuario_con_grupo('Uso diario')
        self.assertFalse(diario.has_perm('nucleo.add_proveedor'))
        self.client.force_login(diario)
        hoja = {'Máquinas': [['Nombre *', 'Proveedor'], ['PC-COMPRADO', 'Distribuidora Nueva Ejemplo S.L.'],
                             ['PC-DEL-DE-SIEMPRE', self.d.proveedor.nombre]]}
        _, analisis = self.sube(hoja, cambios=False)
        nuevo, de_siempre = self.filas(analisis)
        self.assertEqual(nuevo.estado, 'error')
        self.assertIn('No tienes permiso para crear el proveedor «Distribuidora Nueva Ejemplo S.L.».', nuevo.errores)
        self.assertEqual(de_siempre.estado, 'nueva', de_siempre.errores)
        diario.user_permissions.add(Permission.objects.get(codename='add_proveedor', content_type__app_label='nucleo'))
        _, analisis = self.sube(hoja, cambios=False)
        self.assertEqual([f.estado for f in self.filas(analisis)], ['nueva', 'nueva'])

    def test_cambia_en_altas_y_cambios(self):
        self.d.pc.proveedor = self.d.proveedor
        self.d.pc.save()
        importacion, analisis = self.sube({'Máquinas': [['Nombre *', 'Proveedor'], [self.d.pc.nombre, 'Otra Ejemplo S.A.']]})
        fila, = self.filas(analisis)
        self.assertEqual(fila.estado, 'cambia', fila.errores)
        self.assertEqual(self.cambios(fila), [f'Proveedor: {self.d.proveedor} → Otra Ejemplo S.A. (se crea al importar)'])
        self.importa(importacion)
        self.d.pc.refresh_from_db()
        self.assertEqual(self.d.pc.proveedor.nombre, 'Otra Ejemplo S.A.')


class GestorDeContrasenas(Cambios):
    def test_en_la_ficha_y_en_la_plantilla(self):
        importacion, analisis = self.sube({'Máquinas': [
            ['Nombre *', 'Entrada en el gestor de contraseñas'], ['SRV-GESTOR', 'Servidores / SRV-GESTOR']]},
            cambios=False)
        self.importa(importacion)
        srv = Maquina.objects.get(nombre='SRV-GESTOR')
        self.assertEqual(srv.entrada_gestor, 'Servidores / SRV-GESTOR')
        r = self.abre(srv.get_absolute_url())
        # con su botón de copiar
        self.assertContains(r, 'En el gestor de contraseñas: <span class="inv-copiable"><span class="font-monospace">'
                               'Servidores / SRV-GESTOR</span>', html=False)
        self.assertContains(r, 'data-inv-copiar="Servidores / SRV-GESTOR"')
        self.assertNotContains(r, 'Credenciales admin')

    def test_la_cabecera_de_las_credenciales_bloquea_hasta_ignorarla(self):
        contenido = excel_con({'Máquinas': [['Nombre *', 'Credenciales admin OK'], ['SRV-VIEJO', 'Sí']]})
        hoja, = proceso.Analisis(contenido).hojas
        self.assertEqual((hoja.hoja.sobran, hoja.filas[0].estado), (['Credenciales admin OK'], 'error'))
        hoja, = proceso.Analisis(contenido, ignoradas={'Máquinas': ['Credenciales admin OK']}).hojas
        self.assertEqual(hoja.filas[0].estado, 'nueva')


class Garantia_(Cambios):
    def setUp(self):
        super().setUp()
        ajustes = Ajustes.actuales()
        ajustes.dias_aviso = 30
        ajustes.save()
        self.hoy = timezone.localdate()

    def maquinas(self):
        """Una por cada situación de su garantía, con 30 días de aviso."""
        return {Garantia.PRONTO: Maquina.objects.create(nombre='PC-PRONTO', fin_garantia=self.hoy + timedelta(days=20)),
                Garantia.VENCIDA: Maquina.objects.create(nombre='PC-VENCIDA', fin_garantia=self.hoy - timedelta(days=1)),
                Garantia.VIGENTE: Maquina.objects.create(nombre='PC-VIGENTE', fin_garantia=self.hoy + timedelta(days=40)),
                'hoy': Maquina.objects.create(nombre='PC-HOY', fin_garantia=self.hoy)}

    def test_el_aviso_con_los_dias_de_ajustes(self):
        m = self.maquinas()
        self.assertContains(self.abre(m[Garantia.PRONTO].get_absolute_url()), 'caduca pronto: faltan 20 días')
        self.assertContains(self.abre(m['hoy'].get_absolute_url()), 'caduca hoy')
        self.assertContains(self.abre(m[Garantia.VENCIDA].get_absolute_url()), 'vencida')
        r = self.abre(m[Garantia.VIGENTE].get_absolute_url())
        self.assertNotContains(r, 'caduca pronto')
        self.assertNotContains(r, 'vencida')
        # con más días de aviso, la de 40 también
        ajustes = Ajustes.actuales()
        ajustes.dias_aviso = 60
        ajustes.save()
        self.assertContains(self.abre(m[Garantia.VIGENTE].get_absolute_url()), 'caduca pronto: faltan 40 días')
        # en la lista
        r = self.abre(reverse('maquinas:maquina_lista') + '?q=PC-PRONTO')
        self.assertContains(r, 'caduca pronto: faltan 20 días')

    def test_el_filtro(self):
        m = self.maquinas()
        lista = reverse('maquinas:maquina_lista')
        for valor, esperadas in ((Garantia.PRONTO, {m[Garantia.PRONTO], m['hoy']}),
                                 (Garantia.VENCIDA, {m[Garantia.VENCIDA]}),
                                 (Garantia.VIGENTE, {m[Garantia.VIGENTE]})):
            with self.subTest(valor):
                self.assertEqual(set(self.abre(f'{lista}?garantia={valor}').context['filter'].qs), esperadas)
        sin_fecha = set(self.abre(f'{lista}?garantia=sin_fecha').context['filter'].qs)
        self.assertTrue(sin_fecha)
        self.assertFalse(sin_fecha & set(m.values()))
        self.assertEqual(sin_fecha, set(Maquina.objects.exclude(Maquina.RETIRADOS).filter(fin_garantia=None)))

    def test_no_acaba_antes_de_la_compra(self):
        with self.assertRaises(ValidationError) as e:
            Maquina(nombre='PC-AL-REVES', fecha_compra=self.hoy, fin_garantia=self.hoy - timedelta(days=1)).full_clean()
        self.assertIn('fin_garantia', e.exception.message_dict)
        Maquina(nombre='PC-EL-MISMO-DIA', fecha_compra=self.hoy, fin_garantia=self.hoy).full_clean()

    def test_comprobar_garantia(self):
        acme = Fabricante.objects.create(nombre='Acme Garantías',
                                         url_garantia='https://garantia.example.org/consulta?serie={serie}')
        modelo = Modelo.objects.create(fabricante=acme, nombre='Portátil 14')
        pc = Maquina.objects.create(nombre='PC-CON-SERIE', modelo=modelo, num_serie='AB/12 3#?&ñ')
        r = self.abre(pc.get_absolute_url())
        self.assertContains(r, 'href="https://garantia.example.org/consulta?serie=AB%2F12%203%23%3F%26%C3%B1" '
                               'target="_blank" rel="noopener noreferrer"')
        self.assertContains(r, 'Comprobar garantía')
        # sin nº de serie, sin URL en su fabricante o sin modelo, no sale
        for otra in (Maquina.objects.create(nombre='PC-SIN-SERIE', modelo=modelo),
                     Maquina.objects.create(nombre='PC-SIN-URL', modelo=self.d.modelo_pc, num_serie='SN-0001'),
                     Maquina.objects.create(nombre='PC-SIN-MODELO', num_serie='SN-0002')):
            with self.subTest(otra.nombre):
                self.assertNotContains(self.abre(otra.get_absolute_url()), 'Comprobar garantía')
        # solo http o https
        self.assertEqual(boton_garantia('javascript:alert(1)'), '')
        self.assertIn('https://garantia.example.org/x', boton_garantia('https://garantia.example.org/x'))


class Criticidad(PruebaWeb):
    def test_el_filtro(self):
        critica = Maquina.objects.create(nombre='SRV-CRITICO', criticidad='critica')
        r = self.abre(reverse('maquinas:maquina_lista') + '?criticidad=critica')
        self.assertEqual(list(r.context['filter'].qs), [critica])


class OrigenDelAlta(Cambios):
    HOJA = [['Nombre *', 'Origen del alta'], ['PC-DESCUBIERTO', 'Descubrimiento (aprobada)'], ['PC-A-MANO', 'Manual'],
            ['PC-SIN-ORIGEN', '']]

    def test_importa_global_lo_guarda_tal_cual(self):
        proceso.Analisis(excel_con({'Máquinas': self.HOJA}), grande=True).sin_errores()
        self.assertEqual(dict(Maquina.objects.filter(nombre__in=['PC-DESCUBIERTO', 'PC-A-MANO', 'PC-SIN-ORIGEN'])
                              .values_list('nombre', 'origen_alta')),
                         {'PC-DESCUBIERTO': 'descubrimiento', 'PC-A-MANO': 'manual', 'PC-SIN-ORIGEN': 'importacion'})

    def test_uno_que_no_existe_avisa(self):
        analisis = proceso.Analisis(excel_con({'Máquinas': [['Nombre *', 'Origen del alta'], ['PC-RARO', 'Inventado']]}),
                                    grande=True)
        analisis.sin_errores()
        fila, = analisis.hojas[0].filas
        self.assertTrue(any(a.startswith('Origen del alta: ') for a in fila.avisos), fila.avisos)
        self.assertEqual(Maquina.objects.get(nombre='PC-RARO').origen_alta, 'importacion')

    def test_en_la_web_solo_se_exporta(self):
        importacion, analisis = self.sube({'Máquinas': self.HOJA}, cambios=False)
        hoja = analisis.hojas[0]
        self.assertEqual((hoja.hoja.sobran, hoja.hoja.no_se_leen), ([], ['Origen del alta']))
        self.importa(importacion)
        self.assertEqual(set(Maquina.objects.filter(nombre__startswith='PC-').filter(
            nombre__in=['PC-DESCUBIERTO', 'PC-A-MANO', 'PC-SIN-ORIGEN']).values_list('origen_alta', flat=True)),
            {'importacion'})


class CredencialesALosComentarios(DesdeLaMigracion):
    """0014: desde 0013 (con «Credenciales admin OK», como la marcaba la web)."""
    ANTES = ('maquinas', '0013_responsable_y_departamento')
    NOTA = 'Credenciales de administrador comprobadas: tenía marcada la casilla «Credenciales admin OK», que ya no existe.'

    def test_hacia_delante_atras_y_otra_vez(self):
        antes, _ = self.migra(self.ANTES)
        Maq = antes.get_model('maquinas', 'Maquina')
        con_nota = Maq.objects.create(nombre='srv-comprobado', credenciales_ok=True, comentarios='En el CPD')
        sin_nada = Maq.objects.create(nombre='srv-comprobado-2', credenciales_ok=True)
        no = Maq.objects.create(nombre='pc-sin-comprobar', credenciales_ok=False, comentarios='Nada')

        _, salida = self.migra()
        maquinas = {m.pk: m for m in Maquina.objects.all()}
        self.assertEqual(maquinas[con_nota.pk].comentarios, f'En el CPD\n\n{self.NOTA}')
        self.assertEqual(maquinas[sin_nada.pk].comentarios, self.NOTA)
        self.assertEqual(maquinas[no.pk].comentarios, 'Nada')
        self.assertIn('2 máquinas la tenían marcada', salida.getvalue())
        self.assertEqual((maquinas[no.pk].imei, maquinas[no.pk].imei_2, maquinas[no.pk].entrada_gestor,
                          maquinas[no.pk].proveedor), ('', '', '', None))
        # el cambio, en su historial, de la mano de «Migración»
        historial = eventos(maquinas[con_nota.pk])
        self.assertEqual((historial[0]['quien'], [str(c[0]) for c in historial[0]['cambios']]),
                         ('Migración', ['Comentarios']))
        self.assertEqual(len(eventos(maquinas[no.pk])), 1)                  # solo el alta

        # hacia atrás vuelve la casilla (marcada en las que tienen la nota), y otra vez, sin repetir la nota
        atras, _ = self.migra(self.ANTES)
        self.assertEqual(set(atras.get_model('maquinas', 'Maquina').objects.filter(credenciales_ok=True)
                             .values_list('pk', flat=True)), {con_nota.pk, sin_nada.pk})
        self.migra()
        self.assertEqual({m.pk: m.comentarios for m in Maquina.objects.all()},
                         {pk: m.comentarios for pk, m in maquinas.items()})
        self.assertEqual(len(eventos(Maquina.objects.get(pk=con_nota.pk))), 2)      # el alta y la nota
