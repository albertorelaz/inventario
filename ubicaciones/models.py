import re

from django.core.exceptions import ValidationError
from django.db import models
from django.db.models import Q
from django.db.models.functions import Lower
from django.utils.html import format_html

from nucleo import iconos
from nucleo.historial import seguir
from nucleo.models import Base


class EstadoSede(models.TextChoices):
    ACTIVA = 'activa', 'Activa'
    PLANIFICADA = 'planificada', 'Planificada'
    RETIRADA = 'retirada', 'Retirada'


COLORES_SEDE = {'activa': 'green', 'planificada': 'cyan', 'retirada': 'red'}

ICONO_UBICACION = 'ti-map-pin'
# tipo de ubicación (su nombre en minúsculas) -> icono, para los que no tienen uno propio: los que trae la instalación
# y algún nombre parecido que se suele usar
ICONOS_POR_NOMBRE = {
    'edificio': 'ti-building',
    'planta': 'ti-stairs',
    'aula': 'ti-school',
    'despacho': 'ti-briefcase',
    'oficina': 'ti-briefcase',
    'cpd': 'ti-server-2',
    'sala sai': 'ti-battery-charging',
    'armario o rack': 'ti-server',
    'armario': 'ti-server',
    'rack': 'ti-server',
    'puesto': 'ti-armchair',
    'almacén': 'ti-building-warehouse',
    'laboratorio': 'ti-flask',
}
RE_ICONO = re.compile(r'ti-[a-z0-9]+(-[a-z0-9]+)*')


@seguir()
class TipoUbicacion(Base):
    """Los tipos de sitio de la organización (Edificio, Planta, Aula, CPD, Armario o rack...), cada uno con su icono."""
    nombre = models.CharField('nombre', max_length=60)
    icono_propio = models.CharField('icono', max_length=60, blank=True,
                                    help_text='Cualquier icono de Tabler Icons (escribe en inglés para buscarlo: '
                                              'server, school...). Vacío: uno según el nombre.')

    URL = 'tipos'
    CLAVE_NATURAL = ('nombre',)     # importar: la restricción única es sin distinguir mayúsculas (por expresión)
    ICONO = 'ti-category-2'

    class Meta:
        ordering = ['nombre']
        verbose_name = 'tipo de ubicación'
        verbose_name_plural = 'tipos de ubicación'
        constraints = [models.UniqueConstraint(Lower('nombre'), name='tipo_ubicacion_unico',
                                               violation_error_message='Ya hay un tipo de ubicación con ese nombre.')]

    def __str__(self):
        return self.nombre

    def clean(self):
        icono = (self.icono_propio or '').strip().lower()
        if icono and not icono.startswith('ti-'):
            icono = f'ti-{icono}'          # «server» es el icono ti-server
        if icono and not RE_ICONO.fullmatch(icono):
            raise ValidationError({'icono_propio': 'Tiene que ser el nombre de un icono de Tabler: ti-server, '
                                                   'ti-building...'})
        self.icono_propio = icono

    def icono_visible(self):
        """El suyo o, si no tiene, uno según su nombre (el de las ubicaciones si no se conoce)."""
        return self.icono_propio or ICONOS_POR_NOMBRE.get(self.nombre.strip().lower(), ICONO_UBICACION)

    def icono(self):
        return self.icono_visible(), None

    def html_icono_propio(self):
        """En la ficha, el icono además de su nombre."""
        return format_html('{}{}', iconos.html(self.icono_propio, clase='me-1'), self.icono_propio)


