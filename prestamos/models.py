"""
Préstamos: una máquina de usuario (un portátil, un PC) o un periférico (un micrófono,
una cámara) que se deja a una persona por un tiempo. Lo prestado sigue siendo de quien era: su responsable o su
usuario no cambian nunca.

- Siempre una de las dos cosas, máquina o periférico (una restricción de la base), y solo lo que se presta y no está
  retirado (se_presta.py); eso se mira al crear el préstamo o al cambiar lo prestado, no al editar uno que ya está.
- El periodo va de Desde a Devuelto el (vacío: sin devolver). Una misma cosa no tiene dos préstamos sin devolver (la
  base) ni periodos que se solapan; uno que acaba el día 10 y otro que empieza el 10 no se solapan (como las
  asignaciones de licencias). Al importar, un préstamo se reconoce por lo prestado, la persona y Desde.
- El estado se calcula, no se guarda: Devuelto si tiene Devuelto el; Vencido si no y la devolución prevista ya pasó;
  si no, En curso. La lista lo calcula en la base (con_estado) para ordenar y filtrar.
- «Entregado por» es la cuenta que lo registra (no se escribe en el formulario) y la ficha enseña su persona.
- Lo prestado y la persona no se borran mientras tengan préstamos (PROTECT): no se pierde su historial.

Líneas móviles: cada línea de teléfono o de datos con su SIM. El número no va
atado al móvil (pasa a otro y la SIM se cambia), y también son líneas las SIM de datos de un router de respaldo.

- El número se guarda en formato internacional, sin espacios (lineas.normaliza_numero); el ICCID, solo con cifras (19
  o 20; el dígito de control no se exige: algunos operadores lo imprimen sin él).
- Un número, una sola línea que no está de baja, y una SIM (ICCID), igual: lo de baja se queda para su historial.
- Al pasar a Baja, la fecha de baja se pone sola (hoy) si está vacía, y se vacía al volver, como con las personas.
  La lista oculta las de baja por defecto.
- Sin persona y con dispositivo, la persona es la responsable del dispositivo («la del móvil»), al guardar desde la
  web o desde una plantilla; una ya puesta no cambia.
- «Por renovar»: el fin de permanencia, de hoy a los días de aviso de Ajustes. Lo que ya pasó no cuenta (ya no tiene
  permanencia), así que nunca hay caducadas.
"""
import re
from datetime import timedelta

from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import models
from django.db.models import Case, CharField, F, Q, Value, When
from django.db.models.functions import Now, TruncDate
from django.utils import timezone
from django.utils.html import format_html

from nucleo.caducidad import dias_aviso
from nucleo.historial import seguir
from nucleo.models import Base

from .lineas import EJEMPLO as EJEMPLO_NUMERO
from .lineas import normaliza_numero

# hoy, en la hora local, calculado por la base en cada consulta (como en licencias/models.py)
HOY = TruncDate(Now())

# en qué campo del préstamo va cada tabla que se presta (y la persona)
CAMPO_DE = {'maquinas.Maquina': 'maquina', 'perifericos.Periferico': 'periferico', 'personas.Contacto': 'persona'}


def _relacionados():
    """Lo que la lista y la ficha leen en la misma consulta: lo prestado con lo que pinta su nombre y su icono, la
    persona y la persona de la cuenta que lo entregó. El tipo del periférico, cuando sea un enlace a su catálogo."""
    from perifericos.models import Periferico
    relacionados = ('maquina__categoria', 'maquina__cluster', 'periferico__modelo__fabricante', 'persona',
                    'entregado_por', 'entregado_por__persona')
    if Periferico._meta.get_field('tipo').is_relation:
        relacionados += ('periferico__tipo',)
    return relacionados


def _fecha(dia):
    return f'{dia:%d/%m/%Y}'


# el estado calculado (Prestamo.estado) en la base: lo usan las consultas de abajo y el filtro Estado de la lista, que
# junta los de las opciones marcadas
SIN_DEVOLVER = Q(devuelto_el__isnull=True)
CONDICION_ESTADO = {
    # en curso o vencidos
    'por_devolver': SIN_DEVOLVER,
    # sin devolución prevista, o prevista para hoy o más adelante
    'en_curso': SIN_DEVOLVER & (Q(devolucion_prevista__isnull=True) | Q(devolucion_prevista__gte=HOY)),
    # con la devolución prevista antes de hoy
    'vencido': SIN_DEVOLVER & Q(devolucion_prevista__lt=HOY),
    'devuelto': Q(devuelto_el__isnull=False),
}


