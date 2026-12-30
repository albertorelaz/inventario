"""
Las páginas del descubrimiento que cambian algo de las genéricas (nucleo/vistas.py): sin la clave de cifrado del
servidor, la lista y el formulario de los perfiles de acceso lo dicen, y la ficha, también si sus claves ya no se
pueden leer; la ficha enseña también los equipos que se leen con el perfil, con su lectura SNMP (o por la API); la
administración prueba un perfil leyendo un equipo con él (uno de la API de un hipervisor, leyendo su servidor) y, en
uno de la API de un cortafuegos, obtiene su clave de API con el usuario y la contraseña de su cuenta (que no se
guardan). La lista de equipos descubiertos abre los pendientes y su ficha enseña lo que se calcula, sus avisos del
escáner y, si volvió a pendiente, con qué máquina se revisó. La de las apps encontradas abre las que hay que revisar,
y su ficha dice si ya están en el inventario y lleva los botones para darlas de alta como aplicación, descartarlas o
volver a mostrarlas.
"""
import logging
from functools import cached_property

from django import forms
from django.contrib import messages
from django.shortcuts import get_object_or_404, redirect
from django.utils.decorators import method_decorator
from django.views import generic
from django.views.decorators.cache import never_cache
from django.views.decorators.debug import sensitive_post_parameters

from nucleo import vistas
from nucleo.ficha import url_de
from nucleo.htmx import PREFIJO_VENTANA

from . import cifrado, encontradas, probar, revision
from .formularios import (CAMPOS_SECRETOS, AltaWebFormulario, AsociarFormulario, ClaveAPIFormulario,
                          DarDeAltaFormulario, IgnorarFormulario, ProbarFormulario)
from .models import SE_LEEN, EquipoDescubierto, EstadoDescubierto, PerfilAcceso, WebEncontrada

# si algo fallara al guardar, el informe del error no lleva lo escrito en la comunidad ni en las claves (tampoco en la
# ventana de crear al vuelo, con los campos con el prefijo «ventana-»)
SIN_SECRETOS = method_decorator(sensitive_post_parameters(
    *CAMPOS_SECRETOS, *(f'{PREFIJO_VENTANA}-{c}' for c in CAMPOS_SECRETOS)), name='dispatch')
# la contraseña de la cuenta del cortafuegos, al obtener la clave de API: tampoco en el informe de un error
SIN_CONTRASENA = method_decorator(sensitive_post_parameters('contrasena'), name='dispatch')
registro = logging.getLogger('nucleo.auditoria')
EQUIPOS_EN_LA_FICHA = 50     # los equipos de un perfil que enseña su ficha (el resto, en «Lecturas SNMP»)
AVISOS_EN_LA_FICHA = 50     # los avisos del escáner de un equipo descubierto que enseña su ficha (como la de la máquina)


class ConAvisoDeClave:
    """Pone en la página por qué no se pueden guardar perfiles ahora (sin_clave; vacío si se puede)."""

    def get_context_data(self, **kwargs):
        ctx = super().get_context_data(**kwargs)
        ctx['sin_clave'] = cifrado.problema()
        return ctx


class PerfilAccesoLista(ConAvisoDeClave, vistas.Lista):
    template_name = 'descubrimiento/perfilacceso_lista.html'


@SIN_SECRETOS
class PerfilAccesoNuevo(ConAvisoDeClave, vistas.Nuevo):
    template_name = 'descubrimiento/perfilacceso_formulario.html'


@SIN_SECRETOS
class PerfilAccesoEditar(ConAvisoDeClave, vistas.ConAvisos, vistas.Editar):
    # el aviso de la clave de API del cortafuegos que se borra al cambiar sus huellas (PerfilAccesoFormulario.avisos)
    template_name = 'descubrimiento/perfilacceso_formulario.html'


class PerfilAccesoFicha(ConAvisoDeClave, vistas.Ficha):
    def get_context_data(self, **kwargs):
        ctx = super().get_context_data(**kwargs)
        ctx['aviso_claves'] = '' if ctx['sin_clave'] else self.object.aviso_claves()
        # «Probar»: solo la administración, y solo los que se leen (SNMP y la API de un cortafuegos); «Obtener la clave
        # de API», los de la API
        administra = self.request.user.has_perm(probar.PERMISO)
        ctx['url_probar'] = (url_de(PerfilAcceso, 'probar', self.object.pk)
                             if administra and (self.object.tipo in SE_LEEN or self.object.es_hipervisor) else '')
        ctx['url_clave_api'] = (url_de(PerfilAcceso, 'clave_api', self.object.pk)
                                if administra and self.object.es_api else '')
        # los equipos que se leen con él (None mientras las máquinas no tengan su perfil de acceso) y su lectura SNMP
        maquinas = probar.maquinas_del_perfil(self.object)
        ctx['se_lee'] = self.object.tipo in SE_LEEN
        if self.object.es_hipervisor:
            # los clústeres que se leen con él, con su última lectura (escaner.LecturaCluster)
            from maquinas.models import Cluster
            ctx['clusteres_del_perfil'] = list(Cluster.objects.filter(perfil_de_acceso=self.object)
                                               .select_related('lectura_api').order_by('nombre'))
        if self.object.es_redfish:
            # las gestiones remotas que se leen con él, con cómo va su lectura (no se prueba desde aquí: la web no lee
            # su contraseña, solo el contenedor lecturas)
            from .models import estado_redfish
            ctx['redfish_del_perfil'] = list(self.object.gestiones_redfish.select_related('web__puerto__ip')
                                             .order_by('web__puerto__ip__direccion', 'pk')[:EQUIPOS_EN_LA_FICHA])
            for g in ctx['redfish_del_perfil']:
                g.insignia = estado_redfish(g)
            ctx['n_redfish_del_perfil'] = self.object.gestiones_redfish.count()
        ctx['equipos_del_perfil'] = (None if maquinas is None else
                                     list(maquinas.select_related('lectura_snmp')[:EQUIPOS_EN_LA_FICHA]))
        ctx['n_equipos_del_perfil'] = None if maquinas is None else maquinas.count()
        # con huella, cada cortafuegos necesita la suya: si hay más cortafuegos que huellas, alguno no se va a leer
        n_huellas = len(self.object.huellas) if self.object.es_api else 0
        ctx['faltan_huellas'] = (n_huellas and ctx['n_equipos_del_perfil'] is not None
                                 and ctx['n_equipos_del_perfil'] > n_huellas)
        ctx['equipos_en_la_ficha'] = EQUIPOS_EN_LA_FICHA
        # «Falta la clave de cifrado del servidor» de una lectura hecha sin ella (hasta que la lectura periódica pasó
        # del descubrimiento, que no la lleva, al contenedor lecturas), con el servidor ya con la clave
        # (LecturaSNMP.sin_clave_de_antes): se dice que es de antes y cuándo llega la siguiente, que pone lo que haya
        # de verdad (y, en qué corregir, que se espere a ella: no que se ponga la clave)
        if any(getattr(m, 'lectura_snmp', None) and m.lectura_snmp.sin_clave_de_antes
               for m in ctx['equipos_del_perfil'] or []):
            from escaner import parametros
            ctx['minutos_snmp'] = parametros.minutos_snmp()
        return ctx


