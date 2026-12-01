"""
La memoria, el disco y la CPU de una máquina en una sola forma:
- en la base, MB enteros (memoria_mb y disco_mb) y la CPU decimal (cpu, antes vcpus), iguales en físicas y virtuales;
- en el formulario, «Memoria (GB)» y «Disco (GB)» con decimales, que se guardan × 1024 con redondeo al MB; en la ficha
  y en la lista, en GB;
- en la plantilla, «CPU», «Memoria (GB)» y «Disco (GB)», con las cabeceras de antes en su unidad («vCPU», «RAM (GB)»,
  «Memoria (MB)», «Disco (MB)»), aviso si no da un número exacto de MB o es improbable, y la exportación en GB con el
  separador decimal de Ajustes, que vuelve igual;
- la migración 0011, desde 0010, con máquinas como las dejaba la web (una física con RAM y memoria distintas,
  una virtual con solo RAM, un disco enorme).
Todo inventado.
"""
import csv
import io
from decimal import Decimal

from django.urls import reverse

from importacion.tests_cambios import Cambios
from nucleo.historial import eventos, modelo_eventos
from nucleo.models import Ajustes
from nucleo.pruebas import PruebaWeb

from . import recursos
from .formularios import MaquinaFormulario
from .models import Maquina
from .pruebas import DesdeLaMigracion


def pon_separador(separador):
    Ajustes.objects.filter(pk=Ajustes.actuales().pk).update(separador_decimal=separador)


class EnGB(PruebaWeb):
    def test_de_gb_a_mb_y_de_vuelta(self):
        self.assertEqual(recursos.a_mb(Decimal('12.5')), 12800)
        self.assertEqual(recursos.a_mb(Decimal('0.0009')), 1)          # redondeo al MB (0,92 MB)
        self.assertEqual(recursos.a_mb(Decimal('0.0004')), 0)
        self.assertEqual(recursos.a_mb(None), None)
        self.assertEqual(recursos.en_gb(16384), 16)
        self.assertEqual(recursos.en_gb(12800), Decimal('12.5'))
        self.assertEqual(recursos.en_gb(1000), Decimal('0.9765625'))   # exacto: vuelve igual
        self.assertEqual(recursos.a_mb(recursos.en_gb(1000)), 1000)
        self.assertEqual(recursos.en_gb(2_048_000_000), 2_000_000)
        self.assertEqual(recursos.texto_gb(1000), '0,98 GB')
        pon_separador('.')
        self.assertEqual(recursos.texto_gb(12800), '12.5 GB')

    def test_los_avisos(self):
        self.assertEqual(recursos.avisos('memoria_mb', Decimal(16), 16384), [])
        exacto, = recursos.avisos('memoria_mb', Decimal('1.0001'), 1024)
        self.assertIn('no son un número exacto de MB: se guarda 1024 MB', exacto)
        for campo, gb in (('memoria_mb', '0.25'), ('memoria_mb', 70000), ('disco_mb', '0.5'),
                          ('disco_mb', 200 * 1024 * 1024)):
            with self.subTest(campo=campo, gb=gb):
                avisos = recursos.avisos(campo, Decimal(gb), recursos.a_mb(Decimal(gb)))
                self.assertEqual(len(avisos), 1)
                self.assertIn('poco probable', avisos[0])
        self.assertEqual(recursos.avisos('disco_mb', Decimal(2_000_000), 2_048_000_000), [])     # 2 PB: vale


