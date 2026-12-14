"""
Conexiones: qué está enchufado a qué. Los puertos de red de cada equipo (switch, router, firewall...), las MACs que
ve cada switch en sus puertos y los enlaces (cables) entre equipos. Es lo que necesitará el diagrama de la red. Lo
rellena el SNMP; lo que no tiene SNMP se apunta a mano o por plantilla.

- «Es enlace» de un puerto se calcula: la marca a mano o estar en un enlace cuyos dos extremos son equipos de
  red (conexiones/equipos.py). Un enlace con un hipervisor, un teléfono IP o una impresora no marca el puerto del
  switch: así no se pierde la «Conectada a» del PC que va detrás del teléfono ni la de las virtuales.
- Al borrar un puerto, su enlace se queda sin él y, si así queda igual que otro, se unen; sus MACs vistas se
  quedan sin puerto (conexiones/borrar.py).
"""
from django.core.exceptions import ValidationError
from django.core.validators import MaxValueValidator, MinValueValidator
from django.db import models
from django.db.models import Exists, ExpressionWrapper, F, OuterRef, Q
from django.db.models.functions import Lower
from django.utils import timezone

from nucleo.campos import MacField
from nucleo.historial import seguir
from nucleo.models import Base

from .campos import VLAN_MAXIMA, VLAN_MINIMA, ListaVlanField

# ordenación de PostgreSQL (ICU) que compara los números por su valor: la crea la migración 0001
ORDEN_NATURAL = 'orden_natural'


# los valores son los del lector SNMP (escaner/snmp/lectura.py: Interfaz.estado y Interfaz.modo)
class EstadoPuertoRed(models.TextChoices):
    CONECTADO = 'conectado', 'Conectado'
    DESCONECTADO = 'desconectado', 'Desconectado'
    DESHABILITADO = 'deshabilitado', 'Deshabilitado'


class ModoPuerto(models.TextChoices):
    ACCESO = 'acceso', 'Acceso'
    TRONCAL = 'troncal', 'Troncal'


class PuertosRed(models.QuerySet):
    @staticmethod
    def condicion_es_enlace(camino='', categorias=None):
        """
        Cuándo un puerto es enlace: marcado a mano o en un enlace cuyos dos extremos son equipos de red.
        Deja de serlo al quitar el enlace o al cambiar el cable de sitio (se calcula). camino = el camino hasta el
        puerto desde otra tabla ('puerto__' en las MACs vistas); categorias = las de red, si ya se tienen.
        """
        from .equipos import categorias_de_red
        red = categorias_de_red() if categorias is None else categorias
        puerto = OuterRef(camino[:-2] if camino else 'pk')
        entre_equipos_de_red = Enlace.objects.filter(equipo_a__categoria__in=red, equipo_b__categoria__in=red)
        return (Q(**{f'{camino}es_enlace_manual': True})
                | Exists(entre_equipos_de_red.filter(puerto_a=puerto))
                | Exists(entre_equipos_de_red.filter(puerto_b=puerto)))

    def con_es_enlace(self):
        """Con «es_enlace» calculado en la misma consulta (la columna de la lista, sin una consulta por fila)."""
        return self.annotate(es_enlace=ExpressionWrapper(self.condicion_es_enlace(), output_field=models.BooleanField()))

    def enlaces(self, si=True):
        """Los que son enlace (o, con si=False, los que no)."""
        condicion = self.condicion_es_enlace()
        return self.filter(condicion if si else ~condicion)


