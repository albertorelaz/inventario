"""
Personas: las de la organización o de fuera (con su login nombre.apellido), los departamentos (grupos de personas,
uno dentro de otro) y la asignación persona–máquina–rol (la relación ternaria "está asignado a" del diagrama ER).
No hay Directorio Activo: el login se escribe a mano y es único (sin distinguir mayúsculas). Cada persona se reconoce
por el primero que tenga de login, código y correo, que tampoco se repite. Su cuenta en el inventario (la de la
aplicación) se enlaza sola por el login (cuentas.py).
"""
import re

from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import models
from django.db.models import Q, Value
from django.db.models.functions import Coalesce, Lower, NullIf
from django.urls import reverse
from django.utils import timezone
from django.utils.html import format_html

from nucleo.historial import seguir
from nucleo.models import Base

ROL_USUARIO = 'Usuario'   # rol de asignación de la persona que usa la máquina

# separa cada nivel de la ruta de un grupo («Informática / Sistemas»), como en las ubicaciones; las comas y los puntos
# y comas separan los grupos de una persona en las plantillas: nada de eso va en el nombre de un grupo
SEPARA_NIVELES = ' / '
NO_VA_EN_EL_GRUPO = {',': 'las comas', ';': 'los puntos y comas'}
# una «/» con un espacio a algún lado separa dos niveles («Informática /Sistemas» también, como lo lee
# ubicaciones.rutas.limpia); pegada a las dos palabras es parte del nombre («Entrada/Salida»)
BARRA_DE_NIVEL = re.compile(r'\s/|/\s')


def nombre_compuesto(de_arriba, nombre):
    """«Informática - Secretaría»: el nombre que se propone a un grupo que se llamaría como otro de otro sitio (el
    nombre no se repite en toda la base: la revisión propone uno compuesto, espec. «Detalles»), con el del grupo que lo
    contiene delante, unidos como lo hace exporta_global con la « / » de un nombre."""
    largo = GrupoContactos._meta.get_field('nombre').max_length
    return f'{" ".join(de_arriba.split())} - {" ".join(nombre.split())}'[:largo]


