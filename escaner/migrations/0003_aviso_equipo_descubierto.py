"""
El aviso de un equipo que va a la cola de equipos descubiertos apunta a su fila (y se revisa al revisarla). Solo se
añade el campo, vacío: los avisos que ya hay se quedan como estaban, sin enlace. Aviso no tiene historial (sin
disparadores).
"""
import django.db.models.deletion
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("descubrimiento", "0002_initial"),
        ("escaner", "0002_initial"),
    ]

    operations = [
        migrations.AddField(
            model_name="aviso",
            name="equipo_descubierto",
            field=models.ForeignKey(
                blank=True,
                null=True,
                on_delete=django.db.models.deletion.SET_NULL,
                related_name="avisos",
                to="descubrimiento.equipodescubierto",
                verbose_name="equipo descubierto",
            ),
        ),
    ]
