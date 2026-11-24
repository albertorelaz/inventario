"""
Pruebas del catálogo de las ubicaciones: los tipos de ubicación (los que trae la instalación, su icono y su nombre sin
repetir), el tipo y las etiquetas de cada ubicación, y el código y las etiquetas de cada sede, también al importar y
exportar.
"""
from django.core.exceptions import ValidationError
from django.core.files.uploadedfile import SimpleUploadedFile
from django.db.models import ProtectedError
from django.urls import reverse

from importacion.models import Importacion
from importacion.plantillas import por_clave
from nucleo.ficha import url_de
from nucleo.pruebas import PruebaWeb

from .models import Sede, TipoUbicacion, Ubicacion


class ConCSV(PruebaWeb):
    def importa_csv(self, texto, plantilla):
        """Sube un CSV de una plantilla, lo revisa e importa lo nuevo: (filas revisadas, resultado)."""
        r = self.client.post(reverse('importacion:subir'), {
            'fichero': SimpleUploadedFile('datos.csv', texto.encode('utf-8-sig'), content_type='text/csv'),
            'plantilla': plantilla})
        self.assertEqual(r.status_code, 302, r.content.decode()[:2000] if r.status_code != 302 else '')
        importacion = Importacion.objects.order_by('-pk').first()
        respuesta = self.abre(r['Location'])
        filas = [f for h in respuesta.context['analisis'].hojas for f in h.filas]
        self.client.post(reverse('importacion:importar', args=[importacion.pk]), {'huella': respuesta.context['huella']})
        importacion.refresh_from_db()
        return filas, importacion.resultado


class TiposDeUbicacion(ConCSV):
    def test_los_que_trae_la_instalacion_con_su_icono(self):
        iconos = {t.nombre: t.icono_visible() for t in TipoUbicacion.objects.all()}
        self.assertEqual(set(iconos), {'Edificio', 'Planta', 'Aula', 'Despacho', 'CPD', 'Sala SAI', 'Armario o rack',
                                       'Puesto', 'Otro'})
        self.assertEqual((iconos['CPD'], iconos['Aula'], iconos['Otro']), ('ti-server-2', 'ti-school', 'ti-map-pin'))
        self.assertTrue(all(not t.icono_propio for t in TipoUbicacion.objects.all()))      # vacío: según el nombre

    def test_icono_propio(self):
        tipo = TipoUbicacion(nombre='Laboratorio de idiomas', icono_propio=' Language ')
        tipo.full_clean()                                  # «language» es el icono ti-language
        self.assertEqual(tipo.icono_propio, 'ti-language')
        self.assertEqual(tipo.icono(), ('ti-language', None))
        with self.assertRaisesMessage(ValidationError, 'Tiene que ser el nombre de un icono de Tabler'):
            TipoUbicacion(nombre='Otra cosa', icono_propio='<b>').full_clean()
        self.assertEqual(TipoUbicacion(nombre='Laboratorio').icono_visible(), 'ti-flask')     # sin icono: por el nombre
        self.assertEqual(TipoUbicacion(nombre='Sala de juntas').icono_visible(), 'ti-map-pin')

    def test_nombre_sin_repetir_sin_distinguir_mayusculas(self):
        r = self.client.post(url_de(TipoUbicacion, 'nuevo'), {'nombre': 'cpd'})
        self.assertContains(r, 'Ya hay un tipo de ubicación con ese nombre.')
        r = self.client.post(url_de(TipoUbicacion, 'nuevo'), {'nombre': 'Sala de juntas', 'icono_propio': 'users-group'})
        self.assertEqual(r.status_code, 302)
        self.assertEqual(TipoUbicacion.objects.get(nombre='Sala de juntas').icono_propio, 'ti-users-group')

    def test_el_formulario_trae_el_buscador_de_iconos(self):
        r = self.abre(url_de(TipoUbicacion, 'nuevo'))
        self.assertContains(r, 'data-inv-iconos')
        self.assertContains(r, 'data-inv-icono-resultados')
        self.assertContains(r, 'name="icono_propio"')

    def test_no_se_borra_mientras_lo_use_una_ubicacion(self):
        cpd = TipoUbicacion.objects.get(nombre='CPD')
        self.d.cpd.tipo = cpd
        self.d.cpd.save()
        with self.assertRaises(ProtectedError):
            cpd.delete()
        r = self.abre(cpd.get_absolute_url())
        relacionado = {x['texto']: x for x in r.context['relacionados']}
        self.assertEqual(relacionado['Ubicaciones']['n'], 1)
        self.assertEqual(relacionado['Ubicaciones']['url'], url_de(Ubicacion, 'lista') + f'?tipo={cpd.pk}')

    def test_plantilla_e_importar(self):
        plantilla = por_clave('tipos-de-ubicacion')
        self.assertEqual((plantilla.hoja, plantilla.seccion, plantilla.menu),
                         ('Tipos de ubicación', 'Catálogos', 'Tipos de ubicación'))
        self.assertEqual([(c.titulo, c.obligatoria) for c in plantilla.columnas],
                         [('Nombre', True), ('Icono', False), ('Comentarios', False)])
        filas, resultado = self.importa_csv('Nombre *;Icono;Comentarios\r\nSala de profesores;coffee;Planta baja\r\n'
                                            'aula;;\r\n', 'tipos-de-ubicacion')
        self.assertEqual([f.estado for f in filas], ['nueva', 'existe'])        # «aula» ya está (es Aula)
        self.assertEqual(resultado['creadas'], 1)
        self.assertEqual(TipoUbicacion.objects.get(nombre='Sala de profesores').icono_propio, 'ti-coffee')


