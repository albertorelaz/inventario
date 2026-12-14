"""
La exportación a Nagios sin nada quitado en «Elegir qué va a Nagios» sale igual que antes de que hubiera ventana: los
.cfg y el LEEME.txt, letra a letra. La salida de referencia (tests_nagios_referencia.json) la escribió la exportación
de antes de la ventana con estas mismas redes, con los ids de las filas fijados (fija_ids) y la fecha de caducidad de
los certificados (cambia cada día: crea_red_de_ejemplo los hace caducar dentro de 200 días) sustituida. De los datos
de ejemplo (datos_de_ejemplo) solo se guarda la huella (sha256) de cada fichero: sus IPs no son de los rangos de
ejemplo y no van al repositorio.

Para volver a escribirla (solo si cambia a propósito lo que sale): INVENTARIO_NAGIOS_REFERENCIA=escribe y estas pruebas.
"""
import hashlib
import io
import json
import os
import re
from pathlib import Path

from django.apps import apps
from django.core.management import call_command
from django.db import connection, models
from django.test import TestCase

from .nagios import escribe, inventario
from .tests_nagios import CUANDO, crea_red_de_ejemplo

REFERENCIA = Path(__file__).with_name('tests_nagios_referencia.json')
DESDE = 500_000


def fija_ids(desde=DESDE):
    """Los ids de las filas que se creen a partir de ahora empiezan en `desde` en todas las tablas: los nombres con
    «-id» y los enlaces a las fichas salen igual en cada pasada."""
    with connection.cursor() as cursor:
        for m in apps.get_models(include_auto_created=True):
            if m._meta.managed and not m._meta.proxy and isinstance(m._meta.pk, models.AutoField):
                cursor.execute('SELECT setval(pg_get_serial_sequence(%s, %s), %s, false)',
                               [m._meta.db_table, m._meta.pk.column, desde])


def textos(exportacion):
    """Los ficheros que van en el .zip, con la fecha de caducidad de los certificados sustituida."""
    salida = {**escribe.ficheros(exportacion), escribe.LEEME: escribe.leeme(exportacion, CUANDO)}
    return {n: re.sub(r'caduca el \d\d/\d\d/\d{4}', 'caduca el dd/mm/aaaa', t) for n, t in salida.items()}


def huellas(ficheros):
    """Solo la huella de cada fichero («sha256:…»), para lo que no puede ir entero al repositorio."""
    return {n: f'sha256:{hashlib.sha256(t.encode()).hexdigest()}' for n, t in ficheros.items()}


def apunta(casos):
    """Con INVENTARIO_NAGIOS_REFERENCIA=escribe, guarda esos casos en la salida de referencia (con los que ya tiene)."""
    if os.environ.get('INVENTARIO_NAGIOS_REFERENCIA') != 'escribe':
        return
    guardados = json.loads(REFERENCIA.read_text(encoding='utf-8')) if REFERENCIA.exists() else {}
    guardados.update(casos)
    REFERENCIA.write_text(json.dumps(guardados, ensure_ascii=False, indent=1, sort_keys=True) + '\n', encoding='utf-8')


class ComoAntes:
    casos = {}

    def test_sale_igual_que_antes(self):
        referencia = json.loads(REFERENCIA.read_text(encoding='utf-8'))
        for caso, ficheros in self.casos.items():
            self.assertEqual(sorted(ficheros), sorted(referencia[caso]))
            for nombre, texto in ficheros.items():
                with self.subTest(caso=caso, fichero=nombre):
                    self.assertEqual(texto, referencia[caso][nombre])


class ComoAntesConLaRedDeEjemplo(ComoAntes, TestCase):
    @classmethod
    def setUpTestData(cls):
        fija_ids()
        d = crea_red_de_ejemplo()
        cls.casos = {'red': textos(inventario.lee(servidor=d['srv-nagios'], raiz='http://testserver')),
                     'red-sin-servidor': textos(inventario.lee())}
        apunta(cls.casos)


class ComoAntesConLosDatosDeEjemplo(ComoAntes, TestCase):
    @classmethod
    def setUpTestData(cls):
        from maquinas.models import Maquina
        fija_ids()
        call_command('datos_de_ejemplo', stdout=io.StringIO())
        servidor = Maquina.objects.filter(categoria__tipo='servidor').order_by('pk').first()
        # (solo la huella: llevan IPs 10.x)
        cls.casos = {'datos-de-ejemplo': huellas(textos(inventario.lee(servidor=servidor,
                                                                        raiz='https://inventario.example.org')))}
        apunta(cls.casos)
