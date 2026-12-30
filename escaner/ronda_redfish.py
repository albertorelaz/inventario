"""
La lectura periódica de la gestión remota de los servidores por Redfish (redfish.py): manage.py lee_redfish, que lanza
el contenedor lecturas (manage.py lecturas_snmp) cada CADA segundos, con su candado (CANDADO). Solo ese contenedor lee
las contraseñas de los perfiles de Redfish: la web no (no hay «Probar» de Redfish, y «Leer ahora» solo lo pide).

- Qué se lee en cada vuelta (que_toca): las gestiones remotas con un perfil de Redfish y su destino confirmado por una
  persona que se han pedido («Leer ahora») después de su última lectura, que nunca se han leído o que se leyeron hace
  más de DE_NUEVO (una vez al día). Las que rechazaron las credenciales, solo si se piden o si el perfil ha cambiado
  después (otra contraseña, otro usuario): un intento al día en cada una bloquearía la cuenta.
- Antes de mandar nada (prepara), lo que tiene que cumplir cada una (si no, se queda con ese error como aviso de
  configuración, y no se conecta): un perfil de Redfish con usuario y contraseña que se pueden leer; su web por HTTPS
  (nunca por HTTP), leída por su IP, sin cifrado débil (solo TLS de antes), en el puerto del perfil, en la tabla global
  y fuera de los segmentos de las sondas (gestion.no_se_lee_por_redfish); y su destino (su IP y su puerto) el que
  confirmó una persona, con la huella de su certificado (GestionRedfish.confirmada).
- Cada una se lee en un hilo (CONCURRENTES a la vez), con su plazo (redfish.PLAZO), y lo leído se guarda de una en una:
  la última lectura, la buena con lo que dijo, el error (con qué corregir), si rechazó las credenciales y la huella que
  presentó si no es la confirmada. Si mientras tanto alguien le ha cambiado el perfil o el destino confirmado, no se
  guarda nada (vale lo de ahora). Con una lectura buena se asocia a su máquina (gestion.asocia_por_redfish).
- simular: lee y no guarda nada.
"""
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from datetime import timedelta

from django.db import transaction
from django.db.models import F, Q
from django.utils import timezone

from . import redfish
from .snmp.ronda import una_linea

CADA = 300      # segundos entre vueltas (las tareas de lecturas_snmp): lo que tarda «Leer ahora», como mucho
DE_NUEVO = timedelta(days=1)
CONCURRENTES = 4            # gestiones remotas que se leen a la vez
# pg_try_advisory_lock: una lectura por Redfish cada vez (la periódica y una a mano no se cruzan). Los demás candados de
# la base, en nucleo/management/commands/limpieza_diaria.py
CANDADO = 7203107
CLAVE_DEL_SERVIDOR = 'pon la clave de cifrado del servidor (INVENTARIO_CLAVE_CIFRADO, en el .env)'
CLAVES_DEL_PERFIL = 'vuelve a escribir la contraseña del perfil de Redfish (Editar)'
QUITALE = 'quítale el perfil de Redfish en su ficha («Apps encontradas»)'


def que_toca(ahora=None):
    """Las GestionRedfish que se leen en esta vuelta (ver el principio del módulo), con lo que hace falta para leerlas.
    Las que no tienen el destino confirmado, nunca (no se les manda nada ni se les apunta nada)."""
    from descubrimiento.models import GestionRedfish, TipoPerfil
    ahora = ahora or timezone.now()
    pedidas = Q(pedida__isnull=False) & (Q(ultima__isnull=True) | Q(pedida__gt=F('ultima')))
    viejas = Q(rechazada=False) & (Q(ultima__isnull=True) | Q(ultima__lt=ahora - DE_NUEVO))
    perfil_cambiado = Q(rechazada=True) & Q(perfil__modificado__gt=F('ultima'))
    return (GestionRedfish.objects.filter(perfil__tipo=TipoPerfil.REDFISH).exclude(destino_confirmado='')
            .exclude(huella_confirmada='').filter(pedidas | viejas | perfil_cambiado)
            .select_related('perfil', 'web__puerto__ip').order_by('pk'))


def _frase(texto):
    texto = str(texto).strip()
    texto = f'{texto[:1].upper()}{texto[1:]}'
    return texto if texto.endswith(('.', '?', '!')) else f'{texto}.'


@dataclass
class Leido:
    """Una gestión remota de la ronda: lo que se lee, cómo fue y lo que se guardó."""
    gestion: object
    acceso: object = None           # redfish.Acceso, si se puede leer
    host: str = ''
    huella: str = ''
    lectura: object = None          # redfish.Lectura, si se ha leído
    error: str = ''
    configuracion: bool = False
    corregir: str = ''
    rechazada: bool = False
    huella_vista: str = ''
    segundos: float = 0
    asociada: object = None         # la máquina a la que se ha asociado ahora
    guardada: bool = False

    def texto(self):
        """La línea de la orden: una sola, sin caracteres de control."""
        web = self.gestion.web
        cabeza = f'{web.producto or "Gestión remota"} en {web.donde}'
        if self.error:
            corregir = f' Qué corregir: {self.corregir}.' if self.configuracion and self.corregir else ''
            return una_linea(f'{cabeza}: {self.error}{corregir}')
        lec = self.lectura
        series = ', '.join(s.sku or s.num_serie for s in lec.sistemas if s.sku or s.num_serie) or 'sin nº de serie'
        partes = [f'{cabeza}, {self.segundos:.1f} s: {len(lec.sistemas)} sistema{"s" if len(lec.sistemas) != 1 else ""}'
                  f' ({series}), {lec.peticiones} peticiones.']
        if self.asociada is not None:
            partes.append(f'Asociada a «{self.asociada}».')
        partes += [_frase(a) for a in lec.avisos]
        return una_linea(' '.join(partes))