# «visto por última vez» lo pone el SNMP en cada lectura: no cuenta como cambio
@seguir('visto_por_ultima_vez')
class PuertoRed(Base):
    """
    Puerto de un equipo de red (switch, router, firewall y, más adelante, los switches virtuales de los
    hipervisores): dónde se enchufan las cosas. No tiene IPs ni MACs propias. Lo rellena el SNMP; los de los equipos
    sin SNMP se apuntan a mano o por plantilla.
    """
    maquina = models.ForeignKey('maquinas.Maquina', models.CASCADE, related_name='puertos_red', verbose_name='máquina',
                                help_text='El switch (o router, firewall...) al que pertenece.')
    # en orden natural (Gi1/0/2 antes que Gi1/0/10), como los enseña el equipo
    puerto = models.CharField('puerto', max_length=100, db_collation=ORDEN_NATURAL,
                              help_text='Como lo llama el equipo: Gi1/0/1, ether5, port 12…')
    descripcion = models.CharField('descripción', max_length=200, blank=True,
                                   help_text='La configurada en el equipo (ifAlias). En los que lee el SNMP, se cambia '
                                             'en el equipo: el SNMP la vuelve a leer.')
    estado = models.CharField('estado', max_length=15, choices=EstadoPuertoRed.choices, blank=True,
                              help_text='Conectado: hay algo enchufado y con enlace. Desconectado: nada enchufado '
                                        '(normal, sin aviso). Deshabilitado: apagado en la configuración del equipo. '
                                        'Vacío: no se sabe.')
    velocidad = models.PositiveIntegerField('velocidad (Mb/s)', null=True, blank=True,
                                            help_text='La del enlace: 1000 = 1G, 10000 = 10G.')
    es_enlace_manual = models.BooleanField('es enlace (a mano)', default=False,
                                           help_text='Uplink o troncal hacia otro equipo de red, para los equipos que '
                                                     'no lo anuncian por LLDP/CDP.')
    modo = models.CharField('modo', max_length=10, choices=ModoPuerto.choices, blank=True,
                            help_text='Vacío: no se sabe.')
    vlan_acceso = models.PositiveSmallIntegerField('VLAN de acceso', null=True, blank=True,
                                                   validators=[MinValueValidator(VLAN_MINIMA),
                                                               MaxValueValidator(VLAN_MAXIMA)])
    vlans_permitidas = ListaVlanField(verbose_name='VLANs permitidas', blank=True, default=list,
                                      help_text='Las de un troncal, sueltas o en rangos: 1-3,10.')
    visto_por_ultima_vez = models.DateTimeField('visto por última vez', null=True, blank=True, editable=False,
                                                help_text='La última lectura del SNMP. Vacío en los apuntados a mano o '
                                                          'por plantilla.')

    objects = PuertosRed.as_manager()

    URL = 'puertos'
    ICONO = 'ti-network'
    COLORES_ESTADO = {'conectado': 'green', 'desconectado': 'secondary', 'deshabilitado': 'red'}
    # el icono de la máquina lee su categoría y, en un hipervisor, su clúster
    RELACIONADOS = ('maquina__categoria', 'maquina__cluster')
    CLAVE_NATURAL = ('maquina', 'puerto')     # importar: la restricción única es sin mayúsculas (por expresión)
    # lo que la exportación añade a las columnas de su plantilla («Puertos») y la importación no lee
    SOLO_EXPORTACION = [('Visto por última vez', 'visto_por_ultima_vez')]

    class Meta:
        ordering = ['maquina__nombre', 'puerto']
        verbose_name = 'puerto de red'
        verbose_name_plural = 'puertos de red'
        constraints = [models.UniqueConstraint(F('maquina'), Lower('puerto'), name='puerto_red_unico',
                                               violation_error_message='Esa máquina ya tiene un puerto con ese nombre.')]

    def __str__(self):
        return f'{self.maquina} · {self.puerto}' if self.maquina_id else self.puerto

    def clean(self):
        self.puerto = (self.puerto or '').strip()
        self.descripcion = (self.descripcion or '').strip()
        # ordenadas y sin repetir (que sean VLANs lo comprueba su campo)
        vlans = self.vlans_permitidas or []
        if all(isinstance(n, int) for n in vlans):
            self.vlans_permitidas = sorted(set(vlans))
        if (self.puerto and self.maquina_id and PuertoRed.objects.filter(maquina_id=self.maquina_id,
                                                                         puerto__iexact=self.puerto)
                .exclude(pk=self.pk).exists()):
            raise ValidationError({'puerto': 'Esa máquina ya tiene ese puerto (aunque cambien las mayúsculas).'})

    def lo_que_no_se_mueve(self):
        """Lo que impide pasarlo a otra máquina («un enlace y 2 MACs vistas»: mezclaría los datos de dos equipos;
        se da de alta en la otra), o '' si nada. Lo miran su formulario y la importación («Altas y cambios»)."""
        if not self.pk:
            return ''
        tiene = []
        if Enlace.objects.de_puerto(self).exists():
            tiene.append('un enlace')
        vistas = self.macs_vistas.count()
        if vistas:
            tiene.append(f'{vistas} MAC{"s" if vistas != 1 else ""} vista{"s" if vistas != 1 else ""}')
        return ' y '.join(tiene)

    def enlace(self):
        """El enlace en el que está (un puerto solo puede estar en uno), o None."""
        if not self.pk:
            return None
        return (Enlace.objects.filter(Q(puerto_a=self) | Q(puerto_b=self))
                .select_related('equipo_a', 'equipo_b', 'puerto_a', 'puerto_b').first())

    def es_enlace(self):
        """«Es enlace», calculado, para la ficha."""
        return PuertoRed.objects.filter(pk=self.pk).enlaces().exists()