# separan la sede de la ruta de una ubicación («Sede central · Edificio B / Planta 1») y cada nivel de la ruta del
# siguiente: no pueden ir en el nombre de una sede ni en el de una ubicación
SEPARA_SEDE = ' · '
SEPARA_NIVELES = ' / '
# como los lee rutas.limpia: el «·» entre espacios separa la sede; la «/» con un espacio a algún lado («Edificio B
# /Planta 1» también), cada nivel. Pegados a las dos palabras son parte del nombre («Sede·Norte», «Sala E/S»)
PUNTO_DE_SEDE = re.compile(r'\s·\s')
BARRA_DE_NIVEL = re.compile(r'\s/|/\s')
# una ubicación dentro de otra, como mucho a estos niveles (las que están directamente en la sede son el 1):
# edificio, planta, sala, armario...
MAX_NIVELES = 10


@seguir()
class Sede(Base):
    nombre = models.CharField('nombre', max_length=100)
    codigo = models.CharField('código', max_length=20, blank=True,
                              help_text='Corto y sin repetir (por ejemplo MAD1): para los nombres de los equipos, las '
                                        'listas y los filtros.')
    estado = models.CharField('estado', max_length=20, choices=EstadoSede.choices, default=EstadoSede.ACTIVA)
    direccion = models.CharField('dirección postal', max_length=200, blank=True)
    zona_horaria = models.CharField('zona horaria', max_length=50, default='Europe/Madrid')
    responsable = models.ForeignKey('personas.Contacto', models.SET_NULL, null=True, blank=True,
                                    related_name='sedes_a_cargo', verbose_name='responsable')
    etiquetas = models.ManyToManyField('nucleo.Etiqueta', blank=True, related_name='sedes', verbose_name='etiquetas')

    URL = 'sedes'
    ICONO = 'ti-building'
    COLORES_ESTADO = COLORES_SEDE
    CLAVE_NATURAL = ('nombre',)     # importar: la restricción única es sin mayúsculas (por expresión)
    RELACIONADOS = ('responsable',)
    RELACIONADO_COMO = {'responsable': 'a su cargo'}
    # las que no salen en los desplegables de lo nuevo (lo que ya está en ellas la sigue enseñando, con un aviso, para
    # moverlo): FormularioBase._sin_retirados
    RETIRADOS = Q(estado=EstadoSede.RETIRADA)

    class Meta:
        ordering = ['nombre']
        verbose_name = 'sede'
        verbose_name_plural = 'sedes'
        constraints = [models.UniqueConstraint(Lower('nombre'), name='sede_nombre_unico',
                                               violation_error_message='Ya hay una sede con ese nombre.'),
                       models.UniqueConstraint(Lower('codigo'), condition=~Q(codigo=''), name='sede_codigo_unico',
                                               violation_error_message='Ya hay una sede con ese código.')]

    def __str__(self):
        return self.nombre

    def clean(self):
        nombre = (self.nombre or '').strip()
        if PUNTO_DE_SEDE.search(nombre):
            raise ValidationError({'nombre': f'Quita el «{SEPARA_SEDE.strip()}» entre espacios (pon un guion): '
                                             f'separa la sede de la ruta de una ubicación («Sede central'
                                             f'{SEPARA_SEDE}Planta 1»).'})
        if nombre and Sede.objects.filter(nombre__iexact=nombre).exclude(pk=self.pk).exists():
            raise ValidationError({'nombre': 'Ya hay una sede con ese nombre (aunque cambien las mayúsculas).'})


