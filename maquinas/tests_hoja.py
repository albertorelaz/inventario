"""
La hoja única «Máquinas»:
- todas las máquinas en una hoja, con su categoría en una columna (tiene que existir), con las columnas en el orden de
  la especificación; las hojas de antes, una por categoría («Portátil», «Licencias (máquinas)»), se siguen leyendo con
  su categoría puesta (plantillas.HojaAntigua, lectura.por_hoja), y la revisión lo dice;
- cada fila se reconoce por su ID y, si no lo lleva, por su nombre (sin mayúsculas) entre las que no están retiradas:
  el nº de serie no identifica (se puede repetir), y el inventario de otra máquina o de un periférico es un error;
- el nombre de una retirada: si la fila dice Retirada, es esa (con varias, hace falta el ID); si no, una nueva;
- «Alojada en»: una virtual antes que su host, en la misma hoja, en la web y en importa_global;
- desde la lista de una categoría (el menú, ?categoria_nombre=), la Categoría va fija, y un CSV de otra plantilla
  no vale;
- exportar todas las máquinas y volver a importarlas da «Ya está»; lo creado en el mismo libro se completa con la MAC y
  el acceso, que solo añaden.
Por la web, pocas filas; todo inventado (MACs 02:..., example.org).
"""
import io
import tempfile
from pathlib import Path

from django.core.files.uploadedfile import SimpleUploadedFile
from django.core.management import call_command
from django.http import QueryDict
from django.urls import reverse
from openpyxl import load_workbook

from importacion import excel, proceso
from importacion.lectura import por_hoja
from importacion.models import Importacion
from importacion.paginas import fijos_de_la_lista
from importacion.plantillas import por_clave, todas
from importacion.reglas import orden, texto_id
from importacion.tests import excel_con
from importacion.tests_cambios import Cambios
from importacion.valores import clave
from nucleo.models import Ajustes, tal_cual

from .models import MAC, CategoriaMaquina, Maquina
from .tests_claves import periferico

# los títulos de las columnas de la hoja «Máquinas», en su orden
COLUMNAS = ['ID', 'Nombre', 'Física o virtual', 'Categoría', 'Estado', 'Fecha de baja', 'Descripción', 'Responsable',
            'Departamento', 'Criticidad', 'Sistema operativo', 'Clúster', 'Alojada en', 'Sede', 'Ubicación', 'Fabricante',
            'Modelo', 'Nº de serie', 'Nº de inventario', 'IMEI', 'IMEI 2', 'Proveedor', 'Fecha de compra',
            'Fin de garantía', 'CPU', 'Memoria (GB)', 'Disco (GB)', 'Almacenamiento', 'Usuario admin',
            'Entrada en el gestor de contraseñas', 'IP principal', 'MACs', 'Software', 'Acceso', 'Perfil de acceso',
            'Excluir del descubrimiento', 'Etiquetas', 'Comentarios']


def id_de(objeto):
    return texto_id(objeto, Ajustes.actuales().id_instalacion)


class LaPlantilla(Cambios):
    def test_una_sola_hoja_con_sus_columnas(self):
        p = por_clave('maquinas')
        self.assertEqual((p.hoja, p.seccion, p.modelo, p.fijos, p.antes),
                         ('Máquinas', 'Todo el inventario', 'maquinas.Maquina', {}, ('Máquinas sin categoría',)))
        self.assertEqual([c.titulo for c in p.en_fichero], COLUMNAS)
        # la única de su tabla: la de todas las listas de máquinas
        self.assertEqual([x.clave for x in todas() if x.modelo == 'maquinas.Maquina'], ['maquinas'])
        columnas = {c.titulo: c for c in p.en_fichero}
        self.assertEqual(columnas['Categoría'].lista, 'objetos:maquinas.CategoriaMaquina')
        self.assertIn('Versión (firmware)', columnas['Sistema operativo'].alias)
        self.assertIn('IP', columnas['IP principal'].alias)
        self.assertEqual(set(columnas['Acceso'].alias), {'URL de la aplicación', 'URL de gestión'})
        self.assertTrue(columnas['Acceso'].solo_anade and columnas['MACs'].solo_anade)
        # lo que solo sale al exportar
        self.assertEqual([t for t, _ in Maquina.SOLO_EXPORTACION], ['Tipo de categoría', 'Visto por última vez',
                                                                     'Origen del alta'])

    def test_la_lista_de_alojada_en(self):
        # las físicas sin retirar de una categoría de tipo Servidor (no las que se llaman «Hipervisor»)
        nas = Maquina.objects.create(nombre='nas-01', categoria=CategoriaMaquina.objects.get(nombre='NAS'))
        servidor = Maquina.objects.create(nombre='srv-fisico', categoria=self.d.categorias['Servidor'])
        Maquina.objects.create(nombre='srv-viejo', categoria=self.d.categorias['Servidor'], estado='retirada')
        lista = excel.listas()['host']
        self.assertIn(self.d.esxi.nombre, lista)
        self.assertIn(servidor.nombre, lista)
        self.assertNotIn(nas.nombre, lista)
        self.assertNotIn('srv-viejo', lista)
        self.assertNotIn(self.d.vm.nombre, lista)                   # una virtual
        self.assertNotIn(self.d.pc.nombre, lista)                   # de usuario

    def test_el_orden_de_las_hojas(self):
        claves = orden()
        self.assertLess(claves.index('segmentos'), claves.index('maquinas'))
        self.assertLess(claves.index('maquinas'), claves.index('direcciones-ip'))
        self.assertLess(claves.index('maquinas'), claves.index('accesos'))


