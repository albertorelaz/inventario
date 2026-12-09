"""
Los estados de una máquina:
- solo Activa, Apagada, Averiada y Retirada, en el formulario, en la plantilla y en sus colores;
- la fecha de baja: se pone sola (hoy) al retirar una que ya está, se vacía al volver (como en las personas) y lo
  que se da de alta ya retirado entra como viene; en el formulario, la ficha, la lista (con las retiradas) y la
  plantilla;
- las retiradas, fuera de la lista por defecto (con «Todas», o su estado, salen) y de los desplegables de lo nuevo
  (lo que ya la tiene la sigue viendo, con un aviso), y en la tarjeta «Relacionado», contadas y con la lista entera;
- Visto por última vez: el campo, o la última respuesta de sus IPs si es más reciente; en la lista (ordenable), en la
  ficha y en la exportación, que la importación no lee;
- las que pasa el escáner entre Activa y Apagada (Maquina.LOS_TOCA_EL_ESCANER);
- la migración 0008, desde 0007 con máquinas en los estados que ya no existen, como las dejaba la web.
Todo inventado.
"""
from datetime import date, timedelta
from pathlib import Path

from django.conf import settings
from django.test import TestCase
from django.utils import timezone

from aplicaciones.formularios import DespliegueFormulario, SoftwareInstaladoFormulario
from certificados.formularios import CertificadoFormulario
from conexiones.formularios import EnlaceFormulario, MacVistaFormulario, PuertoRedFormulario
from importacion.automaticas import valores_de_lista
from importacion.excel import listas
from importacion.tests_cambios import Cambios
from nucleo.ficha import relacionados, url_de
from nucleo.historial import eventos, modelo_eventos
from nucleo.pruebas import PruebaWeb
from red.models import DireccionIP

from .formularios import AccesoFormulario, MACFormulario, MaquinaFormulario
from .models import EstadoMaquina, Maquina
from .pruebas import DesdeLaMigracion

PLANTILLA = 'maquinas'
CUATRO = ['activa', 'apagada', 'averiada', 'retirada']


def retira(maquina):
    maquina.estado = 'retirada'
    maquina.save()
    return maquina


def en_la_lista(respuesta):
    return {m.nombre for m in respuesta.context['table'].data}


class CuatroEstados(Cambios):
    def test_en_el_formulario_la_plantilla_y_sus_colores(self):
        self.assertEqual(EstadoMaquina.values, CUATRO)
        self.assertEqual([v for v, _ in MaquinaFormulario().fields['estado'].choices if v], CUATRO)
        self.assertEqual(listas()['estado_maquina'], ['Activa', 'Apagada', 'Averiada', 'Retirada'])
        self.assertEqual(Maquina.COLORES_ESTADO, {'activa': 'green', 'apagada': 'secondary', 'averiada': 'red',
                                                  'retirada': 'dark'})
        self.assertEqual(retira(self.d.pc).color_estado(), 'dark')
        # la ayuda dice quién pone cada uno
        self.assertIn('Apagada la pone sola el escáner', Maquina._meta.get_field('estado').help_text)

    def test_al_importar(self):
        cabecera = 'Nombre *;Estado;Fecha de baja\r\n'
        importacion, analisis = self.sube(
            csv_=cabecera + 'PC-BAJA-01;Retirada;31/03/2026\r\nPC-BAJA-02;Retirada;\r\nPC-AVERIADO;Averiada;\r\n'
                            'PC-GUARDADO;En almacén;\r\n', plantilla=PLANTILLA, cambios=False)
        self.assertEqual([f.estado for f in self.filas(analisis)], ['nueva', 'nueva', 'nueva', 'error'])
        self.importa(importacion)
        self.assertEqual({m.nombre: (m.estado, m.fecha_baja) for m in Maquina.objects.filter(nombre__startswith='PC-')},
                         {'PC-BAJA-01': ('retirada', date(2026, 3, 31)), 'PC-BAJA-02': ('retirada', None),
                          'PC-AVERIADO': ('averiada', None)})
        # en «Altas y cambios», la que ya está pasa a Retirada: su fecha de baja, hoy
        importacion, analisis = self.sube(csv_=cabecera + f'{self.d.pc.nombre};Retirada;\r\n', plantilla=PLANTILLA)
        fila, = self.filas(analisis)
        self.assertEqual(self.cambios(fila), ['Estado: Activa → Retirada'])
        self.importa(importacion)
        self.d.pc.refresh_from_db()
        self.assertEqual((self.d.pc.estado, self.d.pc.fecha_baja), ('retirada', timezone.localdate()))


