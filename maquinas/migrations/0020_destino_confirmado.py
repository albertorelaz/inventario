"""
Máquinas: el destino confirmado, adónde puede mandar la lectura las credenciales de su perfil de acceso (su IP
principal o, si no tiene, su nombre: descubrimiento/probar.donde). Lo deja quien puede cambiar los perfiles; si lo
cambia otro, la lectura no le manda nada hasta que lo confirme (Lecturas SNMP). Las que ya tienen perfil se quedan
con el de ahora, como si se acabara de confirmar: el cambio queda en su historial, con el autor «Migración». Hacia
atrás, el campo se va.
"""
import pghistory
import pgtrigger.compiler
import pgtrigger.migrations
from django.db import migrations, models


def confirma_los_de_ahora(apps, schema_editor):
    Maquina = apps.get_model('maquinas', 'Maquina')
    with pghistory.context(usuario='Migración', motivo='Destino de las máquinas con perfil de acceso, confirmado'):
        for m in Maquina.objects.filter(perfil_de_acceso__isnull=False).select_related('ip_principal'):
            # como probar.donde (str de DireccionIP: la IP sin máscara, o nada si no lo es)
            destino = str(getattr(m.ip_principal.direccion, 'ip', '')) if m.ip_principal_id else m.nombre
            Maquina.objects.filter(pk=m.pk).update(destino_confirmado=destino)


