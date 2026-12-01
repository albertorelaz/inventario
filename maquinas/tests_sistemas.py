"""
El sistema operativo de la máquina, del catálogo:
- Maquina.sistema_operativo es una clave ajena (PROTECT) a SistemaOperativo: en el formulario se elige del catálogo
  (también a mano lo que propuso el descubrimiento); la lista y la ficha lo enseñan con el logo de su marca o de
  su familia; «Buscar» mira su nombre; el filtro oculto sistema_operativo es el «Relacionado» de su ficha, y la tabla
  de sistemas cuenta sus máquinas;
- la columna «Sistema operativo» de la hoja «Máquinas» (alias «Versión (firmware)») lo busca por su nombre o por uno
  de sus textos, sin mayúsculas; uno que no existe es un error (no se crea de pasada: su familia es obligatoria); el
  que crea la hoja «Sistemas operativos» del mismo fichero vale; se exporta su nombre y vuelve igual;
- «Dar de alta» un equipo descubierto lo propone del catálogo (el que casa con lo detectado) o lo deja vacío;
- la migración 0012, desde 0011, con textos escritos a mano en la web: los que solo cambian en mayúsculas, tildes o
  espacios en uno (con la forma más usada y las demás en sus textos), el que ya estaba en el catálogo se aprovecha, la
  familia por sus palabras, el historial foto a foto, hacia atrás como texto y otra vez sin repetir ninguno.
Todo inventado (los sistemas, con su nombre real).
"""
import io

from django.urls import reverse

from importacion.tests_cambios import Cambios
from nucleo.historial import eventos, modelo_eventos
from nucleo.pruebas import PruebaWeb

from .formularios import MaquinaFormulario
from .models import Maquina, SistemaOperativo
from .pruebas import DesdeLaMigracion


class EnLaWeb(PruebaWeb):
    def test_el_formulario_lo_elige_del_catalogo(self):
        f = MaquinaFormulario({'tipo': 'fisica', 'nombre': 'PC-SISTEMA', 'estado': 'activa',
                               'sistema_operativo': self.d.debian.pk})
        self.assertTrue(f.is_valid(), f.errors)
        self.assertEqual(f.save().sistema_operativo, self.d.debian)
        self.assertIn(self.d.debian, f.fields['sistema_operativo'].queryset)
        # lo que no es del catálogo no vale
        f = MaquinaFormulario({'tipo': 'fisica', 'nombre': 'PC-OTRO', 'estado': 'activa',
                               'sistema_operativo': 'Debian 13'})
        self.assertFalse(f.is_valid())
        self.assertIn('sistema_operativo', f.errors)

    def test_el_logo_en_la_lista_y_en_la_ficha(self):
        familia = SistemaOperativo.objects.create(nombre='Rocky Linux 9', familia='linux')
        Maquina.objects.filter(pk=self.d.pc.pk).update(sistema_operativo=familia)
        self.d.pc.refresh_from_db()
        # el de su marca (Debian) o, si no la tiene, el de su familia
        self.assertIn('ti-brand-debian', self.d.vm.html_sistema_operativo())
        self.assertIn('ti-terminal-2', self.d.pc.html_sistema_operativo())
        self.assertEqual(Maquina(nombre='sin-sistema').html_sistema_operativo(), '')
        lista = self.abre(reverse('maquinas:maquina_lista') + '?tipo=virtual')
        self.assertContains(lista, 'ti-brand-debian inv-color me-1')
        ficha = self.abre(self.d.pc.get_absolute_url())
        self.assertContains(ficha, 'ti-terminal-2 me-1')
        self.assertContains(ficha, 'Rocky Linux 9')

    def test_buscar_el_filtro_y_su_relacionado(self):
        lista = reverse('maquinas:maquina_lista')
        r = self.abre(lista + '?q=debian')
        self.assertEqual([m.nombre for m in r.context['table'].data], [self.d.vm.nombre])
        r = self.abre(lista + f'?sistema_operativo={self.d.debian.pk}&estado=todas')
        self.assertEqual([m.nombre for m in r.context['table'].data], [self.d.vm.nombre])
        self.assertContains(r, 'Sistema operativo')             # el chip del filtro oculto
        # «Añadir» desde esa lista: la máquina nueva ya lleva su sistema operativo
        self.assertIn(f'sistema_operativo={self.d.debian.pk}', r.context['url_nuevo'])
        # la ficha del sistema: sus máquinas en «Relacionado», también las retiradas
        Maquina.objects.create(nombre='VM-RETIRADA', tipo='virtual', estado='retirada', sistema_operativo=self.d.debian)
        ficha = self.abre(self.d.debian.get_absolute_url())
        maquinas, = [x for x in ficha.context['relacionados'] if x['texto'].startswith('Máquinas')]
        self.assertEqual(maquinas['n'], 2)
        self.assertEqual(maquinas['url'], f'{lista}?sistema_operativo={self.d.debian.pk}&estado=todas')

    def test_la_tabla_de_sistemas_cuenta_sus_maquinas(self):
        SistemaOperativo.objects.create(nombre='Windows 11 Pro', familia='windows')
        r = self.abre(reverse('maquinas:sistemaoperativo_lista'))
        cuentas = {fila.record.nombre: fila.get_cell('maquinas') for fila in r.context['table'].rows}
        self.assertEqual(cuentas, {'Debian 13': 1, 'Windows 11 Pro': 0})

    def test_no_se_borra_un_sistema_que_usan_las_maquinas(self):
        from django.db.models import ProtectedError
        with self.assertRaises(ProtectedError):
            self.d.debian.delete()