class FechaDeBaja(PruebaWeb):
    def test_al_retirar_y_al_volver(self):
        pc = retira(self.d.pc)
        self.assertEqual(Maquina.objects.get(pk=pc.pk).fecha_baja, timezone.localdate())
        # la que ya tenía se respeta, y al volver se vacía: el historial guarda la de antes
        Maquina.objects.filter(pk=pc.pk).update(fecha_baja=date(2026, 1, 15))
        pc.refresh_from_db()
        pc.estado = 'averiada'
        pc.save()
        self.assertIsNone(Maquina.objects.get(pk=pc.pk).fecha_baja)
        ultimo = eventos(pc)[0]
        self.assertIn(('Fecha de baja', '15/01/2026', '—'), [tuple(map(str, c)) for c in ultimo['cambios']])
        pc.fecha_baja = date(2026, 2, 1)
        pc.estado = 'retirada'
        pc.save()
        self.assertEqual(Maquina.objects.get(pk=pc.pk).fecha_baja, date(2026, 2, 1))
        # sin cambiar de estado no se toca; y con update_fields, también se guarda
        pc.comentarios = 'En el almacén de la planta baja'
        pc.save()
        self.assertEqual(Maquina.objects.get(pk=pc.pk).fecha_baja, date(2026, 2, 1))
        pc.estado = 'activa'
        pc.save(update_fields=['estado'])
        self.assertEqual(Maquina.objects.filter(pk=pc.pk).values_list('estado', 'fecha_baja').get(), ('activa', None))
        pc.estado = 'retirada'                  # el estado no se guarda: la fecha, tampoco
        pc.save(update_fields=['comentarios'])
        self.assertEqual(Maquina.objects.filter(pk=pc.pk).values_list('estado', 'fecha_baja').get(), ('activa', None))

    def test_lo_que_se_da_de_alta_ya_retirado_entra_como_viene(self):
        self.assertIsNone(Maquina.objects.create(nombre='pc-viejo', estado='retirada').fecha_baja)
        r = self.client.post(url_de(Maquina, 'nuevo'), {'tipo': 'fisica', 'nombre': 'pc-retirado', 'estado': 'retirada',
                                                        'fecha_baja': '2026-05-04'})
        self.assertEqual(r.status_code, 302)
        self.assertEqual(Maquina.objects.get(nombre='pc-retirado').fecha_baja, date(2026, 5, 4))

    def test_en_el_formulario_la_ficha_y_la_lista(self):
        self.assertIn('fecha_baja', MaquinaFormulario().fields)
        r = self.client.post(url_de(Maquina, 'nuevo'), {'tipo': 'fisica', 'nombre': 'pc-baja', 'estado': 'activa'})
        self.assertEqual(r.status_code, 302)
        pc = Maquina.objects.get(nombre='pc-baja')
        r = self.client.post(url_de(Maquina, 'editar', pc.pk), {'tipo': 'fisica', 'nombre': 'pc-baja',
                                                                 'estado': 'retirada'})
        self.assertEqual(r.status_code, 302)
        self.assertEqual(Maquina.objects.get(pk=pc.pk).fecha_baja, timezone.localdate())
        fila = next(c for c in self.abre(pc.get_absolute_url()).context['campos'] if c['campo'] == 'fecha_baja')
        self.assertEqual((fila['etiqueta'], fila['valor']), ('Fecha de baja', f'{timezone.localdate():%d/%m/%Y}'))
        # en la lista, cuando salen las retiradas
        lista = url_de(Maquina, 'lista')
        self.assertNotIn('fecha_baja', self.abre(lista).context['table'].columns.names())
        for estado in ('retirada', 'todas'):
            self.assertIn('fecha_baja', self.abre(f'{lista}?estado={estado}').context['table'].columns.names())