class PrestamoQuerySet(models.QuerySet):
    def por_devolver(self):
        """Los que no tienen Devuelto el: en curso o vencidos."""
        return self.filter(CONDICION_ESTADO['por_devolver'])

    def vencidos(self):
        """Sin devolver y con la devolución prevista antes de hoy."""
        return self.filter(CONDICION_ESTADO['vencido'])

    def en_curso(self):
        """Sin devolver y sin devolución prevista, o prevista para hoy o más adelante."""
        return self.filter(CONDICION_ESTADO['en_curso'])

    def devueltos(self):
        return self.filter(CONDICION_ESTADO['devuelto'])

    def con_estado(self):
        """Con el estado calculado por la base (estado_calculado), la misma regla que Prestamo.estado: para ordenar
        la columna Estado."""
        return self.annotate(estado_calculado=Case(
            When(devuelto_el__isnull=False, then=Value('devuelto')),
            When(devolucion_prevista__lt=HOY, then=Value('vencido')),
            default=Value('en_curso'), output_field=CharField()))

    def de(self, obj):
        """Los de una máquina, un periférico o una persona."""
        campo = CAMPO_DE.get(obj._meta.concrete_model._meta.label)
        if campo is None:
            raise ValueError(f'Un préstamo no apunta a {obj._meta.label}.')
        return self.filter(**{campo: obj})


