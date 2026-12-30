from urllib.parse import urlencode

from django.contrib.auth.decorators import login_required, permission_required
from django.http import Http404, HttpResponse
from django.shortcuts import get_object_or_404, render
from django.urls import reverse
from django.utils import timezone
from django.utils.html import format_html

from escaner.fichas import avisos_de_maquina
from nucleo.ficha import hace
from nucleo.filtros import un_id
from nucleo.htmx import dato, prefijo_de
from nucleo.templatetags.inventario import campo
from nucleo.vistas import ConAvisos, Editar, Ficha, Lista, Nuevo, PestanaLista

from . import virtualizacion as virt
from . import conectar, filtros, tablas
from .models import MAC, SECCIONES, Acceso, CategoriaMaquina, EstadoMaquina, Maquina

TITULOS = {'fisica': 'Equipos físicos', 'virtual': 'Máquinas virtuales'}
# en la ficha, en GB (el campo dice su unidad en la base, MB)
EN_GB = {'memoria_mb': 'Memoria', 'disco_mb': 'Disco'}
# los programas de su tarjeta «Software» (un servidor tiene cientos: el resto, en la lista de su software instalado)
SOFTWARE_EN_LA_FICHA = 20


def cuando(momento):
    """Una fecha con hora en la ficha, como las demás: «24/11/2026 10:30 · hace 3 min»."""
    return format_html('{} <span class="text-secondary">· {}</span>', f'{timezone.localtime(momento):%d/%m/%Y %H:%M}',
                       hace(momento))


def boton_garantia(url, junto=None):
    """«Comprobar garantía»: la página de la garantía en la web del fabricante, con su nº de serie, en otra pestaña.
    Solo una dirección http o https (Fabricante.url_de_garantia ya lo exige)."""
    if not url.lower().startswith(('http://', 'https://')):
        return ''
    return format_html('<a href="{}" target="_blank" rel="noopener noreferrer" class="btn btn-sm{}">'
                       '<i class="ti ti-external-link" aria-hidden="true"></i> Comprobar garantía</a>',
                       url, ' ms-2' if junto else '')


class MaquinaLista(Lista):
    """Una sola tabla de máquinas, con las columnas que tienen sentido para físicas o virtuales y las que salen por
    defecto en cada opción del menú (tablas.MaquinaTabla). La fecha de baja, solo cuando salen las retiradas (el filtro
    Estado en Retirada o en Todas)."""
    def get_queryset(self):
        return super().get_queryset().con_visto()

    def get_context_data(self, **kwargs):
        ctx = super().get_context_data(**kwargs)
        titulo = TITULOS.get(self.request.GET.get('tipo'), ctx['titulo'])
        nombre = self.request.GET.get('categoria_nombre')
        categoria = CategoriaMaquina.objects.filter(nombre__iexact=nombre).first() if nombre else None
        if categoria is not None:
            titulo = categoria.nombre + (f' ({titulo.lower()})' if self.request.GET.get('tipo') else '')
            # «Añadir» desde la lista de una categoría: la máquina nueva ya lleva su categoría
            if ctx.get('url_nuevo'):
                ctx['url_nuevo'] += ('&' if '?' in ctx['url_nuevo'] else '?') + urlencode({'categoria': categoria.pk})
        ctx['titulo'] = titulo
        return ctx


class ConSeccion(ConAvisos):
    """El alta y la edición de una máquina: el tipo de las categorías que se ofrecen (la sección del menú:
    MaquinaFormulario) sale de ?seccion= o ?tipo_categoria= (usuario, servidor, red o dispositivo) o, en el alta, de la
    categoría con la que se abre (el «Añadir» de la lista de una categoría lleva ?categoria=<id>); ?todas=1, ninguno
    (todas, agrupadas). Sin nada de eso, el formulario lo saca de su categoría. Y al guardar, el aviso si el tipo no
    casa con la categoría."""

    def seccion(self):
        """El tipo, '' para ninguno (?todas=1) o None si la dirección no dice nada."""
        g = self.request.GET
        if g.get('todas'):
            return ''
        for clave in ('seccion', 'tipo_categoria'):
            if g.get(clave) in SECCIONES:
                return g[clave]
        if self.accion == 'add' and un_id(g.get('categoria')) is not None:
            categoria = CategoriaMaquina.objects.filter(pk=g['categoria']).first()
            return categoria.tipo if categoria else None
        return None

    def get_form_kwargs(self):
        kwargs = super().get_form_kwargs()
        kwargs['seccion'] = self.seccion()
        if kwargs['seccion'] != '' and not self.ventana:
            # el enlace «Ver todas las categorías», que sale si hay un tipo elegido; en la ventana de crear al vuelo, no
            # (llevaría a otra página): ahí, el Tipo vacío las enseña todas
            todas = self.request.GET.copy()
            todas.pop('seccion', None)
            todas.pop('tipo_categoria', None)
            todas['todas'] = '1'
            kwargs['url_todas'] = f'{self.request.path}?{todas.urlencode()}'
        return kwargs