class LaPlantilla(Cambios):
    def test_por_su_nombre_o_por_uno_de_sus_textos(self):
        importacion, analisis = self.sube({'Máquinas': [
            ['Nombre *', 'Física o virtual', 'Sistema operativo'],
            ['VM-NOMBRE', 'Virtual', 'debian 13'],                      # sin mayúsculas
            ['VM-TEXTO', 'Virtual', 'Debian GNU/Linux 13'],             # uno de sus textos
            ['VM-NO-EXISTE', 'Virtual', 'Debian 14'],
            ['VM-SIN', 'Virtual', ''],
        ]}, cambios=False)
        nombre, texto, no_existe, sin = self.filas(analisis)
        self.assertEqual([f.estado for f in (nombre, texto, no_existe, sin)], ['nueva', 'nueva', 'error', 'nueva'])
        self.assertTrue(any(e.startswith('Sistema operativo: no existe el sistema operativo «Debian 14»: créalo en '
                                         'Catálogos → Sistemas operativos o añade ese texto a uno')
                            for e in no_existe.errores), no_existe.errores)
        self.importa(importacion)
        self.assertEqual(dict(Maquina.objects.filter(nombre__startswith='VM-').values_list('nombre',
                                                                                         'sistema_operativo')),
                         {'VM-NOMBRE': self.d.debian.pk, 'VM-TEXTO': self.d.debian.pk, 'VM-SIN': None})
        self.assertFalse(SistemaOperativo.objects.filter(nombre__iexact='Debian 14').exists())   # no se crea

    def test_la_cabecera_de_antes_y_un_cambio(self):
        firmware = SistemaOperativo.objects.create(nombre='Firmware Acme 4.2', familia='firmware',
                                                   textos='FW 4.2')
        importacion, analisis = self.sube({'Máquinas': [['Nombre *', 'Versión (firmware)'],
                                                        [self.d.pc.nombre, 'fw 4.2'],
                                                        [self.d.vm.nombre, 'Debian 13']]})
        pc, vm = self.filas(analisis)
        self.assertEqual((pc.estado, self.cambios(pc)),
                         ('cambia', ['Sistema operativo: (vacío) → Firmware Acme 4.2']))
        self.assertEqual(vm.estado, 'existe')
        self.importa(importacion)
        self.d.pc.refresh_from_db()
        self.assertEqual(self.d.pc.sistema_operativo, firmware)

    def test_el_que_crea_la_hoja_de_sistemas_del_mismo_fichero(self):
        importacion, analisis = self.sube({
            'Sistemas operativos': [['Nombre *', 'Familia *', 'Textos que lo identifican'],
                                    ['Ubuntu 24.04', 'Linux', 'Ubuntu 24.04 LTS']],
            'Máquinas': [['Nombre *', 'Física o virtual', 'Sistema operativo'],
                         ['VM-UBUNTU', 'Virtual', 'ubuntu 24.04 lts'],
                         [self.d.vm.nombre, '', 'Ubuntu 24.04']],
        })
        self.assertEqual([(f.texto, f.estado) for f in self.filas(analisis, 'Máquinas')],
                         [('VM-UBUNTU', 'nueva'), (self.d.vm.nombre, 'cambia')])
        self.importa(importacion)
        ubuntu = SistemaOperativo.objects.get(nombre='Ubuntu 24.04')
        self.assertEqual(Maquina.objects.get(nombre='VM-UBUNTU').sistema_operativo, ubuntu)
        self.assertEqual(Maquina.objects.get(pk=self.d.vm.pk).sistema_operativo, ubuntu)

    def test_se_exporta_su_nombre_y_vuelve_igual(self):
        SistemaOperativo.objects.filter(pk=self.d.debian.pk).update(textos='Debian GNU/Linux 13, Debian trixie')
        r = self.abre(reverse('maquinas:maquina_exportar') + '?estado=todas&formato=xlsx')
        from openpyxl import load_workbook
        filas = list(load_workbook(io.BytesIO(r.content), read_only=True)['Máquinas'].iter_rows(values_only=True))
        cabecera = [str(c).rstrip(' *') for c in filas[0]]
        vm = next(f for f in filas[1:] if f[cabecera.index('Nombre')] == self.d.vm.nombre)
        self.assertEqual(vm[cabecera.index('Sistema operativo')], 'Debian 13')
        importacion, analisis = self.sube({'Máquinas': [list(f) for f in filas]})
        self.assertEqual([(f.texto, f.estado) for f in self.filas(analisis) if f.estado != 'existe'], [])


