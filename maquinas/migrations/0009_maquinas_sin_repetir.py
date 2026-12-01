"""
Las claves de una máquina (las restricciones, en 0010): el nombre no se repite entre las que no están
retiradas, y el nº de inventario no se repite ni en otra máquina ni en un periférico, sin mirar mayúsculas ni espacios a
los lados. Antes, en cuatro pasos, sin perder nada (lo de antes queda en sus comentarios, que lista la comprobación de
datos, y el cambio en su historial, con el autor «Migración»):
(a) el nombre y el nº de inventario, sin espacios a los lados;
(b) entre las que no están retiradas, la que repite el nombre de otra más antigua lleva « (2)», « (3)»... detrás (uno
    que no tenga ninguna otra máquina); las retiradas, como estaban: su nombre se puede volver a usar;
(c) un nº de inventario repetido entre máquinas se lo queda la más antigua; a las demás se les quita;
(d) uno que tiene también un periférico (la misma regla que la migración de los periféricos): se lo
    queda el más antiguo de los dos (por cuándo se dio de alta; si empatan, la máquina). Si es el periférico, se le
    quita a la máquina; si es la máquina, aquí no se toca nada: se lo quita al periférico la suya. Cada una cambia solo
    su tabla, así que da igual cuál vaya antes.
La más antigua es la dada de alta antes (y, si empatan, la de menor número). Va sola, con los triggers del historial
ya puestos, para que sus cambios no compartan transacción con las restricciones. Hacia atrás no deshace nada: los
nombres y los números de ahora también valen con la regla de antes.
"""
import pghistory
from django.db import migrations

MAXIMO = 150            # max_length del nombre de la máquina
RETIRADA = 'retirada'
NOTA_NOMBRE = ('Se llamaba «{}»: otra máquina sin retirar tenía el mismo nombre, aunque fuera con otras mayúsculas '
               '(migración).')
NOTA_INVENTARIO = 'Nº de inventario «{}» quitado: lo tiene también «{}» (migración).'


def clave(texto):
    return (texto or '').strip().lower()


def nombre_libre(antes, usados):
    """El nombre de antes con « (2)», « (3)»... detrás: el primero que no tiene ninguna máquina (sin mayúsculas) y
    cabe."""
    base, n = antes.strip() or 'Máquina', 2
    nombre = base[:MAXIMO]
    while nombre.lower() in usados:
        sufijo = f' ({n})'
        nombre, n = base[:MAXIMO - len(sufijo)] + sufijo, n + 1
    return nombre


def con_nota(objeto, nota):
    return f'{objeto.comentarios.rstrip()}\n\n{nota}' if objeto.comentarios.strip() else nota


def texto_periferico(p):
    """Cómo se ve el periférico (su tipo, su modelo y su nº de inventario), con los modelos de entonces: su tipo puede
    ser un texto de una lista o una tabla (la de los periféricos puede ir antes o después que esta)."""
    if p._meta.get_field('tipo').is_relation:
        tipo = getattr(p.tipo, 'nombre', '') if p.tipo_id else ''
    else:
        tipo = p.get_tipo_display()
    modelo = f' {p.modelo.fabricante.nombre} {p.modelo.nombre}' if p.modelo_id else ''
    return f'{tipo or "Periférico"}{modelo} · {p.num_inventario.strip()}'


def sin_repetir(apps, schema_editor):
    Maquina, Periferico = apps.get_model('maquinas', 'Maquina'), apps.get_model('perifericos', 'Periferico')
    sin_espacios, renombradas, quitados = [], [], []
    with pghistory.context(usuario='Migración', motivo='Claves de máquina: nombre e inventario sin repetir'):
        # (a) sin espacios a los lados
        for m in Maquina.objects.order_by('pk'):
            nombre, inventario = m.nombre.strip(), m.num_inventario.strip()
            if (nombre, inventario) != (m.nombre, m.num_inventario):
                m.nombre, m.num_inventario = nombre, inventario
                m.save(update_fields=['nombre', 'num_inventario'])
                sin_espacios.append(nombre)
        maquinas = list(Maquina.objects.order_by('creado', 'pk'))       # de la más antigua a la más nueva
        # (b) el nombre, entre las que no están retiradas
        usados, vistos = {m.nombre.lower() for m in maquinas}, set()
        for m in maquinas:
            if m.estado == RETIRADA:
                continue
            if m.nombre.lower() not in vistos:
                vistos.add(m.nombre.lower())
                continue
            antes = m.nombre
            m.nombre = nombre_libre(antes, usados)
            usados.add(m.nombre.lower())
            m.comentarios = con_nota(m, NOTA_NOMBRE.format(antes))
            m.save(update_fields=['nombre', 'comentarios'])
            renombradas.append(f'«{antes}» → «{m.nombre}»')
        # (c) el nº de inventario, entre las máquinas, y (d) frente a los periféricos
        de_maquina = {}
        perifericos = {}
        for p in Periferico.objects.exclude(num_inventario='').select_related('modelo__fabricante').order_by('creado',
                                                                                                             'pk'):
            if clave(p.num_inventario):
                perifericos.setdefault(clave(p.num_inventario), p)        # el más antiguo con cada número
        for m in maquinas:
            numero = clave(m.num_inventario)
            if not numero:
                continue
            otra, periferico = de_maquina.get(numero), perifericos.get(numero)
            if otra is None and (periferico is None or periferico.creado >= m.creado):
                de_maquina[numero] = m
                continue
            gana = otra.nombre if otra is not None else texto_periferico(periferico)
            antes, m.num_inventario = m.num_inventario, ''
            m.comentarios = con_nota(m, NOTA_INVENTARIO.format(antes, gana))
            m.save(update_fields=['num_inventario', 'comentarios'])
            quitados.append(f'«{m.nombre}» ({antes})')
    if sin_espacios:
        print(f'\n    Máquinas sin espacios a los lados del nombre o del nº de inventario ({len(sin_espacios)}): '
              f'{", ".join(sin_espacios)}')
    if renombradas:
        print(f'\n    Máquinas renombradas ({len(renombradas)}): {", ".join(renombradas)}')
    if quitados:
        print(f'\n    Máquinas sin su nº de inventario, que tiene otra más antigua o un periférico ({len(quitados)}): '
              f'{", ".join(quitados)}')


class Migration(migrations.Migration):

    dependencies = [
        ('maquinas', '0008_estados_fecha_de_baja_y_visto'),
        ('perifericos', '0002_initial'),
    ]

    operations = [
        migrations.RunPython(sin_repetir, migrations.RunPython.noop),
    ]
