"""
Lo elegido en «Columnas» de los periféricos, en cada tipo. Hasta esta, todas sus listas (la de todos los periféricos
y la de cada tipo, ?tipo=N) guardaban lo elegido juntas, en «perifericos.periferico»; desde esta, cada tipo tiene lo
suyo, «perifericos.periferico:tipo:<pk>» (PerifericoTabla.lista), como cada categoría de máquina. Para que nadie vea
cambiar sus listas al actualizar, lo que cada cuenta tenía elegido se copia a cada tipo del catálogo en el que no
tiene nada elegido; la lista de todos se queda con lo suyo. Solo copia filas de PreferenciaLista (no es del
inventario: no tiene historial). Hacia atrás no se quita nada: sin esta, la aplicación no lee las de cada tipo.
"""
from django.db import migrations

TODOS = 'perifericos.periferico'


def a_cada_tipo(apps, schema_editor):
    PreferenciaLista = apps.get_model('nucleo', 'PreferenciaLista')
    TipoPeriferico = apps.get_model('perifericos', 'TipoPeriferico')
    tipos = [f'{TODOS}:tipo:{pk}' for pk in TipoPeriferico.objects.order_by('pk').values_list('pk', flat=True)]
    elegidas = list(PreferenciaLista.objects.filter(lista=TODOS).order_by('pk'))
    if not tipos or not elegidas:
        return
    ya = set(PreferenciaLista.objects.filter(lista__in=tipos).values_list('usuario_id', 'lista'))
    PreferenciaLista.objects.bulk_create([
        PreferenciaLista(usuario_id=p.usuario_id, lista=lista, columnas=p.columnas)
        for p in elegidas for lista in tipos if (p.usuario_id, lista) not in ya])


class Migration(migrations.Migration):

    dependencies = [
        ('nucleo', '0004_preferencia_lista'),
        ('perifericos', '0007_inventario_unico_y_pantalla_en_campos'),
    ]

    operations = [
        migrations.RunPython(a_cada_tipo, migrations.RunPython.noop),
    ]
