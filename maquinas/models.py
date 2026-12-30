"""
Máquinas: equipos físicos y máquinas virtuales en una sola tabla (el supertipo "Máquina" del diagrama ER),
con sus MACs, y los catálogos que usan (categorías, fabricantes, modelos, sistemas operativos, clústeres).
"""
import re
from urllib.parse import quote

from django.core.exceptions import ValidationError
from django.db import models
from django.db.models import Q
from django.db.models.functions import Coalesce, Greatest, Lower, Trim
from django.urls import reverse
from django.utils import timezone
from django.utils.html import format_html

from nucleo import iconos
from nucleo.campos import MacField
from nucleo.historial import seguir
from nucleo.models import Base

from . import recursos


def _con_http_y_serie(url):
    """La URL de garantía vale: http o https, con {serie} donde va el nº de serie."""
    return url.lower().startswith(('http://', 'https://')) and '{serie}' in url


def _textos_de_otros(objeto, normaliza):
    """Los errores de sus «Textos que lo identifican» que ya identifican a otro de su catálogo (por su nombre o uno de
    sus textos): lo detectado acabaría en el más antiguo, y este no se encontraría nunca. Y su nombre, si es un texto
    de otro. {campo: mensaje}."""
    from .catalogo import separa, textos_de
    modelo = type(objeto)
    de_otros, nombres = {}, {}
    for otro in modelo.objects.exclude(pk=objeto.pk).only('pk', 'nombre', 'textos').order_by('pk'):
        nombres.setdefault(normaliza(otro.nombre), otro)
        for t in textos_de(otro):
            de_otros.setdefault(normaliza(t), otro)
    errores = {}
    for t in separa(objeto.textos):
        otro = nombres.get(normaliza(t)) or de_otros.get(normaliza(t))
        if otro is not None:
            errores['textos'] = f'«{t}» ya identifica a «{otro}»: quítalo de uno de los dos.'
            break
    otro = de_otros.get(normaliza(objeto.nombre or ''))
    if otro is not None and normaliza(objeto.nombre or ''):
        errores['nombre'] = f'«{objeto.nombre}» es uno de los textos que identifican a «{otro}»: quítalo de allí antes.'
    return errores


@seguir()
class Fabricante(Base):
    """
    Quién fabrica los equipos y el software: común a los modelos, las licencias, el software y los sistemas
    operativos. Quién lo vende o da soporte es otra cosa: el proveedor.
    """
    nombre = models.CharField('nombre', max_length=100)
    textos = models.CharField('textos que lo identifican', max_length=500, blank=True,
                              help_text='Cómo lo escriben el SNMP, la MAC o los scripts, separados por comas '
                                        '(«Hewlett Packard Enterprise, HPE»): todos acaban en este fabricante.')
    web_soporte = models.URLField('web de soporte', blank=True)
    url_garantia = models.CharField('URL de garantía', max_length=300, blank=True,
                                    help_text='Con {serie} donde va el nº de serie: '
                                              'https://soporte.example.org/garantia?serie={serie}. La ficha de sus '
                                              'máquinas trae el botón «Comprobar garantía».')

    URL = 'fabricantes'
    ICONO = 'ti-building-factory-2'
    CLAVE_NATURAL = ('nombre',)     # importar: la restricción única es sin mayúsculas (por expresión)

    class Meta:
        ordering = ['nombre']
        verbose_name = 'fabricante'
        verbose_name_plural = 'fabricantes'
        constraints = [models.UniqueConstraint(Lower('nombre'), name='fabricante_nombre_unico',
                                               violation_error_message='Ya hay un fabricante con ese nombre.')]

    def __str__(self):
        return self.nombre

    def clean(self):
        from .catalogo import limpia, normaliza
        errores = {}
        nombre = (self.nombre or '').strip()
        otro = Fabricante.objects.filter(nombre__iexact=nombre).exclude(pk=self.pk).first() if nombre else None
        if otro is not None:
            errores['nombre'] = f'Ya está el fabricante «{otro}» (las mayúsculas no cuentan).'
        self.textos = limpia(self.textos)
        if self.url_garantia and not _con_http_y_serie(self.url_garantia.strip()):
            errores['url_garantia'] = ('Tiene que empezar por http:// o https:// y llevar {serie} donde va el nº de '
                                       'serie.')
        self.url_garantia = self.url_garantia.strip()
        for campo, mensaje in _textos_de_otros(self, normaliza).items():
            errores.setdefault(campo, mensaje)
        if errores:
            raise ValidationError(errores)

    def html_url_garantia(self):
        """En la ficha, como texto: con {serie} no es una página que se pueda abrir."""
        return self.url_garantia

    def url_de_garantia(self, serie):
        """La página de la garantía de un equipo suyo: su URL de garantía con el nº de serie (codificado para una URL)
        en {serie}. '' si falta el nº de serie o la URL, o si no es http o https con {serie}."""
        serie = (serie or '').strip()
        url = (self.url_garantia or '').strip()
        if not serie or not url or not _con_http_y_serie(url):
            return ''
        return url.replace('{serie}', quote(serie, safe=''))


@seguir()
class Modelo(Base):
    fabricante = models.ForeignKey(Fabricante, models.PROTECT, related_name='modelos', verbose_name='fabricante')
    nombre = models.CharField('modelo', max_length=100)
    part_number = models.CharField('part number', max_length=100, blank=True,
                                   help_text='La referencia del fabricante para ese modelo: la misma en todas las '
                                             'unidades. El número de serie de cada unidad va en la máquina o en el '
                                             'periférico.')

    URL = 'modelos'
    ICONO = 'ti-cpu'
    RELACIONADOS = ('fabricante',)
    CLAVE_NATURAL = ('fabricante', 'nombre')    # importar: la restricción única es sin mayúsculas (por expresión)

    class Meta:
        ordering = ['fabricante__nombre', 'nombre']
        verbose_name = 'modelo de equipo'
        verbose_name_plural = 'modelos de equipo'
        constraints = [models.UniqueConstraint('fabricante', Lower('nombre'), name='modelo_nombre_unico_por_fabricante',
                                               violation_error_message='Ese fabricante ya tiene un modelo con ese '
                                                                       'nombre.')]

    def __str__(self):
        return f'{self.fabricante} {self.nombre}'

    def clean(self):
        nombre = (self.nombre or '').strip()
        if not nombre or not self.fabricante_id:
            return
        otro = Modelo.objects.filter(fabricante_id=self.fabricante_id, nombre__iexact=nombre).exclude(pk=self.pk).first()
        if otro is not None:
            raise ValidationError({'nombre': f'{self.fabricante} ya tiene el modelo «{otro.nombre}» (las mayúsculas '
                                             'no cuentan).'})


class Familia(models.TextChoices):
    WINDOWS = 'windows', 'Windows'
    LINUX = 'linux', 'Linux'
    MACOS = 'macos', 'macOS'
    UNIX = 'unix', 'Unix'
    ANDROID = 'android', 'Android'
    IOS = 'ios', 'iOS / iPadOS'
    HIPERVISOR = 'hipervisor', 'Hipervisor (ESXi, Proxmox VE…)'
    FIRMWARE = 'firmware', 'Firmware (de red, impresoras, cámaras…)'
    OTRO = 'otro', 'Otro'