# la ruta se recalcula sola al guardar (también la de lo que tiene dentro): no cuenta como un cambio en el historial
@seguir('ruta')
class Ubicacion(Base):
    sede = models.ForeignKey(Sede, models.PROTECT, related_name='ubicaciones', verbose_name='sede')
    padre = models.ForeignKey('self', models.PROTECT, null=True, blank=True, related_name='hijas',
                              verbose_name='dentro de')
    nombre = models.CharField('nombre', max_length=100)
    tipo = models.ForeignKey(TipoUbicacion, models.PROTECT, null=True, blank=True, related_name='ubicaciones',
                             verbose_name='tipo')
    estado = models.CharField('estado', max_length=20, choices=EstadoSede.choices, default=EstadoSede.ACTIVA)
    # el mapa de la red (conexiones/mapa.py): sin marcar, ni ella ni nada de lo que tiene dentro, aunque lo de dentro
    # esté marcado (cada una guarda su marca: al volver a marcar esta, cada una de dentro sale o no según la suya)
    en_mapa = models.BooleanField('en el mapa', default=True,
                                  help_text='Sale en el mapa de la red (Conexiones → Mapa de red) con sus máquinas. '
                                            'Sin marcar, ni ella ni nada de lo que tiene dentro (las ubicaciones de '
                                            'dentro y sus máquinas), aunque lo tengan marcado.')
    responsable = models.ForeignKey('personas.Contacto', models.SET_NULL, null=True, blank=True,
                                    related_name='ubicaciones_a_cargo', verbose_name='responsable')
    etiquetas = models.ManyToManyField('nucleo.Etiqueta', blank=True, related_name='ubicaciones',
                                       verbose_name='etiquetas')
    # «Edificio B / Planta 1»: los nombres desde la que está directamente en la sede hasta esta, guardados para que
    # las listas y los desplegables la enseñen sin una consulta por fila. La pone save() (y la de las de dentro)
    ruta = models.TextField('ruta', blank=True, default='', editable=False)

    URL = ''
    ICONO = ICONO_UBICACION
    COLORES_ESTADO = COLORES_SEDE
    # importar: una por sede, sitio («Dentro de») y nombre (las restricciones únicas son por expresión)
    CLAVE_NATURAL = ('sede', 'padre', 'nombre')
    RELACIONADOS = ('sede', 'padre', 'tipo', 'responsable')
    RELACIONADO_COMO = {'responsable': 'a su cargo'}
    NO_FICHA = ('ruta',)            # es el título de la ficha
    # una ubicación retirada, o de una sede retirada, no sale en los desplegables de lo nuevo
    RETIRADOS = Q(estado=EstadoSede.RETIRADA) | Q(sede__estado=EstadoSede.RETIRADA)
    # lo que lee texto_completo() de otras tablas: los desplegables y las etiquetas de los filtros lo piden en la
    # misma consulta (nucleo/formularios.py y nucleo/filtros.py)
    LEE_TEXTO_COMPLETO = ('sede',)

    class Meta:
        ordering = ['sede__nombre', 'ruta']
        verbose_name = 'ubicación'
        verbose_name_plural = 'ubicaciones'
        # el nombre, sin repetir entre hermanas sin distinguir mayúsculas: entre las que están directamente en la sede
        # y entre las que están dentro de la misma (un «Armario 1» en cada planta)
        constraints = [
            models.UniqueConstraint('sede', Lower('nombre'), condition=Q(padre__isnull=True),
                                    name='ubicacion_unica_en_la_sede',
                                    violation_error_message='Ya hay una ubicación con ese nombre directamente en la '
                                                            'sede.'),
            models.UniqueConstraint('padre', Lower('nombre'), condition=Q(padre__isnull=False),
                                    name='ubicacion_unica_dentro_de_otra',
                                    violation_error_message='Ya hay una ubicación con ese nombre dentro de la misma '
                                                            'ubicación.'),
        ]

    def __str__(self):
        """Su ruta dentro de la sede («Edificio B / Planta 1»): donde se sabe la sede (la lista de ubicaciones, con su
        columna Sede; la ficha). Donde no, texto_completo() (la columna Ubicación de las máquinas y los periféricos)."""
        return self.ruta or self.nombre

    def texto_completo(self):
        """«Sede central · Edificio B / Planta 1»: donde no se sabe la sede (un desplegable con las de todas, la
        etiqueta de un filtro). Lee la sede: pídela con LEE_TEXTO_COMPLETO."""
        return f'{self.sede.nombre}{SEPARA_SEDE}{self}'

    def icono(self):
        """El de su tipo (el de las ubicaciones si no tiene)."""
        return (self.tipo.icono_visible() if self.tipo_id else ICONO_UBICACION), None

    def ruta_calculada(self):
        """La ruta que le toca: la de la que la contiene (la guardada, que es la de ahora aunque se tenga una copia
        vieja de ella) y su nombre (sin espacios a los lados, como lo guarda la web)."""
        if not self.padre_id:
            return self.nombre.strip()
        de_arriba = Ubicacion.objects.filter(pk=self.padre_id).values_list('ruta', flat=True).first()
        return f'{de_arriba or self.padre.nombre.strip()}{SEPARA_NIVELES}{self.nombre.strip()}'

    def save(self, *args, **kwargs):
        """Con su ruta al día y, si ha cambiado (otro nombre, otro sitio), la de todo lo que tiene dentro. Lo que
        cambia el nombre o el sitio sin save() (un update() de un script) deja las rutas viejas."""
        ruta = self.ruta_calculada()
        cambia = bool(self.pk) and ruta != Ubicacion.objects.filter(pk=self.pk).values_list('ruta', flat=True).first()
        self.ruta = ruta
        campos = kwargs.get('update_fields')
        if campos is not None:
            kwargs['update_fields'] = {*campos, 'ruta'}
        super().save(*args, **kwargs)
        if cambia:
            self.rehace_rutas_de_dentro()

    def rehace_rutas_de_dentro(self):
        """Las rutas de lo que tiene dentro, nivel a nivel (una consulta y una actualización por nivel, no por
        ubicación). No pasa por save() ni cuenta como un cambio en el historial: su nombre y su sitio no cambian."""
        self._rehace_por_niveles({self.pk: self.ruta}, {self.pk})

    @classmethod
    def rehace_rutas(cls):
        """Las rutas de todas, desde las que están directamente en su sede: para lo que cambia nombres o sitios sin
        save() (exporta_global, al apañar los nombres repetidos)."""
        arriba = [cls(pk=pk, ruta=nombre.strip()) for pk, nombre in cls.objects.filter(padre=None)
                  .values_list('pk', 'nombre')]
        cls.objects.bulk_update(arriba, ['ruta'], batch_size=500)
        cls._rehace_por_niveles({u.pk: u.ruta for u in arriba}, {u.pk for u in arriba})

    @staticmethod
    def _rehace_por_niveles(de_arriba, vistas):
        """Las rutas de las que están dentro de las de de_arriba ({pk: su ruta}), nivel a nivel (una consulta y una
        actualización por nivel, no por ubicación), sin volver a las ya vistas."""
        while de_arriba:
            hijas = [Ubicacion(pk=pk, ruta=f'{de_arriba[padre]}{SEPARA_NIVELES}{nombre.strip()}')
                     for pk, padre, nombre in Ubicacion.objects.filter(padre_id__in=de_arriba).exclude(pk__in=vistas)
                     .values_list('pk', 'padre_id', 'nombre')]
            Ubicacion.objects.bulk_update(hijas, ['ruta'], batch_size=500)
            vistas.update(h.pk for h in hijas)
            de_arriba = {h.pk: h.ruta for h in hijas}

    def _niveles_dentro(self, hasta):
        """Cuántos niveles tiene por debajo lo que hay dentro de ella (0 si nada); deja de contar al pasar de
        `hasta`."""
        if not self.pk:
            return 0
        niveles, ids = 0, [self.pk]
        while niveles <= hasta:
            ids = list(Ubicacion.objects.filter(padre_id__in=ids).values_list('pk', flat=True))
            if not ids:
                break
            niveles += 1
        return niveles

    # lo que está en una ubicación (las ubicaciones de dentro, lo que tiene su ubicación en ella): sigue a su sede
    DENTRO = (('hijas', 'ubicación', 'ubicaciones'), ('maquinas', 'máquina', 'máquinas'),
              ('perifericos', 'periférico', 'periféricos'), ('personas', 'persona', 'personas'))

    def _dentro_si_cambia_de_sede(self):
        """Si la ubicación ya guardada cambia de sede, lo que tiene dentro («2 ubicaciones», «1 máquina»...): se
        quedaría en la sede de antes, debajo de una de la otra (sin «Dónde está», fuera de lo que tiene dentro). Si no
        cambia de sede o no tiene nada dentro, []."""
        if not self.pk or not self.sede_id:
            return []
        antes = Ubicacion.objects.filter(pk=self.pk).values_list('sede_id', flat=True).first()
        if antes is None or antes == self.sede_id:
            return []
        salida = []
        for relacion, una, varias in self.DENTRO:
            n = getattr(self, relacion).count()
            if n:
                salida.append(f'{n} {una if n == 1 else varias}')
        return salida

    def clean(self):
        errores = {}
        nombre = (self.nombre or '').strip()
        if BARRA_DE_NIVEL.search(nombre):
            errores['nombre'] = (f'Quita la «{SEPARA_NIVELES.strip()}» con un espacio a algún lado (pon un guion; pegada '
                                 'a las dos palabras, como en «Sala E/S», sí vale): separa cada nivel de la ruta '
                                 f'(«Edificio B{SEPARA_NIVELES}Planta 1»).')
        nivel = 1           # las que están directamente en la sede
        if self.padre_id:
            p, vistas = self.padre, set()
            if p.sede_id != self.sede_id:
                errores['padre'] = 'Tiene que estar en la misma sede.'
            while p is not None and p.pk not in vistas and 'padre' not in errores:
                if p.pk == self.pk:
                    errores['padre'] = 'Una ubicación no puede estar dentro de sí misma.'
                vistas.add(p.pk)
                nivel += 1
                p = p.padre if p.padre_id else None
        if 'padre' not in errores and (dentro := self._dentro_si_cambia_de_sede()):
            errores['sede'] = (f'No se puede cambiar de sede: tiene dentro {", ".join(dentro)}, que se quedarían en la '
                               'otra. Llévalo antes a otro sitio, o crea la ubicación en la sede nueva y mueve allí lo '
                               'que tiene dentro.')
        if 'padre' not in errores:
            # contando su sitio y lo más hondo de lo que tiene dentro (al moverla, sus hijas van con ella)
            if nivel > MAX_NIVELES:
                errores['padre'] = (f'Como mucho {MAX_NIVELES} niveles, una dentro de otra: aquí quedaría en el nivel '
                                    f'{nivel}.')
            elif nivel + self._niveles_dentro(MAX_NIVELES - nivel) > MAX_NIVELES:
                errores['padre'] = (f'Con lo que tiene dentro pasaría de {MAX_NIVELES} niveles, una dentro de otra: '
                                    'elige un sitio menos hondo o saca antes algo de lo que tiene dentro.')
        if errores:
            raise ValidationError(errores)

    def validate_constraints(self, exclude=None):
        """Las restricciones únicas, con un mensaje que dice dónde está la otra (el de la restricción es fijo). Va aquí
        y no en clean(), que no sabe qué campos se dejan sin comprobar: al importar, el «Dentro de» que crea otra fila
        del mismo fichero aún va vacío, y la que va dentro de esa nueva se daría por repetida con una de la sede."""
        nombre = (self.nombre or '').strip()
        if not {'sede', 'padre', 'nombre'} & set(exclude or ()) and nombre and (self.padre_id or self.sede_id):
            hermanas = Ubicacion.objects.filter(nombre__iexact=nombre).exclude(pk=self.pk)
            hermanas = (hermanas.filter(padre_id=self.padre_id) if self.padre_id
                        else hermanas.filter(sede_id=self.sede_id, padre__isnull=True))
            if hermanas.exists():
                donde = str(self.padre) if self.padre_id else self.sede.nombre
                raise ValidationError({'nombre': f'Ya hay una ubicación con ese nombre dentro de «{donde}».'})
        super().validate_constraints(exclude=exclude)