class Retiradas(PruebaWeb):
    def test_fuera_de_la_lista_salvo_con_su_filtro(self):
        retira(self.d.pc)
        Maquina.objects.create(nombre='pc-roto', estado='averiada', categoria=self.d.categorias['Sobremesa'])
        lista = url_de(Maquina, 'lista')
        todas = set(Maquina.objects.values_list('nombre', flat=True))
        self.assertEqual(en_la_lista(self.abre(lista)), todas - {'OFICINAPC042'})
        self.assertEqual(en_la_lista(self.abre(f'{lista}?estado=todas')), todas)
        self.assertEqual(en_la_lista(self.abre(f'{lista}?estado=retirada')), {'OFICINAPC042'})
        self.assertEqual(en_la_lista(self.abre(f'{lista}?estado=averiada')), {'pc-roto'})
        # también en la de su categoría (el menú) y al exportar lo que se ve
        self.assertEqual(en_la_lista(self.abre(f'{lista}?categoria_nombre=Sobremesa')), {'pc-roto'})
        exportar = url_de(Maquina, 'exportar') + '?categoria_nombre=Sobremesa&formato=csv'
        self.assertNotIn('OFICINAPC042', self.abre(exportar).content.decode('utf-8-sig'))
        self.assertIn('OFICINAPC042', self.abre(exportar + '&estado=todas').content.decode('utf-8-sig'))
        # el filtro dice qué es sin ninguno marcado
        r = self.abre(lista)
        self.assertEqual(list(r.context['filter'].form.fields['estado'].choices),
                         [*EstadoMaquina.choices, ('todas', 'Todas')])
        self.assertContains(r, '<span class="inv-varios-texto" id="id_estado-marcadas">Sin las retiradas</span>')

    def test_relacionado_las_cuenta_todas(self):
        retira(self.d.pc)
        tarjeta = next(t for t in relacionados(self.d.sede, self.admin) if t['texto'] == 'Máquinas')
        self.assertEqual(tarjeta['n'], Maquina.objects.filter(sede=self.d.sede).count())
        self.assertTrue(tarjeta['url'].endswith(f'?sede={self.d.sede.pk}&estado=todas'))
        self.assertIn('OFICINAPC042', en_la_lista(self.abre(tarjeta['url'])))

    def test_fuera_de_los_desplegables_de_lo_nuevo(self):
        d = self.d
        retira(d.pc)
        retira(d.esxi)
        Maquina.objects.create(nombre='hv-otro', tipo='fisica', categoria=d.categorias['Hipervisor'])
        nuevos = {'Alojada en': (MaquinaFormulario(), 'host'), 'MAC': (MACFormulario(), 'maquina'),
                  'Acceso': (AccesoFormulario(), 'maquina'), 'Despliegue': (DespliegueFormulario(), 'maquina'),
                  'Software instalado': (SoftwareInstaladoFormulario(), 'maquina'),
                  'Certificado': (CertificadoFormulario(), 'maquinas'), 'Puerto': (PuertoRedFormulario(), 'maquina'),
                  'MAC vista': (MacVistaFormulario(), 'switch'), 'Enlace': (EnlaceFormulario(), 'equipo_a')}
        for que, (formulario, campo) in nuevos.items():
            with self.subTest(que):
                opciones = set(formulario.fields[campo].queryset)
                self.assertFalse({d.pc, d.esxi} & opciones)
                self.assertTrue(opciones)
        r = self.abre(url_de(DireccionIP, 'nuevo'))
        self.assertNotIn(d.pc, r.context['form'].fields['maquina'].queryset)
        self.assertIn(d.vm, r.context['form'].fields['maquina'].queryset)
        # ni en las listas de las plantillas
        self.assertNotIn('OFICINAPC042', valores_de_lista('objetos:maquinas.Maquina'))
        self.assertIn('srv-web', valores_de_lista('objetos:maquinas.Maquina'))
        # lo que ya la tiene la sigue viendo, con un aviso
        for formulario, campo, retirada in ((MaquinaFormulario(instance=d.vm), 'host', d.esxi),
                                            (MACFormulario(instance=d.mac_pc), 'maquina', d.pc)):
            with self.subTest(campo):
                self.assertIn(retirada, formulario.fields[campo].queryset)
                self.assertIn(f'«{retirada}» {Maquina.RETIRADO_COMO}', formulario.fields[campo].help_text)
        # el host de lo nuevo, solo entre las físicas
        self.assertFalse(MaquinaFormulario().fields['host'].queryset.filter(tipo='virtual').exists())

    def test_las_que_toca_el_escaner(self):
        d = self.d
        Maquina.objects.filter(pk=d.esxi.pk).update(estado='apagada')
        Maquina.objects.filter(pk=d.vm.pk).update(estado='averiada')
        retira(d.pc)
        excluida = Maquina.objects.create(nombre='equipo-delicado', excluir_descubrimiento=True)
        activa = Maquina.objects.create(nombre='equipo-normal')
        toca = set(Maquina.objects.filter(Maquina.LOS_TOCA_EL_ESCANER))
        self.assertIn(d.esxi, toca)
        self.assertIn(activa, toca)
        self.assertFalse({d.vm, d.pc, excluida} & toca)


