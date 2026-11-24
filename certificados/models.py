"""
Certificados (sobre todo SSL/TLS): cuándo caducan, en qué máquinas están instalados y qué aplicaciones los usan.
La clave privada no se guarda aquí: solo dónde está. El estado (en vigor, caduca pronto, caducado) se calcula con
la fecha de caducidad (nucleo/caducidad.py); el de renovación automática, mientras no caduca, solo avisa en azul y no
sale en las pendientes de Inicio.

El nº de serie y la huella SHA-256 se guardan normalizados (en mayúsculas, sin «:», espacios ni guiones) para que el
mismo certificado se reconozca lo escriba quien lo escriba. Un certificado se distingue por su huella o, sin ella, por
su nombre (CN, sin mayúsculas), su caducidad y su nº de serie (vacío cuenta como uno más): en la base y sin inventar
nada. La renovación apunta al que sustituye (Sustituye a), que al guardarla pasa solo a Retirado. El Origen
dice quién lo dio de alta: una persona (A mano: la web y la importación) o el escáner, y no se cambia.

Qué nombres cubre, como en los navegadores: su CN o uno de sus otros nombres (SAN), y un comodín vale por una
sola parte del nombre. La aplicación lo usa para saber cuál es el certificado de su URL.
"""
import ipaddress
import re

from django.contrib.postgres.fields import ArrayField
from django.core.exceptions import ValidationError
from django.core.validators import RegexValidator
from django.db import models
from django.db.models import Q
from django.db.models.functions import Lower
from django.utils import timezone

from nucleo.caducidad import Caduca
from nucleo.historial import seguir
from nucleo.models import _TAL_CUAL, Base


class TipoCertificado(models.TextChoices):
    SERVIDOR = 'servidor', 'Servidor (SSL/TLS)'
    CLIENTE = 'cliente', 'Cliente o sede electrónica'
    FIRMA = 'firma', 'Firma'
    OTRO = 'otro', 'Otro'


class Renovacion(models.TextChoices):
    MANUAL = 'manual', 'Manual'
    AUTOMATICA = 'automatica', "Automática (ACME, Let's Encrypt…)"


class OrigenCertificado(models.TextChoices):
    A_MANO = 'a_mano', 'A mano'
    ESCANER = 'escaner', 'Escáner'


# lo que separa las cifras de un nº de serie o una huella al copiarlos («0a:1b», «0A 1B», «0A-1B»)
SEPARADORES_HEX = re.compile(r'[\s:\-]+')
LARGO_HUELLA = 64           # SHA-256: 32 bytes, 64 cifras hexadecimales


def normaliza_hex(texto):
    """«0a:1b 2c-3d» → «0A1B2C3D»: el nº de serie y la huella, en mayúsculas y sin «:», espacios ni guiones."""
    return SEPARADORES_HEX.sub('', texto or '').upper()


def es_hex(texto):
    return bool(re.fullmatch(r'[0-9A-F]+', texto))


NO_LEIDO = object()         # un campo que no se leyó de la base (.only(), .defer())
MINIMO_BUSCAR_HEX = 6       # cifras para buscar por un trozo del nº de serie o de la huella


def nombre_para_comparar(texto):
    """Un nombre de máquina para compararlo: sin espacios a los lados, en minúsculas y sin el punto del final
    («Intranet.Example.org.» → «intranet.example.org»)."""
    return (texto or '').strip().lower().rstrip('.')


def como_ip(texto):
    """La IP que es ese nombre (IPv4 o IPv6, también entre corchetes), o None si no es una IP."""
    try:
        return ipaddress.ip_address(texto.strip('[]'))
    except ValueError:
        return None


