"""
La gestión remota de los servidores, leída por Redfish con un usuario de solo lectura: el tipo de perfil de acceso de
Redfish (usuario y contraseña cifrada, como el de vCenter), la gestión remota con su perfil, su destino confirmado por
una persona (IP, puerto y huella del certificado) y lo que dijo en su última lectura (GestionRedfish, con su historial
sin lo que cambia en cada lectura), y la asociación a su máquina «Por lo que dice su Redfish».
"""

import django.core.validators
import django.db.models.deletion
import escaner.models
import pgtrigger.compiler
import pgtrigger.migrations
from django.conf import settings
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("descubrimiento", "0011_servicio_de_windows"),
        ("pghistory", "0007_auto_20250421_0444"),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.AlterField(
            model_name="perfilacceso",
            name="contrasena",
            field=models.TextField(
                blank=True,
                db_default="",
                default="",
                editable=False,
                help_text="API de vCenter y Redfish: la de la cuenta de solo lectura. Cifrada.",
                verbose_name="contraseña",
            ),
        ),
        migrations.AlterField(
            model_name="perfilacceso",
            name="puerto",
            field=models.PositiveIntegerField(
                default=161,
                help_text="SNMP: 161. API del cortafuegos, de vCenter y Redfish: 443 (su HTTPS). API de Proxmox VE: 8006.",
                validators=[
                    django.core.validators.MinValueValidator(1),
                    django.core.validators.MaxValueValidator(65535),
                ],
                verbose_name="puerto",
            ),
        ),
        migrations.AlterField(
            model_name="perfilacceso",
            name="tipo",
            field=models.CharField(
                choices=[
                    ("snmp_v2c", "SNMP v2c"),
                    ("snmp_v3", "SNMP v3"),
                    ("panos", "API XML del cortafuegos (PAN-OS)"),
                    ("vcenter", "API de vCenter"),
                    ("proxmox", "API de Proxmox VE"),
                    ("redfish", "Redfish (gestión remota de servidores)"),
                ],
                default="snmp_v2c",
                help_text="Los de SNMP y el del cortafuegos se ponen en las máquinas; los de vCenter y Proxmox VE, en el clúster que leen; el de Redfish, en la gestión remota de los servidores («Apps encontradas»).",
                max_length=10,
                verbose_name="tipo",
            ),
        ),
        migrations.AlterField(
            model_name="perfilacceso",
            name="usuario",
            field=models.CharField(
                blank=True,
                help_text="SNMP v3. En la API de vCenter, la cuenta de solo lectura (inventario@vsphere.local); en la de Proxmox VE, el ID del token (inventario@pve!lectura); en Redfish, el usuario de solo lectura de las gestiones remotas.",
                max_length=100,
                verbose_name="usuario",
            ),
        ),
        migrations.AlterField(
            model_name="perfilaccesoevent",
            name="puerto",
            field=models.PositiveIntegerField(
                default=161,
                help_text="SNMP: 161. API del cortafuegos, de vCenter y Redfish: 443 (su HTTPS). API de Proxmox VE: 8006.",
                validators=[
                    django.core.validators.MinValueValidator(1),
                    django.core.validators.MaxValueValidator(65535),
                ],
                verbose_name="puerto",
            ),
        ),
        migrations.AlterField(
            model_name="perfilaccesoevent",
            name="tipo",
            field=models.CharField(
                choices=[
                    ("snmp_v2c", "SNMP v2c"),
                    ("snmp_v3", "SNMP v3"),
                    ("panos", "API XML del cortafuegos (PAN-OS)"),
                    ("vcenter", "API de vCenter"),
                    ("proxmox", "API de Proxmox VE"),
                    ("redfish", "Redfish (gestión remota de servidores)"),
                ],
                default="snmp_v2c",
                help_text="Los de SNMP y el del cortafuegos se ponen en las máquinas; los de vCenter y Proxmox VE, en el clúster que leen; el de Redfish, en la gestión remota de los servidores («Apps encontradas»).",
                max_length=10,
                verbose_name="tipo",
            ),
        ),
        migrations.AlterField(
            model_name="perfilaccesoevent",
            name="usuario",
            field=models.CharField(
                blank=True,
                help_text="SNMP v3. En la API de vCenter, la cuenta de solo lectura (inventario@vsphere.local); en la de Proxmox VE, el ID del token (inventario@pve!lectura); en Redfish, el usuario de solo lectura de las gestiones remotas.",
                max_length=100,
                verbose_name="usuario",
            ),
        ),
        migrations.AlterField(
            model_name="webencontrada",
            name="gestion",
            field=models.CharField(
                blank=True,
                choices=[
                    ("automatica", "Por su nº de serie (escáner)"),
                    ("confirmada", "Confirmada por una persona"),
                    ("redfish", "Por lo que dice su Redfish"),
                ],
                db_default="",
                default="",
                max_length=12,
                verbose_name="asociada",
            ),
        ),
        migrations.AlterField(
            model_name="webencontradaevent",
            name="gestion",
            field=models.CharField(
                blank=True,
                choices=[
                    ("automatica", "Por su nº de serie (escáner)"),
                    ("confirmada", "Confirmada por una persona"),
                    ("redfish", "Por lo que dice su Redfish"),
                ],
                db_default="",
                default="",
                max_length=12,
                verbose_name="asociada",
            ),
        ),
        migrations.CreateModel(
            name="GestionRedfish",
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
                    "destino_confirmado",
                    models.CharField(
                        blank=True,
                        help_text="La IP y el puerto que confirmó una persona. Vacío: sin confirmar (no se le manda nada).",
                        max_length=60,
                        verbose_name="destino confirmado",
                    ),
                ),
                (
                    "huella_confirmada",
                    models.CharField(
                        blank=True,
                        help_text="La huella SHA-256 del certificado que presentaba al confirmarlo: solo se le manda algo si presenta ese.",
                        max_length=95,
                        verbose_name="certificado confirmado",
                    ),
                ),
                (
                    "confirmado_el",
                    models.DateTimeField(
                        blank=True, null=True, verbose_name="confirmado el"
                    ),
                ),
                (
                    "pedida",
                    models.DateTimeField(
                        blank=True,
                        help_text="«Leer ahora»: la lee la siguiente vuelta del contenedor lecturas.",
                        null=True,
                        verbose_name="lectura pedida el",
                    ),
                ),
                (
                    "ultima",
                    models.DateTimeField(
                        blank=True, null=True, verbose_name="última lectura"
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
                    models.CharField(
                        blank=True,
                        help_text="Vacío si la última lectura fue bien.",
                        max_length=500,
                        verbose_name="error",
                    ),
                ),
                (
                    "configuracion",
                    models.BooleanField(
                        default=False, verbose_name="aviso de configuración"
                    ),
                ),
                (
                    "corregir",
                    models.CharField(
                        blank=True, max_length=200, verbose_name="qué corregir"
                    ),
                ),
                (
                    "rechazada",
                    models.BooleanField(
                        default=False,
                        help_text="No se vuelve a leer sola hasta que cambie el perfil o se pida «Leer ahora».",
                        verbose_name="credenciales rechazadas",
                    ),
                ),
                (
                    "segundos",
                    models.FloatField(blank=True, null=True, verbose_name="segundos"),
                ),
                (
                    "leido",
                    models.JSONField(
                        blank=True,
                        default=dict,
                        help_text="Lo que dijo en la última lectura buena (escaner/redfish.Lectura.como_json).",
                        verbose_name="lo leído",
                    ),
                ),
                (
                    "huella_vista",
                    models.CharField(
                        blank=True,
                        help_text="El que presentó la última vez, si no es el confirmado.",
                        max_length=95,
                        verbose_name="certificado visto",
                    ),
                ),
                (
                    "propuestas_descartadas",
                    models.JSONField(
                        blank=True,
                        default=list,
                        help_text="Los valores que una persona no quiso poner en la máquina ([campo, valor]): no se vuelven a proponer.",
                        verbose_name="propuestas descartadas",
                    ),
                ),
                (
                    "confirmado_por",
                    models.ForeignKey(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.SET_NULL,
                        related_name="+",
                        to=settings.AUTH_USER_MODEL,
                        verbose_name="confirmado por",
                    ),
                ),
                (
                    "perfil",
                    models.ForeignKey(
                        limit_choices_to={"tipo": "redfish"},
                        on_delete=django.db.models.deletion.CASCADE,
                        related_name="gestiones_redfish",
                        to="descubrimiento.perfilacceso",
                        verbose_name="perfil de acceso",
                    ),
                ),
                (
                    "web",
                    models.OneToOneField(
                        on_delete=django.db.models.deletion.CASCADE,
                        related_name="redfish",
                        to="descubrimiento.webencontrada",
                        verbose_name="gestión remota",
                    ),
                ),
            ],
            options={
                "verbose_name": "gestión remota por Redfish",
                "verbose_name_plural": "gestiones remotas por Redfish",
            },
            bases=(escaner.models.EstadoDeLectura, models.Model),
        ),
        migrations.CreateModel(
            name="GestionRedfishEvent",
            fields=[
                ("pgh_id", models.AutoField(primary_key=True, serialize=False)),
                ("pgh_created_at", models.DateTimeField(auto_now_add=True)),
                ("pgh_label", models.TextField(help_text="The event label.")),
                ("id", models.BigIntegerField()),
                (
                    "destino_confirmado",
                    models.CharField(
                        blank=True,
                        help_text="La IP y el puerto que confirmó una persona. Vacío: sin confirmar (no se le manda nada).",
                        max_length=60,
                        verbose_name="destino confirmado",
                    ),
                ),
                (
                    "huella_confirmada",
                    models.CharField(
                        blank=True,
                        help_text="La huella SHA-256 del certificado que presentaba al confirmarlo: solo se le manda algo si presenta ese.",
                        max_length=95,
                        verbose_name="certificado confirmado",
                    ),
                ),
                (
                    "confirmado_el",
                    models.DateTimeField(
                        blank=True, null=True, verbose_name="confirmado el"
                    ),
                ),
                (
                    "propuestas_descartadas",
                    models.JSONField(
                        blank=True,
                        default=list,
                        help_text="Los valores que una persona no quiso poner en la máquina ([campo, valor]): no se vuelven a proponer.",
                        verbose_name="propuestas descartadas",
                    ),
                ),
                (
                    "confirmado_por",
                    models.ForeignKey(
                        blank=True,
                        db_constraint=False,
                        null=True,
                        on_delete=django.db.models.deletion.DO_NOTHING,
                        related_name="+",
                        related_query_name="+",
                        to=settings.AUTH_USER_MODEL,
                        verbose_name="confirmado por",
                    ),
                ),
                (
                    "perfil",
                    models.ForeignKey(
                        db_constraint=False,
                        limit_choices_to={"tipo": "redfish"},
                        on_delete=django.db.models.deletion.DO_NOTHING,
                        related_name="+",
                        related_query_name="+",
                        to="descubrimiento.perfilacceso",
                        verbose_name="perfil de acceso",
                    ),
                ),
                (
                    "pgh_context",
                    models.ForeignKey(
                        db_constraint=False,
                        null=True,
                        on_delete=django.db.models.deletion.DO_NOTHING,
                        related_name="+",
                        to="pghistory.context",
                    ),
                ),
                (
                    "pgh_obj",
                    models.ForeignKey(
                        db_constraint=False,
                        on_delete=django.db.models.deletion.DO_NOTHING,
                        related_name="events",
                        to="descubrimiento.gestionredfish",
                    ),
                ),
                (
                    "web",
                    models.ForeignKey(
                        db_constraint=False,
                        on_delete=django.db.models.deletion.DO_NOTHING,
                        related_name="+",
                        related_query_name="+",
                        to="descubrimiento.webencontrada",
                        verbose_name="gestión remota",
                    ),
                ),
            ],
            options={
                "abstract": False,
            },
        ),
        pgtrigger.migrations.AddTrigger(
            model_name="gestionredfish",
            trigger=pgtrigger.compiler.Trigger(
                name="insert_insert",
                sql=pgtrigger.compiler.UpsertTriggerSql(
                    func='INSERT INTO "descubrimiento_gestionredfishevent" ("confirmado_el", "confirmado_por_id", "destino_confirmado", "huella_confirmada", "id", "perfil_id", "pgh_context_id", "pgh_created_at", "pgh_label", "pgh_obj_id", "propuestas_descartadas", "web_id") VALUES (NEW."confirmado_el", NEW."confirmado_por_id", NEW."destino_confirmado", NEW."huella_confirmada", NEW."id", NEW."perfil_id", _pgh_attach_context(), NOW(), \'insert\', NEW."id", NEW."propuestas_descartadas", NEW."web_id"); RETURN NULL;',
                    hash="36dda928cb9259b350aca1f08fdd082a0d10826b",
                    operation="INSERT",
                    pgid="pgtrigger_insert_insert_7e164",
                    table="descubrimiento_gestionredfish",
                    when="AFTER",
                ),
            ),
        ),
        pgtrigger.migrations.AddTrigger(
            model_name="gestionredfish",
            trigger=pgtrigger.compiler.Trigger(
                name="update_update",
                sql=pgtrigger.compiler.UpsertTriggerSql(
                    condition='WHEN (OLD."confirmado_el" IS DISTINCT FROM (NEW."confirmado_el") OR OLD."confirmado_por_id" IS DISTINCT FROM (NEW."confirmado_por_id") OR OLD."destino_confirmado" IS DISTINCT FROM (NEW."destino_confirmado") OR OLD."huella_confirmada" IS DISTINCT FROM (NEW."huella_confirmada") OR OLD."id" IS DISTINCT FROM (NEW."id") OR OLD."perfil_id" IS DISTINCT FROM (NEW."perfil_id") OR OLD."propuestas_descartadas" IS DISTINCT FROM (NEW."propuestas_descartadas") OR OLD."web_id" IS DISTINCT FROM (NEW."web_id"))',
                    func='INSERT INTO "descubrimiento_gestionredfishevent" ("confirmado_el", "confirmado_por_id", "destino_confirmado", "huella_confirmada", "id", "perfil_id", "pgh_context_id", "pgh_created_at", "pgh_label", "pgh_obj_id", "propuestas_descartadas", "web_id") VALUES (NEW."confirmado_el", NEW."confirmado_por_id", NEW."destino_confirmado", NEW."huella_confirmada", NEW."id", NEW."perfil_id", _pgh_attach_context(), NOW(), \'update\', NEW."id", NEW."propuestas_descartadas", NEW."web_id"); RETURN NULL;',
                    hash="453f4dc3c978f8cacd896d7c3f1f072cb7708574",
                    operation="UPDATE",
                    pgid="pgtrigger_update_update_62ec5",
                    table="descubrimiento_gestionredfish",
                    when="AFTER",
                ),
            ),
        ),
        pgtrigger.migrations.AddTrigger(
            model_name="gestionredfish",
            trigger=pgtrigger.compiler.Trigger(
                name="delete_delete",
                sql=pgtrigger.compiler.UpsertTriggerSql(
                    func='INSERT INTO "descubrimiento_gestionredfishevent" ("confirmado_el", "confirmado_por_id", "destino_confirmado", "huella_confirmada", "id", "perfil_id", "pgh_context_id", "pgh_created_at", "pgh_label", "pgh_obj_id", "propuestas_descartadas", "web_id") VALUES (OLD."confirmado_el", OLD."confirmado_por_id", OLD."destino_confirmado", OLD."huella_confirmada", OLD."id", OLD."perfil_id", _pgh_attach_context(), NOW(), \'delete\', OLD."id", OLD."propuestas_descartadas", OLD."web_id"); RETURN NULL;',
                    hash="7c132e1454dc82da5a8f7970afac003001f71526",
                    operation="DELETE",
                    pgid="pgtrigger_delete_delete_ace53",
                    table="descubrimiento_gestionredfish",
                    when="AFTER",
                ),
            ),
        ),
    ]
