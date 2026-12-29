"""
La sonda (docker/sonda, con INVENTARIO_MODO=sonda: sin base de datos). Siempre en marcha: pide su configuración al
servidor central, barre sus segmentos cada «Minutos entre pasadas del escáner» del central y, cuando le toca, escanea
sus puertos; manda cada informe en cuanto lo tiene (sondas/lectura.py y cliente.py). Si el central no responde, lo
vuelve a intentar cada poco más (hasta ESPERA_MAXIMA); si no acepta el token, lo dice y espera ESPERA_SIN_TOKEN.

Con --comprobar solo pide la configuración y dice qué segmentos le tocan (para ver que llega al central, que el
certificado es el suyo y que el token vale). Con --una-vez, un barrido (y el escaneo de puertos si le toca) y acaba.
"""
import signal
import time

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError

from sondas import lectura
from sondas.cliente import Central, ErrorCentral, Espera, NoAutorizada

ESPERA_MINIMA = 30          # segundos entre dos vueltas, como poco
ESPERA_MAXIMA = 600         # tras errores seguidos, como mucho
ESPERA_SIN_TOKEN = 300


class Command(BaseCommand):
    help = 'La sonda: lee la red de sus segmentos y se lo manda al servidor central (docs/guia/sondas.md).'
    # sin base de datos: ninguna comprobación que la mire
    requires_system_checks = []

    def add_arguments(self, parser):
        parser.add_argument('--comprobar', action='store_true',
                            help='Solo pide la configuración al central y dice qué segmentos le tocan.')
        parser.add_argument('--una-vez', action='store_true',
                            help='Un barrido (y el escaneo de puertos, si le toca) y acaba.')

    def handle(self, comprobar=False, una_vez=False, **opciones):
        if not settings.SONDA:
            raise CommandError('Esto es la sonda: va con INVENTARIO_MODO=sonda (docker/sonda), no en el servidor.')
        try:
            central = Central.del_entorno()
        except ValueError as e:
            raise CommandError(f'{e} (en config/.env de la sonda: docs/guia/sondas.md)') from None
        if comprobar:
            return self._comprueba(central)
        if una_vez:
            try:
                self.vuelta(central)
            except ErrorCentral as e:
                raise CommandError(str(e)) from None
            return
        parar = []
        signal.signal(signal.SIGTERM, lambda *_: parar.append(True))
        signal.signal(signal.SIGINT, lambda *_: parar.append(True))
        self.stdout.write(f'Sonda en marcha: habla con {central.destino.host}:{central.destino.puerto}')
        fallos = 0
        while not parar:
            inicio = time.monotonic()
            try:
                cada = self.vuelta(central)
                fallos = 0
            except NoAutorizada as e:
                self.stderr.write(f'!! {e}. Se vuelve a probar en {ESPERA_SIN_TOKEN} s')
                cada, fallos = ESPERA_SIN_TOKEN, 0
            except Espera as e:
                self.stderr.write(f'!! {e}')
                cada = e.segundos
            except ErrorCentral as e:
                fallos += 1
                cada = min(ESPERA_MAXIMA, ESPERA_MINIMA * 2 ** min(fallos, 5))
                self.stderr.write(f'!! {e}. Se vuelve a probar en {cada} s')
            except Exception as e:  # noqa: BLE001  lo que falle al leer la red no para la sonda: se vuelve a probar
                fallos += 1
                cada = min(ESPERA_MAXIMA, ESPERA_MINIMA * 2 ** min(fallos, 5))
                self.stderr.write(f'!! Ha fallado la lectura ({type(e).__name__}: {e}). Se vuelve a probar en {cada} s')
            self._espera(max(ESPERA_MINIMA, cada - (time.monotonic() - inicio)), parar)
        self.stdout.write('Parando la sonda…')

    def vuelta(self, central):
        """Una vuelta: la configuración, el barrido y, si toca, los puertos. Los segundos hasta la siguiente."""
        config = central.configuracion()
        reloj = lectura.Reloj(config)
        self._version(config)
        self.stdout.write(f'Barrido de {len(config.get("segmentos", []))} segmentos')
        r = central.envia(lectura.barrido(config, salida=self.stdout.write))
        self._descartados(r)
        if config.get('puertos', {}).get('toca'):
            self.stdout.write('Escaneo de puertos')
            r = central.envia(lectura.puertos(config, reloj, salida=self.stdout.write))
            self._descartados(r)
        return int(config.get('barrido', {}).get('cada') or 300)

    def _descartados(self, respuesta):
        if isinstance(respuesta, dict) and respuesta.get('descartados'):
            self.stderr.write(f'!! El central ha descartado {respuesta["descartados"]} datos de fuera de los segmentos '
                              'de esta sonda')

    def _version(self, config):
        imagen = config.get('imagen') or {}
        propia = lectura.version()
        esperadas = {imagen.get('id'), imagen.get('nombre')} - {'', None}
        if esperadas and propia not in esperadas:
            self.stderr.write('!! Esta sonda no lleva la misma imagen que el central: actualízala (docs/guia/sondas.md, '
                              '«Actualizar»)')

    def _comprueba(self, central):
        try:
            config = central.configuracion()
        except ErrorCentral as e:
            raise CommandError(str(e)) from None
        self.stdout.write(f'Llega al central ({central.destino.host}:{central.destino.puerto}), su certificado es el '
                          f'esperado y acepta el token de la sonda «{config.get("sonda", "")}».')
        segmentos = [s.get('red', '') for s in config.get('segmentos', [])]
        lista = ', '.join(segmentos) if segmentos else 'ninguno (asígnale alguno con «Escanear» en el central)'
        self.stdout.write(f'Segmentos que lee: {lista}')
        self._version(config)

    @staticmethod
    def _espera(segundos, parar):
        fin = time.monotonic() + segundos
        while not parar and time.monotonic() < fin:
            time.sleep(min(1.0, fin - time.monotonic()))
