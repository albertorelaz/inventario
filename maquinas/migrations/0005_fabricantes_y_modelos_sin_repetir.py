"""
Fabricante y Modelo: el nombre pasa a ser único sin mirar las mayúsculas (el del modelo, dentro de su fabricante; las
restricciones, en 0006). Antes, el que repite el nombre de otro con otras mayúsculas o con espacios a los lados lleva
« (2)», « (3)»... detrás; se queda con el suyo el más antiguo. Nada se pierde: el nombre de antes queda en sus
comentarios (y la comprobación de datos lo lista por esa nota) y el cambio, en su historial, con el autor «Migración».

Va sola (con los triggers del historial ya puestos, 0006) para que sus cambios no compartan transacción con el ALTER
TABLE de las restricciones. Hacia atrás no deshace nada: los nombres nuevos también valen con la regla de antes.
"""
import pghistory
from django.db import migrations

MAXIMO = 100            # max_length del nombre del fabricante y del modelo
NOTAS = {
    'Fabricante': 'Se llamaba «{}»: otro fabricante tenía el mismo nombre con otras mayúsculas o espacios '
                  '(migración).',
    'Modelo': 'Se llamaba «{}»: otro modelo del mismo fabricante tenía el mismo nombre con otras mayúsculas o espacios '
              '(migración).',
}


def clave(nombre):
    return (nombre or '').strip().lower()


def nombre_libre(antes, usados, por_defecto):
    """El nombre de antes (sin los espacios de los lados) con « (2)», « (3)»... detrás: el primero que no está en
    usados (sin mayúsculas) y cabe."""
    base, n = (antes or '').strip() or por_defecto, 2
    nombre = base[:MAXIMO]
    while nombre.lower() in usados:
        sufijo = f' ({n})'
        nombre, n = base[:MAXIMO - len(sufijo)] + sufijo, n + 1
    return nombre


def renombra(objetos, ambito, que):
    """Renombra los que repiten el nombre de uno más antiguo de su ámbito (el fabricante, para los modelos), con la
    nota. Devuelve los cambios, «antes» → «después»."""
    vistos, cambian = {}, []
    for o in objetos:                   # por pk: se queda el suyo el más antiguo
        usados = vistos.setdefault(ambito(o), set())
        if clave(o.nombre) in usados:
            cambian.append(o)
        else:
            usados.add(clave(o.nombre))
    salida = []
    for o in cambian:
        usados, antes = vistos[ambito(o)], o.nombre
        o.nombre = nombre_libre(antes, usados, que)
        usados.add(o.nombre.lower())
        nota = NOTAS[que].format(antes)
        o.comentarios = f'{o.comentarios.rstrip()}\n\n{nota}' if o.comentarios.strip() else nota
        o.save(update_fields=['nombre', 'comentarios'])
        salida.append(f'«{antes}» → «{o.nombre}»')
    return salida


def sin_repetir(apps, schema_editor):
    Fabricante, Modelo = apps.get_model('maquinas', 'Fabricante'), apps.get_model('maquinas', 'Modelo')
    with pghistory.context(usuario='Migración', motivo='Nombres de fabricantes y modelos únicos sin mayúsculas'):
        fabricantes = renombra(Fabricante.objects.order_by('pk'), lambda f: None, 'Fabricante')
        modelos = renombra(Modelo.objects.order_by('pk'), lambda m: m.fabricante_id, 'Modelo')
    if fabricantes:
        print(f'\n    Fabricantes renombrados ({len(fabricantes)}): {", ".join(fabricantes)}')
    if modelos:
        print(f'\n    Modelos de equipo renombrados ({len(modelos)}): {", ".join(modelos)}')


class Migration(migrations.Migration):

    dependencies = [
        ('maquinas', '0004_datos_iniciales'),
    ]

    operations = [
        migrations.RunPython(sin_repetir, migrations.RunPython.noop),
    ]
