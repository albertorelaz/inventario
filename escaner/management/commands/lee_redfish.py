"""
La lectura por Redfish de la gestión remota de los servidores (escaner/ronda_redfish.py): lee las que tocan (las
pedidas con «Leer ahora», las que nunca se han leído y las leídas hace más de un día; las de credenciales rechazadas,
solo si se piden o cambia su perfil), con el usuario de solo lectura de su perfil de Redfish y solo en el destino que
confirmó una persona, guarda lo que dicen de su servidor y las asocia a su máquina (descubrimiento/gestion.py). La
lanza el contenedor lecturas cada 5 minutos (manage.py lecturas_snmp), el único que lee las contraseñas de los perfiles
de Redfish; también se puede lanzar a mano, en ese contenedor:

    docker compose exec lecturas python manage.py lee_redfish
    docker compose exec lecturas python manage.py lee_redfish --web 12 --simular

Con --web solo se lee esa (por el número de su ficha en «Apps encontradas»), aunque no le toque, si tiene perfil y su
destino está confirmado. Con --simular se lee y no se guarda nada.

Dice cada una en una línea (lo que dice la gestión remota, escrito como en Python si lleva caracteres de control): los
errores de la configuración (un perfil que no vale, un destino por confirmar, un certificado que ha cambiado, unas
credenciales que no valen), como avisos («AVISO: ...»); los demás, como errores. Las que fallan no hacen fallar la
orden (acaba con 0); solo un fallo de la propia ronda. Antes de empezar toma el candado ronda_redfish.CANDADO y, si otra
lo tiene, lo dice y sale sin error, sin leer nada (con --simular no lo toma: no guarda).
"""
from django.core.management.base import BaseCommand, CommandError
from django.db import connection

from escaner import ronda_redfish

YA_EN_MARCHA = 'Ya hay una lectura por Redfish en marcha en otro proceso: no se lanza otra.'


class Command(BaseCommand):
    help = ('Lee por Redfish (solo GET, con el usuario de solo lectura de su perfil) la gestión remota de los '
            'servidores que toca, y la asocia a su máquina.')

    def add_arguments(self, parser):
        parser.add_argument('--web', type=int, metavar='NÚMERO',
                            help='Solo esa app encontrada (el número de su ficha), aunque no le toque.')
        parser.add_argument('--simular', action='store_true', help='Lee y no guarda nada.')

    def handle(self, web=None, simular=False, **opciones):
        if simular:
            self.lee(web, simular)
            return
        with connection.cursor() as cursor:
            cursor.execute('SELECT pg_try_advisory_lock(%s)', [ronda_redfish.CANDADO])
            tomado = cursor.fetchone()[0]
        if not tomado:
            self.stdout.write(YA_EN_MARCHA)
            return
        try:
            self.lee(web, simular)
        finally:
            with connection.cursor() as cursor:
                cursor.execute('SELECT pg_advisory_unlock(%s)', [ronda_redfish.CANDADO])

    def lee(self, web, simular):
        from descubrimiento.models import GestionRedfish, TipoPerfil
        gestiones = None
        if web is not None:
            gestiones = list(GestionRedfish.objects.filter(web_id=web, perfil__tipo=TipoPerfil.REDFISH)
                             .exclude(destino_confirmado='').exclude(huella_confirmada='')
                             .select_related('perfil', 'web__puerto__ip'))
            if not gestiones:
                raise CommandError(f'La app encontrada {web} no se lee por Redfish: no tiene un perfil de Redfish o su '
                                   'destino no está confirmado (en su ficha).')
        leidos = ronda_redfish.Ronda(simular=simular).ejecuta(gestiones=gestiones)
        if not leidos:
            return          # cada 5 minutos: sin nada que leer, sin nada que decir
        for x in leidos:
            linea = x.texto()
            if x.error and x.configuracion:
                self.stdout.write(self.style.WARNING(f'AVISO: {linea}'))
            else:
                self.stdout.write(self.style.ERROR(linea) if x.error else linea)
        avisos = sum(1 for x in leidos if x.error and x.configuracion)
        malas = sum(1 for x in leidos if x.error) - avisos
        n = len(leidos)
        cierre = f'{n} gestiones remotas leídas' if n != 1 else '1 gestión remota leída'
        partes = ([f'{malas} con error'] if malas else []) + (
            [f'{avisos} con un aviso de configuración'] if avisos else [])
        cierre += f', {" y ".join(partes)}' if partes else ', sin errores'
        cierre += ' (simulado: no se ha guardado nada).' if simular else '.'
        self.stdout.write(cierre)
