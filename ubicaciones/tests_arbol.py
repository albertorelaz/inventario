"""
Pruebas del árbol de ubicaciones: el nombre único entre hermanas sin distinguir mayúsculas (un «Armario 1» en cada
planta), sin « / » (separa los niveles de la ruta), como mucho 10 niveles (también al mover una con lo que tiene
dentro) y su responsable.
"""

from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction

from nucleo.ficha import url_de
from personas.models import Contacto

from .models import MAX_NIVELES, Ubicacion, UbicacionEvent
from .tests_catalogo import ConCSV


def cadena(sede, niveles, nombre='Nivel', padre=None):
    """Una dentro de otra, `niveles` veces: la lista de arriba abajo."""
    salida = []
    for n in range(1, niveles + 1):
        padre = Ubicacion.objects.create(sede=sede, padre=padre, nombre=f'{nombre} {n}')
        salida.append(padre)
    return salida


class Hermanas(ConCSV):
    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        d = cls.d
        cls.edificio = Ubicacion.objects.create(sede=d.sede, nombre='Edificio B')
        cls.plantas = [Ubicacion.objects.create(sede=d.sede, padre=cls.edificio, nombre=f'Planta {n}') for n in (1, 2)]

    def test_un_armario_1_en_cada_planta_desde_la_web(self):
        for planta in self.plantas:
            r = self.client.post(url_de(Ubicacion, 'nuevo'), {'sede': self.d.sede.pk, 'padre': planta.pk,
                                                             'nombre': 'Armario 1', 'estado': 'activa'})
            self.assertEqual(r.status_code, 302)
        self.assertEqual(Ubicacion.objects.filter(nombre='Armario 1').count(), 2)
        # en la misma planta no, aunque cambien las mayúsculas; el mensaje dice dónde, con su ruta
        r = self.client.post(url_de(Ubicacion, 'nuevo'), {'sede': self.d.sede.pk, 'padre': self.plantas[0].pk,
                                                         'nombre': 'ARMARIO 1', 'estado': 'activa'})
        self.assertContains(r, 'Ya hay una ubicación con ese nombre dentro de «Edificio B / Planta 1».')
        self.assertEqual(Ubicacion.objects.filter(nombre__iexact='Armario 1').count(), 2)

    def test_directamente_en_la_sede_sin_distinguir_mayusculas(self):
        with self.assertRaisesMessage(ValidationError, 'Ya hay una ubicación con ese nombre dentro de «Sede central».'):
            Ubicacion(sede=self.d.sede, nombre='cpd').full_clean()
        with self.assertRaises(IntegrityError), transaction.atomic():
            Ubicacion.objects.create(sede=self.d.sede, nombre='cpd')
        with self.assertRaises(IntegrityError), transaction.atomic():
            Ubicacion.objects.create(sede=self.d.sede, padre=self.edificio, nombre='planta 1')
        Ubicacion(sede=self.d.sede, padre=self.edificio, nombre='CPD').full_clean()     # dentro de otra, sí
        # la propia ubicación puede cambiar sus mayúsculas
        planta = Ubicacion.objects.get(pk=self.plantas[0].pk)
        planta.nombre = 'PLANTA 1'
        planta.full_clean()

    def test_un_armario_1_en_cada_planta_al_importar(self):
        # «Dentro de», por su ruta en la sede (tests_rutas.py)
        texto = ('Sede *;Dentro de;Nombre *\r\nSede central;Edificio B / Planta 1;Armario 1\r\n'
                 'Sede central;Edificio B / Planta 2;Armario 1\r\nSede central;;cpd\r\n')
        filas, resultado = self.importa_csv(texto, 'ubicaciones')
        self.assertEqual([f.estado for f in filas], ['nueva', 'nueva', 'existe'])         # «cpd» es el CPD
        self.assertEqual(resultado['creadas'], 2)
        self.assertEqual(sorted(Ubicacion.objects.filter(nombre='Armario 1').values_list('padre__nombre', flat=True)),
                         ['Planta 1', 'Planta 2'])
        filas, resultado = self.importa_csv(texto.replace('Planta 1;Armario 1', 'Planta 1;ARMARIO 1'), 'ubicaciones')
        self.assertEqual([f.estado for f in filas], ['existe', 'existe', 'existe'])
        self.assertEqual(resultado['creadas'], 0)

    def test_dentro_de_una_que_crea_el_mismo_fichero(self):
        # hay un CPD directamente en la sede: el nuevo va dentro de un edificio que se crea en la fila anterior
        texto = 'Sede *;Dentro de;Nombre *\r\nSede central;;Edificio C\r\nSede central;Edificio C;CPD\r\n'
        filas, resultado = self.importa_csv(texto, 'ubicaciones')
        self.assertEqual([f.estado for f in filas], ['nueva', 'nueva'], [f.errores for f in filas])
        self.assertEqual(resultado['creadas'], 2)
        self.assertEqual(Ubicacion.objects.get(nombre='CPD', padre__nombre='Edificio C').sede, self.d.sede)

    def test_sin_el_separador_de_niveles(self):
        with self.assertRaisesMessage(ValidationError, 'Quita la «/» con un espacio a algún lado'):
            Ubicacion(sede=self.d.sede, nombre='Planta 1 / Aula 3').full_clean()
        Ubicacion(sede=self.d.sede, nombre='Sala E/S').full_clean()           # sin espacios no separa nada
        r = self.client.post(url_de(Ubicacion, 'nuevo'), {'sede': self.d.sede.pk, 'nombre': 'Planta 3 / Aula 1',
                                                         'estado': 'activa'})
        self.assertContains(r, 'separa cada nivel de la ruta')
        filas, _ = self.importa_csv('Sede *;Nombre *\r\nSede central;Planta 4 / Aula 2\r\n', 'ubicaciones')
        self.assertEqual(filas[0].estado, 'error')
        self.assertIn('Quita la «/» con un espacio a algún lado', ' '.join(filas[0].errores))


