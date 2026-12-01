"""
Importa un Excel con una hoja por plantilla (el de exporta_global) de una vez y todo o nada: sus filas se comprueban
como en la página de importar, pero sin su límite de filas, y cada fila se crea nada más revisarla, así que las
siguientes encuentran lo que crean las anteriores (las ubicaciones de las máquinas, la ubicación de dentro de otra...).
Si alguna fila tiene errores o falla al crearse, no se guarda nada. Es como se cargan los datos en una instalación
nueva y vacía (el Excel de inventario): lo que trae el Excel entra igual, aunque las reglas de la web no lo dejen
escribir (nucleo.models.tal_cual, automaticas.tal_cual). La columna ID no se mira (en una instalación vacía,
ningún ID es de una fila suya) y, si el Excel trae la hoja de los VRF, se marca «Usa VRF» (si no, sus columnas no
se leerían).

En una instalación que ya tiene datos, hay que elegir qué se hace con lo que ya está:
- --fusionar: se añade lo nuevo y se cambia lo que ya está con lo del Excel, como «Altas y cambios» en la página de
  importar (con su columna ID: lo exportado de aquí se reconoce aunque se haya cambiado), sin sus topes y todo o
  nada. Dice cada alta y cada cambio, con antes y después: con --simular, sin guardar nada (así se revisa antes).
  Sin los ID de esta instalación (el Excel de otra, que lleva los suyos), cada
  fila se reconoce por lo que la distingue; lo que no tiene nada que la distinga (una persona sin login, código ni
  correo; un periférico sin nº de serie ni de inventario) se crea otra vez, y la fila de otra hoja que nombra a esa
  persona por su nombre da error (habría dos que se llaman igual): todo o nada, no se fusiona nada.
- --sobrescribir: se borra el inventario y se carga el Excel como en una instalación vacía, en la misma transacción
  (si el Excel tiene un error, no se borra nada), con una confirmación escrita (la pregunta o --confirmacion
  SOBRESCRIBIR) y, antes de guardar, una copia cifrada de la base (importacion/copia.py: si no se puede, no sigue). Se
  quedan las cuentas, los Ajustes y el historial (importacion/sobrescribir.py). Con --simular, ni copia ni pregunta.
"""
import sys
from pathlib import Path

import pghistory
from django.apps import apps
from django.core.management.base import BaseCommand, CommandError
from django.db import connection, transaction

from importacion import lectura, proceso
from importacion.copia import SinCopia
from importacion.models import Importacion
from importacion.plantillas import todas
from nucleo.ajustes import usa_vrf
from nucleo.models import Ajustes, tal_cual

# lo que trae de serie una instalación nueva (lo pone al día lo del fichero: ReglaFormulario)
DE_SERIE = {'maquinas.CategoriaMaquina', 'ubicaciones.TipoUbicacion',
            'perifericos.TipoPeriferico'}


def trae_vrf(contenido):
    """¿El Excel trae la hoja de los VRF? (exporta_global la pone si la base tiene VRFs o «Usa VRF».)"""
    return proceso.trae_vrf(contenido, grande=True)


def con_datos():
    """Las tablas que ya tienen filas (sin lo que trae de serie ni lo que exporta_global no lleva: los perfiles de
    acceso, NO_SE_IMPORTA, que en la nueva se crean a mano, también antes de importar): [«N máquinas»...]."""
    modelos = {m for m in (apps.get_model(p.modelo) for p in todas() if p.modelo not in DE_SERIE)
               if not getattr(m, 'NO_SE_IMPORTA', False)}
    return sorted(f'{m._default_manager.count()} {m._meta.verbose_name_plural}' for m in modelos
                  if m._default_manager.exists())


def ya_tiene(ya):
    return (f'Esta instalación ya tiene datos ({", ".join(ya)}): importa_global, sin más, es para una instalación nueva y '
            'vacía. Elige qué hacer con lo que ya está: --fusionar (añade lo nuevo y cambia lo que ya está con lo del '
            'Excel; pruébalo antes con --simular, que dice cada cambio) o --sobrescribir (borra el inventario y lo carga '
            'del Excel; antes hace una copia cifrada de la base). No se ha guardado nada.')