@seguir()
class Prestamo(Base):
    maquina = models.ForeignKey('maquinas.Maquina', models.PROTECT, null=True, blank=True, related_name='prestamos',
                                verbose_name='máquina', help_text='Lo prestado, si es una máquina.')
    periferico = models.ForeignKey('perifericos.Periferico', models.PROTECT, null=True, blank=True,
                                   related_name='prestamos', verbose_name='periférico',
                                   help_text='O, si es un periférico.')
    persona = models.ForeignKey('personas.Contacto', models.PROTECT, related_name='prestamos', verbose_name='persona',
                                help_text='Quién lo tiene.')
    desde = models.DateField('desde', default=timezone.localdate)
    devolucion_prevista = models.DateField('devolución prevista', null=True, blank=True)
    devuelto_el = models.DateField('devuelto el', null=True, blank=True, help_text='Se pone al devolverlo.')
    # la cuenta que lo registra: no se escribe en el formulario
    entregado_por = models.ForeignKey(settings.AUTH_USER_MODEL, models.SET_NULL, null=True, blank=True, editable=False,
                                      related_name='prestamos_entregados', verbose_name='entregado por')
    notas = models.CharField('notas', max_length=200, blank=True)

    URL = ''
    ICONO = 'ti-arrows-exchange'
    TEXTOS_ESTADO = {'en_curso': 'En curso', 'vencido': 'Vencido', 'devuelto': 'Devuelto'}
    COLORES_ESTADO = {'en_curso': 'azure', 'vencido': 'red', 'devuelto': 'secondary'}
    RELACIONADOS = _relacionados()
    # al importar, una fila es el préstamo con lo mismo prestado, la misma persona y el mismo Desde (si no trae ID):
    # una restricción de la base, así que la ida y vuelta nunca junta dos
    CLAVE_NATURAL = ('maquina', 'periferico', 'persona', 'desde')
    # el estado se calcula: sale al exportar y no se lee al importar
    SOLO_EXPORTACION = [('Estado', 'get_estado_display')]

    objects = PrestamoQuerySet.as_manager()

    class Meta:
        ordering = ['-desde', '-pk']
        verbose_name = 'préstamo'
        verbose_name_plural = 'préstamos'
        constraints = [
            models.CheckConstraint(
                condition=Q(maquina__isnull=False, periferico__isnull=True)
                | Q(maquina__isnull=True, periferico__isnull=False),
                name='prestamo_de_maquina_o_periferico',
                violation_error_message='Elige una máquina o un periférico: uno de los dos.'),
            # una misma cosa, una sola vez sin devolver; que los periodos no se solapen, clean()
            models.UniqueConstraint(fields=['maquina'], condition=Q(maquina__isnull=False, devuelto_el__isnull=True),
                                    name='prestamo_maquina_sin_devolver_una_vez',
                                    violation_error_message='Esa máquina ya está prestada y sin devolver.'),
            models.UniqueConstraint(fields=['periferico'],
                                    condition=Q(periferico__isnull=False, devuelto_el__isnull=True),
                                    name='prestamo_periferico_sin_devolver_una_vez',
                                    violation_error_message='Ese periférico ya está prestado y sin devolver.'),
            # la clave con la que se reconoce al importar: lo prestado, la persona y Desde
            models.UniqueConstraint(fields=['maquina', 'persona', 'desde'], condition=Q(maquina__isnull=False),
                                    name='prestamo_maquina_persona_desde_unico',
                                    violation_error_message='Esa persona ya tiene un préstamo de esa máquina que '
                                                            'empieza el mismo día: cámbialo o bórralo.'),
            models.UniqueConstraint(fields=['periferico', 'persona', 'desde'], condition=Q(periferico__isnull=False),
                                    name='prestamo_periferico_persona_desde_unico',
                                    violation_error_message='Esa persona ya tiene un préstamo de ese periférico que '
                                                            'empieza el mismo día: cámbialo o bórralo.'),
        ]

    def __str__(self):
        return f'{self.lo_prestado() or "?"} → {self.persona if self.persona_id else "?"}'

    def lo_prestado(self):
        """La máquina o el periférico (None si aún no tiene ninguno)."""
        return self.maquina if self.maquina_id else self.periferico if self.periferico_id else None

    def _campo_prestado(self):
        return 'maquina' if self.maquina_id else 'periferico' if self.periferico_id else None

    # ------------------------------------------------------------------ estado calculado
    @property
    def estado(self):
        """devuelto, vencido o en_curso: la misma regla que PrestamoQuerySet.con_estado()."""
        if self.devuelto_el is not None:
            return 'devuelto'
        if self.devolucion_prevista is not None and self.devolucion_prevista < timezone.localdate():
            return 'vencido'
        return 'en_curso'

    def get_estado_display(self):
        return self.TEXTOS_ESTADO[self.estado]

    def periodo(self):
        """«desde el 01/02/2026, sin devolver» o «del 01/02/2026 al 30/06/2026»."""
        if self.devuelto_el is None:
            return f'desde el {_fecha(self.desde)}, sin devolver'
        return f'del {_fecha(self.desde)} al {_fecha(self.devuelto_el)}'

    # ------------------------------------------------------------------ reglas
    def full_clean(self, exclude=None, *args, **kwargs):
        # si lo prestado no se mira (en un formulario, porque ya tiene un error: una opción que no se puede elegir),
        # clean() tampoco mira lo que depende de ello, como hacen las restricciones de la base; si no, a ese error se
        # sumaría «Elige una máquina o un periférico»
        self._sin_mirar = set(exclude or ()) & {'maquina', 'periferico'}
        try:
            super().full_clean(exclude, *args, **kwargs)
        finally:
            self._sin_mirar = set()

    def clean(self):
        errores = {}
        if self.desde and self.devolucion_prevista and self.devolucion_prevista < self.desde:
            errores['devolucion_prevista'] = 'La devolución prevista es antes de Desde.'
        if self.desde and self.devuelto_el and self.devuelto_el < self.desde:
            errores['devuelto_el'] = 'Devuelto antes de prestarlo: Devuelto el es antes de Desde.'
        sin_mirar = getattr(self, '_sin_mirar', None)
        campo = self._campo_prestado()
        if not sin_mirar and (campo is None or (self.maquina_id and self.periferico_id)):
            errores['periferico' if campo else 'maquina'] = 'Elige una máquina o un periférico: uno de los dos.'
        if errores:
            raise ValidationError(errores)
        if sin_mirar:
            return
        if self._cambia_lo_prestado():
            from .se_presta import por_que_no
            motivo = por_que_no(self.lo_prestado())
            if motivo:
                raise ValidationError({campo: motivo})
        self._sin_solapes(campo)

    def _cambia_lo_prestado(self):
        """¿Es nuevo o cambia lo prestado? Solo entonces se mira «Se presta»: un préstamo de algo que después deja de
        prestarse (o se retira) se sigue editando y devolviendo."""
        if self.pk is None:
            return True
        antes = Prestamo.objects.filter(pk=self.pk).values_list('maquina_id', 'periferico_id').first()
        return antes != (self.maquina_id, self.periferico_id)

    def _sin_solapes(self, campo):
        """Los préstamos de una misma cosa no se solapan: el periodo va de Desde a Devuelto el (sin devolver, sin fin).
        Devuelto el es el día en que ya no la tiene: uno que acaba el día 10 y otro que empieza el 10 no se solapan; uno
        devuelto el mismo día que empezó (un periodo vacío) no se solapa con nada. El error va en lo prestado y nombra a
        quien la tiene (así la restricción de la base, «una sola vez sin devolver», no lo repite)."""
        if not self.desde or (self.devuelto_el is not None and self.devuelto_el <= self.desde):
            return
        otros = (Prestamo.objects.filter(**{f'{campo}_id': getattr(self, f'{campo}_id')}).exclude(pk=self.pk)
                 .exclude(devuelto_el__lte=F('desde'))
                 .filter(Q(devuelto_el__isnull=True) | Q(devuelto_el__gt=self.desde)))
        if self.devuelto_el is not None:
            otros = otros.filter(desde__lt=self.devuelto_el)
        otro = otros.select_related('persona').order_by('desde').first()
        if otro is not None:
            cosa = 'Esa máquina' if campo == 'maquina' else 'Ese periférico'
            raise ValidationError({campo: f'{cosa} ya está en otro préstamo, a «{otro.persona}» {otro.periodo()}: los '
                                          'préstamos de una misma cosa no se pueden solapar.'})

    # ------------------------------------------------------------------ devolver y entregado por
    def devuelve(self):
        """Devolver: Devuelto el = hoy, o su Desde si empieza más tarde, sin preguntar fecha (como Liberar; para
        otra, se edita). Devuelve False si ya estaba devuelto (no lo cambia)."""
        if self.devuelto_el is not None:
            return False
        self.devuelto_el = max(timezone.localdate(), self.desde)
        self.save(update_fields=['devuelto_el', 'modificado'])
        return True

    def html_entregado_por(self):
        """En la ficha (nucleo.ficha.valor_html): la persona de la cuenta, enlazada; si la cuenta no tiene
        persona, su usuario."""
        cuenta = self.entregado_por
        persona = getattr(cuenta, 'persona', None)
        if persona is not None:
            return format_html('<a href="{}">{}</a>', persona.get_absolute_url(), persona)
        return cuenta.get_username()


