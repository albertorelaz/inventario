"""
El nº de serie de una máquina:
- no se repite entre los equipos físicos, sin mirar mayúsculas (tampoco frente a uno retirado: es el mismo equipo), en
  la web, en la base y al importar (también dos veces en el mismo fichero); en las virtuales se puede repetir;
- se guarda sin espacios a los lados, y vacío si es de relleno («N/A», «-», «To be filled by O.E.M.»...);
- la migración 0018, desde 0017 con lo que dejaba escribir la web: hacia delante, atrás y otra vez.
La lectura SNMP que lee el de otro equipo físico, en escaner/snmp/tests_aplica.py. Todo inventado.
"""
from datetime import timedelta

from django.db import IntegrityError, transaction
from django.test import TestCase
from django.utils import timezone

from importacion.tests_cambios import Cambios
from nucleo.ficha import url_de
from nucleo.pruebas import PruebaWeb

from .catalogo import serie_util
from .formularios import MaquinaFormulario
from .models import Maquina
from .pruebas import DesdeLaMigracion

PLANTILLA = 'maquinas'


def formulario(instance=None, **datos):
    return MaquinaFormulario(data={'tipo': 'fisica', 'estado': 'activa', **datos}, instance=instance)


class ElNumeroDeSerie(PruebaWeb):
    def test_no_lo_tiene_otro_equipo_fisico(self):
        pc = self.d.esxi
        f = formulario(nombre='pc-nuevo', num_serie=f' {pc.num_serie.lower()} ')
        self.assertFalse(f.is_valid())
        self.assertEqual(f.errors['num_serie'], [f'Ese nº de serie es de la máquina «{pc}»: si es el mismo equipo, '
                                                 'cambia esa en vez de dar de alta otra.'])
        # por la web, igual; y en la base, tampoco
        r = self.client.post(url_de(Maquina, 'nuevo'), {'tipo': 'fisica', 'nombre': 'pc-nuevo', 'estado': 'activa',
                                                        'num_serie': pc.num_serie.upper()})
        self.assertEqual(r.status_code, 200)
        self.assertIn('Ese nº de serie es de la máquina', str(r.context['form'].errors['num_serie']))
        self.assertFalse(Maquina.objects.filter(nombre='pc-nuevo').exists())
        with self.assertRaises(IntegrityError), transaction.atomic():
            Maquina.objects.create(nombre='pc-nuevo', num_serie=pc.num_serie.lower())
        # la misma máquina, sí; y vacío, todas
        f = formulario(instance=pc, nombre=pc.nombre, num_serie=pc.num_serie)
        self.assertTrue(f.is_valid(), f.errors)
        for nombre in ('pc-a', 'pc-b'):
            self.assertTrue(formulario(nombre=nombre, num_serie='').is_valid())
            Maquina.objects.create(nombre=nombre)

    def test_tampoco_el_de_una_retirada(self):
        Maquina.objects.create(nombre='pc-viejo', estado='retirada', num_serie='SN-RET-0001')
        f = formulario(nombre='pc-reusado', num_serie='sn-ret-0001')
        self.assertFalse(f.is_valid())
        self.assertEqual(f.errors['num_serie'], ['Ese nº de serie es de la máquina «pc-viejo» (retirada): si es el '
                                                 'mismo equipo, cambia esa en vez de dar de alta otra.'])
        with self.assertRaises(IntegrityError), transaction.atomic():
            Maquina.objects.create(nombre='pc-reusado', num_serie='SN-RET-0001', estado='retirada')

    def test_en_las_virtuales_se_puede_repetir(self):
        """Dos virtuales con el mismo (el de su anfitrión), y una virtual con el de un equipo físico: en el formulario
        y en la base. Y un equipo físico con el de una virtual."""
        pc = self.d.esxi
        for nombre in ('vm-1', 'vm-2'):
            f = formulario(tipo='virtual', nombre=nombre, num_serie='VM-HOST-0001')
            self.assertTrue(f.is_valid(), f.errors)
            f.save()
        Maquina.objects.create(nombre='vm-3', tipo='virtual', num_serie='vm-host-0001')
        f = formulario(tipo='virtual', nombre='vm-4', num_serie=pc.num_serie)
        self.assertTrue(f.is_valid(), f.errors)
        f.save()
        f = formulario(nombre='srv-fisico', num_serie='VM-HOST-0001')
        self.assertTrue(f.is_valid(), f.errors)
        f.save()
        self.assertEqual(Maquina.objects.filter(num_serie__iexact='vm-host-0001').count(), 4)
        # la que pasa de virtual a física, si es el de otra física, no
        vm = Maquina.objects.get(nombre='vm-4')
        f = formulario(instance=vm, nombre='vm-4', num_serie=vm.num_serie)
        self.assertFalse(f.is_valid())
        self.assertIn(f'«{pc}»', f.errors['num_serie'][0])

    def test_sin_espacios_y_los_de_relleno_vacios(self):
        f = formulario(nombre='pc-espacios', num_serie='  SN-12345 ')
        self.assertTrue(f.is_valid(), f.errors)
        self.assertEqual(f.save().num_serie, 'SN-12345')
        # los de relleno, vacíos: se pueden poner en todas
        for n, relleno in enumerate(('N/A', '-', 'S/N', ' To be filled by O.E.M. ', 'Sin número', 'SIN SERIE',
                                     'No tiene', '0000000', 'Desconocido', 'abc')):
            with self.subTest(relleno=relleno):
                f = formulario(nombre=f'pc-relleno-{n}', num_serie=relleno)
                self.assertTrue(f.is_valid(), f.errors)
                self.assertEqual(f.save().num_serie, '')
        # y la ayuda lo dice
        ayuda = Maquina._meta.get_field('num_serie').help_text
        self.assertIn('No se repite entre los equipos físicos', ayuda)
        self.assertIn('se guarda vacío', ayuda)

    def test_serie_util(self):
        self.assertEqual(serie_util(' SN-12345 '), 'SN-12345')
        for relleno in ('', None, 'N/A', 'Sin número de serie', 'Ninguno', 'Default string', 'XXXXXXXX'):
            self.assertEqual(serie_util(relleno), '')
        # descubrimiento sigue encontrándolo donde estaba
        from descubrimiento import catalogo
        self.assertIs(catalogo.serie_util, serie_util)


