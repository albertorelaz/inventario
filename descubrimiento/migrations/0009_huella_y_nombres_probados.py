"""
Las apps encontradas guardan la huella del certificado que enseñan (para comparar con ella la misma web leída por un
nombre, también en otra pasada: escaner/webs.py), y los nombres nuevos de cada puerto se turnan (NombresProbados:
cuándo se pidió cada uno, escaner/nombres.py). La huella de las que ya están sale de su certificado, si está en
Certificados; las demás la reciben en su siguiente lectura. La huella no se sigue en el historial: rellenarla no
apunta nada en él.
"""
import django.db.models.deletion
from django.db import migrations, models

RELLENA = """
UPDATE descubrimiento_webencontrada AS w SET huella = c.huella
  FROM certificados_certificado AS c
 WHERE w.certificado_id = c.id AND w.huella = '' AND c.huella <> ''
"""


class Migration(migrations.Migration):

    dependencies = [
        ('certificados', '0003_initial'),
        ('descubrimiento', '0008_perfiles_de_hipervisor'),
        ('red', '0003_initial'),
    ]

    operations = [
        migrations.AddField(
            model_name='webencontrada',
            name='huella',
            field=models.CharField(blank=True, max_length=64, verbose_name='huella SHA-256 de su certificado'),
        ),
        migrations.RunSQL(RELLENA, migrations.RunSQL.noop),
        migrations.CreateModel(
            name='NombresProbados',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('paso', models.CharField(choices=[('webs', 'Webs'), ('certificados', 'Certificados')], max_length=12,
                                          verbose_name='paso')),
                ('probados', models.JSONField(blank=True, default=dict,
                                              help_text='Cada nombre y cuándo se pidió (milisegundos desde 1970, en '
                                                        'UTC).',
                                              verbose_name='probados')),
                ('puerto', models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name='+',
                                             to='red.puertoabierto', verbose_name='puerto')),
            ],
            options={
                'verbose_name': 'nombres probados',
                'verbose_name_plural': 'nombres probados',
                'constraints': [models.UniqueConstraint(fields=('puerto', 'paso'),
                                                        name='nombresprobados_puerto_paso_unico')],
            },
        ),
    ]
