"""
Pruebas de lo que fija una lista filtrada al importar desde ella, de las celdas de varios valores (la
lista entera, «(borrar)», y lo que solo añade, Columna.solo_anade y completa()), del nombre de un CSV exportado
y de lo que se crea si falta (el fabricante de un modelo de equipo, el proveedor de una licencia
con Regla.proveedor). Todo con datos inventados (MACs 02:..., example.org, «Acme»).
"""
from urllib.parse import parse_qs, urlsplit

from django.contrib.auth import get_user_model
from django.contrib.auth.models import Permission
from django.core.files.uploadedfile import SimpleUploadedFile
from django.urls import reverse

from licencias.models import Licencia
from maquinas.models import MAC, Acceso, Fabricante, Modelo
from nucleo.models import Etiqueta, Proveedor
from ubicaciones.models import Sede

from .models import Importacion
from .tests import excel_con
from .tests_cambios import Cambios
from .vistas import TIPO_XLSX

MACS = ['Dirección MAC *', 'Máquina', 'Descripción']


class Fijos(Cambios):
    """Subir desde una lista filtrada: como el botón Importar de la lista (su plantilla y sus filtros)."""

    def sube_desde(self, desde, filtros, hojas=None, csv_=None, plantilla='', cambios=True, nombre=None, codigo=302):
        if hojas is not None:
            fichero = SimpleUploadedFile(nombre or 'desde_la_lista.xlsx', excel_con(hojas), content_type=TIPO_XLSX)
        else:
            fichero = SimpleUploadedFile(nombre or 'desde_la_lista.csv', csv_.encode('utf-8-sig'),
                                         content_type='text/csv')
        datos = {'fichero': fichero, 'plantilla': plantilla, 'desde': desde, 'filtros': filtros}
        if cambios:
            datos['cambios'] = 'on'
        r = self.client.post(reverse('importacion:subir'), datos)
        self.assertEqual(r.status_code, codigo, r.content.decode()[:3000] if r.status_code != codigo else '')
        if codigo != 302:
            return r
        importacion = Importacion.objects.order_by('-pk').first()
        return importacion, self.abre(r['Location']).context['analisis']


