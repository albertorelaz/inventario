"""
Rendimiento de las páginas de máquinas: las consultas de las listas y de la ficha no crecen con las filas que
enseñan (N filas y 3N filas, las mismas consultas).
"""
import ipaddress
from datetime import timedelta

from django.urls import reverse
from django.utils import timezone

from nucleo.models import Ajustes
from nucleo.pruebas import ConsultasFijas
from personas.models import Contacto

from .models import MAC, Acceso, CategoriaMaquina, Maquina


def crea_maquinas(d, desde, cuantas):
    """PCs con todo lo que enseñan sus listas (responsable, IP principal, MAC, acceso, etiqueta, modelo, ubicación) y
    máquinas virtuales alojadas en el ESXi de los datos de ejemplo."""
    from red.models import DireccionIP
    for i in range(desde, desde + cuantas):
        persona = Contacto.objects.create(nombre=f'Persona {i}', login=f'persona.{i}')
        pc = Maquina.objects.create(nombre=f'PC-RENDIMIENTO-{i:03d}', categoria=d.categorias['Sobremesa'], sede=d.sede,
                                    ubicacion=d.cpd, modelo=d.modelo_pc, sistema_operativo=d.debian,
                                    campos_extra={'extension': f'{1000 + i}'}, responsable=persona)
        pc.etiquetas.add(d.etiqueta)
        MAC.objects.create(direccion=f'02:00:00:00:{i // 256:02x}:{i % 256:02x}', maquina=pc)
        Acceso.objects.create(maquina=pc, tipo='rdp', direccion=f'rdp://pc{i}.example.org')
        pc.ip_principal = DireccionIP.objects.create(direccion=ipaddress.ip_interface(f'10.20.0.{i + 20}/23'), maquina=pc,
                                                     ultima_respuesta=timezone.now() - timedelta(minutes=i))
        pc.save()
        # una de cada tres, retirada (con su fecha de baja) y vista por el escáner
        if i % 3 == 0:
            pc.estado, pc.visto_por_ultima_vez = 'retirada', timezone.now() - timedelta(days=i)
            pc.save()
        vm = Maquina.objects.create(nombre=f'vm-rendimiento-{i:03d}', tipo='virtual', categoria=d.categorias['Servidor'],
                                    cluster=d.cluster, host=d.esxi, cpu=2, memoria_mb=4096)
        vm.ip_principal = DireccionIP.objects.create(direccion=ipaddress.ip_interface(f'10.20.1.{i + 100}/23'), maquina=vm)
        vm.save()


class Listas(ConsultasFijas):
    def test_maquinas(self):
        lista = reverse('maquinas:maquina_lista')
        self.no_crecen([lista, f'{lista}?tipo=fisica', f'{lista}?tipo=virtual', f'{lista}?categoria_nombre=Sobremesa',
                        f'{lista}?sort=ip_principal', f'{lista}?q=rendimiento', f'{lista}?per_page=200',
                        f'{lista}?estado=todas', f'{lista}?estado=retirada', f'{lista}?sort=-visto&estado=todas',
                        # los filtros de la lista, con sus desplegables y sus etiquetas
                        f'{lista}?tipo_categoria=usuario&sede={self.d.sede.pk}&sistema_operativo={self.d.debian.pk}',
                        f'{lista}?ubicacion={self.d.cpd.pk}&garantia=vigente&sin_responsable=false'
                        f'&departamento={self.d.grupo.pk}',
                        f'{lista}?sede_responsable={self.d.sede.pk}&criticidad=alta&sin_ip=false&sort=sede'],
                       lambda desde, cuantas: crea_maquinas(self.d, desde, cuantas))

    def test_macs_y_accesos(self):
        self.no_crecen([reverse('maquinas:mac_lista'), reverse('maquinas:acceso_lista')],
                       lambda desde, cuantas: crea_maquinas(self.d, desde, cuantas))

    def test_categorias_con_su_numero_de_maquinas(self):
        def crea(desde, cuantas):
            for i in range(desde, desde + cuantas):
                categoria = CategoriaMaquina.objects.create(nombre=f'Categoría {i}', tipo='usuario')
                Maquina.objects.create(nombre=f'equipo-{i}', categoria=categoria)
        lista = reverse('maquinas:categoriamaquina_lista')
        Ajustes.objects.update_or_create(pk=1, defaults={'usa_vrf': True})   # sin «Usa VRF», las de VRF dan 404
        # y el menú, que tiene una opción por categoría
        self.no_crecen([lista, reverse('inicio'), reverse('red:vrf_lista')], crea)
        tabla = self.abre(lista).context['table']
        self.assertEqual({fila.get_cell('maquinas') for fila in tabla.paginated_rows
                          if fila.record.nombre.startswith('Categoría')}, {1})


class Exportar(ConsultasFijas):
    def test_csv_y_excel_de_todas_y_de_una_categoria(self):
        from nucleo.models import CampoPersonalizado
        CampoPersonalizado.objects.create(tabla='maquinas.Maquina', nombre='Extensión', en_lista=True)
        exportar = reverse('maquinas:maquina_exportar')
        self.no_crecen([f'{exportar}?formato=csv', f'{exportar}?formato=xlsx', f'{exportar}?categoria_nombre=Sobremesa&formato=csv',
                        f'{exportar}?categoria_nombre=Servidor&formato=xlsx', reverse('maquinas:mac_exportar') + '?formato=csv',
                        reverse('maquinas:acceso_exportar') + '?formato=csv',
                        f'{exportar}?categoria_nombre=Sobremesa&estado=todas&formato=xlsx'],
                       lambda desde, cuantas: crea_maquinas(self.d, desde, cuantas))


class Ficha(ConsultasFijas):
    def test_host_con_sus_maquinas_virtuales(self):
        esxi = self.d.esxi
        self.no_crecen([esxi.get_absolute_url(), reverse('maquinas:maquina_historial', args=[esxi.pk]),
                        reverse('red:direccionip_lista') + f'?maquina={esxi.pk}'],
                       lambda desde, cuantas: crea_maquinas(self.d, desde, cuantas))
