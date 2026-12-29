"""
manage.py clasifica_webs: vuelve a clasificar todas las apps encontradas con lo guardado de cada una (su título, su
servidor, sus pistas, el certificado que enseña, lo que dijo su gestión remota: escaner/clasificacion.py), sin
conectarse a nada, y asocia las gestiones remotas a su máquina cuando su nº de serie es el de una sola
(descubrimiento/gestion.py). Lo que asoció o descartó una persona no se toca. Firmado por «clasifica_webs» en el
historial de cada web que cambia. Sirve después de cambiar las reglas (escaner/huellas_web.py) o los nº de serie de
las máquinas; sin él, el escaneo de puertos clasifica en cada pasada las que aún no lo están y vuelve a clasificar las
que lee.

--simular: no guarda nada; solo dice cuántas habría de cada categoría y producto, cuántas cambiarían y cuántas siguen
sin clasificar (las que nunca han respondido como web). Sin IPs ni nombres: se puede pegar en cualquier sitio.

Va con la cuenta del escáner (el contenedor descubrimiento): docker compose exec descubrimiento python manage.py
clasifica_webs --simular
"""
from django.core.management.base import BaseCommand

from escaner import huellas_web
from escaner.clasificacion import reclasifica


class Command(BaseCommand):
    help = 'Vuelve a clasificar las apps encontradas con lo guardado (--simular: solo los totales).'

    def add_arguments(self, parser):
        parser.add_argument('--simular', action='store_true',
                            help='No guarda nada: solo los totales por categoría y producto.')

    def handle(self, *args, **opciones):
        simular = opciones['simular']
        totales, sin, cambian, asociadas = reclasifica(simular=simular)
        n = sum(sum(p.values()) for p in totales.values())
        self.stdout.write(f'{n} apps encontradas clasificadas{" (simulado: no se guarda nada)" if simular else ""}:')
        for clave, texto in huellas_web.CATEGORIAS.items():
            productos = totales.get(clave)
            if not productos:
                continue
            self.stdout.write(f'  {texto}: {sum(productos.values())}')
            for producto, cuantas in sorted(productos.items(), key=lambda p: (-p[1], p[0])):
                if producto:
                    self.stdout.write(f'    {producto}: {cuantas}')
        self.stdout.write(f'Sin clasificar (nunca han respondido como web): {sin}')
        self.stdout.write(f'{"Cambiarían" if simular else "Han cambiado"}: {cambian}')
        if not simular:
            self.stdout.write(f'Asociadas a su máquina por su nº de serie: {asociadas}')
