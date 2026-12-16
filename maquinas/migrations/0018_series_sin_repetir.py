"""
Máquinas: el nº de serie pasa a ser único entre los equipos físicos, sin mirar las mayúsculas (la restricción, en
0019; en las virtuales se puede repetir). Antes, en todas: sin espacios a los lados, y vacío el de relleno («N/A», «-»,
«To be filled by O.E.M.»...: maquinas.catalogo.serie_util, copiado aquí como estaba), como los deja ya
Maquina.clean(). Y si dos equipos físicos tienen el mismo, se lo queda el que no está retirado y, entre ellos, el más
antiguo; a los demás se les quita, con una nota en sus comentarios («Tenía nº de serie «X», el de «Y» (migración).»)
que la comprobación de datos lista. Nada se pierde: el cambio queda en su historial, con el autor «Migración».

Va sola para que sus cambios no compartan transacción con la restricción. Hacia atrás no deshace nada: los números de
serie de después también valen con la regla de antes.
"""
import re
import unicodedata

import pghistory
from django.db import migrations
from django.db.models import Case, When
from django.db.models.functions import Lower

RELLENO = {
    'tobefilledbyoem', 'defaultstring', 'systemserialnumber', 'chassisserialnumber', 'baseboardserialnumber',
    'serialnumber', 'notspecified', 'notapplicable', 'notavailable', 'none', 'null', 'unknown', 'invalid', 'empty',
    'oem', 'default', '0123456789', '123456789', '1234567890', 'xxxxxxxxxx', 'nodata',
    'sinserie', 'sinnumero', 'sinnumerodeserie', 'sinns', 'notiene', 'nodisponible', 'desconocido', 'pendiente',
    'ninguno', 'nose',
}
MINIMO_SERIE = 4


def serie_util(texto):
    texto = (texto or '').strip()
    sin_tildes = unicodedata.normalize('NFKD', texto).encode('ascii', 'ignore').decode().lower()
    clave = re.sub(r'[^a-z0-9]', '', sin_tildes)
    if len(clave) < MINIMO_SERIE or clave in RELLENO or len(set(clave)) == 1:
        return ''
    return texto


def sin_repetir(apps, schema_editor):
    Maquina = apps.get_model('maquinas', 'Maquina')
    limpias, quitadas = 0, []
    with pghistory.context(usuario='Migración', motivo='Nº de serie de las máquinas único entre los equipos físicos'):
        for pk, serie in Maquina.objects.exclude(num_serie='').order_by('pk').values_list('pk', 'num_serie'):
            nueva = serie_util(serie)
            if nueva != serie:
                Maquina.objects.filter(pk=pk).update(num_serie=nueva)
                limpias += 1
        # la clave, con el lower() de la base: la misma que la del índice único de 0019
        fisicas = (Maquina.objects.exclude(num_serie='').exclude(tipo='virtual').annotate(_clave=Lower('num_serie'))
                   .order_by(Case(When(estado='retirada', then=1), default=0), 'creado', 'pk'))
        usados = {}
        for m in fisicas:
            otra = usados.setdefault(m._clave, m)
            if otra is m:
                continue
            nota = f'Tenía nº de serie «{m.num_serie}», el de «{otra.nombre}» (migración).'
            comentarios = f'{m.comentarios.rstrip()}\n\n{nota}' if m.comentarios.strip() else nota
            Maquina.objects.filter(pk=m.pk).update(num_serie='', comentarios=comentarios)
            quitadas.append(f'«{m.nombre}» («{m.num_serie}», el de «{otra.nombre}»)')
    if limpias:
        print(f'\n    Números de serie de máquinas sin espacios a los lados o vaciados por ser de relleno: {limpias}')
    if quitadas:
        print(f'\n    Equipos físicos sin su nº de serie, que era el de otro ({len(quitadas)}): {", ".join(quitadas)}')


class Migration(migrations.Migration):

    dependencies = [
        ('maquinas', '0017_comunicaciones_y_seguridad'),
    ]

    operations = [
        migrations.RunPython(sin_repetir, migrations.RunPython.noop),
    ]