class OrigenMacVista(models.TextChoices):
    A_MANO = 'a_mano', 'A mano'
    PLANTILLA = 'plantilla', 'Plantilla'
    SNMP = 'snmp', 'SNMP'
    # la tabla ARP de un router o un cortafuegos (por SNMP o por su API): qué MAC se ve detrás de cada puerto suyo.
    # Menos precisa que la tabla de MACs de un switch: no gana a esta en «Conectada a» (conectada.py), ni cuenta como
    # que el equipo responda (escaner/vivas.py) o para los equipos desconocidos (snmp.desconocidos)
    ARP = 'arp', 'Tabla ARP'


class MacsVistas(models.QuerySet):
    def con_maquina(self):
        """Con «maquina_nombre» (la dueña de la MAC: la columna Máquina se ordena por ella) en la misma consulta."""
        from maquinas.models import MAC
        return self.annotate(maquina_nombre=models.Subquery(
            MAC.objects.filter(direccion=OuterRef('mac')).values('maquina__nombre')[:1]))

    def de_maquina(self, maquina):
        """Las vistas de las MACs de una máquina (la máquina calculada), sin una consulta por fila."""
        from maquinas.models import MAC
        return self.filter(mac__in=MAC.objects.filter(maquina=maquina).values('direccion'))

    def de_tabla_de_macs(self):
        """Sin las de la tabla ARP: las que dicen que el equipo está ahí y responde (la tabla de MACs de un switch, o
        las apuntadas a mano o por plantilla)."""
        return self.exclude(origen=OrigenMacVista.ARP)