class Niveles(ConCSV):
    def test_como_mucho_10_niveles_al_crear(self):
        self.assertEqual(MAX_NIVELES, 10)
        niveles = cadena(self.d.sede, 10)                                   # el 10, todavía sí
        with self.assertRaisesMessage(ValidationError, 'Como mucho 10 niveles, una dentro de otra: aquí quedaría en '
                                                       'el nivel 11.'):
            Ubicacion(sede=self.d.sede, padre=niveles[-1], nombre='Nivel 11').full_clean()
        r = self.client.post(url_de(Ubicacion, 'nuevo'), {'sede': self.d.sede.pk, 'padre': niveles[-1].pk,
                                                         'nombre': 'Nivel 11', 'estado': 'activa'})
        self.assertContains(r, 'aquí quedaría en el nivel 11')
        self.assertFalse(Ubicacion.objects.filter(nombre='Nivel 11').exists())

    def test_al_mover_una_con_lo_que_tiene_dentro(self):
        niveles = cadena(self.d.sede, 8)
        bloque = cadena(self.d.sede, 3, nombre='Bloque')                     # tres niveles: Bloque 1 > 2 > 3
        arriba = Ubicacion.objects.get(pk=bloque[0].pk)
        arriba.padre = niveles[-1]                                           # en el 9, con lo de dentro en el 11
        with self.assertRaisesMessage(ValidationError, 'Con lo que tiene dentro pasaría de 10 niveles'):
            arriba.full_clean()
        r = self.client.post(url_de(Ubicacion, 'editar', arriba.pk), {'sede': self.d.sede.pk, 'padre': niveles[-1].pk,
                                                                      'nombre': 'Bloque 1', 'estado': 'activa'})
        self.assertContains(r, 'Con lo que tiene dentro pasaría de 10 niveles')
        self.assertIsNone(Ubicacion.objects.get(pk=arriba.pk).padre)
        # un nivel más arriba cabe justo: lo más hondo queda en el 10
        r = self.client.post(url_de(Ubicacion, 'editar', arriba.pk), {'sede': self.d.sede.pk, 'padre': niveles[-2].pk,
                                                                      'nombre': 'Bloque 1', 'estado': 'activa'})
        self.assertEqual(r.status_code, 302)
        self.assertEqual(Ubicacion.objects.get(pk=arriba.pk).padre, niveles[-2])

    def test_sin_ciclos_aunque_sea_hondo(self):
        niveles = cadena(self.d.sede, 4)
        primera = Ubicacion.objects.get(pk=niveles[0].pk)
        primera.padre = niveles[-1]
        with self.assertRaisesMessage(ValidationError, 'dentro de sí misma'):
            primera.full_clean()

    def test_al_importar(self):
        niveles = cadena(self.d.sede, 10)
        filas, _ = self.importa_csv(f'Sede *;Dentro de;Nombre *\r\nSede central;{niveles[-1].ruta};Nivel 11\r\n',
                                    'ubicaciones')
        self.assertEqual(filas[0].estado, 'error')
        self.assertIn('aquí quedaría en el nivel 11', ' '.join(filas[0].errores))