@seguir()
class SistemaOperativo(Base):
    """
    El catálogo de sistemas operativos y firmwares: el desplegable de la máquina. El descubrimiento traduce lo que
    detecta («Microsoft Windows 10 Pro», «Debian GNU/Linux 12»...) a uno de aquí por sus «Textos que lo identifican»
    (maquinas/catalogo.py); si no encaja con ninguno, queda «Sin clasificar».
    """
    nombre = models.CharField('nombre', max_length=100, help_text='Como sale en el desplegable de la máquina.')
    familia = models.CharField('familia', max_length=12, choices=Familia.choices)
    fabricante = models.ForeignKey(Fabricante, models.PROTECT, null=True, blank=True,
                                   related_name='sistemas_operativos', verbose_name='fabricante')
    version = models.CharField('versión', max_length=50, blank=True)
    fin_soporte = models.DateField('fin de soporte', null=True, blank=True,
                                   help_text='Cuando el fabricante deja de darle soporte.')
    textos = models.CharField('textos que lo identifican', max_length=500, blank=True,
                              help_text='Lo que devuelve el descubrimiento para este sistema (nmap, SNMP, el '
                                        'hipervisor...), separados por comas: «Microsoft Windows 10 Pro, Win10». Si '
                                        'lo detectado no encaja con ninguno, queda «Sin clasificar».')

    URL = 'sistemas-operativos'
    ICONO = 'ti-brand-windows'
    RELACIONADOS = ('fabricante',)
    CLAVE_NATURAL = ('nombre',)     # importar: la restricción única es sin mayúsculas (por expresión)

    class Meta:
        ordering = ['nombre']
        verbose_name = 'sistema operativo'
        verbose_name_plural = 'sistemas operativos'
        constraints = [models.UniqueConstraint(Lower('nombre'), name='sistemaoperativo_nombre_unico',
                                               violation_error_message='Ya hay un sistema operativo con ese nombre.')]

    def __str__(self):
        return self.nombre

    @property
    def sin_soporte(self):
        """Su fin de soporte ya ha pasado."""
        return bool(self.fin_soporte and self.fin_soporte < timezone.localdate())

    def icono(self):
        """El logo de su marca, si se reconoce en el nombre; si no, el de su familia."""
        return iconos.de_sistema(self.nombre) or (iconos.POR_FAMILIA.get(self.familia, iconos.SISTEMA), None)

    def clean(self):
        from .catalogo import limpia, normaliza_sistema
        errores = {}
        nombre = (self.nombre or '').strip()
        otro = SistemaOperativo.objects.filter(nombre__iexact=nombre).exclude(pk=self.pk).first() if nombre else None
        if otro is not None:
            errores['nombre'] = f'Ya está el sistema operativo «{otro}» (las mayúsculas no cuentan).'
        self.textos = limpia(self.textos)
        for campo, mensaje in _textos_de_otros(self, normaliza_sistema).items():
            errores.setdefault(campo, mensaje)
        if errores:
            raise ValidationError(errores)


class TipoCategoria(models.TextChoices):
    USUARIO = 'usuario', 'De usuario'
    SERVIDOR = 'servidor', 'Servidor'
    # los equipos de red y de seguridad: switches, routers, firewalls, puntos de acceso wifi, WAF... (son equipos de
    # red: conexiones/equipos.py)
    RED = 'red', 'Comunicaciones y seguridad'
    DISPOSITIVO = 'dispositivo', 'Dispositivo'


# tipo de categoría -> sección del menú en la que salen sus categorías, en el orden del menú
SECCIONES = {'usuario': 'Máquinas de usuario', 'servidor': 'Servidores', 'red': 'Comunicaciones y seguridad',
             'dispositivo': 'Dispositivos'}
# lo que no cabe en el nombre de una hoja de Excel (la plantilla de cada categoría lo quita de su hoja)
NO_VALE_EN_EXCEL = re.compile(r'[\[\]:*?/\\]')


@seguir()
class CategoriaMaquina(Base):
    """
    El catálogo de categorías de cada organización (Portátil, Surface, Hipervisor, Switch...). Cada categoría sale en
    el menú, bajo la sección de su tipo, da el icono a sus máquinas físicas y dice si se prestan.
    """
    nombre = models.CharField('categoría', max_length=100,
                              help_text='Sale en el menú, en singular (Portátil, Switch...). No se repite, aunque '
                                        'cambien las mayúsculas o las tildes.')
    tipo = models.CharField('tipo', max_length=12, choices=TipoCategoria.choices,
                            help_text='La sección del menú: de usuario, servidores, comunicaciones y seguridad o '
                                      'dispositivos.')
    icono_propio = models.CharField('icono', max_length=40, blank=True,
                                    help_text='El de sus máquinas físicas, de Tabler Icons (por ejemplo '
                                              'ti-device-laptop). Vacío: el de su tipo; las virtuales llevan el de '
                                              'máquina virtual.')
    descripcion = models.CharField('descripción', max_length=200, blank=True)
    se_presta = models.BooleanField('se presta', null=True, blank=True,
                                    help_text='Sus máquinas se pueden prestar. Si no se dice, el de su tipo: Sí en las '
                                              'de usuario; No en las demás (servidores, comunicaciones y seguridad y '
                                              'dispositivos).')

    URL = 'categorias'
    ICONO = 'ti-category'
    CLAVE_NATURAL = ('nombre',)     # importar: la restricción única es sin mayúsculas (por expresión)
    # al importar, «Se presta» vacía (ReglaCategoriaMaquina, maquinas/importar.py)
    VACIAS = {'se_presta': 'la de su tipo (Sí en las de usuario; No en las demás)'}

    class Meta:
        ordering = ['nombre']
        verbose_name = 'categoría de máquina'
        verbose_name_plural = 'categorías de máquina'
        # sin tildes, solo en clean() (la base no tiene unaccent inmutable para un índice)
        constraints = [models.UniqueConstraint(Lower('nombre'), name='categoriamaquina_nombre_unico',
                                               violation_error_message='Ya hay una categoría con ese nombre.')]

    def __str__(self):
        return self.nombre

    @staticmethod
    def se_presta_de(tipo):
        """Lo que vale «Se presta» si no se dice: Sí en las de usuario; No en las demás (servidores, comunicaciones y
        seguridad y dispositivos)."""
        return tipo == TipoCategoria.USUARIO

    def save(self, *args, **kwargs):
        # nunca se queda sin valor: si no se dice, el de su tipo
        if self.se_presta is None:
            self.se_presta = self.se_presta_de(self.tipo)
            if kwargs.get('update_fields') is not None:
                kwargs['update_fields'] = {*kwargs['update_fields'], 'se_presta'}
        super().save(*args, **kwargs)

    def clean(self):
        errores = {}
        nombre = (self.nombre or '').strip()
        otra = (CategoriaMaquina.objects.filter(nombre__unaccent__iexact=nombre).exclude(pk=self.pk).first()
                if nombre else None)
        if otra is not None:
            errores['nombre'] = f'Ya está la categoría «{otra}» (las mayúsculas y las tildes no cuentan).'
        icono = (self.icono_propio or '').strip().lower()
        if icono and not icono.startswith('ti-'):
            icono = f'ti-{icono}'          # «server» es el icono ti-server (el buscador lo escribe con «ti-»)
        if icono and not re.fullmatch(r'ti-[a-z0-9-]+', icono):
            errores['icono_propio'] = 'Tiene que ser el nombre de un icono de Tabler: ti-...'
        else:
            self.icono_propio = icono
        if errores:
            raise ValidationError(errores)

    def html_icono_propio(self):
        """En la ficha, el icono además de su nombre."""
        return format_html('{}{}', iconos.html(self.icono_propio, clase='me-1'), self.icono_propio)

    def icono(self):
        """El icono que llevan sus máquinas físicas (las virtuales llevan el de máquina virtual)."""
        return iconos.de_categoria(self, 'fisica'), None

    @property
    def es_de_red(self):
        """Sus máquinas son equipos de red: las de tipo Comunicaciones y seguridad y, de cualquier tipo, por su icono. Se
        define en un solo sitio, conexiones/equipos.py."""
        from conexiones.equipos import categoria_de_red
        return categoria_de_red(self)