class VistoPorUltimaVez(PruebaWeb):
    def visto(self, maquina):
        return Maquina.objects.con_visto().get(pk=maquina.pk).visto

    def test_el_campo_o_la_ultima_respuesta_de_sus_ips(self):
        d = self.d
        hace_una_hora = d.ip_pc.ultima_respuesta
        self.assertEqual(self.visto(d.pc), hace_una_hora)               # aún sin el campo: el de su IP
        reciente = timezone.now() - timedelta(minutes=10)
        Maquina.objects.filter(pk=d.pc.pk).update(visto_por_ultima_vez=reciente)
        self.assertEqual(self.visto(d.pc), reciente)
        Maquina.objects.filter(pk=d.pc.pk).update(visto_por_ultima_vez=timezone.now() - timedelta(days=2))
        self.assertEqual(self.visto(d.pc), hace_una_hora)
        # la más reciente de sus IPs, sin repetir la máquina
        otra = timezone.now() - timedelta(minutes=5)
        DireccionIP.objects.create(direccion='10.20.0.172/23', maquina=d.pc, ultima_respuesta=otra)
        self.assertEqual(self.visto(d.pc), otra)
        self.assertEqual(Maquina.objects.con_visto().filter(pk=d.pc.pk).count(), 1)
        self.assertIsNone(self.visto(d.esxi))                           # ni el campo ni IPs que respondan

    def test_no_cuenta_como_un_cambio(self):
        d = self.d
        antes = modelo_eventos(Maquina).objects.filter(pgh_obj_id=d.pc.pk).count()
        d.pc.visto_por_ultima_vez = timezone.now()
        d.pc.save()
        self.assertEqual(modelo_eventos(Maquina).objects.filter(pgh_obj_id=d.pc.pk).count(), antes)
        self.assertFalse(any(f.name == 'visto_por_ultima_vez' for f in modelo_eventos(Maquina)._meta.fields))
        self.assertNotIn('visto_por_ultima_vez', MaquinaFormulario().fields)

    def test_en_la_lista_ordenable(self):
        d = self.d
        Maquina.objects.filter(pk=d.esxi.pk).update(visto_por_ultima_vez=timezone.now() - timedelta(days=3))
        lista = url_de(Maquina, 'lista')
        tabla = self.abre(lista).context['table']
        self.assertEqual(tabla.columns['visto'].header, 'Visto por última vez')
        nombres = [m.nombre for m in self.abre(f'{lista}?sort=-visto').context['table'].data]
        self.assertEqual(nombres[:2], ['OFICINAPC042', 'esxi01'])           # la más reciente, primero
        self.assertEqual(set(nombres[2:]), {'srv-web'})                    # nunca vista: al final
        nombres = [m.nombre for m in self.abre(f'{lista}?sort=visto').context['table'].data]
        self.assertEqual(nombres, ['srv-web', 'esxi01', 'OFICINAPC042'])
        # «hoy» o, si se vio antes de la medianoche de aquí, «ayer»
        dia = 'hoy' if timezone.localdate(d.ip_pc.ultima_respuesta) == timezone.localdate() else 'ayer'
        self.assertContains(self.abre(f'{lista}?sort=-visto'), f'{dia} ')

    def test_en_la_ficha(self):
        r = self.abre(self.d.pc.get_absolute_url())
        fila = next(c for c in r.context['campos'] if c['campo'] == 'visto_por_ultima_vez')
        self.assertFalse(fila['vacio'])
        local = timezone.localtime(self.d.ip_pc.ultima_respuesta)
        self.assertIn(f'{local:%d/%m/%Y %H:%M}', str(fila['valor']))
        self.assertIn('hoy' if local.date() == timezone.localdate() else 'ayer', str(fila['valor']))
        fila = next(c for c in self.abre(self.d.esxi.get_absolute_url()).context['campos']
                    if c['campo'] == 'visto_por_ultima_vez')
        self.assertTrue(fila['vacio'])


class VistoAlExportar(Cambios):
    def test_se_exporta_en_la_hora_de_aqui_y_no_se_lee(self):
        d = self.d
        r = self.abre(url_de(Maquina, 'exportar') + '?categoria_nombre=Sobremesa&formato=csv')
        cabecera, *filas = r.content.decode('utf-8-sig').splitlines()
        self.assertIn('Visto por última vez', cabecera.split(';'))
        self.assertIn('Fecha de baja', cabecera.split(';'))
        pc, = (f for f in filas if ';OFICINAPC042;' in f'{f};')
        visto = cabecera.split(';').index('Visto por última vez')
        self.assertEqual(pc.split(';')[visto], f'{timezone.localtime(d.ip_pc.ultima_respuesta):%d/%m/%Y %H:%M}')
        # vuelve a importarse tal cual: la columna no se lee
        importacion, analisis = self.sube(csv_=r.content.decode('utf-8-sig'), plantilla=PLANTILLA)
        self.assertEqual({f.estado for f in self.filas(analisis)}, {'existe'})


