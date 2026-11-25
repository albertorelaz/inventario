"""
Importar desde CSV o Excel (Administración):
- la página con las plantillas de cada página (en Excel o en CSV), la subida del fichero (con su modo: «Solo altas»
  o, marcando la casilla, «Altas y cambios») y las últimas importaciones; desde cada lista se llega aquí con su
  plantilla ya elegida (?plantilla=<clave>) y sus filtros: lo que fijan (los de su INICIALES que son columnas de la
  plantilla) se pone en todas las filas de la hoja de esa plantilla; desde una lista filtrada, un CSV tiene que
  ser de su plantilla. Un CSV se reconoce por su nombre: el de la plantilla (plantilla_<clave>.csv) o el de una
  exportación (<clave>_<aaaammdd>.csv);
- la comprobación de un Excel subido (qué filas son nuevas, cuáles ya están, cuáles cambian y cuáles tienen errores),
  sin guardar nada, con el botón de importar, el de descartar, el Excel de las filas con errores y, en cada hoja con
  cabeceras que no son de la plantilla, las casillas para marcarlas «Ignorar» (si no, la hoja no se importa);
- en un Excel de varias hojas que se sube a una instalación con datos, la elección de qué hacer con lo que ya está:
  «Fusionar» (el modo «Altas y cambios»: añade lo
  nuevo y cambia lo que ya está, con la revisión de cada cambio) o «Sobrescribir» (solo un superusuario: borra el
  inventario y carga el Excel en la misma transacción, con una confirmación escrita y, antes de guardar, una copia
  cifrada de la base: sobrescribir.py y copia.py). Se cambia en la revisión (modo); «Solo altas» sigue valiendo;
- el resultado de una importación hecha;
- la lista de importaciones (las que ve cada uno, con filtros por estado, modo, entidad y quién) y su
  exportación;
- la plantilla global (Todas las plantillas): todas las hojas en el orden en que se importan (reglas.orden()), cada
  una con su ID, la hoja oculta Listas con los valores posibles y el Léeme (excel.libro).
La página la ve quien puede dar de alta alguna tabla que se importa (permisos.py); además, cada fila comprueba los
permisos de quien importa (dar de alta máquinas, crear fabricantes...), igual que en la web. Cada fichero subido solo
lo ven quien lo subió y los superusuarios.
"""
import os
import re
from functools import wraps

from django import forms
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.http import Http404, HttpResponse, QueryDict
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils.decorators import method_decorator
from django.utils.http import content_disposition_header
from django.views.decorators.http import require_POST
from django_filters.views import FilterView
from django_tables2 import SingleTableMixin

from nucleo import descargas

from . import copia, excel, lectura, proceso
from .lista import COLUMNAS, FiltroImportaciones, TablaImportaciones, filas
from .models import Importacion
from .paginas import filtros_fijos, fijos_de_la_lista
from .permisos import puede_importar
from .plantillas import por_clave, secciones, todas
from .sobrescribir import CONFIRMACION, confirmado

TIPO_XLSX = 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet'
TIPO_CSV = 'text/csv; charset=utf-8'


def quien_importa(vista):
    """Solo quien puede dar de alta alguna tabla que se importa (lo de cada fila lo mira la revisión)."""
    @login_required
    @wraps(vista)
    def envoltura(request, *args, **kwargs):
        if not puede_importar(request.user):
            raise PermissionDenied('Para importar hace falta poder dar de alta alguna tabla del inventario.')
        return vista(request, *args, **kwargs)
    return envoltura


def visibles(usuario):
    """Las importaciones que puede ver (y revisar, importar o descartar): las suyas; un superusuario, todas. El
    fichero lleva datos de tablas que otra persona que importa quizá no puede ver (y la revisión los enseña)."""
    qs = Importacion.objects.all()
    return qs if usuario.is_superuser else qs.filter(usuario=usuario)


