"""
Pruebas de la aplicación: el proveedor o soporte del catálogo (PROTECT), los dos
responsables (técnico y funcional) y su «Relacionado», el alojamiento (en la nube, no tener despliegues es lo
normal), los departamentos que la usan, el nombre único sin mayúsculas y la
plantilla «Aplicaciones» (ida y vuelta, proveedor nuevo con y sin permiso). Todo inventado.
"""
import csv
import io

from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group
from django.core.exceptions import ValidationError
from django.core.files.uploadedfile import SimpleUploadedFile
from django.db import IntegrityError, transaction
from django.urls import reverse

from importacion.automaticas import valores_de_lista
from importacion.models import Importacion
from importacion.plantillas import POR_CLAVE
from importacion.tests import excel_con
from importacion.vistas import TIPO_XLSX
from nucleo.ficha import url_de
from nucleo.models import Proveedor
from nucleo.pruebas import PruebaWeb
from personas.models import Contacto, GrupoContactos

from .models import Alojamiento, Aplicacion


def columna(plantilla, titulo):
    """La columna de una plantilla por su título (no por su posición: el motor puede añadir otras delante)."""
    return next(c for c in POR_CLAVE[plantilla].columnas if c.titulo == titulo)


class Proveedores(PruebaWeb):
    def test_enlace_con_el_catalogo_y_no_se_borra_mientras_lo_usa(self):
        d = self.d
        d.wiki.proveedor = d.proveedor
        d.wiki.save()
        self.assertEqual(list(d.proveedor.aplicaciones.all()), [d.wiki])
        r = self.client.post(url_de(Proveedor, 'borrar', d.proveedor.pk), follow=True)
        self.assertContains(r, 'No se puede borrar: lo usan Aplicación «WIKI»')
        self.assertTrue(Proveedor.objects.filter(pk=d.proveedor.pk).exists())

    def test_relacionado_del_proveedor_filtro_y_busqueda(self):
        d = self.d
        d.wiki.proveedor = d.proveedor
        d.wiki.save()
        r = self.abre(d.proveedor.get_absolute_url())
        lista = url_de(Aplicacion, 'lista')
        self.assertContains(r, f'{lista}?proveedor={d.proveedor.pk}')
        r = self.abre(f'{lista}?proveedor={d.proveedor.pk}')
        self.assertEqual(list(r.context['table'].data), [d.wiki])
        self.assertContains(r, 'Proveedor o soporte: Soporte Ejemplo S.L.')        # el chip del filtro oculto
        # el botón «Añadir» de esa lista lo trae puesto
        self.assertContains(r, f'{url_de(Aplicacion, "nuevo")}?proveedor={d.proveedor.pk}')
        r = self.abre(f'{lista}?q=soporte ejemplo')
        self.assertEqual(list(r.context['table'].data), [d.wiki])

    def test_formulario_con_desplegable_y_ficha(self):
        d = self.d
        r = self.abre(url_de(Aplicacion, 'nuevo'))
        self.assertIn(d.proveedor, r.context['form'].fields['proveedor'].queryset)
        r = self.client.post(url_de(Aplicacion, 'nuevo'), {'nombre': 'NÓMINAS', 'estado': 'produccion',
                                                           'alojamiento': 'propia', 'proveedor': d.proveedor.pk})
        nominas = Aplicacion.objects.get(nombre='NÓMINAS')
        self.assertRedirects(r, nominas.get_absolute_url())
        self.assertEqual(nominas.proveedor, d.proveedor)
        r = self.abre(nominas.get_absolute_url())
        self.assertContains(r, f'<a href="{d.proveedor.get_absolute_url()}">Soporte Ejemplo S.L.</a>', html=True)


