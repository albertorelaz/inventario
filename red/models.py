"""
Red: VRF, segmentos, rangos y direcciones IP, con los tipos de red de PostgreSQL.

- "Qué IPs caen en un segmento" no se guarda: lo calcula PostgreSQL con sus operadores de red (relación derivada
  del diagrama ER). Una IP pertenece al segmento más pequeño que la contiene, en su mismo VRF.
- Dos IPs iguales en el mismo VRF, dos segmentos iguales o dos rangos que se solapan los rechaza la propia base
  de datos (índice único y restricción de exclusión), vengan de la web, de un script o del escáner.
"""
import ipaddress
from datetime import timedelta

from django.contrib.postgres.constraints import ExclusionConstraint
from django.contrib.postgres.fields import RangeOperators
from django.contrib.postgres.indexes import GistIndex
from django.core.exceptions import ValidationError
from django.core.validators import MaxValueValidator, MinValueValidator
from django.db import models
from django.db.models import F, Func, IntegerField, Value
from django.db.models.functions import Cast, Coalesce
from django.db.models.query import ModelIterable
from django.urls import reverse
from django.utils import timezone
from django.utils.html import format_html

from escaner import servicios
from nucleo.campos import CidrField, InetField, MacField
from nucleo.historial import seguir
from nucleo.models import Base

# la ayuda de las páginas de IPs y segmentos (panel de la derecha): qué es cada estado y cada actividad
AYUDA_IPS = {'clave': 'ips', 'titulo': 'Estados y actividad de las IPs', 'plantilla': 'red/inc/ayuda_ips.html'}

# El escáner, la escucha de ARP y el escaneo de puertos solo recorren la tabla global (sin VRF), y lo que guardan
# (histórico, avisos, conflictos) lleva la dirección sin su VRF: lo de 10.0.0.5 es de la 10.0.0.5 global. Lo que tiene
# VRF no lo lee: sus pestañas del escáner van a 0 y dicen esto.
SOLO_GLOBAL = 'El escáner solo ve la tabla global'
SIN_ESCANEAR_VRF = 'Sin escanear (el escáner solo ve la tabla global)'
_SIN_LEER = object()        # la máquina que tenía guardada una IP, cuando no se ha leído de la base


def actividades(plazos=None):
    """actividad -> (símbolo, color, explicación), con los días de Ajustes (escaner/parametros.py). Se calcula con la
    última respuesta, no se guarda."""
    from escaner.parametros import Plazos
    p = plazos or Plazos()
    ultimos = 'en el último día' if p.dias_ip_reciente == 1 else f'en los últimos {p.texto_reciente}'
    return {
        'reciente': ('●', 'green', f'Ha respondido {ultimos}'),
        'dudosa': ('◐', 'yellow', f'Respondió por última vez hace entre {p.dias_ip_reciente} y {p.texto_candidata}'),
        'inactiva': ('○', 'secondary', f'No responde desde hace más de {p.texto_candidata}, o nunca ha respondido'),
    }


def _vrf_o_cero():
    """El VRF de la fila, o 0 si es la tabla global: así "mismo VRF" también vale para las que no tienen."""
    return Coalesce(F('vrf'), Value(0), output_field=models.BigIntegerField())


def _host(campo):
    """La dirección sin máscara (10.20.0.5/23 -> 10.20.0.5) como inet."""
    return Cast(Func(F(campo), function='host', output_field=models.TextField()), output_field=InetField())


def _masklen(campo):
    return Func(F(campo), function='masklen', output_field=IntegerField())


def _es_ip(valor):
    """En clean() la dirección puede venir vacía ('') o sin convertir ('abc') si su campo no es válido: eso ya lo dice
    el error del campo, y clean() no debe fallar por ello."""
    return isinstance(valor, (ipaddress.IPv4Interface, ipaddress.IPv6Interface))


class ConCalculados(models.QuerySet):
    """El queryset de los segmentos y los rangos. Con calculados(), al leerse deja calculado de una vez, para todas
    sus filas, lo que cada una calcularía por su cuenta con sus consultas (el modelo dice cómo, en precalcula(filas)):
    las columnas de solo exportación (para_exportar). Sin él, o con iterator(), cada fila lo calcula al pedirlo."""
    _calculados = False

    def calculados(self):
        copia = self._chain()
        copia._calculados = True
        return copia

    def _clone(self):
        copia = super()._clone()
        copia._calculados = self._calculados
        return copia

    def _fetch_all(self):
        leidas = self._result_cache is not None
        super()._fetch_all()
        if not leidas and self._calculados and self._iterable_class is ModelIterable:
            self.model.precalcula(self._result_cache)


