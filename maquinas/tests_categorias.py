"""
Las categorías de máquina:
- «Se presta», que nunca queda vacía: la de su tipo si no se dice, en la web (la casilla cambia con el tipo), en la
  base y al importar (celda vacía, escrita y en «Altas y cambios»); en la tabla, el filtro y la ficha;
- el nombre, único sin mayúsculas ni tildes (error en la web, «Ya está» al importar) y de hasta 100 caracteres, con
  lo que no cabe en el nombre de una hoja de Excel: la plantilla de su hoja no se rompe;
- el icono: las virtuales, siempre el de máquina virtual; las físicas, el suyo o el de su tipo (sin mirar el nombre);
  el logo de la plataforma en toda física con clúster; ninguna máquina de los datos de ejemplo cambia de icono;
- es_de_red, por el icono (conexiones/equipos.py); la categoría Móvil; el buscador de iconos del formulario;
- la migración 0007, desde 0006 con categorías como las dejaba crear la web, hacia delante, atrás y otra vez.
Todo inventado.
"""
import io

from django.apps import apps
from django.core.exceptions import ValidationError
from django.core.management import call_command
from django.db import IntegrityError, transaction
from django.test import TestCase
from django.urls import reverse
from openpyxl import load_workbook

from conexiones.equipos import categoria_de_red
from importacion.plantillas import por_clave
from importacion.tests import excel_con
from importacion.tests_cambios import Cambios
from nucleo import iconos
from nucleo.ficha import url_de
from nucleo.historial import eventos
from nucleo.menu import secciones
from nucleo.pruebas import PruebaWeb

from .models import CategoriaMaquina, Cluster, Maquina
from .pruebas import DesdeLaMigracion

PLANTILLA = 'categorias-de-maquina'
CABECERA = 'Categoría *;Tipo *;Se presta\r\n'


def errores(objeto):
    try:
        objeto.full_clean()
    except ValidationError as e:
        return e.message_dict
    return {}


