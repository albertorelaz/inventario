"""
Pruebas de las sedes: su responsable (una persona; si se borra, la sede se queda sin él), el nombre único sin
distinguir mayúsculas y sin « · » (separa la sede de la ruta de una ubicación), y la plantilla «Sedes» de ida y
vuelta.
"""
import csv
import io

from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction

from importacion.plantillas import todas
from nucleo.ficha import url_de
from personas.models import Contacto

from .models import Sede, SedeEvent
from .tests_catalogo import ConCSV


def columnas(texto):
    """Las filas de un CSV exportado como diccionarios por el título de su columna (sin el « *» de las
    obligatorias)."""
    lector = csv.reader(io.StringIO(texto), delimiter=';')
    cabecera = [t.removesuffix(' *') for t in next(lector)]
    return [dict(zip(cabecera, fila)) for fila in lector]


def sin_ids(texto):
    """El CSV exportado con la columna ID vacía: en una base en la que ya no están esas filas, su ID sería el de algo
    borrado (un error de la fila); sin él, vuelven a darse de alta."""
    filas = list(csv.reader(io.StringIO(texto), delimiter=';'))
    salida = io.StringIO()
    csv.writer(salida, delimiter=';', lineterminator='\r\n').writerows([filas[0], *(['', *f[1:]] for f in filas[1:])])
    return salida.getvalue()


class ResponsableDeLaSede(ConCSV):
    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        cls.ana = Contacto.objects.create(nombre='Ana Prueba', login='ana.prueba')
        cls.norte = Sede.objects.create(nombre='Sede norte', responsable=cls.ana)

    def test_si_se_borra_la_persona_se_queda_sin_responsable(self):
        self.ana.delete()
        self.norte.refresh_from_db()
        self.assertIsNone(self.norte.responsable)
        # el historial guarda quién era
        self.assertTrue(SedeEvent.objects.filter(pgh_obj=self.norte, responsable_id=self.ana.pk).exists())
        self.assertIsNone(SedeEvent.objects.filter(pgh_obj=self.norte).latest('pgh_id').responsable_id)

    def test_formulario_lista_y_ficha(self):
        r = self.client.post(url_de(Sede, 'nuevo'), {'nombre': 'Sede sur', 'estado': 'activa',
                                                    'zona_horaria': 'Europe/Madrid', 'responsable': self.ana.pk})
        self.assertEqual(r.status_code, 302)
        self.assertEqual(Sede.objects.get(nombre='Sede sur').responsable, self.ana)
        r = self.abre(url_de(Sede, 'lista'))
        self.assertContains(r, f'href="{self.ana.get_absolute_url()}"')          # la columna, enlazada
        r = self.abre(self.norte.get_absolute_url())
        self.assertContains(r, f'<a href="{self.ana.get_absolute_url()}">{self.ana}</a>', html=True)

    def test_filtro_responsable_y_su_tarjeta_en_la_persona(self):
        r = self.abre(url_de(Sede, 'lista') + f'?responsable={self.ana.pk}')
        self.assertEqual([s.nombre for s in r.context['table'].data], ['Sede norte'])
        self.assertContains(r, f'Responsable: {self.ana}')                       # su etiqueta, con la X para quitarla
        # «Añadir» desde esa lista ya trae a la persona
        self.assertIn(f'responsable={self.ana.pk}', r.context['url_nuevo'])
        r = self.abre(self.ana.get_absolute_url())
        tarjeta = next(t for t in r.context['relacionados'] if t['texto'] == 'Sedes (a su cargo)')
        self.assertEqual((tarjeta['n'], tarjeta['url']), (1, url_de(Sede, 'lista') + f'?responsable={self.ana.pk}'))


