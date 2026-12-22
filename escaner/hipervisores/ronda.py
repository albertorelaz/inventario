"""
La lectura periódica de los clústeres por la API de su hipervisor, en la misma ronda que la lectura SNMP (manage.py
lee_snmp, con su candado y cada «Minutos entre consultas SNMP» de Ajustes).

- Qué se lee (que_leer()): los clústeres sin retirar con un perfil de acceso de la API de Proxmox VE o de vCenter.
- Con las credenciales del perfil: si no se pueden leer (falta la clave de cifrado del servidor, o se guardaron con
  otra), o el perfil no vale (le falta algo, es de otra plataforma), el clúster se queda con ese error, como aviso de
  configuración, y no se le manda nada.
- Cada clúster se lee en un hilo (CONCURRENTES a la vez), con su plazo (PLAZO): su lectura acaba sola, no se queda
  colgada. Si el plazo no llega para la configuración o el detalle de todas sus virtuales, la ronda siguiente empieza
  por las que nunca se han pedido y luego por las que hace más (LecturaCluster.detalles_pedidos, lectura.en_orden):
  con N por ronda, todas en ceil(total / N) rondas. Lo leído se guarda después, de uno en uno (aplica.aplica: todo o
  nada): si uno falla, se queda con su error y los demás siguen.
- Cada clúster deja su LecturaCluster: la última lectura, el error (o el aviso de configuración, con lo que hay que
  corregir) o, si fue bien, la última buena, cuánto se leyó, sus avisos y sus hosts (con ellos, otro clúster no se
  lleva la máquina de uno que este sigue dando: aplica.py). Al acabar una ronda entera se borran las
  de los clústeres que ya no se leen, y los enlaces (VirtualLeida) de sus virtuales.
- simular: lee y no guarda nada (aplica en una transacción que se deshace): dice lo que cambiaría.
"""
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field, replace

from django.utils import timezone

from ..snmp.ronda import LIMITE, una_linea
from . import aplica, proxmox, vcenter
from .acceso import PERFIL, ErrorHipervisor

CONCURRENTES = 4            # clústeres que se leen a la vez
PLAZO = LIMITE - 10         # el de la lectura de cada clúster (acceso.Acceso.plazo), como el de los cortafuegos
LECTORES = {'proxmox': proxmox.lee, 'vcenter': vcenter.lee}
# lo que hay que corregir en un aviso de configuración (como snmp/ronda.py)
CLAVE_DEL_SERVIDOR = 'pon la clave de cifrado del servidor (INVENTARIO_CLAVE_CIFRADO, en el .env)'
CLAVES_DEL_PERFIL = 'vuelve a escribir las claves del perfil (Editar)'
PLATAFORMA = 'ponle al clúster un perfil de la API de su plataforma, o cambia su plataforma'
MISMO_NOMBRE = ('cambia el nombre de uno de los clústeres del inventario por el que tiene en vCenter, o quítale el '
                'perfil')


def que_leer():
    """Los clústeres que se leen: sin retirar, con un perfil de acceso de la API de un hipervisor."""
    from descubrimiento.models import DE_HIPERVISOR
    from maquinas.models import Cluster, EstadoCluster
    return (Cluster.objects.filter(perfil_de_acceso__tipo__in=list(DE_HIPERVISOR))
            .exclude(estado=EstadoCluster.RETIRADO).select_related('perfil_de_acceso').order_by('nombre'))


def _frase(texto):
    texto = str(texto).strip()
    texto = f'{texto[:1].upper()}{texto[1:]}'
    return texto if texto.endswith(('.', '?', '!')) else f'{texto}.'


@dataclass
class Leido:
    """Un clúster de la ronda: lo que se lee, cómo fue y lo que se guardó (o se guardaría)."""
    cluster: object
    perfil: object
    acceso: object = None           # acceso.Acceso, si se puede leer
    lectura: object = None          # lectura.Lectura, si se ha leído
    resultado: object = None        # aplica.Resultado, si se ha guardado (o simulado)
    error: str = ''
    configuracion: bool = False
    corregir: str = ''
    segundos: float = 0
    simulado: bool = False
    unico: bool = True              # el único clúster sin retirar con su perfil (vcenter.lee: unico)
    pedidos: dict = field(default_factory=dict)     # LecturaCluster.detalles_pedidos (lectura.en_orden)

    @property
    def donde(self):
        return self.acceso.servidor if self.acceso is not None else (self.perfil.servidor if self.perfil else '')

    def texto(self):
        """La línea de la orden: una sola, sin caracteres de control."""
        return una_linea(self._linea())

    def _linea(self):
        cabeza = f'Clúster «{self.cluster}» ({self.donde or "sin servidor"})'
        if self.error:
            corregir = f' Qué corregir: {self.corregir}.' if self.configuracion and self.corregir else ''
            return f'{cabeza}: {self.error}{corregir}'
        lec, r = self.lectura, self.resultado
        version = f'{lec.version}, ' if lec.version else ''
        plantillas = f' (y {lec.plantillas} plantilla{"s" if lec.plantillas != 1 else ""}, que no cuentan)' if \
            lec.plantillas else ''
        partes = [f'{cabeza}, {version}{self.segundos:.1f} s: {len(lec.hosts)} hosts y {len(lec.virtuales)} '
                  f'virtuales leídas{plantillas}.']
        if r is not None:
            partes.append(r.texto(simular=self.simulado))
        partes += [_frase(a) for a in lec.avisos]
        return ' '.join(partes)

    def lineas(self):
        """Lo cambiado (o lo que cambiaría) y los avisos, una línea cada uno."""
        return [una_linea(t) for t in self.resultado.lineas()] if self.resultado is not None else []


