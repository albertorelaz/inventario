"""
Las categorías de máquina con las que empieza toda instalación (el administrador añade, cambia o borra las suyas),
con su tipo (la sección del menú), por su nombre.

Se crean sin alta en el historial (sin las filas de maquinas_categoriamaquinaevent): los triggers del historial de la
tabla se apagan mientras se crean y se vuelven a encender después, en la misma transacción. Lo que se cambie después
sí queda en el historial.

Va sola, en su propia transacción (sin los CREATE y ALTER TABLE de 0001-0003): solo apaga y enciende los triggers
alrededor de las altas. Hacia atrás no hace nada: la tabla desaparece al deshacer 0001.
"""
from django.db import migrations


POR_DEFECTO = {
    'usuario': ('Sobremesa', 'Portátil', 'Tablet', 'VDI', 'SharedPC', 'Surface'),
    'servidor': ('Servidor', 'Hipervisor'),
    'dispositivo': ('Switch', 'Router', 'Firewall', 'Punto de acceso wifi', 'Impresora', 'NAS', 'SAI', 'Cámara IP',
                    'Teléfono IP'),
}


def crea_categorias(apps, schema_editor):
    Categoria = apps.get_model('maquinas', 'CategoriaMaquina')
    tabla = schema_editor.quote_name(Categoria._meta.db_table)
    # USER: los triggers del historial (los de las claves ajenas, que son del sistema, siguen encendidos)
    schema_editor.execute(f'ALTER TABLE {tabla} DISABLE TRIGGER USER')
    for tipo, nombres in POR_DEFECTO.items():
        for nombre in nombres:
            Categoria.objects.get_or_create(nombre=nombre, defaults={'tipo': tipo})
    schema_editor.execute(f'ALTER TABLE {tabla} ENABLE TRIGGER USER')


class Migration(migrations.Migration):

    dependencies = [
        ('maquinas', '0003_initial'),
    ]

    operations = [
        migrations.RunPython(crea_categorias, migrations.RunPython.noop),
    ]