class NombreDeLaSede(ConCSV):
    def test_sin_distinguir_mayusculas_en_la_web(self):
        r = self.client.post(url_de(Sede, 'nuevo'), {'nombre': 'SEDE CENTRAL', 'estado': 'activa',
                                                    'zona_horaria': 'Europe/Madrid'})
        self.assertContains(r, 'Ya hay una sede con ese nombre (aunque cambien las mayúsculas).')
        self.assertEqual(Sede.objects.count(), 1)
        # la misma sede sí puede cambiar sus mayúsculas
        r = self.client.post(url_de(Sede, 'editar', self.d.sede.pk), {'nombre': 'Sede Central', 'estado': 'activa',
                                                                      'zona_horaria': 'Europe/Madrid'})
        self.assertEqual(r.status_code, 302)
        self.d.sede.refresh_from_db()
        self.assertEqual(self.d.sede.nombre, 'Sede Central')

    def test_sin_distinguir_mayusculas_en_la_base(self):
        with self.assertRaises(IntegrityError), transaction.atomic():
            Sede.objects.create(nombre='sede central')

    def test_sin_distinguir_mayusculas_al_importar(self):
        filas, resultado = self.importa_csv('Nombre *;Código\r\nsede CENTRAL;\r\nSede nueva;NUE1\r\n', 'sedes')
        self.assertEqual([f.estado for f in filas], ['existe', 'nueva'])
        self.assertEqual(resultado['creadas'], 1)
        self.assertEqual(Sede.objects.get(nombre__iexact='sede central').nombre, 'Sede central')     # no se toca

    def test_sin_el_separador_de_la_ruta(self):
        with self.assertRaisesMessage(ValidationError, 'Quita el «·» entre espacios'):
            Sede(nombre='Sede · norte').full_clean()
        Sede(nombre='Sede-norte').full_clean()
        Sede(nombre='Sede·norte').full_clean()                       # sin espacios no separa nada
        r = self.client.post(url_de(Sede, 'nuevo'), {'nombre': 'Sede · norte', 'estado': 'activa',
                                                    'zona_horaria': 'Europe/Madrid'})
        self.assertContains(r, 'separa la sede de la ruta de una ubicación')
        filas, _ = self.importa_csv('Nombre *\r\nSede · sur\r\n', 'sedes')
        self.assertEqual(filas[0].estado, 'error')
        self.assertIn('Quita el «·» entre espacios', ' '.join(filas[0].errores))
        self.assertFalse(Sede.objects.filter(nombre__icontains='sur').exists())


class PlantillaDeSedes(ConCSV):
    def test_columnas(self):
        plantilla = next(p for p in todas() if p.clave == 'sedes')
        titulos = [c.titulo for c in plantilla.columnas]
        esperadas = ['Nombre', 'Código', 'Estado', 'Dirección postal', 'Zona horaria', 'Responsable', 'Etiquetas',
                     'Comentarios']
        # en este orden (puede haber otras: la columna ID, los campos personalizados)
        self.assertEqual([t for t in titulos if t in esperadas], esperadas)
        self.assertEqual([c.titulo for c in plantilla.columnas if c.obligatoria], ['Nombre'])

    def test_lo_exportado_se_reimporta_como_ya_esta(self):
        ana = Contacto.objects.create(nombre='Ana Prueba', login='ana.prueba')
        norte = Sede.objects.create(nombre='Sede norte', codigo='NOR1', direccion='Calle Inventada 3',
                                    responsable=ana, comentarios='Segunda planta cerrada')
        norte.etiquetas.add(self.d.etiqueta)
        texto = self.abre(url_de(Sede, 'exportar') + '?formato=csv').content.decode('utf-8-sig')
        fila = next(f for f in columnas(texto) if f['Nombre'] == 'Sede norte')
        self.assertEqual((fila['Código'], fila['Responsable'], fila['Etiquetas']), ('NOR1', 'ana.prueba', 'Informática'))
        filas, resultado = self.importa_csv(texto, 'sedes')
        self.assertEqual({f.texto: f.estado for f in filas}, {'Sede central': 'existe', 'Sede norte': 'existe'})
        self.assertEqual(resultado['creadas'], 0)

    def test_responsable_al_importar(self):
        Contacto.objects.create(nombre='Ana Prueba', login='ana.prueba')
        filas, resultado = self.importa_csv('Nombre *;Responsable\r\nSede norte;ana.prueba\r\nSede sur;nadie.aqui\r\n',
                                            'sedes')
        self.assertEqual([f.estado for f in filas], ['nueva', 'error'])
        self.assertIn('no hay ninguna persona con el login, el código o el correo «nadie.aqui»',
                      ' '.join(filas[1].errores))
        self.assertEqual(Sede.objects.get(nombre='Sede norte').responsable.login, 'ana.prueba')