# ---------------------------------------------------------------------------------------------------- líneas móviles
# el nº de serie de la SIM: 19 o 20 cifras (sin exigir el dígito de control)
ICCID = re.compile(r'[0-9]{19,20}')


class TipoSim(models.TextChoices):
    FISICA = 'fisica', 'Física'
    ESIM = 'esim', 'eSIM'


class EstadoLinea(models.TextChoices):
    ACTIVA = 'activa', 'Activa'
    # por ejemplo, la de un móvil perdido
    SUSPENDIDA = 'suspendida', 'Suspendida'
    BAJA = 'baja', 'Baja'


class LineaMovilQuerySet(models.QuerySet):
    def vivas(self):
        """Las que no están de baja: activas o suspendidas."""
        return self.exclude(estado=EstadoLinea.BAJA)


def _dias(n):
    return f'{n} día' + ('s' if n != 1 else '')


@seguir()
class LineaMovil(Base):
    COPIABLE = True     # su número se copia a menudo (para llamar, para un ticket del operador)
    numero = models.CharField('número', max_length=20,
                              help_text=f'En formato internacional, con el prefijo del país ({EJEMPLO_NUMERO}); se '
                                        'guarda sin espacios.')
    iccid = models.CharField('ICCID', max_length=22, blank=True, help_text='El nº de serie de la SIM: 19 o 20 cifras.')
    tipo_sim = models.CharField('tipo de SIM', max_length=10, choices=TipoSim.choices, default=TipoSim.FISICA)
    # Un proveedor con líneas no se borra
    operador = models.ForeignKey('nucleo.Proveedor', models.PROTECT, null=True, blank=True,
                                 related_name='lineas_moviles', verbose_name='operador',
                                 help_text='La compañía de la línea: un proveedor.')
    tarifa = models.CharField('tarifa', max_length=100, blank=True)
    estado = models.CharField('estado', max_length=10, choices=EstadoLinea.choices, default=EstadoLinea.ACTIVA)
    dispositivo = models.ForeignKey('maquinas.Maquina', models.SET_NULL, null=True, blank=True,
                                    related_name='lineas_moviles', verbose_name='dispositivo',
                                    help_text='El móvil (o el router) en el que está.')
    persona = models.ForeignKey('personas.Contacto', models.SET_NULL, null=True, blank=True,
                                related_name='lineas_moviles', verbose_name='persona',
                                help_text='Quién la usa; vacía, la responsable del dispositivo.')
    extension = models.CharField('extensión corta', max_length=20, blank=True,
                                 help_text='El número corto interno, si lo hay.')
    fecha_alta = models.DateField('fecha de alta', null=True, blank=True)
    fecha_baja = models.DateField('fecha de baja', null=True, blank=True,
                                  help_text='Se pone sola (hoy) al pasar a Baja, si está vacía, y se vacía al volver.')
    fin_permanencia = models.DateField('fin de permanencia', null=True, blank=True,
                                       help_text='Sale en «Por renovar» desde los días de aviso de Ajustes antes.')
    coste_mensual = models.DecimalField('coste mensual', max_digits=10, decimal_places=2, null=True, blank=True,
                                        help_text='En la moneda de Ajustes.')
    contrato = models.CharField('contrato', max_length=100, blank=True, help_text='Nº de contrato o expediente.')
    etiquetas = models.ManyToManyField('nucleo.Etiqueta', blank=True, related_name='lineas_moviles',
                                       verbose_name='etiquetas')

    URL = 'lineas-moviles'
    ICONO = 'ti-device-sim'
    # con la moneda y el separador decimal de Ajustes en la lista, la ficha y los CSV
    IMPORTES = ('coste_mensual',)
    # las de baja no salen en los desplegables de lo nuevo ni, por defecto, en la lista; la tarjeta «Relacionado»
    # de otra ficha las cuenta todas, y su enlace abre la lista con todas
    RETIRADOS = Q(estado=EstadoLinea.BAJA)
    RETIRADO_COMO = 'de baja'
    LISTA_COMPLETA = 'estado=todas'
    RELACIONADOS = ('operador', 'dispositivo__categoria', 'dispositivo__cluster', 'persona')
    RELACIONADO_COMO = {'operador': 'como operador', 'dispositivo': 'en este equipo', 'persona': 'que usa'}
    COLORES_ESTADO = {EstadoLinea.ACTIVA: 'green', EstadoLinea.SUSPENDIDA: 'orange', EstadoLinea.BAJA: 'secondary'}

    objects = LineaMovilQuerySet.as_manager()

    class Meta:
        ordering = ['numero']
        verbose_name = 'línea móvil'
        verbose_name_plural = 'líneas móviles'
        constraints = [
            # el código «unique» pone el error en su campo (Model.validate_constraints)
            models.UniqueConstraint(fields=['numero'], condition=~Q(estado='baja'),
                                    name='lineamovil_numero_unico_sin_baja', violation_error_code='unique',
                                    violation_error_message='Ya hay una línea con ese número que no está de baja.'),
            models.UniqueConstraint(fields=['iccid'], condition=~Q(iccid='') & ~Q(estado='baja'),
                                    name='lineamovil_iccid_unico_sin_baja', violation_error_code='unique',
                                    violation_error_message='Esa SIM (ICCID) ya es de otra línea.'),
        ]

    def __str__(self):
        return self.numero

    # ------------------------------------------------------------------ reglas
    def clean_fields(self, exclude=None):
        # el número y el ICCID se escriben como vengan (con espacios...) y se guardan sin ellos: así se miden con lo
        # que se guarda. Un número que no es internacional lo dice clean(), con su ejemplo
        self.iccid = re.sub(r'\s', '', self.iccid or '')
        try:
            self.numero = normaliza_numero(self.numero) if self.numero else self.numero
        except ValueError:
            pass
        super().clean_fields(exclude)

    def clean(self):
        errores = {}
        if self.numero:
            try:
                self.numero = normaliza_numero(self.numero)
            except ValueError as e:
                errores['numero'] = str(e)
        self.iccid = re.sub(r'\s', '', self.iccid or '')
        if self.iccid and not ICCID.fullmatch(self.iccid):
            errores['iccid'] = 'El ICCID son 19 o 20 cifras, sin letras: el nº de serie de la SIM.'
        if self.fecha_alta and self.fecha_baja and self.fecha_baja < self.fecha_alta:
            errores['fecha_baja'] = 'La fecha de baja es antes de la de alta.'
        if errores:
            raise ValidationError(errores)
        # la persona por defecto, la del móvil: aquí y no en save(), para que importa_global (tal_cual) cargue lo que
        # trae el Excel. Mientras Máquina no tenga responsable (b-maq), no hay de dónde sacarla
        if self.persona_id is None and self.dispositivo_id is not None:
            responsable = getattr(self.dispositivo, 'responsable', None)
            if responsable is not None and getattr(responsable, 'activo', True):
                self.persona = responsable

    def save(self, *args, **kwargs):
        """Como Contacto.save: al pasar a Baja, la fecha de baja se pone sola (hoy) si está vacía; al volver de
        Baja, se vacía (el historial guarda la de antes). Solo cuando una línea ya guardada entra o sale de Baja: a lo
        que se da de alta ya de baja no se le inventa fecha."""
        antes = LineaMovil.objects.filter(pk=self.pk).values_list('estado', flat=True).first() if self.pk else None
        de_baja = self.estado == EstadoLinea.BAJA
        if antes is not None and (antes == EstadoLinea.BAJA) != de_baja:
            if de_baja and not self.fecha_baja:
                self.fecha_baja = timezone.localdate()
            elif not de_baja:
                self.fecha_baja = None
            campos = kwargs.get('update_fields')
            if campos is not None:
                kwargs['update_fields'] = {*campos, 'fecha_baja'}
        super().save(*args, **kwargs)

    # ------------------------------------------------------------------ permanencia
    def dias_de_permanencia(self):
        """Los días que faltan para el fin de permanencia (negativos si ya pasó), o None si no tiene."""
        return None if self.fin_permanencia is None else (self.fin_permanencia - timezone.localdate()).days

    def es_por_renovar(self):
        """¿Sale en «Por renovar»? No está de baja y su permanencia acaba de hoy a los días de aviso de Ajustes."""
        dias = self.dias_de_permanencia()
        return self.estado != EstadoLinea.BAJA and dias is not None and 0 <= dias <= dias_aviso()

    def falta(self):
        """'faltan 20 días', 'acaba hoy', 'acabó hace 3 días' o '' (sin fin de permanencia, o de baja)."""
        dias = self.dias_de_permanencia()
        if dias is None or self.estado == EstadoLinea.BAJA:
            return ''
        if dias < 0:
            return f'acabó hace {_dias(-dias)}'
        if dias == 0:
            return 'acaba hoy'
        return f'{"falta" if dias == 1 else "faltan"} {_dias(dias)}'

    def html_fin_permanencia(self):
        """En la ficha y en la lista: la fecha y, al lado, lo que falta (en naranja si está por renovar)."""
        falta = self.falta()
        if not falta:
            return f'{self.fin_permanencia:%d/%m/%Y}'
        color = 'text-orange' if self.es_por_renovar() else 'text-secondary'
        return format_html('{} <span class="{} small">· {}</span>', f'{self.fin_permanencia:%d/%m/%Y}', color, falta)

    @classmethod
    def por_renovar(cls):
        """Las que no están de baja y cuyo fin de permanencia va de hoy a hoy + los días de aviso de Ajustes. Las que
        ya lo pasaron no: ya no tienen permanencia (por eso caducadas() va vacía)."""
        hoy = timezone.localdate()
        return cls.objects.vivas().filter(fin_permanencia__gte=hoy,
                                          fin_permanencia__lte=hoy + timedelta(days=dias_aviso()))

    @classmethod
    def caducadas(cls):
        """Ninguna: una permanencia que acabó no hay que renovarla. Con ella, el aviso de Inicio de lo que hay que
        renovar (nucleo.vistas.inicio, por_renovar) sale siempre en naranja, nunca en rojo."""
        return cls.objects.none()

    @classmethod
    def moviles_de(cls, persona):
        """Las líneas que usa una persona y no están de baja (su móvil: la ficha de la persona y su página)."""
        return cls.objects.vivas().filter(persona=persona).order_by('numero', 'pk')