@seguir()
class VRF(Base):
    nombre = models.CharField('nombre', max_length=100, unique=True)
    rd = models.CharField('RD', max_length=21, unique=True, null=True, blank=True,
                          help_text='Route distinguisher (opcional), por ejemplo 65000:1.')
    descripcion = models.CharField('descripción', max_length=200, blank=True)

    URL = 'vrfs'
    ICONO = 'ti-route'

    class Meta:
        ordering = ['nombre']
        verbose_name = 'VRF'
        verbose_name_plural = 'VRF'

    def __str__(self):
        return self.nombre


class EstadoSegmento(models.TextChoices):
    ACTIVO = 'activo', 'Activo'
    RESERVADO = 'reservado', 'Reservado'
    OBSOLETO = 'obsoleto', 'Obsoleto'


class UsoRango(models.TextChoices):
    DHCP = 'dhcp', 'DHCP dinámico'
    RESERVADO = 'reservado', 'Reservado'


@seguir()
class Segmento(Base):
    red = CidrField('red')
    vrf = models.ForeignKey(VRF, models.PROTECT, null=True, blank=True, related_name='segmentos', verbose_name='VRF')
    estado = models.CharField('estado', max_length=20, choices=EstadoSegmento.choices, default=EstadoSegmento.ACTIVO)
    descripcion = models.CharField('descripción', max_length=200, blank=True)
    puerta_enlace = InetField('puerta de enlace', null=True, blank=True,
                              help_text='La IP del router del segmento; tiene que estar dentro de la red.')
    vlan = models.PositiveSmallIntegerField('VLAN', null=True, blank=True,
                                            validators=[MinValueValidator(1), MaxValueValidator(4094)])
    escanear = models.BooleanField('escanear', default=False,
                                   help_text='Si el escáner lo recorre. Cómo (ARP o ping y puertos) lo averigua solo. '
                                             'Sin escanear, las libres no están comprobadas.')
    sede = models.ForeignKey('ubicaciones.Sede', models.SET_NULL, null=True, blank=True, related_name='segmentos',
                             verbose_name='sede')
    en_menu = models.BooleanField('en el menú', default=True,
                                  help_text='Sale en el menú, bajo «Segmentos» (con cientos de segmentos, solo los que se usan).')
    etiquetas = models.ManyToManyField('nucleo.Etiqueta', blank=True, related_name='segmentos', verbose_name='etiquetas')

    objects = ConCalculados.as_manager()

    URL = 'segmentos'
    AYUDA = AYUDA_IPS
    COPIABLE = True
    CLAVE_NATURAL = ('red', 'vrf')     # importar: la restricción única es por expresión (VRF vacía = global)
    ICONO = 'ti-sitemap'
    COLORES_ESTADO = {'activo': 'green', 'reservado': 'purple', 'obsoleto': 'red'}
    RELACIONADOS = ('vrf', 'sede')
    # lo que pone una celda vacía al importar, si no es el valor por defecto del campo (lo calcula la regla de
    # la hoja, con los segmentos de la base y los del fichero)
    VACIAS = {'en_menu': 'Sí, o No si contiene otros segmentos (de la base o del mismo fichero)'}
    # al exportar, además de las columnas de su plantilla (la importación no las lee): se calculan
    SOLO_EXPORTACION = [('Contenedor', 'es_contenedor'), ('Ocupación (%)', 'ocupacion_pct'),
                        ('Método de escaneo', 'metodo_escaneo')]

    class Meta:
        ordering = ['red']
        verbose_name = 'segmento'
        verbose_name_plural = 'segmentos'
        constraints = [
            models.UniqueConstraint(F('red'), _vrf_o_cero(), name='segmento_unico_por_vrf',
                                    violation_error_message='Ese segmento ya existe en ese VRF.'),
        ]
        indexes = [GistIndex(fields=['red'], opclasses=['inet_ops'], name='segmento_red_gist')]

    def __str__(self):
        return str(self.red) if self.red is not None else ''

    def clave_menu(self):
        """Su sitio en la lista de segmentos del menú (lo marcan su ficha, sus pestañas y sus IPs)."""
        return f'red.segmento.{self.pk}'

    def ips(self):
        """IPs que caen en este segmento (en su VRF). Incluye las de sus subsegmentos."""
        return DireccionIP.objects.filter(direccion__en_red=self.red, vrf_id=self.vrf_id)

    def rangos(self):
        return Rango.objects.filter(inicio__en_red=self.red, vrf_id=self.vrf_id)

    def padre(self):
        return (Segmento.objects.filter(red__contiene_estricto=self.red, vrf_id=self.vrf_id)
                .annotate(largo=_masklen('red')).order_by('-largo').first())

    def subsegmentos(self):
        return Segmento.objects.filter(red__dentro_de_estricto=self.red, vrf_id=self.vrf_id).select_related('vrf')

    @property
    def es_contenedor(self):
        """Contiene otros segmentos (un /16 que agrupa los /24): no cuenta en la ocupación ni se escanea él mismo."""
        if not hasattr(self, '_es_contenedor'):
            self._es_contenedor = self.red is not None and self.subsegmentos().exists()
        return self._es_contenedor

    @property
    def escaneado(self):
        """Lo recorre el escáner: marcado «Escanear» y de la tabla global (con VRF, aunque esté marcado, no)."""
        return self.escanear and self.vrf_id is None

    @property
    def metodo_escaneo(self):
        """Cómo lo escanea el escáner (lo averigua solo en cada pasada): «ARP y ping», «Ping y puertos»..."""
        if 'estado_escaner' in self._state.fields_cache:      # leído con select_related (para_exportar)
            from .ocupacion import metodo_escaneo
            return metodo_escaneo(self)
        if not self.escanear:
            return 'Sin escanear'
        if self.vrf_id is not None:
            return SIN_ESCANEAR_VRF
        if self.es_contenedor:
            return 'Sus subsegmentos'
        from escaner.models import EstadoSegmento as EstadoEscaner
        metodo = EstadoEscaner.objects.filter(segmento=self).values_list('metodo', flat=True).first()
        return {'arp': 'ARP y ping', 'ping': 'Ping y puertos'}.get(metodo, 'Pendiente de la primera pasada')

    @property
    def ocupacion_pct(self):
        """% de sus direcciones en uso (la columna «Ocupación (%)» de la exportación). Vacío en un contenedor, que no
        cuenta en la ocupación (la lista tampoco le pone barra)."""
        if not hasattr(self, '_ocupacion_pct'):
            from .ocupacion import resumen
            self._ocupacion_pct = None if self.red is None or self.es_contenedor else resumen(self)['pct_ocupado']
        return self._ocupacion_pct

    @classmethod
    def para_exportar(cls, objetos):
        """Lo que leen las columnas de SOLO_EXPORTACION, para todas las filas a la vez: el estado del escáner de cada
        uno y, al leerse, si es contenedor y su ocupación (precalcula)."""
        return objetos.select_related('estado_escaner').calculados()

    @classmethod
    def precalcula(cls, segmentos):
        """Contenedor y ocupación de todos a la vez: una consulta para los contenedores y dos para las ocupaciones
        (sus IPs y sus rangos), en vez de tres por segmento."""
        from . import ocupacion
        ocupacion.marca_contenedores(segmentos)
        resumenes = ocupacion.resumenes([s for s in segmentos if not s.es_contenedor])
        for s in segmentos:
            s._ocupacion_pct = resumenes[s.pk]['pct_ocupado'] if s.pk in resumenes else None

    def router(self):
        """La máquina dueña de la IP de su puerta de enlace: la de la IP registrada con esa dirección en su mismo VRF
        (None si no tiene puerta de enlace, si esa IP no está registrada o si no tiene máquina)."""
        if not _es_ip(self.puerta_enlace):
            return None
        ip = (DireccionIP.objects.filter(direccion__host_es=str(self.puerta_enlace.ip), vrf_id=self.vrf_id)
              .select_related('maquina').first())
        return ip.maquina if ip else None

    def clean(self):
        if _es_ip(self.puerta_enlace) and isinstance(self.red, (ipaddress.IPv4Network, ipaddress.IPv6Network)):
            if self.puerta_enlace.ip not in self.red:
                raise ValidationError({'puerta_enlace': f'La puerta de enlace tiene que estar dentro de {self.red}.'})
            # se guarda con la máscara del segmento
            self.puerta_enlace = ipaddress.ip_interface(f'{self.puerta_enlace.ip}/{self.red.prefixlen}')

    def pestanas_extra(self):
        from escaner.models import Aviso

        from .general import de_la_red
        # los cuenta la base de datos (va en todas las pestañas del segmento: leer todos los abiertos sería cada vez);
        # con VRF no hay (los de sus direcciones son de la tabla global)
        avisos = de_la_red(Aviso.objects.filter(revisado__isnull=True), self.red).count() if self.vrf_id is None else 0
        return [
            ('ocupacion', 'Ocupación', reverse('red:segmento_ocupacion', args=[self.pk]), None),
            ('ips', 'Direcciones IP', reverse('red:segmento_ips', args=[self.pk]), self.ips().count()),
            ('avisos', 'Avisos', reverse('escaner:segmento_avisos', args=[self.pk]), avisos),
            ('conflictos', 'Conflictos de IP', reverse('escaner:segmento_conflictos', args=[self.pk]),
             self.ips().filter(estado='conflicto').count()),
            ('cambios', 'Cambios del escáner', reverse('escaner:segmento_cambios', args=[self.pk]), None),
        ]