class DesdeLaListaDeUnaMaquina(Fijos):
    """Las MACs de una máquina: la máquina va en todas las filas, también en las que ya están."""

    def filtros(self):
        return f'maquina={self.d.pc.pk}'

    def test_el_boton_importar_lleva_los_filtros(self):
        r = self.abre(reverse('maquinas:mac_lista') + f'?maquina={self.d.pc.pk}&q=02')
        url = urlsplit(r.context['url_subir'])
        self.assertEqual(url.path, reverse('importacion:inicio'))
        # solo los que fijan algo (la búsqueda no)
        self.assertEqual(parse_qs(url.query), {'plantilla': ['macs'], 'maquina': [str(self.d.pc.pk)]})
        self.assertContains(r, '(con los filtros de la lista)')
        sin = self.abre(reverse('maquinas:mac_lista'))
        self.assertEqual(sin.context['url_subir'], reverse('importacion:inicio') + '?plantilla=macs')
        self.assertNotContains(sin, '(con los filtros de la lista)')
        # la página Importar lo dice, con la forma de quitarlo
        r = self.abre(r.context['url_subir'])
        self.assertContains(r, 'Máquina: OFICINAPC042')
        self.assertContains(r, 'Importar sin valores fijos')
        self.assertContains(r, f'name="filtros" value="maquina={self.d.pc.pk}"')

    def test_un_filtro_que_no_es_de_la_plantilla_no_fija_nada(self):
        # una máquina que ya no está, o un filtro que no es una columna: nada fijo
        r = self.abre(reverse('importacion:inicio') + '?plantilla=macs&maquina=999999')
        self.assertNotContains(r, 'Importar sin valores fijos')
        r = self.abre(reverse('importacion:inicio') + '?plantilla=macs&sin_maquina=true')
        self.assertNotContains(r, 'Importar sin valores fijos')

    def test_en_todas_las_filas_tambien_en_las_que_ya_estan(self):
        importacion, analisis = self.sube_desde('macs', self.filtros(), {'MACs': [
            MACS,
            ['02:aa:bb:cc:dd:41', '', 'Tarjeta wifi'],              # nueva: va a la máquina de la lista
            ['02:aa:bb:cc:dd:02', '', ''],                          # la de srv-web: se mueve
            ['02:AA:BB:CC:DD:01', 'oficinapc042', ''],              # ya es suya: dice lo mismo (sin mayúsculas)
            ['02:aa:bb:cc:dd:42', 'srv-web', ''],                   # dice otra: error de la fila
        ]})
        self.assertEqual(importacion.fijos, {'macs': {'maquina': 'OFICINAPC042'}})
        nueva, mueve, igual, mal = self.filas(analisis)
        self.assertEqual(nueva.estado, 'nueva')
        self.assertEqual((mueve.estado, self.cambios(mueve)), ('cambia', ['Máquina: srv-web → OFICINAPC042']))
        self.assertEqual(igual.estado, 'existe')
        self.assertEqual(mal.estado, 'error')
        self.assertIn('Máquina: dice «srv-web», y la lista filtrada desde la que se importa pone «OFICINAPC042» '
                      '(valor fijo)', mal.errores[0])
        r = self.abre(importacion.get_absolute_url())
        self.assertContains(r, 'Desde la lista filtrada, en todas sus filas: Máquina: <strong>OFICINAPC042</strong>')
        resultado = self.importa(importacion)
        self.assertEqual((resultado['creadas'], resultado['cambiadas']), (1, 1))
        self.assertEqual(MAC.objects.get(direccion='02:aa:bb:cc:dd:41').maquina, self.d.pc)
        self.assertEqual(MAC.objects.get(direccion='02:aa:bb:cc:dd:02').maquina, self.d.pc)
        self.assertFalse(MAC.objects.filter(direccion='02:aa:bb:cc:dd:42').exists())

    def test_en_solo_altas_lo_que_ya_esta_no_se_mueve(self):
        importacion, analisis = self.sube_desde('macs', self.filtros(), {'MACs': [
            MACS, ['02:aa:bb:cc:dd:02', '', '']]}, cambios=False)
        fila, = self.filas(analisis)
        self.assertEqual(fila.estado, 'existe')
        self.importa(importacion)
        self.assertEqual(MAC.objects.get(direccion='02:aa:bb:cc:dd:02').maquina, self.d.vm)

    def test_un_csv_sin_la_columna(self):
        # la columna que fija la lista no tiene por qué estar en el fichero
        importacion, analisis = self.sube_desde('macs', self.filtros(), csv_='Dirección MAC *\r\n02:aa:bb:cc:dd:43\r\n',
                                                plantilla='macs')
        fila, = self.filas(analisis)
        self.assertEqual(fila.estado, 'nueva')
        self.importa(importacion)
        self.assertEqual(MAC.objects.get(direccion='02:aa:bb:cc:dd:43').maquina, self.d.pc)

    def test_la_huella_cambia_con_lo_fijo(self):
        from . import proceso
        contenido = excel_con({'MACs': [MACS, ['02:aa:bb:cc:dd:44', '', '']]})
        sin = proceso.Analisis(contenido)
        con = proceso.Analisis(contenido, fijos={'macs': {'maquina': 'OFICINAPC042'}})
        otra = proceso.Analisis(contenido, fijos={'macs': {'maquina': 'srv-web'}})
        self.assertEqual(len({sin.huella(), con.huella(), otra.huella()}), 3)