class Plataforma(models.TextChoices):
    VMWARE = 'vmware', 'VMware vSphere'
    PROXMOX = 'proxmox', 'Proxmox VE'
    HYPERV = 'hyperv', 'Hyper-V'
    NUTANIX = 'nutanix', 'Nutanix AHV'
    XCPNG = 'xcpng', 'XCP-ng'
    KVM = 'kvm', 'KVM'
    KUBERNETES = 'kubernetes', 'Kubernetes'
    AZURE = 'azure', 'Azure'
    AWS = 'aws', 'AWS'
    GCP = 'gcp', 'Google Cloud'
    OTRA = 'otra', 'Otra'


class EstadoCluster(models.TextChoices):
    ACTIVO = 'activo', 'Activo'
    RETIRADO = 'retirado', 'Retirado'


@seguir()
class Cluster(Base):
    nombre = models.CharField('nombre', max_length=100, unique=True)
    plataforma = models.CharField('plataforma', max_length=20, choices=Plataforma.choices,
                                  help_text='Con qué se virtualiza (o la nube en la que está).')
    sede = models.ForeignKey('ubicaciones.Sede', models.SET_NULL, null=True, blank=True, related_name='clusteres',
                             verbose_name='sede')
    estado = models.CharField('estado', max_length=20, choices=EstadoCluster.choices, default=EstadoCluster.ACTIVO)
    # Con qué se lee (la API de vCenter o de Proxmox VE: escaner/hipervisores); sus claves no van en el Excel
    perfil_de_acceso = models.ForeignKey('descubrimiento.PerfilAcceso', models.SET_NULL, null=True, blank=True,
                                         related_name='clusteres', verbose_name='perfil de acceso',
                                         help_text='Para leer el clúster por la API de vCenter o de Proxmox VE (uno de '
                                                   'esos tipos, el de su plataforma): sus hosts y sus máquinas '
                                                   'virtuales se ponen al día solos.')
    etiquetas = models.ManyToManyField('nucleo.Etiqueta', blank=True, related_name='clusteres', verbose_name='etiquetas')

    URL = 'clusteres'
    ICONO = 'ti-server-2'
    COLORES_ESTADO = {'activo': 'green', 'retirado': 'red'}
    RELACIONADOS = ('sede', 'perfil_de_acceso')

    class Meta:
        ordering = ['nombre']
        verbose_name = 'clúster'
        verbose_name_plural = 'clústeres'

    def __str__(self):
        return self.nombre

    def clean(self):
        """El perfil de acceso, de la API del hipervisor de su plataforma (vCenter en VMware, Proxmox VE en Proxmox);
        uno de Proxmox VE lee un clúster de Proxmox VE entero: no lo puede tener otro clúster sin retirar (vCenter, en
        cambio, lleva varios clústeres: cada uno lee el que se llama como él, así que no dos que se llaman igual sin
        mirar mayúsculas)."""
        from descubrimiento.models import DE_HIPERVISOR, PLATAFORMA_DE, TipoPerfil
        perfil = self.perfil_de_acceso if self.perfil_de_acceso_id else None
        if perfil is None:
            return
        if perfil.tipo not in DE_HIPERVISOR:
            raise ValidationError({'perfil_de_acceso': f'«{perfil}» es de {perfil.get_tipo_display()}: un clúster se '
                                                       'lee con uno de la API de vCenter o de Proxmox VE.'})
        if self.plataforma and self.plataforma != PLATAFORMA_DE[perfil.tipo]:
            raise ValidationError({'perfil_de_acceso': f'«{perfil}» es de la {perfil.get_tipo_display()}: lee un '
                                                       f'clúster de {Plataforma(PLATAFORMA_DE[perfil.tipo]).label}, '
                                                       f'y este es de {self.get_plataforma_display()}.'})
        if perfil.tipo == TipoPerfil.PROXMOX and self.estado != EstadoCluster.RETIRADO:
            otro = (Cluster.objects.filter(perfil_de_acceso=perfil).exclude(estado=EstadoCluster.RETIRADO)
                    .exclude(pk=self.pk).first())
            if otro is not None:
                raise ValidationError({'perfil_de_acceso': f'Ya lo tiene el clúster «{otro}»: un perfil de Proxmox VE '
                                                           'lee un clúster entero, y dos se pisarían.'})
        if perfil.tipo == TipoPerfil.VCENTER and self.estado != EstadoCluster.RETIRADO:
            # cada uno lee el de vCenter que se llama como él, sin mirar mayúsculas: dos así leerían el mismo
            from escaner.hipervisores.vcenter import clave_del_nombre
            clave = clave_del_nombre(self.nombre)
            otro = next((c for c in Cluster.objects.filter(perfil_de_acceso=perfil)
                         .exclude(estado=EstadoCluster.RETIRADO).exclude(pk=self.pk)
                         if clave_del_nombre(c.nombre) == clave), None)
            if otro is not None:
                raise ValidationError({'perfil_de_acceso': f'Ya lo tiene el clúster «{otro}», que se llama igual sin '
                                                           'mirar mayúsculas: los dos leerían el mismo clúster de '
                                                           'vCenter. Pon a cada uno el nombre del suyo en vCenter.'})

    def icono(self):
        """El logo de su plataforma (VMware, Proxmox), si tiene logo."""
        return iconos.de_cluster(self), None


class Criticidad(models.TextChoices):
    BAJA = 'baja', 'Baja'
    MEDIA = 'media', 'Media'
    ALTA = 'alta', 'Alta'
    CRITICA = 'critica', 'Crítica'


class OrigenAlta(models.TextChoices):
    MANUAL = 'manual', 'Manual'
    IMPORTACION = 'importacion', 'Importación'
    DESCUBRIMIENTO = 'descubrimiento', 'Descubrimiento (aprobada)'


class TipoMaquina(models.TextChoices):
    FISICA = 'fisica', 'Equipo físico'
    VIRTUAL = 'virtual', 'Máquina virtual'


class EstadoMaquina(models.TextChoices):
    ACTIVA = 'activa', 'Activa'
    APAGADA = 'apagada', 'Apagada'
    AVERIADA = 'averiada', 'Averiada'
    RETIRADA = 'retirada', 'Retirada'


def visto():
    """Visto por última vez, como se enseña y se exporta: el campo (lo escribe el escáner con todas sus fuentes) o, si
    es más reciente, la última respuesta de sus IPs, que aún no haya llegado al campo. Una subconsulta: no multiplica
    las filas."""
    from red.models import DireccionIP
    ultima = (DireccionIP.objects.filter(maquina=models.OuterRef('pk'), ultima_respuesta__isnull=False)
              .order_by('-ultima_respuesta').values('ultima_respuesta')[:1])
    return Greatest('visto_por_ultima_vez', models.Subquery(ultima), output_field=models.DateTimeField())


def con_inventario(objetos, numero):
    """El primero (el más antiguo) de objetos con ese nº de inventario, sin mirar mayúsculas ni espacios a los lados
    (máquinas o periféricos), o None."""
    numero = (numero or '').strip().lower()
    if not numero:
        return None
    return (objetos.annotate(_inventario=Lower(Trim('num_inventario'))).filter(_inventario=numero)
            .order_by('creado', 'pk').first())


def normaliza_imei(texto):
    """Un IMEI como se guarda: sin espacios, guiones ni puntos a los lados ni dentro («35 209900 176148 1» →
    «352099001761481»)."""
    return re.sub(r'[\s.\-]', '', texto or '')


