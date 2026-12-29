"""
Las sondas de los segmentos lejanos (sondas/models.py): cada sonda con los segmentos que lee (un segmento, de una sola;
el escáner del central deja de recorrerlo), la huella de su token (nunca el token) y sus informes, guardados
comprimidos hasta que el descubrimiento los apunta. La sonda lleva su historial; sus tokens y sus informes, no.
"""
import django.db.models.deletion
import pgtrigger.compiler
import pgtrigger.migrations
from django.db import migrations, models


class Migration(migrations.Migration):

    initial = True

    dependencies = [
        ("pghistory", "0007_auto_20250421_0444"),
        ("red", "0003_initial"),
    ]

    operations = [
        migrations.CreateModel(
            name="Sonda",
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
                    "nombre",
                    models.CharField(
                        help_text="Para reconocerla: el sitio o el segmento que lee (por ejemplo, «Almacén»).",
                        max_length=60,
                        unique=True,
                        verbose_name="nombre",
                    ),
                ),
                (
                    "descripcion",
                    models.CharField(
                        blank=True, max_length=200, verbose_name="descripción"
                    ),
                ),
                (
                    "creada",
                    models.DateTimeField(
                        auto_now_add=True, verbose_name="dada de alta"
                    ),
                ),
                (
                    "revocada",
                    models.DateTimeField(
                        blank=True,
                        help_text="Desde cuándo no se acepta su token. No se puede deshacer: para volver a usarla, cambia el token.",
                        null=True,
                        verbose_name="revocada",
                    ),
                ),
                (
                    "token_creado",
                    models.DateTimeField(
                        blank=True, null=True, verbose_name="token creado"
                    ),
                ),
                (
                    "ultima_conexion",
                    models.DateTimeField(
                        blank=True, null=True, verbose_name="última conexión"
                    ),
                ),
                (
                    "ultima_ip",
                    models.GenericIPAddressField(
                        blank=True, null=True, verbose_name="desde la IP"
                    ),
                ),
                (
                    "version",
                    models.CharField(
                        blank=True, max_length=200, verbose_name="versión"
                    ),
                ),
                (
                    "ultima_configuracion",
                    models.DateTimeField(
                        blank=True, null=True, verbose_name="última configuración"
                    ),
                ),
                (
                    "ultimo_informe",
                    models.DateTimeField(
                        blank=True, null=True, verbose_name="último informe"
                    ),
                ),
                (
                    "rechazados",
                    models.PositiveIntegerField(
                        default=0, verbose_name="informes rechazados"
                    ),
                ),
                (
                    "ultimo_rechazo",
                    models.CharField(
                        blank=True, max_length=200, verbose_name="último rechazo"
                    ),
                ),
            ],
            options={
                "verbose_name": "sonda",
                "verbose_name_plural": "sondas",
                "ordering": ["nombre"],
            },
        ),
        migrations.CreateModel(
            name="SondaEvent",
            fields=[
                ("pgh_id", models.AutoField(primary_key=True, serialize=False)),
                ("pgh_created_at", models.DateTimeField(auto_now_add=True)),
                ("pgh_label", models.TextField(help_text="The event label.")),
                ("id", models.BigIntegerField()),
                (
                    "nombre",
                    models.CharField(
                        help_text="Para reconocerla: el sitio o el segmento que lee (por ejemplo, «Almacén»).",
                        max_length=60,
                        verbose_name="nombre",
                    ),
                ),
                (
                    "descripcion",
                    models.CharField(
                        blank=True, max_length=200, verbose_name="descripción"
                    ),
                ),
                (
                    "creada",
                    models.DateTimeField(
                        auto_now_add=True, verbose_name="dada de alta"
                    ),
                ),
                (
                    "revocada",
                    models.DateTimeField(
                        blank=True,
                        help_text="Desde cuándo no se acepta su token. No se puede deshacer: para volver a usarla, cambia el token.",
                        null=True,
                        verbose_name="revocada",
                    ),
                ),
                (
                    "token_creado",
                    models.DateTimeField(
                        blank=True, null=True, verbose_name="token creado"
                    ),
                ),
            ],
            options={
                "abstract": False,
            },
        ),
        migrations.CreateModel(
            name="TokenSonda",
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
                    "huella",
                    models.CharField(
                        max_length=64, unique=True, verbose_name="huella SHA-256"
                    ),
                ),
                ("creado", models.DateTimeField(verbose_name="creado")),
            ],
            options={
                "verbose_name": "token de una sonda",
                "verbose_name_plural": "tokens de las sondas",
            },
        ),
        migrations.CreateModel(
            name="SegmentoDeSonda",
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
                    "segmento",
                    models.OneToOneField(
                        on_delete=django.db.models.deletion.CASCADE,
                        related_name="sonda_asignada",
                        to="red.segmento",
                        verbose_name="segmento",
                    ),
                ),
                (
                    "sonda",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.CASCADE,
                        related_name="asignados",
                        to="sondas.sonda",
                        verbose_name="sonda",
                    ),
                ),
            ],
            options={
                "verbose_name": "segmento de una sonda",
                "verbose_name_plural": "segmentos de las sondas",
                "ordering": ["segmento__red"],
            },
        ),
        migrations.CreateModel(
            name="ReporteSonda",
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
                    "recibido",
                    models.DateTimeField(db_index=True, verbose_name="recibido"),
                ),
                (
                    "tipo",
                    models.CharField(
                        choices=[
                            ("barrido", "Barrido de IPs"),
                            ("puertos", "Escaneo de puertos"),
                        ],
                        max_length=10,
                        verbose_name="tipo",
                    ),
                ),
                (
                    "version",
                    models.CharField(
                        blank=True, max_length=200, verbose_name="versión"
                    ),
                ),
                (
                    "contenido",
                    models.BinaryField(verbose_name="contenido (JSON comprimido)"),
                ),
                (
                    "tamano",
                    models.PositiveIntegerField(
                        default=0, verbose_name="tamaño (bytes sin comprimir)"
                    ),
                ),
                (
                    "estado",
                    models.CharField(
                        choices=[
                            ("pendiente", "Pendiente"),
                            ("aplicado", "Apuntado"),
                            ("error", "Con error"),
                            ("descartado", "Descartado"),
                        ],
                        db_index=True,
                        default="pendiente",
                        max_length=10,
                        verbose_name="estado",
                    ),
                ),
                (
                    "procesado",
                    models.DateTimeField(
                        blank=True, null=True, verbose_name="apuntado"
                    ),
                ),
                (
                    "descartados",
                    models.PositiveIntegerField(
                        default=0,
                        help_text="Lo que traía de fuera de sus segmentos: no se apunta.",
                        verbose_name="datos descartados",
                    ),
                ),
                ("errores", models.TextField(blank=True, verbose_name="errores")),
                ("resumen", models.TextField(blank=True, verbose_name="resumen")),
                (
                    "sonda",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.CASCADE,
                        related_name="informes",
                        to="sondas.sonda",
                        verbose_name="sonda",
                    ),
                ),
            ],
            options={
                "verbose_name": "informe de una sonda",
                "verbose_name_plural": "informes de las sondas",
                "ordering": ["-recibido", "-pk"],
            },
        ),
        pgtrigger.migrations.AddTrigger(
            model_name="sonda",
            trigger=pgtrigger.compiler.Trigger(
                name="insert_insert",
                sql=pgtrigger.compiler.UpsertTriggerSql(
                    func='INSERT INTO "sondas_sondaevent" ("creada", "descripcion", "id", "nombre", "pgh_context_id", "pgh_created_at", "pgh_label", "pgh_obj_id", "revocada", "token_creado") VALUES (NEW."creada", NEW."descripcion", NEW."id", NEW."nombre", _pgh_attach_context(), NOW(), \'insert\', NEW."id", NEW."revocada", NEW."token_creado"); RETURN NULL;',
                    hash="4122db2175e97d5752cb1909c7648892bdcbe28c",
                    operation="INSERT",
                    pgid="pgtrigger_insert_insert_33115",
                    table="sondas_sonda",
                    when="AFTER",
                ),
            ),
        ),
        pgtrigger.migrations.AddTrigger(
            model_name="sonda",
            trigger=pgtrigger.compiler.Trigger(
                name="update_update",
                sql=pgtrigger.compiler.UpsertTriggerSql(
                    condition='WHEN (OLD."creada" IS DISTINCT FROM (NEW."creada") OR OLD."descripcion" IS DISTINCT FROM (NEW."descripcion") OR OLD."id" IS DISTINCT FROM (NEW."id") OR OLD."nombre" IS DISTINCT FROM (NEW."nombre") OR OLD."revocada" IS DISTINCT FROM (NEW."revocada") OR OLD."token_creado" IS DISTINCT FROM (NEW."token_creado"))',
                    func='INSERT INTO "sondas_sondaevent" ("creada", "descripcion", "id", "nombre", "pgh_context_id", "pgh_created_at", "pgh_label", "pgh_obj_id", "revocada", "token_creado") VALUES (NEW."creada", NEW."descripcion", NEW."id", NEW."nombre", _pgh_attach_context(), NOW(), \'update\', NEW."id", NEW."revocada", NEW."token_creado"); RETURN NULL;',
                    hash="5ad00cc123c4fc0c3e87a87376d485a99e3087e3",
                    operation="UPDATE",
                    pgid="pgtrigger_update_update_157e5",
                    table="sondas_sonda",
                    when="AFTER",
                ),
            ),
        ),
        pgtrigger.migrations.AddTrigger(
            model_name="sonda",
            trigger=pgtrigger.compiler.Trigger(
                name="delete_delete",
                sql=pgtrigger.compiler.UpsertTriggerSql(
                    func='INSERT INTO "sondas_sondaevent" ("creada", "descripcion", "id", "nombre", "pgh_context_id", "pgh_created_at", "pgh_label", "pgh_obj_id", "revocada", "token_creado") VALUES (OLD."creada", OLD."descripcion", OLD."id", OLD."nombre", _pgh_attach_context(), NOW(), \'delete\', OLD."id", OLD."revocada", OLD."token_creado"); RETURN NULL;',
                    hash="bfc8a50476e1194c14cd3bf0469b0a2d54e1623e",
                    operation="DELETE",
                    pgid="pgtrigger_delete_delete_3da3d",
                    table="sondas_sonda",
                    when="AFTER",
                ),
            ),
        ),
        migrations.AddField(
            model_name="sondaevent",
            name="pgh_context",
            field=models.ForeignKey(
                db_constraint=False,
                null=True,
                on_delete=django.db.models.deletion.DO_NOTHING,
                related_name="+",
                to="pghistory.context",
            ),
        ),
        migrations.AddField(
            model_name="sondaevent",
            name="pgh_obj",
            field=models.ForeignKey(
                db_constraint=False,
                on_delete=django.db.models.deletion.DO_NOTHING,
                related_name="events",
                to="sondas.sonda",
            ),
        ),
        migrations.AddField(
            model_name="tokensonda",
            name="sonda",
            field=models.OneToOneField(
                on_delete=django.db.models.deletion.CASCADE,
                related_name="token",
                to="sondas.sonda",
                verbose_name="sonda",
            ),
        ),
        migrations.AddIndex(
            model_name="reportesonda",
            index=models.Index(
                fields=["sonda", "recibido"], name="informe_sonda_recibido"
            ),
        ),
    ]
