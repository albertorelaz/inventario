"""
Red: lo que dice cada puerto abierto al saludarle (la identificación de servicios del escaneo de puertos:
escaner/identificacion.py). Solo se añade: el servicio identificado, el producto, la versión, lo que contesta, el
riesgo, si habla TLS o HTTP y cuándo se identificó, todo vacío hasta el siguiente escaneo. Con su valor en la base
(db_default): actualizar.sh migra mientras el escáner de antes sigue dando de alta puertos sin estos campos. Los
triggers del historial de los puertos se vuelven a crear con los campos nuevos (sin la fecha de la identificación, que
no cuenta como cambio). Hacia atrás, los campos se van.
"""
import pgtrigger.compiler
import pgtrigger.migrations
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("red", "0003_initial"),
    ]

    operations = [
        pgtrigger.migrations.RemoveTrigger(
            model_name="puertoabierto",
            name="insert_insert",
        ),
        pgtrigger.migrations.RemoveTrigger(
            model_name="puertoabierto",
            name="update_update",
        ),
        pgtrigger.migrations.RemoveTrigger(
            model_name="puertoabierto",
            name="delete_delete",
        ),
        migrations.AddField(
            model_name="puertoabierto",
            name="detalle",
            field=models.CharField(
                blank=True,
                db_default="",
                default="",
                editable=False,
                help_text="Lo que dice el puerto al saludarle, limpio y recortado.",
                max_length=300,
                verbose_name="lo que contesta",
            ),
        ),
        migrations.AddField(
            model_name="puertoabierto",
            name="http",
            field=models.BooleanField(
                db_default=False,
                default=False,
                editable=False,
                verbose_name="habla HTTP",
            ),
        ),
        migrations.AddField(
            model_name="puertoabierto",
            name="identificado",
            field=models.DateTimeField(
                blank=True,
                editable=False,
                help_text="La última vez que se le preguntó qué es.",
                null=True,
                verbose_name="identificado",
            ),
        ),
        migrations.AddField(
            model_name="puertoabierto",
            name="producto",
            field=models.CharField(
                blank=True,
                db_default="",
                default="",
                editable=False,
                help_text="El programa que contesta (OpenSSH, Redis, Apache Tomcat...), según su saludo.",
                max_length=100,
                verbose_name="producto",
            ),
        ),
        migrations.AddField(
            model_name="puertoabierto",
            name="riesgo",
            field=models.CharField(
                blank=True,
                choices=[
                    ("ajp", "AJP abierto (Ghostcat)"),
                    ("jdwp", "Depuración remota de Java abierta"),
                    ("rmi", "Java RMI abierto"),
                    ("redis", "Redis sin contraseña"),
                    ("memcached", "Memcached sin contraseña"),
                    ("mongodb", "MongoDB sin contraseña"),
                    ("elasticsearch", "Elasticsearch sin contraseña"),
                    ("docker", "API de Docker sin protección"),
                    ("kubelet", "kubelet sin autenticación"),
                    ("kubernetes", "API de Kubernetes con acceso anónimo"),
                    ("etcd", "etcd sin cifrar"),
                    ("telnet", "Telnet abierto"),
                    ("vnc", "VNC sin contraseña"),
                    ("mqtt", "MQTT sin contraseña"),
                    ("rdp", "Escritorio remoto sin NLA"),
                ],
                db_default="",
                default="",
                editable=False,
                help_text="Si lo que hay es peligroso tenerlo abierto a la red (da un aviso «Servicio expuesto»).",
                max_length=20,
                verbose_name="riesgo",
            ),
        ),
        migrations.AddField(
            model_name="puertoabierto",
            name="servicio_visto",
            field=models.CharField(
                blank=True,
                db_default="",
                default="",
                editable=False,
                help_text="El que se ha reconocido por cómo saluda el puerto.",
                max_length=60,
                verbose_name="servicio identificado",
            ),
        ),
        migrations.AddField(
            model_name="puertoabierto",
            name="tls",
            field=models.BooleanField(
                db_default=False,
                default=False,
                editable=False,
                verbose_name="habla TLS",
            ),
        ),
        migrations.AddField(
            model_name="puertoabierto",
            name="version",
            field=models.CharField(
                blank=True,
                db_default="",
                default="",
                editable=False,
                help_text="La que dice el propio programa (puede estar oculta o ser falsa).",
                max_length=60,
                verbose_name="versión",
            ),
        ),
        migrations.AddField(
            model_name="puertoabiertoevent",
            name="detalle",
            field=models.CharField(
                blank=True,
                db_default="",
                default="",
                editable=False,
                help_text="Lo que dice el puerto al saludarle, limpio y recortado.",
                max_length=300,
                verbose_name="lo que contesta",
            ),
        ),
        migrations.AddField(
            model_name="puertoabiertoevent",
            name="http",
            field=models.BooleanField(
                db_default=False,
                default=False,
                editable=False,
                verbose_name="habla HTTP",
            ),
        ),
        migrations.AddField(
            model_name="puertoabiertoevent",
            name="producto",
            field=models.CharField(
                blank=True,
                db_default="",
                default="",
                editable=False,
                help_text="El programa que contesta (OpenSSH, Redis, Apache Tomcat...), según su saludo.",
                max_length=100,
                verbose_name="producto",
            ),
        ),
        migrations.AddField(
            model_name="puertoabiertoevent",
            name="riesgo",
            field=models.CharField(
                blank=True,
                choices=[
                    ("ajp", "AJP abierto (Ghostcat)"),
                    ("jdwp", "Depuración remota de Java abierta"),
                    ("rmi", "Java RMI abierto"),
                    ("redis", "Redis sin contraseña"),
                    ("memcached", "Memcached sin contraseña"),
                    ("mongodb", "MongoDB sin contraseña"),
                    ("elasticsearch", "Elasticsearch sin contraseña"),
                    ("docker", "API de Docker sin protección"),
                    ("kubelet", "kubelet sin autenticación"),
                    ("kubernetes", "API de Kubernetes con acceso anónimo"),
                    ("etcd", "etcd sin cifrar"),
                    ("telnet", "Telnet abierto"),
                    ("vnc", "VNC sin contraseña"),
                    ("mqtt", "MQTT sin contraseña"),
                    ("rdp", "Escritorio remoto sin NLA"),
                ],
                db_default="",
                default="",
                editable=False,
                help_text="Si lo que hay es peligroso tenerlo abierto a la red (da un aviso «Servicio expuesto»).",
                max_length=20,
                verbose_name="riesgo",
            ),
        ),
        migrations.AddField(
            model_name="puertoabiertoevent",
            name="servicio_visto",
            field=models.CharField(
                blank=True,
                db_default="",
                default="",
                editable=False,
                help_text="El que se ha reconocido por cómo saluda el puerto.",
                max_length=60,
                verbose_name="servicio identificado",
            ),
        ),
        migrations.AddField(
            model_name="puertoabiertoevent",
            name="tls",
            field=models.BooleanField(
                db_default=False,
                default=False,
                editable=False,
                verbose_name="habla TLS",
            ),
        ),
        migrations.AddField(
            model_name="puertoabiertoevent",
            name="version",
            field=models.CharField(
                blank=True,
                db_default="",
                default="",
                editable=False,
                help_text="La que dice el propio programa (puede estar oculta o ser falsa).",
                max_length=60,
                verbose_name="versión",
            ),
        ),
        pgtrigger.migrations.AddTrigger(
            model_name="puertoabierto",
            trigger=pgtrigger.compiler.Trigger(
                name="insert_insert",
                sql=pgtrigger.compiler.UpsertTriggerSql(
                    func='INSERT INTO "red_puertoabiertoevent" ("aplicacion_id", "campos_extra", "comentarios", "descripcion", "detalle", "estado", "http", "id", "ip_id", "pgh_context_id", "pgh_created_at", "pgh_label", "pgh_obj_id", "primera", "producto", "protocolo", "puerto", "riesgo", "servicio", "servicio_visto", "tls", "version") VALUES (NEW."aplicacion_id", NEW."campos_extra", NEW."comentarios", NEW."descripcion", NEW."detalle", NEW."estado", NEW."http", NEW."id", NEW."ip_id", _pgh_attach_context(), NOW(), \'insert\', NEW."id", NEW."primera", NEW."producto", NEW."protocolo", NEW."puerto", NEW."riesgo", NEW."servicio", NEW."servicio_visto", NEW."tls", NEW."version"); RETURN NULL;',
                    hash="9db25b44057e1344df3b45a0c10d02ff72618c77",
                    operation="INSERT",
                    pgid="pgtrigger_insert_insert_3d359",
                    table="red_puertoabierto",
                    when="AFTER",
                ),
            ),
        ),
        pgtrigger.migrations.AddTrigger(
            model_name="puertoabierto",
            trigger=pgtrigger.compiler.Trigger(
                name="update_update",
                sql=pgtrigger.compiler.UpsertTriggerSql(
                    condition='WHEN (OLD."aplicacion_id" IS DISTINCT FROM (NEW."aplicacion_id") OR OLD."campos_extra" IS DISTINCT FROM (NEW."campos_extra") OR OLD."comentarios" IS DISTINCT FROM (NEW."comentarios") OR OLD."descripcion" IS DISTINCT FROM (NEW."descripcion") OR OLD."detalle" IS DISTINCT FROM (NEW."detalle") OR OLD."estado" IS DISTINCT FROM (NEW."estado") OR OLD."http" IS DISTINCT FROM (NEW."http") OR OLD."id" IS DISTINCT FROM (NEW."id") OR OLD."ip_id" IS DISTINCT FROM (NEW."ip_id") OR OLD."primera" IS DISTINCT FROM (NEW."primera") OR OLD."producto" IS DISTINCT FROM (NEW."producto") OR OLD."protocolo" IS DISTINCT FROM (NEW."protocolo") OR OLD."puerto" IS DISTINCT FROM (NEW."puerto") OR OLD."riesgo" IS DISTINCT FROM (NEW."riesgo") OR OLD."servicio" IS DISTINCT FROM (NEW."servicio") OR OLD."servicio_visto" IS DISTINCT FROM (NEW."servicio_visto") OR OLD."tls" IS DISTINCT FROM (NEW."tls") OR OLD."version" IS DISTINCT FROM (NEW."version"))',
                    func='INSERT INTO "red_puertoabiertoevent" ("aplicacion_id", "campos_extra", "comentarios", "descripcion", "detalle", "estado", "http", "id", "ip_id", "pgh_context_id", "pgh_created_at", "pgh_label", "pgh_obj_id", "primera", "producto", "protocolo", "puerto", "riesgo", "servicio", "servicio_visto", "tls", "version") VALUES (NEW."aplicacion_id", NEW."campos_extra", NEW."comentarios", NEW."descripcion", NEW."detalle", NEW."estado", NEW."http", NEW."id", NEW."ip_id", _pgh_attach_context(), NOW(), \'update\', NEW."id", NEW."primera", NEW."producto", NEW."protocolo", NEW."puerto", NEW."riesgo", NEW."servicio", NEW."servicio_visto", NEW."tls", NEW."version"); RETURN NULL;',
                    hash="a876ba55813327f534d075efb0300bb5d43c2a20",
                    operation="UPDATE",
                    pgid="pgtrigger_update_update_12648",
                    table="red_puertoabierto",
                    when="AFTER",
                ),
            ),
        ),
        pgtrigger.migrations.AddTrigger(
            model_name="puertoabierto",
            trigger=pgtrigger.compiler.Trigger(
                name="delete_delete",
                sql=pgtrigger.compiler.UpsertTriggerSql(
                    func='INSERT INTO "red_puertoabiertoevent" ("aplicacion_id", "campos_extra", "comentarios", "descripcion", "detalle", "estado", "http", "id", "ip_id", "pgh_context_id", "pgh_created_at", "pgh_label", "pgh_obj_id", "primera", "producto", "protocolo", "puerto", "riesgo", "servicio", "servicio_visto", "tls", "version") VALUES (OLD."aplicacion_id", OLD."campos_extra", OLD."comentarios", OLD."descripcion", OLD."detalle", OLD."estado", OLD."http", OLD."id", OLD."ip_id", _pgh_attach_context(), NOW(), \'delete\', OLD."id", OLD."primera", OLD."producto", OLD."protocolo", OLD."puerto", OLD."riesgo", OLD."servicio", OLD."servicio_visto", OLD."tls", OLD."version"); RETURN NULL;',
                    hash="b1ad0a051aa61a4ea96a845adab5efe6a21bff7f",
                    operation="DELETE",
                    pgid="pgtrigger_delete_delete_f3e4f",
                    table="red_puertoabierto",
                    when="AFTER",
                ),
            ),
        ),
    ]
