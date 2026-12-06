"""LecturaSNMP.direcciones: None si aún no se han guardado, [] si la última lectura buena no tenía ninguna.

Las lecturas que había al añadirlas (0006) se quedaron con [] sin haberlas leído: pasan a None, como las que aún no
han ido bien. Una lectura buena posterior que de verdad no tuviera ninguna vuelve a guardar [] en la siguiente ronda
en la que se lea bien; hasta entonces cuenta como sin guardar (red/snmp.py).

En sprint-integracion era la 0007_direcciones_sin_guardar, detrás de la 0006 (en producción no ha estado). Una base
que ya la pasó con ese nombre (de desarrollo o de pruebas) tiene sus [] de lecturas buenas sin ninguna: no se tocan, y
su fila de aquel nombre en django_migrations se quita (la de esta la sustituye; así, de vuelta y otra vez hacia
delante, como cualquier otra base).
"""
from django.db import migrations, models
from django.db.migrations.recorder import MigrationRecorder

EN_SPRINT_INTEGRACION = '0007_direcciones_sin_guardar'


def sin_guardar(apps, schema_editor):
    pasada = MigrationRecorder(schema_editor.connection).migration_qs.filter(app='escaner', name=EN_SPRINT_INTEGRACION)
    if pasada.exists():
        pasada.delete()
        return
    LecturaSNMP = apps.get_model('escaner', 'LecturaSNMP')
    LecturaSNMP.objects.filter(direcciones=[]).update(direcciones=None)


def vacias(apps, schema_editor):
    LecturaSNMP = apps.get_model('escaner', 'LecturaSNMP')
    LecturaSNMP.objects.filter(direcciones__isnull=True).update(direcciones=[])


class Migration(migrations.Migration):

    dependencies = [
        ("escaner", "0008_puertas_sin_cambiar"),
    ]

    operations = [
        migrations.AlterField(
            model_name="lecturasnmp",
            name="direcciones",
            field=models.JSONField(
                blank=True,
                default=None,
                help_text="Las del equipo en la última lectura buena, con su prefijo.",
                null=True,
                verbose_name="direcciones propias",
            ),
        ),
        migrations.RunPython(sin_guardar, vacias),
    ]