# la ruta se recalcula sola al guardar (también la de lo que tiene dentro): no cuenta como un cambio en el historial
@seguir('ruta')
class GrupoContactos(Base):
    """Un departamento, un servicio o un equipo de personas; uno puede estar dentro de otro («Informática /
    Sistemas»). Puede ser responsable de lo que es de uso compartido. El nombre no se repite en toda la base, sin
    distinguir mayúsculas (aunque estén dentro de grupos distintos). La clase y su tabla se siguen llamando
    GrupoContactos."""
    nombre = models.CharField('nombre', max_length=100,
                              help_text='No se repite en toda la base (aunque esté dentro de otro grupo). Sin comas, '
                                        'puntos y comas ni « / ».')
    padre = models.ForeignKey('self', models.PROTECT, null=True, blank=True, related_name='hijos', verbose_name='dentro de')
    responsable = models.ForeignKey('Contacto', models.SET_NULL, null=True, blank=True, related_name='grupos_a_cargo',
                                    verbose_name='responsable', help_text='Quien dirige el departamento.')
    descripcion = models.CharField('descripción', max_length=200, blank=True, help_text='Qué hace.')
    etiquetas = models.ManyToManyField('nucleo.Etiqueta', blank=True, related_name='grupos_de_personas',
                                       verbose_name='etiquetas')
    # «Informática / Sistemas»: los nombres desde el que no está dentro de ninguno hasta este, guardados para que las
    # listas y los desplegables la enseñen sin una consulta por fila. La pone save() (y la de los de dentro)
    ruta = models.TextField('ruta', blank=True, default='', editable=False)

    URL = 'grupos'
    ICONO = 'ti-users-group'
    # importar: por su «Dentro de» y su nombre (la restricción única, solo del nombre, es por expresión); otro con el
    # mismo nombre en otro sitio es un error de la fila, no «Ya está»
    CLAVE_NATURAL = ('padre', 'nombre')
    RELACIONADOS = ('padre', 'responsable')
    RELACIONADO_COMO = {'responsable': 'a su cargo'}
    NO_FICHA = ('ruta',)            # es el título de la ficha

    class Meta:
        ordering = ['ruta']
        verbose_name = 'grupo de personas'
        verbose_name_plural = 'grupos de personas'
        constraints = [
            models.UniqueConstraint(Lower('nombre'), name='grupo_de_personas_nombre_unico',
                                    violation_error_message='Ya hay un grupo de personas con ese nombre.'),
        ]

    def __str__(self):
        """Su ruta («Informática / Sistemas»): en las listas, los desplegables, los filtros y las plantillas."""
        return self.ruta or self.nombre

    def ruta_calculada(self):
        """La ruta que le toca: la del que lo contiene (la guardada, que es la de ahora aunque se tenga una copia vieja
        de él) y su nombre (sin espacios a los lados, como lo guarda la web)."""
        if not self.padre_id:
            return self.nombre.strip()
        de_arriba = GrupoContactos.objects.filter(pk=self.padre_id).values_list('ruta', flat=True).first()
        return f'{de_arriba or self.padre.nombre.strip()}{SEPARA_NIVELES}{self.nombre.strip()}'

    def save(self, *args, **kwargs):
        """Con su ruta al día y, si ha cambiado (otro nombre, otro sitio), la de todo lo que tiene dentro. Lo que
        cambia el nombre o el sitio sin save() (un update() de un script) deja las rutas viejas (rehace_rutas)."""
        ruta = self.ruta_calculada()
        cambia = bool(self.pk) and ruta != GrupoContactos.objects.filter(pk=self.pk).values_list('ruta', flat=True).first()
        self.ruta = ruta
        campos = kwargs.get('update_fields')
        if campos is not None:
            kwargs['update_fields'] = {*campos, 'ruta'}
        super().save(*args, **kwargs)
        if cambia:
            self._rehace_por_niveles({self.pk: self.ruta}, {self.pk})

    @classmethod
    def rehace_rutas(cls):
        """Las rutas de todos, desde los que no están dentro de ninguno: para lo que cambia nombres o sitios sin save()
        (exporta_global, al apañar los nombres repetidos o con separadores)."""
        arriba = [cls(pk=pk, ruta=nombre.strip()) for pk, nombre in cls.objects.filter(padre=None)
                  .values_list('pk', 'nombre')]
        cls.objects.bulk_update(arriba, ['ruta'], batch_size=500)
        cls._rehace_por_niveles({g.pk: g.ruta for g in arriba}, {g.pk for g in arriba})

    @staticmethod
    def _rehace_por_niveles(de_arriba, vistos):
        """Las rutas de los que están dentro de los de de_arriba ({pk: su ruta}), nivel a nivel (una consulta y una
        actualización por nivel, no por grupo), sin volver a los ya vistos. No pasa por save() ni cuenta como un cambio
        en el historial: su nombre y su sitio no cambian."""
        while de_arriba:
            hijos = [GrupoContactos(pk=pk, ruta=f'{de_arriba[padre]}{SEPARA_NIVELES}{nombre.strip()}')
                     for pk, padre, nombre in GrupoContactos.objects.filter(padre_id__in=de_arriba)
                     .exclude(pk__in=vistos).values_list('pk', 'padre_id', 'nombre')]
            GrupoContactos.objects.bulk_update(hijos, ['ruta'], batch_size=500)
            vistos.update(h.pk for h in hijos)
            de_arriba = {h.pk: h.ruta for h in hijos}

    def clean(self):
        errores = {}
        nombre = (self.nombre or '').strip()
        sobran = [texto for caracter, texto in NO_VA_EN_EL_GRUPO.items() if caracter in nombre]
        if BARRA_DE_NIVEL.search(nombre):
            sobran.append('la «/» entre espacios')
        if sobran:
            errores['nombre'] = (f'Quita {_y(sobran)} (pon un guion): las comas y los puntos y comas separan los grupos '
                                 f'de una persona en las plantillas, y la «{SEPARA_NIVELES.strip()}» entre espacios, '
                                 f'cada nivel de la ruta («Informática{SEPARA_NIVELES}Sistemas»).')
        if self.padre_id and self.pk:
            # sin dar la vuelta: ni dentro de sí mismo ni de uno de los que tiene dentro (sin límite de niveles)
            p, vistos = self.padre, set()
            while p is not None and p.pk not in vistos:
                if p.pk == self.pk:
                    errores['padre'] = 'Un grupo no puede estar dentro de sí mismo ni de uno de los que tiene dentro.'
                    break
                vistos.add(p.pk)
                p = p.padre if p.padre_id else None
        if errores:
            raise ValidationError(errores)

    def validate_constraints(self, exclude=None):
        """La restricción única, con un mensaje que dice dónde está el otro (el de la restricción es fijo) y, si este
        está dentro de otro sitio, el nombre compuesto que se le puede poner (nombre_compuesto)."""
        nombre = (self.nombre or '').strip()
        if nombre and 'nombre' not in set(exclude or ()):
            otro = GrupoContactos.objects.filter(nombre__iexact=nombre).exclude(pk=self.pk).first()
            if otro is not None:
                propuesta = ''
                if self.padre_id and otro.padre_id != self.padre_id:
                    compuesto = base = nombre_compuesto(self.padre.nombre, nombre)
                    n = 2
                    while GrupoContactos.objects.filter(nombre__iexact=compuesto).exclude(pk=self.pk).exists():
                        compuesto, n = f'{base} ({n})', n + 1
                    propuesta = f': si es otro, ponle uno compuesto con el del grupo que lo contiene, como «{compuesto}»'
                raise ValidationError({'nombre': f'Ya hay un grupo de personas que se llama así (aunque cambien las '
                                                 f'mayúsculas): «{otro}». El nombre no se repite en toda la base, '
                                                 f'aunque esté dentro de otro grupo{propuesta}.'})
        super().validate_constraints(exclude=exclude)