class HojasDeAntes(Cambios):
    def test_una_por_categoria_con_su_categoria(self):
        CategoriaMaquina.objects.create(nombre='Licencias', tipo='servidor')     # como otra hoja: «(máquinas)»
        hojas = {h.nombre: h.fijos for h in por_clave('maquinas').antiguas}
        self.assertEqual(hojas['Portátil'], {'categoria': 'Portátil'})
        self.assertEqual(hojas['Licencias (máquinas)'], {'categoria': 'Licencias'})
        leidas = por_hoja(todas())
        self.assertEqual((leidas[clave('Portátil')].clave, leidas[clave('Portátil')].fijos),
                         ('maquinas', {'categoria': 'Portátil'}))
        self.assertEqual(leidas[clave('Licencias')].clave, 'licencias')           # el nombre de hoy gana
        importacion, analisis = self.sube({'Portátil': [['Nombre *'], ['PORTATIL-ANTES']],
                                           'Licencias (máquinas)': [['Nombre *'], ['SRV-LICENCIAS']]}, cambios=False)
        self.assertEqual([(h.titulo, [f.estado for f in h.filas]) for h in analisis.hojas],
                         [('Portátil', ['nueva']), ('Licencias (máquinas)', ['nueva'])])
        # la revisión lo dice
        self.assertContains(self.abre(importacion.get_absolute_url()),
                            'Hoja con el nombre de antes: se lee como «Máquinas», con Categoría «Portátil».')
        self.importa(importacion)
        self.assertEqual(Maquina.objects.get(nombre='PORTATIL-ANTES').categoria.nombre, 'Portátil')
        self.assertEqual(Maquina.objects.get(nombre='SRV-LICENCIAS').categoria.nombre, 'Licencias')

    def test_su_categoria_cambia_la_que_ya_esta_y_otra_es_un_error(self):
        importacion, analisis = self.sube({'Portátil': [['Nombre *', 'Categoría'], [self.d.pc.nombre, ''],
                                                        ['PC-OTRA-CAT', 'Sobremesa']]})
        pc, otra = self.filas(analisis)
        self.assertEqual((pc.estado, self.cambios(pc)), ('cambia', ['Categoría: Sobremesa → Portátil']))
        self.assertEqual(otra.estado, 'error')
        self.assertIn('Categoría: dice «Sobremesa», y la hoja «Portátil» es de las máquinas de la categoría '
                      '«Portátil»: déjala vacía o pon «Portátil».', otra.errores)

    def test_la_categoria_tiene_que_existir(self):
        _, analisis = self.sube({'Máquinas': [['Nombre *', 'Categoría'], ['PC-SIN-CAT', 'Inventada'],
                                              ['PC-PORTATIL', 'portatil']]}, cambios=False)
        mala, buena = self.filas(analisis)
        self.assertEqual(mala.errores, ['Categoría: no existe la categoría «Inventada» (Catálogos → Categorías de '
                                        'máquina)'])
        self.assertEqual((buena.estado, buena.datos['objeto'].categoria.nombre), ('nueva', 'Portátil'))


