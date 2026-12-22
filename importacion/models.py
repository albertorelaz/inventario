"""
Cada fichero (Excel o CSV) que se sube para cargar datos se guarda tal cual: se comprueba al subirlo, se vuelve a comprobar al
importarlo (por si el inventario ha cambiado entretanto) y luego queda constancia de quién lo cargó, cuándo y qué
se creó o cambió con él. El fichero en sí (lleva datos personales) se borra al importarlo o descartarlo, y los que se
quedan sin importar se descartan solos a los DIAS_SIN_IMPORTAR días.

Modo: «Solo altas» (el de siempre: lo que ya está no se toca) o «Altas y cambios»
(lo que ya está se cambia con lo que traiga el fichero), elegido al subirlo. Un Excel de varias hojas en una
instalación con datos, en la revisión: «Fusionar»
(es «Altas y cambios») o «Sobrescribir» (solo un superusuario: se borra el inventario y se carga el Excel, en la misma
transacción y con una copia cifrada antes; sobrescribir.py). Las cabeceras que no son de la plantilla
bloquean su hoja hasta marcarlas «ignorar» en la revisión: lo marcado se guarda aquí (ignoradas). Lo que se sube desde
una lista filtrada lleva lo que fijan sus filtros (fijos).

Entidad: de qué plantilla son sus hojas, su clave, o «varias» si son de más de una; es_global: si fue una importación
global (un Excel con más de una hoja de plantilla, todo o nada). Se apuntan al subirla y se ponen al día al importarla
(con lo que de verdad se ha leído).

El software de una auditoría (auditoria.py) también se sube y se guarda aquí, con su propia página: entidad AUDITORIA,
modo «Reemplazar por máquina» y el día de la auditoría (fecha_auditoria). No va por las plantillas ni por la cola. De
ella no se guarda el fichero sino lo leído de él (auditoria.guarda(): comprimido, en contenido), para no leerlo otra vez
en cada vista; se borra igual al importarla o descartarla.

En segundo plano: lo que no cabe en una petición se revisa y se importa en la cola de tareas (Tarea), que atiende un
proceso aparte. La importación lo dice (en_segundo_plano) y guarda lo que sale de revisarla (revision, revisada y el
Excel de las filas con errores, errores_excel), que es lo que enseña su página; al importarla o descartarla se vacía,
como su fichero.
"""
from datetime import timedelta

from django.conf import settings
from django.db import models, transaction
from django.urls import reverse
from django.utils import timezone


