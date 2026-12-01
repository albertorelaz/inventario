"""
Las pulgadas, la resolución y las conexiones de los periféricos son campos personalizados de Periféricos:
Pulgadas (número) y Resolución (texto), solo de los monitores y con «Columna en
la lista», y Conexiones (texto), de todos. La migración perifericos 0007 los crea así, con lo que tenían los
periféricos, y los datos de ejemplo y de prueba los crean igual (campos()).
"""

TABLA = 'perifericos.Periferico'


def campos(monitor=None):
    """{'pulgadas': campo, 'resolucion': campo, 'conexiones': campo}: los campos personalizados de Periféricos con esos
    nombres (sin mayúsculas) o, si faltan, nuevos como los de la migración (Pulgadas y Resolución, del tipo
    `monitor`)."""
    from nucleo.models import CampoPersonalizado, TipoDato
    hay = {c.nombre.lower(): c for c in CampoPersonalizado.objects.filter(tabla=TABLA)}
    suyos = {}
    for campo, nombre, tipo, de_monitor, en_lista in (
            ('pulgadas', 'Pulgadas', TipoDato.NUMERO, True, True),
            ('resolucion', 'Resolución', TipoDato.TEXTO, True, True),
            ('conexiones', 'Conexiones', TipoDato.TEXTO, False, False)):
        suyos[campo] = hay.get(nombre.lower()) or CampoPersonalizado.objects.create(
            tabla=TABLA, nombre=nombre, tipo=tipo, tipo_periferico=monitor if de_monitor else None, en_lista=en_lista)
    return suyos


def valores(suyos, **datos):
    """Los campos_extra con esos valores (pulgadas='24', conexiones='HDMI, DisplayPort'...)."""
    return {suyos[campo].clave: valor for campo, valor in datos.items()}
