"""
Vistas genéricas que valen para cualquier modelo del inventario (lista con filtros, ficha, alta, edición, borrado
e historial) y la página de inicio. Cada módulo solo declara su tabla, sus filtros y su formulario (ver rutas.py).
"""
from collections import Counter
from urllib.parse import urlencode

from django.contrib import messages
from django.contrib.auth.decorators import login_required, permission_required
from django.contrib.auth.mixins import LoginRequiredMixin, PermissionRequiredMixin
from django.db import transaction
from django.db.models import ProtectedError
from django.http import HttpResponse, HttpResponseRedirect
from django.shortcuts import render
from django.urls import reverse
from django.utils import timezone
from django.utils.http import url_has_allowed_host_and_scheme
from django.utils.text import capfirst
from django.views import generic
from django_filters.views import FilterView
from django_tables2 import SingleTableMixin

from . import columnas, crear, descargas, tarjetas
from .ficha import campos_ficha, pestanas, permiso, relacionados, url_de
from .historial import eventos, modelo_eventos
from .htmx import PREFIJO_VENTANA, en_ventana, solo_la_tabla


class Comun(LoginRequiredMixin, PermissionRequiredMixin):
    accion = 'view'

    def get_permission_required(self):
        return [permiso(self.model, self.accion)]

    def get_queryset(self):
        return self.model.objects.select_related(*self.model.RELACIONADOS).prefetch_related(*self.model.PREFETCH)

    def clave_menu(self):
        """Qué opción del menú se marca: la que diga el objeto (un segmento o una IP marcan su segmento) o la de su
        tipo: el del catálogo, por su id, si el modelo lo tiene (los periféricos); si no, el de hoy (las máquinas se
        separan en equipos físicos y virtuales)."""
        obj = getattr(self, 'object', None)
        propia = obj.clave_menu() if obj is not None and obj.pk else None
        if propia:
            return propia
        clave = f'{self.model._meta.app_label}.{self.model._meta.model_name}'
        if getattr(self.model, 'MENU_POR_TIPO', False):
            tipo = self.request.GET.get('tipo') or getattr(obj, 'tipo_id', None) or getattr(obj, 'tipo', None)
            if tipo:
                clave += f'.{tipo}'
        return clave

    def get_context_data(self, **kwargs):
        ctx = super().get_context_data(**kwargs)
        m, u = self.model, self.request.user
        ctx.update({
            'meta': m._meta,
            'url_lista': url_de(m, 'lista'),
            'url_nuevo': url_de(m, 'nuevo'),
            'puede_anadir': u.has_perm(permiso(m, 'add')),
            'puede_editar': u.has_perm(permiso(m, 'change')),
            'puede_borrar': u.has_perm(permiso(m, 'delete')),
            'menu_clave': self.clave_menu(),
            # la ayuda de sus páginas (qué significa cada estado...), en el panel de la derecha (nucleo/inc/ayuda.html)
            'ayuda': getattr(m, 'AYUDA', None),
        })
        return ctx


class Lista(Comun, SingleTableMixin, FilterView):
    template_name = 'nucleo/lista.html'
    # pagina la tabla; la vista de Django no (si no, cuenta las filas dos veces)
    paginate_by = None
    table_pagination = {'per_page': 50}

    def get_template_names(self):
        # al filtrar, htmx pide solo la tabla (al volver atrás, la página entera: nucleo/htmx.py)
        if solo_la_tabla(self.request):
            return ['nucleo/inc/tabla.html']
        return [self.template_name]

    def get(self, request, *args, **kwargs):
        # «Exportar» → «Lo que ves» (?exportar=xlsx|csv): las columnas que se ven, con los filtros y el orden de ahora
        if request.GET.get('exportar') in ('xlsx', 'csv'):
            return self.exporta_lo_que_se_ve(request.GET['exportar'])
        return super().get(request, *args, **kwargs)

    def get_table_kwargs(self):
        # las columnas que se ven: las de su lista o las que eligió la cuenta (nucleo/columnas.py)
        return {**super().get_table_kwargs(),
                **columnas.kwargs_de_tabla(self.request, self.get_table_class(), self.request.GET)}

    def exporta_lo_que_se_ve(self, formato):
        """Todas las filas de la lista (sin páginas), con las columnas que se ven y su texto, como en la página: no es
        la plantilla de importación (eso es «Exportar» de siempre, Exportar) y no se vuelve a importar."""
        from django_tables2 import RequestConfig
        filtro = self.get_filterset(self.get_filterset_class())
        self.object_list = filtro.qs if not filtro.is_bound or filtro.is_valid() else filtro.queryset.none()
        tabla = self.get_table_class()(data=self.get_table_data(), **self.get_table_kwargs())
        RequestConfig(self.request, paginate=False).configure(tabla)
        return columnas.exporta(tabla, capfirst(self.model._meta.verbose_name_plural), formato)

    def clave_menu(self):
        # una lista filtrada por algo que tiene su sitio en el menú (las IPs de un segmento) marca ese sitio
        from .filtros import un_id, un_valor
        for filtro, modelo in getattr(self.filterset_class, 'MENU_DE', {}).items():
            pk = un_id(un_valor(self.request.GET, filtro))      # con varios marcados, ninguno
            if pk is not None:
                return modelo(pk=pk).clave_menu()
        return super().clave_menu()

    def get_context_data(self, **kwargs):
        ctx = super().get_context_data(**kwargs)
        ctx['titulo'] = capfirst(self.model._meta.verbose_name_plural)
        ctx.update(contexto_de_lista(self.request, self.model, self.filterset_class, self.request.GET, ctx['table']))
        return ctx