class PerfilAccesoProbar(ConAvisoDeClave, vistas.Comun, generic.FormView):
    """
    Lee un equipo con el perfil y enseña lo que lee, sin guardar nada (probar.py). Solo la administración (la que
    cambia los perfiles): manda sus credenciales al equipo. Se lee al enviar el formulario (POST), nunca al abrir la
    página.
    """
    model = PerfilAcceso
    accion = 'change'
    template_name = 'descubrimiento/perfilacceso_probar.html'
    form_class = ProbarFormulario

    @cached_property
    def perfil(self):
        return get_object_or_404(PerfilAcceso, pk=self.kwargs['pk'])

    @cached_property
    def maquinas(self):
        return probar.maquinas_del_perfil(self.perfil)

    def get_form_class(self):
        # el de un hipervisor no tiene nada que elegir: se lee el servidor del perfil
        return forms.Form if self.perfil.es_hipervisor else ProbarFormulario

    def get_form_kwargs(self):
        kwargs = super().get_form_kwargs()
        return kwargs if self.perfil.es_hipervisor else {**kwargs, 'maquinas': self.maquinas}

    def get_context_data(self, **kwargs):
        ctx = super().get_context_data(**kwargs)
        p = self.perfil
        if p.es_hipervisor:
            ctx.update({'object': p, 'titulo': f'Probar «{p}»', 'volver': p.get_absolute_url(),
                        'aviso_claves': '' if ctx['sin_clave'] else p.aviso_claves(),
                        'espera_corta': probar.ESPERA_API, 'reintentos_cortos': probar.REINTENTOS_API,
                        'plazo': probar.PLAZO_API})
            return ctx
        ctx.update({'object': p, 'titulo': f'Probar «{p}»', 'volver': p.get_absolute_url(),
                    'aviso_claves': '' if ctx['sin_clave'] else p.aviso_claves(),
                    'espera_corta': probar.ESPERA_API if p.es_api else probar.ESPERA,
                    'reintentos_cortos': probar.REINTENTOS_API if p.es_api else probar.REINTENTOS,
                    'con_maquinas': self.maquinas is not None,
                    # con las máquinas del perfil, la espera corta propia: nunca se corta
                    'aviso_espera': probar.aviso_de_espera(p) if self.maquinas is None else ''})
        return ctx

    def get_template_names(self):
        if self.perfil.es_hipervisor:
            return ['descubrimiento/perfilacceso_probar_hipervisor.html']
        return super().get_template_names()

    def form_valid(self, form):
        if self.perfil.es_hipervisor:
            resultado = probar.prueba_hipervisor(self.perfil)
            probar.apunta(self.request.user.get_username(), self.perfil, resultado.equipo, resultado.equipo,
                          resultado)
            return self.render_to_response(self.get_context_data(form=form, resultado=resultado))
        equipo, corta, ip = form.donde()
        if form.con_maquinas:
            try:            # en el destino que dejó quien puede cambiar los perfiles (como la lectura periódica)
                probar.comprueba_destino(form.cleaned_data['maquina'])
            except probar.DestinoNoValido as e:
                form.add_error('maquina', probar.frase(f'{form.cleaned_data["maquina"]}: {e}'))
                return self.form_invalid(form)
        if form.con_maquinas and self.perfil.es_api:
            try:            # sin la huella de su certificado, solo en su IP principal de la red de dentro
                probar.donde_api(form.cleaned_data['maquina'], self.perfil)
            except probar.DestinoNoValido as e:
                form.add_error('maquina', probar.frase(f'{equipo}: {e}'))
                return self.form_invalid(form)
        resultado = probar.prueba(self.perfil, equipo, corta=corta, ip=ip)
        probar.apunta(self.request.user.get_username(), self.perfil, equipo, ip or equipo, resultado)
        return self.render_to_response(self.get_context_data(form=form, resultado=resultado))


