import django_tables2 as tables
from django.utils.html import format_html, format_html_join

from nucleo.tablas import ColumnaEstado, ColumnaHace, TablaBase

from . import catalogo, encontradas
from .models import (EquipoDescubierto, GestionRedfish, PerfilAcceso, WebEncontrada, estado_redfish, html_certificado,
                     html_codigo)


class PerfilAccesoTabla(TablaBase):
    nombre = tables.Column(linkify=True)
    # si están guardadas y se pueden leer, nunca su valor
    claves = tables.Column(empty_values=(), orderable=False, verbose_name='Claves')

    class Meta(TablaBase.Meta):
        model = PerfilAcceso
        fields = ('nombre', 'tipo', 'usuario', 'puerto', 'espera', 'reintentos', 'claves')

    def render_claves(self, record):
        texto, color = record.estado_claves()
        return format_html('<span class="badge bg-{}-lt">{}</span>', color, texto)


def html_fabricante(c):
    """El fabricante calculado (catalogo.Calculado): el del catálogo, con de dónde sale; si no está, lo que dice la
    lista de la MAC, en gris."""
    if c.fabricante is not None:
        por = format_html(' <span class="text-secondary small">{}</span>', '· por la MAC') if c.por == 'MAC' else ''
        return format_html('<a href="{}">{}</a>{}', c.fabricante.get_absolute_url(), c.fabricante, por)
    if c.de_la_mac:
        return format_html('<span class="text-secondary" title="No está en el catálogo de fabricantes">{} (por la '
                           'MAC)</span>', c.de_la_mac)
    return '—'


class EquipoDescubiertoTabla(TablaBase):
    # accessor='pk' en lo que se calcula: si no, la tabla lo buscaría fila a fila
    equipo = tables.Column(accessor='pk', linkify=lambda record: record.get_absolute_url(), verbose_name='Equipo',
                           order_by=('nombre', 'mac'))
    mac = tables.Column(verbose_name='MAC')
    ip = tables.Column(linkify=True, verbose_name='IP', order_by=('ip__direccion',))
    fabricante_calculado = tables.Column(accessor='pk', empty_values=(), orderable=False, verbose_name='Fabricante')
    sistema = tables.Column(accessor='pk', empty_values=(), orderable=False, verbose_name='Sistema operativo')
    segmento = tables.Column(accessor='pk', empty_values=(), orderable=False, verbose_name='Segmento')
    visto_por = tables.Column(linkify=True)
    ultima_vez = ColumnaHace(verbose_name='Última vez visto')
    estado = ColumnaEstado()
    maquina = tables.Column(accessor='pk', empty_values=(), verbose_name='Máquina', order_by=('maquina__nombre',))

    class Meta(TablaBase.Meta):
        model = EquipoDescubierto
        fields = ('equipo', 'mac', 'ip', 'fabricante_calculado', 'sistema', 'segmento', 'fuente', 'visto_por',
                  'ultima_vez', 'estado', 'maquina')

    def precarga(self, registros):
        self.calculados = catalogo.calcula(registros)

    def render_equipo(self, record):
        return str(record)

    def render_mac(self, value):
        return str(value).upper()

    def render_ip(self, value):
        return str(value)

    def render_fabricante_calculado(self, record):
        return html_fabricante(self.calculados[record.pk])

    def render_sistema(self, record):
        return self.calculados[record.pk].sistema or '—'

    def render_segmento(self, record):
        s = self.calculados[record.pk].segmento
        return format_html('<a href="{}">{}</a>', s.get_absolute_url(), s) if s else '—'

    def render_maquina(self, record):
        if record.maquina_id:
            return format_html('<a href="{}">{}</a>', record.maquina.get_absolute_url(), record.maquina)
        c = self.calculados[record.pk]
        if c.propuesta is not None:
            return format_html('<span class="text-secondary">¿<a href="{}">{}</a>? (su {})</span>',
                               c.propuesta.get_absolute_url(), c.propuesta, c.propuesta_por)
        return '—'


# ---------------------------------------------------------------------------------------------- apps encontradas
def texto(valor):
    """Un texto leído de la red, tal cual (escapado) y entero al pasar el ratón: la celda lo corta."""
    return format_html('<span title="{}">{}</span>', valor, valor) if valor else '—'