class Importacion(models.Model):
    class Estado(models.TextChoices):
        COMPROBADA = 'comprobada', 'Sin importar'
        HECHA = 'hecha', 'Importada'
        DESCARTADA = 'descartada', 'Descartada'

    class Modo(models.TextChoices):
        ALTAS = 'altas', 'Solo altas'
        CAMBIOS = 'cambios', 'Altas y cambios'
        SOBRESCRIBIR = 'sobrescribir', 'Sobrescribir'
        # el de una auditoría (auditoria.py): el software de cada máquina del fichero se reemplaza por el suyo
        REEMPLAZAR = 'reemplazar', 'Reemplazar por máquina'

    COLORES = {'comprobada': 'yellow', 'hecha': 'green', 'descartada': 'secondary'}
    DIAS_SIN_IMPORTAR = 30
    VARIAS = 'varias'           # entidad de las de más de una plantilla
    AUDITORIA = 'software-auditoria'        # entidad del software de una auditoría (no es una plantilla)
    # los modos de lo que va por las plantillas (los que se eligen en su revisión)
    MODOS_DE_PLANTILLA = (Modo.ALTAS, Modo.CAMBIOS, Modo.SOBRESCRIBIR)

    fichero = models.CharField('fichero', max_length=255)
    # un CSV es una sola hoja: la plantilla que se eligió al subirlo (vacía en los Excel)
    plantilla = models.CharField('plantilla', max_length=60, blank=True)
    # la clave de la plantilla de sus hojas, o «varias»
    entidad = models.CharField('entidad', max_length=60, default=VARIAS,
                               help_text='De qué plantilla son sus hojas (su clave), o «varias» si son de más de una.')
    es_global = models.BooleanField('importación global', default=False,
                                    help_text='Un Excel con más de una hoja de plantilla: todo o nada.')
    contenido = models.BinaryField('contenido')
    usuario = models.ForeignKey(settings.AUTH_USER_MODEL, models.SET_NULL, null=True, blank=True,
                                related_name='importaciones', verbose_name='subida por')
    subida = models.DateTimeField('subida', default=timezone.now)
    estado = models.CharField('estado', max_length=12, choices=Estado.choices, default=Estado.COMPROBADA)
    modo = models.CharField('modo', max_length=12, choices=Modo.choices, default=Modo.ALTAS,
                            help_text='Solo altas: lo que ya está no se toca. Altas y cambios: también se cambia. '
                                      'Sobrescribir: se borra el inventario y se carga el Excel. Reemplazar por '
                                      'máquina: el software de una auditoría reemplaza al de la anterior.')
    importada = models.DateTimeField('importada', null=True, blank=True)
    resultado = models.JSONField('resultado', default=dict, blank=True)
    # {hoja: [cabeceras]}: las que no son de la plantilla y se marcaron «ignorar» en la revisión
    ignoradas = models.JSONField('cabeceras ignoradas', default=dict, blank=True,
                                 help_text='Por hoja, las cabeceras que no son de la plantilla marcadas «ignorar» al '
                                           'revisar: no se leen.')
    # {clave de la plantilla: {campo: texto}}: lo que fija la lista filtrada desde la que se subió
    fijos = models.JSONField('valores fijos', default=dict, blank=True,
                             help_text='Subida desde una lista filtrada: lo que sus filtros ponen en todas las filas '
                                       'de la hoja de su plantilla.')
    # en la cola de tareas (Tarea): una vez en ella, se revisa y se importa siempre por ella
    en_segundo_plano = models.BooleanField('en segundo plano', default=False,
                                           help_text='Se revisa y se importa en la cola de tareas, no al momento.')
    # lo que sale de revisarla en segundo plano, o {'error': texto} si no se ha podido
    revision = models.JSONField('revisión guardada', default=dict, blank=True,
                                help_text='Lo que salió de revisarla en segundo plano (o por qué no se pudo).')
    revisada = models.DateTimeField('revisada', null=True, blank=True)
    errores_excel = models.BinaryField('Excel de las filas con errores', default=b'', editable=False)
    # solo la de una auditoría: el día en que se hizo (el «Desde» de lo que apunta y su «Última vez visto»)
    fecha_auditoria = models.DateField('fecha de la auditoría', null=True, blank=True)

    NO_SE_IMPORTA = True        # la rellena la propia aplicación: solo se exporta
    # lo que pesa: las listas y las exportaciones no lo leen (defer)
    PESADOS = ('contenido', 'revision', 'errores_excel')

    class Meta:
        ordering = ['-subida']
        verbose_name = 'importación'
        verbose_name_plural = 'importaciones'

    def __str__(self):
        return f'{self.fichero} ({self.subida:%d/%m/%Y %H:%M})'

    def get_absolute_url(self):
        if self.es_auditoria:
            return reverse('importacion:auditoria_revision', args=[self.pk])
        return reverse('importacion:revision', args=[self.pk])

    @property
    def es_auditoria(self):
        """¿Es el software de una auditoría (auditoria.py), con su propia página, y no un fichero de plantillas?"""
        return self.entidad == self.AUDITORIA

    @property
    def color(self):
        return self.COLORES.get(self.estado, 'secondary')

    @property
    def entidad_texto(self):
        """La entidad como se ve: el nombre de la hoja de su plantilla («Sedes»), «Varias» o, si la plantilla ya no
        existe (una categoría borrada), su clave."""
        return entidad_texto(self.entidad)

    @staticmethod
    def entidad_de(claves):
        """La entidad de unas hojas (las claves de sus plantillas): la de todas, o «varias»."""
        claves = set(claves)
        return claves.pop() if len(claves) == 1 else Importacion.VARIAS

    @property
    def lo_importado(self):
        """Lo que resumen y borradas miran del resultado: el de lista.ligeras() (anotado sin cargar el resultado, que en
        una importación grande lleva miles de filas: sus totales, sus hojas, lo borrado y la copia) o el resultado."""
        ligero = self.__dict__.get('ligero')
        if ligero is not None:          # lo que el resultado no tiene viene vacío (null)
            return {k: v for k, v in ligero.items() if v is not None}
        return self.resultado or {}

    @property
    def en_la_cola(self):
        """Lo que hace su tarea activa en la cola («En cola», «Revisando 45 %», «Importando 12 %»), o '': de
        lista.ligeras() (una subconsulta, sin una consulta por fila)."""
        tarea = self.__dict__.get('tarea_activa')
        if not tarea:
            return ''
        if tarea['estado'] == Tarea.Estado.EN_COLA:
            return 'En cola'
        hace = 'Importando' if tarea['tipo'] == Tarea.Tipo.IMPORTAR else 'Revisando'
        if tarea.get('total'):
            return f'{hace} {min(100, (tarea.get("hechas") or 0) * 100 // tarea["total"])} %'
        return hace

    @property
    def resumen(self):
        """El resultado en pocas palabras («3 altas · 1 cambio · 2 con errores»), solo de las importadas."""
        if self.estado != self.Estado.HECHA:
            return ''
        r = self.lo_importado
        partes = [f'{r.get("creadas", 0)} alta{"s" if r.get("creadas", 0) != 1 else ""}']
        if borradas := self.borradas:
            # las de una auditoría, después de las altas: lo que quita de las máquinas
            partes.insert(len(partes) if self.es_auditoria else 0,
                          f'{borradas} {"quitada" if self.es_auditoria else "borrada"}{"s" if borradas != 1 else ""}')
        for clave, una, varias in (('cambiadas', 'cambio', 'cambios'), ('completadas', 'completada', 'completadas'),
                                   ('existentes', 'ya estaba', 'ya estaban'), ('errores', 'con errores', 'con errores')):
            if r.get(clave):
                partes.append(f'{r[clave]} {una if r[clave] == 1 else varias}')
        return ' · '.join(partes)

    @property
    def borradas(self):
        """Las filas que borró al sobrescribir, o las del software instalado que quitó una auditoría (0 si ninguna)."""
        return sum(n for _, n in (self.lo_importado.get('borradas') or ()))

    def descarta(self):
        """Se descarta, si sigue sin importar: se borran su fichero y lo que salió de revisarlo, y lo suyo que estaba en
        la cola (o en marcha) se para. Con un UPDATE que mira a la vez que sigue comprobada: una importación que acaba
        mientras tanto (en la petición, como la de una auditoría, su fila está bloqueada hasta entonces: esto espera a
        que acabe) no pasa a descartada con lo suyo ya en el inventario. Devuelve si se ha descartado: no, si
        entretanto se ha importado o ya estaba descartada."""
        with transaction.atomic():
            vacia = {'contenido': b'', 'revision': {}, 'errores_excel': b''}
            if not type(self).objects.filter(pk=self.pk, estado=self.Estado.COMPROBADA).update(
                    estado=self.Estado.DESCARTADA, **vacia):
                return False
            self.estado = self.Estado.DESCARTADA
            for campo, valor in vacia.items():
                setattr(self, campo, valor)
            Tarea.para_las_de([self.pk])
        return True

    @classmethod
    def descarta_antiguas(cls, ahora=None):
        """Las que llevan más de DIAS_SIN_IMPORTAR días sin importar se descartan (y se borra su fichero), y lo suyo
        que estaba en la cola se para. Las que tienen una tarea en marcha, no: su fila está bloqueada mientras se
        importa (y no se espera a que acabe). Lo hace la limpieza diaria (importacion/limpiezas.py) y, por si no está
        en marcha, la página de importar. Devuelve cuántas."""
        ahora = ahora or timezone.now()
        limite = ahora - timedelta(days=cls.DIAS_SIN_IMPORTAR)
        with transaction.atomic():
            viejas = list(cls.objects.filter(estado=cls.Estado.COMPROBADA, subida__lt=limite)
                          .exclude(tareas__estado=Tarea.Estado.EN_MARCHA)
                          .select_for_update(skip_locked=True).values_list('pk', flat=True))
            Tarea.para_las_de(viejas, ahora)
            return cls.objects.filter(pk__in=viejas).update(estado=cls.Estado.DESCARTADA, contenido=b'',
                                                             revision={}, errores_excel=b'')