class Command(BaseCommand):
    help = ('Importa un Excel de varias hojas de una vez, todo o nada (con --simular, lo comprueba sin guardar nada). En '
            'una instalación con datos, con --fusionar o --sobrescribir.')

    def add_arguments(self, parser):
        parser.add_argument('fichero', help='El Excel (.xlsx), por ejemplo el de exporta_global.')
        parser.add_argument('--simular', action='store_true', help='Lo hace todo y lo deshace: no guarda nada.')
        que = parser.add_mutually_exclusive_group()
        que.add_argument('--fusionar', action='store_true',
                         help='En una instalación con datos: añade lo nuevo y cambia lo que ya está con lo del Excel '
                              '(«Altas y cambios»), todo o nada, y dice cada cambio. Sin los ID de esta instalación '
                              '(el Excel de otra), las personas sin login, código ni correo y los '
                              'periféricos sin nº de serie ni de inventario se crean otra vez, y si otra hoja nombra a '
                              'una de esas personas por su nombre, su fila da error (habría dos) y no se fusiona nada: '
                              'revísalo antes con --simular (o usa --sobrescribir).')
        que.add_argument('--sobrescribir', action='store_true',
                         help='En una instalación con datos: borra el inventario y lo carga del Excel, en la misma '
                              'transacción (antes, una copia cifrada de la base; se quedan las cuentas, los Ajustes y '
                              'el historial).')
        parser.add_argument('--confirmacion', metavar='SOBRESCRIBIR',
                            help='Con --sobrescribir, la confirmación sin preguntarla (cuando el Excel llega por la '
                                 'entrada, /dev/stdin).')

    def handle(self, fichero, simular, fusionar, sobrescribir, confirmacion, **opciones):
        try:
            maximo = lectura.MAX_BYTES_GRANDE
            if Path(fichero).stat().st_size > maximo:                       # antes de leerlo entero
                raise lectura.FicheroInvalido(f'El fichero ocupa más de {maximo // (1024 * 1024)} MB.')
            contenido = Path(fichero).read_bytes()
            confirmada = False
            if sobrescribir and not simular and (ya := con_datos()):     # la pregunta, antes de bloquear nada
                confirmada = self.confirma(ya, confirmacion)
            motivo = f'{"Sobrescribir" if confirmada else "Importación"} ({Path(fichero).name})'
            with transaction.atomic(), pghistory.context(motivo=motivo):
                with connection.cursor() as cursor:     # una importación cada vez, también con las de la web
                    cursor.execute('SELECT pg_advisory_xact_lock(%s)', [proceso.BLOQUEO])
                ahora = con_datos()
                if ahora and not (fusionar or sobrescribir):
                    raise CommandError(ya_tiene(ahora))
                if ahora and sobrescribir and not simular and not confirmada:       # ha cambiado entretanto
                    raise CommandError('La instalación tiene datos ahora: vuelve a lanzarlo para confirmarlo. No se ha '
                                       'guardado nada.')
                if ahora and fusionar:
                    lineas = self.fusiona(contenido, simular)
                elif ahora and sobrescribir:
                    lineas = self.sobrescribe(contenido, simular)
                else:
                    # en una que ya tiene datos, lo que no se sabe si ya está (una persona sin login ni correo, un
                    # periférico sin nº de serie ni de inventario) se crearía otra vez: por eso, --fusionar o
                    # --sobrescribir
                    lineas = self.importa(contenido, simular)
                    if fusionar or sobrescribir:
                        lineas.insert(0, (None, 'La instalación no tiene datos: se importa sin más.'))
                transaction.set_rollback(simular)
        except (OSError, lectura.FicheroInvalido) as e:
            raise CommandError(str(e)) from None
        except proceso.NoImportada as e:
            for hoja, fila, motivo in e.filas:
                self.stderr.write(f'Hoja «{hoja}», fila {fila}: {motivo}')
            raise CommandError(f'{e} No se ha guardado nada.') from None
        except SinCopia as e:
            raise CommandError(f'No se ha podido hacer la copia cifrada de antes de sobrescribir: {e}. No se ha borrado '
                               'ni guardado nada.') from None
        for estilo, linea in lineas:
            self.stdout.write(estilo(linea) if estilo else linea)

    def confirma(self, ya, confirmacion):
        """La confirmación escrita de --sobrescribir: --confirmacion o, con un terminal, la pregunta. True, o
        CommandError."""
        from importacion.sobrescribir import CONFIRMACION, confirmado
        self.stdout.write(f'Se borrará todo el inventario de esta instalación ({", ".join(ya)}) y se cargará el del '
                          'Excel. Se quedan las cuentas, los Ajustes y el historial; antes de guardar se hace una copia '
                          'cifrada de la base.')
        if confirmacion is None:
            if not sys.stdin.isatty():
                raise CommandError(f'Para sobrescribir hace falta confirmarlo: --confirmacion {CONFIRMACION}. No se ha '
                                   'guardado nada.')
            confirmacion = input(f'Escribe {CONFIRMACION} para seguir: ')
        if not confirmado(confirmacion):
            raise CommandError(f'No se ha confirmado (hay que escribir {CONFIRMACION}): no se ha guardado nada.')
        return True

    def importa(self, contenido, simular):
        """En una instalación sin datos (lo de siempre)."""
        with tal_cual():
            if not usa_vrf() and trae_vrf(contenido):
                # sin «Usa VRF», las plantillas no llevan VRF: si el Excel trae VRFs, esta instalación las usa
                ajustes = Ajustes.actuales()
                ajustes.usa_vrf = True
                ajustes.save(update_fields=['usa_vrf', 'modificado'])
            # primero lo que hace falta para reconocer las demás hojas y columnas: las categorías de máquina (cada
            # una tiene su hoja) y los campos personalizados (cada uno, su columna)
            antes = proceso.primera_pasada(contenido)
            analisis = proceso.Analisis(contenido, grande=True)
        analisis.sin_errores()
        lineas = [(None, f'{h["hoja"]}: {len(h["creadas"])}') for h in antes.resultado['hojas'] + analisis.resultado['hojas']
                  if h['creadas']]
        creadas = antes.resultado['creadas'] + analisis.resultado['creadas']
        ya_estaban = analisis.existentes - antes.resultado['creadas']
        return lineas + [(self.style.SUCCESS, f'{"Se crearían" if simular else "Creadas"} {creadas} filas ({ya_estaban} '
                                              'ya estaban).' + (' Simulado: no se ha guardado nada.' if simular else ''))]

    def sobrescribe(self, contenido, simular):
        """--sobrescribir en una instalación con datos: se vacía el inventario y se importa (sobrescribir.py) y, si no
        es simulado, antes de guardar, la copia cifrada."""
        from importacion.copia import haz
        from importacion.sobrescribir import Sobrescritura
        analisis = Sobrescritura(contenido, guarda=True)
        analisis.sin_errores()
        copia = None if simular else haz()
        lineas = [(None, f'{"Se borrarían" if simular else "Borradas"} {analisis.total_borradas} filas: '
                         + ', '.join(f'{n} {nombre}' for nombre, n in analisis.borradas) + '.')]
        if analisis.sin_hoja:
            lineas.append((self.style.WARNING, 'Se quedan vacías (el Excel no trae su hoja): '
                                               + ', '.join(analisis.sin_hoja) + '.'))
        lineas += [(None, f'{h["hoja"]}: {len(h["creadas"])}') for h in analisis.resultado['hojas'] if h['creadas']]
        if analisis.marca_vrf:
            lineas.append((None, 'Se marca «Usa VRF» en Ajustes: el Excel trae la hoja de los VRF.'))
        if copia is not None:
            lineas.append((None, f'Copia cifrada de antes de sobrescribir: {copia}'))
        return lineas + [(self.style.SUCCESS, f'{"Se crearían" if simular else "Creadas"} {analisis.resultado["creadas"]}'
                                              f' filas ({analisis.existentes} ya estaban).'
                                              + (' Simulado: no se ha guardado nada (ni copia).' if simular else ''))]

    def fusiona(self, contenido, simular):
        """--fusionar en una instalación con datos: «Altas y cambios», todo o nada, con lo que no se leería antes de
        nada; cada alta y cada cambio, en su línea."""
        analisis = proceso.Analisis(contenido, modo=Importacion.Modo.CAMBIOS, guarda=True, sin_topes=True)
        if no_se_leen := proceso.sin_leer([h.hoja for h in analisis.hojas], analisis.otras):
            raise proceso.NoImportada(no_se_leen, 'hojas o columnas que no se leen')
        proceso.guarda(analisis)
        lineas = []
        for h in analisis.resultado['hojas']:
            if not (h['creadas'] or h['cambiadas'] or h['completadas']):
                continue
            lineas.append((None, f'{h["hoja"]}: {len(h["creadas"])} alta{"s" if len(h["creadas"]) != 1 else ""}, '
                                 f'{len(h["cambiadas"])} cambio{"s" if len(h["cambiadas"]) != 1 else ""}'
                                 + (f', {len(h["completadas"])} completan lo nuevo' if h['completadas'] else '')))
            for c in h['creadas']:
                lineas.append((None, f'  Alta, fila {c["fila"]}: {c["texto"]}'))
            for clave, que in (('cambiadas', 'Cambio'), ('completadas', 'Completa')):
                for c in h[clave]:
                    lineas.append((None, f'  {que}, fila {c["fila"]}: {c["texto"]}: {"; ".join(c["cambios"])}'))
        if analisis.marca_vrf:
            lineas.append((None, 'Se marca «Usa VRF» en Ajustes: el Excel trae VRFs.'))
        r = analisis.resultado
        return lineas + [(self.style.SUCCESS, f'{"Se crearían" if simular else "Creadas"} {r["creadas"]} filas y '
                                              f'{"se cambiarían" if simular else "cambiadas"} {r["cambiadas"]}'
                                              + (f' ({r["completadas"]} completan lo nuevo)' if r['completadas'] else '')
                                              + f'; {analisis.existentes} ya estaban sin nada distinto.'
                                              + (' Simulado: no se ha guardado nada.' if simular else ''))]