# la última vez vista la pone el SNMP en cada lectura: no cuenta como cambio
@seguir('ultima_vez')
class MacVista(Base):
    """
    Lo que dice la tabla de MACs de cada switch: qué MAC se ha visto en qué switch, puerto y VLAN, desde cuándo y
    hasta cuándo. De aquí sale «Conectada a: switch, puerto» en la ficha de cada máquina, la pestaña «MACs vistas»
    de cada switch y el aviso de equipos desconocidos. También lo que dice la tabla ARP de un router o un cortafuegos
    (origen «Tabla ARP»): en qué puerto suyo se ve cada MAC.
    """
    switch = models.ForeignKey('maquinas.Maquina', models.CASCADE, related_name='macs_vistas', verbose_name='switch',
                               help_text='El switch (o router, punto de acceso...) cuya tabla de MACs la tiene, o '
                                         'el router o cortafuegos cuya tabla ARP la tiene.')
    # si se borra el puerto, la MAC vista se queda (sin él): borrar.py
    puerto = models.ForeignKey(PuertoRed, models.SET_NULL, null=True, blank=True, related_name='macs_vistas',
                               verbose_name='puerto',
                               help_text='Uno de ese switch. Vacío: el switch la da en un puerto interno, sin interfaz '
                                         '(o la tabla pegada no lo trae).')
    mac = MacField('MAC', db_index=True)
    vlan = models.PositiveSmallIntegerField('VLAN', null=True, blank=True,
                                            validators=[MinValueValidator(VLAN_MINIMA), MaxValueValidator(VLAN_MAXIMA)])
    primera_vez = models.DateTimeField('primera vez vista', default=timezone.now, editable=False)
    ultima_vez = models.DateTimeField('última vez vista', default=timezone.now, editable=False)
    # también se apuntan a mano (una MAC suelta leída en la consola de un switch sin SNMP)
    origen = models.CharField('origen', max_length=10, choices=OrigenMacVista.choices, default=OrigenMacVista.A_MANO,
                              editable=False)

    objects = MacsVistas.as_manager()

    URL = 'macs-vistas'
    ICONO = 'ti-list-search'
    RELACIONADOS = ('switch__categoria', 'switch__cluster', 'puerto')
    RELACIONADO_COMO = {'switch': 'en su tabla de MACs o ARP'}
    # la última vez vista es la columna Fecha de su plantilla («Tabla de MACs de switch»)
    SOLO_EXPORTACION = [('Primera vez vista', 'primera_vez'), ('Origen', 'get_origen_display')]

    class Meta:
        ordering = ['switch__nombre', 'puerto__puerto', 'mac']
        verbose_name = 'MAC vista'
        verbose_name_plural = 'MACs vistas'
        # la misma MAC en el mismo switch, puerto y VLAN es la misma vista (también sin puerto o sin VLAN)
        constraints = [models.UniqueConstraint(fields=['switch', 'puerto', 'mac', 'vlan'], nulls_distinct=False,
                                               name='mac_vista_unica',
                                               violation_error_message='Ese switch ya tiene esa MAC vista en ese '
                                                                       'puerto y esa VLAN.')]

    def __str__(self):
        mac = self.mac.upper() if self.mac else ''
        return f'{mac} · {self.switch}' if self.switch_id else mac

    def clean(self):
        if self.puerto_id and self.switch_id and self.puerto.maquina_id != self.switch_id:
            raise ValidationError({'puerto': f'Ese puerto es de «{self.puerto.maquina}»: tiene que ser uno del switch '
                                             f'«{self.switch}».'})

    @property
    def maquina(self):
        """La máquina que tiene esa MAC (se calcula), o None."""
        from maquinas.models import MAC
        mac = MAC.objects.filter(direccion=self.mac).select_related('maquina').first() if self.mac else None
        return mac.maquina if mac else None


class MedioEnlace(models.TextChoices):
    COBRE = 'cobre', 'Cobre'
    FIBRA = 'fibra', 'Fibra'
    INALAMBRICA = 'inalambrica', 'Inalámbrica'
    VIRTUAL = 'virtual', 'Virtual'


class OrigenEnlace(models.TextChoices):
    A_MANO = 'a_mano', 'A mano'
    PLANTILLA = 'plantilla', 'Plantilla'
    LLDP = 'lldp', 'LLDP/CDP'
    # uno de Conexiones → Enlaces sugeridos (conexiones/sugerencias.py) que alguien ha aceptado: como uno a mano, no
    # se borra solo
    SUGERENCIA = 'sugerencia', 'Sugerencia aceptada'


