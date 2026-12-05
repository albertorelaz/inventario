"""
Tablas del escáner de IPs:
- Avistamiento: histórico. Una fila por cada periodo seguido en que una IP respondió con una MAC, según el
  escáner (en cada pasada) o la escucha pasiva de ARP (continua; también las sondas de quien intenta coger una IP).
- Aviso: cosas que el escáner quiere que alguien mire (se marcan como revisadas a mano). Los de un puerto de switch
  (U, equipo desconocido) y de un enlace (L, LLDP/CDP cambia uno apuntado a mano) los da el SNMP de conexiones. El de
  un equipo que va a la cola de equipos descubiertos apunta a su fila, y se revisa al revisarla.
- ConflictoRevisado: conflictos de IP ya mirados (no vuelven a salir salvo que aparezca otra MAC).
- IPEnConflicto: IPs que el escáner ha puesto en "Conflicto de IP" y el estado al que deben volver.
- EstadoSegmento: cómo le va al escáner en cada segmento (control de calidad y desde cuándo hay cobertura).
- LecturaSNMP: cómo le va a la lectura periódica con cada equipo (escaner/snmp/ronda.py), por SNMP o por la API de un
  cortafuegos: su última lectura, la última buena, su error y cuánto se leyó. Es interna: no se importa ni va en el
  Excel de todo el inventario, y la de una máquina que deja de leerse se borra al acabar la ronda siguiente.
Las IPs van como texto (inet) y no como referencia: el histórico se conserva aunque se borre la IP.
"""
from django.db import models
from django.utils import timezone

from nucleo.campos import CidrField, MacField


class Fuente(models.TextChoices):
    ESCANER = 'escaner', 'Escáner'          # cada cuánto pasa, en Ajustes
    ESCUCHA = 'escucha', 'Escucha pasiva de ARP'


class Avistamiento(models.Model):
    ip = models.GenericIPAddressField('IP', protocol='IPv4', db_index=True)
    mac = MacField('MAC', null=True, blank=True, db_index=True, help_text='Vacía si respondió por ping o puerto.')
    fabricante = models.CharField('fabricante', max_length=100, blank=True)
    fuente = models.CharField('fuente', max_length=10, choices=Fuente.choices, default=Fuente.ESCANER, db_index=True)
    metodo = models.CharField('cómo', max_length=40)
    desde = models.DateTimeField('desde')
    hasta = models.DateTimeField('hasta', db_index=True)
    veces = models.PositiveIntegerField('veces', default=1)

    class Meta:
        ordering = ('-hasta',)
        verbose_name = 'avistamiento'
        verbose_name_plural = 'avistamientos'

    def __str__(self):
        return f'{self.ip} {self.mac or "sin MAC"} {self.desde:%d/%m/%Y %H:%M}–{self.hasta:%d/%m/%Y %H:%M}'

    @property
    def es_sonda(self):
        return self.metodo.startswith('Sonda')


class Aviso(models.Model):
    class Tipo(models.TextChoices):
        A = 'A', 'MAC conocida en otra IP'
        B = 'B', 'IP sin registrar que responde'
        D = 'D', 'Otra MAC o conflicto de IP'
        E = 'E', 'Escáner sin visibilidad'
        P = 'P', 'Puerto nuevo abierto'
        U = 'U', 'Equipo desconocido en un puerto'
        L = 'L', 'Enlace distinto del apuntado (LLDP/CDP)'

    COLORES = {'A': 'yellow', 'B': 'yellow', 'D': 'red', 'E': 'red', 'P': 'orange', 'U': 'yellow', 'L': 'cyan'}

    tipo = models.CharField('tipo', max_length=1, choices=Tipo.choices)
    ip = models.GenericIPAddressField('IP', protocol='IPv4', null=True, blank=True, db_index=True)
    mac = MacField('MAC', null=True, blank=True)
    red = CidrField('red', null=True, blank=True)
    texto = models.TextField('texto')
    creado = models.DateTimeField('creado', default=timezone.now, db_index=True)
    revisado = models.DateTimeField('revisado', null=True, blank=True)
    revisado_por = models.CharField('revisado por', max_length=150, blank=True)
    # la fila de la cola de equipos descubiertos del equipo del aviso (los B y A de lo que el escáner da de alta en
    # Revisar, los U de la tabla de MACs): revisar la fila revisa el aviso (descubrimiento/revision.py)
    equipo_descubierto = models.ForeignKey('descubrimiento.EquipoDescubierto', models.SET_NULL, null=True, blank=True,
                                           related_name='avisos', verbose_name='equipo descubierto')

    class Meta:
        ordering = ('-creado',)
        verbose_name = 'aviso'
        verbose_name_plural = 'avisos'

    def __str__(self):
        return f'{self.tipo} {self.ip or self.red}: {self.texto[:60]}'

    @property
    def color(self):
        return self.COLORES.get(self.tipo, 'secondary')


class ConflictoRevisado(models.Model):
    """Un conflicto de IP que alguien ha mirado: no vuelve a salir mientras no aparezca una MAC nueva."""
    ip = models.GenericIPAddressField('IP', protocol='IPv4', db_index=True)
    macs = models.CharField('MACs', max_length=500, help_text='MACs del conflicto sin separadores, ordenadas y separadas por comas.')
    revisado = models.DateTimeField('revisado', default=timezone.now)
    revisado_por = models.CharField('revisado por', max_length=150, blank=True)

    class Meta:
        ordering = ('-revisado',)
        verbose_name = 'conflicto revisado'
        verbose_name_plural = 'conflictos revisados'

    def __str__(self):
        return f'{self.ip}: {self.macs}'