class SubirFormulario(forms.Form):
    fichero = forms.FileField(label='Fichero relleno (Excel .xlsx o CSV)',
                              widget=forms.ClearableFileInput(attrs={'accept': '.xlsx,.csv', 'class': 'form-control'}))
    plantilla = forms.ChoiceField(label='Si es un CSV, ¿de qué plantilla?', required=False,
                                  widget=forms.Select(attrs={'class': 'form-select'}))
    cambios = forms.BooleanField(
        label='Altas y cambios', required=False, widget=forms.CheckboxInput(attrs={'class': 'form-check-input'}),
        help_text='Sin marcar («Solo altas»), solo se añade lo nuevo y lo que ya está no se toca. Marcada, lo que ya '
                  'está se cambia con lo que diga cada celda: una celda vacía lo deja como está y «(borrar)» lo vacía.')
    # desde una lista filtrada: su plantilla y sus filtros (lo que fijan se calcula otra vez al subir)
    desde = forms.CharField(required=False, widget=forms.HiddenInput, max_length=60)
    filtros = forms.CharField(required=False, widget=forms.HiddenInput, max_length=1000)

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        # agrupadas por sección, como en la página: con «sección · hoja» salía «Usuarios · Usuarios»
        self.fields['plantilla'].choices = [('', 'Un Excel: cada hoja dice la suya'),
                                            *((s, [(p.clave, p.hoja) for p in ps]) for s, ps in secciones())]

    def clean_fichero(self):
        fichero = self.cleaned_data['fichero']
        if not fichero.name.lower().endswith(('.xlsx', '.csv')):
            raise forms.ValidationError('Tiene que ser un Excel .xlsx o un CSV (si es un .xls antiguo, guárdalo como '
                                        '.xlsx).')
        if fichero.size > lectura.MAX_BYTES:
            raise forms.ValidationError('Ocupa más de 5 MB.')
        return fichero

    def lo_fijo(self):
        """(plantilla de la lista filtrada desde la que se sube, {campo: texto} de lo que fija) o (None, {})."""
        datos = self.cleaned_data if hasattr(self, 'cleaned_data') else {}
        desde = por_clave((datos.get('desde') if datos else self['desde'].value()) or '')
        filtros = QueryDict((datos.get('filtros') if datos else self['filtros'].value()) or '')
        fijos = fijos_de_la_lista(desde, filtros) if desde else {}
        return (desde, fijos) if fijos else (None, {})

    def clean(self):
        datos = super().clean()
        fichero = datos.get('fichero')
        desde, fijos = self.lo_fijo()
        datos['fijos'] = {desde.clave: fijos} if fijos else {}
        if not fichero:
            return datos
        if not fichero.name.lower().endswith('.csv'):
            datos['plantilla'] = ''                 # un Excel: cada hoja dice de qué plantilla es
        elif not datos.get('plantilla'):
            # el nombre con el que se descargó la plantilla (plantilla_<clave>.csv) o la exportación de una lista
            # (<clave>_<aaaammdd>.csv), aunque se le haya añadido algo
            nombre = os.path.basename(fichero.name).lower()
            encontrada = (re.search(r'plantilla_([a-z0-9-]+)', nombre)
                          or re.match(r'([a-z0-9-]+)_\d{8}(?!\d)', nombre))
            if encontrada and por_clave(encontrada.group(1)):
                datos['plantilla'] = encontrada.group(1)
            else:
                self.add_error('plantilla', 'Elige de qué plantilla es el CSV.')
        if fijos and fichero.name.lower().endswith('.csv') and datos.get('plantilla') not in (None, '', desde.clave):
            # lo fijo no le toca a otra cosa
            self.add_error('plantilla', f'Desde la lista filtrada, el CSV tiene que ser de su plantilla, «{desde.hoja}». '
                                        'Para otra, súbelo desde Importar CSV o Excel (sin valores fijos).')
        return datos


def _descarga(contenido, nombre, tipo=TIPO_XLSX):
    respuesta = HttpResponse(contenido, content_type=tipo)
    # el nombre del fichero de errores viene del Excel subido: comillas, tildes... los escapa Django
    respuesta['Content-Disposition'] = content_disposition_header(True, nombre)
    return respuesta


def _inicio(request, formulario, estado=200):
    Importacion.descarta_antiguas()
    desde, fijos = formulario.lo_fijo()
    columnas = {c.campo: c.titulo for c in desde.en_fichero} if desde else {}
    return render(request, 'importacion/inicio.html', {
        'titulo': 'Importar CSV o Excel', 'menu_clave': 'importacion', 'grupos': secciones(),
        'n_plantillas': len(todas()), 'formulario': formulario, 'max_filas': lectura.MAX_FILAS,
        'elegida': por_clave(formulario['plantilla'].value() or ''),
        'desde': desde, 'fijos': [(columnas[campo], texto) for campo, texto in fijos.items()],
        'dias_sin_importar': Importacion.DIAS_SIN_IMPORTAR, 'orden_hojas': orden_de_las_hojas(),
        'recientes': visibles(request.user).select_related('usuario').defer('contenido')[:10],
        # cómo funciona, en el panel de ayuda de la derecha (nucleo/inc/ayuda.html)
        'ayuda': {'clave': 'importar', 'titulo': 'Cómo se importa', 'plantilla': 'importacion/inc/ayuda.html'},
    }, status=estado)