def imei_valido(imei):
    """¿15 cifras con su dígito de control (Luhn)? El IMEI ya normalizado."""
    if not re.fullmatch(r'[0-9]{15}', imei or ''):
        return False
    suma = 0
    for i, cifra in enumerate(int(c) for c in reversed(imei)):
        if i % 2:
            cifra *= 2
            cifra -= 9 if cifra > 9 else 0
        suma += cifra
    return suma % 10 == 0


class Garantia(models.TextChoices):
    """Cómo está la garantía de una máquina (el filtro Garantía y el aviso de la ficha y la lista): «pronto» es un fin
    de garantía entre hoy y hoy + los días de aviso de Ajustes."""
    PRONTO = 'pronto', 'Caduca pronto'
    VENCIDA = 'vencida', 'Vencida'
    VIGENTE = 'vigente', 'En garantía'
    SIN_FECHA = 'sin_fecha', 'Sin fecha de fin'


def filtra_garantia(objetos, valores):
    """Las máquinas (objetos) cuya garantía está así (Garantia; uno o varios, en una lista: las que estén en alguno),
    con la fecha de hoy y los días de aviso de Ajustes. Lo que no es un valor de Garantia no cuenta."""
    from datetime import timedelta

    from nucleo.caducidad import dias_aviso
    from nucleo.filtros import alguna
    hoy = timezone.localdate()
    limite = hoy + timedelta(days=dias_aviso())
    condiciones = {Garantia.PRONTO: Q(fin_garantia__gte=hoy, fin_garantia__lte=limite),
                   Garantia.VENCIDA: Q(fin_garantia__lt=hoy),
                   Garantia.VIGENTE: Q(fin_garantia__gt=limite),
                   Garantia.SIN_FECHA: Q(fin_garantia__isnull=True)}
    valores = [valores] if isinstance(valores, str) else valores
    return alguna(objetos, (condiciones[v] for v in dict.fromkeys(valores) if v in condiciones))


def situacion_garantia(fin):
    """La de un fin de garantía (Garantia): vencida, pronto, vigente o sin_fecha."""
    from datetime import timedelta

    from nucleo.caducidad import dias_aviso
    if fin is None:
        return Garantia.SIN_FECHA
    hoy = timezone.localdate()
    if fin < hoy:
        return Garantia.VENCIDA
    return Garantia.PRONTO if fin <= hoy + timedelta(days=dias_aviso()) else Garantia.VIGENTE


def html_garantia(fin):
    """El fin de garantía en la ficha y en la lista: la fecha y, si caduca pronto o ya ha vencido, su aviso."""
    if fin is None:
        return ''
    situacion = situacion_garantia(fin)
    if situacion == Garantia.PRONTO:
        dias = (fin - timezone.localdate()).days
        falta = 'caduca hoy' if dias == 0 else f'caduca pronto: falta{"n" if dias != 1 else ""} {dias} día' + (
            's' if dias != 1 else '')
        return format_html('{} <span class="badge bg-orange-lt" title="Días de aviso de Ajustes">{}</span>',
                           f'{fin:%d/%m/%Y}', falta)
    if situacion == Garantia.VENCIDA:
        return format_html('{} <span class="badge bg-secondary-lt">vencida</span>', f'{fin:%d/%m/%Y}')
    return f'{fin:%d/%m/%Y}'


# la sede de una máquina, si no tiene una propia: la de su ubicación, la de su anfitrión o la de la
# ubicación de su anfitrión. No se guarda: se calcula (Maquina.objects.con_sede() y Maquina.sede_y_origen())
SEDE_CALCULADA = ('sede', 'ubicacion__sede', 'host__sede', 'host__ubicacion__sede')
DE_DONDE_LA_SEDE = {'sede': '', 'ubicacion__sede': 'la de su ubicación', 'host__sede': 'la de su anfitrión',
                    'host__ubicacion__sede': 'la de la ubicación de su anfitrión'}


class Maquinas(models.QuerySet):
    def con_visto(self):
        """Con 'visto' (visto()): la columna de la lista, la ficha y la exportación."""
        return self.annotate(visto=visto())

    def con_sede(self):
        """Con 'sede_calculada' (el id de la sede): la propia o, si está vacía, la de su ubicación, la de su anfitrión
        o la de la ubicación de su anfitrión (SEDE_CALCULADA). La usan la columna y el filtro «Sede»."""
        return self.annotate(sede_calculada=Coalesce(*SEDE_CALCULADA, output_field=models.BigIntegerField()))


