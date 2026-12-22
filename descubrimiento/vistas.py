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
    inventario: encontradas.py)."""
    por_defecto = encontradas.Situacion.POR_REVISAR
    vacia = 'No hay ninguna app encontrada por revisar.'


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
            **{f'url_{accion}': url_de(WebEncontrada, accion, o.pk) for accion in ('alta', 'descartar', 'mostrar')},
        })
        return ctx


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