@seguir()
class Rango(Base):
    inicio = InetField('primera dirección')
    fin = InetField('última dirección')
    vrf = models.ForeignKey(VRF, models.PROTECT, null=True, blank=True, related_name='rangos', verbose_name='VRF')
    uso = models.CharField('uso', max_length=10, choices=UsoRango.choices,
                           help_text='DHCP dinámico: lo reparte el servidor DHCP (sus IPs salen como «Rango DHCP»). '
                                     'Reservado: apartadas para algo; nunca se proponen como libres.')
    servidor_dhcp = models.ForeignKey('maquinas.Maquina', models.SET_NULL, null=True, blank=True,
                                      related_name='rangos_dhcp', verbose_name='servidor DHCP',
                                      help_text='El router, cortafuegos o servidor que reparte este rango.')
    descripcion = models.CharField('descripción', max_length=200, blank=True)

    objects = ConCalculados.as_manager()

    URL = 'rangos'
    CLAVE_NATURAL = ('inicio', 'vrf')  # importar: un rango que empieza en la misma dirección ya está
    ICONO = 'ti-arrows-horizontal'
    COLORES_ESTADO = {'dhcp': 'blue', 'reservado': 'purple'}
    RELACIONADOS = ('vrf', 'servidor_dhcp')
    RELACIONADO_COMO = {'servidor_dhcp': 'servidor DHCP'}
    # al exportar, además de las columnas de su plantilla (la importación no las lee): se calculan
    SOLO_EXPORTACION = [('Direcciones', 'tamano'), ('Segmento', 'segmento'), ('Ocupación (%)', 'ocupacion')]

    class Meta:
        ordering = ['inicio']
        verbose_name = 'rango de IPs'
        verbose_name_plural = 'rangos de IPs'
        constraints = [
            ExclusionConstraint(
                name='rango_sin_solapes_por_vrf',
                expressions=[
                    (_vrf_o_cero(), RangeOperators.EQUAL),
                    (Func(_host('inicio'), _host('fin'), Value('[]'), function='inetrange',
                          output_field=models.TextField()), RangeOperators.OVERLAPS),
                ],
                violation_error_message='Se solapa con otro rango del mismo VRF.',
            ),
        ]

    def __str__(self):
        if not (_es_ip(self.inicio) and _es_ip(self.fin)):
            return ''
        return f'{self.inicio.ip} – {self.fin.ip}'

    @property
    def tamano(self):
        return int(self.fin.ip) - int(self.inicio.ip) + 1

    def contiene(self, ip):
        return int(self.inicio.ip) <= int(ipaddress.ip_address(ip)) <= int(self.fin.ip)

    def color_estado(self):
        return self.COLORES_ESTADO.get(self.uso, 'secondary')

    @classmethod
    def para_exportar(cls, objetos):
        """Lo que leen las columnas de SOLO_EXPORTACION: al leerse, el segmento y la ocupación de todos a la vez
        (precalcula)."""
        return objetos.calculados()

    @classmethod
    def precalcula(cls, rangos):
        """El segmento y la ocupación de todos a la vez (ocupacion.de_rangos: tres consultas para todos)."""
        from .ocupacion import de_rangos
        calculados = de_rangos(rangos)
        for r in rangos:
            r._segmento, r._ocupacion = calculados.get(r.pk, (None, 0))

    def segmento(self):
        """El segmento más pequeño de su VRF que contiene el rango entero (None si no hay)."""
        if hasattr(self, '_segmento'):
            return self._segmento
        if not (_es_ip(self.inicio) and _es_ip(self.fin)):
            return None
        return (Segmento.objects.filter(red__contiene=str(self.inicio.ip), vrf_id=self.vrf_id)
                .filter(red__contiene=str(self.fin.ip))
                .annotate(largo=_masklen('red')).order_by('-largo').first())

    def ocupacion(self, ahora=None):
        """% de sus direcciones en uso: registradas (salvo candidatas a liberar) o que han respondido en los días de
        IP reciente de Ajustes (lo que reparte un DHCP no suele estar registrado; con VRF, solo las registradas: el
        escáner solo ve la tabla global)."""
        from escaner.models import Avistamiento
        from escaner.parametros import Plazos
        if ahora is None and hasattr(self, '_ocupacion'):
            return self._ocupacion
        ahora = ahora or timezone.now()
        a, b = int(self.inicio.ip), int(self.fin.ip)

        def dentro(texto):
            return a <= int(ipaddress.ip_address(texto)) <= b

        segmento = self.segmento()
        usadas = set()
        if segmento is not None:
            usadas = {str(d.ip) for d in segmento.ips().exclude(estado='candidata').values_list('direccion', flat=True)
                      if dentro(str(d.ip))}
        if self.vrf_id is None:
            recientes = (Avistamiento.objects.filter(hasta__gte=ahora - Plazos().reciente, ip__gte=str(self.inicio.ip),
                                                     ip__lte=str(self.fin.ip)).values_list('ip', flat=True))
            usadas |= {ip for ip in recientes.distinct() if dentro(ip)}
        return round(100 * len(usadas) / self.tamano) if self.tamano else 0

    def clean(self):
        if not (_es_ip(self.inicio) and _es_ip(self.fin)):
            return
        if self.inicio.version != self.fin.version:
            # en su campo: así la restricción de que no se solapen (que construye el rango en la base) no se comprueba,
            # y la base no falla con un rango de una IPv6 a una IPv4
            raise ValidationError({'fin': 'El principio y el final tienen que ser de la misma versión (IPv4 o IPv6).'})
        if self.fin.ip < self.inicio.ip:
            raise ValidationError({'fin': 'La última dirección es anterior a la primera.'})
        del_inicio = (Segmento.objects.filter(red__contiene=str(self.inicio.ip), vrf_id=self.vrf_id)
                      .annotate(largo=_masklen('red')).order_by('-largo').first())
        if del_inicio is None:
            raise ValidationError('El rango no está dentro de ningún segmento: da de alta antes su segmento.')
        if self.fin.ip not in del_inicio.red:
            raise ValidationError(f'El rango cruza dos segmentos: empieza en {del_inicio.red} y acaba fuera de él.')
        # tampoco puede tocar ni abarcar un subsegmento de ese segmento (casi siempre es una errata, y su
        # ocupación no tendría un segmento claro). Se nombra el de fuera (el de máscara más corta) que pisa
        a, b = int(self.inicio.ip), int(self.fin.ip)
        pisados = [red for red in Segmento.objects.filter(red__dentro_de_estricto=str(del_inicio.red),
                                                          vrf_id=self.vrf_id).values_list('red', flat=True)
                   if int(red.network_address) <= b and int(red.broadcast_address) >= a]
        if pisados:
            pisa = min(pisados, key=lambda red: (red.prefixlen, int(red.network_address)))
            raise ValidationError(f'El rango pisa el segmento {pisa}: escríbelo dentro de él o fuera.')