class ElFormulario(PruebaWeb):
    def datos(self, **cambios):
        datos = {'tipo': 'fisica', 'nombre': 'PC-MEMORIA', 'estado': 'activa'}
        datos.update(cambios)
        return datos

    def test_en_gb_comunes_a_fisicas_y_virtuales(self):
        for tipo in ('fisica', 'virtual'):
            with self.subTest(tipo=tipo):
                f = MaquinaFormulario(self.datos(tipo=tipo, nombre=f'M-{tipo}', cpu='2.5', memoria_gb='12.5',
                                                 disco_gb='0.9765625'))
                self.assertTrue(f.is_valid(), f.errors)
                m = f.save()
                self.assertEqual((m.cpu, m.memoria_mb, m.disco_mb), (Decimal('2.5'), 12800, 1000))
                # en el bloque «Recursos», que se ve en las dos
                recursos_, = [b for b in f.bloques() if b['titulo'] == 'Recursos']
                self.assertEqual([c.name for c in recursos_['campos']], ['cpu', 'memoria_gb', 'disco_gb',
                                                                        'almacenamiento', 'sistema_operativo'])
                self.assertEqual(recursos_['tipo'], '')
        # al editar, en GB; sin tocarlos, no cambian
        m = Maquina.objects.get(nombre='M-fisica')
        f = MaquinaFormulario(instance=m)
        self.assertEqual((f.initial['memoria_gb'], f.initial['disco_gb']), (Decimal('12.5'), Decimal('0.9765625')))
        self.assertFalse({'ram_gb', 'disco_mb', 'memoria_mb', 'vcpus'} & set(f.fields))

    def test_redondeo_al_mb_y_vacio(self):
        f = MaquinaFormulario(self.datos(memoria_gb='0.0009', disco_gb=''))
        self.assertTrue(f.is_valid(), f.errors)
        m = f.save()
        self.assertEqual((m.memoria_mb, m.disco_mb), (1, None))
        self.assertFalse(MaquinaFormulario(self.datos(nombre='PC-NEG', memoria_gb='-1')).is_valid())

    def test_por_la_web_la_ficha_y_la_lista(self):
        r = self.client.post(reverse('maquinas:maquina_nuevo'), self.datos(memoria_gb='12.5', disco_gb='512',
                                                                           cpu='4'))
        self.assertEqual(r.status_code, 302)
        m = Maquina.objects.get(nombre='PC-MEMORIA')
        self.assertEqual((m.memoria_mb, m.disco_mb), (12800, 524288))
        ficha = self.abre(m.get_absolute_url())
        filas = {c['etiqueta']: c['valor'] for c in ficha.context['campos']}
        self.assertEqual((filas['Memoria'], filas['Disco'], filas['CPU']), ('12,5 GB', '512 GB', '4'))
        # la CPU y la memoria, para todas (también en las listas de físicas y de virtuales)
        for tipo in ('', 'fisica', 'virtual'):
            with self.subTest(tipo=tipo):
                lista = self.abre(reverse('maquinas:maquina_lista') + (f'?tipo={tipo}' if tipo else ''))
                columnas = [c.name for c in lista.context['table'].columns]
                self.assertIn('cpu', columnas)
                self.assertIn('memoria_mb', columnas)
        self.assertContains(self.abre(reverse('maquinas:maquina_lista') + '?q=PC-MEMORIA'), '12,5 GB')

    def test_el_diagrama_de_virtualizacion(self):
        # el host, con su memoria en MB, y lo que tienen sus virtuales
        r = self.abre(reverse('maquinas:virtualizacion'))
        self.assertContains(r, '8 de 256 GB')


