"""
Virtuales, clústeres, sede calculada y perfiles de acceso:
- el clúster de una virtual alojada es el de su anfitrión: se copia al guardarla, cambia con el del
  anfitrión (con su historial) y el formulario no lo ofrece; una virtual sin anfitrión (en la nube) lo elige;
- «Alojada en» solo admite equipos físicos de una categoría de tipo Servidor: en el formulario, al guardar y en la hoja
  (la que ya estaba alojada en otra cosa se puede seguir editando: la lista la comprobación de datos);
- la sede calculada (Maquina.objects.con_sede(), sede_y_origen()): la suya o la de su ubicación, la de su anfitrión o la
  de la ubicación de su anfitrión, en el filtro y la columna «Sede» y en la ficha;
- el tipo de su categoría: en la ficha, en la lista (columna y filtro) y solo al exportar («Tipo de categoría»);
- el perfil de acceso de la máquina y del clúster: en el formulario, la ficha, el filtro y el «Relacionado» del
  perfil; en la hoja, por su nombre: el que no existe es un error en una hoja suelta, y un aviso con la celda vacía en
  una importación todo o nada (el Excel entero, importa_global);
- las etiquetas de los clústeres;
- la comprobación de datos: virtuales mal alojadas, físicas con clúster que no son servidores y ubicaciones de otra sede;
- 0016: desde 0015, la virtual con otro clúster que su anfitrión pasa al de su anfitrión, con su nota.
Todo inventado (example.org); por la web, pocas filas.
"""
from django.core.exceptions import ValidationError
from django.urls import reverse

from importacion import proceso
from importacion.tests import excel_con
from importacion.tests_cambios import Cambios
from nucleo.historial import eventos
from nucleo.models import Etiqueta, tablas_con_etiquetas
from nucleo.pruebas import PruebaWeb
from nucleo.registros import comprobaciones as registradas
from ubicaciones.models import Sede, Ubicacion

from . import comprobaciones
from .filtros import MaquinaFiltro
from .formularios import ClusterFormulario, MaquinaFormulario
from .models import Cluster, Maquina
from .pruebas import DesdeLaMigracion


class ClusterDeLasVirtuales(Cambios):
    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        cls.otro = Cluster.objects.create(nombre='Proxmox Otro', plataforma='proxmox')
        cls.esxi2 = Maquina.objects.create(nombre='esxi02', categoria=cls.d.categorias['Hipervisor'], cluster=cls.otro)

    def test_se_copia_el_de_su_anfitrion(self):
        d = self.d
        vm = Maquina.objects.create(nombre='vm-copiada', tipo='virtual', host=d.esxi, cluster=self.otro)
        self.assertEqual(vm.cluster, d.cluster)
        # al cambiar de anfitrión, el del nuevo (también guardando solo «Alojada en»)
        vm.host = self.esxi2
        vm.save(update_fields=['host'])
        self.assertEqual(Maquina.objects.get(pk=vm.pk).cluster, self.otro)
        # sin anfitrión (en la nube), el que se le elige
        nube = Maquina.objects.create(nombre='vm-nube', tipo='virtual', cluster=self.otro)
        self.assertEqual(nube.cluster, self.otro)

    def test_cambia_con_el_de_su_anfitrion_con_su_historial(self):
        d = self.d
        d.esxi.cluster = self.otro
        d.esxi.save()
        d.vm.refresh_from_db()
        self.assertEqual(d.vm.cluster, self.otro)
        self.assertIn('Clúster', [str(c[0]) for c in eventos(d.vm)[0]['cambios']])
        # un anfitrión que deja de ser de un clúster: sus virtuales, tampoco
        d.esxi.cluster = None
        d.esxi.save()
        d.vm.refresh_from_db()
        self.assertIsNone(d.vm.cluster)

    def test_el_formulario_no_lo_ofrece_con_anfitrion(self):
        d = self.d
        campo = MaquinaFormulario(instance=d.vm).fields['cluster']
        self.assertTrue(campo.disabled)
        self.assertIn('esxi01', campo.help_text)
        self.assertFalse(MaquinaFormulario().fields['cluster'].disabled)
        nube = Maquina.objects.create(nombre='vm-en-la-nube', tipo='virtual', cluster=self.otro)
        self.assertFalse(MaquinaFormulario(instance=nube).fields['cluster'].disabled)
        self.assertContains(self.abre(reverse('maquinas:maquina_editar', args=[d.vm.pk])), 'El de su anfitrión')

    def test_alojada_en_solo_un_equipo_fisico_de_tipo_servidor(self):
        d = self.d
        opciones = MaquinaFormulario().fields['host'].queryset
        self.assertIn(d.esxi, opciones)
        self.assertNotIn(d.pc, opciones)            # de una categoría De usuario
        self.assertNotIn(d.vm, opciones)            # virtual
        with self.assertRaises(ValidationError) as e:
            Maquina(nombre='vm-en-un-pc', tipo='virtual', host=d.pc).full_clean()
        self.assertIn('host', e.exception.message_dict)
        Maquina(nombre='vm-en-esxi', tipo='virtual', host=d.esxi).full_clean()
        # la que ya estaba alojada en un PC se puede seguir editando (y su formulario lo sigue ofreciendo)
        antigua = Maquina.objects.create(nombre='vm-antigua', tipo='virtual')
        Maquina.objects.filter(pk=antigua.pk).update(host=d.pc)
        antigua.refresh_from_db()
        antigua.descripcion = 'Sigue donde estaba'
        antigua.full_clean()
        self.assertIn(d.pc, MaquinaFormulario(instance=antigua).fields['host'].queryset)

    def test_en_la_hoja_el_de_su_anfitrion(self):
        _, analisis = self.sube({'Máquinas': [['Nombre *', 'Física o virtual', 'Alojada en', 'Clúster'],
                                              ['VM-HOJA', 'Virtual', 'esxi01', 'Proxmox Otro']]}, cambios=False)
        fila, = self.filas(analisis)
        self.assertEqual((fila.estado, fila.errores), ('nueva', []))
        self.assertTrue(any(a.startswith('Clúster: el de una virtual alojada es el de su anfitrión') for a in fila.avisos),
                        fila.avisos)


