"""
Máquinas: equipos físicos y máquinas virtuales en una sola tabla (el supertipo "Máquina" del diagrama ER),
con sus MACs, y los catálogos que usan (categorías, fabricantes, modelos, clústeres).
"""
import re

from django.core.exceptions import ValidationError
from django.db import models
from django.db.models import Q
from django.urls import reverse
from django.utils.html import format_html

from nucleo import iconos
from nucleo.campos import MacField
from nucleo.historial import seguir
from nucleo.models import Base


@seguir()
class Fabricante(Base):
    nombre = models.CharField('nombre', max_length=100, unique=True)

    URL = 'fabricantes'
    ICONO = 'ti-building-factory-2'

    class Meta:
        ordering = ['nombre']
        verbose_name = 'fabricante'
        verbose_name_plural = 'fabricantes'

    def __str__(self):
        return self.nombre


@seguir()
class Modelo(Base):
    fabricante = models.ForeignKey(Fabricante, models.PROTECT, related_name='modelos', verbose_name='fabricante')
    nombre = models.CharField('modelo', max_length=100)
    part_number = models.CharField('part number', max_length=100, blank=True,
                                   help_text='La referencia exacta del fabricante (lo que se pide al comprar uno igual).')

    URL = 'modelos'
    ICONO = 'ti-cpu'
    RELACIONADOS = ('fabricante',)

    class Meta:
        ordering = ['fabricante__nombre', 'nombre']
        verbose_name = 'modelo de equipo'
        verbose_name_plural = 'modelos de equipo'
        constraints = [models.UniqueConstraint(fields=['fabricante', 'nombre'], name='modelo_unico_por_fabricante',
                                               violation_error_message='Ese fabricante ya tiene un modelo con ese nombre.')]

    def __str__(self):
        return f'{self.fabricante} {self.nombre}'


class TipoCategoria(models.TextChoices):
    USUARIO = 'usuario', 'De usuario'
    SERVIDOR = 'servidor', 'Servidor'
    DISPOSITIVO = 'dispositivo', 'Dispositivo'


# tipo de categoría -> sección del menú en la que salen sus categorías
SECCIONES = {'usuario': 'Máquinas de usuario', 'servidor': 'Servidores', 'dispositivo': 'Dispositivos'}
NO_VALE_EN_EXCEL = re.compile(r'[\[\]:*?/\\]')


@seguir()
class CategoriaMaquina(Base):
    """
    El catálogo de categorías de cada organización (Portátil, Surface, Hipervisor, Switch...). Cada categoría sale en
    el menú, bajo la sección de su tipo, tiene su icono y su plantilla de importación (una hoja con su nombre).
    """
    nombre = models.CharField('categoría', max_length=31, unique=True,
                              help_text='Sale en el menú y es el nombre de su hoja en la plantilla de Excel.')
    tipo = models.CharField('tipo', max_length=12, choices=TipoCategoria.choices,
                            help_text='La sección del menú: de usuario, servidores o dispositivos.')
    icono_propio = models.CharField('icono', max_length=40, blank=True,
                                    help_text='Un icono de Tabler Icons (por ejemplo ti-device-laptop). Vacío: el que '
                                              'ya conoce la aplicación por su nombre o, si no, el de su tipo.')
    descripcion = models.CharField('descripción', max_length=200, blank=True)

    URL = 'categorias'
    ICONO = 'ti-category'

    class Meta:
        ordering = ['nombre']
        verbose_name = 'categoría de máquina'
        verbose_name_plural = 'categorías de máquina'

    def __str__(self):
        return self.nombre

    def clean(self):
        if self.nombre and NO_VALE_EN_EXCEL.search(self.nombre):
            raise ValidationError({'nombre': 'No puede llevar [ ] : * ? / \\ (es el nombre de su hoja de Excel).'})
        if self.icono_propio and not re.fullmatch(r'ti-[a-z0-9-]+', self.icono_propio):
            raise ValidationError({'icono_propio': 'Tiene que ser el nombre de un icono de Tabler: ti-...'})

    def icono(self):
        """El icono que llevan sus máquinas (físicas; las virtuales llevan la caja salvo que tenga uno propio)."""
        return iconos.de_categoria(self, 'fisica'), None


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

    URL = 'clusteres'
    ICONO = 'ti-server-2'
    COLORES_ESTADO = {'activo': 'green', 'retirado': 'red'}
    RELACIONADOS = ('sede',)

    class Meta:
        ordering = ['nombre']
        verbose_name = 'clúster'
        verbose_name_plural = 'clústeres'

    def __str__(self):
        return self.nombre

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
    PLANIFICADA = 'planificada', 'Planificada'
    PREPARACION = 'preparacion', 'En preparación'
    AVERIADA = 'averiada', 'Averiada'
    ALMACEN = 'almacen', 'En almacén'
    PAUSADA = 'pausada', 'Pausada'
    RETIRANDOSE = 'retirandose', 'Retirándose'


