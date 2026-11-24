"""
Rendimiento de los periféricos: la lista (todas y por tipo) y el historial de un periférico que ha cambiado mucho de
manos hacen las mismas consultas con N filas que con 3N.
"""
import pghistory
from django.contrib.auth import get_user_model
from django.urls import reverse

from nucleo.pruebas import ConsultasFijas
from personas.models import Contacto

from .models import Periferico


class Paginas(ConsultasFijas):
    def crea(self, desde, cuantas):
        d = self.d
        for i in range(desde, desde + cuantas):
            persona = Contacto.objects.create(nombre=f'Persona {i}', login=f'persona.{i}')
            Periferico.objects.create(tipo=('monitor', 'camara')[i % 2], modelo=d.modelo_monitor, num_serie=f'S-{i}',
                                      usuario=persona, ubicacion=d.cpd, pulgadas=24, campos_extra={'color': 'Negro'})

    def test_listas(self):
        lista = reverse('perifericos:periferico_lista')
        self.no_crecen([lista, f'{lista}?tipo=monitor', f'{lista}?sort=periferico', f'{lista}?q=s-'], self.crea)

    def test_exportar(self):
        from nucleo.models import CampoPersonalizado
        CampoPersonalizado.objects.create(tabla='perifericos.Periferico', nombre='Color')
        exportar = reverse('perifericos:periferico_exportar')
        self.no_crecen([f'{exportar}?formato=csv', f'{exportar}?tipo=monitor&formato=xlsx'], self.crea)

    def test_historial_de_un_periferico_que_cambia_de_manos(self):
        monitor = self.d.monitor

        def crea(desde, cuantas):
            # cada cambio, de una cuenta distinta y a una persona distinta: el historial busca sus nombres de una vez
            for i in range(desde, desde + cuantas):
                cuenta = get_user_model().objects.create_user(f'tecnico{i}', '', None)
                with pghistory.context(user=cuenta.pk, motivo='Cambio de puesto'):
                    monitor.usuario = Contacto.objects.create(nombre=f'Persona {i}', login=f'persona.{i}')
                    monitor.estado = ('en_uso', 'almacen')[i % 2]
                    monitor.save()
        self.no_crecen([reverse('perifericos:periferico_historial', args=[monitor.pk]), monitor.get_absolute_url()], crea)
