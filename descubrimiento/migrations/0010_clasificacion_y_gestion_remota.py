"""
Las apps encontradas dicen qué son (escaner/huellas_web.py): su categoría, su producto, su confianza y, de la gestión
remota de un servidor, su nº de serie, su modelo y su nombre (identificadores), con lo que se guarda para volver a
clasificarlas sin leerlas (sus pistas, el certificado que enseñan, lo que dijo su gestión remota) y si solo saludan con
TLS de antes (cifrado débil). La gestión remota de un servidor, asociada a su máquina (por el escáner, por su nº de
serie, o por una persona), y las máquinas descartadas para cada una (GestionDescartada). Las que ya están no se tocan
aquí: se clasifican con lo guardado en el siguiente escaneo de puertos (o con manage.py clasifica_webs). Lo guardado
para volver a clasificarlas no se sigue en el historial.
"""
import django.db.models.deletion
import django.utils.timezone
import pgtrigger.compiler
import pgtrigger.migrations
from django.conf import settings
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("descubrimiento", "0009_huella_y_nombres_probados"),
        ("maquinas", "0023_ejemplo_de_la_url_del_acceso"),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.CreateModel(
            name="GestionDescartada",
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
                    "cuando",
                    models.DateTimeField(
                        default=django.utils.timezone.now, verbose_name="descartada el"
                    ),
                ),
            ],
            options={
                "verbose_name": "gestión remota descartada",
                "verbose_name_plural": "gestiones remotas descartadas",
            },
        ),
        pgtrigger.migrations.RemoveTrigger(
            model_name="webencontrada",
            name="insert_insert",
        ),
        pgtrigger.migrations.RemoveTrigger(
            model_name="webencontrada",
            name="update_update",
        ),
        pgtrigger.migrations.RemoveTrigger(
            model_name="webencontrada",
            name="delete_delete",
        ),
        migrations.AddField(
            model_name="webencontrada",
            name="categoria",
            field=models.CharField(
                blank=True,
                choices=[
                    ("gestion_remota", "Gestión remota de servidor"),
                    ("hipervisor", "Hipervisor"),
                    ("red", "Equipo de red"),
                    ("cortafuegos", "Cortafuegos"),
                    ("impresora", "Impresora"),
                    ("energia", "SAI y energía"),
                    ("almacenamiento", "Almacenamiento"),
                    ("camara", "Cámara y vídeo"),
                    ("telefonia", "Telefonía"),
                    ("industrial", "Climatización e industrial"),
                    ("panel", "Panel de administración"),
                    ("monitorizacion", "Monitorización"),
                    ("aplicaciones", "Servidor de aplicaciones"),
                    ("por_defecto", "Página por defecto"),
                    ("sin_clasificar", "Sin clasificar"),
                ],
                db_default="",
                default="",
                help_text="Lo que es, por lo que enseña. Vacía: aún sin clasificar.",
                max_length=20,
                verbose_name="categoría",
            ),
        ),
        migrations.AddField(
            model_name="webencontrada",
            name="certificado_visto",
            field=models.JSONField(
                blank=True, default=dict, verbose_name="certificado que enseña"
            ),
        ),
        migrations.AddField(
            model_name="webencontrada",
            name="cifrado_debil",
            field=models.CharField(
                blank=True,
                db_default="",
                default="",
                help_text="Solo saluda con TLS de antes: su protocolo y su cifrado.",
                max_length=100,
                verbose_name="cifrado débil",
            ),
        ),
        migrations.AddField(
            model_name="webencontrada",
            name="clasificada",
            field=models.DateTimeField(
                blank=True, null=True, verbose_name="clasificada el"
            ),
        ),
        migrations.AddField(
            model_name="webencontrada",
            name="confianza",
            field=models.CharField(
                blank=True,
                choices=[("alta", "Alta"), ("media", "Media"), ("baja", "Baja")],
                db_default="",
                default="",
                help_text="Cuánto dice lo que se ha visto (un título claro: alta; una palabra suelta: baja).",
                max_length=5,
                verbose_name="confianza",
            ),
        ),
        migrations.AddField(
            model_name="webencontrada",
            name="gestion",
            field=models.CharField(
                blank=True,
                choices=[
                    ("automatica", "Por su nº de serie (escáner)"),
                    ("confirmada", "Confirmada por una persona"),
                ],
                db_default="",
                default="",
                max_length=12,
                verbose_name="asociada",
            ),
        ),
        migrations.AddField(
            model_name="webencontrada",
            name="gestion_el",
            field=models.DateTimeField(
                blank=True, null=True, verbose_name="asociada el"
            ),
        ),
        migrations.AddField(
            model_name="webencontrada",
            name="gestion_motivo",
            field=models.CharField(
                blank=True,
                db_default="",
                default="",
                max_length=300,
                verbose_name="por qué",
            ),
        ),
        migrations.AddField(
            model_name="webencontrada",
            name="gestion_por",
            field=models.ForeignKey(
                blank=True,
                null=True,
                on_delete=django.db.models.deletion.SET_NULL,
                related_name="+",
                to=settings.AUTH_USER_MODEL,
                verbose_name="asociada por",
            ),
        ),
        migrations.AddField(
            model_name="webencontrada",
            name="identificadores",
            field=models.JSONField(
                blank=True,
                default=dict,
                help_text="De la gestión remota de un servidor: su nº de serie, su modelo y su nombre, y de dónde sale cada uno.",
                verbose_name="identificadores",
            ),
        ),
        migrations.AddField(
            model_name="webencontrada",
            name="lectura_gestion",
            field=models.JSONField(
                blank=True, default=dict, verbose_name="lo que dice su gestión remota"
            ),
        ),
        migrations.AddField(
            model_name="webencontrada",
            name="maquina_gestionada",
            field=models.ForeignKey(
                blank=True,
                help_text="El servidor del que es la gestión remota.",
                null=True,
                on_delete=django.db.models.deletion.SET_NULL,
                related_name="gestion_remota",
                to="maquinas.maquina",
                verbose_name="gestiona a",
            ),
        ),
        migrations.AddField(
            model_name="webencontrada",
            name="pistas",
            field=models.JSONField(
                blank=True, default=list, verbose_name="pistas de su HTML"
            ),
        ),
        migrations.AddField(
            model_name="webencontrada",
            name="producto",
            field=models.CharField(
                blank=True,
                db_default="",
                default="",
                max_length=100,
                verbose_name="producto",
            ),
        ),
        migrations.AddField(
            model_name="webencontradaevent",
            name="categoria",
            field=models.CharField(
                blank=True,
                choices=[
                    ("gestion_remota", "Gestión remota de servidor"),
                    ("hipervisor", "Hipervisor"),
                    ("red", "Equipo de red"),
                    ("cortafuegos", "Cortafuegos"),
                    ("impresora", "Impresora"),
                    ("energia", "SAI y energía"),
                    ("almacenamiento", "Almacenamiento"),
                    ("camara", "Cámara y vídeo"),
                    ("telefonia", "Telefonía"),
                    ("industrial", "Climatización e industrial"),
                    ("panel", "Panel de administración"),
                    ("monitorizacion", "Monitorización"),
                    ("aplicaciones", "Servidor de aplicaciones"),
                    ("por_defecto", "Página por defecto"),
                    ("sin_clasificar", "Sin clasificar"),
                ],
                db_default="",
                default="",
                help_text="Lo que es, por lo que enseña. Vacía: aún sin clasificar.",
                max_length=20,
                verbose_name="categoría",
            ),
        ),
        migrations.AddField(
            model_name="webencontradaevent",
            name="cifrado_debil",
            field=models.CharField(
                blank=True,
                db_default="",
                default="",
                help_text="Solo saluda con TLS de antes: su protocolo y su cifrado.",
                max_length=100,
                verbose_name="cifrado débil",
            ),
        ),
        migrations.AddField(
            model_name="webencontradaevent",
            name="confianza",
            field=models.CharField(
                blank=True,
                choices=[("alta", "Alta"), ("media", "Media"), ("baja", "Baja")],
                db_default="",
                default="",
                help_text="Cuánto dice lo que se ha visto (un título claro: alta; una palabra suelta: baja).",
                max_length=5,
                verbose_name="confianza",
            ),
        ),
        migrations.AddField(
            model_name="webencontradaevent",
            name="gestion",
            field=models.CharField(
                blank=True,
                choices=[
                    ("automatica", "Por su nº de serie (escáner)"),
                    ("confirmada", "Confirmada por una persona"),
                ],
                db_default="",
                default="",
                max_length=12,
                verbose_name="asociada",
            ),
        ),
        migrations.AddField(
            model_name="webencontradaevent",
            name="gestion_el",
            field=models.DateTimeField(
                blank=True, null=True, verbose_name="asociada el"
            ),
        ),
        migrations.AddField(
            model_name="webencontradaevent",
            name="gestion_motivo",
            field=models.CharField(
                blank=True,
                db_default="",
                default="",
                max_length=300,
                verbose_name="por qué",
            ),
        ),
        migrations.AddField(
            model_name="webencontradaevent",
            name="gestion_por",
            field=models.ForeignKey(
                blank=True,
                db_constraint=False,
                null=True,
                on_delete=django.db.models.deletion.DO_NOTHING,
                related_name="+",
                related_query_name="+",
                to=settings.AUTH_USER_MODEL,
                verbose_name="asociada por",
            ),
        ),
        migrations.AddField(
            model_name="webencontradaevent",
            name="identificadores",
            field=models.JSONField(
                blank=True,
                default=dict,
                help_text="De la gestión remota de un servidor: su nº de serie, su modelo y su nombre, y de dónde sale cada uno.",
                verbose_name="identificadores",
            ),
        ),
        migrations.AddField(
            model_name="webencontradaevent",
            name="maquina_gestionada",
            field=models.ForeignKey(
                blank=True,
                db_constraint=False,
                help_text="El servidor del que es la gestión remota.",
                null=True,
                on_delete=django.db.models.deletion.DO_NOTHING,
                related_name="+",
                related_query_name="+",
                to="maquinas.maquina",
                verbose_name="gestiona a",
            ),
        ),
        migrations.AddField(
            model_name="webencontradaevent",
            name="producto",
            field=models.CharField(
                blank=True,
                db_default="",
                default="",
                max_length=100,
                verbose_name="producto",
            ),
        ),
        pgtrigger.migrations.AddTrigger(
            model_name="webencontrada",
            trigger=pgtrigger.compiler.Trigger(
                name="insert_insert",
                sql=pgtrigger.compiler.UpsertTriggerSql(
                    func='INSERT INTO "descubrimiento_webencontradaevent" ("aplicacion_id", "campos_extra", "categoria", "certificado_id", "cifrado_debil", "codigo", "comentarios", "confianza", "despliegue_id", "esquema", "estado", "gestion", "gestion_el", "gestion_motivo", "gestion_por_id", "host", "id", "identificadores", "maquina_gestionada_id", "pgh_context_id", "pgh_created_at", "pgh_label", "pgh_obj_id", "primera_vez", "producto", "puerto_id", "redirige_a", "revisada", "revisada_por_id", "servidor", "tipo", "titulo", "url") VALUES (NEW."aplicacion_id", NEW."campos_extra", NEW."categoria", NEW."certificado_id", NEW."cifrado_debil", NEW."codigo", NEW."comentarios", NEW."confianza", NEW."despliegue_id", NEW."esquema", NEW."estado", NEW."gestion", NEW."gestion_el", NEW."gestion_motivo", NEW."gestion_por_id", NEW."host", NEW."id", NEW."identificadores", NEW."maquina_gestionada_id", _pgh_attach_context(), NOW(), \'insert\', NEW."id", NEW."primera_vez", NEW."producto", NEW."puerto_id", NEW."redirige_a", NEW."revisada", NEW."revisada_por_id", NEW."servidor", NEW."tipo", NEW."titulo", NEW."url"); RETURN NULL;',
                    hash="b1b7eea6523ee366fe68fc47a8677771230da0fb",
                    operation="INSERT",
                    pgid="pgtrigger_insert_insert_fa5bf",
                    table="descubrimiento_webencontrada",
                    when="AFTER",
                ),
            ),
        ),
        pgtrigger.migrations.AddTrigger(
            model_name="webencontrada",
            trigger=pgtrigger.compiler.Trigger(
                name="update_update",
                sql=pgtrigger.compiler.UpsertTriggerSql(
                    condition='WHEN (OLD."aplicacion_id" IS DISTINCT FROM (NEW."aplicacion_id") OR OLD."campos_extra" IS DISTINCT FROM (NEW."campos_extra") OR OLD."categoria" IS DISTINCT FROM (NEW."categoria") OR OLD."certificado_id" IS DISTINCT FROM (NEW."certificado_id") OR OLD."cifrado_debil" IS DISTINCT FROM (NEW."cifrado_debil") OR OLD."codigo" IS DISTINCT FROM (NEW."codigo") OR OLD."comentarios" IS DISTINCT FROM (NEW."comentarios") OR OLD."confianza" IS DISTINCT FROM (NEW."confianza") OR OLD."despliegue_id" IS DISTINCT FROM (NEW."despliegue_id") OR OLD."esquema" IS DISTINCT FROM (NEW."esquema") OR OLD."estado" IS DISTINCT FROM (NEW."estado") OR OLD."gestion" IS DISTINCT FROM (NEW."gestion") OR OLD."gestion_el" IS DISTINCT FROM (NEW."gestion_el") OR OLD."gestion_motivo" IS DISTINCT FROM (NEW."gestion_motivo") OR OLD."gestion_por_id" IS DISTINCT FROM (NEW."gestion_por_id") OR OLD."host" IS DISTINCT FROM (NEW."host") OR OLD."id" IS DISTINCT FROM (NEW."id") OR OLD."identificadores" IS DISTINCT FROM (NEW."identificadores") OR OLD."maquina_gestionada_id" IS DISTINCT FROM (NEW."maquina_gestionada_id") OR OLD."primera_vez" IS DISTINCT FROM (NEW."primera_vez") OR OLD."producto" IS DISTINCT FROM (NEW."producto") OR OLD."puerto_id" IS DISTINCT FROM (NEW."puerto_id") OR OLD."redirige_a" IS DISTINCT FROM (NEW."redirige_a") OR OLD."revisada" IS DISTINCT FROM (NEW."revisada") OR OLD."revisada_por_id" IS DISTINCT FROM (NEW."revisada_por_id") OR OLD."servidor" IS DISTINCT FROM (NEW."servidor") OR OLD."tipo" IS DISTINCT FROM (NEW."tipo") OR OLD."titulo" IS DISTINCT FROM (NEW."titulo") OR OLD."url" IS DISTINCT FROM (NEW."url"))',
                    func='INSERT INTO "descubrimiento_webencontradaevent" ("aplicacion_id", "campos_extra", "categoria", "certificado_id", "cifrado_debil", "codigo", "comentarios", "confianza", "despliegue_id", "esquema", "estado", "gestion", "gestion_el", "gestion_motivo", "gestion_por_id", "host", "id", "identificadores", "maquina_gestionada_id", "pgh_context_id", "pgh_created_at", "pgh_label", "pgh_obj_id", "primera_vez", "producto", "puerto_id", "redirige_a", "revisada", "revisada_por_id", "servidor", "tipo", "titulo", "url") VALUES (NEW."aplicacion_id", NEW."campos_extra", NEW."categoria", NEW."certificado_id", NEW."cifrado_debil", NEW."codigo", NEW."comentarios", NEW."confianza", NEW."despliegue_id", NEW."esquema", NEW."estado", NEW."gestion", NEW."gestion_el", NEW."gestion_motivo", NEW."gestion_por_id", NEW."host", NEW."id", NEW."identificadores", NEW."maquina_gestionada_id", _pgh_attach_context(), NOW(), \'update\', NEW."id", NEW."primera_vez", NEW."producto", NEW."puerto_id", NEW."redirige_a", NEW."revisada", NEW."revisada_por_id", NEW."servidor", NEW."tipo", NEW."titulo", NEW."url"); RETURN NULL;',
                    hash="a6783a3a9c299b06b5f48f3173809befd304c5a8",
                    operation="UPDATE",
                    pgid="pgtrigger_update_update_2e6d5",
                    table="descubrimiento_webencontrada",
                    when="AFTER",
                ),
            ),
        ),
        pgtrigger.migrations.AddTrigger(
            model_name="webencontrada",
            trigger=pgtrigger.compiler.Trigger(
                name="delete_delete",
                sql=pgtrigger.compiler.UpsertTriggerSql(
                    func='INSERT INTO "descubrimiento_webencontradaevent" ("aplicacion_id", "campos_extra", "categoria", "certificado_id", "cifrado_debil", "codigo", "comentarios", "confianza", "despliegue_id", "esquema", "estado", "gestion", "gestion_el", "gestion_motivo", "gestion_por_id", "host", "id", "identificadores", "maquina_gestionada_id", "pgh_context_id", "pgh_created_at", "pgh_label", "pgh_obj_id", "primera_vez", "producto", "puerto_id", "redirige_a", "revisada", "revisada_por_id", "servidor", "tipo", "titulo", "url") VALUES (OLD."aplicacion_id", OLD."campos_extra", OLD."categoria", OLD."certificado_id", OLD."cifrado_debil", OLD."codigo", OLD."comentarios", OLD."confianza", OLD."despliegue_id", OLD."esquema", OLD."estado", OLD."gestion", OLD."gestion_el", OLD."gestion_motivo", OLD."gestion_por_id", OLD."host", OLD."id", OLD."identificadores", OLD."maquina_gestionada_id", _pgh_attach_context(), NOW(), \'delete\', OLD."id", OLD."primera_vez", OLD."producto", OLD."puerto_id", OLD."redirige_a", OLD."revisada", OLD."revisada_por_id", OLD."servidor", OLD."tipo", OLD."titulo", OLD."url"); RETURN NULL;',
                    hash="11eb29c1784b151f77f59937059b3c9a2d0cce4d",
                    operation="DELETE",
                    pgid="pgtrigger_delete_delete_951ba",
                    table="descubrimiento_webencontrada",
                    when="AFTER",
                ),
            ),
        ),
        migrations.AddField(
            model_name="gestiondescartada",
            name="maquina",
            field=models.ForeignKey(
                on_delete=django.db.models.deletion.CASCADE,
                related_name="+",
                to="maquinas.maquina",
                verbose_name="máquina",
            ),
        ),
        migrations.AddField(
            model_name="gestiondescartada",
            name="por",
            field=models.ForeignKey(
                blank=True,
                null=True,
                on_delete=django.db.models.deletion.SET_NULL,
                related_name="+",
                to=settings.AUTH_USER_MODEL,
                verbose_name="descartada por",
            ),
        ),
        migrations.AddField(
            model_name="gestiondescartada",
            name="web",
            field=models.ForeignKey(
                on_delete=django.db.models.deletion.CASCADE,
                related_name="gestion_descartada",
                to="descubrimiento.webencontrada",
                verbose_name="web",
            ),
        ),
        migrations.AddConstraint(
            model_name="gestiondescartada",
            constraint=models.UniqueConstraint(
                fields=("web", "maquina"), name="gestiondescartada_web_maquina_unica"
            ),
        ),
    ]
