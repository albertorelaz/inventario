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
- LecturaCluster: lo mismo de cada clúster leído por la API de su hipervisor (escaner/hipervisores), con lo que hay que
  mirar (los hosts que no están en el inventario, las virtuales que ya no se ven...).
- VirtualLeida: con qué máquina virtual del inventario va cada una de la API de su hipervisor (por su ID estable: el
  VMID de Proxmox VE en su clúster, el UUID de instancia de vCenter) y lo último que dijo de ella. También internas.
Las IPs van como texto (inet) y no como referencia: el histórico se conserva aunque se borre la IP.
"""
from django.db import models
from django.urls import reverse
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
        S = 'S', 'Servicio expuesto'
        C = 'C', 'Cifrado débil'

    COLORES = {'A': 'yellow', 'B': 'yellow', 'D': 'red', 'E': 'red', 'P': 'orange', 'U': 'yellow', 'L': 'cyan',
               'S': 'red', 'C': 'orange'}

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


class EstadoDeLectura:
    """Lo que dice cómo fue una lectura periódica (LecturaSNMP, LecturaCluster): bien, error (de la red o del equipo:
    puede arreglarse solo) o aviso de configuración (hay que corregirla), con lo que hay que corregir. Necesita los
    campos error, configuracion y corregir."""
    BIEN, ERROR, AVISO = 'bien', 'error', 'aviso'
    ESTADOS = {BIEN: 'Bien', ERROR: 'Error', AVISO: 'Aviso de configuración'}
    # qué corregir de un «Falta la clave de cifrado del servidor» con el servidor ya con la clave (sin_clave_de_antes):
    # no poner otra (lo cifrado con la de ahora ya no se podría leer), sino esperar a la siguiente lectura
    CLAVE_YA_PUESTA = ('espera a la siguiente lectura (el servidor ya tiene la clave); si sigue, mira que el '
                       'contenedor lecturas esté en marcha')

    @property
    def estado(self):
        if not self.error:
            return self.BIEN
        return self.AVISO if self.configuracion else self.ERROR

    def texto_estado(self):
        return self.ESTADOS[self.estado]

    @property
    def sin_clave_de_antes(self):
        """Si su error es un «Falta la clave de cifrado del servidor» de una lectura hecha sin ella (en el
        descubrimiento, que no la lleva, o antes de ponerla), con el servidor (el de esta página) ya con la clave."""
        from descubrimiento import cifrado
        return self.error.startswith(cifrado.FALTA_LA_CLAVE) and not cifrado.problema()

    @property
    def que_corregir(self):
        """Lo que hay que corregir en un aviso de configuración (corregir, de cuando se leyó), dicho como es ahora: de
        una lectura sin la clave del servidor, con el servidor ya con ella, esperar a la siguiente (CLAVE_YA_PUESTA)."""
        if not self.configuracion:
            return ''
        return self.CLAVE_YA_PUESTA if self.sin_clave_de_antes else self.corregir


class LecturaSNMP(EstadoDeLectura, models.Model):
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
    # arregla solo en la ronda siguiente (snmp/ronda.que_corregir). Con db_default (también puertas_sin_cambiar), el
    # código de antes, que no los conoce, guarda la lectura de un equipo nuevo con la base de después (actualizar.sh
    # migra con los contenedores de antes en marcha): la base les pone su valor en vez de tirar la ronda
    configuracion = models.BooleanField('aviso de configuración', default=False, db_default=False,
                                        help_text='El error es de la configuración, no de la red: hay que corregirla.')
    corregir = models.CharField('qué corregir', max_length=200, blank=True, default='', db_default='',
                                help_text='En un aviso de configuración, lo que hay que corregir.')
    segundos = models.FloatField('segundos', default=0, help_text='Lo que tardó la última lectura.')
    puertos = models.PositiveIntegerField('puertos', default=0)
    macs = models.PositiveIntegerField('MACs', default=0)
    vecinos = models.PositiveIntegerField('vecinos', default=0)
    arp = models.PositiveIntegerField('ARP', default=0)
    software = models.PositiveIntegerField('software', default=0,
                                           help_text='Los programas apuntados en la máquina en la última lectura buena.')
    # la última lectura que leyó entera su tabla de software (snmp/software.Plan.buena): solo una así quita de la
    # máquina lo que dejó de verse. None = ninguna (las de antes de guardarla, y las de los equipos de red)
    software_leido = models.DateTimeField('software leído', null=True, blank=True,
                                          help_text='La última lectura que leyó entera su tabla de software: la que '
                                                    'puede quitar de la máquina lo que ya no se ve.')
    metodo = models.CharField('cómo', max_length=4, choices=MetodoLectura.choices, default=MetodoLectura.SNMP,
                              help_text='Por SNMP o por la API del cortafuegos (la del tipo de su perfil).')
    # las del propio equipo en la última lectura buena («10.0.10.1/24», o la IP sola si no dice su prefijo): si en una
    # ronda no se puede leer, los segmentos de los que puede ser el router no cambian de puerta de enlace
    # (red/snmp.puertas_de_enlace). Cada lectura buena las guarda, aunque no tenga ninguna ([]: no es el router de
    # nadie); None = aún no se han guardado (las lecturas de antes de guardarlas, y las que aún no han ido bien)
    direcciones = models.JSONField('direcciones propias', null=True, default=None, blank=True,
                                   help_text='Las del equipo en la última lectura buena, con su prefijo.')
    # si enruta, según su última lectura buena (lectura.Lectura.enruta): solo las direcciones de los que enrutan son
    # candidatas a puerta de enlace, y uno sin leer que no enruta no es el otro router de ningún segmento (no frena
    # nada: red/snmp.puertas_de_enlace). None = no lo dice o aún no se ha guardado (las lecturas de antes)
    enruta = models.BooleanField('enruta', null=True, default=None, blank=True,
                                 help_text='Si el equipo enruta, en la última lectura buena (ipForwarding de IP-MIB; '
                                           'por la API de un cortafuegos, sí). Vacío si no lo dice.')
    # lo que la última ronda entera no ha cambiado por este equipo (sin leer, puede ser su router):
    # red/snmp.Resultado.por_maquina, un dict por segmento
    puertas_sin_cambiar = models.JSONField(
        'puertas de enlace sin cambiar', default=list, db_default=[], blank=True,
        help_text='Los segmentos cuya puerta de enlace no ha cambiado la última ronda entera por este equipo.')

    NO_SE_IMPORTA = True        # la rellena la lectura SNMP: no va en el Excel de todo el inventario

    class Meta:
        ordering = ('maquina__nombre',)
        verbose_name = 'lectura SNMP'
        verbose_name_plural = 'lecturas SNMP'

    def __str__(self):
        return f'{self.maquina}: {self.texto_estado().lower()} {self.ultima:%d/%m/%Y %H:%M}'

    # por qué no ha cambiado la puerta de enlace de un segmento por este equipo (red/snmp.Resultado.por_maquina): en
    # corto, para la fila de Lecturas SNMP, y entero, para la ficha y lo exportado
    POR_QUE_SIN_CAMBIAR = {
        'puede_ser_su_router': (
            'no se ha podido leer y puede ser su router',
            'no se ha podido leer este equipo y puede ser su router (una de sus direcciones, del inventario o de su '
            'última lectura buena, está en el segmento o es su puerta de enlace): con HSRP o VRRP, el otro router '
            'parecería el único'),
        'sin_sus_direcciones': (
            'no se ha podido leer y aún no se saben sus direcciones',
            'no se ha podido leer este equipo y aún no se saben sus direcciones (su última lectura buena no las '
            'guardó): hasta que se lea bien una vez, o pasen {dias} días desde esa lectura, no se cambia por otra '
            'ninguna puerta de enlace ya puesta'),
    }

    @staticmethod
    def pon_segmentos(lecturas, tope=None):
        """Deja en cada lectura sus direcciones con su segmento (con_segmento: [(dirección, Segmento o None)], cada
        segmento con el enlace a él en url; con tope, solo las primeras, y cuántas más hay en mas_direcciones), para la
        página Lecturas SNMP y la ficha de la máquina: una consulta para todas (ninguna si no hay direcciones)."""
        from red.snmp import segmentos_de
        lecturas = list(lecturas)
        todas = {lec.pk: lec.lista_direcciones() for lec in lecturas}
        en_la_pagina = {pk: lista[:tope] if tope else lista for pk, lista in todas.items()}
        textos = {t for lista in en_la_pagina.values() for t in lista}
        segmentos = segmentos_de(textos) if textos else {}
        # el enlace, una vez por segmento (segmentos_de da el mismo objeto a las suyas): en la página hay muchas más
        # direcciones que segmentos, y cada enlace cuesta lo suyo
        for s in set(segmentos.values()):
            s.url = s.get_absolute_url()
        for lec in lecturas:
            lec.con_segmento = [(t, segmentos.get(t)) for t in en_la_pagina[lec.pk]]
            lec.mas_direcciones = len(todas[lec.pk]) - len(en_la_pagina[lec.pk])
        return lecturas

    def lista_direcciones(self):
        return [str(t) for t in self.direcciones] if isinstance(self.direcciones, list) else []

    def sin_cambiar(self):
        """Los segmentos cuya puerta de enlace no ha cambiado la última ronda entera por este equipo
        (puertas_sin_cambiar), agrupados por el porqué: [{corto, largo (el porqué), segmentos: [{url, red, leida (la
        puerta de enlace y la VLAN leídas que no se han puesto), tiene (con lo que se queda), con (las otras máquinas
        que también lo han frenado)}]}]."""
        from red.snmp import PLAZO_SIN_DIRECCIONES
        grupos = {}
        for p in self.puertas_sin_cambiar if isinstance(self.puertas_sin_cambiar, list) else ():
            if not isinstance(p, dict):
                continue
            leida = str(p.get('leida') or '')
            if leida and p.get('vlan'):
                leida = f'{leida}, VLAN {p["vlan"]}'
            segmento = p.get('segmento')
            url = reverse('red:segmento', args=[segmento]) if isinstance(segmento, int) else ''
            corto, largo = self.POR_QUE_SIN_CAMBIAR.get(p.get('porque'), ('no se ha podido leer',) * 2)
            largo = largo.format(dias=PLAZO_SIN_DIRECCIONES.days)
            grupo = grupos.setdefault(largo, {'corto': corto, 'largo': largo, 'segmentos': []})
            grupo['segmentos'].append({'url': url, 'red': str(p.get('red') or ''), 'leida': leida,
                                       'tiene': str(p.get('tiene') or ''), 'con': ', '.join(p.get('con') or ())})
        return list(grupos.values())

    def texto_sin_cambiar(self):
        """sin_cambiar() en una línea, para exportar."""
        return ' '.join(f'{", ".join(s["red"] for s in g["segmentos"])}: {g["largo"]}.' for g in self.sin_cambiar())


class LecturaCluster(EstadoDeLectura, models.Model):
    """El estado de la lectura periódica de un clúster por la API de su hipervisor (escaner/hipervisores/ronda.py).
    Sin historial: cambia en cada ronda. Los números y los avisos son los de la última lectura buena."""
    cluster = models.OneToOneField('maquinas.Cluster', models.CASCADE, related_name='lectura_api',
                                   verbose_name='clúster')
    perfil = models.ForeignKey('descubrimiento.PerfilAcceso', models.SET_NULL, null=True, blank=True,
                               related_name='lecturas_cluster', verbose_name='perfil de acceso')
    ultima = models.DateTimeField('última lectura', help_text='El último intento, haya ido bien o no.')
    ultima_buena = models.DateTimeField('última buena', null=True, blank=True)
    error = models.TextField('error', blank=True, help_text='Vacío si la última lectura fue bien.')
    configuracion = models.BooleanField('aviso de configuración', default=False,
                                        help_text='El error es de la configuración, no de la red: hay que corregirla.')
    corregir = models.CharField('qué corregir', max_length=200, blank=True, default='',
                                help_text='En un aviso de configuración, lo que hay que corregir.')
    segundos = models.FloatField('segundos', default=0, help_text='Lo que tardó la última lectura.')
    version = models.CharField('versión', max_length=100, blank=True, help_text='La de la API, si la dice.')
    nombre_api = models.CharField('nombre en la API', max_length=200, blank=True,
                                  help_text='Cómo se llama el clúster en Proxmox VE o en vCenter.')
    hosts = models.PositiveIntegerField('hosts', default=0)
    hosts_casados = models.PositiveIntegerField('hosts en el inventario', default=0)
    virtuales = models.PositiveIntegerField('virtuales', default=0, help_text='Sin contar las plantillas.')
    casadas = models.PositiveIntegerField('virtuales en el inventario', default=0)
    cambiadas = models.PositiveIntegerField('virtuales cambiadas', default=0,
                                            help_text='Las que la última lectura buena ha cambiado en el inventario.')
    a_la_cola = models.PositiveIntegerField('a la cola', default=0,
                                            help_text='Las nuevas, propuestas en Equipos descubiertos.')
    plantillas = models.PositiveIntegerField('plantillas', default=0)
    # lo que hay que mirar, en frases: los hosts que no están en el inventario, las virtuales del clúster que ya no se
    # ven en la API, las que no se han podido proponer, lo que la lectura no ha podido leer...
    avisos = models.JSONField('avisos', default=list, blank=True)
    # los hosts de la última lectura buena ([{nombre, ip}]: la IP, si la da la API): otro clúster no se lleva la máquina
    # de uno que este sigue dando (escaner/hipervisores/aplica.py). Con db_default, como VirtualLeida.macs
    hosts_leidos = models.JSONField('hosts leídos', default=list, db_default=[], blank=True,
                                    help_text='Los de la última lectura buena, con su nombre y su IP en la API.')
    # {Virtual.clave: segundos}: cuándo se pidió por última vez la configuración o el detalle de cada virtual; la
    # lectura siguiente empieza por las que nunca y luego por las que hace más (hipervisores/lectura.en_orden)
    detalles_pedidos = models.JSONField('detalles pedidos', default=dict, db_default={}, blank=True,
                                        help_text='Cuándo se pidió por última vez la configuración (Proxmox VE) o el '
                                                  'detalle (vCenter) de cada virtual: si el plazo no llega para '
                                                  'todas, la siguiente lectura empieza por las demás.')

    NO_SE_IMPORTA = True        # la rellena la lectura: no va en el Excel de todo el inventario

    class Meta:
        ordering = ('cluster__nombre',)
        verbose_name = 'lectura de clúster'
        verbose_name_plural = 'lecturas de clústeres'

    def __str__(self):
        return f'{self.cluster}: {self.texto_estado().lower()} {self.ultima:%d/%m/%Y %H:%M}'

    def lista_avisos(self):
        return [str(a) for a in self.avisos] if isinstance(self.avisos, list) else []


class VirtualLeida(models.Model):
    """
    Con qué máquina virtual del inventario va una de la API de su hipervisor, por su ID estable en ella (id_externo: el
    VMID de Proxmox VE, único en su clúster; el UUID de instancia de vCenter), y lo último que dijo de ella. Así la
    siguiente lectura la encuentra aunque cambie de nombre o de host. La pone escaner/hipervisores/aplica.py; sin
    historial (cambia en cada ronda) y se borra con su máquina o su clúster.

    ref: en vCenter, su ID en él (el «moref», «vm-101»), que llega en la lista sin leer su detalle: con él la encuentra
    una lectura que no ha podido leer su detalle (y no por su nombre: una nueva que se llama como una borrada no es
    ella).

    encendida_vista: la última lectura que la vio encendida. Cuenta como «visto» (escaner/vivas.expresion_visto): una
    virtual que el hipervisor dice encendida no pasa sola a Apagada por no responder a la red. vista y encendida_vista
    dicen también si su clúster la sigue viendo (vista, la de su última lectura buena) y si estaba encendida: otro
    clúster con una virtual con su misma MAC no le quita la máquina (aplica.py).
    """
    maquina = models.OneToOneField('maquinas.Maquina', models.CASCADE, related_name='virtual_leida',
                                   verbose_name='máquina')
    cluster = models.ForeignKey('maquinas.Cluster', models.CASCADE, related_name='virtuales_leidas',
                                verbose_name='clúster')
    id_externo = models.CharField('ID en la API', max_length=100,
                                  help_text='El VMID en Proxmox VE; el UUID de instancia en vCenter.')
    nombre = models.CharField('nombre en la API', max_length=200, blank=True)
    host = models.CharField('host en la API', max_length=253, blank=True)
    estado_api = models.CharField('estado en la API', max_length=30, blank=True)
    vista = models.DateTimeField('vista', help_text='La última lectura en la que estaba.')
    encendida_vista = models.DateTimeField('vista encendida', null=True, blank=True,
                                           help_text='La última lectura en la que estaba encendida.')
    # con db_default, como puertas_sin_cambiar: el código de antes puede seguir guardando enlaces con la base de después
    macs = models.JSONField('MACs en la API', default=list, db_default=[], blank=True,
                            help_text='Las de la última lectura que la leyó entera: con ellas se sabe si es la misma '
                                      'virtual aunque cambie de nombre (Proxmox VE vuelve a usar el VMID de una '
                                      'borrada).')
    ref = models.CharField('ID de vCenter', max_length=80, blank=True, default='', db_default='',
                           help_text='En vCenter, su ID en él («vm-101»): con él se encuentra en una lectura que no ha '
                                     'leído su detalle (sin el UUID). Vacío en Proxmox VE.')

    NO_SE_IMPORTA = True

    class Meta:
        ordering = ('cluster__nombre', 'nombre')
        verbose_name = 'virtual leída'
        verbose_name_plural = 'virtuales leídas'
        constraints = [models.UniqueConstraint(fields=['cluster', 'id_externo'], name='virtualleida_id_unico')]

    def __str__(self):
        return f'{self.nombre or self.id_externo} ({self.cluster})'