class AlImportar(Cambios):
    """La plantilla de las máquinas: el nº de serie de otro equipo físico es un error de la fila, y el mismo en dos
    filas del fichero, también (salvo en las virtuales y los de relleno)."""
    CABECERA = 'Nombre *;Física o virtual;Nº de serie\r\n'

    def sube_csv(self, filas):
        _, analisis = self.sube(csv_=self.CABECERA + ''.join(f'{f}\r\n' for f in filas), plantilla=PLANTILLA)
        return self.filas(analisis)

    def test_el_de_otra(self):
        fila, = self.sube_csv([f'PC-NUEVO;;{self.d.esxi.num_serie.lower()}'])
        self.assertEqual(fila.estado, 'error')
        self.assertIn(f'Nº de serie: Ese nº de serie es de la máquina «{self.d.esxi}»: si es el mismo equipo, cambia '
                      'esa en vez de dar de alta otra.', fila.errores)
        self.assertFalse(Maquina.objects.filter(nombre='PC-NUEVO').exists())

    def test_repetido_en_el_fichero(self):
        primera, segunda = self.sube_csv(['PC-A;;SN-NUEVO-1', 'PC-B;;sn-nuevo-1 '])
        self.assertEqual(primera.estado, 'nueva')
        self.assertEqual(segunda.estado, 'error')
        self.assertTrue(any(e.startswith('Repetida en el fichero: el nº de serie «sn-nuevo-1» ya está en la ')
                            for e in segunda.errores), segunda.errores)
        # en las virtuales y los de relleno, no
        filas = self.sube_csv(['VM-A;Máquina virtual;SN-HOST-1', 'VM-B;Máquina virtual;SN-HOST-1', 'PC-C;;N/A',
                               'PC-D;;N/A'])
        self.assertEqual([f.estado for f in filas], ['nueva'] * 4, [f.errores for f in filas])