@SIN_CONTRASENA
@method_decorator(never_cache, name='dispatch')
class PerfilAccesoClaveAPI(ConAvisoDeClave, vistas.Comun, generic.FormView):
    """
    «Obtener la clave de API» de un perfil de la API de un cortafuegos: la administración escribe una vez el usuario y
    la contraseña de la cuenta de solo lectura, la aplicación se los manda a uno de los cortafuegos del perfil (por
    POST y HTTPS, con su certificado comprobado como en la lectura: escaner/api_https.py) y guarda solo la clave que
    devuelve, cifrada. La contraseña no se guarda, no sale en la página ni en el registro (que apunta quién, qué perfil,
    contra qué equipo, con qué cuenta y cómo fue) ni en el informe de un error (sensitive_post_parameters). Solo por
    POST con su token CSRF (el de todos los formularios).
    """
    model = PerfilAcceso
    accion = 'change'
    template_name = 'descubrimiento/perfilacceso_clave_api.html'
    form_class = ClaveAPIFormulario

    @cached_property
    def perfil(self):
        return get_object_or_404(PerfilAcceso, pk=self.kwargs['pk'])

    def dispatch(self, request, *args, **kwargs):
        if request.user.is_authenticated and self.has_permission() and not self.perfil.es_api:
            messages.error(request, f'«{self.perfil}» no es un perfil de la API de un cortafuegos: no lleva clave de '
                                    'API.')
            return redirect(self.perfil.get_absolute_url())
        return super().dispatch(request, *args, **kwargs)

    def get_form_kwargs(self):
        return {**super().get_form_kwargs(), 'maquinas': probar.maquinas_del_perfil(self.perfil)}

    def get_context_data(self, **kwargs):
        ctx = super().get_context_data(**kwargs)
        p = self.perfil
        maquinas = probar.maquinas_del_perfil(p)
        ctx.update({'object': p, 'titulo': f'Obtener la clave de API de «{p}»', 'volver': p.get_absolute_url(),
                    'aviso_claves': '' if ctx['sin_clave'] else p.aviso_claves(),
                    'n_cortafuegos': 0 if maquinas is None else maquinas.count()})
        return ctx

    def form_valid(self, form):
        from escaner.api_https import Destino
        from escaner.api_panos import ErrorAPI, pide_clave
        p, maquina, usuario = self.perfil, form.cleaned_data['maquina'], form.cleaned_data['usuario']
        motivo = cifrado.problema()
        if motivo:              # sin la clave del servidor no se podría guardar: no se le pide nada al cortafuegos
            form.add_error(None, motivo)
            return self.form_invalid(form)
        # en su IP principal (o, con huella, por su nombre), con el puerto y la huella del perfil y la espera corta de
        # «Probar»
        try:
            probar.comprueba_destino(maquina)
            equipo = probar.donde_api(maquina, p)
        except probar.DestinoNoValido as e:
            form.add_error('maquina', probar.frase(f'{maquina}: {e}'))
            return self.form_invalid(form)
        destino = Destino(host=equipo, puerto=p.puerto, huella=p.huella_tls, espera=float(probar.ESPERA_API),
                          reintentos=probar.REINTENTOS_API).con_plazo(probar.PLAZO_API)
        try:
            clave = pide_clave(destino, usuario, form.cleaned_data['contrasena'])
        except ErrorAPI as e:
            registro.info('Obtener la clave de API: usuario=%r perfil=%r (%s) equipo=%r cuenta=%r error: %s',
                          self.request.user.get_username(), str(p), p.pk, equipo, usuario, e)
            form.add_error(None, f'{equipo}: {probar.frase(e)}')
            return self.render_to_response(self.get_context_data(form=form, huella=e.huella))
        p.pon('clave_api', clave)
        p.save()
        registro.info('Obtener la clave de API: usuario=%r perfil=%r (%s) equipo=%r cuenta=%r guardada',
                      self.request.user.get_username(), str(p), p.pk, equipo, usuario)
        messages.success(self.request, f'Clave de API de «{usuario}» guardada en «{p}», cifrada (la contraseña no se '
                                       'ha guardado). Pruébala con «Probar».')
        return redirect(p.get_absolute_url())


# ---------------------------------------------------------------------------------------------- equipos descubiertos
NO_FILTRAN = ('page', 'sort', 'per_page')


class Cola(vistas.Lista):
    """Una cola que alguien revisa: sin ningún filtro, abre la de su Estado `por_defecto`. Sin ningún estado marcado (el
    formulario manda los demás filtros, aunque vayan vacíos), o con cualquier otro filtro (los de la tarjeta
    «Relacionado» de otra ficha), las filas de todos los estados. `vacia`: lo que dice sin ninguna por revisar."""
    por_defecto = None
    vacia = ''

    def sin_filtros(self):
        return not any(k not in NO_FILTRAN for k in self.request.GET)

    def get_filterset_kwargs(self, filterset_class):
        kwargs = super().get_filterset_kwargs(filterset_class)
        if self.sin_filtros():
            datos = self.request.GET.copy()
            datos['estado'] = self.por_defecto
            kwargs['data'] = datos
        return kwargs

    def get_context_data(self, **kwargs):
        ctx = super().get_context_data(**kwargs)
        if self.sin_filtros():
            ctx['url_exportar'] = f'{url_de(self.model, "exportar")}?estado={self.por_defecto}&'
            ctx['table'].empty_text = self.vacia
        return ctx


class EquipoDescubiertoLista(Cola):
    """La cola de los equipos descubiertos: sin filtros, los pendientes."""
    por_defecto = EstadoDescubierto.PENDIENTE
    vacia = 'No hay ningún equipo pendiente de revisar.'


class EquipoDescubiertoFicha(vistas.Ficha):
    def get_queryset(self):
        return super().get_queryset().select_related('ip__vrf')

    def get_context_data(self, **kwargs):
        from .catalogo import calcula
        from .tablas import html_fabricante
        ctx = super().get_context_data(**kwargs)
        o, u = self.object, self.request.user
        c = calcula([o])[o.pk]
        ctx.update({'calculado': c, 'fabricante_calculado': html_fabricante(c),
                    'revisado_con': o.revisado_con() if o.revisado or o.maquina_id else None})
        # sus avisos del escáner (los más recientes), con el permiso de las páginas del escáner
        ctx['avisos'] = list(o.avisos.all()[:AVISOS_EN_LA_FICHA]) if u.has_perm('red.view_direccionip') else []
        # los botones de la revisión: cambiar equipos descubiertos y, para dar de alta o asociar, crear o cambiar
        # máquinas (lo que pide la MAC y la IP se comprueba al hacerlo)
        revisa = u.has_perm(revision.PERMISO_REVISAR)
        ctx.update({
            'se_revisa': revision.se_revisa(o), 'puede_revisar': revisa,
            'puede_dar_de_alta': revisa and u.has_perm(revision.PERMISO_DAR_DE_ALTA),
            'puede_asociar': revisa and u.has_perm(revision.PERMISO_ASOCIAR),
            **{f'url_{accion}': url_de(EquipoDescubierto, accion, o.pk)
               for accion in ('alta', 'asociar', 'ignorar', 'pendiente')},
        })
        return ctx