@seguir()
class RolContacto(Base):
    nombre = models.CharField('nombre', max_length=100, unique=True)
    descripcion = models.CharField('descripción', max_length=200, blank=True)

    URL = 'roles'
    ICONO = 'ti-id-badge-2'

    class Meta:
        ordering = ['nombre']
        verbose_name = 'rol de contacto'
        verbose_name_plural = 'roles de contacto'

    def __str__(self):
        return self.nombre


class TipoPersona(models.TextChoices):
    PLANTILLA = 'plantilla', 'Plantilla'
    EXTERNA = 'externa', 'Externa'
    OTRA = 'otra', 'Otra'


# lo que no lleva un login: un login de verdad no lleva espacios, y las comas y los puntos y comas separan los
# valores de una celda en las plantillas
NO_VA_EN_EL_LOGIN = {' ': 'los espacios', ',': 'las comas', ';': 'los puntos y comas'}
# con qué se reconoce a una persona, por este orden: el primero que tenga
RECONOCE = (('login', 'el login'), ('codigo', 'el código'), ('correo', 'el correo'))


def clave_de_la_persona():
    """La expresión de la base de datos con la que se reconoce a una persona: el primero que tenga de login, código y
    correo, en minúsculas (NULL si no tiene ninguno). No se repite entre las personas (su restricción única)."""
    return Lower(Coalesce(*(NullIf(campo, Value('')) for campo, _ in RECONOCE), output_field=models.CharField()))


def _y(partes):
    return partes[0] if len(partes) == 1 else f'{", ".join(partes[:-1])} y {partes[-1]}'