@seguir('visto_por_ultima_vez')
class Maquina(Base):
    tipo = models.CharField('física o virtual', max_length=10, choices=TipoMaquina.choices, default=TipoMaquina.FISICA)
    nombre = models.CharField('nombre', max_length=150, db_index=True,
                              help_text='Hostname o FQDN. No se repite entre las que no están retiradas, aunque cambien '
                                        'las mayúsculas: el de una retirada se puede volver a usar.')
    estado = models.CharField('estado', max_length=20, choices=EstadoMaquina.choices, default=EstadoMaquina.ACTIVA,
                              help_text='Apagada la pone sola el escáner si no responde (y Activa al volver); Averiada '
                                        'y Retirada solo las pone una persona y el escáner no las toca. Las retiradas '
                                        'no salen en la lista (salvo con el filtro Estado) ni en los desplegables de lo '
                                        'nuevo.')
    fecha_baja = models.DateField('fecha de baja', null=True, blank=True,
                                  help_text='Se pone sola (hoy) al pasar a Retirada, si está vacía, y se vacía al salir '
                                            'de Retirada.')
    categoria = models.ForeignKey(CategoriaMaquina, models.PROTECT, null=True, blank=True, related_name='maquinas',
                                  verbose_name='categoría')
    descripcion = models.CharField('descripción', max_length=200, blank=True)
    # quién responde de ella: la persona y, si es de uso compartido, el departamento (además de ella o en su lugar)
    responsable = models.ForeignKey('personas.Contacto', models.SET_NULL, null=True, blank=True, related_name='maquinas',
                                    verbose_name='responsable',
                                    help_text='La persona responsable, normalmente quien la usa. Su departamento sale de '
                                              'la persona.')
    departamento = models.ForeignKey('personas.GrupoContactos', models.SET_NULL, null=True, blank=True,
                                     related_name='maquinas', verbose_name='departamento',
                                     help_text='El departamento responsable, si es de uso compartido (los PCs de un aula, '
                                               'una impresora de planta): además de la persona o en vez de ella.')
    sistema_operativo = models.ForeignKey(SistemaOperativo, models.PROTECT, null=True, blank=True,
                                          related_name='maquinas', verbose_name='sistema operativo',
                                          help_text='Del catálogo (Catálogos → Sistemas operativos). El descubrimiento '
                                                    'lo propone; se puede cambiar a mano.')
    cluster = models.ForeignKey(Cluster, models.PROTECT, null=True, blank=True, related_name='maquinas',
                                verbose_name='clúster')
    ip_principal = models.OneToOneField('red.DireccionIP', models.SET_NULL, null=True, blank=True,
                                        related_name='principal_de', verbose_name='IP principal')
    # equipo físico
    sede = models.ForeignKey('ubicaciones.Sede', models.PROTECT, null=True, blank=True, related_name='maquinas',
                             verbose_name='sede')
    ubicacion = models.ForeignKey('ubicaciones.Ubicacion', models.PROTECT, null=True, blank=True,
                                  related_name='maquinas', verbose_name='ubicación')
    modelo = models.ForeignKey(Modelo, models.PROTECT, null=True, blank=True, related_name='maquinas',
                               verbose_name='modelo')
    num_serie = models.CharField('nº de serie', max_length=100, blank=True,
                                 help_text='No se repite entre los equipos físicos, aunque cambien las mayúsculas. Uno '
                                           'de relleno («N/A», «-», «To be filled by O.E.M.»...) se guarda vacío.')
    num_inventario = models.CharField('nº de inventario', max_length=50, blank=True,
                                      help_text='No se repite, aunque cambien las mayúsculas: ni en otra máquina ni en '
                                                'un periférico.')
    # los móviles y las tablets (identifican uno perdido o robado): 15 cifras con su dígito de control, sin repetirse
    imei = models.CharField('IMEI', max_length=20, blank=True,
                            help_text='Móviles y tablets: 15 cifras (se guardan sin espacios, guiones ni puntos). No '
                                      'se repite, tampoco en el IMEI 2 de otra.')
    imei_2 = models.CharField('IMEI 2', max_length=20, blank=True,
                              help_text='El segundo, en los móviles con dos SIM.')
    proveedor = models.ForeignKey('nucleo.Proveedor', models.PROTECT, null=True, blank=True, related_name='maquinas',
                                  verbose_name='proveedor',
                                  help_text='Quién la vendió o la mantiene (para la garantía).')
    fecha_compra = models.DateField('fecha de compra', null=True, blank=True)
    fin_garantia = models.DateField('fin de garantía', null=True, blank=True,
                                    help_text='Avisa de que caduca pronto con los días de aviso de Ajustes.')
    # máquina virtual
    host = models.ForeignKey('self', models.PROTECT, null=True, blank=True, related_name='alojadas',
                             limit_choices_to={'tipo': TipoMaquina.FISICA}, verbose_name='alojada en')
    # CPU, memoria y disco: los mismos en físicas y virtuales (en la base, MB; en la web y el Excel, GB)
    cpu = models.DecimalField('CPU', max_digits=6, decimal_places=2, null=True, blank=True, help_text='Núcleos o vCPU.')
    memoria_mb = models.PositiveBigIntegerField('memoria (MB)', null=True, blank=True,
                                                help_text='En MB; en el formulario y en el Excel, en GB.')
    disco_mb = models.PositiveBigIntegerField('disco (MB)', null=True, blank=True,
                                              help_text='En MB; en el formulario y en el Excel, en GB.')
    usuario_admin = models.CharField('usuario admin', max_length=100, blank=True,
                                     help_text='Cuenta de administrador local (no la contraseña).')
    # el software del catálogo que tiene instalado (una fila de aplicaciones.SoftwareInstalado por cada uno, con su
    # origen y desde cuándo); las URL de gestión, en Acceso
    software = models.ManyToManyField('aplicaciones.Software', through='aplicaciones.SoftwareInstalado',
                                      related_name='maquinas', blank=True, verbose_name='software',
                                      help_text='Del catálogo (Aplicaciones → Software). Lo que se marca aquí queda «A '
                                                'mano», desde hoy; lo que se desmarca se quita de su software '
                                                'instalado.')
    almacenamiento = models.CharField('almacenamiento', max_length=200, blank=True)
    entrada_gestor = models.CharField('entrada en el gestor de contraseñas', max_length=200, blank=True,
                                      help_text='Dónde están sus credenciales: la ruta o el título de la entrada en el '
                                                'gestor de contraseñas. Nunca la contraseña.')
    criticidad = models.CharField('criticidad', max_length=10, choices=Criticidad.choices, blank=True,
                                  help_text='Lo importante que es para la organización.')
    origen_alta = models.CharField('origen del alta', max_length=15, choices=OrigenAlta.choices, default=OrigenAlta.MANUAL,
                                   editable=False)
    # Con qué se lee por SNMP (o por API): «Probar» un perfil solo deja elegir las máquinas que lo tienen
    perfil_de_acceso = models.ForeignKey('descubrimiento.PerfilAcceso', models.SET_NULL, null=True, blank=True,
                                         related_name='maquinas', verbose_name='perfil de acceso',
                                         help_text='Para leerla por SNMP (o por API). Sus claves están en el perfil.')
    # adónde puede mandar la lectura las credenciales de su perfil (descubrimiento/probar.donde: su IP principal o, si
    # no tiene, su nombre), como lo dejó quien puede cambiar los perfiles: si cambia sin él (quien edita las máquinas o
    # las IPs, el escáner, una importación), no se le manda nada hasta que lo confirme (probar.comprueba_destino)
    destino_confirmado = models.CharField(
        'destino confirmado', max_length=150, blank=True, editable=False,
        help_text='Adónde se le mandan las credenciales de su perfil de acceso (su IP principal o, si no tiene, su '
                  'nombre), como lo dejó la administración. Si cambia, la lectura no se las manda hasta que se vuelva '
                  'a confirmar (Lecturas SNMP).')
    excluir_descubrimiento = models.BooleanField(
        'excluir del descubrimiento', default=False,
        help_text='El escáner no hace ping ni busca puertos en sus IPs (solo escucha ARP), y el descubrimiento no la lee '
                  'ni la cambia. Para equipos delicados (electromedicina, industriales) o que no se pueden leer.')
    etiquetas = models.ManyToManyField('nucleo.Etiqueta', blank=True, related_name='maquinas', verbose_name='etiquetas')
    # solo lo escribe el escáner (sus IPs, sus MACs vistas y el SNMP), y no cuenta como un cambio (@seguir)
    visto_por_ultima_vez = models.DateTimeField(
        'visto por última vez', null=True, blank=True, editable=False,
        help_text='La última vez que el descubrimiento la vio viva (por cualquiera de sus IPs o MACs, el SNMP o el '
                  'hipervisor).')

    objects = Maquinas.as_manager()

    URL = ''
    ICONO = 'ti-device-desktop'
    COPIABLE = True     # su nombre es el del equipo en la red: se copia a menudo
    MENU_POR_TIPO = True
    COLORES_ESTADO = {'activa': 'green', 'apagada': 'secondary', 'averiada': 'red', 'retirada': 'dark'}
    # las retiradas no salen en los desplegables de lo nuevo (FormularioBase._sin_retirados) ni en las listas de las
    # plantillas, ni, por defecto, en la lista de máquinas: la tarjeta «Relacionado» de otra ficha las cuenta
    # todas, y su enlace abre la lista con todas
    RETIRADOS = Q(estado='retirada')
    RETIRADO_COMO = 'retirada'
    LISTA_COMPLETA = 'estado=todas'
    # las únicas que el escáner pasa de Activa a Apagada y de vuelta (no hay un campo «Apagada automática»)
    LOS_TOCA_EL_ESCANER = Q(estado__in=('activa', 'apagada'), excluir_descubrimiento=False)
    # lo que la exportación añade a las columnas de su plantilla y la importación no lee: lo pone la aplicación
    # (el tipo de su categoría no se llama «Tipo» en la hoja: así se lee la columna «Física o virtual», por su campo)
    SOLO_EXPORTACION = [('Tipo de categoría', 'texto_tipo_categoria'), ('Visto por última vez', 'visto'),
                        ('Origen del alta', 'get_origen_alta_display')]
    # los campos personalizados de una categoría (CampoPersonalizado.categoria): en la hoja «Máquinas», los de todas
    # (importacion.automaticas.columnas_extra)
    CAMPOS_DE_TIPO = ('categoria', 'categoria')
    # la ubicación con su sede: la lista la enseña con ella delante; el responsable, con la suya (el filtro «Sede del
    # usuario»); el anfitrión con la suya y la de su ubicación (la sede calculada: sede_y_origen())
    RELACIONADOS = ('categoria', 'cluster', 'ip_principal', 'host__sede', 'host__ubicacion__sede', 'sede',
                    'ubicacion__sede', 'modelo__fabricante', 'sistema_operativo', 'responsable__sede', 'departamento',
                    'perfil_de_acceso')
    # la tarjeta «Relacionado» de la ficha de una persona y de un grupo de personas
    RELACIONADO_COMO = {'responsable': 'a su cargo', 'departamento': 'del departamento'}
    # la plantilla escribe y lee su ubicación por su ruta en su sede (ubicaciones.rutas), como la de una persona
    POR_SU_RUTA = ('ubicacion',)
    # la tarjeta «Responsable» de la ficha los enseña (con el departamento y la sede de la persona, y dónde están sus
    # credenciales); el software, su tarjeta «Software» (con su origen y desde cuándo)
    NO_FICHA = ('responsable', 'departamento', 'entrada_gestor', 'software')

    class Meta:
        ordering = ['nombre']
        verbose_name = 'máquina'
        verbose_name_plural = 'máquinas'
        constraints = [
            models.CheckConstraint(condition=Q(tipo='virtual') | Q(host__isnull=True),
                                   name='solo_las_virtuales_tienen_host',
                                   violation_error_message='Solo una máquina virtual puede estar alojada en otra.'),
            # La clave de una máquina es su nombre entre las que no están retiradas (un hostname se puede
            # volver a usar); el nº de inventario, cuando tiene valor (frente a los periféricos, en clean())
            models.UniqueConstraint(Lower('nombre'), condition=~Q(estado='retirada'), name='maquina_nombre_unico',
                                    violation_error_message='Ya hay una máquina sin retirar con ese nombre.'),
            models.UniqueConstraint(Lower('num_inventario'), condition=~Q(num_inventario=''),
                                    name='maquina_inventario_unico',
                                    violation_error_message='Ya hay una máquina con ese nº de inventario.'),
            # el nº de serie, entre los equipos físicos (también los retirados: es el mismo equipo) y cuando tiene valor
            # (sin los de relleno, que Maquina.clean() deja vacíos); en las virtuales no identifica: hay sistemas de
            # virtualización que les ponen a todas el de su anfitrión
            models.UniqueConstraint(Lower('num_serie'), condition=~Q(num_serie='') & ~Q(tipo='virtual'),
                                    name='maquina_serie_unico',
                                    violation_error_message='Ya hay un equipo físico con ese nº de serie.'),
            # los IMEI, cuando tienen valor (que el de una no sea el IMEI 2 de otra, en clean())
            models.UniqueConstraint(fields=['imei'], condition=~Q(imei=''), name='maquina_imei_unico',
                                    violation_error_message='Ya hay una máquina con ese IMEI.'),
            models.UniqueConstraint(fields=['imei_2'], condition=~Q(imei_2=''), name='maquina_imei_2_unico',
                                    violation_error_message='Ya hay una máquina con ese IMEI 2.'),
        ]

    def __str__(self):
        return self.nombre

    @classmethod
    def para_exportar(cls, objetos):
        """Lo que lee SOLO_EXPORTACION, para todas las filas a la vez: cuándo se vio cada una (visto())."""
        return objetos.annotate(visto=visto())

    def save(self, *args, **kwargs):
        """Al pasar a Retirada, la fecha de baja se pone sola (hoy) si está vacía; al salir de Retirada, se vacía (el
        historial guarda la de antes, como en las personas). Solo cuando cambia el estado de una máquina ya
        guardada: lo que se da de alta ya retirado entra como viene (no se inventa una fecha). El nombre y el nº de
        inventario, sin espacios a los lados (son su clave: _claves()); el nº de serie, también, y vacío si es de
        relleno (_serie()). Al ponerle perfil de acceso (solo lo hace quien puede cambiar los perfiles: el formulario
        y la importación lo comprueban), su destino de ahora queda confirmado; al cambiárselo, también, si el de antes
        lo estaba (uno que cambió otro sigue por confirmar); al quitarlo, ninguno
        (descubrimiento/probar.comprueba_destino)."""
        from .catalogo import serie_util
        campos = kwargs.get('update_fields')
        self.nombre, self.num_inventario = (self.nombre or '').strip(), (self.num_inventario or '').strip()
        self.num_serie = serie_util(self.num_serie)
        self.imei, self.imei_2 = normaliza_imei(self.imei), normaliza_imei(self.imei_2)
        # una virtual alojada está en el clúster de su anfitrión: se copia, no se elige
        if self.host_id and self.tipo == TipoMaquina.VIRTUAL and (campos is None or {'host', 'cluster'} & set(campos)):
            self.cluster_id = Maquina.objects.filter(pk=self.host_id).values_list('cluster_id', flat=True).first()
            if campos is not None:
                kwargs['update_fields'] = campos = {*campos, 'cluster'}
        antes = None
        if self.pk and (campos is None or {'estado', 'perfil_de_acceso'} & set(campos)):
            antes = Maquina.objects.select_related('ip_principal').filter(pk=self.pk).first()
        if antes is not None and (campos is None or 'estado' in campos):
            retirada = EstadoMaquina.RETIRADA
            if antes.estado != self.estado and retirada in (antes.estado, self.estado):
                if self.estado == retirada:
                    self.fecha_baja = self.fecha_baja or timezone.localdate()
                else:
                    self.fecha_baja = None
                if campos is not None:
                    kwargs['update_fields'] = {*kwargs['update_fields'], 'fecha_baja'}
        perfil_antes = antes.perfil_de_acceso_id if antes is not None else None
        if (campos is None or 'perfil_de_acceso' in campos) and self.perfil_de_acceso_id != perfil_antes:
            from descubrimiento.probar import destino_por_confirmar, donde
            if not self.perfil_de_acceso_id:
                self.destino_confirmado = ''
            elif perfil_antes is None or destino_por_confirmar(antes) is None:
                self.destino_confirmado = donde(self)
            else:
                # el de antes estaba por confirmar (lo cambió otro): cambiarle el perfil no lo confirma, sigue
                # esperando a que alguien lo mire (Lecturas SNMP)
                self.destino_confirmado = antes.destino_confirmado
            if campos is not None:
                kwargs['update_fields'] = {*kwargs['update_fields'], 'destino_confirmado'}
        super().save(*args, **kwargs)
        if self.tipo == TipoMaquina.FISICA and (campos is None or 'cluster' in campos):
            self.lleva_su_cluster_a_sus_virtuales()

    def lleva_su_cluster_a_sus_virtuales(self):
        """Sus virtuales, en su clúster: al cambiar el de un anfitrión, cambia el de las suyas (cada una, con su
        historial: lo apuntan los triggers)."""
        otras = self.alojadas.filter(tipo=TipoMaquina.VIRTUAL).exclude(
            **({'cluster_id': self.cluster_id} if self.cluster_id else {'cluster__isnull': True}))
        otras.update(cluster_id=self.cluster_id)

    def icono(self):
        """(icono, color): el de su categoría; los hipervisores, el logo de la plataforma de su clúster."""
        return iconos.de_maquina(self)

    @property
    def tipo_categoria(self):
        """De usuario, servidor, comunicaciones y seguridad o dispositivo: el tipo de su categoría (se calcula)."""
        return self.categoria.tipo if self.categoria_id else ''

    def texto_tipo_categoria(self):
        """El tipo de su categoría como se ve («De usuario»): la ficha y la exportación (solo se exporta)."""
        return TipoCategoria(self.categoria.tipo).label if self.categoria_id else ''

    def sede_y_origen(self):
        """(sede, de dónde sale): la propia ('') o, si está vacía, la de su ubicación, la de su anfitrión o la de la
        ubicación de su anfitrión (SEDE_CALCULADA, la misma regla que con_sede()); (None, '') si no hay ninguna. Con
        RELACIONADOS, sin consultas."""
        for camino in SEDE_CALCULADA:
            objeto = self
            for paso in camino.split('__'):
                objeto = getattr(objeto, paso) if objeto is not None and getattr(objeto, f'{paso}_id') else None
            if objeto is not None:
                return objeto, DE_DONDE_LA_SEDE[camino]
        return None, ''

    def html_cpu(self):
        """Sin ceros de sobra, con el separador decimal de Ajustes: «4», «2,5»."""
        from nucleo.formato import numero
        return numero(self.cpu.normalize()) if self.cpu is not None else ''

    def html_memoria_mb(self):
        """En la ficha, en GB (se guarda en MB): «12,5 GB»."""
        return recursos.texto_gb(self.memoria_mb)

    def html_disco_mb(self):
        return recursos.texto_gb(self.disco_mb)

    def html_sistema_operativo(self):
        """El sistema operativo del catálogo con el logo de su marca (o de su familia) delante, en la lista y en la
        ficha."""
        so = self.sistema_operativo
        if so is None:
            return ''
        return format_html('{}{}', iconos.html(*so.icono(), clase='me-1'), so)

    def html_fin_garantia(self):
        """Con su aviso si caduca pronto (los días de aviso de Ajustes) o ya ha vencido."""
        return html_garantia(self.fin_garantia)

    @property
    def situacion_garantia(self):
        return situacion_garantia(self.fin_garantia)

    def url_de_garantia(self):
        """La página de la garantía en la web de su fabricante, con su nº de serie (Fabricante.url_de_garantia: solo
        http o https), o ''."""
        if not self.modelo_id or not self.num_serie:
            return ''
        return self.modelo.fabricante.url_de_garantia(self.num_serie)

    def clean(self):
        errores = self._claves()
        errores.update(self._imeis())
        if self.fecha_compra and self.fin_garantia and self.fin_garantia < self.fecha_compra:
            errores['fin_garantia'] = 'La garantía acaba antes de la compra.'
        if self.host_id and self.pk and self.host_id == self.pk:
            errores['host'] = 'Una máquina no puede estar alojada en sí misma.'
        elif self.host_id and self.tipo != TipoMaquina.VIRTUAL:
            errores['host'] = 'Solo una máquina virtual puede estar alojada en otra.'
        elif self.host_id and self._host_nuevo():
            host = Maquina.objects.select_related('categoria').filter(pk=self.host_id).first()
            if host is not None and (host.tipo != TipoMaquina.FISICA or host.tipo_categoria != TipoCategoria.SERVIDOR):
                errores['host'] = (f'«{host}» no es un equipo físico de una categoría de tipo Servidor: solo en uno de '
                                   'esos se puede alojar una máquina virtual.')
        if self.ubicacion_id:
            if not self.sede_id:
                self.sede_id = self.ubicacion.sede_id
            elif self.ubicacion.sede_id != self.sede_id:
                errores['ubicacion'] = 'Esa ubicación es de otra sede.'
        if self.ip_principal_id:
            ip = self.ip_principal
            if not self.pk or ip.maquina_id != self.pk:
                errores['ip_principal'] = 'Tiene que ser una IP de esta máquina.'
        if self.perfil_de_acceso_id and self.perfil_de_acceso.es_hipervisor:
            errores['perfil_de_acceso'] = (f'«{self.perfil_de_acceso}» es de la '
                                           f'{self.perfil_de_acceso.get_tipo_display()}: va en el clúster (que lee sus '
                                           'hosts y sus virtuales), no en una máquina.')
        elif self.perfil_de_acceso_id and self.perfil_de_acceso.es_redfish:
            errores['perfil_de_acceso'] = (f'«{self.perfil_de_acceso}» es de Redfish: va en la gestión remota de los '
                                           'servidores («Apps encontradas»), no en una máquina.')
        if errores:
            raise ValidationError(errores)

    def _host_nuevo(self):
        """¿Cambia «Alojada en» (o es nueva)? La que ya estaba alojada en algo que hoy no se deja elegir (otra virtual,
        un equipo que no es un servidor) se puede seguir editando: la lista la comprobación de datos
        (comprobaciones.py)."""
        if not self.pk:
            return True
        return Maquina.objects.filter(pk=self.pk).values_list('host_id', flat=True).first() != self.host_id

    def _claves(self):
        """El nombre (sin espacios a los lados) no lo tiene otra máquina sin retirar; el nº de inventario, ni otra
        máquina ni un periférico (sin mayúsculas ni espacios); y el nº de serie, ni otro equipo físico (_serie()), con
        un mensaje que dice cuál: {campo: mensaje}."""
        from django.apps import apps
        errores = {}
        self.nombre = (self.nombre or '').strip()
        if self.nombre and self.estado != EstadoMaquina.RETIRADA:
            otra = (Maquina.objects.exclude(Maquina.RETIRADOS).filter(nombre__iexact=self.nombre)
                    .exclude(pk=self.pk).order_by('pk').first())
            if otra is not None:
                errores['nombre'] = (f'Ya hay otra máquina sin retirar que se llama «{otra}» (las mayúsculas no '
                                     'cuentan): cambia el nombre de una de las dos.')
        self.num_inventario = (self.num_inventario or '').strip()
        if self.num_inventario:
            otra = con_inventario(Maquina.objects.exclude(pk=self.pk), self.num_inventario)
            periferico = None if otra else con_inventario(apps.get_model('perifericos', 'Periferico').objects,
                                                          self.num_inventario)
            if otra is not None:
                errores['num_inventario'] = f'Ese nº de inventario es de la máquina «{otra}».'
            elif periferico is not None:
                errores['num_inventario'] = f'Ese nº de inventario es del periférico «{periferico}».'
        errores.update(self._serie())
        return errores

    def _serie(self):
        """El nº de serie sin espacios a los lados, vacío si es de relleno, y que no lo tenga otro equipo físico (sin
        mirar mayúsculas; también uno retirado, que es el mismo equipo): {campo: mensaje}. En las virtuales se puede
        repetir."""
        from .catalogo import serie_util
        self.num_serie = serie_util(self.num_serie)
        if not self.num_serie or self.tipo == TipoMaquina.VIRTUAL:
            return {}
        otra = (Maquina.objects.exclude(tipo=TipoMaquina.VIRTUAL).filter(num_serie__iexact=self.num_serie)
                .exclude(pk=self.pk).order_by('pk').first())
        if otra is None:
            return {}
        retirada = ' (retirada)' if otra.estado == EstadoMaquina.RETIRADA else ''
        return {'num_serie': f'Ese nº de serie es de la máquina «{otra}»{retirada}: si es el mismo equipo, cambia esa '
                             'en vez de dar de alta otra.'}

    def _imeis(self):
        """Los dos IMEI, sin espacios, guiones ni puntos: 15 cifras con su dígito de control, distintos entre sí y que
        no tenga otra máquina ni como IMEI ni como IMEI 2: {campo: mensaje}."""
        errores = {}
        self.imei, self.imei_2 = normaliza_imei(self.imei), normaliza_imei(self.imei_2)
        for campo in ('imei', 'imei_2'):
            valor = getattr(self, campo)
            if not valor:
                continue
            if not imei_valido(valor):
                errores[campo] = ('Tiene que tener 15 cifras, con su dígito de control al final (el IMEI se ve con '
                                  '*#06#).')
                continue
            otra = (Maquina.objects.filter(Q(imei=valor) | Q(imei_2=valor)).exclude(pk=self.pk).order_by('pk')
                    .first())
            if otra is not None:
                cual = 'IMEI' if otra.imei == valor else 'IMEI 2'
                errores[campo] = f'Ese IMEI es el {cual} de la máquina «{otra}».'
        if self.imei and self.imei == self.imei_2 and 'imei_2' not in errores:
            errores['imei_2'] = 'Es el mismo que el IMEI: déjalo vacío si solo tiene uno.'
        return errores

    def pestanas_extra(self):
        from red.fichas import pestana_puertos
        pestanas = [('ips', 'IPs', reverse('maquinas:maquina_ips', args=[self.pk]), self.ips.count()),
                    ('macs', 'MACs', reverse('maquinas:maquina_macs', args=[self.pk]), self.macs.count()),
                    pestana_puertos(self),
                    ('licencias', 'Licencias', reverse('licencias:asignacionlicencia_lista')
                      + f'?maquina={self.pk}&vigencia=vigentes',
                     self.asignaciones_licencia.vigentes().count())]
        # certificados, solo en las máquinas que tienen alguno (casi todas son PCs y VDI)
        certificados = self.certificados.count()
        if certificados:
            pestanas.append(('certificados', 'Certificados',
                             reverse('certificados:certificado_lista') + f'?maquinas={self.pk}', certificados))
        # puertos de red: en los equipos de red y en las que ya tienen alguno (conexiones/equipos.py)
        from conexiones.equipos import pestanas as de_conexiones
        pestanas += de_conexiones(self)
        return pestanas

    def direcciones_mac(self):
        """Sus MACs (las que el escáner espera ver en sus IPs)."""
        return set(self.macs.values_list('direccion', flat=True))