def contexto_de_lista(request, modelo, filterset_class, filtros, tabla, ocultos=(), ruta=None):
    """Lo que enseña una lista además de su tabla: si hay filtros puestos, el botón «Añadir» (con los filtros que sirven
    de valor inicial), «Exportar» lo que se ve y «Importar». Vale para la página de la lista y para una pestaña de una
    ficha con la lista de otra tabla (PestanaLista); `filtros` = los de la petición, con los que fija la pestaña;
    `ocultos` = esos que fija, que no cuentan como filtros puestos; `ruta` = la dirección de la lista, si no es la de
    la petición (la plantilla de importación de la página es la de esa lista)."""
    from importacion.permisos import puede_importar
    from .filtros import SIN_NINGUNO, un_valor, valores
    u = request.user
    ctx = {'url_nuevo': url_de(modelo, 'nuevo') if u.has_perm(permiso(modelo, 'add')) else None}
    ctx['hay_filtros'] = any(valores(filtros, k) for k in filtros if k not in ('page', 'sort', 'per_page', *ocultos))
    if not ctx['hay_filtros']:
        tabla.empty_text = 'Todavía no hay nada aquí.'      # «con estos filtros» confunde si no hay ninguno
    # el botón "Añadir" lleva los filtros que sirven de valor inicial (p. ej. la máquina en sus MACs; «Sin modelo» no,
    # ni un filtro con varias opciones marcadas: no hay una que poner)
    iniciales = {}
    for k in filtros:
        valor = un_valor(filtros, k) if k in getattr(filterset_class, 'INICIALES', ()) else None
        if valor is not None and valor != SIN_NINGUNO:
            iniciales[k] = valor
    if ctx['url_nuevo'] and iniciales:
        ctx['url_nuevo'] += '?' + urlencode(iniciales)
    # exportar lo que se ve (con los filtros puestos), en CSV o Excel
    copia = filtros.copy()
    copia.pop('page', None)
    url = url_de(modelo, 'exportar')
    ctx['url_exportar'] = url and url + '?' + (copia.urlencode() + '&' if copia else '')
    # al pulsarlo, inventario.js le pone los filtros del formulario (htmx no lo repinta al filtrar) y estos, que fija
    # la pestaña de una ficha y no van en el formulario
    ctx['exportar_fijos'] = urlencode({k: filtros[k] for k in ocultos if filtros.get(k)})
    # «Columnas» (nucleo/columnas.py) y «Exportar» → «Lo que ves», que va por la lista: con sus columnas
    ctx['columnas'] = columnas.panel(request, tabla, filtros, ctx['exportar_fijos'])
    if ctx['columnas']:
        ctx['url_exportar_vistas'] = (ruta or request.path) + '?' + (copia.urlencode() + '&' if copia else '')
    # importar (quien puede dar de alta esta tabla): la plantilla de esta página, en Excel o CSV, y la subida con
    # ella elegida y con los filtros de la lista que fijan algo en sus filas (las MACs de una máquina)
    if puede_importar(u, modelo._meta.label):
        from importacion.paginas import de_la_pagina, filtros_fijos
        ctx['puede_importar'], ctx['importar'] = True, de_la_pagina(modelo, request, ruta)
        if ctx['importar'] is not None:
            fijos = filtros_fijos(ctx['importar'], filtros)
            ctx['importar_fijos'] = bool(fijos)
            ctx['url_subir'] = reverse('importacion:inicio') + '?' + urlencode(
                {'plantilla': ctx['importar'].clave, **fijos})
    return ctx


