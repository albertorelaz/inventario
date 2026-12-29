"""
Apunta los informes de las sondas (manage.py informes_sondas, que el descubrimiento lanza cada minuto con la cuenta del
escáner: nucleo/cuentas_bd.py). Con el mismo código que el escáner del central, así que sale lo mismo que si el central
hubiera leído esa red: las IPs nuevas a «Revisar», las MACs por ARP, los puertos «Nuevo» y «Cerrado», los accesos, los
nombres DNS, los certificados, las webs (también por nombre) en «Apps encontradas», la cola de equipos descubiertos y
los avisos. Solo cambia lo que se lee: en vez de la red, el informe.

- Un barrido: PasadaDeSonda, una escaner/motor.Pasada de los segmentos de la sonda que trae el informe, con la hora a
  la que llegó (no la del reloj de la sonda), sus tarjetas y lo que vio en cada segmento (lee_red) y en el complemento
  (sondea). Los conflictos de IP, solo los de esos segmentos. Lo de las máquinas (vivas.al_dia) lo hace la pasada del
  central, para todas.
- Un escaneo de puertos: EscaneoPuertosDeSonda, un escaner/puertos.EscaneoPuertos de las IPs que trae (registradas en
  sus segmentos), con sus puertos abiertos (de los de la lista y los que ya se les conocían, que la sonda también
  prueba) y sus nombres DNS, y lo que identificó en cada puerto, los certificados y las webs que leyó (lo que el
  central pida y ella no haya leído, None: no se apunta). Lo identificado se apunta con escaner/identificacion.py, como
  lo del central (también el aviso «S · Servicio expuesto»). El central no se conecta nunca a esas IPs. No toca
  «Último escaneo de puertos» de Ajustes (es del central).

Todo, firmado «Sonda <nombre>» en el historial. Antes se vuelve a comprobar el informe con los segmentos de ahora
(sondas/esquema.py): lo que ya no es de la sonda, fuera (se cuenta). Los de una sonda revocada y los que llevan más de
MAXIMO_EDAD sin apuntar se descartan; uno que falla se queda con su error y no para los demás.
"""
import base64
import ipaddress
import logging
from datetime import timedelta

from django.utils import timezone

from escaner.motor import Pasada
from escaner.puertos import EscaneoPuertos

from . import configuracion, esquema

log = logging.getLogger('sondas')

MAXIMO_EDAD = timedelta(hours=24)
POR_VUELTA = 20             # informes en cada vuelta de manage.py informes_sondas, como mucho
LARGO_RESUMEN = 20_000


class PasadaDeSonda(Pasada):
    def __init__(self, informe, datos, salida=print):
        super().__init__(salida=salida)
        self.sonda = informe.sonda
        self.autor = self.sonda.autor
        self.quien = f'La sonda {self.sonda.nombre}'
        self.ahora = informe.recibido
        barrido = datos['barrido']
        self.leidas = [(t['interfaz'], t['ip'], ipaddress.ip_network(t['red']), t['mac']) for t in barrido['tarjetas']]
        self.de_red = {s['red']: s for s in barrido['segmentos']}
        self.complemento = {c['ip']: {'macs': {}, 'metodo': c['metodo']}
                            for s in barrido['segmentos'] for c in s['complemento']}
        self.mias = []

    def _segmentos(self):
        from red.models import Segmento
        return [s for s in Segmento.objects.filter(vrf__isnull=True, sonda_asignada__sonda=self.sonda).order_by('red')
                if str(s.red) in self.de_red]

    def _carga(self):
        super()._carga()
        self.mias = [s.red for s, _ in self.segmentos_todos]

    def _suya(self, ip):
        x = ipaddress.ip_address(ip)
        return any(x in r for r in self.mias)

    def _tarjetas(self):
        return self.leidas

    def _lee_red(self, red, tarjetas):
        s = self.de_red[str(red)]
        if s['error']:
            raise RuntimeError(s['error'])
        return s['metodo'], {v['ip']: {'macs': {m['mac']: m['fabricante'] for m in v['macs']}, 'metodo': v['metodo']}
                             for v in s['vistos']}

    def _sondea(self, ips, con_ping=True):
        return {ip: dict(self.complemento[ip]) for ip in ips if ip in self.complemento and ip not in self.excluidas}

    def _vivas(self):
        """Lo de las máquinas, no: lo pone al día la pasada del central, para todas (vivas.al_dia)."""