class EstadoIP(models.TextChoices):
    ASIGNADA = 'asignada', 'Asignada'
    REVISAR = 'revisar', 'Revisar'
    CANDIDATA = 'candidata', 'Candidata a liberar'
    RESERVADA = 'reservada', 'Reservada'
    DHCP = 'dhcp', 'Rango DHCP'
    CONFLICTO = 'conflicto', 'Conflicto de IP'


class VistoPor(models.TextChoices):
    ARP = 'arp', 'ARP'
    ESCUCHA = 'escucha', 'Escucha ARP'
    PING = 'ping', 'Ping'
    PUERTOS = 'puertos', 'Puertos TCP'


@seguir('ultima_respuesta', 'visto_por', 'mac_vista')
class DireccionIP(Base):
    direccion = InetField('dirección', help_text='Con o sin máscara: si no la pones, se toma la de su segmento.')
    vrf = models.ForeignKey(VRF, models.PROTECT, null=True, blank=True, related_name='ips', verbose_name='VRF')
    estado = models.CharField('estado', max_length=20, choices=EstadoIP.choices, default=EstadoIP.ASIGNADA)
    maquina = models.ForeignKey('maquinas.Maquina', models.SET_NULL, null=True, blank=True, related_name='ips',
                                verbose_name='máquina')
    nombre_dns = models.CharField('nombre DNS', max_length=255, blank=True)
    descripcion = models.CharField('descripción', max_length=200, blank=True)
    reserva_nombre = models.CharField('reserva DHCP: nombre', max_length=200, blank=True,
                                      help_text='El nombre de la reserva en el servidor DHCP.')
    reserva_mac = MacField('reserva DHCP: MAC', null=True, blank=True, help_text='La MAC de la reserva.')
    # los rellena el escáner; no cuentan como cambio en el historial
    ultima_respuesta = models.DateTimeField('última respuesta', null=True, blank=True)
    visto_por = models.CharField('visto por', max_length=10, choices=VistoPor.choices, blank=True)
    mac_vista = MacField('MAC vista', null=True, blank=True)
    etiquetas = models.ManyToManyField('nucleo.Etiqueta', blank=True, related_name='ips', verbose_name='etiquetas')

    URL = 'ips'
    AYUDA = AYUDA_IPS
    ICONO = 'ti-point'
    COPIABLE = True
    COLORES_ESTADO = {'asignada': 'azure', 'revisar': 'yellow', 'candidata': 'orange', 'reservada': 'purple',
                      'dhcp': 'blue', 'conflicto': 'red'}
    RELACIONADOS = ('vrf', 'maquina')
    # al exportar, además de las columnas de su plantilla (la importación no las lee): la MAC que respondió la última
    # vez (la pone el escáner) y los fabricantes de las MACs, por sus primeros dígitos (nucleo/fabricantes.py)
    SOLO_EXPORTACION = [('MAC vista', 'mac_vista_texto'), ('Fabricante de la MAC vista', 'fabricante_vista'),
                        ('Fabricante de la MAC de la reserva', 'fabricante_reserva')]

    class Meta:
        ordering = ['direccion']
        verbose_name = 'dirección IP'
        verbose_name_plural = 'direcciones IP'
        constraints = [
            models.UniqueConstraint(Func(F('direccion'), function='host', output_field=models.TextField()),
                                    _vrf_o_cero(), name='ip_unica_por_vrf',
                                    violation_error_message='Esa dirección IP ya está registrada en ese VRF.'),
        ]
        indexes = [GistIndex(fields=['direccion'], opclasses=['inet_ops'], name='ip_direccion_gist')]

    def __str__(self):
        return str(self.direccion.ip) if _es_ip(self.direccion) else ''

    @property
    def actividad(self):
        """● reciente, ◐ dudosa u ○ inactiva, con los días de Ajustes (actividades() dice qué es cada una)."""
        from escaner.parametros import dias_candidata, dias_ip_reciente
        if not self.ultima_respuesta:
            return 'inactiva'
        dias = (timezone.now() - self.ultima_respuesta) / timedelta(days=1)
        if dias < dias_ip_reciente():
            return 'reciente'
        return 'dudosa' if dias <= dias_candidata() else 'inactiva'

    def clave_menu(self):
        """En el menú se marca su segmento."""
        segmento = self.segmento()
        return segmento.clave_menu() if segmento else None

    def segmento(self):
        """El segmento más pequeño de su VRF que la contiene."""
        if not _es_ip(self.direccion):
            return None
        return (Segmento.objects.filter(red__contiene=str(self.direccion.ip), vrf_id=self.vrf_id)
                .annotate(largo=_masklen('red')).order_by('-largo').first())

    def pestanas_extra(self):
        from escaner.models import Aviso, Avistamiento
        ip = str(self.direccion.ip)
        global_ = self.vrf_id is None       # con VRF, lo que hay de su dirección es de la global: 0
        return [
            ('historico', 'Histórico', reverse('escaner:ip_historico', args=[self.pk]),
             Avistamiento.objects.filter(ip=ip).count() if global_ else 0),
            ('avisos', 'Avisos', reverse('escaner:ip_avisos', args=[self.pk]),
             Aviso.objects.filter(ip=ip, revisado__isnull=True).count() if global_ else 0),
            ('puertos', 'Puertos abiertos', reverse('red:direccionip_puertos', args=[self.pk]),
             self.puertos_abiertos.exclude(estado='cerrado').count()),
        ]

    def macs_esperadas(self):
        """MACs con las que debería responder: las de su máquina."""
        return self.maquina.direcciones_mac() if self.maquina_id else set()

    @property
    def mac_vista_texto(self):
        return str(self.mac_vista).upper() if self.mac_vista else ''

    @property
    def fabricante_vista(self):
        from nucleo.fabricantes import fabricante
        return fabricante(self.mac_vista)

    @property
    def fabricante_reserva(self):
        from nucleo.fabricantes import fabricante
        return fabricante(self.reserva_mac)

    @property
    def reserva_dhcp(self):
        """La reserva en una línea: «IMPRESORA-01 · 02:aa:bb:cc:dd:99»."""
        return ' · '.join(str(x) for x in (self.reserva_nombre, self.reserva_mac) if x)

    @classmethod
    def from_db(cls, db, field_names, values):
        o = super().from_db(db, field_names, values)
        if 'maquina_id' in o.__dict__:
            o._maquina_guardada = o.maquina_id      # para saber al guardar si cambia de máquina
        return o

    def save(self, *args, **kwargs):
        """Al cambiar de máquina (desde su formulario, la importación, el escáner o la administración), la máquina de
        la que sale deja de tenerla de IP principal. Los update() y bulk_update() no pasan por aquí:
        nadie cambia así la máquina de una IP."""
        campos = kwargs.get('update_fields')
        # sin leer (diferida) no ha podido cambiar; con update_fields, solo si se guarda
        guarda_maquina = 'maquina_id' in self.__dict__ and (campos is None or bool({'maquina', 'maquina_id'} & set(campos)))
        mueve = (guarda_maquina and self.pk is not None
                 and getattr(self, '_maquina_guardada', _SIN_LEER) != self.maquina_id)
        super().save(*args, **kwargs)
        if mueve:
            from maquinas.models import Maquina
            otras = Maquina.objects.filter(ip_principal=self.pk)
            if self.maquina_id:
                otras = otras.exclude(pk=self.maquina_id)
            otras.update(ip_principal=None, modificado=timezone.now())
        if guarda_maquina:
            self._maquina_guardada = self.maquina_id

    def clean(self):
        # sin máscara (o /32 en IPv4) -> la del segmento más pequeño que la contiene y no es contenedor
        if _es_ip(self.direccion) and self.direccion.network.prefixlen == self.direccion.max_prefixlen:
            segmento = next((s for s in Segmento.objects.filter(red__contiene=str(self.direccion.ip), vrf_id=self.vrf_id)
                             .annotate(largo=_masklen('red')).order_by('-largo') if not s.es_contenedor), None)
            if segmento is not None and segmento.red.prefixlen < self.direccion.max_prefixlen:
                self.direccion = ipaddress.ip_interface(f'{self.direccion.ip}/{segmento.red.prefixlen}')