def prepara(cluster):
    """El Leido de un clúster, con su acceso o con el error (de configuración) que impide leerlo."""
    from descubrimiento import cifrado
    from descubrimiento.models import PLATAFORMA_DE
    from maquinas.models import Cluster, EstadoCluster
    perfil = cluster.perfil_de_acceso
    leido = Leido(cluster, perfil, configuracion=True)      # lo que falle aquí es de la configuración
    if perfil is None or not perfil.es_hipervisor:
        leido.error, leido.corregir = 'No tiene un perfil de acceso de la API de vCenter o de Proxmox VE.', PERFIL
        return leido
    if cluster.plataforma != PLATAFORMA_DE[perfil.tipo]:
        leido.error = (f'El perfil «{perfil}» es de la {perfil.get_tipo_display()} y el clúster es de '
                       f'{cluster.get_plataforma_display()}.')
        leido.corregir = PLATAFORMA
        return leido
    try:
        acceso = perfil.acceso_hipervisor()
    except (cifrado.SinClave, cifrado.NoSeDescifra):
        leido.error = (cifrado.problema() or perfil.aviso_claves()
                       or 'No se pueden leer las claves del perfil: hay que volver a escribirlas.')
        leido.corregir = CLAVE_DEL_SERVIDOR if cifrado.problema() else CLAVES_DEL_PERFIL
        return leido
    try:
        acceso.comprueba()
    except ErrorHipervisor as e:
        leido.acceso = acceso
        leido.error, leido.corregir = f'El perfil «{perfil}» no vale para leer: {_frase(e)}', e.corregir or PERFIL
        return leido
    otros = list(Cluster.objects.filter(perfil_de_acceso=perfil).exclude(estado=EstadoCluster.RETIRADO)
                 .exclude(pk=cluster.pk).order_by('nombre'))
    clave = vcenter.clave_del_nombre(cluster.nombre)
    iguales = [c for c in otros if vcenter.clave_del_nombre(c.nombre) == clave]
    if acceso.tipo == 'vcenter' and iguales:
        # los dos leerían el mismo clúster de vCenter y se quitarían sus hosts y sus virtuales en cada ronda: no se lee
        # ninguno (a cada uno le sale este error)
        leido.acceso = acceso
        leido.error = (f'El clúster «{iguales[0]}» lleva el mismo perfil de vCenter y se llama igual sin mirar '
                       'mayúsculas: los dos leerían el mismo clúster de vCenter y se quitarían sus hosts y sus '
                       'virtuales en cada ronda. No se lee ninguno de los dos.')
        leido.corregir = MISMO_NOMBRE
        return leido
    leido.configuracion = False
    leido.acceso = replace(acceso, plazo=float(PLAZO))
    leido.unico = not otros
    leido.pedidos = _pedidos(cluster)
    return leido


def _pedidos(cluster):
    """{Virtual.clave: segundos} de LecturaCluster.detalles_pedidos del clúster (lo que no vale, fuera)."""
    from ..models import LecturaCluster
    guardados = LecturaCluster.objects.filter(cluster=cluster).values_list('detalles_pedidos', flat=True).first()
    if not isinstance(guardados, dict):
        return {}
    return {c: t for c, t in guardados.items() if isinstance(c, str) and isinstance(t, (int, float))}


def _pedidos_ahora(antes, lectura, ahora):
    """Los detalles_pedidos después de una lectura buena: los de antes de las virtuales que siguen, y ahora los que
    se han pedido en esta."""
    siguen = {v.clave for v in lectura.virtuales if v.clave}
    salida = {c: t for c, t in antes.items() if c in siguen}
    segundos = int(ahora.timestamp())
    for clave in lectura.pedidas:
        if clave in siguen:
            salida[clave] = segundos
    return salida