@seguir()
class Contacto(Base):
    """Una persona de la organización o de fuera (la clase y su tabla se siguen llamando Contacto)."""
    nombre = models.CharField('nombre', max_length=100, help_text='Nombre y apellidos.')
    login = models.CharField('login', max_length=100, null=True, blank=True,
                             help_text='Usuario de inicio de sesión: nombre.apellido, sin espacios, comas ni puntos y '
                                       'comas.')
    codigo = models.CharField('nº de empleado o código', max_length=50, blank=True,
                              help_text='Nº de personal, NIU o código de proveedor.')
    correo = models.EmailField('correo', blank=True)
    telefono = models.CharField('teléfono', max_length=50, blank=True)
    cargo = models.CharField('cargo', max_length=100, blank=True)
    tipo = models.CharField('tipo', max_length=10, choices=TipoPersona.choices, default=TipoPersona.PLANTILLA)
    # suelta del tipo: a menudo no se sabe la empresa de un externo
    empresa = models.ForeignKey('nucleo.Proveedor', models.PROTECT, null=True, blank=True, related_name='personas',
                                verbose_name='empresa', help_text='Si es externa, la empresa de la que viene (un proveedor).')
    sede = models.ForeignKey('ubicaciones.Sede', models.SET_NULL, null=True, blank=True, related_name='personas',
                             verbose_name='sede', help_text='Dónde trabaja.')
    # no tiene por qué ser de su sede
    ubicacion = models.ForeignKey('ubicaciones.Ubicacion', models.PROTECT, null=True, blank=True,
                                  related_name='personas', verbose_name='ubicación',
                                  help_text='Dónde se sienta (ayuda a encontrar sus equipos); no tiene por qué ser '
                                            'de su sede.')
    fecha_alta = models.DateField('fecha de alta', null=True, blank=True)
    fecha_baja = models.DateField('fecha de baja', null=True, blank=True,
                                  help_text='Se pone sola (hoy) al quitar Activo, si está vacía, y se vacía al volver '
                                            'a ponerlo.')
    activo = models.BooleanField('activo', default=True,
                                 help_text='Quítalo cuando ya no está: deja de salir en la lista de personas y en los '
                                           'desplegables de lo nuevo.')
    # se enlaza sola por el login y solo la cambia a mano quien gestiona las cuentas (cuentas.py)
    cuenta = models.OneToOneField(settings.AUTH_USER_MODEL, models.SET_NULL, null=True, blank=True,
                                  related_name='persona', verbose_name='cuenta en el inventario',
                                  help_text='Su cuenta para entrar en la aplicación, si la tiene: se enlaza sola cuando '
                                            'su usuario es el login de la persona.')
    descripcion = models.CharField('descripción', max_length=200, blank=True)
    grupos = models.ManyToManyField(GrupoContactos, blank=True, related_name='contactos', verbose_name='grupos')
    etiquetas = models.ManyToManyField('nucleo.Etiqueta', blank=True, related_name='contactos', verbose_name='etiquetas')

    URL = ''
    ICONO = 'ti-user'
    RELACIONADOS = ('sede', 'empresa', 'ubicacion__sede', 'cuenta')
    PREFETCH = ('grupos', 'asignaciones__maquina')
    # las que ya no están no salen en los desplegables de lo nuevo (FormularioBase._sin_retirados) ni, por defecto,
    # en la lista de personas
    RETIRADOS = Q(activo=False)
    RETIRADO_COMO = 'ya no está'
    # la tarjeta «Relacionado» de otra ficha cuenta todas: su enlace a la lista, también con las que ya no están
    LISTA_COMPLETA = 'activo=todas'
    # su sede es dónde trabaja: se nombra por su login («login · nombre»), no como lo que está en una sede («Sede ·
    # nombre», importacion.automaticas.de_una_sede)
    EN_SU_SEDE = False
    # la plantilla escribe su ubicación por su ruta (ubicaciones.rutas), como el «Dentro de» de las ubicaciones
    POR_SU_RUTA = ('ubicacion',)
    # lo pone el formulario si quien lo usa ha cambiado la cuenta: entonces no se enlaza sola (un desenlace a mano se
    # respeta)
    cuenta_a_mano = False

    class Meta:
        ordering = ['nombre']
        verbose_name = 'persona'
        verbose_name_plural = 'personas'
        constraints = [
            models.UniqueConstraint(Lower('login'), name='persona_login_unico',
                                    violation_error_message='Ya hay una persona con ese login.'),
            models.UniqueConstraint(clave_de_la_persona(), name='persona_clave_unica',
                                    violation_error_message='Ya hay una persona que se reconoce por lo mismo (su '
                                                            'login, su código o su correo).'),
        ]

    def __str__(self):
        return f'{self.login} · {self.nombre}' if self.login else self.nombre

    def clean(self):
        self.login = (self.login or '').strip().lower() or None
        self.codigo = (self.codigo or '').strip()
        self.correo = (self.correo or '').strip().lower()
        sobran = [texto for caracter, texto in NO_VA_EN_EL_LOGIN.items() if caracter in (self.login or '')]
        if sobran:
            raise ValidationError({'login': f'Quita {_y(sobran)}: el login va sin espacios, comas ni puntos y comas '
                                            '(nombre.apellido).'})

    def clave(self):
        """(campo, valor) con el que se reconoce: el primero que tenga de login, código y correo; (None, '') si no tiene
        ninguno."""
        return next(((campo, valor) for campo, valor in ((c, getattr(self, c)) for c, _ in RECONOCE) if valor),
                    (None, ''))

    def validate_constraints(self, exclude=None):
        """Las restricciones únicas, con un mensaje que nombra a la otra persona (el de la restricción es fijo)."""
        excluir = set(exclude or ())
        otras = Contacto.objects.exclude(pk=self.pk)
        if self.login and 'login' not in excluir:
            otra = otras.alias(sin_mayusculas=Lower('login')).filter(sin_mayusculas=Lower(Value(self.login))).first()
            if otra is not None:
                raise ValidationError({'login': f'Ya hay una persona con ese login (aunque cambien las mayúsculas): '
                                                f'«{otra}».'})
        campo, valor = self.clave()
        if campo and not {c for c, _ in RECONOCE} & excluir:
            otra = otras.alias(clave=clave_de_la_persona()).filter(clave=Lower(Value(valor))).first()
            if otra is not None:
                suyo = dict(RECONOCE)[otra.clave()[0]]
                raise ValidationError({campo: f'«{valor}» es {suyo} de «{otra}»: cada persona se reconoce por su login '
                                              '(si no tiene, por su código, y si tampoco, por su correo) y no puede ser '
                                              'el de otra.'})
        super().validate_constraints(exclude=exclude)

    def save(self, *args, **kwargs):
        """Al pasar Activo a No, la fecha de baja se pone sola (hoy) si está vacía; al volver a Sí, se vacía (el
        historial guarda la de antes). Solo cuando cambia Activo de una persona ya guardada: lo que se da de alta
        ya sin estar entra como viene (no se inventa una fecha).
        Al darla de alta o cambiarle el login, sin cuenta en el inventario, se enlaza sola con la cuenta cuyo usuario es
        su login, si es la única y no es de otra (cuentas.py). Lo que se carga tal cual (loaddata) no pasa por
        aquí."""
        from .cuentas import cuenta_de
        antes = Contacto.objects.filter(pk=self.pk).values('activo', 'login').first() if self.pk else None
        campos = kwargs.get('update_fields')
        anade = set()
        if antes is not None and antes['activo'] != self.activo:
            if not self.activo and not self.fecha_baja:
                self.fecha_baja = timezone.localdate()
            elif self.activo:
                self.fecha_baja = None
            anade.add('fecha_baja')
        otro_login = antes is None or (antes['login'] or '').lower() != (self.login or '').lower()
        if (self.cuenta_id is None and not self.cuenta_a_mano and otro_login and self.login
                and (campos is None or 'login' in campos)):
            self.cuenta = cuenta_de(self.login, self)
            anade.add('cuenta')
        if campos is not None and anade:
            kwargs['update_fields'] = {*campos, *anade}
        super().save(*args, **kwargs)

    def html_ubicacion(self):
        """En la ficha, su ruta y, si no es de la sede de la persona (no tiene por qué), con la suya delante."""
        u = self.ubicacion
        return format_html('<a href="{}">{}</a>', u.get_absolute_url(),
                           str(u) if u.sede_id == self.sede_id else u.texto_completo())

    def pestanas_extra(self):
        return [('maquinas', 'Máquinas', reverse('personas:asignacion_lista') + f'?contacto={self.pk}',
                 self.asignaciones.count()),
                ('licencias', 'Licencias', reverse('licencias:asignacionlicencia_lista')
                  + f'?contacto={self.pk}&vigencia=vigentes',
                 self.asignaciones_licencia.vigentes().count()),
                ('perifericos', 'Periféricos', reverse('perifericos:periferico_lista') + f'?usuario={self.pk}',
                 self.perifericos.count())]