class SedeCalculada(PruebaWeb):
    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        cls.norte = Sede.objects.create(nombre='Sede norte')
        cls.cpd_norte = Ubicacion.objects.create(nombre='CPD Norte', sede=cls.norte)
        # un anfitrión sin sede, pero con ubicación (lo que pudo quedar de antes: la web pone la de su ubicación)
        cls.hv = Maquina.objects.create(nombre='hv-norte', categoria=cls.d.categorias['Hipervisor'],
                                        ubicacion=cls.cpd_norte)
        cls.vm_norte = Maquina.objects.create(nombre='vm-norte', tipo='virtual', host=cls.hv)
        cls.propia = Maquina.objects.create(nombre='vm-con-sede', tipo='virtual', host=cls.hv, sede=cls.d.sede)

    def test_la_regla_en_cuatro_pasos(self):
        d = self.d
        calculadas = dict(Maquina.objects.con_sede().values_list('nombre', 'sede_calculada'))
        self.assertEqual((calculadas['esxi01'], calculadas['srv-web'], calculadas['hv-norte'], calculadas['vm-norte'],
                          calculadas['vm-con-sede']), (d.sede.pk, d.sede.pk, self.norte.pk, self.norte.pk, d.sede.pk))
        por_nombre = {m.nombre: m for m in Maquina.objects.select_related(*Maquina.RELACIONADOS)}
        self.assertEqual(por_nombre['srv-web'].sede_y_origen(), (d.sede, 'la de su anfitrión'))
        self.assertEqual(por_nombre['hv-norte'].sede_y_origen(), (self.norte, 'la de su ubicación'))
        self.assertEqual(por_nombre['vm-norte'].sede_y_origen(), (self.norte, 'la de la ubicación de su anfitrión'))
        self.assertEqual(por_nombre['vm-con-sede'].sede_y_origen(), (d.sede, ''))
        self.assertEqual(Maquina.objects.create(nombre='sin-nada').sede_y_origen(), (None, ''))

    def test_el_filtro_y_la_columna(self):
        d = self.d
        lista = reverse('maquinas:maquina_lista')
        en_central = {m.nombre for m in self.abre(f'{lista}?sede={d.sede.pk}').context['table'].data}
        self.assertTrue({'esxi01', 'srv-web', 'vm-con-sede'} <= en_central)
        self.assertFalse({'hv-norte', 'vm-norte'} & en_central)
        en_el_norte = {m.nombre for m in self.abre(f'{lista}?sede={self.norte.pk}').context['table'].data}
        self.assertEqual(en_el_norte, {'hv-norte', 'vm-norte'})
        r = self.abre(f'{lista}?tipo=virtual&sort=sede_calculada')
        self.assertContains(r, 'title="No tiene sede propia: es la de su anfitrión"')
        self.assertContains(r, 'title="No tiene sede propia: es la de la ubicación de su anfitrión"')

    def test_en_la_ficha_y_en_el_formulario(self):
        r = self.abre(self.d.vm.get_absolute_url())
        sede = next(c for c in r.context['campos'] if c.get('campo') == 'sede')
        self.assertIn('Sede central', sede['valor'])
        self.assertIn('(la de su anfitrión)', sede['valor'])
        self.assertContains(self.abre(self.vm_norte.get_absolute_url()), '(la de la ubicación de su anfitrión)')
        # las virtuales también tienen Sede en el formulario (en un grupo que no es solo de las físicas)
        grupo = next(g for g in MaquinaFormulario.GRUPOS if 'sede' in g[1])
        self.assertEqual(len(grupo), 2)


