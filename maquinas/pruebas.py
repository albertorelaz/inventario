"""
Para las pruebas de las migraciones de las máquinas: DesdeLaMigracion devuelve la base de pruebas a una migración de
entonces, para crear los datos con los modelos de aquel momento (como los dejaba la web), y la migra otra vez hasta el
final.
"""
import io
from contextlib import redirect_stdout

from django.db import connection
from django.db.migrations.executor import MigrationExecutor
from django.db.migrations.loader import MigrationLoader
from django.test import TransactionTestCase


class DesdeLaMigracion(TransactionTestCase):
    """La base de pruebas, devuelta a una migración de las máquinas, con datos creados con los modelos de entonces;
    migrada otra vez hasta el final."""
    serialized_rollback = True      # lo que trae la instalación (las categorías) vuelve al acabar

    @classmethod
    def _fixture_setup(cls):
        """Lo que trae la instalación vuelve con su id, y eso no mueve las secuencias: si una prueba anterior
        recreó una tabla (otra que migra desde cero, como la de los tipos de contenido), la siguiente fila que se cree
        tomaría un id que ya está. Se ponen al día todas después de devolverlo."""
        super()._fixture_setup()
        from django.apps import apps
        from django.core.management.color import no_style
        with connection.cursor() as cursor:
            for sql in connection.ops.sequence_reset_sql(no_style(), apps.get_models(include_auto_created=True)):
                cursor.execute(sql)

    def migra(self, destino=None):
        """Hasta destino (una migración o una lista, de varias apps; o todo hasta el final), sin la salida de las
        migraciones; con destino, los modelos de entonces (los de lo que ha quedado aplicado: volver a una migración
        de una app deshace también las de otras que dependen de las siguientes). Devuelve (modelos, lo que han
        escrito)."""
        ejecutor = MigrationExecutor(connection)
        hojas = ejecutor.loader.graph.leaf_nodes()
        salida = io.StringIO()
        destinos = [] if destino is None else [destino] if isinstance(destino[0], str) else list(destino)
        with redirect_stdout(salida):
            ejecutor.migrate(destinos or hojas)
        if destinos:
            cargador = MigrationLoader(connection)
            return cargador.project_state(list(cargador.applied_migrations)).apps, salida
        return None, salida