class Migration(migrations.Migration):

    dependencies = [
        ("maquinas", "0019_serie_unica"),
    ]

    operations = [
        pgtrigger.migrations.RemoveTrigger(
            model_name="maquina",
            name="insert_insert",
        ),
        pgtrigger.migrations.RemoveTrigger(
            model_name="maquina",
            name="update_update",
        ),
        pgtrigger.migrations.RemoveTrigger(
            model_name="maquina",
            name="delete_delete",
        ),
        migrations.AddField(
            model_name="maquina",
            name="destino_confirmado",
            field=models.CharField(
                blank=True,
                editable=False,
                help_text="Adónde se le mandan las credenciales de su perfil de acceso (su IP principal o, si no tiene, su nombre), como lo dejó la administración. Si cambia, la lectura no se las manda hasta que se vuelva a confirmar (Lecturas SNMP).",
                max_length=150,
                verbose_name="destino confirmado",
            ),
        ),
        migrations.AddField(
            model_name="maquinaevent",
            name="destino_confirmado",
            field=models.CharField(
                blank=True,
                editable=False,
                help_text="Adónde se le mandan las credenciales de su perfil de acceso (su IP principal o, si no tiene, su nombre), como lo dejó la administración. Si cambia, la lectura no se las manda hasta que se vuelva a confirmar (Lecturas SNMP).",
                max_length=150,
                verbose_name="destino confirmado",
            ),
        ),
        pgtrigger.migrations.AddTrigger(
            model_name="maquina",
            trigger=pgtrigger.compiler.Trigger(
                name="insert_insert",
                sql=pgtrigger.compiler.UpsertTriggerSql(
                    func='INSERT INTO "maquinas_maquinaevent" ("almacenamiento", "campos_extra", "categoria_id", "cluster_id", "comentarios", "cpu", "criticidad", "departamento_id", "descripcion", "destino_confirmado", "disco_mb", "entrada_gestor", "estado", "excluir_descubrimiento", "fecha_baja", "fecha_compra", "fin_garantia", "host_id", "id", "imei", "imei_2", "ip_principal_id", "memoria_mb", "modelo_id", "nombre", "num_inventario", "num_serie", "origen_alta", "perfil_de_acceso_id", "pgh_context_id", "pgh_created_at", "pgh_label", "pgh_obj_id", "proveedor_id", "responsable_id", "sede_id", "sistema_operativo_id", "tipo", "ubicacion_id", "usuario_admin") VALUES (NEW."almacenamiento", NEW."campos_extra", NEW."categoria_id", NEW."cluster_id", NEW."comentarios", NEW."cpu", NEW."criticidad", NEW."departamento_id", NEW."descripcion", NEW."destino_confirmado", NEW."disco_mb", NEW."entrada_gestor", NEW."estado", NEW."excluir_descubrimiento", NEW."fecha_baja", NEW."fecha_compra", NEW."fin_garantia", NEW."host_id", NEW."id", NEW."imei", NEW."imei_2", NEW."ip_principal_id", NEW."memoria_mb", NEW."modelo_id", NEW."nombre", NEW."num_inventario", NEW."num_serie", NEW."origen_alta", NEW."perfil_de_acceso_id", _pgh_attach_context(), NOW(), \'insert\', NEW."id", NEW."proveedor_id", NEW."responsable_id", NEW."sede_id", NEW."sistema_operativo_id", NEW."tipo", NEW."ubicacion_id", NEW."usuario_admin"); RETURN NULL;',
                    hash="688f24a7fe0e64647a84a5d75a6b4775672d67bb",
                    operation="INSERT",
                    pgid="pgtrigger_insert_insert_2cd4c",
                    table="maquinas_maquina",
                    when="AFTER",
                ),
            ),
        ),
        pgtrigger.migrations.AddTrigger(
            model_name="maquina",
            trigger=pgtrigger.compiler.Trigger(
                name="update_update",
                sql=pgtrigger.compiler.UpsertTriggerSql(
                    condition='WHEN (OLD."almacenamiento" IS DISTINCT FROM (NEW."almacenamiento") OR OLD."campos_extra" IS DISTINCT FROM (NEW."campos_extra") OR OLD."categoria_id" IS DISTINCT FROM (NEW."categoria_id") OR OLD."cluster_id" IS DISTINCT FROM (NEW."cluster_id") OR OLD."comentarios" IS DISTINCT FROM (NEW."comentarios") OR OLD."cpu" IS DISTINCT FROM (NEW."cpu") OR OLD."criticidad" IS DISTINCT FROM (NEW."criticidad") OR OLD."departamento_id" IS DISTINCT FROM (NEW."departamento_id") OR OLD."descripcion" IS DISTINCT FROM (NEW."descripcion") OR OLD."destino_confirmado" IS DISTINCT FROM (NEW."destino_confirmado") OR OLD."disco_mb" IS DISTINCT FROM (NEW."disco_mb") OR OLD."entrada_gestor" IS DISTINCT FROM (NEW."entrada_gestor") OR OLD."estado" IS DISTINCT FROM (NEW."estado") OR OLD."excluir_descubrimiento" IS DISTINCT FROM (NEW."excluir_descubrimiento") OR OLD."fecha_baja" IS DISTINCT FROM (NEW."fecha_baja") OR OLD."fecha_compra" IS DISTINCT FROM (NEW."fecha_compra") OR OLD."fin_garantia" IS DISTINCT FROM (NEW."fin_garantia") OR OLD."host_id" IS DISTINCT FROM (NEW."host_id") OR OLD."id" IS DISTINCT FROM (NEW."id") OR OLD."imei" IS DISTINCT FROM (NEW."imei") OR OLD."imei_2" IS DISTINCT FROM (NEW."imei_2") OR OLD."ip_principal_id" IS DISTINCT FROM (NEW."ip_principal_id") OR OLD."memoria_mb" IS DISTINCT FROM (NEW."memoria_mb") OR OLD."modelo_id" IS DISTINCT FROM (NEW."modelo_id") OR OLD."nombre" IS DISTINCT FROM (NEW."nombre") OR OLD."num_inventario" IS DISTINCT FROM (NEW."num_inventario") OR OLD."num_serie" IS DISTINCT FROM (NEW."num_serie") OR OLD."origen_alta" IS DISTINCT FROM (NEW."origen_alta") OR OLD."perfil_de_acceso_id" IS DISTINCT FROM (NEW."perfil_de_acceso_id") OR OLD."proveedor_id" IS DISTINCT FROM (NEW."proveedor_id") OR OLD."responsable_id" IS DISTINCT FROM (NEW."responsable_id") OR OLD."sede_id" IS DISTINCT FROM (NEW."sede_id") OR OLD."sistema_operativo_id" IS DISTINCT FROM (NEW."sistema_operativo_id") OR OLD."tipo" IS DISTINCT FROM (NEW."tipo") OR OLD."ubicacion_id" IS DISTINCT FROM (NEW."ubicacion_id") OR OLD."usuario_admin" IS DISTINCT FROM (NEW."usuario_admin"))',
                    func='INSERT INTO "maquinas_maquinaevent" ("almacenamiento", "campos_extra", "categoria_id", "cluster_id", "comentarios", "cpu", "criticidad", "departamento_id", "descripcion", "destino_confirmado", "disco_mb", "entrada_gestor", "estado", "excluir_descubrimiento", "fecha_baja", "fecha_compra", "fin_garantia", "host_id", "id", "imei", "imei_2", "ip_principal_id", "memoria_mb", "modelo_id", "nombre", "num_inventario", "num_serie", "origen_alta", "perfil_de_acceso_id", "pgh_context_id", "pgh_created_at", "pgh_label", "pgh_obj_id", "proveedor_id", "responsable_id", "sede_id", "sistema_operativo_id", "tipo", "ubicacion_id", "usuario_admin") VALUES (NEW."almacenamiento", NEW."campos_extra", NEW."categoria_id", NEW."cluster_id", NEW."comentarios", NEW."cpu", NEW."criticidad", NEW."departamento_id", NEW."descripcion", NEW."destino_confirmado", NEW."disco_mb", NEW."entrada_gestor", NEW."estado", NEW."excluir_descubrimiento", NEW."fecha_baja", NEW."fecha_compra", NEW."fin_garantia", NEW."host_id", NEW."id", NEW."imei", NEW."imei_2", NEW."ip_principal_id", NEW."memoria_mb", NEW."modelo_id", NEW."nombre", NEW."num_inventario", NEW."num_serie", NEW."origen_alta", NEW."perfil_de_acceso_id", _pgh_attach_context(), NOW(), \'update\', NEW."id", NEW."proveedor_id", NEW."responsable_id", NEW."sede_id", NEW."sistema_operativo_id", NEW."tipo", NEW."ubicacion_id", NEW."usuario_admin"); RETURN NULL;',
                    hash="61ab2db24390bd1d57b8cb45f2d2e1410e45899e",
                    operation="UPDATE",
                    pgid="pgtrigger_update_update_129f9",
                    table="maquinas_maquina",
                    when="AFTER",
                ),
            ),
        ),
        pgtrigger.migrations.AddTrigger(
            model_name="maquina",
            trigger=pgtrigger.compiler.Trigger(
                name="delete_delete",
                sql=pgtrigger.compiler.UpsertTriggerSql(
                    func='INSERT INTO "maquinas_maquinaevent" ("almacenamiento", "campos_extra", "categoria_id", "cluster_id", "comentarios", "cpu", "criticidad", "departamento_id", "descripcion", "destino_confirmado", "disco_mb", "entrada_gestor", "estado", "excluir_descubrimiento", "fecha_baja", "fecha_compra", "fin_garantia", "host_id", "id", "imei", "imei_2", "ip_principal_id", "memoria_mb", "modelo_id", "nombre", "num_inventario", "num_serie", "origen_alta", "perfil_de_acceso_id", "pgh_context_id", "pgh_created_at", "pgh_label", "pgh_obj_id", "proveedor_id", "responsable_id", "sede_id", "sistema_operativo_id", "tipo", "ubicacion_id", "usuario_admin") VALUES (OLD."almacenamiento", OLD."campos_extra", OLD."categoria_id", OLD."cluster_id", OLD."comentarios", OLD."cpu", OLD."criticidad", OLD."departamento_id", OLD."descripcion", OLD."destino_confirmado", OLD."disco_mb", OLD."entrada_gestor", OLD."estado", OLD."excluir_descubrimiento", OLD."fecha_baja", OLD."fecha_compra", OLD."fin_garantia", OLD."host_id", OLD."id", OLD."imei", OLD."imei_2", OLD."ip_principal_id", OLD."memoria_mb", OLD."modelo_id", OLD."nombre", OLD."num_inventario", OLD."num_serie", OLD."origen_alta", OLD."perfil_de_acceso_id", _pgh_attach_context(), NOW(), \'delete\', OLD."id", OLD."proveedor_id", OLD."responsable_id", OLD."sede_id", OLD."sistema_operativo_id", OLD."tipo", OLD."ubicacion_id", OLD."usuario_admin"); RETURN NULL;',
                    hash="9679a635dd7549fddfa93d2d358f03ef6722a98e",
                    operation="DELETE",
                    pgid="pgtrigger_delete_delete_b130d",
                    table="maquinas_maquina",
                    when="AFTER",
                ),
            ),
        ),
        migrations.RunPython(confirma_los_de_ahora, migrations.RunPython.noop),
    ]