class SePresta(Cambios):
    def test_si_no_se_dice_la_de_su_tipo(self):
        for tipo, esperado in (('usuario', True), ('servidor', False), ('red', False), ('dispositivo', False)):
            with self.subTest(tipo):
                c = CategoriaMaquina.objects.create(nombre=f'Nueva de {tipo}', tipo=tipo)
                self.assertIs(CategoriaMaquina.objects.get(pk=c.pk).se_presta, esperado)
        # lo dicho se respeta; y vacía otra vez, la de su tipo, aunque solo se guarden otros campos
        c = CategoriaMaquina.objects.create(nombre='Portátil de guardia', tipo='usuario', se_presta=False)
        self.assertIs(CategoriaMaquina.objects.get(pk=c.pk).se_presta, False)
        c.se_presta = None
        c.save(update_fields=['descripcion'])
        self.assertIs(CategoriaMaquina.objects.get(pk=c.pk).se_presta, True)
        servidor = CategoriaMaquina.objects.get(nombre='Servidor')
        servidor.se_presta = True
        servidor.save()
        self.assertIs(CategoriaMaquina.objects.get(nombre='Servidor').se_presta, True)

    def test_en_el_formulario_cambia_con_el_tipo(self):
        r = self.abre(url_de(CategoriaMaquina, 'nuevo'))
        formulario = r.context['form']
        self.assertIs(formulario['se_presta'].value(), False)                  # sin tipo aún
        vista = reverse('maquinas:categoriamaquina_se_presta')
        atributos = formulario['tipo'].field.widget.attrs
        self.assertEqual({k: atributos.get(k) for k in ('hx-get', 'hx-trigger', 'hx-target', 'hx-swap')},
                         {'hx-get': vista, 'hx-trigger': 'change', 'hx-target': '#id_se_presta', 'hx-swap': 'outerHTML'})
        self.assertContains(r, f'hx-get="{vista}"')
        self.assertIs(self.abre(url_de(CategoriaMaquina, 'nuevo') + '?tipo=usuario').context['form']['se_presta'].value(),
                      True)
        # lo que devuelve la vista: la casilla, marcada según el tipo
        r = self.abre(f'{vista}?tipo=usuario')
        self.assertContains(r, 'id="id_se_presta"')
        self.assertContains(r, 'checked')
        self.assertNotContains(self.abre(f'{vista}?tipo=servidor'), 'checked')
        # al editar, la que tiene
        servidor = CategoriaMaquina.objects.get(nombre='Servidor')
        servidor.se_presta = True
        servidor.save()
        self.assertIs(self.abre(url_de(CategoriaMaquina, 'editar', servidor.pk)).context['form']['se_presta'].value(),
                      True)
        # lo que se envía: la casilla sin marcar es No, aunque sea de usuario
        r = self.client.post(url_de(CategoriaMaquina, 'nuevo'), {'nombre': 'Quiosco', 'tipo': 'usuario'})
        self.assertEqual(r.status_code, 302)
        self.assertIs(CategoriaMaquina.objects.get(nombre='Quiosco').se_presta, False)
        r = self.client.post(url_de(CategoriaMaquina, 'nuevo'), {'nombre': 'Consola', 'tipo': 'dispositivo',
                                                                 'se_presta': 'on'})
        self.assertIs(CategoriaMaquina.objects.get(nombre='Consola').se_presta, True)
        # quien solo ve el inventario también la pide (y quien no tiene grupo, no: nucleo/tests_seguridad.py)
        self.client.force_login(self.usuario_con_grupo('Solo lectura'))
        self.abre(f'{vista}?tipo=usuario')

    def test_con_el_prefijo_de_la_ventana(self):
        # en la ventana de crear al vuelo (nucleo/crear.py) los campos llevan «ventana-» delante; el que vuelve, también
        r = self.abre(reverse('maquinas:categoriamaquina_se_presta') + '?prefijo=ventana&ventana-tipo=usuario')
        self.assertContains(r, 'id="id_ventana-se_presta"')
        self.assertContains(r, 'checked')

    def test_al_importar(self):
        importacion, analisis = self.sube(csv_=CABECERA + 'Quiosco;De usuario;\r\nConsola;Dispositivo;\r\n'
                                          'Préstamo de servidores;Servidor;Sí\r\nTableta fija;De usuario;No\r\n',
                                          plantilla=PLANTILLA, cambios=False)
        self.assertEqual([f.estado for f in self.filas(analisis)], ['nueva'] * 4)
        self.importa(importacion)
        self.assertEqual(dict(CategoriaMaquina.objects.filter(
            nombre__in=['Quiosco', 'Consola', 'Préstamo de servidores', 'Tableta fija']).values_list('nombre', 'se_presta')),
            {'Quiosco': True, 'Consola': False, 'Préstamo de servidores': True, 'Tableta fija': False})
        # su columna dice qué pasa si está vacía
        columna = next(c for c in por_clave(PLANTILLA).columnas if c.campo == 'se_presta')
        self.assertEqual(columna.titulo, 'Se presta')
        self.assertIn('Vacía: la de su tipo', columna.ayuda)

    def test_en_altas_y_cambios_la_celda_vacia_no_la_cambia(self):
        servidor = CategoriaMaquina.objects.get(nombre='Servidor')
        servidor.se_presta = True
        servidor.save()
        importacion, analisis = self.sube(csv_=CABECERA + 'Servidor;Servidor;\r\nSobremesa;De usuario;No\r\n',
                                          plantilla=PLANTILLA)
        servidor_fila, sobremesa = self.filas(analisis)
        self.assertEqual((servidor_fila.estado, sobremesa.estado), ('existe', 'cambia'))
        self.assertEqual(self.cambios(sobremesa), ['Se presta: Sí → No'])
        self.importa(importacion)
        self.assertIs(CategoriaMaquina.objects.get(nombre='Servidor').se_presta, True)
        self.assertIs(CategoriaMaquina.objects.get(nombre='Sobremesa').se_presta, False)

    def test_tabla_filtro_y_ficha(self):
        lista = url_de(CategoriaMaquina, 'lista')
        r = self.abre(lista + '?se_presta=true')
        nombres = {c.nombre for c in r.context['table'].data}
        self.assertIn('Portátil', nombres)
        self.assertNotIn('Servidor', nombres)
        self.assertEqual(nombres, set(CategoriaMaquina.objects.filter(se_presta=True).values_list('nombre', flat=True)))
        self.assertIn('se_presta', [c.name for c in r.context['table'].columns])
        r = self.abre(CategoriaMaquina.objects.get(nombre='Portátil').get_absolute_url())
        fila = next(f for f in r.context['campos'] if f['campo'] == 'se_presta')
        self.assertEqual((fila['etiqueta'], fila['valor']), ('Se presta', 'Sí'))


