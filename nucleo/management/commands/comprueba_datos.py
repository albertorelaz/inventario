"""
La comprobación de datos por consola: cada comprobación apuntada (nucleo/registros.py) con su número y su lista, cada
fila con la dirección de la ficha de su objeto. Es lo mismo que enseña Administración → Comprobación de datos, sin
cortar las listas.

Si alguna falla, las demás salen igual y la orden acaba con error (código 1), para que se note en un cron.
"""
from django.core.management.base import BaseCommand, CommandError

from nucleo.registros import comprueba


class Command(BaseCommand):
    help = 'Lista lo que hay que mirar a mano en los datos (lo de cada app: nucleo/registros.py).'

    def handle(self, **opciones):
        resultados = comprueba()
        fallos = 0
        for r in resultados:
            if r.error:
                fallos += 1
                self.stdout.write(self.style.ERROR(f'{r.titulo}: ha fallado ({r.error})'))
                continue
            self.stdout.write(self.style.MIGRATE_HEADING(f'{r.titulo}: {r.n}'))
            for f in r.filas:
                objeto = f'{f.tipo} «{f.objeto}»'.strip() if f.objeto is not None else ''
                donde = f' ({f.url})' if f.url else ''
                self.stdout.write(f'  - {objeto}{donde}: {f.texto}' if objeto else f'  - {f.texto}')
        total, n = sum(r.n for r in resultados), len(resultados)
        self.stdout.write(f'{n} comprobaci{"ones" if n != 1 else "ón"}, {total} fila{"s" if total != 1 else ""} que '
                          'mirar.')
        if fallos:
            raise CommandError(f'{fallos} comprobaci{"ones han" if fallos != 1 else "ón ha"} fallado (más arriba).')