class ComoSeReconoce(Cambios):
    def test_por_su_id_y_despues_por_su_nombre(self):
        _, analisis = self.sube({'Máquinas': [['ID', 'Nombre *'], [id_de(self.d.pc), 'PC-RENOMBRADO'],
                                              ['', self.d.esxi.nombre.upper()]]})
        renombrado, por_nombre = self.filas(analisis)
        self.assertEqual((renombrado.estado, renombrado.existente, renombrado.por), ('cambia', self.d.pc, 'el mismo ID'))
        self.assertEqual(self.cambios(renombrado), [f'Nombre: {self.d.pc.nombre} → PC-RENOMBRADO'])
        self.assertEqual((por_nombre.existente, por_nombre.por), (self.d.esxi, 'el mismo nombre'))

    def test_ni_el_numero_de_serie_ni_la_mac_dicen_cual_es(self):
        MAC.objects.create(direccion='02:00:00:00:51:01', maquina=self.d.pc)
        _, analisis = self.sube({'Máquinas': [['Nombre *', 'Nº de serie', 'MAC'],
                                              ['SRV-MISMA-SERIE', self.d.esxi.num_serie, ''],
                                              ['PC-MISMA-MAC', '', '02-00-00-00-51-01']]}, cambios=False)
        serie, mac = self.filas(analisis)
        # no es la misma: dos equipos físicos no pueden tener el mismo nº de serie
        self.assertEqual((serie.estado, serie.errores), ('error', [
            f'Nº de serie: Ese nº de serie es de la máquina «{self.d.esxi}»: si es el mismo equipo, cambia esa en vez '
            'de dar de alta otra.']))
        self.assertEqual(mac.estado, 'error')
        self.assertIn(f'MACs: la MAC 02:00:00:00:51:01 ya es de {self.d.pc.nombre}: muévela desde su ficha o desde la '
                      'lista de MACs', mac.errores)

    def test_el_inventario_de_otra_o_de_un_periferico(self):
        monitor = periferico(num_inventario='INV-HOJA-1')
        _, analisis = self.sube({'Máquinas': [['Nombre *', 'Nº de inventario'],
                                              ['PC-INV-1', self.d.pc.num_inventario.lower()],
                                              ['PC-INV-2', 'inv-hoja-1']]}, cambios=False)
        de_otra, de_periferico = self.filas(analisis)
        self.assertEqual((de_otra.estado, de_periferico.estado), ('error', 'error'))
        self.assertIn(f'Nº de inventario: Ese nº de inventario es de la máquina «{self.d.pc}».', de_otra.errores)
        self.assertIn(f'Nº de inventario: Ese nº de inventario es del periférico «{monitor}».', de_periferico.errores)

    def test_el_nombre_de_una_retirada(self):
        vieja = Maquina.objects.create(nombre='PC-VIEJO', estado='retirada')
        _, analisis = self.sube({'Máquinas': [['Nombre *', 'Estado', 'Comentarios'], ['pc-viejo', 'Retirada', 'Se tiró'],
                                              ['PC-VIEJO', '', 'Otra con su nombre']]})
        retirada, nueva = self.filas(analisis)
        self.assertEqual((retirada.estado, retirada.existente, retirada.por),
                         ('cambia', vieja, 'el mismo nombre (retirada)'))
        self.assertEqual(nueva.estado, 'nueva')
        self.assertIn('Ya hay una máquina retirada que se llama «PC-VIEJO»: se da de alta otra (el nombre de una '
                      'retirada se puede volver a usar).', nueva.avisos)
        # con dos retiradas que se llaman así, hace falta su ID
        Maquina.objects.create(nombre='pc-viejo', estado='retirada')
        _, analisis = self.sube({'Máquinas': [['Nombre *', 'Estado'], ['PC-VIEJO', 'Retirada']]})
        fila, = self.filas(analisis)
        self.assertEqual(fila.estado, 'error')
        self.assertTrue(any('tiene que llevar su ID' in e for e in fila.errores), fila.errores)
        _, analisis = self.sube({'Máquinas': [['ID', 'Nombre *', 'Estado'], [id_de(vieja), 'PC-VIEJO', 'Retirada']]})
        self.assertEqual(self.filas(analisis)[0].existente, vieja)