class QueFicheroDesdeUnaListaFiltrada(Fijos):
    """Un CSV tiene que ser de la plantilla de la lista; en un Excel, lo fijo solo va a su hoja."""

    def test_un_csv_de_otra_plantilla_no_se_admite(self):
        r = self.sube_desde('macs', f'maquina={self.d.pc.pk}', csv_='Nombre *\r\nSede sur\r\n', plantilla='sedes',
                            codigo=400)
        self.assertContains(r, 'Desde la lista filtrada, el CSV tiene que ser de su plantilla, «MACs»', status_code=400)
        # tampoco si se reconoce por su nombre
        r = self.sube_desde('macs', f'maquina={self.d.pc.pk}', csv_='Nombre *\r\nSede sur\r\n',
                            nombre='sedes_20261122.csv', codigo=400)
        self.assertContains(r, 'el CSV tiene que ser de su plantilla', status_code=400)
        self.assertContains(r, 'Máquina: OFICINAPC042', status_code=400)      # lo sigue diciendo
        self.assertFalse(Sede.objects.filter(nombre='Sede sur').exists())
        self.assertEqual(Importacion.objects.count(), 0)
        # sin filtros (desde la página Importar), sí
        importacion, analisis = self.sube(csv_='Nombre *\r\nSede sur\r\n', plantilla='sedes')
        self.assertEqual((importacion.fijos, self.filas(analisis)[0].estado), ({}, 'nueva'))

    def test_un_excel_de_dos_hojas(self):
        importacion, analisis = self.sube_desde('macs', f'maquina={self.d.pc.pk}', {
            'MACs': [MACS, ['02:aa:bb:cc:dd:45', '', '']],
            # otra hoja que también tiene máquina: no se le pone nada
            'Accesos': [['Máquina *', 'Tipo de acceso *', 'URL o dirección *'],
                        ['srv-web', 'Web', 'https://srv-web.example.org']],
        })
        mac, = self.filas(analisis, 'MACs')
        acceso, = self.filas(analisis, 'Accesos')
        self.assertEqual((mac.estado, acceso.estado), ('nueva', 'nueva'))
        self.assertEqual([h.fijos for h in analisis.hojas if h.titulo == 'Accesos'], [[]])
        self.importa(importacion)
        self.assertEqual(MAC.objects.get(direccion='02:aa:bb:cc:dd:45').maquina, self.d.pc)
        self.assertEqual(Acceso.objects.get(direccion='https://srv-web.example.org').maquina, self.d.vm)


class VariosValores(Cambios):
    """En «Altas y cambios», la celda de un varios a varios es la lista entera; «(borrar)» los quita."""

    HOJA = ['Nombre *', 'Etiquetas']

    def test_la_lista_entera(self):
        Etiqueta.objects.create(nombre='Planta 2')
        Etiqueta.objects.create(nombre='Renovar')
        importacion, analisis = self.sube({'Sobremesa': [self.HOJA, ['OFICINAPC042', 'Planta 2, Renovar']]})
        fila, = self.filas(analisis)
        self.assertEqual(self.cambios(fila), ['Etiquetas: Informática → Planta 2, Renovar'])
        self.importa(importacion)
        self.assertEqual(sorted(e.nombre for e in self.d.pc.etiquetas.all()), ['Planta 2', 'Renovar'])

    def test_borrar_las_quita_todas(self):
        importacion, analisis = self.sube({'Sobremesa': [self.HOJA, ['OFICINAPC042', '(borrar)']]})
        fila, = self.filas(analisis)
        self.assertEqual(self.cambios(fila), ['Etiquetas: Informática → (vacío)'])
        self.importa(importacion)
        self.assertEqual(list(self.d.pc.etiquetas.all()), [])

    def test_vacia_no_cambia(self):
        _, analisis = self.sube({'Sobremesa': [self.HOJA, ['OFICINAPC042', '']]})
        self.assertEqual(self.filas(analisis)[0].estado, 'existe')


