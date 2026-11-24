"""
Rendimiento de las páginas de personas: las listas de usuarios, departamentos y asignaciones y la ficha de una
persona (sus máquinas y sus periféricos) hacen las mismas consultas con N filas que con 3N.
"""
from django.urls import reverse

from maquinas.models import Maquina
from nucleo.pruebas import ConsultasFijas
from perifericos.models import Periferico

from .models import Asignacion, Contacto, GrupoContactos


class Paginas(ConsultasFijas):
    def crea(self, desde, cuantas, persona=None):
        """Personas con su departamento, dos máquinas y un monitor (o todo eso para `persona`)."""
        d = self.d
        for i in range(desde, desde + cuantas):
            grupo = GrupoContactos.objects.create(nombre=f'Departamento {i}', padre=d.grupo)
            c = persona or Contacto.objects.create(nombre=f'Persona {i}', login=f'persona.{i}')
            c.grupos.add(grupo)
            for k, categoria in enumerate(('Sobremesa', 'Portátil')):
                m = Maquina.objects.create(nombre=f'PC-{i}-{k}', categoria=d.categorias[categoria], cluster=d.cluster)
                Asignacion.objects.create(contacto=c, maquina=m, rol=d.rol_usuario)
            Periferico.objects.create(tipo='monitor', modelo=d.modelo_monitor, num_inventario=f'MON-{i}', usuario=c)

    def test_listas(self):
        self.no_crecen([reverse('personas:contacto_lista'), reverse('personas:contacto_lista') + '?q=persona',
                        reverse('personas:grupocontactos_lista'), reverse('personas:asignacion_lista'),
                        reverse('personas:asignacion_lista') + '?sort=contacto'], self.crea)

    def test_exportar(self):
        self.no_crecen([reverse('personas:contacto_exportar') + '?formato=csv',
                        reverse('personas:contacto_exportar') + '?formato=xlsx',
                        reverse('personas:asignacion_exportar') + '?formato=csv',
                        reverse('personas:grupocontactos_exportar') + '?formato=csv'], self.crea)

    def test_ficha_de_una_persona_con_muchas_maquinas_y_perifericos(self):
        lucia = self.d.lucia
        self.no_crecen([lucia.get_absolute_url(), reverse('personas:asignacion_lista') + f'?contacto={lucia.pk}',
                        reverse('perifericos:periferico_lista') + f'?usuario={lucia.pk}',
                        reverse('personas:contacto_historial', args=[lucia.pk])],
                       lambda desde, cuantas: self.crea(desde, cuantas, persona=lucia))