class Revision(vistas.Comun, generic.FormView):
    """
    Una página de la revisión de un equipo descubierto: pide cambiar equipos descubiertos y, según el botón,
    crear o cambiar máquinas. Solo se revisan los pendientes y los ignorados (`estados`); de los demás se vuelve a
    su ficha diciendo por qué.
    """
    accion = 'change'
    model = EquipoDescubierto
    template_name = 'descubrimiento/equipodescubierto_revision.html'
    permisos = ()                   # además del de cambiar equipos descubiertos
    estados = revision.SE_REVISAN
    titulo = ''
    boton = ''
    explica = ''                    # lo que se dice antes del formulario

    def get_permission_required(self):
        return [*super().get_permission_required(), *self.permisos]

    @cached_property
    def equipo(self):
        return get_object_or_404(self.get_queryset().select_related('ip__vrf', 'visto_por__categoria'),
                                 pk=self.kwargs['pk'])

    def dispatch(self, request, *args, **kwargs):
        # primero, que haya entrado y pueda (LoginRequiredMixin y PermissionRequiredMixin, en vistas.Comun)
        if not request.user.is_authenticated or not self.has_permission():
            return super().dispatch(request, *args, **kwargs)
        if self.equipo.estado not in self.estados:
            messages.error(request, self.no_se_puede())
            return redirect(self.equipo.get_absolute_url())
        return super().dispatch(request, *args, **kwargs)

    def no_se_puede(self):
        return revision.ya_revisado(self.equipo)

    def get_context_data(self, **kwargs):
        ctx = super().get_context_data(**kwargs)
        ctx.update({'object': self.equipo, 'titulo': f'{self.titulo} «{self.equipo}»', 'boton': self.boton,
                    'explica': self.explica, 'volver': self.equipo.get_absolute_url()})
        return ctx

    def vuelve(self, texto, avisos=()):
        messages.success(self.request, texto)
        for aviso in avisos:
            messages.info(self.request, aviso)
        return redirect(self.equipo.get_absolute_url())


class EquipoDescubiertoAlta(Revision):
    """La máquina nueva, con el formulario de máquina relleno con lo detectado. Si su MAC o su IP ya son de otra
    máquina, no se puede (y se dice por qué)."""
    template_name = 'descubrimiento/equipodescubierto_alta.html'
    form_class = DarDeAltaFormulario
    permisos = (revision.PERMISO_DAR_DE_ALTA,)
    titulo = 'Dar de alta'

    def get(self, request, *args, **kwargs):
        # antes de rellenar el formulario: si su MAC o su IP son de otra máquina, o falta un permiso para lo que se hace
        # con ellas, se dice ya (y se vuelve a comprobar al guardar)
        try:
            revision.que_pide(self.equipo, None, request.user)
        except revision.NoSePuede as e:
            messages.error(request, str(e))
            return redirect(self.equipo.get_absolute_url())
        return super().get(request, *args, **kwargs)

    def get_initial(self):
        return revision.iniciales_del_alta(self.equipo)

    def get_form_kwargs(self):
        return {**super().get_form_kwargs(), 'usuario': self.request.user}

    def get_context_data(self, **kwargs):
        ctx = super().get_context_data(**kwargs)
        ctx['lo_que_pasa'] = revision.lo_que_pasa(self.equipo, alta=True)
        ctx['titulo'] = f'Dar de alta «{self.equipo}» como máquina'
        return ctx

    def form_valid(self, form):
        try:
            maquina, avisos = revision.da_de_alta(self.equipo, form, self.request.user)
        except revision.NoSePuede as e:
            form.add_error(None, str(e))
            return self.form_invalid(form)
        messages.success(self.request, f'Se ha dado de alta «{maquina}» desde el descubrimiento.')
        for aviso in avisos:
            messages.info(self.request, aviso)
        return redirect(maquina.get_absolute_url())


class EquipoDescubiertoAsociar(Revision):
    """Lo asocia a una máquina que ya existe (se propone la de su MAC, la de su nº de serie o la que se llama como
    él: catalogo.calcula)."""
    form_class = AsociarFormulario
    permisos = (revision.PERMISO_ASOCIAR,)
    titulo = 'Asociar'
    boton = 'Asociar'
    explica = 'A una máquina que ya está en el inventario: su MAC y su IP pasan a ella.'

    def get_initial(self):
        from .catalogo import calcula
        c = calcula([self.equipo])[self.equipo.pk]
        self.propuesta = c.propuesta, c.propuesta_por
        return {'maquina': c.propuesta.pk} if c.propuesta is not None else {}

    def get_context_data(self, **kwargs):
        ctx = super().get_context_data(**kwargs)
        form = ctx['form']
        elegida = getattr(form, 'cleaned_data', {}).get('maquina')
        ctx['lo_que_pasa'] = revision.lo_que_pasa(self.equipo, elegida)
        ctx['propuesta'] = getattr(self, 'propuesta', (None, ''))
        return ctx

    def form_valid(self, form):
        maquina = form.cleaned_data['maquina']
        try:
            avisos = revision.asocia(self.equipo, maquina, self.request.user)
        except revision.NoSePuede as e:
            form.add_error(None, str(e))
            return self.form_invalid(form)
        return self.vuelve(f'«{self.equipo}» asociado a «{maquina}».', avisos)


class EquipoDescubiertoIgnorar(Revision):
    """Lo ignora: pide el motivo."""
    form_class = IgnorarFormulario
    estados = (EstadoDescubierto.PENDIENTE,)
    titulo = 'Ignorar'
    boton = 'Ignorar'
    explica = ('No cambia nada del inventario. Sigue en la lista con «Estado: Ignorado» (la limpieza lo borra si no se '
               've en 180 días) y se puede volver a pendientes, dar de alta o asociar.')

    def no_se_puede(self):
        return f'«{self.equipo}» ya está {self.equipo.get_estado_display().lower()}: solo se ignora uno pendiente.'

    def form_valid(self, form):
        try:
            revision.ignora(self.equipo, form.cleaned_data['motivo'], self.request.user)
        except revision.NoSePuede as e:
            form.add_error(None, str(e))
            return self.form_invalid(form)
        return self.vuelve(f'«{self.equipo}» ignorado. Sigue en la lista (Estado: Ignorado) por si hay que deshacerlo.')


