"""
Pruebas del software que da de alta en el catálogo la lectura SNMP (Software.automatico, escaner/snmp/software.py):
que el código de antes, que no conoce la columna, sigue creando software con la base ya migrada. El software y las
máquinas son inventados.
"""
from django.test import TestCase

from .models import Software


class ConElCodigoDeAntes(TestCase):
    """actualizar.sh pasa las migraciones con los contenedores de antes en marcha: su código crea software sin la
    columna automatico (migración 0004), y la base le pone No (db_default). Sin él, no lo dejaría guardar."""

    def test_crea_software_sin_la_columna_que_no_conoce(self):
        campos = [f for f in Software._meta.concrete_fields if not f.primary_key and f.name != 'automatico']
        # como lo guarda Model.save() del código de antes: un INSERT con sus campos, sin el nuevo
        Software.objects._insert([Software(nombre='Programa de ejemplo', version='1.0')], fields=campos)
        self.assertIs(Software.objects.get(nombre='Programa de ejemplo').automatico, False)