class CambiarDeSede(ConCSV):
    """Una ubicación con algo dentro (otras ubicaciones, máquinas, periféricos, personas) no cambia de sede: lo de
    dentro se quedaría en la de antes, debajo de una de la otra (sin «Dónde está», fuera de su lista)."""

    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        from ubicaciones.models import Sede
        cls.norte = Sede.objects.create(nombre='Sede norte')

    def edita(self, ubicacion, sede):
        return self.client.post(url_de(Ubicacion, 'editar', ubicacion.pk), {
            'sede': sede.pk, 'nombre': ubicacion.nombre, 'estado': 'activa'})

    def test_con_ubicaciones_dentro_no(self):
        edificio, planta = cadena(self.d.sede, 2, nombre='Edificio')
        r = self.edita(edificio, self.norte)
        self.assertContains(r, 'No se puede cambiar de sede: tiene dentro 1 ubicación, que se quedarían en la otra.')
        self.assertEqual(Ubicacion.objects.get(pk=edificio.pk).sede, self.d.sede)
        self.assertEqual(Ubicacion.objects.get(pk=planta.pk).sede, self.d.sede)

    def test_con_maquinas_perifericos_o_personas_dentro_no(self):
        # el CPD de los datos de ejemplo tiene el hipervisor, el PC, la impresora...
        cpd = Ubicacion.objects.get(pk=self.d.cpd.pk)
        cpd.sede = self.norte
        with self.assertRaisesMessage(ValidationError, 'No se puede cambiar de sede: tiene dentro'):
            cpd.full_clean()
        self.assertEqual(self.edita(cpd, self.norte).status_code, 200)
        self.assertEqual(Ubicacion.objects.get(pk=cpd.pk).sede, self.d.sede)

    def test_vacia_si(self):
        vacia = Ubicacion.objects.create(sede=self.d.sede, nombre='Almacén vacío')
        self.assertEqual(self.edita(vacia, self.norte).status_code, 302)
        self.assertEqual(Ubicacion.objects.get(pk=vacia.pk).sede, self.norte)


class ResponsableDeLaUbicacion(ConCSV):
    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        cls.ana = Contacto.objects.create(nombre='Ana Prueba', login='ana.prueba')
        cls.sala = Ubicacion.objects.create(sede=cls.d.sede, padre=cls.d.cpd, nombre='Sala fría', responsable=cls.ana)

    def test_si_se_borra_la_persona_se_queda_sin_responsable(self):
        self.ana.delete()
        self.sala.refresh_from_db()
        self.assertIsNone(self.sala.responsable)
        self.assertTrue(UbicacionEvent.objects.filter(pgh_obj=self.sala, responsable_id=self.ana.pk).exists())

    def test_formulario_lista_ficha_y_filtro(self):
        r = self.client.post(url_de(Ubicacion, 'editar', self.d.cpd.pk), {
            'sede': self.d.sede.pk, 'nombre': 'CPD', 'estado': 'activa', 'responsable': self.ana.pk})
        self.assertEqual(r.status_code, 302)
        self.assertEqual(Ubicacion.objects.get(pk=self.d.cpd.pk).responsable, self.ana)
        r = self.abre(url_de(Ubicacion, 'lista') + f'?responsable={self.ana.pk}')
        self.assertEqual(sorted(u.nombre for u in r.context['table'].data), ['CPD', 'Sala fría'])
        self.assertContains(r, f'Responsable: {self.ana}')
        self.assertContains(r, f'href="{self.ana.get_absolute_url()}"')
        self.assertIn(f'responsable={self.ana.pk}', r.context['url_nuevo'])
        r = self.abre(self.sala.get_absolute_url())
        self.assertContains(r, f'<a href="{self.ana.get_absolute_url()}">{self.ana}</a>', html=True)
        r = self.abre(self.ana.get_absolute_url())
        tarjeta = next(t for t in r.context['relacionados'] if t['texto'] == 'Ubicaciones (a su cargo)')
        self.assertEqual(tarjeta['n'], 2)

    def test_al_importar_y_exportar(self):
        filas, _ = self.importa_csv('Sede *;Dentro de;Nombre *;Responsable\r\nSede central;CPD;Rack 2;ana.prueba\r\n',
                                    'ubicaciones')
        self.assertEqual(filas[0].estado, 'nueva')
        self.assertEqual(Ubicacion.objects.get(nombre='Rack 2').responsable, self.ana)
        texto = self.abre(url_de(Ubicacion, 'exportar') + '?formato=csv').content.decode('utf-8-sig')
        self.assertIn('Sala fría', texto)
        self.assertIn('ana.prueba', texto)
        filas, resultado = self.importa_csv(texto, 'ubicaciones')
        self.assertEqual({f.estado for f in filas}, {'existe'})
        self.assertEqual(resultado['creadas'], 0)