class LaPlantilla(Cambios):
    def test_en_gb_con_su_redondeo_y_sus_avisos(self):
        importacion, analisis = self.sube({'Máquinas': [
            ['Nombre *', 'Física o virtual', 'CPU', 'Memoria (GB)', 'Disco (GB)'],
            ['PC-GB', 'Física', '2,5', '12,5', '512'],
            ['PC-INEXACTO', 'Física', '', '1,0001', ''],
            ['PC-RARO', 'Física', '', '0,25', '500000000'],
            ['PC-MAL', 'Física', 'dos', 'mucha', ''],
        ]}, cambios=False)
        gb, inexacto, raro, mal = self.filas(analisis)
        self.assertEqual((gb.estado, gb.avisos), ('nueva', []))
        self.assertEqual(inexacto.estado, 'nueva')
        self.assertIn('Memoria (GB): 1,0001 GB no son un número exacto de MB: se guarda 1024 MB (1 GB).',
                      inexacto.avisos)
        self.assertEqual(raro.estado, 'nueva')                              # avisa, no es un error
        self.assertEqual(len([a for a in raro.avisos if 'poco probable' in a]), 2)
        self.assertEqual(mal.estado, 'error')
        self.assertEqual(len([e for e in mal.errores if e.startswith(('CPU:', 'Memoria (GB):'))]), 2)
        self.importa(importacion)
        self.assertEqual(Maquina.objects.filter(nombre='PC-GB').values_list('cpu', 'memoria_mb', 'disco_mb').get(),
                         (Decimal('2.5'), 12800, 524288))
        self.assertEqual(Maquina.objects.get(nombre='PC-INEXACTO').memoria_mb, 1024)

    def test_las_cabeceras_de_antes_con_su_unidad(self):
        importacion, analisis = self.sube({
            'Máquinas': [['Nombre *', 'Física o virtual', 'vCPU', 'Memoria (MB)', 'Disco (MB)'],
                         ['VM-MB', 'Virtual', '4', '8192', '1000']],
            # la hoja de una categoría de antes, con las dos unidades: cada fila, la que diga algo
            'Sobremesa': [['Nombre *', 'Física o virtual', 'RAM (GB)', 'Memoria (MB)', 'Disco (GB)', 'Disco (MB)'],
                          ['PC-RAM', 'Física', '16', '', '512', ''],
                          ['VM-EN-MB', 'Virtual', '', '4096', '', '20480'],
                          ['PC-IGUALES', 'Física', '8', '8192', '', ''],
                          ['PC-DISTINTAS', 'Física', '16', '8192', '', ''],
                          ['VM-DISTINTAS', 'Virtual', '16', '8192', '', '']],
        }, cambios=False)
        for hoja in analisis.hojas:
            self.assertEqual(hoja.hoja.sobran, [])
        vm, = self.filas(analisis, 'Máquinas')
        self.assertEqual(vm.estado, 'nueva')
        filas = {f.texto: f for f in self.filas(analisis, 'Sobremesa')}
        self.assertEqual({t: f.estado for t, f in filas.items()}, dict.fromkeys(filas, 'nueva'))
        self.assertEqual(filas['PC-IGUALES'].avisos, [])
        self.assertIn('Memoria (GB): «RAM (GB)» y «Memoria (MB)» dicen cosas distintas; se queda «RAM (GB)», la de una '
                      'máquina física.', filas['PC-DISTINTAS'].avisos)
        self.assertIn('Memoria (GB): «Memoria (MB)» y «RAM (GB)» dicen cosas distintas; se queda «Memoria (MB)», la de '
                      'una máquina virtual.', filas['VM-DISTINTAS'].avisos)
        self.importa(importacion)
        leidas = dict(Maquina.objects.filter(nombre__in=[*filas, 'VM-MB']).values_list('nombre', 'memoria_mb'))
        self.assertEqual(leidas, {'VM-MB': 8192, 'PC-RAM': 16384, 'VM-EN-MB': 4096, 'PC-IGUALES': 8192,
                                  'PC-DISTINTAS': 16384, 'VM-DISTINTAS': 8192})
        self.assertEqual(Maquina.objects.get(nombre='VM-MB').disco_mb, 1000)
        self.assertEqual(Maquina.objects.get(nombre='VM-MB').cpu, 4)
        self.assertEqual(Maquina.objects.get(nombre='VM-EN-MB').disco_mb, 20480)

    def test_un_cambio_en_gb(self):
        importacion, analisis = self.sube({'Máquinas': [['Nombre *', 'Memoria (GB)'], [self.d.esxi.nombre, '512'],
                                                        [self.d.vm.nombre, '8']]})
        esxi, vm = self.filas(analisis)
        self.assertEqual((esxi.estado, self.cambios(esxi)), ('cambia', ['Memoria (GB): 256 → 512']))
        self.assertEqual(vm.estado, 'existe')
        self.importa(importacion)
        self.d.esxi.refresh_from_db()
        self.assertEqual(self.d.esxi.memoria_mb, 512 * 1024)


