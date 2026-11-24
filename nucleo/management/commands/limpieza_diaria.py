"""
La limpieza diaria: hace todas las limpiezas apuntadas (nucleo/registros.py: las importaciones que nadie importó, lo
que el descubrimiento ya no ve...) y dice cuántas filas ha borrado o descartado cada una. Se lanza una vez al día.

Si alguna falla, se deshace solo lo suyo, las demás se hacen igual y la orden acaba con error (código 1).
"""
from django.core.management.base import BaseCommand, CommandError

from nucleo.registros import limpia


class Command(BaseCommand):
    help = 'Borra lo que ya no hace falta guardar (las limpiezas de cada app: nucleo/registros.py).'

    def handle(self, **opciones):
        resultados = limpia()
        fallos = 0
        for r in resultados:
            if r.error:
                fallos += 1
                self.stdout.write(self.style.ERROR(f'{r.titulo}: ha fallado ({r.error})'))
            else:
                self.stdout.write(f'{r.titulo}: {r.n} fila{"s" if r.n != 1 else ""}')
        total, n = sum(r.n for r in resultados), len(resultados)
        self.stdout.write(f'Limpieza diaria: {total} fila{"s" if total != 1 else ""} en {n} '
                          f'limpieza{"s" if n != 1 else ""}.')
        if fallos:
            raise CommandError(f'{fallos} limpieza{"s han" if fallos != 1 else " ha"} fallado (más arriba).')