class Enlaces(models.QuerySet):
    def iguales(self, equipo_a, puerto_a, equipo_b, puerto_b):
        """Los enlaces con esos dos equipos y esos puertos, sin mirar el orden A/B (ids; un puerto None = sin él)."""
        def lado(equipo, puerto, letra):
            return {f'equipo_{letra}': equipo, f'puerto_{letra}': puerto} if puerto else {
                f'equipo_{letra}': equipo, f'puerto_{letra}__isnull': True}
        return self.filter(Q(**lado(equipo_a, puerto_a, 'a'), **lado(equipo_b, puerto_b, 'b'))
                           | Q(**lado(equipo_b, puerto_b, 'a'), **lado(equipo_a, puerto_a, 'b')))

    def de_maquina(self, maquina):
        """Los de una máquina, en cualquiera de los dos extremos."""
        return self.filter(Q(equipo_a=maquina) | Q(equipo_b=maquina))

    def de_puerto(self, puerto):
        return self.filter(Q(puerto_a=puerto) | Q(puerto_b=puerto))


# la última vez visto la pone el SNMP en cada lectura: no cuenta como cambio
@seguir('ultima_vez')
class Enlace(Base):
    """
    Cable o conexión (cobre, fibra, inalámbrica o virtual) entre dos equipos y, si se saben, sus puertos. Base del
    diagrama físico de la red. Lo rellena el SNMP con lo que anuncian los equipos por LLDP/CDP; lo que no lo anuncia
    (un cortafuegos sin LLDP, el router del operador) va a mano o por plantilla.
    """
    equipo_a = models.ForeignKey('maquinas.Maquina', models.CASCADE, related_name='enlaces_a', verbose_name='equipo A',
                                 help_text='Un extremo del cable.')
    # si se borra el puerto, el enlace se queda (sin él) y se une con otro igual: borrar.py
    puerto_a = models.ForeignKey(PuertoRed, models.SET_NULL, null=True, blank=True, related_name='enlaces_a',
                                 verbose_name='puerto A', help_text='Si se sabe: uno del equipo A.')
    equipo_b = models.ForeignKey('maquinas.Maquina', models.CASCADE, related_name='enlaces_b', verbose_name='equipo B',
                                 help_text='El otro extremo.')
    puerto_b = models.ForeignKey(PuertoRed, models.SET_NULL, null=True, blank=True, related_name='enlaces_b',
                                 verbose_name='puerto B', help_text='Si se sabe: uno del equipo B.')
    medio = models.CharField('medio', max_length=12, choices=MedioEnlace.choices, blank=True,
                             help_text='Vacío: no se sabe.')
    origen = models.CharField('origen', max_length=10, choices=OrigenEnlace.choices, default=OrigenEnlace.A_MANO,
                              editable=False)
    ultima_vez = models.DateTimeField('última vez visto', null=True, blank=True, editable=False,
                                      help_text='Por LLDP/CDP. Vacío en los apuntados a mano o por plantilla.')

    objects = Enlaces.as_manager()

    URL = 'enlaces'
    ICONO = 'ti-arrows-left-right'
    RELACIONADOS = ('equipo_a__categoria', 'equipo_a__cluster', 'equipo_b__categoria', 'equipo_b__cluster', 'puerto_a',
                    'puerto_b')
    # los dos equipos y sus puertos (A y B al revés es el mismo: lo dicen clean() y la regla de su plantilla)
    CLAVE_NATURAL = ('equipo_a', 'puerto_a', 'equipo_b', 'puerto_b')
    SOLO_EXPORTACION = [('Origen', 'get_origen_display'), ('Última vez visto', 'ultima_vez')]

    class Meta:
        ordering = ['equipo_a__nombre', 'puerto_a__puerto', 'equipo_b__nombre']
        verbose_name = 'enlace'
        verbose_name_plural = 'enlaces'
        constraints = [
            models.CheckConstraint(condition=~Q(equipo_a=F('equipo_b')), name='enlace_entre_dos_equipos',
                                   violation_error_message='Un enlace une dos equipos distintos.'),
            # un puerto, en un solo enlace (que no esté de A en uno y de B en otro lo dice clean())
            models.UniqueConstraint(fields=['puerto_a'], name='enlace_puerto_a_unico',
                                    violation_error_message='Ese puerto ya está en otro enlace.'),
            models.UniqueConstraint(fields=['puerto_b'], name='enlace_puerto_b_unico',
                                    violation_error_message='Ese puerto ya está en otro enlace.'),
        ]

    def __str__(self):
        def lado(equipo, puerto):
            if not equipo:
                return '?'
            return f'{equipo} · {puerto.puerto}' if puerto else str(equipo)
        a = lado(self.equipo_a if self.equipo_a_id else None, self.puerto_a if self.puerto_a_id else None)
        b = lado(self.equipo_b if self.equipo_b_id else None, self.puerto_b if self.puerto_b_id else None)
        return f'{a} ↔ {b}'

    def clean(self):
        errores = {}
        if self.equipo_a_id and self.equipo_a_id == self.equipo_b_id:
            errores['equipo_b'] = 'Un enlace une dos equipos distintos.'
        for letra in ('a', 'b'):
            puerto_id, equipo_id = getattr(self, f'puerto_{letra}_id'), getattr(self, f'equipo_{letra}_id')
            if not puerto_id:
                continue
            puerto = getattr(self, f'puerto_{letra}')
            if equipo_id and puerto.maquina_id != equipo_id:
                errores[f'puerto_{letra}'] = (f'Ese puerto es de «{puerto.maquina}»: tiene que ser uno del equipo '
                                              f'{letra.upper()}.')
                continue
            otro = Enlace.objects.de_puerto(puerto_id).exclude(pk=self.pk).first()
            if otro is not None:
                errores[f'puerto_{letra}'] = f'Ese puerto ya está en otro enlace: «{otro}».'
        if errores:
            raise ValidationError(errores)
        if self.equipo_a_id and self.equipo_b_id:
            igual = (Enlace.objects.iguales(self.equipo_a_id, self.puerto_a_id, self.equipo_b_id, self.puerto_b_id)
                     .exclude(pk=self.pk).first())
            if igual is not None:
                raise ValidationError(f'Ya está ese enlace: «{igual}» (también cuenta con A y B al revés).')

    def marca_es_enlace(self):
        """Marca «Es enlace» en sus puertos: sus dos extremos son equipos de red."""
        from .equipos import es_de_red
        return es_de_red(self.equipo_a) and es_de_red(self.equipo_b)