# como mucho, las filas de una lista que se exportan de una vez con las columnas de su plantilla (Exportar): ese libro
# se monta entero en la memoria del servidor (con el software que apunta la lectura SNMP, la lista «Software instalado»
# entera pueden ser decenas de miles). Con más, se vuelve a la lista con un aviso para filtrarla. «Lo que ves» no lo
# necesita: escribe el libro según lee (nucleo/descargas.py) y corta en TOPE_DESCARGAS, avisando en el fichero
TOPE_EXPORTAR = 20_000


def demasiadas_para_exportar(request, objetos, lista, parametro):
    """None si se pueden exportar. Si la lista filtrada pasa de TOPE_EXPORTAR filas, vuelve a ella (`lista`, su URL;
    con los filtros de la petición, sin `parametro`, el que pide el fichero) con un aviso."""
    total = objetos.count()
    if total <= TOPE_EXPORTAR:
        return None
    miles = '{:,}'.format
    messages.warning(request, f'Son {miles(total).replace(",", ".")} filas y se exportan como mucho '
                              f'{miles(TOPE_EXPORTAR).replace(",", ".")} de una vez: filtra la lista (por ejemplo, por '
                              'máquina) y vuelve a exportar.')
    filtros = request.GET.copy()
    filtros.pop(parametro, None)
    return HttpResponseRedirect(lista + ('?' + filtros.urlencode() if filtros else ''))


class Exportar(Comun, generic.View):
    """La lista (con sus filtros) en CSV o Excel (?formato=csv|xlsx), con las columnas de su plantilla de importación:
    se puede retocar y volver a importar. Hasta TOPE_EXPORTAR filas."""
    model = None
    filterset_class = None

    def get(self, request, *args, **kwargs):
        from django.utils.http import content_disposition_header

        from importacion import exportar
        filtro = self.filterset_class(request.GET, queryset=self.get_queryset(), request=request)
        objetos = filtro.qs if filtro.is_valid() else self.get_queryset().none()
        demasiadas = demasiadas_para_exportar(request, objetos, url_de(self.model, 'lista') or '/', 'formato')
        if demasiadas:
            return demasiadas
        plantilla = exportar.plantilla_de(self.model, request)
        if request.GET.get('formato') == 'csv':
            contenido, tipo, extension = exportar.a_csv(plantilla, objetos), 'text/csv; charset=utf-8', 'csv'
        else:
            contenido = exportar.libro([(plantilla, objetos)])
            tipo, extension = 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet', 'xlsx'
        respuesta = HttpResponse(contenido, content_type=tipo)
        respuesta['Content-Disposition'] = content_disposition_header(
            True, f'{plantilla.clave}_{timezone.localdate():%Y%m%d}.{extension}')
        return respuesta


class Ficha(Comun, generic.DetailView):
    pestana = 'general'
    template_name = None

    def precarga(self):
        """El prefetch_related de la ficha: el de la lista (PREFETCH) o, en la de un modelo, lo que enseñan sus
        tarjetas con lo que llevan de otras tablas (si no, una consulta por cada cosa de la tarjeta)."""
        return self.model.PREFETCH

    def get_queryset(self):
        return self.model.objects.select_related(*self.model.RELACIONADOS).prefetch_related(*self.precarga())

    def get_template_names(self):
        if self.template_name:
            return [self.template_name]
        m = self.model._meta
        return [f'{m.app_label}/{m.model_name}_ficha.html', 'nucleo/ficha.html']

    def get_context_data(self, **kwargs):
        ctx = super().get_context_data(**kwargs)
        o, m = self.object, self.model
        ctx.update({
            'titulo': str(o),
            'url_editar': url_de(m, 'editar', o.pk),
            'url_borrar': url_de(m, 'borrar', o.pk),
            'pestanas': pestanas(o, self.pestana, self.request.user),
        })
        if self.pestana == 'general':
            ctx['campos'] = campos_ficha(o, self.request.user)
            ctx['vacios'] = sum(1 for c in ctx['campos'] if c['vacio'])
            ctx['relacionados'] = relacionados(o, self.request.user)
            ctx['relacionados_vacios'] = sum(1 for r in ctx['relacionados'] if not r['n'])
            # las que ponen las apps en esta ficha (nucleo/tarjetas.py), solo en la pestaña General
            ctx['tarjetas'] = tarjetas.de(o, self.request)
        return ctx