@seguir()
class Certificado(Caduca, Base):
    nombre_comun = models.CharField('nombre (CN)', max_length=255,
                                    help_text='Dominio principal: «intranet.example.org» o «*.example.org».')
    otros_nombres = ArrayField(models.CharField(max_length=255), verbose_name='otros nombres (SAN)', blank=True,
                               default=list, help_text='Separados por comas.')
    tipo = models.CharField('tipo', max_length=10, choices=TipoCertificado.choices, default=TipoCertificado.SERVIDOR)
    emisor = models.CharField('emisor (CA)', max_length=150, blank=True,
                              help_text="Sectigo, FNMT, Let's Encrypt, autofirmado, CA interna…")
    inicio = models.DateField('válido desde', null=True, blank=True)
    caducidad = models.DateField('caduca')
    renovacion = models.CharField(
        'renovación', max_length=10, choices=Renovacion.choices, default=Renovacion.MANUAL,
        help_text='Automática: mientras no caduca, su «Caduca pronto» es un aviso suave (en azul) y no sale en las '
                  'pendientes de Inicio. Si llega a caducar, avisa como cualquier otro.')
    num_serie = models.CharField(
        'nº de serie', max_length=100, blank=True,
        validators=[RegexValidator(r'^[0-9A-F]+$', 'El nº de serie son cifras hexadecimales (0-9 y A-F).')],
        help_text='En hexadecimal; se guarda en mayúsculas y sin «:», espacios ni guiones.')
    huella = models.CharField(
        'huella SHA-256', max_length=LARGO_HUELLA, blank=True,
        validators=[RegexValidator(rf'^[0-9A-F]{{{LARGO_HUELLA}}}$',
                                   'La huella SHA-256 son 64 cifras hexadecimales (0-9 y A-F).')],
        help_text='64 cifras hexadecimales, con «:» o espacios o sin ellos; se guarda sin separadores. Distingue al '
                  'certificado de cualquier otro.')
    donde_clave = models.CharField('dónde está la clave privada', max_length=200, blank=True,
                                   help_text='La clave no se guarda aquí.')
    proveedor = models.ForeignKey('nucleo.Proveedor', models.PROTECT, null=True, blank=True,
                                  related_name='certificados', verbose_name='proveedor', help_text='Quién lo vende.')
    contrato = models.CharField('nº de contrato o pedido', max_length=100, blank=True)
    # el importe, con la moneda y el separador de Ajustes
    importe_anual = models.DecimalField('importe anual', max_digits=10, decimal_places=2, null=True, blank=True)
    responsable = models.ForeignKey('personas.Contacto', models.SET_NULL, null=True, blank=True,
                                    related_name='certificados_a_cargo', verbose_name='responsable')
    documentacion = models.CharField('documentación', max_length=500, blank=True)
    retirado = models.BooleanField('retirado', default=False, help_text='Ya no se usa ni se renueva.')
    maquinas = models.ManyToManyField('maquinas.Maquina', blank=True, related_name='certificados',
                                      verbose_name='instalado en')
    aplicaciones = models.ManyToManyField('aplicaciones.Aplicacion', blank=True, related_name='certificados',
                                          verbose_name='lo usan')
    etiquetas = models.ManyToManyField('nucleo.Etiqueta', blank=True, related_name='certificados', verbose_name='etiquetas')
    # lo pone quien lo da de alta: la web y la importación, A mano; la lectura de los puertos HTTPS, Escáner
    origen = models.CharField('origen', max_length=10, choices=OrigenCertificado.choices,
                              default=OrigenCertificado.A_MANO, editable=False)
    sustituye_a = models.ForeignKey('self', models.SET_NULL, null=True, blank=True, related_name='sustituido_por',
                                    verbose_name='sustituye a',
                                    help_text='El certificado que renueva: al guardar, ese pasa solo a Retirado.')

    URL = ''
    ICONO = 'ti-certificate'
    CAMPO_BAJA = 'retirado'
    TEXTOS_ESTADO = {'vigente': 'En vigor', 'pronto': 'Caduca pronto', 'caducada': 'Caducado', 'retirada': 'Retirado'}
    RELACIONADOS = ('responsable', 'proveedor', 'sustituye_a')
    PREFETCH = ('maquinas',)
    NO_FICHA = ('maquinas', 'aplicaciones')    # van en sus tarjetas, a la derecha
    RELACIONADO_COMO = {'responsable': 'a su cargo', 'sustituye_a': 'que lo renuevan'}
    COLOR_RENOVACION_AUTOMATICA = 'blue'    # su «Caduca pronto», mientras no caduca
    # el importe, con la moneda y el separador de Ajustes; el origen y la situación, solo se exportan
    IMPORTES = ('importe_anual',)
    SOLO_EXPORTACION = [('Origen', 'origen_texto'), ('Situación', 'situacion_texto')]

    class Meta:
        ordering = ['caducidad', 'nombre_comun']
        verbose_name = 'certificado'
        verbose_name_plural = 'certificados'
        constraints = [
            # la clave (detalle 13): la huella, si la tiene; si no, el nombre, la caducidad y el nº de serie
            models.UniqueConstraint(fields=['huella'], condition=~Q(huella=''), name='certificado_huella_unica',
                                    violation_error_message='Ya hay un certificado con esa huella SHA-256: es el mismo '
                                                            'certificado.'),
            models.UniqueConstraint(
                Lower('nombre_comun'), 'caducidad', 'num_serie', name='certificado_nombre_caducidad_serie_unico',
                violation_error_message='Ya hay un certificado con ese nombre (CN), la misma caducidad y el mismo nº '
                                        'de serie (vacío también cuenta).'),
        ]

    @classmethod
    def from_db(cls, db, field_names, values):
        obj = super().from_db(db, field_names, values)
        # el que sustituía al leerlo (si se leyó): al guardar con otro, ese pasa a Retirado (save)
        obj._sustituia = obj.__dict__.get('sustituye_a_id', NO_LEIDO)
        return obj

    def __str__(self):
        return self.nombre_comun

    @property
    def nombre_y_caducidad(self):
        """Como se escribe en la columna «Sustituye a» de la plantilla: «intranet.example.org (caduca
        01/03/2026)» (las renovaciones de un certificado se llaman igual)."""
        return f'{self.nombre_comun} (caduca {self.caducidad:%d/%m/%Y})'

    def clean_fields(self, exclude=None):
        # el nº de serie y la huella, normalizados antes de comprobarlos: se copian con «:», espacios o guiones
        self.normaliza()
        super().clean_fields(exclude)

    def normaliza(self):
        self.num_serie, self.huella = normaliza_hex(self.num_serie), normaliza_hex(self.huella)

    def clean(self):
        if self.inicio and self.caducidad and self.caducidad < self.inicio:
            raise ValidationError({'caducidad': 'Caduca antes de empezar.'})
        if self.nombre_comun:
            self.nombre_comun = self.nombre_comun.strip().lower()
        self.otros_nombres = [n.strip().lower() for n in self.otros_nombres or [] if n.strip()]
        self._sin_ciclos()

    def _sin_ciclos(self):
        """Sustituye a: ni a sí mismo ni a uno que, siguiendo sus renovaciones hacia atrás, acaba en este."""
        if not self.sustituye_a_id:
            return
        if self.pk and self.sustituye_a_id == self.pk:
            raise ValidationError({'sustituye_a': 'Un certificado no se sustituye a sí mismo.'})
        anterior, vistos = self.sustituye_a, set()
        while anterior is not None and anterior.pk not in vistos:
            if self.pk and anterior.sustituye_a_id == self.pk:
                raise ValidationError({'sustituye_a': f'«{anterior}» ya es una renovación de este certificado: '
                                                      'se sustituirían el uno al otro.'})
            vistos.add(anterior.pk)
            anterior = anterior.sustituye_a

    def _sustituia_antes(self):
        """El que sustituía en la base (None si es nuevo)."""
        antes = getattr(self, '_sustituia', None)
        if antes is NO_LEIDO:
            antes = type(self).objects.filter(pk=self.pk).values_list('sustituye_a_id', flat=True).first()
        return antes

    def save(self, *args, **kwargs):
        self.normaliza()
        retira = self.sustituye_a_id and self.sustituye_a_id != self._sustituia_antes()
        super().save(*args, **kwargs)
        self._sustituia = self.sustituye_a_id
        # la renovación retira al que sustituye (queda en su historial); lo que carga importa_global entra tal cual
        if retira and not _TAL_CUAL.get():
            anterior = type(self).objects.filter(pk=self.sustituye_a_id, retirado=False).first()
            if anterior is not None:
                anterior.retirado = True
                anterior.save(update_fields=['retirado', 'modificado'])

    # ------------------------------------------------------------------ renovación automática
    def solo_aviso(self):
        """Caduca pronto, pero se renueva solo: un aviso suave (azul) y fuera de las pendientes de Inicio."""
        return self.renovacion == Renovacion.AUTOMATICA and self.estado == 'pronto'

    def color_estado(self):
        return self.COLOR_RENOVACION_AUTOMATICA if self.solo_aviso() else super().color_estado()

    def get_estado_display(self):
        texto = super().get_estado_display()
        return f'{texto} · renovación automática' if self.solo_aviso() else texto

    @classmethod
    def por_renovar(cls):
        """Los de Inicio: sin los de renovación automática mientras no caducan. El filtro «Por renovar» de la
        lista sí los enseña, con la marca; caducados, cuentan como cualquiera."""
        return super().por_renovar().exclude(renovacion=Renovacion.AUTOMATICA, caducidad__gte=timezone.localdate())

    # ------------------------------------------------------------------ qué nombres cubre
    def nombres(self):
        """El CN y los otros nombres (SAN), para comparar (nombre_para_comparar), sin repetir."""
        todos = map(nombre_para_comparar, [self.nombre_comun, *(self.otros_nombres or [])])
        return list(dict.fromkeys(n for n in todos if n))

    def cubre(self, nombre):
        """¿Vale para ese nombre de máquina? Si es su CN o uno de sus otros nombres (SAN), o si uno de ellos es un
        comodín, que vale por la primera parte del nombre y solo por una, como en los navegadores: «*.example.org»
        cubre «intranet.example.org», pero no «example.org» ni «a.intranet.example.org». Una IP solo la cubre un
        certificado que lleva esa misma IP (un comodín, nunca)."""
        nombre = nombre_para_comparar(nombre)
        if not nombre:
            return False
        ip = como_ip(nombre)
        if ip is not None:
            return any(como_ip(n) == ip for n in self.nombres())
        primera, _, resto = nombre.partition('.')
        return any(n == nombre or (n.startswith('*.') and primera and resto and n[2:] == resto)
                   for n in self.nombres())

    @classmethod
    def el_que_cubre(cls, nombre):
        """El certificado no retirado que cubre ese nombre de máquina y caduca más tarde (tras una renovación, el
        que está en uso), o None. Se miran todos los no retirados, en una consulta: son pocos, y un comodín o una IP
        escrita de otra forma no se pueden buscar en la base."""
        if not nombre_para_comparar(nombre):
            return None
        return next((c for c in cls.objects.filter(retirado=False).order_by('-caducidad', '-pk') if c.cubre(nombre)),
                    None)

    @staticmethod
    def por_serie_o_huella(texto):
        """La condición de los buscadores: un trozo del nº de serie o de la huella, escrito con «:», espacios o guiones
        o sin ellos (se guardan sin separadores). Nada si el texto no es hexadecimal o tiene menos de 6 cifras (una
        palabra corta como «de» o «cafe» saldría en muchas huellas)."""
        hexa = normaliza_hex(texto)
        if len(hexa) < MINIMO_BUSCAR_HEX or not es_hex(hexa):
            return Q(pk__in=[])
        return Q(num_serie__contains=hexa) | Q(huella__contains=hexa)

    # ------------------------------------------------------------------ solo de exportación
    @property
    def origen_texto(self):
        return self.get_origen_display()

    @property
    def situacion_texto(self):
        """En vigor, Caduca pronto, Caducado o Retirado (sin la marca de la renovación automática)."""
        return self.TEXTOS_ESTADO[self.estado]