class MaquinaNuevo(ConSeccion, Nuevo):
    pass


class MaquinaEditar(ConSeccion, Editar):
    pass


class ClusterFicha(Ficha):
    """La ficha del clúster con su diagrama: sus hosts y las virtuales de cada uno; y, si se lee por la API de su
    hipervisor, cómo fue su última lectura (escaner.LecturaCluster), para quien ve los perfiles de acceso."""
    def get_context_data(self, **kwargs):
        ctx = super().get_context_data(**kwargs)
        if self.request.user.has_perm('descubrimiento.view_perfilacceso'):
            from escaner.models import LecturaCluster
            ctx['lectura_api'] = LecturaCluster.objects.filter(cluster=self.object).select_related('perfil').first()
            ctx['se_lee_por_api'] = bool(self.object.perfil_de_acceso_id and self.object.estado != 'retirado')
        if self.request.user.has_perm('maquinas.view_maquina'):
            dg = virt.de_cluster(self.object)
            ctx.update({'virtualizacion': dg, 'leyenda': virt.leyenda(dg['maquinas']),
                        'hay_avisos': bool(dg['n_avisos'])})
        return ctx


@login_required
@permission_required('maquinas.view_maquina', raise_exception=True)
def virtualizacion(request):
    """Todos los clústeres con sus hosts y virtuales, los hosts sin clúster y las virtuales sin host ni clúster."""
    return render(request, 'maquinas/virtualizacion.html', {
        'titulo': 'Virtualización', 'menu_clave': 'maquinas.virtualizacion', **virt.todo(),
        'url_virtuales': reverse('maquinas:maquina_lista') + '?tipo=virtual',
        'puede_ver_clusteres': request.user.has_perm('maquinas.view_cluster'),
    })


@login_required
@permission_required('maquinas.view_categoriamaquina', raise_exception=True)
def se_presta(request):
    """La casilla «Se presta» del formulario de una categoría, con la de su tipo (?tipo=): la pide htmx al cambiar el
    tipo (formularios.CategoriaMaquinaFormulario). En la ventana de crear al vuelo, los campos llegan con su prefijo
    (?prefijo=ventana, nucleo/htmx.py)."""
    from .formularios import CategoriaMaquinaFormulario
    p = prefijo_de(request)
    formulario = CategoriaMaquinaFormulario(initial={'tipo': dato(request, 'tipo', p), 'se_presta': None}, prefix=p)
    return HttpResponse(campo(formulario['se_presta']))


@login_required
@permission_required('maquinas.view_maquina', raise_exception=True)
def categorias_del_tipo(request):
    """El desplegable Categoría del formulario de una máquina, con las del tipo elegido (?tipo_categoria=; vacío,
    todas) y lo que estaba elegido (?categoria=), si es de ese tipo: lo pide htmx al cambiar el tipo
    (formularios.MaquinaFormulario). En la ventana de crear al vuelo, los campos llegan con su prefijo
    (?prefijo=ventana, nucleo/htmx.py)."""
    from .formularios import MaquinaFormulario
    p = prefijo_de(request)
    categoria = dato(request, 'categoria', p)
    formulario = MaquinaFormulario(initial={'categoria': un_id(categoria)},
                                   seccion=dato(request, 'tipo_categoria', p), prefix=p)
    return HttpResponse(campo(formulario['categoria']))