class EquipoDescubiertoPendiente(Revision):
    """Un ignorado vuelve a pendientes (solo por POST, desde el botón de su ficha)."""
    http_method_names = ['post']
    estados = (EstadoDescubierto.IGNORADO,)

    def no_se_puede(self):
        return f'«{self.equipo}» no está ignorado: no hay nada que deshacer.'

    def post(self, request, *args, **kwargs):
        try:
            revision.vuelve_a_pendientes(self.equipo, request.user)
        except revision.NoSePuede as e:
            messages.error(request, str(e))
            return redirect(self.equipo.get_absolute_url())
        return self.vuelve(f'«{self.equipo}» vuelve a pendientes.')


# ---------------------------------------------------------------------------------------------- apps encontradas
class WebEncontradaLista(Cola):
    """«Apps encontradas»: sin filtros, las que hay que revisar (nuevas, que responden como web y no están en el
    inventario: encontradas.py). Encima de la tabla, cuántas hay de cada categoría con los demás filtros (al filtrar,
    htmx las cambia con la tabla), y el botón «Descartar las de este filtro» (descartar_varias)."""
    template_name = 'descubrimiento/webencontrada_lista.html'
    por_defecto = encontradas.Situacion.POR_REVISAR
    vacia = 'No hay ninguna app encontrada por revisar.'

    def get_template_names(self):
        from nucleo.htmx import solo_la_tabla
        if solo_la_tabla(self.request):
            return ['descubrimiento/inc/webencontrada_tabla.html']
        return super().get_template_names()

    def get_context_data(self, **kwargs):
        from perifericos.vistas import sin_paginar
        ctx = super().get_context_data(**kwargs)
        filtros = sin_paginar(self.request.GET)
        if self.sin_filtros():
            filtros['estado'] = self.por_defecto
        ctx['categorias'] = por_categoria(self.request, filtros)
        ctx['redfish_cuentas'] = por_redfish(self.request, filtros)
        ctx['puede_revisar'] = self.request.user.has_perm(encontradas.PERMISO_REVISAR)
        ctx['puede_redfish'] = self.request.user.has_perm(probar.PERMISO)
        ctx['filtros_actuales'] = filtros.urlencode()
        return ctx


def por_categoria(request, filtros):
    """[(categoría, texto, cuántas, URL de la lista con ella, si es la marcada)] de las webs con los demás filtros (sin
    los de la categoría ni el producto), solo las que tienen alguna."""
    from django.db.models import Count

    from escaner.huellas_web import CATEGORIAS, SIN_CLASIFICAR

    from .filtros import WebEncontradaFiltro
    otros = filtros.copy()
    marcadas = set(otros.getlist('categoria'))
    for quitar in ('categoria', 'producto'):
        otros.pop(quitar, None)
    filtro = WebEncontradaFiltro(otros, queryset=WebEncontrada.objects.all(), request=request)
    if not filtro.is_valid():
        return []
    cuentas = {}
    for categoria, n in (WebEncontrada.objects.filter(pk__in=filtro.qs.values('pk')).exclude(esquema='')
                         .values_list('categoria').annotate(n=Count('pk')).order_by()):
        clave = categoria or SIN_CLASIFICAR
        cuentas[clave] = cuentas.get(clave, 0) + n
    salida = []
    for clave, texto in CATEGORIAS.items():
        if cuentas.get(clave):
            con = otros.copy()
            con['categoria'] = clave
            salida.append((clave, texto, cuentas[clave], f'{request.path}?{con.urlencode()}', clave in marcadas))
    return salida


def por_redfish(request, filtros):
    """[(estado, texto, cuántas, URL de la lista con él, si es el marcado)] de la lectura por Redfish de las webs con
    los demás filtros (sin el de Redfish), solo los que tienen alguna; [] si ninguna se lee por Redfish."""
    from django.db.models import Count

    from .filtros import CONDICIONES_REDFISH, REDFISH, WebEncontradaFiltro
    from .models import GestionRedfish
    otros = filtros.copy()
    marcados = set(otros.getlist('redfish'))
    otros.pop('redfish', None)
    if not GestionRedfish.objects.exists():
        return []
    filtro = WebEncontradaFiltro(otros, queryset=WebEncontrada.objects.all(), request=request)
    if not filtro.is_valid():
        return []
    base = WebEncontrada.objects.filter(pk__in=filtro.qs.values('pk'))
    cuentas = base.aggregate(**{clave: Count('pk', filter=condicion)
                                for clave, condicion in CONDICIONES_REDFISH.items()})
    salida = []
    for clave, texto in REDFISH:
        if cuentas.get(clave):
            con = otros.copy()
            con['redfish'] = clave
            salida.append((clave, texto, cuentas[clave], f'{request.path}?{con.urlencode()}', clave in marcados))
    return salida


class WebEncontradaDescartarVarias(vistas.Comun, generic.View):
    """«Descartar las de este filtro»: todas las que se ven en la lista con sus filtros (en todas sus páginas; llegan en
    «filtros») que se pueden descartar (nuevas que han respondido como web), después de una confirmación que dice
    cuántas son y de qué categorías. Lo hace una persona, con el permiso de revisarlas; queda en el historial de cada
    una con el motivo «Descartada en bloque en «Apps encontradas»». Solo POST."""
    accion = 'change'
    model = WebEncontrada
    http_method_names = ['post']

    def post(self, request, *args, **kwargs):
        from django.http import QueryDict
        from django.shortcuts import render
        from django.urls import reverse

        from perifericos.vistas import sin_paginar

        from .filtros import WebEncontradaFiltro
        filtros = sin_paginar(QueryDict(request.POST.get('filtros', ''), mutable=True))
        if not filtros:
            filtros['estado'] = WebEncontradaLista.por_defecto      # como la lista sin filtros: las por revisar
        filtro = WebEncontradaFiltro(filtros, queryset=WebEncontrada.objects.all(), request=request)
        consulta = filtro.qs if filtro.is_valid() else WebEncontrada.objects.none()
        webs = list(WebEncontrada.objects.filter(pk__in=consulta.values('pk'), estado=encontradas.EstadoWeb.NUEVA)
                    .exclude(esquema='').select_related('puerto__ip').order_by('pk'))
        lista = reverse('descubrimiento:webencontrada_lista')
        volver = f'{lista}?{filtros.urlencode()}' if filtros else lista
        if request.POST.get('confirmado') != 'si':
            cuentas = {}
            for w in webs:
                texto = w.get_categoria_display() or 'Por clasificar'
                cuentas[texto] = cuentas.get(texto, 0) + 1
            return render(request, 'descubrimiento/webencontrada_descartar_varias.html', {
                'n': len(webs), 'cuentas': sorted(cuentas.items(), key=lambda c: (-c[1], c[0])),
                'filtros': filtros.urlencode(), 'volver': volver, 'titulo': 'Descartar las de este filtro',
                'menu_clave': 'descubrimiento.webencontrada'})
        n = 0
        for w in webs:
            try:
                encontradas.descarta(w, request.user, motivo='Descartada en bloque en «Apps encontradas»')
            except encontradas.NoSePuede:
                continue            # otra persona la ha revisado mientras tanto
            n += 1
        messages.success(request, f'{n} app{"s" if n != 1 else ""} encontrada{"s" if n != 1 else ""} '
                                  f'descartada{"s" if n != 1 else ""}. Siguen en la lista (Estado: Descartada) por si '
                                  'hay que deshacerlo.')
        return redirect(volver)