def orden_de_las_hojas():
    """[(capa, [hojas])]: las hojas en el orden en que se importan (reglas.orden()), juntas las de cada capa (las que
    no están en ninguna, con la capa vacía)."""
    from .orden import por_capas
    return [(capa, [p.hoja for p in plantillas]) for capa, plantillas in por_capas(en_orden())]


def en_orden():
    """Todas las plantillas, en el orden en que se importan sus hojas (reglas.orden())."""
    from .reglas import orden
    return [por_clave(clave) for clave in orden()]


@quien_importa
def inicio(request):
    """La página Importar; desde una lista, con su plantilla elegida y, si está filtrada, con lo que fijan sus
    filtros (?plantilla=<clave>&maquina=<id>...)."""
    clave = request.GET.get('plantilla', '')
    filtros = filtros_fijos(por_clave(clave), request.GET)
    return _inicio(request, SubirFormulario(initial={
        'plantilla': clave, 'desde': clave if filtros else '', 'filtros': _codifica(filtros) if filtros else ''}))


def _codifica(filtros):
    q = QueryDict(mutable=True)
    q.update(filtros)
    return q.urlencode()


def _plantilla(clave):
    p = por_clave(clave)
    if p is None:
        raise Http404('No hay ninguna plantilla con ese nombre.')
    return p


@quien_importa
def plantilla(request, clave):
    p = _plantilla(clave)
    return _descarga(excel.libro([p]), excel.nombre_fichero([p]))


@quien_importa
def plantilla_csv(request, clave):
    p = _plantilla(clave)
    return _descarga(excel.csv(p), excel.nombre_fichero([p], 'csv'), TIPO_CSV)


@quien_importa
def todas_las_plantillas(request):
    """La plantilla global: todas las hojas, en el orden en que se importan."""
    lista = en_orden()
    return _descarga(excel.libro(lista), excel.nombre_fichero(lista))


@quien_importa
@require_POST
def subir(request):
    formulario = SubirFormulario(request.POST, request.FILES)
    if not formulario.is_valid():
        return _inicio(request, formulario, 400)
    fichero, plantilla = formulario.cleaned_data['fichero'], formulario.cleaned_data['plantilla']
    contenido = fichero.read()
    try:
        hojas, otras = proceso.lee_al_subir(contenido, plantilla, request.user)
    except lectura.FicheroInvalido as e:
        formulario.add_error('fichero', str(e))
        return _inicio(request, formulario, 400)
    if not hojas:
        formulario.add_error('fichero', 'Ninguna hoja se llama como una plantilla'
                             + (f' (tiene: {", ".join(otras)})' if otras else '') + '. No cambies los nombres de las hojas.')
        return _inicio(request, formulario, 400)
    modo = Importacion.Modo.CAMBIOS if formulario.cleaned_data['cambios'] else Importacion.Modo.ALTAS
    importacion = Importacion.objects.create(fichero=os.path.basename(fichero.name)[:255], contenido=contenido,
                                             plantilla=plantilla, modo=modo, usuario=request.user,
                                             fijos=formulario.cleaned_data['fijos'],
                                             entidad=Importacion.entidad_de(h.plantilla.clave for h in hojas),
                                             es_global=not plantilla and len(hojas) > 1)
    return redirect(importacion)


def eleccion(request, importacion):
    """Lo que enseña la revisión de un Excel de varias hojas en una instalación con datos para elegir «Fusionar» o
    «Sobrescribir» (o {} si no hace falta elegir): lo que ya hay, si puede sobrescribir y si en este servidor se puede
    hacer la copia cifrada (lo que falta, si no)."""
    from .management.commands.importa_global import con_datos
    if importacion.estado != Importacion.Estado.COMPROBADA or not importacion.es_global:
        return {}
    ya = con_datos()
    if not ya and importacion.modo != Importacion.Modo.SOBRESCRIBIR:
        return {}
    return {'con_datos': ya, 'puede_sobrescribir': request.user.is_superuser, 'falta_copia': copia.falta(),
            'confirmacion': CONFIRMACION}


# lo que ve quien no es administrador de una importación que un administrador ha puesto en «Sobrescribir»
SOLO_ADMIN_REVISA = ('Este Excel está en «Sobrescribir», y eso solo lo puede revisar e importar un administrador (para '
                     'revisarlo se vacía el inventario y luego se deshace). Elige arriba «Fusionar» o «Solo altas» para '
                     'revisarlo con tu cuenta.')