def prepara(gestion):
    """El Leido de una gestión remota, con su acceso o con el error (de configuración) que impide leerla."""
    from descubrimiento import cifrado
    from descubrimiento.gestion import no_se_lee_por_redfish
    web, perfil = gestion.web, gestion.perfil
    leido = Leido(gestion, configuracion=True, host=web.ip_texto)     # lo que falle aquí es de la configuración
    por_que = no_se_lee_por_redfish(web, perfil)
    if por_que:
        leido.error, leido.corregir = f'{por_que} No se le ha mandado nada.', QUITALE
        return leido
    if not gestion.confirmada:
        leido.error = (f'Ha cambiado adónde iría: ahora a {gestion.destino}, y se confirmó '
                       f'{gestion.destino_confirmado}. No se le ha mandado nada.')
        leido.corregir = redfish.CONFIRMAR
        return leido
    try:
        acceso = perfil.acceso_redfish()
    except (cifrado.SinClave, cifrado.NoSeDescifra):
        leido.error = (cifrado.problema() or perfil.aviso_claves()
                       or 'No se puede leer la contraseña del perfil: hay que volver a escribirla.')
        leido.corregir = CLAVE_DEL_SERVIDOR if cifrado.problema() else CLAVES_DEL_PERFIL
        return leido
    try:
        acceso.comprueba()
    except redfish.ErrorRedfish as e:
        leido.error, leido.corregir = f'El perfil «{perfil}» no vale para leer: {_frase(e)}', e.corregir
        return leido
    leido.acceso, leido.huella, leido.configuracion = acceso, gestion.huella_confirmada, False
    return leido


class Ronda:
    """Una vuelta de la lectura por Redfish. lector(acceso, host, huella) devuelve una redfish.Lectura (el de verdad,
    redfish.lee; en las pruebas, otro). No es asíncrono: cada gestión remota va en un hilo."""

    def __init__(self, simular=False, lector=None):
        self.simular = simular
        self.lector = lector or redfish.lee

    def _lee(self, leido):
        empieza = time.monotonic()
        try:
            leido.lectura = self.lector(leido.acceso, leido.host, leido.huella)
        except redfish.ErrorRedfish as e:
            leido.lectura = None
            leido.error = _frase(e)
            leido.corregir = e.corregir
            leido.configuracion = bool(e.corregir)
            leido.rechazada = e.credenciales
            leido.huella_vista = e.huella
        except OSError as e:            # la red del servidor no llega (sin ruta, sin red...)
            leido.error = f'No se llega desde el servidor ({e.strerror or e.__class__.__name__}).'
        except Exception as e:  # noqa: BLE001  una que falla no para las demás (sin el detalle: puede llevar claves)
            leido.error = f'Ha fallado la lectura ({e.__class__.__name__}).'
        leido.segundos = round(time.monotonic() - empieza, 1)

    def _guarda(self, leido, ahora):
        from descubrimiento.gestion import asocia_por_redfish, indice
        from descubrimiento.models import GestionRedfish
        g = leido.gestion
        aviso = bool(leido.error) and leido.configuracion
        datos = {'ultima': ahora, 'error': leido.error[:500], 'segundos': leido.segundos, 'configuracion': aviso,
                 'corregir': (leido.corregir if aviso else '')[:200], 'rechazada': leido.rechazada,
                 'huella_vista': leido.huella_vista[:95]}
        if not leido.error:
            datos.update(ultima_buena=ahora, leido=indice(leido.lectura.como_json()))
        with transaction.atomic():
            # con el perfil y el destino confirmado de cuando se leyó: si los ha cambiado alguien, vale lo de ahora
            leido.guardada = bool(GestionRedfish.objects.filter(
                pk=g.pk, perfil_id=g.perfil_id, destino_confirmado=g.destino_confirmado,
                huella_confirmada=g.huella_confirmada).update(**datos))
        if leido.guardada and not leido.error:
            g.refresh_from_db()
            try:
                leido.asociada = asocia_por_redfish(g, ahora)
            except Exception as e:  # noqa: BLE001  una que falla no para las demás
                leido.error = f'Se ha leído, pero no se ha podido asociar a su máquina ({e.__class__.__name__}: {e}).'

    def ejecuta(self, ahora=None, gestiones=None):
        """Lee y guarda las gestiones remotas (las de que_toca(), si no se dicen). Devuelve [Leido], en orden.
        Simulando, no guarda nada."""
        ahora = ahora or timezone.now()
        gestiones = list(que_toca(ahora) if gestiones is None else gestiones)
        leidos = [prepara(g) for g in gestiones]
        por_leer = [x for x in leidos if not x.error]
        if por_leer:
            with ThreadPoolExecutor(max_workers=CONCURRENTES, thread_name_prefix='redfish') as hilos:
                list(hilos.map(self._lee, por_leer))
        if not self.simular:
            for leido in leidos:
                self._guarda(leido, ahora)
        return leidos
