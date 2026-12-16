"""El nº de serie de las máquinas, único entre los equipos físicos y sin mirar las mayúsculas (los repetidos ya se han
quitado en 0018)."""

import django.db.models.functions.text
from django.db import migrations, models


class Migration(migrations.Migration):

    # solo las máquinas: con las de las otras aplicaciones, volver atrás una de ellas (las pruebas de sus migraciones)
    # desharía también esta
    dependencies = [
        ("maquinas", "0018_series_sin_repetir"),
    ]

    operations = [
        migrations.AlterField(
            model_name="maquina",
            name="num_serie",
            field=models.CharField(
                blank=True,
                help_text="No se repite entre los equipos físicos, aunque cambien las mayúsculas. Uno de relleno («N/A», «-», «To be filled by O.E.M.»...) se guarda vacío.",
                max_length=100,
                verbose_name="nº de serie",
            ),
        ),
        migrations.AlterField(
            model_name="maquinaevent",
            name="num_serie",
            field=models.CharField(
                blank=True,
                help_text="No se repite entre los equipos físicos, aunque cambien las mayúsculas. Uno de relleno («N/A», «-», «To be filled by O.E.M.»...) se guarda vacío.",
                max_length=100,
                verbose_name="nº de serie",
            ),
        ),
        migrations.AddConstraint(
            model_name="maquina",
            constraint=models.UniqueConstraint(
                django.db.models.functions.text.Lower("num_serie"),
                condition=models.Q(
                    models.Q(("num_serie", ""), _negated=True),
                    models.Q(("tipo", "virtual"), _negated=True),
                ),
                name="maquina_serie_unico",
                violation_error_message="Ya hay un equipo físico con ese nº de serie.",
            ),
        ),
    ]
