"""
La tabla interna del estado de la lectura SNMP periódica de cada equipo (escaner/snmp/ronda.py). Es nueva y empieza
vacía: no cambia nada de lo que ya hay. Sin historial (sin disparadores).
"""

import django.db.models.deletion
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("descubrimiento", "0002_initial"),
        ("escaner", "0003_aviso_equipo_descubierto"),
        ("maquinas", "0004_datos_iniciales"),
    ]

    operations = [
        migrations.CreateModel(
            name="LecturaSNMP",
            fields=[
                (
                    "id",
                    models.BigAutoField(
                        auto_created=True,
                        primary_key=True,
                        serialize=False,
                        verbose_name="ID",
                    ),
                ),
                (
                    "ultima",
                    models.DateTimeField(
                        help_text="El último intento, haya ido bien o no.",
                        verbose_name="última lectura",
                    ),
                ),
                (
                    "ultima_buena",
                    models.DateTimeField(
                        blank=True, null=True, verbose_name="última buena"
                    ),
                ),
                (
                    "error",
                    models.TextField(
                        blank=True,
                        help_text="Vacío si la última lectura fue bien.",
                        verbose_name="error",
                    ),
                ),
                (
                    "segundos",
                    models.FloatField(
                        default=0,
                        help_text="Lo que tardó la última lectura.",
                        verbose_name="segundos",
                    ),
                ),
                (
                    "puertos",
                    models.PositiveIntegerField(default=0, verbose_name="puertos"),
                ),
                ("macs", models.PositiveIntegerField(default=0, verbose_name="MACs")),
                (
                    "vecinos",
                    models.PositiveIntegerField(default=0, verbose_name="vecinos"),
                ),
                ("arp", models.PositiveIntegerField(default=0, verbose_name="ARP")),
                (
                    "software",
                    models.PositiveIntegerField(default=0, verbose_name="software"),
                ),
                (
                    "maquina",
                    models.OneToOneField(
                        on_delete=django.db.models.deletion.CASCADE,
                        related_name="lectura_snmp",
                        to="maquinas.maquina",
                        verbose_name="equipo",
                    ),
                ),
                (
                    "perfil",
                    models.ForeignKey(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.SET_NULL,
                        related_name="lecturas_snmp",
                        to="descubrimiento.perfilacceso",
                        verbose_name="perfil de acceso",
                    ),
                ),
            ],
            options={
                "verbose_name": "lectura SNMP",
                "verbose_name_plural": "lecturas SNMP",
                "ordering": ("maquina__nombre",),
            },
        ),
    ]