class AlojadaEn(Cambios):
    VIRTUAL_ANTES = [['Nombre *', 'Física o virtual', 'Categoría', 'Alojada en'],
                     ['VM-ANTES', 'Virtual', 'Servidor', 'HV-DESPUES'],
                     ['HV-DESPUES', 'Física', 'Hipervisor', '']]

    def test_una_virtual_antes_que_su_host_en_la_web(self):
        importacion, analisis = self.sube({'Máquinas': self.VIRTUAL_ANTES}, cambios=False)
        self.assertEqual([(f.estado, f.errores) for f in self.filas(analisis)], [('nueva', []), ('nueva', [])])
        self.assertEqual(self.importa(importacion)['errores'], 0)
        vm = Maquina.objects.get(nombre='VM-ANTES')
        self.assertEqual((vm.tipo, vm.host), ('virtual', Maquina.objects.get(nombre='HV-DESPUES')))

    def test_una_virtual_antes_que_su_host_en_importa_global(self):
        analisis = proceso.Analisis(excel_con({'Máquinas': self.VIRTUAL_ANTES}), grande=True)
        analisis.sin_errores()
        self.assertEqual(Maquina.objects.get(nombre='VM-ANTES').host, Maquina.objects.get(nombre='HV-DESPUES'))

    def test_solo_en_un_equipo_fisico_de_tipo_servidor(self):
        _, analisis = self.sube({'Máquinas': [['Nombre *', 'Física o virtual', 'Alojada en'],
                                              ['VM-EN-UN-PC', 'Virtual', self.d.pc.nombre],
                                              ['VM-EN-UNA-VM', 'Virtual', self.d.vm.nombre],
                                              ['VM-EN-NADA', 'Virtual', 'NO-ESTA'],
                                              ['VM-EN-ESXI', 'Virtual', self.d.esxi.nombre.lower()]]}, cambios=False)
        pc, vm, nada, esxi = self.filas(analisis)
        for fila in (pc, vm, nada):
            self.assertEqual(fila.estado, 'error')
            self.assertTrue(any(e.startswith('Alojada en: ') for e in fila.errores), fila.errores)
        self.assertEqual((esxi.estado, esxi.datos['host']), ('nueva', self.d.esxi))

    def test_no_en_una_fisica_de_la_hoja_que_no_es_de_tipo_servidor(self):
        # la física de la misma hoja (antes o después de la virtual) tiene que ser de una categoría de tipo Servidor,
        # como en el formulario: un portátil no aloja máquinas virtuales
        for filas in ([['VM-X', 'Virtual', 'Servidor', 'PORT-X'], ['PORT-X', 'Física', 'Portátil', '']],
                      [['PORT-X', 'Física', 'Portátil', ''], ['VM-X', 'Virtual', 'Servidor', 'PORT-X']]):
            with self.subTest(primero=filas[0][0]):
                _, analisis = self.sube({'Máquinas': [['Nombre *', 'Física o virtual', 'Categoría', 'Alojada en'],
                                                      *filas]}, cambios=False)
                vm = next(f for f in self.filas(analisis) if f.texto == 'VM-X')
                self.assertEqual(vm.estado, 'error')
                self.assertTrue(any(e.startswith('Alojada en: ') for e in vm.errores), vm.errores)
        # una de tipo Servidor de la misma hoja, sí
        importacion, analisis = self.sube({'Máquinas': [['Nombre *', 'Física o virtual', 'Categoría', 'Alojada en'],
                                                        ['VM-Y', 'Virtual', 'Servidor', 'SRV-Y'],
                                                        ['SRV-Y', 'Física', 'Servidor', '']]}, cambios=False)
        self.assertEqual([(f.estado, f.errores) for f in self.filas(analisis)], [('nueva', []), ('nueva', [])])
        self.importa(importacion)
        self.assertEqual(Maquina.objects.get(nombre='VM-Y').host, Maquina.objects.get(nombre='SRV-Y'))

    def test_en_importa_global_tambien_lo_que_ya_estaba(self):
        # una virtual alojada en una virtual, o en una retirada (con «(retirada)», la retirada)
        retirado = Maquina.objects.create(nombre='HV-RETIRADO', estado='retirada')
        with tal_cual():            # como importa_global: lo que ya estaba entra tal cual
            analisis = proceso.Analisis(excel_con({'Máquinas': [
                ['Nombre *', 'Física o virtual', 'Alojada en'],
                ['VM-EN-VM', 'Virtual', self.d.vm.nombre], ['VM-EN-RETIRADO', 'Virtual', 'HV-RETIRADO (retirada)']]}),
                grande=True)
        analisis.sin_errores()
        self.assertEqual(Maquina.objects.get(nombre='VM-EN-VM').host, self.d.vm)
        self.assertEqual(Maquina.objects.get(nombre='VM-EN-RETIRADO').host, retirado)