class PestanaLista(Ficha):
    """
    Una pestaña de la ficha con la lista de otra tabla atada a este objeto (las IPs de un segmento): la misma tabla, con
    sus filtros, su orden, sus páginas, «Exportar», «Importar» y «Añadir» que la página de esa lista, pero sin salir de
    la ficha (su cabecera y sus pestañas se quedan). La dirección de la lista con el filtro (/red/ips/?segmento=5)
    sigue valiendo.
    `lista` = (modelo, tabla, filtros) de la otra tabla; `filtro` = el filtro que la ata a este objeto (?segmento=<id>):
    lo pone la pestaña y no se pinta ni se puede quitar.
    """
    template_name = 'nucleo/pestana_lista.html'
    lista = None
    filtro = None
    por_pagina = 50

    def get_permission_required(self):
        # ver la ficha y ver la otra tabla (como su lista): sin permiso para ver las IPs, 403 aunque se vea el segmento
        return [*super().get_permission_required(), permiso(self.lista[0], 'view')]

    def get_template_names(self):
        # al filtrar, htmx pide solo la tabla (como en la lista; al volver atrás, la página entera)
        if solo_la_tabla(self.request):
            return ['nucleo/inc/tabla.html']
        return super().get_template_names()

    def get_context_data(self, **kwargs):
        from django_tables2 import RequestConfig
        ctx = super().get_context_data(**kwargs)
        modelo, tabla_class, filtros_class = self.lista
        filtros = self.request.GET.copy()
        filtros[self.filtro] = str(self.object.pk)
        consulta = modelo.objects.select_related(*modelo.RELACIONADOS).prefetch_related(*modelo.PREFETCH)
        filtro = filtros_class(filtros, queryset=consulta, request=self.request)
        filtro.fijos = {self.filtro}
        tabla = tabla_class(filtro.qs if filtro.is_valid() else consulta.none(),
                            **columnas.kwargs_de_tabla(self.request, tabla_class, filtros))
        RequestConfig(self.request, paginate={'per_page': self.por_pagina}).configure(tabla)
        ctx.update(contexto_de_lista(self.request, modelo, filtros_class, filtros, tabla, ocultos=(self.filtro,),
                                     ruta=url_de(modelo, 'lista')))
        ctx.update({'filter': filtro, 'table': tabla, 'filtro_fijo': self.filtro, 'meta_lista': modelo._meta,
                    'puede_anadir': self.request.user.has_perm(permiso(modelo, 'add'))})
        return ctx


class Historial(Ficha):
    """Cambios del objeto (los apunta la base de datos) y sus notas, todo junto y del más reciente al más antiguo, y
    sus descargas."""
    pestana = 'historial'
    template_name = 'nucleo/historial.html'
    LIMITE = 500        # los cambios más recientes que se enseñan (la descarga lleva todos)

    def get_context_data(self, **kwargs):
        from django.contrib.contenttypes.models import ContentType

        from . import registro as r
        from .models import Nota
        ctx = super().get_context_data(**kwargs)
        tipo = ContentType.objects.get_for_model(self.object)
        cambios = eventos(self.object, self.LIMITE)
        visibles = r.importaciones_visibles(self.request.user, {e['importacion'] for e in cambios})
        for e in cambios:
            e['url_importacion'] = r.url_importacion(e['importacion']) if e['importacion'] in visibles else None
        notas = [{'cuando': n.creado, 'quien': n.autor or 'Sistema', 'accion': f'Nota · {n.get_tipo_display()}',
                  'color': n.color, 'cambios': [], 'motivo': n.texto, 'nota': True}
                 for n in Nota.objects.filter(tipo_objeto=tipo, id_objeto=self.object.pk)]
        ctx['eventos'] = sorted(cambios + notas, key=lambda e: e['cuando'], reverse=True)
        ctx['tipo_objeto'] = tipo.pk
        ctx['tipos_nota'] = Nota.Tipo.choices
        ctx['puede_anotar'] = self.request.user.has_perm('nucleo.add_nota')
        ctx['url_exportar'] = url_de(self.model, 'historial_exportar', self.object.pk)
        ctx['url_exportar_notas'] = url_de(self.model, 'notas_exportar', self.object.pk)
        # si las descargas se quedarían cortas. Con todos los cambios leídos, se sabe: una fila por dato cambiado;
        # si no, se enseñan los LIMITE más recientes y la descarga da por lo menos una fila por cambio
        if len(cambios) < self.LIMITE:
            filas = sum(max(1, len(e['cambios'])) for e in cambios)
            ctx['aviso_tope'] = r.aviso_cambios(filas, filas)
        else:
            evento = modelo_eventos(self.model)
            ctx['total_cambios'] = n = evento.objects.filter(pgh_obj_id=self.object.pk).count()
            ctx['aviso_tope'] = r.aviso_cambios(n, n * r.datos_por_foto(r.personalizados_por_tabla())(evento))
        ctx['limite'] = self.LIMITE
        ctx['aviso_tope_notas'] = descargas.AVISO_TOPE if descargas.hay_mas(len(notas)) else ''
        return ctx


