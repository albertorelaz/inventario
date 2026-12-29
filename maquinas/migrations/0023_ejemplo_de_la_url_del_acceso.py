"""
El ejemplo de la ayuda de la URL de un acceso, con una IP de documentación (192.0.2.0/24) en lugar de una privada.
Solo cambia el texto de la ayuda: nada en la base.
"""
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("maquinas", "0022_clusteres_sin_perfil_de_otro_tipo"),
    ]

    operations = [
        migrations.AlterField(
            model_name="acceso",
            name="direccion",
            field=models.CharField(
                help_text="Con el protocolo y el puerto: https://192.0.2.5:8443, ssh://srv-web...",
                max_length=300,
                verbose_name="URL o dirección",
            ),
        ),
        migrations.AlterField(
            model_name="accesoevent",
            name="direccion",
            field=models.CharField(
                help_text="Con el protocolo y el puerto: https://192.0.2.5:8443, ssh://srv-web...",
                max_length=300,
                verbose_name="URL o dirección",
            ),
        ),
    ]