class TipoAcceso(models.TextChoices):
    WEB = 'web', 'Web'
    SSH = 'ssh', 'SSH'
    RDP = 'rdp', 'RDP'
    GESTION = 'gestion', 'iDRAC / iLO / IPMI'
    CONSOLA = 'consola', 'Consola del hipervisor'
    API = 'api', 'API'
    OTRO = 'otro', 'Otro'


@seguir()
class Acceso(Base):
    """Cada forma de entrar a gestionar una máquina: puede tener varias (un servidor con su web, su SSH y su iDRAC).
    Sin contraseñas: las credenciales van en el gestor de contraseñas."""
    maquina = models.ForeignKey(Maquina, models.CASCADE, related_name='accesos', verbose_name='máquina')
    tipo = models.CharField('tipo de acceso', max_length=10, choices=TipoAcceso.choices)
    direccion = models.CharField('URL o dirección', max_length=300,
                                 help_text='Con el protocolo y el puerto: https://192.0.2.5:8443, ssh://srv-web...')
    ip = models.ForeignKey('red.DireccionIP', models.SET_NULL, null=True, blank=True, related_name='accesos',
                           verbose_name='IP', help_text='La IP del acceso, si es una de la máquina (la del iDRAC lo es).')
    descripcion = models.CharField('descripción', max_length=200, blank=True)

    URL = 'accesos'
    ICONO = 'ti-plug-connected'
    RELACIONADOS = ('maquina', 'ip')
    CLAVE_NATURAL = ('maquina', 'direccion')
    # en su plantilla, la IP se busca entre las de la máquina de la fila (ReglaFormulario.busca)
    BUSCA_DENTRO = {'ip': 'maquina'}

    class Meta:
        ordering = ['maquina__nombre', 'tipo', 'direccion']
        verbose_name = 'acceso'
        verbose_name_plural = 'accesos'
        constraints = [models.UniqueConstraint(fields=['maquina', 'direccion'], name='acceso_unico_por_maquina',
                                               violation_error_message='Esa máquina ya tiene ese acceso.')]

    def __str__(self):
        return f'{self.get_tipo_display()} · {self.direccion}'

    @property
    def es_enlace(self):
        """Se puede abrir en el navegador (http o https)."""
        return self.direccion.lower().startswith(('http://', 'https://'))

    def clean(self):
        if self.ip_id and self.maquina_id and self.ip.maquina_id != self.maquina_id:
            raise ValidationError({'ip': 'Tiene que ser una IP de esta máquina.'})


