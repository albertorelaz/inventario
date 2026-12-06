"""LecturaSNMP.direcciones: None si aún no se han guardado, [] si la última lectura buena no tenía ninguna.

Las lecturas que había al añadirlas (0006) se quedaron con [] sin haberlas leído: pasan a None, como las que aún no
han ido bien. Una lectura buena posterior que de verdad no tuviera ninguna vuelve a guardar [] en la siguiente ronda
en la que se lea bien; hasta entonces cuenta como sin guardar (red/snmp.py).
"""
from django.db import migrations, models


def sin_guardar(apps, schema_editor):
    LecturaSNMP = apps.get_model('escaner', 'LecturaSNMP')
    LecturaSNMP.objects.filter(direcciones=[]).update(direcciones=None)


def vacias(apps, schema_editor):
    LecturaSNMP = apps.get_model('escaner', 'LecturaSNMP')
    LecturaSNMP.objects.filter(direcciones__isnull=True).update(direcciones=[])


class Migration(migrations.Migration):

    dependencies = [
        ("escaner", "0006_direcciones_de_la_lectura"),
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
