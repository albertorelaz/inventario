"""
El tipo de categoría «Comunicaciones y seguridad» (red), con su sección del menú, para los equipos de red y de
seguridad: switches, routers, firewalls, puntos de acceso wifi, WAF... Los demás dispositivos (impresoras, NAS, SAI,
cámaras y teléfonos IP...) se quedan en Dispositivos.

- Las categorías que se llaman Switch, Router, Firewall, Punto de acceso wifi o WAF (sin mirar mayúsculas, tildes ni
  espacios a los lados) y siguen siendo de tipo Dispositivo pasan al tipo nuevo. Las que alguien ya puso en otro tipo
  (un «Router» de usuario) y las demás se quedan como están: su icono no cambia, y la que es de red por su icono lo
  sigue siendo (conexiones/equipos.py). «Se presta» no cambia (No, si no se cambió: el del tipo nuevo también es No).
- La categoría WAF (cortafuegos de aplicaciones web), en el tipo nuevo y con su icono, si no hay ninguna que se llame
  así. Con esto, una instalación nueva empieza con las de 0004 en su sitio: la lista de 0004 no cambia.

Los cambios quedan en el historial de cada categoría, de la mano de «Migración». Hacia atrás, todas las de tipo
Comunicaciones y seguridad (también las que se hayan creado después) vuelven a Dispositivo, que es lo que eran: nada
se pierde. La WAF no se borra (puede tener máquinas): se queda en Dispositivo, y al volver a migrar pasa otra vez al
tipo nuevo, como las otras cuatro.
"""
import unicodedata

import pghistory
from django.db import migrations, models

RED, DISPOSITIVO = 'red', 'dispositivo'
# las que pasan al tipo nuevo, por su nombre (sin mayúsculas, tildes ni espacios a los lados)
DE_RED = ('Switch', 'Router', 'Firewall', 'Punto de acceso wifi', 'WAF')
# la que se crea si no hay ninguna que se llame así (el icono, el de nucleo.iconos.POR_CATEGORIA['waf'])
WAF = {'nombre': 'WAF', 'tipo': RED, 'icono_propio': 'ti-shield-check', 'se_presta': False,
       'descripcion': 'Cortafuegos de aplicaciones web.'}


def clave(nombre):
    """Sin mayúsculas, tildes ni espacios a los lados."""
    texto = unicodedata.normalize('NFKD', (nombre or '').strip().lower())
    return ''.join(c for c in texto if not unicodedata.combining(c))


def a_comunicaciones(apps, schema_editor):
    Categoria = apps.get_model('maquinas', 'CategoriaMaquina')
    de_red = {clave(n) for n in DE_RED}
    with pghistory.context(usuario='Migración', motivo='Las categorías de red, a «Comunicaciones y seguridad»'):
        movidas = []
        for c in Categoria.objects.filter(tipo=DISPOSITIVO).order_by('nombre', 'pk'):
            if clave(c.nombre) in de_red:
                c.tipo = RED
                c.save(update_fields=['tipo'])
                movidas.append(c.nombre)
        waf = not any(clave(n) == clave(WAF['nombre']) for n in Categoria.objects.values_list('nombre', flat=True))
        if waf:
            Categoria.objects.create(**WAF)
    if movidas:
        print(f'\n    Categorías que pasan a «Comunicaciones y seguridad» ({len(movidas)}): {", ".join(movidas)}')
    if waf:
        print('\n    Categoría creada: WAF (Comunicaciones y seguridad)')


def a_dispositivos(apps, schema_editor):
    """Hacia atrás: las de tipo Comunicaciones y seguridad, otra vez Dispositivo (el tipo de antes no existe)."""
    Categoria = apps.get_model('maquinas', 'CategoriaMaquina')
    with pghistory.context(usuario='Migración', motivo='Las categorías de red, otra vez a «Dispositivos»'):
        vuelven = []
        for c in Categoria.objects.filter(tipo=RED).order_by('nombre', 'pk'):
            c.tipo = DISPOSITIVO
            c.save(update_fields=['tipo'])
            vuelven.append(c.nombre)
    if vuelven:
        print(f'\n    Categorías que vuelven a «Dispositivos» ({len(vuelven)}): {", ".join(vuelven)}')


def tipo():
    return models.CharField(
        choices=[('usuario', 'De usuario'), ('servidor', 'Servidor'), ('red', 'Comunicaciones y seguridad'),
                 ('dispositivo', 'Dispositivo')],
        help_text='La sección del menú: de usuario, servidores, comunicaciones y seguridad o dispositivos.',
        max_length=12, verbose_name='tipo')


def se_presta():
    return models.BooleanField(
        blank=True, null=True, verbose_name='se presta',
        help_text='Sus máquinas se pueden prestar. Si no se dice, el de su tipo: Sí en las de usuario; No en las '
                  'demás (servidores, comunicaciones y seguridad y dispositivos).')


class Migration(migrations.Migration):

    dependencies = [
        ('maquinas', '0016_virtuales_perfiles_y_etiquetas'),
    ]

    operations = [
        # solo las opciones y los textos de ayuda: no cambia nada en la base (ni los triggers del historial)
        migrations.AlterField(model_name='categoriamaquina', name='se_presta', field=se_presta()),
        migrations.AlterField(model_name='categoriamaquina', name='tipo', field=tipo()),
        migrations.AlterField(model_name='categoriamaquinaevent', name='se_presta', field=se_presta()),
        migrations.AlterField(model_name='categoriamaquinaevent', name='tipo', field=tipo()),
        migrations.RunPython(a_comunicaciones, a_dispositivos),
    ]