class Ronda:
    """Una ronda de lectura de los clústeres. lector(acceso, cluster, unico=, pedidos=) devuelve una
    lectura.Lectura (el de verdad, el de LECTORES por el tipo del perfil; en las pruebas, uno que devuelve lo que se
    quiera). No es asíncrono: cada clúster va en un hilo."""

    def __init__(self, simular=False, lector=None):
        self.simular = simular
        self.lector = lector

    def _lee(self, leido):
        empieza = time.monotonic()
        lector = self.lector or LECTORES[leido.acceso.tipo]
        try:
            leido.lectura = lector(leido.acceso, leido.cluster.nombre, unico=leido.unico, pedidos=leido.pedidos)
            if leido.acceso.tipo == 'proxmox' and not leido.lectura.hosts:
                raise ErrorHipervisor('no da ningún nodo: ¿tiene el token el rol PVEAuditor en «/»?',
                                      corregir=PERFIL)
        except ErrorHipervisor as e:
            leido.lectura = None
            leido.error = _frase(e)
            leido.corregir = e.corregir
            leido.configuracion = bool(e.corregir)
        except OSError as e:            # la red del servidor no llega (sin ruta, sin red...)
            leido.error = f'No se llega desde el servidor ({e.strerror or e.__class__.__name__}).'
        except Exception as e:  # noqa: BLE001  uno que falla no para los demás (sin el detalle: puede llevar claves)
            leido.error = f'Ha fallado la lectura ({e.__class__.__name__}).'
        leido.segundos = round(time.monotonic() - empieza, 1)

    def _guarda(self, leido, ahora):
        from ..models import LecturaCluster
        if not leido.error:
            try:
                leido.resultado = aplica.aplica(leido.cluster, leido.lectura, ahora)
            except Exception as e:  # noqa: BLE001  uno que falla no para los demás
                leido.error = f'Se ha leído, pero no se ha podido guardar lo leído ({e.__class__.__name__}: {e}).'
        aviso = bool(leido.error) and leido.configuracion
        datos = {'perfil': leido.perfil, 'ultima': ahora, 'error': leido.error, 'segundos': leido.segundos,
                 'configuracion': aviso, 'corregir': (leido.corregir if aviso else '')[:200]}
        if not leido.error:
            lec, r = leido.lectura, leido.resultado
            datos.update(ultima_buena=ahora, version=lec.version[:100], nombre_api=lec.nombre[:200],
                         hosts=len(lec.hosts), hosts_casados=r.hosts_casados, virtuales=len(lec.virtuales),
                         casadas=r.casadas, cambiadas=r.cambiadas, a_la_cola=len(r.a_la_cola),
                         plantillas=lec.plantillas, avisos=[*lec.avisos, *r.avisos],
                         hosts_leidos=[{'nombre': h.nombre[:253], 'ip': h.ip} for h in lec.hosts],
                         detalles_pedidos=_pedidos_ahora(leido.pedidos, lec, ahora))
        LecturaCluster.objects.update_or_create(cluster=leido.cluster, defaults=datos)

    def _simula(self, leido, ahora):
        if leido.error:
            return
        leido.simulado = True
        try:
            leido.resultado = aplica.aplica(leido.cluster, leido.lectura, ahora, simular=True)
        except Exception as e:  # noqa: BLE001  uno que falla no para los demás
            leido.error = f'No se ha podido simular lo que cambiaría ({e.__class__.__name__}: {e}).'

    def ejecuta(self, ahora=None, clusteres=None):
        """Lee y guarda los clústeres (los de que_leer(), si no se dicen). Devuelve [Leido], por nombre. Con los de
        que_leer() enteros, al acabar borra las LecturaCluster (y los enlaces de sus virtuales) de los que ya no se
        leen. Simulando, no guarda nada."""
        from ..models import LecturaCluster, VirtualLeida
        ahora = ahora or timezone.now()
        entera = clusteres is None
        clusteres = list(que_leer() if entera else clusteres)
        leidos = [prepara(c) for c in clusteres]
        por_leer = [x for x in leidos if not x.error]
        if por_leer:
            with ThreadPoolExecutor(max_workers=CONCURRENTES, thread_name_prefix='hipervisor') as hilos:
                list(hilos.map(self._lee, por_leer))
        for leido in leidos:
            if self.simular:
                self._simula(leido, ahora)
            else:
                self._guarda(leido, ahora)
        if entera and not self.simular:
            pks = [c.pk for c in clusteres]
            LecturaCluster.objects.exclude(cluster__in=pks).delete()
            VirtualLeida.objects.exclude(cluster__in=pks).delete()
        return leidos