class SeriesSinRepetir(DesdeLaMigracion):
    """0018 (y la restricción de 0019): desde 0017, con lo que dejaba escribir la web: números de serie con otras
    mayúsculas o espacios, de relleno, repetidos entre físicas (una retirada y otra no, dos sin retirar, dos
    retiradas) y entre virtuales."""
    ANTES = ('maquinas', '0017_comunicaciones_y_seguridad')

    def test_hacia_delante_atras_y_otra_vez(self):
        antes, _ = self.migra(self.ANTES)
        Maq = antes.get_model('maquinas', 'Maquina')
        hace = timezone.now() - timedelta(days=100)

        def crea(nombre, dias, **campos):
            """Una máquina dada de alta hace 100 días menos `dias` (las de menos días, antes)."""
            m = Maq.objects.create(nombre=nombre, **campos)
            Maq.objects.filter(pk=m.pk).update(creado=hace + timedelta(days=dias))
            return m
        primera = crea('pc-1', 1, num_serie='SN-0001', comentarios='El de la entrada')
        segunda = crea('pc-2', 2, num_serie=' sn-0001 ', comentarios='El del almacén')
        retirada = crea('pc-viejo', 0, num_serie='SN-0002', estado='retirada')
        activa = crea('pc-nuevo', 3, num_serie='sn-0002')
        retirada_2 = crea('pc-roto', 4, num_serie='SN-0002', estado='retirada')
        relleno = crea('pc-3', 5, num_serie='N/A')
        relleno_2 = crea('pc-4', 6, num_serie='To be filled by O.E.M.')
        vm_1 = crea('vm-1', 7, num_serie='SN-0001', tipo='virtual')
        vm_2 = crea('vm-2', 8, num_serie='sn-0001', tipo='virtual')
        sola = crea('pc-5', 9, num_serie=' SN-0003')

        _, salida = self.migra()
        maquinas = {m.pk: m for m in Maquina.objects.all()}

        def es(m):
            return maquinas[m.pk].num_serie, maquinas[m.pk].comentarios
        self.assertEqual(es(primera), ('SN-0001', 'El de la entrada'))
        self.assertEqual(es(segunda), ('', 'El del almacén\n\nTenía nº de serie «sn-0001», el de «pc-1» (migración).'))
        # se lo queda la que no está retirada, aunque sea más nueva
        self.assertEqual(es(activa), ('sn-0002', ''))
        self.assertEqual(es(retirada), ('', 'Tenía nº de serie «SN-0002», el de «pc-nuevo» (migración).'))
        self.assertEqual(es(retirada_2), ('', 'Tenía nº de serie «SN-0002», el de «pc-nuevo» (migración).'))
        # los de relleno, vacíos y sin nota; las virtuales, como estaban; y sin espacios
        self.assertEqual((es(relleno), es(relleno_2)), (('', ''), ('', '')))
        self.assertEqual((es(vm_1), es(vm_2)), (('SN-0001', ''), ('sn-0001', '')))
        self.assertEqual(es(sola), ('SN-0003', ''))
        texto = salida.getvalue()
        self.assertIn('vaciados por ser de relleno: 4', texto)     # dos de relleno y dos con espacios
        self.assertIn('Equipos físicos sin su nº de serie, que era el de otro (3)', texto)
        # en el historial, de la mano de «Migración»
        from nucleo.historial import modelo_eventos
        evento = modelo_eventos(Maquina).objects.filter(pgh_obj_id=segunda.pk).order_by('pgh_id').last()
        self.assertEqual(evento.pgh_context.metadata['usuario'], 'Migración')
        # y ya no se puede repetir
        with self.assertRaises(IntegrityError), transaction.atomic():
            Maquina.objects.create(nombre='pc-6', num_serie='SN-0003')

        # hacia atrás no deshace nada; y otra vez hacia delante, igual
        self.migra(self.ANTES)
        self.migra()
        self.assertEqual(Maquina.objects.get(pk=segunda.pk).num_serie, '')
        self.assertEqual(Maquina.objects.filter(num_serie__iexact='sn-0001').count(), 3)


class EnLaBase(TestCase):
    def test_el_indice_unico(self):
        """La restricción es un índice único de verdad en PostgreSQL, parcial: sin los vacíos ni las virtuales."""
        from django.db import connection
        with connection.cursor() as c:
            c.execute("select indexdef from pg_indexes where indexname = 'maquina_serie_unico'")
            definicion, = c.fetchone()
        self.assertIn('CREATE UNIQUE INDEX', definicion)
        self.assertIn('lower((num_serie)::text)', definicion)
        self.assertIn("(num_serie)::text = ''::text", definicion)
        self.assertIn("(tipo)::text = 'virtual'::text", definicion)
