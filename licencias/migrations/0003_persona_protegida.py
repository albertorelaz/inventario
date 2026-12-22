"""Una persona con asignaciones de licencias (también terminadas) ya no se borra: antes se llevaba con ella todo su
histórico de licencias (PROTECT, como sus préstamos). Solo cambia la regla al borrar: no toca ninguna fila."""

import django.db.models.deletion
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("licencias", "0002_initial"),
        ("personas", "0003_sin_asignaciones_ni_roles"),
    ]

    operations = [
        migrations.AlterField(
            model_name="asignacionlicencia",
            name="contacto",
            field=models.ForeignKey(
                blank=True,
                null=True,
                on_delete=django.db.models.deletion.PROTECT,
                related_name="asignaciones_licencia",
                to="personas.contacto",
                verbose_name="persona",
            ),
        ),
    ]