class ExportarHistorial(Comun, generic.DetailView):
    """El historial de un objeto (una fila por dato cambiado) o sus notas (que='notas'), en CSV o Excel."""
    que = 'cambios'

    def get(self, request, *args, **kwargs):
        from django.contrib.contenttypes.models import ContentType

        from . import registro as r
        from .models import Nota
        obj = self.get_object()
        nombre = f'{"notas" if self.que == "notas" else "historial"} {obj._meta.model_name}-{obj.pk}'
        formato = request.GET.get('formato', 'xlsx')
        if self.que == 'notas':
            notas = Nota.objects.filter(tipo_objeto=ContentType.objects.get_for_model(obj), id_objeto=obj.pk)
            return descargas.descarga(nombre, r.COLUMNAS_NOTAS, r.filas_notas(notas), formato)
        evento = modelo_eventos(self.model)
        filas = r.Historial().filas([evento] if evento is not None else [], {'pgh_obj_id': obj.pk})
        return descargas.descarga(nombre, r.COLUMNAS_HISTORIAL, filas, formato)


@login_required
def nota_nueva(request):
    """Añade una nota a un objeto desde su pestaña Historial."""
    from django.contrib.contenttypes.models import ContentType
    from django.core.exceptions import ObjectDoesNotExist
    from django.http import HttpResponseBadRequest, HttpResponseForbidden

    from .models import Nota
    if request.method != 'POST' or not request.user.has_perm('nucleo.add_nota'):
        return HttpResponseForbidden('No puedes añadir notas.')
    try:
        tipo = ContentType.objects.get(pk=request.POST['tipo_objeto'])
        obj = tipo.get_object_for_this_type(pk=request.POST['id_objeto'])
    except (KeyError, ValueError, AttributeError, ObjectDoesNotExist):
        return HttpResponseBadRequest('No existe ese objeto.')
    # solo en lo que tiene pestaña Historial (el inventario) y el usuario puede ver
    historial = url_de(type(obj), 'historial', obj.pk)
    if historial is None or not request.user.has_perm(permiso(type(obj), 'view')):
        return HttpResponseForbidden('No puedes añadir notas a eso.')
    texto = request.POST.get('texto', '').strip()
    if texto:
        tipo_nota = request.POST.get('tipo')
        Nota.objects.create(objeto=obj, texto=texto, tipo=tipo_nota if tipo_nota in Nota.Tipo.values else Nota.Tipo.INFO,
                            autor=request.user.get_full_name() or request.user.username)
        messages.success(request, 'Nota añadida.')
    return HttpResponseRedirect(historial)