class Prioridad(models.TextChoices):
    PRINCIPAL = 'principal', 'Principal'
    SECUNDARIA = 'secundaria', 'Secundaria'
    TERCIARIA = 'terciaria', 'Terciaria'
    INACTIVA = 'inactiva', 'Inactiva'


@seguir()
class Asignacion(Base):
    contacto = models.ForeignKey(Contacto, models.CASCADE, related_name='asignaciones', verbose_name='contacto')
    maquina = models.ForeignKey('maquinas.Maquina', models.CASCADE, related_name='asignaciones', verbose_name='máquina')
    rol = models.ForeignKey(RolContacto, models.PROTECT, related_name='asignaciones', verbose_name='rol')
    prioridad = models.CharField('prioridad', max_length=10, choices=Prioridad.choices, blank=True)

    URL = 'asignaciones'
    ICONO = 'ti-link'
    RELACIONADOS = ('contacto', 'maquina', 'rol')

    class Meta:
        ordering = ['maquina__nombre', 'rol__nombre', 'contacto__nombre']
        verbose_name = 'asignación'
        verbose_name_plural = 'asignaciones'
        constraints = [models.UniqueConstraint(fields=['contacto', 'maquina', 'rol'], name='asignacion_unica',
                                               violation_error_message='Ese contacto ya tiene ese rol en esa máquina.')]

    def __str__(self):
        return f'{self.contacto.login or self.contacto.nombre} → {self.maquina} ({self.rol})'