class NombreSinMayusculasNiTildes(Cambios):
    def test_en_la_web(self):
        for nombre in ('portatil', ' PORTÁTIL ', 'PortAtil'):
            with self.subTest(nombre):
                r = self.client.post(url_de(CategoriaMaquina, 'nuevo'), {'nombre': nombre, 'tipo': 'usuario'})
                self.assertEqual(r.status_code, 200)
                self.assertEqual(r.context['form'].errors['nombre'],
                                 ['Ya está la categoría «Portátil» (las mayúsculas y las tildes no cuentan).'])
        # cambiar las mayúsculas de la suya, sí
        portatil = CategoriaMaquina.objects.get(nombre='Portátil')
        r = self.client.post(url_de(CategoriaMaquina, 'editar', portatil.pk), {'nombre': 'PORTÁTIL', 'tipo': 'usuario',
                                                                               'se_presta': 'on'})
        self.assertEqual(r.status_code, 302)
        self.assertEqual(CategoriaMaquina.objects.get(pk=portatil.pk).nombre, 'PORTÁTIL')

    def test_la_base_no_deja_otras_mayusculas(self):
        with self.assertRaises(IntegrityError), transaction.atomic():
            CategoriaMaquina.objects.create(nombre='sobremesa', tipo='usuario')

    def test_al_importar_ya_esta(self):
        importacion, analisis = self.sube(csv_=CABECERA + 'portatil;De usuario;\r\nCAMARA IP;Dispositivo;\r\n'
                                          'Quiosco;De usuario;\r\nquiosco;De usuario;\r\n',
                                          plantilla=PLANTILLA, cambios=False)
        filas = self.filas(analisis)
        self.assertEqual([f.estado for f in filas], ['existe', 'existe', 'nueva', 'error'])
        self.assertEqual(filas[0].existente, CategoriaMaquina.objects.get(nombre='Portátil'))
        self.assertTrue(any('Repetida en el fichero' in e for e in filas[3].errores), filas[3].errores)
        self.importa(importacion)
        self.assertEqual(CategoriaMaquina.objects.filter(nombre__unaccent__iexact='portatil').count(), 1)
        # en «Altas y cambios», el nombre con otras mayúsculas y tildes se guarda como viene
        importacion, analisis = self.sube(csv_=CABECERA + 'portatil;De usuario;\r\n', plantilla=PLANTILLA)
        fila, = self.filas(analisis)
        self.assertEqual(fila.estado, 'cambia')
        self.assertEqual(self.cambios(fila), ['Categoría: Portátil → portatil'])


