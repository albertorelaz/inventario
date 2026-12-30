"""
La categoría «Servicio de Windows» de las apps encontradas (escaner/huellas_web.py): lo que Windows sirve con HTTP.sys
sin ser una página (WSD, WinRM, HTTP.sys sin ninguna web). Esos puertos ya no se leen como web (escaner/webs.py:
NO_SON_WEB), así que las que ya estaban apuntadas no se vuelven a leer: las de HTTP.sys (su servidor,
Microsoft-HTTPAPI) quedan por clasificar otra vez, y el siguiente escaneo de puertos las clasifica con lo guardado
(o manage.py clasifica_webs, en el momento). Su estado y su revisión no se tocan: se descartan de una vez con
«Descartar las de este filtro». Cuándo se clasificó no se sigue en el historial: esto no apunta nada en él.
"""
from django.db import migrations, models

CATEGORIAS = [
    ('gestion_remota', 'Gestión remota de servidor'), ('hipervisor', 'Hipervisor'), ('red', 'Equipo de red'),
    ('cortafuegos', 'Cortafuegos'), ('impresora', 'Impresora'), ('energia', 'SAI y energía'),
    ('almacenamiento', 'Almacenamiento'), ('camara', 'Cámara y vídeo'), ('telefonia', 'Telefonía'),
    ('industrial', 'Climatización e industrial'), ('panel', 'Panel de administración'),
    ('monitorizacion', 'Monitorización'), ('aplicaciones', 'Servidor de aplicaciones'),
    ('windows', 'Servicio de Windows'), ('por_defecto', 'Página por defecto'), ('sin_clasificar', 'Sin clasificar'),
]

OTRA_VEZ = """
UPDATE descubrimiento_webencontrada SET clasificada = NULL
 WHERE esquema <> '' AND clasificada IS NOT NULL AND servidor ILIKE 'microsoft-httpapi%'
"""


def categoria():
    return models.CharField(blank=True, choices=CATEGORIAS, db_default='', default='',
                            help_text='Lo que es, por lo que enseña. Vacía: aún sin clasificar.', max_length=20,
                            verbose_name='categoría')


class Migration(migrations.Migration):

    dependencies = [
        ('descubrimiento', '0010_clasificacion_y_gestion_remota'),
    ]

    operations = [
        migrations.AlterField(model_name='webencontrada', name='categoria', field=categoria()),
        migrations.AlterField(model_name='webencontradaevent', name='categoria', field=categoria()),
        migrations.RunSQL(OTRA_VEZ, migrations.RunSQL.noop),
    ]
