"""
Importa en el servidor el software instalado de las máquinas desde el fichero de una auditoría (importacion/auditoria.py
dice el formato y qué hace): lo mismo que la página Software de la auditoría, pero sin su máximo de filas y hasta
lectura.MAX_BYTES_GRANDE (un CSV se lee poco a poco, sin cargarlo entero). Con --simular dice lo que haría en cada
máquina y no guarda nada; sin él, lo hace todo en una transacción (si algo falla, no se guarda nada), esperando a que
acabe otra importación en marcha, firmado en el historial por «Sistema» con el motivo «Auditoría del dd/mm/aaaa».
--fecha: el día de la auditoría (por defecto, hoy).

--quitar MÁQUINA (sin fichero ni --fecha; se puede repetir): quita de esa máquina todo lo de las auditorías, para un
servidor que ya no se audita porque ha pasado a leerse por SNMP (la lectura no toca lo de las auditorías: se quedaría
como estaba el día de la última), o que se ha retirado (sigue en el inventario con su historial). Lo que tiene algo de
una persona se queda, como siempre. Con el motivo auditoria.SIN_AUDITORIAS.

Lo que se queda huérfano en el catálogo al acabar se quita firmado «Limpieza automática» (auditoria.limpia_el_catalogo),
como lo firma «SNMP» la lectura.
"""
import os
from datetime import datetime

import pghistory
from django.core.management.base import BaseCommand, CommandError
from django.db import IntegrityError, OperationalError, transaction
from django.utils import timezone

from escaner.snmp import software
from importacion import auditoria, lectura, proceso


def fecha(texto):
    """El día de --fecha: dd/mm/aaaa o aaaa-mm-dd, y uno que valga (auditoria.por_que_no_vale)."""
    for formato in ('%d/%m/%Y', '%Y-%m-%d'):
        try:
            dia = datetime.strptime(texto.strip(), formato).date()
            break
        except ValueError:
            continue
    else:
        raise CommandError(f'--fecha: «{texto}» no es un día (dd/mm/aaaa o aaaa-mm-dd).')
    error = auditoria.por_que_no_vale(dia)
    if error:
        raise CommandError(f'--fecha: el {dia:%d/%m/%Y} no vale. {error}')
    return dia


CHOCA = ('No se ha podido guardar ({}: chocaba con otro cambio que se guardaba a la vez): no se ha guardado nada. '
         'Vuelve a lanzarlo.')