class WebEncontradaFicha(vistas.Ficha):
    def get_context_data(self, **kwargs):
        ctx = super().get_context_data(**kwargs)
        o, u = self.object, self.request.user
        ctx['en_el_inventario'] = encontradas.en_el_inventario([o]).get(o.pk, [])
        ctx['sin_desplegar'] = encontradas.sin_desplegar(o)
        situacion = encontradas.situacion(o, bool(ctx['en_el_inventario']))
        ctx['situacion'] = {'valor': situacion, 'texto': situacion.label, 'color': encontradas.COLORES[situacion]}
        # los botones de la revisión: cambiar apps encontradas y, para dar de alta, crear aplicaciones y despliegues
        revisa = u.has_perm(encontradas.PERMISO_REVISAR)
        ctx.update({
            'puede_revisar': revisa,
            'puede_dar_de_alta': (revisa and all(u.has_perm(p) for p in encontradas.PERMISOS_ALTA)
                                  and encontradas.se_da_de_alta(o)),
            'puede_descartar': revisa and encontradas.se_descarta(o),
            **{f'url_{accion}': url_de(WebEncontrada, accion, o.pk)
               for accion in ('alta', 'descartar', 'mostrar', 'gestion')},
        })
        ctx.update(contexto_de_gestion(o, u))
        ctx.update(contexto_de_redfish(o, u))
        return ctx


def contexto_de_gestion(web, usuario):
    """Lo de su tarjeta «Gestión remota» (la de un servidor): sus identificadores, con de dónde sale cada uno, la
    máquina que gestiona, las que se sugieren (gestion.sugerencias_de) y si se puede «Añadir esta IP a la máquina»."""
    from escaner.huellas_web import FUENTES

    from . import gestion
    if not web.es_gestion:
        return {}
    datos = web.identificadores or {}
    fuentes = datos.get('fuentes') or {}
    etiquetas = {'num_serie': 'Nº de serie del servidor', 'modelo': 'Modelo', 'nombre': 'Nombre del servidor',
                 'nombre_bmc': 'Nombre de la gestión remota', 'firmware': 'Firmware'}
    identificadores = [(texto, datos[clave], FUENTES.get(fuentes.get(clave, ''), ''))
                       for clave, texto in etiquetas.items() if datos.get(clave)]
    por_que_no = gestion.ip_por_anadir(web) if web.maquina_gestionada_id else ''
    return {'gestion_identificadores': identificadores,
            'gestion_sugerencias': gestion.sugerencias_de([web]).get(web.pk, []),
            'gestion_ip': por_que_no,
            'puede_anadir_ip': (web.maquina_gestionada_id and not por_que_no
                                and all(usuario.has_perm(p) for p in gestion.PERMISOS_IP))}


class RevisionWeb(vistas.Comun):
    """Lo que revisa una app encontrada: pide cambiar apps encontradas y, según el botón, más permisos."""
    accion = 'change'
    model = WebEncontrada
    permisos = ()                   # además del de cambiar apps encontradas

    def get_permission_required(self):
        return [*super().get_permission_required(), *self.permisos]

    @cached_property
    def web(self):
        return get_object_or_404(WebEncontrada.objects.select_related('puerto__ip__maquina', 'aplicacion'),
                                 pk=self.kwargs['pk'])


class WebEncontradaAlta(RevisionWeb, generic.FormView):
    """«Dar de alta como aplicación»: el formulario de la aplicación nueva, relleno con lo leído, y su despliegue en la
    máquina de la IP. Solo una nueva o una descartada que ha respondido como web; de las demás se vuelve a su ficha
    diciendo por qué."""
    template_name = 'descubrimiento/webencontrada_alta.html'
    form_class = AltaWebFormulario
    permisos = encontradas.PERMISOS_ALTA

    def dispatch(self, request, *args, **kwargs):
        # primero, que haya entrado y pueda (LoginRequiredMixin y PermissionRequiredMixin, en vistas.Comun)
        if request.user.is_authenticated and self.has_permission() and not encontradas.se_da_de_alta(self.web):
            messages.error(request, encontradas.no_se_da_de_alta(self.web))
            return redirect(self.web.get_absolute_url())
        return super().dispatch(request, *args, **kwargs)

    def get_initial(self):
        return encontradas.iniciales_del_alta(self.web)

    def get_form_kwargs(self):
        return {**super().get_form_kwargs(), 'maquina': self.web.maquina}

    def get_context_data(self, **kwargs):
        ctx = super().get_context_data(**kwargs)
        web = self.web
        ctx.update({'object': web, 'titulo': f'Dar de alta «{web}» como aplicación', 'volver': web.get_absolute_url(),
                    'en_el_inventario': encontradas.en_el_inventario([web]).get(web.pk, []),
                    'sin_desplegar': encontradas.sin_desplegar(web)})
        return ctx

    def form_valid(self, form):
        try:
            aplicacion, despliegue = encontradas.da_de_alta(self.web, form, self.request.user)
        except encontradas.NoSePuede as e:
            form.add_error(None, str(e))
            return self.form_invalid(form)
        if despliegue is not None:
            messages.success(self.request, f'Se ha dado de alta «{aplicacion}», con su despliegue en '
                                           f'«{despliegue.maquina}» (puerto {despliegue.puerto}).')
        else:
            messages.success(self.request, f'Se ha dado de alta «{aplicacion}», sin despliegue: la IP de la web no es '
                                           'de ninguna máquina del inventario.')
        return redirect(aplicacion.get_absolute_url())


