"""
La fila de Ajustes (pk=1) con la que empieza toda instalación: los valores por defecto de cada campo y un
identificador de la instalación nuevo (el de la columna ID de las exportaciones). Si ya está, no se toca: ni sus
valores ni su identificador. Su alta queda en el historial de los Ajustes, sin contexto.

Va sola (sin cambios de tablas) para que su alta, con el trigger del historial, no comparta transacción con los
CREATE y ALTER TABLE de 0001. Hacia atrás no hace nada: la tabla desaparece al deshacer 0001.
"""
import uuid

from django.db import migrations


def crea_la_fila(apps, schema_editor):
    Ajustes = apps.get_model('nucleo', 'Ajustes')
    if not Ajustes.objects.exists():
        Ajustes.objects.create(pk=1, id_instalacion=uuid.uuid4())


class Migration(migrations.Migration):

    dependencies = [
        ('nucleo', '0001_initial'),
    ]

    operations = [
        migrations.RunPython(crea_la_fila, migrations.RunPython.noop),
    ]