class EstadoPuerto(models.TextChoices):
    NUEVO = 'nuevo', 'Nuevo'
    CONFIRMADO = 'confirmado', 'Confirmado'
    CERRADO = 'cerrado', 'Cerrado'


class Protocolo(models.TextChoices):
    TCP = 'tcp', 'TCP'
    UDP = 'udp', 'UDP'


# los riesgos que puede apuntar la identificación de servicios (escaner/servicios.py, un módulo sin Django)
RIESGOS = [(codigo, titulo) for codigo, (titulo, _) in servicios.RIESGOS.items()]


@seguir('ultima', 'identificado')
class PuertoAbierto(Base):
    """
    Los puertos que el escaneo de puertos encuentra abiertos en cada IP, con cuándo los vio por primera y por última
    vez. Nadie los escribe (los rellena el escáner, o un CSV de escaneo): una persona solo dice qué hay en cada uno
    y confirma los nuevos, que dan un aviso hasta entonces.

    Lo que dice el propio puerto al saludarle (la identificación de servicios: escaner/identificacion.py) va aparte:
    el servicio que se ha reconocido, el programa y su versión, lo que ha contestado, si habla TLS o HTTP y, si lo que
    hay es peligroso tenerlo abierto (Redis sin contraseña, AJP...), su riesgo, que da un aviso «Servicio expuesto». Lo
    escribe solo el escáner; la fecha de la última identificación no cuenta como cambio en el historial.
    """
    ip = models.ForeignKey(DireccionIP, models.CASCADE, related_name='puertos_abiertos', verbose_name='dirección IP')
    puerto = models.PositiveIntegerField('puerto', validators=[MinValueValidator(1), MaxValueValidator(65535)])
    protocolo = models.CharField('protocolo', max_length=3, choices=Protocolo.choices, default=Protocolo.TCP)
    servicio = models.CharField('servicio', max_length=60, blank=True,
                                help_text='Lo que suele haber en ese puerto (ssh, https, rdp...).')
    estado = models.CharField('estado', max_length=10, choices=EstadoPuerto.choices, default=EstadoPuerto.NUEVO,
                              help_text='Nuevo: el escáner lo acaba de ver y da un aviso hasta que alguien lo confirma. '
                                        'Cerrado: dejó de verse.')
    descripcion = models.CharField('descripción', max_length=200, blank=True,
                                   help_text='Qué hay en ese puerto (por ejemplo, «app1 de Tomcat»).')
    aplicacion = models.ForeignKey('aplicaciones.Aplicacion', models.SET_NULL, null=True, blank=True,
                                   related_name='puertos_abiertos', verbose_name='aplicación')
    primera = models.DateTimeField('primera vez visto', default=timezone.now)
    ultima = models.DateTimeField('última vez visto', default=timezone.now)
    # la identificación de servicios (escaner/identificacion.py): solo la escribe el escáner. Con su valor en la base
    # (db_default): el escáner de antes, mientras se migra, sigue dando de alta puertos sin ellos
    servicio_visto = models.CharField('servicio identificado', max_length=60, blank=True, default='', db_default='',
                                      editable=False,
                                      help_text='El que se ha reconocido por cómo saluda el puerto.')
    producto = models.CharField('producto', max_length=100, blank=True, default='', db_default='', editable=False,
                                help_text='El programa que contesta (OpenSSH, Redis, Apache Tomcat...), según su saludo.')
    version = models.CharField('versión', max_length=60, blank=True, default='', db_default='', editable=False,
                               help_text='La que dice el propio programa (puede estar oculta o ser falsa).')
    detalle = models.CharField('lo que contesta', max_length=300, blank=True, default='', db_default='', editable=False,
                               help_text='Lo que dice el puerto al saludarle, limpio y recortado.')
    riesgo = models.CharField('riesgo', max_length=20, blank=True, choices=RIESGOS, default='', db_default='',
                              editable=False,
                              help_text='Si lo que hay es peligroso tenerlo abierto a la red (da un aviso «Servicio '
                                        'expuesto»).')
    tls = models.BooleanField('habla TLS', default=False, db_default=False, editable=False)
    http = models.BooleanField('habla HTTP', default=False, db_default=False, editable=False)
    identificado = models.DateTimeField('identificado', null=True, blank=True, editable=False,
                                        help_text='La última vez que se le preguntó qué es.')

    URL = 'puertos-abiertos'
    ICONO = 'ti-plug'
    COLORES_ESTADO = {'nuevo': 'orange', 'confirmado': 'green', 'cerrado': 'secondary'}
    RELACIONADOS = ('ip', 'ip__maquina', 'aplicacion')
    CLAVE_NATURAL = ('ip', 'puerto', 'protocolo')
    # en el historial se llama como en su ficha (IP y puerto), no por su producto (nucleo.historial.campos_nombre)
    CAMPOS_NOMBRE_HISTORIAL = ()
    # al exportar, además de las columnas de su plantilla (la importación no las lee): la máquina se calcula, las
    # fechas son del escáner y lo identificado lo escribe solo el escáner
    SOLO_EXPORTACION = [('Máquina', 'maquina'), ('Primera vez visto', 'primera'), ('Última vez visto', 'ultima'),
                        ('Servicio identificado', 'servicio_visto'), ('Producto', 'producto'), ('Versión', 'version'),
                        ('Lo que contesta', 'detalle'), ('Riesgo', 'get_riesgo_display'), ('Habla TLS', 'tls'),
                        ('Habla HTTP', 'http'), ('Identificado', 'identificado')]

    @classmethod
    def para_exportar(cls, objetos):
        """Lo que leen las columnas de SOLO_EXPORTACION, para todas las filas a la vez (la máquina de cada IP)."""
        return objetos.select_related('ip__maquina')

    @property
    def maquina(self):
        """La de su IP (se calcula: no se guarda en el puerto)."""
        return self.ip.maquina if self.ip_id else None

    class Meta:
        ordering = ['ip__direccion', 'puerto']
        verbose_name = 'puerto abierto'
        verbose_name_plural = 'puertos abiertos'
        constraints = [models.UniqueConstraint(fields=['ip', 'puerto', 'protocolo'], name='puerto_abierto_unico',
                                               violation_error_message='Ese puerto ya está apuntado en esa IP.')]

    def __str__(self):
        return f'{self.ip} {self.puerto}/{self.protocolo}'

    def clave_menu(self):
        return self.ip.clave_menu() if self.ip_id else None

    # lo que viene de la red se enseña como texto, partido donde haga falta (puede ser largo y sin espacios)
    def _texto_de_la_red(self, texto):
        return format_html('<span class="text-break">{}</span>', texto)

    def html_detalle(self):
        return self._texto_de_la_red(self.detalle)

    def html_producto(self):
        return self._texto_de_la_red(self.producto)

    def html_version(self):
        return self._texto_de_la_red(self.version)

    def html_riesgo(self):
        """El riesgo en rojo, con lo que pasa y qué hacer."""
        return format_html('<span class="badge bg-red-lt">{}</span> <span class="text-secondary">{}</span>',
                           self.get_riesgo_display(), servicios.explicacion_riesgo(self.riesgo))

    def save(self, *args, **kwargs):
        super().save(*args, **kwargs)
        if self.estado == EstadoPuerto.NUEVO or self.ip.vrf_id is not None:
            return
        # confirmado o cerrado: su aviso de «puerto nuevo» ya está visto (solo los hay en la tabla global: el de la
        # misma dirección en un VRF sería el de la global); cerrado, tampoco está expuesto: su aviso de «servicio
        # expuesto» (escaner/identificacion.py) y el de «cifrado débil» (escaner/webs.py), revisados
        from escaner.models import Aviso
        tipos = ['P', 'S', 'C'] if self.estado == EstadoPuerto.CERRADO else ['P']
        Aviso.objects.filter(tipo__in=tipos, ip=str(self.ip.direccion.ip), revisado__isnull=True,
                             texto__startswith=f'Puerto {self.puerto}/{self.protocolo} ').update(revisado=timezone.now())
