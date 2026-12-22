"""
Antes de los perfiles de hipervisor, un clúster podía llevar cualquier perfil de acceso (el formulario y el Excel no
miraban su tipo). Ahora solo uno de la API de vCenter o de Proxmox VE (Cluster.clean): uno de SNMP o del cortafuegos
en un clúster no servía para nada, y con él no se podría guardar ni el clúster ni el perfil (PerfilAcceso.clean: el
de un clúster no puede ser de SNMP). Se le quita al clúster, con su motivo en el historial; el perfil no cambia.
"""
import pghistory
from django.db import migrations

DE_HIPERVISOR = ('proxmox', 'vcenter')      # descubrimiento.models.DE_HIPERVISOR


def quita_los_de_otro_tipo(apps, schema_editor):
    Cluster = apps.get_model('maquinas', 'Cluster')
    clusteres = list(Cluster.objects.filter(perfil_de_acceso__isnull=False)
                     .exclude(perfil_de_acceso__tipo__in=DE_HIPERVISOR).order_by('pk'))
    with pghistory.context(usuario='Migración', motivo='Un clúster solo se lee con un perfil de vCenter o de Proxmox '
                                                       'VE: se le quita el de otro tipo'):
        for cluster in clusteres:
            cluster.perfil_de_acceso = None
            cluster.save(update_fields=['perfil_de_acceso'])
    if clusteres:
        print(f'\n    {len(clusteres)} clúster(es) sin el perfil de acceso de SNMP o del cortafuegos que llevaban')


class Migration(migrations.Migration):

    # como 0021: basta el PerfilAcceso de descubrimiento 0002, que ya tiene su tipo
    dependencies = [
        ("descubrimiento", "0002_initial"),
        ("maquinas", "0021_perfil_del_cluster"),
    ]

    operations = [
        migrations.RunPython(quita_los_de_otro_tipo, migrations.RunPython.noop),
    ]