def solo_admin(request, importacion):
    """Si la revisión de esta importación la tiene que hacer un administrador: la de «Sobrescribir» vacía el
    inventario (y lo deshace), y mientras tanto todas sus filas quedan bloqueadas para los demás y para el escáner."""
    return importacion.modo == Importacion.Modo.SOBRESCRIBIR and not request.user.is_superuser


@quien_importa
def revision(request, pk):
    importacion = get_object_or_404(visibles(request.user).select_related('usuario'), pk=pk)
    contexto ={'titulo': f'Importar «{importacion.fichero}»', 'menu_clave': 'importacion', 'importacion': importacion}
    # antes de revisar: al sobrescribir, la revisión vacía el inventario (y lo deshace)
    contexto['eleccion'] = eleccion(request, importacion)
    if importacion.estado == Importacion.Estado.COMPROBADA and solo_admin(request, importacion):
        contexto['error'] = SOLO_ADMIN_REVISA
    elif importacion.estado == Importacion.Estado.COMPROBADA:
        try:
            contexto['analisis'] = analisis = proceso.analiza(bytes(importacion.contenido), request.user,
                                                             importacion.plantilla, importacion.modo,
                                                             importacion.ignoradas, importacion.fijos)
            contexto['huella'] = analisis.huella()
        except lectura.FicheroInvalido as e:
            contexto['error'] = str(e)
    return render(request, 'importacion/revision.html', contexto)


@quien_importa
@require_POST
def modo(request, pk):
    """El modo de una importación sin importar, elegido en la revisión: «Solo altas», «Altas y cambios» («Fusionar»,
    en un Excel de varias hojas) o «Sobrescribir» (solo un superusuario y en un Excel de varias hojas). La revisión se
    vuelve a hacer con él."""
    importacion = get_object_or_404(visibles(request.user), pk=pk, estado=Importacion.Estado.COMPROBADA)
    modo = request.POST.get('modo', '')
    if modo not in Importacion.Modo.values:
        return HttpResponse('Modo desconocido.', status=400)
    if modo == Importacion.Modo.SOBRESCRIBIR and not (importacion.es_global and request.user.is_superuser):
        raise PermissionDenied('Sobrescribir el inventario solo lo puede hacer un administrador, con un Excel de varias '
                               'hojas.')
    importacion.modo = modo
    importacion.save(update_fields=['modo'])
    return redirect(importacion)


@quien_importa
@require_POST
def importar(request, pk):
    importacion = get_object_or_404(visibles(request.user), pk=pk)
    sobrescribe = importacion.modo == Importacion.Modo.SOBRESCRIBIR
    if sobrescribe:
        if not request.user.is_superuser:
            raise PermissionDenied('Sobrescribir el inventario solo lo puede hacer un administrador.')
        if not confirmado(request.POST.get('confirmacion', '')):
            messages.error(request, f'Para sobrescribir, escribe {CONFIRMACION} en la casilla de la confirmación. No se '
                                    'ha borrado ni importado nada.')
            return redirect(importacion)
    try:
        resultado = proceso.importa(importacion, request.user, request.POST.get('huella', ''))
    except copia.SinCopia as e:
        messages.error(request, f'No se ha podido hacer la copia cifrada de antes de sobrescribir ({e}): no se ha '
                                'borrado ni importado nada.')
        return redirect(importacion)
    except proceso.Cambiada:
        messages.warning(request, 'El inventario ha cambiado desde que revisaste este fichero y ya no sale lo mismo: '
                                  'revísalo otra vez antes de importar. No se ha importado nada.')
        return redirect(importacion)
    except (lectura.FicheroInvalido, proceso.NoImportada) as e:
        messages.error(request, f'{e} No se ha importado nada.')
        return redirect(importacion)
    if resultado is None:
        messages.error(request, 'Este fichero ya se importó o se descartó.')
        return redirect(importacion)
    n, c, k = resultado['creadas'], resultado['cambiadas'], resultado.get('completadas', 0)
    if sobrescribe:
        b = sum(n for _, n in resultado.get('borradas', ()))
        messages.success(request, f'Sobrescrito: se han borrado {b} fila{"s" if b != 1 else ""} del inventario y se han '
                                  f'importado {n} alta{"s" if n != 1 else ""}. La copia cifrada de antes: '
                                  f'{resultado["copia"]}.'
                         + (' Se ha marcado «Usa VRF» en Ajustes: el fichero traía VRFs.' if resultado.get('usa_vrf') else ''))
        return redirect(importacion)
    messages.success(request, f'Importado: {n} alta{"s" if n != 1 else ""}'
                     + (f' y {c} cambio{"s" if c != 1 else ""}' if c else '')
                     + (f' ({k} fila{"s" if k != 1 else ""} completa{"n" if k != 1 else ""} lo nuevo)' if k else '')
                     + '.'
                     + (f' {resultado["errores"]} fila{"s" if resultado["errores"] != 1 else ""} con errores no se '
                        f'importaron.' if resultado['errores'] else '')
                     + (' Se ha marcado «Usa VRF» en Ajustes: el fichero traía VRFs.' if resultado.get('usa_vrf') else ''))
    return redirect(importacion)


