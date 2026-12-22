"""
Licencias: lo que se compra (producto, puestos, contrato, fechas) y a quién o a qué se asigna: a personas o a
máquinas (servidores, PCs, el cortafuegos...). Cada AsignacionLicencia apunta a una de las dos, durante un periodo
(Desde, Hasta): las vigentes son los puestos que se usan de los comprados; las terminadas quedan como histórico.
La clave no se guarda aquí: solo dónde está, como con las contraseñas.
El estado (en vigor, caduca pronto, caducada) se calcula con la fecha de caducidad (nucleo/caducidad.py); la que se
renueva sola, mientras no caduca, solo avisa en azul y no sale en las pendientes de Inicio. Cada licencia se
distingue por su producto y su nº de contrato o referencia, sin mirar mayúsculas (vacío cuenta como uno más). El
coste anual se calcula con el importe de cada pago y la periodicidad.
"""
from decimal import Decimal

from django.core.exceptions import ValidationError
from django.db import models
from django.db.models import Case, DecimalField, F, Prefetch, Q, Sum, When
from django.db.models.functions import Lower, Now, TruncDate
from django.urls import reverse
from django.utils import timezone

from nucleo.caducidad import Caduca
from nucleo.historial import seguir
from nucleo.models import Base


class TipoLicencia(models.TextChoices):
    SUSCRIPCION = 'suscripcion', 'Suscripción'
    PERPETUA = 'perpetua', 'Perpetua'
    SOPORTE = 'soporte', 'Soporte o mantenimiento'


class Periodicidad(models.TextChoices):
    MENSUAL = 'mensual', 'Mensual'
    TRIMESTRAL = 'trimestral', 'Trimestral'
    SEMESTRAL = 'semestral', 'Semestral'
    ANUAL = 'anual', 'Anual'
    UNICO = 'unico', 'Único'


# cuántos pagos hay en un año con cada periodicidad (el coste anual); Único no suma
PAGOS_AL_ANO = {Periodicidad.MENSUAL: 12, Periodicidad.TRIMESTRAL: 4, Periodicidad.SEMESTRAL: 2, Periodicidad.ANUAL: 1}


def periodicidad_por_defecto(tipo):
    """La de una licencia que se da de alta sin ella: Anual, o Único si es perpetua."""
    return Periodicidad.UNICO if tipo == TipoLicencia.PERPETUA else Periodicidad.ANUAL


def importe_texto(valor):
    """Un importe con la moneda y el separador decimal de Ajustes, como los IMPORTES de las fichas y los CSV:
    «1.250,50 €». Vacío, ''."""
    from nucleo.formato import importe
    return importe(valor)


class LicenciaQuerySet(models.QuerySet):
    def con_coste_anual(self):
        """Con el coste anual calculado por la base (coste_calculado): para ordenar por él y sumarlo."""
        return self.annotate(coste_calculado=Case(
            *(When(periodicidad=p, then=F('importe_anual') * n) for p, n in PAGOS_AL_ANO.items()),
            default=None, output_field=DecimalField(max_digits=12, decimal_places=2)))

    def coste_anual_total(self):
        """La suma del coste anual de estas licencias (las de pago único y las que no tienen importe no suman)."""
        qs = self if 'coste_calculado' in self.query.annotations else self.con_coste_anual()
        return qs.order_by().aggregate(total=Sum('coste_calculado'))['total']