class Formulario(Comun):
    template_name = 'nucleo/formulario.html'
    ventana = False         # el alta en la ventana de crear al vuelo (Nuevo.setup)

    def volver(self):
        destino = self.request.GET.get('volver') or self.request.POST.get('volver')
        if destino and url_has_allowed_host_and_scheme(destino, allowed_hosts={self.request.get_host()}):
            return destino
        return None

    def get_success_url(self):
        return self.volver() or self.object.get_absolute_url()

    def get_context_data(self, **kwargs):
        ctx = super().get_context_data(**kwargs)
        obj = getattr(self, 'object', None)
        ctx['volver'] = self.volver() or (obj.get_absolute_url() if obj and obj.pk else ctx['url_lista'])
        ctx['titulo'] = f'Editar {obj}' if obj and obj.pk else f'Añadir {self.model._meta.verbose_name}'
        ctx['ventana'] = self.ventana
        if self.ventana:
            ctx['titulo'] = f'Añadir {crear.nombre(self.model)}'      # «Añadir IP»: el nombre corto (crear.NOMBRE)
        return ctx

    def get_form_kwargs(self):
        # el formulario que cambia según quién lo usa (CON_USUARIO: el perfil de acceso de una máquina, solo la
        # administración) lo recibe
        kwargs = super().get_form_kwargs()
        if getattr(self.get_form_class(), 'CON_USUARIO', False):
            kwargs['usuario'] = self.request.user
        return kwargs

    def avisa(self, nivel, texto):
        """Lo que se dice al guardar: un mensaje en la página siguiente o, en la ventana de crear al vuelo, en la
        respuesta (crear.creado), que inventario.js enseña debajo del desplegable."""
        if self.ventana:
            self.dicho.append({'nivel': 'warning' if nivel == messages.WARNING else 'success', 'texto': str(texto)})
        else:
            messages.add_message(self.request, nivel, texto)

    def form_valid(self, form):
        respuesta = super().form_valid(form)
        # sin el tipo delante: «Sede «x» guardado» no concuerda con los femeninos (y el tipo ya sale en la página)
        self.avisa(messages.SUCCESS, f'Se ha guardado «{self.object}».')
        return respuesta


class ConAvisos:
    """Alta y edición que, al guardar, enseñan los avisos del formulario (form.avisos(): lo que se guarda pero
    conviene saber)."""

    def form_valid(self, form):
        respuesta = super().form_valid(form)
        for texto in form.avisos():
            self.avisa(messages.WARNING, texto)
        return respuesta


class Nuevo(Formulario, generic.CreateView):
    accion = 'add'

    def setup(self, request, *args, **kwargs):
        super().setup(request, *args, **kwargs)
        # en la ventana de crear al vuelo (nucleo/crear.py): solo con ?ventana=1 y por htmx; sin htmx, la página
        self.ventana = en_ventana(request)
        self.dicho = []         # lo que se dice al guardar en la ventana (Formulario.avisa)

    def get_prefix(self):
        # en la ventana, los campos con «ventana-» delante: no se confunden con los del formulario de la página
        return PREFIJO_VENTANA if self.ventana else super().get_prefix()

    def get_template_names(self):
        return ['nucleo/ventana.html'] if self.ventana else super().get_template_names()

    def get_initial(self):
        # valores iniciales desde la URL: /red/ips/nuevo/?direccion=10.20.0.77/23&estado=asignada
        iniciales = super().get_initial()
        campos = self.get_form_class().base_fields
        iniciales.update({k: v for k, v in self.request.GET.items() if k in campos})
        return iniciales

    def post(self, request, *args, **kwargs):
        if not self.ventana:
            return super().post(request, *args, **kwargs)
        # en la ventana, guardado: sin página y lo creado en la cabecera (crear.creado); con errores, el formulario. Lo
        # que no se podría elegir en el desplegable desde el que se abrió (crear.no_vale) se deshace, historial incluido
        with transaction.atomic():
            respuesta = super().post(request, *args, **kwargs)
            if not isinstance(respuesta, HttpResponseRedirect) or getattr(self, 'object', None) is None:
                return respuesta
            error = crear.no_vale(self.object, request.GET.get('para', ''))
            if not error:
                return crear.creado(self.object, self.dicho)
            transaction.set_rollback(True)
        # el formulario otra vez, con lo enviado (sin nada guardado) y el porqué arriba
        self.object = None
        formulario = self.get_form()
        formulario.is_valid()
        formulario.add_error(None, error)
        return self.form_invalid(formulario)


class Editar(Formulario, generic.UpdateView):
    accion = 'change'


class Borrar(Comun, generic.DeleteView):
    accion = 'delete'
    template_name = 'nucleo/borrar.html'

    def volver(self):
        destino = self.request.GET.get('volver') or self.request.POST.get('volver')
        if destino and url_has_allowed_host_and_scheme(destino, allowed_hosts={self.request.get_host()}):
            return destino
        return None

    def get_success_url(self):
        return self.volver() or url_de(self.model, 'lista')

    def get_context_data(self, **kwargs):
        ctx = super().get_context_data(**kwargs)
        ctx['volver'] = self.volver() or self.object.get_absolute_url()
        return ctx

    def form_valid(self, form):
        nombre = str(self.object)
        try:
            self.object.delete()
        except ProtectedError as e:
            bloquean = sorted({f'{capfirst(o._meta.verbose_name)} «{o}»' for o in e.protected_objects})
            messages.error(self.request, 'No se puede borrar: lo usan ' + ', '.join(bloquean[:8])
                           + (f' y {len(bloquean) - 8} más' if len(bloquean) > 8 else '') + '.')
            return HttpResponseRedirect(self.object.get_absolute_url())
        messages.success(self.request, f'Se ha borrado «{nombre}».')
        return HttpResponseRedirect(self.get_success_url())