class WebEncontradaDescartar(RevisionWeb, generic.View):
    """La descarta (solo por POST, desde el botón de su ficha)."""
    http_method_names = ['post']

    def post(self, request, *args, **kwargs):
        try:
            encontradas.descarta(self.web, request.user)
        except encontradas.NoSePuede as e:
            messages.error(request, str(e))
        else:
            messages.success(request, f'«{self.web}» descartada. Sigue en la lista (Estado: Descartada) por si hay que '
                                      'deshacerlo.')
        return redirect(self.web.get_absolute_url())


class WebEncontradaMostrar(RevisionWeb, generic.View):
    """Una descartada vuelve a la lista de las nuevas (solo por POST, desde el botón de su ficha)."""
    http_method_names = ['post']

    def post(self, request, *args, **kwargs):
        try:
            encontradas.vuelve_a_mostrar(self.web, request.user)
        except encontradas.NoSePuede as e:
            messages.error(request, str(e))
        else:
            messages.success(request, f'«{self.web}» vuelve a la lista.')
        return redirect(self.web.get_absolute_url())


class WebEncontradaGestion(RevisionWeb, generic.View):
    """Los botones de la tarjeta «Gestión remota» de su ficha (solo POST): «Es esta» (confirmar: la asocia a esa
    máquina; el escáner ya no la cambia), «No es esta» (descartar: no se vuelve a sugerir ni a asociar; si era la
    asociada, se quita) y «Añadir esta IP a la máquina» (anadir_ip; con los permisos de cambiar IPs y añadir accesos).
    Solo con las máquinas que se sugieren o la asociada."""
    http_method_names = ['post']

    def post(self, request, *args, **kwargs):
        from django.core.exceptions import PermissionDenied

        from maquinas.models import Maquina

        from . import gestion
        web, accion = self.web, request.POST.get('accion', '')
        volver = f'{web.get_absolute_url()}#gestion-remota'
        try:
            if accion == 'anadir_ip':
                if not all(request.user.has_perm(p) for p in gestion.PERMISOS_IP):
                    raise PermissionDenied
                gestion.anade_ip(web, request.user)
                messages.success(request, f'La IP de «{web}» es ahora de «{web.maquina_gestionada}», con su acceso de '
                                          'gestión remota.')
                return redirect(volver)
            if accion not in ('confirmar', 'descartar'):
                raise gestion.NoSePuede('No se sabe qué hacer.')
            from nucleo.filtros import un_id
            sugeridas = {s.maquina.pk: s for s in gestion.sugerencias_de([web]).get(web.pk, [])}
            pk = un_id(request.POST.get('maquina'))
            if pk is None or (pk not in sugeridas and pk != web.maquina_gestionada_id):
                raise gestion.NoSePuede('Esa máquina no es una de las que se sugieren.')
            maquina = Maquina.objects.get(pk=pk)
            if accion == 'confirmar':
                motivo = sugeridas[pk].motivo if pk in sugeridas else web.gestion_motivo
                gestion.confirma(web, maquina, request.user, motivo)
                messages.success(request, f'«{web}» es la gestión remota de «{maquina}».')
            else:
                gestion.descarta(web, maquina, request.user)
                messages.success(request, f'«{maquina}» descartada para «{web}»: no se vuelve a sugerir.')
        except (gestion.NoSePuede, Maquina.DoesNotExist) as e:
            messages.error(request, str(e) or 'Esa máquina ya no está.')
        return redirect(volver)


# ---------------------------------------------------------------------------------------------- Redfish
def contexto_de_redfish(web, usuario):
    """Lo de su tarjeta «Redfish» (la de la gestión remota de un servidor): su GestionRedfish (con su perfil), lo que
    hay que ver para confirmar su destino (redfish.por_confirmar), por qué no se puede leer (si es así: en un segmento
    de una sonda, por HTTP...), los perfiles de Redfish para asignarle uno y si la persona puede hacerlo (la
    administración)."""
    from . import gestion, redfish
    if not web.es_gestion:
        return {}
    g = getattr(web, 'redfish', None)
    administra = usuario.has_perm(redfish.PERMISO)
    return {'redfish': g,
            'redfish_por_confirmar': redfish.por_confirmar(g) if g is not None else None,
            'redfish_no_se_lee': gestion.no_se_lee_por_redfish(web, g.perfil if g is not None else None),
            'redfish_perfiles': list(redfish.perfiles()) if administra else [],
            'redfish_administra': administra,
            'url_redfish': url_de(WebEncontrada, 'redfish', web.pk)}