class SugerenciaDescartada(models.Model):
    """
    Un enlace sugerido (conexiones/sugerencias.py) que alguien ha descartado: no vuelve a salir por ese motivo. Si
    luego sale por otro (su MAC se ve en ese puerto, cuando antes solo estaban en la misma ubicación), sí sale.
    Se va con cualquiera de los dos equipos o con el puerto.
    """
    equipo = models.ForeignKey('maquinas.Maquina', models.CASCADE, related_name='+', verbose_name='máquina')
    otro = models.ForeignKey('maquinas.Maquina', models.CASCADE, related_name='+', verbose_name='con')
    puerto = models.ForeignKey(PuertoRed, models.CASCADE, null=True, blank=True, related_name='+',
                               verbose_name='puerto')
    criterio = models.CharField('motivo', max_length=20)
    por = models.CharField('descartada por', max_length=150, blank=True)
    cuando = models.DateTimeField('cuándo', default=timezone.now)

    class Meta:
        ordering = ('-cuando',)
        verbose_name = 'sugerencia descartada'
        verbose_name_plural = 'sugerencias descartadas'
        constraints = [models.UniqueConstraint(fields=['equipo', 'otro', 'puerto', 'criterio'], nulls_distinct=False,
                                               name='sugerencia_descartada_unica')]

    def __str__(self):
        return f'{self.equipo_id} ↔ {self.otro_id} ({self.criterio})'