class DarDeAlta(PruebaWeb):
    """El alta de un equipo descubierto lleva el sistema operativo del catálogo que casa con lo detectado."""

    def alta(self, detectado):
        from descubrimiento.apuntar import apunta
        from descubrimiento.revision import iniciales_del_alta
        equipo = apunta(fuente='escaner', ip='10.20.0.201', nombre='equipo-descubierto',
                        sistema_detectado=detectado).equipo
        return iniciales_del_alta(equipo)

    def test_el_del_catalogo_o_ninguno(self):
        self.assertEqual(self.alta('Debian GNU/Linux 13 (trixie)').get('sistema_operativo'), self.d.debian.pk)
        self.assertNotIn('sistema_operativo', self.alta('Linux 6.1'))         # sin clasificar: se elige a mano
        self.assertNotIn('sistema_operativo', self.alta(''))


class SistemaOperativoDelCatalogo(DesdeLaMigracion):
    """0012: desde 0011 (el sistema operativo, texto libre), con lo que dejaba escribir la web."""
    ANTES = ('maquinas', '0011_memoria_disco_y_cpu')

    def test_hacia_delante_atras_y_otra_vez(self):
        antes, _ = self.migra(self.ANTES)
        Maq = antes.get_model('maquinas', 'Maquina')
        Sistema = antes.get_model('maquinas', 'SistemaOperativo')
        ya_estaba = Sistema.objects.create(nombre='Debian 12', familia='linux', textos='Debian GNU/Linux 12')
        cambia = Maq.objects.create(nombre='pc-1', sistema_operativo='windows 10 pro')
        Maq.objects.create(nombre='pc-2', sistema_operativo='Windows 10 Pro')
        Maq.objects.create(nombre='pc-3', sistema_operativo='Windows 10 Pro')
        Maq.objects.create(nombre='pc-4', sistema_operativo='  Wíndows  10 Pro ')
        Maq.objects.create(nombre='srv-1', sistema_operativo='debian gnu/linux 12')
        Maq.objects.create(nombre='esxi-1', sistema_operativo='VMware ESXi 8.0')
        Maq.objects.create(nombre='sw-1', sistema_operativo='Firmware 4.2')
        Maq.objects.create(nombre='cam-1', sistema_operativo='Sistema propio de la cámara')
        largo = 'Sistema de un fabricante con un nombre muy largo, escrito a mano tal como venía en su factura v1'
        Maq.objects.create(nombre='largo-1', sistema_operativo=largo)
        Maq.objects.create(nombre='pc-vacia')
        # una foto de su historial con otro sistema (la web lo cambió después)
        cambia.sistema_operativo = 'Win10'
        cambia.save()

        _, salida = self.migra()
        m = {x.nombre: x for x in Maquina.objects.select_related('sistema_operativo')}
        sistemas = {s.nombre: s for s in SistemaOperativo.objects.all()}
        self.assertEqual(set(sistemas), {'Debian 12', 'Windows 10 Pro', 'Win10', 'VMware ESXi 8.0', 'Firmware 4.2',
                                         'Sistema propio de la cámara', largo})
        # los que solo cambian en mayúsculas, tildes o espacios, en uno: la forma más usada, y las demás en sus textos
        # (también la que solo cambia en mayúsculas: queda cómo lo decía cada máquina)
        windows = sistemas['Windows 10 Pro']
        self.assertEqual((windows.familia, windows.textos, windows.fabricante),
                         ('windows', 'Wíndows 10 Pro, windows 10 pro', None))
        # cada texto de antes (sin espacios de más) es, tal cual, el nombre de su sistema o uno de sus textos
        for texto in ('windows 10 pro', 'Windows 10 Pro', 'Wíndows 10 Pro', 'Win10', 'VMware ESXi 8.0', largo):
            with self.subTest(texto=texto):
                self.assertTrue(any(texto == s.nombre or texto in [t.strip() for t in s.textos.split(',')]
                                    for s in sistemas.values()))
        self.assertEqual({n: m[n].sistema_operativo for n in ('pc-2', 'pc-3', 'pc-4')}, dict.fromkeys(
            ('pc-2', 'pc-3', 'pc-4'), windows))
        # el que ya estaba en el catálogo (por uno de sus textos) se aprovecha, sin cambiarlo
        self.assertEqual(m['srv-1'].sistema_operativo.pk, ya_estaba.pk)
        self.assertEqual(sistemas['Debian 12'].textos, 'Debian GNU/Linux 12')
        # la familia, por sus palabras
        self.assertEqual({n: s.familia for n, s in sistemas.items()},
                         {'Debian 12': 'linux', 'Windows 10 Pro': 'windows', 'Win10': 'otro',
                          'VMware ESXi 8.0': 'hipervisor', 'Firmware 4.2': 'firmware',
                          'Sistema propio de la cámara': 'otro', largo: 'otro'})
        self.assertEqual(m['pc-1'].sistema_operativo, sistemas['Win10'])
        self.assertIsNone(m['pc-vacia'].sistema_operativo)
        self.assertIn('Sistemas operativos de las máquinas al catálogo: 6 creados, 1 ya estaban', salida.getvalue())
        # el historial, foto a foto: no enseña un cambio que nadie hizo, y los sistemas los crea «Migración»
        fotos = list(modelo_eventos(Maquina).objects.filter(pgh_obj_id=cambia.pk).order_by('pgh_id')
                     .values_list('sistema_operativo', flat=True))
        self.assertEqual(fotos, [windows.pk, sistemas['Win10'].pk])
        self.assertEqual(len(eventos(m['pc-2'])), 1)                       # solo el alta
        self.assertEqual(eventos(windows)[0]['quien'], 'Migración')

        # hacia atrás: cada máquina y cada foto, con el nombre de su sistema; y otra vez, los mismos sin repetir
        antes, _ = self.migra(self.ANTES)
        atras = dict(antes.get_model('maquinas', 'Maquina').objects.values_list('nombre', 'sistema_operativo'))
        self.assertEqual((atras['pc-4'], atras['srv-1'], atras['pc-vacia'], atras['largo-1']),
                         ('Windows 10 Pro', 'Debian 12', '', largo))
        Evento = antes.get_model('maquinas', 'MaquinaEvent')
        self.assertEqual(list(Evento.objects.filter(pgh_obj_id=cambia.pk).order_by('pgh_id')
                              .values_list('sistema_operativo', flat=True)), ['Windows 10 Pro', 'Win10'])
        _, salida = self.migra()
        self.assertIn('0 creados, 7 ya estaban', salida.getvalue())
        self.assertEqual(SistemaOperativo.objects.count(), 7)
        self.assertEqual({x.nombre: x.sistema_operativo_id for x in Maquina.objects.all()},
                         {n: x.sistema_operativo_id for n, x in m.items()})

    def test_un_texto_largo_y_los_que_chocan(self):
        """Un texto que no cabe en el nombre (100) se queda en su principio, con el entero en sus comentarios y en sus
        textos, y el principio que ya es el nombre de otro va con « (2)»: dos textos distintos nunca acaban en el
        mismo sistema. La columna también era de 100: aquí se alarga a mano la del historial."""
        antes, _ = self.migra(self.ANTES)
        Maq = antes.get_model('maquinas', 'Maquina')
        Evento = antes.get_model('maquinas', 'MaquinaEvent')
        principio = 'X' * 100
        m = Maq.objects.create(nombre='pc-largo', sistema_operativo=principio)
        foto = Evento.objects.filter(pgh_obj_id=m.pk).first()
        from django.db import connection
        with connection.cursor() as cursor:
            cursor.execute('ALTER TABLE maquinas_maquinaevent ALTER COLUMN sistema_operativo TYPE varchar(200)')
            cursor.execute('UPDATE maquinas_maquinaevent SET sistema_operativo = %s WHERE pgh_id = %s',
                           [principio + ' y más', foto.pgh_id])
        self.migra()
        sistemas = {s.nombre: s for s in SistemaOperativo.objects.all()}
        self.assertEqual(set(sistemas), {principio, principio[:96] + ' (2)'})
        recortado = sistemas[principio[:96] + ' (2)']
        self.assertEqual(recortado.comentarios, f'El nombre entero era «{principio} y más» (migración).')
        self.assertEqual(recortado.textos, f'{principio} y más')
        self.assertEqual(modelo_eventos(Maquina).objects.get(pgh_id=foto.pgh_id).sistema_operativo_id, recortado.pk)