class NombreLargo(Cambios):
    LARGO = ('Electromedicina / Quirófano: monitores de constantes, bombas [UCI] y respiradores de la planta '
             'tercera')[:100]

    def test_cien_caracteres_con_lo_que_no_cabe_en_una_hoja(self):
        self.assertEqual(len(self.LARGO), 100)
        categoria = CategoriaMaquina(nombre=self.LARGO, tipo='dispositivo')
        self.assertEqual(errores(categoria), {})
        categoria.save()
        self.assertIn('nombre', errores(CategoriaMaquina(nombre=self.LARGO + 'x', tipo='dispositivo')))
        # dos que solo se distinguen en lo que se quita: hojas distintas
        CategoriaMaquina.objects.create(nombre='Laboratorio/Química', tipo='usuario')
        CategoriaMaquina.objects.create(nombre='Laboratorio Química', tipo='usuario')
        # sus hojas de antes (una por categoría), sin lo que no cabe en el nombre de una hoja
        hojas = {h.fijos['categoria']: h.nombre for h in por_clave('maquinas').antiguas}
        self.assertEqual(hojas[self.LARGO], 'Electromedicina Quirófano monit')
        self.assertEqual({hojas['Laboratorio/Química'], hojas['Laboratorio Química']},
                         {'Laboratorio Química', 'Laboratorio Química (máquinas)'})
        self.assertTrue(all(len(h) <= 31 and not any(x in h for x in '[]:*?/\\') for h in hojas.values()))
        # la plantilla de hoy es una sola hoja, y la categoría va en su lista
        wb = load_workbook(io.BytesIO(self.abre(reverse('importacion:plantilla', args=['maquinas'])).content))
        self.assertEqual(wb.sheetnames, ['Léeme', 'Máquinas', 'Listas'])
        self.assertIn(self.LARGO, {c.value for fila in wb['Listas'].iter_rows(min_row=2) for c in fila})
        wb = load_workbook(io.BytesIO(self.abre(reverse('importacion:plantillas')).content))
        self.assertNotIn('Electromedicina Quirófano monit', wb.sheetnames)
        # y su hoja se importa en su categoría
        importacion, analisis = self.sube({'Electromedicina Quirófano monit': [['Nombre *'], ['BOMBA-01']]},
                                          cambios=False)
        self.assertEqual([f.estado for f in self.filas(analisis)], ['nueva'])
        self.importa(importacion)
        self.assertEqual(Maquina.objects.get(nombre='BOMBA-01').categoria, categoria)
        # en el menú, con su nombre entero
        menu = [texto for _, _, entradas in secciones() for texto, *_ in entradas]
        self.assertIn(self.LARGO, menu)


class Iconos(PruebaWeb):
    def test_las_virtuales_llevan_el_de_maquina_virtual(self):
        firewall = CategoriaMaquina.objects.get(nombre='Firewall')
        propia = CategoriaMaquina.objects.create(nombre='Balanceador', tipo='dispositivo', icono_propio='ti-scale')
        for categoria in (firewall, propia, CategoriaMaquina.objects.get(nombre='Sobremesa'), None):
            with self.subTest(str(categoria)):
                self.assertEqual(iconos.de_categoria(categoria, 'virtual'), 'ti-box')
                self.assertEqual(Maquina(nombre='v', tipo='virtual', categoria=categoria).icono(), ('ti-box', None))
        self.assertEqual(Maquina(nombre='f', tipo='fisica', categoria=propia).icono(), ('ti-scale', None))

    def test_una_fisica_sin_icono_el_de_su_tipo(self):
        for nombre, tipo, icono in (('Quiosco', 'usuario', 'ti-device-desktop'), ('Nodo', 'servidor', 'ti-server'),
                                    ('Balanceador', 'red', 'ti-network'), ('Lector', 'dispositivo', 'ti-cpu')):
            with self.subTest(nombre):
                categoria = CategoriaMaquina.objects.create(nombre=nombre, tipo=tipo)
                self.assertEqual(categoria.icono(), (icono, None))
        # sin mirar el nombre: un «Router» sin icono, el de su tipo; en Comunicaciones y seguridad es de red por su
        # tipo, y en Dispositivos es un dispositivo más (y no es de red)
        router = CategoriaMaquina.objects.get(nombre='Router')
        router.icono_propio = ''
        router.save()
        self.assertEqual((router.tipo, router.icono(), router.es_de_red), ('red', ('ti-network', None), True))
        router.tipo = 'dispositivo'
        router.save()
        self.assertEqual(router.icono(), ('ti-cpu', None))
        self.assertFalse(router.es_de_red)
        self.assertEqual(Maquina(nombre='sin', tipo='fisica').icono(), ('ti-device-unknown', None))

    def test_el_logo_de_la_plataforma_en_toda_fisica_con_cluster(self):
        vmware = Cluster.objects.create(nombre='Clúster de pruebas', plataforma='vmware')
        nodo = CategoriaMaquina.objects.create(nombre='Nodo de cómputo', tipo='servidor')
        self.assertEqual(Maquina(nombre='n1', categoria=nodo, cluster=vmware).icono(), ('logo-vmware', None))
        self.assertEqual(Maquina(nombre='n2', categoria=nodo).icono(), ('ti-server', None))
        otra = Cluster.objects.create(nombre='Otra plataforma', plataforma='hyperv')         # sin logo: el suyo
        self.assertEqual(Maquina(nombre='n3', categoria=nodo, cluster=otra).icono(), ('ti-server', None))
        self.assertEqual(Maquina(nombre='vm', tipo='virtual', categoria=nodo, cluster=vmware).icono(), ('ti-box', None))

    def test_el_icono_se_escribe_como_en_tabler(self):
        categoria = CategoriaMaquina(nombre='Lector de tarjetas', tipo='dispositivo', icono_propio=' Id-Badge ')
        self.assertEqual(errores(categoria), {})
        self.assertEqual(categoria.icono_propio, 'ti-id-badge')
        self.assertIn('icono_propio', errores(CategoriaMaquina(nombre='Otra', tipo='usuario', icono_propio='<b>')))
        # el formulario lleva el buscador de iconos
        r = self.abre(url_de(CategoriaMaquina, 'nuevo'))
        self.assertContains(r, 'data-inv-iconos')


