"""
Los tipos de ubicación con los que empieza toda instalación (el administrador añade, cambia o borra los suyos); su
icono sale del nombre (ubicaciones.models.ICONOS_POR_NOMBRE). Crea los que falten, sin distinguir mayúsculas. Su
alta queda en el historial de cada tipo, sin contexto.

Va sola (sin cambios de tablas) para que las altas, con los triggers del historial, no compartan transacción con los
CREATE y ALTER TABLE de 0001. Hacia atrás no hace nada: la tabla desaparece al deshacer 0001.
"""
from django.db import migrations


POR_DEFECTO = ('Edificio', 'Planta', 'Aula', 'Despacho', 'CPD', 'Sala SAI', 'Armario o rack', 'Puesto', 'Otro')


def crea_tipos(apps, schema_editor):
    TipoUbicacion = apps.get_model('ubicaciones', 'TipoUbicacion')
    for nombre in POR_DEFECTO:
        if not TipoUbicacion.objects.filter(nombre__iexact=nombre).exists():
            TipoUbicacion.objects.create(nombre=nombre)


class Migration(migrations.Migration):

    dependencies = [
        ('ubicaciones', '0001_initial'),
    ]

    operations = [
        migrations.RunPython(crea_tipos, migrations.RunPython.noop),
    ]