class LaMACSoloAnade(Cambios):
    """La columna MAC de las máquinas es «solo añade»: nunca quita ninguna."""

    HOJA = ['Nombre *', 'MAC']

    def test_una_mac_nueva_se_anade(self):
        importacion, analisis = self.sube({'Sobremesa': [self.HOJA, ['OFICINAPC042', '02-aa-bb-cc-dd-46']]})
        fila, = self.filas(analisis)
        self.assertEqual((fila.estado, self.cambios(fila)),
                         ('cambia', ['MACs: 02:AA:BB:CC:DD:01 → 02:AA:BB:CC:DD:01, 02:AA:BB:CC:DD:46']))
        self.assertEqual(fila.avisos, [])
        antes = type(self.d.pc).objects.get(pk=self.d.pc.pk).modificado
        resultado = self.importa(importacion)
        self.assertEqual(resultado['cambiadas'], 1)
        self.assertEqual(sorted(str(m) for m in self.d.pc.macs.all()), ['02:AA:BB:CC:DD:01', '02:AA:BB:CC:DD:46'])
        self.d.pc.refresh_from_db()
        self.assertEqual(self.d.pc.modificado, antes)        # solo la MAC: la máquina no se vuelve a guardar

    def test_la_que_ya_tiene_no_cambia_nada(self):
        _, analisis = self.sube({'Sobremesa': [self.HOJA, ['OFICINAPC042', '02:AA:BB:CC:DD:01']]})
        self.assertEqual(self.filas(analisis)[0].estado, 'existe')

    def test_borrar_no_vale(self):
        _, analisis = self.sube({'Sobremesa': [self.HOJA, ['OFICINAPC042', '(borrar)']]})
        fila, = self.filas(analisis)
        self.assertEqual(fila.estado, 'error')
        self.assertIn('MACs: «(borrar)» no vale: esta columna solo añade', fila.errores[0])

    def test_la_de_otra_maquina_no_se_mueve(self):
        # por su ID es el PC; la MAC es de srv-web
        from nucleo.ajustes import leidos
        id_pc = f'maquina-{self.d.pc.pk}@{leidos().id_instalacion}'
        _, analisis = self.sube({'Sobremesa': [['ID', *self.HOJA], [id_pc, 'OFICINAPC042', '02:aa:bb:cc:dd:02']]})
        fila, = self.filas(analisis)
        self.assertEqual(fila.estado, 'error')
        self.assertIn('MACs: la MAC 02:AA:BB:CC:DD:02 ya es de srv-web', ' '.join(fila.errores))

    def test_sin_permiso_de_anadir_macs(self):
        usuario = get_user_model().objects.create_user('sin.macs', '', None)
        usuario.user_permissions.add(*Permission.objects.filter(
            codename__in=['add_maquina', 'change_maquina', 'view_maquina']))
        self.client.force_login(usuario)
        _, analisis = self.sube({'Sobremesa': [self.HOJA, ['OFICINAPC042', '02:aa:bb:cc:dd:47']]})
        fila, = self.filas(analisis)
        self.assertEqual((fila.estado, fila.errores), ('error', ['No tienes permiso para añadir MACs.']))


