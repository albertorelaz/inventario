"""
Pruebas de las máquinas: las comprobaciones, lo que impide la base de datos, las MACs escritas de cualquier forma,
la ficha (tarjetas Usuario, Aplicaciones, IPs y MACs; pestañas) y las listas (títulos, filtros).
"""
from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction
from django.urls import reverse

from nucleo.pruebas import PruebaWeb
from ubicaciones.models import Sede

from .models import MAC, CategoriaMaquina, Maquina, Modelo


def errores(objeto):
    """Los errores de clean() de un objeto, por campo."""
    try:
        objeto.clean()
    except ValidationError as e:
        return e.message_dict
    return {}


def pestanas(objeto):
    return {clave: n for clave, _, _, n in objeto.pestanas_extra()}


class Comprobaciones(PruebaWeb):
    def copia(self, maquina):
        return Maquina.objects.get(pk=maquina.pk)

    def test_alojada(self):
        vm = self.copia(self.d.vm)
        vm.host_id = vm.pk
        self.assertIn('sí misma', errores(vm)['host'][0])
        pc = self.copia(self.d.pc)
        pc.host = self.d.esxi
        self.assertIn('Solo una máquina virtual', errores(pc)['host'][0])

    def test_ubicacion_y_sede(self):
        pc = self.copia(self.d.pc)
        pc.sede, pc.ubicacion = Sede.objects.create(nombre='Otra sede'), self.d.cpd
        self.assertEqual(errores(pc)['ubicacion'], ['Esa ubicación es de otra sede.'])
        nueva = Maquina(nombre='nueva', ubicacion=self.d.cpd)
        self.assertEqual(errores(nueva), {})
        self.assertEqual(nueva.sede_id, self.d.sede.pk)            # la sede sale de la ubicación

    def test_ip_principal_de_otra_maquina(self):
        pc = self.copia(self.d.pc)
        pc.ip_principal = self.d.ip_vm
        self.assertEqual(errores(pc)['ip_principal'], ['Tiene que ser una IP de esta máquina.'])
        nueva = Maquina(nombre='nueva', ip_principal=self.d.ip_pc)  # aún sin guardar: no puede tener IP principal
        self.assertIn('ip_principal', errores(nueva))

    def test_lo_que_impide_la_base_de_datos(self):
        d = self.d
        casos = {
            'física alojada en otra': lambda: Maquina.objects.create(nombre='x', tipo='fisica', host=d.esxi),
            'MAC repetida (escrita de otra forma)': lambda: MAC.objects.create(direccion='02-AA-BB-CC-DD-01'),
            'modelo repetido': lambda: Modelo.objects.create(fabricante=d.dell, nombre='OptiPlex 7010'),
            'categoría repetida': lambda: CategoriaMaquina.objects.create(nombre='Surface', tipo='usuario'),
        }
        for caso, crear in casos.items():
            with self.subTest(caso), self.assertRaises(IntegrityError), transaction.atomic():
                crear()


class Modelos(PruebaWeb):
    def test_macs(self):
        m = MAC.objects.create(direccion='0A00.0000.0001')
        m = MAC.objects.get(pk=m.pk)
        self.assertEqual((m.direccion, str(m)), ('0a:00:00:00:00:01', '0A:00:00:00:00:01'))
        self.assertEqual(self.d.pc.direcciones_mac(), {'02:aa:bb:cc:dd:01'})
        MAC.objects.create(direccion='02:aa:bb:cc:dd:09', maquina=self.d.pc, descripcion='wifi')   # una segunda tarjeta
        self.assertEqual(self.d.pc.direcciones_mac(), {'02:aa:bb:cc:dd:01', '02:aa:bb:cc:dd:09'})

    def test_usuarios_y_textos(self):
        self.assertEqual(self.d.pc.usuarios(), [self.d.lucia])
        self.assertEqual(self.d.vm.usuarios(), [])
        self.assertEqual(str(self.d.modelo_pc), 'Dell OptiPlex 7010')
        self.assertEqual(self.d.pc.color_estado(), 'green')

    def test_pestanas(self):
        # la de certificados solo sale en las máquinas que tienen alguno; la de puertos abiertos, siempre
        self.assertEqual(pestanas(self.d.pc), {'ips': 1, 'macs': 1, 'puertos': 0, 'licencias': 1})
        self.assertEqual(pestanas(self.d.vm), {'ips': 1, 'macs': 1, 'puertos': 0, 'licencias': 1, 'certificados': 1})

    def test_las_categorias_de_los_datos_iniciales(self):
        self.assertTrue(CategoriaMaquina.objects.filter(nombre='Surface', tipo='usuario').exists())