# el color de cada categoría (escaner/huellas_web.CATEGORIAS)
COLORES_CATEGORIA = {'gestion_remota': 'purple', 'hipervisor': 'indigo', 'red': 'cyan', 'cortafuegos': 'red',
                     'impresora': 'teal', 'energia': 'orange', 'almacenamiento': 'blue', 'camara': 'pink',
                     'telefonia': 'lime', 'industrial': 'yellow', 'panel': 'azure', 'monitorizacion': 'green',
                     'aplicaciones': 'blue', 'windows': 'secondary', 'por_defecto': 'secondary',
                     'sin_clasificar': 'secondary'}


def html_situacion(situacion, aplicaciones):
    """La situación de una web (encontradas.Situacion), con su color, y las aplicaciones del inventario con las que
    casa (enlazadas)."""
    insignia = format_html('<span class="badge bg-{}-lt">{}</span>', encontradas.COLORES[situacion], situacion.label)
    if not aplicaciones:
        return insignia
    enlaces = format_html_join(', ', '<a href="{}">{}</a>', ((a.get_absolute_url(), a) for a in aplicaciones))
    return format_html('{} {}', insignia, enlaces)


class WebEncontradaTabla(TablaBase):
    # lo leído de la red se pinta como texto (escapado); la URL solo se enlaza si es una web (http o https)
    titulo = tables.Column(linkify=lambda record: record.get_absolute_url(), empty_values=(), verbose_name='Título')
    url = tables.Column(empty_values=(), verbose_name='URL')
    # el nombre con el que se ha leído (un servidor con varias webs en la misma IP); vacío, la pedida a la IP
    host = tables.Column(verbose_name='Nombre')
    maquina = tables.Column(accessor='puerto__ip__maquina', linkify=True, verbose_name='Máquina',
                            order_by=('puerto__ip__maquina__nombre',))
    ip = tables.Column(accessor='puerto__ip', linkify=True, verbose_name='IP', order_by=('puerto__ip__direccion',))
    puerto = tables.Column(accessor='puerto__puerto', linkify=lambda record: record.puerto.get_absolute_url(),
                           verbose_name='Puerto', order_by=('puerto__puerto',))
    codigo = tables.Column(verbose_name='Código HTTP')
    servidor = tables.Column(verbose_name='Servidor')
    certificado = tables.Column(verbose_name='Certificado', order_by=('certificado__caducidad',))
    ultima_vez = ColumnaHace(verbose_name='Vista por última vez')
    estado = tables.Column(empty_values=(), verbose_name='Estado')
    primera_vez = ColumnaHace(verbose_name='Primera vez vista')
    tipo = tables.Column(verbose_name='Tipo de contenido')
    error = tables.Column(verbose_name='Último error')
    # qué es (escaner/huellas_web.py) y, la gestión remota de un servidor, a qué máquina gestiona (o cuántas se
    # sugieren)
    categoria = tables.Column(verbose_name='Categoría', empty_values=())
    producto = tables.Column(verbose_name='Producto')
    gestiona = tables.Column(accessor='maquina_gestionada', verbose_name='Gestiona a', empty_values=(),
                             order_by=('maquina_gestionada__nombre',))
    # cómo va su lectura por Redfish (GestionRedfish), si tiene perfil
    redfish = tables.Column(accessor='pk', verbose_name='Redfish', empty_values=(), orderable=False)
    cifrado_debil = tables.Column(verbose_name='Cifrado débil')

    OPCIONALES = ('host', 'ip', 'primera_vez', 'tipo', 'error', 'cifrado_debil', 'redfish')

    class Meta(TablaBase.Meta):
        model = WebEncontrada
        fields = ('titulo', 'url', 'host', 'maquina', 'ip', 'puerto', 'codigo', 'categoria', 'producto', 'gestiona',
                  'redfish', 'servidor', 'certificado', 'ultima_vez', 'estado', 'primera_vez', 'tipo', 'error',
                  'cifrado_debil')

    def precarga(self, registros):
        # las aplicaciones con las que casa cada una, para todas las filas a la vez (encontradas.en_el_inventario), y
        # las máquinas que se sugieren para las gestiones remotas sin asociar (gestion.sugerencias_de)
        from . import gestion
        peticion = getattr(self, 'request', None)
        self.inventario = encontradas.en_el_inventario(registros, encontradas.indice(peticion))
        self.sugeridas = gestion.sugerencias_de(registros)
        self.de_redfish = {g.web_id: g for g in GestionRedfish.objects.filter(web__in=[r.pk for r in registros])}

    def render_categoria(self, record):
        if not record.categoria:
            return format_html('<span class="text-secondary">{}</span>', 'Por clasificar' if record.esquema else '—')
        return format_html('<span class="badge bg-{}-lt" title="Confianza: {}">{}</span>',
                           COLORES_CATEGORIA.get(record.categoria, 'secondary'),
                           record.get_confianza_display() or '—', record.get_categoria_display())

    def value_categoria(self, record):
        return record.get_categoria_display()

    def render_producto(self, value):
        return texto(value)

    def render_gestiona(self, record):
        if record.maquina_gestionada_id:
            return format_html('<a href="{}">{}</a> <span class="text-secondary small">({})</span>',
                               record.maquina_gestionada.get_absolute_url(), record.maquina_gestionada,
                               record.get_gestion_display() or 'asociada')
        n = len(getattr(self, 'sugeridas', {}).get(record.pk, ()))
        if n:
            return format_html('<a href="{}#gestion-remota" class="text-secondary">{} posible{}</a>',
                               record.get_absolute_url(), n, 's' if n != 1 else '')
        return '—'

    def render_redfish(self, record):
        g = getattr(self, 'de_redfish', {}).get(record.pk)
        if g is None:
            return '—'
        texto, color = estado_redfish(g)
        return format_html('<a href="{}#redfish" class="badge bg-{}-lt">{}</a>', record.get_absolute_url(), color,
                           texto)

    def value_redfish(self, record):
        g = getattr(self, 'de_redfish', {}).get(record.pk)
        return estado_redfish(g)[0] if g is not None else ''

    def value_gestiona(self, record):
        return str(record.maquina_gestionada) if record.maquina_gestionada_id else ''

    def render_cifrado_debil(self, value):
        return format_html('<span class="badge bg-orange-lt" title="{}">Cifrado débil</span>', value) if value else '—'

    def _situacion(self, record):
        """(situación, aplicaciones que se enseñan con ella): la dada de alta, con la suya; la que ya está en el
        inventario, con aquellas con las que casa."""
        suyas = [a for a, _ in getattr(self, 'inventario', {}).get(record.pk, [])]
        situacion = encontradas.situacion(record, bool(suyas))
        if situacion == encontradas.Situacion.DADA_DE_ALTA:
            return situacion, [record.aplicacion] if record.aplicacion_id else []
        return situacion, suyas if situacion == encontradas.Situacion.EN_EL_INVENTARIO else []

    def render_titulo(self, record):
        if not record.titulo:
            return format_html('<span class="text-secondary">{}</span>', 'Sin título')
        return texto(record.titulo)

    def value_titulo(self, record):
        return record.titulo

    def render_url(self, record):
        url = record.html_url() if record.url else '—'
        if not record.redirige_a:
            return url
        # adónde manda, si es otra máquina: como texto (no se enlaza ni se sigue)
        return format_html('{} <span class="text-secondary small" title="Redirige a {}">→ {}</span>', url,
                           record.redirige_a, record.redirige_a)

    def value_url(self, record):
        return f'{record.url} → {record.redirige_a}' if record.redirige_a else record.url

    def render_codigo(self, value):
        return html_codigo(value)

    def render_servidor(self, value):
        return texto(value)

    def render_tipo(self, value):
        return texto(value)

    def render_error(self, value):
        return texto(value)

    def render_certificado(self, value):
        return html_certificado(value)

    def value_certificado(self, value):
        return f'{value} (caduca el {value.caducidad:%d/%m/%Y})' if value else ''

    def render_estado(self, record):
        return html_situacion(*self._situacion(record))

    def value_estado(self, record):
        situacion, aplicaciones = self._situacion(record)
        return ', '.join([situacion.label, *(str(a) for a in aplicaciones)])