class TipoDeSuCategoria(Cambios):
    def test_ficha_lista_filtro_y_exportacion(self):
        d = self.d
        r = self.abre(d.vm.get_absolute_url())
        campos = [c.get('campo') for c in r.context['campos']]
        self.assertEqual(campos[campos.index('categoria') + 1], 'tipo_categoria')
        self.assertEqual(next(c for c in r.context['campos'] if c.get('campo') == 'tipo_categoria')['valor'],
                         'Servidor')
        lista = reverse('maquinas:maquina_lista')
        de_usuario = {m.nombre for m in self.abre(f'{lista}?tipo_categoria=usuario').context['table'].data}
        self.assertIn(d.pc.nombre, de_usuario)
        self.assertNotIn(d.vm.nombre, de_usuario)
        self.assertContains(self.abre(f'{lista}?sort=tipo_categoria'), '<th', status_code=200)
        # solo se exporta: con otro título que «Física o virtual» (la columna del campo «tipo»)
        self.assertIn(('Tipo de categoría', 'texto_tipo_categoria'), Maquina.SOLO_EXPORTACION)
        r = self.abre(reverse('maquinas:maquina_exportar') + '?formato=xlsx')
        from io import BytesIO

        from openpyxl import load_workbook
        filas = list(load_workbook(BytesIO(r.content), read_only=True)['Máquinas'].iter_rows(values_only=True))
        titulos = [str(c).removesuffix(' *') for c in filas[0]]
        tipos = {f[titulos.index('Nombre')]: f[titulos.index('Tipo de categoría')] for f in filas[1:]}
        self.assertEqual((tipos[d.pc.nombre], tipos[d.vm.nombre]), ('De usuario', 'Servidor'))


