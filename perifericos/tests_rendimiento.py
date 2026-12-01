"""
Rendimiento de los periféricos: la lista (todas y por tipo) y el historial de un periférico que ha cambiado mucho de
manos hacen las mismas consultas con N filas que con 3N.
"""
from datetime import timedelta

import pghistory
from django.contrib.auth import get_user_model
from django.urls import reverse
from django.utils import timezone

from maquinas.models import Maquina
from nucleo.models import Proveedor
from nucleo.pruebas import ConsultasFijas
from personas.models import Contacto, GrupoContactos

from .models import Periferico


class Paginas(ConsultasFijas):
    def crea(self, desde, cuantas):
        d = self.d
        for i in range(desde, desde + cuantas):
            persona = Contacto.objects.create(nombre=f'Persona {i}', login=f'persona.{i}')
            grupo = GrupoContactos.objects.create(nombre=f'Grupo {i}')
            persona.grupos.add(grupo)
            # cada uno con su departamento, su máquina, su proveedor y los campos de su tipo (Pulgadas, Resolución)
            maquina = Maquina.objects.create(nombre=f'PC-R{i}', tipo='fisica')
            proveedor = Proveedor.objects.create(nombre=f'Proveedor {i}')
            Periferico.objects.create(tipo=(d.tipo_monitor, d.tipo_camara)[i % 2], modelo=d.modelo_monitor,
                                      num_serie=f'S-{i}', responsable=persona, departamento=grupo, conectado_a=maquina,
                                      proveedor=proveedor, ubicacion=d.cpd, fin_garantia=timezone.localdate(),
                                      ultima_verificacion=timezone.localdate() - timedelta(days=400 * (i % 2)),
                                      campos_extra={'color': 'Negro', 'pulgadas': '24', 'resolucion': '1920×1080'})

    def test_listas(self):
        lista = reverse('perifericos:periferico_lista')
        monitor = self.d.tipo_monitor.pk
        self.no_crecen([lista, f'{lista}?tipo={monitor}', f'{lista}?sort=periferico', f'{lista}?q=s-',
                        f'{lista}?sin_verificar=true&garantia=pronto', f'{lista}?sede={self.d.sede.pk}',
                        f'{lista}?sort=ultima_verificacion'], self.crea)

    def test_ficha(self):
        def crea(desde, cuantas):
            for i in range(desde, desde + cuantas):
                self.d.lucia.grupos.add(GrupoContactos.objects.create(nombre=f'Grupo {i}'))
        self.no_crecen([self.d.monitor.get_absolute_url()], crea)

    def test_exportar(self):
        from nucleo.models import CampoPersonalizado
        CampoPersonalizado.objects.create(tabla='perifericos.Periferico', nombre='Color')
        exportar = reverse('perifericos:periferico_exportar')
        self.no_crecen([f'{exportar}?formato=csv', f'{exportar}?tipo={self.d.tipo_monitor.pk}&formato=xlsx'], self.crea)

    def test_historial_de_un_periferico_que_cambia_de_manos(self):
        monitor = self.d.monitor

        def crea(desde, cuantas):
            # cada cambio, de una cuenta distinta y a una persona distinta: el historial busca sus nombres de una vez
            for i in range(desde, desde + cuantas):
                cuenta = get_user_model().objects.create_user(f'tecnico{i}', '', None)
                with pghistory.context(user=cuenta.pk, motivo='Cambio de puesto'):
                    monitor.responsable = Contacto.objects.create(nombre=f'Persona {i}', login=f'persona.{i}')
                    monitor.estado = ('en_uso', 'almacen')[i % 2]
                    monitor.save()
        self.no_crecen([reverse('perifericos:periferico_historial', args=[monitor.pk]), monitor.get_absolute_url()], crea)
