"""
Escáner: el aviso «C · Cifrado débil» (la web de un puerto que solo saluda con TLS de antes: escaner/webs.py). Solo
cambia la lista de tipos de aviso: los que ya hay no se tocan.
"""
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("escaner", "0017_aviso_de_servicio_expuesto"),
    ]

    operations = [
        migrations.AlterField(
            model_name="aviso",
            name="tipo",
            field=models.CharField(
                choices=[
                    ("A", "MAC conocida en otra IP"),
                    ("B", "IP sin registrar que responde"),
                    ("D", "Otra MAC o conflicto de IP"),
                    ("E", "Escáner sin visibilidad"),
                    ("P", "Puerto nuevo abierto"),
                    ("U", "Equipo desconocido en un puerto"),
                    ("L", "Enlace distinto del apuntado (LLDP/CDP)"),
                    ("S", "Servicio expuesto"),
                    ("C", "Cifrado débil"),
                ],
                max_length=1,
                verbose_name="tipo",
            ),
        ),
    ]