@login_required
@permission_required('maquinas.view_acceso', raise_exception=True)
def ips_del_acceso(request):
    """El desplegable IP del formulario de un acceso, con las IPs de la máquina elegida (?maquina=) y lo que estaba
    elegido (?ip=): lo pide htmx al cambiar la máquina (formularios.AccesoFormulario). En la ventana de crear al
    vuelo, los campos llegan con su prefijo (?prefijo=ventana, nucleo/htmx.py)."""
    from .formularios import AccesoFormulario
    p = prefijo_de(request)
    formulario = AccesoFormulario(initial={'maquina': dato(request, 'maquina', p) or None,
                                           'ip': dato(request, 'ip', p) or None}, prefix=p)
    return HttpResponse(campo(formulario['ip']))


@login_required
@permission_required('maquinas.view_maquina', raise_exception=True)
def maquina_rdp(request, pk):
    """El fichero .rdp para conectar por escritorio remoto con la IP principal de la máquina (maquinas/conectar.py). De
    una retirada, no (como el botón Conectar): su IP puede ser ya de otro equipo."""
    m = get_object_or_404(Maquina.objects.select_related('ip_principal'), pk=pk)
    if not m.ip_principal_id:
        raise Http404('La máquina no tiene IP principal.')
    if m.estado == EstadoMaquina.RETIRADA:
        raise Http404('La máquina está retirada.')
    return conectar.descarga_rdp(conectar.Destino(str(m.ip_principal.direccion.ip)), m.nombre)


@login_required
@permission_required('maquinas.view_acceso', raise_exception=True)
def acceso_rdp(request, pk):
    """El fichero .rdp de un acceso de escritorio remoto, con su equipo, su puerto y su usuario si los dice. De una
    máquina retirada, no (como el botón Conectar)."""
    a = get_object_or_404(Acceso.objects.select_related('maquina'), pk=pk)
    d = conectar.destino(a.direccion, 'rdp') if a.tipo == 'rdp' else None
    if d is None:
        raise Http404('Ese acceso no es un escritorio remoto que se pueda abrir.')
    if a.maquina.estado == EstadoMaquina.RETIRADA:
        raise Http404('La máquina está retirada.')
    return conectar.descarga_rdp(d, a.maquina.nombre)


def software_de(maquina):
    """El software instalado en la máquina para su tarjeta «Software», (filas, cuántos tiene, el pie): primero el que ya
    no tiene soporte (el que lleva más tiempo sin él), después el resto por su nombre y versión, como mucho
    SOFTWARE_EN_LA_FICHA. Si tiene más, solo los del catálogo escritos a mano (lo que dio de alta la lectura SNMP o una
    auditoría, en la lista de su software instalado), y el pie dice cuáles salen (pie_del_software); si no, el pie va
    vacío."""
    from django.db.models import Case, Count, F, Q, When
    from django.db.models.functions import Lower
    cuantos = maquina.software_instalado.aggregate(n=Count('pk'),
                                                   automaticos=Count('pk', filter=Q(software__automatico=True)))
    n = cuantos['n']
    filas = maquina.software_instalado.select_related('software')
    if n > SOFTWARE_EN_LA_FICHA:
        filas = filas.filter(software__automatico=False)
    sin_soporte = Q(software__fin_soporte__lt=timezone.localdate())
    filas = list(filas.order_by(Case(When(sin_soporte, then=0), default=1),
                                Case(When(sin_soporte, then=F('software__fin_soporte'))),
                                Lower('software__nombre'), Lower('software__version'))[:SOFTWARE_EN_LA_FICHA])
    pie = pie_del_software(len(filas), n, cuantos['automaticos']) if n > SOFTWARE_EN_LA_FICHA else ''
    return filas, n, pie


def pie_del_software(salen, n, automaticos):
    """El pie de la tarjeta «Software» cuando no salen todos: cuántos tiene y cuáles salen (salen, de n). Lo que no sale
    lo achaca a las altas automáticas (de la lectura SNMP o de una auditoría) solo si es lo que son (automaticos)."""
    texto = f'{n} programas en total.'
    if not salen:
        return (f'{texto} Todos son altas automáticas del catálogo (de la lectura SNMP o de una auditoría): están en '
                'la lista.')
    if not automaticos:
        return f'{texto} Aquí salen los {salen} primeros.'
    if salen == n - automaticos:
        return (f'{texto} Aquí solo salen los del catálogo escritos a mano: las altas automáticas (de la lectura SNMP '
                'o de una auditoría) están en la lista.')
    return f'{texto} Aquí salen los {salen} primeros del catálogo escrito a mano.'