def icono_de_antes(m, categoria):
    """El icono que daba la aplicación antes de 0007 (por el nombre de la categoría, el hipervisor por su nombre), con
    la categoría como estaba entonces (sin el icono propio que le puso la migración)."""
    tipo = m.tipo if m.tipo in ('fisica', 'virtual') else 'fisica'
    if categoria and categoria.nombre.strip().lower() == 'hipervisor' and m.cluster_id:
        logo = iconos.plataforma(m.cluster.plataforma)
        if logo:
            return logo
    if categoria is None:
        return iconos.SIN_CATEGORIA[tipo]
    if categoria.icono_propio:
        return categoria.icono_propio
    icono = iconos.POR_CATEGORIA.get(categoria.nombre.strip().lower())
    if icono is None:
        icono = iconos.POR_TIPO.get(categoria.tipo, iconos.POR_TIPO['usuario'])
        if tipo == 'virtual' and not isinstance(icono, dict):
            return 'ti-box'
    return icono.get(tipo, icono['fisica']) if isinstance(icono, dict) else icono


class LosDatosDeEjemploNoCambianDeIcono(TestCase):
    def test_ninguna_maquina(self):
        call_command('datos_de_ejemplo', stdout=io.StringIO())
        maquinas = list(Maquina.objects.select_related('categoria', 'cluster'))
        self.assertGreater(len(maquinas), 20)
        for m in maquinas:
            with self.subTest(m.nombre):
                antes = None
                if m.categoria_id:
                    antes = CategoriaMaquina(nombre=m.categoria.nombre, tipo=m.categoria.tipo, icono_propio='')
                self.assertEqual(m.icono()[0], icono_de_antes(m, antes))
        # y las categorías del menú, tampoco
        for c in CategoriaMaquina.objects.exclude(nombre='Móvil'):
            with self.subTest(c.nombre):
                antes = CategoriaMaquina(nombre=c.nombre, tipo=c.tipo, icono_propio='')
                self.assertEqual(c.icono()[0], icono_de_antes(Maquina(tipo='fisica'), antes))


class EquipoDeRed(PruebaWeb):
    def test_por_el_icono_de_su_categoria(self):
        for nombre in ('Switch', 'Router', 'Firewall', 'Punto de acceso wifi'):
            with self.subTest(nombre):
                self.assertTrue(CategoriaMaquina.objects.get(nombre=nombre).es_de_red)
        for nombre in ('Impresora', 'Servidor', 'Sobremesa', 'Móvil'):
            with self.subTest(nombre):
                self.assertFalse(CategoriaMaquina.objects.get(nombre=nombre).es_de_red)
        nucleo = CategoriaMaquina.objects.create(nombre='Núcleo', tipo='dispositivo', icono_propio='ti-topology-star-3')
        sin_icono = CategoriaMaquina.objects.create(nombre='Conmutador', tipo='dispositivo')
        self.assertTrue(nucleo.es_de_red)
        self.assertFalse(sin_icono.es_de_red)
        # lo mismo que conexiones (un solo sitio)
        for c in CategoriaMaquina.objects.all():
            self.assertEqual(c.es_de_red, categoria_de_red(c))