class PerfilesDeAcceso(Cambios):
    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        cls.perfil = cls.d.perfil           # «Switches de planta» (nucleo/pruebas.py)

    def test_formulario_ficha_filtro_y_relacionado(self):
        d = self.d
        self.assertIn('perfil_de_acceso', MaquinaFormulario().fields)
        self.assertIn('perfil_de_acceso', ClusterFormulario().fields)
        Maquina.objects.filter(pk=d.vm.pk).update(perfil_de_acceso=self.perfil)
        Cluster.objects.filter(pk=d.cluster.pk).update(perfil_de_acceso=self.perfil)
        self.assertContains(self.abre(d.vm.get_absolute_url()), 'Switches de planta')
        self.assertContains(self.abre(d.cluster.get_absolute_url()), 'Switches de planta')
        lista = reverse('maquinas:maquina_lista')
        self.assertEqual([m.nombre for m in self.abre(f'{lista}?perfil_de_acceso={self.perfil.pk}').context['table'].data],
                         [d.vm.nombre])
        clusteres = reverse('maquinas:cluster_lista')
        self.assertEqual(list(self.abre(f'{clusteres}?perfil_de_acceso={self.perfil.pk}').context['table'].data),
                         [d.cluster])
        relacionado = {r['texto']: (r['n'], r['url']) for r in
                       self.abre(self.perfil.get_absolute_url()).context['relacionados']}
        self.assertEqual(relacionado['Máquinas'][0], 1)
        self.assertIn(f'perfil_de_acceso={self.perfil.pk}', relacionado['Máquinas'][1])
        self.assertEqual(relacionado['Clústeres'][0], 1)
        # «Añadir» desde la lista filtrada: la máquina nueva ya lleva el perfil
        self.assertIn('perfil_de_acceso', MaquinaFiltro.INICIALES)

    def test_en_la_hoja_por_su_nombre(self):
        importacion, analisis = self.sube({'Máquinas': [['Nombre *', 'Perfil de acceso'],
                                                        [self.d.pc.nombre, 'switches de planta']]})
        fila, = self.filas(analisis)
        self.assertEqual(self.cambios(fila), ['Perfil de acceso: (vacío) → Switches de planta'])
        self.importa(importacion)
        self.assertEqual(Maquina.objects.get(pk=self.d.pc.pk).perfil_de_acceso, self.perfil)

    def test_el_que_no_existe_en_una_hoja_suelta_es_un_error(self):
        _, analisis = self.sube({'Máquinas': [['Nombre *', 'Perfil de acceso'], ['PC-SIN-PERFIL', 'Inventado']]},
                                cambios=False)
        fila, = self.filas(analisis)
        self.assertEqual(fila.estado, 'error')
        self.assertTrue(any(e.startswith('Perfil de acceso: ') and 'créalo antes' in e for e in fila.errores),
                        fila.errores)
        _, analisis = self.sube({'Clústeres': [['Nombre *', 'Plataforma *', 'Perfil de acceso'],
                                               ['Nube nueva', 'Azure', 'Inventado']]}, cambios=False)
        fila, = self.filas(analisis)
        self.assertEqual(fila.estado, 'error')
        self.assertTrue(any(e.startswith('Perfil de acceso: ') and 'créalo antes' in e for e in fila.errores),
                        fila.errores)

    def test_en_el_excel_entero_aviso_y_vacio(self):
        """En una importación todo o nada (varias hojas), un aviso: la celda no cuenta (en lo que ya está, no cambia)."""
        Maquina.objects.filter(pk=self.d.vm.pk).update(perfil_de_acceso=self.perfil)
        importacion, analisis = self.sube({
            'Clústeres': [['Nombre *', 'Plataforma *', 'Perfil de acceso'], ['Nube nueva', 'Azure', 'Inventado']],
            'Máquinas': [['Nombre *', 'Perfil de acceso'], ['PC-SIN-PERFIL', 'Inventado'],
                         [self.d.vm.nombre, 'Otro inventado']]})
        cluster, = self.filas(analisis, 'Clústeres')
        nueva, vm = self.filas(analisis, 'Máquinas')
        for fila in (cluster, nueva, vm):
            self.assertEqual(fila.errores, [])
            self.assertTrue(any(a.startswith('Perfil de acceso: no existe el perfil de acceso') for a in fila.avisos),
                            fila.avisos)
        self.assertEqual((cluster.estado, nueva.estado, vm.estado), ('nueva', 'nueva', 'existe'))
        self.importa(importacion)
        self.assertIsNone(Cluster.objects.get(nombre='Nube nueva').perfil_de_acceso)
        self.assertIsNone(Maquina.objects.get(nombre='PC-SIN-PERFIL').perfil_de_acceso)
        self.assertEqual(Maquina.objects.get(pk=self.d.vm.pk).perfil_de_acceso, self.perfil)

    def test_en_importa_global_aviso_y_vacio(self):
        # un clúster se lee con un perfil de la API de su hipervisor (Cluster.clean), no con uno de SNMP
        from descubrimiento.models import PerfilAcceso
        proxmox = PerfilAcceso.objects.create(nombre='Proxmox de planta', tipo='proxmox', servidor='pve1.example.org',
                                              puerto=8006, espera=10, reintentos=1, usuario='inventario@pve!lectura')
        analisis = proceso.Analisis(excel_con({
            'Clústeres': [['Nombre *', 'Plataforma *', 'Perfil de acceso'], ['Nube global', 'Azure', 'Inventado'],
                          ['Con perfil', 'Proxmox VE', 'Proxmox de planta'],
                          ['Con uno de SNMP', 'Proxmox VE', 'Switches de planta']],
            'Máquinas': [['Nombre *', 'Perfil de acceso'], ['PC-GLOBAL', 'Inventado'],
                         ['PC-GLOBAL-2', 'Switches de planta']]}), grande=True)
        analisis.sin_errores()
        avisos = [a for h in analisis.hojas for f in h.filas for a in f.avisos]
        self.assertEqual(sum(a.startswith('Perfil de acceso: no existe el perfil de acceso «Inventado»') for a in avisos),
                         2)
        self.assertIsNone(Cluster.objects.get(nombre='Nube global').perfil_de_acceso)
        self.assertIsNone(Maquina.objects.get(nombre='PC-GLOBAL').perfil_de_acceso)
        # el que sí está (se crea a mano en la nueva antes de importar), por su nombre
        self.assertEqual(Cluster.objects.get(nombre='Con perfil').perfil_de_acceso, proxmox)
        self.assertEqual(Maquina.objects.get(nombre='PC-GLOBAL-2').perfil_de_acceso, self.perfil)
        # uno de SNMP en un clúster (un Excel de antes de los de hipervisor): un aviso y la celda no cuenta
        self.assertIn('Perfil de acceso: «Switches de planta» es de SNMP v3: un clúster se lee con uno de la API de '
                      'vCenter o de Proxmox VE: se deja vacío.', avisos)
        self.assertIsNone(Cluster.objects.get(nombre='Con uno de SNMP').perfil_de_acceso)

    def test_el_de_otro_tipo_en_una_hoja_suelta_es_un_error(self):
        from descubrimiento.models import PerfilAcceso
        PerfilAcceso.objects.create(nombre='Proxmox de planta', tipo='proxmox', servidor='pve1.example.org',
                                    puerto=8006, espera=10, reintentos=1, usuario='inventario@pve!lectura')
        _, analisis = self.sube({'Clústeres': [['Nombre *', 'Plataforma *', 'Perfil de acceso'],
                                               ['Nube nueva', 'Proxmox VE', 'Switches de planta']]}, cambios=False)
        fila, = self.filas(analisis)
        self.assertEqual(fila.estado, 'error')
        self.assertTrue(any('un clúster se lee con uno de la API de vCenter o de Proxmox VE' in e
                            for e in fila.errores), fila.errores)
        _, analisis = self.sube({'Máquinas': [['Nombre *', 'Perfil de acceso'], ['PC-CON-PVE', 'Proxmox de planta']]},
                                cambios=False)
        fila, = self.filas(analisis)
        self.assertEqual(fila.estado, 'error')
        self.assertTrue(any('va en el clúster, no en una máquina' in e for e in fila.errores), fila.errores)