class DesdeLaListaDeUnaCategoria(Cambios):
    FILTROS = 'categoria_nombre=Port%C3%A1til'

    def test_la_categoria_va_fija(self):
        p = por_clave('maquinas')
        self.assertEqual(fijos_de_la_lista(p, QueryDict(self.FILTROS)), {'categoria': 'Portátil'})
        self.assertEqual(fijos_de_la_lista(p, QueryDict('categoria_nombre=Inventada')), {})
        # el botón Importar de la lista lleva el filtro
        r = self.abre(reverse('maquinas:maquina_lista') + '?' + self.FILTROS)
        self.assertEqual(r.context['importar'].clave, 'maquinas')
        self.assertIn('categoria_nombre=Port%C3%A1til', r.context['url_subir'])
        # también en las que ya están, y la revisión lo enseña
        contenido = excel_con({'Máquinas': [['Nombre *'], [self.d.pc.nombre], ['PORTATIL-NUEVO']],
                               'Sedes': [['Nombre *'], ['Sede central']]})
        r = self.client.post(reverse('importacion:subir'), {
            'fichero': SimpleUploadedFile('lista.xlsx', contenido), 'cambios': 'on', 'desde': 'maquinas',
            'filtros': self.FILTROS})
        importacion = Importacion.objects.order_by('-pk').first()
        pagina = self.abre(r['Location'])
        maquinas = next(h for h in pagina.context['analisis'].hojas if h.titulo == 'Máquinas')
        pc, nuevo = maquinas.filas
        self.assertEqual(self.cambios(pc), ['Categoría: Sobremesa → Portátil'])
        self.assertEqual(nuevo.estado, 'nueva')
        self.assertContains(pagina, 'Desde la lista filtrada, en todas sus filas: Categoría: <strong>Portátil</strong>')
        # en otra hoja del Excel, nada
        sedes = next(h for h in pagina.context['analisis'].hojas if h.titulo == 'Sedes')
        self.assertEqual(sedes.fijos, [])
        self.importa(importacion)
        self.assertEqual(Maquina.objects.get(nombre='PORTATIL-NUEVO').categoria.nombre, 'Portátil')

    def test_un_csv_tiene_que_ser_de_su_plantilla(self):
        r = self.client.post(reverse('importacion:subir'), {
            'fichero': SimpleUploadedFile('sedes.csv', 'Nombre *\r\nSede X\r\n'.encode('utf-8-sig')),
            'plantilla': 'sedes', 'desde': 'maquinas', 'filtros': self.FILTROS})
        self.assertEqual(r.status_code, 400)
        self.assertIn('Desde la lista filtrada, el CSV tiene que ser de su plantilla', r.context['formulario'].errors['plantilla'][0])