class Movil(PruebaWeb):
    def test_la_trae_la_instalacion(self):
        movil, = CategoriaMaquina.objects.filter(nombre__unaccent__iexact='movil')
        self.assertEqual((movil.nombre, movil.tipo, movil.se_presta, movil.icono()),
                         ('Móvil', 'usuario', True, ('ti-device-mobile', None)))
        menu = dict((s, [t for t, *_ in e]) for s, _, e in secciones())
        self.assertIn('Móvil', menu['Máquinas de usuario'])


class CategoriasSinRepetir(DesdeLaMigracion):
    """0007: desde 0006 (el nombre, único con mayúsculas y tildes y de 31 caracteres; el icono, por el nombre; sin «Se
    presta»), con lo que dejaba escribir la web."""
    ANTES = ('maquinas', '0006_catalogos')

    def test_hacia_delante_atras_y_otra_vez(self):
        antes, _ = self.migra(self.ANTES)
        Cat, Maq = antes.get_model('maquinas', 'CategoriaMaquina'), antes.get_model('maquinas', 'Maquina')
        # como las dejaba la instalación: sin icono propio y sin la del móvil
        Cat.objects.filter(nombre='Móvil').delete()
        Cat.objects.update(icono_propio='')
        de_la_instalacion = dict(Cat.objects.values_list('nombre', 'pk'))
        servidor_2 = Cat.objects.create(nombre='servidor', tipo='servidor', comentarios='Los de la sede norte')
        portatil_2 = Cat.objects.create(nombre='Portatil', tipo='usuario')
        largo = Cat.objects.create(nombre='Equipos de laboratorio', tipo='dispositivo')
        largo_2 = Cat.objects.create(nombre='EQUIPOS DE LABORATORIO', tipo='usuario')
        vpn = Cat.objects.create(nombre='VPN', tipo='dispositivo')
        propia = Cat.objects.create(nombre='Núcleo', tipo='dispositivo', icono_propio='ti-topology-star-3')
        quiosco = Cat.objects.create(nombre='Quiosco', tipo='usuario')
        switch = de_la_instalacion['Switch']
        sw = Maq.objects.create(nombre='sw-planta1', tipo='fisica', categoria_id=switch)
        vm = Maq.objects.create(nombre='vm-web', tipo='virtual', categoria_id=de_la_instalacion['Servidor'])
        pc = Maq.objects.create(nombre='pc-sala', tipo='fisica', categoria_id=portatil_2.pk)

        _, salida = self.migra()
        cats = {c.pk: c for c in CategoriaMaquina.objects.all()}
        # el icono que les daba su nombre, como icono propio (también a la repetida); las demás, como estaban
        self.assertEqual({n: cats[pk].icono_propio for n, pk in de_la_instalacion.items()},
                         {n: iconos.POR_CATEGORIA[n.lower()] if isinstance(iconos.POR_CATEGORIA[n.lower()], str)
                          else iconos.POR_CATEGORIA[n.lower()]['fisica'] for n in de_la_instalacion})
        self.assertEqual((cats[servidor_2.pk].icono_propio, cats[vpn.pk].icono_propio, cats[propia.pk].icono_propio,
                          cats[quiosco.pk].icono_propio, cats[portatil_2.pk].icono_propio),
                         ('ti-server', 'ti-lock-access', 'ti-topology-star-3', '', ''))
        # las que repiten el nombre de otra más antigua, renombradas con el de antes en sus comentarios
        self.assertEqual((cats[servidor_2.pk].nombre, cats[servidor_2.pk].comentarios),
                         ('servidor (2)', 'Los de la sede norte\n\nSe llamaba «servidor»: otra categoría tenía el '
                                          'mismo nombre con otras mayúsculas o tildes (migración).'))
        self.assertEqual(cats[portatil_2.pk].nombre, 'Portatil (2)')
        self.assertEqual((cats[largo.pk].nombre, cats[largo_2.pk].nombre),
                         ('Equipos de laboratorio', 'EQUIPOS DE LABORATORIO (2)'))
        self.assertIn('Categorías renombradas (3): «servidor» → «servidor (2)», «Portatil» → «Portatil (2)», '
                      '«EQUIPOS DE LABORATORIO» → «EQUIPOS DE LABORATORIO (2)»', salida.getvalue())
        # se presta, la de su tipo (también en su historial); y la del móvil, una
        self.assertEqual((cats[servidor_2.pk].se_presta, cats[portatil_2.pk].se_presta, cats[largo.pk].se_presta,
                          cats[largo_2.pk].se_presta), (False, True, False, True))
        self.assertFalse(apps.get_model('maquinas', 'CategoriaMaquinaEvent').objects.filter(se_presta__isnull=True)
                         .exists())
        self.assertEqual(CategoriaMaquina.objects.filter(nombre='Móvil').count(), 1)
        self.assertIn('Categoría creada: Móvil', salida.getvalue())
        # ninguna máquina cambia de icono, y el switch sigue siendo de red
        sw, vm, pc = (Maquina.objects.get(pk=m.pk) for m in (sw, vm, pc))
        self.assertEqual((sw.icono(), vm.icono(), pc.icono()),
                         (('ti-topology-star-3', None), ('ti-box', None), ('ti-device-desktop', None)))
        self.assertTrue(sw.categoria.es_de_red)
        # el cambio, en su historial, de la mano de «Migración»
        historial = eventos(cats[servidor_2.pk])
        self.assertEqual((historial[0]['quien'], historial[0]['accion']), ('Migración', 'Cambio'))
        self.assertIn(('Categoría', 'servidor', 'servidor (2)'), historial[0]['cambios'])
        # hacia atrás no deshace nada, y otra vez, nada más cambia
        nombres = {c.pk: (c.nombre, c.comentarios, c.icono_propio, c.se_presta) for c in CategoriaMaquina.objects.all()}
        self.migra(self.ANTES)
        _, salida = self.migra()
        self.assertNotIn('renombradas', salida.getvalue())
        self.assertNotIn('Móvil', salida.getvalue())
        self.assertEqual({c.pk: (c.nombre, c.comentarios, c.icono_propio, c.se_presta)
                          for c in CategoriaMaquina.objects.all()}, nombres)

    def test_movil_solo_si_no_hay_ninguna_que_se_llame_asi(self):
        antes, _ = self.migra(self.ANTES)
        Cat = antes.get_model('maquinas', 'CategoriaMaquina')
        Cat.objects.filter(nombre='Móvil').delete()
        Cat.objects.create(nombre='MOVIL', tipo='dispositivo', comentarios='La de la oficina')
        _, salida = self.migra()
        movil, = CategoriaMaquina.objects.filter(nombre__unaccent__iexact='movil')
        self.assertEqual((movil.nombre, movil.tipo, movil.se_presta), ('MOVIL', 'dispositivo', False))
        self.assertNotIn('Categoría creada', salida.getvalue())
        # sin ninguna, se crea
        CategoriaMaquina.objects.filter(pk=movil.pk).delete()
        self.migra(self.ANTES)
        _, salida = self.migra()
        self.assertIn('Categoría creada: Móvil', salida.getvalue())
        movil, = CategoriaMaquina.objects.filter(nombre__unaccent__iexact='movil')
        self.assertEqual((movil.nombre, movil.tipo, movil.se_presta, movil.icono_propio),
                         ('Móvil', 'usuario', True, 'ti-device-mobile'))

    def test_el_nombre_renombrado_puede_pasar_de_31_caracteres(self):
        antes, _ = self.migra(self.ANTES)
        Cat = antes.get_model('maquinas', 'CategoriaMaquina')
        Cat.objects.create(nombre='Equipos de laboratorio químico', tipo='dispositivo')         # 30 caracteres
        repetida = Cat.objects.create(nombre='EQUIPOS DE LABORATORIO QUIMICO', tipo='usuario')
        self.migra()
        self.assertEqual(CategoriaMaquina.objects.get(pk=repetida.pk).nombre, 'EQUIPOS DE LABORATORIO QUIMICO (2)')