@seguir()
class Licencia(Caduca, Base):
    producto = models.CharField('producto', max_length=150,
                                help_text='Nombre y edición: «Microsoft 365 E3», «FortiGuard UTP».')
    fabricante = models.ForeignKey('maquinas.Fabricante', models.PROTECT, null=True, blank=True,
                                   related_name='licencias', verbose_name='fabricante')
    tipo = models.CharField('tipo', max_length=12, choices=TipoLicencia.choices, default=TipoLicencia.SUSCRIPCION)
    puestos = models.PositiveIntegerField('puestos', null=True, blank=True,
                                          help_text='Cuántos usuarios o máquinas cubre. Vacío: sin límite.')
    proveedor = models.ForeignKey('nucleo.Proveedor', models.PROTECT, null=True, blank=True, related_name='licencias',
                                  verbose_name='proveedor', help_text='Quién la vende u opera.')
    contrato = models.CharField('nº de contrato o referencia', max_length=100, blank=True,
                                help_text='Con el producto, la distingue de las demás (vacío también cuenta). En las '
                                          'líneas, el nº de circuito.')
    inicio = models.DateField('inicio', null=True, blank=True)
    caducidad = models.DateField('caducidad', null=True, blank=True, help_text='Vacía si no caduca.')
    se_renueva_sola = models.BooleanField(
        'se renueva sola', default=False,
        help_text='Mientras no caduca, su «Caduca pronto» es un aviso suave (en azul) y no sale en las pendientes de '
                  'Inicio. Si llega a caducar, avisa como cualquier otra.')
    donde_clave = models.CharField('dónde está la clave', max_length=200, blank=True,
                                   help_text='Por ejemplo «gestor de contraseñas, carpeta Licencias». La clave no se guarda aquí.')
    responsable = models.ForeignKey('personas.Contacto', models.SET_NULL, null=True, blank=True,
                                    related_name='licencias_a_cargo', verbose_name='responsable')
    departamento = models.ForeignKey(
        'personas.GrupoContactos', models.SET_NULL, null=True, blank=True, related_name='licencias',
        verbose_name='departamento',
        help_text='El departamento responsable, si es de uso compartido; además de la persona o en vez de ella.')
    # el campo sigue llamándose importe_anual (no se renombran campos de la base): lo de cada pago
    importe_anual = models.DecimalField('importe', max_digits=10, decimal_places=2, null=True, blank=True,
                                        help_text='Lo de cada pago según la periodicidad; en las perpetuas, el pago único.')
    periodicidad = models.CharField('periodicidad del pago', max_length=10, choices=Periodicidad.choices, blank=True,
                                    help_text='Vacía: Anual (Único si es perpetua).')
    para_la_aplicacion = models.ForeignKey('aplicaciones.Aplicacion', models.SET_NULL, null=True, blank=True,
                                           related_name='licencias', verbose_name='para la aplicación',
                                           help_text='Opcional: la aplicación de la que es la licencia.')
    documentacion = models.CharField('documentación', max_length=500, blank=True,
                                     help_text='Enlace al contrato o a la wiki.')
    retirada = models.BooleanField('retirada', default=False, help_text='Ya no se usa ni se renueva.')
    etiquetas = models.ManyToManyField('nucleo.Etiqueta', blank=True, related_name='licencias', verbose_name='etiquetas')

    URL = ''
    ICONO = 'ti-license'
    TEXTOS_ESTADO = {'vigente': 'En vigor', 'pronto': 'Caduca pronto', 'caducada': 'Caducada', 'retirada': 'Retirada'}
    RELACIONADOS = ('fabricante', 'responsable', 'proveedor', 'departamento', 'para_la_aplicacion')
    RELACIONADO_COMO = {'responsable': 'a su cargo', 'departamento': 'del departamento',
                        'para_la_aplicacion': 'para la aplicación'}
    COLOR_SE_RENUEVA_SOLA = 'blue'          # su «Caduca pronto», mientras no caduca
    # el importe y el coste anual, con la moneda y el separador de Ajustes; el coste anual solo se exporta (se
    # calcula), y en el CSV también lleva la moneda
    IMPORTES = ('importe_anual', 'coste_anual')
    SOLO_EXPORTACION = [('Coste anual', 'coste_anual')]

    objects = LicenciaQuerySet.as_manager()

    class Meta:
        ordering = ['producto']
        verbose_name = 'licencia'
        verbose_name_plural = 'licencias'
        constraints = [
            # la clave: producto y nº de contrato o referencia, sin mayúsculas; el contrato vacío, uno más
            models.UniqueConstraint(
                Lower('producto'), Lower('contrato'), name='licencia_producto_contrato_unico',
                violation_error_message='Ya hay una licencia de ese producto con el mismo nº de contrato o referencia '
                                        '(vacío también cuenta): pon otro para distinguirlas.'),
        ]

    def __str__(self):
        return self.producto

    def clean(self):
        if self.inicio and self.caducidad and self.caducidad < self.inicio:
            raise ValidationError({'caducidad': 'Caduca antes de empezar.'})

    def save(self, *args, **kwargs):
        if not self.periodicidad:
            self.periodicidad = periodicidad_por_defecto(self.tipo)
            if kwargs.get('update_fields') is not None:
                kwargs['update_fields'] = {*kwargs['update_fields'], 'periodicidad'}
        super().save(*args, **kwargs)

    # ------------------------------------------------------------------ se renueva sola
    def solo_aviso(self):
        """Caduca pronto, pero se renueva sola: un aviso suave (azul) y fuera de las pendientes de Inicio."""
        return self.se_renueva_sola and self.estado == 'pronto'

    def color_estado(self):
        return self.COLOR_SE_RENUEVA_SOLA if self.solo_aviso() else super().color_estado()

    def get_estado_display(self):
        texto = super().get_estado_display()
        return f'{texto} · se renueva sola' if self.solo_aviso() else texto

    @classmethod
    def por_renovar(cls):
        """Las de Inicio: sin las que se renuevan solas mientras no caducan. El filtro «Por renovar» de la lista sí
        las enseña, con la marca; caducadas, cuentan como cualquiera."""
        return super().por_renovar().exclude(se_renueva_sola=True, caducidad__gte=timezone.localdate())

    # ------------------------------------------------------------------ importe y coste anual
    @property
    def coste_anual(self):
        """El importe pasado a un año (×12 si es mensual...); None si no tiene importe o es de pago único."""
        pagos = PAGOS_AL_ANO.get(self.periodicidad or periodicidad_por_defecto(self.tipo))
        if self.importe_anual is None or pagos is None:
            return None
        return (Decimal(self.importe_anual) * pagos).quantize(Decimal('0.01'))

    def coste_anual_texto(self):
        return importe_texto(self.coste_anual)

    def usados(self):
        """Puestos usados: sus asignaciones vigentes. En la lista y en la ficha ya vienen leídas (PREFETCH)."""
        if hasattr(self, 'vigentes'):
            return len(self.vigentes)
        return self.asignaciones.vigentes().count()

    def pasada(self):
        """Más asignaciones vigentes que puestos comprados."""
        return self.puestos is not None and self.usados() > self.puestos

    def asignadas(self):
        """Las vigentes: primero las personas y luego las máquinas, cada grupo por nombre."""
        return (self.asignaciones.vigentes().select_related('contacto', 'maquina__categoria')
                .order_by('contacto__nombre', 'maquina__nombre'))

    def la_tuvieron_antes(self):
        """Las terminadas, la que terminó más tarde primero (el histórico de la ficha)."""
        return (self.asignaciones.terminadas().select_related('contacto', 'maquina__categoria')
                .order_by('-hasta', 'contacto__nombre', 'maquina__nombre'))

    def pestanas_extra(self):
        return [('asignaciones', 'Asignada a', reverse('licencias:asignacionlicencia_lista')
                 + f'?licencia={self.pk}&vigencia=vigentes', self.usados())]