class Exportar(Cambios):
    def setUp(self):
        super().setUp()
        Maquina.objects.filter(pk=self.d.vm.pk).update(cpu=Decimal('2.5'), memoria_mb=12800, disco_mb=102401)

    def csv_de(self):
        r = self.abre(reverse('maquinas:maquina_exportar') + f'?q={self.d.vm.nombre}&formato=csv')
        filas = list(csv.reader(io.StringIO(r.content.decode('utf-8-sig')), delimiter=';'))
        return r, dict(zip((c.rstrip(' *') for c in filas[0]), filas[1]))

    def test_en_gb_con_el_separador_de_ajustes(self):
        for separador in (',', '.'):
            with self.subTest(separador=separador):
                pon_separador(separador)
                r, fila = self.csv_de()
                self.assertEqual((fila['CPU'], fila['Memoria (GB)'], fila['Disco (GB)']),
                                 (f'2{separador}5', f'12{separador}5', f'100{separador}0009765625'))
                # y vuelve igual
                importacion, analisis = self.sube(csv_=r.content.decode('utf-8-sig'), plantilla='maquinas')
                fila_, = self.filas(analisis)
                self.assertEqual((fila_.estado, fila_.avisos), ('existe', []))

    def test_el_excel_con_numeros_y_vuelve_igual(self):
        r = self.abre(reverse('maquinas:maquina_exportar') + '?estado=todas&formato=xlsx')
        from openpyxl import load_workbook
        hoja = load_workbook(io.BytesIO(r.content), read_only=True)['Máquinas']
        filas = list(hoja.iter_rows(values_only=True))
        cabecera = [str(c).rstrip(' *') for c in filas[0]]
        vm = next(f for f in filas[1:] if f[cabecera.index('Nombre')] == self.d.vm.nombre)
        self.assertEqual((vm[cabecera.index('CPU')], vm[cabecera.index('Memoria (GB)')],
                          vm[cabecera.index('Disco (GB)')]), (2.5, 12.5, 100.0009765625))
        esxi = next(f for f in filas[1:] if f[cabecera.index('Nombre')] == self.d.esxi.nombre)
        self.assertEqual(esxi[cabecera.index('Memoria (GB)')], 256)
        importacion, analisis = self.sube({'Máquinas': [list(f) for f in filas]})
        self.assertEqual([(f.texto, f.estado) for f in self.filas(analisis) if f.estado != 'existe'], [])