class Responsables(PruebaWeb):
    def setUp(self):
        super().setUp()
        d = self.d
        d.wiki.responsable_funcional = d.inigo
        d.wiki.save()

    def test_relacionado_de_la_persona_distingue_los_dos(self):
        d = self.d
        d.portal.responsable_funcional = d.lucia
        d.portal.save()
        r = self.abre(d.lucia.get_absolute_url())
        relacionados = {x['texto']: (x['n'], x['url']) for x in r.context['relacionados']}
        lista = url_de(Aplicacion, 'lista')
        self.assertEqual(relacionados['Aplicaciones (responsable técnico)'], (1, f'{lista}?responsable={d.lucia.pk}'))
        self.assertEqual(relacionados['Aplicaciones (responsable funcional)'],
                         (1, f'{lista}?responsable_funcional={d.lucia.pk}'))
        r = self.abre(f'{lista}?responsable_funcional={d.lucia.pk}')
        self.assertEqual(list(r.context['table'].data), [d.portal])
        self.assertContains(r, f'Responsable funcional: {d.lucia}')         # el chip del filtro oculto

    def test_formulario_ficha_y_lista(self):
        d = self.d
        r = self.abre(url_de(Aplicacion, 'editar', d.wiki.pk))
        bloque = next(b for b in r.context['form'].bloques() if b['titulo'] == 'Quién y dónde se documenta')
        self.assertEqual([c.name for c in bloque['campos']], ['responsable', 'responsable_funcional', 'proveedor',
                                                               'documentacion'])
        self.assertEqual(r.context['form'].fields['responsable'].label, 'Responsable técnico')
        r = self.abre(d.wiki.get_absolute_url())
        datos = {f['etiqueta']: f['valor'] for f in r.context['campos']}
        self.assertIn('Lucía Pruebas', datos['Responsable técnico'])
        self.assertIn('Íñigo Ejemplo', datos['Responsable funcional'])
        r = self.abre(url_de(Aplicacion, 'lista'))
        self.assertContains(r, 'Responsable técnico')

    def test_el_desplegable_no_ofrece_a_quien_ya_no_esta(self):
        d = self.d
        Contacto.objects.filter(pk=d.inigo.pk).update(activo=False)        # se ha ido (Contacto.RETIRADOS)
        r = self.abre(url_de(Aplicacion, 'nuevo'))
        self.assertNotIn(d.inigo, r.context['form'].fields['responsable_funcional'].queryset)
        self.assertIn(d.lucia, r.context['form'].fields['responsable_funcional'].queryset)
        # en la que ya lo tiene, se sigue ofreciendo
        r = self.abre(url_de(Aplicacion, 'editar', d.wiki.pk))
        self.assertIn(d.inigo, r.context['form'].fields['responsable_funcional'].queryset)

    def test_al_borrar_la_persona_se_queda_sin_ella(self):
        d = self.d
        d.inigo.delete()
        d.wiki.refresh_from_db()
        self.assertIsNone(d.wiki.responsable_funcional)


class AlojamientoYUsadaPor(PruebaWeb):
    def test_propia_por_defecto(self):
        self.assertEqual(Aplicacion.objects.create(nombre='NUEVA').alojamiento, Alojamiento.PROPIA)
        self.assertEqual({(a.nombre, a.en_la_nube) for a in (self.d.wiki, self.d.portal)},
                         {('WIKI', False), ('PORTAL', False)})

    def test_en_la_nube_sin_despliegues_es_lo_normal(self):
        d = self.d
        r = self.abre(d.portal.get_absolute_url())
        self.assertContains(r, 'Todavía no se ha indicado en qué servidores está.')
        d.portal.alojamiento = Alojamiento.NUBE
        d.portal.save()
        r = self.abre(d.portal.get_absolute_url())
        self.assertNotContains(r, 'Todavía no se ha indicado en qué servidores está.')
        self.assertContains(r, 'Está en la nube (SaaS): no tener despliegues es lo normal.')
        datos = {f['etiqueta']: f['valor'] for f in r.context['campos']}
        self.assertEqual(datos['Alojamiento'], 'En la nube (SaaS)')
        # en la lista: su columna y el filtro
        r = self.abre(url_de(Aplicacion, 'lista') + '?alojamiento=nube')
        self.assertEqual(list(r.context['table'].data), [d.portal])
        self.assertContains(r, 'En la nube (SaaS)')
        r = self.abre(url_de(Aplicacion, 'lista') + '?alojamiento=propia')
        self.assertEqual(list(r.context['table'].data), [d.wiki])

    def test_usada_por_formulario_ficha_filtro_y_relacionado(self):
        d = self.d
        otro = GrupoContactos.objects.create(nombre='Recursos Humanos')
        r = self.client.post(url_de(Aplicacion, 'editar', d.portal.pk), {
            'nombre': 'PORTAL', 'estado': 'produccion', 'criticidad': 'alta', 'alojamiento': 'propia',
            'depende_de': [d.wiki.pk], 'usada_por': [d.grupo.pk, otro.pk]})
        self.assertRedirects(r, d.portal.get_absolute_url())
        self.assertEqual(set(d.portal.usada_por.all()), {d.grupo, otro})
        r = self.abre(d.portal.get_absolute_url())
        datos = {f['etiqueta']: f['valor'] for f in r.context['campos']}
        self.assertIn('Recursos Humanos', datos['Usada por'])
        self.assertIn('Unidad de Pruebas', datos['Usada por'])
        lista = url_de(Aplicacion, 'lista')
        r = self.abre(f'{lista}?usada_por={otro.pk}')
        self.assertEqual(list(r.context['table'].data), [d.portal])
        self.assertContains(r, 'Usada por: Recursos Humanos')
        r = self.abre(otro.get_absolute_url())
        relacionados = {x['texto']: (x['n'], x['url']) for x in r.context['relacionados']}
        self.assertEqual(relacionados['Aplicaciones'], (1, f'{lista}?usada_por={otro.pk}'))
        # al borrar el departamento, la aplicación se queda sin él
        otro.delete()
        self.assertEqual(list(d.portal.usada_por.all()), [d.grupo])


