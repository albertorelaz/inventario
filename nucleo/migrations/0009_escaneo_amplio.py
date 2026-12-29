"""
Ajustes: el escaneo amplio (todos los puertos TCP, a su ritmo: escaner/puertos.py, EscaneoAmplio). Solo se añade: su
frecuencia (No: no está en marcha hasta que alguien la elija), sus puertos (vacío: todos), su ritmo (300 conexiones por
segundo) y cuándo fue el último, con su valor en la base (db_default), como los de Exportar a Nagios: el código de
antes, mientras se migra, crea la fila de Ajustes con los de siempre. La ayuda de «Puertos que busca el escáner» dice
cuántos son ahora (unos 260). Los triggers del historial de Ajustes se vuelven a crear con los campos nuevos (sin la
fecha del último, que no cuenta como cambio).
"""
import django.core.validators
import pgtrigger.compiler
import pgtrigger.migrations
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("nucleo", "0008_nagios_elegir"),
    ]

    operations = [
        pgtrigger.migrations.RemoveTrigger(
            model_name="ajustes",
            name="insert_insert",
        ),
        pgtrigger.migrations.RemoveTrigger(
            model_name="ajustes",
            name="update_update",
        ),
        pgtrigger.migrations.RemoveTrigger(
            model_name="ajustes",
            name="delete_delete",
        ),
        migrations.AddField(
            model_name="ajustes",
            name="frecuencia_amplio",
            field=models.PositiveIntegerField(
                choices=[
                    (0, "No"),
                    (24, "Cada día"),
                    (168, "Cada semana"),
                    (720, "Cada 30 días"),
                ],
                db_default=0,
                default=0,
                help_text="Busca en todos los puertos TCP, no solo en los de arriba, para encontrar lo que se ha publicado en un puerto raro. Va despacio, a su ritmo: con 50 IPs, a 300 por segundo, unas 3 horas.",
                verbose_name="escaneo amplio",
            ),
        ),
        migrations.AddField(
            model_name="ajustes",
            name="puertos_amplio",
            field=models.CharField(
                blank=True,
                db_default="",
                default="",
                help_text="Vacío: todos (1-65535). O una lista con rangos: 1-10000, 27017.",
                max_length=500,
                verbose_name="puertos del escaneo amplio",
            ),
        ),
        migrations.AddField(
            model_name="ajustes",
            name="ritmo_amplio",
            field=models.PositiveIntegerField(
                db_default=300,
                default=300,
                help_text="Conexiones por segundo, como mucho, entre todas las IPs. Más rápido acaba antes, pero carga más la red y sus cortafuegos.",
                validators=[
                    django.core.validators.MinValueValidator(10),
                    django.core.validators.MaxValueValidator(5000),
                ],
                verbose_name="ritmo del escaneo amplio",
            ),
        ),
        migrations.AddField(
            model_name="ajustes",
            name="ultimo_escaneo_amplio",
            field=models.DateTimeField(
                blank=True,
                editable=False,
                null=True,
                verbose_name="último escaneo amplio",
            ),
        ),
        migrations.AddField(
            model_name="ajustesevent",
            name="frecuencia_amplio",
            field=models.PositiveIntegerField(
                choices=[
                    (0, "No"),
                    (24, "Cada día"),
                    (168, "Cada semana"),
                    (720, "Cada 30 días"),
                ],
                db_default=0,
                default=0,
                help_text="Busca en todos los puertos TCP, no solo en los de arriba, para encontrar lo que se ha publicado en un puerto raro. Va despacio, a su ritmo: con 50 IPs, a 300 por segundo, unas 3 horas.",
                verbose_name="escaneo amplio",
            ),
        ),
        migrations.AddField(
            model_name="ajustesevent",
            name="puertos_amplio",
            field=models.CharField(
                blank=True,
                db_default="",
                default="",
                help_text="Vacío: todos (1-65535). O una lista con rangos: 1-10000, 27017.",
                max_length=500,
                verbose_name="puertos del escaneo amplio",
            ),
        ),
        migrations.AddField(
            model_name="ajustesevent",
            name="ritmo_amplio",
            field=models.PositiveIntegerField(
                db_default=300,
                default=300,
                help_text="Conexiones por segundo, como mucho, entre todas las IPs. Más rápido acaba antes, pero carga más la red y sus cortafuegos.",
                validators=[
                    django.core.validators.MinValueValidator(10),
                    django.core.validators.MaxValueValidator(5000),
                ],
                verbose_name="ritmo del escaneo amplio",
            ),
        ),
        migrations.AlterField(
            model_name="ajustes",
            name="puertos_escaner",
            field=models.CharField(
                blank=True,
                help_text="Vacío: unos 260, los más comunes (servicios, gestión, bases de datos, aplicaciones, hipervisores...). O una lista con rangos: 1-1024, 3389, 8006.",
                max_length=500,
                verbose_name="puertos que busca el escáner",
            ),
        ),
        migrations.AlterField(
            model_name="ajustesevent",
            name="puertos_escaner",
            field=models.CharField(
                blank=True,
                help_text="Vacío: unos 260, los más comunes (servicios, gestión, bases de datos, aplicaciones, hipervisores...). O una lista con rangos: 1-1024, 3389, 8006.",
                max_length=500,
                verbose_name="puertos que busca el escáner",
            ),
        ),
        pgtrigger.migrations.AddTrigger(
            model_name="ajustes",
            trigger=pgtrigger.compiler.Trigger(
                name="insert_insert",
                sql=pgtrigger.compiler.UpsertTriggerSql(
                    func='INSERT INTO "nucleo_ajustesevent" ("dias_aviso", "dias_avistamientos", "dias_candidata", "dias_ip_reciente", "dias_software_sin_ver", "doble_factor", "enlace_codigo", "frecuencia_amplio", "frecuencia_puertos", "horas_apagada", "id", "id_instalacion", "logo_nombre", "macs_por_puerto", "minutos_escaner", "minutos_snmp", "moneda", "nagios_certificados", "nagios_puertos", "nagios_servidor_id", "nagios_snmp", "nagios_urls", "nombre", "pgh_context_id", "pgh_created_at", "pgh_label", "pgh_obj_id", "pie", "primeros_pasos", "puertos_amplio", "puertos_escaner", "ritmo_amplio", "separador_decimal", "software_que_no_se_apunta", "subtitulo", "url_codigo", "usa_vrf") VALUES (NEW."dias_aviso", NEW."dias_avistamientos", NEW."dias_candidata", NEW."dias_ip_reciente", NEW."dias_software_sin_ver", NEW."doble_factor", NEW."enlace_codigo", NEW."frecuencia_amplio", NEW."frecuencia_puertos", NEW."horas_apagada", NEW."id", NEW."id_instalacion", NEW."logo_nombre", NEW."macs_por_puerto", NEW."minutos_escaner", NEW."minutos_snmp", NEW."moneda", NEW."nagios_certificados", NEW."nagios_puertos", NEW."nagios_servidor_id", NEW."nagios_snmp", NEW."nagios_urls", NEW."nombre", _pgh_attach_context(), NOW(), \'insert\', NEW."id", NEW."pie", NEW."primeros_pasos", NEW."puertos_amplio", NEW."puertos_escaner", NEW."ritmo_amplio", NEW."separador_decimal", NEW."software_que_no_se_apunta", NEW."subtitulo", NEW."url_codigo", NEW."usa_vrf"); RETURN NULL;',
                    hash="f9aeb8717f42066c5fb0335952992f58a81785e2",
                    operation="INSERT",
                    pgid="pgtrigger_insert_insert_f77a8",
                    table="nucleo_ajustes",
                    when="AFTER",
                ),
            ),
        ),
        pgtrigger.migrations.AddTrigger(
            model_name="ajustes",
            trigger=pgtrigger.compiler.Trigger(
                name="update_update",
                sql=pgtrigger.compiler.UpsertTriggerSql(
                    condition='WHEN (OLD."dias_aviso" IS DISTINCT FROM (NEW."dias_aviso") OR OLD."dias_avistamientos" IS DISTINCT FROM (NEW."dias_avistamientos") OR OLD."dias_candidata" IS DISTINCT FROM (NEW."dias_candidata") OR OLD."dias_ip_reciente" IS DISTINCT FROM (NEW."dias_ip_reciente") OR OLD."dias_software_sin_ver" IS DISTINCT FROM (NEW."dias_software_sin_ver") OR OLD."doble_factor" IS DISTINCT FROM (NEW."doble_factor") OR OLD."enlace_codigo" IS DISTINCT FROM (NEW."enlace_codigo") OR OLD."frecuencia_amplio" IS DISTINCT FROM (NEW."frecuencia_amplio") OR OLD."frecuencia_puertos" IS DISTINCT FROM (NEW."frecuencia_puertos") OR OLD."horas_apagada" IS DISTINCT FROM (NEW."horas_apagada") OR OLD."id" IS DISTINCT FROM (NEW."id") OR OLD."id_instalacion" IS DISTINCT FROM (NEW."id_instalacion") OR OLD."logo_nombre" IS DISTINCT FROM (NEW."logo_nombre") OR OLD."macs_por_puerto" IS DISTINCT FROM (NEW."macs_por_puerto") OR OLD."minutos_escaner" IS DISTINCT FROM (NEW."minutos_escaner") OR OLD."minutos_snmp" IS DISTINCT FROM (NEW."minutos_snmp") OR OLD."moneda" IS DISTINCT FROM (NEW."moneda") OR OLD."nagios_certificados" IS DISTINCT FROM (NEW."nagios_certificados") OR OLD."nagios_puertos" IS DISTINCT FROM (NEW."nagios_puertos") OR OLD."nagios_servidor_id" IS DISTINCT FROM (NEW."nagios_servidor_id") OR OLD."nagios_snmp" IS DISTINCT FROM (NEW."nagios_snmp") OR OLD."nagios_urls" IS DISTINCT FROM (NEW."nagios_urls") OR OLD."nombre" IS DISTINCT FROM (NEW."nombre") OR OLD."pie" IS DISTINCT FROM (NEW."pie") OR OLD."primeros_pasos" IS DISTINCT FROM (NEW."primeros_pasos") OR OLD."puertos_amplio" IS DISTINCT FROM (NEW."puertos_amplio") OR OLD."puertos_escaner" IS DISTINCT FROM (NEW."puertos_escaner") OR OLD."ritmo_amplio" IS DISTINCT FROM (NEW."ritmo_amplio") OR OLD."separador_decimal" IS DISTINCT FROM (NEW."separador_decimal") OR OLD."software_que_no_se_apunta" IS DISTINCT FROM (NEW."software_que_no_se_apunta") OR OLD."subtitulo" IS DISTINCT FROM (NEW."subtitulo") OR OLD."url_codigo" IS DISTINCT FROM (NEW."url_codigo") OR OLD."usa_vrf" IS DISTINCT FROM (NEW."usa_vrf"))',
                    func='INSERT INTO "nucleo_ajustesevent" ("dias_aviso", "dias_avistamientos", "dias_candidata", "dias_ip_reciente", "dias_software_sin_ver", "doble_factor", "enlace_codigo", "frecuencia_amplio", "frecuencia_puertos", "horas_apagada", "id", "id_instalacion", "logo_nombre", "macs_por_puerto", "minutos_escaner", "minutos_snmp", "moneda", "nagios_certificados", "nagios_puertos", "nagios_servidor_id", "nagios_snmp", "nagios_urls", "nombre", "pgh_context_id", "pgh_created_at", "pgh_label", "pgh_obj_id", "pie", "primeros_pasos", "puertos_amplio", "puertos_escaner", "ritmo_amplio", "separador_decimal", "software_que_no_se_apunta", "subtitulo", "url_codigo", "usa_vrf") VALUES (NEW."dias_aviso", NEW."dias_avistamientos", NEW."dias_candidata", NEW."dias_ip_reciente", NEW."dias_software_sin_ver", NEW."doble_factor", NEW."enlace_codigo", NEW."frecuencia_amplio", NEW."frecuencia_puertos", NEW."horas_apagada", NEW."id", NEW."id_instalacion", NEW."logo_nombre", NEW."macs_por_puerto", NEW."minutos_escaner", NEW."minutos_snmp", NEW."moneda", NEW."nagios_certificados", NEW."nagios_puertos", NEW."nagios_servidor_id", NEW."nagios_snmp", NEW."nagios_urls", NEW."nombre", _pgh_attach_context(), NOW(), \'update\', NEW."id", NEW."pie", NEW."primeros_pasos", NEW."puertos_amplio", NEW."puertos_escaner", NEW."ritmo_amplio", NEW."separador_decimal", NEW."software_que_no_se_apunta", NEW."subtitulo", NEW."url_codigo", NEW."usa_vrf"); RETURN NULL;',
                    hash="2459fae1186d0615fca64657a63dfb7955d8ce26",
                    operation="UPDATE",
                    pgid="pgtrigger_update_update_78716",
                    table="nucleo_ajustes",
                    when="AFTER",
                ),
            ),
        ),
        pgtrigger.migrations.AddTrigger(
            model_name="ajustes",
            trigger=pgtrigger.compiler.Trigger(
                name="delete_delete",
                sql=pgtrigger.compiler.UpsertTriggerSql(
                    func='INSERT INTO "nucleo_ajustesevent" ("dias_aviso", "dias_avistamientos", "dias_candidata", "dias_ip_reciente", "dias_software_sin_ver", "doble_factor", "enlace_codigo", "frecuencia_amplio", "frecuencia_puertos", "horas_apagada", "id", "id_instalacion", "logo_nombre", "macs_por_puerto", "minutos_escaner", "minutos_snmp", "moneda", "nagios_certificados", "nagios_puertos", "nagios_servidor_id", "nagios_snmp", "nagios_urls", "nombre", "pgh_context_id", "pgh_created_at", "pgh_label", "pgh_obj_id", "pie", "primeros_pasos", "puertos_amplio", "puertos_escaner", "ritmo_amplio", "separador_decimal", "software_que_no_se_apunta", "subtitulo", "url_codigo", "usa_vrf") VALUES (OLD."dias_aviso", OLD."dias_avistamientos", OLD."dias_candidata", OLD."dias_ip_reciente", OLD."dias_software_sin_ver", OLD."doble_factor", OLD."enlace_codigo", OLD."frecuencia_amplio", OLD."frecuencia_puertos", OLD."horas_apagada", OLD."id", OLD."id_instalacion", OLD."logo_nombre", OLD."macs_por_puerto", OLD."minutos_escaner", OLD."minutos_snmp", OLD."moneda", OLD."nagios_certificados", OLD."nagios_puertos", OLD."nagios_servidor_id", OLD."nagios_snmp", OLD."nagios_urls", OLD."nombre", _pgh_attach_context(), NOW(), \'delete\', OLD."id", OLD."pie", OLD."primeros_pasos", OLD."puertos_amplio", OLD."puertos_escaner", OLD."ritmo_amplio", OLD."separador_decimal", OLD."software_que_no_se_apunta", OLD."subtitulo", OLD."url_codigo", OLD."usa_vrf"); RETURN NULL;',
                    hash="4df2c0c12aac59c783cdb2d60e35076b6bd49286",
                    operation="DELETE",
                    pgid="pgtrigger_delete_delete_a9e7f",
                    table="nucleo_ajustes",
                    when="AFTER",
                ),
            ),
        ),
    ]