@login_required
def registro(request):
    """Registro de cambios de todo el inventario (lo apunta la base de datos), con filtros por autor, tipo y días, y
    sus descargas (nucleo/registro.py)."""
    from . import registro as r
    filtros = r.Filtros(request)
    filas, total, aviso = r.filas_de_la_pagina(filtros)
    consulta = request.GET.copy()
    consulta.pop('formato', None)
    sufijo = '?' + (consulta.urlencode() + '&' if consulta else '')
    return render(request, 'nucleo/registro.html', {
        'titulo': 'Registro de cambios', 'menu_clave': 'registro', 'filas': filas, 'total': total,
        'en_pagina': r.EN_PAGINA, **filtros.contexto(),
        'url_exportar': reverse('nucleo:registro_exportar') + sufijo,
        'url_notas': reverse('nucleo:registro_notas') + sufijo,
        'aviso_tope': aviso,
        'aviso_tope_notas': descargas.AVISO_TOPE if descargas.hay_mas(
            filtros.notas()[:descargas.TOPE_DESCARGAS + 1].count()) else '',
    })


@login_required
def registro_exportar(request):
    """El historial de todo lo que puede ver, con los filtros del Registro, en CSV o Excel: una fila por dato cambiado."""
    from . import registro as r
    filtros = r.Filtros(request)
    filas = r.Historial(filtros.usuarios).filas(filtros.modelos, filtros.de_eventos())
    return descargas.descarga('historial', r.COLUMNAS_HISTORIAL, filas, request.GET.get('formato', 'xlsx'))


@login_required
def registro_notas(request):
    """Las notas de todo lo que puede ver, con los filtros del Registro, en CSV o Excel."""
    from . import registro as r
    filtros = r.Filtros(request)
    return descargas.descarga('notas', r.COLUMNAS_NOTAS, r.filas_notas(filtros.notas()),
                              request.GET.get('formato', 'xlsx'))


# en la página, las primeras de cada comprobación (manage.py comprueba_datos las lista todas)
MAX_COMPROBACION = 200


@login_required
@permission_required('nucleo.change_ajustes', raise_exception=True)
def comprobacion(request):
    """Comprobación de datos: lo que listan las comprobaciones de cada app (nucleo/registros.py), cada una con su
    número y sus filas enlazadas a su ficha. Las de lo que la cuenta no puede ver no salen (solo cuántas)."""
    from .registros import comprueba

    resultados = []
    for r in comprueba():
        visibles = [f for f in r.filas if f.objeto is None or not hasattr(f.objeto, '_meta')
                    or request.user.has_perm(permiso(type(f.objeto), 'view'))]
        resultados.append({'r': r, 'filas': visibles[:MAX_COMPROBACION], 'ocultas': r.n - len(visibles),
                           'mas': max(0, len(visibles) - MAX_COMPROBACION)})
    return render(request, 'nucleo/comprobacion.html', {
        'titulo': 'Comprobación de datos', 'menu_clave': 'comprobacion', 'resultados': resultados,
        'con_algo': sum(1 for x in resultados if x['r'].n or x['r'].error),
        'fallidas': sum(1 for x in resultados if x['r'].error),
    })