class Ficha(PruebaWeb):
    def test_pc_con_su_usuaria(self):
        r = self.abre(self.d.pc.get_absolute_url())
        self.assertTrue(r.context['tarjeta_usuario'])
        self.assertEqual(r.context['asignaciones'], [self.d.asignacion])
        self.assertIn(f'&rol={self.d.rol_usuario.pk}', r.context['url_asignar'])   # "Asignar" ya lleva el rol Usuario
        self.assertContains(r, 'lucia.pruebas')

    def test_vm_con_su_aplicacion(self):
        r = self.abre(self.d.vm.get_absolute_url())
        self.assertTrue(r.context['tarjeta_aplicaciones'])
        self.assertEqual(r.context['despliegues'], [self.d.despliegue])
        self.assertContains(r, 'Credenciales admin')

    def test_host_con_sus_vms(self):
        r = self.abre(self.d.esxi.get_absolute_url())
        self.assertEqual((r.context['alojadas'], r.context['n_alojadas']), ([self.d.vm], 1))

    def test_ips_y_macs(self):
        r = self.abre(self.d.vm.get_absolute_url())
        self.assertEqual((r.context['ips'], r.context['macs']), ([self.d.ip_vm], [self.d.mac_vm]))
        self.assertContains(r, 'principal')                       # su IP principal va marcada
        for url in (r.context['url_nueva_ip'], r.context['url_nueva_mac']):
            self.assertIn(f'?maquina={self.d.vm.pk}&volver=', url)
            self.assertEqual(self.abre(url).context['form'].initial['maquina'], str(self.d.vm.pk))


class Listas(PruebaWeb):
    def lista(self, consulta=''):
        return self.abre(reverse('maquinas:maquina_lista') + consulta)

    def filtra(self, consulta):
        return set(self.lista(consulta).context['filter'].qs)

    def test_titulos(self):
        self.assertEqual(self.lista().context['titulo'], 'Máquinas')
        self.assertEqual(self.lista('?tipo=fisica').context['titulo'], 'Equipos físicos')
        self.assertEqual(self.lista('?tipo=virtual&categoria_nombre=VDI').context['titulo'], 'VDI (máquinas virtuales)')
        r = self.lista('?categoria_nombre=Hipervisor')
        self.assertEqual(r.context['titulo'], 'Hipervisor')
        # «Añadir» desde la lista de una categoría: con la categoría ya puesta
        self.assertIn(f'categoria={self.d.categorias["Hipervisor"].pk}', r.context['url_nuevo'])

    def test_filtros(self):
        d = self.d
        self.assertEqual(self.filtra('?sin_usuario=true'), {d.esxi, d.vm})
        self.assertEqual(self.filtra('?sin_usuario=false'), {d.pc})
        self.assertEqual(self.filtra('?q=lucia'), {d.pc})                     # por el login de su usuaria
        self.assertEqual(self.filtra('?q=administrador'), {d.vm})             # por la cuenta de administrador
        self.assertEqual(self.filtra(f'?host={d.esxi.pk}'), {d.vm})
        self.assertEqual(self.filtra('?categoria_nombre=sobremesa'), {d.pc})        # sin distinguir mayúsculas

    def test_columna_usuario(self):
        self.assertContains(self.lista('?tipo=fisica'), 'lucia.pruebas')

    def test_buscar_macs(self):
        url = reverse('maquinas:mac_lista')
        self.assertEqual(set(self.abre(url + '?q=02aa.bbcc').context['filter'].qs), {self.d.mac_pc, self.d.mac_vm})
        self.assertEqual(set(self.abre(url + '?q=srv-web').context['filter'].qs), {self.d.mac_vm})


class Accesos(PruebaWeb):
    def test_en_la_ficha_de_su_maquina(self):
        from .models import Acceso
        Acceso.objects.create(maquina=self.d.esxi, tipo='gestion', direccion='https://10.20.0.5', descripcion='iDRAC')
        Acceso.objects.create(maquina=self.d.esxi, tipo='ssh', direccion='ssh://esxi01')
        r = self.abre(self.d.esxi.get_absolute_url())
        self.assertEqual([a.get_tipo_display() for a in r.context['accesos']], ['iDRAC / iLO / IPMI', 'SSH'])
        self.assertContains(r, 'href="https://10.20.0.5" target="_blank"')      # la web, como enlace
        self.assertNotContains(r, 'href="ssh://esxi01"')                         # el SSH, como texto
        self.assertIn(f'?maquina={self.d.esxi.pk}', r.context['url_nuevo_acceso'])

    def test_la_ip_tiene_que_ser_de_su_maquina(self):
        from .models import Acceso
        acceso = Acceso(maquina=self.d.esxi, tipo='web', direccion='https://x', ip=self.d.ip_pc)
        self.assertIn('ip', errores(acceso))