MAX_IGNORADAS = 200         # cabeceras marcadas «Ignorar» en una hoja (una hoja no tiene tantas columnas)


@quien_importa
@require_POST
def ignorar(request, pk):
    """Las cabeceras de una hoja que no son de la plantilla y se marcan «Ignorar» en la revisión: se guardan con la
    importación (las demás de la hoja dejan de estarlo) y la revisión se vuelve a hacer con ellas."""
    importacion = get_object_or_404(visibles(request.user), pk=pk, estado=Importacion.Estado.COMPROBADA)
    hoja = request.POST.get('hoja', '')[:100]
    marcadas = sorted({c[:255] for c in request.POST.getlist('ignorar') if c.strip()})[:MAX_IGNORADAS]
    ignoradas = {k: v for k, v in (importacion.ignoradas or {}).items() if k != hoja}
    if hoja and marcadas:
        ignoradas[hoja] = marcadas
    importacion.ignoradas = ignoradas
    importacion.save(update_fields=['ignoradas'])
    return redirect(importacion)


@quien_importa
@require_POST
def descartar(request, pk):
    importacion = get_object_or_404(visibles(request.user), pk=pk)
    if importacion.estado == Importacion.Estado.COMPROBADA:
        importacion.descarta()
        messages.success(request, f'Descartado «{importacion.fichero}»: no se ha importado nada.')
    return redirect('importacion:inicio')


@quien_importa
def errores(request, pk):
    importacion = get_object_or_404(visibles(request.user), pk=pk, estado=Importacion.Estado.COMPROBADA)
    if solo_admin(request, importacion):
        raise PermissionDenied(SOLO_ADMIN_REVISA)
    try:
        analisis = proceso.analiza(bytes(importacion.contenido), request.user, importacion.plantilla,
                                   importacion.modo, importacion.ignoradas, importacion.fijos)
    except lectura.FicheroInvalido:
        raise Http404('No se puede leer el fichero.') from None
    nombre = f'errores_{os.path.splitext(importacion.fichero)[0]}.xlsx'
    return _descarga(excel.errores(analisis), nombre)


@method_decorator(quien_importa, name='dispatch')
class Lista(SingleTableMixin, FilterView):
    """Las importaciones que puede ver (las suyas; un superusuario, todas), con sus filtros."""
    template_name = 'importacion/lista.html'
    table_class = TablaImportaciones
    filterset_class = FiltroImportaciones
    paginate_by = None          # pagina la tabla (si no, cuenta las filas dos veces)
    table_pagination = {'per_page': 50}

    def get_queryset(self):
        return visibles(self.request.user).select_related('usuario').defer('contenido')

    def get_template_names(self):
        # al filtrar, htmx pide solo la tabla
        return ['nucleo/inc/tabla.html'] if self.request.headers.get('HX-Request') else [self.template_name]

    def get_context_data(self, **kwargs):
        Importacion.descarta_antiguas()
        ctx = super().get_context_data(**kwargs)
        filtros = self.request.GET.copy()
        filtros.pop('page', None)
        ctx.update({
            'titulo': 'Importaciones', 'menu_clave': 'importacion', 'puede_importar': True,
            'hay_filtros': any(v for k, v in self.request.GET.items() if k not in ('page', 'sort', 'per_page')),
            'url_exportar': reverse('importacion:exportar') + '?' + (filtros.urlencode() + '&' if filtros else ''),
            'todas': self.request.user.is_superuser, 'dias_sin_importar': Importacion.DIAS_SIN_IMPORTAR,
            'aviso_tope': descargas.AVISO_TOPE if descargas.hay_mas(ctx['table'].paginator.count) else '',
        })
        return ctx


@quien_importa
def exportar(request):
    """La lista de importaciones (con sus filtros) en CSV o Excel (?formato=csv|xlsx)."""
    filtro = FiltroImportaciones(request.GET, queryset=visibles(request.user), request=request)
    importaciones = filtro.qs if filtro.is_valid() else Importacion.objects.none()
    return descargas.descarga('importaciones', COLUMNAS, filas(importaciones), request.GET.get('formato', 'xlsx'))