class ExportarYVolver(Cambios):
    def test_todas_las_maquinas_vuelven_como_ya_estan(self):
        Maquina.objects.create(nombre='PC-RETIRADO-HOJA', estado='retirada', categoria=self.d.categorias['Portátil'])
        r = self.abre(reverse('maquinas:maquina_exportar') + '?estado=todas&formato=xlsx')
        self.assertTrue(r['Content-Disposition'].startswith('attachment; filename="maquinas_'))
        for cambios in (False, True):
            with self.subTest(cambios=cambios):
                datos = {'fichero': SimpleUploadedFile('todas.xlsx', r.content)}
                if cambios:
                    datos['cambios'] = 'on'
                analisis = self.abre(self.client.post(reverse('importacion:subir'), datos)['Location']).context['analisis']
                filas = self.filas(analisis, 'Máquinas')
                self.assertEqual(len(filas), Maquina.objects.count())
                self.assertEqual([(f.texto, f.estado, f.errores) for f in filas if f.estado != 'existe'], [])

    def test_la_lista_de_una_sede_vuelve_como_ya_esta(self):
        # el filtro Sede es el de la sede calculada: una virtual sin sede propia sale en la de su anfitrión, pero al
        # volver a importar la lista filtrada no se le pone esa sede en la suya (NO_FIJAN)
        Maquina.objects.filter(pk=self.d.vm.pk).update(sede=None)
        filtros = f'sede={self.d.sede.pk}'
        p = por_clave('maquinas')
        self.assertEqual(fijos_de_la_lista(p, QueryDict(filtros)), {})
        r = self.abre(reverse('maquinas:maquina_exportar') + f'?{filtros}&formato=xlsx')
        r = self.client.post(reverse('importacion:subir'), {
            'fichero': SimpleUploadedFile('sede.xlsx', r.content), 'cambios': 'on', 'desde': 'maquinas',
            'filtros': filtros})
        analisis = self.abre(r['Location']).context['analisis']
        hoja = next(h for h in analisis.hojas if h.titulo == 'Máquinas')
        self.assertEqual(hoja.fijos, [])
        self.assertIn(self.d.vm.nombre, [f.texto for f in hoja.filas])
        self.assertEqual([(f.texto, f.estado, self.cambios(f)) for f in hoja.filas if f.estado != 'existe'], [])
        self.d.vm.refresh_from_db()
        self.assertIsNone(self.d.vm.sede_id)

    def test_el_global_en_orden(self):
        # el host antes que sus virtuales, en la hoja «Máquinas»
        with tempfile.TemporaryDirectory() as carpeta:
            ruta = str(Path(carpeta) / 'todo.xlsx')
            call_command('exporta_global', ruta, stdout=io.StringIO())
            hoja = load_workbook(ruta, read_only=True)['Máquinas']
            filas = list(hoja.iter_rows(values_only=True))
        cabecera = [str(c).rstrip(' *') for c in filas[0]]
        nombres = [f[cabecera.index('Nombre')] for f in filas[1:]]
        self.assertLess(nombres.index(self.d.esxi.nombre), nombres.index(self.d.vm.nombre))
        self.assertEqual(sorted(nombres), sorted(Maquina.objects.values_list('nombre', flat=True)))


class LoCreadoEnElMismoLibro(Cambios):
    def test_completa_la_mac_y_el_acceso(self):
        importacion, analisis = self.sube({
            'Máquinas': [['Nombre *', 'Categoría'], ['SRV-COMPLETO', 'Servidor']],
            'Servidor': [['Nombre *', 'MAC', 'URL de la aplicación'],
                         ['srv-completo', '02-00-00-00-52-01', 'https://completo.example.org']]}, cambios=False)
        nueva, = self.filas(analisis, 'Máquinas')
        completa, = self.filas(analisis, 'Servidor')
        self.assertEqual((nueva.estado, completa.estado), ('nueva', 'completa'))
        self.assertEqual(self.cambios(completa), ['MACs: (vacío) → 02:00:00:00:52:01',
                                                  'Acceso: (vacío) → https://completo.example.org'])
        self.importa(importacion)
        m = Maquina.objects.get(nombre='SRV-COMPLETO')
        self.assertEqual([str(x) for x in m.macs.all()], ['02:00:00:00:52:01'])
        self.assertEqual(list(m.accesos.values_list('tipo', 'direccion')), [('web', 'https://completo.example.org')])

    def test_el_acceso_solo_anade_en_lo_que_ya_esta(self):
        importacion, analisis = self.sube({'Máquinas': [['Nombre *', 'Acceso'],
                                                        [self.d.esxi.nombre, 'https://10.20.0.5']]})
        fila, = self.filas(analisis)
        self.assertEqual((fila.estado, self.cambios(fila)), ('cambia', ['Acceso: (vacío) → https://10.20.0.5']))
        self.importa(importacion)
        self.assertEqual(list(self.d.esxi.accesos.values_list('direccion', flat=True)), ['https://10.20.0.5'])
        # otra vez: ya lo tiene; y «(borrar)» no vale (se quita en su ficha)
        _, analisis = self.sube({'Máquinas': [['Nombre *', 'Acceso'], [self.d.esxi.nombre, 'https://10.20.0.5']]})
        self.assertEqual(self.filas(analisis)[0].estado, 'existe')
        _, analisis = self.sube({'Máquinas': [['Nombre *', 'Acceso'], [self.d.esxi.nombre, '(borrar)']]})
        self.assertEqual(self.filas(analisis)[0].estado, 'error')


