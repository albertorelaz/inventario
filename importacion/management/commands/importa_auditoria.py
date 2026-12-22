"""
Importa en el servidor el software instalado de las máquinas desde el fichero de una auditoría (importacion/auditoria.py
dice el formato y qué hace): lo mismo que la página Software de la auditoría, pero sin su máximo de filas y hasta
lectura.MAX_BYTES_GRANDE (un CSV se lee poco a poco, sin cargarlo entero). Con --simular dice lo que haría en cada
máquina y no guarda nada; sin él, lo hace todo en una transacción (si algo falla, no se guarda nada), esperando a que
acabe otra importación en marcha, firmado en el historial por «Sistema» con el motivo «Auditoría del dd/mm/aaaa».
--fecha: el día de la auditoría (por defecto, hoy).
"""
import os
from datetime import datetime

import pghistory
from django.core.management.base import BaseCommand, CommandError
from django.db import IntegrityError, OperationalError, transaction
from django.utils import timezone

from importacion import auditoria, lectura, proceso


def fecha(texto):
    """El día de --fecha: dd/mm/aaaa o aaaa-mm-dd, y no uno que aún no ha llegado."""
    for formato in ('%d/%m/%Y', '%Y-%m-%d'):
        try:
            dia = datetime.strptime(texto.strip(), formato).date()
            break
        except ValueError:
            continue
    else:
        raise CommandError(f'--fecha: «{texto}» no es un día (dd/mm/aaaa o aaaa-mm-dd).')
    if dia > timezone.localdate():
        raise CommandError(f'--fecha: el {dia:%d/%m/%Y} aún no ha llegado.')
    return dia


class Command(BaseCommand):
    help = ('Importa el software instalado de las máquinas desde el fichero de una auditoría (CSV «Máquina;Software;'
            'Versión» o Excel de una hoja), sin el máximo de filas de la página.')

    def add_arguments(self, parser):
        parser.add_argument('fichero', help='El CSV (UTF-8, separado por «;») o el Excel .xlsx de la auditoría '
                                             '(/dev/stdin: el que llega por la entrada).')
        parser.add_argument('--fecha', default='', help='El día de la auditoría, dd/mm/aaaa o aaaa-mm-dd (por '
                                                         'defecto, hoy).')
        parser.add_argument('--simular', action='store_true', help='Dice lo que haría y no guarda nada.')

    def handle(self, *args, **opciones):
        ruta = opciones['fichero']
        dia = fecha(opciones['fecha']) if opciones['fecha'] else timezone.localdate()
        if not os.path.exists(ruta):
            raise CommandError(f'No existe el fichero «{ruta}».')
        # /dev/stdin (el fichero que se pasa por la entrada al contenedor) no dice lo que ocupa: lo corta la lectura
        if os.path.isfile(ruta) and os.path.getsize(ruta) > lectura.MAX_BYTES_GRANDE:
            raise CommandError(f'El fichero ocupa más de {lectura.en_mb(lectura.MAX_BYTES_GRANDE)} MB.')
        try:
            if opciones['simular']:
                with open(ruta, 'rb') as binario:
                    revision = auditoria.revisa_fichero(binario, os.path.basename(ruta), dia, grande=True)
                self.cuenta(revision)
                self.stdout.write('Simulado: no se ha guardado nada.')
                return
            with transaction.atomic(), pghistory.context(motivo=auditoria.motivo(dia)):
                proceso.bloquea(espera=True)
                with open(ruta, 'rb') as binario:
                    revision = auditoria.revisa_fichero(binario, os.path.basename(ruta), dia, grande=True)
                hecho = auditoria.aplica(revision)
            with pghistory.context(motivo=auditoria.motivo(dia)):
                catalogo = auditoria.quita_del_catalogo(hecho)
        except lectura.FicheroInvalido as e:
            raise CommandError(f'{e} No se ha guardado nada.') from None
        except (IntegrityError, OperationalError) as e:
            raise CommandError(f'No se ha podido guardar ({e.__class__.__name__}: chocaba con otro cambio que se '
                               'guardaba a la vez): no se ha guardado nada. Vuelve a lanzarlo.') from None
        self.cuenta(revision, hecho)
        resultado = auditoria.resultado(hecho)
        resultado['auditoria']['catalogo'] = {'altas': catalogo.altas, 'quitados': catalogo.quitados,
                                              'error': catalogo.error}
        self.stdout.write(self.style.SUCCESS(auditoria.lo_hecho(resultado)))

    def cuenta(self, revision, hecho=None):
        """Lo de cada máquina y lo que no se importa (o no se ha importado)."""
        escribe = self.stdout.write
        if hecho is None:
            escribe(auditoria.resumen(revision))
        apuntados = dict((id(d), a) for d, a in hecho.apuntados) if hecho is not None else {}
        for d in revision.maquinas:
            escribe('')
            escribe(self.style.MIGRATE_HEADING(f'«{d.maquina.nombre}»'))
            for linea in auditoria.lineas_de(d, apuntados.get(id(d))):
                escribe(f'  {linea}')
        if revision.no_estan:
            escribe('')
            escribe(self.style.WARNING(f'No están en el inventario ({len(revision.no_estan)}): no se importan.'))
            for m in revision.no_estan:
                escribe(f'  {m.nombre}: {m.filas} filas, desde la {m.primera}.')
        if revision.retiradas:
            escribe('')
            escribe(self.style.WARNING(f'Retiradas ({len(revision.retiradas)}): no se tocan.'))
            for m, _ in revision.retiradas:
                escribe(f'  {m.nombre}: {m.filas} filas, desde la {m.primera}.')
        leido = revision.leido
        if leido.malas_total:
            escribe('')
            escribe(self.style.WARNING(f'Filas con errores ({leido.malas_total}): no se importan.'))
            for mala in leido.malas:
                escribe(f'  Fila {mala.numero}{f" ({mala.maquina})" if mala.maquina else ""}: {mala.motivo}')
            if leido.malas_total > len(leido.malas):
                escribe(f'  Y {leido.malas_total - len(leido.malas)} más.')
        if leido.repetidas_total:
            escribe(f'{leido.repetidas_total} filas repetidas (la misma máquina, nombre y versión): cuentan una vez.')