class MemoriaDiscoYCpu(DesdeLaMigracion):
    """0011: desde 0010 (RAM y disco en GB en las físicas, memoria y disco en MB en las virtuales, vCPU), con lo
    que dejaba escribir la web."""
    ANTES = ('maquinas', '0010_claves_de_maquina')

    def test_hacia_delante_atras_y_otra_vez(self):
        antes, _ = self.migra(self.ANTES)
        Maq = antes.get_model('maquinas', 'Maquina')
        distintas = Maq.objects.create(nombre='pc-distintas', ram_gb=16, memoria_mb=8192, disco_gb=512,
                                       comentarios='Puesto de recepción')
        Maq.objects.create(nombre='pc-iguales', ram_gb=8, memoria_mb=8192, vcpus=Decimal('4'))
        Maq.objects.create(nombre='pc-solo-mb', memoria_mb=4096)
        solo_ram = Maq.objects.create(nombre='vm-solo-ram', tipo='virtual', ram_gb=4, vcpus=Decimal('2.5'))
        Maq.objects.create(nombre='vm-distintas', tipo='virtual', ram_gb=16, memoria_mb=8192,
                                          disco_gb=100, disco_mb=51200)
        Maq.objects.create(nombre='nas-enorme', disco_gb=2_000_000)
        Maq.objects.create(nombre='pc-vacia')
        # una foto más de su historial, con otros valores (la web la editó después)
        distintas.ram_gb = 32
        distintas.save()

        _, salida = self.migra()
        m = {x.nombre: x for x in Maquina.objects.all()}
        self.assertEqual({n: (x.memoria_mb, x.disco_mb, x.cpu) for n, x in m.items()}, {
            'pc-distintas': (32768, 524288, None), 'pc-iguales': (8192, None, Decimal('4')),
            'pc-solo-mb': (4096, None, None), 'vm-solo-ram': (4096, None, Decimal('2.5')),
            'vm-distintas': (8192, 51200, None), 'nas-enorme': (None, 2_048_000_000, None),
            'pc-vacia': (None, None, None)})
        self.assertEqual(m['pc-distintas'].comentarios,
                         'Puesto de recepción\n\nMemoria: tenía también Memoria (MB) 8192, que no coincidía con su RAM '
                         '(GB) 32; se queda RAM (GB) (migración).')
        self.assertEqual(m['vm-distintas'].comentarios,
                         'Memoria: tenía también RAM (GB) 16, que no coincidía con su Memoria (MB) 8192; se queda '
                         'Memoria (MB) (migración). Disco: tenía también Disco (GB) 100, que no coincidía con su Disco '
                         '(MB) 51200; se queda Disco (MB) (migración).')
        for nombre in ('pc-iguales', 'pc-solo-mb', 'vm-solo-ram', 'nas-enorme', 'pc-vacia'):
            self.assertEqual(m[nombre].comentarios, '')
        self.assertIn('Memoria y disco en MB: 3 máquinas cambian; 2 tenían los dos valores distintos',
                      salida.getvalue())
        # el historial, foto a foto con la misma regla: no enseña un cambio de memoria que nadie hizo
        fotos = list(modelo_eventos(Maquina).objects.filter(pgh_obj_id=distintas.pk).order_by('pgh_id')
                     .values_list('memoria_mb', 'disco_mb'))
        self.assertEqual(fotos[:2], [(16384, 524288), (32768, 524288)])
        historial = eventos(m['pc-distintas'])
        self.assertEqual((historial[0]['quien'], [str(c[0]) for c in historial[0]['cambios']]),
                         ('Migración', ['Comentarios']))
        self.assertEqual([str(c[0]) for c in historial[1]['cambios']], ['Memoria (MB)'])     # el de la web: 16 → 32
        self.assertEqual(len(eventos(m['vm-solo-ram'])), 1)                                     # solo el alta
        self.assertEqual(modelo_eventos(Maquina).objects.get(pgh_obj_id=solo_ram.pk).memoria_mb, 4096)

        # hacia atrás: las físicas, a RAM y disco en GB; las virtuales, con lo suyo; y otra vez, lo mismo
        antes, _ = self.migra(self.ANTES)
        atras = {x.nombre: x for x in antes.get_model('maquinas', 'Maquina').objects.all()}
        self.assertEqual((atras['pc-distintas'].ram_gb, atras['pc-distintas'].memoria_mb, atras['pc-distintas'].disco_gb),
                         (32, None, 512))
        self.assertEqual((atras['vm-solo-ram'].memoria_mb, atras['vm-solo-ram'].vcpus), (4096, Decimal('2.5')))
        self.assertEqual(atras['nas-enorme'].disco_gb, 2_000_000)
        _, salida = self.migra()
        self.assertNotIn('tenían los dos valores distintos', salida.getvalue())
        self.assertEqual({x.nombre: (x.memoria_mb, x.disco_mb, x.cpu, x.comentarios) for x in Maquina.objects.all()},
                         {n: (x.memoria_mb, x.disco_mb, x.cpu, x.comentarios) for n, x in m.items()})