class CategoriasConSuTipo(Cambios):
    """2.10: las categorías se clasifican por su tipo en «Altas y cambios»."""

    def test_cambiar_el_tipo_de_las_que_ya_estan(self):
        CategoriaMaquina.objects.create(nombre='Quiosco', tipo='usuario')
        importacion, analisis = self.sube(csv_='Categoría *;Tipo *\r\nquiosco;Dispositivo\r\nSobremesa;De usuario\r\n',
                                          plantilla='categorias-de-maquina')
        quiosco, sobremesa = self.filas(analisis)
        self.assertEqual((quiosco.estado, sobremesa.estado), ('cambia', 'existe'))
        self.assertIn('Tipo: De usuario → Dispositivo', self.cambios(quiosco))
        self.importa(importacion)
        self.assertEqual(CategoriaMaquina.objects.get(nombre__iexact='quiosco').tipo, 'dispositivo')


class CamposDeCadaCategoria(Cambios):
    """Los campos personalizados de una categoría en la hoja única: la cabecera nunca
    los marca como obligatorios (lo son en las filas de su categoría); un valor en una fila de otra categoría es un
    error de esa celda, salvo en importa_global, donde entra tal cual."""

    def setUp(self):
        super().setUp()
        from nucleo.models import CampoPersonalizado
        self.funda = CampoPersonalizado.objects.create(tabla='maquinas.Maquina', nombre='Nº de la funda',
                                                       categoria=self.d.categorias['Portátil'], obligatorio=True)
        self.portatil = Maquina.objects.create(nombre='PORTATIL-FUNDA', categoria=self.d.categorias['Portátil'],
                                               campos_extra={self.funda.clave: 'F-1'})

    def test_la_cabecera_no_la_marca_obligatoria(self):
        columna = next(c for c in por_clave('maquinas').en_fichero if c.campo == self.funda.nombre_campo)
        self.assertEqual(columna.titulo, 'Nº de la funda')
        self.assertFalse(columna.obligatoria)

    def test_obligatorio_solo_en_las_filas_de_su_categoria(self):
        importacion, analisis = self.sube({'Máquinas': [
            ['Nombre *', 'Categoría', 'Nº de la funda'],
            ['PORTATIL-NUEVO-13', 'Portátil', 'F-2'],
            ['PORTATIL-SIN-FUNDA', 'Portátil', ''],
            ['SOBREMESA-NUEVO-13', 'Sobremesa', ''],
            ['SOBREMESA-CON-FUNDA', 'Sobremesa', 'F-3'],
            [self.portatil.nombre, 'Portátil', '']]})
        con, sin, sobremesa, otra, ya = self.filas(analisis)
        self.assertEqual([f.estado for f in (con, sin, sobremesa, otra, ya)], ['nueva', 'error', 'nueva', 'error',
                                                                               'existe'])
        self.assertTrue(any(e.startswith('Nº de la funda: falta') for e in sin.errores))
        self.assertIn('Nº de la funda: solo es de los de categoría «Portátil»', otra.errores)
        self.importa(importacion)
        self.assertEqual(Maquina.objects.get(nombre='PORTATIL-NUEVO-13').campos_extra, {self.funda.clave: 'F-2'})

    def test_en_importa_global_entra_tal_cual(self):
        analisis = proceso.Analisis(excel_con({'Máquinas': [['Nombre *', 'Categoría', 'Nº de la funda'],
                                                            ['SOBREMESA-GLOBAL', 'Sobremesa', 'F-4']]}), grande=True)
        analisis.sin_errores()
        self.assertEqual(Maquina.objects.get(nombre='SOBREMESA-GLOBAL').campos_extra, {self.funda.clave: 'F-4'})


class LaGuia(Cambios):
    def test_la_hoja_en_la_guia(self):
        from django.conf import settings
        guia = (Path(settings.BASE_DIR) / 'docs' / 'guia' / 'importar-y-exportar.md').read_text(encoding='utf-8')
        for frase in ('### La hoja «Máquinas»', 'Las hojas de antes, una por categoría', 'solo añaden',
                      'Ni la MAC ni el nº de serie ni el de inventario dicen qué máquina es'):
            self.assertIn(frase, guia)
