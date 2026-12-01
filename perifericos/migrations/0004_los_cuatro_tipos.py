# Los cuatro tipos de periférico con los que empieza toda instalación, los
# de la lista fija de antes, también en una base vacía: su plural (el título de su lista hasta ahora,
# perifericos/vistas.py) y su icono (nucleo/iconos.py) van escritos aquí, en el menú en este orden y prestables. El
# administrador añade, cambia o borra los suyos. Va aparte de la que crea la tabla: una migración de datos no comparte
# transacción con un cambio de la misma tabla con triggers pendientes. Hacia atrás no hay nada que deshacer.

from django.db import migrations

# (nombre, plural, icono, orden)
POR_DEFECTO = (
    ('Monitor', 'Monitores', 'ti-device-desktop', 1),
    ('Cámara', 'Cámaras', 'ti-device-computer-camera', 2),
    ('Micrófono', 'Micrófonos', 'ti-microphone', 3),
    ('Otro', 'Otros periféricos', 'ti-device-usb', 4),
)


def crea_tipos(apps, schema_editor):
    """Crea los que falten: uno que ya se llame así (sin mayúsculas ni tildes) se queda como está. Sin contexto en el
    historial, como los tipos de ubicación (ubicaciones 0003): su alta es la de la instalación."""
    TipoPeriferico = apps.get_model('perifericos', 'TipoPeriferico')
    for nombre, plural, icono, orden in POR_DEFECTO:
        if not TipoPeriferico.objects.filter(nombre__unaccent__iexact=nombre).exists():
            TipoPeriferico.objects.create(nombre=nombre, nombre_plural=plural, icono_propio=icono, orden=orden,
                                          en_menu=True, se_presta=True)


class Migration(migrations.Migration):

    dependencies = [
        ('perifericos', '0003_tipos_de_periferico'),
    ]

    operations = [
        migrations.RunPython(crea_tipos, migrations.RunPython.noop),
    ]