class LicenciasConProveedorYAsignadas(Cambios):
    """La regla de las licencias (ReglaLicencia): el proveedor es un enlace a Proveedor (Regla.proveedor, que lo crea si
    falta) y «Asignada a personas» solo añade (Columna.solo_anade: cambios() y completa())."""
    HOJA = ['Producto *', 'Nº de contrato o referencia', 'Proveedor', 'Asignada a personas']

    def test_completa_solo_anade(self):
        # la que caduca pronto (sin contrato) está asignada a lucia.pruebas (y a una máquina)
        licencia = self.d.licencia_pronto.producto
        importacion, analisis = self.sube({'Licencias': [self.HOJA, [licencia, '', '', 'inigo.ejemplo']]})
        fila, = self.filas(analisis)
        self.assertEqual(self.cambios(fila), ['Asignada a personas: lucia.pruebas → lucia.pruebas, inigo.ejemplo'])
        antes = self.d.licencia_pronto.asignaciones.vigentes().count()
        self.importa(importacion)
        self.assertEqual(sorted(a.contacto.login for a in self.d.licencia_pronto.asignaciones.vigentes().filter(
            contacto__isnull=False)), ['inigo.ejemplo', 'lucia.pruebas'])
        # no ha quitado la de la máquina
        self.assertEqual(self.d.licencia_pronto.asignaciones.vigentes().count(), antes + 1)

    def test_a_quien_ya_la_tiene_no_se_la_vuelve_a_dar(self):
        licencia = self.d.licencia_pronto.producto
        _, analisis = self.sube({'Licencias': [self.HOJA, [licencia, '', '', 'lucia.pruebas']]})
        fila, = self.filas(analisis)
        self.assertEqual((fila.estado, self.cambios(fila)), ('existe', []))

    def test_borrar_no_vale_en_lo_que_solo_anade(self):
        licencia = self.d.licencia_pronto.producto
        _, analisis = self.sube({'Licencias': [self.HOJA, [licencia, '', '', '(borrar)']]})
        fila, = self.filas(analisis)
        self.assertEqual(fila.estado, 'error')
        self.assertIn('Asignada a personas: «(borrar)» no vale: esta columna solo añade', ' '.join(fila.errores))

    def test_proveedor_nuevo(self):
        importacion, analisis = self.sube({'Licencias': [
            self.HOJA,
            ['Suite ofimática E3', 'EXP-2026-0101', 'Acme Distribución', ''],
            ['Suite ofimática E3', 'EXP-2026-0102', 'acme distribución', ''],      # la misma: se crea una vez
            ['Suite ofimática E3', 'EXP-2026-0103', 'soporte ejemplo s.l.', ''],   # ya está (sin mayúsculas)
        ]}, cambios=False)
        una, otra, existe = self.filas(analisis)
        self.assertEqual((una.estado, una.avisos), ('nueva', ['Se creará el proveedor «Acme Distribución».']))
        self.assertEqual(otra.avisos, ['Se creará el proveedor «acme distribución».'])
        self.assertEqual(existe.avisos, [])
        self.importa(importacion)
        acme = Proveedor.objects.get(nombre__iexact='acme distribución')
        self.assertEqual(acme.nombre, 'Acme Distribución')
        self.assertEqual(Proveedor.objects.filter(nombre__iexact='acme distribución').count(), 1)
        self.assertEqual(Licencia.objects.get(contrato='EXP-2026-0103').proveedor.nombre, 'Soporte Ejemplo S.L.')
        self.assertEqual(Licencia.objects.get(contrato='EXP-2026-0101').proveedor, acme)

    def test_proveedor_nuevo_sin_permiso(self):
        usuario = get_user_model().objects.create_user('sin.proveedores', '', None)
        usuario.user_permissions.add(*Permission.objects.filter(
            codename__in=['add_licencia', 'change_licencia', 'view_licencia']))
        self.client.force_login(usuario)
        _, analisis = self.sube({'Licencias': [self.HOJA, ['Suite ofimática E3', 'EXP-1', 'Acme Distribución', ''],
                                               ['Suite ofimática E3', 'EXP-2', 'Soporte Ejemplo S.L.', '']]},
                                cambios=False)
        sin, con = self.filas(analisis)
        self.assertEqual((sin.estado, sin.errores),
                         ('error', ['No tienes permiso para crear el proveedor «Acme Distribución».']))
        self.assertEqual(con.estado, 'nueva')
        usuario.user_permissions.add(Permission.objects.get(codename='add_proveedor', content_type__app_label='nucleo'))
        self.client.force_login(get_user_model().objects.get(pk=usuario.pk))
        _, analisis = self.sube({'Licencias': [self.HOJA, ['Suite ofimática E3', 'EXP-1', 'Acme Distribución', '']]},
                                cambios=False)
        self.assertEqual(self.filas(analisis)[0].estado, 'nueva')

    def test_el_de_la_hoja_proveedores_sin_aviso(self):
        importacion, analisis = self.sube({
            'Proveedores': [['Nombre *', 'Web'], ['Distribuidora Ejémplo', 'https://distribuidora.example.org']],
            'Licencias': [self.HOJA, ['Suite ofimática E3', 'EXP-3', 'distribuidora ejemplo', '']],
        }, cambios=False)
        fila, = self.filas(analisis, 'Licencias')
        self.assertEqual((fila.estado, fila.avisos), ('nueva', []))
        self.importa(importacion)
        proveedor, = Proveedor.objects.filter(nombre__unaccent__iexact='distribuidora ejemplo')
        self.assertEqual(proveedor.web, 'https://distribuidora.example.org')       # el de su hoja, con sus datos
        self.assertEqual(Licencia.objects.get(contrato='EXP-3').proveedor, proveedor)