class NombreSinMayusculas(PruebaWeb):
    def test_no_se_repite_aunque_cambien_las_mayusculas(self):
        with self.assertRaises(ValidationError) as error:
            Aplicacion(nombre='wiki').full_clean()
        self.assertEqual(error.exception.message_dict['nombre'],
                         ['Ya hay una aplicación con ese nombre (aunque cambien las mayúsculas).'])
        Aplicacion(nombre='WIKI-2').full_clean()
        self.d.wiki.full_clean()                       # la misma no choca consigo misma
        r = self.client.post(url_de(Aplicacion, 'nuevo'), {'nombre': 'Wiki', 'estado': 'produccion',
                                                           'alojamiento': 'propia'})
        self.assertContains(r, 'Ya hay una aplicación con ese nombre (aunque cambien las mayúsculas).')
        with self.assertRaises(IntegrityError), transaction.atomic():
            Aplicacion.objects.create(nombre='Wiki')    # y la base tampoco lo deja


class Plantilla(PruebaWeb):
    def sube(self, contenido, nombre='aplicaciones.xlsx', **extra):
        return self.client.post(reverse('importacion:subir'),
                                {'fichero': SimpleUploadedFile(nombre, contenido, content_type=TIPO_XLSX), **extra})

    def comprueba(self, hojas):
        r = self.sube(excel_con(hojas))
        self.assertEqual(r.status_code, 302, r.content.decode()[:3000] if r.status_code != 302 else '')
        importacion = Importacion.objects.order_by('-pk').first()
        return importacion, self.abre(r['Location']).context['analisis']

    def filas(self, analisis, hoja):
        return next(h for h in analisis.hojas if h.titulo == hoja).filas

    def importa(self, importacion):
        huella = self.abre(importacion.get_absolute_url()).context['huella']
        r = self.client.post(reverse('importacion:importar', args=[importacion.pk]), {'huella': huella})
        self.assertRedirects(r, importacion.get_absolute_url())
        importacion.refresh_from_db()
        return importacion.resultado

    def mensajes(self, fila):
        return fila.errores + fila.avisos

    def test_columnas(self):
        titulos = [c.titulo for c in POR_CLAVE['aplicaciones'].columnas]
        for titulo in ('Nombre', 'Estado', 'Criticidad', 'Alojamiento', 'Descripción', 'URL de acceso',
                       'Responsable técnico', 'Responsable funcional', 'Documentación', 'Depende de', 'Desplegada en',
                       'Usada por', 'Etiquetas', 'Proveedor o soporte', 'Comentarios'):
            self.assertIn(titulo, titulos)
        self.assertNotIn('Servidores', titulos)
        self.assertNotIn('Responsable', titulos)
        self.assertTrue(columna('aplicaciones', 'Nombre').obligatoria)
        self.assertEqual(valores_de_lista(columna('aplicaciones', 'Alojamiento').lista), ['Propia', 'En la nube (SaaS)'])
        self.assertTrue(columna('aplicaciones', 'Proveedor o soporte').abierta)
        self.assertIn('Soporte Ejemplo S.L.', valores_de_lista(columna('aplicaciones', 'Proveedor o soporte').lista))

    def test_ida_y_vuelta(self):
        d = self.d
        d.wiki.alojamiento = Alojamiento.NUBE
        d.wiki.proveedor = d.proveedor
        d.wiki.responsable_funcional = d.inigo
        d.wiki.save()
        d.wiki.usada_por.add(d.grupo)
        r = self.abre(reverse('aplicaciones:aplicacion_exportar') + '?formato=csv')
        filas = {f['Nombre *']: f for f in csv.DictReader(io.StringIO(r.content.decode('utf-8-sig')), delimiter=';')}
        wiki = filas['WIKI']
        self.assertEqual((wiki['Alojamiento'], wiki['Proveedor o soporte'], wiki['Responsable técnico'],
                          wiki['Responsable funcional'], wiki['Usada por'], wiki['Desplegada en']),
                         ('En la nube (SaaS)', 'Soporte Ejemplo S.L.', 'lucia.pruebas', 'inigo.ejemplo',
                          'Unidad de Pruebas', 'srv-web'))
        self.assertEqual(filas['PORTAL']['Alojamiento'], 'Propia')
        subida = self.client.post(reverse('importacion:subir'), {
            'fichero': SimpleUploadedFile('aplicaciones.csv', r.content), 'plantilla': 'aplicaciones'})
        analisis = self.abre(subida['Location']).context['analisis']
        por_nombre = {f.texto: f for f in analisis.hojas[0].filas}
        self.assertEqual({f.estado for f in por_nombre.values()}, {'existe'})
        self.assertEqual([m for f in por_nombre.values() for m in self.mensajes(f)], [])
        # la fila que ya está lleva el objeto entero y lo de varios por su campo (para «Altas y cambios»)
        datos = por_nombre['WIKI'].datos
        self.assertEqual((datos['objeto'].alojamiento, datos['objeto'].proveedor, datos['objeto'].responsable,
                          datos['objeto'].responsable_funcional), ('nube', d.proveedor, d.lucia, d.inigo))
        self.assertEqual((datos['usada_por'], datos['depende_de'], datos['despliegues']), ([d.grupo], [], [d.vm]))
        self.assertEqual(por_nombre['PORTAL'].datos['depende_de'], [d.wiki])

    def test_filas_nuevas_con_todo(self):
        d = self.d
        cabecera = ['Nombre *', 'Alojamiento', 'Responsable técnico', 'Responsable funcional', 'Desplegada en',
                    'Usada por', 'Proveedor o soporte', 'Depende de']
        # con errores, en su propio fichero: con varias hojas, uno con errores no se importa (todo o nada)
        _, analisis = self.comprueba({'Aplicaciones': [cabecera, ['MALA', 'Alquilada', '', 'nadie.nunca', '',
                                                                  'No Existe', '', '']]})
        mala, = self.filas(analisis, 'Aplicaciones')
        self.assertEqual(mala.estado, 'error')
        mensajes = ' | '.join(self.mensajes(mala))
        self.assertIn('Alojamiento: «Alquilada» no es ninguno de estos: Propia, En la nube (SaaS)', mensajes)
        self.assertIn('Responsable funcional: no hay ninguna persona con el login, el código o el correo «nadie.nunca» '
                      '(Personas)', mensajes)
        self.assertIn('Usada por: no hay ningún grupo de personas «No Existe» (Personas → Grupos de personas)', mensajes)
        importacion, analisis = self.comprueba({
            'Grupos de personas': [['Nombre *'], ['Contabilidad']],
            'Aplicaciones': [
                cabecera,
                ['NÓMINAS', 'En la nube (SaaS)', 'lucia.pruebas', 'inigo.ejemplo', '', 'Contabilidad, unidad de pruebas',
                 'soporte ejemplo s.l.', 'PORTAL, REGISTRO'],
                ['REGISTRO', '', '', '', 'srv-web', '', 'Servicios Nuevos S.A.', ''],
                ['wiki', '', '', '', '', '', '', ''],
            ]})
        nominas, registro, wiki = self.filas(analisis, 'Aplicaciones')
        self.assertEqual([f.estado for f in (nominas, registro, wiki)], ['nueva', 'nueva', 'existe'])
        self.assertEqual(self.mensajes(nominas), [])                    # el proveedor ya está, sin mayúsculas
        self.assertEqual(self.mensajes(registro), ['Se creará el proveedor «Servicios Nuevos S.A.».'])
        self.assertEqual(wiki.por, 'el mismo nombre')

        self.assertEqual(self.importa(importacion)['creadas'], 3)       # el departamento y dos aplicaciones
        nominas = Aplicacion.objects.get(nombre='NÓMINAS')
        self.assertEqual((nominas.alojamiento, nominas.responsable, nominas.responsable_funcional, nominas.proveedor),
                         (Alojamiento.NUBE, d.lucia, d.inigo, d.proveedor))
        self.assertEqual(set(nominas.usada_por.values_list('nombre', flat=True)), {'Contabilidad', 'Unidad de Pruebas'})
        self.assertEqual(set(nominas.depende_de.values_list('nombre', flat=True)), {'PORTAL', 'REGISTRO'})
        registro = Aplicacion.objects.get(nombre='REGISTRO')
        self.assertEqual((registro.alojamiento, registro.proveedor.nombre), (Alojamiento.PROPIA, 'Servicios Nuevos S.A.'))
        self.assertEqual(list(registro.despliegues.values_list('maquina__nombre', flat=True)), ['srv-web'])
        self.assertEqual(Proveedor.objects.filter(nombre__iexact='servicios nuevos s.a.').count(), 1)

    def test_proveedor_nuevo_de_otra_hoja_del_mismo_fichero_y_dos_filas_con_el_mismo(self):
        importacion, analisis = self.comprueba({
            'Proveedores': [['Nombre *'], ['Mantenimiento Ejemplo']],
            'Aplicaciones': [['Nombre *', 'Proveedor o soporte'], ['APP-1', 'mantenimiento ejemplo'],
                             ['APP-2', 'Otro Nuevo'], ['APP-3', 'OTRO NUEVO']],
        })
        uno, dos, tres = self.filas(analisis, 'Aplicaciones')
        self.assertEqual(self.mensajes(uno), [])                        # lo crea la hoja de proveedores: sin aviso
        self.assertEqual(self.mensajes(dos), ['Se creará el proveedor «Otro Nuevo».'])
        self.assertEqual(self.importa(importacion)['creadas'], 4)
        self.assertEqual(Aplicacion.objects.get(nombre='APP-1').proveedor.nombre, 'Mantenimiento Ejemplo')
        otro = Proveedor.objects.get(nombre__iexact='otro nuevo')       # uno solo para las dos filas
        self.assertEqual(set(otro.aplicaciones.values_list('nombre', flat=True)), {'APP-2', 'APP-3'})

    def test_proveedor_nuevo_sin_permiso(self):
        diario = self.usuario_con_grupo('Uso diario')
        diario.is_staff = True          # «Es staff» no da ningún permiso: importar pide los de alta y de cambio
        diario.save()
        self.client.force_login(diario)
        importacion, analisis = self.comprueba({'Aplicaciones': [
            ['Nombre *', 'Proveedor o soporte'], ['APP-CON', 'Soporte Ejemplo S.L.'], ['APP-SIN', 'Proveedor Inventado']]})
        con, sin = self.filas(analisis, 'Aplicaciones')
        self.assertEqual(con.estado, 'nueva')
        self.assertEqual((sin.estado, sin.errores), ('error', ['No tienes permiso para crear el proveedor «Proveedor '
                                                              'Inventado».']))
        self.importa(importacion)
        self.assertEqual(list(Aplicacion.objects.filter(nombre__startswith='APP-').values_list('nombre', flat=True)),
                         ['APP-CON'])
        self.assertFalse(Proveedor.objects.filter(nombre='Proveedor Inventado').exists())

    def test_proveedor_demasiado_largo(self):
        _, analisis = self.comprueba({'Aplicaciones': [['Nombre *', 'Proveedor o soporte'], ['APP-L', 'P' * 200]]})
        fila, = self.filas(analisis, 'Aplicaciones')
        self.assertEqual(fila.estado, 'error')
        self.assertIn('es demasiado largo (como mucho 150 caracteres)', ' '.join(fila.errores))

    def test_dependencias_de_mas_abajo_con_otras_tildes(self):
        importacion, analisis = self.comprueba({'Aplicaciones': [
            ['Nombre *', 'Depende de'], ['CAJA', 'Gestión Económica'], ['GESTION ECONOMICA', '']]})
        self.assertEqual([f.estado for f in self.filas(analisis, 'Aplicaciones')], ['nueva', 'nueva'])
        self.importa(importacion)
        self.assertEqual([a.nombre for a in Aplicacion.objects.get(nombre='CAJA').depende_de.all()],
                         ['GESTION ECONOMICA'])

    def test_permisos_de_uso_diario(self):
        """«Uso diario» crea, cambia y borra aplicaciones (con sus responsables y los departamentos que la usan) y
        elige su proveedor del catálogo, pero no crea proveedores (es un catálogo); «Solo lectura» solo las ve."""
        diario = self.usuario_con_grupo('Uso diario')
        for permiso in ('aplicaciones.add_aplicacion', 'aplicaciones.change_aplicacion', 'aplicaciones.delete_aplicacion',
                        'nucleo.view_proveedor', 'personas.view_grupocontactos'):
            self.assertTrue(diario.has_perm(permiso), permiso)
        self.assertFalse(diario.has_perm('nucleo.add_proveedor'))
        lectura = get_user_model().objects.create_user('lectura', '', None)
        lectura.groups.add(Group.objects.get(name='Solo lectura'))
        self.assertTrue(lectura.has_perm('aplicaciones.view_aplicacion'))
        self.assertFalse(lectura.has_perm('aplicaciones.change_aplicacion'))