@login_required
def inicio(request):
    """Resumen: IPs por estado, ocupación de cada segmento, máquinas, lo pendiente (también lo de cada app) y
    últimos cambios."""
    from certificados.models import Certificado
    from licencias.models import Licencia
    from maquinas.models import Maquina
    from red import ocupacion
    from red.models import DireccionIP, Segmento

    def por_renovar(modelo, texto):
        # en rojo si alguna ya ha caducado; si no, en naranja
        return {'texto': texto, 'n': modelo.por_renovar().count(),
                'color': 'red' if modelo.caducadas().exists() else 'orange',
                'url': url_de(modelo, 'lista') + '?situacion=renovar'}

    # cada parte solo la ve quien puede ver lo que resume (una cuenta recién creada, sin grupo, no ve nada)
    puede = {clave: request.user.has_perm(permiso(modelo, 'view')) for clave, modelo in (
        ('ips', DireccionIP), ('segmentos', Segmento), ('maquinas', Maquina), ('licencias', Licencia),
        ('certificados', Certificado))}
    lista_ips = reverse('red:direccionip_lista')
    estados = Counter(DireccionIP.objects.values_list('estado', flat=True) if puede['ips'] else ())
    total = sum(estados.values()) or 1
    barra = [{'clave': e, 'texto': ocupacion.COLORES[e][1], 'color': ocupacion.COLORES[e][0], 'n': estados[e],
              'pct_css': f'{100 * estados[e] / total:.2f}', 'url': f'{lista_ips}?estado={e}'}
             for e in ocupacion.ORDEN if estados.get(e)]
    # la ocupación y el escaneo de todos los segmentos, con unas pocas consultas para todos
    segmentos = []
    if puede['segmentos']:
        todos = ocupacion.marca_contenedores(list(Segmento.objects.select_related('vrf', 'estado_escaner')))
        todos = [s for s in todos if not s.es_contenedor]
        resumenes = ocupacion.resumenes(todos)
        segmentos = [{'s': s, 'r': resumenes[s.pk], 'metodo': ocupacion.metodo_escaneo(s)} for s in todos]
    maquinas = Counter(Maquina.objects.values_list('tipo', flat=True) if puede['maquinas'] else ())
    lista_maquinas = reverse('maquinas:maquina_lista')

    ultimos = []
    evento = modelo_eventos(DireccionIP) if puede['ips'] else None
    if evento is not None:
        for e in evento.objects.select_related('pgh_context').order_by('-pgh_created_at')[:8]:
            contexto = (e.pgh_context.metadata if e.pgh_context else None) or {}
            ultimos.append({'ip': e.direccion, 'id': e.pgh_obj_id, 'accion': e.pgh_label,
                            'estado': dict(DireccionIP._meta.get_field('estado').flatchoices).get(e.estado, e.estado),
                            'cuando': e.pgh_created_at, 'motivo': contexto.get('motivo', '')})

    pendientes = []
    if puede['ips']:
        pendientes += [
            {'texto': 'IPs a revisar', 'n': estados.get('revisar', 0), 'color': 'yellow', 'url': f'{lista_ips}?estado=revisar'},
            {'texto': 'Candidatas a liberar', 'n': estados.get('candidata', 0), 'color': 'orange', 'url': f'{lista_ips}?estado=candidata'},
            {'texto': 'Conflictos de IP', 'n': estados.get('conflicto', 0), 'color': 'red', 'url': f'{lista_ips}?estado=conflicto'},
        ]
    if puede['licencias']:
        pendientes.append(por_renovar(Licencia, 'Licencias por renovar'))
    if puede['certificados']:
        pendientes.append(por_renovar(Certificado, 'Certificados por renovar'))
    # y lo que pone cada app en su <app>/inicio.py (nucleo/pendientes.py)
    from . import pendientes as de_las_apps
    pendientes += de_las_apps.pendientes(request)
    tarjetas_inicio = de_las_apps.tarjetas(request)

    from .primeros_pasos import para
    primeros = para(request)
    return render(request, 'nucleo/inicio.html', {
        'titulo': 'Inicio',
        'primeros_pasos': primeros,
        # sin ninguna parte, la página saldría en blanco: es lo primero que ve una cuenta nueva y hay que decirle por qué
        'nada_que_ver': not (primeros or pendientes or tarjetas_inicio or puede['ips'] or puede['segmentos']
                             or puede['maquinas']),
        'sin_permisos': not request.user.get_all_permissions(),
        'menu_clave': 'inicio',
        'total_ips': sum(estados.values()),
        'barra': barra,
        'segmentos': segmentos,
        'puede': puede,
        'pendientes': pendientes,
        'tarjetas_inicio': tarjetas_inicio,
        'n_segmentos': len(segmentos),
        'n_fisicas': maquinas.get('fisica', 0),
        'n_virtuales': maquinas.get('virtual', 0),
        'url_fisicas': f'{lista_maquinas}?tipo=fisica',
        'url_virtuales': f'{lista_maquinas}?tipo=virtual',
        'url_segmentos': reverse('red:segmento_lista'),
        'url_ips': lista_ips,
        'ultimos': ultimos,
    })