class EtiquetasDeLosClusteres(PruebaWeb):
    def test_formulario_filtro_ficha_y_plantilla(self):
        from importacion.plantillas import todas
        d = self.d
        etiqueta = Etiqueta.objects.create(nombre='Renovar')
        self.assertIn('etiquetas', ClusterFormulario().fields)
        d.cluster.etiquetas.add(etiqueta)
        clusteres = reverse('maquinas:cluster_lista')
        self.assertEqual(list(self.abre(f'{clusteres}?etiquetas={etiqueta.pk}').context['table'].data), [d.cluster])
        self.assertContains(self.abre(d.cluster.get_absolute_url()), 'Renovar')
        plantilla = next(p for p in todas() if p.modelo == 'maquinas.Cluster')
        self.assertIn('Etiquetas', [c.titulo for c in plantilla.en_fichero])
        self.assertIn('Perfil de acceso', [c.titulo for c in plantilla.en_fichero])
        self.assertIn(('maquinas.Cluster', 'Clústeres'), tablas_con_etiquetas())     # su «Se usa en»


class ComprobacionDeDatos(PruebaWeb):
    def test_los_tres_casos(self):
        d = self.d
        # lo que pudo quedar de antes (la web ya no lo deja): con update, sin pasar por save() ni clean()
        en_pc = Maquina.objects.create(nombre='vm-en-pc', tipo='virtual')
        en_vm = Maquina.objects.create(nombre='vm-en-vm', tipo='virtual')
        Maquina.objects.filter(pk=en_pc.pk).update(host=d.pc)
        Maquina.objects.filter(pk=en_vm.pk).update(host=d.vm)
        Maquina.objects.filter(pk=d.pc.pk).update(cluster=d.cluster)
        norte = Sede.objects.create(nombre='Sede norte')
        Maquina.objects.filter(pk=d.esxi.pk).update(sede=norte)       # su ubicación es de la Sede central
        self.assertEqual([(m.nombre, t) for m, t in comprobaciones.virtuales_mal_alojadas()], [
            ('vm-en-pc', f'Está alojada en «{d.pc}», un equipo de la categoría «Sobremesa», que no es de tipo '
                         'Servidor.'),
            ('vm-en-vm', f'Está alojada en «{d.vm}», otra máquina virtual.')])
        self.assertEqual([m for m, _ in comprobaciones.fisicas_con_cluster_que_no_son_servidores()],
                         [Maquina.objects.get(pk=d.pc.pk)])
        self.assertEqual([m.nombre for m, _ in comprobaciones.ubicaciones_de_otra_sede()], ['esxi01'])
        # las encuentra la comprobación de datos (nucleo/registros.py)
        funciones = {r.funcion for r in registradas()}
        self.assertTrue(set(comprobaciones.COMPROBACIONES) <= funciones)

    def test_sin_nada_que_corregir(self):
        self.assertEqual([f() for f in comprobaciones.COMPROBACIONES], [[], [], []])