class Command(BaseCommand):
    help = ('Importa el software instalado de las máquinas desde el fichero de una auditoría (CSV «Máquina;Software;'
            'Versión» o Excel de una hoja), sin el máximo de filas de la página. Con --quitar, quita lo de las '
            'auditorías de una máquina que ya no se audita.')

    def add_arguments(self, parser):
        parser.add_argument('fichero', nargs='?', default='',
                            help='El CSV (UTF-8, separado por «;») o el Excel .xlsx de la auditoría (/dev/stdin: el '
                                 'que llega por la entrada).')
        parser.add_argument('--fecha', default='', help='El día de la auditoría, dd/mm/aaaa o aaaa-mm-dd (por '
                                                         'defecto, hoy).')
        parser.add_argument('--simular', action='store_true', help='Dice lo que haría y no guarda nada.')
        parser.add_argument('--quitar', action='append', default=[], metavar='MÁQUINA',
                            help='Sin fichero ni --fecha: quita de esa máquina todo el software de las auditorías (una '
                                 'que ya no se audita porque lo lee el SNMP, o retirada). Se puede repetir.')

    def handle(self, *args, **opciones):
        ruta = opciones['fichero']
        if opciones['quitar']:
            if ruta:
                raise CommandError('O el fichero de una auditoría o --quitar, no los dos.')
            if opciones['fecha']:
                raise CommandError('--fecha es el día de la auditoría de un fichero: con --quitar no se usa (lo de las '
                                   'auditorías se quita entero, sea del día que sea). No se ha quitado nada.')
            return self.quita(opciones['quitar'], opciones['simular'])
        if not ruta:
            raise CommandError('Falta el fichero de la auditoría (o --quitar con una máquina).')
        dia = fecha(opciones['fecha']) if opciones['fecha'] else timezone.localdate()
        if not os.path.exists(ruta):
            raise CommandError(f'No existe el fichero «{ruta}».')
        # /dev/stdin (el fichero que se pasa por la entrada al contenedor) no dice lo que ocupa: lo corta la lectura
        if os.path.isfile(ruta) and os.path.getsize(ruta) > lectura.MAX_BYTES_GRANDE:
            raise CommandError(f'El fichero ocupa más de {lectura.en_mb(lectura.MAX_BYTES_GRANDE)} MB.')
        try:
            # leído antes de esperar al candado de las importaciones: no lo tiene mientras lee el fichero
            with open(ruta, 'rb') as binario:
                leido = auditoria.lee(binario, os.path.basename(ruta), grande=True)
            if opciones['simular']:
                self.cuenta(auditoria.revisa(leido, dia))
                self.stdout.write('Simulado: no se ha guardado nada.')
                return
            with transaction.atomic(), pghistory.context(motivo=auditoria.motivo(dia)):
                proceso.bloquea(espera=True)
                revision = auditoria.revisa(leido, dia)
                hecho = auditoria.aplica(revision)
            catalogo = auditoria.quita_del_catalogo(hecho)
        except lectura.FicheroInvalido as e:
            raise CommandError(f'{e} No se ha guardado nada.') from None
        except (IntegrityError, OperationalError) as e:
            raise CommandError(CHOCA.format(e.__class__.__name__)) from None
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

    def quita(self, nombres, simular):
        """--quitar: lo de las auditorías de esas máquinas (por su nombre sin mirar mayúsculas: la que está en uso o, si
        no hay, la retirada), en una transacción con el candado de las importaciones, y al acabar los huérfanos del
        catálogo."""
        nombres = [n.strip() for n in nombres]
        en_uso, retiradas = auditoria.maquinas_por_nombre([n for n in nombres if n])
        todas = {**retiradas, **en_uso}
        faltan = sorted({n for n in nombres if n.lower() not in todas}, key=str.lower)
        if faltan:
            raise CommandError(f'No están en el inventario: {", ".join(f"«{n}»" for n in faltan)}. No se ha quitado '
                               'nada.')
        maquinas = list({todas[n.lower()].pk: todas[n.lower()] for n in nombres}.values())
        if simular:
            previsto = auditoria.lo_de_las_auditorias(maquinas)
            for m, pks, quedan in previsto:
                self.linea(m, len(pks), quedan, 'se quitarían')
            sin = [pk for _, pks, _ in previsto for pk in pks]
            catalogo = software.ResultadoCatalogo(quitados=software.huerfanos(sin=sin).count(), simulado=True)
            if catalogo.texto():
                self.stdout.write(catalogo.texto())
            self.stdout.write('Simulado: no se ha guardado nada.')
            return
        try:
            with transaction.atomic(), pghistory.context(motivo=auditoria.SIN_AUDITORIAS):
                proceso.bloquea(espera=True)
                hecho = auditoria.quita_auditorias(maquinas)
        except (IntegrityError, OperationalError) as e:
            raise CommandError(CHOCA.format(e.__class__.__name__)) from None
        catalogo = auditoria.limpia_el_catalogo(auditoria.SIN_AUDITORIAS)
        for m, quitados, quedan in hecho:
            self.linea(m, quitados, quedan, 'quitados')
        if catalogo.texto():
            self.stdout.write(catalogo.texto())

    def linea(self, maquina, quitados, quedan, que):
        texto = f'«{maquina.nombre}»: {que} {quitados} del software de las auditorías'
        if quedan:
            texto += f'; {quedan} no se quita{"n" if quedan != 1 else ""}: {software.QUEDAN}'
        self.stdout.write(f'{texto}.')