def sede_html(maquina):
    """La sede de la ficha: la suya o, si está vacía, la calculada con de dónde sale («Sede central (la de su
    anfitrión)»); None si no hay ninguna."""
    sede, origen = maquina.sede_y_origen()
    if sede is None:
        return None
    enlace = format_html('<a href="{}">{}</a>', sede.get_absolute_url(), sede)
    return format_html('{} <span class="text-secondary">({})</span>', enlace, origen) if origen else enlace


class MaquinaFicha(Ficha):
    def get_queryset(self):
        return super().get_queryset().con_visto()

    @staticmethod
    def _sede_y_tipo(m, ctx):
        """En «Datos»: la sede calculada, si no tiene una propia, y el tipo de su categoría (se calcula) detrás de la
        categoría."""
        campos = ctx.get('campos')
        if not campos:
            return
        for fila in campos:
            if fila.get('campo') == 'sede':
                fila['valor'] = sede_html(m)
                fila['vacio'] = fila['valor'] is None
        donde = next((i for i, fila in enumerate(campos) if fila.get('campo') == 'categoria'), None)
        if donde is not None:
            tipo = m.texto_tipo_categoria()
            campos.insert(donde + 1, {'campo': 'tipo_categoria', 'etiqueta': 'Tipo', 'valor': tipo or None,
                                      'vacio': not tipo})

    def get_context_data(self, **kwargs):
        from urllib.parse import quote

        from aplicaciones.models import sin_soporte_en
        ctx = super().get_context_data(**kwargs)
        m = self.object
        volver = quote(m.get_absolute_url())
        tipo = m.tipo_categoria
        despliegues = list(m.despliegues.con_responde().select_related('aplicacion'))     # ¿Responde?
        software, n_software, pie_software = software_de(m)
        accesos = list(m.accesos.select_related('ip'))
        ctx.update({
            # tarjetas "IPs" y "MACs"
            'ips': list(m.ips.select_related('vrf')),
            'macs': list(m.macs.all()),
            'url_nueva_ip': reverse('red:direccionip_nuevo') + f'?maquina={m.pk}&volver={volver}',
            'url_nueva_mac': reverse('maquinas:mac_nuevo') + f'?maquina={m.pk}&volver={volver}',
            'alojadas': list(m.alojadas.select_related('ip_principal', 'categoria')[:200]),
            'n_alojadas': m.alojadas.count(),
            # tarjeta "Responsable": la persona (con su departamento y su sede), el departamento de la máquina y su
            # usuario admin
            'grupos_del_responsable': list(m.responsable.grupos.all()) if m.responsable_id else [],
            'volver': volver,
            # tarjeta "Aplicaciones desplegadas aquí"
            'tarjeta_aplicaciones': bool(despliegues or tipo == 'servidor'),
            'despliegues': despliegues,
            'url_desplegar': reverse('aplicaciones:despliegue_nuevo') + f'?maquina={m.pk}&volver={volver}',
            # tarjeta «Software»: su software instalado, con su origen y desde cuándo, primero el que ya no tiene
            # soporte (el que lleva más tiempo sin él), cuántos tiene y, si no salen todos, cuáles salen y el enlace a
            # la lista; dentro, el aviso de lo que está sin soporte, solo para quien ve el catálogo de software
            'software_instalado': software,
            'n_software': n_software,
            'software_pie': pie_software,
            'url_software_de_la_maquina': reverse('aplicaciones:softwareinstalado_lista') + f'?maquina={m.pk}',
            'sin_soporte': sin_soporte_en(m) if self.request.user.has_perm('aplicaciones.view_software') else [],
            'url_nuevo_software': reverse('aplicaciones:softwareinstalado_nuevo') + f'?maquina={m.pk}&volver={volver}',
            # tarjeta "Accesos": cómo se entra a gestionarla (web, SSH, iDRAC...)
            'accesos': accesos,
            'url_nuevo_acceso': reverse('maquinas:acceso_nuevo') + f'?maquina={m.pk}&volver={volver}',
            # el botón «Conectar»: escritorio remoto, SSH o su web (maquinas/conectar.py)
            'conectar': conectar.opciones(m, accesos, self.request.user.has_perm('maquinas.view_acceso')),
        })
        ctx.update(avisos_de_maquina(m, self.request.user))     # tarjeta "Avisos del escáner"
        # en «Accesos», su gestión remota encontrada (la web de su iDRAC, su iLO: descubrimiento/gestion.py), asociada o
        # sugerida, para quien ve las apps encontradas; con cómo va su lectura por Redfish y lo que propone para la
        # máquina lo que dijo (su nº de serie, su modelo, si los tiene vacíos: «Poner» o «No», quien cambia máquinas)
        if self.request.user.has_perm('descubrimiento.view_webencontrada'):
            from descubrimiento import gestion
            from descubrimiento.models import estado_redfish
            ctx['gestion_remota'] = list(m.gestion_remota.select_related('puerto__ip', 'redfish').order_by('pk')[:20])
            for w in ctx['gestion_remota']:
                g = getattr(w, 'redfish', None)
                w.estado_redfish = estado_redfish(g) if g is not None else None
            ctx['gestion_sugerida'] = gestion.sugeridas_para(m, tope=5)
            ctx['gestion_propuestas'] = gestion.propuestas_para(m)
        # tarjeta «Lectura periódica»: cuándo se leyó por última vez (por SNMP o por la API de un cortafuegos), la última
        # buena y su error, para quien ve los perfiles de acceso (como la página «Lecturas SNMP»)
        if self.request.user.has_perm('descubrimiento.view_perfilacceso'):
            from escaner.models import LecturaSNMP
            ctx['lectura_periodica'] = LecturaSNMP.objects.select_related('perfil').filter(maquina=m).first()
            if ctx['lectura_periodica']:
                # sus direcciones, cada una con su segmento, y lo que no ha cambiado por ella (una consulta)
                LecturaSNMP.pon_segmentos([ctx['lectura_periodica']])
        # «Visto por última vez», el de la lista: el campo o la última respuesta de sus IPs (models.visto); el fin de
        # garantía, con su aviso (Maquina.html_fin_garantia) y el botón «Comprobar garantía»
        garantia = m.url_de_garantia()
        self._sede_y_tipo(m, ctx)
        for fila in ctx.get('campos', ()):
            if fila.get('campo') == 'fin_garantia' and garantia:
                fila['valor'] = format_html('{}{}', fila['valor'] or '', boton_garantia(garantia, fila['valor']))
                fila['vacio'] = False
                ctx['vacios'] = sum(1 for c in ctx['campos'] if c['vacio'])
            if fila.get('campo') in EN_GB:          # se guardan en MB y se enseñan en GB (Maquina.html_memoria_mb)
                fila['etiqueta'] = EN_GB[fila['campo']]
            if fila.get('campo') == 'visto_por_ultima_vez':
                fila['valor'] = cuando(m.visto) if m.visto else None
                fila['vacio'] = fila['valor'] is None
                ctx['vacios'] = sum(1 for c in ctx['campos'] if c['vacio'])
        ctx['vacios'] = sum(1 for c in ctx.get('campos', ()) if c['vacio'])
        # «Conectada a: switch, puerto», por dónde se ven sus MACs (conexiones/conectada.py)
        if self.request.user.has_perm('conexiones.view_macvista'):
            from conexiones.conectada import conectada_a
            ctx['conectada'] = conectada_a(m)
        return ctx


# las pestañas «IPs», «MACs» y «Puertos abiertos» de la máquina: su lista dentro de la ficha (nucleo.vistas.PestanaLista);
# /red/ips/?maquina=<id> y las demás siguen valiendo
class MaquinaIPs(PestanaLista):
    pestana = 'ips'
    filtro = 'maquina'

    @property
    def lista(self):
        from red.filtros import DireccionIPFiltro
        from red.models import DireccionIP
        from red.tablas import DireccionIPTabla
        return DireccionIP, DireccionIPTabla, DireccionIPFiltro


class MaquinaMACs(PestanaLista):
    pestana = 'macs'
    filtro = 'maquina'
    lista = (MAC, tablas.MACTabla, filtros.MACFiltro)


class MaquinaPuertos(PestanaLista):
    pestana = 'puertos'
    filtro = 'maquina'

    @property
    def lista(self):
        from red.filtros import PuertoAbiertoFiltro
        from red.models import PuertoAbierto
        from red.tablas import PuertoAbiertoTabla
        return PuertoAbierto, PuertoAbiertoTabla, PuertoAbiertoFiltro