class VirtualesEnElClusterDeSuAnfitrion(DesdeLaMigracion):
    """0016: desde 0015, con virtuales creadas como las dejaba la web (el clúster se elegía aparte de «Alojada en»)."""
    ANTES = ('maquinas', '0015_software_del_catalogo')

    def test_hacia_delante_atras_y_otra_vez(self):
        antes, _ = self.migra(self.ANTES)
        Maq, Clu = antes.get_model('maquinas', 'Maquina'), antes.get_model('maquinas', 'Cluster')
        vmware = Clu.objects.create(nombre='VMware CPD', plataforma='vmware')
        proxmox = Clu.objects.create(nombre='Proxmox Planta', plataforma='proxmox')
        host = Maq.objects.create(nombre='esx-cpd', tipo='fisica', cluster=vmware)
        sin_cluster = Maq.objects.create(nombre='hv-suelto', tipo='fisica')
        distinta = Maq.objects.create(nombre='vm-distinta', tipo='virtual', host=host, cluster=proxmox,
                                      comentarios='En producción')
        vacia = Maq.objects.create(nombre='vm-vacia', tipo='virtual', host=host)
        de_suelto = Maq.objects.create(nombre='vm-de-suelto', tipo='virtual', host=sin_cluster, cluster=vmware)
        bien = Maq.objects.create(nombre='vm-bien', tipo='virtual', host=host, cluster=vmware)
        nube = Maq.objects.create(nombre='vm-nube', tipo='virtual', cluster=proxmox)

        _, salida = self.migra()
        m = {x.pk: x for x in Maquina.objects.select_related('cluster')}
        self.assertEqual(m[distinta.pk].cluster.nombre, 'VMware CPD')
        self.assertEqual(m[distinta.pk].comentarios, 'En producción\n\nSu clúster era «Proxmox Planta»: ahora es el de '
                                                     'su anfitrión «esx-cpd», «VMware CPD» (migración).')
        self.assertEqual((m[vacia.pk].cluster.nombre, m[vacia.pk].comentarios), ('VMware CPD', ''))
        self.assertEqual((m[de_suelto.pk].cluster, m[de_suelto.pk].comentarios),
                         (None, 'Su clúster era «VMware CPD»: ahora no tiene, como su anfitrión «hv-suelto» '
                                '(migración).'))
        self.assertEqual((m[bien.pk].cluster.nombre, m[nube.pk].cluster.nombre), ('VMware CPD', 'Proxmox Planta'))
        self.assertIn('3 cambiadas (2 tenían otro', salida.getvalue())
        # los campos nuevos, vacíos
        self.assertEqual({x.perfil_de_acceso_id for x in m.values()}, {None})
        # el cambio, en su historial, de la mano de «Migración»
        historial = eventos(m[distinta.pk])
        self.assertEqual((historial[0]['quien'], {str(c[0]) for c in historial[0]['cambios']}),
                         ('Migración', {'Clúster', 'Comentarios'}))
        self.assertEqual(len(eventos(m[bien.pk])), 1)                       # solo el alta

        # hacia atrás no cambia nada; otra vez hacia delante, sin repetir la nota
        self.migra(self.ANTES)
        self.migra()
        self.assertEqual(Maquina.objects.get(pk=distinta.pk).comentarios, m[distinta.pk].comentarios)
        self.assertEqual(len(eventos(Maquina.objects.get(pk=distinta.pk))), 2)