class TipoYEtiquetasDeLaUbicacion(ConCSV):
    def test_formulario_lista_y_filtro(self):
        aula, cpd = TipoUbicacion.objects.get(nombre='Aula'), TipoUbicacion.objects.get(nombre='CPD')
        r = self.client.post(url_de(Ubicacion, 'nuevo'), {'sede': self.d.sede.pk, 'nombre': 'Aula 1', 'tipo': aula.pk,
                                                         'estado': 'activa', 'etiquetas': [self.d.etiqueta.pk]})
        self.assertEqual(r.status_code, 302)
        nueva = Ubicacion.objects.get(nombre='Aula 1')
        self.assertEqual((nueva.tipo, list(nueva.etiquetas.all())), (aula, [self.d.etiqueta]))
        self.assertEqual(nueva.icono(), ('ti-school', None))
        self.assertEqual(self.d.cpd.icono(), ('ti-map-pin', None))                   # sin tipo
        r = self.abre(url_de(Ubicacion, 'lista') + f'?tipo={aula.pk}')
        self.assertEqual([u.nombre for u in r.context['table'].data], ['Aula 1'])       # «todas las aulas»
        self.assertContains(r, 'ti-school')                                           # con el icono de su tipo
        self.abre(url_de(Ubicacion, 'lista') + f'?tipo={cpd.pk}&etiquetas={self.d.etiqueta.pk}')
        r = self.abre(nueva.get_absolute_url())
        self.assertContains(r, 'ti-school')

    def test_importar_y_exportar_con_su_tipo(self):
        _, resultado = self.importa_csv('Sede *;Nombre *;Tipo;Etiquetas\r\nSede central;Planta 1;Planta;Informática\r\n',
                                        'ubicaciones')
        self.assertEqual(resultado['creadas'], 1)
        planta = Ubicacion.objects.get(nombre='Planta 1')
        self.assertEqual((planta.tipo.nombre, [e.nombre for e in planta.etiquetas.all()]), ('Planta', ['Informática']))
        r = self.abre(url_de(Ubicacion, 'exportar') + '?formato=csv')
        filas = r.content.decode('utf-8-sig').splitlines()
        cabecera = filas[0].split(';')
        planta_csv = next(f.split(';') for f in filas if 'Planta 1' in f)
        self.assertEqual(planta_csv[cabecera.index('Tipo')], 'Planta')


class CodigoYEtiquetasDeLaSede(ConCSV):
    def test_codigo_sin_repetir_sin_distinguir_mayusculas(self):
        self.d.sede.codigo = 'MAD1'
        self.d.sede.save()
        r = self.client.post(url_de(Sede, 'nuevo'), {'nombre': 'Sede norte', 'codigo': 'mad1', 'estado': 'activa',
                                                    'zona_horaria': 'Europe/Madrid'})
        self.assertContains(r, 'Ya hay una sede con ese código.')
        # sin código, las que hagan falta
        for nombre in ('Sede norte', 'Sede sur'):
            r = self.client.post(url_de(Sede, 'nuevo'), {'nombre': nombre, 'estado': 'activa', 'codigo': '',
                                                        'zona_horaria': 'Europe/Madrid', 'etiquetas': [self.d.etiqueta.pk]})
            self.assertEqual(r.status_code, 302)
        self.assertEqual(Sede.objects.filter(codigo='').count(), 2)
        self.assertEqual(list(Sede.objects.get(nombre='Sede sur').etiquetas.all()), [self.d.etiqueta])

    def test_lista_busqueda_e_importar(self):
        self.d.sede.codigo = 'MAD1'
        self.d.sede.save()
        r = self.abre(url_de(Sede, 'lista') + '?q=mad1')
        self.assertEqual([s.nombre for s in r.context['table'].data], ['Sede central'])
        self.assertContains(r, 'MAD1')
        filas, resultado = self.importa_csv('Nombre *;Código;Etiquetas\r\nSede norte;BCN1;Informática\r\n'
                                            'Sede sur;mad1;\r\n', 'sedes')
        self.assertEqual([f.estado for f in filas], ['nueva', 'error'])
        self.assertIn('Ya hay una sede con ese código.', ' '.join(filas[1].errores))
        self.assertEqual(resultado['creadas'], 1)
        norte = Sede.objects.get(nombre='Sede norte')
        self.assertEqual((norte.codigo, [e.nombre for e in norte.etiquetas.all()]), ('BCN1', ['Informática']))