class FabricanteQueFalta(Cambios):
    """En una plantilla automática (Modelos de equipo), el fabricante que no existe se crea con aviso y permiso."""

    HOJA = ['Fabricante *', 'Modelo *']

    def test_se_crea_con_aviso(self):
        importacion, analisis = self.sube({'Modelos de equipo': [self.HOJA, ['Acme', 'X100'], ['ACME', 'X200'],
                                                                  [self.d.dell.nombre.lower(), 'Portátil 5450']]},
                                           cambios=False)
        x100, x200, latitude = self.filas(analisis)
        self.assertEqual((x100.estado, x100.avisos), ('nueva', ['Se creará el fabricante «Acme».']))
        self.assertEqual((x200.estado, latitude.estado, latitude.avisos), ('nueva', 'nueva', []))
        resultado = self.importa(importacion)
        self.assertEqual((resultado['creadas'], resultado['errores']), (3, 0))
        acme = Fabricante.objects.get(nombre__iexact='acme')
        self.assertEqual(sorted(Modelo.objects.filter(fabricante=acme).values_list('nombre', flat=True)),
                         ['X100', 'X200'])
        self.assertEqual(Fabricante.objects.filter(nombre__iexact='acme').count(), 1)

    def test_sin_permiso_de_crear_fabricantes(self):
        usuario = get_user_model().objects.create_user('sin.fabricantes', '', None)
        usuario.user_permissions.add(*Permission.objects.filter(codename__in=['add_modelo', 'view_modelo']))
        self.client.force_login(usuario)
        _, analisis = self.sube({'Modelos de equipo': [self.HOJA, ['Acme', 'X100']]}, cambios=False)
        fila, = self.filas(analisis)
        self.assertEqual((fila.estado, fila.errores), ('error', ['No tienes permiso para crear el fabricante «Acme».']))

    def test_el_de_la_hoja_fabricantes_sin_aviso(self):
        importacion, analisis = self.sube({'Fabricantes': [['Nombre *'], ['Acme']],
                                           'Modelos de equipo': [self.HOJA, ['acme', 'X100']]}, cambios=False)
        fila, = self.filas(analisis, 'Modelos de equipo')
        self.assertEqual((fila.estado, fila.avisos), ('nueva', []))
        self.importa(importacion)
        self.assertEqual(Modelo.objects.get(nombre='X100').fabricante.nombre, 'Acme')

    def test_en_altas_y_cambios(self):
        importacion, analisis = self.sube({'Modelos de equipo': [['ID', *self.HOJA], [
            self.id_de(self.d.modelo_pc), 'Acme', self.d.modelo_pc.nombre]]})
        fila, = self.filas(analisis)
        self.assertEqual(self.cambios(fila), [f'Fabricante: {self.d.modelo_pc.fabricante} → Acme (se crea al importar)'])
        self.importa(importacion)
        self.d.modelo_pc.refresh_from_db()
        self.assertEqual(self.d.modelo_pc.fabricante.nombre, 'Acme')

    def id_de(self, objeto):
        from nucleo.ajustes import leidos

        from .reglas import texto_id
        return texto_id(objeto, leidos().id_instalacion)


class NombreDelCSV(Cambios):
    """Un CSV exportado (<clave>_<aaaammdd>.csv) se reconoce por su nombre, como el de la plantilla."""

    def test_el_exportado_se_reconoce(self):
        r = self.abre(reverse('maquinas:mac_exportar') + f'?maquina={self.d.pc.pk}&formato=csv')
        nombre = r['Content-Disposition'].split('filename="')[1].rstrip('"')
        self.assertRegex(nombre, r'^macs_\d{8}\.csv$')
        for como in (nombre, nombre.replace('.csv', ' (1).csv'), 'plantilla_macs.csv'):
            with self.subTest(como=como):
                importacion, analisis = self.sube(csv_=r.content.decode('utf-8-sig'), nombre=como)
                self.assertEqual(importacion.plantilla, 'macs')
                self.assertEqual([f.estado for f in self.filas(analisis)], ['existe'])

    def test_un_nombre_que_no_es_de_ninguna(self):
        fichero = SimpleUploadedFile('datos_20261122.csv', 'Nombre *\r\nSede sur\r\n'.encode('utf-8-sig'))
        r = self.client.post(reverse('importacion:subir'), {'fichero': fichero, 'plantilla': ''})
        self.assertContains(r, 'Elige de qué plantilla es el CSV.', status_code=400)