class MACs(models.QuerySet):
    """Las MACs, y con_tarjeta(): con el catálogo de fabricantes leído una vez para todas las que se lean (el
    fabricante de la tarjeta de cada una, sin una consulta por fila, también fuera de una petición: la exportación)."""
    _con_tarjeta = False

    def con_tarjeta(self):
        objetos = self._chain()
        objetos._con_tarjeta = True
        return objetos

    def _clone(self):
        objetos = super()._clone()
        objetos._con_tarjeta = self._con_tarjeta
        return objetos

    def _fetch_all(self):
        leidas = self._result_cache is not None
        super()._fetch_all()
        if self._con_tarjeta and not leidas:
            from .catalogo import Fabricantes
            fabricantes = Fabricantes()
            for mac in self._result_cache:
                if isinstance(mac, MAC):
                    mac._fabricantes = fabricantes


@seguir()
class MAC(Base):
    direccion = MacField('dirección MAC', unique=True)
    maquina = models.ForeignKey(Maquina, models.SET_NULL, null=True, blank=True, related_name='macs',
                                verbose_name='máquina')
    descripcion = models.CharField('descripción', max_length=200, blank=True)

    URL = 'macs'
    COPIABLE = True
    ICONO = 'ti-fingerprint'
    RELACIONADOS = ('maquina',)
    # al exportar (la importación no los lee): el fabricante, por los primeros dígitos de la MAC
    # (nucleo/fabricantes.py), y el del catálogo que casa con él (el de la tarjeta)
    SOLO_EXPORTACION = [('Fabricante', 'fabricante'), ('Fabricante de la tarjeta', 'fabricante_de_la_tarjeta')]

    objects = MACs.as_manager()

    class Meta:
        ordering = ['direccion']
        verbose_name = 'MAC'
        verbose_name_plural = 'MACs'

    def __str__(self):
        return self.direccion.upper() if self.direccion else ''

    @property
    def fabricante(self):
        """Por los primeros dígitos de la MAC: «Cisco Systems, Inc», «MAC aleatoria o local» o ''."""
        from nucleo.fabricantes import fabricante
        return fabricante(self.direccion)
    @classmethod
    def para_exportar(cls, objetos):
        """Lo que lee SOLO_EXPORTACION, para todas las filas a la vez: el catálogo de fabricantes, una vez."""
        return objetos.con_tarjeta()

    def fabricante_de_la_tarjeta(self, prefijos=None):
        """El fabricante de su tarjeta: el del catálogo (Fabricante) que casa con el que dicen sus
        primeros dígitos (la lista de arp-scan), o ese texto si no casa con ninguno; '' si no se sabe. El catálogo, una
        vez por petición o por lista (MACs.con_tarjeta). prefijos: {6 cifras: texto}, en las pruebas."""
        from nucleo.peticion import una_vez

        from . import catalogo
        fabricantes = getattr(self, '_fabricantes', None) or una_vez('fabricantes', catalogo.Fabricantes)
        return catalogo.de_la_tarjeta(self.direccion, fabricantes, prefijos)

    def html_direccion(self):
        """En su ficha, con el fabricante de su tarjeta detrás (enlazado, si es uno del catálogo)."""
        fabricante = self.fabricante_de_la_tarjeta()
        if not fabricante:
            return str(self)
        if isinstance(fabricante, models.Model):
            fabricante = format_html('<a href="{}">{}</a>', fabricante.get_absolute_url(), fabricante)
        return format_html('<span class="font-monospace">{}</span> <span class="text-secondary">· tarjeta de {}</span>',
                           str(self), fabricante)