class EscaneoPuertosDeSonda(EscaneoPuertos):
    def __init__(self, informe, datos, salida=print):
        super().__init__(salida=salida)
        self.sonda = informe.sonda
        self.autor = self.sonda.autor
        self.ahora = informe.recibido
        p = datos['puertos']
        self.lista = list(p['lista'])
        self.leidos = {x['ip']: set(x['abiertos']) for x in p['ips']}
        self.conocidos_leidos = {x['ip']: set(x.get('conocidos', ())) for x in p['ips']}
        self.identificaciones = {(i['ip'], i['puerto']): i['datos'] for i in p.get('identificaciones', ())}
        self.nombres_leidos = {x['ip']: x['nombre_dns'] for x in p['ips'] if x['nombre_dns']}
        self.ders = {(c['ip'], c['puerto'], c['nombre']): base64.b64decode(c['der']) if c['der'] else None
                     for c in p['certificados']}
        self.lecturas = {(w['ip'], w['puerto'], w['nombre']): esquema.lectura_de(w['lectura']) for w in p['webs']}
        self.lector_servicios = self._identificado
        self.lector_certificados = self._certificado
        self.lector_webs = self._web

    def _redes(self):
        return [s.red for s in configuracion.segmentos_de(self.sonda)], []

    def objetivos(self):
        """Las de la sonda que trae el informe: las que se han registrado después, en el siguiente."""
        return {ip: o for ip, o in super().objetivos().items() if ip in self.leidos}

    def _puertos_que_se_miran(self, ajustes):
        return self.lista

    def conocidos(self, ips):
        """Los que ya se le conocían a cada IP (fuera de la lista) y la sonda también ha probado."""
        return {ip: set(self.conocidos_leidos.get(ip, ())) for ip in ips}

    def _lee(self, ips, puertos):
        return ({ip: self.leidos.get(ip, set()) & set(puertos.get(ip, ())) for ip in ips},
                {ip: self.nombres_leidos[ip] for ip in ips if ip in self.nombres_leidos})

    def _identificado(self, ip, puerto):
        """Lo que identificó la sonda en ese puerto (el dict de servicios.Identificado), o None si no le preguntó."""
        return self.identificaciones.get((str(ip), int(puerto)))

    def _hecho(self, ajustes):
        """El último escaneo de Ajustes es el del central: el de cada sonda es su último informe de puertos."""

    def _certificado(self, ip, puerto, nombre=None, espera=None):
        return self.ders.get((str(ip), int(puerto), nombre or ''))

    def _web(self, ip, puerto, https_primero=False, puertos_web=(), nombre=''):
        return self.lecturas.get((str(ip), int(puerto), nombre or ''))


def apunta(informe, ahora=None):
    """Apunta un informe (o lo descarta) y deja en él cómo ha ido. Devuelve su estado."""
    from nucleo.models import Ajustes

    from .models import EstadoInforme, ReporteSonda, TipoInforme
    ahora = ahora or timezone.now()
    lineas = []
    sonda = informe.sonda

    def deja(estado, errores='', descartados=0):
        ReporteSonda.objects.filter(pk=informe.pk).update(
            estado=estado, procesado=ahora, errores=errores[:LARGO_RESUMEN],
            resumen='\n'.join(lineas)[:LARGO_RESUMEN], descartados=informe.descartados + descartados)
        return estado

    if sonda.revocada is not None:
        return deja(EstadoInforme.DESCARTADO, 'La sonda está revocada: no se apunta nada de lo que mandó.')
    if ahora - informe.recibido > MAXIMO_EDAD:
        return deja(EstadoInforme.DESCARTADO, f'Llegó hace más de {int(MAXIMO_EDAD.total_seconds() // 3600)} horas: '
                                              'ya no dice cómo está la red.')
    try:
        datos, descartados = esquema.comprueba(esquema.lee_json(esquema.descomprime(bytes(informe.contenido),
                                                                                   comprimido=esquema.MAXIMO_JSON)),
                                               [s.red for s in configuracion.segmentos_de(sonda)])
    except esquema.EsquemaNoValido as e:
        return deja(EstadoInforme.ERROR, f'No se entiende: {e}')
    try:
        if informe.tipo == TipoInforme.BARRIDO:
            PasadaDeSonda(informe, datos, salida=lineas.append).ejecuta()
        else:
            EscaneoPuertosDeSonda(informe, datos, salida=lineas.append).ejecuta(Ajustes.actuales())
    except Exception as e:  # noqa: BLE001  uno que falla no para los demás: se queda con su error
        log.exception('Sonda %s: no se ha podido apuntar el informe %s', sonda.nombre, informe.pk)
        return deja(EstadoInforme.ERROR, f'{type(e).__name__}: {e}'.splitlines()[0][:500], descartados)
    return deja(EstadoInforme.APLICADO, '', descartados)


def apunta_pendientes(salida=print, ahora=None, maximo=POR_VUELTA):
    """Los pendientes, de uno en uno y por orden de llegada (los de cada sonda, en el suyo). Cuántos ha apuntado."""
    from .models import EstadoInforme, ReporteSonda
    hechos = 0
    for informe in (ReporteSonda.objects.filter(estado=EstadoInforme.PENDIENTE).select_related('sonda')
                    .order_by('recibido', 'pk')[:maximo]):
        estado = apunta(informe, ahora)
        hechos += 1
        salida(f'Informe {informe.pk} ({informe.get_tipo_display().lower()} de la sonda {informe.sonda.nombre}): '
               f'{EstadoInforme(estado).label.lower()}')
    return hechos