class Tarea(models.Model):
    """Una tarea de la cola de la importación en segundo plano: revisar o importar una importación. Quién la
    pidió y cuándo, por dónde va (fase, hoja, hechas de total: lo apunta el proceso que la atiende mientras tanto, con
    su latido, y la página lo enseña) y cómo ha acabado (estado y, si no ha ido bien, error). parar: lo pide la
    página, y el proceso para el trabajo (no se guarda nada). datos: lo que necesita el trabajo (al importar, la
    huella de la revisión que se vio). La rellena la propia aplicación: ni se importa ni tiene historial."""

    class Tipo(models.TextChoices):
        REVISAR = 'revisar', 'Revisar'
        IMPORTAR = 'importar', 'Importar'

    class Estado(models.TextChoices):
        EN_COLA = 'en_cola', 'En cola'
        EN_MARCHA = 'en_marcha', 'En marcha'
        HECHA = 'hecha', 'Hecha'
        FALLIDA = 'fallida', 'Ha fallado'
        INTERRUMPIDA = 'interrumpida', 'Interrumpida'
        PARADA = 'parada', 'Parada'

    ACTIVAS = (Estado.EN_COLA, Estado.EN_MARCHA)
    DIAS_TERMINADAS = 30        # las terminadas se borran a los 30 días (la limpieza diaria: importacion/limpiezas.py)
    NO_SE_IMPORTA = True

    importacion = models.ForeignKey(Importacion, models.CASCADE, related_name='tareas', verbose_name='importación')
    tipo = models.CharField('tipo', max_length=10, choices=Tipo.choices)
    estado = models.CharField('estado', max_length=12, choices=Estado.choices, default=Estado.EN_COLA)
    pedida_por = models.ForeignKey(settings.AUTH_USER_MODEL, models.SET_NULL, null=True, blank=True,
                                   related_name='tareas_de_importacion', verbose_name='pedida por')
    pedida = models.DateTimeField('pedida', default=timezone.now)
    empezada = models.DateTimeField('empezada', null=True, blank=True)
    terminada = models.DateTimeField('terminada', null=True, blank=True)
    # la última vez que el proceso que la atiende apuntó por dónde va
    latido = models.DateTimeField('latido', null=True, blank=True)
    fase = models.CharField('fase', max_length=120, blank=True)
    hoja = models.CharField('hoja', max_length=100, blank=True)
    hechas = models.PositiveIntegerField('filas hechas', default=0)
    total = models.PositiveIntegerField('filas en total', default=0)
    parar = models.BooleanField('parar', default=False)
    intentos = models.PositiveSmallIntegerField('intentos', default=0)
    datos = models.JSONField('datos', default=dict, blank=True)
    error = models.TextField('error', blank=True)

    class Meta:
        ordering = ['pedida', 'pk']
        indexes = [models.Index(fields=['estado', 'pedida'], name='importacion_tarea_cola')]
        verbose_name = 'tarea de importación'
        verbose_name_plural = 'tareas de importación'

    def __str__(self):
        return f'{self.get_tipo_display()} ({self.get_estado_display().lower()})'

    @property
    def activa(self):
        return self.estado in self.ACTIVAS

    @property
    def porcentaje(self):
        """Las filas hechas de la fase, en tanto por ciento (0 si no se sabe cuántas tiene)."""
        return min(100, self.hechas * 100 // self.total) if self.total else 0

    @classmethod
    def para_las_de(cls, importaciones, ahora=None):
        """Las tareas en cola de esas importaciones (sus pk) pasan a «Parada»: se han descartado (las que están en marcha
        se paran: parar). Devuelve cuántas estaban en cola."""
        cls.objects.filter(importacion__in=importaciones, estado=cls.Estado.EN_MARCHA).update(parar=True)
        return cls.objects.filter(importacion__in=importaciones, estado=cls.Estado.EN_COLA).update(
            estado=cls.Estado.PARADA, terminada=ahora or timezone.now(), error='Se ha descartado la importación.')


def entidad_texto(entidad):
    """Cómo se ve una entidad (Importacion.entidad): el nombre de la hoja de su plantilla, «Varias», «Software de la
    auditoría» o la clave."""
    if entidad == Importacion.VARIAS:
        return 'Varias'
    if entidad == Importacion.AUDITORIA:
        return 'Software de la auditoría'
    from .plantillas import por_clave
    p = por_clave(entidad)
    return p.hoja if p is not None else entidad