class IPEnConflicto(models.Model):
    """IP que el escáner ha puesto en "Conflicto de IP": guarda su estado anterior para devolverla a él."""
    ip = models.GenericIPAddressField('IP', protocol='IPv4', unique=True)
    estado_anterior = models.CharField('estado anterior', max_length=20)
    motivo = models.CharField('motivo', max_length=300, blank=True)
    desde = models.DateTimeField('desde', default=timezone.now)

    class Meta:
        ordering = ('-desde',)
        verbose_name = 'IP en conflicto'
        verbose_name_plural = 'IPs en conflicto'

    def __str__(self):
        return f'{self.ip} (antes {self.estado_anterior})'


class EstadoSegmento(models.Model):
    segmento = models.OneToOneField('red.Segmento', models.CASCADE, related_name='estado_escaner', verbose_name='segmento')
    metodo = models.CharField('método', max_length=10, blank=True)
    cobertura_desde = models.DateTimeField('cobertura desde', null=True, blank=True,
                                           help_text='Desde cuándo el escáner ve este segmento sin cortes de más de un día.')
    ultimo_ok = models.DateTimeField('última pasada buena', null=True, blank=True)
    ultimo_intento = models.DateTimeField('última pasada', null=True, blank=True)
    respuestas = models.PositiveIntegerField('respuestas', default=0)
    media = models.FloatField('media de respuestas', default=0)
    nota = models.CharField('nota', max_length=200, blank=True)

    class Meta:
        ordering = ('segmento__red',)
        verbose_name = 'estado del escáner'
        verbose_name_plural = 'estados del escáner'

    def __str__(self):
        return str(self.segmento)


class MetodoLectura(models.TextChoices):
    SNMP = 'snmp', 'SNMP'
    API = 'api', 'API'


class LecturaSNMP(models.Model):
    """El estado de la lectura periódica de un equipo (escaner/snmp/ronda.py), por SNMP o por la API de un cortafuegos
    (metodo). Sin historial: cambia en cada ronda. Los números son lo leído en la última lectura buena."""
    maquina = models.OneToOneField('maquinas.Maquina', models.CASCADE, related_name='lectura_snmp',
                                   verbose_name='equipo')
    perfil = models.ForeignKey('descubrimiento.PerfilAcceso', models.SET_NULL, null=True, blank=True,
                               related_name='lecturas_snmp', verbose_name='perfil de acceso')
    ultima = models.DateTimeField('última lectura', help_text='El último intento, haya ido bien o no.')
    ultima_buena = models.DateTimeField('última buena', null=True, blank=True)
    error = models.TextField('error', blank=True, help_text='Vacío si la última lectura fue bien.')
    # el error es de la configuración (el perfil, sus claves, el certificado del cortafuegos), no de la red: no se
    # arregla solo en la ronda siguiente (snmp/ronda.que_corregir)
    configuracion = models.BooleanField('aviso de configuración', default=False,
                                        help_text='El error es de la configuración, no de la red: hay que corregirla.')
    corregir = models.CharField('qué corregir', max_length=200, blank=True,
                                help_text='En un aviso de configuración, lo que hay que corregir.')
    segundos = models.FloatField('segundos', default=0, help_text='Lo que tardó la última lectura.')
    puertos = models.PositiveIntegerField('puertos', default=0)
    macs = models.PositiveIntegerField('MACs', default=0)
    vecinos = models.PositiveIntegerField('vecinos', default=0)
    arp = models.PositiveIntegerField('ARP', default=0)
    software = models.PositiveIntegerField('software', default=0)
    metodo = models.CharField('cómo', max_length=4, choices=MetodoLectura.choices, default=MetodoLectura.SNMP,
                              help_text='Por SNMP o por la API del cortafuegos (la del tipo de su perfil).')
    # las del propio equipo en la última lectura buena («10.0.10.1/24», o la IP sola si no dice su prefijo): si en una
    # ronda no se puede leer, los segmentos de los que puede ser el router no cambian de puerta de enlace
    # (red/snmp.puertas_de_enlace)
    direcciones = models.JSONField('direcciones propias', default=list, blank=True,
                                   help_text='Las del equipo en la última lectura buena, con su prefijo.')

    NO_SE_IMPORTA = True        # la rellena la lectura SNMP: no va en el Excel de todo el inventario

    class Meta:
        ordering = ('maquina__nombre',)
        verbose_name = 'lectura SNMP'
        verbose_name_plural = 'lecturas SNMP'

    # su estado: bien, error (de la red o del equipo: puede arreglarse solo) o aviso de configuración (hay que
    # corregirla)
    BIEN, ERROR, AVISO = 'bien', 'error', 'aviso'
    ESTADOS = {BIEN: 'Bien', ERROR: 'Error', AVISO: 'Aviso de configuración'}

    def __str__(self):
        return f'{self.maquina}: {self.texto_estado().lower()} {self.ultima:%d/%m/%Y %H:%M}'

    @property
    def estado(self):
        if not self.error:
            return self.BIEN
        return self.AVISO if self.configuracion else self.ERROR

    def texto_estado(self):
        return self.ESTADOS[self.estado]