@seguir()
class Maquina(Base):
    tipo = models.CharField('física o virtual', max_length=10, choices=TipoMaquina.choices, default=TipoMaquina.FISICA)
    nombre = models.CharField('nombre', max_length=150, db_index=True)
    estado = models.CharField('estado', max_length=20, choices=EstadoMaquina.choices, default=EstadoMaquina.ACTIVA)
    categoria = models.ForeignKey(CategoriaMaquina, models.PROTECT, null=True, blank=True, related_name='maquinas',
                                  verbose_name='categoría')
    descripcion = models.CharField('descripción', max_length=200, blank=True)
    sistema_operativo = models.CharField('sistema operativo', max_length=100, blank=True)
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
    num_serie = models.CharField('nº de serie', max_length=100, blank=True)
    num_inventario = models.CharField('nº de inventario', max_length=50, blank=True)
    fecha_compra = models.DateField('fecha de compra', null=True, blank=True)
    fin_garantia = models.DateField('fin de garantía', null=True, blank=True)
    ram_gb = models.PositiveIntegerField('RAM (GB)', null=True, blank=True)
    disco_gb = models.PositiveIntegerField('disco (GB)', null=True, blank=True)
    # máquina virtual
    host = models.ForeignKey('self', models.PROTECT, null=True, blank=True, related_name='alojadas',
                             limit_choices_to={'tipo': TipoMaquina.FISICA}, verbose_name='alojada en')
    vcpus = models.DecimalField('vCPU', max_digits=6, decimal_places=2, null=True, blank=True)
    memoria_mb = models.PositiveIntegerField('memoria (MB)', null=True, blank=True)
    disco_mb = models.PositiveIntegerField('disco (MB)', null=True, blank=True)
    usuario_admin = models.CharField('usuario admin', max_length=100, blank=True,
                                     help_text='Cuenta de administrador local (no la contraseña).')
    # software y acceso (las URL de gestión, en Acceso)
    software = models.TextField('software', blank=True)
    almacenamiento = models.CharField('almacenamiento', max_length=200, blank=True)
    credenciales_ok = models.BooleanField('credenciales admin OK', default=False,
                                          help_text='Las credenciales de administrador están en el gestor de contraseñas y funcionan.')
    criticidad = models.CharField('criticidad', max_length=10, choices=Criticidad.choices, blank=True,
                                  help_text='Lo importante que es para la organización.')
    origen_alta = models.CharField('origen del alta', max_length=15, choices=OrigenAlta.choices, default=OrigenAlta.MANUAL,
                                   editable=False)
    excluir_descubrimiento = models.BooleanField(
        'excluir del descubrimiento', default=False,
        help_text='El escáner no hace ping ni busca puertos en sus IPs (solo escucha ARP), y el descubrimiento no la lee '
                  'ni la cambia. Para equipos delicados (electromedicina, industriales) o que no se pueden leer.')
    etiquetas = models.ManyToManyField('nucleo.Etiqueta', blank=True, related_name='maquinas', verbose_name='etiquetas')

    URL = ''
    ICONO = 'ti-device-desktop'
    COPIABLE = True     # su nombre es el del equipo en la red: se copia a menudo
    MENU_POR_TIPO = True
    PREFETCH = ('asignaciones__contacto', 'asignaciones__rol')
    COLORES_ESTADO = {'activa': 'green', 'apagada': 'secondary', 'planificada': 'cyan', 'preparacion': 'blue',
                      'averiada': 'red', 'almacen': 'purple', 'pausada': 'yellow', 'retirandose': 'orange'}
    # la ubicación con su sede: la lista la enseña con ella delante
    RELACIONADOS = ('categoria', 'cluster', 'ip_principal', 'host', 'sede', 'ubicacion__sede', 'modelo__fabricante')

    class Meta:
        ordering = ['nombre']
        verbose_name = 'máquina'
        verbose_name_plural = 'máquinas'
        constraints = [
            models.CheckConstraint(condition=Q(tipo='virtual') | Q(host__isnull=True),
                                   name='solo_las_virtuales_tienen_host',
                                   violation_error_message='Solo una máquina virtual puede estar alojada en otra.'),
        ]

    def __str__(self):
        return self.nombre

    def icono(self):
        """(icono, color): el de su categoría; los hipervisores, el logo de la plataforma de su clúster."""
        return iconos.de_maquina(self)

    @property
    def tipo_categoria(self):
        """De usuario, servidor o dispositivo: el tipo de su categoría (se calcula)."""
        return self.categoria.tipo if self.categoria_id else ''

    def html_sistema_operativo(self):
        """El sistema operativo con el logo de su marca delante, si se reconoce (en la lista y en la ficha)."""
        logo = iconos.de_sistema(self.sistema_operativo)
        if not logo:
            return self.sistema_operativo
        return format_html('{}{}', iconos.html(*logo, clase='me-1'), self.sistema_operativo)

    def clean(self):
        errores = {}
        if self.host_id and self.pk and self.host_id == self.pk:
            errores['host'] = 'Una máquina no puede estar alojada en sí misma.'
        elif self.host_id and self.tipo != TipoMaquina.VIRTUAL:
            errores['host'] = 'Solo una máquina virtual puede estar alojada en otra.'
        if self.ubicacion_id:
            if not self.sede_id:
                self.sede_id = self.ubicacion.sede_id
            elif self.ubicacion.sede_id != self.sede_id:
                errores['ubicacion'] = 'Esa ubicación es de otra sede.'
        if self.ip_principal_id:
            ip = self.ip_principal
            if not self.pk or ip.maquina_id != self.pk:
                errores['ip_principal'] = 'Tiene que ser una IP de esta máquina.'
        if errores:
            raise ValidationError(errores)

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

    def usuarios(self):
        """Logins de las personas asignadas con el rol "Usuario" (usa lo precargado en las listas)."""
        return [a.contacto for a in self.asignaciones.all() if a.rol.nombre == 'Usuario']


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
                                 help_text='Con el protocolo y el puerto: https://10.20.0.5:8443, ssh://srv-web...')
    ip = models.ForeignKey('red.DireccionIP', models.SET_NULL, null=True, blank=True, related_name='accesos',
                           verbose_name='IP', help_text='La IP del acceso, si es una de la máquina (la del iDRAC lo es).')
    descripcion = models.CharField('descripción', max_length=200, blank=True)

    URL = 'accesos'
    ICONO = 'ti-plug-connected'
    RELACIONADOS = ('maquina', 'ip')
    CLAVE_NATURAL = ('maquina', 'direccion')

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
    # al exportar (la importación no la lee): el fabricante, por los primeros dígitos de la MAC (nucleo/fabricantes.py)
    SOLO_EXPORTACION = [('Fabricante', 'fabricante')]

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