# hoy, en la hora local, calculado por la base al hacer cada consulta (no al cargar el módulo, como haría
# timezone.localdate(): así sirve también en el PREFETCH de la lista, que se define una vez)
HOY = TruncDate(Now())


class AsignacionQuerySet(models.QuerySet):
    def vigentes(self):
        """Las que no han terminado: Hasta vacía o posterior a hoy. Las que empiezan más adelante ya cuentan,
        salvo si se liberaron antes de empezar (Hasta = Desde: un periodo vacío). Es la regla de es_vigente()."""
        return self.filter(Q(hasta__isnull=True) | Q(hasta__gt=HOY) & Q(hasta__gt=models.F('desde')))

    def terminadas(self):
        """Las demás: Hasta hoy o antes (o igual a su Desde). Ya no ocupan puesto."""
        return self.filter(Q(hasta__lte=HOY) | Q(hasta__lte=models.F('desde')))


def es_vigente(desde, hasta):
    """La misma regla que AsignacionQuerySet.vigentes(), para una fila que no está en la base (o ya leída)."""
    return hasta is None or hasta > timezone.localdate() and (desde is None or hasta > desde)


def _fecha(dia):
    return f'{dia:%d/%m/%Y}'


@seguir()
class AsignacionLicencia(Base):
    """Una licencia dada a una persona o a una máquina (servidor, PC, firewall...), siempre a una de las dos, durante
    un periodo: Desde y Hasta (vacía, la sigue teniendo). Terminarla es poner Hasta (Liberar), no borrarla: queda el
    histórico, y la misma persona o máquina puede tenerla en varios periodos que no se solapan. Una persona con
    asignaciones (también terminadas) no se borra (PROTECT, como sus préstamos): se perdería quién la tuvo."""
    licencia = models.ForeignKey(Licencia, models.CASCADE, related_name='asignaciones', verbose_name='licencia')
    contacto = models.ForeignKey('personas.Contacto', models.PROTECT, null=True, blank=True,
                                 related_name='asignaciones_licencia', verbose_name='persona')
    maquina = models.ForeignKey('maquinas.Maquina', models.CASCADE, null=True, blank=True,
                                related_name='asignaciones_licencia', verbose_name='máquina',
                                help_text='Cualquier máquina: servidor, PC, VDI, firewall…')
    desde = models.DateField('desde', default=timezone.localdate)
    hasta = models.DateField('hasta', null=True, blank=True,
                             help_text='El día en que deja de tenerla. Vacía: la sigue teniendo (ocupa un puesto).')
    notas = models.CharField('notas', max_length=200, blank=True)

    URL = 'asignaciones'
    ICONO = 'ti-link'
    RELACIONADOS = ('licencia', 'contacto', 'maquina__categoria')

    objects = AsignacionQuerySet.as_manager()

    class Meta:
        ordering = ['licencia__producto', 'contacto__nombre', 'maquina__nombre', 'desde']
        verbose_name = 'asignación de licencia'
        verbose_name_plural = 'asignaciones de licencias'
        constraints = [
            models.CheckConstraint(
                condition=Q(contacto__isnull=False, maquina__isnull=True) | Q(contacto__isnull=True, maquina__isnull=False),
                name='licencia_a_usuario_o_maquina',
                violation_error_message='Elige una persona o una máquina: una de las dos.'),
            # una sola sin Hasta por licencia y persona o máquina; que no se solapen las que tienen fin, clean()
            models.UniqueConstraint(fields=['licencia', 'contacto'], condition=Q(contacto__isnull=False, hasta__isnull=True),
                                    name='licencia_sin_fin_una_vez_por_persona',
                                    violation_error_message='Esa persona ya tiene esta licencia.'),
            models.UniqueConstraint(fields=['licencia', 'maquina'], condition=Q(maquina__isnull=False, hasta__isnull=True),
                                    name='licencia_sin_fin_una_vez_por_maquina',
                                    violation_error_message='Esa máquina ya tiene esta licencia.'),
        ]

    def __str__(self):
        return f'{self.licencia} → {self.destino() or "?"}'

    def destino(self):
        return self.contacto or self.maquina

    @property
    def vigente(self):
        return es_vigente(self.desde, self.hasta)

    def periodo(self):
        """«desde el 01/02/2026» o «del 01/02/2026 al 30/06/2026»."""
        if self.hasta is None:
            return f'desde el {_fecha(self.desde)}'
        return f'del {_fecha(self.desde)} al {_fecha(self.hasta)}'

    def clean(self):
        if self.desde and self.hasta and self.hasta < self.desde:
            raise ValidationError({'hasta': 'Termina antes de empezar.'})
        self._sin_solapes()

    def _sin_solapes(self):
        """Dos periodos de la misma licencia y la misma persona o máquina no se solapan. Hasta es el día en que
        deja de tenerla: uno que acaba el día 10 y otro que empieza el 10 no se solapan. Tampoco empiezan el mismo
        día, aunque uno esté vacío (liberada antes de empezar: Hasta = Desde): al importar, una asignación se reconoce
        por su licencia, su persona o máquina y su Desde. Dos sin Hasta los para la restricción de la base (con su
        mensaje)."""
        destino = 'contacto' if self.contacto_id else 'maquina' if self.maquina_id else None
        if not (self.licencia_id and destino and self.desde):
            return
        quien = 'Esa persona' if destino == 'contacto' else 'Esa máquina'
        suyas = AsignacionLicencia.objects.filter(licencia_id=self.licencia_id, **{f'{destino}_id': getattr(
            self, f'{destino}_id')}).exclude(pk=self.pk)
        if not (self.hasta and self.hasta <= self.desde):
            otras = suyas.filter(Q(hasta__isnull=True) | Q(hasta__gt=self.desde))
            if self.hasta:
                otras = otras.filter(desde__lt=self.hasta)
            else:
                otras = otras.exclude(hasta__isnull=True)       # dos sin Hasta: la restricción de la base
            otra = otras.exclude(hasta=models.F('desde')).order_by('desde').first()
            if otra is not None:
                raise ValidationError(f'{quien} ya tiene esta licencia {otra.periodo()}: los periodos no se pueden '
                                      'solapar.')
        mismo_dia = suyas.filter(desde=self.desde)
        if self.hasta is None:
            mismo_dia = mismo_dia.exclude(hasta__isnull=True)   # dos sin Hasta: la restricción de la base
        otra = mismo_dia.first()
        if otra is not None:
            raise ValidationError(f'{quien} ya tiene esta licencia {otra.periodo()}: dos periodos no pueden empezar el '
                                  'mismo día (si ese fue un error, cámbialo o bórralo).')

    def libera(self, el_dia=None):
        """Liberar: Hasta = hoy (o el_dia: «Liberar sus licencias» de una persona que se va pone su fecha de baja),
        o su Desde si empieza más tarde; sin preguntar fecha. Devuelve False si ya estaba terminada o ya terminaba ese
        día o antes (no la cambia: nunca se alarga un Hasta)."""
        if not self.vigente:
            return False
        hasta = max(el_dia or timezone.localdate(), self.desde)
        if self.hasta is not None and self.hasta <= hasta:
            return False
        self.hasta = hasta
        self.save(update_fields=['hasta', 'modificado'])
        return True


# la lista y la ficha de las licencias, con sus asignaciones vigentes ya leídas (usados(), sin una consulta por fila)
Licencia.PREFETCH = (Prefetch('asignaciones', queryset=AsignacionLicencia.objects.vigentes(), to_attr='vigentes'),)