class LaGuia(TestCase):
    def test_los_estados_en_la_guia(self):
        guia = (Path(settings.BASE_DIR) / 'docs' / 'guia' / 'maquinas.md').read_text(encoding='utf-8')
        for estado in EstadoMaquina.labels:
            self.assertIn(f'**{estado}**', guia)
        self.assertIn('(maquinas.md)', (Path(settings.BASE_DIR) / 'docs' / 'guia' / 'README.md').read_text(
            encoding='utf-8'))


class EstadosQueYaNoExisten(DesdeLaMigracion):
    """0008: desde 0007 (los ocho estados de entonces, sin fecha de baja ni visto), con lo que dejaba escribir la
    web."""
    ANTES = ('maquinas', '0007_categorias')

    def test_hacia_delante_atras_y_otra_vez(self):
        antes, _ = self.migra(self.ANTES)
        Maq = antes.get_model('maquinas', 'Maquina')
        guardado = Maq.objects.create(nombre='pc-guardado', estado='almacen', comentarios='Sin disco')
        nuevo = Maq.objects.create(nombre='srv-nuevo', estado='planificada')
        saliendo = Maq.objects.create(nombre='pc-saliendo', estado='retirandose')
        preparando = Maq.objects.create(nombre='pc-preparando', estado='preparacion')
        pausada = Maq.objects.create(nombre='vm-pausada', tipo='virtual', estado='pausada')
        quedan = {Maq.objects.create(nombre=f'equipo-{e}', estado=e).pk: e for e in ('activa', 'apagada', 'averiada')}

        _, salida = self.migra()
        maquinas = {m.pk: m for m in Maquina.objects.all()}
        for m, era in ((guardado, 'En almacén'), (nuevo, 'Planificada'), (saliendo, 'Retirándose'),
                       (preparando, 'En preparación'), (pausada, 'Pausada')):
            with self.subTest(m.nombre):
                self.assertEqual(maquinas[m.pk].estado, 'activa')
                self.assertTrue(maquinas[m.pk].comentarios.endswith(
                    f'Su estado era «{era}», que ya no existe: pasa a Activa (migración).'))
                self.assertIsNone(maquinas[m.pk].fecha_baja)
        self.assertEqual(maquinas[guardado.pk].comentarios, 'Sin disco\n\nSu estado era «En almacén», que ya no '
                                                            'existe: pasa a Activa (migración).')
        self.assertEqual({pk: maquinas[pk].estado for pk in quedan}, quedan)
        self.assertEqual({pk: maquinas[pk].comentarios for pk in quedan}, {pk: '' for pk in quedan})
        self.assertIn('Máquinas que pasan a Activa (5), por el estado que tenían: En almacén 1, En preparación 1, '
                      'Pausada 1, Planificada 1, Retirándose 1', salida.getvalue())
        # el cambio, en su historial, de la mano de «Migración»; la fecha de baja, en las fotos
        historial = eventos(maquinas[guardado.pk])
        self.assertEqual((historial[0]['quien'], historial[0]['accion']), ('Migración', 'Cambio'))
        self.assertIn('Activa', [str(c[2]) for c in historial[0]['cambios'] if str(c[0]) == 'Estado'])
        self.assertEqual(len(historial), 2)                                     # el alta y el cambio
        # hacia atrás no deshace nada, y otra vez, nada más cambia
        fotos = {m.pk: (m.estado, m.comentarios) for m in maquinas.values()}
        self.migra(self.ANTES)
        _, salida = self.migra()
        self.assertNotIn('pasan a Activa', salida.getvalue())
        self.assertEqual({m.pk: (m.estado, m.comentarios) for m in Maquina.objects.all()}, fotos)

    def test_los_campos_nuevos(self):
        antes, _ = self.migra(self.ANTES)
        pc = antes.get_model('maquinas', 'Maquina').objects.create(nombre='pc-de-antes', estado='apagada')
        self.migra()
        self.assertEqual(Maquina.objects.filter(pk=pc.pk).values_list('estado', 'fecha_baja', 'visto_por_ultima_vez')
                         .get(), ('apagada', None, None))
        # las fotos de su historial llevan la fecha de baja (vacía), y no el visto
        self.assertIsNone(modelo_eventos(Maquina).objects.filter(pgh_obj_id=pc.pk).get().fecha_baja)