class WebEncontradaRedfish(vistas.Comun, generic.View):
    """Los botones de la tarjeta «Redfish» de su ficha (solo POST; solo la administración, la que cambia los perfiles):
    ponerle un perfil de Redfish (asignar), confirmar su destino (con la IP, el puerto y la huella que se vieron),
    «Leer ahora» (leer: lo pide; la lee el contenedor lecturas) y quitarle el perfil (quitar)."""
    model = PerfilAcceso
    accion = 'change'
    http_method_names = ['post']

    def post(self, request, *args, **kwargs):
        from nucleo.filtros import un_id

        from . import redfish
        web = get_object_or_404(WebEncontrada.objects.select_related('puerto__ip'), pk=self.kwargs['pk'])
        accion = request.POST.get('accion', '')
        try:
            if accion == 'asignar':
                perfil = redfish.perfiles().filter(pk=un_id(request.POST.get('perfil')) or 0).first()
                if perfil is None:
                    raise redfish.NoSePuede('Elige un perfil de Redfish.')
                if redfish.asigna(web, perfil, request.user):
                    messages.success(request, f'«{web}» se leerá por Redfish con el perfil «{perfil}». Antes, confirma '
                                              'su destino: hasta entonces no se le manda nada.')
                else:
                    messages.info(request, f'«{web}» ya tenía el perfil «{perfil}».')
            elif accion == 'confirmar':
                g = redfish.confirma(web, request.POST.get('destino', ''), request.POST.get('huella', ''),
                                     request.user)
                messages.success(request, f'Destino confirmado: {g.destino_confirmado}, solo con el certificado de '
                                          'huella que has visto. Se lee en los próximos 5 minutos (la lee el '
                                          'contenedor lecturas).')
            elif accion == 'leer':
                redfish.pide(web, request.user)
                messages.success(request, 'Pedida: se lee en los próximos 5 minutos (la lee el contenedor lecturas, '
                                          'el único que usa la contraseña del perfil).')
            elif accion == 'quitar':
                if redfish.quita(web, request.user):
                    messages.success(request, f'«{web}» ya no se lee por Redfish. Su asociación a su máquina, si la '
                                              'tiene, se queda.')
            else:
                raise redfish.NoSePuede('No se sabe qué hacer.')
        except redfish.NoSePuede as e:
            messages.error(request, str(e))
        return redirect(f'{web.get_absolute_url()}#redfish')


class WebEncontradaRedfishVarias(vistas.Comun, generic.View):
    """«Leer por Redfish…» en «Apps encontradas»: un perfil de Redfish para todas las gestiones remotas que se ven en la
    lista con sus filtros (en todas sus páginas; llegan en «filtros»), después de una página que dice cuáles se pueden
    leer y cuáles no (y por qué: por HTTP, solo TLS de antes, en un segmento de una sonda, otro puerto...). Solo la
    administración. El destino de cada una lo confirma después una persona en su ficha. Solo POST."""
    model = PerfilAcceso
    accion = 'change'
    http_method_names = ['post']
    MAS_EN_LA_PAGINA = 200

    def post(self, request, *args, **kwargs):
        from django.http import QueryDict
        from django.shortcuts import render
        from django.urls import reverse

        from nucleo.filtros import un_id
        from perifericos.vistas import sin_paginar

        from . import gestion, redfish
        from .filtros import WebEncontradaFiltro
        filtros = sin_paginar(QueryDict(request.POST.get('filtros', ''), mutable=True))
        if not filtros:
            filtros['estado'] = WebEncontradaLista.por_defecto
        filtro = WebEncontradaFiltro(filtros, queryset=WebEncontrada.objects.all(), request=request)
        consulta = filtro.qs if filtro.is_valid() else WebEncontrada.objects.none()
        webs = list(redfish.webs_de_gestion().filter(pk__in=consulta.values('pk')).exclude(esquema='').order_by('pk'))
        perfiles = list(redfish.perfiles())
        perfil = next((p for p in perfiles if p.pk == un_id(request.POST.get('perfil'))), None)
        lista = reverse('descubrimiento:webencontrada_lista')
        volver = f'{lista}?{filtros.urlencode()}' if filtros else lista
        filas = [(w, gestion.no_se_lee_por_redfish(w, perfil)) for w in webs]
        se_leen = [w for w, por_que in filas if not por_que]
        if request.POST.get('confirmado') != 'si' or perfil is None:
            return render(request, 'descubrimiento/webencontrada_redfish_varias.html', {
                'filas': filas[:self.MAS_EN_LA_PAGINA], 'n': len(filas), 'n_se_leen': len(se_leen),
                'mas': len(filas) > self.MAS_EN_LA_PAGINA, 'perfiles': perfiles, 'perfil': perfil,
                'falta_perfil': request.POST.get('confirmado') == 'si' and perfil is None,
                'filtros': filtros.urlencode(), 'volver': volver, 'titulo': 'Leer por Redfish',
                'menu_clave': 'descubrimiento.webencontrada'})
        n = 0
        for w in se_leen:
            try:
                n += redfish.asigna(w, perfil, request.user)
            except redfish.NoSePuede:
                continue
        cuantas = '1 gestión remota' if n == 1 else f'{n} gestiones remotas'
        messages.success(request, f'{cuantas} con el perfil «{perfil}». Antes de leer ninguna, una persona tiene que '
                                  'confirmar el destino de '
                                  'cada una en su ficha (su IP, su producto y la huella de su certificado): hasta '
                                  'entonces no se les manda nada.')
        return redirect(volver)


class WebEncontradaRedfishPropuesta(vistas.Comun, generic.View):
    """«Poner» o «No» en lo que propone la gestión remota leída por Redfish para su máquina (su nº de serie, su modelo:
    gestion.propuestas_para), desde la ficha de la máquina. Con el permiso de cambiar máquinas (y, para dar de alta un
    modelo que no está en el catálogo, el de añadir modelos). Solo POST."""
    accion = 'change'
    http_method_names = ['post']

    @property
    def model(self):
        from maquinas.models import Maquina
        return Maquina

    def post(self, request, *args, **kwargs):
        from . import gestion
        web = get_object_or_404(WebEncontrada.objects.select_related('maquina_gestionada'), pk=self.kwargs['pk'])
        maquina = web.maquina_gestionada
        if maquina is None:
            messages.error(request, f'«{web}» ya no gestiona ninguna máquina.')
            return redirect(web.get_absolute_url())
        accion, campo, valor = (request.POST.get(c, '') for c in ('accion', 'campo', 'valor'))
        try:
            if campo not in ('num_serie', 'modelo'):
                raise gestion.NoSePuede('No se sabe qué dato es.')
            if accion == 'aceptar':
                gestion.acepta_propuesta(web, maquina, campo, valor, request.user,
                                         puede_crear_modelo=request.user.has_perm(gestion.PERMISO_MODELO))
                messages.success(request, f'Puesto en «{maquina}»: {valor}.')
            elif accion == 'descartar':
                gestion.descarta_propuesta(web, maquina, campo, valor)
                messages.success(request, f'No se pone «{valor}» en «{maquina}»: no se vuelve a proponer.')
            else:
                raise gestion.NoSePuede('No se sabe qué hacer.')
        except gestion.NoSePuede as e:
            messages.error(request, str(e))
        return redirect(f'{maquina.get_absolute_url()}#accesos')
